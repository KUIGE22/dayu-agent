"""DEADLINE_CONFIRMED 的独立字节预期，从原生 PostgreSQL 行重建。"""

from base64 import b64encode
from dataclasses import dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from json import dumps, loads
from uuid import UUID, uuid5

from dayu.investment.domain.evidence import JsonValue

_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
_SCHEMA = "investment.c9-settlement-failure-witness"
_NAMESPACE = UUID("90162e23-b919-5b97-8ac5-0d71149c4e5f")
_CONTENT_DOMAIN = b"DAYU_C9_SETTLEMENT_FAILURE_WITNESS_V1\x00"
_ID_DOMAIN = b"DAYU_C9_SETTLEMENT_FAILURE_WITNESS_V1_ID\x00"
_OBLIGATION_DOMAIN = b"DAYU_SETTLEMENT_OBLIGATION_PROJECTION_V1\x00"
_EVENT_DOMAIN = b"DAYU_SETTLEMENT_OBLIGATION_EVENT_CONTENT_V1\x00"

# The ordered declarations are from the archived independent DEADLINE_CONFIRMED vector.
_OBLIGATION = (
    ("tenant_id", "uuid"),
    ("experiment_id", "uuid"),
    ("experiment_version", "bigint"),
    ("experiment_config_sha256", "char(64)"),
    ("decision_batch_id", "uuid"),
    ("decision_batch_version", "bigint"),
    ("decision_batch_sha256", "char(64)"),
    ("arm_id", "uuid"),
    ("arm_code", "varchar(2)"),
    ("portfolio_id", "uuid"),
    ("portfolio_version", "bigint"),
    ("portfolio_sha256", "char(64)"),
    ("unit_id", "uuid"),
    ("unit_version", "bigint"),
    ("unit_sha256", "char(64)"),
    ("candidate_id", "uuid"),
    ("security_id", "uuid"),
    ("execution_window_id", "uuid"),
    ("order_id", "uuid"),
    ("order_version", "bigint"),
    ("order_sha256", "char(64)"),
    ("fill_id", "uuid"),
    ("fill_ordinal", "integer"),
    ("fill_sha256", "char(64)"),
    ("lot_id", "uuid"),
    ("lot_creation_sha256", "char(64)"),
    ("lot_projection_receipt_id", "uuid"),
    ("lot_projection_receipt_version", "bigint"),
    ("lot_observed_row_version", "bigint"),
    ("lot_observed_projection_sha256", "char(64)"),
    ("lot_projection_receipt_sha256", "char(64)"),
    ("obligation_id", "uuid"),
    ("quantity", "numeric(38,0)"),
    ("due_market_date", "date"),
    ("calendar_snapshot_sha256", "char(64)"),
    ("ledger_transaction_id", "uuid"),
    ("transaction_version", "bigint"),
    ("transaction_fingerprint", "char(64)"),
    ("continuation_job_definition_id", "uuid"),
    ("continuation_job_type", "varchar(96)"),
    ("continuation_payload_schema_name", "varchar(96)"),
    ("continuation_payload_schema_version", "integer"),
    ("continuation_max_attempts", "integer"),
    ("continuation_retry_base_seconds", "integer"),
    ("continuation_retry_max_seconds", "integer"),
    ("continuation_lease_duration_seconds", "integer"),
    ("continuation_template_bytes", "bytea"),
    ("continuation_template_sha256", "char(64)"),
    ("continuation_generation", "bigint"),
    ("continuation_job_idempotency_key", "varchar(256)"),
    ("continuation_payload_bytes", "bytea"),
    ("continuation_payload_sha256", "char(64)"),
    ("original_available_at", "timestamptz"),
    ("deadline_at", "timestamptz"),
    ("continuation_request_fingerprint", "char(64)"),
    ("continuation_request_identity_sha256", "char(64)"),
    ("generation_chain_root_sha256", "char(64)"),
    ("enqueue_state", "varchar(12)"),
    ("continuation_job_run_id", "uuid"),
    ("job_request_receipt_id", "uuid"),
    ("job_request_receipt_version", "bigint"),
    ("job_request_receipt_sha256", "char(64)"),
    ("economic_state", "varchar(16)"),
    ("created_decision_batch_id", "uuid"),
    ("created_decision_batch_version", "bigint"),
    ("created_decision_batch_sha256", "char(64)"),
    ("created_unit_id", "uuid"),
    ("created_unit_version", "bigint"),
    ("created_unit_sha256", "char(64)"),
    ("created_candidate_id", "uuid"),
    ("created_security_id", "uuid"),
    ("created_execution_window_id", "uuid"),
    ("created_effect_kind", "varchar(24)"),
    ("created_effect_ordinal", "integer"),
    ("created_effect_bundle_id", "uuid"),
    ("created_effect_bundle_version", "bigint"),
    ("created_effect_bundle_sha256", "char(64)"),
    ("last_decision_batch_id", "uuid"),
    ("last_decision_batch_version", "bigint"),
    ("last_decision_batch_sha256", "char(64)"),
    ("last_unit_id", "uuid"),
    ("last_unit_version", "bigint"),
    ("last_unit_sha256", "char(64)"),
    ("last_candidate_id", "uuid"),
    ("last_security_id", "uuid"),
    ("last_execution_window_id", "uuid"),
    ("last_effect_kind", "varchar(24)"),
    ("last_effect_ordinal", "integer"),
    ("last_effect_bundle_id", "uuid"),
    ("last_effect_bundle_version", "bigint"),
    ("last_effect_bundle_sha256", "char(64)"),
    ("continuation_sha256", "char(64)"),
    ("row_version", "bigint"),
    ("created_at", "timestamptz"),
    ("closed_at", "timestamptz"),
)

_RECEIPT = (
    ("tenant_id", "uuid"),
    ("job_run_id", "uuid"),
    ("job_definition_id", "uuid"),
    ("job_type", "varchar(96)"),
    ("payload_schema_name", "varchar(96)"),
    ("payload_schema_version", "integer"),
    ("max_attempts", "integer"),
    ("retry_base_seconds", "integer"),
    ("retry_max_seconds", "integer"),
    ("lease_duration_seconds", "integer"),
    ("idempotency_key", "varchar(256)"),
    ("canonical_job_document_schema_name", "varchar(96)"),
    ("canonical_job_document_schema_version", "integer"),
    ("payload_bytes", "bytea"),
    ("payload_sha256", "char(64)"),
    ("original_available_at", "timestamptz"),
    ("deadline_at", "timestamptz"),
    ("request_fingerprint", "char(64)"),
    ("request_identity_sha256", "char(64)"),
    ("request_receipt_id", "uuid"),
    ("request_receipt_version", "bigint"),
    ("request_receipt_sha256", "char(64)"),
    ("created_at", "timestamptz"),
)

_JOB = (
    ("id", "uuid"),
    ("tenant_id", "uuid"),
    ("definition_id", "uuid"),
    ("idempotency_key", "text"),
    ("request_fingerprint", "char(64)"),
    ("payload_bytes", "bytea"),
    ("payload_sha256", "char(64)"),
    ("state", "text"),
    ("available_at", "timestamptz"),
    ("deadline_at", "timestamptz"),
    ("current_attempt_number", "integer"),
    ("next_event_sequence", "bigint"),
    ("cancel_requested_at", "timestamptz"),
    ("cancel_reason", "text"),
    ("completed_at", "timestamptz"),
    ("safe_failure_code", "text"),
    ("created_at", "timestamptz"),
    ("updated_at", "timestamptz"),
    ("version", "integer"),
)

_DEFINITION = (
    ("id", "uuid"),
    ("tenant_id", "uuid"),
    ("job_type", "text"),
    ("payload_schema_name", "text"),
    ("payload_schema_version", "integer"),
    ("max_attempts", "integer"),
    ("retry_base_seconds", "integer"),
    ("retry_max_seconds", "integer"),
    ("lease_duration_seconds", "integer"),
    ("status", "text"),
    ("created_at", "timestamptz"),
    ("updated_at", "timestamptz"),
    ("version", "integer"),
)

_ORDINARY_EVENT = (
    ("tenant_id", "uuid"),
    ("experiment_id", "uuid"),
    ("experiment_version", "bigint"),
    ("experiment_config_sha256", "char(64)"),
    ("decision_batch_id", "uuid"),
    ("decision_batch_version", "bigint"),
    ("decision_batch_sha256", "char(64)"),
    ("arm_id", "uuid"),
    ("arm_code", "varchar(2)"),
    ("portfolio_id", "uuid"),
    ("portfolio_version", "bigint"),
    ("portfolio_sha256", "char(64)"),
    ("unit_id", "uuid"),
    ("unit_version", "bigint"),
    ("unit_sha256", "char(64)"),
    ("candidate_id", "uuid"),
    ("security_id", "uuid"),
    ("execution_window_id", "uuid"),
    ("order_id", "uuid"),
    ("order_version", "bigint"),
    ("order_sha256", "char(64)"),
    ("fill_id", "uuid"),
    ("fill_ordinal", "integer"),
    ("fill_sha256", "char(64)"),
    ("obligation_id", "uuid"),
    ("lot_id", "uuid"),
    ("lot_creation_sha256", "char(64)"),
    ("lot_projection_receipt_id", "uuid"),
    ("lot_projection_receipt_version", "bigint"),
    ("lot_observed_row_version", "bigint"),
    ("lot_observed_projection_sha256", "char(64)"),
    ("lot_projection_receipt_sha256", "char(64)"),
    ("event_ordinal", "bigint"),
    ("event_kind", "varchar(32)"),
    ("business_effective_at", "timestamptz"),
    ("prior_event_ordinal", "bigint"),
    ("prior_event_sha256", "char(64)"),
    ("prior_row_version", "bigint"),
    ("prior_continuation_sha256", "char(64)"),
    ("prior_enqueue_state", "varchar(12)"),
    ("prior_economic_state", "varchar(16)"),
    ("new_row_version", "bigint"),
    ("new_continuation_sha256", "char(64)"),
    ("new_enqueue_state", "varchar(12)"),
    ("new_economic_state", "varchar(16)"),
    ("calendar_snapshot_sha256", "char(64)"),
    ("continuation_generation", "bigint"),
    ("continuation_request_identity_sha256", "char(64)"),
    ("generation_chain_root_sha256", "char(64)"),
    ("job_run_id", "uuid"),
    ("job_request_receipt_id", "uuid"),
    ("job_request_receipt_version", "bigint"),
    ("job_request_receipt_sha256", "char(64)"),
    ("original_available_at", "timestamptz"),
    ("deadline_at", "timestamptz"),
    ("created_at", "timestamptz"),
)


@dataclass(frozen=True, slots=True)
class DeadlineTransitionOracle:
    """B03 后像与原始知识事件的完整规范字节。"""

    obligation_after_json: str
    planned_event_json: str
    obligation_preimage: bytes
    obligation_sha256: str
    event_preimage: bytes
    event_sha256: str


@dataclass(frozen=True, slots=True)
class DeadlineWitnessOracle:
    """C-profile payload、内容摘要与 UUIDv5 的独立预期。"""

    payload_bytes: bytes
    content_preimage: bytes
    content_sha256: str
    id_preimage: bytes
    artifact_id: UUID


def _canonical(value: JsonValue) -> bytes:
    """编码给定 JSON 的稳定 UTF-8 字节，非法数值时抛出异常。"""
    return dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, sort_keys=True).encode("utf-8")


def _decode_row(raw: str) -> dict[str, JsonValue]:
    """读取原生行的 JSON 对象，格式错误或类型不符时拒绝。"""
    value: JsonValue = loads(raw)
    if not isinstance(value, dict):
        raise ValueError("The PostgreSQL capture must be a JSON object")
    return value


def _integer(value: JsonValue) -> int:
    """读取确切整数，拒绝布尔值和其它 JSON 类型。"""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("The PostgreSQL capture must contain an exact integer")
    return value


def _text(value: JsonValue) -> str:
    """读取字符串标量，非字符串时抛出异常。"""
    if not isinstance(value, str):
        raise ValueError("The PostgreSQL capture must contain a string")
    return value


def _micros(value: datetime) -> str:
    """将带时区的时间转换为 PostgreSQL 纪元微秒，拒绝无时区输入。"""
    if value.utcoffset() is None:
        raise ValueError("The observation timestamp must carry a UTC offset")
    delta = value - _EPOCH
    return str((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


def _scalar(value: JsonValue, sql_type: str, *, capsule: bool) -> JsonValue:
    """按冻结 SQL 类型转换原生值，按参数保留文本封装，拒绝未知类型或非法格式。"""
    if value is None:
        return None
    if sql_type == "uuid":
        return str(UUID(_text(value)))
    if sql_type in ("integer", "bigint"):
        return _integer(value)
    if sql_type == "numeric(38,0)":
        return str(_integer(value))
    wire = _text(value)
    if sql_type == "timestamptz":
        return wire if wire in ("infinity", "-infinity") else _micros(datetime.fromisoformat(wire))
    if sql_type == "date":
        return wire if wire in ("infinity", "-infinity") else str((date.fromisoformat(wire) - _EPOCH.date()).days)
    if sql_type == "bytea":
        if not wire.startswith("\\x"):
            raise ValueError("Set PostgreSQL bytea_output=hex for row_to_json captures")
        return b64encode(bytes.fromhex(wire[2:])).decode("ascii")
    if sql_type == "char(64)":
        wire = wire.ljust(64)
    if sql_type not in ("char(64)", "text") and not sql_type.startswith("varchar("):
        raise ValueError(f"Unexpected witness scalar type {sql_type}")
    if capsule:
        return {"bytes": b64encode(wire.encode("utf-8")).decode("ascii"), "encoding": "UTF8_BASE64"}
    return wire


def _field(name: str, sql_type: str, value: JsonValue) -> JsonValue:
    """用字段名、原生类型和值构造规范字段对象。"""
    return {"name": name, "sql_type": sql_type, "value": value}


def _fields(
    values: dict[str, JsonValue],
    fields: tuple[tuple[str, str], ...],
    *,
    capsule: bool,
) -> list[JsonValue]:
    """按声明顺序编码整组字段，缺列或值格式错误时传播异常。"""
    return [_field(name, sql_type, _scalar(values[name], sql_type, capsule=capsule)) for name, sql_type in fields]


def build_deadline_transition_oracle(
    *,
    obligation_before_json: str,
    previous_event_json: str,
    observed_at: datetime,
) -> DeadlineTransitionOracle:
    """从原始 Q21 与前一条 Q75 派生失败后像、普通事件及各自的 SHA。"""
    before = _decode_row(obligation_before_json)
    previous = _decode_row(previous_event_json)
    observed = observed_at.isoformat()
    after = dict(before)
    after["economic_state"] = "FAILED_CLOSED"
    after["row_version"] = _integer(before["row_version"]) + 1
    if before["closed_at"] is None:
        after["closed_at"] = observed
    obligation_fields = tuple((name, kind) for name, kind in _OBLIGATION if name != "continuation_sha256")
    obligation_preimage = _OBLIGATION_DOMAIN + _canonical(_fields(after, obligation_fields, capsule=False))
    after["continuation_sha256"] = obligation_sha256 = sha256(obligation_preimage).hexdigest()

    event = {name: before[name] for name, _ in _ORDINARY_EVENT if name in before}
    event.update(
        {
            "event_ordinal": _integer(previous["event_ordinal"]) + 1,
            "event_kind": "FAILED_CLOSED",
            "business_effective_at": observed,
            "prior_event_ordinal": previous["event_ordinal"],
            "prior_event_sha256": previous["event_sha256"],
            "prior_row_version": before["row_version"],
            "prior_continuation_sha256": before["continuation_sha256"],
            "prior_enqueue_state": before["enqueue_state"],
            "prior_economic_state": before["economic_state"],
            "new_row_version": after["row_version"],
            "new_continuation_sha256": obligation_sha256,
            "new_enqueue_state": after["enqueue_state"],
            "new_economic_state": after["economic_state"],
            "job_run_id": before["continuation_job_run_id"],
            "created_at": observed,
        }
    )
    event_preimage = _EVENT_DOMAIN + _canonical(_fields(event, _ORDINARY_EVENT, capsule=False))
    return DeadlineTransitionOracle(
        _canonical(after).decode("utf-8"),
        _canonical(event).decode("utf-8"),
        obligation_preimage,
        obligation_sha256,
        event_preimage,
        sha256(event_preimage).hexdigest(),
    )


def build_deadline_witness_oracle(
    *,
    tenant_id: UUID,
    obligation_id: UUID,
    event_ordinal: int,
    observed_at: datetime,
    writer_xid: int,
    obligation_before_json: str,
    obligation_after_json: str,
    planned_event_json: str,
    request_receipt_json: str,
    job_run_json: str,
    job_definition_json: str,
) -> DeadlineWitnessOracle:
    """以固定字段顺序重建已确认到期分支的纯 payload 与两个独立前像。"""
    before = _fields(_decode_row(obligation_before_json), _OBLIGATION, capsule=True)
    after = _fields(_decode_row(obligation_after_json), _OBLIGATION, capsule=True)
    event = _fields(_decode_row(planned_event_json), _ORDINARY_EVENT, capsule=True)
    source: JsonValue = {
        "records": [
            {"record": "Q021_FULL", "fields": before},
            {"record": "Q077_FULL", "fields": _fields(_decode_row(request_receipt_json), _RECEIPT, capsule=True)},
            {"record": "JOB_RUN_FULL_CAPTURE", "fields": _fields(_decode_row(job_run_json), _JOB, capsule=True)},
            {
                "record": "JOB_DEFINITION_FULL_CAPTURE",
                "fields": _fields(_decode_row(job_definition_json), _DEFINITION, capsule=True),
            },
        ],
        "tag": "DEADLINE_CONFIRMED",
    }
    locator = [
        _field("tenant_id", "uuid", str(tenant_id)),
        _field("obligation_id", "uuid", str(obligation_id)),
        _field("event_ordinal", "bigint", event_ordinal),
    ]
    fields = [
        *locator,
        _field("cause_tag", "varchar(32)", _scalar("DEADLINE", "varchar(32)", capsule=True)),
        _field("observed_at", "timestamptz", _micros(observed_at)),
        _field("writer_xid", "numeric(38,0)", str(writer_xid)),
        _field("obligation_before", "record:Q021_FULL", before),
        _field("obligation_planned_after", "record:Q021_FULL", after),
        _field("planned_event", "record:Q075_PLANNED_ORDINARY", event),
        _field("source", "record:C9_FAILURE_SOURCE_V1", source),
    ]
    payload = _canonical({"fields": fields, "schema_name": _SCHEMA, "schema_version": 1})
    content_preimage = _CONTENT_DOMAIN + payload
    id_preimage = _ID_DOMAIN + _canonical(locator)
    return DeadlineWitnessOracle(
        payload,
        content_preimage,
        sha256(content_preimage).hexdigest(),
        id_preimage,
        uuid5(_NAMESPACE, id_preimage.decode("utf-8")),
    )
