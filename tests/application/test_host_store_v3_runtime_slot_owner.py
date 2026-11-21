"""在实际 SQLite 文件核对 NO_IO 持久内核的四表物理边界。"""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest

from dayu.contracts.agent_execution import ProviderObservationAuthorityV1, SinkKeyInputV1, hash_sink_key_input_v1
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope
from dayu.host.host_store_v3_operation_contracts import WriterRecordV1
from dayu.host.host_store import HostStore
from dayu.packaging.host_store_v3 import receipt_archive as a0
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.process_liveness import OwnerIdentity
from tests.application import test_host_store_v3_first_admin_preimage as admin_fixture
from tests.application import test_host_store_v3_receipt_archive as a0_fixture

pytestmark = pytest.mark.unit
legacy = admin_fixture.legacy
golden = admin_fixture.golden
_CODEC = a0.HostStoreReceiptArchiveSerializerV1
_INVALID = "^HOST_STORE_OPEN_RECEIPT_APPEND_INVALID$"
_UNUSABLE = "^HOST_STORE_OPEN_RECEIPT_APPEND_CONNECTION_UNUSABLE$"
_RUN_ID = "run_" + "38" * 16
_SERVICE = "synthetic-noio"
_SCENE = "合成准备"
_OWNER_START = 423.125
_FOCAL_TABLES = (
    ("runs", "run_id"),
    ("run_outcome_escrows", "run_id"),
    ("host_store_operation_receipts", "receipt_ordinal"),
    ("host_store_writer_state", "singleton_id"),
)
_SQLValue = a0.HostStoreReceiptScalarV1 | float
_Rows = list[tuple[_SQLValue, ...]]
_Snapshot = tuple[_Rows, ...]
_Fresh = tuple[Path, a0.HostStoreOperationReceiptV1, WriterRecordV1]


@pytest.fixture
def native(
    tmp_path: Path, legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], golden: a0_fixture._Fixture,
) -> _Fresh:
    """使用实物旧库迁移和首办组件的真实 COMMIT 作为当前 writer。

    Args:
        tmp_path: 当前测试隔离目录。
        legacy: 合成旧库、维护目录和原锁作用域。
        golden: 已接受 A0 结构向量。
    Returns:
        原文件、已提交 A0 和十九列 writer。合成定义只用于内核测试。
    Raises:
        sqlite3.Error: 原文件或原组件持久化失败。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    _, first, before = admin_fixture._native_rotation_init(source, directory, scope, golden)
    return source, first, before


def _authority(now: int, run: str = _RUN_ID) -> ProviderObservationAuthorityV1:
    """构成结构合法的原十三项，仅供应原生物理测试。

    Args:
        now: 固定首办后相邻 UTC 微秒。
        run: 当前目标 run。
    Returns:
        原具名顺序的测试值。
    Raises:
        ValueError: 原中立 sink 约束失配。
    """
    tenant, job, correlation, original, send = (UUID(int=value) for value in (41, 42, 43, 44, 45))
    sink = hash_sink_key_input_v1(SinkKeyInputV1(1, tenant, job, correlation, run))
    return tenant, job, correlation, run, original, send, 1, now - 1, now + 501, 0, sink, "ab" * 32, "cd" * 32


def _projection(
    first: a0.HostStoreOperationReceiptV1, before: WriterRecordV1,
) -> broker._HostStoreRuntimeSlotProjectionV1:
    """生成依原 A0 共同字段关联的 synthetic 物理投影。

    Args:
        first: 文件已提交的实际首办回执。
        before: 同一实际文件中的十九列 writer。
    Returns:
        供 NO_IO 物理核执行的 synthetic 投影。
    Raises:
        ValueError: A0 字段或 writer 形状失配。
    """
    now = before.last_committed_utc_us + 1
    epoch = before.writer_epoch + 1
    local = before.active_segment_receipt_count + 1
    # 两份 opaque bytes 只覆盖 A0 保存/读回，无新增 operation wire。
    request = b"synthetic NO_IO input bytes"
    result = b"synthetic NO_IO result bytes"
    fields = list(first.body.fields)
    fields[:21] = [
        epoch, before.active_segment_id, local, "OUTCOME_RUNTIME_SLOT_RESERVE_V1", 1, "MUTATION",
        sha256(request).digest(), request, b"s" * 32, before.writer_epoch, epoch, b"p" * 32, b"q" * 32,
        "APPLIED", sha256(result).digest(), result, before.activation_manifest_sha256, None, None, None, None,
    ]
    fields[99:] = [before.boot_id, before.boot_id, now, before.receipt_chain_head_sha256]
    receipt = _CODEC.seal(a0.HostStoreOperationReceiptBodyV1(tuple(fields)))
    digest = bytes.fromhex(receipt.receipt_sha256)
    after = replace(
        before, writer_epoch=epoch, last_transaction_sha256=sha256(b"synthetic physical next writer").digest(),
        last_committed_utc_us=now, last_clock_monotonic_us=before.last_clock_monotonic_us + 1,
        active_segment_receipt_count=local,
        active_segment_canonical_byte_count=before.active_segment_canonical_byte_count + len(_CODEC.encode_receipt(receipt)),
        active_segment_archive_index_byte_count=before.active_segment_archive_index_byte_count + _CODEC.measure_index_bytes(receipt),
        receipt_chain_head_sha256=digest,
    )
    return broker._HostStoreRuntimeSlotProjectionV1(
        authority=_authority(now), service_type=_SERVICE, scene_name=_SCENE,
        owner=OwnerIdentity(198, _OWNER_START, str(UUID(bytes=before.boot_id))),
        before=before, after=after, receipt=receipt,
    )


def _snapshot(connection: sqlite3.Connection) -> _Snapshot:
    """按固定业务排序完整读取四个物理表。

    Args:
        connection: 测试的实际 owner 或独立读连接。
    Returns:
        四表全部实际列。
    Raises:
        sqlite3.Error: 读取失败。
    """
    return tuple(
        cast(_Rows, connection.execute(f"SELECT * FROM main.{table} ORDER BY {key}").fetchall())
        for table, key in _FOCAL_TABLES
    )


def _cold_snapshot(source: Path) -> _Snapshot:
    """独立打开只读 SQLite 连接取得持久快照。

    Args:
        source: 实际合成 SQLite 文件。
    Returns:
        冷读四个表的实际全部列。
    Raises:
        sqlite3.Error: 打开原文件或读回失败。
    """
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        return _snapshot(cold)


def _assert_four_rows(
    conn: sqlite3.Connection, projection: broker._HostStoreRuntimeSlotProjectionV1,
) -> None:
    """沿独立列序核对原生 runs、escrow、A0 和 writer。

    Args:
        conn: 测试持有的实际读连接。
        projection: 供该用例与实物比对的测试投影。
    Returns:
        无。
    Raises:
        AssertionError: 四表的类型、原始字节、形状或身份不合。
    """
    assert len(conn.execute("PRAGMA main.table_info('runs')").fetchall()) == 20
    assert len(conn.execute("PRAGMA main.table_info('run_outcome_escrows')").fetchall()) == 24
    authority = projection.authority
    now = projection.after.last_committed_utc_us
    iso = (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=now)).isoformat()
    run = conn.execute("SELECT * FROM main.runs WHERE run_id=?", (_RUN_ID,)).fetchone()
    assert run == (
        _RUN_ID, None, _SERVICE, _SCENE, "created", iso, None, None, None, None, None, None, "NONE", None,
        198, _OWNER_START, projection.owner.boot_id, "{}", 0, "PREPARATION",
    )
    assert type(run[15]) is float
    assert conn.execute("SELECT * FROM main.run_outcome_escrows WHERE run_id=?", (_RUN_ID,)).fetchone() == (
        _RUN_ID, authority[0].bytes, authority[1].bytes, authority[2].bytes, authority[4].bytes, authority[5].bytes,
        authority[6], authority[8], authority[9], authority[10], authority[11], authority[12], None,
        "RUNTIME_SLOT_RESERVED_NO_IO", None, None, None, None, None, None, None, 0, now, now,
    )
    actual = admin_fixture._load_rotation_rows(conn, projection.before.activation_manifest_sha256)
    assert len(actual) == 2 and _CODEC.encode_receipt(actual[1]) == _CODEC.encode_receipt(projection.receipt)
    assert admin_fixture._writer(conn) == projection.after
    assert conn.execute("PRAGMA main.foreign_key_check").fetchall() == []
    assert conn.execute("SELECT COUNT(*) FROM main.run_provider_receipts").fetchone() == (0,)


@pytest.mark.parametrize("commit", (True, False))
def test_no_io_real_four_rows_obey_outer_commit(native: _Fresh, commit: bool) -> None:
    """用物理文件证明成功内核的原子可见性及外层回滚。

    Args:
        native: 原组件已经提交的实际文件和 writer 前像。
        commit: 由测试根决定提交或回滚。
    Returns:
        无。
    Raises:
        AssertionError: 任一物理行、根事务或冷读可见性漂移。
    """
    source, first, before = native
    baseline = _cold_snapshot(source)
    candidate = _projection(first, before)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        assert owner.in_transaction
        _assert_four_rows(owner, candidate)
        assert _cold_snapshot(source) == baseline
        if commit:
            owner.commit()
        else:
            owner.rollback()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        if commit:
            _assert_four_rows(cold, candidate)
        else:
            assert _snapshot(cold) == baseline


@pytest.mark.parametrize("target", ("run_outcome_escrows", "host_store_operation_receipts", "host_store_writer_state"))
def test_no_io_native_denial_rolls_back_all_four(native: _Fresh, target: str) -> None:
    """分别拒绝第 2、3、4 条真实 DML，校验全部回滚和同连接可恢复。

    Args:
        native: 原组件已经提交的真实 SQLite。
        target: SQLite authorizer 拒绝的固定目标表。
    Returns:
        无。
    Raises:
        AssertionError: 拒绝没有到达指定语句或持久值漂移。
    """
    source, first, before = native
    base = _cold_snapshot(source)
    candidate = _projection(first, before)
    observed: list[str] = []

    def deny(action: int, table: str | None, _field: str | None, db: str | None, _origin: str | None) -> int:
        """用 SQLite 原生 authorizer 拒绝目标 DML。

        Args:
            action: SQLite authorizer 记录的语句动作。
            table: 第一 payload 中的关系名。
            _field: SQLite 原第二 payload。
            db: SQLite 源数据库。
            _origin: SQLite 触发器来源。
        Returns:
            SQLite 原生 OK 或 DENY。
        Raises:
            无。
        """
        if db == "main" and action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE) and table is not None:
            observed.append(table)
            if table == target:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        owner.set_authorizer(deny)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        owner.set_authorizer(None)
        assert observed and observed[0] == "runs" and observed[-1] == target
        assert owner.in_transaction and _snapshot(owner) == base
        assert _cold_snapshot(source) == base
        broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        _assert_four_rows(owner, candidate)
        owner.rollback()
    assert _cold_snapshot(source) == base


def test_no_io_native_readback_rejects_trigger_mutation(native: _Fresh) -> None:
    """实际 SQLite 触发器改候选行后，精确读回驱动全量回滚。

    Args:
        native: 原组件已经提交的真实 SQLite。
    Returns:
        无。
    Raises:
        AssertionError: 触发差异未使外层实际前像完整恢复。
    """
    source, first, before = native
    base = _cold_snapshot(source)
    candidate = _projection(first, before)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        owner.execute(
            "CREATE TRIGGER synthetic_drift AFTER INSERT ON runs "
            "WHEN NEW.run_visibility='PREPARATION' BEGIN "
            "UPDATE runs SET owner_process_start_time=1.25 WHERE run_id=NEW.run_id; END"
        )
        admin_fixture._begin_admin_fixture(owner)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        assert owner.in_transaction and _snapshot(owner) == base
        owner.rollback()
    assert _cold_snapshot(source) == base


@pytest.mark.parametrize("collision", ("run", "sink"))
def test_no_io_occupied_run_or_sink_rejected_without_writing_twice(native: _Fresh, collision: str) -> None:
    """在下一有效 epoch 拒绝同 run 或不同 run 的独立 sink 占位。

    Args:
        native: 原组件已经提交的真实 SQLite。
        collision: 固定的业务唯一键冲突。
    Returns:
        无。
    Raises:
        AssertionError: 新事务伪装成首次操作，或残留任何写入。
    """
    source, first, before = native
    candidate = _projection(first, before)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        if collision == "run":
            broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        else:
            other_run = "run_" + "56" * 16
            other = replace(candidate, authority=_authority(candidate.after.last_committed_utc_us, other_run))
            broker._persist_host_store_runtime_slot_reserve_v1(owner, other)
            # 只布置物理占位反例。后续请求仍用自身合法的原中立 sink。
            assert owner.execute(
                "UPDATE main.run_outcome_escrows SET sink_key_sha256=? WHERE run_id=?",
                (candidate.authority[10], other_run),
            ).rowcount == 1
            assert owner.execute("SELECT 1 FROM main.runs WHERE run_id=?", (_RUN_ID,)).fetchone() is None
        owner.commit()
    committed = _cold_snapshot(source)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        new = _projection(candidate.receipt, candidate.after)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, new)
        assert owner.in_transaction and _snapshot(owner) == committed
        if collision == "sink":
            assert owner.execute("SELECT 1 FROM main.runs WHERE run_id=?", (_RUN_ID,)).fetchone() is None
        owner.rollback()
    assert _cold_snapshot(source) == committed


def test_no_io_missing_outer_transaction_and_failed_cleanup(native: _Fresh) -> None:
    """拒绝无根事务，不能证明保存点撤销时通知原 owner 丢弃连接。

    Args:
        native: 原组件已经提交的真实 SQLite。
    Returns:
        无。
    Raises:
        AssertionError: 根事务警戒、清理失败分类或冷读前像漂移。
    """
    source, first, before = native
    base = _cold_snapshot(source)
    candidate = _projection(first, before)

    def deny(action: int, field: str | None, _other: str | None, _db: str | None, _origin: str | None) -> int:
        """关闭 escrow 写和 SQLite 局部回滚。

        Args:
            action: SQLite 原生动作。
            field: 当前关系名或 SAVEPOINT 操作。
            _other: 当前原第二 payload。
            _db: 当前原数据库。
            _origin: 触发器来源。
        Returns:
            SQLite 拒绝或允许结果。
        Raises:
            无。
        """
        if (action, field) in ((sqlite3.SQLITE_INSERT, "run_outcome_escrows"), (sqlite3.SQLITE_SAVEPOINT, "ROLLBACK")):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as owner:
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        assert not owner.in_transaction
        admin_fixture._begin_admin_fixture(owner)
        owner.set_authorizer(deny)
        with pytest.raises(broker._HostStoreOpenAppendConnectionUnusableError, match=_UNUSABLE):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
        assert _cold_snapshot(source) == base
    assert _cold_snapshot(source) == base


@pytest.mark.parametrize("boot_id", ("", "boot\x00bad", "x" * 300, "boot\ud800"))
def test_no_io_invalid_native_owner_boot_rejected(native: _Fresh, boot_id: str) -> None:
    """拒绝原 RunRecord 无法读取的非规范 owner boot 文本。

    Args:
        native: 已提交真实测试文件和原 writer。
        boot_id: 刻意破坏原文本边界的候选。
    Returns:
        无。
    Raises:
        AssertionError: 错误 boot 被写入或改变了根事务前像。
    """
    source, first, before = native
    base = _cold_snapshot(source)
    candidate = _projection(first, before)
    corrupted = replace(candidate, owner=replace(candidate.owner, boot_id=boot_id))
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, corrupted)
        assert _snapshot(owner) == base and owner.in_transaction
        owner.rollback()
    assert _cold_snapshot(source) == base
