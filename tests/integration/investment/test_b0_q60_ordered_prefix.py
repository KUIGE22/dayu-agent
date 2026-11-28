"""真实 I 上按修正对象/正文图连续执行，保留未获裁定的外部 ACL 阻断及完整根回滚。"""

import json
from pathlib import Path

import pytest

from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_cross_migration import _quiesce_own_cluster as _quiesce_own_cluster
from utils.run_q60_ordered_prefix import run_ordered_prefix

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]


def test_reordered_prefix_stops_at_external_acl_block_and_exact_root_rollback(real_i: RealIState) -> None:
    """参数为独占原协议真实 I；返回无；顺序、静态前置阻断、原SQLSTATE或完整目录回滚不精确抛断言。"""
    anchor = real_i.anchor.read_bytes()
    result = run_ordered_prefix(real_i.engine, _ROOT)
    failure = result["failure"]
    assert isinstance(failure, dict)
    assert failure["ordinal"] == 3 and failure["id"] == "a010:s0015"
    assert failure["sqlstate"] == "0A000"
    assert failure["message"] == "Q60_ORDER_STATIC_UNRESOLVED:a010:s0015"
    assert result["created"] == result["passed"] == 0 and result["passed_steps"] == 2
    assert result["root_rollback_exact"] is True and result["retained_objects"] == 0
    assert result["baseline_catalog_sha256"] == result["restored_catalog_sha256"]
    assert result["static_unresolved"] == 99 and result["installable"] is False
    counts = result["base_policy_counts"]
    assert isinstance(counts, dict) and counts["unresolved"] == 100
    assert result["execution_units"] == 6887 and result["source_steps"] == 6889
    entries = result["entries"]
    assert isinstance(entries, list) and len(entries) == 3
    first = entries[1]
    assert isinstance(first, dict) and first["id"] == "a010:s0001" and first["result"] == "pass"
    catalog = first["catalog"]
    assert isinstance(catalog, dict) and catalog["protected_unchanged"] is True
    assert real_i.anchor.read_bytes() == anchor
    print("Q60_ORDERED_PREFIX " + json.dumps(result, ensure_ascii=False, sort_keys=True))
