"""验证独立审批的 P09 知识前缀容量和精确历史定位。"""

from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from secrets import token_hex
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_brief_settlement_recovery_prefix as recovery
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = recovery._SOURCE.with_name("p09-history-capacity.sql")
_PIN = "f2a796a0c9a3b695d2f1df8c89bc3e3f3bd9314f34b665a11a48f02ccd9a5a65"
_TABLE = "dayu_platform.staged_p09_history_capacity_profiles_v1"
_ROLE = "dayu_p09_capacity_reviewer"
_INSERT = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,policy_bytes_sha256,
        maximum_settlement_commits,maximum_settlement_events,maximum_incident_commits,maximum_incident_events,
        review_id,review_sha256
    ) VALUES (
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256,:policy_bytes_sha256,
        :maximum_settlement_commits,:maximum_settlement_events,:maximum_incident_commits,:maximum_incident_events,
        :review_id,:review_sha256
    )
""")
_PRIVATE = text("""
    SELECT dayu_platform._assert_brief_p09_history_capacity_v1(NULL::dayu_platform.common_outcome_snapshots,
        NULL::dayu_platform.settlement_knowledge_commits,NULL::dayu_platform.human_decision_safety_incident_commits)
""")
_COMMON = """
    (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
"""
_CURRENT = text(f"""
    SELECT (bound.settlement_cut).knowledge_commit_ordinal,(bound.incident_cut).incident_commit_ordinal,
        bound.capacity_profile_sha256
    FROM dayu_platform.common_outcome_snapshots s
    CROSS JOIN LATERAL dayu_platform._lock_brief_p09_capacity_heads_v1(s) bound
    WHERE {_COMMON}
""")
_HISTORY = text(f"""
    SELECT dayu_platform._assert_brief_p09_history_capacity_v1(s,k,i)
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.settlement_knowledge_commits k USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_platform.human_decision_safety_incident_commits i USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE {_COMMON} AND k.knowledge_commit_ordinal=:settlement AND i.incident_commit_ordinal=:incident
""")


@contextmanager
def p09_capacity_reviewer_fixture(admin: Engine) -> Iterator[Engine]:
    """提供仅具实际继承审批权限的隔离登录，结束后清理登录。"""
    login = f"dayu_fixture_p09_capacity_{token_hex(8)}"
    password = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(f'CREATE ROLE "{login}" LOGIN INHERIT PASSWORD \'{password}\'')
        conn.exec_driver_sql(f'GRANT {_ROLE} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    reviewer = create_engine(admin.url.set(username=login, password=password), hide_parameters=True)
    try:
        yield reviewer
    finally:
        reviewer.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')


def approve_p09_capacity_fixture(admin: Engine, keys: Row, *, limits: tuple[int, int, int, int]) -> Row:
    """审批绑定精确 Q09 的合成容量，返回该审批的持久摘要和时刻。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        q09 = dict(conn.execute(policy._POLICY, keys).mappings().one())
    wire = q09["policy_bytes"]
    assert isinstance(wire, bytes)
    params: Row = {**q09, **keys, "policy_bytes_sha256": sha256(wire).hexdigest(), "review_id": uuid4(),
                   "review_sha256": sha256(b"synthetic independent P09 row capacity review").hexdigest()}
    params.update(zip(("maximum_settlement_commits", "maximum_settlement_events",
                       "maximum_incident_commits", "maximum_incident_events"), limits, strict=True))
    with p09_capacity_reviewer_fixture(admin) as reviewer:
        with pytest.raises(DBAPIError) as wrong, reviewer.begin() as conn:
            v6._tenant(conn, params)
            conn.execute(_INSERT, {**params, "policy_bytes_sha256": "f" * 64})
        o44._assert_rejection(wrong.value, "23514", "BRIEF_P09_HISTORY_CAPACITY_APPROVAL_INVALID")
        with reviewer.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(_INSERT, params).rowcount == 1
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        return dict(conn.execute(text(f"SELECT * FROM {_TABLE} WHERE review_id=:review_id"), params).mappings().one())


def test_p09_history_capacity_checks_wide_head_counts_and_exact_historical_points(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证独立审批、创世、宽整数拒绝、未来头与历史截点隔离。"""
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=policy.prepare_brief_policy_fixture)
    with admin.begin() as conn:
        brief.install_human_brief_input_seal_fixture(conn)
        conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        v6._tenant(conn, unit)
        head, _ = brief.settlement.seed_settlement_knowledge_genesis(conn, unit)
        brief.settlement._insert(conn, "settlement_knowledge_heads", head)
        incident.seed_brief_incident_genesis_fixture(conn, unit)
    with system.staged_system_engine(admin) as executor:
        system_rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, system_rr, unit)
        with system_rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(final._FINAL, keys).one()
    history = {**keys, "settlement": 0, "incident": 0}
    v6._assert_rejected(app, _PRIVATE, history, "42501", "permission denied for function _assert_brief_p09_history_capacity_v1")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as unapproved, conn.begin_nested():
            conn.execute(_CURRENT, keys).one()
        o44._assert_rejection(unapproved.value, "55000", "BRIEF_P09_HISTORY_CAPACITY_UNAVAILABLE")
    profile = approve_p09_capacity_fixture(admin, keys, limits=(1, 0, 1, 0))
    digest = profile["capacity_profile_sha256"]
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_CURRENT, keys).one() == (0, 0, digest)
        assert conn.execute(_HISTORY, history).scalar_one() == digest
        conn.exec_driver_sql("RESET ROLE")
        with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
            conn.execute(text(f"""
                UPDATE {_TABLE} SET maximum_settlement_commits=2 WHERE review_id=:review_id
            """), profile)
        assert "IMMUTABLE" in str(immutable.value.orig)
        trial = conn.begin_nested()
        try:
            # Deliberately unclosed retained tip. The ordinal preflight must
            # reject before a heavy walk attempts to prove the absent chain.
            ordinal = 9223372036854775807
            conn.execute(text("""
                INSERT INTO dayu_platform.human_decision_safety_incident_commits
                    (tenant_id,experiment_id,experiment_version,experiment_config_sha256,incident_commit_ordinal,
                     prior_incident_commit_ordinal,prior_incident_manifest_root_sha256,prior_incident_commit_sha256,
                     incident_id,incident_version,incident_sha256,incident_manifest_root_sha256,incident_commit_sha256,created_at)
                SELECT tenant_id,experiment_id,experiment_version,experiment_config_sha256,:ordinal,
                    incident_commit_ordinal,incident_manifest_root_sha256,incident_commit_sha256,
                    :new_incident,1,repeat('d',64),repeat('e',64),repeat('f',64),clock_timestamp()
                FROM dayu_platform.human_decision_safety_incident_commits
                WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,incident_commit_ordinal)
                    =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,0)
            """), {**keys, "ordinal": ordinal, "new_incident": uuid4()})
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(_HISTORY, history).scalar_one() == digest
            with pytest.raises(DBAPIError) as oversized, conn.begin_nested():
                conn.execute(_HISTORY, {**history, "incident": ordinal}).one()
            o44._assert_rejection(oversized.value, "54000", "BRIEF_P09_HISTORY_CAPACITY_EXCEEDED")
            with pytest.raises(DBAPIError) as sibling, conn.begin_nested():
                conn.execute(_CURRENT, keys).one()
            o44._assert_rejection(sibling.value, "23514", "BRIEF_P09_HISTORY_CAPACITY_INVALID")
        finally:
            trial.rollback()
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_HISTORY, history).scalar_one() == digest
