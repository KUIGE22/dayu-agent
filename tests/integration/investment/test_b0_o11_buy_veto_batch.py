"""验证实际 BUY/O15 与两个 VETO 终态驱动原生 O11 三槽封存。"""

from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o11_buy_veto_fixture import prepare_o11_buy_veto_fixture
from tests.integration.investment.o11_stage_install import install_o11_buy_veto_fixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ACK = "synthetic O11 batch commit acknowledgement loss"
_C9_GUARD = "full88-P2a-C9-transition-authoring-20261024/q062-storage.sql"
_C9_GUARD_SHA = "dda30d2e8fa010fb2503693f0237b8a32fa50ecfd98423c874228968b8c71d4c"
_ENTRY = text("""
    SELECT to_jsonb(p) FROM dayu_platform.stage_o11_buy_veto_batch_v1(
        :tenant,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS character(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS character(64))
    ) p
    ORDER BY array_position(ARRAY['Q0','A1','A2'],p.arm_code::text)
""")
_ARM_ORDER = "array_position(ARRAY['Q0','A1','A2'],arm_code::text)"
_SLOTS = text(f"""
    SELECT to_jsonb(s) FROM dayu_platform.quant_decision_slots s
    WHERE {population._BATCH_KEY} ORDER BY {_ARM_ORDER}
""")
_EVENTS = text(f"""
    SELECT to_jsonb(e) FROM dayu_platform.quant_decision_disposition_events e
    WHERE {population._BATCH_KEY} ORDER BY {_ARM_ORDER},event_ordinal
""")
_PROJECTIONS = text(f"""
    SELECT to_jsonb(p) FROM dayu_platform.quant_decision_disposition_projections p
    WHERE {population._BATCH_KEY} ORDER BY {_ARM_ORDER}
""")
_STAMPS = text(f"""
    SELECT recorded_at FROM dayu_o11_stage.buy_veto_batch_v1 WHERE {population._BATCH_KEY}
""")
_CHECKPOINTS = text(f"""
    SELECT * FROM dayu_platform.unit_arm_continuation_checkpoints
    WHERE {population._BATCH_KEY} ORDER BY {_ARM_ORDER}
""")
_SLOT_COLUMNS = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id",
    "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id",
    "security_id", "arm_id", "arm_code", "decision_slot_id", "execution_window_id", "slot_sha256",
)
_ARMS = ("Q0", "A1", "A2")
_TAGS = ("SLOT_CREATED", "DECISION_BOUND", "EFFECT_CLOSED")
_EVENT_DOMAIN = "DAYU_STAGED_O11_DISPOSITION_EVENT_V1"
_PROJECTION_DOMAIN = "DAYU_STAGED_O11_DISPOSITION_PROJECTION_V1"


def _keys(batch: Row) -> Row:
    """从物理 Q13 抽取完整租户和批次定位参数，字段缺失时抛异常。"""
    return {**batch, "tenant": batch["tenant_id"]}


def _assert_no_stage(conn: Connection, batch: Row) -> None:
    """读取本批次原始 Q13 及 O11 各表，部分提交时抛断言。"""
    assert population._read_batch_projection(conn, batch) == batch
    assert conn.execute(_EVENTS, batch).first() is None
    assert conn.execute(_PROJECTIONS, batch).first() is None
    assert conn.execute(_STAMPS, batch).first() is None


def _assert_retained_batch(
    conn: Connection,
    batch: Row,
    checkpoints: tuple[Row, ...],
    projections: list[dict[str, JsonValue]],
    before: datetime,
    after: datetime,
) -> None:
    """从独立连接重算完整 Q61 链及 Q62，核对批次两次 CAS 与数据库锁后时钟。"""
    assert tuple(dict(row) for row in conn.execute(_CHECKPOINTS, batch).mappings()) == checkpoints
    assert list(conn.execute(_PROJECTIONS, batch).scalars()) == projections
    recorded: datetime = conn.execute(_STAMPS, batch).scalar_one()
    assert before <= recorded <= after
    assert population._read_batch_projection(conn, batch) == {
        **batch,
        "input_state": "FROZEN",
        "input_row_version": 2,
        "sealed_at": recorded,
        "execution_state": "ALL_SLOTS_TERMINAL",
        "execution_row_version": 1,
        "execution_closed_at": recorded,
    }
    assert [row["arm_code"] for row in projections] == list(_ARMS)
    slots: list[dict[str, JsonValue]] = list(conn.execute(_SLOTS, batch).scalars())
    events: list[dict[str, JsonValue]] = list(conn.execute(_EVENTS, batch).scalars())
    assert len(events) == 9
    for arm_index, (arm, slot, checkpoint, projection) in enumerate(
        zip(_ARMS, slots, checkpoints, projections, strict=True),
    ):
        scope = {name: slot[name] for name in _SLOT_COLUMNS}
        assert scope["arm_code"] == checkpoint["arm_code"] == arm
        assert scope["execution_window_id"] == str(checkpoint["execution_window_id"])
        version, digest = checkpoint["checkpoint_version"], checkpoint["checkpoint_sha256"]
        row_version, state = checkpoint["row_version"], checkpoint["state"]
        assert type(version) is int and type(row_version) is int and isinstance(digest, str) and isinstance(state, str)
        source: list[JsonValue] = [str(checkpoint["checkpoint_id"]), version, digest, row_version, state]
        decision = "TREATMENT_TERMINAL" if arm == "Q0" else "NO_TRADE"
        predecessor = "GENESIS"
        for ordinal, (tag, old_state, new_state) in enumerate(zip(
            _TAGS, ("PENDING", "PENDING", decision), ("PENDING", decision, "EFFECT_CLOSED"), strict=True,
        )):
            event = events[3 * arm_index + ordinal]
            stamp = event["occurred_at"]
            assert isinstance(stamp, str) and datetime.fromisoformat(stamp) == recorded
            wire: dict[str, JsonValue] = {
                **scope, "event_ordinal": ordinal, "from_disposition": old_state, "to_disposition": new_state,
                "fallback_code": None, "closed_reason": None, "occurred_at": stamp,
            }
            event_sha = codec._domain_hash(
                _EVENT_DOMAIN, codec._canonical([tag, predecessor, wire, source if ordinal else None]),
            )
            assert event == {**wire, "event_sha256": event_sha}
            predecessor = event_sha
        projection_wire: dict[str, JsonValue] = {
            **scope,
            "last_event_ordinal": 2,
            "last_event_sha256": predecessor,
            "disposition": "EFFECT_CLOSED",
            "fallback_code": None,
            "closed_reason": None,
            "row_version": 2,
            "closed_at": events[3 * arm_index + 2]["occurred_at"],
        }
        assert projection == {
            **projection_wire,
            "projection_sha256": codec._domain_hash(_PROJECTION_DOMAIN, codec._canonical(projection_wire)),
        }


def test_o11_buy_and_two_vetoes_freeze_batch_and_recover_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """证明真实 O15 与两个 VETO 关闭同一批次，并从独立 SYSTEM 连接重放。"""
    admin, app = shadow_v6_candidate_pg
    admin_rr = admin.execution_options(isolation_level="REPEATABLE READ")
    fixture = prepare_o11_buy_veto_fixture(admin, app, monkeypatch, defer_last_peer=True)
    batch = fixture.batch
    keys = _keys(batch)
    with admin.begin() as conn:
        with pytest.raises(DBAPIError) as conflict, conn.begin_nested():
            conn.exec_driver_sql(archive._archived_sql(_C9_GUARD, _C9_GUARD_SHA).decode(),
                                 execution_options=archive._NO_PARAMETERS)
            conn.exec_driver_sql("""
                CREATE TRIGGER tr_q062_storage_v1 BEFORE UPDATE OR DELETE
                ON dayu_platform.quant_decision_disposition_projections
                FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q062_storage_v1()
            """)
            install_o11_buy_veto_fixture(conn)
        v6.runtime._assert_rejection(conflict.value, "55000", "O11_BUY_VETO_INSTALL_CONFLICT")
        install_o11_buy_veto_fixture(conn)
    v6._assert_rejected(app, _ENTRY, keys, "42501", "permission denied for function stage_o11_buy_veto_batch_v1")

    with system.staged_system_engine(admin) as executor:
        v6._assert_rejected(executor, _ENTRY, keys, "25001", "O11_BUY_VETO_REQUIRES_REPEATABLE_READ")
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with pytest.raises(DBAPIError) as foreign_tenant, rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_ENTRY, {**keys, "tenant": uuid4()}).all()
        v6.runtime._assert_rejection(foreign_tenant.value, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        v6._assert_rejected(rr, _ENTRY, {**keys, "decision_batch_sha256": "f" * 64}, "23514",
                            "O11_BUY_VETO_BATCH_INVALID")
        v6._assert_rejected(rr, _ENTRY, keys, "23514", "OUTCOME_O11_TERMINAL_EVIDENCE_INVALID")
        with admin_rr.begin() as observer:
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(observer, keys)
            assert tuple(dict(row) for row in observer.execute(_CHECKPOINTS, batch).mappings()) == fixture.checkpoints
            _assert_no_stage(observer, batch)
        with admin.begin() as conn:
            effect.commit_peer_no_effect(conn, fixture.peers[-1].proposal)
        with admin_rr.begin() as observer:
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(observer, keys)
            checkpoints: tuple[Row, ...] = tuple(dict(row) for row in observer.execute(_CHECKPOINTS, batch).mappings())
            assert [(c["arm_code"], c["state"]) for c in checkpoints] == [
                ("Q0", "SETTLED"), ("A1", "NO_EFFECT_CLOSED"), ("A2", "NO_EFFECT_CLOSED"),
            ]
        real_commit = rr.dialect.do_commit
        first: list[dict[str, JsonValue]] = []
        first_pid: int | None = None
        before: datetime | None = None
        after: datetime | None = None
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """提交真实写入后，仅对目标后端丢弃确认。"""
                real_commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    writer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
                    first_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    before = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                    first.extend(writer.execute(_ENTRY, keys).scalars())
                    after = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                    with admin_rr.begin() as observer:
                        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
                        v6._tenant(observer, keys)
                        _assert_no_stage(observer, batch)
            writer.invalidate()
        assert first and type(first_pid) is int and before is not None and after is not None

    with admin_rr.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        observer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(observer, keys)
        assert observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
        _assert_retained_batch(observer, batch, checkpoints, first, before, after)

    with pytest.raises(DBAPIError) as reopen, admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        conn.execute(text("""
            UPDATE dayu_platform.quant_decision_disposition_projections
            SET closed_at=closed_at+interval '1 second'
            WHERE (tenant_id,decision_batch_id,decision_batch_version)
                =(:tenant_id,:decision_batch_id,:decision_batch_version)
        """), keys)
    v6.runtime._assert_rejection(reopen.value, "55000", "O11_BUY_VETO_PROJECTION_IMMUTABLE")

    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as replay:
            replay.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            v6._tenant(replay, keys)
            assert replay.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
            assert list(replay.execute(_ENTRY, keys).scalars()) == first

    with admin_rr.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        observer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(observer, keys)
        _assert_retained_batch(observer, batch, checkpoints, first, before, after)
