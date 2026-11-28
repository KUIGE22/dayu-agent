"""独立 relay 仓储的纯单元故障与配置边界，不连接数据库。"""

from dataclasses import replace
from typing import cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine

from dayu.investment.storage import host_send_projection as storage
from dayu.investment.storage._o20_consumed_send_intent_binding import ConsumedSendIntentHostCaptureV1
from tests.services.test_o20_f_candidate_loader import _candidate_fixture

pytestmark = pytest.mark.unit
_RELAY_DSN = "postgresql+psycopg://o20_host_relay:synthetic@localhost/isolated"


def _projection() -> tuple[storage.O20ProjectionKeyV1, ConsumedSendIntentHostCaptureV1]:
    """参数无；返回合成原父键和稳定投影；模板无效时传播原 codec 异常。"""
    parent, candidate, _ = _candidate_fixture()
    projected = candidate.stable_host_projection
    key = storage.O20ProjectionKeyV1(
        parent.tenant_id, parent.job_run_id, parent.invocation_id, parent.invocation_version, parent.intent_sha256,
    )
    host = ConsumedSendIntentHostCaptureV1(
        projected.writer_binding_sha256, projected.operation_receipt_ordinal, projected.operation_receipt_sha256,
        projected.request_sha256, projected.result_sha256, projected.writer_epoch, projected.post_root_sha256,
        projected.request_ordinal, projected.lifecycle_ordinal, projected.provider_request_fingerprint,
        projected.send_intent_receipt_bytes, projected.send_intent_receipt_sha256,
    )
    return key, host


def _relay_engine() -> tuple[Engine, MagicMock, MagicMock, MagicMock]:
    """参数无；返回无网络的引擎替身及两条不同连接；无预期异常。"""
    mocked = MagicMock()
    mocked.dialect.name = "postgresql"
    first, second = MagicMock(), MagicMock()
    for conn in (first, second):
        conn.__enter__.return_value = conn
    first.execute.return_value.scalar_one.return_value = "INSERTED"
    second.execute.return_value.scalar_one.return_value = "REPLAYED"
    mocked.connect.side_effect = [first, second]
    return cast(Engine, mocked), mocked, first, second


def test_relay_ack_unknown_replays_exact_input_on_new_connection() -> None:
    """参数无；验证 commit 未知只换连接重放原参数；失配抛断言。"""
    engine, mocked, first, second = _relay_engine()
    first.begin.return_value.commit.side_effect = OSError("synthetic ACK lost")
    key, host = _projection()
    repository = storage.PostgresO20HostProjectionRepository(engine)
    assert repository.record(key, host) is storage.HostProjectionDisposition.REPLAYED
    assert mocked.connect.call_count == 2
    assert first.execute.call_args_list == second.execute.call_args_list
    assert "record_host_send_projection_v1" in str(first.execute.call_args_list[-1].args[0])
    first.invalidate.assert_called_once()
    second.begin.return_value.commit.assert_called_once()
    repository.close()
    mocked.dispose.assert_called_once()


@pytest.mark.parametrize("fault", ["codec", "digest"])
def test_relay_rejects_invalid_leaf_via_domain_before_connect(fault: str) -> None:
    """参数为叶漂移类型；验证 domain codec 拒绝且零连接；失配抛断言。"""
    engine, mocked, _, _ = _relay_engine()
    key, host = _projection()
    wrong = (replace(host, send_intent_receipt_bytes=b"malformed receipt") if fault == "codec"
             else replace(host, send_intent_receipt_sha256="0" * 64))
    with pytest.raises(storage.O20HostProjectionError, match="^O20_HOST_PROJECTION_LEAF_INVALID$"):
        storage.PostgresO20HostProjectionRepository(engine).record(key, wrong)
    mocked.connect.assert_not_called()


@pytest.mark.parametrize("fault", ["execution", "result", "commit", "connect", "dialect"])
def test_relay_failures_are_closed_and_sanitized(fault: str) -> None:
    """参数为故障位置；验证写前失败不重试、重复未知不成功且错误脱敏；失配抛断言。"""
    engine, mocked, first, second = _relay_engine()
    key, host = _projection()
    if fault == "execution":
        first.execute.side_effect = OSError("untrusted private bytes")
    elif fault == "result":
        first.execute.return_value.scalar_one.return_value = "unexpected"
    elif fault == "commit":
        first.begin.return_value.commit.side_effect = OSError("lost first ACK")
        second.begin.return_value.commit.side_effect = OSError("lost second ACK")
    elif fault == "connect":
        mocked.connect.side_effect = OSError("private DSN")
    else:
        mocked.dialect.name = "sqlite"
    with pytest.raises(storage.O20HostProjectionError) as denied:
        storage.PostgresO20HostProjectionRepository(engine).record(key, host)
    assert "private" not in str(denied.value)
    assert mocked.connect.call_count == (2 if fault == "commit" else 0 if fault == "dialect" else 1)


@pytest.mark.parametrize("environment", [
    {}, {storage.DAYU_O20_HOST_RELAY_DSN_ENV: "invalid"},
    {storage.DAYU_O20_HOST_RELAY_DSN_ENV: "sqlite://"},
    {storage.DAYU_O20_HOST_RELAY_DSN_ENV: "postgresql+psycopg://dayu_platform_app@localhost/isolated"},
    {storage.DAYU_O20_HOST_RELAY_DSN_ENV: _RELAY_DSN, "DAYU_PLATFORM_POSTGRES_DSN": _RELAY_DSN},
])
def test_relay_configuration_rejects_missing_or_reused_identity(environment: dict[str, str]) -> None:
    """参数为不可信配置；返回无，缺失或职责复用必须拒绝；失配抛断言。"""
    with pytest.raises(storage.O20HostProjectionError, match="^O20_HOST_RELAY_CONFIGURATION_INVALID$"):
        storage.create_o20_host_projection_repository(environment)


def test_relay_factory_only_constructs_the_independent_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为 monkeypatch；验证工厂不连接且禁参数回显；失配抛断言。"""
    engine, mocked, _, _ = _relay_engine()
    factory = MagicMock(return_value=engine)
    monkeypatch.setattr(storage, "create_engine", factory)
    repository = storage.create_o20_host_projection_repository({storage.DAYU_O20_HOST_RELAY_DSN_ENV: _RELAY_DSN})
    assert factory.call_args.kwargs == {"hide_parameters": True}
    mocked.connect.assert_not_called()
    repository.close()


@pytest.mark.parametrize("version", [True, 0, 1 << 63])
def test_projection_key_rejects_invalid_version(version: int) -> None:
    """参数为非法版本；无返回，严格类型或边界绕过时抛断言。"""
    key, _ = _projection()
    with pytest.raises(storage.O20HostProjectionError, match="^O20_HOST_PROJECTION_KEY_INVALID$"):
        replace(key, invocation_version=version)
