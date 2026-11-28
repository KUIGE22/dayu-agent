"""CHECK 核心目录工具的纯边界测试；所有目录样本均为人工测试值，不作为实际 PG 证据。"""

from collections.abc import Iterator
from copy import deepcopy
from functools import partial
from unittest.mock import patch

import pytest
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from utils import q60_check_binding_catalog as binding
from utils import q60_pg16_ast as ast
from utils import q60_pg_node_tree as native

_ENV: dict[str, JsonValue] = {
    "DateStyle": "ISO, MDY", "IntervalStyle": "postgres", "TimeZone": "UTC",
    "standard_conforming_strings": "on", "client_encoding": "UTF8",
    "transform_null_equals": "off", "server_version_num": "160001",
}
_DIGEST = "a" * 64
_VAR = ("{VAR :varno 1 :varattno 1 :vartype 23 :vartypmod -1 :varcollid 0 "
        ":varnullingrels (b) :varlevelsup 0 :varnosyn 1 :varattnosyn 1 :location 10}")
_CONST = ("{CONST :consttype 23 :consttypmod -1 :constcollid 0 :constlen 4 "
          ":constbyval true :constisnull false :location 20 :constvalue 4 [ 42 0 0 0 0 0 0 0 ]}")
_OP = ("{OPEXPR :opno 521 :opfuncid 147 :opresulttype 16 :opretset false :opcollid 0 "
       ":inputcollid 0 :args (" + _VAR + " " + _CONST + ") :location 15}")


@pytest.fixture(autouse=True)
def _no_database() -> Iterator[None]:
    """参数无；返回禁止连接上下文；任何网络或数据库连接尝试抛 AssertionError。"""
    with (patch("socket.create_connection", side_effect=AssertionError("PURE_NETWORK_FORBIDDEN")),
          patch("socket.socket.connect", side_effect=AssertionError("PURE_NETWORK_FORBIDDEN")),
          patch("psycopg.connect", side_effect=AssertionError("PURE_PG_FORBIDDEN")),
          patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("PURE_DB_FORBIDDEN"))):
        yield


def _type(oid: int, name: str, element: int = 0, array_oid: int = 0) -> dict[str, JsonValue]:
    """参数为人工类型标识；返回纯测试核心类型行；不访问真实目录或声明实际 OID。"""
    row: dict[str, JsonValue] = {"oid": str(oid), "typname": name, "typnamespace": "11",
        "typtype": "b", "typisdefined": True, "typrelid": "0", "typelem": str(element),
        "typarray": str(array_oid), "typlen": 4, "typbyval": True}
    row.update({field: "147" if field in {"typinput", "typoutput"} else "0" for field in binding._IO_FIELDS})
    return row


def _core() -> dict[str, JsonValue]:
    """参数无；返回人工核心闭包；返回值绝非数据库采样期望。"""
    boolean = _type(16, "bool")
    boolean["typlen"] = 1
    return {"types": [_type(23, "int4", array_oid=1007), boolean,
                       _type(25, "text", array_oid=1009), _type(1700, "numeric"),
                       _type(1007, "_int4", element=23), _type(1009, "_text", element=25)],
            "procedures": [{"oid": "147"}], "operators": [{"oid": "521", "oprcode": "147"}],
            "collations": [{"oid": "950", "collname": "C"}]}


def _columns() -> list[dict[str, JsonValue]]:
    """参数无；返回人工父列；不声称真实 PG 创建成功。"""
    return [{"attrelid": "20000", "attnum": 1, "attname": "x", "atttypid": "23",
             "atttypmod": -1, "attcollation": "0", "attisdropped": False}]


def _facts() -> dict[str, JsonValue]:
    """参数无；返回双锚纯样本；异常无。"""
    return {binding.CORE_DIGEST_KEY: _DIGEST, binding.PARSE_ENV_KEY: dict(_ENV)}


def _parent() -> dict[str, JsonValue]:
    """参数无；返回纯样本 pg_class 行；异常无。"""
    return {"oid": "20000", "relname": "parent", "relnamespace": "20001", "relowner": "10",
            "relkind": "r", "relpersistence": "p", "relispartition": False, "reltype": "20002"}


def _snapshots() -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数无；返回相互独立的人工根/步骤快照；不捕获真实数据库。"""
    protected: dict[str, JsonValue] = {
        binding.CORE_DIGEST_KEY: binding._digest(_core()),
        binding.PARSE_ENV_KEY: dict(_ENV), "relations": [],
    }
    before = deepcopy(protected)
    before["relations"] = [_parent()]
    before["columns"] = list(_columns())
    before["namespaces"] = [{"oid": "20001", "nspname": "dayu_test"}]
    return protected, before


def _source(expr: str, core: dict[str, JsonValue] | None = None) -> dict[str, JsonValue]:
    """参数为表达式和人工核心闭包；返回纯前检证据；越界抛 ValueError。"""
    core = _core() if core is None else core
    types = {binding._oid(row["oid"]): row for row in binding._rows(core, "types")}
    result: dict[str, JsonValue] = {"functions": [], "operators": [], "types": []}
    binding._validate_source_node(ast.expression_tree(expr), types, frozenset({147}),
                                  frozenset({"x"}), ("dayu_test", "parent"), frozenset({"C"}), result)
    return result


@pytest.mark.parametrize("sql", [binding._CORE_SQL, binding._ENV_SQL])
def test_reader_sql_is_native_select_with_qualified_functions(sql: str) -> None:
    """参数为 reader SQL；返回空；非 SELECT、未限定函数或动态年龄字段出现抛断言。"""
    statement = ast.parse_statement(sql.encode())
    assert set(statement) == {"SelectStmt"}
    assert "datfrozenxid" not in sql and "datminmxid" not in sql
    assert "search_path" not in sql
    assert "pg_catalog.jsonb_build_object" in sql
    assert "prosupport::pg_catalog.oid::pg_catalog.text" in binding._CORE_SQL
    for field in binding._IO_FIELDS:
        assert field + "::pg_catalog.oid::pg_catalog.text" in binding._CORE_SQL


def test_canonical_digest_preserves_semantics_not_json_key_order() -> None:
    """参数无；返回空；JSON 键顺序改变摘要或源/ACL/所有者变化不改摘要抛断言。"""
    original: dict[str, JsonValue] = {"prosrc": "x > 1", "proowner": "10", "proacl": None}
    assert binding._digest(original) == binding._digest(dict(reversed(list(original.items()))))
    for field, value in (("prosrc", "x > 2"), ("proowner", "11"), ("proacl", [])):
        changed = deepcopy(original)
        changed[field] = value
        assert binding._digest(changed) != binding._digest(original)


@pytest.mark.parametrize("path", [["pg_catalog"], ["pg_catalog", "pg_temp_3"]])
def test_safe_paths(path: list[JsonValue]) -> None:
    """参数为允许路径；返回空；合法路径误拒抛测试失败。"""
    binding._validate_path(path)


@pytest.mark.parametrize("path", [[], ["public", "pg_catalog"], ["pg_temp_3", "pg_catalog"],
                                   ["pg_catalog", "evil"], ["pg_catalog", "pg_temp_x"],
                                   ["pg_catalog", "pg_temp_3", "public"]])
def test_bad_paths_fail_closed(path: list[JsonValue]) -> None:
    """参数为危险路径；返回空；未拒绝抛断言。"""
    with pytest.raises(ValueError, match="UNSAFE_SEARCH_PATH"):
        binding._validate_path(path)


@pytest.mark.parametrize("key,value", [("client_encoding", "LATIN1"), ("standard_conforming_strings", "off"),
                                       ("server_version_num", "170001"), ("server_version_num", "bad")])
def test_unsafe_environment_even_when_all_anchors_match(key: str, value: str) -> None:
    """参数为危险环境值；返回空；双锚一致仍放行危险环境抛断言。"""
    environment = dict(_ENV)
    environment[key] = value
    snapshot: dict[str, JsonValue] = {binding.CORE_DIGEST_KEY: _DIGEST, binding.PARSE_ENV_KEY: environment}
    with pytest.raises(ValueError):
        binding._assert_facts(snapshot, snapshot, _DIGEST, environment)


@pytest.mark.parametrize("anchor", ["protected", "before"])
@pytest.mark.parametrize("key,value", [(binding.CORE_DIGEST_KEY, "b" * 64), (binding.PARSE_ENV_KEY, {})])
def test_both_independent_anchors_are_required(anchor: str, key: str, value: JsonValue) -> None:
    """参数为漂移锚及字段；返回空；任一锚未独立比较抛断言。"""
    protected, before = _facts(), _facts()
    (protected if anchor == "protected" else before)[key] = value
    with pytest.raises(ValueError, match="DRIFT"):
        binding._assert_facts(protected, before, _DIGEST, _ENV)
    binding._assert_facts(_facts(), _facts(), _DIGEST, _ENV)


@pytest.mark.parametrize("source", [
    "x >= 0 AND x < 5", "x IN ('a','b')", "x BETWEEN 1 AND 5",
    "CASE WHEN x IS NULL THEN true ELSE x > 0 END", "x::decimal > 0",
    "x::pg_catalog.text[] IS NOT NULL", "x COLLATE pg_catalog.\"C\" ~ '^x$'",
    "octet_length(convert_to(x, 'UTF8')) <= 10", "div(x,2) > 0", "char_length(x)>0",
    "extract(epoch FROM x) > 0", "dayu_test.parent.x > 0", "parent.x > 0",
])
def test_source_bounded_core_positive(source: str) -> None:
    """参数为有界原生表达式；返回空；安全原语误拒抛异常；不证明表达式可在真实 PG 绑定。"""
    _source(source)


@pytest.mark.parametrize("source,reason", [
    ("evil(x)", "FUNCTION_NOT_ALLOWED"), ("evil.div(x,2)", "NONCORE_QUALIFICATION"),
    ("pg_catalog.random()>0", "FUNCTION_NOT_ALLOWED"), ("div(x)", "FUNCTION_NOT_ALLOWED"),
    ("char_length(DISTINCT x)>0", "FUNCTION_DECORATION"),
    ("x OPERATOR(evil.=) 1", "NONCORE_QUALIFICATION"), ("x / 2 > 0", "OPERATOR_NOT_ALLOWED"),
    ("x::evil.text IS NOT NULL", "NONCORE_QUALIFICATION"),
    ('x::"decimal" > 0', "SOURCE_TYPE_NOT_FOUND"),
    ("x::record IS NOT NULL", "SOURCE_TYPE_NOT_FOUND"),
    ('x COLLATE evil."C" ~ \'a\'', "NONCORE_QUALIFICATION"),
    ("other.x > 0", "COLUMN_NOT_BOUND"), ("ctid IS NOT NULL", "COLUMN_NOT_BOUND"),
    ("EXISTS (SELECT evil(x))", "RAW_NODE_NOT_ALLOWED"),
    ("CURRENT_DATE IS NOT NULL", "RAW_NODE_NOT_ALLOWED"),
])
def test_source_rejects_unknown_or_noncore_before_probe(source: str, reason: str) -> None:
    """参数为危险源及错误类别；返回空；源在探针前未拒绝抛断言。"""
    with pytest.raises(ValueError, match=reason):
        _source(source)


@pytest.mark.parametrize("mutation", ["domain", "custom_io", "false_array", "cycle"])
def test_base_type_recursive_io_closure(mutation: str) -> None:
    """参数为类型闭包变异；返回空；域、非核心 IO、假数组或循环放行抛断言。"""
    types = {binding._oid(row["oid"]): row for row in binding._rows(_core(), "types")}
    binding._safe_type(1007, types, frozenset({147}))
    if mutation == "domain":
        types[23]["typtype"] = "d"
    elif mutation == "custom_io":
        types[23]["typinput"] = "20000"
    elif mutation == "false_array":
        types[23]["typarray"] = "999"
    else:
        types[23]["typelem"] = "1007"
        types[1007]["typarray"] = "23"
    with pytest.raises(ValueError):
        binding._safe_type(1007, types, frozenset({147}))


@pytest.mark.parametrize("name", sorted(binding._SAFE_BASE_NAMES))
def test_declared_safe_scalar_and_array_names(name: str) -> None:
    """参数为首版安全原生类型名；返回空；安全 base 及真实数组误拒抛异常；无实际 PG 目录证据。"""
    scalar = _type(200, name, array_oid=201)
    types = {200: scalar, 201: _type(201, "_" + name, element=200)}
    binding._safe_type(200, types, frozenset({147}))
    binding._safe_type(201, types, frozenset({147}))


@pytest.mark.parametrize("name", ["regclass", "regproc", "regprocedure", "regtype", "regnamespace",
                                  "regrole", "regoperator", "regoper", "regconfig", "regdictionary",
                                  "pg_lsn", "unknown_future_base"])
def test_dynamic_object_inputs_and_their_arrays_are_not_safe(name: str) -> None:
    """参数为对象 OID 输入或未授权 base；返回空；标量/数组能绕过独立依赖证明抛断言。"""
    types = {200: _type(200, name, array_oid=201), 201: _type(201, "_" + name, element=200)}
    for oid in (200, 201):
        with pytest.raises(ValueError, match="BASE_TYPE_NOT_ALLOWED"):
            binding._safe_type(oid, types, frozenset({147}))


def test_name_raw_character_element_does_not_open_internal_char_input() -> None:
    """参数无；返回空；安全 name 的内部原始元素扩大显式 char 能力抛断言。"""
    types = {19: _type(19, "name", element=18), 18: _type(18, "char")}
    binding._safe_type(19, types, frozenset({147}))
    with pytest.raises(ValueError, match="BASE_TYPE_NOT_ALLOWED"):
        binding._safe_type(18, types, frozenset({147}))


def test_native_core_binding_with_exact_parent_var() -> None:
    """参数无；返回空；原生 VAR/CONST/OPEXPR 核心绑定误拒抛异常；纯人工目录无运行背书。"""
    tree = native.parse_node_tree(_OP)
    binding._validate_native_catalog(tree, native.native_tree_bindings(tree), _core(), _columns())


@pytest.mark.parametrize("old,new,reason", [
    (":varno 1", ":varno 2", "VAR_BINDING_DRIFT"),
    (":varlevelsup 0", ":varlevelsup 1", "VAR_BINDING_DRIFT"),
    (":varattno 1", ":varattno 2", "VAR_ATTRIBUTE"),
    (":vartypmod -1", ":vartypmod 3", "VAR_BINDING_DRIFT"),
    (":varcollid 0", ":varcollid 950", "VAR_BINDING_DRIFT"),
    (":opno 521", ":opno 20000", "NONCORE_BINDING"),
    (":opfuncid 147", ":opfuncid 20000", "NONCORE_BINDING"),
    (":consttype 23", ":consttype 20000", "NONCORE_BINDING"),
    (":consttype 23", ":consttype 16", "CONST_ABI_DRIFT"),
    (":opno 521", ":opno 0", "REQUIRED_OID_ZERO"),
    (":opfuncid 147", ":opfuncid 0", "OPERATOR_IMPLEMENTATION"),
    (":opresulttype 16", ":opresulttype 0", "REQUIRED_OID_ZERO"),
])
def test_native_wrong_binding_is_rejected(old: str, new: str, reason: str) -> None:
    """参数为单一原生绑定变异；返回空；变异未拒绝抛断言。"""
    tree = native.parse_node_tree(_OP.replace(old, new))
    with pytest.raises(ValueError, match=reason):
        binding._validate_native_catalog(tree, native.native_tree_bindings(tree), _core(), _columns())


def _pure_read(conn: Connection, sql: str, parameters: dict[str, int] | None = None, *, mutation: str = "") -> JsonValue:
    """参数为未初始化连接和固定读 SQL；返回人工 JSON；未知查询抛 AssertionError，绝不发送 SQL。"""
    del conn, parameters
    if sql == binding._CORE_SQL:
        return _core()
    if sql == binding._ENV_SQL:
        return dict(_ENV)
    if "current_schemas" in sql:
        return ["pg_catalog", "evil"] if mutation == "path" else ["pg_catalog"]
    if "pg_event_trigger" in sql:
        return {"events": mutation == "event", "inheritance": mutation == "inheritance"}
    if "pg_catalog.to_jsonb(c)::" in sql:
        parent = _parent()
        if mutation == "partition":
            parent["relispartition"] = True
        if mutation == "owner":
            parent["relowner"] = "11"
        if mutation == "temporary":
            parent["relpersistence"] = "t"
        return parent
    if "pg_attribute" in sql:
        columns = _columns()
        if mutation == "column_acl":
            columns[0]["attacl"] = ["evil=r/owner"]
        return list(columns)
    if "'types'," in sql:
        return _core()
    raise AssertionError("UNKNOWN_PURE_SELECT")


def test_public_readers_and_path_use_only_json_reader() -> None:
    """参数无；返回空；公开 reader 违反规范摘要/环境/path 契约抛断言；没有数据库连接。"""
    connection = Connection.__new__(Connection)
    with patch.object(binding, "_read_json", side_effect=_pure_read):
        assert binding.read_core_binding_digest(connection) == binding._digest(_core())
        assert binding.read_parse_environment(connection) == _ENV
        binding.assert_safe_check_path(connection)


def test_public_preflight_and_native_contract_without_database() -> None:
    """参数无；返回空；公开 API 证据缺失或错误绑定未拒绝抛断言；全部目录读取均替换为人工样本。"""
    connection = Connection.__new__(Connection)
    protected, before = _snapshots()
    with patch.object(binding, "_read_json", side_effect=_pure_read) as reads:
        result = binding.preflight_check_source(connection, protected, before, _parent(), "x >= 0")
        assert result["source_preflight_passed"] is True
        assert result["native_bindings_verified"] is False
        assert result["installable"] is False
        assert sum(call.args[1] == binding._CORE_SQL for call in reads.call_args_list) == 1
        reads.reset_mock()
        verified = binding.validate_native_bindings(connection, protected, before, _parent(), native.parse_node_tree(_OP))
        assert verified["native_bindings_verified"] is True
        assert verified["installable"] is False
        assert verified["oid_references"]
        assert sum(call.args[1] == binding._CORE_SQL for call in reads.call_args_list) == 1
        assert not any("'types'," in call.args[1] and call.args[1] != binding._CORE_SQL for call in reads.call_args_list)


@pytest.mark.parametrize("mutation,reason", [("event", "EVENT_OR_INHERITANCE"),
    ("inheritance", "EVENT_OR_INHERITANCE"), ("partition", "NOT_ORDINARY_PERMANENT"),
    ("temporary", "NOT_ORDINARY_PERMANENT"), ("owner", "NOT_ORDINARY_PERMANENT"),
    ("column_acl", "COLUMN_DRIFT"), ("path", "UNSAFE_SEARCH_PATH")])
def test_public_preflight_stops_on_catalog_or_path_drift(mutation: str, reason: str) -> None:
    """参数为人工目录变异；返回空；公开前检没有在探针前拒绝抛断言。"""
    connection = Connection.__new__(Connection)
    protected, before = _snapshots()
    with patch.object(binding, "_read_json", side_effect=partial(_pure_read, mutation=mutation)):
        with pytest.raises(ValueError, match=reason):
            binding.preflight_check_source(connection, protected, before, _parent(), "x >= 0")


@pytest.mark.parametrize("api", ["source", "native"])
def test_protected_parent_cannot_be_adopted(api: str) -> None:
    """参数为公开检查函数；返回空；原根已有父表未拒绝抛断言；不执行数据库操作。"""
    connection = Connection.__new__(Connection)
    protected, before = _snapshots()
    protected["relations"] = [_parent()]
    with patch.object(binding, "_read_json", side_effect=_pure_read):
        with pytest.raises(ValueError, match="PROTECTED_PARENT"):
            if api == "source":
                binding.preflight_check_source(connection, protected, before, _parent(), "x >= 0")
            else:
                binding.validate_native_bindings(connection, protected, before, _parent(), native.parse_node_tree(_OP))
