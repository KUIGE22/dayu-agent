"""迁移旧 HostStore 前验证现有读契约与关系谱系。"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from functools import partial
from typing import NoReturn

from dayu.contracts.agent_execution_serialization import deserialize_execution_contract_snapshot
from dayu.contracts.execution_metadata import normalize_execution_delivery_context
from dayu.contracts.reply_outbox import ReplyOutboxState
from dayu.contracts.run import ACTIVE_STATES, TERMINAL_STATES, RunCancelReason, RunState
from dayu.contracts.session import SessionSource, SessionState
from dayu.host._datetime_utils import parse_dt
from dayu.host.host_store_legacy_content import (
    LegacyHostStoreContentError,
    LegacyHostStoreContentRoots,
    LegacyRowValue,
    _TABLES,
    _scan_legacy_host_store,
)
from dayu.host.host_store_schema import _tuple_cursor
from dayu.host.pending_turn_store import PendingConversationTurnState
from dayu.host.prepared_turn import PendingTurnSnapshotValue, deserialize_prepared_agent_turn_snapshot

_SEMANTIC_INVALID = "HOST_STORE_LEGACY_SEMANTIC_PREFLIGHT_INVALID"
_CANCEL_INVALID = "HOST_STORE_LEGACY_CANCEL_LINEAGE_INVALID"
_ISO_WITH_ZONE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
# 对现有未限长的旧字段使用显式迁移准入上界，按 UTF-8 字节计量。
_IDENTITY_BYTES = 256
_ERROR_BYTES = 65536
_DOCUMENT_BYTES = 16 * 1024 * 1024
_IDENTITY_FIELDS = (
    "pending_turn_id", "permit_id", "delivery_id", "delivery_key", "run_id", "source_run_id",
    "session_id", "scene_name", "service_type", "owner_boot_id", "lane", "lease_id", "resume_lease_id",
)
_ERROR_FIELDS = ("error_summary", "last_error_message", "last_resume_error_message")
_DOCUMENT_FIELDS = ("user_text", "reply_content", "metadata_json", "resume_source_json")
_NORMALIZED_REQUIRED_TEXT = {
    "pending_conversation_turns": ("session_id", "scene_name", "source_run_id", "user_text"),
    "reply_outbox": ("delivery_key", "session_id", "scene_name", "source_run_id", "reply_content"),
}
_PRIMARY_KEYS = dict(_TABLES)
_PENDING_SOURCE_STATES = {
    PendingConversationTurnState.ACCEPTED_BY_HOST,
    PendingConversationTurnState.PREPARED_BY_HOST,
    PendingConversationTurnState.SENT_TO_LLM,
}
_TERMINAL_RUN_VALUES = tuple(sorted(state.value for state in TERMINAL_STATES))


class LegacyHostStoreSemanticError(RuntimeError):
    """带固定代码和脱敏行位置的旧库迁移预检错误。"""

    def __init__(self, code: str, table: str, key_sha256: str | None, column: str, reason: str) -> None:
        """构造预检错误。

        Args:
            code: 语义或取消谱系的固定错误码。
            table: 冻结表名。
            key_sha256: 原主键字节的摘要，无法获取时为 None。
            column: 首个失败列。
            reason: 固定拒绝原因。

        Returns:
            无。

        Raises:
            无。
        """
        super().__init__(f"{code} {table}.{column} {reason}")
        self.code = code
        self.table = table
        self.primary_key_sha256 = key_sha256
        self.column = column
        self.reason = reason


@dataclass(frozen=True, slots=True)
class _LegacyRow:
    """只包含通过 SQLite 存储类型校验的源行。"""

    table: str
    values: dict[str, LegacyRowValue]

    def fail(self, column: str, reason: str, *, code: str = _SEMANTIC_INVALID) -> NoReturn:
        """拒绝当前行并绑定位置。

        Args:
            column: 失败列。
            reason: 固定语义原因。
            code: 固定错误码。

        Returns:
            无。

        Raises:
            LegacyHostStoreSemanticError: 当前行不通过预检。
        """
        key = self.values[_PRIMARY_KEYS[self.table]]
        assert isinstance(key, str)
        raise LegacyHostStoreSemanticError(code, self.table, hashlib.sha256(key.encode()).hexdigest(), column, reason)

    def time(self, column: str) -> datetime | None:
        """读取必须具有显式时区的 ISO 时间。

        Args:
            column: 时间列名，旧变体中可以结构性缺席。

        Returns:
            带时区的时间或 None。

        Raises:
            LegacyHostStoreSemanticError: 无法读取严格 ISO 时间。
        """
        value = self.values.get(column)
        if value is None:
            return None
        assert isinstance(value, str)
        if _ISO_WITH_ZONE.fullmatch(value) is None:
            self.fail(column, "TIME_FORMAT")
        try:
            return parse_dt(value)
        except ValueError:
            self.fail(column, "TIME_FORMAT")

    def enum(self, column: str, enum_type: type[Enum], *, optional: bool = False) -> None:
        """按现有 Host 枚举检查精确文本。

        Args:
            column: 枚举列名。
            enum_type: 实际公共枚举。
            optional: 是否接受 NULL 或结构性缺席。

        Returns:
            无。

        Raises:
            LegacyHostStoreSemanticError: 枚举不支持该值。
        """
        value = self.values.get(column)
        if optional and value is None:
            return
        try:
            enum_type(value)
        except ValueError:
            self.fail(column, "ENUM")


def _unique_json_object(
    pairs: list[tuple[str, PendingTurnSnapshotValue]],
) -> dict[str, PendingTurnSnapshotValue]:
    """构造无重复键的 JSON 对象。

    Args:
        pairs: 原有键值对，未丢弃重复键。

    Returns:
        保留全部键值的对象。

    Raises:
        ValueError: 出现重复键。
    """
    result: dict[str, PendingTurnSnapshotValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _json_object(row: _LegacyRow, column: str) -> dict[str, PendingTurnSnapshotValue]:
    """读取无重复键、非有限数或无效 Unicode 的 JSON 对象。

    Args:
        row: 已通过存储类型校验的旧行。
        column: JSON 文本列。

    Returns:
        可以交给现有 Host 读契约的 JSON 对象。

    Raises:
        LegacyHostStoreSemanticError: JSON 无法无损解释。
    """
    value = row.values[column]
    assert isinstance(value, str)
    try:
        result: PendingTurnSnapshotValue = json.loads(value, object_pairs_hook=_unique_json_object)
        if not isinstance(result, dict):
            row.fail(column, "JSON_OBJECT")
        # 还原转义字符再验证，拒绝孤立代理码及非有限数。
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        row.fail(column, "JSON_OBJECT")
    return result


def _validate_common_values(row: _LegacyRow) -> None:
    """校验历史文本上界及持久化交付上下文。

    Args:
        row: 已通过存储类型校验的旧行。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 文本或上下文不满足迁移契约。
    """
    for fields, limit in (
        (_IDENTITY_FIELDS, _IDENTITY_BYTES), (_ERROR_FIELDS, _ERROR_BYTES), (_DOCUMENT_FIELDS, _DOCUMENT_BYTES)
    ):
        for column in fields:
            value = row.values.get(column)
            if isinstance(value, str) and (
                len(value.encode("utf-8")) > limit or (fields is _IDENTITY_FIELDS and (not value or "\x00" in value))
            ):
                row.fail(column, "UTF8_BOUNDS")
    for column in _NORMALIZED_REQUIRED_TEXT.get(row.table, ()):
        value = row.values[column]
        assert isinstance(value, str)
        if not value or value != value.strip():
            row.fail(column, "TEXT_NORMALIZATION")
    if "metadata_json" in row.values:
        metadata = _json_object(row, "metadata_json")
        if dict(normalize_execution_delivery_context(metadata)) != metadata:
            row.fail("metadata_json", "DELIVERY_CONTEXT")


def _validate_times(row: _LegacyRow, start_column: str, end_column: str) -> None:
    """校验一对必填时间的先后关系。

    Args:
        row: 旧库行。
        start_column: 起始时间字段。
        end_column: 结束时间字段。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 时间格式或顺序错误。
    """
    start = row.time(start_column)
    end = row.time(end_column)
    assert start is not None and end is not None
    if end < start:
        row.fail(end_column, "TIME_ORDER")


def _validate_owner(row: _LegacyRow) -> None:
    """校验现有进程所有者的 PID 和启动时间。

    Args:
        row: run 或 permit 行。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 进程身份数值超出语义范围。
    """
    pid = row.values["owner_pid"]
    assert isinstance(pid, int)
    if pid <= 0:
        row.fail("owner_pid", "NUMERIC_RANGE")
    start = row.values["owner_process_start_time"]
    if isinstance(start, float) and (start < 0 or not math.isfinite(start)):
        row.fail("owner_process_start_time", "NUMERIC_RANGE")


def _validate_parents(cursor: sqlite3.Cursor, row: _LegacyRow) -> None:
    """按旧库完整二进制键验证 session 和 source run。

    Args:
        cursor: 同一迁移快照的关系验证游标。
        row: run、pending turn 或 reply outbox 行。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 引用缺失或 run 属于其他 session 或 scene。
        sqlite3.Error: SQLite 读失败。
    """
    session = row.values["session_id"]
    if session is not None and cursor.execute(
        "SELECT 1 FROM main.sessions WHERE session_id = ? COLLATE BINARY", (session,)
    ).fetchone() is None:
        row.fail("session_id", "SESSION_PARENT")
    if "source_run_id" not in row.values:
        return
    source = cursor.execute(
        """
        SELECT state IN (?, ?, ?, ?) FROM main.runs
        WHERE run_id = ? COLLATE BINARY AND session_id = ? COLLATE BINARY
          AND (scene_name IS NULL OR scene_name = ? COLLATE BINARY)
        """,
        (*_TERMINAL_RUN_VALUES, row.values["source_run_id"], session, row.values["scene_name"]),
    ).fetchone()
    if source is None:
        row.fail("source_run_id", "SOURCE_RUN_PARENT")
    if (
        row.table == "pending_conversation_turns"
        and row.values["state"] == PendingConversationTurnState.SENT_TO_LLM
        and row.values["resume_lease_id"] is not None
        and source[0] != 1
    ):
        row.fail("source_run_id", "RESUME_TERMINAL_PARENT")


def _validate_run(row: _LegacyRow) -> None:
    """核对现有 run 时间、状态与旧取消谱系。

    Args:
        row: 旧 runs 行。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 状态、时间或取消谱系冲突。
    """
    row.enum("state", RunState)
    state = RunState(row.values["state"])
    requested = row.values.get("cancel_requested_at")
    requested_reason = row.values.get("cancel_requested_reason")
    if (requested is None) != (requested_reason is None) or (
        state in ACTIVE_STATES and (requested is not None or requested_reason is not None)
    ):
        row.fail("cancel_requested_at", "CANCEL_LINEAGE", code=_CANCEL_INVALID)
    row.enum("cancel_requested_reason", RunCancelReason, optional=True)
    row.enum("cancel_reason", RunCancelReason, optional=True)
    if (state is RunState.CANCELLED) != (row.values.get("cancel_reason") is not None):
        # 未带取消列的已声明旧变体没有独立的终态原因。
        if "cancel_reason" in row.values:
            row.fail("cancel_reason", "STATE_NULLABILITY")

    created = row.time("created_at")
    started = row.time("started_at")
    completed = row.time("completed_at")
    cancelled = row.time("cancel_requested_at")
    assert created is not None
    if (state in TERMINAL_STATES) != (completed is not None):
        row.fail("completed_at", "STATE_NULLABILITY")
    if state in (RunState.RUNNING, RunState.FAILED) and started is None:
        row.fail("started_at", "STATE_NULLABILITY")
    if state in (RunState.CREATED, RunState.QUEUED) and started is not None:
        row.fail("started_at", "STATE_NULLABILITY")
    if started is not None and started < created:
        row.fail("started_at", "TIME_ORDER")
    if completed is not None and completed < (started or created):
        row.fail("completed_at", "TIME_ORDER")
    if cancelled is not None and (cancelled < created or (completed is not None and cancelled > completed)):
        row.fail("cancel_requested_at", "TIME_ORDER")
    _validate_owner(row)


def _validate_pending(row: _LegacyRow) -> None:
    """校验 pending turn 计数、租约和现有恢复反序列化契约。

    Args:
        row: 旧 pending turn 行。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: host 恢复状态不一致。
    """
    row.enum("state", PendingConversationTurnState)
    row.enum("pre_resume_state", PendingConversationTurnState, optional=True)
    state = PendingConversationTurnState(row.values["state"])
    pre_state = row.values["pre_resume_state"]
    lease = row.values["resume_lease_id"]
    # 完成路径先标记 SENT_TO_LLM，后清理 pending 行。清理前仍保留成组租约。
    retains_lease = state is PendingConversationTurnState.RESUMING or (
        state is PendingConversationTurnState.SENT_TO_LLM and (pre_state is not None or lease is not None)
    )
    if retains_lease:
        if pre_state not in _PENDING_SOURCE_STATES or lease is None:
            row.fail("resume_lease_id", "STATE_NULLABILITY")
        if row.values["last_resume_error_message"] is not None:
            row.fail("last_resume_error_message", "STATE_NULLABILITY")
    elif pre_state is not None or lease is not None:
        row.fail("resume_lease_id", "STATE_NULLABILITY")
    if row.values["resumable"] not in (0, 1):
        row.fail("resumable", "NUMERIC_RANGE")
    count = row.values["resume_attempt_count"]
    assert isinstance(count, int)
    if count < 0 or (retains_lease and count == 0):
        row.fail("resume_attempt_count", "NUMERIC_RANGE")
    _validate_times(row, "created_at", "updated_at")
    if row.values["resume_source_json"] != "":
        payload = _json_object(row, "resume_source_json")
        try:
            if (pre_state or state) == PendingConversationTurnState.ACCEPTED_BY_HOST:
                snapshot = deserialize_execution_contract_snapshot(payload)
                snapshot_session = snapshot.host_policy.session_key
            else:
                snapshot = deserialize_prepared_agent_turn_snapshot(payload)
                conversation = snapshot.conversation_session
                snapshot_session = conversation.session_id if conversation is not None else None
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            row.fail("resume_source_json", "RESUME_SNAPSHOT")
        if (
            not snapshot.service_name
            or snapshot.scene_name != row.values["scene_name"]
            or (snapshot_session is not None and snapshot_session != row.values["session_id"])
        ):
            row.fail("resume_source_json", "RESUME_IDENTITY")


def _validate_outbox(row: _LegacyRow) -> None:
    """校验投递状态、计数及原 writer 的租约和错误组合。

    Args:
        row: 旧 reply outbox 行。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 投递状态和持久化字段冲突。
    """
    row.enum("state", ReplyOutboxState)
    state = ReplyOutboxState(row.values["state"])
    needs_lease = state in (
        ReplyOutboxState.DELIVERY_IN_PROGRESS, ReplyOutboxState.DELIVERED, ReplyOutboxState.FAILED_TERMINAL
    )
    needs_error = state in (ReplyOutboxState.FAILED_RETRYABLE, ReplyOutboxState.FAILED_TERMINAL)
    if needs_lease != (row.values["lease_id"] is not None):
        row.fail("lease_id", "STATE_NULLABILITY")
    error = row.values["last_error_message"]
    if needs_error != (error is not None) or (isinstance(error, str) and not error.strip()):
        row.fail("last_error_message", "STATE_NULLABILITY")
    count = row.values["delivery_attempt_count"]
    assert isinstance(count, int)
    if count < 0 or (count == 0) != (state is ReplyOutboxState.PENDING_DELIVERY):
        row.fail("delivery_attempt_count", "NUMERIC_RANGE")
    _validate_times(row, "created_at", "updated_at")


def _validate_row(cursor: sqlite3.Cursor, table: str, values: dict[str, LegacyRowValue]) -> None:
    """把当前旧行交给其对应的读取契约。

    Args:
        cursor: 同一快照的父查询游标。
        table: 已通过精确结构校验的旧表名。
        values: 已通过存储类型校验的列。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 字段或关系契约失败。
        sqlite3.Error: 查询父行失败。
    """
    row = _LegacyRow(table, values)
    _validate_common_values(row)
    match table:
        case "sessions":
            row.enum("source", SessionSource)
            row.enum("state", SessionState)
            _validate_times(row, "created_at", "last_activity_at")
        case "runs":
            _validate_run(row)
            _validate_parents(cursor, row)
        case "pending_conversation_turns":
            _validate_pending(row)
            _validate_parents(cursor, row)
        case "reply_outbox":
            _validate_outbox(row)
            _validate_parents(cursor, row)
        case "permits":
            _validate_owner(row)
            row.time("acquired_at")


def preflight_legacy_host_store(connection: sqlite3.Connection) -> LegacyHostStoreContentRoots:
    """迁移前只读校验两种原始旧库，并返回已验证快照的内容根。

    Args:
        connection: 迁移所有者在维护边界内持有的 SQLite 事务连接。

    Returns:
        现有枚举、时间、交付、恢复及关系校验全部通过的五张表内容根。

    Raises:
        LegacyHostStoreSemanticError: 源快照、行存储或读取契约不受支持。
        HostStoreSchemaError: 旧库版本或目录不受支持。
        sqlite3.Error: SQLite 读操作失败。
    """
    try:
        return _scan_legacy_host_store(connection, partial(_validate_row, _tuple_cursor(connection)))
    except LegacyHostStoreContentError as exc:
        raise LegacyHostStoreSemanticError(
            _SEMANTIC_INVALID, exc.table, exc.primary_key_sha256, exc.column, exc.reason
        ) from None
