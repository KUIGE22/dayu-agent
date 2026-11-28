"""真实0010/I上证明创建后读取、源语义/对象全集检查与缺依赖全根回滚，不签发新 I。"""

from hashlib import sha256
from functools import lru_cache
from pathlib import Path

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source
from utils import q60_post_create as guard
from utils import q60_creation_policy_baseline as creation_policy

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_POSITIVE_ID = "a000:s1611"
_POSITIVE_SIGNATURE = "dayu_platform.knowledge_int4_json_v1(integer)"
_MISSING = "dayu_platform._rr_t_uuid_2a898bc9(pg_catalog.json)"


@lru_cache(maxsize=1)
def _inventory() -> tuple[dict[str, JsonValue], dict[str, tuple[str, ...]]]:
    """参数无；返回本模块一次核验的完整输入与图；身份漂移抛断言，不用数据库采样签发预期。"""
    raw = (_ROOT / order._ORDER).read_bytes()
    assert sha256(raw).hexdigest() == _BASE_SHA
    base = order.from_sources(_ROOT, _ROOT.parent)
    order.validate_order(raw, base)
    grouped: dict[str, list[str]] = {}
    for item in order.rows(base, "objects"):
        if item["object_type"] != "function":
            continue
        signature = order.text_value(item["target"])
        grouped.setdefault(signature.split("(", 1)[0], []).append(signature)
    bindings = {name: tuple(dict.fromkeys(signatures)) for name, signatures in grouped.items()}
    return base, bindings


def _source(identity: str) -> tuple[bytes, str, dict[str, tuple[str, ...]]]:
    """参数为固定步骤键；逐次重核原 v1、选中整份源与 selector；返回原文/摘要/图，漂移抛断言。"""
    base, bindings = _inventory()
    assert sha256((_ROOT / order._ORDER).read_bytes()).hexdigest() == _BASE_SHA
    step = next(step for step in order.rows(base, "steps") if step["id"] == identity)
    selector = step["selector"]
    assert isinstance(selector, list) and len(selector) == 2
    start, end = selector
    assert type(start) is int and type(end) is int
    path = order.text_value(step["source"])
    raw = read_source(_ROOT, _ROOT.parent, path)
    asset = next(item for item in order.rows(base, "assets") if item["path"] == path)
    assert len(raw) == asset["bytes"] and sha256(raw).hexdigest() == asset["sha256"]
    source = raw[start:end]
    assert sha256(source).hexdigest() == step["sha256"]
    return source, order.text_value(step["sha256"]), bindings


def _assert_original(real_i: RealIState, before: bytes) -> None:
    """参数为真实 I 与根事务前像；返回无；目录、版本、回执或严格准入漂移抛断言。"""
    assert _snapshot(real_i.engine) == before
    with real_i.engine.begin() as connection:
        require_human_session_schema(connection, acquire_migration_lock(connection))
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0010_agent_run_outcomes"
        assert connection.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalar_one() == "0009_human_sessions"


def test_original_scalar_create_is_verified_using_actual_oid_and_source(real_i: RealIState) -> None:
    """参数为真实 I；返回无；原标量 CREATE 后未读取真实身份或未逐属性核验时抛断言。"""
    source, digest, bindings = _source(_POSITIVE_ID)
    before = _snapshot(real_i.engine)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        receipt = guard.execute_checked_function_create(connection, witness, source, digest, bindings)
        assert receipt.class_name == "pg_catalog.pg_proc" and receipt.oid > 0
        assert receipt.source_sha256 == digest and len(receipt.catalog_sha256) == len(digest)
        assert connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::bigint", (_POSITIVE_SIGNATURE,)).scalar_one() == receipt.oid
        assert connection.exec_driver_sql("SELECT dayu_platform.knowledge_int4_json_v1(123)").scalar_one() == "123"
        print(f"POST_CREATE_PASS: original { _POSITIVE_ID }; actual class/OID={receipt.class_name}/{receipt.oid}; exact one new routine; source/body/owner/ACL/config/return/args PASS; no precomputed OID")
        connection.rollback()
    _assert_original(real_i, before)


def test_original_step2_create_success_does_not_bypass_missing_dependency(real_i: RealIState) -> None:
    """参数为真实 I；返回无；PL/pgSQL 创建成功后缺依赖未被强制拒绝或回滚不全时抛断言。"""
    source, digest, bindings = _source("a004:s0008")
    before = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        guard.execute_checked_function_create(connection, witness, source, digest, bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "42883"
    assert refused.value.orig.diag.message_primary == "Q60_BODY_DEPENDENCY_MISSING:" + _MISSING
    _assert_original(real_i, before)
    print(f"POST_CREATE_FAIL: original step2; native SQLSTATE={refused.value.orig.sqlstate} message={refused.value.orig.diag.message_primary}; catalog guard ran before dependency gate; original0010/0009/I restored")


def test_policy_entry_preserves_original_step2_asset_order_block(real_i: RealIState) -> None:
    """参数为真实 I；返回无；仅转移判据后越过原资产顺序阻断或产生残留时抛断言。"""
    source, _, bindings = _source("a004:s0008")
    policy = creation_policy.build_policy(_ROOT, _ROOT.parent)
    step = next(item for item in order.rows(policy, "steps") if item["id"] == "a004:s0008")
    assert step["static_unresolved"] == ["asset_order"] and step["status"] == "unresolved"
    assert step["transferred_issues"] == ["body_dependencies", "catalog"]
    before = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        guard.execute_policy_function_create(connection, acquire_migration_lock(connection), step, source, bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == "Q60_EXECUTION_STATIC_OR_HANDLER_BLOCKED"
    _assert_original(real_i, before)
    print("POST_CREATE_POLICY: step2 asset_order remains blocked; SQLSTATE=0A000 message=Q60_EXECUTION_STATIC_OR_HANDLER_BLOCKED; zero residual objects")


@pytest.mark.parametrize(("body", "diagnostic"), [
    ("BEGIN RETURN pg_catalog.length(p_value::text)::text; END;", "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED"),
    ("BEGIN RETURN p_value::text || 'suffix'; END;", "Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED"),
    ("BEGIN EXECUTE 'SELECT 1'; RETURN p_value::text; END;", "Q60_BODY_DYNAMIC_BINDING_REQUIRES_VERIFIER"),
])
def test_unsupported_body_is_not_mislabeled_as_dependency_free(real_i: RealIState, body: str, diagnostic: str) -> None:
    """参数为真实 I 与故障专用正文；返回无；未完整绑定的调用/运算/动态 SQL 被放行或残留时抛断言。"""
    source, _, bindings = _source(_POSITIVE_ID)
    original = guard.compile_function_source(source)
    mutated = source.replace(original.body.encode(), body.encode())
    assert mutated != source
    before = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        guard.execute_checked_function_create(connection, acquire_migration_lock(connection),
            mutated, sha256(mutated).hexdigest(), bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == diagnostic
    _assert_original(real_i, before)
    print(f"POST_CREATE_UNSUPPORTED: SQLSTATE=0A000 message={diagnostic}; root rollback exact")


@pytest.mark.parametrize(("case", "mutation", "diagnostic"), [
    ("extra-function", "CREATE FUNCTION dayu_platform.q60_unexpected_side_object() RETURNS integer LANGUAGE sql AS 'SELECT 1'", "Q60_POST_CREATE_OBJECT_SET_MISMATCH"),
    ("extra-table", "CREATE TABLE dayu_platform.q60_unexpected_table(id integer)", "Q60_POST_CREATE_UNEXPECTED_CATALOG_MUTATION:types"),
    ("missing-function", "DROP FUNCTION dayu_platform.knowledge_int4_json_v1(integer)", "Q60_POST_CREATE_OBJECT_SET_MISMATCH"),
    ("changed-cost", "ALTER FUNCTION dayu_platform.knowledge_int4_json_v1(integer) COST 101", "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:procost"),
    ("changed-argument-name", "DROP FUNCTION dayu_platform.knowledge_int4_json_v1(integer); CREATE FUNCTION dayu_platform.knowledge_int4_json_v1(other_name integer) RETURNS text LANGUAGE sql AS 'SELECT other_name::text'", "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:prosrc"),
])
def test_no_extra_missing_or_source_drift_can_pass(real_i: RealIState, case: str,
        mutation: str, diagnostic: str) -> None:
    """参数为真实 I 与目录负例；返回无；实际多/少/漂移对象放行或回滚不全时抛断言。"""
    source, _, bindings = _source(_POSITIVE_ID)
    before = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        catalog = guard.capture_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        connection.exec_driver_sql(mutation, execution_options={"no_parameters": True})
        guard.verify_created_function(connection, witness, catalog, source, bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == diagnostic
    _assert_original(real_i, before)
    print(f"POST_CREATE_REJECT: {case} SQLSTATE={refused.value.orig.sqlstate} message={diagnostic}; root rollback exact")


def test_existing_function_oid_cannot_be_adopted_or_replaced(real_i: RealIState) -> None:
    """参数为真实 I；返回无；重复函数被静默接管、替换或错误诊断不符时抛断言。"""
    source, digest, bindings = _source(_POSITIVE_ID)
    before = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        guard.execute_checked_function_create(connection, witness, source, digest, bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "42723"
    _assert_original(real_i, before)
    print(f"POST_CREATE_REJECT: preexisting function SQLSTATE={refused.value.orig.sqlstate} message={refused.value.orig.diag.message_primary}; no adoption")
