"""验收 P09 恢复标量边界和留存 V2 原生空历史证明。"""

from datetime import datetime, timedelta
from json import loads

import pytest
from sqlalchemy import Connection, Engine, text

from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as legacy
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = p09._SOURCE / "p09-brief-recovery-metrics.sql"
_PIN = "164784f161000d55df9ca6fe9c44d2de8d4d155cf8b441c422558879f5398a0f"
_READ = text("""
    SELECT * FROM dayu_platform._read_brief_p09_recovery_metrics_v1(
        :tenant_id,:brief_input_id,:brief_input_version,CAST(:brief_input_sha256 AS character(64)))
""")
_MEMBER = text("""
    SELECT * FROM dayu_platform._brief_p09_recovery_member_v1(
        :start_at,:end_at,:observation,:available_at,:deadline,:slo,:latest_state,:first_state,:first_at)
""")
_RATE = text("""
    SELECT * FROM dayu_platform._brief_p09_recovery_rate_v1(
        :expected,:matured,:successful,:minimum_matured,:minimum_rate)
""")
_Row = p09._Row
_MEMBER_CASES = (
    # Availability, observation, deadline, latest, first terminal, its time, output.
    (0, 5, 20, "DUE", None, None, (True, True, 5, False, False, False, None)),
    (0, 6, 20, "DUE", None, None, (True, True, 6, True, True, False, None)),
    (0, 5, 5, "DUE", None, None, (True, True, 5, True, True, False, None)),
    (5, 4, 20, "PENDING_T1", None, None, (True, True, 0, False, False, False, None)),
    (-1, 5, 20, "DUE", None, None, (False, True, 6, True, False, False, None)),
    (10, 16, 20, "DUE", None, None, (False, True, 6, True, False, False, None)),
    (0, 10, 20, "REVERSED", "SETTLED", 5, (True, False, 10, False, True, True, 5)),
    (0, 10, 5, "SETTLED", "SETTLED", 5, (True, False, 10, False, True, False, 5)),
    (0, 10, 20, "REVERSED", "FAILED_CLOSED", 1, (True, False, 10, False, True, False, 1)),
    (0, 3, 20, "FAILED_CLOSED", "FAILED_CLOSED", 1, (True, True, 3, False, True, False, 1)),
)
_RATE_CASES = (
    ((0, 0, 0, 999, 1_000_000), (None, None, None, True)),
    ((1, 0, 0, 0, 0), (None, True, False, False)),
    ((4, 3, 2, 3, 666_666), (666_666, True, True, True)),
    ((4, 3, 2, 4, 666_667), (666_666, False, False, False)),
    ((1, 1, 0, 1, 1), (0, True, False, False)),
    ((2**63 - 1, 2**63 - 1, 2**63 - 2, 0, 999_999), (999_999, True, True, True)),
)


def install_p09_brief_recovery_metrics_fixture(conn: Connection) -> None:
    """安装固定摘要的只读候选及私有计算函数。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _read(conn: Connection, brief: _Row) -> _Row:
    """按留存 Q68 精确键读取源承诺及计算结果。"""
    return dict(conn.execute(_READ, brief).mappings().one())


def _assert_reducers(conn: Connection, start: datetime) -> None:
    """用独立微秒向量核对边界、首次失败和宽整数比例。"""
    for available, observed, deadline, latest, terminal, terminal_at, expected in _MEMBER_CASES:
        actual = conn.execute(_MEMBER, {
            "start_at": start, "end_at": start + timedelta(microseconds=10),
            "observation": start + timedelta(microseconds=observed),
            "available_at": start + timedelta(microseconds=available),
            "deadline": start + timedelta(microseconds=deadline),
            "slo": 5, "latest_state": latest, "first_state": terminal,
            "first_at": start + timedelta(microseconds=terminal_at) if terminal_at is not None else None,
        }).one()
        assert actual == expected
    keys = ("expected", "matured", "successful", "minimum_matured", "minimum_rate")
    for counts, expected in _RATE_CASES:
        assert conn.execute(_RATE, dict(zip(keys, counts, strict=True))).one() == expected


def test_p09_recovery_reduces_complete_native_empty_history(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """在真实 Q68 之后验证历史空证明、字节域、权限和重复读取。"""
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=policy.prepare_brief_policy_fixture)
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        legacy.install_human_brief_input_seal_fixture(conn)
        p09.install_p09_brief_input_fixture(conn)
        install_p09_brief_recovery_metrics_fixture(conn)
        genesis, cut = legacy.settlement.seed_settlement_knowledge_genesis(conn, unit)
        legacy.settlement._insert(conn, "settlement_knowledge_heads", genesis)
    p09._approve_capacity(admin, unit, settlement_events=0)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            common = dict(conn.execute(final._FINAL, keys).mappings().one())
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            incident.seed_brief_incident_genesis_fixture(conn, keys)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            retained = dict(conn.execute(p09._SEAL, keys).mappings().one())

    scope = {**retained, "tenant": unit["tenant_id"]}
    v6._assert_rejected(app, _READ, scope, "42501", "permission denied for function _read_brief_p09_recovery_metrics_v1")
    stable = admin.execution_options(isolation_level="REPEATABLE READ")
    wrong_hash = {**scope, "brief_input_sha256": "0" * 64}
    v6._assert_rejected(stable, _READ, wrong_hash, "23514", "BRIEF_P09_RECOVERY_METRICS_INVALID")
    with stable.begin() as conn:
        v6._tenant(conn, scope)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        row = _read(conn, scope)
        assert _read(conn, scope) == row
        start, end = common["return_observation_start_at"], common["return_observation_end_at"]
        assert isinstance(start, datetime) and isinstance(end, datetime)
        delta = end - start
        assert row["epoch_duration_us"] == (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
        _assert_reducers(conn, start)

    assert tuple(row[k] for k in ("expected_count", "matured_count", "successful_count")) == (0, 0, 0)
    assert tuple(row[k] for k in ("success_rate_ppm", "minimum_matured_met", "minimum_success_rate_met")) == (
        None, None, None,
    )
    assert row["recovery_slo_met"] is True and row["open_continuation_overdue"] is False
    data = row["evidence_bytes"]
    assert isinstance(data, bytes)
    body = loads(data)
    assert data == codec._canonical(body)
    assert row["evidence_sha256"] == codec._domain_hash("DAYU_STAGED_BRIEF_P09_RECOVERY_METRICS_V1", data)
    assert body["members"] == [] and body["complete_obligation_count"] == 0
    assert body["settlement_cut"]["knowledge_commit_sha256"] == cut["knowledge_commit_sha256"]
    assert body["brief_input"]["brief_input_sha256"] == retained["brief_input_sha256"]
    observation = retained["settlement_observation_cutoff_at"]
    assert isinstance(observation, datetime)
    assert body["observation_at"] == codec._epoch_microseconds(observation)
