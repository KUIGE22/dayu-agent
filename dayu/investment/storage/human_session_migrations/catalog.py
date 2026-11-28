"""M3 新装与重复 init 的实际源体、角色、ACL、RLS 和不可变触发器读回。"""

import re

from sqlalchemy import Connection, text

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.schema import M3_SCHEMA_DDL
from dayu.investment.storage.human_session_migrations.platform_frontier import require_human_session_platform_frontier
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_OWNER = "dayu_published_brief_ack_owner"
_VERIFIER = "dayu_human_session_verifier"
_SCHEMA = "dayu_human_session_v1"
_TABLES = frozenset(("subject_mappings", "mapping_revocations", "sessions", "session_revocations", "decisions"))
_BODY = re.compile(r"CREATE FUNCTION dayu_human_session_v1\.([a-z_][a-z0-9_]*)\(.*?\bAS\s+\$fn\$(.*?)\$fn\$;", re.DOTALL)
_POLICY = "(tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)"
_ROLE = text("""SELECT rolcanlogin AND NOT(rolsuper OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    AND NOT EXISTS(SELECT FROM pg_auth_members WHERE r.oid IN(member,roleid))
    FROM pg_roles r WHERE rolname='dayu_human_session_verifier'""")
_OWNER_AUTHORITY = text("""SELECT NOT(rolcanlogin OR rolsuper OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    AND NOT EXISTS(SELECT FROM pg_auth_members WHERE r.oid IN(member,roleid))
    FROM pg_roles r WHERE rolname='dayu_published_brief_ack_owner'""")
_SCHEMA_AUTHORITY = text("""SELECT n.nspowner='dayu_published_brief_ack_owner'::regrole
    AND ARRAY(SELECT r.rolname::text||':'||a.privilege_type FROM aclexplode(n.nspacl) a
      LEFT JOIN pg_roles r ON r.oid=a.grantee ORDER BY 1)=ARRAY[
      'dayu_human_session_verifier:USAGE','dayu_platform_app:USAGE',
      'dayu_published_brief_ack_owner:CREATE','dayu_published_brief_ack_owner:USAGE']::text[]
    AND NOT EXISTS(SELECT FROM aclexplode(n.nspacl) a WHERE a.grantee=0 OR a.is_grantable)
    FROM pg_namespace n WHERE n.nspname='dayu_human_session_v1'""")
_METADATA_AUTHORITY = text("""SELECT c.relowner=(SELECT oid FROM pg_roles WHERE rolname=session_user AND rolsuper)
    AND NOT EXISTS(SELECT FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
      WHERE a.grantee<>c.relowner OR a.is_grantable)
    AND NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
    FROM pg_class c WHERE c.relnamespace='dayu_human_session_v1'::regnamespace
      AND c.relname='alembic_version' AND c.relkind='r'""")
_MIGRATION_HEADS = text("""SELECT
    ARRAY(SELECT version_num::text FROM dayu_human_session_v1.alembic_version ORDER BY version_num)
      =ARRAY['0009_human_sessions']::text[]
    AND ARRAY(SELECT version_num::text FROM public.alembic_version ORDER BY version_num)
      IN(ARRAY['0008_candidate_intake']::text[], ARRAY['0010_agent_run_outcomes']::text[])""")
_TABLE_AUTHORITY = text("""
 SELECT c.relname,c.relowner=(SELECT oid FROM pg_roles WHERE rolname=session_user AND rolsuper)
   AND c.relrowsecurity AND c.relforcerowsecurity
   AND ARRAY(SELECT a.privilege_type FROM aclexplode(c.relacl) a
     WHERE a.grantee='dayu_published_brief_ack_owner'::regrole ORDER BY 1)=ARRAY['INSERT','SELECT']::text[]
   AND NOT EXISTS(SELECT FROM aclexplode(c.relacl) a
     WHERE a.grantee NOT IN(c.relowner,'dayu_published_brief_ack_owner'::regrole) OR a.is_grantable)
   AND NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
   AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid)=1
   AND EXISTS(SELECT FROM pg_policy p WHERE p.polrelid=c.oid
     AND p.polroles=ARRAY['dayu_published_brief_ack_owner'::regrole::oid]
     AND p.polname='tenant_owner' AND p.polcmd='*' AND p.polpermissive
     AND pg_get_expr(p.polqual,p.polrelid)=:policy AND pg_get_expr(p.polwithcheck,p.polrelid)=:policy)
   AND (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)=2
   AND (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal AND t.tgenabled='A'
     AND t.tgfoid='dayu_human_session_v1.reject_change()'::regprocedure AND t.tgqual IS NULL AND t.tgnargs=0
     AND((t.tgname='deny_change' AND t.tgtype=27) OR(t.tgname='deny_truncate' AND t.tgtype=34)))=2 AS valid
 FROM pg_class c WHERE c.relnamespace='dayu_human_session_v1'::regnamespace AND c.relkind='r'
   AND c.relname<>'alembic_version'
""")
_ROUTINES = text("""
 SELECT p.proname,p.prosrc,p.prosecdef,p.provolatile,p.proparallel,p.proconfig,
   pg_get_userbyid(p.proowner) AS owner,
   ARRAY(SELECT coalesce(r.rolname::text,'PUBLIC') FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
     LEFT JOIN pg_roles r ON r.oid=a.grantee WHERE a.privilege_type='EXECUTE' ORDER BY 1) AS roles,
   EXISTS(SELECT FROM aclexplode(p.proacl) a WHERE a.is_grantable) AS grantable,
   (SELECT l.lanname FROM pg_language l WHERE l.oid=p.prolang) AS language
 FROM pg_proc p WHERE p.pronamespace='dayu_human_session_v1'::regnamespace
""")


def require_human_session_schema(connection: Connection, witness: MigrationLockWitness) -> None:
    """逐项读取实际目录；已有 Alembic head 不能替代当前权限和源体核验。

    Args:
        connection: 同一根迁移事务。
        witness: 该根事务已获取的原迁移锁；此读回入口不重复获取锁。
    Returns:
        无。
    Raises:
        PlatformMigrationAdmissionError: 新角色、表、私有迁移元数据、策略、触发器、源体或函数权限漂移。
        DBAPIError: 新对象缺失或目录读取失败。
    """
    assert_migration_lock(connection, witness)
    if connection.execute(_ROLE).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError("M3_VERIFIER_AUTHORITY_MISMATCH")
    if connection.execute(_OWNER_AUTHORITY).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError("M3_OWNER_AUTHORITY_MISMATCH")
    if connection.execute(_SCHEMA_AUTHORITY).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError("M3_SCHEMA_AUTHORITY_MISMATCH")
    if connection.execute(_METADATA_AUTHORITY).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError("M3_METADATA_AUTHORITY_MISMATCH")
    if connection.execute(_MIGRATION_HEADS).scalar_one() is not True:
        raise PlatformMigrationAdmissionError("M3_MIGRATION_HEAD_MISMATCH")
    require_human_session_platform_frontier(connection, witness)
    tables = connection.execute(_TABLE_AUTHORITY, {"policy": _POLICY}).all()
    if {row[0] for row in tables} != _TABLES or any(row[1] is not True for row in tables):
        raise PlatformMigrationAdmissionError("M3_TABLE_AUTHORITY_MISMATCH")
    expected = {matched[1]: matched[2] for matched in _BODY.finditer(M3_SCHEMA_DDL)}
    rows = connection.execute(_ROUTINES).mappings().all()
    if len(rows) != len(expected) or {row["proname"] for row in rows} != set(expected):
        raise PlatformMigrationAdmissionError("M3_ROUTINE_AUTHORITY_MISMATCH")
    for row in rows:
        name = row["proname"]
        grantees = [_OWNER]
        if name in ("register_session", "revoke_session"):
            grantees.append(_VERIFIER)
        elif name in ("record_decision", "read_decision"):
            grantees.append("dayu_platform_app")
        configs = ["search_path=pg_catalog"] if name == "reject_change" else ["search_path=pg_catalog", "row_security=on"]
        if (row["prosrc"] != expected[name] or row["owner"] != _OWNER
                or row["prosecdef"] is not (name not in ("reject_change", "provision_subject"))
                or (row["provolatile"], row["proparallel"], row["language"]) != ("v", "u", "plpgsql")
                or row["proconfig"] != configs or row["roles"] != sorted(grantees) or row["grantable"] is not False):
            raise PlatformMigrationAdmissionError("M3_ROUTINE_AUTHORITY_MISMATCH")
    assert_migration_lock(connection, witness)
