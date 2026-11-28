"""解析由预置 owner 摘要认证的显式扩展清单；不发现、不收养实库对象。"""

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
import re

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError

_FORMAT = "DAYU_F0_EXPLICIT_EXTENSION_V1"
_OWNER_ISSUER = "owner"
_B_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_I_DRIFT = "F0_INSTALLED_CATALOG_CONFLICT"
_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_BUILTIN_MULTIWORD_TYPES = (
    "bit varying", "character varying", "double precision", "time with time zone", "time without time zone",
    "timestamp with time zone", "timestamp without time zone",
)
_IDENTITY_ARGUMENT_TYPE = re.compile(
    r"(?:(?:[a-z_][a-z0-9_]*\.)?[a-z_][a-z0-9_]*|(?:pg_catalog\.)?(?:"
    + "|".join(re.escape(name) for name in _BUILTIN_MULTIWORD_TYPES) + r"))(?:\[\])*"
)
_ROOT_FIELDS = frozenset(("format", "extension_id", "issuer", "objects"))
_OBJECT_FIELDS = frozenset((
    "kind", "schema_name", "name", "signature", "owner", "ddl_sha256", "acl_sha256", "prosrc_sha256",
))


class F0ExtensionObjectKind(str, Enum):
    """可声明的对象类别；索引、策略和触发器由其表的完整 DDL 覆盖。"""

    SCHEMA = "schema"
    TABLE = "table"
    FUNCTION = "function"


class F0ExtensionPhase(str, Enum):
    """使用原有稳定错误码的两个目录核验阶段。"""

    BASELINE = "B"
    INSTALLED = "I"


@dataclass(frozen=True, slots=True)
class F0ExtensionObject:
    """精确对象键、属主和规范目录摘要；不携带可执行 SQL 或本机 OID。"""

    kind: F0ExtensionObjectKind
    schema_name: str
    name: str
    signature: str
    owner: str
    ddl_sha256: str
    acl_sha256: str
    prosrc_sha256: str | None

    def key(self) -> tuple[str, str, str, str]:
        """取得包含函数完整身份签名的精确排序键。

        Args:
            无。
        Returns:
            类别、schema、名称和函数身份签名；非函数签名为空。
        Raises:
            无。
        """
        return self.kind.value, self.schema_name, self.name, self.signature


@dataclass(frozen=True, slots=True)
class F0ExtensionManifest:
    """通过独立预置摘要核验的不可变声明；摘要不是实库反向采集结果。"""

    extension_id: str
    source_sha256: str
    objects: tuple[F0ExtensionObject, ...]


def _record(value: JsonValue, fields: frozenset[str]) -> dict[str, JsonValue]:
    """读取字段完全闭合的 JSON 对象。

    Args:
        value: 原 JSON 值。
        fields: 必须恰好出现的字段集合。
    Returns:
        已验证结构的 JSON 对象。
    Raises:
        ValueError: 不是对象，或缺少、增加字段。
    """
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError
    return value


def _text(value: JsonValue, pattern: re.Pattern[str] | None = None) -> str:
    """核验不做隐式转换的文本字段。

    Args:
        value: 原 JSON 标量。
        pattern: 可选的完整文本模式；未指定时只检查精确字符串类型。
    Returns:
        原文本，不 strip、不转换大小写。
    Raises:
        ValueError: 类型不符或不匹配完整模式。
    """
    if not isinstance(value, str) or (pattern is not None and pattern.fullmatch(value) is None):
        raise ValueError
    return value


def _declaration(value: JsonValue) -> F0ExtensionObject:
    """读取一个无歧义的 schema、表或完整签名函数声明。

    Args:
        value: 清单的单个对象记录。
    Returns:
        严格类型、不可变的精确声明。
    Raises:
        ValueError: 类别、字段、签名或摘要无效。
    """
    row = _record(value, _OBJECT_FIELDS)
    kind = F0ExtensionObjectKind(_text(row["kind"]))
    schema_name = _text(row["schema_name"], _IDENTIFIER)
    name = _text(row["name"], _IDENTIFIER)
    signature = _text(row["signature"])
    body = row["prosrc_sha256"]
    if kind is F0ExtensionObjectKind.FUNCTION:
        body = _text(body, _SHA256)
        prefix = f"{schema_name}.{name}("
        if not signature.startswith(prefix) or not signature.endswith(")"):
            raise ValueError
        arguments = signature[len(prefix):-1]
        if arguments and any(_IDENTITY_ARGUMENT_TYPE.fullmatch(argument) is None for argument in arguments.split(", ")):
            raise ValueError
    elif signature != "" or body is not None:
        raise ValueError
    if kind is F0ExtensionObjectKind.SCHEMA and name != schema_name:
        raise ValueError
    return F0ExtensionObject(
        kind, schema_name, name, signature, _text(row["owner"], _IDENTIFIER),
        _text(row["ddl_sha256"], _SHA256), _text(row["acl_sha256"], _SHA256), body,
    )


def read_f0_extension_manifest(raw: bytes, *, owner_issued_sha256: str) -> F0ExtensionManifest:
    """只解析与独立预置 owner 摘要及规范编码均相符的清单。

    Args:
        raw: 发行资产的原始字节；不接受数据库反向生成后自我背书的值。
        owner_issued_sha256: 由可信发行入口预置的原件摘要，不得从 raw 内提取或从实库重算。
    Returns:
        经摘要、完整字段和精确排序核验的不可变声明。
    Raises:
        PlatformMigrationAdmissionError: 摘要、编码、字段、排序或对象身份不符；沿用 B 态错误码。
    """
    try:
        if _SHA256.fullmatch(owner_issued_sha256) is None or sha256(raw).hexdigest() != owner_issued_sha256:
            raise ValueError
        value: JsonValue = json.loads(raw)
        if canonical_json_bytes(value) != raw:
            raise ValueError
        row = _record(value, _ROOT_FIELDS)
        if row["format"] != _FORMAT or row["issuer"] != _OWNER_ISSUER:
            raise ValueError
        extension_id = _text(row["extension_id"], _IDENTIFIER)
        members = row["objects"]
        if not isinstance(members, list):
            raise ValueError
        objects = tuple(_declaration(member) for member in members)
        keys = tuple(member.key() for member in objects)
        if keys != tuple(sorted(set(keys))):
            raise ValueError
        return F0ExtensionManifest(extension_id, owner_issued_sha256, objects)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise PlatformMigrationAdmissionError(_B_DRIFT) from None


def assert_f0_extension_catalog(
    manifest: F0ExtensionManifest, observed: tuple[F0ExtensionObject, ...], *, phase: F0ExtensionPhase,
) -> None:
    """核对声明的精确对象全集，而不是只寻找同名对象或验证子集。

    Args:
        manifest: 从独立发行摘要取得的声明。
        observed: 实库规范化采集的完整扩展目录；不得遗漏属主、ACL、签名或正文摘要。
        phase: 原 B 或 I 态，用于保持原有拒绝错误码。
    Returns:
        无；多项、少项、重项、同名替身或任何属性漂移一律失败。
    Raises:
        PlatformMigrationAdmissionError: 实库与全部声明不相等，使用原阶段的稳定错误码。
    """
    ordered = tuple(sorted(observed, key=F0ExtensionObject.key))
    if ordered != manifest.objects:
        code = _B_DRIFT if phase is F0ExtensionPhase.BASELINE else _I_DRIFT
        raise PlatformMigrationAdmissionError(code)
