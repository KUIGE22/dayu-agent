"""为原 P1 测试连接真实 Job/ARC/O01 与受控 PRIMARY Q29/Q31。"""

from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from json import dumps, loads
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text

from dayu.contracts.agent_execution import RunOutcomeEnvelopeV1
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import JobClaim, JobEnqueueRequest, JobHandlerDescriptor, build_canonical_document
from dayu.investment.storage import postgres_agent_outcomes
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.migrations._f0_correlation_v2_sql import _CORRELATION_ACL, _CREATE, _FUNCTION_ACL
from dayu.investment.storage.migrations._f0_parent_security import (
    _OWNER_GRANTS,
    _POLICY_DDL,
    read_f0_parent_lock_only_ddl,
)
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment import test_b0_f0_outcome_owner as o01
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar
from tests.investment import test_agent_run_outcome_storage_contract as golden

Row = dict[str, SqlScalar]
_C9_FIXTURE = "c9-real-reservation-worktree-20261025/tests/investment/c9/sql_native"
_SEEDS = (
    ("provider_billing_accounts", "8cbdcb2d2c3d526937f968e368009d571ed35abe7f1e1e6f481501e1a88591f0"),
    ("model_pricing_snapshots", "a8362d5d4f9da0867612f6261837e0f8cdc79586344bd1040f3ab458ee340260"),
    ("model_budget_accounts", "6c4dd0e3628a5f4d78e17d1ba2daed19e048d7ccdda8adf0fedf54cb436b008b"),
    ("model_budget_reservations", "a1cf4cd9fc9bf381a44fe68115f34fb1e35d4030db70e489fbe78aab9a5370d4"),
)
_DESCRIPTOR = JobHandlerDescriptor(
    job_type="fixture_research_primary", payload_schema_name="fixture.research-primary", payload_schema_version=1,
    max_attempts=1, retry_base_seconds=1, retry_max_seconds=1, lease_duration_seconds=300,
)
_UNIT_FILTER = " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY)
_EVIDENCE = ("evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256")
_INSERT_INVOCATION = text("""
    INSERT INTO dayu_platform.agent_research_invocations
    SELECT r.* FROM pg_catalog.json_populate_record(NULL::dayu_platform.agent_research_invocations, CAST(:row AS json)) AS r
    RETURNING *
""")


def install_fixture_research_routines(conn: Connection) -> None:
    """参数为原 P1 管理连接。复用已验收 B1/O01 源和权限，数据库失配时传播异常。"""
    candidate = o01._SUCCESSOR.read_bytes()
    assert sha256(candidate).hexdigest() == o01._SUCCESSOR_SHA
    # 原 P1 已有 Q01、26 列 ARC 和原生父键。只安装供本隔离测试组合的例程与权限。
    for sql in (
        *_CREATE, *_FUNCTION_ACL, *_CORRELATION_ACL, _POLICY_DDL,
        *read_f0_parent_lock_only_ddl(), *_OWNER_GRANTS, candidate.decode(), o01._literal("acl", o01._ACL_SHA),
    ):
        conn.exec_driver_sql(sql, execution_options=archive._NO_PARAMETERS)


def enqueue_and_reserve(
    admin: Engine, app: Engine, unit: Row, *, run_name: str = "primary", deadline_after: timedelta = timedelta(minutes=5),
) -> Row:
    """参数为管理及应用引擎、Q12 键、合成运行名及截止间隔。真实入队、领取和保留 ARC，失配时抛异常。"""
    scope, claim = enqueue_research_claim(admin, app, unit, run_name=run_name, deadline_after=deadline_after)
    return reserve_research_claim(app, scope, claim)


def enqueue_research_claim(
    admin: Engine, app: Engine, unit: Row, *, run_name: str = "primary", deadline_after: timedelta = timedelta(minutes=5),
) -> tuple[TenantScope, JobClaim]:
    """输入隔离引擎及合成单元。返回应用范围与真实领取句柄，Job 失配时抛断言。"""
    tenant = unit["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.connect() as conn:
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    payload = build_canonical_document(
        {key: str(unit[key]) for key in phase._UNIT_KEY}, schema_name=_DESCRIPTOR.payload_schema_name,
        schema_version=_DESCRIPTOR.payload_schema_version,
    )
    principal = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-primary-research").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    receipt = store.enqueue(principal, JobEnqueueRequest(
        _DESCRIPTOR, f"research-primary:{unit['unit_id']}:{run_name}", payload,
        now - timedelta(seconds=1), now + deadline_after,
    ))
    claim = store.claim(principal, "synthetic-primary-research")
    assert claim is not None and claim.job_id == receipt.job_id and claim.payload == payload
    return principal, claim


def reserve_research_claim(app: Engine, scope: TenantScope, claim: JobClaim) -> Row:
    """由现有 B1 入口保留真实领取的 ARC。返回原生行，绑定失败时抛异常。"""
    tenant = UUID(scope.tenant_id.value)
    params = {"tenant": tenant, "job": claim.job_id, "attempt": claim.attempt_id,
              "fence": claim.lease.fence, "token": sha256(claim.lease.raw_token.encode()).hexdigest()}
    with app.begin() as conn:
        b1._set_tenant(conn, tenant)
        persisted = dict(conn.execute(text(b1._RESERVE), params).mappings().one())
        assert persisted["result_kind"] == "CREATED"
    return persisted


def _hash(label: str) -> str:
    """参数为固定合成标签。返回夹具摘要，非法标签编码时抛异常。"""
    return o01._domain_hash("FIXTURE_PRIMARY_RESEARCH_V1", label.encode())


def _outcome_parameters(arc: Row) -> Row:
    """参数为真实 ARC 返回行。绑定通用合成载荷到实际身份，类型不符时抛断言。"""
    tenant, job, correlation, attempt = (
        arc["tenant_id"], arc["job_run_id"], arc["id"], arc["original_invocation_attempt_id"],
    )
    assert isinstance(tenant, UUID) and isinstance(job, UUID) and isinstance(correlation, UUID)
    assert isinstance(attempt, UUID)
    host, fence, token = arc["reserved_host_run_id"], arc["original_invocation_attempt_fence"], arc[
        "original_invocation_attempt_token_sha256"
    ]
    assert isinstance(host, str) and isinstance(fence, int) and isinstance(token, str)
    sink = o01._domain_hash(o01._SINK_DOMAIN, o01._canonical({
        "schema_version": 1, "tenant_id": tenant.hex, "job_run_id": job.hex,
        "correlation_id": correlation.hex, "reserved_host_run_id": host,
    }))
    seed = golden._request()
    wire: dict[str, JsonValue] = loads(seed.envelope_bytes)
    wire.update(
        tenant_id=tenant.hex, job_run_id=job.hex, correlation_id=correlation.hex,
        reserved_host_run_id=host, sink_key_sha256=sink, original_attempt_id=attempt.hex,
        original_fence=fence, original_token_sha256=token, initial_completing_attempt_id=attempt.hex,
        initial_completing_fence=fence, initial_completing_token_sha256=token,
    )
    envelope = o01._canonical(wire)
    return {
        "tenant_id": tenant, "sink_key_sha256": sink, "job_run_id": job, "correlation_id": correlation,
        "reserved_host_run_id": host, "original_invocation_attempt_id": attempt,
        "original_invocation_attempt_fence": fence, "original_invocation_attempt_token_sha256": token,
        "completing_attempt_id": attempt, "completing_attempt_fence": fence, "completing_attempt_token_sha256": token,
        "host_outcome": seed.host_outcome.value, "envelope_bytes": envelope,
        "envelope_sha256": o01._domain_hash(o01._ENVELOPE_DOMAIN, envelope),
        "result_schema_name": seed.result_schema_name, "result_schema_version": seed.result_schema_version,
        "result_document_bytes": seed.result_document_bytes, "result_document_sha256": seed.result_document_sha256,
        "authorizing_attempt_id": attempt, "authorizing_fence": fence, "authorizing_token_sha256": token,
    }


def commit_generic_fixture(app: Engine, arc: Row, *, envelope: RunOutcomeEnvelopeV1 | None = None) -> Row:
    """通过原 O01 提交由真实 ARC 绑定的合成结果，并独立读回。"""
    request = _outcome_parameters(arc)
    if envelope is not None:
        assert envelope.sink_key_sha256 == request["sink_key_sha256"]
        request.update(
            host_outcome=envelope.host_invocation_outcome.value,
            envelope_bytes=envelope.canonical_envelope_bytes, envelope_sha256=envelope.envelope_sha256,
            result_schema_name=envelope.result_schema_name, result_schema_version=envelope.result_schema_version,
            result_document_bytes=envelope.result_canonical_bytes, result_document_sha256=envelope.result_sha256,
        )
    tenant = request["tenant_id"]
    assert isinstance(tenant, UUID)
    with app.begin() as conn:
        b1._set_tenant(conn, tenant)
        row = dict(conn.execute(o01._COMMIT, request).mappings().one())
    with app.begin() as conn:
        b1._set_tenant(conn, tenant)
        readback = dict(conn.execute(o01._READ, request).mappings().one())
        assert readback == row
        if envelope is not None:
            typed = postgres_agent_outcomes.decode_agent_run_outcome_row(readback)
            assert typed.envelope_bytes == envelope.canonical_envelope_bytes
            assert typed.result_document_bytes == envelope.result_canonical_bytes
    return row


def _seed_pricing_budget(
    conn: Connection, tenant: SqlScalar, now: datetime, currency: str, *, guarded_hold: bool,
    period_end: datetime,
) -> Row:
    """参数为隔离连接、租户、数据库时钟及币种。按指定期末写入归档的四组合成父行并返回 Q29 投影，写入失败时传播异常。"""
    account = uuid4()
    billing: Row = {
        "tenant_id": tenant, "provider_billing_account_id": account, "provider_account_version": 1,
        "provider_account_digest": _hash(f"billing:{account}"), "route_digest": _hash(f"route:{account}"),
    }
    model: Row = {"logical_model": "CONTROLLED_RESEARCH", "physical_model": "CONTROLLED_NO_PROVIDER"}
    pricing: Row = {"pricing_snapshot_id": uuid4(), "pricing_snapshot_version": 1, "pricing_snapshot_sha256": _hash("pricing")}
    budget: Row = {
        "budget_account_id": uuid4(), "budget_account_version": 1, "period_start": now - timedelta(days=1),
        "period_end": period_end, "currency": currency, "budget_policy_sha256": _hash("budget"),
    }
    hold: Row = {
        "reservation_id": uuid4(), "reservation_fingerprint": _hash("hold"), "budget_subject_id": uuid4(),
        "budget_subject_version": 1, "budget_subject_sha256": _hash("subject"),
    }
    rows: tuple[Row, ...] = (
        {**billing, "provider_code": "CONTROLLED_NO_NETWORK", "credential_owner_digest": _hash("no-credential"),
         "state": "ACTIVE", "row_version": 1, "created_at": now},
        {**billing, **model, **pricing, "currency": currency, "currency_minor_exponent": 2,
         "uncached_input_rate_per_million": 100, "cached_read_input_rate_per_million": 50,
         "cache_creation_input_rate_per_million": 100, "cache_creation_rate_mode": "SAME_AS_UNCACHED",
         "ordinary_output_rate_per_million": 200, "reasoning_rate_per_million": 200, "formula_version": 2,
         "effective_from": budget["period_start"], "effective_until": budget["period_end"],
         "config_source_sha256": _hash("pricing-config"), "state": "SEALED", "row_version": 1,
         "created_at": now, "sealed_at": now},
        {**billing, **budget, "currency_minor_exponent": 2, "limit_minor": 1_000_000, "terminal_charged_minor": 0,
         "applied_adjustment_minor": 0, "effective_committed_minor": 0 if guarded_hold else 100, "open_hold_minor": 100,
         "state": "ACTIVE", "freeze_reason": None, "row_version": 0, "created_at": now},
        {"tenant_id": tenant, **budget, **hold, "max_hold_minor": 100, "charged_minor": 0, "released_minor": 0,
         "state": "HOLD_COMMITTED", "row_version": 0, "created_at": now, "settled_at": None},
    )
    for (table, digest), row in zip(_SEEDS, rows, strict=True):
        frozen = archive._archived_sql(f"{_C9_FIXTURE}/seed-{table}.sql", digest)
        assert conn.exec_driver_sql(frozen.decode(), {"full_native_row": dumps(row, default=str)}).rowcount == 1
    return {**billing, **model, **pricing, **budget, **hold}


def seed_bound_research_invocation(
    conn: Connection, unit: Row, arc: Row, *,
    intent_digest: Callable[[Connection, Row], str] | None = None, guarded_hold: bool = False,
    budget_period_end_after: timedelta | None = None,
) -> Row:
    """用真实 Q12/ARC 键及可选的预算期末间隔持久化 BOUND Q29，数据库失败时传播异常。"""
    parent = dict(conn.execute(text(f"""
        SELECT {', '.join((*phase._UNIT_KEY, *_EVIDENCE))}, e.cost_base_currency
        FROM dayu_platform.quant_experiment_units u JOIN dayu_platform.quant_experiments e
        USING ({', '.join(phase._EXPERIMENT_KEY)}) WHERE {_UNIT_FILTER}
    """), unit).mappings().one())
    currency = parent.pop("cost_base_currency")
    now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(now, datetime) and isinstance(currency, str)
    assert parent["tenant_id"] == arc["tenant_id"] and arc["send_authority_state"] == "UNISSUED"
    budget_duration = timedelta(days=1) if budget_period_end_after is None else budget_period_end_after
    budgets = _seed_pricing_budget(
        conn, parent["tenant_id"], now, currency, guarded_hold=guarded_hold, period_end=now + budget_duration,
    )
    row: Row = {
        **parent, **budgets, "invocation_id": uuid4(), "invocation_version": 1, "intent_sha256": _hash("intent"),
        "role": "PRIMARY", "job_run_id": arc["job_run_id"], "correlation_id": arc["id"],
        "reserved_host_run_id": arc["reserved_host_run_id"],
        **{key: arc[key] for key in ("original_invocation_attempt_id", "original_invocation_attempt_fence",
                                     "original_invocation_attempt_token_sha256")},
        "model_policy_version": 1, "sink_key_sha256": _outcome_parameters(arc)["sink_key_sha256"], "binding_fingerprint": _hash("bound"),
        "state": "BOUND_HOLD_COMMITTED", "row_version": 0, "created_at": now,
    }
    if intent_digest is not None:
        row["intent_sha256"] = intent_digest(conn, row)
    return insert_fixture_invocation(conn, row)


def insert_fixture_invocation(conn: Connection, row: Row) -> Row:
    """参数为连接与合成 Q29 完整列。返回实际写入行，原生外键失配时传播异常。"""
    return dict(conn.execute(_INSERT_INVOCATION, {"row": dumps(row, default=str)}).mappings().one())


_READ_RESULT_PARENT = text("""
    SELECT q.tenant_id, r.invocation_id, r.invocation_version, r.intent_sha256,
           q.sink_key_sha256, q.envelope_sha256 AS generic_envelope_sha256,
           q.result_document_sha256 AS generic_result_document_sha256,
           q.original_invocation_attempt_id, q.completing_attempt_id, q.host_outcome,
           q.result_document_bytes AS result_bytes, q.committed_at,
           r.state AS parent_state, r.created_at AS parent_created_at,
           q.committed_at>=r.created_at AS parent_time_ordered
    FROM dayu_platform.agent_research_invocations r
    JOIN dayu_platform.agent_run_outcome_commits q ON (
        q.tenant_id, q.sink_key_sha256, q.job_run_id, q.correlation_id, q.reserved_host_run_id,
        q.original_invocation_attempt_id, q.original_invocation_attempt_fence, q.original_invocation_attempt_token_sha256
    ) = (
        r.tenant_id, r.sink_key_sha256, r.job_run_id, r.correlation_id, r.reserved_host_run_id,
        r.original_invocation_attempt_id, r.original_invocation_attempt_fence, r.original_invocation_attempt_token_sha256
    )
    WHERE (r.tenant_id, r.invocation_id, r.invocation_version, r.intent_sha256)
        = (:tenant_id, :invocation_id, :invocation_version, :intent_sha256)
""")


def seed_invocation_result(conn: Connection, invocation: Row, *, usage_observation_sha256: str | None = None) -> Row:
    """参数为管理连接和 Q29 键。复制同一真实 Q01 的原字节并插入合成 Q31，外键错误时传播异常。"""
    row = conn.execute(_READ_RESULT_PARENT, invocation).mappings().one_or_none()
    assert row is not None, "Missing exact Q29/O01 research parents"
    parent: Row = dict(row)
    assert parent.pop("parent_state") == "BOUND_HOLD_COMMITTED", "Unexpected Q29 parent state"
    created_at = parent.pop("parent_created_at")
    assert parent.pop("parent_time_ordered") is True, (
        f"O01 committed_at={parent['committed_at']!s} precedes Q29 created_at={created_at!s}"
    )
    raw = parent["result_bytes"]
    assert isinstance(raw, bytes) and len(raw) <= 65_536
    if usage_observation_sha256 is None:
        assert parent["host_outcome"] == "NO_SEND_PROVEN"
        usage_observation_sha256 = _hash("synthetic-no-provider-usage")
    else:
        assert parent["host_outcome"] == "RESULT_COMMITTED"
    result: Row = {
        **parent, "result_id": uuid4(), "result_version": 1, "usage_observation_sha256": usage_observation_sha256,
        "consumption_disposition": "USABLE",
    }
    result["result_sha256"] = o01._domain_hash("FIXTURE_PRIMARY_Q31_RESULT_V1", o01._canonical({
        key: value.hex() if isinstance(value, bytes) else str(value) if isinstance(value, (UUID, datetime)) else value
        for key, value in result.items()
    }))
    names = ", ".join(result)
    binds = ", ".join(f":{column}" for column in result)
    return dict(conn.execute(text(f"""
        INSERT INTO dayu_platform.agent_research_invocation_results ({names}) VALUES ({binds}) RETURNING *
    """), result).mappings().one())
