"""独占 PG16.14 的 S3 执行器机制验收；小型夹具不代表真实 Q60/S4/S5 通过。

机制测试只替换前沿准入，保留真实原锁及 S2 全目录采集；另独立验证真实准入在空库拒绝。
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import Connection, Engine, event
from sqlalchemy.exc import DBAPIError
from psycopg import Error as PgError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock, assert_migration_lock
from dayu.investment.storage.q60_formal import executor
from dayu.investment.storage.q60_formal.bundle import BundleManifest, OriginalBlock
from dayu.investment.storage.q60_formal.identity import ExpectedCatalog, build_reference_candidate
from dayu.investment.storage.q60_formal.receipt import RECEIPT_DDL, read_receipt
from tests.cli.workspace_migrations.test_q60_executor import bundle_sha, make_bundle
from tests.integration.investment.conftest import POSTGRES_16_14_IMAGE
from tests.integration.investment.test_b0_q60_catalog import _engine
from dayu.investment.storage.q60_formal.catalog import capture_catalog

pytestmark = pytest.mark.integration
_SQL = ("CREATE SCHEMA q60_slice; -- 原文中文\n", "CREATE TABLE q60_slice.item(id integer);",
        "REVOKE ALL ON q60_slice.item FROM PUBLIC; DO $$ BEGIN PERFORM 1; END $$;")


@dataclass
class SliceChecks:
    """小型夹具检查点；可在真实 DDL 后注入取消、Python 或 PG 错误。"""

    cancel: Event
    failure: str = ""
    calls: int = 0

    def boundary(self, connection: Connection, witness: MigrationLockWitness,
                 block: OriginalBlock, *, after: bool) -> None:
        """参数为实际块边界；返回无；指定位置注入原生错误/取消/Python异常。"""
        assert_migration_lock(connection, witness)
        if after:
            self.calls += 1
            if self.calls == 2:
                if self.failure == "pg":
                    connection.exec_driver_sql("SELECT 1/0")
                elif self.failure == "cancel":
                    self.cancel.set()
                elif self.failure == "python":
                    raise RuntimeError("slice-postcheck")

    def protection(self, connection: Connection, witness: MigrationLockWitness, *, final: bool) -> None:
        """参数为当前原根和保护时点；返回无；最终验收注入或锁失败抛异常。"""
        assert_migration_lock(connection, witness)
        if final and self.failure == "final":
            raise RuntimeError("slice-finalcheck")


@pytest.fixture(scope="module")
def release(tmp_path_factory: pytest.TempPathFactory) -> tuple[BundleManifest, ExpectedCatalog, Path]:
    """参数为临时路径工厂；返回两独立参考封存的小型发布包；采集/清理失败传播。"""
    root = tmp_path_factory.mktemp("q60-executor")
    bundle = make_bundle(root, _SQL)
    snapshots = []
    for _ in range(2):
        with _engine() as engine:
            with engine.begin() as connection:
                witness = acquire_migration_lock(connection)
                before = capture_catalog(connection, witness, source="reference", binary_identity=POSTGRES_16_14_IMAGE)
                for block in bundle.blocks:
                    connection.exec_driver_sql(block.sql)
                connection.exec_driver_sql(RECEIPT_DDL)
                after = capture_catalog(connection, witness, source="reference", binary_identity=POSTGRES_16_14_IMAGE)
                snapshots.append((before, after))
    expected = build_reference_candidate(*snapshots[0], *snapshots[1], source_sha256=bundle_sha(bundle))
    return bundle, expected, root


@pytest.fixture
def target(monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """参数为替换器；产出独占空库，机制测试仅替换前沿，不放宽原锁；清理失败传播。"""
    monkeypatch.setattr(executor, "_admit", assert_migration_lock)
    with _engine() as engine:
        yield engine


def run(engine: Engine, release: tuple[BundleManifest, ExpectedCatalog, Path],
        checks: SliceChecks) -> executor.ExecutionResult:
    """参数为独占目标、小型发布和检查点；返回实际执行结果；执行器异常原样传播。"""
    bundle, expected, root = release
    return executor.execute_bundle(engine, bundle, expected, source_root=root, manifest_sha256=bundle_sha(bundle),
                                   binary_identity=POSTGRES_16_14_IMAGE, checks=checks, cancel=checks.cancel)


def test_committed_receipt_exact_replay_and_drift(target: Engine,
        release: tuple[BundleManifest, ExpectedCatalog, Path]) -> None:
    """参数为独占库和参考包；验证原文字节、提交回执、重放零写及目录漂移拒绝；不符抛断言。"""
    checks = SliceChecks(Event())
    result = run(target, release, checks)
    assert result.executed_blocks == len(_SQL) and result.committed and checks.calls == len(_SQL)
    assert not result.installable and not result.live_acl_verified
    with target.begin() as connection:
        before = read_receipt(connection)
    checks.calls = 0
    replay = run(target, release, checks)
    assert replay.replay_verified and replay.executed_blocks == 0 and checks.calls == 0
    assert replay.receipt == result.receipt
    with target.begin() as connection:
        assert read_receipt(connection) == before
        connection.exec_driver_sql("ALTER TABLE q60_slice.item ADD COLUMN drift text")
    with pytest.raises(ValueError, match="REPLAY_MISMATCH"):
        run(target, release, checks)


@pytest.mark.parametrize("failure", ("pg", "python", "cancel", "final"))
def test_failure_cancel_and_postcheck_root_rollback(target: Engine,
        release: tuple[BundleManifest, ExpectedCatalog, Path], failure: str) -> None:
    """参数为失败向量；验证原生错误/取消/后验失败整根恢复且保留零对象；不符抛断言。"""
    checks = SliceChecks(Event(), failure)
    with pytest.raises((DBAPIError, RuntimeError, InterruptedError)) as captured:
        run(target, release, checks)
    assert any("ROOT_ROLLBACK_EXACT" in note for note in captured.value.__notes__)
    assert checks.calls == (len(_SQL) if failure == "final" else 2)
    if failure == "pg":
        assert isinstance(captured.value, DBAPIError) and isinstance(captured.value.orig, PgError)
        assert captured.value.orig.sqlstate == "22012"
    with target.begin() as connection:
        assert connection.exec_driver_sql("SELECT to_regnamespace('q60_slice')").scalar_one() is None
        assert read_receipt(connection) is None


def test_real_admission_rejects_empty_frontier(release: tuple[BundleManifest, ExpectedCatalog, Path]) -> None:
    """参数为小型包；原准入在空前沿拒绝且零 Q60 对象；不符抛断言。"""
    with _engine() as engine:
        with pytest.raises(PlatformMigrationAdmissionError, match="M3_VERIFIER_AUTHORITY"):
            run(engine, release, SliceChecks(Event()))
        with engine.begin() as connection:
            assert read_receipt(connection) is None
            assert connection.exec_driver_sql("SELECT to_regnamespace('q60_slice')").scalar_one() is None


def test_receipt_wrong_package_missing_receipt_and_budget(target: Engine,
        release: tuple[BundleManifest, ExpectedCatalog, Path]) -> None:
    """参数为目标和参考包；验证回执篡改、无回执已有对象和非法预算拒绝；不符抛断言。"""
    bundle, expected, root = release
    with pytest.raises(ValueError, match="INVALID_BUDGET"):
        executor.execute_bundle(target, bundle, expected, source_root=root, manifest_sha256=bundle_sha(bundle),
                                binary_identity=POSTGRES_16_14_IMAGE, checks=SliceChecks(Event()),
                                cancel=Event(), budget_seconds=0)
    run(target, release, SliceChecks(Event()))
    with target.begin() as connection:
        payload = read_receipt(connection)
        assert payload is not None
        connection.exec_driver_sql("UPDATE dayu_q60_original_install.receipt SET payload=replace(payload,%s,%s)",
                                   (bundle_sha(bundle), "0" * 64))
    with pytest.raises(ValueError, match="REPLAY_MISMATCH"):
        run(target, release, SliceChecks(Event()))
    with target.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA dayu_q60_original_install CASCADE")
    with pytest.raises(ValueError, match="BASELINE_MISMATCH"):
        run(target, release, SliceChecks(Event()))


def test_commit_error_is_unknown_not_rollback(target: Engine,
        release: tuple[BundleManifest, ExpectedCatalog, Path]) -> None:
    """参数为目标和小型包；提交开始处断言失败必须标未知，禁止冒称回滚；不符抛断言。"""
    event.listen(target, "commit", fail_commit)
    try:
        with pytest.raises(executor.CommitOutcomeUnknown) as captured:
            run(target, release, SliceChecks(Event()))
        assert isinstance(captured.value.__cause__, OSError)
        assert not any("ROOT_ROLLBACK_EXACT" in note for note in captured.value.__cause__.__notes__)
    finally:
        event.remove(target, "commit", fail_commit)


def fail_commit(connection: Connection) -> None:
    """参数为提交连接；返回无；模拟 COMMIT 通道失败并抛 OSError。"""
    raise OSError("commit-channel-loss")
