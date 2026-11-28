"""冻结基础义务的v3来源治理；历史快照、候选源码与未运行状态不混淆。"""

from collections import Counter
from collections.abc import Iterator
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_pending_obligations as audit
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast

_ROOT = Path(__file__).resolve().parents[3]
_READ_BYTES = Path.read_bytes


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；每个纯测试禁止socket和连接并产出无值；网络/数据库尝试抛断言。"""
    with patch("socket.socket", side_effect=AssertionError("义务盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("义务盘点禁止网络/数据库")
    ):
        yield


@pytest.fixture(scope="module")
def report() -> dict[str, JsonValue]:
    """参数无；从独立固定输入复算新报告；任何来源漂移/网络或DB导入抛异常或断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("义务盘点禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("义务盘点禁止网络/数据库")
    ):
        result = audit.build_report(_ROOT)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration."))
                   for name in set(sys.modules) - before)
    return result


def test_pending_is_exactly_seven_hundred_sixty_seven_specific_steps(report: dict[str, JsonValue]) -> None:
    """参数为复算报告；逐步核原767身份/来源/前后检查及未运行状态，返回无；漏项或假验收抛断言。"""
    policy = pgast.record(json.loads((_ROOT / audit._POLICY).read_bytes()))
    expected = {order.text_value(step["id"]): (index, step) for index, step in enumerate(order.rows(policy, "steps"))
                if step["status"] == "runtime_obligations_pending"}
    rows = order.rows(report, "pending_steps")
    assert len(rows) == len(expected) == 767
    assert {order.text_value(row["id"]) for row in rows} == set(expected)
    assert Counter(order.text_value(row["object_type"]) for row in rows) == {"function": 752, "type": 9, "view": 6}
    contracts = pgast.record(report["check_contracts"])
    handlers = pgast.record(report["handler_source_evidence"])
    for row in rows:
        index, original = expected[order.text_value(row["id"])]
        assert row["policy_step_ref"] == "#/steps/" + str(index)
        for key in ("object", "object_type", "status", "source_reference", "before_execution", "after_execution",
                    "requires", "static_unresolved", "transferred_issues", "requires_real_0010_I"):
            assert row[key] == original[key]
        assert row["validation_status"] == "not_run" and row["runtime_checks_passed"] is False
        assert row["runtime_execution_authorized"] is False
        checks = [*pgast.array(row["before_execution"]), *pgast.array(row["after_execution"])]
        candidates = pgast.record(row["handler_evidence_by_check"])
        assert set(candidates) == {order.text_value(check) for check in checks}
        for check in checks:
            name = order.text_value(check)
            assert name in contracts
            evidence = pgast.record(candidates[name])
            assert evidence["validation_status"] == "not_run" and evidence["step_support_attested"] is False
            assert pgast.array(evidence["candidate_refs"])
            assert all(order.text_value(reference) in handlers for reference in pgast.array(evidence["candidate_refs"]))
        if row["object_type"] in ("type", "view"):
            assert row["transferred_issues"] == ["catalog"]
            assert "resolve_all_body_dependencies" not in pgast.array(row["after_execution"])
    assert report["policy_counts_unchanged"] == policy["after"]
    assert report["body_requires_graph_complete"] is False


def test_handler_evidence_is_only_real_source_bytes_not_imported_implementation(report: dict[str, JsonValue]) -> None:
    """参数为报告；回读每个AST源码区间独立SHA，未把存在当handler支持，返回无；伪证据抛断言。"""
    handlers = pgast.record(report["handler_source_evidence"])
    assert len(handlers) == 25
    for value in handlers.values():
        row = pgast.record(value)
        raw = (_ROOT / order.text_value(row["path"])).read_bytes()
        start, end = pgast.array(row["source_byte_selector"])
        assert type(start) is int and type(end) is int
        selected = raw[start:end]
        assert len(selected) == row["bytes"] and sha256(selected).hexdigest() == row["sha256"]
        assert ("def " + order.text_value(row["symbol"]) + "(").encode() in selected
        assert row["validation_status"] == "not_run" and row["step_support_attested"] is False
    assert "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED" in (_ROOT / "utils/q60_post_create.py").read_text()


def test_extension_four_is_one_extension_two_constraints_and_one_barrier(report: dict[str, JsonValue]) -> None:
    """参数为报告；四条标签必须对应真实原语句且不捏造barrier SQL，返回无；误称四个扩展抛断言。"""
    rows = {order.text_value(row["id"]): row for row in order.rows(report, "extension_blockers")}
    assert set(rows) == {"a015:p0002", "a015:p0564", "a015:p0584", "barrier:p1-complete"}
    assert rows["a015:p0002"]["native_node"] == "CreateExtensionStmt"
    assert rows["a015:p0564"]["native_node"] == rows["a015:p0584"]["native_node"] == "AlterTableStmt"
    barrier = rows["barrier:p1-complete"]
    assert barrier["selected_sql"] is barrier["native_node"] is None
    assert pgast.record(barrier["source_reference"])["source"] is None
    assert len(pgast.array(barrier["requires"])) == 3372
    for row in rows.values():
        assert row["extension_authority_verified"] is False
        assert row["status"] == "unresolved" and row["validation_status"] == "not_run"


def test_replacement_thirteen_preserves_actual_creates_and_operation_order(report: dict[str, JsonValue]) -> None:
    """参数为报告；5显式替换/2后置同名creator/6先ALTER视图区别精确，返回无；把标签当旧物理对象抛断言。"""
    rows = order.rows(report, "replacement_blockers")
    assert len(rows) == 13
    assert sum(row["explicit_or_replace"] is True for row in rows) == 5
    for row in rows:
        assert row["replacement_handler_attested"] is False
        assert row["static_unresolved"] == ["replacement"]
        evidence = pgast.record(row["same_object_operation_evidence"])
        assert evidence["physical_old_object_verified"] is False
        assert pgast.array(evidence["all_declared_operations"])
        if row["object_type"] == "view":
            assert row["explicit_or_replace"] is False
            assert evidence["earlier_creators"] == evidence["later_creators"] == []
            earlier = order.rows(evidence, "earlier_noncreate_operations")
            assert len(earlier) == 1 and earlier[0]["native_node"] == "AlterTableStmt"
        if row["id"] in ("a025:s0001", "a025:s0004"):
            assert row["explicit_or_replace"] is False and evidence["earlier_creators"] == []
            assert len(order.rows(evidence, "later_creators")) == 1


def test_acl_and_generated_remain_blocked_despite_static_replay(report: dict[str, JsonValue]) -> None:
    """参数为报告；原25ACL与13生成阻断及authority否定均保留，返回无；由静态可验消除未决抛断言。"""
    cross = pgast.record(json.loads((_ROOT / audit._CROSS).read_bytes()))
    expected = {order.text_value(row["id"]): row for row in order.rows(cross, "entries")}
    acl = order.rows(report, "acl_blockers")
    assert len(acl) == len(expected) == 25
    for row in acl:
        assert row["original_cross_entry"] == expected[order.text_value(row["id"])]
        assert row["unresolved_retained"] is True and row["authority_verified"] is False
        assert row["status"] == "blocked" and row["validation_status"] == "not_run"
    generated = order.rows(report, "generated_blockers")
    assert len(generated) == 13
    assert Counter(order.text_value(row["source"]) for row in generated) == {audit.generated._MATRIX: 11, audit.generated._F2: 2}
    for row in generated:
        assert row["status"] == "blocked" and row["static_unresolved"] == ["generated"]
        assert row["unresolved_retained"] is True and row["runtime_validation_status"] == "not_run"
        assert pgast.record(row["source_specification_not_sql"])["selector_space"] == "source_json_specification_not_sql"
        scan = pgast.record(row["static_body_scan"])
        assert scan["language"] == "sql" and scan["sql_fragment_count"] == 1
        assert scan["parse_statuses"] == ["parsed"] and scan["binding_status"] == "runtime_binding_not_verified"


def test_frozen_manifest_reproduces_without_altering_independent_pins(report: dict[str, JsonValue]) -> None:
    """参数为来源重算报告；新报告与独立固定v5/旧输入一致，返回无；自我采样或源漂移抛断言。"""
    raw = (_ROOT / audit._V5_REPORT).read_bytes()
    assert sha256(raw).hexdigest() == audit.v5_pins.REPORT_SHA256
    assert raw == order.render_order(report).encode()
    assert audit.validate_report(raw, _ROOT) == report
    assert pgast.record(report["policy"])["sha256"] == "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"
    for pin in order.rows(report, "input_pins"):
        actual = (_ROOT / order.text_value(pin["path"])).read_bytes()
        assert len(actual) == pin["bytes"] and sha256(actual).hexdigest() == pin["sha256"]
    for flag in ("database_access", "sql_executed", "installable", "runtime_execution_authorized"):
        assert report[flag] is False
    assert report["runtime_validation_status"] == "not_run"
    assert pgast.record(report["counts"])["runtime_verified_steps"] == 0


@pytest.mark.parametrize("field", ("pending_steps", "extension_blockers", "replacement_blockers", "acl_blockers",
    "generated_blockers", "runtime_validation_status", "installable", "body_requires_graph_complete",
    "source_pin_changes", "source_pin_additions", "historical_snapshots"))
def test_any_report_omission_or_validation_claim_is_rejected(report: dict[str, JsonValue], field: str) -> None:
    """参数为正确报告和变异字段；任何删项或假验收都被报告硬pin拒绝，返回无；误接纳抛断言。"""
    changed = dict(report)
    changed[field] = "ran" if field == "runtime_validation_status" else True if field in ("installable", "body_requires_graph_complete") else []
    with pytest.raises(ValueError, match="Q60_OBLIGATION_REPORT_PIN_DRIFT"):
        audit.validate_report(order.render_order(changed).encode(), _ROOT)


def _mutated_read(path: Path, *, relative: str) -> bytes:
    """参数为真实路径及待变异相对路径；返回仅内存中单字节改变的原数据，不写文件；读取失败抛OSError。"""
    raw = _READ_BYTES(path)
    return raw[:-1] + bytes((raw[-1] ^ 1,)) if path.as_posix().endswith(relative) else raw


@pytest.mark.parametrize("relative", tuple(audit._V4_INPUT_PINS))
def test_input_or_handler_single_byte_drift_is_rejected_before_recomputation(relative: str) -> None:
    """参数为输入层路径；在内存翻转一字节且不改仓库，返回无；源或handler漂移漏拒绝抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_mutated_read, relative=relative)):
        with pytest.raises(ValueError, match="Q60_OBLIGATION_INPUT_DRIFT"):
            audit.build_report(_ROOT)


def test_cli_prints_or_validates_only_static_manifest(report: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为真实报告与输出；CLI打印或核对JSON不宣称runtime，返回无；输出假验收抛断言。"""
    with patch.object(audit, "validate_report", return_value=report):
        assert audit.main(["--root", str(_ROOT)]) == 0
    counts = pgast.record(json.loads(capsys.readouterr().out))
    assert counts["runtime_verified_steps"] == 0 and counts["runtime_obligations_pending"] == 767
    with patch.object(audit, "build_report", return_value=report):
        assert audit.main(["--root", str(_ROOT), "--print-report"]) == 0
    assert pgast.record(json.loads(capsys.readouterr().out))["runtime_validation_status"] == "not_run"


def _snapshot_only_read(path: Path) -> bytes:
    """参数为读路径；只允许读取历史snapshot而非当前输入源码，返回原字节；越界抛断言。"""
    if path.as_posix().endswith(tuple(audit._V4_INPUT_PINS)):
        raise AssertionError("历史snapshot验证不要求当前文件匹配已过期源码pin")
    return _READ_BYTES(path)


@pytest.mark.parametrize("version", (1, 2))
def test_historical_validation_is_snapshot_only_not_current_source_replay(version: int) -> None:
    """参数为历史版本；独立pin不读取当前源码，返回无；混淆历史/当前抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=_snapshot_only_read):
        historical = audit.validate_historical_snapshot(_ROOT, version=version)
    path = audit._HISTORICAL_REPORTS[version]
    raw = (_ROOT / path).read_bytes()
    assert sha256(raw).hexdigest() == audit._HISTORICAL_ARTIFACTS[path][1]
    assert historical["format"] == "DAYU_Q60_RUNTIME_OBLIGATIONS_V" + str(version)
    old = {order.text_value(row["path"]): row for row in order.rows(historical, "input_pins")}
    assert old["utils/q60_order_runtime.py"]["bytes"] == (7011 if version == 1 else 7370)
    assert old["utils/run_q60_ordered_prefix.py"]["bytes"] == (10670 if version == 1 else 17880)


def test_v3_refreshes_explicit_task4_pins_and_no_obligation_or_runtime_result() -> None:
    """参数为v3；仅七份明确task4来源从v2升级且原因齐，767义务未运行；批量刷新抛断言。"""
    report = audit.validate_historical_snapshot(_ROOT, version=3)
    assert report["format"] == "DAYU_Q60_RUNTIME_OBLIGATIONS_V3"
    changes = {order.text_value(row["path"]): row for row in order.rows(report, "source_pin_changes")}
    expected = {
        "utils/run_q60_ordered_prefix.py": (18377, "f12c289982d035d9d11c13938cc1a58b800d42320705a88b94fc14683b6d3e6f"),
        "utils/run_q60_creation_slice.py": (16666, "3aee80a6c973f87311f8c636366cf14236e08d9670dc6e4e9147c3497bcc1856"),
        "utils/q60_post_create.py": (33924, "f26efa1251b4d376d364c30b4f20c959d713a8016b43d4142e793ef7b1da8fdb"),
        "utils/q60_function_post_create.py": (2472, "06d113851c08f8fca2b3f92c131f9d20d450b9591d3688dd732e86703e093a37"),
        "utils/q60_table_post_create.py": (30395, "ff4d6dbdce8fa696c0e99ffc642a24483fc74949d5e7fddbffcd6cc4704bb6ec"),
        "utils/q60_type_view.py": (40703, "a0644660bf10f909b77db0732266b22ee56a38bdf736a8ac78326fb8711d4b2a"),
        "utils/q60_alter_post_create.py": (27881, "83361bc3233d6715e8e61a68916e03a045a31789856e46fcf71f8055ec4a502d"),
    }
    assert set(changes) == set(expected)
    previous = audit.validate_historical_snapshot(_ROOT, version=2)
    old_pins = {order.text_value(row["path"]): row for row in order.rows(previous, "input_pins")}
    for path, (size, digest) in expected.items():
        assert changes[path]["old"] == {key: old_pins[path][key] for key in ("bytes", "sha256")}
        assert changes[path]["new"] == {"bytes": size, "sha256": digest}
    assert changes["utils/run_q60_ordered_prefix.py"]["old"] == {"bytes": 17880, "sha256": "aec15316a972b8caa6b9cf1201269db7551fe45581305f94057de5c924d0ae63"}
    historical = audit.validate_historical_snapshot(_ROOT)
    for key in ("counts", "pending_steps", "extension_blockers", "replacement_blockers", "acl_blockers", "generated_blockers", "selected_asset_pins"):
        assert report[key] == historical[key]
    for path, pin in audit._PREVIOUS_INPUT_PINS.items():
        if path not in changes:
            assert audit._V3_INPUT_PINS[path] == pin
    assert len(set(audit._PREVIOUS_INPUT_PINS) - set(changes)) == 21
    for change in changes.values():
        assert order.text_value(change["reason"])
        assert set(pgast.record(change["handler_evidence_before"])) == set(pgast.record(change["handler_evidence_after"]))
    assert pgast.record(report["counts"])["runtime_obligations_pending"] == 767
    assert report["runtime_validation_status"] == "not_run" and report["new_runtime_dependency_closure_verified"] is False
    assert report["runtime_handler_execution_verified"] is False
    assert report["counts_scope"] == "historical_creation_policy_v2_base_not_current_graph_or_pg_execution"


@pytest.mark.parametrize("relative", tuple(audit._HISTORICAL_ARTIFACTS))
def test_historical_snapshot_and_readme_single_byte_drift_still_rejected(relative: str) -> None:
    """参数为历史产物路径；单字节变更不得被当作新历史收养，返回无；漏拒绝抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_mutated_read, relative=relative)):
        with pytest.raises(ValueError, match="Q60_OBLIGATION_HISTORICAL_PIN_DRIFT"):
            audit.validate_historical_snapshot(_ROOT, version=4 if "v4" in relative else 3 if "v3" in relative else 2 if "v2" in relative else 1)


def test_native_check_sources_are_first_pins_not_fabricated_historical_updates() -> None:
    """参数为v3；六份native来源首次pin必须明示旧证据缺位且未运行，返回无；伪造旧pin或闭包抛断言。"""
    report = audit.validate_historical_snapshot(_ROOT, version=3)
    additions = order.rows(report, "source_pin_additions")
    expected = {"utils/q60_constraint_post_create.py", "utils/q60_native_check.py",
        "utils/q60_check_binding_catalog.py", "utils/q60_pg_node_tree.py",
        "utils/q60_sql_expression.py", "utils/q60_expression_columns.py"}
    assert len(additions) == len(expected) == 6
    assert {order.text_value(row["path"]) for row in additions} == expected
    assert not expected & set(audit._PREVIOUS_INPUT_PINS)
    for row in additions:
        assert row["old"] is None and row["previously_pinned"] is False
        assert row["validation_status"] == "not_run" and order.text_value(row["reason"])
        raw = (_ROOT / order.text_value(row["path"])).read_bytes()
        assert row["new"] == {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}
    assert len(order.rows(report, "input_pins")) == 34
    assert report["new_runtime_dependency_closure_verified"] is False


def test_historical_source_update_chain_is_retained_separately() -> None:
    """参数为v3；v2两项旧更新保留于原snapshot而非本轮冒领，返回无；回退比较基准抛断言。"""
    report = audit.validate_historical_snapshot(_ROOT, version=3)
    previous = audit.validate_historical_snapshot(_ROOT, version=2)
    assert {order.text_value(row["path"]) for row in order.rows(previous, "source_pin_changes")} == {
        "utils/q60_order_runtime.py", "utils/run_q60_ordered_prefix.py"}
    assert pgast.record(report["historical_snapshot"])["path"] == audit._PREVIOUS_REPORT
    assert {order.text_value(row["path"]) for row in order.rows(report, "historical_snapshots")} == {audit._HISTORICAL_REPORTS[version] for version in (1, 2)}
    assert all(row["old_handler_pins_required_to_match_current_files"] is False
               for row in order.rows(report, "historical_snapshots"))


@pytest.mark.parametrize("version", (0, 5, True))
def test_unknown_historical_version_is_rejected(version: int) -> None:
    """参数为未知版本或布尔；历史校验拒绝隐式选版，返回无；误接纳抛断言。"""
    with pytest.raises(ValueError, match="Q60_OBLIGATION_HISTORICAL_VERSION_INVALID"):
        audit.validate_historical_snapshot(_ROOT, version=version)


@pytest.mark.parametrize("relative", ("utils/q60_order_runtime.py", "utils/check_q60_creation_policy.py"))
def test_unlisted_pin_update_is_not_silently_adopted(relative: str) -> None:
    """参数为未获本轮修改的来源；即使替换硬pin常量也拒绝，返回无；静默采样抛断言。"""
    changed = dict(audit._V5_INPUT_PINS)
    size, digest = changed[relative]
    changed[relative] = (size + 1, digest)
    with patch.object(audit, "_V5_INPUT_PINS", changed):
        with pytest.raises(ValueError, match="Q60_OBLIGATION_UNAUTHORIZED_PIN_UPDATE"):
            audit.build_report(_ROOT)


def test_default_cli_really_validates_v5_without_mocked_report() -> None:
    """参数无；独立进程运行真实默认CLI核v5且禁网络，返回无；旧默认、漂移或假运行声明抛断言。"""
    command = "from unittest.mock import patch; from utils.audit_q60_pending_obligations import main; " + (
        "denial=AssertionError('pending CLI禁止网络/PG'); "
        "\nwith patch('socket.socket',side_effect=denial),patch('socket.create_connection',side_effect=denial): "
        "raise SystemExit(main())"
    )
    result = subprocess.run([sys.executable, "-B", "-c", command], cwd=_ROOT, text=True, capture_output=True,
                            check=False, timeout=90)
    assert result.returncode == 0, result.stderr
    counts = pgast.record(json.loads(result.stdout))
    assert counts["runtime_obligations_pending"] == 767 and counts["unresolved_total_retained"] == 100
    assert counts["runtime_verified_steps"] == 0


def test_v3_snapshot_keeps_bytes_and_integrity_declaration_without_source_replay() -> None:
    """参数无；返回无；历史 v3 身份或完整性声明缺失、读取当前源时抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=_snapshot_only_read):
        historical = audit.validate_historical_snapshot(_ROOT, version=3)
    raw = (_ROOT / audit._V3_REPORT).read_bytes()
    assert len(raw) == 4214368
    assert sha256(raw).hexdigest() == "596fe83c1031351e2fb0646ad59eb2ded5e5a93ffb258e2a8301a16957cd40cb"
    declaration = (_ROOT / audit._DIRECTORY / "runtime-obligations-v3-README.md").read_text()
    assert "完整性声明" in declaration and "4214368" in declaration
    assert sha256(raw).hexdigest() in declaration
    assert historical["format"] == "DAYU_Q60_RUNTIME_OBLIGATIONS_V3"


def test_v4_preserves_all_v3_inputs_and_records_exact_successors() -> None:
    """参数为 v4 重算；返回无；遗漏旧输入、变更来源、独立 pin 或历史关系时抛断言。"""
    report = audit.validate_historical_snapshot(_ROOT, version=4)
    assert report["format"] == "DAYU_Q60_RUNTIME_OBLIGATIONS_V4"
    old = audit.validate_historical_snapshot(_ROOT, version=3)
    old_pins = {order.text_value(row["path"]): row for row in order.rows(old, "input_pins")}
    new_pins = {order.text_value(row["path"]): row for row in order.rows(report, "input_pins")}
    changes = {order.text_value(row["path"]): row for row in order.rows(report, "source_pin_changes")}
    assert set(changes) == {"utils/q60_post_create.py", "utils/run_q60_creation_slice.py",
                            "utils/run_q60_ordered_prefix.py", "utils/q60_schema_post_create.py",
                            "utils/audit_q60_pending_obligations.py"}
    assert set(new_pins) == set(old_pins) | {"utils/q60_schema_post_create.py", "utils/audit_q60_pending_obligations.py"}
    for path, pin in old_pins.items():
        if path in changes:
            assert changes[path]["old"] == {key: pin[key] for key in ("bytes", "sha256")}
        else:
            assert new_pins[path] == pin
    for path, change in changes.items():
        assert change["new"] == {key: new_pins[path][key] for key in ("bytes", "sha256")}
        assert order.text_value(change["reason"])
        assert set(pgast.record(change["handler_evidence_before"])) == set(pgast.record(change["handler_evidence_after"]))
    assert changes["utils/q60_schema_post_create.py"]["old"] is None
    assert pgast.record(report["historical_snapshot"])["path"] == audit._V3_REPORT
    assert {order.text_value(row["path"]) for row in order.rows(report, "historical_snapshots")} == {path for version, path in audit._HISTORICAL_REPORTS.items() if version < 4}
    for key in ("counts", "pending_steps", "extension_blockers", "replacement_blockers", "acl_blockers", "generated_blockers", "selected_asset_pins"):
        assert report[key] == old[key]
