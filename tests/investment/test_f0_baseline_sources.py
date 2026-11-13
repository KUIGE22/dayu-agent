"""验证 F0 原迁移的固定源码集合与文件身份。"""

from pathlib import Path
import shutil

import pytest

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import _VERSIONS, _check_historical_sources

_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_FIRST = "0001_platform_foundation.py"


@pytest.mark.parametrize("change", ("same-length", "missing", "extra", "bytecode", "symlink", "directory-symlink"))
def test_historical_sources_reject_drift(tmp_path: Path, change: str) -> None:
    """拒绝源码字节、集合和路径类型漂移。

    Args:
        tmp_path: 测试独占目录。
        change: 在冻结副本上施加的单项偏离。

    Returns:
        无。

    Raises:
        AssertionError: 固定源码集合无法读回，或偏离未被拒绝。
    """
    versions = tmp_path / "versions"
    versions.mkdir()
    for path in _VERSIONS.glob("000*.py"):
        shutil.copyfile(path, versions / path.name)
    _check_historical_sources(versions)
    first = versions / _FIRST
    if change == "same-length":
        original = first.read_bytes()
        first.write_bytes(original[:-1] + b"#")
    elif change == "missing":
        first.unlink()
    elif change == "extra":
        (versions / "0009_unregistered.py").touch()
    elif change == "bytecode":
        (versions / "0009_unregistered.pyc").touch()
    elif change == "symlink":
        first.unlink()
        first.symlink_to(_VERSIONS / _FIRST)
    else:
        alias = tmp_path / "alias"
        alias.symlink_to(versions, target_is_directory=True)
        versions = alias
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        _check_historical_sources(versions)
