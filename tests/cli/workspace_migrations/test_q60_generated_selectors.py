"""Q60 十三生成规格的分层原字节选择器与只读重放；不使用数据库或网络。"""

from collections.abc import Iterator
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils import q60_generated_selectors as selectors
from utils import q60_pg16_ast as pgast

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；在每个纯单元测试内禁止socket和连接并产出无值；任何网络/数据库尝试抛断言。"""
    with patch("socket.socket", side_effect=AssertionError("生成选择器禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("生成选择器禁止网络/数据库")
    ):
        yield


@pytest.fixture(scope="module")
def expected_manifest() -> dict[str, JsonValue]:
    """参数无；返回固定真实v1完整重放清单；输入漂移/网络/数据库导入抛异常或断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("生成选择器禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("生成选择器禁止网络/数据库")
    ):
        result = selectors.build_generated_manifest(_ROOT)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration."))
                   for name in set(sys.modules) - before)
    return result


def _copy_manifest(manifest: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为正确清单；返回独立JSON副本供负例修改，不变更固定产物；非法JSON抛ValueError。"""
    return pgast.record(json.loads(json.dumps(manifest)))


def _copy_root(tmp_path: Path) -> Path:
    """参数为专用临时目录；复制固定清单、生成器及两个源供单字节负例；文件缺失/读取失败抛OSError。"""
    root = tmp_path / "worktree"
    for relative in (selectors._BASE, selectors._GENERATOR):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((_ROOT / relative).read_bytes())
    for relative in (selectors._MATRIX, selectors._F2):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((_ROOT / relative).read_bytes())
    return root


def test_all_thirteen_bundles_match_fixed_v1_and_all_thirty_nine_actions_are_original(
    expected_manifest: dict[str, JsonValue],
) -> None:
    """参数为完整清单；逐源/规格/bundle/action回证大小SHA及坐标空间，返回无；任一重写或漏项抛断言。"""
    assert selectors.build_generated_manifest(_ROOT) == expected_manifest
    loaded = selectors.load_generated_units(_ROOT, expected_manifest)
    assert list(loaded) == [f"generated:{index:02}" for index in range(13)]
    assert expected_manifest["unit_count"] == 13 and expected_manifest["action_count"] == 39
    for flag in ("database_access", "sql_executed", "installable"):
        assert expected_manifest[flag] is False
    assert expected_manifest["binding_status"] == "runtime_binding_not_verified"
    fixed = pgast.record(json.loads((_ROOT / selectors._BASE).read_bytes()))
    fixed_steps = {order.text_value(row["id"]): row for row in order.rows(fixed, "steps")}
    origins: dict[str, int] = {}
    for unit in order.rows(expected_manifest, "units"):
        identity, path = order.text_value(unit["id"]), order.text_value(unit["source"])
        origins[path] = origins.get(path, 0) + 1
        source = (_ROOT / path).read_bytes()
        specification = pgast.record(unit["specification"])
        start, end = pgast.array(specification["source_byte_selector"])
        assert type(start) is int and type(end) is int
        assert end - start == specification["entry_bytes"]
        assert sha256(source[start:end]).hexdigest() == specification["entry_sha256"]
        selected = selectors.select_json_value(source, order.text_value(specification["json_pointer"]))
        assert (selected.start, selected.end) == (start, end)
        assert specification["selector_space"] == "source_json_specification_not_sql"
        statements = loaded[identity]
        assert len(statements) == 3
        bundle = b"".join(statements)
        generation = pgast.record(unit["generation"])
        assert generation["bundle_pin"] == {"bytes": len(bundle), "sha256": sha256(bundle).hexdigest()}
        assert sha256(bundle).hexdigest() == fixed_steps[identity]["sha256"] == generation["fixed_step_sha256"]
        assert generation["missing_nullable_value"] is False
        for action, statement in zip(order.rows(unit, "actions"), statements, strict=True):
            first, after = pgast.array(action["sql_selector"])
            assert type(first) is int and type(after) is int
            assert bundle[first:after] == statement
            assert action["bytes"] == len(statement) and action["sha256"] == sha256(statement).hexdigest()
            assert action["native_node"] in pgast.parse_statement(statement)
            assert action["selector_space"] == "derived_sql_bundle_utf8_bytes"
    assert origins == {selectors._MATRIX: 11, selectors._F2: 2}
    assert sum(len(statement) for statements in loaded.values() for statement in statements) == 92_870


def test_independent_first_spec_and_generator_golden(expected_manifest: dict[str, JsonValue]) -> None:
    """参数为真实清单；校验独立已知原规格与生成器pin，不用observed刷新expected；失配抛断言。"""
    first = order.rows(expected_manifest, "units")[0]
    assert pgast.record(first["specification"]) == {
        "json_pointer": "/ordered_full_native_rows/baseline_allocation_lines",
        "source_byte_selector": [6247, 10697], "selector_space": "source_json_specification_not_sql",
        "entry_bytes": 4450, "entry_sha256": "9406f26e31c42b463d3e1cab259c2d173f2a96c19cdad58150eb9f5ff855d53b",
        "field_count": 40}
    assert expected_manifest["generator"] == {"path": "utils/build_q60_formal_inputs.py", "bytes": 34264,
        "sha256": "436d8179746001f43621128a4bc88b31cd5239aee0b5d787d8da66fbe2558560"}
    assert pgast.record(pgast.record(first["generation"])["bundle_pin"])["sha256"] == "2c6c1231359cc6d31c9dab5e66e3087a2edbe1c08854f0cb20df8cfe347ed9c2"


def test_utf8_escaped_keys_and_repeated_names_are_located_by_hierarchy() -> None:
    """参数无；中文前缀、JSON转义、同名键/值及嵌套数组必须取正确原字节；失配抛断言。"""
    raw = '{"前缀":"雪","same":"decoy","outer":{"a/b":{"~key":[{"same":"first"},{"same":"雪\\\"x"}]}}}'.encode()
    selected = selectors.select_json_value(raw, "/outer/a~1b/~0key/1/same")
    assert selected.value == '雪"x'
    assert raw[selected.start:selected.end] == '"雪\\\"x"'.encode()
    root = selectors.select_json_value(raw, "")
    assert (root.start, root.end) == (0, len(raw))
    escaped = selectors.select_json_value(b'{"outer":{"\\u006b":[1,2]},"k":3}', "/outer/k/1")
    assert escaped.value == 2
    literal_tilde = selectors.select_json_value(b'{"a~1":4}', "/a~01")
    assert literal_tilde.value == 4


@pytest.mark.parametrize("raw", (b'{"a":1,"\\u0061":2}', b'{"ok":1,"other":{"a":1,"a":2}}',
    b'{"ok":NaN}', b'{"ok":Infinity}', b'{"ok":1} false', b'\xff'))
def test_entire_document_duplicate_keys_invalid_values_and_encoding_are_rejected(raw: bytes) -> None:
    """参数为坏JSON；未选中分支重复键也须拒绝，返回无；接纳非法JSON抛断言。"""
    with pytest.raises((ValueError, UnicodeDecodeError)):
        selectors.select_json_value(raw, "/ok")


@pytest.mark.parametrize("pointer", ("x", "/x~2", "/x/00", "/x/-", "/x/+1", "/x/2", "/absent", "/scalar/x"))
def test_invalid_json_pointers_and_array_indexes_are_rejected(pointer: str) -> None:
    """参数为错误路径；非法转义、数组索引、缺键或标量穿透拒绝，返回无；漏拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_GENERATED_"):
        selectors.select_json_value(b'{"x":[1,2],"scalar":1}', pointer)


@pytest.mark.parametrize("fault", ("spec-selector", "spec-sha", "spec-bytes", "pointer", "bundle-sha", "bundle-bytes",
    "action-selector", "action-sha", "action-kind", "action-count", "generator-pin", "source-pin", "bool-selector", "float-count"))
def test_loader_rejects_any_expected_manifest_layer_drift(expected_manifest: dict[str, JsonValue], fault: str) -> None:
    """参数为真实清单及单层变异；loader不能收养选择器/摘要/种类/真假数漂移，返回无；漏拒绝抛断言。"""
    manifest = _copy_manifest(expected_manifest)
    unit = order.rows(manifest, "units")[0]
    specification = pgast.record(unit["specification"])
    generation = pgast.record(unit["generation"])
    actions = order.rows(unit, "actions")
    if fault == "spec-selector":
        specification["source_byte_selector"] = [6248, 10697]
    elif fault == "spec-sha":
        specification["entry_sha256"] = "0" * 64
    elif fault == "spec-bytes":
        specification["entry_bytes"] = 4451
    elif fault == "pointer":
        specification["json_pointer"] = "/new_preimages"
    elif fault == "bundle-sha":
        pgast.record(generation["bundle_pin"])["sha256"] = "0" * 64
    elif fault == "bundle-bytes":
        pgast.record(generation["bundle_pin"])["bytes"] = 6527
    elif fault == "action-selector":
        actions[0]["sql_selector"] = [1, 6255]
    elif fault == "action-sha":
        actions[0]["sha256"] = "0" * 64
    elif fault == "action-kind":
        actions[2]["kind"] = "GRANT"
    elif fault == "action-count":
        unit["actions"] = [actions[0], actions[1]]
    elif fault == "generator-pin":
        pgast.record(manifest["generator"])["sha256"] = "0" * 64
    elif fault == "source-pin":
        order.rows(manifest, "sources")[0]["sha256"] = "0" * 64
    elif fault == "bool-selector":
        actions[0]["sql_selector"] = [False, 6255]
    else:
        manifest["unit_count"] = 13.0
    with pytest.raises(ValueError, match="^Q60_GENERATED_EXPECTED_MANIFEST_DRIFT$"):
        selectors.load_generated_units(_ROOT, manifest)


@pytest.mark.parametrize("fault", ("matrix-spec-byte", "f2-spec-byte", "generator-byte", "base-byte"))
def test_one_byte_source_spec_generator_or_base_drift_is_not_adopted(
    tmp_path: Path, expected_manifest: dict[str, JsonValue], fault: str,
) -> None:
    """参数为临时副本/真实清单/漂移层；原件任一单字节变化均先拒绝，返回无；未拒绝抛断言。"""
    root = _copy_root(tmp_path)
    relative = {"matrix-spec-byte": selectors._MATRIX, "f2-spec-byte": selectors._F2,
        "generator-byte": selectors._GENERATOR, "base-byte": selectors._BASE}[fault]
    path = root / relative
    raw = path.read_bytes()
    position = 6250 if fault == "matrix-spec-byte" else 19395 if fault == "f2-spec-byte" else len(raw) - 1
    path.write_bytes(raw[:position] + bytes((raw[position] ^ 1,)) + raw[position + 1:])
    with pytest.raises(ValueError, match="Q60_GENERATED_(SOURCE|GENERATOR|BASE)_DRIFT"):
        selectors.load_generated_units(root, expected_manifest)


def test_mutable_primitive_drift_is_rejected_by_original_bundle_hash(expected_manifest: dict[str, JsonValue]) -> None:
    """参数为真实清单；即使文件没变，进程内codec模板变更仍不能生成新body；返回无；误接纳抛断言。"""
    with patch.dict(selectors.generator._PRIMITIVES, {"uuid": "dayu_platform.changed_codec({field})"}):
        with pytest.raises(ValueError, match="Q60_GENERATED_BUNDLE_DRIFT"):
            selectors.load_generated_units(_ROOT, expected_manifest)


def test_actions_reject_extra_statement_and_grant_instead_of_revoke() -> None:
    """参数无；动作切分不得漏第四语句或把GRANT当REVOKE，返回无；误接纳抛断言。"""
    source = b"CREATE FUNCTION public.f() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$;\nALTER FUNCTION public.f() OWNER TO alice;\nREVOKE ALL ON FUNCTION public.f() FROM PUBLIC;\n"
    _, actions = selectors._actions(source)
    assert b"".join(actions) == source
    with pytest.raises(ValueError, match="Q60_GENERATED_ACTION_COUNT_DRIFT"):
        selectors._actions(source + b"SELECT 1;")
    with pytest.raises(ValueError, match="Q60_GENERATED_ACTION_KIND_DRIFT"):
        selectors._actions(source.replace(b"REVOKE ALL ON", b"GRANT ALL ON").replace(b"FROM PUBLIC", b"TO PUBLIC"))


def test_cli_emits_manifest_only_without_sql_or_execution_claim(capsys: pytest.CaptureFixture[str],
    expected_manifest: dict[str, JsonValue]) -> None:
    """参数为输出捕获和真实清单；CLI只写stdout JSON不写SQL/文档，返回无；结构漂移或执行声明抛断言。"""
    assert selectors.main(["--root", str(_ROOT)]) == 0
    assert pgast.record(json.loads(capsys.readouterr().out)) == expected_manifest
