"""真实 I 独占 PG16 的依赖封闭子图探针；验后通过与首错停止分账，不把 pytest 通过当安装通过。"""

import json
from pathlib import Path

import pytest

from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_cross_migration import _quiesce_own_cluster as _quiesce_own_cluster
from utils.q60_pg16_ast import array, record
from utils.check_q60_install_order import text_value
from utils.run_q60_dependency_closed import prepare_frozen_v1_inputs, run_dependency_closed_subgraph

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]


def test_real_I_dependency_closed_probe_stops_and_fully_rolls_back(real_i: RealIState) -> None:
    """参数为独占原协议真实 I；返回无；闭包漏步、重复计数、假验后、失去原码或全根恢复不精确抛断言。

    数据库首错是本探针的被测结果，不是允许安装失败后继续的许可；完整原报告打印到实际命令输出。
    """
    anchor = real_i.anchor.read_bytes()
    result = run_dependency_closed_subgraph(real_i.engine, _ROOT, prepare_inputs=prepare_frozen_v1_inputs).report
    print("Q60_DEPENDENCY_CLOSED_RESULT " + json.dumps(result, ensure_ascii=False, sort_keys=True), flush=True)
    assert result["execution_kind"] == "dependency_closed_subgraph"
    assert result["execution_units"] == 6887 and result["source_steps"] == 6889
    assert result["eligible_units"] == 6304
    assert result["not_run_blocked"] == 99 and result["not_run_tainted"] == 484
    assert result["budget_seconds"] == 3600
    assert result["installable"] is result["live_acl_verified"] is False
    assert result["root_rollback_exact"] is True and result["retained_objects"] == 0
    assert result["baseline_catalog_sha256"] == result["restored_catalog_sha256"]
    assert real_i.anchor.read_bytes() == anchor
    entries = [record(entry) for entry in array(result["entries"])]
    assert result["executed"] == len(entries)
    assert result["passed"] == sum(entry["result"] == "pass" for entry in entries)
    assert result["failed"] == sum(entry["result"] == "fail" for entry in entries)
    executed, not_run_after_stop = result["executed"], result["not_run_after_stop"]
    assert type(executed) is int and type(not_run_after_stop) is int
    assert executed + not_run_after_stop == result["eligible_units"]
    blocked = {text_value(record(item)["id"]) for item in array(result["blocked"])}
    tainted = {text_value(record(item)["id"]) for item in array(result["tainted"])}
    assert len(blocked) == 99 and len(tainted) == 484 and not blocked & tainted
    attempted = {text_value(entry["id"]) for entry in entries}
    assert len(attempted) == len(entries) and not attempted & (blocked | tainted)
    assert all(record(item)["blocked_by"] for item in array(result["tainted"]))
    assert all(record(item)["validation_status"] == "not_run" for name in ("blocked", "tainted", "not_run_after_stop_units")
               for item in array(result[name]))
    fallback = record(result["lexical_fallback"])
    assert fallback["pending_total"] == 80 and fallback["all_outer_body_failures"] == 82
    assert fallback["attempted"] == sum(record(item)["status"] in ("passed", "failed") for item in array(fallback["functions"]))
    failure = result["failure"]
    assert result["executed"] == 75 and result["passed"] == 74 and result["failed"] == 1
    assert result["not_run_after_stop"] == 6229
    assert fallback["eligible"] == 55 and fallback["attempted"] == fallback["passed"] == 0
    assert failure is not None
    rejected = record(failure)
    assert rejected["id"] == "a009:s0003" and rejected["execution_ordinal"] == 82
    assert rejected["sqlstate"] == "42883"
    assert rejected["native_message"] == "function dayu_platform.guard_provider_bill_chain_relations_v1() does not exist"
    assert entries[-1]["id"] == rejected["id"]
    assert rejected["classification"] == "Q60_EXTERNAL_PRECONDITION_MISSING"
    assert rejected["message"] == "Q60_EXTERNAL_PRECONDITION_MISSING:dayu_platform.guard_provider_bill_chain_relations_v1()"
    assert rejected["runtime_safety_net_message"] == "Q60_ORDER_EDGE_MISSING:dayu_platform.guard_provider_bill_chain_relations_v1()"
    assert record(entries[-1]["catalog"])["validation_status"] == "not_verified"
    for entry in entries[1:]:
        if entry["result"] == "pass":
            assert record(entry["catalog"])["validation_status"] == "ran"
            assert entry["catalog_after_sha256"]
