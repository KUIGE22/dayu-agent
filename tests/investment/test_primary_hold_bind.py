"""用独立合成行和固定 C2 黄金摘要复核 PRIMARY 下层调用。"""

from base64 import b64encode
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from json import dumps, loads
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from psycopg import ClientCursor, Connection as PsycopgConnection, Cursor as PsycopgCursor, Error as PsycopgError
from psycopg.pq import TransactionStatus
from sqlalchemy import Connection, Engine, RootTransaction
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain import agent_jobs as c2
from dayu.investment.domain.configured_pricing import build_configured_pricing_document
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AgentRunCorrelation,
    CanonicalJobDocument,
    CorrelationState,
    JobEnqueueRequest,
    JobHandlerDescriptor,
    JobLeaseHandle,
    JsonValue,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from dayu.investment.domain.primary_hold_bind import (
    PrimaryHoldBindCommitUnknownError,
    PrimaryHoldBindDeliveryV1,
    PrimaryHoldBindIdentityConflictError,
    PrimaryHoldBindInputError,
    PrimaryHoldBindNotAuthorizedError,
    PrimaryHoldBindRepositoryError,
    _decode_delivery,
    _hold_identity,
)
from dayu.investment.storage import postgres_primary_hold_bind as storage

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_NOW = _EPOCH + timedelta(microseconds=1_700_000_000_000_000)
_LOWER = _NOW - timedelta(seconds=100)
_UPPER = _NOW + timedelta(seconds=200)
_DEADLINE = _NOW + timedelta(seconds=120)
_SYNTHETIC_TOKEN = "2" * 64
_SUBJECT_SHA = "0f4d29c1c0412ca4247dd77e6481db180c24725638609ba918155b9c91d7e48f"
_INVOCATION = UUID(hex="49c5dae8ab488987b05c0255c37cbd89")
_RESERVATION = UUID(hex="cdb2a84f6fbb82249c7c14337e2ea966")
_EVENT_SHA = "e31f871db97ca566c2f5b0bf43f142934d1f7f7af1520265e108060240c855e8"
_POLICY_SHA = "5a7eb23799d15fe3aa6cc0c94c992c28cb719c58535f0051eac5970b9b339ace"
_POLICY_BARE = "48d2eb383d3f94f785d7beb7cbc59d80b382bef2f91f9bd641890ccfa3d1d8eb"
_EVENT_PREFIX = b"dayu.agent.invocation-binding/v1\0"
_GRANT_SCHEMA = "investment.staged-primary-hold-bind-grant"
_PAYLOAD_SCHEMA = "fixture.research-primary"
_POLICY_SCHEMA = "investment.staged-primary-budget-policy"


@dataclass(frozen=True, slots=True)
class _Witness:
    """保留主机测试用的原审批、实体、领取和真实原生值形状。"""

    delivery: PrimaryHoldBindDeliveryV1
    scope: TenantScope
    lease: JobLeaseHandle = field(repr=False)
    correlation: AgentRunCorrelation
    plan: c2.StaticAgentJobPlanV1
    row: dict[str, storage._DbValue]


def _digest(label: str) -> str:
    """生成与独立证据中相同的合成占位摘要。

    Args:
        label: 合成占位字段的固定标签。
    Returns:
        稳定的合成 SHA-256。
    Raises:
        无。
    """
    return sha256(f"synthetic-primary-hold-bind-golden/tenant-a-positive/{label}".encode()).hexdigest()


def _compact(data: JsonValue) -> bytes:
    """独立编码规范 JSON 候选，以便交叉比对库。

    Args:
        data: 测试预期的具名 JSON 值。
    Returns:
        预期紧凑 UTF-8 字节。
    Raises:
        TypeError：测试值不属于允许的 JSON 类型。
    """
    return dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _framed_sha(domain: str, *parts: bytes | str | int) -> str:
    """独立计算阶段黄金用的带长度前像。

    Args:
        domain: 阶段冻结的 ASCII 域。
        parts: 按合同顺序排列的原字节或 ASCII 标量。
    Returns:
        合成前像的精确 SHA-256。
    Raises:
        UnicodeError：测试帧输入不符合 ASCII。
    """
    raw = (part if type(part) is bytes else str(part).encode("ascii") for part in (domain, *parts))
    return sha256(b"".join(str(len(part)).encode("ascii") + b":" + part for part in raw)).hexdigest()


def _domain(domain: str, body: bytes) -> str:
    """计算既有 C2 域哈希。

    Args:
        domain: 阶段冻结的 ASCII 域。
        body: 不含域前缀的原内容字节。
    Returns:
        原 C2 域哈希。
    Raises:
        UnicodeError：固定域非法。
    """
    return sha256(domain.encode("ascii") + b"\0" + body).hexdigest()


def _node(document: CanonicalJobDocument) -> dict[str, JsonValue]:
    """复用标准 Base64 包装原 C2 文档。

    Args:
        document: 测试保留的原 C2 文档。
    Returns:
        原 C2 文档的四字段模型。
    Raises:
        无。
    """
    return {
        "schema_name": document.schema_name, "schema_version": document.schema_version,
        "canonical_bytes": b64encode(document.canonical_bytes).decode("ascii"), "sha256": document.sha256,
    }


def _epoch_us(value: datetime) -> int:
    """返回独立的精确时间戳微秒。

    Args:
        value: 待检查或转换的指定输入。
    Returns:
        从 Unix 起点计算的整数微秒。
    Raises:
        无。
    """
    return (value - _EPOCH) // timedelta(microseconds=1)


def _inputs() -> tuple[PrimaryHoldBindDeliveryV1, TenantScope, JobLeaseHandle, AgentRunCorrelation,
                       c2.StaticAgentJobPlanV1, dict[str, JsonValue]]:
    """构造和批准黄金主样本相同的合成原 schema 输入。

    Args:
        无。
    Returns:
        合成原审批、scope、lease、ARC、static 及独立批准值。
    Raises:
        AssertionError 或 ValueError：合成黄金输入漂移。
    """
    tenant, job, arc, attempt, definition, provider, price_id, budget_id = (UUID(int=i) for i in range(1, 9))
    e: dict[str, JsonValue] = {"experiment_id": UUID(int=10).hex, "experiment_version": 1,
                               "experiment_config_sha256": _digest("experiment-config")}
    d: dict[str, JsonValue] = {"decision_batch_id": UUID(int=11).hex, "decision_batch_version": 1,
                               "decision_batch_sha256": _digest("decision-batch")}
    u: dict[str, JsonValue] = {"unit_id": UUID(int=12).hex, "unit_version": 1, "unit_sha256": _digest("unit"),
                               "candidate_id": UUID(int=13).hex, "security_id": UUID(int=14).hex}
    i: dict[str, JsonValue] = {"input_snapshot_id": UUID(int=15).hex, "input_snapshot_version": 1,
                               "input_snapshot_sha256": _digest("input")}
    v: dict[str, JsonValue] = {"evidence_bundle_id": UUID(int=16).hex, "evidence_bundle_version": 1,
                               "evidence_bundle_sha256": _digest("evidence")}
    policy = build_canonical_document({
        "schema_name": _POLICY_SCHEMA, "schema_version": 1, "max_provider_requests": 1,
        "admission_upper_bound_minor": "100", "currency": "USD", "currency_minor_exponent": 2,
    }, schema_name=_POLICY_SCHEMA, schema_version=1)
    assert policy.sha256 == _POLICY_BARE
    budget: dict[str, JsonValue] = {
        "budget_account_id": budget_id.hex, "budget_account_version": 1, "currency": "USD",
        "period_start_utc_us": _epoch_us(_LOWER), "period_end_utc_us": _epoch_us(_UPPER), "budget_policy_sha256": _POLICY_SHA,
    }
    route: dict[str, str | int] = {
        "provider_billing_account_id": provider.hex, "provider_account_version": 1,
        "provider_account_digest": _digest("provider-account"), "route_digest": _digest("route"),
        "provider_code": "synthetic", "logical_model": '测试"模型', "physical_model": "影子\\路由",
        "currency_minor_exponent": 2,
    }
    price = build_configured_pricing_document({
        **route, "tenant_id": tenant.hex, "pricing_snapshot_id": price_id.hex, "pricing_snapshot_version": 1,
        "currency": "USD", "uncached_input_rate_per_million": "1.250000000000000000",
        "cached_read_input_rate_per_million": "0.250000000000000000",
        "cache_creation_input_rate_per_million": "1.250000000000000000",
        "cache_creation_rate_mode": "SAME_AS_UNCACHED", "ordinary_output_rate_per_million": "2.000000000000000000",
        "reasoning_rate_per_million": "3.000000000000000000", "formula_version": 2,
        "effective_from_utc_us": _epoch_us(_LOWER), "effective_until_utc_us": _epoch_us(_UPPER),
        "config_source_sha256": sha256(b"synthetic O19/O20 price source \x00\xff\r\n").hexdigest(),
    })
    pricing: dict[str, JsonValue] = {"pricing_snapshot_id": price_id.hex, "pricing_snapshot_version": 1,
                                     "pricing_snapshot_sha256": price.sha256}
    accepted = {
        f"accepted_{name}_snapshot": _node(build_canonical_document(
            {"name": f"synthetic {name}", "scenario": "tenant-a-positive"},
            schema_name=f"example.synthetic.{name}", schema_version=1,
        ))
        for name in ("model", "prompt", "schema")
    }
    accepted["accepted_budget_policy_snapshot"] = _node(policy)
    fields: dict[str, JsonValue] = {
        "tenant_id": tenant.hex, "experiment": e, "decision_batch": d, "unit": u, "input_snapshot": i,
        "evidence_bundle": v, "pricing_snapshot": pricing, "budget_account": budget, **route, **accepted,
        "model_policy_version": 1, "execution_contract_sha256": _digest("execution-contract"), "toolset_sha256": _digest("toolset"),
    }
    grant = build_canonical_document(fields, schema_name=_GRANT_SCHEMA, schema_version=1)
    payload_fields = {key: str(UUID(str(value))) if key.endswith("_id") else str(value)
                      for key, value in {"tenant_id": tenant.hex, **e, **d, **u}.items()}
    payload = build_canonical_document(
        {**payload_fields, "approved_grant_sha256": grant.sha256}, schema_name=_PAYLOAD_SCHEMA, schema_version=1,
    )
    descriptor = JobHandlerDescriptor("fixture_research_primary", _PAYLOAD_SCHEMA, 1, 1, 1, 1, 300)
    idem = f"synthetic-hold-bind-golden/tenant-a-positive/{UUID(int=12).hex}"
    enqueue = JobEnqueueRequest(descriptor, idem, payload, _NOW - timedelta(seconds=30), _DEADLINE)
    fingerprint = job_enqueue_request_fingerprint(enqueue)
    delivery = PrimaryHoldBindDeliveryV1(
        tenant, job, idem, definition, descriptor, payload, fingerprint, grant, enqueue.available_at, enqueue.deadline_at,
    )
    static = c2.parse_static_plan_body_v1(_compact({
        "schema_version": 1, "tenant_id": tenant.hex, "job_run_id": job.hex, "definition_id": definition.hex,
        "registered_descriptor": {"job_type": descriptor.job_type, "payload_schema_name": _PAYLOAD_SCHEMA,
                                  "payload_schema_version": 1, "max_attempts": 1, "retry_base_seconds": 1,
                                  "retry_max_seconds": 1, "lease_duration_seconds": 300},
        "payload": _node(payload), "request_fingerprint": fingerprint, "experiment": e, "decision_batch": d, "unit": u,
        **accepted, "accepted_pricing_snapshot": _node(price),
    }))
    tenant_id = TenantId(str(tenant))
    scope = Principal(tenant_id=tenant_id, user_id="synthetic").to_scope()
    lease = JobLeaseHandle(tenant_id, job, attempt, 1, _SYNTHETIC_TOKEN, _NOW - timedelta(seconds=10),
                           _NOW + timedelta(seconds=290))
    correlation = AgentRunCorrelation(
        arc, tenant_id, job, attempt, idem, f"run_{attempt.hex}", CorrelationState.RESERVED,
        None, None, _NOW - timedelta(seconds=5), _NOW - timedelta(seconds=5), 1,
    )
    return delivery, scope, lease, correlation, static, fields


def _synthesized_rows(delivery: PrimaryHoldBindDeliveryV1, lease: JobLeaseHandle, arc: AgentRunCorrelation,
                      plan: c2.StaticAgentJobPlanV1, wire: dict[str, JsonValue]) -> dict[str, storage._DbValue]:
    """独立构造 PostgreSQL 的五个物理投影，不复用待测试的写入返回组装。

    Args:
        delivery: 受信组合根冻结的原 Delivery。
        lease: 原非持久领取句柄。
        arc: 测试生成的真实类型 ARC 关联。
        plan: 调用者持有的完整原 C2 静态计划。
        wire: 独立生成的具名批准键。
    Returns:
        可按原生形状投给仓储的合成五表投影。
    Raises:
        AssertionError 或 ValueError：独立黄金输入或输出投影漂移。
    """
    approved = _decode_delivery(delivery)
    tenant = delivery.tenant_id
    e, d, u = (wire[key] for key in ("experiment", "decision_batch", "unit"))
    assert isinstance(e, dict) and isinstance(d, dict) and isinstance(u, dict)
    budget, evidence, pricing, inp = (wire[key] for key in ("budget_account", "evidence_bundle", "pricing_snapshot", "input_snapshot"))
    assert isinstance(budget, dict) and isinstance(evidence, dict) and isinstance(pricing, dict) and isinstance(inp, dict)
    mb = _compact(budget)
    subject_id = UUID(int=12)
    hold_sha = _framed_sha("dayu.investment.staged-primary-hold-reservation/v1", tenant.hex, mb, subject_id.hex, 1,
                           _SUBJECT_SHA, _INVOCATION.hex, 1, _RESERVATION.hex, 100)
    effect_sha = _framed_sha("dayu.investment.staged-primary-hold-effect/v1", tenant.hex, mb, subject_id.hex, 1,
                             _SUBJECT_SHA, _RESERVATION.hex, hold_sha, 0, "HOLD_COMMITTED", 100)
    reservation: dict[str, JsonValue] = {"reservation_id": _RESERVATION.hex, "reservation_fingerprint": hold_sha}
    sink_ctx: dict[str, JsonValue] = {
        "schema_version": 1, "tenant_id": tenant.hex, "job_run_id": lease.job_id.hex, "correlation_id": arc.id.hex,
        "reserved_host_run_id": arc.reserved_host_run_id,
    }
    sink = _domain("dayu.agent.sink-key/v1", _compact(sink_ctx))
    auth: dict[str, JsonValue] = {
        **sink_ctx, "original_attempt_id": lease.attempt_id.hex, "current_attempt_id": lease.attempt_id.hex,
        "transaction_now_utc_us": _epoch_us(_NOW), "deadline_at_utc_us": _epoch_us(_DEADLINE),
        "host_timeout_ms": 90_000, "start_dispatch_version": 0,
    }
    auth["authorization_decision_sha256"] = _domain("dayu.agent.authorization-decision/v1", _compact(auth))
    intent: dict[str, JsonValue] = {
        **sink_ctx, "original_attempt_id": lease.attempt_id.hex, "invocation_id": _INVOCATION.hex, "invocation_version": 1,
        "experiment": e, "decision_batch": d, "unit": u, "input_snapshot": inp, "evidence_bundle": evidence,
        "execution_contract_sha256": _digest("execution-contract"), "toolset_sha256": _digest("toolset"),
        "prompt_snapshot_sha256": plan.accepted_prompt_snapshot.sha256,
        "schema_snapshot_sha256": plan.accepted_schema_snapshot.sha256, "model_snapshot_sha256": plan.accepted_model_snapshot.sha256,
        "pricing_snapshot": pricing, "budget_account": budget, "reservation": reservation, "sink_key_sha256": sink,
        "static_plan_sha256": plan.static_plan_sha256, "request_fingerprint": plan.request_fingerprint,
    }
    intent["intent_idempotency_fingerprint"] = _domain("dayu.agent.intent-idempotency/v1", _compact(intent))
    intent_body = _compact(intent)
    intent_sha = _domain("dayu.agent.invocation-intent/v1", intent_body)
    event_bytes = _EVENT_PREFIX + _compact({
        "schema_version": 1, "authorized_run": auth, "invocation_id": _INVOCATION.hex, "invocation_version": 1,
        "budget_account": budget, "reservation": reservation, "sink_key_sha256": sink,
        "intent_canonical_bytes": b64encode(intent_body).decode("ascii"), "intent_sha256": intent_sha,
    })
    assert sha256(event_bytes).hexdigest() == _EVENT_SHA
    pa: dict[str, storage._DbValue] = {
        "provider_billing_account_id": UUID(int=6), "provider_account_version": 1,
        "provider_account_digest": _digest("provider-account"), "route_digest": _digest("route"),
    }
    mb_physical: dict[str, storage._DbValue] = {
        "tenant_id": tenant, "budget_account_id": UUID(int=8), "budget_account_version": 1,
        "budget_policy_sha256": _POLICY_SHA, "currency": "USD", "period_start": _LOWER, "period_end": _UPPER,
    }
    hold_key: dict[str, storage._DbValue] = {
        **mb_physical, "reservation_id": _RESERVATION, "reservation_fingerprint": hold_sha,
        "budget_subject_id": subject_id, "budget_subject_version": 1, "budget_subject_sha256": _SUBJECT_SHA,
    }
    invoke_key: dict[str, storage._DbValue] = {
        "tenant_id": tenant, "invocation_id": _INVOCATION, "invocation_version": 1, "intent_sha256": intent_sha,
    }
    invocation: dict[str, storage._DbValue] = {
        **hold_key, **invoke_key, **pa, "role": "PRIMARY", "job_run_id": lease.job_id, "correlation_id": arc.id,
        "reserved_host_run_id": arc.reserved_host_run_id, "original_invocation_attempt_id": lease.attempt_id,
        "original_invocation_attempt_fence": 1, "original_invocation_attempt_token_sha256": sha256(_SYNTHETIC_TOKEN.encode()).hexdigest(),
        "model_policy_version": 1, "pricing_snapshot_id": UUID(int=7), "pricing_snapshot_version": 1,
        "pricing_snapshot_sha256": plan.accepted_pricing_snapshot.sha256, "logical_model": approved.route.logical_model,
        "physical_model": approved.route.physical_model, "sink_key_sha256": sink, "binding_fingerprint": _EVENT_SHA,
        "state": "BOUND_HOLD_COMMITTED", "row_version": 0, "created_at": _NOW,
        **dict.fromkeys(storage._ISSUED_SUFFIX),
    }
    for key, value in {**e, **d, **u, **evidence}.items():
        assert type(value) in (str, int)
        assert isinstance(value, (str, int))
        invocation[key] = UUID(hex=str(value)) if key.endswith("_id") else value
    rows: dict[str, dict[str, storage._DbValue]] = {
        "account": {**mb_physical, **pa, "currency_minor_exponent": 2, "limit_minor": Decimal(1000),
                    "terminal_charged_minor": Decimal(0), "applied_adjustment_minor": Decimal(0),
                    "effective_committed_minor": Decimal(0), "open_hold_minor": Decimal(100),
                    "state": "ACTIVE", "freeze_reason": None, "row_version": 1, "created_at": _LOWER},
        "hold": {**hold_key, "max_hold_minor": Decimal(100), "charged_minor": Decimal(0), "released_minor": Decimal(0),
                 "state": "HOLD_COMMITTED", "row_version": 0, "created_at": _NOW, "settled_at": None},
        "effect": {**hold_key, "amount_minor": Decimal(100), "effect_kind": "HOLD_COMMITTED", "effect_ordinal": 0,
                   "effect_fingerprint": effect_sha, **dict.fromkeys(storage._RESOLUTION_SUFFIX), "created_at": _NOW},
        "invocation": invocation,
        "event": {**invoke_key, "event_ordinal": 0, "event_kind": "BOUND", "event_sha256": _EVENT_SHA,
                  "event_bytes": event_bytes, "occurred_at": _NOW},
    }
    assert all(set(rows[role]) == {name for name, _, _ in spec} for role, _, spec in storage._COMPOSITES)
    return {
        **{f"{role}__{name}": rows[role][name] for role, _, spec in storage._COMPOSITES for name, _, _ in spec},
        "result_kind": "BOUND",
    }


@pytest.fixture
def witness() -> _Witness:
    """使用完全合成、可逐字比对的主机可执行审批见证。

    Args:
        无。
    Returns:
        可用于主机验收的合成原输入和五表投影。
    Raises:
        AssertionError 或 ValueError：合成数据失配。
    """
    delivery, scope, lease, arc, plan, wire = _inputs()
    return _Witness(delivery, scope, lease, arc, plan, _synthesized_rows(delivery, lease, arc, plan, wire))


@dataclass(frozen=True, slots=True)
class _Io:
    """保留测试层可观察的 Engine、根事务和驱动。"""

    engine: MagicMock
    connection: MagicMock
    driver: MagicMock
    transaction: MagicMock


def _fake_io(witness: _Witness) -> _Io:
    """测试实际 adapter 的所有分支，不启动网络或数据库。

    Args:
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        可观察的假 Engine、独占连接、驱动和事务。
    Raises:
        无。
    """
    engine = MagicMock(spec=Engine)
    conn = MagicMock(spec=Connection)
    driver = MagicMock(spec=PsycopgConnection)
    transaction = MagicMock(spec=RootTransaction)
    login = storage._LOGIN_PREFIX + witness.delivery.tenant_id.hex
    engine.dialect = MagicMock()
    engine.dialect.name = "postgresql"
    engine.dialect.driver = "psycopg"
    engine.hide_parameters = True
    engine.echo = False
    engine.connect.return_value = conn
    conn.engine = engine
    conn.connection.driver_connection = driver
    conn.in_transaction.return_value = False
    conn.in_nested_transaction.return_value = False
    conn.get_transaction.return_value = transaction
    transaction.is_active = True
    driver.autocommit = False
    driver.cursor_factory = PsycopgCursor
    driver.info.transaction_status = TransactionStatus.IDLE
    checks = MagicMock()
    checks.one.return_value = ("0", "0", "read committed", "off", "on", "origin", 0)
    identity = MagicMock()
    identity.one.side_effect = [(login, login), (login, storage._EXECUTOR)]
    sql = MagicMock()
    conn.exec_driver_sql.side_effect = [checks, identity, sql, identity, sql, sql]
    tenant = MagicMock()
    tenant.scalar_one.return_value = str(witness.delivery.tenant_id)
    bound = MagicMock()
    bound.mappings.return_value.one.return_value = witness.row
    conn.execute.side_effect = [tenant, bound]

    def begin() -> MagicMock:
        """让适配器后续检查看到一次已开启的拥有事务。

        Args:
            无。
        Returns:
            模拟的单个固定根事务。
        Raises:
            无。
        """
        driver.info.transaction_status = TransactionStatus.INTRANS
        return transaction

    conn.begin.side_effect = begin
    return _Io(engine, conn, driver, transaction)


def _bind(io: _Io, witness: _Witness) -> storage.PrimaryHoldBindResultV1:
    """调用真正的 adapter 并以测试 Engine 留存所有可观察步骤。

    Args:
        io: 测试中的 Engine、租用连接与根事务观测。
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        真实仓储生成并已调用根 COMMIT 的绑定结果。
    Raises:
        阶段安全异常：模拟的前置、返回投影或提交被拒。
    """
    store = storage.PostgresPrimaryHoldBindStore(io.engine, (witness.delivery,))
    return store.bind(witness.scope, witness.lease, correlation=witness.correlation, static_plan=witness.plan)


def test_primary_hold_bind_golden_projection_and_owned_commit(witness: _Witness) -> None:
    """逐一比对既有 C2 与新 R2 黄金身份并证明只执行一次 owned commit。

    Args:
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        无。
    Raises:
        AssertionError：任一可观察执行顺序、形状或错误失配。
    """
    approved = _decode_delivery(witness.delivery)
    identity = _hold_identity(witness.delivery.tenant_id, witness.delivery.job_run_id, witness.correlation.id, approved)
    assert (identity.subject_sha256, identity.invocation_id, identity.reservation.reservation_id) == (
        _SUBJECT_SHA, _INVOCATION, _RESERVATION,
    )
    io = _fake_io(witness)
    result = _bind(io, witness)
    assert result.bound.binding_fingerprint == _EVENT_SHA and result.occurred_at == _NOW
    assert result.hold_minor == 100 and result.hold_effect_fingerprint == identity.effect_fingerprint
    assert result.result_kind == "BOUND"
    io.engine.connect.assert_called_once()
    io.transaction.commit.assert_called_once()
    io.connection.close.assert_called_once()
    io.connection.rollback.assert_not_called()
    assert io.connection.execute.call_count == 2
    assert io.connection.execute.call_args.args[0] is storage._BIND_ENTRY


@pytest.mark.parametrize("problem", ("client_cursor", "autocommit", "prior_transaction", "missing_guc",
                                     "nonzero_guc", "nonzero_error_guc", "wrong_role", "wrong_login"))
def test_primary_hold_bind_transport_denies_before_credential_bind(witness: _Witness, problem: str) -> None:
    """所有不安全预检必须在任何 lower 凭据参数被解释前拒绝。

    Args:
        witness: 已固定的合成测试审批和原五表行。
        problem: 待模拟的不安全前置。
    Returns:
        无。
    Raises:
        AssertionError：任一可观察执行顺序、形状或错误失配。
    """
    io = _fake_io(witness)
    checks, identity, *_ = list(io.connection.exec_driver_sql.side_effect)
    error: type[Exception] = PrimaryHoldBindRepositoryError
    if problem == "client_cursor":
        io.driver.cursor_factory = ClientCursor
    elif problem == "autocommit":
        io.driver.autocommit = True
    elif problem == "prior_transaction":
        io.connection.in_transaction.return_value = True
    elif problem in ("missing_guc", "nonzero_guc", "nonzero_error_guc"):
        values = {"missing_guc": (None, "0"), "nonzero_guc": ("-1", "0"), "nonzero_error_guc": ("0", "128")}
        checks.one.return_value = (*values[problem], "read committed", "off", "on", "origin", 0)
        io.connection.exec_driver_sql.side_effect = [checks]
    else:
        login = storage._LOGIN_PREFIX + witness.delivery.tenant_id.hex
        identity.one.side_effect = [(login, login), (login, "other_role")] if problem == "wrong_role" else [("foreign", "foreign")]
        sql = MagicMock()
        io.connection.exec_driver_sql.side_effect = [checks, identity, sql, identity]
        error = PrimaryHoldBindNotAuthorizedError
    with pytest.raises(error) as refused:
        _bind(io, witness)
    assert refused.value.__context__ is None
    io.connection.execute.assert_not_called()
    io.connection.rollback.assert_called_once()
    io.connection.close.assert_called_once()
    io.transaction.commit.assert_not_called()


@pytest.mark.parametrize("field,value", (
    ("account__period_end", _NOW), ("account__open_hold_minor", Decimal("99")), ("account__created_at", _UPPER),
    ("hold__max_hold_minor", 100), ("hold__charged_minor", Decimal("1")), ("hold__settled_at", _NOW),
    ("effect__effect_fingerprint", "f" * 64), ("effect__effect_ordinal", True), ("effect__cost_resolution_id", UUID(int=99)),
    ("invocation__route_digest", "f" * 64), ("invocation__original_invocation_attempt_fence", 2),
    ("invocation__send_authority_id", UUID(int=77)), ("invocation__created_at", _UPPER),
    ("event__event_ordinal", 1), ("event__event_bytes", b"not a bound event"), ("result_kind", "CREATED"),
))
def test_primary_hold_bind_rejects_changed_physical_response(
    witness: _Witness, field: str, value: storage._DbValue,
) -> None:
    """原 lower 五行的错误形状、授权后缀或主键变造不得提交。

    Args:
        witness: 已固定的合成测试审批和原五表行。
        field: 指定的原物理输出列。
        value: 待检查或转换的指定输入。
    Returns:
        无。
    Raises:
        AssertionError：任一可观察执行顺序、形状或错误失配。
    """
    witness.row[field] = value
    io = _fake_io(witness)
    with pytest.raises(PrimaryHoldBindRepositoryError):
        _bind(io, witness)
    assert io.connection.execute.call_count == 2
    io.transaction.commit.assert_not_called()
    io.connection.rollback.assert_called_once()


def test_primary_hold_bind_commit_unknown_and_replay(witness: _Witness) -> None:
    """连接异常脱敏，下一次调用只承认同一个受批准 binding。

    Args:
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        无。
    Raises:
        AssertionError：任一可观察执行顺序、形状或错误失配。
    """
    first = _fake_io(witness)
    first.transaction.commit.side_effect = OSError(_SYNTHETIC_TOKEN)
    with pytest.raises(PrimaryHoldBindCommitUnknownError) as lost:
        _bind(first, witness)
    assert _SYNTHETIC_TOKEN not in str(lost.value) and lost.value.__context__ is None
    assert first.connection.execute.call_count == 2
    first.transaction.commit.assert_called_once()
    first.connection.rollback.assert_called_once()
    first.connection.close.assert_called_once()
    witness.row["result_kind"] = "EXACT_REPLAY"
    replay = _bind(_fake_io(witness), witness)
    assert replay.result_kind == "EXACT_REPLAY" and replay.bound.binding_fingerprint == _EVENT_SHA


def test_primary_hold_bind_spliced_delivery_refuses_without_engine_checkout(witness: _Witness) -> None:
    """前驱和授权原件失配在打开会话之前封闭。

    Args:
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        无。
    Raises:
        AssertionError：任一可观察执行顺序、形状或错误失配。
    """
    io = _fake_io(witness)
    for invalid in (
        replace(witness.delivery, payload=replace(witness.delivery.payload, sha256="a"*64)),
        replace(witness.delivery, original_available_at=witness.delivery.original_available_at + timedelta(seconds=1)),
        replace(witness.delivery, deadline_at=witness.delivery.deadline_at + timedelta(seconds=1)),
    ):
        with pytest.raises(PrimaryHoldBindInputError):
            storage.PostgresPrimaryHoldBindStore(io.engine, (invalid,))
    store = storage.PostgresPrimaryHoldBindStore(io.engine, (witness.delivery,))
    bad_arc = replace(witness.correlation, idempotency_key="unapproved-other-job")
    with pytest.raises(PrimaryHoldBindIdentityConflictError):
        store.bind(witness.scope, witness.lease, correlation=bad_arc, static_plan=witness.plan)
    io.engine.connect.assert_not_called()


def test_primary_hold_bind_historical_issued_authority_has_independent_fence(witness: _Witness) -> None:
    """历史 BOUND 保持原领取 fence，原 R3 issuance 使用固定 fence=1。

    Args:
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        无。
    Raises:
        AssertionError：任一可观察执行顺序、形状或错误失配。
    """
    lease = replace(witness.lease, fence=7)
    witness = replace(witness, lease=lease)
    sink = witness.row["invocation__sink_key_sha256"]
    assert isinstance(sink, str)
    request_sha = _framed_sha(
        "BOUND_AGENT_SEND_AUTHORITY_REQUEST_V1", 1, str(witness.delivery.tenant_id), lease.job_id.hex,
        lease.attempt_id.hex, lease.fence, sha256(_SYNTHETIC_TOKEN.encode()).hexdigest(), witness.correlation.id.hex,
        witness.correlation.reserved_host_run_id, _INVOCATION.hex, 1, sink, _EVENT_SHA, 90_000,
    )
    issued, expires = _NOW + timedelta(seconds=1), _NOW + timedelta(seconds=2)
    authority_id = UUID(int=41)
    authority_sha = _framed_sha(
        "PROVIDER_SEND_AUTHORITY_V1", request_sha, 1, witness.correlation.id.hex,
        witness.correlation.reserved_host_run_id, authority_id.hex, 1, _epoch_us(expires), 0, sink,
        _EVENT_SHA, _epoch_us(issued),
    )
    witness.row.update({
        "result_kind": "EXACT_REPLAY",
        "invocation__state": "SEND_AUTHORITY_ISSUED",
        "invocation__row_version": 1,
        "invocation__original_invocation_attempt_fence": lease.fence,
        "invocation__send_authority_id": authority_id,
        "invocation__send_authority_fence": lease.fence,
        "invocation__send_authority_issued_at": issued,
        "invocation__send_authority_expires_at": expires,
        "invocation__send_authority_request_fingerprint": request_sha,
        "invocation__send_authority_fingerprint": authority_sha,
        "invocation__authority_sink_key_sha256": sink,
        "invocation__start_dispatch_version": 0,
    })
    forged = _fake_io(witness)
    with pytest.raises(PrimaryHoldBindRepositoryError):
        _bind(forged, witness)
    forged.transaction.commit.assert_not_called()
    witness.row["invocation__send_authority_fence"] = 1
    accepted = _bind(_fake_io(witness), witness)
    assert accepted.result_kind == "EXACT_REPLAY" and accepted.bound.binding_fingerprint == _EVENT_SHA

    wrong_request = _framed_sha(
        "BOUND_AGENT_SEND_AUTHORITY_REQUEST_V1", 1, str(witness.delivery.tenant_id), lease.job_id.hex,
        lease.attempt_id.hex, lease.fence, sha256(_SYNTHETIC_TOKEN.encode()).hexdigest(), witness.correlation.id.hex,
        witness.correlation.reserved_host_run_id, _INVOCATION.hex, 1, sink, _EVENT_SHA, 89_000,
    )
    witness.row["invocation__send_authority_request_fingerprint"] = wrong_request
    witness.row["invocation__send_authority_fingerprint"] = _framed_sha(
        "PROVIDER_SEND_AUTHORITY_V1", wrong_request, 1, witness.correlation.id.hex,
        witness.correlation.reserved_host_run_id, authority_id.hex, 1, _epoch_us(expires), 0, sink,
        _EVENT_SHA, _epoch_us(issued),
    )
    coherent_forgery = _fake_io(witness)
    with pytest.raises(PrimaryHoldBindRepositoryError):
        _bind(coherent_forgery, witness)
    coherent_forgery.connection.rollback.assert_called_once()
    coherent_forgery.transaction.commit.assert_not_called()


def test_primary_hold_bind_fresh_stamp_cannot_precede_acquisition_but_can_follow_old_expiry(
    witness: _Witness,
) -> None:
    """首次不得早于原领取，实际同 fence 续租可越过持有者的旧截止时刻。

    Args:
        witness: 已固定的合成测试审批和原五表行。
    Returns:
        无。
    Raises:
        AssertionError：错误首发被接受，或原生续租和原历史无法确认。
    """
    later_acquisition = replace(witness.lease, acquired_at=_NOW + timedelta(microseconds=1))
    before_lease = replace(witness, lease=later_acquisition)
    fresh = _fake_io(before_lease)
    with pytest.raises(PrimaryHoldBindRepositoryError):
        _bind(fresh, before_lease)
    fresh.transaction.commit.assert_not_called()
    fresh.connection.rollback.assert_called_once()

    prior_expiry = replace(witness.lease, expires_at=_NOW - timedelta(microseconds=1))
    renewed_same_fence = replace(witness, lease=prior_expiry)
    renewed = _fake_io(renewed_same_fence)
    created = _bind(renewed, renewed_same_fence)
    assert created.result_kind == "BOUND" and created.occurred_at > prior_expiry.expires_at
    renewed.transaction.commit.assert_called_once()

    witness.row["result_kind"] = "EXACT_REPLAY"
    original = _bind(_fake_io(before_lease), before_lease)
    assert original.bound == created.bound


@pytest.mark.parametrize("kind", ("BOUND", "EXACT_REPLAY"))
def test_primary_hold_bind_rejects_rehashed_authorization_with_other_deadline(witness: _Witness, kind: str) -> None:
    """另一个自洽 C2 授权和 event0 仍必须匹配原持久 Job 的截止时刻。

    Args:
        witness: 已固定的合成测试审批和原五表行。
        kind: 待验证的原生返回判别项。
    Returns:
        无。
    Raises:
        AssertionError：C2 重算无效或另一截止时刻获准提交。
    """
    raw = witness.row["event__event_bytes"]
    assert isinstance(raw, bytes)
    body: JsonValue = loads(raw[len(_EVENT_PREFIX):])
    assert isinstance(body, dict)
    auth = body["authorized_run"]
    assert isinstance(auth, dict)
    auth.pop("authorization_decision_sha256")
    auth["deadline_at_utc_us"] = _epoch_us(_DEADLINE) + 1_000
    auth["host_timeout_ms"] = 90_001
    auth["authorization_decision_sha256"] = _domain("dayu.agent.authorization-decision/v1", _compact(auth))
    altered = _compact(body)
    decoded = c2.parse_bound_body_v1(altered)
    assert decoded.authorized_run.deadline_at_utc_us == _epoch_us(_DEADLINE) + 1_000
    witness.row.update({
        "result_kind": kind,
        "event__event_bytes": _EVENT_PREFIX + altered,
        "event__event_sha256": decoded.binding_fingerprint,
        "invocation__binding_fingerprint": decoded.binding_fingerprint,
    })
    forged = _fake_io(witness)
    with pytest.raises(PrimaryHoldBindRepositoryError):
        _bind(forged, witness)
    forged.transaction.commit.assert_not_called()
    forged.connection.rollback.assert_called_once()


@pytest.mark.parametrize("sqlstate,primary,expected", (
    ("P0001", "PRIMARY_HOLD_BIND_BUDGET_EXCEEDED", storage.PrimaryHoldBindBudgetExceededError),
    ("P0001", "PRIMARY_HOLD_BIND_HISTORY_UNAVAILABLE", storage.PrimaryHoldBindHistoryUnavailableError),
    ("P0001", "JOB_LEASE_LOST", storage.JobLeaseLostError),
    ("42501", "PRIMARY_HOLD_BIND_NOT_AUTHORIZED", PrimaryHoldBindNotAuthorizedError),
    ("P0001", "PRIMARY_HOLD_BIND_NOT_AUTHORIZED", PrimaryHoldBindRepositoryError),
    ("40P01", "arbitrary original driver text", PrimaryHoldBindRepositoryError),
))
def test_primary_hold_bind_native_error_mapping_without_driver_context(
    witness: _Witness, sqlstate: str, primary: str, expected: type[Exception],
) -> None:
    """只按精确原诊断建立受限异常，不传递 DBAPI 消息、参数或重试。

    Args:
        witness: 合成审批和待返回的五张表。
        sqlstate: 模拟原 PostgreSQL SQLSTATE。
        primary: 模拟原 PostgreSQL 主消息。
        expected: 对外安全异常类型。
    Returns:
        无。
    Raises:
        AssertionError：仓储异常或拥有事务行为与合同失配。
    """
    io = _fake_io(witness)
    set_tenant, _ = list(io.connection.execute.side_effect)
    cause = MagicMock(spec=PsycopgError)
    cause.sqlstate = sqlstate
    cause.diag.message_primary = primary
    io.connection.execute.side_effect = [
        set_tenant,
        DBAPIError("driver original statement", {"synthetic": _SYNTHETIC_TOKEN}, cause),
    ]
    with pytest.raises(expected) as rejected:
        _bind(io, witness)
    assert _SYNTHETIC_TOKEN not in str(rejected.value)
    assert rejected.value.__cause__ is None and rejected.value.__context__ is None
    assert io.connection.execute.call_count == 2
    io.transaction.commit.assert_not_called()
    io.connection.rollback.assert_called_once()
    io.connection.close.assert_called_once()
