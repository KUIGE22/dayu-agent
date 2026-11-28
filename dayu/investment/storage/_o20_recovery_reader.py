"""按已选择的安装配置读取 O20 恢复证据。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from re import fullmatch
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import RowMapping

from dayu.investment.domain.invocation_authority_slot import InvocationAuthoritySlotV1
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingError,
    ConsumedSendIntentBindingV1,
    ConsumedSendIntentHostCaptureV1,
    ConsumedSendIntentQ30LocatorV1,
)

from dayu.investment.storage.protocols import ProviderSendAuthorityStoreResultV1

class O20RecoveryProfileV1(Enum):
    """恢复库支持的固定 SQL 命名空间。"""

    B1 = "staged_o20_b1"
    PREAL = "o20_f_runtime"


_READ_SQL = """
    SELECT issued_event_bytes, dispatch_event_bytes, dispatch_occurred_at, (binding).*,
           original_attempt_id, original_attempt_fence, original_attempt_token_sha256,
           original_correlation_id, original_run_id, issuer_id, issuer_fence, issuer_expires_utc_us,
           issuer_issued_utc_us, issuer_dispatch_version, issuer_sink_sha256, issuer_request_fingerprint,
           issuer_binding_fingerprint, issuer_authority_fingerprint
    FROM {schema}.snapshot_recovery_binding_v1(
        :tenant, :job, :invocation, :version, :intent, :budget
    )
"""
_READ = {profile: text(_READ_SQL.format(schema=profile.value)) for profile in O20RecoveryProfileV1}

_RELAY_ROLE = {
    O20RecoveryProfileV1.B1: "staged_o20_host_relay",
    O20RecoveryProfileV1.PREAL: "o20_host_relay",
}
_REGISTRATION_SQL = """
    SELECT r.installation_id, r.ledger_id, r.source_admission_id, r.generation, r.observed_q29_state,
           db.oid::pg_catalog.int8 AS database_oid, relay.oid::pg_catalog.int8 AS relay_oid
    FROM {schema}.snapshot_recovery_registration_v1(:tenant, :job, :invocation, :version, :intent) AS r
    JOIN pg_catalog.pg_database AS db ON db.datname = pg_catalog.current_database()
    JOIN pg_catalog.pg_roles AS relay ON relay.rolname = :relay
"""
_REGISTRATION = {
    profile: text(_REGISTRATION_SQL.format(schema=profile.value)) for profile in O20RecoveryProfileV1
}
_ISSUED_CLOCK_SQL = """
    SELECT (EXTRACT(EPOCH FROM occurred_at) * 1000000)::pg_catalog.int8
    FROM {schema}.snapshot_recovery_events_v1(:tenant, :job, :invocation, :version, :intent, :budget)
    WHERE event_ordinal = 1
"""
_ISSUED_CLOCK = {
    profile: text(_ISSUED_CLOCK_SQL.format(schema=profile.value)) for profile in O20RecoveryProfileV1
}
_UNCONSUMED_Q29_STATES = ("BOUND_HOLD_COMMITTED", "SEND_AUTHORITY_ISSUED")
_PG_OID_EXCLUSIVE_UPPER_BOUND = 1 << 32


@dataclass(frozen=True, slots=True)
class O20RecoveryRegistrationV1:
    """恢复事务中由原授权快照确认的安装、准入和实例身份。"""

    installation_id: UUID
    ledger_id: UUID
    admission_id: UUID
    generation: int
    database_oid: int
    relay_oid: int


@dataclass(frozen=True, slots=True)
class O20RecoveryEvidenceV1:
    """实际 SQL 读回的绑定和事件原件，供独立来源比较。"""

    binding: ConsumedSendIntentBindingV1 = field(repr=False)
    issued_event_bytes: bytes = field(repr=False)
    dispatch_event_bytes: bytes = field(repr=False)
    dispatch_occurred_at: datetime
    f_transport_sha256: str = field(repr=False)
    origin_sha256: str = field(repr=False)
    original_slot: InvocationAuthoritySlotV1 = field(repr=False)
    issuer: ProviderSendAuthorityStoreResultV1 = field(repr=False)
    issuer_request_fingerprint: str = field(repr=False)
    registration: O20RecoveryRegistrationV1 = field(repr=False)


def _hex(row: RowMapping, field_name: str) -> str:
    """读取并校验 64 位小写十六进制摘要字段。

    Args:
        row: 恢复查询的原行。
        field_name: 字段名。
    Returns:
        校验通过的十六进制摘要。
    Raises:
        ConsumedSendIntentBindingError: 类型或格式不符。
    """
    value = row[field_name]
    if type(value) is not str or fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ConsumedSendIntentBindingError("恢复 SQL 摘要字段失配")
    return value


def _number(row: RowMapping, field_name: str) -> int:
    """读取并校验整数字段。

    Args:
        row: 恢复查询的原行。
        field_name: 字段名。
    Returns:
        校验通过的整数。
    Raises:
        ConsumedSendIntentBindingError: 类型不符。
    """
    value = row[field_name]
    if type(value) is not int:
        raise ConsumedSendIntentBindingError("恢复 SQL 整数字段失配")
    return value


def _uuid(row: RowMapping, field_name: str) -> UUID:
    """读取并校验非零 UUID 字段。

    Args:
        row: 恢复查询的原行。
        field_name: 字段名。
    Returns:
        校验通过的 UUID。
    Raises:
        ConsumedSendIntentBindingError: 类型不符或为零值 UUID。
    """
    value = row[field_name]
    if type(value) is not UUID or value.int == 0:
        raise ConsumedSendIntentBindingError("恢复 SQL UUID 字段失配")
    return value


def _bytes(row: RowMapping, field_name: str) -> bytes:
    """读取并校验非空原字节字段。

    Args:
        row: 恢复查询的原行。
        field_name: 字段名。
    Returns:
        校验通过的原字节。
    Raises:
        ConsumedSendIntentBindingError: 类型不符或为空。
    """
    value = row[field_name]
    if type(value) is not bytes or not value:
        raise ConsumedSendIntentBindingError("恢复 SQL 原字节字段失配")
    return value


def read_o20_recovery_v1(
    reader: Engine, *, profile: O20RecoveryProfileV1, tenant_id: UUID, job_run_id: UUID, invocation_id: UUID,
    invocation_version: int, intent_sha256: bytes, max_event_bytes: int,
) -> O20RecoveryEvidenceV1 | None:
    """用已绑定租户的恢复引擎开启只读 RR 事务读取证据，读完即释放连接。

    证据已完整物化，调用方在事务关闭后再做文件校验，不会拉长数据库快照。

    Args:
        reader: 已绑定租户上下文的恢复引擎。
        profile: 固定的恢复 SQL 命名空间。
        tenant_id: 租户 ID。
        job_run_id: 作业运行 ID。
        invocation_id: 原调用 ID。
        invocation_version: 原调用版本。
        intent_sha256: 原意图摘要字节。
        max_event_bytes: 单个事件字节上限。
    Returns:
        物化后的恢复证据；调用未消费时返回空值。
    Raises:
        ConsumedSendIntentBindingError: 数据库拒绝或持久证据失配。
    """
    with reader.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        return read_o20_recovery_on_connection_v1(
            connection, profile=profile, tenant_id=tenant_id, job_run_id=job_run_id,
            invocation_id=invocation_id, invocation_version=invocation_version,
            intent_sha256=intent_sha256, max_event_bytes=max_event_bytes,
        )


def read_o20_recovery_on_connection_v1(
    connection: Connection, *, profile: O20RecoveryProfileV1, tenant_id: UUID, job_run_id: UUID, invocation_id: UUID,
    invocation_version: int, intent_sha256: bytes, max_event_bytes: int,
) -> O20RecoveryEvidenceV1 | None:
    """在调用方已绑定租户的只读 RR 事务中按固定配置读取证据。未消费返回空值，拒绝或失配时抛异常。"""
    keys = {
        "tenant": tenant_id, "job": job_run_id, "invocation": invocation_id,
        "version": invocation_version, "intent": intent_sha256,
    }
    event_params = {**keys, "budget": max_event_bytes}
    row = connection.execute(_READ[profile], event_params).mappings().one_or_none()

    # 原 RR/RO 事务保持原绑定和独立授权登记在同一快照。
    registered = connection.execute(
        _REGISTRATION[profile], {**keys, "relay": _RELAY_ROLE[profile]},
    ).mappings().one_or_none()
    if registered is None:
        raise ConsumedSendIntentBindingError("恢复缺少原授权登记")
    if row is None:
        if registered["observed_q29_state"] not in _UNCONSUMED_Q29_STATES:
            raise ConsumedSendIntentBindingError("恢复缺少已消费调用的持久证据")
        return None

    # 核对单独持久化的发行时间，消费事件中的嵌入前像不能替代原行。
    issued_at = connection.execute(_ISSUED_CLOCK[profile], event_params).scalar_one_or_none()
    if type(issued_at) is not int or issued_at != _number(row, "issuer_issued_utc_us"):
        raise ConsumedSendIntentBindingError("恢复原发行时间与持久行失配")
    generation = _number(registered, "generation")
    database_oid = _number(registered, "database_oid")
    relay_oid = _number(registered, "relay_oid")
    if generation < 1 or not (
        0 < database_oid < _PG_OID_EXCLUSIVE_UPPER_BOUND and 0 < relay_oid < _PG_OID_EXCLUSIVE_UPPER_BOUND
    ):
        raise ConsumedSendIntentBindingError("恢复授权登记字段失配")
    registration = O20RecoveryRegistrationV1(
        _uuid(registered, "installation_id"), _uuid(registered, "ledger_id"),
        _uuid(registered, "source_admission_id"), generation, database_oid, relay_oid,
    )
    return _decode_o20_recovery_evidence_row(
        row, tenant_id=tenant_id, job_run_id=job_run_id, invocation_id=invocation_id,
        invocation_version=invocation_version, intent_sha256=intent_sha256, registration=registration,
    )


def _decode_o20_recovery_evidence_row(
    row: RowMapping, *, tenant_id: UUID, job_run_id: UUID, invocation_id: UUID,
    invocation_version: int, intent_sha256: bytes, registration: O20RecoveryRegistrationV1,
) -> O20RecoveryEvidenceV1:
    """核对指定父键并解码恢复查询原行，返回结构化证据，字段失配时抛完整性异常。"""
    tenant, invocation = row["tenant_id"], row["invocation_id"]
    version = _number(row, "invocation_version")
    intent = _hex(row, "intent_sha256")
    occurred = row["dispatch_occurred_at"]
    if (
        type(tenant) is not UUID or type(invocation) is not UUID
        or (tenant, invocation, version, intent) != (
            tenant_id, invocation_id, invocation_version, intent_sha256.hex(),
        )
        or type(occurred) is not datetime or occurred.utcoffset() is None
    ):
        raise ConsumedSendIntentBindingError("恢复 SQL 父键或发生时间失配")
    q30 = ConsumedSendIntentQ30LocatorV1(
        tenant, invocation, version, intent, _number(row, "event_ordinal"), _hex(row, "event_sha256"),
    )
    host = ConsumedSendIntentHostCaptureV1(
        _hex(row, "writer_binding_sha256"), _number(row, "operation_receipt_ordinal"),
        _hex(row, "operation_receipt_sha256"), _hex(row, "request_sha256"), _hex(row, "result_sha256"),
        _number(row, "writer_epoch"), _hex(row, "post_root_sha256"), _number(row, "request_ordinal"),
        _number(row, "lifecycle_ordinal"), _hex(row, "provider_request_fingerprint"),
        _bytes(row, "send_intent_receipt_bytes"), _hex(row, "send_intent_receipt_sha256"),
    )
    run_id = row["original_run_id"]
    if type(run_id) is not str:
        raise ConsumedSendIntentBindingError("恢复 SQL 原 run 字段失配")
    correlation = _uuid(row, "original_correlation_id")
    slot = InvocationAuthoritySlotV1(
        schema_version=1, tenant_id=tenant, job_run_id=job_run_id, correlation_id=correlation,
        reserved_host_run_id=run_id, original_invocation_attempt_id=_uuid(row, "original_attempt_id"),
        original_invocation_attempt_fence=_number(row, "original_attempt_fence"),
        original_invocation_attempt_token_sha256=_hex(row, "original_attempt_token_sha256"),
    )
    issuer = ProviderSendAuthorityStoreResultV1(
        1, correlation, run_id, _uuid(row, "issuer_id"), _number(row, "issuer_fence"),
        _number(row, "issuer_expires_utc_us"), _number(row, "issuer_dispatch_version"),
        _hex(row, "issuer_sink_sha256"), _hex(row, "issuer_binding_fingerprint"),
        _hex(row, "issuer_authority_fingerprint"), _number(row, "issuer_issued_utc_us"),
    )
    return O20RecoveryEvidenceV1(
        ConsumedSendIntentBindingV1(q30, host), _bytes(row, "issued_event_bytes"),
        _bytes(row, "dispatch_event_bytes"), occurred, _hex(row, "f_transport_sha256"),
        _hex(row, "origin_sha256"), slot, issuer, _hex(row, "issuer_request_fingerprint"),
        registration,
    )
