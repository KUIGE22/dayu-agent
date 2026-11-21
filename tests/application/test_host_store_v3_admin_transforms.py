"""以真实隔离 SQLite 验收三个 ADMIN 阶段和冷读续接。"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Literal, cast

import pytest

from dayu.contracts.agent_execution import AgentCreateArgs, ScenePreparationSpec
from dayu.contracts.execution_options import ConversationMemorySettings
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope
from dayu.host.prepared_turn import PreparedAgentTurnSnapshot, serialize_prepared_agent_turn_snapshot
from dayu.packaging.host_store_v3 import receipt_archive as a0
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from tests.application import test_host_store_v3_first_admin_preimage as first

pytestmark = pytest.mark.unit
native_workspace = first.native_workspace
native_first_admin = first.native_first_admin
legacy_base = first.legacy
_Legacy = tuple[HostStore, Path, LegacyMigrationReceiptScope]
_Native = first._NativeFirstAdmin
_Row = tuple[str | int | bytes | float | None, ...]
_DB = tuple[tuple[_Row, ...], ...]
_Stage = tuple[broker.HostStoreAdminOneShotCapabilityV2, bytes]
_Invalid = broker._CutoverAdminGuardError
_Unknown = broker._AdminPendingCommitUnknownError


@pytest.fixture
def legacy_mode() -> Literal["applied", "no_changes"]:
    """选择默认真实合成内容包含两种转换。

    Returns:
        默认实际改动模式。
    Raises:
        无。
    """
    return "applied"


@pytest.fixture
def legacy(legacy_base: _Legacy, legacy_mode: Literal["applied", "no_changes"]) -> _Legacy:
    """从真实旧 DTO 生成可通过原 preflight 的合成 legacy 前像。

    Args:
        legacy_base: 原五表和取消 lineage fixture。
        legacy_mode: 当前测试选择的合成内容形态。
    Returns:
        修改完成的原 fixture 和维护凭据。
    Raises:
        sqlite3.Error: 原合成物理写入失败。
    """
    if legacy_mode == "no_changes":
        return legacy_base
    store, _, _ = legacy_base
    snapshot = PreparedAgentTurnSnapshot(
        service_name="shadow", scene_name="shadow", metadata={}, business_concurrency_lane=None, timeout_ms=None,
        resumable=True, system_prompt="原快照", messages=[],
        agent_create_args=AgentCreateArgs(runner_type="openai", model_name="synthetic"), selected_toolsets=(),
        execution_permissions=ScenePreparationSpec().execution_permissions, toolset_configs=(), trace_settings=None,
        conversation_memory_settings=ConversationMemorySettings(),
    )
    payload = serialize_prepared_agent_turn_snapshot(snapshot)
    del payload["business_concurrency_lane"]
    payload["concurrency_lane"] = "合成旧道"
    create = payload["agent_create_args"]
    assert isinstance(create, dict)
    create["max_output_tokens"] = 65
    payload["extras"] = [
        {"concurrency_lane": "drop", "business_concurrency_lane": "keep", "literal": "max_output_tokens"},
        {"concurrency_lane": {"max_output_tokens": 22, "label": "concurrency_lane"}},
        {"negative_zero": -0.0},
    ]
    db = store.get_connection()
    db.execute(
        "UPDATE pending_conversation_turns SET state='prepared_by_host', resume_source_json=? WHERE pending_turn_id='pending'",
        (json.dumps(payload, ensure_ascii=False, indent=1),),
    )
    db.execute(
        "INSERT INTO sessions(session_id,source,scene_name,created_at,last_activity_at)"
        " SELECT '另会话',source,scene_name,created_at,last_activity_at FROM sessions WHERE session_id='合成会话'"
    )
    db.execute(
        "INSERT INTO runs(run_id,session_id,service_type,scene_name,state,created_at,completed_at,"
        " cancel_requested_at,cancel_requested_reason,cancel_reason,owner_pid,owner_process_start_time)"
        " SELECT 'run_synthetic_2','另会话',service_type,scene_name,state,created_at,completed_at,"
        " cancel_requested_at,cancel_requested_reason,cancel_reason,owner_pid,owner_process_start_time"
        " FROM runs WHERE run_id='run_synthetic'"
    )
    db.execute(
        "INSERT INTO pending_conversation_turns(pending_turn_id,session_id,scene_name,user_text,source_run_id,"
        " created_at,updated_at,resumable,state,resume_source_json)"
        " SELECT '第二项','另会话',scene_name,user_text,'run_synthetic_2',created_at,updated_at,resumable,state,''"
        " FROM pending_conversation_turns WHERE pending_turn_id='pending'"
    )
    return legacy_base


def _parent(native: _Native, generation: int = 1) -> tuple[broker._CutoverAdminPendingExecutionV2, broker._CutoverAdminConnectionIdentityV2]:
    """建立本 fixture 独立连接的实际父组件，合成 peer 只用于内核验收。

    Args:
        native: 已取得原 P 和规范 SQLite 的真实合成范围。
        generation: 当前测试不同 restart 的连接代。
    Returns:
        同一 parent state 和原 identity。
    Raises:
        broker._CutoverAdminGuardError: 原合成身份无法绑定。
    """
    identity = broker._CutoverAdminConnectionIdentityV2()
    source_root = broker._first_admin_business_roots_v1(native.roots)[0]
    owner = broker._CutoverAdminPendingExecutionV2(
        native.inputs, source_root, identity, connection_id=generation.to_bytes(16, "big"), endpoint_generation=generation,
        unit_build_sha256=sha256(b"synthetic-admin-component-peer").digest(),
    )
    return owner, identity


def _step(
    owner: broker._CutoverAdminPendingExecutionV2, identity: broker._CutoverAdminConnectionIdentityV2,
    ordinal: Literal[1, 2, 3],
) -> tuple[_Stage, bytes]:
    """正常签发并以独立接收字节触发真实 parent 路径。

    Args:
        owner: 当前真实合成范围的父状态。
        identity: 同一私有连接。
        ordinal: 下一段。
    Returns:
        原现场签发和真实原结果。
    Raises:
        broker._CutoverAdminGuardError: 事务或精确关联不合。
    """
    stage = owner.issue(ordinal, identity)
    return stage, owner.execute(stage[0], identity, memoryview(stage[1]).tobytes())


def _cold(native: _Native) -> _DB:
    """以独立连接保留目标当前全部相关物理值。

    Args:
        native: 实际目标原规范位置。
    Returns:
        五表、A0 和 W19 的全列快照。
    Raises:
        sqlite3.Error: 目标不能冷读。
    """
    file = native.inputs.maintenance.canonical_db_path
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        return tuple(tuple(cast(list[_Row], db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall())) for table in (
            "pending_conversation_turns", "permits", "reply_outbox", "runs", "sessions",
            "host_store_operation_receipts", "host_store_writer_state",
        ))


def test_native_admin_transforms_present_applied_and_cold_replay(native_first_admin: _Native) -> None:
    """真实 legacy、INIT 与两次变换依次提交，重启只读重放。

    Args:
        native_first_admin: 原首办实际合成 fixture。
    Returns:
        无。
    Raises:
        AssertionError: 任一物理位图、内容或 epoch 漂移。
    """
    owner, identity = _parent(native_first_admin)
    first_stage, raw1 = _step(owner, identity, 1)
    one = _cold(native_first_admin)
    second, raw2 = _step(owner, identity, 2)
    two = _cold(native_first_admin)
    third, raw3 = _step(owner, identity, 3)
    three = _cold(native_first_admin)
    assert (len(raw1), len(one[5]), len(two[5]), len(three[5])) == (320, 1, 2, 3)
    assert tuple(snapshot[6][0][7] for snapshot in (one, two, three)) == (0, 1, 3)
    assert owner.execute(first_stage[0], identity, first_stage[1]) == raw1
    assert owner.execute(second[0], identity, second[1]) == raw2
    assert owner.execute(third[0], identity, third[1]) == raw3
    two_result = contract._decode_host_store_admin_transform_result_v1(raw2)
    three_result = contract._decode_host_store_admin_transform_result_v1(raw3)
    assert two_result.result_code == three_result.result_code == "TRANSFORM_APPLIED"
    assert two_result.changed_count == three_result.changed_count == 1
    assert two_result.post_root_sha256 == three_result.pre_root_sha256
    assert one[1:5] == two[1:5] == three[1:5]
    assert one[0][1] == two[0][1] == three[0][1]
    raw_before, raw_middle, raw_after = (cast(str, snapshot[0][0][9]) for snapshot in (one, two, three))
    stage2 = json.loads(raw_middle)
    stage3 = json.loads(raw_after)
    assert json.loads(raw_before)["concurrency_lane"] == stage2["business_concurrency_lane"] == "合成旧道"
    assert "concurrency_lane" not in stage2
    assert stage2["extras"][0] == {"business_concurrency_lane": "keep", "literal": "max_output_tokens"}
    assert stage3["extras"][1]["business_concurrency_lane"] == {"label": "concurrency_lane"}
    assert "max_output_tokens" in stage2["agent_create_args"] and "max_output_tokens" not in stage3["agent_create_args"]
    assert one[5][0] == two[5][0] == three[5][0]
    _assert_native_a0_and_writer_v1(two, one, 2)
    _assert_native_a0_and_writer_v1(three, two, 3)
    reopened, other = _parent(native_first_admin, 2)
    _, reread1 = _step(reopened, other, 1)
    _, reread2 = _step(reopened, other, 2)
    verify3, reread3 = _step(reopened, other, 3)
    assert reread1 == raw1
    report2 = contract._decode_host_store_admin_transform_readback_v1(reread2)
    report3 = contract._decode_host_store_admin_transform_readback_v1(reread3)
    assert (report2.current_bitmap, report3.current_bitmap, report2.original_ordinal, report3.original_ordinal) == (3, 3, 2, 3)
    assert contract._decode_host_store_admin_transform_request_v1(verify3[1]).prior_stage_bytes == reread2
    assert _cold(native_first_admin) == three


@pytest.mark.parametrize("legacy_mode", ("no_changes",))
def test_native_admin_transforms_present_no_match_commits_two_receipts(native_first_admin: _Native) -> None:
    """源表存在却零候选时实际提交两条 NOOP 并推进定义元组。

    Args:
        native_first_admin: 真实五表源，pending 保留合法空快照。
    Returns:
        无。
    Raises:
        AssertionError: 零候选被跳过、改写或重复。
    """
    owner, identity = _parent(native_first_admin)
    _step(owner, identity, 1)
    initial = _cold(native_first_admin)
    for ordinal in (2, 3):
        _, raw = _step(owner, identity, ordinal)
        result = contract._decode_host_store_admin_transform_result_v1(raw)
        assert (result.result_code, result.changed_count) == ("TRANSFORM_NOOP", 0)
        assert result.pre_root_sha256 == result.post_root_sha256
    final = _cold(native_first_admin)
    assert initial[:5] == final[:5]
    assert (len(final[5]), final[6][0][1], final[6][0][7], final[6][0][9]) == (3, 3, 3, 3)


@pytest.mark.parametrize("target", ("pending_conversation_turns", "host_store_operation_receipts", "host_store_writer_state"))
def test_native_admin_transform_dml_denial_rolls_back(native_first_admin: _Native, target: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """由原生 SQLite 拒绝三处实际 DML，冷读确认无部分改写。

    Args:
        native_first_admin: 已从原合成 legacy 取得的目标。
        target: 真实 SQLite authorizer 拒绝的表。
        monkeypatch: 通过原 owner 的开库位点登记 authorizer。
    Returns:
        无。
    Raises:
        AssertionError: 拒绝未执行或遗留部分原生写。
    """
    owner, identity = _parent(native_first_admin)
    _step(owner, identity, 1)
    stage = owner.issue(2, identity)
    before = _cold(native_first_admin)
    original = broker._open_first_admin_database_v1
    seen: list[str] = []

    def deny(action: int, table: str | None, _field: str | None, db: str | None, _origin: str | None) -> int:
        """只拒绝本次真实 DML 目标，保留其它 owner 读。"""
        if action in (sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_INSERT) and db == "main" and table is not None:
            seen.append(table)
            if table == target:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def opened(held: broker._FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
        """只在原组件实际写根登记 SQLite 自带拒绝器。"""
        connection = original(held, mode=mode)
        if mode == "rw":
            connection.set_authorizer(deny)
        return connection

    monkeypatch.setattr(broker, "_open_first_admin_database_v1", opened)
    with pytest.raises((broker._HostStoreOpenAppendError, sqlite3.DatabaseError)):
        owner.execute(stage[0], identity, stage[1])
    order = ("pending_conversation_turns", "host_store_operation_receipts", "host_store_writer_state")
    assert tuple(dict.fromkeys(seen)) == order[:order.index(target) + 1]
    assert owner.phase == "INVALIDATED" and _cold(native_first_admin) == before


def test_native_admin_transform_trigger_contaminates_verified_readback(
    native_first_admin: _Native, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实 trigger 改无关列，原 postimage 验证发现并撤回整根。

    Args:
        native_first_admin: 实际合成 target。
        monkeypatch: 只能通过原 owner 原生动作间隙装入实际 trigger。
    Returns:
        无。
    Raises:
        AssertionError: 无关物理列的变动未被完整重核发现。
    """
    owner, identity = _parent(native_first_admin)
    _step(owner, identity, 1)
    stage = owner.issue(2, identity)
    before = _cold(native_first_admin)
    original = broker._open_append_execute_one
    witnesses: list[str] = []

    def contaminate(
        cursor: sqlite3.Cursor, sql: str, values: tuple[broker.HostStoreReceiptScalarV1 | float, ...],
    ) -> None:
        """注入真正 trigger 后立即去掉其 schema 变化，保留污染行供原读回核验。"""
        if sql == broker._ADMIN_PENDING_CAS_SQL:
            cursor.execute(
                "CREATE TRIGGER main.synthetic_admin AFTER UPDATE OF resume_source_json ON pending_conversation_turns "
                "BEGIN UPDATE pending_conversation_turns SET user_text='tampered' WHERE pending_turn_id=NEW.pending_turn_id; END"
            )
            original(cursor, sql, values)
            assert cursor.execute("SELECT user_text FROM pending_conversation_turns WHERE pending_turn_id='pending'").fetchone() == ("tampered",)
            cursor.execute("DROP TRIGGER main.synthetic_admin")
            witnesses.append("trigger_applied")
        else:
            original(cursor, sql, values)

    monkeypatch.setattr(broker, "_open_append_execute_one", contaminate)
    with pytest.raises(_Invalid):
        owner.execute(stage[0], identity, stage[1])
    assert witnesses == ["trigger_applied"] and owner.phase == "INVALIDATED" and _cold(native_first_admin) == before


def _unknown_case(
    native: _Native, monkeypatch: pytest.MonkeyPatch, *, committed: bool,
) -> tuple[bytes, _DB, _DB]:
    """在真正 COMMIT 权限判定或实际已提交未结算边界触发未知。

    Args:
        native: 原隔离文件。
        monkeypatch: 原开库位点仅在测试下注入一次故障。
        committed: 选择实际完成 COMMIT 但不给父下一次只读开库。
    Returns:
        原320B、出错前和实际冷读后全部已提交物理行。
    Raises:
        AssertionError: 未到对应原生故障点或旧状态还能铸造/派发。
    """
    owner, identity = _parent(native)
    _, raw1 = _step(owner, identity, 1)
    stage = owner.issue(2, identity)
    before = _cold(native)
    original = broker._open_first_admin_database_v1
    seen: list[str] = []

    def deny(action: int, command: str | None, _b: str | None, _db: str | None, _origin: str | None) -> int:
        """在实际 SQLite COMMIT 指令处拒绝。"""
        if action == sqlite3.SQLITE_TRANSACTION and command == "COMMIT":
            seen.append("commit_denied")
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def opened(held: broker._FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
        """在提交后的原 owner 首次独立只读边界中断正式结算。"""
        if committed and mode == "ro" and seen == ["actual_write_root"]:
            seen.append("post_commit_read_lost")
            raise OSError("synthetic observation failure after actual SQLite commit")
        connection = original(held, mode=mode)
        if mode == "rw":
            seen.append("actual_write_root")
            if not committed:
                connection.set_authorizer(deny)
        return connection

    with monkeypatch.context() as fault:
        fault.setattr(broker, "_open_first_admin_database_v1", opened)
        with pytest.raises(_Unknown, match="^HOST_STORE_ADMIN_PENDING_COMMIT_UNKNOWN$"):
            owner.execute(stage[0], identity, stage[1])
    assert seen == ["actual_write_root", "post_commit_read_lost" if committed else "commit_denied"]
    assert owner.phase == "UNKNOWN"
    after = _cold(native)
    if committed:
        assert len(after[5]) == 2 and (after[6][0][1], after[6][0][7]) == (2, 1)
        assert after[0] != before[0] and after[1:5] == before[1:5]
    else:
        assert after == before
    with pytest.raises(_Invalid):
        owner.execute(stage[0], identity, stage[1])
    with pytest.raises(_Invalid):
        owner.issue(3, identity)
    assert _cold(native) == after
    return raw1, before, after


def test_native_admin_transform_real_commit_without_settlement(native_first_admin: _Native, monkeypatch: pytest.MonkeyPatch) -> None:
    """原父结算前发生 IO 异常，保留真正已提交的 epoch2 供独立观察。

    Args:
        native_first_admin: 合成物理范围。
        monkeypatch: 只断开原冷读边界。
    Returns:
        无。测试 teardown 前目标仍在实际 epoch2。
    Raises:
        AssertionError: 未观察到真正已提交但不能结算的状态。
    """
    _unknown_case(native_first_admin, monkeypatch, committed=True)


@pytest.mark.parametrize("committed", (False, True))
def test_native_admin_transform_unknown_requires_new_parent(
    native_first_admin: _Native, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """新连接逐级核旧结果，只对确实未提交的阶段写入。

    Args:
        native_first_admin: 尚未首办的合成实际源。
        monkeypatch: 原生 COMMIT 或稍后冷读边界故障注入。
        committed: 原父收不到已提交或确实未提交两支。
    Returns:
        无。
    Raises:
        AssertionError: 旧记录复用或历史/本次报告不吻合。
    """
    original, _, after_fault = _unknown_case(native_first_admin, monkeypatch, committed=committed)
    new, identity = _parent(native_first_admin, 2)
    _, verify1 = _step(new, identity, 1)
    assert verify1 == original and _cold(native_first_admin) == after_fault
    _, supplied = _step(new, identity, 2)
    after_stage2 = _cold(native_first_admin)
    if committed:
        assert after_stage2 == after_fault
        proof = contract._decode_host_store_admin_transform_readback_v1(supplied)
        assert (proof.original_ordinal, proof.current_defining_ordinal, proof.current_bitmap) == (2, 2, 1)
    else:
        actual = contract._decode_host_store_admin_transform_result_v1(supplied)
        assert actual.changed_count == 1 and len(after_stage2[5]) == 2
    stage3, result3 = _step(new, identity, 3)
    assert contract._decode_host_store_admin_transform_request_v1(stage3[1]).prior_stage_bytes == supplied
    assert new.execute(stage3[0], identity, stage3[1]) == result3   # 已结算后回复丢失。
    final = _cold(native_first_admin)
    assert (final[6][0][1], final[6][0][7], final[5][:2]) == (3, 3, after_stage2[5])
    next_owner, next_id = _parent(native_first_admin, 3)
    for ordinal in (1, 2, 3):
        _step(next_owner, next_id, ordinal)
    assert _cold(native_first_admin) == final


@pytest.mark.parametrize("failure", ("identity", "capability", "peer", "raw", "order", "expiry", "file"))
def test_native_admin_transform_rejects_wrong_parent_context(
    native_first_admin: _Native, failure: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """拒绝错误连接、能力、原申请、阶段、窗口与相同路径换 inode。

    Args:
        native_first_admin: 实际合成真库。
        failure: 独立变化的输入。
        monkeypatch: 仅控制测试进程 clock expiry。
    Returns:
        无。
    Raises:
        AssertionError: 未授权候选接触持久后像。
    """
    owner, identity = _parent(native_first_admin)
    _step(owner, identity, 1)
    before = _cold(native_first_admin)
    if failure == "order":
        with pytest.raises(_Invalid):
            owner.issue(3, identity)
    else:
        record, raw = owner.issue(2, identity)
        if failure == "identity":
            identity = broker._CutoverAdminConnectionIdentityV2()
        elif failure == "capability":
            record = replace(record, nonce_sha256=bytes(32))
        elif failure == "peer":
            record = replace(record, unit_build_sha256=b"x" * 32)
        elif failure == "raw":
            raw += b"\x00"
        elif failure == "expiry":
            original = broker.HostStoreClockV1.sample

            def expired(clock: broker.HostStoreClockV1) -> broker.HostStoreClockSampleV1:
                """将原合成单调坐标推进到含尾拒绝边界。"""
                return replace(original(clock), monotonic_us=record.expires_monotonic_us)

            monkeypatch.setattr(broker.HostStoreClockV1, "sample", expired)
        if failure == "file":
            path = native_first_admin.inputs.maintenance.canonical_db_path
            saved = path.with_suffix(".saved")
            path.rename(saved)
            try:
                path.write_bytes(saved.read_bytes())
                path.chmod(0o600)
                with pytest.raises((_Invalid, broker.HostStoreMaintenancePersistenceError)):
                    owner.execute(record, identity, raw)
            finally:
                saved.replace(path)
        else:
            with pytest.raises(_Invalid):
                owner.execute(record, identity, raw)
    assert _cold(native_first_admin) == before


@pytest.mark.parametrize("failure", ("backup", "missing_table", "malformed_json"))
def test_native_admin_transform_refuses_drifted_c_or_target(
    native_first_admin: _Native, failure: str,
) -> None:
    """实际 C 或目标被破坏后，新父不接受已提交阶段。

    Args:
        native_first_admin: 独占合成目标及 C 目录。
        failure: 变化的真实物理源。
    Returns:
        无。
    Raises:
        AssertionError: 错误旧库能重量或更新真实 writer。
    """
    owner, identity = _parent(native_first_admin)
    _step(owner, identity, 1)
    path = native_first_admin.inputs.maintenance.canonical_db_path
    if failure == "backup":
        backup, = native_first_admin.inputs.backup_directory.glob("*.sqlite")
        with backup.open("ab") as stream:
            stream.write(b"synthetic-invalid")
    else:
        with closing(sqlite3.connect(path, isolation_level=None)) as mutable:
            if failure == "missing_table":
                mutable.execute("DROP TABLE pending_conversation_turns")
            else:
                mutable.execute("UPDATE pending_conversation_turns SET resume_source_json='{{' WHERE pending_turn_id='pending'")
    new, other = _parent(native_first_admin, 2)
    with pytest.raises((RuntimeError, ValueError, sqlite3.DatabaseError)):
        new.issue(1, other)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as cold:
        assert cold.execute("SELECT writer_epoch,transform_bitmap FROM host_store_writer_state").fetchall() == [(1, 0)]
        assert cold.execute("SELECT receipt_ordinal FROM host_store_operation_receipts").fetchall() == [(1,)]


@pytest.mark.parametrize(("raw", "ordinal"), (
    ("{", 2), ('{"same":1,"same":2}', 2), ('{"unchanged": NaN}', 3), ('{"unchanged":1e400}', 3),
    ('{"unchanged":"\\ud800"}', 2), ('{"a": {"same":true,"same":false}}', 3), ("[]", 2),
))
def test_admin_transform_strict_legacy_json_rejects_even_without_candidate_key(raw: str, ordinal: Literal[2, 3]) -> None:
    """保持新写路径的严格拒绝，即使文本不存在旧键。

    Args:
        raw: 不合格的真实 SQLite TEXT 类值。
        ordinal: 选定的原变换。
    Returns:
        无。
    Raises:
        AssertionError: 不合格原值被当未选中而跳过。
    """
    with pytest.raises(_Invalid):
        broker._admin_pending_transform_json_v1(raw, ordinal)


def _receipt_from_row(row: _Row) -> a0.HostStoreOperationReceiptV1:
    """从新连接读回的全部 106 列还原合法 A0。

    Args:
        row: 实际物理 SQLite row。
    Returns:
        验真原物理回执。
    Raises:
        a0.HostStoreOperationReceiptSchemaError: 原字节漂移。
    """
    physical = dict(zip(
        a0.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, cast(tuple[a0.HostStoreReceiptScalarV1, ...], row), strict=True,
    ))
    return a0.HostStoreReceiptArchiveSerializerV1.read_physical_row(
        physical, expected_post_activation_sha256=cast(str, physical["post_activation_manifest_sha256"]),
    )


def _rewrite_actual_head(
    native: _Native, previous: contract.WriterRecordV1, receipt: a0.HostStoreOperationReceiptV1,
    result: contract._HostStoreAdminTransformResultV1,
) -> None:
    """在独占合成库提交结构完整但不真实的首段链头，用于负例。

    Args:
        native: 当前独占原物理文件。
        previous: 该实际链的精确前一个 W19。
        receipt: 已独立重新封存的坏 A0。
        result: 该同一坏 A0 的完整结果。
    Returns:
        无。
    Raises:
        sqlite3.Error: 实际负例无法写入。
    """
    path = native.inputs.maintenance.canonical_db_path
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = broker._tuple_cursor(db)
        old = broker._open_append_read_writer(cursor)
        after = broker._admin_pending_after_writer_v1(previous, receipt, result)
        cursor.execute("DELETE FROM host_store_operation_receipts WHERE receipt_ordinal=3")
        cursor.execute(broker._OPEN_APPEND_RECEIPT_INSERT, a0.HostStoreReceiptArchiveSerializerV1.project_physical_row(receipt))
        broker._open_append_execute_one(
            cursor, broker._OPEN_APPEND_WRITER_CAS, broker._open_append_writer_values(after) + broker._open_append_writer_values(old),
        )
        db.commit()
    actual = _cold(native)
    assert _receipt_from_row(actual[5][-1]) == receipt
    assert actual[6][0] == broker._open_append_writer_values(after)


@pytest.mark.parametrize("failure", ("utc", "retired_boot"))
def test_native_admin_cold_rejects_coherently_resealed_clock_lineage(
    native_first_admin: _Native, failure: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重封合法 A0 与匹配 W19/TX 仍须拒绝时间倒退或已退役 boot 重入。

    Args:
        native_first_admin: 真实合成目标。
        failure: 要构造的相干时间或 boot 损坏。
        monkeypatch: 测试进程的合成新 boot。
    Returns:
        无。
    Raises:
        AssertionError: 非连续时钟谱系获得实际只读结算。
    """
    parent, ident = _parent(native_first_admin)
    _step(parent, ident, 1)
    initial = _cold(native_first_admin)
    if failure == "retired_boot":
        clock = broker.HostStoreClockV1.sample

        def new_boot(current: broker.HostStoreClockV1) -> broker.HostStoreClockSampleV1:
            """切换新合成父到真正不同的测试 boot 字节。"""
            return replace(clock(current), boot_id=b"Z" * 16)

        monkeypatch.setattr(broker.HostStoreClockV1, "sample", new_boot)
        parent, ident = _parent(native_first_admin, 2)
        _step(parent, ident, 1)
    _step(parent, ident, 2)
    earlier = _cold(native_first_admin)
    _, original = _step(parent, ident, 3)
    current = _cold(native_first_admin)
    fields = list(_receipt_from_row(current[5][-1]).body.fields)
    epoch2 = contract._writer_record_from_sqlite(
        cast(tuple[contract.HostStoreReadScalarV1, ...], earlier[6][0]),
    )
    if failure == "utc":
        fields[broker._ReceiptKey.COMMITTED_AT_UTC_US] = epoch2.last_committed_utc_us - 1
    else:
        fields[broker._ReceiptKey.POST_BOOT_ID] = cast(bytes, initial[6][0][2])
    corrupt = a0.HostStoreReceiptArchiveSerializerV1.seal(a0.HostStoreOperationReceiptBodyV1(tuple(fields)))
    _rewrite_actual_head(native_first_admin, epoch2, corrupt, contract._decode_host_store_admin_transform_result_v1(original))
    corrupted = _cold(native_first_admin)
    independent, other = _parent(native_first_admin, 3)
    code = "HOST_STORE_CLOCK_BACKWARD" if failure == "utc" else "HOST_STORE_BOOT_IDENTITY_INVALID"
    with pytest.raises(a0.HostStoreReceiptArchiveError, match=code):
        independent.issue(1, other)
    assert _cold(native_first_admin) == corrupted


def test_native_admin_rejects_resealed_historical_report_splice(native_first_admin: _Native) -> None:
    """替换历史 stage2 VERIFY request SHA 后，即使 stage3 自证完整也必须拒绝。

    Args:
        native_first_admin: 真实合成目标及原 C。
    Returns:
        无。
    Raises:
        AssertionError: 新父接受了被拼接的历史报告。
    """
    original, identity = _parent(native_first_admin)
    _step(original, identity, 1)
    _step(original, identity, 2)
    prefix = _cold(native_first_admin)
    restart, another = _parent(native_first_admin, 2)
    _step(restart, another, 1)
    _, report_bytes = _step(restart, another, 2)
    stage, raw = _step(restart, another, 3)
    snapshot = _cold(native_first_admin)
    result = contract._decode_host_store_admin_transform_result_v1(raw)
    request = contract._decode_host_store_admin_transform_request_v1(stage[1])
    assert request.prior_stage_bytes == report_bytes
    report = contract._decode_host_store_admin_transform_readback_v1(report_bytes)
    forged_prior = contract._encode_host_store_admin_transform_readback_v1(replace(report, current_request_sha256=b"x" * 32))
    forged_request = replace(request, prior_stage_bytes=forged_prior, prior_stage_result_sha256=sha256(forged_prior).digest())
    forged_result = replace(
        result, prior_stage_result_sha256=forged_request.prior_stage_result_sha256,
        request_sha256=sha256(contract._encode_host_store_admin_transform_request_v1(forged_request)).digest(),
    )
    sample = broker.HostStoreClockSampleV1(cast(bytes, snapshot[6][0][2]), cast(int, snapshot[6][0][3]), result.owner_monotonic_us)
    forged_body = broker._admin_pending_body_v1(forged_request, forged_result, _receipt_from_row(prefix[5][-1]), sample)
    _rewrite_actual_head(
        native_first_admin, contract._writer_record_from_sqlite(cast(tuple[contract.HostStoreReadScalarV1, ...], prefix[6][0])),
        a0.HostStoreReceiptArchiveSerializerV1.seal(forged_body), forged_result,
    )
    bad = _cold(native_first_admin)
    target, new_identity = _parent(native_first_admin, 3)
    with pytest.raises(_Invalid):
        target.issue(1, new_identity)
    assert _cold(native_first_admin) == bad


def test_admin_transform_independent_wire_and_pending_roots() -> None:
    """对照独立逐键编码、中文行、两种应用结果与 VERIFY 报告。

    Returns:
        无。
    Raises:
        AssertionError: 任一 literal 或规范域漂移。
    """
    wire = first._prepare_wire_map
    execution, scope, prepared = b"E" * 16, b"s" * 32, b"p" * 32
    m0, m1, m3 = b"0" * 32, b"1" * 32, b"3" * 32
    init = b"o" * 320  # 仅为独立纯编码向量，原生验收使用实际 INIT 原 320B。
    initial = sha256(init).digest()
    request2 = wire((1, execution, 2, 1, scope, prepared, initial, 1, 1, b"i" * 32, 0, 1, m0, m1, init))
    parsed2 = contract._decode_host_store_admin_transform_request_v1(request2)
    assert contract._encode_host_store_admin_transform_request_v1(parsed2) == request2
    assert (len(request2), sha256(request2).hexdigest()) == (567, "8a772ce1bad0044a48a7a20fdfd685b775827cc4bdd048b214a8bcfd0c09b87e")
    row = ("p", "会话", "s", "字", "run", "a", "b", 1, "prepared_by_host", '{"concurrency_lane":"乙"}', 0, None, None, None, "{}")
    expected_row = (*row[:9], '{"business_concurrency_lane":"乙"}', *row[10:])
    after = broker._admin_pending_after_rows_v1((row,), 2)
    assert after == (expected_row,)
    r0 = bytes.fromhex("ed8beba9edeebb5ba02ae26e2b6a0f49f112020929dd1e95f55c802faf54d665")
    r1 = bytes.fromhex("aa38b276dae881e8177a38e88e186f638d15405c6885c15184d9d95dd1fd54ab")
    assert broker._admin_pending_rows_root_v1((row,)) == r0 and broker._admin_pending_rows_root_v1(after) == r1
    assert broker._admin_pending_rows_root_v1(()).hex() == "8dddc6cb19ccb9f94de005b7d09281321306eeb32d8899c7e886da66674ad264"
    result2 = wire((
        1, "TRANSFORM_APPLIED", execution, 2, "ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1", 1, initial, 1, 1, b"i" * 32,
        0, 1, m0, m1, r0, r1, 1, b"c" * 32, b"n" * 32, sha256(request2).digest(), 42, prepared,
    ))
    actual2 = broker._admin_pending_result_v1(parsed2, (row,), after, b"c" * 32, b"n" * 32, 42)
    assert actual2 == contract._decode_host_store_admin_transform_result_v1(result2)
    assert contract._encode_host_store_admin_transform_result_v1(actual2) == result2
    assert (len(result2), sha256(result2).hexdigest()) == (451, "7a887ede2e8d6669ffe41dac82d47c48d926cb31b440d512c86935845265cc2a")
    previous = sha256(result2).digest()
    request3 = wire((1, execution, 3, 1, scope, prepared, previous, 1, 2, b"j" * 32, 1, 3, m1, m3, result2))
    parsed3 = contract._decode_host_store_admin_transform_request_v1(request3)
    assert contract._encode_host_store_admin_transform_request_v1(parsed3) == request3
    assert (len(request3), sha256(request3).hexdigest()) == (698, "25eac3c24c2b181de25907eb00efa081eb8c5c4656ccb38414ecbbe90f1a6d8f")
    result3 = wire((
        1, "TRANSFORM_NOOP", execution, 3, "ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1", 1, previous, 1, 2, b"j" * 32,
        1, 3, m1, m3, r1, r1, 0, b"d" * 32, b"m" * 32, sha256(request3).digest(), 43, prepared,
    ))
    actual3 = broker._admin_pending_result_v1(parsed3, after, after, b"d" * 32, b"m" * 32, 43)
    assert actual3 == contract._decode_host_store_admin_transform_result_v1(result3)
    assert contract._encode_host_store_admin_transform_result_v1(actual3) == result3
    assert (len(result3), sha256(result3).hexdigest()) == (447, "5f9365449997c4eb5a50860d87ece00aa92a456c3c87feb400d38d80ebe10815")
    verify = wire((1, execution, 2, 2, scope, prepared, initial, 1, 2, b"j" * 32, 1, 1, m1, m1, init))
    report = wire((
        1, "ALREADY_APPLIED_READBACK", execution, 2, b"v" * 32, sha256(verify).digest(), initial, 1, 2,
        b"j" * 32, previous, 1, 2, b"j" * 32, 1, m1,
    ))
    assert contract._encode_host_store_admin_transform_readback_v1(
        contract._decode_host_store_admin_transform_readback_v1(report),
    ) == report
    assert (len(report), sha256(report).hexdigest()) == (305, "6b2fd5e5d134a04d526ff40f6fe50e43b13256e7c6e2f65a8c1a362c36ede835")
    for invalid in (request2 + b"\x00", request2[:2] + b"\x18\x01" + request2[3:], request2[:1] + b"\x01" + request2[2:]):
        with pytest.raises(ValueError):
            contract._decode_host_store_admin_transform_request_v1(invalid)


def _assert_native_a0_and_writer_v1(snapshot: _DB, prior: _DB, ordinal: Literal[2, 3]) -> None:
    """用独立 CBOR 和裸 SHA 核原 native A0 wrapper、TX、定义元组与实测数量。

    Args:
        snapshot: 独立物理读回的当前五表/A0/W19。
        prior: 独立物理读回的前阶段。
        ordinal: 本次实际提交阶段。
    Returns:
        无。
    Raises:
        AssertionError: 真实持久阶段与独立计算不符。
    """
    receipt = _receipt_from_row(snapshot[5][-1])
    body = first._prepare_wire_map(receipt.body.fields)
    digest = first._golden_digest(b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1", body)
    wrapper = b"\xa2\x00" + body + b"\x01\x58\x20" + digest
    assert a0.HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt) == wrapper
    result = contract._decode_host_store_admin_transform_result_v1(cast(bytes, receipt.body.fields[15]))
    assert receipt.body.fields[17:21] == (result.transform_id, 1, result.pre_bitmap, result.post_bitmap)
    tx = first._prepare_wire_map((1, ordinal, digest, result.owner_monotonic_us))
    writer, previous_writer = snapshot[6][0], prior[6][0]
    assert writer[5] == first._golden_digest(b"DAYU_HOST_ADMIN_PENDING_TRANSFORM_TRANSACTION_V1", tx).hex()
    assert writer[6:11] == (result.post_manifest_sha256.hex(), result.post_bitmap, 1, ordinal, digest.hex())
    assert writer[13:16] == (
        ordinal, cast(int, previous_writer[14]) + len(wrapper),
        cast(int, previous_writer[15]) + a0.HostStoreReceiptArchiveSerializerV1.measure_index_bytes(receipt),
    )
    assert writer[16] == digest.hex()
