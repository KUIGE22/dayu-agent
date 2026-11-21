"""在实际 SQLite 文件核对 NO_IO 持久内核的四表物理边界。"""

import sqlite3
from contextlib import closing
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from json import dumps
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest

from dayu.contracts.agent_execution import ProviderObservationAuthorityV1, SinkKeyInputV1, hash_sink_key_input_v1
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_store_v3_operation_contracts import HostStoreRuntimeSlotReserveRequestV1, WriterRecordV1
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
    first: a0.HostStoreOperationReceiptV1, before: WriterRecordV1, *, run_id: str = _RUN_ID,
) -> broker._HostStoreRuntimeSlotProjectionV1:
    """经真实 NO_IO preparer 绑定同一文件原链和合法类型请求。

    Args:
        first: 文件中已提交的原 writer 链头。
        before: 同一实际文件中的十九列 writer。
        run_id: 测试作用域的目标 run。
    Returns:
        唯一原物理投影。
    Raises:
        ValueError: 原业务、A0 或 writer 形状失配。
    """
    assert bytes.fromhex(first.receipt_sha256) == before.receipt_chain_head_sha256
    now = before.last_committed_utc_us + 1
    request = HostStoreRuntimeSlotReserveRequestV1(authority=_authority(now, run_id), service_type=_SERVICE, scene_name=_SCENE)
    owner = OwnerIdentity(198, _OWNER_START, str(UUID(bytes=before.boot_id)))
    return broker._prepare_host_store_runtime_slot_reserve_v1(
        request, owner, before, broker.HostStoreClockSampleV1(before.boot_id, now, before.last_clock_monotonic_us + 1),
        chain_boot_ids=frozenset({before.boot_id}),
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
    authority = projection.request.authority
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
        actual = broker._execute_host_store_runtime_slot_reserve_v1(
            owner, candidate.request, candidate.owner, broker.HostStoreClockSampleV1(
                candidate.after.boot_id, candidate.after.last_committed_utc_us, candidate.after.last_clock_monotonic_us,
            ), chain_boot_ids=frozenset({before.boot_id}),
        )
        assert actual.receipt_ordinal == candidate.after.writer_epoch and actual.receipt_sha256 == candidate.receipt.receipt_sha256
        assert actual.result_bytes == candidate.receipt.body.fields[15]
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
            candidate = _projection(first, before, run_id=other_run)
            broker._persist_host_store_runtime_slot_reserve_v1(owner, candidate)
            # 只布置物理占位反例。后续请求仍用自身合法的原中立 sink。
            assert owner.execute(
                "UPDATE main.run_outcome_escrows SET sink_key_sha256=? WHERE run_id=?",
                (_authority(candidate.after.last_committed_utc_us)[10], other_run),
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


def _execute(
    conn: sqlite3.Connection, projection: broker._HostStoreRuntimeSlotProjectionV1, *,
    prior: tuple[a0.HostStoreReceiptArchiveSegmentV1, ...] = (),
) -> broker._HostStoreRuntimeSlotAppliedV1:
    """在测试根使用唯一真实私有执行入口。

    Args:
        conn: 真实持有的 SQLite 根事务。
        projection: 本次原请求和样本。
        prior: 同一个测试根已验的封档。
    Returns:
        真实内核的原结果与收据定位。
    Raises:
        RuntimeError: 原候选拒绝。
    """
    after = projection.after
    return broker._execute_host_store_runtime_slot_reserve_v1(
        conn, projection.request, projection.owner,
        broker.HostStoreClockSampleV1(after.boot_id, after.last_committed_utc_us, after.last_clock_monotonic_us),
        chain_boot_ids=frozenset({projection.before.boot_id}), prior=prior,
    )


def test_no_io_cold_and_live_replay_after_expiry_and_successor(native: _Fresh) -> None:
    """实际后缀验证、独立只读连接以及已过期重放均零写入。

    Args:
        native: 当前测试实际磁盘库和第一条原收据。
    Returns:
        无。
    Raises:
        AssertionError: 丢失原结果或重放启动写入。
    """
    source, first, before = native
    initial = _projection(first, before)
    following = _projection(initial.receipt, initial.after, run_id="run_" + "57" * 16)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        original = _execute(owner, initial)
        _execute(owner, following)
        owner.commit()
    committed = _cold_snapshot(source)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        admin_fixture._start_read(cold)
        assert broker._read_host_store_runtime_slot_reserve_v1(cold, initial.request) == original
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        traces: list[str] = []
        owner.set_trace_callback(traces.append)
        expired = broker.HostStoreClockSampleV1(
            before.boot_id, initial.request.authority[8] + 1, following.after.last_clock_monotonic_us + 1,
        )
        assert broker._execute_host_store_runtime_slot_reserve_v1(
            owner, initial.request, OwnerIdentity(999, 2.0, "different-owner"), expired,
            chain_boot_ids=frozenset({before.boot_id}),
        ) == original
        assert not any(sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "SAVEPOINT")) for sql in traces)
        owner.commit()
    assert _cold_snapshot(source) == committed


@pytest.mark.parametrize("fault", ("changed_request", "missing_pair", "chain_head", "advanced"))
def test_no_io_replay_physical_conflicts_fail_closed(native: _Fresh, fault: str) -> None:
    """同语义键异字节、残缺业务状态和错误链头都拒绝历史返回。

    Args:
        native: 当前测试真实磁盘库。
        fault: 本次唯一注入的物理冲突。
    Returns:
        无。
    Raises:
        AssertionError: 历史返回带入变化值或忽略链断。
    """
    source, first, before = native
    projection = _projection(first, before)
    request = projection.request
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        _execute(owner, projection)
        if fault == "changed_request":
            request = replace(request, scene_name="同语义键其他请求")
        elif fault == "missing_pair":
            owner.execute("DELETE FROM main.run_outcome_escrows WHERE run_id=?", (_RUN_ID,))
        elif fault == "chain_head":
            owner.execute("UPDATE main.host_store_writer_state SET receipt_chain_head_sha256=?", ("01" * 32,))
        else:
            owner.execute(
                "UPDATE main.run_outcome_escrows SET state='SEND_INTENT_COMMITTED',version=1 WHERE run_id=?", (_RUN_ID,),
            )
        owner.commit()
    committed = _cold_snapshot(source)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        admin_fixture._start_read(cold)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._read_host_store_runtime_slot_reserve_v1(cold, request)
    assert _cold_snapshot(source) == committed


@pytest.mark.parametrize("key", (6, 7, 8, 11, 12, 14, 15, 102))
def test_no_io_resealed_physical_projection_cannot_replace_authority(native: _Fresh, key: int) -> None:
    """A0 重新封存的替换值仍须通过独立上游 request 及业务根重算。

    Args:
        native: 当前测试真实磁盘库。
        key: 符合 A0 结构但与上游失联的字段。
    Returns:
        无。
    Raises:
        AssertionError: 无效候选改变持久前像。
    """
    source, first, before = native
    candidate = _projection(first, before)
    receipt = a0_fixture._amend_receipt(candidate.receipt, {key: b"z" * (32 if key not in (7, 15) else 1)})
    digest = bytes.fromhex(receipt.receipt_sha256)
    after = replace(
        candidate.after, receipt_chain_head_sha256=digest,
        active_segment_canonical_byte_count=before.active_segment_canonical_byte_count + len(_CODEC.encode_receipt(receipt)),
        active_segment_archive_index_byte_count=before.active_segment_archive_index_byte_count + _CODEC.measure_index_bytes(receipt),
        last_transaction_sha256=broker._admin_digest(
            b"DAYU_HOST_RUNTIME_SLOT_TRANSACTION_V1\x00",
            broker._run_map((1, digest, candidate.after.last_clock_monotonic_us)),
        ),
    )
    base = _cold_snapshot(source)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._persist_host_store_runtime_slot_reserve_v1(owner, replace(candidate, receipt=receipt, after=after))
        assert owner.in_transaction and _snapshot(owner) == base
        owner.rollback()
    assert _cold_snapshot(source) == base


archive_golden = a0_fixture.archive_golden


def _stage_following_archive_fixture(
    connection: sqlite3.Connection,
    before: WriterRecordV1,
    receipt: a0.HostStoreOperationReceiptV1,
    *,
    archived: a0.HostStoreReceiptArchiveSegmentV1 | None = None,
    begin: a0.HostStoreOperationReceiptV1 | None = None,
) -> WriterRecordV1:
    """给隔离组件布置实际 A0 行及对应 writer，模拟已有邻接操作的持久前像。

    Args:
        connection: 测试持有的真实根事务。
        before: 本次原 writer 投影。
        receipt: 与前驱连贯的原 A0 结构向量。
        archived: 测试中已读回验证的前一封档，仅在新活段起点提供。
        begin: 原续接对应的确切历史 BEGIN。
    Returns:
        实物全列 writer 的对应期望。
    Raises:
        sqlite3.Error: 该测试的物理写入或形状失配。
    """
    physical = _CODEC.project_physical_row(receipt, begin=begin)
    columns = a0.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
    placeholders = ", ".join("?" for _ in columns)
    if archived is not None:
        connection.execute("DELETE FROM main.host_store_operation_receipts")
    connection.execute(
        "INSERT INTO main.host_store_operation_receipts (" + ", ".join(columns) + f") VALUES ({placeholders})", physical,
    )
    values = receipt.body.fields
    digest = bytes.fromhex(receipt.receipt_sha256)
    wrapper_size = len(_CODEC.encode_receipt(receipt))
    index_size = _CODEC.measure_index_bytes(receipt, begin=begin)
    head = replace(
        before, writer_epoch=cast(int, values[0]), active_segment_id=cast(int, values[1]),
        active_segment_first_receipt_ordinal=(
            before.active_segment_first_receipt_ordinal if archived is None else archived.last_receipt_ordinal + 1
        ),
        last_committed_utc_us=cast(int, values[101]), last_clock_monotonic_us=before.last_clock_monotonic_us + 1,
        last_transaction_sha256=digest, receipt_chain_head_sha256=digest,
        active_segment_receipt_count=cast(int, values[2]),
        active_segment_canonical_byte_count=(before.active_segment_canonical_byte_count if archived is None else 0) + wrapper_size,
        active_segment_archive_index_byte_count=(before.active_segment_archive_index_byte_count if archived is None else 0)
        + index_size,
        receipt_archive_root_sha256=before.receipt_archive_root_sha256 if archived is None else bytes.fromhex(archived.segment_sha256),
    )
    keys = contract.HOST_STORE_WRITER_STATE_COLUMNS_V1
    before_values = head._values()
    bindings = tuple(item.hex() if type(item) is bytes and n in (5, 6, 10, 16, 17) else item
                     for n, item in enumerate(before_values))
    connection.execute("UPDATE main.host_store_writer_state SET " + ", ".join(f"{key}=?" for key in keys), bindings)
    assert admin_fixture._writer(connection) == head
    return head


def _retain_verified_sealed_fixture(
    tmp_path: Path, segment: a0.HostStoreReceiptArchiveSegmentV1,
) -> a0.HostStoreReceiptArchiveSegmentV1:
    """保留组件用的合成 A0 封档和结构检查点，供新进程重验。

    Args:
        tmp_path: 已隔离测试目录。
        segment: 已验证的合成封档。
    Returns:
        从落盘原字节重新验证的相同封档。
    Raises:
        OSError: 合成测试字节无法保存或读回。
        ValueError: 原结构检查点或字节不符。
    """
    checkpoint = a0_fixture._history_checkpoint(segment)
    raw = tmp_path / "prior-segment-1.cbor"
    raw.write_bytes(segment.canonical_bytes)
    (tmp_path / "prior-segment-1.checkpoint.json").write_text(
        dumps(asdict(checkpoint), sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8",
    )
    return _CODEC.verify_segment(raw.read_bytes(), checkpoint=checkpoint)


def test_no_io_open_replay_verifies_status_begin_from_actual_bound_prior(
    native: _Fresh, archive_golden: a0_fixture._ArchiveFixture, tmp_path: Path,
) -> None:
    """原 OPEN 目标能跨有 SEALED BEGIN 的健康后缀精确冷读。

    Args:
        native: 使用首办组件实际提交的合成物理库。
        archive_golden: 原 BEGIN、续接与相邻操作的独立 A0 归档向量。
        tmp_path: 保存本次实际封档原字节的隔离目录。
    Returns:
        无。
    Raises:
        AssertionError: 原权威封档不成立，或健康后缀未能读回。
    """
    source, first, before = native
    begin_template = a0_fixture._archive_receipts(a0_fixture._archive_case(archive_golden, "clear-begin-history"))[0]
    status_template = a0_fixture._archive_receipts(a0_fixture._archive_case(archive_golden, "split-status-segment"))[0]
    anchor_template = a0_fixture._archive_receipts(a0_fixture._archive_case(archive_golden, "run-create"))[0]
    begin = a0_fixture._lineage_receipt(
        begin_template, first, ordinal=2, segment=1, local=2, boot=before.boot_id,
        utc_us=before.last_committed_utc_us + 1,
    )
    sealed = _retain_verified_sealed_fixture(tmp_path, a0_fixture._seal_history((first, begin), ()))
    unverified = _CODEC.build_segment((first, begin))
    different_begin = a0_fixture._amend_receipt(begin, {101: before.last_committed_utc_us + 2})
    different = a0_fixture._seal_history((first, different_begin), ())
    assert unverified.canonical_bytes == sealed.canonical_bytes and different.segment_sha256 != sealed.segment_sha256
    anchor = a0_fixture._amend_receipt(a0_fixture._lineage_receipt(
        anchor_template, begin, ordinal=3, segment=2, local=1, boot=before.boot_id,
        utc_us=before.last_committed_utc_us + 2,
    ), {16: before.activation_manifest_sha256})
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        open_head = _stage_following_archive_fixture(owner, before, anchor, archived=sealed)
        active = _projection(anchor, open_head)
        original = _execute(owner, active, prior=(sealed,))
        tail = a0_fixture._amend_receipt(a0_fixture._lineage_receipt(
            status_template, active.receipt, ordinal=5, segment=2, local=3, boot=before.boot_id,
            utc_us=active.after.last_committed_utc_us + 1,
        ), {16: before.activation_manifest_sha256})
        _stage_following_archive_fixture(owner, active.after, tail, begin=begin)
        owner.commit()
    committed = _cold_snapshot(source)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        admin_fixture._start_read(cold)
        assert broker._read_host_store_runtime_slot_reserve_v1(cold, active.request, prior=(sealed,)) == original
        for broken in ((), (unverified,), (different,)):
            with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
                broker._read_host_store_runtime_slot_reserve_v1(cold, active.request, prior=broken)
    assert _cold_snapshot(source) == committed


def test_no_io_sealed_target_without_live_rows_cannot_become_fresh(
    native: _Fresh, archive_golden: a0_fixture._ArchiveFixture, tmp_path: Path,
) -> None:
    """封档中的原 NO_IO 语义键即使没有活跃行也不能重新产生首次写入。

    Args:
        native: 真实测试库和已提交的原首办投影。
        archive_golden: 用于布置健康活段锚点的独立 A0 向量。
        tmp_path: 用于保留本次实际原封档的隔离目录。
    Returns:
        无。
    Raises:
        AssertionError: 原封档请求失去边界保护或持久前像漂移。
    """
    source, first, before = native
    initial = _projection(first, before)
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        assert _execute(owner, initial).receipt_sha256 == initial.receipt.receipt_sha256
        owner.commit()

    prior = (_retain_verified_sealed_fixture(tmp_path, a0_fixture._seal_history((first, initial.receipt), ())),)
    anchor_case = a0_fixture._archive_case(archive_golden, "run-create")
    anchor_template = a0_fixture._archive_receipts(anchor_case)[0]
    anchor = a0_fixture._amend_receipt(a0_fixture._lineage_receipt(
        anchor_template, initial.receipt, ordinal=3, segment=2, local=1, boot=before.boot_id,
        utc_us=initial.after.last_committed_utc_us + 1,
    ), {16: before.activation_manifest_sha256})
    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        open_head = _stage_following_archive_fixture(owner, initial.after, anchor, archived=prior[0])
        assert owner.execute("DELETE FROM main.run_outcome_escrows WHERE run_id=?", (_RUN_ID,)).rowcount == 1
        assert owner.execute("DELETE FROM main.runs WHERE run_id=?", (_RUN_ID,)).rowcount == 1
        assert owner.execute("SELECT receipt_sha256 FROM main.host_store_operation_receipts").fetchall() == [
            (anchor.receipt_sha256,),
        ]
        owner.commit()
    committed = _cold_snapshot(source)

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        admin_fixture._start_read(cold)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._read_host_store_runtime_slot_reserve_v1(cold, initial.request, prior=prior)

    with closing(sqlite3.connect(source, isolation_level=None)) as owner:
        admin_fixture._begin_admin_fixture(owner)
        traces: list[str] = []
        owner.set_trace_callback(traces.append)
        # 原请求仍在发行窗口内，排除过期拒绝替代真正的封档语义键保护。
        sample = broker.HostStoreClockSampleV1(
            open_head.boot_id, open_head.last_committed_utc_us + 1, open_head.last_clock_monotonic_us + 1,
        )
        assert initial.request.authority[7] <= sample.utc_us < initial.request.authority[8]
        with pytest.raises(broker._HostStoreOpenAppendError, match=_INVALID):
            broker._execute_host_store_runtime_slot_reserve_v1(
                owner, initial.request, initial.owner, sample,
                chain_boot_ids=frozenset({open_head.boot_id}), prior=prior,
            )
        assert not any(sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "SAVEPOINT")) for sql in traces)
        assert owner.in_transaction and _snapshot(owner) == committed
        owner.commit()
    assert _cold_snapshot(source) == committed
