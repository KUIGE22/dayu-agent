"""S2 合成异常语义对拍；仅启动自有无网络 PG16.14，用后删除容器和卷。"""

from collections.abc import Iterator
import subprocess
import time
from uuid import uuid4

import pytest

_READY_ATTEMPTS = 80
_READY_INTERVAL = 0.25
_TIMEOUT = 30


def _docker(arguments: tuple[str, ...], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """参数为本测试docker命令与校验标志；返回文本结果；非零或超时抛异常。"""
    return subprocess.run(("docker", *arguments), text=True, capture_output=True,
                          check=check, timeout=_TIMEOUT)


def _sql(container: str, sql: str, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """参数为独占容器与合成SQL；返回psql结果；启用校验时PG错误抛异常。"""
    return _docker(("exec", container, "psql", "-h", "127.0.0.1", "-X", "-U", "postgres",
                    "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose", "-At", "-c", sql), check=check)


@pytest.fixture(scope="module")
def pg_exception() -> Iterator[str]:
    """参数无；返回自有容器名；启动失败抛异常，任何退出均清理容器及匿名卷。"""
    container = "q60-task29-" + uuid4().hex
    try:
        _docker(("run", "--detach", "--name", container, "--network", "none", "-e",
                 "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16.14-bookworm"))
        for _ in range(_READY_ATTEMPTS):
            if _docker(("exec", container, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"),
                       check=False).returncode == 0:
                break
            time.sleep(_READY_INTERVAL)
        else:
            raise RuntimeError("Q60_S2_PG_NOT_READY")
        assert _sql(container, "SHOW server_version_num").stdout.strip() == "160014"
        _sql(container, "CREATE SCHEMA s2; CREATE TABLE s2.t(i integer); INSERT INTO s2.t VALUES(1)")
        yield container
    finally:
        _docker(("rm", "--force", "--volumes", container))


@pytest.mark.parametrize("body,expected", [
    ("DECLARE v integer:=1; BEGIN BEGIN v:=2; UPDATE s2.t SET i=2; RAISE division_by_zero; "
     "EXCEPTION WHEN division_by_zero THEN RETURN v::text || ':' || (SELECT i FROM s2.t)::text; END; END", "2:1"),
    ("DECLARE s text; d text; BEGIN BEGIN RAISE EXCEPTION USING ERRCODE='22012',MESSAGE='message',DETAIL='detail'; "
     "EXCEPTION WHEN data_exception THEN GET STACKED DIAGNOSTICS s=RETURNED_SQLSTATE,d=PG_EXCEPTION_DETAIL; "
     "RETURN s || ':' || d; END; END", "22012:detail"),
    ("BEGIN RAISE division_by_zero; EXCEPTION WHEN SQLSTATE '22000' THEN RETURN 'class'; "
     "WHEN division_by_zero THEN RETURN 'later'; END", "class"),
    ("BEGIN BEGIN RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RAISE; END; "
     "EXCEPTION WHEN division_by_zero THEN RETURN SQLSTATE; END", "22012"),
    ("BEGIN RAISE NOTICE USING MESSAGE='ok'; RETURN 'ok'; END", "ok"),
])
def test_real_exception_state(pg_exception: str, body: str, expected: str) -> None:
    """参数为自有容器及正例；返回无；变量/行回滚/诊断值不符抛断言。"""
    _sql(pg_exception, "CREATE OR REPLACE FUNCTION s2.f() RETURNS text LANGUAGE plpgsql AS $$" + body + "$$")
    assert _sql(pg_exception, "SELECT s2.f()").stdout.strip() == expected
    assert _sql(pg_exception, "SELECT i FROM s2.t").stdout.strip() == "1"
    # 读回合成函数目录身份；不是原业务函数的绑定或前驱回执。
    assert _sql(pg_exception, "SELECT prorettype::int FROM pg_proc WHERE oid='s2.f()'::regprocedure").stdout.strip() == "25"


@pytest.mark.parametrize("body,sqlstate", [
    ("BEGIN RAISE division_by_zero; EXCEPTION WHEN unique_violation THEN RETURN 'wrong'; END", "22012"),
    ("BEGIN RAISE division_by_zero; EXCEPTION WHEN division_by_zerro THEN RETURN 'wrong'; END", "42704"),
    ("BEGIN RAISE SQLSTATE '22x12'; END", "42601"),
    ("DECLARE s text; BEGIN GET STACKED DIAGNOSTICS s=RETURNED_SQLSTATE; RETURN s; END", "0Z002"),
    ("DECLARE s text; BEGIN GET STACKED DIAGNOSTICS s=NO_COUNT; RETURN s; END", "42601"),
    ("BEGIN RAISE NOTICE USING MESSAGE=s2.missing(); RETURN 'x'; END", "42883"),
    ("BEGIN RAISE EXCEPTION USING ERRCODE='bad',MESSAGE='x'; END", "42704"),
    ("BEGIN RAISE query_canceled; EXCEPTION WHEN OTHERS THEN RETURN 'wrong'; END", "57014"),
    ("BEGIN RAISE assert_failure; EXCEPTION WHEN OTHERS THEN RETURN 'wrong'; END", "P0004"),
    ("BEGIN RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RETURN missing; END", "42703"),
    ("BEGIN RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RAISE unique_violation; "
     "WHEN unique_violation THEN RETURN 'wrong'; END", "23505"),
])
def test_real_exception_rejections(pg_exception: str, body: str, sqlstate: str) -> None:
    """参数为独占容器与单处反例；返回无；CREATE或运行SQLSTATE不符抛断言。"""
    created = _sql(pg_exception,
        "CREATE OR REPLACE FUNCTION s2.bad() RETURNS text LANGUAGE plpgsql AS $$" + body + "$$", check=False)
    result = created if created.returncode else _sql(pg_exception, "SELECT s2.bad()", check=False)
    assert result.returncode != 0 and "ERROR:  " + sqlstate in result.stderr
