"""纯只读验证跨迁移缺口完整保留，sealed 视图的真实后置创建步不被伪装成不存在。"""

from pathlib import Path

import pytest

from utils import check_q60_cross_migration as cross
from utils import check_q60_install_order as order


def test_fixed_manifest_keeps_all_twenty_five_acl_gaps() -> None:
    """参数无；返回无；固定清单、缺口数或非自封闭声明不一致抛断言。"""
    result = cross.validate_manifest((cross.ROOT / cross.MANIFEST).read_bytes(), cross.ROOT)
    assert result["unresolved_acl"] == 25 and result["unresolved_removed"] == 0
    assert result["self_contained"] is result["installable"] is result["live_acl_verified"] is False
    entries = order.rows(result, "entries")
    assert len({order.text_value(entry["id"]) for entry in entries}) == 25
    assert all(entry["unresolved_retained"] is True for entry in entries)
    for entry in entries:
        for target in order.rows(entry, "targets"):
            assert target["validation_status"] == "not_run"
            assert target["presence_is_authority_proof"] is False


def test_sealed_views_have_six_later_creators_not_external_tables() -> None:
    """参数无；返回无；六视图真实创建链或保留缺口决策错误抛断言。"""
    result = cross.build_manifest(cross.ROOT)
    entries = {entry["id"]: entry for entry in order.rows(result, "entries")}
    for identifier in ("a151:s0008", "a151:s0012"):
        targets = order.rows(entries[identifier], "targets")
        assert len(targets) == 6
        for index, target in enumerate(targets, start=1):
            assert target["decision"] == "requires_graph_revision"
            assert target["candidate_steps"] == [f"a152:s{index:04}"]
            identities = target["candidate_objects"]
            assert isinstance(identities, list) and len(identities) == 1
            assert order.text_value(identities[0]).startswith("view:dayu_platform.sealed_")


def test_excluded_provider_creators_have_exact_pinned_source_not_a_claimed_installer() -> None:
    """参数无；返回无；六个排除 CREATE 的来源不精确或误宣称正式安装 authority 时抛断言。"""
    result = cross.build_manifest(cross.ROOT)
    entries = [entry for entry in order.rows(result, "entries") if order.text_value(entry["id"]).startswith("a010:")]
    assert len(entries) == 6
    for entry in entries:
        target = order.rows(entry, "targets")[0]
        candidate = target["excluded_source_creator"]
        assert isinstance(candidate, dict)
        assert candidate["asset_bytes"] == 139767
        assert candidate["asset_sha256"] == "7ea697e68bf0316097ea0bd81d6ae13f310878233cee766a03289a7091e3f427"
        assert candidate["installation_authorized"] is False
        assert target["external_installer_authority"] is None
        assert target["decision"] == "external_migration_required"


def test_unmodeled_control_creators_are_not_misreported_as_external_migrations() -> None:
    """参数无；返回无；未建模 DO 或 extension 创建者被误报成已证实外部迁移时抛断言。"""
    entries = {entry["id"]: entry for entry in order.rows(cross.build_manifest(cross.ROOT), "entries")}
    for identity in ("a042:s0003", "a108:s0003", "a132:s0004"):
        targets = order.rows(entries[identity], "targets")
        assert len(targets) == 1 and targets[0]["decision"] == "creator_evidence_required"


@pytest.mark.parametrize("field", ["installable", "self_contained", "unresolved_removed", "entries"])
def test_manifest_decision_or_coverage_mutation_is_rejected(field: str) -> None:
    """参数为变异字段；返回无；任何清零、许可或漏项未被拒绝抛断言。"""
    result = cross.build_manifest(cross.ROOT)
    result[field] = [] if field == "entries" else 1 if field == "unresolved_removed" else True
    with pytest.raises(ValueError, match="Q60_CROSS_MIGRATION_MANIFEST_DRIFT"):
        cross.validate_manifest(order.render_order(result).encode(), cross.ROOT)


def test_pinned_input_one_byte_drift_is_rejected(tmp_path: Path) -> None:
    """参数为临时目录；返回无；固定 ACL 输入任一字节漂移未拒绝抛断言，不触碰仓库原件。"""
    relative = "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json"
    destination = tmp_path / relative
    destination.parent.mkdir(parents=True)
    destination.write_bytes((cross.ROOT / relative).read_bytes() + b" ")
    with pytest.raises(ValueError, match="Q60_CROSS_MIGRATION_SOURCE_DRIFT"):
        cross.build_manifest(tmp_path)
