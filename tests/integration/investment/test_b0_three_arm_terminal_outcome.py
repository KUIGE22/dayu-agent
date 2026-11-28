"""用原 P1 验证结算后的共同截点、终态观察及结果物理引用。"""

from datetime import datetime
from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_o15_replay_runtime import (
    _assert_committed_settlement,
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_Row = dict[str, SqlScalar]
_CHECKPOINT = "unit_arm_continuation_checkpoints"
_OBSERVATION = "unit_arm_checkpoint_observation_receipts"
_OUTCOME = "unit_outcomes"
_FORWARD = "common_forward_return_snapshots"
_TABLES = frozenset((_OBSERVATION, _OUTCOME, _FORWARD))
_UNIT = phase._UNIT_KEY
_ARM = ("arm_id", "arm_code")
_PORTFOLIO = genesis._IDENTITY[6:]
_CP_SCOPE = (*_UNIT, *_ARM, *_PORTFOLIO, "execution_window_id", "checkpoint_id", "checkpoint_version")
_OBS_KEYS = ("observation_receipt_id", "observation_receipt_version", "observation_receipt_sha256")
_CP_OBSERVED = ("observed_checkpoint_sha256", "observed_checkpoint_state", "observed_failure_code")
_ELIGIBILITY = (
    "eligibility_result", "eligibility_policy_version", "eligibility_policy_sha256", "eligibility_input_sha256",
    "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256",
)
_OBSERVED_FROM = (
    ("observed_checkpoint_sha256", "checkpoint_sha256"),
    ("observed_checkpoint_state", "state"),
    ("observed_failure_code", "failure_code"),
    ("observed_row_version", "row_version"),
)
_EFFECT_FROM_CP = (
    *((key, key) for key in genesis._IDENTITY),
    *((key, f"last_{key}") for key in (
        *_UNIT[len(phase._EXPERIMENT_KEY):], "execution_window_id", "effect_kind", "effect_ordinal",
        "effect_bundle_version", "effect_bundle_sha256",
    )),
    ("execution_effect_bundle_id", "last_effect_bundle_id"),
)
_FORWARD_ABSENT = "FORWARD_SOURCE_ABSENT"


def _fields(row: _Row, keys: tuple[str, ...], prefix: str = "") -> _Row:
    """参数为原生行、字段与前缀。返回固定字段映射，缺字段时抛异常。"""
    return {f"{prefix}{key}": row[key] for key in keys}


def _insert(conn: Connection, table: str, row: _Row) -> None:
    """参数为隔离连接、固定目标和合成行。写入原 P1 表，无返回值，数据库拒绝时传播异常。"""
    assert table in _TABLES
    conn.execute(text(f"""
        INSERT INTO dayu_platform.{table} ({', '.join(row)})
        VALUES ({', '.join(f':{key}' for key in row)})
    """), row)


def _lock_settled_checkpoint(conn: Connection, scope: _Row, cut: _Row) -> _Row:
    """按单位和截面所属臂锁定终态 Q48，经济锚失配时抛断言。"""
    row = dict(conn.execute(text(f"""
        SELECT c.*, {', '.join(f'e.{key}' for key in ledger._ECONOMIC)}
        FROM dayu_platform.{_CHECKPOINT} c
        JOIN dayu_platform.execution_effect_bundles e ON
          {' AND '.join(f'e.{target}=c.{source}' for target, source in _EFFECT_FROM_CP)}
        WHERE {' AND '.join(f'c.{key}=:{key}' for key in _UNIT)}
          AND c.arm_id=:arm_id AND c.arm_code=:arm_code
        FOR UPDATE OF c
    """), {**scope, **_fields(cut, _ARM)}).mappings().one())
    assert row["state"] == "SETTLED" and row["failure_code"] is None
    assert _fields(row, genesis._IDENTITY) == _fields(cut, genesis._IDENTITY)
    assert _fields(row, ledger._ECONOMIC) == _fields(cut, ledger._ECONOMIC), "Q48 economic anchor differs from Q85"
    return row


def _write_observation(conn: Connection, checkpoint: _Row, stamp: datetime) -> _Row:
    """参数为连接、已锁 Q48 及本次观察时间。保存对应 Q76 并返回全行，失败时抛异常。"""
    created_at, closed_at = checkpoint["created_at"], checkpoint["closed_at"]
    assert isinstance(created_at, datetime) and isinstance(closed_at, datetime)
    assert created_at <= closed_at <= stamp
    observed = {
        **_fields(checkpoint, _CP_SCOPE),
        **{target: checkpoint[source] for target, source in _OBSERVED_FROM},
        "observation_receipt_id": uuid4(), "observation_receipt_version": 1,
        "observed_at": stamp, "created_at": stamp,
    }
    observed["observation_receipt_sha256"] = three._row_digest("Q76", observed)
    _insert(conn, _OBSERVATION, observed)
    return observed


def _write_unit_outcome(
    conn: Connection, boundary: _Row, observed: _Row, eligibility: _Row, *, expected_state: str = "SETTLED",
) -> _Row:
    """参数为连接、边界和实际 Q76、Q12。保存终态 Q56，返回实际插入键，失败时抛异常。"""
    stamp = observed["observed_at"]
    observed_source = {
        **_fields(observed, (*_OBS_KEYS, *_CP_OBSERVED, "execution_window_id", "checkpoint_id",
                            "checkpoint_version"), "eligible_"),
        **_fields(observed, _PORTFOLIO, "eligible_source_"),
    }
    assert observed["observed_checkpoint_state"] == expected_state
    row: _Row = {
        **_fields(boundary, ledger._BOUNDARY), **_fields(observed, (*_UNIT, *_ARM)),
        **eligibility, **observed_source, "algorithm_version": 1,
        "input_manifest_sha256": three._row_digest("Q56_INPUT", observed),
        "itt_state": "OUTCOME_MISSING", "realized_metric_ppm": None, "missing_reason": _FORWARD_ABSENT,
        "created_at": stamp,
    }
    row["outcome_sha256"] = three._row_digest("Q56", row)
    with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
        _insert(conn, _OUTCOME, {**row, "eligible_observed_checkpoint_sha256": "0" * 64})
    assert isinstance(rejected.value.orig, ForeignKeyViolation)
    assert rejected.value.orig.diag.constraint_name == "fk_unit_outcome_eligible_observation_core"
    _insert(conn, _OUTCOME, row)
    return row


def _write_forward_absence(conn: Connection, boundary: _Row, q0: _Row, stamp: datetime) -> None:
    """参数为真实边界、单位和观察时刻。写入零来源的原 Q67 合成记录，失败时抛异常。"""
    common = dict(conn.execute(text("""
        SELECT * FROM dayu_platform.common_outcome_snapshots
        WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='CUT_SEALED'
    """), boundary).mappings().one())
    company, benchmark = uuid4(), uuid4()
    conn.execute(text("INSERT INTO dayu_platform.companies (id, legal_name) VALUES (:id, 'Synthetic benchmark')"),
                 {"id": company})
    conn.execute(text("""
        INSERT INTO dayu_platform.securities (id, company_id, ticker, exchange_mic, security_type, currency)
        VALUES (:id, :company, :ticker, 'XNYS', 'equity', 'USD')
    """), {"id": benchmark, "company": company, "ticker": f"TERM-{benchmark.hex}"})
    source_manifest = codec._canonical([])
    row: _Row = {
        **_fields(q0, _UNIT), **_fields(common, (*ledger._BOUNDARY, *(key for key in ledger._WINDOW
            if key not in {"observation_start_at", "observation_end_at"}), "calendar_snapshot_sha256",
            "corporate_action_snapshot_sha256", "fx_snapshot_sha256", "market_snapshot_sha256")),
        "observation_start_at": common["return_observation_start_at"],
        "observation_end_at": common["return_observation_end_at"],
        "timezone_name": common["return_anchor_timezone"],
        "benchmark_security_id": benchmark, "forward_snapshot_id": uuid4(), "forward_snapshot_version": 1,
        "source_item_count": 0, "source_manifest_bytes": source_manifest,
        "source_manifest_root_sha256": three._digest("Q67_SOURCES", source_manifest),
        "missing_reason": _FORWARD_ABSENT, "state": "SEALED", "row_version": 1,
        "created_at": stamp, "sealed_at": stamp,
    }
    row["forward_snapshot_sha256"] = three._row_digest("Q67", row)
    _insert(conn, _FORWARD, row)


def _read_terminal_outcomes(conn: Connection, boundary: _Row) -> list[tuple[SqlScalar, ...]]:
    """参数为独立读取事务及共同边界。按臂回读 Q48、Q76、Q56 全链，读取失败时抛异常。"""
    rows = conn.execute(text(f"""
        SELECT o.arm_code, cp.state, cp.row_version, o.itt_state, o.realized_metric_ppm, o.missing_reason,
               observed.observed_at, cuts.cut_observed_at, common.snapshot_state
        FROM dayu_platform.{_OUTCOME} o
        JOIN dayu_platform.{_OBSERVATION} observed ON
          {' AND '.join(f'observed.{key}=o.{key}' for key in (*_UNIT, *_ARM))}
          AND {' AND '.join(f'observed.{key}=o.eligible_{key}' for key in (
              *_OBS_KEYS, "execution_window_id", "checkpoint_id", "checkpoint_version",
          ))}
          AND {' AND '.join(f'observed.{key}=o.eligible_source_{key}' for key in _PORTFOLIO)}
          AND {' AND '.join(f'observed.{key} IS NOT DISTINCT FROM o.eligible_{key}' for key in _CP_OBSERVED)}
        JOIN dayu_platform.{_CHECKPOINT} cp ON
          {' AND '.join(f'cp.{key}=observed.{key}' for key in _CP_SCOPE)}
          AND {' AND '.join(f'cp.{source} IS NOT DISTINCT FROM observed.{target}' for target, source in _OBSERVED_FROM)}
        JOIN dayu_platform.common_outcome_ledger_cuts cuts ON
          {' AND '.join(f'cuts.{key}=o.{key}' for key in (*ledger._BOUNDARY, *_ARM))}
          AND {' AND '.join(f'cuts.{key}=observed.{key}' for key in _PORTFOLIO)}
        JOIN dayu_platform.common_outcome_snapshots common ON
          {' AND '.join(f'common.{key}=o.{key}' for key in ledger._BOUNDARY)}
        WHERE o.tenant_id=:tenant_id AND o.outcome_snapshot_id=:outcome_snapshot_id
        ORDER BY array_position(ARRAY['Q0','A1','A2']::text[], o.arm_code::text)
    """), boundary)
    return [tuple(row) for row in rows]


def test_post_settlement_cut_binds_terminal_unit_and_explicit_forward_absence(normal_settlement_pg: Engine) -> None:
    """参数为原 P1 隔离引擎。核验真实 O15 后的共同截面和终态记录，无返回值，漂移时抛断言。"""
    engine = normal_settlement_pg
    q0 = _seed_obligation(engine, full_history=True)
    three._seed_peer_portfolios(engine, q0)
    with engine.begin() as conn:
        _settle(conn, q0)
    with engine.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        _assert_committed_settlement(conn, q0)
        boundary, cuts, end = three._seal_fixture_cut(
            conn, _fields(q0, three._EXPERIMENT), q0, ordinals=(4, 1, 1),
            tail_kinds=("T1_RELEASE", "OPENING", "OPENING"), post_settlement=True, forward_count=1,
        )
        assert all(cut["cut_observed_at"] == end for cut in cuts)
        eligibility = dict(conn.execute(text(f"""
            SELECT {', '.join(_ELIGIBILITY)} FROM dayu_platform.quant_experiment_units
            WHERE {' AND '.join(f'{key}=:{key}' for key in _UNIT)} FOR UPDATE
        """), q0).mappings().one())
        assert eligibility["eligibility_result"] == "ELIGIBLE"
        _write_forward_absence(conn, boundary, q0, end)
        cut = cuts[0]
        previous = ledger._tail(conn, q0, 3)
        earlier_cut = {**cut, **dict(zip(ledger._ECONOMIC, previous[:3], strict=True))}
        with pytest.raises(AssertionError, match="Q48 economic anchor differs from Q85"):
            _lock_settled_checkpoint(conn, q0, earlier_cut)
        checkpoint = _lock_settled_checkpoint(conn, q0, cut)
        _write_unit_outcome(conn, boundary, _write_observation(conn, checkpoint, end), eligibility)

    engine.dispose()
    with engine.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        rows = _read_terminal_outcomes(conn, boundary)
        assert len(rows) == 1 and rows[0][:2] == ("Q0", "SETTLED")
        assert rows[0][3:] == ("OUTCOME_MISSING", None, _FORWARD_ABSENT, end, end, "CUT_SEALED")
        assert tuple(conn.execute(text("""
            SELECT forward.state, forward.missing_reason, forward.source_item_count, forward.source_manifest_bytes,
                   forward.observation_end_at, common.expected_forward_snapshot_count, common.sealed_at
            FROM dayu_platform.common_forward_return_snapshots forward
            JOIN dayu_platform.common_outcome_snapshots common USING (
                tenant_id, experiment_id, experiment_version, experiment_config_sha256,
                outcome_snapshot_id, outcome_snapshot_version, outcome_snapshot_sha256, horizon_id,
                cost_cutoff_at, cost_set_id, cost_set_version, cost_set_sha256, evaluation_version
            )
            WHERE forward.tenant_id=:tenant_id AND forward.outcome_snapshot_id=:outcome_snapshot_id
        """), boundary).one()) == ("SEALED", _FORWARD_ABSENT, 0, b"[]", end, 1, None)
