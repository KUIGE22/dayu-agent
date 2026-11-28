"""M3/O20 init 配置与已签发身份文件的纯单元测试，无数据库连接。"""

import json
import os
from pathlib import Path
from unittest.mock import MagicMock

from alembic.script import ScriptDirectory
from alembic import command
import pytest

from dayu.cli.workspace_migrations import human_sessions as human
from dayu.cli.workspace_migrations import o20_profile_schema as profile
from dayu.investment.storage.db import PlatformMigrationAdmissionError

pytestmark = pytest.mark.unit
_BOOTSTRAP = "postgresql+psycopg://owner:synthetic@localhost/isolated"
_VERIFIER = "postgresql+psycopg://dayu_human_session_verifier:separate@localhost/isolated"


def test_disabled_profiles_have_zero_file_or_engine_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为补丁；验证缺配置只返回禁用且不读文件/构造引擎；失配抛断言。"""
    factory = MagicMock(side_effect=AssertionError("unexpected engine"))
    monkeypatch.setattr(profile, "create_engine", factory)
    monkeypatch.setattr(human, "create_engine", factory)
    assert profile.migrate_o20_profile_schema({}) is False
    assert human.migrate_human_sessions({}) is False
    factory.assert_not_called()


@pytest.mark.parametrize("value", ["B1", "preal", "", "UNKNOWN"])
def test_invalid_or_nonproduction_profile_is_closed(value: str) -> None:
    """参数为 profile；无返回，生产 init 不接受 B1 或未知取值；失配抛断言。"""
    with pytest.raises(profile.O20ProfileConfigurationError):
        profile.migrate_o20_profile_schema({profile.DAYU_O20_PROFILE_SCHEMA_ENV: value})


def test_signed_identity_exact_fields_duplicates_permissions_and_links(tmp_path: Path) -> None:
    """参数为隔离目录；验证三字段、重复键、类型、权限与链接；失配抛断言。"""
    path = tmp_path / "issued.json"
    document = {"database_name": "isolated", "system_identifier": 123456, "database_oid": 16384}
    path.write_text(json.dumps(document))
    path.chmod(0o600)
    assert profile.read_preal_database_identity(path) == profile.PrealDatabaseIdentityV1("isolated", 123456, 16384)
    for bad in (
        {**document, "system_identifier": True}, {**document, "database_oid": 1 << 32},
        {**document, "database_name": " isolated"}, {**document, "unissued": "unknown"},
    ):
        path.write_text(json.dumps(bad))
        with pytest.raises(profile.O20ProfileConfigurationError, match="^O20_PREAL_IDENTITY_INVALID$"):
            profile.read_preal_database_identity(path)
    path.write_text('{"database_name":"a","database_name":"b","system_identifier":1,"database_oid":2}')
    with pytest.raises(profile.O20ProfileConfigurationError):
        profile.read_preal_database_identity(path)
    path.write_text(json.dumps(document))
    path.chmod(0o644)
    with pytest.raises(profile.O20ProfileConfigurationError):
        profile.read_preal_database_identity(path)
    path.chmod(0o600)
    symbolic = tmp_path / "symbolic.json"
    symbolic.symlink_to(path)
    with pytest.raises(profile.O20ProfileConfigurationError):
        profile.read_preal_database_identity(symbolic)
    linked = tmp_path / "linked.json"
    os.link(path, linked)
    with pytest.raises(profile.O20ProfileConfigurationError):
        profile.read_preal_database_identity(path)


@pytest.mark.parametrize("environment", [
    {human.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: ""},
    {human.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: _VERIFIER},
    {human.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: _BOOTSTRAP, "DAYU_PLATFORM_POSTGRES_DSN": _BOOTSTRAP},
    {human.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: _VERIFIER.replace("isolated", "elsewhere"), "DAYU_PLATFORM_POSTGRES_DSN": _BOOTSTRAP},
    {human.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: _VERIFIER, "DAYU_PLATFORM_POSTGRES_DSN": _BOOTSTRAP,
     "DAYU_O20_HOST_RELAY_DSN": _VERIFIER},
])
def test_verifier_configuration_never_reuses_roles_or_guesses_target(environment: dict[str, str]) -> None:
    """参数为非法部署配置；无返回，缺失、跨库或职责复用拒绝；失配抛断言。"""
    with pytest.raises(PlatformMigrationAdmissionError, match="^M3_INDEPENDENT_VERIFIER_CONFIGURATION_REQUIRED$"):
        human.migrate_human_sessions(environment)


def test_m3_uses_independent_graph_without_platform_history_changes() -> None:
    """参数无；验证 M3 独立根图与原八文件分离，不伪造平台版本；漂移抛断言。"""
    script = ScriptDirectory.from_config(human.m3_alembic_config())
    assert script.get_current_head() == "0009_human_sessions"
    revisions = tuple(script.walk_revisions())
    assert len(revisions) == 1 and revisions[0].down_revision is None


def test_m3_offline_mode_cannot_bypass_live_authority() -> None:
    """参数无；离线 SQL 输出不得代替活库 authority 校验，不返回迁移成功；未拒绝抛断言。"""
    with pytest.raises(PlatformMigrationAdmissionError, match="^M3_MIGRATION_ROOT_TRANSACTION_REQUIRED$"):
        command.upgrade(human.m3_alembic_config(), "head", sql=True)


def test_m3_plugin_disposes_engine_and_propagates_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为补丁；验证插件用同根连接、关闭引擎并传播失败；失配抛断言。"""
    mocked, conn = MagicMock(), MagicMock()
    mocked.begin.return_value.__enter__.return_value = conn
    factory = MagicMock(return_value=mocked)
    upgrade = MagicMock()
    monkeypatch.setattr(human, "create_engine", factory)
    monkeypatch.setattr(human, "upgrade_human_session_schema", upgrade)
    environment = {human.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: _VERIFIER, "DAYU_PLATFORM_POSTGRES_DSN": _BOOTSTRAP}
    assert human.migrate_human_sessions(environment) is True
    upgrade.assert_called_once_with(conn)
    assert factory.call_args.kwargs == {"hide_parameters": True}
    mocked.dispose.assert_called_once()
    upgrade.side_effect = RuntimeError("synthetic migration failure")
    with pytest.raises(RuntimeError, match="synthetic migration failure"):
        human.migrate_human_sessions(environment)
    assert mocked.dispose.call_count == 2


def test_preal_plugin_uses_only_issued_identity_and_root_transaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为私有目录与补丁；验证预期身份透传、根事务及失败关闭引擎；失配抛断言。"""
    path = tmp_path / "issued.json"
    path.write_text(json.dumps({"database_name": "isolated", "system_identifier": 123456, "database_oid": 16384}))
    path.chmod(0o600)
    mocked, conn = MagicMock(), MagicMock()
    mocked.begin.return_value.__enter__.return_value = conn
    factory, ensure = MagicMock(return_value=mocked), MagicMock()
    monkeypatch.setattr(profile, "create_engine", factory)
    monkeypatch.setattr(profile, "ensure_preal_o20_profile_schema", ensure)
    environment = {profile.DAYU_O20_PROFILE_SCHEMA_ENV: "PREAL", profile.DAYU_O20_PREAL_IDENTITY_FILE_ENV: str(path),
                   "DAYU_PLATFORM_POSTGRES_DSN": _BOOTSTRAP}
    assert profile.migrate_o20_profile_schema(environment) is True
    ensure.assert_called_once_with(conn, expected_database="isolated", expected_system_identifier=123456,
                                   expected_database_oid=16384)
    assert factory.call_args.kwargs == {"hide_parameters": True}
    ensure.side_effect = RuntimeError("synthetic admission refused")
    with pytest.raises(RuntimeError, match="synthetic admission refused"):
        profile.migrate_o20_profile_schema(environment)
    assert mocked.dispose.call_count == 2


@pytest.mark.parametrize("environment", [
    {profile.DAYU_O20_PROFILE_SCHEMA_ENV: "PREAL"},
    {profile.DAYU_O20_PROFILE_SCHEMA_ENV: "PREAL", profile.DAYU_O20_PREAL_IDENTITY_FILE_ENV: "missing-file"},
])
def test_preal_missing_identity_fails_before_engine(environment: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为缺失身份配置和补丁；验证不发现数据库身份、不创建引擎；失配抛断言。"""
    factory = MagicMock(side_effect=AssertionError("unexpected engine"))
    monkeypatch.setattr(profile, "create_engine", factory)
    with pytest.raises(profile.O20ProfileConfigurationError):
        profile.migrate_o20_profile_schema(environment)
    factory.assert_not_called()


@pytest.mark.parametrize("field", ["atime", "mtime", "ctime", "inode"])
def test_identity_read_distinguishes_access_time_from_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str,
) -> None:
    """参数为私有目录和合成变化字段，访问时间可变，稳定身份变化必须拒绝。"""
    path = tmp_path / "identity.json"
    path.write_text(json.dumps({"database_name": "isolated", "system_identifier": 123456, "database_oid": 16384}))
    path.chmod(0o600)
    target = path.stat()
    original_fstat = os.fstat
    samples = 0

    def changed_fstat(fd: int) -> os.stat_result:
        """参数是待观察 FD，返回仅变更指定合成字段的 stat，原系统错误透传。"""
        nonlocal samples
        info = original_fstat(fd)
        if (info.st_dev, info.st_ino) != (target.st_dev, target.st_ino):
            return info
        samples += 1
        if samples == 1:
            return info
        values = list(info)
        extra = {
            "st_atime_ns": info.st_atime_ns,
            "st_mtime_ns": info.st_mtime_ns,
            "st_ctime_ns": info.st_ctime_ns,
        }
        if field == "inode":
            values[1] += 1
        else:
            position = {"atime": 7, "mtime": 8, "ctime": 9}[field]
            values[position] += 1
            extra["st_" + field + "_ns"] += 1_000_000_000
        return os.stat_result(values, extra)

    monkeypatch.setattr(os, "fstat", changed_fstat)
    if field == "atime":
        assert profile.read_preal_database_identity(path) == profile.PrealDatabaseIdentityV1("isolated", 123456, 16384)
    else:
        with pytest.raises(profile.O20ProfileConfigurationError, match="^O20_PREAL_IDENTITY_INVALID$"):
            profile.read_preal_database_identity(path)
