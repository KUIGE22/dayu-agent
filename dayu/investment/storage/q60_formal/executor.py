"""固定原文包的单根执行器；准入、目录、保护面及回执都闭合后只提交一次。

本模块不签发包、不补齐 S4 证据、不修改历史许可字段；原生异常保持同一异常对象。
"""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Protocol

from pglast import ast, parse_sql
from sqlalchemy import Connection, Engine

from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness, acquire_migration_lock, assert_migration_lock, require_idle_migration_connection,
)
from dayu.investment.storage.q60_formal.bundle import BundleManifest, OriginalBlock
from dayu.investment.storage.q60_formal.catalog import capture_catalog
from dayu.investment.storage.q60_formal.identity import COLLECTOR_VERSION, CatalogSnapshot, ExpectedCatalog, array, canonical, record, verify_catalogs
from dayu.investment.storage.q60_formal.receipt import (
    BlockReceipt, InstallReceipt, RECEIPT_DDL, read_receipt, write_receipt,
)

_MILLISECONDS = 1000


class InstallationChecks(Protocol):
    """由边界验收方提供 S4 检查点和保护行/写尝试证据；执行器不提供宽松默认实现。"""

    def boundary(self, connection: Connection, witness: MigrationLockWitness,
                 block: OriginalBlock, *, after: bool) -> None:
        """参数为当前原根、块及前后时点；返回无；缺证据或边界漂移必须抛异常。"""
        ...

    def protection(self, connection: Connection, witness: MigrationLockWitness, *, final: bool) -> None:
        """参数为当前原根及前置/最终时点；返回无；writer、行字节或写尝试不符合契约必须抛异常。"""
        ...


@dataclass(frozen=True)
class ExecutionResult:
    """本次执行实际发送数及结果；不代表 S5 安装许可或 live ACL 通过。"""

    receipt: InstallReceipt
    executed_blocks: int
    replay_verified: bool
    committed: bool = True
    installable: bool = False
    live_acl_verified: bool = False


class CommitOutcomeUnknown(RuntimeError):
    """COMMIT 已开始但结果未获确认；必须新连接原锁下查回执/目录，禁止盲重试。"""


def _validate_sources(manifest: BundleManifest, root: Path, pinned_sha256: str) -> tuple[BlockReceipt, ...]:
    """参数为不可变包、源根及带外摘要；返回逐块字节账；来源、阻断项或事务边界非法抛异常。"""
    if sha256(manifest.to_bytes()).hexdigest() != pinned_sha256:
        raise ValueError("Q60_EXECUTOR_MANIFEST_DRIFT")
    if manifest.blockers or any(block.blockers for block in manifest.blocks) or not manifest.blocks:
        raise ValueError("Q60_EXECUTOR_UNRESOLVED_BUNDLE")
    for pin in (*manifest.inputs, *manifest.assets):
        raw = (root / pin.path).read_bytes()
        if len(raw) != pin.size or sha256(raw).hexdigest() != pin.sha256 or (root / pin.path).read_bytes() != raw:
            raise ValueError("Q60_EXECUTOR_SOURCE_DRIFT")
    receipts: list[BlockReceipt] = []
    for block in manifest.blocks:
        chunks: list[bytes] = []
        for selector in block.selectors:
            raw = (root / selector.source).read_bytes()
            chunk = raw[selector.start:selector.end]
            if sha256(chunk).hexdigest() != selector.sha256 or (root / selector.source).read_bytes() != raw:
                raise ValueError("Q60_EXECUTOR_SELECTOR_DRIFT")
            chunks.append(chunk)
        sql = block.sql.encode("utf-8")
        if not chunks or b"".join(chunks) != sql:
            raise ValueError("Q60_EXECUTOR_ORIGINAL_BYTES_REQUIRED")
        # 只检查宿主事务边界；不复刻函数正文语义。DO 的可事务性由 S4 原来源证据负责。
        for statement in parse_sql(block.sql):
            node = statement.stmt
            if isinstance(node, (ast.TransactionStmt, ast.CreatedbStmt, ast.DropdbStmt, ast.AlterSystemStmt, ast.VacuumStmt)):
                raise ValueError("Q60_EXECUTOR_TRANSACTION_ESCAPE")
            if isinstance(node, (ast.IndexStmt, ast.DropStmt)) and node.concurrent:
                raise ValueError("Q60_EXECUTOR_NONTRANSACTIONAL_SQL")
        receipts.append(BlockReceipt(block.block_id, len(sql), block.sql_sha256))
    return tuple(receipts)


def _admit(connection: Connection, witness: MigrationLockWitness) -> None:
    """参数为当前原锁根；完整调用 M3/F0 准入并核真实0010；返回无，准入失败原样传播。"""
    require_human_session_schema(connection, witness)
    if connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() != ["0010_agent_run_outcomes"]:
        raise ValueError("Q60_EXECUTOR_REAL_0010_REQUIRED")
    if connection.exec_driver_sql("SHOW client_encoding").scalar_one() != "UTF8":
        raise ValueError("Q60_EXECUTOR_UTF8_REQUIRED")
    assert_migration_lock(connection, witness)


def _capture(connection: Connection, witness: MigrationLockWitness, binary_identity: str) -> CatalogSnapshot:
    """参数为原根和固定 PG 二进制身份；返回 S2 完整快照；采集/锁异常传播。"""
    return capture_catalog(connection, witness, source="target", binary_identity=binary_identity)


def _check_cancel(cancel: Event, deadline: float) -> None:
    """参数为取消事件及单调时钟期限；返回无；取消或预算耗尽抛 InterruptedError/TimeoutError。"""
    if cancel.is_set():
        raise InterruptedError("Q60_EXECUTOR_CANCELLED")
    if monotonic() >= deadline:
        raise TimeoutError("Q60_EXECUTOR_BUDGET_EXHAUSTED")


def _replay(connection: Connection, before: CatalogSnapshot, expected: ExpectedCatalog,
            manifest_sha256: str, blocks: tuple[BlockReceipt, ...], payload: str) -> InstallReceipt:
    """参数为已准入目录、固定包及现有回执；返回精确匹配回执；错版、目录或回执漂移抛异常，无写。"""
    document = record(json.loads(expected.payload))
    stored = record(json.loads(payload))
    receipt = InstallReceipt(manifest_sha256, expected.sha256, blocks, str(stored.get("baseline_raw")),
                             before.raw_sha256, before.logical_sha256)
    if (document.get("source_sha256") != manifest_sha256 or document.get("final") != before.logical_sha256
            or canonical(document.get("environment")) != before.environment
            or document.get("status") != "candidate" or document.get("version") != COLLECTOR_VERSION
            or before.instance in array(document["reference_instances"]) or receipt.payload() != payload):
        raise ValueError("Q60_EXECUTOR_REPLAY_MISMATCH")
    return receipt


def execute_bundle(engine: Engine, manifest: BundleManifest, expected: ExpectedCatalog, *,
                   source_root: Path, manifest_sha256: str, binary_identity: str,
                   checks: InstallationChecks, cancel: Event, budget_seconds: float = 3600) -> ExecutionResult:
    """参数为独占引擎、固定来源/独立期望、S4检查、取消和预算；返回提交或无写重放结果。

    源/准入/检查失败及 BaseException 原样传播，并在新根原锁下核完整 Craw 恢复；
    COMMIT 错误抛 CommitOutcomeUnknown，不声称已回滚且不自动重试。
    """
    if not 0 < budget_seconds < float("inf"):
        raise ValueError("Q60_EXECUTOR_INVALID_BUDGET")
    blocks = _validate_sources(manifest, source_root, manifest_sha256)
    if record(json.loads(expected.payload)).get("source_sha256") != manifest_sha256:
        raise ValueError("Q60_EXECUTOR_EXPECTED_SOURCE_DRIFT")
    deadline = monotonic() + budget_seconds
    before: CatalogSnapshot | None = None
    current = "admission"
    committing = False
    try:
        with engine.connect() as connection:
            require_idle_migration_connection(connection)
            with connection.begin():
                witness = acquire_migration_lock(connection)
                _admit(connection, witness)
                _check_cancel(cancel, deadline)
                checks.protection(connection, witness, final=False)
                before = _capture(connection, witness, binary_identity)
                payload = read_receipt(connection)
                if payload is not None:
                    receipt = _replay(connection, before, expected, manifest_sha256, blocks, payload)
                    checks.protection(connection, witness, final=True)
                    _admit(connection, witness)
                    _check_cancel(cancel, deadline)
                    after = _capture(connection, witness, binary_identity)
                    if before.raw_sha256 != after.raw_sha256 or read_receipt(connection) != payload:
                        raise ValueError("Q60_EXECUTOR_REPLAY_WROTE")
                    connection.rollback()
                    return ExecutionResult(receipt, 0, True, committed=False)
                document = record(json.loads(expected.payload))
                if document.get("baseline") != before.logical_sha256:
                    raise ValueError("Q60_EXECUTOR_BASELINE_MISMATCH")
                for block in manifest.blocks:
                    current = block.block_id + ":" + block.sql_sha256
                    _check_cancel(cancel, deadline)
                    assert_migration_lock(connection, witness)
                    checks.boundary(connection, witness, block, after=False)
                    _check_cancel(cancel, deadline)
                    connection.exec_driver_sql("SELECT pg_catalog.set_config('statement_timeout',%s,true)",
                                               (str(max(1, int((deadline - monotonic()) * _MILLISECONDS))),))
                    # 无参数、无字符串改写：psycopg 发送与已固定 UTF-8 原文完全相同的正文。
                    connection.exec_driver_sql(block.sql)
                    assert_migration_lock(connection, witness)
                    checks.boundary(connection, witness, block, after=True)
                connection.exec_driver_sql(RECEIPT_DDL)
                after = _capture(connection, witness, binary_identity)
                verify_catalogs(before, after, expected, source_sha256=manifest_sha256)
                checks.protection(connection, witness, final=True)
                _admit(connection, witness)
                assert_migration_lock(connection, witness)
                receipt = InstallReceipt(manifest_sha256, expected.sha256, blocks, before.raw_sha256,
                                         after.raw_sha256, after.logical_sha256)
                write_receipt(connection, receipt)
                if read_receipt(connection) != receipt.payload():
                    raise ValueError("Q60_EXECUTOR_RECEIPT_READBACK")
                _check_cancel(cancel, deadline)
                assert_migration_lock(connection, witness)
                if _capture(connection, witness, binary_identity).raw_sha256 != after.raw_sha256:
                    raise ValueError("Q60_EXECUTOR_FINAL_CATALOG_DRIFT")
                _check_cancel(cancel, deadline)
                committing = True
            return ExecutionResult(receipt, len(blocks), False)
    except BaseException as error:
        error.add_note("Q60_EXECUTOR_BLOCK=" + current)
        if committing:
            raise CommitOutcomeUnknown("Q60_EXECUTOR_COMMIT_OUTCOME_UNKNOWN") from error
        if before is not None:
            try:
                with engine.begin() as recovery:
                    witness = acquire_migration_lock(recovery)
                    restored = _capture(recovery, witness, binary_identity)
                    if (restored.instance != before.instance or restored.raw_sha256 != before.raw_sha256
                            or restored.logical_sha256 != before.logical_sha256):
                        raise AssertionError("Q60_EXECUTOR_ROOT_ROLLBACK_MISMATCH")
                    _admit(recovery, witness)
            except BaseException as recovery_error:
                error.add_note("Q60_EXECUTOR_RECOVERY_UNVERIFIED=" + repr(recovery_error))
                raise error from recovery_error
            error.add_note("Q60_EXECUTOR_ROOT_ROLLBACK_EXACT;retained_objects=0")
        raise
