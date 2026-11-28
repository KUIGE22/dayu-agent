"""为受保护的合成 SELL 同切验收补齐仅开仓的对照组合。"""

from json import dumps
from uuid import uuid4

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_opening_cash_lot_identity as resources
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_portfolio_opening_artifact_identity as artifacts
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as funding
from tests.integration.investment.o15_admission_history import fields, seed_cash
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.o28_research_parent import Row

_EXPERIMENT = genesis._IDENTITY[:4]
_ECONOMIC = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_EXPERIMENT_FILTER = " AND ".join(f"{key}=:{key}" for key in _EXPERIMENT)
_PORTFOLIO_FILTER = " AND ".join(f"{key}=:{key}" for key in genesis._IDENTITY)
_ARMS = text(f"""
    SELECT arm_code, arm_id, cost_allocation_weight_ppm FROM dayu_platform.{phase._ARMS}
    WHERE {_EXPERIMENT_FILTER}
""")
_PLAN_GENESIS = text("""
    SELECT planned.* FROM dayu_platform._economic_plan_authority_v1_internal(
        pg_catalog.json_populate_record(NULL::dayu_platform.shadow_portfolios, CAST(:portfolio AS json)),
        CAST(:operation_key AS character(64)), :operation_kind, :manifest, :operation_time
    ) AS planned
""")
_OPENING_LOT = text(f"""
    SELECT * FROM {resources._LOT} WHERE {_PORTFOLIO_FILTER} AND creation_origin='OPENING'
""")
_OPENING_CASH = text(f"""
    WITH opening_tx AS (
        SELECT tenant_id, ledger_transaction_id, transaction_version, transaction_fingerprint
        FROM dayu_platform.shadow_ledger_transactions
        WHERE {_PORTFOLIO_FILTER} AND economic_commit_ordinal=1 AND economic_transaction_ordinal=0
          AND transaction_kind='OPENING'
    )
    SELECT p.currency, p.debit, p.credit
    FROM opening_tx JOIN dayu_platform.shadow_ledger_postings AS p
    USING (tenant_id, ledger_transaction_id, transaction_version, transaction_fingerprint)
    WHERE p.posting_ordinal=0 AND p.account_kind='CASH_AVAILABLE'
""")
_LOT_PROJECTION = text("""
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_LOT_FULL_PROJECTION_V1',
        convert_to(dayu_platform._economic_q017_hash_json_v1_internal(
            pg_catalog.json_populate_record(NULL::dayu_platform.shadow_position_lots, CAST(:lot AS json))
        ), 'UTF8'))
""")
_LEDGER = text(f"""
    SELECT economic_commit_ordinal, economic_transaction_ordinal, transaction_kind, transaction_amount_minor
    FROM dayu_platform.shadow_ledger_transactions WHERE {_PORTFOLIO_FILTER}
    ORDER BY economic_commit_ordinal, economic_transaction_ordinal
""")


def _opening_peer(
    conn: Connection,
    q0: Row,
    arm: Row,
    opening_artifact: Row,
    opening_lot: Row,
    opening_cash: Row,
) -> Row:
    """创建一臂开仓夹具并核对 O44、账本配对和真实持久头。"""
    portfolio_id = uuid4()
    portfolio = artifacts._opening_for_portfolio(conn, {
        **q0,
        **fields(arm, ("arm_id", "arm_code")),
        "portfolio_id": portfolio_id,
        "portfolio_sha256": phase._named_digest(f"protected-shared-cut-portfolio:{portfolio_id}"),
        "row_version": 0,
    }, opening_artifact)
    initial = dict(conn.execute(_PLAN_GENESIS, {
        "portfolio": dumps(portfolio, default=str), **economic._GENESIS.params(),
    }).mappings().one())
    portfolio.update({head: initial[key] for head, key in zip(genesis._HEAD, genesis._AUTHORITY, strict=True)})
    genesis._insert(conn, genesis._PORTFOLIO, portfolio)
    assert economic._append(conn, portfolio, economic._GENESIS) == initial

    lot_id = uuid4()
    lot = {
        **opening_lot,
        **fields(portfolio, genesis._IDENTITY),
        "lot_id": lot_id,
        "lot_creation_sha256": phase._named_digest(f"protected-shared-cut-opening-lot:{lot_id}"),
    }
    lot["projection_sha256"] = conn.execute(_LOT_PROJECTION, {"lot": dumps(lot, default=str)}).scalar_one()
    resources._insert_resource(conn, resources._LOT, lot)
    opening = economic._append(conn, portfolio, economic._OPENING)
    observed = economic._append(conn, portfolio, economic._OPENING, subject_kind="LOT", subject_id=lot_id)
    assert fields(observed, _ECONOMIC) == fields(opening, _ECONOMIC)
    assert all(observed[key] is None for key in genesis._AUTHORITY)
    assert observed["observed_projection_sha256"] == lot["projection_sha256"]
    opened = genesis._cas_head(conn, portfolio, opening)
    assert opened is not None

    cash = seed_cash(conn, opened)
    assert (cash["currency"], cash["balance_minor"], cash["reserved_minor"]) == (
        opening_cash["currency"], opening_cash["debit"], opening_cash["credit"],
    )
    seed_opening_cash_ledger(conn, opening, cash)
    funding._seed_opening_position(conn, opening, opened)
    assert conn.execute(_LEDGER, opened).all() == [
        (1, 0, "OPENING", cash["balance_minor"]),
        (1, 1, "OPENING", lot["quantity"]),
    ]
    return opened


def seed_protected_shared_cut_arms(conn: Connection, q0_scope: Row) -> tuple[Row, Row, Row]:
    """保留已售 Q0，返回 Q0、仅开仓 A1 和仅开仓 A2 的完整 Q15。"""
    phase.snapshots._set_tenant(conn, q0_scope["tenant_id"])
    q0 = dict(conn.execute(genesis._READ_PORTFOLIO, q0_scope).mappings().one())
    assert q0["arm_code"] == "Q0" and q0[genesis._HEAD[0]] == 6
    opening_lot = dict(conn.execute(_OPENING_LOT, q0).mappings().one())
    assert opening_lot["row_version"] == 0 and opening_lot["reserved_quantity"] == 0
    assert opening_lot["quantity"] == opening_lot["settled_quantity"]
    opening_cash = dict(conn.execute(_OPENING_CASH, q0).mappings().one())
    opening_artifact = artifacts._artifact_row(conn, q0, "opening")
    existing_arms = {arm["arm_code"]: dict(arm) for arm in conn.execute(_ARMS, q0).mappings()}
    assert existing_arms["Q0"]["arm_id"] == q0["arm_id"]
    experiment = fields(q0, _EXPERIMENT)
    peers: list[Row] = []
    for code in ("A1", "A2"):
        arm = existing_arms.get(code)
        if arm is None:
            arm = {
                **phase._arm(experiment),
                "arm_code": code,
                "cost_allocation_weight_ppm": 0,
                "cost_recipient_sha256": phase._named_digest(f"protected-shared-cut-recipient:{code}"),
            }
            phase._insert(conn, phase._ARMS, arm)
        assert arm["cost_allocation_weight_ppm"] == 0
        peers.append(_opening_peer(conn, q0, arm, opening_artifact, opening_lot, opening_cash))
    assert dict(conn.execute(genesis._READ_PORTFOLIO, q0).mappings().one()) == q0
    return q0, peers[0], peers[1]
