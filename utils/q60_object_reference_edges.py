"""从固定 v2 原 selector 和 PG16 AST 构造对象依赖；不使用来源相邻关系或猜测 DO 创建者。"""

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from pglast.parser import ParseError

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source

_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v2.json"
_POLICY_SHA = "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"
_BUILTIN_TYPES = frozenset((*order._BUILTIN_TYPES, *order._BUILTIN_TYPES.values(),
    "trigger", "event_trigger", "name", "cstring", "internal", "regtype", "regnamespace", "regrole",
    "anyelement", "anyarray", "anynonarray", "anyenum", "anyrange", "anymultirange",
    "anycompatible", "anycompatiblearray", "anycompatiblenonarray", "anycompatiblerange", "anycompatiblemultirange"))
_INPUT_MODES = frozenset(("FUNC_PARAM_DEFAULT", "FUNC_PARAM_IN", "FUNC_PARAM_INOUT", "FUNC_PARAM_VARIADIC"))
_RELATION_OPERATIONS = frozenset(("CreateStmt", "CreateForeignTableStmt", "AlterTableStmt", "IndexStmt", "CreateTrigStmt"))
_TYPE_FIELDS = frozenset(("typeName", "argType", "returnType", "baseType"))
_SUPPORTED_OPERATIONS = frozenset((
    "CreateFunctionStmt", "CreateRoleStmt", "CreateSchemaStmt", "CreateStmt", "ViewStmt", "CreateSeqStmt",
    "CompositeTypeStmt", "CreateEnumStmt", "CreateDomainStmt", "CreateTrigStmt", "CreatePolicyStmt",
    "AlterPolicyStmt", "IndexStmt", "AlterTableStmt", "AlterOwnerStmt", "AlterFunctionStmt", "GrantStmt", "GrantRoleStmt",
))
_OBJECT_KINDS = {
    "OBJECT_TABLE": "relation", "OBJECT_VIEW": "relation", "OBJECT_MATVIEW": "relation",
    "OBJECT_SEQUENCE": "relation", "OBJECT_TYPE": "type", "OBJECT_SCHEMA": "schema",
    "OBJECT_FUNCTION": "function", "OBJECT_PROCEDURE": "procedure", "OBJECT_ROUTINE": "function",
}


@dataclass(frozen=True)
class StatementSource:
    """一个真实原 selector 的身份、原字节、来源证明及固定策略的 replacement 标记。"""

    identity: str
    source: bytes
    provenance: dict[str, JsonValue]
    replacement: bool = False


@dataclass(frozen=True, order=True)
class ObjectKey:
    """静态对象类别与完整身份；函数身份含输入类型，trigger 身份含实际父表。"""

    kind: str
    name: str


@dataclass(frozen=True)
class Reference:
    """原生 AST 直接引用及其语义原因，不携带同源前一语句等位置推断。"""

    key: ObjectKey
    reason: str
    ast_path: str


def _names(value: JsonValue) -> tuple[str, ...]:
    """解码原生标识符列表，保留 quoted identifier 的原大小写。

    Args:
        value: 原生 String 节点列表。
    Returns:
        有序标识符元组。
    Raises:
        ValueError: 原生形状或文本类型错误。
    """
    return tuple(order.text_value(pgast.record(pgast.record(item)["String"])["sval"]) for item in pgast.array(value))


def _relation(value: JsonValue) -> str:
    """解码 RangeVar 身份，不假设未知 search_path。

    Args:
        value: 原生 RangeVar 内容。
    Returns:
        限定或原样未限定的关系名。
    Raises:
        ValueError: 原生记录或标识类型错误。
    """
    node = pgast.record(value)
    name = order.text_value(node["relname"])
    schema = node.get("schemaname")
    return order.text_value(schema) + "." + name if schema is not None else name


def _type(value: JsonValue) -> str:
    """规范化原生类型别名及数组输入身份，不解析数据库实际类型。

    Args:
        value: TypeName 内容。
    Returns:
        规范类型身份；内建别名使用 pg_catalog 限定。
    Raises:
        ValueError: 缺少类型名称、百分号类型或形状不支持。
    """
    node = pgast.record(value)
    if node.get("pct_type"):
        raise ValueError("Q60_OBJECT_PERCENT_TYPE_UNPROVEN")
    parts = _names(node["names"])
    if len(parts) == 1 and parts[0] in _BUILTIN_TYPES:
        parts = ("pg_catalog", order._BUILTIN_TYPES.get(parts[0], parts[0]))
    return ".".join(parts) + ("[]" if node.get("arrayBounds") else "")


def _function(node: dict[str, JsonValue], *, declaration: bool) -> str:
    """取得 CREATE 或 ObjectWithArgs 的完整输入签名，禁止用 OWNER 当创建者。

    Args:
        node: 原生函数声明或对象身份。
        declaration: 是否真实 CREATE 声明。
    Returns:
        函数名和全部输入参数类型组成的身份。
    Raises:
        ValueError: 原生节点形状错误。
    """
    name = ".".join(_names(node["funcname" if declaration else "objname"]))
    arguments: list[str] = []
    if declaration:
        for value in pgast.array(node.get("parameters", [])):
            parameter = pgast.record(pgast.record(value)["FunctionParameter"])
            if parameter.get("mode", "FUNC_PARAM_DEFAULT") in _INPUT_MODES:
                arguments.append(_type(parameter["argType"]))
    else:
        for value in pgast.array(node.get("objargs", [])):
            arguments.append(_type(pgast.record(value)["TypeName"]))
    return name + "(" + ",".join(arguments) + ")"


def _walk(value: JsonValue, path: str = "$") -> Iterator[tuple[str, dict[str, JsonValue]]]:
    """保留原生节点路径遍历 JSON，绝不解析 DO 或函数 AS 字符串伪装的 SQL。

    Args:
        value: 当前原生 JSON 子树。
        path: 当前证据路径。
    Yields:
        每个实际记录节点及其路径。
    Raises:
        无；JSON 标量不是 SQL 节点。
    """
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            yield from _walk(child, path + "." + key)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, path + f"[{index}]")


def _unique_key(relation: str, columns: tuple[str, ...]) -> ObjectKey:
    """为可匹配 FK 的唯一列集合构造确定性身份。

    Args:
        relation: 实际父关系名。
        columns: 唯一键列或 FK 指定引用列。
    Returns:
        不依赖约束名字和来源顺序的唯一键身份。
    Raises:
        无。
    """
    return ObjectKey("unique_key", relation + "(" + ",".join(sorted(columns)) + ")")


def _constraint_creators(node: dict[str, JsonValue], relation: str, column: str | None = None) -> set[ObjectKey]:
    """提取原 ADD 或内联约束的真实创建身份及可供 FK 使用的唯一键。

    Args:
        node: Constraint 内容。
        relation: 当前约束所属关系。
        column: 列内联约束所属列，非列约束为空。
    Returns:
        约束、主键及非延迟唯一键身份集合。
    Raises:
        ValueError: 原生字段形状错误。
    """
    result: set[ObjectKey] = set()
    if "conname" in node:
        result.add(ObjectKey("constraint", relation + "." + order.text_value(node["conname"])))
    if node.get("contype") in ("CONSTR_PRIMARY", "CONSTR_UNIQUE") and not node.get("deferrable"):
        columns = (column,) if column is not None else _names(node.get("keys", []))
        if columns:
            result.add(_unique_key(relation, columns))
        if node["contype"] == "CONSTR_PRIMARY":
            result.add(ObjectKey("primary_key", relation))
    return result


def _creators(operation: str, node: dict[str, JsonValue]) -> set[ObjectKey]:
    """仅从原生创建节点登记对象，ALTER 只允许登记实际 ADD CONSTRAINT。

    Args:
        operation: 原生顶层操作类别。
        node: 原生操作内容。
    Returns:
        本语句原子创建的对象身份；DO 和普通 ALTER 永不成为创建者。
    Raises:
        ValueError: 支持操作的原生字段不完整。
    """
    result: set[ObjectKey] = set()
    if operation == "CreateFunctionStmt":
        result.add(ObjectKey("procedure" if node.get("is_procedure") else "function", _function(node, declaration=True)))
    elif operation == "CreateRoleStmt":
        result.add(ObjectKey("role", order.text_value(node["role"])))
    elif operation == "CreateSchemaStmt":
        result.add(ObjectKey("schema", order.text_value(node["schemaname"])))
    elif operation in ("CompositeTypeStmt", "CreateEnumStmt", "CreateDomainStmt"):
        name = _relation(node["typevar"]) if operation == "CompositeTypeStmt" else ".".join(_names(node["typeName" if operation == "CreateEnumStmt" else "domainname"]))
        result.add(ObjectKey("type", name))
    elif operation in ("CreateStmt", "ViewStmt", "CreateSeqStmt"):
        relation = _relation(node["view" if operation == "ViewStmt" else "sequence" if operation == "CreateSeqStmt" else "relation"])
        result.add(ObjectKey("relation", relation))
        if operation != "CreateSeqStmt":
            result.add(ObjectKey("type", relation))
        if operation == "CreateStmt":
            for value in pgast.array(node.get("tableElts", [])):
                element = pgast.record(value)
                if "Constraint" in element:
                    result.update(_constraint_creators(pgast.record(element["Constraint"]), relation))
                elif "ColumnDef" in element:
                    column = pgast.record(element["ColumnDef"])
                    for constraint in pgast.array(column.get("constraints", [])):
                        result.update(_constraint_creators(pgast.record(pgast.record(constraint)["Constraint"]), relation, order.text_value(column["colname"])))
    elif operation in ("CreateTrigStmt", "CreatePolicyStmt"):
        relation = _relation(node["relation" if operation == "CreateTrigStmt" else "table"])
        result.add(ObjectKey("trigger" if operation == "CreateTrigStmt" else "policy", relation + "." + order.text_value(node["trigname" if operation == "CreateTrigStmt" else "policy_name"])))
    elif operation == "IndexStmt":
        relation = _relation(node["relation"])
        if "idxname" in node:
            result.add(ObjectKey("index", relation.rsplit(".", 1)[0] + "." + order.text_value(node["idxname"])))
        elements = [pgast.record(pgast.record(value)["IndexElem"]) for value in pgast.array(node.get("indexParams", []))]
        if node.get("unique") and not node.get("whereClause") and elements and all("name" in element and "expr" not in element for element in elements):
            result.add(_unique_key(relation, tuple(order.text_value(element["name"]) for element in elements)))
    elif operation == "AlterTableStmt":
        relation = _relation(node["relation"])
        for value in pgast.array(node.get("cmds", [])):
            command = pgast.record(pgast.record(value)["AlterTableCmd"])
            if command.get("subtype") == "AT_AddConstraint":
                result.update(_constraint_creators(pgast.record(pgast.record(command["def"])["Constraint"]), relation))
    return result


def _object_reference(value: JsonValue, kind: str) -> ObjectKey:
    """解码 GRANT 或 OWNER 的对象身份，函数按实际参数而非名字猜测。

    Args:
        value: 原生对象身份节点。
        kind: 原生 OBJECT 类别。
    Returns:
        可与真实创建者匹配的对象键。
    Raises:
        ValueError: 类别或原生表示尚未支持。
    """
    category = _OBJECT_KINDS.get(kind)
    if category is None:
        raise ValueError("Q60_OBJECT_REFERENCE_KIND_UNSUPPORTED:" + kind)
    if isinstance(value, list):
        return ObjectKey(category, ".".join(_names(value)))
    node = pgast.record(value)
    if "ObjectWithArgs" in node:
        return ObjectKey(category, _function(pgast.record(node["ObjectWithArgs"]), declaration=False))
    if "RangeVar" in node:
        return ObjectKey(category, _relation(node["RangeVar"]))
    if "List" in node:
        return ObjectKey(category, ".".join(_names(pgast.record(node["List"])["items"])))
    if "String" in node:
        return ObjectKey(category, order.text_value(pgast.record(node["String"])["sval"]))
    raise ValueError("Q60_OBJECT_REFERENCE_SHAPE_UNSUPPORTED")


def _references(operation: str, node: dict[str, JsonValue], created: set[ObjectKey]) -> tuple[Reference, ...]:
    """提取支持范围内实际对象引用；不扫描 AS 字符串，不增加 sourceprev。

    Args:
        operation: 原生操作类别。
        node: 完整原生子树。
        created: 本语句创建的对象，用于独立 schema 前驱。
    Returns:
        带原生路径和明确原因的引用集合。
    Raises:
        ValueError: 必需引用的原生表示不支持，交上层保留未证而不是清除阻断。
    """
    result: list[Reference] = []
    if operation in _RELATION_OPERATIONS and "relation" in node:
        result.append(Reference(ObjectKey("relation", _relation(node["relation"])), "target_relation", "$.relation"))
    if operation in ("CreatePolicyStmt", "AlterPolicyStmt"):
        result.append(Reference(ObjectKey("relation", _relation(node["table"])), "policy_table", "$.table"))
    if operation == "CreateTrigStmt":
        result.append(Reference(ObjectKey("function", ".".join(_names(node["funcname"])) + "()"), "trigger_function", "$.funcname"))
    if operation in ("AlterOwnerStmt", "GrantStmt"):
        kind = order.text_value(node["objectType" if operation == "AlterOwnerStmt" else "objtype"])
        values = [node["object"]] if operation == "AlterOwnerStmt" else pgast.array(node.get("objects", []))
        for index, value in enumerate(values):
            target = _object_reference(value, "OBJECT_SCHEMA" if node.get("targtype") == "ACL_TARGET_ALL_IN_SCHEMA" else kind)
            result.append(Reference(target, "owner_target" if operation == "AlterOwnerStmt" else "grant_target", f"$.objects[{index}]"))
    if operation == "GrantRoleStmt":
        for index, value in enumerate(pgast.array(node.get("granted_roles", []))):
            role = order.text_value(pgast.record(pgast.record(value)["AccessPriv"])["priv_name"])
            result.append(Reference(ObjectKey("role", role), "granted_role", f"$.granted_roles[{index}]"))
    if operation == "AlterFunctionStmt":
        result.append(Reference(_object_reference({"ObjectWithArgs": node["func"]}, "OBJECT_FUNCTION"), "alter_function_target", "$.func"))
    if operation == "AlterTableStmt":
        relation = _relation(node["relation"])
        for index, value in enumerate(pgast.array(node.get("cmds", []))):
            command = pgast.record(pgast.record(value)["AlterTableCmd"])
            if command.get("subtype") == "AT_ChangeOwner":
                result.append(Reference(ObjectKey("relation", relation), "owner_target", f"$.cmds[{index}].AlterTableCmd"))
            if command.get("subtype") in ("AT_EnableAlwaysTrig", "AT_EnableReplicaTrig", "AT_EnableTrig", "AT_DisableTrig"):
                result.append(Reference(ObjectKey("trigger", relation + "." + order.text_value(command["name"])), "alter_existing_trigger", f"$.cmds[{index}]"))
    for key in created:
        if key.kind not in ("role", "schema", "unique_key", "primary_key", "constraint", "trigger", "policy") and "." in key.name:
            result.append(Reference(ObjectKey("schema", key.name.split(".", 1)[0]), "creation_namespace", "$"))
    for path, value in _walk(node):
        if "RangeVar" in value:
            result.append(Reference(ObjectKey("relation", _relation(value["RangeVar"])), "native_relation_reference", path))
        if "roletype" in value and value["roletype"] == "ROLESPEC_CSTRING":
            result.append(Reference(ObjectKey("role", order.text_value(value["rolename"])), "native_role_reference", path))
        if "FuncCall" in value:
            call = pgast.record(value["FuncCall"])
            result.append(Reference(ObjectKey("function_name", ".".join(_names(call["funcname"]))), "native_call_name_not_overload_resolution", path))
        for field in _TYPE_FIELDS:
            if field in value and isinstance(value[field], dict):
                result.append(Reference(ObjectKey("type", _type(value[field]).removesuffix("[]")), "native_type_reference", path + "." + field))
        if "TypeName" in value:
            result.append(Reference(ObjectKey("type", _type(value["TypeName"]).removesuffix("[]")), "native_type_reference", path))
        if "Constraint" in value:
            constraint = pgast.record(value["Constraint"])
            if constraint.get("contype") == "CONSTR_FOREIGN":
                relation = _relation(constraint["pktable"])
                result.append(Reference(ObjectKey("relation", relation), "foreign_key_relation", path + ".pktable"))
                columns = _names(constraint.get("pk_attrs", []))
                target = _unique_key(relation, columns) if columns else ObjectKey("primary_key", relation)
                result.append(Reference(target, "foreign_key_unique_creator", path))
    return tuple(result)


def analyze_object_reference_edges(statements: tuple[StatementSource, ...]) -> dict[str, JsonValue]:
    """对真实原件或纯测试输入构造对象边及未证证据，不推断执行成功或修改 ACL 状态。

    Args:
        statements: 唯一身份、原字节及独立来源；replacement 必须来自固定策略。
    Returns:
        edges、provenance、missing_refs、原生创建者及隔离摘要；installable 始终为假。
    Raises:
        ValueError: 输入身份重复；原生解析或支持范围缺口作为 missing_refs 保留。
    """
    by_id = {statement.identity: statement for statement in statements}
    if len(by_id) != len(statements):
        raise ValueError("Q60_OBJECT_DUPLICATE_STEP")
    creators: dict[ObjectKey, list[str]] = {}
    references: dict[str, tuple[Reference, ...]] = {}
    missing: list[JsonValue] = []
    quarantined: list[JsonValue] = []
    false_flags: list[JsonValue] = []
    function_variants: dict[ObjectKey, list[str]] = {}
    operations: dict[str, str] = {}
    for statement in statements:
        try:
            tree = pgast.parse_statement(statement.source)
            operation, = tree
            node = pgast.record(tree[operation])
            operations[statement.identity] = operation
            created = _creators(operation, node)
            if operation == "CreateFunctionStmt":
                for key in created:
                    function_variants.setdefault(key, []).append(statement.identity)
            replacement = node.get("replace") is True or operation == "CreateFunctionStmt" and statement.replacement
            if replacement:
                quarantined.append({"id": statement.identity, "reason": "replacement_not_a_canonical_creator", "source": statement.provenance})
            else:
                for key in created:
                    creators.setdefault(key, []).append(statement.identity)
                if statement.replacement and created:
                    false_flags.append({"id": statement.identity, "native_operation": operation,
                        "reason": "static_replacement_flag_not_a_native_replacement_identity_only",
                        "old_policy_flag_unchanged": True, "source": statement.provenance})
            references[statement.identity] = _references(operation, node, created)
            if operation not in _SUPPORTED_OPERATIONS:
                missing.append({"consumer": statement.identity, "reason": "DO_creator_and_references_unproven" if operation == "DoStmt" else "native_operation_scope_unproven", "operation": operation, "source": statement.provenance})
            if operation == "GrantStmt" and node.get("targtype") != "ACL_TARGET_OBJECT":
                missing.append({"consumer": statement.identity, "reason": "grant_wildcard_targets_unproven", "source": statement.provenance})
        except (ValueError, KeyError, IndexError, ParseError) as error:
            missing.append({"consumer": statement.identity, "reason": "native_reference_scope_unproven", "detail": str(error), "source": statement.provenance})
    function_names: dict[str, list[str]] = {}
    for key, candidates in creators.items():
        if key.kind == "function":
            function_names.setdefault(key.name.split("(", 1)[0], []).extend(candidates)
    edges: set[tuple[str, str]] = set()
    provenance: list[JsonValue] = []
    seen_missing: set[tuple[str, str, str]] = set()
    for consumer, items in references.items():
        for reference in items:
            key = reference.key
            if key.name.startswith("pg_catalog.") or key.kind == "schema" and key.name in ("pg_catalog", "public", "information_schema"):
                continue
            candidates = function_names.get(key.name, []) if key.kind == "function_name" else creators.get(key, [])
            candidates = list(dict.fromkeys(candidates))
            if len(candidates) != 1:
                identity = (consumer, key.kind, key.name)
                if identity not in seen_missing:
                    seen_missing.add(identity)
                    missing.append({"consumer": consumer, "kind": key.kind, "reference": key.name,
                        "reason": "ambiguous_native_creators" if candidates else "no_native_creator_external_or_DO_evidence_required",
                        "candidates": [candidate for candidate in candidates], "ast_path": reference.ast_path, "source": by_id[consumer].provenance})
                continue
            creator = candidates[0]
            if creator == consumer:
                continue
            edges.add((consumer, creator))
            provenance.append({"consumer": consumer, "requires": creator, "kind": key.kind,
                "reference": key.name, "reason": reference.reason, "ast_path": reference.ast_path,
                "consumer_source": by_id[consumer].provenance, "creator_source": by_id[creator].provenance})
    conflicts: list[JsonValue] = [{"kind": key.kind, "name": key.name, "runtime_blocked": True,
        "reason": "multiple_native_CREATE_variants_identity_plan_not_implementation_selection",
        "variants": [{"id": identity, "source": by_id[identity].provenance} for identity in identities]}
        for key, identities in sorted(function_variants.items()) if len(identities) > 1]
    return {"format": "DAYU_Q60_OBJECT_REFERENCE_EDGES_V1", "database_access": False, "sql_executed": False,
        "installable": False, "source_adjacency_used": False, "acl_status_changed": False,
        "creator_identity_only": True, "function_implementation_resolution": "not_attested",
        "edges": [{"consumer": consumer, "requires": creator} for consumer, creator in sorted(edges)],
        "provenance": provenance, "missing_refs": missing, "quarantined_replacements": quarantined,
        "static_replacement_false_flags": false_flags, "function_identity_conflicts": conflicts,
        "creators": [{"kind": key.kind, "name": key.name, "candidates": [identity for identity in candidates]}
            for key, candidates in sorted(creators.items())],
        "native_operations": {identity: operation for identity, operation in operations.items()},
        "summary": {"steps": len(statements), "edges": len(edges), "missing_refs": len(missing),
            "quarantined_replacements": len(quarantined), "static_replacement_false_flags": len(false_flags),
            "runtime_blocked_function_groups": len(conflicts)}}


def build_object_reference_edges(root: Path) -> dict[str, JsonValue]:
    """读取固定 v2 的每份原资产和 selector，构造纯对象引用边，不重写旧 requires 或任何 JSON。

    Args:
        root: 当前仓库根目录，归档根按既有 read_source 契约取其父目录。
    Returns:
        对象边及来源、缺证摘要；未知 DO、生成 selector 缺失及原 ACL 阻断均不被清除。
    Raises:
        ValueError: 固定策略、整份源字节、selector 或语句摘要漂移。
        OSError: 原件无法读取。
    """
    raw = (root / _POLICY).read_bytes()
    if sha256(raw).hexdigest() != _POLICY_SHA:
        raise ValueError("Q60_OBJECT_POLICY_PIN_DRIFT")
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    plan = pgast.record(document)
    cache: dict[str, bytes] = {}
    digests: dict[str, str] = {}
    statements: list[StatementSource] = []
    skipped: list[JsonValue] = []
    for step in order.rows(plan, "steps"):
        identity = order.text_value(step["id"])
        reference = pgast.record(step["source_reference"])
        if reference.get("source") is None:
            continue
        path = order.text_value(reference["source"])
        if path not in cache:
            cache[path] = read_source(root, root.parent, path)
            digests[path] = sha256(cache[path]).hexdigest()
        source = cache[path]
        if len(source) != reference["asset_bytes"] or digests[path] != reference["asset_sha256"]:
            raise ValueError("Q60_OBJECT_ASSET_DRIFT:" + path)
        selector = reference.get("selector")
        if not isinstance(selector, list):
            skipped.append({"consumer": identity, "reason": "generated_or_missing_selector_unproven", "source": reference})
            continue
        if len(selector) != 2:
            raise ValueError("Q60_OBJECT_SELECTOR_INVALID:" + identity)
        start, end = selector
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source):
            raise ValueError("Q60_OBJECT_SELECTOR_INVALID:" + identity)
        selected = source[start:end]
        if sha256(selected).hexdigest() != reference["sha256"]:
            raise ValueError("Q60_OBJECT_STATEMENT_DRIFT:" + identity)
        unresolved = [order.text_value(value) for value in pgast.array(step["static_unresolved"])]
        statements.append(StatementSource(identity, selected, reference, "replacement" in unresolved))
    result = analyze_object_reference_edges(tuple(statements))
    result["missing_refs"] = [*pgast.array(result["missing_refs"]), *skipped]
    summary = pgast.record(result["summary"])
    summary["missing_refs"] = len(pgast.array(result["missing_refs"]))
    summary["source_assets_hashed"] = len(cache)
    result["policy_sha256"] = _POLICY_SHA
    return result
