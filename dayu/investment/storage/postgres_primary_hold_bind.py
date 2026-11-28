"""在单个隔离 Psycopg 根事务中绑定 PRIMARY 和 HOLD 后复核五张表。"""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import TypeAlias, TypeVar
from uuid import UUID

from psycopg import Connection as PsycopgConnection
from psycopg import Cursor as PsycopgCursor
from psycopg import Error as PsycopgError
from psycopg.pq import TransactionStatus
from sqlalchemy import Connection, Engine, RootTransaction, RowMapping, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain import agent_jobs as c2
from dayu.investment.domain.configured_pricing import _document_fields as _price_fields
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AgentRunCorrelation,
    JobDeadlineExceededError,
    JobLeaseHandle,
    JobLeaseLostError,
    JobStateConflictError,
)
from dayu.investment.domain.primary_hold_bind import (
    _EPOCH,
    _EVENT_PREFIX,
    _MAX_BIGINT,
    _MAX_MINOR,
    PrimaryHoldBindBudgetExceededError,
    PrimaryHoldBindCommitUnknownError,
    PrimaryHoldBindDeliveryV1,
    PrimaryHoldBindHistoryUnavailableError,
    PrimaryHoldBindIdentityConflictError,
    PrimaryHoldBindInputError,
    PrimaryHoldBindNotAuthorizedError,
    PrimaryHoldBindPredecessorError,
    PrimaryHoldBindRepositoryError,
    PrimaryHoldBindResultV1,
    _ApprovedGrant,
    _decode_delivery,
    _hold_identity,
    _is_digest,
    _request_identity,
    _static_bytes,
    _utc_us,
)
from dayu.investment.storage.protocols import (
    BoundAgentSendAuthorityStoreRequestV1,
    ProviderSendAuthorityStoreResultV1,
    verify_bound_agent_send_authority_request_fingerprint_v1,
    verify_provider_send_authority_fingerprint_v1,
)

_DbType: TypeAlias = UUID | int | str | datetime | Decimal | bytes
_DbValue: TypeAlias = _DbType | None
_DbRow: TypeAlias = RowMapping | Mapping[str, _DbValue]
_PhysicalRow: TypeAlias = dict[str, _DbValue]
_Column: TypeAlias = tuple[str, type[_DbType], bool]
_T = TypeVar("_T", UUID, int, str, datetime, Decimal, bytes)

_EXECUTOR = "dayu_staged_primary_bind_executor"
_LOGIN_PREFIX = "dayu_staged_primary_bind_"
_LOGIN_SQL = "SELECT session_user::pg_catalog.text,current_user::pg_catalog.text"
_CHECK_SQL = """
    SELECT pg_catalog.current_setting('log_parameter_max_length',true),
           pg_catalog.current_setting('log_parameter_max_length_on_error',true),
           pg_catalog.current_setting('transaction_isolation',true),
           pg_catalog.current_setting('transaction_read_only',true),
           pg_catalog.current_setting('row_security',true),
           pg_catalog.current_setting('session_replication_role',true),
           pg_catalog.pg_my_temp_schema()
"""
_TENANT = text("SELECT pg_catalog.set_config('app.tenant_id',CAST(:tenant AS pg_catalog.text),true)")
_ADMISSION: Mapping[tuple[str, str], type[Exception]] = {
    ("P0001", PrimaryHoldBindInputError.code): PrimaryHoldBindInputError,
    ("P0001", PrimaryHoldBindIdentityConflictError.code): PrimaryHoldBindIdentityConflictError,
    ("P0001", PrimaryHoldBindPredecessorError.code): PrimaryHoldBindPredecessorError,
    ("P0001", PrimaryHoldBindBudgetExceededError.code): PrimaryHoldBindBudgetExceededError,
    ("P0001", PrimaryHoldBindHistoryUnavailableError.code): PrimaryHoldBindHistoryUnavailableError,
    ("42501", PrimaryHoldBindNotAuthorizedError.code): PrimaryHoldBindNotAuthorizedError,
    ("P0001", "JOB_LEASE_LOST"): JobLeaseLostError,
    ("P0001", "JOB_DEADLINE_EXCEEDED"): JobDeadlineExceededError,
    ("P0001", "JOB_STATE_CONFLICT"): JobStateConflictError,
}

# 这些顺序和原生类型冻结于原 P1 Q26–Q30 表定义。
_ACCOUNT_COLUMNS: tuple[_Column, ...] = (
    ("tenant_id", UUID, False),
    ("budget_account_id", UUID, False),
    ("budget_account_version", int, False),
    ("period_start", datetime, False),
    ("period_end", datetime, False),
    ("currency", str, False),
    ("budget_policy_sha256", str, False),
    ("provider_billing_account_id", UUID, False),
    ("provider_account_version", int, False),
    ("provider_account_digest", str, False),
    ("route_digest", str, False),
    ("currency_minor_exponent", int, False),
    ("limit_minor", Decimal, False),
    ("terminal_charged_minor", Decimal, False),
    ("applied_adjustment_minor", Decimal, False),
    ("effective_committed_minor", Decimal, False),
    ("open_hold_minor", Decimal, False),
    ("state", str, False),
    ("freeze_reason", str, True),
    ("row_version", int, False),
    ("created_at", datetime, False),
)
_HOLD_COLUMNS: tuple[_Column, ...] = (
    ("tenant_id", UUID, False),
    ("budget_account_id", UUID, False),
    ("budget_account_version", int, False),
    ("period_start", datetime, False),
    ("period_end", datetime, False),
    ("currency", str, False),
    ("budget_policy_sha256", str, False),
    ("reservation_id", UUID, False),
    ("reservation_fingerprint", str, False),
    ("budget_subject_id", UUID, False),
    ("budget_subject_version", int, False),
    ("budget_subject_sha256", str, False),
    ("max_hold_minor", Decimal, False),
    ("charged_minor", Decimal, False),
    ("released_minor", Decimal, False),
    ("state", str, False),
    ("row_version", int, False),
    ("created_at", datetime, False),
    ("settled_at", datetime, True),
)
_EFFECT_COLUMNS: tuple[_Column, ...] = (
    ("tenant_id", UUID, False),
    ("budget_account_id", UUID, False),
    ("budget_account_version", int, False),
    ("period_start", datetime, False),
    ("period_end", datetime, False),
    ("currency", str, False),
    ("budget_policy_sha256", str, False),
    ("reservation_id", UUID, False),
    ("reservation_fingerprint", str, False),
    ("budget_subject_id", UUID, False),
    ("budget_subject_version", int, False),
    ("budget_subject_sha256", str, False),
    ("effect_ordinal", int, False),
    ("effect_kind", str, False),
    ("amount_minor", Decimal, False),
    ("effect_fingerprint", str, False),
    ("resolution_experiment_id", UUID, True),
    ("resolution_experiment_version", int, True),
    ("resolution_experiment_config_sha256", str, True),
    ("resolution_invocation_id", UUID, True),
    ("resolution_invocation_version", int, True),
    ("resolution_intent_sha256", str, True),
    ("cost_resolution_id", UUID, True),
    ("cost_resolution_version", int, True),
    ("cost_resolution_sha256", str, True),
    ("created_at", datetime, False),
)
_INVOCATION_COLUMNS: tuple[_Column, ...] = (
    ("tenant_id", UUID, False),
    ("experiment_id", UUID, False),
    ("experiment_version", int, False),
    ("experiment_config_sha256", str, False),
    ("decision_batch_id", UUID, False),
    ("decision_batch_version", int, False),
    ("decision_batch_sha256", str, False),
    ("unit_id", UUID, False),
    ("unit_version", int, False),
    ("unit_sha256", str, False),
    ("candidate_id", UUID, False),
    ("security_id", UUID, False),
    ("evidence_bundle_id", UUID, False),
    ("evidence_bundle_version", int, False),
    ("evidence_bundle_sha256", str, False),
    ("invocation_id", UUID, False),
    ("invocation_version", int, False),
    ("intent_sha256", str, False),
    ("role", str, False),
    ("job_run_id", UUID, False),
    ("correlation_id", UUID, False),
    ("reserved_host_run_id", str, False),
    ("original_invocation_attempt_id", UUID, False),
    ("original_invocation_attempt_fence", int, False),
    ("original_invocation_attempt_token_sha256", str, False),
    ("send_authority_id", UUID, True),
    ("send_authority_fence", int, True),
    ("send_authority_issued_at", datetime, True),
    ("send_authority_expires_at", datetime, True),
    ("send_authority_request_fingerprint", str, True),
    ("send_authority_fingerprint", str, True),
    ("authority_sink_key_sha256", str, True),
    ("start_dispatch_version", int, True),
    ("model_policy_version", int, False),
    ("pricing_snapshot_id", UUID, False),
    ("pricing_snapshot_version", int, False),
    ("pricing_snapshot_sha256", str, False),
    ("provider_billing_account_id", UUID, False),
    ("provider_account_version", int, False),
    ("provider_account_digest", str, False),
    ("route_digest", str, False),
    ("logical_model", str, False),
    ("physical_model", str, False),
    ("budget_account_id", UUID, False),
    ("budget_account_version", int, False),
    ("period_start", datetime, False),
    ("period_end", datetime, False),
    ("currency", str, False),
    ("budget_policy_sha256", str, False),
    ("reservation_id", UUID, False),
    ("reservation_fingerprint", str, False),
    ("budget_subject_id", UUID, False),
    ("budget_subject_version", int, False),
    ("budget_subject_sha256", str, False),
    ("sink_key_sha256", str, False),
    ("binding_fingerprint", str, False),
    ("state", str, False),
    ("row_version", int, False),
    ("created_at", datetime, False),
)
_EVENT_COLUMNS: tuple[_Column, ...] = (
    ("tenant_id", UUID, False),
    ("invocation_id", UUID, False),
    ("invocation_version", int, False),
    ("intent_sha256", str, False),
    ("event_ordinal", int, False),
    ("event_kind", str, False),
    ("event_bytes", bytes, False),
    ("event_sha256", str, False),
    ("occurred_at", datetime, False),
)

_COMPOSITES = (
    ("account", "budget_account", _ACCOUNT_COLUMNS),
    ("hold", "reservation", _HOLD_COLUMNS),
    ("effect", "hold_effect", _EFFECT_COLUMNS),
    ("invocation", "invocation", _INVOCATION_COLUMNS),
    ("event", "bound_event", _EVENT_COLUMNS),
)
_RETURN_COLUMNS = tuple(
    f"{alias}__{name}" for alias, _, columns in _COMPOSITES for name, _, _ in columns
) + ("result_kind",)
_BIND_ENTRY = text(
    "SELECT " + ",".join(
        f"(r.{composite}).{name} AS {alias}__{name}"
        for alias, composite, columns in _COMPOSITES for name, _, _ in columns
    ) + ",r.result_kind AS result_kind FROM dayu_platform.bind_staged_primary_with_hold_v1("
    "CAST(:tenant_id AS pg_catalog.uuid),CAST(:job_run_id AS pg_catalog.uuid),"
    "CAST(:original_attempt_id AS pg_catalog.uuid),CAST(:lease_fence AS pg_catalog.int8),"
    "CAST(:lease_token_bytes AS pg_catalog.bytea),CAST(:correlation_id AS pg_catalog.uuid),"
    "CAST(:static_plan_body AS pg_catalog.bytea)) AS r"
)
_ISSUED_SUFFIX = tuple(name for name, _, nullable in _INVOCATION_COLUMNS if nullable)
_RESOLUTION_SUFFIX = tuple(name for name, _, nullable in _EFFECT_COLUMNS if nullable)


class PostgresPrimaryHoldBindStore:
    """绑定专用认证 Engine 和已核准的不可变 Delivery。"""

    def __init__(self, engine: Engine, deliveries: tuple[PrimaryHoldBindDeliveryV1, ...]) -> None:
        """保存可信组合根的连接配置和一次验证后的审批投影。

        Args:
            engine: 持有专用 LOGIN 且关闭参数记录的 Psycopg 引擎。
            deliveries: 受信组合根签核的不可变 Delivery 元组。
        Returns:
            无。
        Raises:
            输入、审批或 Engine 不合法时抛出阶段安全异常。
        """
        if not isinstance(engine, Engine) or not _engine_is_private(engine):
            raise PrimaryHoldBindRepositoryError()
        if type(deliveries) is not tuple or not deliveries:
            raise PrimaryHoldBindInputError()
        approved: dict[tuple[UUID, UUID], tuple[PrimaryHoldBindDeliveryV1, _ApprovedGrant]] = {}
        for delivery in deliveries:
            grant = _decode_delivery(delivery)
            key = delivery.tenant_id, delivery.job_run_id
            if key in approved:
                raise PrimaryHoldBindInputError()
            approved[key] = delivery, grant
        self._engine = engine
        self._approved = approved

    def bind(
        self, scope: TenantScope, lease: JobLeaseHandle, *, correlation: AgentRunCorrelation,
        static_plan: c2.StaticAgentJobPlanV1,
    ) -> PrimaryHoldBindResultV1:
        """用一条下层调用提交新的完整绑定或回读同一历史绑定。

        Args:
            scope: 原领域租户作用域。
            lease: 原非持久领取句柄。
            correlation: 已提交的原 ARC 关联。
            static_plan: 调用者持有的完整原 C2 静态计划。
        Returns:
            根提交已确认并已清理连接的原五表恢复结果。
        Raises:
            阶段安全异常：审批、权限、持久事实或 COMMIT 失配。原 Job 状态异常：租约、取消或截止已不满足。
        """
        tenant, job = _request_identity(scope, lease, correlation, static_plan)
        approved = self._approved.get((tenant, job))
        if approved is None:
            raise PrimaryHoldBindNotAuthorizedError()
        delivery, grant = approved
        static = _static_bytes(delivery, grant, correlation, static_plan)
        conn = self._checkout()
        try:
            return _owning_bind(conn, self._engine, scope, lease, correlation, static_plan, static, delivery, grant)
        except BaseException as error:
            safe = _public_error(error)
        _discard(conn)
        raise safe from None

    def _checkout(self) -> Connection:
        """重新核对日志设置并独占连接，屏蔽底层原异常。

        Args:
            无。
        Returns:
            只由本次操作拥有的实际连接。
        Raises:
            PrimaryHoldBindRepositoryError：配置或连接异常。
        """
        if not _engine_is_private(self._engine):
            raise PrimaryHoldBindRepositoryError()
        try:
            return self._engine.connect()
        except Exception:
            pass
        raise PrimaryHoldBindRepositoryError() from None


def _engine_is_private(engine: Engine) -> bool:
    """只允许原计划中关闭参数和 echo 输出的 Psycopg Engine。

    Args:
        engine: 持有专用 LOGIN 且关闭参数记录的 Psycopg 引擎。
    Returns:
        指定引擎是否符合受限传输。
    Raises:
        无。
    """
    return (
        (engine.dialect.name, engine.dialect.driver) == ("postgresql", "psycopg")
        and engine.hide_parameters is True and engine.echo in (False, None)
    )


def _assert_owner(conn: Connection, driver: PsycopgConnection, tx: RootTransaction) -> None:
    """确认后端、根事务和原生服务端绑定游标在调用前后相同。

    Args:
        conn: 当前 SQLAlchemy 独占物理连接。
        driver: 首次 checkout 的原 Psycopg 后端。
        tx: 同一连接拥有的根事务。
    Returns:
        无。
    Raises:
        PrimaryHoldBindRepositoryError：物理连接、游标或根事务漂移。
    """
    if (
        conn.connection.driver_connection is not driver or conn.get_transaction() is not tx
        or not tx.is_active or conn.in_nested_transaction()
        or driver.autocommit or driver.cursor_factory is not PsycopgCursor
        or driver.info.transaction_status != TransactionStatus.INTRANS
    ):
        raise PrimaryHoldBindRepositoryError()


def _owning_bind(
    conn: Connection, engine: Engine, scope: TenantScope, lease: JobLeaseHandle, correlation: AgentRunCorrelation,
    plan: c2.StaticAgentJobPlanV1, static: bytes, delivery: PrimaryHoldBindDeliveryV1, grant: _ApprovedGrant,
) -> PrimaryHoldBindResultV1:
    """验证所有物理传输前置，至多调用一次写入口并确定提交状态。

    Args:
        conn: 当前 SQLAlchemy 独占物理连接。
        engine: 持有专用 LOGIN 且关闭参数记录的 Psycopg 引擎。
        scope: 已验证的原租户作用域。
        lease: 原非持久领取句柄。
        correlation: 已提交的原 ARC 关联。
        plan: 调用者持有的完整原 C2 静态计划。
        static: 已验证的固定 C2 静态计划原字节。
        delivery: 绑定原 Job 时间与签核摘要的审批输入。
        grant: 已验证的原审批投影。
    Returns:
        已提交的精确绑定结果。
    Raises:
        阶段安全异常或 DBAPIError：传输、行解码或 COMMIT 失败。
    """
    driver = conn.connection.driver_connection
    if (
        conn.engine is not engine or conn.in_transaction() or conn.in_nested_transaction()
        or not isinstance(driver, PsycopgConnection) or driver.autocommit
        or driver.cursor_factory is not PsycopgCursor or driver.info.transaction_status != TransactionStatus.IDLE
    ):
        raise PrimaryHoldBindRepositoryError()
    tx = conn.begin()
    _prepare_connection(conn, delivery.tenant_id)
    _assert_owner(conn, driver, tx)
    token_bytes = lease.raw_token.encode("utf-8", errors="strict")
    try:
        row = conn.execute(_BIND_ENTRY, {
            "tenant_id": delivery.tenant_id, "job_run_id": lease.job_id,
            "original_attempt_id": lease.attempt_id, "lease_fence": lease.fence,
            "lease_token_bytes": token_bytes, "correlation_id": correlation.id, "static_plan_body": static,
        }).mappings().one()
    finally:
        del token_bytes
    result = _decode_bind_row(row, scope, lease, correlation, plan, delivery, grant)
    _assert_owner(conn, driver, tx)
    try:
        tx.commit()
    except Exception:
        raise PrimaryHoldBindCommitUnknownError() from None
    conn.close()
    return result


def _prepare_connection(conn: Connection, tenant: UUID) -> None:
    """使用不含凭据的 SQL 核对设置、实际 LOGIN 及事务级角色和租户。

    Args:
        conn: 当前 SQLAlchemy 独占物理连接。
        tenant: 已验证的原 tenant UUID。
    Returns:
        无。
    Raises:
        PrimaryHoldBindRepositoryError、PrimaryHoldBindNotAuthorizedError 或 DBAPIError：认证或参数保护未就绪。
    """
    expected = _LOGIN_PREFIX + tenant.hex
    if tuple(conn.exec_driver_sql(_CHECK_SQL).one()) != ("0", "0", "read committed", "off", "on", "origin", 0):
        raise PrimaryHoldBindRepositoryError()
    if tuple(conn.exec_driver_sql(_LOGIN_SQL).one()) != (expected, expected):
        raise PrimaryHoldBindNotAuthorizedError()
    conn.exec_driver_sql(f"SET LOCAL ROLE {_EXECUTOR}")
    if tuple(conn.exec_driver_sql(_LOGIN_SQL).one()) != (expected, _EXECUTOR):
        raise PrimaryHoldBindNotAuthorizedError()
    if conn.execute(_TENANT, {"tenant": str(tenant)}).scalar_one() != str(tenant):
        raise PrimaryHoldBindNotAuthorizedError()
    conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    conn.exec_driver_sql("SET LOCAL DateStyle = 'ISO, YMD'")


def _public_error(error: BaseException) -> BaseException:
    """只保留精确允许的 SQLSTATE 和固定标签，不保留 driver 异常。

    Args:
        error: 拥有事务捕捉到的原异常。
    Returns:
        仅含固定标签的异常，或原进程级控制流。
    Raises:
        无。
    """
    if isinstance(error, DBAPIError):
        cause = error.orig
        if isinstance(cause, PsycopgError):
            mapped = _ADMISSION.get((cause.sqlstate or "", cause.diag.message_primary or ""))
            if mapped is not None:
                return mapped()
    if type(error) is PrimaryHoldBindCommitUnknownError:
        return PrimaryHoldBindCommitUnknownError()
    if type(error) is PrimaryHoldBindNotAuthorizedError:
        return PrimaryHoldBindNotAuthorizedError()
    if not isinstance(error, Exception):
        return error
    return PrimaryHoldBindRepositoryError()


def _discard(conn: Connection) -> None:
    """失败时回滚与关闭，不修改业务错误，也不启动任何重试。

    Args:
        conn: 当前 SQLAlchemy 独占物理连接。
    Returns:
        无。
    Raises:
        进程级中止继续传递。
    """
    try:
        conn.rollback()
    except Exception:
        try:
            conn.invalidate()
        except Exception:
            pass
    try:
        conn.close()
    except Exception:
        pass


def _primitive(row: _DbRow, name: str, kind: type[_T]) -> _T:
    """获取已明确命名且原生类型精确匹配的列。

    Args:
        row: 待复核的原返回行或其映射。
        name: 固定列或嵌套节点名。
        kind: 期望的原生类型或已读回判别值。
    Returns:
        原 exact 标量。
    Raises:
        KeyError 或 PrimaryHoldBindRepositoryError：缺字段或类型失配。
    """
    value = row[name]
    if not isinstance(value, kind) or type(value) is not kind:
        raise PrimaryHoldBindRepositoryError()
    return value


def _composite(row: _DbRow, alias: str, columns: tuple[_Column, ...]) -> _PhysicalRow:
    """严格解码一个原生 composite 及其允许为空的位置。

    Args:
        row: 待复核的原返回行或其映射。
        alias: 当前原 composite 的固定列别名。
        columns: 冻结原列顺序、类型和可空性。
    Returns:
        全部明确字符串列名及精确类型的原物理投影。
    Raises:
        PrimaryHoldBindRepositoryError 或 KeyError：原投影非法。
    """
    result: _PhysicalRow = {}
    for name, kind, nullable in columns:
        value = row[f"{alias}__{name}"]
        if value is None and nullable:
            result[name] = None
            continue
        if not isinstance(value, kind) or type(value) is not kind:
            raise PrimaryHoldBindRepositoryError()
        if isinstance(value, datetime):
            _utc_us(value)
            value = value.astimezone(UTC)
        elif isinstance(value, UUID) and value.int == 0:
            raise PrimaryHoldBindRepositoryError()
        elif isinstance(value, Decimal) and (
            not value.is_finite() or value != value.to_integral_value() or value < -_MAX_MINOR or value > _MAX_MINOR
        ):
            raise PrimaryHoldBindRepositoryError()
        result[name] = value
    return result


def _budget_key(tenant: UUID, grant: _ApprovedGrant) -> _PhysicalRow:
    """用获准 C2 预算键重新形成七个物理预算主键字段。

    Args:
        tenant: 已验证的原 tenant UUID。
        grant: 已验证的原审批投影。
    Returns:
        原 Q26 全键物理投影。
    Raises:
        OverflowError：审批中的时间不可表示。
    """
    budget = grant.budget
    return {
        "tenant_id": tenant, "budget_account_id": budget.budget_account_id,
        "budget_account_version": budget.budget_account_version, "currency": budget.currency,
        "period_start": _EPOCH + timedelta(microseconds=budget.period_start_utc_us),
        "period_end": _EPOCH + timedelta(microseconds=budget.period_end_utc_us),
        "budget_policy_sha256": budget.budget_policy_sha256,
    }


def _billing_key(grant: _ApprovedGrant) -> _PhysicalRow:
    """重建 Q24/Q25/Q26/Q29 共享的不可变账户与路由字段。

    Args:
        grant: 已验证的原审批投影。
    Returns:
        原 PA 全键物理投影。
    Raises:
        无。
    """
    route = grant.route
    return {
        "provider_billing_account_id": route.account_id, "provider_account_version": route.account_version,
        "provider_account_digest": route.account_digest, "route_digest": route.route_digest,
    }


def _account_checks(account: _PhysicalRow, budget: _PhysicalRow, billing: _PhysicalRow, grant: _ApprovedGrant,
                    occurred: datetime, kind: str) -> None:
    """核对 Q26 精确父键、累计值语义和第一次绑定的活动边界。

    Args:
        account: 已解码的原 Q26 账户投影。
        budget: 独立重建的 Q26 全键。
        billing: 独立重建的 PA/route 全键。
        grant: 已验证的原审批投影。
        occurred: 原绑定的 UTC 时间。
        kind: 期望的原生类型或已读回判别值。
    Returns:
        无。
    Raises:
        PrimaryHoldBindRepositoryError：Q26 前驱或累计值变化不符合预期。
    """
    expected = {**budget, **billing, "currency_minor_exponent": grant.route.currency_minor_exponent}
    if any(account[field] != value for field, value in expected.items()):
        raise PrimaryHoldBindRepositoryError()
    limit, terminal, adjustment, effective, opened = (
        int(_primitive(account, name, Decimal)) for name in
        ("limit_minor", "terminal_charged_minor", "applied_adjustment_minor", "effective_committed_minor", "open_hold_minor")
    )
    state = _primitive(account, "state", str)
    version = _primitive(account, "row_version", int)
    if (
        not (0 <= limit and 0 <= terminal and 0 <= effective and 0 < grant.hold_minor <= opened)
        or effective != terminal + adjustment or not 1 <= version <= _MAX_BIGINT
        or _primitive(account, "created_at", datetime) > occurred
        or (state, account["freeze_reason"]) not in (("ACTIVE", None), ("FROZEN", "BUDGET_LIMIT_EXCEEDED"))
        or kind == "BOUND" and (state != "ACTIVE" or effective + opened > limit)
    ):
        raise PrimaryHoldBindRepositoryError()


def _issued_fields(invocation: _PhysicalRow, kind: str, occurred: datetime,
                   bound: c2.BoundAgentInvocationV1, scope: TenantScope, lease: JobLeaseHandle) -> _PhysicalRow:
    """复核允许历史返回的发行后缀；新 BOUND 一律为空。

    Args:
        invocation: 已解码的原 Q29 绑定投影。
        kind: 期望的原生类型或已读回判别值。
        occurred: 原绑定的 UTC 时间。
        bound: 从原 event0 解码的原 C2 Bound。
        scope: 本次已验证的原租户作用域。
        lease: 原非持久领取句柄。
    Returns:
        原未发行或已发行历史的完整允许后缀。
    Raises:
        PrimaryHoldBindRepositoryError 或原仓储错误：当前发行状态或原 FRAME 不一致。
    """
    state = invocation["state"]
    if state == "BOUND_HOLD_COMMITTED":
        return {**dict.fromkeys(_ISSUED_SUFFIX), "state": state, "row_version": 0}
    if kind != "EXACT_REPLAY" or state != "SEND_AUTHORITY_ISSUED":
        raise PrimaryHoldBindRepositoryError()
    issued = _primitive(invocation, "send_authority_issued_at", datetime)
    expires = _primitive(invocation, "send_authority_expires_at", datetime)
    authority_id = _primitive(invocation, "send_authority_id", UUID)
    request_sha = _primitive(invocation, "send_authority_request_fingerprint", str)
    authority_sha = _primitive(invocation, "send_authority_fingerprint", str)
    sink = bound.sink_key_sha256
    authorization = bound.authorized_run
    request = BoundAgentSendAuthorityStoreRequestV1(
        1, authorization.correlation_id, authorization.reserved_host_run_id, bound.invocation_id,
        bound.invocation_version, sink, bound.binding_fingerprint, authorization.host_timeout_ms,
    )
    approved_request_sha = verify_bound_agent_send_authority_request_fingerprint_v1(scope, lease, request)
    original = ProviderSendAuthorityStoreResultV1(
        schema_version=1, correlation_id=authorization.correlation_id,
        reserved_host_run_id=authorization.reserved_host_run_id, send_authority_id=authority_id,
        send_authority_fence=1, send_authority_expires_at_utc_us=_utc_us(expires), start_dispatch_version=0,
        sink_key_sha256=sink, binding_fingerprint=bound.binding_fingerprint,
        authority_fingerprint=authority_sha, transaction_now_utc_us=_utc_us(issued),
    )
    if (
        not occurred <= issued < expires or request_sha != approved_request_sha or not _is_digest(authority_sha)
        or _utc_us(expires) > min(authorization.deadline_at_utc_us,
                                _utc_us(issued) + authorization.host_timeout_ms * 1_000)
        or verify_provider_send_authority_fingerprint_v1(request_sha, original) != authority_sha
    ):
        raise PrimaryHoldBindRepositoryError()
    return {
        "send_authority_id": authority_id, "send_authority_fence": 1,
        "send_authority_issued_at": issued, "send_authority_expires_at": expires,
        "send_authority_request_fingerprint": request_sha, "send_authority_fingerprint": authority_sha,
        "authority_sink_key_sha256": sink, "start_dispatch_version": 0, "state": state, "row_version": 1,
    }


def _validate_c2(event: _PhysicalRow, lease: JobLeaseHandle, correlation: AgentRunCorrelation,
                 plan: c2.StaticAgentJobPlanV1, delivery: PrimaryHoldBindDeliveryV1, grant: _ApprovedGrant,
                 kind: str) -> c2.BoundAgentInvocationV1:
    """从 event0 原字节严格还原原 C2 Bound 并核对 Approval 和原领取。

    Args:
        event: 已解码的原 Q30 event0。
        lease: 原非持久领取句柄。
        correlation: 已提交的原 ARC 关联。
        plan: 调用者持有的完整原 C2 静态计划。
        delivery: 持久原 Job 时窗和批准来源。
        grant: 已验证的原审批投影。
        kind: 首次绑定或历史回读。
    Returns:
        从现有 C2 严格重建的原 Bound。
    Raises:
        PrimaryHoldBindRepositoryError 或 ValueError：绑定、领取和完整 lineage 失配。
    """
    raw = _primitive(event, "event_bytes", bytes)
    if not raw.startswith(_EVENT_PREFIX) or len(raw) > len(_EVENT_PREFIX) + 1_048_576:
        raise PrimaryHoldBindRepositoryError()
    body = raw[len(_EVENT_PREFIX):]
    bound = c2.parse_bound_body_v1(body)
    intent = c2.parse_agent_invocation_intent_v1(bound.intent_canonical_bytes)
    auth = bound.authorized_run
    price = _price_fields(plan.accepted_pricing_snapshot)
    first, last = price["effective_from_utc_us"], price["effective_until_utc_us"]
    if (
        c2.encode_bound_body_v1(bound) != body or bound.binding_fingerprint != sha256(raw).hexdigest()
        or (auth.tenant_id, auth.job_run_id, auth.original_attempt_id, auth.current_attempt_id,
            auth.correlation_id, auth.reserved_host_run_id)
        != (delivery.tenant_id, lease.job_id, lease.attempt_id, lease.attempt_id, correlation.id, correlation.reserved_host_run_id)
        or auth.deadline_at_utc_us != _utc_us(delivery.deadline_at)
        # The locked native attempt is the renewable upper authority. The original
        # caller's receipt can retain an older expiry after a same-fence heartbeat.
        or kind == "BOUND" and not _utc_us(lease.acquired_at) <= auth.transaction_now_utc_us < auth.deadline_at_utc_us
        or not isinstance(first, int) or not isinstance(last, int)
        or not first <= auth.transaction_now_utc_us < last
        or not grant.budget.period_start_utc_us <= auth.transaction_now_utc_us < grant.budget.period_end_utc_us
        or auth.transaction_now_utc_us < _utc_us(correlation.created_at)
        or (intent.execution_contract_sha256, intent.toolset_sha256)
        != (grant.execution_contract_sha256, grant.toolset_sha256)
    ):
        raise PrimaryHoldBindRepositoryError()
    c2.validate_static_intent_lineage_v1(
        plan, intent, expected_input_snapshot=grant.input_snapshot, expected_evidence_bundle=grant.evidence,
        expected_pricing_snapshot=grant.pricing, expected_budget_account=grant.budget,
        expected_reservation=bound.reservation,
    )
    return bound


def _decode_bind_row(
    row: _DbRow, scope: TenantScope, lease: JobLeaseHandle, correlation: AgentRunCorrelation,
    plan: c2.StaticAgentJobPlanV1, delivery: PrimaryHoldBindDeliveryV1, grant: _ApprovedGrant,
) -> PrimaryHoldBindResultV1:
    """核对 135 列原结果顺序及 Q26–Q30 的全等投影，再交给 owning COMMIT。

    Args:
        row: 待复核的原返回行或其映射。
        scope: 本次已验证的原租户作用域。
        lease: 原非持久领取句柄。
        correlation: 已提交的原 ARC 关联。
        plan: 调用者持有的完整原 C2 静态计划。
        delivery: 持久原 Job 时窗和批准来源。
        grant: 已验证的原审批投影。
    Returns:
        未经提交传播的完整待交付绑定结果。
    Raises:
        PrimaryHoldBindRepositoryError 或 ValueError：任一原生行或 C2 原文失配。
    """
    if tuple(row.keys()) != _RETURN_COLUMNS:
        raise PrimaryHoldBindRepositoryError()
    kind = _primitive(row, "result_kind", str)
    if kind != "BOUND" and kind != "EXACT_REPLAY":
        raise PrimaryHoldBindRepositoryError()
    account, hold, effect, invocation, event = tuple(
        _composite(row, alias, columns) for alias, _, columns in _COMPOSITES
    )
    occurred = _primitive(event, "occurred_at", datetime)
    tenant = delivery.tenant_id
    bound = _validate_c2(event, lease, correlation, plan, delivery, grant, kind)
    identity = _hold_identity(tenant, lease.job_id, correlation.id, grant)
    if (
        (bound.invocation_id, bound.invocation_version, bound.reservation)
        != (identity.invocation_id, 1, identity.reservation)
        or _utc_us(occurred) != bound.authorized_run.transaction_now_utc_us
    ):
        raise PrimaryHoldBindRepositoryError()
    numeric = Decimal(grant.hold_minor)
    budget = _budget_key(tenant, grant)
    billing = _billing_key(grant)
    _account_checks(account, budget, billing, grant, occurred, kind)
    reservation: _PhysicalRow = {
        **budget, "reservation_id": identity.reservation.reservation_id,
        "reservation_fingerprint": identity.reservation.reservation_fingerprint,
        "budget_subject_id": identity.subject_id, "budget_subject_version": 1, "budget_subject_sha256": identity.subject_sha256,
    }
    invocation_key: _PhysicalRow = {
        "tenant_id": tenant, "invocation_id": identity.invocation_id, "invocation_version": 1,
        "intent_sha256": bound.intent_sha256,
    }
    if hold != {
        **reservation, "max_hold_minor": numeric, "charged_minor": Decimal(0), "released_minor": Decimal(0),
        "state": "HOLD_COMMITTED", "row_version": 0, "created_at": occurred, "settled_at": None,
    } or effect != {
        **reservation, "effect_ordinal": 0, "effect_kind": "HOLD_COMMITTED", "amount_minor": numeric,
        "effect_fingerprint": identity.effect_fingerprint, **dict.fromkeys(_RESOLUTION_SUFFIX), "created_at": occurred,
    } or event != {
        **invocation_key, "event_ordinal": 0, "event_kind": "BOUND",
        "event_bytes": _EVENT_PREFIX + c2.encode_bound_body_v1(bound), "event_sha256": bound.binding_fingerprint,
        "occurred_at": occurred,
    }:
        raise PrimaryHoldBindRepositoryError()
    e, d, u, evidence, pricing = grant.experiment, grant.decision, grant.unit, grant.evidence, grant.pricing
    expected_invocation: _PhysicalRow = {
        **reservation, **billing, **invocation_key,
        "experiment_id": e.experiment_id, "experiment_version": e.experiment_version,
        "experiment_config_sha256": e.experiment_config_sha256, "decision_batch_id": d.decision_batch_id,
        "decision_batch_version": d.decision_batch_version, "decision_batch_sha256": d.decision_batch_sha256,
        "unit_id": u.unit_id, "unit_version": u.unit_version, "unit_sha256": u.unit_sha256,
        "candidate_id": u.candidate_id, "security_id": u.security_id,
        "evidence_bundle_id": evidence.evidence_bundle_id, "evidence_bundle_version": evidence.evidence_bundle_version,
        "evidence_bundle_sha256": evidence.evidence_bundle_sha256, "pricing_snapshot_id": pricing.pricing_snapshot_id,
        "pricing_snapshot_version": pricing.pricing_snapshot_version, "pricing_snapshot_sha256": pricing.pricing_snapshot_sha256,
        "logical_model": grant.route.logical_model, "physical_model": grant.route.physical_model, "model_policy_version": 1,
        "role": "PRIMARY", "job_run_id": lease.job_id, "correlation_id": correlation.id,
        "reserved_host_run_id": correlation.reserved_host_run_id, "original_invocation_attempt_id": lease.attempt_id,
        "original_invocation_attempt_fence": lease.fence, "original_invocation_attempt_token_sha256": sha256(
            lease.raw_token.encode("utf-8", errors="strict")
        ).hexdigest(),
        "sink_key_sha256": bound.sink_key_sha256, "binding_fingerprint": bound.binding_fingerprint, "created_at": occurred,
        **_issued_fields(invocation, kind, occurred, bound, scope, lease),
    }
    if expected_invocation != invocation:
        raise PrimaryHoldBindRepositoryError()
    return PrimaryHoldBindResultV1(bound, occurred, grant.hold_minor, identity.effect_fingerprint, kind)
