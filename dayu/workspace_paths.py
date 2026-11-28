"""工作区内部隐藏状态路径真源。

本模块统一声明工作区下 `.dayu/` 目录的稳定布局，
供 Host、CLI、Fins、WeChat 共同复用，避免各入口各自拼接隐藏目录。
"""

from __future__ import annotations

import os
import re
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias

from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1, HostStoreQuiescenceMonotonicClockV1,
    OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
)


DAYU_INTERNAL_ROOT_RELATIVE_DIR = Path(".dayu")
HOST_STORE_RELATIVE_PATH = DAYU_INTERNAL_ROOT_RELATIVE_DIR / "host" / "dayu_host.db"
CONVERSATION_STORE_RELATIVE_DIR = DAYU_INTERNAL_ROOT_RELATIVE_DIR / "session"
INTERACTIVE_STATE_RELATIVE_DIR = DAYU_INTERNAL_ROOT_RELATIVE_DIR / "interactive"
CLI_CONVERSATION_REGISTRY_RELATIVE_DIR = DAYU_INTERNAL_ROOT_RELATIVE_DIR / "cli-conversations"
CLI_CONVERSATION_LOCKS_RELATIVE_DIR = CLI_CONVERSATION_REGISTRY_RELATIVE_DIR / "locks"
SEC_CACHE_RELATIVE_DIR = DAYU_INTERNAL_ROOT_RELATIVE_DIR / "sec_cache"
SEC_THROTTLE_RELATIVE_DIR = DAYU_INTERNAL_ROOT_RELATIVE_DIR / "sec_throttle"
DEFAULT_WECHAT_INSTANCE_LABEL = "default"
WECHAT_STATE_DIR_PREFIX = "wechat-"


def build_dayu_root_path(workspace_root: Path) -> Path:
    """构造 `.dayu` 根目录路径。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        工作区下 `.dayu` 根目录路径。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, DAYU_INTERNAL_ROOT_RELATIVE_DIR)


def build_host_store_default_path(workspace_root: Path) -> Path:
    """构造 Host SQLite 默认存储路径。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        默认 Host SQLite 数据库文件路径。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, HOST_STORE_RELATIVE_PATH)


def build_conversation_store_dir(workspace_root: Path) -> Path:
    """构造 conversation transcript 默认目录。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        Host conversation transcript 默认目录。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, CONVERSATION_STORE_RELATIVE_DIR)


def build_interactive_state_dir(workspace_root: Path) -> Path:
    """构造 interactive 本地状态默认目录。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        interactive 本地状态默认目录。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, INTERACTIVE_STATE_RELATIVE_DIR)


def build_cli_conversation_registry_dir(workspace_root: Path) -> Path:
    """构造 CLI label conversation registry 目录。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        CLI label conversation registry 目录路径。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, CLI_CONVERSATION_REGISTRY_RELATIVE_DIR)


def build_cli_conversation_label_record_path(workspace_root: Path, label: str) -> Path:
    """构造指定 label 的 CLI conversation record 文件路径。

    Args:
        workspace_root: 工作区根目录。
        label: conversation label。

    Returns:
        指定 label 对应的 record 文件路径。

    Raises:
        无。
    """

    return build_cli_conversation_registry_dir(workspace_root) / f"{label}.json"


def build_cli_conversation_label_lock_dir(workspace_root: Path, label: str) -> Path:
    """构造指定 label 的 CLI conversation 锁目录。

    Args:
        workspace_root: 工作区根目录。
        label: conversation label。

    Returns:
        指定 label 对应的锁目录路径。

    Raises:
        无。
    """

    return _build_workspace_relative_path(
        workspace_root,
        CLI_CONVERSATION_LOCKS_RELATIVE_DIR / label,
    )


def build_sec_cache_dir(workspace_root: Path) -> Path:
    """构造 SEC HTTP 缓存默认目录。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        SEC HTTP 缓存默认目录。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, SEC_CACHE_RELATIVE_DIR)


def build_sec_throttle_dir(workspace_root: Path) -> Path:
    """构造 SEC 全局限流状态默认目录。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        SEC 全局限流状态默认目录。

    Raises:
        无。
    """

    return _build_workspace_relative_path(workspace_root, SEC_THROTTLE_RELATIVE_DIR)


def build_wechat_state_dir(
    workspace_root: Path,
    *,
    label: str = DEFAULT_WECHAT_INSTANCE_LABEL,
) -> Path:
    """构造指定 WeChat 实例的状态目录。

    Args:
        workspace_root: 工作区根目录。
        label: WeChat 实例标签。

    Returns:
        WeChat 实例状态目录。

    Raises:
        无。
    """

    return _build_workspace_relative_path(
        workspace_root,
        DAYU_INTERNAL_ROOT_RELATIVE_DIR / f"{WECHAT_STATE_DIR_PREFIX}{label}",
    )


def list_wechat_state_dirs(workspace_root: Path) -> tuple[Path, ...]:
    """枚举工作区下已有的 WeChat 实例状态目录。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        按目录名排序后的 WeChat 状态目录元组。

    Raises:
        无。
    """

    dayu_root = build_dayu_root_path(workspace_root)
    if not dayu_root.is_dir():
        return ()
    state_dirs: list[Path] = []
    for candidate in sorted(dayu_root.iterdir(), key=lambda path: path.name):
        if not candidate.is_dir():
            continue
        if extract_wechat_instance_label(candidate.name) is None:
            continue
        state_dirs.append(candidate)
    return tuple(state_dirs)


def extract_wechat_instance_label(state_dir_name: str) -> str | None:
    """从 WeChat 状态目录名中提取实例标签。

    Args:
        state_dir_name: 状态目录名。

    Returns:
        实例标签；目录名不匹配时返回 `None`。

    Raises:
        无。
    """

    normalized_name = state_dir_name.strip()
    if not normalized_name.startswith(WECHAT_STATE_DIR_PREFIX):
        return None
    label = normalized_name.removeprefix(WECHAT_STATE_DIR_PREFIX)
    if not label:
        return None
    return label


def _build_workspace_relative_path(workspace_root: Path, relative_path: Path) -> Path:
    """把工作区相对路径映射为绝对路径。

    Args:
        workspace_root: 工作区根目录。
        relative_path: 相对于工作区的稳定路径。

    Returns:
        拼接后的绝对路径。

    Raises:
        无。
    """

    return workspace_root / relative_path


_StateRootDetailV1: TypeAlias = Literal[
    "INPUT_INVALID", "CANCELLED", "CONTROL_FAILED", "DEADLINE_EXCEEDED", "CLOCK_INVALID", "CLOCK_EPOCH_DRIFT",
    "ROOT_INVALID", "ROOT_UNREADABLE", "ROOT_DRIFT", "NAME_ENCODING_INVALID", "ENTRY_LIMIT", "FD_CLOSE_FAILED",
]
_StateRootDispositionV1: TypeAlias = Literal[
    "DIRECTORY", "MALFORMED_NAME", "WRONG_KIND", "WRONG_OWNER", "SYMLINK", "UNREADABLE",
]
_STATE_ROOT_DETAILS = (
    "INPUT_INVALID", "CANCELLED", "CONTROL_FAILED", "DEADLINE_EXCEEDED", "CLOCK_INVALID", "CLOCK_EPOCH_DRIFT",
    "ROOT_INVALID", "ROOT_UNREADABLE", "ROOT_DRIFT", "NAME_ENCODING_INVALID", "ENTRY_LIMIT", "FD_CLOSE_FAILED",
)
_STATE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*", re.ASCII)
_STATE_HASH = re.compile(r"[0-9a-f]{64}", re.ASCII)
_STATE_INTEGER_MAX = (1 << 63) - 1
_STATE_OWNER_MAX = (1 << 31) - 1
_STATE_ENTRY_LIMIT = 4096


class WechatStateRootObservationErrorV1(RuntimeError):
    """目录观察的有限错误；不把原始路径或异常文本作为诊断。"""

    def __init__(self, *, detail_code: _StateRootDetailV1) -> None:
        """保存只读detail；未知detail抛ValueError，返回无。"""
        if type(detail_code) is not str or detail_code not in _STATE_ROOT_DETAILS:
            raise ValueError("INVALID_STATE_ROOT_DETAIL")
        self._detail_code = detail_code
        super().__init__(detail_code)

    @property
    def detail_code(self) -> _StateRootDetailV1:
        """返回固定诊断；无参数，无异常。"""
        return self._detail_code


@dataclass(frozen=True, slots=True, kw_only=True)
class WechatStateRootIdentityV1:
    """一个实际目录项的路径与完整非atime身份观察。"""

    path: Path
    st_dev: int
    st_ino: int
    uid: int
    gid: int
    mode: int
    mtime_ns: int
    ctime_ns: int


@dataclass(frozen=True, slots=True, kw_only=True)
class WechatStateRootEntryV1:
    """每个词法wechat候选恰一行，坏候选不会被过滤。"""

    name: str
    instance_label: str | None
    disposition: _StateRootDispositionV1
    identity: WechatStateRootIdentityV1 | None


@dataclass(frozen=True, slots=True, kw_only=True)
class WechatStateRootInventoryV1:
    """前后稳定的完整workspace状态根观察，不代表进程活性。"""

    workspace: WechatStateRootIdentityV1
    dayu_root: WechatStateRootIdentityV1 | None
    entries: tuple[WechatStateRootEntryV1, ...]
    dayu_root_absent: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class _StateRootControls:
    """所有I/O共用的绝对预算与同代取消能力。"""

    deadline: int
    epoch: str
    clock: HostStoreQuiescenceMonotonicClockV1
    cancellation: HostStoreQuiescenceCancellationV1

    def checkpoint(self) -> None:
        """按cancel→epoch→now核预算；无参数/返回，失败抛观察错误。"""
        try:
            self.cancellation.raise_if_cancelled()
        except OfficialLauncherEvidenceError as error:
            detail: _StateRootDetailV1 = (
                "CANCELLED" if error.code is OfficialLauncherEvidenceErrorCodeV1.CANCELLED else "CONTROL_FAILED"
            )
            raise WechatStateRootObservationErrorV1(detail_code=detail) from error
        except Exception as error:
            raise WechatStateRootObservationErrorV1(detail_code="CONTROL_FAILED") from error
        try:
            epoch = self.clock.monotonic_epoch_identity_sha256()
        except Exception as error:
            raise WechatStateRootObservationErrorV1(detail_code="CLOCK_INVALID") from error
        if type(epoch) is not str or _STATE_HASH.fullmatch(epoch) is None:
            raise WechatStateRootObservationErrorV1(detail_code="CLOCK_INVALID")
        if epoch != self.epoch:
            raise WechatStateRootObservationErrorV1(detail_code="CLOCK_EPOCH_DRIFT")
        try:
            now = self.clock.now_monotonic_ns()
        except Exception as error:
            raise WechatStateRootObservationErrorV1(detail_code="CLOCK_INVALID") from error
        if not _state_integer(now, _STATE_INTEGER_MAX):
            raise WechatStateRootObservationErrorV1(detail_code="CLOCK_INVALID")
        if now >= self.deadline:
            raise WechatStateRootObservationErrorV1(detail_code="DEADLINE_EXCEEDED")


def _state_integer(value: int, maximum: int) -> bool:
    """核离散非bool整数；参数为值/上界，返回真假，无异常。"""
    return type(value) is int and 0 <= value <= maximum


def _state_path_components(path: Path) -> tuple[str, ...]:
    """核绝对NFC词法目录；返回原组件，非法输入抛观察错误。"""
    if not isinstance(path, Path):
        raise WechatStateRootObservationErrorV1(detail_code="INPUT_INVALID")
    raw = str(path)
    try:
        raw.encode("utf-8", errors="strict")
    except UnicodeError:
        raise WechatStateRootObservationErrorV1(detail_code="INPUT_INVALID") from None
    if (
        not raw.startswith("/") or unicodedata.normalize("NFC", raw) != raw or "\\" in raw
        or any(ord(char) < 32 or ord(char) == 127 for char in raw)
        or (raw != "/" and any(part in ("", ".", "..") for part in raw[1:].split("/")))
    ):
        raise WechatStateRootObservationErrorV1(detail_code="INPUT_INVALID")
    return () if raw == "/" else tuple(raw[1:].split("/"))


def _state_fingerprint(info: os.stat_result) -> tuple[int, ...]:
    """取不受读访问atime影响的身份；返回元组，坏metadata抛错。"""
    if (
        not all(_state_integer(value, _STATE_INTEGER_MAX) for value in (
            info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns,
        ))
        or not _state_integer(info.st_uid, _STATE_OWNER_MAX) or not _state_integer(info.st_gid, _STATE_OWNER_MAX)
        or not _state_integer(stat.S_IMODE(info.st_mode), 0o7777)
    ):
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_INVALID")
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_mtime_ns, info.st_ctime_ns)


def _state_identity(path: Path, info: os.stat_result) -> WechatStateRootIdentityV1:
    """将实际stat投影为只读DTO；坏整数抛观察错误。"""
    _state_fingerprint(info)
    return WechatStateRootIdentityV1(
        path=path, st_dev=info.st_dev, st_ino=info.st_ino, uid=info.st_uid, gid=info.st_gid,
        mode=stat.S_IMODE(info.st_mode), mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns,
    )


def _state_lstat(parent_fd: int, name: str, controls: _StateRootControls) -> os.stat_result:
    """相对held父FD不跟随观察；返回stat，OS/控制错误原样交owner处理。"""
    controls.checkpoint()
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    finally:
        controls.checkpoint()


def _state_fstat(fd: int, controls: _StateRootControls) -> os.stat_result:
    """核heldFD；返回stat，OS/控制错误原样交owner处理。"""
    controls.checkpoint()
    try:
        return os.fstat(fd)
    finally:
        controls.checkpoint()


def _state_open_directory(
    name: str, parent_fd: int | None, controls: _StateRootControls, held_fds: list[int],
) -> int:
    """打开nofollow目录并立即登记关闭；返回FD，失败抛OS/观察错误。"""
    controls.checkpoint()
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
        held_fds.append(fd)
        return fd
    finally:
        controls.checkpoint()


def _state_names(fd: int, controls: _StateRootControls) -> tuple[str, ...]:
    """完整枚举原始UTF8名字；无归一化/过滤，坏编码/重复明确抛错。"""
    controls.checkpoint()
    try:
        names = os.listdir(fd)
    finally:
        controls.checkpoint()
    for name in names:
        try:
            name.encode("utf-8", errors="strict")
        except UnicodeError:
            raise WechatStateRootObservationErrorV1(detail_code="NAME_ENCODING_INVALID") from None
        if unicodedata.normalize("NFC", name) != name:
            raise WechatStateRootObservationErrorV1(detail_code="NAME_ENCODING_INVALID")
    if len(names) != len(set(names)):
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")
    return tuple(sorted(names, key=lambda name: name.encode("utf-8")))


def _state_check_root(info: os.stat_result, uid: int, gid: int) -> None:
    """核workspace/状态根为所属私有可读目录；错误抛ROOT_INVALID。"""
    _state_fingerprint(info)
    if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (uid, gid) or info.st_mode & 0o022:
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_INVALID")


def _state_check_equal(before: os.stat_result, after: os.stat_result) -> None:
    """核前后完整身份；参数为stat，无返回，变化抛ROOT_DRIFT。"""
    if _state_fingerprint(before) != _state_fingerprint(after):
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")


def _state_check_ancestor(before: os.stat_result, after: os.stat_result) -> None:
    """核祖先slot身份与权限；忽略无关子项活动的时间，不忽略workspace/root时间。"""
    if _state_fingerprint(before)[:5] != _state_fingerprint(after)[:5]:
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")


def _state_candidate(
    parent_fd: int, root_path: Path, name: str, info: os.stat_result, uid: int, gid: int,
    controls: _StateRootControls, held_fds: list[int],
) -> tuple[WechatStateRootEntryV1, int | None]:
    """为一个词法候选生成完整row；返回row/可选heldFD，漂移抛错。"""
    label = name[len(WECHAT_STATE_DIR_PREFIX):]
    parsed_label = label if _STATE_LABEL.fullmatch(label) else None
    identity = _state_identity(root_path / name, info)
    disposition: _StateRootDispositionV1
    fd: int | None = None
    if stat.S_ISLNK(info.st_mode):
        disposition = "SYMLINK"
    elif not stat.S_ISDIR(info.st_mode):
        disposition = "WRONG_KIND"
    elif (info.st_uid, info.st_gid) != (uid, gid):
        disposition = "WRONG_OWNER"
    elif parsed_label is None:
        disposition = "MALFORMED_NAME"
    else:
        try:
            fd = _state_open_directory(name, parent_fd, controls, held_fds)
            _state_check_equal(info, _state_fstat(fd, controls))
        except OSError:
            disposition, identity = "UNREADABLE", None
        else:
            disposition = "DIRECTORY"
    return WechatStateRootEntryV1(
        name=name, instance_label=parsed_label, disposition=disposition, identity=identity,
    ), fd


def _state_scan_entries(
    root_fd: int, root_path: Path, uid: int, gid: int, controls: _StateRootControls, held_fds: list[int],
) -> tuple[WechatStateRootEntryV1, ...]:
    """两遍完整词法枚举并核每个候选；返回稳定rows，任何漂移抛错。"""
    names = _state_names(root_fd, controls)
    candidates = tuple(name for name in names if name.startswith(WECHAT_STATE_DIR_PREFIX))
    if len(candidates) > _STATE_ENTRY_LIMIT:
        raise WechatStateRootObservationErrorV1(detail_code="ENTRY_LIMIT")
    observations: list[tuple[str, os.stat_result | None, int | None]] = []
    entries: list[WechatStateRootEntryV1] = []
    slots: set[tuple[int, int]] = set()
    for name in candidates:
        try:
            info = _state_lstat(root_fd, name, controls)
        except FileNotFoundError as error:
            raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT") from error
        except OSError:
            label = name[len(WECHAT_STATE_DIR_PREFIX):]
            entries.append(WechatStateRootEntryV1(
                name=name, instance_label=label if _STATE_LABEL.fullmatch(label) else None,
                disposition="UNREADABLE", identity=None,
            ))
            observations.append((name, None, None))
            continue
        slot = (info.st_dev, info.st_ino)
        if slot in slots:
            raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")
        slots.add(slot)
        entry, fd = _state_candidate(root_fd, root_path, name, info, uid, gid, controls, held_fds)
        entries.append(entry)
        observations.append((name, info, fd))
    if _state_names(root_fd, controls) != names:
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")
    for name, before, fd in observations:
        try:
            after = _state_lstat(root_fd, name, controls)
        except FileNotFoundError as error:
            raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT") from error
        except OSError as error:
            if before is not None:
                raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT") from error
            continue
        if before is None:
            raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")
        _state_check_equal(before, after)
        if fd is not None:
            _state_check_equal(before, _state_fstat(fd, controls))
    return tuple(entries)


def _state_observe_workspace(
    workspace: Path, components: tuple[str, ...], uid: int, gid: int,
    controls: _StateRootControls, held_fds: list[int],
) -> WechatStateRootInventoryV1:
    """在held路径链完成一次观察；返回完整inventory，非法/漂移抛错。"""
    fd = _state_open_directory("/", None, controls, held_fds)
    root_before = _state_fstat(fd, controls)
    bindings: list[tuple[int, str, os.stat_result, int]] = []
    for component in components:
        info = _state_lstat(fd, component, controls)
        child = _state_open_directory(component, fd, controls, held_fds)
        _state_check_ancestor(info, _state_fstat(child, controls))
        bindings.append((fd, component, info, child))
        fd = child
    workspace_before = _state_fstat(fd, controls)
    _state_check_root(workspace_before, uid, gid)
    workspace_identity = _state_identity(workspace, workspace_before)
    try:
        dayu_before = _state_lstat(fd, ".dayu", controls)
    except FileNotFoundError:
        dayu_before = None
    if dayu_before is None:
        try:
            _state_lstat(fd, ".dayu", controls)
        except FileNotFoundError:
            result = WechatStateRootInventoryV1(
                workspace=workspace_identity, dayu_root=None, entries=(), dayu_root_absent=True,
            )
        else:
            raise WechatStateRootObservationErrorV1(detail_code="ROOT_DRIFT")
    else:
        _state_check_root(dayu_before, uid, gid)
        dayu_fd = _state_open_directory(".dayu", fd, controls, held_fds)
        _state_check_equal(dayu_before, _state_fstat(dayu_fd, controls))
        entries = _state_scan_entries(dayu_fd, workspace / ".dayu", uid, gid, controls, held_fds)
        _state_check_equal(dayu_before, _state_fstat(dayu_fd, controls))
        _state_check_equal(dayu_before, _state_lstat(fd, ".dayu", controls))
        result = WechatStateRootInventoryV1(
            workspace=workspace_identity, dayu_root=_state_identity(workspace / ".dayu", dayu_before),
            entries=entries, dayu_root_absent=False,
        )
    _state_check_equal(workspace_before, _state_fstat(fd, controls))
    for parent, name, before, child_fd in reversed(bindings):
        _state_check_ancestor(before, _state_lstat(parent, name, controls))
        _state_check_ancestor(before, _state_fstat(child_fd, controls))
    _state_check_ancestor(root_before, _state_fstat(held_fds[0], controls))
    return result


def _state_close_fds(held_fds: list[int]) -> None:
    """无条件尝试关闭所有heldFD；close失败优先抛固定错误，不吞成功。"""
    failure: OSError | None = None
    for fd in reversed(held_fds):
        try:
            os.close(fd)
        except OSError as error:
            failure = error
    if failure is not None:
        raise WechatStateRootObservationErrorV1(detail_code="FD_CLOSE_FAILED") from failure


def enumerate_wechat_state_root_evidence_v1(
    *, workspace_root: Path, expected_uid: int, expected_gid: int,
    deadline_monotonic_ns: int, expected_monotonic_epoch_identity_sha256: str,
    monotonic_clock: HostStoreQuiescenceMonotonicClockV1, cancellation: HostStoreQuiescenceCancellationV1,
) -> WechatStateRootInventoryV1:
    """只读观察完整词法状态根，坏候选保留，根不完整时fail closed。

    Args:
        workspace_root: 明确给出的绝对NFC workspace。
        expected_uid: 预期workspace拥有者。
        expected_gid: 预期workspace组。
        deadline_monotonic_ns: 所有I/O共用的排他绝对期限。
        expected_monotonic_epoch_identity_sha256: 已绑定的单调时钟代。
        monotonic_clock: 中立clock能力。
        cancellation: 中立取消能力。
    Returns:
        完整稳定的root及每个词法候选，包括坏候选。
    Raises:
        WechatStateRootObservationErrorV1: 控制/根/完整性/关闭失败，绝非空成功。
    """
    components = _state_path_components(workspace_root)
    if (
        not _state_integer(expected_uid, _STATE_OWNER_MAX) or not _state_integer(expected_gid, _STATE_OWNER_MAX)
        or not _state_integer(deadline_monotonic_ns, _STATE_INTEGER_MAX)
        or type(expected_monotonic_epoch_identity_sha256) is not str
        or _STATE_HASH.fullmatch(expected_monotonic_epoch_identity_sha256) is None
    ):
        raise WechatStateRootObservationErrorV1(detail_code="INPUT_INVALID")
    controls = _StateRootControls(
        deadline=deadline_monotonic_ns, epoch=expected_monotonic_epoch_identity_sha256,
        clock=monotonic_clock, cancellation=cancellation,
    )
    held_fds: list[int] = []
    controls.checkpoint()
    try:
        result = _state_observe_workspace(workspace_root, components, expected_uid, expected_gid, controls, held_fds)
    except OSError as error:
        raise WechatStateRootObservationErrorV1(detail_code="ROOT_UNREADABLE") from error
    finally:
        # 清理不受已过期/取消checkpoint阻拦；否则错误路径会泄漏heldFD。
        _state_close_fds(held_fds)
    controls.checkpoint()
    return result


__all__ = [
    "WechatStateRootIdentityV1",
    "WechatStateRootEntryV1",
    "WechatStateRootInventoryV1",
    "WechatStateRootObservationErrorV1",
    "enumerate_wechat_state_root_evidence_v1",
    "DAYU_INTERNAL_ROOT_RELATIVE_DIR",
    "HOST_STORE_RELATIVE_PATH",
    "CONVERSATION_STORE_RELATIVE_DIR",
    "INTERACTIVE_STATE_RELATIVE_DIR",
    "CLI_CONVERSATION_REGISTRY_RELATIVE_DIR",
    "CLI_CONVERSATION_LOCKS_RELATIVE_DIR",
    "SEC_CACHE_RELATIVE_DIR",
    "SEC_THROTTLE_RELATIVE_DIR",
    "DEFAULT_WECHAT_INSTANCE_LABEL",
    "WECHAT_STATE_DIR_PREFIX",
    "build_dayu_root_path",
    "build_host_store_default_path",
    "build_conversation_store_dir",
    "build_interactive_state_dir",
    "build_cli_conversation_registry_dir",
    "build_cli_conversation_label_record_path",
    "build_cli_conversation_label_lock_dir",
    "build_sec_cache_dir",
    "build_sec_throttle_dir",
    "build_wechat_state_dir",
    "extract_wechat_instance_label",
    "list_wechat_state_dirs",
]
