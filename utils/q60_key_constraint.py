"""原生 PG16 AST 驱动的 P/U/F/EXCLUDE 创建后验收，不执行 DDL、不安装扩展或提交事务。"""

from dataclasses import dataclass
from hashlib import sha256
import re

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_constraint_post_create as mature
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_pg_expression import canonical_expression
from utils.q60_expression_columns import ExpressionColumn, read_expression_columns

_KINDS = {"CONSTR_PRIMARY": "p", "CONSTR_UNIQUE": "u", "CONSTR_FOREIGN": "f", "CONSTR_EXCLUSION": "x"}
_ACTIONS = {"a": "noaction", "r": "restrict", "c": "cascade", "n": "setnull", "d": "setdefault"}
_CONSTRAINT_FIELDS = frozenset(("contype", "conname", "location", "keys", "fk_attrs", "pk_attrs", "pktable",
    "fk_matchtype", "fk_upd_action", "fk_del_action", "fk_del_set_cols", "deferrable", "initdeferred",
    "initially_valid", "skip_validation", "nulls_not_distinct", "exclusions", "access_method", "where_clause"))
_INDEX_FIELDS = frozenset(("name", "expr", "collation", "opclass", "ordering", "nulls_ordering"))
_CONSTRAINT_CLASS = "2606"
_RELATION_CLASS = "1259"
_TRIGGER_CLASS = "2620"
_PROC_CLASS = "1255"
_TYPE_CLASS = "1247"
_OPCLASS_CLASS = "2616"
_OPERATOR_CLASS = "2617"
_COLLATION_CLASS = "3456"
_NAMESPACE_CLASS = "2615"
_ROLE_CLASS = "1260"
_BTREE_EQUAL_STRATEGY = 3


@dataclass(frozen=True)
class IndexElement:
    """原排他键的独立表达式、明确opclass/collation/运算符与排序属性。"""

    column: str | None
    expression: JsonValue
    opclass: tuple[str, ...]
    collation: tuple[str, ...]
    operator: tuple[str, ...]
    descending: bool
    nulls_first: bool


@dataclass(frozen=True)
class KeySource:
    """原生 AST 的完整键约束声明，不读取刚创建约束推导期望。"""

    relation: str
    name: str
    kind: str
    columns: tuple[str, ...]
    reference: str | None
    reference_columns: tuple[str, ...]
    update_action: str
    delete_action: str
    delete_columns: tuple[str, ...]
    match: str
    deferrable: bool
    deferred: bool
    validated: bool
    nulls_not_distinct: bool
    access_method: str
    elements: tuple[IndexElement, ...]
    predicate: JsonValue


@dataclass(frozen=True)
class ElementBinding:
    """根据源表达式和既有目录绑定的索引属性，不含新索引采样期望。"""

    number: int
    type_oid: str
    modifier: int
    collation: str
    opclass: str
    operator: str | None
    storage_type: str
    option: int


def _text(value: JsonValue) -> str:
    """参数为 JSON 标量；返回严格文本；其它类型抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_KEY_AST_TEXT_REQUIRED")
    return value


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为原生String列表；返回保留大小写的名称序列；不合法节点抛 ValueError。"""
    return tuple(_text(record(record(item)["String"])["sval"]) for item in array(value))


def _qualified(value: JsonValue) -> str:
    """参数为原生RangeVar；返回显式schema表名；跨库、临时表或未知字段抛 ValueError。"""
    row = record(value)
    if set(row) - {"schemaname", "relname", "inh", "relpersistence", "location"} or row.get("relpersistence") != "p":
        raise ValueError("Q60_KEY_RELATION_UNSUPPORTED")
    return _text(row["schemaname"]) + "." + _text(row["relname"])


def _bool(row: dict[str, JsonValue], key: str, default: bool = False) -> bool:
    """参数为原生节点、键和缺省值；返回严格布尔；类型错误抛 ValueError。"""
    value = row.get(key, default)
    if type(value) is not bool:
        raise ValueError("Q60_KEY_AST_BOOLEAN_REQUIRED")
    return value


def compile_key_constraint_source(source: bytes) -> KeySource:
    """参数为唯一ALTER TABLE ADD CONSTRAINT；返回原生独立语义；未知语义节点或非P/U/F/X抛 ValueError。"""
    statement = parse_statement(source)
    if set(statement) != {"AlterTableStmt"}:
        raise ValueError("Q60_KEY_ALTER_REQUIRED")
    alter = record(statement["AlterTableStmt"])
    if set(alter) - {"relation", "cmds", "objtype"} or alter.get("objtype") != "OBJECT_TABLE":
        raise ValueError("Q60_KEY_ALTER_UNSUPPORTED")
    commands = array(alter["cmds"])
    if len(commands) != 1:
        raise ValueError("Q60_KEY_SINGLE_COMMAND_REQUIRED")
    command = record(record(commands[0])["AlterTableCmd"])
    if set(command) - {"subtype", "def", "behavior"} or command.get("subtype") != "AT_AddConstraint":
        raise ValueError("Q60_KEY_ADD_REQUIRED")
    constraint = record(record(command["def"])["Constraint"])
    if set(constraint) - _CONSTRAINT_FIELDS or constraint.get("contype") not in _KINDS:
        raise ValueError("Q60_KEY_CONSTRAINT_FIELDS_UNSUPPORTED")
    kind = _KINDS[_text(constraint["contype"])]
    elements: list[IndexElement] = []
    for value in array(constraint.get("exclusions", [])):
        pair = array(record(record(value)["List"])["items"])
        if len(pair) != 2:
            raise ValueError("Q60_KEY_EXCLUSION_PAIR_INVALID")
        element = record(record(pair[0])["IndexElem"])
        if set(element) - _INDEX_FIELDS or ("name" in element) == ("expr" in element):
            raise ValueError("Q60_KEY_EXCLUSION_ELEMENT_UNSUPPORTED")
        ordering = element.get("ordering", "SORTBY_DEFAULT")
        nulls = element.get("nulls_ordering", "SORTBY_NULLS_DEFAULT")
        if ordering not in ("SORTBY_DEFAULT", "SORTBY_ASC", "SORTBY_DESC") or nulls not in ("SORTBY_NULLS_DEFAULT", "SORTBY_NULLS_FIRST", "SORTBY_NULLS_LAST"):
            raise ValueError("Q60_KEY_INDEX_ORDER_UNSUPPORTED")
        descending = ordering == "SORTBY_DESC"
        elements.append(IndexElement(_text(element["name"]) if "name" in element else None,
            element.get("expr"), _strings(element.get("opclass", [])), _strings(element.get("collation", [])),
            _strings(record(record(pair[1])["List"])["items"]), descending,
            nulls == "SORTBY_NULLS_FIRST" or nulls == "SORTBY_NULLS_DEFAULT" and descending))
    columns = _strings(constraint.get("fk_attrs" if kind == "f" else "keys", []))
    if (kind == "x" and not elements) or kind != "x" and not columns or len(set(columns)) != len(columns):
        raise ValueError("Q60_KEY_COLUMNS_INVALID")
    return KeySource(_qualified(alter["relation"]), _text(constraint["conname"]), kind, columns,
        _qualified(constraint["pktable"]) if kind == "f" else None, _strings(constraint.get("pk_attrs", [])),
        _text(constraint.get("fk_upd_action", "a")), _text(constraint.get("fk_del_action", "a")),
        _strings(constraint.get("fk_del_set_cols", [])), _text(constraint.get("fk_matchtype", "s")),
        _bool(constraint, "deferrable"), _bool(constraint, "initdeferred"), not _bool(constraint, "skip_validation"),
        _bool(constraint, "nulls_not_distinct"), _text(constraint.get("access_method", "btree")), tuple(elements), constraint.get("where_clause"))


def _quote(value: str) -> str:
    """参数为原标识符；返回安全双引号表示；NUL抛 ValueError。"""
    if "\x00" in value:
        raise ValueError("Q60_KEY_IDENTIFIER_INVALID")
    return '"' + value.replace('"', '""') + '"'


def _sql_name(names: tuple[str, ...]) -> str:
    """参数为原生名称分量；返回精确限定名；空名称抛 ValueError。"""
    if not names:
        raise ValueError("Q60_KEY_NAME_REQUIRED")
    return ".".join(_quote(name) for name in names)


def _expression_sql(value: JsonValue) -> str:
    """参数为原生表达式节点；返回保留语义的SQL供共享canonical器；非计划式节点抛 ValueError。

    这里只做原生AST的受控反序列化，不比较或归一表达式；等价裁决统一交给共享canonical_expression。
    """
    tree = record(value)
    if len(tree) != 1:
        raise ValueError("Q60_KEY_EXPRESSION_NODE_INVALID")
    kind, content = next(iter(tree.items()))
    node = record(content)
    if kind == "ColumnRef":
        return _sql_name(_strings(node["fields"]))
    if kind == "A_Const":
        if node.get("isnull") is True:
            return "NULL"
        if "sval" in node:
            return "'" + _text(record(node["sval"])["sval"]).replace("'", "''") + "'"
        if "ival" in node:
            number = record(node["ival"]).get("ival", 0)
            if type(number) is not int:
                raise ValueError("Q60_KEY_NUMBER_INVALID")
            return str(number)
    if kind == "TypeCast":
        type_node = record(node["typeName"])
        if set(type_node) - {"names", "typemod", "location"}:
            raise ValueError("Q60_KEY_CAST_UNSUPPORTED")
        return "(" + _expression_sql(node["arg"]) + ")::" + _sql_name(_strings(type_node["names"]))
    if kind == "FuncCall":
        if set(node) - {"funcname", "args", "funcformat", "location"}:
            raise ValueError("Q60_KEY_CALL_UNSUPPORTED")
        return _sql_name(_strings(node["funcname"])) + "(" + ",".join(_expression_sql(arg) for arg in array(node.get("args", []))) + ")"
    if kind == "A_Expr":
        operator = _strings(node["name"])
        if operator != ("=",):
            raise ValueError("Q60_KEY_PREDICATE_OPERATOR_UNSUPPORTED")
        if node.get("kind") == "AEXPR_OP":
            return "(" + _expression_sql(node["lexpr"]) + "=" + _expression_sql(node["rexpr"]) + ")"
        if node.get("kind") == "AEXPR_IN":
            items = array(record(record(node["rexpr"])["List"])["items"])
            return "(" + _expression_sql(node["lexpr"]) + " IN (" + ",".join(_expression_sql(item) for item in items) + "))"
    raise ValueError("Q60_KEY_EXPRESSION_BINDING_UNSUPPORTED:" + kind)


def _type_row(connection: Connection, identity: str) -> dict[str, JsonValue]:
    """参数为既有类型OID；返回绑定属性；类型缺失产生真实42704。"""
    row = connection.exec_driver_sql("SELECT t.oid::text,t.typcollation::text,t.typname::text FROM pg_catalog.pg_type t WHERE oid=%s::oid", (identity,)).one_or_none()
    if row is None:
        guard._deny(connection, "42704", "Q60_KEY_TYPE_MISSING")
    assert row is not None
    return {"oid": row[0], "collation": row[1], "name": row[2]}


def _expression_type(connection: Connection, node: JsonValue, columns: dict[str, dict[str, JsonValue]],
                     references: set[tuple[str, str]]) -> tuple[str, str, int]:
    """参数为原AST、既有列和绑定收集器；返回独立类型/collation/typmod；未知/重载不唯一或缺件即拒绝。"""
    tree = record(node)
    if "ColumnRef" in tree:
        names = _strings(record(tree["ColumnRef"])["fields"])
        if len(names) != 1 or names[0] not in columns:
            guard._deny(connection, "42703", "Q60_KEY_EXPRESSION_COLUMN_MISSING")
        column = columns[names[0]]
        modifier = column["atttypmod"]
        if type(modifier) is not int:
            raise ValueError("Q60_KEY_COLUMN_TYPE_SHAPE")
        return _text(column["atttypid"]), _text(column["attcollation"]), modifier
    if "A_Const" in tree and "sval" in record(tree["A_Const"]):
        identity: JsonValue = connection.exec_driver_sql("SELECT 'pg_catalog.text'::regtype::oid::text").scalar_one()
        metadata = _type_row(connection, _text(identity))
        return _text(identity), _text(metadata["collation"]), -1
    if "TypeCast" in tree:
        cast_node = record(tree["TypeCast"])
        _expression_type(connection, cast_node["arg"], columns, references)
        names = _strings(record(cast_node["typeName"])["names"])
        if len(names) == 1:
            names = ("pg_catalog", *names)
        identity = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid::text", (_sql_name(names),)).scalar_one()
        if not isinstance(identity, str):
            guard._deny(connection, "42704", "Q60_KEY_CAST_TYPE_MISSING")
        assert isinstance(identity, str)
        references.add((_TYPE_CLASS, identity))
        metadata = _type_row(connection, identity)
        return identity, _text(metadata["collation"]), -1
    if "FuncCall" in tree:
        function = record(tree["FuncCall"])
        names = _strings(function["funcname"])
        if len(names) == 1:
            names = ("pg_catalog", *names)
        if len(names) != 2:
            raise ValueError("Q60_KEY_FUNCTION_NAME_UNSUPPORTED")
        arguments = [_expression_type(connection, arg, columns, references)[0] for arg in array(function.get("args", []))]
        rows = connection.exec_driver_sql("SELECT p.oid::text,p.prorettype::text,p.provolatile FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=%s AND p.proname=%s AND p.proargtypes::text=%s", (names[0], names[1], " ".join(arguments))).all()
        if len(rows) != 1:
            guard._deny(connection, "42883", "Q60_KEY_FUNCTION_BINDING_MISSING_OR_AMBIGUOUS:" + ".".join(names))
        identity, result, volatility = rows[0]
        if not isinstance(identity, str) or not isinstance(result, str) or volatility != "i":
            guard._deny(connection, "0A000", "Q60_KEY_FUNCTION_BINDING_UNSUPPORTED")
        assert isinstance(identity, str) and isinstance(result, str)
        references.add((_PROC_CLASS, identity))
        metadata = _type_row(connection, result)
        return result, _text(metadata["collation"]), -1
    raise ValueError("Q60_KEY_EXPRESSION_TYPE_UNSUPPORTED")


def _resolve_opclass(connection: Connection, names: tuple[str, ...], method: str, type_oid: str) -> dict[str, JsonValue]:
    """参数为源opclass、访问方法和独立表达式类型；返回精确既有绑定；缺失扩展保持真实42704。"""
    if names:
        if len(names) == 1:
            names = ("pg_catalog", *names)
        if len(names) != 2:
            raise ValueError("Q60_KEY_OPCLASS_NAME_UNSUPPORTED")
        rows = connection.exec_driver_sql("SELECT c.oid::text,c.opcintype::text,c.opckeytype::text,c.opcfamily::text FROM pg_catalog.pg_opclass c JOIN pg_catalog.pg_namespace n ON n.oid=c.opcnamespace JOIN pg_catalog.pg_am a ON a.oid=c.opcmethod WHERE n.nspname=%s AND c.opcname=%s AND a.amname=%s", (*names, method)).all()
    else:
        rows = connection.exec_driver_sql("SELECT c.oid::text,c.opcintype::text,c.opckeytype::text,c.opcfamily::text FROM pg_catalog.pg_opclass c JOIN pg_catalog.pg_am a ON a.oid=c.opcmethod WHERE a.amname=%s AND c.opcdefault AND c.opcintype=%s::oid", (method, type_oid)).all()
        if not rows:
            rows = connection.exec_driver_sql("SELECT c.oid::text,c.opcintype::text,c.opckeytype::text,c.opcfamily::text FROM pg_catalog.pg_opclass c JOIN pg_catalog.pg_am a ON a.oid=c.opcmethod JOIN pg_catalog.pg_cast x ON x.casttarget=c.opcintype WHERE a.amname=%s AND c.opcdefault AND x.castsource=%s::oid AND x.castmethod='b' AND x.castcontext='i'", (method, type_oid)).all()
            if len(rows) > 1:
                preferred = connection.exec_driver_sql("SELECT c.oid::text,c.opcintype::text,c.opckeytype::text,c.opcfamily::text FROM pg_catalog.pg_opclass c JOIN pg_catalog.pg_am a ON a.oid=c.opcmethod JOIN pg_catalog.pg_cast x ON x.casttarget=c.opcintype JOIN pg_catalog.pg_type t ON t.oid=c.opcintype WHERE a.amname=%s AND c.opcdefault AND x.castsource=%s::oid AND x.castmethod='b' AND x.castcontext='i' AND t.typispreferred AND t.typcategory=(SELECT typcategory FROM pg_catalog.pg_type WHERE oid=%s::oid)", (method, type_oid, type_oid)).all()
                if len(preferred) == 1:
                    rows = preferred
    if len(rows) != 1:
        guard._deny(connection, "42704", "Q60_KEY_OPCLASS_MISSING_OR_AMBIGUOUS:" + ".".join(names)
                    + ":method=" + method + ":type=" + type_oid)
    identity, input_type, storage, family = rows[0]
    return {"oid": identity, "input_type": input_type, "storage": storage, "family": family}


def _bindings(connection: Connection, before: dict[str, JsonValue], parent: dict[str, JsonValue], specification: KeySource,
              references: set[tuple[str, str]]) -> tuple[list[ElementBinding], dict[str, ExpressionColumn]]:
    """参数为原前像和源键；返回源绑定索引属性及表达式列类型；opclass/operator/collation缺件即PG拒绝。"""
    columns = {_text(row["attname"]): row for row in guard._entries(before, "columns") if row["attrelid"] == parent["oid"] and row["attisdropped"] is False and type(row["attnum"]) is int and row["attnum"] > 0}
    types = read_expression_columns(connection, int(_text(parent["oid"])))
    elements = specification.elements if specification.kind == "x" else tuple(IndexElement(name, None, (), (), (), False, False) for name in specification.columns)
    result: list[ElementBinding] = []
    for element in elements:
        if element.column is not None:
            if element.column not in columns:
                guard._deny(connection, "42703", "Q60_KEY_INDEX_COLUMN_MISSING")
            row = columns[element.column]
            number, modifier = row["attnum"], row["atttypmod"]
            assert type(number) is int and type(modifier) is int
            type_oid, collation = _text(row["atttypid"]), _text(row["attcollation"])
        else:
            type_oid, collation, modifier = _expression_type(connection, element.expression, columns, references)
            number = 0
        if element.collation:
            identity: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regcollation(%s)::oid::text", (_sql_name(element.collation),)).scalar_one()
            if not isinstance(identity, str):
                guard._deny(connection, "42704", "Q60_KEY_COLLATION_MISSING")
            assert isinstance(identity, str)
            collation = identity
        if collation != "0":
            references.add((_COLLATION_CLASS, collation))
        opclass = _resolve_opclass(connection, element.opclass, specification.access_method, type_oid)
        references.add((_OPCLASS_CLASS, _text(opclass["oid"])))
        references.add((_TYPE_CLASS, type_oid))
        operator: str | None = None
        if specification.kind == "x":
            names = element.operator if len(element.operator) != 1 else ("pg_catalog", *element.operator)
            if len(names) != 2:
                raise ValueError("Q60_KEY_OPERATOR_NAME_UNSUPPORTED")
            rows = connection.exec_driver_sql("SELECT o.oid::text FROM pg_catalog.pg_operator o JOIN pg_catalog.pg_namespace n ON n.oid=o.oprnamespace WHERE n.nspname=%s AND o.oprname=%s AND o.oprleft=%s::oid AND o.oprright=%s::oid", (*names, opclass["input_type"], opclass["input_type"])).all()
            if len(rows) != 1:
                guard._deny(connection, "42883", "Q60_KEY_EXCLUSION_OPERATOR_MISSING")
            operator = _text(rows[0][0])
            references.add((_OPERATOR_CLASS, operator))
        storage = _text(opclass["storage"])
        result.append(ElementBinding(number, type_oid, modifier, collation, _text(opclass["oid"]), operator,
            type_oid if storage == "0" else storage, int(element.descending) + 2 * int(element.nulls_first)))
    return result, types


def _expressions(connection: Connection, index: dict[str, JsonValue], source: KeySource, columns: dict[str, ExpressionColumn]) -> dict[str, JsonValue]:
    """参数为新索引与源AST/既有列；返回共享canonical结果；表达式或WHERE漂移即拒绝，不从实库签发期望。"""
    expected_nodes = [element.expression for element in source.elements if element.expression is not None]
    raw: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.pg_get_expr(indexprs,indrelid,false) FROM pg_catalog.pg_index WHERE indexrelid=%s::oid", (index["indexrelid"],)).scalar_one()
    actual_nodes: list[JsonValue] = []
    if raw is not None:
        select = record(parse_statement(("SELECT " + _text(raw)).encode())["SelectStmt"])
        actual_nodes = [record(record(target)["ResTarget"])["val"] for target in array(select["targetList"])]
    expected: list[JsonValue] = [canonical_expression(_expression_sql(node), columns) for node in expected_nodes]
    actual: list[JsonValue] = [canonical_expression(_expression_sql(node), columns) for node in actual_nodes]
    if expected != actual:
        guard._deny(connection, "55000", "Q60_KEY_INDEX_EXPRESSION_MISMATCH")
    predicate: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.pg_get_expr(indpred,indrelid,false) FROM pg_catalog.pg_index WHERE indexrelid=%s::oid", (index["indexrelid"],)).scalar_one()
    source_predicate = canonical_expression(_expression_sql(source.predicate), columns) if source.predicate is not None else None
    actual_predicate = canonical_expression(_text(predicate), columns) if predicate is not None else None
    if source_predicate != actual_predicate:
        guard._deny(connection, "55000", "Q60_KEY_INDEX_PREDICATE_MISMATCH:source=" + str(source_predicate)
                    + ":actual=" + str(actual_predicate) + ":deparsed=" + str(predicate))
    return {"source_expressions": expected, "actual_expressions": actual, "source_predicate": source_predicate, "actual_predicate": actual_predicate}


def _verify_index(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                  specification: KeySource, row: dict[str, JsonValue], parent: dict[str, JsonValue],
                  references: set[tuple[str, str]]) -> tuple[set[str], list[ElementBinding], dict[str, JsonValue]]:
    """参数为原像/新约束及源语义；返回新索引、独立绑定和表达式证明；隐式全集或任意属性漂移抛PG拒绝。"""
    old_relations = {guard._oid(item) for item in guard._entries(before, "relations")}
    added = [item for item in guard._entries(after, "relations") if guard._oid(item) not in old_relations]
    indexes = tables._new_rows(connection, before, after, "indexes", ("indexrelid",))
    expected_count = int(specification.kind in ("p", "u", "x"))
    if len(added) != expected_count or len(indexes) != expected_count:
        guard._deny(connection, "55000", "Q60_KEY_IMPLICIT_INDEX_SET_MISMATCH")
    if not indexes:
        return set(), [], {}
    index, relation = indexes[0], added[0]
    bindings, columns = _bindings(connection, before, parent, specification, references)
    method: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_am WHERE amname=%s", (specification.access_method,)).scalar_one_or_none()
    tables._expect(connection, relation, {"oid": row["conindid"], "relname": specification.name, "relowner": parent["relowner"],
        "relnamespace": parent["relnamespace"], "relkind": "i", "relam": method, "relacl": None, "reloptions": None,
        "relpersistence": parent["relpersistence"], "relispartition": False, "reltoastrelid": "0"}, "key_index")
    tables._expect(connection, index, {"indexrelid": row["conindid"], "indrelid": parent["oid"], "indisunique": specification.kind in ("p", "u"),
        "indisprimary": specification.kind == "p", "indisexclusion": specification.kind == "x", "indisvalid": True,
        "indisready": True, "indislive": True, "indimmediate": not specification.deferrable,
        "indnullsnotdistinct": specification.nulls_not_distinct, "indnkeyatts": len(bindings), "indnatts": len(bindings),
        "indisclustered": False, "indisreplident": False, "indkey": [binding.number for binding in bindings],
        "indclass": [binding.opclass for binding in bindings], "indcollation": [binding.collation for binding in bindings],
        "indoption": [binding.option for binding in bindings]}, "key_index")
    if (index["indexprs"] is None) != all(element.expression is None for element in specification.elements) or (index["indpred"] is None) != (specification.predicate is None):
        guard._deny(connection, "55000", "Q60_KEY_INDEX_EXPRESSION_SET_MISMATCH")
    if specification.kind == "x":
        tables._expect(connection, row, {"conexclop": [binding.operator for binding in bindings]}, "exclusion_operators")
    else:
        tables._expect(connection, row, {"conexclop": None}, "key_operators")
    return {guard._oid(relation)}, bindings, _expressions(connection, index, specification, columns)


def _verify_triggers(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                     specification: KeySource, row: dict[str, JsonValue], parent: dict[str, JsonValue],
                     references: set[tuple[str, str]]) -> list[dict[str, JsonValue]]:
    """参数为源语义和实际新约束；返回精确RI/recheck隐式触发器；数量、函数、事件或延迟属性漂移抛PG拒绝。"""
    triggers = tables._new_rows(connection, before, after, "triggers", ("oid",))
    expectations: list[tuple[str, str, int, bool, bool]] = []
    if specification.kind == "f":
        for event, action, trigger_type in (("del", specification.delete_action, 9), ("upd", specification.update_action, 17)):
            deferred = specification.deferrable and action == "a"
            expectations.append((_text(row["confrelid"]), "RI_FKey_" + _ACTIONS[action] + "_" + event, trigger_type, deferred, specification.deferred and deferred))
        expectations.extend(((_text(parent["oid"]), "RI_FKey_check_ins", 5, specification.deferrable, specification.deferred),
                             (_text(parent["oid"]), "RI_FKey_check_upd", 17, specification.deferrable, specification.deferred)))
    elif specification.deferrable:
        expectations.append((_text(parent["oid"]), "unique_key_recheck", 21, True, specification.deferred))
    if len(triggers) != len(expectations):
        guard._deny(connection, "55000", "Q60_KEY_INTERNAL_TRIGGER_SET_MISMATCH")
    remaining = list(triggers)
    for relation, function, event, deferred, initially in expectations:
        function_oid: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_proc WHERE pronamespace='pg_catalog'::regnamespace AND proname=%s", (function,)).scalar_one()
        references.add((_PROC_CLASS, _text(function_oid)))
        candidates = [trigger for trigger in remaining if trigger["tgrelid"] == relation and trigger["tgfoid"] == function_oid and trigger["tgtype"] == event]
        if len(candidates) != 1:
            guard._deny(connection, "55000", "Q60_KEY_TRIGGER_BINDING_MISMATCH")
        trigger = candidates[0]
        remaining.remove(trigger)
        tables._expect(connection, trigger, {"tgconstraint": row["oid"], "tgisinternal": True, "tgdeferrable": deferred,
            "tginitdeferred": initially, "tgenabled": "O", "tgqual": None, "tgnargs": 0,
            "tgattr": [], "tgparentid": "0", "tgoldtable": None, "tgnewtable": None}, "key_trigger")
    return triggers


def _verify_delta(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue], specification: KeySource,
                  parent: dict[str, JsonValue], row: dict[str, JsonValue], keys: list[JsonValue], index_ids: set[str],
                  bindings: list[ElementBinding], triggers: list[dict[str, JsonValue]], references: set[tuple[str, str]]) -> None:
    """参数为源绑定与完整前后像；返回无；仅允许原键创建所需差量，旧目录/额外隐式对象变化抛PG拒绝。"""
    current_relations = {guard._oid(item): item for item in guard._entries(after, "relations")}
    changed = {guard._oid(parent)}
    if specification.kind == "f":
        changed.add(guard._oid(row, "confrelid"))
    for old in guard._entries(before, "relations"):
        expected = dict(old)
        if old["oid"] == parent["oid"] and index_ids:
            expected["relhasindex"] = True
        if old["oid"] in changed and triggers:
            expected["relhastriggers"] = True
        if current_relations.get(guard._oid(old)) != expected:
            guard._deny(connection, "55000", "Q60_KEY_OLD_RELATION_CHANGED")
    current_columns = {(item["attrelid"], item["attnum"]): item for item in guard._entries(after, "columns")}
    old_column_ids = {(item["attrelid"], item["attnum"]) for item in guard._entries(before, "columns")}
    for old in guard._entries(before, "columns"):
        expected_column = dict(old)
        if specification.kind == "p" and old["attrelid"] == parent["oid"] and old["attnum"] in keys:
            expected_column["attnotnull"] = True
        if current_columns.get((old["attrelid"], old["attnum"])) != expected_column:
            guard._deny(connection, "55000", "Q60_KEY_OLD_COLUMN_CHANGED")
    added_columns = [value for identity, value in current_columns.items() if identity not in old_column_ids]
    if len(added_columns) != len(bindings) or any(column["attrelid"] not in index_ids for column in added_columns):
        guard._deny(connection, "55000", "Q60_KEY_IMPLICIT_COLUMN_SET_MISMATCH")
    for number, (column, binding) in enumerate(zip(added_columns, bindings, strict=True), 1):
        tables._expect(connection, column, {"attnum": number, "atttypid": binding.storage_type,
            "attcollation": binding.collation, "attisdropped": False, "attacl": None, "atthasdef": False,
            "attidentity": "", "attgenerated": ""}, "index_column")
    identities = {(_CONSTRAINT_CLASS, guard._oid(row)), *[(_RELATION_CLASS, identity) for identity in index_ids], *[(_TRIGGER_CLASS, guard._oid(trigger)) for trigger in triggers]}
    allowed = {"constraints", "relations", "indexes", "columns", "triggers", "dependencies", "all_dependencies", "shared_dependencies"}
    if before.keys() != after.keys():
        guard._deny(connection, "55000", "Q60_KEY_CATALOG_KEYS_CHANGED")
    references.update(identities)
    references.add((_RELATION_CLASS, guard._oid(parent)))
    references.add((_NAMESPACE_CLASS, _text(parent["relnamespace"])))
    if specification.kind == "f":
        references.add((_RELATION_CLASS, guard._oid(row, "confrelid")))
        references.add((_RELATION_CLASS, guard._oid(row, "conindid")))
    for key in before:
        if key in ("dependencies", "all_dependencies", "shared_dependencies"):
            entries = guard._entries(after, key)
            filtered = [value for value in entries if (value["classid"], value["objid"]) not in identities]
            if filtered != guard._entries(before, key):
                guard._deny(connection, "55000", "Q60_KEY_OLD_DEPENDENCY_CHANGED")
            for dependency in entries:
                if (dependency["classid"], dependency["objid"]) in identities:
                    reference = (_text(dependency["refclassid"]), _text(dependency["refobjid"]))
                    if key == "shared_dependencies":
                        if reference != (_ROLE_CLASS, _text(parent["relowner"])) or dependency["deptype"] != "o":
                            guard._deny(connection, "55000", "Q60_KEY_SHARED_DEPENDENCY_MISMATCH")
                    elif reference not in references:
                        guard._deny(connection, "55000", "Q60_KEY_UNDECLARED_DEPENDENCY:" + str(reference))
        elif key not in allowed and before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_KEY_UNEXPECTED_CATALOG_MUTATION:" + key)


def verify_created_key_constraint(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                                  source: bytes) -> dict[str, JsonValue]:
    """参数为原根连接/锁、tableguard前像和独立原DDL；返回真实OID/owner/全部隐式对象验收；缺件或漂移抛PG拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = compile_key_constraint_source(source)
        parent = mature._relation(connection, before, specification.relation)
        after = tables.capture_table_catalog(connection, witness)
        added = tables._new_rows(connection, before, after, "constraints", ("oid",))
        if len(added) != 1:
            guard._deny(connection, "55000", "Q60_KEY_CONSTRAINT_SET_MISMATCH")
        row = added[0]
        references: set[tuple[str, str]] = set()
        key_names = specification.columns if specification.kind != "x" else tuple(element.column for element in specification.elements if element.column is not None)
        keys = mature._column_numbers(connection, before, parent["oid"], key_names)
        expected_keys: list[JsonValue] = keys
        if specification.kind == "x":
            expected_keys = [mature._column_numbers(connection, before, parent["oid"], (element.column,))[0] if element.column is not None else 0 for element in specification.elements]
        expected: dict[str, JsonValue] = {"conname": specification.name, "connamespace": parent["relnamespace"],
            "conrelid": parent["oid"], "contype": specification.kind, "condeferrable": specification.deferrable,
            "condeferred": specification.deferred, "convalidated": specification.validated, "conislocal": True,
            "coninhcount": 0, "connoinherit": True, "contypid": "0", "conparentid": "0", "conkey": expected_keys, "conbin": None}
        if specification.kind == "f":
            assert specification.reference is not None
            reference = mature._relation(connection, before, specification.reference)
            ref_keys = mature._column_numbers(connection, before, reference["oid"], specification.reference_columns)
            expected.update({"confrelid": reference["oid"], "confkey": ref_keys, "confmatchtype": specification.match,
                "confupdtype": specification.update_action, "confdeltype": specification.delete_action,
                "confdelsetcols": mature._column_numbers(connection, before, parent["oid"], specification.delete_columns) if specification.delete_columns else None})
            possible = [index for index in guard._entries(before, "indexes") if index["indrelid"] == reference["oid"]
                and index["indisunique"] is True and index["indisvalid"] is True and index["indimmediate"] is True
                and index["indpred"] is None and index["indexprs"] is None and index["indnkeyatts"] == len(ref_keys)
                and isinstance(index["indkey"], list) and set(index["indkey"][:len(ref_keys)]) == set(ref_keys)]
            if row["conindid"] not in [index["indexrelid"] for index in possible]:
                guard._deny(connection, "55000", "Q60_KEY_FK_REFERENCE_INDEX_MISMATCH")
        else:
            expected.update({"confrelid": "0", "confkey": None, "confdelsetcols": None})
        tables._expect(connection, row, expected, specification.name)
        index_ids, bindings, expressions = _verify_index(connection, before, after, specification, row, parent, references)
        triggers = _verify_triggers(connection, before, after, specification, row, parent, references)
        _verify_delta(connection, before, after, specification, parent, row, keys, index_ids, bindings, triggers, references)
        assert_migration_lock(connection, witness)
        return {"validation_status": "ran", "result": "pass", "source_semantics_match": True, "exact_object_delta": True,
            "classid": "pg_catalog.pg_constraint", "oid": int(guard._oid(row)), "owner": parent["relowner"],
            "owner_basis": "parent_relation_owner", "catalog_row": row, "source_sha256": sha256(source).hexdigest(),
            "source_object": specification.relation + "." + specification.name, "constraint_kind": specification.kind,
            "nulls_not_distinct": specification.nulls_not_distinct, "expression_validation": expressions,
            "implicit_index_oids": [identity for identity in sorted(index_ids)], "internal_triggers": [trigger for trigger in triggers],
            "catalog": after}
    except (ValueError, KeyError, IndexError) as error:
        guard._deny(connection, "0A000", "Q60_KEY_SOURCE_OR_BINDING_UNSUPPORTED:" + str(error))
        raise AssertionError("unreachable")
