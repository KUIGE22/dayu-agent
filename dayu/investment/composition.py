"""投资平台组合契约定义。

本模块定义平台组合根的纯契约，保持标准库依赖、不依赖任何上层包：

- ``PlatformServiceProtocol`` 是平台可对外暴露 Service 的非空稳定契约，
  携带只读 ``platform_service_name``；任意无该属性的值都无法通过
  运行时结构检查，杜绝把裸字符串 / dict / 任意对象当作 Service 注入；
- ``PlatformCompositionProviderProtocol`` 是组合提供者契约；
- ``PlatformComposition`` 是只承载 ``PlatformServiceProtocol`` 实例的
  组合根：构造期对注册键 / Service 名称 / 值做严格校验，并把内部映射
  防御性快照为只读 ``MappingProxyType``，外部后续修改原映射不影响
  组合根；任意 str / dict / 无协议值、空 / 仅空白 / 键名不匹配一律
  fail closed；
- ``disabled()`` 表达"平台禁用"状态，``empty()`` 表达"已启用但尚无
  Service 可暴露"的空状态；
- ``PlatformIdentityServiceProtocol`` 是 Slice 1.2 的窄 Service 契约
  真源（S12-CTRL-02），稳定注册名精确为 ``investment_identity``，
  只暴露 identity/source DTO 操作；
- ``PlatformOwnedLifecycleProtocol`` 是最小纯层生命周期契约
  （S12-CTRL-07），唯一方法为 ``close() -> None``，不暴露 engine、
  session、repository/provider，也不扩 ``PlatformServiceProtocol``。

协议契约与组合根的绑定都在本纯层完成；上层（``dayu.startup.platform``
与 ``dayu.services.startup_preparation``）只消费本模块导出的稳定契约，
因此不构成对上层包的反向依赖。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Generic, Protocol, TypeVar, runtime_checkable
from uuid import UUID

from dayu.investment.domain.identifiers import (
    CompanyId,
    SecurityId,
    TenantScope,
)
from dayu.investment.domain.human_decision import HumanDecisionReceiptV1
from dayu.investment.domain.human_session import (
    HumanDecisionAction, HumanDecisionChallengeV1, HumanDecisionTargetV1, VerifiedHumanSessionV1,
)
from dayu.investment.domain.jobs import JobEnqueueReceipt
from dayu.investment.domain.schedules import ScheduleDefinition
from dayu.investment.domain.source import (
    CompanyProjection,
    CompanySecurityRegistration,
    RegisteredCompanySecurity,
    SecurityProjection,
    SourceDefinitionCreateRequest,
    SourceDefinitionId,
    SourceDefinitionProjection,
    SourceSubscriptionCreateRequest,
    SourceSubscriptionId,
    SourceSubscriptionProjection,
    SourceSubscriptionUpdateRequest,
)
from dayu.investment.domain.source_evidence import SourceSyncAttemptReceipt
from dayu.investment.domain.source_health import (
    SourceHealthProjection,
    SourceHealthReenableRequest,
    SourceHealthSnapshotCursor,
    SourceHealthSnapshotPage,
)
from dayu.investment.domain.source_sync import (
    SourcePollingScheduleRequest,
    SourceSyncEnqueueRequest,
)
from dayu.investment.domain.workspace_import import (
    WorkspaceImportReceipt,
    WorkspaceImportRequest,
)


@runtime_checkable
class PlatformServiceProtocol(Protocol):
    """平台可对外暴露的 Service 稳定契约。

    任何暴露给平台组合根的 Service 都必须携带只读
    ``platform_service_name``，供注册键与名称的一致性校验使用。
    以只读 property 声明，保证 frozen dataclass / property 等
    不可变实现可直接满足该契约。
    """

    @property
    def platform_service_name(self) -> str:
        """返回该 Service 对外注册的稳定名称。"""
        ...


@runtime_checkable
class PlatformCompositionProviderProtocol(Protocol):
    """平台组合提供者契约。

    提供者负责把平台配置与持久化基础设施装配成对外可见的
    ``PlatformServiceProtocol`` 实例集合；组合根只接收/暴露本协议产出的
    Service 协议实例，不暴露 repository / ORM / adapter。
    """

    def provide_services(self) -> Mapping[str, PlatformServiceProtocol]:
        """返回平台对外暴露的 Service 协议实例集合。

        Args:
            无。

        Returns:
            service 注册名到 ``PlatformServiceProtocol`` 实例的映射。

        Raises:
            无。
        """
        ...


@runtime_checkable
class PlatformOwnedLifecycleProtocol(Protocol):
    """平台自持资源的生命周期契约（最小纯层）。

    唯一方法为 ``close() -> None``；不暴露 engine、session、
    repository 或 provider，也不扩 ``PlatformServiceProtocol``，因此
    future service 不被迫拥有数据库生命周期。
    """

    def close(self) -> None:
        """释放自持资源（幂等）。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """
        ...


@runtime_checkable
class PlatformIdentityServiceProtocol(PlatformServiceProtocol, Protocol):
    """投资平台 identity/source 窄 Service 契约（S12-CTRL-02）。

    稳定注册名精确为 ``investment_identity``；只暴露下述 identity/source
    DTO 操作，不暴露 raw repository / session 入口。
    """

    @property
    def platform_service_name(self) -> str:
        """返回稳定注册名（精确为 ``investment_identity``）。"""
        ...

    def register_company_security(
        self,
        scope: TenantScope,
        request: CompanySecurityRegistration,
    ) -> RegisteredCompanySecurity:
        """原子注册公司+证券。

        Args:
            scope: 租户范围。
            request: 公司+证券注册请求。

        Returns:
            注册结果投影。

        Raises:
            RepositoryError: 稳定错误层级。
        """
        ...

    def get_company(
        self,
        scope: TenantScope,
        company_id: CompanyId,
    ) -> CompanyProjection | None:
        """按 id 读取公司。"""
        ...

    def get_security(
        self,
        scope: TenantScope,
        security_id: SecurityId,
    ) -> SecurityProjection | None:
        """按 id 读取证券。"""
        ...

    def find_security(
        self,
        scope: TenantScope,
        exchange_mic: str,
        ticker: str,
    ) -> SecurityProjection | None:
        """按交易所 MIC 与证券代码查找证券。"""
        ...

    def register_source_definition(
        self,
        scope: TenantScope,
        request: SourceDefinitionCreateRequest,
    ) -> SourceDefinitionProjection:
        """注册数据源定义。"""
        ...

    def get_source_definition(
        self,
        scope: TenantScope,
        source_definition_id: SourceDefinitionId,
    ) -> SourceDefinitionProjection | None:
        """按 id 读取数据源定义。"""
        ...

    def find_source_definition(
        self,
        scope: TenantScope,
        source_key: str,
    ) -> SourceDefinitionProjection | None:
        """按 ``source_key`` 查找数据源定义。"""
        ...

    def create_source_subscription(
        self,
        scope: TenantScope,
        request: SourceSubscriptionCreateRequest,
    ) -> SourceSubscriptionProjection:
        """创建数据源订阅。"""
        ...

    def get_source_subscription(
        self,
        scope: TenantScope,
        subscription_id: SourceSubscriptionId,
    ) -> SourceSubscriptionProjection | None:
        """按 id 读取订阅。"""
        ...

    def update_source_subscription(
        self,
        scope: TenantScope,
        subscription_id: SourceSubscriptionId,
        expected_version: int,
        request: SourceSubscriptionUpdateRequest,
    ) -> SourceSubscriptionProjection:
        """CAS 更新订阅。"""
        ...


@runtime_checkable
class PlatformSourceSyncServiceProtocol(PlatformServiceProtocol, Protocol):
    """投资平台 Source Sync 的六方法同步 public Service 契约。"""

    @property
    def platform_service_name(self) -> str:
        """返回稳定注册名（精确为 ``investment_sources``）。

        Returns:
            稳定 public service 名。

        Raises:
            无。
        """
        ...

    def enqueue_manual_sync(
        self,
        scope: TenantScope,
        request: SourceSyncEnqueueRequest,
    ) -> JobEnqueueReceipt:
        """创建或恢复一次 manual Source Sync Job。

        Args:
            scope: 可信租户范围。
            request: Manual caller intent。

        Returns:
            首次或 recovered durable enqueue receipt。

        Raises:
            SourceServiceInputError: Public 输入或 Source preflight 拒绝。
            SourceServiceUnavailableError: Repository 或 persisted identity 失败。
            JobIdempotencyConflictError: 同 key caller intent 漂移。
        """
        ...

    def ensure_polling_schedule(
        self,
        scope: TenantScope,
        request: SourcePollingScheduleRequest,
    ) -> ScheduleDefinition:
        """创建或恢复一个 polling schedule draft。

        Args:
            scope: 可信租户范围。
            request: Polling schedule caller intent。

        Returns:
            首次 disabled draft 或 exact current definition。

        Raises:
            SourceServiceInputError: Public 输入或 Source preflight 拒绝。
            SourceServiceUnavailableError: Repository 或 persisted identity 失败。
            ScheduleVersionConflictError: 同 key immutable intent 漂移。
        """
        ...

    def get_source_receipt(
        self,
        scope: TenantScope,
        source_sync_run_id: UUID,
    ) -> SourceSyncAttemptReceipt | None:
        """读取 tenant-scoped Source Sync receipt。

        Args:
            scope: 可信租户范围。
            source_sync_run_id: Source run UUID。

        Returns:
            Strict receipt，或 missing/legacy 时 ``None``。

        Raises:
            SourceServiceInputError: Public 输入或 repository request 拒绝。
            SourceServiceUnavailableError: Repository failure。
        """
        ...

    def get_source_health(
        self,
        scope: TenantScope,
        subscription_id: SourceSubscriptionId,
    ) -> SourceHealthProjection:
        """读取 subscription health head。

        Args:
            scope: 可信租户范围。
            subscription_id: Source subscription identity。

        Returns:
            Persisted 或 virtual health projection。

        Raises:
            SourceServiceInputError: Public 输入或 repository request 拒绝。
            SourceServiceUnavailableError: Repository failure。
        """
        ...

    def list_source_health_snapshots(
        self,
        scope: TenantScope,
        subscription_id: SourceSubscriptionId,
        cursor: SourceHealthSnapshotCursor | None,
        *,
        limit: int,
    ) -> SourceHealthSnapshotPage:
        """按稳定 keyset 分页读取 health snapshots。

        Args:
            scope: 可信租户范围。
            subscription_id: Source subscription identity。
            cursor: 可空 keyset cursor。
            limit: Exact 1..200 页大小。

        Returns:
            Strict snapshot page。

        Raises:
            SourceServiceInputError: Public 输入、limit 或 request 非法。
            SourceServiceUnavailableError: Repository failure。
        """
        ...

    def reenable_source_health(
        self,
        scope: TenantScope,
        request: SourceHealthReenableRequest,
    ) -> SourceHealthProjection:
        """以 exact health version CAS 恢复 disabled health。

        Args:
            scope: 可信租户范围。
            request: Operator re-enable request。

        Returns:
            Version 前进后的 healthy projection。

        Raises:
            SourceServiceInputError: Public 输入、状态或版本冲突。
            SourceServiceUnavailableError: Repository failure。
        """
        ...


@runtime_checkable
class PlatformWorkspaceImportServiceProtocol(PlatformServiceProtocol, Protocol):
    """投资平台 workspace import 窄 Service 契约（S15-CTRL-10）。

    稳定注册名精确为 ``workspace_import``；只接受
    ``TenantScope + WorkspaceImportRequest``，不暴露 raw repository /
    session 入口。
    """

    @property
    def platform_service_name(self) -> str:
        """返回稳定注册名（精确为 ``workspace_import``）。"""
        ...

    def import_workspace(
        self,
        scope: TenantScope,
        request: WorkspaceImportRequest,
    ) -> WorkspaceImportReceipt:
        """以固定 default scope 发布一次 workspace import。

        Args:
            scope: 租户范围。
            request: 已 fingerprint 的纯 import 请求。

        Returns:
            纯结果收据。

        Raises:
            WorkspaceImportError: 稳定错误层级。
        """
        ...


@runtime_checkable
class PlatformHumanDecisionServiceProtocol(PlatformServiceProtocol, Protocol):
    """真人 shadow 动作的纯公开契约，不暴露仓储、engine、session 或 owner provisioning。"""

    def challenge(self, target: HumanDecisionTargetV1, action: HumanDecisionAction) -> HumanDecisionChallengeV1:
        """参数为精确目标和动作；返回新短期挑战；未启用或输入非法抛稳定决策异常。"""
        ...

    def verify(self, assertion: bytes, challenge: HumanDecisionChallengeV1) -> VerifiedHumanSessionV1:
        """参数为原断言及挑战；验证并登记后返回原验证事实；来源/登记失败抛稳定异常。"""
        ...

    def record(self, verified: VerifiedHumanSessionV1, bearer: bytes) -> HumanDecisionReceiptV1:
        """参数为原验证事实与原应用凭据；返回原子动作回执；权限/时效/错绑失败抛稳定异常。"""
        ...

    def read(self, challenge: HumanDecisionChallengeV1, bearer: bytes) -> HumanDecisionReceiptV1:
        """参数为原挑战和原应用凭据；只读返回原回执及撤销历史；无原动作或错绑抛稳定异常。"""
        ...


class PlatformCompositionContractError(ValueError):
    """平台组合根构造违反严格契约时抛出的错误。"""


ServiceProtocolT = TypeVar("ServiceProtocolT", bound=PlatformServiceProtocol, covariant=True)


@dataclass(frozen=True)
class PlatformComposition(Generic[ServiceProtocolT]):
    """平台组合根：只接收/暴露 Service 协议实例。

    Args:
        enabled: 平台是否启用；禁用组合不得暴露任何 Service。
        services: 对外暴露的 Service 协议实例映射，键必须是合法
            service 注册名且与对应实例的 ``platform_service_name``
            一致；构造后内部映射被防御性快照为只读。
    """

    enabled: bool
    services: Mapping[str, ServiceProtocolT]

    def __post_init__(self) -> None:
        """构造后执行严格校验并防御性快照 service 注册。

        Args:
            无。

        Returns:
            无。

        Raises:
            PlatformCompositionContractError: 注册键或 Service 值违反
                严格契约时抛出。
        """

        if not isinstance(self.enabled, bool):
            raise PlatformCompositionContractError("enabled 必须是布尔值")
        if not isinstance(self.services, Mapping):
            raise PlatformCompositionContractError("services 必须是 Mapping")
        registry = dict(self.services)
        if self.enabled:
            for key, value in registry.items():
                _validate_registry_entry(key, value)
        elif registry:
            raise PlatformCompositionContractError(
                "平台禁用状态不得暴露任何 Service 注册"
            )
        super(PlatformComposition, self).__setattr__(
            "services", MappingProxyType(registry)
        )

    @classmethod
    def disabled(cls: type[PlatformComposition[ServiceProtocolT]]) -> PlatformComposition[ServiceProtocolT]:
        """构造平台禁用状态的组合根。

        Args:
            无。

        Returns:
            携带 ``enabled=False`` 与空 service 注册的组合根。

        Raises:
            无。
        """

        return cls(enabled=False, services={})

    @classmethod
    def empty(cls: type[PlatformComposition[ServiceProtocolT]]) -> PlatformComposition[ServiceProtocolT]:
        """构造已启用但尚无 Service 可暴露的空组合根。

        Args:
            无。

        Returns:
            携带 ``enabled=True`` 与空 service 注册的组合根。

        Raises:
            无。
        """

        return cls(enabled=True, services={})


def _validate_registry_entry(key: str, value: PlatformServiceProtocol) -> None:
    """校验单个 service 注册条目的键、名称与值。

    规则：

    - 注册键必须是非空且无首尾空白的字符串；
    - 值必须结构满足 ``PlatformServiceProtocol``；
    - 值的 ``platform_service_name`` 必须是非空且无首尾空白的字符串；
    - 注册键必须与 ``platform_service_name`` 一致。

    异常消息只报告违反的规则，不格式化任何候选值，避免把不可信输入
    回显到日志或错误上报。

    Args:
        key: service 注册键。
        value: 待校验的 Service 协议实例。

    Returns:
        无。

    Raises:
        PlatformCompositionContractError: 键、名称或值违反严格契约时抛出。
    """

    if not isinstance(key, str) or not key.strip() or key != key.strip():
        raise PlatformCompositionContractError(
            "service 注册键必须是非空且无首尾空白的字符串"
        )
    if not isinstance(value, PlatformServiceProtocol):
        raise PlatformCompositionContractError(
            "service 注册值必须是 PlatformServiceProtocol 实例"
        )
    service_name = value.platform_service_name
    if (
        not isinstance(service_name, str)
        or not service_name.strip()
        or service_name != service_name.strip()
    ):
        raise PlatformCompositionContractError(
            "service 注册值的 platform_service_name 必须是非空且无首尾空白的字符串"
        )
    if key != service_name:
        raise PlatformCompositionContractError(
            "service 注册键必须与 platform_service_name 一致"
        )


__all__ = [
    "PlatformComposition",
    "PlatformCompositionContractError",
    "PlatformCompositionProviderProtocol",
    "PlatformIdentityServiceProtocol",
    "PlatformHumanDecisionServiceProtocol",
    "PlatformOwnedLifecycleProtocol",
    "PlatformServiceProtocol",
    "PlatformSourceSyncServiceProtocol",
    "PlatformWorkspaceImportServiceProtocol",
]
