"""在原 PG16 和 009 候选上核对 ADMISSION 的四项编码边界。"""

import re

import pytest
from sqlalchemy import Engine

from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg

pytestmark = pytest.mark.integration

_STAGE = "full88-ADMISSION-recipe-Root-native-runner-v18-stage-20261029/proposed/"
_CASES_SHA = "5aa1388d5cf7d149ad71d95fdf5dc43a45c0dc18b66ec63111d5cc86b8811cf8"
_OVERFLOW = re.compile(rb"(?ms)^-- RCP_VECTOR RCP_OVERFLOW_ENCODING ([0-9A-Z,]+)\n(.*?)(?=^-- RCP_VECTOR )")
_LARGE_VALUE = b"repeat('a',402653185)"
_ARRAY_PROBE = b"dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(" + _LARGE_VALUE + b"),1)"
_QUOTE_PROBE = b"dayu_platform.quote_pg_retained_canonical_string_v1(" + _LARGE_VALUE + b")"
_OBSERVED_STATES = "dayu.recipe_observed_sqlstates"


def test_admission_recipe_encoding_limits_without_wrapping_384_mib_value(normal_settlement_pg: Engine) -> None:
    """运行原 009 和封存前三项，再验证原字符串编码器的相同字节边界。

    Args:
        normal_settlement_pg: 测试拥有的独占 PostgreSQL 16.14。

    Returns:
        无。

    Raises:
        AssertionError: 封存、目录、实际 SQLSTATE 序列或连接存活失配。
        DBAPIError: 夹具安装或执行失败。
    """
    cases = archive._archived_sql(_STAGE + "admission_projection_recipe_cases.sql", _CASES_SHA)
    (expected, original), = _OVERFLOW.findall(cases)
    assert expected == b"22003,22003,23514,23514"
    assert original.count(_ARRAY_PROBE) == 1
    # 原递归数组探针在进入同一字符串大小守卫之前复制 384 MiB 值，独占容器曾被 OOM 终止。
    probe = original.replace(_ARRAY_PROBE, _QUOTE_PROBE)
    with normal_settlement_pg.begin() as connection:
        backend_pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        connection.exec_driver_sql(f"SET LOCAL ROLE {archive._OWNER}")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '30s'")
        connection.exec_driver_sql(f"SET LOCAL {_OBSERVED_STATES} = ''")
        connection.exec_driver_sql(probe.decode("utf-8"), execution_options=archive._NO_PARAMETERS)
        assert connection.exec_driver_sql(
            f"SELECT pg_catalog.current_setting('{_OBSERVED_STATES}')",
        ).scalar_one() == expected.decode("ascii")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() == backend_pid
