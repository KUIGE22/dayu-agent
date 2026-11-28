"""隔离 HTTPS 测试 IdP：真实 TLS/RSA 与当前撤销状态，不构造 VerifiedHumanSession。"""

from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from secrets import token_urlsafe
import ssl
from threading import Thread
from urllib.parse import parse_qs
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, generate_private_key
from cryptography.x509.oid import NameOID
import jwt
from jwt.algorithms import RSAAlgorithm

from dayu.investment import config
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.human_session import HumanDecisionChallengeV1, human_decision_challenge_sha256_v1


class TestOidcProvider:
    """拥有当前 issuer、签名键和已签发断言状态；没有数据库或应用 bearer。"""

    def __init__(self, key: RSAPrivateKey) -> None:
        """参数为本进程合成 RSA 私钥；初始化 test IdP 状态，无返回或预期异常。"""
        self.key = key
        self.authority = uuid4()
        self.issuer = ""
        self.audience = "dayu-isolated-m3-e2e"
        self.client_id = token_urlsafe(16)
        self.client_secret = token_urlsafe(32)
        self.active: dict[bytes, bool] = {}
        self.requests: list[tuple[str, str]] = []

    def sign(self, challenge: HumanDecisionChallengeV1, subject: str) -> bytes:
        """参数为完整原挑战和主体；签发真实 RS256 token 并登记当前状态；签名失败传播异常。"""
        now = int(datetime.now(UTC).timestamp())
        token = jwt.encode({
            "iss": self.issuer, "aud": self.audience, "sub": subject, "jti": str(uuid4()),
            "iat": now, "nbf": now, "exp": now + 3600, "auth_time": now - 3 * 3600,
            "nonce": human_decision_challenge_sha256_v1(challenge).hex(),
        }, self.key, algorithm="RS256", headers={"kid": "m3-e2e-current"}).encode()
        self.active[sha256(token).digest()] = True
        return token

    def revoke(self, token: bytes) -> None:
        """参数为本 IdP 签发的断言；更新当前撤销状态，无返回；无预期异常。"""
        self.active[sha256(token).digest()] = False

    def environment(self, app_dsn: str, verifier_dsn: str) -> dict[str, str]:
        """参数为本容器两个独立登录；返回正式装配环境映射；不输出或持久化秘密，无预期异常。"""
        return {
            config.DAYU_PLATFORM_ENABLED_ENV: "1", config.DAYU_PLATFORM_PROFILE_ENV: "integration",
            config.DAYU_PLATFORM_POSTGRES_DSN_ENV: app_dsn,
            config.DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV: verifier_dsn,
            config.DAYU_HUMAN_SESSION_AUTHORITY_ID_ENV: str(self.authority),
            config.DAYU_HUMAN_SESSION_ISSUER_ENV: self.issuer, config.DAYU_HUMAN_SESSION_AUDIENCE_ENV: self.audience,
            config.DAYU_HUMAN_SESSION_JWKS_URL_ENV: f"{self.issuer}/jwks",
            config.DAYU_HUMAN_SESSION_ASSERTION_STATUS_URL_ENV: f"{self.issuer}/assertion-status",
            config.DAYU_HUMAN_SESSION_CLIENT_ID_ENV: self.client_id,
            config.DAYU_HUMAN_SESSION_CLIENT_SECRET_ENV: self.client_secret,
            config.DAYU_O20_PROFILE_SCHEMA_ENV: "DISABLED",
        }


class _Server(ThreadingHTTPServer):
    """仅绑定 loopback 的隔离 TLS 服务器。"""

    def __init__(self, provider: TestOidcProvider) -> None:
        """参数为本进程 IdP；绑定动态 loopback 端口，无返回；绑定失败抛 OSError。"""
        self.provider = provider
        super().__init__(("127.0.0.1", 0), _Handler)


class _Handler(BaseHTTPRequestHandler):
    """只实现固定 JWKS 和有认证的当前断言状态两个端点。"""

    def log_message(self, format: str, *args: str | int) -> None:
        """参数为 HTTP 日志格式和值；不记录请求、token 或凭据，无返回或预期异常。"""
        return None

    def _provider(self) -> TestOidcProvider:
        """参数无；返回本独占服务器的 IdP；服务器类型失配抛断言。"""
        assert isinstance(self.server, _Server)
        return self.server.provider

    def _respond(self, wire: bytes, status: int = 200) -> None:
        """参数为 JSON 字节和状态；写本次 TLS 响应，无返回；断线抛 OSError。"""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(wire)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(wire)

    def do_GET(self) -> None:
        """参数无；仅返回当前公开 RSA JWKS；未知路径 404，断线抛 OSError。"""
        provider = self._provider()
        provider.requests.append(("GET", self.path))
        if self.path != "/jwks":
            self._respond(b"{}", 404)
            return
        key: JsonValue = json.loads(RSAAlgorithm.to_jwk(provider.key.public_key()))
        assert isinstance(key, dict)
        key.update({"kid": "m3-e2e-current", "alg": "RS256", "use": "sig", "key_ops": ["verify"]})
        self._respond(json.dumps({"keys": [key]}).encode())

    def do_POST(self) -> None:
        """参数无；鉴别专用 client 后查询精确 token 当前状态；未知或未授权拒绝，断线抛 OSError。"""
        provider = self._provider()
        provider.requests.append(("POST", self.path))
        expected = "Basic " + b64encode(f"{provider.client_id}:{provider.client_secret}".encode()).decode()
        if self.path != "/assertion-status" or not compare_digest(self.headers.get("Authorization", ""), expected):
            self._respond(b"{}", 403)
            return
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 32_768:
            self._respond(b"{}", 400)
            return
        values = parse_qs(self.rfile.read(length).decode("ascii"))
        tokens = values.get("token", [])
        active = len(tokens) == 1 and provider.active.get(sha256(tokens[0].encode()).digest(), False)
        self._respond(json.dumps({"active": active}).encode())


@contextmanager
def test_oidc_provider(directory: Path) -> Iterator[tuple[TestOidcProvider, Path]]:
    """启动本模块独占真实 HTTPS IdP，退出时停止并回收线程。

    Args:
        directory: pytest 私有目录，用于一次性 CA/服务器证书与私钥。
    Returns:
        产出 IdP 及仅本测试信任的 CA 文件路径。
    Raises:
        OSError: 证书、TLS 或 loopback 服务无法建立。
    """
    directory.mkdir(mode=0o700)
    key = generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "M3 isolated test authority")])
    now = datetime.now(UTC)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
                   .not_valid_after(now + timedelta(days=1))
                   .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
                   .sign(key, hashes.SHA256()))
    certificate_path, key_path = directory / "test-ca.pem", directory / "test-key.pem"
    certificate_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.touch(mode=0o600)
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate_path, key_path)
    provider = TestOidcProvider(key)
    with _Server(provider) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        provider.issuer = f"https://localhost:{server.server_port}"
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield provider, certificate_path
        finally:
            server.shutdown()
            worker.join(timeout=5)
            assert not worker.is_alive()
