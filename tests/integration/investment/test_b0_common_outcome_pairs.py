"""在隔离原 P1/PostgreSQL 验证 O38 三方向收据及提交确认丢失恢复。"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-pairs.sql"
_PIN = "d92603150b92ae8cb8d6a1c891253fa39837ec67b24e211d06e6c73c4a0e6570"
_ACK = "synthetic O38 commit acknowledgement loss"
_INVALID = "COMMON_OUTCOME_PAIR_SOURCE_INVALID"
_ENTRY = text(f"SELECT p.* FROM dayu_platform.generate_pair_delta_v1({forward._CALL_ARGS}) p")
_PERSISTED = text("""
    SELECT * FROM dayu_platform.pair_deltas
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    ORDER BY CASE left_arm_code WHEN 'Q0' THEN 0 ELSE 1 END,right_arm_code
""")
_JSON_ROWS = text("""
    SELECT pg_catalog.to_jsonb(p) AS native, p.delta_value::text AS delta_text
    FROM dayu_platform.pair_deltas p
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
""")
_SOURCES = text("""
    SELECT * FROM dayu_platform.unit_outcomes
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    ORDER BY CASE arm_code WHEN 'Q0' THEN 0 WHEN 'A1' THEN 1 ELSE 2 END
""")
_Row = three._Row
_EXPECTED = tuple[tuple[str, int | None], tuple[str, int | None], tuple[str, int | None]]


def install_pair_delta_fixture(conn: Connection) -> None:
    """参数为已安装 O33 阶段守卫的隔离连接。安装固定摘要，摘要或安装失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _observe_late_rollback(admin: Engine, executor: Engine, keys: _Row) -> None:
    """在实际第三次插入后令事务失败，独立回读前两次也已回滚，偏差时抛断言。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION dayu_platform.test_o38_late_failure() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,pg_temp AS $$
            BEGIN
                IF NEW.left_arm_code='A1' AND current_setting('test.o38_fail',true)='on' AND
                   3=(SELECT count(*) FROM dayu_platform.pair_deltas p
                      WHERE p.tenant_id=NEW.tenant_id AND p.outcome_snapshot_id=NEW.outcome_snapshot_id
                        AND p.unit_id=NEW.unit_id AND p.unit_version=NEW.unit_version) THEN
                    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='SYNTHETIC_O38_THIRD_INSERT';
                END IF;
                RETURN NEW;
            END
            $$;
            CREATE TRIGGER test_o38_late_failure AFTER INSERT ON dayu_platform.pair_deltas
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.test_o38_late_failure()
        """, execution_options=archive._NO_PARAMETERS)
    with pytest.raises(DBAPIError) as failed, executor.begin() as writer:
        v6._tenant(writer, keys)
        writer.exec_driver_sql("SET LOCAL test.o38_fail='on'")
        writer.execute(_ENTRY, keys).all()
    error = failed.value.orig
    assert isinstance(error, Error)
    assert (error.sqlstate, error.diag.message_primary) == ("P0001", "SYNTHETIC_O38_THIRD_INSERT")
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.execute(_PERSISTED, keys).all() == []


def _verify_persisted_hashes(observer: Connection, keys: _Row) -> None:
    """使用 Python 独立重建原生 Q58 规范字节，摘要或十进制表示漂移时抛断言。"""
    observer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    for native, delta_text in observer.execute(_JSON_ROWS, keys).tuples():
        document: dict[str, JsonValue] = dict(native)
        digest = document.pop("comparison_sha256")
        if delta_text is not None:
            assert isinstance(delta_text, str) and delta_text.endswith(".000000000000")
        document["delta_value"] = delta_text
        assert digest == codec._domain_hash("DAYU_OUTCOME_PAIR_ROW_V1", codec._canonical(document))


def _source_row(
    keys: _Row, observation: _Row, eligibility: _Row, metric: int | None,
) -> _Row:
    """从原生 Q76 和 Q12 键构造带合成指标的 Q56，缺失所需字段时抛异常。"""
    observed = terminal._fields(
        observation, (*terminal._OBS_KEYS, *terminal._CP_OBSERVED, "execution_window_id",
                      "checkpoint_id", "checkpoint_version"), "eligible_",
    )
    row: _Row = {
        **terminal._fields(keys, ledger._BOUNDARY),
        **terminal._fields(observation, (*terminal._UNIT, *terminal._ARM)),
        **eligibility,
        **observed,
        **terminal._fields(observation, terminal._PORTFOLIO, "eligible_source_"),
        "algorithm_version": 1,
        "input_manifest_sha256": three._row_digest("O38_FIXTURE_Q56_INPUT", observation),
        "itt_state": "OUTCOME_MISSING" if metric is None else
        ("ELIGIBLE_TRADE" if observation["arm_code"] == "Q0" else "ELIGIBLE_NO_TRADE"),
        "realized_metric_ppm": metric,
        "missing_reason": terminal._FORWARD_ABSENT if metric is None else None,
        "created_at": observation["observed_at"],
    }
    row["outcome_sha256"] = three._row_digest("O38_FIXTURE_Q56", row)
    return row


def _fixture_sources(
    conn: Connection, keys: _Row, unit: _Row, cuts: list[_Row], metrics: tuple[int | None, int | None, int | None],
) -> list[_Row]:
    """参数为已封存截点及三个合成指标。实际保存 Q76 并返回待提交的 Q56，父链不符时抛异常。"""
    eligibility = dict(conn.execute(text(f"""
        SELECT {', '.join(terminal._ELIGIBILITY)} FROM dayu_platform.quant_experiment_units
        WHERE {' AND '.join(f'{key}=:{key}' for key in terminal._UNIT)}
    """), unit).mappings().one())
    stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    result = []
    for cut, metric in zip(cuts, metrics, strict=True):
        if cut["arm_code"] == "Q0":
            observation = terminal._write_observation(conn, terminal._lock_settled_checkpoint(conn, unit, cut), stamp)
        else:
            observation = review._peer_missing_outcome(conn, keys, unit, cut, stamp)
        result.append(_source_row(keys, observation, eligibility, metric))
    return result


def _lose_ack(
    executor: Engine, keys: _Row, monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[_Row], int]:
    """提交首组比较并丢弃确认，返回已写行及原后端 PID，意外故障直接抛出。"""
    real_commit = executor.dialect.do_commit
    first: list[_Row] = []
    pid: int | None = None
    with executor.connect() as writer:
        backend = writer.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """仅在目标后端实际提交完成后模拟确认丢失，其余提交正常返回。"""
            real_commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, keys)
                pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                first.extend(dict(row) for row in writer.execute(_ENTRY, keys).mappings())
        writer.invalidate()
    assert isinstance(pid, int)
    return first, pid


@pytest.mark.parametrize(
    ("metrics", "expected"),
    [
        (
            (None, 2**31 - 1, -(2**31)),
            (("LEFT_MISSING", None), ("LEFT_MISSING", None), ("COMPARABLE", -(2**32 - 1))),
        ),
        ((100, None, None), (("RIGHT_MISSING", None), ("RIGHT_MISSING", None), ("BOTH_MISSING", None))),
    ],
    ids=("left-missing-and-comparable", "right-and-both-missing"),
)
def test_o38_persists_all_native_pairs_and_replays_exactly_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
    metrics: tuple[int | None, int | None, int | None],
    expected: _EXPECTED,
) -> None:
    """用真实 Q53/Q76 和合成 Q56 验证闭合、缺失、算术、权限及独立后端重放。"""
    admin, app = shadow_v6_candidate_pg
    unit, boundary = ingress._install_and_seed(admin)
    keys = {**boundary, **terminal._fields(unit, terminal._UNIT)}
    with admin.begin() as conn:
        settlement._settle(conn, unit)
        settlement._assert_committed_settlement(conn, unit)
        final._install_final(conn)
        install_pair_delta_fixture(conn)
    v6._assert_rejected(app, _ENTRY, keys, "42501", "permission denied for function generate_pair_delta_v1")

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(executor, _ENTRY, keys, "25001", "COMMON_OUTCOME_PAIR_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, _ENTRY, keys, "23514", _INVALID)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            sources = _fixture_sources(conn, keys, unit, cuts, metrics)
            for source in sources[:2]:
                terminal._insert(conn, terminal._OUTCOME, source)
        v6._assert_rejected(rr, _ENTRY, keys, "23514", _INVALID)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_PERSISTED, keys).all() == []
            terminal._insert(conn, terminal._OUTCOME, sources[2])
            committed_sources = conn.execute(_SOURCES, keys).all()
        v6._assert_rejected(rr, _ENTRY, {**keys, "outcome_snapshot_sha256": "f" * 64}, "23514", _INVALID)

        if metrics[0] is None:
            _observe_late_rollback(admin, rr, keys)
        first, first_pid = _lose_ack(rr, keys, monkeypatch)
        with rr.begin() as observer:
            v6._tenant(observer, keys)
            assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != first_pid
            assert [dict(row) for row in observer.execute(_ENTRY, keys).mappings()] == first

    assert tuple((row["left_arm_code"], row["right_arm_code"]) for row in first) == (
        ("Q0", "A1"), ("Q0", "A2"), ("A1", "A2"),
    )
    assert len({row["created_at"] for row in first}) == 1
    assert len({row["comparison_sha256"] for row in first}) == 3
    for row, (left, right), (state, delta) in zip(first, ((0, 1), (0, 2), (1, 2)), expected, strict=True):
        assert (row["left_outcome_sha256"], row["right_outcome_sha256"]) == (
            sources[left]["outcome_sha256"], sources[right]["outcome_sha256"],
        )
        assert row["comparison_state"] == state
        assert row["missing_reason"] == (None if state == "COMPARABLE" else state)
        assert row["delta_value"] == (None if delta is None else Decimal(delta))
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert [dict(row) for row in observer.execute(_PERSISTED, keys).mappings()] == first
        assert observer.execute(_SOURCES, keys).all() == committed_sources
        assert observer.execute(ingress._HEAD, keys).one()[:2] == ("CUT_SEALED", 1)
        _verify_persisted_hashes(observer, keys)
