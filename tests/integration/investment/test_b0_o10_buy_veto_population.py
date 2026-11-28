"""验证 BUY、双 VETO、真实费用和原生同截点账本。"""

from datetime import datetime
from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.postgres_published_briefs import BriefDecisionAction
from tests.integration.investment import held_buy_veto_o42_fixture as o42
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_forward_missing as forward_owner
from tests.integration.investment import test_b0_common_outcome_cut as native_cut
from tests.integration.investment import test_b0_common_outcome_final as final_owner
from tests.integration.investment import test_b0_common_outcome_held_valuation as held_value
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as metrics
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5 as coinstall
from tests.integration.investment import test_b0_native_cost_population as native_cost
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as o44
from tests.integration.investment import test_b0_o11_buy_veto_batch as o11
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_p09_o15_terminal_integration as p09_terminal
from tests.integration.investment import test_b0_portfolio_outcome_held as held_outcome
from tests.integration.investment import test_b0_protected_shared_outcome_cut as shared
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_cost_cuts as cost_cuts
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_unit_outcome_realized as realized
from tests.integration.investment.held_buy_veto_evaluation_fixture import (
    assert_buy_veto_evaluation_waits_for_sealed_outcome,
    evaluate_held_buy_veto_fixture,
    install_held_buy_veto_evaluation_fixture,
)
from tests.integration.investment.held_buy_veto_human_ack_fixture import (
    append_held_buy_veto_incident_fixture,
    approve_held_buy_veto_human_publication_fixture,
    publish_and_ack_held_buy_veto_brief_fixture,
)
from tests.integration.investment.held_buy_veto_market_fixture import (
    assert_held_buy_veto_metrics,
    bind_held_buy_veto_market_fixture,
)
from tests.integration.investment.held_buy_veto_o42_fixture import (
    approve_held_buy_veto_ledger_gate_fixture,
    install_held_buy_veto_o42_fixture,
    prepare_held_buy_veto_o42_policy_fixture,
    seal_held_buy_veto_brief_inputs,
)
from tests.integration.investment.held_buy_veto_publication_fixture import publish_held_buy_veto_outcome
from tests.integration.investment.held_buy_veto_stage_install import (
    install_held_buy_veto_stage_fixture,
    prepare_held_buy_veto_policy_fixture,
)
from tests.integration.investment.o10_buy_veto_assessed_cost_fixture import (
    prepare_o10_buy_veto_assessed_source,
    seal_o10_buy_veto_assessed_cost,
)
from tests.integration.investment.o10_stage_install import install_o10_buy_veto_population_fixture
from tests.integration.investment.o11_buy_veto_fixture import O11BuyVetoFixture, prepare_o11_buy_veto_fixture
from tests.integration.investment.o11_stage_install import install_o11_buy_veto_fixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
)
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
_EVALUATION_SCOPE = (*(name for name, _ in population._EXPERIMENT_FIELDS), "evaluation_version")
_OUTCOME_KEY = ("outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256")
_BRIEF_INPUT_KEY = ("brief_input_id", "brief_input_version", "brief_input_sha256")
_BRIEF_KEY = ("brief_id", "brief_version", "brief_sha256")
_OUTCOME_TABLES = (
    ("common_outcome_snapshots", _OUTCOME_KEY),
    ("human_decision_brief_inputs", _BRIEF_INPUT_KEY),
    ("human_decision_briefs", _BRIEF_KEY),
)
_Q68_SCOPE = (*o42._SCOPE, *_BRIEF_INPUT_KEY)
_Q69_SCOPE = (*_Q68_SCOPE, *_BRIEF_KEY)
_PUBLISHED_ACKS = text(f"""
    SELECT a.operation_id,a.actor_id,x.token_id,sa.session_id,p.claim_sha256,
           proof.approval_id,proof.issuer_id,proof.issuer_login_oid::bigint,
           revoked.revoked_at,decision.action_code AS decision
    FROM dayu_platform.common_outcome_snapshots AS snapshot
    JOIN dayu_platform.human_decision_brief_inputs AS input USING ({",".join(o42._SCOPE)})
    JOIN dayu_platform.human_decision_briefs AS brief USING ({",".join(_Q68_SCOPE)})
    JOIN dayu_shadow_execution.published_brief_acknowledgements_v1 AS a USING ({",".join(_Q69_SCOPE)})
    JOIN dayu_shadow_execution.human_review_actions AS x USING ({",".join(_Q68_SCOPE)},actor_id,operation_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_session_acks_v1 AS sa USING (tenant_id,actor_id,operation_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_sessions_v1 AS p
        ON (p.tenant_id,p.session_id,p.actor_id,p.operation_id)=(sa.tenant_id,sa.session_id,sa.actor_id,sa.operation_id)
       AND (p.brief_id,p.brief_version,p.brief_sha256)=(a.brief_id,a.brief_version,a.brief_sha256)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_subjects_v1 AS proof
        ON (proof.tenant_id,proof.approval_id,proof.actor_id)=(p.tenant_id,p.approval_id,p.actor_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_session_revocations_v1 AS revoked
        ON (revoked.tenant_id,revoked.session_id)=(p.tenant_id,p.session_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_decisions_v1 AS decision
        ON (decision.tenant_id,decision.session_id,decision.actor_id,decision.operation_id)
         =(p.tenant_id,p.session_id,p.actor_id,p.operation_id)
    WHERE {" AND ".join(f"a.{key}=:{key}" for key in _Q69_SCOPE)}
""")
_Q85_XMINS = text("""
    SELECT xmin::text::bigint FROM dayu_platform.common_outcome_ledger_cuts
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
""")
_STAGE_NAME = "stage_held_buy_veto_outcome_v1"
_STAGE = text(f"SELECT c.* FROM dayu_platform.{_STAGE_NAME}({native_cut._CUT_ARGS}) c")
_STAGE_ACK = "synthetic held BUY/VETO original cut commit acknowledgement loss"
_Q76 = text(f"""
    SELECT to_jsonb(r)::text AS wire,r.xmin::text::bigint AS receipt_xmin
    FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
    WHERE {population._UNIT_KEY}
    ORDER BY array_position(ARRAY['Q0','A1','A2'],r.arm_code::text)
""")
_STAGE_RETAINED = text("""
    SELECT ledger_cut_manifest_root_sha256,cut_transaction_snapshot_xid,(member).unit_sha256,(member).row_version
    FROM dayu_outcome_held.buy_veto_stage_v1
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_LOCK_TERMINAL_CHECKPOINT = text("""
    SELECT checkpoint_id FROM dayu_platform.unit_arm_continuation_checkpoints
    WHERE (tenant_id,checkpoint_id,checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
    FOR UPDATE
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


def _assert_stage_absent(conn: Connection, keys: Row) -> None:
    """以独立只读连接确认阶段边界仍为 DRAFT，且 Q85 和各原生子行全部不可见。"""
    snapshot = conn.execute(_Q53, keys).mappings().one()
    assert (snapshot["snapshot_state"], snapshot["row_version"], snapshot["cut_sealed_at"]) == ("DRAFT", 0, None)
    assert conn.execute(native_cut._CUT_COUNT, keys).scalar_one() == 0
    assert conn.execute(held_value._Q54, keys).first() is None
    assert conn.execute(held_outcome._ROWS, keys).first() is None
    assert conn.execute(_Q76, keys).first() is None
    assert conn.execute(_STAGE_RETAINED, keys).first() is None


def _reject_late_checkpoint_lock(admin: Engine, keys: Row, a2: Row) -> None:
    """在另一事务锁住实际 A2，验证最后一臂拒绝时已尝试写入的组合子项一起回滚。"""
    with admin.begin() as holder, system.staged_system_engine(admin) as executor:
        v6._tenant(holder, keys)
        assert holder.execute(_LOCK_TERMINAL_CHECKPOINT, a2).scalar_one() == a2["checkpoint_id"]
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with pytest.raises(DBAPIError) as blocked, rr.begin() as writer:
            writer.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
            v6._tenant(writer, keys)
            writer.execute(_STAGE, keys).all()
        v6.runtime._assert_rejection(blocked.value, "40001", "OUTCOME_HELD_BUY_VETO_SOURCE_LOCKED")
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, keys)
        _assert_stage_absent(observer, keys)


def _commit_held_stage(admin: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch) -> tuple[list[Row], int, int]:
    """在真实 SYSTEM 根事务生成全部子项，实际 COMMIT 后仅丢弃写入会话的确认。"""
    cuts: list[Row] = []
    xid: int | None = None
    pid: int | None = None
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """调用真实驱动提交，仅在目标后端提交成功后抛出确认丢失。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_STAGE_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_STAGE_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    cuts.extend(dict(row) for row in writer.execute(_STAGE, keys).mappings())
                    xid = writer.exec_driver_sql("SELECT pg_current_xact_id()::text::bigint").scalar_one()
                    pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    with admin.begin() as observer:
                        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
                        v6._tenant(observer, keys)
                        assert observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
                        _assert_stage_absent(observer, keys)
            writer.invalidate()
    assert type(xid) is int and type(pid) is int and len(cuts) == 3
    return cuts, xid, pid


def _legacy_receipt_id(cut: Row, checkpoint: Row, domain: str) -> str:
    """以 V1 精确前像和独立 UUIDv8 字节构造重算观察标识。"""
    seed: list[JsonValue] = [domain, *_wire_values(cut, (
        "tenant_id", "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256", "ledger_cut_sha256",
    )), *_wire_values(checkpoint, ("checkpoint_id", "checkpoint_version"))]
    value = bytearray.fromhex(codec._domain_hash("DAYU_ECONOMIC_UUID8_V1", codec._canonical(seed))[:32])
    value[6] = (value[6] & 0x0F) | 0x80
    value[8] = (value[8] & 0x3F) | 0x80
    return str(UUID(bytes=bytes(value)))


def _assert_checkpoint_receipts(
    conn: Connection, keys: Row, cuts: list[Row], checkpoints: tuple[Row, ...],
) -> tuple[tuple[int, ...], list[dict[str, JsonValue]]]:
    """按同一物理 Q12 和三臂截止重算 Q76 正本，保存独立读取的物理行身份。"""
    observed: list[dict[str, JsonValue]] = []
    xmins: list[int] = []
    for cut, checkpoint, row in zip(cuts, checkpoints, conn.execute(_Q76, keys), strict=True):
        wire, xmin = row
        assert type(xmin) is int
        receipt: dict[str, JsonValue] = loads(wire)
        state = "SETTLED" if cut["arm_code"] == "Q0" else "NO_EFFECT_CLOSED"
        domain = "DAYU_SETTLED_CHECKPOINT_CUT_ID_V1" if state == "SETTLED" else "DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1"
        assert receipt["observation_receipt_id"] == _legacy_receipt_id(cut, checkpoint, domain)
        assert receipt["observation_receipt_version"] == 1
        assert receipt["arm_code"] == cut["arm_code"] == checkpoint["arm_code"]
        identity = (*ledger._IDENTITY, "checkpoint_id", "checkpoint_version", "execution_window_id")
        assert [receipt[key] for key in identity] == _wire_values(checkpoint, identity)
        assert receipt["observed_checkpoint_state"] == state == checkpoint["state"]
        assert receipt["observed_failure_code"] is None
        assert receipt["observed_checkpoint_sha256"] == checkpoint["checkpoint_sha256"]
        assert receipt["observed_row_version"] == checkpoint["row_version"]
        stamp = receipt["observed_at"]
        assert isinstance(stamp, str) and stamp == receipt["created_at"]
        assert datetime.fromisoformat(stamp) == cut["cut_observed_at"]
        assert receipt["observation_receipt_sha256"] == codec._domain_hash(
            "DAYU_SETTLED_CHECKPOINT_OBSERVATION_V1",
            codec._canonical({key: value for key, value in receipt.items() if key != "observation_receipt_sha256"}),
        )
        observed.append(receipt)
        xmins.append(xmin)
    return tuple(xmins), observed


def _seal_assessed_common_cut(
    admin: Engine, app: Engine, fixture: O11BuyVetoFixture, frozen: Row, monkeypatch: pytest.MonkeyPatch,
) -> tuple[Row, Row]:
    """将实际 O43 成本和原生 O09 人口绑定到 Q53，再返回共同范围和已发布简报。"""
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
        v6._tenant(conn, {"tenant": fixture.unit["tenant_id"]})
        install_held_buy_veto_stage_fixture(conn, fixture.unit)
        install_held_buy_veto_evaluation_fixture(conn)
        install_held_buy_veto_o42_fixture(conn)
    gate_review = approve_held_buy_veto_ledger_gate_fixture(admin, {**fixture.unit, "tenant": fixture.unit["tenant_id"]})
    publication_review = approve_held_buy_veto_human_publication_fixture(admin, fixture.unit, monkeypatch, gate_review)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": fixture.unit["tenant_id"]})
        keys = {**fixture.unit, **shared._make_draft(
            conn, experiment, population_key, cost, forward_count=1, label_count=1, calibration_count=16,
        )}
        market = bind_held_buy_veto_market_fixture(conn, keys, fixture.checkpoints, monkeypatch)
        approved = conn.execute(realized._APPROVE, {
            **keys, "method_bytes": realized._METHOD, "policy_drift": False,
            "review_id": realized._REVIEW, "review_sha256": realized._REVIEW_SHA,
        }).scalar_one()
        assert isinstance(approved, datetime) and approved >= market.as_of_at
        assert cas._read(conn, cas._EXPERIMENT, keys) == frozen
        _assert_stage_absent(conn, keys)
    assert_buy_veto_evaluation_waits_for_sealed_outcome(admin, app, keys)
    v6._assert_rejected(app, _STAGE, keys, "42501", f"permission denied for function {_STAGE_NAME}")
    v6._assert_rejected(app, realized._CALL, {**keys, "arm_code": "Q0"}, "42501",
                        "permission denied for function generate_realized_unit_outcome_v1")
    _reject_late_checkpoint_lock(admin, keys, fixture.checkpoints[-1])
    results, xid, backend_pid = _commit_held_stage(admin, keys, monkeypatch)
    assert [row["arm_code"] for row in results] == list(o11._ARMS)
    assert_buy_veto_evaluation_waits_for_sealed_outcome(admin, app, keys)
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != backend_pid
        assert cas._read(conn, cas._EXPERIMENT, keys) == frozen
        snapshot = conn.execute(_Q53, keys).mappings().one()
        assert (snapshot["snapshot_state"], snapshot["row_version"], snapshot["sealed_at"]) == ("CUT_SEALED", 1, None)
        gate_approval = conn.execute(text("""
            SELECT policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256,
                   policy_bytes_sha256, approved_at
            FROM dayu_platform.staged_brief_external_gate_approvals_v1
            WHERE review_id = :review_id AND tenant_id = :tenant_id
        """), gate_review).one()
        assert tuple(gate_approval[:4]) == (
            snapshot["policy_snapshot_id"], snapshot["policy_snapshot_version"],
            snapshot["policy_snapshot_sha256"], gate_review["policy_bytes_sha256"],
        ), "Ledger gate approval policy differs from the common outcome policy"
        assert gate_approval.approved_at < min(snapshot["created_at"], snapshot["return_observation_end_at"]), (
            f"Ledger gate approved_at={gate_approval.approved_at!s}, "
            f"common created_at={snapshot['created_at']!s}, "
            f"return observation end={snapshot['return_observation_end_at']!s}"
        )
        assert all(snapshot[key] == value for key, value in population_key.items())
        assert all(snapshot[key] == cost[key] for key in (*metrics._COST_KEY, "cost_set_sha256"))
        assert snapshot["cost_cutoff_at"] <= snapshot["as_of_at"] == market.as_of_at <= snapshot["cut_sealed_at"]
        assert approved <= snapshot["cut_sealed_at"]
        assert (snapshot["expected_forward_snapshot_count"], snapshot["expected_label_count"],
                snapshot["expected_calibration_metric_count"]) == (1, 1, 16)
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
        assert conn.execute(_STAGE_RETAINED, keys).one() == (
            snapshot["ledger_cut_manifest_root_sha256"], xid, fixture.unit["unit_sha256"], 3,
        )
        cut_xmins = tuple(conn.execute(_Q85_XMINS, keys).scalars())
        assert len(cut_xmins) == 3
        valuations, portfolio_outcomes = shared._read_valuations_and_outcomes(conn, keys)
        assert_held_buy_veto_metrics(conn, keys, results, valuations, portfolio_outcomes, market)
        receipt_xmins, receipts = _assert_checkpoint_receipts(conn, keys, results, fixture.checkpoints)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != backend_pid
            assert [dict(row) for row in conn.execute(_STAGE, keys).mappings()] == results
            units = realized._rows(conn, keys)
            comparisons = [dict(row) for row in conn.execute(pairs._ENTRY, keys).mappings()]
            forward = dict(conn.execute(forward_owner._CALL, keys).mappings().one())
            label = dict(conn.execute(final_owner._LABEL, keys).mappings().one())
            coverage = [dict(row) for row in conn.execute(final_owner._CALIBRATION, keys).mappings()]
    delta = (market.close_price_minor - 137) * 1_000_000
    q0_ppm = abs(delta) // 137 * (-1 if delta < 0 else 1)
    assert [(row["itt_state"], row["realized_metric_ppm"], row["missing_reason"]) for row in units] == [
        ("ELIGIBLE_TRADE", q0_ppm, None), ("ELIGIBLE_NO_TRADE", 0, None), ("ELIGIBLE_NO_TRADE", 0, None),
    ]
    assert [(row["left_arm_code"], row["right_arm_code"], row["comparison_state"], row["delta_value"])
            for row in comparisons] == [
        ("Q0", "A1", "COMPARABLE", -q0_ppm), ("Q0", "A2", "COMPARABLE", -q0_ppm), ("A1", "A2", "COMPARABLE", 0),
    ]
    for unit, receipt in zip(units, receipts, strict=True):
        assert unit["arm_code"] == receipt["arm_code"]
        assert all(unit[f"eligible_{key}"] == receipt[key] for key in (
            "observation_receipt_id", "observation_receipt_version", "observation_receipt_sha256",
        ))
        assert unit["outcome_sha256"] == codec._domain_hash(
            "DAYU_UNIT_REALIZED_OUTCOME_ROW_V1",
            codec._canonical({key: value for key, value in unit.items() if key != "outcome_sha256"}),
        )
    assert (forward["state"], forward["missing_reason"], forward["source_item_count"], forward["benchmark_security_id"]) == (
        "SEALED", None, 5, market.benchmark_security_id,
    )
    source_bytes = forward["source_manifest_bytes"]
    assert isinstance(source_bytes, bytes)
    source_members = loads(source_bytes)
    assert [item["role"] for item in source_members] == [
        "TARGET_START", "TARGET_END", "BENCHMARK_START", "BENCHMARK_END", "REPLAYABLE_RETURN",
    ]
    assert forward["source_manifest_root_sha256"] == codec._domain_hash(
        "DAYU_STAGED_COMMON_FORWARD_SOURCES_V1", codec._canonical(source_members),
    )
    assert all(label[key] == forward[key] for key in ("forward_snapshot_id", "forward_snapshot_version", "forward_snapshot_sha256"))
    assert (label["assessment_decision"], label["label"], label["missing_reason"]) == ("REJECT", "INCORRECT", None)
    assert tuple(label[key] for key in ("security_return_ppm", "benchmark_return_ppm", "excess_return_ppm")) == (
        market.forward_returns_ppm
    )
    assert {row["metric_code"]: (row["denominator_count"], row["metric_value_ppm"]) for row in coverage} == {
        "COVERAGE_PPM": (1, 1_000_000), "ABSTENTION_PPM": (1, 0),
    }
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            assert realized._rows(conn, keys) == units
            assert [dict(row) for row in conn.execute(pairs._ENTRY, keys).mappings()] == comparisons
            assert dict(conn.execute(forward_owner._CALL, keys).mappings().one()) == forward
            assert dict(conn.execute(final_owner._LABEL, keys).mappings().one()) == label
            assert [dict(row) for row in conn.execute(final_owner._CALIBRATION, keys).mappings()] == coverage
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        assert tuple(conn.execute(_Q85_XMINS, keys).scalars()) == cut_xmins
        assert shared._read_valuations_and_outcomes(conn, keys) == (valuations, portfolio_outcomes)
        assert _assert_checkpoint_receipts(conn, keys, results, fixture.checkpoints) == (receipt_xmins, receipts)
    published = publish_held_buy_veto_outcome(admin, keys, monkeypatch)
    assert published["ledger_cut_manifest_root_sha256"] == snapshot["ledger_cut_manifest_root_sha256"]
    assert published["materialized_unit_manifest_root_sha256"] == population_key["materialized_unit_manifest_root_sha256"]
    evaluate_held_buy_veto_fixture(admin, app, keys, published, monkeypatch)
    brief, incident_and_proof = seal_held_buy_veto_brief_inputs(
        admin, app, keys, published, monkeypatch, before_seal_incident=append_held_buy_veto_incident_fixture,
    )
    assert incident_and_proof is not None
    incident, proof = incident_and_proof
    written = publish_and_ack_held_buy_veto_brief_fixture(
        admin, app, keys, brief, publication_review, incident, proof, monkeypatch,
    )
    return keys, written


def _verify_o10_o09_buy_veto_population(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *, research_installed: bool,
) -> tuple[Row, Row]:
    """在真实结算和 VETO 后验证 O10/O09 的先决拒绝、外层原子性及独立重放。"""
    with monkeypatch.context() as patch:
        prepare_held_buy_veto_policy_fixture(patch, prepare_brief_policy=prepare_held_buy_veto_o42_policy_fixture)
        fixture = prepare_o11_buy_veto_fixture(
            admin, app, patch, prepare_assessment=prepare_o10_buy_veto_assessed_source,
            before_settlement=p09_terminal.install_terminal_clock_fixture, research_installed=research_installed,
        )
    unit = fixture.unit
    keys = {**unit, **o11._keys(fixture.batch)}
    admin_rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with admin.begin() as conn:
        install_o11_buy_veto_fixture(conn, use_p09_terminal_clock=True)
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

    return _seal_assessed_common_cut(admin, app, fixture, first_experiment, monkeypatch)


def _assert_cold_recovery_evidence(brief_bytes: bytes, snapshot: Row, sealed_input: Row, event: Row) -> None:
    """用 Q69 原字节及同次只读的 Q53、Q68、O15 行核对已发布恢复证据。

    无返回值。规范字节、原事件或证据摘要失配时抛断言。
    """
    document: JsonValue = loads(brief_bytes)
    assert isinstance(document, dict) and codec._canonical(document) == brief_bytes
    evidence = document["p09_recovery_evidence"]
    assert isinstance(evidence, dict)
    assert document["p09_recovery_evidence_sha256"] == codec._domain_hash(
        "DAYU_STAGED_BRIEF_P09_RECOVERY_METRICS_V1", codec._canonical(evidence),
    )
    assert (evidence["schema_name"], evidence["schema_version"]) == ("investment.brief-p09-recovery-metrics", 1)
    assert evidence["scope"] == {
        "tenant_id": str(snapshot["tenant_id"]), "experiment_id": str(snapshot["experiment_id"]),
        "experiment_version": snapshot["experiment_version"],
        "experiment_config_sha256": snapshot["experiment_config_sha256"],
        "outcome_snapshot_id": str(snapshot["outcome_snapshot_id"]),
        "outcome_snapshot_version": snapshot["outcome_snapshot_version"],
        "outcome_snapshot_sha256": snapshot["outcome_snapshot_sha256"],
    }
    assert evidence["brief_input"] == {
        "brief_input_id": str(sealed_input["brief_input_id"]),
        "brief_input_version": sealed_input["brief_input_version"],
        "brief_input_sha256": sealed_input["brief_input_sha256"],
        "item_manifest_root_sha256": sealed_input["item_manifest_root_sha256"],
        "last_observed_event_manifest_root_sha256": sealed_input["last_observed_event_manifest_root_sha256"],
    }
    assert evidence["settlement_cut"] == {key: event[key] for key in (
        "knowledge_commit_ordinal", "knowledge_manifest_root_sha256", "knowledge_commit_sha256",
    )}
    assert evidence["complete_obligation_count"] == 1
    members = evidence["members"]
    assert isinstance(members, list)
    member, = members
    assert isinstance(member, dict)
    assert member["obligation_id"] == str(event["obligation_id"]) and member["open_input_item_sha256"] is None
    for phase in ("first_terminal", "latest"):
        assert (member[f"{phase}_event_sha256"], member[f"{phase}_event_ordinal"], member[f"{phase}_state"]) == (
            event["event_sha256"], event["event_ordinal"], "SETTLED",
        )


def _assert_coinstalled_business_chain(conn: Connection, keys: Row, written: Row) -> None:
    """先按独立评估范围检验三表唯一性，再按原键核对持久结算、费用与签名。"""
    v6._tenant(conn, keys)
    scope_where = " AND ".join(f"{key}=:{key}" for key in _EVALUATION_SCOPE)
    snapshot, sealed_input, published = (
        conn.execute(text(f"SELECT * FROM dayu_platform.{table} WHERE {scope_where}"), keys).mappings().one()
        for table, _ in _OUTCOME_TABLES
    )
    for record, (_, identity) in zip((snapshot, sealed_input, published), _OUTCOME_TABLES, strict=True):
        assert all(record[key] == keys[key] for key in o42._SCOPE)
        assert all(record[key] == written[key] for key in identity)
    assert all(published[key] == sealed_input[key] for key in _BRIEF_INPUT_KEY)
    assert snapshot["snapshot_state"] == "SEALED"
    assert sealed_input["state"] == "SEALED"
    brief_bytes = published["brief_bytes"]
    assert isinstance(brief_bytes, bytes) and brief_bytes == written["brief_bytes"]

    event = conn.execute(o42._EVENT, keys).mappings().one()
    assert event["authenticated"] is True and event["created_at"] == event["business_effective_at"]
    assert sealed_input["last_observed_event_ordinal"] == event["event_ordinal"]
    assert all(sealed_input[key] == event[key] for key in (
        "knowledge_commit_ordinal", "knowledge_manifest_root_sha256", "knowledge_commit_sha256",
    ))
    bill = conn.execute(o42._BILL, keys).mappings().one()
    assert (bill["cost_resolution_version"], bill["effective_cost_basis"], bill["billing_status"],
            bill["effective_charge_minor"], bill["adjustment_minor"], bill["bill_match_generation"]) == (
        2, "ACTUAL", "MATCHED", 3, -1, 2,
    )

    acknowledgements = conn.execute(_PUBLISHED_ACKS, {**keys, **written}).mappings().all()
    ordinary, = (ack for ack in acknowledgements if ack["session_id"] is None)
    assert ordinary["claim_sha256"] is None and ordinary["decision"] is None
    sessions = [ack for ack in acknowledgements if ack["session_id"] is not None]
    assert len(sessions) == 5
    assert len({ack["operation_id"] for ack in acknowledgements}) == len(acknowledgements)
    assert len({ack["session_id"] for ack in sessions}) == len(sessions)
    assert len({ack["claim_sha256"] for ack in sessions}) == len(sessions)
    assert all(ack["actor_id"] == ordinary["actor_id"] and ack["token_id"] == ordinary["token_id"]
               for ack in sessions)
    assert all(ack["claim_sha256"] and ack["approval_id"] and ack["issuer_id"] and ack["issuer_login_oid"] > 0
               for ack in sessions)
    direct_claim = sha256(b"synthetic direct issuer claim").hexdigest()
    direct, = (ack for ack in sessions if ack["claim_sha256"] == direct_claim)
    signed, = (ack for ack in sessions if ack["revoked_at"] is not None)
    assert direct["decision"] is None and direct["revoked_at"] is None
    assert signed["claim_sha256"] != direct_claim and signed["decision"] is None
    decisions = [ack for ack in sessions if ack["decision"] is not None]
    assert {ack["decision"] for ack in decisions} == {action.value for action in BriefDecisionAction}

    _assert_cold_recovery_evidence(brief_bytes, dict(snapshot), dict(sealed_input), dict(event))


def test_o10_o09_buy_veto_population_replays_one_actual_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在原隔离装配库验证真实结算和 VETO 后的 O10/O09 及下游简报。"""
    _verify_o10_o09_buy_veto_population(*shadow_v6_candidate_pg, monkeypatch, research_installed=False)


def _original_routine_definitions(conn: Connection, o44_source: bytes) -> tuple[tuple[str, str], tuple[str, ...]]:
    """从只读连接核对 O44 与已固定的 SQL 源。

    返回 O44 定义的前后两段及其余四个完整定义。目录、正文或权限失配时抛断言。
    """
    definitions = tuple(conn.execute(settlement._READ_ORIGINAL).scalars())
    assert len(definitions) == 5
    o44_definition, *other_definitions = definitions
    assert o44_definition.startswith(f"CREATE OR REPLACE FUNCTION dayu_platform.{o44._APPEND}(")
    body, *access = conn.execute(coinstall._ROUTINE, {"signature": o44._APPEND_SIGNATURE}).one()
    expected_body = coinstall._frozen_body(o44_source.decode("utf-8"), o44._APPEND)
    assert body and body == expected_body and o44_definition.count(body) == 1
    assert access == [True, o44._OWNER, False, False, False, False]
    prefix, _, suffix = o44_definition.partition(body)
    return (prefix, suffix), tuple(other_definitions)


def test_o10_o09_signed_settled_actual_after_research_cli(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在同一真实 CLI 数据库保留原结算，并从新只读连接核验同键实付及签名。"""
    admin, app = installed_research_pg
    archived_o44 = o44._archived_sql(o15._NATIVE, o15._NATIVE_SHA)
    accepted_o44 = codec._pinned(codec._SUCCESSOR, codec._SUCCESSOR_SHA)
    assert coinstall._frozen_body(archived_o44.decode("utf-8"), o44._APPEND) != coinstall._frozen_body(
        accepted_o44.decode("utf-8"), o44._APPEND,
    )
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        database_oid, database, version, admin_pid, _ = conn.execute(coinstall._IDENTITY).one()
        assert database == admin.url.database == app.url.database and version == "160014"
        guards = conn.execute(coinstall._GUARDS).all()
        assert guards == [(name, "w", False, True, "true", "false", True) for name in coinstall._GUARD_TABLES]
        original = _original_routine_definitions(conn, archived_o44)
    with app.begin() as conn:
        app_oid, app_database, app_version, app_pid, _ = conn.execute(coinstall._IDENTITY).one()
        assert (app_oid, app_database, app_version) == (database_oid, database, version)
        assert app_pid != admin_pid
        assert conn.exec_driver_sql("SELECT current_user").scalar_one() == "dayu_platform_app"

    keys, written = _verify_o10_o09_buy_veto_population(admin, app, monkeypatch, research_installed=True)

    app.dispose()
    admin.dispose()
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
        assert conn.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "repeatable read"
        cold_oid, cold_database, cold_version, cold_pid, _ = conn.execute(coinstall._IDENTITY).one()
        assert (cold_oid, cold_database, cold_version) == (database_oid, database, version)
        assert cold_pid not in (admin_pid, app_pid)
        assert conn.execute(coinstall._GUARDS).all() == guards
        assert _original_routine_definitions(conn, accepted_o44) == original
        _assert_coinstalled_business_chain(conn, keys, written)
