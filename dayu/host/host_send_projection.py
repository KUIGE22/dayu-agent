"""Host 首 SEND 提交后的公共冷读事实；不依赖 Service 或投资存储。"""

from dataclasses import dataclass, field
from typing import Protocol

from dayu.contracts.agent_execution import ProviderObservationAuthorityV1
from dayu.host.host_store_v3_operation_contracts import HostStoreFirstSendIntentRequestV1


@dataclass(frozen=True, slots=True, repr=False)
class HostSendCommitScopeV1:
    """首写前冻结、提交后须与同一物理读根完全相等的范围观察。"""

    scope_sha256: bytes
    slot_sha256: bytes
    database_observation_sha256: bytes
    fence_device: int
    fence_inode: int
    schema_user_version: int
    catalog_sha256: bytes
    activation_manifest_sha256: bytes
    transform_bitmap: int
    defining_segment_id: int
    defining_ordinal: int
    defining_sha256: bytes


@dataclass(frozen=True, slots=True, repr=False)
class HostSendCommitCaptureV1:
    """健康退出冷读后才能交付的原 SEND、首叶和独立 Host 范围事实。"""

    scope: HostSendCommitScopeV1
    authority: ProviderObservationAuthorityV1 = field(repr=False)
    operation_receipt_ordinal: int
    operation_receipt_sha256: str
    request_sha256: str
    result_sha256: str
    writer_epoch: int
    post_root_sha256: str
    request_ordinal: int
    lifecycle_ordinal: int
    provider_request_fingerprint: str
    send_intent_receipt_bytes: bytes = field(repr=False)
    send_intent_receipt_sha256: str


class HostSendCommitCaptureReaderProtocol(Protocol):
    """由 Host 生命周期持有的提交后冷读边界，不交付保存点候选。"""

    def capture(
        self, request: HostStoreFirstSendIntentRequestV1, *, deadline_monotonic_ns: int,
    ) -> HostSendCommitCaptureV1:
        """在同一历史根健康退出后返回精确请求的原提交事实。

        Args:
            request: 原首 SEND 请求，不接受 F 自报的替代投影。
            deadline_monotonic_ns: 包括退出重核的绝对单调截止。
        Returns:
            已提交 SEND 的公共只读事实。
        Raises:
            ValueError: 未提交、来源失配、超时或历史根不健康。
            OSError: 物理文件读取或关闭失败。
        """
        ...
