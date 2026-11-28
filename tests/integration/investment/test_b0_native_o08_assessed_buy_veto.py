"""在同一原生 USD 策略和组合 BUY 上验证三臂评估及持久人工确认。"""

from contextlib import contextmanager
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from dayu.contracts.agent_execution import parse_run_provider_receipt_v1
from dayu.investment.storage._provider_lifecycle_receipts import (
    import_verified_o20_provider_lifecycle_receipts_v1,
)
from tests.integration.investment.db_clock_fixture import wait_clock_after
from tests.integration.investment.o28_research_parent import commit_generic_fixture
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_staged_assessment_rejection as assessment
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_staged_cost_cuts as cost_cuts
from tests.integration.investment.test_b0_same_unit_peer_veto import RetainedPeerAssessment
from tests.integration.investment import held_buy_veto_o42_fixture as brief
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_calibration_confidence_policy as confidence
from tests.integration.investment import test_b0_calibration_interval_policy as intervals
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5 as coinstall
from tests.integration.investment import test_b0_native_o08_buy_initial_parents as parents
from tests.integration.investment import test_b0_native_o08_protected_buy_execution as usd
from tests.integration.investment import test_b0_o10_buy_veto_population as outcomes
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o11_buy_veto_batch as o11
from tests.integration.investment import test_b0_p09_o15_terminal_integration as p09
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment import test_b0_staged_o08_policy_seal as o08
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.held_buy_veto_market_fixture import held_buy_veto_return_window_seconds
from tests.integration.investment.m1_protected_buy_coinstall import install_m1_protected_buy_capture
from tests.integration.investment.m1_protected_buy_source_fixture import (
    bootstrap_m1_protected_buy_database,
    capture_m1_buy_evidence,
    read_native_m1_evidence_physical,
    upgrade_protected_buy_to_m1_source_revision,
)
from tests.integration.investment.o08_genesis8_coinstall import (
    GENESIS_VERIFY_SHA256,
    install_genesis8_for_protected_buy,
)
from tests.integration.investment.o08_native_buy_assessed_peers import (
    assert_m1_worker_peer_lineage,
    install_native_buy_assessed_peers,
    prepare_native_buy_assessed_peers,
    read_native_buy_assessed_cohort,
)
from tests.integration.investment.o08_native_buy_brief_fixture import native_brief_source
from tests.integration.investment.o08_native_buy_confidence_fixture import (
    install_native_calibration_interval,
    install_native_confidence_partition,
)
from tests.integration.investment.o08_native_buy_evidence_fixture import (
    assert_native_buy_evidence_immutable,
    install_native_buy_evidence_guards,
    read_native_buy_unit_evidence,
)
from tests.integration.investment.o08_native_buy_execution_fixture import (
    execute_native_buy_with_o08_policy,
    prepare_native_buy_market,
)
from tests.integration.investment.o08_native_buy_m1_assessment_fixture import validate_retained_m1_bundle
from tests.integration.investment.o08_native_buy_policy_parents import (
    attach_native_buy_policy_parents,
    plan_native_buy_population,
)
from tests.integration.investment.o08_native_buy_settlement_fixture import (
    install_native_buy_settlement,
    settle_native_policy_buy,
)
from tests.integration.investment.o11_buy_veto_fixture import O11BuyVetoFixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_provider_lifecycle_receipt_import import _install_import
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SETTLEMENT_LEAD = timedelta(minutes=3)
_PUBLICATION_ROLE_GRANTS = {
    "_authorize_human_action_v1": (
        "dayu_published_brief_ack_owner=X/dayu_platform_function_owner",
        "dayu_published_brief_read_owner=X/dayu_platform_function_owner",
        "dayu_synthetic_brief_session_owner=X/dayu_platform_function_owner",
    ),
    "record_human_decision_action_v1": ("dayu_published_brief_ack_owner=X/dayu_platform_function_owner",),
}


def _assert_retained_routines(before: dict[int, str], after: dict[int, str]) -> None:
    """核对原例程目录，只允许发布回执和读取角色获得原人工授权入口的专用调用权限。"""
    reviewed: set[str] = set()
    for oid, definition in before.items():
        if after[oid] == definition:
            continue
        expected = loads(definition)
        name = expected["proname"]
        assert name in _PUBLICATION_ROLE_GRANTS and name not in reviewed
        acl = expected["proacl"]
        grants = _PUBLICATION_ROLE_GRANTS[name]
        assert isinstance(acl, list) and set(acl).isdisjoint(grants)
        expected["proacl"] = [*acl, *grants]
        assert loads(after[oid]) == expected
        reviewed.add(name)
    assert reviewed == _PUBLICATION_ROLE_GRANTS.keys()


def _freeze_outcome_population(admin: Engine, cohort: O11BuyVetoFixture) -> Row:
    """参数为隔离引擎及三臂终态。按 O11、O10、O09 固定总体，状态和回放不一致时抛断言。"""
    keys = {**cohort.unit, **o11._keys(cohort.batch)}
    with admin.begin() as conn:
        outcomes.install_o11_buy_veto_fixture(conn, use_p09_terminal_clock=True)
        outcomes.install_o10_buy_veto_population_fixture(conn)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            disposition = tuple(conn.execute(o11._ENTRY, keys).scalars())
            assert tuple(row["arm_code"] for row in disposition) == o11._ARMS
            # O11 封存时写下的批次时点即本事务内各臂终态行的 closed_at；O10 随后采样并要求不早于它。
            sealed_at = disposition[0]["closed_at"]
            assert isinstance(sealed_at, str)
            wait_clock_after(conn, datetime.fromisoformat(sealed_at))
            unit = dict(conn.execute(outcomes._O10, keys).mappings().one())
            frozen = dict(conn.execute(outcomes._O09, keys).mappings().one())
            assert unit["unit_state"] == "OUTCOME_PENDING"
            assert (frozen["state"], frozen["frozen_materialized_unit_count"]) == ("FROZEN", 1)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert tuple(conn.execute(o11._ENTRY, keys).scalars()) == disposition
            assert dict(conn.execute(outcomes._O10, keys).mappings().one()) == unit
            assert dict(conn.execute(outcomes._O09, keys).mappings().one()) == frozen
    return frozen


def test_native_o08_buy_t1_assesses_three_arms_and_retains_human_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以真实 BUY、Q21、O15 和同行来源驱动同 Q09 的评估与人工确认，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    _run_assessed_buy(admin, app, monkeypatch)


@pytest.mark.parametrize("profile", ("b1", "preal"))
def test_protected_o08_q0_unit_recovers_original_o20_consumption(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, profile: str,
) -> None:
    """在受保护 Q0 成交后，按指定 profile 验证 O20 原消费链可恢复。

    Args:
        shadow_v6_candidate_pg: 隔离数据库的 admin 与 app 引擎。
        monkeypatch: 用于替换提交与连接行为的补丁。
        tmp_path: 本用例的隔离 F 目录。
        profile: 恢复库配置，取 b1 或 preal。
    """
    from tests.integration.investment import test_b0_preal_install_draft as preal
    from tests.integration.investment import test_b0_staged_o20_issue_send_authority as issuer
    from tests.integration.investment import test_b0_staged_o20_b1_recovery_registration as recovery

    admin, app = shadow_v6_candidate_pg

    def issue_for_filled_unit(
        manager: Engine, restricted: Engine, unit: Row, obligation: Row,
    ) -> RetainedPeerAssessment:
        """为已成交单元发行受保护授权并产出评估，供恢复用例复用。

        Args:
            manager: admin 引擎，用于安装发行侧对象。
            restricted: app 引擎，用于执行受限调用。
            unit: 原成交单元行。
            obligation: 原 Q0 义务行。
        Returns:
            已保留的同行评估结果。
        Raises:
            AssertionError: 引擎身份或原行与预期不符。
        """
        assert manager is admin and restricted is app
        assert obligation["arm_code"] == "Q0" and obligation["unit_id"] == unit["unit_id"]
        issuer._install_issuer(admin)
        case = issuer._bind_issue_case(admin, app, unit)
        observed = recovery._issue_case(admin, app, case)
        root = tmp_path / "independent-f"
        if profile == "preal":
            database = admin.url.database
            assert database is not None
            with admin.begin() as conn:
                identity = recovery._identity(conn)
            with admin.begin() as conn:
                assessment.install_assessment_rejection(conn)
                preal.recovery_install.install_preal_o20_recovery_draft(
                    conn, expected_database=database, expected_system_identifier=identity.system,
                    expected_database_oid=identity.database,
                )
                admission = preal._register(conn, uuid4(), observed)
            reader = recovery._login(admin, "o20_job_recovery", case.tenant)
            try:
                evidence, host = preal._consume_and_recover(admin, app, reader, observed, admission, root)
            finally:
                reader.dispose()
        else:
            evidence, host = recovery._consume_and_recover_on_existing_unit(admin, observed, root)
        with admin.begin() as conn:
            issuer.b1._set_tenant(conn, case.tenant)
            context, _ = research._read_assessment_context(conn, unit)
        payload = research._fixture_raw(context, research.AssessmentDecisionV1.REJECT)
        envelope, usage = research._typed_outcome(
            case.arc, case.invocation, payload,
            first_send=(parse_run_provider_receipt_v1(host.send_intent_receipt_bytes), host.provider_request_fingerprint),
            observed_operation=f"synthetic:p09-billing-conflict:{observed.key.invocation}",
            terminal_usage=complete._complete_usage(complete._P09_COMPLETE_COUNTS),
        )
        commit_generic_fixture(app, case.arc, envelope=envelope)
        with issuer._probe_login(admin, ("dayu_platform_system_executor",)) as system:
            with system.begin() as conn:
                issuer.b1._set_tenant(conn, case.tenant)
                result = dict(conn.execute(assessment._COMMITTED_RESULT, case.invocation).mappings().one())
                assert result["usage_observation_sha256"] == usage
            with admin.begin() as conn:
                _install_import(conn)
            with app.begin() as conn:
                issuer.b1._set_tenant(conn, case.tenant)
                imported = import_verified_o20_provider_lifecycle_receipts_v1(
                    conn, evidence, host, max_q30_bytes=len(evidence.dispatch_event_bytes),
                )
                assert (imported.disposition, imported.envelope_sha256, imported.lifecycle_count) == (
                    "INSERTED", envelope.envelope_sha256, 5,
                )
            parsed = assessment.read_assessment(system, result)
            assert parsed.raw_result_sha256 == sha256(payload).hexdigest()
            assert parsed.assessment == research.parse_agent_assessment_v1(payload, context)
            accepted = assessment.persist_accepted_assessment(system, parsed)
            assert assessment.persist_accepted_assessment(system, parsed) == accepted
        with admin.begin() as conn:
            issuer.b1._set_tenant(conn, case.tenant)
            binding = dict(conn.execute(text("""
                SELECT b.*,a.decision,a.state
                FROM dayu_platform.unit_primary_treatment_bindings b
                JOIN dayu_platform.agent_assessments a USING
                    (tenant_id,assessment_id,assessment_version,assessment_sha256)
                WHERE (b.tenant_id,b.unit_id,b.unit_version,b.unit_sha256)
                    = (:tenant_id,:unit_id,:unit_version,:unit_sha256)
            """), unit).mappings().one())
            assert tuple(binding[field] for field in ("binding_id","invocation_id","a1_arm_code","a2_arm_code","decision","state")) == (
                accepted.binding_id, observed.key.invocation, "A1", "A2", "REJECT", "SEALED",
            )
            complete._install_estimate_lane(conn)
            tenant, experiment, version, config = (case.invocation[field] for field in complete.native_cost._EXPERIMENT)
            assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
            assert isinstance(version, int) and isinstance(config, str)
            complete.writers.knowledge._ensure(conn, (tenant, experiment, version, config))
        with admin.begin() as conn:
            issuer.b1._set_tenant(conn, case.tenant)
            resolution = cost_cuts._commit_p09_initial_estimate(conn, unit)
            assert resolution["invocation_id"] == observed.key.invocation
        keys = {**unit, **case.invocation, "tenant": case.tenant}
        amount = complete._decimal_estimate(admin, keys, complete._P09_COMPLETE_COUNTS)
        assert amount == Decimal(4)
        assert complete._check_estimate(admin, keys, result, resolution, complete._P09_COMPLETE_COUNTS, amount)[
            "usage_observation_sha256"
        ] == usage
        return RetainedPeerAssessment(binding, result, resolution, payload)

    _run_assessed_buy(admin, app, monkeypatch, prepare_assessment=issue_for_filled_unit)


def test_native_m1_capture_is_first_q12_source_for_protected_buy_and_human_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在保护过的组合 BUY 同库使用实际 M1 归档证据，经过原账本直至人工 ACK。"""
    with contextmanager(v6._shadow_v6_database)(
        codec._pinned(v6._CANDIDATE, v6._CANDIDATE_SHA), install_platform=bootstrap_m1_protected_buy_database,
    ) as (admin, app):
        _run_assessed_buy(admin, app, monkeypatch, m1_path=tmp_path)


def test_native_m1_research_worker_drives_peer_veto_and_signed_actual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在同一隔离库由 M1 捕获和公开研究 Worker 驱动同行 VETO、实付与签名。"""
    capture_path = tmp_path / "m1-capture"
    capture_path.mkdir()
    with contextmanager(v6._shadow_v6_database)(
        codec._pinned(v6._CANDIDATE, v6._CANDIDATE_SHA), install_platform=bootstrap_m1_protected_buy_database,
    ) as (admin, app):
        _run_assessed_buy(
            admin, app, monkeypatch, m1_path=capture_path, research_worker_workspace=tmp_path / "research",
        )


def _run_assessed_buy(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *,
    m1_path: Path | None = None, research_worker_workspace: Path | None = None,
    prepare_assessment: Callable[[Engine, Engine, Row, Row], RetainedPeerAssessment] | None = None,
) -> None:
    """按隔离引擎和可选原 M1 来源运行同一 BUY、评估及人工回执流程，失配时抛断言。"""
    assert research_worker_workspace is None or m1_path is not None
    database_identity: tuple[int, str, str] | None = None
    original_backends: tuple[int, int] | None = None
    if research_worker_workspace is not None:
        with admin.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            oid, database, version, admin_pid, _ = reader.execute(coinstall._IDENTITY).one()
            assert isinstance(oid, int) and isinstance(database, str) and isinstance(version, str)
            assert isinstance(admin_pid, int)
            assert database == admin.url.database == app.url.database and version == "160014"
            database_identity = (oid, database, version)
        with app.begin() as reader:
            app_oid, app_database, app_version, app_pid, _ = reader.execute(coinstall._IDENTITY).one()
            assert (app_oid, app_database, app_version) == database_identity
            assert isinstance(app_pid, int) and app_pid != admin_pid
            assert reader.exec_driver_sql("SELECT current_user").scalar_one() == "dayu_platform_app"
            original_backends = (admin_pid, app_pid)
    tenant = uuid4()
    buy._install(admin)
    if m1_path is not None:
        with admin.begin() as conn:
            assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
            original = parents._protected_routines(conn)
        upgrade_protected_buy_to_m1_source_revision(admin)
        with admin.begin() as conn:
            assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
            current = parents._protected_routines(conn)
            assert all(current.get(oid) == definition for oid, definition in original.items())
    with admin.begin() as conn:
        install_genesis8_for_protected_buy(conn)
        o02._install(conn, genesis_verifier_sha=GENESIS_VERIFY_SHA256)
        if m1_path is None:
            conn.execute(
                text("""
                    INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
                    VALUES (:id,:slug,'Synthetic native assessed BUY','active')
                """),
                {"id": tenant, "slug": f"native-assessed-buy-{tenant.hex}"},
            )
    install_native_buy_settlement(admin)
    with admin.begin() as conn:
        p09.install_terminal_clock_fixture(conn)
        install_native_buy_assessed_peers(conn, research_worker=research_worker_workspace is not None)
        install_native_buy_evidence_guards(conn)
        if m1_path is not None:
            install_m1_protected_buy_capture(conn)
        assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
    m1_evidence = capture_m1_buy_evidence(admin, m1_path) if m1_path is not None else None
    if m1_evidence is not None:
        tenant = m1_evidence.tenant
        with admin.begin() as conn:
            v6._tenant(conn, {"tenant": tenant})
            stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime)
            with pytest.raises(AssertionError, match="exact unit security"):
                validate_retained_m1_bundle(conn, m1_evidence.bundle, uuid4(), stamp)
            assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.quant_experiment_units").scalar_one() == 0
            assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.execution_effect_bundles").scalar_one() == 0
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        assessment_funding = genesis._typed_artifact(conn, tenant, "funding") if m1_evidence is None else None
        same_cut.native_cut.install_common_outcome_cut_fixture(conn)
        same_cut.human._install_review(conn)
        same_cut.install_settled_observation_fixture(conn)
        return_window = held_buy_veto_return_window_seconds(conn)
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        protected = parents._protected_routines(conn)

    now = now.astimezone(timezone.utc)
    due = now + _SETTLEMENT_LEAD
    due_midnight = due.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = min(now.replace(microsecond=0) - timedelta(seconds=1), due_midnight - timedelta(seconds=1))
    policy, security, locator = usd._commit_policy(
        admin, tenant, cutoff, due, monkeypatch,
        return_window_seconds=return_window, required_external_gate_codes=(brief.gate._GATE,),
        security_id=m1_evidence.security if m1_evidence is not None else None,
    )
    retained_policy = o08._read_committed(admin, locator)
    market = prepare_native_buy_market(admin, policy)
    population = plan_native_buy_population()
    experiment, unit = attach_native_buy_policy_parents(
        admin, policy, security, market_quote=market.quote, population=population,
        assessment_funding=assessment_funding, retained_evidence=m1_evidence.bundle if m1_evidence is not None else None,
    )
    read_evidence = read_native_buy_unit_evidence if m1_evidence is None else read_native_m1_evidence_physical
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, {"tenant": tenant})
        sealed_evidence = read_evidence(observer, unit)
    if m1_evidence is None:
        with admin.begin() as negative:
            v6._tenant(negative, {"tenant": tenant})
            assert_native_buy_evidence_immutable(negative, unit)
    claim, obligation = execute_native_buy_with_o08_policy(
        admin, app, policy, experiment, unit, market, monkeypatch, slot_sha256=population.slot_sha256["Q0"],
        assessment_funding=assessment_funding,
    )
    peers = prepare_native_buy_assessed_peers(
        admin, app, claim, obligation, monkeypatch, slot_sha256=population.slot_sha256,
        use_m1_evidence=m1_evidence is not None, research_worker_workspace=research_worker_workspace,
        prepare_assessment=prepare_assessment,
    )
    settled = settle_native_policy_buy(admin, app, obligation, monkeypatch, p09_terminal_clock=True)
    assert settled.unit_id == unit["unit_id"] and settled.obligation_id == obligation["obligation_id"]
    terminal = p09._terminal(admin, obligation)
    assert terminal["authenticated"] is True and terminal["created_at"] == settled.settled_at
    cohort = read_native_buy_assessed_cohort(admin, peers)
    frozen = _freeze_outcome_population(admin, cohort)
    assert all(frozen[key] == unit[key] == policy[key] for key in parents._POLICY_KEY)

    with monkeypatch.context() as patch:
        patch.setattr(codec, "_pinned", partial(native_brief_source, codec._pinned))
        patch.setattr(confidence, "install_calibration_confidence_policy_fixture", install_native_confidence_partition)
        patch.setattr(intervals, "install_calibration_interval_policy_fixture", install_native_calibration_interval)
        outcome_keys, written = outcomes._seal_assessed_common_cut(admin, app, cohort, frozen, patch)

    keys = {**cohort.unit, "tenant": tenant}
    observer_engine = admin
    if database_identity is not None:
        app.dispose()
        admin.dispose()
        observer_engine = admin.execution_options(isolation_level="REPEATABLE READ")
    with observer_engine.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, keys)
        assert cas._read(observer, cas._EXPERIMENT, keys)["state"] == "EVALUATED"
        assert cas._read(observer, cas._UNIT, keys)["unit_state"] == "EVALUATED"
        assert read_evidence(observer, unit) == sealed_evidence
        assert observer.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        _assert_retained_routines(protected, parents._protected_routines(observer))
        if database_identity is not None:
            assert observer.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "repeatable read"
            assert observer.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
            final_oid, final_database, final_version, final_pid, _ = observer.execute(coinstall._IDENTITY).one()
            assert (final_oid, final_database, final_version) == database_identity
            assert isinstance(final_pid, int) and original_backends is not None and final_pid not in original_backends
            assert_m1_worker_peer_lineage(observer, peers)
            bill = observer.execute(brief._BILL, outcome_keys).mappings().one()
            assert all(bill[name] == peers.assessment.result[name] for name in (
                "invocation_id", "invocation_version", "intent_sha256",
            ))
            outcomes._assert_coinstalled_business_chain(observer, outcome_keys, written)
    assert o08._read_committed(admin, locator) == retained_policy
