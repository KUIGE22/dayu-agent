"""S3自有PG16.14合成语义见证；不运行原业务正文，不构成生产SQL证据桥。"""

from collections.abc import Iterator
import subprocess
import time
from uuid import uuid4

import pytest

from utils.q60_pl_sql_statement import SqlCommand, StatementShape, cardinality_error
from utils.q60_pl_status import SqlStatus, StatusEvent, transition

pytestmark = pytest.mark.integration
_IMAGE = 'postgres:16.14-bookworm'
_TIMEOUT = 30
_ATTEMPTS = 100
_INTERVAL = 0.1


def _docker(arguments: tuple[str, ...], *, sql: str | None = None) -> subprocess.CompletedProcess[str]:
    """参数为docker参数及可选标准输入；返回进程结果；超时抛异常，PG非零码由测试核验。"""
    return subprocess.run(('docker', *arguments), input=sql, capture_output=True, text=True, timeout=_TIMEOUT)


def _sql(container: str, sql: str) -> subprocess.CompletedProcess[str]:
    """参数为自有容器和合成SQL；返回含SQLSTATE的psql结果；超时抛异常。"""
    return _docker(('exec', '-i', container, 'psql', '-X', '-h', '127.0.0.1', '-U', 'postgres',
                    '-At', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose'), sql=sql)


@pytest.fixture(scope='module')
def pg_container() -> Iterator[str]:
    """参数无；提供一次性无网络PG16.14；启动失败抛异常，最终删除自有容器及卷。"""
    container = 'q60-task30-' + uuid4().hex
    try:
        started = _docker(('run', '-d', '--network', 'none', '--name', container,
                           '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', _IMAGE))
        assert started.returncode == 0, started.stderr
        for _ in range(_ATTEMPTS):
            ready = _sql(container, 'SELECT 1')
            if ready.returncode == 0:
                break
            time.sleep(_INTERVAL)
        else:
            raise RuntimeError('Q60_S3_PG_NOT_READY')
        assert _sql(container, 'SHOW server_version_num').stdout.strip() == '160014'
        assert _docker(('inspect', '-f', '{{.HostConfig.NetworkMode}}', container)).stdout.strip() == 'none'
        setup = _sql(container, 'CREATE SCHEMA s3; CREATE TABLE s3.t(i int); INSERT INTO s3.t VALUES(1),(2); CREATE ROLE s3_reader; GRANT USAGE ON SCHEMA s3 TO s3_reader;')
        assert setup.returncode == 0, setup.stderr
        yield container
    finally:
        cleanup = _docker(('rm', '-f', '-v', container))
        assert cleanup.returncode == 0, cleanup.stderr


@pytest.mark.parametrize('strict', (False, True))
@pytest.mark.parametrize('projection,targets,expected', (
    ('1,2', 'x', '1:'), ('1', 'x,y', '1:'), ('1,2', 'x,y', '1:2'),
))
def test_real_target_columns(pg_container: str, strict: bool, projection: str, targets: str, expected: str) -> None:
    """参数为容器、STRICT及目标列；返回无；默认列映射与PG不一致抛断言。"""
    result = _sql(pg_container, "CREATE OR REPLACE FUNCTION s3.f() RETURNS text LANGUAGE plpgsql AS $$DECLARE x int; y int; BEGIN SELECT "
                  + projection + ' INTO ' + ('STRICT ' if strict else '') + targets
                  + "; RETURN coalesce(x::text,'')||':'||coalesce(y::text,''); END$$; SELECT s3.f();")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == expected


@pytest.mark.parametrize('strict', (False, True))
def test_real_column_extra_errors(pg_container: str, strict: bool) -> None:
    """参数为容器与STRICT；返回无；strict_multi_assignment未独立触发42804抛断言。"""
    result = _sql(pg_container, "SET plpgsql.extra_errors='strict_multi_assignment'; CREATE OR REPLACE FUNCTION s3.f() RETURNS text LANGUAGE plpgsql AS $$DECLARE x int; BEGIN SELECT 1,2 INTO "
                  + ('STRICT ' if strict else '') + "x; RETURN x::text; END$$; SELECT s3.f();")
    assert result.returncode != 0 and '42804' in result.stderr


@pytest.mark.parametrize('command,rows,strict', (
    (SqlCommand.SELECT, 0, True), (SqlCommand.SELECT, 2, True),
    (SqlCommand.SELECT, 0, False), (SqlCommand.SELECT, 2, False),
    (SqlCommand.INSERT, 2, False), (SqlCommand.UPDATE, 2, False),
    (SqlCommand.DELETE, 2, False),
))
def test_real_cardinality(pg_container: str, command: SqlCommand, rows: int, strict: bool) -> None:
    """参数为容器与命令/行数；返回无；真实SQLSTATE与规则模型不一致抛断言。"""
    commands = {SqlCommand.SELECT: 'SELECT i FROM s3.t WHERE i<=' + str(rows),
                SqlCommand.INSERT: 'INSERT INTO s3.t VALUES(3),(4) RETURNING i',
                SqlCommand.UPDATE: 'UPDATE s3.t SET i=i RETURNING i',
                SqlCommand.DELETE: 'DELETE FROM s3.t RETURNING i'}
    # INTO可位于SELECT末尾或RETURNING之后；不修改投影、不添加LIMIT。
    sql = commands[command] + ' INTO ' + ('STRICT ' if strict else '') + 'x;'
    result = _sql(pg_container, 'BEGIN; CREATE OR REPLACE FUNCTION s3.f() RETURNS text LANGUAGE plpgsql AS $$DECLARE x int; BEGIN '
                  + sql + " RETURN coalesce(x::text,'null'); END$$; SELECT s3.f(); ROLLBACK;")
    shape = StatementShape(command, True, strict, command != SqlCommand.SELECT, 1, 1)
    error = cardinality_error(shape, rows)
    if error is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0 and error in result.stderr


def test_real_found_row_count_and_get_diagnostics(pg_container: str) -> None:
    """参数为自有容器；返回无；FOUND、ROW_COUNT或普通赋值/诊断的保持规则错误抛断言。"""
    result = _sql(pg_container, '''CREATE OR REPLACE FUNCTION s3.f() RETURNS text LANGUAGE plpgsql AS $$
    DECLARE x int; n bigint; out text;
    BEGIN
      GET DIAGNOSTICS n=ROW_COUNT; out:=FOUND::text||':'||n;
      PERFORM i FROM s3.t; GET DIAGNOSTICS n=ROW_COUNT; out:=out||','||FOUND::text||':'||n;
      x:=9; GET DIAGNOSTICS n=ROW_COUNT; out:=out||','||FOUND::text||':'||n;
      SELECT i INTO x FROM s3.t; GET DIAGNOSTICS n=ROW_COUNT; out:=out||','||FOUND::text||':'||n;
      UPDATE s3.t SET i=i WHERE false; GET DIAGNOSTICS n=ROW_COUNT; out:=out||','||FOUND::text||':'||n;
      RETURN out;
    END$$; SELECT s3.f();''')
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == 'false:0,true:2,true:2,true:1,false:0'
    assert transition(SqlStatus(True, 2), StatusEvent.ASSIGNMENT) == SqlStatus(True, 2)
    assert transition(SqlStatus(True, 2), StatusEvent.SELECT_INTO, 1) == SqlStatus(True, 1)


@pytest.mark.parametrize('operation,sqlstate', (('NEXT', None), ('QUERY', '42804')))
def test_real_next_vs_query(pg_container: str, operation: str, sqlstate: str | None) -> None:
    """参数为容器及追加方式；返回无；NEXT的PL转换被错误套到QUERY严格描述抛断言。"""
    statement = 'RETURN NEXT 1::bigint' if operation == 'NEXT' else 'RETURN QUERY SELECT 1::bigint'
    result = _sql(pg_container, 'CREATE OR REPLACE FUNCTION s3.g() RETURNS SETOF integer LANGUAGE plpgsql AS $$BEGIN '
                  + statement + '; RETURN NEXT 2; RETURN; END$$; SELECT * FROM s3.g();')
    if sqlstate is None:
        assert result.returncode == 0 and result.stdout.splitlines()[-2:] == ['1', '2'], result.stderr
    else:
        assert result.returncode != 0 and sqlstate in result.stderr


def test_real_collection_status(pg_container: str) -> None:
    """参数为容器；返回无；QUERY/NEXT终止执行或错误合并状态转移抛断言。"""
    result = _sql(pg_container, '''CREATE OR REPLACE FUNCTION s3.h() RETURNS SETOF text LANGUAGE plpgsql AS $$
    DECLARE n bigint;
    BEGIN
      RETURN QUERY SELECT i::text FROM s3.t WHERE false;
      GET DIAGNOSTICS n=ROW_COUNT; RETURN NEXT FOUND::text||':'||n;
      RETURN QUERY SELECT 'q'::text;
      GET DIAGNOSTICS n=ROW_COUNT; RETURN NEXT FOUND::text||':'||n;
      GET DIAGNOSTICS n=ROW_COUNT; RETURN NEXT FOUND::text||':'||n;
      RETURN;
    END$$; SELECT * FROM s3.h();''')
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-4:] == ['false:0', 'q', 'true:1', 'true:1']


@pytest.mark.parametrize('query,role,code', (
    ('SELECT nope FROM s3.t', '', '42703'),
    ('SELECT i FROM s3.missing', '', '42P01'),
    ('SELECT i FROM s3.t', 'SET ROLE s3_reader;', '42501'),
))
def test_real_binding_and_privileges(pg_container: str, query: str, role: str, code: str) -> None:
    """参数为容器及绑定/权限反例；返回无；CREATE成功被误当已准备嵌入SQL抛断言。"""
    create = _sql(pg_container, 'CREATE OR REPLACE FUNCTION s3.f() RETURNS text LANGUAGE plpgsql AS $$DECLARE x int; BEGIN '
                  + query + ' INTO x; RETURN x::text; END$$;')
    assert create.returncode == 0, create.stderr
    call = _sql(pg_container, role + 'SELECT s3.f();')
    assert call.returncode != 0 and code in call.stderr


def test_real_rewrite_uses_view_definition(pg_container: str) -> None:
    """参数为容器；返回无；视图重写输出及基础列依赖未真实体现抛断言，不授予来源权威。"""
    result = _sql(pg_container, '''BEGIN; CREATE VIEW s3.v AS SELECT i+10 AS v FROM s3.t;
      CREATE OR REPLACE FUNCTION s3.f() RETURNS text LANGUAGE plpgsql AS $$DECLARE x int;
      BEGIN SELECT v INTO STRICT x FROM s3.v WHERE v=11; RETURN x::text; END$$;
      SELECT s3.f(); ROLLBACK;''')
    assert result.returncode == 0 and result.stdout.splitlines()[-2] == '11', result.stderr
