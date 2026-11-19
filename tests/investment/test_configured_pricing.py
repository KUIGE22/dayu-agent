"""配置价格文档、封闭错误和事务边界的纯主机回归。"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import cast
from unittest.mock import MagicMock, Mock
from uuid import UUID

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from psycopg.pq import DiagnosticField, TransactionStatus
from sqlalchemy import Connection, Engine, RootTransaction
from sqlalchemy.exc import DBAPIError, MultipleResultsFound, NoResultFound

from dayu.investment.domain.agent_jobs import PricingKeyV1
from dayu.investment.domain.configured_pricing import (
    ConfiguredPricingCommitUnknownError,
    ConfiguredPricingIdentityConflictError,
    ConfiguredPricingInputError,
    ConfiguredPricingNotAuthorizedError,
    ConfiguredPricingPredecessorError,
    ConfiguredPricingRepositoryError,
    ConfiguredPricingWindowConflictError,
    SealConfiguredPricingRequestV1,
    build_configured_pricing_document,
)
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import CanonicalJobDocument
from dayu.investment.storage import postgres_configured_pricing as storage

_TENANT = UUID(int=1)
_PRICING = UUID(int=2)
_ACCOUNT = UUID(int=3)
_SCOPE = Principal(tenant_id=TenantId(str(_TENANT)), user_id="synthetic-o18").to_scope()
_CONFIG = b"synthetic=o18\n"
_SOURCE_DIGEST = "162f3d7a763be9ca6d7517f4fa75090a0c8be2855144ea4e3279adad97e566c9"
_PRICING_DIGEST = "2e7f369ac22d74154b457b1ff1b25b4960df0b6074f909c618fa0cd06f1d239c"
_LOGIN = "dayu_staged_o18_exec_00000000000000000000000000000001"
_EXECUTOR = "dayu_staged_o18_executor"
_SCHEMA_NAME = "investment.configured-pricing-snapshot"
_START = datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)
_UNTIL = _START + timedelta(minutes=1)
_CREATED = _START - timedelta(minutes=2)
_SEALED = _START - timedelta(minutes=1)
_FIELDS: dict[str, str | int] = {
    "tenant_id": "00000000000000000000000000000001",
    "pricing_snapshot_id": "00000000000000000000000000000002",
    "pricing_snapshot_version": 1,
    "provider_billing_account_id": "00000000000000000000000000000003",
    "provider_account_version": 1,
    "provider_account_digest": "1" * 64,
    "route_digest": "2" * 64,
    "provider_code": "CONTROLLED",
    "logical_model": "RESEARCH",
    "physical_model": "NO_PROVIDER",
    "currency": "USD",
    "currency_minor_exponent": 2,
    "uncached_input_rate_per_million": "1.250000000000000000",
    "cached_read_input_rate_per_million": "0.250000000000000000",
    "cache_creation_input_rate_per_million": "1.250000000000000000",
    "cache_creation_rate_mode": "SAME_AS_UNCACHED",
    "ordinary_output_rate_per_million": "2.000000000000000000",
    "reasoning_rate_per_million": "3.000000000000000000",
    "formula_version": 2,
    "effective_from_utc_us": 1_700_000_000_000_000,
    "effective_until_utc_us": 1_700_000_060_000_000,
    "config_source_sha256": _SOURCE_DIGEST,
}
# 独立固定的完整向量，先于调用任何实现构造。
_ASCII_BYTES = (
    b'{"cache_creation_input_rate_per_million":"1.250000000000000000","cache_creation_rate_mode":"SAME_AS_UNCACHED",'
    b'"cached_read_input_rate_per_million":"0.250000000000000000",'
    b'"config_source_sha256":"162f3d7a763be9ca6d7517f4fa75090a0c8be2855144ea4e3279adad97e566c9",'
    b'"currency":"USD","currency_minor_exponent":2,"effective_from_utc_us":1700000000000000,'
    b'"effective_until_utc_us":1700000060000000,"formula_version":2,"logical_model":"RESEARCH",'
    b'"ordinary_output_rate_per_million":"2.000000000000000000","physical_model":"NO_PROVIDER",'
    b'"pricing_snapshot_id":"00000000000000000000000000000002","pricing_snapshot_version":1,'
    b'"provider_account_digest":"1111111111111111111111111111111111111111111111111111111111111111",'
    b'"provider_account_version":1,"provider_billing_account_id":"00000000000000000000000000000003",'
    b'"provider_code":"CONTROLLED","reasoning_rate_per_million":"3.000000000000000000",'
    b'"route_digest":"2222222222222222222222222222222222222222222222222222222222222222",'
    b'"schema_name":"investment.configured-pricing-snapshot","schema_version":1,'
    b'"tenant_id":"00000000000000000000000000000001","uncached_input_rate_per_million":"1.250000000000000000"}'
)
_Row = dict[str, UUID | str | int | Decimal | datetime | None]


def _request() -> SealConfiguredPricingRequestV1:
    """返回固定独立向量的请求。无参数，构造无效时抛输入错误。"""
    return SealConfiguredPricingRequestV1(_PRICING, 1, build_configured_pricing_document(_FIELDS), _CONFIG)


def _row(kind: str = "SEALED") -> _Row:
    """按物理列顺序构造合成成功行。参数为结果判别，无异常。"""
    return {
        "tenant_id": _TENANT, "pricing_snapshot_id": _PRICING,
        "pricing_snapshot_version": 1, "pricing_snapshot_sha256": _PRICING_DIGEST,
        "provider_billing_account_id": _ACCOUNT, "provider_account_version": 1,
        "provider_account_digest": "1" * 64, "route_digest": "2" * 64,
        "logical_model": "RESEARCH", "physical_model": "NO_PROVIDER", "currency": "USD",
        "currency_minor_exponent": 2, "uncached_input_rate_per_million": Decimal("1.25"),
        "cached_read_input_rate_per_million": Decimal("0.25"), "cache_creation_input_rate_per_million": Decimal("1.25"),
        "cache_creation_rate_mode": "SAME_AS_UNCACHED", "ordinary_output_rate_per_million": Decimal(2),
        "reasoning_rate_per_million": Decimal(3), "formula_version": 2,
        "effective_from": _START, "effective_until": _UNTIL, "config_source_sha256": _SOURCE_DIGEST,
        "state": "SEALED", "row_version": 1, "created_at": _CREATED,
        "sealed_at": _SEALED.astimezone(timezone(timedelta(hours=8))), "provider_code": "CONTROLLED", "result_kind": kind,
    }


@dataclass(frozen=True, slots=True)
class _OwningConnection:
    """记录合成 SQLAlchemy 连接、根事务、驱动和两类读结果。"""

    engine: MagicMock
    connection: MagicMock
    transaction: MagicMock
    driver: MagicMock
    login: Mock
    effective: Mock
    guc: Mock
    lower: Mock

    def store(self) -> storage.PostgresConfiguredPricingStore:
        """实例化同一 Engine 的仓储。无参数，错误配置时抛仓储错误。"""
        return storage.PostgresConfiguredPricingStore(cast(Engine, self.engine))


def _owning(row: _Row) -> _OwningConnection:
    """返回记录根事务行为的本地替身，参数为 lower 返回行，无异常。"""
    engine = MagicMock(spec=Engine)
    conn = MagicMock(spec=Connection)
    transaction = MagicMock(spec=RootTransaction)
    driver = MagicMock(spec=PsycopgConnection)
    engine.dialect = Mock(name="postgresql_dialect", driver="psycopg")
    engine.dialect.name = "postgresql"
    engine.connect.return_value = conn
    driver.autocommit, driver.info.transaction_status = False, TransactionStatus.IDLE
    conn.engine = engine
    conn.connection.driver_connection = driver
    conn.in_transaction.return_value = False
    conn.in_nested_transaction.return_value = False
    conn.begin.return_value = conn.get_transaction.return_value = transaction
    transaction.is_active = True
    login, effective, guc, lower = Mock(), Mock(), Mock(), Mock()
    login.one.return_value = (_LOGIN, _LOGIN)
    effective.one.return_value = (_LOGIN, _EXECUTOR)
    guc.scalar_one.return_value = str(_TENANT)
    lower.mappings.return_value.one.return_value = row
    conn.exec_driver_sql.side_effect = [login, None, effective, None, None]
    conn.execute.side_effect = [guc, lower]
    return _OwningConnection(engine, conn, transaction, driver, login, effective, guc, lower)


def test_exact_ascii_and_utf8_oracles() -> None:
    """核对完整原字节及两组冻结摘要。无参数，无业务异常。"""
    expected = _request().document
    assert len(_CONFIG) == 14 and sha256(_CONFIG).hexdigest() == _SOURCE_DIGEST
    assert len(_ASCII_BYTES) == 1138
    assert expected.canonical_bytes == _ASCII_BYTES
    assert expected.sha256 == sha256(_ASCII_BYTES).hexdigest() == _PRICING_DIGEST
    unicode = build_configured_pricing_document({
        **_FIELDS, "provider_code": "openai", "logical_model": '组合"基准', "physical_model": "影子\\路由",
    })
    independent = (
        _ASCII_BYTES.replace(b'"CONTROLLED"', b'"openai"')
        .replace(b'"RESEARCH"', '"组合\\"基准"'.encode())
        .replace(b'"NO_PROVIDER"', '"影子\\\\路由"'.encode())
    )
    assert len(independent) == 1143
    assert unicode.canonical_bytes == independent
    assert unicode.sha256 == "e0f2b0cc5c030b7f5232d2a89570a1af196f6d131308b1064118562fb2a396d9"
    SealConfiguredPricingRequestV1(_PRICING, 1, unicode, _CONFIG)


@pytest.mark.parametrize(("field", "malformed"), [
    ("tenant_id", "0" * 32),
    ("provider_billing_account_id", str(_ACCOUNT)),
    ("pricing_snapshot_id", "0" * 31 + "A"),
    ("provider_account_version", 2**63),
    ("pricing_snapshot_version", True),
    ("provider_account_digest", "FFFFFFFF" * 8),
    ("route_digest", "2" * 63),
    ("currency", "usd"),
    ("currency_minor_exponent", 7),
    ("provider_code", "x" * 33),
    ("provider_code", "x\0y"),
    ("logical_model", "e\u0301"),
    ("physical_model", "\ud800"),
    ("physical_model", ""),
    ("cache_creation_rate_mode", "OTHER"),
    ("formula_version", 1),
    ("reasoning_rate_per_million", "-0.000000000000000000"),
    ("reasoning_rate_per_million", "1e-18"),
    ("reasoning_rate_per_million", "1.0000000000000000000"),
    ("reasoning_rate_per_million", "1.5"),
    ("reasoning_rate_per_million", 1),
    ("uncached_input_rate_per_million", "2.250000000000000000"),
    ("effective_from_utc_us", 1_700_000_060_000_000),
    ("effective_from_utc_us", -1),
    ("effective_until_utc_us", 253_402_300_800_000_000),
])
def test_closed_field_shapes(field: str, malformed: str | int) -> None:
    """拒绝指定的错误业务标量。参数为字段和值，输入错误由断言捕获。"""
    with pytest.raises(ConfiguredPricingInputError):
        build_configured_pricing_document({**_FIELDS, field: malformed})


@pytest.mark.parametrize("raw", [
    b"\xef\xbb\xbf" + _ASCII_BYTES,
    _ASCII_BYTES + b"\n",
    _ASCII_BYTES[:-1] + b',"currency":"USD"}',
    _ASCII_BYTES.replace(b'"CONTROLLED"', b'"\\u0043ONTROLLED"'),
    _ASCII_BYTES.replace(b'"CONTROLLED"', b'"\xff"'),
    _ASCII_BYTES.replace(b'"schema_version":1', b'"schema_version":true'),
    _ASCII_BYTES.replace(b'"provider_account_version":1', b'"provider_account_version":100000000000000000000'),
    _ASCII_BYTES.replace(b',"currency":"USD"', b""),
    _ASCII_BYTES[:-1] + b',"unknown":null}',
    _ASCII_BYTES.replace(b'"RESEARCH"', b'"' + b"x" * 4_096 + b'"'),
])
def test_raw_request_rejects_ambiguous_document(raw: bytes) -> None:
    """给定可自报正确摘要的坏字节，验证 parser 一律拒绝。"""
    document = CanonicalJobDocument(_SCHEMA_NAME, 1, raw, sha256(raw).hexdigest())
    with pytest.raises(ConfiguredPricingInputError):
        SealConfiguredPricingRequestV1(_PRICING, 1, document, _CONFIG)


def test_request_identity_limits_and_opaque_octets() -> None:
    """验证准确定位、内容摘要和原配置字节边界。无参数，无业务异常。"""
    request = _request()
    with pytest.raises(ConfiguredPricingInputError):
        replace(request, pricing_snapshot_id=UUID(int=10))
    with pytest.raises(ConfiguredPricingInputError):
        replace(request, document=replace(request.document, sha256="a" * 64))
    with pytest.raises(ConfiguredPricingInputError):
        replace(request, document=replace(request.document, schema_name="different"))
    with pytest.raises(ConfiguredPricingInputError):
        replace(request, config_source_bytes=b"")
    with pytest.raises(ConfiguredPricingInputError):
        replace(request, config_source_bytes=b"a" * 16_385)
    raw = b"\xff\x00\r\n" * 4_096
    assert replace(request, config_source_bytes=raw).config_source_bytes is raw


def test_preflight_does_not_borrow_connection_on_foreign_or_bad_request() -> None:
    """闭合范围和请求预检失败时零 checkout。无参数，无业务异常。"""
    fake = _owning(_row())
    other = Principal(tenant_id=TenantId(str(UUID(int=7))), user_id="synthetic-o18").to_scope()
    for scope, request in ((other, _request()), (_SCOPE, cast(SealConfiguredPricingRequestV1, None)),
                           (cast(TenantScope, None), _request())):
        with pytest.raises(ConfiguredPricingInputError):
            fake.store().seal(scope, request)
    fake.engine.connect.assert_not_called()
    fake.connection.exec_driver_sql.assert_not_called()


@pytest.mark.parametrize("kind", ["SEALED", "EXACT_REPLAY"])
def test_owning_guc_lower_validate_commit_close(kind: str) -> None:
    """逐条检查同连接的角色、GUC 下层参数及提交关闭顺序。"""
    fake = _owning(_row(kind))
    request = _request()
    events: list[str] = []
    fake.transaction.commit.side_effect = lambda: events.append("commit")
    fake.connection.close.side_effect = lambda: events.append("close")
    result = fake.store().seal(_SCOPE, request)
    assert result.pricing_key == PricingKeyV1(_PRICING, 1, _PRICING_DIGEST)
    assert result.sealed_at == _SEALED and result.sealed_at.tzinfo is timezone.utc
    assert result.document == request.document and result.result_kind == kind
    assert events == ["commit", "close"]
    fake.engine.connect.assert_called_once_with()
    fake.connection.begin.assert_called_once_with()
    fake.connection.rollback.assert_not_called()
    login_calls = [call.args[0] for call in fake.connection.exec_driver_sql.call_args_list]
    assert login_calls[0] == login_calls[2] == "SELECT session_user::pg_catalog.text,current_user::pg_catalog.text"
    assert login_calls[1] == "SET LOCAL ROLE dayu_staged_o18_executor"
    assert login_calls[3:] == ["SET LOCAL TIME ZONE 'UTC'", "SET LOCAL DateStyle = 'ISO, YMD'"]
    assert [
        call[0] for call in fake.connection.method_calls if call[0] in ("exec_driver_sql", "execute")
    ] == ["exec_driver_sql", "exec_driver_sql", "exec_driver_sql", "execute", "exec_driver_sql", "exec_driver_sql", "execute"]
    scope, lower = fake.connection.execute.call_args_list
    assert "set_config('app.tenant_id'" in str(scope.args[0]) and scope.args[1] == {"scope": str(_TENANT)}
    assert "(sealed.pricing_snapshot).sealed_at AS sealed_at" in str(lower.args[0])
    assert "dayu_platform.seal_model_pricing_snapshot_v1(" in str(lower.args[0])
    assert lower.args[1] == {
        "tenant_id": _TENANT, "pricing_snapshot_id": _PRICING, "pricing_snapshot_version": 1,
        "pricing_bytes": request.document.canonical_bytes, "config_source_bytes": _CONFIG,
    }


def test_rate_reconstruction_keeps_full_precision_in_small_ambient_context() -> None:
    """数值 exact 可表示时不受进程 Decimal 环境精度影响。"""
    exact = "99999999999999999999.123456789012345678"
    document = build_configured_pricing_document({**_FIELDS, "reasoning_rate_per_million": exact})
    row = {**_row(), "pricing_snapshot_sha256": document.sha256, "reasoning_rate_per_million": Decimal(exact)}
    request = replace(_request(), document=document)
    with localcontext() as ambient:
        ambient.prec = 2
        result = _owning(row).store().seal(_SCOPE, request)
    assert result.document == document


@pytest.mark.parametrize(("column", "invalid"), [
    ("tenant_id", _ACCOUNT),
    ("pricing_snapshot_id", _ACCOUNT),
    ("pricing_snapshot_version", True),
    ("pricing_snapshot_sha256", "a" * 64),
    ("provider_billing_account_id", str(_ACCOUNT)),
    ("route_digest", "a" * 64),
    ("currency_minor_exponent", 3),
    ("formula_version", 3),
    ("provider_code", "CONTROLLED_2"),
    ("logical_model", "different"),
    ("reasoning_rate_per_million", 3),
    ("reasoning_rate_per_million", Decimal("100000000000000000000.000000000000000000")),
    ("reasoning_rate_per_million", Decimal("3.0000000000000000001")),
    ("reasoning_rate_per_million", Decimal("-0.0")),
    ("reasoning_rate_per_million", Decimal("NaN")),
    ("reasoning_rate_per_million", Decimal("Infinity")),
    ("effective_from", _UNTIL),
    ("effective_from", datetime(1969, 1, 1, tzinfo=timezone.utc)),
    ("effective_until", _SEALED),
    ("config_source_sha256", "a" * 64),
    ("state", "DRAFT"),
    ("row_version", True),
    ("created_at", _START),
    ("created_at", datetime.min.replace(tzinfo=timezone(timedelta(minutes=1)))),
    ("sealed_at", None),
    ("sealed_at", _SEALED.replace(tzinfo=None)),
    ("sealed_at", _UNTIL),
    ("result_kind", "UNKNOWN"),
    ("not_a_field", "extra"),
])
def test_malformed_return_never_commits(column: str, invalid: UUID | str | int | Decimal | datetime | None) -> None:
    """替换指定物理列后验证回滚、关闭及净化。"""
    fake = _owning({**_row(), column: invalid})
    with pytest.raises(ConfiguredPricingRepositoryError) as failure:
        fake.store().seal(_SCOPE, _request())
    assert failure.value.args == () and failure.value.__suppress_context__
    fake.connection.rollback.assert_called_once_with()
    fake.connection.close.assert_called_once_with()
    fake.transaction.commit.assert_not_called()


def test_missing_and_reordered_return_columns_reject() -> None:
    """精确列顺序和数量均不可绕过。无参数，无业务异常。"""
    missing = _row()
    del missing["route_digest"]
    reordered = dict(reversed(tuple(_row().items())))
    for row in (missing, reordered):
        fake = _owning(row)
        with pytest.raises(ConfiguredPricingRepositoryError):
            fake.store().seal(_SCOPE, _request())
        fake.connection.rollback.assert_called_once_with()
        fake.transaction.commit.assert_not_called()



@pytest.mark.parametrize("problem", [NoResultFound, MultipleResultsFound])
def test_requires_one_native_result(problem: type[Exception]) -> None:
    """验证零行及多行不能提交本次调用。参数为原生结果异常类型。"""
    fake = _owning(_row())
    fake.lower.mappings.return_value.one.side_effect = problem()
    with pytest.raises(ConfiguredPricingRepositoryError):
        fake.store().seal(_SCOPE, _request())
    fake.connection.rollback.assert_called_once_with()
    fake.connection.close.assert_called_once_with()
    fake.transaction.commit.assert_not_called()


def test_source_octets_must_match_return_even_if_document_matches() -> None:
    """原配置字节必须独立匹配返回来源摘要。无参数，无业务异常。"""
    fake = _owning(_row())
    changed = replace(_request(), config_source_bytes=b"synthetic=o18\r\n")
    with pytest.raises(ConfiguredPricingRepositoryError):
        fake.store().seal(_SCOPE, changed)
    fake.connection.rollback.assert_called_once_with()
    fake.transaction.commit.assert_not_called()

def _database_error(state: str, primary: str, constraint: str = "") -> DBAPIError:
    """给定原生诊断字段生成不含真实数据的 SQLAlchemy 异常。"""
    original = PsycopgError("private diagnostic", info={
        DiagnosticField.SQLSTATE: state.encode(),
        DiagnosticField.MESSAGE_PRIMARY: primary.encode(),
        DiagnosticField.CONSTRAINT_NAME: constraint.encode(),
    })
    return DBAPIError("private statement", None, original, hide_parameters=True)


@pytest.mark.parametrize(("state", "message", "constraint", "expected"), [
    ("P0001", "O18_PRICING_INVALID", "", ConfiguredPricingInputError),
    ("P0001", "O18_PRICING_IDENTITY_CONFLICT", "", ConfiguredPricingIdentityConflictError),
    ("P0001", "O18_PRICING_PREDECESSOR_INVALID", "", ConfiguredPricingPredecessorError),
    ("42501", "O18_PRICING_NOT_AUTHORIZED", "", ConfiguredPricingNotAuthorizedError),
    ("23P01", "private conflict", "ex_model_pricing_snapshots_effective", ConfiguredPricingWindowConflictError),
    ("23P01", "private conflict", "ex_model_pricing_effective_window", ConfiguredPricingRepositoryError),
    ("42501", "O18_PRICING_NOT_AUTHORIZED suffix", "", ConfiguredPricingRepositoryError),
    ("40001", "O18_PRICING_IDENTITY_CONFLICT", "", ConfiguredPricingRepositoryError),
])
def test_diagnoses_map_by_exact_code_and_never_retry(state: str, message: str, constraint: str, expected: type[Exception]) -> None:
    """验证给定诊断只映射为固定异常，原配置字节不重写。"""
    fake = _owning(_row())
    fake.lower.mappings.return_value.one.side_effect = _database_error(state, message, constraint)
    request = replace(_request(), config_source_bytes=b"config with changed bytes\r\n")
    with pytest.raises(expected) as failure:
        fake.store().seal(_SCOPE, request)
    assert type(failure.value) is expected and failure.value.args == () and failure.value.__suppress_context__
    assert fake.connection.execute.call_count == 2
    assert fake.connection.execute.call_args.args[1]["config_source_bytes"] is request.config_source_bytes
    fake.engine.connect.assert_called_once_with()
    fake.connection.rollback.assert_called_once_with()
    fake.connection.close.assert_called_once_with()
    fake.transaction.commit.assert_not_called()


@pytest.mark.parametrize("stage", ["login", "effective", "guc"])
def test_wrong_authenticated_scope_never_calls_lower(stage: str) -> None:
    """注入认证阶段的真实错误形状并检查零 lower SQL。"""
    fake = _owning(_row())
    if stage == "login":
        fake.login.one.return_value = (_LOGIN.upper(), _LOGIN.upper())
    elif stage == "effective":
        fake.effective.one.return_value = (_LOGIN, "dayu_platform_app")
    else:
        fake.guc.scalar_one.return_value = str(_ACCOUNT)
    with pytest.raises(ConfiguredPricingNotAuthorizedError):
        fake.store().seal(_SCOPE, _request())
    assert fake.connection.execute.call_count == (1 if stage == "guc" else 0)
    assert fake.connection.exec_driver_sql.call_count == (1 if stage == "login" else 3)
    fake.connection.rollback.assert_called_once_with()
    fake.connection.close.assert_called_once_with()
    fake.transaction.commit.assert_not_called()


@pytest.mark.parametrize("timezone_set", [False, True])
def test_decode_settings_failure_never_calls_lower(timezone_set: bool) -> None:
    """验证任一事务局部解码设置失败都在调用 lower 前回滚。"""
    fake = _owning(_row())
    outcomes = [fake.login, None, fake.effective]
    if timezone_set:
        outcomes.append(None)
    fake.connection.exec_driver_sql.side_effect = [*outcomes, OSError("private decode settings error")]
    with pytest.raises(ConfiguredPricingRepositoryError):
        fake.store().seal(_SCOPE, _request())
    assert fake.connection.execute.call_count == 1
    terminal = "SET LOCAL DateStyle = 'ISO, YMD'" if timezone_set else "SET LOCAL TIME ZONE 'UTC'"
    assert fake.connection.exec_driver_sql.call_args.args == (terminal,)
    fake.connection.rollback.assert_called_once_with()
    fake.connection.close.assert_called_once_with()
    fake.transaction.commit.assert_not_called()


@pytest.mark.parametrize("guard", ["autocommit", "external", "stale"])
def test_requires_idle_owned_driver(guard: str) -> None:
    """不在非 owning 或不空闲的驱动上发出业务 SQL。"""
    fake = _owning(_row())
    if guard == "autocommit":
        fake.driver.autocommit = True
    elif guard == "external":
        fake.connection.in_transaction.return_value = True
    else:
        fake.driver.info.transaction_status = TransactionStatus.INTRANS
    with pytest.raises(ConfiguredPricingRepositoryError):
        fake.store().seal(_SCOPE, _request())
    fake.connection.execute.assert_not_called()
    fake.connection.exec_driver_sql.assert_not_called()
    fake.connection.close.assert_called_once_with()


@pytest.mark.parametrize(("failure_phase", "expected"), [
    ("ack", ConfiguredPricingCommitUnknownError),
    ("ack_and_cleanup", ConfiguredPricingCommitUnknownError),
    ("close_after_confirmation", ConfiguredPricingRepositoryError),
    ("query_and_cleanup", ConfiguredPricingRepositoryError),
    ("query_cancelled", KeyboardInterrupt),
])
def test_transaction_failure_cleanup_and_result_boundary(failure_phase: str, expected: type[BaseException]) -> None:
    """给定错误阶段，验证始终关闭且保持已知和未知提交分类。"""
    fake = _owning(_row())
    if failure_phase.startswith("ack"):
        fake.transaction.commit.side_effect = OSError("private lost response")
    if failure_phase in ("ack_and_cleanup", "query_and_cleanup"):
        fake.connection.rollback.side_effect = OSError("private rollback")
    if failure_phase == "close_after_confirmation":
        fake.connection.close.side_effect = OSError("private close")
    if failure_phase == "query_and_cleanup":
        fake.lower.mappings.return_value.one.side_effect = OSError("private row failure")
    if failure_phase == "query_cancelled":
        fake.lower.mappings.return_value.one.side_effect = KeyboardInterrupt()
    with pytest.raises(expected) as failure:
        fake.store().seal(_SCOPE, _request())
    assert type(failure.value) is expected and failure.value.args == ()
    assert fake.connection.rollback.call_count == (0 if failure_phase == "close_after_confirmation" else 1)
    assert fake.transaction.commit.call_count == (0 if failure_phase.startswith("query") else 1)
    fake.connection.close.assert_called_once_with()
    fake.engine.connect.assert_called_once_with()
