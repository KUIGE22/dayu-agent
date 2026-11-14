"""在既有 FILL 配置 schema 内安装冻结的 ADMISSION 投影函数。"""

from hashlib import sha256

from sqlalchemy import Connection, text

from tests.integration.investment import admission_projection_recipe as recipe
from tests.integration.investment import test_b0_o44_replay as archive

_TYPES = ("admission_recipe_rule_v1", "admission_recipe_roots_v1", "admission_recipe_expansion_v1")
_BODY_PINS = {
    "_admission_q016_projection_v1": "ff430e59fc1756e31d518fe938f576545a216b29aab4f000d83674c57d50354f",
    "_admission_recipe_roots_v1": "be9ae80fd8faf3d28311232ed2395e6ca0489a0c24ea12d0a6e34fce0a6ea5af",
    "_admission_recipe_assert_actual_v1": "a81d18feeae34ccecaab6a8788107fd4ad710b2740da7f74bbe072b44a1ada1b",
    "_admission_recipe_expand_v1": "4b50cbe2b25c75ed69811f55be026a1bcfe10e7ad93cb15e819aed612362fc09",
}
_PAYLOAD_SHA = "ab47174b4bd37016c9b9d6c85808840e94b5c1e9be6c7b84ab1f208312a93463"
_START = b"CREATE TYPE dayu_fill_control.admission_recipe_rule_v1 AS"
_END = "-- 精确 owner-only".encode()
_PRECHECK = text("""
    SELECT n.nspowner=bootstrap.oid AND bootstrap.rolsuper AND CURRENT_USER=SESSION_USER
      AND pg_catalog.current_setting('role',true)='none'
      AND NOT (owner.rolcanlogin OR owner.rolinherit OR owner.rolsuper OR owner.rolcreatedb
               OR owner.rolcreaterole OR owner.rolreplication OR owner.rolbypassrls)
      AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE owner.oid IN (m.roleid,m.member))
      AND (SELECT count(*) FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid
             AND c.relname IN ('producer_config_v1','request_config_binding_v1')
             AND c.relowner=bootstrap.oid AND c.relrowsecurity AND c.relforcerowsecurity)=2
      AND EXISTS (SELECT 1 FROM pg_catalog.pg_proc p WHERE p.pronamespace=n.oid
             AND p.proname='_resolve_fill_request_config_v1' AND p.proowner=owner.oid AND p.prosecdef)
      AND NOT pg_catalog.has_schema_privilege(owner.oid,n.oid,'CREATE')
      AND NOT pg_catalog.has_schema_privilege(publisher.oid,n.oid,'CREATE')
      AND pg_catalog.has_schema_privilege(owner.oid,n.oid,'USAGE')
      AND pg_catalog.has_schema_privilege(publisher.oid,n.oid,'USAGE')
      AND NOT EXISTS (
          SELECT 1 FROM pg_catalog.aclexplode(n.nspacl) a WHERE a.grantor<>bootstrap.oid
             OR a.grantee NOT IN (bootstrap.oid,owner.oid,publisher.oid)
             OR (a.grantee<>bootstrap.oid AND (a.privilege_type<>'USAGE' OR a.is_grantable))
      )
    FROM pg_catalog.pg_namespace n
    JOIN pg_catalog.pg_roles bootstrap ON bootstrap.rolname=SESSION_USER
    JOIN pg_catalog.pg_roles owner ON owner.rolname='dayu_platform_function_owner'
    JOIN pg_catalog.pg_roles publisher ON publisher.rolname='dayu_shadow_fill_publisher'
    WHERE n.nspname='dayu_fill_control'
""")
_CATALOG = text("""
    SELECT 'namespace',n.oid,pg_catalog.to_jsonb(n)::text
    FROM pg_catalog.pg_namespace n WHERE n.nspname='dayu_fill_control'
    UNION ALL SELECT 'class',c.oid,pg_catalog.to_jsonb(c)::text FROM pg_catalog.pg_class c
    WHERE c.relnamespace='dayu_fill_control'::regnamespace
    UNION ALL SELECT 'type',t.oid,pg_catalog.to_jsonb(t)::text FROM pg_catalog.pg_type t
    WHERE t.typnamespace='dayu_fill_control'::regnamespace
    UNION ALL SELECT 'function',p.oid,pg_catalog.to_jsonb(p)::text FROM pg_catalog.pg_proc p
    WHERE p.pronamespace='dayu_fill_control'::regnamespace
""")
_FUNCTIONS = text("""
    SELECT p.proname::text,pg_catalog.pg_get_function_identity_arguments(p.oid),
           pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
    FROM pg_catalog.pg_proc p WHERE p.pronamespace='dayu_fill_control'::regnamespace
      AND p.proname::text=ANY(:names)
""")
_PRIVATE = text("""
    SELECT NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_proc p WHERE p.pronamespace='dayu_fill_control'::regnamespace
          AND p.proname::text=ANY(:functions)
          AND (p.proowner<>owner.oid OR NOT p.prosecdef OR p.provolatile<>'s' OR p.proparallel<>'u'
               OR p.proisstrict OR p.proconfig IS DISTINCT FROM ARRAY[
                   'search_path=pg_catalog, dayu_platform, dayu_fill_control','row_security=on','TimeZone=UTC']
               OR EXISTS (
                   SELECT 1 FROM pg_catalog.pg_roles r WHERE r.oid<>owner.oid AND NOT r.rolsuper
                     AND pg_catalog.has_function_privilege(r.oid,p.oid,'EXECUTE')
               ) OR EXISTS (
                   SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
                   WHERE a.grantee<>owner.oid
               ))
    ) AND NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_type t WHERE t.typnamespace='dayu_fill_control'::regnamespace
          AND t.typname::text=ANY(:types)
          AND (t.typowner<>owner.oid OR EXISTS (
                   SELECT 1 FROM pg_catalog.pg_roles r WHERE r.oid<>owner.oid AND NOT r.rolsuper
                     AND pg_catalog.has_type_privilege(r.oid,t.oid,'USAGE')
               ) OR EXISTS (
                   SELECT 1 FROM pg_catalog.aclexplode(COALESCE(t.typacl,pg_catalog.acldefault('T',t.typowner))) a
                   WHERE a.grantee<>owner.oid
               ))
    ) FROM pg_catalog.pg_roles owner WHERE owner.rolname='dayu_platform_function_owner'
""")


def install_admission_projection_recipe_after_fill_config(conn: Connection) -> None:
    """在独占管理事务安装冻结投影函数。权限、目录或摘要漂移时回滚并抛出异常。"""
    sql = archive._archived_sql(recipe._SQL, recipe._SQL_SHA)
    payload = sql[sql.index(_START) : sql.index(_END)]
    if sha256(payload).hexdigest() != _PAYLOAD_SHA:
        raise ValueError("ADMISSION_RECIPE_COINSTALL_BYTES")

    with conn.begin_nested():
        if conn.execute(_PRECHECK).scalar_one_or_none() is not True:
            raise ValueError("ADMISSION_RECIPE_COINSTALL_IDENTITY")
        before = {(kind, oid): value for kind, oid, value in conn.execute(_CATALOG).tuples()}
        conn.exec_driver_sql(payload.decode(), execution_options=archive._NO_PARAMETERS)
        functions = conn.execute(_FUNCTIONS, {"names": list(_BODY_PINS)}).tuples().all()
        if {name: digest for name, _, digest in functions} != _BODY_PINS or len(functions) != len(_BODY_PINS):
            raise ValueError("ADMISSION_RECIPE_COINSTALL_BYTES")
        for name in _TYPES:
            conn.exec_driver_sql(f"ALTER TYPE dayu_fill_control.{name} OWNER TO {recipe._OWNER}")
        for name, signature, _ in functions:
            conn.exec_driver_sql(f"ALTER FUNCTION dayu_fill_control.{name}({signature}) OWNER TO {recipe._OWNER}")

        after = {(kind, oid): value for kind, oid, value in conn.execute(_CATALOG).tuples()}
        if (
            any(after.get(key) != value for key, value in before.items())
            or conn.execute(
                _PRIVATE,
                {"functions": list(_BODY_PINS), "types": list(_TYPES)},
            ).scalar_one_or_none()
            is not True
        ):
            raise ValueError("ADMISSION_RECIPE_COINSTALL_ACL")
