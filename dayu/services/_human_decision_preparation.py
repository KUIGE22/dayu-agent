"""真人动作的私有配置准入与唯一资源所有权，不让业务 Service 持有基础设施。"""

from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from uuid import UUID

import httpx
from sqlalchemy import Engine
from sqlalchemy.engine import make_url

from dayu.investment import config as configuration
from dayu.investment.composition import PlatformHumanDecisionServiceProtocol
from dayu.investment.config import PlatformSettings, PlatformSettingsError
from dayu.investment.storage.db import create_platform_engine
from dayu.investment.storage.human_session_runtime import PostgresClockConfirmedHumanSessionVerifierRepository, probe_human_session_runtime
from dayu.investment.storage.postgres_human_sessions import PostgresHumanDecisionRepository
from dayu.services.human_decision_service import HumanDecisionService, UnavailableHumanDecisionService
from dayu.services.oidc_human_session_authority import OidcHumanSessionAuthority, OidcHumanSessionConfigV1

_PG_DEFAULT_PORT = 5432
_ROUTING_OVERRIDES = frozenset(("host", "hostaddr", "port", "dbname", "service", "options"))


@dataclass(frozen=True, slots=True)
class HumanDecisionAdmission:
    """已验证的私有启动输入；连接和端点凭据不得进入 repr 或公开设置。"""

    application_dsn: str = field(repr=False)
    verifier_dsn: str = field(repr=False)
    provider: OidcHumanSessionConfigV1
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


class PreparedHumanDecisionRuntime:
    """唯一资源 owner：公开窄 Service 与幂等 close，不暴露 engine、session 或凭据。"""

    def __init__(self, service: PlatformHumanDecisionServiceProtocol, resources: ExitStack) -> None:
        """参数为公开 Service 与已转交资源栈；保存所有权，无返回或预期异常。"""
        self._service = service
        self._resources = resources
        self._closed = False

    @property
    def service(self) -> PlatformHumanDecisionServiceProtocol:
        """参数无；返回只读的公开窄 Service 引用，不暴露资源；无预期异常。"""
        return self._service

    def close(self) -> None:
        """参数无；逆序关闭自持资源恰好一次；资源关闭异常原样传播，无返回。"""
        if not self._closed:
            self._closed = True
            self._resources.close()


def admit_human_decisions(settings: PlatformSettings, environment: Mapping[str, str]) -> HumanDecisionAdmission | None:
    """在创建 HTTP/PG/Host/Fins 之前解析全部真人配置，不读取生产凭据文件。

    Args:
        settings: 已验证的平台配置；默认真人功能禁用。
        environment: 显式部署环境，秘密仅在本私有启动边界读取。
    Returns:
        启用时的已准入私有输入；禁用时为空且不读取 DSN 值。
    Raises:
        PlatformSettingsError: 缺失、错误 provider、不同库、路由覆盖或复用登录。
    """
    if not settings.human_session_enabled:
        return None
    try:
        app = environment[settings.postgres_dsn_env or configuration.DAYU_PLATFORM_POSTGRES_DSN_ENV]
        verifier = environment[configuration.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV]
        app_url, verifier_url = make_url(app), make_url(verifier)
        for url in (app_url, verifier_url):
            if (url.drivername != "postgresql+psycopg" or not url.host or not url.database or not url.username
                    or set(url.query) & _ROUTING_OVERRIDES):
                raise ValueError
        if (app_url.host, app_url.port or _PG_DEFAULT_PORT, app_url.database) != (
            verifier_url.host, verifier_url.port or _PG_DEFAULT_PORT, verifier_url.database,
        ) or verifier_url.username != "dayu_human_session_verifier" or app_url.username == verifier_url.username:
            raise ValueError
        for name in (configuration.DAYU_O20_HOST_RELAY_DSN_ENV, "DAYU_O20_RECOVERY_DSN"):
            if environment.get(name) and make_url(environment[name]).username == verifier_url.username:
                raise ValueError
        provider = OidcHumanSessionConfigV1(
            UUID(environment[configuration.DAYU_HUMAN_SESSION_AUTHORITY_ID_ENV]),
            environment[configuration.DAYU_HUMAN_SESSION_ISSUER_ENV], environment[configuration.DAYU_HUMAN_SESSION_AUDIENCE_ENV],
            environment[configuration.DAYU_HUMAN_SESSION_JWKS_URL_ENV], environment[configuration.DAYU_HUMAN_SESSION_ASSERTION_STATUS_URL_ENV],
        )
        return HumanDecisionAdmission(app, verifier, provider, environment[configuration.DAYU_HUMAN_SESSION_CLIENT_ID_ENV],
                                      environment[configuration.DAYU_HUMAN_SESSION_CLIENT_SECRET_ENV])
    except Exception:
        raise PlatformSettingsError("HUMAN_SESSION_STARTUP_CONFIGURATION_INVALID") from None


def build_human_decision_runtime(admission: HumanDecisionAdmission | None, *, application: Engine | None = None) -> PreparedHumanDecisionRuntime:
    """构造独立 verifier 和 provider；成功转交一个资源 owner，失败全部逆序关闭。

    Args:
        admission: 私有无副作用准入结果；为空时构造显式 unavailable。
        application: 普通平台已持有的原 app 引擎；不转移其所有权。
    Returns:
        公开 Service 和唯一资源生命周期；Service 自身仅持仓储/authority 协议。
    Raises:
        RuntimeError: 资源、当前权限或数据库不可用，错误不回显秘密。
    """
    if admission is None:
        return PreparedHumanDecisionRuntime(UnavailableHumanDecisionService(), ExitStack())
    try:
        with ExitStack() as resources:
            client = httpx.Client(auth=httpx.BasicAuth(admission.client_id, admission.client_secret), follow_redirects=False)
            resources.callback(client.close)
            if application is None:
                application = create_platform_engine(admission.application_dsn)
                resources.callback(application.dispose)
            verifier = create_platform_engine(admission.verifier_dsn)
            resources.callback(verifier.dispose)
            probe_human_session_runtime(application, verifier)
            service = HumanDecisionService(OidcHumanSessionAuthority(admission.provider, client),
                                            PostgresClockConfirmedHumanSessionVerifierRepository(verifier), PostgresHumanDecisionRepository(application))
            resources.callback(service.close)
            return PreparedHumanDecisionRuntime(service, resources.pop_all())
    except Exception:
        raise RuntimeError("HUMAN_SESSION_RUNTIME_ADMISSION_FAILED") from None
