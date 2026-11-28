"""纯 PG16 AST 对象图回归：真实创建者、旧对象控制依赖与未知 DO 不能被同源相邻边替代。"""

from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_object_reference_edges as graph
from utils import q60_pg16_ast as pgast

_ROOT = Path(__file__).resolve().parents[3]


def _statement(identity: str, source: str, *, replacement: bool = False) -> graph.StatementSource:
    """为纯测试原文构造带真实摘要的输入，不伪装成发行资产。

    Args:
        identity: 明确的测试步骤身份。
        source: 交给实际 NativeAST 的 SQL 原文。
        replacement: 测试策略声明的隔离标记。
    Returns:
        只在内存中的原文和出处记录。
    Raises:
        UnicodeEncodeError: 输入不能编码为 UTF8。
    """
    raw = source.encode()
    return graph.StatementSource(identity, raw, {"source": "pure-test.sql", "selector": [0, len(raw)],
        "sha256": sha256(raw).hexdigest()}, replacement)


def _edges(result: dict[str, JsonValue]) -> set[tuple[str, str]]:
    """读取纯图的实际边，禁止从输入 requires 反推期望。

    Args:
        result: 实际解析结果。
    Returns:
        consumer、requires 二元组集合。
    Raises:
        ValueError: 输出记录形状错误。
    """
    return {(str(row["consumer"]), str(row["requires"])) for row in
        (pgast.record(value) for value in pgast.array(result["edges"]))}


def test_owner_always_trigger_and_acl_require_actual_native_creators() -> None:
    """参数无；返回无；OWNER/ALWAYS/trigger/grant 的实际创建前驱丢失或使用来源相邻时抛断言。"""
    statements = (
        _statement("owner", "ALTER FUNCTION ext.guard() OWNER TO app;"),
        _statement("always", "ALTER TABLE ext.items ENABLE ALWAYS TRIGGER items_guard;"),
        _statement("grant", "GRANT EXECUTE ON FUNCTION ext.guard() TO app;"),
        _statement("grant_table", "GRANT SELECT ON TABLE ext.items TO app;"),
        _statement("trigger", "CREATE TRIGGER items_guard BEFORE INSERT ON ext.items FOR EACH ROW EXECUTE FUNCTION ext.guard();"),
        _statement("unrelated_adjacent", "CREATE TABLE ext.unrelated(id integer);"),
        _statement("function", "CREATE FUNCTION ext.guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$;"),
        _statement("table", "CREATE TABLE ext.items(id integer);"),
        _statement("schema", "CREATE SCHEMA ext AUTHORIZATION app;"),
        _statement("role", "CREATE ROLE app NOLOGIN;"),
    )
    result = graph.analyze_object_reference_edges(statements)
    edges = _edges(result)
    assert {("owner", "function"), ("owner", "role"), ("always", "trigger"), ("always", "table"),
        ("trigger", "function"), ("trigger", "table"), ("grant", "function"), ("grant", "role"),
        ("grant_table", "table"), ("grant_table", "role"), ("table", "schema"), ("schema", "role")} <= edges
    assert ("function", "unrelated_adjacent") not in edges
    assert not result["missing_refs"]
    assert result["source_adjacency_used"] is False


def test_alter_is_not_creator_and_replacement_does_not_steal_canonical_signature() -> None:
    """参数无；返回无；按 id、OWNER 或 replacement 随机选函数创建者时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("a000_owner", "ALTER FUNCTION ext.f(integer) OWNER TO app;"),
        _statement("a001_replacement", "CREATE OR REPLACE FUNCTION ext.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1+1';", replacement=True),
        _statement("a002_grant", "GRANT EXECUTE ON FUNCTION ext.f(integer) TO app;"),
        _statement("z999_native_create", "CREATE FUNCTION ext.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';"),
    ))
    assert ("a000_owner", "z999_native_create") in _edges(result)
    assert ("a002_grant", "z999_native_create") in _edges(result)
    assert not any(required in ("a000_owner", "a001_replacement") for _, required in _edges(result))
    assert len(pgast.array(result["quarantined_replacements"])) == 1


def test_exact_function_signature_resolves_real_overloads_but_name_only_is_missing() -> None:
    """参数无；返回无；完整函数签名混绑、名字调用歧义被猜解时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("int", "CREATE FUNCTION ext.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';"),
        _statement("text", "CREATE FUNCTION ext.f(text) RETURNS text LANGUAGE sql AS 'SELECT $1';"),
        _statement("grant", "GRANT EXECUTE ON FUNCTION ext.f(integer) TO PUBLIC;"),
        _statement("view", "CREATE VIEW ext.v AS SELECT ext.f(1);"),
    ))
    assert ("grant", "int") in _edges(result) and ("grant", "text") not in _edges(result)
    missing = [pgast.record(value) for value in pgast.array(result["missing_refs"])]
    assert any(row.get("reference") == "ext.f" and row["reason"] == "ambiguous_native_creators" for row in missing)
    assert ("view", "int") not in _edges(result) and ("view", "text") not in _edges(result)


def test_unique_native_view_create_overrides_only_false_static_flag_for_identity_edges() -> None:
    """参数无；返回无；OWNER先出现造成的假replacement丢失真实view创建者或清除旧flag时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("a151_owner", "ALTER VIEW ext.sealed OWNER TO app;"),
        _statement("a151_grant", "GRANT SELECT ON TABLE ext.sealed TO app;"),
        _statement("a152_create", "CREATE VIEW ext.sealed AS SELECT 1 AS id;", replacement=True),
    ))
    assert {("a151_owner", "a152_create"), ("a151_grant", "a152_create")} <= _edges(result)
    owners = [pgast.record(value) for value in pgast.array(result["provenance"])
              if pgast.record(value)["consumer"] == "a151_owner" and pgast.record(value)["reason"] == "owner_target"]
    assert len(owners) == 1 and owners[0]["requires"] == "a152_create"
    assert owners[0]["ast_path"] == "$.cmds[0].AlterTableCmd"
    assert not result["quarantined_replacements"]
    flags = [pgast.record(value) for value in pgast.array(result["static_replacement_false_flags"])]
    assert len(flags) == 1 and flags[0]["id"] == "a152_create" and flags[0]["old_policy_flag_unchanged"] is True
    assert result["creator_identity_only"] is True and result["function_implementation_resolution"] == "not_attested"


def test_multiple_function_variants_are_runtime_blocked_not_final_implementation_choices() -> None:
    """参数无；返回无；多个nativeCREATE实现被当作最终唯一实现或未显式阻断时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("first", "CREATE FUNCTION ext.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';"),
        _statement("later", "CREATE FUNCTION ext.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1+1';", replacement=True),
        _statement("owner", "ALTER FUNCTION ext.f(integer) OWNER TO app;"),
    ))
    groups = [pgast.record(value) for value in pgast.array(result["function_identity_conflicts"])]
    assert len(groups) == 1 and groups[0]["runtime_blocked"] is True
    assert {str(pgast.record(value)["id"]) for value in pgast.array(groups[0]["variants"])} == {"first", "later"}
    assert result["function_implementation_resolution"] == "not_attested"
    assert ("owner", "first") in _edges(result)


@pytest.mark.parametrize(("unique_sql", "fk_columns"), (
    ("ALTER TABLE ext.parent ADD CONSTRAINT pk PRIMARY KEY(id);", ""),
    ("ALTER TABLE ext.parent ADD CONSTRAINT uq UNIQUE(id);", "(id)"),
    ("CREATE UNIQUE INDEX uq ON ext.parent(id);", "(id)"),
))
def test_fk_requires_actual_unique_creator(unique_sql: str, fk_columns: str) -> None:
    """参数为真实唯一键声明及FK引用列；返回无；FK未依赖实际唯一键创建者时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("parent", "CREATE TABLE ext.parent(id integer);"),
        _statement("child", "CREATE TABLE ext.child(parent_id integer);"),
        _statement("unique", unique_sql),
        _statement("fk", "ALTER TABLE ext.child ADD CONSTRAINT fk FOREIGN KEY(parent_id) REFERENCES ext.parent" + fk_columns + ";"),
    ))
    assert {("fk", "child"), ("fk", "parent"), ("fk", "unique"), ("unique", "parent")} <= _edges(result)


def test_partial_and_deferrable_unique_keys_cannot_become_fk_creators() -> None:
    """参数无；返回无；部分索引或可延迟唯一约束被当作合法FK前驱时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("parent", "CREATE TABLE ext.parent(id integer);"),
        _statement("partial", "CREATE UNIQUE INDEX uq ON ext.parent(id) WHERE id>0;"),
        _statement("deferred", "ALTER TABLE ext.parent ADD CONSTRAINT uq2 UNIQUE(id) DEFERRABLE;"),
        _statement("fk", "CREATE TABLE ext.child(id integer REFERENCES ext.parent(id));"),
    ))
    assert ("fk", "partial") not in _edges(result) and ("fk", "deferred") not in _edges(result)
    assert any(pgast.record(value).get("kind") == "unique_key" for value in pgast.array(result["missing_refs"]))


def test_schema_type_array_and_view_relations_have_real_edges() -> None:
    """参数无；返回无；schema、复合类型数组、视图底表或函数参数类型依赖丢失时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("schema", "CREATE SCHEMA ext;"),
        _statement("type", "CREATE TYPE ext.item AS (id uuid);"),
        _statement("table", "CREATE TABLE ext.items(value ext.item[]);"),
        _statement("view", "CREATE VIEW ext.v AS SELECT * FROM ext.items;"),
        _statement("function", "CREATE FUNCTION ext.f(ext.item[]) RETURNS ext.item LANGUAGE sql AS 'SELECT $1[1]';"),
    ))
    assert {("type", "schema"), ("table", "type"), ("view", "table"), ("function", "type")} <= _edges(result)
    assert not result["missing_refs"]


def test_unknown_do_never_supplies_role_or_function_creator() -> None:
    """参数无；返回无；DO字串被伪造为native创建者或缺证据被清除时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("do", "DO $$ BEGIN CREATE ROLE hidden; END $$;"),
        _statement("schema", "CREATE SCHEMA ext AUTHORIZATION hidden;"),
    ))
    assert ("schema", "do") not in _edges(result)
    missing = [pgast.record(value) for value in pgast.array(result["missing_refs"])]
    assert any(row["reason"] == "DO_creator_and_references_unproven" for row in missing)
    assert any(row.get("reference") == "hidden" and row["reason"] == "no_native_creator_external_or_DO_evidence_required" for row in missing)


def test_role_membership_and_wildcard_grant_keep_true_edges_without_claiming_target_closure() -> None:
    """参数无；返回无；角色或schema实边丢失、wildcard集合被冒称闭合时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("app", "CREATE ROLE app;"), _statement("reader", "CREATE ROLE reader;"),
        _statement("schema", "CREATE SCHEMA ext;"),
        _statement("member", "GRANT app TO reader;"),
        _statement("all", "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA ext TO app;"),
    ))
    assert {("member", "app"), ("member", "reader"), ("all", "schema"), ("all", "app")} <= _edges(result)
    assert any(pgast.record(value)["reason"] == "grant_wildcard_targets_unproven" for value in pgast.array(result["missing_refs"]))
    assert result["acl_status_changed"] is False


def test_ambiguous_origins_do_not_choose_smallest_id_and_provenance_is_complete() -> None:
    """参数无；返回无；多原件按ID猜选或边无两端原件/AST路径时抛断言。"""
    result = graph.analyze_object_reference_edges((
        _statement("z", "CREATE TABLE ext.t(id integer);"),
        _statement("a", "CREATE TABLE ext.t(id integer);"),
        _statement("grant", "GRANT SELECT ON ext.t TO PUBLIC;"),
    ))
    assert not any(consumer == "grant" for consumer, _ in _edges(result))
    assert any(pgast.record(value).get("reference") == "ext.t" and pgast.record(value)["reason"] == "ambiguous_native_creators" for value in pgast.array(result["missing_refs"]))
    linked = graph.analyze_object_reference_edges((_statement("create", "CREATE TABLE ext.t(id integer);"),
        _statement("grant", "GRANT SELECT ON ext.t TO PUBLIC;")))
    for value in pgast.array(linked["provenance"]):
        row = pgast.record(value)
        assert pgast.record(row["consumer_source"])["sha256"]
        assert pgast.record(row["creator_source"])["sha256"]
        assert row["ast_path"] and row["reason"]


def test_duplicate_identity_and_bad_native_sql_are_fail_closed() -> None:
    """参数无；返回无；重复步骤未拒绝或坏SQL静默成为创建者时抛断言。"""
    statement = _statement("same", "CREATE SCHEMA ext;")
    with pytest.raises(ValueError, match="^Q60_OBJECT_DUPLICATE_STEP$"):
        graph.analyze_object_reference_edges((statement, statement))
    result = graph.analyze_object_reference_edges((_statement("bad", "CREATE TABLE incomplete("),))
    assert not result["edges"] and len(pgast.array(result["missing_refs"])) == 1


@pytest.fixture(scope="module")
def real_graph() -> dict[str, JsonValue]:
    """在禁止网络环境中逐份核原字节并解析固定策略。

    Args:
        无。
    Returns:
        全部固定 v2 原 selector 的真实纯解析输出。
    Raises:
        AssertionError: 访问网络或数据库。
        ValueError: 策略、原资产或 selector 漂移。
    """
    with patch("socket.socket", side_effect=AssertionError("禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络/数据库")
    ):
        return graph.build_object_reference_edges(_ROOT)


def test_fixed_v2_real_sources_are_hashed_without_clearing_acl_or_adding_adjacency(real_graph: dict[str, JsonValue]) -> None:
    """参数为真实纯解析输出；返回无；旧固定资产变化、伪运行状态或来源相邻实边时抛断言。"""
    assert real_graph["policy_sha256"] == graph._POLICY_SHA
    assert sha256((_ROOT / graph._POLICY).read_bytes()).hexdigest() == graph._POLICY_SHA
    assert real_graph["database_access"] is real_graph["sql_executed"] is real_graph["installable"] is False
    assert real_graph["source_adjacency_used"] is real_graph["acl_status_changed"] is False
    summary = pgast.record(real_graph["summary"])
    assert type(summary["steps"]) is int and summary["steps"] > 6000
    assert type(summary["edges"]) is int and summary["edges"] > 1000
    assert type(summary["source_assets_hashed"]) is int and summary["source_assets_hashed"] > 100
    assert real_graph["missing_refs"]


def test_real_sealed_view_edges_and_all_five_function_conflicts_are_explicit(real_graph: dict[str, JsonValue]) -> None:
    """参数为固定真源图；返回无；六view假flag吞创建者、18条sealed实边缺失或五组12函数变体未阻断时抛断言。"""
    flags = {str(pgast.record(value)["id"]) for value in pgast.array(real_graph["static_replacement_false_flags"])}
    assert flags == {f"a152:s{index:04}" for index in range(1, 7)}
    edges = _edges(real_graph)
    assert {(f"a151:s{index:04}", f"a152:s{index:04}") for index in range(1, 7)} <= edges
    assert {(consumer, f"a152:s{index:04}") for consumer in ("a151:s0008", "a151:s0012") for index in range(1, 7)} <= edges
    owners = [pgast.record(value) for value in pgast.array(real_graph["provenance"])
              if pgast.record(value)["reason"] == "owner_target" and str(pgast.record(value)["consumer"]).startswith("a151:")]
    assert {(str(row["consumer"]), str(row["requires"])) for row in owners} == {
        (f"a151:s{index:04}", f"a152:s{index:04}") for index in range(1, 7)}
    assert all(row["ast_path"] == "$.cmds[0].AlterTableCmd" for row in owners)
    groups = [pgast.record(value) for value in pgast.array(real_graph["function_identity_conflicts"])]
    assert len(groups) == 5 and sum(len(pgast.array(group["variants"])) for group in groups) == 12
    assert all(group["runtime_blocked"] is True for group in groups)


def test_policy_pin_and_source_drift_are_rejected(tmp_path: Path) -> None:
    """参数为独占测试目录；返回无；策略或原资产漂移被当作可解析图时抛断言。"""
    destination = tmp_path / graph._POLICY
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"{}")
    with pytest.raises(ValueError, match="^Q60_OBJECT_POLICY_PIN_DRIFT$"):
        graph.build_object_reference_edges(tmp_path)
    with patch.object(graph, "read_source", return_value=b"wrong original asset"):
        with pytest.raises(ValueError, match="^Q60_OBJECT_ASSET_DRIFT:"):
            graph.build_object_reference_edges(_ROOT)
