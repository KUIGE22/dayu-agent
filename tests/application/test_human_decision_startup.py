"""真人配置、正式 startup/provider 装配与唯一生命周期的纯单元验收。"""

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dayu.investment import config
from dayu.investment.composition import PlatformComposition
from dayu.services import _human_decision_preparation as preparation
from dayu.services import startup_preparation as startup
from dayu.services.human_decision_service import HumanDecisionServiceError
from tests.investment.test_human_session import _verified


def _environment() -> dict[str, str]:
    """参数无；返回仅供内存测试的完整正式名配置，无真实凭据；无预期异常。"""
    return {
        config.DAYU_PLATFORM_ENABLED_ENV: "1", config.DAYU_PLATFORM_PROFILE_ENV: "integration",
        config.DAYU_PLATFORM_POSTGRES_DSN_ENV: "postgresql+psycopg://app:private@localhost/isolated",
        config.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: "postgresql+psycopg://dayu_human_session_verifier:separate@localhost/isolated",
        config.DAYU_HUMAN_SESSION_AUTHORITY_ID_ENV: "60000000-0000-0000-0000-000000000001",
        config.DAYU_HUMAN_SESSION_ISSUER_ENV: "https://idp.example.test",
        config.DAYU_HUMAN_SESSION_AUDIENCE_ENV: "dayu-human",
        config.DAYU_HUMAN_SESSION_JWKS_URL_ENV: "https://idp.example.test/jwks",
        config.DAYU_HUMAN_SESSION_ASSERTION_STATUS_URL_ENV: "https://idp.example.test/status",
        config.DAYU_HUMAN_SESSION_CLIENT_ID_ENV: "test-client",
        config.DAYU_HUMAN_SESSION_CLIENT_SECRET_ENV: "synthetic-private-secret",
    }


def test_disabled_has_zero_engines_http_and_host_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为补丁；默认 DISABLED 不创建资源且动作明确不可用，无返回；失配抛断言。"""
    factory = MagicMock(side_effect=AssertionError("unexpected resource"))
    monkeypatch.setattr(preparation, "create_platform_engine", factory)
    monkeypatch.setattr(preparation.httpx, "Client", factory)
    runtime = startup.prepare_human_decision_runtime({})
    with pytest.raises(HumanDecisionServiceError, match="HUMAN_DECISION_DISABLED"):
        runtime.service.record(_verified(), b"bearer")
    runtime.close()
    runtime.close()
    factory.assert_not_called()
    assert config.load_platform_settings({}).o20_profile_schema is config.O20ProfileSchema.DISABLED


@pytest.mark.parametrize("name", [config.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV, config.DAYU_HUMAN_SESSION_ISSUER_ENV,
                                  config.DAYU_HUMAN_SESSION_AUDIENCE_ENV, config.DAYU_HUMAN_SESSION_CLIENT_SECRET_ENV])
def test_missing_or_empty_configuration_fails_before_all_resources(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为缺失字段和补丁；零 HTTP/PG/Host/Fins 副作用且错误不泄密，无返回；失配抛断言。"""
    factory = MagicMock(side_effect=AssertionError("unexpected side effect"))
    monkeypatch.setattr(preparation, "create_platform_engine", factory)
    monkeypatch.setattr(preparation.httpx, "Client", factory)
    for empty in (False, True):
        environment = _environment()
        if empty:
            environment[name] = ""
        else:
            del environment[name]
        with pytest.raises(config.PlatformSettingsError):
            startup.prepare_human_decision_runtime(environment)
    factory.assert_not_called()


@pytest.mark.parametrize(("name", "value"), [
    (config.DAYU_HUMAN_SESSION_ISSUER_ENV, "http://wrong.example.test"),
    (config.DAYU_HUMAN_SESSION_JWKS_URL_ENV, "https://other.example.test/jwks"),
    (config.DAYU_HUMAN_SESSION_AUTHORITY_ID_ENV, "not-a-uuid"),
    (config.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV, "postgresql+psycopg://dayu_human_session_verifier@localhost/other"),
    (config.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV, "postgresql+psycopg://app@localhost/isolated"),
    (config.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV, "postgresql+psycopg://dayu_human_session_verifier@localhost/isolated?hostaddr=private"),
    (config.DAYU_O20_PROFILE_SCHEMA_ENV, "invalid"),
])
def test_invalid_provider_target_or_role_is_rejected_without_io(name: str, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为非法配置；必须在资源创建前拒绝，不回显 DSN/secret，无返回；失配抛断言。"""
    factory = MagicMock(side_effect=AssertionError("unexpected resource"))
    monkeypatch.setattr(preparation, "create_platform_engine", factory)
    environment = {**_environment(), name: value}
    with pytest.raises(config.PlatformSettingsError) as denied:
        startup.prepare_human_decision_runtime(environment)
    assert "private" not in str(denied.value) and "secret" not in str(denied.value)
    factory.assert_not_called()


def test_runtime_owns_exactly_two_engines_and_one_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为内存替身；确认同一 app 与独立 verifier、单 owner、close 恰好一次；失配抛断言。"""
    app, verifier, client = MagicMock(), MagicMock(), MagicMock()
    factory = MagicMock(side_effect=[app, verifier])
    probe = MagicMock()
    monkeypatch.setattr(preparation, "create_platform_engine", factory)
    monkeypatch.setattr(preparation, "probe_human_session_runtime", probe)
    monkeypatch.setattr(preparation.httpx, "Client", MagicMock(return_value=client))
    runtime = startup.prepare_human_decision_runtime(_environment())
    probe.assert_called_once_with(app, verifier)
    assert factory.call_count == 2
    service = runtime.service
    runtime.close()
    runtime.close()
    app.dispose.assert_called_once()
    verifier.dispose.assert_called_once()
    client.close.assert_called_once()
    with pytest.raises(HumanDecisionServiceError, match="HUMAN_DECISION_CLOSED"):
        service.record(_verified(), b"bearer")


def test_partial_runtime_failure_closes_every_owned_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为故障替身；数据库准入失败须逆序释放且不回显秘密，无返回；失配抛断言。"""
    app, verifier, client = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(preparation, "create_platform_engine", MagicMock(side_effect=[app, verifier]))
    monkeypatch.setattr(preparation.httpx, "Client", MagicMock(return_value=client))
    monkeypatch.setattr(preparation, "probe_human_session_runtime", MagicMock(side_effect=RuntimeError("private DSN")))
    with pytest.raises(startup.PlatformCompositionError, match="^HUMAN_SESSION_RUNTIME_ADMISSION_FAILED$"):
        startup.prepare_human_decision_runtime(_environment())
    app.dispose.assert_called_once()
    verifier.dispose.assert_called_once()
    client.close.assert_called_once()


def test_production_provider_exposes_fifth_service_only_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为内存替身；第五项注册来自同一已准入 runtime，不污染默认四项，无返回；失配抛断言。"""
    identity, source, jobs, schedules = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    for service, name in ((identity, "investment_identity"), (source, "investment_sources"), (jobs, "durable_jobs"), (schedules, "durable_schedules")):
        service.platform_service_name = name
    disabled = startup._ProductionServicesProvider(identity_service=identity, source_service=source, job_service=jobs, schedule_service=schedules)
    assert set(disabled.provide_services()) == {"investment_identity", "investment_sources", "durable_jobs", "durable_schedules"}
    human = startup.prepare_human_decision_runtime({})
    enabled = startup._ProductionServicesProvider(identity_service=identity, source_service=source, job_service=jobs,
                                                  schedule_service=schedules, human_decisions=human)
    composition = PlatformComposition(enabled=True, services=enabled.provide_services())
    assert composition.services["human_decisions"] is human.service
    human.close()


def test_ordinary_startup_configuration_fails_before_paths_fins_or_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为目录和补丁；非法 provider 在 queue/paths/Fins/PG/Host 前失败，无返回；失配抛断言。"""
    environment = _environment()
    environment[config.DAYU_PLATFORM_PROFILE_ENV] = "production"
    environment[config.DAYU_PLATFORM_OBJECT_STORAGE_ENV] = "unused"
    environment[config.DAYU_PLATFORM_REDIS_ENV] = "unused"
    environment[config.DAYU_PLATFORM_AUTH_KEY_ENV] = "unused"
    environment[config.DAYU_HUMAN_SESSION_JWKS_URL_ENV] = "https://wrong.example.test/jwks"
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    side_effect = MagicMock(side_effect=AssertionError("unexpected side effect"))
    for name in ("resolve_startup_paths", "_prepare_queue_admission", "_build_s3_store_from_settings", "_prepare_production_platform_dependencies", "HostStore", "Host"):
        monkeypatch.setattr(startup, name, side_effect)
    with pytest.raises(config.PlatformSettingsError):
        startup.prepare_host_runtime_dependencies(workspace_root=tmp_path, config_root=None, execution_options=None,
                                                  runtime_label="m3-test", log_module=__name__)
    side_effect.assert_not_called()


@pytest.mark.parametrize("close_fails", [False, True])
def test_shared_host_root_prepares_human_before_fins_and_closes_borrowed_app_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, close_fails: bool) -> None:
    """参数为目录和资源替身；原 root 早期准入并在路径失败时统一关闭，app 不出现第二 owner；失配抛断言。"""
    environment = {**_environment(), config.DAYU_O20_PROFILE_SCHEMA_ENV: "DISABLED"}
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    settings = config.load_platform_settings(environment)
    app, verifier, client, identity = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    identity.close.side_effect = app.dispose
    monkeypatch.setattr(startup, "create_platform_engine", MagicMock(return_value=app))
    monkeypatch.setattr(startup, "_probe_production_engine", MagicMock())
    monkeypatch.setattr(startup, "create_platform_session_factory", MagicMock())
    monkeypatch.setattr(startup, "PostgresIdentityRepository", MagicMock())
    monkeypatch.setattr(startup, "InvestmentIdentityService", MagicMock(return_value=identity))
    verifier_factory = MagicMock(return_value=verifier)
    monkeypatch.setattr(preparation, "create_platform_engine", verifier_factory)
    probe = MagicMock()
    monkeypatch.setattr(preparation, "probe_human_session_runtime", probe)
    monkeypatch.setattr(preparation.httpx, "Client", MagicMock(return_value=client))
    if close_fails:
        client.close.side_effect = OSError("isolated HTTP close failure")
    monkeypatch.setattr(startup, "ConfigFileResolver", MagicMock(side_effect=OSError("isolated config failure")))
    side_effect = MagicMock(side_effect=AssertionError("Host/Fins side effect"))
    for name in ("_build_s3_store_from_settings", "HostStore", "Host"):
        monkeypatch.setattr(startup, name, side_effect)
    queue_admission = startup._prepare_queue_admission(settings, config.load_platform_queue_settings(environment, settings.profile))
    with pytest.raises(OSError, match="isolated HTTP close failure" if close_fails else "isolated config failure"):
        startup._prepare_host_runtime_after_queue_admission(
            platform_settings=settings,
            queue_admission=queue_admission,
            request=startup._HostRuntimePreparationRequest(tmp_path, None, None, "m3", __name__, None),
        )
    probe.assert_called_once_with(app, verifier)
    verifier_factory.assert_called_once()
    identity.close.assert_called_once()
    app.dispose.assert_called_once()
    verifier.dispose.assert_called_once()
    client.close.assert_called_once()
    assert queue_admission._closed
    side_effect.assert_not_called()


def test_custom_provider_cannot_bypass_human_admission_in_either_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为隔离目录与补丁；公开/私有入口都拒绝自定义 provider 绕过真人路径，且零资源；失配抛断言。"""
    environment = _environment()
    settings = config.load_platform_settings(environment)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    forbidden = MagicMock(side_effect=AssertionError("Unexpected provider or resource"))
    monkeypatch.setattr(startup, "_prepare_queue_admission", forbidden)
    monkeypatch.setattr(startup, "_prepare_production_platform_dependencies", forbidden)
    with pytest.raises(startup.PlatformCompositionError, match="HUMAN_SESSION_CUSTOM_PROVIDER_NOT_ADMITTED"):
        startup.prepare_host_runtime_dependencies(workspace_root=tmp_path, config_root=None, execution_options=None,
                                                  runtime_label="m3", log_module=__name__, platform_provider=MagicMock())
    with pytest.raises(startup.PlatformCompositionError, match="HUMAN_SESSION_CUSTOM_PROVIDER_NOT_ADMITTED"):
        startup._prepare_host_runtime_after_queue_admission(
            platform_settings=settings, queue_admission=startup._not_required_queue_admission(),
            request=startup._HostRuntimePreparationRequest(tmp_path, None, None, "m3", __name__, MagicMock()),
        )
    forbidden.assert_not_called()


def test_s3_read_admission_still_precedes_human_pg_and_pg_precedes_fins_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为目录与替身；保持 S3 只读先行，在真人 PG 准入失败时零 Fins 恢复/Host 副作用；失配抛断言。"""
    environment = {**_environment(), config.DAYU_PLATFORM_PROFILE_ENV: "production",
                   config.DAYU_PLATFORM_OBJECT_STORAGE_ENV: "unused", config.DAYU_PLATFORM_REDIS_ENV: "unused",
                   config.DAYU_PLATFORM_AUTH_KEY_ENV: "unused"}
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    settings = config.load_platform_settings(environment)
    queue_settings = config.load_platform_queue_settings(environment, settings.profile)
    s3 = MagicMock()
    sequence: list[str] = []

    def read_s3(environment: dict[str, str], settings: config.PlatformSettings) -> MagicMock:
        """参数为环境和设置；记录 S3 只读准入并返回替身，无存储副作用或预期异常。"""
        sequence.append("s3_read_admission")
        return s3

    def reject_pg(settings: config.PlatformSettings) -> startup._PlatformPreparation:
        """参数为原配置；记录实际数据库准入位点后失败，无正常返回。"""
        sequence.append("human_pg_admission")
        raise startup.PlatformCompositionError("isolated verifier denied")

    monkeypatch.setattr(startup, "_build_s3_store_from_settings", read_s3)
    monkeypatch.setattr(startup, "_prepare_production_platform_dependencies", reject_pg)
    forbidden = MagicMock(side_effect=AssertionError("Unexpected Fins/Host mutation"))
    for name in ("acquire_writer_lease", "build_fs_repository_set", "HostStore", "Host"):
        monkeypatch.setattr(startup, name, forbidden)
    queue = startup._PreparedQueueAdmission(config.PlatformQueueAdmissionKind.REDIS, queue_settings,
                                             MagicMock(), MagicMock(), MagicMock())
    with pytest.raises(startup.PlatformCompositionError, match="isolated verifier denied"):
        startup._prepare_host_runtime_after_queue_admission(
            platform_settings=settings, queue_admission=queue,
            request=startup._HostRuntimePreparationRequest(tmp_path, None, None, "m3", __name__, None),
        )
    assert sequence == ["s3_read_admission", "human_pg_admission"]
    assert queue._closed
    s3.close.assert_called_once()
    forbidden.assert_not_called()
