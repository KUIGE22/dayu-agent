"""验证 BUY、双 VETO、真实费用和原生同截点账本。"""

from datetime import datetime
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as native_cut
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as metrics
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_native_cost_population as native_cost
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o11_buy_veto_batch as o11
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_protected_shared_outcome_cut as shared
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_cost_cuts as cost_cuts
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o10_buy_veto_assessed_cost_fixture import (
    prepare_o10_buy_veto_assessed_source,
    seal_o10_buy_veto_assessed_cost,
)
from tests.integration.investment.o10_stage_install import install_o10_buy_veto_population_fixture
from tests.integration.investment.o11_buy_veto_fixture import O11BuyVetoFixture, prepare_o11_buy_veto_fixture
from tests.integration.investment.o11_stage_install import install_o11_buy_veto_fixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ACK = "synthetic O10 and O09 outer commit acknowledgement loss"
_E_ARGS = """
    :tenant,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS character(64))
"""
_B_ARGS = """
    :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS character(64))
"""
_O10 = text(f"SELECT u.* FROM dayu_platform.stage_o10_buy_veto_unit_v1({_E_ARGS},{_B_ARGS}) u")
_O09 = text(f"SELECT e.* FROM dayu_platform.freeze_o09_buy_veto_population_v1({_E_ARGS}) e")
_Q10_XID = text(f"""
    SELECT xmin::text::bigint FROM dayu_platform.quant_experiments WHERE {population._PARENT_KEY}
""")
_Q12_XID = text(f"""
    SELECT xmin::text::bigint FROM dayu_platform.quant_experiment_units WHERE {population._UNIT_KEY}
""")
_Q12_WIRE = text(f"""
    SELECT to_jsonb(u) FROM dayu_platform.quant_experiment_units u WHERE {population._UNIT_KEY}
""")
_UNIT_STAGE = text(f"""
    SELECT to_jsonb(initial_unit),decision_manifest_sha256,checkpoint_manifest_sha256,recorded_at
    FROM dayu_o10_stage.buy_veto_unit_v1 WHERE {population._BATCH_KEY}
""")
_Q53 = text("""
    SELECT s.* FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_Q85_XMINS = text("""
    SELECT xmin::text::bigint FROM dayu_platform.common_outcome_ledger_cuts
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
""")
_TRANSITION_DOMAIN = "DAYU_STAGED_O10_BUY_VETO_TRANSITION_V1"
_SCOPE = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id",
    "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id",
    "security_id", "unit_ordinal",
)
_BATCH_META = (
    "unit_manifest_root_sha256", "slot_manifest_root_sha256", "expected_unit_count", "eligible_unit_count",
    "ineligible_unit_count", "expected_slot_count",
)
_ELIGIBILITY = (
    "eligibility_result", "ineligible_reason", "eligibility_policy_version", "eligibility_policy_sha256",
    "eligibility_input_sha256", "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256",
)


def _assert_unadvanced(
    conn: Connection, keys: Row, experiment: Row, unit: Row, original_xmins: tuple[int, int],
) -> None:
    """独立读取 Q10 与 Q12，断言所见仍为本次事务前的完整物理值。"""
    assert cas._read(conn, cas._EXPERIMENT, keys) == experiment
    assert cas._read(conn, cas._UNIT, keys) == unit
    assert _row_versions(conn, keys) == original_xmins
    assert conn.execute(_UNIT_STAGE, keys).first() is None


def _row_versions(conn: Connection, keys: Row) -> tuple[int, int]:
    """读取两个物理元组的 xmin。允许例程内部使用子事务，检查重放保留原元组。"""
    experiment_xmin = conn.execute(_Q10_XID, keys).scalar_one()
    unit_xmin = conn.execute(_Q12_XID, keys).scalar_one()
    assert type(experiment_xmin) is int and type(unit_xmin) is int
    return experiment_xmin, unit_xmin


def _wire_values(row: Row, fields: tuple[str, ...]) -> list[JsonValue]:
    """按固定字段顺序形成 JSON 值，UUID 使用规范文本，其余原生类型须精确匹配。"""
    values: list[JsonValue] = []
    for name in fields:
        value = row[name]
        if isinstance(value, UUID):
            value = str(value)
        assert value is None or isinstance(value, str) or type(value) is int
        values.append(value)
    return values


def _transition_digests(conn: Connection, fixture: O11BuyVetoFixture) -> tuple[str, str]:
    """独立从 Q14/Q61/Q62 与原生 Q48 重算 O10 两个边的完整前像及摘要。"""
    batch = fixture.batch
    slots: list[dict[str, JsonValue]] = list(conn.execute(o11._SLOTS, batch).scalars())
    events: list[dict[str, JsonValue]] = list(conn.execute(o11._EVENTS, batch).scalars())
    projections: list[dict[str, JsonValue]] = list(conn.execute(o11._PROJECTIONS, batch).scalars())
    assert len(events) == 9
    decisions: list[JsonValue] = []
    completions: list[JsonValue] = []
    for index, (arm, slot, checkpoint, projection) in enumerate(
        zip(o11._ARMS, slots, fixture.checkpoints, projections, strict=True),
    ):
        decision = events[3 * index + 1]
        terminal = events[3 * index + 2]
        assert arm == slot["arm_code"] == checkpoint["arm_code"] == projection["arm_code"]
        assert slot["execution_window_id"] == str(checkpoint["execution_window_id"])
        assert slot["decision_slot_id"] == decision["decision_slot_id"] == terminal["decision_slot_id"]
        assert terminal["event_sha256"] == projection["last_event_sha256"]
        decisions.append([
            arm, slot["arm_id"], slot["decision_slot_id"], slot["execution_window_id"], slot["slot_sha256"],
            decision["event_sha256"],
        ])
        completions.append([
            arm, *_wire_values(checkpoint, ("checkpoint_id", "checkpoint_version", "checkpoint_sha256", "state",
                                            "row_version")), terminal["event_sha256"], projection["projection_sha256"],
        ])
    scope = _wire_values(fixture.unit, _SCOPE)
    batch_meta = _wire_values(batch, _BATCH_META)
    eligibility = _wire_values(fixture.unit, _ELIGIBILITY)
    old_manifest = fixture.unit["transition_source_manifest_sha256"]
    assert isinstance(old_manifest, str)
    first = codec._domain_hash(_TRANSITION_DOMAIN, codec._canonical([
        scope, ["ELIGIBLE", 1, old_manifest, "DECIDED", 2, "ELIGIBLE_DECISION"], batch_meta, eligibility, decisions,
    ]))
    second = codec._domain_hash(_TRANSITION_DOMAIN, codec._canonical([
        scope, ["DECIDED", 2, first, "OUTCOME_PENDING", 3, "CHECKPOINT_COMPLETION"],
        batch_meta, eligibility, completions,
    ]))
    return first, second


def _assert_frozen(
    conn: Connection,
    keys: Row,
    fixture: O11BuyVetoFixture,
    initial_wire: dict[str, JsonValue],
    experiment: Row,
    first_unit: Row,
    first_experiment: Row,
    xmins: tuple[int, int],
    began_at: datetime,
    ended_at: datetime,
) -> None:
    """重读 Q10 和 Q12，独立构造原生 QPOP 根，验证实际写入元组及数据库时钟。"""
    assert cas._read(conn, cas._UNIT, keys) == first_unit
    assert cas._read(conn, cas._EXPERIMENT, keys) == first_experiment
    assert _row_versions(conn, keys) == xmins
    retained_before, decision_manifest, final_manifest, unit_stamp = conn.execute(_UNIT_STAGE, keys).one()
    assert retained_before == initial_wire
    assert (decision_manifest, final_manifest) == _transition_digests(conn, fixture)
    assert isinstance(unit_stamp, datetime)
    sealed = first_experiment["sealed_at"]
    assert isinstance(sealed, datetime) and began_at <= unit_stamp <= sealed <= ended_at
    assert (first_unit["unit_state"], first_unit["row_version"], first_unit["last_transition_source_kind"]) == (
        "OUTCOME_PENDING", 3, "CHECKPOINT_COMPLETION",
    )
    assert first_unit == {
        **fixture.unit,
        "unit_state": "OUTCOME_PENDING",
        "row_version": 3,
        "last_transition_source_kind": "CHECKPOINT_COMPLETION",
        "transition_source_manifest_sha256": final_manifest,
    }
    assert population._members(conn, keys) == [first_unit]
    assert population._root(experiment, [fixture.unit]) == population._root(experiment, [first_unit])
    experiment_version = experiment["row_version"]
    assert type(experiment_version) is int
    assert first_experiment == {
        **experiment,
        "state": "FROZEN",
        "row_version": experiment_version + 1,
        "sealed_at": sealed,
        "frozen_materialized_unit_count": 1,
        "frozen_materialized_unit_manifest_root_sha256": population._root(experiment, [first_unit]),
    }


def _assert_ledger_cut(conn: Connection, cut: Row, effect: Row, *, head: int, tail: int, kind: str) -> None:
    """读取原生 Q74、Q19 和 Q20，比较三元经济头与截点的完整账本摘要。"""
    assert all(cut[key] == effect[key] for key in (*ledger._IDENTITY, *ledger._ECONOMIC))
    authority = ledger._tail(conn, cut, head)
    assert authority[:3] == tuple(cut[key] for key in ledger._ECONOMIC)
    assert authority[0] == head and authority[3] == tail and authority[-1] == kind
    assert authority[3:-1] == tuple(cut[key] for key in metrics._TAIL_KEYS)
    frames: list[JsonValue] = []
    last_transaction: JsonValue = None
    for raw, tx_id, version, fingerprint in conn.execute(shared._TRANSACTIONS, cut):
        last_transaction = loads(raw, parse_int=str, parse_float=str)
        postings: list[JsonValue] = [
            loads(posting, parse_int=str, parse_float=str)
            for posting in conn.execute(shared._POSTINGS, {
                "tenant_id": cut["tenant_id"], "ledger_transaction_id": tx_id,
                "transaction_version": version, "transaction_fingerprint": fingerprint,
            }).scalars()
        ]
        assert postings
        frames.append([last_transaction, postings])
    assert last_transaction is not None
    assert cut["ledger_root_sha256"] == codec._domain_hash("DAYU_OUTCOME_LEDGER_PREFIX_V1", codec._canonical(frames))
    assert cut["last_ledger_transaction_sha256"] == codec._domain_hash(
        "DAYU_OUTCOME_LEDGER_TAIL_V1", codec._canonical(last_transaction),
    )


def _seal_assessed_common_cut(
    admin: Engine, app: Engine, fixture: O11BuyVetoFixture, frozen: Row, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """将实际开票后的 O43 费用和原生 O09 人口绑定到 Q53，调用真实 SYSTEM 生成并重放三条 Q85。"""
    assessed = seal_o10_buy_veto_assessed_cost(admin, fixture.unit, monkeypatch, evaluation_version=1)
    actual, cost, cut = assessed.resolution, assessed.cost, assessed.cut
    assert (actual["cost_resolution_version"], actual["billing_status"], actual["effective_cost_basis"],
            actual["effective_charge_minor"], actual["adjustment_minor"]) == (2, "MATCHED", "ACTUAL", 3, -1)
    assert all(actual[f"billing_source_{key}"] == assessed.matched[f"match_{key}"]
               for key in ("id", "version", "sha256"))
    assert (cost["state"], cost["expected_invocation_count"], cost["total_effective_cost_minor"]) == ("SEALED", 1, 3)
    assert all(cut[key] == cost[key] for key in (*metrics._COST_KEY, "cost_knowledge_cut_id",
                                                "cost_knowledge_cut_version", "cost_knowledge_cut_sha256"))
    assert all(cut[key] == actual[key] for key in native_cost._COMMIT)
    assert all(assessed.allocation[key] == actual[key] for key in native_cost._RESOLUTION)
    experiment = {name: frozen[name] for name, _ in population._EXPERIMENT_FIELDS}
    population_key: Row = {
        "materialized_unit_count": frozen["frozen_materialized_unit_count"],
        "materialized_unit_manifest_root_sha256": frozen["frozen_materialized_unit_manifest_root_sha256"],
    }
    with admin.begin() as conn:
        keys = shared._make_draft(conn, experiment, population_key, cost)
        assert cas._read(conn, cas._EXPERIMENT, keys) == frozen
        assert conn.execute(native_cut._CUT_COUNT, keys).scalar_one() == 0
    v6._assert_rejected(app, native_cut._CUT, keys, "42501", "permission denied for function seal_common_outcome_snapshot_v1")
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            results = native_cut.conn_rows(conn, keys)
            xid: int = conn.exec_driver_sql("SELECT pg_current_xact_id()::text::bigint").scalar_one()
            backend_pid: int = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
    assert [row["arm_code"] for row in results] == list(o11._ARMS)
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != backend_pid
        assert cas._read(conn, cas._EXPERIMENT, keys) == frozen
        snapshot = conn.execute(_Q53, keys).mappings().one()
        assert (snapshot["snapshot_state"], snapshot["row_version"], snapshot["sealed_at"]) == ("CUT_SEALED", 1, None)
        assert all(snapshot[key] == value for key, value in population_key.items())
        assert all(snapshot[key] == cost[key] for key in (*metrics._COST_KEY, "cost_set_sha256"))
        assert snapshot["cost_cutoff_at"] <= snapshot["as_of_at"] <= snapshot["cut_sealed_at"]
        assert snapshot["expected_forward_snapshot_count"] == 0
        entries = list(conn.execute(cost_cuts._Q71_ROWS, cost).mappings())
        assert len(entries) == cost["expected_entry_count"] and entries
        assert sum(entry["arm_allocated_minor"] or entry["shared_allocated_minor"] or 0 for entry in entries) == 3
        assert all(entry[key] == actual[key] for entry in entries for key in (*native_cost._RESOLUTION, *native_cost._COMMIT))
        wires = [loads(raw) for raw in conn.execute(shared._STORED, keys).scalars()]
        for receipt, wire, effect, head, tail, kind in zip(
            results, wires, fixture.terminal_effects, (4, 2, 2), (4, 1, 1), ("T1_RELEASE", "OPENING", "OPENING"),
            strict=True,
        ):
            assert all(receipt[key] == snapshot[key] for key in ledger._BOUNDARY)
            assert receipt["cut_transaction_snapshot_xid"] == wire["cut_transaction_snapshot_xid"] == xid
            assert receipt["cut_observed_at"] == receipt["created_at"] == snapshot["cut_sealed_at"]
            cut_sha = wire.pop("ledger_cut_sha256")
            assert cut_sha == receipt["ledger_cut_sha256"] == codec._domain_hash(
                "DAYU_OUTCOME_ARM_LEDGER_CUT_V1", codec._canonical(wire),
            )
            _assert_ledger_cut(conn, receipt, effect, head=head, tail=tail, kind=kind)
        assert snapshot["ledger_cut_manifest_root_sha256"] == codec._domain_hash(
            "DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1",
            codec._canonical([[str(row["arm_code"]), str(row["ledger_cut_sha256"])] for row in results]),
        )
        cut_xmins = tuple(conn.execute(_Q85_XMINS, keys).scalars())
        assert len(cut_xmins) == 3
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != backend_pid
            assert native_cut.conn_rows(conn, keys) == results
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        assert tuple(conn.execute(_Q85_XMINS, keys).scalars()) == cut_xmins


def test_o10_o09_buy_veto_population_replays_one_actual_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在真实结算和 VETO 后推进 O10/O09，验证先决拒绝、外层原子性及独立重放。"""
    admin, app = shadow_v6_candidate_pg
    fixture = prepare_o11_buy_veto_fixture(admin, app, monkeypatch, prepare_assessment=prepare_o10_buy_veto_assessed_source)
    unit = fixture.unit
    keys = {**unit, **o11._keys(fixture.batch)}
    admin_rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with admin.begin() as conn:
        install_o11_buy_veto_fixture(conn)
        install_o10_buy_veto_population_fixture(conn)
        v6._tenant(conn, keys)
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        experiment = cas._read(conn, cas._EXPERIMENT, keys)
        initial_wire: dict[str, JsonValue] = conn.execute(_Q12_WIRE, keys).scalar_one()
        old_xmins = _row_versions(conn, keys)
        _assert_unadvanced(conn, keys, experiment, unit, old_xmins)
    assert experiment["state"] == "RUNNING"
    assert experiment["sealed_at"] is None
    v6._assert_rejected(app, _O10, keys, "42501", "permission denied for function stage_o10_buy_veto_unit_v1")
    v6._assert_rejected(app, _O09, keys, "42501", "permission denied for function freeze_o09_buy_veto_population_v1")

    with system.staged_system_engine(admin) as executor:
        v6._assert_rejected(executor, _O10, keys, "25001", "O10_BUY_VETO_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(executor, _O09, keys, "25001", "O09_BUY_VETO_REQUIRES_REPEATABLE_READ")
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _O10, keys, "23514", "O10_BUY_VETO_UNIT_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert len(conn.execute(o11._ENTRY, keys).all()) == 3
        v6._assert_rejected(rr, _O09, keys, "23514", "O09_BUY_VETO_POPULATION_INVALID")
        with pytest.raises(DBAPIError) as rejected_freeze, rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_O10, keys).mappings().one()["unit_state"] == "OUTCOME_PENDING"
            conn.execute(_O09, {**keys, "experiment_config_sha256": "f" * 64}).one()
        v6.runtime._assert_rejection(rejected_freeze.value, "23514", "O09_BUY_VETO_POPULATION_INVALID")
        with admin_rr.begin() as observer:
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(observer, keys)
            _assert_unadvanced(observer, keys, experiment, unit, old_xmins)

        real_commit = rr.dialect.do_commit
        first_unit: Row = {}
        first_experiment: Row = {}
        first_pid: int | None = None
        began_at: datetime | None = None
        ended_at: datetime | None = None
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """外层事务真实提交后，仅对指定写入后端丢弃确认。"""
                real_commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    began_at = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                    first_unit = dict(writer.execute(_O10, keys).mappings().one())
                    first_experiment = dict(writer.execute(_O09, keys).mappings().one())
                    ended_at = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                    with admin_rr.begin() as observer:
                        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
                        v6._tenant(observer, keys)
                        _assert_unadvanced(observer, keys, experiment, unit, old_xmins)
            writer.invalidate()
        assert type(first_pid) is int and first_unit and first_experiment
        assert began_at is not None and ended_at is not None

    with admin_rr.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        observer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(observer, keys)
        assert observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
        xmins = _row_versions(observer, keys)
        assert all(first != old for first, old in zip(xmins, old_xmins, strict=True))
        _assert_frozen(observer, keys, fixture, initial_wire, experiment, first_unit, first_experiment, xmins,
                       began_at, ended_at)

    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as replay:
            v6._tenant(replay, keys)
            assert replay.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
            assert dict(replay.execute(_O10, keys).mappings().one()) == first_unit
            assert dict(replay.execute(_O09, keys).mappings().one()) == first_experiment

    with admin_rr.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        observer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(observer, keys)
        _assert_frozen(observer, keys, fixture, initial_wire, experiment, first_unit, first_experiment, xmins,
                       began_at, ended_at)

    _seal_assessed_common_cut(admin, app, fixture, first_experiment, monkeypatch)
