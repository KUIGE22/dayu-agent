"""单 issuer 的最小 RS256/JWKS 验证器，不做发现、缓存、存储或认证 UI。

部署方必须明确提供支持当前断言类型的状态端点；不假设普通 OAuth
introspection 支持 OIDC ID token。缺端点或当前状态不可得时拒绝。
"""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest
import json
from re import fullmatch
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
import httpx
import jwt

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.human_session import (
    HumanDecisionChallengeV1, VerifiedHumanSessionV1, human_decision_challenge_sha256_v1,
)
from dayu.services.human_session_authority import HumanSessionAuthorityError

_ALGORITHM = "RS256"
_POLICY_VERSION = 1
_ASSERTION_MAX_BYTES = 16_384
_DOCUMENT_MAX_BYTES = 65_536
_HTTP_CHUNK_BYTES = 4096
_HTTP_TIMEOUT_SECONDS = 5
_HTTPS_DEFAULT_PORT = 443
_BASE64_QUANTUM = 4
_MAX_AGE_SECONDS = 300
_SUBJECT_MAX_BYTES = 255
_IDENTIFIER_MAX_BYTES = 256
_URL_MAX_BYTES = 2048
_JWKS_MAX_KEYS = 16
_RSA_MIN_BITS = 2048
_RSA_MAX_BITS = 8192
_MAX_UTC_UNIX_SECONDS = 253_402_300_799
_DENIED = "HUMAN_SESSION_OIDC_DENIED"
_CONFIGURATION = "HUMAN_SESSION_OIDC_CONFIGURATION_INVALID"
_REQUIRED_CLAIMS = ("iss", "aud", "sub", "iat", "nbf", "exp", "auth_time", "nonce", "jti")
_JWK_FIELDS = frozenset(("kty", "kid", "alg", "use", "key_ops", "n", "e"))
_COMPACT_TOKEN = r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
_SUBJECT_DOMAIN = b"DAYU_OIDC_SUBJECT_BINDING_V1\0"


def _origin(url: str) -> tuple[str, int]:
    """参数为固定配置 URL；返回 HTTPS 主机和端口；不合法时抛 ValueError。"""
    if type(url) is not str or not url or len(url.encode()) > _URL_MAX_BYTES or any(ord(char) <= 32 for char in url):
        raise ValueError
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment):
        raise ValueError
    return parsed.hostname, parsed.port or _HTTPS_DEFAULT_PORT


@dataclass(frozen=True, slots=True)
class OidcHumanSessionConfigV1:
    """单个已批准 authority 的固定公开配置，不保存客户端 secret。"""

    authority_id: UUID
    issuer: str
    audience: str
    jwks_url: str
    assertion_status_url: str

    def __post_init__(self) -> None:
        """参数为本配置字段；验证同源 HTTPS 和唯一 authority；失配抛脱敏配置错误。"""
        try:
            if type(self.authority_id) is not UUID or self.authority_id.int == 0:
                raise ValueError
            if type(self.audience) is not str or not self.audience or len(self.audience.encode()) > _IDENTIFIER_MAX_BYTES:
                raise ValueError
            if not (_origin(self.issuer) == _origin(self.jwks_url) == _origin(self.assertion_status_url)):
                raise ValueError
        except (ValueError, UnicodeError):
            raise HumanSessionAuthorityError(_CONFIGURATION) from None


def oidc_subject_binding_v1(issuer: str, subject: str) -> bytes:
    """无歧义绑定 issuer 与原 sub，仅返回固定摘要供 owner provisioning 使用。

    Args:
        issuer: 精确 HTTPS issuer，不归一化或去除尾斜线。
        subject: provider 原 sub，不裁剪或改变大小写。
    Returns:
        带域分隔的二元 JSON UTF-8 的 SHA-256，不包含原 subject。
    Raises:
        HumanSessionAuthorityError: issuer 或 subject 不合法。
    """
    try:
        _origin(issuer)
        if type(subject) is not str or not 1 <= len(subject.encode()) <= _SUBJECT_MAX_BYTES:
            raise ValueError
        encoded = json.dumps([issuer, subject], ensure_ascii=False, separators=(",", ":")).encode()
        return sha256(_SUBJECT_DOMAIN + encoded).digest()
    except (ValueError, UnicodeError):
        raise HumanSessionAuthorityError(_DENIED) from None


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为解析器键值对；返回无重复映射；重复键抛 ValueError。"""
    result: dict[str, JsonValue] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError
        result[name] = value
    return result


def _reject_constant(value: str) -> None:
    """参数为 JSON 非有限常量；永不正常返回，抛 ValueError。"""
    raise ValueError


def _document(raw: bytes) -> dict[str, JsonValue]:
    """参数为有界原 JSON；返回唯一键对象；错型、非法 UTF-8 或 JSON 时抛 ValueError。"""
    value: JsonValue = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    if not isinstance(value, dict):
        raise ValueError
    return value


def _segment(encoded: str) -> dict[str, JsonValue]:
    """参数为无 padding base64url 段；返回其 JSON；非规范编码抛 ValueError。"""
    raw = urlsafe_b64decode(encoded + "=" * (-len(encoded) % _BASE64_QUANTUM))
    if urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != encoded:
        raise ValueError
    return _document(raw)


def _public_key(document: dict[str, JsonValue], kid: str) -> RSAPublicKey:
    """参数为当前 JWKS 与签名 kid；返回唯一有界 RSA 公钥；歧义或私钥字段抛 ValueError。"""
    keys = document.get("keys")
    if not isinstance(keys, list) or not 1 <= len(keys) <= _JWKS_MAX_KEYS:
        raise ValueError
    seen: set[str] = set()
    selected: dict[str, JsonValue] | None = None
    for candidate in keys:
        if not isinstance(candidate, dict):
            raise ValueError
        name = candidate.get("kid")
        if type(name) is not str or not 1 <= len(name.encode()) <= _IDENTIFIER_MAX_BYTES or name in seen:
            raise ValueError
        seen.add(name)
        if name == kid:
            selected = candidate
    if (selected is None or set(selected) - _JWK_FIELDS or selected.get("kty") != "RSA"
            or selected.get("alg", _ALGORITHM) != _ALGORITHM or selected.get("use", "sig") != "sig"
            or selected.get("key_ops", ["verify"]) != ["verify"]):
        raise ValueError
    key = jwt.PyJWK.from_json(json.dumps(selected), algorithm=_ALGORITHM).key
    if not isinstance(key, RSAPublicKey) or not _RSA_MIN_BITS <= key.key_size <= _RSA_MAX_BITS:
        raise ValueError
    return key


def _times(claims: dict[str, JsonValue], challenge: HumanDecisionChallengeV1) -> tuple[datetime, datetime]:
    """参数为签名声明和精确挑战；返回认证及截止 UTC 时刻；年龄、时效或错型抛 ValueError。"""
    times: list[int] = []
    for name in ("auth_time", "iat", "nbf", "exp"):
        value = claims.get(name)
        if type(value) is not int or not 0 <= value <= _MAX_UTC_UNIX_SECONDS:
            raise ValueError
        times.append(value)
    authenticated, issued, not_before, expires = times
    now = datetime.now(UTC)
    if (not authenticated <= issued <= now.timestamp() < expires or not_before > now.timestamp()
            or not_before >= expires or now.timestamp() - issued > _MAX_AGE_SECONDS
            or not challenge.issued_at <= now < challenge.expires_at
            or (challenge.expires_at - challenge.issued_at).total_seconds() > _MAX_AGE_SECONDS):
        raise ValueError
    return (datetime.fromtimestamp(authenticated, UTC),
            min(datetime.fromtimestamp(expires, UTC), challenge.expires_at))


def _fetch_document(client: httpx.Client, url: str, *, assertion: str | None = None) -> dict[str, JsonValue]:
    """从固定端点新取有界 JSON，不跟随重定向或使用应用侧缓存。

    Args:
        client: 由可信装配提供 TLS 与端点认证的专用 HTTP client。
        url: 已验证的固定同源 HTTPS 端点，不从 JWT 头读取。
        assertion: 状态查询的原断言；JWKS 请求不发送断言。
    Returns:
        当前响应的唯一键对象。
    Raises:
        ValueError: 状态、压缩、大小或 JSON 不合法。
        httpx.HTTPError: TLS、连接或超时失败。
    """
    method = "GET" if assertion is None else "POST"
    with client.stream(method, url, data=None if assertion is None else {"token": assertion},
                       headers={"Accept": "application/json", "Accept-Encoding": "identity", "Cache-Control": "no-cache, no-store"},
                       timeout=_HTTP_TIMEOUT_SECONDS, follow_redirects=False) as response:
        if response.status_code != httpx.codes.OK or response.headers.get("content-encoding", "identity") != "identity":
            raise ValueError
        wire = bytearray()
        for chunk in response.iter_raw(chunk_size=_HTTP_CHUNK_BYTES):
            wire.extend(chunk)
            if len(wire) > _DOCUMENT_MAX_BYTES:
                raise ValueError
        return _document(bytes(wire))


class OidcHumanSessionAuthority:
    """固定 RS256 的单 provider adapter；无数据库依赖，无 synthetic/bearer 兜底。"""

    def __init__(self, config: OidcHumanSessionConfigV1, client: httpx.Client) -> None:
        """参数为已批准公开配置和专用 TLS client；绑定依赖无返回；配置非法抛 authority 错误。"""
        config.__post_init__()
        self._config = config
        self._client = client

    def verify(self, assertion: bytes, challenge: HumanDecisionChallengeV1) -> VerifiedHumanSessionV1:
        """验证签名、完整挑战与新鲜撤销状态，不保存或回显原 assertion。

        Args:
            assertion: 本次 provider 签发的有界 compact JWT。
            challenge: 当前动作的完整目标、nonce 和时间闭包。
        Returns:
            仅含 subject 摘要和证据摘要的已验证事实；同断言会话键稳定。
        Raises:
            HumanSessionAuthorityError: 任一配置、来源、签名、时间、状态或挑战校验失败。
        """
        try:
            challenge.__post_init__()
            if type(assertion) is not bytes or not 1 <= len(assertion) <= _ASSERTION_MAX_BYTES:
                raise ValueError
            token = assertion.decode("ascii")
            if fullmatch(_COMPACT_TOKEN, token) is None:
                raise ValueError
            header_wire, claims_wire, _ = token.split(".")
            header, claims = _segment(header_wire), _segment(claims_wire)
            kid = header.get("kid")
            if (set(header) - {"alg", "kid", "typ"} or header.get("alg") != _ALGORITHM
                    or header.get("typ", "JWT") != "JWT" or type(kid) is not str
                    or not 1 <= len(kid.encode()) <= _IDENTIFIER_MAX_BYTES):
                raise ValueError
            nonce, subject, identifier = claims.get("nonce"), claims.get("sub"), claims.get("jti")
            if (claims.get("iss") != self._config.issuer or claims.get("aud") != self._config.audience
                    or claims.get("azp", self._config.audience) != self._config.audience
                    or type(subject) is not str or type(identifier) is not str
                    or not 1 <= len(identifier.encode()) <= _IDENTIFIER_MAX_BYTES or type(nonce) is not str
                    or not compare_digest(nonce, human_decision_challenge_sha256_v1(challenge).hex())):
                raise ValueError
            binding = oidc_subject_binding_v1(self._config.issuer, subject)
            _times(claims, challenge)
            key = _public_key(_fetch_document(self._client, self._config.jwks_url), kid)
            jwt.decode(assertion, key, algorithms=[_ALGORITHM], issuer=self._config.issuer, audience=self._config.audience,
                       options={"require": list(_REQUIRED_CLAIMS), "strict_aud": True, "enforce_minimum_key_length": True})
            status = _fetch_document(self._client, self._config.assertion_status_url, assertion=token)
            if (status.get("active") is not True
                    or any(name in status and status[name] != claims[name] for name in ("iss", "aud", "sub"))):
                raise ValueError
            authenticated, expires = _times(claims, challenge)
            evidence = sha256(assertion).digest()
            return VerifiedHumanSessionV1(self._config.authority_id, _POLICY_VERSION, binding,
                                          uuid5(self._config.authority_id, evidence.hex()), authenticated,
                                          datetime.now(UTC), expires, evidence, challenge)
        except (ValueError, TypeError, UnicodeError, RecursionError, jwt.PyJWTError, httpx.HTTPError, httpx.StreamError):
            raise HumanSessionAuthorityError(_DENIED) from None
