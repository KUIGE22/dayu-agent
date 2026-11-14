"""验收封存的待结算截点、原生到期失败及新版 O42 对真实失败的观察。"""

from datetime import datetime, timedelta
from json import loads
from time import sleep
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_brief_pending_checkpoint_observation as pending
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_open_settlement as opened
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o15_deadline_commit as deadline_commit
from tests.integration.investment import test_b0_o15_deadline_proof as deadline_proof
from tests.integration.investment import test_b0_o15_deadline_witness as witness
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_settlement_delegation as delegation
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.o15_deadline_commit_install import (
    approve_staged_settlement_deadline_fixture,
    install_staged_settlement_deadline_commit_fixture,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = final._Row
_DELEGATION_ACK_LOST = "synthetic delegation acknowledgement lost before deadline recovery"
_DEADLINE_OBSERVATION_PINS = (
    ("p09-deadline-terminal-proof.sql", "be5b1632a39f1f4daa0dfade43f19b5870a5d55809930b6e660e93f48c9404e3"),
    ("p09-o42-deadline-continuation.sql", "961517bbf5e5da51397f176c6906667e7d482f8bef483dddf500b023a5eb087a"),
    ("p09-o42-deadline-dispatch.sql", "52168bbf384289032f7a0c3881e9c3223566f633b0abe80259ec3e3f04b0cf38"),
    ("staged-o28-deadline-delegation-replay.sql", "247695538ec2baaceb72a5fc5c6e43cc57ee1716488284e295b9ce7f117a953e"),
)
_HISTORICAL = text("""
    SELECT to_jsonb(s)::text,to_jsonb(u)::text,to_jsonb(r)::text
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.unit_outcomes u USING
        (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    JOIN dayu_platform.unit_arm_checkpoint_observation_receipts r
      ON (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
       = (u.tenant_id,u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,
          u.eligible_observation_receipt_sha256)
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        = (:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
      AND (u.unit_id,u.arm_code)=(:unit_id,'Q0')
""")
_CONTINUATION_EVENTS = text("""
    SELECT e.* FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id)=(:tenant_id,:obligation_id)
      AND e.event_kind IN ('ENQUEUE_CONFIRMED','FAILED_CLOSED')
    ORDER BY e.event_ordinal
""")


def _historical_snapshot(admin: Engine, keys: _Row) -> tuple[str, str, str]:
    """在独立只读事务用完整物理父键读取 Q53、Q56、历史 Q76。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        snapshot, unit, receipt = conn.execute(_HISTORICAL, keys).one()
        assert isinstance(snapshot, str) and isinstance(unit, str) and isinstance(receipt, str)
        return snapshot, unit, receipt


def _wait_until(admin: Engine, target: datetime) -> None:
    """以真实数据库时钟跨过任务可用时点或截止点。"""
    while (seconds := (target - settlement._clock(admin)).total_seconds()) > 0:
        sleep(min(seconds, 1))


def _delegate_without_ack(writer: Engine, unit: _Row, monkeypatch: pytest.MonkeyPatch) -> _Row:
    """先真实提交原委托，再注入客户端确认丢失并丢弃连接。"""
    delegated: _Row = {}
    commit = writer.dialect.do_commit
    with writer.connect() as conn:
        backend = conn.connection.driver_connection

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """仅在目标委托真实提交后丢弃确认。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_DELEGATION_ACK_LOST)

        with monkeypatch.context() as patch:
            patch.setattr(writer.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_DELEGATION_ACK_LOST), conn.begin():
                v6._tenant(conn, unit)
                delegated.update(conn.execute(delegation._CALL, unit).mappings().one())
        conn.invalidate()
    return delegated


def _install_pending_outcome(
    conn: Connection, sources: tuple[eligible.peer.RetainedPeerProposal, ...],
) -> list[dict[str, JsonValue]]:
    """装配原生封存和委托校验，并提交同单位的两臂 VETO。"""
    peers = eligible._install(conn, sources)
    delegation.install_settlement_delegation_fixture(conn)
    # Replace the fixture's peer-only trigger with one original guard for all arms.
    conn.exec_driver_sql("""
        DROP TRIGGER fixture_peer_q48_storage_guard ON dayu_platform.unit_arm_continuation_checkpoints;
        CREATE TRIGGER fixture_delegation_q48_storage_guard BEFORE UPDATE
            ON dayu_platform.unit_arm_continuation_checkpoints FOR EACH ROW
            EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1();
        ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints
            ENABLE ALWAYS TRIGGER fixture_delegation_q48_storage_guard;
    """)
    delegation.install_settlement_first_close_fixture(conn)
    conn.exec_driver_sql(codec._pinned(outcomes._SQL, outcomes._PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    brief.install_human_brief_input_seal_fixture(conn)
    conn.exec_driver_sql(codec._pinned(final._UNIT_OUTCOME_SOURCE, final._UNIT_OUTCOME_PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    return peers


def _publish_pending_outcome(
    admin: Engine, system: Engine, keys: _Row, delegated: _Row, peers: list[dict[str, JsonValue]],
) -> tuple[_Row, _Row]:
    """用真实同一截点的 Q85/Q76 封存三臂结果，历史原因保持待结算。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = eligible.ingress.owner_cut_rows(conn, keys)
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [3, 2, 2]
        retained = pending._observe(conn, {**keys, "ordinal": 2})
        assert retained["observed_checkpoint_state"] == "SETTLEMENT_DELEGATED"
        assert retained["observed_checkpoint_sha256"] == delegated["checkpoint_sha256"]
        for cut, peer in zip(cuts[1:], peers, strict=True):
            checkpoint = peer["checkpoint"]
            assert isinstance(checkpoint, dict)
            eligible.peer_observation._observe(conn, cut, checkpoint)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(eligible.forward._WRITE, keys).mappings().one()["missing_reason"] is None
        for cut in cuts:
            eligible.valuation._capture(conn, cut)
            assert conn.execute(eligible.portfolio._CALL, cut).mappings().one()["outcome_sha256"]

    with system.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        q0 = conn.execute(final._UNIT_OUTCOME, {**keys, "arm_code": "Q0"}).mappings().one()
        assert (q0["itt_state"], q0["missing_reason"], q0["realized_metric_ppm"]) == (
            "OUTCOME_MISSING", "SETTLEMENT_PENDING_AT_CUT", None,
        )
        assert q0["eligible_observation_receipt_sha256"] == retained["observation_receipt_sha256"]
        for arm in ("A1", "A2"):
            assert conn.execute(eligible.realized._CALL, {**keys, "arm_code": arm}).scalar_one()[
                "itt_state"
            ] == "ELIGIBLE_NO_TRADE"
        comparisons = conn.execute(eligible.pairs._ENTRY, keys).mappings().all()
        assert [row["comparison_state"] for row in comparisons] == ["LEFT_MISSING", "LEFT_MISSING", "COMPARABLE"]
        assert conn.execute(final._LABEL, keys).mappings().one()["label"] == "CORRECT"
        assert len(conn.execute(final._CALIBRATION, keys).all()) == 2
        assert len(conn.execute(eligible.confidence._CALL, keys).all()) == 9
        assert len(conn.execute(eligible.empirical._CALL, keys).all()) == 4
        conn.execute(eligible.avoided._CALL, keys).scalar_one()
        common = dict(conn.execute(final._FINAL, keys).mappings().one())
        assert (common["snapshot_state"], common["row_version"]) == ("SEALED", 2)
    return common, retained


def _assert_failed_item(
    item: _Row,
    brief_input: _Row,
    terminal: _Row,
    q77: _Row,
    historical: _Row,
    due: datetime,
    deadline: datetime,
) -> None:
    """核验 Q72 的新终态、原 Q77、旧 Q76 和锁后观察时间。"""
    assert (item["continuation_subtype"], item["oc_economic_state"], item["oc_event_kind"]) == (
        "FAILED_CLOSED_OBLIGATION", "FAILED_CLOSED", "FAILED_CLOSED",
    )
    assert (item["oc_obligation_id"], item["oc_enqueue_state"], item["oc_continuation_generation"]) == (
        terminal["obligation_id"], "CONFIRMED", 0,
    )
    for field in ("event_ordinal", "event_sha256"):
        assert item[f"oc_obligation_{field}"] == terminal[field]
    for field in ("knowledge_commit_ordinal", "knowledge_commit_sha256", "knowledge_manifest_root_sha256"):
        assert item[f"oc_{field}"] == terminal[field] == brief_input[field]
    assert item["oc_job_run_id"] == q77["job_run_id"] == terminal["job_run_id"]
    for suffix in ("id", "version", "sha256"):
        assert item[f"oc_job_request_receipt_{suffix}"] == q77[f"request_receipt_{suffix}"]
        assert item[f"oc_checkpoint_observation_receipt_{suffix}"] == historical[f"observation_receipt_{suffix}"]
    assert item["oc_continuation_request_identity_sha256"] == terminal["continuation_request_identity_sha256"]
    assert isinstance(observed := brief_input["settlement_observation_cutoff_at"], datetime)
    assert isinstance(failed_at := terminal["created_at"], datetime)
    assert item["oc_business_effective_at"] == terminal["business_effective_at"] == failed_at
    assert item["oc_observed_as_of_at"] == observed == brief_input["created_at"] == brief_input["sealed_at"]
    assert deadline <= failed_at < observed
    assert item["oc_original_available_at"] == due and item["oc_deadline_at"] == deadline
    assert item["oc_age_us"] == (observed - due) // timedelta(microseconds=1)
    assert item["oc_overdue"] is True


def _assert_recovery_metrics(result: _Row, terminal: _Row, item: _Row, due: datetime) -> None:
    """独立复算统计摘要与首次失败时间，并验证失败没有计入恢复成功。"""
    assert (result["expected_count"], result["matured_count"], result["successful_count"]) == (1, 1, 0)
    assert result["success_rate_ppm"] == 0 and result["open_continuation_overdue"] is True
    raw = result["evidence_bytes"]
    assert isinstance(raw, bytes)
    assert result["evidence_sha256"] == codec._domain_hash("DAYU_STAGED_BRIEF_P09_RECOVERY_METRICS_V1", raw)
    payload: JsonValue = loads(raw)
    assert isinstance(payload, dict) and payload["complete_obligation_count"] == 1
    assert isinstance(retained_policy := payload["policy"], dict) and isinstance(limits := retained_policy["limits"], dict)
    assert isinstance(min_matured := limits["minimum_matured_observation_count"], int)
    assert isinstance(min_rate := limits["minimum_success_ppm"], int)
    assert result["minimum_matured_met"] is (1 >= min_matured)
    assert result["minimum_success_rate_met"] is (0 >= min_rate)
    assert result["recovery_slo_met"] is (1 >= min_matured and 0 >= min_rate)
    assert isinstance(members := payload["members"], list)
    member, = members
    assert isinstance(member, dict) and member["event_count"] == 3
    assert member["latest_state"] == member["first_terminal_state"] == "FAILED_CLOSED"
    assert member["latest_event_sha256"] == member["first_terminal_event_sha256"] == terminal["event_sha256"]
    assert member["first_terminal_event_ordinal"] == terminal["event_ordinal"]
    assert member["open_input_item_sha256"] == item["input_item_sha256"]
    assert isinstance(failed_at := terminal["business_effective_at"], datetime)
    assert member["first_terminal_at"] == codec._epoch_microseconds(failed_at)
    assert isinstance(member_metrics := member["metrics"], dict)
    assert member_metrics["first_terminal_age_us"] == (failed_at - due) // timedelta(microseconds=1)
    assert (member_metrics["in_epoch"], member_metrics["is_open"], member_metrics["matured"],
            member_metrics["overdue"], member_metrics["successful"]) == (True, True, True, True, False)


def test_p09_observes_native_deadline_after_same_unit_pending_outcome(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用不同 SYSTEM 会话提交原生委托到期和新版观察，核对重放没有改写旧截点。"""
    admin, app = shadow_v6_candidate_pg
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=20))
    unit, claim, assessment, sources = eligible.peer.prepare_peer_no_effect(admin, app, monkeypatch)
    delegation.recovery.install_staged_o15_recovery_fixture(admin)
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(obligation := unit["obligation_id"], UUID)
    assert isinstance(identity := unit["continuation_request_identity_sha256"], str)
    assert isinstance(due := unit["original_available_at"], datetime)
    assert isinstance(deadline := unit["deadline_at"], datetime)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    queued = enqueue_settlement_job(
        PostgresJobStore(create_platform_session_factory(app)), scope, obligation, identity,
    )
    assert (queued.original_available_at, queued.deadline_at) == (due, deadline)
    deadline_keys = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    with admin.begin() as conn:
        v6._tenant(conn, deadline_keys)
        peers = _install_pending_outcome(conn, sources)

    with confirmation.staged_system_engine(admin) as writer:
        with writer.begin() as conn:
            v6._tenant(conn, claim)
            q77 = dict(conn.execute(confirmation._CONFIRM, unit).mappings().one())
            assert q77["job_run_id"] == queued.job_id
        delegated = _delegate_without_ack(writer, deadline_keys, monkeypatch)
        assert delegated["state"] == "SETTLEMENT_DELEGATED"

        _wait_until(admin, due)
        with admin.begin() as conn:
            v6._tenant(conn, deadline_keys)
            population = eligible._freeze_population(conn, unit)
            keys = eligible._draft(conn, unit, assessment.resolution, population, monkeypatch,
                                   policy.prepare_brief_policy_fixture)
            incident.seed_brief_incident_genesis_fixture(conn, keys)
        common, retained = _publish_pending_outcome(admin, writer, keys, delegated, peers)
        assert isinstance(start := common["return_observation_start_at"], datetime)
        assert isinstance(cutoff := common["as_of_at"], datetime)
        assert start <= due < cutoff < deadline
        assert cutoff == common["return_observation_end_at"]
        assert retained["observed_at"] == cutoff
        keys = {**keys, "outcome_snapshot_sha256": common["outcome_snapshot_sha256"]}
        old_outcome = _historical_snapshot(admin, keys)
        prior = deadline_proof._source_snapshot(admin, deadline_keys)
        ready = recovery._job_snapshot(admin, tenant)

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            install_staged_settlement_deadline_commit_fixture(conn)
            p09.install_p09_brief_input_fixture(conn)
            for name, pin in _DEADLINE_OBSERVATION_PINS:
                conn.exec_driver_sql(codec._pinned(p09._SOURCE / name, pin).decode(),
                                     execution_options=archive._NO_PARAMETERS)
            metrics.install_p09_brief_recovery_metrics_fixture(conn)
        p09._approve_capacity(admin, keys, settlement_events=3)
        assert isinstance(writer_login := writer.url.username, str)
        approve_staged_settlement_deadline_fixture(admin, tenant, writer_login)

        _wait_until(admin, deadline)
        with writer.begin() as conn:
            v6._tenant(conn, deadline_keys)
            failed = dict(conn.execute(deadline_commit._CALL, deadline_keys).mappings().one())
        assert (failed["event_ordinal"], failed["knowledge_commit_ordinal"]) == (2, 3)
        with admin.begin() as conn:
            v6._tenant(conn, deadline_keys)
            confirmed, terminal = (dict(row) for row in conn.execute(_CONTINUATION_EVENTS, deadline_keys).mappings())
            checkpoint = conn.execute(delegation._CHECKPOINT, unit).mappings().one()
        assert (checkpoint["state"], checkpoint["failure_code"], checkpoint["closed_at"]) == (
            "FAILED_CLOSED", "SETTLEMENT_DEADLINE_EXCEEDED", delegated["closed_at"],
        )
        assert isinstance(confirmed_at := confirmed["created_at"], datetime) and confirmed_at <= cutoff
        assert confirmed_at == q77["created_at"] and confirmed["event_kind"] == "ENQUEUE_CONFIRMED"
        assert terminal["prior_event_sha256"] == confirmed["event_sha256"]
        assert terminal["job_request_receipt_sha256"] == confirmed["job_request_receipt_sha256"] == q77["request_receipt_sha256"]
        assert terminal["created_at"] == terminal["business_effective_at"] == failed["operation_observed_at"]
        assert terminal["event_sha256"] == failed["event_sha256"]
        closed = deadline_proof._source_snapshot(admin, deadline_keys)
        for name in prior.keys() - deadline_commit._PROGRESS_TABLES:
            assert closed[name] == prior[name], name
        artifacts = witness._artifact_snapshot(admin, deadline_keys)
        assert recovery._job_snapshot(admin, tenant) == ready
        with writer.begin() as conn:
            v6._tenant(conn, deadline_keys)
            assert dict(conn.execute(delegation._CALL, deadline_keys).mappings().one()) == delegated

        v6._assert_rejected(app, p09._SEAL, keys, "42501", f"permission denied for function {p09._ENTRY}")
        with confirmation.staged_system_engine(admin) as observer:
            assert observer.url.username != writer_login
            rr = observer.execution_options(isolation_level="REPEATABLE READ")
            with rr.begin() as conn:
                v6._tenant(conn, keys)
                sealed = dict(conn.execute(p09._SEAL, keys).mappings().one())
            assert (sealed["state"], sealed["brief_input_version"], sealed["open_continuation_item_count"]) == (
                "SEALED", 2, 1,
            )
            assert sealed["last_observed_event_ordinal"] == 2
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                p09._verify_staged_hashes(conn, sealed)
                item, = [dict(row) for row in conn.execute(brief._READ, sealed).mappings()
                         if row["source_kind"] == "OPEN_CONTINUATION"]
            _assert_failed_item(item, sealed, terminal, q77, retained, due, deadline)

            first_metrics = opened._read_p09_metrics(admin, {**keys, **sealed})
            _assert_recovery_metrics(first_metrics, terminal, item, due)
            with rr.begin() as conn:
                v6._tenant(conn, keys)
                assert dict(conn.execute(p09._SEAL, keys).mappings().one()) == sealed
            assert opened._read_p09_metrics(admin, {**keys, **sealed}) == first_metrics

    assert _historical_snapshot(admin, keys) == old_outcome
    assert deadline_proof._source_snapshot(admin, deadline_keys) == closed
    assert witness._artifact_snapshot(admin, deadline_keys) == artifacts
    assert recovery._job_snapshot(admin, tenant) == ready
