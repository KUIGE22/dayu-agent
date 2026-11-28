"""验证原生策略驱动的合成 BUY 经原保护入口进入 Q22 和独立账本。"""

from datetime import datetime, timedelta, timezone
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_human_brief_external_gate as reviewers
from tests.integration.investment import test_b0_native_o08_buy_initial_parents as parents
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment import test_b0_staged_o08_policy_seal as o08
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_genesis8_coinstall import (
    GENESIS_VERIFY_SHA256,
    install_genesis8_for_protected_buy,
)
from tests.integration.investment.o08_native_buy_execution_fixture import (
    execute_native_buy_using_cli,
    execute_native_buy_with_o08_policy,
    prepare_native_buy_market,
)
from tests.integration.investment.o08_native_buy_genesis_profile import publish_buy_genesis_profile
from tests.integration.investment.o08_native_buy_policy_parents import attach_native_buy_policy_parents
from tests.integration.investment.o08_native_buy_settlement_fixture import (
    SETTLEMENT_PLANNER,
    SETTLEMENT_PLANNER_STAGED_SHA256,
    _routine,
    install_native_buy_settlement,
    settle_native_policy_buy,
    settle_native_policy_buys,
)
from tests.integration.investment.o08_policy_artifact_fixture import o02_intake_parameters, plan_o08_policy_artifacts
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
)

pytestmark = pytest.mark.integration
_SETTLEMENT_LEAD = timedelta(minutes=2)
_SETTLEMENT_WINDOW = timedelta(minutes=2)
_Q22 = text("""
    SELECT b.* FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :decision_batch_id,:decision_batch_version,:decision_batch_sha256)
""")


def _commit_policy(
    admin: Engine,
    tenant: UUID,
    cutoff: datetime,
    due: datetime,
    monkeypatch: pytest.MonkeyPatch,
    *, return_window_seconds: int = 1, required_external_gate_codes: tuple[str, ...] = (),
    security_id: UUID | None = None, forward_reference: bool = False,
    sell_fees: tuple[JsonValue, ...] = (), lot_size: int = 1,
    security_weights: tuple[tuple[UUID, int], ...] | None = None,
    execution_at_cutoff: bool = False,
    brief_threshold_rules: tuple[JsonValue, ...] | None = None,
) -> tuple[Row, UUID, Row]:
    """用隔离库、合成租户、截点、角色和可选镜像规则提交 O02/O08，返回策略、标的和定位键，封存不一致时失败。"""
    window_start = cutoff if execution_at_cutoff else due if forward_reference else cutoff - timedelta(seconds=1)
    genesis = publish_buy_genesis_profile(
        admin,
        tenant,
        as_of_at=cutoff,
        execution_window_id=uuid4(),
        window_start=window_start,
        window_end=window_start + timedelta(seconds=2),
        reference_max_age_microseconds=2_000_000,
        return_window_seconds=return_window_seconds,
        required_external_gate_codes=required_external_gate_codes, sell_fees=sell_fees,
        settlement_deadline_after_due_us=_SETTLEMENT_WINDOW // timedelta(microseconds=1),
        brief_threshold_rules=brief_threshold_rules,
    )
    policy_id = uuid4()
    scope: Row = {**genesis.scope, "policy_snapshot_id": policy_id, "policy_snapshot_version": 1}
    market_open = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        origin_sha = conn.execute(o08._CAPTURE, scope).scalar_one()
        refs = conn.execute(o08._ORIGINS, scope).scalars().all()
        assert list(refs) == list(genesis.refs)
        plan = plan_o08_policy_artifacts(
            conn,
            genesis.policy_bytes,
            refs,
            tenant_id=tenant,
            policy_snapshot_id=policy_id,
            market_opens=(market_open, due),
            security_id=security_id, lot_size=lot_size, security_weights=security_weights,
        )

    intake = {**scope, **o02_intake_parameters(plan, uuid4())}
    with monkeypatch.context() as patch:
        patch.setattr(reviewers, "_ROLE", o02._INTAKE_REVIEWER)
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
            v6._tenant(conn, intake)
            assert conn.execute(o02._INTAKE, intake).rowcount == 1
    with system.staged_system_engine(admin) as executor, executor.begin() as conn:
        count = len(plan.planned_rows)
        published = o02._execute_publication(conn, intake, (count, count * 2, 0))
    rows, receipt_count = o02._observe(admin, plan, intake)
    assert receipt_count == 1
    assert {row["artifact_id"]: row for row in rows} == {row["artifact_id"]: row for row in published}

    locator = {**scope, **o08._artifact_locator(plan.aggregate)}
    sealed_at, = (
        row["sealed_at"] for row in rows if str(row["artifact_id"]) == str(locator["artifact_id"])
    )
    assert isinstance(sealed_at, datetime)
    # Give the isolated VM clock room to recover after a sampled 181 ms backward step.
    approval_floor = sealed_at + timedelta(milliseconds=250)
    with monkeypatch.context() as patch:
        patch.setattr(reviewers, "_ROLE", o08._REVIEWER)
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
            v6._tenant(conn, locator)
            conn.execute(text("""
                SELECT pg_catalog.pg_sleep(
                    greatest(0, least(2, extract(epoch FROM
                        (CAST(:floor AS timestamptz) - pg_catalog.clock_timestamp()))))
                )
            """), {"floor": approval_floor})
            assert conn.execute(text("""
                SELECT pg_catalog.clock_timestamp() >= CAST(:floor AS timestamptz)
            """), {"floor": approval_floor}).scalar_one() is True, "O08 fixture database clock did not catch up"
            assert conn.execute(o08._APPROVE, plan.approval).rowcount == 1
    with admin.begin() as conn:
        timing = conn.execute(text("""
            SELECT a.created_at, a.sealed_at, review.approved_at,
                   encode(sha256(a.inline_bytes), 'hex') = review.aggregate_raw_sha256,
                   encode(sha256(a.producer_receipt_bytes), 'hex') =
                       (review.aggregate_identity->>'producer_receipt_sha256')
            FROM dayu_o08_policy_source.approvals_v1 review
            JOIN dayu_platform.quant_artifacts a ON (a.tenant_id, a.artifact_id, a.artifact_version)
                = (review.tenant_id, :artifact_id, :artifact_version)
            WHERE (review.tenant_id, review.policy_snapshot_id, review.policy_snapshot_version)
                = (:tenant_id, :policy_snapshot_id, :policy_snapshot_version)
        """), locator).one()
        created_at, sealed_at, approved_at, raw_matches, receipt_matches = timing
        assert created_at <= sealed_at <= approved_at, (
            f"O08 aggregate created_at={created_at!s}, sealed_at={sealed_at!s}, approved_at={approved_at!s}"
        )
        assert raw_matches is True and receipt_matches is True, "O08 aggregate bytes differ from approved digests"
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, locator)
            policy = dict(conn.execute(o08._SEAL, locator).mappings().one())
    assert o08._read_committed(admin, locator)[:2] == (policy, origin_sha)
    assert (policy["state"], policy["row_version"], policy["currency"]) == ("SEALED", 1, "USD")
    assert policy["policy_bytes"] == plan.policy_bytes
    if brief_threshold_rules is not None:
        retained: JsonValue = loads(plan.policy_bytes)
        initial: JsonValue = loads(genesis.policy_bytes)
        assert isinstance(retained, dict) and isinstance(initial, dict)
        for key in ("threshold_policy", "brief_policy"):
            assert retained[key] == initial[key]
            digest_key = f"{key}_sha256"
            assert policy[digest_key] == retained[digest_key] == initial[digest_key]
    return policy, plan.security_id, locator


@pytest.mark.parametrize("execution_cli", (False, True), ids=("native-ack-recovery", "real-cli"))
def test_original_combined_buy_and_t1_consume_native_o08_policy(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, execution_cli: bool,
) -> None:
    """在独占合成库验证原 BUY、提交恢复或实际 CLI，以及 Q08 到结算的账本链。不一致时抛断言。"""
    fixture = "installed_research_pg" if execution_cli else "shadow_v6_candidate_pg"
    engines = request.getfixturevalue(fixture)
    assert type(engines) is tuple and len(engines) == 2
    admin, app = engines
    assert isinstance(admin, Engine) and isinstance(app, Engine)
    tenant = uuid4()
    buy._install(admin)
    with admin.begin() as conn:
        assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        protected = parents._protected_routines(conn)
        install_genesis8_for_protected_buy(conn)
        o02._install(conn, genesis_verifier_sha=GENESIS_VERIFY_SHA256, system_auth_installed=execution_cli)
        conn.execute(
            text("""
            INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
            VALUES (:id,:slug,'Synthetic native policy BUY','active')
        """),
            {"id": tenant, "slug": f"native-o08-buy-{tenant.hex}"},
        )
    install_native_buy_settlement(admin, job_routines_installed=execution_cli)
    with admin.connect() as clock:
        now = clock.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
    now = now.astimezone(timezone.utc)
    due = now + _SETTLEMENT_LEAD
    due_midnight = due.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = min(now.replace(microsecond=0) - timedelta(seconds=1), due_midnight - timedelta(seconds=1))
    policy, security, locator = _commit_policy(admin, tenant, cutoff, due, monkeypatch)
    before = o08._read_committed(admin, locator)
    market = prepare_native_buy_market(admin, policy)
    experiment, unit = attach_native_buy_policy_parents(admin, policy, security, market_quote=market.quote)

    if execution_cli:
        obligation = execute_native_buy_using_cli(admin, app, policy, experiment, unit, market, monkeypatch, tmp_path / "execute")
    else:
        _, obligation = execute_native_buy_with_o08_policy(admin, app, policy, experiment, unit, market, monkeypatch)
    assert obligation["security_id"] == security
    assert (obligation["original_available_at"], obligation["deadline_at"]) == (due, due + _SETTLEMENT_WINDOW)
    if execution_cli:
        (settled,) = settle_native_policy_buys(
            admin, app, (obligation,), monkeypatch, settlement_cli_workspace=tmp_path / "settle",
        )
    else:
        settled = settle_native_policy_buy(admin, app, obligation, monkeypatch)
    assert (settled.unit_id, settled.obligation_id, settled.quantity, settled.economic_ordinal) == (
        unit["unit_id"],
        obligation["obligation_id"],
        2,
        4,
    )
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, locator)
        baseline = dict(observer.execute(_Q22, unit).mappings().one())
        assert all(baseline[key] == experiment[key] == unit[key] == policy[key] for key in parents._POLICY_KEY)
        assert baseline["state"] == "SEALED"
        assert isinstance(sealed_at := policy["sealed_at"], datetime)
        assert isinstance(opened_at := baseline["created_at"], datetime) and opened_at >= sealed_at
        assert observer.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        current = parents._protected_routines(observer)
        planner_oid, _, planner_sha = _routine(observer, SETTLEMENT_PLANNER)
        assert planner_sha == SETTLEMENT_PLANNER_STAGED_SHA256
        assert {oid for oid, definition in protected.items() if current.get(oid) != definition} == {planner_oid}
    assert o08._read_committed(admin, locator) == before
