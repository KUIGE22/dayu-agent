"""用原驱动类型和行结果覆盖 Investment 原生类型边界。"""

import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from psycopg.errors import SerializationFailure, UniqueViolation
from psycopg.pq import DiagnosticField
from sqlalchemy.engine import Connection
from sqlalchemy.engine.result import IteratorResult, SimpleResultMetaData
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.jobs import JobRepositoryFailureError
from dayu.investment.storage import postgres_shadow_o16 as runtime
from dayu.investment.storage.postgres_jobs import _b1_native

_TENANT = UUID(int=1)
_UNIT = UUID(int=2)
_SLOT = UUID(int=3)
_DIGEST = "a" * 64
_STAMP = datetime(2026, 11, 21, tzinfo=timezone.utc)
_DATABASE = "synthetic_o16"
_COLLISION = b"SHADOW_O16_SCOPED_PUBLICATION_COLLISION"


class _DerivedInteger(int):
    """验证 Python 子类不能冒充 PostgreSQL 原生整数。"""


def test_b1_native_preserves_exact_runtime_type() -> None:
    """证明泛型收窄保留原标量形态和继承边界。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 值、布尔区分或原生精确类型限制改变。
    """
    assert _b1_native(True, bool) is True
    assert _b1_native(_TENANT, UUID) is _TENANT
    assert _b1_native(1, int) == 1
    for invalid in (True, _DerivedInteger(1), None):
        with pytest.raises(JobRepositoryFailureError):
            _b1_native(invalid, int)


@pytest.mark.parametrize(
    ("original", "retry"),
    [
        (SerializationFailure(info={DiagnosticField.MESSAGE_PRIMARY: _COLLISION}), True),
        (SerializationFailure(info={DiagnosticField.MESSAGE_PRIMARY: b"other"}), False),
        (UniqueViolation(info={
            DiagnosticField.MESSAGE_PRIMARY: _COLLISION,
            DiagnosticField.SCHEMA_NAME: b"dayu_platform",
            DiagnosticField.TABLE_NAME: b"quant_artifacts",
            DiagnosticField.CONSTRAINT_NAME: b"pk_quant_artifacts",
        }), True),
        (UniqueViolation(info={
            DiagnosticField.MESSAGE_PRIMARY: _COLLISION,
            DiagnosticField.SCHEMA_NAME: b"dayu_platform",
            DiagnosticField.TABLE_NAME: b"quant_artifacts",
            DiagnosticField.CONSTRAINT_NAME: b"foreign_constraint",
        }), False),
        (RuntimeError("SHADOW_O16_SCOPED_PUBLICATION_COLLISION"), False),
    ],
)
def test_o16_race_requires_exact_driver_diagnostic(original: Exception, retry: bool) -> None:
    """验证原 psycopg 诊断只开放已批准的竞争重试。

    Args:
        original: 被 SQLAlchemy 包装的原生或非驱动错误。
        retry: 已批准的重试判断。
    Returns:
        无。
    Raises:
        AssertionError: 对照原生诊断分类错误。
    """
    assert runtime._possible_publication_race(DBAPIError(None, None, original, hide_parameters=True)) is retry


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        ("ABSENT", None, runtime.CohortReadback("ABSENT")),
        ("CONFLICT", None, runtime.CohortReadback("CONFLICT")),
        ("ABSENT", {}, None),
        ("FOUND", [], None),
        ("FOUND", {"arms": [None, None, None]}, None),
        (False, None, None),
    ],
)
def test_o16_mapping_checks_disposition_and_payload(
    status: JsonValue, payload: JsonValue, expected: runtime.CohortReadback | None,
) -> None:
    """以实际 RowMapping 验证列名取得值后仍核对闭合回执。

    Args:
        status: 原 SQL disposition 列值。
        payload: 原 SQL receipt 列的 JSON 值。
        expected: 合法结果或预期拒绝。
    Returns:
        无。
    Raises:
        AssertionError: 模糊、空或非原生列绕过校验。
    """
    connection = MagicMock(spec=Connection)
    connection.exec_driver_sql.return_value.scalar_one.return_value = _DATABASE
    connection.execute.return_value = IteratorResult(
        SimpleResultMetaData(("receipt", "disposition")), iter(((payload, status),)),
    )
    request = runtime.CohortRequest(_TENANT, UUID(int=4), 1, _DIGEST, UUID(int=5), 1, _DIGEST)
    if expected is None:
        with pytest.raises(ValueError, match=runtime._BAD_RECEIPT):
            runtime._cohort_operation(connection, request, database=_DATABASE, write=False)
    else:
        assert runtime._cohort_operation(connection, request, database=_DATABASE, write=False) == expected


@pytest.mark.parametrize(
    ("columns", "values"),
    [
        (("disposition",), ("ABSENT",)),
        (("disposition", "receipt", "extra"), ("ABSENT", None, None)),
        (("disposition", "other"), ("ABSENT", None)),
    ],
    ids=("missing", "extra", "renamed"),
)
def test_o16_mapping_rejects_column_drift(columns: tuple[str, ...], values: tuple[JsonValue, ...]) -> None:
    """拒绝 SQLAlchemy RowMapping 的缺列、多列和改名。

    Args:
        columns: 由真实 SQLAlchemy 结果生成的物理列名。
        values: 与这些列对应的数据库值。
    Returns:
        无。
    Raises:
        AssertionError: 错列被接受或异常未映射为原回执错误。
    """
    connection = MagicMock(spec=Connection)
    connection.exec_driver_sql.return_value.scalar_one.return_value = _DATABASE
    connection.execute.return_value = IteratorResult(SimpleResultMetaData(columns), iter((values,)))
    request = runtime.CohortRequest(_TENANT, UUID(int=4), 1, _DIGEST, UUID(int=5), 1, _DIGEST)
    with pytest.raises(ValueError, match=runtime._BAD_RECEIPT):
        runtime._cohort_operation(connection, request, database=_DATABASE, write=False)


@pytest.mark.parametrize(
    ("operation", "slot"),
    [("approve-mark", None), ("approve-reference", None), ("approve-reference", _SLOT)],
)
def test_o16_approval_cli_routes_optional_slot(
    monkeypatch: pytest.MonkeyPatch, operation: str, slot: UUID | None,
) -> None:
    """走原 CLI 解析并核对审批请求与可空 UUID 的真实类型。

    Args:
        monkeypatch: 隔离进程参数、DSN 和数据库调用。
        operation: 原审批子命令。
        slot: 参考价审批的可选决策槽。
    Returns:
        无。
    Raises:
        AssertionError: 子命令、默认值或运行时 UUID 错误。
    """
    argv = [
        "synthetic-o16", operation, "--tenant-id", str(_TENANT), "--unit-id", str(_UNIT),
        "--unit-version", "1", "--unit-sha256", _DIGEST, "--content-sha256", _DIGEST,
        "--market-bytes-sha256", _DIGEST, "--source-roster-sha256", _DIGEST,
    ]
    if slot is not None:
        argv.extend(("--decision-slot-id", str(slot)))
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setenv(runtime._REVIEW_DSN, "postgresql+psycopg://synthetic@127.0.0.1/synthetic")
    engine = MagicMock()
    monkeypatch.setattr(runtime, "create_engine", MagicMock(return_value=engine))
    receipt = runtime.ApprovalReceipt(_TENANT, _UNIT, 1, _DIGEST, _DIGEST, _DIGEST, _DIGEST, _STAMP)
    mark = MagicMock(return_value=receipt)
    reference = MagicMock(return_value=receipt)
    monkeypatch.setattr(runtime, "approve_r21_mark", mark)
    monkeypatch.setattr(runtime, "approve_r21_prior_close", reference)
    assert runtime.main() == 0
    expected = runtime.ApprovalRequest(_TENANT, _UNIT, 1, _DIGEST, _DIGEST, _DIGEST, _DIGEST, slot)
    chosen, unused = (mark, reference) if operation == "approve-mark" else (reference, mark)
    chosen.assert_called_once_with(engine, expected)
    unused.assert_not_called()
    engine.dispose.assert_called_once()
