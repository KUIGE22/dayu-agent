"""验证 O01 中立收件方的提交不明和取消边界。"""

import asyncio
from threading import Event
from unittest.mock import Mock

import pytest

from dayu.contracts.agent_execution import RunOutcomeEnvelopeV1, SinkKeyInputV1, parse_run_outcome_envelope_v1
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AgentRunOutcomeCommitRecordV1,
    AgentRunOutcomeCommitRequestV1,
    JobLeaseHandle,
    JobRepositoryFailureError,
)
from dayu.investment.storage.postgres_agent_outcomes import decode_agent_run_outcome_row
from dayu.investment.storage.protocols import AgentRunOutcomeStoreProtocol
from dayu.services.run_outcome_sink import AgentRunOutcomeSink
from tests.investment.test_agent_run_outcome_storage_contract import _lease, _request, _row, _scope

pytestmark = pytest.mark.unit


def _make_sink(store: AgentRunOutcomeStoreProtocol, request: AgentRunOutcomeCommitRequestV1) -> tuple[
    AgentRunOutcomeSink, RunOutcomeEnvelopeV1,
]:
    """从确定性信封和当前 lease 绑定收件方。见证失配时抛异常。"""
    envelope = parse_run_outcome_envelope_v1(request.envelope_bytes)
    identity = SinkKeyInputV1(1, envelope.tenant_id, envelope.job_run_id, envelope.correlation_id, envelope.reserved_host_run_id)
    return AgentRunOutcomeSink(store, _scope(request), _lease(request), identity), envelope


def test_unknown_commit_with_no_visible_record_does_not_write_again() -> None:
    """提交不明且当前快照缺失时保留失败，强制核对调用次数。"""
    request = _request("G24_NORMAL_ENVELOPE")
    store = Mock(spec=AgentRunOutcomeStoreProtocol)
    error = JobRepositoryFailureError("synthetic commit response lost before visibility")
    store.commit_agent_run_outcome.side_effect = error
    store.read_agent_run_outcome.return_value = None
    sink, envelope = _make_sink(store, request)

    with pytest.raises(JobRepositoryFailureError) as raised:
        asyncio.run(sink.commit(envelope))
    assert raised.value is error
    store.commit_agent_run_outcome.assert_called_once_with(_scope(request), _lease(request), request)
    store.read_agent_run_outcome.assert_called_once()


@pytest.mark.asyncio
async def test_cancelled_sink_waits_for_owned_commit_to_exit() -> None:
    """取消协程时不遗留仍运行的提交线程。lease、信封或退出顺序失配时抛断言。"""
    request = _request("G24_NORMAL_ENVELOPE")
    store = Mock(spec=AgentRunOutcomeStoreProtocol)
    record = decode_agent_run_outcome_row(_row(request))
    started, release, finished = Event(), Event(), Event()

    def commit(
        scope: TenantScope, lease: JobLeaseHandle, original: AgentRunOutcomeCommitRequestV1,
    ) -> AgentRunOutcomeCommitRecordV1:
        """模拟已进入的提交边界。等候测试释放，再返回固定记录，超时或身份不一致时抛断言。"""
        try:
            assert (scope, lease, original) == (_scope(request), _lease(request), request)
            started.set()
            assert release.wait(timeout=5)
            return record
        finally:
            finished.set()

    store.commit_agent_run_outcome.side_effect = commit
    sink, envelope = _make_sink(store, request)
    task = asyncio.create_task(sink.commit(envelope))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done() and not finished.is_set()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5)
    assert finished.is_set()
    store.commit_agent_run_outcome.assert_called_once()
    store.read_agent_run_outcome.assert_not_called()
