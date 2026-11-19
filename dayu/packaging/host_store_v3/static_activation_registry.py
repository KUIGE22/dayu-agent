"""Host V3 正式静态叶的字节身份及激活前像。"""

import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
from unicodedata import normalize

_SCHEMA_VERSION = 1
_ARTIFACT_VERSION = 1
_BYTES32 = 32
_UINT64_MAX = (1 << 64) - 1
_FILE_CHUNK = 65_536
_LEAF_PREIMAGE_DOMAIN = b"DAYU_HOST_STORE_STATIC_DEPLOYMENT_LEAF_PREIMAGE_V1\0"
_LEAF_DOMAIN = b"DAYU_HOST_STORE_STATIC_DEPLOYMENT_LEAF_V1\0"
_DEPLOYMENT_DOMAIN = b"DAYU_HOST_STORE_STATIC_DEPLOYMENT_REGISTRY_V1\0"
_ACTIVATION_DOMAIN = b"DAYU_HOST_STORE_STATIC_ACTIVATION_REGISTRY_V1\0"

# 唯一静态顺序来自设计。receipt、归档及运行时 join 在该集合下游。
STATIC_DEPLOYMENT_LEAF_SPECS_V1: tuple[tuple[str, str], ...] = (
    ("STATIC_SCHEMA", "dayu/host/host_store_schema.py"),
    ("STATIC_SCHEMA_FENCE", "dayu/host/host_store_schema_fence.py"),
    ("STATIC_OPERATION_CONTRACTS", "dayu/host/host_store_v3_operation_contracts.py"),
    ("STATIC_ACTIVATION_REGISTRY", "dayu/packaging/host_store_v3/static_activation_registry.py"),
    ("STATIC_HANDLER_BODIES", "dayu/packaging/host_store_v3/runtime_broker_handlers.py"),
    ("CUTOVER_RUNTIME_BROKER", "dayu/packaging/host_store_v3/runtime_broker.py"),
    ("CUTOVER_ADMIN_CLIENT", "dayu/cli/workspace_migrations/host_store_v3_cutover_client.py"),
    ("USER_SERVICE_INSTALLER", "dayu/packaging/host_store_v3/install_supervisor.py"),
    ("MACOS_RUNTIME_UNIT", "dayu/packaging/host_store_v3/assets/macos/com.dayu.host-store-v3-runtime-broker.plist"),
    ("LINUX_RUNTIME_UNIT", "dayu/packaging/host_store_v3/assets/linux/dayu-host-store-v3-runtime-broker.service"),
)
_LEAF_COUNT = len(STATIC_DEPLOYMENT_LEAF_SPECS_V1)


class HostStoreStaticDeploymentRegistryError(ValueError):
    """静态部署路径、字节或预先冻结的完整身份不符合合同。"""

    def __init__(self) -> None:
        """返回不含本机路径或原文件内容的固定诊断。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_STATIC_DEPLOYMENT_REGISTRY_INVALID")


class HostStoreStaticActivationRegistryError(ValueError):
    """激活前像缺少合法的三个摘要或转换位图。"""

    def __init__(self) -> None:
        """返回激活前像结构的固定诊断。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_ACTIVATION_TRUTH_INVALID")


def _is_sha256(value: bytes) -> bool:
    """核对原生 bstr32 类型。

    Args:
        value: 传入的 SHA-256 二进制值。
    Returns:
        值为精确 bytes32 时为真。
    Raises:
        无。
    """
    return type(value) is bytes and len(value) == _BYTES32


def _head(major: int, value: int) -> bytes:
    """生成静态记录所需的最短 CBOR 头。

    Args:
        major: 已知的 unsigned、bytes、text、array 或 map 主类。
        value: 该主类的标量或长度。
    Returns:
        确定性 CBOR 头。
    Raises:
        OverflowError: 内部出现大于 uint64 的长度。
    """
    prefix = major << 5
    if value < 24:
        return bytes((prefix | value,))
    for info, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if value < 1 << (width * 8):
            return bytes((prefix | info,)) + value.to_bytes(width, "big")
    raise OverflowError


def _text(value: str) -> bytes:
    """编码静态 ABI 的已验证文字。

    Args:
        value: 常量规格中的规范文本。
    Returns:
        确定性 CBOR tstr。
    Raises:
        UnicodeError: 内部常量含无法编码的文本。
    """
    raw = value.encode("utf-8")
    return _head(3, len(raw)) + raw


def _digest_bytes(value: bytes) -> bytes:
    """编码已经验证宽度的 SHA-256。

    Args:
        value: 精确的 32 个值字节。
    Returns:
        CBOR bstr32。
    Raises:
        无。
    """
    return b"\x58\x20" + value


def _domain_sha256(domain: bytes, raw: bytes) -> bytes:
    """按原域和定宽大端长度计算摘要。

    Args:
        domain: 带尾部 NUL 的冻结域。
        raw: 原规范前像。
    Returns:
        32 字节 SHA-256。
    Raises:
        OverflowError: 大小不适用 u64。
    """
    return sha256(domain + len(raw).to_bytes(8, "big") + raw).digest()


def _leaf_spec(ordinal: int) -> tuple[str, str]:
    """从闭合目录取 ordinal 对应的叶种类和相对路径。

    Args:
        ordinal: 定义的1..10 序号。
    Returns:
        规范 kind 和 canonical path。
    Raises:
        HostStoreStaticDeploymentRegistryError: 未定义序号或类型。
    """
    if type(ordinal) is not int or not 1 <= ordinal <= _LEAF_COUNT:
        raise HostStoreStaticDeploymentRegistryError()
    return STATIC_DEPLOYMENT_LEAF_SPECS_V1[ordinal - 1]


@dataclass(frozen=True, slots=True)
class StaticDeploymentLeafV1:
    """一个完整静态叶的固定规格与两类公开摘要。"""

    ordinal: int
    leaf_kind: str
    canonical_path: str
    artifact_version: int
    preimage_sha256: bytes
    leaf_sha256: bytes

    def __post_init__(self) -> None:
        """严格限定叶的唯一规格和摘要宽度。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreStaticDeploymentRegistryError: 规格或 digest 失配。
        """
        if (
            type(self.leaf_kind) is not str or type(self.canonical_path) is not str
            or (self.leaf_kind, self.canonical_path) != _leaf_spec(self.ordinal)
            or type(self.artifact_version) is not int or self.artifact_version != _ARTIFACT_VERSION
            or not _is_sha256(self.preimage_sha256) or not _is_sha256(self.leaf_sha256)
        ):
            raise HostStoreStaticDeploymentRegistryError()

    @property
    def canonical_bytes(self) -> bytes:
        """序列化精确的整数键0..5。

        Args:
            无。
        Returns:
            单叶的确定性 CBOR map。
        Raises:
            无。
        """
        return (
            b"\xa6\x00" + _head(0, self.ordinal) + b"\x01" + _text(self.leaf_kind)
            + b"\x02" + _text(self.canonical_path) + b"\x03" + _head(0, self.artifact_version)
            + b"\x04" + _digest_bytes(self.preimage_sha256) + b"\x05" + _digest_bytes(self.leaf_sha256)
        )


@dataclass(frozen=True, slots=True)
class StaticDeploymentRegistryV1:
    """以原序号保存完整十个静态叶的纯字节值。"""

    leaves: tuple[StaticDeploymentLeafV1, ...]

    def __post_init__(self) -> None:
        """核对完整顺序、类型、重复、缺失和额外叶。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreStaticDeploymentRegistryError: 十叶集合或顺序不一致。
        """
        if type(self.leaves) is not tuple or len(self.leaves) != _LEAF_COUNT or any(
            type(leaf) is not StaticDeploymentLeafV1 or leaf.ordinal != ordinal
            for ordinal, leaf in enumerate(self.leaves, 1)
        ):
            raise HostStoreStaticDeploymentRegistryError()

    @property
    def canonical_bytes(self) -> bytes:
        """序列化固定键0/1/2和十叶有序 array。

        Args:
            无。
        Returns:
            完整 deployment registry CBOR。
        Raises:
            无。
        """
        return (
            b"\xa3\x00" + _head(0, _SCHEMA_VERSION) + b"\x01" + _head(0, _LEAF_COUNT)
            + b"\x02" + _head(4, _LEAF_COUNT) + b"".join(leaf.canonical_bytes for leaf in self.leaves)
        )

    @property
    def deployment_sha256(self) -> bytes:
        """计算完整静态部署摘要。

        Args:
            无。
        Returns:
            原域隔离的 32 字节身份。
        Raises:
            无。
        """
        return _domain_sha256(_DEPLOYMENT_DOMAIN, self.canonical_bytes)


@dataclass(frozen=True, slots=True)
class StaticActivationRegistryV1:
    """三份既有静态摘要与转换位图组成的纯激活前像。"""

    static_schema_identity_sha256: bytes
    static_handler_identity_sha256: bytes
    static_deployment_identity_sha256: bytes
    post_transform_bitmap: int

    def __post_init__(self) -> None:
        """验证精确类型、三份摘要和唯一四种位图。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreStaticActivationRegistryError: 任一静态值不合法。
        """
        if (
            not _is_sha256(self.static_schema_identity_sha256)
            or not _is_sha256(self.static_handler_identity_sha256)
            or not _is_sha256(self.static_deployment_identity_sha256)
            or type(self.post_transform_bitmap) is not int or not 0 <= self.post_transform_bitmap <= 3
        ):
            raise HostStoreStaticActivationRegistryError()

    @property
    def canonical_bytes(self) -> bytes:
        """序列化固定五键的激活 map。

        Args:
            无。
        Returns:
            确定性激活前像字节。
        Raises:
            无。
        """
        return (
            b"\xa5\x00" + _head(0, _SCHEMA_VERSION)
            + b"\x01" + _digest_bytes(self.static_schema_identity_sha256)
            + b"\x02" + _digest_bytes(self.static_handler_identity_sha256)
            + b"\x03" + _digest_bytes(self.static_deployment_identity_sha256)
            + b"\x04" + _head(0, self.post_transform_bitmap)
        )

    @property
    def manifest_sha256(self) -> bytes:
        """计算静态激活前像的摘要。

        Args:
            无。
        Returns:
            32 字节 M 计算结果。
        Raises:
            无。
        """
        return _domain_sha256(_ACTIVATION_DOMAIN, self.canonical_bytes)


def _leaf_prefix(ordinal: int, length: int) -> bytes:
    """冻结原叶前像中位于完整文件之前的字段。

    Args:
        ordinal: 已知静态叶序号。
        length: 预计读取的文件字节数。
    Returns:
        域、规格和文件 u64 字节长度。
    Raises:
        HostStoreStaticDeploymentRegistryError: 序号或长度不合法。
    """
    kind, path = (value.encode("utf-8") for value in _leaf_spec(ordinal))
    if not 0 <= length <= _UINT64_MAX:
        raise HostStoreStaticDeploymentRegistryError()
    prefix = (
        _LEAF_PREIMAGE_DOMAIN + ordinal.to_bytes(4, "big")
        + len(kind).to_bytes(4, "big") + kind + len(path).to_bytes(4, "big") + path
        + _ARTIFACT_VERSION.to_bytes(4, "big") + length.to_bytes(8, "big")
    )
    if length + len(prefix) > _UINT64_MAX:
        raise HostStoreStaticDeploymentRegistryError()
    return prefix


def measure_static_deployment_leaf_v1(ordinal: int, file_bytes: bytes) -> StaticDeploymentLeafV1:
    """从精确的源文件字节计算一个已定义静态叶。

    Args:
        ordinal: 冻结的1..10 序号。
        file_bytes: 原样文件 bytes，包括原换行。
    Returns:
        足以生成 registry map 的不可变值。
    Raises:
        HostStoreStaticDeploymentRegistryError: 非法序号、类型或长度。
    """
    if type(file_bytes) is not bytes:
        raise HostStoreStaticDeploymentRegistryError()
    preimage = _leaf_prefix(ordinal, len(file_bytes)) + file_bytes
    kind, path = _leaf_spec(ordinal)
    return StaticDeploymentLeafV1(
        ordinal, kind, path, _ARTIFACT_VERSION, sha256(preimage).digest(), _domain_sha256(_LEAF_DOMAIN, preimage),
    )


def _normal_root_components(path: str) -> tuple[str, ...]:
    """核对固定绝对根的文本词法，保留所有待验证分量。

    Args:
        path: 受信安装证明绑定的绝对根路径。
    Returns:
        从根目录开始的 canonical names。
    Raises:
        HostStoreStaticDeploymentRegistryError: 非规范、不可编码或别名路径。
    """
    if type(path) is not str or not path.startswith("/") or normalize("NFC", path) != path:
        raise HostStoreStaticDeploymentRegistryError()
    components = tuple(path[1:].split("/")) if path != "/" else ()
    if any(name in ("", ".", "..") or "\0" in name for name in components):
        raise HostStoreStaticDeploymentRegistryError()
    try:
        path.encode("utf-8")
    except UnicodeError:
        raise HostStoreStaticDeploymentRegistryError() from None
    return components


@dataclass(frozen=True, slots=True)
class StaticDeploymentRootV1:
    """由受信安装证据固定的绝对根和目录元数据。"""

    canonical_root: str
    device: int
    inode: int
    uid: int
    gid: int
    mode: int

    def __post_init__(self) -> None:
        """验证期望目录身份表示。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreStaticDeploymentRegistryError: 根描述不合法。
        """
        _normal_root_components(self.canonical_root)
        if any(type(value) is not int or value < 0 for value in (
            self.device, self.inode, self.uid, self.gid, self.mode,
        )) or self.inode == 0 or self.mode > 0xFFFF or not stat.S_ISDIR(self.mode):
            raise HostStoreStaticDeploymentRegistryError()


@dataclass(frozen=True, slots=True)
class _BoundEntry:
    """一个已持有 FD 与父目录项指向的同一 inode。"""

    parent_fd: int
    name: str
    fd: int
    observed: os.stat_result
    pin_generation: bool


def _directory_id(info: os.stat_result) -> tuple[int, int, int, int, int]:
    """提取目录路径定位与权限身份。

    Args:
        info: 同一文件系统观察返回的 stat 结构。
    Returns:
        设备、inode、uid、gid、完整 mode。
    Raises:
        无。
    """
    return info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode


def _same_entry(left: os.stat_result, right: os.stat_result, *, pin_generation: bool) -> bool:
    """比较目录绑定或普通文件的可测版本。

    Args:
        left: 已冻结的前像或路径状态。
        right: 新读取的文件状态。
        pin_generation: 安装根及其内的路径比较可测代际，外部祖先只比较绑定。
    Returns:
        必须保持的整组身份相同。
    Raises:
        无。
    """
    if _directory_id(left) != _directory_id(right):
        return False
    if not pin_generation:
        return True
    if stat.S_ISDIR(left.st_mode):
        return left.st_ctime_ns == right.st_ctime_ns
    return (left.st_nlink, left.st_size, left.st_mtime_ns, left.st_ctime_ns) == (
        right.st_nlink, right.st_size, right.st_mtime_ns, right.st_ctime_ns,
    )


def _verify_entry(entry: _BoundEntry) -> None:
    """重新核对 FD 及原无跟随路径仍指向同一条已冻结的记录。

    Args:
        entry: 持有期间的目录或文件观察。
    Returns:
        无。
    Raises:
        HostStoreStaticDeploymentRegistryError: inode、元数据或路径替换。
        OSError: 原路径已失效或读回失败。
    """
    after = os.fstat(entry.fd)
    if entry.name not in os.listdir(entry.parent_fd):
        raise HostStoreStaticDeploymentRegistryError()
    named = os.stat(entry.name, dir_fd=entry.parent_fd, follow_symlinks=False)
    if not _same_entry(entry.observed, after, pin_generation=entry.pin_generation) or not _same_entry(
        entry.observed, named, pin_generation=entry.pin_generation,
    ):
        raise HostStoreStaticDeploymentRegistryError()


def _open_bound(
    stack: ExitStack, parent_fd: int, name: str, *, directory: bool, pin_generation: bool,
) -> _BoundEntry:
    """在持有的父 FD 下验证并打开唯一一条规范目录项。

    Args:
        stack: 关闭本组实际资源的唯一生命周期。
        parent_fd: 已验证目录 FD。
        name: 单个不可跟随的已知相对分量。
        directory: True 要求目录，False 要求普通叶文件。
        pin_generation: 是否包含安装内可测的变更时间。
    Returns:
        已持有并验证的目录项和 FD。
    Raises:
        HostStoreStaticDeploymentRegistryError: 类型、硬链接、FD 或绑定失配。
        OSError: 实际打开或复核失败。
    """
    # 文件系统在大小写不敏感时可打开别名。目录项的实际拼写才是输入。
    if name not in os.listdir(parent_fd):
        raise HostStoreStaticDeploymentRegistryError()
    observed = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if directory:
        if not stat.S_ISDIR(observed.st_mode):
            raise HostStoreStaticDeploymentRegistryError()
    elif not stat.S_ISREG(observed.st_mode) or observed.st_nlink != 1:
        raise HostStoreStaticDeploymentRegistryError()
    options = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | (os.O_DIRECTORY if directory else os.O_NONBLOCK)
    fd = os.open(name, options, dir_fd=parent_fd)
    stack.callback(os.close, fd)
    if os.get_inheritable(fd):
        raise HostStoreStaticDeploymentRegistryError()
    entry = _BoundEntry(parent_fd, name, fd, observed, pin_generation)
    _verify_entry(entry)
    return entry


def _walk(
    stack: ExitStack, parent_fd: int, names: tuple[str, ...], entries: list[_BoundEntry], *, inside_root: bool,
) -> int:
    """从持有的父路径逐分量绑定目录，并将所有观察留到整组复核。

    Args:
        stack: 所有实际 FD 的生命周期。
        parent_fd: 初始父 FD。
        names: 仅由规范根或冻结叶给出的有限分量。
        entries: 最后复核的完整记录。
        inside_root: True 时路径全在安装内；False 时仅末项为安装根。
    Returns:
        最末一级父目录 FD。
    Raises:
        HostStoreStaticDeploymentRegistryError: 目录分量非法或发生漂移。
        OSError: 目录读回失败。
    """
    for index, name in enumerate(names, 1):
        entry = _open_bound(stack, parent_fd, name, directory=True, pin_generation=inside_root or index == len(names))
        entries.append(entry)
        parent_fd = entry.fd
    return parent_fd


def _measure_bound_leaf(entry: _BoundEntry, ordinal: int) -> StaticDeploymentLeafV1:
    """从同一已绑定 FD 测量文件，并精确确认长度与 EOF。

    Args:
        entry: 已打开的常规静态叶。
        ordinal: 该叶在固定全集中的序号。
    Returns:
        该文件实测的规范静态叶。
    Raises:
        HostStoreStaticDeploymentRegistryError: 文件截断、增长或身份漂移。
        OSError: 实际读失败。
    """
    remaining = entry.observed.st_size
    prefix = _leaf_prefix(ordinal, remaining)
    preimage = sha256(prefix)
    leaf = sha256(_LEAF_DOMAIN + (len(prefix) + remaining).to_bytes(8, "big") + prefix)
    while remaining:
        chunk = os.read(entry.fd, min(remaining, _FILE_CHUNK))
        if not chunk:
            raise HostStoreStaticDeploymentRegistryError()
        preimage.update(chunk)
        leaf.update(chunk)
        remaining -= len(chunk)
    if os.read(entry.fd, 1):
        raise HostStoreStaticDeploymentRegistryError()
    _verify_entry(entry)
    kind, path = _leaf_spec(ordinal)
    return StaticDeploymentLeafV1(ordinal, kind, path, _ARTIFACT_VERSION, preimage.digest(), leaf.digest())


def measure_installed_static_deployment_registry_v1(
    root: StaticDeploymentRootV1, *, expected_deployment_sha256: bytes,
) -> StaticDeploymentRegistryV1:
    """逐个读取并核对已独立冻结的完整十叶安装树。

    Args:
        root: 受信安装证据绑定的绝对根及其目录身份。
        expected_deployment_sha256: 同一外部发行证明先行冻结的完整十叶摘要。
    Returns:
        所有目录项、FD 和完整摘要复验通过后的静态 registry。
    Raises:
        HostStoreStaticDeploymentRegistryError: 路径、内容、环境或冻结的摘要不符。
    """
    if type(root) is not StaticDeploymentRootV1 or not _is_sha256(expected_deployment_sha256):
        raise HostStoreStaticDeploymentRegistryError()
    expected_root = (root.device, root.inode, root.uid, root.gid, root.mode)
    names = _normal_root_components(root.canonical_root)
    try:
        with ExitStack() as stack:
            slash_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            stack.callback(os.close, slash_fd)
            if os.get_inheritable(slash_fd):
                raise HostStoreStaticDeploymentRegistryError()
            root_entries: list[_BoundEntry] = []
            root_fd = _walk(stack, slash_fd, names, root_entries, inside_root=False)
            root_before = os.fstat(root_fd)
            if _directory_id(root_before) != expected_root:
                raise HostStoreStaticDeploymentRegistryError()
            leaves: list[StaticDeploymentLeafV1] = []
            leaf_entries: list[_BoundEntry] = []
            relative_entries: list[_BoundEntry] = []
            for ordinal, (_, path) in enumerate(STATIC_DEPLOYMENT_LEAF_SPECS_V1, 1):
                parts = tuple(path.split("/"))
                parent_fd = _walk(stack, root_fd, parts[:-1], relative_entries, inside_root=True)
                entry = _open_bound(stack, parent_fd, parts[-1], directory=False, pin_generation=True)
                leaf_entries.append(entry)
                leaves.append(_measure_bound_leaf(entry, ordinal))
            registry = StaticDeploymentRegistryV1(tuple(leaves))
            if registry.deployment_sha256 != expected_deployment_sha256:
                raise HostStoreStaticDeploymentRegistryError()
            # 细粒度叶复核在前。摘要和最后叶之后才确认原根及祖先的位置。
            for entry in leaf_entries:
                _verify_entry(entry)
            for entry in reversed(relative_entries):
                _verify_entry(entry)
            if not _same_entry(root_before, os.fstat(root_fd), pin_generation=True):
                raise HostStoreStaticDeploymentRegistryError()
            for entry in reversed(root_entries):
                _verify_entry(entry)
            return registry
    except OSError:
        raise HostStoreStaticDeploymentRegistryError() from None
