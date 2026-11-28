"""S4 独占 PG16.14：原前驱 DDL、真实描述与字段目标对拍，不执行原业务函数。"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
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
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.cli.workspace_migrations.test_q60_pl_expression import expression_request
from tests.integration.investment.test_b0_q60_body_calls import _relay
from utils import q60_table_post_create as tables
from utils.q60_body_contract import ObjectPredecessor, TypeIdentity
from utils.q60_order_runtime import execute_ordered_step
from utils.q60_pg16_ast import array, record
from utils.q60_pl_row import (RowBindingContext, authenticate_row, bind_fixed_declaration,
    check_field_assignment, check_row_return, check_whole_assignment)
from utils.q60_pl_routine_row import analyze_s4, inspect_s4
from utils.q60_pl_tupledesc import CatalogType, ColumnDescription, RecordDescription, TupleDescription
from utils.q60_provenance_registry import ProvenanceRegistry, _raw_connection
from utils.q60_body_pg_analysis import _identity
from utils.run_q60_dependency_closed import _unit_source
from utils.run_q60_ordered_prefix import _execute_and_record

pytestmark = pytest.mark.integration
_SAMPLES = Path('/tmp/q60_task19/revised-batches.json')
_FAILURES = Path('/tmp/q60_task16/failures.json')
_ROOT = Path(__file__).resolve().parents[3]
_FORMAL = _ROOT / 'docs/plans/q60-formal-20261125'
_IDS = ('a134:s0005', 'a073:s0005', 'a078:s0002', 'a091:s0001', 'a101:s0004',
        'a073:s0003', 'a070:s0001', 'a000:s1893', 'a033:s0001', 'a041:s0004',
        'a049:s0006', 'a047:s0008', 'a057:s0009', 'a122:s0032', 'a127:s0013', 'a134:s0009')
_ATTEMPTS = 100
_INTERVAL = 0.1
_TIMEOUT = 30


@pytest.fixture(scope='module')
def engine() -> Iterator[Engine]:
    """参数无；返回本轮自建无网络引擎；退出始终清理中继、容器和匿名卷，启动异常传播。"""
    name = 'q60-task31-' + uuid4().hex[:12]
    try:
        subprocess.run(['docker', 'run', '-d', '--network', 'none', '--name', name,
            '--label', 'q60.task=31', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
            'postgres:16.14-bookworm'], check=True, capture_output=True, timeout=_TIMEOUT)
        for _ in range(_ATTEMPTS):
            ready = subprocess.run(['docker', 'exec', name, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'],
                                   capture_output=True, timeout=_TIMEOUT)
            if ready.returncode == 0:
                break
            time.sleep(_INTERVAL)
        else:
            raise RuntimeError('Q60_S4_PG_NOT_READY')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            relay = Thread(target=_relay, args=(listener, name), daemon=True)
            relay.start()
            result = create_engine('postgresql+psycopg://', poolclass=StaticPool,
                creator=partial(psycopg.connect, host='127.0.0.1', port=listener.getsockname()[1],
                    user='postgres', dbname='postgres', sslmode='disable', prepare_threshold=None))
            try:
                with result.begin() as connection:
                    assert connection.exec_driver_sql('SHOW server_version_num').scalar_one() == '160014'
                    connection.exec_driver_sql('CREATE TABLE public.alembic_version(version_num text); '
                        'CREATE SCHEMA dayu_human_session_v1; '
                        'CREATE TABLE dayu_human_session_v1.alembic_version(version_num text); '
                        'CREATE TABLE public.dayu_migration_authority_receipts_v1(receipt_id text)')
                yield result
            finally:
                result.dispose()
                relay.join(timeout=_TIMEOUT)
                assert not relay.is_alive()
    finally:
        subprocess.run(['docker', 'rm', '-fv', name], check=True, capture_output=True, timeout=_TIMEOUT)


@pytest.fixture
def root(engine: Engine) -> Iterator[Connection]:
    """参数为自有引擎；返回每例新根；始终回滚并核查原样本schema无残留，错误传播。"""
    with engine.connect() as connection:
        connection.begin()
        connection.exec_driver_sql('CREATE SCHEMA dayu_platform; CREATE SCHEMA dayu_shadow_execution; '
                                   'CREATE SCHEMA dayu_fill_control; SET LOCAL search_path=pg_catalog,pg_temp')
        try:
            yield connection
        finally:
            connection.rollback()
            assert connection.exec_driver_sql("SELECT count(*) FROM pg_namespace WHERE nspname IN "
                "('dayu_platform','dayu_shadow_execution','dayu_fill_control')").scalar_one() == 0
            connection.rollback()


def _source(identity: str) -> bytes:
    """参数为固定图creator；返回逐摘要核验的原DDL；缺资产或漂移抛异常。"""
    graph = record(json.loads((_FORMAL / 'body-order-f0-provided-v1.json').read_bytes()))
    plan = record(json.loads((_FORMAL / 'install-order-f0-provided-v1.json').read_bytes()))
    steps = {str(record(value)['id']): record(value) for value in array(plan['steps'])}
    source, _ = _unit_source(_ROOT, graph, steps[identity], (identity,), steps)
    return source


def _install(connection: Connection, identity: str, name: str, source: bytes,
             kind: str = 'table') -> ProvenanceRegistry:
    """参数为独占根、原creator身份/名称/DDL及类别；真实验后签发测试图来源；任何错误传播。

    测试图只证明描述消费接口，不冒充原生产图完整前驱闭包。
    """
    witness = acquire_migration_lock(connection)
    before = tables.capture_table_catalog(connection, witness)
    graph: dict[str, JsonValue] = {'object_reference_evidence': {'provenance': [
        {'consumer': 'consumer', 'requires': identity, 'kind': 'relation', 'reference': name}]}}
    registry = ProvenanceRegistry(connection, graph)
    step: dict[str, JsonValue] = {'id': identity, 'requires': [], 'static_unresolved': [],
        'source_reference': {'sha256': sha256(source).hexdigest()}}
    entry: dict[str, JsonValue] = {'id': identity, 'create_status': 'not_run'}
    action = partial(_execute_and_record, before=before, kind=kind, bindings={}, entry=entry,
        cursor=[before], protected=before, external_calls=(), provenance=registry)
    completed: set[str] = set()
    execute_ordered_step(connection, witness, step, source, completed, action, provenance=registry)
    assert completed == {identity} and entry['result'] == 'pass'
    return registry


def _description(connection: Connection, name: str, receipt: ObjectPredecessor) -> TupleDescription:
    """参数为真实连接、目录名称和前驱回执；返回实读物理行描述；缺目录或坏数据抛异常。"""
    query = '''SELECT jsonb_build_object('oid',c.reltype,'columns',
      (SELECT jsonb_agg(jsonb_build_object('num',a.attnum,'name',a.attname,'oid',a.atttypid,
       'type',format_type(a.atttypid,NULL),'mod',a.atttypmod,'coll',a.attcollation,
       'drop',a.attisdropped,'null',a.attnotnull) ORDER BY a.attnum)
       FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0))::text
      FROM pg_class c WHERE c.oid=to_regclass(%s)'''
    data = record(json.loads(str(connection.exec_driver_sql(query, (name,)).scalar_one())))
    columns: list[ColumnDescription] = []
    for value in array(data['columns']):
        column = record(value)
        columns.append(ColumnDescription(int(str(column['num'])), str(column['name']),
            TypeIdentity(int(str(column['oid'])), str(column['type'])), column['drop'] is True,
            column['null'] is True))
        columns[-1] = replace(columns[-1], type=replace(columns[-1].type,
            typmod=int(str(column['mod'])), collation_oid=int(str(column['coll']))))
    return TupleDescription(receipt, TypeIdentity(int(str(data['oid'])), name), tuple(columns), 'frontier')


@dataclass
class Catalog:
    """测试同根目录适配器；认证仍逐字段对比真实执行器影像。"""

    descriptor: TupleDescription
    field: str

    def resolve_row(self, type_source: str) -> TupleDescription:
        """参数为声明原类型；返回实读描述；无预期异常。"""
        return self.descriptor

    def resolve_type(self, type_source: str) -> CatalogType:
        """参数为声明原类型；返回实际列型；字段未知抛 ValueError。"""
        return CatalogType(self.descriptor.field(self.field).type, self.descriptor.predecessor,
                           self.descriptor.frontier_sha256)


@pytest.mark.parametrize('identity', _IDS)
def test_sixteen_original_failures_on_real_predecessor_descriptors(root: Connection, identity: str) -> None:
    """参数为独占根和16项id；实装原前驱并核字段/返回形状；原AST仍拒绝，失败抛断言。"""
    if not _SAMPLES.exists() or not _FAILURES.exists():
        pytest.skip('任务16/19外部原样本缺失')
    failures = [record(value) for value in array(json.loads(_FAILURES.read_bytes()))]
    failure = next(value for value in failures if value['id'] == identity)
    name = str(failure['type'])
    creator = str(array(record(array(failure['creators'])[0])['candidates'])[0])
    source = _source(creator)
    kind = 'table'
    if creator == 'a017:s0005':
        # 原 CREATE TYPE 的两个真实前驱也按原DDL创建；绝不建同名占位类型。
        root.exec_driver_sql(_source('a017:s0003').decode())
        root.exec_driver_sql(_source('a017:s0004').decode())
        kind = 'type'
    if creator == 'a122:s0005':
        root.exec_driver_sql(_source('a015:p0004').decode(), execution_options={'no_parameters': True})
        root.exec_driver_sql(_source('a015:p0106').decode(), execution_options={'no_parameters': True})
    registry = _install(root, creator, name, source, kind)
    oid = int(root.exec_driver_sql('SELECT to_regclass(%s)::oid::bigint', (name,)).scalar_one())
    receipt = ObjectPredecessor(1259, oid, 0, name, sha256(source).hexdigest(), True)
    descriptor = _description(root, name, receipt)
    body = replace(expression_request().body, predecessors=(receipt,))
    driver = _raw_connection(root)
    pid, xid = _identity(driver)
    body = replace(body, environment=replace(body.environment, backend_pid=pid, transaction_id=xid))
    context = RowBindingContext(body, 'consumer', registry, driver)
    authenticate_row(context, descriptor)
    assert not analyze_s4(body, context, (descriptor,)).accepted
    with pytest.raises(ValueError, match='BODY_ROOT_MISMATCH'):
        authenticate_row(replace(context, body=replace(body,
            environment=replace(body.environment, transaction_id='wrong'))), descriptor)
    with pytest.raises(ValueError, match='PHYSICAL_CONNECTION'):
        authenticate_row(replace(context, connection=None), descriptor)
    field = str(failure['reason']).split('"')[1].split('.')[1]
    catalog = Catalog(descriptor, field)
    with pytest.raises(ValueError, match='FIXED_DECLARATION_SOURCE'):
        bind_fixed_declaration(context, catalog, 'record', row=True)
    with pytest.raises(ValueError, match='FIXED_DECLARATION_SOURCE'):
        bind_fixed_declaration(context, catalog, name, row=False)
    type_source = name + ('%ROWTYPE' if failure['form'] == '%ROWTYPE' else '')
    assert bind_fixed_declaration(context, catalog, type_source, row=True).row == descriptor
    percent = bind_fixed_declaration(context, catalog, name + '.' + field + '%TYPE', row=False,
                                     type_parent=descriptor, type_field=field)
    assert percent.type == descriptor.field(field).type
    state = RecordDescription(descriptor, True)
    assert check_field_assignment(state, field, descriptor.field(field).type) == percent.type
    assert check_whole_assignment(descriptor, state) == state
    assert len(check_row_return(descriptor.row_type, state, descriptor)) == len(descriptor.columns)
    # 仅运行独立合成DO字段探针；不执行/改写原业务正文，也不将其当成原AST。
    root.exec_driver_sql(f'DO $$DECLARE v {type_source}; w {type_source}; BEGIN w:=v; w.{field}:=NULL; END$$',
                         execution_options={'no_parameters': True})
    samples = [record(value) for value in array(json.loads(_SAMPLES.read_bytes()))]
    original = next(value for value in samples if value['id'] == identity)
    original_source = str(original['source']).encode()
    assert sha256(original_source).hexdigest() == original['sha256']
    assert not inspect_s4(original_source).parsed
    for wrong in (name + '.missing%TYPE', 'wrong.row%ROWTYPE'):
        with pytest.raises(ValueError):
            bind_fixed_declaration(context, catalog, wrong, row=wrong.endswith('%ROWTYPE'),
                                   type_parent=descriptor, type_field=field)
    with pytest.raises(ValueError):
        authenticate_row(replace(context, consumer='unrelated'), descriptor)
    # 完整列漂移及未来前驱不能靠相同类型OID、同名列或旧receipt绕过。
    changed = replace(descriptor, columns=(replace(descriptor.columns[0], not_null=not descriptor.columns[0].not_null),
                                           *descriptor.columns[1:]))
    with pytest.raises(ValueError, match='COLUMNS_MISMATCH'):
        authenticate_row(context, changed)
    root.exec_driver_sql(f'CREATE FUNCTION pg_temp.s4_row_probe() RETURNS {name} LANGUAGE plpgsql '
        f'AS $$DECLARE v {type_source}; BEGIN v.{field}:=NULL; RETURN v; END$$',
        execution_options={'no_parameters': True})
    assert int(root.exec_driver_sql('SELECT pg_typeof(pg_temp.s4_row_probe())::oid::bigint').scalar_one()) == descriptor.row_type.oid
    registry.invalidate_subtransaction()
    with pytest.raises(ValueError):
        authenticate_row(context, descriptor)
