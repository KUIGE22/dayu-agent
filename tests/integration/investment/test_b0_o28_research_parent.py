"""在原 P1 隔离库将真实 Job/ARC/O01 和受控 PRIMARY Q29 绑定至同一 Q12 并持久化受控 Q31。"""

from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o28_research_parent import (
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
    seed_invocation_result,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration

_READ = text(f"""
    SELECT r.unit_id, r.evidence_bundle_id, r.invocation_id, r.role, r.state, r.send_authority_id,
           a.id, a.send_authority_state, a.invocation_authority_slot_active,
           j.state, j.payload_bytes, p.currency, b.state, b.max_hold_minor,
           q.sink_key_sha256, q.envelope_sha256, q.result_document_sha256, q.host_outcome,
           q.committed_at >= r.created_at AS ordered
    FROM dayu_platform.agent_research_invocations r
    JOIN dayu_platform.quant_experiment_units u USING (
        {', '.join(phase._UNIT_KEY)}, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256
    )
    JOIN dayu_platform.agent_run_correlations a ON (
        a.tenant_id, a.job_run_id, a.id, a.reserved_host_run_id, a.original_invocation_attempt_id,
        a.original_invocation_attempt_fence, a.original_invocation_attempt_token_sha256
    ) = (
        r.tenant_id, r.job_run_id, r.correlation_id, r.reserved_host_run_id, r.original_invocation_attempt_id,
        r.original_invocation_attempt_fence, r.original_invocation_attempt_token_sha256
    )
    JOIN dayu_platform.job_runs j ON j.tenant_id=r.tenant_id AND j.id=r.job_run_id
    JOIN dayu_platform.model_pricing_snapshots p ON (p.tenant_id,p.pricing_snapshot_id,p.pricing_snapshot_version,
        p.pricing_snapshot_sha256)=(r.tenant_id,r.pricing_snapshot_id,r.pricing_snapshot_version,r.pricing_snapshot_sha256)
    JOIN dayu_platform.model_budget_reservations b ON (b.tenant_id,b.reservation_id,b.reservation_fingerprint)
        =(r.tenant_id,r.reservation_id,r.reservation_fingerprint)
    JOIN dayu_platform.agent_run_outcome_commits q ON (q.tenant_id,q.job_run_id,q.correlation_id,
        q.reserved_host_run_id,q.sink_key_sha256)=(r.tenant_id,r.job_run_id,r.correlation_id,r.reserved_host_run_id,r.sink_key_sha256)
    WHERE r.tenant_id=:tenant_id AND r.invocation_id=:invocation_id
""")


_READ_RESULT = text("""
    SELECT x.* FROM dayu_platform.agent_research_invocation_results x
    JOIN dayu_platform.agent_research_invocations r USING (tenant_id, invocation_id, invocation_version, intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits q ON (
        q.tenant_id, q.sink_key_sha256, q.envelope_sha256, q.result_document_sha256
    ) = (x.tenant_id, x.sink_key_sha256, x.generic_envelope_sha256, x.generic_result_document_sha256)
    WHERE x.tenant_id=:tenant_id AND x.result_id=:result_id AND x.result_version=:result_version
      AND x.sink_key_sha256=r.sink_key_sha256 AND x.host_outcome=q.host_outcome AND x.result_bytes=q.result_document_bytes
      AND x.original_invocation_attempt_id=r.original_invocation_attempt_id
      AND x.completing_attempt_id=q.completing_attempt_id
""")


def test_primary_invocation_binds_real_job_arc_outcome_and_unit(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """参数为原 P1 隔离引擎。核对真实 Job/ARC/O01 和受控 Q29/Q31 的持久血缘。"""
    engine, app = shadow_v6_pg
    with engine.begin() as conn:
        install_fixture_research_routines(conn)
    portfolio, opening = genesis._parents_and_genesis(engine)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        scope, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
    arc = enqueue_and_reserve(engine, app, scope)
    with engine.begin() as conn:
        invocation = seed_bound_research_invocation(conn, scope, arc)
    generic = commit_generic_fixture(app, arc)
    assert generic["correlation_id"] == arc["id"] and generic["sink_key_sha256"] == invocation["sink_key_sha256"]
    sibling_arc = enqueue_and_reserve(engine, app, scope, run_name="foreign-sink")
    sibling = commit_generic_fixture(app, sibling_arc)
    assert sibling["sink_key_sha256"] != generic["sink_key_sha256"]
    with engine.begin() as conn:
        result = seed_invocation_result(conn, invocation)
    engine.dispose()
    with engine.begin() as observer:
        assert dict(observer.execute(_READ_RESULT, result).mappings().one()) == result
        assert result["result_bytes"] == generic["result_document_bytes"]
        assert result["committed_at"] == generic["committed_at"]
        stored = observer.execute(_READ, invocation).one()
        assert stored[:10] == (
            scope["unit_id"], invocation["evidence_bundle_id"], invocation["invocation_id"], "PRIMARY",
            "BOUND_HOLD_COMMITTED", None, arc["id"], "UNISSUED", True, "leased",
        )
        assert str(scope["unit_id"]).encode() in stored[10]
        assert stored[11:] == ("USD", "HOLD_COMMITTED", 100, generic["sink_key_sha256"],
                              generic["envelope_sha256"], generic["result_document_sha256"], generic["host_outcome"], True)
        for column, value, constraint in (
            ("unit_id", uuid4(), "fk_invocation_unit_evidence"),
            ("original_invocation_attempt_fence", 2, "fk_invocation_original_correlation"),
            ("pricing_snapshot_sha256", "e" * 64, "fk_invocation_pricing_billing_scope"),
            ("reservation_fingerprint", "e" * 64, "fk_invocation_budget_subject"),
        ):
            with pytest.raises(IntegrityError) as rejected, observer.begin_nested():
                observer.execute(text(f"""
                    UPDATE dayu_platform.agent_research_invocations SET {column}=:bad
                    WHERE tenant_id=:tenant_id AND invocation_id=:invocation_id
                """), {**invocation, "bad": value})
            assert isinstance(rejected.value.orig, ForeignKeyViolation)
            assert rejected.value.orig.diag.constraint_name == constraint
        assert observer.execute(_READ, invocation).one() == stored
        for column, value in (
            ("sink_key_sha256", sibling["sink_key_sha256"]),
            ("generic_envelope_sha256", sibling["envelope_sha256"]),
            ("generic_result_document_sha256", "e" * 64),
        ):
            with pytest.raises(IntegrityError) as rejected, observer.begin_nested():
                observer.execute(text(f"""
                    UPDATE dayu_platform.agent_research_invocation_results SET {column}=:bad
                    WHERE tenant_id=:tenant_id AND result_id=:result_id AND result_version=:result_version
                """), {**result, "bad": value})
            assert isinstance(rejected.value.orig, ForeignKeyViolation)
            assert rejected.value.orig.diag.constraint_name == "fk_invocation_result_generic_outcome"
        assert dict(observer.execute(_READ_RESULT, result).mappings().one()) == result
