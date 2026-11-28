"""验收独占 PostgreSQL 的原 O20 发行、提交恢复与边界。"""

from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps as _dump_json
from pathlib import Path
from queue import Queue
from secrets import token_hex
from threading import Event
from time import monotonic, sleep
from typing import Never, TypeVar
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool, PoolProxiedConnection
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR,
    JobCancellationRequest,
    JobClaim,
    JobCorrelationInvariantError,
    JobDeadlineExceededError,
    JobEnqueueRequest,
    JobLeaseLostError,
    JobRepositoryFailureError,
    JobState,
    JobStateConflictError,
)
from dayu.investment.storage import postgres_jobs as jobs
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.protocols import (
    BoundAgentSendAuthorityStoreRequestV1,
    ProviderSendAuthorityStoreResultV1,
    _canonical_frame_v1,
    verify_bound_agent_send_authority_request_fingerprint_v1,
    verify_provider_send_authority_fingerprint_v1,
)
from dayu.services.shadow_research_continuation import research_continuation_payload
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_no_send_cost as no_send
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar as RowValue
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_research_claim,
    install_fixture_research_routines,
    reserve_research_claim,
    seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    _assume_app_role,
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import install_research_owner_coinstall_fixture
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture
from tests.investment.test_agent_execution_outcome_contract import _C1_H4_EXTERNAL

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o20-issue-send-authority.sql"
_SQL_SHA256 = "4c5a285a932e64377ac7520332f0d615439bfda86711a84c56052940e7f52d84"
_ENTRY_NAME = "issue_bound_agent_send_authority_v1"
_SIGNATURE = f"dayu_platform.{_ENTRY_NAME}(uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text)"
_REQUEST_NAME = "bound_agent_send_authority_request_encoder_v1"
_AUTHORITY_NAME = "provider_send_authority_encoder_v1"
_ISSUE = jobs._SEND_AUTHORITY_ENTRY
_FRAME = text("SELECT dayu_platform.canonical_frame_v1(CAST(:value AS bytea))")
_REQUEST_FRAME = text(f"""
    SELECT dayu_platform.{_REQUEST_NAME}(
        CAST(:tenant_id AS text),CAST(:job_run_id AS uuid),CAST(:attempt_id AS uuid),
        CAST(:lease_fence AS bigint),CAST(:lease_token_sha256 AS text),CAST(:schema_version AS integer),
        CAST(:correlation_id AS uuid),CAST(:reserved_host_run_id AS text),CAST(:invocation_id AS uuid),
        CAST(:invocation_version AS bigint),CAST(:sink_key_sha256 AS text),CAST(:binding_fingerprint AS text),
        CAST(:host_timeout_ms AS bigint))
""")
_AUTHORITY_FRAME = text(f"""
    SELECT dayu_platform.{_AUTHORITY_NAME}(
        CAST(:request_fingerprint AS text),CAST(:schema_version AS integer),CAST(:correlation_id AS uuid),
        CAST(:reserved_host_run_id AS text),CAST(:send_authority_id AS uuid),CAST(:send_authority_fence AS bigint),
        CAST(:expires_us AS bigint),CAST(:start_dispatch_version AS bigint),CAST(:sink_key_sha256 AS text),
        CAST(:binding_fingerprint AS text),CAST(:issued_us AS bigint))
""")
_BOUND = b"synthetic O20 fixture BOUND event0"
_FINGERPRINT_MISMATCH = "JOB_CORRELATION_REQUEST_FINGERPRINT_MISMATCH"
_LINEAGE_INVALID = "AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID"
_ISSUE_TABLES = ("agent_run_correlations", "agent_research_invocations", "agent_research_invocation_events")
_PROTECTED_TABLES = tuple(dict.fromkeys((*no_send._SOURCE_TABLES, *writers._TABLES, "job_events", "job_attempt_receipts")))
_AUTHORITY_FIELDS = (
    "send_authority_id", "send_authority_fence", "send_authority_issued_at", "send_authority_expires_at",
    "send_authority_request_fingerprint", "send_authority_fingerprint",
)
_SQL_FIELDS = (
    "schema_version", "correlation_id", "reserved_host_run_id", "send_authority_id",
    "send_authority_fence", "send_authority_issued_at", "send_authority_expires_at",
    "send_authority_request_fingerprint", "start_dispatch_version", "sink_key_sha256",
    "binding_fingerprint", "send_authority_fingerprint",
)
_SQL_INPUTS = (
    "tenant_id", "job_run_id", "attempt_id", "lease_fence", "lease_token_sha256", "schema_version",
    "correlation_id", "reserved_host_run_id", "invocation_id", "invocation_version", "sink_key_sha256",
    "binding_fingerprint", "host_timeout_ms", "request_fingerprint",
)
_NO_DML_ROLES = ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor")
_ACK_LOST = "synthetic O20 COMMIT acknowledgement lost"
_SHORT_WAIT_SECONDS = 8
_DECOMPOSED_RUN = "synthetic-o20-e\u0301"


@dataclass(frozen=True)
class _IssueCase:
    """保留原隔离租户、JobClaim 及 Q12/ARC/Q29 完整定位键。"""

    tenant: UUID
    scope: TenantScope
    claim: JobClaim
    unit: Row
    arc: Row
    invocation: Row
    request: BoundAgentSendAuthorityStoreRequestV1


@dataclass(frozen=True)
class _IssuedRows:
    """同一只读截面中的完整 ARC、Q29 及两个 Q30 原行。"""

    arc: Row
    invocation: Row
    events: tuple[Row, ...]


def _install_predecessors(admin: Engine) -> None:
    """按已冻结 NO_SEND fixture 原顺序安装 O20 的合成前驱。

    Args:
        admin: 新隔离数据库的管理连接。
    Returns:
        无。
    Raises:
        AssertionError: 归档源或已安装前驱失配。
        DBAPIError: 安装事务被数据库拒绝。
    """
    system.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as conn:
        install_fixture_research_routines(conn)
        install_research_owner_coinstall_fixture(conn)
        billing.install_sent_cost_fixture(conn)


def _install_issuer(admin: Engine, *, original_writers: bool = True) -> None:
    """在精确前驱齐备后安装候选文件。

    Args:
        admin: 已装原守卫的隔离库。
        original_writers: 先装原 O20/O32，否则复用同一库已安装版本。
    Returns:
        无。
    Raises:
        DBAPIError: 目录、角色或前驱不合法。
    """
    with admin.begin() as conn:
        if original_writers:
            no_send.install_no_send_writers(conn)
        conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA256).decode(), execution_options=archive._NO_PARAMETERS)


def _seed_case(
    admin: Engine, app: Engine, *, timeout_ms: int = 5_000, bounded_lease: bool = False,
    deadline_seconds: int = 120, seed_bound: bool = True, seed_hold: bool = True, legacy: bool = False,
    later_history: bool = False, seed_research_source: Callable[[Connection, Row, Row], None] | None = None,
    open_portfolio: Callable[[Connection, Row], tuple[Row, Row]] | None = None, existing_tenant: UUID | None = None,
) -> _IssueCase:
    """从原真实租户 Job/ARC 生成合成 BOUND 前驱和真领取。

    Args:
        admin: 隔离管理引擎。
        app: 原受限应用引擎。
        timeout_ms: 原发行申请的宿主超时。
        bounded_lease: 使用原策略准入的 30 秒续接描述符构造合成前驱。
        deadline_seconds: 从服务器读取的原任务截止间隔。
        seed_bound: 是否准备原 BOUND 事件0。
        seed_hold: 是否准备原 HOLD 分录。
        legacy: 保留不活动的合成历史 ARC 初始形状。
        later_history: 保留可验证的真实后继尝试。
        seed_research_source: 在绑定前补齐同一单元的合成研究来源。
        open_portfolio: 可选原生开仓写入器。
        existing_tenant: 在既有租户下建立独立实验。
    Returns:
        保存了真实领取的发行测试场景。
    Raises:
        AssertionError: 任一原始前驱、物理形状或实际领取不正确。
    """
    portfolio, opening = genesis._parents_and_genesis(admin, existing_tenant=existing_tenant)
    tenant = portfolio["tenant_id"]
    assert type(tenant) is UUID
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        if open_portfolio is None:
            genesis._insert(conn, genesis._RECEIPT, opening)
        else:
            portfolio, _ = open_portfolio(conn, portfolio)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
        if seed_research_source is not None:
            seed_research_source(conn, portfolio, unit)
        phase._set_batch_phase(conn, unit, "FROZEN")
    return _bind_issue_case(
        admin, app, unit, timeout_ms=timeout_ms, bounded_lease=bounded_lease,
        deadline_seconds=deadline_seconds, seed_bound=seed_bound, seed_hold=seed_hold,
        legacy=legacy, later_history=later_history,
    )


def _bind_issue_case(
    admin: Engine, app: Engine, unit: Row, *, timeout_ms: int = 5_000, bounded_lease: bool = False,
    deadline_seconds: int = 120, seed_bound: bool = True, seed_hold: bool = True, legacy: bool = False,
    later_history: bool = False,
) -> _IssueCase:
    """参数为隔离引擎、原单元与租约/绑定选项；返回原研究 Job 的签发申请；构造或谱系失配时抛异常。"""
    tenant = unit["tenant_id"]
    assert isinstance(tenant, UUID)
    if bounded_lease:
        # 仅用已准入的原描述符取得短租约和历史尝试。测试不运行续接 worker。
        synthetic_source = uuid4()
        now = _pg_clock(admin)
        payload = research_continuation_payload(synthetic_source)
        scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-o20").to_scope()
        store = jobs.PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True)
        queued = store.enqueue(scope, JobEnqueueRequest(
            SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR, f"shadow-research-continuation:{synthetic_source}", payload,
            now - timedelta(seconds=1), now + timedelta(seconds=deadline_seconds),
        ))
        claim = store.claim(scope, "synthetic-o20")
        assert claim is not None and claim.job_id == queued.job_id and claim.payload == payload
        assert claim.lease.expires_at - claim.lease.acquired_at == timedelta(seconds=30)
    else:
        scope, claim = enqueue_research_claim(admin, app, unit, deadline_after=timedelta(seconds=deadline_seconds))
    store = jobs.PostgresJobStore(create_platform_session_factory(app))
    with pytest.raises(DBAPIError) as raw_denied:
        store.reserve_agent_run_correlation(scope, claim.lease)
    assert isinstance(raw_cause := raw_denied.value.orig, PsycopgError) and raw_cause.sqlstate == "42501"
    if later_history:
        assert bounded_lease
        arc = _retain_original_history(admin, app, scope, claim)
    else:
        arc = reserve_research_claim(app, scope, claim)
    if legacy:
        # 正常原夹具使用候选前的 reserve 创建真实 ARC。此负例在 Q29 引用前种下原允许的 inactive 历史形状。
        with admin.begin() as conn:
            b1._set_tenant(conn, tenant)
            discarded = conn.execute(text("""
                DELETE FROM dayu_platform.agent_run_correlations WHERE (tenant_id,id)=(:tenant_id,:id)
                RETURNING *
            """), arc).mappings().one()
            legacy_arc = {
                **discarded,
                "send_authority_state": "LEGACY_READBACK_ONLY",
                "invocation_authority_slot_active": False,
                "invocation_authority_slot_fingerprint": None,
            }
            inserted = conn.execute(text("""
                INSERT INTO dayu_platform.agent_run_correlations
                SELECT (jsonb_populate_record(NULL::dayu_platform.agent_run_correlations,CAST(:wire AS jsonb))).*
                RETURNING *
            """), {"wire": _dump_json(legacy_arc, default=str)}).mappings().one()
            assert dict(inserted) == legacy_arc
    with admin.begin() as conn:
        b1._set_tenant(conn, tenant)
        invocation = seed_bound_research_invocation(conn, unit, arc, guarded_hold=True)
        if seed_hold:
            writers._record_initial_hold(conn, invocation)
    if seed_bound:
        with admin.begin() as conn:
            b1._set_tenant(conn, tenant)
            bound = conn.execute(text("""
                INSERT INTO dayu_platform.agent_research_invocation_events
                VALUES (:tenant_id,:invocation_id,:invocation_version,:intent_sha256,0,'BOUND',:event_bytes,
                        encode(sha256(CAST(:event_bytes AS bytea)),'hex'),:created_at)
                RETURNING event_ordinal,event_kind,event_sha256
            """), {**invocation, "event_bytes": _BOUND}).one()
            assert bound == (0, "BOUND", sha256(_BOUND).hexdigest())
    assert type(correlation := arc["id"]) is UUID and type(run := arc["reserved_host_run_id"]) is str
    assert type(invocation_id := invocation["invocation_id"]) is UUID and type(version := invocation["invocation_version"]) is int
    assert type(sink := invocation["sink_key_sha256"]) is str and type(binding := invocation["binding_fingerprint"]) is str
    case = _IssueCase(tenant, scope, claim, unit, arc, invocation, BoundAgentSendAuthorityStoreRequestV1(
        1, correlation, run, invocation_id, version, sink, binding, timeout_ms,
    ))
    retained = _read_rows(admin, case)
    assert (len(retained.arc), len(retained.invocation), len(retained.events)) == (26, 59, int(seed_bound))
    assert retained.invocation == invocation
    assert retained.arc["send_authority_state"] == ("LEGACY_READBACK_ONLY" if legacy else "UNISSUED")
    if seed_bound:
        assert retained.events[0]["event_bytes"] == _BOUND and retained.events[0]["occurred_at"] == invocation["created_at"]
    return case



def _retain_original_history(admin: Engine, app: Engine, scope: TenantScope, claim: JobClaim) -> Row:
    """从真实旧租约和当前后继领取生成历史父证据，保留原 guard。

    Args:
        admin: 独立管理引擎，拥有合成前驱装配。
        app: 实际执行领取和恢复的原应用引擎。
        scope: 原租户范围。
        claim: 先前实际领取的原句柄。
    Returns:
        已提交且物理形状与原 reserve 回执相同的历史 ARC 行。
    Raises:
        AssertionError: 原 reserve、自然过期、恢复或后继领取失配。
    """
    tenant = UUID(scope.tenant_id.value)
    arguments = {"tenant": tenant, "job": claim.job_id, "attempt": claim.attempt_id,
                 "fence": claim.lease.fence, "token": sha256(claim.lease.raw_token.encode()).hexdigest()}
    # 在原 lease 仍有效时使用 v2 取得合法历史形状，回滚以便原通用队列回收真实租约。
    with app.connect() as conn:
        transaction = conn.begin()
        b1._set_tenant(conn, tenant)
        reserved = conn.execute(text(b1._RESERVE), arguments).mappings().one()
        assert reserved["result_kind"] == "CREATED"
        assert isinstance(transaction_now := reserved["transaction_now"], datetime) and transaction_now.utcoffset() is not None
        assert isinstance(database_now := reserved["database_now"], datetime) and database_now.utcoffset() is not None
        assert database_now >= transaction_now
        arc = {name: reserved[name] for name in b1._COLUMNS}
        transaction.rollback()
    _wait_clock(admin, claim.lease.expires_at)
    store = jobs.PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True)
    recovered, = store.recover(scope)
    assert (recovered.job_id, recovered.attempt_id) == (claim.job_id, claim.attempt_id)
    assert isinstance(next_at := recovered.next_available_at, datetime)
    _wait_clock(admin, next_at)
    current = store.claim(scope, "synthetic-o20-next-attempt")
    assert current is not None and current.job_id == claim.job_id and current.attempt_number == claim.attempt_number + 1
    assert (current.attempt_id, current.lease.fence) != (claim.attempt_id, claim.lease.fence)
    with admin.begin() as conn:
        b1._set_tenant(conn, tenant)
        historical = conn.execute(text("""
            INSERT INTO dayu_platform.agent_run_correlations
            SELECT (jsonb_populate_record(NULL::dayu_platform.agent_run_correlations,CAST(:wire AS jsonb))).*
            RETURNING *
        """), {"wire": _dump_json(arc, default=str)}).mappings().one()
        assert dict(historical) == arc
    return arc


def _pg_clock(engine: Engine) -> datetime:
    """读取独立 PostgreSQL 墙钟。

    Args:
        engine: 隔离库管理引擎。
    Returns:
        当前数据库带时区时间。
    Raises:
        AssertionError: 源时间类型错误。
    """
    with engine.connect() as conn:
        value = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert type(value) is datetime and value.utcoffset() is not None
    return value


def _params(case: _IssueCase, request: BoundAgentSendAuthorityStoreRequestV1 | None = None) -> Row:
    """从真实领取重建原 SQL 参数，原明文令牌仅用于本地 SHA。

    Args:
        case: 原领取和绑定。
        request: 可独立变更的测试请求。
    Returns:
        精确十四字段输入。
    Raises:
        JobCorrelationInvariantError: 输入不满足原仓储合同。
    """
    request = case.request if request is None else request
    lease = case.claim.lease
    return dict(zip(_SQL_INPUTS, (
        case.tenant, lease.job_id, lease.attempt_id, lease.fence, sha256(lease.raw_token.encode()).hexdigest(),
        request.schema_version, request.correlation_id, request.reserved_host_run_id, request.invocation_id,
        request.invocation_version, request.sink_key_sha256, request.binding_fingerprint, request.host_timeout_ms,
        verify_bound_agent_send_authority_request_fingerprint_v1(case.scope, lease, request),
    ), strict=True))


def _read_rows(admin: Engine, case: _IssueCase) -> _IssuedRows:
    """在独立原生 RR READ ONLY 事务读取完整发行行。

    Args:
        admin: 隔离管理引擎。
        case: 精确租户和调用键。
    Returns:
        所有发行相关的实际行。
    Raises:
        AssertionError: 事务边界、唯一性或字段不符。
    """
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
        b1._set_tenant(observer, case.tenant)
        arc = observer.execute(text("""
            SELECT * FROM dayu_platform.agent_run_correlations
            WHERE (tenant_id,job_run_id,id)=(:tenant_id,:job_run_id,:correlation_id)
        """), case.invocation).mappings().one()
        invocation = observer.execute(text("""
            SELECT * FROM dayu_platform.agent_research_invocations
            WHERE (tenant_id,invocation_id,invocation_version,intent_sha256)
                =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
        """), case.invocation).mappings().one()
        events = observer.execute(text("""
            SELECT * FROM dayu_platform.agent_research_invocation_events
            WHERE (tenant_id,invocation_id,invocation_version,intent_sha256)
                =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256) ORDER BY event_ordinal
        """), case.invocation).mappings()
        return _IssuedRows(dict(arc), dict(invocation), tuple(dict(row) for row in events))


def _snapshot(admin: Engine, case: _IssueCase, *, omit_issuance: bool = False) -> dict[str, tuple[str, ...]]:
    """读出完整合成租户不可丢弃的发行与补集行。

    Args:
        admin: 隔离管理引擎。
        case: 原测试租户。
        omit_issuance: 仅在证明成功写边界时排除本应改变的三表。
    Returns:
        固定 UTC、按原字节排序的各关系行。
    Raises:
        DBAPIError: 读取失败。
    """
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        b1._set_tenant(conn, case.tenant)
        return {
            name: tuple(conn.execute(text(f"""
                SELECT row_to_json(r)::text FROM dayu_platform.{name} r
                WHERE r.tenant_id=:tenant_id ORDER BY 1
            """), case.invocation).scalars())
            for name in _PROTECTED_TABLES if not omit_issuance or name not in _ISSUE_TABLES
        }


def _frame_as_owner(admin: Engine, query: TextClause, parameters: Row) -> bytes:
    """由隔离 NOLOGIN owner 调用私有原 encoder。

    Args:
        admin: 隔离管理引擎。
        query: 纯编码读取。
        parameters: 合成帧字段。
    Returns:
        精确 PG 原 bytes。
    Raises:
        AssertionError: 返回类型错误。
    """
    with admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        encoded = conn.execute(query, parameters).scalar_one()
    assert type(encoded) is bytes
    return encoded


def _assert_issue(
    admin: Engine, case: _IssueCase, before: _IssuedRows, result: ProviderSendAuthorityStoreResultV1,
) -> Row:
    """复算完整发行与原三表的精确前后像。

    Args:
        admin: 隔离管理引擎。
        case: 原请求。
        before: 发行之前的完整只读行。
        result: 持久发行的实际仓储 DTO。
    Returns:
        确切原 SQL 返回的十二列。
    Raises:
        AssertionError: 任一行、指纹或 ABI 不符。
    """
    after = _read_rows(admin, case)
    assert (len(after.arc), len(after.invocation), len(after.events)) == (26, 59, 2)
    assert len(before.events) == 1 and after.events[0] == before.events[0]
    original, issued = after.events
    assert (len(original), len(issued), issued["event_ordinal"], issued["event_kind"]) == (
        9, 9, 1, "SEND_AUTHORITY_ISSUED",
    )
    assert isinstance(version := before.arc["version"], int)
    expected_arc = {
        **before.arc, **{name: after.arc[name] for name in _AUTHORITY_FIELDS},
        "sink_key_sha256": case.request.sink_key_sha256, "send_authority_state": "ISSUED",
        "version": version + 1, "updated_at": after.arc["send_authority_issued_at"],
    }
    expected_invocation = {
        **before.invocation, **{name: after.arc[name] for name in _AUTHORITY_FIELDS},
        "authority_sink_key_sha256": case.request.sink_key_sha256, "start_dispatch_version": 0,
        "state": "SEND_AUTHORITY_ISSUED", "row_version": 1,
    }
    assert (after.arc, after.invocation) == (expected_arc, expected_invocation)
    expected_request = _params(case)
    candidate = sha256(_frame_as_owner(admin, _REQUEST_FRAME, expected_request)).hexdigest()
    assert candidate == expected_request["request_fingerprint"] == after.arc["send_authority_request_fingerprint"]
    assert result.authority_fingerprint == verify_provider_send_authority_fingerprint_v1(candidate, result)
    assert result.send_authority_id == after.arc["send_authority_id"] and result.send_authority_fence == after.arc["send_authority_fence"] == 1
    assert result.start_dispatch_version == after.arc["start_dispatch_version"] == 0
    assert result.correlation_id == case.request.correlation_id and result.reserved_host_run_id == case.request.reserved_host_run_id
    assert result.sink_key_sha256 == case.request.sink_key_sha256 and result.binding_fingerprint == case.request.binding_fingerprint
    assert isinstance(issued_at := after.arc["send_authority_issued_at"], datetime)
    assert isinstance(expires_at := after.arc["send_authority_expires_at"], datetime)
    assert result.transaction_now_utc_us == jobs._datetime_to_utc_microseconds(issued_at)
    assert result.send_authority_expires_at_utc_us == jobs._datetime_to_utc_microseconds(expires_at)
    authority = _frame_as_owner(admin, _AUTHORITY_FRAME, {
        **expected_request, **{name: after.arc[name] for name in ("send_authority_id", "send_authority_fence", "start_dispatch_version")},
        "issued_us": result.transaction_now_utc_us, "expires_us": result.send_authority_expires_at_utc_us,
    })
    assert issued["event_bytes"] == authority and sha256(authority).hexdigest() == issued["event_sha256"]
    assert issued["event_sha256"] == after.arc["send_authority_fingerprint"] == result.authority_fingerprint
    assert issued["occurred_at"] == after.arc["send_authority_issued_at"]
    return {
        "schema_version": 1, "correlation_id": after.arc["id"], "reserved_host_run_id": after.arc["reserved_host_run_id"],
        "send_authority_id": result.send_authority_id, "send_authority_fence": result.send_authority_fence,
        "send_authority_issued_at": after.arc["send_authority_issued_at"],
        "send_authority_expires_at": after.arc["send_authority_expires_at"],
        "send_authority_request_fingerprint": candidate, "start_dispatch_version": result.start_dispatch_version,
        "sink_key_sha256": result.sink_key_sha256, "binding_fingerprint": result.binding_fingerprint,
        "send_authority_fingerprint": result.authority_fingerprint,
    }


def _reject(app: Engine, case: _IssueCase, params: Row, state: str, code: str) -> None:
    """经原 app 连接执行一次应拒的精确候选。

    Args:
        app: 独立的受限登录。
        case: 租户前驱。
        params: 精确的 SQL 调用字段。
        state: 原固定 SQLSTATE。
        code: 原固定诊断。
    Returns:
        无。
    Raises:
        AssertionError: 未拒绝或诊断漂移。
    """
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        b1._set_tenant(conn, case.tenant)
        conn.execute(_ISSUE, params).one()
    runtime._assert_rejection(denied.value, state, code)


def _wait_clock(admin: Engine, target: datetime) -> None:
    """在有界窗口等待真实数据库时钟达到原值。

    Args:
        admin: PostgreSQL 隔离管理引擎。
        target: 已保存的真实租约或截止时间。
    Returns:
        无。
    Raises:
        AssertionError: 数据库时钟未在界内前进。
    """
    initial = _pg_clock(admin)
    bound = monotonic() + max(0, (target - initial).total_seconds()) + _SHORT_WAIT_SECONDS
    while _pg_clock(admin) <= target:
        assert monotonic() < bound
        sleep(0.05)


def _assert_noncanonical_authority_run(
    admin: Engine, app: Engine, case: _IssueCase, issued: ProviderSendAuthorityStoreResultV1, sql: Row,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """核对非 NFC 文本在开会话前与解码返回行时均被拒绝。

    Args:
        admin: 用于生成合成 FRAME 和返回行的独占管理引擎。
        app: 原应用引擎。
        case: 真实领取及原请求。
        issued: 已验证的合法发行。
        sql: 合法发行的十二列。
        monkeypatch: 本探针阻止创建仓储会话。
    Returns:
        无。
    Raises:
        AssertionError: 非 NFC 文本进入会话或带匹配指纹的返回行被接受。
    """
    request = replace(case.request, reserved_host_run_id=_DECOMPOSED_RUN)
    store = jobs.PostgresJobStore(create_platform_session_factory(app))

    def unexpected_session() -> Never:
        """工厂被错误调用时抛出断言，无参数或正常返回。"""
        raise AssertionError("non-NFC run reached the session factory")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_session_factory", unexpected_session)
        with pytest.raises(JobCorrelationInvariantError):
            store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=request)

    # 让返回行与同一非 NFC 请求字节及两个原 FRAME 指纹完全匹配，单独验证解码边界。
    fields = {**_params(case), "reserved_host_run_id": _DECOMPOSED_RUN}
    request_fingerprint = sha256(_frame_as_owner(admin, _REQUEST_FRAME, fields)).hexdigest()
    authority_fingerprint = sha256(_frame_as_owner(admin, _AUTHORITY_FRAME, {
        **fields, **{name: sql[name] for name in ("send_authority_id", "send_authority_fence", "start_dispatch_version")},
        "request_fingerprint": request_fingerprint,
        "issued_us": issued.transaction_now_utc_us, "expires_us": issued.send_authority_expires_at_utc_us,
    })).hexdigest()
    # char 类型不指定长度时会截断指纹，使用 text 让 Psycopg 返回完整标量。
    columns = ", ".join(f"CAST(:{name} AS {native_type if native_type != 'character' else 'text'}) AS {name}"
                        for name, native_type in zip(_SQL_FIELDS, _ABI_TYPES[len(_SQL_INPUTS):], strict=True))
    with admin.begin() as conn:
        row = conn.execute(text(f"SELECT {columns}"), {
            **sql, "reserved_host_run_id": _DECOMPOSED_RUN,
            "send_authority_request_fingerprint": request_fingerprint, "send_authority_fingerprint": authority_fingerprint,
        }).mappings().one()
        with pytest.raises(JobRepositoryFailureError):
            jobs._decode_send_authority(row, request, request_fingerprint)


def test_o20_issue_real_commit_lost_ack_and_exact_replay(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以两次真实连接验证一次发行及持久同键重放。

    Args:
        shadow_v6_candidate_pg: 独立的 PostgreSQL 管理和应用引擎。
        monkeypatch: 仅丢弃原服务端已提交响应。
    Returns:
        无。
    Raises:
        AssertionError: 发行、真实故障、回读或同键隔离失配。
    """
    admin, app = shadow_v6_candidate_pg
    _install_predecessors(admin)
    case = _seed_case(admin, app)
    _install_issuer(admin)
    store = jobs.PostgresJobStore(create_platform_session_factory(app))
    before = _read_rows(admin, case)
    complement = _snapshot(admin, case, omit_issuance=True)
    commit = app.dialect.do_commit
    lost: list[int] = []
    connected: list[int] = []

    def lose_ack(conn: PoolProxiedConnection) -> None:
        """仅在 server commit 成功之后关闭原 backend 并丢 ACK。"""
        driver = conn.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        commit(conn)
        driver.close()
        lost.append(pid)
        raise OSError(_ACK_LOST)

    def checkout(conn: PsycopgConnection, _record: PoolProxiedConnection, _proxy: PoolProxiedConnection) -> None:
        """记录随后正常 owning checkout 的物理 backend。"""
        connected.append(conn.info.backend_pid)

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", lose_ack)
        with pytest.raises(JobRepositoryFailureError):
            store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
    assert len(lost) == 1
    event.listen(app.pool, "checkout", checkout)
    try:
        issued = store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
    finally:
        event.remove(app.pool, "checkout", checkout)
    assert len(connected) == 1 and connected[0] != lost[0]
    sql = _assert_issue(admin, case, before, issued)
    assert _snapshot(admin, case, omit_issuance=True) == complement
    persisted = _snapshot(admin, case)
    base_params = _params(case)
    with app.begin() as conn:
        b1._set_tenant(conn, case.tenant)
        raw = conn.execute(_ISSUE, base_params).mappings().one()
        assert tuple(raw.keys()) == _SQL_FIELDS and dict(raw) == sql
    assert store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request) == issued
    _assert_noncanonical_authority_run(admin, app, case, issued, sql, monkeypatch)

    for request in (
        replace(case.request, reserved_host_run_id="合成不同运行"),
        replace(case.request, sink_key_sha256="f" * 64),
        replace(case.request, binding_fingerprint="e" * 64),
        replace(case.request, host_timeout_ms=case.request.host_timeout_ms + 1),
    ):
        params = _params(case, request)
        assert sha256(_frame_as_owner(admin, _REQUEST_FRAME, params)).hexdigest() == params["request_fingerprint"]
        assert params["request_fingerprint"] != base_params["request_fingerprint"]
        _reject(app, case, params, "P0001", _FINGERPRINT_MISMATCH)
        with pytest.raises(JobCorrelationInvariantError):
            store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=request)
        assert _snapshot(admin, case) == persisted
    _reject(app, case, {**base_params, "request_fingerprint": "d" * 64}, "P0001", _FINGERPRINT_MISMATCH)
    assert _snapshot(admin, case) == persisted

    other = _seed_case(admin, app)
    before = _read_rows(admin, other)
    complement = _snapshot(admin, other, omit_issuance=True)

    def issue_first(first_store: jobs.PostgresJobStore) -> ProviderSendAuthorityStoreResultV1:
        """通过独立真实仓储发行同键，返回提交后结果，失败传播。"""
        return first_store.issue_bound_agent_send_authority(other.scope, other.claim.lease, request=other.request)

    left, right, _ = _issue_behind_commit(admin, app, other, monkeypatch, first_call=issue_first)
    assert left == right
    _assert_issue(admin, other, before, left)
    assert _snapshot(admin, other, omit_issuance=True) == complement
    persisted = _snapshot(admin, other)
    for _ in range(2):
        assert store.issue_bound_agent_send_authority(other.scope, other.claim.lease, request=other.request) == left
        assert _snapshot(admin, other) == persisted
    bounded = _seed_case(admin, app, bounded_lease=True)
    before = _read_rows(admin, bounded)
    bounded_result = store.issue_bound_agent_send_authority(bounded.scope, bounded.claim.lease, request=bounded.request)
    _assert_issue(admin, bounded, before, bounded_result)
    persisted = _snapshot(admin, bounded)
    _wait_clock(admin, bounded.claim.lease.expires_at)
    assert store.issue_bound_agent_send_authority(bounded.scope, bounded.claim.lease, request=bounded.request) == bounded_result
    assert _snapshot(admin, bounded) == persisted


_PRIVILEGED = ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor")
_OWNER = "dayu_platform_function_owner"
_OWNER_ISSUE_COLUMNS = {
    "agent_run_correlations": (*_AUTHORITY_FIELDS, "sink_key_sha256"),
    "agent_research_invocations": (*_AUTHORITY_FIELDS, "authority_sink_key_sha256", "start_dispatch_version"),
}
_ABI_TYPES = (
    "uuid", "uuid", "uuid", "bigint", "text", "integer", "uuid", "text", "uuid", "bigint", "text", "text", "bigint", "text",
    "integer", "uuid", "text", "uuid", "bigint", "timestamp with time zone", "timestamp with time zone", "character",
    "bigint", "character", "character", "character",
)
_NATIVE_FUNCTIONS = (_ENTRY_NAME, _REQUEST_NAME, _AUTHORITY_NAME, "canonical_frame_v1")
_CATALOG_CHECKS = {
    "columns": """SELECT c.relname,a.attname,pg_get_userbyid(x.grantee),pg_get_userbyid(x.grantor),x.privilege_type,x.is_grantable
        FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid CROSS JOIN LATERAL aclexplode(a.attacl) x
        WHERE c.relnamespace='dayu_platform'::regnamespace AND a.attnum>0 AND NOT a.attisdropped""",
    "relations": """SELECT relname,oid,relowner,relacl::text,relrowsecurity,relforcerowsecurity
        FROM pg_class WHERE relnamespace='dayu_platform'::regnamespace""",
    "triggers": """SELECT t.tgrelid,t.oid,t.tgenabled,pg_get_triggerdef(t.oid)
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace='dayu_platform'::regnamespace""",
    "policies": """SELECT p.polrelid,p.oid,p.polcmd,p.polpermissive,p.polroles::text,
               pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)
        FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid WHERE c.relnamespace='dayu_platform'::regnamespace""",
    "functions": """SELECT p.proname,p.oid,p.proowner,pg_get_functiondef(p.oid),p.proacl::text
        FROM pg_proc p WHERE p.pronamespace='dayu_platform'::regnamespace AND p.prokind='f'""",
    "memberships": "SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members",
    "constraints": """SELECT c.conrelid,c.oid,c.conname,c.convalidated,pg_get_constraintdef(c.oid)
        FROM pg_constraint c WHERE c.connamespace='dayu_platform'::regnamespace""",
}


def _catalog(admin: Engine) -> dict[str, set[tuple[RowValue, ...]]]:
    """记录独占数据库中原 relation、guard、FK 与权限的精确目录行。

    Args:
        admin: 隔离管理引擎。
    Returns:
        每种目录对象的完整值集合。
    Raises:
        DBAPIError: 读取目录失败。
    """
    with admin.begin() as conn:
        return {kind: {tuple(row) for row in conn.exec_driver_sql(query)} for kind, query in _CATALOG_CHECKS.items()}


@contextmanager
def _probe_login(admin: Engine, memberships: tuple[str, ...]) -> Iterator[Engine]:
    """建立只用于越权拒绝的合成独立登录。

    Args:
        admin: 独占管理引擎。
        memberships: 实际继承的原 app/audit/SYSTEM 角色。
    Returns:
        在上下文结束时销毁的隔离引擎。
    Raises:
        AssertionError: 角色超出可测试清单。
    """
    login = f"dayu_o20_probe_{token_hex(8)}"
    password = token_hex(24)
    assert all(role in _PRIVILEGED for role in memberships)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""CREATE ROLE "{login}" LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
              NOREPLICATION NOBYPASSRLS PASSWORD '{password}'""")
        for role in memberships:
            conn.exec_driver_sql(f'GRANT {role} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    engine = create_engine(admin.url.set(username=login, password=password), poolclass=NullPool, hide_parameters=True)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')


def _assert_frame_vectors(admin: Engine) -> None:
    """逐字节核对外部固定向量和 PG/Python 两套实现。

    Args:
        admin: 独立管理引擎，可观察私有 encoder。
    Returns:
        无。
    Raises:
        AssertionError: 规范字节、哈希、UTF-8 长度或 STRICT 形状漂移。
    """
    for name, request, req_wire, req_hash, authority, auth_wire, auth_hash in _C1_H4_EXTERNAL:
        params: Row = dict(zip(_SQL_INPUTS, (
            request[2], UUID(hex=request[3]), UUID(hex=request[4]), int(request[5]), request[6], int(request[1]),
            UUID(hex=request[7]), request[8], UUID(hex=request[9]), int(request[10]), request[11], request[12],
            int(request[13]), req_hash,
        ), strict=True))
        raw = _frame_as_owner(admin, _REQUEST_FRAME, params)
        assert raw == req_wire == b"".join(_canonical_frame_v1(field.encode()) for field in request)
        assert sha256(raw).hexdigest() == req_hash
        result = ProviderSendAuthorityStoreResultV1(
            1, UUID(hex=authority[3]), authority[4], UUID(hex=authority[5]), int(authority[6]), int(authority[7]),
            int(authority[8]), authority[9], authority[10], auth_hash, int(authority[11]),
        )
        raw = _frame_as_owner(admin, _AUTHORITY_FRAME, {
            **params, "send_authority_id": result.send_authority_id, "send_authority_fence": result.send_authority_fence,
            "expires_us": result.send_authority_expires_at_utc_us, "issued_us": result.transaction_now_utc_us,
            "start_dispatch_version": result.start_dispatch_version,
        })
        assert raw == auth_wire == b"".join(_canonical_frame_v1(field.encode()) for field in authority)
        assert sha256(raw).hexdigest() == auth_hash == verify_provider_send_authority_fingerprint_v1(req_hash, result)
        if name != "legacy":
            scope = Principal(tenant_id=TenantId(request[2]), user_id="synthetic-frame").to_scope()
            stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
            lease = jobs.JobLeaseHandle(scope.tenant_id, UUID(hex=request[3]), UUID(hex=request[4]),
                                       int(request[5]), "0" * 64, stamp, stamp + timedelta(seconds=1))
            store_request = BoundAgentSendAuthorityStoreRequestV1(
                1, UUID(hex=request[7]), request[8], UUID(hex=request[9]), int(request[10]),
                request[11], request[12], int(request[13]),
            )
            assert verify_bound_agent_send_authority_request_fingerprint_v1(scope, lease, store_request) == req_hash
    for raw, wire in ((b"", b"0:"), ("合成".encode(), b"6:" + "合成".encode())):
        assert _frame_as_owner(admin, _FRAME, {"value": raw}) == wire == _canonical_frame_v1(raw)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        assert conn.execute(_FRAME, {"value": None}).scalar_one() is None


def _assert_issuer_acl(admin: Engine, before: dict[str, set[tuple[RowValue, ...]]]) -> None:
    """核对只有计划批准的 SQL、owner 列 ACL 和原 app EXECUTE 增量。

    Args:
        admin: 独立管理引擎。
        before: 候选安装之前的确切目录行。
    Returns:
        无。
    Raises:
        AssertionError: 同名函数、元数据、ACL 或其它目录对象漂移。
    """
    after = _catalog(admin)
    columns = {(table, column, _OWNER, grantor, "UPDATE", False)
               for table, names in _OWNER_ISSUE_COLUMNS.items() for column in names
               for rel, att, role, grantor, privilege, grantable in after["columns"]
               if (rel, att, role, privilege, grantable) == (table, column, _OWNER, "UPDATE", False)}
    assert len(columns) == 15 and not (columns & before["columns"])
    assert after["columns"] == before["columns"] | columns
    assert {row[0] for row in after["functions"] - before["functions"]} == set(_NATIVE_FUNCTIONS)
    assert before["functions"] < after["functions"] and len(after["functions"] - before["functions"]) == 4
    for name in ("relations", "triggers", "policies", "memberships", "constraints"):
        assert before[name] == after[name]
    with admin.begin() as conn:
        args = conn.execute(text("""
            SELECT p.proargnames[s.i],format_type(p.proallargtypes[s.i],NULL),p.proargmodes[s.i]::text
            FROM pg_proc p CROSS JOIN LATERAL generate_subscripts(p.proallargtypes,1) s(i)
            WHERE p.oid=to_regprocedure(:signature) ORDER BY s.i
        """), {"signature": _SIGNATURE}).all()
        assert tuple(name.removeprefix("p_") for name, _, _ in args) == _SQL_INPUTS + _SQL_FIELDS
        assert tuple(native_type for _, native_type, _ in args) == _ABI_TYPES
        assert tuple(mode for _, _, mode in args) == ("i",) * 14 + ("t",) * 12
        helper_roles = conn.execute(text("""
            SELECT p.proname::text,r.rolname,p.prosecdef,p.provolatile::text,p.proparallel::text,p.proisstrict,
                   p.proconfig,r.rolcanlogin,r.rolinherit,r.rolsuper,r.rolbypassrls,
                   ARRAY(SELECT (CASE x.grantee WHEN 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END)::text
                        FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) x
                        WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner ORDER BY 1),
                   EXISTS (SELECT FROM aclexplode(p.proacl) x WHERE x.grantee<>p.proowner AND x.is_grantable)
            FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner
            WHERE p.pronamespace='dayu_platform'::regnamespace AND p.proname=ANY(:names)
            ORDER BY p.proname
        """), {"names": list(_NATIVE_FUNCTIONS)}).all()
        assert len(helper_roles) == 4
        for name, owner, definer, volatility, parallel, strict, config, login, inherit, superuser, bypass, execute, grantable in helper_roles:
            issuer = name == _ENTRY_NAME
            assert owner == _OWNER and (login, inherit, superuser, bypass, grantable) == (False,) * 5
            assert (definer, volatility, parallel, strict, execute) == (
                (True, "v", "u", False, ["dayu_platform_app"]) if issuer else (False, "i", "s", True, [])
            )
            assert config == (["search_path=pg_catalog, dayu_platform", "row_security=on"] if issuer else ["search_path=pg_catalog"])
        for role in _NO_DML_ROLES:
            assert conn.execute(text("SELECT pg_has_role(CAST(:role AS name),CAST(:owner AS name),'MEMBER')"), {"role": role, "owner": _OWNER}).scalar_one() is False
        assert conn.execute(text("""
            SELECT c.convalidated,c.condeferrable,c.confmatchtype::text,cardinality(c.conkey)
            FROM pg_constraint c
            WHERE c.conrelid='dayu_platform.agent_research_invocations'::regclass
                AND c.confrelid='dayu_platform.agent_run_correlations'::regclass
                AND c.contype='f' AND cardinality(c.conkey)=15
        """)).one() == (True, False, "s", 15)


def test_o20_issue_frame_bytes_and_native_acl(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """核查真实 PG ABI、精确 ACL 与原始 FRAME 字节。

    Args:
        shadow_v6_candidate_pg: 独立 PostgreSQL 双引擎。
    Returns:
        无。
    Raises:
        AssertionError: 正常帧、目录或真实拒绝与原合约失配。
    """
    admin, app = shadow_v6_candidate_pg
    _install_predecessors(admin)
    case = _seed_case(admin, app)
    with admin.begin() as conn:
        no_send.install_no_send_writers(conn)
    before = _catalog(admin)
    for granted, member in ((_OWNER, "dayu_platform_audit"), ("dayu_platform_audit", _OWNER)):
        with pytest.raises(DBAPIError) as drift, admin.begin() as conn:
            conn.exec_driver_sql(f"GRANT {granted} TO {member} WITH INHERIT FALSE, SET FALSE, ADMIN FALSE")
            assert conn.execute(text("""
                SELECT count(*) FROM pg_auth_members
                WHERE (roleid,member)=(CAST(:granted AS regrole),CAST(:member AS regrole))
            """), {"granted": granted, "member": member}).scalar_one() == 1
            conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA256).decode(), execution_options=archive._NO_PARAMETERS)
        runtime._assert_rejection(drift.value, "55000", "STAGED_O20_ISSUE_PREDECESSOR_INVALID")
        assert _catalog(admin) == before
    _install_issuer(admin, original_writers=False)
    _assert_issuer_acl(admin, before)
    _assert_frame_vectors(admin)
    params = _params(case)
    untouched = _snapshot(admin, case)
    with _probe_login(admin, ()) as public, pytest.raises(DBAPIError) as rejected, public.begin() as conn:
        b1._set_tenant(conn, case.tenant)
        conn.execute(_ISSUE, params).one()
    assert isinstance(cause := rejected.value.orig, PsycopgError) and cause.sqlstate == "42501"
    for roles in (("dayu_platform_audit",), ("dayu_platform_system_executor",)):
        with _probe_login(admin, roles) as denied:
            _reject(denied, case, params, "42501", f"permission denied for function {_ENTRY_NAME}")
    for roles in (("dayu_platform_app", "dayu_platform_audit"), ("dayu_platform_app", "dayu_platform_system_executor")):
        with _probe_login(admin, roles) as denied:
            with pytest.raises(DBAPIError) as rejected, denied.begin() as conn:
                b1._set_tenant(conn, case.tenant)
                conn.execute(_ISSUE, params).one()
            assert isinstance(cause := rejected.value.orig, PsycopgError) and cause.sqlstate == "42501"
    authority_params = {
        **params, "send_authority_id": uuid4(), "send_authority_fence": 1, "start_dispatch_version": 0,
        "issued_us": jobs._datetime_to_utc_microseconds(case.claim.lease.acquired_at),
        "expires_us": jobs._datetime_to_utc_microseconds(case.claim.lease.expires_at),
    }
    # 对 STRICT 编码器传入完整的非空类型化字段，确保观察到实际调用的权限拒绝。
    for name, query, arguments in (
        ("canonical_frame_v1", _FRAME, {"value": _BOUND}),
        (_REQUEST_NAME, _REQUEST_FRAME, params),
        (_AUTHORITY_NAME, _AUTHORITY_FRAME, authority_params),
    ):
        with pytest.raises(DBAPIError) as denied, app.begin() as conn:
            b1._set_tenant(conn, case.tenant)
            conn.execute(query, arguments).one()
        runtime._assert_rejection(denied.value, "42501", f"permission denied for function {name}")
    for query in (
        "UPDATE dayu_platform.agent_run_correlations SET send_authority_id=NULL WHERE false",
        "UPDATE dayu_platform.agent_research_invocations SET send_authority_id=NULL WHERE false",
        "INSERT INTO dayu_platform.agent_research_invocation_events DEFAULT VALUES",
    ):
        with pytest.raises(DBAPIError) as denied, app.begin() as conn:
            b1._set_tenant(conn, case.tenant)
            conn.exec_driver_sql(query)
        assert isinstance(cause := denied.value.orig, PsycopgError) and cause.sqlstate == "42501"
    assert _snapshot(admin, case) == untouched


def test_o20_issue_refuses_cross_scope_and_invalid_predecessors(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """拒绝非法 SQL 形状与不可发行的真实原前驱。

    Args:
        shadow_v6_candidate_pg: 独占 PostgreSQL 管理和应用连接。
    Returns:
        无。
    Raises:
        AssertionError: Shape、授权、状态或持久行拒绝漂移。
    """
    admin, app = shadow_v6_candidate_pg
    _install_predecessors(admin)
    case = _seed_case(admin, app)
    _install_issuer(admin)
    params = _params(case)
    untouched = _snapshot(admin, case)
    for tenant in (None, uuid4()):
        with pytest.raises(DBAPIError) as rejected, app.begin() as conn:
            if tenant is not None:
                b1._set_tenant(conn, tenant)
            conn.execute(_ISSUE, params).one()
        runtime._assert_rejection(rejected.value, "P0001", "AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH")

    for change in (
        {"attempt_id": uuid4()}, {"lease_fence": case.claim.lease.fence + 1},
        {"lease_token_sha256": "f" * 64}, {"correlation_id": uuid4()}, {"invocation_id": uuid4()},
        {"invocation_version": case.request.invocation_version + 1},
    ):
        _reject(app, case, {**params, **change}, "P0001", _LINEAGE_INVALID)
        assert _snapshot(admin, case) == untouched
    for change in (
        {"reserved_host_run_id": "synthetic-drift"}, {"sink_key_sha256": "a" * 64}, {"binding_fingerprint": "c" * 64},
    ):
        _reject(app, case, {**params, **change}, "P0001", _LINEAGE_INVALID)
        assert _snapshot(admin, case) == untouched
    _reject(app, case, {**params, "job_run_id": uuid4()}, "P0001", "JOB_NOT_FOUND")
    _reject(app, case, {**params, "request_fingerprint": "d" * 64}, "P0001", _FINGERPRINT_MISMATCH)
    _reject(app, case, {**params, "tenant_id": None}, "P0001", "AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH")
    for change in (
        *({field: None} for field in _SQL_INPUTS[1:]), {"schema_version": 2}, {"host_timeout_ms": 0},
        {"host_timeout_ms": 600_001}, {"reserved_host_run_id": "合" * 86}, {"reserved_host_run_id": " trailing "},
        {"reserved_host_run_id": _DECOMPOSED_RUN},
        {"binding_fingerprint": "G" * 64}, {"lease_token_sha256": "f" * 63}, {"invocation_version": 0},
    ):
        _reject(app, case, {**params, **change}, "P0001", "AGENT_CORRELATION_INPUT_INVALID")
        assert _snapshot(admin, case) == untouched
    for transaction in ("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ", "SET TRANSACTION READ ONLY"):
        with pytest.raises(DBAPIError) as denied, app.begin() as conn:
            conn.exec_driver_sql(transaction)
            b1._set_tenant(conn, case.tenant)
            conn.execute(_ISSUE, params).one()
        runtime._assert_rejection(denied.value, "25001", "STAGED_O20_ISSUE_REQUIRES_READ_COMMITTED")
    with app.connect() as conn:
        temporary = conn.begin()
        try:
            b1._set_tenant(conn, case.tenant)
            conn.exec_driver_sql("CREATE TEMP TABLE synthetic_o20_temp_schema (value integer)")
            assert conn.exec_driver_sql("SELECT pg_my_temp_schema() <> 0").scalar_one() is True
            with pytest.raises(DBAPIError) as denied:
                conn.execute(_ISSUE, params).one()
            runtime._assert_rejection(denied.value, "42501", "AGENT_CORRELATION_CALLER_INVALID")
        finally:
            temporary.rollback()
    app.dispose()
    assert _snapshot(admin, case) == untouched

    store = jobs.PostgresJobStore(create_platform_session_factory(app))
    cancelled = store.cancel(case.scope, JobCancellationRequest(case.claim.job_id, "synthetic issuer cancellation"))
    assert cancelled.job_state is JobState.CANCEL_REQUESTED
    untouched = _snapshot(admin, case)
    _reject(app, case, params, "P0001", "JOB_STATE_CONFLICT")
    with pytest.raises(JobStateConflictError):
        store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
    assert _snapshot(admin, case) == untouched

    from_o01 = _seed_case(admin, app)
    assert commit_generic_fixture(app, from_o01.arc)["host_outcome"] == "NO_SEND_PROVEN"
    for invalid_case, code in (
        (from_o01, "JOB_STATE_CONFLICT"),
        (_seed_case(admin, app, seed_bound=False), _LINEAGE_INVALID),
        (_seed_case(admin, app, seed_hold=False), _LINEAGE_INVALID),
        (_seed_case(admin, app, legacy=True), "JOB_STATE_CONFLICT"),
        (_seed_case(admin, app, bounded_lease=True, later_history=True), "JOB_LEASE_LOST"),
    ):
        untouched = _snapshot(admin, invalid_case)
        _reject(app, invalid_case, _params(invalid_case), "P0001", code)
        assert _snapshot(admin, invalid_case) == untouched


_LOCK_PREDICATES = {
    "organizations": "id=:tenant_id",
    "job_runs": "tenant_id=:tenant_id AND id=:job_run_id",
    "job_attempts": "tenant_id=:tenant_id AND id=:original_invocation_attempt_id",
    "job_leases": "tenant_id=:tenant_id AND job_run_id=:job_run_id AND attempt_id=:original_invocation_attempt_id",
    "agent_run_correlations": "tenant_id=:tenant_id AND id=:correlation_id",
    "model_budget_accounts": "tenant_id=:tenant_id AND budget_account_id=:budget_account_id",
    "model_budget_reservations": "tenant_id=:tenant_id AND reservation_id=:reservation_id",
    "agent_research_invocations": "tenant_id=:tenant_id AND invocation_id=:invocation_id",
}
_BLOCKED = text("""
    SELECT :locker = ANY(pg_blocking_pids(:waiting))
       AND EXISTS (SELECT FROM pg_locks
                   WHERE pid=:waiting AND locktype='tuple' AND relation=to_regclass(:relation))
""")


def _await_blocking_relation(
    admin: Engine, future: Future[ProviderSendAuthorityStoreResultV1],
    locker: int, waiting: int, relations: tuple[str, ...],
) -> None:
    """在独立连接观测真实发行上的阻塞进程及目标关系 OID。

    Args:
        admin: 隔离库观察连接工厂。
        future: 尚在执行的原发行调用。
        locker: 实际阻塞会话的物理 PID。
        waiting: 发行会话的物理 PID。
        relations: 本场景可接受的原表名。
    Returns:
        无。
    Raises:
        AssertionError: 后台相同、发行提前退出或未观察到指定关系。
    """
    assert locker != waiting
    with admin.connect() as observer:
        until = monotonic() + _SHORT_WAIT_SECONDS
        while not any(observer.execute(_BLOCKED, {
            "locker": locker, "waiting": waiting, "relation": f"dayu_platform.{relation}",
        }).scalar_one() for relation in relations):
            assert not future.done() and monotonic() < until
            sleep(0.02)


@contextmanager
def _issue_while_blocked(
    admin: Engine, app: Engine, case: _IssueCase, relation: str,
) -> Iterator[tuple[Connection, Future[ProviderSendAuthorityStoreResultV1], int]]:
    """以第三连接证明真实发行等待特定父表元组锁。

    Args:
        admin: 提供独立 locker 和 observer 的管理引擎。
        app: 发出实际 owning PostgresJobStore 调用的引擎。
        case: 原受限租户领取。
        relation: 允许的原锁定关系。
    Returns:
        持锁连接，正等待的发行 future，及原物理发行后台 PID。
    Raises:
        AssertionError: 未观察到精确等待关系或后台。
    """
    pids: Queue[int] = Queue()
    with admin.connect() as locker, ThreadPoolExecutor(max_workers=1) as pool:
        transaction = locker.begin()
        b1._set_tenant(locker, case.tenant)
        predicate = _LOCK_PREDICATES[relation]
        locker.execute(text(f"SELECT 1 FROM dayu_platform.{relation} WHERE {predicate} FOR UPDATE"), case.invocation).one()
        locker_pid = locker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()

        def checkout(conn: PsycopgConnection, _record: PoolProxiedConnection, _proxy: PoolProxiedConnection) -> None:
            """在实际发行建立物理连接时记录独立 PG 后台。"""
            pids.put(conn.info.backend_pid)

        store = jobs.PostgresJobStore(create_platform_session_factory(app))
        event.listen(app.pool, "checkout", checkout)
        try:
            future = pool.submit(store.issue_bound_agent_send_authority, case.scope, case.claim.lease, request=case.request)
            waiting = pids.get(timeout=_SHORT_WAIT_SECONDS)
            _await_blocking_relation(admin, future, locker_pid, waiting, (relation,))
            yield locker, future, waiting
        finally:
            event.remove(app.pool, "checkout", checkout)
            if transaction.is_active:
                transaction.rollback()


def _issued_by_release(
    admin: Engine, app: Engine, case: _IssueCase, relation: str, *, after: datetime | None = None,
) -> ProviderSendAuthorityStoreResultV1:
    """观察物理释放前后时间，要求原发行时钟落在其间。

    Args:
        admin: 独占 PostgreSQL 管理引擎。
        app: 受限应用。
        case: 原领取。
        relation: 阻挡发行的关系。
        after: 可选真实旧期限，锁至少保留到该时刻后。
    Returns:
        经实际锁释放后发出的原结果。
    Raises:
        AssertionError: 发行时间不在真实 PostgreSQL 观测窗口。
    """
    with _issue_while_blocked(admin, app, case, relation) as (locker, future, _):
        if after is not None:
            _wait_clock(admin, after)
        release = _pg_clock(admin)
        locker.rollback()
        result = future.result(timeout=_SHORT_WAIT_SECONDS)
    upper = _pg_clock(admin)
    lower_us = jobs._datetime_to_utc_microseconds(release)
    upper_us = jobs._datetime_to_utc_microseconds(upper)
    assert lower_us <= result.transaction_now_utc_us <= upper_us
    return result


_FirstResult = TypeVar("_FirstResult")


def _issue_behind_commit(
    admin: Engine, app: Engine, case: _IssueCase, monkeypatch: pytest.MonkeyPatch, *,
    first_call: Callable[[jobs.PostgresJobStore], _FirstResult],
    inspect_commit: Callable[[PsycopgConnection], None] | None = None,
    research_continuation_only: bool = False,
) -> tuple[_FirstResult, ProviderSendAuthorityStoreResultV1, datetime]:
    """暂停另一个 owning 事务提交并观测独立发行后台实际等待。

    Args:
        admin: 读取阻塞事实及墙钟的独占管理引擎。
        app: 发出受限发行的原应用引擎。
        case: 持有真实领取的发行场景。
        monkeypatch: 只暂停另一个 owning 连接的原 COMMIT。
        first_call: 持有 Job 或 attempt 锁直到提交的真实仓储操作。
        inspect_commit: 可选地在提交前读取该事务内原生事实。
        research_continuation_only: 使用续接队列配置执行第一项仓储操作。
    Returns:
        第一操作结果、等待后的发行结果及放行前的原生墙钟。
    Raises:
        AssertionError: 第一操作未暂停或两后台未在指定父表竞争。
    """
    first_app = create_engine(app.url, poolclass=NullPool, hide_parameters=True)
    event.listen(first_app, "begin", _assume_app_role)
    first_store = jobs.PostgresJobStore(
        create_platform_session_factory(first_app), research_continuation_only=research_continuation_only,
    )
    issuer = jobs.PostgresJobStore(create_platform_session_factory(app))
    first_pids: Queue[int] = Queue()
    issue_pids: Queue[int] = Queue()
    release_commit = Event()
    actual_commit = first_app.dialect.do_commit

    def hold_commit(conn: PoolProxiedConnection) -> None:
        """观察同一物理事务中的写入，等待放行后调用原提交。"""
        driver = conn.driver_connection
        assert isinstance(driver, PsycopgConnection)
        if inspect_commit is not None:
            inspect_commit(driver)
        first_pids.put(driver.info.backend_pid)
        assert release_commit.wait(timeout=_SHORT_WAIT_SECONDS * 2)
        actual_commit(conn)

    def checkout(conn: PsycopgConnection, _record: PoolProxiedConnection, _proxy: PoolProxiedConnection) -> None:
        """记录发行连接的物理 PG 后台，无返回值。"""
        issue_pids.put(conn.info.backend_pid)

    try:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
            patch.setattr(first_app.dialect, "do_commit", hold_commit)
            event.listen(app.pool, "checkout", checkout)
            try:
                first_result = pool.submit(first_call, first_store)
                first_pid = first_pids.get(timeout=_SHORT_WAIT_SECONDS)
                issuing = pool.submit(issuer.issue_bound_agent_send_authority, case.scope, case.claim.lease, request=case.request)
                issuer_pid = issue_pids.get(timeout=_SHORT_WAIT_SECONDS)
                _await_blocking_relation(admin, issuing, first_pid, issuer_pid, ("job_runs", "job_attempts"))
                assert not first_result.done()
                released_at = _pg_clock(admin)
            finally:
                release_commit.set()
                event.remove(app.pool, "checkout", checkout)
            return first_result.result(timeout=_SHORT_WAIT_SECONDS), issuing.result(timeout=_SHORT_WAIT_SECONDS), released_at
    finally:
        first_app.dispose()


def _assert_issue_waits_for_heartbeat(admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """让发行在真实续期写入后等待提交，并按新的租约期限发行。

    Args:
        admin: 独占管理引擎。
        app: 发出受限发行的原应用引擎。
        monkeypatch: 暂停另一 owning 连接的原 COMMIT。
    Returns:
        无。
    Raises:
        AssertionError: 续期未更新或发行仍使用旧租约期限。
    """
    case = _seed_case(admin, app, bounded_lease=True, timeout_ms=60_000)
    original = case.claim.lease
    before = _read_rows(admin, case)
    _wait_clock(admin, original.acquired_at + timedelta(seconds=4))
    new_expiries: list[datetime] = []

    def inspect_heartbeat(driver: PsycopgConnection) -> None:
        """读取真实续期事务尚未提交的 attempt 期限，失配时抛断言。"""
        with driver.cursor() as cursor:
            cursor.execute("""
                SELECT lease_expires_at FROM dayu_platform.job_attempts
                WHERE (tenant_id,job_run_id,id)=(%s,%s,%s)
            """, (case.tenant, case.claim.job_id, original.attempt_id))
            values = cursor.fetchone()
        assert values is not None and isinstance(expiry := values[0], datetime) and expiry > original.expires_at
        new_expiries.append(expiry)

    outcome, result, released_at = _issue_behind_commit(
        admin, app, case, monkeypatch, first_call=lambda store: store.heartbeat(case.scope, original),
        inspect_commit=inspect_heartbeat, research_continuation_only=True,
    )
    renewed = outcome.claim.lease
    pending_expiry, = new_expiries
    assert renewed.expires_at == pending_expiry > original.expires_at
    assert (renewed.attempt_id, renewed.fence, renewed.raw_token) == (original.attempt_id, original.fence, original.raw_token)
    assert jobs._datetime_to_utc_microseconds(released_at) <= result.transaction_now_utc_us <= jobs._datetime_to_utc_microseconds(_pg_clock(admin))
    assert result.send_authority_expires_at_utc_us == jobs._datetime_to_utc_microseconds(renewed.expires_at)
    _assert_issue(admin, case, before, result)


def test_o20_issue_uses_postlock_clock_and_each_expiry_minimum(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """使用每个 PG 父锁证明首次真实授权时钟与三个不同截止来源。

    Args:
        shadow_v6_candidate_pg: 独立库管理与应用连接。
        monkeypatch: 暂停真实续期连接的原 COMMIT。
    Returns:
        无。
    Raises:
        AssertionError: 锁关系、时限、真实续期或精确发行失配。
    """
    admin, app = shadow_v6_candidate_pg
    _install_predecessors(admin)
    first = _seed_case(admin, app, bounded_lease=True, deadline_seconds=110, timeout_ms=72_000)
    _install_issuer(admin)
    for index, relation in enumerate(_LOCK_PREDICATES):
        if index == 0:
            case, expected = first, "lease"
        elif index == 1:
            case = _seed_case(admin, app, bounded_lease=True, deadline_seconds=18, timeout_ms=92_000)
            expected = "deadline"
        else:
            case = _seed_case(admin, app, bounded_lease=True, deadline_seconds=96, timeout_ms=3_000)
            expected = "timeout"
        before = _read_rows(admin, case)
        result = _issued_by_release(admin, app, case, relation)
        bounds = {
            "lease": jobs._datetime_to_utc_microseconds(case.claim.lease.expires_at),
            "deadline": jobs._datetime_to_utc_microseconds(case.claim.deadline_at),
            "timeout": result.transaction_now_utc_us + case.request.host_timeout_ms * 1_000,
        }
        assert len(set(bounds.values())) == 3 and min(bounds, key=bounds.__getitem__) == expected
        assert result.send_authority_expires_at_utc_us == bounds[expected]
        _assert_issue(admin, case, before, result)

    for deadline_seconds, expiry_error in (
        (60, JobLeaseLostError), (9, JobDeadlineExceededError),
    ):
        case = _seed_case(admin, app, bounded_lease=True, deadline_seconds=deadline_seconds)
        before = _snapshot(admin, case)
        with _issue_while_blocked(admin, app, case, "agent_research_invocations") as (locker, future, _):
            _wait_clock(admin, min(case.claim.lease.expires_at, case.claim.deadline_at))
            locker.rollback()
            with pytest.raises(expiry_error):
                future.result(timeout=_SHORT_WAIT_SECONDS)
        assert _snapshot(admin, case) == before

    renewable = _seed_case(admin, app, bounded_lease=True, timeout_ms=60_000)
    original = renewable.claim.lease
    _wait_clock(admin, original.acquired_at + timedelta(seconds=4))
    store = jobs.PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True)
    renewed = store.heartbeat(renewable.scope, original).claim.lease
    assert renewed.expires_at > original.expires_at
    assert (renewed.attempt_id, renewed.fence, renewed.raw_token) == (original.attempt_id, original.fence, original.raw_token)
    with admin.begin() as conn:
        actual = conn.execute(text("""
            SELECT l.expires_at,a.lease_expires_at
            FROM dayu_platform.job_leases l JOIN dayu_platform.job_attempts a
                ON (a.tenant_id,a.job_run_id,a.id,a.fence)=(l.tenant_id,l.job_run_id,l.attempt_id,l.fence)
            WHERE (l.tenant_id,l.job_run_id,l.attempt_id) = (:tenant_id,:job_run_id,:original_invocation_attempt_id)
        """), renewable.invocation).one()
        assert tuple(actual) == (original.expires_at, renewed.expires_at)
    before = _read_rows(admin, renewable)
    issued = _issued_by_release(admin, app, renewable, "model_budget_accounts", after=original.expires_at)
    assert issued.transaction_now_utc_us > jobs._datetime_to_utc_microseconds(original.expires_at)
    assert issued.send_authority_expires_at_utc_us == jobs._datetime_to_utc_microseconds(renewed.expires_at)
    _assert_issue(admin, renewable, before, issued)
    _assert_issue_waits_for_heartbeat(admin, app, monkeypatch)


@contextmanager
def _reject_write_stage(
    admin: Engine, relation: str, stage: str, *, sqlstate: str,
) -> Iterator[None]:
    """暂装仅拒绝目标合成发行写入的独立测试触发器。

    Args:
        admin: 专有数据库管理引擎。
        relation: 三个发行表之一。
        stage: 原测试触发器的 BEFORE 或 AFTER 时点。
        sqlstate: 限定的测试事务错误。
    Returns:
        退出时移除独立拒绝器的上下文。
    Raises:
        AssertionError: 不受支持的测试表或时点。
        DBAPIError: 安装或清除失败。
    """
    assert relation in _ISSUE_TABLES and stage in ("BEFORE", "AFTER")
    assert sqlstate in ("40001", "40P01")
    operation = "INSERT" if relation == _ISSUE_TABLES[2] else "UPDATE"
    function = "synthetic_o20_deny_write"
    trigger = f"zz_{function}"
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE FUNCTION dayu_platform.{function}() RETURNS trigger LANGUAGE plpgsql
            AS $deny$ BEGIN
                RAISE EXCEPTION USING ERRCODE='{sqlstate}', MESSAGE='synthetic O20 write rejection',
                    DETAIL='synthetic private detail', HINT='synthetic private hint';
            END; $deny$
        """, execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            CREATE TRIGGER {trigger} {stage} {operation} ON dayu_platform.{relation}
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.{function}()
        """)
    try:
        yield
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP TRIGGER {trigger} ON dayu_platform.{relation}")
            conn.exec_driver_sql(f"DROP FUNCTION dayu_platform.{function}()")


def test_o20_issue_rolls_back_at_every_write_boundary(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用原生事务拒绝和取消覆盖各实际锁及写入的原子回滚。

    Args:
        shadow_v6_candidate_pg: 独立 PG 管理和应用引擎。
        monkeypatch: 注入候选正常返回后的实际提交前失败。
    Returns:
        无。
    Raises:
        AssertionError: 原持久事实、候选返回或故障传播不符。
    """
    admin, app = shadow_v6_candidate_pg
    _install_predecessors(admin)
    case = _seed_case(admin, app)
    _install_issuer(admin)
    before = _snapshot(admin, case)
    owner = jobs.PostgresJobStore(create_platform_session_factory(app))
    params = _params(case)

    for relation in _LOCK_PREDICATES:
        with _issue_while_blocked(admin, app, case, relation) as (locker, future, waiting):
            with admin.begin() as observer:
                assert observer.execute(text("SELECT pg_cancel_backend(:pid)"), {"pid": waiting}).scalar_one() is True
            with pytest.raises(JobRepositoryFailureError):
                future.result(timeout=_SHORT_WAIT_SECONDS)
            assert locker.in_transaction()
        assert _snapshot(admin, case) == before

    issuance_calls = 0

    def count_issue(
        _conn: Connection, _cursor: DBAPICursor, statement: str, _parameters: SqlParameters,
        _context: ExecutionContext, _executemany: bool,
    ) -> None:
        """只统计真正发向驱动的发行语句，不读取参数或改变执行。"""
        nonlocal issuance_calls
        if f"dayu_platform.{_ENTRY_NAME}(" in statement:
            issuance_calls += 1

    for relation, stage, sqlstate in (
        (_ISSUE_TABLES[0], "BEFORE", "40001"), (_ISSUE_TABLES[1], "BEFORE", "40001"),
        (_ISSUE_TABLES[2], "BEFORE", "40001"), (_ISSUE_TABLES[2], "AFTER", "40001"),
        (_ISSUE_TABLES[0], "BEFORE", "40P01"),
    ):
        # 通用 P0001 无法证明写入，保留的故障状态才能证明触发器实际命中。
        with _reject_write_stage(admin, relation, stage, sqlstate=sqlstate):
            with pytest.raises(DBAPIError) as rejected, app.begin() as conn:
                b1._set_tenant(conn, case.tenant)
                conn.execute(_ISSUE, params).one()
            runtime._assert_rejection(rejected.value, sqlstate, "JOB_REPOSITORY_FAILURE")
            assert isinstance(cause := rejected.value.orig, PsycopgError)
            assert not cause.diag.message_detail and not cause.diag.message_hint
            assert _snapshot(admin, case) == before
            issuance_calls = 0
            event.listen(app, "before_cursor_execute", count_issue)
            try:
                with pytest.raises(JobRepositoryFailureError) as adapted:
                    owner.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
            finally:
                event.remove(app, "before_cursor_execute", count_issue)
            assert issuance_calls == 1
            assert adapted.value.__cause__ is None and "synthetic private" not in str(adapted.value)
        assert _snapshot(admin, case) == before

    attempts = 0

    def fail_before_commit(conn: PoolProxiedConnection) -> None:
        """在正常 SQL 返回后、向服务器发出 COMMIT 前保守失败。"""
        nonlocal attempts
        assert isinstance(conn.driver_connection, PsycopgConnection)
        attempts += 1
        assert _snapshot(admin, case) == before
        raise OSError("synthetic O20 failure before COMMIT")

    with monkeypatch.context() as fault:
        fault.setattr(app.dialect, "do_commit", fail_before_commit)
        with pytest.raises(JobRepositoryFailureError):
            owner.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
    assert attempts == 1 and _snapshot(admin, case) == before
    rows = _read_rows(admin, case)
    result = owner.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
    _assert_issue(admin, case, rows, result)
