"""已有 F0 索引目录核验的纯测试；人工目录不冒充真实 I 或 PostgreSQL 运行证据。"""

from collections.abc import Iterator
from copy import deepcopy
from unittest.mock import patch

import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from utils import q60_f0_provided_catalog as verifier
from utils import q60_pg16_ast as ast


@pytest.fixture(autouse=True)
def _no_network_or_database() -> Iterator[None]:
    """参数无；返回禁连接上下文；纯测试尝试任何网络或数据库连接抛 AssertionError。"""
    with (patch("socket.create_connection", side_effect=AssertionError("PURE_NETWORK_FORBIDDEN")),
          patch("socket.socket.connect", side_effect=AssertionError("PURE_NETWORK_FORBIDDEN")),
          patch("psycopg.connect", side_effect=AssertionError("PURE_PG_FORBIDDEN")),
          patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("PURE_DB_FORBIDDEN"))):
        yield


def _source() -> bytes:
    """参数无；返回真实固定 P1 selector 字节；源文件或形状错传播异常，不执行 SQL。"""
    reference = verifier._P1_SOURCE
    raw = verifier.read_source(verifier._ROOT, verifier._ROOT.parent, str(reference["source"]))
    start, end = ast.array(reference["selector"])
    assert type(start) is int and type(end) is int
    return raw[start:end]


def _snapshot() -> dict[str, JsonValue]:
    """参数无；返回纯人工的充分目录样本；不是 PG 采样或正式签名期望。"""
    parent: dict[str, JsonValue] = {"oid": "1000", "relname": "agent_run_outcome_commits", "relnamespace": "50",
        "relowner": "10", "relkind": "r", "relpersistence": "p", "relispartition": False}
    relation: dict[str, JsonValue] = {"oid": "1001", "relname": "ix_q1_outcome_readback", "relnamespace": "50",
        "relowner": "10", "relkind": "i", "relpersistence": "p", "relispartition": False, "relam": "403",
        "relnatts": 4, "reltype": "0", "reltoastrelid": "0", "reloptions": None, "reltablespace": "0",
        "relrowsecurity": False, "relforcerowsecurity": False, "relacl": None, "sample_full_field": "preserved"}
    index: dict[str, JsonValue] = {"indexrelid": "1001", "indrelid": "1000", "indnatts": 4, "indnkeyatts": 4,
        "indkey": [1, 3, 4, 5], "indclass": ["3000", "3000", "3000", "3001"],
        "indcollation": ["0", "0", "0", "100"], "indoption": [0, 0, 0, 0], "indisunique": False,
        "indnullsnotdistinct": False, "indisprimary": False, "indisexclusion": False, "indimmediate": True,
        "indisvalid": True, "indisready": True, "indislive": True, "indisclustered": False,
        "indisreplident": False, "indcheckxmin": False, "indpred": None, "indexprs": None}
    attributes: list[JsonValue] = []
    for position, number, name, type_oid, collation in ((1, 1, "tenant_id", "2950", "0"),
            (2, 3, "job_run_id", "2950", "0"), (3, 4, "correlation_id", "2950", "0"),
            (4, 5, "reserved_host_run_id", "25", "100")):
        column: dict[str, JsonValue] = {"attrelid": "1000", "attnum": number, "attname": name,
            "atttypid": type_oid, "atttypmod": -1, "attcollation": collation, "attisdropped": False,
            "attacl": None, "atthasdef": False, "attidentity": "", "attgenerated": ""}
        attributes.extend((column, {**column, "attrelid": "1001", "attnum": position}))
    return {"head": [{"version_num": "0010_agent_run_outcomes"}],
        "m3_head": [{"version_num": "0009_human_sessions"}],
        "namespaces": [{"oid": "50", "nspname": "dayu_platform", "nspowner": "10", "nspacl": None}],
        "relations": [parent, relation], "indexes": [index], "columns": attributes,
        "roles": [{"oid": "10", "rolname": "bootstrap", "rolsuper": True},
                  {"oid": "501", "rolname": "dayu_platform_function_owner", "rolsuper": False}],
        "all_dependencies": [], "shared_dependencies": []}


def _bindings() -> dict[str, JsonValue]:
    """参数无；返回人工命名绑定行；不连接数据库或预测正式实库 OID。"""
    classes: list[JsonValue] = []
    for oid, name, type_oid, family_oid in (("3000", "uuid_ops", "2950", "4000"), ("3001", "text_ops", "25", "4001")):
        classes.append({"schema": "pg_catalog", "family_schema": "pg_catalog",
            "row": {"oid": oid, "opcnamespace": "11", "opcowner": "10", "opcmethod": "403",
                    "opcfamily": family_oid, "opcname": name, "opcdefault": True, "opcintype": type_oid, "opckeytype": "0"},
            "family": {"oid": family_oid, "opfnamespace": "11", "opfowner": "10", "opfmethod": "403", "opfname": name}})
    return {"core_namespace": {"oid": "11", "nspname": "pg_catalog", "nspowner": "10"},
        "method": {"oid": "403", "amname": "btree", "amtype": "i", "amhandler": "330"},
        "handler": {"oid": "330", "schema": "pg_catalog", "name": "bthandler"},
        "opclasses": classes,
        "collations": [{"schema": "pg_catalog", "row": {"oid": "100", "collnamespace": "11", "collname": "default"}}]}


def _provenance() -> dict[str, JsonValue]:
    """参数无；返回真实原件证明加人工 baseline 行；不声称人工 baseline 是实库证据。"""
    source = _source()
    return {"id": "a015:p2443", "object": "index:dayu_platform.ix_q1_outcome_readback", "kind": "index",
        "name": "dayu_platform.ix_q1_outcome_readback", "p1_source": deepcopy(verifier._P1_SOURCE),
        "p1_statement": {"id": "a015:p2443", "sql": source.decode(), "sha256": verifier._P1_SOURCE["sha256"],
                         "native_ast": ast.parse_statement(source)},
        "f0_provenance": verifier.read_f0_index_provenance(verifier._ROOT),
        "baseline": {"kind": "index", "name": "dayu_platform.ix_q1_outcome_readback", "classid": 1259,
            "oid": 1001, "owner": 10, "catalog": {"oid": 1001, "owner": 10,
                "name": "dayu_platform.ix_q1_outcome_readback", "relkind": "i", "reltype": 0,
                "relispartition": False, "relrowsecurity": False, "relforcerowsecurity": False}},
        "candidate_present": True, "definition_verified": False, "catalog_verified": False,
        "source_provenance_verified": False, "runtime_removed": False, "status": "blocked_pending_f0_verification"}


def _call(protected: dict[str, JsonValue], provenance: dict[str, JsonValue], bindings: dict[str, JsonValue], current: dict[str, JsonValue] | None = None) -> dict[str, JsonValue]:
    """参数为人工根/来源/绑定及当前像；返回公开 API 的纯模拟结果；任何实际连接尝试被 fixture 禁止。"""
    connection = Connection.__new__(Connection)
    witness = MigrationLockWitness.__new__(MigrationLockWitness)
    with (patch.object(verifier, "assert_migration_lock"), patch.object(verifier, "assert_safe_check_path"),
          patch.object(verifier, "require_human_session_schema"),
          patch.object(verifier.tables, "capture_table_catalog", return_value=protected if current is None else current),
          patch.object(verifier, "_read_bindings", return_value=bindings),
          patch.object(verifier, "_verify_mature_descriptor", return_value={"pure_stub": True})):
        return verifier.verify_f0_provided_index(connection, witness, protected, _source(), provenance)


def test_fixed_source_pair_uses_mature_compiler_and_preserves_all_native_fields() -> None:
    """参数无；返回空；原件 AST、SHA 或成熟独立索引语义不一致抛断言。"""
    source, provenance = _source(), _provenance()
    specification = verifier._verify_source_provenance(source, provenance)
    assert specification.table == "dayu_platform.agent_run_outcome_commits"
    assert [key.column for key in specification.keys] == ["tenant_id", "job_run_id", "correlation_id", "reserved_host_run_id"]
    assert specification.keys[-1].collation == "pg_catalog.default"
    assert specification.keys[-1].opclass == "pg_catalog.text_ops"
    assert verifier._semantic({"location": 7, "literal": "a"}) != verifier._semantic({"location": 9, "literal": "b"})


def test_expected_and_observed_independent_definitions_match_for_pure_sample() -> None:
    """参数无；返回空；源期望与人工实读语义不相等抛断言；不是 PG 正例。"""
    catalog = verifier._index_catalog(_snapshot())
    expected = verifier._expected_definition(verifier._source_definition(_source()), catalog)
    observed = verifier._observed_definition(catalog, _bindings())
    assert expected == observed


def test_public_api_pure_contract_and_original_provenance_are_preserved() -> None:
    """参数无；返回空；公开回执缺标志、改来源、未返回 full facts 或输入被修改抛断言。"""
    snapshot, provenance = _snapshot(), _provenance()
    original = deepcopy(provenance)
    result = _call(snapshot, provenance, _bindings())
    assert provenance == original
    assert result["status"] == "f0_provided_verified"
    for flag in ("definition_verified", "catalog_verified", "source_provenance_verified", "catalog_unchanged"):
        assert result[flag] is True
    for field in ("id", "object", "kind", "name", "p1_source", "p1_statement", "f0_provenance", "baseline"):
        assert result[field] == original[field]
    assert result["expected"] == result["observed"] and result["expected"]
    assert result["counts_as_installation_step"] is False
    assert result["runtime_removed"] is False and result["installable"] is False


@pytest.mark.parametrize("kind", ["table", "constraint", "trigger", "policy", "function", "type", "view", "schema", "unknown"])
def test_other_kinds_are_conflict_even_when_name_exists(kind: str) -> None:
    """参数为未获支持类别；返回空；存在性被当作定义证明抛断言。"""
    provenance = _provenance()
    provenance["kind"] = kind
    result = _call(_snapshot(), provenance, _bindings())
    assert result["status"] == "f0_definition_conflict"
    assert result["catalog_verified"] is False and result["source_provenance_verified"] is False


@pytest.mark.parametrize("field,value", [("indisunique", True), ("indnullsnotdistinct", True), ("indisvalid", False),
    ("indisready", False), ("indislive", False), ("indpred", "evil_predicate"), ("indexprs", "evil_expression"),
    ("indkey", [3, 1, 4, 5]), ("indclass", ["3001", "3000", "3000", "3000"]),
    ("indcollation", ["0", "0", "0", "0"]), ("indoption", [0, 0, 0, 1])])
def test_live_index_semantics_cannot_be_inferred_from_presence(field: str, value: JsonValue) -> None:
    """参数为索引语义漂移；返回空；即使根采样同样错误仍须由独立源拒绝。"""
    snapshot = _snapshot()
    ast.record(ast.array(snapshot["indexes"])[0])[field] = value
    result = _call(snapshot, _provenance(), _bindings())
    assert result["status"] == "f0_definition_conflict"
    assert result["catalog_verified"] is False


@pytest.mark.parametrize("target,field,value", [("opclass", "opcname", "evil_ops"), ("opclass", "opcowner", "900"),
    ("opclass", "opcnamespace", "900"), ("opclass", "opcintype", "25"), ("opclass", "opcmethod", "405"),
    ("opclass", "opckeytype", "25"), ("family", "opfname", "evil_ops"), ("family", "opfnamespace", "900"),
    ("family", "opfmethod", "405"), ("method", "amname", "hash"), ("method", "amhandler", "331"),
    ("handler", "name", "evil_handler"), ("handler", "schema", "evil"),
    ("collation", "collname", "C"), ("collation", "collnamespace", "900")])
def test_named_binding_metadata_is_required_not_just_vector_oids(target: str, field: str, value: JsonValue) -> None:
    """参数为 OID 不变的命名元数据漂移；返回空；仅比向量 OID 导致错误放行抛断言。"""
    bindings = _bindings()
    if target in {"opclass", "family"}:
        entry = ast.record(ast.array(bindings["opclasses"])[0])
        row = ast.record(entry["row" if target == "opclass" else "family"])
    elif target == "collation":
        row = ast.record(ast.record(ast.array(bindings["collations"])[0])["row"])
    else:
        row = ast.record(bindings[target])
    row[field] = value
    result = _call(_snapshot(), _provenance(), bindings)
    assert result["status"] == "f0_definition_conflict"
    assert result["catalog_verified"] is False


@pytest.mark.parametrize("field", ["p1_source", "f0_provenance", "p1_statement", "baseline"])
def test_source_provenance_and_real_i_identity_drift_fail_closed(field: str) -> None:
    """参数为来源或原 I 身份字段；返回空；伪造字段仍获得 verified 抛断言。"""
    provenance = _provenance()
    item = ast.record(provenance[field])
    if field == "p1_source":
        item["selector"] = [0, 1]
    elif field == "f0_provenance":
        item["execution_chain"] = []
    elif field == "p1_statement":
        item["sql"] = "CREATE INDEX wrong;"
    else:
        item["oid"] = 2000
    result = _call(_snapshot(), provenance, _bindings())
    assert result["status"] == "f0_definition_conflict" and result["catalog_verified"] is False


def test_full_old_catalog_field_drift_is_not_hidden_by_semantic_match() -> None:
    """参数无；返回空；旧行未参与语义投影的字段漂移被忽略抛断言。"""
    protected, current = _snapshot(), _snapshot()
    ast.record(ast.array(current["relations"])[1])["sample_full_field"] = "changed"
    result = _call(protected, _provenance(), _bindings(), current)
    assert result["status"] == "f0_definition_conflict"
    assert "PROTECTED_ROOT_CATALOG_DRIFT" in str(result["reason"])


def test_pg_error_propagates_and_strict_i_refusal_is_never_verified() -> None:
    """参数无；返回空；PG 原异常被吞或 strict I 拒绝仍签发 verified 抛断言。"""
    connection = Connection.__new__(Connection)
    witness = MigrationLockWitness.__new__(MigrationLockWitness)
    with (patch.object(verifier, "assert_migration_lock"), patch.object(verifier, "assert_safe_check_path")):
        error = DBAPIError("SELECT", None, RuntimeError("pure injected PG error"), False)
        with patch.object(verifier, "require_human_session_schema", side_effect=error):
            with pytest.raises(DBAPIError) as caught:
                verifier.verify_f0_provided_index(connection, witness, _snapshot(), _source(), _provenance())
            assert caught.value is error
        with patch.object(verifier, "require_human_session_schema", side_effect=PlatformMigrationAdmissionError("PURE_I_DENIED")):
            result = verifier.verify_f0_provided_index(connection, witness, _snapshot(), _source(), _provenance())
            assert result["status"] == "f0_definition_conflict" and result["strict_I_verified"] is False


def test_metadata_query_is_read_only_native_select() -> None:
    """参数无；返回空；绑定 reader 包含安装动作或不可解析 SQL 抛断言；不向 PG 发送查询。"""
    parsed = ast.parse_statement(verifier._BINDINGS_SQL.replace("%(oid)s", "1001").encode())
    assert set(parsed) == {"SelectStmt"}
