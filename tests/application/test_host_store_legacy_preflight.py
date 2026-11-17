"""迁移前以原 SQLite 写入口和合成坏行验证旧库语义。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from dayu.contracts.agent_execution import (
    AcceptedExecutionSpec,
    AcceptedModelSpec,
    AgentCreateArgs,
    ExecutionHostPolicy,
    ExecutionMessageInputs,
    ScenePreparationSpec,
)
from dayu.contracts.execution_options import ConversationMemorySettings, ExecutionOptions
from dayu.contracts.reply_outbox import ReplyOutboxSubmitRequest
from dayu.contracts.session import SessionSource
from dayu.host.concurrency import SQLiteConcurrencyGovernor
from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_content import read_legacy_host_store_content_roots
from dayu.host.host_store_legacy_preflight import LegacyHostStoreSemanticError, preflight_legacy_host_store
from dayu.host.host_store_schema import LegacyHostStoreCatalog
from dayu.host.pending_turn_store import PendingConversationTurnState, SQLitePendingConversationTurnStore
from dayu.host.prepared_turn import (
    AcceptedAgentTurnSnapshot,
    PreparedAgentTurnSnapshot,
    serialize_accepted_agent_turn_snapshot,
    serialize_prepared_agent_turn_snapshot,
)
from dayu.host.reply_outbox_store import SQLiteReplyOutboxStore
from dayu.host.run_registry import SQLiteRunRegistry
from dayu.host.session_registry import SQLiteSessionRegistry

pytestmark = pytest.mark.unit
_SCENE = "shadow"
_SESSION = "synthetic_session"
_INVALID = "HOST_STORE_LEGACY_SEMANTIC_PREFLIGHT_INVALID"
_CANCEL_INVALID = "HOST_STORE_LEGACY_CANCEL_LINEAGE_INVALID"


@pytest.fixture
def graph(tmp_path: Path) -> Iterator[HostStore]:
    """通过原写接口构造覆盖全部旧表的合成同源图。

    Args:
        tmp_path: 各测试独占目录。

    Yields:
        五张表都含有合成数据的 HostStore。

    Raises:
        sqlite3.Error: 写入源库失败。
    """
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        sessions = SQLiteSessionRegistry(store)
        sessions.create_session(SessionSource.INTERNAL, session_id=_SESSION, scene_name=_SCENE)
        runs = SQLiteRunRegistry(store, session_activity=sessions)
        run = runs.register_run(session_id=_SESSION, service_type=_SCENE, scene_name=_SCENE)
        runs.start_run(run.run_id)
        pending = SQLitePendingConversationTurnStore(store, session_activity=sessions)
        snapshot = AcceptedAgentTurnSnapshot(
            service_name=_SCENE,
            scene_name=_SCENE,
            host_policy=ExecutionHostPolicy(session_key=_SESSION, resumable=True),
            preparation_spec=ScenePreparationSpec(),
            message_inputs=ExecutionMessageInputs(user_message="合成输入"),
            accepted_execution_spec=AcceptedExecutionSpec(model=AcceptedModelSpec(model_name="synthetic")),
            execution_options=ExecutionOptions(),
            metadata={"filtered": False},
        )
        pending.upsert_pending_turn(
            session_id=_SESSION,
            scene_name=_SCENE,
            user_text="合成输入",
            source_run_id=run.run_id,
            resumable=True,
            state=PendingConversationTurnState.ACCEPTED_BY_HOST,
            resume_source_json=json.dumps(serialize_accepted_agent_turn_snapshot(snapshot)),
        )
        SQLiteReplyOutboxStore(store, session_activity=sessions).submit_reply(
            ReplyOutboxSubmitRequest(
                delivery_key="synthetic_delivery",
                session_id=_SESSION,
                scene_name=_SCENE,
                source_run_id=run.run_id,
                reply_content="合成输出",
            )
        )
        governor = SQLiteConcurrencyGovernor(store, lane_config={_SCENE: 1})
        assert governor.try_acquire(_SCENE) is not None
        yield store
    finally:
        store.close()


def test_accepts_real_writers_and_a_real_resuming_lease(graph: HostStore) -> None:
    """使用真实 writer 证明合法数据和恢复租约可读且零写入。

    Args:
        graph: 合成旧库。

    Returns:
        无。

    Raises:
        AssertionError: 实际 writer 状态或读回不匹配。
    """
    conn = graph.get_connection()
    pending_id, = conn.execute("SELECT pending_turn_id FROM pending_conversation_turns").fetchone()
    reply_id, = conn.execute("SELECT delivery_id FROM reply_outbox").fetchone()
    SQLitePendingConversationTurnStore(graph).record_resume_attempt(pending_id, max_attempts=2)
    reply = SQLiteReplyOutboxStore(graph).claim_reply(reply_id)
    assert reply.lease_id is not None
    SQLiteReplyOutboxStore(graph).mark_delivered(reply_id, lease_id=reply.lease_id)
    conn.execute("BEGIN IMMEDIATE")
    before = conn.total_changes
    verified = preflight_legacy_host_store(conn)
    assert verified == read_legacy_host_store_content_roots(conn)
    assert tuple(table.row_count for table in verified.tables) == (1, 1, 1, 1, 1)
    assert conn.total_changes == before
    conn.rollback()


def test_accepts_prepared_snapshot_and_historical_empty_snapshot(graph: HostStore) -> None:
    """使用真实序列化器验证准备态，同时验证设计允许的空快照表示。

    Args:
        graph: 合成旧库。

    Returns:
        无。

    Raises:
        AssertionError: 两种支持形态无法通过预检。
    """
    snapshot = PreparedAgentTurnSnapshot(
        service_name=_SCENE,
        scene_name=_SCENE,
        metadata={},
        business_concurrency_lane=None,
        timeout_ms=None,
        resumable=True,
        system_prompt="合成系统提示",
        messages=[],
        agent_create_args=AgentCreateArgs(runner_type="openai", model_name="synthetic"),
        selected_toolsets=(),
        execution_permissions=ScenePreparationSpec().execution_permissions,
        toolset_configs=(),
        trace_settings=None,
        conversation_memory_settings=ConversationMemorySettings(),
    )
    conn = graph.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    for payload in (json.dumps(serialize_prepared_agent_turn_snapshot(snapshot)), ""):
        conn.execute(
            "UPDATE pending_conversation_turns SET state = ?, resume_source_json = ?",
            (PendingConversationTurnState.PREPARED_BY_HOST.value, payload),
        )
        assert preflight_legacy_host_store(conn).catalog is LegacyHostStoreCatalog.CURRENT_FIVE
    conn.rollback()


def test_sent_turn_retains_complete_resume_lease_only_after_source_terminal(graph: HostStore) -> None:
    """覆盖旧 executor 已完成恢复、标记发送后尚未来得及清理的残留。

    Args:
        graph: 合成旧库。

    Returns:
        无。

    Raises:
        AssertionError: 旧 writer 的组合或父 run 限制验证失败。
    """
    conn = graph.get_connection()
    pending_id, run_id = conn.execute("SELECT pending_turn_id, source_run_id FROM pending_conversation_turns").fetchone()
    pending = SQLitePendingConversationTurnStore(graph)
    pending.record_resume_attempt(pending_id, max_attempts=2)
    pending.update_state(pending_id, state=PendingConversationTurnState.SENT_TO_LLM)
    conn.execute("BEGIN IMMEDIATE")
    with pytest.raises(LegacyHostStoreSemanticError, match="RESUME_TERMINAL_PARENT"):
        preflight_legacy_host_store(conn)
    conn.rollback()
    SQLiteRunRegistry(graph).complete_run(run_id)
    conn.execute("BEGIN IMMEDIATE")
    assert preflight_legacy_host_store(conn).catalog is LegacyHostStoreCatalog.CURRENT_FIVE
    conn.rollback()


def test_cancel_lineage_requires_quiescence_then_accepts_terminal_and_pre_cancel(graph: HostStore) -> None:
    """验证活动取消拒绝、终态谱系接受及无旧取消列的声明变体。

    Args:
        graph: 合成旧库。

    Returns:
        无。

    Raises:
        AssertionError: 原 writer 取消或旧变体行为与预期不符。
    """
    conn = graph.get_connection()
    run_id, = conn.execute("SELECT run_id FROM runs").fetchone()
    runs = SQLiteRunRegistry(graph)
    assert runs.request_cancel(run_id)
    conn.execute("BEGIN IMMEDIATE")
    with pytest.raises(LegacyHostStoreSemanticError, match=_CANCEL_INVALID) as error:
        preflight_legacy_host_store(conn)
    assert error.value.column == "cancel_requested_at"
    conn.rollback()
    runs.mark_cancelled(run_id)
    conn.execute("BEGIN IMMEDIATE")
    assert preflight_legacy_host_store(conn).catalog is LegacyHostStoreCatalog.CURRENT_FIVE
    for column in ("cancel_requested_at", "cancel_requested_reason", "cancel_reason"):
        conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
    assert preflight_legacy_host_store(conn).catalog is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    conn.rollback()


@pytest.mark.parametrize(
    ("statement", "expected_table", "column", "reason"),
    (
        ("UPDATE sessions SET source='alien'", "sessions", "source", "ENUM"),
        ("UPDATE sessions SET state='idle'", "sessions", "state", "ENUM"),
        ("UPDATE sessions SET scene_name=replace(hex(zeroblob(86)), '00', '界')", "sessions", "scene_name", "UTF8_BOUNDS"),
        ("UPDATE sessions SET last_activity_at='1980-01-01T00:00:00.000000Z'", "sessions", "last_activity_at", "TIME_ORDER"),
        ("UPDATE sessions SET created_at='2026-11-17T00:00:00'", "sessions", "created_at", "TIME_FORMAT"),
        ("""UPDATE sessions SET metadata_json='{"filtered":true,"filtered":false}'""", "sessions", "metadata_json", "JSON_OBJECT"),
        ("""UPDATE sessions SET metadata_json='{"filtered":"yes"}'""", "sessions", "metadata_json", "DELIVERY_CONTEXT"),
        (r"""UPDATE sessions SET metadata_json='{"delivery_channel":"\uD800"}'""", "sessions", "metadata_json", "JSON_OBJECT"),
        ("UPDATE runs SET started_at=NULL", "runs", "started_at", "STATE_NULLABILITY"),
        ("UPDATE runs SET completed_at='2026-11-17T00:00:00Z'", "runs", "completed_at", "STATE_NULLABILITY"),
        ("UPDATE runs SET owner_process_start_time=-1.25", "runs", "owner_process_start_time", "NUMERIC_RANGE"),
        ("UPDATE runs SET cancel_reason='stale'", "runs", "cancel_reason", "ENUM"),
        ("UPDATE pending_conversation_turns SET resumable=2", "pending_conversation_turns", "resumable", "NUMERIC_RANGE"),
        ("UPDATE pending_conversation_turns SET resume_attempt_count=-1", "pending_conversation_turns", "resume_attempt_count", "NUMERIC_RANGE"),
        ("UPDATE pending_conversation_turns SET resume_lease_id='extra'", "pending_conversation_turns", "resume_lease_id", "STATE_NULLABILITY"),
        ("UPDATE pending_conversation_turns SET resume_source_json='{}'", "pending_conversation_turns", "resume_source_json", "RESUME_SNAPSHOT"),
        ("UPDATE pending_conversation_turns SET session_id='missing'", "pending_conversation_turns", "resume_source_json", "RESUME_IDENTITY"),
        ("UPDATE reply_outbox SET session_id='missing'", "reply_outbox", "session_id", "SESSION_PARENT"),
        ("UPDATE reply_outbox SET source_run_id='missing'", "reply_outbox", "source_run_id", "SOURCE_RUN_PARENT"),
        ("UPDATE reply_outbox SET scene_name='different'", "reply_outbox", "source_run_id", "SOURCE_RUN_PARENT"),
        ("UPDATE reply_outbox SET delivery_attempt_count=1", "reply_outbox", "delivery_attempt_count", "NUMERIC_RANGE"),
        ("UPDATE reply_outbox SET state='delivered'", "reply_outbox", "lease_id", "STATE_NULLABILITY"),
        ("UPDATE reply_outbox SET last_error_message='unexpected'", "reply_outbox", "last_error_message", "STATE_NULLABILITY"),
        ("UPDATE reply_outbox SET delivery_key=' duplicate '", "reply_outbox", "delivery_key", "TEXT_NORMALIZATION"),
        ("UPDATE permits SET owner_pid=0", "permits", "owner_pid", "NUMERIC_RANGE"),
        ("UPDATE permits SET acquired_at='2026-11-17T00:00:00+00:98'", "permits", "acquired_at", "TIME_FORMAT"),
        ("UPDATE permits SET lane=CAST(x'c080' AS TEXT)", "permits", "lane", "VALUE_ENCODING"),
    ),
)
def test_hostile_exact_schema_row_rejects_without_writes(
    graph: HostStore, statement: str, expected_table: str, column: str, reason: str
) -> None:
    """验证 hostile 精确目录行在原事务内可定位地拒绝。

    Args:
        graph: 合成旧库。
        statement: 测试内的确定性坏数据变更。
        expected_table: 应报告的表。
        column: 应报告的首个列。
        reason: 应报告的稳定原因。

    Returns:
        无。

    Raises:
        AssertionError: 发生意外写入或诊断不匹配。
    """
    conn = graph.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(statement)
    before = conn.total_changes
    with pytest.raises(LegacyHostStoreSemanticError, match=_INVALID) as error:
        preflight_legacy_host_store(conn)
    assert (error.value.table, error.value.column, error.value.reason) == (expected_table, column, reason)
    assert error.value.primary_key_sha256 is not None
    assert conn.total_changes == before
    conn.rollback()


def test_parent_must_match_existing_session_binary_identity(graph: HostStore) -> None:
    """保持父主键真实存在，并拒绝跨会话拼接的 source run。

    Args:
        graph: 合成旧库。

    Returns:
        无。

    Raises:
        AssertionError: 跨会话拼接未被定位并拒绝。
    """
    other_session = "Synthetic_session"
    SQLiteSessionRegistry(graph).create_session(SessionSource.INTERNAL, session_id=other_session)
    conn = graph.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("UPDATE reply_outbox SET session_id=?", (other_session,))
    with pytest.raises(LegacyHostStoreSemanticError, match=_INVALID) as error:
        preflight_legacy_host_store(conn)
    assert error.value.column == "source_run_id"
    assert error.value.reason == "SOURCE_RUN_PARENT"
    conn.rollback()


def test_rejection_preserves_sqlite_source_and_wal_bytes(graph: HostStore, tmp_path: Path) -> None:
    """以预先提交的坏行验证拒绝后源文件、WAL 和版本字节保持一致。

    Args:
        graph: 合成旧库。
        tmp_path: 合成旧库所在目录。

    Returns:
        无。

    Raises:
        AssertionError: 源文件或 WAL 字节发生改变。
    """
    conn = graph.get_connection()
    conn.execute("UPDATE sessions SET metadata_json='[]'")
    database = tmp_path / "legacy.sqlite"
    wal = tmp_path / "legacy.sqlite-wal"
    before = (database.read_bytes(), wal.read_bytes())
    conn.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(LegacyHostStoreSemanticError, match="sessions.metadata_json JSON_OBJECT"):
            preflight_legacy_host_store(conn)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    finally:
        conn.rollback()
    assert (database.read_bytes(), wal.read_bytes()) == before
