"""固定25个DO的纯静态原生PL/SQL分类、有限展开、源身份及不可执行边界测试。"""

from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_unparsed_surgery as audit
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回真实固定来源的全部调查模型；漂移抛异常，socket/数据库导入抛断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("静态盘点禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("静态盘点禁止网络")
    ):
        result = audit.build_inventory(_ROOT)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration."))
                   for name in set(sys.modules) - before)
    return result


def test_all_45_and_exact_22_plus_3_are_classified(expected: dict[str, JsonValue]) -> None:
    """参数为完整模型；返回无；遗漏未解析项、标签混同或把动态DDL当no-op时抛断言。"""
    assert expected["counts"] == {"fixed_unparsed": 45, "modeled_do": 25, "outside_slice": 20,
        "labels": {"install": 22, "source_locks": 1, "compose": 1, "attach": 1},
        "classifications": {"assertion_only_syntax": 14, "create_always_triggers": 2,
            "derive_function_from_definition": 1, "derive_functions_from_prosrc": 2,
            "replace_existing_prosrc": 5, "replace_trigger_attachments": 1},
        "finite_dynamic_statement_counts": {"AlterOwnerStmt": 3, "AlterTableStmt": 44,
            "CreateFunctionStmt": 4, "CreateTrigStmt": 44, "DropStmt": 2, "GrantStmt": 3, "SelectStmt": 1},
        "unmodeled_records": 0, "mutating_blocks_pending_runtime": 11,
        "symbolic_fragment_records": 7, "fully_compiled_expected_catalog_rows": 0}
    assert len(order.rows(expected, "outside_slice")) == 20


def test_all_sources_selectors_and_both_native_trees_are_pinned(expected: dict[str, JsonValue]) -> None:
    """参数为模型；返回无；原源摘要/大小/原字节selector或原生PL树不符时抛断言。"""
    raw = (_ROOT / audit._BASE).read_bytes()
    assert sha256(raw).hexdigest() == audit._BASE_SHA
    for entry in order.rows(expected, "entries"):
        source = read_source(_ROOT, _ROOT.parent, order.text_value(entry["source"]))
        assert len(source) == entry["source_bytes"] and sha256(source).hexdigest() == entry["source_sha256"]
        left, right = pgast.array(entry["selector"])
        assert type(left) is int and type(right) is int
        selected = source[left:right]
        assert sha256(selected).hexdigest() == entry["statement_sha256"]
        assert selected.decode() == entry["source_text"]
        assert pgast.parse_statement(selected) == entry["native_sql_ast"]
        assert isinstance(entry["native_plpgsql_ast"], list)
        assert entry["direct_pg_proc_updates"] == 0


def test_trigger_batches_preserve_exact_create_drop_and_always_sets(expected: dict[str, JsonValue]) -> None:
    """参数为模型；返回无；漏展开有限表/嵌套动作循环或忽略DROP/ALWAYS/WHEN/列时抛断言。"""
    entries = {order.text_value(entry["id"]): entry for entry in order.rows(expected, "entries")}
    assert entries["a102:s0008"]["dynamic_statement_counts"] == {"CreateTrigStmt": 7, "AlterTableStmt": 7}
    assert entries["a075:s0031"]["dynamic_statement_counts"] == {"CreateTrigStmt": 29, "AlterTableStmt": 29}
    assert entries["a114:s0018"]["dynamic_statement_counts"] == {"DropStmt": 2, "CreateTrigStmt": 8, "AlterTableStmt": 8}
    created = [pgast.record(row["ddl"]) for row in order.rows(entries["a114:s0018"], "dynamic_operations")
               if isinstance(row["ddl"], dict) and row["ddl"]["statement_tag"] == "CreateTrigStmt"]
    assert len(created) == 8 and len({(row["relation"], row["name"]) for row in created}) == 8
    assert all(row["when"] is not None and row["expected_enabled"] == "A" for row in created)


def test_in_place_targets_identify_public_entry_and_claim_gate_risks(expected: dict[str, JsonValue]) -> None:
    """参数为模型；返回无；实际原函数目标/租约入口被遗漏，或静态名字被当作授权时抛断言。"""
    entries = {order.text_value(entry["id"]): entry for entry in order.rows(expected, "entries")}
    assert "dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)" in pgast.array(entries["a035:s0008"]["existing_definition_targets"])
    assert "dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)" in pgast.array(entries["a052:s0011"]["existing_definition_targets"])
    assert "dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)" in pgast.array(entries["a121:s0006"]["existing_definition_targets"])
    assert len(pgast.array(entries["a125:s0001"]["existing_definition_targets"])) == 3
    assert "dayu_platform._read_brief_threshold_observations_v1(dayu_platform.common_outcome_snapshots)" in pgast.array(entries["a108:s0001"]["existing_definition_targets"])
    for entry in entries.values():
        assert entry["arc_dependency_closure_verified"] is False
        assert entry["execution_authorized"] is False
        assert entry["runtime_handler_status"] == "not_implemented"


def test_source_replacements_and_control_flow_are_not_after_samples(expected: dict[str, JsonValue]) -> None:
    """参数为模型；返回无；old/new片段、CASE原生分支或源摘要被覆盖/删除时抛断言。"""
    entries = {order.text_value(entry["id"]): entry for entry in order.rows(expected, "entries")}
    for identity in ("a035:s0008", "a052:s0011", "a110:s0027", "a121:s0006", "a125:s0001", "a108:s0001"):
        assert order.rows(entries[identity], "replacement_sites")
        assert entries[identity]["source_sha256_literals"]
        contract = pgast.record(entries[identity]["expected_contract"])
        assert contract["expected_origin"] == "authorized before image + exact original source control flow and literals, never after"
        assert pgast.array(contract["required_pg_proc_fields"]) == list(audit._PROC_FIELDS)
    assert any(tag == "PLpgSQL_stmt_case" for _path, tag, _body in audit._walk(entries["a110:s0027"]["native_plpgsql_ast"]))
    assert any("installed_sha256:=" in order.text_value(row["query"]) for row in order.rows(entries["a125:s0001"], "queries"))


def test_expected_replacement_validates_before_and_after_hashes_without_database() -> None:
    """参数无；返回无；非原生replace语义、前驱漂移、错误后像或顺序误算未被拒绝时抛断言。"""
    before = "BEGIN old; old; END;"
    after = "BEGIN new; new; END;"
    assert audit.apply_expected_replacements(before, sha256(before.encode()).hexdigest(), sha256(after.encode()).hexdigest(),
        (("old", "new"), ("", "must-not-be-inserted"))) == after
    with pytest.raises(ValueError, match="Q60_SURGERY_PREDECESSOR_BODY_DRIFT"):
        audit.apply_expected_replacements(before + " ", sha256(before.encode()).hexdigest(), sha256(after.encode()).hexdigest(), (("old", "new"),))
    with pytest.raises(ValueError, match="Q60_SURGERY_EXPECTED_BODY_HASH_MISMATCH"):
        audit.apply_expected_replacements(before, sha256(before.encode()).hexdigest(), sha256(after.encode()).hexdigest(), (("old", "wrong"),))


def test_clone_phase_does_not_borrow_future_owner_or_acl(expected: dict[str, JsonValue]) -> None:
    """参数为完整模型；返回无；克隆被当作原对象no-op或偷用未来ALTER/ACL作当前期望时抛断言。"""
    entries = {order.text_value(entry["id"]): entry for entry in order.rows(expected, "entries")}
    assert entries["a042:s0001"]["dynamic_statement_counts"] == {"CreateFunctionStmt": 1}
    assert entries["a043:s0001"]["dynamic_statement_counts"] == {"CreateFunctionStmt": 3, "AlterOwnerStmt": 3, "GrantStmt": 3}
    assert entries["a108:s0001"]["classification"] == "derive_function_from_definition"
    for identity in ("a042:s0001", "a108:s0001"):
        contract = pgast.record(entries[identity]["expected_contract"])
        assert "do not borrow later ALTER/REVOKE" in order.text_value(contract["new_function_phase_owner_acl"])


def test_no_runtime_admission_or_completed_handler_is_claimed(expected: dict[str, JsonValue]) -> None:
    """参数为模型；返回无；零解析缺口被冒充执行/授权/处理器完成时抛断言。"""
    assert expected["sql_executed"] is expected["database_access"] is expected["execution_authorized"] is False
    assert expected["runtime_handlers_implemented"] == 0
    for entry in order.rows(expected, "entries"):
        assert entry["runtime_validation_status"] == "not_run"
        assert pgast.array(entry["blockers"])
        for operation in order.rows(entry, "dynamic_operations"):
            assert operation["preview_not_executable"] is True


def test_unresolved_fragments_remain_explicit_despite_successful_native_parsing(expected: dict[str, JsonValue]) -> None:
    """参数为源码模型；返回无；原生解析成功后把未编译的控制流/前驱改段隐去时抛断言。"""
    pending = {order.text_value(row["id"]): len(pgast.array(row["pending_fragment_sites"]))
               for row in order.rows(expected, "entries") if row["pending_fragment_sites"]}
    assert pending == {"a108:s0001": 2, "a110:s0027": 4, "a121:s0006": 1}
    assert "not unresolved expected-body compilation" in order.text_value(expected["scope_note"])


def test_malformed_or_non_do_is_never_adopted() -> None:
    """参数无；返回无；任意普通SQL被伪装DO模型接纳时抛断言。"""
    with pytest.raises(ValueError, match="Q60_SURGERY_DO_REQUIRED"):
        audit.model_source(b"SELECT 1;", "install")


def test_base_drift_is_rejected(tmp_path: Path) -> None:
    """参数为临时根；返回无；固定基线改变后仍出具清单时抛断言，不修改真实产物。"""
    base = tmp_path / audit._BASE
    base.parent.mkdir(parents=True)
    base.write_bytes(b"forged")
    with pytest.raises(ValueError, match="Q60_SURGERY_BASE_DRIFT"):
        audit.build_inventory(tmp_path)


def test_cli_only_prints_reproducible_json(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为真实模型及捕获器；返回无；CLI偷偷写文件、执行SQL或输出不可读产物时抛断言。"""
    with patch.object(audit, "build_inventory", return_value=expected), patch.object(sys, "argv", ["audit-surgery"]), patch.object(
        Path, "write_text", side_effect=AssertionError("只能stdout")
    ), patch.object(Path, "write_bytes", side_effect=AssertionError("只能stdout")):
        audit.main()
    actual: JsonValue = json.loads(capsys.readouterr().out)
    assert actual == expected
