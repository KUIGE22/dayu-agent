"""I2：同一个自建无网络 PG16.14 容器验证三个正式正文 API 的来源与语义边界。"""

from collections.abc import Iterator
from dataclasses import replace
from functools import partial
import socket
import subprocess
from threading import Thread
import time
from typing import cast
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.pool import StaticPool

from tests.integration.investment.test_b0_q60_body_calls import _relay, test_native_unique_overload_and_conversion_chain as verify_system_call
from tests.integration.investment.test_b0_q60_provenance_registry import _install, _body
from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _request, test_five_original_jsonb_functions_full_closed_proof as verify_jsonb_original
from tests.integration.investment.test_b0_q60_body_relational import test_relational_closed_domain as verify_derived_relation
from utils import q60_body_calls as calls
from utils import q60_body_relational as relations
from utils import q60_body_pg_analysis_2 as pg
from utils.q60_body_contract import BodyAnalysisResult, BodyInput, ObjectPredecessor, TrustedPredecessors, TypeIdentity
from utils.q60_provenance_registry import _raw_connection

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    """参数无；提供本轮独占 PG16.14 引擎；失败也清理自有容器/匿名卷/中继。"""
    name = "q60-task28-" + uuid4().hex[:12]
    subprocess.run(["docker", "run", "-d", "--network", "none", "--name", name,
        "--label", "q60.task=28", "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16.14-bookworm"], check=True, capture_output=True)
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


def _analyze(connection: Connection, request: BodyInput, capability: TrustedPredecessors | None,
             consumer: str, relation: bool) -> BodyAnalysisResult:
    """参数为根、请求、能力、步骤和类别；调用对应公共正文 API；PG 原码传播。"""
    driver = _raw_connection(connection)
    if relation:
        return relations.analyze_sql_body(driver, request, predecessors=capability, consumer=consumer)
    request = replace(request, expected_nodes=calls.source_nodes(request.source, request.body_span, allow_user_calls=True))
    return calls.analyze_sql_body(driver, request, predecessors=capability, consumer=consumer)


@pytest.mark.parametrize("relation", (False, True))
def test_registered_user_predecessor_through_public_body_api(root: Connection, relation: bool) -> None:
    """参数为根及类别；图内已验后且地址一致来源可绑定，回滚后永久撤销；失败抛断言。"""
    registry, oid = _install(root, relation=relation)
    result = _analyze(root, _body(root, relation=relation), registry, "consumer", relation)
    assert result.accepted, result.reason
    assert result.returns.proved and all(item.evidence_paths for item in result.coverage)
    with pytest.raises(ValueError, match="失效"):
        registry.authenticate("consumer", (1259 if relation else 1255, oid, 0))


@pytest.mark.parametrize("relation", (False, True))
@pytest.mark.parametrize("attack", ("invalidated", "rollback", "no_edge", "future", "oid", "owner", "acl", "address", "dictionary", "direct", "without_registry"))
def test_body_api_rejects_each_provenance_attack(root: Connection, relation: bool, attack: str) -> None:
    """参数为根、类别和攻击；经公共 API 拒绝所有来源伪造/漂移/回滚；漏拒绝抛断言。"""
    registry, oid = _install(root, relation=relation)
    request = _body(root, relation=relation)
    capability: TrustedPredecessors | None = registry
    consumer = "consumer"
    target = "TABLE b.t" if relation else "FUNCTION b.callee(integer)"
    if attack == "invalidated":
        registry.invalidate_subtransaction()
    elif attack == "rollback":
        nested = root.begin_nested()
        root.exec_driver_sql("DROP " + target)
        nested.rollback()
    elif attack == "no_edge":
        consumer = "graphless"
    elif attack == "future":
        consumer = "creator"
    elif attack == "oid":
        root.exec_driver_sql("DROP " + target)
        root.exec_driver_sql("CREATE TABLE b.t(v int NOT NULL)" if relation else
            "CREATE FUNCTION b.callee(integer) RETURNS integer LANGUAGE sql AS $$SELECT 1$$")
    elif attack == "owner":
        root.exec_driver_sql("CREATE ROLE i2_other; ALTER " + target + " OWNER TO i2_other")
    elif attack == "acl":
        root.exec_driver_sql("GRANT ALL ON " + target + " TO PUBLIC")
    elif attack == "address":
        registry._records.pop((1259 if relation else 1255, oid, 0))
    elif attack == "dictionary":
        capability = cast(TrustedPredecessors, {"installed": True, "oid": oid})
    elif attack == "direct":
        request = replace(request, predecessors=(ObjectPredecessor(1259 if relation else 1255,
            oid, 0, "b.t" if relation else "b.callee(integer)", "forged", True),))
    else:
        capability = None
    result = _analyze(root, request, capability, consumer, relation)
    assert not result.accepted and result.sqlstate == "0A000", result


@pytest.mark.parametrize("relation", (False, True))
def test_root_end_cannot_reactivate_body_capability(root: Connection, relation: bool) -> None:
    """参数为根和类别；根结束后用新根环境重建请求仍不得复用旧来源；失败抛断言。"""
    registry, _ = _install(root, relation=relation)
    root.rollback()
    root.begin()
    root.exec_driver_sql("CREATE SCHEMA b; SET LOCAL search_path=pg_catalog,pg_temp")
    result = _analyze(root, _body(root, relation=relation), registry, "consumer", relation)
    assert not result.accepted


def test_scalar_bridge_consumes_same_root_capability_without_new_semantics(root: Connection) -> None:
    """参数为根；标量桥验证能力后仍仅证明原闭域，并在回滚撤销登记；失败抛断言。"""
    registry, oid = _install(root)
    driver = _raw_connection(root)
    request = _request(driver, "SELECT 1", TypeIdentity(23, "pg_catalog.int4"))
    result = pg.analyze_sql_body(driver, request, predecessors=registry)
    assert result.accepted, result.reason
    with pytest.raises(ValueError):
        registry.authenticate("consumer", (1255, oid, 0))


@pytest.mark.parametrize("relation,body", ((False, "SELECT b.callee(1)::bigint"),
    (False, "SELECT b.callee(1) FROM b.t"), (True, "SELECT v FROM b.t"),
    (True, "SELECT v FROM ONLY b.t WHERE true")))
def test_registry_does_not_grant_unimplemented_semantics(root: Connection, relation: bool, body: str) -> None:
    """参数为类别和超闭域源；登记不能放行转换、继承读取、谓词或调用关系混用；失败抛断言。"""
    registry, _ = _install(root, relation=relation)
    request = _body(root, relation=relation, body=body)
    result = _analyze(root, request, registry, "consumer", relation)
    assert not result.accepted


@pytest.mark.parametrize("identity", ("a083:s0003", "a086:s0003", "a097:s0003", "a110:s0001", "a113:s0003"))
def test_original_jsonb_closed_proof_is_unchanged(root: Connection, identity: str) -> None:
    """参数为根和冻结原件 ID；复跑原五份正文闭域证明；失败抛断言。"""
    verify_jsonb_original(_raw_connection(root), identity)


@pytest.mark.parametrize("body,oid,parameters", (
    ("SELECT a.x FROM (VALUES(1)) a(x)", 23, ()),
    ("WITH q(x) AS (VALUES(1)) SELECT q.x FROM q", 23, ()),
    ("WITH q(x) AS (VALUES(1)) SELECT s.x FROM (WITH q(x) AS (VALUES(2)) SELECT q.x FROM q) s", 23, ()),
    ("WITH q(x) AS (VALUES(1)), r AS (SELECT q.x FROM q) SELECT r.x FROM r", 23, ()),
    ("SELECT a.x FROM (VALUES(1,2)) a(x,y)", 23, ()),
    ("SELECT b.x FROM (VALUES(1)) a(x) JOIN LATERAL (SELECT a.x) b ON true", 23, ()),
    ("SELECT b.y FROM (SELECT 1 AS x,2 AS y) b", 23, ()),
    ("SELECT a.x FROM (VALUES(1)) a(x) CROSS JOIN (VALUES(2)) b(y)", 23, ()),
    ("SELECT EXISTS(SELECT 1 FROM (VALUES(1)) a(x))", 16, ()),
    ("SELECT (SELECT a.x) FROM (VALUES(1)) a(x)", 23, ()),
    ("SELECT (SELECT b.x FROM (VALUES(1),(2)) b(x))", 23, ()),
    ("SELECT EXISTS(SELECT 1,2)", 16, ()), ("SELECT 1 WHERE false", 23, ()),
    ("SELECT $1 FROM (VALUES(1)) a(x)", 23, (23,)),
))
def test_existing_derived_relation_contract_remains_intact(root: Connection, body: str,
        oid: int, parameters: tuple[int, ...]) -> None:
    """参数为原派生关系矩阵；通过同一容器复用原断言验证旧闭域；失败抛断言。"""
    verify_derived_relation(_raw_connection(root), body, oid, parameters)


@pytest.mark.parametrize("body,oid,parameters,oids", (
    ("SELECT abs($1)", 23, (23,), (1397,)),
    ("SELECT pg_catalog.abs($1)", 20, (20,), (1396,)),
    ("SELECT abs(1)", 23, (), (1397,)),
    ("SELECT abs($1::bigint)", 20, (23,), (481,1396)),
    ("SELECT abs(pg_catalog.int8($1))", 20, (23,), (481,1396)),
    ("SELECT pg_catalog.int8pl($1,$2)", 20, (23,21), (481,754,463)),
))
def test_existing_system_call_contract_remains_intact(root: Connection, body: str, oid: int,
        parameters: tuple[int, ...], oids: tuple[int, ...]) -> None:
    """参数为原系统重载/转换矩阵；复用原断言保留系统基线及调用链；失败抛断言。"""
    verify_system_call(_raw_connection(root), body, oid, parameters, oids)


@pytest.mark.parametrize("relation", (False, True))
def test_native_pg_error_still_rolls_back_and_revokes_registry(root: Connection, relation: bool) -> None:
    """参数为类别；PG 原生绑定失败仍完成保存点回滚和来源撤销，不在 INERROR 中重新认证；失败抛断言。"""
    registry, oid = _install(root, relation=relation)
    driver = _raw_connection(root)
    before = pg._snapshot(driver)
    body = "SELECT missing FROM ONLY b.t" if relation else "SELECT b.callee(1,2)"
    request = _body(root, relation=relation, body=body)
    with pytest.raises(psycopg.Error):
        _analyze(root, request, registry, "consumer", relation)
    assert pg._snapshot(driver) == before
    with pytest.raises(ValueError):
        registry.authenticate("consumer", (1259 if relation else 1255, oid, 0))
