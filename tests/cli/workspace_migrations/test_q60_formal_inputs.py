"""Q60 正式输入的无数据库验收：来源、选择器、剥离边界与拒绝不完整安装声明。"""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import build_q60_formal_inputs as inputs

_ROOT = Path(__file__).resolve().parents[3]
_MANIFEST = _ROOT / "docs/plans/q60-formal-20261125/formal-input-manifest.json"
_MANIFEST_SHA = "2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f"
_V6_GRANTS = ("../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/"
              "dayu/investment/storage/sql/shadow_execution/007_grants.sql")


@pytest.fixture(scope="module")
def manifest() -> dict[str, JsonValue]:
    """参数无；返回实际原件重算清单；来源、选择器或固定身份漂移抛校验异常。"""
    raw = _MANIFEST.read_bytes()
    assert sha256(raw).hexdigest() == _MANIFEST_SHA
    before = set(sys.modules)
    result = inputs.validate_manifest(raw, _ROOT, _ROOT.parent)
    assert not any(name.startswith("tests.integration.investment.") for name in set(sys.modules) - before)
    return result


def _rows(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为清单和字段；返回强类型记录列表；形状不符抛断言。"""
    values = document[key]
    assert isinstance(values, list)
    result: list[dict[str, JsonValue]] = []
    for value in values:
        assert isinstance(value, dict)
        result.append(value)
    return result


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为 JSON 文本列表；返回严格文本元组；非文本或非列表抛断言。"""
    assert isinstance(value, list)
    result: list[str] = []
    for item in value:
        assert isinstance(item, str)
        result.append(item)
    return tuple(result)


def test_real_source_inventory_and_installation_remain_separate(manifest: dict[str, JsonValue]) -> None:
    """参数为实源清单；返回无；断言资产全集存在且没有安装或就绪声明，失配抛断言。"""
    assets = _rows(manifest, "assets")
    assert len(assets) == manifest["asset_count"] == 252
    assert len(_rows(manifest, "fixture_graph")) == 188
    assert all(row["executable"] is False for row in assets)
    assert manifest["installable"] is False and manifest["execution_plan"] is None
    assert manifest["partial_order_complete"] is False
    assert manifest["database_access"] is manifest["runtime_import_tests"] is manifest["sql_output"] is False
    assert len(_rows(manifest, "p1_blocks")) == 3407
    assert len(_rows(manifest, "generated_encoders")) == 13
    paths = {str(row["path"]) for row in assets}
    for filename in ("q010_storage.sql", "q012_storage.sql", "q013_storage.sql"):
        assert any(isinstance(path, str) and path.endswith(filename) for path in paths)
    for directory in ("/qpop/", "/sealed_outcome_views/"):
        assert any(isinstance(path, str) and directory in path for path in paths)


def test_original_q01_and_old_parent_grants_never_reinstalled(manifest: dict[str, JsonValue]) -> None:
    """参数为实源清单；返回无；断言 Q01 的26块及旧父表8块排除，失配抛断言。"""
    excluded = [row for row in _rows(manifest, "p1_blocks") if row["disposition"] == "exclude_existing_f0_object"]
    assert len(excluded) == 34
    assert len([row for row in excluded if "agent_run_outcome_commits" in str(row["subject"])]) == 26
    grants = next(row for row in _rows(manifest, "assets") if row["path"] == _V6_GRANTS)
    spans = _rows(grants, "sql_review_spans")
    assert len(spans) == 14
    assert {name for row in spans for name in _strings(row["old_parent_acl_policy_targets"])} == {
        "organizations", "users", "api_tokens", "user_roles", "roles", "role_permissions", "permissions",
    }
    assert all(row["disposition"] == "strip_old_parent_acl_policy_entire_statement" for row in spans)
    excluded_assets = [row for row in _rows(manifest, "assets") if row["classification"] == "excluded_diagnostic_or_synthetic"]
    assert len(excluded_assets) == 6
    stripped_count = sum(
        bool(row["old_parent_acl_policy_targets"])
        for asset in _rows(manifest, "assets") if "sql_review_spans" in asset
        for row in _rows(asset, "sql_review_spans")
    )
    assert stripped_count == 24


def test_known_derivations_match_independently_recorded_original_hashes(manifest: dict[str, JsonValue]) -> None:
    """参数为实源清单；返回无；断言纯截取与原生成字节同源，失配抛断言。"""
    expected = {
        "original395-body": "cbf2aa347d3e95a04d38e07468a8e69a6805557835e52a6efdc2729c00db11d1",
        "full34-threshold": "3d5c5c1261c5c2194e0f3a286adff7cc55fd891b90573412886c6e8cd53b5853",
        "full34-semantic": "2d3aef8fc120bb211aa9104d03b402d0f8fdebd4fe36271b0a9697a1ef37463c",
        "admission-recipe": "ab47174b4bd37016c9b9d6c85808840e94b5c1e9be6c7b84ab1f208312a93463",
    }
    for row in _rows(manifest, "fragments"):
        if row["id"] in expected:
            selector = row["selector"]
            assert isinstance(selector, dict)
            assert selector["sha256"] == expected[str(row["id"])]
    plan = (_ROOT / "docs/plans/q60-formal-20261125/closure-install-plan.md").read_text()
    for encoder in _rows(manifest, "generated_encoders"):
        if "_admission_pre_e_native_v5" in str(encoder["signature"]):
            relation = str(encoder["signature"]).split("dayu_platform.")[1].removesuffix(")")
            assert f"| `pre-e:{relation}` | {encoder['bytes']} | `{encoder['sha256']}` |" in plan
    encoders = {str(row["signature"]): row for row in _rows(manifest, "generated_encoders")}
    assert encoders["dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests)"]["sha256"] == (
        "11456647754acefdb95a14db30f588b45db288cfcd1bafdeba730954071cfb08"
    )
    assert encoders["dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders)"]["sha256"] == (
        "950f22116084159415050ed1d8f3d349c9b61f1d4947264907fb1191793f38b7"
    )


@pytest.mark.parametrize("field", ["installable", "execution_plan", "partial_order", "asset_count", "fragments", "fixture_graph", "generated_encoders", "p1_blocks"])
def test_forged_readiness_order_or_selector_fails_closed(manifest: dict[str, JsonValue], field: str) -> None:
    """参数为实源清单与被篡改字段；返回无；任何派生字段篡改必须拒绝，未拒绝抛断言。"""
    changed = deepcopy(manifest)
    changed[field] = True if field == "installable" else "tampered"
    with pytest.raises(ValueError, match="Q60_FORMAL_INPUT_MANIFEST_DRIFT"):
        inputs.validate_manifest(inputs.render_manifest(changed).encode(), _ROOT, _ROOT.parent)


def test_missing_original_sql_is_not_hidden_by_asset_count(manifest: dict[str, JsonValue]) -> None:
    """参数为实源清单；返回无；删除非 Python 来源必须拒绝，未拒绝抛断言。"""
    pins = inputs.parse_pins(inputs.render_manifest(manifest).encode())
    omitted = tuple(pin for pin in pins if pin.path != _V6_GRANTS)
    with pytest.raises(ValueError, match="Q60_ORIGINAL_SOURCE_SET_INCOMPLETE"):
        inputs.build_manifest(omitted, _ROOT, _ROOT.parent)


def test_source_bytes_and_duplicate_pins_fail_before_projection(manifest: dict[str, JsonValue]) -> None:
    """参数为实源清单；返回无；错误大小、摘要和重项必须拒绝，未拒绝抛断言。"""
    pins = inputs.parse_pins(inputs.render_manifest(manifest).encode())
    first = pins[0]
    for invalid in (inputs.SourcePin(first.path, first.size + 1, first.digest), inputs.SourcePin(first.path, first.size, "0" * 64)):
        with pytest.raises(ValueError, match="Q60_SOURCE_DRIFT"):
            inputs.build_manifest((invalid, *pins[1:]), _ROOT, _ROOT.parent)
    with pytest.raises(ValueError, match="Q60_SOURCE_SET_NOT_CANONICAL"):
        inputs.build_manifest((first, *pins), _ROOT, _ROOT.parent)


@pytest.mark.parametrize("raw", [b"{}", b'{"assets":[],"assets":[]}', b'{"assets":[{"path":"x","bytes":true,"sha256":"0"}]}'])
def test_invalid_json_shape_or_duplicate_keys_rejected(raw: bytes) -> None:
    """参数为坏 JSON；返回无；断言重复键与错误标量被拒绝，未拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_MANIFEST_"):
        inputs.parse_pins(raw)


@pytest.mark.parametrize("name", ["../../elsewhere", "/etc/passwd", "a/../../elsewhere", ""])
def test_source_path_cannot_escape_declared_root(name: str) -> None:
    """参数为越界路径；返回无；断言不读取声明根以外的路径，未拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_SOURCE_PATH_ESCAPE"):
        inputs.read_source(_ROOT, _ROOT.parent, name)


def test_sql_lexer_preserves_dollar_bodies_quotes_and_nested_comments() -> None:
    """参数无；返回无；断言美元体、转义引号与嵌套注释不被误切，失配抛断言。"""
    raw = b"-- ;\nDO $tag$ BEGIN PERFORM ';'; END $tag$;\nSELECT E'a\\\';b', 'c'';d', \"a;b\"; /* x /* ; */ x */\n"
    spans = inputs.sql_spans(raw)
    assert len(spans) == 3
    assert b"".join(raw[span.start:span.end] for span in spans) == raw
    with pytest.raises(ValueError, match="Q60_SELECTOR_START_NOT_UNIQUE"):
        inputs.between(b"a a z", b"a", b"z")
    with pytest.raises(ValueError, match="Q60_SELECTOR_END_MISSING"):
        inputs.between(b"a", b"a", b"z")


def test_multiple_parent_acl_targets_and_dynamic_policy_are_not_missed() -> None:
    """参数无；返回无；断言逗号目标与 DO 内旧父表策略全部被保守标记，失配抛断言。"""
    raw = (b"GRANT SELECT ON dayu_platform.new_table,dayu_platform.organizations,dayu_platform.users TO owner;"
           b"DO $body$ BEGIN EXECUTE 'CREATE POLICY p ON dayu_platform.job_runs USING (true)'; END $body$;"
           b"GRANT EXECUTE ON FUNCTION dayu_platform.f(dayu_platform.users) TO owner;")
    rows = inputs._sql_inventory(raw, frozenset(("organizations", "users", "job_runs")))
    first, second, third = rows
    assert isinstance(first, dict) and isinstance(second, dict) and isinstance(third, dict)
    assert first["old_parent_acl_policy_targets"] == ["organizations", "users"]
    assert second["old_parent_acl_policy_targets"] == ["job_runs"]
    assert third["old_parent_acl_policy_targets"] == []


@pytest.mark.parametrize("raw", [b"DO $x$ missing", b"/* open", b"SELECT 'open", b'SELECT "open'])
def test_sql_lexer_fails_closed_on_unclosed_regions(raw: bytes) -> None:
    """参数为不闭合 SQL；返回无；断言不能产出部分成功选择器，未拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_SQL_UNCLOSED_"):
        inputs.sql_spans(raw)


@pytest.mark.parametrize("field", [inputs.NativeField("id;DROP", "uuid", False), inputs.NativeField("id", "uuid;DROP", False)])
def test_native_encoder_rejects_identifier_or_type_injection(field: inputs.NativeField) -> None:
    """参数为注入字段；返回无；断言生成器不生成非法 SQL，未拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_NATIVE_FIELD_INVALID"):
        inputs.native_definition("rows", (field,), "dayu_platform", "_encoder")


def test_native_encoder_retains_literal_dollar_suffix_and_original_permissions() -> None:
    """参数无；返回无；断言原模板不触发替换串后缀注入且不带旧表扩权，失配抛断言。"""
    raw = inputs.native_definition("rows", (inputs.NativeField("id", "uuid", False),), "dayu_platform", "_encoder")
    assert raw.count(b"CREATE FUNCTION ") == 1
    assert b"SECURITY INVOKER" in raw and b"$pre_e$;" in raw
    assert raw.endswith(b"REVOKE ALL ON FUNCTION dayu_shadow_execution._encoder(dayu_platform.rows) FROM PUBLIC;\n")
    assert b"GRANT " not in raw and b"CREATE OR REPLACE" not in raw


def test_manifest_is_canonical_utf8_without_silent_reformatting(manifest: dict[str, JsonValue]) -> None:
    """参数为实源清单；返回无；断言生成完全相同字节而非仅 JSON 语义相等，失配抛断言。"""
    assert inputs.render_manifest(manifest).encode() == _MANIFEST.read_bytes()
    assert json.loads(_MANIFEST.read_bytes())["installable"] is False
