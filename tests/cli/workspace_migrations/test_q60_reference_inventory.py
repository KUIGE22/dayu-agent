"""引用盘点的纯 AST/lexer 测试；验证遗漏候选与动态未决，不连接 PG 或改动旧来源。"""

from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_reference_inventory as inventory
from utils.q60_pg16_ast import array, record


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """参数无；产出禁网边界；任何连接尝试抛 AssertionError，禁止把纯解析变成 PG 验证。"""
    with patch("socket.socket", side_effect=AssertionError("引用盘点禁止网络/PG")), patch(
        "socket.create_connection", side_effect=AssertionError("引用盘点禁止网络/PG")
    ):
        yield


def _statement(identity: str, sql: str, *, replacement: bool = False) -> inventory.StatementSource:
    """构造明确标识为纯测试的真实 SQL 字节与 selector 证据。

    Args:
        identity: 测试步骤身份。
        sql: 交由实际原生解析器的原文。
        replacement: 原策略标记，不等于有效实现裁定。
    Returns:
        不可变输入模型，保留 UTF8 字节摘要。
    Raises:
        UnicodeEncodeError: SQL 不能编码为 UTF8。
    """
    raw = sql.encode()
    return inventory.StatementSource(identity, raw, {"source": "pure-reference-test.sql", "selector": [100, 100 + len(raw)],
        "sha256": sha256(raw).hexdigest()}, replacement)


def _references(result: dict[str, JsonValue], *, consumer: str | None = None) -> set[tuple[str, str]]:
    """参数为实际输出和可选消费者；返回真实类别/名字集合；输出形状不符抛 ValueError。"""
    return {(str(row["kind"]), str(row["name"])) for row in
        (record(value) for value in array(result["references"])) if consumer is None or row["consumer"] == consumer}


def _reasons(result: dict[str, JsonValue], key: str = "unsupported") -> set[str]:
    """参数为实际输出与记录数组键；返回实际原因集合；输出形状不符抛 ValueError。"""
    return {str(record(value)["reason"]) for value in array(result[key])}


def test_trigger_function_and_table_are_retained_without_external_creator_selection() -> None:
    """参数无；返回无；trigger漏表/零参函数身份或擅作baseline判断时抛断言。"""
    result = inventory.inventory_references((_statement("trigger", """CREATE TRIGGER bill_guard BEFORE INSERT
        ON dayu_platform.bills FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1();"""),))
    assert {("relation", "dayu_platform.bills"), ("function", "dayu_platform.guard_provider_bill_chain_relations_v1()")} <= _references(result)
    creators = [record(value) for value in array(result["creators"])]
    assert any(row["kind"] == "trigger" and row["name"] == "dayu_platform.bills.bill_guard" for row in creators)
    assert result["baseline_classification_performed"] is False


def test_policy_function_and_type_cast_references_survive_ast_extraction() -> None:
    """参数无；返回无；策略使用的函数、显式复合类型或角色引用丢失时抛断言。"""
    result = inventory.inventory_references((_statement("policy", """CREATE POLICY p ON dayu_platform.items TO app
        USING (dayu_platform.allowed(NULL::dayu_platform.permission_scope));"""),))
    assert {("relation", "dayu_platform.items"), ("function_name", "dayu_platform.allowed"),
        ("type", "dayu_platform.permission_scope"), ("role", "app")} <= _references(result)


def test_view_and_parsed_sql_function_body_capture_rangevar_and_type() -> None:
    """参数无；返回无；视图或SQL函数AS正文中RangeVar/类型只被当字符串忽略时抛断言。"""
    statements = (
        _statement("view", "CREATE VIEW dayu_platform.v AS SELECT dayu_platform.decorate(id) FROM dayu_platform.items;"),
        _statement("sql", """CREATE FUNCTION dayu_platform.read_it() RETURNS dayu_platform.item_type LANGUAGE sql AS
            $$ SELECT NULL::dayu_platform.item_type FROM dayu_platform.body_only_table $$;"""),
    )
    result = inventory.inventory_references(statements)
    assert ("relation", "dayu_platform.items") in _references(result, consumer="view")
    assert {("relation", "dayu_platform.body_only_table"), ("type", "dayu_platform.item_type")} <= _references(result, consumer="sql")
    native = [record(value) for value in array(result["references"]) if record(value)["consumer"] == "sql"
              and record(value)["name"] == "dayu_platform.body_only_table"]
    assert any("/body/decoded_literal/" in str(row["ast_path"]) and str(row["confidence"]).startswith("native_ast") for row in native)


def test_sql_standard_return_body_is_inspected_without_as_literal() -> None:
    """参数无；返回无；没有AS字串的原生SQL RETURN正文被漏掉时抛断言。"""
    result = inventory.inventory_references((_statement("sql-return", """CREATE FUNCTION dayu_platform.total() RETURNS integer
        LANGUAGE sql RETURN (SELECT count(*)::int FROM dayu_platform.return_body_table);"""),))
    assert ("relation", "dayu_platform.return_body_table") in _references(result)


def test_fk_references_relation_and_actual_unique_key_identity() -> None:
    """参数无；返回无；FK只有父表没有唯一键创建身份时抛断言。"""
    result = inventory.inventory_references((_statement("fk", """ALTER TABLE dayu_platform.child ADD CONSTRAINT fk
        FOREIGN KEY(parent_id) REFERENCES dayu_platform.parent(id);"""),))
    assert {("relation", "dayu_platform.child"), ("relation", "dayu_platform.parent"),
        ("unique_key", "dayu_platform.parent(id)")} <= _references(result)


@pytest.mark.parametrize(("expression", "kind", "name"), (
    ("to_regprocedure('dayu_platform.lookup(integer,text[])')", "function", "dayu_platform.lookup(pg_catalog.int4,pg_catalog.text[])"),
    ("pg_catalog.to_regclass('dayu_platform.items')", "relation", "dayu_platform.items"),
    ("'dayu_platform.items'::regclass", "relation", "dayu_platform.items"),
    ("'dayu_platform.lookup(uuid)'::pg_catalog.regprocedure", "function", "dayu_platform.lookup(pg_catalog.uuid)"),
    ("to_regtype('dayu_platform.item_type')", "type", "dayu_platform.item_type"),
))
def test_registry_literal_targets_are_native_names_not_opaque_strings(expression: str, kind: str, name: str) -> None:
    """参数为注册表表达式和目标身份；返回无；常量目标丢失或错误解析签名时抛断言。"""
    result = inventory.inventory_references((_statement("registry", "SELECT " + expression + ";"),))
    assert (kind, name) in _references(result)
    assert any(record(value)["reason"] == "registry_literal:" + ("regclass" if kind == "relation" else "regtype" if kind == "type" else "regprocedure")
        for value in array(result["references"]))


def test_unparsed_pl_body_retains_qualified_names_and_original_source_evidence() -> None:
    """参数无；返回无；失败PL解析被空依赖覆盖、保守引用无selector/path/confidence时抛断言。"""
    statement = _statement("unparsed", """CREATE FUNCTION dayu_platform.broken() RETURNS void LANGUAGE plpgsql AS
        $$ BEGIN not_valid @@@; PERFORM dayu_platform.kept_call(); SELECT * FROM dayu_platform.kept_table; END $$;""")
    result = inventory.inventory_references((statement,))
    assert {("function_name", "dayu_platform.kept_call"), ("relation", "dayu_platform.kept_table")} <= _references(result)
    assert any(reason.startswith("body_") and "unresolved" in reason for reason in _reasons(result))
    candidates = [record(value) for value in array(result["references"]) if record(value)["confidence"] == "native_lexer_conservative_candidate"]
    assert candidates
    for row in candidates:
        assert row["source"] == statement.source and row["statement_sha256"] == sha256(statement.raw).hexdigest()
        assert row["ast_path"] and isinstance(row["decoded_character_range"], list)


def test_pl_rowtype_and_column_type_do_not_invent_new_or_parameter_objects() -> None:
    """参数无；返回无；ROWTYPE/TYPE关系漏掉，或NEW/参数字段被当数据库对象时抛断言。"""
    result = inventory.inventory_references((_statement("rowtype", """CREATE FUNCTION dayu_platform.f(dayu_arg json) RETURNS void
        LANGUAGE plpgsql AS $$DECLARE rowval dayu_platform.row_table%ROWTYPE;
        item dayu_platform.column_table.id%TYPE; BEGIN PERFORM NEW.fake; PERFORM dayu_arg.fake; RETURN; END$$;"""),))
    assert {("relation", "dayu_platform.row_table"), ("relation", "dayu_platform.column_table")} <= _references(result)
    assert not any(name.startswith(("new.", "NEW.", "dayu_arg.")) for _, name in _references(result))
    assert {"plpgsql_rowtype", "plpgsql_type"} <= _reasons(result, "references")


def test_do_keeps_qualified_candidates_but_never_fabricates_installed_creators() -> None:
    """参数无；返回无；DO正文被误登记已创建对象或引用被吞时抛断言。"""
    result = inventory.inventory_references((_statement("do", """DO $$BEGIN
        PERFORM dayu_platform.probe(); SELECT * INTO rowval FROM dayu_platform.input_table;
        END$$;"""),))
    assert not result["creators"]
    assert {("function_name", "dayu_platform.probe"), ("relation", "dayu_platform.input_table")} <= _references(result)
    assert "DO_execution_and_creator_scope_unresolved" in _reasons(result)


def test_dynamic_format_and_parameterized_registry_targets_are_explicitly_unresolved() -> None:
    """参数无；返回无；无法确定的动态名字被误称空依赖或固定对象时抛断言。"""
    result = inventory.inventory_references((_statement("dynamic", """CREATE FUNCTION dayu_platform.f(p_schema text,p_table text)
        RETURNS void LANGUAGE plpgsql AS $$BEGIN EXECUTE format('SELECT * FROM %I.%I',p_schema,p_table);
        PERFORM to_regclass(p_table); END$$;"""),))
    reasons = _reasons(result)
    assert "unresolved_dynamic_sql" in reasons and "unresolved_dynamic_registry_reference" in reasons
    assert not any("%I" in name or "p_table" == name for _, name in _references(result))


def test_dynamic_literal_sql_has_candidates_and_still_remains_unresolved() -> None:
    """参数无；返回无；静态动态SQL字串目标漏掉或被当执行绑定证明时抛断言。"""
    result = inventory.inventory_references((_statement("dynamic-literal", "DO $$BEGIN EXECUTE 'SELECT * FROM dayu_platform.dynamic_table'; END$$;"),))
    assert ("relation", "dayu_platform.dynamic_table") in _references(result)
    assert "unresolved_dynamic_sql" in _reasons(result)


def test_registry_literal_inside_failed_pl_body_survives_lexer_fallback() -> None:
    """参数无；返回无；失败body内注册表常量被普通字串过滤掉时抛断言。"""
    result = inventory.inventory_references((_statement("reg-fallback", """CREATE FUNCTION dayu_platform.f() RETURNS void LANGUAGE plpgsql AS
        $$BEGIN not_valid @@@; PERFORM to_regprocedure('dayu_platform.target(integer)');
        PERFORM 'dayu_platform.other_table'::regclass; END$$;"""),))
    assert {("function", "dayu_platform.target(pg_catalog.int4)"), ("relation", "dayu_platform.other_table")} <= _references(result)


def test_self_and_optional_body_registry_probes_are_presence_requirements_not_ddl_edges() -> None:
    """参数无；返回无；正文self/可选探针被标成硬DDL前驱或因此丢掉缺名gate时抛断言。"""
    result = inventory.inventory_references((
        _statement("self", """CREATE FUNCTION dayu_platform.self_probe() RETURNS void LANGUAGE plpgsql AS $$BEGIN
            IF to_regprocedure('dayu_platform.self_probe()') IS NULL THEN RETURN; END IF;
            PERFORM to_regclass('dayu_platform.optional_table'); END$$;"""),
        _statement("do", "DO $$BEGIN PERFORM 'dayu_platform.optional_table'::regclass; END$$;"),
    ))
    probes = [record(value) for value in array(result["references"]) if record(value)["consumer"] == "self" and str(record(value)["reason"]).startswith("registry_literal:")]
    assert probes and all(row["phase"] == "runtime_body_lookup" for row in probes)
    assert all(row["presence_requirement"] is True and row["presence_implies_creation_predecessor"] is False for row in probes)
    assert {("function", "dayu_platform.self_probe()"), ("relation", "dayu_platform.optional_table")} <= _references(result)
    immediate = [record(value) for value in array(result["references"]) if record(value)["consumer"] == "do"
                 and str(record(value)["reason"]).startswith("registry_literal:")]
    assert immediate and all(row["phase"] == "statement_lookup" and row["presence_requirement"] is True
                             and row["hard_creation_reference"] is True and row["presence_implies_creation_predecessor"] is True
                             for row in immediate)


def test_actual_trigger_ddl_stays_hard_while_dynamic_names_remain_blocking() -> None:
    """参数无；返回无；真实trigger函数引用变软或动态无法判定却被允许忽略时抛断言。"""
    result = inventory.inventory_references((
        _statement("trigger", "CREATE TRIGGER t BEFORE INSERT ON dayu_platform.items FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard();"),
        _statement("dynamic", "DO $$BEGIN EXECUTE format('SELECT * FROM %I',target_name); END$$;"),
    ))
    trigger = [record(value) for value in array(result["references"]) if record(value)["reason"] == "trigger_function"]
    assert trigger and all(row["phase"] == "hard_creation_reference" and row["reference_context"] == "ddl" for row in trigger)
    dynamic = [record(value) for value in array(result["unsupported"]) if record(value)["reason"] == "unresolved_dynamic_sql"]
    assert dynamic and all(row["must_resolve_before_execution"] is True for row in dynamic)


def test_true_body_calls_are_hard_references_but_native_parse_fallback_is_not_automatic_block() -> None:
    """参数无；返回无；真正body调用被软化，或owner认可的lexer缺口被自动当硬阻断时抛断言。"""
    result = inventory.inventory_references((_statement("body", """CREATE FUNCTION dayu_platform.f() RETURNS void LANGUAGE plpgsql AS
        $$BEGIN not_valid @@@; PERFORM dayu_platform.real_call(); END$$;"""),))
    calls = [record(value) for value in array(result["references"]) if record(value)["name"] == "dayu_platform.real_call"]
    assert calls and all(row["phase"] == "hard_creation_reference" and row["reference_context"] == "runtime_body"
                         and row["hard_creation_reference"] is True for row in calls)
    gaps = [record(value) for value in array(result["unsupported"]) if record(value)["reason"] == "body_native_parse_unresolved"]
    assert gaps and all(row["fallback_inspection_required"] is True and row["must_resolve_before_execution"] is False for row in gaps)


def test_insert_column_list_is_a_relation_not_a_missing_function() -> None:
    """参数无；返回无；INSERT目标后列括号被误判为函数、或真正FROM函数被误判为关系时抛断言。"""
    result = inventory.inventory_references((_statement("insert-target", """CREATE FUNCTION dayu_platform.append_row() RETURNS void
        LANGUAGE plpgsql AS $$BEGIN INSERT INTO dayu_platform.ledger_rows(tenant_id) VALUES (NULL);
        PERFORM * FROM dayu_platform.read_rows(); END$$;"""),))
    references = _references(result)
    assert ("relation", "dayu_platform.ledger_rows") in references
    assert ("function_name", "dayu_platform.ledger_rows") not in references
    assert ("function_name", "dayu_platform.read_rows") in references
    assert ("relation", "dayu_platform.read_rows") not in references


def test_only_insert_target_and_failed_body_fallback_keep_relation_semantics() -> None:
    """参数无；返回无；ONLY目标或失败PL正文兜底再制造表名函数候选时抛断言。"""
    result = inventory.inventory_references((_statement("only-target", """CREATE FUNCTION dayu_platform.append_row() RETURNS void
        LANGUAGE plpgsql AS $$BEGIN not_valid @@@; INSERT INTO ONLY dayu_platform.ledger_rows(tenant_id) VALUES (NULL); END$$;"""),))
    assert ("relation", "dayu_platform.ledger_rows") in _references(result)
    assert ("function_name", "dayu_platform.ledger_rows") not in _references(result)


def test_uninspected_body_language_is_not_relabelled_as_approved_pl_fallback() -> None:
    """参数无；返回无；未支持语言被混入owner认可的PL词法回退而自动放松阻断时抛断言。"""
    result = inventory.inventory_references((_statement("language", "CREATE FUNCTION dayu_platform.external() RETURNS integer LANGUAGE c AS 'library','entry';"),))
    gaps = [record(value) for value in array(result["unsupported"]) if record(value)["reason"] == "body_language_scope_unresolved"]
    assert gaps and all(row["must_resolve_before_execution"] is True for row in gaps)


def test_collation_and_full_typename_modifiers_and_arrays_are_not_stripped() -> None:
    """参数无；返回无；COLLATE引用、varchar长度、numeric精度或数组原生字段丢失时抛断言。"""
    result = inventory.inventory_references((_statement("types", """CREATE TABLE dayu_platform.typed(
        label varchar(17) COLLATE pg_catalog."C", amount numeric(14,2), values dayu_platform.item_type[]);"""),))
    assert ("collation", "pg_catalog.C") in _references(result)
    semantics = [record(row["native_semantics"]) for row in
        (record(value) for value in array(result["references"])) if row["kind"] == "type" and isinstance(row["native_semantics"], dict)]
    assert any("typmods" in node for node in semantics)
    assert any("arrayBounds" in node for node in semantics)
    collations = [record(value) for value in array(result["references"]) if record(value)["kind"] == "collation"]
    assert all(isinstance(row["native_semantics"], dict) and row["hard_creation_reference"] is True for row in collations)


def test_expression_and_index_collations_are_actual_named_references() -> None:
    """参数无；返回无；表达式CollateClause或IndexElem collation引用漏掉时抛断言。"""
    result = inventory.inventory_references((
        _statement("view", 'CREATE VIEW dayu_platform.v AS SELECT label COLLATE pg_catalog."C" FROM dayu_platform.t;'),
        _statement("index", 'CREATE INDEX idx ON dayu_platform.t(label COLLATE pg_catalog."POSIX");'),
    ))
    assert ("collation", "pg_catalog.C") in _references(result, consumer="view")
    assert ("collation", "pg_catalog.POSIX") in _references(result, consumer="index")


def test_single_name_callee_keeps_all_known_dayu_creator_candidates() -> None:
    """参数无；返回无；单段callee按任意来源挑实现，或不能保守展开所有已知dayu同名时抛断言。"""
    result = inventory.inventory_references((
        _statement("int", "CREATE FUNCTION dayu_one.helper(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';"),
        _statement("text", "CREATE FUNCTION dayu_two.helper(text) RETURNS text LANGUAGE sql AS 'SELECT $1';", replacement=True),
        _statement("consumer", "CREATE VIEW dayu_platform.v AS SELECT helper(1);"),
    ))
    refs = _references(result, consumer="consumer")
    assert {("function_name", "dayu_one.helper"), ("function_name", "dayu_two.helper")} <= refs
    expanded = [record(value) for value in array(result["references"]) if record(value)["reason"] == "known_dayu_creator_name_candidate"]
    assert {str(row["candidate_creator"]) for row in expanded} == {"int", "text"}
    assert all(row["overload_or_dispatch_resolved"] is False for row in expanded)


def test_comments_literals_and_shadow_registry_names_do_not_fabricate_targets() -> None:
    """参数无；返回无；注释/普通字串/自定义同名函数被错认真实关系依赖时抛断言。"""
    result = inventory.inventory_references((_statement("noise", """CREATE FUNCTION dayu_platform.f() RETURNS void LANGUAGE plpgsql AS
        $$BEGIN -- dayu_platform.comment_fake()
        PERFORM 'dayu_platform.string_fake'; PERFORM evil.to_regclass('dayu_platform.shadow_fake'); RETURN; END$$;"""),))
    assert not any(name in ("dayu_platform.comment_fake", "dayu_platform.string_fake", "dayu_platform.shadow_fake") for _, name in _references(result))


def test_failed_body_single_name_callee_still_expands_known_dayu_creators() -> None:
    """参数无；返回无；只有原生SQL成功时才保留单段callee而在PL失败时漏依赖会抛断言。"""
    result = inventory.inventory_references((
        _statement("helper", "CREATE FUNCTION dayu_platform.helper() RETURNS void LANGUAGE sql AS 'SELECT NULL';"),
        _statement("caller", "CREATE FUNCTION dayu_platform.bad() RETURNS void LANGUAGE plpgsql AS $$BEGIN not_valid @@@; PERFORM helper(); END$$;"),
    ))
    assert ("function_name", "dayu_platform.helper") in _references(result, consumer="caller")
    assert any(record(value)["reason"] == "known_dayu_creator_name_candidate" and record(value)["consumer"] == "caller"
               for value in array(result["references"]))


def test_owner_acl_and_type_creators_preserve_all_versions_without_baseline_classification() -> None:
    """参数无；返回无；OWNER被当创建者、replacement版本被删除或基线/有效实现被擅自裁定时抛断言。"""
    statements = (
        _statement("type", "CREATE TYPE dayu_platform.item AS (id uuid);"),
        _statement("view", "CREATE VIEW dayu_platform.v AS SELECT 1 AS id;", replacement=True),
        _statement("owner", "ALTER VIEW dayu_platform.v OWNER TO reader;"),
        _statement("acl", "GRANT SELECT ON TABLE dayu_platform.v TO reader;"),
    )
    before = deepcopy(statements)
    result = inventory.inventory_references(statements)
    assert statements == before
    assert ("relation", "dayu_platform.v") in _references(result, consumer="owner")
    assert ("role", "reader") in _references(result, consumer="acl")
    assert not any(record(value)["step_id"] in ("owner", "acl") for value in array(result["creators"]))
    assert any(record(value)["step_id"] == "view" and record(value)["replacement"] is True for value in array(result["creators"]))
    assert result["database_access"] is result["sql_executed"] is result["runtime_binding_verified"] is False
    assert result["baseline_classification_performed"] is result["dependency_closure_verified"] is False


def test_duplicate_identity_bad_source_hash_and_bad_sql_are_fail_closed() -> None:
    """参数无；返回无；重复身份或摘要漂移未拒绝、坏SQL被默认为无依赖时抛断言。"""
    statement = _statement("same", "SELECT 1;")
    with pytest.raises(ValueError, match="^Q60_REFERENCE_DUPLICATE_STEP$"):
        inventory.inventory_references((statement, statement))
    bad = inventory.StatementSource(statement.identity, statement.raw + b" ", statement.source)
    with pytest.raises(ValueError, match="^Q60_REFERENCE_SOURCE_SHA_MISMATCH:"):
        inventory.inventory_references((bad,))
    result = inventory.inventory_references((_statement("bad-sql", "SELECT * FROM dayu_platform.kept WHERE ("),))
    assert "statement_native_parse_unresolved" in _reasons(result)
    assert ("relation", "dayu_platform.kept") in _references(result)


@pytest.mark.parametrize("projection", ('dayu_platform.items.id', 'dayu_platform.items.*', '"dayu_platform"."items"."MixedID"'))
def test_native_three_part_column_reference_points_to_relation_parent_with_column_evidence(projection: str) -> None:
    """参数为原生三段列或星号；返回无；列被造为外部对象或父表/column证据丢失时抛断言。"""
    result = inventory.inventory_references((_statement("column", "CREATE VIEW dayu_platform.v AS SELECT " + projection + " FROM dayu_platform.items;"),))
    parents = [record(value) for value in array(result["references"]) if record(value)["reason"] == "native_qualified_column_parent"]
    assert parents and all(row["kind"] == "relation" and row["name"] == "dayu_platform.items" for row in parents)
    assert all(row["column_path"] and isinstance(row["native_semantics"], dict) for row in parents)
    assert not any(name.startswith("dayu_platform.items.") for _, name in _references(result))


def test_failed_pl_qualified_column_candidate_uses_parent_and_excludes_parameter_fields() -> None:
    """参数无；返回无；失败PL回退把schema.rel.col造独立对象，或把三段参数字段当schema时抛断言。"""
    result = inventory.inventory_references((_statement("columns", """CREATE FUNCTION dayu_platform.f(dayu_arg json) RETURNS void LANGUAGE plpgsql AS
        $$BEGIN not_valid @@@; PERFORM dayu_platform.items.id; PERFORM dayu_arg.nested.value; END$$;"""),))
    parents = [record(value) for value in array(result["references"]) if record(value)["reason"] == "lexer_qualified_column_parent"]
    assert parents and any(row["name"] == "dayu_platform.items" and row["column_path"] == ["id"] for row in parents)
    assert ("qualified_object", "dayu_platform.items.id") not in _references(result)
    assert not any(name.startswith("dayu_arg.") for _, name in _references(result))


def test_parsed_sql_parameter_composite_fields_do_not_become_schema_objects() -> None:
    """参数无；返回无；原生SQL片段中的三段参数字段被当数据库父关系时抛断言。"""
    result = inventory.inventory_references((_statement("parameter", """CREATE FUNCTION dayu_platform.f(dayu_arg record) RETURNS text
        LANGUAGE sql AS $$SELECT dayu_arg.nested.value::text$$;"""),))
    assert not any(name.startswith("dayu_arg.") for _, name in _references(result))
