"""P0 真实 PG16.14 行描述探针；独占无网络容器，不安装原函数或运行业务 writer。"""

from collections.abc import Iterator
from dataclasses import replace
from hashlib import sha256
import json
import subprocess
import time
from uuid import uuid4

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils.q60_body_contract import ObjectPredecessor, TypeIdentity
from utils.q60_pg16_ast import array, record
from utils.q60_pl_tupledesc import ColumnDescription, RecordDescription, TupleDescription

_IMAGE = 'postgres:16.14-bookworm'
_READY_ATTEMPTS = 60
_READY_INTERVAL = 0.25
_COMMAND_TIMEOUT = 30
_DDL = '''CREATE SCHEMA p0;
CREATE DOMAIN p0.amount AS numeric(12,2) CHECK (VALUE >= 0);
CREATE TABLE p0.sample (i integer NOT NULL, gone text, title varchar(7) COLLATE "C", amounts p0.amount[]);
ALTER TABLE p0.sample DROP COLUMN gone;'''


def _docker(arguments: tuple[str, ...], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """参数为 docker 子命令与退出校验；返回文本进程结果；超时或非零退出抛异常。"""
    return subprocess.run(('docker', *arguments), text=True, capture_output=True,
                          check=check, timeout=_COMMAND_TIMEOUT)


def _sql(container: str, sql: str) -> str:
    """参数为本测试容器与合成 SQL；返回 psql 文本；PG 原错误经非零退出传播。"""
    return _docker(('exec', container, 'psql', '-h', '127.0.0.1', '-X', '-U', 'postgres', '-d', 'postgres',
                    '-v', 'ON_ERROR_STOP=1', '-At', '-c', sql)).stdout.strip()


@pytest.fixture(scope='module')
def pg_container() -> Iterator[str]:
    """参数无；返回独占 PG16.14 容器名；启动失败抛异常，所有退出均清理容器及匿名卷。"""
    container = 'q60-p0-' + uuid4().hex
    try:
        _docker(('run', '--detach', '--name', container, '--network', 'none',
                 '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', _IMAGE))
        for _ in range(_READY_ATTEMPTS):
            ready = _docker(('exec', container, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'), check=False)
            if ready.returncode == 0:
                break
            time.sleep(_READY_INTERVAL)
        else:
            raise RuntimeError('Q60_P0_PG_NOT_READY')
        assert _sql(container, 'SHOW server_version_num') == '160014'
        yield container
    finally:
        _docker(('rm', '--force', '--volumes', container))


def _description(container: str, receipt: ObjectPredecessor) -> TupleDescription:
    """参数为容器及已验证合成表回执；返回真实目录列描述；目录缺字段或类型错误抛异常。"""
    query = '''SELECT json_build_object('row_oid', c.reltype,
      'columns', (SELECT json_agg(json_build_object('attnum',a.attnum,'name',a.attname,
      'type_oid',a.atttypid,'type_name',format_type(a.atttypid,NULL),'typmod',a.atttypmod,
      'collation',a.attcollation,'dropped',a.attisdropped,'not_null',a.attnotnull) ORDER BY a.attnum)
      FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0))
      FROM pg_class c WHERE c.oid='p0.sample'::regclass'''
    data: JsonValue = json.loads(_sql(container, query))
    value = record(data)
    columns: list[ColumnDescription] = []
    for item in array(value['columns']):
        column = record(item)
        columns.append(ColumnDescription(int(str(column['attnum'])), str(column['name']),
            TypeIdentity(int(str(column['type_oid'])), str(column['type_name']),
                         int(str(column['typmod'])), int(str(column['collation']))),
            column['dropped'] is True, column['not_null'] is True))
    # 当前探针目录指纹包含全部输出；生产适配器还须提供完整冻结根前沿。
    return TupleDescription(receipt, TypeIdentity(int(str(value['row_oid'])), 'p0.sample'),
                            tuple(columns), sha256(_sql(container, query).encode()).hexdigest())


def test_real_catalog_preserves_slots_types_and_receipt(pg_container: str) -> None:
    """参数为独占容器；返回无；真实 typmod/collation/domain-array、删除槽或身份未保留抛断言。"""
    _sql(pg_container, _DDL)
    oid = int(_sql(pg_container, "SELECT 'p0.sample'::regclass::oid"))
    receipt = ObjectPredecessor(1259, oid, 0, 'p0.sample', sha256(_DDL.encode()).hexdigest(), True)
    descriptor = _description(pg_container, receipt)
    descriptor.validate((receipt,), descriptor.frontier_sha256)
    assert tuple(c.attnum for c in descriptor.columns) == (1, 2, 3, 4)
    assert descriptor.columns[1].dropped and descriptor.columns[1].type.oid == 0
    assert descriptor.field('i').not_null
    assert descriptor.field('title').type.typmod == 11
    assert descriptor.field('title').type.collation_oid == int(_sql(pg_container, '''SELECT '"C"'::regcollation::oid'''))
    assert descriptor.field('amounts').type.oid == int(_sql(pg_container, "SELECT 'p0.amount[]'::regtype::oid"))
    assert RecordDescription(descriptor, True).field('i').type.oid == 23
    for predecessors in ((), (replace(receipt, installed=False),), (replace(receipt, object_oid=oid + 1),)):
        with pytest.raises(ValueError):
            descriptor.validate(predecessors, descriptor.frontier_sha256)
    old_identity = descriptor.identity
    _sql(pg_container, 'ALTER TABLE p0.sample ALTER COLUMN title TYPE varchar(8)')
    changed = _description(pg_container, receipt)
    assert changed.identity != old_identity
    with pytest.raises(ValueError):
        changed.validate((receipt,), descriptor.frontier_sha256)
