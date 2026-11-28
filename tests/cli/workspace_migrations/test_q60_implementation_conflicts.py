"""Q60同签名正文冲突的纯来源证明；禁网禁数据库，不把来源、前后顺序或静态比较当有效实现。"""

from collections.abc import Iterator
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_implementation_conflicts as audit
from utils import q60_pg16_ast as pgast

_ROOT = Path(__file__).resolve().parents[3]
_READ_BYTES = Path.read_bytes
_BODY_GOLDENS = {
    "a083:s0012": "ab95d7105eb005e4c201776b9546372ef27655f4b6672c35d992c297277ecef8",
    "a086:s0033": "3572734cce01e62b89061e04b9d3ae138d5622e02f945bc6b6cbea3a8d14f88a",
    "a097:s0031": "28834de07fbba4fbbb051c180c689ffda208d04d9c7464f43ed9c17555f87838",
    "a113:s0031": "f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e",
    "a000:s1860": "23e06cf518bc38f545a2e8b7c7f621525a946e790e09e1685e21134b017d3a47",
    "a025:s0001": "fa442833ee745927899e776c9159e105689c122bd01a14e5b0afb43eb0469c4c",
    "a000:s1863": "916f99b0149faf6a178919a1cff576cf7d448ccb9914181d3aaccd87d3846154",
    "a025:s0004": "30760b631eeca336321a3eaf1184d3bccdb1e7cf768216eb9fab3077625e57fc",
    "a000:s1436": "ab25b4a8d740d5862320bdecc227ac9b539aa5c538bb42f5e52fe22863bc8fbe",
    "a006:s0007": "afb3a395db924a38530dab87d33e4768f3f0d259e73d9f9e4c1db08598241646",
    "a021:s0001": "c2048607910cb84dd8704ed2ffd2ea876ef260b738ce2c10ebddbcd37967cee6",
    "a119:s0006": "220f4fe65d63a4181e7c0a1006296f4a210c40241e5e255f55bbd41f7c737604",
}


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；禁止每例网络/数据库连接并产出无值；尝试连接抛AssertionError。"""
    with patch("socket.socket", side_effect=AssertionError("冲突盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("冲突盘点禁止网络/数据库")
    ):
        yield


@pytest.fixture(scope="module")
def report() -> dict[str, JsonValue]:
    """参数无；返回固定来源重算报告；来源漂移/DB依赖导入/连接抛异常或断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络")
    ):
        result = audit._build_historical_report(_ROOT)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration.")) for name in set(sys.modules) - before)
    return result


def _members(report: dict[str, JsonValue]) -> dict[str, dict[str, JsonValue]]:
    """参数为报告；返回全部成员ID索引；形状错误抛异常。"""
    return {audit._text(member["step_id"]): member for group in audit._rows(report, "groups") for member in audit._rows(group, "members")}


def test_all_five_groups_all_twelve_creates_are_blocked(report: dict[str, JsonValue]) -> None:
    """参数为报告；核原锚点和七后继全部阻断、未运行、未选有效实现，返回无；误放行抛断言。"""
    assert report["group_count"] == 5 and report["blocked_step_count"] == 12
    assert set(_members(report)) == set(_BODY_GOLDENS) == set(pgast.array(report["blocked_steps"]))
    assert [len(audit._rows(group, "members")) for group in audit._rows(report, "groups")] == [4, 2, 2, 2, 2]
    for group in audit._rows(report, "groups"):
        assert group["status"] == "blocked" and group["diagnostic"] == "Q60_FUNCTION_IMPLEMENTATION_CONFLICT"
        assert group["effective_implementation"] is None
        assert group["origin_anchor_is_effective_selection"] is group["comparison_order_is_install_order"] is False
        for member in audit._rows(group, "members"):
            assert member["status"] == "blocked" and member["diagnostic"] == group["diagnostic"]
            assert member["effective_implementation_selected"] is False
            assert member["runtime_validation_status"] == "not_run"
            assert member["runtime_binding_not_verified"] is True and member["catalog_owner_acl_verified"] is False
    assert report["database_access"] is report["sql_executed"] is report["installable"] is False
    assert pgast.record(report["barrier_contract"])["graph_installed_by_this_tool"] is False


@pytest.mark.parametrize("identity,digest", tuple(_BODY_GOLDENS.items()))
def test_independent_original_body_hashes_and_native_abi(report: dict[str, JsonValue], identity: str, digest: str) -> None:
    """参数为报告、原ID和独立SHA；回读原selector核完整ABI及正文hash，返回无；漂移抛断言。"""
    member = _members(report)[identity]
    raw, reference = audit._selected(_ROOT, {"source_reference": member["source_reference"]})
    native = audit.inspect_function(raw)
    assert member["prosrc_sha256"] == native["prosrc_sha256"] == digest
    assert sha256(audit._text(member["prosrc"]).encode()).hexdigest() == digest
    assert native["native_abi"] == member["native_abi"]
    assert reference == member["source_reference"]
    assert member["native_abi_sha256"] == sha256(audit.render_report(pgast.record(member["native_abi"])).encode()).hexdigest()


@pytest.mark.parametrize("identity,entry,predicate", (
    ("a083:s0012", "_build_bounded_brief_pause_v1", "FOR UPDATE"),
    ("a086:s0033", "_build_eligible_brief_pause_v2", "input.knowledge_commit_ordinal>0"),
    ("a097:s0031", "_build_threshold_brief_pause_v3", "(input.knowledge_commit_ordinal,input.safety_incident_item_count)=(0,0)"),
    ("a113:s0031", "_build_p09_brief_pause_v4", "input.brief_input_version=2"),
))
def test_four_guards_have_specific_route_predicate_and_unchanged_envelope(
    report: dict[str, JsonValue], identity: str, entry: str, predicate: str,
) -> None:
    """参数为报告和逐版真实路由谓词；核差异与未扩大信封主张，返回无；误述抛断言。"""
    member = _members(report)[identity]
    body = audit._text(member["prosrc"])
    assert entry in body and predicate in body
    assert "TG_OP<>'INSERT' OR CURRENT_USER<>'dayu_platform_function_owner'" in body
    assert "TG_TABLE_NAME='human_decision_brief_precedence_traces'" in body
    assert "TG_TABLE_NAME='human_decision_briefs'" in body
    assert "to_jsonb(NEW)=to_jsonb(pair.trace)" in body and "to_jsonb(NEW)=to_jsonb(pair.brief)" in body
    assert all(name not in body for name in ("TG_TABLE_SCHEMA", "TG_WHEN", "TG_LEVEL"))
    assert len(audit._text(member["route_scope_state_difference"])) > 50


def test_delegated_scope_state_schema_and_real_lease_evidence(report: dict[str, JsonValue]) -> None:
    """参数为报告；核真实helper的范围/状态/lease来源，不从路由推充分接受，返回无；证据缺失抛断言。"""
    helpers = {audit._text(pgast.array(helper["name_parts"])[1]): helper for helper in audit._rows(report, "delegated_sources")}
    assert len(helpers) == 7
    for name in ("_lock_eligible_brief_pause_input_v2", "_lock_threshold_brief_pause_input_v3"):
        body = audit._text(helpers[name]["prosrc"])
        for literal in ("'SEALED',1", "e.state IN ('FROZEN','EVALUATED')", "FOR SHARE OF p", "FOR UPDATE OF e", "FOR UPDATE OF s", "FOR UPDATE OF i"):
            assert literal in body
    p09 = audit._text(helpers["_build_p09_brief_pause_v4"]["prosrc"])
    assert "s.cost_set_state='SEALED' AND s.expected_forward_snapshot_count>0" in p09
    assert "investment.staged-p09-incident-pause-trace" in p09
    admission = audit._text(helpers["_admit_execution_claim_v1"]["prosrc"])
    for literal in ("_assert_application_v1(p_tenant)", "_authorize_request_actor_v1(p_tenant,p_request)",
                    "a.lease_expires_at<=au.checked_at", "l.released_at IS NOT NULL", "a.lease_token_sha256", "j.current_attempt_number"):
        assert literal in admission
    assert admission.count("FOR UPDATE") == 3
    assert "l.expires_at<=" not in admission


def test_o44_actual_behavior_and_only_insert_tail_are_preserved(report: dict[str, JsonValue]) -> None:
    """参数为报告；核两组O44真实差异与3430字节相同尾段，返回无；误称整函未变抛断言。"""
    members = _members(report)
    assert "seed text COLLATE" in audit._text(members["a000:s1860"]["prosrc"])
    assert "seed bytea" in audit._text(members["a025:s0001"]["prosrc"])
    assert "IF p_kind IS NULL OR" in audit._text(members["a025:s0001"]["prosrc"])
    old = audit._text(members["a000:s1863"]["prosrc"])
    new = audit._text(members["a025:s0004"]["prosrc"])
    assert old.index("RETURN oldr") < old.index("FOR chainrow IN SELECT")
    assert new.index("winning_member_found:=true") < new.index("RETURN oldr")
    assert "economic_population_count" in new and "replay_portfolio:=p" in new
    assert "a.economic_operation_kind IS DISTINCT FROM p_operation_kind" in new
    group = next(group for group in audit._rows(report, "groups") if group["group"] == "o44_projection_append")
    assert group["identical_insert_tail"] == {"boundary": "INSERT INTO dayu_platform.shadow_projection_receipts (", "bytes": 3430,
        "sha256": "61aecf17f58aebfc25729795ca0340b3f7b37633c442b2e18227ec990e635a9b", "whole_function_unchanged": False}


def test_retained_checker_and_execute_are_not_abi_equivalence_or_authority_claims(report: dict[str, JsonValue]) -> None:
    """参数为报告；核schema扩张、准入委托及完整ABI差异，返回无；抹平差异或误称授权抛断言。"""
    members = _members(report)
    assert "investment.shadow-threshold-policy" not in audit._text(members["a000:s1436"]["prosrc"])
    assert "_rr_t_shadow_threshold_policy_body_v1" in audit._text(members["a006:s0007"]["prosrc"])
    assert "_admit_execution_claim_v1" not in audit._text(members["a021:s0001"]["prosrc"])
    assert "q:=dayu_shadow_execution._admit_execution_claim_v1" in audit._text(members["a119:s0006"]["prosrc"])
    for identity in ("a021:s0001", "a119:s0006"):
        body = audit._text(members[identity]["prosrc"])
        assert "has_function_privilege('dayu_platform_app',cap,'EXECUTE')" in body
        assert "_produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence)" in body
        assert "_validate_commit_v1(q,c)" in body
    group = next(group for group in audit._rows(report, "groups") if group["group"] == "retained_nested_checker")
    assert pgast.array(audit._rows(group, "comparisons")[0]["native_abi_changes"])


def test_sealed_six_are_single_native_create_after_alter_not_previous_create(report: dict[str, JsonValue]) -> None:
    """参数为报告；逐个回读6视图CREATE和先ALTER及原生成器误标，返回无；猜creator抛断言。"""
    rows = audit._rows(report, "sealed_views")
    assert len(rows) == 6
    for index, row in enumerate(rows, 1):
        assert row["step_id"] == "a152:s" + str(index).zfill(4)
        assert row["native_create_count"] == 1 and row["native_create_steps"] == [row["step_id"]]
        operations = audit._rows(row, "operations_in_original_collector_order")
        assert [operation["native_node"] for operation in operations] == ["AlterTableStmt", "ViewStmt"]
        for operation in operations:
            raw, _ = audit._selected(_ROOT, {"source_reference": operation["source_reference"]})
            assert audit._clean(pgast.parse_statement(raw)) == operation["native_statement"]
        assert row["replacement_false_positive"] is True and row["source_previous_is_creator_proof"] is False
        assert row["policy_static_unresolved_retained"] == ["replacement"]
    bug = pgast.record(report["replacement_misclassification_source"])
    assert bug["line"] == 504 and bug["excerpt"] == "if description.creates and operations:"
    assert report["original_v2_unresolved_count"] == 100
    assert pgast.record(report["policy_counts_unchanged"])["issues"] == {"acl": 25, "extension": 4, "generated": 13, "replacement": 13, "unparsed": 45}
    assert pgast.record(report["policy_counts_unchanged"])["unresolved"] == 100


@pytest.mark.parametrize("change", (
    b"x integer DEFAULT 1", b"x integer DEFAULT 2", b"x integer, OUT result integer", b"x bigint",
))
def test_native_abi_keeps_parameter_defaults_modes_and_types(change: bytes) -> None:
    """参数为不同原生参数声明；完整ABI须保存名字/模式/默认/类型，返回无；信息丢失抛断言。"""
    baseline = audit.inspect_function(b"CREATE FUNCTION a.f(x integer) RETURNS integer LANGUAGE sql AS $$SELECT 1$$;")
    suffix = b" LANGUAGE sql AS $$SELECT 1$$;" if b"OUT" in change else b" RETURNS integer LANGUAGE sql AS $$SELECT 1$$;"
    changed = audit.inspect_function(b"CREATE FUNCTION a.f(" + change + b")" + suffix)
    assert baseline["native_abi_sha256"] != changed["native_abi_sha256"]
    assert baseline["prosrc_sha256"] == changed["prosrc_sha256"]


def test_native_body_hash_preserves_one_byte_and_abi_keeps_all_options() -> None:
    """参数无；正文单字节变化与全部ABI选项必须可见，返回无；归一化正文或漏选项抛断言。"""
    raw = b"CREATE FUNCTION a.f(x anyelement DEFAULT NULL) RETURNS SETOF anyelement LANGUAGE sql STABLE STRICT SECURITY DEFINER PARALLEL SAFE COST 20 ROWS 7 SET search_path=pg_catalog AS $$SELECT x$$;"
    result = audit.inspect_function(raw)
    changed = audit.inspect_function(raw.replace(b"SELECT x", b"SELECT  x"))
    assert result["prosrc_sha256"] != changed["prosrc_sha256"] and result["native_abi"] == changed["native_abi"]
    abi = pgast.record(result["native_abi"])
    assert {audit._text(pgast.record(pgast.record(option)["DefElem"])["defname"]) for option in pgast.array(abi["options"])} == {
        "language", "volatility", "strict", "security", "parallel", "cost", "rows", "set"}
    assert pgast.record(abi["returnType"])["setof"] is True
    assert audit.inspect_function(raw.replace(b"COST 20", b"COST 21"))["native_abi_sha256"] != result["native_abi_sha256"]


@pytest.mark.parametrize("sql", (b"SELECT 1;", b"CREATE FUNCTION a.f() RETURNS integer LANGUAGE c AS 'x','y';"))
def test_unexpected_native_definition_is_rejected(sql: bytes) -> None:
    """参数为非目标定义；错误原生节点或非唯一AS正文必须拒绝，返回无；未拒绝抛断言。"""
    with pytest.raises(ValueError, match="Q60_CONFLICT_(NATIVE_FUNCTION|SINGLE_AS_BODY)_REQUIRED"):
        audit.inspect_function(sql)


def _changed_read(path: Path, *, target: Path, raw: bytes) -> bytes:
    """参数为被读取路径及指定篡改目标/字节；返回模拟单文件漂移或真实原字节；缺文件抛OSError。"""
    return raw if path == target else _READ_BYTES(path)


@pytest.mark.parametrize("path", tuple(audit._PINS))
def test_every_independent_input_pin_rejects_one_byte(path: str) -> None:
    """参数为每个独立输入；相同长度单字节篡改必须拒绝而非收养，返回无；漏pin抛断言。"""
    target = _ROOT / path
    raw = _READ_BYTES(target)
    changed = bytes([raw[0] ^ 1]) + raw[1:]
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_changed_read, target=target, raw=changed)):
        with pytest.raises(ValueError, match="Q60_CONFLICT_INPUT_PIN_MISMATCH"):
            audit.build_report(_ROOT)


def test_source_and_selector_drift_rejected(report: dict[str, JsonValue]) -> None:
    """参数为报告；全源单字节、selector偏移及摘要漂移分别拒绝，返回无；静默读取抛断言。"""
    member = _members(report)["a083:s0012"]
    reference = pgast.record(member["source_reference"])
    target = _ROOT / audit._text(reference["source"])
    original = _READ_BYTES(target)
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_changed_read, target=target, raw=b"!" + original[1:])):
        with pytest.raises(ValueError, match="Q60_CONFLICT_SOURCE_PIN_MISMATCH"):
            audit._selected(_ROOT, {"source_reference": reference})
    selectors: list[JsonValue] = [[0, 1], [-1, 3], [1], [1, None]]
    for selector in selectors:
        with pytest.raises(ValueError, match="Q60_CONFLICT_SELECTOR_(PIN_MISMATCH|INVALID)"):
            audit._selected(_ROOT, {"source_reference": {**reference, "selector": selector}})


def test_historical_report_replays_without_changing_any_frozen_byte(report: dict[str, JsonValue]) -> None:
    """参数为历史复算报告；历史证据固定SHA重放不变，返回无；历史漂移或重复键抛断言。"""
    raw = (_ROOT / audit._HISTORICAL_REPORT).read_bytes()
    assert audit._document(raw) == report
    assert sha256(raw).hexdigest() == "3c4097a7d814029e1661f92c52fe8056f4ad5633cd3dba57d5ff8d72a2efaf63"
    with pytest.raises(ValueError, match="Q60_CONFLICT_DUPLICATE_KEY"):
        audit._document(b'{"status":false,"status":true}')


def test_cli_is_stdout_only_and_reports_no_runtime_proof(capsys: pytest.CaptureFixture[str]) -> None:
    """参数为stdout捕获器；CLI只回读固定报告输出未执行摘要，返回无；写入或伪称运行抛断言。"""
    with patch.object(Path, "write_bytes", side_effect=AssertionError("禁止写文件")), patch.object(
        Path, "write_text", side_effect=AssertionError("禁止写文件")
    ):
        assert audit.main([]) == 0
    result = pgast.record(json.loads(capsys.readouterr().out))
    assert result == {"groups": 5, "blocked_steps": 8, "sealed_single_create": 6, "conditional_guard_steps": 4, "unselected_blocked_groups": 4,
                      "runtime_validation_status": "not_run", "runtime_binding_not_verified": True, "sql_executed": False}


@pytest.fixture(scope="module")
def authority() -> dict[str, JsonValue]:
    """参数无；返回重新核验历史与原件的v2条件裁定；任一来源漂移抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络")
    ):
        return audit.build_report(_ROOT)


def test_owner_guard_chain_requires_original_seven_actions_and_empty_abi_delta(authority: dict[str, JsonValue]) -> None:
    """参数为v2；核4CREATE及3原DO严格顺序、各源SHA和条件终态，返回无；省DO/伪实跑抛断言。"""
    chain = pgast.record(pgast.record(authority["barrier_contract"])["guard_upgrade_chain"])
    assert chain["required_action_sequence"] == ["a083:s0012", "a086:s0032", "a086:s0033", "a097:s0030", "a097:s0031", "a113:s0030", "a113:s0031"]
    rows = audit._rows(chain, "steps")
    assert len(rows) == 4 and chain["allowed_abi_delta"] == []
    for index, row in enumerate(rows):
        sql = audit._text(row["create_sql"]).encode()
        assert sha256(sql).hexdigest() == row["create_sha256"]
        assert pgast.record(row["create_source_reference"])["sha256"] == row["create_sha256"]
        assert audit.inspect_function(sql)["prosrc_sha256"] == row["prosrc_sha256"] == _BODY_GOLDENS[audit._text(row["create_step_id"])]
        assert row["native_abi_sha256"] == "0d8e37c2d787d9f1434321f6b29f406b0be7f5c759100cdfa85485cbf719e0de"
        assert row["authorized_predecessor_prosrc_sha256"] == ([rows[index - 1]["prosrc_sha256"]] if index else [])
        if index:
            verification = pgast.record(row["verify_do"])
            raw = audit._text(verification["sql"]).encode()
            assert set(pgast.parse_statement(raw)) == {"DoStmt"}
            assert sha256(raw).hexdigest() == verification["sha256"] == pgast.record(verification["source_reference"])["sha256"]
            assert verification["must_execute_original_sql"] is True and verification["original_sqlstate"] == "55000"
        else:
            assert row["verify_do"] is None and row["predecessor_must_be_absent"] is True
    assert rows[2]["source_do_accepted_predecessor_prosrc_sha256"] == [rows[0]["prosrc_sha256"], rows[1]["prosrc_sha256"]]
    assert pgast.record(chain["terminal"]) == {"step_id": "a113:s0031", "prosrc_sha256": _BODY_GOLDENS["a113:s0031"], "native_abi_sha256": rows[0]["native_abi_sha256"]}
    assert chain["stable_conflict"] == "Q60_FUNCTION_IMPLEMENTATION_CONFLICT" and chain["root_rollback_required"] is True
    assert chain["formal_execution_verified"] is False and chain["runtime_validation_status"] == "not_run"


@pytest.mark.parametrize("step,previous", (("a083:s0012", None), ("a086:s0033", "a083:s0012"), ("a097:s0031", "a086:s0033"), ("a113:s0031", "a097:s0031")))
def test_pure_predecessor_matches_strict_chain(step: str, previous: str | None) -> None:
    """参数为批准步骤与紧邻前驱；只核纯前像匹配返回无；不符抛稳定冲突。"""
    audit.validate_guard_predecessor(step, _BODY_GOLDENS[previous] if previous else None, audit._GUARD_ABI_SHA if previous else None)


@pytest.mark.parametrize("step,body,abi", (
    ("a086:s0033", None, None),
    ("a097:s0031", _BODY_GOLDENS["a083:s0012"], audit._GUARD_ABI_SHA),
    ("a113:s0031", _BODY_GOLDENS["a086:s0033"], audit._GUARD_ABI_SHA),
    ("a086:s0033", _BODY_GOLDENS["a083:s0012"], "wrong_abi"),
    ("a083:s0012", _BODY_GOLDENS["a083:s0012"], audit._GUARD_ABI_SHA),
    ("unknown_step", None, None),
))
def test_missing_wrong_skipped_or_changed_predecessor_is_stable_conflict(step: str, body: str | None, abi: str | None) -> None:
    """参数为缺前像/跳链/ABI漂移；必须抛稳定冲突返回无；只看原DO可接受集合放行抛断言。"""
    with pytest.raises(ValueError, match="^Q60_FUNCTION_IMPLEMENTATION_CONFLICT$"):
        audit.validate_guard_predecessor(step, body, abi)


def test_remaining_four_groups_have_no_successor_selection_and_only_three_baseline_defaults(authority: dict[str, JsonValue]) -> None:
    """参数为v2；核四组仍未裁定、原版default不解除barrier，返回无；擅选候选抛断言。"""
    groups = {audit._text(group["group"]): group for group in audit._rows(authority, "groups")}
    assert groups["bounded_brief_guard"]["status"] == "conditionally_authorized_not_run"
    assert groups["bounded_brief_guard"]["effective_implementation"] == "a113:s0031"
    for name, default in (("o44_economic_planner", "a000:s1860"), ("o44_projection_append", "a000:s1863"), ("execute_request", "a021:s0001"), ("retained_nested_checker", None)):
        assert groups[name]["effective_implementation_selected"] is False
        assert groups[name]["effective_implementation"] is None and groups[name]["baseline_default_step_id"] == default
        assert groups[name]["status"] == "blocked" and groups[name]["candidate_successor_difference_signed"] is False
    assert authority["unselected_blocked_group_count"] == 4 and authority["blocked_step_count"] == 8
    assert authority["original_v2_unresolved_count"] == 100


def test_retained_actual_metadata_guard_and_every_abi_field_to_catalog_evidence(authority: dict[str, JsonValue]) -> None:
    """参数为v2；逐字段核真实前后DO及独立catalog规格等价而非实库证明，返回无；泛称相同抛断言。"""
    retained = pgast.record(authority["retained_nested_source_evidence"])
    for key, identity, digest in (("predecessor_guard", "a006:s0003", _BODY_GOLDENS["a000:s1436"]), ("postcondition_guard", "a006:s0008", _BODY_GOLDENS["a006:s0007"])):
        guard = pgast.record(retained[key])
        assert guard["step_id"] == identity and guard["guards_this_function"] is True
        assert guard["source_disposition"] == "exclude_outside_fixed_fragment" and guard["included_in_fixed_execution_plan"] is False
        assert pgast.record(guard["target_entry"])["body_sha"] == digest
        loop = audit._text(guard["catalog_comparison_loop"])
        assert "IF actual IS DISTINCT FROM entry" in loop and "p.prosrc" in loop and "cnt<>1" in loop
        assert guard["formal_execution_verified"] is False
    entries = {audit._text(row["native_field"]): row for row in audit._rows(retained, "abi_declaration_to_catalog_evidence")}
    assert set(entries) == {"funcname", "parameters", "returnType", "options/language", "options/volatility", "options/strict", "options/security", "options/parallel", "options/cost", "options/leakproof", "options/set", "options_order"}
    assert entries["parameters"]["declaration_equal"] is False
    assert entries["options/cost"]["declared_before"] == [] and entries["options/leakproof"]["declared_before"] == []
    assert entries["options_order"]["declaration_equal"] is False
    for row in entries.values():
        assert row["source_catalog_expectations_equal"] is True and row["runtime_catalog_equivalence_verified"] is False
        assert all(pgast.record(value)["equal"] is True for value in pgast.record(row["source_catalog_fields"]).values())
    assert retained["source_catalog_expectations_equal_excluding_prosrc"] is True
    assert retained["runtime_catalog_equivalence_verified"] is False


@pytest.mark.parametrize("path", tuple(audit._HISTORICAL_PINS))
def test_historical_artifacts_are_never_silently_adopted(path: str) -> None:
    """参数为历史JSON/README；任何单字节漂移拒绝而非刷新pin，返回无；收养历史修改抛断言。"""
    target = _ROOT / path
    raw = _READ_BYTES(target)
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_changed_read, target=target, raw=b"!" + raw[1:])):
        with pytest.raises(ValueError, match="Q60_CONFLICT_HISTORICAL_PIN_MISMATCH"):
            audit.build_report(_ROOT)


def test_authority_report_replay_and_tampered_guard_chain_are_rejected(authority: dict[str, JsonValue]) -> None:
    """参数为v2；固定候选完整重放一致且删DO/改终态/允许ABI差集均拒绝，返回无；伪授权抛断言。"""
    raw = (_ROOT / audit._REPORT).read_bytes()
    assert audit.validate_report(_ROOT, raw) == authority
    changes: list[tuple[str, JsonValue]] = [("required_action_sequence", []), ("terminal", {}), ("allowed_abi_delta", ["cost"])]
    for key, value in changes:
        altered = audit._document(raw)
        chain = pgast.record(pgast.record(altered["barrier_contract"])["guard_upgrade_chain"])
        chain[key] = value
        with pytest.raises(ValueError, match="Q60_CONFLICT_REPORT_MISMATCH"):
            audit.validate_report(_ROOT, audit.render_report(altered).encode())
