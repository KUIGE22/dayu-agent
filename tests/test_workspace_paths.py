"""dayu.workspace_paths 模块测试。"""

from __future__ import annotations

import os
import inspect
from collections.abc import Callable
from pathlib import Path

from dayu import workspace_paths as state_paths
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1, OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
)

import pytest

from dayu.workspace_paths import (
    build_cli_conversation_label_lock_dir,
    build_cli_conversation_label_record_path,
    build_cli_conversation_registry_dir,
    build_conversation_store_dir,
    build_dayu_root_path,
    build_host_store_default_path,
    build_interactive_state_dir,
    build_sec_cache_dir,
    build_sec_throttle_dir,
    build_wechat_state_dir,
    extract_wechat_instance_label,
    list_wechat_state_dirs,
)

pytestmark = pytest.mark.unit


class TestBuildDayuRootPath:
    """build_dayu_root_path 测试。"""

    def test_returns_dot_dayu_under_workspace(self, tmp_path: Path) -> None:
        """应返回 workspace 下的 .dayu 路径。"""
        result = build_dayu_root_path(tmp_path)
        assert result == tmp_path / ".dayu"


class TestBuildHostStoreDefaultPath:
    """build_host_store_default_path 测试。"""

    def test_returns_db_under_dayu_host(self, tmp_path: Path) -> None:
        """应返回 .dayu/host/dayu_host.db 路径。"""
        result = build_host_store_default_path(tmp_path)
        assert result == tmp_path / ".dayu" / "host" / "dayu_host.db"


class TestBuildConversationStoreDir:
    """build_conversation_store_dir 测试。"""

    def test_returns_session_dir(self, tmp_path: Path) -> None:
        """应返回 .dayu/session 路径。"""
        result = build_conversation_store_dir(tmp_path)
        assert result == tmp_path / ".dayu" / "session"


class TestBuildInteractiveStateDir:
    """build_interactive_state_dir 测试。"""

    def test_returns_interactive_dir(self, tmp_path: Path) -> None:
        """应返回 .dayu/interactive 路径。"""
        result = build_interactive_state_dir(tmp_path)
        assert result == tmp_path / ".dayu" / "interactive"


class TestBuildCliConversationRegistryDir:
    """build_cli_conversation_registry_dir 测试。"""

    def test_returns_cli_conversations_dir(self, tmp_path: Path) -> None:
        """应返回 .dayu/cli-conversations 路径。"""
        result = build_cli_conversation_registry_dir(tmp_path)
        assert result == tmp_path / ".dayu" / "cli-conversations"


class TestBuildCliConversationLabelRecordPath:
    """build_cli_conversation_label_record_path 测试。"""

    def test_returns_label_record_path(self, tmp_path: Path) -> None:
        """应返回指定 label 的 json record 路径。"""
        result = build_cli_conversation_label_record_path(tmp_path, "alpha_1")
        assert result == tmp_path / ".dayu" / "cli-conversations" / "alpha_1.json"


class TestBuildCliConversationLabelLockDir:
    """build_cli_conversation_label_lock_dir 测试。"""

    def test_returns_label_lock_dir(self, tmp_path: Path) -> None:
        """应返回指定 label 的锁目录路径。"""

        result = build_cli_conversation_label_lock_dir(tmp_path, "alpha_1")
        assert result == tmp_path / ".dayu" / "cli-conversations" / "locks" / "alpha_1"


class TestBuildSecCacheDir:
    """build_sec_cache_dir 测试。"""

    def test_returns_sec_cache_dir(self, tmp_path: Path) -> None:
        """应返回 .dayu/sec_cache 路径。"""
        result = build_sec_cache_dir(tmp_path)
        assert result == tmp_path / ".dayu" / "sec_cache"


class TestBuildSecThrottleDir:
    """build_sec_throttle_dir 测试。"""

    def test_returns_sec_throttle_dir(self, tmp_path: Path) -> None:
        """应返回 .dayu/sec_throttle 路径。"""
        result = build_sec_throttle_dir(tmp_path)
        assert result == tmp_path / ".dayu" / "sec_throttle"


class TestBuildWechatStateDir:
    """build_wechat_state_dir 测试。"""

    def test_default_label(self, tmp_path: Path) -> None:
        """默认标签应生成 wechat-default 目录。"""
        result = build_wechat_state_dir(tmp_path)
        assert result == tmp_path / ".dayu" / "wechat-default"

    def test_custom_label(self, tmp_path: Path) -> None:
        """自定义标签应生成对应目录。"""
        result = build_wechat_state_dir(tmp_path, label="alice")
        assert result == tmp_path / ".dayu" / "wechat-alice"


class TestExtractWechatInstanceLabel:
    """extract_wechat_instance_label 测试。"""

    def test_prefix_match_returns_label(self) -> None:
        """前缀匹配成功应返回标签。"""
        result = extract_wechat_instance_label("wechat-default")
        assert result == "default"

    def test_prefix_match_custom_label(self) -> None:
        """自定义标签应正确提取。"""
        result = extract_wechat_instance_label("wechat-alice")
        assert result == "alice"

    def test_no_prefix_returns_none(self) -> None:
        """不以 wechat- 开头应返回 None。"""
        result = extract_wechat_instance_label("other-dir")
        assert result is None

    def test_empty_label_returns_none(self) -> None:
        """仅有前缀无标签应返回 None。"""
        result = extract_wechat_instance_label("wechat-")
        assert result is None

    def test_whitespace_stripped(self) -> None:
        """前后空白应被 strip 后再匹配。"""
        result = extract_wechat_instance_label("  wechat-foo  ")
        assert result == "foo"

    def test_empty_string_returns_none(self) -> None:
        """空字符串应返回 None。"""
        result = extract_wechat_instance_label("")
        assert result is None

    def test_whitespace_only_returns_none(self) -> None:
        """仅空白字符应 strip 后返回 None。"""
        result = extract_wechat_instance_label("   ")
        assert result is None


class TestListWechatStateDirs:
    """list_wechat_state_dirs 测试。"""

    def test_dayu_root_not_exists_returns_empty(self, tmp_path: Path) -> None:
        """.dayu 目录不存在时应返回空元组。"""
        result = list_wechat_state_dirs(tmp_path)
        assert result == ()

    def test_dayu_root_is_file_returns_empty(self, tmp_path: Path) -> None:
        """.dayu 是文件而非目录时应返回空元组。"""
        dayu_file = tmp_path / ".dayu"
        dayu_file.write_text("not a dir")
        result = list_wechat_state_dirs(tmp_path)
        assert result == ()

    def test_skips_non_directory_entries(self, tmp_path: Path) -> None:
        """应跳过非目录的条目。"""
        dayu_root = tmp_path / ".dayu"
        dayu_root.mkdir()
        # 创建一个文件，名称虽然匹配前缀但不是目录
        (dayu_root / "wechat-file").write_text("x")
        result = list_wechat_state_dirs(tmp_path)
        assert result == ()

    def test_skips_dirs_with_invalid_label(self, tmp_path: Path) -> None:
        """应跳过目录名无法提取标签的目录。"""
        dayu_root = tmp_path / ".dayu"
        dayu_root.mkdir()
        (dayu_root / "other-dir").mkdir()
        # wechat- 无标签
        (dayu_root / "wechat-").mkdir()
        result = list_wechat_state_dirs(tmp_path)
        assert result == ()

    def test_returns_matching_dirs_sorted(self, tmp_path: Path) -> None:
        """应返回匹配的目录并按名称排序。"""
        dayu_root = tmp_path / ".dayu"
        dayu_root.mkdir()
        # 乱序创建
        (dayu_root / "wechat-charlie").mkdir()
        (dayu_root / "wechat-alice").mkdir()
        (dayu_root / "wechat-bob").mkdir()

        result = list_wechat_state_dirs(tmp_path)
        assert result == (
            dayu_root / "wechat-alice",
            dayu_root / "wechat-bob",
            dayu_root / "wechat-charlie",
        )

    def test_mixed_entries_filters_correctly(self, tmp_path: Path) -> None:
        """混合目录与文件时应只返回有效 wechat 状态目录。"""
        dayu_root = tmp_path / ".dayu"
        dayu_root.mkdir()
        (dayu_root / "wechat-apple").mkdir()
        (dayu_root / "random-file").write_text("x")
        (dayu_root / "other-dir").mkdir()
        (dayu_root / "wechat-").mkdir()

        result = list_wechat_state_dirs(tmp_path)
        assert result == (dayu_root / "wechat-apple",)


# P1只读inventory用真实pytest-owned树；clock与底层OS故障是显式合成输入。


class _InventoryClock:
    def __init__(self) -> None:
        """建立本测试的合成能力/故障字段；无外部输入、返回或系统副作用。"""
        self.now = 10
        self.epoch = "1" * 64
        self.failure: RuntimeError | None = None
        self.now_failure: RuntimeError | None = None
        self.calls: list[str] = []
        self.expire_after = 1000000

    def monotonic_epoch_identity_sha256(self) -> str:
        """记录并返回合成epoch；无参数，配置故障时抛RuntimeError。"""
        self.calls.append("epoch")
        if self.failure:
            raise self.failure
        return self.epoch

    def now_monotonic_ns(self) -> int:
        """记录并返回合成now；无参数，配置故障时抛RuntimeError。"""
        self.calls.append("now")
        if self.failure:
            raise self.failure
        if self.now_failure:
            raise self.now_failure
        return 100 if len(self.calls) >= self.expire_after else self.now

    def wait_until_monotonic_ns(self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1) -> None:
        """禁止inventory等待；参数为原neutral能力，始终抛AssertionError。"""
        raise AssertionError("inventory must not wait")


class _InventoryCancellation:
    def __init__(self) -> None:
        """建立本测试的合成能力/故障字段；无外部输入、返回或系统副作用。"""
        self.failure: Exception | None = None
        self.calls = 0

    def raise_if_cancelled(self) -> None:
        """记录取消检查；无参数/返回，配置故障时抛该明确异常。"""
        self.calls += 1
        if self.failure:
            raise self.failure


class _InventoryFilesystem:
    """只替换workspace模块最底层OS边界，生产owner/helpers保持真实。"""
    O_RDONLY = os.O_RDONLY
    O_DIRECTORY = os.O_DIRECTORY
    O_NOFOLLOW = os.O_NOFOLLOW
    O_CLOEXEC = os.O_CLOEXEC

    def __init__(self) -> None:
        """建立本测试的合成能力/故障字段；无外部输入、返回或系统副作用。"""
        self.held: set[int] = set()
        self.opens: list[str] = []
        self.unreadable_stat: set[str] = set()
        self.unreadable_open: set[str] = set()
        self.names: list[str] | None = None
        self.name_mapping: dict[str, str] = {}
        self.same_inode = False
        self.wrong_owner = False
        self.close_failed = False
        self.enumerations = 0
        self.mutation_root: Path | None = None
        self.mutation = ""
        self.race_open = False
        self.late_entry_error = ""
        self.absence_root: Path | None = None

    def open(self, name: str, flags: int, *, dir_fd: int | None = None) -> int:
        """按指定名字/flags/父FD委派真实open；返回并登记FD，配置拒绝抛PermissionError。"""
        self.opens.append(name)
        if name in self.unreadable_open:
            raise PermissionError("synthetic open denial")
        physical_name = "wechat-alpha" if self.same_inode and name == "wechat-Alpha" else self.name_mapping.get(name, name)
        fd = os.open(physical_name, flags, dir_fd=dir_fd)
        self.held.add(fd)
        return fd

    def close(self, fd: int) -> None:
        """真实关闭并移除指定FD；无返回，配置故障抛OSError。"""
        os.close(fd)
        self.held.remove(fd)
        if self.close_failed:
            raise OSError("synthetic close failure after actual close")

    def fstat(self, fd: int) -> os.stat_result:
        """返回指定FD的真实或明确故障身份；未知FD抛OSError。"""
        value = os.fstat(fd)
        if self.race_open and len(self.opens) > 1 and fd == max(self.held):
            return _inventory_stat(value, inode=value.st_ino + 1)
        return value

    def stat(self, name: str, *, dir_fd: int, follow_symlinks: bool) -> os.stat_result:
        """按held父FD观察名字；返回真实或明确合成stat，配置不可读抛PermissionError。"""
        if name in self.unreadable_stat:
            raise PermissionError("synthetic stat denial")
        if self.same_inode and name == "wechat-Alpha":
            name = "wechat-alpha"
        try:
            result = os.stat(self.name_mapping.get(name, name), dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        except FileNotFoundError:
            if name == ".dayu" and self.absence_root is not None:
                self.absence_root.mkdir(mode=0o700)
                self.absence_root = None
            raise
        if self.wrong_owner and name.startswith("wechat-"):
            return _inventory_stat(result, uid=result.st_uid + 1)
        return result

    def listdir(self, fd: int) -> list[str]:
        """返回指定FD的实际/合成完整名字，并在指定边界变更fixture；OS失败原样抛出。"""
        self.enumerations += 1
        result = list(self.names) if self.names is not None else os.listdir(fd)
        if self.enumerations == 1 and self.mutation_root is not None:
            if self.mutation == "appear":
                (self.mutation_root / "wechat-new").mkdir(mode=0o700)
            elif self.mutation == "disappear":
                (self.mutation_root / "wechat-alpha").rmdir()
            elif self.mutation == "replace":
                (self.mutation_root / "wechat-alpha").rename(self.mutation_root / "other-old")
                (self.mutation_root / "wechat-alpha").mkdir(mode=0o700)
        if self.enumerations == 2:
            if self.late_entry_error == "unreadable":
                self.unreadable_stat.add("wechat-alpha")
            elif self.late_entry_error == "readable":
                self.unreadable_stat.clear()
            elif self.late_entry_error == "missing":
                assert self.mutation_root is not None
                (self.mutation_root / "wechat-alpha").rmdir()
        return result


def _inventory_stat(before: os.stat_result, *, uid: int | None = None, inode: int | None = None) -> os.stat_result:
    """从原stat和显式替换uid/inode生成底层合成stat；返回完整ns身份，不读取文件。"""
    values = list(before)
    values[1] = before.st_ino if inode is None else inode
    values[4] = before.st_uid if uid is None else uid
    return os.stat_result(values, {
        "st_atime_ns": before.st_atime_ns, "st_mtime_ns": before.st_mtime_ns, "st_ctime_ns": before.st_ctime_ns,
    })


def _observe_inventory(
    workspace: Path, *, clock: _InventoryClock | None = None, cancellation: _InventoryCancellation | None = None,
) -> state_paths.WechatStateRootInventoryV1:
    """以指定fixture和显式合成控制能力调用真实public owner；返回inventory或原观察错误。"""
    return state_paths.enumerate_wechat_state_root_evidence_v1(
        workspace_root=workspace, expected_uid=os.geteuid(), expected_gid=os.getegid(), deadline_monotonic_ns=100,
        expected_monotonic_epoch_identity_sha256="1" * 64,
        monotonic_clock=clock or _InventoryClock(), cancellation=cancellation or _InventoryCancellation(),
    )


def _owned_state_workspace(tmp_path: Path) -> tuple[Path, Path]:
    """在pytest已拥有目录下创建0700状态根；返回workspace/root，OS错误原样抛出。"""
    workspace = tmp_path.resolve()
    workspace.chmod(0o700)
    root = workspace / ".dayu"
    root.mkdir(mode=0o700)
    return workspace, root


def test_strict_state_inventory_actual_candidates_and_no_content_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """真实目录、文件、FIFO、链接、坏label均一row，不读取任何state内容。"""
    workspace, root = _owned_state_workspace(tmp_path)
    for name in ("wechat-zeta", "wechat-alpha", "wechat-", "wechat-bad.label", "other-dir"):
        (root / name).mkdir(mode=0o700)
    (root / "wechat-file").write_bytes(b"synthetic opaque content")
    os.mkfifo(root / "wechat-fifo", mode=0o600)
    (root / "wechat-link").symlink_to(root / "wechat-alpha", target_is_directory=True)
    filesystem = _InventoryFilesystem()
    monkeypatch.setattr(state_paths, "os", filesystem)
    result = _observe_inventory(workspace)
    assert not filesystem.held
    assert result.dayu_root_absent is False and result.dayu_root is not None
    assert result.workspace.path == workspace and result.dayu_root.path == root
    assert result.workspace.mode == 0o700
    assert [row.name for row in result.entries] == sorted(row.name for row in result.entries)
    dispositions = {row.name: row.disposition for row in result.entries}
    assert dispositions == {
        "wechat-": "MALFORMED_NAME", "wechat-alpha": "DIRECTORY", "wechat-bad.label": "MALFORMED_NAME",
        "wechat-fifo": "WRONG_KIND", "wechat-file": "WRONG_KIND", "wechat-link": "SYMLINK", "wechat-zeta": "DIRECTORY",
    }
    assert "wechat-file" not in filesystem.opens and "wechat-fifo" not in filesystem.opens
    assert "wechat-link" not in filesystem.opens
    assert (root / "wechat-file").read_bytes() == b"synthetic opaque content"


def test_strict_inventory_empty_and_verified_absence(tmp_path: Path) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace = tmp_path.resolve()
    workspace.chmod(0o700)
    absent = _observe_inventory(workspace)
    assert absent.dayu_root_absent and absent.dayu_root is None and absent.entries == ()
    (workspace / ".dayu").mkdir(mode=0o700)
    empty = _observe_inventory(workspace)
    assert not empty.dayu_root_absent and empty.dayu_root is not None and empty.entries == ()


@pytest.mark.parametrize("kind", ["file", "symlink", "mode", "workspace-mode", "workspace-symlink"])
def test_strict_inventory_invalid_roots_never_absent(tmp_path: Path, kind: str) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace = tmp_path.resolve()
    workspace.chmod(0o700)
    if kind == "file":
        (workspace / ".dayu").write_bytes(b"synthetic")
    elif kind == "symlink":
        (workspace / ".dayu").symlink_to(workspace, target_is_directory=True)
    elif kind == "workspace-mode":
        workspace.chmod(0o777)
    elif kind == "workspace-symlink":
        (workspace / "link").symlink_to(workspace, target_is_directory=True)
        workspace = workspace / "link"
    else:
        (workspace / ".dayu").mkdir(mode=0o777)
        (workspace / ".dayu").chmod(0o777)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1):
        _observe_inventory(workspace)


@pytest.mark.parametrize("operation", ["root-stat", "root-open", "entry-stat", "entry-open", "wrong-owner"])
def test_strict_inventory_unreadable_and_wrong_owner_are_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str,
) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace, root = _owned_state_workspace(tmp_path)
    (root / "wechat-alpha").mkdir(mode=0o700)
    fs = _InventoryFilesystem()
    if operation == "root-stat":
        fs.unreadable_stat.add(".dayu")
    elif operation == "root-open":
        fs.unreadable_open.add(".dayu")
    elif operation == "entry-stat":
        fs.unreadable_stat.add("wechat-alpha")
    elif operation == "entry-open":
        fs.unreadable_open.add("wechat-alpha")
    else:
        fs.wrong_owner = True
    monkeypatch.setattr(state_paths, "os", fs)
    if operation.startswith("root-"):
        with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="ROOT_UNREADABLE"):
            _observe_inventory(workspace)
    else:
        result = _observe_inventory(workspace)
        assert len(result.entries) == 1
        assert result.entries[0].disposition == ("WRONG_OWNER" if operation == "wrong-owner" else "UNREADABLE")
    assert not fs.held


def test_strict_inventory_case_slots_actual_filesystem(tmp_path: Path, record_property: Callable[[str, str], None]) -> None:
    """只在真实inode不同才报告物理双slot，否则核本机实际单slot。"""
    workspace, root = _owned_state_workspace(tmp_path)
    (root / "wechat-alpha").mkdir(mode=0o700)
    try:
        (root / "wechat-Alpha").mkdir(mode=0o700)
    except FileExistsError:
        assert (root / "wechat-alpha").stat().st_ino == (root / "wechat-Alpha").stat().st_ino
        record_property("case_slot_precondition", "NON_DISTINCT_CASE_SLOTS")
        result = _observe_inventory(workspace)
        assert [row.name for row in result.entries] == ["wechat-alpha"]
    else:
        assert (root / "wechat-alpha").stat().st_ino != (root / "wechat-Alpha").stat().st_ino
        record_property("case_slot_precondition", "DISTINCT_CASE_SLOTS")
        assert [row.instance_label for row in _observe_inventory(workspace).entries] == ["Alpha", "alpha"]


@pytest.mark.parametrize("same_inode", [False, True])
def test_strict_inventory_synthetic_exact_case_names_and_inode_truth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, same_inode: bool,
) -> None:
    """显式底层名字/stat事实：不同case不同inode合法，同inode明确冲突。"""
    workspace, root = _owned_state_workspace(tmp_path)
    (root / "wechat-alpha").mkdir(mode=0o700)
    (root / "physical-beta").mkdir(mode=0o700)
    fs = _InventoryFilesystem()
    fs.names = ["wechat-alpha", "wechat-Alpha"]
    fs.name_mapping = {"wechat-Alpha": "physical-beta"}
    fs.same_inode = same_inode
    monkeypatch.setattr(state_paths, "os", fs)
    if same_inode:
        with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="ROOT_DRIFT"):
            _observe_inventory(workspace)
    else:
        rows = _observe_inventory(workspace).entries
        assert [row.name for row in rows] == ["wechat-Alpha", "wechat-alpha"]
        assert [row.instance_label for row in rows] == ["Alpha", "alpha"]
        assert rows[0].identity is not None and rows[1].identity is not None
        assert rows[0].identity.st_ino != rows[1].identity.st_ino
    assert not fs.held


@pytest.mark.parametrize("mutation", ["appear", "disappear", "replace"])
def test_strict_inventory_directory_drift_closes_every_fd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace, root = _owned_state_workspace(tmp_path)
    (root / "wechat-alpha").mkdir(mode=0o700)
    fs = _InventoryFilesystem()
    fs.mutation_root, fs.mutation = root, mutation
    monkeypatch.setattr(state_paths, "os", fs)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="ROOT_DRIFT"):
        _observe_inventory(workspace)
    assert not fs.held


@pytest.mark.parametrize(("names", "detail"), [
    (["wechat-alpha", "wechat-alpha"], "ROOT_DRIFT"),
    (["wechat-e\u0301"], "NAME_ENCODING_INVALID"), (["wechat-\ud800"], "NAME_ENCODING_INVALID"),
    ([f"wechat-{n}" for n in range(4097)], "ENTRY_LIMIT"),
])
def test_strict_inventory_exact_duplicate_bad_encoding_and_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: list[str], detail: str,
) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace, _ = _owned_state_workspace(tmp_path)
    fs = _InventoryFilesystem()
    fs.names = names
    monkeypatch.setattr(state_paths, "os", fs)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match=detail):
        _observe_inventory(workspace)
    assert not fs.held


@pytest.mark.parametrize("boundary", ["race-open", "close"])
def test_strict_inventory_open_race_and_close_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, boundary: str) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace, _ = _owned_state_workspace(tmp_path)
    fs = _InventoryFilesystem()
    fs.race_open = boundary == "race-open"
    fs.close_failed = boundary == "close"
    monkeypatch.setattr(state_paths, "os", fs)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="ROOT_DRIFT" if boundary == "race-open" else "FD_CLOSE_FAILED"):
        _observe_inventory(workspace)
    assert not fs.held


@pytest.mark.parametrize(("failure", "detail"), [
    ("cancel", "CANCELLED"), ("unknown-control", "CONTROL_FAILED"), ("typed-control", "CONTROL_FAILED"),
    ("clock-error", "CLOCK_INVALID"), ("now-error", "CLOCK_INVALID"), ("bad-epoch", "CLOCK_INVALID"), ("epoch-drift", "CLOCK_EPOCH_DRIFT"),
    ("negative-now", "CLOCK_INVALID"), ("bool-now", "CLOCK_INVALID"), ("expired", "DEADLINE_EXCEEDED"),
    ("late-expired", "DEADLINE_EXCEEDED"),
])
def test_strict_inventory_control_errors_never_late_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str, detail: str,
) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    workspace, _ = _owned_state_workspace(tmp_path)
    clock, cancellation, fs = _InventoryClock(), _InventoryCancellation(), _InventoryFilesystem()
    if failure == "cancel":
        cancellation.failure = OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="SYNTHETIC")
    elif failure == "unknown-control":
        cancellation.failure = RuntimeError("synthetic control error")
    elif failure == "typed-control":
        cancellation.failure = OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.PROVIDER_FAILED, detail_code="SYNTHETIC")
    elif failure == "clock-error":
        clock.failure = RuntimeError("synthetic clock error")
    elif failure == "now-error":
        clock.now_failure = RuntimeError("synthetic now error")
    elif failure == "bad-epoch":
        clock.epoch = "bad"
    elif failure == "epoch-drift":
        clock.epoch = "2" * 64
    elif failure == "negative-now":
        clock.now = -1
    elif failure == "bool-now":
        clock.now = True
    elif failure == "expired":
        clock.now = 100
    else:
        clock.expire_after = 20
    monkeypatch.setattr(state_paths, "os", fs)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1) as error:
        _observe_inventory(workspace, clock=clock, cancellation=cancellation)
    assert error.value.detail_code == detail and str(error.value) == detail
    assert not fs.held
    with pytest.raises(AttributeError):
        setattr(error.value, "detail_code", detail)


@pytest.mark.parametrize("field", ["workspace", "uid", "gid", "deadline", "epoch"])
def test_strict_inventory_invalid_explicit_inputs(tmp_path: Path, field: str) -> None:
    """对明确合成输入执行public inventory并断言固定行为；测试断言失败抛AssertionError。"""
    kwargs = dict(
        workspace_root=tmp_path.resolve(), expected_uid=os.geteuid(), expected_gid=os.getegid(), deadline_monotonic_ns=100,
        expected_monotonic_epoch_identity_sha256="1" * 64, monotonic_clock=_InventoryClock(), cancellation=_InventoryCancellation(),
    )
    keys = {"workspace": "workspace_root", "uid": "expected_uid", "gid": "expected_gid", "deadline": "deadline_monotonic_ns", "epoch": "expected_monotonic_epoch_identity_sha256"}
    kwargs[keys[field]] = {"workspace": Path("relative"), "uid": True, "gid": -1, "deadline": 1 << 63, "epoch": "x"}[field]
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="INPUT_INVALID"):
        bound = inspect.signature(state_paths.enumerate_wechat_state_root_evidence_v1).bind(**kwargs)
        state_paths.enumerate_wechat_state_root_evidence_v1(*bound.args, **bound.kwargs)
    with pytest.raises(ValueError):
        bound = inspect.signature(state_paths.WechatStateRootObservationErrorV1).bind(detail_code="not-a-detail")
        state_paths.WechatStateRootObservationErrorV1(*bound.args, **bound.kwargs)


@pytest.mark.parametrize("transition", ["unreadable", "readable", "missing"])
def test_strict_inventory_entry_status_transition_is_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transition: str,
) -> None:
    """第二遍stat失效/恢复/消失不能保持第一次partial结果而报成功。"""
    workspace, root = _owned_state_workspace(tmp_path)
    (root / "wechat-alpha").mkdir(mode=0o700)
    fs = _InventoryFilesystem()
    fs.late_entry_error, fs.mutation_root = transition, root
    if transition == "readable":
        fs.unreadable_stat.add("wechat-alpha")
    monkeypatch.setattr(state_paths, "os", fs)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="ROOT_DRIFT"):
        _observe_inventory(workspace)
    assert not fs.held


def test_strict_inventory_absence_recheck_catches_new_dayu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """第一次真实ENOENT后创建根，第二次held父观察必须拒绝absence。"""
    workspace = tmp_path.resolve()
    workspace.chmod(0o700)
    fs = _InventoryFilesystem()
    fs.absence_root = workspace / ".dayu"
    monkeypatch.setattr(state_paths, "os", fs)
    with pytest.raises(state_paths.WechatStateRootObservationErrorV1, match="ROOT_DRIFT"):
        _observe_inventory(workspace)
    assert not fs.held


def test_strict_inventory_actual_unreadable_entry_preserves_candidate(tmp_path: Path, record_property: Callable[[str, str], None]) -> None:
    """真实私有fixture去除权限；特权环境只记录可读前置，不虚报拒绝。"""
    workspace, root = _owned_state_workspace(tmp_path)
    candidate = root / "wechat-alpha"
    candidate.mkdir(mode=0o700)
    candidate.chmod(0o000)
    try:
        row, = _observe_inventory(workspace).entries
        if os.geteuid() == 0:
            record_property("permission_precondition", "PRIVILEGED_OWNER")
            assert row.disposition == "DIRECTORY"
        else:
            record_property("permission_precondition", "UNPRIVILEGED_OWNER")
            assert row.disposition == "UNREADABLE" and row.identity is None
    finally:
        candidate.chmod(0o700)
