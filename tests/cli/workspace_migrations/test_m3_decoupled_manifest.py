"""独立迁移清单的纯内存篡改负例，不写资产、不连接数据库。"""

import pytest

from utils.lint_m3_decoupled_assets import read_manifest, validate_manifest


def test_all_assets_and_digit_containing_function_name_are_pinned() -> None:
    """参数无；返回无，断言十一资产、真实I前沿及含数字的require_q60函数均纳管；缺件抛断言。"""
    document = read_manifest()
    assert validate_manifest(document) == (11, 10)
    functions = document["function_bodies"]
    assert isinstance(functions, dict) and "require_q60" in functions


@pytest.mark.parametrize(("fault", "message"), [
    ("missing-asset", "M3_MANIFEST_ASSET_SET_MISMATCH"),
    ("asset-hash", "M3_ASSET_DRIFT:"),
    ("function", "M3_FUNCTION_BODY_DRIFT"),
    ("frontier", "M3_PLATFORM_FRONTIER_CONTRACT_DRIFT"),
    ("reconciliation", "M3_PLATFORM_FRONTIER_CONTRACT_DRIFT"),
])
def test_manifest_tampering_is_rejected(fault: str, message: str) -> None:
    """参数为内存篡改及具体错误码；返回无，断言删资产、错摘要或漏函数都拒绝；未拒绝抛断言。"""
    document = read_manifest()
    assets = document["assets"]
    assert isinstance(assets, list)
    if fault == "missing-asset":
        assets.pop()
    elif fault == "asset-hash":
        asset = assets[0]
        assert isinstance(asset, dict)
        asset["sha256"] = "0" * 64
    elif fault == "function":
        functions = document["function_bodies"]
        assert isinstance(functions, dict)
        del functions["require_q60"]
    elif fault == "frontier":
        document["accepted_platform_frontiers"] = ["head"]
    else:
        document["f0_i_requires_original_reconciliation"] = False
    with pytest.raises(ValueError, match=f"^{message}"):
        validate_manifest(document)
