"""provider v2纯来源测试：252资产、20函数、精确补集和固定O31前像；禁网禁PG。"""

from collections import Counter
from collections.abc import Iterator
from functools import partial
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_provider_inputs_v2 as provider
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[3]
_READ_BYTES = Path.read_bytes
_NEW_HASHES = {
    "c14": "0fe36d7626181103fd86205c98b624a62ad6007baeb994388e94115c6b9e963d",
    "o14": "4fce0d8cdc4765986f9704a1658cb299c0a5386e1119366422a7f2b156c105c1",
    "c15": "878f7be724a639289f6ce9146ac02639243169f6ef7644178f7429bf6cf9535f",
    "o15": "574ab11f9d8793799148cf7d3aba9a7d8f7ec4801c92b855e33d792cd1beb09c",
    "c16": "4ef33c247c47e4b3ce960757b686069e68feec0767db2ae684d29369753bdade",
    "o16": "ae5caded9d97d87fd089a95970ed9b59e98f2072119ac39ad2d00cc365e3b6ac",
    "c17": "0cf5745f57b6790154d12cbb6969d2c329a88886d046d373f057aad3af237521",
    "o17": "1efeb68a7c70ea8a19720839ac3485a7ed1a573bb161500b406108cf314c2f86",
    "c19": "42b4cb06272aede90028d52de4b8f89967097409d511fd91d30389aa82a05596",
    "o19": "8658be88f195bc802cae4941afa717b4d64dc9d95779e50043b3924d9727d9ef",
    "c20": "beb8e9f8ff9dc2a21c096fa87d91011ad85397171388d70f1ae9938f87430756",
    "o20": "8bc871b0a1bd55d5ea6744620e07730ed7b419f0bafc81e19c463372e9fc3c7c",
}


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；禁止网络和数据库连接并产出无值；连接尝试抛AssertionError。"""
    with patch("socket.socket", side_effect=AssertionError("provider清单禁止网络/PG")), patch(
        "socket.create_connection", side_effect=AssertionError("provider清单禁止网络/PG")
    ):
        yield


@pytest.fixture(scope="module")
def manifest() -> dict[str, JsonValue]:
    """参数无；返回独立固定源重放清单；来源/数量/签名漂移抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("provider清单禁止网络/PG")), patch(
        "socket.create_connection", side_effect=AssertionError("provider清单禁止网络/PG")
    ):
        return provider.build_provider_input_v2(_ROOT)


def _selected(reference: dict[str, JsonValue]) -> bytes:
    """参数为原始来源引用；返回回读并独立核摘要的原字节；类型或摘要错误抛断言。"""
    raw = read_source(_ROOT, _ROOT.parent, provider._text(reference["source"]))
    assert len(raw) == reference["asset_bytes"] and sha256(raw).hexdigest() == reference["asset_sha256"]
    start, end = pgast.array(reference["selector"])
    assert type(start) is int and type(end) is int
    selected = raw[start:end]
    assert sha256(selected).hexdigest() == reference["sha256"]
    return selected


def test_base_full_pin_and_every_original_asset_field_are_unchanged(manifest: dict[str, JsonValue]) -> None:
    """参数为新清单；逐字段保留旧252资产及其余原内容，返回无；丢字段/改旧资产抛断言。"""
    raw = (_ROOT / provider._BASE).read_bytes()
    assert len(raw) == 2097665 and sha256(raw).hexdigest() == "2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f"
    old = provider._document(raw)
    assert manifest["assets"] == old["assets"]
    assert manifest["asset_count"] == len(provider._rows(manifest, "assets")) == 252
    assert all(manifest[key] == value for key, value in old.items() if key != "format")
    for asset in provider._rows(manifest, "assets"):
        data = read_source(_ROOT, _ROOT.parent, provider._text(asset["path"]))
        assert provider._pin(data) == {"bytes": asset["bytes"], "sha256": asset["sha256"]}
    assert manifest["version"] == 2
    assert manifest["installable"] is manifest["sql_executed"] is manifest["database_access"] is False


def test_twenty_native_creates_pair_with_exact_owner_signatures_and_delivery(manifest: dict[str, JsonValue]) -> None:
    """参数为新清单；20对native CREATE/OWNER逐源匹配作者交付，返回无；签名或来源错配抛断言。"""
    supplied = pgast.record(manifest["provider_input"])
    assert supplied["function_count"] == supplied["owner_count"] == 20
    assert pgast.record(supplied["author_delivery"])["function_count"] == 20
    assert pgast.record(supplied["author_delivery"])["accepted_families"] == 0
    assert pgast.record(supplied["author_delivery"])["claim_is_runtime_authority"] is False
    signatures: set[str] = set()
    for index, function in enumerate(provider._rows(supplied, "all_functions"), 1):
        assert function["function_ordinal"] == index
        create, owner = pgast.record(function["create_operation"]), pgast.record(function["owner_operation"])
        create_bytes = _selected(pgast.record(function["source_ref"]))
        assert create_bytes == provider._text(function["original_sql"]).encode() == provider._text(create["original_sql"]).encode()
        assert provider.native_operation(create_bytes) == ("CreateFunctionStmt", function["signature"])
        assert provider.native_operation(_selected(pgast.record(owner["source_reference"]))) == ("AlterOwnerStmt", function["signature"])
        signatures.add(provider._text(function["signature"]))
        body = provider._body(pgast.record(pgast.parse_statement(create_bytes)["CreateFunctionStmt"]))
        assert sha256(body.encode()).hexdigest() == function["prosrc_sha256"]
        assert len(body.encode()) == function["prosrc_bytes"]
        assert function["runtime_binding_not_verified"] is True
    assert len(signatures) == 20


def test_old_selected_statement_hashes_and_whitespace_boundary_are_explicit(manifest: dict[str, JsonValue]) -> None:
    """参数为新清单；14CREATE/14OWNER按旧原SHA核验，仅2个LF边界差异不制造重复CREATE，返回无；误归补集抛断言。"""
    supplied = pgast.record(manifest["provider_input"])
    rows = provider._rows(supplied, "old_selected_operations")
    assert Counter(provider._text(row["native_node"]) for row in rows) == {"CreateFunctionStmt": 14, "AlterOwnerStmt": 14}
    altered_boundary = [row for row in rows if row["outer_whitespace_excluded_by_old_selector"] is True]
    assert len(altered_boundary) == 1 and altered_boundary[0]["id"] == "a008:s0035"
    row = altered_boundary[0]
    assert pgast.record(row["source_reference"])["selector"] == [62118, 117098]
    assert pgast.record(row["original_statement_source_reference"])["selector"] == [62116, 117098]
    assert _selected(pgast.record(row["original_statement_source_reference"])) == b"\n\n" + _selected(pgast.record(row["source_reference"]))
    for selected in rows:
        assert selected["old_statement_sha256_verified"] is True
        _selected(pgast.record(selected["source_reference"]))


@pytest.mark.parametrize("suffix,digest", tuple(_NEW_HASHES.items()))
def test_new_operations_are_the_exact_complement_and_keep_original_bytes(manifest: dict[str, JsonValue], suffix: str, digest: str) -> None:
    """参数为清单与独立补集ID/SHA；原CREATE/OWNER不重写且无旧已选项，返回无；源或ID漂移抛断言。"""
    supplied = pgast.record(manifest["provider_input"])
    rows = {provider._text(row["id"]): row for row in provider._rows(supplied, "new_operations")}
    assert set(rows) == {"provider-input-v2:" + key for key in _NEW_HASHES}
    assert list(rows) == pgast.array(manifest["new_selection"])
    row = rows["provider-input-v2:" + suffix]
    selected = _selected(pgast.record(row["source_reference"]))
    assert sha256(selected).hexdigest() == digest and selected == provider._text(row["original_sql"]).encode()
    assert row["object"] == "function:" + provider._text(row["signature"]) and row["object_type"] == "function"
    assert row["native_node"] == ("CreateFunctionStmt" if suffix.startswith("c") else "AlterOwnerStmt")
    assert row["already_selected_in_old_policy"] is False and row["runtime_validation_status"] == "not_run"
    assert supplied["new_create_count"] == supplied["new_owner_count"] == 6


def test_pending_original_body_matches_fixed_o31_assertion_and_literal_span(manifest: dict[str, JsonValue]) -> None:
    """参数为新清单；独立核原6156字节正文及O31完整文件/原断言/字面量区间，返回无；仅文本同名冒证抛断言。"""
    supplied = pgast.record(manifest["provider_input"])
    pin = pgast.record(supplied["pending_preimage_pin"])
    assert pin["provider_body_sha256"] == pin["pin_literal"] == "dfd2a922ce5276287c42a2489fbd1cdc770db4fe947209a9e6bdbe288bb39a7a"
    assert _selected(pgast.record(pin["pin_literal_source_ref"])) == provider._text(pin["pin_literal"]).encode()
    reference = pgast.record(pin["assertion_source_ref"])
    assert reference["asset_bytes"] == 27766 and reference["asset_sha256"] == "a69bf6561765528b48ffab509b2e615cdacd73838256dd95d0ee03bc32cb8844"
    sql = _selected(reference)
    assert sha256(sql).hexdigest() == "28b77573367580cdde2e4d7a0abedd90aeb02ada0b93092113c3254713d44b70"
    assert b"p.proname::text=x.proc" in sql and b"sha256(convert_to(p.prosrc,'UTF8'))" in sql
    functions = provider._rows(supplied, "all_functions")
    assert functions[13]["prosrc_bytes"] == 6156 and functions[13]["prosrc_sha256"] == pin["pin_literal"]
    assert pin["runtime_verification_status"] == "not_run"


def _mutated_read(path: Path, *, relative: str) -> bytes:
    """参数为读取路径及单一变异目标；返回仅内存翻转一字节的原件；读失败抛OSError，不写文件。"""
    raw = _READ_BYTES(path)
    return bytes((raw[0] ^ 1,)) + raw[1:] if path.as_posix().endswith(relative.removeprefix("../")) else raw


@pytest.mark.parametrize("relative", tuple(provider._PINS))
def test_all_independent_fixed_inputs_reject_single_byte_drift(relative: str) -> None:
    """参数为旧manifest/policy/作者/O31/parser来源；任一单字节漂移拒绝而非收养，返回无；漏pin抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_mutated_read, relative=relative)):
        with pytest.raises(ValueError, match="Q60_PROVIDER_INPUT_PIN_DRIFT"):
            provider.build_provider_input_v2(_ROOT)


@pytest.mark.parametrize("relative", (provider._PROVIDER, "../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql"))
def test_provider_and_other_original_asset_drift_are_rejected(relative: str) -> None:
    """参数为provider或另一原资产；完整252资产校验不能只核目标provider，返回无；漏验抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_mutated_read, relative=relative.removeprefix("../"))):
        with pytest.raises(ValueError, match="Q60_PROVIDER_ASSET_PIN_DRIFT"):
            provider.build_provider_input_v2(_ROOT)


@pytest.mark.parametrize("sql", (b"SELECT 1;", b"ALTER FUNCTION dayu_platform.f(uuid) OWNER TO postgres;", b"CREATE OR REPLACE FUNCTION dayu_platform.f(uuid) RETURNS text LANGUAGE sql AS $$SELECT ''$$;"))
def test_non_original_owner_or_replacement_operations_are_rejected(sql: bytes) -> None:
    """参数为非目标/换owner/替换语句；原生节点检查必须拒绝，返回无；擅扩操作类型抛断言。"""
    with pytest.raises(ValueError, match="Q60_PROVIDER_(NATIVE_OPERATION_UNSUPPORTED|OWNER_MISMATCH|REPLACEMENT_FORBIDDEN)"):
        provider.native_operation(sql)


def test_partial_old_statement_is_not_accepted_even_with_consistent_new_selector_hash() -> None:
    """参数无；不能把有效原件内部任意子串当旧完整CREATE，返回无；容许非空白截断抛断言。"""
    raw = read_source(_ROOT, _ROOT.parent, provider._PROVIDER)
    old: dict[str, JsonValue] = {"id": "a008:s0035", "object_type": "function", "object": "function:dayu_platform.guard_model_cost_set_relations_v1()",
        "source_reference": provider._reference(provider._PROVIDER, raw, 62119, 117098)}
    with pytest.raises(ValueError, match="Q60_PROVIDER_OLD_SELECTION_NOT_WHOLE_STATEMENT"):
        provider._old_selections(raw, [old])


def test_o31_name_and_hash_association_and_json_duplicate_keys_fail_closed(manifest: dict[str, JsonValue]) -> None:
    """参数为清单；O31原pin关联名被改或JSON重复键均拒绝，返回无；仅全局find摘要抛断言。"""
    o31 = _READ_BYTES(_ROOT / provider._O31)
    changed = o31.replace(b"('provider_bill_pending_preimage_v1','dfd2a922", b"('different_provider_preimage_v1','dfd2a922")
    with pytest.raises(ValueError, match="Q60_PROVIDER_O31_PIN_GUARD_MISMATCH"):
        provider._pending_pin(changed, pgast.array(pgast.record(manifest["provider_input"])["all_functions"]))
    with pytest.raises(ValueError, match="Q60_PROVIDER_DUPLICATE_KEY"):
        provider._document(b'{"function_count":20,"function_count":0}')


def test_new_json_and_default_cli_replay_without_writes(manifest: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为清单与stdout捕获器；新JSON原字节重放且CLI不写入，返回无；漂移/伪运行抛断言。"""
    raw = (_ROOT / provider._OUTPUT).read_bytes()
    assert raw == provider.render_provider_input_v2(manifest).encode()
    assert (len(raw), sha256(raw).hexdigest()) == (2575393, "592621e7747ea645caf534667ebaf825e4d59e7550d11b02b47250ed9f02a240")
    with patch.object(Path, "write_bytes", side_effect=AssertionError("纯CLI禁止写文件")), patch.object(Path, "write_text", side_effect=AssertionError("纯CLI禁止写文件")):
        assert provider.main([]) == 0
    result = provider._document(capsys.readouterr().out.encode())
    assert result == {"function_count": 20, "owner_count": 20, "old_create_count": 14, "old_owner_count": 14,
                      "new_create_count": 6, "new_owner_count": 6, "runtime_validation_status": "not_run"}
