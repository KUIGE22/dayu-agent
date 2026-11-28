"""在独占认证连接上执行 O18 封存并复核 PostgreSQL 返回。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Context, Decimal, DecimalException, Inexact, InvalidOperation
from hashlib import sha256
from typing import Never, TypeAlias, TypeVar
from uuid import UUID

from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from psycopg.pq import TransactionStatus
from sqlalchemy import Connection, Engine, RowMapping, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.agent_jobs import PricingKeyV1
from dayu.investment.domain.configured_pricing import (
    _RATE_FIELDS,
    ConfiguredPricingCommitUnknownError,
    ConfiguredPricingIdentityConflictError,
    ConfiguredPricingInputError,
    ConfiguredPricingNotAuthorizedError,
    ConfiguredPricingPredecessorError,
    ConfiguredPricingRepositoryError,
    ConfiguredPricingSealResultV1,
    ConfiguredPricingWindowConflictError,
    SealConfiguredPricingRequestV1,
    build_configured_pricing_document,
    validate_seal_configured_pricing_request,
)
from dayu.investment.domain.identifiers import TenantScope

_EXECUTOR_ROLE = "dayu_staged_o18_executor"
_LOGIN_PREFIX = "dayu_staged_o18_exec_"
_LOGIN_QUERY = "SELECT session_user::pg_catalog.text,current_user::pg_catalog.text"
_SET_TENANT = text("SELECT pg_catalog.set_config('app.tenant_id',CAST(:scope AS pg_catalog.text),true)")
_EXCLUSION_NAME = "ex_model_pricing_snapshots_effective"
_O18_ERRORS: Mapping[tuple[str, str], type[Exception]] = {
    ("P0001", "O18_PRICING_INVALID"): ConfiguredPricingInputError,
    ("P0001", "O18_PRICING_IDENTITY_CONFLICT"): ConfiguredPricingIdentityConflictError,
    ("P0001", "O18_PRICING_PREDECESSOR_INVALID"): ConfiguredPricingPredecessorError,
    ("42501", "O18_PRICING_NOT_AUTHORIZED"): ConfiguredPricingNotAuthorizedError,
}
_Q25_COLUMNS = (
    "tenant_id", "pricing_snapshot_id", "pricing_snapshot_version", "pricing_snapshot_sha256",
    "provider_billing_account_id", "provider_account_version", "provider_account_digest", "route_digest",
    "logical_model", "physical_model", "currency", "currency_minor_exponent",
    "uncached_input_rate_per_million", "cached_read_input_rate_per_million",
    "cache_creation_input_rate_per_million", "cache_creation_rate_mode",
    "ordinary_output_rate_per_million", "reasoning_rate_per_million", "formula_version",
    "effective_from", "effective_until", "config_source_sha256", "state", "row_version", "created_at", "sealed_at",
)
_RETURN_COLUMNS = (*_Q25_COLUMNS, "provider_code", "result_kind")
_SEAL_ENTRY = text(
    "SELECT " + ",".join(f"(sealed.pricing_snapshot).{name} AS {name}" for name in _Q25_COLUMNS)
    + ",sealed.provider_code AS provider_code,sealed.result_kind AS result_kind "
    "FROM dayu_platform.seal_model_pricing_snapshot_v1("
    "CAST(:tenant_id AS pg_catalog.uuid),CAST(:pricing_snapshot_id AS pg_catalog.uuid),"
    "CAST(:pricing_snapshot_version AS pg_catalog.int8),CAST(:pricing_bytes AS pg_catalog.bytea),"
    "CAST(:config_source_bytes AS pg_catalog.bytea)) AS sealed"
)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_RATE_QUANTUM = Decimal("0.000000000000000001")
_RATE_PRECISION = 38
_MICROSECONDS_PER_SECOND = 1_000_000
_SECONDS_PER_DAY = 86_400
_DbRow: TypeAlias = RowMapping | Mapping[str, UUID | str | int | Decimal | datetime | None]
_DbType = TypeVar("_DbType", UUID, str, int, Decimal, datetime)


class PostgresConfiguredPricingStore:
    """专用 O18 LOGIN 的定价仓储，由隔离组合根显式装配。"""

    def __init__(self, engine: Engine) -> None:
        """固定承载专用 LOGIN 的 Psycopg Engine。

        Args:
            engine: 不带普通应用角色 hook 的专用 PostgreSQL Engine。
        Returns:
            无。
        Raises:
            ConfiguredPricingRepositoryError: 工厂类型或驱动不符。
        """
        if not isinstance(engine, Engine) or (engine.dialect.name, engine.dialect.driver) != ("postgresql", "psycopg"):
            raise ConfiguredPricingRepositoryError()
        self._engine = engine

    def seal(self, scope: TenantScope, request: SealConfiguredPricingRequestV1) -> ConfiguredPricingSealResultV1:
        """用原请求在一次 owning 事务封存或精确回读价格。

        Args:
            scope: 调用者受信租户范围。
            request: 原价格定位、原规范文档与原配置字节。
        Returns:
            提交并关闭之后的完整封存或精确回读结果。
        Raises:
            ConfiguredPricingInputError: 请求闭合性或定位不符。
            ConfiguredPricingNotAuthorizedError: 实际认证角色或租户未获许可。
            ConfiguredPricingIdentityConflictError: 同键已有不同的事实内容。
            ConfiguredPricingPredecessorError: 存量状态或时间不合法。
            ConfiguredPricingWindowConflictError: 原生排斥约束冲突。
            ConfiguredPricingRepositoryError: 未登记的访问、解码或清理失败。
            ConfiguredPricingCommitUnknownError: 未能确认提交结果。
        """
        tenant = validate_seal_configured_pricing_request(scope, request)
        try:
            conn = self._engine.connect()
        except Exception:
            raise ConfiguredPricingRepositoryError() from None
        try:
            driver = conn.connection.driver_connection
            if (
                conn.engine is not self._engine or conn.in_transaction() or not isinstance(driver, PsycopgConnection)
                or driver.autocommit or driver.info.transaction_status != TransactionStatus.IDLE
            ):
                raise ConfiguredPricingRepositoryError()
            transaction = conn.begin()
            _bind_scope(conn, tenant)
            # 驱动先于适配器解码；UTC 保持极限年份可表示，ISO 固定时间文本格式。
            conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            conn.exec_driver_sql("SET LOCAL DateStyle = 'ISO, YMD'")
            row: _DbRow = conn.execute(_SEAL_ENTRY, {
                "tenant_id": tenant,
                "pricing_snapshot_id": request.pricing_snapshot_id,
                "pricing_snapshot_version": request.pricing_snapshot_version,
                "pricing_bytes": request.document.canonical_bytes,
                "config_source_bytes": request.config_source_bytes,
            }).mappings().one()
            result = _decode_seal_result(row, tenant, request)
            if (
                conn.connection.driver_connection is not driver or conn.get_transaction() is not transaction
                or not transaction.is_active or conn.in_nested_transaction()
            ):
                raise ConfiguredPricingRepositoryError()
        except BaseException as error:
            _abort(conn, _operation_error(error))

        try:
            transaction.commit()
        except BaseException as error:
            # 回滚仍须尝试，但不能用于推断 server COMMIT 是否发生。
            _abort(conn, ConfiguredPricingCommitUnknownError() if isinstance(error, Exception) else error)
        try:
            conn.close()
        except Exception:
            raise ConfiguredPricingRepositoryError() from None
        return result


def _bind_scope(conn: Connection, tenant: UUID) -> None:
    """在当前根事务上核对物理 LOGIN 并建立精确作用域。

    Args:
        conn: 已 checkout 的原生 owning Connection。
        tenant: 已验证的非零租户。
    Returns:
        无。
    Raises:
        ConfiguredPricingNotAuthorizedError: 登录角色、有效角色或租户设置失配。
        DBAPIError: PostgreSQL 拒绝检查或设置。
    """
    expected_login = _LOGIN_PREFIX + tenant.hex
    if tuple(conn.exec_driver_sql(_LOGIN_QUERY).one()) != (expected_login, expected_login):
        raise ConfiguredPricingNotAuthorizedError()
    conn.exec_driver_sql(f"SET LOCAL ROLE {_EXECUTOR_ROLE}")
    if tuple(conn.exec_driver_sql(_LOGIN_QUERY).one()) != (expected_login, _EXECUTOR_ROLE):
        raise ConfiguredPricingNotAuthorizedError()
    if conn.execute(_SET_TENANT, {"scope": str(tenant)}).scalar_one() != str(tenant):
        raise ConfiguredPricingNotAuthorizedError()


def _decode_seal_result(row: _DbRow, tenant: UUID, request: SealConfiguredPricingRequestV1) -> ConfiguredPricingSealResultV1:
    """核对 26+2 返回列及其重建原字节和成功时点。

    Args:
        row: PostgreSQL 的原映射行，保持投影顺序。
        tenant: 本次作用域的认证租户。
        request: 原始封存或回读请求。
    Returns:
        供当前事务待提交的已验结果。
    Raises:
        ConfiguredPricingRepositoryError: 类型、顺序、复建证据或时间失配。
        ConfiguredPricingInputError: 返回行无法编码为合法价格文档。
    """
    if tuple(row.keys()) != _RETURN_COLUMNS:
        raise ConfiguredPricingRepositoryError()
    snapshot = _column(row, "pricing_snapshot_id", UUID)
    version = _column(row, "pricing_snapshot_version", int)
    digest = _column(row, "pricing_snapshot_sha256", str)
    source_sha = _column(row, "config_source_sha256", str)
    if (
        (_column(row, "tenant_id", UUID), snapshot, version) != (tenant, request.pricing_snapshot_id, request.pricing_snapshot_version)
        or _column(row, "state", str) != "SEALED" or _column(row, "row_version", int) != 1
        or source_sha != sha256(request.config_source_bytes).hexdigest()
    ):
        raise ConfiguredPricingRepositoryError()
    effective_from = _utc(_column(row, "effective_from", datetime))
    effective_until = _utc(_column(row, "effective_until", datetime))
    created_at = _utc(_column(row, "created_at", datetime))
    sealed_at = _utc(_column(row, "sealed_at", datetime))
    kind = _column(row, "result_kind", str)
    if not created_at <= sealed_at < effective_until or (kind != "SEALED" and kind != "EXACT_REPLAY"):
        raise ConfiguredPricingRepositoryError()

    fields: dict[str, str | int] = {
        "tenant_id": tenant.hex,
        "pricing_snapshot_id": snapshot.hex,
        "pricing_snapshot_version": version,
        "provider_billing_account_id": _column(row, "provider_billing_account_id", UUID).hex,
        "provider_account_version": _column(row, "provider_account_version", int),
        "provider_account_digest": _column(row, "provider_account_digest", str),
        "route_digest": _column(row, "route_digest", str),
        "provider_code": _column(row, "provider_code", str),
        "logical_model": _column(row, "logical_model", str),
        "physical_model": _column(row, "physical_model", str),
        "currency": _column(row, "currency", str),
        "currency_minor_exponent": _column(row, "currency_minor_exponent", int),
        "cache_creation_rate_mode": _column(row, "cache_creation_rate_mode", str),
        "formula_version": _column(row, "formula_version", int),
        "effective_from_utc_us": _utc_us(effective_from),
        "effective_until_utc_us": _utc_us(effective_until),
        "config_source_sha256": source_sha,
    }
    for name in _RATE_FIELDS:
        fields[name] = _rate(_column(row, name, Decimal))
    document = build_configured_pricing_document(fields)
    if document != request.document or digest != document.sha256:
        raise ConfiguredPricingRepositoryError()
    return ConfiguredPricingSealResultV1(PricingKeyV1(snapshot, version, digest), document, sealed_at, kind)


def _column(row: _DbRow, name: str, expected: type[_DbType]) -> _DbType:
    """按名读取原返回值并验证 exact 原生类型。

    Args:
        row: 本次 lower 返回映射。
        name: 固定列名。
        expected: 预期的 Python 原生列类型。
    Returns:
        原始列值。
    Raises:
        ConfiguredPricingRepositoryError: NULL、子类或原生类型漂移。
    """
    value = row[name]
    if not isinstance(value, expected) or type(value) is not expected:
        raise ConfiguredPricingRepositoryError()
    return value


def _utc(value: datetime) -> datetime:
    """把可表示的 aware 原时点精确转换成 UTC。

    Args:
        value: 原 PostgreSQL 时间戳。
    Returns:
        同一时点的 aware UTC datetime。
    Raises:
        ConfiguredPricingRepositoryError: 时区缺失或 UTC 越界。
    """
    try:
        if value.utcoffset() is not None:
            return value.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        raise ConfiguredPricingRepositoryError() from None
    raise ConfiguredPricingRepositoryError()


def _utc_us(value: datetime) -> int:
    """以整数运算求 UTC 时间戳距 Unix 起点的微秒数。

    Args:
        value: 已验证的 UTC 时间。
    Returns:
        精确的整数微秒数。
    Raises:
        无。
    """
    interval = value - _EPOCH
    return (interval.days * _SECONDS_PER_DAY + interval.seconds) * _MICROSECONDS_PER_SECOND + interval.microseconds


def _rate(value: Decimal) -> str:
    """在独立精度上下文中转换可无损存入 numeric(38,18) 的价格。

    Args:
        value: 原 PostgreSQL Decimal。
    Returns:
        非负、无指数且固定 18 个小数位的费率文本。
    Raises:
        ConfiguredPricingRepositoryError: 非有限、带负号、越界或需要舍入。
    """
    if not value.is_finite() or value.is_signed():
        raise ConfiguredPricingRepositoryError()
    try:
        context = Context(prec=_RATE_PRECISION, traps=[Inexact, InvalidOperation])
        return format(context.quantize(value, _RATE_QUANTUM), "f")
    except DecimalException:
        raise ConfiguredPricingRepositoryError() from None


def _operation_error(error: BaseException) -> BaseException:
    """净化已登记的 psycopg 诊断，保留控制流中断。

    Args:
        error: 本次拥有事务的原操作异常。
    Returns:
        闭合的 O18 异常，或原控制流中断。
    Raises:
        无。
    """
    if not isinstance(error, Exception):
        return error
    if isinstance(error, ConfiguredPricingNotAuthorizedError):
        return ConfiguredPricingNotAuthorizedError()
    if isinstance(error, DBAPIError) and isinstance(original := error.orig, PsycopgError):
        if original.sqlstate == "23P01" and original.diag.constraint_name == _EXCLUSION_NAME:
            return ConfiguredPricingWindowConflictError()
        error_type = _O18_ERRORS.get((original.sqlstate or "", original.diag.message_primary or ""))
        if error_type is not None:
            return error_type()
    return ConfiguredPricingRepositoryError()


def _abort(conn: Connection, error: BaseException) -> Never:
    """尝试回滚与关闭并保留未知提交或中断的因果语义。

    Args:
        conn: 本层 checkout 的原连接。
        error: 经分类的调用失败或控制流异常。
    Returns:
        不返回。
    Raises:
        BaseException: 原控制流或第一个清理中断。
        ConfiguredPricingRepositoryError: 清理或原操作失败，含未知提交子类。
    """
    cleanup_failed = False
    cleanup_control: BaseException | None = None
    for action in (conn.rollback, conn.close):
        try:
            action()
        except BaseException as cleanup_error:
            cleanup_failed = True
            if cleanup_control is None and not isinstance(cleanup_error, Exception):
                cleanup_control = cleanup_error
    if not isinstance(error, Exception):
        raise error
    if cleanup_control is not None:
        raise cleanup_control
    if cleanup_failed and not isinstance(error, ConfiguredPricingCommitUnknownError):
        raise ConfiguredPricingRepositoryError() from None
    raise error from None
