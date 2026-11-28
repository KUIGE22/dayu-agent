"""按完整原生键核对结算义务、经济回执和独立账本。"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Connection, text


class ShadowSettlementReadbackError(ValueError):
    """结算结果缺失、父键不匹配或原生账本核验失败。"""


@dataclass(frozen=True, slots=True)
class ShadowSettlementReadback:
    """从同一数据库语句核对的终态结算、知识和经济凭证。"""

    tenant_id: UUID
    obligation_id: UUID
    arm_code: str
    portfolio_id: UUID
    unit_id: UUID
    checkpoint_id: UUID
    checkpoint_sha256: str
    quantity: Decimal
    economic_ordinal: int
    economic_manifest_sha256: str
    economic_commit_sha256: str
    economic_receipt_id: UUID
    lot_receipt_id: UUID
    settlement_event_ordinal: int
    settlement_event_sha256: str
    knowledge_ordinal: int
    knowledge_commit_sha256: str
    ledger_transaction_id: UUID
    ledger_transaction_sha256: str
    settled_at: datetime


_EXPERIMENT = ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256")
_PORTFOLIO = (*_EXPERIMENT, "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256")
_UNIT = ("decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version",
         "unit_sha256", "candidate_id", "security_id", "execution_window_id")
_EFFECT = ("effect_kind", "effect_ordinal", "execution_effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256")
_EFFECT_SUFFIX = ("effect_kind", "effect_ordinal", "effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256")
_ECONOMIC = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_AUTHORITY = ("authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256")
_KNOWLEDGE = ("knowledge_commit_ordinal", "knowledge_manifest_root_sha256", "knowledge_commit_sha256")
_TRANSACTION = ("ledger_transaction_id", "transaction_version", "transaction_fingerprint")
_ORDER_FILL_LOT = ("order_id", "order_version", "order_sha256", "fill_id", "fill_ordinal", "fill_sha256",
                   "lot_id", "lot_creation_sha256", "lot_projection_receipt_id", "lot_projection_receipt_version",
                   "lot_observed_row_version", "lot_observed_projection_sha256", "lot_projection_receipt_sha256")
_INCOMPLETE = "SHADOW_SETTLEMENT_READBACK_INCOMPLETE"


def _columns(alias: str, fields: tuple[str, ...]) -> str:
    """返回固定 SQL 列列表，别名和列来自本模块常量。"""
    return ", ".join(f"{alias}.{field}" for field in fields)


def _match(left: str, right: str, fields: tuple[str, ...], other: tuple[str, ...] | None = None) -> str:
    """为两个固定投影构造同序复合键等式。"""
    return f"ROW({_columns(left, fields)}) = ROW({_columns(right, fields if other is None else other)})"


_LEGACY_CLOCK = "event.business_effective_at=o.original_available_at"
_P09_VERIFIER = (
    "dayu_platform._read_o15_p09_terminal_clock_v2("
    "dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)"
)
_P09_AVAILABLE = text("""
    SELECT EXISTS(
        SELECT 1 FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure(:signature)
          AND p.proowner='dayu_platform_function_owner'::regrole
          AND p.prokind='f' AND p.provolatile='s' AND NOT (p.prosecdef OR p.proretset)
          AND p.prorettype='boolean'::regtype
          AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
          AND NOT EXISTS (
              SELECT 1 FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
              WHERE a.grantee<>p.proowner
          )
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')=:digest
    )
""")
_P09_VERIFIER_SHA256 = "665fbdc34b1b3e5a23f254c846802f0c65e8fa387a2440b72bc7369004b6dfb4"
_QUERY = f"""
    WITH obligation AS MATERIALIZED (
        SELECT o.* FROM dayu_platform.shadow_settlement_obligations o
        WHERE o.tenant_id=:tenant_id AND o.obligation_id=:obligation_id AND o.economic_state='SETTLED'
    ), settlement AS MATERIALIZED (
        SELECT e AS native, e.* FROM obligation o
        JOIN dayu_platform.execution_effect_bundles e
          ON {_match('e', 'o', _PORTFOLIO)}
         AND {_match('e', 'o', (*_UNIT, *_EFFECT), tuple(f'last_{field}' for field in (*_UNIT, *_EFFECT_SUFFIX)))}
        WHERE e.effect_kind='SETTLEMENT'
    )
    SELECT o.tenant_id, o.obligation_id, o.arm_code, o.portfolio_id, o.unit_id, c.checkpoint_id, c.checkpoint_sha256,
           o.quantity, {_columns('e', _ECONOMIC)}, a.projection_receipt_id, lot.projection_receipt_id,
           event.event_ordinal, event.event_sha256, knowledge.knowledge_commit_ordinal, knowledge.knowledge_commit_sha256,
           tx.ledger_transaction_id, tx.transaction_fingerprint, c.closed_at
    FROM obligation o
    JOIN dayu_platform.unit_arm_continuation_checkpoints c
      ON {_match('c', 'o', (*_PORTFOLIO, *_UNIT))}
    JOIN settlement e
      ON {_match('e', 'o', _PORTFOLIO)}
     AND {_match('e', 'o', (*_UNIT, *_EFFECT), tuple(f'last_{field}' for field in (*_UNIT, *_EFFECT_SUFFIX)))}
     AND {_match('e', 'c', (*_UNIT, *_EFFECT), tuple(f'last_{field}' for field in (*_UNIT, *_EFFECT_SUFFIX)))}
    JOIN dayu_platform.shadow_projection_receipts a
      ON {_match('a', 'e', _PORTFOLIO)} AND {_match('a', 'e', _AUTHORITY, _ECONOMIC)}
     AND {_match('a', 'e', _ECONOMIC)} AND a.subject_kind='ECONOMIC_COMMIT'
     AND a.economic_operation_kind='SETTLEMENT' AND a.economic_operation_key_sha256=e.effect_key_sha256
    JOIN dayu_platform.shadow_projection_receipts lot
      ON {_match('lot', 'e', (*_PORTFOLIO, *_ECONOMIC))}
     AND lot.subject_kind='LOT' AND lot.economic_operation_key_sha256=e.effect_key_sha256
     AND lot.lot_id=o.lot_id AND lot.lot_creation_sha256=o.lot_creation_sha256 AND lot.lot_security_id=o.security_id
    JOIN dayu_platform.shadow_settlement_obligation_events event
      ON {_match('event', 'o', (*_PORTFOLIO, *_UNIT, *_ORDER_FILL_LOT, 'obligation_id'))}
     AND event.new_economic_state='SETTLED' AND event.event_kind='SETTLED'
     AND event.new_row_version=o.row_version AND event.new_continuation_sha256=o.continuation_sha256
     AND event.created_at=e.created_at
    JOIN dayu_platform.settlement_knowledge_commits knowledge
      ON {_match('knowledge', 'event', (*_EXPERIMENT, *_KNOWLEDGE, 'obligation_id'))}
     AND ROW(knowledge.obligation_event_ordinal, knowledge.obligation_event_sha256)
         = ROW(event.event_ordinal, event.event_sha256)
     AND knowledge.created_at=event.created_at
    JOIN dayu_platform.settlement_knowledge_heads knowledge_head
      ON {_match('knowledge_head', 'knowledge', _EXPERIMENT)}
    JOIN dayu_platform.settlement_knowledge_commits prior_knowledge
      ON {_match('prior_knowledge', 'knowledge', _EXPERIMENT)}
     AND {_match('prior_knowledge', 'knowledge', _KNOWLEDGE, tuple(f'prior_{field}' for field in _KNOWLEDGE))}
     AND prior_knowledge.knowledge_commit_ordinal=knowledge.knowledge_commit_ordinal-1
    JOIN dayu_platform.shadow_ledger_transactions tx
      ON {_match('tx', 'e', (*_PORTFOLIO, *_ECONOMIC))}
     AND {_match('e', 'tx', (*_UNIT, *_EFFECT), tuple(f'effect_{field}' for field in (*_UNIT, *_EFFECT_SUFFIX)))}
     AND tx.transaction_kind='T1_RELEASE' AND tx.security_id=o.security_id
    CROSS JOIN LATERAL (
        SELECT pg_catalog.array_agg(p ORDER BY p.posting_ordinal) AS rows,
               pg_catalog.array_agg(p.posting_ordinal ORDER BY p.posting_ordinal) AS ordinals,
               pg_catalog.array_agg(p.account_kind::text ORDER BY p.posting_ordinal) AS kinds,
               pg_catalog.array_agg(p.debit ORDER BY p.posting_ordinal) AS debits,
               pg_catalog.array_agg(p.credit ORDER BY p.posting_ordinal) AS credits,
               pg_catalog.array_agg(p.position_lot_id ORDER BY p.posting_ordinal) AS lots,
               pg_catalog.array_agg(p.settlement_obligation_id ORDER BY p.posting_ordinal) AS obligations
        FROM dayu_platform.shadow_ledger_postings p WHERE {_match('p', 'tx', (*_PORTFOLIO, *_TRANSACTION))}
    ) postings
    CROSS JOIN LATERAL (
        SELECT dayu_platform._ledger_native_assert_hashes_v1_internal(tx, 'SETTLEMENT', 'T1_RELEASE', postings.rows)
    ) verified
    WHERE o.tenant_id=:tenant_id AND o.obligation_id=:obligation_id
      AND ({_LEGACY_CLOCK})
      AND o.economic_state='SETTLED' AND c.state='SETTLED' AND c.failure_code IS NULL AND c.closed_at=event.created_at
      AND e.effect_kind='SETTLEMENT' AND e.expected_ledger_transaction_count=1 AND e.expected_ledger_posting_count=2
      AND e.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
          'DAYU_EFFECT_CHILD_MANIFEST_V2', e.child_manifest_bytes
      )
      AND e.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
          'DAYU_EFFECT_BUNDLE_SOURCE_V1',
          pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(e.native), 'UTF8')
      )
      AND tx.transaction_amount_minor=o.quantity AND postings.ordinals=ARRAY[0,1]
      AND postings.kinds=ARRAY['POSITION_AVAILABLE','SETTLEMENT_OBLIGATION']
      AND postings.debits=ARRAY[o.quantity,0] AND postings.credits=ARRAY[0,o.quantity]
      AND postings.lots[1]=o.lot_id AND postings.obligations[2]=o.obligation_id
      AND o.continuation_sha256=dayu_platform._normal_settlement_q021_hash_v1_internal(o)
      AND c.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(c)
      AND event.event_sha256::text=pg_catalog.encode(
          pg_catalog.sha256(dayu_platform.knowledge_settlement_content_preimage_v1(event)), 'hex'
      )
      AND knowledge.knowledge_manifest_root_sha256::text=pg_catalog.encode(pg_catalog.sha256(
          dayu_platform.knowledge_settlement_manifest_preimage_v1(knowledge_head, prior_knowledge, event)
      ), 'hex')
      AND knowledge.knowledge_commit_sha256::text=pg_catalog.encode(pg_catalog.sha256(
          dayu_platform.knowledge_settlement_commit_preimage_v1(knowledge_head, prior_knowledge, event)
      ), 'hex')
      AND a.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1', pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(a),'UTF8')
      )
      AND lot.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1', pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(lot),'UTF8')
      )
"""
_LEGACY_QUERY = text(_QUERY)
_P09_QUERY = text(_QUERY.replace(
    f"AND ({_LEGACY_CLOCK})",
    f"AND ({_LEGACY_CLOCK} OR dayu_platform._read_o15_p09_terminal_clock_v2(event,knowledge))",
))


def read_shadow_settlement(
    connection: Connection, tenant_id: UUID, obligation_id: UUID,
) -> ShadowSettlementReadback:
    """核对一条实际结算，返回可供同截面派生消费的原生身份。

    调用方持有已授权的根事务及对应租户范围。此入口仅执行 SELECT，且要求原
    O15/O44 目录及原生账本核验例程可用。结算父键不闭合时抛固定异常，数据库异常向外传播。
    """
    if not connection.in_transaction() or type(tenant_id) is not UUID or type(obligation_id) is not UUID:
        raise ShadowSettlementReadbackError(_INCOMPLETE)
    keys = {"tenant_id": tenant_id, "obligation_id": obligation_id}
    rows = connection.execute(_LEGACY_QUERY, keys).fetchmany(2)
    if not rows and connection.execute(_P09_AVAILABLE, {
        "signature": _P09_VERIFIER, "digest": _P09_VERIFIER_SHA256,
    }).scalar_one():
        rows = connection.execute(_P09_QUERY, keys).fetchmany(2)
    if len(rows) != 1:
        raise ShadowSettlementReadbackError(_INCOMPLETE)
    return ShadowSettlementReadback(*rows[0])
