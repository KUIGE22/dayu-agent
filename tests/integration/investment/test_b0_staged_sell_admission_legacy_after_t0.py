"""验证原 SELL 仅准入发行在 T0 共装后的公开执行语义。"""

from json import loads
from secrets import token_hex

import pytest
from sqlalchemy import Engine, text

from dayu.investment.storage._shadow_execution_runtime import execute_claimed_shadow_request
from tests.integration.investment import test_b0_buy_admission_write as original
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_sell_admission_commit as commit
from tests.integration.investment import test_b0_staged_sell_admission_fill_t0_protected as protected
from tests.integration.investment import test_b0_staged_sell_admission_job as admission
from tests.integration.investment import test_b0_staged_sell_admission_resources as resources
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment import test_b0_staged_sell_fill_t0_write as writer
from tests.integration.investment.sell_fill_fresh_source_fixture import seed_fresh_sell_fill_fixture
from tests.integration.investment.sell_fill_t0_protected_install_fixture import install_sell_fill_t0_protected
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_BINDING = text("""
    SELECT c.producer_body_sha256,c.config_hash
    FROM dayu_fill_control.request_config_binding_v1 b
    JOIN dayu_fill_control.producer_config_v1 c USING (tenant_id,producer_rule_version,config_version,config_hash)
    WHERE (b.tenant_id,b.request_id)=(:tenant,:request)
""")


def test_legacy_sell_admission_keeps_its_public_result_after_t0_coinstall(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为隔离双引擎和合成夹具注入器。核对原发行的仅准入结果、持久化及重放。"""
    admin, app = shadow_v6_candidate_pg
    legacy_profile = prior._install(admin)

    def install_successor(engine: Engine) -> str:
        """共装 T0 后继，并返回共装前已核验的仅准入指纹供本请求绑定。"""
        assert install_sell_fill_t0_protected(engine) != legacy_profile
        return legacy_profile

    fixture = seed_fresh_sell_fill_fixture(
        admin, app, monkeypatch, profile=legacy_profile, fixed_minor=2, slippage_ppm=100_000,
        install_after_buy=install_successor, pre_admit=False,
    )
    params = fixture.params
    assert fixture.fee_ceiling_minor == 9
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert tuple(conn.execute(_BINDING, params).one()) == (legacy_profile, fixture.config_sha256)
        portfolio, cash_before, lot_before, _ = resources._source_rows(conn, fixture.prior_obligation)
        assert portfolio["head_economic_commit_ordinal"] == 4
        assert commit._read_rows(conn, "execution_effect_bundles", params, "economic_commit_ordinal") == []

    before = protected._snapshot(admin, params)
    v6._assert_rejected(app, original._CALL, {**params, "lease_token": token_hex(32)}, "55000", "SHADOW_CLAIM_LOST")
    assert protected._snapshot(admin, params) == before

    claim = fixture.store.heartbeat(fixture.scope, fixture.claim.lease).claim
    first = execute_claimed_shadow_request(fixture.store, fixture.scope, claim)
    assert first.replayed is False
    body = loads(first.document.canonical_bytes)
    assert (body["request_id"], body["job_run_id"]) == (str(params["request"]), str(claim.job_id))
    assert [effect["economic_commit_ordinal"] for effect in body["effects"]] == [5]
    assert [(tx["economic_commit_ordinal"], tx["economic_transaction_ordinal"]) for tx in body["transactions"]] == [
        (5, 0), (5, 1),
    ]

    after = protected._snapshot(admin, params)
    assert len(after[admission._RECEIPTS]) == len(after[protected._ADMISSION_REPLAY]) == 1
    assert all(not after[rel] for rel in (writer._REPLAY, writer._WITNESS, writer._FEE_WITNESS))
    with admin.begin() as conn:
        v6._tenant(conn, params)
        effect, = commit._read_rows(conn, "execution_effect_bundles", params, "economic_commit_ordinal")
        assert (effect["effect_kind"], effect["economic_commit_ordinal"]) == ("ADMISSION", 5)
        assert body["effects"][0]["effect_sha256"] == effect["effect_bundle_sha256"]
        assert commit._read_rows(conn, "shadow_fills", params, "fill_ordinal") == []
        assert commit._read_rows(conn, "shadow_fee_accruals", params, "fee_ordinal") == []
        order, = commit._read_rows(conn, "shadow_orders", params, "order_version")
        assert (order["side"], order["state"], order["filled_quantity"], order["row_version"]) == ("SELL", "ACCEPTED", 0, 2)
        checkpoint, = commit._read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
        assert (checkpoint["state"], checkpoint["row_version"], checkpoint["closed_at"]) == ("PROPOSAL_INCLUDED", 2, None)
        holds = {
            str(row["reservation_purpose"]): row
            for row in commit._read_rows(conn, "shadow_reservations", params, "reservation_purpose")
        }
        assert {purpose: (row["state"], row["remaining_amount"], row["row_version"]) for purpose, row in holds.items()} == {
            "SELL_QUANTITY": ("HELD", resources._QUANTITY, 1),
            "SELL_FEE_CASH_CEILING": ("HELD", fixture.fee_ceiling_minor, 1),
        }
        commit._verify_ledger(conn, effect, holds, fixture.fee_ceiling_minor)
        portfolio, cash, lot, _ = resources._source_rows(conn, fixture.prior_obligation)
        assert (portfolio["head_economic_commit_ordinal"], portfolio["head_economic_commit_sha256"]) == (
            5, effect["economic_commit_sha256"],
        )
        assert (cash["balance_minor"], lot["settled_quantity"]) == (cash_before["balance_minor"], lot_before["settled_quantity"])
        assert cash["reserved_minor"] == int(str(cash_before["reserved_minor"])) + fixture.fee_ceiling_minor
        assert lot["reserved_quantity"] == int(str(lot_before["reserved_quantity"])) + resources._QUANTITY

    claim = fixture.store.heartbeat(fixture.scope, claim.lease).claim
    replay = execute_claimed_shadow_request(fixture.store, fixture.scope, claim)
    assert replay.replayed and replay.document.canonical_bytes == first.document.canonical_bytes
    assert protected._snapshot(admin, params) == after
