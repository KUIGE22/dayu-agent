"""PG16.14 全库十六组声明目录采集器。

Craw 保留声明目录全字段，Clogical 仅按 PG 外键 schema 解析 OID；数字常量不整体替换。
未知对象地址/表达式节点或尚不能安全采集的潜在写类一律阻断。密码列从不查询。
采集者必须在独占部署窗口持有原迁移锁；本模块不授予部署许可，也不执行原 SQL。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Literal

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from dayu.investment.storage.q60_formal.identity import (
    CatalogEntry, CatalogError, CatalogSnapshot, array, canonical, integer, record, text,
)

PG_VERSION = "160014"
_CORE_OID_LIMIT = 16384
_PG_CATALOG_NAMESPACE_OID = 11
# 十六组均扫描全库/相关集群，不按 dayu 前缀裁剪。统计数据不是声明目录。
CATALOG_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("namespace", ("pg_namespace",)),
    ("relation", ("pg_class", "pg_attribute", "pg_attrdef", "pg_sequence")),
    ("type", ("pg_type", "pg_enum", "pg_range")),
    ("constraint", ("pg_constraint",)),
    ("index", ("pg_index", "pg_am", "pg_opclass", "pg_opfamily", "pg_amop", "pg_amproc")),
    ("routine", ("pg_proc", "pg_aggregate")),
    ("binding", ("pg_language", "pg_cast", "pg_operator", "pg_conversion", "pg_transform", "pg_collation")),
    ("trigger", ("pg_trigger", "pg_event_trigger")),
    ("policy", ("pg_policy",)),
    ("rule", ("pg_rewrite",)),
    ("partition", ("pg_inherits", "pg_partitioned_table")),
    ("security", ("pg_roles", "pg_auth_members", "pg_default_acl", "pg_init_privs", "pg_seclabel",
                  "pg_shseclabel", "pg_db_role_setting", "pg_parameter_acl")),
    ("dependency", ("pg_depend", "pg_shdepend")),
    ("extension", ("pg_extension",)),
    ("environment", ("pg_database", "pg_tablespace")),
    ("other", ("pg_foreign_data_wrapper", "pg_foreign_server", "pg_user_mapping", "pg_foreign_table",
               "pg_publication", "pg_publication_namespace", "pg_publication_rel", "pg_subscription",
               "pg_subscription_rel", "pg_largeobject_metadata", "pg_largeobject", "pg_ts_config",
               "pg_ts_config_map", "pg_ts_dict", "pg_ts_parser", "pg_ts_template", "pg_statistic_ext",
               "pg_replication_origin", "pg_description", "pg_shdescription")),
)
_CATALOGS = tuple(catalog for _group, catalogs in CATALOG_GROUPS for catalog in catalogs)
# 这些类别可能携带凭据或无法复现的二进制数据；任何非空状态在读行前就拒绝。
_ZERO_CATALOGS = frozenset(("pg_foreign_data_wrapper", "pg_foreign_table", "pg_foreign_server", "pg_user_mapping", "pg_subscription", "pg_subscription_rel",
                            "pg_largeobject", "pg_largeobject_metadata", "pg_replication_origin"))
_ROLE_COLUMNS = ("oid", "rolname", "rolsuper", "rolinherit", "rolcreaterole", "rolcreatedb", "rolcanlogin",
                 "rolreplication", "rolconnlimit", "rolvaliduntil", "rolbypassrls", "rolconfig")
_OID_TYPES = frozenset(("oid", "regproc", "regprocedure", "regclass", "regtype", "regnamespace", "regrole"))
_OID_ARRAY_TYPES = frozenset(("_oid", "oidvector"))
_POLYMORPHIC = frozenset(("pg_depend", "pg_shdepend", "pg_description", "pg_shdescription",
                         "pg_seclabel", "pg_shseclabel", "pg_init_privs"))
_ROW_KEYS: dict[str, tuple[str, ...]] = {
    "pg_attribute": ("attrelid", "attnum"), "pg_index": ("indexrelid",),
    "pg_sequence": ("seqrelid",), "pg_aggregate": ("aggfnoid",), "pg_range": ("rngtypid",),
    "pg_inherits": ("inhrelid", "inhseqno"), "pg_partitioned_table": ("partrelid",),
    "pg_db_role_setting": ("setdatabase", "setrole"), "pg_foreign_table": ("ftrelid",),
    "pg_ts_config_map": ("mapcfg", "maptokentype", "mapseqno"),
}
_PHYSICAL_CLASS_FIELDS = frozenset(("relfilenode", "relpages", "reltuples", "relallvisible", "relfrozenxid", "relminmxid"))
# Clogical 去除的仅是明确的物理状态；Craw 同实例比较仍逐字段强制不变。
_GUCS = ("server_version_num", "server_encoding", "client_encoding", "TimeZone",
         "search_path", "standard_conforming_strings", "check_function_bodies", "default_table_access_method",
         "default_tablespace", "default_toast_compression", "default_transaction_isolation", "row_security",
         "session_replication_role", "transform_null_equals", "backslash_quote", "xmloption")
_ACL_SPECS: dict[str, tuple[str, str, str]] = {
    "pg_class": ("relacl", "relowner", "CASE WHEN r.relkind='S' THEN 's' ELSE 'r' END"),
    "pg_proc": ("proacl", "proowner", "'f'"), "pg_namespace": ("nspacl", "nspowner", "'n'"),
    "pg_type": ("typacl", "typowner", "'T'"), "pg_database": ("datacl", "datdba", "'d'"),
    "pg_language": ("lanacl", "lanowner", "'l'"), "pg_tablespace": ("spcacl", "spcowner", "'t'"),
    "pg_foreign_data_wrapper": ("fdwacl", "fdwowner", "'F'"),
}
# PG16 node tree 的字段声明。未知 tag 或新字段拒绝，绝不猜测哪个数字像 OID。
_NODE_FIELDS: dict[str, str] = {
    "VAR": "varno varattno vartype vartypmod varcollid varnullingrels varlevelsup varnosyn varattnosyn location",
    "CONST": "consttype consttypmod constcollid constlen constbyval constisnull location constvalue",
    "FUNCEXPR": "funcid funcresulttype funcretset funcvariadic funcformat funccollid inputcollid args location",
    "OPEXPR": "opno opfuncid opresulttype opretset opcollid inputcollid args location",
    "DISTINCTEXPR": "opno opfuncid opresulttype opretset opcollid inputcollid args location",
    "NULLIFEXPR": "opno opfuncid opresulttype opretset opcollid inputcollid args location",
    "SCALARARRAYOPEXPR": "opno opfuncid hashfuncid negfuncid useOr inputcollid args location",
    "BOOLEXPR": "boolop args location", "NULLTEST": "arg nulltesttype argisrow location",
    "BOOLEANTEST": "arg booltesttype location", "RELABELTYPE": "arg resulttype resulttypmod resultcollid relabelformat location",
    "COERCEVIAIO": "arg resulttype resultcollid coerceformat location",
    "COERCETODOMAIN": "arg resulttype resulttypmod resultcollid coercionformat location",
    "COLLATEEXPR": "arg collOid location", "ARRAYEXPR": "array_typeid array_collid element_typeid elements multidims location",
    "SQLVALUEFUNCTION": "op type typmod location", "COALESCEEXPR": "coalescetype coalescecollid args location",
    "CASEEXPR": "casetype casecollid arg args defresult location", "CASEWHEN": "expr result location",
    "CASETESTEXPR": "typeId typeMod collation", "PARAM": "paramkind paramid paramtype paramtypmod paramcollid location",
    "PARTITIONBOUNDSPEC": "strategy is_default modulus remainder listdatums lowerdatums upperdatums location",
    "PARTITIONRANGEDATUM": "kind value location",
    "QUERY": "commandType querySource canSetTag utilityStmt resultRelation hasAggs hasWindowFuncs hasTargetSRFs hasSubLinks hasDistinctOn hasRecursive hasModifyingCTE hasForUpdate hasRowSecurity isReturn cteList rtable rteperminfos jointree mergeActionList mergeUseOuterJoin targetList override onConflict returningList groupClause groupDistinct groupingSets havingQual windowClause distinctClause sortClause limitOffset limitCount limitOption rowMarks setOperations constraintDeps withCheckOptions stmt_location stmt_len",
    "RANGETBLENTRY": "alias eref rtekind relid relkind rellockmode tablesample perminfoindex subquery security_barrier jointype joinmergedcols joinaliasvars joinleftcols joinrightcols join_using_alias functions funcordinality tablefunc values_lists ctename ctelevelsup self_reference coltypes coltypmods colcollations enrname enrtuples lateral inh inFromCl securityQuals",
    "RTEPERMISSIONINFO": "relid inh requiredPerms checkAsUser selectedCols insertedCols updatedCols",
    "ALIAS": "aliasname colnames", "FROMEXPR": "fromlist quals", "RANGETBLREF": "rtindex",
    "TARGETENTRY": "expr resno resname ressortgroupref resorigtbl resorigcol resjunk",
    "JOINEXPR": "jointype isNatural larg rarg usingClause join_using_alias quals alias rtindex",
    "SORTGROUPCLAUSE": "tleSortGroupRef eqop sortop nulls_first hashable",
    "SUBLINK": "subLinkType subLinkId testexpr operName subselect location",
    "ROWEXPR": "args row_typeid row_format colnames location",
    "FIELDSELECT": "arg fieldnum resulttype resulttypmod resultcollid",
    "MINMAXEXPR": "minmaxtype minmaxcollid inputcollid op args location",
    "AGGREF": "aggfnoid aggtype aggcollid inputcollid aggtranstype aggargtypes aggdirectargs args aggorder aggdistinct aggfilter aggstar aggvariadic aggkind agglevelsup aggsplit aggno aggtransno location",
    "NEXTVALUEEXPR": "seqid typeId", "COERCETODOMAINVALUE": "typeId typeMod collation location",
}
_NODE_REFERENCES: dict[str, str] = {
    "vartype": "pg_type", "varcollid": "pg_collation", "consttype": "pg_type", "constcollid": "pg_collation",
    "funcid": "pg_proc", "funcresulttype": "pg_type", "funccollid": "pg_collation", "inputcollid": "pg_collation",
    "opno": "pg_operator", "opfuncid": "pg_proc", "opresulttype": "pg_type", "opcollid": "pg_collation",
    "hashfuncid": "pg_proc", "negfuncid": "pg_proc", "resulttype": "pg_type", "resultcollid": "pg_collation",
    "collOid": "pg_collation", "array_typeid": "pg_type", "array_collid": "pg_collation", "element_typeid": "pg_type",
    "type": "pg_type", "coalescetype": "pg_type", "coalescecollid": "pg_collation", "casetype": "pg_type",
    "casecollid": "pg_collation", "typeId": "pg_type", "collation": "pg_collation", "paramtype": "pg_type",
    "paramcollid": "pg_collation", "seqid": "pg_class", "relid": "pg_class", "resorigtbl": "pg_class",
    "checkAsUser": "pg_roles", "eqop": "pg_operator", "sortop": "pg_operator", "row_typeid": "pg_type",
    "minmaxtype": "pg_type", "minmaxcollid": "pg_collation", "aggfnoid": "pg_proc", "aggtype": "pg_type",
    "aggcollid": "pg_collation", "aggtranstype": "pg_type",
}
_NODE_ARRAY_REFERENCES = {"constraintDeps": "pg_constraint", "coltypes": "pg_type",
                          "colcollations": "pg_collation", "aggargtypes": "pg_type"}
_RTE_COMMON_FIELDS = frozenset("alias eref rtekind lateral inh inFromCl securityQuals".split())
_REG_DATUM_CATALOGS = {24: "pg_proc", 2202: "pg_proc", 2203: "pg_operator", 2204: "pg_operator",
                       2205: "pg_class", 2206: "pg_type", 3734: "pg_ts_config", 3769: "pg_ts_dict",
                       4089: "pg_namespace", 4096: "pg_roles", 4191: "pg_collation"}
_DATUM_OID_BYTES = 4
_DATUM_BYVAL_BYTES = 8
_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|(?:\\.|[^\s{}()\[\]\"\\])+|[{}()\[\]]')


@dataclass(frozen=True)
class ForeignKey:
    """PG16 自描述外键字段；仅 oid 主键引用需要跨实例替换。"""

    catalog: str
    column: str
    target: str
    multiple: bool


def _read_json(connection: Connection, sql: str) -> list[JsonValue]:
    """参数为受控连接和固定 SELECT；返回严格 JSON 行；SQL/形状错误传播。"""
    result: list[JsonValue] = []
    for row in connection.exec_driver_sql(sql):
        result.append(json.loads(text(row[0])))
    return result


def _catalog_schema(connection: Connection) -> dict[str, dict[str, str]]:
    """参数为连接；返回声明目录的完整字段类型；查询失败传播。"""
    rows = _read_json(connection, """SELECT jsonb_build_object('catalog',c.relname,'column',a.attname,'type',t.typname)::text
      FROM pg_catalog.pg_class c JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
      JOIN pg_catalog.pg_type t ON t.oid=a.atttypid
      WHERE c.relnamespace='pg_catalog'::regnamespace AND a.attnum>0 AND NOT a.attisdropped""")
    result: dict[str, dict[str, str]] = {catalog: {} for catalog in _CATALOGS}
    for value in rows:
        row = record(value)
        catalog, column = text(row["catalog"]), text(row["column"])
        if catalog in result and (catalog != "pg_roles" or column in _ROLE_COLUMNS):
            result[catalog][column] = text(row["type"])
    return result


def _foreign_keys(connection: Connection) -> tuple[ForeignKey, ...]:
    """参数为 PG16 连接；返回精确单列 OID 引用 schema；读取失败传播。"""
    rows = _read_json(connection, """SELECT jsonb_build_object('catalog',fktable::text,'columns',fkcols,
       'target',pktable::text,'target_columns',pkcols,'multiple',is_array)::text
       FROM pg_catalog.pg_get_catalog_foreign_keys()""")
    result: list[ForeignKey] = []
    for value in rows:
        row = record(value)
        if row["target_columns"] == ["oid"] and len(array(row["columns"])) == 1:
            result.append(ForeignKey(text(row["catalog"]), text(array(row["columns"])[0]),
                                     "pg_roles" if row["target"] == "pg_authid" else text(row["target"]),
                                     row["multiple"] is True))
    return tuple(result)


def _raw_rows(connection: Connection, schema: dict[str, dict[str, str]]) -> dict[str, list[dict[str, JsonValue]]]:
    """参数为连接和字段 schema；返回十六组全字段原行；秘密类别非空或未知字段引用抛 CatalogError。"""
    result: dict[str, list[dict[str, JsonValue]]] = {}
    for catalog in _CATALOGS:
        if catalog in _ZERO_CATALOGS and connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog." + catalog + ")").scalar_one() is True:
            raise CatalogError("Q60_CATALOG_UNSUPPORTED_NONEMPTY:" + catalog)
        columns = schema[catalog]
        # pg_roles 用显式白名单，整个调用链从不读取 rolpassword 或 pg_authid 行。
        expressions: list[str] = []
        for column, kind in columns.items():
            expression = 'r."' + column + '"'
            if kind in _OID_TYPES:
                expression += "::oid::bigint"
            elif kind in _OID_ARRAY_TYPES:
                expression += "::oid[]::bigint[]"
            expressions.extend(("'" + column + "'", expression))
        where = ""
        if catalog == "pg_shdepend":
            where = " WHERE r.dbid IN (0,(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()))"
        sql = "SELECT jsonb_build_object(" + ",".join(expressions) + ")::text FROM pg_catalog." + catalog + " r" + where
        result[catalog] = [record(row) for row in _read_json(connection, sql)]
    return result


def _addresses(connection: Connection, rows: dict[str, list[dict[str, JsonValue]]]) -> dict[tuple[str, int], str]:
    """参数为连接和原行；返回双向唯一对象身份表，包含 TOAST/数组/行类型；未知或重复身份抛 CatalogError。"""
    result: dict[tuple[str, int], str] = {}
    for catalog, values in rows.items():
        for row in values:
            if "oid" not in row:
                continue
            oid = integer(row["oid"])
            if oid < _CORE_OID_LIMIT:
                result[(catalog, oid)] = canonical([catalog, "core", oid])
            else:
                # pg_identify_object 的 identity 保留 schema、完整重载输入签名与子对象归属。
                identifier: JsonValue = connection.exec_driver_sql(
                    "SELECT jsonb_build_array(type,schema,name,identity)::text FROM pg_catalog.pg_identify_object(%s::regclass,%s::oid,0)",
                    ("pg_catalog.pg_authid" if catalog == "pg_roles" else "pg_catalog." + catalog, oid)).scalar_one()
                result[(catalog, oid)] = canonical([catalog, json.loads(text(identifier))])
    # TOAST 名中嵌有实例 OID；只按实际父链接映射，不能按名字猜测或忽略。
    for row in rows["pg_class"]:
        toast_oid = integer(row["reltoastrelid"])
        if toast_oid:
            result[("pg_class", toast_oid)] = canonical(["toast", result[("pg_class", integer(row["oid"]))]])
    for index in rows["pg_index"]:
        parent = result[("pg_class", integer(index["indrelid"]))]
        if json.loads(parent)[0] == "toast":
            result[("pg_class", integer(index["indexrelid"]))] = canonical(["toast-index", parent])
    for row in rows["pg_trigger"]:
        if row["tgisinternal"] is True and row["tgconstraint"] != 0:
            result[("pg_trigger", integer(row["oid"]))] = canonical([
                "constraint-trigger", result[("pg_constraint", integer(row["tgconstraint"]))],
                result[("pg_class", integer(row["tgrelid"]))],
                result[("pg_proc", integer(row["tgfoid"]))], row["tgtype"],
            ])
    for row in rows["pg_type"]:
        oid, relation = integer(row["oid"]), integer(row["typrelid"])
        if oid >= _CORE_OID_LIMIT and relation:
            result[("pg_type", oid)] = canonical(["rowtype", result[("pg_class", relation)]])
    for row in rows["pg_type"]:
        array_oid = integer(row["typarray"])
        if array_oid >= _CORE_OID_LIMIT:
            result[("pg_type", array_oid)] = canonical(["array", result[("pg_type", integer(row["oid"]))]])
    if len(set(result.values())) != len(result):
        raise CatalogError("Q60_CATALOG_AMBIGUOUS_ADDRESS")
    return result


def _reference(addresses: dict[tuple[str, int], str], catalog: str, value: JsonValue) -> JsonValue:
    """参数为地址表、目标目录及原 OID；返回逻辑身份或零；未解析地址抛 CatalogError。"""
    oid = integer(value)
    if oid == 0:
        return 0
    try:
        return addresses[(catalog, oid)]
    except KeyError as error:
        raise CatalogError(f"Q60_CATALOG_UNRESOLVED_ADDRESS:{catalog}:{oid}") from error


def _project_oid_datum(tokens: list[str], position: int, datum_type: int,
                       addresses: dict[tuple[str, int], str]) -> tuple[str, int]:
    """参数为原 token、Datum 起点、reg* 类型及地址表；返回逻辑值和末 token 位置；未知存储形状抛 CatalogError。"""
    if tokens[position] == "<>":
        return "<>", position
    size = int(tokens[position])
    if size != _DATUM_OID_BYTES or tokens[position + 1] != "[":
        raise CatalogError("Q60_CATALOG_OID_DATUM_SHAPE")
    end = position + 2
    while end < len(tokens) and tokens[end] != "]":
        end += 1
    data = [int(item) for item in tokens[position + 2:end]]
    if end == len(tokens) or len(data) != _DATUM_BYVAL_BYTES or any(data[_DATUM_OID_BYTES:]) or any(not 0 <= item < 256 for item in data):
        raise CatalogError("Q60_CATALOG_OID_DATUM_SHAPE")
    # 已固定 PG16 的 64-bit little-endian 构建；只按 reg* 类型解释低四字节，高位继续保留。
    oid = int.from_bytes(bytes(data[:_DATUM_OID_BYTES]), "little")
    datum: dict[str, JsonValue] = {"size": size, "padding": list(data[_DATUM_OID_BYTES:]),
                                   "address": _reference(addresses, _REG_DATUM_CATALOGS[datum_type], oid)}
    return canonical(datum), end


def project_node_tree(value: str, addresses: dict[tuple[str, int], str]) -> str:
    """参数为 PG16 原 node tree 和 OID 表；返回仅按声明字段映射的树；未知 tag/字段、OID 常量或语法抛 CatalogError。"""
    tokens = _TOKEN.findall(value)
    stack: list[tuple[str, set[str]]] = []
    result: list[str] = []
    position = 0
    constant_types: dict[int, int] = {}
    while position < len(tokens):
        token = tokens[position]
        if token == "{":
            position += 1
            if position == len(tokens):
                raise CatalogError("Q60_CATALOG_NODE_SHAPE")
            tag = tokens[position]
            if tag not in _NODE_FIELDS:
                raise CatalogError("Q60_CATALOG_UNKNOWN_NODE:" + tag)
            stack.append((tag, set()))
            result.extend(("{", tag))
        elif token == "}":
            if not stack:
                raise CatalogError("Q60_CATALOG_NODE_SHAPE")
            tag, seen = stack.pop()
            if (tag != "RANGETBLENTRY" and seen != set(_NODE_FIELDS[tag].split())) or (tag == "RANGETBLENTRY" and not _RTE_COMMON_FIELDS <= seen):
                raise CatalogError("Q60_CATALOG_NODE_FIELDS:" + tag)
            result.append(token)
        elif token.startswith(":"):
            if not stack:
                raise CatalogError("Q60_CATALOG_NODE_SHAPE")
            field = token[1:]
            tag, seen = stack[-1]
            if field in seen or field not in _NODE_FIELDS[tag].split():
                raise CatalogError("Q60_CATALOG_UNKNOWN_NODE_FIELD:" + tag + ":" + field)
            seen.add(field)
            result.append(token)
            if field in _NODE_ARRAY_REFERENCES:
                position += 1
                if tokens[position] == "<>":
                    result.append("<>")
                else:
                    if tokens[position:position + 2] != ["(", "o"]:
                        raise CatalogError("Q60_CATALOG_NODE_OID_LIST")
                    position += 2
                    values: list[JsonValue] = []
                    while position < len(tokens) and tokens[position] != ")":
                        values.append(_reference(addresses, _NODE_ARRAY_REFERENCES[field], int(tokens[position])))
                        position += 1
                    result.append(canonical(values))
            elif tag == "CONST" and field == "constvalue" and constant_types.get(len(stack)) in _REG_DATUM_CATALOGS:
                datum_type = constant_types[len(stack)]
                projected, position = _project_oid_datum(tokens, position + 1, datum_type, addresses)
                result.append(projected)
            elif field in _NODE_REFERENCES:
                position += 1
                oid = int(tokens[position])
                # reg* 常量或用户复合 Datum 中可嵌入 OID；未实现二进制 Datum 解码时拒绝。
                if tag == "CONST" and field == "consttype" and (oid >= _CORE_OID_LIMIT or oid == 26):
                    raise CatalogError("Q60_CATALOG_OID_DATUM_UNSUPPORTED")
                if tag == "CONST" and field == "consttype":
                    constant_types[len(stack)] = oid
                result.append(canonical(_reference(addresses, _NODE_REFERENCES[field], oid)))
        else:
            result.append(token)
        position += 1
    if stack:
        raise CatalogError("Q60_CATALOG_NODE_SHAPE")
    return " ".join(result)


def _logical_row(catalog: str, row: dict[str, JsonValue], schema: dict[str, str],
                 references: tuple[ForeignKey, ...], addresses: dict[tuple[str, int], str],
                 catalog_oids: dict[int, str]) -> dict[str, JsonValue]:
    """参数为原行及明确引用 schema；返回精确结构描述；未知 OID/表达式抛 CatalogError。"""
    result = dict(row)
    mapped: set[str] = set()
    if "oid" in result:
        result["oid"] = _reference(addresses, catalog, result["oid"])
        mapped.add("oid")
    for foreign in references:
        if foreign.catalog != catalog:
            continue
        value = row[foreign.column]
        result[foreign.column] = (None if value is None else
                                  [_reference(addresses, foreign.target, child) for child in array(value)]
                                  if foreign.multiple else _reference(addresses, foreign.target, value))
        mapped.add(foreign.column)
    if catalog in _POLYMORPHIC:
        class_field = "classid" if catalog in ("pg_depend", "pg_shdepend") else "classoid"
        obj_field = "objid" if class_field == "classid" else "objoid"
        target = catalog_oids[integer(row[class_field])]
        result[obj_field] = _reference(addresses, target, row[obj_field])
        mapped.add(obj_field)
        if catalog in ("pg_depend", "pg_shdepend"):
            result["refobjid"] = _reference(addresses, catalog_oids[integer(row["refclassid"])], row["refobjid"])
            mapped.add("refobjid")
    for column, kind in schema.items():
        if kind in _OID_TYPES | _OID_ARRAY_TYPES and column not in mapped:
            if catalog == "pg_class" and column in _PHYSICAL_CLASS_FIELDS:
                continue
            raise CatalogError("Q60_CATALOG_UNDECLARED_OID:" + catalog + ":" + column)
        if kind == "pg_node_tree" and row[column] is not None:
            # 核心节点 OID 为固定 bootstrap 地址；核心全行仍在快照中精确比较。
            is_core = "oid" in row and integer(row["oid"]) < _CORE_OID_LIMIT
            result[column] = row[column] if is_core else project_node_tree(text(row[column]), addresses)
    if catalog == "pg_class":
        for column in _PHYSICAL_CLASS_FIELDS:
            del result[column]
        if json.loads(text(result["oid"]))[0] in ("toast", "toast-index"):
            result["relname"] = result["oid"]
    if catalog == "pg_trigger" and row["tgisinternal"] is True and row["tgconstraint"] != 0:
        result["tgname"] = result["oid"]
    return result


def _row_identity(catalog: str, row: dict[str, JsonValue]) -> str:
    """参数为完整逻辑行；返回稳定唯一身份；未声明的无 oid 类别用完整关系行身份，重复由快照拒绝。"""
    if "oid" in row:
        return text(row["oid"])
    if catalog in _ROW_KEYS:
        return canonical([row[column] for column in _ROW_KEYS[catalog]])
    return canonical(row)


def _effective_acls(connection: Connection, addresses: dict[tuple[str, int], str], catalog_oids: dict[int, str]) -> tuple[CatalogEntry, ...]:
    """参数为连接和身份表；返回含默认授权、grantor/PUBLIC/可转授的展开 ACL；查询及未解析身份错误传播。"""
    result: list[CatalogEntry] = []
    for catalog, (acl, owner, kind) in _ACL_SPECS.items():
        sql = ("SELECT jsonb_build_object('oid',r.oid::bigint,'grantor',a.grantor::bigint,'grantee',a.grantee::bigint,"
               "'privilege',a.privilege_type,'grantable',a.is_grantable)::text FROM pg_catalog." + catalog + " r "
               "CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(r." + acl + ",pg_catalog.acldefault((" + kind + ")::\"char\",r." + owner + "))) a")
        for value in _read_json(connection, sql):
            row = record(value)
            row["object"] = _reference(addresses, catalog, row.pop("oid"))
            for column in ("grantor", "grantee"):
                row[column] = "PUBLIC" if row[column] == 0 else _reference(addresses, "pg_roles", row[column])
            result.append(CatalogEntry("effective_acl", canonical([catalog, row]), canonical(row)))
    # 列 ACL 没有对象默认 ACL；空和 NULL 的区别另由原 pg_attribute 行保存。
    for value in _read_json(connection, """SELECT jsonb_build_object('relation',r.attrelid::bigint,'attnum',r.attnum,
      'grantor',a.grantor::bigint,'grantee',a.grantee::bigint,'privilege',a.privilege_type,'grantable',a.is_grantable)::text
      FROM pg_catalog.pg_attribute r CROSS JOIN LATERAL pg_catalog.aclexplode(r.attacl) a"""):
        row = record(value)
        row["relation"] = _reference(addresses, "pg_class", row["relation"])
        for column in ("grantor", "grantee"):
            row[column] = "PUBLIC" if row[column] == 0 else _reference(addresses, "pg_roles", row[column])
        result.append(CatalogEntry("effective_acl", canonical(["column", row]), canonical(row)))
    for catalog, column in (("pg_default_acl", "defaclacl"), ("pg_parameter_acl", "paracl"), ("pg_init_privs", "initprivs")):
        address = ("'object_class',r.classoid::bigint,'object_oid',r.objoid::bigint,'subobject',r.objsubid,'privtype',r.privtype,"
                   if catalog == "pg_init_privs" else "'object_oid',r.oid::bigint,")
        sql = ("SELECT jsonb_build_object(" + address + "'grantor',a.grantor::bigint,'grantee',a.grantee::bigint,"
               "'privilege',a.privilege_type,'grantable',a.is_grantable)::text FROM pg_catalog." + catalog + " r "
               "CROSS JOIN LATERAL pg_catalog.aclexplode(r." + column + ") a")
        for value in _read_json(connection, sql):
            row = record(value)
            target = catalog_oids[integer(row.pop("object_class"))] if catalog == "pg_init_privs" else catalog
            row["object"] = _reference(addresses, target, row.pop("object_oid"))
            for field in ("grantor", "grantee"):
                row[field] = "PUBLIC" if row[field] == 0 else _reference(addresses, "pg_roles", row[field])
            result.append(CatalogEntry("effective_acl", canonical([catalog, row]), canonical(row)))
    return tuple(sorted(result))


def _assert_exclusive_window(connection: Connection) -> None:
    """参数为原根连接；刷新后核对全集群没有第二个客户端，返回无；非独占或查询失败抛异常。"""
    # READ COMMITTED 不刷新 PG 的进程统计快照；必须显式丢弃缓存，避免漏掉根内新出现的连接。
    connection.exec_driver_sql("SELECT pg_catalog.pg_stat_clear_snapshot()")
    if connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid())").scalar_one() is True:
        raise CatalogError("Q60_CATALOG_EXCLUSIVE_WINDOW_REQUIRED")


def capture_catalog(connection: Connection, witness: MigrationLockWitness, *,
                    source: Literal["reference", "target"], binary_identity: str) -> CatalogSnapshot:
    """参数为独占物理连接、当前原锁、来源及固定二进制身份；返回完整双视图；锁/版本/隔离/目录歧义抛异常。

    调用方须排除不合作 DDL/DML。采集器只读；READ COMMITTED 避免旧事务快照掩盖前置变更。
    """
    assert_migration_lock(connection, witness)
    if connection.exec_driver_sql("SHOW server_version_num").scalar_one() != PG_VERSION or not binary_identity:
        raise CatalogError("Q60_CATALOG_ENVIRONMENT_UNSUPPORTED")
    if connection.exec_driver_sql("SHOW transaction_isolation").scalar_one() != "read committed":
        raise CatalogError("Q60_CATALOG_STALE_SNAPSHOT_UNSUPPORTED")
    _assert_exclusive_window(connection)
    build = text(connection.exec_driver_sql("SELECT version()").scalar_one())
    if not any(architecture in build for architecture in ("aarch64", "x86_64")):
        raise CatalogError("Q60_CATALOG_DATUM_ARCHITECTURE_UNSUPPORTED")
    schema = _catalog_schema(connection)
    foreign_keys = _foreign_keys(connection)
    rows = _raw_rows(connection, schema)
    addresses = _addresses(connection, rows)
    catalog_oids = {integer(row["oid"]): text(row["relname"]) for row in rows["pg_class"]
                    if row["relnamespace"] == _PG_CATALOG_NAMESPACE_OID}
    catalog_oids[integer(connection.exec_driver_sql("SELECT 'pg_catalog.pg_authid'::regclass::oid::bigint").scalar_one())] = "pg_roles"
    subobjects = {(integer(row["attrelid"]), integer(row["attnum"])) for row in rows["pg_attribute"]}
    for catalog in _POLYMORPHIC:
        for row in rows[catalog]:
            for object_field, class_field, sub_field in (("objid", "classid", "objsubid"),
                                                         ("refobjid", "refclassid", "refobjsubid"),
                                                         ("objoid", "classoid", "objsubid")):
                if class_field in row and object_field in row and sub_field in row and row[sub_field] != 0:
                    if catalog_oids[integer(row[class_field])] != "pg_class" or (integer(row[object_field]), integer(row[sub_field])) not in subobjects:
                        raise CatalogError("Q60_CATALOG_UNRESOLVED_SUBOBJECT")
    raw: list[CatalogEntry] = []
    logical: list[CatalogEntry] = []
    occurrences: dict[tuple[str, str], int] = {}
    for catalog, values in rows.items():
        for row in values:
            projected = _logical_row(catalog, row, schema[catalog], foreign_keys, addresses, catalog_oids)
            identity = _row_identity(catalog, projected)
            if catalog in ("pg_depend", "pg_shdepend"):
                # PG 原生目录允许同一依赖边重复；按多重集保存次数，不吞重复，也不误报地址歧义。
                key = (catalog, identity)
                occurrence = occurrences.get(key, 0)
                occurrences[key] = occurrence + 1
                identity = canonical([identity, occurrence])
            raw.append(CatalogEntry(catalog, identity, canonical(row)))
            logical.append(CatalogEntry(catalog, identity, canonical(projected)))
    acls = _effective_acls(connection, addresses, catalog_oids)
    raw.extend(acls)
    logical.extend(acls)
    metadata: dict[str, JsonValue] = {
        "binary_identity": binary_identity, "server_build": build, "schema": {name: dict(fields) for name, fields in schema.items()},
        "foreign_keys": [{"catalog": f.catalog, "column": f.column, "target": f.target, "multiple": f.multiple} for f in foreign_keys],
        "GUC": {name: connection.exec_driver_sql("SELECT current_setting(%s)", (name,)).scalar_one() for name in _GUCS},
        "role": connection.exec_driver_sql("SELECT current_user").scalar_one(),
        "database": connection.exec_driver_sql("SELECT current_database()").scalar_one(),
    }
    instance = text(connection.exec_driver_sql("SELECT system_identifier::text FROM pg_catalog.pg_control_system()").scalar_one())
    assert_migration_lock(connection, witness)
    _assert_exclusive_window(connection)
    address_rows: list[JsonValue] = [{"catalog": catalog, "oid": oid, "subobject": 0, "identity": identity}
                                    for (catalog, oid), identity in sorted(addresses.items())]
    address_rows.extend({"catalog": "pg_class", "oid": row["attrelid"], "subobject": row["attnum"],
                         "identity": canonical([addresses[("pg_class", integer(row["attrelid"]))], row["attnum"], row["attname"], row["attisdropped"]])}
                        for row in rows["pg_attribute"])
    return CatalogSnapshot(instance, source, canonical(metadata), tuple(sorted(raw)), tuple(sorted(logical)),
                           canonical(address_rows), canonical([witness.backend_pid, witness.database_oid, witness.top_xid8]))
