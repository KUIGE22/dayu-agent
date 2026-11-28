"""Q60 函数全量只读语法盘点：固定原件、未知显式、网络禁止，成功不冒充运行期绑定。"""

from collections.abc import Iterator
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_function_bodies as inventory
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[3]
_SOURCE = b"CREATE FUNCTION public.f() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$;"
_GENERATED = "docs/plans/q60-formal-20261125/generated-selectors-v1.json"


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；每个测试内禁止socket/连接并产出无值；任何网络或数据库尝试抛断言。"""
    with patch("socket.socket", side_effect=AssertionError("函数盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("函数盘点禁止网络/数据库")
    ):
        yield


@pytest.fixture(scope="module")
def full_inventory() -> dict[str, JsonValue]:
    """参数无；返回固定v1全量重算；源漂移/网络尝试/导入数据库驱动抛异常或断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("函数盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("函数盘点禁止网络/数据库")
    ):
        result = inventory.build_inventory(_ROOT)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration."))
                   for name in set(sys.modules) - before)
    return result


def test_all_fixed_functions_are_enumerated_with_explicit_offline_gaps(full_inventory: dict[str, JsonValue]) -> None:
    """参数为全量盘点；校验所有CREATE/ALTER/语言及离线缺口均计入，返回无；漏项或夸大证明抛断言。"""
    assert full_inventory["function_steps"] == 1520
    assert full_inventory["selected_statements"] == 1507
    assert len(pgast.array(full_inventory["missing_source_selectors"])) == 13
    summary = pgast.record(full_inventory["summary"])
    assert summary["operations"] == {"CreateFunctionStmt": 759, "AlterOwnerStmt": 748}
    assert summary["create_languages"] == {"plpgsql": 706, "sql": 53}
    assert summary["native_plpgsql_status"] == {"parsed": 624, "unparsed": 82, "not_applicable": 53}
    assert summary["sql_fragment_status"] == {"parsed": 15362}
    assert summary["polymorphic_create_functions"] == 0
    assert summary["lexical_execute_functions"] == 0
    assert summary["format_call_candidates"] == 5
    assert summary["parsed_format_call_nodes"] == 3
    gaps = order.rows(summary, "coverage_gaps")
    assert len(gaps) == 82
    assert sum("not a known variable" in order.text_value(gap["error"]) for gap in gaps) == 81
    assert [gap["id"] for gap in gaps if gap["error"] == "record variable cannot be part of multiple-item INTO list"] == ["a114:s0009"]
    assert full_inventory["binding_status"] == summary["binding_status"] == "runtime_binding_not_verified"
    for key in ("database_access", "sql_executed", "installable"):
        assert full_inventory[key] is False
    assert summary["read_only_proven"] is False


def test_all_native_forms_counts_and_source_pins_are_independent(full_inventory: dict[str, JsonValue]) -> None:
    """参数为固定清单；逐条回读原源/选择器大小SHA并校验完整形态示例，返回无；任意漂移抛断言。"""
    raw = (_ROOT / inventory._BASE).read_bytes()
    assert len(raw) == 7_135_814 and sha256(raw).hexdigest() == "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
    base = pgast.record(json.loads(raw))
    expected = {order.text_value(row["id"]): row for row in order.rows(base, "steps")
                if row["object_type"] == "function" and "selector" in row}
    sources: dict[str, bytes] = {}
    actual = order.rows(full_inventory, "statements")
    assert {order.text_value(row["id"]) for row in actual} == set(expected)
    for row in actual:
        name = order.text_value(row["source"])
        if name not in sources:
            sources[name] = read_source(_ROOT, _ROOT.parent, name)
        start, end = pgast.array(row["selector"])
        assert type(start) is int and type(end) is int
        original = sources[name][start:end]
        assert len(original) == row["selector_bytes"]
        assert row["source_pin"] == {"bytes": len(original), "sha256": sha256(original).hexdigest()}
        assert row["statement_sha256"] == sha256(original).hexdigest() == expected[order.text_value(row["id"])]["sha256"]
        assert row["source_asset_pin"] == {"bytes": len(sources[name]), "sha256": sha256(sources[name]).hexdigest()}
    for pin in order.rows(full_inventory, "source_pins"):
        source = read_source(_ROOT, _ROOT.parent, order.text_value(pin["path"]))
        assert len(source) == pin["bytes"] and sha256(source).hexdigest() == pin["sha256"]
    summary = pgast.record(full_inventory["summary"])
    forms = pgast.record(summary["native_plpgsql_nodes"])
    examples = pgast.record(summary["native_plpgsql_examples"])
    assert set(forms) == set(examples)
    assert forms["PLpgSQL_exception_block"] == 162
    assert forms["PLpgSQL_stmt_fors"] == 213
    assert forms["PLpgSQL_stmt_foreach_a"] == 23
    assert forms["PLpgSQL_stmt_return_query"] == 15
    assert set(pgast.record(summary["sql_nodes_including_expression_wrappers"])) == set(pgast.record(summary["sql_node_examples"]))
    assert len(order.rows(summary, "format_source_candidates")) == 5


def test_dynamic_sql_formats_exceptions_and_all_loop_shapes_are_preserved() -> None:
    """参数无；动态执行只保留字符串不绑定，循环/异常/返回各结构不丢弃，返回无；缺形态抛断言。"""
    source = b"""CREATE FUNCTION public.loops() RETURNS SETOF int LANGUAGE plpgsql AS $body$
DECLARE item int; rec record;
BEGIN
  FOREACH item IN ARRAY ARRAY[1,2] LOOP RETURN NEXT item; END LOOP;
  FOR item IN 1..2 LOOP CONTINUE WHEN item=1; END LOOP;
  WHILE false LOOP EXIT; END LOOP;
  LOOP EXIT; END LOOP;
  FOR rec IN EXECUTE format('SELECT %L::int', '1') LOOP RETURN NEXT 1; END LOOP;
  EXECUTE format('UPDATE %I SET x=$1', 't') USING 1;
  RETURN QUERY EXECUTE 'SELECT 2';
  RETURN QUERY SELECT 3;
EXCEPTION WHEN others THEN RAISE EXCEPTION USING MESSAGE=SQLERRM;
END $body$;"""
    result = inventory.audit_statement(source)
    body = pgast.record(result["body"])
    assert body["native_plpgsql_status"] == "parsed"
    nodes = pgast.record(body["native_plpgsql_nodes"])
    for name in ("PLpgSQL_stmt_foreach_a", "PLpgSQL_stmt_fori", "PLpgSQL_stmt_while", "PLpgSQL_stmt_loop",
                 "PLpgSQL_stmt_dynfors", "PLpgSQL_stmt_dynexecute", "PLpgSQL_stmt_return_query", "PLpgSQL_exception"):
        assert name in nodes
    assert pgast.record(pgast.record(body["lexical"])["forms"])["EXECUTE"] == 3
    fragments = order.rows(body, "sql_fragments")
    assert all(fragment["parse_status"] == "parsed" for fragment in fragments)
    relations = [relation for fragment in fragments for relation in order.rows(pgast.record(fragment["sql"]), "relations")]
    assert relations == []
    assert body["read_only_proven"] is False


def test_sql_dml_ddl_qualified_calls_and_relations_are_syntax_only() -> None:
    """参数无；SQL DML/DDL、限定调用、CTE与关系原名均保留但不猜目标，返回无；错算为只读抛断言。"""
    source = b"""CREATE FUNCTION public.effects() RETURNS void LANGUAGE sql AS $$
      WITH changed AS (UPDATE public.t SET x=1 RETURNING id) SELECT public.f(id) FROM changed;
      INSERT INTO public.other_table SELECT * FROM public.t;
      DELETE FROM public.t;
      CREATE TABLE public.new_table(x int);
      SELECT pg_catalog.set_config('x.y','z',true);
    $$;"""
    body = pgast.record(inventory.audit_statement(source)["body"])
    effects = pgast.record(body["observed_sql_effects"])
    assert effects["dml_nodes"] == {"UpdateStmt": 1, "InsertStmt": 1, "DeleteStmt": 1}
    assert effects["ddl_dcl_nodes"] == {"CreateStmt": 1}
    assert effects["read_only_proven"] is False
    first = pgast.record(order.rows(body, "sql_fragments")[0]["sql"])
    assert any(row["name_parts"] == ["public", "f"] for row in order.rows(first, "calls"))
    assert {tuple(pgast.array(row["name_parts"])) for row in order.rows(first, "relations")} == {("public", "t"), ("changed",)}


@pytest.mark.parametrize("source,mode", ((b"ALTER FUNCTION public.f(int) IMMUTABLE;", "AlterFunctionStmt"),
    (b"ALTER FUNCTION public.f(int) OWNER TO alice;", "AlterOwnerStmt")))
def test_both_alter_forms_are_native_and_never_treated_as_create(source: bytes, mode: str) -> None:
    """参数为两类ALTER与原生节点名；完整保留动作且不虚构正文，返回无；误分类抛断言。"""
    result = inventory.audit_statement(source)
    assert result["operation"] == mode and "body" not in result
    assert mode in pgast.record(result["native"])


def test_polymorphic_types_arrays_typmods_modes_and_default_calls() -> None:
    """参数无；类型/数组/typmod/默认表达式与参数模式必须完整，返回无；丢失或误绑定抛断言。"""
    result = inventory.audit_statement(b"""CREATE FUNCTION public.poly(IN first anyelement,
        second numeric(12,3)[] DEFAULT public.seed()) RETURNS anyelement LANGUAGE sql AS $$ SELECT first $$;""")
    assert pgast.record(result["return_type"])["polymorphic"] is True
    parameters = order.rows(result, "parameters")
    assert pgast.record(parameters[1]["type"])["array_bounds"]
    assert pgast.record(parameters[1]["type"])["typmods"]
    assert parameters[0]["mode"] == "FUNC_PARAM_IN"
    assert any(call["name_parts"] == ["public", "seed"] for call in order.rows(pgast.record(result["declaration_features"]), "calls"))
    assert inventory.summarize([result])["polymorphic_create_functions"] == 1


def test_offline_plpgsql_failure_keeps_all_body_lexical_counts() -> None:
    """参数无；离线复合字段错误必须显式并保留所有体的词法统计，返回无；伪称解析成功抛断言。"""
    result = inventory.audit_statement(b"""CREATE FUNCTION public.unbound() RETURNS void LANGUAGE plpgsql AS $$
      DECLARE row public.missing%ROWTYPE;
      BEGIN row.x:=format('column %I', 'x'); END $$;""")
    body = pgast.record(result["body"])
    assert body["native_plpgsql_status"] == "unparsed"
    lex = pgast.record(body["lexical"])
    assert lex["format_call_candidates"] == 1
    assert order.rows(lex, "format_source_candidates")[0]["first_argument_literal_source"] == "'column %I'"
    assert len(order.rows(inventory.summarize([result]), "coverage_gaps")) == 1


def test_native_lexer_ignores_comment_string_and_quoted_keyword_decoys() -> None:
    """参数无；注释/字面量/引号标识符不能算动态EXECUTE，返回无；误计抛断言。"""
    lex = inventory._lexical("-- EXECUTE format('x');\n SELECT 'EXECUTE format()' AS \"EXECUTE\"; /* LOOP */")
    assert pgast.record(lex["forms"])["EXECUTE"] == 0
    assert pgast.record(lex["forms"])["LOOP"] == 0
    assert lex["format_call_candidates"] == 0


@pytest.mark.parametrize("mode,query,status", ((2, "public.f(1)", "parsed"), (3, "x:=public.f(1)", "parsed"),
    (4, "x.y:=1", "parsed"), (5, "x.y.z:=1", "parsed"), (1, "1", "unparsed"),
    (3, "not_assignment", "unparsed"), (0, "SELECT ; nonsense", "unparsed")))
def test_expression_wrappers_are_syntax_only_and_unknown_modes_stay_unknown(mode: int, query: str, status: str) -> None:
    """参数为模式、表达式及预期；包装只解析语法且未知不跳过，返回无；误接纳抛断言。"""
    assert inventory._fragment(query, mode, "/test")["parse_status"] == status


def _fixture_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selector: JsonValue, digest: str) -> Path:
    """参数为专用纯单元目录/补丁/选择器/摘要；生成明确非正式fixture验证拒绝分支；文件失败抛OSError。"""
    raw = json.dumps({"assets": [{"path": "source.sql", "bytes": len(_SOURCE), "sha256": sha256(_SOURCE).hexdigest()}],
        "steps": [{"id": "fixture:1", "object_type": "function", "source": "source.sql", "selector": selector,
                   "sha256": digest, "status": "fixture_only"}]}).encode()
    path = tmp_path / inventory._BASE
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    (tmp_path / "source.sql").write_bytes(_SOURCE)
    monkeypatch.setattr(inventory, "_BASE_BYTES", len(raw))
    monkeypatch.setattr(inventory, "_BASE_SHA256", sha256(raw).hexdigest())
    return tmp_path


@pytest.mark.parametrize("selector", ([False, 10], [-1, 10], [0, 10000], [0], "0:10"))
def test_selector_shape_and_bounds_are_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selector: JsonValue) -> None:
    """参数为临时fixture、补丁与错误选择器；范围/类型错误拒绝，返回无；未拒绝抛断言。"""
    root = _fixture_manifest(tmp_path, monkeypatch, selector, sha256(_SOURCE).hexdigest())
    with pytest.raises(ValueError, match="Q60_BODY_SELECTOR_INVALID|Q60_PG_AST_ARRAY_REQUIRED"):
        inventory.build_inventory(root)


@pytest.mark.parametrize("fault", ("base", "source", "selector-sha", "mid-scan"))
def test_every_source_layer_drift_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """参数为临时fixture/补丁/漂移层；清单、全源、选择器与扫描中变化分别拒绝，返回无；漏拒绝抛断言。"""
    root = _fixture_manifest(tmp_path, monkeypatch, [0, len(_SOURCE)],
                             "0" * 64 if fault == "selector-sha" else sha256(_SOURCE).hexdigest())
    if fault == "base":
        path = root / inventory._BASE
        path.write_bytes(path.read_bytes() + b"\n")
    elif fault == "source":
        (root / "source.sql").write_bytes(_SOURCE + b"\n")
    if fault == "mid-scan":
        with patch.object(inventory, "read_source", side_effect=[_SOURCE, _SOURCE + b"\n"]):
            with pytest.raises(ValueError, match="Q60_BODY_SOURCE_CHANGED_DURING_SCAN"):
                inventory.build_inventory(root)
    else:
        with pytest.raises(ValueError, match="Q60_BODY_(BASE|SOURCE|SELECTOR)_DRIFT"):
            inventory.build_inventory(root)


def test_sql_standard_body_unknown_language_and_cli_are_explicit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str]) -> None:
    """参数为纯单元目录/补丁/输出；标准SQL体、未知语言与JSON CLI边界清晰，返回无；误声明运行期抛断言。"""
    standard = inventory.audit_statement(b"CREATE FUNCTION public.f(x int) RETURNS int LANGUAGE sql RETURN x+1;")
    assert pgast.record(standard["body"])["sql_fragments"]
    unknown = inventory.audit_statement(b"CREATE FUNCTION public.f() RETURNS void LANGUAGE internal AS 'symbol';")
    assert pgast.record(unknown["body"])["coverage_gap"] == "language_body_not_inspected"
    root = _fixture_manifest(tmp_path, monkeypatch, [0, len(_SOURCE)], sha256(_SOURCE).hexdigest())
    assert inventory.main(["--root", str(root), "--summary"]) == 0
    result = pgast.record(json.loads(capsys.readouterr().out))
    assert result["binding_status"] == "runtime_binding_not_verified"
    assert "statements" not in result


@pytest.fixture(scope="module")
def generated_inventory() -> dict[str, JsonValue]:
    """参数无；在禁网条件下返回显式生成清单的全量正文扫描；任何源/生成器漂移抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("函数盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("函数盘点禁止网络/数据库")
    ):
        return inventory.build_inventory(_ROOT, generated_manifest=Path(_GENERATED))


def test_explicit_generated_input_closes_thirteen_selectors_and_scans_actual_sql_bodies(
    generated_inventory: dict[str, JsonValue], full_inventory: dict[str, JsonValue],
) -> None:
    """参数为显式/默认盘点；十三CREATE正文必须真解析，默认不得默采纳文档；缺体或夸大绑定抛断言。"""
    assert full_inventory["generated_input"] is None
    assert len(pgast.array(full_inventory["missing_source_selectors"])) == 13
    assert generated_inventory["function_steps"] == generated_inventory["selected_function_steps"] == 1520
    assert generated_inventory["selected_statements"] == 1546
    assert generated_inventory["missing_source_selectors"] == []
    summary = pgast.record(generated_inventory["summary"])
    assert summary["operations"] == {"CreateFunctionStmt": 772, "AlterOwnerStmt": 761, "GrantStmt": 13}
    assert summary["create_languages"] == {"plpgsql": 706, "sql": 66}
    assert summary["sql_fragment_status"] == {"parsed": 15375}
    assert summary["native_plpgsql_status"] == {"parsed": 624, "unparsed": 82, "not_applicable": 66}
    selected = [row for row in order.rows(generated_inventory, "statements") if "parent_step_id" in row]
    assert len(selected) == 39
    creators = [row for row in selected if row["operation"] == "CreateFunctionStmt"]
    assert len(creators) == 13
    for row in creators:
        assert row["source_kind"] == "derived_sql_bundle_not_source_json"
        assert pgast.record(row["specification"])["selector_space"] == "source_json_specification_not_sql"
        assert pgast.record(row["generated_action"])["selector_space"] == "derived_sql_bundle_utf8_bytes"
        assert row["statement_sha256"] == pgast.record(row["generated_action"])["sha256"]
        fragments = order.rows(pgast.record(row["body"]), "sql_fragments")
        assert len(fragments) == 1 and fragments[0]["parse_status"] == "parsed"
        features = pgast.record(fragments[0]["sql"])
        assert pgast.record(features["statement_nodes"])["SelectStmt"] == 1
        assert pgast.record(features["nodes"])["A_ArrayExpr"] == 1
        assert order.rows(features, "calls")
        assert features["binding_status"] == "runtime_binding_not_verified"
    assert generated_inventory["sql_executed"] is False and generated_inventory["installable"] is False
    assert len(order.rows(summary, "coverage_gaps")) == 82


def _generated_root(tmp_path: Path) -> Path:
    """参数为专用临时目录；返回仅含生成loader前置原件的副本，供早期拒绝负例；文件失败抛OSError。"""
    root = tmp_path / "worktree"
    for relative in (inventory._BASE, _GENERATED, inventory.generated._GENERATOR,
                     inventory.generated._MATRIX, inventory.generated._F2):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((_ROOT / relative).read_bytes())
    return root


@pytest.mark.parametrize("fault", ("spec-sha", "action-sha", "bundle-sha"))
def test_generated_manifest_tampering_is_rejected_before_body_scanning(tmp_path: Path, fault: str) -> None:
    """参数为临时副本与摘要层；显式输入不代表信任其spec/body/action，返回无；未拒绝抛断言。"""
    root = _generated_root(tmp_path)
    path = root / _GENERATED
    manifest = pgast.record(json.loads(path.read_bytes()))
    first = order.rows(manifest, "units")[0]
    if fault == "spec-sha":
        pgast.record(first["specification"])["entry_sha256"] = "0" * 64
    elif fault == "action-sha":
        order.rows(first, "actions")[0]["sha256"] = "0" * 64
    else:
        pgast.record(pgast.record(first["generation"])["bundle_pin"])["sha256"] = "0" * 64
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Q60_GENERATED_EXPECTED_MANIFEST_DRIFT"), patch.object(inventory, "audit_statement") as scan:
        inventory.build_inventory(root, generated_manifest=Path(_GENERATED))
    scan.assert_not_called()


@pytest.mark.parametrize("kind", ("relative", "absolute", "symlink"))
def test_explicit_generated_manifest_cannot_escape_root(tmp_path: Path, kind: str) -> None:
    """参数为临时副本及越界方式；绝对/相对/软链接越界均拒绝，返回无；接纳外部文件抛断言。"""
    root = _generated_root(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    path = Path("../outside.json") if kind == "relative" else outside
    if kind == "symlink":
        path = root / "link.json"
        path.symlink_to(outside)
    with pytest.raises(ValueError, match="Q60_BODY_GENERATED_MANIFEST_PATH_ESCAPE"):
        inventory.build_inventory(root, generated_manifest=path)


def test_generated_cli_routes_only_explicit_manifest_and_keeps_unverified_status(
    generated_inventory: dict[str, JsonValue], capsys: pytest.CaptureFixture[str],
) -> None:
    """参数为真实扩展盘点与输出；CLI必须显式透传路径且保持未绑定，返回无；参数丢失或状态夸大抛断言。"""
    with patch.object(inventory, "build_inventory", return_value=generated_inventory) as build:
        assert inventory.main(["--root", str(_ROOT), "--generated-manifest", _GENERATED, "--summary"]) == 0
    build.assert_called_once_with(_ROOT, generated_manifest=Path(_GENERATED))
    result = pgast.record(json.loads(capsys.readouterr().out))
    assert result["binding_status"] == "runtime_binding_not_verified" and result["sql_executed"] is False
