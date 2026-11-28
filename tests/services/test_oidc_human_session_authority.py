"""使用真实 RSA 签名与内存 HTTP 端点验证最小 OIDC，不访问网络或存储。"""

from base64 import urlsafe_b64encode
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, generate_private_key
import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
import pytest

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.human_session import HumanDecisionAction, HumanDecisionChallengeV1, human_decision_challenge_sha256_v1
from dayu.services import oidc_human_session_authority as oidc
from dayu.services.human_session_authority import HumanSessionAuthorityError
from tests.investment.test_human_session import _challenge

pytestmark = pytest.mark.unit
_ISSUER = "https://idp.example.test"
_AUDIENCE = "dayu-human-shadow"
_SUBJECT = "synthetic-case-sensitive-subject"


def _jwk(key: RSAPrivateKey, kid: str = "current") -> dict[str, JsonValue]:
    """参数为合成私钥和 kid；返回不含私钥的 JWK；密码库失败时传播异常。"""
    value: JsonValue = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    assert isinstance(value, dict)
    return {**value, "kid": kid, "alg": "RS256", "use": "sig", "key_ops": ["verify"]}


class _Provider:
    """两个固定内存端点；每次调用均计数，没有 HTTP 或 JWKS 缓存。"""

    def __init__(self, key: RSAPrivateKey) -> None:
        """参数为合成私钥；初始化公开 JWKS 与 active 状态，无返回或预期异常。"""
        self.jwks = json.dumps({"keys": [_jwk(key)]}).encode()
        self.status = b'{"active":true}'
        self.offline = False
        self.status_code = httpx.codes.OK
        self.requests: list[httpx.Request] = []

    def respond(self, request: httpx.Request) -> httpx.Response:
        """参数为内存请求；返回有界流或抛合成连接异常；无真实网络访问。"""
        self.requests.append(request)
        if self.offline:
            raise httpx.ConnectError("synthetic private transport detail", request=request)
        wire = self.jwks if request.url.path == "/jwks" else self.status
        assert request.url.host == "idp.example.test"
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(self.status_code, stream=httpx.ByteStream(wire))


@pytest.fixture(scope="module")
def private_key() -> RSAPrivateKey:
    """参数无；返回仅本测试进程使用的 2048-bit RSA 私钥；密码库失败时传播异常。"""
    return generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def scenario(private_key: RSAPrivateKey) -> Iterator[tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]]]:
    """参数为合成私钥；产出关闭时释放 client 的内存场景；配置非法时传播异常。"""
    now = datetime.now(UTC)
    challenge = replace(_challenge(), challenge_id=uuid4(), issued_at=now - timedelta(seconds=2),
                        expires_at=now + timedelta(seconds=240))
    issued = int(now.timestamp()) - 1
    claims: dict[str, JsonValue] = {
        "iss": _ISSUER, "aud": _AUDIENCE, "sub": _SUBJECT, "jti": "synthetic-assertion",
        "iat": issued, "nbf": issued, "exp": issued + 180, "auth_time": issued - 1,
        "nonce": human_decision_challenge_sha256_v1(challenge).hex(),
    }
    config = oidc.OidcHumanSessionConfigV1(UUID(int=17), _ISSUER, _AUDIENCE, f"{_ISSUER}/jwks", f"{_ISSUER}/assertion-status")
    provider = _Provider(private_key)
    with httpx.Client(transport=httpx.MockTransport(provider.respond)) as client:
        yield oidc.OidcHumanSessionAuthority(config, client), provider, challenge, claims


def _token(key: RSAPrivateKey, claims: dict[str, JsonValue], *, kid: str = "current") -> bytes:
    """参数为测试私钥、声明和 kid；返回真实 RS256 断言；签名失败时传播异常。"""
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid}).encode("ascii")


def _assert_denied(authority: oidc.OidcHumanSessionAuthority, token: bytes, challenge: HumanDecisionChallengeV1) -> None:
    """参数为 adapter、断言和挑战；断言稳定脱敏拒绝，无返回；未拒绝抛断言。"""
    with pytest.raises(HumanSessionAuthorityError, match="^HUMAN_SESSION_OIDC_DENIED$") as denied:
        authority.verify(token, challenge)
    assert _SUBJECT not in str(denied.value) and token.decode("ascii", errors="replace") not in str(denied.value)


def test_valid_signature_exact_challenge_fresh_status_and_stable_session(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
) -> None:
    """参数为真实签名与内存场景；验证精确挑战、无原 subject、无缓存和稳定会话键；失配抛断言。"""
    authority, provider, challenge, claims = scenario
    token = _token(private_key, claims)
    first, retried = authority.verify(token, challenge), authority.verify(token, challenge)
    assert first.challenge == challenge and first.session_id == retried.session_id
    assert first.evidence_reference == retried.evidence_reference
    assert first.subject_binding == oidc.oidc_subject_binding_v1(_ISSUER, _SUBJECT)
    assert _SUBJECT not in repr(first) and token.decode() not in repr(first)
    assert [(request.method, request.url.path) for request in provider.requests] == [
        ("GET", "/jwks"), ("POST", "/assertion-status"), ("GET", "/jwks"), ("POST", "/assertion-status"),
    ]
    assert token in provider.requests[1].content
    assert oidc.oidc_subject_binding_v1(_ISSUER, _SUBJECT.upper()) != first.subject_binding
    assert oidc.oidc_subject_binding_v1(_ISSUER + "/", _SUBJECT) != first.subject_binding


@pytest.mark.parametrize(("field", "value"), [
    ("iss", "https://other.example.test"), ("aud", "wrong-audience"), ("aud", [_AUDIENCE]), ("azp", "other-client"),
    ("sub", ""), ("sub", None), ("sub", "x" * 256), ("jti", ""), ("nonce", "0" * 64),
    ("auth_time", True), ("iat", "1700000000"), ("nbf", None), ("exp", 1 << 63),
])
def test_claim_type_identity_and_nonce_rejection(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    field: str, value: JsonValue,
) -> None:
    """参数为场景和单字段错型/错绑；验证拒绝且未发状态请求；失配抛断言。"""
    authority, provider, challenge, claims = scenario
    _assert_denied(authority, _token(private_key, {**claims, field: value}), challenge)
    assert all(request.url.path != "/assertion-status" for request in provider.requests)


@pytest.mark.parametrize("field", ["exp", "iat", "nbf", "auth_time", "stale-iat"])
def test_expired_future_and_stale_issuance(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    field: str,
) -> None:
    """参数为时间异常字段；验证过期、未来时间和过旧签发均拒绝；失配抛断言。"""
    authority, _, challenge, claims = scenario
    now = int(datetime.now(UTC).timestamp())
    if field == "stale-iat":
        claims.update(iat=now - 301, auth_time=now - 3600)
    else:
        claims[field] = now + (600 if field in {"iat", "nbf", "auth_time"} else -600)
    _assert_denied(authority, _token(private_key, claims), challenge)


@pytest.mark.parametrize("token_lifetime", [60, 3600])
def test_fresh_issuance_with_old_login_uses_token_or_challenge_expiry(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    token_lifetime: int,
) -> None:
    """参数为真实 claim 形状及有效期；返回无，断言旧登录可重验且截止取较早值；失配抛断言。"""
    authority, _, challenge, claims = scenario
    issued = int(datetime.now(UTC).timestamp()) - 1
    authenticated = issued - 3 * 3600
    expires = issued + token_lifetime
    claims.update(iat=issued, nbf=issued, exp=expires, auth_time=authenticated)
    verified = authority.verify(_token(private_key, claims), challenge)
    assert verified.authenticated_at == datetime.fromtimestamp(authenticated, UTC)
    assert verified.expires_at == min(datetime.fromtimestamp(expires, UTC), challenge.expires_at)


@pytest.mark.parametrize("field", ["action", "operation", "tenant", "challenge", "expired", "long-challenge"])
def test_assertion_replay_against_another_exact_challenge_is_denied(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    field: str,
) -> None:
    """参数为完整挑战的单项漂移；验证旧断言不能授权新动作，无返回；失配抛断言。"""
    authority, _, challenge, claims = scenario
    if field == "action":
        wrong = replace(challenge, action=HumanDecisionAction.DEFER)
    elif field == "operation":
        wrong = replace(challenge, target=replace(challenge.target, operation_id=uuid4()))
    elif field == "tenant":
        wrong = replace(challenge, target=replace(challenge.target, tenant_id=uuid4()))
    elif field == "expired":
        wrong = replace(challenge, issued_at=challenge.issued_at - timedelta(minutes=10),
                        expires_at=challenge.issued_at - timedelta(minutes=5))
        claims["nonce"] = human_decision_challenge_sha256_v1(wrong).hex()
    elif field == "long-challenge":
        wrong = replace(challenge, issued_at=challenge.issued_at - timedelta(minutes=5))
        claims["nonce"] = human_decision_challenge_sha256_v1(wrong).hex()
    else:
        wrong = replace(challenge, challenge_id=uuid4())
    _assert_denied(authority, _token(private_key, claims), wrong)


@pytest.mark.parametrize("header", [{"alg": "none"}, {"alg": "HS256"}, {"alg": "PS256"},
                                    {"alg": "RS256", "jku": "https://attacker.invalid/keys"},
                                    {"alg": "RS256", "crit": ["private"]}])
def test_algorithm_confusion_and_header_controlled_keys_never_fetch(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    header: dict[str, JsonValue],
) -> None:
    """参数为攻击头；验证算法白名单和端点不由 token 控制；未拒绝或联网抛断言。"""
    authority, provider, challenge, claims = scenario
    original = _token(private_key, claims).decode().split(".")
    original[0] = urlsafe_b64encode(json.dumps({"kid": "current", **header}).encode()).rstrip(b"=").decode()
    _assert_denied(authority, ".".join(original).encode(), challenge)
    assert provider.requests == []


@pytest.mark.parametrize("fault", ["offline", "revoked", "unknown", "redirect", "jwks-malformed", "jwks-oversize", "status-malformed", "status-identity"])
def test_provider_failures_have_no_cache_fallback(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    fault: str,
) -> None:
    """参数为已成功验证后的 provider 故障；验证不沿用旧 JWKS/状态；失配抛断言。"""
    authority, provider, challenge, claims = scenario
    token = _token(private_key, claims)
    authority.verify(token, challenge)
    if fault == "offline":
        provider.offline = True
    elif fault == "redirect":
        provider.status_code = httpx.codes.TEMPORARY_REDIRECT
    elif fault == "revoked":
        provider.status = b'{"active":false}'
    elif fault == "unknown":
        provider.status = b'{}'
    elif fault == "jwks-malformed":
        provider.jwks = b'{"keys":[],"keys":[]}'
    elif fault == "jwks-oversize":
        provider.jwks = b" " * (oidc._DOCUMENT_MAX_BYTES + 1)
    elif fault == "status-identity":
        provider.status = b'{"active":true,"sub":"other-subject"}'
    else:
        provider.status = b'{"active":true,"active":false}'
    _assert_denied(authority, token, challenge)


@pytest.mark.parametrize("fault", ["missing-kid", "duplicate-kid", "private-key", "wrong-use", "wrong-operations", "wrong-algorithm", "wrong-key", "weak-key"])
def test_jwks_key_conflicts_private_material_and_signature_rejected(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
    fault: str,
) -> None:
    """参数为 JWK 异常；验证唯一签名键、无私钥和真实签名；失配抛断言。"""
    authority, provider, challenge, claims = scenario
    key = _jwk(private_key)
    keys = [key]
    if fault == "missing-kid":
        key["kid"] = "other"
    elif fault == "duplicate-kid":
        keys.append(key)
    elif fault == "private-key":
        key["d"] = "private-material"
    elif fault == "wrong-use":
        key["use"] = "enc"
    elif fault == "wrong-operations":
        key["key_ops"] = ["sign"]
    elif fault == "wrong-algorithm":
        key["alg"] = "PS256"
    elif fault == "weak-key":
        keys = [_jwk(generate_private_key(public_exponent=65537, key_size=1024))]
    else:
        keys = [_jwk(generate_private_key(public_exponent=65537, key_size=2048))]
    provider.jwks = json.dumps({"keys": keys}).encode()
    _assert_denied(authority, _token(private_key, claims), challenge)
    assert not any(request.url.path == "/assertion-status" for request in provider.requests)


def test_key_rotation_is_observed_on_next_call(
    private_key: RSAPrivateKey,
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]],
) -> None:
    """参数为密钥和内存场景；验证轮换新键立即生效，移除旧键立即拒绝；失配抛断言。"""
    authority, provider, challenge, claims = scenario
    old = _token(private_key, claims)
    authority.verify(old, challenge)
    rotated = generate_private_key(public_exponent=65537, key_size=2048)
    provider.jwks = json.dumps({"keys": [_jwk(rotated, "rotated")]}).encode()
    assert authority.verify(_token(rotated, claims, kid="rotated"), challenge).challenge == challenge
    _assert_denied(authority, old, challenge)


@pytest.mark.parametrize("token", [b"", b"not-a-token", b"a.b.c", b"a.b.c.d", b"\xff", b"x" * 16_385])
def test_malformed_and_overlimit_assertions_reject_before_network(
    scenario: tuple[oidc.OidcHumanSessionAuthority, _Provider, HumanDecisionChallengeV1, dict[str, JsonValue]], token: bytes,
) -> None:
    """参数为损坏或超限断言；验证零端点调用、错误脱敏；失配抛断言。"""
    authority, provider, challenge, _ = scenario
    with pytest.raises(HumanSessionAuthorityError, match="^HUMAN_SESSION_OIDC_DENIED$"):
        authority.verify(token, challenge)
    assert provider.requests == []


@pytest.mark.parametrize("url", ["", "http://idp.example.test", "https://idp.example.test/#fragment",
                                "https://secret@idp.example.test", "https://idp.example.test/?q=secret",
                                "https://other.example.test/jwks"])
def test_configuration_missing_insecure_or_cross_origin_endpoints_denied(url: str) -> None:
    """参数为非法或跨源端点；验证缺配置不猜测 provider；失配抛断言。"""
    with pytest.raises(HumanSessionAuthorityError, match="^HUMAN_SESSION_OIDC_CONFIGURATION_INVALID$"):
        oidc.OidcHumanSessionConfigV1(UUID(int=17), _ISSUER, _AUDIENCE, url, f"{_ISSUER}/assertion-status")


def test_subject_tuple_encoding_is_unambiguous() -> None:
    """参数无；验证 issuer/sub 不依赖拼接分隔符，返回无；碰撞或空主体未拒绝抛断言。"""
    assert oidc.oidc_subject_binding_v1(_ISSUER + "/a", "b/c") != oidc.oidc_subject_binding_v1(_ISSUER + "/a/b", "c")
    with pytest.raises(HumanSessionAuthorityError, match="^HUMAN_SESSION_OIDC_DENIED$"):
        oidc.oidc_subject_binding_v1(_ISSUER, "")
