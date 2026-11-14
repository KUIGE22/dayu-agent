"""验证 P09 观察入口拒绝未来知识时刻及原 O15 终态来源。"""

from datetime import datetime

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_brief_settlement_recovery_prefix as recovery
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_p09_history_capacity as capacity
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = recovery._SOURCE.with_name("p09-o42-observation-clock.sql")
_PIN = "ffb85a23dda080856c66bcab96f6baf0676f15ff38050a52903e6e058ccf02d4"
_ENTRY = "_capture_brief_p09_observation_v2"
_CAPTURE = text(f"""
    SELECT (p.common_outcome).as_of_at,(p.common_outcome).sealed_at,
        (p.settlement_cut).knowledge_commit_ordinal,(p.incident_cut).incident_commit_ordinal,
        p.observation_at
    FROM dayu_platform.{_ENTRY}(:tenant_id,:experiment_id,CAST(:experiment_version AS bigint),
        CAST(:experiment_config_sha256 AS character(64)),:outcome_snapshot_id,
        CAST(:outcome_snapshot_version AS bigint),CAST(:outcome_snapshot_sha256 AS character(64))) p
""")


def install_p09_observation_clock_fixture(conn: Connection) -> None:
    """安装固定摘要的历史前缀与私有观察函数，摘要偏离时抛异常。"""
    for source, digest in ((recovery._SOURCE, recovery._PIN), (capacity._SOURCE, capacity._PIN), (_SOURCE, _PIN)):
        conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)


def _capture(conn: Connection, keys: Row) -> Row:
    """以现有 owner 获取一次真实观察时刻和截点，数据库拒绝直接传播。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    record = dict(conn.execute(_CAPTURE, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return record


@pytest.mark.parametrize("case", ["genesis", "legacy"])
def test_o42_observation_requires_admitted_cut_and_producer_clock(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    """保护的原生观察接受合法创世，拒绝未来时间、坏摘要和真实原 O15 的旧时钟来源。"""
    admin, app = shadow_v6_candidate_pg
    if case == "legacy":
        keys, _ = eligible.publish_eligible_outcomes(
            admin, app, monkeypatch, prepare_brief_policy=policy.prepare_brief_policy_fixture,
        )
        with admin.begin() as conn:
            conn.exec_driver_sql(codec._pinned(outcomes._SQL, outcomes._PIN).decode(),
                                 execution_options=archive._NO_PARAMETERS)
            brief.install_human_brief_input_seal_fixture(conn)
            install_p09_observation_clock_fixture(conn)
            v6._tenant(conn, keys)
            incident.seed_brief_incident_genesis_fixture(conn, keys)
            terminal = conn.execute(text("""
                SELECT business_effective_at,created_at
                FROM dayu_platform.shadow_settlement_obligation_events
                WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                    =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
                  AND event_kind='SETTLED'
            """), keys).one()
            assert terminal.business_effective_at < terminal.created_at
    else:
        unit = publication._install_and_seed(admin, prepare_brief_policy=policy.prepare_brief_policy_fixture)
        with admin.begin() as conn:
            brief.install_human_brief_input_seal_fixture(conn)
            install_p09_observation_clock_fixture(conn)
            v6._tenant(conn, unit)
            head, _ = brief.settlement.seed_settlement_knowledge_genesis(conn, unit)
            brief.settlement._insert(conn, "settlement_knowledge_heads", head)
            incident.seed_brief_incident_genesis_fixture(conn, unit)
        with system.staged_system_engine(admin) as executor:
            system_rr = executor.execution_options(isolation_level="REPEATABLE READ")
            keys = publication.stage_all_ineligible_outcomes(admin, system_rr, unit)
            with system_rr.begin() as conn:
                v6._tenant(conn, keys)
                conn.execute(eligible.final._FINAL, keys).one()

    capacity.approve_p09_capacity_fixture(admin, keys, limits=(5, 4, 1, 0))
    v6._assert_rejected(app, _CAPTURE, keys, "42501", f"permission denied for function {_ENTRY}")
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        with pytest.raises(DBAPIError) as no_snapshot, conn.begin_nested():
            _capture(conn, keys)
        o44._assert_rejection(no_snapshot.value, "25001", "BRIEF_P09_OBSERVATION_REQUIRES_REPEATABLE_READ")

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        if case == "legacy":
            with pytest.raises(DBAPIError) as legacy, conn.begin_nested():
                _capture(conn, keys)
            o44._assert_rejection(legacy.value, "55000", "BRIEF_P09_TERMINAL_CLOCK_AUTHORITY_UNAVAILABLE")
        else:
            original = _capture(conn, keys)
            now, outcome_time, sealed = original["observation_at"], original["as_of_at"], original["sealed_at"]
            assert isinstance(now, datetime) and isinstance(outcome_time, datetime) and isinstance(sealed, datetime)
            assert outcome_time <= sealed < now
            assert (original["knowledge_commit_ordinal"], original["incident_commit_ordinal"]) == (0, 0)
            trial = conn.begin_nested()
            try:
                # Genesis digest excludes metadata time; update the existing exact
                # head pair together to isolate the final observation clock guard.
                assert conn.execute(text("""
                    UPDATE dayu_platform.human_decision_safety_incident_heads
                    SET updated_at=created.created_at+interval '1 hour'
                    FROM dayu_platform.human_decision_safety_incident_commits created
                    WHERE (created.tenant_id,created.experiment_id,created.experiment_version,created.experiment_config_sha256)
                        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
                    AND created.incident_commit_ordinal=0
                    AND (human_decision_safety_incident_heads.tenant_id,human_decision_safety_incident_heads.experiment_id,
                         human_decision_safety_incident_heads.experiment_version,
                         human_decision_safety_incident_heads.experiment_config_sha256)
                        =(created.tenant_id,created.experiment_id,created.experiment_version,created.experiment_config_sha256)
                """), keys).rowcount == 1
                assert conn.execute(text("""
                    UPDATE dayu_platform.human_decision_safety_incident_commits SET created_at=created_at+interval '1 hour'
                    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,incident_commit_ordinal)
                        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,0)
                """), keys).rowcount == 1
                with pytest.raises(DBAPIError) as future, conn.begin_nested():
                    _capture(conn, keys)
                o44._assert_rejection(future.value, "23514", "BRIEF_P09_OBSERVATION_CLOCK_INVALID")
            finally:
                trial.rollback()
        assert conn.execute(text("""
            SELECT (
                SELECT count(*) FROM dayu_platform.human_decision_brief_inputs WHERE tenant_id=:tenant_id
            ),(
                SELECT count(*) FROM dayu_platform.human_decision_brief_input_items WHERE tenant_id=:tenant_id
            )
        """), keys).one() == (0, 0)
