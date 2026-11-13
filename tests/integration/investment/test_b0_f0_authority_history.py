"""在独占 PG16 上验证技术历史读回与现行角色绑定。"""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from sqlalchemy import Connection, Engine, text

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_carrier import (
    CarrierIdentity,
    provision_migration_authority_carrier,
    read_migration_authority_carrier,
)
from dayu.investment.storage.migrations._migration_authority_history import (
    _role_bytes,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_roles import read_migration_authority_roles
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.conftest import _alembic_config
from tests.integration.investment.test_b0_f0_authority_anchor import _new_path
from tests.integration.investment.test_b0_f0_authority_roles import _create_roles
from tests.integration.investment.test_b0_f0_predecessor_lineage import committed_case_pg as committed_case_pg

pytestmark = pytest.mark.integration

_TABLE = "public.dayu_migration_authority_receipts_v1"
_OWNER = "dayu_platform_function_owner"
_EXECUTOR = "dayu_platform_system_executor"
_FEATURE = "0010_agent_run_outcomes"
_BASELINE = "0008_candidate_intake"
_MARKER = "dayu.schema-authority/0010-created/v1"
_CONFLICT = "^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"
_BASELINE_BYTES = b'{"fixture_head":"0008_candidate_intake"}'
_INSTALL_BYTES = b'{"fixture_head":"0010_agent_run_outcomes"}'
_RETIRE_BYTES = b'{"resolved_target":"0008_candidate_intake"}'
_ADD = text(f"""
INSERT INTO {_TABLE} (
    receipt_id, operation_id, prior_receipt_id, receipt_kind, cluster_system_identifier, database_oid,
    creator_role_oid, database_name, creator_role_name, creator_backend_pid, creator_top_xid8,
    creator_revision, marker, object_kind, object_oid, object_name, before_catalog, after_catalog
)
SELECT :receipt_id, :operation_id, :prior, :kind, cluster_system_identifier, database_oid,
       creator_role_oid, database_name, creator_role_name, :pid, :xid,
       '{_FEATURE}', '{_MARKER}', :object_kind, CAST(:oid AS pg_catalog.oid), :name,
       CAST(:before AS pg_catalog.jsonb), CAST(:after AS pg_catalog.jsonb)
FROM {_TABLE} WHERE receipt_id=:root
""")


def _append(
    conn: Connection, lock: MigrationLockWitness, anchor: CarrierIdentity,
    operation: UUID, prior: UUID, kind: str, object_kind: str, oid: int, name: str,
    before: bytes | None, after: bytes,
) -> UUID:
    """向本测试专属技术表插入模拟回执。

    Args:
        conn: 测试连接。
        lock: 当前操作的真实事务见证。
        anchor: 测试 bootstrap 身份。
        operation: 测试操作 ID。
        prior: 前驱回执 ID。
        kind: 回执种类。
        object_kind: 对象种类。
        oid: 实际对象 OID。
        name: 固定对象名称。
        before: 测试前像。
        after: 测试后像。

    Returns:
        新回执 ID。

    Raises:
        DBAPIError: 物理约束拒绝时传播。
    """
    receipt_id = uuid4()
    conn.execute(_ADD, {
        "receipt_id": receipt_id, "operation_id": operation, "prior": prior, "kind": kind,
        "pid": lock.backend_pid, "xid": lock.top_xid8, "object_kind": object_kind, "oid": oid, "name": name,
        "before": None if before is None else before.decode(), "after": after.decode(), "root": anchor.receipt_id,
    })
    return receipt_id


def _append_install(
    conn: Connection, lock: MigrationLockWitness, anchor: CarrierIdentity, prior: UUID,
) -> tuple[UUID, int, int]:
    """用真实目录中的角色 OID 构造完整模拟安装链。

    Args:
        conn: 测试连接。
        lock: 测试安装操作的事务见证。
        anchor: 测试 bootstrap 身份。
        prior: 已提交前沿。

    Returns:
        安装回执 ID 及两个角色 OID。

    Raises:
        DBAPIError: 测试目录操作失败。
    """
    operation = uuid4()
    _create_roles(conn)
    conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {_OWNER}")
    owner, executor = read_migration_authority_roles(conn)
    previous = _append(
        conn, lock, anchor, operation, prior, "BASELINE_CAPTURE", "BASELINE_0008",
        anchor.database_oid, _BASELINE, _BASELINE_BYTES, _BASELINE_BYTES,
    )
    for catalog, object_kind in ((owner, "FUNCTION_OWNER"), (executor, "SYSTEM_EXECUTOR")):
        previous = _append(
            conn, lock, anchor, operation, previous, "OBJECT_CREATE", object_kind,
            catalog["role_oid"], catalog["role_name"], None, _role_bytes(catalog),
        )
    installed = _append(
        conn, lock, anchor, operation, previous, "REVISION_INSTALL", "REVISION_0010",
        anchor.database_oid, _FEATURE, _BASELINE_BYTES, _INSTALL_BYTES,
    )
    return installed, owner["role_oid"], executor["role_oid"]


def test_committed_history_uses_actual_role_generation(committed_case_pg: Engine) -> None:
    """核真实提交与独立读回、当前授权漂移、退休和重新安装。

    Args:
        committed_case_pg: 本用例独占的原 0008 集群。

    Returns:
        无。

    Raises:
        AssertionError: 历史链、角色身份或独立旧准入入口结果不符。
    """
    with committed_case_pg.connect() as writer, committed_case_pg.connect() as observer:
        with writer.begin():
            bootstrap = provision_migration_authority_carrier(writer, acquire_migration_lock(writer))
        with observer.begin():
            locked = acquire_migration_lock(observer)
            assert [r.node for r in read_locked_migration_authority_history(observer, locked, bootstrap)] == ["P"]
        with writer.begin():
            install_lock = acquire_migration_lock(writer)
            installed, first_owner, first_executor = _append_install(writer, install_lock, bootstrap, bootstrap.receipt_id)
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                read_locked_migration_authority_history(writer, install_lock, bootstrap)
        with observer.begin():
            locked = acquire_migration_lock(observer)
            history = read_locked_migration_authority_history(observer, locked, bootstrap)
            assert [r.node for r in history] == ["P", "B", "F", "E", "I"]
            assert history[-1].receipt_id == installed
            assert (history[-3].object_oid, history[-2].object_oid) == (first_owner, first_executor)
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                read_migration_authority_carrier(observer, locked, bootstrap)

        with writer.begin():
            writer.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {_EXECUTOR}")
        with observer.begin(), pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
            read_locked_migration_authority_history(observer, acquire_migration_lock(observer), bootstrap)
        with writer.begin():
            retire_lock = acquire_migration_lock(writer)
            writer.exec_driver_sql(f"REVOKE USAGE ON SCHEMA public FROM {_EXECUTOR}")
            writer.exec_driver_sql(f"REVOKE USAGE ON SCHEMA public FROM {_OWNER}")
            writer.exec_driver_sql(f"DROP ROLE {_OWNER}, {_EXECUTOR}")
            retired = _append(
                writer, retire_lock, bootstrap, uuid4(), installed, "REVISION_RETIRE", "REVISION_0010",
                bootstrap.database_oid, _FEATURE, _INSTALL_BYTES, _RETIRE_BYTES,
            )
        with observer.begin():
            history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), bootstrap)
            assert history[-1].node == "R" and history[-1].receipt_id == retired
        with writer.begin() as stray_transaction:
            _create_roles(writer)
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                read_locked_migration_authority_history(writer, acquire_migration_lock(writer), bootstrap)
            stray_transaction.rollback()
        with writer.begin():
            second_install, second_owner, second_executor = _append_install(
                writer, acquire_migration_lock(writer), bootstrap, retired,
            )
        with observer.begin():
            history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), bootstrap)
            assert [r.node for r in history] == ["P", "B", "F", "E", "I", "R", "B", "F", "E", "I"]
            assert history[-1].receipt_id == second_install
            assert (history[-3].object_oid, history[-2].object_oid) == (second_owner, second_executor)
            assert {first_owner, first_executor}.isdisjoint((second_owner, second_executor))


def test_historical_alembic_entry_requires_compatible_authority_frontier(
    committed_case_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同一锁入口拒绝 I 前沿，并继续接受可信退休后的原迁移路径。

    Args:
        committed_case_pg: 本用例独占的原 0008 数据库。
        tmp_path: 允许发布测试锚的专属目录。
        monkeypatch: 仅为当前用例设置锚路径。

    Returns:
        无。

    Raises:
        AssertionError: 入口拒绝、原路径或回执保留不符。
    """
    anchor = _new_path(tmp_path)
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    config = _alembic_config()
    with committed_case_pg.connect() as writer, committed_case_pg.connect() as supplied:
        config.attributes["connection"] = supplied
        identity = provision_migration_authority(writer, anchor)
        with writer.begin():
            lock = acquire_migration_lock(writer)
            installed, _, _ = _append_install(writer, lock, identity, identity.receipt_id)
        with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
            command.upgrade(config, "head")
        assert not supplied.closed and not supplied.in_transaction()

        with writer.begin():
            lock = acquire_migration_lock(writer)
            writer.exec_driver_sql(f"REVOKE USAGE ON SCHEMA public FROM {_OWNER}")
            writer.exec_driver_sql(f"DROP ROLE {_OWNER}, {_EXECUTOR}")
            retired = _append(
                writer, lock, identity, uuid4(), installed, "REVISION_RETIRE", "REVISION_0010",
                identity.database_oid, _FEATURE, _INSTALL_BYTES, _RETIRE_BYTES,
            )

        command.current(config)
        command.downgrade(config, "0007_strict_evidence")
        command.upgrade(config, "head")
        assert not supplied.closed and not supplied.in_transaction()
        with supplied.begin():
            lock = acquire_migration_lock(supplied)
            history = read_locked_migration_authority_history(supplied, lock, identity)
            assert [receipt.node for receipt in history] == ["P", "B", "F", "E", "I", "R"]
            assert history[-1].receipt_id == retired
            assert supplied.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == _BASELINE
