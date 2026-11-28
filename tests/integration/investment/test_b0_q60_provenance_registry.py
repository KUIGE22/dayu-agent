"""I1 专属无网络 PG16.14：真实执行产出、来源生命周期与正文绑定对抗验证。"""

from collections.abc import Iterator
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import socket
import subprocess
from threading import Thread
import time
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.pool import StaticPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, _probe, MigrationLockWitness
from tests.integration.investment.test_b0_q60_body_calls import _relay
from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _request
from utils import q60_body_trusted as trusted
from utils import q60_table_post_create as tables
from utils.q60_body_contract import BodyInput, SourceSpan, TypeIdentity
from utils.q60_provenance_registry import ProvenanceRegistry, _raw_connection
from utils.q60_order_runtime import execute_ordered_step
from utils.run_q60_ordered_prefix import _execute_and_record

pytestmark = pytest.mark.integration
_CALLEE = b"CREATE FUNCTION b.callee(p1 pg_catalog.int4) RETURNS pg_catalog.int4 LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$SELECT 1$$;"
_TABLE = b"CREATE TABLE b.t(v integer NOT NULL);"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    """参数无；提供本轮独占 PG16.14 引擎；失败也清理自有容器/匿名卷/中继。"""
    name = "q60-task27-" + uuid4().hex[:12]
    subprocess.run(["docker", "run", "-d", "--network", "none", "--name", name,
        "--label", "q60.task=27", "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16.14-bookworm"], check=True, capture_output=True)
    try:
        for _ in range(100):
            if subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], capture_output=True).returncode == 0:
                break
            time.sleep(0.1)
        assert subprocess.check_output(["docker", "inspect", "-f", "{{.HostConfig.NetworkMode}}", name], text=True).strip() == "none"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            relay = Thread(target=_relay, args=(listener, name), daemon=True)
            relay.start()
            result = create_engine("postgresql+psycopg://", poolclass=StaticPool, creator=partial(psycopg.connect,
                host="127.0.0.1", port=listener.getsockname()[1], user="postgres", dbname="postgres",
                sslmode="disable", prepare_threshold=None))
            try:
                with result.begin() as connection:
                    assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                    connection.exec_driver_sql("CREATE TABLE public.alembic_version(version_num text); CREATE SCHEMA dayu_human_session_v1; CREATE TABLE dayu_human_session_v1.alembic_version(version_num text); CREATE TABLE public.dayu_migration_authority_receipts_v1(receipt_id text)")
                yield result
            finally:
                result.dispose()
                relay.join(timeout=10)
                assert not relay.is_alive()
    finally:
        subprocess.run(["docker", "rm", "-fv", name], check=True, capture_output=True)


@pytest.fixture
def root(engine: Engine) -> Iterator[Connection]:
    """参数为独占引擎；每例提供新根；所有路径回滚并核 schema 无残留。"""
    with engine.connect() as connection:
        connection.begin()
        connection.exec_driver_sql("CREATE SCHEMA b; SET LOCAL search_path=pg_catalog,pg_temp")
        try:
            yield connection
        finally:
            connection.rollback()
            assert connection.exec_driver_sql("SELECT count(*) FROM pg_namespace WHERE nspname='b'").scalar_one() == 0
            connection.rollback()


def _graph(*, relation: bool = False) -> dict[str, JsonValue]:
    """参数为对象类别；返回独立测试图，包含真实对象引用证据；无异常。"""
    return {"object_reference_evidence": {"provenance": [{"consumer": "consumer", "requires": "creator",
        "kind": "relation" if relation else "function", "reference": "b.t" if relation else "b.callee(integer)"},
        {"consumer": "child_consumer", "requires": "child", "kind": "relation", "reference": "b.child"}]}}


def _install(connection: Connection, *, relation: bool = False) -> tuple[ProvenanceRegistry, int]:
    """参数为独占根与类别；运行真实 runtime/prefix/类型验后并返回登记和 OID；失败原样传播。"""
    witness = acquire_migration_lock(connection)
    before = tables.capture_table_catalog(connection, witness)
    cursor = [before]
    source = _TABLE if relation else _CALLEE
    registry = ProvenanceRegistry(connection, _graph(relation=relation))
    step: dict[str, JsonValue] = {"id": "creator", "requires": [], "static_unresolved": [],
        "source_reference": {"sha256": sha256(source).hexdigest()}}
    entry: dict[str, JsonValue] = {"id": "creator", "create_status": "not_run"}
    action = partial(_execute_and_record, before=before, kind="table" if relation else "function", bindings={},
        entry=entry, cursor=cursor, protected=before, external_calls=(), provenance=registry)
    completed: set[str] = set()
    execute_ordered_step(connection, witness, step, source, completed, action, provenance=registry)
    assert completed == {"creator"} and entry["result"] == "pass"
    oid = int(connection.exec_driver_sql("SELECT 'b.t'::regclass::oid" if relation else "SELECT 'b.callee(integer)'::regprocedure::oid").scalar_one())
    return registry, oid


def _body(connection: Connection, *, relation: bool = False, body: str | None = None) -> BodyInput:
    """参数为原根、类别和可选正文；返回真实源请求；坏源抛 ValueError。"""
    request = _request(_raw_connection(connection), body or ("SELECT v FROM ONLY b.t" if relation else "SELECT b.callee(1)"), TypeIdentity(23, "pg_catalog.int4"))
    return replace(request, expected_nodes=trusted.source_nodes(request.source, request.body_span, relation=relation))


@pytest.mark.parametrize("relation", (False, True))
def test_real_executor_registration_and_body_binding(root: Connection, relation: bool) -> None:
    """参数为根和类别；真实验后来源可用于原正文证明且分析回滚撤销来源；失败抛断言。"""
    registry, oid = _install(root, relation=relation)
    address = (1259 if relation else 1255, oid, 0)
    registered = registry.authenticate("consumer", address)
    assert registered.source_sha256 == sha256(_TABLE if relation else _CALLEE).hexdigest()
    assert registered.owner > 0 and registered.sequence > 0 and registered.dependencies
    result = trusted.analyze_sql_body(_raw_connection(root), _body(root, relation=relation), registry, "consumer", relation=relation)
    assert result.accepted, result.reason
    assert result.coverage and result.evidence and result.returns.proved
    with pytest.raises(ValueError, match="失效"):
        registry.authenticate("consumer", address)


@pytest.mark.parametrize("relation", (False, True))
@pytest.mark.parametrize("attack", ("owner", "acl", "address", "subid", "classid", "no_edge", "future", "invalidated", "missing"))
def test_each_class_rejects_adversaries(root: Connection, relation: bool, attack: str) -> None:
    """参数为根、类别和攻击；每类逐项拒绝漂移/伪地址/缺边/未来/失效登记；漏拒绝抛断言。"""
    registry, oid = _install(root, relation=relation)
    address = (1259 if relation else 1255, oid, 0)
    target = "TABLE b.t" if relation else "FUNCTION b.callee(integer)"
    consumer = "consumer"
    if attack == "owner":
        root.exec_driver_sql("CREATE ROLE q60_other")
        root.exec_driver_sql("ALTER " + target + " OWNER TO q60_other")
    elif attack == "acl":
        root.exec_driver_sql("GRANT ALL ON " + target + " TO PUBLIC")
    elif attack == "address":
        address = (address[0], oid + 100000, 0)
    elif attack == "subid":
        address = (address[0], oid, 1)
    elif attack == "classid":
        address = (0, oid, 0)
    elif attack == "no_edge":
        consumer = "unrelated"
    elif attack == "future":
        consumer = "creator"
    elif attack == "invalidated":
        registry.invalidate_subtransaction()
    else:
        root.exec_driver_sql("DROP " + target)
    with pytest.raises(ValueError):
        registry.authenticate(consumer, address)


@pytest.mark.parametrize("relation", (False, True))
def test_subtransaction_replacement_rollback_never_revives(root: Connection, relation: bool) -> None:
    """参数为原根与类别；替换后回滚即便原 OID 恢复也永久撤销旧登记；漏撤销抛断言。"""
    registry, oid = _install(root, relation=relation)
    nested = root.begin_nested()
    root.exec_driver_sql("DROP TABLE b.t; CREATE TABLE b.t(v bigint)" if relation else
        "DROP FUNCTION b.callee(integer); CREATE FUNCTION b.callee(integer) RETURNS integer LANGUAGE sql AS 'SELECT 2'")
    nested.rollback()
    current = root.exec_driver_sql("SELECT 'b.t'::regclass::oid" if relation else "SELECT 'b.callee(integer)'::regprocedure::oid").scalar_one()
    assert current == oid
    with pytest.raises(ValueError, match="失效"):
        registry.authenticate("consumer", (1259 if relation else 1255, oid, 0))


@pytest.mark.parametrize("end", ("rollback", "commit", "driver_rollback"))
def test_root_end_cannot_reuse_registry(root: Connection, end: str) -> None:
    """参数为根与结束方式；根结束后旧能力拒绝跨根复用；漏拒绝抛断言。"""
    registry, oid = _install(root)
    if end == "driver_rollback":
        _raw_connection(root).rollback()
    elif end == "commit":
        root.commit()
    else:
        root.rollback()
    with pytest.raises(ValueError):
        registry.authenticate("consumer", (1255, oid, 0))
    if end == "commit":
        root.exec_driver_sql("DROP SCHEMA b CASCADE")
        root.commit()


def test_child_created_registration_is_invalid_after_rollback(root: Connection) -> None:
    """参数为原根；保存点内新登记在回滚后失效，不以 completed 保留复活；错误抛断言。"""
    registry, oid = _install(root)
    nested = root.begin_nested()
    source = b"CREATE TABLE b.child(v int)"
    registry.begin_step({"id": "child", "source_reference": {"sha256": sha256(source).hexdigest()}}, source)
    root.exec_driver_sql(source.decode())
    row = json.loads(str(root.exec_driver_sql("SELECT to_jsonb(c)::text FROM pg_class c WHERE oid='b.child'::regclass").scalar_one()))
    registry.verified_after({"routines": [], "relations": []}, {"routines": [], "relations": [row]})
    registry.complete_step("child")
    child_oid = int(root.exec_driver_sql("SELECT 'b.child'::regclass::oid").scalar_one())
    assert registry.authenticate("child_consumer", (1259, child_oid, 0)).creation_step == "child"
    nested.rollback()
    with pytest.raises(ValueError):
        registry.authenticate("consumer", (1255, oid, 0))
    with pytest.raises(ValueError):
        registry.authenticate("child_consumer", (1259, child_oid, 0))


@pytest.mark.parametrize("body", ("SELECT b.callee(1)::bigint", "SELECT b.callee(1),1", "SELECT b.callee(1) FROM b.t"))
def test_source_semantics_remain_fail_closed(root: Connection, body: str) -> None:
    """参数为根及超支持域源；源/返回/关系未证保持拒绝，不能因来源可信放行；漏拒绝抛断言。"""
    registry, _ = _install(root)
    with pytest.raises(ValueError):
        request = _body(root, body=body)
        raw, _ = trusted._call_source(request)
        assert raw is None


def test_executor_body_interface_does_not_replace_old_guard(root: Connection) -> None:
    """参数为原根；运行真实正文前检接口并证明它只签发局部结果；失败抛断言。"""
    registry, _ = _install(root)
    source = _body(root).source + b";"
    registry.begin_step({"id": "consumer", "source_reference": {"sha256": sha256(source).hexdigest()}}, source)
    result = trusted.verify_executor_body(root, source, registry, "consumer")
    assert result is not None and result.accepted
    assert trusted.verify_executor_body(root, b"CREATE TABLE b.other(v integer)", registry, "consumer") is None


@pytest.mark.parametrize("relation", (False, True))
@pytest.mark.parametrize("field", ("source", "owner", "step"))
def test_record_pollution_is_rejected_even_with_real_address(root: Connection, relation: bool, field: str) -> None:
    """参数为类别和污染字段；伪造来源/owner/创建步骤不能靠真实地址认证；漏拒绝抛断言。"""
    registry, oid = _install(root, relation=relation)
    address = (1259 if relation else 1255, oid, 0)
    registered = registry.authenticate("consumer", address)
    # 对抗测试有意越过宿主私有边界；没有对应运行内认证码，仍必须 fail closed。
    registry._records[address] = (replace(registered, source_sha256="forged") if field == "source" else
        replace(registered, owner=0) if field == "owner" else replace(registered, creation_step="future"))
    with pytest.raises(ValueError, match="污染"):
        registry.authenticate("consumer", address)
    with pytest.raises(ValueError, match="污染"):
        registry.begin_step({"id": "next", "source_reference": {"sha256": sha256(b"next").hexdigest()}}, b"next")


def _failing_action(connection: Connection, witness: MigrationLockWitness, source: bytes) -> None:
    """参数为真实受控动作上下文；始终模拟类型验后异常；返回无，抛 ValueError。"""
    raise ValueError("synthetic verification failed")


def test_runtime_failure_revokes_all_completed_predecessors(root: Connection) -> None:
    """参数为原根；后续 handler 抛错撤销旧来源并根回滚，完成集合归零；不撤销抛断言。"""
    registry, oid = _install(root)
    witness = _probe(root, _raw_connection(root))[0]
    source = b"SELECT 1"
    step: dict[str, JsonValue] = {"id": "fail", "requires": ["creator"], "static_unresolved": [],
        "source_reference": {"sha256": sha256(source).hexdigest()}}
    completed = {"creator"}
    with pytest.raises(ValueError, match="synthetic verification failed"):
        execute_ordered_step(root, witness, step, source, completed, _failing_action, provenance=registry)
    assert completed == set() and not root.in_transaction()
    with pytest.raises(ValueError):
        registry.authenticate("consumer", (1255, oid, 0))


def test_no_unverified_or_out_of_step_registration(root: Connection) -> None:
    """参数为原根；没有真实验后或无活动步骤的登记均拒绝；空目录不能冒充已验后。"""
    registry = ProvenanceRegistry(root, _graph())
    empty: dict[str, JsonValue] = {"routines": [], "relations": []}
    with pytest.raises(ValueError, match="没有执行器活动步骤"):
        registry.verified_after(empty, empty)
    with pytest.raises(ValueError, match="原文漂移"):
        registry.begin_step({"id": "creator", "source_reference": {"sha256": "forged"}}, b"x")
    step: dict[str, JsonValue] = {"id": "creator", "source_reference": {"sha256": sha256(b"x").hexdigest()}}
    registry.begin_step(step, b"x")
    with pytest.raises(ValueError, match="未完成步骤"):
        registry.begin_step(step, b"x")
    with pytest.raises(ValueError, match="缺少真实类型验后"):
        registry.complete_step("creator")
    with pytest.raises(ValueError, match="错配"):
        registry.complete_step("other")


@pytest.mark.parametrize("relation", (False, True))
def test_consumer_unknown_object_and_body_abi_are_refused(root: Connection, relation: bool) -> None:
    """参数为类别；无图边或非同型返回不能因目录存在通过正文；漏拒绝抛断言。"""
    registry, _ = _install(root, relation=relation)
    request = _body(root, relation=relation)
    result = trusted.analyze_sql_body(_raw_connection(root), request, registry, "graphless", relation=relation)
    assert not result.accepted and "图边" in result.reason
    request = replace(request, abi=replace(request.abi, result=TypeIdentity(20, "pg_catalog.int8")))
    result = trusted.analyze_sql_body(_raw_connection(root), request, registry, "consumer", relation=relation)
    assert not result.accepted
