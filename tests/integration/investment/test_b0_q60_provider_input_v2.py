"""真实 I 上核 provider 与 F0 已有定义后执行活动闭包；首错停止并完整回滚，不签发安装许可。"""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

import pytest
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_cross_migration import _quiesce_own_cluster as _quiesce_own_cluster
from utils import check_q60_install_order as order
from utils.q60_pg16_ast import array, record
from utils.q60_dependency_closure import build_dependency_closed_plan
from utils.q60_f0_provided_preparation import prepare_f0_provided_inputs
from utils.q60_provider_order_v2 import canonical_bytes
from utils.run_q60_dependency_closed import run_dependency_closed_subgraph

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_F0_DIRECTORY = "docs/plans/q60-formal-20261125/"
_F0_GRAPH = _F0_DIRECTORY + "body-order-f0-provided-v1.json"
_F0_ORDER = _F0_DIRECTORY + "install-order-f0-provided-v1.json"
_VERIFIER_SOURCES = (
    "utils/q60_expression_columns.py", "utils/q60_pg_expression.py", "utils/q60_constraint_post_create.py",
    "utils/q60_key_constraint.py", "utils/q60_index_trigger_policy.py",
    "utils/q60_native_check.py", "utils/q60_pg_node_tree.py", "utils/q60_check_binding_catalog.py",
    "utils/q60_post_create.py", "utils/q60_table_post_create.py", "utils/run_q60_creation_slice.py",
    "utils/run_q60_ordered_prefix.py", "utils/run_q60_dependency_closed.py",
    "utils/q60_f0_provided_objects.py", "utils/q60_f0_provided_catalog.py",
    "utils/q60_f0_provided_order.py", "utils/q60_f0_provided_preparation.py",
)


@dataclass
class PreparationProbe:
    """记录本次实际图与策略，失败前也可封存静态 SCC 和外部前置；不存连接或声称实际运行成功。"""

    graph: dict[str, JsonValue] | None = None
    policy: dict[str, JsonValue] | None = None

    def __call__(self, root: Path, connection: Connection, witness: MigrationLockWitness) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
        """参数为真实 I 原准入根；返回实际准备结果并记录完整证据；来源/目录/图漂移传播异常。"""
        self.graph, self.policy = prepare_f0_provided_inputs(root, connection, witness)
        assert self.graph["artifact_path"] == _F0_GRAPH
        assert record(self.graph["policy"])["path"] == _F0_ORDER
        verifier_pins: list[JsonValue] = []
        existing = {order.text_value(pin["path"]) for pin in order.rows(self.graph, "generator_pins")}
        for path in _VERIFIER_SOURCES:
            if path in existing:
                continue
            raw = (root / path).read_bytes()
            verifier_pins.append({"path": path, "bytes": len(raw), "sha256": sha256(raw).hexdigest()})
        self.graph["generator_pins"] = [*array(self.graph["generator_pins"]), *verifier_pins]
        self.graph["verified_artifact_sha256"] = sha256(canonical_bytes({key: value for key, value in self.graph.items()
            if key != "verified_artifact_sha256"})).hexdigest()
        plan = build_dependency_closed_plan(self.graph, self.policy)
        summary: dict[str, JsonValue] = {"counts": plan["counts"],
            "external_precondition_records": len(array(self.graph["external_preconditions"])),
            "reference_scope_unresolved": len(array(self.graph["reference_scope_unresolved"])),
            "acl_creator_issues_resolved": sum(row["resolved_acl_creator_prerequisite"] is True for row in order.rows(self.graph, "acl_resolution_v2")),
            "provider_direct_acl_resolved": sum(row["directly_resolved_by_provider_v2"] is True for row in order.rows(self.graph, "acl_resolution_v2")),
            "f0_provided_counts": self.graph["f0_provided_counts"],
            "installable": False, "live_acl_verified": False}
        print("Q60_PROVIDER_PREPARATION " + json.dumps(summary, sort_keys=True), flush=True)
        return self.graph, self.policy


def test_provider_v2_system_references_and_first_actual_failure(real_i: RealIState) -> None:
    """参数为独占真实 I；核新输入与外部缺口先登记、原文执行到首错、计数及全根恢复；不符抛断言。

    pytest通过只证明探针记录和保护边界，不将一个失败单元或未运行单元算安装通过。
    """
    anchor = real_i.anchor.read_bytes()
    preparation = PreparationProbe()
    try:
        outcome = run_dependency_closed_subgraph(real_i.engine, _ROOT, prepare_inputs=preparation)
    finally:
        if preparation.graph is not None:
            print("Q60_PROVIDER_GRAPH " + json.dumps({key: value for key, value in preparation.graph.items()
                if key != "verified_artifact_sha256"}, ensure_ascii=True, sort_keys=True), flush=True)
        if preparation.policy is not None:
            print("Q60_PROVIDER_POLICY " + json.dumps(preparation.policy, ensure_ascii=True, sort_keys=True), flush=True)
    result, graph = outcome.report, outcome.graph
    exclusions = order.rows(graph, "excluded_f0_provided")
    result["f0_provided_verified_excluded"] = len(exclusions)
    result["source_steps_before_f0_projection"] = len(array(outcome.policy["source_steps"]))
    print("Q60_PROVIDER_RUN " + json.dumps(result, ensure_ascii=True, sort_keys=True), flush=True)
    assert len(array(graph["provider_new_operations"])) == 12
    assert result["execution_kind"] == "dependency_closed_subgraph"
    assert result["installable"] is result["live_acl_verified"] is False
    assert result["root_rollback_exact"] is True and result["retained_objects"] == 0
    assert result["baseline_catalog_sha256"] == result["restored_catalog_sha256"]
    assert real_i.anchor.read_bytes() == anchor
    entries = order.rows(result, "entries")
    verification = record(graph["f0_provided_verification"])
    assert verification["baseline_catalog_sha256"] == result["baseline_catalog_sha256"]
    assert verification["catalog_unchanged"] is verification["strict_I_verified"] is True
    assert {order.text_value(row["id"]) for row in exclusions} == {"a015:p2443"}
    assert all(row["status"] == "f0_provided_verified" for row in order.rows(verification, "rows"))
    assert all(entry["id"] != "a015:p2443" for entry in entries)
    active_steps = result["source_steps"]
    assert type(active_steps) is int
    assert result["source_steps_before_f0_projection"] == active_steps + len(exclusions)
    assert result["passed"] == sum(entry["result"] == "pass" for entry in entries)
    assert result["failed"] == sum(entry["result"] == "fail" for entry in entries)
    executed, after_stop = result["executed"], result["not_run_after_stop"]
    assert type(executed) is int and type(after_stop) is int and executed + after_stop == result["eligible_units"]
    assert len(array(graph["acl_resolution_v2"])) == 25
    provider_acl = [row for row in order.rows(graph, "acl_resolution_v2") if row["directly_resolved_by_provider_v2"] is True]
    assert {order.text_value(row["id"]) for row in provider_acl} == {"a010:s0015", "a010:s0016", "a010:s0017", "a010:s0018", "a010:s0020", "a010:s0021"}
    assert all(row["resolved_acl_creator_prerequisite"] is True for row in provider_acl)
    assert not any(row["name"] == "dayu_platform.guard_provider_bill_chain_relations_v1()" for row in order.rows(graph, "external_preconditions"))
    blocked = {order.text_value(row["id"]) for row in order.rows(result, "blocked")}
    tainted = {order.text_value(row["id"]) for row in order.rows(result, "tainted")}
    assert all(order.text_value(row["consumer"]) in blocked for row in order.rows(graph, "external_preconditions"))
    assert not {order.text_value(row["id"]) for row in entries} & (blocked | tainted)
    for entry in entries[1:]:
        if entry["result"] == "pass":
            assert record(entry["catalog"])["validation_status"] == "ran" and entry["catalog_after_sha256"]
    failure = result["failure"]
    corrected = next(entry for entry in entries if entry["id"] == "a015:p1363")
    assert corrected["result"] == "pass"
    check = record(record(corrected["catalog"])["check_expression"])
    assert check["source_structure"] == check["actual_structure"]
    column = next(row for row in order.rows(check, "column_types") if row["column"] == "weighted_error_sum_ppm")
    assert column["formatted_type"] == "numeric(38,0)"
    negative_literal = next(entry for entry in entries if entry["id"] == "a015:p1607")
    assert negative_literal["result"] == "pass"
    for accepted in (corrected, negative_literal):
        native = record(record(accepted["catalog"])["check_expression"])
        assert native["format"] == "Q60_NATIVE_CHECK_EVIDENCE_V1"
        assert native["source_structure"] == native["actual_structure"]
        witness = record(native["witness"])
        assert witness["dropped"] is witness["catalog_restored"] is True
        assert witness["counts_as_installation_step"] is native["acceptance_receipt"] is False
    if failure is None:
        assert result["failed"] == 0 and result["executed"] == result["eligible_units"]
    else:
        rejected = record(failure)
        assert rejected["id"] != corrected["id"]
        assert entries[-1]["id"] == rejected["id"] and result["failed"] == 1
