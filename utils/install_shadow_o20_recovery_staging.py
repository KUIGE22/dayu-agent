"""在指定 PostgreSQL 事务中安装 Q32 候选；O20 profile 安装由产品仓储模块负责。"""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Connection, text

from dayu.investment.storage._o20_recovery_reader import O20RecoveryProfileV1
from dayu.investment.storage.o20_profile_schema import (
    ShadowO20RecoveryInstallError, read_pinned_sql_scripts, require_matching_preal_database, require_o20_profile_schema,
)
from dayu.investment.storage._provider_lifecycle_receipts import _INSERT_COLUMNS
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from dayu.services.internal.o20_f_ipc_codec import BusinessParentV1

_PREAL_ASSETS = Path(__file__).resolve().parents[1] / "docs/reviews/g3-profile-mutual-recognition-20261123/preal-install"
_Q32_PINS = (
    ("q32-source-lock-candidate.sql", "eaaa07da495d0ec88e741bcb24756bc40373f1e22b7dcd8db57ce3d404c268e8"),
    ("q32-restricted-write-candidate.sql", "2d36c3918324459f770ddcde4edc13a977076d11d97b9324b5e81dba1be3f244"),
)
_Q32_SCHEMA = "dayu_q32_source_candidate"
_Q32_OWNER = "dayu_platform_function_owner"
_Q32_GRANTOR = "dayu_q32_column_grantor"
_Q32_RECEIPTS = "dayu_platform.model_provider_request_receipts"
_Q32_RECEIPT_COLUMNS = sorted(name.strip() for name in _INSERT_COLUMNS.split(","))
_Q32_SOURCE = f"{_Q32_SCHEMA}.lock_source_v1(uuid,uuid,uuid,bigint,text)"
_Q32_APPROVE = f"{_Q32_SCHEMA}.issue_approval_v1(uuid,uuid,uuid,bigint,text,text,text,text,text,jsonb,text,text)"
_Q32_APPLY = f"{_Q32_SCHEMA}.apply_approved_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb,boolean)"
_Q32_EXECUTE = f"{_Q32_SCHEMA}.import_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb)"
_Q32_ROLE_SHAPE = text("""
    SELECT r.rolname::text, r.oid::bigint, r.rolcanlogin
    FROM pg_catalog.pg_roles r
    WHERE r.rolname::text IN (:approver,:executor,:owner,:grantor)
      AND NOT (r.rolsuper OR r.rolinherit OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
      AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.member,m.roleid))
""")
_Q32_FUNCTION_ACL = text("""
    SELECT pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef,
           ARRAY(SELECT COALESCE(r.rolname::text, 'PUBLIC')
                 FROM pg_catalog.aclexplode(p.proacl) a LEFT JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
                 WHERE a.privilege_type='EXECUTE' AND a.grantee<>p.proowner ORDER BY 1),
           EXISTS (SELECT FROM pg_catalog.aclexplode(p.proacl) a
                   WHERE a.privilege_type='EXECUTE' AND a.grantee<>p.proowner AND a.is_grantable)
    FROM pg_catalog.pg_proc p
    WHERE p.oid=pg_catalog.to_regprocedure(:signature)
""")
_Q32_DIRECT_ACL = text(f"""
    SELECT pg_catalog.has_schema_privilege(:login, '{_Q32_SCHEMA}', 'USAGE')
      AND NOT pg_catalog.has_schema_privilege(:login, '{_Q32_SCHEMA}', 'CREATE')
      AND NOT EXISTS (
          SELECT FROM unnest(ARRAY['{_Q32_SCHEMA}.authorization', '{_Q32_SCHEMA}.approved_projection',
              'dayu_platform.agent_run_outcome_commits', '{_Q32_RECEIPTS}']) relation
          WHERE pg_catalog.has_any_column_privilege(:login, relation, 'SELECT,INSERT,UPDATE,REFERENCES')
             OR pg_catalog.has_table_privilege(:login, relation, 'DELETE,TRUNCATE,TRIGGER')
      )
""")
_Q32_RECEIPT_ACL = text(f"""
    SELECT pg_catalog.has_any_column_privilege(:owner, '{_Q32_RECEIPTS}', 'INSERT'),
           pg_catalog.has_table_privilege(:grantor, '{_Q32_RECEIPTS}', 'INSERT'),
           ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
                 WHERE a.attrelid=CAST('{_Q32_RECEIPTS}' AS regclass) AND a.attnum>0 AND NOT a.attisdropped
                   AND pg_catalog.has_column_privilege(:grantor,a.attrelid,a.attnum,'INSERT') ORDER BY 1),
           ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
                 WHERE a.attrelid=CAST('{_Q32_RECEIPTS}' AS regclass) AND a.attnum>0 AND NOT a.attisdropped
                   AND pg_catalog.has_column_privilege(
                       :grantor,a.attrelid,a.attnum,'INSERT WITH GRANT OPTION') ORDER BY 1)
""")
_Q32_INSERT_SCOPE = text(f"""
    INSERT INTO {_Q32_SCHEMA}.authorization (
        executor_oid,executor_name,database_oid,tenant_id,job_run_id,invocation_id,invocation_version,intent_sha256,purpose
    ) VALUES
        (:approver_oid,:approver,:database_oid,:tenant,:job,:invocation,:version,:intent,'APPROVE'),
        (:executor_oid,:executor,:database_oid,:tenant,:job,:invocation,:version,:intent,'EXECUTE')
    ON CONFLICT DO NOTHING
""")
_Q32_READ_SCOPE = text(f"""
    SELECT purpose,executor_oid::bigint,executor_name::text
    FROM {_Q32_SCHEMA}.authorization
    WHERE (database_oid,tenant_id,job_run_id,invocation_id,invocation_version,intent_sha256)
        =(:database_oid,:tenant,:job,:invocation,:version,:intent)
    ORDER BY purpose
""")


@dataclass(frozen=True, slots=True)
class PrealQ32InstallTarget:
    """安装授权给出的 PostgreSQL 实例身份和两个受限登录名称。"""

    database: str
    system_identifier: int
    database_oid: int
    approver: str
    executor: str


def _require_q32_target(conn: Connection, target: PrealQ32InstallTarget) -> None:
    """核对调用方事务、目标实例和不同的受限角色。任何失配均拒绝。"""
    if conn.dialect.name != "postgresql" or not conn.in_transaction() or conn.in_nested_transaction():
        raise ShadowO20RecoveryInstallError("Q32 requires a PostgreSQL root transaction")
    if len({target.approver, target.executor, _Q32_OWNER, _Q32_GRANTOR}) != 4:
        raise ShadowO20RecoveryInstallError("Q32 requires two distinct operational logins")
    require_matching_preal_database(conn, target.database, (target.system_identifier, target.database_oid))


def _q32_role_oids(conn: Connection, target: PrealQ32InstallTarget, *, installed: bool) -> tuple[int, int]:
    """检查实际登录、平台 owner 和列级授权角色的目录身份，返回两个登录 OID。"""
    rows = conn.execute(_Q32_ROLE_SHAPE, {
        "approver": target.approver, "executor": target.executor, "owner": _Q32_OWNER, "grantor": _Q32_GRANTOR,
    }).all()
    roles = {name: (oid, can_login) for name, oid, can_login in rows}
    expected = {target.approver: True, target.executor: True, _Q32_OWNER: False}
    if installed:
        expected[_Q32_GRANTOR] = False
    if {name: can_login for name, (_, can_login) in roles.items()} != expected:
        raise ShadowO20RecoveryInstallError("Q32 role shape mismatch")
    return roles[target.approver][0], roles[target.executor][0]


def _verify_q32_acl(conn: Connection, target: PrealQ32InstallTarget) -> None:
    """校验四个受限入口的实际 owner 和 ACL，拒绝额外入口、授权能力或直接表权限。"""
    functions = (
        (_Q32_SOURCE, _Q32_OWNER, sorted((target.approver, target.executor))),
        (_Q32_APPROVE, _Q32_OWNER, [target.approver]),
        (_Q32_APPLY, _Q32_OWNER, [_Q32_GRANTOR]),
        (_Q32_EXECUTE, _Q32_GRANTOR, [target.executor]),
    )
    for signature, owner, grantees in functions:
        row = conn.execute(_Q32_FUNCTION_ACL, {"signature": signature}).one_or_none()
        if row is None or tuple(row) != (owner, True, grantees, False):
            raise ShadowO20RecoveryInstallError("Q32 function authority mismatch")
    for login in (target.approver, target.executor):
        if conn.execute(_Q32_DIRECT_ACL, {"login": login}).scalar_one() is not True:
            raise ShadowO20RecoveryInstallError("Q32 operational login has unexpected direct privileges")
    receipt_acl = conn.execute(_Q32_RECEIPT_ACL, {"owner": _Q32_OWNER, "grantor": _Q32_GRANTOR}).one()
    if tuple(receipt_acl) != (False, False, _Q32_RECEIPT_COLUMNS, _Q32_RECEIPT_COLUMNS):
        raise ShadowO20RecoveryInstallError("Q32 receipt column authority mismatch")


def install_preal_q32(conn: Connection, target: PrealQ32InstallTarget) -> tuple[tuple[str, str], ...]:
    """在调用方根事务内安装 Q32 并授予两个已建受限登录精确入口。

    target 来自独立安装授权。P-REAL 恢复资产须已装好。返回安装 SQL 的有序摘要。
    校验、锁或 DDL 失败时抛异常。调用方负责提交，外层回滚会撤销安装。
    """
    scripts = read_pinned_sql_scripts(_PREAL_ASSETS.parent, _Q32_PINS)
    _require_q32_target(conn, target)
    witness = acquire_migration_lock(conn)
    with conn.begin_nested():
        _q32_role_oids(conn, target, installed=False)
        require_o20_profile_schema(conn, O20RecoveryProfileV1.PREAL)
        for sql in scripts:
            conn.exec_driver_sql(sql, execution_options={"no_parameters": True})
        for login, signature in ((target.approver, _Q32_APPROVE), (target.executor, _Q32_EXECUTE)):
            identifier = conn.dialect.identifier_preparer.quote_identifier(login)
            conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_Q32_SCHEMA} TO {identifier}")
            conn.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {_Q32_SOURCE}, {signature} TO {identifier}")
        _q32_role_oids(conn, target, installed=True)
        _verify_q32_acl(conn, target)
        assert_migration_lock(conn, witness, allow_savepoint=True)
    return _Q32_PINS


def register_preal_q32_parent(conn: Connection, target: PrealQ32InstallTarget, parent: BusinessParentV1) -> None:
    """在独立根事务内按五字段父键登记两个真实登录的职责，精确重试可重放。

    target 来自已安装实例的授权，parent 来自受控业务登记。提交由调用方负责。
    任一身份、权限或已有登记失配时抛异常，且本次登记成对回滚。
    """
    _require_q32_target(conn, target)
    witness = acquire_migration_lock(conn)
    with conn.begin_nested():
        approver_oid, executor_oid = _q32_role_oids(conn, target, installed=True)
        _verify_q32_acl(conn, target)
        scope = {"database_oid": target.database_oid, "tenant": parent.tenant_id, "job": parent.job_run_id,
                 "invocation": parent.invocation_id, "version": parent.invocation_version,
                 "intent": parent.intent_sha256.hex()}
        conn.execute(_Q32_INSERT_SCOPE, {**scope, "approver_oid": approver_oid, "approver": target.approver,
                                         "executor_oid": executor_oid, "executor": target.executor})
        expected = [("APPROVE", approver_oid, target.approver), ("EXECUTE", executor_oid, target.executor)]
        if conn.execute(_Q32_READ_SCOPE, scope).all() != expected:
            raise ShadowO20RecoveryInstallError("Q32 parent authorization mismatch")
        assert_migration_lock(conn, witness, allow_savepoint=True)
