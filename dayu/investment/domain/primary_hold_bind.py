"""合成 PRIMARY HOLD 与绑定的审批输入、身份前像和安全结果。"""

from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from json import loads
from re import compile as compile_pattern
from typing import Literal, TypeVar
from uuid import UUID

from dayu.investment.domain import agent_jobs as c2
from dayu.investment.domain.configured_pricing import _document_fields as _price_fields
from dayu.investment.domain.identifiers import TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AgentRunCorrelation,
    CanonicalJobDocument,
    JobEnqueueRequest,
    JobHandlerDescriptor,
    JobLeaseHandle,
    JsonValue,
    build_canonical_document,
    job_enqueue_request_fingerprint,
    parse_canonical_document,
)

_GRANT_SCHEMA = "investment.staged-primary-hold-bind-grant"
_POLICY_SCHEMA = "investment.staged-primary-budget-policy"
_PAYLOAD_SCHEMA = "fixture.research-primary"
_DESCRIPTOR = JobHandlerDescriptor("fixture_research_primary", _PAYLOAD_SCHEMA, 1, 1, 1, 1, 300)
_MAX_DOCUMENT_BYTES = 65_536
_MAX_MINOR = 10**38 - 1
_MAX_BIGINT = 2**63 - 1
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_HASH = compile_pattern(r"[0-9a-f]{64}")
_UUID = compile_pattern(r"[0-9a-f]{32}")
_MINOR = compile_pattern(r"0|[1-9][0-9]{0,37}")
_EVENT_PREFIX = b"dayu.agent.invocation-binding/v1\0"
_POLICY_PREFIX = b"dayu.investment.staged-primary-budget-policy/v1\0"
_FIELD_TYPE = TypeVar("_FIELD_TYPE", str, int)


class PrimaryHoldBindError(RuntimeError):
    """合成绑定边界的闭合安全异常。"""

    code = "PRIMARY_HOLD_BIND_REPOSITORY_FAILURE"

    def __init__(self) -> None:
        """生成只携带固定错误标签的异常。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(self.code)


class PrimaryHoldBindInputError(PrimaryHoldBindError):
    """调用参数、审批对象或规范字节不合法。"""

    code = "PRIMARY_HOLD_BIND_INPUT_INVALID"


class PrimaryHoldBindIdentityConflictError(PrimaryHoldBindError):
    """原完整身份和批准对象不一致。"""

    code = "PRIMARY_HOLD_BIND_IDENTITY_CONFLICT"


class PrimaryHoldBindPredecessorError(PrimaryHoldBindError):
    """实际锁定的物理前驱不可用。"""

    code = "PRIMARY_HOLD_BIND_PREDECESSOR_INVALID"


class PrimaryHoldBindBudgetExceededError(PrimaryHoldBindError):
    """持有金额无法获准。"""

    code = "PRIMARY_HOLD_BIND_BUDGET_EXCEEDED"


class PrimaryHoldBindHistoryUnavailableError(PrimaryHoldBindError):
    """持久历史处于当前入口不可回读的状态。"""

    code = "PRIMARY_HOLD_BIND_HISTORY_UNAVAILABLE"


class PrimaryHoldBindNotAuthorizedError(PrimaryHoldBindError):
    """作用域、实际认证身份或 SQL 角色不匹配。"""

    code = "PRIMARY_HOLD_BIND_NOT_AUTHORIZED"


class PrimaryHoldBindRepositoryError(PrimaryHoldBindError):
    """拥有连接、底层语句或原行复核失败。"""


class PrimaryHoldBindCommitUnknownError(PrimaryHoldBindRepositoryError):
    """提交结果未知，同键原请求仍可重新确认。"""

    code = "PRIMARY_HOLD_BIND_COMMIT_UNKNOWN"


@dataclass(frozen=True, slots=True)
class PrimaryHoldBindResultV1:
    """已经提交的原 C2 Bound、封存时间、金额和回读类型。"""

    bound: c2.BoundAgentInvocationV1
    occurred_at: datetime
    hold_minor: int
    hold_effect_fingerprint: str
    result_kind: Literal["BOUND", "EXACT_REPLAY"]


@dataclass(frozen=True, slots=True)
class PrimaryHoldBindDeliveryV1:
    """由受信组合根核对真实 Job 后装入的独立合成审批证据。"""

    tenant_id: UUID
    job_run_id: UUID
    idempotency_key: str
    definition_id: UUID
    registered_descriptor: JobHandlerDescriptor
    payload: CanonicalJobDocument = field(repr=False)
    request_fingerprint: str
    grant: CanonicalJobDocument = field(repr=False)
    original_available_at: datetime
    deadline_at: datetime


@dataclass(frozen=True, slots=True)
class _BillingRoute:
    """绑定审批固定的 Q24/Q25 精确路由身份。"""

    account_id: UUID
    account_version: int
    account_digest: str
    route_digest: str
    provider_code: str
    logical_model: str
    physical_model: str
    currency_minor_exponent: int


@dataclass(frozen=True, slots=True)
class _ApprovedGrant:
    """只包含组装和复核原五行所需的审批投影。"""

    experiment: c2.ExperimentKeyV1
    decision: c2.DecisionKeyV1
    unit: c2.UnitKeyV1
    input_snapshot: c2.InputKeyV1
    evidence: c2.EvidenceKeyV1
    pricing: c2.PricingKeyV1
    budget: c2.BudgetKeyV1
    route: _BillingRoute
    model: CanonicalJobDocument
    prompt: CanonicalJobDocument
    schema: CanonicalJobDocument
    budget_policy: CanonicalJobDocument
    execution_contract_sha256: str
    toolset_sha256: str
    hold_minor: int


@dataclass(frozen=True, slots=True)
class _HoldIdentity:
    """本次审批精确重算的身份和因果摘要。"""

    subject_id: UUID
    subject_sha256: str
    invocation_id: UUID
    reservation: c2.ReservationKeyV1
    effect_fingerprint: str


_GRANT_FIELDS = frozenset({
    "tenant_id", "experiment", "decision_batch", "unit", "input_snapshot", "evidence_bundle", "pricing_snapshot",
    "budget_account", "provider_billing_account_id", "provider_account_version", "provider_account_digest",
    "route_digest", "provider_code", "logical_model", "physical_model", "currency_minor_exponent",
    "model_policy_version", "execution_contract_sha256", "toolset_sha256", "accepted_model_snapshot",
    "accepted_prompt_snapshot", "accepted_schema_snapshot", "accepted_budget_policy_snapshot",
})
_DOC_FIELDS = frozenset({"schema_name", "schema_version", "canonical_bytes", "sha256"})


def _is_uuid(value: UUID) -> bool:
    """规则为精确非零 UUID。

    Args:
        value: 待检查或转换的指定输入。
    Returns:
        是否是非零 exact UUID。
    Raises:
        无。
    """
    return type(value) is UUID and value.int > 0


def _tenant_uuid(value: TenantId) -> UUID:
    """将原租户文本解析成同一个原生 UUID，否则拒绝。

    Args:
        value: 待检查或转换的指定输入。
    Returns:
        同一个非零原生 UUID。
    Raises:
        PrimaryHoldBindInputError：原 tenant 不是规范 UUID。
    """
    if type(value) is not TenantId or type(value.value) is not str:
        raise PrimaryHoldBindInputError()
    try:
        tenant = UUID(value.value)
    except ValueError:
        raise PrimaryHoldBindInputError() from None
    if not tenant.int or value.value not in (tenant.hex, str(tenant)):
        raise PrimaryHoldBindInputError()
    return tenant


def _is_digest(value: str) -> bool:
    """验证原 SHA-256 的 exact lowerhex 文本。

    Args:
        value: 待检查或转换的指定输入。
    Returns:
        是否为精确的小写 SHA-256 文本。
    Raises:
        无。
    """
    return type(value) is str and _HASH.fullmatch(value) is not None


def _required(fields: dict[str, JsonValue], key: str, kind: type[_FIELD_TYPE]) -> _FIELD_TYPE:
    """按固定字段读取 exact 标量，不作类型转换。

    Args:
        fields: 已按原 schema 解码的 JSON 对象。
        key: 固定字段名。
        kind: 期望的原生类型或已读回判别值。
    Returns:
        原样的具名标量。
    Raises:
        KeyError 或 PrimaryHoldBindInputError：缺字段或类型变化。
    """
    value = fields[key]
    if not isinstance(value, kind) or type(value) is not kind:
        raise PrimaryHoldBindInputError()
    return value


def _blob_json(doc: CanonicalJobDocument, expected_schema: str) -> dict[str, JsonValue]:
    """核实原 document SHA、闭合规范对象和元数据。

    Args:
        doc: 原 C2 规范文档。
        expected_schema: 固定的预期 schema 名。
    Returns:
        严格认证过的业务对象。
    Raises:
        ValueError 或 PrimaryHoldBindInputError：文档、字节或摘要非法。
    """
    if (
        type(doc) is not CanonicalJobDocument or type(doc.schema_name) is not str or doc.schema_name != expected_schema
        or type(doc.schema_version) is not int or doc.schema_version != 1 or type(doc.canonical_bytes) is not bytes
        or not 1 <= len(doc.canonical_bytes) <= _MAX_DOCUMENT_BYTES or not _is_digest(doc.sha256)
    ):
        raise PrimaryHoldBindInputError()
    raw = doc.canonical_bytes.decode("utf-8", errors="strict")
    if parse_canonical_document(raw, schema_name=expected_schema, schema_version=1) != doc:
        raise PrimaryHoldBindInputError()
    value: JsonValue = loads(raw)
    if not isinstance(value, dict):
        raise PrimaryHoldBindInputError()
    return value


def _subdocument(fields: dict[str, JsonValue], name: str) -> CanonicalJobDocument:
    """从批准的四字段对象严格读取原 C2 Base64 文档。

    Args:
        fields: 已按原 schema 解码的 JSON 对象。
        name: 固定列或嵌套节点名。
    Returns:
        独立校验过的原 C2 四字段文档。
    Raises:
        ValueError 或 PrimaryHoldBindInputError：字段或字节漂移。
    """
    body = fields[name]
    if not isinstance(body, dict) or frozenset(body) != _DOC_FIELDS:
        raise PrimaryHoldBindInputError()
    schema = _required(body, "schema_name", str)
    version = _required(body, "schema_version", int)
    raw = b64decode(_required(body, "canonical_bytes", str), validate=True)
    # 标准 Base64 的非零填充位可被解码器接收，原 C2 承载只接受唯一表示。
    if b64encode(raw).decode("ascii") != body["canonical_bytes"]:
        raise PrimaryHoldBindInputError()
    value = CanonicalJobDocument(schema, version, raw, _required(body, "sha256", str))
    _blob_json(value, schema)
    return value


def _key_bytes(fields: dict[str, JsonValue], name: str) -> bytes:
    """取得已批准嵌套 key 的原 C2 规范字节。

    Args:
        fields: 已按原 schema 解码的 JSON 对象。
        name: 固定列或嵌套节点名。
    Returns:
        同一嵌套键的原规范字节。
    Raises:
        KeyError 或 PrimaryHoldBindInputError：嵌套结构缺失或不合法。
    """
    subtree = fields[name]
    if not isinstance(subtree, dict):
        raise PrimaryHoldBindInputError()
    return build_canonical_document(subtree, schema_name=_GRANT_SCHEMA, schema_version=1).canonical_bytes


def _payload_fields(tenant: UUID, grant: dict[str, JsonValue], grant_sha: str) -> dict[str, JsonValue]:
    """复用原 fixture 的完整 U 祖先键和原平面文本渲染。

    Args:
        tenant: 已验证的原 tenant UUID。
        grant: 已验证的原审批投影。
        grant_sha: 本例用于隔离变造指定字段的原值。
    Returns:
        原 Job schema 的完整字符串投影。
    Raises:
        ValueError 或 PrimaryHoldBindInputError：父键缺失或非法。
    """
    merged: dict[str, JsonValue] = {"tenant_id": tenant.hex}
    for name in ("experiment", "decision_batch", "unit"):
        value = grant[name]
        if not isinstance(value, dict):
            raise PrimaryHoldBindInputError()
        merged.update(value)
    payload: dict[str, JsonValue] = {}
    for key, value in merged.items():
        if type(value) not in (str, int):
            raise PrimaryHoldBindInputError()
        payload[key] = str(UUID(str(value))) if key.endswith("_id") else str(value)
    return {**payload, "approved_grant_sha256": grant_sha}


def _decode_delivery(delivery: PrimaryHoldBindDeliveryV1) -> _ApprovedGrant:
    """核对安装时签核的不可变 Delivery 完整事实，失败脱敏拒绝。

    Args:
        delivery: 受信组合根冻结的原 Delivery。
    Returns:
        已交叉核对的原审批投影。
    Raises:
        PrimaryHoldBindInputError：任一批准事实不合法。
    """
    try:
        return _read_delivery(delivery)
    except (ValueError, TypeError, KeyError, OverflowError):
        pass
    raise PrimaryHoldBindInputError() from None


def _read_delivery(delivery: PrimaryHoldBindDeliveryV1) -> _ApprovedGrant:
    """把原 C2 审批和预算政策映射到同一组闭合键。

    Args:
        delivery: 受信组合根冻结的原 Delivery。
    Returns:
        已交叉核对的原审批投影。
    Raises:
        PrimaryHoldBindInputError 或 ValueError：任一批准事实不合法。
    """
    if (
        type(delivery) is not PrimaryHoldBindDeliveryV1
        or not all(_is_uuid(key) for key in (delivery.tenant_id, delivery.job_run_id, delivery.definition_id))
        or type(delivery.idempotency_key) is not str or not delivery.idempotency_key
        or delivery.idempotency_key.strip() != delivery.idempotency_key
        or "\0" in delivery.idempotency_key
        or type(delivery.registered_descriptor) is not JobHandlerDescriptor
        or delivery.registered_descriptor != _DESCRIPTOR or not _is_digest(delivery.request_fingerprint)
    ):
        raise PrimaryHoldBindInputError()
    if type(delivery.original_available_at) is not datetime or type(delivery.deadline_at) is not datetime:
        raise PrimaryHoldBindInputError()
    enqueue = JobEnqueueRequest(
        delivery.registered_descriptor, delivery.idempotency_key, delivery.payload,
        delivery.original_available_at, delivery.deadline_at,
    )
    if job_enqueue_request_fingerprint(enqueue) != delivery.request_fingerprint:
        raise PrimaryHoldBindInputError()
    fields = _blob_json(delivery.grant, _GRANT_SCHEMA)
    if frozenset(fields) != _GRANT_FIELDS or fields["tenant_id"] != delivery.tenant_id.hex:
        raise PrimaryHoldBindInputError()
    if _blob_json(delivery.payload, _PAYLOAD_SCHEMA) != _payload_fields(delivery.tenant_id, fields, delivery.grant.sha256):
        raise PrimaryHoldBindInputError()

    experiment = c2.parse_experiment_key_v1(_key_bytes(fields, "experiment"))
    decision = c2.parse_decision_key_v1(_key_bytes(fields, "decision_batch"))
    unit = c2.parse_unit_key_v1(_key_bytes(fields, "unit"))
    input_snapshot = c2.parse_input_key_v1(_key_bytes(fields, "input_snapshot"))
    evidence = c2.parse_evidence_key_v1(_key_bytes(fields, "evidence_bundle"))
    pricing = c2.parse_pricing_key_v1(_key_bytes(fields, "pricing_snapshot"))
    budget = c2.parse_budget_key_v1(_key_bytes(fields, "budget_account"))
    budget_policy = _subdocument(fields, "accepted_budget_policy_snapshot")
    policy = _blob_json(budget_policy, _POLICY_SCHEMA)
    exp = _required(fields, "currency_minor_exponent", int)
    value = _required(policy, "admission_upper_bound_minor", str)
    expected_policy: dict[str, JsonValue] = {
        "admission_upper_bound_minor": value, "currency": budget.currency, "currency_minor_exponent": exp,
        "max_provider_requests": 1, "schema_name": _POLICY_SCHEMA, "schema_version": 1,
    }
    policy_expected = build_canonical_document(expected_policy, schema_name=_POLICY_SCHEMA, schema_version=1)
    if (
        policy_expected != budget_policy or _MINOR.fullmatch(value) is None or not 0 <= exp <= 6
        or sha256(_POLICY_PREFIX + budget_policy.canonical_bytes).hexdigest() != budget.budget_policy_sha256
        or _required(fields, "model_policy_version", int) != 1
    ):
        raise PrimaryHoldBindInputError()

    account = _required(fields, "provider_billing_account_id", str)
    if _UUID.fullmatch(account) is None or UUID(account).int == 0:
        raise PrimaryHoldBindInputError()
    route = _BillingRoute(
        UUID(account), _required(fields, "provider_account_version", int),
        _required(fields, "provider_account_digest", str), _required(fields, "route_digest", str),
        _required(fields, "provider_code", str), _required(fields, "logical_model", str),
        _required(fields, "physical_model", str), exp,
    )
    exec_contract = _required(fields, "execution_contract_sha256", str)
    tools = _required(fields, "toolset_sha256", str)
    if not 1 <= route.account_version <= _MAX_BIGINT or not all(
        _is_digest(value) for value in (route.account_digest, route.route_digest, exec_contract, tools)
    ):
        raise PrimaryHoldBindInputError()
    return _ApprovedGrant(
        experiment, decision, unit, input_snapshot, evidence, pricing, budget, route,
        _subdocument(fields, "accepted_model_snapshot"), _subdocument(fields, "accepted_prompt_snapshot"),
        _subdocument(fields, "accepted_schema_snapshot"), budget_policy, exec_contract, tools, int(value),
    )


def _request_identity(scope: TenantScope, lease: JobLeaseHandle, correlation: AgentRunCorrelation,
                      plan: c2.StaticAgentJobPlanV1) -> tuple[UUID, UUID]:
    """验证原 nominal 输入及完整身份，以便不 checkout 就拒绝错误。

    Args:
        scope: 原领域租户作用域。
        lease: 原非持久领取句柄。
        correlation: 已提交的原 ARC 关联。
        plan: 调用者持有的完整原 C2 静态计划。
    Returns:
        完整租户与 Job UUID 对。
    Raises:
        PrimaryHoldBindInputError、PrimaryHoldBindNotAuthorizedError 或 PrimaryHoldBindIdentityConflictError：输入类型、作用域或原身份失配。
    """
    if (
        type(scope) is not TenantScope or type(lease) is not JobLeaseHandle
        or type(correlation) is not AgentRunCorrelation or type(plan) is not c2.StaticAgentJobPlanV1
    ):
        raise PrimaryHoldBindInputError()
    tenant = _tenant_uuid(scope.tenant_id)
    if any(_tenant_uuid(item) != tenant for item in (lease.tenant_id, correlation.tenant_id)):
        raise PrimaryHoldBindNotAuthorizedError()
    if scope.tenant_id.value != str(tenant) or lease.tenant_id != scope.tenant_id:
        raise PrimaryHoldBindInputError()
    if not all(_is_uuid(key) for key in (
        lease.job_id, lease.attempt_id, correlation.id, correlation.job_id, correlation.attempt_id,
    )):
        raise PrimaryHoldBindInputError()
    if (
        type(lease.fence) is not int or not 1 <= lease.fence <= _MAX_BIGINT
        or not _is_digest(lease.raw_token) or type(correlation.idempotency_key) is not str
        or type(correlation.reserved_host_run_id) is not str
        or correlation.reserved_host_run_id != f"run_{lease.attempt_id.hex}"
        or (correlation.job_id, correlation.attempt_id, plan.job_run_id, plan.tenant_id)
        != (lease.job_id, lease.attempt_id, lease.job_id, tenant)
    ):
        raise PrimaryHoldBindIdentityConflictError()
    return tenant, lease.job_id


def _static_bytes(delivery: PrimaryHoldBindDeliveryV1, grant: _ApprovedGrant,
                  correlation: AgentRunCorrelation, plan: c2.StaticAgentJobPlanV1) -> bytes:
    """检查完整静态计划和锁前批准数据，返回原计划 C2 body。

    Args:
        delivery: 受信组合根冻结的原 Delivery。
        grant: 已验证的原审批投影。
        correlation: 已提交的原 ARC 关联。
        plan: 调用者持有的完整原 C2 静态计划。
    Returns:
        原 C2 StaticPlanBody 字节。
    Raises:
        PrimaryHoldBindInputError 或 PrimaryHoldBindIdentityConflictError：静态字节或审批事实失配。
    """
    expected = (
        delivery.tenant_id, delivery.definition_id, delivery.job_run_id, delivery.registered_descriptor,
        delivery.payload, delivery.request_fingerprint, grant.experiment, grant.decision, grant.unit,
        grant.model, grant.prompt, grant.schema, grant.budget_policy,
    )
    if (
        correlation.idempotency_key != delivery.idempotency_key
        or (plan.tenant_id, plan.definition_id, plan.job_run_id, plan.registered_descriptor, plan.payload,
            plan.request_fingerprint, plan.experiment, plan.decision_batch, plan.unit, plan.accepted_model_snapshot,
            plan.accepted_prompt_snapshot, plan.accepted_schema_snapshot, plan.accepted_budget_policy_snapshot) != expected
    ):
        raise PrimaryHoldBindIdentityConflictError()
    try:
        raw = c2.encode_static_plan_body_v1(plan)
        decoded = c2.parse_static_plan_body_v1(raw)
        price = _price_fields(plan.accepted_pricing_snapshot)
    except (ValueError, TypeError, KeyError, RuntimeError):
        raise PrimaryHoldBindInputError() from None
    route = grant.route
    if (
        decoded != plan or plan.accepted_pricing_snapshot.sha256 != grant.pricing.pricing_snapshot_sha256
        or any(price[key] != expected_value for key, expected_value in (
            ("tenant_id", delivery.tenant_id.hex), ("pricing_snapshot_id", grant.pricing.pricing_snapshot_id.hex),
            ("pricing_snapshot_version", grant.pricing.pricing_snapshot_version),
            ("provider_billing_account_id", route.account_id.hex), ("provider_account_version", route.account_version),
            ("provider_account_digest", route.account_digest), ("route_digest", route.route_digest),
            ("provider_code", route.provider_code), ("logical_model", route.logical_model),
            ("physical_model", route.physical_model), ("currency_minor_exponent", route.currency_minor_exponent),
            ("currency", grant.budget.currency),
        ))
    ):
        raise PrimaryHoldBindIdentityConflictError()
    return raw


def _frame_hash(domain: str, *parts: bytes | str | int) -> str:
    """按阶段 R2 的长度前缀先后顺序计算 SHA-256。

    Args:
        domain: 阶段冻结的 ASCII 域。
        parts: 按合同顺序排列的原字节或 ASCII 标量。
    Returns:
        带唯一域帧的 SHA-256。
    Raises:
        UnicodeError：固定 ASCII 输入非法。
    """
    preimage = bytearray()
    for value in (domain, *parts):
        raw = value if isinstance(value, bytes) else str(value).encode("ascii")
        preimage.extend(str(len(raw)).encode("ascii"))
        preimage.extend(b":")
        preimage.extend(raw)
    return sha256(preimage).hexdigest()


def _uuid8(digest: str) -> UUID:
    """从已计算摘要的前 16 字节得出固定 UUID8。

    Args:
        digest: SHA-256 的小写 64 位十六进制文本。
    Returns:
        满足原版本和 variant 位的 UUID8。
    Raises:
        ValueError：摘要格式或字节数非法。
    """
    raw = bytearray(bytes.fromhex(digest)[:16])
    raw[6] = (raw[6] & 0x0F) | 0x80
    raw[8] = (raw[8] & 0x3F) | 0x80
    return UUID(bytes=bytes(raw))


def _hold_identity(tenant: UUID, job: UUID, correlation: UUID, grant: _ApprovedGrant) -> _HoldIdentity:
    """用原 C2 完整键重算 subject、两个 UUID8 和两段 HOLD 指纹。

    Args:
        tenant: 已验证的原 tenant UUID。
        job: 原 Job UUID。
        correlation: 已提交的原 ARC 关联。
        grant: 已验证的原审批投影。
    Returns:
        原 subject、invocation、reservation、effect 的完整身份。
    Raises:
        ValueError：原审批中的 C2 key 无法规范编码。
    """
    subject_id = grant.unit.unit_id
    budget = c2.encode_budget_key_v1(grant.budget)
    subject_sha256 = _frame_hash(
        "dayu.investment.primary-budget-subject/v1", tenant.hex, c2.encode_experiment_key_v1(grant.experiment),
        c2.encode_decision_key_v1(grant.decision), c2.encode_unit_key_v1(grant.unit), "PRIMARY", 1,
    )
    invocation_id = _uuid8(_frame_hash(
        "dayu.investment.staged-primary-invocation-id/v1", tenant.hex, subject_sha256, job.hex, correlation.hex, 1,
    ))
    reservation_id = _uuid8(_frame_hash(
        "dayu.investment.staged-primary-reservation-id/v1", tenant.hex, budget, subject_sha256, invocation_id.hex, 1,
    ))
    hold_sha256 = _frame_hash(
        "dayu.investment.staged-primary-hold-reservation/v1", tenant.hex, budget, subject_id.hex, 1, subject_sha256,
        invocation_id.hex, 1, reservation_id.hex, grant.hold_minor,
    )
    effect = _frame_hash(
        "dayu.investment.staged-primary-hold-effect/v1", tenant.hex, budget, subject_id.hex, 1, subject_sha256,
        reservation_id.hex, hold_sha256, 0, "HOLD_COMMITTED", grant.hold_minor,
    )
    return _HoldIdentity(subject_id, subject_sha256, invocation_id, c2.ReservationKeyV1(reservation_id, hold_sha256), effect)


def _utc_us(value: datetime) -> int:
    """从真实 aware 时间计算精确 UTC 微秒，不作浮点转换。

    Args:
        value: 待检查或转换的指定输入。
    Returns:
        从 Unix 起点计算的有符号 UTC 微秒数。
    Raises:
        PrimaryHoldBindRepositoryError 或 OverflowError：时间缺时区或无法转换。
    """
    if type(value) is not datetime or value.utcoffset() is None:
        raise PrimaryHoldBindRepositoryError()
    delta = value.astimezone(UTC) - _EPOCH
    return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds
