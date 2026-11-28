"""Q60 索引、普通触发器与 RLS policy 的有界真实目录验后守卫；不执行原 DDL、不提交事务。"""

from dataclasses import dataclass
from collections.abc import Mapping
from hashlib import sha256
import re

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_post_create as guard
from utils import q60_table_post_create as tableguard
from utils.q60_pg_expression import canonical_expression
from utils.q60_expression_columns import ExpressionColumn, read_expression_columns
from utils.q60_sql_expression import sql_tokens

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
_CLASS = "1259"
_TRIGGER = "2620"
_CONSTRAINT = "2606"
_POLICY = "3256"
_DESC = 1
_NULLS_FIRST = 2
_TRIGGER_ROW = 1
_TRIGGER_BEFORE = 2
_EVENT_BITS = {"insert": 4, "delete": 8, "update": 16, "truncate": 32}
_COMMANDS = {"all": "*", "select": "r", "insert": "a", "update": "w", "delete": "d"}
_EXPRESSION_FUNCTIONS = frozenset(("current_setting", "nullif", "any", "all"))
_EXPRESSION_CASTS = frozenset(("text", "uuid", "boolean", "bool", "text[]"))
_RESERVED_COLUMNS = frozenset(("true", "false", "null", "not", "and", "or", "case", "select", "array"))
_ROW_IDENTITIES = {"relations": ("oid",), "indexes": ("indexrelid",),
                   "columns": ("attrelid", "attnum"), "constraints": ("oid",),
                   "triggers": ("oid",), "policies": ("oid",)}
_DEPENDENCIES = frozenset(("dependencies", "all_dependencies", "shared_dependencies"))


@dataclass(frozen=True)
class IndexKey:
    """源 btree 普通列键的限定 opclass/collation 及排序语义。"""

    column: str
    collation: str | None
    opclass: str | None
    option: int


@dataclass(frozen=True)
class IndexSource:
    """无表达式键或附加存储选项的普通 btree 索引源，可含封闭谓词。"""

    name: str
    table: str
    unique: bool
    keys: tuple[IndexKey, ...]
    predicate: str | None


@dataclass(frozen=True)
class TriggerSource:
    """触发器的约束/延迟、事件列、条件、层级、函数和原始参数语义。"""

    name: str
    table: str
    event_type: int
    function: str
    arguments: tuple[str, ...]
    constraint: bool
    deferrable: bool
    initially_deferred: bool
    update_columns: tuple[str, ...]
    when: str | None


@dataclass(frozen=True)
class PolicySource:
    """RLS policy 的完整模式、命令、角色及封闭表达式源。"""

    name: str
    table: str
    permissive: bool
    command: str
    roles: tuple[str, ...]
    using: str | None
    check: str | None


def _lex(source: bytes) -> tuple[str, ...]:
    """参数为 UTF-8 原文；返回保留字符串/引用标识符的词序列；未知字符或不闭合区域抛 ValueError。"""
    text = source.decode().strip()
    if not text.endswith(";"):
        raise ValueError("Q60_ITP_SINGLE_STATEMENT_REQUIRED")
    return (*sql_tokens(text[:-1]), ";")


def _identifier(token: str) -> str:
    """参数为标识符 token；返回受支持的精确名称（含引用大小写）；复杂形式抛 ValueError。"""
    name = token[1:-1].replace('""', '"') if token.startswith('"') else token
    if _IDENTIFIER.fullmatch(name) is None:
        raise ValueError("Q60_ITP_IDENTIFIER_UNSUPPORTED")
    return name


def _name(parts: tuple[str, ...], position: int, qualified: bool) -> tuple[str, int]:
    """参数为 token、起点和限定要求；返回精确名称/下一位置；缺失或限定不符抛 ValueError。"""
    if position >= len(parts):
        raise ValueError("Q60_ITP_NAME_REQUIRED")
    name = _identifier(parts[position])
    position += 1
    if parts[position:position + 1] == (".",):
        if position + 1 >= len(parts):
            raise ValueError("Q60_ITP_NAME_REQUIRED")
        name += "." + _identifier(parts[position + 1])
        position += 2
    if ("." in name) != qualified:
        raise ValueError("Q60_ITP_NAME_QUALIFICATION_REQUIRED")
    return name, position


def _group(parts: tuple[str, ...], position: int) -> tuple[tuple[str, ...], int]:
    """参数为 token 与左括号起点；返回括号内序列/下一位置；不闭合抛 ValueError。"""
    if parts[position:position + 1] != ("(",):
        raise ValueError("Q60_ITP_GROUP_REQUIRED")
    depth = 1
    end = position + 1
    while end < len(parts) and depth:
        depth += (parts[end] == "(") - (parts[end] == ")")
        end += 1
    if depth:
        raise ValueError("Q60_ITP_GROUP_UNCLOSED")
    return parts[position + 1:end - 1], end


def _split(parts: tuple[str, ...], separator: str) -> tuple[tuple[str, ...], ...]:
    """参数为平衡 token 和分隔符；返回顶层分组；空项或括号不平衡抛 ValueError。"""
    result: list[tuple[str, ...]] = []
    start = depth = 0
    for position, token in enumerate(parts):
        depth += (token == "(") - (token == ")")
        if depth < 0:
            raise ValueError("Q60_ITP_GROUP_UNBALANCED")
        if depth == 0 and token == separator:
            result.append(parts[start:position])
            start = position + 1
    result.append(parts[start:])
    if depth or any(not item for item in result):
        raise ValueError("Q60_ITP_EMPTY_OR_UNBALANCED_GROUP")
    return tuple(result)


def _literal(token: str) -> str:
    """参数为普通 SQL 字符串 token；返回精确值（含大小写及双单引号）；转义/零字节等未知语义抛 ValueError。"""
    if not token.startswith("'") or not token.endswith("'") or "\\" in token or "\x00" in token:
        raise ValueError("Q60_ITP_LITERAL_UNSUPPORTED")
    return token[1:-1].replace("''", "'")


def _index_source(source: bytes) -> IndexSource:
    """参数为原 CREATE INDEX；返回普通列 btree 及可选谓词全语义；未消费、重复键或未知特性抛 ValueError。"""
    parts = _lex(source)
    unique = parts[:2] == ("create", "unique")
    position = 2 if unique else 1
    if parts[:1] != ("create",) or parts[position:position + 1] != ("index",):
        raise ValueError("Q60_INDEX_SOURCE_UNSUPPORTED")
    name, position = _name(parts, position + 1, False)
    if parts[position:position + 1] != ("on",):
        raise ValueError("Q60_INDEX_SOURCE_UNSUPPORTED")
    table, position = _name(parts, position + 1, True)
    if parts[position:position + 1] == ("using",):
        if _identifier(parts[position + 1]) != "btree":
            raise ValueError("Q60_INDEX_METHOD_UNSUPPORTED")
        position += 2
    definitions, position = _group(parts, position)
    predicate = None
    if parts[position:position + 1] == ("where",):
        predicate_tokens = parts[position + 1:-1]
        if not predicate_tokens:
            raise ValueError("Q60_INDEX_PREDICATE_REQUIRED")
        predicate = " ".join(predicate_tokens)
        position = len(parts) - 1
    if parts[position:] != (";",):
        raise ValueError("Q60_INDEX_OPTIONS_UNSUPPORTED")
    keys: list[IndexKey] = []
    for definition in _split(definitions, ","):
        column, cursor = _name(definition, 0, False)
        collation = opclass = None
        if definition[cursor:cursor + 1] == ("collate",):
            collation, cursor = _name(definition, cursor + 1, True)
        if cursor < len(definition) and definition[cursor] not in ("asc", "desc", "nulls"):
            opclass, cursor = _name(definition, cursor, True)
        descending = definition[cursor:cursor + 1] == ("desc",)
        if definition[cursor:cursor + 1] in (("asc",), ("desc",)):
            cursor += 1
        first = descending
        if definition[cursor:cursor + 1] == ("nulls",):
            if definition[cursor + 1:cursor + 2] not in (("first",), ("last",)):
                raise ValueError("Q60_INDEX_ORDER_UNSUPPORTED")
            first = definition[cursor + 1] == "first"
            cursor += 2
        if cursor != len(definition):
            raise ValueError("Q60_INDEX_KEY_UNSUPPORTED")
        keys.append(IndexKey(column, collation, opclass, (_DESC if descending else 0) | (_NULLS_FIRST if first else 0)))
    if len({key.column for key in keys}) != len(keys):
        raise ValueError("Q60_INDEX_DUPLICATE_KEY_UNSUPPORTED")
    return IndexSource(name, table, unique, tuple(keys), predicate)


def _trigger_source(source: bytes) -> TriggerSource:
    """参数为原 CREATE TRIGGER；返回有界的约束/事件/条件/函数语义；未消费特性抛 ValueError。"""
    parts = _lex(source)
    constraint = parts[:3] == ("create", "constraint", "trigger")
    if not constraint and parts[:2] != ("create", "trigger"):
        raise ValueError("Q60_TRIGGER_SOURCE_UNSUPPORTED")
    name, position = _name(parts, 3 if constraint else 2, False)
    if parts[position:position + 1] not in (("before",), ("after",)):
        raise ValueError("Q60_TRIGGER_TIMING_UNSUPPORTED")
    event_type = _TRIGGER_BEFORE if parts[position] == "before" else 0
    if constraint and parts[position] != "after":
        raise ValueError("Q60_TRIGGER_CONSTRAINT_TIMING_UNSUPPORTED")
    position += 1
    events: set[str] = set()
    update_columns: list[str] = []
    while position < len(parts):
        event = parts[position]
        if event not in _EVENT_BITS or event in events:
            raise ValueError("Q60_TRIGGER_EVENT_UNSUPPORTED")
        event_type |= _EVENT_BITS[event]
        events.add(event)
        position += 1
        if event == "update" and parts[position:position + 1] == ("of",):
            position += 1
            while position < len(parts):
                column, position = _name(parts, position, False)
                if column in update_columns:
                    raise ValueError("Q60_TRIGGER_UPDATE_COLUMN_UNSUPPORTED")
                update_columns.append(column)
                if parts[position:position + 1] != (",",):
                    break
                position += 1
        if parts[position:position + 1] != ("or",):
            break
        position += 1
    if parts[position:position + 1] != ("on",):
        raise ValueError("Q60_TRIGGER_EVENT_UNSUPPORTED")
    table, position = _name(parts, position + 1, True)
    deferrable = initially_deferred = False
    if parts[position:position + 1] == ("deferrable",):
        deferrable = True
        position += 1
    if parts[position:position + 2] == ("initially", "deferred"):
        initially_deferred = True
        position += 2
    if constraint != (deferrable and initially_deferred):
        raise ValueError("Q60_TRIGGER_CONSTRAINT_OPTIONS_UNSUPPORTED")
    if parts[position:position + 2] != ("for", "each") or parts[position + 2:position + 3] not in (("row",), ("statement",)):
        raise ValueError("Q60_TRIGGER_LEVEL_UNSUPPORTED")
    if parts[position + 2] == "row":
        if "truncate" in events:
            raise ValueError("Q60_TRIGGER_ROW_TRUNCATE_UNSUPPORTED")
        event_type |= _TRIGGER_ROW
    position += 3
    when = None
    if parts[position:position + 1] == ("when",):
        expression, position = _group(parts, position + 1)
        if not expression:
            raise ValueError("Q60_TRIGGER_WHEN_REQUIRED")
        when = " ".join(expression)
    if parts[position:position + 2] != ("execute", "function"):
        raise ValueError("Q60_TRIGGER_FUNCTION_REQUIRED")
    function, position = _name(parts, position + 2, True)
    arguments, position = _group(parts, position)
    if parts[position:] != (";",):
        raise ValueError("Q60_TRIGGER_OPTIONS_UNSUPPORTED")
    values: list[str] = []
    for argument in _split(arguments, ",") if arguments else ():
        if len(argument) != 1:
            raise ValueError("Q60_TRIGGER_ARGUMENT_UNSUPPORTED")
        values.append(_literal(argument[0]))
    return TriggerSource(name, table, event_type, function, tuple(values), constraint,
        deferrable, initially_deferred, tuple(update_columns), when)


def _policy_source(source: bytes) -> PolicySource:
    """参数为原 CREATE POLICY；返回模式/命令/精确角色和原表达式；未知语法、重复角色抛 ValueError。"""
    parts = _lex(source)
    if parts[:2] != ("create", "policy"):
        raise ValueError("Q60_POLICY_SOURCE_UNSUPPORTED")
    name, position = _name(parts, 2, False)
    if parts[position:position + 1] != ("on",):
        raise ValueError("Q60_POLICY_TABLE_REQUIRED")
    table, position = _name(parts, position + 1, True)
    permissive, command, roles = True, "*", ("public",)
    if parts[position:position + 1] == ("as",):
        if parts[position + 1:position + 2] not in (("permissive",), ("restrictive",)):
            raise ValueError("Q60_POLICY_MODE_UNSUPPORTED")
        permissive = parts[position + 1] == "permissive"
        position += 2
    if parts[position:position + 1] == ("for",):
        if parts[position + 1:position + 2] == () or parts[position + 1] not in _COMMANDS:
            raise ValueError("Q60_POLICY_COMMAND_UNSUPPORTED")
        command = _COMMANDS[parts[position + 1]]
        position += 2
    if parts[position:position + 1] == ("to",):
        parsed_roles: list[str] = []
        position += 1
        while position < len(parts):
            role, position = _name(parts, position, False)
            if role in ("current_user", "current_role", "session_user") or role in parsed_roles:
                raise ValueError("Q60_POLICY_ROLE_UNSUPPORTED")
            parsed_roles.append(role)
            if parts[position:position + 1] != (",",):
                break
            position += 1
        roles = tuple(parsed_roles)
    using = check = None
    if parts[position:position + 1] == ("using",):
        expression, position = _group(parts, position + 1)
        using = " ".join(expression)
    if parts[position:position + 2] == ("with", "check"):
        expression, position = _group(parts, position + 2)
        check = " ".join(expression)
    if parts[position:] != (";",):
        raise ValueError("Q60_POLICY_OPTIONS_UNSUPPORTED")
    return PolicySource(name, table, permissive, command, roles, using, check)


def _parent(connection: Connection, before: dict[str, JsonValue], table: str) -> dict[str, JsonValue]:
    """参数为原连接/前像/限定表；返回已存在的非分区普通父表；对象不符抛真实 PG 拒绝。"""
    actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (table,)).scalar_one()
    candidates = [row for row in guard._entries(before, "relations") if row["oid"] == actual]
    if len(candidates) != 1:
        guard._deny(connection, "55000", "Q60_ITP_PARENT_NOT_IN_BEFORE")
    parent = candidates[0]
    namespace, name = table.split(".")
    namespace_oid: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_namespace WHERE nspname=%s", (namespace,)).scalar_one_or_none()
    tableguard._expect(connection, parent, {"relname": name, "relnamespace": namespace_oid,
        "relkind": "r", "relispartition": False, "relpersistence": "p"}, "parent")
    if connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_inherits WHERE inhrelid=%s OR inhparent=%s)", (actual, actual)).scalar_one() is not False:
        guard._deny(connection, "0A000", "Q60_ITP_INHERITANCE_UNSUPPORTED")
    return parent


def _delta(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
           parent: dict[str, JsonValue], identities: frozenset[tuple[str, str]],
           allowed: frozenset[str], flag: str | None) -> tuple[dict[str, JsonValue], dict[str, list[dict[str, JsonValue]]]]:
    """参数为锁、原前像、父表及本步允许的复合身份/目录/标志；返回验后像和新增行；旧行或额外对象漂移抛 PG 拒绝。"""
    after = tableguard.capture_table_catalog(connection, witness)
    if set(before) != set(after):
        guard._deny(connection, "55000", "Q60_ITP_BEFORE_KEYS_MISMATCH")
    adjusted = dict(before)
    if flag is not None:
        # CREATE 唯一允许改变旧父表的对应存在标志，其余旧行字段仍须逐字保持。
        rows: list[JsonValue] = []
        for row in guard._entries(before, "relations"):
            expected = dict(row)
            if row["oid"] == parent["oid"]:
                expected[flag] = True
            rows.append(expected)
        adjusted["relations"] = rows
    added: dict[str, list[dict[str, JsonValue]]] = {}
    for key in before:
        if key in _DEPENDENCIES:
            old = guard._entries(before, key)
            # 不同系统目录允许复用数值 OID，不能仅按 objid 隐去旧对象依赖。
            remaining = [row for row in guard._entries(after, key)
                         if (guard._oid(row, "classid"), guard._oid(row, "objid")) not in identities]
            if old != remaining:
                guard._deny(connection, "55000", "Q60_ITP_OLD_DEPENDENCY_CHANGED:" + key)
        elif key in allowed:
            added[key] = tableguard._new_rows(connection, adjusted, after, key, _ROW_IDENTITIES[key])
        elif adjusted[key] != after[key]:
            guard._deny(connection, "55000", "Q60_ITP_UNEXPECTED_CATALOG_MUTATION:" + key)
    return after, added


def _receipt(connection: Connection, source: bytes, class_name: str, row: dict[str, JsonValue],
             parent: dict[str, JsonValue], after: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为连接、原件、真实类/目录行、父表及验后像；返回实际核验回执；属主读取失败抛 PG 异常。"""
    owner = guard._oid(parent, "relowner")
    owner_name: JsonValue = connection.exec_driver_sql("SELECT rolname::text FROM pg_catalog.pg_roles WHERE oid=%s", (owner,)).scalar_one()
    class_oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (class_name,)).scalar_one()
    return {"validation_status": "ran", "result": "pass", "classid": class_name,
        "class_oid": class_oid, "oid": int(guard._oid(row)), "owner": owner, "owner_name": owner_name,
        "owner_basis": "index owner or trigger/policy parent-table owner; trigger/policy has no separate owner column",
        "catalog_row": row, "source_sha256": sha256(source).hexdigest(),
        "source_semantics_match": True, "exact_object_delta": True,
        "catalog": after}


def _index_columns(connection: Connection, before: dict[str, JsonValue], parent: dict[str, JsonValue],
                   specification: IndexSource) -> tuple[list[dict[str, JsonValue]], list[str], list[str], list[str]]:
    """参数为连接、原前像、父表及源索引键；返回实际原列及独立解析的 opclass/collation/排序；缺失或歧义抛 PG 拒绝。"""
    columns: list[dict[str, JsonValue]] = []
    classes: list[str] = []
    collations: list[str] = []
    options: list[str] = []
    for key in specification.keys:
        candidates = [row for row in guard._entries(before, "columns") if row["attrelid"] == parent["oid"] and row["attname"] == key.column and row["attisdropped"] is False]
        if len(candidates) != 1 or type(candidates[0]["attnum"]) is not int or candidates[0]["attnum"] <= 0:
            guard._deny(connection, "55000", "Q60_INDEX_COLUMN_MISSING")
        column = candidates[0]
        parameters: tuple[JsonValue, ...]
        if key.opclass is None:
            query = "SELECT o.oid::text FROM pg_catalog.pg_opclass o JOIN pg_catalog.pg_am a ON a.oid=o.opcmethod WHERE a.amname='btree' AND o.opcdefault AND o.opcintype=%s"
            parameters = (column["atttypid"],)
        else:
            namespace, name = key.opclass.split(".")
            query = "SELECT o.oid::text FROM pg_catalog.pg_opclass o JOIN pg_catalog.pg_am a ON a.oid=o.opcmethod JOIN pg_catalog.pg_namespace n ON n.oid=o.opcnamespace WHERE a.amname='btree' AND n.nspname=%s AND o.opcname=%s"
            parameters = (namespace, name)
        candidates_op: list[JsonValue] = [value for value in connection.exec_driver_sql(query, parameters).scalars()]
        if len(candidates_op) != 1 or not isinstance(candidates_op[0], str):
            guard._deny(connection, "0A000", "Q60_INDEX_OPCLASS_UNRESOLVED")
        collation: JsonValue = column["attcollation"]
        if key.collation is not None:
            namespace, name = key.collation.split(".")
            collation = connection.exec_driver_sql("SELECT c.oid::text FROM pg_catalog.pg_collation c JOIN pg_catalog.pg_namespace n ON n.oid=c.collnamespace WHERE n.nspname=%s AND c.collname=%s AND c.collencoding IN (-1,pg_catalog.pg_char_to_encoding(pg_catalog.current_setting('server_encoding')))", (namespace, name)).scalar_one_or_none()
        if not isinstance(collation, str):
            guard._deny(connection, "55000", "Q60_INDEX_COLLATION_MISSING")
        assert isinstance(candidates_op[0], str) and isinstance(collation, str)
        columns.append(column)
        classes.append(candidates_op[0])
        collations.append(collation)
        options.append(str(key.option))
    return columns, classes, collations, options


def _index_predicate(connection: Connection, parent: dict[str, JsonValue], index: dict[str, JsonValue],
                     specification: IndexSource) -> dict[str, JsonValue]:
    """参数为已验父表、新索引目录与源语义；返回源/实际谓词结构；缺失或不等价抛 PG 拒绝。

    比较使用父表实际列类型与 PG16 反解结果，不从已创建目录自签源期望；未知 AST 形状仍 fail closed。
    """
    actual: JsonValue = connection.exec_driver_sql(
        "SELECT pg_catalog.pg_get_expr(indpred,indrelid,false) FROM pg_catalog.pg_index WHERE indexrelid=%s::oid",
        (index["indexrelid"],),
    ).scalar_one()
    if actual is not None and not isinstance(actual, str):
        guard._deny(connection, "55000", "Q60_INDEX_PREDICATE_CATALOG_SHAPE")
    columns = read_expression_columns(connection, int(guard._oid(parent)))
    expected_structure = canonical_expression(specification.predicate, columns) if specification.predicate is not None else None
    actual_structure = canonical_expression(actual, columns) if isinstance(actual, str) else None
    # PG16 会把 WHERE TRUE 规约为空 indpred；这是唯一允许的“有源谓词/无目录谓词”等价形状。
    normalized_expected = None if expected_structure == {"boolean": True} else expected_structure
    if normalized_expected != actual_structure:
        guard._deny(connection, "55000", "Q60_INDEX_PREDICATE_MISMATCH")
    return {"source": expected_structure, "normalized_source": normalized_expected,
        "actual": actual_structure, "deparsed": actual}


def verify_created_index(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                         source: bytes) -> dict[str, JsonValue]:
    """参数为同根连接、原锁、表目录前像及原 CREATE INDEX；返回实际 OID/owner/完整目录核验；未知语义或漂移抛 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = _index_source(source)
    except (ValueError, IndexError):
        guard._deny(connection, "0A000", "Q60_INDEX_SOURCE_UNSUPPORTED")
        raise AssertionError("unreachable")
    parent = _parent(connection, before, specification.table)
    name = specification.table.split(".")[0] + "." + specification.name
    actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (name,)).scalar_one()
    if not isinstance(actual, str):
        guard._deny(connection, "55000", "Q60_INDEX_IDENTITY_MISSING")
    assert isinstance(actual, str)
    after, added = _delta(connection, witness, before, parent, frozenset(((_CLASS, actual),)),
                          frozenset(("relations", "indexes", "columns")), "relhasindex")
    if len(added["relations"]) != 1 or len(added["indexes"]) != 1:
        guard._deny(connection, "55000", "Q60_INDEX_OBJECT_SET_MISMATCH")
    relation, index = added["relations"][0], added["indexes"][0]
    method: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_am WHERE amname='btree'").scalar_one()
    tableguard._expect(connection, relation, {"oid": actual, "relname": specification.name,
        "relnamespace": parent["relnamespace"], "relowner": parent["relowner"], "relam": method,
        "relkind": "i", "relpersistence": "p", "relnatts": len(specification.keys), "reltype": "0",
        "reltoastrelid": "0", "relacl": None, "reloptions": None, "reltablespace": "0",
        "relispartition": False, "relpartbound": None, "relrowsecurity": False, "relforcerowsecurity": False}, name)
    columns, classes, collations, options = _index_columns(connection, before, parent, specification)
    tableguard._expect(connection, index, {"indexrelid": actual, "indrelid": parent["oid"],
        "indnatts": len(columns), "indnkeyatts": len(columns), "indisunique": specification.unique,
        "indnullsnotdistinct": False, "indisprimary": False, "indisexclusion": False,
        "indimmediate": True, "indisclustered": False, "indisvalid": True, "indcheckxmin": False,
        "indisready": True, "indislive": True, "indisreplident": False, "indexprs": None,
        "indkey": [column["attnum"] for column in columns], "indclass": [value for value in classes],
        "indcollation": [value for value in collations], "indoption": [int(value) for value in options]}, name)
    predicate = _index_predicate(connection, parent, index, specification)
    attributes = added["columns"]
    if len(attributes) != len(columns):
        guard._deny(connection, "55000", "Q60_INDEX_ATTRIBUTE_SET_MISMATCH")
    for number, (observed, column, collation) in enumerate(zip(attributes, columns, collations, strict=True), 1):
        tableguard._expect(connection, observed, {"attrelid": actual, "attnum": number,
            "attname": column["attname"], "atttypid": column["atttypid"], "atttypmod": column["atttypmod"],
            "attcollation": collation, "attisdropped": False, "atthasdef": False,
            "attidentity": "", "attgenerated": "", "attacl": None, "attoptions": None,
            "attfdwoptions": None, "attmissingval": None, "atthasmissing": False}, name)
    assert_migration_lock(connection, witness)
    receipt = _receipt(connection, source, "pg_catalog.pg_class", relation, parent, after)
    receipt["predicate"] = predicate
    return receipt


def _trigger_columns(connection: Connection, before: dict[str, JsonValue], parent: dict[str, JsonValue],
                     specification: TriggerSource) -> tuple[list[int], dict[str, ExpressionColumn]]:
    """参数为连接、前像、父表与触发器源；返回 UPDATE OF 列号及实际表达式列证据；列缺失抛 PG 拒绝。"""
    columns = read_expression_columns(connection, int(guard._oid(parent)))
    numbers: list[int] = []
    for name in specification.update_columns:
        candidates = [row for row in guard._entries(before, "columns")
                      if row["attrelid"] == parent["oid"] and row["attname"] == name and row["attisdropped"] is False]
        number = candidates[0]["attnum"] if len(candidates) == 1 else None
        if type(number) is not int or number <= 0:
            guard._deny(connection, "55000", "Q60_TRIGGER_UPDATE_COLUMN_MISSING")
        assert type(number) is int
        numbers.append(number)
    return numbers, columns


def _trigger_when(connection: Connection, identity: str, specification: TriggerSource,
                  columns: Mapping[str, ExpressionColumn]) -> tuple[JsonValue, JsonValue]:
    """参数为连接、触发器 OID、源语义和实际列；返回源/目录 WHEN 结构；伪关联或不等价抛 PG 拒绝。"""
    actual_definition: JsonValue = connection.exec_driver_sql(
        "SELECT pg_catalog.pg_get_triggerdef(%s::oid,false)", (identity,)).scalar_one()
    if not isinstance(actual_definition, str):
        guard._deny(connection, "55000", "Q60_TRIGGER_DEFINITION_SHAPE")
    assert isinstance(actual_definition, str)
    tokens = sql_tokens(actual_definition)
    actual = None
    if "when" in tokens:
        position = tokens.index("when")
        expression, end = _group(tokens, position + 1)
        if tokens[end:end + 2] != ("execute", "function"):
            guard._deny(connection, "55000", "Q60_TRIGGER_WHEN_DEFINITION_SHAPE")
        actual = " ".join(expression)
    if (specification.when is None) != (actual is None):
        guard._deny(connection, "55000", "Q60_TRIGGER_WHEN_PRESENCE_MISMATCH")
    if specification.when is None:
        return None, None
    assert isinstance(actual, str)
    for expression in (specification.when, actual):
        expression_tokens = sql_tokens(expression)
        for position, token in enumerate(expression_tokens):
            if token in ("old", "new") and expression_tokens[position + 1:position + 2] == (".",):
                name, _ = _name(expression_tokens, position + 2, False)
                if name not in columns:
                    guard._deny(connection, "55000", "Q60_TRIGGER_WHEN_COLUMN_MISSING")
    try:
        source_structure = canonical_expression(specification.when, columns)
        actual_structure = canonical_expression(actual, columns)
    except (ValueError, IndexError):
        guard._deny(connection, "0A000", "Q60_TRIGGER_WHEN_UNSUPPORTED")
        raise AssertionError("unreachable")
    if source_structure != actual_structure:
        guard._deny(connection, "55000", "Q60_TRIGGER_WHEN_MISMATCH")
    return source_structure, actual_structure


def _trigger_dependencies(connection: Connection, trigger_oid: str, constraint_oid: str | None,
                          function_oid: str, parent_oid: str, column_numbers: tuple[int, ...]) -> None:
    """参数为实际对象 OID 及已绑定列号；返回无；pg_depend 精确集不符抛 PG 拒绝。"""
    identities = [(_TRIGGER, trigger_oid)]
    if constraint_oid is not None:
        identities.append((_CONSTRAINT, constraint_oid))
    clauses = " OR ".join("(classid=%s::oid AND objid=%s::oid)" for _ in identities)
    parameters: list[str] = []
    for classid, object_oid in identities:
        parameters.extend((classid, object_oid))
    observed = set(connection.exec_driver_sql(
        "SELECT classid::text,objid::text,objsubid,refclassid::text,refobjid::text,refobjsubid,deptype "
        "FROM pg_catalog.pg_depend WHERE " + clauses, tuple(parameters)).tuples())
    expected: set[tuple[str, str, int, str, str, int, str]] = {
        (_TRIGGER, trigger_oid, 0, "1255", function_oid, 0, "n"),
        (_TRIGGER, trigger_oid, 0, _CLASS, parent_oid, 0, "a"),
    }
    expected.update((_TRIGGER, trigger_oid, 0, _CLASS, parent_oid, number, "n") for number in column_numbers)
    if constraint_oid is not None:
        expected.update({
            (_CONSTRAINT, constraint_oid, 0, _CLASS, parent_oid, 0, "a"),
            (_CONSTRAINT, constraint_oid, 0, _TRIGGER, trigger_oid, 0, "i"),
        })
    if observed != expected:
        guard._deny(connection, "55000", "Q60_TRIGGER_DEPENDENCY_SET_MISMATCH")


def verify_created_trigger(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                           source: bytes) -> dict[str, JsonValue]:
    """参数为同根连接、原锁、表目录前像及原 CREATE TRIGGER；返回真实身份及事件/参数核验；未知或不符抛 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = _trigger_source(source)
    except (ValueError, IndexError):
        guard._deny(connection, "0A000", "Q60_TRIGGER_SOURCE_UNSUPPORTED")
        raise AssertionError("unreachable")
    parent = _parent(connection, before, specification.table)
    actual: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_trigger WHERE tgrelid=%s AND tgname=%s", (parent["oid"], specification.name)).scalar_one_or_none()
    if not isinstance(actual, str):
        guard._deny(connection, "55000", "Q60_TRIGGER_IDENTITY_MISSING")
    assert isinstance(actual, str)
    constraint_oid: JsonValue = connection.exec_driver_sql(
        "SELECT NULLIF(tgconstraint,0)::text FROM pg_catalog.pg_trigger WHERE oid=%s", (actual,)).scalar_one()
    if specification.constraint != isinstance(constraint_oid, str):
        guard._deny(connection, "55000", "Q60_TRIGGER_CONSTRAINT_PRESENCE_MISMATCH")
    identities = {(_TRIGGER, actual)}
    if isinstance(constraint_oid, str):
        identities.add((_CONSTRAINT, constraint_oid))
    after, added = _delta(connection, witness, before, parent, frozenset(identities),
                          frozenset(("relations", "constraints", "triggers")), "relhastriggers")
    expected_constraints = 1 if specification.constraint else 0
    if added["relations"] or len(added["triggers"]) != 1 or len(added["constraints"]) != expected_constraints:
        guard._deny(connection, "55000", "Q60_TRIGGER_OBJECT_SET_MISMATCH")
    function: JsonValue = connection.exec_driver_sql("SELECT p.oid::text FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(%s) AND p.prorettype='pg_catalog.trigger'::regtype AND p.pronargs=0 AND p.prokind='f'", (specification.function + "()",)).scalar_one_or_none()
    if not isinstance(function, str) or connection.exec_driver_sql("SELECT pg_catalog.current_setting('server_encoding')").scalar_one() != "UTF8":
        guard._deny(connection, "0A000", "Q60_TRIGGER_FUNCTION_OR_ENCODING_UNSUPPORTED")
    assert isinstance(function, str)
    row = added["triggers"][0]
    update_columns, expression_columns = _trigger_columns(connection, before, parent, specification)
    when_source, when_actual = _trigger_when(connection, actual, specification, expression_columns)
    arguments = b"".join(argument.encode() + b"\x00" for argument in specification.arguments)
    trigger_attributes: list[JsonValue] = [number for number in update_columns]
    tableguard._expect(connection, row, {"oid": actual, "tgrelid": parent["oid"],
        "tgname": specification.name, "tgfoid": function, "tgtype": specification.event_type,
        "tgenabled": "O", "tgisinternal": False, "tgparentid": "0",
        "tgconstraint": constraint_oid if isinstance(constraint_oid, str) else "0",
        "tgconstrrelid": "0", "tgconstrindid": "0", "tgdeferrable": specification.deferrable,
        "tginitdeferred": specification.initially_deferred,
        "tgnargs": len(specification.arguments), "tgargs": "\\x" + arguments.hex(), "tgattr": trigger_attributes,
        "tgoldtable": None, "tgnewtable": None}, specification.name)
    if isinstance(constraint_oid, str):
        constraint = added["constraints"][0]
        tableguard._expect(connection, constraint, {"oid": constraint_oid, "conname": specification.name,
            "connamespace": parent["relnamespace"], "contype": "t", "condeferrable": specification.deferrable,
            "condeferred": specification.initially_deferred, "convalidated": True, "conrelid": parent["oid"],
            "contypid": "0", "conindid": "0", "conparentid": "0", "confrelid": "0", "conkey": None,
            "confkey": None, "conpfeqop": None, "conppeqop": None, "conffeqop": None,
            "confdelsetcols": None, "conexclop": None, "conbin": None}, specification.name)
    referenced = set(update_columns)
    if specification.when is not None:
        when_tokens = sql_tokens(specification.when)
        for position, token in enumerate(when_tokens):
            if token in ("old", "new") and when_tokens[position + 1:position + 2] == (".",):
                name, _ = _name(when_tokens, position + 2, False)
                candidates = [entry for entry in guard._entries(before, "columns")
                              if entry["attrelid"] == parent["oid"] and entry["attname"] == name]
                number = candidates[0]["attnum"] if len(candidates) == 1 else None
                if type(number) is not int:
                    guard._deny(connection, "55000", "Q60_TRIGGER_WHEN_COLUMN_MISSING")
                assert type(number) is int
                referenced.add(number)
    _trigger_dependencies(connection, actual, constraint_oid if isinstance(constraint_oid, str) else None,
                          function, guard._oid(parent), tuple(sorted(referenced)))
    assert_migration_lock(connection, witness)
    receipt = _receipt(connection, source, "pg_catalog.pg_trigger", row, parent, after)
    receipt["when"] = {"source": when_source, "actual": when_actual}
    return receipt


def _policy_expressions(connection: Connection, identity: str) -> tuple[str | None, str | None]:
    """参数为连接与实际 policy OID；返回 pg_catalog 搜索路径下的原生反解析原文；坏形状抛 ValueError/PG 异常。"""
    path: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    if not isinstance(path, str):
        raise ValueError("Q60_POLICY_SEARCH_PATH_INVALID")
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog',true)")
    row = connection.exec_driver_sql("SELECT pg_catalog.pg_get_expr(polqual,polrelid,false),pg_catalog.pg_get_expr(polwithcheck,polrelid,false) FROM pg_catalog.pg_policy WHERE oid=%s", (identity,)).one()
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (path,))
    result: list[str | None] = []
    for raw in row:
        if raw is None:
            result.append(None)
        elif isinstance(raw, str):
            result.append(raw)
        else:
            raise ValueError("Q60_POLICY_EXPRESSION_SHAPE")
    return result[0], result[1]


def _check_expression_tree(value: JsonValue) -> None:
    """参数为共享解析器 AST；返回无；未声明的函数或类型语义抛 ValueError，不借通用解析能力扩大准入。"""
    if isinstance(value, dict):
        function = value.get("function")
        if function is not None:
            if not isinstance(function, str) or function not in _EXPRESSION_FUNCTIONS:
                raise ValueError("Q60_POLICY_FUNCTION_UNSUPPORTED")
            arguments = value.get("arguments")
            if not isinstance(arguments, list):
                raise ValueError("Q60_POLICY_FUNCTION_ARGUMENTS_UNSUPPORTED")
            if function == "current_setting" and (len(arguments) not in (1, 2) or
                not isinstance(arguments[0], dict) or set(arguments[0]) != {"string", "type"} or
                arguments[0]["type"] != "text" or
                len(arguments) == 2 and arguments[1] not in ({"boolean": True}, {"boolean": False})):
                raise ValueError("Q60_POLICY_SETTING_ARGUMENTS_UNSUPPORTED")
        target = value.get("cast")
        if target is not None and (not isinstance(target, str) or target not in _EXPRESSION_CASTS):
            raise ValueError("Q60_POLICY_CAST_UNSUPPORTED")
        for child in value.values():
            _check_expression_tree(child)
    elif isinstance(value, list):
        for child in value:
            _check_expression_tree(child)


def _expression_semantics(source: str | None, columns: Mapping[str, ExpressionColumn]) -> JsonValue:
    """参数为独立表达式与已验父表列类型；返回共享解析器的有界结构；未知绑定/转义/有损 cast 抛 ValueError。"""
    if source is None:
        return None
    if _RESERVED_COLUMNS.intersection(columns):
        raise ValueError("Q60_POLICY_RESERVED_COLUMN_UNSUPPORTED")
    tokens = sql_tokens(source)
    for position, token in enumerate(tokens):
        if token.startswith("'"):
            _literal(token)
        if token == "::":
            # 共享比较器会规范数值 cast，先拒绝本 handler 尚未证明的类型转换。
            name, end = _name(tokens, position + 1, tokens[position + 2:position + 3] == (".",))
            if name.removeprefix("pg_catalog.") not in _EXPRESSION_CASTS or (
                "." in name and not name.startswith("pg_catalog.")
            ) or tokens[end:end + 1] == ("(",):
                raise ValueError("Q60_POLICY_CAST_UNSUPPORTED")
    result = canonical_expression(source, columns)
    _check_expression_tree(result)
    return result


def verify_created_policy(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                          source: bytes) -> dict[str, JsonValue]:
    """参数为同根连接、原锁、表目录前像及原 CREATE POLICY；返回实际模式/角色/表达式核验；未知语义或漂移抛 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = _policy_source(source)
    except (ValueError, IndexError):
        guard._deny(connection, "0A000", "Q60_POLICY_SOURCE_UNSUPPORTED")
        raise AssertionError("unreachable")
    parent = _parent(connection, before, specification.table)
    actual: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_policy WHERE polrelid=%s AND polname=%s", (parent["oid"], specification.name)).scalar_one_or_none()
    if not isinstance(actual, str):
        guard._deny(connection, "55000", "Q60_POLICY_IDENTITY_MISSING")
    assert isinstance(actual, str)
    after, added = _delta(connection, witness, before, parent, frozenset(((_POLICY, actual),)),
                          frozenset(("policies",)), None)
    if len(added["policies"]) != 1:
        guard._deny(connection, "55000", "Q60_POLICY_OBJECT_SET_MISMATCH")
    roles: list[JsonValue] = []
    for name in specification.roles:
        role: JsonValue = "0" if name == "public" else connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_roles WHERE rolname=%s", (name,)).scalar_one_or_none()
        if not isinstance(role, str):
            guard._deny(connection, "55000", "Q60_POLICY_ROLE_MISSING")
        roles.append(role)
    row = added["policies"][0]
    tableguard._expect(connection, row, {"oid": actual, "polname": specification.name,
        "polrelid": parent["oid"], "polcmd": specification.command,
        "polpermissive": specification.permissive}, specification.name)
    observed_roles = row["polroles"]
    if not isinstance(observed_roles, list) or sorted(str(role) for role in observed_roles) != sorted(str(role) for role in roles):
        guard._deny(connection, "55000", "Q60_POLICY_ROLE_SET_MISMATCH")
    try:
        using, check = _policy_expressions(connection, actual)
        columns = read_expression_columns(connection, int(guard._oid(parent)))
        source_using = _expression_semantics(specification.using, columns)
        source_check = _expression_semantics(specification.check, columns)
        actual_using = _expression_semantics(using, columns)
        actual_check = _expression_semantics(check, columns)
    except (ValueError, IndexError):
        guard._deny(connection, "0A000", "Q60_POLICY_EXPRESSION_UNSUPPORTED")
        raise AssertionError("unreachable")
    if actual_using != source_using or actual_check != source_check:
        guard._deny(connection, "55000", "Q60_POLICY_EXPRESSION_SOURCE_MISMATCH")
    assert_migration_lock(connection, witness)
    return _receipt(connection, source, "pg_catalog.pg_policy", row, parent, after)
