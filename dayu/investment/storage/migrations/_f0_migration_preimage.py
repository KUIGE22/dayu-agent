"""在根事务锁内捕获 B5 首次升级涉及的原 0008 权威行。"""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from uuid import UUID

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_PREIMAGE_CONFLICT"
_HEAD = "0008_candidate_intake"
_SHA = re.compile(r"[0-9a-f]{64}")
_HOST = re.compile(r"run_[0-9a-f]{32}")
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
_I32_MAX = 2**31 - 1
_I64_MAX = 2**63 - 1
_RUN_STATES = frozenset(("ready", "leased", "cancel_requested", "succeeded", "failed", "cancelled"))
_ATTEMPT_STATES = frozenset(("leased", "succeeded", "failed", "cancelled", "abandoned"))
_LEASE_REASONS = frozenset(("completion", "failure", "cancel_intent", "deadline", "lease_expired"))
_CORRELATION_STATES = frozenset((
    "reserved", "host_created", "host_running", "host_succeeded", "host_failed", "host_cancelled", "host_unsettled",
))

# 固定列序与主键 id 排序来自原 0003；请求正文、worker 标识和安全详情不进入迁移文件。
_COLUMNS = {
    "job_runs": ("id", "tenant_id", "state", "current_attempt_number", "deadline_at", "cancel_requested_at", "version"),
    "job_attempts": (
        "id", "tenant_id", "job_run_id", "attempt_number", "state", "fence", "lease_token_sha256",
        "lease_expires_at", "version",
    ),
    "job_leases": (
        "id", "tenant_id", "job_run_id", "attempt_id", "fence", "token_sha256", "acquired_at", "expires_at",
        "released_at", "release_reason", "version",
    ),
    "agent_run_correlations": (
        "id", "tenant_id", "job_run_id", "attempt_id", "idempotency_key", "reserved_host_run_id", "state",
        "observed_at", "last_observation_sha256", "created_at", "updated_at", "version",
    ),
}
_STAMP_COLUMNS = {
    "deadline_at", "cancel_requested_at", "lease_expires_at", "acquired_at", "expires_at", "released_at",
    "observed_at", "created_at", "updated_at",
}


@dataclass(frozen=True, slots=True)
class F0MigrationPreimage:
    """B5 权威行的有序规范字节及其完整性摘要。"""

    catalog_bytes: bytes
    catalog_sha256: str

    def receipt_fields(self) -> dict[str, JsonValue]:
        """返回供 attempt 编码的独立 JSON 对象；内部字节异常时传播解码错误。"""
        fields: dict[str, JsonValue] = json.loads(self.catalog_bytes)
        return fields


def _is_uuid(value: JsonValue) -> bool:
    """核对原生 UUID 的标准小写形式；非法字符串返回 False。"""
    if type(value) is not str:
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _is_stamp(value: JsonValue) -> bool:
    """核对 UTC 微秒时间的字面形状和日历合法性；非法值返回 False。"""
    if type(value) is not str or not _STAMP.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_integer(value: JsonValue, minimum: int = 1, maximum: int = _I32_MAX) -> bool:
    """按显式上下界校验整数，排除 JSON 布尔值；返回布尔值。"""
    return type(value) is int and minimum <= value <= maximum


def _is_enum(value: JsonValue, choices: frozenset[str]) -> bool:
    """核对固定字符串枚举；其他 JSON 类型返回 False。"""
    return type(value) is str and value in choices


def _is_digest(value: JsonValue) -> bool:
    """核对小写 SHA-256 字面值；非法值返回 False。"""
    return type(value) is str and _SHA.fullmatch(value) is not None


def _valid_row(table: str, row: list[JsonValue]) -> bool:
    """验证固定表对应的完整行形状；返回布尔值，非法内容不进入 attempt。"""
    if len(row) != len(_COLUMNS[table]) or not (
        _is_uuid(row[0]) and _is_uuid(row[1]) and _is_integer(row[-1])
    ):
        return False
    if table == "job_runs":
        return (
            _is_enum(row[2], _RUN_STATES) and _is_integer(row[3], 0) and _is_stamp(row[4])
            and (row[5] is None or _is_stamp(row[5]))
        )
    if table == "job_attempts":
        return (
            _is_uuid(row[2]) and _is_integer(row[3]) and _is_enum(row[4], _ATTEMPT_STATES)
            and _is_integer(row[5], maximum=_I64_MAX) and _is_digest(row[6]) and _is_stamp(row[7])
        )
    if table == "job_leases":
        return (
            _is_uuid(row[2]) and _is_uuid(row[3]) and _is_integer(row[4], maximum=_I64_MAX) and _is_digest(row[5])
            and _is_stamp(row[6]) and _is_stamp(row[7])
            and ((row[8] is None and row[9] is None) or (_is_stamp(row[8]) and _is_enum(row[9], _LEASE_REASONS)))
        )
    return (
        _is_uuid(row[2]) and _is_uuid(row[3])
        and type(row[4]) is str and bool(row[4]) and row[4] == row[4].strip(" ") and "\x00" not in row[4]
        and type(row[5]) is str and _HOST.fullmatch(row[5]) is not None
        and _is_enum(row[6], _CORRELATION_STATES)
        and ((row[7] is None and row[8] is None) or (_is_stamp(row[7]) and _is_digest(row[8])))
        and _is_stamp(row[9]) and _is_stamp(row[10])
    )


def validate_f0_migration_preimage(value: JsonValue) -> F0MigrationPreimage:
    """校验从 PostgreSQL 或 attempt 读出的行 DTO，返回规范字节；漂移时拒绝。"""
    if not isinstance(value, dict) or value.keys() != _COLUMNS.keys():
        raise PlatformMigrationAdmissionError(_CONFLICT)
    for table, rows in value.items():
        if not isinstance(rows, list):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        previous = ""
        for row in rows:
            if not isinstance(row, list) or not _valid_row(table, row):
                raise PlatformMigrationAdmissionError(_CONFLICT)
            identity = row[0]
            if type(identity) is not str or identity <= previous:
                raise PlatformMigrationAdmissionError(_CONFLICT)
            previous = identity
    raw = canonical_json_bytes(value)
    return F0MigrationPreimage(raw, sha256(raw).hexdigest())


def _field(value: str | int | UUID | datetime | None) -> JsonValue:
    """按 B5 字面规则编码原生标量；时间无时区时拒绝。"""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    return value


def read_f0_migration_preimage(
    connection: Connection, lock: MigrationLockWitness, *, expected_head: str = _HEAD,
) -> F0MigrationPreimage:
    """在受支持的原历史版本或候选 0010 上捕获原四表权威列。"""
    assert_migration_lock(connection, lock)
    if (
        expected_head not in {"0006_job_request_identity", "0007_strict_evidence", _HEAD, _F0_REVISION}
        or tuple(connection.exec_driver_sql("SELECT version_num FROM ONLY public.alembic_version LIMIT 2").scalars())
        != (expected_head,)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_f0_predecessor_lineage(connection)
    tables: dict[str, JsonValue] = {}
    for table, columns in _COLUMNS.items():
        rows = connection.exec_driver_sql(f"SELECT {', '.join(columns)} FROM ONLY dayu_platform.{table} ORDER BY id")
        tables[table] = [[_field(value) for value in row] for row in rows]
    assert_migration_lock(connection, lock)
    return validate_f0_migration_preimage(tables)
