"""在真实0010/I上执行原 Q60 前缀，验证延迟依赖阻断、逐步目录及原生故障全根回滚。"""

from hashlib import sha256
import json
from pathlib import Path

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import DEFAULT_ORGANIZATION_ID
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock, MigrationLockWitness
from tests.integration.investment.test_b0_q60_real_i_frontier import (
    RealIState, _CATALOG, _snapshot, real_i as real_i,
)
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_PLAN = _ROOT / "docs/plans/q60-formal-20261125/install-order-v1.json"
_PLAN_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_STEP_TWO = "a004:s0008"
_SIGNATURE = "dayu_platform._m1_new_policy_component_values_candidate_v1(bytea,uuid,text)"
_MISSING = "dayu_platform._rr_t_uuid_2a898bc9(json)"
_MISSING_MESSAGE = f"function {_MISSING} does not exist"
_FAULT = "Q60_PREFIX_STEP2_FAILURE"
_SOURCE_BODY_OPEN = "AS $body$"
_SOURCE_BODY_CLOSE = "$body$;"


def _document(raw: bytes | str) -> dict[str, JsonValue]:
    """参数为目录 JSON；返回严格对象；形状或 JSON 不合法抛 ValueError。"""
    value: JsonValue = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Q60_PREFIX_CATALOG_INVALID")
    return value


def _pinned_step_two() -> bytes:
    """参数无；返回固定 step2 原始字节；清单、来源、选择器或前驱身份漂移抛异常。"""
    raw = _PLAN.read_bytes()
    assert sha256(raw).hexdigest() == _PLAN_SHA
    expected = order.from_sources(_ROOT, _ROOT.parent)
    order.validate_order(raw, expected)
    steps = order.rows(expected, "steps")
    step = steps[1]
    assert steps[0]["id"] == "external:original-0010-real-I-and-M3-0009"
    assert step["id"] == _STEP_TWO and step["object_type"] == "function"
    assert step["status"] == "unresolved" and step["requires"] == [steps[0]["id"]]
    source = read_source(_ROOT, _ROOT.parent, order.text_value(step["source"]))
    selector = step["selector"]
    assert isinstance(selector, list) and len(selector) == 2
    start, end = selector
    assert type(start) is int and type(end) is int
    result = source[start:end]
    assert sha256(result).hexdigest() == step["sha256"]
    predecessor = [(ordinal, row) for ordinal, row in enumerate(steps, 1)
                   if row["object"] == "function:dayu_platform._rr_t_uuid_2a898bc9(pg_catalog.json)"]
    assert predecessor[0][0] == 5931 and predecessor[0][1]["id"] == "a000:s1383"
    print("Q60_PREFIX_PLAN: step2=a004:s0008; missing prerequisite declaration is step5931=a000:s1383; fixed v1 unchanged")
    return result


def _routine_oid(row: dict[str, JsonValue]) -> str:
    """参数为 PG JSON 例程目录行；返回正十进制 OID 文本；错误形状或类型抛断言。"""
    identity = row["oid"]
    assert isinstance(identity, str) and identity.isascii() and identity.isdecimal() and int(identity) > 0
    return identity


def _assert_checkpoint(connection: Connection, witness: MigrationLockWitness,
        before: bytes, source: bytes) -> None:
    """参数为同根连接/锁、原目录与 CREATE 原件；返回无；新对象或旧目录不符即抛断言。"""
    assert_migration_lock(connection, witness)
    raw: JsonValue = connection.exec_driver_sql(_CATALOG, execution_options={"no_parameters": True}).scalar_one()
    assert isinstance(raw, str)
    original, current = _document(before), _document(raw)
    assert current.keys() == original.keys()
    for key in original:
        if key != "routines":
            assert current[key] == original[key], key
    original_routines = order.rows(original, "routines")
    current_routines = order.rows(current, "routines")
    original_oids = {_routine_oid(row) for row in original_routines}
    added = [row for row in current_routines if _routine_oid(row) not in original_oids]
    assert len(added) == 1
    assert [row for row in current_routines if _routine_oid(row) in original_oids] == original_routines
    routine = added[0]
    assert routine["proname"] == "_m1_new_policy_component_values_candidate_v1"
    body = source.decode().split(_SOURCE_BODY_OPEN, 1)[1].split(_SOURCE_BODY_CLOSE, 1)[0]
    assert routine["prosrc"] == body
    assert routine["prosecdef"] is False and routine["provolatile"] == "i" and routine["proparallel"] == "s"
    assert routine["proconfig"] == ["search_path=pg_catalog, dayu_platform", "row_security=on"]
    assert routine["proacl"] is None
    assert connection.exec_driver_sql("SELECT p.proowner=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=session_user) AND p.prorettype='pg_catalog.json'::regtype FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(%s)", (_SIGNATURE,)).scalar_one() is True
    assert connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)", (_MISSING,)).scalar_one() is None
    assert_migration_lock(connection, witness)
    print(f"Q60_PREFIX_CHECKPOINT: N=1 step2/object1 CREATE success; delta=exactly1function; signature/owner/body/config/ACL match source; old catalog/head/history unchanged sha256={sha256(raw.encode()).hexdigest()}")


@pytest.mark.parametrize(("mode", "state", "message"), [
    ("missing-dependency", "42883", _MISSING_MESSAGE),
    ("injected-failure", "P0001", _FAULT),
])
def test_exact_step2_and_native_failure_restore_original_real_I(real_i: RealIState,
        mode: str, state: str, message: str) -> None:
    """参数为真实 I、故障模式及原生诊断；返回无；执行、错误或全根回滚不符抛断言。"""
    source = _pinned_step_two()
    before = _snapshot(real_i.engine)
    anchor_before = real_i.anchor.read_bytes()
    with real_i.engine.connect() as connection:
        with pytest.raises(DBAPIError) as refused, connection.begin():
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            history = read_locked_migration_authority_history(connection, witness, real_i.carrier)
            assert "".join(receipt.node for receipt in history) == "PBFEI"
            print("Q60_PREFIX_STEP1: strict real PBFEI/0010 + M3 0009 PASS")
            connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
            _assert_checkpoint(connection, witness, before, source)
            if mode == "missing-dependency":
                connection.exec_driver_sql(
                    "SELECT dayu_platform._m1_new_policy_component_values_candidate_v1(%s::bytea,%s::uuid,%s::text)",
                    (b"{}", DEFAULT_ORGANIZATION_ID, "EXECUTION"),
                )
            else:
                connection.exec_driver_sql(f"DO $fault$ BEGIN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='{_FAULT}'; END $fault$;")
        assert isinstance(refused.value.orig, PgError)
        assert refused.value.orig.sqlstate == state
        assert refused.value.orig.diag.message_primary == message
        assert not connection.in_transaction()
        print(f"Q60_PREFIX_STOP: mode={mode} step2/object1 signature={_SIGNATURE} SQLSTATE={state} message={refused.value.orig.diag.message_primary}; step3 NOT EXECUTED")
    assert _snapshot(real_i.engine) == before
    assert real_i.anchor.read_bytes() == anchor_before
    with real_i.engine.begin() as reader:
        witness = acquire_migration_lock(reader)
        require_human_session_schema(reader, witness)
        assert "".join(receipt.node for receipt in read_locked_migration_authority_history(reader, witness, real_i.carrier)) == "PBFEI"
        assert reader.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)", (_SIGNATURE,)).scalar_one() is None
    assert sha256(_PLAN.read_bytes()).hexdigest() == _PLAN_SHA
    print(f"Q60_PREFIX_ROLLBACK: mode={mode} full root PASS; original0010/0009/I catalog/history/ACL/guards/anchor byte-identical; residual=0 sha256={sha256(before).hexdigest()}")
