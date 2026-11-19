"""在已验 P1 的专用库安装原 R21 审批权限。"""

from argparse import ArgumentParser
from hashlib import sha256
from os import environ
from pathlib import Path
from re import fullmatch
from sys import stderr
from uuid import UUID

from psycopg.sql import Identifier
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_parent_security import _ACL_CATALOG, _ORIGINAL_ACL, _OWNER_ACL, _POLICY_CATALOG
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from utils.install_shadow_o16_prerequisites import (
    _CATALOG,
    _F0_PARENT_LOCK,
    _MARKER as _P1_MARKER,
    _MARKER_PREFIX as _P1_PREFIX,
    _PREDECESSOR_RELS,
    _SQL_BODY,
    _configure_transaction,
    _load_plan,
    _read_predecessor_relations,
    _read_protected,
    _verify_installed,
    _verify_predecessor_relation_rows,
)
from utils.install_shadow_research_staging import (
    _DRIVER,
    _NO_PARAMETERS,
    _ROOT,
    _STAGED,
    _SYSTEM_DATABASES,
    ShadowResearchInstallError,
    _bundle_sha256,
    _read_sql,
)

_INSTALL_DSN = "DAYU_SHADOW_O16_COHORT_INSTALL_DSN"
_SCHEMA = "dayu_shadow_o16"
_PREFIX = "DAYU_SHADOW_O16_COHORT_R21_V1"
_OWNER = "dayu_platform_function_owner"
_REVIEW = "dayu_r21_approval_executor"
_RUNNER = "dayu_o16_cohort_executor"
_WRITER = "dayu_r21_approval_writer"
_ROLES = (_REVIEW, _RUNNER, _WRITER)
_MARK = "staged_r21_mark_approvals_v1"
_REF = "staged_r21_reference_approvals_v1"
_BINDINGS = "principal_bindings_v1"
_TABLES = (_MARK, _REF, _BINDINGS)
_ORDERED_SHA = "ea6723eaba2ed44ba3457c4ab041f9e1f06fab0d4ead2e813405dcdafb676bb4"
_AUTH = (
    _ROOT / "dayu/investment/storage/sql/shadow_o16/cohort_authorization_v1.sql",
    "6320ecfac0f2e185f4e934772a554ce0f9d49150cdc600c0875cafa68e3c95b3",
)
_ASSETS = (
    ("o26-eligible-population-source.sql", "c53680a18588df80f2c04f69887a835e6b759ddfcdc5b00e25e39ed4dce3b5e3"),
    ("o26-eligible-opening-source.sql", "b43dfefe7b507f34dabfa77dd7814b600d88efe2b6aeaa928139fe2462cb1ad2"),
    ("o26-eligible-market-source.sql", "2a3fb3173b3d17be1f4fbce7fbda937697a217d8a8ec501f2c6d0728c70903a1"),
    ("o16-first-opening-sources.sql", "2e25d5659695d30010cc85066721eb538eb683a438b6a46541b18400bedcd997"),
    ("o16-r21-valuation-source.sql", "784bf90226fe771c7148bb3e7bdfec24a787afb79c600bc59e946923c7721877"),
    ("o16-r21-reference-source.sql", "6d09c1b09a386e0f4a9a551847507539ca5c4890f8cdc203e69ad00e08068d96"),
    ("o16-r21-opening-settlement-source.sql", "8b7203cdd01b64ed633f1ce7a52267669730e86b748ead91c2ee5553d93f2d59"),
    ("o16-baseline-v2-content.sql", "ba1095184bfa719e6202362c08d3a1351fc4635ab9a7cbc99d6cebc08b1b913b"),
    ("o16-opening-physical-capture.sql", "893d6bd64430eeefe6a86e845024d84f4a3785c0153af6b00a0b1e3d1b581fa9"),
    ("o16-economic-capture-publication.sql", "70a08c081db27af84dad9a3ef4ce5e670284ffcfd03c5dda5293c9c04cf39d7d"),
    ("o16-baseline-capture-market-context.sql", "fe46949e3fe155891cfd907b9341461145047aa092caa9f33a1f43e17a7abd03"),
    ("o16-baseline-unit-sources.sql", "545818fb6490448535b32f8bb4c4e1c5fc9f38df1693ec490cc7a786020aa22a"),
    ("o16-baseline-input-document.sql", "d5c0531decc8622d726423f9331ab5d6a071ac22db5919f2b7eff1b4d9b79a03"),
    ("o16-baseline-materialization.sql", "2aec8c92efe914f278dd581fc305edee903cc9d02e1728700cab568a7746c712"),
)
_AUGMENTED_SELECT = {
    "quant_data_snapshots": (
        "sealed_at", "manifest_bytes", "tenant_id", "data_snapshot_id", "data_snapshot_version",
        "data_snapshot_sha256", "artifact_id", "artifact_version", "artifact_content_sha256", "as_of_at",
        "cutoff_at", "calendar_snapshot_sha256", "timezone_name", "state",
    ),
    "quant_input_snapshots": (
        "sealed_at", "tenant_id",
        "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256", "data_snapshot_id",
        "data_snapshot_version", "data_snapshot_sha256", "market_event_snapshot_id", "market_event_snapshot_version",
        "market_event_snapshot_sha256", "state",
    ),
    "quant_market_event_snapshots": (
        "sealed_at", "tenant_id",
        "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256",
        "as_of_at", "cutoff_at", "calendar_snapshot_sha256", "state",
    ),
}
_AUTH_FN = {
    "_authorize_v1": ("uuid,text", _OWNER, False, "plpgsql", "v", set()),
    "_require_active_tenant_v1": ("uuid", _OWNER, False, "plpgsql", "s", set()),
    "_insert_r21_approval_v1": (
        "boolean,uuid,uuid,bigint,character,character,character,character", _WRITER, True, "plpgsql", "v", {_OWNER},
    ),
    "_approve_r21_v1": ("boolean,uuid,uuid,bigint,character,uuid,character,character,character", _OWNER, False, "plpgsql", "v", set()),
    "approve_r21_mark_v1": ("uuid,uuid,bigint,character,character,character,character", _OWNER, True, "sql", "v", {_REVIEW}),
    "approve_r21_prior_close_v1": (
        "uuid,uuid,bigint,character,uuid,character,character,character", _OWNER, True, "sql", "v", {_REVIEW},
    ),
}
_STATUS_GRANT = ("organizations", "status", _OWNER, "SELECT", False, True)
_AUTH_CFG = ["search_path=pg_catalog, pg_temp", "row_security=on", "TimeZone=UTC"]
_MARKER = text("SELECT pg_catalog.obj_description(pg_catalog.to_regnamespace('dayu_shadow_o16'),'pg_namespace')")
_SCHEMA_AUTHORITY = text("""
    SELECT pg_get_userbyid(n.nspowner),
           COALESCE((SELECT jsonb_agg(jsonb_build_array(
               pg_get_userbyid(a.grantee),a.privilege_type,a.grantor=n.nspowner,a.is_grantable))
               FROM aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a
               WHERE a.grantee<>n.nspowner),'[]'::jsonb)
    FROM pg_namespace n WHERE n.nspname='dayu_shadow_o16'
""")
_LOGIN = text("""
    SELECT r.oid
    FROM pg_roles r
    WHERE r.rolname::text=:name AND r.rolcanlogin AND r.rolinherit
      AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
      AND NOT EXISTS (SELECT FROM pg_auth_members WHERE roleid=r.oid)
""")
_ROLE_SHAPE = text("""
    SELECT r.rolname::text FROM pg_roles r
    WHERE r.rolname::text=ANY(:roles) AND r.rolvaliduntil IS NULL AND r.rolconnlimit=-1
      AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
""")
_MEMBERSHIPS = text("""
    SELECT src.rolname::text,dst.oid,m.inherit_option,m.set_option,m.admin_option,src.oid,m.grantor
    FROM pg_auth_members m JOIN pg_roles src ON src.oid=m.roleid JOIN pg_roles dst ON dst.oid=m.member
    WHERE src.rolname::text=ANY(:roles) OR dst.rolname::text=ANY(:roles) OR dst.oid=ANY(CAST(:logins AS oid[]))
""")
_PARTIAL = text("""
    SELECT to_regnamespace('dayu_shadow_o16') IS NOT NULL
       OR EXISTS (SELECT FROM pg_roles r WHERE r.rolname::text=ANY(:roles))
       OR EXISTS (SELECT FROM pg_class r WHERE r.relnamespace='dayu_platform'::regnamespace AND r.relname::text=ANY(:relations))
       OR EXISTS (SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                  WHERE concat(n.nspname,'.',p.proname)=ANY(:functions))
       OR EXISTS (SELECT FROM pg_policy p WHERE p.polname::text=ANY(:policies))
""")
_FUNCTIONS = text("""
    SELECT n.nspname::text,p.proname::text,encode(sha256(convert_to(p.prosrc,'UTF8')),'hex'),
           pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile::text,l.lanname::text,p.proconfig,
           p.oid::regprocedure::text,p.prokind::text,p.proparallel::text,p.proisstrict,p.proleakproof,p.pronargdefaults,
           ARRAY(SELECT pg_get_userbyid(a.grantee) FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
                 WHERE a.grantee<>p.proowner AND a.privilege_type='EXECUTE' ORDER BY a.grantee),
           NOT EXISTS (SELECT FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
                       WHERE a.grantee<>p.proowner AND (a.is_grantable OR a.grantor<>p.proowner))
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_language l ON l.oid=p.prolang
    WHERE concat(n.nspname,'.',p.proname)=ANY(:functions)
""")
_APPROVAL_CATALOG = text("""
    SELECT c.relname::text,c.relrowsecurity,c.relforcerowsecurity,pg_get_userbyid(c.relowner),
           ARRAY(SELECT p.polname::text FROM pg_policy p WHERE p.polrelid=c.oid ORDER BY p.polname),
           ARRAY(SELECT k.contype::text FROM pg_constraint k WHERE k.conrelid=c.oid ORDER BY k.contype),
           CASE c.relname WHEN 'staged_r21_mark_approvals_v1' THEN 'dayu_platform.quant_valuation_snapshots'::regclass
                          WHEN 'staged_r21_reference_approvals_v1' THEN 'dayu_platform.quant_data_snapshots'::regclass
                          ELSE 'dayu_platform.organizations'::regclass END =
           (SELECT k.confrelid FROM pg_constraint k WHERE k.conrelid=c.oid AND k.contype='f'
                 AND k.confupdtype='r' AND k.confdeltype='r'
                 AND (c.relname='principal_bindings_v1' OR k.confmatchtype='f')),
           COALESCE((SELECT jsonb_agg(jsonb_build_array(t.tgname::text,t.tgenabled::text,t.tgtype,
               t.tgfoid=to_regprocedure('dayu_shadow_execution._immutable_request_v1()')))
               FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal),'[]'::jsonb),
           COALESCE((SELECT jsonb_agg(jsonb_build_array(
               pg_get_userbyid(x.grantee),x.privilege_type,x.grantor=c.relowner,x.is_grantable))
               FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) x
               WHERE x.grantee<>c.relowner),'[]'::jsonb),
           COALESCE((SELECT jsonb_agg(jsonb_build_array(a.attname::text,pg_get_userbyid(x.grantee),
               x.privilege_type,x.grantor=c.relowner,x.is_grantable))
               FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) x
               WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped AND x.grantee<>c.relowner),'[]'::jsonb)
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE (n.nspname='dayu_platform' AND c.relname::text=ANY(:approvals))
       OR (n.nspname='dayu_shadow_o16' AND c.relname='principal_bindings_v1')
""")
_BINDING_ROWS = text("""
    SELECT access_kind,login_oid,login_name::text,tenant_id
    FROM dayu_shadow_o16.principal_bindings_v1 ORDER BY access_kind
""")
_INSERT_BINDING = text("""
    INSERT INTO dayu_shadow_o16.principal_bindings_v1(access_kind,login_oid,login_name,tenant_id)
    VALUES (:kind,:oid,:name,:tenant)
""")


def _read_sources() -> tuple[tuple[str, ...], dict[tuple[str, str], str]]:
    """核原十四项整束，只编制独立 R21 的两个原 SQL 和权限门。"""
    original = tuple(_read_sql(_STAGED / name, digest) for name, digest in _ASSETS)
    if _bundle_sha256(original) != _ORDERED_SHA:
        raise ShadowResearchInstallError("原 O16 十四项顺序摘要不符")
    # O26 原市场需要已批准的 fill-config owner；R21 两个原 reader 不依赖它。
    scripts = (*original[4:6], _read_sql(*_AUTH))
    entries = [(schema, name, sha256(body.encode()).hexdigest())
               for sql in scripts for schema, name, _, body in _SQL_BODY.findall(sql)]
    functions = {(schema, name): digest for schema, name, digest in entries}
    if len(entries) != len(functions) or {name for schema, name in functions if schema == _SCHEMA} != set(_AUTH_FN):
        raise ShadowResearchInstallError("原 O16 例程目录编制不符")
    return scripts, functions


def _read_logins(conn: Connection, reviewer: str, runner: str) -> tuple[int, int]:
    """核验两名明确专用实际登录，归属必须精确匹配。"""
    review_id = conn.execute(_LOGIN, {"name": reviewer}).scalar_one_or_none()
    runner_id = conn.execute(_LOGIN, {"name": runner}).scalar_one_or_none()
    if type(review_id) is not int or type(runner_id) is not int or review_id == runner_id:
        raise ShadowResearchInstallError("审核与运行需要两个独立非特权 PostgreSQL 登录")
    return review_id, runner_id


def _read_predecessor_projection(conn: Connection, *, installed: bool) -> tuple[tuple, ...]:
    """验证并移除已核定的 P2 列、表和策略增量，保留其余原 P1 行。"""
    originals = []
    for name, kind, persistence, enabled, force, owner, policies, tenant, table, columns in _read_predecessor_relations(conn):
        policy_set = set(policies)
        table_set = {tuple(entry) for entry in table}
        column_set = {tuple(entry) for entry in columns}
        if installed:
            table_added = {(_OWNER, "SELECT", True, False)} if name == "quant_valuation_snapshots" else set()
            columns_added = {(column, _OWNER, "SELECT", True, False) for column in _AUGMENTED_SELECT.get(name, ())}
            if not (table_added <= table_set and columns_added <= column_set):
                raise ShadowResearchInstallError("原 P1 关系的核定 P2 增量缺失")
            table_set -= table_added
            column_set -= columns_added
        originals.append((name, kind, persistence, enabled, force, owner, policy_set, tenant, table_set, column_set))
    rows = tuple(sorted(originals, key=lambda row: row[0]))
    _verify_predecessor_relation_rows(rows, installed=True)
    return rows


def _f0_predecessor(conn: Connection) -> tuple[tuple[tuple, ...], set[tuple]]:
    """核原组织策略及原研究安装器已授的 owner status 列权。"""
    policies = tuple(tuple(row) for row in conn.exec_driver_sql(_POLICY_CATALOG))
    acl = {tuple(row) for row in conn.exec_driver_sql(_ACL_CATALOG)}
    expected = {entry for entry in _ORIGINAL_ACL | _OWNER_ACL if entry[0] == "organizations"}
    expected.add(_STATUS_GRANT)
    expression = "(NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid"
    org = tuple(row[1:] for row in policies if row[0] == "organizations")
    org_prefix = ("r", True, True, True)
    expected_org = (
        (*org_prefix, "f0_parent_owner_lock_only_v1", "w", False, [_OWNER], "true", "false"),
        (*org_prefix, "shadow_business_function_owner_select", "r", True, [_OWNER], f"(id = {expression})", None),
        (*org_prefix, "tenant_isolation", "*", True, ["dayu_platform_app", _OWNER],
         f"({expression} = id)", f"({expression} = id)"),
    )
    if {entry for entry in acl if entry[0] == "organizations"} != expected or org != expected_org:
        raise ShadowResearchInstallError("原 F0 组织策略或列权限不符")
    return policies, acl


def _verify_approval_catalog(conn: Connection) -> None:
    """核原审批表与绑定表的不可变结构和最小有效列权限。"""
    rows = tuple(conn.execute(_APPROVAL_CATALOG, {"approvals": [_MARK, _REF]}))
    if {row[0] for row in rows} != set(_TABLES):
        raise ShadowResearchInstallError("R21 原审批目录缺失")
    for name, enabled, force, owner, policies, constraints, fk, triggers, table_acl, columns in rows:
        if (enabled, force, owner, fk) != (True, True, "postgres", True):
            raise ShadowResearchInstallError("R21 原审批关系保护不符")
        if name == _BINDINGS:
            expected_policy = {"o16_binding_session_read_v1"}
            expected_constraints = ["c", "f", "p", "u"]
            expected_triggers: set[tuple] = set()
            expected_table_acl: set[tuple] = set()
            expected_columns = {(column, _OWNER, "SELECT", True, False)
                                for column in ("access_kind", "login_oid", "login_name", "tenant_id")}
        else:
            kind, parent, data = ("mark", "valuation", "values") if name == _MARK else ("reference", "data", "manifest")
            expected_policy = {f"staged_r21_{kind}_read_v1", f"r21_{kind}_owner_insert_v1"}
            expected_constraints = ["c", "c", "c", "c", "f", "p"]
            expected_triggers = {
                (f"staged_r21_{kind}_no_change_v1", "A", 27, True),
                (f"staged_r21_{kind}_no_truncate_v1", "A", 34, True),
            }
            expected_table_acl = {(_OWNER, "SELECT", True, False)}
            fields = ("tenant_id", f"{parent}_snapshot_id", f"{parent}_snapshot_version", f"{parent}_snapshot_sha256",
                      f"{data}_sha256", "market_bytes_sha256", "source_roster_sha256", "approved_at")
            expected_columns = {(column, _WRITER, "INSERT", True, False) for column in fields}
        if (
            set(policies) != expected_policy or constraints != expected_constraints
            or {tuple(row) for row in triggers} != expected_triggers
            or {tuple(row) for row in table_acl} != expected_table_acl
            or {tuple(row) for row in columns} != expected_columns
        ):
            raise ShadowResearchInstallError("R21 原审批关系权限或守卫不符")


def _verify_functions(conn: Connection, functions: dict[tuple[str, str], str]) -> None:
    """独立核原写核、授权 ABI 与有效执行者，不接受同名重载。"""
    qualified = sorted(f"{schema}.{name}" for schema, name in functions)
    rows = tuple(conn.execute(_FUNCTIONS, {"functions": qualified}))
    if len(rows) != len(functions) or {(r[0], r[1]): r[2] for r in rows} != functions:
        raise ShadowResearchInstallError("O16 例程正文或身份不符")
    for schema, name, _, owner, definer, volatility, lang, config, abi, kind, parallel, strict, leak, defaults, acl, grants in rows:
        if not grants or kind != "f" or leak:
            raise ShadowResearchInstallError("O16 例程原权属或形状不符")
        if schema == _SCHEMA:
            signature, expected_owner, security, expected_lang, expected_volatility, expected_acl = _AUTH_FN[name]
            if (
                abi != f"{schema}.{name}({signature})" or config != _AUTH_CFG or parallel != "u" or strict or defaults
                or (owner, definer, lang, volatility, set(acl)) !=
                   (expected_owner, security, expected_lang, expected_volatility, expected_acl)
            ):
                raise ShadowResearchInstallError("R21 权限门形状不符")
        elif (owner, definer, set(acl)) != (_OWNER, False, set()):
            raise ShadowResearchInstallError("R21 原读例程权属不符")


def _verify_logins(conn: Connection, logins: tuple[int, int], *, installed: bool) -> None:
    """实际成员只能按两个用途由原登录继承，原审核和 writer 无额外边。"""
    rows = tuple(conn.execute(_MEMBERSHIPS, {"roles": list(_ROLES), "logins": list(logins)}))
    if not installed:
        if rows:
            raise ShadowResearchInstallError("O16 审核或运行登录已有成员关系")
        return
    if set(conn.execute(_ROLE_SHAPE, {"roles": list(_ROLES)}).scalars()) != set(_ROLES) or {
        tuple(row[:5]) for row in rows
    } != {
        (_REVIEW, logins[0], True, False, False), (_RUNNER, logins[1], True, False, False),
    } or len(rows) != 2:
        raise ShadowResearchInstallError("O16 审核、运行或私有写角色关系不符")


def _verify_new_catalog(conn: Connection, functions: dict[tuple[str, str], str]) -> str:
    """复验已得安装权限和保留目录，返回 P2 自己的目录摘要。"""
    namespace = conn.execute(_SCHEMA_AUTHORITY).one_or_none()
    if namespace is None or namespace[0] != "postgres" or {tuple(entry) for entry in namespace[1]} != {
        (role, "USAGE", True, False) for role in (_OWNER, _REVIEW, _RUNNER, _WRITER)
    }:
        raise ShadowResearchInstallError("R21 专用命名空间权属或权限不符")
    _verify_functions(conn, functions)
    _verify_approval_catalog(conn)
    digest = conn.execute(_CATALOG, {"schemas": [_SCHEMA], "roles": list(_ROLES)}).scalar_one()
    if not isinstance(digest, str) or len(digest) != 64:
        raise ShadowResearchInstallError("O16 目录摘要不符")
    return digest


def install_shadow_o16_cohort(
    engine: Engine, database: str, archive_root: Path, tenant: UUID, reviewer: str, runner: str,
) -> str:
    """实际安装原 R21 两项和独立权限，或只读验证相同绑定的 P2a。"""
    if not database or database in _SYSTEM_DATABASES or engine.url.database != database or engine.url.drivername != _DRIVER:
        raise ShadowResearchInstallError("O16 需要专用 PostgreSQL 及明确目标库")
    if type(tenant) is not UUID or reviewer == runner or not all(
        isinstance(login, str) and fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}", login) for login in (reviewer, runner)
    ):
        raise ShadowResearchInstallError("O16 授权绑定参数不符")
    p1 = _load_plan(archive_root)
    scripts, functions = _read_sources()
    source_sha = _bundle_sha256(scripts)
    with engine.connect() as observer:
        reentry = observer.execute(_MARKER).scalar_one() is not None

    with engine.begin() as conn:
        _configure_transaction(conn, database, reentry=reentry)
        witness = acquire_migration_lock(conn)
        conn.exec_driver_sql(_F0_PARENT_LOCK)
        relations = ",".join(f"dayu_platform.{name}" for name in _PREDECESSOR_RELS)
        conn.exec_driver_sql(f"LOCK TABLE {relations} IN ACCESS SHARE MODE")
        original = _read_protected(conn)
        predecessors = _read_predecessor_projection(conn, installed=reentry)
        parent = _f0_predecessor(conn)
        logins = _read_logins(conn, reviewer, runner)
        _verify_logins(conn, logins, installed=reentry)
        marker = conn.execute(_MARKER).scalar_one()
        p1_marker = conn.execute(_P1_MARKER).scalar_one()
        if not isinstance(p1_marker, str) or fullmatch(f"{_P1_PREFIX}:{p1.digest}:[0-9a-f]{{64}}", p1_marker) is None:
            raise ShadowResearchInstallError("需要已核定的 P1 实物前驱")

        expected_bindings = (("O16_RUN", logins[1], runner, tenant), ("R21_REVIEW", logins[0], reviewer, tenant))
        if not reentry:
            if p1_marker != f"{_P1_PREFIX}:{p1.digest}:{_verify_installed(conn, p1)}":
                raise ShadowResearchInstallError("P1 目录漂移")
            active = conn.execute(text("SELECT status FROM dayu_platform.organizations WHERE id=:tenant"), {"tenant": tenant})
            if active.scalar_one_or_none() != "active":
                raise ShadowResearchInstallError("O16 安装需要已存在的活跃专用租户")
            if marker is not None or conn.execute(_PARTIAL, {
                "roles": list(_ROLES), "relations": [_MARK, _REF],
                "functions": sorted(f"{schema}.{name}" for schema, name in functions),
                "policies": ["staged_r21_mark_read_v1", "staged_r21_reference_read_v1",
                             "r21_mark_owner_insert_v1", "r21_reference_owner_insert_v1", "o16_binding_session_read_v1"],
            }).scalar_one() is not False:
                raise ShadowResearchInstallError("已发现未验收的 O16 部分目录")
            for script in scripts:
                conn.exec_driver_sql(script, execution_options=_NO_PARAMETERS)
            for group, login in ((_REVIEW, reviewer), (_RUNNER, runner)):
                conn.exec_driver_sql(f"GRANT {group} TO {Identifier(login).as_string()} WITH INHERIT TRUE, SET FALSE, ADMIN FALSE")
            conn.execute(_INSERT_BINDING, [
                {"kind": kind, "oid": oid, "name": name, "tenant": scope}
                for kind, oid, name, scope in expected_bindings
            ])
            _verify_logins(conn, logins, installed=True)

        if list(conn.execute(_BINDING_ROWS)) != list(expected_bindings):
            raise ShadowResearchInstallError("O16 原租户和登录绑定漂移")
        p2_digest = _verify_new_catalog(conn, functions)
        p1_current = _verify_installed(conn, p1)
        if (
            _read_protected(conn) != original or _f0_predecessor(conn) != parent
            or _read_predecessor_projection(conn, installed=True) != predecessors
        ):
            raise ShadowResearchInstallError("P2 改变已保留的 P1 或 F0 前驱")
        result = f"{_PREFIX}:{p1_marker.split(':')[-1]}:{source_sha}:{p1_current}:{p2_digest}"
        if reentry:
            if marker != result:
                raise ShadowResearchInstallError("已安装 O16 审批目录漂移")
        else:
            conn.exec_driver_sql(f"COMMENT ON SCHEMA dayu_shadow_o16 IS '{result}'")
            if conn.execute(_MARKER).scalar_one() != result:
                raise ShadowResearchInstallError("缺少 O16 已装目录回读")
        assert_migration_lock(conn, witness)
    return source_sha


def main() -> int:
    """只用专用安装 DSN，报告固定退出状态和有序摘要。"""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--archive-root", type=Path, required=True)
    parser.add_argument("--tenant-id", type=UUID, required=True)
    parser.add_argument("--r21-reviewer", required=True)
    parser.add_argument("--o16-runner", required=True)
    args = parser.parse_args()
    try:
        if not (dsn := environ.get(_INSTALL_DSN)):
            raise ShadowResearchInstallError(f"缺少 {_INSTALL_DSN}")
        url = make_url(dsn)
        if url.drivername != _DRIVER:
            raise ShadowResearchInstallError("安装 DSN 需要使用 PostgreSQL psycopg 驱动")
        engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 10})
        try:
            digest = install_shadow_o16_cohort(
                engine, args.database, args.archive_root, args.tenant_id, args.r21_reviewer, args.o16_runner,
            )
        finally:
            engine.dispose()
    except ShadowResearchInstallError as error:
        print(error, file=stderr)
        return 2
    except (OSError, ValueError, KeyError, SQLAlchemyError, PlatformMigrationAdmissionError):
        print("O16 审批安装或验证失败", file=stderr)
        return 2
    print(f"SHADOW_R21_APPROVAL_INSTALLED {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
