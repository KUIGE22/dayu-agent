"""同一原real-I根内的17类CHECK/负例分析；打印完整矩阵后全根恢复，不宣称比较器安全或安装通过。"""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import time

import pytest
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_post_create_policy import _source
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import audit_q60_expression_inventory as inventory
from utils import check_q60_install_order as order
from utils import q60_check_normalization_matrix as matrix
from utils import q60_constraint_post_create as constraints
from utils import q60_table_post_create as tables
from utils.q60_expression_columns import read_expression_columns
from utils.q60_pg16_ast import array, record

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_METRICS = "dayu_platform.assessment_calibration_metrics"
_BRIEF = "dayu_platform.human_decision_brief_inputs"
_SOURCE_PINS = {
    "a015:p0061": "c4ff8f2cd33ea2263c33e4f4bd35e8bd98d401113cb41f26e72669fcac3ebbde",
    "a015:p0070": "1e55f2d923ff12cd848e7639e91cfaa66f62b06645ad4dc913677661a569830e",
    "a015:p1607": "10df662386f68a4e6ad881f3b8c84d4fd114f1fb4ea5c300fe973c6f57fe5322",
}
_N98 = "99999999999999999999999999999999999998"
_N99 = "99999999999999999999999999999999999999"
_QUIET_SECONDS = 30.0
_POLL_SECONDS = 0.1


@dataclass(frozen=True)
class AnalysisCase:
    """仅测试端的有限临时CHECK表达式及负例；不是生产规则或固定迁移原件。"""

    rule_id: str
    source: str
    negative: str


_CASES = (
    AnalysisCase("direct_column_exact_typmod", "weighted_error_sum_ppm::numeric(38,0) >= 0", "weighted_error_sum_ppm::numeric(38,2) >= 0"),
    AnalysisCase("direct_column_different_typmod", "weighted_error_sum_ppm::numeric(38,2) >= 0", "weighted_error_sum_ppm::numeric(38,0) >= 0"),
    AnalysisCase("noncolumn_cast_with_typmod", "(weighted_error_sum_ppm + 0)::numeric(38,0) >= 0", "(weighted_error_sum_ppm + 0) >= 0"),
    AnalysisCase("noncolumn_cast_without_typmod", "(weighted_error_sum_ppm + 0)::numeric >= 0", "(weighted_error_sum_ppm + 0) >= 0"),
    AnalysisCase("implicit_text_cast", "metric_code = 'CALIBRATION_ERROR_PPM'", "metric_code = 'OTHER'"),
    AnalysisCase("numeric_constant_completion", "weighted_error_sum_ppm <= 1000000", "weighted_error_sum_ppm <= 1000001"),
    AnalysisCase("large_positive_bigint_literal", "denominator_count <= 2147483648", "denominator_count <= 2147483649"),
    AnalysisCase("in_not_in_and_singleton", "metric_code IN ('A','B') AND metric_code NOT IN ('D','E') AND metric_code IN ('A') AND metric_code NOT IN ('B')", "metric_code IN ('A','C') AND metric_code NOT IN ('D','E') AND metric_code IN ('A') AND metric_code NOT IN ('C')"),
    AnalysisCase("between_not_between_symmetric", "metric_value_ppm BETWEEN 0 AND 1000000 AND metric_value_ppm NOT BETWEEN -2 AND -1 AND metric_value_ppm BETWEEN SYMMETRIC 0 AND 1000000", "metric_value_ppm BETWEEN 0 AND 999999 AND metric_value_ppm NOT BETWEEN -2 AND -1 AND metric_value_ppm BETWEEN SYMMETRIC 0 AND 999999"),
    AnalysisCase("same_boolean_parentheses", "((denominator_count > 0 AND numerator_count > 0) AND metric_value_ppm > 0) OR (weighted_error_sum_ppm > 0 OR numerator_count IS NULL)", "((denominator_count > 0 OR numerator_count > 0) AND metric_value_ppm > 0) OR (weighted_error_sum_ppm > 0 OR numerator_count IS NULL)"),
    AnalysisCase("arithmetic_parentheses", "(numerator_count + denominator_count) * 2 >= 0", "numerator_count + denominator_count * 2 >= 0"),
    AnalysisCase("case_typed_null", "CASE WHEN denominator_count = 0 THEN NULL::integer ELSE metric_value_ppm END IS NULL", "CASE WHEN denominator_count = 0 THEN 0::integer ELSE metric_value_ppm END IS NULL"),
    AnalysisCase("is_distinct", "metric_value_ppm IS DISTINCT FROM NULL::integer", "metric_value_ppm IS NOT DISTINCT FROM NULL::integer"),
    AnalysisCase("collate_c_posix", 'metric_code COLLATE "C" = \'A\' COLLATE "C"', 'metric_code COLLATE "POSIX" = \'A\' COLLATE "POSIX"'),
    AnalysisCase("pg_catalog_and_native_alias", "weighted_error_sum_ppm::pg_catalog.numeric(38,0) >= CAST(0 AS decimal) AND denominator_count::pg_catalog.int8 >= CAST(0 AS bigint)", "weighted_error_sum_ppm::pg_catalog.numeric(38,0) >= CAST(1 AS decimal) AND denominator_count::pg_catalog.int8 >= CAST(1 AS bigint)"),
    AnalysisCase("numeric_38_digit_collision", "weighted_error_sum_ppm <= " + _N98, "weighted_error_sum_ppm <= " + _N99),
)


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为本模块独占原I；返回无；仅关闭自身临时集群autovacuum并等零worker，超时抛异常，不删任何快照字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _QUIET_SECONDS
        while conn.exec_driver_sql("SELECT current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_MATRIX_CLUSTER_NOT_QUIET")
            time.sleep(_POLL_SECONDS)


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为原real-I；返回原锁及严格M3准入下全目录/TOAST/依赖/历史；准入或查询失败传播异常。"""
    with state.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        require_human_session_schema(conn, witness)
        return tables.capture_table_catalog(conn, witness)


def _pinned(identity: str) -> bytes:
    """参数为三份独立pin之一；返回复核固定base、完整源和selector的原字节；任何漂移抛断言。"""
    source, digest, _ = _source(identity)
    assert digest == _SOURCE_PINS[identity] == sha256(source).hexdigest()
    return source


def _json_rows(value: JsonValue) -> tuple[dict[str, JsonValue], ...]:
    """参数为PG JSON文本；返回严格行对象元组；文本/数组/对象形状异常抛断言或ValueError。"""
    assert isinstance(value, str)
    document: JsonValue = json.loads(value)
    return tuple(record(row) for row in array(document))


def _operator_catalog(conn: Connection, conbin: str) -> tuple[dict[str, JsonValue], ...]:
    """参数为同根连接及真实conbin；返回实际opno参数/实现函数目录并校对opfuncid；目录缺项或不一致抛断言。"""
    pairs = {(int(found[1]), int(found[2])) for found in re.finditer(r":opno\s+(\d+)\s+:opfuncid\s+(\d+)", conbin)}
    opnos = {int(value) for value in re.findall(r":opno\s+(\d+)", conbin)}
    assert opnos == {identity for identity, _ in pairs}
    raw: JsonValue = conn.exec_driver_sql("""SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'opno',o.oid::bigint,'schema',n.nspname,'name',o.oprname,
        'left_type_oid',o.oprleft::bigint,'right_type_oid',o.oprright::bigint,
        'left_type',pg_catalog.format_type(o.oprleft,NULL),'right_type',pg_catalog.format_type(o.oprright,NULL),
        'function_oid',p.oid::bigint,'implementation',p.oid::regprocedure::text,
        'operator_catalog',to_jsonb(o),'function_catalog',to_jsonb(p)) ORDER BY o.oid),'[]'::jsonb)::text
        FROM pg_catalog.pg_operator o JOIN pg_catalog.pg_namespace n ON n.oid=o.oprnamespace
        JOIN pg_catalog.pg_proc p ON p.oid=o.oprcode WHERE o.oid=ANY(%s::oid[])""", (sorted(opnos),)).scalar_one()
    rows = _json_rows(raw)
    assert {(row["opno"], row["function_oid"]) for row in rows} == pairs
    return rows


def _function_catalog(conn: Connection, conbin: str) -> tuple[dict[str, JsonValue], ...]:
    """参数为同根连接及conbin；返回全部funcid实际pg_proc；缺项抛断言，不将函数集合等同于完整表达式证明。"""
    identities = sorted({int(value) for value in re.findall(r":funcid\s+(\d+)", conbin)})
    raw: JsonValue = conn.exec_driver_sql("SELECT COALESCE(jsonb_agg(to_jsonb(p) ORDER BY p.oid),'[]'::jsonb)::text FROM pg_catalog.pg_proc p WHERE p.oid=ANY(%s::oid[])", (identities,)).scalar_one()
    rows = _json_rows(raw)
    assert {int(str(row["oid"])) for row in rows} == set(identities)
    return rows


def _var_catalog(conn: Connection, relation: int, conbin: str) -> tuple[dict[str, JsonValue], ...]:
    """参数为原表OID及实际conbin；返回全部Var属性类型目录并与varattno/vartype逐一对应；不符抛断言。"""
    pairs = {(int(found[1]), int(found[2])) for found in re.finditer(r"\{VAR[^{}]*?:varattno\s+(\d+)\s+:vartype\s+(\d+)", conbin)}
    raw: JsonValue = conn.exec_driver_sql("""SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'attnum',a.attnum,'column',a.attname,'type_oid',a.atttypid::bigint,'typmod',a.atttypmod,
        'formatted_type',pg_catalog.format_type(a.atttypid,a.atttypmod),'catalog',to_jsonb(a)) ORDER BY a.attnum),'[]'::jsonb)::text
        FROM pg_catalog.pg_attribute a WHERE a.attrelid=%s::oid AND a.attnum=ANY(%s::int2[])""", (relation, sorted({number for number, _ in pairs}))).scalar_one()
    rows = _json_rows(raw)
    assert {(row["attnum"], row["type_oid"]) for row in rows} == pairs
    return rows


def _roundtrip(conn: Connection, source: bytes) -> tuple[int, matrix.CheckRoundtrip]:
    """参数为原根及原DDL/明确临时分析DDL；执行一次并返回真实关系OID和CHECK反解/绑定证据；原生错误或目录不符传播。"""
    declaration = constraints.compile_constraint_source(source)
    assert declaration.check is not None
    conn.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    row = conn.exec_driver_sql("SELECT conrelid::bigint,pg_catalog.pg_get_expr(conbin,conrelid,false),conbin::text FROM pg_catalog.pg_constraint WHERE conrelid=pg_catalog.to_regclass(%s) AND conname=%s", (declaration.relation, declaration.name)).one()
    relation: JsonValue = row[0]
    deparsed: JsonValue = row[1]
    conbin: JsonValue = row[2]
    assert type(relation) is int and isinstance(deparsed, str) and isinstance(conbin, str)
    return relation, matrix.CheckRoundtrip(declaration.check, deparsed, conbin, _operator_catalog(conn, conbin),
        _function_catalog(conn, conbin), _var_catalog(conn, relation, conbin))


def _temporary_check(relation: str, ordinal: int, side: str, expression: str) -> bytes:
    """参数为固定原表名、有限序号、正负方向及分析表达式；返回仅测试使用的临时DDL；无预期异常，不修改原件。"""
    return f"ALTER TABLE {relation} ADD CONSTRAINT q60_matrix_{ordinal:02d}_{side} CHECK ({expression});".encode()


def _corpus_summary() -> dict[str, JsonValue]:
    """参数无；返回固定全语料真实计数/全部节点形态统计及源钉；源漂移或1628/1922边界不符抛异常。"""
    corpus = inventory.build_inventory(_ROOT)
    expressions = order.rows(corpus, "expressions")
    checks = [expression for expression in expressions if expression["slot"] == "Constraint.raw_expr"]
    assert len(expressions) == 1922 and len(checks) == 1628
    forms: list[JsonValue] = [{key: value[key] for key in ("form", "expression_count", "node_occurrences")}
                            for value in order.rows(corpus, "forms")]
    return {"base": corpus["base"], "counts": corpus["counts"], "check_expression_count": len(checks),
        "node_counts": corpus["node_counts"], "forms": forms, "unparsed": corpus["unparsed"],
        "source_pins": corpus["source_pins"], "syntax_statistics_only": True}


def test_all_seventeen_classes_report_actual_roundtrips_risks_and_exact_root_restore(real_i: RealIState) -> None:
    """参数为原real-I；返回无；17行缺项、已知碰撞/负整数差异被隐瞒、目录绑定或全根恢复不符抛断言；pytest通过不代表比较器安全。"""
    corpus = _corpus_summary()
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    observed: list[matrix.CheckObservation] = []
    try:
        with real_i.engine.begin() as conn:
            witness = acquire_migration_lock(conn)
            require_human_session_schema(conn, witness)
            for identity in ("a015:p0061", "a015:p0070"):
                conn.exec_driver_sql(_pinned(identity).decode(), execution_options={"no_parameters": True})
            for ordinal, case in enumerate(_CASES, 1):
                relation, positive = _roundtrip(conn, _temporary_check(_METRICS, ordinal, "pos", case.source))
                other_relation, negative = _roundtrip(conn, _temporary_check(_METRICS, ordinal, "neg", case.negative))
                assert relation == other_relation
                columns = read_expression_columns(conn, relation)
                assert columns["weighted_error_sum_ppm"].formatted_type == "numeric(38,0)"
                distinct: bool | None = None
                if case.rule_id == "numeric_38_digit_collision":
                    value: JsonValue = conn.exec_driver_sql("SELECT %s::numeric <> %s::numeric", (_N98, _N99)).scalar_one()
                    assert value is True
                    distinct = True
                observed.append(matrix.CheckObservation(case.rule_id, positive, negative, columns,
                    {"kind": "bounded_analysis_example_not_install_step", "table_step": "a015:p0061", "table_sha256": _SOURCE_PINS["a015:p0061"],
                     "example_ordinal": ordinal, "source_expression_sha256": sha256(case.source.encode()).hexdigest()}, distinct))
            relation, positive = _roundtrip(conn, _pinned("a015:p1607"))
            negative_relation, negative = _roundtrip(conn, _temporary_check(_BRIEF, len(_CASES) + 1, "neg", "last_observed_event_ordinal >= -2"))
            assert relation == negative_relation and positive.source == "last_observed_event_ordinal >= -1"
            assert "'-1'::integer" in positive.deparsed
            columns = read_expression_columns(conn, relation)
            assert columns["last_observed_event_ordinal"].type_name == "int8"
            assert any(operator["left_type"] == "bigint" and operator["right_type"] == "integer" for operator in positive.operators)
            observed.append(matrix.CheckObservation("negative_integer_operator_width", positive, negative, columns,
                {"kind": "fixed_original_statement", "step": "a015:p1607", "sha256": _SOURCE_PINS["a015:p1607"],
                 "table_step": "a015:p0070", "table_sha256": _SOURCE_PINS["a015:p0070"]}))
            report = matrix.build_matrix(observed, corpus)
            conn.rollback()
    finally:
        restored = _snapshot(real_i)
        assert restored == original and real_i.anchor.read_bytes() == anchor
    report["root_rollback_exact"] = True
    report["retained_objects"] = 0
    report["baseline_catalog_sha256"] = sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()
    report["restored_catalog_sha256"] = sha256(json.dumps(restored, sort_keys=True).encode()).hexdigest()
    print("Q60_CHECK_NORMALIZATION_MATRIX " + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
    rows = {order.text_value(row["id"]): row for row in order.rows(report, "rows")}
    assert len(rows) == len(matrix.normalization_rules()) == 17
    assert rows["numeric_38_digit_collision"]["status"] == "unsafe_constant_collision"
    assert rows["numeric_38_digit_collision"]["source_negative_equal"] is True
    negative_integer = rows["negative_integer_operator_width"]
    assert negative_integer["status"] == "unsupported_deparse_shape"
    structures = record(negative_integer["current_canonical"])
    source = record(record(structures["source"])["structure"])
    actual = record(record(structures["deparsed"])["structure"])
    assert record(source["right"])["type"] == "int8" and record(actual["right"])["type"] == "int4"
    assert report["comparator_safety_proven"] is report["acceptance_receipt"] is report["installable"] is False
    assert all(row["handler_validation_status"] == "not_run" and row["handler_rejection_claimed"] is False for row in rows.values())
