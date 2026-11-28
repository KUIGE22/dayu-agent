"""真实I独占根中的互递归三TABLE函数控制实验；不把同构控制组当作395原件正式安装证据。"""

from dataclasses import replace
from functools import partial
import json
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
from utils import q60_recursive_function_group as group
from utils import q60_table_post_create as tables
from utils.q60_pg16_ast import array, record

pytestmark = pytest.mark.integration
_WAIT_SECONDS = 10.0
_POLL_SECONDS = 0.05
_ROLLBACK = "Q60_RECURSIVE_GROUP_ROOT_ROLLBACK"
_TEMPLATE = """CREATE FUNCTION dayu_platform.q60_group_{name}(p_value json,p_rows json[],p_depth integer,p_total bigint)
RETURNS TABLE(raw_bytes bytea,source_roster json[],leaf_count bigint)
LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL SAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on AS $body$
BEGIN
    IF p_depth<0 THEN RAISE EXCEPTION 'Q60_GROUP_BODY_MUST_NOT_RUN'; END IF;
    IF p_depth=0 THEN
        raw_bytes:=NULL; source_roster:=p_rows; leaf_count:=p_total;
        RETURN NEXT; RETURN;
    END IF;
    {external}RETURN QUERY SELECT * FROM dayu_platform.q60_group_{next}(p_value,p_rows,p_depth-1,p_total);
END;
$body$;"""
_PINS = (
    ("alpha", "beta", "47edca12967287ff14fcfcca4653f4eb0c2677e7db9a2dc79afc2dda13422016"),
    ("beta", "gamma", "2024751240f91579c0aeaea6c19e2279f6d7cad58062006c143d241bdf86af95"),
    ("gamma", "alpha", "a8b2f107e8eeaa7765aacb00259c4492af2e475317dd5e8b012e408215d7c70f"),
)
_EXTERNAL_PIN = "5d762a7307c6c0695e4d429537eb310ba2b3df62be0c7add6fc3a5c94aa409d8"
_REPLACE_PIN = "a9fb43bc66480bec99ac98c844b1298d723c774bdc63775df76576c16b3060c7"
_MISSING_TYPE_PIN = "4f1a85ddb673549ee2e30d60c567015e6b410a5bd27a783238bfe1d7c2105816"
_EXTERNAL_SIGNATURE = "dayu_platform.q60_group_external(pg_catalog.int4)"


class _Rollback(Exception):
    """控制实验完成后强制退出整根，不提交函数、角色或设置。"""


@pytest.fixture(scope="module", autouse=True)
def _quiesce_own_cluster(real_i: RealIState) -> None:
    """参数为本模块独占真实I；返回无；暂停本集群维护并等待零worker，超时抛断言，不裁减TOAST/目录字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _WAIT_SECONDS
        while True:
            if connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off" and connection.exec_driver_sql("SELECT count(*) FROM pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one() == 0:
                break
            assert monotonic() < deadline
            sleep(_POLL_SECONDS)


def _snapshot(engine: Engine) -> bytes:
    """参数为独占引擎；返回严格I及原锁下完整目录/TOAST/依赖/设置字节；准入或读取失败传播。"""
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        snapshot: dict[str, JsonValue] = {"catalog": tables.capture_table_catalog(connection, witness),
            "check_function_bodies": connection.exec_driver_sql("SHOW check_function_bodies").scalar_one()}
        return json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()


def _restored(state: RealIState, original: bytes, anchor: bytes) -> None:
    """参数为真实I及原目录/anchor；返回无；全根恢复或严格I、设置、ACL、TOAST任一字节不符抛断言。"""
    assert _snapshot(state.engine) == original and state.anchor.read_bytes() == anchor


def _members(external: bool = False) -> tuple[group.RecursiveFunctionSource, ...]:
    """参数为是否加入外部callee；返回独立字面量SHA的同构三TABLE函数；无预期异常，不假冒真实395身份。"""
    result: list[group.RecursiveFunctionSource] = []
    for name, successor, digest in _PINS:
        extra = "PERFORM dayu_platform.q60_group_external(p_depth);\n    " if external and name == "alpha" else ""
        source = _TEMPLATE.format(name=name, next=successor, external=extra).encode()
        result.append(group.RecursiveFunctionSource("bounded:" + name, source,
            "dayu_platform.q60_group_" + name + "(pg_catalog.json,pg_catalog.json[],pg_catalog.int4,pg_catalog.int8)",
            _EXTERNAL_PIN if extra else digest))
    return tuple(result)


def _observe(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
             context: ExecutionContext, executemany: bool, *, sources: tuple[str, ...], seen: list[str]) -> None:
    """参数为实际SQL事件及原CREATE清单；返回无并记录原文执行，CREATE时设置非off抛断言；不执行业务正文。"""
    del cursor, parameters, context, executemany
    if statement in sources:
        seen.append(statement)
        assert connection.exec_driver_sql("SHOW check_function_bodies").scalar_one() == "off"


@pytest.mark.parametrize("prior", ["on", "off"])
def test_three_table_functions_once_immediate_abi_then_group_presence_restore(real_i: RealIState, prior: str) -> None:
    """参数为真实I和设置前值；返回无；三TABLE原文一次/全部ABI/owner ACL/组内presence/前值恢复/全根不变必须成立。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("SELECT set_config('check_function_bodies',%s,true)", (prior,))
        before = tables.capture_table_catalog(connection, witness)
        seen: list[str] = []
        listener = partial(_observe, sources=tuple(member.source.decode() for member in members), seen=seen)
        event.listen(connection, "before_cursor_execute", listener)
        try:
            result = group.execute_verified_recursive_function_group(connection, witness, before, members, {})
        finally:
            event.remove(connection, "before_cursor_execute", listener)
        assert seen == [member.source.decode() for member in members]
        assert result["result"] == "pass" and result["validation_status"] == "ran"
        assert result["source_semantics_match"] is result["exact_object_delta"] is True
        assert result["check_function_bodies_restored"] == prior == connection.exec_driver_sql("SHOW check_function_bodies").scalar_one()
        assert result["installable"] is False and result["overload_resolution"] == "not_proven" and result["body_runtime"] == "not_run"
        assert record(result["group_presence"])["member_count"] == 3
        assert result["catalog"] == tables.capture_table_catalog(connection, witness)
        rows = array(result["members"])
        assert len(rows) == 3
        for value in rows:
            row = record(record(value)["catalog_row"])
            assert row["pronargs"] == 4 and row["proargmodes"] == ["i", "i", "i", "i", "t", "t", "t"]
            assert row["proargnames"] == ["p_value", "p_rows", "p_depth", "p_total", "raw_bytes", "source_roster", "leaf_count"]
            assert len(array(row["proallargtypes"])) == 7 and len(array(row["proargtypes"])) == 4
            assert row["proretset"] is row["prosecdef"] is True and row["proacl"] is None
            assert row["provolatile"] == "i" and row["proparallel"] == "s" and row["proisstrict"] is False
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def _rewrite(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
             context: ExecutionContext, executemany: bool, *, expected: str, actual: str) -> tuple[str, SqlParameters]:
    """参数为SQL执行事件和正确/错误实际DDL；返回替换后语句参数；无预期异常，不改磁盘原源或独立pin。"""
    del connection, cursor, context, executemany
    return (actual if statement == expected else statement), parameters


@pytest.mark.parametrize(("old", "new"), [
    ("Q60_GROUP_BODY_MUST_NOT_RUN", "Q60_GROUP_WRONG_BODY"),
    ("leaf_count bigint", "leaf_count integer"),
    ("source_roster json[]", "wrong_roster json[]"),
    ("IMMUTABLE", "VOLATILE"), ("CALLED ON NULL INPUT", "STRICT"),
    ("SECURITY DEFINER", "SECURITY INVOKER"), ("PARALLEL SAFE", "PARALLEL UNSAFE"),
    ("row_security=on", "row_security=off"),
    ("p_value json", "p_value text"),
])
def test_correct_source_rejects_wrong_body_table_abi_or_attributes(real_i: RealIState, old: str, new: str) -> None:
    """参数为真实I及错执行属性；返回无；立即完整pro字段验后必须55000，不能由组后presence洗白，整根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members()
    source = members[1].source.decode()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        listener = partial(_rewrite, expected=source, actual=source.replace(old, new))
        event.listen(connection, "before_cursor_execute", listener, retval=True)
        try:
            group.execute_verified_recursive_function_group(connection, witness, before, members, {})
        finally:
            event.remove(connection, "before_cursor_execute", listener)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("suffix", [
    "; CREATE TABLE dayu_platform.q60_group_unexpected(id integer)",
    "; ALTER FUNCTION dayu_platform.q60_group_beta(json,json[],integer,bigint) OWNER TO dayu_platform_function_owner",
    "; REVOKE ALL ON FUNCTION dayu_platform.q60_group_beta(json,json[],integer,bigint) FROM PUBLIC",
    "; ALTER FUNCTION dayu_platform.q60_group_beta(json,json[],integer,bigint) DEPENDS ON EXTENSION plpgsql",
])
def test_extra_object_owner_or_acl_is_not_part_of_create_group(real_i: RealIState, suffix: str) -> None:
    """参数为真实I与额外表/owner/ACL操作；返回无；本根新对象也只能CREATE声明差量，额外目录改变55000后全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members()
    source = members[1].source.decode()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        listener = partial(_rewrite, expected=source, actual=source + suffix)
        event.listen(connection, "before_cursor_execute", listener, retval=True)
        try:
            group.execute_verified_recursive_function_group(connection, witness, tables.capture_table_catalog(connection, witness), members, {})
        finally:
            event.remove(connection, "before_cursor_execute", listener)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("problem", ["missing_member", "replace", "source_drift", "signature_drift", "duplicate"])
def test_incomplete_or_unpinned_group_is_rejected_before_any_create(real_i: RealIState, problem: str) -> None:
    """参数为真实I和缺成员/替换/漂移；返回无；组前预检必须稳定拒绝，全部旧目录和设置保持原I。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members()
    if problem == "missing_member":
        members = members[:2]
    elif problem == "replace":
        members = (replace(members[0], source=members[0].source.replace(b"CREATE FUNCTION", b"CREATE OR REPLACE FUNCTION", 1), source_sha256=_REPLACE_PIN), *members[1:])
    elif problem == "source_drift":
        members = (replace(members[0], source=members[0].source + b"\n"), *members[1:])
    elif problem == "signature_drift":
        members = (replace(members[0], signature=members[0].signature.replace("int4", "int8")), *members[1:])
    else:
        members = (*members, members[0])
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        group.execute_verified_recursive_function_group(connection, witness, tables.capture_table_catalog(connection, witness), members, {})
    expected = "55000" if problem in ("source_drift", "duplicate") else "0A000"
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == expected
    _restored(real_i, original, anchor)


def test_existing_function_is_never_replaced_or_adopted(real_i: RealIState) -> None:
    """参数为真实I；返回无；根内原有同签名即使正文正确也前置42501，不替换、不改owner/ACL，根全恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(members[0].source.decode(), execution_options={"no_parameters": True})
        before = tables.capture_table_catalog(connection, witness)
        group.execute_verified_recursive_function_group(connection, witness, before, members, {})
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("present", [False, True])
def test_external_callee_must_exist_before_setting_off(real_i: RealIState, present: bool) -> None:
    """参数为真实I和外部callee是否真实存在；返回无；组外缺件必须42883，存在只证明presence、不执行外部正文且完整回滚。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members(external=True)
    bindings = {"dayu_platform.q60_group_external": (_EXTERNAL_SIGNATURE,)}
    if present:
        with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            connection.exec_driver_sql("CREATE FUNCTION dayu_platform.q60_group_external(p_value integer) RETURNS bigint LANGUAGE plpgsql AS $$BEGIN RAISE EXCEPTION 'EXTERNAL_MUST_NOT_RUN'; END;$$")
            before = tables.capture_table_catalog(connection, witness)
            result = group.execute_verified_recursive_function_group(connection, witness, before, members, bindings)
            assert result["result"] == "pass" and len(array(result["external_presence"])) == 1
            assert record(array(result["external_presence"])[0])["body_runtime"] == "not_run"
            assert result["installable"] is False
            raise _Rollback(_ROLLBACK)
    else:
        with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            group.execute_verified_recursive_function_group(connection, witness, tables.capture_table_catalog(connection, witness), members, bindings)
        assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42883"
        assert "Q60_GROUP_EXTERNAL_MISSING" in str(refused.value.orig)
    _restored(real_i, original, anchor)


def test_real_three_original_table_abis_are_supported_but_external_closure_is_missing(real_i: RealIState) -> None:
    """参数为真实I；返回无；三个真原件全部TABLE ABI可derive，但真实外callee缺失必须42883，不拿同构控制冒充正式成功。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = group.original_recursive_function_group()
    assert tuple(member.source_id for member in members) == ("a000:s1413", "a000:s1686", "a000:s1766")
    bindings = group.original_external_bindings()
    assert len(bindings) == 395
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        for member, input_count, output_count in zip(members, (14, 14, 17), (11, 8, 9), strict=True):
            expected = group._source_expectations(connection, member)
            assert expected["pronargs"] == input_count and len(array(expected["proallargtypes"])) == input_count + output_count
            assert expected["proargmodes"] == ["i"] * input_count + ["t"] * output_count
            assert expected["proretset"] is True and expected["prorettype"] == "2249"
            report, calls = group._body_calls(member.source)
            assert record(report["body"])["native_plpgsql_status"] == "parsed" and calls
        group.execute_verified_recursive_function_group(connection, witness, tables.capture_table_catalog(connection, witness), members, bindings)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42883"
    assert "Q60_GROUP_EXTERNAL_MISSING:dayu_platform._rr_g02_check_opening_funding_v1" in str(refused.value.orig)
    _restored(real_i, original, anchor)


def test_external_body_cast_type_cannot_be_deferred_with_group_members(real_i: RealIState) -> None:
    """参数为真实I；返回无；正文外部cast类型不是组内callee，必须实际42704前置拒绝，不由check_bodies off掩盖。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    members = _members()
    first = replace(members[0], source=members[0].source.replace(b"raw_bytes:=NULL", b"raw_bytes:=NULL::dayu_platform.q60_missing_type"), source_sha256=_MISSING_TYPE_PIN)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        group.execute_verified_recursive_function_group(connection, witness, tables.capture_table_catalog(connection, witness), (first, *members[1:]), {})
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42704"
    assert "Q60_GROUP_EXTERNAL_TYPE_MISSING" in str(refused.value.orig)
    _restored(real_i, original, anchor)


def _drop_on_restore(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                     context: ExecutionContext, executemany: bool) -> None:
    """参数为实际SQL事件；返回无；在组后恢复设置时移除组员，用于证明最终presence必须实际查，不触碰旧对象。"""
    del cursor, parameters, context, executemany
    if statement == "SELECT pg_catalog.set_config('check_function_bodies',%s,true)":
        connection.exec_driver_sql("DROP FUNCTION dayu_platform.q60_group_gamma(json,json[],integer,bigint)")


def test_group_member_presence_is_actually_checked_after_guc_restore(real_i: RealIState) -> None:
    """参数为真实I；返回无；三函数立即验后均通过但组后少一成员仍必须42883，全根函数/设置/TOAST恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        event.listen(connection, "before_cursor_execute", _drop_on_restore)
        try:
            group.execute_verified_recursive_function_group(connection, witness, before, _members(), {})
        finally:
            event.remove(connection, "before_cursor_execute", _drop_on_restore)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42883"
    assert "Q60_GROUP_FINAL_MEMBER_PRESENCE_MISSING" in str(refused.value.orig)
    _restored(real_i, original, anchor)


def test_guc_restore_failure_cannot_be_reported_as_group_success(real_i: RealIState) -> None:
    """参数为真实I；返回无；故意跳过SET LOCAL前值恢复必须55000，而失败根退出后原设置/目录仍完整恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        assert connection.exec_driver_sql("SHOW check_function_bodies").scalar_one() == "on"
        listener = partial(_rewrite, expected="SELECT pg_catalog.set_config('check_function_bodies',%s,true)", actual="SELECT %s::text")
        event.listen(connection, "before_cursor_execute", listener, retval=True)
        try:
            group.execute_verified_recursive_function_group(connection, witness, before, _members(), {})
        finally:
            event.remove(connection, "before_cursor_execute", listener)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert "Q60_GROUP_SETTING_RESTORE_MISMATCH" in str(refused.value.orig)
    _restored(real_i, original, anchor)
