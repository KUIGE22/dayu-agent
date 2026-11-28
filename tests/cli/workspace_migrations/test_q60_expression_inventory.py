"""Q60 全表达式只读盘点：原字节/PG16 AST 同源、所有形态保留、未知显式记录及当前探针不冒充运行期。"""

from collections.abc import Iterator
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_expression_inventory as inventory
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """参数无；在每个纯单元测试内禁止 socket 并产出无值；任何网络/数据库尝试抛断言。"""
    with patch("socket.socket", side_effect=AssertionError("盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("盘点禁止网络/数据库")
    ):
        yield


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回固定源码重算完整清单；来源漂移抛异常，socket 或数据库导入抛断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("盘点禁止网络/数据库")
    ):
        result = inventory.build_inventory(_ROOT)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration."))
                   for name in set(sys.modules) - before)
    return result


def test_all_four_frozen_kinds_are_covered_without_unparsed(expected: dict[str, JsonValue]) -> None:
    """参数为全量清单；返回无；缺步、误把 ALTER ADD 当非创建或未解析项被隐藏时抛断言。"""
    assert expected["counts"] == {"statements": 2722, "expressions": 1922, "unparsed": 0,
        "by_object_type": {"constraint": 2336, "index": 126, "trigger": 114, "policy": 146},
        "operations": {"create": 2722}}
    assert expected["unparsed"] == []
    assert sha256((_ROOT / inventory._BASE).read_bytes()).hexdigest() == inventory._BASE_SHA
    parser_version = pgast.array(expected["parser_version"])
    assert parser_version[0] == 16
    for name in ("database_access", "sql_executed", "bindings_verified", "installable"):
        assert expected[name] is False
    assert expected["runtime_validation_status"] == "not_run"


def test_every_selected_statement_and_expression_has_complete_source_identity(expected: dict[str, JsonValue]) -> None:
    """参数为全量清单；返回无；原字节选择器、资产摘要、表达式摘要或来源序号错配时抛断言。"""
    base = pgast.record(json.loads((_ROOT / inventory._BASE).read_bytes()))
    by_id = {order.text_value(step["id"]): step for step in order.rows(base, "steps")}
    assets = {order.text_value(asset["path"]): asset for asset in order.rows(base, "assets")}
    sources: dict[str, bytes] = {}
    selected_ids = {identity for identity, step in by_id.items() if step["object_type"] in inventory._KINDS}
    assert {order.text_value(step["id"]) for step in order.rows(expected, "statements")} == selected_ids
    for expression in order.rows(expected, "expressions"):
        path, identity = order.text_value(expression["source"]), order.text_value(expression["id"])
        if path not in sources:
            sources[path] = read_source(_ROOT, _ROOT.parent, path)
        asset = assets[path]
        assert len(sources[path]) == expression["source_bytes"] == asset["bytes"]
        assert sha256(sources[path]).hexdigest() == expression["source_sha256"] == asset["sha256"]
        step = by_id[identity]
        assert expression["statement_sha256"] == step["sha256"]
        source_selector = pgast.array(expression["source_selector"])
        start, end = source_selector
        assert type(start) is int and type(end) is int
        statement = sources[path][start:end]
        left, right = pgast.array(expression["selector"])
        assert type(left) is int and type(right) is int
        selected = statement[left:right]
        assert selected.decode() == expression["source_text"]
        assert sha256(selected).hexdigest() == expression["expression_sha256"]
        assert inventory._semantic(pgast.expression_tree(selected.decode())) == inventory._semantic(expression["ast"])
        assert expression["source_ordinal"] == int(identity.split(":")[1][1:])


def test_original_node_and_semantic_form_counts_are_independent(expected: dict[str, JsonValue]) -> None:
    """参数为全量清单；返回无；只报 CASE、把反解 ARRAY 当原 SQL 或混淆表达式数/节点数时抛断言。"""
    nodes = pgast.record(expected["node_counts"])
    assert {name: nodes[name] for name in ("CaseExpr", "TypeCast", "FuncCall", "CollateClause")} == {
        "CaseExpr": 15, "TypeCast": 573, "FuncCall": 287, "CollateClause": 1}
    forms = {order.text_value(row["form"]): row for row in order.rows(expected, "forms")}
    for name, expression_count, node_count in (
        ("CASE", 13, 15), ("TypeCast", 340, 573), ("FuncCall", 263, 287), ("COLLATE", 1, 1),
        ("TYPEMOD", 3, 22), ("ARRAY", 0, 0), ("MULTIDIMENSIONAL_ARRAY", 0, 0), ("SUBSCRIPT", 0, 0),
        ("SubLink", 0, 0), ("COMPARISON", 1603, 1974), ("ARITHMETIC", 10, 21),
    ):
        assert forms[name]["expression_count"] == expression_count
        assert forms[name]["node_occurrences"] == node_count
    assert len([name for name in forms if name.startswith("function:")]) == 12
    assert pgast.record(expected["index_key_metadata_counts"])["IndexElem.collation"] == 153
    parentheses = order.rows(expected, "source_syntax_forms")[0]
    assert parentheses["node_occurrences"] == 0
    assert type(parentheses["source_token_pair_occurrences"]) is int and parentheses["source_token_pair_occurrences"] > 0


def test_all_form_occurrences_are_complete_and_frequency_sorted(expected: dict[str, JsonValue]) -> None:
    """参数为全量清单；返回无；样例替代全集、来源被截断、频次或稳定排序不符时抛断言。"""
    expressions = order.rows(expected, "expressions")
    by_id = {order.text_value(row["expression_id"]): row for row in expressions}
    forms = order.rows(expected, "forms")
    ordering: list[tuple[int, int, str]] = []
    for form in forms:
        name = order.text_value(form["form"])
        occurrences = order.rows(form, "occurrences")
        assert len(occurrences) == form["expression_count"]
        total = 0
        for reference in occurrences:
            expression = by_id[order.text_value(reference["expression_id"])]
            for key in reference:
                assert reference[key] == expression[key]
            count = pgast.record(expression["forms"])[name]
            assert type(count) is int
            total += count
        assert total == form["node_occurrences"]
        count_expressions, count_nodes = form["expression_count"], form["node_occurrences"]
        assert type(count_expressions) is int and type(count_nodes) is int
        ordering.append((-count_expressions, -count_nodes, name))
    assert ordering == sorted(ordering)


@pytest.mark.parametrize("expression", [
    "CASE WHEN a > 0 THEN CASE WHEN b IS NULL THEN true ELSE false END ELSE false END",
    "a COLLATE pg_catalog.\"C\" = '中文' COLLATE pg_catalog.\"C\"",
    "a::numeric(12,3) > 0", "(ARRAY[[1,2],[3,4]])[1][2] > 0",
    "EXISTS (SELECT 1 FROM other_table WHERE other_table.id = a)",
    "COALESCE(a, 0) > 0 AND (b IS NULL OR b > 1)",
    "a IN ('CASE', 'not an operator')", "(a + b) * 3 >= 1",
])
def test_all_requested_expression_families_are_traversed(expression: str) -> None:
    """参数为覆盖多种原生 AST 的真实语法；返回无；只支持一小片 CASE、字面量丢失或取错原偏移时抛断言。"""
    source = ("-- 中文说明\nALTER TABLE public.probe ADD CONSTRAINT c CHECK (" + expression + ");").encode()
    result = inventory.audit_statement(source)
    assert result["classification"] == "create" and result["unparsed"] == []
    rows = order.rows(result, "expressions")
    assert len(rows) == 1
    selected = rows[0]
    left, right = pgast.array(selected["selector"])
    assert type(left) is int and type(right) is int
    assert source[left:right].decode() == selected["source_text"]
    assert inventory._semantic(selected["ast"]) == inventory._semantic(pgast.expression_tree(expression))
    assert selected["forms"] == {name: count for name, count in sorted(inventory._forms(pgast.expression_tree(expression)).items())}


@pytest.mark.parametrize(("source", "classification", "count"), [
    (b"ALTER TABLE public.probe VALIDATE CONSTRAINT c;", "alter_non_creation", 0),
    (b"ALTER TABLE public.probe ALTER COLUMN a SET DEFAULT 1 + 2;", "alter_non_creation", 1),
    (b"ALTER POLICY p ON public.probe USING (a IS NOT NULL);", "alter_non_creation", 1),
    (b"CREATE INDEX i ON public.probe ((a + 1)) WHERE a > 0;", "create", 2),
    (b"CREATE TRIGGER t BEFORE UPDATE ON public.probe FOR EACH ROW WHEN (NEW.a > 0) EXECUTE FUNCTION public.f();", "create", 1),
    (b"CREATE POLICY p ON public.probe USING (a > 0) WITH CHECK (a < 3);", "create", 2),
])
def test_non_creation_alter_and_each_carrier_are_explicit(source: bytes, classification: str, count: int) -> None:
    """参数为原 DDL、预期分类及槽数；返回无；ALTER 误报创建、漏表达式或隐藏未知形态时抛断言。"""
    result = inventory.audit_statement(source)
    assert result["classification"] == classification
    assert len(order.rows(result, "expressions")) == count and result["unparsed"] == []


def test_unknown_syntax_nodes_and_slots_remain_visible() -> None:
    """参数无；返回无；原生解析失败、未知节点或未声明表达式槽被丢弃时抛断言。"""
    malformed = inventory.audit_statement(b"ALTER TABLE invalid ????;")
    assert malformed["classification"] == "unparsed" and malformed["unparsed"]
    tree: dict[str, JsonValue] = {"AlterTableStmt": {"cmds": [], "future_expression": {
        "FutureExpr": {"nested": {"ColumnRef": {"fields": [{"String": {"sval": "a"}}], "location": 0}}}}}}
    with patch.object(pgast, "parse_statement", return_value=tree):
        result = inventory.audit_statement(b"a")
    errors = order.rows(result, "unparsed")
    assert any(row.get("reason") == "unknown_native_node" for row in errors)
    assert any(row.get("reason") == "expression_outside_declared_slot" for row in errors)
    assert pgast.record(result["node_counts"])["FutureExpr"] == 1


def test_locationless_expression_is_unparsed_not_silently_removed() -> None:
    """参数无；返回无；有表达式而无法提取原文时被误报无表达式或已覆盖则抛断言。"""
    tree: dict[str, JsonValue] = {"CreatePolicyStmt": {"qual": {"A_Const": {"boolval": {"boolval": True}}}}}
    with patch.object(pgast, "parse_statement", return_value=tree):
        result = inventory.audit_statement(b"CREATE POLICY p ON public.t USING (true);")
    expression = order.rows(result, "expressions")[0]
    assert expression["status"] == "unparsed" and expression["source_text"] is None
    assert pgast.record(expression["current_checker"])["status"] == "not_run"
    assert result["unparsed"]


def test_current_checker_first_failure_is_recorded_without_claiming_binding() -> None:
    """参数无；返回无；首失败被覆盖、重复探针或语法成功被当成绑定/执行证明时抛断言。"""
    with patch.object(inventory.checker, "probe_expression_syntax", side_effect=ValueError("first-original-failure")) as probe:
        result = inventory.audit_statement(b"CREATE POLICY p ON public.t USING (a > 0);")
    assert probe.call_count == 1
    expression = order.rows(result, "expressions")[0]
    assert pgast.record(expression["current_checker"]) == {
        "status": "first_failure", "error": "first-original-failure", "bound": False, "executed": False}


def test_original_literal_cast_typmod_and_precedence_are_not_erased() -> None:
    """参数无；返回无；常量、typmod、数组或优先级在统计/源回证中被规范掉时抛断言。"""
    for left, right in (("a = 'Original'", "a = 'original'"), ("a::numeric(12,3)", "a::numeric(13,3)"),
                        ("a OR b AND c", "(a OR b) AND c"), ("ARRAY[1,2]", "ARRAY[1,3]")):
        assert inventory._semantic(pgast.expression_tree(left)) != inventory._semantic(pgast.expression_tree(right))


def test_array_subscripts_null_tests_and_sublinks_have_distinct_forms() -> None:
    """参数无；返回无；多数组、两个下标、空值测试或子查询形态被混同/漏计时抛断言。"""
    arrays = inventory._forms(pgast.expression_tree("(ARRAY[[1,2],[3,4]])[1][2]"))
    assert arrays["ARRAY"] == 3 and arrays["MULTIDIMENSIONAL_ARRAY"] == 1
    assert arrays["SUBSCRIPT"] == 1 and arrays["ARRAY_INDEX_OR_SLICE"] == 2
    tests = inventory._forms(pgast.expression_tree("a IS NULL OR b IS NOT NULL"))
    assert tests["NULL_TEST"] == 2 and tests["IS_NULL"] == tests["IS_NOT_NULL"] == 1
    assert inventory._forms(pgast.expression_tree("EXISTS (SELECT 1)"))["SubLink"] == 1


def test_base_and_source_byte_drift_fail_before_parsing(tmp_path: Path) -> None:
    """参数为临时根；返回无；固定基线或源字节漂移后仍统计时抛断言，不写真实固定产物。"""
    destination = tmp_path / inventory._BASE
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"forged")
    with pytest.raises(ValueError, match="^Q60_EXPRESSION_BASE_DRIFT$"):
        inventory.build_inventory(tmp_path)
    source = b"ALTER TABLE public.probe ADD CHECK (a > 0);"
    manifest: dict[str, JsonValue] = {"assets": [{"path": "probe.sql", "bytes": len(source),
        "sha256": sha256(source).hexdigest()}], "steps": [{"id": "a000:s0001", "source": "probe.sql",
        "selector": [0, len(source)], "object_type": "constraint", "sha256": sha256(source).hexdigest()}]}
    raw = json.dumps(manifest).encode()
    destination.write_bytes(raw)
    (tmp_path / "probe.sql").write_bytes(source.replace(b"a > 0", b"a > 1"))
    checker = tmp_path / "utils/q60_sql_expression.py"
    checker.parent.mkdir()
    checker.write_bytes((_ROOT / "utils/q60_sql_expression.py").read_bytes())
    with patch.object(inventory, "_BASE_SHA", sha256(raw).hexdigest()), pytest.raises(ValueError, match="^Q60_EXPRESSION_SOURCE_DRIFT:"):
        inventory.build_inventory(tmp_path)


def test_cli_prints_only_json_without_writing(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为真实清单与输出捕获；返回无；CLI 写文件、连库或打印非清单内容时抛断言。"""
    with patch.object(inventory, "build_inventory", return_value=expected), patch.object(
        sys, "argv", ["audit-expression-inventory"]
    ), patch.object(Path, "write_text", side_effect=AssertionError("只允许 stdout")), patch.object(
        Path, "write_bytes", side_effect=AssertionError("只允许 stdout")
    ):
        inventory.main()
    printed: JsonValue = json.loads(capsys.readouterr().out)
    assert printed == expected


def test_imported_checker_and_on_disk_checker_must_match() -> None:
    """参数无；返回无；当前调用的 checker 与标注源摘要不一致时仍继续统计则抛断言。"""
    with patch.object(inventory, "_IMPORTED_CHECKER_SHA", "forged"), pytest.raises(
        ValueError, match="^Q60_EXPRESSION_CHECKER_IMPORT_DRIFT$"
    ):
        inventory.build_inventory(_ROOT)
