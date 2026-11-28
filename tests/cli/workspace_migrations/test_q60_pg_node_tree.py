"""固定 PG16 matrix/历史 conbin 与独立字面量验证纯节点解析；不连接数据库或签发目录绑定权威。"""

from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_pg_node_tree as parser

_ROOT = Path(__file__).resolve().parents[3]
_DIRECTORY = _ROOT / "docs/plans/q60-formal-20261125"
_MATRIX = ("check-normalization-matrix-v1.json", 728715,
    "532d37308b776230b46aa71667195b180880d45b495d4fbcc3b885fa12634bfc")
_REPORT = ("dependency-closed-run-v3.json", 27223828,
    "5c4338b17076a1f73b98b1b456b2bcadb8c7740cd7f88646c441154031ac9bac")
_VAR = ("{VAR :varno 1 :varattno 2 :vartype 23 :vartypmod -1 :varcollid 0 "
    ":varnullingrels (b) :varlevelsup 0 :varnosyn 1 :varattnosyn 2 :location 10}")
_CONST = ("{CONST :consttype 23 :consttypmod -1 :constcollid 0 :constlen 4 "
    ":constbyval true :constisnull false :location 20 :constvalue 4 [ 42 0 0 0 0 0 0 0 ]}")
_OPERATOR = ("{OPEXPR :opno 521 :opfuncid 147 :opresulttype 16 :opretset false :opcollid 0 "
    ":inputcollid 0 :args (" + _VAR + " " + _CONST + ") :location 15}")
_VAR_FIELDS: dict[str, JsonValue] = {"varno": 1, "varattno": 2, "vartype": 23, "vartypmod": -1,
    "varcollid": 0, "varnullingrels": {"kind": "bitmapset", "members": []},
    "varlevelsup": 0, "varnosyn": 1, "varattnosyn": 2}
_CONST_FIELDS: dict[str, JsonValue] = {"consttype": 23, "consttypmod": -1, "constcollid": 0,
    "constlen": 4, "constbyval": True, "constisnull": False,
    "constvalue": {"length": 4, "bytes": [42, 0, 0, 0, 0, 0, 0, 0]}}
_CORPUS_COUNTS = {"VAR": 2469, "CONST": 2241, "OPEXPR": 1424, "DISTINCTEXPR": 5,
    "FUNCEXPR": 206, "SCALARARRAYOPEXPR": 249, "BOOLEXPR": 369, "NULLTEST": 729,
    "BOOLEANTEST": 21, "RELABELTYPE": 552, "ARRAYCOERCEEXPR": 162, "ARRAYEXPR": 249,
    "CASEEXPR": 17, "CASEWHEN": 38, "CASETESTEXPR": 162, "COLLATEEXPR": 5}


@pytest.fixture(autouse=True)
def _deny_database_and_network() -> Iterator[None]:
    """参数无；返回禁网/禁 DB 上下文迭代器；测试触发任何被禁入口时抛 AssertionError。"""
    with (patch("socket.create_connection", side_effect=AssertionError("PURE_TEST_NETWORK_FORBIDDEN")),
          patch("socket.socket.connect", side_effect=AssertionError("PURE_TEST_NETWORK_FORBIDDEN")),
          patch("psycopg.connect", side_effect=AssertionError("PURE_TEST_DATABASE_FORBIDDEN")),
          patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("PURE_TEST_DATABASE_FORBIDDEN"))):
        yield


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """参数为测试 JSON 值；返回严格对象；非对象抛 AssertionError。"""
    assert isinstance(value, dict)
    return value


def _array(value: JsonValue) -> list[JsonValue]:
    """参数为测试 JSON 值；返回严格列表；非列表抛 AssertionError。"""
    assert isinstance(value, list)
    return value


def _document(pin: tuple[str, int, str]) -> dict[str, JsonValue]:
    """参数为独立历史文件 pin；返回原 JSON；字节数/摘要/根形状变化抛 AssertionError。"""
    name, length, digest = pin
    raw = (_DIRECTORY / name).read_bytes()
    assert len(raw) == length and sha256(raw).hexdigest() == digest
    document: JsonValue = json.loads(raw)
    return _record(document)


@pytest.fixture(scope="module")
def matrix_rows() -> list[dict[str, JsonValue]]:
    """参数无；返回独立固定 matrix 的17行；pin 或形状变化抛 AssertionError。"""
    rows = [_record(value) for value in _array(_document(_MATRIX)["rows"])]
    assert len(rows) == 17
    return rows


@pytest.fixture(scope="module")
def conbin_corpus(matrix_rows: list[dict[str, JsonValue]]) -> tuple[tuple[str, str], ...]:
    """参数为固定矩阵行；返回 matrix34 与历史1261条完整原 conbin；缺失或计数漂移抛 AssertionError。"""
    samples: list[tuple[str, str]] = []
    for row in matrix_rows:
        identity = row["id"]
        assert isinstance(identity, str)
        for field in ("original_conbin", "negative_conbin"):
            raw = row[field]
            assert isinstance(raw, str)
            samples.append((identity + ":" + field, raw))
    for value in _array(_document(_REPORT)["entries"]):
        entry = _record(value)
        catalog = entry.get("catalog")
        if not isinstance(catalog, dict):
            continue
        row = catalog.get("catalog_row")
        if isinstance(row, dict) and isinstance(row.get("conbin"), str):
            raw, identity = row["conbin"], entry["id"]
            assert isinstance(raw, str) and isinstance(identity, str)
            assert row["contype"] == "c" and entry["result"] == "pass"
            samples.append((identity, raw))
    assert len(samples) == 1295
    return tuple(samples)


def _nodes(tree: dict[str, JsonValue]) -> Iterator[dict[str, JsonValue]]:
    """参数为已解析树；依次返回全部结构节点；输出形状不符抛 AssertionError。"""
    yield tree
    for value in _record(tree["fields"]).values():
        if isinstance(value, dict) and "tag" in value:
            yield from _nodes(value)
        elif isinstance(value, list):
            for child in value:
                if isinstance(child, dict) and "tag" in child:
                    yield from _nodes(child)


def _raw_nodes(raw: str) -> Iterator[str]:
    """参数为已固定且无文本转义字段的原 conbin；返回括号配对的原子树片段；不平衡抛 AssertionError。"""
    starts: list[int] = []
    for position, character in enumerate(raw):
        if character == "{":
            starts.append(position)
        elif character == "}":
            assert starts
            yield raw[starts.pop():position + 1]
    assert not starts


def test_all_pinned_native_samples_preserve_node_and_field_inventory(conbin_corpus: tuple[tuple[str, str], ...]) -> None:
    """参数为1295条封存 PG 原树；返回无；任一样例拒绝、节点消失或 location 以外字段丢失抛断言。"""
    counts: Counter[str] = Counter()
    for identity, raw in conbin_corpus:
        tree = parser.parse_node_tree(raw)
        nodes = tuple(_nodes(tree))
        raw_tags = Counter(re.findall(r"\{([A-Z][A-Z0-9_]*)\b", raw))
        parsed_tags = Counter(str(node["tag"]) for node in nodes)
        assert raw_tags == parsed_tags, identity
        raw_fields = Counter(re.findall(r":([A-Za-z_][A-Za-z0-9_]*)", raw))
        raw_fields.pop("location", None)
        parsed_fields = Counter(name for node in nodes for name in _record(node["fields"]))
        assert raw_fields == parsed_fields, identity
        counts.update(parsed_tags)
        assert parser.native_tree_bindings(tree)["authority_verified"] is False
    assert dict(counts) == _CORPUS_COUNTS


def test_independent_literal_golden_retains_all_var_const_and_operator_fields() -> None:
    """参数无；返回无；与独立字面量 golden 不同、截掉 by-value 高位字节或改字段抛断言。"""
    assert parser.parse_node_tree(_VAR) == {"tag": "VAR", "fields": _VAR_FIELDS}
    assert parser.parse_node_tree(_CONST) == {"tag": "CONST", "fields": _CONST_FIELDS}
    assert parser.parse_node_tree(_OPERATOR) == {"tag": "OPEXPR", "fields": {
        "opno": 521, "opfuncid": 147, "opresulttype": 16, "opretset": False,
        "opcollid": 0, "inputcollid": 0, "args": [
            {"tag": "VAR", "fields": _VAR_FIELDS}, {"tag": "CONST", "fields": _CONST_FIELDS}]}}


@pytest.mark.parametrize(("old", "new"), [
    (":opno 521", ":opno 522"), (":opfuncid 147", ":opfuncid 148"),
    (":opresulttype 16", ":opresulttype 23"), (":opretset false", ":opretset true"),
    (":opcollid 0", ":opcollid 950"), (":inputcollid 0", ":inputcollid 100"),
    (":consttype 23", ":consttype 1700"), (":consttypmod -1", ":consttypmod 2490372"),
    (":constcollid 0", ":constcollid 100"), ("[ 42 0 0 0 0 0 0 0 ]", "[ 43 0 0 0 0 0 0 0 ]"),
    ("[ 42 0 0 0 0 0 0 0 ]", "[ 42 0 0 0 0 0 0 1 ]"),
    (":varno 1", ":varno 2"), (":varattno 2", ":varattno 3"),
    (":vartype 23", ":vartype 1700"), (":vartypmod -1", ":vartypmod 2490372"),
    (":varcollid 0", ":varcollid 100"), (":varnullingrels (b)", ":varnullingrels (b 1 2)"),
    (":varlevelsup 0", ":varlevelsup 1"), (":varnosyn 1", ":varnosyn 2"),
    (":varattnosyn 2", ":varattnosyn 3"),
])
def test_semantic_field_mutations_never_compare_equal(old: str, new: str) -> None:
    """参数为单一原生字段变异；返回无；OID、VAR、typmod 或 Datum 任一变化被忽略抛断言。"""
    assert old in _OPERATOR
    assert parser.parse_node_tree(_OPERATOR) != parser.parse_node_tree(_OPERATOR.replace(old, new, 1))


def test_every_node_kind_from_corpus_rejects_unknown_tag_or_field(conbin_corpus: tuple[tuple[str, str], ...]) -> None:
    """参数为全部实际节点形态；返回无；16类中任一未知tag或新增字段未拒绝抛断言。"""
    seen: set[str] = set()
    for _, source in conbin_corpus:
        for raw in _raw_nodes(source):
            tag = re.match(r"\{([A-Z][A-Z0-9_]*)", raw)
            assert tag is not None
            name = tag[1]
            if name in seen:
                continue
            seen.add(name)
            for broken, error in [
                (raw.replace("{" + name, "{UNAPPROVED", 1), "UNKNOWN_TAG:UNAPPROVED"),
                (raw[:-1] + " :new_field 1}", "UNKNOWN_FIELD"),
                (raw.replace(" :", " :unexpected_", 1), "UNKNOWN_FIELD"),
            ]:
                with pytest.raises(ValueError, match="Q60_PG_NODE_TREE_" + error):
                    parser.parse_node_tree(broken)
    assert seen == set(_CORPUS_COUNTS)


@pytest.mark.parametrize(("field", "old", "new"), [
    ("funcid", "720", "721"), ("funcresulttype", "23", "20"),
    ("funcformat", "0", "1"), ("funcretset", "false", "true"),
    ("funcvariadic", "false", "true"),
])
def test_function_identity_and_format_mutations_stay_visible(conbin_corpus: tuple[tuple[str, str], ...], field: str, old: str, new: str) -> None:
    """参数为实际函数字段及变异；返回无；函数身份/返回类型/格式/集合标志被吞掉抛断言。"""
    marker = ":" + field + " " + old
    raw = next(node for _, source in conbin_corpus for node in _raw_nodes(source)
               if node.startswith("{FUNCEXPR ") and marker in node)
    assert parser.parse_node_tree(raw) != parser.parse_node_tree(raw.replace(marker, ":" + field + " " + new, 1))


@pytest.mark.parametrize(("raw", "error"), [
    ("{NEW_NODE :location 0}", "UNKNOWN_TAG"),
    (_VAR[:-1] + " :location 0}", "DUPLICATE_FIELD"),
    (_VAR[:-1] + " :varno 1}", "DUPLICATE_FIELD"),
    (_VAR.replace(" :varattno 2", ""), "MISSING_FIELD"),
    (_VAR.replace(":varno 1", ":varno -1"), "INTEGER_RANGE"),
    (_VAR.replace(":varno 1", ":varno 4294967296"), "INTEGER_RANGE"),
    (_VAR.replace(":varno 1", ":varno 01"), "INVALID_INTEGER"),
    (_VAR.replace(":varno 1", ":varno +1"), "INVALID_INTEGER"),
    (_VAR.replace(":varno 1", ":varno true"), "INVALID_INTEGER"),
    (_VAR.replace(":location 10", ":location unknown"), "INVALID_INTEGER"),
    (_VAR.replace(":location 10", ":location 99999999999999999999999"), "INVALID_INTEGER"),
    (_CONST.replace(":constbyval true", ":constbyval 1"), "INVALID_BOOLEAN"),
    (_VAR.replace("(b)", "(i)"), "INVALID_SYNTAX"),
    (_VAR.replace("(b)", "<>"), "INVALID_SYNTAX"),
    (_VAR.replace("(b)", "(b -1)"), "INTEGER_RANGE"),
    (_VAR + " trailing", "TRAILING_INPUT"),
    (_VAR + _CONST, "TRAILING_INPUT"),
    (_VAR[:-1], "UNEXPECTED_END"),
    ("", "UNEXPECTED_END"),
    (_VAR.replace("{VAR", "[VAR"), "INVALID_SYNTAX"),
    (_VAR.replace("varno", "var\\no"), "UNSUPPORTED_TOKEN"),
    (_VAR.replace("varno", '"varno"'), "UNSUPPORTED_TOKEN"),
    (_VAR + "\x00", "INVALID_CHARACTER"),
    (_VAR + "\r", "INVALID_CHARACTER"),
    (_VAR + "中", "INVALID_CHARACTER"),
])
def test_malformed_and_unapproved_inputs_fail_closed(raw: str, error: str) -> None:
    """参数为畸形或超出白名单的原文；返回无；未知字段/词法/尾随文本未 ValueError 拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_PG_NODE_TREE_" + error):
        parser.parse_node_tree(raw)


@pytest.mark.parametrize(("raw", "error"), [
    (_CONST.replace("[ 42", "( 42"), "INVALID_SYNTAX"),
    (_CONST.replace("4 [ 42", "2 [ 42"), "INVALID_BY_VALUE_DATUM"),
    (_CONST.replace("[ 42", "[ 256"), "INTEGER_RANGE"),
    (_CONST.replace("[ 42", "[ -129"), "INTEGER_RANGE"),
    (_CONST.replace("4 [ 42 0 0 0 0 0 0 0 ]", "<>"), "INVALID_DATUM"),
    (_CONST.replace(":constisnull false", ":constisnull true"), "INVALID_NULL_DATUM"),
    (_CONST.replace("[ 42 0 0 0 0 0 0 0 ]", "[ 42 0 ]"), "INVALID_BY_VALUE_DATUM"),
    (_CONST.replace(":constbyval true", ":constbyval false"), "INVALID_BY_REFERENCE_DATUM"),
])
def test_invalid_datum_envelope_is_rejected(raw: str, error: str) -> None:
    """参数为坏 Datum/NULL 信封；返回无；长度、NULL 标志或 char 边界未验证抛断言。"""
    with pytest.raises(ValueError, match="Q60_PG_NODE_TREE_" + error):
        parser.parse_node_tree(raw)


def test_null_signed_char_and_declared_datum_length_are_preserved() -> None:
    """参数无；返回无；typed NULL、负 char、by-value 声明长度被合并或猜测改写抛断言。"""
    null = _CONST.replace(":constisnull false", ":constisnull true").replace("4 [ 42 0 0 0 0 0 0 0 ]", "<>")
    assert _record(parser.parse_node_tree(null)["fields"])["constvalue"] is None
    short = _CONST.replace(":constlen 4", ":constlen 2").replace(":constvalue 4", ":constvalue 2")
    value = _record(_record(parser.parse_node_tree(short)["fields"])["constvalue"])
    assert value == {"length": 2, "bytes": [42, 0, 0, 0, 0, 0, 0, 0]}
    signed = _CONST.replace(":constlen 4", ":constlen -1").replace(":constbyval true", ":constbyval false")
    signed = signed.replace("4 [ 42 0 0 0 0 0 0 0 ]", "3 [ -128 0 255 ]")
    assert _record(_record(parser.parse_node_tree(signed)["fields"])["constvalue"]) == {
        "length": 3, "bytes": [-128, 0, 255]}


def test_only_defined_location_is_removed_and_list_order_is_retained() -> None:
    """参数无；返回无；移除非location字段、交换参数不变或丢失嵌套位置校验抛断言。"""
    shifted = re.sub(r":location -?[0-9]+", ":location -1", _OPERATOR)
    assert parser.parse_node_tree(shifted) == parser.parse_node_tree(_OPERATOR)
    swapped = _OPERATOR.replace(_VAR + " " + _CONST, _CONST + " " + _VAR)
    assert parser.parse_node_tree(swapped) != parser.parse_node_tree(_OPERATOR)
    with pytest.raises(ValueError, match="UNKNOWN_FIELD"):
        parser.parse_node_tree(_VAR.replace(":location 10", ":stmt_location 10"))


def test_matrix_large_numeric_collision_stays_distinct(matrix_rows: list[dict[str, JsonValue]]) -> None:
    """参数为原PG矩阵；返回无；38位常量在旧 Decimal 误等路径之外仍被误合并抛断言。"""
    row = next(value for value in matrix_rows if value["id"] == "numeric_38_digit_collision")
    original, negative = row["original_conbin"], row["negative_conbin"]
    assert isinstance(original, str) and isinstance(negative, str)
    assert row["postgres_constant_values_distinct"] is True
    assert parser.parse_node_tree(original) != parser.parse_node_tree(negative)


def test_binding_projection_has_independent_expected_paths_and_no_authority() -> None:
    """参数无；返回无；引用去重/丢失、路径错误、VAR缺字段或 presence 被当权威抛断言。"""
    tree = parser.parse_node_tree(_OPERATOR)
    before = deepcopy(tree)
    assert parser.native_tree_bindings(tree) == {"authority_verified": False, "oid_references": [
        {"path": "/fields/opno", "tag": "OPEXPR", "field": "opno", "catalog": "pg_operator", "oid": 521},
        {"path": "/fields/opfuncid", "tag": "OPEXPR", "field": "opfuncid", "catalog": "pg_proc", "oid": 147},
        {"path": "/fields/opresulttype", "tag": "OPEXPR", "field": "opresulttype", "catalog": "pg_type", "oid": 16},
        {"path": "/fields/args/0/fields/vartype", "tag": "VAR", "field": "vartype", "catalog": "pg_type", "oid": 23},
        {"path": "/fields/args/1/fields/consttype", "tag": "CONST", "field": "consttype", "catalog": "pg_type", "oid": 23}],
        "vars": [{"path": "/fields/args/0", "fields": _VAR_FIELDS}]}
    assert tree == before


@pytest.mark.parametrize(("name", "value", "error"), [
    ("tag", "UNAPPROVED", "INVALID_BINDING_TREE"),
    ("fields", None, "INVALID_BINDING_TREE"),
    ("new", True, "INVALID_BINDING_TREE"),
])
def test_binding_projection_rejects_changed_node_envelope(name: str, value: JsonValue, error: str) -> None:
    """参数为树信封变异；返回无；调用者增加未知形状后绑定提取仍接受抛断言。"""
    tree = parser.parse_node_tree(_VAR)
    tree[name] = value
    with pytest.raises(ValueError, match=error):
        parser.native_tree_bindings(tree)


@pytest.mark.parametrize(("name", "value", "error"), [
    ("unknown", 1, "INVALID_BINDING_FIELDS"),
    ("opno", True, "INVALID_BINDING_OID"),
    ("opno", -1, "INVALID_BINDING_OID"),
    ("args", 1, "INVALID_BINDING_LIST"),
    ("args", [1], "INVALID_BINDING_CHILD"),
])
def test_binding_projection_rejects_changed_fields(name: str, value: JsonValue, error: str) -> None:
    """参数为提取前字段变异；返回无；未知字段、坏OID或坏子节点未拒绝抛断言。"""
    tree = parser.parse_node_tree(_OPERATOR)
    _record(tree["fields"])[name] = value
    with pytest.raises(ValueError, match=error):
        parser.native_tree_bindings(tree)


def _nested(depth: int) -> str:
    """参数为包装层数；返回合法 NULLTEST 嵌套；无预期异常。"""
    raw = _VAR
    for _ in range(depth):
        raw = "{NULLTEST :arg " + raw + " :nulltesttype 0 :argisrow false :location -1}"
    return raw


def test_depth_limits_parse_and_binding_without_recursion_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为pytest补丁；返回无；深度限制边界不一致、泄漏RecursionError或绑定绕过限制抛断言。"""
    nested = parser.parse_node_tree(_nested(4))
    monkeypatch.setattr(parser, "_MAX_DEPTH", 3)
    parser.parse_node_tree(_nested(3))
    with pytest.raises(ValueError, match="DEPTH_LIMIT"):
        parser.parse_node_tree(_nested(4))
    with pytest.raises(ValueError, match="DEPTH_LIMIT"):
        parser.native_tree_bindings(nested)


@pytest.mark.parametrize(("name", "limit", "raw", "error"), [
    ("_MAX_INPUT_BYTES", len(_VAR), _VAR + " ", "INPUT_LIMIT"),
    ("_MAX_TOKENS", 2, _VAR, "TOKEN_LIMIT"),
    ("_MAX_NODES", 1, _OPERATOR, "NODE_LIMIT"),
    ("_MAX_DATUM_BYTES", 7, _CONST, "DATUM_LIMIT"),
    ("_MAX_DATUM_BYTES", 3, _CONST, "INTEGER_RANGE"),
])
def test_other_resource_limits_fail_closed(monkeypatch: pytest.MonkeyPatch, name: str, limit: int, raw: str, error: str) -> None:
    """参数为资源常量和边界输入；返回无；字节/token/节点/Datum上限未生效抛断言。"""
    monkeypatch.setattr(parser, name, limit)
    with pytest.raises(ValueError, match=error):
        parser.parse_node_tree(raw)


@pytest.mark.parametrize("raw", [
    "{BOOLEXPR :boolop xor :args (" + _VAR + ") :location 1}",
    "{NULLTEST :arg " + _VAR + " :nulltesttype 2 :argisrow false :location 1}",
    "{RELABELTYPE :arg " + _VAR + " :resulttype 23 :resulttypmod -1 :resultcollid 0 :relabelformat 4 :location 1}",
])
def test_unknown_pg16_enum_values_are_not_adopted(raw: str) -> None:
    """参数为不属于PG16的布尔/转换/NULL测试枚举；返回无；任意未知值被自动收养抛断言。"""
    with pytest.raises(ValueError, match="UNKNOWN_(BOOL_OPERATOR|ENUM)"):
        parser.parse_node_tree(raw)
