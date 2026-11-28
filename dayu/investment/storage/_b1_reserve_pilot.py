"""B1 保留试点的私有准入值及同连接验证协议。"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, auto
from uuid import UUID

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from dayu.investment.domain.jobs import JobRepositoryFailureError
from dayu.investment.storage.db import PLATFORM_APP_ROLE

_PILOT_PG_VERSION = 160014
_OID_LIMIT = 1 << 32
_SYSTEM_IDENTIFIER_LIMIT = 1 << 64
_SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)
_SYSTEM_IDENTIFIER = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)


class _B1ReservePilotOperation(Enum):
    """此试点 Store 仅开放这三个实际方法的自有根事务。"""

    ENQUEUE = auto()
    CLAIM = auto()
    RESERVE = auto()


@dataclass(frozen=True, slots=True)
class _B1ReservePilotIdentity:
    """受控组合根已核对的实例、数据目录与单次资源世代身份。"""

    resource_scope: UUID
    scope_generation: UUID
    system_identifier: str = field(repr=False)
    postmaster_start_at: datetime
    database_oid: int
    database_name: str
    session_login_oid: int
    session_login_name: str
    effective_app_oid: int
    effective_app_name: str
    server_version_num: int
    schema_oid: int
    correlation_table_oid: int
    function_oids: tuple[int, int, int, int]
    policy_oids: tuple[int, ...]
    directory_sha256: str

    def __post_init__(self) -> None:
        """校验组合根传入的身份形状。

        Args:
            无。
        Returns:
            无。
        Raises:
            JobRepositoryFailureError: 身份形状不符合隔离试点准入。
        """
        if (
            type(self.resource_scope) is not UUID or self.resource_scope.int == 0
            or type(self.scope_generation) is not UUID or self.scope_generation.int == 0
            or type(self.system_identifier) is not str or _SYSTEM_IDENTIFIER.fullmatch(self.system_identifier) is None
            or int(self.system_identifier) >= _SYSTEM_IDENTIFIER_LIMIT
            or type(self.postmaster_start_at) is not datetime or self.postmaster_start_at.utcoffset() is None
            or type(self.effective_app_name) is not str or self.effective_app_name != PLATFORM_APP_ROLE
            or type(self.server_version_num) is not int or self.server_version_num != _PILOT_PG_VERSION
            or type(self.function_oids) is not tuple or len(self.function_oids) != 4
            or type(self.policy_oids) is not tuple or not self.policy_oids
            or type(self.directory_sha256) is not str or _SHA256.fullmatch(self.directory_sha256) is None
        ):
            raise JobRepositoryFailureError()
        oids = (
            self.database_oid, self.session_login_oid, self.effective_app_oid, self.schema_oid,
            self.correlation_table_oid, *self.function_oids, *self.policy_oids,
        )
        if (
            any(type(oid) is not int or not 0 < oid < _OID_LIMIT for oid in oids)
            or self.session_login_oid == self.effective_app_oid
            or len(set(self.function_oids)) != len(self.function_oids)
            or len(set(self.policy_oids)) != len(self.policy_oids)
        ):
            raise JobRepositoryFailureError()
        for name in (self.database_name, self.session_login_name):
            if type(name) is not str or not name or "\x00" in name:
                raise JobRepositoryFailureError()
        if self.session_login_name == self.effective_app_name:
            raise JobRepositoryFailureError()


@dataclass(frozen=True, slots=True, eq=False)
class _B1ReservePilotAdmission:
    """绑定同一受控资源与会话工厂的私有准入。

    项目测试组合根持有签发、实时观察与撤销能力。仓储只能在其本次自有
    app Connection 上消费该能力。身份值本身不提供数据库或管理连接。
    """

    engine: Engine = field(repr=False)
    session_factory: sessionmaker[Session] = field(repr=False)
    identity: _B1ReservePilotIdentity
    is_active: Callable[[_B1ReservePilotIdentity], bool] = field(repr=False)
    verify_connection: Callable[[Connection], None] = field(repr=False)

    def require_live(self, session_factory: sessionmaker[Session]) -> None:
        """在会话工厂调用之前检查精确绑定及当前资源世代。

        Args:
            session_factory: 本仓储固定的 app 会话工厂。
        Returns:
            无。
        Raises:
            JobRepositoryFailureError: 类型、工厂、引擎或活跃资源不匹配。
        """
        try:
            if (
                type(self.identity) is not _B1ReservePilotIdentity
                or not isinstance(self.engine, Engine)
                or type(session_factory) is not sessionmaker
                or session_factory is not self.session_factory
                or session_factory.kw.get("bind") is not self.engine
                or session_factory.kw.get("binds") is not None
                or not callable(self.verify_connection)
                or self.is_active(self.identity) is not True
            ):
                raise JobRepositoryFailureError()
        except Exception:
            raise JobRepositoryFailureError() from None

    def attest_checkout(self, connection: Connection) -> None:
        """验证当前 checkout 并确保回到同一物理连接和自有根事务。

        Args:
            connection: 当前 owning Session 已 checkout 的 app 连接。
        Returns:
            无，调用方可继续在原事务设置租户。
        Raises:
            JobRepositoryFailureError: 验证、事务/物理连接完整性或活跃资源失败。
        """
        try:
            transaction = connection.get_transaction()
            if (
                connection.engine is not self.engine or connection.closed or connection.invalidated
                or transaction is None or not transaction.is_active or connection.in_nested_transaction()
            ):
                raise JobRepositoryFailureError()
            driver = connection.connection.driver_connection
            if self.verify_connection(connection) is not None:
                raise JobRepositoryFailureError()
            self.require_live(self.session_factory)
            if (
                connection.closed or connection.invalidated or connection.get_transaction() is not transaction
                or not transaction.is_active or connection.in_nested_transaction()
                or connection.connection.driver_connection is not driver
            ):
                raise JobRepositoryFailureError()
        except Exception:
            raise JobRepositoryFailureError() from None
