"""固定37控制原件的真实PG验收；原23控制及14原生只读install断言，不造替代表，全根回滚。"""

from functools import lru_cache, partial
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import q60_table_post_create as tables
from utils import q60_unparsed_control as control
from utils.build_q60_formal_inputs import read_source, sql_spans
from utils.q60_pg16_ast import array, parse_statement, record

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_SECONDS = 10.0
_POLL = 0.05
_ROLLBACK = "Q60_CONTROL_ROOT_ROLLBACK"
_ROLE_IDS = ("a083:s0001", "a086:s0001", "a087:s0001", "a097:s0001", "a105:s0001", "a112:s0001",
             "a113:s0001", "a114:s0002", "a120:s0001", "a123:s0002", "a124:s0002", "a127:s0002", "a132:s0002")
_ASSERT_IDS = ("a086:s0032", "a097:s0030", "a113:s0030", "a132:s0001", "a087:s0004")
_AUTHORITY_INSTALL_IDS = ("a069:s0001", "a077:s0001", "a122:s0001", "a124:s0001", "a129:s0001")
_MISSING_INSTALL_IDS = ("a066:s0001", "a067:s0001", "a072:s0015", "a076:s0001", "a078:s0001", "a114:s0001", "a140:s0001", "a123:s0001", "a127:s0001")
_INCIDENT_FKS = frozenset(("fk_safety_incident_event_commit", "fk_safety_ledger_verifier", "fk_incident_head_commit", "fk_incident_commit_prior", "fk_incident_commit_experiment"))


class _Rollback(Exception):
    """正例完成后自然退出整个根事务，不提交角色、扩展或业务对象。"""


@pytest.fixture(scope="module", autouse=True)
def _quiesce_own_cluster(real_i: RealIState) -> None:
    """参数为本模块独占且最终销毁的真实I集群；返回无；后台维护未静止抛异常，不裁减目录字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _SECONDS
        while True:
            if connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off" and connection.exec_driver_sql("SELECT count(*) FROM pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one() == 0:
                break
            assert monotonic() < deadline
            sleep(_POLL)


def _snapshot(engine: Engine) -> bytes:
    """参数为独占引擎；返回严格I及原锁下全目录/TOAST/全部依赖/历史字节；准入或读取失败传播异常。"""
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return json.dumps(tables.capture_table_catalog(connection, witness), sort_keys=True, separators=(",", ":")).encode()


def _restored(state: RealIState, before: bytes, anchor: bytes) -> None:
    """参数为真实I与原目录/anchor；返回无；全根回滚、角色/目录/TOAST/严格I恢复不符抛断言。"""
    assert _snapshot(state.engine) == before and state.anchor.read_bytes() == anchor


@lru_cache(maxsize=1)
def _sources() -> dict[str, bytes]:
    """参数无；返回双pin的37份固定原字节；任何源/selector/SHA漂移抛异常。"""
    return control.selected_control_sources()


def test_all_37_are_natively_classified_not_label_guessed() -> None:
    """参数无；返回无；实际13ROLE+1扩展/19断言/ACK/手术分类或双pin遗漏抛断言。"""
    inventory = control.inventory_unparsed_controls()
    assert inventory["count"] == 37
    assert inventory["counts"] == {"role_create": 13, "ack_role_create_if_absent": 1, "extension_authority_blocked": 1,
        "assertion_select": 1, "assertion_do": 4, "assertion_install_do": 14, "directory_surgery_handoff": 3}
    assert inventory["installable"] is inventory["sql_executed"] is False
    assert "CreateExtensionStmt" in parse_statement(_sources()["a100:s0003"])
    for identity in ("a102:s0008", "a108:s0001", "a114:s0018"):
        assert control.inspect_control_source(_sources()[identity]).kind == "directory_surgery_handoff"


def test_each_install_model_proves_queries_loops_and_no_user_calls() -> None:
    """参数无；返回无；14原件逐节点只读证明/固定模型/有限loop不完备即断言失败，语法统计不冒充runtime成功。"""
    models = control._install_models()
    assert len(models) == 14
    for identity, model in models.items():
        assert model["dynamic_operations"] == model["unmodeled"] == [] and model["direct_pg_proc_updates"] == 0
        assert control.inspect_control_source(_sources()[identity]).kind == "assertion_install_do"
        assert model["statement_sha256"] == sha256(_sources()[identity]).hexdigest()
        for query in array(model["queries"]):
            calls, _relations = control._read_tree(record(query)["native_ast"])
            assert calls <= control._READ_BUILTINS
    assert len(array(models["a114:s0001"]["finite_loops"])) == 1


@pytest.mark.parametrize("identity", _AUTHORITY_INSTALL_IDS)
def test_original_install_authority_executes_once_and_records_actual_predicate(real_i: RealIState, identity: str) -> None:
    """参数为真实I及五份独立部署断言；返回无；原文必须恰执行一次/原失败条件实际false/目录全等，否则异常且全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    source = _sources()[identity]
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        seen: list[str] = []
        listener = partial(_record_execution, seen=seen)
        event.listen(connection, "before_cursor_execute", listener)
        try:
            result = control.execute_verified_unparsed_control(connection, witness, before, source)
        finally:
            event.remove(connection, "before_cursor_execute", listener)
        assert seen.count(source.decode()) == 1
        assert result["validation_status"] == "ran" and result["result"] == "pass"
        assert result["catalog"] == before and result["source_semantics_match"] is result["exact_object_delta"] is True
        invariants = array(result["invariants"])
        assert len(invariants) == 1 and record(invariants[0])["actual_failure_condition"] is False
        assert "CURRENT_USER" in str(record(invariants[0])["source_failure_condition"])
        assert array(result["callee_proofs"])
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def _record_execution(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                      context: ExecutionContext, executemany: bool, *, seen: list[str]) -> None:
    """参数为实际SQL事件和输出列表；返回无并记录原字节；无预期异常，不替换SQL或弱化目录断言。"""
    del connection, cursor, parameters, context, executemany
    seen.append(statement)


@pytest.mark.parametrize("identity", _AUTHORITY_INSTALL_IDS)
def test_original_install_rejects_wrong_deployment_identity(real_i: RealIState, identity: str) -> None:
    """参数为真实I及原部署断言；返回无；本根SET ROLE后原文必须42501，角色/ACL/TOAST/I全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
        control.execute_verified_unparsed_control(connection, witness, before, _sources()[identity])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    _restored(real_i, original, anchor)


def test_wrong_executed_noop_does_not_replace_actual_install_invariant(real_i: RealIState) -> None:
    """参数为真实I；返回无；错误执行跳过原失败断言并改变本地role，post必须55000而不是因目录无变化假过。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    source = _sources()[_AUTHORITY_INSTALL_IDS[0]]
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        rewrite = partial(_rewrite, expected=source.decode(), actual="SET LOCAL ROLE dayu_platform_app; DO $$ BEGIN NULL; END $$;")
        event.listen(connection, "before_cursor_execute", rewrite, retval=True)
        try:
            control.execute_verified_unparsed_control(connection, witness, before, source)
        finally:
            event.remove(connection, "before_cursor_execute", rewrite)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


def test_unknown_visible_builtin_overload_is_rejected_before_original_exec(real_i: RealIState) -> None:
    """参数为真实I；返回无；active schema同名未知callee须0A000前置拒绝，不调用替身，不改原内建函数，根全字段恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    source = _sources()[_AUTHORITY_INSTALL_IDS[0]]
    seen: list[str] = []
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("CREATE FUNCTION public.current_setting(integer) RETURNS text LANGUAGE sql AS 'SELECT ''untrusted''::text'")
        before = tables.capture_table_catalog(connection, witness)
        listener = partial(_record_execution, seen=seen)
        event.listen(connection, "before_cursor_execute", listener)
        try:
            control.execute_verified_unparsed_control(connection, witness, before, source)
        finally:
            event.remove(connection, "before_cursor_execute", listener)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    assert "Q60_CONTROL_READ_OVERLOAD_BINDING_UNPROVEN" in str(refused.value.orig)
    assert source.decode() not in seen
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("identity", _MISSING_INSTALL_IDS)
def test_original_install_missing_closure_is_not_synthesized(real_i: RealIState, identity: str) -> None:
    """参数为真实I及九份有正式前驱的原件；返回无；缺正式Q60目录/原守卫必须稳定PG拒绝，不造替身或标成功。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), _sources()[identity])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate in ("55000", "42P01", "42883", "42704")
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("identity", tuple(control._INSTALL_PINS))
def test_each_install_source_drift_is_rejected_before_original_exec(real_i: RealIState, identity: str) -> None:
    """参数为真实I和14份install身份；返回无；每份原件单字节漂移均前置55000，全根目录/权限不变。"""
    test_unknown_source_never_generic_executes(real_i, _sources()[identity] + b"\n")


@pytest.mark.parametrize("identity", _ROLE_IDS)
def test_each_original_role_has_seven_false_no_members_no_extra_objects(real_i: RealIState, identity: str) -> None:
    """参数为真实I及13个原角色步骤；返回无；原文执行后七false、成员、完整差集或根恢复不符抛异常。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    source = _sources()[identity]
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        result = control.execute_verified_unparsed_control(connection, witness, before, source)
        assert result["result"] == "pass" and result["source_semantics_match"] is result["exact_object_delta"] is True
        assert result["catalog"] == tables.capture_table_catalog(connection, witness)
        row = record(result["catalog_row"])
        assert row["oid"] == str(result["oid"])
        for field in ("rolcanlogin", "rolinherit", "rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls"):
            assert row[field] is False
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def _rewrite(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
             context: ExecutionContext, executemany: bool, *, expected: str, actual: str) -> tuple[str, SqlParameters]:
    """参数为SQL执行事件和测试专用原/错语句；返回改写后语句/参数；无预期异常，不修改生产源。"""
    del connection, cursor, context, executemany
    return (actual if statement == expected else statement), parameters


@pytest.mark.parametrize(("old", "new"), [(b"NOLOGIN", b"LOGIN"), (b"NOINHERIT", b"INHERIT"), (b"NOSUPERUSER", b"SUPERUSER"),
    (b"NOCREATEDB", b"CREATEDB"), (b"NOCREATEROLE", b"CREATEROLE"), (b"NOREPLICATION", b"REPLICATION"), (b"NOBYPASSRLS", b"BYPASSRLS")])
def test_wrong_actual_role_attribute_is_not_blessed_by_correct_source(real_i: RealIState, old: bytes, new: bytes) -> None:
    """参数为真实I及每个属性的错误执行；返回无；正确原source不得接纳错属性，55000后全根恢复。"""
    source = _sources()[_ROLE_IDS[0]]
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        rewrite = partial(_rewrite, expected=source.decode(), actual=source.replace(old, new).decode())
        event.listen(connection, "before_cursor_execute", rewrite, retval=True)
        try:
            control.execute_verified_unparsed_control(connection, witness, before, source)
        finally:
            event.remove(connection, "before_cursor_execute", rewrite)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("suffix", ["; CREATE ROLE q60_unexpected_role NOLOGIN", "; CREATE TABLE dayu_platform.q60_unexpected(id integer)",
    "; GRANT dayu_platform_app TO dayu_bounded_brief_registry_reviewer"])
def test_extra_object_or_membership_is_rejected(real_i: RealIState, suffix: str) -> None:
    """参数为真实I和额外角色/表/成员变更；返回无；任一额外目录差量必须55000且全根回滚。"""
    source = _sources()[_ROLE_IDS[0]]
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        rewrite = partial(_rewrite, expected=source.decode(), actual=source.decode() + suffix)
        event.listen(connection, "before_cursor_execute", rewrite, retval=True)
        try:
            control.execute_verified_unparsed_control(connection, witness, before, source)
        finally:
            event.remove(connection, "before_cursor_execute", rewrite)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("identity", (_ROLE_IDS[0], "a028:s0001"))
def test_existing_role_is_never_adopted_even_with_seven_false(real_i: RealIState, identity: str) -> None:
    """参数为真实I和直接/条件角色原文；返回无；新建同名或真M3既有ACK角色都不得被收养，42501后全根恢复。"""
    source = _sources()[identity]
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        if identity != "a028:s0001":
            connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        before = tables.capture_table_catalog(connection, witness)
        assert any(row["rolname"] == control.inspect_control_source(source).role for row in tables.guard._entries(before, "roles"))
        control.execute_verified_unparsed_control(connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("source", [b"DO $$ BEGIN PERFORM 1; END $$;", b"CREATE ROLE q60_unapproved NOLOGIN NOINHERIT;", b"SELECT 1;"])
def test_unknown_source_never_generic_executes(real_i: RealIState, source: bytes) -> None:
    """参数为真实I及未白名单DO/ROLE/SELECT；返回无；不能因目录不变或语法可解析放行，55000后全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), source)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


def test_single_byte_source_drift_fails_before_execution(real_i: RealIState) -> None:
    """参数为真实I；返回无；即使仅注释漂移也不能换SHA收养，必须前置拒绝且根恢复。"""
    source = _sources()[_ROLE_IDS[0]] + b"\n"
    test_unknown_source_never_generic_executes(real_i, source)


@pytest.mark.parametrize("identity", ("a102:s0008", "a108:s0001", "a114:s0018", "a100:s0003"))
def test_surgery_and_unfrozen_extension_are_real_pg_preexecution_blocks(real_i: RealIState, identity: str) -> None:
    """参数为真实I和真实手术/扩展原文；返回无；不执行/不假称assert，0A000后全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), _sources()[identity])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("identity", _ASSERT_IDS)
def test_missing_real_assertion_predecessors_are_blocked_not_faked(real_i: RealIState, identity: str) -> None:
    """参数为真实I和五份原断言；返回无；缺原Q60/守卫/manifest闭包必须原生缺件拒绝，不造对象凑pass。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), _sources()[identity])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate in ("42704", "42883", "42P01")
    _restored(real_i, original, anchor)


@lru_cache(maxsize=1)
def _native_parent_units() -> tuple[tuple[bytes, ...], tuple[bytes, ...], tuple[bytes, ...]]:
    """参数无；返回固定P1真实87表、全部主/唯一键及5个原incident FK；源已双pin，任何形态漂移抛异常。"""
    units, _ = control._policy_sources()
    creates: list[bytes] = []
    unique: list[bytes] = []
    incident: list[bytes] = []
    for identity, source in units.items():
        if not identity.startswith("a015:"):
            continue
        statement = parse_statement(source)
        if "CreateStmt" in statement:
            creates.append(source)
        elif "AlterTableStmt" in statement:
            for command in array(record(statement["AlterTableStmt"])["cmds"]):
                node = record(record(command)["AlterTableCmd"])
                if node["subtype"] != "AT_AddConstraint":
                    continue
                constraint = record(record(node["def"])["Constraint"])
                if constraint["contype"] in ("CONSTR_PRIMARY", "CONSTR_UNIQUE"):
                    unique.append(source)
                if constraint.get("conname") in _INCIDENT_FKS:
                    incident.append(source)
    assert len(creates) == 87 and len(incident) == 5
    return tuple(creates), tuple(unique), tuple(incident)


def _create_function(name: str) -> bytes:
    """参数为原函数名；返回固定原CREATE字节；不唯一或缺件抛断言，不生成stub。"""
    units, _ = control._policy_sources()
    matches: list[bytes] = []
    for source in units.values():
        if name.encode() not in source[:500] or b"CREATE FUNCTION" not in source[:300]:
            continue
        statement = parse_statement(source)
        if "CreateFunctionStmt" not in statement:
            continue
        names = control._strings(record(statement["CreateFunctionStmt"])["funcname"])
        if names == ("dayu_platform", name):
            matches.append(source)
    assert len(matches) == 1, name
    return matches[0]


def _prepare_original_p1_tables(connection: Connection) -> None:
    """参数为测试根连接；返回无并安装87份固定原CREATE；缺件/原DDL失败直接传播，不造量表或父表替身。"""
    creates, _, _ = _native_parent_units()
    for source in creates:
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})


@pytest.mark.parametrize("identity", ("a123:s0001", "a127:s0001"))
def test_original_install_artifact_invariants_on_real_p1_table(real_i: RealIState, identity: str) -> None:
    """参数为真实I与两个原artifact断言；返回无；原P1真表无冲突时每个原条件false/目录不变且全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _prepare_original_p1_tables(connection)
        before = tables.capture_table_catalog(connection, witness)
        result = control.execute_verified_unparsed_control(connection, witness, before, _sources()[identity])
        assert result["catalog"] == before and result["result"] == "pass"
        invariants = array(result["invariants"])
        assert len(invariants) == (1 if identity == "a123:s0001" else 2)
        assert all(record(value)["actual_failure_condition"] is False for value in invariants)
        assert any(record(proof).get("read_relation") == "dayu_platform.quant_artifacts" for proof in array(result["callee_proofs"]))
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def _prepare_original_brief_guard(connection: Connection) -> None:
    """参数为测试根；返回无并装原P1/原seal守卫/原双trigger及ALWAYS；不执行守卫正文或造假的callee/表。"""
    _prepare_original_p1_tables(connection)
    units, _ = control._policy_sources()
    connection.exec_driver_sql(units["a090:s0004"].decode(), execution_options={"no_parameters": True})
    connection.exec_driver_sql("ALTER FUNCTION dayu_platform._guard_brief_input_seal_v1() OWNER TO dayu_platform_function_owner")
    for identity in ("a090:s0005", "a090:s0006", "a090:s0009", "a090:s0011"):
        connection.exec_driver_sql(units[identity].decode(), execution_options={"no_parameters": True})


@pytest.mark.parametrize("wrong_attachment", [False, True])
def test_original_install_finite_loop_reads_original_guard_and_each_attachment(real_i: RealIState, wrong_attachment: bool) -> None:
    """参数为真实I及是否禁用第二原trigger；返回无；原a114需真实5个条件/2次读取，错绑定55000且全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    if wrong_attachment:
        with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            _prepare_original_brief_guard(connection)
            connection.exec_driver_sql("ALTER TABLE dayu_platform.human_decision_brief_input_items DISABLE TRIGGER trg_brief_input_item_seal_v1")
            control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), _sources()["a114:s0001"])
        assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    else:
        with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            _prepare_original_brief_guard(connection)
            before = tables.capture_table_catalog(connection, witness)
            result = control.execute_verified_unparsed_control(connection, witness, before, _sources()["a114:s0001"])
            assert result["result"] == "pass" and result["catalog"] == before
            invariants = array(result["invariants"])
            assert len(invariants) == 5 and all(record(value)["actual_failure_condition"] is False for value in invariants)
            reads = [record(value) for value in array(result["callee_proofs"]) if record(value).get("record_variable") == "attachment"]
            assert len(reads) == 2 and all(row["found"] is True for row in reads)
            trigger_names: set[str] = set()
            for value in invariants:
                binding = record(record(value)["bindings"])
                name = binding.get("trigger_name")
                if name is not None:
                    assert isinstance(name, str)
                    trigger_names.add(name)
            assert trigger_names == {"trg_brief_input_seal_v1", "trg_brief_input_item_seal_v1"}
            raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def test_wrong_executed_install_noop_cannot_skip_second_attachment(real_i: RealIState) -> None:
    """参数为真实I；返回无；正确原source/错执行noop时第二轮attachment失败必须由post检出55000，不依赖原DO抛错。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    source = _sources()["a114:s0001"]
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _prepare_original_brief_guard(connection)
        connection.exec_driver_sql("ALTER TABLE dayu_platform.human_decision_brief_input_items DISABLE TRIGGER trg_brief_input_item_seal_v1")
        before = tables.capture_table_catalog(connection, witness)
        rewrite = partial(_rewrite, expected=source.decode(), actual="DO $$ BEGIN NULL; END $$;")
        event.listen(connection, "before_cursor_execute", rewrite, retval=True)
        try:
            control.execute_verified_unparsed_control(connection, witness, before, source)
        finally:
            event.remove(connection, "before_cursor_execute", rewrite)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert "Q60_CONTROL_ASSERTION_INVARIANT_NOT_PROVEN" in str(refused.value.orig)
    _restored(real_i, original, anchor)


def _prepare_ledger_assertion(connection: Connection) -> None:
    """参数为测试根；安装真实P1行类型及原账本断言所检查的原函数/最小owner ACL，不执行经济writer或诊断链。"""
    creates, _, _ = _native_parent_units()
    for source in creates:
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    for name in ("_economic_hash_v1_internal", "encode_pg_retained_json_value_v1", "_outcome_cut_hash_v1", "_outcome_cut_q74_valid_v1", "_outcome_cut_ledger_v1", "_read_brief_policy_authority_v1"):
        source = _create_function(name)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        identity: JsonValue = connection.exec_driver_sql("SELECT p.oid::regprocedure::text FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='dayu_platform' AND p.proname=%s", (name,)).scalar_one()
        assert isinstance(identity, str)
        connection.exec_driver_sql(f"ALTER FUNCTION {identity} OWNER TO dayu_platform_function_owner")
        connection.exec_driver_sql(f"REVOKE ALL ON FUNCTION {identity} FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor")
    connection.exec_driver_sql(_create_function("_assert_brief_ledger_gate_profile_v1").decode(), execution_options={"no_parameters": True})


def test_original_bare_select_checks_real_profile_not_catalog_noop(real_i: RealIState) -> None:
    """参数为真实I；返回无；只装原P1/原函数后实际原SELECT必须证明原bodyhash/owner/ACL不变量并全根回滚。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _prepare_ledger_assertion(connection)
        before = tables.capture_table_catalog(connection, witness)
        result = control.execute_verified_unparsed_control(connection, witness, before, _sources()["a087:s0004"])
        assert result["result"] == "pass" and result["invariants"] and result["callee_proofs"]
        assert result["catalog"] == before
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def test_original_bare_select_rejects_wrong_real_predecessor_body(real_i: RealIState) -> None:
    """参数为真实I；返回无；已真装前驱但原账本函数body漂移不能因目录无变化而放行，原断言55000且全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _prepare_ledger_assertion(connection)
        connection.exec_driver_sql("CREATE OR REPLACE FUNCTION dayu_platform._outcome_cut_hash_v1(p_domain text,p_value jsonb) RETURNS character(64) LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC' AS 'SELECT repeat(''0'',64)::character(64)'")
        control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), _sources()["a087:s0004"])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


def _prepare_native_incident_invariants(connection: Connection) -> None:
    """参数为测试根；只装原P1表/键、原incident守卫及原双向constraint triggers；不造表/函数/证据行替身。"""
    creates, unique, foreign = _native_parent_units()
    for source in (*creates, *unique, *foreign):
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    directory = "../full88-knowledge-SQL-performance-and-install-fix-20261024/"
    guard_source = read_source(_ROOT, _ROOT.parent, directory + "guard_incident_knowledge_exact_one_v1.sql")
    assert sha256(guard_source).hexdigest() == "edba0563cef706798c3aa9ebf072e880c8873613868268cc0f7f2997ba32947d"
    connection.exec_driver_sql(guard_source.decode(), execution_options={"no_parameters": True})
    connection.exec_driver_sql("ALTER FUNCTION dayu_platform.guard_incident_knowledge_exact_one_v1() OWNER TO dayu_platform_function_owner")
    trigger_source = read_source(_ROOT, _ROOT.parent, directory + "knowledge-triggers.sql")
    assert sha256(trigger_source).hexdigest() == "ecc74874428b0a49ebcc84532579d6ef6f210157175be08ae17396735a622f10"
    count = 0
    for span in sql_spans(trigger_source):
        source = trigger_source[span.start:span.end]
        statement = parse_statement(source)
        if "CreateTrigStmt" in statement and record(statement["CreateTrigStmt"])["trigname"] == "ct_incident_knowledge_exact_one":
            connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
            count += 1
    assert count == 2


@pytest.mark.parametrize("missing_fk", [False, True])
def test_original_incident_verify_uses_real_two_guards_and_five_validated_fks(real_i: RealIState, missing_fk: bool) -> None:
    """参数为真实I和是否删除一个原FK；返回无；原DO须实际核验2守卫/5FK，不满足23514，满足后仍全根回滚。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    if missing_fk:
        with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            _prepare_native_incident_invariants(connection)
            connection.exec_driver_sql("ALTER TABLE dayu_platform.human_decision_safety_incident_commits DROP CONSTRAINT fk_incident_commit_prior")
            control.execute_verified_unparsed_control(connection, witness, tables.capture_table_catalog(connection, witness), _sources()["a132:s0001"])
        assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "23514"
    else:
        with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            _prepare_native_incident_invariants(connection)
            before = tables.capture_table_catalog(connection, witness)
            result = control.execute_verified_unparsed_control(connection, witness, before, _sources()["a132:s0001"])
            assert result["result"] == "pass" and result["catalog"] == before
            invariants = array(result["invariants"])
            assert len(invariants) == 1 and record(invariants[0])["actual_failure_condition"] is False
            raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)
