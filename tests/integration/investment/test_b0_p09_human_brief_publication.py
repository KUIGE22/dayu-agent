"""用原生模拟成交、结算与账本事故验证新版简报的发布和人工确认。"""

from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_eligible_outcome_publication as outcome
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_evidence as evidence
from tests.integration.investment import test_b0_human_brief_eligible_pause as eligible
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as genesis
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_threshold_pause as threshold
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_ledger_integrity_t1_publication as q84
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_history_capacity as capacity
from tests.integration.investment import test_b0_p09_o15_terminal_integration as terminal
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_ledger_safety_incident as o45
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = outcome._Row
_SOURCE = p09._SOURCE / "p09-human-brief-incident-pause.sql"
_PIN = "505f93b0abda992501fdfbe2282fdc57939e5c4e8d9402fe34013357c5a3577b"
_REVIEWER = "dayu_p09_brief_registry_reviewer"
_REVIEW_TABLE = "staged_p09_brief_pause_registry_reviews_v4"
_REGISTRY_DOMAIN = "DAYU_P09_BRIEF_PAUSE_REGISTRY_V4"
_REVIEW = text(f"""
    INSERT INTO dayu_platform.{_REVIEW_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,4,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_ENTRY = "persist_p09_brief_incident_pause_v4"
_PUBLISH = text(f"""
    SELECT b.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) b
""")
_ORPHAN_TRACE = text("""
    INSERT INTO dayu_platform.human_decision_brief_precedence_traces
    SELECT (x.trace).* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform._build_p09_brief_pause_v4(b,clock_timestamp()) x
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
        =(:tenant_id,:brief_input_id,:brief_input_version)
""")


def _install_inputs(admin: Engine, unit: _Row) -> None:
    """在此前已安装的原生发布者上装配阈值守卫、新封存器和恢复读者。"""
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        threshold._install(conn)
        p09.install_p09_brief_input_fixture(conn)
        metrics.install_p09_brief_recovery_metrics_fixture(conn)


def _approve_publication(
    admin: Engine, unit: _Row, gate_review: _Row, monkeypatch: pytest.MonkeyPatch, *, release: bool,
) -> _Row:
    """装配新版发布者，并使用独立数据库登录提交绑定策略及源码的审核。"""
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        manifest = conn.exec_driver_sql("SELECT dayu_platform._p09_brief_pause_registry_manifest_v4()").scalar_one()
        assert isinstance(manifest, dict) and manifest["global_registry_ready"] is False
    approval: _Row = {
        **gate_review,
        "registry_sha256": codec._domain_hash(_REGISTRY_DOMAIN, codec._canonical(manifest)),
        "review_id": uuid4(), "review_sha256": sha256(b"synthetic P09 incident scope review").hexdigest(),
    }
    with gate._reviewer(admin) as reviewer:
        v6._assert_rejected(reviewer, _REVIEW, approval, "42501", f"permission denied for table {_REVIEW_TABLE}")
    if release:
        with monkeypatch.context() as patch:
            patch.setattr(gate, "_ROLE", _REVIEWER)
            with gate._reviewer(admin) as reviewer:
                v6._assert_rejected(reviewer, _REVIEW, {**approval, "registry_sha256": "f" * 64},
                                    "23514", "P09_BRIEF_PAUSE_REVIEW_INVALID")
                with reviewer.begin() as conn:
                    v6._tenant(conn, approval)
                    assert conn.execute(_REVIEW, approval).rowcount == 1
    return approval


def _seal_incident_input(
    admin: Engine, executor: Engine, keys: _Row,
) -> tuple[_Row, _Row, _Row]:
    """在实际账本证据与独立容量审核上附加原生事故，再封存该观察截点。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        genesis.seed_brief_incident_genesis_fixture(conn, keys)
        parent = dict(conn.execute(evidence._LEDGER_TX, keys).mappings().one())
    capacity.approve_p09_capacity_fixture(admin, keys, limits=(5, 4, 2, 1))
    proof = q84.publish_staged_t1_imbalance_fixture(admin, executor, {**keys, **parent})
    q84._assert_receipt_bytes(proof)
    rr = executor.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        incident = dict(conn.execute(o45._APPEND, {**keys, **proof}).mappings().one())
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        brief = dict(conn.execute(p09._SEAL, keys).mappings().one())
    assert (brief["brief_input_version"], brief["safety_incident_item_count"], brief["open_continuation_item_count"]) == (2, 1, 0)
    return {**keys, **brief}, incident, proof


def _verify_sealed_evidence(admin: Engine, params: _Row) -> _Row:
    """逐字节复算新版 Q68、Q72 和从原始 SETTLED 事件读取的恢复证据。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, params)
        p09._verify_staged_hashes(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        recovery = metrics._read(conn, params)
    assert (recovery["expected_count"], recovery["matured_count"]) == (1, 1)
    return recovery


@pytest.mark.parametrize("release", [True, False], ids=["reviewed", "unreviewed"])
def test_p09_publishes_sealed_incident_and_recovers_human_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, release: bool,
) -> None:
    """在同一原生截点验收合成事件、独立发布权、简报重放及人工确认。"""
    admin, app = shadow_v6_candidate_pg
    approval: _Row = {}

    def approve_committed(engine: Engine, unit: _Row) -> None:
        """在 Q53 收益观察结束前完成独立审核。"""
        old_review = eligible._approve(engine, unit, monkeypatch)
        _install_inputs(engine, unit)
        approval.update(_approve_publication(engine, unit, old_review, monkeypatch, release=release))

    keys, snapshot = outcome.publish_eligible_outcomes(
        admin, app, monkeypatch, prepare_brief_policy=gate._prepare_policy,
        before_settlement=terminal.install_terminal_clock_fixture, approve_committed_policy=approve_committed,
    )
    with system.staged_system_engine(admin) as executor:
        params, incident, proof = _seal_incident_input(admin, executor, keys)
        assert params["outcome_snapshot_sha256"] == snapshot["outcome_snapshot_sha256"]
        recovery = _verify_sealed_evidence(admin, params)
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(app, _PUBLISH, params, "42501", f"permission denied for function {_ENTRY}")
        if not release:
            v6._assert_rejected(rr, _PUBLISH, params, "55000", "P09_BRIEF_PAUSE_PROFILE_UNAVAILABLE")
            with admin.begin() as conn:
                v6._tenant(conn, params)
                assert conn.execute(trace._NO_WRITES).one() == (0, 0)
            return
        with pytest.raises(DBAPIError) as orphan, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(_ORPHAN_TRACE, params).rowcount == 1
        o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, params)
            with conn.begin_nested() as candidate:
                conn.execute(_PUBLISH, params).one()
                candidate.rollback()
        with admin.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        written = eligible._commit_replay(rr, _PUBLISH, params, monkeypatch)
        v6._assert_rejected(rr, _PUBLISH, {**params, "brief_input_sha256": "f" * 64},
                            "23514", "BOUNDED_BRIEF_PAIR_INVALID")

    assert (written["algorithm_version"], written["verdict"], written["review_status"]) == (
        4, "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED",
    )
    assert tuple(written[name] for name in ("executable", "live_activation_allowed", "writes_broker")) == (False, False, False)
    raw = written["brief_bytes"]
    assert isinstance(raw, bytes)
    document: JsonValue = loads(raw)
    assert isinstance(document, dict) and codec._canonical(document) == raw
    assert document["global_registry_ready"] is False
    assert document["registry_sha256"] == approval["registry_sha256"]
    assert document["p09_recovery_evidence_sha256"] == recovery["evidence_sha256"]
    assert codec._canonical(document["p09_recovery_evidence"]) == recovery["evidence_bytes"]
    assert isinstance(authority := document["native_incident_authority"], list)
    native, = authority
    assert isinstance(native, dict) and native["ledger_receipt_sha256"] == proof["ledger_receipt_sha256"]
    assert native["incident_sha256"] == incident["incident_sha256"]
    assert native["verification_kind"] == "POSTING_IMBALANCE"
    assert isinstance(summary := document["eligible_evidence"], dict)
    assert isinstance(claims := summary["assessment_claims"], list) and len(claims) == 2
    assert isinstance(billing := summary["billing"], list) and isinstance(bill := billing[0], dict)
    assert bill["billing_status"] == "UNAVAILABLE"
    assert isinstance(outcomes := summary["outcomes"], dict)
    assert isinstance(portfolios := outcomes["portfolio_outcomes"], list) and len(portfolios) == 3
    assert isinstance(pairs := outcomes["pair_comparisons"], list) and len(pairs) == 3
    tenant = params["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(eligible._TRACE, params).one() == (
            incident["incident_id"], incident["incident_sha256"], written["matched_trace_sha256"], 0, True,
        )
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)
        actor, _ = human._review_actor(conn, tenant)
    v6._assert_rejected(app, eligible._READ, {**params, **actor, "brief_input_sha256": "f" * 64},
                        "23514", "PUBLISHED_BRIEF_READ_TARGET_INVALID")
    v6._assert_rejected(app, bounded._HUMAN_ACK, {**written, **actor, "brief_sha256": "f" * 64},
                        "23514", "PUBLISHED_BRIEF_ACK_TARGET_INVALID")
    threshold._verify_application_adapter(admin, app, written, actor, monkeypatch)
