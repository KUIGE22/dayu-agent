"""读取 O16 装配根中的原生目录、依赖和权限。"""

from collections.abc import Iterator
from contextlib import contextmanager
from json import dumps
from typing import TypeAlias, TypedDict, cast

from psycopg import Error as PostgresError
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from utils.install_shadow_research_staging import ShadowResearchInstallError


def _require(condition: bool, reason: str) -> None:
    """核对目录事实。参数为条件和固定原因，无返回值，失配时抛装配异常。"""
    if not condition:
        raise ShadowResearchInstallError(f"O16 D.2 目录核对失败 {reason}")


@contextmanager
def _stage(name: str) -> Iterator[None]:
    """隔离目录读取阶段。参数为固定阶段名，产出一次上下文，查询失败时抛装配异常。"""
    try:
        yield
    except DBAPIError as error:
        state = error.orig.sqlstate if isinstance(error.orig, PostgresError) else None
        raise ShadowResearchInstallError(f"O16 D.2 目录读取失败 {name} {state}") from None


def _identity(connection: Connection) -> tuple[str, int, int, str]:
    """读取物理连接身份。参数为目录读取连接，返回库名、OID、PID 和版本，失配时抛装配异常。"""
    row = connection.exec_driver_sql("""
        SELECT current_database(),d.oid,pg_backend_pid(),current_setting('server_version_num')
        FROM pg_catalog.pg_database d WHERE d.datname=current_database()
    """).one()
    database, oid, backend, version = row._tuple()
    if not isinstance(database, str) or type(oid) is not int or type(backend) is not int or not isinstance(version, str):
        raise ShadowResearchInstallError("O16 D.2 目录连接身份不符")
    return database, oid, backend, version


_CATALOG = text("""
    WITH scopes AS (
        SELECT * FROM pg_catalog.pg_namespace WHERE nspname IN ('public')
          OR left(nspname::text,5)='dayu_'
    ), rel AS (
        SELECT c.* FROM pg_catalog.pg_class c JOIN scopes n ON c.relnamespace=n.oid
    ), objects(kind, identity, source) AS (
        SELECT 'schema',n.oid::text,to_jsonb(n) || jsonb_build_object('comment',obj_description(n.oid,'pg_namespace'))
            FROM scopes n
        UNION ALL SELECT 'relation',c.oid::text,to_jsonb(c) ||
            jsonb_build_object('comment',obj_description(c.oid,'pg_class')) FROM rel c
        UNION ALL SELECT 'routine',p.oid::text,to_jsonb(p) ||
            jsonb_build_object('signature',p.oid::regprocedure::text,'owner',pg_get_userbyid(p.proowner),
                'definition',CASE WHEN p.prokind<>'a' THEN pg_get_functiondef(p.oid) END,
                'comment',obj_description(p.oid,'pg_proc'))
            FROM pg_catalog.pg_proc p JOIN scopes n ON n.oid=p.pronamespace
        UNION ALL SELECT 'column',a.attrelid::text||':'||a.attnum,to_jsonb(a) ||
            jsonb_build_object('comment',col_description(a.attrelid,a.attnum))
            FROM pg_catalog.pg_attribute a JOIN rel c ON c.oid=a.attrelid WHERE a.attnum>0
        UNION ALL SELECT 'default',a.oid::text,to_jsonb(a) ||
            jsonb_build_object('definition',pg_get_expr(a.adbin,a.adrelid))
            FROM pg_catalog.pg_attrdef a JOIN rel c ON c.oid=a.adrelid
        UNION ALL SELECT 'type',t.oid::text,to_jsonb(t)
            FROM pg_catalog.pg_type t JOIN scopes n ON n.oid=t.typnamespace
        UNION ALL SELECT 'enum',e.oid::text,to_jsonb(e)
            FROM pg_catalog.pg_enum e JOIN pg_catalog.pg_type t ON t.oid=e.enumtypid JOIN scopes n ON n.oid=t.typnamespace
        UNION ALL SELECT 'index',i.indexrelid::text,to_jsonb(i) ||
            jsonb_build_object('definition',pg_get_indexdef(i.indexrelid))
            FROM pg_catalog.pg_index i JOIN rel c ON c.oid=i.indrelid
        UNION ALL SELECT 'constraint',k.oid::text,to_jsonb(k) ||
            jsonb_build_object('definition',pg_get_constraintdef(k.oid))
            FROM pg_catalog.pg_constraint k JOIN scopes n ON n.oid=k.connamespace
        UNION ALL SELECT 'trigger',t.oid::text,to_jsonb(t) ||
            jsonb_build_object('definition',pg_get_triggerdef(t.oid))
            FROM pg_catalog.pg_trigger t JOIN rel c ON c.oid=t.tgrelid
        UNION ALL SELECT 'policy',p.oid::text,to_jsonb(p) ||
            jsonb_build_object('using',pg_get_expr(p.polqual,p.polrelid),'with_check',pg_get_expr(p.polwithcheck,p.polrelid))
            FROM pg_catalog.pg_policy p JOIN rel c ON c.oid=p.polrelid
        UNION ALL SELECT 'role',r.oid::text,to_jsonb(r)-'rolpassword' FROM pg_catalog.pg_roles r
        UNION ALL SELECT 'membership',m.oid::text,to_jsonb(m) FROM pg_catalog.pg_auth_members m
        UNION ALL SELECT 'default_acl',d.oid::text,to_jsonb(d) FROM pg_catalog.pg_default_acl d
    )
    SELECT kind||':'||identity,source::text FROM objects ORDER BY (kind||':'||identity) COLLATE "C"
""")


def _physical_catalog(connection: Connection) -> dict[str, str]:
    """读取完整物理目录。参数为当前连接，返回原始行文本，重复身份或字段异常时抛装配异常。"""
    result: dict[str, str] = {}
    with _stage("CATALOG"):
        for key, value in connection.execute(_CATALOG).tuples():
            if not isinstance(key, str) or key in result or not isinstance(value, str):
                raise ShadowResearchInstallError("O16 D.2 物理目录身份缺失或重复")
            result[key] = value
    return result


_BY_KIND = {
    "schema": "pg_namespace", "relation": "pg_class", "routine": "pg_proc",
    "column": "pg_class", "default": "pg_attrdef", "type": "pg_type",
    "enum": "pg_enum", "index": "pg_class", "constraint": "pg_constraint",
    "trigger": "pg_trigger", "policy": "pg_policy", "role": "pg_authid",
    "membership": "pg_auth_members", "default_acl": "pg_default_acl",
}
Address: TypeAlias = tuple[int, int, int]
Row: TypeAlias = dict[str, JsonValue]


class CatalogueWitness(TypedDict):
    """物理目录的已绑定对象、依赖和原生表达式。"""

    database_oid: int
    backend_pid: int
    server_version: str
    raw_catalog_keys: dict[str, Address]
    catalog_class_declarations: list[Row]
    native_identities: list[Row]
    pg_depend: list[Row]
    pg_shdepend: list[Row]
    bounded_toast_and_index: list[Row]
    native_expressions: dict[str, list[Row]]
    ordered_acl: dict[str, list[Row]]
    role_slots: list[Row]


_INPUT = """
    SELECT a.classid,a.objid,a.objsubid
    FROM pg_catalog.jsonb_to_recordset(CAST(:addresses_json AS jsonb))
      AS a(classid oid,objid oid,objsubid int)
"""
_CLASS_INFO = text("""
    SELECT c.relname::text AS catalog_class,c.oid AS catalog_class_oid,
           a.attnum,a.attname::text,a.atttypid,a.atttypmod,a.attnotnull,a.attisdropped,
           ns.nspname::text AS type_schema,t.typname::text AS type_name,
           pg_catalog.format_type(a.atttypid,a.atttypmod) AS rendered_type
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace cn ON cn.oid=c.relnamespace
      JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
      LEFT JOIN pg_catalog.pg_type t ON t.oid=a.atttypid
      LEFT JOIN pg_catalog.pg_namespace ns ON ns.oid=t.typnamespace
     WHERE cn.nspname='pg_catalog' AND c.relname::text=ANY(CAST(:classes AS text[])) AND a.attnum>0
     ORDER BY c.relname::text COLLATE "C",a.attnum
""")
_DEPEND = text(f"""
    WITH scoped AS ({_INPUT}),
    whole AS (SELECT classid,objid FROM scoped WHERE objsubid=0)
    SELECT d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,d.refobjsubid,d.deptype
      FROM pg_catalog.pg_depend d
     WHERE (d.classid,d.objid) IN (SELECT * FROM whole)
        OR (d.refclassid,d.refobjid) IN (SELECT * FROM whole)
        OR (d.classid,d.objid,d.objsubid) IN (SELECT * FROM scoped)
        OR (d.refclassid,d.refobjid,d.refobjsubid) IN (SELECT * FROM scoped)
     ORDER BY d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,d.refobjsubid,d.deptype
""")
_SHDEPEND = text(f"""
    WITH scoped AS ({_INPUT}),
    whole AS (SELECT classid,objid FROM scoped WHERE objsubid=0)
    SELECT d.dbid,d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,0 AS refobjsubid,d.deptype
      FROM pg_catalog.pg_shdepend d
     WHERE (d.dbid=0 OR d.dbid=:database_oid)
       AND ((d.classid,d.objid) IN (SELECT * FROM whole)
        OR (d.refclassid,d.refobjid) IN (SELECT * FROM whole)
        OR (d.classid,d.objid,d.objsubid) IN (SELECT * FROM scoped))
     ORDER BY d.dbid,d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,d.deptype
""")
_TOAST = text(f"""
    WITH scoped AS ({_INPUT})
    SELECT c.oid AS owning_relation_oid,t.oid AS toast_oid,t.relnamespace AS toast_namespace_oid,
           i.indexrelid AS index_oid,to_jsonb(t) AS toast_catalog_row,to_jsonb(i) AS index_catalog_row,
           pg_catalog.pg_get_indexdef(i.indexrelid,0,false) AS index_definition
      FROM scoped s
      JOIN pg_catalog.pg_class c ON c.oid=s.objid AND s.classid='pg_catalog.pg_class'::regclass AND s.objsubid=0
      JOIN pg_catalog.pg_class t ON t.oid=c.reltoastrelid
      LEFT JOIN pg_catalog.pg_index i ON i.indrelid=t.oid
     ORDER BY c.oid,i.indexrelid
""")
_NATIVE_IDENTITIES = text(f"""
    WITH addresses AS ({_INPUT})
    SELECT a.classid,pc.relname::text AS catalog_class,a.objid,a.objsubid,
           i.type AS address_type,i.object_names,i.object_args,
           d.type AS display_type,d.schema AS display_schema,d.name AS display_name,d.identity AS display_identity
      FROM addresses a
      JOIN pg_catalog.pg_class pc ON pc.oid=a.classid
      CROSS JOIN LATERAL pg_catalog.pg_identify_object_as_address(a.classid,a.objid,a.objsubid) i
      CROSS JOIN LATERAL pg_catalog.pg_identify_object(a.classid,a.objid,a.objsubid) d
     ORDER BY a.classid,a.objid,a.objsubid
""")
_EXPRESSIONS = {
    "routine": """
        SELECT p.oid,pg_catalog.pg_get_function_identity_arguments(p.oid) AS identity_arguments,
               pg_catalog.pg_get_function_arguments(p.oid) AS arguments,
               pg_catalog.pg_get_function_result(p.oid) AS result,
               CASE WHEN p.prokind<>'a' THEN pg_catalog.pg_get_functiondef(p.oid) END AS definition,
               p.proargdefaults IS NOT NULL AS has_argument_defaults,
               pg_catalog.pg_get_expr(p.proargdefaults,0,false) AS argument_defaults
        FROM pg_catalog.pg_proc p WHERE p.oid=ANY(CAST(:oids AS oid[])) ORDER BY p.oid
    """,
    "index": """
        SELECT i.indexrelid AS oid,i.indrelid,
               pg_catalog.pg_get_indexdef(i.indexrelid,0,false) AS definition,
               pg_catalog.pg_get_expr(i.indexprs,i.indrelid,false) AS expressions,
               pg_catalog.pg_get_expr(i.indpred,i.indrelid,false) AS predicate
        FROM pg_catalog.pg_index i WHERE i.indexrelid=ANY(CAST(:oids AS oid[])) ORDER BY i.indexrelid
    """,
    "type": """
        SELECT t.oid,t.typdefaultbin IS NOT NULL AS has_default_expression,
               pg_catalog.pg_get_expr(t.typdefaultbin,0,false) AS default_expression,
               t.typdefault
        FROM pg_catalog.pg_type t WHERE t.oid=ANY(CAST(:oids AS oid[])) ORDER BY t.oid
    """,
    "trigger": """
        SELECT t.oid,t.tgrelid,t.tgfoid,t.tgconstraint,t.tgtype,t.tgisinternal,
               pg_catalog.quote_ident(t.tgname) AS quoted_name,
               t.tgqual IS NOT NULL AS has_when_expression,
               pg_catalog.encode(pg_catalog.sha256(
                   pg_catalog.convert_to(t.tgqual::text,'UTF8')),'hex') AS raw_when_sha256,
               pg_catalog.pg_get_triggerdef(t.oid,false) AS definition
        FROM pg_catalog.pg_trigger t WHERE t.oid=ANY(CAST(:oids AS oid[])) ORDER BY t.oid
    """,
    "constraint": """
        SELECT c.oid,c.conrelid,c.conbin IS NOT NULL AS has_expression,
               pg_catalog.pg_get_expr(c.conbin,c.conrelid,false) AS expression,
               pg_catalog.pg_get_constraintdef(c.oid,false) AS definition
        FROM pg_catalog.pg_constraint c WHERE c.oid=ANY(CAST(:oids AS oid[])) ORDER BY c.oid
    """,
    "default": """
        SELECT a.oid,a.adrelid,a.adnum,pg_catalog.pg_get_expr(a.adbin,a.adrelid,false) AS definition
        FROM pg_catalog.pg_attrdef a WHERE a.oid=ANY(CAST(:oids AS oid[])) ORDER BY a.oid
    """,
    "policy": """
        SELECT p.oid,p.polrelid,pg_catalog.pg_get_expr(p.polqual,p.polrelid,false) AS using,
               pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid,false) AS with_check
        FROM pg_catalog.pg_policy p WHERE p.oid=ANY(CAST(:oids AS oid[])) ORDER BY p.oid
    """,
}
_ACL_SOURCES = (
    ("pg_namespace", "nspacl", "p.oid", "0"),
    ("pg_class", "relacl", "p.oid", "0"),
    ("pg_attribute", "attacl", "p.attrelid", "p.attnum"),
    ("pg_proc", "proacl", "p.oid", "0"),
    ("pg_type", "typacl", "p.oid", "0"),
    ("pg_default_acl", "defaclacl", "p.oid", "0"),
)
_ACL_CLASS = {"pg_attribute": "pg_class"}
_ROLE_SLOTS = text("""
    WITH bound AS (
        SELECT b.access_kind AS slot,b.login_oid,b.login_name::text AS login_name,b.tenant_id
        FROM dayu_shadow_o16.principal_bindings_v1 b
        UNION ALL
        SELECT 'Q0_PUBLISHER',r.publisher_login_oid,r.publisher_login::text,r.tenant_id
        FROM dayu_fill_source.release_approvals_v1 r
        JOIN dayu_fill_control.producer_config_v1 c
          USING (tenant_id,producer_rule_version,config_version)
        WHERE c.is_current AND c.retired_at IS NULL
    )
    SELECT b.slot,b.login_oid,b.login_name,b.tenant_id::text,r.rolcanlogin,r.rolinherit,
           r.rolsuper,r.rolcreaterole,r.rolcreatedb,r.rolreplication,r.rolbypassrls
    FROM bound b
    JOIN pg_catalog.pg_roles r ON (r.oid,r.rolname::text)=(b.login_oid,b.login_name)
    ORDER BY b.slot COLLATE "C"
""")


def _rows(conn: Connection, sql: str, params: Row) -> list[Row]:
    """执行固定选择查询，把结果转换成可存储证据。"""
    return [dict(row) for row in conn.execute(text(sql), params).mappings()]


def _address_json(addresses: set[Address] | list[Address]) -> str:
    """在 SQL 绑定参数内编码具体物理地址。"""
    return dumps([dict(zip(("classid", "objid", "objsubid"), entry, strict=True)) for entry in sorted(addresses)])


def _native_identities(conn: Connection, addresses: list[Address]) -> list[Row]:
    """批量读取原生身份，逐一保留原生工具无法处理的物理地址和诊断。"""
    if not addresses:
        return []
    try:
        with conn.begin_nested():
            rows: list[Row] = [dict(row) for row in conn.execute(
                _NATIVE_IDENTITIES, {"addresses_json": _address_json(addresses)},
            ).mappings()]
    except DBAPIError as exc:
        if len(addresses) == 1:
            classid, objid, objsubid = addresses[0]
            catalog_class = conn.execute(text("""
                SELECT relname::text FROM pg_catalog.pg_class WHERE oid=:classid
            """), {"classid": classid}).scalar_one_or_none()
            return [{
                "classid": classid, "objid": objid, "objsubid": objsubid,
                "catalog_class": catalog_class, "status": "NATIVE_ADDRESS_QUERY_REFUSED",
                "sqlstate": getattr(exc.orig, "sqlstate", None),
            }]
        center = len(addresses) // 2
        return _native_identities(conn, addresses[:center]) + _native_identities(conn, addresses[center:])
    indexed = {(r["classid"], r["objid"], r["objsubid"]): r for r in rows}
    _require(len(rows) == len(indexed), "NATIVE_ADDRESS_DUPLICATE")
    result: list[Row] = []
    for address in addresses:
        row = indexed.get(address)
        if row is None:
            result.append({"classid": address[0], "objid": address[1], "objsubid": address[2],
                           "status": "NATIVE_ADDRESS_EMPTY"})
            continue
        status = "NATIVE_IDENTIFIED" if all(row[key] is not None for key in (
            "address_type", "object_names", "object_args",
        )) else "NATIVE_ADDRESS_INCOMPLETE"
        result.append(row | {"status": status})
    return result


def _acl_rows(conn: Connection, by_class: dict[str, int], addresses_json: str) -> dict[str, list[Row]]:
    """保留 NULL、空数组及实际 aclitem 顺序，并提供逐 item 物理授权边。"""
    values: dict[str, list[Row]] = {}
    for relation, field, objid, subid in _ACL_SOURCES:
        classid = by_class[_ACL_CLASS.get(relation, relation)]
        sql = f"""
            WITH scoped AS ({_INPUT})
            SELECT {objid} AS objid,{subid} AS objsubid,p.{field} IS NULL AS is_null,
                   ARRAY(SELECT item::text FROM pg_catalog.unnest(p.{field}) WITH ORDINALITY u(item,idx)
                         ORDER BY idx) AS ordered_text,
                   ARRAY(SELECT jsonb_build_object('item_ordinal',u.idx,'item',u.item::text,
                       'grantor',a.grantor,'grantee',a.grantee,'privilege_type',a.privilege_type,
                       'is_grantable',a.is_grantable)
                     FROM pg_catalog.unnest(p.{field}) WITH ORDINALITY u(item,idx)
                     CROSS JOIN LATERAL pg_catalog.aclexplode(ARRAY[u.item]::aclitem[]) a
                     ORDER BY u.idx,a.privilege_type COLLATE "C") AS per_item_privileges
              FROM pg_catalog.{relation} p
              JOIN scoped s ON s.classid=:classid AND (s.objid,s.objsubid)=({objid},{subid})
             ORDER BY objid,objsubid
        """
        with _stage(f"ORDERED_ACL_{field.upper()}"):
            values[field] = _rows(conn, sql, {"addresses_json": addresses_json, "classid": classid})
    return values


def _witness(conn: Connection, raw: dict[str, str]) -> CatalogueWitness:
    """在原快照连接读取独立 typed 地址、依赖、原生表达式、声明和授权。"""
    _, database_oid, pid, version = _identity(conn)
    _require(version == "160014", "WITNESS_POSTGRESQL_VERSION_DRIFT")
    declarations: list[Row] = [dict(row) for row in conn.execute(_CLASS_INFO, {"classes": sorted(
        set(_BY_KIND.values()) | {"pg_attribute", "pg_index", "pg_roles", "pg_depend", "pg_shdepend"}
    )}).mappings()]
    by_class: dict[str, int] = {}
    for row in declarations:
        name, classid = row["catalog_class"], row["catalog_class_oid"]
        _require(isinstance(name, str) and isinstance(classid, int), "CATALOG_CLASS_INVALID")
        assert isinstance(name, str) and isinstance(classid, int)
        by_class[name] = classid
    addresses: dict[str, Address] = {}
    by_kind: dict[str, list[int]] = {kind: [] for kind in _EXPRESSIONS}
    for key in raw:
        kind, oid_text, *sub = key.split(":")
        _require(kind in _BY_KIND and len(sub) == (1 if kind == "column" else 0),
                          f"UNHANDLED_CATALOG_KEY:{key}")
        oid = int(oid_text)
        addresses[key] = by_class[_BY_KIND[kind]], oid, int(sub[0]) if sub else 0
        if kind in by_kind:
            by_kind[kind].append(oid)
    scoped = set(addresses.values())
    toast: list[Row] = [dict(row) for row in conn.execute(
        _TOAST, {"addresses_json": _address_json(scoped)},
    ).mappings()]
    anchored = set(scoped)
    for row in toast:
        for column in ("toast_oid", "index_oid"):
            oid = row[column]
            _require(isinstance(oid, int) and oid > 0, "TOAST_PHYSICAL_IDENTITY_INVALID")
            assert isinstance(oid, int)
            anchored.add((by_class["pg_class"], oid, 0))
    params: Row = {"addresses_json": _address_json(anchored), "database_oid": database_oid}
    depend: list[Row] = [dict(row) for row in conn.execute(_DEPEND, params).mappings()]
    shared_depend: list[Row] = [dict(row) for row in conn.execute(_SHDEPEND, params).mappings()]
    endpoints = set(anchored)
    for row in (*depend, *shared_depend):
        for prefix in ("", "ref"):
            entry = tuple(row[prefix + field] for field in ("classid", "objid", "objsubid"))
            _require(all(isinstance(value, int) for value in entry), "EDGE_ADDRESS_INVALID")
            first, second, third = entry
            assert isinstance(first, int) and isinstance(second, int) and isinstance(third, int)
            endpoints.add((first, second, third))
    roles: list[Row] = [dict(row) for row in conn.execute(_ROLE_SLOTS).mappings()]
    _require({cast(str, r["slot"]) for r in roles} == {"Q0_PUBLISHER", "R21_REVIEW", "O16_RUN"}
                      and len(roles) == len({cast(int, r["login_oid"]) for r in roles}) == 3
                      and len({cast(str, r["tenant_id"]) for r in roles}) == 1, "NATIVE_ROLE_SLOT_INVALID")
    native = _native_identities(conn, sorted(endpoints - {(0, 0, 0)}))
    if (0, 0, 0) in endpoints:
        native.append({"classid": 0, "objid": 0, "objsubid": 0, "status": "ZERO_ADDRESS_SENTINEL"})
    _require({(cast(int, r["classid"]), cast(int, r["objid"]), cast(int, r["objsubid"])) for r in native} == endpoints,
                      "NATIVE_ENDPOINT_COVERAGE_MISMATCH")
    native_classes = {name for row in native if isinstance(name := row.get("catalog_class"), str)}
    extra_classes = sorted(native_classes - by_class.keys())
    if extra_classes:
        declarations += [dict(row) for row in conn.execute(_CLASS_INFO, {"classes": extra_classes}).mappings()]
    expressions = {kind: _rows(conn, sql, {"oids": list[JsonValue](by_kind[kind])}) for kind, sql in _EXPRESSIONS.items()}
    for kind, rows in expressions.items():
        _require(len(rows) == len(by_kind[kind]) and {cast(int, r["oid"]) for r in rows} == set(by_kind[kind]),
                          f"EXPRESSION_SCOPE_MISMATCH:{kind}")
    return {
        "database_oid": database_oid, "backend_pid": pid, "server_version": version,
        "raw_catalog_keys": addresses, "catalog_class_declarations": declarations,
        "native_identities": native, "pg_depend": depend, "pg_shdepend": shared_depend,
        "bounded_toast_and_index": toast,
        "native_expressions": expressions, "ordered_acl": _acl_rows(conn, by_class, _address_json(scoped)),
        "role_slots": roles,
    }
