"""Q30 DISPATCHED v1 的固定字节投影和结构读回。

调用方提供已选择的线格式行，并负责核对来源、原始授权和数据库事务。
本模块只检查结构、完整字节与摘要，不提供发送、消费或恢复权限。
"""

from base64 import b64decode, b64encode
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from json import loads
from re import fullmatch
from types import MappingProxyType
from typing import Literal, TypeAlias
from uuid import UUID

from dayu.investment.domain.jobs import JsonScalar, JsonValue, build_canonical_document

_DOMAIN = b"DAYU_C9_INVOCATION_TRANSITION_EVENT_V1\0"
_SCHEMA = "investment.invocation-transition-event"
_VERSION = 1
_KIND = "DISPATCHED"
_EVENT_ORDINAL = 2
_ISSUED_ORDINAL = 1
_START_DISPATCH_VERSION = 0
_SOURCE_TAG = "DISPATCH_CONSUMED_V1"
_SOURCE_TYPE = "record:investment.invocation-transition-source:v1"
_I32_LIMIT = 1 << 31
_I64_LIMIT = 1 << 63
_DOCUMENT_KEYS = frozenset(("fields", "schema_name", "schema_version"))
_NODE_KEYS = frozenset(("name", "sql_type", "value"))
_SOURCE_KEYS = frozenset(("records", "tag"))
_RECORD_KEYS = frozenset(("fields", "record"))
_Row: TypeAlias = Mapping[str, JsonScalar]
_SqlType: TypeAlias = Literal[
    "uuid", "bigint", "integer", "char(64)", "varchar(32)", "timestamptz", "text", "bytea", "boolean",
]
_Field: TypeAlias = tuple[str, _SqlType, bool]

# 逐字段保留已采纳 C9 规范（2026-10-24 Root finite adoption）的有序投影。
# 原共同投影的 authority 可空，但 DISPATCHED 分支要求整个外层授权组非空。
_COMMON: tuple[_Field, ...] = (
    ("tenant_id", "uuid", False),
    ("invocation_id", "uuid", False),
    ("invocation_version", "bigint", False),
    ("intent_sha256", "char(64)", False),
    ("event_ordinal", "bigint", False),
    ("event_kind", "varchar(32)", False),
    ("occurred_at", "timestamptz", False),
    ("job_run_id", "uuid", False),
    ("correlation_id", "uuid", False),
    ("reserved_host_run_id", "text", False),
    ("original_invocation_attempt_id", "uuid", False),
    ("original_invocation_attempt_fence", "bigint", False),
    ("original_invocation_attempt_token_sha256", "char(64)", False),
    ("send_authority_id", "uuid", False),
    ("send_authority_fence", "bigint", False),
    ("send_authority_issued_at", "timestamptz", False),
    ("send_authority_expires_at", "timestamptz", False),
    ("send_authority_request_fingerprint", "char(64)", False),
    ("send_authority_fingerprint", "char(64)", False),
    ("authority_sink_key_sha256", "char(64)", False),
    ("start_dispatch_version", "bigint", False),
)
_RECORDS: tuple[tuple[str, tuple[_Field, ...]], ...] = (
    ("Q030_FULL", (
        ("tenant_id", "uuid", False),
        ("invocation_id", "uuid", False),
        ("invocation_version", "bigint", False),
        ("intent_sha256", "char(64)", False),
        ("event_ordinal", "bigint", False),
        ("event_kind", "varchar(32)", False),
        ("event_bytes", "bytea", False),
        ("event_sha256", "char(64)", False),
        ("occurred_at", "timestamptz", False),
    )),
    ("JOB_RUN_FULL_CAPTURE", (
        ("id", "uuid", False),
        ("tenant_id", "uuid", False),
        ("definition_id", "uuid", False),
        ("idempotency_key", "text", False),
        ("request_fingerprint", "char(64)", False),
        ("payload_bytes", "bytea", False),
        ("payload_sha256", "char(64)", False),
        ("state", "text", False),
        ("available_at", "timestamptz", False),
        ("deadline_at", "timestamptz", False),
        ("current_attempt_number", "integer", False),
        ("next_event_sequence", "bigint", False),
        ("cancel_requested_at", "timestamptz", True),
        ("cancel_reason", "text", True),
        ("completed_at", "timestamptz", True),
        ("safe_failure_code", "text", True),
        ("created_at", "timestamptz", False),
        ("updated_at", "timestamptz", False),
        ("version", "integer", False),
    )),
    ("JOB_ATTEMPT_FULL_CAPTURE", (
        ("id", "uuid", False),
        ("tenant_id", "uuid", False),
        ("job_run_id", "uuid", False),
        ("attempt_number", "integer", False),
        ("worker_id", "text", False),
        ("state", "text", False),
        ("fence", "bigint", False),
        ("lease_token_sha256", "char(64)", False),
        ("claimed_at", "timestamptz", False),
        ("lease_expires_at", "timestamptz", False),
        ("last_heartbeat_at", "timestamptz", True),
        ("finished_at", "timestamptz", True),
        ("safe_failure_code", "text", True),
        ("created_at", "timestamptz", False),
        ("updated_at", "timestamptz", False),
        ("version", "integer", False),
    )),
    ("JOB_LEASE_FULL_CAPTURE", (
        ("id", "uuid", False),
        ("tenant_id", "uuid", False),
        ("job_run_id", "uuid", False),
        ("attempt_id", "uuid", False),
        ("fence", "bigint", False),
        ("token_sha256", "char(64)", False),
        ("acquired_at", "timestamptz", False),
        ("expires_at", "timestamptz", False),
        ("released_at", "timestamptz", True),
        ("release_reason", "text", True),
        ("created_at", "timestamptz", False),
        ("updated_at", "timestamptz", False),
        ("version", "integer", False),
    )),
    ("CORRELATION_CAPTURE", (
        ("id", "uuid", False),
        ("tenant_id", "uuid", False),
        ("job_run_id", "uuid", False),
        ("attempt_id", "uuid", False),
        ("idempotency_key", "text", False),
        ("reserved_host_run_id", "text", False),
        ("state", "text", False),
        ("observed_at", "timestamptz", True),
        ("created_at", "timestamptz", False),
        ("updated_at", "timestamptz", False),
        ("version", "integer", False),
        ("original_invocation_attempt_id", "uuid", False),
        ("original_invocation_attempt_fence", "bigint", False),
        ("original_invocation_attempt_token_sha256", "char(64)", False),
        ("send_authority_id", "uuid", True),
        ("send_authority_fence", "bigint", True),
        ("send_authority_issued_at", "timestamptz", True),
        ("send_authority_expires_at", "timestamptz", True),
        ("send_authority_request_fingerprint", "char(64)", True),
        ("send_authority_state", "text", False),
        ("send_authority_fingerprint", "char(64)", True),
        ("sink_key_sha256", "char(64)", True),
        ("start_dispatch_version", "bigint", False),
        ("invocation_authority_slot_active", "boolean", False),
        ("invocation_authority_slot_fingerprint", "char(64)", True),
        ("last_observation_sha256", "char(64)", True),
    )),
)


@dataclass(frozen=True, slots=True)
class Q30DispatchProjection:
    """已归一为线格式的 Q30 外层和五个固定来源记录。

    UUID、bytea 和时间戳分别为小写连字符文本、标准 Base64 和 PG epoch 微秒文本。
    整数及布尔保留 JSON 原生类型。解码返回的投影行是只读映射。
    """

    event: _Row
    issued_event: _Row
    job: _Row
    original_attempt: _Row
    historical_lease: _Row
    correlation: _Row


def _check_budget(max_bytes: int) -> None:
    """校验整个事件的调用方字节预算，无返回，非法预算时抛 ValueError。"""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("Q30 事件字节预算无效")


def _scalar_matches(value: JsonScalar, sql_type: _SqlType) -> bool:
    """判断非空标量是否为指定 PG 类型的规范线值，无业务状态判断。"""
    if sql_type == "boolean":
        return type(value) is bool
    if sql_type in ("integer", "bigint"):
        limit = _I32_LIMIT if sql_type == "integer" else _I64_LIMIT
        return type(value) is int and -limit <= value < limit
    if type(value) is not str or "\0" in value:
        return False
    if sql_type == "uuid":
        try:
            return str(UUID(value)) == value
        except ValueError:
            return False
    if sql_type == "char(64)":
        return len(value) == 64
    if sql_type == "varchar(32)":
        return len(value) <= 32
    if sql_type == "bytea":
        try:
            return b64encode(b64decode(value, validate=True)).decode("ascii") == value
        except ValueError:
            return False
    if sql_type == "timestamptz":
        # PG 的两个 int64 端点是无穷哨兵，线格式使用文字而非十进制。
        return value in ("infinity", "-infinity") or (
            len(value) <= 20
            and fullmatch(r"0|-?[1-9][0-9]*", value) is not None
            and -_I64_LIMIT < int(value) < _I64_LIMIT - 1
        )
    return sql_type == "text"


def _encode_fields(row: _Row, spec: tuple[_Field, ...]) -> list[JsonValue]:
    """按 spec 依次编码 row 的全部字段。键或标量类型不符时抛 ValueError。"""
    if row.keys() != {name for name, _, _ in spec}:
        raise ValueError("Q30 投影字段集合不符")
    fields: list[JsonValue] = []
    for name, sql_type, nullable in spec:
        value = row[name]
        if not (nullable if value is None else _scalar_matches(value, sql_type)):
            raise ValueError("Q30 投影字段值不符")
        fields.append({"name": name, "sql_type": sql_type, "value": value})
    return fields


def _require_nodes(value: JsonValue, keys: frozenset[str]) -> dict[str, JsonValue]:
    """返回具有精确 keys 的 JSON 对象，形状不符时抛 ValueError。"""
    if type(value) is not dict or value.keys() != keys:
        raise ValueError("Q30 节点形状不符")
    return value


def _decode_fields(value: JsonValue, spec: tuple[_Field, ...]) -> _Row:
    """恢复 spec 的有序投影，字段顺序、节点键或标量不符时抛 ValueError。"""
    if type(value) is not list or len(value) != len(spec):
        raise ValueError("Q30 投影字段数量不符")
    row: dict[str, JsonScalar] = {}
    for field, (name, sql_type, _) in zip(value, spec, strict=True):
        node = _require_nodes(field, _NODE_KEYS)
        scalar = node["value"]
        if node["name"] != name or node["sql_type"] != sql_type or isinstance(scalar, (dict, list)):
            raise ValueError("Q30 投影字段次序或类型不符")
        row[name] = scalar
    # 编码入口将统一复核所有标量，禁止读写规则分叉。
    return MappingProxyType(row)


def _unique_keys(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """从 JSON 键值序列构建对象，发现重复键时抛 ValueError。"""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Q30 事件 JSON 含重复键")
    return result


def encode_q30_dispatch_v1(projection: Q30DispatchProjection, *, max_bytes: int) -> bytes:
    """按采用的 C9 语法编码投影，返回含域前缀的事件完整前像。

    max_bytes 为整个事件的字节预算。字段、分派形状或预算不符时抛 ValueError。
    """
    _check_budget(max_bytes)
    event = projection.event
    fields = _encode_fields(event, _COMMON)
    if (event["event_ordinal"], event["event_kind"], event["start_dispatch_version"]) != (
        _EVENT_ORDINAL, _KIND, _START_DISPATCH_VERSION,
    ):
        raise ValueError("Q30 分派形状不符")
    records: list[JsonValue] = []
    rows = (projection.issued_event, projection.job, projection.original_attempt,
            projection.historical_lease, projection.correlation)
    for row, (record, spec) in zip(rows, _RECORDS, strict=True):
        records.append({"record": record, "fields": _encode_fields(row, spec)})
    if projection.issued_event["event_ordinal"] != _ISSUED_ORDINAL:
        raise ValueError("Q30 来源序号不是早前发行事件")
    fields.append({"name": "source", "sql_type": _SOURCE_TYPE, "value": {"tag": _SOURCE_TAG, "records": records}})
    try:
        document = build_canonical_document(
            {"fields": fields, "schema_name": _SCHEMA, "schema_version": _VERSION},
            schema_name=_SCHEMA, schema_version=_VERSION,
        )
    except UnicodeEncodeError:
        raise ValueError("Q30 事件文本不是有效 UTF-8") from None
    raw = _DOMAIN + document.canonical_bytes
    if len(raw) > max_bytes:
        raise ValueError("Q30 事件超过字节预算")
    return raw


def decode_q30_dispatch_v1(raw: bytes, event_sha256: str, *, max_bytes: int) -> Q30DispatchProjection:
    """核对 raw 的域、完整字节、摘要和语法，返回六个只读行投影。

    event_sha256 为持久行摘要，max_bytes 为整个事件的字节预算。
    摘要、字节、结构或预算不符时抛 ValueError。
    """
    _check_budget(max_bytes)
    if type(raw) is not bytes or len(raw) > max_bytes or not raw.startswith(_DOMAIN):
        raise ValueError("Q30 事件域或字节预算不符")
    if type(event_sha256) is not str or sha256(raw).hexdigest() != event_sha256:
        raise ValueError("Q30 事件摘要不符")
    try:
        value: JsonValue = loads(raw[len(_DOMAIN):].decode("utf-8"), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise ValueError("Q30 事件不是规范 JSON") from None
    document = _require_nodes(value, _DOCUMENT_KEYS)
    fields = document["fields"]
    version = document["schema_version"]
    if document["schema_name"] != _SCHEMA or type(version) is not int or version != _VERSION:
        raise ValueError("Q30 事件 schema 不符")
    if type(fields) is not list or len(fields) != len(_COMMON) + 1:
        raise ValueError("Q30 事件字段数量不符")
    source_field = _require_nodes(fields[-1], _NODE_KEYS)
    if (source_field["name"], source_field["sql_type"]) != ("source", _SOURCE_TYPE):
        raise ValueError("Q30 来源节点不符")
    source = _require_nodes(source_field["value"], _SOURCE_KEYS)
    records = source["records"]
    if source["tag"] != _SOURCE_TAG or type(records) is not list or len(records) != len(_RECORDS):
        raise ValueError("Q30 来源标签或记录数不符")
    rows: list[_Row] = []
    for value, (name, spec) in zip(records, _RECORDS, strict=True):
        record = _require_nodes(value, _RECORD_KEYS)
        if record["record"] != name:
            raise ValueError("Q30 来源记录次序不符")
        rows.append(_decode_fields(record["fields"], spec))
    issued, job, attempt, lease, correlation = rows
    projection = Q30DispatchProjection(_decode_fields(fields[:-1], _COMMON), issued, job, attempt, lease, correlation)
    if encode_q30_dispatch_v1(projection, max_bytes=max_bytes) != raw:
        raise ValueError("Q30 事件字节不是规范前像")
    return projection
