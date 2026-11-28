"""在隔离 PostgreSQL 验证 C1 费用操作摘要候选。"""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege, ObjectNotInPrerequisiteState
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.contracts.agent_execution import (
    ProviderOperationIdentityStateV1,
    encode_run_provider_receipt_v1,
    parse_receipt_set_v1,
    parse_run_outcome_envelope_v1,
    provider_operation_identity_sha256_v1,
)
from tests.integration.investment.native_model_cost_set import cost_cut_fixture_row, install_cost_set_guard
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_native_cost_population as cost
from tests.integration.investment import test_b0_nonempty_cost_knowledge as nonempty
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o28_research_parent import (
    Row,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.investment.test_agent_execution_outcome_contract import _C1_GOLDENS

pytestmark = pytest.mark.integration

_CANDIDATE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/provider-operation-c1-compat.sql"
_CANDIDATE_SHA = "0b41c0d5f77d20ca100eda5810ffbc335f10f23b9c4938000a85f4b284ad762d"
_LINEAGE_INVALID = "BILL_PENDING_SOURCE_LINEAGE_INVALID"
_INSTALL_CONFLICT = "BILLING_OPERATION_CODEC_INSTALL_CONFLICT"
_CATALOG = text("""
    SELECT p.oid, p.proowner, p.proacl::text, p.proconfig, p.prosrc, t.oid, t.tgenabled
    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_trigger t ON t.tgfoid=p.oid
    WHERE p.oid='dayu_platform.guard_provider_bill_chain_relations_v1()'::pg_catalog.regprocedure
      AND t.tgrelid='dayu_platform.provider_bill_matches'::pg_catalog.regclass
""")
_C1 = text("SELECT dayu_platform._c1_provider_operation_identity_preimage_v1(:state,:operation)")
_LEGACY = text("SELECT dayu_platform.provider_operation_identity_preimage_v1(:state,:operation)")
_INSERT_Q32 = text("""
    INSERT INTO dayu_platform.model_provider_request_receipts (
        tenant_id, invocation_id, invocation_version, intent_sha256, request_ordinal, lifecycle_ordinal,
        host_lifecycle_state, normalized_lifecycle_code, usage_classification, adapter_version, adapter_sha256,
        host_manifest_root_sha256, sink_key_sha256, binding_fingerprint, authority_fingerprint,
        provider_operation_identity_state, provider_operation_id, provider_operation_identity_sha256,
        raw_receipt_bytes, receipt_sha256, occurred_at
    ) VALUES (
        :tenant_id, :invocation_id, :invocation_version, :intent_sha256, 0, :lifecycle_ordinal,
        'PROVIDER_IO_ENTERED', 'PROVIDER_IO_ENTERED', 'NO_USAGE_YET', 1, :adapter_sha256,
        :host_manifest_root_sha256, :sink_key_sha256, :binding_fingerprint, :authority_fingerprint,
        :state, :operation, :operation_digest, :raw_receipt_bytes, :receipt_sha256, :occurred_at
    )
""")
_BILL_PARENT = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "invocation_id",
    "invocation_version", "intent_sha256", "pricing_snapshot_id", "pricing_snapshot_version",
    "pricing_snapshot_sha256", "provider_billing_account_id", "provider_account_version", "provider_account_digest",
    "route_digest", "provider_code", "logical_model", "physical_model", "request_ordinal", "request_lifecycle_ordinal",
    "request_lifecycle_state", "provider_operation_identity_state", "provider_operation_id",
    "provider_operation_identity_sha256", "request_receipt_sha256",
)
_AVAILABILITY = (
    "availability_receipt_id", "availability_receipt_version", "availability_kind", "availability_receipt_bytes",
    "availability_observed_at", "availability_valid_until",
)
_AVAILABILITY_FIELDS = (*_BILL_PARENT, "source_kind", *_AVAILABILITY)
_MATCH_FIELDS = (
    *_BILL_PARENT, "bill_match_generation", "match_id", "match_version", "prior_match_id", "prior_match_version",
    "prior_match_sha256", "prior_billing_status", "source_kind", "bill_batch_id", "bill_batch_version",
    "provider_bill_line_id", "bill_operation_id", "bill_line_sha256", "pending_receipt_id", "pending_receipt_version",
    "pending_poll_generation", "pending_observed_at", "pending_valid_until", "pending_next_check_at",
    "pending_receipt_bytes", "pending_receipt_sha256", *_AVAILABILITY[:4], "availability_receipt_sha256",
    *_AVAILABILITY[4:], "billing_status", "created_at",
)
_AVAILABILITY_PREIMAGE = text(f"""
    SELECT dayu_platform.provider_bill_availability_preimage_v1({', '.join(f'r.{key}' for key in _AVAILABILITY_FIELDS)})
    FROM pg_catalog.jsonb_populate_record(NULL::dayu_platform.provider_bill_matches, CAST(:row AS jsonb)) r
""")
_MATCH_PREIMAGE = text(f"""
    SELECT dayu_platform.provider_bill_match_preimage_v1({', '.join(f'r.{key}' for key in _MATCH_FIELDS)})
    FROM pg_catalog.jsonb_populate_record(NULL::dayu_platform.provider_bill_matches, CAST(:row AS jsonb)) r
""")
_INSERT_Q51 = text("""
    INSERT INTO dayu_platform.provider_bill_matches
    SELECT * FROM pg_catalog.jsonb_populate_record(NULL::dayu_platform.provider_bill_matches, CAST(:row AS jsonb))
""")
_DURABLE_SOURCE = text(f"""
    SELECT i.*, q.envelope_bytes
    FROM dayu_platform.agent_research_invocations i
    JOIN dayu_platform.agent_research_invocation_results r
      USING (tenant_id, invocation_id, invocation_version, intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits q ON (
        q.tenant_id,q.job_run_id,q.correlation_id,q.reserved_host_run_id,q.sink_key_sha256,
        q.envelope_sha256,q.result_document_sha256,q.original_invocation_attempt_id,q.completing_attempt_id
    )=(r.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,r.sink_key_sha256,
        r.generic_envelope_sha256,r.generic_result_document_sha256,r.original_invocation_attempt_id,r.completing_attempt_id)
    WHERE {cost._filter('i', cost._UNIT)} AND i.role='PRIMARY' AND i.sink_key_sha256=r.sink_key_sha256
      AND q.host_outcome='RESULT_COMMITTED' AND q.host_outcome=r.host_outcome AND r.consumption_disposition='USABLE'
""")


def _install_legacy(conn: Connection, *, install_cost_codecs: bool = True) -> None:
    """按摘要安装原费用函数、原 Q51 守卫和原列权限。"""
    functions = archive._archived_sql(f"{cost._CODEC_DIR}/cost-provider-functions.sql", cost._FUNCTIONS_SHA)
    start = 0 if install_cost_codecs else functions.index(b"CREATE FUNCTION dayu_platform.provider_bill_pending_preimage_v1")
    guard_start = functions.index(b"CREATE FUNCTION dayu_platform.guard_model_cost_set_relations_v1")
    bill_start = functions.index(b"CREATE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1")
    end = functions.index(b"CREATE FUNCTION dayu_platform.guard_security_denial_shape_v1")
    conn.exec_driver_sql((functions[start:guard_start] + functions[bill_start:end]).decode(),
                         execution_options=archive._NO_PARAMETERS)
    acl = archive._archived_sql(f"{cost._CODEC_DIR}/minimum-private-acl.sql", cost._ACL_SHA)
    selected = b"\n".join(line for line in acl.splitlines() if not any(token in line for token in (
        b"guard_security_denial_shape_v1()", b"guard_model_cost_set_relations_v1()",
    )))
    conn.exec_driver_sql(selected.decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        CREATE TRIGGER tr_provider_bill_digest_chain_v1 BEFORE INSERT ON dayu_platform.provider_bill_matches
        FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1()
    """)


def _install_candidate(conn: Connection) -> None:
    """安装摘要固定且无持久配置改动的空库候选。"""
    raw = _CANDIDATE.read_bytes()
    assert sha256(raw).hexdigest() == _CANDIDATE_SHA
    conn.exec_driver_sql(raw.decode(), execution_options=archive._NO_PARAMETERS)


def install_sent_cost_fixture(conn: Connection) -> None:
    """按固定顺序安装原费用知识、封存、账单守卫和空库 C1 候选。"""
    knowledge._install(conn)
    install_cost_set_guard(conn, install_genesis_codecs=False)
    _install_legacy(conn, install_cost_codecs=False)
    _install_candidate(conn)


def _q32_from_envelope(invocation: Row, raw: bytes) -> Row:
    """从原始 C1 信封提取首个 I/O 及回执；仅其余夹具元数据由本测试提供。"""
    envelope = parse_run_outcome_envelope_v1(raw)
    history = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
    ordinal, entry = next((ordinal, item) for ordinal, item in enumerate(history.entries)
                          if item.receipt.lifecycle_state.value == "PROVIDER_IO_ENTERED")
    return {
        **invocation, "lifecycle_ordinal": ordinal, "state": entry.provider_operation_identity_state.value,
        "operation": entry.receipt.provider_request_id, "operation_digest": entry.provider_operation_identity_sha256,
        "raw_receipt_bytes": encode_run_provider_receipt_v1(entry.receipt), "receipt_sha256": entry.receipt_sha256,
        "occurred_at": datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=entry.receipt.occurred_at_utc_us),
        "adapter_sha256": sha256(b"synthetic:adapter").hexdigest(),
        "host_manifest_root_sha256": envelope.lifecycle_receipt_set_sha256,
        "authority_fingerprint": sha256(b"synthetic:authority").hexdigest(),
    }


def seed_unavailable_bill_fixture(conn: Connection, invocation: Row, receipt: Row) -> Row:
    """以冻结编解码器和同一 C1 Q32 父键写入合成不可用账单来源。"""
    stamp = conn.exec_driver_sql("SELECT pg_catalog.transaction_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    bill: Row = {
        **invocation, "provider_code": "CONTROLLED_NO_NETWORK", "request_ordinal": 0,
        "request_lifecycle_ordinal": receipt["lifecycle_ordinal"], "request_lifecycle_state": "PROVIDER_IO_ENTERED",
        "provider_operation_identity_state": receipt["state"], "provider_operation_id": receipt["operation"],
        "provider_operation_identity_sha256": receipt["operation_digest"], "request_receipt_sha256": receipt["receipt_sha256"],
        "source_kind": "NO_BILL_CAPABILITY", "billing_status": "UNAVAILABLE", "bill_match_generation": 1,
        "match_id": uuid4(), "match_version": 1, "created_at": stamp,
        "availability_receipt_id": uuid4(), "availability_receipt_version": 1, "availability_kind": "NO_BILL_CAPABILITY",
        "availability_receipt_bytes": "\\x" + b"synthetic.account.no-bill-capability".hex(),
        "availability_observed_at": stamp, "availability_valid_until": stamp + timedelta(minutes=5),
    }
    availability = conn.execute(_AVAILABILITY_PREIMAGE, {"row": dumps(bill, default=str)}).scalar_one()
    assert isinstance(availability, bytes)
    bill["availability_receipt_sha256"] = sha256(availability).hexdigest()
    match = conn.execute(_MATCH_PREIMAGE, {"row": dumps(bill, default=str)}).scalar_one()
    assert isinstance(match, bytes)
    bill["match_sha256"] = sha256(match).hexdigest()
    with pytest.raises(DBAPIError, match=_LINEAGE_INVALID) as bad, conn.begin_nested():
        conn.execute(_INSERT_Q51, {"row": dumps({**bill, "request_receipt_sha256": "f" * 64}, default=str)})
    assert isinstance(bad.value.orig, CheckViolation)
    assert conn.execute(_INSERT_Q51, {"row": dumps(bill, default=str)}).rowcount == 1
    return bill


def prepare_sent_cost_fixture(conn: Connection, scope: Row) -> Row:
    """沿同一持久化 Q29/Q31/O01 写入受控 Q32/Q51 和 MAX 费用知识。"""
    source = dict(conn.execute(_DURABLE_SOURCE, scope).mappings().one())
    raw = source.pop("envelope_bytes")
    assert isinstance(raw, bytes)
    tenant, experiment, version, config = (source[key] for key in cost._EXPERIMENT)
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    knowledge._ensure(conn, (tenant, experiment, version, config))
    receipt = _q32_from_envelope(source, raw)
    assert receipt["state"] == "UNAVAILABLE" and receipt["operation"] is None
    assert conn.execute(_INSERT_Q32, receipt).rowcount == 1
    bill = seed_unavailable_bill_fixture(conn, source, receipt)
    nonempty._terminalize_fixture(conn, source, sent=True)
    return nonempty._append_resolution_fixture(conn, source, uuid4(), billing=bill)


def seal_prepared_sent_cost_fixture(conn: Connection, resolution: Row, stamp: datetime, xid: int) -> Row:
    """保存指向已追加知识序号的夹具截点并原生封存非零费用集。"""
    cut, policy = cost_cut_fixture_row(conn, resolution, stamp, xid, evaluation=1)
    nonempty._insert(conn, "model_cost_knowledge_cuts", cut)
    return nonempty._seal_fixture_set(conn, resolution, cut, policy)


def test_c1_billing_candidate_matches_host_frames_and_guards_q32(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """核对真实 C1 字节、私有 ACL、Q32 写拒绝及原 Q51 守卫身份。"""
    admin, app = shadow_v6_pg
    with admin.begin() as conn:
        install_fixture_research_routines(conn)
        _install_legacy(conn)
        before = conn.execute(_CATALOG).one()
        _install_candidate(conn)
        after = conn.execute(_CATALOG).one()
        assert (*before[:4], *before[5:]) == (*after[:4], *after[5:])
        assert before[4].count("dayu_platform.provider_operation_identity_preimage_v1(") == 2
        assert after[4] == before[4].replace(
            "dayu_platform.provider_operation_identity_preimage_v1(",
            "dayu_platform._c1_provider_operation_identity_preimage_v1(",
        )
        for state, operation in (
            (ProviderOperationIdentityStateV1.UNAVAILABLE, None),
            (ProviderOperationIdentityStateV1.NOT_OBSERVED, None),
            (ProviderOperationIdentityStateV1.OBSERVED, "synthetic:操作-é"),
            (ProviderOperationIdentityStateV1.OBSERVED, "é" * 80),
        ):
            bound = {"state": state.value, "operation": operation}
            native = conn.execute(_C1, bound).scalar_one()
            legacy = conn.execute(_LEGACY, bound).scalar_one()
            assert sha256(native).hexdigest() == provider_operation_identity_sha256_v1(state, operation)
            assert native != legacy
        for state, operation in (("OBSERVED", "e\u0301"), ("OBSERVED", "é" * 81), ("NOT_OBSERVED", "x")):
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                conn.execute(_C1, {"state": state, "operation": operation})
            assert isinstance(invalid.value.orig, CheckViolation)
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        conn.execute(_C1, {"state": "UNAVAILABLE", "operation": None})
    assert isinstance(denied.value.orig, InsufficientPrivilege)

    portfolio, opening = genesis._parents_and_genesis(admin)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)

    row = _q32_from_envelope(invocation, _C1_GOLDENS["G24_NORMAL_ENVELOPE"][0])
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        legacy = conn.execute(_LEGACY, row).scalar_one()
        with pytest.raises(DBAPIError, match=_LINEAGE_INVALID) as bad, conn.begin_nested():
            conn.execute(_INSERT_Q32, {**row, "operation_digest": sha256(legacy).hexdigest()})
        assert isinstance(bad.value.orig, CheckViolation)
        assert conn.execute(_INSERT_Q32, row).rowcount == 1
        bill = seed_unavailable_bill_fixture(conn, invocation, row)
    with pytest.raises(DBAPIError, match=_INSTALL_CONFLICT) as busy, admin.begin() as conn:
        _install_candidate(conn)
    assert isinstance(busy.value.orig, ObjectNotInPrerequisiteState)
    with admin.begin() as conn:
        assert conn.execute(text("""
            SELECT provider_operation_identity_sha256, receipt_sha256, raw_receipt_bytes
            FROM dayu_platform.model_provider_request_receipts WHERE tenant_id=:tenant_id AND invocation_id=:invocation_id
        """), row).one() == (row["operation_digest"], row["receipt_sha256"], row["raw_receipt_bytes"])
        assert conn.execute(text("""
            SELECT b.billing_status, b.source_kind, b.match_sha256, q.provider_operation_identity_sha256,
                   q.receipt_sha256
            FROM dayu_platform.provider_bill_matches b JOIN dayu_platform.model_provider_request_receipts q
              ON (q.tenant_id,q.invocation_id,q.invocation_version,q.intent_sha256,q.request_ordinal,q.lifecycle_ordinal,
                  q.host_lifecycle_state,q.provider_operation_identity_state,q.provider_operation_identity_sha256,q.receipt_sha256)
               = (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.request_ordinal,b.request_lifecycle_ordinal,
                  b.request_lifecycle_state,b.provider_operation_identity_state,b.provider_operation_identity_sha256,b.request_receipt_sha256)
            WHERE b.tenant_id=:tenant_id AND b.match_id=:match_id
        """), bill).one() == ("UNAVAILABLE", "NO_BILL_CAPABILITY", bill["match_sha256"], row["operation_digest"], row["receipt_sha256"])
