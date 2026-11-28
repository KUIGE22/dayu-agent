"""Q60 原文包的离线覆盖、完整字节、双核和漂移拒绝；不启动数据库。"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import replace
from graphlib import TopologicalSorter
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.q60_formal.bundle import BundleManifest, ByteRange, Disposition
from utils import q60_bundle_build as builder
from utils.check_q60_install_order import rows, text_value
from utils.q60_pg16_ast import array, record


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；返回禁止网络的测试上下文；任何连接尝试抛 AssertionError。"""
    with patch("socket.socket", side_effect=AssertionError("S1 只能离线")), patch(
        "socket.create_connection", side_effect=AssertionError("S1 只能离线")
    ):
        yield


@pytest.fixture(scope="module")
def manifest() -> BundleManifest:
    """参数无；返回真实固定资产完整候选包；任何来源漂移抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("S1 只能离线")):
        return builder.build_bundle()


def test_exact_member_unit_action_coverage_and_repeatability(manifest: BundleManifest) -> None:
    """参数为真实包；逐 ID 核对旧图、原子组、三十九动作和独立双核，返回无；遗漏抛断言。"""
    graph = record(json.loads((builder.ROOT / builder.GRAPH).read_bytes()))
    expected = {text_value(unit["id"]): tuple(text_value(name) for name in array(unit["members"]))
                for unit in rows(graph, "execution_units")}
    actual = {unit.unit_id: tuple(member.member_id for member in unit.members) for unit in manifest.unit_map}
    assert actual == expected
    assert len(actual) == 6898
    mappings = {member.member_id: member for unit in manifest.unit_map for member in unit.members}
    assert len(mappings) == 6900
    assert len(manifest.assets) == 138
    assert not manifest.installable and not manifest.live_acl_verified
    generated = [mappings[f"generated:{index:02}"] for index in range(13)]
    assert all(item.action_ordinals == (1, 2, 3) for item in generated)
    assert sum(len(item.action_ordinals) for item in generated) == 39
    assert len({mappings[name].block_id for name in ("a000:s1413", "a000:s1686", "a000:s1766")}) == 1
    assert manifest.to_bytes() == builder.build_bundle().to_bytes()
    assert builder.summary(manifest)["manifest_sha256"] == sha256(manifest.to_bytes()).hexdigest()


def test_entire_source_ranges_and_excluded_F0_are_accounted(manifest: BundleManifest) -> None:
    """参数为真实包；每个来源从零到 EOF 无洞无重叠逐段回算 SHA，返回无；覆盖或排除错误抛断言。"""
    grouped: dict[str, list[ByteRange]] = defaultdict(list)
    for item in manifest.coverage:
        grouped[item.selector.source].append(item.selector)
        assert item.reason
    for asset in manifest.assets:
        raw = builder.read_source(builder.ROOT, builder.ROOT.parent, asset.path)
        assert len(raw) == asset.size and sha256(raw).hexdigest() == asset.sha256
        cursor = 0
        for span in grouped[asset.path]:
            assert span.start == cursor
            assert sha256(raw[span.start:span.end]).hexdigest() == span.sha256
            cursor = span.end
        assert cursor == len(raw)
    f0 = [item for item in manifest.coverage if "a015:p2443" in item.members]
    assert len(f0) == 1 and f0[0].disposition == Disposition.BASELINE
    assert "a015:p2443" not in {member.member_id for unit in manifest.unit_map for member in unit.members}
    assert any("exclude_role_use_real_f0" in item.reason for item in manifest.coverage)
    assert any("exclude_existing_f0_object" in item.reason for item in manifest.coverage)
    assert len(manifest.boundaries.inactive_assets) == 252 - 138


def test_all_block_bytes_candidates_and_edges_are_recomputable(manifest: BundleManifest) -> None:
    """参数为真实包；核块原文顺序/摘要、候选来源和全部历史边商图，返回无；改写或丢边抛断言。"""
    mappings = {member.member_id: member for unit in manifest.unit_map for member in unit.members}
    blocks = {block.block_id: block for block in manifest.blocks}
    graph = record(json.loads((builder.ROOT / builder.GRAPH).read_bytes()))
    assert {(edge.consumer, edge.provider) for edge in manifest.edges} == {
        (text_value(step["id"]), text_value(parent)) for step in rows(graph, "steps") for parent in array(step["requires"])
    }
    dependencies: dict[str, set[str]] = {identity: set() for identity in blocks}
    for edge in manifest.edges:
        assert edge.consumer_block == mappings[edge.consumer].block_id
        assert edge.provider_block == mappings[edge.provider].block_id
        assert edge.internal == (edge.consumer_block == edge.provider_block)
        if not edge.internal:
            dependencies[edge.consumer_block].add(edge.provider_block)
    assert len(tuple(TopologicalSorter(dependencies).static_order())) == len(blocks)
    for block in manifest.blocks:
        assert block.candidates and block.blockers
        assert block.sql_sha256 == sha256(block.sql.encode()).hexdigest()
        source_bytes: list[bytes] = []
        for member_id in block.selector_groups:
            member = mappings[member_id]
            if member_id in block.excluded_members:
                continue
            selector = member.selector
            if selector and not selector.source.startswith("derived:"):
                raw = builder.read_source(builder.ROOT, builder.ROOT.parent, selector.source)
                source_bytes.append(raw[selector.start:selector.end])
        if not block.block_id.startswith("generated:"):
            assert b"".join(source_bytes) == block.sql.encode()
        for candidate in block.candidates:
            assert candidate.kind and candidate.identity
            assert set(candidate.declaration_members + candidate.owner_sources + candidate.acl_sources) <= mappings.keys()


def test_conservative_versions_extensions_controls_and_unresolved_counts(manifest: BundleManifest) -> None:
    """参数为真实包；核保守 A、外部扩展及 DO 差集均明确阻断，返回无；错误放行抛断言。"""
    mappings = {member.member_id: member for unit in manifest.unit_map for member in unit.members}
    assert mappings["a000:s1860"].disposition == Disposition.EXECUTE
    assert mappings["a025:s0001"].disposition == Disposition.UNSELECTED
    assert mappings["a000:s1436"].disposition == Disposition.BLOCKED
    assert mappings["a006:s0007"].disposition == Disposition.BLOCKED
    assert all(mappings[name].disposition == Disposition.BLOCKED for name in
               ("a083:s0012", "a086:s0033", "a097:s0031", "a113:s0031"))
    extensions = [row for row in manifest.boundaries.external if row["category"] == "deployment_extension"]
    assert {text_value(row["identity"]) for row in extensions} == {"extension:btree_gist", "extension:uuid-ossp"}
    for identity in ("a015:p0002", "a100:s0003"):
        member = mappings[identity]
        assert member.disposition == Disposition.BLOCKED and member.action_ordinals == ()
        assert next(block for block in manifest.blocks if block.block_id == member.block_id).sql == ""
    controls = {text_value(row["id"]): row for row in manifest.boundaries.controls}
    assert controls["a102:s0008"]["exact_allowed_catalog_delta"] is None
    assert "static_difference_recipe" in controls["a102:s0008"]
    assert controls["a114:s0018"]["status"] == "blocking_unresolved"
    codes = Counter(item.code for item in manifest.blockers)
    assert codes["COUNT_DEFINITION_UNRESOLVED"] == 1
    assert codes["CONTROL_EXACT_DELTA_UNSEALED"] == len(controls)
    assert codes["EXTERNAL_OR_DYNAMIC_BOUNDARY_UNSEALED"] == len(manifest.boundaries.external)
    assert manifest.boundaries.generated["independent_generations_equal"] is True


@pytest.mark.parametrize("start,end,digest", ((True, 1, "a" * 64), (0, False, "a" * 64),
    (-1, 2, "a" * 64), (2, 2, "a" * 64), (0, 1, "bad"), (0, 1, "A" * 64)))
def test_bad_byte_range_rejected(start: int, end: int, digest: str) -> None:
    """参数为坏半开区间；构造必须抛 ValueError，返回无；漏拒绝抛断言。"""
    with pytest.raises(ValueError, match="RANGE_INVALID"):
        ByteRange("x", start, end, digest)


@pytest.mark.parametrize("fault", ("permission", "acl", "duplicate-block", "duplicate-unit", "duplicate-member", "missing-block", "sql", "groups"))
def test_manifest_mutation_rejected(manifest: BundleManifest, fault: str) -> None:
    """参数为真实包和单层变异；发布序列化拒绝许可、字节及归属漂移，返回无；漏拒绝抛断言。"""
    mutated = manifest
    if fault == "permission":
        mutated = replace(manifest, installable=True)
    elif fault == "acl":
        mutated = replace(manifest, live_acl_verified=True)
    elif fault == "duplicate-block":
        mutated = replace(manifest, blocks=manifest.blocks + manifest.blocks[:1])
    elif fault == "duplicate-unit":
        mutated = replace(manifest, unit_map=manifest.unit_map + manifest.unit_map[:1])
    elif fault == "duplicate-member":
        unit = manifest.unit_map[0]
        mutated = replace(manifest, unit_map=(replace(unit, members=unit.members + unit.members),) + manifest.unit_map[1:])
    elif fault == "missing-block":
        mutated = replace(manifest, blocks=manifest.blocks[1:])
    elif fault == "sql":
        mutated = replace(manifest, blocks=(replace(manifest.blocks[0], sql="changed"),) + manifest.blocks[1:])
    elif fault == "groups":
        mutated = replace(manifest, blocks=(replace(manifest.blocks[0], selector_groups=()),) + manifest.blocks[1:])
    with pytest.raises(ValueError, match="Q60_BUNDLE_"):
        mutated.to_bytes()


@pytest.mark.parametrize("raw", (b'{"a":1,"a":2}', b'{"a":1,"\\u0061":2}', b'[]', b'\xff'))
def test_invalid_document_rejected(raw: bytes) -> None:
    """参数为坏来源 JSON；拒绝重复键、坏根及编码，返回无；漏拒绝抛断言。"""
    with pytest.raises((ValueError, UnicodeDecodeError)):
        builder._document(raw)


@pytest.mark.parametrize("fault", ("asset-size", "asset-sha", "selector-sha", "selector-bool", "selector-outside", "selector-count"))
def test_source_pin_and_selector_drift_rejected(tmp_path: Path, fault: str) -> None:
    """参数为隔离文件和单层变异；严格拒绝文件/片段身份漂移，返回无；漏拒绝抛断言。"""
    raw = "-- 雪\nSELECT 1;".encode()
    (tmp_path / "x.sql").write_bytes(raw)
    reference: dict[str, JsonValue] = {"source": "x.sql", "asset_bytes": len(raw),
        "asset_sha256": sha256(raw).hexdigest(), "selector": [0, len(raw)], "sha256": sha256(raw).hexdigest()}
    if fault == "asset-size":
        reference["asset_bytes"] = len(raw) + 1
    elif fault == "asset-sha":
        reference["asset_sha256"] = "0" * 64
    elif fault == "selector-sha":
        reference["sha256"] = "0" * 64
    elif fault == "selector-bool":
        reference["selector"] = [False, len(raw)]
    elif fault == "selector-outside":
        reference["selector"] = [0, len(raw) + 1]
    elif fault == "selector-count":
        reference["selector"] = [0]
    with pytest.raises(ValueError, match="Q60_BUNDLE_"):
        builder._selection(reference, {}, tmp_path)


def test_input_drift_and_generated_dual_mismatch_rejected(tmp_path: Path) -> None:
    """参数为隔离根；拒绝旧图变更及生成双核不等，返回无；漏拒绝抛断言。"""
    for path in (builder.GRAPH, builder.POLICY):
        destination = tmp_path / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((builder.ROOT / path).read_bytes() + b" ")
    with pytest.raises(ValueError, match="COVERAGE_INPUT_DRIFT"):
        builder.build_bundle(tmp_path)
    with patch.object(builder.generated, "load_generated_units", side_effect=[{"generated:00": (b"a",)}, {}]):
        with pytest.raises(ValueError, match="GENERATED_DUAL_MISMATCH"):
            builder.build_bundle()


def test_nested_comments_are_not_mistaken_for_executable_gaps() -> None:
    """参数无；嵌套注释可排除而真实未选 SQL 保持阻断，返回无；误分类抛断言。"""
    blockers: list[builder.Blocker] = []
    raw = b"/* outer /* nested */ outer */\n"
    assert builder._gap("x.sql", raw, 0, len(raw), blockers).disposition == Disposition.EXCLUDED
    raw = b"SELECT '/* still SQL */';"
    assert builder._gap("x.sql", raw, 0, len(raw), blockers).disposition == Disposition.BLOCKED
    assert len(blockers) == 1
