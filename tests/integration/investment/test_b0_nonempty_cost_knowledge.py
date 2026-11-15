"""沿同一 PRIMARY 回读原生非空费用知识链与可见边界。"""

from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from json import dumps
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from dayu.contracts.agent_execution import parse_receipt_set_v1, parse_run_outcome_envelope_v1
from tests.integration.investment.native_model_cost_set import _SET_CONTENT, cost_cut_fixture_row, install_cost_set_guard
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_native_cost_population as population
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.investment.test_agent_execution_outcome_contract import _C1_GOLDENS

pytestmark = pytest.mark.integration

_EXPERIMENT = population._EXPERIMENT
_INVOCATION = population._INVOCATION
_COMMIT = population._COMMIT
_RESOLUTION = population._RESOLUTION
_BUDGET = (
    "budget_account_id", "budget_account_version", "period_start", "period_end", "currency", "budget_policy_sha256",
    "reservation_id", "reservation_fingerprint", "budget_subject_id", "budget_subject_version", "budget_subject_sha256",
)
_EVENT_ID = (*_INVOCATION[:2], "invocation_intent_sha256", *_RESOLUTION)
_TABLES = frozenset({
    "cost_resolution_knowledge_commits", "model_invocation_cost_resolutions", "model_cost_knowledge_cuts",
    "experiment_cost_allocation_sets", "experiment_cost_allocation_entries", "model_cost_sets", "model_cost_set_entries",
})
_INVALID = "COST_RESOLUTION_KNOWLEDGE_EXACT_ONE_INVALID"
_LOCKED_PARENT = text(f"""
    SELECT pg_catalog.to_jsonb(h)::text, pg_catalog.to_jsonb(c)::text
    FROM dayu_platform.cost_resolution_knowledge_heads h
    JOIN dayu_platform.cost_resolution_knowledge_commits c USING ({', '.join(_EXPERIMENT)})
    WHERE {population._filter('h', _EXPERIMENT)}
      AND ROW({population._qualified('h', tuple(f'head_{key}' for key in _COMMIT))}) =
          ROW({population._qualified('c', _COMMIT)})
    FOR UPDATE OF h
""")
_PROJECTION = text("""
    WITH event AS (
        SELECT pg_catalog.jsonb_populate_record(NULL::dayu_platform.model_invocation_cost_resolutions,
                   CAST(:row AS jsonb)) AS content
    ), hashed AS (
        SELECT pg_catalog.jsonb_populate_record(NULL::dayu_platform.model_invocation_cost_resolutions,
                   pg_catalog.to_jsonb(content) || pg_catalog.jsonb_build_object('cost_resolution_sha256',
                       pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_content_preimage_v1(content)),
                           'hex'))) AS content
        FROM event
    ), parents AS (
        SELECT pg_catalog.jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_heads,
                   CAST(:head AS jsonb)) AS head,
               pg_catalog.jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_commits,
                   CAST(:prior AS jsonb)) AS prior
    )
    SELECT (content).cost_resolution_sha256,
           pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_manifest_preimage_v1(head, prior, content)),
               'hex') AS cost_knowledge_manifest_root_sha256,
           pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_commit_preimage_v1(head, prior, content)),
               'hex') AS cost_knowledge_commit_sha256
    FROM hashed CROSS JOIN parents
""")
_ENTRY_FIELDS = (
    *_EXPERIMENT, "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version",
    "cost_set_state", *population._CUT, *(f"cut_{key}" for key in _COMMIT),
    "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_recipient_manifest_sha256",
    "shared_pool_recipient_id", "shared_pool_recipient_sha256", *_INVOCATION, *_RESOLUTION, *_COMMIT, "cost_base_currency",
    "allocation_set_id", "allocation_set_version", "allocation_sha256", "recipient_kind", "arm_recipient_arm_id",
    "arm_recipient_arm_code", "arm_recipient_id", "arm_recipient_sha256", "arm_weight_ppm", "arm_allocated_minor",
    "shared_recipient_id", "shared_recipient_sha256", "shared_weight_ppm", "shared_allocated_minor", "effective_minor",
    "effective_cost_basis", "billing_status", "resolution_delta_minor", "entry_ordinal", "entry_sha256",
)
_ENTRY_CONTENT = text("""
    SELECT dayu_platform.model_cost_entry_fields_v1(""" + ", ".join(f"e.{field}" for field in _ENTRY_FIELDS) + """ )
    FROM pg_catalog.jsonb_populate_record(NULL::dayu_platform.model_cost_set_entries, CAST(:row AS jsonb)) e
""")


def _insert(conn: Connection, table: str, row: Row) -> None:
    """写入两个已限定的费用知识夹具关系之一。"""
    assert table in _TABLES
    conn.execute(text(f"""
        INSERT INTO dayu_platform.{table}
        SELECT * FROM pg_catalog.jsonb_populate_record(NULL::dayu_platform.{table}, CAST(:row AS jsonb))
    """), {"row": dumps(row, default=str)})


def _terminalize_fixture(conn: Connection, invocation: Row, *, sent: bool = False) -> None:
    """夹具按 NO_SEND 或 MAX 推进预约和账户的精确金额。"""
    assert conn.execute(text(f"""
        UPDATE dayu_platform.model_budget_accounts a
        SET open_hold_minor=0, terminal_charged_minor=:charge, effective_committed_minor=:charge,
            row_version=row_version+1
        WHERE {population._filter('a', ('tenant_id', *_BUDGET[:6]))}
          AND open_hold_minor=100 AND terminal_charged_minor=0 AND applied_adjustment_minor=0
    """), {**invocation, "charge": 100 if sent else 0}).rowcount == 1
    assert conn.execute(text(f"""
        UPDATE dayu_platform.model_budget_reservations r
        SET state=:state, charged_minor=:charge, released_minor=max_hold_minor-:charge,
            row_version=1, settled_at=pg_catalog.transaction_timestamp()
        WHERE {population._filter('r', ('tenant_id', *_BUDGET))} AND r.state='HOLD_COMMITTED' AND max_hold_minor=100
    """), {**invocation, "state": "MAX_CHARGED" if sent else "NO_SEND_RELEASED", "charge": 100 if sent else 0}).rowcount == 1


def _append_resolution_fixture(
    conn: Connection, invocation: Row, resolution_id: UUID, *, billing: Row | None = None,
    prior_resolution: Row | None = None, corrupt: bool = False,
) -> Row:
    """为合成调用追加原生 Q52/Q86，并切换 Q87。

    Args:
        conn: 隔离数据库事务。
        invocation: 绑定预算和研究调用的原生父行。
        resolution_id: 固定费用结算标识。
        billing: 已通过原 Q51 守卫的合成账单。
        prior_resolution: 已留存的 MAX/PENDING 费用结算，仅用于转入 CONFLICT。
        corrupt: 是否注入用来验证延迟守卫的摘要错误。
    Returns:
        用冻结编解码器生成的 Q52 和 Q86 锚点。
    Raises:
        AssertionError: 所给夹具不符合初次结算或待定转冲突的边界。
        DBAPIError: 原生约束、旧头比较或延迟守卫拒绝。
    """
    head, prior = conn.execute(_LOCKED_PARENT, invocation).one()
    authority = dict(conn.execute(text(f"""
        SELECT {population._qualified('h', tuple(f'head_{key}' for key in _COMMIT))}
        FROM dayu_platform.cost_resolution_knowledge_heads h WHERE {population._filter('h', _EXPERIMENT)}
    """), invocation).mappings().one())
    prior_ordinal = authority[f"head_{_COMMIT[0]}"]
    assert isinstance(prior_ordinal, int)
    stamp = conn.exec_driver_sql("SELECT pg_catalog.transaction_timestamp()").scalar_one()
    charge = 0 if billing is None else 100
    event: Row = {
        **{key: invocation[key] for key in (*_EXPERIMENT, *_INVOCATION, *_BUDGET)},
        "cost_resolution_id": resolution_id, "cost_resolution_version": 1,
        "effective_cost_basis": "NO_SEND" if billing is None else "MAX",
        "billing_status": "MATCHED" if billing is None else billing["billing_status"],
        "source_kind": "RESERVATION_TERMINAL",
        "terminal_reservation_charged_minor": charge, "effective_charge_minor": charge, "adjustment_minor": 0,
        "resolution_bytes": "\\x" + b"synthetic.budget.terminal".hex(), "created_at": stamp,
        "cost_knowledge_commit_ordinal": prior_ordinal + 1,
    }
    if billing is not None:
        event.update({
            "billing_source_id": billing["match_id"], "billing_source_version": billing["match_version"],
            "billing_source_sha256": billing["match_sha256"], "billing_source_generation": billing["bill_match_generation"],
            "billing_source_status": billing["billing_status"],
        })
    if prior_resolution is None:
        assert billing is None or billing["billing_status"] in ("PENDING", "UNAVAILABLE")
    else:
        assert billing is not None and billing["billing_status"] == "CONFLICT"
        assert (prior_resolution["cost_resolution_id"], prior_resolution["effective_cost_basis"],
                prior_resolution["billing_status"], prior_resolution["effective_charge_minor"],
                prior_resolution["terminal_reservation_charged_minor"], prior_resolution["adjustment_minor"]) == (
                    resolution_id, "MAX", "PENDING", charge, charge, 0,
        )
        assert all(prior_resolution[key] == invocation[key] for key in (*_EXPERIMENT, *_INVOCATION, *_BUDGET))
        prior_version = prior_resolution["cost_resolution_version"]
        assert isinstance(prior_version, int) and billing["bill_match_generation"] == prior_version + 1
        event.update(cost_resolution_version=prior_version + 1, source_kind="BILLING_SOURCE",
                     prior_cost_resolution_id=resolution_id, prior_cost_resolution_version=prior_version,
                     prior_cost_resolution_sha256=prior_resolution["cost_resolution_sha256"],
                     prior_effective_charge_minor=prior_resolution["effective_charge_minor"],
                     resolution_bytes="\\x" + b"synthetic.billing.conflict".hex())
    event.update(conn.execute(_PROJECTION, {"row": dumps(event, default=str), "head": head, "prior": prior}).mappings().one())
    event["invocation_intent_sha256"] = event["intent_sha256"]
    if corrupt:
        event["cost_resolution_sha256"] = "f" * 64
    _insert(conn, "cost_resolution_knowledge_commits", {
        **{key: event[key] for key in (*_EXPERIMENT, *_COMMIT, *_EVENT_ID, "created_at")},
        **{f"prior_{key}": authority[f"head_{key}"] for key in _COMMIT},
    })
    _insert(conn, "model_invocation_cost_resolutions", event)
    assert conn.execute(text(f"""
        UPDATE dayu_platform.cost_resolution_knowledge_heads h
        SET head_cost_knowledge_commit_ordinal=:cost_knowledge_commit_ordinal,
            head_cost_knowledge_manifest_root_sha256=:cost_knowledge_manifest_root_sha256,
            head_cost_knowledge_commit_sha256=:cost_knowledge_commit_sha256, row_version=row_version+1, updated_at=:created_at
        WHERE {population._filter('h', _EXPERIMENT)} AND row_version=:prior_ordinal
    """), {**event, "prior_ordinal": prior_ordinal}).rowcount == 1
    return event


def _persist_cut(conn: Connection, authority: Row, evaluation: int) -> tuple[Row, Row]:
    """采样隔离事务的时间和标识，保存指向实际 Q86 的合成 Q88。"""
    stamp, xid = conn.exec_driver_sql(
        "SELECT pg_catalog.clock_timestamp(), pg_catalog.pg_current_xact_id()::text::bigint"
    ).one()
    assert isinstance(stamp, datetime) and isinstance(xid, int)
    cut, allocation = cost_cut_fixture_row(conn, authority, stamp, xid, evaluation=evaluation)
    _insert(conn, "model_cost_knowledge_cuts", cut)
    return cut, allocation


def _seal_fixture_set(conn: Connection, resolution: Row, cut: Row, policy: Row) -> Row:
    """持久化单一正权重 ARM 的分摊，并用冻结编码器生成 Q70/Q71 原像。"""
    arm = conn.execute(text(f"""
        SELECT arm_id, arm_code, cost_recipient_sha256 FROM dayu_platform.quant_experiment_arms a
        WHERE {population._filter('a', _EXPERIMENT)} AND cost_allocation_weight_ppm=1000000
    """), resolution).mappings().one()
    stamp = cut["created_at"]
    charge, basis, status = (resolution[key] for key in ("effective_charge_minor", "effective_cost_basis", "billing_status"))
    identity = {key: resolution[key] for key in (*_EXPERIMENT, *_INVOCATION, *_RESOLUTION)}
    allocation: Row = {
        **identity, **{key: value for key, value in policy.items() if key != "horizon_id"},
        "allocation_set_id": uuid4(), "allocation_set_version": 1,
        "allocation_sha256": sha256(b"fixture.Q35.allocation").hexdigest(), "allocation_purpose": "ACCOUNTING",
        "source_effective_charge_minor": charge, "source_effective_cost_basis": basis, "source_billing_status": status,
        "source_adjustment_minor": 0, "expected_entry_count": 1, "state": "SEALED", "row_version": 1,
        "created_at": stamp, "sealed_at": stamp,
    }
    _insert(conn, "experiment_cost_allocation_sets", allocation)
    recipient: Row = {
        "recipient_kind": "ARM", "arm_recipient_arm_id": arm["arm_id"], "arm_recipient_arm_code": arm["arm_code"],
        "arm_recipient_id": arm["arm_id"], "arm_recipient_sha256": arm["cost_recipient_sha256"],
        "arm_weight_ppm": 1000000, "arm_allocated_minor": charge, "shared_recipient_id": None, "shared_recipient_sha256": None,
        "shared_weight_ppm": None, "shared_allocated_minor": None,
    }
    source: Row = {
        **identity, **recipient,
        **{key: allocation[key] for key in (
            "allocation_set_id", "allocation_set_version", "allocation_sha256", "cost_recipient_manifest_sha256",
            "cost_base_currency",
        )},
        "entry_ordinal": 0, "entry_sha256": sha256(b"fixture.Q36.arm").hexdigest(), "created_at": stamp,
    }
    _insert(conn, "experiment_cost_allocation_entries", source)
    q70_cut = {key: value for key, value in cut.items() if key not in ("cut_observed_at", "cut_transaction_snapshot_xid")}
    entry: Row = {
        **q70_cut, **policy, **source, **{key: resolution[key] for key in _COMMIT},
        **{f"cut_{key}": cut[key] for key in _COMMIT},
        "cost_set_state": "SEALED", "effective_minor": charge, "effective_cost_basis": basis, "billing_status": status,
        "resolution_delta_minor": 0,
    }
    fields = conn.execute(_ENTRY_CONTENT, {"row": dumps(entry, default=str)}).scalar_one()
    assert isinstance(fields, str)
    members = population._read_frozen_primary(conn, cut)
    assert len(members) == 1
    raw = population._population_preimage(conn, cut, members)
    _, scope, _ = raw.split(b"\0", maxsplit=2)
    entry_bytes = b"\0".join((b"DAYU_MODEL_COST_ENTRY_MANIFEST_V1", scope, (
        '{"declared_count":1,"members":[{"entry_ordinal":0,"fields":' + fields + '}]}'
    ).encode()))
    cost: Row = {
        **q70_cut, **policy, "expected_invocation_count": 1, "expected_entry_count": 1,
        "invocation_population_manifest_root_sha256": sha256(raw).hexdigest(),
        "entry_manifest_root_sha256": sha256(entry_bytes).hexdigest(), "total_effective_cost_minor": charge,
        "state": "SEALED", "row_version": 1, "created_at": stamp, "sealed_at": stamp,
    }
    content = conn.execute(_SET_CONTENT, cost).scalar_one()
    assert isinstance(content, bytes)
    cost["cost_set_sha256"] = sha256(content).hexdigest()
    _insert(conn, "model_cost_sets", cost)
    _insert(conn, "model_cost_set_entries", {**entry, "cost_set_sha256": cost["cost_set_sha256"]})
    return cost


def _assert_sent_operation_identity_drift(conn: Connection) -> None:
    """实测冻结 SQL 和 C1 合成已发送回执对同一操作状态产生不同摘要。"""
    frozen = archive._archived_sql(
        f"{population._CODEC_DIR}/cost-provider-functions.sql", population._FUNCTIONS_SHA,
    )
    start = frozen.index(b"CREATE FUNCTION dayu_platform.provider_operation_identity_preimage_v1")
    end = frozen.index(b"CREATE FUNCTION dayu_platform.guard_model_cost_set_relations_v1")
    conn.exec_driver_sql(frozen[start:end].decode(), execution_options=archive._NO_PARAMETERS)
    original = parse_run_outcome_envelope_v1(_C1_GOLDENS["G24_NORMAL_ENVELOPE"][0])
    history = parse_receipt_set_v1(original.lifecycle_receipt_set_canonical_bytes)
    first_io = next(entry for entry in history.entries if entry.receipt.lifecycle_state.value == "PROVIDER_IO_ENTERED")
    assert first_io.provider_operation_identity_state.value == "UNAVAILABLE"
    assert first_io.receipt.provider_request_id is None
    assert first_io.provider_operation_identity_sha256 == "fac26aae2cdf8c72460861d453871e516a4c8103f86c82db4637fc022444f350"
    billing_hash = conn.execute(text("""
        SELECT pg_catalog.encode(pg_catalog.sha256(dayu_platform.provider_operation_identity_preimage_v1(
            :state, :provider_id
        )), 'hex')
    """), {"state": first_io.provider_operation_identity_state.value,
           "provider_id": first_io.receipt.provider_request_id}).scalar_one()
    assert billing_hash == "10d8a820bc95f72cd268baf7675781b82887a4133f9163dcdd2d35f44afdea99"
    assert billing_hash != first_io.provider_operation_identity_sha256


def test_nonempty_no_send_resolution_is_visible_only_at_its_native_knowledge_ordinal(
    shadow_v6_pg: tuple[Engine, Engine],
) -> None:
    """验证实际 PRIMARY 的零额费用占据非空总体，且创世截点看不到后来记录。"""
    admin, app = shadow_v6_pg
    with admin.begin() as conn:
        install_fixture_research_routines(conn)
        knowledge._install(conn)
        install_cost_set_guard(conn, install_genesis_codecs=False)
        _assert_sent_operation_identity_drift(conn)
    portfolio, opening = genesis._parents_and_genesis(admin)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
        phase._set_batch_phase(conn, unit, "FROZEN")
        tenant, experiment, version, config = (unit[key] for key in _EXPERIMENT)
        assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
        assert isinstance(version, int) and isinstance(config, str)
        zero = knowledge._ensure(conn, (tenant, experiment, version, config))
        before, _ = _persist_cut(conn, {
            **unit, _COMMIT[0]: 0, _COMMIT[1]: zero.manifest_root_sha256, _COMMIT[2]: zero.commit_sha256,
        }, 1)
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    outcome = commit_generic_fixture(app, arc)
    assert outcome["host_outcome"] == "NO_SEND_PROVEN"

    operation = uuid4()
    with pytest.raises(IntegrityError, match=_INVALID), admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        _terminalize_fixture(conn, invocation)
        _append_resolution_fixture(conn, invocation, operation, corrupt=True)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        _terminalize_fixture(conn, invocation)
        resolution = _append_resolution_fixture(conn, invocation, operation)
        after, policy = _persist_cut(conn, resolution, 2)
        sealed = _seal_fixture_set(conn, resolution, after, policy)
    with admin.connect().execution_options(isolation_level="REPEATABLE READ") as conn, conn.begin():
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        with pytest.raises(ValueError, match=population._CUT_INVALID):
            population._read_cost_population_at_cut(conn, before)
        raw, costs = population._read_cost_population_at_cut(conn, after)
        assert costs == ((invocation["invocation_id"], Decimal(0)),) and b'"declared_count":1' in raw
        actual = dict(conn.execute(text(f"""
            SELECT {population._qualified('r', (*_RESOLUTION, *_COMMIT))}, r.effective_cost_basis, r.billing_status
            FROM dayu_platform.model_invocation_cost_resolutions r
            JOIN dayu_platform.cost_resolution_knowledge_commits k USING ({', '.join((*_EXPERIMENT, *_RESOLUTION, *_COMMIT))})
            WHERE {population._filter('r', (*_EXPERIMENT, *_INVOCATION))}
        """), invocation).mappings().one())
        assert all(actual[key] == resolution[key] for key in (*_RESOLUTION, *_COMMIT))
        assert (actual["effective_cost_basis"], actual["billing_status"]) == ("NO_SEND", "MATCHED")
        assert conn.execute(text("""
            SELECT s.cost_set_sha256, s.expected_invocation_count, s.expected_entry_count,
                   e.recipient_kind, e.arm_allocated_minor, e.cost_resolution_sha256
            FROM dayu_platform.model_cost_sets s JOIN dayu_platform.model_cost_set_entries e USING
                (tenant_id, cost_set_id, cost_set_version, cost_set_sha256)
            WHERE s.tenant_id=:tenant_id AND s.cost_set_id=:cost_set_id AND s.state='SEALED'
        """), sealed).one() == (sealed["cost_set_sha256"], 1, 1, "ARM", Decimal(0), resolution["cost_resolution_sha256"])
