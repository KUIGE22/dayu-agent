"""M3 运行期只读准入：真实登录、同一物理数据库与既有最小权限，不安装或修复对象。"""

from hashlib import sha256
from datetime import datetime
import re
from time import monotonic, sleep

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.storage.human_session_migrations.schema import M3_SCHEMA_DDL
from dayu.investment.domain.human_session import VerifiedHumanSessionV1
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError
from dayu.investment.storage.postgres_human_sessions import PostgresHumanSessionVerifierRepository

_MAX_CLOCK_AHEAD_SECONDS = 0.25
_MAX_CLOCK_CONFIRMATION_SECONDS = 0.5
_CLOCK_POLL_SECONDS = 0.01
_CLOCK = text("SELECT clock_timestamp()")

_BODY = re.compile(r"CREATE FUNCTION dayu_human_session_v1\.([a-z_][a-z0-9_]*)\(.*?\bAS\s+\$fn\$(.*?)\$fn\$;", re.DOTALL)
_IDENTITY = text("""SELECT current_database(),d.oid,inet_server_addr()::text,inet_server_port(),pg_postmaster_start_time()
    FROM pg_database d WHERE d.datname=current_database()""")
_APP = text("""SELECT NOT(rolsuper OR rolbypassrls) AND pg_has_role(session_user,'dayu_platform_app','MEMBER')
    FROM pg_roles WHERE rolname=session_user""")
_VERIFIER = text("""SELECT session_user='dayu_human_session_verifier' AND current_user=session_user
    AND current_setting('role')='none' AND rolcanlogin
    AND NOT(rolsuper OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    AND NOT EXISTS(SELECT FROM pg_auth_members WHERE r.oid IN(member,roleid))
    FROM pg_roles r WHERE rolname=session_user""")
_TABLES = text("""SELECT count(*)=5 AND bool_and(c.relrowsecurity AND c.relforcerowsecurity AND r.rolsuper
    AND NOT EXISTS(SELECT FROM aclexplode(c.relacl) a
      WHERE a.grantee NOT IN(c.relowner,'dayu_published_brief_ack_owner'::regrole) OR a.is_grantable)
    AND ARRAY(SELECT a.privilege_type FROM aclexplode(c.relacl) a
      WHERE a.grantee='dayu_published_brief_ack_owner'::regrole ORDER BY 1)=ARRAY['INSERT','SELECT']::text[]
    AND NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
    AND (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal
      AND t.tgenabled='A' AND t.tgfoid='dayu_human_session_v1.reject_change()'::regprocedure
      AND ((t.tgname='deny_change' AND t.tgtype=27) OR(t.tgname='deny_truncate' AND t.tgtype=34)))=2
    AND NOT has_table_privilege('dayu_platform_app',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
    AND NOT has_any_column_privilege('dayu_platform_app',c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
    AND NOT has_table_privilege('dayu_human_session_verifier',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
    AND NOT has_any_column_privilege('dayu_human_session_verifier',c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
    FROM pg_class c JOIN pg_roles r ON r.oid=c.relowner
    WHERE c.relnamespace='dayu_human_session_v1'::regnamespace AND c.relkind='r'
      AND c.relname<>'alembic_version'""")
_METADATA_AUTHORITY = text("""SELECT r.rolsuper
    AND NOT EXISTS(SELECT FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
      WHERE a.grantee<>c.relowner OR a.is_grantable)
    AND NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
    FROM pg_class c JOIN pg_roles r ON r.oid=c.relowner
    WHERE c.relnamespace='dayu_human_session_v1'::regnamespace
      AND c.relname='alembic_version' AND c.relkind='r'""")
_OWNER = text("""SELECT NOT(rolcanlogin OR rolsuper OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    AND NOT EXISTS(SELECT FROM pg_auth_members WHERE r.oid IN(member,roleid))
    FROM pg_roles r WHERE rolname='dayu_published_brief_ack_owner'""")
_ROUTINES = text("""SELECT p.proname,p.prosrc,p.prosecdef,pg_get_userbyid(p.proowner),p.proconfig,
    ARRAY(SELECT coalesce(r.rolname::text,'PUBLIC') FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
      LEFT JOIN pg_roles r ON r.oid=a.grantee WHERE a.privilege_type='EXECUTE' ORDER BY 1),
    EXISTS(SELECT FROM aclexplode(p.proacl) a WHERE a.is_grantable)
    FROM pg_proc p WHERE p.pronamespace='dayu_human_session_v1'::regnamespace""")


class HumanSessionRuntimeAdmissionError(RuntimeError):
    """当前 M3 登录、对象、权限或物理数据库身份不符，不携带连接信息。"""


class PostgresClockConfirmedHumanSessionVerifierRepository(PostgresHumanSessionVerifierRepository):
    """在原样登记前确认后端时钟已到达 verified_at；不是未来时间宽限或时间字段重写。"""

    def register(self, verified: VerifiedHumanSessionV1) -> VerifiedHumanSessionV1:
        """先只读确认时钟，再执行原不可变登记与提交确认。

        Args:
            verified: authority 实际返回的原事实，任何字段均保持不变。
        Returns:
            已持久化的原事实，仅在后端时刻不早于原验证时刻后登记。
        Raises:
            HumanSessionRepositoryError: 时差过大、时钟不可确认、原权限或登记失败。
        """
        verified.__post_init__()
        deadline = monotonic() + _MAX_CLOCK_CONFIRMATION_SECONDS
        try:
            with self._verifier.connect() as connection:
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                while True:
                    observed = connection.execute(_CLOCK).scalar_one()
                    if type(observed) is not datetime or observed.utcoffset() is None:
                        raise ValueError
                    ahead = (verified.verified_at - observed).total_seconds()
                    if ahead <= 0:
                        break
                    if ahead > _MAX_CLOCK_AHEAD_SECONDS or monotonic() >= deadline:
                        raise ValueError
                    sleep(min(ahead, _CLOCK_POLL_SECONDS))
        except (ValueError, SQLAlchemyError, OSError):
            raise HumanSessionRepositoryError("M3_VERIFIER_CLOCK_NOT_CONFIRMED") from None
        return super().register(verified)


def _require_runtime_schema(connection: Connection) -> None:
    """核对现存源体与闭合权限；只查询私有迁移表的目录，不读取其数据。

    Args:
        connection: 只读 app 连接。
    Returns:
        无。
    Raises:
        HumanSessionRuntimeAdmissionError: 表、迁移元数据目录、owner 或函数权限漂移。
        DBAPIError: 对象缺失或目录读取失败。
    """
    if connection.execute(_TABLES).scalar_one() is not True:
        raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_TABLE_AUTHORITY_INVALID")
    if connection.execute(_METADATA_AUTHORITY).scalar_one_or_none() is not True:
        raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_METADATA_AUTHORITY_INVALID")
    if connection.execute(_OWNER).scalar_one_or_none() is not True:
        raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_OWNER_AUTHORITY_INVALID")
    expected = {matched[1]: sha256(matched[2].encode()).digest() for matched in _BODY.finditer(M3_SCHEMA_DDL)}
    rows = connection.execute(_ROUTINES).all()
    if len(rows) != len(expected) or {row[0] for row in rows} != set(expected):
        raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_ROUTINE_AUTHORITY_INVALID")
    for name, body, security_definer, owner, configuration, roles, grantable in rows:
        allowed = ["dayu_published_brief_ack_owner"]
        if name in ("record_decision", "read_decision"):
            allowed.append("dayu_platform_app")
        if name in ("register_session", "revoke_session"):
            allowed.append("dayu_human_session_verifier")
        configs = ["search_path=pg_catalog"] if name == "reject_change" else ["search_path=pg_catalog", "row_security=on"]
        if (type(body) is not str or sha256(body.encode()).digest() != expected[name]
                or owner != "dayu_published_brief_ack_owner"
                or security_definer is not (name not in ("reject_change", "provision_subject"))
                or configuration != configs or roles != sorted(allowed) or grantable is not False):
            raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_ROUTINE_AUTHORITY_INVALID")


def probe_human_session_runtime(application: Engine, verifier: Engine) -> None:
    """以各自真实只读连接验证登录、当前对象和同一实际数据库，不授予任何权限。

    Args:
        application: 原 app 登录，不能是 bootstrap 或 verifier。
        verifier: 精确独立 verifier 登录，不能通过 SET ROLE 冒充。
    Returns:
        无。
    Raises:
        HumanSessionRuntimeAdmissionError: 身份、当前权限、源体或物理数据库不同。
        DBAPIError: 对象未安装或连接不可用。
    """
    with application.connect() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        if connection.execute(_APP).scalar_one_or_none() is not True:
            raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_APP_LOGIN_INVALID")
        connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
        original = connection.execute(_IDENTITY).one()
        _require_runtime_schema(connection)
    with verifier.connect() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        if connection.execute(_VERIFIER).scalar_one_or_none() is not True:
            raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_VERIFIER_LOGIN_INVALID")
        if connection.execute(_IDENTITY).one() != original:
            raise HumanSessionRuntimeAdmissionError("M3_RUNTIME_DATABASE_IDENTITY_MISMATCH")
