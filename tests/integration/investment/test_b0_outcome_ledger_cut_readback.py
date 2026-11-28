"""在隔离 PG16 复核原 §13.1 的账本截面尾项及物理边界键。"""

from sqlalchemy import Connection, Engine, text

from tests.integration.investment.test_b0_o15_replay_runtime import (
    _assert_committed_settlement,
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_b0_portfolio_genesis_foreign_keys import _IDENTITY
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_BOUNDARY = (
    *_IDENTITY[:4], "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256",
    "horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
)
_ECONOMIC = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_AUTHORITY = ("authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256")
_TRANSACTION = ("economic_transaction_ordinal", "ledger_transaction_id", "transaction_version", "transaction_fingerprint")
_WINDOW = (
    "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256", "threshold_policy_version",
    "threshold_policy_sha256", "return_method_version", "return_window_seconds", "return_anchor_kind",
    "return_anchor_timezone", "observation_start_at", "observation_end_at", "return_anchor_identity_sha256",
    "brief_policy_version", "brief_policy_sha256", "billing_limitation_mode", "evaluation_policy_sha256",
)
_FOREIGN_KEYS = {
    "fk_ledger_cut_common_boundary": (
        "common_outcome_ledger_cuts", "common_outcome_snapshots", "f", _BOUNDARY, _BOUNDARY,
    ),
    "fk_ledger_cut_economic_commit": (
        "common_outcome_ledger_cuts", "shadow_projection_receipts", "f", (*_IDENTITY, *_ECONOMIC),
        (*_IDENTITY, *_AUTHORITY),
    ),
    "fk_ledger_cut_last_transaction_identity": (
        "common_outcome_ledger_cuts", "shadow_ledger_transactions", "s",
        (*_IDENTITY, *(f"last_transaction_{column}" for column in _ECONOMIC),
         "last_economic_transaction_ordinal", *_TRANSACTION[1:]),
        (*_IDENTITY, *_ECONOMIC, *_TRANSACTION),
    ),
    "fk_forward_common_boundary": (
        "common_forward_return_snapshots", "common_outcome_snapshots", "f", _BOUNDARY, _BOUNDARY,
    ),
    "fk_forward_evaluation_policy": (
        "common_forward_return_snapshots", "common_outcome_snapshots", "f", (*_BOUNDARY[:7], *_WINDOW),
        (*_BOUNDARY[:7], *(
            f"return_{column}" if column in {"observation_start_at", "observation_end_at"} else column
            for column in _WINDOW
        )),
    ),
}
_KEY_CATALOG = text("""
SELECT con.conname::text, child.relname::text, parent.relname::text, con.confmatchtype::text,
       array_agg(child_att.attname::text ORDER BY key.ordinal),
       array_agg(parent_att.attname::text ORDER BY key.ordinal)
FROM pg_catalog.pg_constraint AS con
JOIN pg_catalog.pg_class AS child ON child.oid=con.conrelid
JOIN pg_catalog.pg_class AS parent ON parent.oid=con.confrelid
CROSS JOIN LATERAL pg_catalog.generate_subscripts(con.conkey, 1) AS key(ordinal)
JOIN pg_catalog.pg_attribute AS child_att
  ON child_att.attrelid=child.oid AND child_att.attnum=con.conkey[key.ordinal]
JOIN pg_catalog.pg_attribute AS parent_att
  ON parent_att.attrelid=parent.oid AND parent_att.attnum=con.confkey[key.ordinal]
WHERE child.relnamespace='dayu_platform'::regnamespace AND parent.relnamespace=child.relnamespace
  AND con.conname=ANY(:names) AND con.contype='f'
  AND con.convalidated AND NOT con.condeferrable
GROUP BY con.conname, child.relname, parent.relname, con.confmatchtype
""")
_SCOPE = " AND ".join(f"cut.{column}=:{column}" for column in _IDENTITY)
_LEDGER = " AND ".join(f"tx.{column}=cut.{column}" for column in _IDENTITY)
_TAIL = text(f"""
SELECT cut.authority_commit_ordinal, cut.authority_manifest_root_sha256, cut.authority_commit_sha256,
       tail.economic_commit_ordinal, tail.economic_manifest_root_sha256, tail.economic_commit_sha256,
       tail.economic_transaction_ordinal, tail.ledger_transaction_id, tail.transaction_version,
       tail.transaction_fingerprint, tail.transaction_kind
FROM dayu_platform.shadow_projection_receipts AS cut
LEFT JOIN LATERAL (
    SELECT tx.economic_commit_ordinal, tx.economic_manifest_root_sha256, tx.economic_commit_sha256,
           tx.economic_transaction_ordinal, tx.ledger_transaction_id, tx.transaction_version,
           tx.transaction_fingerprint, tx.transaction_kind
    FROM dayu_platform.shadow_ledger_transactions AS tx
    WHERE {_LEDGER} AND tx.economic_commit_ordinal <= cut.authority_commit_ordinal
    ORDER BY tx.economic_commit_ordinal DESC, tx.economic_transaction_ordinal DESC
    LIMIT 1
) AS tail ON true
WHERE {_SCOPE} AND cut.subject_kind='ECONOMIC_COMMIT' AND cut.authority_commit_ordinal=:cut
""")


def _tail(conn: Connection, scope: dict[str, SqlScalar], ordinal: int) -> tuple[SqlScalar, ...]:
    """按固定组合范围和 Q74 序号读取 Q19 尾项。缺失或重复父项时抛数据库查询异常。"""
    return tuple(conn.execute(_TAIL, {**scope, "cut": ordinal}).one())


def test_original_economic_prefix_excludes_later_settlement_and_other_portfolio(normal_settlement_pg: Engine) -> None:
    """使用真实 O15 合成历史验证截面尾项排序及 Q53/Q67/Q85 的原物理外键。"""
    engine = normal_settlement_pg
    obligation = _seed_obligation(engine, full_history=True)
    peer = _seed_obligation(engine, full_history=True)
    reader = engine.execution_options(isolation_level="REPEATABLE READ")
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        observed = {
            name: (child, parent, match, tuple(child_columns), tuple(parent_columns))
            for name, child, parent, match, child_columns, parent_columns in conn.execute(
                _KEY_CATALOG, {"names": list(_FOREIGN_KEYS)}
            )
        }
        assert observed == _FOREIGN_KEYS
        genesis = _tail(conn, obligation, 0)
        assert genesis[:1] == (0,) and genesis[3:] == (None,) * 8
        at_fill = _tail(conn, obligation, 3)
        assert at_fill[:3] == at_fill[3:6]
        assert at_fill[6:] == (
            2, obligation["ledger_transaction_id"], obligation["transaction_version"],
            obligation["transaction_fingerprint"], "T1_CREATE",
        )
        other = _tail(conn, peer, 3)
        assert other[7] == peer["ledger_transaction_id"] and other[7] != at_fill[7]

    with engine.begin() as conn:
        _settle(conn, obligation)
    with engine.begin() as conn:
        _assert_committed_settlement(conn, obligation)

    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert _tail(conn, obligation, 3) == at_fill
        assert _tail(conn, peer, 3) == other
        after = _tail(conn, obligation, 4)
        assert after[:3] == after[3:6] and after[0] == 4
        assert after[-1] == "T1_RELEASE" and after[7] != at_fill[7]
