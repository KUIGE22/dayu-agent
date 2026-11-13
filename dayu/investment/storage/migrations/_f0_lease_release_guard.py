"""F0 U1G 的原租约释放守卫替换，供完整候选迁移的根事务调用。"""

from hashlib import sha256

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "F0 lease release guard catalog drift"
_ORIGINAL_BODY_SHA256 = "7752ed7ab4c81c86e5a89471545702f61456961e72763ee00fd2975b60c91a45"
_SUCCESSOR_BODY_SHA256 = "1efec3f9fabdf61ef7be2df3d91426a48e1e16158459f7c1d9866ceb081e7ec3"

# P10A leaseReleaseGuardAmendment.exactReplacementSQL，SHA-256 9cbd2a39…bc5。
_REPLACE = """CREATE OR REPLACE FUNCTION dayu_platform.job_leases_single_release()
RETURNS trigger AS $$
BEGIN
    IF OLD.released_at IS NOT NULL THEN
        RAISE EXCEPTION 'job lease already released';
    END IF;
    IF NEW.released_at IS NOT NULL THEN
        IF NEW.release_reason IS NULL OR NEW.released_at < OLD.acquired_at THEN
            RAISE EXCEPTION 'job lease release fields invalid';
        END IF;
    ELSIF NEW.release_reason IS NOT NULL THEN
        RAISE EXCEPTION 'job lease release fields must be paired';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

_ADMISSION = """
SELECT pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
   AND session_user = current_user
   AND (SELECT r.rolsuper FROM pg_catalog.pg_roles AS r WHERE r.rolname = current_user)
   AND (SELECT count(*)=1 AND bool_and(version_num='0008_candidate_intake') FROM public.alembic_version)
"""

_GUARD_CATALOG = """
SELECT p.prosrc, p.oid, t.oid, c.oid, p.proowner, p.prolang, p.prorettype,
       p.procost, p.prorows, p.proacl::text,
       c.relowner=n.nspowner AND c.relowner=p.proowner
       AND p.proowner=(SELECT r.oid FROM pg_catalog.pg_roles AS r WHERE r.rolname=current_user)
       AND p.prokind='f' AND p.pronargs=0 AND p.pronargdefaults=0
       AND p.provariadic=0::oid AND p.prosupport=0::oid
       AND p.proallargtypes IS NULL AND p.proargmodes IS NULL AND p.proargnames IS NULL
       AND p.proargdefaults IS NULL AND p.protrftypes IS NULL AND p.prosqlbody IS NULL
       AND p.prorettype='pg_catalog.trigger'::regtype AND lang.lanname='plpgsql'
       AND NOT (p.prosecdef OR p.proleakproof OR p.proisstrict OR p.proretset)
       AND p.provolatile='v' AND p.proparallel='u' AND p.proconfig IS NULL
       AND p.probin IS NULL AND p.procost=100 AND p.prorows=0 AND p.proacl IS NULL
       AND c.relkind='r' AND c.relpersistence='p' AND NOT c.relispartition
       AND t.tgtype=19 AND t.tgenabled='O' AND NOT t.tgisinternal
       AND t.tgparentid=0::oid AND t.tgconstraint=0::oid AND t.tgconstrrelid=0::oid
       AND t.tgconstrindid=0::oid AND NOT (t.tgdeferrable OR t.tginitdeferred)
       AND t.tgnargs=0 AND t.tgargs=pg_catalog.decode('', 'hex') AND t.tgattr::text=''
       AND t.tgqual IS NULL AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
       AND (SELECT count(*) FROM pg_catalog.pg_trigger AS attached WHERE attached.tgfoid=p.oid)=1
FROM pg_catalog.pg_proc AS p
JOIN pg_catalog.pg_namespace AS n ON n.oid=p.pronamespace
JOIN pg_catalog.pg_language AS lang ON lang.oid=p.prolang
JOIN pg_catalog.pg_trigger AS t ON t.tgfoid=p.oid
JOIN pg_catalog.pg_class AS c ON c.oid=t.tgrelid AND c.relnamespace=n.oid
WHERE n.nspname='dayu_platform' AND p.proname='job_leases_single_release'
  AND c.relname='job_leases' AND t.tgname='job_leases_single_release_trigger'
"""


def _guard_identity(connection: Connection, body_sha256: str) -> tuple[int, ...]:
    """读取原函数和原触发器，核对属性闭集及完整函数体摘要。

    Args:
        connection: 已持有前驱锁的迁移连接。
        body_sha256: 指定阶段函数体的冻结 SHA-256。

    Returns:
        必须保持稳定的函数、触发器、表、所有者、语言和返回类型 OID。

    Raises:
        PlatformMigrationAdmissionError: 目录定义或函数体不匹配。
        DBAPIError: PostgreSQL 查询失败。
    """
    rows = connection.exec_driver_sql(_GUARD_CATALOG).fetchmany(2)
    if len(rows) != 1 or rows[0][10] is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    body: str = rows[0][0]
    if type(body) is not str or sha256(body.encode()).hexdigest() != body_sha256:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    identities: tuple[int, ...] = tuple(rows[0][1:7])
    if any(type(oid) is not int or oid <= 0 for oid in identities):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return identities


def install_f0_lease_release_guard(connection: Connection, lock: MigrationLockWitness) -> None:
    """在原前驱检查后替换释放守卫，保留函数和触发器的目录身份。

    Args:
        connection: 已通过完整前驱目录检查的迁移根事务连接。
        lock: 调用方在同一连接取得的全局事务锁见证。

    Returns:
        无。外层事务负责整体提交或回滚。

    Raises:
        PlatformMigrationAdmissionError: 锁、前驱或守卫定义不匹配。
        DBAPIError: PostgreSQL 操作失败，调用方须回滚。
    """
    assert_migration_lock(connection, lock)
    if connection.exec_driver_sql(_ADMISSION).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_f0_predecessor_lineage(connection)
    original = _guard_identity(connection, _ORIGINAL_BODY_SHA256)
    connection.exec_driver_sql(_REPLACE)
    if _guard_identity(connection, _SUCCESSOR_BODY_SHA256) != original:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
