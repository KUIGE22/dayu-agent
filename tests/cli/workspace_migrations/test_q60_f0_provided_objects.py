"""全源创建交集及独立固定 F0 tuple 来源的纯测试；不把封存实库观测重放当新运行或定义验收。"""

from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_f0_provided_objects as inventory
from utils.q60_object_reference_edges import ObjectKey, _creators
from utils.q60_pg16_ast import array, parse_statement, record

_ROOT = Path(__file__).resolve().parents[3]
_DIRECTORY = _ROOT / "docs/plans/q60-formal-20261125"
_READ_BYTES = Path.read_bytes
_GRAPH = ("body-order-native-check-v1.json", 39516291,
    "b8467c721f0f1cce55a1ab52a872af7aa06c63eddc9efa27e116844f6989191a")
_POLICY = ("install-order-native-check-v1.json", 17748524,
    "1ab92948fc04654f12dcdd4c4d6db037f553aad7797bc07dc3d748d02cc806a4")
_F0 = "dayu/investment/storage/migrations/_f0_outcome_schema.py"
_INDEX_SQL = ('CREATE INDEX "ix_q1_outcome_readback" ON "dayu_platform"."agent_run_outcome_commits" '
    'USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, '
    '"job_run_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, '
    '"correlation_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, '
    '"reserved_host_run_id" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST);')


@pytest.fixture(autouse=True)
def _no_database_or_network() -> Iterator[None]:
    """参数无；返回禁DB/网络上下文；调用任何被禁入口均抛 AssertionError，不启动容器。"""
    with (patch("psycopg.connect", side_effect=AssertionError("PURE_DATABASE_FORBIDDEN")),
          patch("psycopg.Connection.connect", side_effect=AssertionError("PURE_DATABASE_FORBIDDEN")),
          patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("PURE_DATABASE_FORBIDDEN")),
          patch("socket.create_connection", side_effect=AssertionError("PURE_NETWORK_FORBIDDEN")),
          patch("socket.socket.connect", side_effect=AssertionError("PURE_NETWORK_FORBIDDEN"))):
        yield


def _document(pin: tuple[str, int, str]) -> dict[str, JsonValue]:
    """参数为独立封存 pin；返回严格 JSON；长度/摘要/形状不符抛断言或 ValueError。"""
    name, size, digest = pin
    raw = (_DIRECTORY / name).read_bytes()
    assert len(raw) == size and sha256(raw).hexdigest() == digest
    value: JsonValue = json.loads(raw)
    return record(value)


@pytest.fixture(scope="module")
def graph() -> dict[str, JsonValue]:
    """参数无；返回固定 native 图及真实 I 历史观测；pin 漂移抛断言，不签发当前目录权威。"""
    return _document(_GRAPH)


@pytest.fixture(scope="module")
def policy() -> dict[str, JsonValue]:
    """参数无；返回固定6901源步骤策略；pin 漂移抛断言。"""
    return _document(_POLICY)


@pytest.fixture(scope="module")
def report(graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为固定图/策略；返回实际全源纯重算报告；任何源漂移传播 ValueError，不执行安装。"""
    return inventory.build_f0_provided_inventory(_ROOT, graph, policy)


@dataclass(frozen=True)
class _ReadMutation:
    """只在当前进程内替换指定读取值；不修改文件或影响其它 writer。"""

    target: Path
    raw: bytes

    def __call__(self, path: Path) -> bytes:
        """参数为实际读取路径；返回变异或未改原字节；文件系统读取错误原样传播。"""
        return self.raw if path == self.target else _READ_BYTES(path)


def _only_candidate(report: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为完整报告；返回唯一真实交集候选；数量或形状不符抛断言/ValueError。"""
    rows = array(report["rows"])
    assert len(rows) == 1
    return record(rows[0])


def test_full_native_sources_and_generated_actions_have_one_blocked_candidate(report: dict[str, JsonValue], graph: dict[str, JsonValue]) -> None:
    """参数为全源重算与历史图；返回无；CREATE/ALTER混淆、漏动作/别名或把存在当验证抛断言。"""
    counts = record(report["counts"])
    assert {key: counts[key] for key in ("source_steps", "scanned_statements", "generated_actions", "native_creators",
        "unique_creator_identities", "candidates", "definition_verified", "runtime_removed")} == {
            "source_steps": 6901, "scanned_statements": 6925, "generated_actions": 39,
            "native_creators": 4218, "unique_creator_identities": 4207, "candidates": 1,
            "definition_verified": 0, "runtime_removed": 0}
    row = _only_candidate(report)
    assert (row["id"], row["object"], row["kind"], row["name"]) == (
        "a015:p2443", "index:dayu_platform.ix_q1_outcome_readback", "index", "dayu_platform.ix_q1_outcome_readback")
    assert row["candidate_present"] is True
    assert row["status"] == "blocked_pending_f0_verification"
    for key in ("definition_verified", "catalog_verified", "source_provenance_verified", "runtime_removed"):
        assert row[key] is False
    assert report["authority_verified"] is report["definition_equality_proven"] is report["installable"] is report["live_acl_verified"] is False
    assert report["database_access"] is report["sql_executed"] is False
    assert report["hidden_DO_DDL_or_catalog_surgery_proven_absent"] is False
    assert report["recorded_inventory_matches_recomputed"] is True
    creators = [record(value) for value in array(report["creators"])]
    observed = Counter((row["kind"], row["name"], row["statement_id"]) for row in creators)
    original = Counter((row["kind"], row["name"], row["step_id"])
        for row in (record(value) for value in array(record(graph["reference_inventory"])["creators"])))
    assert observed == original
    actions = [record(value) for value in array(report["scanned_statements"])]
    generated = [row for row in actions if "#action:" in str(row["id"])]
    assert len(generated) == 39
    assert Counter(str(row["native_operation"]) for row in generated) == {
        "CreateFunctionStmt": 13, "AlterOwnerStmt": 13, "GrantStmt": 13}
    assert all(row["creator_count"] == 0 for row in actions if row["native_operation"] in ("AlterOwnerStmt", "GrantStmt"))
    unresolved = [record(value) for value in array(report["source_scope_unresolved"])]
    assert Counter(str(row["native_operation"]) for row in unresolved) == {"DoStmt": 30, "CreateExtensionStmt": 2}


def test_exact_original_sql_and_literal_selectors_have_independent_golden(report: dict[str, JsonValue]) -> None:
    """参数为重算报告；返回无；把 Python literal selector 冒充 SQL、元数据错位或字节漂移抛断言。"""
    row = _only_candidate(report)
    proof = record(row["f0_provenance"])
    assert proof == inventory.read_f0_index_provenance(_ROOT)
    assert proof["constant"] == "_Q01_DDL" and proof["tuple_index"] == 17
    assert proof["sql"] == _INDEX_SQL
    assert proof["sha256"] == "577ff5cb80b213941615b2cfb1b069b5f55e05938df3bdc499b68816e44d966f"
    assert record(proof["module"]) == {"path": _F0, "bytes": 12453,
        "sha256": "3064c5d55a26b2e5e6e624fd9fba0fbbcf0831d966d70bc33bdc9860bc07d204"}
    raw = (_ROOT / _F0).read_bytes()
    literal = record(proof["literal_reference"])
    selected = record(proof["source_reference"])
    assert literal["selector"] == [5324, 5686] and selected["selector"] == [5327, 5683]
    assert literal["coordinate_space"] == "python_source_utf8"
    assert selected["coordinate_space"] == "original_python_literal_sql_utf8"
    assert literal["line"] == selected["line"] == 47
    assert raw[5324:5686] == b'"""' + _INDEX_SQL.encode() + b'"""'
    assert raw[5327:5683] == _INDEX_SQL.encode()
    assert sha256(raw[5324:5686]).hexdigest() == literal["sha256"]
    assert sha256(raw[5327:5683]).hexdigest() == selected["sha256"] == proof["sha256"]
    assert proof["native_ast"] == parse_statement(_INDEX_SQL.encode())
    p1 = record(row["p1_statement"])
    sql = p1["sql"]
    assert isinstance(sql, str)
    assert sql.split("\n", 1)[1].strip() == _INDEX_SQL
    assert p1["sha256"] == record(row["p1_source"])["sha256"] == "df3d2e5cec6991ba4636b61cf4a307c619dacc4f3df93f04af0c798d8970d131"
    assert p1["native_ast"] == parse_statement(sql.encode())


def test_true_execution_chain_has_pinned_function_and_call_spans(report: dict[str, JsonValue]) -> None:
    """参数为重算报告；返回无；来源取自死字面量而非原 revision/upgrade/tuple 链或局部 selector 漂移抛断言。"""
    proof = record(_only_candidate(report)["f0_provenance"])
    chain = [record(value) for value in array(proof["execution_chain"])]
    assert [(row["function"], row["calls"]) for row in chain] == [
        ("upgrade", "upgrade"), ("F0AlembicOperation.upgrade", "apply_f0_upgrade_ddl"),
        ("apply_f0_upgrade_ddl", "install_f0_outcome_schema"), ("install_f0_outcome_schema", "exec_driver_sql")]
    for row in chain:
        for key in ("function_reference", "call_reference"):
            ref = record(row[key]);raw = (_ROOT / str(ref["source"])).read_bytes()
            bounds = array(ref["selector"]);start, end = bounds
            assert type(start) is int and type(end) is int
            assert len(raw) == ref["asset_bytes"] and sha256(raw).hexdigest() == ref["asset_sha256"]
            assert sha256(raw[start:end]).hexdigest() == ref["sha256"]
    final = record(chain[-1]["call_reference"])
    bounds = array(final["selector"]);start, end = bounds
    assert type(start) is int and type(end) is int
    assert (_ROOT / _F0).read_bytes()[start:end] == b"connection.exec_driver_sql(statement)"


@pytest.mark.parametrize("relative", ["_f0_alembic_source.py", "f0_versions/0010_agent_run_outcomes.py",
    "_f0_alembic_operation.py", "_f0_upgrade_ddl.py", "_f0_outcome_schema.py"])
def test_each_f0_source_single_byte_drift_is_rejected_before_extraction(relative: str) -> None:
    """参数为五个冻结来源之一；返回无；等长单字节漂移被重新采样收养或未独立pin拒绝抛断言。"""
    path = _ROOT / "dayu/investment/storage/migrations" / relative
    raw = path.read_bytes()
    with patch.object(Path, "read_bytes", autospec=True, side_effect=_ReadMutation(path, raw[:-1] + b"!")):
        with pytest.raises(ValueError, match="Q60_F0_SOURCE_PIN_DRIFT"):
            inventory.read_f0_index_provenance(_ROOT)


@pytest.mark.parametrize("name", ["creation-policy-v2.json", "formal-input-manifest-v2.json", "generated-selectors-v1.json"])
def test_fixed_input_document_drift_is_not_adopted(graph: dict[str, JsonValue], policy: dict[str, JsonValue], name: str) -> None:
    """参数为固定输入与文档名；返回无；JSON尾字节漂移被静默解析收养抛断言。"""
    path = _DIRECTORY / name;raw = path.read_bytes()
    with patch.object(Path, "read_bytes", autospec=True, side_effect=_ReadMutation(path, raw[:-1] + b" ")):
        with pytest.raises(ValueError, match="Q60_F0_SOURCE_PIN_DRIFT"):
            inventory.build_f0_provided_inventory(_ROOT, graph, policy)


def test_p1_original_asset_single_byte_drift_is_rejected(graph: dict[str, JsonValue], policy: dict[str, JsonValue], report: dict[str, JsonValue]) -> None:
    """参数为固定输入及报告；返回无；P1整源被改但原selector外变化被忽略抛断言。"""
    source = str(record(_only_candidate(report)["p1_source"])["source"])
    path = (_ROOT.parent / source.removeprefix("../")).resolve();raw = path.read_bytes()
    with patch.object(Path, "read_bytes", autospec=True, side_effect=_ReadMutation(path, raw[:-1] + b"!")):
        with pytest.raises(ValueError, match="Q60_F0_SOURCE_ASSET_DRIFT"):
            inventory.build_f0_provided_inventory(_ROOT, graph, policy)


@pytest.mark.parametrize("mode", ["selector", "object", "kind", "missing", "duplicate"])
def test_policy_source_identity_or_coverage_mutation_is_rejected(graph: dict[str, JsonValue], policy: dict[str, JsonValue], mode: str) -> None:
    """参数为固定输入与策略变异；返回无；自签源selector、对象身份或覆盖变化被收养抛断言。"""
    rows = [record(value) for value in array(policy["steps"])]
    target = next(index for index, value in enumerate(rows) if value["id"] == "a015:p2443")
    changed = deepcopy(rows[target])
    if mode == "selector":
        record(changed["source_reference"])["selector"] = [1112517, 1112937]
    elif mode == "object":
        changed["object"] = "index:dayu_platform.fake"
    elif mode == "kind":
        changed["object_type"] = "function"
    rows[target] = changed
    altered: dict[str, JsonValue] = {**policy, "steps": [row for row in rows]}
    if mode == "missing":
        altered["steps"] = [row for index, row in enumerate(rows) if index != target]
    elif mode == "duplicate":
        altered["steps"] = [*rows, changed]
    with pytest.raises(ValueError, match="Q60_F0_SOURCE_STEP_(DRIFT|COVERAGE_DRIFT)"):
        inventory.build_f0_provided_inventory(_ROOT, graph, altered)


@pytest.mark.parametrize(("field", "value"), [("strict_I_verified", False), ("strict_I_verified", 1),
    ("platform_head", "0008_candidate_intake"), ("m3_head", "fake"), ("signed_authority", True),
    ("reference_presence_only", False)])
def test_baseline_contract_is_required_but_never_definition_authority(graph: dict[str, JsonValue], policy: dict[str, JsonValue], field: str, value: JsonValue) -> None:
    """参数为历史观测及变异；返回无；缺少严格前驱观测或弱presence被当signed authority抛断言。"""
    changed = dict(record(graph["real_I_reference_baseline"]));changed[field] = value
    altered = {**graph, "real_I_reference_baseline": changed}
    with pytest.raises(ValueError, match="Q60_F0_REAL_I_OBSERVATION_REQUIRED"):
        inventory.build_f0_provided_inventory(_ROOT, altered, policy)


def test_recorded_creator_inventory_tampering_cannot_replace_native_scan(graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> None:
    """参数为固定图/策略；返回无；删掉记录创建者后工具只相信现成图而不全源重算抛断言。"""
    references = dict(record(graph["reference_inventory"]));references["creators"] = array(references["creators"])[1:]
    altered = {**graph, "reference_inventory": references}
    with pytest.raises(ValueError, match="Q60_F0_RECORDED_CREATOR_INVENTORY_DRIFT"):
        inventory.build_f0_provided_inventory(_ROOT, altered, policy)


@pytest.mark.parametrize(("sql", "expected"), [
    ("ALTER FUNCTION dayu_platform.sample(integer) OWNER TO dayu_platform_app;", set()),
    ("CREATE FUNCTION dayu_platform.sample(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';",
        {ObjectKey("function", "dayu_platform.sample(pg_catalog.int4)")}),
    ("CREATE FUNCTION dayu_platform.sample(text) RETURNS integer LANGUAGE sql AS 'SELECT 1';",
        {ObjectKey("function", "dayu_platform.sample(pg_catalog.text)")}),
    ("ALTER TABLE dayu_platform.parent ADD CONSTRAINT sample CHECK (id>0);",
        {ObjectKey("constraint", "dayu_platform.parent.sample")}),
    ("ALTER TABLE dayu_platform.other ADD CONSTRAINT sample CHECK (id>0);",
        {ObjectKey("constraint", "dayu_platform.other.sample")}),
    ("DO $$ BEGIN EXECUTE 'CREATE TABLE dayu_platform.hidden(id int)'; END $$;", set()),
])
def test_native_creation_identity_uses_input_signature_and_parent_not_owner_or_hidden_body(sql: str, expected: set[ObjectKey]) -> None:
    """参数为原生SQL与独立预期身份；返回无；OWNER变创建者、重载/父表合并或DO体被冒充实建抛断言。"""
    tree = parse_statement(sql.encode());operation, value = next(iter(tree.items()))
    assert _creators(operation, record(value)) == expected


@pytest.mark.parametrize(("kind", "name", "baseline_count", "sources", "reason"), [
    ("function", "dayu_platform.sample(pg_catalog.int4)", 1, 0, "unsupported_f0_provided_kind"),
    ("index", "dayu_platform.unknown", 1, 0, "f0_creation_source_missing_or_ambiguous"),
    ("index", "dayu_platform.ix_q1_outcome_readback", 2, 1, "ambiguous_baseline_identity"),
    ("index", "dayu_platform.ix_q1_outcome_readback", 1, 2, "f0_creation_source_missing_or_ambiguous"),
])
def test_unsupported_or_missing_provenance_candidate_stays_conflict(kind: str, name: str, baseline_count: int, sources: int, reason: str) -> None:
    """参数为纯候选变异；返回无；未来类别/缺原F0来源/身份歧义默认获准verified抛断言，不声称真实I观测。"""
    step: dict[str, JsonValue] = {"id": "synthetic_candidate", "object": kind + ":" + name, "source_reference": {}}
    origin: dict[str, JsonValue] = {"created": [{"kind": kind, "name": name}]}
    result = inventory._candidate(step, "unit", b"SELECT 1", {}, ObjectKey(kind, name),
        [{"kind": kind, "name": name} for _ in range(baseline_count)], [origin for _ in range(sources)])
    assert result["status"] == "f0_definition_conflict" and result["definition_verified"] is result["runtime_removed"] is False
    assert reason in array(result["blocked_reasons"])


def test_inventory_does_not_mutate_graph_or_policy(graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> None:
    """参数为固定输入；返回无；工具改写原source/requires/状态或冒充运行排除抛断言。"""
    before = (sha256(inventory._canonical(graph)).hexdigest(), sha256(inventory._canonical(policy)).hexdigest())
    inventory.build_f0_provided_inventory(_ROOT, graph, policy)
    assert before == (sha256(inventory._canonical(graph)).hexdigest(), sha256(inventory._canonical(policy)).hexdigest())
