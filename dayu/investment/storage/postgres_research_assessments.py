"""从受保护的研究结果和证据快照调用原 AgentAssessmentV1 解析器。"""

from dataclasses import dataclass
from datetime import datetime
from json import loads
from re import fullmatch
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from dayu.contracts.agent_execution import (
    HostInvocationOutcomeV1,
    ResultEvidenceV1,
    parse_outcome_document_body_v1,
    parse_run_outcome_envelope_v1,
)
from dayu.investment.domain.agent_assessment import (
    AssessmentExpectedContext,
    AssessmentParseError,
    AssessmentRejectionCode,
    ExpectedBundleItemV1,
    ParsedAgentAssessmentV1,
    parse_agent_assessment_v1,
)
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR, JobExecutionRequest, JobRepositoryFailureError, JsonValue
from dayu.investment.storage.db import TENANT_CONTEXT_SETTING
from dayu.investment.storage.postgres_jobs import _RowLike, _rv_bytes, _rv_dt, _rv_int, _rv_obj, _rv_str, _rv_uuid, _validate_scope

_READ = text("""
    SELECT * FROM dayu_platform.read_staged_research_assessment_source_v1(
        :tenant,:invocation_id,:invocation_version,:intent_sha256)
""")
_PROJECT_JOB_RESULT = text("""
    SELECT r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.result_id,r.result_version,r.result_sha256
    FROM dayu_platform.stage_committed_research_job_result_v1(:tenant,:job_id) r
""")
_PENDING_CONTINUATIONS = text("""
    SELECT source_job_id,available_at,deadline_at
    FROM dayu_platform.list_staged_research_continuations_v1(:tenant,:batch_size)
""")
_GUARD_CONTINUATION = text("""
    SELECT dayu_platform.assert_staged_research_continuation_v1(
        :tenant,:job_id,:attempt_id,:attempt_number,:source_job_id)
""")
_ACCEPT = text("""
    SELECT b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.binding_id,b.binding_sha256,
           b.assessment_execution_evidence_id,b.evidence_sha256,b.assessment_id,b.assessment_sha256
    FROM dayu_platform.stage_accepted_assessment_v1(
        :tenant,:invocation_id,:invocation_version,:intent_sha256,
        :result_id,:result_version,:result_sha256,:replay_sha256) b
""")
_REJECT = text("""
    SELECT b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.binding_id,b.binding_sha256,
           b.assessment_execution_evidence_id,b.evidence_sha256,b.failure_code,b.assessment_present
    FROM dayu_platform.stage_assessment_rejection_v1(
        :tenant,:invocation_id,:invocation_version,CAST(:intent_sha256 AS character(64)),
        :result_id,:result_version,CAST(:result_sha256 AS character(64))) b
""")
_TENANT = text(f"SELECT pg_catalog.set_config('{TENANT_CONTEXT_SETTING}',:tenant,true)")
_READ_INVALID = "RESEARCH_ASSESSMENT_SOURCE_INVALID"
_WRITE_INVALID = "RESEARCH_ASSESSMENT_WRITE_INVALID"
_MAX_VERSION = (1 << 63) - 1
_CONTINUATION_BATCH_SIZE = 32


class ResearchAssessmentReadError(RuntimeError):
    """可信父链无法读取或验证，只公开稳定诊断。"""


class ResearchAssessmentWriteError(RuntimeError):
    """评估写入或结果确认失败，只公开稳定诊断。"""


@dataclass(frozen=True, slots=True)
class PendingResearchContinuation:
    """可从原 O01 重建的续接请求来源。"""

    source_job_id: UUID
    available_at: datetime
    deadline_at: datetime


def _pending_continuation(row: _RowLike) -> PendingResearchContinuation:
    """读取事务中的原始来源字段。类型失配时传播仓储错误。"""
    return PendingResearchContinuation(
        _rv_uuid(row, "source_job_id"), _rv_dt(row, "available_at"), _rv_dt(row, "deadline_at"),
    )


@dataclass(frozen=True, slots=True)
class ResearchInvocationKey:
    """受信租户内的研究调用完整身份。"""

    invocation_id: UUID
    invocation_version: int
    intent_sha256: str

    def __post_init__(self) -> None:
        """校验定位键。字段类型、上限或摘要不合法时抛 ValueError。"""
        if (
            type(self.invocation_id) is not UUID or self.invocation_id.int == 0
            or type(self.invocation_version) is not int or not 1 <= self.invocation_version <= _MAX_VERSION
            or type(self.intent_sha256) is not str or fullmatch(r"[0-9a-f]{64}", self.intent_sha256) is None
        ):
            raise ValueError("RESEARCH_INVOCATION_KEY_INVALID")


@dataclass(frozen=True, slots=True)
class ValidatedResearchResult:
    """绑定原 Q31、载荷摘要以及原解析器的接受值或固定拒绝码。"""

    tenant_id: UUID
    invocation: ResearchInvocationKey
    result_id: UUID
    result_version: int
    result_sha256: str
    raw_result_sha256: str
    assessment: ParsedAgentAssessmentV1 | AssessmentRejectionCode


@dataclass(frozen=True, slots=True)
class AcceptedResearchBinding:
    """原 Q39 返回的封存评估、证据与两臂绑定身份。"""

    binding_id: UUID
    binding_sha256: str
    assessment_execution_evidence_id: UUID
    evidence_sha256: str
    assessment_id: UUID
    assessment_sha256: str


@dataclass(frozen=True, slots=True)
class RejectedResearchBinding:
    """原 Q39 中未生成有效评估的封存证据与绑定身份。"""

    binding_id: UUID
    binding_sha256: str
    assessment_execution_evidence_id: UUID
    evidence_sha256: str
    failure_code: AssessmentRejectionCode


@dataclass(frozen=True, slots=True)
class CommittedResearchAssessment:
    """原 Job 提交结果、解析证据和受保护的 Q39 身份。"""

    result: ValidatedResearchResult
    binding: AcceptedResearchBinding | RejectedResearchBinding


@dataclass(frozen=True, slots=True)
class _Continuation:
    """当前续接领取与原始研究 Job 的持久定位信息。"""

    request: JobExecutionRequest
    source_job_id: UUID


def _guard_continuation(conn: Connection, tenant: UUID, continuation: _Continuation | None) -> None:
    """在写事务内锁定实际续接领取。Job 或 lease 失配时传播数据库失败。"""
    if continuation is not None:
        request = continuation.request
        conn.execute(_GUARD_CONTINUATION, {
            "tenant": tenant, "job_id": request.job_id, "attempt_id": request.attempt_id,
            "attempt_number": request.attempt_number, "source_job_id": continuation.source_job_id,
        })


def _invocation_key(row: _RowLike) -> ResearchInvocationKey:
    """从持久结果行取完整调用键。字段类型或定位摘要非法时抛异常。"""
    return ResearchInvocationKey(
        _rv_uuid(row, "invocation_id"), _rv_int(row, "invocation_version"), _rv_str(row, "intent_sha256"),
    )


def _expected_context(row: _RowLike) -> AssessmentExpectedContext:
    """从封存查询行还原完整 Q07/Q08 上下文。数量、序号、身份或类型失配时抛异常。"""
    members: JsonValue = loads(_rv_str(row, "bundle_items_json"))
    if not isinstance(members, list) or len(members) != _rv_int(row, "expected_item_count"):
        raise ResearchAssessmentReadError(_READ_INVALID)
    items: list[ExpectedBundleItemV1] = []
    for entry in members:
        if not isinstance(entry, list) or len(entry) != 4:
            raise ResearchAssessmentReadError(_READ_INVALID)
        ordinal, artifact, version, digest = entry
        if type(ordinal) is not int or type(version) is not int or not isinstance(artifact, str) or not isinstance(digest, str):
            raise ResearchAssessmentReadError(_READ_INVALID)
        artifact_id = UUID(artifact)
        if str(artifact_id) != artifact:
            raise ResearchAssessmentReadError(_READ_INVALID)
        items.append(ExpectedBundleItemV1(ordinal, artifact_id, version, digest))
    return AssessmentExpectedContext(
        _rv_uuid(row, "experiment_id"), _rv_uuid(row, "unit_id"), _rv_uuid(row, "candidate_id"),
        str(_rv_uuid(row, "security_id")), _rv_uuid(row, "evidence_bundle_id"),
        _rv_int(row, "evidence_bundle_version"), _rv_str(row, "evidence_bundle_sha256"),
        _rv_str(row, "horizon_id"), tuple(items),
    )


def _validate_source(row: _RowLike, tenant: UUID, key: ResearchInvocationKey) -> ValidatedResearchResult:
    """绑定原 C1 信封、实际结果和证据项。返回解析结果，可信父链错误时抛异常。"""
    envelope = parse_run_outcome_envelope_v1(_rv_bytes(row, "envelope_bytes"))
    document = _rv_bytes(row, "result_bytes")
    if (
        envelope.tenant_id != tenant
        or envelope.host_invocation_outcome is not HostInvocationOutcomeV1.RESULT_COMMITTED
        or envelope.result_canonical_bytes != document
        or envelope.envelope_sha256 != _rv_str(row, "envelope_sha256")
    ):
        raise ResearchAssessmentReadError(_READ_INVALID)
    body = parse_outcome_document_body_v1(document)
    if not isinstance(body.evidence, ResultEvidenceV1):
        raise ResearchAssessmentReadError(_READ_INVALID)
    payload = body.evidence.payload
    if (payload.schema_name, payload.schema_version) != ("AgentAssessmentV1", 1):
        raise ResearchAssessmentReadError(_READ_INVALID)
    result_id, version, digest = _rv_uuid(row, "result_id"), _rv_int(row, "result_version"), _rv_str(row, "result_sha256")
    if result_id.int == 0 or version < 1 or fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ResearchAssessmentReadError(_READ_INVALID)
    context = _expected_context(row)
    assessment: ParsedAgentAssessmentV1 | AssessmentRejectionCode
    try:
        assessment = parse_agent_assessment_v1(payload.canonical_bytes, context)
    except AssessmentParseError as rejected:
        assessment = rejected.code
    return ValidatedResearchResult(tenant, key, result_id, version, digest, payload.sha256, assessment)


class PostgresResearchAssessments:
    """以隔离 SYSTEM 连接读取已提交研究结果，并运行原评估解析器。"""

    def __init__(self, system_engine: Engine) -> None:
        """保存受限 SYSTEM 引擎。构造时不打开连接，暂无返回值。"""
        self._engine = system_engine

    def pending_continuations(self, scope: TenantScope) -> tuple[PendingResearchContinuation, ...]:
        """以受限只读事务发现尚未派发的原 O01。来源或读取失败时抛 ResearchAssessmentReadError。"""
        tenant = UUID(_validate_scope(scope).value)
        try:
            with self._engine.begin() as conn:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.execute(_TENANT, {"tenant": str(tenant)})
                result = conn.execute(_PENDING_CONTINUATIONS, {"tenant": tenant, "batch_size": _CONTINUATION_BATCH_SIZE})
                return tuple(_pending_continuation(row) for row in result)
        except (ValueError, KeyError, OSError, SQLAlchemyError, JobRepositoryFailureError):
            raise ResearchAssessmentReadError(_READ_INVALID) from None

    def read(self, scope: TenantScope, key: ResearchInvocationKey) -> ValidatedResearchResult:
        """从已验证的租户范围和调用键读取并解析真实父链。

        返回已绑定的解析结果。找不到持久父链或无法验证时抛 ResearchAssessmentReadError。
        """
        tenant = UUID(_validate_scope(scope).value)
        try:
            with self._engine.begin() as conn:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.execute(_TENANT, {"tenant": str(tenant)})
                row: _RowLike = conn.execute(_READ, {
                    "tenant": tenant, "invocation_id": key.invocation_id,
                    "invocation_version": key.invocation_version, "intent_sha256": key.intent_sha256,
                }).one()
            return _validate_source(row, tenant, key)
        except (ValueError, KeyError, OSError, SQLAlchemyError, JobRepositoryFailureError):
            raise ResearchAssessmentReadError(_READ_INVALID) from None

    def process_committed_job(
        self, scope: TenantScope, job_id: UUID, *, continuation_claim: JobExecutionRequest | None = None,
    ) -> CommittedResearchAssessment:
        """从当前租户原 Job 续接已提交研究结果，返回可重放的 Q39 身份。

        Q31 先提交并可独立恢复。各阶段以持久父键收敛。缺失来源、无法校验或写入失败时
        抛 ResearchAssessmentReadError 或 ResearchAssessmentWriteError。
        """
        tenant = UUID(_validate_scope(scope).value)
        if type(job_id) is not UUID or job_id.int == 0 or (
            continuation_claim is not None and (continuation_claim.tenant_id != scope.tenant_id
                                               or continuation_claim.descriptor != SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR)
        ):
            raise ResearchAssessmentWriteError(_WRITE_INVALID)
        continuation = None if continuation_claim is None else _Continuation(continuation_claim, job_id)
        try:
            with self._engine.begin() as conn:
                conn.execute(_TENANT, {"tenant": str(tenant)})
                _guard_continuation(conn, tenant, continuation)
                row: _RowLike = conn.execute(_PROJECT_JOB_RESULT, {"tenant": tenant, "job_id": job_id}).one()
                if _rv_uuid(row, "tenant_id") != tenant:
                    raise ResearchAssessmentWriteError(_WRITE_INVALID)
                key = _invocation_key(row)
                projected = (_rv_uuid(row, "result_id"), _rv_int(row, "result_version"), _rv_str(row, "result_sha256"))
        except (ValueError, KeyError, OSError, SQLAlchemyError, JobRepositoryFailureError):
            raise ResearchAssessmentWriteError(_WRITE_INVALID) from None
        result = self.read(scope, key)
        if (result.result_id, result.result_version, result.result_sha256) != projected:
            raise ResearchAssessmentWriteError(_WRITE_INVALID)
        binding = (
            self.persist_accepted(scope, result, continuation=continuation)
            if isinstance(result.assessment, ParsedAgentAssessmentV1)
            else self.persist_rejected(scope, result, continuation=continuation)
        )
        return CommittedResearchAssessment(result, binding)

    def persist_accepted(
        self, scope: TenantScope, result: ValidatedResearchResult, *, continuation: _Continuation | None = None,
    ) -> AcceptedResearchBinding:
        """按原解析结果持久化评估并返回该绑定。数据库从持久父行独立重建全部字段。

        租户、来源、解析摘要或提交确认失配时抛 ResearchAssessmentWriteError。
        同一已验证结果可在新连接重放未知提交。
        """
        tenant = UUID(_validate_scope(scope).value)
        if result.tenant_id != tenant or not isinstance(result.assessment, ParsedAgentAssessmentV1):
            raise ResearchAssessmentWriteError("RESEARCH_ASSESSMENT_ACCEPT_INVALID")
        key = result.invocation
        try:
            with self._engine.begin() as conn:
                conn.execute(_TENANT, {"tenant": str(tenant)})
                _guard_continuation(conn, tenant, continuation)
                row: _RowLike = conn.execute(_ACCEPT, {
                    "tenant": tenant, "invocation_id": key.invocation_id, "invocation_version": key.invocation_version,
                    "intent_sha256": key.intent_sha256, "result_id": result.result_id,
                    "result_version": result.result_version, "result_sha256": result.result_sha256,
                    "replay_sha256": result.assessment.parse_replay_sha256,
                }).one()
                if (_rv_uuid(row, "tenant_id"), _rv_uuid(row, "invocation_id"), _rv_int(row, "invocation_version"),
                    _rv_str(row, "intent_sha256")) != (tenant, key.invocation_id, key.invocation_version, key.intent_sha256):
                    raise ResearchAssessmentWriteError("RESEARCH_ASSESSMENT_ACCEPT_INVALID")
                return AcceptedResearchBinding(
                    _rv_uuid(row, "binding_id"), _rv_str(row, "binding_sha256"),
                    _rv_uuid(row, "assessment_execution_evidence_id"), _rv_str(row, "evidence_sha256"),
                    _rv_uuid(row, "assessment_id"), _rv_str(row, "assessment_sha256"),
                )
        except (KeyError, OSError, SQLAlchemyError, JobRepositoryFailureError):
            raise ResearchAssessmentWriteError("RESEARCH_ASSESSMENT_ACCEPT_INVALID") from None

    def persist_rejected(
        self, scope: TenantScope, result: ValidatedResearchResult, *, continuation: _Continuation | None = None,
    ) -> RejectedResearchBinding:
        """让原生写入例程重建拒绝，返回无评估 Q39。

        解析器拒绝原因必须与原生证据完全一致。来源、权限、提交或摘要失配时
        抛 ResearchAssessmentWriteError，未得到确认时可重放同一身份。
        """
        tenant = UUID(_validate_scope(scope).value)
        code = result.assessment
        if result.tenant_id != tenant or not isinstance(code, AssessmentRejectionCode):
            raise ResearchAssessmentWriteError(_WRITE_INVALID)
        key = result.invocation
        try:
            with self._engine.begin() as conn:
                conn.execute(_TENANT, {"tenant": str(tenant)})
                _guard_continuation(conn, tenant, continuation)
                row: _RowLike = conn.execute(_REJECT, {
                    "tenant": tenant, "invocation_id": key.invocation_id, "invocation_version": key.invocation_version,
                    "intent_sha256": key.intent_sha256, "result_id": result.result_id,
                    "result_version": result.result_version, "result_sha256": result.result_sha256,
                }).one()
                if (
                    (_rv_uuid(row, "tenant_id"), _invocation_key(row), _rv_str(row, "failure_code")) != (tenant, key, code.value)
                    or _rv_obj(row, "assessment_present") is not False
                ):
                    raise ResearchAssessmentWriteError(_WRITE_INVALID)
                return RejectedResearchBinding(
                    _rv_uuid(row, "binding_id"), _rv_str(row, "binding_sha256"),
                    _rv_uuid(row, "assessment_execution_evidence_id"), _rv_str(row, "evidence_sha256"), code,
                )
        except (ValueError, KeyError, OSError, SQLAlchemyError, JobRepositoryFailureError):
            raise ResearchAssessmentWriteError(_WRITE_INVALID) from None
