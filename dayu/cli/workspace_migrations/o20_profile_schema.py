"""显式 O20 profile 的 init 插件；默认禁用，P-REAL 只信已签发身份文件。"""

from collections.abc import Mapping
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from dayu.investment.config import DAYU_PLATFORM_POSTGRES_DSN_ENV
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.o20_profile_schema import ensure_preal_o20_profile_schema

DAYU_O20_PROFILE_SCHEMA_ENV = "DAYU_O20_PROFILE_SCHEMA"
DAYU_O20_PREAL_IDENTITY_FILE_ENV = "DAYU_O20_PREAL_IDENTITY_FILE"
_DISABLED = "DISABLED"
_B1 = "B1"
_PREAL = "PREAL"
_IDENTITY_MAX_BYTES = 4096
_PG_DATABASE_NAME_MAX_BYTES = 63
_OID_LIMIT = 1 << 32
_SYSTEM_IDENTIFIER_LIMIT = 1 << 64


class O20ProfileConfigurationError(ValueError):
    """部署身份或 profile 配置不合法，不携带 DSN 或文件原文。"""


@dataclass(frozen=True, slots=True)
class PrealDatabaseIdentityV1:
    """owner 已签发的预期身份，不以运行时发现值替代。"""

    database_name: str
    system_identifier: int
    database_oid: int


def _stable_file_identity(info: os.stat_result) -> tuple[int, ...]:
    """读取文件的稳定身份，排除读取本身可能更新的访问时间。

    Args:
        info: 同一持有 FD 或原路径的原生 stat 结果。
    Returns:
        设备、inode、类型权限、链接数、属主、组、大小和纳秒修改时间、变更时间。
    Raises:
        无。
    """
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_uid,
        info.st_gid, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为 JSON 键值对；返回唯一键映射；重复键抛配置错误。"""
    result: dict[str, JsonValue] = {}
    for name, value in pairs:
        if name in result:
            raise O20ProfileConfigurationError("O20_PREAL_IDENTITY_INVALID")
        result[name] = value
    return result


def read_preal_database_identity(path: Path) -> PrealDatabaseIdentityV1:
    """从 owner 私有、无符号链接、稳定的有限 JSON 读取已签发身份。

    Args:
        path: DAYU_O20_PREAL_IDENTITY_FILE 给出的文件路径。
    Returns:
        精确三字段的预期身份；不负责伪造或签发 JSON。
    Raises:
        O20ProfileConfigurationError: 文件缺失、权限/身份漂移、重复键或字段不合法。
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1:
                raise ValueError
            if stat.S_IMODE(before.st_mode) & 0o077 or not 1 <= before.st_size <= _IDENTITY_MAX_BYTES:
                raise ValueError
            raw = os.read(fd, _IDENTITY_MAX_BYTES + 1)
            after = os.fstat(fd)
            if (_stable_file_identity(before) != _stable_file_identity(after)
                    or _stable_file_identity(after) != _stable_file_identity(os.stat(path, follow_symlinks=False))
                    or len(raw) != before.st_size):
                raise ValueError
        finally:
            os.close(fd)
        document: JsonValue = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(document, dict) or set(document) != {"database_name", "system_identifier", "database_oid"}:
            raise ValueError
        name, system, database = document["database_name"], document["system_identifier"], document["database_oid"]
        if (type(name) is not str or not name or name.strip() != name or "\0" in name
                or len(name.encode("utf-8")) > _PG_DATABASE_NAME_MAX_BYTES
                or type(system) is not int or not 0 < system < _SYSTEM_IDENTIFIER_LIMIT
                or type(database) is not int or not 0 < database < _OID_LIMIT):
            raise ValueError
        return PrealDatabaseIdentityV1(name, system, database)
    except (OSError, ValueError, UnicodeError):
        raise O20ProfileConfigurationError("O20_PREAL_IDENTITY_INVALID") from None


def migrate_o20_profile_schema(environment: Mapping[str, str] = os.environ) -> bool:
    """按显式 profile 幂等安装；禁用时不读身份文件、不创建引擎。

    Args:
        environment: 部署环境，默认读取进程配置名。
    Returns:
        P-REAL 已安装并验证时为 True；DISABLED 时为 False。
    Raises:
        O20ProfileConfigurationError: profile、B1 范围、已签发身份或 bootstrap 配置不合法。
        ShadowO20RecoveryInstallError: 实例、源 pin、实际目录或 ACL 失配。
        DBAPIError: 缺原前驱或 DDL 失败，根事务整体回滚。
    """
    profile = environment.get(DAYU_O20_PROFILE_SCHEMA_ENV, _DISABLED)
    if profile == _DISABLED:
        return False
    if profile == _B1:
        raise O20ProfileConfigurationError("O20_B1_ISOLATED_FIXTURE_ONLY")
    if profile != _PREAL:
        raise O20ProfileConfigurationError("O20_PROFILE_INVALID")
    try:
        identity = read_preal_database_identity(Path(environment[DAYU_O20_PREAL_IDENTITY_FILE_ENV]))
        url = make_url(environment[DAYU_PLATFORM_POSTGRES_DSN_ENV])
        if url.drivername != "postgresql+psycopg":
            raise ValueError
    except (KeyError, ValueError, ArgumentError):
        raise O20ProfileConfigurationError("O20_PREAL_CONFIGURATION_REQUIRED") from None
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            ensure_preal_o20_profile_schema(
                connection, expected_database=identity.database_name,
                expected_system_identifier=identity.system_identifier, expected_database_oid=identity.database_oid,
            )
    finally:
        engine.dispose()
    return True
