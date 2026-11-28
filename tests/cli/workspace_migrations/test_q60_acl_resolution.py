"""Q60 ACL 纯静态证明：全语法覆盖不等于角色/对象先存在，不容许按计数伪清零。"""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_acl_resolution as acl
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[3]
_PROOF = _ROOT / "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json"
_PROOF_SHA = "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"


@pytest.fixture(scope="module")
def resolution() -> dict[str, JsonValue]:
    """参数无；返回真实固定来源重算结果；来源漂移抛异常，数据库/夹具导入抛断言。"""
    before = set(sys.modules)
    result = acl.build_resolution(_ROOT, _ROOT.parent)
    assert not any(name.startswith(("tests.integration.", "psycopg", "sqlalchemy")) for name in set(sys.modules) - before)
    return result


def test_real_2062_statements_parse_but_only_proven_entries_resolve(resolution: dict[str, JsonValue]) -> None:
    """参数为真实证明；返回无；解析漏项、伪归零或实际计数不符抛断言。"""
    entries = order.rows(resolution, "entries")
    assert len(entries) == 2062
    assert all(isinstance(entry["parsed"], dict) for entry in entries)
    assert sum(entry["resolved_acl"] is True for entry in entries) == 2037
    assert sum(entry["resolved_acl"] is False for entry in entries) == 25
    assert resolution["before"] == {"unresolved": 3578, "static_order_proven": 3310,
        "issues": {"acl": 2062, "asset_order": 1553, "body_dependencies": 772, "catalog": 794,
                   "extension": 4, "generated": 13, "replacement": 13, "unparsed": 45}}
    assert resolution["after"] == {"unresolved": 1541, "static_order_proven": 5347,
        "issues": {"acl": 25, "asset_order": 1084, "body_dependencies": 772, "catalog": 794,
                   "extension": 4, "generated": 13, "replacement": 13, "unparsed": 45}}
    assert resolution["database_access"] is resolution["sql_executed"] is resolution["installable"] is False


def test_original_v1_and_proof_are_independently_pinned(resolution: dict[str, JsonValue]) -> None:
    """参数为证明；返回无；原产物或证明身份漂移抛断言或校验异常。"""
    assert sha256((_ROOT / acl._BASE).read_bytes()).hexdigest() == acl._BASE_SHA
    raw = _PROOF.read_bytes()
    assert sha256(raw).hexdigest() == _PROOF_SHA
    acl.validate_resolution(raw, resolution)


def test_each_resolved_entry_has_roles_objects_and_semantic_hash(resolution: dict[str, JsonValue]) -> None:
    """参数为证明；返回无；任何清除 acl 的条目缺三重证据时抛断言。"""
    for entry in order.rows(resolution, "entries"):
        assert isinstance(entry["sql_text"], str)
        assert sha256(entry["sql_text"].encode()).hexdigest() == entry["original_acl_source_sha256"]
        parsed = entry["parsed"]
        assert isinstance(parsed, dict)
        assert acl._digest(parsed) == entry["parsed_sha256"]
        unsigned = {key: value for key, value in entry.items() if key != "proof_sha256"}
        assert acl._digest(unsigned) == entry["proof_sha256"]
        if entry["resolved_acl"] is True:
            assert entry["missing"] == []
            assert all(row["verified"] is True for row in order.rows(entry, "role_proofs"))
            assert all(row["verified"] is True for row in order.rows(entry, "object_proofs"))


def test_concrete_late_schema_and_absent_functions_cannot_be_relabelled(resolution: dict[str, JsonValue]) -> None:
    """参数为真实证明；返回无；把能解析但前驱缺失/晚于当前步的条目归零时抛断言。"""
    entries = {order.text_value(entry["id"]): entry for entry in order.rows(resolution, "entries")}
    schema_grant = entries["a028:s0002"]
    assert schema_grant["resolved_acl"] is False and schema_grant["missing"] == ["CREATOR_NOT_EARLIER"]
    assert any(row["object"] == "schema:dayu_shadow_execution" and row["later_candidates"] == ["a017:s0001"]
               for row in order.rows(schema_grant, "object_proofs"))
    absent = entries["a010:s0015"]
    assert absent["resolved_acl"] is False and absent["missing"] == ["OBJECT_CREATOR_MISSING"]
    assert all(row["creator_steps"] == [] for row in order.rows(absent, "object_proofs"))


@pytest.mark.parametrize("field", ["parsed", "resolved_acl", "role_proofs", "object_proofs", "sql_text", "source_order_sha256"])
def test_tampered_semantics_authority_or_relabel_fails(resolution: dict[str, JsonValue], field: str) -> None:
    """参数为真实证明和篡改字段；返回无；伪造数据未被拒绝时抛断言。"""
    changed = deepcopy(resolution)
    entry = order.rows(changed, "entries")[0]
    entry[field] = "forged"
    with pytest.raises(ValueError, match="^Q60_ACL_RESOLUTION_DRIFT$"):
        acl.validate_resolution(order.render_order(changed).encode(), resolution)


@pytest.mark.parametrize("sql", [
    b"  GRANT SELECT(a,b),UPDATE(c) ON TABLE dayu_platform.t TO one,two WITH GRANT OPTION;",
    b'-- P1:3000 accepted_proof_column_acl target\nGRANT SELECT ("a","b") ON TABLE "dayu_platform"."t" TO one;',
    b"REVOKE GRANT OPTION FOR EXECUTE ON FUNCTION dayu_platform.f(uuid,numeric(38,0)),dayu_platform.g() FROM one RESTRICT;",
    b"REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA private_schema FROM PUBLIC,one;",
    b"REVOKE ALL ON TYPE private_schema.x,private_schema.y FROM PUBLIC;",
])
def test_explicit_grammar_variants_and_options_are_consumed(sql: bytes) -> None:
    """参数为真实语法形状；返回无；权限、角色、对象或 grant option 丢失抛断言。"""
    parsed = acl.parse_dcl(sql)
    assert parsed.roles and parsed.targets and parsed.privileges
    assert acl.parse_dcl(sql) == parsed
    if b"WITH GRANT OPTION" in sql:
        assert parsed.grant_option is True and parsed.privileges == (("select", ("a", "b")), ("update", ("c",)))
    if b"GRANT OPTION FOR" in sql:
        assert parsed.grant_option_only is True and parsed.behavior == "restrict"
        assert parsed.targets == ("dayu_platform.f(pg_catalog.uuid,pg_catalog.numeric)", "dayu_platform.g()")


@pytest.mark.parametrize("sql", [
    b"GRANT one TO two;", b"GRANT SELECT ON dayu_platform.t TO one; DROP TABLE x;",
    b"GRANT SELECT ON dayu_platform.t TO one GRANTED BY unproven;",
    b"-- P1:1 base_acl_grant target\nREVOKE ALL ON TABLE dayu_platform.t FROM one;",
    b"GRANT DELETE(a) ON TABLE dayu_platform.t TO one;",
    b"GRANT EXECUTE ON FUNCTION dayu_platform.f(uuid TO one;",
])
def test_unsupported_or_misleading_grammar_is_not_partially_accepted(sql: bytes) -> None:
    """参数为坏/未支持语法；返回无；部分解析或相信假注释时抛断言。"""
    with pytest.raises(ValueError, match="GRAMMAR_UNSUPPORTED"):
        acl.parse_dcl(sql)


def test_byte_order_uses_offsets_not_names() -> None:
    """参数无；返回无；用编号而非原偏移排序，或把逆序当证明时抛断言。"""
    first: dict[str, JsonValue] = {"id": "z99", "selector": [0, 10], "sha256": "first"}
    second: dict[str, JsonValue] = {"id": "a01", "selector": [10, 20], "sha256": "second"}
    proved = acl._byte_order([second, first], {"z99": 0, "a01": 1})
    assert proved["verified"] is True and proved["ordered_steps"] == ["z99", "a01"]
    assert acl._byte_order([first, second], {"z99": 1, "a01": 0})["verified"] is False


def test_missing_and_late_creators_fail_independently() -> None:
    """参数无；返回无；缺角色、缺对象或对象晚于授权未保留拒绝原因时抛断言。"""
    raw = b"GRANT SELECT ON TABLE dayu_platform.t TO reader;"
    step: dict[str, JsonValue] = {"id": "grant", "source": "asset.sql", "selector": [0, len(raw)],
                                "sha256": sha256(raw).hexdigest()}
    byte_order: dict[str, JsonValue] = {"verified": True, "source_order_sha256": "proof"}
    result = acl._resolve_entry(step, raw, {"grant": 0}, {}, {}, byte_order)
    assert result["resolved_acl"] is False and result["missing"] == ["OBJECT_CREATOR_MISSING", "ROLE_CREATOR_MISSING"]
    roles: dict[str, dict[str, JsonValue]] = {"reader": {"creator_step": "role"}}
    result = acl._resolve_entry(step, raw, {"role": 0, "grant": 1, "table": 2},
                                {"table:dayu_platform.t": ["table"]}, roles, byte_order)
    assert result["resolved_acl"] is False and result["missing"] == ["CREATOR_NOT_EARLIER"]


def test_authority_byte_drift_is_not_adopted(tmp_path: Path) -> None:
    """参数为临时根；返回无；角色原协议字节改变未拒绝时抛断言，不改任何原件。"""
    for path, _, _ in acl._AUTHORITY_PINS:
        destination = tmp_path / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((_ROOT / path).read_bytes())
    altered = tmp_path / acl._FOUNDATION
    original = altered.read_bytes()
    altered.write_bytes(bytes((original[0] ^ 1,)) + original[1:])
    with pytest.raises(ValueError, match="Q60_ACL_AUTHORITY_SOURCE_DRIFT"):
        acl._authorities(tmp_path)
