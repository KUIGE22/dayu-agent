"""Agent 执行路径公共契约。

该模块定义从 ``Service -> Host -> scene preparation -> Agent`` 之间传递的
稳定数据结构：

- ``ExecutionContract``：Service 输出给 Host 的单个 Agent 子执行契约。
- ``AgentInput``：scene preparation 收敛后交给 Agent 的最低可执行输入。

这些对象不负责业务解释，只负责承载已经完成业务解释后的执行决策。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID
from typing import NoReturn, Protocol, SupportsIndex, TypeAlias

from dayu.contracts.agent_canonical_json import (
    CanonicalArray,
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
    parse_canonical_json,
    encode_canonical_json,
    require_record_keys,
    require_bounded_integer,
)
from dayu.contracts.agent_types import (
    AgentMessage,
    AgentRuntimeLimits,
    AgentTraceIdentity,
    ConversationTurnPersistenceProtocol,
)
from dayu.contracts.cancellation import CancellationToken
from dayu.contracts.execution_metadata import ExecutionDeliveryContext
from dayu.contracts.host_execution import ConcurrencyAcquirePolicy
from dayu.contracts.execution_options import (
    ConversationMemorySettings,
    ExecutionOptions,
    TraceSettings,
)
from dayu.contracts.model_config import RunnerParams
from dayu.contracts.protocols import ToolExecutor, ToolTraceRecorderFactory
from dayu.contracts.toolset_config import ToolsetConfigSnapshot, normalize_toolset_configs
from dayu.contracts.runtime_config_snapshot import AgentRunningConfigSnapshot, RunnerRunningConfigSnapshot

ExecutionContractSnapshotScalar: TypeAlias = str | int | float | bool | None
ExecutionContractSnapshotValue: TypeAlias = (
    ExecutionContractSnapshotScalar
    | list["ExecutionContractSnapshotValue"]
    | dict[str, "ExecutionContractSnapshotValue"]
)
ExecutionContractSnapshot: TypeAlias = dict[str, ExecutionContractSnapshotValue]


def _empty_runner_running_config_snapshot() -> RunnerRunningConfigSnapshot:
    """返回空的 runner 运行配置快照。

    Args:
        无。

    Returns:
        空的 runner 运行配置快照。

    Raises:
        无。
    """

    return {}


def _empty_agent_running_config_snapshot() -> AgentRunningConfigSnapshot:
    """返回空的 agent 运行配置快照。

    Args:
        无。

    Returns:
        空的 agent 运行配置快照。

    Raises:
        无。
    """

    return {}


def _empty_runner_params() -> RunnerParams:
    """返回空的 runner 参数快照。

    Args:
        无。

    Returns:
        空的 runner 参数快照。

    Raises:
        无。
    """

    return {}


def _empty_execution_delivery_context() -> ExecutionDeliveryContext:
    """返回空的交付上下文。

    Args:
        无。

    Returns:
        空的交付上下文映射。

    Raises:
        无。
    """

    return {}


@dataclass(frozen=True)
class ExecutionWebPermissions:
    """单次执行下 Web 工具域的动态权限策略。

    Args:
        allow_private_network_url: 是否允许访问私网 URL。

    Returns:
        无。

    Raises:
        无。
    """

    allow_private_network_url: bool = False


@dataclass(frozen=True)
class ExecutionDocPermissions:
    """单次执行下文档工具域的动态权限策略。

    Args:
        allowed_read_paths: 允许读取的路径白名单。
        allow_file_write: 是否允许写文件。
        allowed_write_paths: 允许写入的路径白名单。

    Returns:
        无。

    Raises:
        无。
    """

    allowed_read_paths: tuple[str, ...] = ()
    allow_file_write: bool = False
    allowed_write_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExecutionPermissions:
    """单次执行的动态权限收窄策略。

    Args:
        web: Web 工具域的动态权限策略。
        doc: 文档工具域的动态权限策略。

    Returns:
        无。

    Raises:
        无。
    """

    web: ExecutionWebPermissions = field(default_factory=ExecutionWebPermissions)
    doc: ExecutionDocPermissions = field(default_factory=ExecutionDocPermissions)


@dataclass(frozen=True)
class ScenePreparationSpec:
    """scene preparation 所需的机械装配说明。

    Args:
        selected_toolsets: 本次执行显式启用的工具集合名。
        execution_permissions: 单次执行的动态权限收窄结果。
        prompt_contributions: 由 Service 提供的动态 prompt 片段。

    Returns:
        无。

    Raises:
        无。
    """

    selected_toolsets: tuple[str, ...] = ()
    execution_permissions: ExecutionPermissions = field(default_factory=ExecutionPermissions)
    prompt_contributions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AcceptedModelSpec:
    """Service 已接受的模型选择规格。

    Args:
        model_name: 当前 scene 生效的模型名。
        temperature: 当前 scene 生效的 temperature。

    Returns:
        无。

    Raises:
        无。
    """

    model_name: str
    temperature: float | None = None


@dataclass(frozen=True)
class AcceptedRuntimeSpec:
    """Service 已接受的运行时快照规格。

    Args:
        runner_running_config: 已接受的 runner 运行配置快照。
        agent_running_config: 已接受的 agent 运行配置快照。

    Returns:
        无。

    Raises:
        无。
    """

    runner_running_config: RunnerRunningConfigSnapshot = field(default_factory=_empty_runner_running_config_snapshot)
    agent_running_config: AgentRunningConfigSnapshot = field(default_factory=_empty_agent_running_config_snapshot)


@dataclass(frozen=True, init=False)
class AcceptedToolConfigSpec:
    """Service 已接受的工具域配置。

    Args:
        toolset_configs: 已接受的通用 toolset 配置快照。

    Returns:
        无。

    Raises:
        无。
    """

    toolset_configs: tuple[ToolsetConfigSnapshot, ...] = field(default_factory=tuple)

    def __init__(self, toolset_configs: tuple[ToolsetConfigSnapshot, ...] = ()) -> None:
        """初始化已接受的工具域配置。

        Args:
            toolset_configs: 已接受的通用 toolset 配置快照。

        Returns:
            无。

        Raises:
            TypeError: 当 toolset 配置值无法序列化为通用快照时抛出。
            ValueError: 当 toolset 名称非法时抛出。
        """

        object.__setattr__(self, "toolset_configs", normalize_toolset_configs(toolset_configs))


@dataclass(frozen=True)
class AcceptedInfrastructureSpec:
    """Service 已接受的基础设施配置。

    Args:
        trace_settings: 已接受的工具追踪配置。
        conversation_memory_settings: 已接受的会话记忆配置。

    Returns:
        无。

    Raises:
        无。
    """

    trace_settings: TraceSettings | None = None
    conversation_memory_settings: ConversationMemorySettings | None = None


@dataclass(frozen=True, init=False)
class AcceptedExecutionSpec:
    """Service 已接受的执行规格。

    这里承载的是 Service 基于 scene 规则、显式请求参数和默认配置完成接受后的
    执行结果。Host 只能消费这些结果并继续机械装配，不能回头重新解释业务语义。

    Args:
        model: 已接受的模型选择规格。
        runtime: 已接受的运行时快照规格。
        tools: 已接受的工具域配置。
        infrastructure: 已接受的基础设施配置。
    """

    model: AcceptedModelSpec
    runtime: AcceptedRuntimeSpec = field(default_factory=AcceptedRuntimeSpec)
    tools: AcceptedToolConfigSpec = field(default_factory=AcceptedToolConfigSpec)
    infrastructure: AcceptedInfrastructureSpec = field(default_factory=AcceptedInfrastructureSpec)

    def __init__(
        self,
        model: AcceptedModelSpec,
        runtime: AcceptedRuntimeSpec | None = None,
        tools: AcceptedToolConfigSpec | None = None,
        infrastructure: AcceptedInfrastructureSpec | None = None,
    ) -> None:
        """初始化已接受执行规格。

        Args:
            model: 已接受的模型选择规格。
            runtime: 已接受的运行时快照规格。
            tools: 已接受的工具域配置。
            infrastructure: 已接受的基础设施配置。

        Returns:
            无。

        Raises:
            无。
        """

        object.__setattr__(self, "model", model)
        object.__setattr__(self, "runtime", runtime or AcceptedRuntimeSpec())
        object.__setattr__(self, "tools", tools or AcceptedToolConfigSpec())
        object.__setattr__(self, "infrastructure", infrastructure or AcceptedInfrastructureSpec())


@dataclass(frozen=True)
class ExecutionHostPolicy:
    """Host 侧生命周期治理策略。

    Args:
        session_key: Host Session 键。
        business_concurrency_lane: 业务并发通道名称。

            该字段仅用于 Service 声明业务并发通道（如 ``write_chapter`` /
            ``sec_download``）；``llm_api`` 属于 Host 自治 lane，由 Host 根据
            ExecutionContract 的调用路径自动叠加，禁止在此字段写入 Host 自治
            lane 名。
        concurrency_acquire_policy: Host 并发 permit 的等待策略。Service 仅
            通过 contracts 层声明“按 Host 默认 / 有限等待 / 无限等待”的意图。
        timeout_ms: 本次执行超时。
        resumable: 是否允许恢复。

    Returns:
        无。

    Raises:
        无。
    """

    session_key: str | None = None
    business_concurrency_lane: str | None = None
    concurrency_acquire_policy: ConcurrencyAcquirePolicy = field(
        default_factory=ConcurrencyAcquirePolicy.use_host_default
    )
    timeout_ms: int | None = None
    resumable: bool = False


@dataclass(frozen=True)
class ReplayHandle:
    """Host 颁发给上层的不透明回放句柄。

    Service 在收到一次 ``run_agent_and_wait_replayable`` 的结果后会持有该
    句柄；当本轮输出脏数据（解析失败、空输出等）需要带历史回放时，把句柄
    塞回新的 ``ExecutionContract.message_inputs.replay_from`` 即可。

    句柄本身**不**承载 message 历史：完整对话历史由 Host 在内部 stash 中
    维护，跨层只暴露 ``handle_id``。这样 contracts 层不会泄漏 engine 内部
    的 ``AgentMessage`` 数据结构，也避免上层误以为可以离线重放。

    Args:
        handle_id: Host 内唯一的句柄 ID，仅在颁发它的 Host 实例生命周期内
            有效；Host 重启 / Session 关闭后即失效。

    Returns:
        无。

    Raises:
        无。
    """

    handle_id: str


@dataclass(frozen=True)
class ExecutionMessageInputs:
    """Service 交给 scene preparation 的当前轮消息输入。

    Args:
        user_message: 当前轮用户输入。
        replay_from: 上一次 ``run_agent_and_wait_replayable`` 颁发的回放
            句柄。仅在 Host.replay_agent_and_wait 路径上使用：Host 会按句柄
            取出原历史，然后把 ``user_message`` 追加在历史末尾再跑一次。
            非 replay 路径必须保持为 ``None``。
        replay_disable_tools: 仅在 replay 路径生效。``True`` 时 Host 透传到
            ``AsyncAgent.run_messages(disable_tools=True)``，强制本次执行
            期间禁用工具调用。该字段是 Service 表达"必须输出文本"意图的
            显式标记，不依赖 toolset 配置达到同效果。

    Returns:
        无。

    Raises:
        无。
    """

    user_message: str | None = None
    replay_from: ReplayHandle | None = None
    replay_disable_tools: bool = False


@dataclass(frozen=True)
class AgentCreateArgs:
    """构造 AsyncAgent/AsyncRunner 所需的完整参数对象。

    这里允许携带少量内部运行配置字段，以避免 Agent 再次理解配置文件结构。

    Args:
        runner_type: Runner 类型。
        model_name: 逻辑模型名。
        max_turns: 最大工具轮次。
        max_context_tokens: 最大上下文长度。
        temperature: 最终 temperature。
        runner_params: Runner 构造参数。
        runner_running_config: Runner 运行时配置。
        agent_running_config: Agent 运行时配置。

    Returns:
        无。

    Raises:
        无。
    """

    runner_type: str
    model_name: str
    max_turns: int | None = None
    max_context_tokens: int | None = None
    temperature: float | None = None
    runner_params: RunnerParams = field(default_factory=_empty_runner_params)
    runner_running_config: RunnerRunningConfigSnapshot = field(default_factory=_empty_runner_running_config_snapshot)
    agent_running_config: AgentRunningConfigSnapshot = field(default_factory=_empty_agent_running_config_snapshot)


@dataclass(frozen=True)
class ExecutionContract:
    """Service 输出给 Host 的单个 Agent 子执行契约。

    Args:
        service_name: 发起该子执行的 Service 名。
        scene_name: 目标 scene 名称。
        host_policy: Host 生命周期治理策略。
        preparation_spec: scene preparation 装配说明。
        message_inputs: 当前轮消息输入。
        accepted_execution_spec: Service 已接受的执行规格。
        execution_options: Service 已接受的通用执行显式参数。该字段对 Host /
            scene preparation 是不透明透传对象，**不参与契约层解释**，也**不参与
            Host 执行路径**——Host 始终以 ``accepted_execution_spec`` 作为执行
            参数来源。此处保留 ``execution_options`` 仅用于审计/调试快照，便于
            从 trace 追溯 Service 原始请求意图；任何 Host 侧的行为差异都应通过
            ``accepted_execution_spec`` 表达，避免快照恢复时出现语义漂移。
        metadata: 宿主侧交付上下文。

    Returns:
        无。

    Raises:
        无。
    """

    service_name: str
    scene_name: str
    host_policy: ExecutionHostPolicy
    preparation_spec: ScenePreparationSpec
    message_inputs: ExecutionMessageInputs
    accepted_execution_spec: AcceptedExecutionSpec
    execution_options: ExecutionOptions | None = None
    metadata: ExecutionDeliveryContext = field(default_factory=_empty_execution_delivery_context)


@dataclass(frozen=True)
class AgentInput:
    """scene preparation 收敛后的最低可执行输入。

    Args:
        system_prompt: 最终 system prompt。
        messages: 最终送模消息。
        tools: 最终工具执行器。
        agent_create_args: 用于构造 Agent 的参数对象。
        session_state: Host Session 下的会话状态快照。
        runtime_limits: 运行限制。
        cancellation_handle: 取消句柄。
        tool_trace_recorder_factory: tool trace recorder 工厂。
        trace_identity: trace 身份元数据。

    Returns:
        无。

    Raises:
        无。
    """

    system_prompt: str
    messages: list[AgentMessage]
    tools: ToolExecutor | None = None
    agent_create_args: AgentCreateArgs = field(default_factory=lambda: AgentCreateArgs(runner_type="", model_name=""))
    session_state: ConversationTurnPersistenceProtocol | None = None
    runtime_limits: AgentRuntimeLimits = field(default_factory=AgentRuntimeLimits)
    cancellation_handle: CancellationToken | None = None
    tool_trace_recorder_factory: ToolTraceRecorderFactory | None = None
    trace_identity: AgentTraceIdentity | None = None


# F0 中立值合同：不包含 Storage、Service 或 provider 实现。


class UsageKindV1(StrEnum):
    """UsageKindV1 的封闭值域。"""

    NOT_OBSERVED = "NOT_OBSERVED"
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


class ProviderLifecycleStateV1(StrEnum):
    """ProviderLifecycleStateV1 的封闭值域。"""

    SEND_INTENT = "SEND_INTENT"
    LOGICAL_PONR_CONSUMED = "LOGICAL_PONR_CONSUMED"
    PROVIDER_IO_ENTERED = "PROVIDER_IO_ENTERED"
    RESPONSE = "RESPONSE"
    DONE = "DONE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    ABORTED = "ABORTED"


class ProviderOperationIdentityStateV1(StrEnum):
    """ProviderOperationIdentityStateV1 的封闭值域。"""

    NOT_OBSERVED = "NOT_OBSERVED"
    OBSERVED = "OBSERVED"
    UNAVAILABLE = "UNAVAILABLE"


class HostInvocationOutcomeV1(StrEnum):
    """HostInvocationOutcomeV1 的封闭值域。"""

    RESULT_COMMITTED = "RESULT_COMMITTED"
    NO_SEND_PROVEN = "NO_SEND_PROVEN"
    HOST_FAILED = "HOST_FAILED"
    HOST_CANCELLED = "HOST_CANCELLED"
    HOST_UNSETTLED = "HOST_UNSETTLED"
    SINK_COMMIT_UNKNOWN = "SINK_COMMIT_UNKNOWN"
    INTEGRITY_QUARANTINED = "INTEGRITY_QUARANTINED"


class NoSendClosedStateV1(StrEnum):
    """NoSendClosedStateV1 的封闭值域。"""

    NO_SEND_CLOSED_UNISSUED = "NO_SEND_CLOSED_UNISSUED"
    NO_SEND_CLOSED = "NO_SEND_CLOSED"


class PriorSendAuthorityStateV1(StrEnum):
    """PriorSendAuthorityStateV1 的封闭值域。"""

    UNISSUED = "UNISSUED"
    ISSUED = "ISSUED"


class NoSendReasonV1(StrEnum):
    """NoSendReasonV1 的封闭值域。"""

    CANCELLED_BEFORE_SEND = "CANCELLED_BEFORE_SEND"
    DEADLINE_BEFORE_SEND = "DEADLINE_BEFORE_SEND"
    POLICY_REJECTED = "POLICY_REJECTED"
    OWNER_CLOSED_BEFORE_SEND = "OWNER_CLOSED_BEFORE_SEND"


class FailureFamilyV1(StrEnum):
    """FailureFamilyV1 的封闭值域。"""

    BUILD_FAILED = "BUILD_FAILED"
    RESULT_REJECTED = "RESULT_REJECTED"
    DEPENDENCY_FAILED = "DEPENDENCY_FAILED"
    AGENT_RESULT_TOO_LARGE = "AGENT_RESULT_TOO_LARGE"
    PROVIDER_FAILED = "PROVIDER_FAILED"
    HOST_RUNTIME_FAILED = "HOST_RUNTIME_FAILED"


class CancelReasonV1(StrEnum):
    """CancelReasonV1 的封闭值域。"""

    USER_CANCELLED = "USER_CANCELLED"
    JOB_CANCELLED = "JOB_CANCELLED"
    HOST_STOPPING = "HOST_STOPPING"
    DEADLINE = "DEADLINE"
    OTHER_CANCELLED = "OTHER_CANCELLED"


class LastProvenPhaseV1(StrEnum):
    """LastProvenPhaseV1 的封闭值域。"""

    HOLD_COMMITTED = "HOLD_COMMITTED"
    AUTHORITY_ISSUED = "AUTHORITY_ISSUED"
    SEND_INTENT = "SEND_INTENT"
    LOGICAL_PONR_CONSUMED = "LOGICAL_PONR_CONSUMED"
    PROVIDER_IO_ENTERED = "PROVIDER_IO_ENTERED"
    RESPONSE = "RESPONSE"
    UNKNOWN = "UNKNOWN"


class UncertaintyV1(StrEnum):
    """UncertaintyV1 的封闭值域。"""

    MISSING_RECEIPT = "MISSING_RECEIPT"
    OWNER_LOST = "OWNER_LOST"
    TIMEOUT = "TIMEOUT"
    IO_UNKNOWN = "IO_UNKNOWN"
    STORAGE_UNKNOWN = "STORAGE_UNKNOWN"


class PendingOperationV1(StrEnum):
    """PendingOperationV1 的封闭值域。"""

    COMMIT = "COMMIT"
    READBACK = "READBACK"


class PendingReasonV1(StrEnum):
    """PendingReasonV1 的封闭值域。"""

    ACK_LOSS = "ACK_LOSS"
    TRANSPORT_UNAVAILABLE = "TRANSPORT_UNAVAILABLE"
    READBACK_UNAVAILABLE = "READBACK_UNAVAILABLE"
    COMMIT_NOT_CONFIRMED = "COMMIT_NOT_CONFIRMED"


class ObservedSinkStateV1(StrEnum):
    """ObservedSinkStateV1 的封闭值域。"""

    UNKNOWN = "UNKNOWN"
    ABSENT = "ABSENT"
    UNREADABLE = "UNREADABLE"


class QuarantineConflictV1(StrEnum):
    """QuarantineConflictV1 的封闭值域。"""

    IDENTITY = "IDENTITY"
    SCHEMA = "SCHEMA"
    CONTENT_HASH = "CONTENT_HASH"
    AUTHORITY = "AUTHORITY"
    RECEIPT_HISTORY = "RECEIPT_HISTORY"
    UNTRUSTED_BYTES = "UNTRUSTED_BYTES"


class ProviderObservationReasonV1(StrEnum):
    """ProviderObservationReasonV1 的封闭值域。"""

    CONSUMED_NO_IO = "CONSUMED_NO_IO"


_F0_I63_MAX = 9223372036854775807
_F0_TIME_MAX = 253402300799999999
_F0_V32_MAX = 2147483647
_F0_DOCUMENT_LIMIT = 65536
# 仅是四字段/三字段 projection 的推导解析容量；准入上限仍作用于 inner body。
_F0_DOCUMENT_TRANSPORT_LIMIT = 4 * ((_F0_DOCUMENT_LIMIT + 2) // 3) + 6 * 96 + 256
_F0_ENVELOPE_LIMIT = 131072
_F0_ACK_LIMIT = 16384
_F0_RECEIPT_LIMIT = 8192
_F0_USAGE_LIMIT = 4096
_F0_SET_LIMIT = 61440
_F0_PROOF_LIMIT = 4096
_F0_PROVIDER_LIMIT = 8192
_F0_APPEND_LIMIT = 32768
_F0_MAX_ENTRIES = 5
_F0_TIMEOUT_MAX = 600000
_F0_HASH_PATTERN = re.compile(r"[0-9a-f]{64}", re.ASCII)
_F0_UUID_PATTERN = re.compile(r"[0-9a-f]{32}", re.ASCII)
_F0_CODE_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,95}", re.ASCII)
_F0_PROVIDER_SCHEMA = "dayu.agent.provider-observation"
_F0_RESULT_TOO_LARGE = "AGENT_RESULT_TOO_LARGE"
_F0_RESULT_TOO_LARGE_MESSAGE = "Result exceeds the admitted byte bound"


def _f0_text(value: str, *, minimum: int, maximum: int, trim: bool = False) -> str:
    """检查规范文本且不修正输入。

    Args:
        value: 原始文本。
        minimum: UTF8 最少字节。
        maximum: UTF8 最多字节。
        trim: 是否拒绝首尾空白。

    Returns:
        原始文本。

    Raises:
        ValueError: 类型、NFC、UTF8、NUL 或长度不合法。
    """
    if type(value) is not str or unicodedata.normalize("NFC", value) != value or "\x00" in value:
        raise ValueError("Invalid F0 text")
    try:
        size = len(value.encode("utf-8", errors="strict"))
    except UnicodeError as error:
        raise ValueError("Invalid F0 UTF8") from error
    if not minimum <= size <= maximum or (trim and value.strip() != value):
        raise ValueError("Invalid F0 text bound")
    return value


def _f0_read_text(value: CanonicalValue) -> str:
    """提取 exact 字符串。

    Args:
        value: 规范节点。

    Returns:
        原始字符串。

    Raises:
        ValueError: 节点不是字符串。
    """
    if type(value) is not str:
        raise ValueError("Expected F0 string")
    return value


def _f0_run(value: str) -> str:
    """检查 Host run 标量。

    Args:
        value: Run 文本。

    Returns:
        原值。

    Raises:
        ValueError: 字符、字节或空白边界不满足。
    """
    result = _f0_text(value, minimum=1, maximum=256, trim=True)
    if len(result) > 256:
        raise ValueError("Invalid run character count")
    return result


def _f0_hash(value: str) -> str:
    """检查 lowercase SHA256 标量。

    Args:
        value: 哈希文本。

    Returns:
        原值，不代表授权或事实已验证。

    Raises:
        ValueError: 类型或格式错误。
    """
    if type(value) is not str or _F0_HASH_PATTERN.fullmatch(value) is None:
        raise ValueError("Invalid SHA256")
    return value


def _f0_uuid(value: UUID) -> str:
    """投影 exact UUID 为规范 JSON 文本。

    Args:
        value: UUID。

    Returns:
        无连字符小写十六进制。

    Raises:
        ValueError: 输入不是 exact UUID。
    """
    if type(value) is not UUID:
        raise ValueError("Expected exact UUID")
    return value.hex


def _f0_read_uuid(value: CanonicalValue) -> UUID:
    """从严格32位 lowerhex 还原 UUID。

    Args:
        value: JSON 节点。

    Returns:
        UUID 值。

    Raises:
        ValueError: 格式或往返不一致。
    """
    text = _f0_read_text(value)
    if _F0_UUID_PATTERN.fullmatch(text) is None:
        raise ValueError("Invalid canonical UUID")
    result = UUID(hex=text)
    if result.hex != text:
        raise ValueError("UUID roundtrip mismatch")
    return result


def _f0_integer(value: int, *, minimum: int = 0, maximum: int = _F0_I63_MAX) -> CanonicalInteger:
    """编码有界 exact integer，拒绝 bool。

    Args:
        value: 原始整数。
        minimum: 下界。
        maximum: 上界。

    Returns:
        规范整数节点。

    Raises:
        ValueError: 类型或边界错误。
    """
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid bounded F0 integer")
    return CanonicalInteger(str(value))


def _f0_read_integer(value: CanonicalValue, *, minimum: int = 0, maximum: int = _F0_I63_MAX) -> int:
    """词法限界后读取整数。

    Args:
        value: 规范节点。
        minimum: 下界。
        maximum: 上界。

    Returns:
        有界整数。

    Raises:
        ValueError: 类型或边界错误。
    """
    return require_bounded_integer(value, minimum=minimum, maximum=maximum)


def _f0_b64(value: bytes, *, maximum: int, minimum: int = 1) -> str:
    """投影有界 bytes 为标准 Base64。

    Args:
        value: 原始字节。
        maximum: 字节上界。
        minimum: 字节下界。

    Returns:
        带标准 padding 的 ASCII 文本。

    Raises:
        ValueError: 类型或长度错误。
    """
    if type(value) is not bytes or not minimum <= len(value) <= maximum:
        raise ValueError("Invalid F0 bytes bound")
    return base64.b64encode(value).decode("ascii")


def _f0_read_b64(value: CanonicalValue, *, maximum: int, minimum: int = 1) -> bytes:
    """拒绝非标准或非最短 Base64 表示。

    Args:
        value: 规范节点。
        maximum: 解码字节上界。
        minimum: 解码字节下界。

    Returns:
        原始 bytes。

    Raises:
        ValueError: 编码、往返或长度错误。
    """
    text = _f0_read_text(value)
    if len(text) > 4 * ((maximum + 2) // 3):
        raise ValueError("Base64 exceeds decoded bound")
    try:
        decoded = base64.b64decode(text, validate=True)
    except (ValueError, UnicodeError, binascii.Error) as error:
        raise ValueError("Invalid Base64") from error
    if _f0_b64(decoded, maximum=maximum, minimum=minimum) != text:
        raise ValueError("Noncanonical Base64")
    return decoded


def _f0_record(fields: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """将代码中显式构造的字段按 UTF8 排序。

    Args:
        fields: 已声明的具名字段；不用于重排外来输入。

    Returns:
        规范 record。

    Raises:
        ValueError: 重复或非法字段。
    """
    return CanonicalRecord(tuple(sorted(fields, key=lambda entry: entry[0].encode("utf-8"))))


def _f0_fields(value: CanonicalValue, keys: tuple[str, ...]) -> dict[str, CanonicalValue]:
    """验证闭合键集后提取字段。

    Args:
        value: 已严格解析的节点。
        keys: 唯一允许的完整键集。

    Returns:
        精确字段映射。

    Raises:
        ValueError: 缺失、多余、重复或 record 类型错误。
    """
    return dict(require_record_keys(value, tuple(sorted(keys, key=lambda key: key.encode("utf-8")))).entries)


def _f0_domain_hash(domain: str, raw: bytes) -> str:
    """计算具名合同域的 SHA256；不实现 Storage H4。

    Args:
        domain: 调用点显式固定的域。
        raw: 完整规范字节。

    Returns:
        域、一个 NUL、完整字节的哈希。

    Raises:
        UnicodeError: 域不是 ASCII。
    """
    return hashlib.sha256(domain.encode("ascii") + b"\x00" + raw).hexdigest()


def _f0_equal(actual: str, expected: str) -> None:
    """拒绝哈希或身份摘要不一致。

    Args:
        actual: 提供的原始摘要。
        expected: 从完整输入独立重算的摘要。

    Returns:
        无。

    Raises:
        ValueError: 摘要格式或值不匹配。
    """
    if _f0_hash(actual) != expected:
        raise ValueError("F0 hash or identity mismatch")


def _f0_enum_usage_kind_v1(value: UsageKindV1) -> str:
    """验证 UsageKindV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not UsageKindV1:
        raise ValueError("Expected UsageKindV1")
    return value.value


def _f0_enum_provider_lifecycle_state_v1(value: ProviderLifecycleStateV1) -> str:
    """验证 ProviderLifecycleStateV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not ProviderLifecycleStateV1:
        raise ValueError("Expected ProviderLifecycleStateV1")
    return value.value


def _f0_enum_provider_operation_identity_state_v1(value: ProviderOperationIdentityStateV1) -> str:
    """验证 ProviderOperationIdentityStateV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not ProviderOperationIdentityStateV1:
        raise ValueError("Expected ProviderOperationIdentityStateV1")
    return value.value


def _f0_enum_host_invocation_outcome_v1(value: HostInvocationOutcomeV1) -> str:
    """验证 HostInvocationOutcomeV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not HostInvocationOutcomeV1:
        raise ValueError("Expected HostInvocationOutcomeV1")
    return value.value


def _f0_enum_no_send_closed_state_v1(value: NoSendClosedStateV1) -> str:
    """验证 NoSendClosedStateV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not NoSendClosedStateV1:
        raise ValueError("Expected NoSendClosedStateV1")
    return value.value


def _f0_enum_prior_send_authority_state_v1(value: PriorSendAuthorityStateV1) -> str:
    """验证 PriorSendAuthorityStateV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not PriorSendAuthorityStateV1:
        raise ValueError("Expected PriorSendAuthorityStateV1")
    return value.value


def _f0_enum_no_send_reason_v1(value: NoSendReasonV1) -> str:
    """验证 NoSendReasonV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not NoSendReasonV1:
        raise ValueError("Expected NoSendReasonV1")
    return value.value


def _f0_enum_failure_family_v1(value: FailureFamilyV1) -> str:
    """验证 FailureFamilyV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not FailureFamilyV1:
        raise ValueError("Expected FailureFamilyV1")
    return value.value


def _f0_enum_cancel_reason_v1(value: CancelReasonV1) -> str:
    """验证 CancelReasonV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not CancelReasonV1:
        raise ValueError("Expected CancelReasonV1")
    return value.value


def _f0_enum_last_proven_phase_v1(value: LastProvenPhaseV1) -> str:
    """验证 LastProvenPhaseV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not LastProvenPhaseV1:
        raise ValueError("Expected LastProvenPhaseV1")
    return value.value


def _f0_enum_uncertainty_v1(value: UncertaintyV1) -> str:
    """验证 UncertaintyV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not UncertaintyV1:
        raise ValueError("Expected UncertaintyV1")
    return value.value


def _f0_enum_pending_operation_v1(value: PendingOperationV1) -> str:
    """验证 PendingOperationV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not PendingOperationV1:
        raise ValueError("Expected PendingOperationV1")
    return value.value


def _f0_enum_pending_reason_v1(value: PendingReasonV1) -> str:
    """验证 PendingReasonV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not PendingReasonV1:
        raise ValueError("Expected PendingReasonV1")
    return value.value


def _f0_enum_observed_sink_state_v1(value: ObservedSinkStateV1) -> str:
    """验证 ObservedSinkStateV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not ObservedSinkStateV1:
        raise ValueError("Expected ObservedSinkStateV1")
    return value.value


def _f0_enum_quarantine_conflict_v1(value: QuarantineConflictV1) -> str:
    """验证 QuarantineConflictV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not QuarantineConflictV1:
        raise ValueError("Expected QuarantineConflictV1")
    return value.value


def _f0_enum_provider_observation_reason_v1(value: ProviderObservationReasonV1) -> str:
    """验证 ProviderObservationReasonV1 的 exact 枚举类型。

    Args:
        value: 声明的枚举值。

    Returns:
        已登记字符串。

    Raises:
        ValueError: 输入不是该枚举。
    """
    if type(value) is not ProviderObservationReasonV1:
        raise ValueError("Expected ProviderObservationReasonV1")
    return value.value


def _f0_code(value: str) -> str:
    """验证诊断 code。

    Args:
        value: 原始 code。

    Returns:
        原值。

    Raises:
        ValueError: 非法 code。
    """
    if type(value) is not str or _F0_CODE_PATTERN.fullmatch(value) is None:
        raise ValueError("Invalid F0 code")
    return value


@dataclass(frozen=True, slots=True)
class NativeDocumentV1:
    """NativeDocumentV1 的不可变具名合同；构造时校验全部字段。"""

    schema_name: str
    schema_version: int
    canonical_bytes: bytes
    sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_native_document_v1(self)


def _node_native_document_v1(value: NativeDocumentV1) -> CanonicalRecord:
    """构造 NativeDocumentV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not NativeDocumentV1:
        raise ValueError("Expected exact NativeDocumentV1")
    result = _f0_record(
        (
            ("schema_name", _f0_text(value.schema_name, minimum=1, maximum=96, trim=True)),
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=_F0_V32_MAX)),
            ("canonical_bytes", _f0_b64(value.canonical_bytes, maximum=_F0_DOCUMENT_LIMIT)),
            ("sha256", _f0_hash(value.sha256)),
        )
    )
    _validate_native_document_v1(value)
    return result


def _parse_native_document_v1_node(value: CanonicalValue) -> NativeDocumentV1:
    """从闭合键集还原 NativeDocumentV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_name",
            "schema_version",
            "canonical_bytes",
            "sha256",
        ),
    )
    return NativeDocumentV1(
        schema_name=_f0_text(_f0_read_text(fields["schema_name"]), minimum=1, maximum=96, trim=True),
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=_F0_V32_MAX),
        canonical_bytes=_f0_read_b64(fields["canonical_bytes"], maximum=_F0_DOCUMENT_LIMIT),
        sha256=_f0_hash(_f0_read_text(fields["sha256"])),
    )


def encode_native_document_v1(value: NativeDocumentV1) -> bytes:
    """编码 NativeDocumentV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_native_document_v1(value), max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT)


def parse_native_document_v1(raw: bytes) -> NativeDocumentV1:
    """严格读取 NativeDocumentV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_native_document_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT))


def hash_native_document_v1(value: NativeDocumentV1) -> str:
    """计算完整 NativeDocumentV1 的独立域哈希。

    Args:
        value: 已校验具名值。

    Returns:
        规范域哈希。

    Raises:
        ValueError: 值非法或编码超界。
    """
    return _f0_domain_hash("dayu.agent.payload-transport/v1", encode_native_document_v1(value))


@dataclass(frozen=True, slots=True)
class SinkKeyInputV1:
    """SinkKeyInputV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_sink_key_input_v1(self)


def _node_sink_key_input_v1(value: SinkKeyInputV1) -> CanonicalRecord:
    """构造 SinkKeyInputV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not SinkKeyInputV1:
        raise ValueError("Expected exact SinkKeyInputV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
        )
    )
    return result


def _parse_sink_key_input_v1_node(value: CanonicalValue) -> SinkKeyInputV1:
    """从闭合键集还原 SinkKeyInputV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
        ),
    )
    return SinkKeyInputV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
    )


def encode_sink_key_input_v1(value: SinkKeyInputV1) -> bytes:
    """编码 SinkKeyInputV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_sink_key_input_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_sink_key_input_v1(raw: bytes) -> SinkKeyInputV1:
    """严格读取 SinkKeyInputV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_sink_key_input_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


def hash_sink_key_input_v1(value: SinkKeyInputV1) -> str:
    """计算完整 SinkKeyInputV1 的独立域哈希。

    Args:
        value: 已校验具名值。

    Returns:
        规范域哈希。

    Raises:
        ValueError: 值非法或编码超界。
    """
    return _f0_domain_hash("dayu.agent.sink-key/v1", encode_sink_key_input_v1(value))


@dataclass(frozen=True, slots=True)
class ProviderSendAuthorityV1:
    """ProviderSendAuthorityV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    correlation_id: UUID
    reserved_host_run_id: str
    send_authority_id: UUID
    send_authority_fence: int
    send_authority_expires_at_utc_us: int
    start_dispatch_version: int
    transaction_now_utc_us: int
    sink_key_sha256: str
    binding_fingerprint: str
    authority_fingerprint: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_provider_send_authority_v1(self)


def _node_provider_send_authority_v1(value: ProviderSendAuthorityV1) -> CanonicalRecord:
    """构造 ProviderSendAuthorityV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not ProviderSendAuthorityV1:
        raise ValueError("Expected exact ProviderSendAuthorityV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("send_authority_id", _f0_uuid(value.send_authority_id)),
            ("send_authority_fence", _f0_integer(value.send_authority_fence, minimum=1)),
            (
                "send_authority_expires_at_utc_us",
                _f0_integer(value.send_authority_expires_at_utc_us, maximum=_F0_TIME_MAX),
            ),
            ("start_dispatch_version", _f0_integer(value.start_dispatch_version, maximum=0)),
            ("transaction_now_utc_us", _f0_integer(value.transaction_now_utc_us, maximum=_F0_TIME_MAX)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("binding_fingerprint", _f0_hash(value.binding_fingerprint)),
            ("authority_fingerprint", _f0_hash(value.authority_fingerprint)),
        )
    )
    _validate_provider_send_authority_v1(value)
    return result


def _parse_provider_send_authority_v1_node(value: CanonicalValue) -> ProviderSendAuthorityV1:
    """从闭合键集还原 ProviderSendAuthorityV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "correlation_id",
            "reserved_host_run_id",
            "send_authority_id",
            "send_authority_fence",
            "send_authority_expires_at_utc_us",
            "start_dispatch_version",
            "transaction_now_utc_us",
            "sink_key_sha256",
            "binding_fingerprint",
            "authority_fingerprint",
        ),
    )
    return ProviderSendAuthorityV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        send_authority_id=_f0_read_uuid(fields["send_authority_id"]),
        send_authority_fence=_f0_read_integer(fields["send_authority_fence"], minimum=1),
        send_authority_expires_at_utc_us=_f0_read_integer(
            fields["send_authority_expires_at_utc_us"], maximum=_F0_TIME_MAX
        ),
        start_dispatch_version=_f0_read_integer(fields["start_dispatch_version"], maximum=0),
        transaction_now_utc_us=_f0_read_integer(fields["transaction_now_utc_us"], maximum=_F0_TIME_MAX),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        binding_fingerprint=_f0_hash(_f0_read_text(fields["binding_fingerprint"])),
        authority_fingerprint=_f0_hash(_f0_read_text(fields["authority_fingerprint"])),
    )


def encode_provider_send_authority_v1(value: ProviderSendAuthorityV1) -> bytes:
    """编码 ProviderSendAuthorityV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_provider_send_authority_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_provider_send_authority_v1(raw: bytes) -> ProviderSendAuthorityV1:
    """严格读取 ProviderSendAuthorityV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_provider_send_authority_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class BoundAgentSendAuthorityRequestV1:
    """BoundAgentSendAuthorityRequestV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    correlation_id: UUID
    reserved_host_run_id: str
    invocation_id: UUID
    invocation_version: int
    sink_key_sha256: str
    binding_fingerprint: str
    host_timeout_ms: int

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_bound_agent_send_authority_request_v1(self)


def _node_bound_agent_send_authority_request_v1(value: BoundAgentSendAuthorityRequestV1) -> CanonicalRecord:
    """构造 BoundAgentSendAuthorityRequestV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not BoundAgentSendAuthorityRequestV1:
        raise ValueError("Expected exact BoundAgentSendAuthorityRequestV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("invocation_id", _f0_uuid(value.invocation_id)),
            ("invocation_version", _f0_integer(value.invocation_version, minimum=1)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("binding_fingerprint", _f0_hash(value.binding_fingerprint)),
            ("host_timeout_ms", _f0_integer(value.host_timeout_ms, minimum=1, maximum=_F0_TIMEOUT_MAX)),
        )
    )
    return result


def _parse_bound_agent_send_authority_request_v1_node(value: CanonicalValue) -> BoundAgentSendAuthorityRequestV1:
    """从闭合键集还原 BoundAgentSendAuthorityRequestV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "correlation_id",
            "reserved_host_run_id",
            "invocation_id",
            "invocation_version",
            "sink_key_sha256",
            "binding_fingerprint",
            "host_timeout_ms",
        ),
    )
    return BoundAgentSendAuthorityRequestV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        invocation_id=_f0_read_uuid(fields["invocation_id"]),
        invocation_version=_f0_read_integer(fields["invocation_version"], minimum=1),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        binding_fingerprint=_f0_hash(_f0_read_text(fields["binding_fingerprint"])),
        host_timeout_ms=_f0_read_integer(fields["host_timeout_ms"], minimum=1, maximum=_F0_TIMEOUT_MAX),
    )


def encode_bound_agent_send_authority_request_v1(value: BoundAgentSendAuthorityRequestV1) -> bytes:
    """编码 BoundAgentSendAuthorityRequestV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_bound_agent_send_authority_request_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_bound_agent_send_authority_request_v1(raw: bytes) -> BoundAgentSendAuthorityRequestV1:
    """严格读取 BoundAgentSendAuthorityRequestV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_bound_agent_send_authority_request_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class OutcomeIdentityV1:
    """OutcomeIdentityV1 的不可变具名合同；构造时校验全部字段。"""

    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    sink_key_sha256: str
    original_attempt_id: UUID
    original_fence: int
    original_token_sha256: str
    initial_completing_attempt_id: UUID
    initial_completing_fence: int
    initial_completing_token_sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_outcome_identity_v1(self)


def _node_outcome_identity_v1(value: OutcomeIdentityV1) -> CanonicalRecord:
    """构造 OutcomeIdentityV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not OutcomeIdentityV1:
        raise ValueError("Expected exact OutcomeIdentityV1")
    result = _f0_record(
        (
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
            ("original_fence", _f0_integer(value.original_fence, minimum=1)),
            ("original_token_sha256", _f0_hash(value.original_token_sha256)),
            ("initial_completing_attempt_id", _f0_uuid(value.initial_completing_attempt_id)),
            ("initial_completing_fence", _f0_integer(value.initial_completing_fence, minimum=1)),
            ("initial_completing_token_sha256", _f0_hash(value.initial_completing_token_sha256)),
        )
    )
    _validate_outcome_identity_v1(value)
    return result


def _parse_outcome_identity_v1_node(value: CanonicalValue) -> OutcomeIdentityV1:
    """从闭合键集还原 OutcomeIdentityV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "sink_key_sha256",
            "original_attempt_id",
            "original_fence",
            "original_token_sha256",
            "initial_completing_attempt_id",
            "initial_completing_fence",
            "initial_completing_token_sha256",
        ),
    )
    return OutcomeIdentityV1(
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        original_attempt_id=_f0_read_uuid(fields["original_attempt_id"]),
        original_fence=_f0_read_integer(fields["original_fence"], minimum=1),
        original_token_sha256=_f0_hash(_f0_read_text(fields["original_token_sha256"])),
        initial_completing_attempt_id=_f0_read_uuid(fields["initial_completing_attempt_id"]),
        initial_completing_fence=_f0_read_integer(fields["initial_completing_fence"], minimum=1),
        initial_completing_token_sha256=_f0_hash(_f0_read_text(fields["initial_completing_token_sha256"])),
    )


def encode_outcome_identity_v1(value: OutcomeIdentityV1) -> bytes:
    """编码 OutcomeIdentityV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_outcome_identity_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_outcome_identity_v1(raw: bytes) -> OutcomeIdentityV1:
    """严格读取 OutcomeIdentityV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_outcome_identity_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class UsageObservationV1:
    """UsageObservationV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    kind: UsageKindV1
    uncached_input_tokens: int | None
    cached_read_input_tokens: int | None
    cache_creation_input_tokens: int | None
    ordinary_output_tokens: int | None
    reasoning_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_usage_observation_v1(self)


def _node_usage_observation_v1(value: UsageObservationV1) -> CanonicalRecord:
    """构造 UsageObservationV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not UsageObservationV1:
        raise ValueError("Expected exact UsageObservationV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("kind", _f0_enum_usage_kind_v1(value.kind)),
            (
                "uncached_input_tokens",
                None if value.uncached_input_tokens is None else _f0_integer(value.uncached_input_tokens),
            ),
            (
                "cached_read_input_tokens",
                None if value.cached_read_input_tokens is None else _f0_integer(value.cached_read_input_tokens),
            ),
            (
                "cache_creation_input_tokens",
                None if value.cache_creation_input_tokens is None else _f0_integer(value.cache_creation_input_tokens),
            ),
            (
                "ordinary_output_tokens",
                None if value.ordinary_output_tokens is None else _f0_integer(value.ordinary_output_tokens),
            ),
            ("reasoning_tokens", None if value.reasoning_tokens is None else _f0_integer(value.reasoning_tokens)),
            ("input_tokens", None if value.input_tokens is None else _f0_integer(value.input_tokens)),
            ("output_tokens", None if value.output_tokens is None else _f0_integer(value.output_tokens)),
            ("total_tokens", None if value.total_tokens is None else _f0_integer(value.total_tokens)),
        )
    )
    _validate_usage_observation_v1(value)
    return result


def _parse_usage_observation_v1_node(value: CanonicalValue) -> UsageObservationV1:
    """从闭合键集还原 UsageObservationV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "kind",
            "uncached_input_tokens",
            "cached_read_input_tokens",
            "cache_creation_input_tokens",
            "ordinary_output_tokens",
            "reasoning_tokens",
            "input_tokens",
            "output_tokens",
            "total_tokens",
        ),
    )
    return UsageObservationV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        kind=UsageKindV1(_f0_read_text(fields["kind"])),
        uncached_input_tokens=(
            None if fields["uncached_input_tokens"] is None else _f0_read_integer(fields["uncached_input_tokens"])
        ),
        cached_read_input_tokens=(
            None if fields["cached_read_input_tokens"] is None else _f0_read_integer(fields["cached_read_input_tokens"])
        ),
        cache_creation_input_tokens=(
            None
            if fields["cache_creation_input_tokens"] is None
            else _f0_read_integer(fields["cache_creation_input_tokens"])
        ),
        ordinary_output_tokens=(
            None if fields["ordinary_output_tokens"] is None else _f0_read_integer(fields["ordinary_output_tokens"])
        ),
        reasoning_tokens=None if fields["reasoning_tokens"] is None else _f0_read_integer(fields["reasoning_tokens"]),
        input_tokens=None if fields["input_tokens"] is None else _f0_read_integer(fields["input_tokens"]),
        output_tokens=None if fields["output_tokens"] is None else _f0_read_integer(fields["output_tokens"]),
        total_tokens=None if fields["total_tokens"] is None else _f0_read_integer(fields["total_tokens"]),
    )


def encode_usage_observation_v1(value: UsageObservationV1) -> bytes:
    """编码 UsageObservationV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_usage_observation_v1(value), max_bytes=_F0_USAGE_LIMIT)


def parse_usage_observation_v1(raw: bytes) -> UsageObservationV1:
    """严格读取 UsageObservationV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_usage_observation_v1_node(parse_canonical_json(raw, max_bytes=_F0_USAGE_LIMIT))


def hash_usage_observation_v1(value: UsageObservationV1) -> str:
    """计算完整 UsageObservationV1 的独立域哈希。

    Args:
        value: 已校验具名值。

    Returns:
        规范域哈希。

    Raises:
        ValueError: 值非法或编码超界。
    """
    return _f0_domain_hash("dayu.agent.provider-usage/v1", encode_usage_observation_v1(value))


@dataclass(frozen=True, slots=True)
class RunProviderReceiptV1:
    """RunProviderReceiptV1 的不可变具名合同；构造时校验全部字段。"""

    run_id: str
    request_ordinal: int
    lifecycle_state: ProviderLifecycleStateV1
    route_sha256: str | None
    model_sha256: str | None
    account_sha256: str | None
    provider_request_id: str | None
    usage_observation_bytes: bytes
    usage_observation_sha256: str
    occurred_at_utc_us: int

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_run_provider_receipt_v1(self)


def _node_run_provider_receipt_v1(value: RunProviderReceiptV1) -> CanonicalRecord:
    """构造 RunProviderReceiptV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not RunProviderReceiptV1:
        raise ValueError("Expected exact RunProviderReceiptV1")
    result = _f0_record(
        (
            ("schema_version", CanonicalInteger("1")),
            ("run_id", _f0_run(value.run_id)),
            ("request_ordinal", _f0_integer(value.request_ordinal, maximum=0)),
            ("lifecycle_state", _f0_enum_provider_lifecycle_state_v1(value.lifecycle_state)),
            ("route_sha256", None if value.route_sha256 is None else _f0_hash(value.route_sha256)),
            ("model_sha256", None if value.model_sha256 is None else _f0_hash(value.model_sha256)),
            ("account_sha256", None if value.account_sha256 is None else _f0_hash(value.account_sha256)),
            (
                "provider_request_id",
                (
                    None
                    if value.provider_request_id is None
                    else _f0_text(value.provider_request_id, minimum=1, maximum=160)
                ),
            ),
            ("usage_observation_bytes", _f0_b64(value.usage_observation_bytes, maximum=_F0_USAGE_LIMIT)),
            ("usage_observation_sha256", _f0_hash(value.usage_observation_sha256)),
            ("occurred_at_utc_us", _f0_integer(value.occurred_at_utc_us, maximum=_F0_TIME_MAX)),
        )
    )
    _validate_run_provider_receipt_v1(value)
    return result


def _parse_run_provider_receipt_v1_node(value: CanonicalValue) -> RunProviderReceiptV1:
    """从闭合键集还原 RunProviderReceiptV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "run_id",
            "request_ordinal",
            "lifecycle_state",
            "route_sha256",
            "model_sha256",
            "account_sha256",
            "provider_request_id",
            "usage_observation_bytes",
            "usage_observation_sha256",
            "occurred_at_utc_us",
        ),
    )
    _f0_read_integer(fields["schema_version"], minimum=1, maximum=1)
    return RunProviderReceiptV1(
        run_id=_f0_run(_f0_read_text(fields["run_id"])),
        request_ordinal=_f0_read_integer(fields["request_ordinal"], maximum=0),
        lifecycle_state=ProviderLifecycleStateV1(_f0_read_text(fields["lifecycle_state"])),
        route_sha256=None if fields["route_sha256"] is None else _f0_hash(_f0_read_text(fields["route_sha256"])),
        model_sha256=None if fields["model_sha256"] is None else _f0_hash(_f0_read_text(fields["model_sha256"])),
        account_sha256=None if fields["account_sha256"] is None else _f0_hash(_f0_read_text(fields["account_sha256"])),
        provider_request_id=(
            None
            if fields["provider_request_id"] is None
            else _f0_text(_f0_read_text(fields["provider_request_id"]), minimum=1, maximum=160)
        ),
        usage_observation_bytes=_f0_read_b64(fields["usage_observation_bytes"], maximum=_F0_USAGE_LIMIT),
        usage_observation_sha256=_f0_hash(_f0_read_text(fields["usage_observation_sha256"])),
        occurred_at_utc_us=_f0_read_integer(fields["occurred_at_utc_us"], maximum=_F0_TIME_MAX),
    )


def encode_run_provider_receipt_v1(value: RunProviderReceiptV1) -> bytes:
    """编码 RunProviderReceiptV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_run_provider_receipt_v1(value), max_bytes=_F0_RECEIPT_LIMIT)


def parse_run_provider_receipt_v1(raw: bytes) -> RunProviderReceiptV1:
    """严格读取 RunProviderReceiptV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_run_provider_receipt_v1_node(parse_canonical_json(raw, max_bytes=_F0_RECEIPT_LIMIT))


def hash_run_provider_receipt_v1(value: RunProviderReceiptV1) -> str:
    """计算完整 RunProviderReceiptV1 的独立域哈希。

    Args:
        value: 已校验具名值。

    Returns:
        规范域哈希。

    Raises:
        ValueError: 值非法或编码超界。
    """
    return _f0_domain_hash("dayu.agent.provider-receipt/v1", encode_run_provider_receipt_v1(value))


@dataclass(frozen=True, slots=True)
class ReceiptEntryV1:
    """ReceiptEntryV1 的不可变具名合同；构造时校验全部字段。"""

    lifecycle_ordinal: int
    request_fingerprint: str
    provider_operation_identity_state: ProviderOperationIdentityStateV1
    provider_operation_identity_sha256: str
    receipt: RunProviderReceiptV1
    receipt_sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_receipt_entry_v1(self)


def _node_receipt_entry_v1(value: ReceiptEntryV1) -> CanonicalRecord:
    """构造 ReceiptEntryV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not ReceiptEntryV1:
        raise ValueError("Expected exact ReceiptEntryV1")
    result = _f0_record(
        (
            ("lifecycle_ordinal", _f0_integer(value.lifecycle_ordinal, maximum=4)),
            ("request_fingerprint", _f0_hash(value.request_fingerprint)),
            (
                "provider_operation_identity_state",
                _f0_enum_provider_operation_identity_state_v1(value.provider_operation_identity_state),
            ),
            ("provider_operation_identity_sha256", _f0_hash(value.provider_operation_identity_sha256)),
            ("receipt", _node_run_provider_receipt_v1(value.receipt)),
            ("receipt_sha256", _f0_hash(value.receipt_sha256)),
        )
    )
    _validate_receipt_entry_v1(value)
    return result


def _parse_receipt_entry_v1_node(value: CanonicalValue) -> ReceiptEntryV1:
    """从闭合键集还原 ReceiptEntryV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "lifecycle_ordinal",
            "request_fingerprint",
            "provider_operation_identity_state",
            "provider_operation_identity_sha256",
            "receipt",
            "receipt_sha256",
        ),
    )
    return ReceiptEntryV1(
        lifecycle_ordinal=_f0_read_integer(fields["lifecycle_ordinal"], maximum=4),
        request_fingerprint=_f0_hash(_f0_read_text(fields["request_fingerprint"])),
        provider_operation_identity_state=ProviderOperationIdentityStateV1(
            _f0_read_text(fields["provider_operation_identity_state"])
        ),
        provider_operation_identity_sha256=_f0_hash(_f0_read_text(fields["provider_operation_identity_sha256"])),
        receipt=_parse_run_provider_receipt_v1_node(fields["receipt"]),
        receipt_sha256=_f0_hash(_f0_read_text(fields["receipt_sha256"])),
    )


def encode_receipt_entry_v1(value: ReceiptEntryV1) -> bytes:
    """编码 ReceiptEntryV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_receipt_entry_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_receipt_entry_v1(raw: bytes) -> ReceiptEntryV1:
    """严格读取 ReceiptEntryV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_receipt_entry_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class ReceiptSetV1:
    """ReceiptSetV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    original_attempt_id: UUID
    sink_key_sha256: str
    entries: tuple[ReceiptEntryV1, ...]

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_receipt_set_v1(self)


def _node_receipt_set_v1(value: ReceiptSetV1) -> CanonicalRecord:
    """构造 ReceiptSetV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not ReceiptSetV1:
        raise ValueError("Expected exact ReceiptSetV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("entries", _receipt_entries_node(value.entries)),
        )
    )
    _validate_receipt_set_v1(value)
    return result


def _parse_receipt_set_v1_node(value: CanonicalValue) -> ReceiptSetV1:
    """从闭合键集还原 ReceiptSetV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "original_attempt_id",
            "sink_key_sha256",
            "entries",
        ),
    )
    return ReceiptSetV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        original_attempt_id=_f0_read_uuid(fields["original_attempt_id"]),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        entries=_read_receipt_entries(fields["entries"]),
    )


def encode_receipt_set_v1(value: ReceiptSetV1) -> bytes:
    """编码 ReceiptSetV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_receipt_set_v1(value), max_bytes=_F0_SET_LIMIT)


def parse_receipt_set_v1(raw: bytes) -> ReceiptSetV1:
    """严格读取 ReceiptSetV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_receipt_set_v1_node(parse_canonical_json(raw, max_bytes=_F0_SET_LIMIT))


def hash_receipt_set_v1(value: ReceiptSetV1) -> str:
    """计算完整 ReceiptSetV1 的独立域哈希。

    Args:
        value: 已校验具名值。

    Returns:
        规范域哈希。

    Raises:
        ValueError: 值非法或编码超界。
    """
    return _f0_domain_hash("dayu.agent.provider-receipt-set/v1", encode_receipt_set_v1(value))


@dataclass(frozen=True, slots=True)
class NoSendCloseProofV1:
    """NoSendCloseProofV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    sink_key_sha256: str
    original_attempt_id: UUID
    original_fence: int
    original_token_sha256: str
    closed_state: NoSendClosedStateV1
    prior_authority_state: PriorSendAuthorityStateV1
    send_authority_id: UUID | None
    send_authority_fence: int | None
    authority_fingerprint: str | None
    closed_at_utc_us: int
    close_decision_sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_no_send_close_proof_v1(self)


def _node_no_send_close_proof_v1(value: NoSendCloseProofV1) -> CanonicalRecord:
    """构造 NoSendCloseProofV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not NoSendCloseProofV1:
        raise ValueError("Expected exact NoSendCloseProofV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
            ("original_fence", _f0_integer(value.original_fence, minimum=1)),
            ("original_token_sha256", _f0_hash(value.original_token_sha256)),
            ("closed_state", _f0_enum_no_send_closed_state_v1(value.closed_state)),
            ("prior_authority_state", _f0_enum_prior_send_authority_state_v1(value.prior_authority_state)),
            ("send_authority_id", None if value.send_authority_id is None else _f0_uuid(value.send_authority_id)),
            (
                "send_authority_fence",
                None if value.send_authority_fence is None else _f0_integer(value.send_authority_fence, minimum=1),
            ),
            (
                "authority_fingerprint",
                None if value.authority_fingerprint is None else _f0_hash(value.authority_fingerprint),
            ),
            ("closed_at_utc_us", _f0_integer(value.closed_at_utc_us, maximum=_F0_TIME_MAX)),
            ("close_decision_sha256", _f0_hash(value.close_decision_sha256)),
        )
    )
    _validate_no_send_close_proof_v1(value)
    return result


def _parse_no_send_close_proof_v1_node(value: CanonicalValue) -> NoSendCloseProofV1:
    """从闭合键集还原 NoSendCloseProofV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "sink_key_sha256",
            "original_attempt_id",
            "original_fence",
            "original_token_sha256",
            "closed_state",
            "prior_authority_state",
            "send_authority_id",
            "send_authority_fence",
            "authority_fingerprint",
            "closed_at_utc_us",
            "close_decision_sha256",
        ),
    )
    return NoSendCloseProofV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        original_attempt_id=_f0_read_uuid(fields["original_attempt_id"]),
        original_fence=_f0_read_integer(fields["original_fence"], minimum=1),
        original_token_sha256=_f0_hash(_f0_read_text(fields["original_token_sha256"])),
        closed_state=NoSendClosedStateV1(_f0_read_text(fields["closed_state"])),
        prior_authority_state=PriorSendAuthorityStateV1(_f0_read_text(fields["prior_authority_state"])),
        send_authority_id=None if fields["send_authority_id"] is None else _f0_read_uuid(fields["send_authority_id"]),
        send_authority_fence=(
            None
            if fields["send_authority_fence"] is None
            else _f0_read_integer(fields["send_authority_fence"], minimum=1)
        ),
        authority_fingerprint=(
            None
            if fields["authority_fingerprint"] is None
            else _f0_hash(_f0_read_text(fields["authority_fingerprint"]))
        ),
        closed_at_utc_us=_f0_read_integer(fields["closed_at_utc_us"], maximum=_F0_TIME_MAX),
        close_decision_sha256=_f0_hash(_f0_read_text(fields["close_decision_sha256"])),
    )


def encode_no_send_close_proof_v1(value: NoSendCloseProofV1) -> bytes:
    """编码 NoSendCloseProofV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_no_send_close_proof_v1(value), max_bytes=_F0_PROOF_LIMIT)


def parse_no_send_close_proof_v1(raw: bytes) -> NoSendCloseProofV1:
    """严格读取 NoSendCloseProofV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_no_send_close_proof_v1_node(parse_canonical_json(raw, max_bytes=_F0_PROOF_LIMIT))


def _validate_native_document_v1(value: NativeDocumentV1) -> None:
    """校验 opaque native 文档的完整 CJSON 和 bare SHA。

    Args:
        value: 原始四字段 native 文档。

    Returns:
        无；不授予业务 schema 准入。

    Raises:
        ValueError: 原始字节或 SHA 不匹配。
    """
    parse_canonical_json(value.canonical_bytes, max_bytes=_F0_DOCUMENT_LIMIT)
    _f0_equal(value.sha256, hashlib.sha256(value.canonical_bytes).hexdigest())


def _validate_provider_send_authority_v1(value: ProviderSendAuthorityV1) -> None:
    """校验持久 authority 值的闭合时间关系。

    Args:
        value: 已持久 authority 标量。

    Returns:
        无；H4 真验仍由 Storage owner 完成。

    Raises:
        ValueError: 到期不晚于签发。
    """
    if value.send_authority_expires_at_utc_us <= value.transaction_now_utc_us:
        raise ValueError("Authority expiry must follow persisted issuance")


def _validate_outcome_identity_v1(value: OutcomeIdentityV1) -> None:
    """从完整基础身份重算 sink key。

    Args:
        value: original 与 initial-completing 身份。

    Returns:
        无。

    Raises:
        ValueError: sink 不匹配。
    """
    _f0_equal(
        value.sink_key_sha256,
        hash_sink_key_input_v1(
            SinkKeyInputV1(1, value.tenant_id, value.job_run_id, value.correlation_id, value.reserved_host_run_id)
        ),
    )


def _usage_counters(value: UsageObservationV1) -> tuple[int | None, ...]:
    """显式提取八个累计计数，不使用反射。

    Args:
        value: 用量观察。

    Returns:
        规则固定顺序的八项。

    Raises:
        无。
    """
    return (
        value.uncached_input_tokens,
        value.cached_read_input_tokens,
        value.cache_creation_input_tokens,
        value.ordinary_output_tokens,
        value.reasoning_tokens,
        value.input_tokens,
        value.output_tokens,
        value.total_tokens,
    )


def _validate_known_sum(parts: tuple[int | None, ...], total: int | None) -> None:
    """校验全部项已知时的加法等式及 I63 边界。

    Args:
        parts: 明确的加数。
        total: 已声明的合计。

    Returns:
        无。

    Raises:
        ValueError: 全部已知时不相等或加数之和超界。
    """
    if total is None or any(part is None for part in parts):
        return
    summed = sum(part for part in parts if part is not None)
    if summed > _F0_I63_MAX or (total is not None and summed != total):
        raise ValueError("Inconsistent usage sum")


def _validate_usage_observation_v1(value: UsageObservationV1) -> None:
    """校验完整、部分、缺观察和不可用用量的差别。

    Args:
        value: 原始八项累计用量。

    Returns:
        无。

    Raises:
        ValueError: kind、已知项或已知等式不合法。
    """
    counters = _usage_counters(value)
    known = sum(item is not None for item in counters)
    if value.kind in (UsageKindV1.NOT_OBSERVED, UsageKindV1.UNAVAILABLE):
        if known:
            raise ValueError("Unobserved usage cannot carry counters")
        return
    if value.kind is UsageKindV1.COMPLETE and known != len(counters):
        raise ValueError("Complete usage requires every counter")
    if value.kind is UsageKindV1.PARTIAL and (known == 0 or known == len(counters)):
        raise ValueError("Partial usage must be genuinely partial")
    _validate_known_sum(
        (value.uncached_input_tokens, value.cached_read_input_tokens, value.cache_creation_input_tokens),
        value.input_tokens,
    )
    _validate_known_sum((value.ordinary_output_tokens, value.reasoning_tokens), value.output_tokens)
    _validate_known_sum((value.input_tokens, value.output_tokens), value.total_tokens)


def _validate_run_provider_receipt_v1(value: RunProviderReceiptV1) -> None:
    """校验 receipt 内原始 usage 字节和独立域哈希。

    Args:
        value: 十语义字段 receipt。

    Returns:
        无；不分配时间或 lifecycle ordinal。

    Raises:
        ValueError: usage 格式或哈希不匹配。
    """
    usage = parse_usage_observation_v1(value.usage_observation_bytes)
    _f0_equal(value.usage_observation_sha256, hash_usage_observation_v1(usage))
    if value.lifecycle_state in (ProviderLifecycleStateV1.SEND_INTENT, ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED):
        if value.provider_request_id is not None or usage.kind is not UsageKindV1.NOT_OBSERVED:
            raise ValueError("Pre-IO receipt cannot carry provider facts")
    elif value.lifecycle_state is ProviderLifecycleStateV1.PROVIDER_IO_ENTERED:
        if usage.kind not in (UsageKindV1.NOT_OBSERVED, UsageKindV1.UNAVAILABLE):
            raise ValueError("PIO receipt usage matrix mismatch")
    elif value.lifecycle_state in (ProviderLifecycleStateV1.RESPONSE, ProviderLifecycleStateV1.DONE):
        if usage.kind not in (UsageKindV1.COMPLETE, UsageKindV1.PARTIAL, UsageKindV1.UNAVAILABLE):
            raise ValueError("Response receipt requires observed or unavailable usage")
    elif value.provider_request_id is not None and usage.kind is UsageKindV1.NOT_OBSERVED:
        raise ValueError("Terminal with observed provider id cannot keep unobserved usage")


def provider_operation_identity_sha256_v1(
    state: ProviderOperationIdentityStateV1, provider_request_id: str | None
) -> str:
    """计算 provider operation 的独立长度 FRAME；不复制 H4。

    Args:
        state: operation 观察状态。
        provider_request_id: OBSERVED 时的真实非空 provider ID。

    Returns:
        三个原始值长度帧的 SHA256。

    Raises:
        ValueError: 状态和 ID 组合非法。
    """
    _f0_enum_provider_operation_identity_state_v1(state)
    if state is ProviderOperationIdentityStateV1.OBSERVED:
        if provider_request_id is None:
            raise ValueError("Observed operation requires provider id")
        raw_id = _f0_text(provider_request_id, minimum=1, maximum=160).encode("utf-8")
    else:
        if provider_request_id is not None:
            raise ValueError("Unobserved operation cannot carry provider id")
        raw_id = b""
    fields = (b"PROVIDER_OPERATION_IDENTITY_V1", state.value.encode("ascii"), raw_id)
    return hashlib.sha256(b"".join(str(len(raw)).encode("ascii") + b":" + raw for raw in fields)).hexdigest()


def _validate_provider_matrix(
    state: ProviderLifecycleStateV1,
    operation: ProviderOperationIdentityStateV1,
    provider_request_id: str | None,
    usage: UsageObservationV1,
) -> None:
    """校验一条观察的局部 matrix；历史关系另行完整检查。

    Args:
        state: 生命周期阶段。
        operation: provider operation 观察状态。
        provider_request_id: provider ID。
        usage: 累计用量。

    Returns:
        无。

    Raises:
        ValueError: 阶段与观察组合错误。
    """
    provider_operation_identity_sha256_v1(operation, provider_request_id)
    if state in (ProviderLifecycleStateV1.SEND_INTENT, ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED):
        if operation is not ProviderOperationIdentityStateV1.NOT_OBSERVED or usage.kind is not UsageKindV1.NOT_OBSERVED:
            raise ValueError("Pre-IO phase must be unobserved")
    elif state is ProviderLifecycleStateV1.PROVIDER_IO_ENTERED:
        if operation is ProviderOperationIdentityStateV1.NOT_OBSERVED or usage.kind not in (
            UsageKindV1.NOT_OBSERVED,
            UsageKindV1.UNAVAILABLE,
        ):
            raise ValueError("PIO matrix mismatch")
    elif state in (ProviderLifecycleStateV1.RESPONSE, ProviderLifecycleStateV1.DONE):
        if operation is ProviderOperationIdentityStateV1.NOT_OBSERVED or usage.kind not in (
            UsageKindV1.COMPLETE,
            UsageKindV1.PARTIAL,
            UsageKindV1.UNAVAILABLE,
        ):
            raise ValueError("Response matrix mismatch")
    elif operation is ProviderOperationIdentityStateV1.NOT_OBSERVED:
        if usage.kind is not UsageKindV1.NOT_OBSERVED:
            raise ValueError("Pre-IO terminal cannot invent usage")
    elif usage.kind not in (UsageKindV1.COMPLETE, UsageKindV1.PARTIAL, UsageKindV1.UNAVAILABLE):
        raise ValueError("Post-IO terminal requires observed or unavailable usage")


def _validate_receipt_entry_v1(value: ReceiptEntryV1) -> None:
    """校验 entry 独立 ordinal、operation 与 receipt 哈希。

    Args:
        value: 完整 entry。

    Returns:
        无。

    Raises:
        ValueError: 观察 matrix 或哈希错误。
    """
    receipt = value.receipt
    _f0_equal(value.receipt_sha256, hash_run_provider_receipt_v1(receipt))
    _f0_equal(
        value.provider_operation_identity_sha256,
        provider_operation_identity_sha256_v1(value.provider_operation_identity_state, receipt.provider_request_id),
    )
    _validate_provider_matrix(
        receipt.lifecycle_state,
        value.provider_operation_identity_state,
        receipt.provider_request_id,
        parse_usage_observation_v1(receipt.usage_observation_bytes),
    )


def _receipt_entries_node(entries: tuple[ReceiptEntryV1, ...]) -> CanonicalArray:
    """编码完整有序历史，拒绝截断和可变数组。

    Args:
        entries: 最多五条不可变 entry。

    Returns:
        完整规范数组。

    Raises:
        ValueError: 数量或类型不合法。
    """
    if type(entries) is not tuple or len(entries) > _F0_MAX_ENTRIES:
        raise ValueError("Invalid receipt history bound")
    return CanonicalArray(tuple(_node_receipt_entry_v1(entry) for entry in entries))


def _read_receipt_entries(value: CanonicalValue) -> tuple[ReceiptEntryV1, ...]:
    """读取最多五条完整 entry，不折叠或重排。

    Args:
        value: 规范数组节点。

    Returns:
        完整不可变数组。

    Raises:
        ValueError: 数组类型、长度或 entry 不合法。
    """
    if type(value) is not CanonicalArray or len(value.items) > _F0_MAX_ENTRIES:
        raise ValueError("Invalid receipt entries")
    return tuple(_parse_receipt_entry_v1_node(item) for item in value.items)


_F0_HISTORY_EDGES: dict[ProviderLifecycleStateV1, tuple[ProviderLifecycleStateV1, ...]] = {
    ProviderLifecycleStateV1.SEND_INTENT: (
        ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED,
        ProviderLifecycleStateV1.FAILED,
        ProviderLifecycleStateV1.UNKNOWN,
        ProviderLifecycleStateV1.ABORTED,
    ),
    ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED: (
        ProviderLifecycleStateV1.PROVIDER_IO_ENTERED,
        ProviderLifecycleStateV1.FAILED,
        ProviderLifecycleStateV1.UNKNOWN,
        ProviderLifecycleStateV1.ABORTED,
    ),
    ProviderLifecycleStateV1.PROVIDER_IO_ENTERED: (
        ProviderLifecycleStateV1.RESPONSE,
        ProviderLifecycleStateV1.DONE,
        ProviderLifecycleStateV1.FAILED,
        ProviderLifecycleStateV1.UNKNOWN,
        ProviderLifecycleStateV1.ABORTED,
    ),
    ProviderLifecycleStateV1.RESPONSE: (
        ProviderLifecycleStateV1.DONE,
        ProviderLifecycleStateV1.FAILED,
        ProviderLifecycleStateV1.UNKNOWN,
        ProviderLifecycleStateV1.ABORTED,
    ),
    ProviderLifecycleStateV1.DONE: (),
    ProviderLifecycleStateV1.FAILED: (),
    ProviderLifecycleStateV1.UNKNOWN: (),
    ProviderLifecycleStateV1.ABORTED: (),
}


def _validate_monotonic_receipts(previous: RunProviderReceiptV1, current: RunProviderReceiptV1) -> None:
    """检查已知 provider 属性和累计用量不可被改变或清空。

    Args:
        previous: 前条完整 receipt。
        current: 后条完整 receipt。

    Returns:
        无。

    Raises:
        ValueError: 时间倒退或已知事实消失、改变。
    """
    if current.occurred_at_utc_us < previous.occurred_at_utc_us:
        raise ValueError("Receipt time moved backwards")
    for old, new in (
        (previous.route_sha256, current.route_sha256),
        (previous.model_sha256, current.model_sha256),
        (previous.account_sha256, current.account_sha256),
    ):
        if old is not None and old != new:
            raise ValueError("Known provider attribute changed")
    before = parse_usage_observation_v1(previous.usage_observation_bytes)
    after = parse_usage_observation_v1(current.usage_observation_bytes)
    for old_counter, new_counter in zip(_usage_counters(before), _usage_counters(after), strict=True):
        if old_counter is not None and old_counter != new_counter:
            raise ValueError("Known cumulative usage changed")


def _validate_receipt_set_v1(value: ReceiptSetV1) -> None:
    """校验完整连续历史与 frozen request 一致性。

    Args:
        value: 完整 receipt set。

    Returns:
        无；空集不是 NO_SEND 证明。

    Raises:
        ValueError: 身份、边、ordinal、operation 或累计观察冲突。
    """
    _f0_equal(
        value.sink_key_sha256,
        hash_sink_key_input_v1(
            SinkKeyInputV1(1, value.tenant_id, value.job_run_id, value.correlation_id, value.reserved_host_run_id)
        ),
    )
    if not value.entries:
        return
    if value.entries[0].receipt.lifecycle_state is not ProviderLifecycleStateV1.SEND_INTENT:
        raise ValueError("History must start at SEND_INTENT")
    previous: ReceiptEntryV1 | None = None
    pio: ReceiptEntryV1 | None = None
    request_fingerprint = value.entries[0].request_fingerprint
    for ordinal, entry in enumerate(value.entries):
        receipt = entry.receipt
        if (
            entry.lifecycle_ordinal != ordinal
            or receipt.run_id != value.reserved_host_run_id
            or entry.request_fingerprint != request_fingerprint
        ):
            raise ValueError("History identity or ordinal mismatch")
        if previous is not None:
            if receipt.lifecycle_state not in _F0_HISTORY_EDGES[previous.receipt.lifecycle_state]:
                raise ValueError("Illegal lifecycle edge")
            _validate_monotonic_receipts(previous.receipt, receipt)
        if receipt.lifecycle_state is ProviderLifecycleStateV1.PROVIDER_IO_ENTERED:
            pio = entry
        if pio is not None:
            if (
                entry.provider_operation_identity_state is not pio.provider_operation_identity_state
                or receipt.provider_request_id != pio.receipt.provider_request_id
            ):
                raise ValueError("Provider operation identity changed after PIO")
        elif entry.provider_operation_identity_state is not ProviderOperationIdentityStateV1.NOT_OBSERVED:
            raise ValueError("Provider operation observed before PIO")
        previous = entry


def no_send_close_preimage_v1(value: NoSendCloseProofV1) -> bytes:
    """计算排除自身 close hash 的完整证明 preimage。

    Args:
        value: 完整具名 close 值。

    Returns:
        不含 close_decision_sha256 的规范字节。

    Raises:
        ValueError: 原始字段非法。
    """
    return _f0_encode_bounded(
        _f0_record(
            (
                ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
                ("tenant_id", _f0_uuid(value.tenant_id)),
                ("job_run_id", _f0_uuid(value.job_run_id)),
                ("correlation_id", _f0_uuid(value.correlation_id)),
                ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
                ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
                ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
                ("original_fence", _f0_integer(value.original_fence, minimum=1)),
                ("original_token_sha256", _f0_hash(value.original_token_sha256)),
                ("closed_state", _f0_enum_no_send_closed_state_v1(value.closed_state)),
                ("prior_authority_state", _f0_enum_prior_send_authority_state_v1(value.prior_authority_state)),
                ("send_authority_id", None if value.send_authority_id is None else _f0_uuid(value.send_authority_id)),
                (
                    "send_authority_fence",
                    None if value.send_authority_fence is None else _f0_integer(value.send_authority_fence, minimum=1),
                ),
                (
                    "authority_fingerprint",
                    None if value.authority_fingerprint is None else _f0_hash(value.authority_fingerprint),
                ),
                ("closed_at_utc_us", _f0_integer(value.closed_at_utc_us, maximum=_F0_TIME_MAX)),
            )
        ),
        max_bytes=_F0_PROOF_LIMIT,
    )


def _validate_no_send_close_proof_v1(value: NoSendCloseProofV1) -> None:
    """检查两个封闭分支与完整 original 身份。

    Args:
        value: 外部 owner 提供的证明值。

    Returns:
        无；纯值验证不证明真实 PG 操作发生。

    Raises:
        ValueError: 分支、sink 或 close hash 不一致。
    """
    send_fields = (value.send_authority_id, value.send_authority_fence, value.authority_fingerprint)
    if value.prior_authority_state is PriorSendAuthorityStateV1.UNISSUED:
        if value.closed_state is not NoSendClosedStateV1.NO_SEND_CLOSED_UNISSUED or any(
            item is not None for item in send_fields
        ):
            raise ValueError("Invalid UNISSUED close proof")
    elif value.closed_state is not NoSendClosedStateV1.NO_SEND_CLOSED or any(item is None for item in send_fields):
        raise ValueError("Invalid ISSUED close proof")
    _f0_equal(
        value.sink_key_sha256,
        hash_sink_key_input_v1(
            SinkKeyInputV1(1, value.tenant_id, value.job_run_id, value.correlation_id, value.reserved_host_run_id)
        ),
    )
    _f0_equal(
        value.close_decision_sha256, _f0_domain_hash("dayu.agent.no-send-close/v1", no_send_close_preimage_v1(value))
    )


@dataclass(frozen=True, slots=True)
class NoSendEvidenceV1:
    """NoSendEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    reason: NoSendReasonV1
    authority_close_proof: NoSendCloseProofV1

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_no_send_evidence_v1(self)


def _node_no_send_evidence_v1(value: NoSendEvidenceV1) -> CanonicalRecord:
    """构造 NoSendEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not NoSendEvidenceV1:
        raise ValueError("Expected exact NoSendEvidenceV1")
    result = _f0_record(
        (
            ("reason", _f0_enum_no_send_reason_v1(value.reason)),
            ("authority_close_proof", _node_no_send_close_proof_v1(value.authority_close_proof)),
        )
    )
    return result


def _parse_no_send_evidence_v1_node(value: CanonicalValue) -> NoSendEvidenceV1:
    """从闭合键集还原 NoSendEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "reason",
            "authority_close_proof",
        ),
    )
    return NoSendEvidenceV1(
        reason=NoSendReasonV1(_f0_read_text(fields["reason"])),
        authority_close_proof=_parse_no_send_close_proof_v1_node(fields["authority_close_proof"]),
    )


def encode_no_send_evidence_v1(value: NoSendEvidenceV1) -> bytes:
    """编码 NoSendEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_no_send_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_no_send_evidence_v1(raw: bytes) -> NoSendEvidenceV1:
    """严格读取 NoSendEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_no_send_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class ResultEvidenceV1:
    """ResultEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    payload: NativeDocumentV1
    payload_transport_sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_result_evidence_v1(self)


def _node_result_evidence_v1(value: ResultEvidenceV1) -> CanonicalRecord:
    """构造 ResultEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not ResultEvidenceV1:
        raise ValueError("Expected exact ResultEvidenceV1")
    result = _f0_record(
        (
            ("payload", _node_native_document_v1(value.payload)),
            ("payload_transport_sha256", _f0_hash(value.payload_transport_sha256)),
        )
    )
    _validate_result_evidence_v1(value)
    return result


def _parse_result_evidence_v1_node(value: CanonicalValue) -> ResultEvidenceV1:
    """从闭合键集还原 ResultEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "payload",
            "payload_transport_sha256",
        ),
    )
    return ResultEvidenceV1(
        payload=_parse_native_document_v1_node(fields["payload"]),
        payload_transport_sha256=_f0_hash(_f0_read_text(fields["payload_transport_sha256"])),
    )


def encode_result_evidence_v1(value: ResultEvidenceV1) -> bytes:
    """编码 ResultEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_result_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_result_evidence_v1(raw: bytes) -> ResultEvidenceV1:
    """严格读取 ResultEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_result_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class FailureEvidenceV1:
    """FailureEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    error_family: FailureFamilyV1
    error_code: str
    safe_message: str
    source_evidence_sha256: str | None

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_failure_evidence_v1(self)


def _node_failure_evidence_v1(value: FailureEvidenceV1) -> CanonicalRecord:
    """构造 FailureEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not FailureEvidenceV1:
        raise ValueError("Expected exact FailureEvidenceV1")
    result = _f0_record(
        (
            ("error_family", _f0_enum_failure_family_v1(value.error_family)),
            ("error_code", _f0_code(value.error_code)),
            ("safe_message", _f0_text(value.safe_message, minimum=0, maximum=1024)),
            (
                "source_evidence_sha256",
                None if value.source_evidence_sha256 is None else _f0_hash(value.source_evidence_sha256),
            ),
        )
    )
    _validate_failure_evidence_v1(value)
    return result


def _parse_failure_evidence_v1_node(value: CanonicalValue) -> FailureEvidenceV1:
    """从闭合键集还原 FailureEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "error_family",
            "error_code",
            "safe_message",
            "source_evidence_sha256",
        ),
    )
    return FailureEvidenceV1(
        error_family=FailureFamilyV1(_f0_read_text(fields["error_family"])),
        error_code=_f0_code(_f0_read_text(fields["error_code"])),
        safe_message=_f0_text(_f0_read_text(fields["safe_message"]), minimum=0, maximum=1024),
        source_evidence_sha256=(
            None
            if fields["source_evidence_sha256"] is None
            else _f0_hash(_f0_read_text(fields["source_evidence_sha256"]))
        ),
    )


def encode_failure_evidence_v1(value: FailureEvidenceV1) -> bytes:
    """编码 FailureEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_failure_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_failure_evidence_v1(raw: bytes) -> FailureEvidenceV1:
    """严格读取 FailureEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_failure_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class CancelEvidenceV1:
    """CancelEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    reason: CancelReasonV1
    source_evidence_sha256: str | None

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_cancel_evidence_v1(self)


def _node_cancel_evidence_v1(value: CancelEvidenceV1) -> CanonicalRecord:
    """构造 CancelEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not CancelEvidenceV1:
        raise ValueError("Expected exact CancelEvidenceV1")
    result = _f0_record(
        (
            ("reason", _f0_enum_cancel_reason_v1(value.reason)),
            (
                "source_evidence_sha256",
                None if value.source_evidence_sha256 is None else _f0_hash(value.source_evidence_sha256),
            ),
        )
    )
    return result


def _parse_cancel_evidence_v1_node(value: CanonicalValue) -> CancelEvidenceV1:
    """从闭合键集还原 CancelEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "reason",
            "source_evidence_sha256",
        ),
    )
    return CancelEvidenceV1(
        reason=CancelReasonV1(_f0_read_text(fields["reason"])),
        source_evidence_sha256=(
            None
            if fields["source_evidence_sha256"] is None
            else _f0_hash(_f0_read_text(fields["source_evidence_sha256"]))
        ),
    )


def encode_cancel_evidence_v1(value: CancelEvidenceV1) -> bytes:
    """编码 CancelEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_cancel_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_cancel_evidence_v1(raw: bytes) -> CancelEvidenceV1:
    """严格读取 CancelEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_cancel_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class UnsettledEvidenceV1:
    """UnsettledEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    last_proven_phase: LastProvenPhaseV1
    uncertainty: UncertaintyV1
    source_evidence_sha256: str | None

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_unsettled_evidence_v1(self)


def _node_unsettled_evidence_v1(value: UnsettledEvidenceV1) -> CanonicalRecord:
    """构造 UnsettledEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not UnsettledEvidenceV1:
        raise ValueError("Expected exact UnsettledEvidenceV1")
    result = _f0_record(
        (
            ("last_proven_phase", _f0_enum_last_proven_phase_v1(value.last_proven_phase)),
            ("uncertainty", _f0_enum_uncertainty_v1(value.uncertainty)),
            (
                "source_evidence_sha256",
                None if value.source_evidence_sha256 is None else _f0_hash(value.source_evidence_sha256),
            ),
        )
    )
    return result


def _parse_unsettled_evidence_v1_node(value: CanonicalValue) -> UnsettledEvidenceV1:
    """从闭合键集还原 UnsettledEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "last_proven_phase",
            "uncertainty",
            "source_evidence_sha256",
        ),
    )
    return UnsettledEvidenceV1(
        last_proven_phase=LastProvenPhaseV1(_f0_read_text(fields["last_proven_phase"])),
        uncertainty=UncertaintyV1(_f0_read_text(fields["uncertainty"])),
        source_evidence_sha256=(
            None
            if fields["source_evidence_sha256"] is None
            else _f0_hash(_f0_read_text(fields["source_evidence_sha256"]))
        ),
    )


def encode_unsettled_evidence_v1(value: UnsettledEvidenceV1) -> bytes:
    """编码 UnsettledEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_unsettled_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_unsettled_evidence_v1(raw: bytes) -> UnsettledEvidenceV1:
    """严格读取 UnsettledEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_unsettled_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class PendingEvidenceV1:
    """PendingEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    operation: PendingOperationV1
    reason: PendingReasonV1
    observed_sink_state: ObservedSinkStateV1
    attempt_count: int

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_pending_evidence_v1(self)


def _node_pending_evidence_v1(value: PendingEvidenceV1) -> CanonicalRecord:
    """构造 PendingEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not PendingEvidenceV1:
        raise ValueError("Expected exact PendingEvidenceV1")
    result = _f0_record(
        (
            ("operation", _f0_enum_pending_operation_v1(value.operation)),
            ("reason", _f0_enum_pending_reason_v1(value.reason)),
            ("observed_sink_state", _f0_enum_observed_sink_state_v1(value.observed_sink_state)),
            ("attempt_count", _f0_integer(value.attempt_count)),
        )
    )
    return result


def _parse_pending_evidence_v1_node(value: CanonicalValue) -> PendingEvidenceV1:
    """从闭合键集还原 PendingEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "operation",
            "reason",
            "observed_sink_state",
            "attempt_count",
        ),
    )
    return PendingEvidenceV1(
        operation=PendingOperationV1(_f0_read_text(fields["operation"])),
        reason=PendingReasonV1(_f0_read_text(fields["reason"])),
        observed_sink_state=ObservedSinkStateV1(_f0_read_text(fields["observed_sink_state"])),
        attempt_count=_f0_read_integer(fields["attempt_count"]),
    )


def encode_pending_evidence_v1(value: PendingEvidenceV1) -> bytes:
    """编码 PendingEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_pending_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_pending_evidence_v1(raw: bytes) -> PendingEvidenceV1:
    """严格读取 PendingEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_pending_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class QuarantineEvidenceV1:
    """QuarantineEvidenceV1 的不可变具名合同；构造时校验全部字段。"""

    conflict: QuarantineConflictV1
    expected_sha256: str | None
    observed_sha256: str | None
    observed_byte_length: int

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_quarantine_evidence_v1(self)


def _node_quarantine_evidence_v1(value: QuarantineEvidenceV1) -> CanonicalRecord:
    """构造 QuarantineEvidenceV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not QuarantineEvidenceV1:
        raise ValueError("Expected exact QuarantineEvidenceV1")
    result = _f0_record(
        (
            ("conflict", _f0_enum_quarantine_conflict_v1(value.conflict)),
            ("expected_sha256", None if value.expected_sha256 is None else _f0_hash(value.expected_sha256)),
            ("observed_sha256", None if value.observed_sha256 is None else _f0_hash(value.observed_sha256)),
            ("observed_byte_length", _f0_integer(value.observed_byte_length)),
        )
    )
    return result


def _parse_quarantine_evidence_v1_node(value: CanonicalValue) -> QuarantineEvidenceV1:
    """从闭合键集还原 QuarantineEvidenceV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "conflict",
            "expected_sha256",
            "observed_sha256",
            "observed_byte_length",
        ),
    )
    return QuarantineEvidenceV1(
        conflict=QuarantineConflictV1(_f0_read_text(fields["conflict"])),
        expected_sha256=(
            None if fields["expected_sha256"] is None else _f0_hash(_f0_read_text(fields["expected_sha256"]))
        ),
        observed_sha256=(
            None if fields["observed_sha256"] is None else _f0_hash(_f0_read_text(fields["observed_sha256"]))
        ),
        observed_byte_length=_f0_read_integer(fields["observed_byte_length"]),
    )


def encode_quarantine_evidence_v1(value: QuarantineEvidenceV1) -> bytes:
    """编码 QuarantineEvidenceV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_quarantine_evidence_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_quarantine_evidence_v1(raw: bytes) -> QuarantineEvidenceV1:
    """严格读取 QuarantineEvidenceV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_quarantine_evidence_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


OutcomeEvidenceV1: TypeAlias = (
    NoSendEvidenceV1
    | ResultEvidenceV1
    | FailureEvidenceV1
    | CancelEvidenceV1
    | UnsettledEvidenceV1
    | PendingEvidenceV1
    | QuarantineEvidenceV1
)


@dataclass(frozen=True, slots=True)
class OutcomeDocumentBodyV1:
    """OutcomeDocumentBodyV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    identity: OutcomeIdentityV1
    host_invocation_outcome: HostInvocationOutcomeV1
    terminal_ordinal: int
    lifecycle_receipt_set_sha256: str
    evidence: OutcomeEvidenceV1

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_outcome_document_body_v1(self)


def _node_outcome_document_body_v1(value: OutcomeDocumentBodyV1) -> CanonicalRecord:
    """构造 OutcomeDocumentBodyV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not OutcomeDocumentBodyV1:
        raise ValueError("Expected exact OutcomeDocumentBodyV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("identity", _node_outcome_identity_v1(value.identity)),
            ("host_invocation_outcome", _f0_enum_host_invocation_outcome_v1(value.host_invocation_outcome)),
            ("terminal_ordinal", _f0_integer(value.terminal_ordinal, minimum=1)),
            ("lifecycle_receipt_set_sha256", _f0_hash(value.lifecycle_receipt_set_sha256)),
            ("evidence", _outcome_evidence_node(value.evidence)),
        )
    )
    _validate_outcome_document_body_v1(value)
    return result


def _parse_outcome_document_body_v1_node(value: CanonicalValue) -> OutcomeDocumentBodyV1:
    """从闭合键集还原 OutcomeDocumentBodyV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "identity",
            "host_invocation_outcome",
            "terminal_ordinal",
            "lifecycle_receipt_set_sha256",
            "evidence",
        ),
    )
    return OutcomeDocumentBodyV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        identity=_parse_outcome_identity_v1_node(fields["identity"]),
        host_invocation_outcome=HostInvocationOutcomeV1(_f0_read_text(fields["host_invocation_outcome"])),
        terminal_ordinal=_f0_read_integer(fields["terminal_ordinal"], minimum=1),
        lifecycle_receipt_set_sha256=_f0_hash(_f0_read_text(fields["lifecycle_receipt_set_sha256"])),
        evidence=_read_outcome_evidence(
            fields["evidence"], HostInvocationOutcomeV1(_f0_read_text(fields["host_invocation_outcome"]))
        ),
    )


def encode_outcome_document_body_v1(value: OutcomeDocumentBodyV1) -> bytes:
    """编码 OutcomeDocumentBodyV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_outcome_document_body_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_outcome_document_body_v1(raw: bytes) -> OutcomeDocumentBodyV1:
    """严格读取 OutcomeDocumentBodyV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_outcome_document_body_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class ProviderObservationIdentityV1:
    """ProviderObservationIdentityV1 的不可变具名合同；构造时校验全部字段。"""

    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    original_attempt_id: UUID
    sink_key_sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_provider_observation_identity_v1(self)


def _node_provider_observation_identity_v1(value: ProviderObservationIdentityV1) -> CanonicalRecord:
    """构造 ProviderObservationIdentityV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not ProviderObservationIdentityV1:
        raise ValueError("Expected exact ProviderObservationIdentityV1")
    result = _f0_record(
        (
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
        )
    )
    _validate_provider_observation_identity_v1(value)
    return result


def _parse_provider_observation_identity_v1_node(value: CanonicalValue) -> ProviderObservationIdentityV1:
    """从闭合键集还原 ProviderObservationIdentityV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "original_attempt_id",
            "sink_key_sha256",
        ),
    )
    return ProviderObservationIdentityV1(
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        original_attempt_id=_f0_read_uuid(fields["original_attempt_id"]),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
    )


def encode_provider_observation_identity_v1(value: ProviderObservationIdentityV1) -> bytes:
    """编码 ProviderObservationIdentityV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_provider_observation_identity_v1(value), max_bytes=_F0_DOCUMENT_LIMIT)


def parse_provider_observation_identity_v1(raw: bytes) -> ProviderObservationIdentityV1:
    """严格读取 ProviderObservationIdentityV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_provider_observation_identity_v1_node(parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_LIMIT))


@dataclass(frozen=True, slots=True)
class ProviderObservationBodyV1:
    """ProviderObservationBodyV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    identity: ProviderObservationIdentityV1
    authority_fingerprint: str
    request_ordinal: int
    request_fingerprint: str
    lifecycle_state: ProviderLifecycleStateV1
    route_sha256: str | None
    model_sha256: str | None
    account_sha256: str | None
    provider_operation_identity_state: ProviderOperationIdentityStateV1
    provider_request_id: str | None
    usage_observation_bytes: bytes
    usage_observation_sha256: str
    observation_reason: ProviderObservationReasonV1 | None

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_provider_observation_body_v1(self)


def _node_provider_observation_body_v1(value: ProviderObservationBodyV1) -> CanonicalRecord:
    """构造 ProviderObservationBodyV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not ProviderObservationBodyV1:
        raise ValueError("Expected exact ProviderObservationBodyV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("identity", _node_provider_observation_identity_v1(value.identity)),
            ("authority_fingerprint", _f0_hash(value.authority_fingerprint)),
            ("request_ordinal", _f0_integer(value.request_ordinal, maximum=0)),
            ("request_fingerprint", _f0_hash(value.request_fingerprint)),
            ("lifecycle_state", _f0_enum_provider_lifecycle_state_v1(value.lifecycle_state)),
            ("route_sha256", None if value.route_sha256 is None else _f0_hash(value.route_sha256)),
            ("model_sha256", None if value.model_sha256 is None else _f0_hash(value.model_sha256)),
            ("account_sha256", None if value.account_sha256 is None else _f0_hash(value.account_sha256)),
            (
                "provider_operation_identity_state",
                _f0_enum_provider_operation_identity_state_v1(value.provider_operation_identity_state),
            ),
            (
                "provider_request_id",
                (
                    None
                    if value.provider_request_id is None
                    else _f0_text(value.provider_request_id, minimum=1, maximum=160)
                ),
            ),
            ("usage_observation_bytes", _f0_b64(value.usage_observation_bytes, maximum=_F0_USAGE_LIMIT)),
            ("usage_observation_sha256", _f0_hash(value.usage_observation_sha256)),
            (
                "observation_reason",
                (
                    None
                    if value.observation_reason is None
                    else _f0_enum_provider_observation_reason_v1(value.observation_reason)
                ),
            ),
        )
    )
    _validate_provider_observation_body_v1(value)
    return result


def _parse_provider_observation_body_v1_node(value: CanonicalValue) -> ProviderObservationBodyV1:
    """从闭合键集还原 ProviderObservationBodyV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "identity",
            "authority_fingerprint",
            "request_ordinal",
            "request_fingerprint",
            "lifecycle_state",
            "route_sha256",
            "model_sha256",
            "account_sha256",
            "provider_operation_identity_state",
            "provider_request_id",
            "usage_observation_bytes",
            "usage_observation_sha256",
            "observation_reason",
        ),
    )
    return ProviderObservationBodyV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        identity=_parse_provider_observation_identity_v1_node(fields["identity"]),
        authority_fingerprint=_f0_hash(_f0_read_text(fields["authority_fingerprint"])),
        request_ordinal=_f0_read_integer(fields["request_ordinal"], maximum=0),
        request_fingerprint=_f0_hash(_f0_read_text(fields["request_fingerprint"])),
        lifecycle_state=ProviderLifecycleStateV1(_f0_read_text(fields["lifecycle_state"])),
        route_sha256=None if fields["route_sha256"] is None else _f0_hash(_f0_read_text(fields["route_sha256"])),
        model_sha256=None if fields["model_sha256"] is None else _f0_hash(_f0_read_text(fields["model_sha256"])),
        account_sha256=None if fields["account_sha256"] is None else _f0_hash(_f0_read_text(fields["account_sha256"])),
        provider_operation_identity_state=ProviderOperationIdentityStateV1(
            _f0_read_text(fields["provider_operation_identity_state"])
        ),
        provider_request_id=(
            None
            if fields["provider_request_id"] is None
            else _f0_text(_f0_read_text(fields["provider_request_id"]), minimum=1, maximum=160)
        ),
        usage_observation_bytes=_f0_read_b64(fields["usage_observation_bytes"], maximum=_F0_USAGE_LIMIT),
        usage_observation_sha256=_f0_hash(_f0_read_text(fields["usage_observation_sha256"])),
        observation_reason=(
            None
            if fields["observation_reason"] is None
            else ProviderObservationReasonV1(_f0_read_text(fields["observation_reason"]))
        ),
    )


def encode_provider_observation_body_v1(value: ProviderObservationBodyV1) -> bytes:
    """编码 ProviderObservationBodyV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_provider_observation_body_v1(value), max_bytes=_F0_PROVIDER_LIMIT)


def parse_provider_observation_body_v1(raw: bytes) -> ProviderObservationBodyV1:
    """严格读取 ProviderObservationBodyV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_provider_observation_body_v1_node(parse_canonical_json(raw, max_bytes=_F0_PROVIDER_LIMIT))


@dataclass(frozen=True, slots=True)
class GenericRunOutcomeDocumentV1:
    """GenericRunOutcomeDocumentV1 的不可变具名合同；构造时校验全部字段。"""

    schema_name: str
    schema_version: int
    canonical_bytes: bytes
    sha256: str

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_generic_run_outcome_document_v1(self)


def _node_generic_run_outcome_document_v1(value: GenericRunOutcomeDocumentV1) -> CanonicalRecord:
    """构造 GenericRunOutcomeDocumentV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not GenericRunOutcomeDocumentV1:
        raise ValueError("Expected exact GenericRunOutcomeDocumentV1")
    result = _f0_record(
        (
            ("schema_name", _f0_text(value.schema_name, minimum=1, maximum=96, trim=True)),
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("canonical_bytes", _f0_b64(value.canonical_bytes, maximum=_F0_DOCUMENT_LIMIT)),
            ("sha256", _f0_hash(value.sha256)),
        )
    )
    _validate_generic_run_outcome_document_v1(value)
    return result


def _parse_generic_run_outcome_document_v1_node(value: CanonicalValue) -> GenericRunOutcomeDocumentV1:
    """从闭合键集还原 GenericRunOutcomeDocumentV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_name",
            "schema_version",
            "canonical_bytes",
            "sha256",
        ),
    )
    return GenericRunOutcomeDocumentV1(
        schema_name=_f0_text(_f0_read_text(fields["schema_name"]), minimum=1, maximum=96, trim=True),
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        canonical_bytes=_f0_read_b64(fields["canonical_bytes"], maximum=_F0_DOCUMENT_LIMIT),
        sha256=_f0_hash(_f0_read_text(fields["sha256"])),
    )


def encode_generic_run_outcome_document_v1(value: GenericRunOutcomeDocumentV1) -> bytes:
    """编码 GenericRunOutcomeDocumentV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_generic_run_outcome_document_v1(value), max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT)


def parse_generic_run_outcome_document_v1(raw: bytes) -> GenericRunOutcomeDocumentV1:
    """严格读取 GenericRunOutcomeDocumentV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_generic_run_outcome_document_v1_node(
        parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT)
    )


_F0_OUTCOME_SCHEMAS: dict[HostInvocationOutcomeV1, str] = {
    HostInvocationOutcomeV1.RESULT_COMMITTED: "dayu.agent.generic-result",
    HostInvocationOutcomeV1.NO_SEND_PROVEN: "dayu.agent.no-send-audit",
    HostInvocationOutcomeV1.HOST_FAILED: "dayu.agent.failure-audit",
    HostInvocationOutcomeV1.HOST_CANCELLED: "dayu.agent.cancel-audit",
    HostInvocationOutcomeV1.HOST_UNSETTLED: "dayu.agent.unsettled-audit",
    HostInvocationOutcomeV1.SINK_COMMIT_UNKNOWN: "dayu.agent.pending-audit",
    HostInvocationOutcomeV1.INTEGRITY_QUARANTINED: "dayu.agent.quarantine-audit",
}


def _outcome_evidence_node(value: OutcomeEvidenceV1) -> CanonicalRecord:
    """编码封闭 evidence union 的实际 variant。

    Args:
        value: 七种之一的具名证据。

    Returns:
        对应具名节点。

    Raises:
        ValueError: 未声明 variant。
    """
    if type(value) is ResultEvidenceV1:
        return _node_result_evidence_v1(value)
    if type(value) is NoSendEvidenceV1:
        return _node_no_send_evidence_v1(value)
    if type(value) is FailureEvidenceV1:
        return _node_failure_evidence_v1(value)
    if type(value) is CancelEvidenceV1:
        return _node_cancel_evidence_v1(value)
    if type(value) is UnsettledEvidenceV1:
        return _node_unsettled_evidence_v1(value)
    if type(value) is PendingEvidenceV1:
        return _node_pending_evidence_v1(value)
    if type(value) is QuarantineEvidenceV1:
        return _node_quarantine_evidence_v1(value)
    raise ValueError("Unknown outcome evidence")


def _read_outcome_evidence(value: CanonicalValue, outcome: HostInvocationOutcomeV1) -> OutcomeEvidenceV1:
    """按已声明 outcome 精确读取 evidence 键集。

    Args:
        value: 原始 evidence 节点。
        outcome: 具名最终 outcome。

    Returns:
        唯一对应 evidence variant。

    Raises:
        ValueError: variant 或键集错误。
    """
    if outcome is HostInvocationOutcomeV1.RESULT_COMMITTED:
        return _parse_result_evidence_v1_node(value)
    if outcome is HostInvocationOutcomeV1.NO_SEND_PROVEN:
        return _parse_no_send_evidence_v1_node(value)
    if outcome is HostInvocationOutcomeV1.HOST_FAILED:
        return _parse_failure_evidence_v1_node(value)
    if outcome is HostInvocationOutcomeV1.HOST_CANCELLED:
        return _parse_cancel_evidence_v1_node(value)
    if outcome is HostInvocationOutcomeV1.HOST_UNSETTLED:
        return _parse_unsettled_evidence_v1_node(value)
    if outcome is HostInvocationOutcomeV1.SINK_COMMIT_UNKNOWN:
        return _parse_pending_evidence_v1_node(value)
    if outcome is HostInvocationOutcomeV1.INTEGRITY_QUARANTINED:
        return _parse_quarantine_evidence_v1_node(value)
    raise ValueError("Unknown final outcome")


def _validate_result_evidence_v1(value: ResultEvidenceV1) -> None:
    """校验独立 payload transport 的完整四字段哈希。

    Args:
        value: 包含 opaque native payload 的 evidence。

    Returns:
        无；不宣称 accepted 业务 schema。

    Raises:
        ValueError: transport hash 不匹配。
    """
    _f0_equal(value.payload_transport_sha256, hash_native_document_v1(value.payload))


def _validate_failure_evidence_v1(value: FailureEvidenceV1) -> None:
    """保持专用超界 failure 的固定 code 和安全消息。

    Args:
        value: 完整失败证据。

    Returns:
        无。

    Raises:
        ValueError: 超界类别与 code/message 不一致。
    """
    if value.error_family is FailureFamilyV1.AGENT_RESULT_TOO_LARGE:
        if value.error_code != _F0_RESULT_TOO_LARGE or value.safe_message != _F0_RESULT_TOO_LARGE_MESSAGE:
            raise ValueError("Invalid bounded failure evidence")
    elif value.error_code == _F0_RESULT_TOO_LARGE:
        raise ValueError("Reserved overflow code requires overflow family")


def _validate_outcome_document_body_v1(value: OutcomeDocumentBodyV1) -> None:
    """校验 final outcome 与具名证据一一对应及 original 身份。

    Args:
        value: 已冻结最终文档体。

    Returns:
        无。

    Raises:
        ValueError: evidence variant 或 close proof 身份错误。
    """
    evidence = value.evidence
    if value.host_invocation_outcome is HostInvocationOutcomeV1.RESULT_COMMITTED:
        if type(evidence) is not ResultEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    elif value.host_invocation_outcome is HostInvocationOutcomeV1.NO_SEND_PROVEN:
        if type(evidence) is not NoSendEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    elif value.host_invocation_outcome is HostInvocationOutcomeV1.HOST_FAILED:
        if type(evidence) is not FailureEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    elif value.host_invocation_outcome is HostInvocationOutcomeV1.HOST_CANCELLED:
        if type(evidence) is not CancelEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    elif value.host_invocation_outcome is HostInvocationOutcomeV1.HOST_UNSETTLED:
        if type(evidence) is not UnsettledEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    elif value.host_invocation_outcome is HostInvocationOutcomeV1.SINK_COMMIT_UNKNOWN:
        if type(evidence) is not PendingEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    elif value.host_invocation_outcome is HostInvocationOutcomeV1.INTEGRITY_QUARANTINED:
        if type(evidence) is not QuarantineEvidenceV1:
            raise ValueError("Evidence does not match final outcome")
    if isinstance(evidence, NoSendEvidenceV1):
        proof = evidence.authority_close_proof
        identity = value.identity
        if (
            proof.tenant_id,
            proof.job_run_id,
            proof.correlation_id,
            proof.reserved_host_run_id,
            proof.sink_key_sha256,
            proof.original_attempt_id,
            proof.original_fence,
            proof.original_token_sha256,
        ) != (
            identity.tenant_id,
            identity.job_run_id,
            identity.correlation_id,
            identity.reserved_host_run_id,
            identity.sink_key_sha256,
            identity.original_attempt_id,
            identity.original_fence,
            identity.original_token_sha256,
        ):
            raise ValueError("Close proof original identity mismatch")


def _validate_provider_observation_identity_v1(value: ProviderObservationIdentityV1) -> None:
    """校验 provider 六字段身份与重算 sink。

    Args:
        value: provider 输入身份。

    Returns:
        无。

    Raises:
        ValueError: sink 不匹配。
    """
    _f0_equal(
        value.sink_key_sha256,
        hash_sink_key_input_v1(
            SinkKeyInputV1(1, value.tenant_id, value.job_run_id, value.correlation_id, value.reserved_host_run_id)
        ),
    )


def _validate_provider_observation_body_v1(value: ProviderObservationBodyV1) -> None:
    """拒绝输入 provider 文档与 final 文档阶段混用。

    Args:
        value: 无时间、无 receipt 回边的 provider 输入。

    Returns:
        无；不推断真正 producer 分支发生。

    Raises:
        ValueError: 阶段、reason、usage 或 matrix 不合法。
    """
    if value.lifecycle_state not in (
        ProviderLifecycleStateV1.RESPONSE,
        ProviderLifecycleStateV1.DONE,
        ProviderLifecycleStateV1.FAILED,
        ProviderLifecycleStateV1.UNKNOWN,
        ProviderLifecycleStateV1.ABORTED,
    ):
        raise ValueError("Provider observation phase mismatch")
    usage = parse_usage_observation_v1(value.usage_observation_bytes)
    _f0_equal(value.usage_observation_sha256, hash_usage_observation_v1(usage))
    _validate_provider_matrix(
        value.lifecycle_state, value.provider_operation_identity_state, value.provider_request_id, usage
    )
    if value.observation_reason is not None:
        if (
            value.lifecycle_state is not ProviderLifecycleStateV1.ABORTED
            or value.provider_operation_identity_state is not ProviderOperationIdentityStateV1.NOT_OBSERVED
            or usage.kind is not UsageKindV1.NOT_OBSERVED
        ):
            raise ValueError("CONSUMED_NO_IO requires unobserved ABORTED")


def encode_generic_document_hash_input_v1(value: GenericRunOutcomeDocumentV1) -> bytes:
    """编码 generic document 三字段 preimage，排除自身 hash。

    Args:
        value: 完整四字段文档。

    Returns:
        精确三字段规范字节。

    Raises:
        ValueError: preimage 字段或实际编码超界。
    """
    return _f0_encode_bounded(
        _f0_record(
            (
                ("schema_name", _f0_text(value.schema_name, minimum=1, maximum=96, trim=True)),
                ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
                ("canonical_bytes", _f0_b64(value.canonical_bytes, maximum=_F0_DOCUMENT_LIMIT)),
            )
        ),
        max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT,
    )


def parse_generic_document_hash_input_v1(raw: bytes) -> GenericRunOutcomeDocumentV1:
    """读取三字段 preimage 并重算独立域 hash。

    Args:
        raw: 完整三字段规范字节。

    Returns:
        已校验四字段文档。

    Raises:
        ValueError: 字段、注册 schema 或文档体错误。
    """
    fields = _f0_fields(
        parse_canonical_json(raw, max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT),
        ("schema_name", "schema_version", "canonical_bytes"),
    )
    return GenericRunOutcomeDocumentV1(
        _f0_read_text(fields["schema_name"]),
        _f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        _f0_read_b64(fields["canonical_bytes"], maximum=_F0_DOCUMENT_LIMIT),
        _f0_domain_hash("dayu.agent.outcome-document/v1", raw),
    )


def _validate_generic_run_outcome_document_v1(value: GenericRunOutcomeDocumentV1) -> None:
    """校验八种注册 schema 的精确阶段和 body。

    Args:
        value: 完整四字段文档。

    Returns:
        无。

    Raises:
        ValueError: 未注册 schema、body、outcome 或 hash 不匹配。
    """
    if value.schema_name == _F0_PROVIDER_SCHEMA:
        parse_provider_observation_body_v1(value.canonical_bytes)
    else:
        body = parse_outcome_document_body_v1(value.canonical_bytes)
        if _F0_OUTCOME_SCHEMAS[body.host_invocation_outcome] != value.schema_name:
            raise ValueError("Final schema does not match outcome")
    _f0_equal(
        value.sha256, _f0_domain_hash("dayu.agent.outcome-document/v1", encode_generic_document_hash_input_v1(value))
    )


def build_outcome_document_v1(body: OutcomeDocumentBodyV1) -> GenericRunOutcomeDocumentV1:
    """从完整 final body 构造独立 hash 文档。

    Args:
        body: 已校验最终 body。

    Returns:
        对应七 final schema 之一的四字段值。

    Raises:
        ValueError: body 或实际包裹字节超界。
    """
    raw = encode_outcome_document_body_v1(body)
    schema = _F0_OUTCOME_SCHEMAS[body.host_invocation_outcome]
    preimage = _f0_encode_bounded(
        _f0_record(
            (
                ("schema_name", schema),
                ("schema_version", CanonicalInteger("1")),
                ("canonical_bytes", _f0_b64(raw, maximum=_F0_DOCUMENT_LIMIT)),
            )
        ),
        max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT,
    )
    return GenericRunOutcomeDocumentV1(schema, 1, raw, _f0_domain_hash("dayu.agent.outcome-document/v1", preimage))


def build_provider_observation_document_v1(body: ProviderObservationBodyV1) -> GenericRunOutcomeDocumentV1:
    """从无 receipt 回边的 provider 输入构造专用文档。

    Args:
        body: provider 观察 body。

    Returns:
        provider-only 四字段值。

    Raises:
        ValueError: body、包裹字节或阶段不合法。
    """
    raw = encode_provider_observation_body_v1(body)
    preimage = _f0_encode_bounded(
        _f0_record(
            (
                ("schema_name", _F0_PROVIDER_SCHEMA),
                ("schema_version", CanonicalInteger("1")),
                ("canonical_bytes", _f0_b64(raw, maximum=_F0_PROVIDER_LIMIT)),
            )
        ),
        max_bytes=_F0_DOCUMENT_TRANSPORT_LIMIT,
    )
    return GenericRunOutcomeDocumentV1(
        _F0_PROVIDER_SCHEMA, 1, raw, _f0_domain_hash("dayu.agent.outcome-document/v1", preimage)
    )


@dataclass(frozen=True, slots=True)
class RunOutcomeEnvelopeV1:
    """完整 final envelope；wire 不包含自身 bytes/hash。"""

    schema_version: int
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    sink_key_sha256: str
    original_attempt_id: UUID
    original_fence: int
    original_token_sha256: str
    initial_completing_attempt_id: UUID
    initial_completing_fence: int
    initial_completing_token_sha256: str
    host_invocation_outcome: HostInvocationOutcomeV1
    result_schema_name: str
    result_schema_version: int
    result_canonical_bytes: bytes
    result_sha256: str
    lifecycle_receipt_set_canonical_bytes: bytes
    lifecycle_receipt_set_sha256: str
    terminal_ordinal: int
    canonical_envelope_bytes: bytes
    envelope_sha256: str

    def __post_init__(self) -> None:
        """验证完整 envelope 与独立文档和全部历史。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 身份、完整字节、schema、历史或哈希错误。
        """
        _validate_run_outcome_envelope_v1(self)


def _node_run_outcome_envelope_v1(value: RunOutcomeEnvelopeV1) -> CanonicalRecord:
    """只投影二十个 wire 字段，避免自身 hash 回边。

    Args:
        value: 完整 envelope。

    Returns:
        精确 wire 节点。

    Raises:
        ValueError: 原始字段类型或边界不合法。
    """
    if type(value) is not RunOutcomeEnvelopeV1:
        raise ValueError("Expected exact RunOutcomeEnvelopeV1")
    return _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
            ("original_fence", _f0_integer(value.original_fence, minimum=1)),
            ("original_token_sha256", _f0_hash(value.original_token_sha256)),
            ("initial_completing_attempt_id", _f0_uuid(value.initial_completing_attempt_id)),
            ("initial_completing_fence", _f0_integer(value.initial_completing_fence, minimum=1)),
            ("initial_completing_token_sha256", _f0_hash(value.initial_completing_token_sha256)),
            ("host_invocation_outcome", _f0_enum_host_invocation_outcome_v1(value.host_invocation_outcome)),
            ("result_schema_name", _f0_text(value.result_schema_name, minimum=1, maximum=96, trim=True)),
            ("result_schema_version", _f0_integer(value.result_schema_version, minimum=1, maximum=_F0_V32_MAX)),
            ("result_canonical_bytes", _f0_b64(value.result_canonical_bytes, maximum=_F0_DOCUMENT_LIMIT)),
            ("result_sha256", _f0_hash(value.result_sha256)),
            (
                "lifecycle_receipt_set_canonical_bytes",
                _f0_b64(value.lifecycle_receipt_set_canonical_bytes, maximum=_F0_SET_LIMIT),
            ),
            ("lifecycle_receipt_set_sha256", _f0_hash(value.lifecycle_receipt_set_sha256)),
            ("terminal_ordinal", _f0_integer(value.terminal_ordinal, minimum=1)),
        )
    )


def encode_run_outcome_envelope_v1(value: RunOutcomeEnvelopeV1) -> bytes:
    """返回精确 wire，完整校验自身 bytes/hash 和交叉关系。

    Args:
        value: 完整 envelope。

    Returns:
        二十字段规范字节。

    Raises:
        ValueError: 任意字段或关系不一致。
    """
    _validate_run_outcome_envelope_v1(value)
    return value.canonical_envelope_bytes


def parse_run_outcome_envelope_v1(raw: bytes) -> RunOutcomeEnvelopeV1:
    """严格读取二十字段 wire 并独立重算 envelope hash。

    Args:
        raw: 完整 wire。

    Returns:
        带自身 bytes/hash 的完整值。

    Raises:
        ValueError: 严格编码、键集、类型或关系错误。
    """
    fields = _f0_fields(
        parse_canonical_json(raw, max_bytes=_F0_ENVELOPE_LIMIT),
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "sink_key_sha256",
            "original_attempt_id",
            "original_fence",
            "original_token_sha256",
            "initial_completing_attempt_id",
            "initial_completing_fence",
            "initial_completing_token_sha256",
            "host_invocation_outcome",
            "result_schema_name",
            "result_schema_version",
            "result_canonical_bytes",
            "result_sha256",
            "lifecycle_receipt_set_canonical_bytes",
            "lifecycle_receipt_set_sha256",
            "terminal_ordinal",
        ),
    )
    return RunOutcomeEnvelopeV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        original_attempt_id=_f0_read_uuid(fields["original_attempt_id"]),
        original_fence=_f0_read_integer(fields["original_fence"], minimum=1),
        original_token_sha256=_f0_hash(_f0_read_text(fields["original_token_sha256"])),
        initial_completing_attempt_id=_f0_read_uuid(fields["initial_completing_attempt_id"]),
        initial_completing_fence=_f0_read_integer(fields["initial_completing_fence"], minimum=1),
        initial_completing_token_sha256=_f0_hash(_f0_read_text(fields["initial_completing_token_sha256"])),
        host_invocation_outcome=HostInvocationOutcomeV1(_f0_read_text(fields["host_invocation_outcome"])),
        result_schema_name=_f0_text(_f0_read_text(fields["result_schema_name"]), minimum=1, maximum=96, trim=True),
        result_schema_version=_f0_read_integer(fields["result_schema_version"], minimum=1, maximum=_F0_V32_MAX),
        result_canonical_bytes=_f0_read_b64(fields["result_canonical_bytes"], maximum=_F0_DOCUMENT_LIMIT),
        result_sha256=_f0_hash(_f0_read_text(fields["result_sha256"])),
        lifecycle_receipt_set_canonical_bytes=_f0_read_b64(
            fields["lifecycle_receipt_set_canonical_bytes"], maximum=_F0_SET_LIMIT
        ),
        lifecycle_receipt_set_sha256=_f0_hash(_f0_read_text(fields["lifecycle_receipt_set_sha256"])),
        terminal_ordinal=_f0_read_integer(fields["terminal_ordinal"], minimum=1),
        canonical_envelope_bytes=raw,
        envelope_sha256=_f0_domain_hash("dayu.agent.outcome-envelope/v1", raw),
    )


def hash_run_outcome_envelope_v1(value: RunOutcomeEnvelopeV1) -> str:
    """计算完整 envelope 的独立域 hash。

    Args:
        value: 完整 envelope。

    Returns:
        独立域 hash。

    Raises:
        ValueError: 字段或关系错误。
    """
    return _f0_domain_hash("dayu.agent.outcome-envelope/v1", encode_run_outcome_envelope_v1(value))


@dataclass(frozen=True, slots=True)
class RunOutcomeSinkReceiptV1:
    """RunOutcomeSinkReceiptV1 的不可变具名合同；构造时校验全部字段。"""

    schema_version: int
    tenant_id: UUID
    sink_key_sha256: str
    envelope_sha256: str
    result_schema_name: str
    result_schema_version: int
    result_sha256: str
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    original_attempt_id: UUID
    original_fence: int
    initial_completing_attempt_id: UUID
    initial_completing_fence: int
    host_invocation_outcome: HostInvocationOutcomeV1
    commit_ordinal: int
    committed_at_utc_us: int

    def __post_init__(self) -> None:
        """校验类型、边界及跨字段关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 合同字段或实际编码不合法。
        """
        encode_run_outcome_sink_receipt_v1(self)


def _node_run_outcome_sink_receipt_v1(value: RunOutcomeSinkReceiptV1) -> CanonicalRecord:
    """构造 RunOutcomeSinkReceiptV1 的精确 wire 投影。

    Args:
        value: 完整具名值。

    Returns:
        严格规范节点。

    Raises:
        ValueError: 字段、类型或关系不合法。
    """
    if type(value) is not RunOutcomeSinkReceiptV1:
        raise ValueError("Expected exact RunOutcomeSinkReceiptV1")
    result = _f0_record(
        (
            ("schema_version", _f0_integer(value.schema_version, minimum=1, maximum=1)),
            ("tenant_id", _f0_uuid(value.tenant_id)),
            ("sink_key_sha256", _f0_hash(value.sink_key_sha256)),
            ("envelope_sha256", _f0_hash(value.envelope_sha256)),
            ("result_schema_name", _f0_text(value.result_schema_name, minimum=1, maximum=96, trim=True)),
            ("result_schema_version", _f0_integer(value.result_schema_version, minimum=1, maximum=_F0_V32_MAX)),
            ("result_sha256", _f0_hash(value.result_sha256)),
            ("job_run_id", _f0_uuid(value.job_run_id)),
            ("correlation_id", _f0_uuid(value.correlation_id)),
            ("reserved_host_run_id", _f0_run(value.reserved_host_run_id)),
            ("original_attempt_id", _f0_uuid(value.original_attempt_id)),
            ("original_fence", _f0_integer(value.original_fence, minimum=1)),
            ("initial_completing_attempt_id", _f0_uuid(value.initial_completing_attempt_id)),
            ("initial_completing_fence", _f0_integer(value.initial_completing_fence, minimum=1)),
            ("host_invocation_outcome", _f0_enum_host_invocation_outcome_v1(value.host_invocation_outcome)),
            ("commit_ordinal", _f0_integer(value.commit_ordinal, minimum=1)),
            ("committed_at_utc_us", _f0_integer(value.committed_at_utc_us, maximum=_F0_TIME_MAX)),
        )
    )
    _validate_run_outcome_sink_receipt_value_v1(value)
    return result


def _parse_run_outcome_sink_receipt_v1_node(value: CanonicalValue) -> RunOutcomeSinkReceiptV1:
    """从闭合键集还原 RunOutcomeSinkReceiptV1。

    Args:
        value: 严格规范节点。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 键集、类型、哈希或关系错误。
    """
    fields = _f0_fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "sink_key_sha256",
            "envelope_sha256",
            "result_schema_name",
            "result_schema_version",
            "result_sha256",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "original_attempt_id",
            "original_fence",
            "initial_completing_attempt_id",
            "initial_completing_fence",
            "host_invocation_outcome",
            "commit_ordinal",
            "committed_at_utc_us",
        ),
    )
    return RunOutcomeSinkReceiptV1(
        schema_version=_f0_read_integer(fields["schema_version"], minimum=1, maximum=1),
        tenant_id=_f0_read_uuid(fields["tenant_id"]),
        sink_key_sha256=_f0_hash(_f0_read_text(fields["sink_key_sha256"])),
        envelope_sha256=_f0_hash(_f0_read_text(fields["envelope_sha256"])),
        result_schema_name=_f0_text(_f0_read_text(fields["result_schema_name"]), minimum=1, maximum=96, trim=True),
        result_schema_version=_f0_read_integer(fields["result_schema_version"], minimum=1, maximum=_F0_V32_MAX),
        result_sha256=_f0_hash(_f0_read_text(fields["result_sha256"])),
        job_run_id=_f0_read_uuid(fields["job_run_id"]),
        correlation_id=_f0_read_uuid(fields["correlation_id"]),
        reserved_host_run_id=_f0_run(_f0_read_text(fields["reserved_host_run_id"])),
        original_attempt_id=_f0_read_uuid(fields["original_attempt_id"]),
        original_fence=_f0_read_integer(fields["original_fence"], minimum=1),
        initial_completing_attempt_id=_f0_read_uuid(fields["initial_completing_attempt_id"]),
        initial_completing_fence=_f0_read_integer(fields["initial_completing_fence"], minimum=1),
        host_invocation_outcome=HostInvocationOutcomeV1(_f0_read_text(fields["host_invocation_outcome"])),
        commit_ordinal=_f0_read_integer(fields["commit_ordinal"], minimum=1),
        committed_at_utc_us=_f0_read_integer(fields["committed_at_utc_us"], maximum=_F0_TIME_MAX),
    )


def encode_run_outcome_sink_receipt_v1(value: RunOutcomeSinkReceiptV1) -> bytes:
    """编码 RunOutcomeSinkReceiptV1 并逐实际字节判界。

    Args:
        value: 完整具名值。

    Returns:
        唯一规范字节。

    Raises:
        ValueError: 合同或编码超界。
    """
    return _f0_encode_bounded(_node_run_outcome_sink_receipt_v1(value), max_bytes=_F0_ACK_LIMIT)


def parse_run_outcome_sink_receipt_v1(raw: bytes) -> RunOutcomeSinkReceiptV1:
    """严格读取 RunOutcomeSinkReceiptV1，不接受修正或额外字段。

    Args:
        raw: 完整规范字节。

    Returns:
        已校验具名值。

    Raises:
        ValueError: 字节、字段或关系不合法。
    """
    return _parse_run_outcome_sink_receipt_v1_node(parse_canonical_json(raw, max_bytes=_F0_ACK_LIMIT))


def hash_run_outcome_sink_receipt_v1(value: RunOutcomeSinkReceiptV1) -> str:
    """计算完整 RunOutcomeSinkReceiptV1 的独立域哈希。

    Args:
        value: 已校验具名值。

    Returns:
        规范域哈希。

    Raises:
        ValueError: 值非法或编码超界。
    """
    return _f0_domain_hash("dayu.agent.outcome-sink-receipt/v1", encode_run_outcome_sink_receipt_v1(value))


def _envelope_identity_v1(value: RunOutcomeEnvelopeV1) -> OutcomeIdentityV1:
    """显式恢复 envelope 的十一字段身份。

    Args:
        value: envelope。

    Returns:
        original 与 initial-completing 完整身份。

    Raises:
        ValueError: 身份或 sink 不合法。
    """
    return OutcomeIdentityV1(
        value.tenant_id,
        value.job_run_id,
        value.correlation_id,
        value.reserved_host_run_id,
        value.sink_key_sha256,
        value.original_attempt_id,
        value.original_fence,
        value.original_token_sha256,
        value.initial_completing_attempt_id,
        value.initial_completing_fence,
        value.initial_completing_token_sha256,
    )


def _validate_run_outcome_envelope_v1(value: RunOutcomeEnvelopeV1) -> None:
    """验证文档、完整历史和 envelope 的同一冻结身份。

    Args:
        value: 带自身 bytes/hash 的完整 envelope。

    Returns:
        无；不发生 sink commit。

    Raises:
        ValueError: OUTCOME_ENVELOPE_INVALID 语义的值错误。
    """
    wire = _f0_encode_bounded(_node_run_outcome_envelope_v1(value), max_bytes=_F0_ENVELOPE_LIMIT)
    if type(value.canonical_envelope_bytes) is not bytes or value.canonical_envelope_bytes != wire:
        raise ValueError("Envelope canonical bytes mismatch")
    _f0_equal(value.envelope_sha256, _f0_domain_hash("dayu.agent.outcome-envelope/v1", wire))
    if value.result_schema_name == _F0_PROVIDER_SCHEMA:
        raise ValueError("Provider input cannot be final envelope result")
    document = GenericRunOutcomeDocumentV1(
        value.result_schema_name, value.result_schema_version, value.result_canonical_bytes, value.result_sha256
    )
    body = parse_outcome_document_body_v1(document.canonical_bytes)
    identity = _envelope_identity_v1(value)
    if (
        body.identity != identity
        or body.host_invocation_outcome is not value.host_invocation_outcome
        or body.terminal_ordinal != value.terminal_ordinal
        or body.lifecycle_receipt_set_sha256 != value.lifecycle_receipt_set_sha256
    ):
        raise ValueError("Final document and envelope mismatch")
    history = parse_receipt_set_v1(value.lifecycle_receipt_set_canonical_bytes)
    _f0_equal(value.lifecycle_receipt_set_sha256, hash_receipt_set_v1(history))
    if (
        history.tenant_id,
        history.job_run_id,
        history.correlation_id,
        history.reserved_host_run_id,
        history.original_attempt_id,
        history.sink_key_sha256,
    ) != (
        identity.tenant_id,
        identity.job_run_id,
        identity.correlation_id,
        identity.reserved_host_run_id,
        identity.original_attempt_id,
        identity.sink_key_sha256,
    ):
        raise ValueError("Full history and final identity mismatch")
    if value.host_invocation_outcome is HostInvocationOutcomeV1.NO_SEND_PROVEN:
        if not isinstance(body.evidence, NoSendEvidenceV1):
            raise ValueError("NO_SEND requires affirmative close proof")
        if any(
            entry.receipt.lifecycle_state
            in (
                ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED,
                ProviderLifecycleStateV1.PROVIDER_IO_ENTERED,
                ProviderLifecycleStateV1.RESPONSE,
                ProviderLifecycleStateV1.DONE,
            )
            for entry in history.entries
        ):
            raise ValueError("Consumed history cannot prove NO_SEND")
        if (
            history.entries
            and body.evidence.authority_close_proof.prior_authority_state is PriorSendAuthorityStateV1.UNISSUED
        ):
            raise ValueError("UNISSUED close proof cannot contain issued SEND_INTENT")


def build_run_outcome_envelope_v1(document: GenericRunOutcomeDocumentV1, history: ReceiptSetV1) -> RunOutcomeEnvelopeV1:
    """从已经冻结的 final 文档和完整历史构造 envelope。

    Args:
        document: 七种 final schema 之一的文档。
        history: 全部有序 receipt。

    Returns:
        严格验证的 envelope。

    Raises:
        ValueError: 阶段、交叉关系或实际字节超界。
    """
    if document.schema_name == _F0_PROVIDER_SCHEMA:
        raise ValueError("Provider observation is not a final document")
    body = parse_outcome_document_body_v1(document.canonical_bytes)
    identity = body.identity
    fields = _f0_fields(
        _node_outcome_identity_v1(identity),
        (
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "sink_key_sha256",
            "original_attempt_id",
            "original_fence",
            "original_token_sha256",
            "initial_completing_attempt_id",
            "initial_completing_fence",
            "initial_completing_token_sha256",
        ),
    )
    wire = _f0_record(
        tuple(fields.items())
        + (
            ("schema_version", CanonicalInteger("1")),
            ("host_invocation_outcome", body.host_invocation_outcome.value),
            ("result_schema_name", document.schema_name),
            ("result_schema_version", _f0_integer(document.schema_version, minimum=1, maximum=_F0_V32_MAX)),
            ("result_canonical_bytes", _f0_b64(document.canonical_bytes, maximum=_F0_DOCUMENT_LIMIT)),
            ("result_sha256", document.sha256),
            ("lifecycle_receipt_set_canonical_bytes", _f0_b64(encode_receipt_set_v1(history), maximum=_F0_SET_LIMIT)),
            ("lifecycle_receipt_set_sha256", hash_receipt_set_v1(history)),
            ("terminal_ordinal", _f0_integer(body.terminal_ordinal, minimum=1)),
        )
    )
    return parse_run_outcome_envelope_v1(_f0_encode_bounded(wire, max_bytes=_F0_ENVELOPE_LIMIT))


def _validate_run_outcome_sink_receipt_value_v1(value: RunOutcomeSinkReceiptV1) -> None:
    """校验 ACK 自身闭合类型与 schema 关系。

    Args:
        value: 十七字段 ACK。

    Returns:
        无；完整 E 与 PG 时间匹配另由显式 helper 校验。

    Raises:
        ValueError: schema、版本或 sink 不匹配。
    """
    if (
        value.result_schema_version != 1
        or _F0_OUTCOME_SCHEMAS[value.host_invocation_outcome] != value.result_schema_name
    ):
        raise ValueError("ACK final schema mismatch")
    _f0_equal(
        value.sink_key_sha256,
        hash_sink_key_input_v1(
            SinkKeyInputV1(1, value.tenant_id, value.job_run_id, value.correlation_id, value.reserved_host_run_id)
        ),
    )


def validate_run_outcome_sink_receipt_v1(
    receipt: RunOutcomeSinkReceiptV1, envelope: RunOutcomeEnvelopeV1, *, expected_committed_at_utc_us: int
) -> None:
    """匹配 ACK、冻结 E 和独立读回的原 PG 提交时间。

    Args:
        receipt: 完整 ACK。
        envelope: 冻结 E。
        expected_committed_at_utc_us: 原持久行的时间，不是新 clock。

    Returns:
        无；不从 ACK 生成业务 Completion。

    Raises:
        ValueError: OUTCOME_RECEIPT_INVALID 语义的字段不匹配。
    """
    encode_run_outcome_sink_receipt_v1(receipt)
    encode_run_outcome_envelope_v1(envelope)
    _f0_integer(expected_committed_at_utc_us, maximum=_F0_TIME_MAX)
    if (
        receipt.tenant_id,
        receipt.job_run_id,
        receipt.correlation_id,
        receipt.reserved_host_run_id,
        receipt.sink_key_sha256,
        receipt.envelope_sha256,
        receipt.result_schema_name,
        receipt.result_schema_version,
        receipt.result_sha256,
        receipt.original_attempt_id,
        receipt.original_fence,
        receipt.initial_completing_attempt_id,
        receipt.initial_completing_fence,
        receipt.host_invocation_outcome,
        receipt.commit_ordinal,
        receipt.committed_at_utc_us,
    ) != (
        envelope.tenant_id,
        envelope.job_run_id,
        envelope.correlation_id,
        envelope.reserved_host_run_id,
        envelope.sink_key_sha256,
        envelope.envelope_sha256,
        envelope.result_schema_name,
        envelope.result_schema_version,
        envelope.result_sha256,
        envelope.original_attempt_id,
        envelope.original_fence,
        envelope.initial_completing_attempt_id,
        envelope.initial_completing_fence,
        envelope.host_invocation_outcome,
        envelope.terminal_ordinal,
        expected_committed_at_utc_us,
    ):
        raise ValueError("ACK does not match frozen envelope and original PG time")


class RunOutcomeSinkProtocol(Protocol):
    """RunOutcomeSinkProtocol 的纯协议；不提供默认效果实现。"""

    async def commit(self, envelope: RunOutcomeEnvelopeV1) -> RunOutcomeSinkReceiptV1:
        """提交完整冻结 envelope，由实现负责持久语义。

        Args:
            envelope: 合同声明的完整输入。

        Returns:
            RunOutcomeSinkReceiptV1；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...

    async def readback(self, sink_key_sha256: str) -> RunOutcomeSinkReceiptV1 | None:
        """读取原 sink receipt，unknown 不当作缺失。

        Args:
            sink_key_sha256: 合同声明的完整输入。

        Returns:
            RunOutcomeSinkReceiptV1 | None；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...


class ProviderRequestLifecycleProtocol(Protocol):
    """ProviderRequestLifecycleProtocol 的纯协议；不提供默认效果实现。"""

    async def commit_send_intent(
        self, authority: ProviderSendAuthorityV1, request_ordinal: int, request_fingerprint: str
    ) -> RunProviderReceiptV1:
        """提交 frozen request 的 SEND_INTENT。

        Args:
            authority: 合同声明的完整输入。
            request_ordinal: exact int 且恒为0。
            request_fingerprint: 合同声明的完整输入。

        Returns:
            RunProviderReceiptV1；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...

    async def consume_logical_ponr(
        self, authority: ProviderSendAuthorityV1, request_ordinal: int, request_fingerprint: str
    ) -> RunProviderReceiptV1:
        """消费唯一 logical PONR。

        Args:
            authority: 合同声明的完整输入。
            request_ordinal: exact int 且恒为0。
            request_fingerprint: 合同声明的完整输入。

        Returns:
            RunProviderReceiptV1；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...

    async def enter_provider_io(
        self, authority: ProviderSendAuthorityV1, request_ordinal: int, request_fingerprint: str
    ) -> RunProviderReceiptV1:
        """记录真正进入 provider IO。

        Args:
            authority: 合同声明的完整输入。
            request_ordinal: exact int 且恒为0。
            request_fingerprint: 合同声明的完整输入。

        Returns:
            RunProviderReceiptV1；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...

    async def record_provider_outcome(
        self, authority: ProviderSendAuthorityV1, request_ordinal: int, outcome: GenericRunOutcomeDocumentV1
    ) -> RunProviderReceiptV1:
        """只记录独立 provider-observation 输入。

        Args:
            authority: 合同声明的完整输入。
            request_ordinal: exact int 且恒为0。
            outcome: 合同声明的完整输入。

        Returns:
            RunProviderReceiptV1；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...

    async def readback(
        self, authority: ProviderSendAuthorityV1, request_ordinal: int, request_fingerprint: str
    ) -> RunProviderReceiptV1 | None:
        """读取最高连续 ordinal 的已持久 receipt。

        Args:
            authority: 合同声明的完整输入。
            request_ordinal: exact int 且恒为0。
            request_fingerprint: 合同声明的完整输入。

        Returns:
            RunProviderReceiptV1 | None；不能由类型声明推断效果已经发生。

        Raises:
            ValueError: 具体 owner 检查输入无效。
        """
        ...


ProviderObservationAuthorityV1: TypeAlias = tuple[UUID, UUID, UUID, str, UUID, UUID, int, int, int, int, str, str, str]
_RuntimeContextFieldV1: TypeAlias = (
    int | str | UUID | ProviderSendAuthorityV1 | RunOutcomeSinkProtocol | ProviderRequestLifecycleProtocol
)


class ModelInvocationRuntimeContextV1:
    """只在内存传递 actual 引用的不可变 context；不属于 JSON DTO。"""

    __slots__ = (
        "_schema_version",
        "_tenant_id",
        "_job_run_id",
        "_correlation_id",
        "_reserved_host_run_id",
        "_original_invocation_attempt_id",
        "_sink_key_sha256",
        "_provider_send_authority",
        "_outcome_sink",
        "_provider_lifecycle",
    )

    _schema_version: int
    _tenant_id: UUID
    _job_run_id: UUID
    _correlation_id: UUID
    _reserved_host_run_id: str
    _original_invocation_attempt_id: UUID
    _sink_key_sha256: str
    _provider_send_authority: ProviderSendAuthorityV1
    _outcome_sink: RunOutcomeSinkProtocol
    _provider_lifecycle: ProviderRequestLifecycleProtocol

    def __init__(
        self,
        *,
        schema_version: int,
        tenant_id: UUID,
        job_run_id: UUID,
        correlation_id: UUID,
        reserved_host_run_id: str,
        original_invocation_attempt_id: UUID,
        sink_key_sha256: str,
        provider_send_authority: ProviderSendAuthorityV1,
        outcome_sink: RunOutcomeSinkProtocol,
        provider_lifecycle: ProviderRequestLifecycleProtocol,
    ) -> None:
        """保留六身份标量和三个 actual 引用。

        Args:
            schema_version: 固定版本1。
            tenant_id: 已冻结的原始身份标量。
            job_run_id: 已冻结的原始身份标量。
            correlation_id: 已冻结的原始身份标量。
            reserved_host_run_id: 已冻结的原始身份标量。
            original_invocation_attempt_id: 已冻结的原始身份标量。
            sink_key_sha256: 已绑定的原始值或 actual 对象引用。
            provider_send_authority: 已绑定的原始值或 actual 对象引用。
            outcome_sink: 已绑定的原始值或 actual 对象引用。
            provider_lifecycle: 已绑定的原始值或 actual 对象引用。

        Returns:
            无。

        Raises:
            ValueError: 固定版本、身份或 authority 绑定不合法。
        """
        _f0_integer(schema_version, minimum=1, maximum=1)
        ProviderObservationIdentityV1(
            tenant_id, job_run_id, correlation_id, reserved_host_run_id, original_invocation_attempt_id, sink_key_sha256
        )
        encode_provider_send_authority_v1(provider_send_authority)
        if (
            provider_send_authority.correlation_id,
            provider_send_authority.reserved_host_run_id,
            provider_send_authority.sink_key_sha256,
        ) != (correlation_id, reserved_host_run_id, sink_key_sha256):
            raise ValueError("Runtime context authority mismatch")
        if outcome_sink is None or provider_lifecycle is None:
            raise ValueError("Runtime context requires actual ports")
        object.__setattr__(self, "_schema_version", schema_version)
        object.__setattr__(self, "_tenant_id", tenant_id)
        object.__setattr__(self, "_job_run_id", job_run_id)
        object.__setattr__(self, "_correlation_id", correlation_id)
        object.__setattr__(self, "_reserved_host_run_id", reserved_host_run_id)
        object.__setattr__(self, "_original_invocation_attempt_id", original_invocation_attempt_id)
        object.__setattr__(self, "_sink_key_sha256", sink_key_sha256)
        object.__setattr__(self, "_provider_send_authority", provider_send_authority)
        object.__setattr__(self, "_outcome_sink", outcome_sink)
        object.__setattr__(self, "_provider_lifecycle", provider_lifecycle)

    @property
    def schema_version(self) -> int:
        """读取原始 schema_version。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._schema_version

    @property
    def tenant_id(self) -> UUID:
        """读取原始 tenant_id。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._tenant_id

    @property
    def job_run_id(self) -> UUID:
        """读取原始 job_run_id。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._job_run_id

    @property
    def correlation_id(self) -> UUID:
        """读取原始 correlation_id。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._correlation_id

    @property
    def reserved_host_run_id(self) -> str:
        """读取原始 reserved_host_run_id。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._reserved_host_run_id

    @property
    def original_invocation_attempt_id(self) -> UUID:
        """读取原始 original_invocation_attempt_id。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._original_invocation_attempt_id

    @property
    def sink_key_sha256(self) -> str:
        """读取原始 sink_key_sha256。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._sink_key_sha256

    @property
    def provider_send_authority(self) -> ProviderSendAuthorityV1:
        """读取原始 provider_send_authority。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._provider_send_authority

    @property
    def outcome_sink(self) -> RunOutcomeSinkProtocol:
        """读取原始 outcome_sink。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._outcome_sink

    @property
    def provider_lifecycle(self) -> ProviderRequestLifecycleProtocol:
        """读取原始 provider_lifecycle。

        Args:
            无。

        Returns:
            初始化时的原值或同一 actual 引用。

        Raises:
            无。
        """
        return self._provider_lifecycle

    def bound_parameters_v1(self) -> ProviderObservationAuthorityV1:
        """显式投影原13标量；不包含 port 或新 clock。

        Args:
            无。

        Returns:
            固定顺序的十三参数。

        Raises:
            无。
        """
        authority = self._provider_send_authority
        return (
            self._tenant_id,
            self._job_run_id,
            self._correlation_id,
            self._reserved_host_run_id,
            self._original_invocation_attempt_id,
            authority.send_authority_id,
            authority.send_authority_fence,
            authority.transaction_now_utc_us,
            authority.send_authority_expires_at_utc_us,
            authority.start_dispatch_version,
            self._sink_key_sha256,
            authority.binding_fingerprint,
            authority.authority_fingerprint,
        )

    def __setattr__(self, name: str, value: _RuntimeContextFieldV1) -> NoReturn:
        """拒绝构造后的字段替换。

        Args:
            name: 待写属性。
            value: 待写值。

        Returns:
            不返回。

        Raises:
            TypeError: context 不可变。
        """
        raise TypeError("Runtime context is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        """拒绝删除 context 引用。

        Args:
            name: 待删属性。

        Returns:
            不返回。

        Raises:
            TypeError: context 不可变。
        """
        raise TypeError("Runtime context is immutable")

    def __getstate__(self) -> NoReturn:
        """拒绝状态序列化。

        Args:
            无。

        Returns:
            不返回。

        Raises:
            TypeError: context 只允许内存引用传播。
        """
        raise TypeError("Runtime context is not serializable")

    def __reduce_ex__(self, protocol: SupportsIndex) -> NoReturn:
        """拒绝 pickle 协议。

        Args:
            protocol: pickle 协议号。

        Returns:
            不返回。

        Raises:
            TypeError: context 不能 pickle。
        """
        raise TypeError("Runtime context is not serializable")

    def __reduce__(self) -> NoReturn:
        """拒绝通用 reduce。

        Args:
            无。

        Returns:
            不返回。

        Raises:
            TypeError: context 不能 reduce。
        """
        raise TypeError("Runtime context is not serializable")

    def __copy__(self) -> NoReturn:
        """拒绝浅复制 actual 引用容器。

        Args:
            无。

        Returns:
            不返回。

        Raises:
            TypeError: 必须传播同一 context。
        """
        raise TypeError("Runtime context cannot be copied")

    def __deepcopy__(self, memo: dict[int, ModelInvocationRuntimeContextV1]) -> NoReturn:
        """拒绝深复制 context。

        Args:
            memo: copy 模块的 memo。

        Returns:
            不返回。

        Raises:
            TypeError: actual 引用必须保持身份。
        """
        raise TypeError("Runtime context cannot be copied")


def _validate_observation_authority_v1(authority: ProviderObservationAuthorityV1) -> None:
    """检查原13参数与内嵌 authority 的标量关系。

    Args:
        authority: 固定顺序的完整参数。

    Returns:
        无；不进行 H4 真验。

    Raises:
        ValueError: 类型、版本、身份或 sink 不一致。
    """
    if type(authority) is not tuple or len(authority) != 13:
        raise ValueError("Expected exact thirteen authority parameters")
    tenant, job, correlation, run, original, send_id, fence, issued, expiry, start, sink, binding, fingerprint = (
        authority
    )
    ProviderObservationIdentityV1(tenant, job, correlation, run, original, sink)
    ProviderSendAuthorityV1(1, correlation, run, send_id, fence, expiry, start, issued, sink, binding, fingerprint)


def _validate_observation_binding_v1(
    authority: ProviderObservationAuthorityV1, document: GenericRunOutcomeDocumentV1
) -> ProviderObservationBodyV1:
    """校验 provider-only 文档与原13参数的精确身份。

    Args:
        authority: 原完整 authority 参数。
        document: 独立 provider 输入文档。

    Returns:
        已校验 provider body。

    Raises:
        ValueError: 阶段、身份或 authority fingerprint 不一致。
    """
    _validate_observation_authority_v1(authority)
    encode_generic_run_outcome_document_v1(document)
    if document.schema_name != _F0_PROVIDER_SCHEMA:
        raise ValueError("Final document cannot be provider input")
    body = parse_provider_observation_body_v1(document.canonical_bytes)
    identity = body.identity
    if (
        identity.tenant_id,
        identity.job_run_id,
        identity.correlation_id,
        identity.reserved_host_run_id,
        identity.original_attempt_id,
        identity.sink_key_sha256,
        body.authority_fingerprint,
    ) != (authority[0], authority[1], authority[2], authority[3], authority[4], authority[10], authority[12]):
        raise ValueError("Provider observation authority identity mismatch")
    return body


def _f0_cbor_head(major: int, value: int) -> bytes:
    """构造 fixed CBOR 的最短 definite head。

    Args:
        major: 调用点固定的 major 类型。
        value: 非负 uint64 参数。

    Returns:
        最短 head 字节。

    Raises:
        ValueError: 类型或范围不合法。
    """
    if type(value) is not int or not 0 <= value <= 18446744073709551615:
        raise ValueError("Invalid CBOR unsigned argument")
    if value < 24:
        return bytes(((major << 5) | value,))
    if value <= 255:
        return bytes(((major << 5) | 24, value))
    if value <= 65535:
        return bytes(((major << 5) | 25,)) + value.to_bytes(2, "big")
    if value <= 4294967295:
        return bytes(((major << 5) | 26,)) + value.to_bytes(4, "big")
    return bytes(((major << 5) | 27,)) + value.to_bytes(8, "big")


def _f0_cbor_bytes(value: bytes) -> bytes:
    """编码 definite bstr。

    Args:
        value: 调用点已判界的 bytes。

    Returns:
        最短长度 head 与全部内容。

    Raises:
        ValueError: 长度不能编码。
    """
    return _f0_cbor_head(2, len(value)) + value


def _f0_cbor_text(value: str) -> bytes:
    """编码 strict UTF8 tstr。

    Args:
        value: 调用点已验证的文本。

    Returns:
        最短长度 head 和完整 UTF8。

    Raises:
        UnicodeError: 非法 UTF8 文本。
    """
    raw = value.encode("utf-8", errors="strict")
    return _f0_cbor_head(3, len(raw)) + raw


def _authority_cbor_v1(value: ProviderObservationAuthorityV1) -> bytes:
    """按原13顺序编码固定 integer-key authority map。

    Args:
        value: 已冻结的十三参数。

    Returns:
        含 persisted issued/expiry 的完整 map。

    Raises:
        ValueError: 标量或身份关系不合法。
    """
    _validate_observation_authority_v1(value)
    fields = (
        _f0_cbor_bytes(value[0].bytes),
        _f0_cbor_bytes(value[1].bytes),
        _f0_cbor_bytes(value[2].bytes),
        _f0_cbor_text(value[3]),
        _f0_cbor_bytes(value[4].bytes),
        _f0_cbor_bytes(value[5].bytes),
        _f0_cbor_head(0, value[6]),
        _f0_cbor_head(0, value[7]),
        _f0_cbor_head(0, value[8]),
        _f0_cbor_head(0, value[9]),
        _f0_cbor_bytes(bytes.fromhex(value[10])),
        _f0_cbor_bytes(bytes.fromhex(value[11])),
        _f0_cbor_bytes(bytes.fromhex(value[12])),
    )
    return _f0_cbor_head(5, 13) + b"".join(_f0_cbor_head(0, key) + raw for key, raw in enumerate(fields))


class _F0CborReader:
    """只读 fixed CBOR 的顺序解析器；先检查 key 再提取值。"""

    __slots__ = ("_raw", "_offset")

    def __init__(self, raw: bytes) -> None:
        """冻结完整有界输入。

        Args:
            raw: 完整 append 字节。

        Returns:
            无。

        Raises:
            ValueError: 类型或实际大小错误。
        """
        if type(raw) is not bytes or not 1 <= len(raw) <= _F0_APPEND_LIMIT:
            raise ValueError("Invalid CBOR input bound")
        self._raw = raw
        self._offset = 0

    def take(self, size: int) -> bytes:
        """读取准确数量，不接受截断。

        Args:
            size: 所需原始字节数。

        Returns:
            原输入切片。

        Raises:
            ValueError: 长度或 EOF 错误。
        """
        end = self._offset + size
        if size < 0 or end > len(self._raw):
            raise ValueError("Truncated CBOR")
        raw = self._raw[self._offset : end]
        self._offset = end
        return raw

    def head(self, expected_major: int) -> int:
        """读取最短 definite head，拒绝其它 major 和非最短编码。

        Args:
            expected_major: 唯一允许的类型。

        Returns:
            uint 参数。

        Raises:
            ValueError: type/tag/indefinite/float/bool 或非最短 head。
        """
        first = self.take(1)[0]
        if first >> 5 != expected_major:
            raise ValueError("Unexpected CBOR type")
        additional = first & 31
        if additional < 24:
            return additional
        if additional == 24:
            size, minimum = 1, 24
        elif additional == 25:
            size, minimum = 2, 256
        elif additional == 26:
            size, minimum = 4, 65536
        elif additional == 27:
            size, minimum = 8, 4294967296
        else:
            raise ValueError("Indefinite or reserved CBOR head")
        value = int.from_bytes(self.take(size), "big")
        if value < minimum:
            raise ValueError("Nonminimal CBOR head")
        return value

    def map_size(self, expected: int) -> None:
        """检查精确 map 大小。

        Args:
            expected: 唯一允许的键数量。

        Returns:
            无。

        Raises:
            ValueError: 多、少、重复或其它 map 形状。
        """
        if self.head(5) != expected:
            raise ValueError("Unexpected CBOR map size")

    def key(self, expected: int) -> None:
        """按顺序检查 exact uint key，防止 duplicate collapse。

        Args:
            expected: 下一唯一允许 key。

        Returns:
            无。

        Raises:
            ValueError: bool、重复、乱序、多余或缺失 key。
        """
        if self.head(0) != expected:
            raise ValueError("Unexpected CBOR map key")

    def unsigned(self, key: int) -> int:
        """读取指定 key 的 uint 值。

        Args:
            key: 下一个固定 key。

        Returns:
            非负 integer。

        Raises:
            ValueError: key 或值类型不合法。
        """
        self.key(key)
        return self.head(0)

    def binary(self, key: int, *, maximum: int, exact: int | None = None) -> bytes:
        """读取固定 key 的有界 bstr。

        Args:
            key: 下一固定 key。
            maximum: 最大字节数。
            exact: 声明时要求精确长度。

        Returns:
            全部原始字节。

        Raises:
            ValueError: key、类型、长度或 EOF 错误。
        """
        self.key(key)
        size = self.head(2)
        if size > maximum or (exact is not None and size != exact):
            raise ValueError("Invalid CBOR bstr length")
        return self.take(size)

    def text(self, key: int, *, maximum: int) -> str:
        """读取固定 key 的规范 UTF8 文本。

        Args:
            key: 下一固定 key。
            maximum: 最大 UTF8 字节。

        Returns:
            未规范化、未裁剪的原始文本。

        Raises:
            ValueError: key、UTF8、NFC 或长度不合法。
        """
        self.key(key)
        size = self.head(3)
        if size > maximum:
            raise ValueError("CBOR text bound")
        try:
            value = self.take(size).decode("utf-8", errors="strict")
        except UnicodeError as error:
            raise ValueError("Invalid CBOR UTF8") from error
        return _f0_text(value, minimum=1, maximum=maximum)

    def finish(self) -> None:
        """要求完整 EOF，拒绝尾随字节。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 尚有尾随字节。
        """
        if self._offset != len(self._raw):
            raise ValueError("Trailing CBOR bytes")


def _read_authority_cbor_v1(reader: _F0CborReader) -> ProviderObservationAuthorityV1:
    """按顺序还原完整 authority，永不先折叠为 dict。

    Args:
        reader: 位于 authority map 头的 reader。

    Returns:
        原13参数。

    Raises:
        ValueError: 固定键、类型、最短编码或身份不合法。
    """
    reader.map_size(13)
    tenant = UUID(bytes=reader.binary(0, maximum=16, exact=16))
    job = UUID(bytes=reader.binary(1, maximum=16, exact=16))
    correlation = UUID(bytes=reader.binary(2, maximum=16, exact=16))
    run = reader.text(3, maximum=256)
    original = UUID(bytes=reader.binary(4, maximum=16, exact=16))
    send_id = UUID(bytes=reader.binary(5, maximum=16, exact=16))
    fence = reader.unsigned(6)
    issued = reader.unsigned(7)
    expiry = reader.unsigned(8)
    start = reader.unsigned(9)
    sink = reader.binary(10, maximum=32, exact=32).hex()
    binding = reader.binary(11, maximum=32, exact=32).hex()
    fingerprint = reader.binary(12, maximum=32, exact=32).hex()
    result = (
        tenant,
        job,
        correlation,
        run,
        original,
        send_id,
        fence,
        issued,
        expiry,
        start,
        sink,
        binding,
        fingerprint,
    )
    _validate_observation_authority_v1(result)
    return result


@dataclass(frozen=True, slots=True)
class ProviderObservationAppendPayloadV1:
    """原 Host append 的 fixed CBOR 值，三个固定 map 字段。"""

    schema_version: int
    authority: ProviderObservationAuthorityV1
    document: GenericRunOutcomeDocumentV1

    def __post_init__(self) -> None:
        """检查原固定版本、完整身份和实际 CBOR 大小。

        Args:
            无。

        Returns:
            无。

        Raises:
            ValueError: 任意输入不合法。
        """
        encode_provider_observation_append_payload_v1(self)


def encode_provider_observation_append_payload_v1(value: ProviderObservationAppendPayloadV1) -> bytes:
    """编码 fixed append map，独立限制全部实际字节。

    Args:
        value: 完整 append 值。

    Returns:
        精确最短 fixed CBOR。

    Raises:
        ValueError: 类型、阶段、身份、版本或实际长度错误。
    """
    if type(value) is not ProviderObservationAppendPayloadV1:
        raise ValueError("Expected exact append payload")
    _f0_integer(value.schema_version, minimum=1, maximum=1)
    _validate_observation_binding_v1(value.authority, value.document)
    document = value.document
    doc_map = _f0_cbor_head(5, 4) + b"".join(
        (
            _f0_cbor_head(0, 0),
            _f0_cbor_text(document.schema_name),
            _f0_cbor_head(0, 1),
            _f0_cbor_head(0, document.schema_version),
            _f0_cbor_head(0, 2),
            _f0_cbor_bytes(document.canonical_bytes),
            _f0_cbor_head(0, 3),
            _f0_cbor_bytes(bytes.fromhex(document.sha256)),
        )
    )
    raw = _f0_cbor_head(5, 3) + b"".join(
        (
            _f0_cbor_head(0, 0),
            _f0_cbor_head(0, 1),
            _f0_cbor_head(0, 1),
            _authority_cbor_v1(value.authority),
            _f0_cbor_head(0, 2),
            doc_map,
        )
    )
    if len(raw) > _F0_APPEND_LIMIT:
        raise ValueError("Append request exceeds actual CBOR bound")
    return raw


def parse_provider_observation_append_payload_v1(raw: bytes) -> ProviderObservationAppendPayloadV1:
    """逐 key 读取 fixed append map 并验证完整重编码相等。

    Args:
        raw: 完整 fixed CBOR。

    Returns:
        已验证具名 append 值。

    Raises:
        ValueError: 任意非固定编码、未知字段、阶段或身份错误。
    """
    reader = _F0CborReader(raw)
    reader.map_size(3)
    schema = reader.unsigned(0)
    reader.key(1)
    authority = _read_authority_cbor_v1(reader)
    reader.key(2)
    reader.map_size(4)
    name = reader.text(0, maximum=96)
    version = reader.unsigned(1)
    body = reader.binary(2, maximum=_F0_PROVIDER_LIMIT)
    document_hash = reader.binary(3, maximum=32, exact=32).hex()
    reader.finish()
    value = ProviderObservationAppendPayloadV1(
        schema, authority, GenericRunOutcomeDocumentV1(name, version, body, document_hash)
    )
    if encode_provider_observation_append_payload_v1(value) != raw:
        raise ValueError("Fixed CBOR roundtrip mismatch")
    return value


def encode_provider_observation_event_key_v1(value: ProviderObservationAppendPayloadV1) -> bytes:
    """编码完整 authority、ordinal 与 state 的 event key。

    Args:
        value: 完整且已校验 append 值。

    Returns:
        包含原 persisted issued/expiry、排除 body/hash/reason/新 clock 的 fixed CBOR。

    Raises:
        ValueError: 阶段、身份或字段不合法。
    """
    encode_provider_observation_append_payload_v1(value)
    body = parse_provider_observation_body_v1(value.document.canonical_bytes)
    return _f0_cbor_head(5, 4) + b"".join(
        (
            _f0_cbor_head(0, 0),
            _f0_cbor_head(0, 1),
            _f0_cbor_head(0, 1),
            _authority_cbor_v1(value.authority),
            _f0_cbor_head(0, 2),
            _f0_cbor_head(0, body.request_ordinal),
            _f0_cbor_head(0, 3),
            _f0_cbor_text(body.lifecycle_state.value),
        )
    )


def hash_provider_observation_append_payload_v1(value: ProviderObservationAppendPayloadV1) -> str:
    """计算完整 request 的独立长度哈希。

    Args:
        value: append 值。

    Returns:
        domain、NUL、u64be实际长度和全部 CBOR 的 SHA256。

    Raises:
        ValueError: request 不合法。
    """
    raw = encode_provider_observation_append_payload_v1(value)
    return hashlib.sha256(
        b"DAYU_HOST_PROVIDER_OBSERVATION_APPEND_REQUEST_V1\x00" + len(raw).to_bytes(8, "big") + raw
    ).hexdigest()


def hash_provider_observation_event_key_v1(value: ProviderObservationAppendPayloadV1) -> str:
    """计算独立 event key 长度哈希，不与 request hash 混用。

    Args:
        value: append 值。

    Returns:
        event key 的独立 SHA256。

    Raises:
        ValueError: 输入不合法。
    """
    raw = encode_provider_observation_event_key_v1(value)
    return hashlib.sha256(
        b"DAYU_HOST_PROVIDER_OBSERVATION_EVENT_KEY_V1\x00" + len(raw).to_bytes(8, "big") + raw
    ).hexdigest()


def validate_new_provider_observation_v1(payload: ProviderObservationAppendPayloadV1, history: ReceiptSetV1) -> None:
    """校验新观察的纯值阶段关系，不创建 receipt、时间或 durable 事件。

    Args:
        payload: 已冻结原始 append 输入。
        history: 当前完整连续历史，不是 latest readback 单条。

    Returns:
        无；真实准入、持久化和 producer 观察仍由各 owner 证明。

    Raises:
        ValueError: 缺 SEND、非法边、terminal late、身份或已知观察冲突。
    """
    body = _validate_observation_binding_v1(payload.authority, payload.document)
    encode_receipt_set_v1(history)
    identity = body.identity
    if (
        history.tenant_id,
        history.job_run_id,
        history.correlation_id,
        history.reserved_host_run_id,
        history.original_attempt_id,
        history.sink_key_sha256,
    ) != (
        identity.tenant_id,
        identity.job_run_id,
        identity.correlation_id,
        identity.reserved_host_run_id,
        identity.original_attempt_id,
        identity.sink_key_sha256,
    ):
        raise ValueError("Provider input and full history identity mismatch")
    if not history.entries:
        raise ValueError("Provider outcome cannot create missing SEND_INTENT")
    latest = history.entries[-1]
    if body.request_fingerprint != latest.request_fingerprint:
        raise ValueError("Provider outcome request fingerprint mismatch")
    if (
        body.lifecycle_state not in _F0_HISTORY_EDGES[latest.receipt.lifecycle_state]
        or len(history.entries) >= _F0_MAX_ENTRIES
    ):
        raise ValueError("New provider observation is late or violates lifecycle edge")
    previous = latest.receipt
    for old, new in (
        (previous.route_sha256, body.route_sha256),
        (previous.model_sha256, body.model_sha256),
        (previous.account_sha256, body.account_sha256),
    ):
        if old is not None and old != new:
            raise ValueError("Provider observation changed known routing facts")
    before = parse_usage_observation_v1(previous.usage_observation_bytes)
    after = parse_usage_observation_v1(body.usage_observation_bytes)
    for old_counter, new_counter in zip(_usage_counters(before), _usage_counters(after), strict=True):
        if old_counter is not None and old_counter != new_counter:
            raise ValueError("Provider observation changed known usage")
    pio = next(
        (
            entry
            for entry in history.entries
            if entry.receipt.lifecycle_state is ProviderLifecycleStateV1.PROVIDER_IO_ENTERED
        ),
        None,
    )
    if pio is None:
        if body.provider_operation_identity_state is not ProviderOperationIdentityStateV1.NOT_OBSERVED:
            raise ValueError("Provider operation cannot exist before PIO")
    elif (
        body.provider_operation_identity_state is not pio.provider_operation_identity_state
        or body.provider_request_id != pio.receipt.provider_request_id
    ):
        raise ValueError("Provider observation changed PIO operation identity")
    if body.observation_reason is ProviderObservationReasonV1.CONSUMED_NO_IO:
        if pio is not None or latest.receipt.lifecycle_state is not ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED:
            raise ValueError("CONSUMED_NO_IO requires consumed history without PIO")


def validate_provider_observation_replay_v1(
    original: ProviderObservationAppendPayloadV1,
    candidate: ProviderObservationAppendPayloadV1,
    original_entry: ReceiptEntryV1,
) -> ReceiptEntryV1:
    """对比完整原始输入并返回同一已持久 entry 值；不采样新时间。

    Args:
        original: owner 从原 operation receipt 读取的完整原输入。
        candidate: 待重放完整输入。
        original_entry: owner 读取的该原 event entry，不是 latest receipt。

    Returns:
        同一个 original_entry，保持原 time、ordinal 和引用。

    Raises:
        ValueError: event、完整 bytes/reason 或原 entry 映射不匹配。
    """
    original_raw = encode_provider_observation_append_payload_v1(original)
    candidate_raw = encode_provider_observation_append_payload_v1(candidate)
    if (
        encode_provider_observation_event_key_v1(original) != encode_provider_observation_event_key_v1(candidate)
        or original_raw != candidate_raw
    ):
        raise ValueError("Provider event observation conflict")
    _node_receipt_entry_v1(original_entry)
    body = parse_provider_observation_body_v1(original.document.canonical_bytes)
    receipt = original_entry.receipt
    if (
        receipt.run_id,
        receipt.request_ordinal,
        receipt.lifecycle_state,
        receipt.route_sha256,
        receipt.model_sha256,
        receipt.account_sha256,
        receipt.provider_request_id,
        receipt.usage_observation_bytes,
        receipt.usage_observation_sha256,
        original_entry.request_fingerprint,
        original_entry.provider_operation_identity_state,
    ) != (
        body.identity.reserved_host_run_id,
        body.request_ordinal,
        body.lifecycle_state,
        body.route_sha256,
        body.model_sha256,
        body.account_sha256,
        body.provider_request_id,
        body.usage_observation_bytes,
        body.usage_observation_sha256,
        body.request_fingerprint,
        body.provider_operation_identity_state,
    ):
        raise ValueError("Original event entry does not match original provider input")
    return original_entry


class _F0ByteLimitError(ValueError):
    """只代表已完整合法编码后的实际字节超界。"""


def _f0_encoding_upper_bound(value: CanonicalValue) -> int:
    """迭代计算规范节点的保守编码长度，避免把格式错误当超界。

    Args:
        value: 待编码规范节点。

    Returns:
        包含转义余量的有限字节上界，不形成新准入上限。

    Raises:
        ValueError: 未声明节点类型。
    """
    stack = [value]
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
                stack.append(key)
                stack.append(child)
        else:
            raise ValueError("Unknown canonical node")
    return size


def _f0_encode_bounded(value: CanonicalValue, *, max_bytes: int) -> bytes:
    """完整合法编码后单独分类实际超界，保留其他格式异常。

    Args:
        value: 完整节点。
        max_bytes: 本具名 wrapper 的实际字节上限。

    Returns:
        完整规范 bytes。

    Raises:
        _F0ByteLimitError: 仅在合法编码完成后实际 bytes 超界。
        ValueError: 其他非法节点或编码错误，不冒充超界。
    """
    raw = encode_canonical_json(value, max_bytes=max(max_bytes, _f0_encoding_upper_bound(value)))
    if len(raw) > max_bytes:
        raise _F0ByteLimitError("F0 wrapper exceeds actual byte bound")
    return raw


def build_result_envelope_v1(
    identity: OutcomeIdentityV1, terminal_ordinal: int, history: ReceiptSetV1, payload: NativeDocumentV1
) -> RunOutcomeEnvelopeV1:
    """包裹合法 native result；仅实际超界转为有界 failure，保持完整历史。

    Args:
        identity: 完整 final 身份。
        terminal_ordinal: 独立正数 terminal ordinal。
        history: 全部已记录有序 entry。
        payload: 独立 native 文档值，不等于业务准入。

    Returns:
        成功 result envelope 或固定 AGENT_RESULT_TOO_LARGE failure envelope。

    Raises:
        ValueError: 身份、格式、schema、hash 或重新包裹后仍超界。
    """
    encode_outcome_identity_v1(identity)
    _f0_integer(terminal_ordinal, minimum=1)
    history_hash = hash_receipt_set_v1(history)
    payload_hash = hash_native_document_v1(payload)
    try:
        evidence = ResultEvidenceV1(payload, payload_hash)
        body = OutcomeDocumentBodyV1(
            1, identity, HostInvocationOutcomeV1.RESULT_COMMITTED, terminal_ordinal, history_hash, evidence
        )
        return build_run_outcome_envelope_v1(build_outcome_document_v1(body), history)
    except _F0ByteLimitError:
        failure = FailureEvidenceV1(
            FailureFamilyV1.AGENT_RESULT_TOO_LARGE, _F0_RESULT_TOO_LARGE, _F0_RESULT_TOO_LARGE_MESSAGE, payload_hash
        )
        failure_body = OutcomeDocumentBodyV1(
            1, identity, HostInvocationOutcomeV1.HOST_FAILED, terminal_ordinal, history_hash, failure
        )
        return build_run_outcome_envelope_v1(build_outcome_document_v1(failure_body), history)


__all__ = [
    "AcceptedInfrastructureSpec",
    "AcceptedModelSpec",
    "AcceptedRuntimeSpec",
    "AcceptedToolConfigSpec",
    "AcceptedExecutionSpec",
    "AgentCreateArgs",
    "AgentInput",
    "ExecutionContractSnapshot",
    "ExecutionContractSnapshotValue",
    "ExecutionContract",
    "ExecutionDocPermissions",
    "ExecutionHostPolicy",
    "ExecutionMessageInputs",
    "ExecutionPermissions",
    "ExecutionWebPermissions",
    "ReplayHandle",
    "ScenePreparationSpec",
    "UsageKindV1",
    "ProviderLifecycleStateV1",
    "ProviderOperationIdentityStateV1",
    "HostInvocationOutcomeV1",
    "NoSendClosedStateV1",
    "PriorSendAuthorityStateV1",
    "NoSendReasonV1",
    "FailureFamilyV1",
    "CancelReasonV1",
    "LastProvenPhaseV1",
    "UncertaintyV1",
    "PendingOperationV1",
    "PendingReasonV1",
    "ObservedSinkStateV1",
    "QuarantineConflictV1",
    "ProviderObservationReasonV1",
    "NativeDocumentV1",
    "encode_native_document_v1",
    "parse_native_document_v1",
    "hash_native_document_v1",
    "SinkKeyInputV1",
    "encode_sink_key_input_v1",
    "parse_sink_key_input_v1",
    "hash_sink_key_input_v1",
    "ProviderSendAuthorityV1",
    "encode_provider_send_authority_v1",
    "parse_provider_send_authority_v1",
    "BoundAgentSendAuthorityRequestV1",
    "encode_bound_agent_send_authority_request_v1",
    "parse_bound_agent_send_authority_request_v1",
    "OutcomeIdentityV1",
    "encode_outcome_identity_v1",
    "parse_outcome_identity_v1",
    "UsageObservationV1",
    "encode_usage_observation_v1",
    "parse_usage_observation_v1",
    "hash_usage_observation_v1",
    "RunProviderReceiptV1",
    "encode_run_provider_receipt_v1",
    "parse_run_provider_receipt_v1",
    "hash_run_provider_receipt_v1",
    "ReceiptEntryV1",
    "encode_receipt_entry_v1",
    "parse_receipt_entry_v1",
    "ReceiptSetV1",
    "encode_receipt_set_v1",
    "parse_receipt_set_v1",
    "hash_receipt_set_v1",
    "NoSendCloseProofV1",
    "encode_no_send_close_proof_v1",
    "parse_no_send_close_proof_v1",
    "provider_operation_identity_sha256_v1",
    "no_send_close_preimage_v1",
    "NoSendEvidenceV1",
    "encode_no_send_evidence_v1",
    "parse_no_send_evidence_v1",
    "ResultEvidenceV1",
    "encode_result_evidence_v1",
    "parse_result_evidence_v1",
    "FailureEvidenceV1",
    "encode_failure_evidence_v1",
    "parse_failure_evidence_v1",
    "CancelEvidenceV1",
    "encode_cancel_evidence_v1",
    "parse_cancel_evidence_v1",
    "UnsettledEvidenceV1",
    "encode_unsettled_evidence_v1",
    "parse_unsettled_evidence_v1",
    "PendingEvidenceV1",
    "encode_pending_evidence_v1",
    "parse_pending_evidence_v1",
    "QuarantineEvidenceV1",
    "encode_quarantine_evidence_v1",
    "parse_quarantine_evidence_v1",
    "OutcomeEvidenceV1",
    "OutcomeDocumentBodyV1",
    "encode_outcome_document_body_v1",
    "parse_outcome_document_body_v1",
    "ProviderObservationIdentityV1",
    "encode_provider_observation_identity_v1",
    "parse_provider_observation_identity_v1",
    "ProviderObservationBodyV1",
    "encode_provider_observation_body_v1",
    "parse_provider_observation_body_v1",
    "GenericRunOutcomeDocumentV1",
    "encode_generic_run_outcome_document_v1",
    "parse_generic_run_outcome_document_v1",
    "encode_generic_document_hash_input_v1",
    "parse_generic_document_hash_input_v1",
    "build_outcome_document_v1",
    "build_provider_observation_document_v1",
    "RunOutcomeEnvelopeV1",
    "encode_run_outcome_envelope_v1",
    "parse_run_outcome_envelope_v1",
    "hash_run_outcome_envelope_v1",
    "RunOutcomeSinkReceiptV1",
    "encode_run_outcome_sink_receipt_v1",
    "parse_run_outcome_sink_receipt_v1",
    "hash_run_outcome_sink_receipt_v1",
    "build_run_outcome_envelope_v1",
    "validate_run_outcome_sink_receipt_v1",
    "RunOutcomeSinkProtocol",
    "ProviderRequestLifecycleProtocol",
    "ProviderObservationAuthorityV1",
    "ModelInvocationRuntimeContextV1",
    "ProviderObservationAppendPayloadV1",
    "encode_provider_observation_append_payload_v1",
    "parse_provider_observation_append_payload_v1",
    "encode_provider_observation_event_key_v1",
    "hash_provider_observation_append_payload_v1",
    "hash_provider_observation_event_key_v1",
    "validate_new_provider_observation_v1",
    "validate_provider_observation_replay_v1",
    "build_result_envelope_v1",
]
