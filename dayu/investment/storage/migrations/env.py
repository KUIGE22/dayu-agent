"""Alembic 迁移运行环境。

职责：

- 接收调用方提供的空闲 psycopg 连接，或从
  ``DAYU_PLATFORM_POSTGRES_DSN`` 建立本次专用连接；
- 同一连接完成准入与迁移，在同一根事务持有全局排他锁；
  本入口不接管调用方连接，受管 engine 关闭 SQL 参数回显；
- 在任何 DDL 之前，以 bootstrap connection 查询 ``pg_roles`` 并要求
  ``current_user`` 的 ``rolsuper IS TRUE``；``CREATEROLE``、
  ``BYPASSRLS`` membership、object ownership 或同名预置 role 均不能
  替代；预检不通过立即抛 ``PlatformMigrationAdmissionError``，事务中
  零 schema/table/role/seed/grant side effect；
- 以 bootstrap-owned 默认 schema（``public``）承载 Alembic version
  table，避免 downgrade 删除自身 version truth；
- 不注册 ``sqlalchemy.engine`` logger，防止 SQL 参数/secret 回显。

本模块属于 SQL storage implementation 层，允许依赖 SQLAlchemy /
psycopg / Alembic 与 ``dayu.investment`` 纯层。
"""

from __future__ import annotations

import os
from collections.abc import Collection, Mapping
from json import loads
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from alembic.runtime.migration import MigrationContext, MigrationInfo
from alembic.util import CommandError
from psycopg import Connection as PsycopgConnection
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import ArgumentError

from dayu.investment.config import (
    DAYU_PLATFORM_POSTGRES_DSN_ENV,
    DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV,
)
from dayu.investment.storage.db import PlatformBase, PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import (
    _OPERATION,
    _RECONCILE,
    _RESULT,
    _TARGETS,
    prepare_f0_alembic_operation,
    read_f0_alembic_request,
    reconcile_f0_alembic_operation,
)
from dayu.investment.storage.migrations._f0_alembic_operation import (
    current_f0_alembic_operation,
    f0_alembic_operation,
)
from dayu.investment.storage.migrations._f0_alembic_source import (
    _PROFILE,
    assert_f0_alembic_environment,
    assert_f0_alembic_sources,
)
from dayu.investment.storage.migrations._f0_baseline import assert_historical_migration_scripts
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_migration_attempt import _LOWER_RETAINED
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _RETAINED
from dayu.investment.storage.migrations._migration_authority_history import _HISTORICAL_TARGETS
from dayu.investment.storage.migrations._migration_authority_provision import (
    _read_anchor_identity,
    read_migration_authority_anchor_history,
)
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness,
    acquire_migration_lock,
    assert_migration_lock,
    require_idle_migration_connection,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = PlatformBase.metadata


def _load_bootstrap_dsn() -> str:
    """读取并校验 bootstrap DSN 环境变量。

    Args:
        无。

    Returns:
        bootstrap DSN 字符串。

    Raises:
        PlatformMigrationAdmissionError: 环境变量缺失或值为空时抛出，
            消息只报告环境变量名，不回显任何 credential。
    """

    dsn = os.environ.get(DAYU_PLATFORM_POSTGRES_DSN_ENV, "").strip()
    if not dsn:
        raise PlatformMigrationAdmissionError(
            f"缺少环境变量 {DAYU_PLATFORM_POSTGRES_DSN_ENV}，无法执行平台迁移"
        )
    return dsn


def _admission_preflight(connection: Connection) -> PsycopgConnection:
    """以 bootstrap connection 完成 superuser admission 预检。

    在构造 metadata 之后、执行任何 DDL 之前调用：查询 ``pg_roles``，
    要求 ``current_user`` 的 ``rolsuper IS TRUE``。``CREATEROLE`` /
    ``BYPASSRLS`` membership / object ownership 均不能替代，同名预置
    role 也不构成通过条件。

    Args:
        connection: 将执行迁移的同一空闲连接。

    Returns:
        已完成准入的物理 psycopg 连接。

    Raises:
        PlatformMigrationAdmissionError: 当前连接角色不是 superuser
            时抛出；消息不包含 DSN 或 credential。
    """

    driver = require_idle_migration_connection(connection)
    with connection.begin() as preflight:
        row = connection.execute(text("""
            SELECT rolsuper AND current_user = session_user
            FROM pg_catalog.pg_roles WHERE rolname = current_user
        """)).fetchone()
        preflight.rollback()
    if row is None or row[0] is not True:
        raise PlatformMigrationAdmissionError(
            "平台迁移要求 bootstrap 连接使用 PostgreSQL SUPERUSER，"
            "拒绝在非 superuser 下执行任何 DDL"
        )
    return driver


def run_migrations_offline() -> None:
    """离线迁移模式入口（不支持）。

    ``dayu_platform`` 迁移依赖真实 bootstrap 连接完成 superuser
    admission 预检与 transactional DDL，因此拒绝 ``--sql`` 离线模式。

    Args:
        无。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 恒抛，说明本迁移不支持离线模式。
    """

    raise PlatformMigrationAdmissionError(
        "dayu_platform 迁移要求真实 bootstrap 连接执行 superuser admission，"
        "不支持 --sql 离线模式"
    )


def _after_version_apply(
    ctx: MigrationContext, step: MigrationInfo, heads: Collection[str], run_args: Mapping[str, str],
) -> None:
    """只有显式候选操作使用版本 CAS 后的同根回执回调。"""
    operation = current_f0_alembic_operation(ctx.connection)
    if operation is not None:
        if run_args:
            raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_IDENTITY_CONFLICT")
        operation.after_version_apply(ctx=ctx, step=step, heads=heads)


def _run_candidate(connection: Connection, lock: MigrationLockWitness, migration: MigrationContext) -> str | None:
    """运行显式候选 profile 的迁移、确认恢复或实际目录查询。"""
    assert_f0_alembic_environment(globals())
    sources = assert_f0_alembic_sources(migration.script)
    anchor_path = os.environ.get(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
    if not anchor_path:
        raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_ANCHOR_REQUIRED")
    anchor = Path(anchor_path)
    attributes = {key: config.attributes[key] for key in (_OPERATION, _RECONCILE) if key in config.attributes}
    request = read_f0_alembic_request(attributes, context.get_x_argument(as_dictionary=False))
    target = None
    if "destination_rev" in migration.opts:
        requested = migration.opts["destination_rev"]
        if type(requested) is not str or (requested != "head" and requested not in _TARGETS):
            raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
        resolved = context.get_revision_argument()
        if type(resolved) is not str or resolved not in _TARGETS:
            raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
        target = resolved
    elif migration.opts.get("dont_mutate") is not True:
        raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
    if request.reconciliation is not None:
        return reconcile_f0_alembic_operation(connection, lock, anchor, target, request.reconciliation, sources)
    carrier = _read_anchor_identity(anchor)
    history = read_locked_migration_authority_history(connection, lock, carrier)
    operation = prepare_f0_alembic_operation(
        connection, lock, anchor, carrier, history, migration.get_current_heads(), target, request, sources,
    )
    if operation is None:
        context.run_migrations()
        return None
    with f0_alembic_operation(operation):
        operation.prepare_start()
        context.run_migrations()
        operation.require_finished()
    return None


def _run_historical(connection: Connection, lock: MigrationLockWitness, migration: MigrationContext) -> None:
    """核对原八份版本及历史前沿，在已持全局锁的事务内执行。"""
    if any(name in config.attributes for name in (_OPERATION, _RECONCILE)) or any(
        argument.partition("=")[0] in {_OPERATION, _RECONCILE}
        for argument in context.get_x_argument(as_dictionary=False)
    ):
        raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
    assert_historical_migration_scripts(migration.script)
    if "destination_rev" in migration.opts:
        requested = migration.opts["destination_rev"]
        if type(requested) is not str or (requested != "head" and requested not in _HISTORICAL_TARGETS):
            raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
        try:
            target = context.get_revision_argument()
        except CommandError:
            raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH") from None
        if target is not None and (type(target) is not str or target not in _HISTORICAL_TARGETS):
            raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
    heads = migration.get_current_heads()
    if len(heads) > 1 or (heads and (heads[0] == "base" or heads[0] not in _HISTORICAL_TARGETS)):
        raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
    anchor_path = os.environ.get(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
    carrier_exists = connection.exec_driver_sql(
        "SELECT pg_catalog.to_regclass('public.dayu_migration_authority_receipts_v1') IS NOT NULL"
    ).scalar_one()
    if carrier_exists or anchor_path is not None:
        if not anchor_path:
            raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_ANCHOR_REQUIRED")
        history = read_migration_authority_anchor_history(connection, lock, Path(anchor_path))
        terminal = history[-1]
        if terminal.node not in {"P", "R"}:
            raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_IDENTITY_CONFLICT")
        if terminal.node == "R":
            catalog = loads(terminal.after_catalog)
            retired_target = catalog.get("resolved_target") if isinstance(catalog, dict) else None
            if retired_target != _PREDECESSOR and (
                retired_target not in {_RETAINED, _LOWER_RETAINED} or heads != (retired_target,)
                or "destination_rev" in migration.opts or migration.opts.get("dont_mutate") is not True
            ):
                raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_IDENTITY_CONFLICT")
    context.run_migrations()


def _run_migrations_on_connection(connection: Connection) -> None:
    """在给定连接上运行迁移。

    Args:
        connection: 将执行准入及迁移的同一 bootstrap 连接。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 连接、迁移角色或锁身份不符。
        DBAPIError: Alembic 或 PostgreSQL 失败时传播并回滚。
    """

    driver = _admission_preflight(connection)
    context.configure(
        connection=connection,
        transaction_per_migration=False,
        version_table_schema="public",
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        on_version_apply=_after_version_apply,
    )
    result = None
    with context.begin_transaction():
        if connection.invalidated or connection.connection.driver_connection is not driver:
            raise PlatformMigrationAdmissionError("MIGRATION_LOCK_IDENTITY_INVALID")
        lock = acquire_migration_lock(connection)
        migration_context = context.get_context()
        # 早期迁移的手写 SQL 也读取此表，其中部分使用无 schema 限定的名称。
        if connection.exec_driver_sql("""
            SELECT 'public' = ANY(pg_catalog.current_schemas(true))
               AND pg_catalog.to_regclass('alembic_version')
                   IS NOT DISTINCT FROM pg_catalog.to_regclass('public.alembic_version')
               AND NOT EXISTS (
                   SELECT 1 FROM pg_catalog.pg_class AS version
                   WHERE version.oid = pg_catalog.to_regclass('public.alembic_version')
                     AND (version.relkind <> 'r' OR version.relpersistence <> 'p'
                          OR EXISTS (SELECT 1 FROM pg_catalog.pg_inherits AS i
                                     WHERE version.oid IN (i.inhrelid, i.inhparent)))
               )
        """).scalar_one() is not True:
            raise PlatformMigrationAdmissionError("MIGRATION_DAG_ORACLE_MISMATCH")
        if config.config_ini_section == _PROFILE:
            result = _run_candidate(connection, lock, migration_context)
        else:
            _run_historical(connection, lock, migration_context)
        assert_migration_lock(connection, lock)
    if result is not None:
        config.print_stdout(result)
        config.attributes[_RESULT] = result


def run_migrations_online() -> None:
    """在线迁移模式入口。

    复用调用方空闲连接或建立受控连接，随后进行准入和单事务迁移。

    Args:
        无。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: DSN 缺失或 admission 预检不
            通过时抛出。
    """

    if "connection" in config.attributes:
        supplied = config.attributes["connection"]
        if not isinstance(supplied, Connection):
            raise PlatformMigrationAdmissionError("MIGRATION_DRIVER_UNSUPPORTED")
        _run_migrations_on_connection(supplied)
        return

    try:
        url = make_url(_load_bootstrap_dsn())
    except (ArgumentError, ValueError):
        raise PlatformMigrationAdmissionError("MIGRATION_DRIVER_UNSUPPORTED") from None
    if url.drivername != "postgresql+psycopg":
        raise PlatformMigrationAdmissionError("MIGRATION_DRIVER_UNSUPPORTED")

    engine = create_engine(url, echo=False, hide_parameters=True)
    try:
        with engine.connect() as connection:
            _run_migrations_on_connection(connection)
    finally:
        engine.dispose()


config.attributes.pop(_RESULT, None)
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
