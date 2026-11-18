"""验证隔离 PostgreSQL 夹具回收其容器隐式创建的数据卷。"""

import re

import pytest

from tests.integration.investment.conftest import (
    PlatformIntegrationError,
    _cleanup_cluster,
    _run_docker,
    _start_cluster,
)

pytestmark = pytest.mark.integration


def test_postgres_fixture_removes_owned_anonymous_data_volume() -> None:
    """启动真实隔离数据库并核对 owner 清理。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误 owner 能清理，或正常清理留下匿名卷。
        PlatformIntegrationError: 隔离 PostgreSQL 或 Docker 查询失败。
    """
    cluster = _start_cluster()
    names: list[str] = []
    volume_template = '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}'
    try:
        output = _run_docker(["container", "inspect", "--format", volume_template, cluster.container_name])
        names = [name for name in output.splitlines() if re.fullmatch(r"[a-f0-9]{64}", name)]
        (volume,) = names
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label + "-other")
        assert _run_docker(["volume", "inspect", "--format", "{{.Name}}", volume]).strip() == volume
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)
        with pytest.raises(PlatformIntegrationError):
            _run_docker(["volume", "inspect", "--format", "{{.Name}}", volume])
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)
        # 正常路径匿名卷已不存在。回归失败时也收回本测试取得的专属卷。
        for volume in names:
            try:
                _run_docker(["volume", "rm", volume])
            except PlatformIntegrationError:
                pass
