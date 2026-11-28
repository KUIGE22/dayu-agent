"""F0 环境源包重新定钉后仍必须拒绝锁模块的一字节漂移。"""

from hashlib import sha256
from pathlib import Path
from shutil import copy2

import pytest

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations import _f0_alembic_source as source


def test_rebased_migration_lock_freeze_rejects_one_changed_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """使用真实 F0 原件读取器拒绝临时副本的一字节变化，不改仓库源文件。

    Args:
        tmp_path: 本用例独占的冻结原件副本目录。
        monkeypatch: 只把原件读取根目录指向该副本，不替换摘要或校验函数。
    Returns:
        无；先验证原字节通过，再证明同长度一字节漂移被原稳定错误拒绝。
    Raises:
        AssertionError: 原定钉未覆盖实态、修改并非一字节或新钉未拒绝。
        OSError: 原件复制或临时副本读写失败。
    """
    original_directory = source._DIRECTORY
    original_pins = source._ENVIRONMENT
    pin, = (entry for entry in original_pins if entry[0] == "_migration_lock.py")
    name, expected_size, expected_digest = pin
    before = source._frozen(name, expected_size, expected_digest)
    copy2(original_directory / name, tmp_path / name)
    monkeypatch.setattr(source, "_DIRECTORY", tmp_path)
    assert source._frozen(name, expected_size, expected_digest) == before
    target = tmp_path / name
    assert len(before) == expected_size and sha256(before).hexdigest() == expected_digest
    altered = bytearray(before)
    altered[-1] ^= 1
    after = bytes(altered)
    assert len(after) == len(before)
    assert sum(first != second for first, second in zip(before, after, strict=True)) == 1
    target.write_bytes(after)
    with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"):
        source._frozen(name, expected_size, expected_digest)
    assert source._ENVIRONMENT == original_pins
    assert (original_directory / name).read_bytes() == before
