"""验证原 D.2 目录行、原生名称与有序 ACL 的纯数据规则。"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from json import dumps, loads
from re import fullmatch, search
from typing import NoReturn, TypeAlias, cast

Json: TypeAlias = str | bool | int | float | None | Sequence["Json"] | Mapping[str, "Json"]
Row: TypeAlias = Mapping[str, Json]
RawCatalog: TypeAlias = dict[str, str]
Address: TypeAlias = tuple[int, int, int]
Atom: TypeAlias = str | int | tuple["Atom", ...]
Symbol: TypeAlias = tuple[Atom, ...]
Symbols: TypeAlias = dict[Address, Symbol]


class MatchError(RuntimeError):
    """当前库的目录证据无法满足原 D.2 合同。"""


def require(condition: bool, reason: str) -> None:
    """核对 condition，失败时以 reason 抛出 MatchError。"""
    if not condition:
        raise MatchError(reason)


def digest(raw: bytes | str) -> str:
    """返回原字节或 UTF-8 文本 raw 的 SHA-256。"""
    return sha256(raw.encode() if isinstance(raw, str) else raw).hexdigest()


def json_bytes(value: Json) -> bytes:
    """按原 D.2 格式编码 value，非法浮点由 JSON 编码器拒绝。"""
    return dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _unique_pairs(pairs: list[tuple[str, Json]]) -> dict[str, Json]:
    """按 pairs 形成 JSON 映射，重复键抛 MatchError。"""
    result: dict[str, Json] = {}
    for key, value in pairs:
        require(key not in result, "MATCH_DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _invalid_constant(value: str) -> NoReturn:
    """拒绝 JSON 非有限浮点常量 value。"""
    raise MatchError(f"MATCH_INVALID_JSON_CONSTANT:{value}")


def read_json(raw: bytes | str) -> Json:
    """解码 raw，重复键和非有限值抛 MatchError，语法错误由 JSON 解码器拒绝。"""
    return cast(Json, loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant))


def as_row(value: Json) -> Row:
    """返回 value 的 JSON 对象，形状不符抛 MatchError。"""
    if not isinstance(value, dict):
        raise MatchError("MATCH_EXPECTED_JSON_OBJECT")
    return cast(Row, value)


def as_array(value: Json) -> list[Json]:
    """返回 value 的原始 JSON 数组，形状不符抛 MatchError。"""
    if not isinstance(value, list):
        raise MatchError("MATCH_EXPECTED_JSON_ARRAY")
    return value


def as_text(value: Json) -> str:
    """返回 value 的 JSON 字符串，形状不符抛 MatchError。"""
    if not isinstance(value, str):
        raise MatchError("MATCH_EXPECTED_JSON_TEXT")
    return value


def as_int(value: Json) -> int:
    """返回 value 的原生 JSON 整数，布尔及其它值抛 MatchError。"""
    if type(value) is not int:
        raise MatchError("MATCH_EXPECTED_JSON_INTEGER")
    return value


def catalog_oid(value: Json) -> int:
    """返回原 PG JSON OID 字符串 value 的整数，不合规格时抛 MatchError。"""
    token = as_text(value)
    require(fullmatch(r"0|[1-9][0-9]{0,9}", token) is not None, "MATCH_CATALOG_OID_SHAPE")
    parsed = int(token)
    require(parsed < 2**32, "MATCH_CATALOG_OID_RANGE")
    return parsed


def address(parts: Iterable[Json]) -> Address:
    """验证 parts 的原 PG 物理三元组并返回实物地址，失配抛 MatchError。"""
    class_id, oid, subid = map(as_int, parts)
    require(class_id > 0 and oid > 0, "MATCH_PHYSICAL_ADDRESS")
    return class_id, oid, subid


def native_address(row: Row, prefix: str = "") -> Address:
    """从 row 的 prefix 地址字段取物理三元组，失配抛 MatchError。"""
    return address(row[prefix + field] for field in ("classid", "objid", "objsubid"))


def class_ids(witness: Row) -> dict[str, int]:
    """读取 witness 的 catalog 类 OID 映射，类声明冲突抛 MatchError。"""
    result: dict[str, int] = {}
    for value in as_array(witness["catalog_class_declarations"]):
        row = as_row(value)
        name, oid = as_text(row["catalog_class"]), as_int(row["catalog_class_oid"])
        require(result.setdefault(name, oid) == oid, "MATCH_NATIVE_CLASS_DECLARATION")
    return result


def kind_of(raw_key: str) -> str:
    """返回 raw_key 的目录对象种类。"""
    return raw_key.partition(":")[0]


def _by_oid(values: Json) -> dict[int, Row]:
    """对 values 的 OID 行构造映射，重复身份或形状不符抛 MatchError。"""
    result: dict[int, Row] = {}
    for value in as_array(values):
        row = as_row(value)
        oid = as_int(row["oid"])
        require(oid not in result, "MATCH_DUPLICATE_OID_EVIDENCE")
        result[oid] = row
    return result


def _bind_toast(
    witness: Row, typed: Row, symbols: Symbols, relation_class: int,
) -> None:
    """按 witness 的实际父关系和 typed 列证据绑定 TOAST 身份，失配抛 MatchError。"""
    per_relation: dict[int, set[Address]] = defaultdict(set)
    for physical in symbols:
        if physical[0] == relation_class:
            per_relation[physical[1]].add(physical)
    for value in as_array(typed["toast_attributes"]):
        row = as_row(value)
        physical = address((relation_class, row["attrelid"], row["attnum"]))
        per_relation[physical[1]].add(physical)
    for value in as_array(witness["bounded_toast_and_index"]):
        row = as_row(value)
        parent = symbols[address((relation_class, row["owning_relation_oid"], 0))]
        for field, kind in (("toast_oid", "TOAST_TABLE"), ("index_oid", "TOAST_INDEX")):
            members = per_relation[as_int(row[field])]
            require(bool(members), "MATCH_TOAST_PROOF_MISSING")
            for physical in members:
                symbols[physical] = kind, parent, physical[2]


def _bind_trigger(
    row: Row, key_oid: int, symbols: Symbols, classes: dict[str, int],
    constraints: dict[str, Row], trigger_render: dict[int, Row],
) -> None:
    """绑定经过原生 FK 约束证据解释的生成 trigger 名，失配抛 MatchError。"""
    match = fullmatch(r"RI_ConstraintTrigger_([ac])_([0-9]+)", as_text(row["tgname"]))
    if match is None:
        return
    fk_oid = catalog_oid(row["tgconstraint"])
    require(row["tgisinternal"] is True and constraints[str(fk_oid)]["contype"] == "f"
            and catalog_oid(row["oid"]) == key_oid == int(match[2]), "MATCH_RI_TRIGGER_SOURCE")
    proof = trigger_render[key_oid]
    require(proof["tgfoid"] == catalog_oid(row["tgfoid"]), "MATCH_RI_FUNCTION_OID")
    function = search(r' EXECUTE FUNCTION "(RI_FKey_[a-z_]+)"\(\)$', as_text(proof["definition"]))
    if function is None:
        raise MatchError("MATCH_RI_FUNCTION_RENDER")
    symbols[classes["pg_trigger"], key_oid, 0] = (
        "pg_trigger_fk_generated",
        match[1],
        symbols[classes["pg_constraint"], fk_oid, 0],
        symbols[classes["pg_class"], catalog_oid(row["tgrelid"]), 0],
        function[1],
        as_int(row["tgtype"]),
    )


def native_symbols(witness: Row, raw: RawCatalog, typed: Row) -> Symbols:
    """用 witness、raw 和 typed 构造稳定物理地址映射，未知或冲突身份抛 MatchError。"""
    classes = class_ids(witness)
    slots = {as_int(row["login_oid"]): as_text(row["slot"])
             for row in map(as_row, as_array(witness["role_slots"]))}
    symbols: Symbols = {}
    for rows in (witness["native_identities"], typed["targets"]):
        for value in as_array(rows):
            row = as_row(value)
            physical = native_address(row)
            require(row.get("status", "NATIVE_IDENTIFIED") == "NATIVE_IDENTIFIED", "MATCH_NATIVE_IDENTITY_STATUS")
            if physical in symbols:
                continue
            if physical[0] == classes["pg_authid"] and physical[1] in slots:
                symbols[physical] = "role_slot", slots[physical[1]]
            else:
                symbols[physical] = (
                    as_text(row["catalog_class"]), as_text(row["address_type"]),
                    tuple(map(as_text, as_array(row["object_names"]))),
                    tuple(map(as_text, as_array(row["object_args"]))),
                )
    _bind_toast(witness, typed, symbols, classes["pg_class"])
    constraints = {as_text(row["oid"]): row for key, content in raw.items() if kind_of(key) == "constraint"
                   for row in (as_row(read_json(content)),)}
    triggers = _by_oid(as_row(witness["native_expressions"])["trigger"])
    for key, content in raw.items():
        kind = kind_of(key)
        if kind not in {"membership", "trigger"}:
            continue
        row = as_row(read_json(content))
        if kind == "membership":
            oid = catalog_oid(row["oid"])
            refs = tuple(symbols[classes["pg_authid"], catalog_oid(row[field]), 0]
                         for field in ("roleid", "member", "grantor"))
            symbols[classes["pg_auth_members"], oid, 0] = "membership", refs
        else:
            _bind_trigger(row, int(key.partition(":")[2]), symbols, classes, constraints, triggers)
    require(len(symbols) == len(set(symbols.values())), "MATCH_SYMBOL_ADDRESS_BIJECTION")
    return symbols


@dataclass(frozen=True, slots=True)
class RowWitness:
    """比对受管原行所需的本阶段证据索引。"""

    raw_keys: dict[str, Address]
    direct: dict[str, dict[str, Row]]
    acl: dict[str, dict[tuple[int, int], Row]]
    expressions: dict[str, dict[int, Row]]
    symbols: Symbols
    role_names: dict[int, str]
    auth_class: int


def index_row_witness(raw: RawCatalog, witness: Row, typed: Row, keys: set[str], symbols: Symbols) -> RowWitness:
    """索引 keys 的 raw/witness/typed 证据和 symbols，物理键漂移抛 MatchError。"""
    raw_keys = {key: address(as_array(value)) for key, value in as_row(witness["raw_catalog_keys"]).items()}
    require(raw.keys() == raw_keys.keys(), "MATCH_RAW_SCOPE")
    direct: dict[str, dict[str, Row]] = defaultdict(dict)
    for row in map(as_row, as_array(typed["source_fields"])):
        raw_key = row["raw_key"]
        if not isinstance(raw_key, str) or raw_key not in keys:
            continue
        require(row["source_catalog"] == _CATALOGS[kind_of(raw_key)] and native_address(row) == raw_keys[raw_key],
                "MATCH_TYPED_SOURCE_ADDRESS")
        field = as_text(row["field"])
        require(field not in direct[raw_key], "MATCH_DUPLICATE_TYPED_FIELD")
        direct[raw_key][field] = row
    acl: dict[str, dict[tuple[int, int], Row]] = {}
    for name in _ACL_FIELDS.values():
        indexed: dict[tuple[int, int], Row] = {}
        for value in as_array(as_row(witness["ordered_acl"])[name]):
            row = as_row(value)
            key = as_int(row["objid"]), as_int(row["objsubid"])
            require(key not in indexed, "MATCH_DUPLICATE_ACL_EVIDENCE")
            indexed[key] = row
        acl[name] = indexed
    expressions = {kind: _by_oid(values) for kind, values in as_row(witness["native_expressions"]).items()}
    roles = {int(key.partition(":")[2]): as_text(as_row(read_json(value))["rolname"])
             for key, value in raw.items() if key.startswith("role:")}
    return RowWitness(raw_keys, dict(direct), acl, expressions, symbols, roles, class_ids(witness)["pg_authid"])


_ACL_FIELDS = {
    "column": "attacl", "relation": "relacl", "routine": "proacl", "schema": "nspacl", "type": "typacl",
}
_CATALOGS = {
    "column": "pg_attribute", "constraint": "pg_constraint", "index": "pg_index", "policy": "pg_policy",
    "relation": "pg_class", "role": "pg_authid", "routine": "pg_proc", "schema": "pg_namespace",
    "trigger": "pg_trigger", "type": "pg_type",
}
_PHYSICAL_RELATION = frozenset("relfilenode relfrozenxid relminmxid relpages reltuples relallvisible".split())
_LITERAL_FIELD_TEXT = {
    "column": "attalign attbyval attcompression attfdwoptions attgenerated atthasdef attidentity attinhcount "
              "attisdropped attislocal attlen attname attndims attnotnull attoptions attstattarget attstorage "
              "atttypmod comment",
    "constraint": "condeferrable condeferred confdeltype confmatchtype confupdtype coninhcount conislocal conname "
                  "connoinherit contype convalidated",
    "index": "indcheckxmin indimmediate indisclustered indisexclusion indislive indisprimary indisready "
             "indisreplident indisunique indisvalid indnatts indnkeyatts indnullsnotdistinct indoption",
    "policy": "polcmd polname polpermissive",
    "relation": "comment relchecks relforcerowsecurity relhasindex relhasrules relhassubclass relhastriggers "
                "relispopulated relisshared relkind relname relnatts reloptions relpersistence relreplident relrowsecurity",
    "role": "rolbypassrls rolcanlogin rolconfig rolconnlimit rolcreatedb rolcreaterole rolinherit rolreplication "
            "rolsuper rolvaliduntil",
    "routine": "comment proargmodes proargnames probin proconfig procost proisstrict prokind proleakproof proname "
               "pronargdefaults pronargs proparallel proretset prorows prosecdef provolatile signature",
    "schema": "comment nspname",
    "trigger": "tgargs tgdeferrable tgenabled tginitdeferred tgisinternal tgnargs tgnewtable tgoldtable tgtype",
    "type": "typalign typbyval typcategory typdefault typdelim typisdefined typispreferred typlen "
            "typname typndims typnotnull typstorage typtype typtypmod",
}
_LITERAL_FIELDS = {kind: frozenset(fields.split()) for kind, fields in _LITERAL_FIELD_TEXT.items()}
_FIXED_VALUES = {
    "column": {"attcacheoff": -1, "atthasmissing": False, "attmissingval": None},
    "relation": {"relispartition": False, "relpartbound": None},
    "routine": {"prosqlbody": None},
    "type": {"typdefaultbin": None},
}
_NATIVE_FIELD_NAMES = {
    "routine": ("definition", "proargdefaults"),
    "index": ("definition", "indexprs", "indpred"),
    "constraint": ("definition", "conbin"),
    "trigger": ("definition", "tgqual"),
    "policy": ("using", "with_check", "polqual", "polwithcheck"),
}


def _role_symbol(state: RowWitness, oid: int) -> Symbol:
    """返回 state 中 oid 的身份，PUBLIC 用固定身份表示，未知 OID 抛 KeyError。"""
    return ("PUBLIC",) if oid == 0 else state.symbols[state.auth_class, oid, 0]


def _ordered_acl(raw: Json, witness: Row, state: RowWitness) -> Row:
    """验证 raw ACL 的本位授权与原序，未证明的 witness 或角色抛 MatchError。"""
    original = [] if raw is None else as_array(raw)
    require(witness["is_null"] == (raw is None) and original == witness["ordered_text"], "MATCH_ACL_NULL_ORDER")
    groups: dict[int, list[tuple[Symbol, Symbol, str, Json]]] = defaultdict(list)
    for value in as_array(witness["per_item_privileges"]):
        row = as_row(value)
        ordinal = as_int(row["item_ordinal"])
        require(1 <= ordinal <= len(original) and row["item"] == original[ordinal - 1], "MATCH_ACL_ITEM_ORDINAL")
        grantor, grantee = catalog_oid(row["grantor"]), catalog_oid(row["grantee"])
        require(grantor in state.role_names and (grantee == 0 or grantee in state.role_names), "MATCH_ACL_ROLE")
        require(type(row["is_grantable"]) is bool, "MATCH_ACL_GRANT_OPTION")
        groups[ordinal].append((_role_symbol(state, grantor), _role_symbol(state, grantee),
                                as_text(row["privilege_type"]), row["is_grantable"]))
    require(set(groups) == set(range(1, len(original) + 1)), "MATCH_ACL_ITEM_WITNESS")
    items: list[Json] = []
    for ordinal, rows in sorted(groups.items()):
        rights = [row[2] for row in rows]
        require(rights == sorted(set(rights)), "MATCH_ACL_PRIVILEGE_ORDER")
        require(len({(row[0], row[1]) for row in rows}) == 1, "MATCH_ACL_PAIR")
        items.append((ordinal, rows))
    return {"is_null": raw is None, "items": items}


def _trigger_native(row: Row, identity: Symbol, oid: int, proof: Row) -> dict[str, Json]:
    """核对 trigger row 和 proof，按已绑定 identity 处理生成名，失配抛 MatchError。"""
    when = row["tgqual"]
    definition = as_text(proof["definition"])
    require(row["definition"] == definition and proof["has_when_expression"] == (when is not None)
            and proof["raw_when_sha256"] == (None if when is None else digest(as_text(when))), "MATCH_TRIGGER_NATIVE")
    result: Json = definition
    if identity[0] == "pg_trigger_fk_generated":
        name = f"RI_ConstraintTrigger_{identity[1]}_{oid}"
        prefix = f'CREATE CONSTRAINT TRIGGER "{name}" '
        require(row["tgname"] == name and proof["quoted_name"] == f'"{name}"' and definition.startswith(prefix)
                and row["tgisinternal"] is True, "MATCH_TRIGGER_GENERATED_NAME")
        result = (identity, definition[len(prefix):])
    return {"definition": result, "tgqual": (proof["has_when_expression"], result if when is not None else None)}


def _native_values(kind: str, oid: int, row: Row, identity: Symbol, state: RowWitness) -> dict[str, Json]:
    """比较 row 的 PostgreSQL 原生渲染，返回受管表达式，失配抛 MatchError。"""
    if kind not in _NATIVE_FIELD_NAMES:
        return {}
    proof = state.expressions[kind][oid]
    if kind == "trigger":
        return _trigger_native(row, identity, oid, proof)
    result: dict[str, Json] = {}
    if "definition" in row:
        require(row["definition"] == proof["definition"], "MATCH_NATIVE_DEFINITION")
        result["definition"] = proof["definition"]
    if kind == "routine":
        require(proof["has_argument_defaults"] == (row["proargdefaults"] is not None), "MATCH_ROUTINE_DEFAULT")
        result["proargdefaults"] = (proof["has_argument_defaults"], proof["argument_defaults"], proof["arguments"],
                                    proof["identity_arguments"], proof["result"])
    elif kind == "index":
        for field, deparse in (("indexprs", "expressions"), ("indpred", "predicate")):
            require((row[field] is None) == (proof[deparse] is None), "MATCH_INDEX_NATIVE_EXPRESSION")
            result[field] = proof[deparse]
    elif kind == "constraint":
        require(proof["has_expression"] == (row["conbin"] is not None), "MATCH_CONSTRAINT_NATIVE_EXPRESSION")
        result["conbin"] = (proof["has_expression"], proof["expression"])
    else:
        for raw, deparse in (("polqual", "using"), ("polwithcheck", "with_check")):
            require(row[deparse] == proof[deparse] and (row[raw] is None) == (proof[deparse] is None),
                    "MATCH_POLICY_NATIVE_EXPRESSION")
            result[raw] = proof[deparse]
            result[deparse] = proof[deparse]
    require(result.keys() == set(_NATIVE_FIELD_NAMES[kind]), "MATCH_NATIVE_FIELD_COVERAGE")
    return result


def _direct_value(evidence: Row, state: RowWitness) -> Json:
    """将 evidence 的有序直接引用转换为 state 的符号，未证明目标抛 KeyError。"""
    values: list[Json] = []
    for entry in map(as_row, as_array(evidence["items"])):
        target = entry["target"]
        symbol = entry["value"] if target is None else state.symbols[address(as_array(target))]
        values.append((entry["ordinal"], entry["subscript"], entry["disposition"], symbol))
    if evidence["field"] == "relrewrite":
        require(values == [(0, None, "ZERO_NO_TARGET", 0)], "MATCH_RELATION_REWRITE")
    return evidence["shape"], evidence["lower_bound"], evidence["upper_bound"], values


_SPECIAL_FIELDS = {
    "column": frozenset(("attnum",)), "routine": frozenset(("prosrc", "owner")),
    "role": frozenset(("rolname",)), "trigger": frozenset(("tgname",)),
}


def _expected_fields(kind: str, direct: dict[str, Row], expressions: dict[str, Json]) -> set[str]:
    """合并 kind、direct 和 expressions 的批准字段，未登记种类抛 KeyError。"""
    expected = (set(direct) | set(expressions) | _LITERAL_FIELDS[kind] | set(_FIXED_VALUES.get(kind, {}))
                | _SPECIAL_FIELDS.get(kind, frozenset()))
    if kind not in {"column", "index"}:
        expected.add("oid")
    if kind in _ACL_FIELDS:
        expected.add(_ACL_FIELDS[kind])
    if kind == "relation":
        expected.update(_PHYSICAL_RELATION)
    return expected


def _project_field(
    kind: str, field: str, row: Row, raw_key: str, identity: Symbol, state: RowWitness,
    expressions: dict[str, Json],
) -> tuple[str, Json]:
    """把 row 的 field 转为原 V2 表示，关联实物证据失配时抛 MatchError。"""
    _, oid, subid = state.raw_keys[raw_key]
    value = row[field]
    evidence = state.direct.get(raw_key, {}).get(field)
    if evidence is not None:
        require(evidence["raw_value"] == value, "MATCH_TYPED_RAW_VALUE")
        return "TYPED_REFERENCE", _direct_value(evidence, state)
    if field == "oid":
        require(catalog_oid(value) == oid and subid == 0, "MATCH_SELF_OID")
        return "OBJECT_IDENTITY", identity
    if kind == "column" and field == "attnum":
        require(as_int(value) == subid and subid > 0, "MATCH_COLUMN_POSITION")
        return "COLUMN_POSITION", subid
    if field == _ACL_FIELDS.get(kind):
        return "ORDERED_ACL", _ordered_acl(value, state.acl[field][oid, subid], state)
    if field in expressions:
        return "POSTGRES_NATIVE_EXPRESSION", expressions[field]
    if kind == "relation" and field in _PHYSICAL_RELATION:
        return "SAME_ROOT_PHYSICAL", (type(value).__name__, value in (0, "0"))
    fixed = _FIXED_VALUES.get(kind, {})
    if field in fixed:
        require(value == fixed[field] and type(value) is type(fixed[field]), "MATCH_FIXED_SENTINEL")
        return "OBSERVED_FIXED_SENTINEL", value
    if kind == "routine" and field == "prosrc":
        return "EXACT_ROUTINE_BODY", value
    if kind == "routine" and field == "owner":
        owner = catalog_oid(row["proowner"])
        require(state.role_names[owner] == value, "MATCH_ROUTINE_OWNER")
        return "VERIFIED_ROLE_NAME", _role_symbol(state, owner)
    if kind == "role" and field == "rolname":
        return "VERIFIED_ROLE_NAME", _role_symbol(state, oid)
    if kind == "trigger" and field == "tgname":
        return "VERIFIED_TRIGGER_NAME", identity if identity[0] == "pg_trigger_fk_generated" else value
    require(field in _LITERAL_FIELDS[kind], "MATCH_UNAPPROVED_RAW_FIELD")
    return "EXACT_CATALOG_VALUE", value


def project_row(raw_key: str, row: Row, state: RowWitness) -> tuple[Symbol, dict[str, Json]]:
    """按 state 投影 raw_key 的完整 row，未登记或缺失字段抛 MatchError。"""
    kind = kind_of(raw_key)
    physical = state.raw_keys[raw_key]
    identity = state.symbols[physical]
    expressions = _native_values(kind, physical[1], row, identity, state)
    expected = _expected_fields(kind, state.direct.get(raw_key, {}), expressions)
    require(set(row) == expected, f"MATCH_UNAPPROVED_RAW_FIELD_SET:{kind}")
    projected: dict[str, Json] = {field: _project_field(kind, field, row, raw_key, identity, state, expressions)
                 for field in sorted(row)}
    return identity, projected


def shared_historical_name(kind: str, identity: Symbol) -> str | None:
    """从 kind 和 identity 返回原 ACL key，类型冲突抛 MatchError。"""
    if kind not in {"schema", "relation", "column"}:
        return None
    parts = identity[2]
    if not isinstance(parts, tuple) or not all(isinstance(part, str) for part in parts):
        raise MatchError("MATCH_HISTORICAL_ACL_ROLE")
    return kind + ":" + ".".join(cast(tuple[str, ...], parts))


def relation_physical_fields_changed(kind: str, changed: tuple[str, ...]) -> bool:
    """判断 kind/changed 是否含既有关系的物理字段变动。"""
    return kind == "relation" and bool(_PHYSICAL_RELATION.intersection(changed))


def acl_field(kind: str) -> str:
    """返回固定 kind 的原 ACL 字段，未知种类抛 KeyError。"""
    return _ACL_FIELDS[kind]
