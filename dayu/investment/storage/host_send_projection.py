"""独立 relay 提交 Host 投影及提交确认未知时的精确重放。"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
import os
from typing import Protocol
from uuid import UUID

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, DBAPIError

from dayu.investment.domain.agent_jobs import verify_send_intent_leaf_v1
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingV1,
    ConsumedSendIntentHostCaptureV1,
)

DAYU_O20_HOST_RELAY_DSN_ENV = "DAYU_O20_HOST_RELAY_DSN"
_OTHER_DSNS = (
    "DAYU_PLATFORM_POSTGRES_DSN", "DAYU_PLATFORM_APP_POSTGRES_DSN",
    "DAYU_O20_RECOVERY_DSN", "DAYU_HUMAN_SESSION_VERIFIER_DSN",
)
_RELAY_LOGINS = frozenset(("staged_o20_host_relay", "o20_host_relay"))
_SHA256_BYTES = 32
_MAX_COMMIT_ATTEMPTS = 2
_I64_MAX = (1 << 63) - 1
_RECORD = text("""
    SELECT dayu_o20_api.record_host_send_projection_v1(
        :tenant,:job,:invocation,:version,:intent,:writer_binding,:operation_ordinal,
        :operation_hash,:request_hash,:result_hash,:epoch,:post_root,:request_ordinal,
        :lifecycle_ordinal,:provider_fingerprint,:receipt_bytes,:receipt_hash)
""")
_TENANT = text("SELECT pg_catalog.set_config('app.tenant_id',:tenant,true)")


class O20HostProjectionError(RuntimeError):
    """投影未确认或配置无效；错误不携带 DSN 或原始回执。"""


class O20ConsumptionCommitUnknown(RuntimeError):
    """原治理消费写员无法确认其事务提交结果。"""


class HostProjectionDisposition(str, Enum):
    """数据库已确认的首次插入或完全相同重放。"""

    INSERTED = "INSERTED"
    REPLAYED = "REPLAYED"


@dataclass(frozen=True, slots=True)
class O20ProjectionKeyV1:
    """调用方独立取得的精确 O20 业务父键。"""

    tenant_id: UUID
    job_run_id: UUID
    invocation_id: UUID
    invocation_version: int
    intent_sha256: bytes = field(repr=False)

    def __post_init__(self) -> None:
        """检查父键的精确类型和边界。

        Args:
            无。
        Returns:
            无。
        Raises:
            O20HostProjectionError: UUID、版本或摘要不合法。
        """
        if (
            any(type(value) is not UUID or value.int == 0
                for value in (self.tenant_id, self.job_run_id, self.invocation_id))
            or type(self.invocation_version) is not int or not 1 <= self.invocation_version <= _I64_MAX
            or type(self.intent_sha256) is not bytes or len(self.intent_sha256) != _SHA256_BYTES
        ):
            raise O20HostProjectionError("O20_HOST_PROJECTION_KEY_INVALID")


@dataclass(frozen=True, slots=True)
class O20ConsumptionConfirmationV1:
    """原写员读回的持久绑定及同一行的原件摘要。"""

    binding: ConsumedSendIntentBindingV1
    f_transport_sha256: str
    origin_sha256: str


class O20HostProjectionRepositoryProtocol(Protocol):
    """独立 relay 的提交确认边界。"""

    def record(self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1) -> HostProjectionDisposition:
        """确认不可变投影已插入或完全相同地重放。

        Args:
            key: 独立业务父键。
            host: 从真实 Host 提交后冷读导出的稳定投影。
        Returns:
            已确认的 INSERTED 或 REPLAYED。
        Raises:
            O20HostProjectionError: 写入、重放或提交确认失败。
        """
        ...


class O20ConsumptionRepositoryProtocol(Protocol):
    """原治理消费写员；此协议不新授予任何数据库权限。"""

    def consume(
        self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1, *,
        f_transport_sha256: str, origin_sha256: str,
    ) -> O20ConsumptionConfirmationV1:
        """由原授权写员原子执行四写并确认提交。

        Args:
            key: 原业务父键。
            host: 已经 relay 确认的 Host 投影。
            f_transport_sha256: 原 F 传输摘要。
            origin_sha256: 原来源声明摘要。
        Returns:
            原持久绑定。
        Raises:
            O20ConsumptionCommitUnknown: 无法确认提交。
            O20HostProjectionError: 原治理写员拒绝消费。
        """
        ...

    def recover_exact(
        self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1, *,
        f_transport_sha256: str, origin_sha256: str,
    ) -> O20ConsumptionConfirmationV1 | None:
        """使用新物理连接只读恢复原操作，不生成新消费或新标识。

        Args:
            key: 与首次写入完全相同的父键。
            host: 与首次写入完全相同的投影。
            f_transport_sha256: 原 F 摘要。
            origin_sha256: 原来源摘要。
        Returns:
            原绑定；尚无法确认时返回 None。
        Raises:
            O20HostProjectionError: 原持久证据失配或读取失败。
        """
        ...


def _parameters(key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1) -> dict[str, str | int | bytes | UUID]:
    """将显式父键和投影转换为固定 SQL 参数。

    Args:
        key: 精确父键。
        host: 十二个稳定 Host 字段。
    Returns:
        固定十七参数映射。
    Raises:
        O20HostProjectionError: 父键、投影或首叶 codec 校验失败。
    """
    key.__post_init__()
    try:
        host.__post_init__()
        if verify_send_intent_leaf_v1(
            host.send_intent_receipt_bytes, host.send_intent_receipt_sha256,
            request_ordinal=host.request_ordinal,
        ) is None:
            raise ValueError
    except ValueError:
        raise O20HostProjectionError("O20_HOST_PROJECTION_LEAF_INVALID") from None
    return {
        "tenant": key.tenant_id, "job": key.job_run_id, "invocation": key.invocation_id,
        "version": key.invocation_version, "intent": key.intent_sha256.hex(),
        "writer_binding": host.writer_binding_sha256, "operation_ordinal": host.operation_receipt_ordinal,
        "operation_hash": host.operation_receipt_sha256, "request_hash": host.request_sha256,
        "result_hash": host.result_sha256, "epoch": host.writer_epoch, "post_root": host.post_root_sha256,
        "request_ordinal": host.request_ordinal, "lifecycle_ordinal": host.lifecycle_ordinal,
        "provider_fingerprint": host.provider_request_fingerprint,
        "receipt_bytes": host.send_intent_receipt_bytes, "receipt_hash": host.send_intent_receipt_sha256,
    }


class PostgresO20HostProjectionRepository:
    """持有独立 relay 引擎，绝不 SET ROLE 或直接写表。"""

    def __init__(self, relay: Engine) -> None:
        """接收由部署边界配置的独立 relay 引擎。

        Args:
            relay: 仅用于 relay 的 PostgreSQL 引擎。
        Returns:
            无。
        Raises:
            O20HostProjectionError: 方言不是 PostgreSQL。
        """
        if relay.dialect.name != "postgresql":
            raise O20HostProjectionError("O20_HOST_RELAY_POSTGRES_REQUIRED")
        self._relay = relay

    def record(self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1) -> HostProjectionDisposition:
        """提交投影；仅在 commit 阶段未知时以新连接精确重放一次。

        Args:
            key: 原精确父键。
            host: 同一原提交的稳定投影。
        Returns:
            数据库已确认的插入或重放结果。
        Raises:
            O20HostProjectionError: 执行失败、返回值失配或两次均无法确认提交。
        """
        parameters = _parameters(key, host)
        try:
            for attempt in range(_MAX_COMMIT_ATTEMPTS):
                with self._relay.connect() as conn:
                    transaction = conn.begin()
                    try:
                        conn.execute(_TENANT, {"tenant": str(key.tenant_id)})
                        result = conn.execute(_RECORD, parameters).scalar_one()
                        disposition = HostProjectionDisposition(result)
                    except (DBAPIError, OSError, ValueError):
                        transaction.rollback()
                        raise O20HostProjectionError("O20_HOST_PROJECTION_WRITE_REJECTED") from None
                    try:
                        transaction.commit()
                    except (DBAPIError, OSError):
                        conn.invalidate()
                        if attempt == _MAX_COMMIT_ATTEMPTS - 1:
                            raise O20HostProjectionError("O20_HOST_PROJECTION_COMMIT_UNCONFIRMED") from None
                    else:
                        return disposition
        except (DBAPIError, OSError, ValueError):
            raise O20HostProjectionError("O20_HOST_RELAY_CONNECTION_FAILED") from None
        raise O20HostProjectionError("O20_HOST_PROJECTION_COMMIT_UNCONFIRMED")

    def close(self) -> None:
        """释放本仓储持有的独立 relay 连接池。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self._relay.dispose()


def create_o20_host_projection_repository(environment: Mapping[str, str] = os.environ) -> PostgresO20HostProjectionRepository:
    """仅在显式装配时读取独立 DSN 配置，不创建或管理 credential。

    Args:
        environment: 部署环境映射；只按固定配置名读取。
    Returns:
        使用独立 relay 登录、关闭参数回显的仓储。
    Raises:
        O20HostProjectionError: 配置缺失、登录错误或与其它职责复用身份。
    """
    try:
        url = make_url(environment[DAYU_O20_HOST_RELAY_DSN_ENV])
        if url.drivername != "postgresql+psycopg" or url.username not in _RELAY_LOGINS:
            raise ValueError
        for name in _OTHER_DSNS:
            value = environment.get(name)
            if value:
                other = make_url(value)
                if (url.host, url.port, url.database, url.username) == (other.host, other.port, other.database, other.username):
                    raise ValueError
    except (KeyError, ValueError, ArgumentError):
        raise O20HostProjectionError("O20_HOST_RELAY_CONFIGURATION_INVALID") from None
    return PostgresO20HostProjectionRepository(create_engine(url, hide_parameters=True))
