"""Fins reset 的删除前安全预检与真实锁身份行为。"""

from __future__ import annotations

import asyncio
import os
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest

from dayu.cli.commands import init as init_module
from dayu.cli.fins_state_reset import (
    FinsStateResetError,
    FinsStateResetErrorCode,
    clear_resettable_dayu_state,
)
from dayu.fins.storage import workspace_migration_fence as fence_module
from dayu.fins.storage.workspace_migration_fence import (
    WorkspaceFenceError,
    acquire_workspace_exclusive_fence,
    acquire_workspace_shared_fence,
)
from dayu.fins.storage.writer_lease import acquire_writer_lease
from tests.conftest import requires_symlink

_REPO = Path(__file__).resolve().parents[2]
_PYTHON = _REPO / ".venv/bin/python"
_SAFE_ENV = {
    "PATH": f"{_REPO}/.venv/bin:/Users/wsk/.hermes/node/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    "LC_ALL": "C",
    "PYTHONUTF8": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "DEVELOPER_DIR": "/Library/Developer/CommandLineTools",
    "DAYU_PLATFORM_PROFILE": "development",
}
_NAMES = ("fins_history", "fins_writer.lock", "fins_writer.json")


def _seed(root: Path) -> Path:
    """建立仅含自有数据的 reset 目标。

    Args:
        root: pytest 自有工作区。
    Returns:
        状态目录。
    Raises:
        OSError: 建立测试文件失败。
    """
    state = root / ".dayu"
    state.mkdir()
    for name in ("ordinary",):
        (state / name).write_bytes(b"ordinary")
    for name in ("config", "assets"):
        (root / name).mkdir()
        (root / name / "marker").write_bytes(b"retained on failure")
    return state


def _identity(path: Path) -> tuple[int, int, bytes]:
    """捕获自有普通文件的物理身份与字节。

    Args:
        path: 自有普通文件。
    Returns:
        设备、inode 和字节。
    Raises:
        OSError: 读取失败。
    """
    metadata = path.lstat()
    return metadata.st_dev, metadata.st_ino, path.read_bytes()


def _assert_untouched(root: Path) -> None:
    """确认预检失败没有删除普通状态及其它目标。

    Args:
        root: 自有工作区。
    Returns:
        无。
    Raises:
        AssertionError: 目标被提前删除。
    """
    assert (root / ".dayu/ordinary").read_bytes() == b"ordinary"
    for name in ("config", "assets"):
        assert (root / name / "marker").read_bytes() == b"retained on failure"


def _competitor(root: Path) -> int:
    """在 fresh 进程竞争真实 writer lease。

    Args:
        root: 自有工作区。
    Returns:
        竞争失败为 3，成功取得释放为 0。
    Raises:
        subprocess.TimeoutExpired: 子进程未及时完成。
    """
    code = """from pathlib import Path
import sys
from dayu.fins.storage.writer_lease import acquire_writer_lease, WriterLeaseError
try:
    lease = acquire_writer_lease(Path(sys.argv[1]))
except WriterLeaseError:
    sys.exit(3)
lease.release()
"""
    return subprocess.run(
        [str(_PYTHON), "-c", code, str(root)],
        env={**_SAFE_ENV, "COVERAGE_FILE": str(root / ".probe-coverage")},
        cwd=_REPO,
        capture_output=True,
        timeout=30,
    ).returncode


@pytest.mark.parametrize("name", _NAMES)
@pytest.mark.parametrize("dangling", [False, True])
@requires_symlink
def test_preserved_symlink_refuses_before_delete(tmp_path: Path, name: str, dangling: bool) -> None:
    """精确保留名链接始终拒绝，包含 dangling。

    Args:
        tmp_path: 自有目录。
        name: 保留名。
        dangling: 是否缺少链接目标。
    Returns:
        无。
    Raises:
        AssertionError: 非零删除或错误码不符。
    """
    state = _seed(tmp_path)
    target = tmp_path / "external"
    if not dangling:
        target.write_bytes(b"external")
    (state / name).symlink_to(target)
    before = (state / name).lstat().st_ino
    with pytest.raises(FinsStateResetError) as error:
        init_module._reset_workspace_init_targets(tmp_path)
    assert error.value.code is FinsStateResetErrorCode.UNSAFE_STATE_ROOT
    assert (state / name).lstat().st_ino == before
    assert target.exists() is not dangling
    _assert_untouched(tmp_path)


@pytest.mark.parametrize("name", ["repo_batches", "repo_backups", "remote_ops"])
@pytest.mark.parametrize("kind", ["nonempty", "file", "symlink", "empty", "absent"])
@requires_symlink
def test_recovery_roots(tmp_path: Path, name: str, kind: str) -> None:
    """全部恢复根必须为空真实目录或缺席。

    Args:
        tmp_path: 自有目录。
        name: 恢复根名称。
        kind: 物理形态。
    Returns:
        无。
    Raises:
        AssertionError: 预检行为不符。
    """
    state = _seed(tmp_path)
    path = state / name
    if kind in {"empty", "nonempty"}:
        path.mkdir()
        if kind == "nonempty":
            (path / "pending").write_bytes(b"opaque")
    elif kind == "file":
        path.write_bytes(b"opaque")
    elif kind == "symlink":
        path.symlink_to(tmp_path / "missing")
    if kind in {"empty", "absent"}:
        assert clear_resettable_dayu_state(workspace_root=tmp_path)
        assert not path.exists()
    else:
        with pytest.raises(FinsStateResetError) as error:
            init_module._reset_workspace_init_targets(tmp_path)
        assert error.value.code is FinsStateResetErrorCode.RECOVERY_REQUIRED
        _assert_untouched(tmp_path)


@pytest.mark.parametrize("kind", ["file", "symlink", "dangling"])
@requires_symlink
def test_unsafe_state_root(tmp_path: Path, kind: str) -> None:
    """状态根只有真实目录允许清理。

    Args:
        tmp_path: 自有目录。
        kind: 根类型。
    Returns:
        无。
    Raises:
        AssertionError: 不安全根未被拒绝。
    """
    state = tmp_path / ".dayu"
    if kind == "file":
        state.write_bytes(b"opaque")
    else:
        target = tmp_path / "target"
        if kind == "symlink":
            target.mkdir()
        state.symlink_to(target)
    with pytest.raises(FinsStateResetError):
        clear_resettable_dayu_state(workspace_root=tmp_path)


@pytest.mark.parametrize(
    "name", ["FINS_HISTORY", "FINS_WRITER.LOCK", "FINS_WRITER.JSON", "finſ_writer.lock", "finſ_hiſtory"]
)
def test_casefold_variants_refused(tmp_path: Path, name: str) -> None:
    """ASCII 和 Unicode 名称变体在所有卷上保守拒绝。

    Args:
        tmp_path: 自有目录。
        name: 变体名称。
    Returns:
        无。
    Raises:
        AssertionError: 名称预检失效。
    """
    state = _seed(tmp_path)
    (state / name).write_bytes(b"opaque")
    with pytest.raises(FinsStateResetError):
        init_module._reset_workspace_init_targets(tmp_path)
    _assert_untouched(tmp_path)


@pytest.mark.parametrize("name", _NAMES)
def test_hardlink_identity_refused(tmp_path: Path, name: str) -> None:
    """不依赖字符串规则的 hardlink 物理身份别名必须拒绝。

    Args:
        tmp_path: 自有目录。
        name: 保留名。
    Returns:
        无。
    Raises:
        AssertionError: 身份预检失效。
    """
    state = _seed(tmp_path)
    preserved = state / name
    preserved.write_bytes(b"opaque")
    os.link(preserved, state / "zzz-alias")
    with pytest.raises(FinsStateResetError):
        init_module._reset_workspace_init_targets(tmp_path)
    _assert_untouched(tmp_path)


@pytest.mark.parametrize("name", ["fins_history", "ordinary"])
def test_lstat_error_before_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """canonical 与普通子项 lstat 错误均在删除前传播。

    Args:
        tmp_path: 自有目录。
        monkeypatch: 替换管理器。
        name: 注入目标。
    Returns:
        无。
    Raises:
        AssertionError: 错误身份或删除时序不符。
    """
    state = _seed(tmp_path)
    original = Path.lstat
    failure = PermissionError("owned lstat")

    def fail(path: Path) -> os.stat_result:
        """读取元数据并注入本例错误。

        Args:
            path: 待检查路径。
        Returns:
            原始元数据。
        Raises:
            PermissionError: 本例指定目标。
        """
        if path == state / name:
            raise failure
        return original(path)

    monkeypatch.setattr(Path, "lstat", fail)
    with pytest.raises(PermissionError) as error:
        init_module._reset_workspace_init_targets(tmp_path)
    assert error.value is failure
    _assert_untouched(tmp_path)


@requires_symlink
def test_success_preserves_history_root_and_idle_lease(tmp_path: Path) -> None:
    """真实闲置 lease 经 reset 后 inode 持续互斥。

    Args:
        tmp_path: 自有目录。
    Returns:
        无。
    Raises:
        AssertionError: 保留身份、字节或真实竞争结果不符。
    """
    state = _seed(tmp_path)
    history = state / "fins_history"
    history.mkdir()
    for name in ("policy", "record", "operation"):
        (history / name).write_bytes(b"opaque history")
    target = tmp_path / "external"
    target.write_bytes(b"external")
    (state / "ordinary-link").symlink_to(target)
    root_inode = state.lstat().st_ino
    history_inode = history.lstat().st_ino
    lease = acquire_writer_lease(tmp_path)
    before_lock = _identity(state / "fins_writer.lock")
    before_info = _identity(state / "fins_writer.json")
    fd_inode = os.fstat(lease.lock_stream.fileno()).st_ino
    try:
        assert init_module._reset_workspace_init_targets(tmp_path) == (state, tmp_path / "config", tmp_path / "assets")
        assert state.lstat().st_ino == root_inode
        assert history.lstat().st_ino == history_inode
        assert _identity(state / "fins_writer.lock") == before_lock
        assert _identity(state / "fins_writer.json") == before_info
        assert os.fstat(lease.lock_stream.fileno()).st_ino == fd_inode
        assert all(path.read_bytes() == b"opaque history" for path in history.iterdir())
        assert target.read_bytes() == b"external"
        assert _competitor(tmp_path) == 3
        assert not clear_resettable_dayu_state(workspace_root=tmp_path)
    finally:
        lease.release()
    assert _competitor(tmp_path) == 0


@pytest.mark.parametrize("variant", ["FINS_WRITER.LOCK", "finſ_writer.lock", "fins_writer.lock"])
@requires_symlink
def test_alias_idle_lease_physical_oracle(tmp_path: Path, variant: str, isolated_reset: list[str]) -> None:
    """真实别名或保护链接拒绝后，原 lease 仍排斥新进程。

    Args:
        tmp_path: 自有目录。
        variant: 物理别名或 canonical 链接名称。
        isolated_reset: 局部公开入口隔离记录器。
    Returns:
        无。
    Raises:
        AssertionError: inode 或真实竞争结果不符。
    """
    state = _seed(tmp_path)
    variant_path = state / variant
    canonical = state / "fins_writer.lock"
    if variant == "fins_writer.lock":
        variant_path.symlink_to(state / "ordinary")
    else:
        variant_path.write_bytes(b"lock")
        if not canonical.exists() or canonical.stat().st_ino != variant_path.stat().st_ino:
            pytest.skip("本卷没有该名称的真实物理 alias；保守名称拒绝另有覆盖")
    lease = acquire_writer_lease(tmp_path)
    before = _identity(state / "ordinary")
    link_inode = variant_path.lstat().st_ino
    fd_inode = os.fstat(lease.lock_stream.fileno()).st_ino
    try:
        with pytest.raises(FinsStateResetError):
            init_module._reset_workspace_init_targets(tmp_path)
        _assert_untouched(tmp_path)
        assert init_module.run_init_command(Namespace(base=str(tmp_path), reset=True, overwrite=False)) == 1
        assert isolated_reset == []
        assert _identity(state / "ordinary") == before
        assert variant_path.lstat().st_ino == link_inode
        assert os.fstat(lease.lock_stream.fileno()).st_ino == fd_inode
        assert _competitor(tmp_path) == 3
    finally:
        lease.release()
    assert _competitor(tmp_path) == 0


def test_noop_and_bool(tmp_path: Path) -> None:
    """缺席、空目录、仅保留项及重复清理准确返回 bool。

    Args:
        tmp_path: 自有目录。
    Returns:
        无。
    Raises:
        AssertionError: 返回值或凭空创建行为不符。
    """
    assert not clear_resettable_dayu_state(workspace_root=tmp_path)
    state = tmp_path / ".dayu"
    assert not state.exists()
    state.mkdir()
    assert not clear_resettable_dayu_state(workspace_root=tmp_path)
    for name in _NAMES:
        (state / name).write_bytes(b"opaque")
    assert not clear_resettable_dayu_state(workspace_root=tmp_path)
    (state / "ordinary").write_bytes(b"ordinary")
    assert clear_resettable_dayu_state(workspace_root=tmp_path)
    assert not clear_resettable_dayu_state(workspace_root=tmp_path)


@pytest.mark.parametrize(
    "failure", [OSError("owned delete"), asyncio.CancelledError(), KeyboardInterrupt(), SystemExit(7), GeneratorExit()]
)
@pytest.mark.parametrize("partial", [False, True])
def test_delete_failure_stops_following_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: BaseException, partial: bool
) -> None:
    """首个或中途删除失败保持原异常并停止后续目标。

    Args:
        tmp_path: 自有目录。
        monkeypatch: 替换管理器。
        failure: 本例原异常实例。
        partial: 是否先完成一次普通删除。
    Returns:
        无。
    Raises:
        AssertionError: 异常身份、后续动作或清理不符。
    """
    state = _seed(tmp_path)
    (state / "zzz").write_bytes(b"second")
    (state / "fins_history").write_bytes(b"preserved")
    original = Path.unlink

    def fail(path: Path, missing_ok: bool = False) -> None:
        """删除本例普通路径并按指定顺序失败。

        Args:
            path: 普通路径。
            missing_ok: 标准库缺席参数。
        Returns:
            无。
        Raises:
            BaseException: 本例原异常。
        """
        if path == state / ("zzz" if partial else "ordinary"):
            raise failure
        original(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail)
    with pytest.raises(type(failure)) as error:
        init_module._reset_workspace_init_targets(tmp_path)
    assert error.value is failure
    assert (state / "fins_history").read_bytes() == b"preserved"
    assert (tmp_path / "config/marker").exists()
    assert (tmp_path / "assets/marker").exists()
    assert (state / "ordinary").exists() is not partial
    with acquire_workspace_exclusive_fence(tmp_path):
        pass


def test_same_process_shared_and_unsupported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """同进程 SH 及模拟不支持平台均在目标删除前拒绝。

    Args:
        tmp_path: 自有目录。
        monkeypatch: 替换管理器。
    Returns:
        无。
    Raises:
        AssertionError: 准入或目标状态不符。
    """
    _seed(tmp_path)
    with acquire_workspace_shared_fence(tmp_path):
        with pytest.raises(WorkspaceFenceError):
            init_module._reset_workspace_init_targets(tmp_path)
    _assert_untouched(tmp_path)
    monkeypatch.setattr(fence_module, "_SUPPORTED_POSIX", False)
    with pytest.raises(WorkspaceFenceError):
        init_module._reset_workspace_init_targets(tmp_path)
    _assert_untouched(tmp_path)


def test_error_contract() -> None:
    """错误接口严格限定枚举和只读代码。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 公共错误合同不符。
    """
    assert len(FinsStateResetErrorCode) == 2
    error = FinsStateResetError(FinsStateResetErrorCode.RECOVERY_REQUIRED)
    assert str(error) == "fins_reset:recovery_required"
    pytest.raises(TypeError, FinsStateResetError, "recovery_required")
    with pytest.raises(AttributeError):
        setattr(error, "code", FinsStateResetErrorCode.UNSAFE_STATE_ROOT)


def test_cli_import_does_not_load_fins() -> None:
    """普通 CLI import 不引入新的 Fins 包链。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 普通 import 扩入 Fins。
    """
    result = subprocess.run(
        [str(_PYTHON), "-c", "import sys; import dayu.cli.commands.init; assert 'dayu.fins' not in sys.modules"],
        env={**_SAFE_ENV, "COVERAGE_FILE": str(_REPO / "workspace/tmp/s3br-author-owned-runner/.import-coverage")},
        cwd=_REPO,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr.decode()


@pytest.fixture()
def isolated_reset(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """局部收口 reset 后的 provider 和外部探测路径。

    Args:
        monkeypatch: 本例替换管理器。
    Returns:
        复制和迁移实际到达记录。
    Raises:
        AssertionError: EX 范围或复制顺序错误。
    """
    calls: list[str] = []

    def copy(base_dir: Path, *, overwrite: bool) -> Path:
        """在 config 复制内部证明 reset EX 已释放。

        Args:
            base_dir: 自有工作区。
            overwrite: 原复制参数。
        Returns:
            自有配置目录。
        Raises:
            WorkspaceFenceError: reset EX 未释放。
        """
        del overwrite
        with acquire_workspace_exclusive_fence(base_dir):
            calls.append("copy")
        path = base_dir / "config"
        path.mkdir(exist_ok=True)
        return path

    def assets(base_dir: Path, *, overwrite: bool) -> Path:
        """在 assets 复制内部证明 EX 已释放。

        Args:
            base_dir: 自有工作区。
            overwrite: 原复制参数。
        Returns:
            自有 assets 目录。
        Raises:
            WorkspaceFenceError: reset EX 未释放。
        """
        del overwrite
        with acquire_workspace_exclusive_fence(base_dir):
            calls.append("assets")
        path = base_dir / "assets"
        path.mkdir(exist_ok=True)
        return path

    def migrate(*, base_dir: Path, config_dir: Path) -> None:
        """未来迁移在自己的 fresh EX 内运行。

        Args:
            base_dir: 自有工作区。
            config_dir: 本例复制产物。
        Returns:
            无。
        Raises:
            AssertionError: 参数错误。
            WorkspaceFenceError: reset EX 未释放。
        """
        assert config_dir == base_dir / "config"
        with acquire_workspace_exclusive_fence(base_dir):
            calls.append("migration")

    def stop() -> str:
        """provider 前受控结束。

        Args:
            无。
        Returns:
            不返回。
        Raises:
            SystemExit: 本例停止点。
        """
        raise SystemExit(0)

    monkeypatch.setattr(init_module, "_copy_config", copy)
    monkeypatch.setattr(init_module, "_copy_assets", assets)
    monkeypatch.setattr(init_module, "apply_all_workspace_migrations", migrate)
    monkeypatch.setattr(init_module, "_prompt_provider_selection", stop)
    monkeypatch.setattr(init_module, "_confirm_workspace_reset", lambda _base: True)
    return calls


def test_public_reset_scope(tmp_path: Path, isolated_reset: list[str]) -> None:
    """公开 reset 的复制和迁移在 schema EX 之外。

    Args:
        tmp_path: 自有目录。
        isolated_reset: 局部隔离记录器。
    Returns:
        无。
    Raises:
        AssertionError: 执行顺序错误。
    """
    _seed(tmp_path)
    with pytest.raises(SystemExit):
        init_module.run_init_command(Namespace(base=str(tmp_path), reset=True, overwrite=False))
    assert isolated_reset == ["copy", "assets", "migration"]


def test_process_shared_refuses_helper_and_public(tmp_path: Path, isolated_reset: list[str]) -> None:
    """独立真实 SH 进程阻止 helper/public 全部目标删除。

    Args:
        tmp_path: 自有目录。
        isolated_reset: 局部隔离记录器。
    Returns:
        无。
    Raises:
        AssertionError: 实际锁、字节或 inode 不符。
    """
    state = _seed(tmp_path)
    paths = [state / "ordinary", tmp_path / "config/marker", tmp_path / "assets/marker"]
    before = [_identity(path) for path in paths]
    code = """import sys
from pathlib import Path
from dayu.fins.storage.workspace_migration_fence import acquire_workspace_shared_fence
with acquire_workspace_shared_fence(Path(sys.argv[1])):
    print('READY', flush=True)
    sys.stdin.readline()
"""
    process = subprocess.Popen(
        [str(_PYTHON), "-c", code, str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**_SAFE_ENV, "COVERAGE_FILE": str(tmp_path / ".probe-coverage")},
        cwd=_REPO,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "READY"
        with pytest.raises(WorkspaceFenceError):
            clear_resettable_dayu_state(workspace_root=tmp_path)
        assert init_module.run_init_command(Namespace(base=str(tmp_path), reset=True, overwrite=False)) == 1
        assert [_identity(path) for path in paths] == before
        assert isolated_reset == []
    finally:
        process.communicate("release\n", timeout=30)
    assert process.returncode == 0


def test_public_error_and_control_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_reset: list[str]
) -> None:
    """公开指定错误安全返回，控制流保持原实例且释放 advisory。

    Args:
        tmp_path: 自有目录。
        monkeypatch: 本例替换管理器。
        isolated_reset: 局部隔离记录器。
    Returns:
        无。
    Raises:
        AssertionError: 结果或后续动作错误。
    """
    state = _seed(tmp_path)
    (state / "fins_history").symlink_to(tmp_path / "missing")
    args = Namespace(base=str(tmp_path), reset=True, overwrite=False)
    assert init_module.run_init_command(args) == 1
    (state / "fins_history").unlink()
    failure = KeyboardInterrupt()
    original = Path.unlink

    def fail(path: Path, missing_ok: bool = False) -> None:
        """本例删除点抛出同一个控制流实例。

        Args:
            path: 待删除路径。
            missing_ok: 标准库缺席参数。
        Returns:
            无。
        Raises:
            KeyboardInterrupt: 本例控制流。
        """
        if path == state / "ordinary":
            raise failure
        original(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail)
    with pytest.raises(KeyboardInterrupt) as error:
        init_module.run_init_command(args)
    assert error.value is failure
    assert isolated_reset == []
    _assert_untouched(tmp_path)
    from dayu.state_dir_lock import StateDirSingleInstanceLock

    lock = StateDirSingleInstanceLock(
        state_dir=tmp_path,
        lock_file_name=init_module._INIT_WORKSPACE_LOCK_FILE_NAME,
        lock_name=init_module._INIT_WORKSPACE_LOCK_NAME,
    )
    lock.acquire()
    lock.release()


def test_ex_precedes_first_state_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """首次 .dayu 元数据读取已经持有真实 schema EX。

    Args:
        tmp_path: 自有目录。
        monkeypatch: 本例替换管理器。
    Returns:
        无。
    Raises:
        AssertionError: 首次读取未受 EX 保护。
    """
    state = _seed(tmp_path)
    original = Path.lstat
    reads: list[Path] = []

    def checked(path: Path) -> os.stat_result:
        """读取根元数据前尝试真实 SH，必须被 EX 拒绝。

        Args:
            path: 待检查路径。
        Returns:
            原始元数据。
        Raises:
            AssertionError: 未持有排他锁。
            OSError: 原始元数据读取失败。
        """
        if path == state:
            reads.append(path)
            with pytest.raises(WorkspaceFenceError):
                acquire_workspace_shared_fence(tmp_path)
        return original(path)

    monkeypatch.setattr(Path, "lstat", checked)
    assert clear_resettable_dayu_state(workspace_root=tmp_path)
    assert reads
