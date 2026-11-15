"""以合成 C1 操作和原生账单守卫生成同一研究调用的待定与冲突历史。"""

from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from json import dumps
from uuid import NAMESPACE_OID, UUID, uuid4, uuid5

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.elements import TextClause

from dayu.contracts.agent_execution import (
    NativeDocumentV1,
    ProviderOperationIdentityStateV1,
    RunOutcomeEnvelopeV1,
    _envelope_identity_v1,
    build_result_envelope_v1,
    hash_run_provider_receipt_v1,
    parse_receipt_set_v1,
    provider_operation_identity_sha256_v1,
)
from dayu.investment.domain.evidence import canonical_json_bytes
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_native_assessment_lineage as assessment
from tests.integration.investment import test_b0_nonempty_cost_knowledge as nonempty
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment.o28_research_parent import Row

_PENDING_FIELDS = (
    "pending_receipt_id", "pending_receipt_version", "pending_poll_generation", "pending_observed_at",
    "pending_valid_until", "pending_next_check_at", "pending_receipt_bytes",
)
_PENDING_PREIMAGE = text(f"""
    SELECT dayu_platform.provider_bill_pending_preimage_v1(
        {', '.join(f'r.{key}' for key in (*billing._BILL_PARENT, "source_kind", *_PENDING_FIELDS))})
    FROM pg_catalog.jsonb_populate_record(NULL::dayu_platform.provider_bill_matches, CAST(:row AS jsonb)) r
""")
_PENDING_RESOLUTION = text("""
    SELECT p.*
    FROM dayu_platform.model_invocation_cost_resolutions p
    JOIN dayu_platform.cost_resolution_knowledge_heads h
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.invocation_id,p.invocation_version,p.intent_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :invocation_id,:invocation_version,:intent_sha256)
      AND (p.cost_knowledge_commit_ordinal,p.cost_knowledge_manifest_root_sha256,p.cost_knowledge_commit_sha256)
        =(h.head_cost_knowledge_commit_ordinal,h.head_cost_knowledge_manifest_root_sha256,h.head_cost_knowledge_commit_sha256)
      AND (p.cost_resolution_version,p.effective_cost_basis,p.billing_status,p.billing_source_generation)=(1,'MAX','PENDING',1)
""")
_PENDING_BILL = text("""
    SELECT b.* FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :invocation_id,:invocation_version,:intent_sha256)
      AND (b.bill_match_generation,b.match_id,b.match_version,b.match_sha256,b.billing_status)
        =(:billing_source_generation,:billing_source_id,:billing_source_version,:billing_source_sha256,'PENDING')
      AND b.source_kind='PENDING_RECEIPT' AND b.provider_operation_identity_state='OBSERVED'
""")


def build_observed_conflict_outcome(arc: Row, invocation: Row, raw: bytes) -> tuple[RunOutcomeEnvelopeV1, str]:
    """构造保持同一 provider operation 的合成 C1 结果。

    Args:
        arc: 真实隔离 Job 及保留的 ARC。
        invocation: 同一单元已绑定的 Q29。
        raw: 已校验结构的合成评估业务载荷。
    Returns:
        由原 C1 编解码器封存的信封和末条用量摘要。
    Raises:
        ValueError: 原生累计历史、操作或回执编码不合法。
    """
    original, usage = assessment._typed_outcome(arc, invocation, raw)
    history = parse_receipt_set_v1(original.lifecycle_receipt_set_canonical_bytes)
    operation = f"synthetic:p09-billing-conflict:{invocation['invocation_id']}"
    observed = ProviderOperationIdentityStateV1.OBSERVED
    operation_sha = provider_operation_identity_sha256_v1(observed, operation)
    entries = []
    for entry in history.entries:
        if entry.provider_operation_identity_state is ProviderOperationIdentityStateV1.NOT_OBSERVED:
            entries.append(entry)
            continue
        receipt = replace(entry.receipt, provider_request_id=operation)
        entries.append(replace(entry, provider_operation_identity_state=observed,
                               provider_operation_identity_sha256=operation_sha,
                               receipt=receipt, receipt_sha256=hash_run_provider_receipt_v1(receipt)))
    payload = NativeDocumentV1("AgentAssessmentV1", 1, raw, sha256(raw).hexdigest())
    envelope = build_result_envelope_v1(
        _envelope_identity_v1(original), original.terminal_ordinal, replace(history, entries=tuple(entries)), payload,
    )
    return envelope, usage


def _sent_source(conn: Connection, scope: Row) -> tuple[Row, Row]:
    """从同一单元读取 Q29/Q31 和原 O01 字节，返回 Q51 父行和首条 I/O。

    Args:
        conn: 具有隔离夹具读取权限的事务。
        scope: 单元完整身份。
    Returns:
        精确调用与其首条原 C1 已观察操作回执。
    Raises:
        AssertionError: 信封或操作身份不属于该合成夹具。
        DBAPIError: 读取父行失败。
    """
    invocation = dict(conn.execute(billing._DURABLE_SOURCE, scope).mappings().one())
    raw = invocation.pop("envelope_bytes")
    assert isinstance(raw, bytes)
    receipt = billing._q32_from_envelope(invocation, raw)
    assert receipt["state"] == "OBSERVED"
    assert receipt["operation"] == f"synthetic:p09-billing-conflict:{invocation['invocation_id']}"
    return invocation, receipt


def _insert_bill(conn: Connection, bill: Row, preimage: TextClause, receipt_sha_key: str) -> None:
    """通过冻结的原生回执、账单编解码器和启用的 Q51 守卫插入一行。

    Args:
        conn: 隔离夹具写事务。
        bill: 精确的一条账单原生行，原地补齐两个摘要。
        preimage: 固定 pending 或 availability 编解码器调用。
        receipt_sha_key: 本行回执摘要列名。
    Raises:
        AssertionError: 原像或持久化返回值失配。
        DBAPIError: 原 Q51 守卫或父键拒绝。
    """
    raw = conn.execute(preimage, {"row": dumps(bill, default=str)}).scalar_one()
    assert isinstance(raw, bytes)
    bill[receipt_sha_key] = sha256(raw).hexdigest()
    full = conn.execute(billing._MATCH_PREIMAGE, {"row": dumps(bill, default=str)}).scalar_one()
    assert isinstance(full, bytes)
    bill["match_sha256"] = sha256(full).hexdigest()
    assert conn.execute(billing._INSERT_Q51, {"row": dumps(bill, default=str)}).rowcount == 1


def prepare_pending_sent_cost_fixture(conn: Connection, scope: Row) -> Row:
    """在真实 O01 后保存已发送调用的原生 PENDING 成本。

    Args:
        conn: 包含已可见合成 Q31 的事务。
        scope: 具有唯一 PRIMARY 调用的研究单元范围。
    Returns:
        保留 MAX 费用和精确 Q51 第一代的 Q52 第一版。
    Raises:
        AssertionError: 缺失原始观察或合成预算不符。
        DBAPIError: 原生调用、账单或费用知识约束拒绝。
    """
    invocation, receipt = _sent_source(conn, scope)
    tenant, experiment, version, config = (invocation[key] for key in nonempty._EXPERIMENT)
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    knowledge._ensure(conn, (tenant, experiment, version, config))
    assert conn.execute(billing._INSERT_Q32, receipt).rowcount == 1
    stamp = conn.exec_driver_sql("SELECT pg_catalog.transaction_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    assert isinstance(request_receipt_sha := receipt["receipt_sha256"], str)
    raw = canonical_json_bytes({"synthetic": True, "state": "PENDING", "request_receipt_sha256": request_receipt_sha})
    pending: Row = {
        **invocation, "provider_code": "CONTROLLED_NO_NETWORK", "request_ordinal": 0,
        "request_lifecycle_ordinal": receipt["lifecycle_ordinal"], "request_lifecycle_state": "PROVIDER_IO_ENTERED",
        "provider_operation_identity_state": receipt["state"], "provider_operation_id": receipt["operation"],
        "provider_operation_identity_sha256": receipt["operation_digest"], "request_receipt_sha256": receipt["receipt_sha256"],
        "source_kind": "PENDING_RECEIPT", "billing_status": "PENDING", "bill_match_generation": 1,
        "match_id": uuid4(), "match_version": 1, "created_at": stamp, "pending_receipt_id": uuid4(),
        "pending_receipt_version": 1, "pending_poll_generation": 1, "pending_observed_at": stamp,
        "pending_valid_until": stamp + timedelta(minutes=5), "pending_next_check_at": stamp,
        "pending_receipt_bytes": "\\x" + raw.hex(),
    }
    _insert_bill(conn, pending, _PENDING_PREIMAGE, "pending_receipt_sha256")
    nonempty._terminalize_fixture(conn, invocation, sent=True)
    ident = ":".join(str(invocation[key]) for key in ("tenant_id", *nonempty._INVOCATION))
    return nonempty._append_resolution_fixture(
        conn, invocation, uuid5(NAMESPACE_OID, f"synthetic:EFFECTIVE_PROVIDER_COST:{ident}"), billing=pending,
    )


def prepare_conflicted_sent_cost_fixture(conn: Connection, scope: Row) -> Row:
    """在独立事务将已留存的待定账单和原生费用推进到冲突。

    Args:
        conn: 原待定事件已经提交后开始的隔离事务。
        scope: 同一研究单元的完整身份。
    Returns:
        保留原 MAX 和费用金额的 Q52 第二版，绑定 Q51 第二代。
    Raises:
        AssertionError: 精确的前驱或同一原始请求不符。
        DBAPIError: 原生账单、费用知识或前驱约束拒绝。
    """
    invocation, receipt = _sent_source(conn, scope)
    prior = dict(conn.execute(_PENDING_RESOLUTION, invocation).mappings().one())
    pending = dict(conn.execute(_PENDING_BILL, prior).mappings().one())
    assert (pending["provider_operation_id"], pending["request_receipt_sha256"]) == (
        receipt["operation"], receipt["receipt_sha256"],
    )
    stamp = conn.exec_driver_sql("SELECT pg_catalog.transaction_timestamp()").scalar_one()
    assert isinstance(stamp, datetime) and isinstance(prior_created := prior["created_at"], datetime)
    assert isinstance(next_check := pending["pending_next_check_at"], datetime) and next_check <= stamp
    assert prior_created < stamp
    assert isinstance(request_receipt_sha := receipt["receipt_sha256"], str)
    assert isinstance(prior_match_sha := pending["match_sha256"], str)
    raw = canonical_json_bytes({
        "synthetic": True, "state": "CONFLICT", "reason": "AMBIGUOUS_OPERATION_BILLING",
        "request_receipt_sha256": request_receipt_sha, "prior_match_sha256": prior_match_sha,
    })
    conflict: Row = {
        **{key: pending[key] for key in billing._BILL_PARENT},
        "bill_match_generation": 2, "match_id": uuid4(), "match_version": 2, "created_at": stamp,
        "prior_match_id": pending["match_id"], "prior_match_version": pending["match_version"],
        "prior_match_sha256": pending["match_sha256"], "prior_billing_status": pending["billing_status"],
        "source_kind": "CONFLICT_RECEIPT", "billing_status": "CONFLICT",
        "availability_receipt_id": uuid4(), "availability_receipt_version": 1, "availability_kind": "CONFLICT_RECEIPT",
        "availability_receipt_bytes": "\\x" + raw.hex(), "availability_observed_at": stamp,
        "availability_valid_until": stamp + timedelta(minutes=5),
    }
    with pytest.raises(DBAPIError) as bad_prior, conn.begin_nested():
        _insert_bill(conn, {**conflict, "prior_match_sha256": "f" * 64},
                     billing._AVAILABILITY_PREIMAGE, "availability_receipt_sha256")
    assert isinstance(bad_prior.value.orig, CheckViolation)
    assert bad_prior.value.orig.diag.message_primary == billing._LINEAGE_INVALID
    _insert_bill(conn, conflict, billing._AVAILABILITY_PREIMAGE, "availability_receipt_sha256")
    assert isinstance(resolution_id := prior["cost_resolution_id"], UUID)
    return nonempty._append_resolution_fixture(conn, invocation, resolution_id, billing=conflict, prior_resolution=prior)
