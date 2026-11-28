"""验收原生账单与费用写入、成本知识前驱及提交回执恢复。"""

from ast import Call, Name, literal_eval, parse, walk
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps, loads
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, text
from sqlalchemy.pool import PoolProxiedConnection
from sqlalchemy.sql.elements import TextClause

from dayu.contracts.agent_execution import (
    NativeDocumentV1,
    ProviderLifecycleStateV1,
    RunOutcomeEnvelopeV1,
    UsageKindV1,
    UsageObservationV1,
    _envelope_identity_v1,
    build_result_envelope_v1,
    encode_usage_observation_v1,
    hash_run_provider_receipt_v1,
    hash_usage_observation_v1,
    parse_receipt_set_v1,
)
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import p09_native_billing_conflict as observed
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_nonempty_cost_knowledge as native_cost
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
    seed_invocation_result,
)
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import install_research_owner_coinstall_fixture
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration
_O31_ENTRY = "append_staged_provider_billing_conflict_v1"
_O32_ENTRY = "settle_staged_invocation_cost_v1"
_O31_PIN = "a69bf6561765528b48ffab509b2e615cdacd73838256dd95d0ee03bc32cb8844"
_O32_GUARDS_PIN = "12aea2ee3a3888527316db67441e660a5f94b7c1ab6eb5a22a75c5a534c7e95a"
_O32_PIN = "590a0ebd56c4887a916b10a54964b72003249b1f7117ac34b95c1393493e13d6"
_INVOCATION = ":tenant_id,:invocation_id,CAST(:invocation_version AS bigint),CAST(:intent_sha256 AS char(64))"
_O31 = text(f"""
    SELECT b.* FROM dayu_platform.{_O31_ENTRY}(
        {_INVOCATION},CAST(:prior_generation AS bigint),CAST(:prior_sha AS char(64)),
        CAST(:source_kind AS text),CAST(:receipt AS bytea),CAST(:observed_at AS timestamptz),
        CAST(:valid_until AS timestamptz),CAST(:next_check_at AS timestamptz)) b
""")
_O32 = text(f"""
    SELECT r.* FROM dayu_platform.{_O32_ENTRY}(
        {_INVOCATION},CAST(:bill_match_generation AS bigint),CAST(:match_sha256 AS char(64))) r
""")
_Q26 = "model_budget_accounts"
_Q27 = "model_budget_reservations"
_Q28 = "model_budget_effects"
_Q32 = "model_provider_request_receipts"
_Q51 = "provider_bill_matches"
_Q52 = "model_invocation_cost_resolutions"
_Q86 = "cost_resolution_knowledge_commits"
_Q87 = "cost_resolution_knowledge_heads"
_TABLES = (_Q26, _Q27, _Q28, _Q32, _Q51, _Q52, _Q86, _Q87)
_ACK_LOST = "synthetic native billing or cost acknowledgement lost"
_O31_INVALID = "STAGED_O31_BILLING_SOURCE_INVALID"
_O32_USAGE_INVALID = "STAGED_COST_MAX_USAGE_UNAVAILABLE_REQUIRED"
_C9_TRANSITIONS = "full88-P2a-C9-transition-authoring-20261024"
_CAS_TRANSITIONS = "full88-P2a-cas-profile-authoring-20261024/sql"
_IMMUTABLE = "full88-P2a-immutable-profile-authoring-20261024/schema_catalog_internal_draft.py"
_IMMUTABLE_PIN = "03092cdaafcf1359a4591a6e0d13208f1a02b68f1289e2e2c6b97cba03d32ae2"
_ORDINALS = ("028", "051", "052", "086")
_ORIGINAL_GUARDS = (
    (f"{_C9_TRANSITIONS}/q026-storage.sql", "07acc3fb863e227ef2298fd303cb738e7ee758f148bda64214ea98fbe63ee84c"),
    (f"{_C9_TRANSITIONS}/q026-transition-evidence.sql", "5a0d7801e00541c102cc7de083ffad702f186e708fb4356cbd3a68111b203d53"),
    (f"{_CAS_TRANSITIONS}/q027_storage.sql", "99224c166639bb4599e951bb1089dcc5790d298d081310befe4872549e0e293f"),
    (f"{_CAS_TRANSITIONS}/q087_storage.sql", "2f76af8c905c0a4469506d4cad39fbfb54c8f8979d0be7bc3867cadb94176182"),
)
_Q32_READ = text("""
    SELECT r.provider_operation_identity_state,r.provider_operation_id,r.provider_operation_identity_sha256,r.receipt_sha256,
           r.raw_receipt_bytes,r.occurred_at
    FROM dayu_platform.model_provider_request_receipts r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.request_ordinal,r.host_lifecycle_state)
        =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256,0,'PROVIDER_IO_ENTERED')
""")
_COST_PROOF = text("""
    WITH exact AS (
        SELECT e,k,p,h
        FROM dayu_platform.model_invocation_cost_resolutions e
        JOIN dayu_platform.cost_resolution_knowledge_commits k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
              k.invocation_id,k.invocation_version,k.invocation_intent_sha256,
              k.cost_resolution_id,k.cost_resolution_version,k.cost_resolution_sha256,
              k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
           = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
              e.invocation_id,e.invocation_version,e.intent_sha256,
              e.cost_resolution_id,e.cost_resolution_version,e.cost_resolution_sha256,
              e.cost_knowledge_commit_ordinal,e.cost_knowledge_manifest_root_sha256,e.cost_knowledge_commit_sha256)
        JOIN dayu_platform.cost_resolution_knowledge_commits p
          ON (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
              p.cost_knowledge_commit_ordinal,p.cost_knowledge_manifest_root_sha256,p.cost_knowledge_commit_sha256)
           = (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
              k.prior_cost_knowledge_commit_ordinal,k.prior_cost_knowledge_manifest_root_sha256,k.prior_cost_knowledge_commit_sha256)
        JOIN dayu_platform.cost_resolution_knowledge_heads h
          ON (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
           = (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
        WHERE (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256,
               e.cost_resolution_id,e.cost_resolution_version,e.cost_resolution_sha256)
            =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256,
              :cost_resolution_id,:cost_resolution_version,:cost_resolution_sha256)
    )
    SELECT (e).cost_resolution_sha256=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(e)),'hex'),
           (k).cost_knowledge_manifest_root_sha256=encode(sha256(
               dayu_platform.knowledge_cost_manifest_preimage_v1(h,p,e)),'hex'),
           (k).cost_knowledge_commit_sha256=encode(sha256(
               dayu_platform.knowledge_cost_commit_preimage_v1(h,p,e)),'hex'),
           (k).created_at=(e).created_at,
           (p).cost_knowledge_commit_ordinal,(p).cost_knowledge_manifest_root_sha256,(p).cost_knowledge_commit_sha256,
           (h).head_cost_knowledge_commit_ordinal,(h).head_cost_knowledge_manifest_root_sha256,
           (h).head_cost_knowledge_commit_sha256,(h).row_version
    FROM exact
""")
_SourceSnapshot = dict[str, tuple[str, ...]]


def _install_writers(conn: Connection) -> None:
    """在分开的原生写入入口上核对候选文件摘要。"""
    for name, pin in (
        ("staged-o31-provider-billing-conflict.sql", _O31_PIN),
        ("staged-o32-cost-guards.sql", _O32_GUARDS_PIN),
        ("staged-o32-invocation-cost.sql", _O32_PIN),
    ):
        path = billing._CANDIDATE.with_name(name)
        conn.exec_driver_sql(codec._pinned(path, pin).decode(), execution_options=archive._NO_PARAMETERS)


def _install_original_budget_guards(conn: Connection) -> None:
    """从固定原生片段装载物理与前驱守卫，并启用隔离数据库强制执行。"""
    for name, pin in _ORIGINAL_GUARDS:
        conn.exec_driver_sql(archive._archived_sql(name, pin).decode(), execution_options=archive._NO_PARAMETERS)
    catalog = parse(archive._archived_sql(_IMMUTABLE, _IMMUTABLE_PIN).decode())
    names = {f"dayu_platform.guard_q{ordinal}_storage_v1()" for ordinal in _ORDINALS}
    routines: set[str] = set()
    triggers: set[str] = set()
    for node in walk(catalog):
        if not isinstance(node, Call) or not isinstance(node.func, Name):
            continue
        kind = node.func.id
        if kind not in {"PhysicalFunctionV1", "TriggerV1"}:
            continue
        fields = {field.arg: field.value for field in node.keywords}
        name = literal_eval(fields["signature" if kind == "PhysicalFunctionV1" else "function_signature"])
        if name not in names:
            continue
        create = literal_eval(fields["create_sql"])
        assert isinstance(create, str) and isinstance(name, str)
        if kind == "PhysicalFunctionV1":
            assert name not in routines
            routines.add(name)
            owner = literal_eval(fields["owner_sql"])
            acl = literal_eval(fields["acl_sql"])
            assert isinstance(owner, str) and isinstance(acl, tuple) and all(isinstance(item, str) for item in acl)
            conn.exec_driver_sql("\n".join((create, owner, *acl)), execution_options=archive._NO_PARAMETERS)
        else:
            assert name not in triggers
            triggers.add(name)
            conn.exec_driver_sql(create, execution_options=archive._NO_PARAMETERS)
    assert routines == triggers == names
    conn.exec_driver_sql("""
        ALTER FUNCTION dayu_platform.guard_q026_storage_v1() OWNER TO dayu_platform_function_owner;
        ALTER FUNCTION dayu_platform.guard_q026_transition_evidence_v1() OWNER TO dayu_platform_function_owner;
        REVOKE ALL ON FUNCTION dayu_platform.guard_q026_storage_v1(),dayu_platform.guard_q026_transition_evidence_v1()
            FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
        CREATE TRIGGER tr_q026_storage_v1 BEFORE UPDATE OR DELETE ON dayu_platform.model_budget_accounts
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q026_storage_v1();
        CREATE TRIGGER ct_q026_transition_evidence_exact AFTER UPDATE ON dayu_platform.model_budget_accounts
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q026_transition_evidence_v1();
    """, execution_options=archive._NO_PARAMETERS)
    for table, trigger in (
        (_Q26, "tr_q026_storage_v1"), (_Q26, "ct_q026_transition_evidence_exact"),
        (_Q27, "tr_q027_storage_v1"), (_Q28, "tr_q028_storage_v1"),
        (_Q51, "tr_provider_bill_digest_chain_v1"), (_Q51, "tr_q051_storage_v1"),
        (_Q52, "tr_q052_storage_v1"), (_Q86, "tr_q086_storage_v1"), (_Q87, "tr_q087_storage_v1"),
        (_Q52, "ct_cost_resolution_knowledge_exact_one"), (_Q86, "ct_cost_resolution_knowledge_exact_one"),
    ):
        conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{table} ENABLE ALWAYS TRIGGER {trigger}")


def _seed_budget_hold(conn: Connection, scope: Row) -> None:
    """在装入防护前修正合成准入记账并保存精确 Q28 首份 HOLD。"""
    assert conn.execute(text("""
        UPDATE dayu_platform.model_budget_accounts SET effective_committed_minor=0
        WHERE (tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256)
            =(:tenant_id,:budget_account_id,:budget_account_version,:period_start,:period_end,:currency,:budget_policy_sha256)
          AND (state,row_version,open_hold_minor,terminal_charged_minor,applied_adjustment_minor,effective_committed_minor)
            =('ACTIVE',0,100,0,0,100)
    """), scope).rowcount == 1
    _record_initial_hold(conn, scope)


def _record_initial_hold(conn: Connection, scope: Row) -> None:
    """为合成预约记录原 Q28 首份 HOLD。身份失配或已存在时抛异常。"""
    fingerprint = sha256(f"synthetic:hold:{scope['reservation_id']}".encode()).hexdigest()
    assert conn.execute(text("""
        INSERT INTO dayu_platform.model_budget_effects (
            tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256,
            reservation_id,reservation_fingerprint,budget_subject_id,budget_subject_version,budget_subject_sha256,
            effect_ordinal,effect_kind,amount_minor,effect_fingerprint,created_at)
        SELECT tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256,
               reservation_id,reservation_fingerprint,budget_subject_id,budget_subject_version,budget_subject_sha256,
               0,'HOLD_COMMITTED',max_hold_minor,:fingerprint,created_at
        FROM dayu_platform.model_budget_reservations
        WHERE (tenant_id,reservation_id,reservation_fingerprint)
            =(:tenant_id,:reservation_id,:reservation_fingerprint) AND state='HOLD_COMMITTED'
    """), {**scope, "fingerprint": fingerprint}).rowcount == 1


def _provider_outcome(arc: Row, invocation: Row, raw: bytes, *, usage_kind: UsageKindV1) -> tuple[RunOutcomeEnvelopeV1, str]:
    """用原合同生成实际观察与终端结果，按形状提交 COMPLETE 或 UNAVAILABLE。"""
    original, complete_sha = observed.build_observed_conflict_outcome(arc, invocation, raw)
    history = parse_receipt_set_v1(original.lifecycle_receipt_set_canonical_bytes)
    assert isinstance(created_at := invocation["created_at"], datetime)
    unavailable = UsageObservationV1(1, UsageKindV1.UNAVAILABLE, None, None, None, None, None, None, None, None)
    terminal_sha = hash_usage_observation_v1(unavailable) if usage_kind is UsageKindV1.UNAVAILABLE else complete_sha
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    started_us = (created_at - epoch) // timedelta(microseconds=1)
    entries = []
    for ordinal, entry in enumerate(history.entries, start=1):
        receipt = replace(entry.receipt, occurred_at_utc_us=started_us + ordinal)
        if usage_kind is UsageKindV1.UNAVAILABLE and receipt.lifecycle_state in (
            ProviderLifecycleStateV1.RESPONSE, ProviderLifecycleStateV1.DONE,
        ):
            receipt = replace(receipt, usage_observation_bytes=encode_usage_observation_v1(unavailable),
                              usage_observation_sha256=terminal_sha)
        entries.append(replace(entry, receipt=receipt, receipt_sha256=hash_run_provider_receipt_v1(receipt)))
    result = NativeDocumentV1("AgentAssessmentV1", 1, raw, sha256(raw).hexdigest())
    return build_result_envelope_v1(
        _envelope_identity_v1(original), original.terminal_ordinal, replace(history, entries=tuple(entries)), result,
    ), terminal_sha


def _persist_observed_and_install(conn: Connection, invocation: Row, receipt: Row) -> None:
    """从已提交 O01 派生原生 Q32，建立受控 HOLD 前驱并安装原有守卫。"""
    tenant, experiment, version, config = (invocation[key] for key in native_cost._EXPERIMENT)
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    _seed_budget_hold(conn, invocation)
    assert conn.execute(billing._INSERT_Q32, receipt).rowcount == 1
    assert conn.execute(_Q32_READ, invocation).one() == (
        "OBSERVED", receipt["operation"], receipt["operation_digest"], receipt["receipt_sha256"],
        receipt["raw_receipt_bytes"], receipt["occurred_at"],
    )
    _install_original_budget_guards(conn)
    _install_writers(conn)
    knowledge._ensure(conn, (tenant, experiment, version, config))


def _prepare_before_cost_writers(conn: Connection, scope: Row) -> Row:
    """在 Q31 尚处同一事务时布置原生写入前驱，返回确切研究调用。"""
    invocation, receipt = observed._sent_source(conn, scope)
    _persist_observed_and_install(conn, invocation, receipt)
    return invocation


def _settle_with_cost_writers(conn: Connection, scope: Row) -> Row:
    """等前驱提交后按账单和费用顺序以两个独立 SYSTEM 身份推进。"""
    invocation, receipt = observed._sent_source(conn, scope)
    keys = {**scope, **invocation, "tenant": invocation["tenant_id"]}
    with system_login.staged_system_engine(conn.engine) as bill_writer, system_login.staged_system_engine(conn.engine) as cost_writer:
        assert bill_writer.url.username != cost_writer.url.username
        pending = _call(bill_writer, _O31, _bill_request(bill_writer, keys, receipt))
        initial = _call(cost_writer, _O32, {
            **keys, "bill_match_generation": pending["bill_match_generation"], "match_sha256": pending["match_sha256"],
        })
        conflict = _call(bill_writer, _O31, _bill_request(bill_writer, keys, receipt, pending=pending))
        final = _call(cost_writer, _O32, {
            **keys, "bill_match_generation": conflict["bill_match_generation"], "match_sha256": conflict["match_sha256"],
        })
    assert final["prior_cost_resolution_sha256"] == initial["cost_resolution_sha256"]
    assert (final["effective_charge_minor"], final["adjustment_minor"]) == (100, 0)
    return final


def _seed_observed_parent(admin: Engine, app: Engine, *, usage_kind: UsageKindV1) -> tuple[Row, Row]:
    """从真实 Job、ARC 和提交的 O01 取得首条 C1，再投影合成 Q31/Q32。"""
    system_login.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as conn:
        install_fixture_research_routines(conn)
        install_research_owner_coinstall_fixture(conn)
        billing.install_sent_cost_fixture(conn)
    portfolio, opening = genesis._parents_and_genesis(admin)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
        phase._set_batch_phase(conn, unit, "FROZEN")
        assert isinstance(tenant := unit["tenant_id"], UUID)
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    raw = canonical_json_bytes({"fixture": "synthetic observed provider billing writer", "unit_id": str(unit["unit_id"])})
    envelope, usage = _provider_outcome(arc, invocation, raw, usage_kind=usage_kind)
    saved = commit_generic_fixture(app, arc, envelope=envelope)
    assert (saved["host_outcome"], saved["envelope_sha256"]) == ("RESULT_COMMITTED", envelope.envelope_sha256)
    keys = {**unit, **invocation, "tenant": tenant}
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        result = seed_invocation_result(conn, invocation, usage_observation_sha256=usage)
        assert result["generic_envelope_sha256"] == saved["envelope_sha256"]
        parent, receipt = observed._sent_source(conn, unit)
        assert parent["invocation_id"] == invocation["invocation_id"]
        _persist_observed_and_install(conn, parent, receipt)
    return keys, receipt


def _snapshot(admin: Engine, keys: Row) -> _SourceSnapshot:
    """在一个真实只读事务读取完整预算、请求、账单和知识链。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        return {
            name: tuple(conn.execute(text(f"""
                SELECT row_to_json(r)::text FROM dayu_platform.{name} r
                WHERE r.tenant_id=:tenant_id ORDER BY 1
            """), keys).scalars())
            for name in _TABLES
        }


def _only_row(snapshot: _SourceSnapshot, table: str) -> dict[str, JsonValue]:
    """解码已验证基数为一的实际持久行。"""
    raw, = snapshot[table]
    row: JsonValue = loads(raw)
    assert isinstance(row, dict)
    return row


def _clock(connection: Connection) -> datetime:
    """采样对应测试数据库时钟。"""
    stamp = connection.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    return stamp


def _bill_request(
    writer: Engine, keys: Row, receipt: Row, *, pending: Row | None = None,
) -> Row:
    """构造可独立重放的精确原回执输入，时间来自隔离数据库。"""
    with writer.begin() as conn:
        v6._tenant(conn, keys)
        now = _clock(conn)
    assert isinstance(receipt_sha := receipt["receipt_sha256"], str)
    source: dict[str, JsonValue] = {"synthetic": True, "state": "PENDING", "request_receipt_sha256": receipt_sha}
    if pending is None:
        prior_generation, prior_sha = 0, None
        source_kind, next_check = "PENDING_RECEIPT", now
    else:
        prior_generation, prior_sha = pending["bill_match_generation"], pending["match_sha256"]
        assert isinstance(prior_generation, int) and isinstance(prior_sha, str)
        source.update(state="CONFLICT", reason="AMBIGUOUS_OPERATION_BILLING", prior_match_sha256=prior_sha)
        source_kind, next_check = "CONFLICT_RECEIPT", None
    return {**keys, "prior_generation": prior_generation, "prior_sha": prior_sha,
            "source_kind": source_kind, "receipt": canonical_json_bytes(source),
            "observed_at": now, "valid_until": now + timedelta(minutes=5), "next_check_at": next_check}


def _call(engine: Engine, entry: TextClause, keys: Row) -> Row:
    """让同一调用在独立事务正常提交并返回原生行。"""
    with engine.begin() as conn:
        v6._tenant(conn, keys)
        return dict(conn.execute(entry, keys).mappings().one())


def _commit_and_replay(engine: Engine, entry: TextClause, keys: Row, monkeypatch: pytest.MonkeyPatch) -> Row:
    """服务端提交后断开客户端，换物理连接以相同参数恢复。"""
    commit = engine.dialect.do_commit
    committed: Row = {}
    with engine.connect() as conn:
        first = conn.connection.driver_connection
        assert isinstance(first, PsycopgConnection)
        first_pid = first.info.backend_pid

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """仅在目标连接成功提交之后丢弃确认。"""
            assert connection.driver_connection is first
            commit(connection)
            first.close()
            raise OSError(_ACK_LOST)

        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK_LOST), conn.begin():
                v6._tenant(conn, keys)
                committed.update(conn.execute(entry, keys).mappings().one())
        conn.invalidate()
    with engine.begin() as conn:
        second = conn.connection.driver_connection
        assert isinstance(second, PsycopgConnection) and second.info.backend_pid != first_pid
        v6._tenant(conn, keys)
        replay = dict(conn.execute(entry, keys).mappings().one())
    assert replay == committed
    return replay


def _check_bill(admin: Engine, bill: Row, request: Row, receipt: Row) -> None:
    """独立复核原生 Q51 回执及账单摘要，确认同一首次观察父键。"""
    pending = bill["billing_status"] == "PENDING"
    assert (bill["provider_operation_identity_state"], bill["request_lifecycle_state"]) == ("OBSERVED", "PROVIDER_IO_ENTERED")
    assert (bill["request_receipt_sha256"], bill["provider_operation_id"], bill["provider_operation_identity_sha256"]) == (
        receipt["receipt_sha256"], receipt["operation"], receipt["operation_digest"],
    )
    prefix = "pending" if pending else "availability"
    assert (bill[f"{prefix}_receipt_bytes"], bill[f"{prefix}_observed_at"], bill[f"{prefix}_valid_until"]) == (
        request["receipt"], request["observed_at"], request["valid_until"],
    )
    raw_bill = dumps({key: "\\x" + value.hex() if isinstance(value, bytes) else value
                      for key, value in bill.items()}, default=str)
    with admin.begin() as conn:
        v6._tenant(conn, request)
        receipt_entry = observed._PENDING_PREIMAGE if pending else billing._AVAILABILITY_PREIMAGE
        receipt_preimage = conn.execute(receipt_entry, {"row": raw_bill}).scalar_one()
        match_preimage = conn.execute(billing._MATCH_PREIMAGE, {"row": raw_bill}).scalar_one()
    assert isinstance(receipt_preimage, bytes) and isinstance(match_preimage, bytes)
    assert sha256(receipt_preimage).hexdigest() == bill[f"{prefix}_receipt_sha256"]
    assert sha256(match_preimage).hexdigest() == bill["match_sha256"]


def _verify_cost_authority(
    admin: Engine, keys: Row, cost: Row, prior: Row | dict[str, JsonValue], head: Row,
) -> None:
    """以原费用编解码器核对独立持久化的精确 Q52/Q86 和现行 Q87。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(_COST_PROOF, {**keys, **cost}).one() == (
            True, True, True, True,
            *(prior[name] for name in native_cost._COMMIT),
            *(head[name] for name in native_cost._COMMIT),
            head["cost_knowledge_commit_ordinal"],
        )


@pytest.mark.parametrize(("usage_kind",), [
    pytest.param(UsageKindV1.UNAVAILABLE, id="unavailable-max"),
    pytest.param(UsageKindV1.COMPLETE, id="complete-denied"),
])
def test_staged_billing_and_cost_writers_replay_after_each_native_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, usage_kind: UsageKindV1,
) -> None:
    """验收待定到冲突两代、原预算变化、旧头重放和应用权限。"""
    admin, app = shadow_v6_candidate_pg
    keys, receipt = _seed_observed_parent(admin, app, usage_kind=usage_kind)
    initial = _snapshot(admin, keys)
    assert initial[_Q51] == initial[_Q52] == ()
    assert len(initial[_Q86]) == len(initial[_Q87]) == len(initial[_Q32]) == 1
    genesis_commit = _only_row(initial, _Q86)
    assert genesis_commit["cost_knowledge_commit_ordinal"] == 0
    old_account, old_hold = _only_row(initial, _Q26), _only_row(initial, _Q27)
    held = _only_row(initial, _Q28)
    assert (held["effect_ordinal"], held["effect_kind"], held["amount_minor"]) == (0, "HOLD_COMMITTED", 100)
    assert (old_account["open_hold_minor"], old_account["terminal_charged_minor"],
            old_account["effective_committed_minor"], old_account["applied_adjustment_minor"]) == (100, 0, 0, 0)
    assert (old_hold["state"], old_hold["charged_minor"], old_hold["max_hold_minor"]) == ("HOLD_COMMITTED", 0, 100)

    with system_login.staged_system_engine(admin) as bill_writer, system_login.staged_system_engine(admin) as cost_writer:
        assert bill_writer.url.username != cost_writer.url.username
        pending_request = _bill_request(bill_writer, keys, receipt)
        v6._assert_rejected(app, _O31, pending_request, "42501", f"permission denied for function {_O31_ENTRY}")
        v6._assert_rejected(
            app, _O32, {**keys, "bill_match_generation": 1, "match_sha256": "f" * 64},
            "42501", f"permission denied for function {_O32_ENTRY}",
        )
        v6._assert_rejected(
            bill_writer, _O31, {**pending_request, "tenant_id": uuid4()},
            "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
        )
        v6._assert_rejected(
            bill_writer, _O31, {**pending_request, "receipt": b"{}"}, "23514", _O31_INVALID,
        )
        io_at = receipt["occurred_at"]
        assert isinstance(io_at, datetime)
        one_tick = timedelta(microseconds=1)
        before_io = io_at - one_tick
        future = io_at + timedelta(days=1)
        pending_valid_until = pending_request["valid_until"]
        assert isinstance(pending_valid_until, datetime)
        # 前四例各自只破坏 io<=observed<=created<=valid_until、next_check<=valid_until 中的一项；
        # 最后一例同时违反多项，只作整体拒绝的补充。每例之后立即比较账本快照，避免残留被后一例掩盖。
        for temporal_drift in (
            # observed 早于原 I/O。
            {"observed_at": before_io, "next_check_at": before_io},
            # observed 晚于数据库写入时间（created 取数据库 clock_timestamp）。
            {"observed_at": future, "next_check_at": future, "valid_until": future + one_tick},
            # 观测时账单已过期：observed 不晚于 created，但 valid_until 早于 created。
            {"observed_at": io_at, "next_check_at": io_at, "valid_until": io_at + one_tick},
            # 下次检查晚于账单有效期。
            {"next_check_at": pending_valid_until + one_tick},
            # valid_until 等于 observed：由 observed<=created<=valid_until 蕴含，仅作边界补充。
            {"valid_until": pending_request["observed_at"]},
        ):
            v6._assert_rejected(
                bill_writer, _O31, {**pending_request, **temporal_drift}, "23514", _O31_INVALID,
            )
            assert _snapshot(admin, keys) == initial
        pending = _commit_and_replay(bill_writer, _O31, pending_request, monkeypatch)
        assert (pending["bill_match_generation"], pending["match_version"], pending["source_kind"], pending["billing_status"]) == (
            1, 1, "PENDING_RECEIPT", "PENDING",
        )
        assert all(pending[name] is None for name in (
            "prior_match_id", "prior_match_version", "prior_match_sha256", "prior_billing_status",
        ))
        assert pending["pending_next_check_at"] == pending_request["next_check_at"]
        _check_bill(admin, pending, pending_request, receipt)
        pending_bill = _snapshot(admin, keys)
        assert len(pending_bill[_Q51]) == 1
        assert all(pending_bill[name] == initial[name] for name in _TABLES if name != _Q51)

        pending_cost_request = {**keys, "bill_match_generation": pending["bill_match_generation"], "match_sha256": pending["match_sha256"]}
        if usage_kind is UsageKindV1.COMPLETE:
            v6._assert_rejected(cost_writer, _O32, pending_cost_request, "23514", _O32_USAGE_INVALID)
            assert _snapshot(admin, keys) == pending_bill
            return
        pending_cost = _commit_and_replay(cost_writer, _O32, pending_cost_request, monkeypatch)
        assert pending_cost["cost_knowledge_commit_ordinal"] == 1
        assert (pending_cost["cost_resolution_version"], pending_cost["source_kind"],
                pending_cost["effective_cost_basis"], pending_cost["billing_status"]) == (
            1, "RESERVATION_TERMINAL", "MAX", "PENDING",
        )
        assert all(pending_cost[name] is None for name in (
            "prior_cost_resolution_id", "prior_cost_resolution_version", "prior_cost_resolution_sha256", "prior_effective_charge_minor",
        ))
        assert (pending_cost["terminal_reservation_charged_minor"], pending_cost["effective_charge_minor"],
                pending_cost["adjustment_minor"]) == (100, 100, 0)
        for field in ("id", "version", "sha256"):
            assert pending_cost[f"billing_source_{field}"] == pending[f"match_{field}"]
        assert pending_cost["billing_source_generation"] == pending["bill_match_generation"]
        assert pending_cost["billing_source_status"] == "PENDING"
        charged = _snapshot(admin, keys)
        assert charged[_Q32] == initial[_Q32] and charged[_Q51] == pending_bill[_Q51]
        assert len(charged[_Q52]) == 1 and len(charged[_Q86]) == 2
        account = _only_row(charged, _Q26)
        hold = _only_row(charged, _Q27)
        assert isinstance(account_rev := old_account["row_version"], int)
        assert isinstance(hold_rev := old_hold["row_version"], int)
        assert account == {**old_account, "terminal_charged_minor": 100, "effective_committed_minor": 100,
                           "open_hold_minor": 0, "row_version": account_rev + 1}
        assert hold == {**old_hold, "state": "MAX_CHARGED", "charged_minor": 100, "released_minor": 0,
                        "settled_at": hold["settled_at"], "row_version": hold_rev + 1}
        assert isinstance(settled := hold["settled_at"], str)
        assert datetime.fromisoformat(settled) == pending_cost["created_at"]
        assert set(initial[_Q28]) < set(charged[_Q28]) and len(charged[_Q28]) == 2
        added_sql_row, = set(charged[_Q28]) - set(initial[_Q28])
        added_effect: JsonValue = loads(added_sql_row)
        assert isinstance(added_effect, dict)
        assert (added_effect["effect_ordinal"], added_effect["effect_kind"], added_effect["amount_minor"]) == (
            1, "MAX_CHARGED", 100,
        )
        assert all(added_effect[name] == held[name] for name in ("tenant_id", *native_cost._BUDGET))
        assert all(added_effect[name] is None for name in (
            "resolution_experiment_id", "resolution_experiment_version", "resolution_experiment_config_sha256",
            "resolution_invocation_id", "resolution_invocation_version", "resolution_intent_sha256", *native_cost._RESOLUTION,
        ))
        frame: list[JsonValue] = []
        for name in ("tenant_id", "budget_account_id", "budget_account_version", "reservation_id", "reservation_fingerprint",
                     "budget_subject_id", "budget_subject_version", "budget_subject_sha256", *native_cost._RESOLUTION):
            value = pending_cost[name]
            assert isinstance(value, (UUID, str, int))
            frame.append(str(value) if isinstance(value, UUID) else value)
        assert added_effect["effect_fingerprint"] == codec._domain_hash(
            "DAYU_STAGED_O32_MAX_EFFECT_V1", codec._canonical(frame),
        )
        _verify_cost_authority(admin, keys, pending_cost, genesis_commit, pending_cost)

        conflict_request = _bill_request(bill_writer, keys, receipt, pending=pending)
        v6._assert_rejected(
            bill_writer, _O31, {**conflict_request, "prior_sha": "f" * 64}, "23514", _O31_INVALID,
        )
        prior_created = pending["created_at"]
        assert isinstance(prior_created, datetime) and io_at < prior_created
        v6._assert_rejected(
            bill_writer, _O31, {**conflict_request, "observed_at": prior_created - one_tick}, "23514", _O31_INVALID,
        )
        assert _snapshot(admin, keys) == charged
        conflict = _commit_and_replay(bill_writer, _O31, conflict_request, monkeypatch)
        assert (conflict["bill_match_generation"], conflict["match_version"], conflict["source_kind"], conflict["billing_status"]) == (
            2, 2, "CONFLICT_RECEIPT", "CONFLICT",
        )
        for field in ("id", "version", "sha256"):
            assert conflict[f"prior_match_{field}"] == pending[f"match_{field}"]
        assert conflict["prior_billing_status"] == "PENDING"
        _check_bill(admin, conflict, conflict_request, receipt)
        two_bills = _snapshot(admin, keys)
        assert len(two_bills[_Q51]) == 2 and set(charged[_Q51]) < set(two_bills[_Q51])
        assert all(two_bills[name] == charged[name] for name in _TABLES if name != _Q51)

        conflict_cost_request = {**keys, "bill_match_generation": conflict["bill_match_generation"],
                                 "match_sha256": conflict["match_sha256"]}
        conflict_cost = _commit_and_replay(cost_writer, _O32, conflict_cost_request, monkeypatch)
        assert conflict_cost["cost_knowledge_commit_ordinal"] == 2
        assert (conflict_cost["cost_resolution_version"], conflict_cost["source_kind"],
                conflict_cost["effective_cost_basis"], conflict_cost["billing_status"]) == (
            2, "BILLING_SOURCE", "MAX", "CONFLICT",
        )
        for field in ("id", "version", "sha256"):
            assert conflict_cost[f"prior_cost_resolution_{field}"] == pending_cost[f"cost_resolution_{field}"]
            assert conflict_cost[f"billing_source_{field}"] == conflict[f"match_{field}"]
        assert conflict_cost["cost_resolution_id"] == pending_cost["cost_resolution_id"]
        assert conflict_cost["billing_source_generation"] == conflict["bill_match_generation"]
        assert conflict_cost["billing_source_status"] == "CONFLICT"
        assert (conflict_cost["prior_effective_charge_minor"], conflict_cost["effective_charge_minor"],
                conflict_cost["adjustment_minor"]) == (100, 100, 0)
        retained = _snapshot(admin, keys)
        assert all(retained[name] == charged[name] for name in (_Q26, _Q27, _Q28, _Q32))
        assert retained[_Q51] == two_bills[_Q51]
        assert len(retained[_Q52]) == 2 and set(charged[_Q52]) < set(retained[_Q52])
        assert len(retained[_Q86]) == 3 and set(charged[_Q86]) < set(retained[_Q86])
        _verify_cost_authority(admin, keys, pending_cost, genesis_commit, conflict_cost)
        _verify_cost_authority(admin, keys, conflict_cost, pending_cost, conflict_cost)

        assert _call(bill_writer, _O31, pending_request) == pending
        assert _call(cost_writer, _O32, pending_cost_request) == pending_cost
        assert _snapshot(admin, keys) == retained
