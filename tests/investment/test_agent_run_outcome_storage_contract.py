"""F0 typed 仓储的纯 CPU 反例与事务边界；不连接或模拟通过 PostgreSQL。"""

from __future__ import annotations

import base64
import hashlib
import inspect
import json
import re
from dataclasses import fields, replace
from datetime import datetime, timedelta, timezone
from typing import get_type_hints
from unittest.mock import MagicMock, call
from uuid import UUID

import pytest
from psycopg import Error as PsycopgError
from psycopg.pq import DiagnosticField
from sqlalchemy.engine import Result
from sqlalchemy.engine.result import IteratorResult, SimpleResultMetaData
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from dayu.contracts.agent_execution import HostInvocationOutcomeV1, parse_run_outcome_envelope_v1
from dayu.investment.domain.agent_jobs import validate_agent_run_outcome_wire_v1
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AgentRunNativeOutcomeV1,
    AgentRunOutcomeCommitKeyV1,
    AgentRunOutcomeCommitRecordV1,
    AgentRunOutcomeCommitRequestV1,
    JobCorrelationInvariantError,
    JobDeadlineExceededError,
    JobInputError,
    JobLeaseHandle,
    JobLeaseLostError,
    JobNotFoundError,
    JobRepositoryFailureError,
    JobStateConflictError,
)
from dayu.investment.storage import postgres_agent_outcomes as sql_owner
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.protocols import AgentRunOutcomeStoreProtocol
from tests.investment.test_agent_execution_outcome_contract import _C1_GOLDENS

_NOW = datetime(2026, 10, 24, 0, 0, tzinfo=timezone.utc)
_GOLDENS = ("G08_ENVELOPE", "G24_NORMAL_ENVELOPE")
_SAFE_CASES = (
    ("AGENT_OUTCOME_INPUT_INVALID", JobInputError),
    ("AGENT_OUTCOME_LINEAGE_INVALID", JobCorrelationInvariantError),
    ("AGENT_OUTCOME_INTEGRITY_CONFLICT", JobCorrelationInvariantError),
    ("AGENT_OUTCOME_PERSISTED_INVALID", JobRepositoryFailureError),
    ("AGENT_OUTCOME_CALLER_INVALID", JobRepositoryFailureError),
    ("AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH", JobRepositoryFailureError),
    ("JOB_NOT_FOUND", JobNotFoundError),
    ("JOB_LEASE_LOST", JobLeaseLostError),
    ("JOB_STATE_CONFLICT", JobStateConflictError),
    ("JOB_DEADLINE_EXCEEDED", JobDeadlineExceededError),
    ("JOB_REPOSITORY_FAILURE", JobRepositoryFailureError),
    ("AGENT_CORRELATION_INPUT_INVALID", JobInputError),
    ("AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH", JobRepositoryFailureError),
    ("AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID", JobCorrelationInvariantError),
    ("AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS", JobCorrelationInvariantError),
    ("AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY", JobCorrelationInvariantError),
    ("AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND", JobCorrelationInvariantError),
    ("AGENT_CORRELATION_CAS_MISMATCH", JobCorrelationInvariantError),
    ("AGENT_CORRELATION_OBSERVATION_CONFLICT", JobCorrelationInvariantError),
    ("AGENT_CORRELATION_VERSION_EXHAUSTED", JobCorrelationInvariantError),
)


def _request(golden: str = "G08_ENVELOPE") -> AgentRunOutcomeCommitRequestV1:
    """从原独立 C1 golden 构造当前 PG tenant 表示的请求。

    Args:
        golden: 已接受的完整原字节向量名。
    Returns:
        原18字段请求；不重新编码 E。
    Raises:
        ValueError: 原 golden 不合法。
    """
    e = parse_run_outcome_envelope_v1(_C1_GOLDENS[golden][0])
    return AgentRunOutcomeCommitRequestV1(
        TenantId(str(e.tenant_id)),
        e.sink_key_sha256,
        e.job_run_id,
        e.correlation_id,
        e.reserved_host_run_id,
        e.original_attempt_id,
        e.original_fence,
        e.original_token_sha256,
        e.initial_completing_attempt_id,
        e.initial_completing_fence,
        e.initial_completing_token_sha256,
        AgentRunNativeOutcomeV1(e.host_invocation_outcome.value),
        e.canonical_envelope_bytes,
        e.envelope_sha256,
        e.result_schema_name,
        e.result_schema_version,
        e.result_canonical_bytes,
        e.result_sha256,
    )


def _row(request: AgentRunOutcomeCommitRequestV1) -> dict[str, sql_owner._F0Scalar]:
    """显式构造十九列原生驱动行。

    Args:
        request: 原18字段。
    Returns:
        固定顺序 nineteen 字段，不用生产 mapper 创建期望值。
    Raises:
        无。
    """
    return {
        "tenant_id": UUID(request.tenant_id.value),
        "sink_key_sha256": request.sink_key_sha256,
        "job_run_id": request.job_run_id,
        "correlation_id": request.correlation_id,
        "reserved_host_run_id": request.reserved_host_run_id,
        "original_invocation_attempt_id": request.original_invocation_attempt_id,
        "original_invocation_attempt_fence": request.original_invocation_attempt_fence,
        "original_invocation_attempt_token_sha256": request.original_invocation_attempt_token_sha256,
        "completing_attempt_id": request.completing_attempt_id,
        "completing_attempt_fence": request.completing_attempt_fence,
        "completing_attempt_token_sha256": request.completing_attempt_token_sha256,
        "host_outcome": request.host_outcome.value,
        "envelope_bytes": request.envelope_bytes,
        "envelope_sha256": request.envelope_sha256,
        "result_schema_name": request.result_schema_name,
        "result_schema_version": request.result_schema_version,
        "result_document_bytes": request.result_document_bytes,
        "result_document_sha256": request.result_document_sha256,
        "committed_at": _NOW,
    }


def _scope(request: AgentRunOutcomeCommitRequestV1) -> TenantScope:
    """由原 Principal 派生真实 scope 类型。

    Args:
        request: 原请求。
    Returns:
        原控制构造器产生的 scope。
    Raises:
        ValueError: 标识非法。
    """
    return Principal(tenant_id=request.tenant_id, user_id="f0-cpu").to_scope()


def _lease(request: AgentRunOutcomeCommitRequestV1) -> JobLeaseHandle:
    """构造不同于 E.initial-completing 的合成当前 claim。

    Args:
        request: 同 tenant/job 的原请求。
    Returns:
        只用于参数与 CPU 资源归属验证的 lease；不是 PG 授权证据。
    Raises:
        JobInputError: 固定合成值不合法。
    """
    return JobLeaseHandle(
        request.tenant_id, request.job_run_id, UUID(int=99), 23, "a" * 64, _NOW, _NOW + timedelta(minutes=1)
    )


def _harness(request: AgentRunOutcomeCommitRequestV1) -> tuple[PostgresJobStore, MagicMock, MagicMock, MagicMock]:
    """为原真实 Session owner 提供无数据库的有序响应与调用记录。

    Args:
        request: 同租户的原请求。
    Returns:
        原 Store、factory、Session 和业务 Result doubles。
    Raises:
        无。
    """
    factory = MagicMock(spec=sessionmaker)
    session = MagicMock(spec=Session)
    guc = MagicMock()
    guc.scalar.return_value = request.tenant_id.value
    root = MagicMock()
    root.scalar_one_or_none.return_value = request.tenant_id.value
    result = MagicMock()
    result.fetchmany.return_value = [_row(request)]
    session.execute.side_effect = [guc, root, result]
    factory.return_value = session
    return PostgresJobStore(factory), factory, session, result


@pytest.mark.parametrize("golden", _GOLDENS)
def test_original_wire_and_complete_persisted_record(golden: str) -> None:
    """两条原 C1 wire 均独立校验，原十九字段不被重建。

    Args:
        golden: 独立原向量名。
    Returns:
        无。
    Raises:
        AssertionError: E/原记录字段不一致。
    """
    request = _request(golden)
    validate_agent_run_outcome_wire_v1(request)
    record = sql_owner.decode_agent_run_outcome_row(_row(request))
    validate_agent_run_outcome_wire_v1(record)
    assert record.envelope_bytes is request.envelope_bytes
    assert record.result_document_bytes is request.result_document_bytes
    assert record.committed_at == _NOW
    assert len(fields(AgentRunOutcomeCommitRequestV1)) == 18
    assert len(fields(AgentRunOutcomeCommitRecordV1)) == 19


def test_decoder_accepts_real_sqlalchemy_row_without_database() -> None:
    """真实 SQLAlchemy Row 路径与合成 Mapping 具有同样严格含义。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: Row 解码改变原数据。
    """
    values = _row(_request())
    result: Result[tuple[sql_owner._F0Scalar, ...]] = IteratorResult(
        SimpleResultMetaData(tuple(values)), iter([tuple(values.values())])
    )
    assert sql_owner.decode_agent_run_outcome_row(result.one()).committed_at == _NOW


@pytest.mark.parametrize("field", [f.name for f in fields(AgentRunOutcomeCommitRequestV1)])
def test_all_eighteen_native_fields_are_compared_to_original_e(field: str) -> None:
    """每个可自洽原生字段的漂移均不能绕过完整 C1 对应校验。

    Args:
        field: 原18字段之一。
    Returns:
        无。
    Raises:
        AssertionError: 原生字段漂移未拒绝。
    """
    request = _request()
    with pytest.raises(JobInputError):
        if field == "tenant_id":
            bad = replace(request, tenant_id=TenantId(str(UUID(int=999))))
        elif field == "sink_key_sha256":
            bad = replace(request, sink_key_sha256="f" * 64)
        elif field == "job_run_id":
            bad = replace(request, job_run_id=UUID(int=999))
        elif field == "correlation_id":
            bad = replace(request, correlation_id=UUID(int=999))
        elif field == "reserved_host_run_id":
            bad = replace(request, reserved_host_run_id="run-drift")
        elif field == "original_invocation_attempt_id":
            bad = replace(request, original_invocation_attempt_id=UUID(int=999))
        elif field == "original_invocation_attempt_fence":
            bad = replace(request, original_invocation_attempt_fence=999)
        elif field == "original_invocation_attempt_token_sha256":
            bad = replace(request, original_invocation_attempt_token_sha256="f" * 64)
        elif field == "completing_attempt_id":
            bad = replace(request, completing_attempt_id=UUID(int=999))
        elif field == "completing_attempt_fence":
            bad = replace(request, completing_attempt_fence=999)
        elif field == "completing_attempt_token_sha256":
            bad = replace(request, completing_attempt_token_sha256="f" * 64)
        elif field == "host_outcome":
            bad = replace(request, host_outcome=AgentRunNativeOutcomeV1.HOST_FAILED)
        elif field == "envelope_bytes":
            raw = b"[]"
            bad = replace(
                request,
                envelope_bytes=raw,
                envelope_sha256=hashlib.sha256(b"dayu.agent.outcome-envelope/v1\0" + raw).hexdigest(),
            )
        elif field == "envelope_sha256":
            other = _request("G24_NORMAL_ENVELOPE")
            bad = replace(request, envelope_bytes=other.envelope_bytes, envelope_sha256=other.envelope_sha256)
        elif field == "result_schema_name":
            bad = replace(request, result_schema_name="invalid-but-nonempty")
        elif field == "result_schema_version":
            bad = replace(request, result_schema_version=2)
        elif field == "result_document_bytes":
            bad = replace(request, result_document_bytes=b"[]")
        else:
            bad = replace(request, result_document_sha256="f" * 64)
        validate_agent_run_outcome_wire_v1(bad)


@pytest.mark.parametrize("value", [None, True, "wire", AgentRunOutcomeCommitKeyV1(TenantId("tenant-a"), "f" * 64)])
def test_wrong_wire_nominal_type_is_fixed_input_error(value: AgentRunOutcomeCommitRequestV1) -> None:
    """独立参数化反例拒绝外部类型，不调用 parser 或 SQL。

    Args:
        value: 故意违反声明类型的外部值。
    Returns:
        无。
    Raises:
        AssertionError: 错误 nominal 类型进入 parser。
    """
    with pytest.raises(JobInputError, match="^AGENT_OUTCOME_WIRE_INVALID$"):
        validate_agent_run_outcome_wire_v1(value)


def test_protocol_has_exact_sync_native_signatures() -> None:
    """协议不泄漏 Session/neutral 值且恰有两个原生同步方法。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 协议字段或方法发生漂移。
    """
    names = {
        n for n, v in vars(AgentRunOutcomeStoreProtocol).items() if inspect.isfunction(v) and not n.startswith("_")
    }
    assert names == {"commit_agent_run_outcome", "read_agent_run_outcome"}
    commit = AgentRunOutcomeStoreProtocol.commit_agent_run_outcome
    read = AgentRunOutcomeStoreProtocol.read_agent_run_outcome
    assert tuple(inspect.signature(commit).parameters) == ("self", "scope", "lease", "request")
    assert get_type_hints(commit) == {
        "scope": TenantScope,
        "lease": JobLeaseHandle,
        "request": AgentRunOutcomeCommitRequestV1,
        "return": AgentRunOutcomeCommitRecordV1,
    }
    assert get_type_hints(read) == {
        "scope": TenantScope,
        "key": AgentRunOutcomeCommitKeyV1,
        "return": AgentRunOutcomeCommitRecordV1 | None,
    }
    assert not inspect.iscoroutinefunction(commit) and not inspect.iscoroutinefunction(read)


def test_real_store_owns_session_and_keeps_initial_completing_unchanged() -> None:
    """实际新 Store 方法复用根前缀/原 Session，仅非持久参数使用新 claim。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 额外连接、参数或事务顺序错误。
    """
    request = _request()
    store, factory, session, result = _harness(request)
    lease = _lease(request)
    record = store.commit_agent_run_outcome(_scope(request), lease, request)
    factory.assert_called_once_with()
    session.begin.assert_called_once_with()
    session.commit.assert_called_once_with()
    session.close.assert_called_once_with()
    session.rollback.assert_not_called()
    result.fetchmany.assert_called_once_with(2)
    calls = session.execute.call_args_list
    assert len(calls) == 3
    assert "set_config" in str(calls[0].args[0])
    assert "FOR KEY SHARE" in str(calls[1].args[0])
    query, params = calls[2].args
    assert str(query).startswith("SELECT o.tenant_id,o.sink_key_sha256,")
    assert "commit_agent_run_outcome_v1(" in str(query)
    assert len(params) == 21
    assert tuple(re.findall(r":([a-z_][a-z_0-9]*)", str(query))) == tuple(_row(request))[:-1] + (
        "authorizing_attempt_id",
        "authorizing_fence",
        "authorizing_token_sha256",
    )
    assert str(query).split(" FROM ")[0] == "SELECT " + ",".join("o." + key for key in _row(request))
    assert params["authorizing_attempt_id"] == lease.attempt_id != request.completing_attempt_id
    assert params["authorizing_fence"] == lease.fence
    assert params["authorizing_token_sha256"] == hashlib.sha256(lease.raw_token.encode("utf-8")).hexdigest()
    assert params["completing_attempt_id"] == record.completing_attempt_id == request.completing_attempt_id
    assert params["completing_attempt_token_sha256"] == request.completing_attempt_token_sha256
    assert lease.raw_token not in str(query)
    assert "committed_at" not in params
    assert isinstance(store, AgentRunOutcomeStoreProtocol)


@pytest.mark.parametrize("missing", [False, True])
def test_read_is_independent_key_only_and_none_has_no_effect(missing: bool) -> None:
    """独立 read 无需 caller E/lease；None 不触发重投或副查询。

    Args:
        missing: 合成快照是否没有记录。
    Returns:
        无。
    Raises:
        AssertionError: read 读取请求字节、发起第二查询或错误返回。
    """
    request = _request()
    store, factory, session, result = _harness(request)
    if missing:
        result.fetchmany.return_value = []
    key = AgentRunOutcomeCommitKeyV1(request.tenant_id, request.sink_key_sha256)
    record = store.read_agent_run_outcome(_scope(request), key)
    assert (record is None) == missing
    if record is not None:
        assert record.envelope_bytes == request.envelope_bytes
    factory.assert_called_once_with()
    assert len(session.execute.call_args_list) == 3
    query, params = session.execute.call_args_list[2].args
    assert "read_agent_run_outcome_v1(" in str(query)
    assert params == {"tenant_id": UUID(request.tenant_id.value), "sink_key_sha256": request.sink_key_sha256}
    session.commit.assert_called_once_with()
    session.close.assert_called_once_with()


@pytest.mark.parametrize(
    "column,replacement",
    [
        ("tenant_id", "00000000-0000-0000-0000-000000000001"),
        ("job_run_id", "00000000-0000-0000-0000-000000000002"),
        ("sink_key_sha256", UUID(int=1)),
        ("host_outcome", "INVALID"),
        ("original_invocation_attempt_fence", True),
        ("completing_attempt_fence", -1),
        ("result_schema_version", True),
        ("result_schema_version", 0),
        ("envelope_bytes", memoryview(b"[]")),
        ("result_document_bytes", bytearray(b"[]")),
        ("committed_at", None),
        ("committed_at", _NOW.replace(tzinfo=None)),
        ("envelope_sha256", "F" * 64),
        ("reserved_host_run_id", "run-other"),
        ("result_schema_name", "schema-other"),
        ("result_document_sha256", "f" * 64),
    ],
)
@pytest.mark.parametrize("operation", ["commit", "read"])
def test_hostile_persisted_scalars_roll_back_without_receipt(
    column: str,
    replacement: sql_owner._F0Scalar,
    operation: str,
) -> None:
    """driver 反例不得被宽松转换成合法记录。

    Args:
        column: 原列名。
        replacement: 故意包含超出声明类型的参数化 driver 值。
        operation: 两个真实仓储方法之一。
    Returns:
        无。
    Raises:
        AssertionError: malformed row 未回滚并关闭。
    """
    request = _request()
    store, _, session, result = _harness(request)
    bad = _row(request)
    bad[column] = replacement
    result.fetchmany.return_value = [bad]
    with pytest.raises(JobRepositoryFailureError):
        if operation == "commit":
            store.commit_agent_run_outcome(_scope(request), _lease(request), request)
        else:
            store.read_agent_run_outcome(
                _scope(request), AgentRunOutcomeCommitKeyV1(request.tenant_id, request.sink_key_sha256)
            )
    session.commit.assert_not_called()
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()


@pytest.mark.parametrize("shape", ["missing-column", "extra-column", "reordered", "two", "zero-commit"])
def test_wrong_row_shape_or_count_is_not_repaired(shape: str) -> None:
    """不 first、补字段或排序修复错误持久结果。

    Args:
        shape: 具体列集/数量反例。
    Returns:
        无。
    Raises:
        AssertionError: 坏行被当作有效原记录。
    """
    request = _request()
    store, _, session, result = _harness(request)
    row = _row(request)
    if shape == "missing-column":
        del row["envelope_bytes"]
    elif shape == "extra-column":
        row["extra"] = "forbidden"
    elif shape == "reordered":
        row = dict(reversed(tuple(row.items())))
    elif shape == "two":
        result.fetchmany.return_value = [row, row]
    else:
        result.fetchmany.return_value = []
    if shape not in ("two", "zero-commit"):
        result.fetchmany.return_value = [row]
    with pytest.raises(JobRepositoryFailureError):
        store.commit_agent_run_outcome(_scope(request), _lease(request), request)
    session.commit.assert_not_called()
    session.rollback.assert_called_once_with()


@pytest.mark.parametrize("operation", ["commit", "read"])
@pytest.mark.parametrize("phase", ["commit", "close"])
def test_commit_ack_or_postcommit_close_failure_never_returns_receipt(operation: str, phase: str) -> None:
    """原函数已返回也不能在 ACK/close 失败后返回 durable 结果。

    Args:
        operation: 两个真实仓储方法之一。
        phase: COMMIT 或之后 close 故障。
    Returns:
        无。
    Raises:
        AssertionError: 失败返回成功或重复清理。
    """
    request = _request()
    store, _, session, _ = _harness(request)
    if phase == "commit":
        session.commit.side_effect = RuntimeError("synthetic private commit diagnostic")
    else:
        session.close.side_effect = RuntimeError("synthetic private close diagnostic")
    with pytest.raises(JobRepositoryFailureError) as caught:
        if operation == "commit":
            store.commit_agent_run_outcome(_scope(request), _lease(request), request)
        else:
            store.read_agent_run_outcome(
                _scope(request), AgentRunOutcomeCommitKeyV1(request.tenant_id, request.sink_key_sha256)
            )
    assert caught.value.args == () and caught.value.__suppress_context__
    session.commit.assert_called_once_with()
    session.close.assert_called_once_with()
    assert session.rollback.call_count == (1 if phase == "commit" else 0)


@pytest.mark.parametrize("message,expected", _SAFE_CASES)
def test_closed_safe_database_diagnostics_map_exactly(message: str, expected: type[Exception]) -> None:
    """仅真实 P0001 精确 primary diagnostic 可选择固定原生异常。

    Args:
        message: 计划闭合 safe code。
        expected: 原生异常类型。
    Returns:
        无。
    Raises:
        AssertionError: 映射错误或泄漏原异常。
    """
    original = PsycopgError(
        "private diagnostic",
        info={DiagnosticField.SQLSTATE: b"P0001", DiagnosticField.MESSAGE_PRIMARY: message.encode("ascii")},
    )
    error = DBAPIError("private SQL", None, original, hide_parameters=True)
    with pytest.raises(expected) as caught:
        sql_owner._raise_safe_database_error(error)
    assert type(caught.value) is expected and caught.value.args == ()
    assert caught.value.__suppress_context__
    assert dict(_SAFE_CASES) == sql_owner._SAFE_ERROR_TYPES


@pytest.mark.parametrize(
    "state,message",
    [
        ("40001", "JOB_LEASE_LOST"),
        ("40P01", "JOB_NOT_FOUND"),
        ("57014", "AGENT_OUTCOME_INPUT_INVALID"),
        ("P0001", "AGENT_OUTCOME_INPUT_INVALID extra"),
        ("P0001", "private"),
    ],
)
def test_unknown_or_control_sqlstate_never_parses_raw_text(state: str, message: str) -> None:
    """SQLSTATE 必须匹配；错误前缀或原异常字符串不是授权来源。

    Args:
        state: 故障 SQLSTATE。
        message: primary diagnostic。
    Returns:
        无。
    Raises:
        AssertionError: 未知错误被错误分类。
    """
    original = PsycopgError(
        "JOB_LEASE_LOST",
        info={
            DiagnosticField.SQLSTATE: state.encode("ascii"),
            DiagnosticField.MESSAGE_PRIMARY: message.encode("ascii"),
        },
    )
    with pytest.raises(JobRepositoryFailureError):
        sql_owner._raise_safe_database_error(DBAPIError("private SQL", None, original, hide_parameters=True))


@pytest.mark.parametrize("fault", [JobLeaseLostError(), RuntimeError("private"), KeyboardInterrupt(), SystemExit()])
@pytest.mark.parametrize("cleanup", [None, "rollback", "close"])
def test_query_and_cleanup_failure_preserve_control_flow_or_safe_error(
    fault: BaseException, cleanup: str | None
) -> None:
    """本层资源归属不吞原控制流，未知/清理失败固定仓储错误。

    Args:
        fault: 业务查询的原异常。
        cleanup: 清理普通异常位置。
    Returns:
        无。
    Raises:
        AssertionError: 错误身份、清理次数或成功状态错误。
    """
    request = _request()
    store, _, session, _ = _harness(request)
    guc = MagicMock()
    guc.scalar.return_value = request.tenant_id.value
    root = MagicMock()
    root.scalar_one_or_none.return_value = request.tenant_id.value
    session.execute.side_effect = [guc, root, fault]
    if cleanup == "rollback":
        session.rollback.side_effect = RuntimeError("private rollback")
    elif cleanup == "close":
        session.close.side_effect = RuntimeError("private close")
    expected = (
        type(fault)
        if not isinstance(fault, Exception) or (type(fault) is JobLeaseLostError and cleanup is None)
        else JobRepositoryFailureError
    )
    with pytest.raises(expected) as caught:
        store.commit_agent_run_outcome(_scope(request), _lease(request), request)
    if not isinstance(fault, Exception) or (type(fault) is JobLeaseLostError and cleanup is None):
        assert caught.value is fault
    session.commit.assert_not_called()
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()


def test_scope_lease_and_noncanonical_pg_tenant_fail_before_factory() -> None:
    """native tenant-a 仍可构造，但 PG入口不生成替代 UUID 或借用别的 claim。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非法输入创建 Session。
    """
    request = _request()
    store, factory, _, _ = _harness(request)
    bad_lease = replace(_lease(request), job_id=UUID(int=99))
    with pytest.raises(JobInputError):
        store.commit_agent_run_outcome(_scope(request), bad_lease, request)
    with pytest.raises(JobInputError):
        store.read_agent_run_outcome(
            _scope(request), AgentRunOutcomeCommitKeyV1(TenantId("tenant-a"), request.sink_key_sha256)
        )
    native_key = AgentRunOutcomeCommitKeyV1(TenantId("tenant-a"), request.sink_key_sha256)
    native_scope = Principal(tenant_id=native_key.tenant_id, user_id="cpu").to_scope()
    with pytest.raises(JobInputError):
        store.read_agent_run_outcome(native_scope, native_key)
    factory.assert_not_called()


def test_read_two_rows_and_wrong_exact_key_fail_without_filling_from_caller() -> None:
    """读回完整记录也必须仍属请求 exact key，不能用 caller 元数据覆盖。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 返回了多行或另一个完整 key。
    """
    request = _request()
    for count in (1, 2):
        store, _, session, result = _harness(request)
        result.fetchmany.return_value = [_row(request)] * count
        key = AgentRunOutcomeCommitKeyV1(request.tenant_id, "f" * 64)
        with pytest.raises(JobRepositoryFailureError):
            store.read_agent_run_outcome(_scope(request), key)
        session.commit.assert_not_called()


def test_valid_but_different_complete_envelope_is_hostile_commit_return() -> None:
    """完整合法其他E也不能替代此次原18字段请求。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: Store只验局部摘要而漏掉请求全等。
    """
    request = _request()
    store, _, session, result = _harness(request)
    result.fetchmany.return_value = [_row(_request("G24_NORMAL_ENVELOPE"))]
    with pytest.raises(JobRepositoryFailureError):
        store.commit_agent_run_outcome(_scope(request), _lease(request), request)
    session.rollback.assert_called_once_with()


@pytest.mark.parametrize("operation", ["commit", "read"])
@pytest.mark.parametrize("phase", ["execute", "fetch"])
def test_real_query_path_maps_dbapi_error_and_rolls_back(operation: str, phase: str) -> None:
    """真实 owner 经 SQL helper 的异常出口必须保留 closed safe 分类。

    Args:
        operation: 两个真实方法之一。
        phase: execute 或结果读取阶段。
    Returns:
        无。
    Raises:
        AssertionError: 漏映射、漏 rollback 或返回了候选记录。
    """
    request = _request()
    store, _, session, result = _harness(request)
    original = PsycopgError(
        "private", info={DiagnosticField.SQLSTATE: b"P0001", DiagnosticField.MESSAGE_PRIMARY: b"JOB_LEASE_LOST"}
    )
    error = DBAPIError("private SQL", None, original, hide_parameters=True)
    if phase == "execute":
        guc = MagicMock()
        guc.scalar.return_value = request.tenant_id.value
        root = MagicMock()
        root.scalar_one_or_none.return_value = request.tenant_id.value
        session.execute.side_effect = [guc, root, error]
    else:
        result.fetchmany.side_effect = error
    with pytest.raises(JobLeaseLostError):
        if operation == "commit":
            store.commit_agent_run_outcome(_scope(request), _lease(request), request)
        else:
            store.read_agent_run_outcome(
                _scope(request), AgentRunOutcomeCommitKeyV1(request.tenant_id, request.sink_key_sha256)
            )
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()
    session.commit.assert_not_called()


def test_foreign_dbapi_origin_is_not_a_safe_code_source() -> None:
    """普通异常即使文本等于 safe code，也不被当作真实 PG diagnostic。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 解析了非 PG 原始错误文本。
    """
    with pytest.raises(JobRepositoryFailureError):
        sql_owner._raise_safe_database_error(DBAPIError(None, None, RuntimeError("JOB_LEASE_LOST")))


@pytest.mark.parametrize(
    "moment,valid",
    [
        (_NOW.astimezone(timezone(timedelta(hours=8))), True),
        (datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=14))), False),
    ],
)
def test_committed_time_preserves_instant_or_refuses_utc_overflow(moment: datetime, valid: bool) -> None:
    """真实 UTC 转换不能用本机 clock 或 naive 修复掩盖不可表示值。

    Args:
        moment: PG 合成时间值。
        valid: UTC 是否可表示。
    Returns:
        无。
    Raises:
        AssertionError: 时间改变或越界未拒绝。
    """
    row = _row(_request())
    row["committed_at"] = moment
    if valid:
        assert sql_owner.decode_agent_run_outcome_row(row).committed_at == _NOW
    else:
        with pytest.raises(JobRepositoryFailureError):
            sql_owner.decode_agent_run_outcome_row(row)


@pytest.mark.parametrize("operation", ["commit", "read"])
def test_wrong_public_dto_type_never_creates_session(operation: str) -> None:
    """两个公共入口的 nominal DTO gate 位于 factory 之前。

    Args:
        operation: 两个公开方法之一。
    Returns:
        无。
    Raises:
        AssertionError: 外部类型创建了事务。
    """
    request = _request()
    store, factory, _, _ = _harness(request)
    wrong = MagicMock()
    with pytest.raises(JobInputError):
        if operation == "commit":
            store.commit_agent_run_outcome(_scope(request), _lease(request), wrong)
        else:
            store.read_agent_run_outcome(_scope(request), wrong)
    factory.assert_not_called()


@pytest.mark.parametrize("phase", ["rollback", "close"])
def test_cleanup_control_flow_is_not_changed_to_regular_failure(phase: str) -> None:
    """查询普通失败后的清理控制流继续传播，候选记录不逃逸。

    Args:
        phase: 清理控制流位置。
    Returns:
        无。
    Raises:
        AssertionError: KeyboardInterrupt 被包装成普通错误。
    """
    request = _request()
    store, _, session, result = _harness(request)
    result.fetchmany.side_effect = RuntimeError("private")
    control = KeyboardInterrupt()
    if phase == "rollback":
        session.rollback.side_effect = control
    else:
        session.close.side_effect = control
    with pytest.raises(KeyboardInterrupt) as caught:
        store.commit_agent_run_outcome(_scope(request), _lease(request), request)
    assert caught.value is control
    session.commit.assert_not_called()


def test_self_hash_valid_arbitrary_bytes_stop_before_factory() -> None:
    """仅 C2 摘要自洽的任意字节不能越过实际 Store 的 C1 入口。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非 C1 wire 创建 Session 或执行查询。
    """
    request = _request()
    raw = b"[]"
    bad = replace(
        request,
        envelope_bytes=raw,
        envelope_sha256=hashlib.sha256(b"dayu.agent.outcome-envelope/v1\0" + raw).hexdigest(),
    )
    store, factory, _, _ = _harness(request)
    with pytest.raises(JobInputError):
        store.commit_agent_run_outcome(_scope(request), _lease(request), bad)
    factory.assert_not_called()


@pytest.mark.parametrize("operation", ["commit", "read"])
@pytest.mark.parametrize(
    "scenario",
    [
        "rollback-control-close-ordinary",
        "first-cleanup-control",
        "primary-control-close-ordinary",
        "primary-control-cleanup-controls",
        "close-control-after-ordinary",
        "all-ordinary",
    ],
)
def test_compound_query_cleanup_preserves_primary_then_first_control(operation: str, scenario: str) -> None:
    """复合 rollback/close 故障不替换原控制流或首个清理控制流。

    Args:
        operation: 两个实际 Store 入口之一。
        scenario: 有明确优先级的复合故障场景。
    Returns:
        无；任何故障均不返回候选记录。
    Raises:
        AssertionError: 控制流身份、清理次序或安全错误不符合契约。
    """
    request = _request()
    store, factory, session, result = _harness(request)
    primary: BaseException = RuntimeError("synthetic query failure")
    rollback_fault: BaseException = RuntimeError("synthetic rollback failure")
    close_fault: BaseException = RuntimeError("synthetic close failure")
    expected_control: BaseException | None = None
    if scenario == "rollback-control-close-ordinary":
        rollback_fault = KeyboardInterrupt("rollback control")
        expected_control = rollback_fault
    elif scenario == "first-cleanup-control":
        rollback_fault = KeyboardInterrupt("first cleanup control")
        close_fault = SystemExit("second cleanup control")
        expected_control = rollback_fault
    elif scenario == "primary-control-close-ordinary":
        primary = KeyboardInterrupt("primary control")
        rollback_fault = SystemExit("cleanup control")
        expected_control = primary
    elif scenario == "primary-control-cleanup-controls":
        primary = SystemExit("primary control")
        rollback_fault = KeyboardInterrupt("first cleanup control")
        close_fault = KeyboardInterrupt("second cleanup control")
        expected_control = primary
    elif scenario == "close-control-after-ordinary":
        close_fault = SystemExit("close control")
        expected_control = close_fault
    result.fetchmany.side_effect = primary
    session.rollback.side_effect = rollback_fault
    session.close.side_effect = close_fault
    returned: AgentRunOutcomeCommitRecordV1 | None = None
    with pytest.raises(BaseException) as caught:
        if operation == "commit":
            returned = store.commit_agent_run_outcome(_scope(request), _lease(request), request)
        else:
            returned = store.read_agent_run_outcome(
                _scope(request), AgentRunOutcomeCommitKeyV1(request.tenant_id, request.sink_key_sha256)
            )
    assert returned is None
    if expected_control is not None:
        assert caught.value is expected_control
    else:
        assert type(caught.value) is JobRepositoryFailureError
        assert caught.value.args == () and caught.value.__suppress_context__
    factory.assert_called_once_with()
    session.commit.assert_not_called()
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()
    assert session.method_calls[-2:] == [call.rollback(), call.close()]


@pytest.mark.parametrize("operation", ["commit", "read"])
@pytest.mark.parametrize(
    "scenario",
    [
        "commit-control-close-ordinary",
        "commit-control-cleanup-controls",
        "rollback-control-close-ordinary",
        "first-cleanup-control",
    ],
)
def test_compound_finish_preserves_controls_and_attempts_required_cleanup_once(operation: str, scenario: str) -> None:
    """COMMIT 主控制流和清理控制流不能被后续普通错误遮盖。

    Args:
        operation: 两个实际 Store 入口之一。
        scenario: COMMIT失败后复合清理场景。
    Returns:
        无；COMMIT状态未知时不返回原记录或 None。
    Raises:
        AssertionError: 取消被替换、漏清理、重复清理或返回了记录。
    """
    request = _request()
    store, factory, session, _ = _harness(request)
    primary: BaseException = RuntimeError("synthetic commit ACK failure")
    rollback_fault: BaseException = RuntimeError("synthetic rollback failure")
    close_fault: BaseException = RuntimeError("synthetic close failure")
    if scenario == "commit-control-close-ordinary":
        primary = KeyboardInterrupt("commit control")
        expected_control = primary
    elif scenario == "commit-control-cleanup-controls":
        primary = SystemExit("commit control")
        rollback_fault = KeyboardInterrupt("rollback control")
        close_fault = KeyboardInterrupt("close control")
        expected_control = primary
    elif scenario == "rollback-control-close-ordinary":
        rollback_fault = KeyboardInterrupt("rollback control")
        expected_control = rollback_fault
    else:
        rollback_fault = SystemExit("first cleanup control")
        close_fault = KeyboardInterrupt("second cleanup control")
        expected_control = rollback_fault
    session.commit.side_effect = primary
    session.rollback.side_effect = rollback_fault
    session.close.side_effect = close_fault
    returned: AgentRunOutcomeCommitRecordV1 | None = None
    with pytest.raises(BaseException) as caught:
        if operation == "commit":
            returned = store.commit_agent_run_outcome(_scope(request), _lease(request), request)
        else:
            returned = store.read_agent_run_outcome(
                _scope(request), AgentRunOutcomeCommitKeyV1(request.tenant_id, request.sink_key_sha256)
            )
    assert returned is None and caught.value is expected_control
    factory.assert_called_once_with()
    session.commit.assert_called_once_with()
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()
    assert session.method_calls[-3:] == [call.commit(), call.rollback(), call.close()]


def _alternate_selfconsistent_result_tuple(request: AgentRunOutcomeCommitRequestV1) -> AgentRunOutcomeCommitRequestV1:
    """更换四个 result 成员并按原 C2 规则重算摘要，保留冻结 E。

    Args:
        request: 原 G08 请求。
    Returns:
        通过 C2 本地校验但与冻结 E 承诺的 result 不同的请求。
    Raises:
        JobInputError: 测试向量没有保持 C2 摘要自洽。
    """
    other = _request("G24_NORMAL_ENVELOPE")
    alternate_version = 2
    preimage = json.dumps(
        {
            "schema_name": other.result_schema_name,
            "schema_version": alternate_version,
            "canonical_bytes": base64.b64encode(other.result_document_bytes).decode("ascii"),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    digest = hashlib.sha256(b"dayu.agent.outcome-document/v1\0" + preimage).hexdigest()
    return replace(
        request,
        result_schema_name=other.result_schema_name,
        result_schema_version=alternate_version,
        result_document_bytes=other.result_document_bytes,
        result_document_sha256=digest,
    )


def test_selfconsistent_result_tuple_still_must_match_unchanged_frozen_envelope() -> None:
    """摘要自洽不能替代跨 E 的 schema/version/原文档/hash 全部对应。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 仅 C2 自洽的替换文档进入实际 SQL 路径。
    """
    original = _request()
    alternate = _alternate_selfconsistent_result_tuple(original)
    AgentRunOutcomeCommitRequestV1.__post_init__(alternate)
    assert alternate.envelope_bytes == original.envelope_bytes
    assert alternate.envelope_sha256 == original.envelope_sha256
    assert alternate.result_schema_name != original.result_schema_name
    assert alternate.result_schema_version != original.result_schema_version
    assert alternate.result_document_bytes != original.result_document_bytes
    assert alternate.result_document_sha256 != original.result_document_sha256
    with pytest.raises(JobInputError, match="^AGENT_OUTCOME_WIRE_INVALID$"):
        validate_agent_run_outcome_wire_v1(alternate)
    store, factory, _, _ = _harness(original)
    with pytest.raises(JobInputError, match="^AGENT_OUTCOME_WIRE_INVALID$"):
        store.commit_agent_run_outcome(_scope(original), _lease(original), alternate)
    factory.assert_not_called()


@pytest.mark.parametrize("operation", ["commit", "read"])
def test_selfconsistent_persisted_result_tuple_mismatch_rolls_back_without_receipt(operation: str) -> None:
    """原十九列即使本地摘要自洽，也必须与同一冻结 E 的文档相等。

    Args:
        operation: 两个实际 Store 入口之一。
    Returns:
        无。
    Raises:
        AssertionError: 持久行的替换 result 四元组逃过跨 E 校验。
    """
    original = _request()
    alternate = _alternate_selfconsistent_result_tuple(original)
    AgentRunOutcomeCommitRequestV1.__post_init__(alternate)
    valid_record = sql_owner.decode_agent_run_outcome_row(_row(original))
    alternate_record = replace(
        valid_record,
        result_schema_name=alternate.result_schema_name,
        result_schema_version=alternate.result_schema_version,
        result_document_bytes=alternate.result_document_bytes,
        result_document_sha256=alternate.result_document_sha256,
    )
    AgentRunOutcomeCommitRecordV1.__post_init__(alternate_record)
    with pytest.raises(JobRepositoryFailureError):
        sql_owner.decode_agent_run_outcome_row(_row(alternate))
    store, _, session, result = _harness(original)
    result.fetchmany.return_value = [_row(alternate)]
    returned: AgentRunOutcomeCommitRecordV1 | None = None
    with pytest.raises(JobRepositoryFailureError):
        if operation == "commit":
            returned = store.commit_agent_run_outcome(_scope(original), _lease(original), original)
        else:
            returned = store.read_agent_run_outcome(
                _scope(original), AgentRunOutcomeCommitKeyV1(original.tenant_id, original.sink_key_sha256)
            )
    assert returned is None
    session.commit.assert_not_called()
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()


def test_native_and_neutral_outcome_values_are_the_same_closed_seven() -> None:
    """实际原生与中立七值均可双向构造，不只经过两个 golden outcome。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一侧取值增加、删除或改变。
    """
    native_values = {member.value for member in AgentRunNativeOutcomeV1}
    neutral_values = {member.value for member in HostInvocationOutcomeV1}
    assert len(native_values) == len(neutral_values) == 7
    assert native_values == neutral_values
    for member in HostInvocationOutcomeV1:
        assert AgentRunNativeOutcomeV1(member.value).value == member.value
    for native in AgentRunNativeOutcomeV1:
        assert HostInvocationOutcomeV1(native.value).value == native.value
