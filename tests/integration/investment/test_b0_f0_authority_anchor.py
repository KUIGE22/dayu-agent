"""在隔离 PostgreSQL 核对迁移信任锚的提交、发布及拒绝边界。"""

import json
import os
from pathlib import Path
import stat
from time import monotonic, sleep

import pytest
from alembic import command
from sqlalchemy import Engine, event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.config import (
    DAYU_PLATFORM_POSTGRES_DSN_ENV,
    DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV,
)
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_provision import (
    provision_migration_authority,
    read_migration_authority_anchor,
)
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _alembic_config
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils.provision_platform_migration_authority import main

pytestmark = pytest.mark.integration

_ANCHOR_REQUIRED = "^MIGRATION_AUTHORITY_ANCHOR_REQUIRED$"
_CARRIER = "public.dayu_migration_authority_receipts_v1"
_EXISTING_BYTES = b"existing anchor bytes\n"
_ACK_LOSS = "synthetic COMMIT acknowledgement loss"


def _new_path(tmp_path: Path) -> Path:
    """为本用例建立无符号链接、仅当前 UID 可访问的信任锚目录。

    Args:
        tmp_path: pytest 为本用例分配的临时目录。

    Returns:
        绝对路径，指向尚未创建的信任锚文件。

    Raises:
        OSError: 目录创建失败时传播。
    """

    directory = tmp_path.resolve(strict=True) / "authority"
    directory.mkdir(mode=0o700)
    return directory / "anchor.json"


def _assert_single_committed_provision(connection: Connection) -> None:
    """从独立后端确认技术载体和 P 回执已提交，历史 head 保持原值。

    Args:
        connection: 指向本用例隔离库的独立观察连接。

    Returns:
        无。

    Raises:
        AssertionError: P 回执未提交、重复或历史 head 被修改。
    """

    assert connection.exec_driver_sql(f"SELECT receipt_kind FROM {_CARRIER}").scalars().all() == [
        "BOOTSTRAP_PROVISION",
    ]
    assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
        "0008_candidate_intake"
    )


def _reject_mutating_sql(
    connection: Connection, cursor: DBAPICursor, statement: str,
    parameters: SqlParameters, context: ExecutionContext, executemany: bool,
) -> None:
    """在文件准入负例中拦截 SQL 变更语句。"""

    del connection, cursor, parameters, context, executemany
    assert statement.lstrip().upper().startswith(("SELECT ", "WITH "))


def test_migration_authority_anchor_commit_and_fresh_read(
    committed_case_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在数据库提交后发布文件，再从独立后端核对可信身份。

    Args:
        committed_case_pg: 本用例专用的原 0008 PostgreSQL engine。
        tmp_path: 隔离文件目录。
        monkeypatch: 限定本用例的 Alembic 锚配置。

    Returns:
        无。

    Raises:
        AssertionError: 发布顺序、权限、数据库身份或调用方连接状态不符。
    """

    anchor = _new_path(tmp_path)

    def assert_absent_at_commit(connection: Connection) -> None:
        """数据库实际提交前，目标文件仍须缺席。"""
        assert not connection.closed
        assert not anchor.exists()

    with committed_case_pg.connect() as operator, committed_case_pg.connect() as reader:
        event.listen(operator, "commit", assert_absent_at_commit)
        try:
            identity = provision_migration_authority(operator, anchor)
        finally:
            event.remove(operator, "commit", assert_absent_at_commit)
        assert not operator.closed and not operator.in_transaction()
        directory = anchor.parent.stat()
        published = anchor.lstat()
        assert stat.S_ISDIR(directory.st_mode) and stat.S_IMODE(directory.st_mode) == 0o700
        assert stat.S_ISREG(published.st_mode) and stat.S_IMODE(published.st_mode) == 0o600
        assert published.st_nlink == 1 and directory.st_uid == published.st_uid == os.geteuid()

        with reader.begin():
            lock = acquire_migration_lock(reader)
            assert lock.backend_pid != identity.creator_backend_pid
            assert lock.top_xid8 != identity.creator_top_xid8
            assert read_migration_authority_anchor(reader, lock, anchor) == identity
            _assert_single_committed_provision(reader)

            original = anchor.read_bytes()
            payload = json.loads(original)
            payload["unexpected"] = True
            anchor.write_text(json.dumps(payload), encoding="utf-8")
            with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
                read_migration_authority_anchor(reader, lock, anchor)
            anchor.write_bytes(original)
            assert read_migration_authority_anchor(reader, lock, anchor) == identity

        config = _alembic_config()
        config.attributes["connection"] = reader
        monkeypatch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
        with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
            command.upgrade(config, "head")
        monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
        command.upgrade(config, "head")
        assert not reader.closed and not reader.in_transaction()


@pytest.mark.parametrize("path_case", ("existing-file", "unsafe-mode", "symlink-directory", "relative"))
def test_migration_authority_anchor_rejects_path_before_ddl(
    original_pg: Engine, tmp_path: Path, path_case: str,
) -> None:
    """文件准入失败时保持原路径和数据库内容。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。
        tmp_path: 隔离文件目录。
        path_case: 固定的路径偏离场景。

    Returns:
        无。

    Raises:
        AssertionError: 不合法路径被采用、文件被覆盖或技术载体被提交。
    """

    anchor = _new_path(tmp_path)
    supplied = anchor
    if path_case == "existing-file":
        anchor.write_bytes(_EXISTING_BYTES)
        anchor.chmod(0o600)
    elif path_case == "unsafe-mode":
        anchor.parent.chmod(0o750)
    elif path_case == "symlink-directory":
        alias = anchor.parent.with_name("alias")
        alias.symlink_to(anchor.parent, target_is_directory=True)
        supplied = alias / anchor.name
    else:
        supplied = Path(anchor.name)

    with original_pg.connect() as operator, original_pg.connect() as observer:
        event.listen(operator, "before_cursor_execute", _reject_mutating_sql)
        try:
            with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
                provision_migration_authority(operator, supplied)
        finally:
            event.remove(operator, "before_cursor_execute", _reject_mutating_sql)
        assert not operator.closed and not operator.in_transaction()
        assert observer.exec_driver_sql(f"SELECT pg_catalog.to_regclass('{_CARRIER}')").scalar_one() is None
        if path_case == "existing-file":
            assert anchor.read_bytes() == _EXISTING_BYTES
        else:
            assert not anchor.exists()


def test_migration_authority_anchor_commit_ack_unknown_preserves_carrier(
    committed_case_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实数据库提交后模拟调用方收到异常，信任锚不应发布或补发。

    Args:
        committed_case_pg: 本用例专用的原 0008 PostgreSQL engine。
        tmp_path: 隔离文件目录。
        monkeypatch: 在本用例专用 dialect 注入提交确认异常。

    Returns:
        无。

    Raises:
        AssertionError: 确认丢失后发布信任锚、删除载体或盲目重试。
    """

    anchor = _new_path(tmp_path)
    dialect = committed_case_pg.dialect
    original_commit = dialect.do_commit
    with committed_case_pg.connect() as operator, committed_case_pg.connect() as reader:
        operator_driver = operator.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """让服务器确实提交，再向操作连接返回合成异常。"""
            original_commit(connection)
            if connection.driver_connection is operator_driver:
                raise OSError(_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                provision_migration_authority(operator, anchor)
        assert not operator.closed
        assert not anchor.exists()

        with reader.begin():
            lock = acquire_migration_lock(reader)
            _assert_single_committed_provision(reader)
            with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
                read_migration_authority_anchor(reader, lock, anchor)
        assert not anchor.exists()
        config = _alembic_config()
        config.attributes["connection"] = reader
        monkeypatch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
        with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
            command.upgrade(config, "head")
        assert not reader.closed and not reader.in_transaction()


def test_migration_authority_anchor_publish_collision_never_overwrites(
    committed_case_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """提交后抢占文件名会阻止发布，并保留未知文件和已提交数据库记录。

    Args:
        committed_case_pg: 本用例专用的原 0008 PostgreSQL engine。
        tmp_path: 隔离文件目录。
        monkeypatch: 在实际提交返回后插入合成发布竞争者。

    Returns:
        无。

    Raises:
        AssertionError: 竞争文件被覆盖、删除，或数据库已提交记录消失。
    """

    anchor = _new_path(tmp_path)
    dialect = committed_case_pg.dialect
    original_commit = dialect.do_commit
    with committed_case_pg.connect() as operator, committed_case_pg.connect() as observer:
        operator_driver = operator.connection.driver_connection

        def commit_then_claim_path(connection: PoolProxiedConnection) -> None:
            """在服务器提交与正式发布之间为另一个作者保留文件名。"""
            original_commit(connection)
            if connection.driver_connection is operator_driver:
                with anchor.open("xb") as competitor:
                    competitor.write(_EXISTING_BYTES)
                anchor.chmod(0o600)

        with monkeypatch.context() as patch:
            patch.setattr(dialect, "do_commit", commit_then_claim_path)
            with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
                provision_migration_authority(operator, anchor)
        assert not operator.closed and not operator.in_transaction()
        assert anchor.read_bytes() == _EXISTING_BYTES
        _assert_single_committed_provision(observer)



def test_migration_authority_anchor_reports_unconfirmed_directory_sync(
    committed_case_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """目录同步失败时保留已创建的名字，并明确报告发布未确认。

    Args:
        committed_case_pg: 专用于本用例的 PostgreSQL engine。
        tmp_path: 本用例临时文件目录。
        monkeypatch: 限定本次目录同步故障。

    Returns:
        无。

    Raises:
        AssertionError: 数据库未提交、文件未保留或发布结果被误报。
    """

    anchor = _new_path(tmp_path)
    original_sync = os.fsync

    def fail_directory_sync(descriptor: int) -> None:
        """仅在同步当前测试的目标目录时模拟 I/O 失败。"""
        info = os.fstat(descriptor)
        if stat.S_ISDIR(info.st_mode) and info.st_ino == anchor.parent.stat().st_ino:
            raise OSError("synthetic directory sync failure")
        original_sync(descriptor)

    with committed_case_pg.connect() as operator, committed_case_pg.connect() as reader:
        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", fail_directory_sync)
            with pytest.raises(
                PlatformMigrationAdmissionError,
                match="^MIGRATION_AUTHORITY_ANCHOR_PUBLICATION_UNCONFIRMED$",
            ):
                provision_migration_authority(operator, anchor)
        assert not operator.closed and not operator.in_transaction()
        assert anchor.is_file() and anchor.lstat().st_nlink == 1
        with reader.begin():
            _assert_single_committed_provision(reader)
            lock = acquire_migration_lock(reader)
            with monkeypatch.context() as patch:
                patch.setattr(os, "fsync", fail_directory_sync)
                with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR_REQUIRED):
                    read_migration_authority_anchor(reader, lock, anchor)
            read_migration_authority_anchor(reader, lock, anchor)


def test_migration_authority_provision_requires_server_fsync(
    committed_case_pg: Engine, tmp_path: Path,
) -> None:
    """只在本用例专用 PostgreSQL 验证 fsync 关闭时的零变更拒绝。

    Args:
        committed_case_pg: 测试结束销毁的专用 PostgreSQL 集群。
        tmp_path: 本用例临时文件目录。

    Returns:
        无。

    Raises:
        AssertionError: 配置未生效、载体已创建或信任锚已发布。
    """

    anchor = _new_path(tmp_path)
    with committed_case_pg.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
        admin.exec_driver_sql("ALTER SYSTEM SET fsync = off")
        assert admin.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + 5
        while admin.exec_driver_sql("SHOW fsync").scalar_one() != "off":
            if monotonic() >= deadline:
                pytest.fail("disposable PostgreSQL did not reload fsync setting")
            sleep(0.02)

    with committed_case_pg.connect() as operator:
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"):
            provision_migration_authority(operator, anchor)
        assert not operator.in_transaction()
        assert operator.exec_driver_sql(f"SELECT pg_catalog.to_regclass('{_CARRIER}')").scalar_one() is None
    assert not anchor.exists()


def test_migration_authority_operator_cli_publishes_known_commit(
    committed_case_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """走 operator 工具入口，验证成功诊断和持久锚回读。

    Args:
        committed_case_pg: 专用于本用例的 PostgreSQL engine。
        tmp_path: 本用例临时文件目录。
        monkeypatch: 设置工具使用的合成连接与锚路径。
        capsys: 捕获工具终态输出。

    Returns:
        无。

    Raises:
        AssertionError: 工具或数据库没有记录明确终态。
    """

    anchor = _new_path(tmp_path)
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    monkeypatch.setenv(DAYU_PLATFORM_POSTGRES_DSN_ENV, committed_case_pg.url.render_as_string(hide_password=False))
    assert main() == 0
    captured = capsys.readouterr()
    assert captured.out == "MIGRATION_AUTHORITY_PROVISIONED\n" and captured.err == ""
    with committed_case_pg.begin() as reader:
        lock = acquire_migration_lock(reader)
        read_migration_authority_anchor(reader, lock, anchor)
        _assert_single_committed_provision(reader)
