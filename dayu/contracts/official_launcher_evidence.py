"""官方启动器的中立进程与文件描述符证据及规范快照合同。"""

from __future__ import annotations

import hashlib
import re
import struct
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol, TypeVar, final, runtime_checkable

from dayu.contracts.agent_canonical_json import (
    CanonicalArray,
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
    encode_canonical_json,
    parse_canonical_json,
    require_bounded_integer,
    require_record_keys,
)

__all__ = (
    "OfficialLauncherClassV1", "OfficialLauncherObservedStateV1", "OfficialLauncherObservationKindV1",
    "OfficialLauncherFdRoleV1", "OfficialLauncherEvidenceErrorCodeV1", "OfficialLauncherObservationRowV1",
    "OfficialLauncherRegistryMemberV1", "OfficialLauncherRegistrySnapshotV1",
    "OfficialLauncherRegistrySnapshotProviderV1", "HostStoreQuiescenceMonotonicClockV1",
    "HostStoreQuiescenceCancellationV1", "OfficialLauncherEvidenceError",
    "build_official_launcher_registry_snapshot_v1", "encode_official_launcher_registry_snapshot_v1",
    "decode_official_launcher_registry_snapshot_v1",
)

_SCHEMA = "OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1"
_INT64_MAX = (1 << 63) - 1
_PID_MAX = (1 << 31) - 1
_FD_MAX = (1 << 20) - 1
_EVIDENCE_MAX = (1 << 16) - 1
_MEMBER_MAX = 4096
_INSTANCE_BYTES_MAX = 1024
_HEX64 = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_U32 = struct.Struct(">I")
_PROCESS_DOMAIN = b"DAYU_OFFICIAL_LAUNCHER_PROCESS_ROOT_V1"
_EVIDENCE_DOMAIN = b"DAYU_OFFICIAL_LAUNCHER_EVIDENCE_ROOT_V1"
_MEMBER_DOMAIN = b"DAYU_OFFICIAL_LAUNCHER_MEMBER_ROOT_V1"
_OBSERVATION_KEYS = ("fd", "fd_role", "kind", "launcher_id", "pid", "process_start_identity_sha256", "st_dev", "st_ino")
_MEMBER_KEYS = (
    "evidence_count", "evidence_root_sha256", "instance_id", "launcher_class", "launcher_id", "observations",
    "observed_state", "process_count", "process_root_sha256",
)
_SNAPSHOT_KEYS = (
    "canonical_snapshot_sha256", "discovery_source_count", "discovery_source_root_sha256", "generation",
    "member_count", "member_root_sha256", "members", "os_family", "schema_name", "schema_version",
)
_EnumT = TypeVar("_EnumT", bound=Enum)


class OfficialLauncherClassV1(str, Enum):
    """允许进入证据快照的官方启动器类别。"""

    PLATFORM_WORKER = "PLATFORM_WORKER"
    PLATFORM_SCHEDULER = "PLATFORM_SCHEDULER"
    STREAMLIT_UI = "STREAMLIT_UI"
    DAYU_CLI = "DAYU_CLI"
    WECHAT_FOREGROUND = "WECHAT_FOREGROUND"
    WECHAT_USER_SERVICE = "WECHAT_USER_SERVICE"


class OfficialLauncherObservedStateV1(str, Enum):
    """官方启动器被观察到的有限状态。"""

    ABSENT = "ABSENT"
    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    UNKNOWN = "UNKNOWN"


class OfficialLauncherObservationKindV1(str, Enum):
    """观察证据的进程或 HostStore 描述符类别。"""

    PROCESS = "PROCESS"
    HOST_STORE_FD = "HOST_STORE_FD"


class OfficialLauncherFdRoleV1(str, Enum):
    """SQLite 主库及其两个旁文件的描述符角色。"""

    HOST_STORE_SQLITE = "HOST_STORE_SQLITE"
    HOST_STORE_WAL = "HOST_STORE_WAL"
    HOST_STORE_SHM = "HOST_STORE_SHM"


class OfficialLauncherEvidenceErrorCodeV1(str, Enum):
    """中立证据与调用边界的稳定错误闭集。"""

    INVALID_CODEC = "INVALID_CODEC"
    PROVIDER_FAILED = "PROVIDER_FAILED"
    DEADLINE_EXCEEDED = "DEADLINE_EXCEEDED"
    CANCELLED = "CANCELLED"
    SNAPSHOT_DRIFT = "SNAPSHOT_DRIFT"
    WRITER_PRESENT = "WRITER_PRESENT"


@final
class OfficialLauncherEvidenceError(RuntimeError):
    """仅公开只读错误代码和固定细分原因。"""

    def __init__(self, code: OfficialLauncherEvidenceErrorCodeV1, *, detail_code: str) -> None:
        """建立类型明确的证据错误。

        Args:
            code: 稳定错误枚举。
            detail_code: 固定细分原因。
        Returns:
            无。
        Raises:
            ValueError: 错误参数类型不合法。
        """
        if type(code) is not OfficialLauncherEvidenceErrorCodeV1 or type(detail_code) is not str:
            raise ValueError("错误代码或细分原因类型无效")
        super().__init__(f"{code.value} {detail_code}")
        self._code = code
        self._detail_code = detail_code

    @property
    def code(self) -> OfficialLauncherEvidenceErrorCodeV1:
        """读取错误枚举。

        Args:
            无。
        Returns:
            原错误枚举。
        Raises:
            无。
        """
        return self._code

    @property
    def detail_code(self) -> str:
        """读取固定细分原因。

        Args:
            无。
        Returns:
            原细分原因。
        Raises:
            无。
        """
        return self._detail_code


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherObservationRowV1:
    """绑定启动器、PID 和进程启动代的一条完整观察。"""

    kind: OfficialLauncherObservationKindV1
    launcher_id: str
    pid: int
    process_start_identity_sha256: str
    fd: int | None
    fd_role: OfficialLauncherFdRoleV1 | None
    st_dev: int | None
    st_ino: int | None

    def __post_init__(self) -> None:
        """核对观察本身的类型、空值矩阵和启动器语法。

        Args:
            无。
        Returns:
            无。
        Raises:
            OfficialLauncherEvidenceError: 观察字段不符合合同。
        """
        _validate_observation_fields(self)
        _hash(self.launcher_id, detail="OBSERVATION_LAUNCHER_ID_INVALID")


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherRegistryMemberV1:
    """一个官方启动器实例及由原观察重建的完整计数与内容根。"""

    launcher_id: str
    launcher_class: OfficialLauncherClassV1
    instance_id: str
    observed_state: OfficialLauncherObservedStateV1
    process_count: int
    process_root_sha256: str
    evidence_count: int
    observations: tuple[OfficialLauncherObservationRowV1, ...]
    evidence_root_sha256: str

    def __post_init__(self) -> None:
        """核对成员及其观察、状态、身份、计数与内容根。

        Args:
            无。
        Returns:
            无。
        Raises:
            OfficialLauncherEvidenceError: 成员字段或派生证据不一致。
        """
        _validate_members((self,))


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherRegistrySnapshotV1:
    """无需上层运行时依赖的不可变官方启动器快照。"""

    schema_name: Literal["OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1"]
    schema_version: Literal[1]
    os_family: Literal["MACOS", "LINUX"]
    generation: int
    discovery_source_count: int
    discovery_source_root_sha256: str
    member_count: int
    members: tuple[OfficialLauncherRegistryMemberV1, ...]
    member_root_sha256: str
    canonical_snapshot_sha256: str

    def __post_init__(self) -> None:
        """核对完整快照的结构、成员根和自排除摘要。

        Args:
            无。
        Returns:
            无。
        Raises:
            OfficialLauncherEvidenceError: 任一字段、根或摘要不一致。
        """
        _validate_snapshot(self)


@runtime_checkable
class HostStoreQuiescenceCancellationV1(Protocol):
    """由调用者提供的显式取消检查。"""

    def raise_if_cancelled(self) -> None:
        """在令牌取消时抛出固定错误。

        Args:
            无。
        Returns:
            未取消时无返回值。
        Raises:
            OfficialLauncherEvidenceError: CANCELLED/TOKEN_CANCELLED。
        """
        ...


@runtime_checkable
class OfficialLauncherRegistrySnapshotProviderV1(Protocol):
    """在显式期限和取消约束下提供中立快照。"""

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> OfficialLauncherRegistrySnapshotV1:
        """构造一次官方启动器观察。

        Args:
            deadline_monotonic_ns: 同代单调时钟截止纳秒。
            cancellation: 当前取消令牌。
        Returns:
            完整类型化快照。
        Raises:
            OfficialLauncherEvidenceError: 取消、超时或证据获取失败。
        """
        ...


@runtime_checkable
class HostStoreQuiescenceMonotonicClockV1(Protocol):
    """提供明确时钟代、读时和有取消约束的等待。"""

    def monotonic_epoch_identity_sha256(self) -> str:
        """返回单调时钟代身份。

        Args:
            无。
        Returns:
            小写十六进制 SHA-256。
        Raises:
            OfficialLauncherEvidenceError: 时钟代无法读取。
        """
        ...

    def now_monotonic_ns(self) -> int:
        """读取当前单调纳秒。

        Args:
            无。
        Returns:
            当前单调时间。
        Raises:
            OfficialLauncherEvidenceError: 时钟无法读取。
        """
        ...

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> None:
        """等待同代单调时钟达到既定目标。

        Args:
            target_monotonic_ns: 既定目标纳秒。
            cancellation: 等待期间的取消令牌。
        Returns:
            无。
        Raises:
            OfficialLauncherEvidenceError: 取消或等待失败。
        """
        ...


def _invalid(detail: str = "FIELD_INVALID") -> OfficialLauncherEvidenceError:
    """建立固定编解码错误。

    Args:
        detail: 固定细分原因。
    Returns:
        INVALID_CODEC 异常。
    Raises:
        无。
    """
    return OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.INVALID_CODEC, detail_code=detail)


def _integer(value: int, *, maximum: int, minimum: int = 0) -> None:
    """校验不接受布尔和子类的整数闭区间。

    Args:
        value: 待检整数。
        maximum: 包含的上界。
        minimum: 包含的下界。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 类型或范围不符。
    """
    if type(value) is not int or not minimum <= value <= maximum:
        raise _invalid()


def _text(value: str) -> None:
    """要求精确 NFC UTF-8 文本。

    Args:
        value: 待检文本。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 类型或 Unicode 不合法。
    """
    if type(value) is not str or unicodedata.normalize("NFC", value) != value:
        raise _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise _invalid() from None


def _hash(value: str, *, detail: str = "FIELD_INVALID") -> None:
    """要求小写 ASCII 十六进制 SHA-256。

    Args:
        value: 待检摘要。
        detail: 对应字段的固定原因。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 类型或语法不合法。
    """
    if type(value) is not str or _HEX64.fullmatch(value) is None:
        raise _invalid(detail)


def _validate_observation_fields(row: OfficialLauncherObservationRowV1) -> None:
    """核验一条观察的类型、数字边界及 PROCESS/FD 空值矩阵。

    Args:
        row: 完整观察。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 观察结构不合法。
    """
    if type(row) is not OfficialLauncherObservationRowV1 or type(row.kind) is not OfficialLauncherObservationKindV1:
        raise _invalid()
    if type(row.launcher_id) is not str:
        raise _invalid()
    _integer(row.pid, minimum=1, maximum=_PID_MAX)
    _hash(row.process_start_identity_sha256)
    if row.kind is OfficialLauncherObservationKindV1.PROCESS:
        if any(value is not None for value in (row.fd, row.fd_role, row.st_dev, row.st_ino)):
            raise _invalid()
    else:
        if row.fd is None or row.st_dev is None or row.st_ino is None or type(row.fd_role) is not OfficialLauncherFdRoleV1:
            raise _invalid()
        _integer(row.fd, maximum=_FD_MAX)
        _integer(row.st_dev, maximum=_INT64_MAX)
        _integer(row.st_ino, maximum=_INT64_MAX)


def _validate_member_fields(member: OfficialLauncherRegistryMemberV1) -> None:
    """核验成员和嵌套观察的结构，保留启动器语法校验的优先级。

    Args:
        member: 完整成员。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 类型、字段或数字不合法。
    """
    if type(member) is not OfficialLauncherRegistryMemberV1:
        raise _invalid()
    if (
        type(member.launcher_id) is not str or type(member.launcher_class) is not OfficialLauncherClassV1
        or type(member.observed_state) is not OfficialLauncherObservedStateV1
        or type(member.observations) is not tuple
    ):
        raise _invalid()
    _text(member.instance_id)
    if not 1 <= len(member.instance_id.encode("utf-8")) <= _INSTANCE_BYTES_MAX:
        raise _invalid()
    _integer(member.process_count, maximum=_EVIDENCE_MAX)
    _integer(member.evidence_count, maximum=_EVIDENCE_MAX)
    _hash(member.process_root_sha256)
    _hash(member.evidence_root_sha256)
    if len(member.observations) > _EVIDENCE_MAX:
        raise _invalid()
    for row in member.observations:
        _validate_observation_fields(row)


def _record(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """按 UTF-8 键顺序构造内部规范节点。

    Args:
        entries: 内部具名字段，外来键集先独立检查。
    Returns:
        规范不可变对象。
    Raises:
        ValueError: 键或节点不合法。
    """
    return CanonicalRecord(tuple(sorted(entries, key=lambda entry: entry[0].encode("utf-8"))))


def _canonical_bytes(value: CanonicalRecord) -> bytes:
    """按实际节点推导编码余量，不增加协议的总字节上限。

    Args:
        value: 完整已类型化节点。
    Returns:
        严格规范 UTF-8 字节。
    Raises:
        ValueError: 节点本身不能规范编码。
    """
    stack: list[CanonicalValue] = [value]
    size = 0
    while stack:
        node = stack.pop()
        if node is None:
            size += 4
        elif type(node) is bool:
            size += 5
        elif type(node) is str:
            size += 2 + 6 * len(node.encode("utf-8", errors="strict"))
        elif type(node) is CanonicalInteger:
            size += len(node.lexeme)
        elif type(node) is CanonicalArray:
            size += 2 + max(0, len(node.items) - 1)
            stack.extend(node.items)
        elif type(node) is CanonicalRecord:
            size += 2 + max(0, len(node.entries) - 1) + len(node.entries)
            for key, child in node.entries:
                stack.extend((key, child))
        else:
            raise ValueError("未知规范节点")
    return encode_canonical_json(value, max_bytes=size)


def _observation_record(row: OfficialLauncherObservationRowV1) -> CanonicalRecord:
    """将已核验的观察投影到精确八键。

    Args:
        row: 已核验观察。
    Returns:
        完整观察节点。
    Raises:
        ValueError: 内部规范节点非法。
    """
    return _record((
        ("fd", None if row.fd is None else CanonicalInteger(str(row.fd))),
        ("fd_role", None if row.fd_role is None else row.fd_role.value), ("kind", row.kind.value),
        ("launcher_id", row.launcher_id), ("pid", CanonicalInteger(str(row.pid))),
        ("process_start_identity_sha256", row.process_start_identity_sha256),
        ("st_dev", None if row.st_dev is None else CanonicalInteger(str(row.st_dev))),
        ("st_ino", None if row.st_ino is None else CanonicalInteger(str(row.st_ino))),
    ))


def _root(domain: bytes, rows: tuple[bytes, ...]) -> str:
    """按域、行数和每行长度帧计算内容根。

    Args:
        domain: 本合同固定域。
        rows: 按合同顺序排列的完整规范行。
    Returns:
        小写十六进制 SHA-256。
    Raises:
        struct.error: 内部行或计数无法表示为 u32。
    """
    digest = hashlib.sha256(domain + b"\0" + _U32.pack(len(rows)))
    for row in rows:
        digest.update(_U32.pack(len(row)))
        digest.update(row)
    return digest.hexdigest()


def _validate_member_evidence(member: OfficialLauncherRegistryMemberV1) -> tuple[bytes, ...]:
    """核验状态、计数、内容根和进程/FD 的同代关联。

    Args:
        member: 结构和启动器身份已通过校验的成员。
    Returns:
        原顺序的完整观察字节。
    Raises:
        OfficialLauncherEvidenceError: 状态、根或身份关联不一致。
    """
    rows = tuple(_canonical_bytes(_observation_record(row)) for row in member.observations)
    processes = tuple(
        raw for row, raw in zip(member.observations, rows, strict=True)
        if row.kind is OfficialLauncherObservationKindV1.PROCESS
    )
    if (
        member.observed_state is OfficialLauncherObservedStateV1.UNKNOWN
        or member.process_count != len(processes) or member.evidence_count != len(rows)
        or member.process_root_sha256 != _root(_PROCESS_DOMAIN, processes)
        or member.evidence_root_sha256 != _root(_EVIDENCE_DOMAIN, rows)
    ):
        raise _invalid()
    if member.observed_state is OfficialLauncherObservedStateV1.RUNNING:
        if not processes:
            raise _invalid()
    elif rows:
        raise _invalid()
    process_starts: dict[int, str] = {}
    for row in member.observations:
        if row.kind is OfficialLauncherObservationKindV1.PROCESS:
            if row.pid in process_starts:
                raise _invalid()
            process_starts[row.pid] = row.process_start_identity_sha256
    for row in member.observations:
        if process_starts.get(row.pid) != row.process_start_identity_sha256:
            raise _invalid()
    return rows


def _validate_members(members: tuple[OfficialLauncherRegistryMemberV1, ...]) -> None:
    """按冻结优先级核对成员、启动器身份、内容根及严格排序。

    Args:
        members: 调用方提供原顺序的成员元组。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 任一成员或排序不合法。
    """
    if type(members) is not tuple or len(members) > _MEMBER_MAX:
        raise _invalid()
    for member in members:
        _validate_member_fields(member)
    for member in members:
        for row in member.observations:
            _hash(row.launcher_id, detail="OBSERVATION_LAUNCHER_ID_INVALID")
    for member in members:
        _hash(member.launcher_id, detail="MEMBER_LAUNCHER_ID_INVALID")
    for member in members:
        if any(row.launcher_id != member.launcher_id for row in member.observations):
            raise _invalid("OBSERVATION_MEMBER_LAUNCHER_ID_MISMATCH")
    encoded_rows = tuple(_validate_member_evidence(member) for member in members)
    for rows in encoded_rows:
        if any(first >= second for first, second in zip(rows, rows[1:])):
            raise _invalid()
    member_keys = tuple(
        (member.launcher_class.value.encode("utf-8"), member.instance_id.encode("utf-8"), member.launcher_id.encode("ascii"))
        for member in members
    )
    if any(first >= second for first, second in zip(member_keys, member_keys[1:])):
        raise _invalid()


def _member_record(member: OfficialLauncherRegistryMemberV1) -> CanonicalRecord:
    """将已核验成员投影到精确九键。

    Args:
        member: 已通过完整校验的成员。
    Returns:
        成员节点。
    Raises:
        ValueError: 内部规范节点非法。
    """
    return _record((
        ("evidence_count", CanonicalInteger(str(member.evidence_count))),
        ("evidence_root_sha256", member.evidence_root_sha256), ("instance_id", member.instance_id),
        ("launcher_class", member.launcher_class.value), ("launcher_id", member.launcher_id),
        ("observations", CanonicalArray(tuple(_observation_record(row) for row in member.observations))),
        ("observed_state", member.observed_state.value), ("process_count", CanonicalInteger(str(member.process_count))),
        ("process_root_sha256", member.process_root_sha256),
    ))


def _snapshot_body(
    *, os_family: Literal["MACOS", "LINUX"], generation: int, discovery_source_count: int,
    discovery_source_root_sha256: str, members: tuple[OfficialLauncherRegistryMemberV1, ...],
    member_count: int, member_root_sha256: str,
) -> CanonicalRecord:
    """构造不含自身摘要的精确快照节点。

    Args:
        os_family: 操作系统闭集。
        generation: 当前代。
        discovery_source_count: 发现来源数。
        discovery_source_root_sha256: 发现来源根。
        members: 原序完整成员。
        member_count: 成员数量。
        member_root_sha256: 成员内容根。
    Returns:
        自排除摘要的规范节点。
    Raises:
        ValueError: 内部规范节点非法。
    """
    return _record((
        ("discovery_source_count", CanonicalInteger(str(discovery_source_count))),
        ("discovery_source_root_sha256", discovery_source_root_sha256), ("generation", CanonicalInteger(str(generation))),
        ("member_count", CanonicalInteger(str(member_count))), ("member_root_sha256", member_root_sha256),
        ("members", CanonicalArray(tuple(_member_record(member) for member in members))),
        ("os_family", os_family), ("schema_name", _SCHEMA), ("schema_version", CanonicalInteger("1")),
    ))


def _validate_snapshot_fields(
    *, os_family: Literal["MACOS", "LINUX"], generation: int, discovery_source_count: int,
    discovery_source_root_sha256: str,
) -> None:
    """核对快照语义输入的原始类型和闭集。

    Args:
        os_family: 操作系统。
        generation: 当前代。
        discovery_source_count: 来源数。
        discovery_source_root_sha256: 来源内容根。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 类型或边界不符合合同。
    """
    if type(os_family) is not str or os_family not in ("MACOS", "LINUX"):
        raise _invalid()
    _integer(generation, maximum=_INT64_MAX)
    _integer(discovery_source_count, maximum=_MEMBER_MAX)
    _hash(discovery_source_root_sha256)


def _validate_snapshot(snapshot: OfficialLauncherRegistrySnapshotV1) -> CanonicalRecord:
    """核对完整 DTO，并返回可用于编码的自排除摘要节点。

    Args:
        snapshot: 直接构造或待编码的快照。
    Returns:
        已验证的快照 body。
    Raises:
        OfficialLauncherEvidenceError: 类型、成员或摘要不一致。
    """
    if type(snapshot) is not OfficialLauncherRegistrySnapshotV1:
        raise _invalid()
    if type(snapshot.schema_name) is not str or snapshot.schema_name != _SCHEMA:
        raise _invalid()
    _integer(snapshot.schema_version, minimum=1, maximum=1)
    _validate_snapshot_fields(
        os_family=snapshot.os_family, generation=snapshot.generation,
        discovery_source_count=snapshot.discovery_source_count,
        discovery_source_root_sha256=snapshot.discovery_source_root_sha256,
    )
    _integer(snapshot.member_count, maximum=_MEMBER_MAX)
    _hash(snapshot.member_root_sha256)
    _hash(snapshot.canonical_snapshot_sha256)
    _validate_members(snapshot.members)
    root = _root(_MEMBER_DOMAIN, tuple(_canonical_bytes(_member_record(member)) for member in snapshot.members))
    if snapshot.member_count != len(snapshot.members) or snapshot.member_root_sha256 != root:
        raise _invalid()
    body = _snapshot_body(
        os_family=snapshot.os_family, generation=snapshot.generation,
        discovery_source_count=snapshot.discovery_source_count,
        discovery_source_root_sha256=snapshot.discovery_source_root_sha256,
        members=snapshot.members, member_count=snapshot.member_count, member_root_sha256=root,
    )
    if hashlib.sha256(_canonical_bytes(body)).hexdigest() != snapshot.canonical_snapshot_sha256:
        raise _invalid()
    return body


def build_official_launcher_registry_snapshot_v1(
    *, os_family: Literal["MACOS", "LINUX"], generation: int, discovery_source_count: int,
    discovery_source_root_sha256: str, members: tuple[OfficialLauncherRegistryMemberV1, ...],
) -> OfficialLauncherRegistrySnapshotV1:
    """从完整语义成员推导数量、成员根和快照自排除摘要。

    Args:
        os_family: MACOS 或 LINUX。
        generation: 当前发现代。
        discovery_source_count: 发现来源数量。
        discovery_source_root_sha256: 发现来源内容根。
        members: 调用方已排序且无重复的完整成员。
    Returns:
        通过完整校验的不可变快照。
    Raises:
        OfficialLauncherEvidenceError: 输入类型、语义、根或排序非法。
    """
    _validate_snapshot_fields(
        os_family=os_family, generation=generation, discovery_source_count=discovery_source_count,
        discovery_source_root_sha256=discovery_source_root_sha256,
    )
    _validate_members(members)
    root = _root(_MEMBER_DOMAIN, tuple(_canonical_bytes(_member_record(member)) for member in members))
    body = _snapshot_body(
        os_family=os_family, generation=generation, discovery_source_count=discovery_source_count,
        discovery_source_root_sha256=discovery_source_root_sha256,
        members=members, member_count=len(members), member_root_sha256=root,
    )
    return OfficialLauncherRegistrySnapshotV1(
        schema_name=_SCHEMA, schema_version=1, os_family=os_family, generation=generation,
        discovery_source_count=discovery_source_count, discovery_source_root_sha256=discovery_source_root_sha256,
        member_count=len(members), members=members, member_root_sha256=root,
        canonical_snapshot_sha256=hashlib.sha256(_canonical_bytes(body)).hexdigest(),
    )


def encode_official_launcher_registry_snapshot_v1(snapshot: OfficialLauncherRegistrySnapshotV1) -> bytes:
    """重新核对完整 DTO 后生成唯一规范快照字节。

    Args:
        snapshot: 直接构造或 builder 返回的快照。
    Returns:
        无 BOM、换行或额外空白的规范 UTF-8。
    Raises:
        OfficialLauncherEvidenceError: DTO 或派生身份不合法。
    """
    body = _validate_snapshot(snapshot)
    return _canonical_bytes(_record((*body.entries, ("canonical_snapshot_sha256", snapshot.canonical_snapshot_sha256))))


def _fields(value: CanonicalValue, keys: tuple[str, ...]) -> dict[str, CanonicalValue]:
    """从已解析节点要求完整精确键集。

    Args:
        value: 一个候选对象。
        keys: 本合同固定键集。
    Returns:
        具名类型化节点映射。
    Raises:
        ValueError: 类型或键集不合法。
    """
    return dict(require_record_keys(value, keys).entries)


def _array(value: CanonicalValue) -> tuple[CanonicalValue, ...]:
    """要求精确数组节点。

    Args:
        value: 待检节点。
    Returns:
        不可变子项。
    Raises:
        ValueError: 非数组。
    """
    if type(value) is not CanonicalArray:
        raise ValueError("数组类型无效")
    return value.items


def _string(value: CanonicalValue) -> str:
    """从节点提取精确文本。

    Args:
        value: 待检节点。
    Returns:
        原始字符串。
    Raises:
        ValueError: 非字符串。
    """
    if type(value) is not str:
        raise ValueError("字符串类型无效")
    return value


def _enum(value: CanonicalValue, enum_type: type[_EnumT]) -> _EnumT:
    """要求精确字符串属于声明枚举。

    Args:
        value: 待检文本节点。
        enum_type: 唯一枚举类型。
    Returns:
        对应声明枚举。
    Raises:
        ValueError: 非字符串或不属于闭集。
    """
    return enum_type(_string(value))


def _nullable_integer(value: CanonicalValue, maximum: int) -> int | None:
    """提取显式 nullable 整数。

    Args:
        value: 原始节点。
        maximum: 包含的上界。
    Returns:
        null 或合法整数。
    Raises:
        ValueError: 非整数或范围不符。
    """
    return None if value is None else require_bounded_integer(value, minimum=0, maximum=maximum)


def _validate_wire_keys(snapshot: dict[str, CanonicalValue]) -> None:
    """先核对每一层完整键集，避免后续字段错误掩盖 missing/extra。

    Args:
        snapshot: 快照字段。
    Returns:
        无。
    Raises:
        ValueError: 任一层键或数组类型不合法。
    """
    for member_node in _array(snapshot["members"]):
        member = _fields(member_node, _MEMBER_KEYS)
        for row_node in _array(member["observations"]):
            _fields(row_node, _OBSERVATION_KEYS)


def _validate_wire_types(snapshot: dict[str, CanonicalValue]) -> None:
    """在任何启动器语法错误前核对全图枚举、类型和空值矩阵。

    Args:
        snapshot: 已通过完整键集校验的字段。
    Returns:
        无。
    Raises:
        ValueError: 字段节点、枚举或边界不合法。
        OfficialLauncherEvidenceError: 空值或文本不符合合同。
    """
    if _string(snapshot["schema_name"]) != _SCHEMA or _string(snapshot["os_family"]) not in ("MACOS", "LINUX"):
        raise _invalid()
    require_bounded_integer(snapshot["schema_version"], minimum=1, maximum=1)
    for name, maximum in (("generation", _INT64_MAX), ("discovery_source_count", _MEMBER_MAX), ("member_count", _MEMBER_MAX)):
        require_bounded_integer(snapshot[name], minimum=0, maximum=maximum)
    for name in ("discovery_source_root_sha256", "member_root_sha256", "canonical_snapshot_sha256"):
        _hash(_string(snapshot[name]))
    for member_node in _array(snapshot["members"]):
        member = _fields(member_node, _MEMBER_KEYS)
        _string(member["launcher_id"])
        _enum(member["launcher_class"], OfficialLauncherClassV1)
        _enum(member["observed_state"], OfficialLauncherObservedStateV1)
        instance_id = _string(member["instance_id"])
        _text(instance_id)
        if not 1 <= len(instance_id.encode("utf-8")) <= _INSTANCE_BYTES_MAX:
            raise _invalid()
        for name in ("process_count", "evidence_count"):
            require_bounded_integer(member[name], minimum=0, maximum=_EVIDENCE_MAX)
        for name in ("process_root_sha256", "evidence_root_sha256"):
            _hash(_string(member[name]))
        for row_node in _array(member["observations"]):
            row = _fields(row_node, _OBSERVATION_KEYS)
            kind = _enum(row["kind"], OfficialLauncherObservationKindV1)
            _string(row["launcher_id"])
            require_bounded_integer(row["pid"], minimum=1, maximum=_PID_MAX)
            _hash(_string(row["process_start_identity_sha256"]))
            if kind is OfficialLauncherObservationKindV1.PROCESS:
                if any(row[name] is not None for name in ("fd", "fd_role", "st_dev", "st_ino")):
                    raise _invalid()
            else:
                require_bounded_integer(row["fd"], minimum=0, maximum=_FD_MAX)
                _enum(row["fd_role"], OfficialLauncherFdRoleV1)
                require_bounded_integer(row["st_dev"], minimum=0, maximum=_INT64_MAX)
                require_bounded_integer(row["st_ino"], minimum=0, maximum=_INT64_MAX)


def _validate_wire_launchers(snapshot: dict[str, CanonicalValue]) -> None:
    """按全图优先级核对观察语法、成员语法和二者相等关系。

    Args:
        snapshot: 全图键集及原始字段类型已通过校验的对象。
    Returns:
        无。
    Raises:
        OfficialLauncherEvidenceError: 启动器 ID 语法或关联不合法。
        ValueError: 内部节点不符合先前已验证的结构。
    """
    members = tuple(_fields(member, _MEMBER_KEYS) for member in _array(snapshot["members"]))
    for member in members:
        for row_node in _array(member["observations"]):
            row = _fields(row_node, _OBSERVATION_KEYS)
            _hash(_string(row["launcher_id"]), detail="OBSERVATION_LAUNCHER_ID_INVALID")
    for member in members:
        _hash(_string(member["launcher_id"]), detail="MEMBER_LAUNCHER_ID_INVALID")
    for member in members:
        if any(_fields(row, _OBSERVATION_KEYS)["launcher_id"] != member["launcher_id"] for row in _array(member["observations"])):
            raise _invalid("OBSERVATION_MEMBER_LAUNCHER_ID_MISMATCH")


def _decode_observation(value: CanonicalValue) -> OfficialLauncherObservationRowV1:
    """把精确八键的观察解为唯一 DTO。

    Args:
        value: 通过键集检查的观察节点。
    Returns:
        已验证的完整观察。
    Raises:
        ValueError: 字段节点类型或枚举无效。
        OfficialLauncherEvidenceError: 观察语义无效。
    """
    row = _fields(value, _OBSERVATION_KEYS)
    role = row["fd_role"]
    return OfficialLauncherObservationRowV1(
        kind=_enum(row["kind"], OfficialLauncherObservationKindV1), launcher_id=_string(row["launcher_id"]),
        pid=require_bounded_integer(row["pid"], minimum=1, maximum=_PID_MAX),
        process_start_identity_sha256=_string(row["process_start_identity_sha256"]),
        fd=_nullable_integer(row["fd"], _FD_MAX),
        fd_role=None if role is None else _enum(role, OfficialLauncherFdRoleV1),
        st_dev=_nullable_integer(row["st_dev"], _INT64_MAX), st_ino=_nullable_integer(row["st_ino"], _INT64_MAX),
    )


def _decode_member(value: CanonicalValue) -> OfficialLauncherRegistryMemberV1:
    """把精确九键成员解为唯一 DTO。

    Args:
        value: 通过键集检查的成员节点。
    Returns:
        通过完整校验的成员。
    Raises:
        ValueError: 字段节点类型或枚举无效。
        OfficialLauncherEvidenceError: 成员语义不合法。
    """
    member = _fields(value, _MEMBER_KEYS)
    return OfficialLauncherRegistryMemberV1(
        launcher_id=_string(member["launcher_id"]),
        launcher_class=_enum(member["launcher_class"], OfficialLauncherClassV1), instance_id=_string(member["instance_id"]),
        observed_state=_enum(member["observed_state"], OfficialLauncherObservedStateV1),
        process_count=require_bounded_integer(member["process_count"], minimum=0, maximum=_EVIDENCE_MAX),
        process_root_sha256=_string(member["process_root_sha256"]),
        evidence_count=require_bounded_integer(member["evidence_count"], minimum=0, maximum=_EVIDENCE_MAX),
        observations=tuple(_decode_observation(row) for row in _array(member["observations"])),
        evidence_root_sha256=_string(member["evidence_root_sha256"]),
    )


def decode_official_launcher_registry_snapshot_v1(payload: bytes) -> OfficialLauncherRegistrySnapshotV1:
    """独立重算快照内容根和自排除摘要并要求规范字节往返相等。

    Args:
        payload: 完整原始规范快照 bytes。
    Returns:
        不可变且已验证的快照。
    Raises:
        OfficialLauncherEvidenceError: 类型、表示、键集或任一语义不合法。
    """
    if type(payload) is not bytes:
        raise _invalid()
    try:
        values = _fields(parse_canonical_json(payload, max_bytes=max(1, len(payload))), _SNAPSHOT_KEYS)
        _validate_wire_keys(values)
        _validate_wire_types(values)
        _validate_wire_launchers(values)
        os_family = _string(values["os_family"])
        if os_family not in ("MACOS", "LINUX"):
            raise ValueError("操作系统不属于闭集")
        snapshot = OfficialLauncherRegistrySnapshotV1(
            schema_name=_SCHEMA, schema_version=1, os_family=os_family,
            generation=require_bounded_integer(values["generation"], minimum=0, maximum=_INT64_MAX),
            discovery_source_count=require_bounded_integer(values["discovery_source_count"], minimum=0, maximum=_MEMBER_MAX),
            discovery_source_root_sha256=_string(values["discovery_source_root_sha256"]),
            member_count=require_bounded_integer(values["member_count"], minimum=0, maximum=_MEMBER_MAX),
            members=tuple(_decode_member(member) for member in _array(values["members"])),
            member_root_sha256=_string(values["member_root_sha256"]),
            canonical_snapshot_sha256=_string(values["canonical_snapshot_sha256"]),
        )
        if _string(values["schema_name"]) != _SCHEMA:
            raise ValueError("schema 名称不合法")
        require_bounded_integer(values["schema_version"], minimum=1, maximum=1)
        if encode_official_launcher_registry_snapshot_v1(snapshot) != payload:
            raise ValueError("快照不符合唯一规范字节")
        return snapshot
    except (ValueError, UnicodeError, OverflowError):
        raise _invalid() from None
