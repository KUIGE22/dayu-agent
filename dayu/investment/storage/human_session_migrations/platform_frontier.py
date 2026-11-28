"""M3 的原平台前沿准入：原0008，或经原 F0 协议完整核验的真实0010/I。"""

import json
import os
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import F0AlembicRequest, prepare_f0_alembic_operation
from dayu.investment.storage.migrations._f0_alembic_source import assert_f0_alembic_sources
from dayu.investment.storage.migrations._f0_baseline import assert_historical_migration_scripts
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_BASELINE_HEAD = "0008_candidate_intake"
_ALEMBIC_INI = Path(__file__).resolve().parents[4] / "alembic.ini"
_HISTORICAL_REQUIRED = "M3_PLATFORM_0008_REQUIRED"
_AUTHORITY_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"


def require_human_session_platform_frontier(connection: Connection, witness: MigrationLockWitness) -> str:
    """读取原版本与真实历史，在同一根锁内执行原 F0 只读当前端点准入。

    Args:
        connection: 已由 M3 bootstrap 准入的同一 PostgreSQL 根事务。
        witness: 绑定该物理连接、数据库及顶层事务的原迁移锁见证。
    Returns:
        原0008，或已经完整核验的真实0010；不改版本、目录或任何回执。
    Raises:
        PlatformMigrationAdmissionError: 原源码、头、anchor、历史、持久 attempt 或 I 实库目录不符。
        DBAPIError: 只读准入查询失败；调用方负责整体回滚。
    """
    assert_migration_lock(connection, witness)
    historical = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI)))
    assert_historical_migration_scripts(historical)
    if connection.exec_driver_sql("SELECT to_regclass('public.alembic_version')").scalar_one() is None:
        raise PlatformMigrationAdmissionError(_HISTORICAL_REQUIRED)
    heads = connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all()
    if heads not in ([_BASELINE_HEAD], [_F0_REVISION]):
        raise PlatformMigrationAdmissionError(_HISTORICAL_REQUIRED)
    head = heads[0]
    if not isinstance(head, str):
        raise PlatformMigrationAdmissionError(_HISTORICAL_REQUIRED)
    carrier_present = connection.exec_driver_sql("SELECT to_regclass('public.dayu_migration_authority_receipts_v1')").scalar_one()
    anchor_name = os.environ.get(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
    if head == _F0_REVISION or carrier_present is not None or anchor_name is not None:
        if not anchor_name:
            raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_ANCHOR_REQUIRED")
        anchor = Path(anchor_name)
        carrier = _read_anchor_identity(anchor)
        history = read_locked_migration_authority_history(connection, witness, carrier)
        if head == _F0_REVISION:
            if history[-1].node != "I":
                raise PlatformMigrationAdmissionError(_AUTHORITY_CONFLICT)
            candidate = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI), ini_section="shadow_f0"))
            sources = assert_f0_alembic_sources(candidate)
            operation = prepare_f0_alembic_operation(
                connection, witness, anchor, carrier, history, (head,), None, F0AlembicRequest(None, None), sources,
            )
            if operation is not None:
                raise PlatformMigrationAdmissionError(_AUTHORITY_CONFLICT)
        elif history[-1].node not in ("P", "R"):
            raise PlatformMigrationAdmissionError(_AUTHORITY_CONFLICT)
        elif history[-1].node == "R":
            retired: JsonValue = json.loads(history[-1].after_catalog)
            if not isinstance(retired, dict) or retired.get("resolved_target") != _BASELINE_HEAD:
                raise PlatformMigrationAdmissionError(_AUTHORITY_CONFLICT)
    assert_migration_lock(connection, witness)
    return head
