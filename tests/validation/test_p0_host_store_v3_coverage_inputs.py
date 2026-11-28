"""仅四个P0生产include的真实接口补测；SQL全部由typed内存替身消费。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
from typing import Protocol, TypeAlias, TypeVar, overload

import pytest
from typing_extensions import Buffer

from dayu.contracts import official_launcher_evidence as evidence
from dayu.host import host_store as store_module
from dayu.host import host_store_v3_quiescence as quiescence
from dayu.packaging.host_store_v3 import runtime_broker


_ROOT = Path(__file__).resolve().parents[2]
_SqlValue: TypeAlias = str | int | float | Buffer | None
_CursorT = TypeVar("_CursorT", bound=sqlite3.Cursor)
_COLUMNS: dict[str, tuple[str, ...]] = {
    "pending_conversation_turns": ("pending_turn_id", "session_id", "scene_name", "user_text", "source_run_id", "created_at", "updated_at", "resumable", "state", "resume_source_json", "resume_attempt_count", "last_resume_error_message", "pre_resume_state", "resume_lease_id", "metadata_json"),
    "reply_outbox": ("delivery_id", "delivery_key", "session_id", "scene_name", "source_run_id", "reply_content", "state", "delivery_attempt_count", "last_error_message", "created_at", "updated_at", "metadata_json", "lease_id"),
    "runs": ("run_id", "session_id", "service_type", "scene_name", "state", "created_at", "started_at", "completed_at", "error_summary", "cancel_requested_at", "cancel_requested_reason", "cancel_reason", "owner_pid", "owner_process_start_time", "owner_boot_id", "metadata_json"),
    "permits": ("permit_id", "lane", "owner_pid", "owner_process_start_time", "owner_boot_id", "acquired_at"),
}


class _SqlParameters(Protocol):
    """SQLite参数需要len/getitem，不假设对象同时提供iter。"""

    def __len__(self) -> int:
        """读取参数数。

        Args:
            无。
        Returns:
            参数数。
        Raises:
            无。
        """
        ...

    def __getitem__(self, index: int, /) -> _SqlValue:
        """读取一个有限SQLite数据值。

        Args:
            index: 参数位置。
        Returns:
            合成值。
        Raises:
            IndexError: 下标越界。
        """
        ...


@dataclass(frozen=True, slots=True)
class _Row:
    """SQL fake只需版本整数与table_info的name列。"""

    value: int = 0
    name: str = ""

    def __getitem__(self, key: int | str) -> int | str:
        """读取本例实际消费的两种列。

        Args:
            key: 0或name。
        Returns:
            受控值。
        Raises:
            AssertionError: SQL shape越出本fake。
        """
        assert key in (0, "name")
        return self.value if key == 0 else self.name


class _Cursor(sqlite3.Cursor):
    """只使用Python字段，绝不调用sqlite3.Cursor.__init__创建数据库游标。"""

    def __init__(self, connection: _Connection, rows: tuple[_Row, ...] = ()) -> None:
        """绑定受控SQL owner及数据。

        Args:
            connection: 内存连接。
            rows: 合成读回。
        Returns:
            无。
        Raises:
            无。
        """
        self._owner = connection
        self._rows = rows
        # 继承的row_factory为普通C成员槽，可独立赋值；未初始化数据库游标。
        self.row_factory = None

    def execute(self, sql: str, parameters: _SqlParameters | Mapping[str, _SqlValue] = ()) -> _Cursor:
        """交给受控SQL状态机，不执行SQL。

        Args:
            sql: 生产控制流传入语句。
            parameters: 仅保持原接口。
        Returns:
            当前游标。
        Raises:
            sqlite3.Error: 注入的合成故障。
        """
        self._rows = self._owner.consume(sql)
        return self

    def fetchone(self) -> _Row:
        """读取版本行。

        Args:
            无。
        Returns:
            唯一受控行。
        Raises:
            AssertionError: fake不支持空读。
        """
        assert self._rows
        return self._rows[0]

    def fetchall(self) -> list[_Row]:
        """读取受控列列表。

        Args:
            无。
        Returns:
            合成table_info。
        Raises:
            无。
        """
        return list(self._rows)


class _Connection(sqlite3.Connection):
    """未初始化SQLite C连接，仅用其名义接口承载typed Python SQL fake。"""

    def __init__(self) -> None:
        """初始化纯内存状态；不调用SQLite Connection.__init__或connect。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.statements: list[str] = []
        self.columns = {name: list(values) for name, values in _COLUMNS.items()}
        self.version = 0
        self.fail_sql: str | None = None
        self.fail_rollback = False
        self.fail_close = False
        self.close_count = 0
        # row_factory成员本身不打开数据库；所有SQL方法均由本fake重写。
        self.row_factory = None

    def consume(self, sql: str) -> tuple[_Row, ...]:
        """仅记录并识别本接口实际消费的SQL，不向数据库执行。

        Args:
            sql: 控制流语句。
        Returns:
            合成版本或列集合。
        Raises:
            sqlite3.OperationalError: 选定故障点。
        """
        self.statements.append(sql)
        if sql == self.fail_sql or (sql == "ROLLBACK" and self.fail_rollback):
            raise sqlite3.OperationalError("SYNTHETIC_SQL_FAILURE:" + sql)
        if sql == "PRAGMA main.user_version":
            return (_Row(value=self.version),)
        if sql.startswith("PRAGMA table_info("):
            table = sql.removeprefix("PRAGMA table_info(").removesuffix(")")
            assert table in self.columns
            return tuple(_Row(name=name) for name in self.columns[table])
        if sql.startswith("ALTER TABLE runs ADD COLUMN "):
            name = sql.split()[5]
            self.columns["runs"].append(name)
        return ()

    def execute(self, sql: str, parameters: _SqlParameters | Mapping[str, _SqlValue] = ()) -> _Cursor:
        """通过原连接接口进入受控状态机。

        Args:
            sql: 原生产语句。
            parameters: 接口参数。
        Returns:
            合成游标。
        Raises:
            sqlite3.Error: 注入故障。
        """
        return _Cursor(self, self.consume(sql))

    @overload
    def cursor(self, factory: None = None) -> _Cursor:
        """无factory返回typed内存游标。

        Args:
            factory: None。
        Returns:
            内存游标。
        Raises:
            无。
        """
        ...

    @overload
    def cursor(self, factory: Callable[[sqlite3.Connection], _CursorT]) -> _CursorT:
        """保持SQLite的显式factory泛型返回接口。

        Args:
            factory: 显式游标工厂。
        Returns:
            同一工厂的返回类型。
        Raises:
            工厂异常原样传播。
        """
        ...

    def cursor(self, factory: Callable[[sqlite3.Connection], _CursorT] | None = None) -> _Cursor | _CursorT:
        """返回不连接数据库的Python游标。

        Args:
            factory: 仅保持标准接口。
        Returns:
            合成游标。
        Raises:
            无。
        """
        return _Cursor(self) if factory is None else factory(self)

    def close(self) -> None:
        """记录close或注入清理故障。

        Args:
            无。
        Returns:
            无。
        Raises:
            sqlite3.OperationalError: 测试关闭失败分支。
        """
        self.close_count += 1
        if self.fail_close:
            raise sqlite3.OperationalError("SYNTHETIC_CLOSE_FAILURE")


@dataclass(slots=True)
class _Connector:
    """替换唯一底层connect，受测HostStore/factory/admission保持真实。"""

    connection: _Connection = field(default_factory=_Connection)
    paths: list[str] = field(default_factory=list)

    def __call__(
        self, database: str, *, timeout: float = 5.0, check_same_thread: bool = True,
        isolation_level: str | None = "", uri: bool = False,
    ) -> _Connection:
        """只返回typed内存连接。

        Args:
            database: 候选路径或URI。
            timeout: 原factory参数。
            check_same_thread: 原factory参数。
            isolation_level: 原factory参数。
            uri: 原只读preflight参数。
        Returns:
            合成连接。
        Raises:
            无。
        """
        self.paths.append(database)
        return self.connection


@pytest.fixture
def connector(monkeypatch: pytest.MonkeyPatch) -> _Connector:
    """隔离底层SQLite开库；不替换任何受测HostStore控制流。

    Args:
        monkeypatch: 受限底层替身。
    Returns:
        受控connector。
    Raises:
        无。
    """
    fake = _Connector()
    monkeypatch.setattr(sqlite3, "connect", fake)
    return fake


def test_hoststore_public_factory_cache_schema_and_close(tmp_path: Path, connector: _Connector) -> None:
    """真实建连/缓存/初始化/事务/关闭控制流只消费合成SQL。

    Args:
        tmp_path: 合成目录。
        connector: typedSQL替身。
    Returns:
        无。
    Raises:
        AssertionError: 配置、事务或资源生命周期漂移。
    """
    path = tmp_path / "host" / "synthetic.sqlite"
    store = store_module.HostStore(path)
    assert store.db_path == path
    assert store.get_connection() is connector.connection
    assert store.get_connection() is connector.connection and len(connector.paths) == 1
    store.initialize_schema()
    sql = connector.connection.statements
    assert sql[:5] == ["PRAGMA main.user_version", "PRAGMA journal_mode=WAL", "PRAGMA synchronous=FULL", "PRAGMA foreign_keys=ON", "PRAGMA busy_timeout=30000"]
    assert "BEGIN IMMEDIATE" in sql and sql[-1] == "COMMIT"
    assert not path.exists()
    store.close()
    assert connector.connection.close_count == 1
    with pytest.raises(RuntimeError, match="HostStore 已关闭"):
        store.get_connection()


def test_hoststore_public_schema_adds_cancel_columns_in_fake(tmp_path: Path, connector: _Connector) -> None:
    """真实幂等取消列检查可以在typedSQL fake中产生受控ALTER。

    Args:
        tmp_path: 合成目录。
        connector: 内存SQL状态。
    Returns:
        无。
    Raises:
        AssertionError: 补列分支没有执行或误写真实DB。
    """
    for name in ("cancel_requested_at", "cancel_requested_reason", "cancel_reason"):
        connector.connection.columns["runs"].remove(name)
    store = store_module.HostStore(tmp_path / "synthetic.sqlite")
    store.initialize_schema()
    assert sum(sql.startswith("ALTER TABLE runs ADD COLUMN ") for sql in connector.connection.statements) == 3
    store.close()


@pytest.mark.parametrize("failure", ("body", "commit", "body_rollback", "commit_rollback", "begin", "version3", "version2"))
def test_real_write_transaction_preserves_failure_and_rolls_back(failure: str) -> None:
    """BEGIN/版本/事务体/COMMIT与ROLLBACK异常均经过真实事务接口。

    Args:
        failure: 合成故障位置。
    Returns:
        无。
    Raises:
        AssertionError: 原异常被覆盖或事务顺序漂移。
    """
    conn = _Connection()
    conn.fail_sql = "COMMIT" if failure.startswith("commit") else "BEGIN IMMEDIATE" if failure == "begin" else None
    conn.fail_rollback = failure.endswith("rollback")
    conn.version = 3 if failure == "version3" else 2 if failure == "version2" else 0
    expected = store_module.LegacyHostStoreAdmissionError if failure.startswith("version") else RuntimeError if failure.startswith("body") else sqlite3.OperationalError
    with pytest.raises(expected) as caught:
        with store_module.write_transaction(conn):
            if failure.startswith("body"):
                raise RuntimeError("SYNTHETIC_BODY_FAILURE")
    assert conn.statements[0] == "BEGIN IMMEDIATE"
    if failure == "begin":
        assert conn.statements == ["BEGIN IMMEDIATE"]
    else:
        assert conn.statements[-1] == "ROLLBACK"
    if failure.startswith("body"):
        assert str(caught.value) == "SYNTHETIC_BODY_FAILURE"
    if failure.startswith("commit"):
        assert "COMMIT" in str(caught.value)


@pytest.mark.parametrize("fail_sql", ("PRAGMA journal_mode=WAL", "PRAGMA synchronous=FULL", "PRAGMA foreign_keys=ON", "PRAGMA busy_timeout=30000"))
def test_real_factory_closes_after_pragma_failure(tmp_path: Path, connector: _Connector, fail_sql: str) -> None:
    """配置失败必须关闭同一合成连接。

    Args:
        tmp_path: 合成目录。
        connector: 内存连接。
        fail_sql: 合成配置故障。
    Returns:
        无。
    Raises:
        AssertionError: factory漏关资源。
    """
    connector.connection.fail_sql = fail_sql
    with pytest.raises(sqlite3.OperationalError, match="SYNTHETIC_SQL_FAILURE"):
        store_module.create_host_store_connection(tmp_path / "synthetic.sqlite")
    assert connector.connection.close_count == 1


@pytest.mark.parametrize("version", (2, 3))
def test_real_factory_rejects_nonlegacy_version_and_closes(tmp_path: Path, connector: _Connector, version: int) -> None:
    """真实版本拒绝不配置后继PRAGMA。

    Args:
        tmp_path: 合成路径。
        connector: 内存连接。
        version: 未知或v3。
    Returns:
        无。
    Raises:
        AssertionError: 已切换库被接受。
    """
    connector.connection.version = version
    with pytest.raises(store_module.LegacyHostStoreAdmissionError):
        store_module.create_host_store_connection(tmp_path / "synthetic.sqlite")
    assert connector.connection.statements == ["PRAGMA main.user_version"]
    assert connector.connection.close_count == 1


def test_real_schema_missing_required_column_rolls_back(tmp_path: Path, connector: _Connector) -> None:
    """真实public schema检查在缺列时回滚并保留错误。

    Args:
        tmp_path: 合成目录。
        connector: 合成缺列。
    Returns:
        无。
    Raises:
        AssertionError: 错误被吞掉或漏回滚。
    """
    connector.connection.columns["runs"].remove("session_id")
    store = store_module.HostStore(tmp_path / "synthetic.sqlite")
    with pytest.raises(RuntimeError, match=r"missing_columns=\[session_id\]"):
        store.initialize_schema()
    assert connector.connection.statements[-1] == "ROLLBACK"
    store.close()


def test_real_close_tolerates_cleanup_error_and_unused_store(tmp_path: Path, connector: _Connector) -> None:
    """关闭失败仍清缓存；未建连的关闭不制造连接。

    Args:
        tmp_path: 合成目录。
        connector: 合成close故障。
    Returns:
        无。
    Raises:
        AssertionError: 关闭导致资源重开。
    """
    unused = store_module.HostStore(tmp_path / "unused.sqlite")
    unused.close()
    assert connector.paths == []
    active = store_module.HostStore(tmp_path / "active.sqlite")
    active.get_connection()
    connector.connection.fail_close = True
    active.close()
    active.close()
    assert connector.connection.close_count == 1


def test_real_legacy_path_preflight_absent_and_existing_fake_reader(tmp_path: Path, connector: _Connector) -> None:
    """absent parent不连接，已有合成leaf只走readonlyURI并关闭fake reader。

    Args:
        tmp_path: 合成目录。
        connector: 受控reader。
    Returns:
        无。
    Raises:
        AssertionError: 错误提前连接或漏关闭。
    """
    store_module.check_legacy_host_store_path(tmp_path / "missing" / "synthetic.sqlite")
    absent = tmp_path / "absent.sqlite"
    store_module.check_legacy_host_store_path(absent)
    assert connector.paths == []
    existing = tmp_path / "existing.sqlite"
    existing.write_bytes(b"SYNTHETIC_NOT_A_DATABASE")
    existing.chmod(0o600)
    store_module.check_legacy_host_store_path(existing)
    assert connector.paths == [existing.as_uri() + "?mode=ro"]
    assert connector.connection.close_count == 1 and existing.read_bytes() == b"SYNTHETIC_NOT_A_DATABASE"


def test_four_p0_public_module_origins_and_pure_contract_interfaces(capsys: pytest.CaptureFixture[str]) -> None:
    """四个测量来源必须来自隔离源码，其他三接口仅运行纯合成正常路径。

    Args:
        capsys: stub输出捕获。
    Returns:
        无。
    Raises:
        AssertionError: 来源漂移或公共接口失败。
    """
    for module, relative in ((store_module, "dayu/host/host_store.py"), (quiescence, "dayu/host/host_store_v3_quiescence.py"), (evidence, "dayu/contracts/official_launcher_evidence.py"), (runtime_broker, "dayu/packaging/host_store_v3/runtime_broker.py")):
        assert module.__file__ is not None and Path(module.__file__).resolve() == _ROOT / relative
    request = quiescence.build_host_store_official_legacy_admission_request_v1()
    assert request == quiescence.HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1
    snapshot = evidence.build_official_launcher_registry_snapshot_v1(os_family="LINUX", generation=0, discovery_source_count=0, discovery_source_root_sha256=hashlib.sha256(b"").hexdigest(), members=())
    assert snapshot.member_count == 0
    assert runtime_broker.main(()) == 0
    captured = capsys.readouterr()
    assert captured.err == "" and '"disposition":"NOT_ACTIVATED"' in captured.out


def test_exact_producer_argv_when_running_declared_p0_lane() -> None:
    """正式producer内核实际pytest argv；独立自测不冒称lane执行。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 生命周期owner、额外operand或顺序进入producer。
    """
    configured = os.environ.get("COVERAGE_FILE")
    if configured is None or Path(configured).resolve() != _ROOT / ".coverage.sa98.p0":
        return
    operands = (
        "tests/application/test_host_store_v3_quiescence.py", "tests/contracts/test_official_launcher_evidence.py",
        "tests/application/test_host_store_v3_connection_admission.py", "tests/packaging/test_host_store_v3_admission_matrix.py",
        "tests/packaging/test_host_store_v3_runtime_broker.py", "tests/packaging/test_host_store_v3_package_distribution.py",
        "tests/packaging/test_host_store_v3_p0_contract_goldens.py", "tests/validation/test_p0_host_store_v3_coverage_inputs.py",
    )
    assert tuple(sys.argv[1:]) == ("-q", *operands)
    assert Path.cwd().resolve() == _ROOT and sys.version_info[:2] == (3, 11)
