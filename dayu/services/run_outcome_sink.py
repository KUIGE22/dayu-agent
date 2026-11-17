"""把 Host 的中立结果信封交给原 O01 仓储，并从持久行构造中立回执。"""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID

from dayu.contracts.agent_execution import (
    RunOutcomeEnvelopeV1,
    RunOutcomeSinkReceiptV1,
    SinkKeyInputV1,
    encode_run_outcome_envelope_v1,
    hash_sink_key_input_v1,
    parse_run_outcome_envelope_v1,
    validate_run_outcome_sink_receipt_v1,
)
from dayu.investment.domain.agent_jobs import validate_agent_run_outcome_wire_v1
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AgentRunNativeOutcomeV1,
    AgentRunOutcomeCommitKeyV1,
    AgentRunOutcomeCommitRecordV1,
    AgentRunOutcomeCommitRequestV1,
    JobCorrelationInvariantError,
    JobLeaseHandle,
    JobRepositoryFailureError,
)
from dayu.investment.storage.protocols import AgentRunOutcomeStoreProtocol

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MICROSECOND = timedelta(microseconds=1)
_SCOPE_MISMATCH = "AGENT_OUTCOME_SINK_SCOPE_MISMATCH"
_RECORD_MISMATCH = "AGENT_OUTCOME_SINK_RECORD_MISMATCH"


class AgentRunOutcomeSink:
    """JobService 可绑定给单一预留运行的 O01 结果收件方。"""

    def __init__(
        self, store: AgentRunOutcomeStoreProtocol, scope: TenantScope, lease: JobLeaseHandle, identity: SinkKeyInputV1,
    ) -> None:
        """绑定仓储、可信租户、当前 lease 和原运行身份。租户或 Job 绑定不符时抛 ValueError。"""
        sink_key = hash_sink_key_input_v1(identity)
        if (
            type(lease) is not JobLeaseHandle or lease.tenant_id != scope.tenant_id
            or UUID(scope.tenant_id.value) != identity.tenant_id or lease.job_id != identity.job_run_id
        ):
            raise ValueError(_SCOPE_MISMATCH)
        self._store = store
        self._scope = scope
        self._lease = lease
        self._identity = identity
        self._key = AgentRunOutcomeCommitKeyV1(scope.tenant_id, sink_key)

    async def commit(self, envelope: RunOutcomeEnvelopeV1) -> RunOutcomeSinkReceiptV1:
        """提交冻结的 Host 信封并返回原 O01 回执。绑定不符或不能确认提交时传播原异常。

        取消时先等待已发起的数据库事务退出，再传播最早的取消。
        """
        task = asyncio.create_task(asyncio.to_thread(self._commit, envelope))
        cancellation: asyncio.CancelledError | None = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as error:
                cancellation = cancellation or error
            except Exception:
                if cancellation is None:
                    raise
        if cancellation is not None:
            if not task.cancelled():
                task.exception()
            raise cancellation
        return task.result()

    async def readback(self, sink_key_sha256: str) -> RunOutcomeSinkReceiptV1 | None:
        """参数为绑定的收件键。返回原持久回执或当前快照缺失，读失败原样传播。"""
        if sink_key_sha256 != self._key.sink_key_sha256:
            raise ValueError(_SCOPE_MISMATCH)
        return await asyncio.to_thread(self._readback)

    def _check_binding(self, envelope: RunOutcomeEnvelopeV1) -> None:
        """核对中立信封与构造期绑定的运行。类型、原身份或收件键不匹配时抛 ValueError。"""
        if type(envelope) is not RunOutcomeEnvelopeV1 or (
            envelope.tenant_id, envelope.job_run_id, envelope.correlation_id,
            envelope.reserved_host_run_id, envelope.sink_key_sha256,
        ) != (
            self._identity.tenant_id, self._identity.job_run_id, self._identity.correlation_id,
            self._identity.reserved_host_run_id, self._key.sink_key_sha256,
        ):
            raise ValueError(_SCOPE_MISMATCH)

    def _commit(self, envelope: RunOutcomeEnvelopeV1) -> RunOutcomeSinkReceiptV1:
        """从原信封组装 O01，提交结果不明时按同一键读回。身份、内容或持久化失败时抛异常。"""
        self._check_binding(envelope)
        request = AgentRunOutcomeCommitRequestV1(
            tenant_id=self._scope.tenant_id,
            sink_key_sha256=envelope.sink_key_sha256,
            job_run_id=envelope.job_run_id,
            correlation_id=envelope.correlation_id,
            reserved_host_run_id=envelope.reserved_host_run_id,
            original_invocation_attempt_id=envelope.original_attempt_id,
            original_invocation_attempt_fence=envelope.original_fence,
            original_invocation_attempt_token_sha256=envelope.original_token_sha256,
            completing_attempt_id=envelope.initial_completing_attempt_id,
            completing_attempt_fence=envelope.initial_completing_fence,
            completing_attempt_token_sha256=envelope.initial_completing_token_sha256,
            host_outcome=AgentRunNativeOutcomeV1(envelope.host_invocation_outcome.value),
            envelope_bytes=encode_run_outcome_envelope_v1(envelope),
            envelope_sha256=envelope.envelope_sha256,
            result_schema_name=envelope.result_schema_name,
            result_schema_version=envelope.result_schema_version,
            result_document_bytes=envelope.result_canonical_bytes,
            result_document_sha256=envelope.result_sha256,
        )
        try:
            record = self._store.commit_agent_run_outcome(self._scope, self._lease, request)
        except JobRepositoryFailureError:
            record = self._store.read_agent_run_outcome(self._scope, self._key)
            if record is None:
                raise
        if record.envelope_bytes != request.envelope_bytes:
            raise JobCorrelationInvariantError(_RECORD_MISMATCH)
        return self._receipt(record)

    def _readback(self) -> RunOutcomeSinkReceiptV1 | None:
        """读取原 O01 记录。返回绑定回执或快照缺失，数据库异常向调用方传播。"""
        record = self._store.read_agent_run_outcome(self._scope, self._key)
        return None if record is None else self._receipt(record)

    def _receipt(self, record: AgentRunOutcomeCommitRecordV1) -> RunOutcomeSinkReceiptV1:
        """从原 O01 行映射回执。记录与 C1、运行绑定或原时间不一致时抛异常。"""
        validate_agent_run_outcome_wire_v1(record)
        envelope = parse_run_outcome_envelope_v1(record.envelope_bytes)
        self._check_binding(envelope)
        committed_at = (record.committed_at - _EPOCH) // _MICROSECOND
        receipt = RunOutcomeSinkReceiptV1(
            schema_version=1,
            tenant_id=UUID(record.tenant_id.value),
            sink_key_sha256=record.sink_key_sha256,
            envelope_sha256=record.envelope_sha256,
            result_schema_name=record.result_schema_name,
            result_schema_version=record.result_schema_version,
            result_sha256=record.result_document_sha256,
            job_run_id=record.job_run_id,
            correlation_id=record.correlation_id,
            reserved_host_run_id=record.reserved_host_run_id,
            original_attempt_id=record.original_invocation_attempt_id,
            original_fence=record.original_invocation_attempt_fence,
            initial_completing_attempt_id=record.completing_attempt_id,
            initial_completing_fence=record.completing_attempt_fence,
            host_invocation_outcome=envelope.host_invocation_outcome,
            commit_ordinal=envelope.terminal_ordinal,
            committed_at_utc_us=committed_at,
        )
        validate_run_outcome_sink_receipt_v1(receipt, envelope, expected_committed_at_utc_us=committed_at)
        return receipt
