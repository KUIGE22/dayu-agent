"""前置 CUTOVER 通道两种固定私有帧的纯字节合同。"""

from dataclasses import dataclass
from struct import Struct

_MAGIC = b"DYFC"
_VERSION = 1
_CHALLENGE_KIND = 1
_FIRST_KIND = 2
_EXECUTION_WIDTH = 16
_SHA_WIDTH = 32
_I31_MAX = (1 << 31) - 1
_U64_MAX = (1 << 64) - 1
_FIRST_PRIVATE_FD = 3
_LINUX_AF_UNIX = 1
_LINUX_SOCK_SEQPACKET = 5
_RESTORED_CLOEXEC_BITS = 0x02
_PLATFORM_INVALID = "HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID"

_CHALLENGE = Struct(">4sBB16s32s")
_FIRST_FRAME = Struct(">4sBB16s32sI32sIQQHHB")
HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1 = _CHALLENGE.size
HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1 = _FIRST_FRAME.size


class HostStoreCutoverFirstFrameError(ValueError):
    """两种原生通道帧的字节或值不合。"""

    def __init__(self) -> None:
        """建立与私有通道原判定一致的闭合错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(_PLATFORM_INVALID)


@dataclass(frozen=True, slots=True, repr=False)
class HostStoreCutoverChallengeV1:
    """同一个父端当次执行的挑战。"""

    cutover_execution_id: bytes
    nonce: bytes


@dataclass(frozen=True, slots=True, repr=False)
class HostStoreCutoverFirstFrameV1:
    """原子进程继承 FD 和实际读取的 #7 文件字节声明。"""

    cutover_execution_id: bytes
    nonce: bytes
    pid: int
    client_file_sha256: bytes
    bootstrap_fd: int
    fd_device: int
    fd_inode: int
    sockaddr_family: int
    socket_type: int
    cloexec_flags: int


def _nonzero_bytes(value: bytes, width: int) -> bool:
    """核对固定宽度的原始字节和非全零约束。

    Args:
        value: 字节字段的实际值。
        width: 合同冻结的原字节宽度。
    Returns:
        类型和值满足合同时为真。
    Raises:
        无。
    """
    return type(value) is bytes and len(value) == width and any(value)


def _integer_in_range(value: int, lower: int, upper: int) -> bool:
    """校验原生字段的闭区间，拒等值但异类型。

    Args:
        value: 实际待编码整数。
        lower: 包含的最小值。
        upper: 包含的最大值。
    Returns:
        类型和范围均有效时为真。
    Raises:
        无。
    """
    return type(value) is int and lower <= value <= upper


def _check_challenge(challenge: HostStoreCutoverChallengeV1) -> None:
    """校验挑战载荷的固定类型和宽度。

    Args:
        challenge: 实际挑战值。
    Returns:
        无。
    Raises:
        HostStoreCutoverFirstFrameError: 挑战不满足合同。
    """
    if not (
        type(challenge) is HostStoreCutoverChallengeV1
        and _nonzero_bytes(challenge.cutover_execution_id, _EXECUTION_WIDTH)
        and _nonzero_bytes(challenge.nonce, _SHA_WIDTH)
    ):
        raise HostStoreCutoverFirstFrameError()


def _check_first_frame(frame: HostStoreCutoverFirstFrameV1) -> None:
    """校验首帧字段，不判断内核或安装来源。

    Args:
        frame: 实际待编码或已解码首帧值。
    Returns:
        无。
    Raises:
        HostStoreCutoverFirstFrameError: 任一固定字段不成立。
    """
    if not (
        type(frame) is HostStoreCutoverFirstFrameV1
        and _nonzero_bytes(frame.cutover_execution_id, _EXECUTION_WIDTH)
        and _nonzero_bytes(frame.nonce, _SHA_WIDTH)
        and _nonzero_bytes(frame.client_file_sha256, _SHA_WIDTH)
        and _integer_in_range(frame.pid, 1, _I31_MAX)
        and _integer_in_range(frame.bootstrap_fd, _FIRST_PRIVATE_FD, _I31_MAX)
        and _integer_in_range(frame.fd_device, 0, _U64_MAX)
        and _integer_in_range(frame.fd_inode, 1, _U64_MAX)
        and type(frame.sockaddr_family) is int and frame.sockaddr_family == _LINUX_AF_UNIX
        and type(frame.socket_type) is int and frame.socket_type == _LINUX_SOCK_SEQPACKET
        and type(frame.cloexec_flags) is int and frame.cloexec_flags == _RESTORED_CLOEXEC_BITS
    ):
        raise HostStoreCutoverFirstFrameError()


def encode_host_store_cutover_challenge_v1(challenge: HostStoreCutoverChallengeV1) -> bytes:
    """编码唯一合法的父端挑战。

    Args:
        challenge: 同一次执行的挑战数据。
    Returns:
        54 个确定字节。
    Raises:
        HostStoreCutoverFirstFrameError: 挑战数据不合。
    """
    _check_challenge(challenge)
    return _CHALLENGE.pack(_MAGIC, _VERSION, _CHALLENGE_KIND, challenge.cutover_execution_id, challenge.nonce)


def decode_host_store_cutover_challenge_v1(raw: bytes) -> HostStoreCutoverChallengeV1:
    """解析父端发出的单条固定挑战。

    Args:
        raw: 完整挑战的原始字节。
    Returns:
        已检查格式的挑战值。
    Raises:
        HostStoreCutoverFirstFrameError: 宽度、标记或载荷不合。
    """
    if type(raw) is not bytes or len(raw) != HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1:
        raise HostStoreCutoverFirstFrameError()
    magic, version, kind, execution, nonce = _CHALLENGE.unpack(raw)
    if (magic, version, kind) != (_MAGIC, _VERSION, _CHALLENGE_KIND):
        raise HostStoreCutoverFirstFrameError()
    challenge = HostStoreCutoverChallengeV1(execution, nonce)
    _check_challenge(challenge)
    return challenge


def encode_host_store_cutover_first_frame_v1(frame: HostStoreCutoverFirstFrameV1) -> bytes:
    """编码唯一合法的子端首帧。

    Args:
        frame: 当次挑战以及子本地的 PID、文件和描述符值。
    Returns:
        115 个确定字节。
    Raises:
        HostStoreCutoverFirstFrameError: 首帧数据不合。
    """
    _check_first_frame(frame)
    return _FIRST_FRAME.pack(
        _MAGIC, _VERSION, _FIRST_KIND, frame.cutover_execution_id, frame.nonce, frame.pid, frame.client_file_sha256,
        frame.bootstrap_fd, frame.fd_device, frame.fd_inode, frame.sockaddr_family, frame.socket_type, frame.cloexec_flags,
    )


def decode_host_store_cutover_first_frame_v1(raw: bytes) -> HostStoreCutoverFirstFrameV1:
    """解析子端发出的单条固定首帧。

    Args:
        raw: 完整首帧的原始字节。
    Returns:
        已检查格式但仍需父端独立核对的首帧。
    Raises:
        HostStoreCutoverFirstFrameError: 宽度、标记或载荷不合。
    """
    if type(raw) is not bytes or len(raw) != HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1:
        raise HostStoreCutoverFirstFrameError()
    magic, version, kind, execution, nonce, pid, digest, fd, device, inode, family, socket_type, flags = _FIRST_FRAME.unpack(raw)
    if (magic, version, kind) != (_MAGIC, _VERSION, _FIRST_KIND):
        raise HostStoreCutoverFirstFrameError()
    frame = HostStoreCutoverFirstFrameV1(execution, nonce, pid, digest, fd, device, inode, family, socket_type, flags)
    _check_first_frame(frame)
    return frame
