"""仅SELECT读取真实I对象基线与跨根锁负例；不安装对象、不改角色、头、ACL或集群配置。"""

from functools import partial
import re

import pytest
from sqlalchemy import Connection, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.schema import M3_SCHEMA_DDL
from dayu.investment.storage.migrations._f0_predecessor import _LOCK_PARENTS
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import q60_object_reference_edges as references
from utils import q60_reference_baseline as baseline
from utils.build_q60_formal_inputs import sql_spans
from utils.q60_pg16_ast import array, parse_statement, record

pytestmark = pytest.mark.integration
_ROLLBACK = "Q60_REFERENCE_BASELINE_ROOT_ROLLBACK"
_ORIGINAL_AUTHORITY_LOCK = "LOCK TABLE ONLY public.dayu_migration_authority_receipts_v1 IN SHARE ROW EXCLUSIVE MODE"
_ORIGINAL_PROTOCOL_LOCKS = frozenset((
    _ORIGINAL_AUTHORITY_LOCK,
    "LOCK TABLE ONLY dayu_platform.organizations IN ACCESS SHARE MODE NOWAIT",
    _LOCK_PARENTS.strip(),
    "LOCK TABLE ONLY public.alembic_version IN SHARE MODE",
))


class _Rollback(Exception):
    """只读断言成功后显式回滚整个测试根，不提交任何状态。"""


def _statement_kinds(value: JsonValue) -> set[str]:
    """参数为原生SQL树；返回全部语句节点类别；无预期异常，不执行树中SQL。"""
    result: set[str] = set()
    if isinstance(value, dict):
        result.update(key for key in value if key.endswith("Stmt"))
        for child in value.values():
            result.update(_statement_kinds(child))
    elif isinstance(value, list):
        for child in value:
            result.update(_statement_kinds(child))
    return result


def _only_select(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                 context: ExecutionContext, executemany: bool, *, seen: list[str]) -> None:
    """参数为实际驱动事件与观测列表；返回无；仅允许SELECT及严格I原协议固定锁，其它语句抛断言，不替换查询。"""
    del connection, cursor, parameters, context, executemany
    seen.append(statement)
    if statement.strip() in _ORIGINAL_PROTOCOL_LOCKS:
        assert _statement_kinds(parse_statement(statement.encode())) == {"LockStmt"}
        return
    # 只为原生语法观察替换驱动占位符，不改变发送给PG的语句或参数。
    observed = re.sub(r"%\([a-zA-Z_][a-zA-Z_0-9]*\)s|%s", "NULL", statement)
    assert _statement_kinds(parse_statement(observed.encode())) == {"SelectStmt"}


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为独占真实I；返回原锁及严格I下只读对象基线；准入或目录失败传播，退出根时显式回滚。"""
    result: dict[str, JsonValue] = {}
    with pytest.raises(_Rollback, match=_ROLLBACK), state.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        result = baseline.capture_reference_baseline(connection, witness)
        raise _Rollback(_ROLLBACK)
    return result


def test_real_i_baseline_exact_categories_signatures_array_types_and_read_only(real_i: RealIState) -> None:
    """参数为真实I；返回无；实际OID/全部类别/源签名/真数组/FK键和只读标志不符抛断言，根回滚后目录键不变。"""
    original = _snapshot(real_i)
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        seen: list[str] = []
        listener = partial(_only_select, seen=seen)
        event.listen(connection, "before_cursor_execute", listener)
        try:
            result = baseline.capture_reference_baseline(connection, witness)
        finally:
            event.remove(connection, "before_cursor_execute", listener)
        assert seen and result == original
        assert _ORIGINAL_AUTHORITY_LOCK in seen
        assert result["only_select_in_module"] is result["original_authority_lock_required"] is True
        assert result["only_select_transitively"] is False
        assert result["database_access"] is result["sql_executed_read_only"] is result["strict_I_verified"] is True
        assert result["installed_by_this_tool"] is result["signed_authority"] is False
        assert result["platform_head"] == "0010_agent_run_outcomes" and result["m3_head"] == "0009_human_sessions"
        objects = [record(value) for value in array(result["objects"])]
        keys = {(baseline._text(row["kind"]), baseline._text(row["name"])) for row in objects}
        assert set(baseline._KINDS) <= record(result["counts"]).keys()
        assert {"schema", "role", "relation", "index", "type", "function", "function_name", "trigger", "policy", "constraint", "primary_key", "unique_key"} <= {kind for kind, _name in keys}
        for row in objects:
            assert type(row["oid"]) is type(row["classid"]) is int
            assert baseline._oid(row["oid"]) > 0 and baseline._oid(row["classid"]) > 0
            assert baseline._text(row["name"]).startswith("dayu_")
            assert row["owner"] is None or type(row["owner"]) is int
        source = M3_SCHEMA_DDL.encode()
        for span in sql_spans(source):
            tree = parse_statement(source[span.start:span.end])
            if "CreateFunctionStmt" in tree:
                node = record(tree["CreateFunctionStmt"])
                signature = references._function(node, declaration=True)
                assert ("function", signature) in keys
                matching = next(row for row in objects if row["kind"] == "function" and row["name"] == signature)
                actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::bigint", (signature,)).scalar_one()
                assert actual == matching["oid"]
                assert ("function_name", signature.split("(", 1)[0]) in keys
        types = baseline._read_types(connection)
        array_oid: JsonValue = connection.exec_driver_sql("SELECT 'pg_catalog.uuid[]'::regtype::oid::bigint").scalar_one()
        assert types[baseline._oid(array_oid)]["canonical"] == "pg_catalog.uuid[]"
        assert not any(row["kind"] == "type" and baseline._text(row["name"]).startswith(("public.", "pg_catalog.")) for row in objects)
        assert any(row["kind"] == "type" and record(row["catalog"])["typrelid"] != 0 for row in objects)
        for row in objects:
            if row["kind"] == "unique_key":
                catalog = record(row["catalog"])
                columns = tuple(baseline._text(value) for value in array(catalog["columns"]))
                assert row["name"] == references._unique_key(baseline._text(catalog["name"]), columns).name
                assert catalog["indimmediate"] is catalog["indisvalid"] is catalog["indisready"] is catalog["indislive"] is True
        for kind, catalog in (("collation", "pg_collation"), ("operator", "pg_operator")):
            column = "collnamespace" if kind == "collation" else "oprnamespace"
            count: JsonValue = connection.exec_driver_sql("SELECT count(*) FROM pg_catalog." + catalog + " o JOIN pg_catalog.pg_namespace n ON n.oid=o." + column + " WHERE starts_with(n.nspname,'dayu_')").scalar_one()
            assert record(result["counts"])[kind] == count
        raise _Rollback(_ROLLBACK)
    assert _snapshot(real_i) == original


def test_stale_other_root_witness_cannot_capture_or_claim_strict_i(real_i: RealIState) -> None:
    """参数为真实I；返回无；同一连接池也不得用前根见证替代当前原锁，必须实际准入拒绝，根回滚后基线不变。"""
    original = _snapshot(real_i)
    stale: MigrationLockWitness | None = None
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        stale = acquire_migration_lock(connection)
        assert baseline.capture_reference_baseline(connection, stale) == original
        raise _Rollback(_ROLLBACK)
    assert stale is not None
    with pytest.raises(PlatformMigrationAdmissionError), real_i.engine.begin() as connection:
        assert connection.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() is not None
        baseline.capture_reference_baseline(connection, stale)
    assert _snapshot(real_i) == original
