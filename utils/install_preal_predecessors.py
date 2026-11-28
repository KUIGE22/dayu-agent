"""安装批次一的固定 SQL；此集合缺少起库前驱，不能作为完整部署入口。

phase 的 P1 取自实际引用方 q11_q12_q14，不能用其他同名子集替换。
V6 的前六步保留源码中的临时 PUBLIC EXECUTE，直到 007 收紧；所有步骤
必须留在同一根事务，任何失败均回滚根事务，禁止提交半成品。
"""

from hashlib import sha256
from pathlib import Path

from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock

_ASSETS = Path(__file__).resolve().parents[1] / "docs/reviews/g3-profile-mutual-recognition-20261123/preal-predecessors-batch1"
_PINS = (
    ("001_schema.sql", "fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8"),
    ("002_codecs.sql", "5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b"),
    ("003_auth.sql", "85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa"),
    ("004_requests.sql", "dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671"),
    ("005_execution.sql", "bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b"),
    ("006_finalizer.sql", "38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36"),
    ("007_grants.sql", "5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963"),
    ("p1.sql", "1d20303a7261be1eb4ca7178864311b117b562b1fe68ddcd9bb6bdfb88d843d1"),
    ("phase.sql", "867bef14f122d5f0b4a64c3ae5c164c4012e31c53a7f0ec70709a1b0695e7975"),
)
_OWNER = "dayu_platform_function_owner"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_SHADOW_SCHEMA = "dayu_shadow_execution"
_GRANTS_STEP = "007_grants.sql"
_P1_STEP = "p1.sql"
_PHASE_STEP = "phase.sql"
_FUNCTION_STEPS = (
    ("_immutable_request_v1",),
    ("_request_payload_v1", "_source_refs_sha256_v1", "_request_lock_key_v1", "_assert_application_v1", "_bearer_hash_v1"),
    ("_request_hash_v1", "_authorize_enqueue_bearer_v1", "_authorize_request_actor_v1"),
    ("lookup_request_v1", "issue_request_v1"),
    ("execute_request_v1", "_validate_commit_v1"),
    ("_finalize_effect_v1",),
)
_APP_FUNCTIONS = frozenset(("lookup_request_v1", "issue_request_v1", "execute_request_v1"))
_PHASE_FUNCTIONS = ("guard_q011_parent_phase_v1", "guard_q012_parent_phase_v1", "guard_q014_parent_phase_v1")
_P1_TABLES = (
    "quant_evidence_bundles", "quant_policy_snapshots", "quant_experiments", "quant_experiment_arms",
    "quant_experiment_units", "quant_decision_batches", "quant_decision_slots",
)
_FUNCTION_ACL = text("""
    SELECT p.proname::text, pg_catalog.pg_get_userbyid(p.proowner),
           ARRAY(SELECT (COALESCE(r.rolname::text, 'PUBLIC') || ':' || a.privilege_type || ':' || a.is_grantable::text)
                        COLLATE pg_catalog."C"
                 FROM pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f',p.proowner))) a
                 LEFT JOIN pg_catalog.pg_roles r ON r.oid=a.grantee ORDER BY 1)
    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname=:schema AND p.proname::text=ANY(CAST(:names AS text[]))
""")
_TABLE_ACL = text("""
    SELECT c.relname::text, pg_catalog.pg_get_userbyid(c.relowner),
           c.relrowsecurity AND c.relforcerowsecurity,
           ARRAY(SELECT (COALESCE(r.rolname::text, 'PUBLIC') || ':' || a.privilege_type || ':' || a.is_grantable::text)
                        COLLATE pg_catalog."C"
                 FROM pg_catalog.aclexplode(COALESCE(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
                 LEFT JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
                 WHERE a.grantee<>c.relowner ORDER BY 1)
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname=:schema AND c.relname::text=ANY(CAST(:names AS text[])) AND c.relkind='r'
""")


class PrealPredecessorInstallError(RuntimeError):
    """批次一资产、目标身份、事务或授权校验失败。"""


def _read_scripts() -> tuple[str, ...]:
    """读取并预验全部资产。

    参数：无。返回：按固定顺序解码的 SQL。异常：文件读取、编码错误或摘要失配。
    """
    scripts: list[str] = []
    for name, digest in _PINS:
        raw = (_ASSETS / name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise PrealPredecessorInstallError(f"SQL digest mismatch: {name}")
        scripts.append(raw.decode("utf-8"))
    return tuple(scripts)


def _require_root_transaction(conn: Connection) -> None:
    """检查调用方根事务和非自动提交连接。

    参数：SQLAlchemy 连接。返回：无。异常：事务或驱动不符时抛安装异常。
    """
    if (conn.closed or conn.invalidated or conn.dialect.name != "postgresql"
            or not conn.in_transaction() or conn.in_nested_transaction()):
        raise PrealPredecessorInstallError("requires a PostgreSQL root transaction")
    driver = conn.connection.driver_connection
    if not isinstance(driver, PsycopgConnection) or driver.autocommit:
        raise PrealPredecessorInstallError("requires a non-autocommit psycopg connection")


def _require_target(conn: Connection, database: str, system_identifier: int, database_oid: int) -> None:
    """在 DDL 前核对三个目标身份和 PG 版本。

    参数：连接、预期库名、系统标识和库 OID。返回：无。异常：失配或查询失败。
    """
    row = conn.exec_driver_sql("""
        SELECT pg_catalog.current_database(), c.system_identifier, d.oid::bigint,
               pg_catalog.current_setting('server_version_num')
        FROM pg_catalog.pg_control_system() c JOIN pg_catalog.pg_database d
          ON d.datname=pg_catalog.current_database()
    """).one()
    if not database or tuple(row) != (database, system_identifier, database_oid, "160014"):
        raise PrealPredecessorInstallError("target database/system identifier/OID/version mismatch")


def _assert_functions(
    conn: Connection, schema: str, expected: dict[str, tuple[str, list[str]]],
) -> None:
    """核对固定函数集合的 owner 及完整有效 ACL。

    参数：连接、schema 和按函数名给出的期望。返回：无。异常：缺件、重载或 ACL 失配。
    """
    rows = conn.execute(_FUNCTION_ACL, {"schema": schema, "names": list(expected)}).all()
    actual = {name: (owner, grants) for name, owner, grants in rows}
    if len(rows) != len(expected) or actual != expected:
        raise PrealPredecessorInstallError(f"function ACL mismatch: {schema}")


def _assert_step_acl(conn: Connection, step: int) -> None:
    """按 SQL 原有安装阶段读回权限，不提前追加授权。

    参数：连接与从零开始的步骤序号。返回：无。异常：对象缺失或 ACL/RLS 失配。
    """
    name = _PINS[step][0]
    sealed = step >= next(i for i, pin in enumerate(_PINS) if pin[0] == _GRANTS_STEP)
    installer = conn.exec_driver_sql("SELECT current_user").scalar_one()
    expected: dict[str, tuple[str, list[str]]] = {}
    for names in _FUNCTION_STEPS[:step + 1]:
        for function in names:
            owner = _OWNER if sealed or function == "_immutable_request_v1" else installer
            grants = [f"{owner}:EXECUTE:false"]
            if not sealed:
                grants.append("PUBLIC:EXECUTE:false")
            elif function in _APP_FUNCTIONS:
                grants.append(f"{_APP}:EXECUTE:false")
            expected[function] = (owner, sorted(grants))
    _assert_functions(conn, _SHADOW_SCHEMA, expected)
    request_acl = conn.execute(_TABLE_ACL, {"schema": _SHADOW_SCHEMA, "names": ["shadow_execution_requests"]}).all()
    if [tuple(row) for row in request_acl] != [("shadow_execution_requests", _OWNER, True, [])]:
        raise PrealPredecessorInstallError("request table ACL/RLS mismatch")
    if name in (_P1_STEP, _PHASE_STEP):
        rows = conn.execute(_TABLE_ACL, {"schema": "dayu_platform", "names": list(_P1_TABLES)}).all()
        expected_grants = sorted((f"{_APP}:SELECT:false", f"{_AUDIT}:SELECT:false"))
        if len(rows) != len(_P1_TABLES) or any(
            (owner, rls, grants) != (installer, True, expected_grants) for _, owner, rls, grants in rows
        ):
            raise PrealPredecessorInstallError("phase P1 table ACL/RLS mismatch")
    if name == _PHASE_STEP:
        _assert_functions(conn, "dayu_platform", {
            function: (_OWNER, [f"{_OWNER}:EXECUTE:false"]) for function in _PHASE_FUNCTIONS
        })


def install_preal_predecessors(
    conn: Connection, *, expected_database: str, expected_system_identifier: int, expected_database_oid: int,
) -> tuple[tuple[str, str], ...]:
    """在调用方单一根事务内安装九份固定资产，失败时回滚整个根事务。

    参数：非自动提交的 psycopg SQLAlchemy 连接及独立采集的预期库名、系统标识、库 OID。
    返回：按执行顺序排列的文件名与 SHA-256；成功时由调用方提交。
    异常：文件/摘要、目标、事务、ACL 或 DDL 失败；任一安装失败均撤销调用方根事务。
    本批次不含完整 bootstrap，不能单独在空库安装，也不代表七批前驱或 P-REAL 已验收。
    """
    _require_root_transaction(conn)
    try:
        _require_target(conn, expected_database, expected_system_identifier, expected_database_oid)
        scripts = _read_scripts()
        witness = acquire_migration_lock(conn)
        for step, script in enumerate(scripts):
            try:
                conn.exec_driver_sql(script, execution_options={"no_parameters": True})
                _assert_step_acl(conn, step)
            except SQLAlchemyError as exc:
                raise PrealPredecessorInstallError(f"installation failed at {_PINS[step][0]}") from exc
        assert_migration_lock(conn, witness)
    except BaseException:
        # Python 校验异常也必须撤销 DDL；不能依赖调用方仍会传播异常。
        conn.rollback()
        raise
    return _PINS
