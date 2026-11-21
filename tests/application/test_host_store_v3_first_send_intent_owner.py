"""以真实持围栏 SQLite 写根和独立只读连接验收首条 SEND_INTENT。"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from shutil import copyfile
from typing import cast
from uuid import UUID

import pytest

from dayu.contracts.agent_execution import parse_receipt_entry_v1
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_store_schema_fence import HostStoreSchemaFenceMode, acquire_host_store_schema_generation_fence
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    _hold_maintenance_scope,
)
from dayu.packaging.host_store_v3 import receipt_archive as a0
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.process_liveness import OwnerIdentity
from dayu.workspace_paths import build_host_store_default_path
from tests.application import test_host_store_v3_runtime_slot_owner as no_io
from tests.application import test_host_store_v3_schema_fence as generation

pytestmark = pytest.mark.unit
golden = no_io.golden
legacy = no_io.legacy
native = no_io.native
workspace = generation.workspace
_startup_authority = generation._startup_authority
_RUN = no_io._RUN_ID
_INVALID = broker._HostStoreOpenAppendError
_EVIDENCE_TABLES = (
    "runs", "run_outcome_escrows", "run_provider_receipts", "host_store_operation_receipts", "host_store_writer_state",
)
_DML = (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE)
_Request = contract._HostStoreFirstSendIntentRequestV1
_Rows = list[tuple[str | int | bytes | float | None, ...]]
_Snapshot = tuple[_Rows, ...]


@dataclass(frozen=True, slots=True)
class _Store:
    """隔离合成文件、规范工作区与已提交首办 writer。"""

    workspace: Path
    source: Path
    seed: contract.WriterRecordV1


@dataclass(frozen=True, slots=True)
class _Staged:
    """已独立提交 NO_IO 的合成私有 scope 与稳定请求。"""

    store: _Store
    request: _Request
    before: _Snapshot


@pytest.fixture
def store(native: no_io._Fresh, workspace: Path) -> _Store:
    """将原组件已提交的合成前像置于规范数据库位置，建真实 generation fence。

    Args:
        native: 原首办组件实际提交的合成文件。
        workspace: 可通过原物理边界的合成目录。
    Returns:
        合成测试私有工作区及原首办 writer。
    Raises:
        OSError: 无法建立合成文件或实际围栏。
    """
    source, _, seed = native
    target = build_host_store_default_path(workspace)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(target)) as destination:
            original.backup(destination)
            assert destination.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    target.chmod(0o600)
    generation._publish(workspace)
    return _Store(workspace, target, seed)


@contextmanager
def _owner(store: _Store) -> Iterator[broker._FirstSendIntentFilesV1]:
    """持有原规范目录与同一路径实际 generation。

    Args:
        store: 当前合成规范物理库。
    Yields:
        同一文件和原实际 fence。
    Raises:
        OSError: 原目录、文件或 generation 核对失败。
    """
    with _hold_maintenance_scope(str(store.source), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1) as db:
        with acquire_host_store_schema_generation_fence(
            str(store.workspace), scope=db.scope, mode=HostStoreSchemaFenceMode.SHARED,
            deadline_monotonic_ns=generation._deadline(),
        ) as fence:
            with broker._hold_host_store_first_send_intent_files_v1(db, fence) as held:
                yield held


def _snapshot(connection: sqlite3.Connection) -> _Snapshot:
    """取得五表全部实际 SQLite 值。

    Args:
        connection: 当前物理 SQLite 快照。
    Returns:
        物理行在原稳定序下的投影。
    Raises:
        sqlite3.Error: 实际读取失败。
    """
    return tuple(
        cast(_Rows, connection.execute(f"SELECT * FROM main.{table} ORDER BY 1").fetchall())
        for table in _EVIDENCE_TABLES
    )


def _cold_snapshot(store: _Store) -> _Snapshot:
    """由另一个原生只读连接核对真实提交可见性。

    Args:
        store: 同一个合成物理库。
    Returns:
        当前实际已提交五表。
    Raises:
        sqlite3.Error: 无法打开或读取实际 SQLite。
    """
    with closing(sqlite3.connect(store.source.as_uri() + "?mode=ro", uri=True)) as cold:
        return _snapshot(cold)


def _reserve(connection: sqlite3.Connection, run: str = _RUN) -> _Request:
    """沿原 NO_IO 私有前像与写路径预留一项，根提交单独进行。

    Args:
        connection: 完整原写事务。
        run: 测试作用域中的合成 Host run。
    Returns:
        精确引用本次原 A0 的 phase0 逻辑值。
    Raises:
        broker._HostStoreOpenAppendError: 原 NO_IO 核失败。
    """
    before = broker._open_append_read_writer(broker._tuple_cursor(connection))
    now = before.last_committed_utc_us + 1
    request = contract.HostStoreRuntimeSlotReserveRequestV1(
        authority=no_io._authority(now, run), service_type=no_io._SERVICE, scene_name=no_io._SCENE,
    )
    result = broker._execute_host_store_runtime_slot_reserve_v1(
        connection, request, OwnerIdentity(198, 423.125, str(UUID(bytes=before.boot_id))),
        broker.HostStoreClockSampleV1(before.boot_id, now, before.last_clock_monotonic_us + 1),
        chain_boot_ids=frozenset({before.boot_id}),
    )
    return _Request(
        authority=request.authority, provider_request_fingerprint=b"p" * 32, route_sha256=b"r" * 32, model_sha256=None,
        account_sha256=b"a" * 32, no_io_receipt_ordinal=result.receipt_ordinal,
        no_io_receipt_sha256=bytes.fromhex(result.receipt_sha256),
    )


@pytest.fixture
def staged(store: _Store) -> _Staged:
    """完整实际提交原 NO_IO，退出原写连接后才供应首叶测试。

    Args:
        store: 当前独占合成数据库。
    Returns:
        原提交后的已知源与完整冷前像。
    Raises:
        sqlite3.Error: 原根写入或提交失败。
    """
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        request = _reserve(writer)
        writer.commit()
    return _Staged(store, request, _cold_snapshot(store))


def _apply(
    held: broker._FirstSendIntentFilesV1, writer: sqlite3.Connection, request: _Request, *, utc: int | None = None,
) -> broker._HostStoreRuntimeSlotAppliedV1:
    """进入实际原子首叶接口，使用已核 writer 模拟 owner 的时钟来源。

    Args:
        held: 同 SQLite 根当前真实 held 范围。
        writer: 此 holder 实际开启的连接。
        request: 原闭合逻辑输入。
        utc: 测试需要的确切观察时间。
    Returns:
        本次实际首叶结果及 A0 定位。
    Raises:
        broker._HostStoreOpenAppendError: 写入或历史证据失配。
    """
    state = broker._open_append_read_writer(broker._tuple_cursor(writer))
    sample = broker.HostStoreClockSampleV1(
        state.boot_id, state.last_committed_utc_us + 1 if utc is None else utc, state.last_clock_monotonic_us + 1,
    )
    return broker._execute_host_store_first_send_intent_v1(
        held, writer, request, sample, chain_boot_ids=frozenset({state.boot_id}),
    )


def test_first_send_atomic_commit_lost_ack_and_interleaved_cold_replay(staged: _Staged) -> None:
    """观察真实提交、前后合法交错、过期精确重放和零写。

    Args:
        staged: 已提交 NO_IO 的实际隔离库。
    Returns:
        无。
    Raises:
        AssertionError: 原物理记录、结果或只读恢复漂移。
    """
    store, request = staged.store, staged.request
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        _reserve(writer, "run_" + "39" * 16)
        writer.commit()
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        baseline = _snapshot(writer)
        _apply(held, writer, request)
        assert _cold_snapshot(store) == baseline
        writer.commit()  # 模拟原调用者已持久但没有收到结果。
        after = _snapshot(writer)
        assert after[0] == baseline[0] and len(after[2]) == 1 and len(after[3]) == len(baseline[3]) + 1
        before_escrow = next(row for row in baseline[1] if row[0] == _RUN)
        escrow = next(row for row in after[1] if row[0] == _RUN)
        leaf = after[2][0]
        assert len(escrow) == 24 and len(leaf) == 21 and len(after[3][-1]) == 106 and len(after[4][0]) == 19
        assert escrow[:13] == before_escrow[:13] and escrow[14:21] == before_escrow[14:21]
        assert (escrow[13], *escrow[21:]) == ("SEND_INTENT_COMMITTED", 1, before_escrow[22], leaf[20])
        assert leaf[:12] == escrow[:12]
        assert leaf[12:17] == (0, 0, "SEND_INTENT", "NOT_OBSERVED", None)
        assert after[4][0][1] == cast(int, baseline[4][0][1]) + 1
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        replay = _apply(held, writer, request, utc=request.authority[8] + 10)
        assert _snapshot(writer) == after
        write_count = writer.total_changes
        assert write_count == 0
        _reserve(writer, "run_" + "40" * 16)
        writer.commit()
    observed: list[int] = []

    def only_read(action: int, _a: str | None, _b: str | None, _db: str | None, _origin: str | None) -> int:
        """以实际 SQLite authorizer 禁止任意 DML。

        Returns:
            对写拒绝，其余允许。
        Raises:
            无。
        """
        if action in _DML:
            observed.append(action)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    final = _cold_snapshot(store)
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="ro") as cold:
        cold.set_authorizer(only_read)
        original = broker._read_host_store_first_send_intent_v1(held, cold, request)
        assert original == replay and cold.total_changes == 0 and not observed
        entry = parse_receipt_entry_v1(replay.result_bytes)
        assert (entry.lifecycle_ordinal, entry.request_fingerprint, entry.receipt_sha256) == (0, "70" * 32, leaf[19])
        assert contract._decode_host_store_first_send_intent_request_v1(cast(bytes, after[3][-1][7])) == request
        assert replay.receipt_ordinal == cast(int, after[3][-1][0])
    assert _cold_snapshot(store) == final


def test_first_send_uncommitted_no_io_and_same_connection_are_rejected(store: _Store) -> None:
    """独立 SQLite 快照拒绝尚未提交的前驱，读入口拒绝写连接。

    Args:
        store: 仅提交了首办的实际隔离库。
    Returns:
        无。
    Raises:
        AssertionError: 非独立或未提交证据获得成功。
    """
    initial = _cold_snapshot(store)
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        request = _reserve(writer)
        pending = _snapshot(writer)
        with pytest.raises(_INVALID):
            broker._read_host_store_first_send_intent_v1(held, writer, request)
        with pytest.raises(_INVALID):
            _apply(held, writer, request)
        assert writer.in_transaction and _snapshot(writer) == pending and _cold_snapshot(store) == initial
        writer.rollback()
    assert _cold_snapshot(store) == initial


@pytest.mark.parametrize("target", _EVIDENCE_TABLES[1:])
def test_first_send_four_dml_fail_as_one_unit(staged: _Staged, target: str) -> None:
    """依次拒绝四个真实 DML 后核对同根与冷库均撤销。

    Args:
        staged: 原 NO_IO 已独立提交。
        target: 此次 SQLite authorizer 拒绝的表。
    Returns:
        无。
    Raises:
        AssertionError: 未到预期故障点或留下部分写。
    """
    seen: list[str] = []

    def deny(action: int, table: str | None, _field: str | None, db: str | None, _origin: str | None) -> int:
        """记录实际 DML，拒绝本轮目标表。

        Returns:
            SQLite 确切 authorizer 结果。
        Raises:
            无。
        """
        if db == "main" and table is not None and action in _DML:
            seen.append(table)
            if table == target:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with _owner(staged.store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        writer.set_authorizer(deny)
        with pytest.raises(_INVALID):
            _apply(held, writer, staged.request)
        writer.set_authorizer(None)
        order = ("run_provider_receipts", "run_outcome_escrows", "host_store_operation_receipts", "host_store_writer_state")
        assert tuple(dict.fromkeys(seen)) == order[:order.index(target) + 1]
        assert writer.in_transaction and _snapshot(writer) == staged.before
        assert _cold_snapshot(staged.store) == staged.before
        _apply(held, writer, staged.request)
        writer.rollback()
    assert _cold_snapshot(staged.store) == staged.before


@pytest.mark.parametrize("variant", ("locator", "digest", "authority", "expiry", "partial", "clone", "removed", "replacement"))
def test_first_send_refuses_spliced_or_incomplete_fresh_source(staged: _Staged, variant: str) -> None:
    """拒绝错误证据、到期、部分后像或非原文件上的首次操作。

    Args:
        staged: 原 NO_IO 实际提交的合成库。
        variant: 当前真实故障切点。
    Returns:
        无。
    Raises:
        AssertionError: 错误源产生写入。
    """
    request, store = staged.request, staged.store
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        candidate = request
        clock = None
        if variant == "locator":
            candidate = replace(request, no_io_receipt_ordinal=1)
        elif variant == "digest":
            candidate = replace(request, no_io_receipt_sha256=bytes(32))
        elif variant == "authority":
            authority = request.authority
            candidate = replace(request, authority=(*authority[:7], authority[7] - 1, *authority[8:]))
        elif variant == "expiry":
            clock = request.authority[8]
        elif variant == "partial":
            writer.execute("UPDATE main.run_outcome_escrows SET version=1 WHERE run_id=?", (_RUN,))
        elif variant == "clone":
            clone = store.source.with_name("clone.sqlite")
            with closing(sqlite3.connect(clone)) as other, closing(sqlite3.connect(store.source)) as actual:
                actual.backup(other)
                with pytest.raises(_INVALID):
                    _apply(held, other, request)
            assert _snapshot(writer) == staged.before
            return
        elif variant in ("removed", "replacement"):
            old = store.source.with_name("replaced.sqlite")
            store.source.rename(old)
            try:
                if variant == "replacement":
                    copyfile(old, store.source)
                    store.source.chmod(0o600)
                with pytest.raises(_INVALID, match="^HOST_STORE_OPEN_RECEIPT_APPEND_INVALID$") as refused:
                    _apply(held, writer, request)
                assert refused.value.__cause__ is None
            finally:
                old.replace(store.source)
            assert _snapshot(writer) == staged.before
            return
        visible = _snapshot(writer)
        with pytest.raises(_INVALID):
            _apply(held, writer, candidate, utc=clock)
        assert writer.in_transaction and _snapshot(writer) == visible
        writer.rollback()
    assert _cold_snapshot(store) == staged.before


def test_first_send_trigger_readback_tamper_rolls_back(staged: _Staged) -> None:
    """真正触发器更改叶实际后像，核对保存点撤销四写。

    Args:
        staged: 原 NO_IO 实际隔离库。
    Returns:
        无。
    Raises:
        AssertionError: 写后变异未产生拒绝或留下部分行。
    """
    with _owner(staged.store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        writer.execute(
            "CREATE TRIGGER main.synthetic_first_send AFTER INSERT ON run_provider_receipts BEGIN "
            "UPDATE run_provider_receipts SET receipt_sha256=printf('%064d',0) WHERE run_id=NEW.run_id; END"
        )
        with pytest.raises(_INVALID):
            _apply(held, writer, staged.request)
        assert writer.in_transaction and _snapshot(writer) == staged.before
        assert _cold_snapshot(staged.store) == staged.before
        writer.rollback()
    assert _cold_snapshot(staged.store) == staged.before


def _a0(connection: sqlite3.Connection, ordinal: int) -> a0.HostStoreOperationReceiptV1:
    """读取同一物理活动段中的原 106 列。

    Args:
        connection: 当前独占的合成 SQLite 连接。
        ordinal: 精确 A0 全局序号。
    Returns:
        由原结构读回器验证的实际回执。
    Raises:
        a0.HostStoreOperationReceiptSchemaError: 原物理回执失配。
    """
    cursor = broker._tuple_cursor(connection)
    raw = cursor.execute(broker._NO_IO_RECEIPT_SELECT + " WHERE receipt_ordinal=?", (ordinal,)).fetchone()
    assert raw is not None
    writer = broker._open_append_read_writer(cursor)
    return broker._runtime_slot_read_receipt_v1(cursor, raw, broker._open_append_live_archive_v1(cursor, writer, ()))


def _rewrite_a0(
    receipt: a0.HostStoreOperationReceiptV1, ordinal: int, *,
    wire: tuple[bytes, bytes, bytes] | None = None, prior_hash: bytes | None = None,
) -> a0.HostStoreOperationReceiptV1:
    """在破坏性测试库构造结构仍合法的失序或脱链回执。

    Args:
        receipt: 实际已提交的原 A0。
        ordinal: 本测试伪造的新序位。
        wire: 首叶新逻辑请求及两个域摘要。
        prior_hash: 本测试伪造的回执前驱。
    Returns:
        原 A0 Serializer 封装的合成负例。
    Raises:
        a0.HostStoreOperationReceiptSchemaError: 合成负例意外破坏原结构合同。
    """
    fields = list(receipt.body.fields)
    fields[0:3] = (ordinal, 1, ordinal)
    fields[9:11] = (ordinal - 1, ordinal)
    if wire is not None:
        fields[6:9] = wire
    if prior_hash is not None:
        fields[broker._ReceiptKey.PRIOR_RECEIPT_SHA256] = prior_hash
    return a0.HostStoreReceiptArchiveSerializerV1.seal(a0.HostStoreOperationReceiptBodyV1(tuple(fields)))


@pytest.mark.parametrize("variant", ("fingerprint", "leaf", "disconnected", "late"))
def test_first_send_cold_replay_rejects_spliced_entry_and_unordered_chain(staged: _Staged, variant: str) -> None:
    """相同逻辑槽不允许新指纹、移植叶、游离前驱或晚前驱。

    Args:
        staged: 独立提交 NO_IO 的合成真实库。
        variant: 要核对的实际读回冲突或破坏。
    Returns:
        无。
    Raises:
        AssertionError: 错误链或实体获得重放结果或额外写入。
    """
    request, store = staged.request, staged.store
    interposed = None
    if variant == "disconnected":
        with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
            interposed = _reserve(writer, "run_" + "39" * 16)
            writer.commit()
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        sent = _apply(held, writer, request)
        writer.commit()
    candidate = request
    if variant == "fingerprint":
        candidate = replace(request, provider_request_fingerprint=b"q" * 32)
    else:
        # 只在合成负例上破坏已提交记录，同时使错误后的物理值可冷读。
        with closing(sqlite3.connect(store.source, isolation_level=None)) as mutation:
            mutation.execute("BEGIN IMMEDIATE")
            if variant == "leaf":
                mutation.execute("UPDATE main.run_provider_receipts SET receipt_sha256=? WHERE run_id=?", ("aa" * 32, _RUN))
            elif variant == "disconnected":
                assert interposed is not None
                number = interposed.no_io_receipt_ordinal
                wrong = _rewrite_a0(_a0(mutation, number), number, prior_hash=b"x" * 32)
                mutation.execute("DELETE FROM main.host_store_operation_receipts WHERE receipt_ordinal=?", (number,))
                mutation.execute(broker._OPEN_APPEND_RECEIPT_INSERT, a0.HostStoreReceiptArchiveSerializerV1.project_physical_row(wrong))
                assert _a0(mutation, number) == wrong
            else:
                no_io_ordinal, send_ordinal = request.no_io_receipt_ordinal, sent.receipt_ordinal
                source = _rewrite_a0(_a0(mutation, no_io_ordinal), send_ordinal)
                candidate = replace(
                    request, no_io_receipt_ordinal=send_ordinal, no_io_receipt_sha256=bytes.fromhex(source.receipt_sha256),
                )
                raw, digest, semantic = contract._first_send_request_wire_v1(candidate)
                early = _rewrite_a0(_a0(mutation, send_ordinal), no_io_ordinal, wire=(digest, raw, semantic))
                mutation.execute(
                    "DELETE FROM main.host_store_operation_receipts WHERE receipt_ordinal IN (?,?)", (no_io_ordinal, send_ordinal),
                )
                for value in (early, source):
                    mutation.execute(
                        broker._OPEN_APPEND_RECEIPT_INSERT, a0.HostStoreReceiptArchiveSerializerV1.project_physical_row(value),
                    )
                assert _a0(mutation, no_io_ordinal) == early and _a0(mutation, send_ordinal) == source
            mutation.commit()
    bad_snapshot = _cold_snapshot(store)
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="ro") as cold:
        with pytest.raises(_INVALID):
            broker._read_host_store_first_send_intent_v1(held, cold, candidate)
        assert cold.total_changes == 0 and _snapshot(cold) == bad_snapshot
    with _owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
        with pytest.raises(_INVALID):
            _apply(held, writer, candidate)
        assert writer.total_changes == 0 and _snapshot(writer) == bad_snapshot
    assert _cold_snapshot(store) == bad_snapshot
