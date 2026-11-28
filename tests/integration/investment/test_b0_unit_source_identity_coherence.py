"""在独占 PG16 区分 Q12 的原外键与拟议的 O10 跨行来源等式。

P1 按全键核对单个来源。此处的 SELECT 只识别合成来源拼接，QP 等式另待裁决。
"""

from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_MARKET, _INPUT, _VALUATION = phase.snapshots._TABLES[1:]
_UNIT_KEY = " AND ".join(f"u.{name}=:{name}" for name in phase._UNIT_KEY)
_COHERENCE = text(f"""
    SELECT ROW(v.input_snapshot_id, v.input_snapshot_version, v.input_snapshot_sha256)
             = ROW(i.input_snapshot_id, i.input_snapshot_version, i.input_snapshot_sha256) AS valuation_input,
           ROW(v.market_event_snapshot_id, v.market_event_snapshot_version, v.market_event_snapshot_sha256)
             = ROW(m.market_event_snapshot_id, m.market_event_snapshot_version, m.market_event_snapshot_sha256)
               AS valuation_market,
           ROW(i.market_event_snapshot_id, i.market_event_snapshot_version, i.market_event_snapshot_sha256)
             = ROW(m.market_event_snapshot_id, m.market_event_snapshot_version, m.market_event_snapshot_sha256)
               AS input_market,
           ROW(e.policy_snapshot_id, e.policy_snapshot_version, e.policy_snapshot_sha256)
             = ROW(p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256)
               AS proposed_experiment_policy
    FROM dayu_platform.quant_experiment_units AS u
    JOIN dayu_platform.quant_experiments AS e
      USING (tenant_id, experiment_id, experiment_version, experiment_config_sha256)
    JOIN dayu_platform.quant_input_snapshots AS i
      USING (tenant_id, input_snapshot_id, input_snapshot_version, input_snapshot_sha256)
    JOIN dayu_platform.quant_valuation_snapshots AS v
      ON (v.tenant_id, v.valuation_snapshot_id, v.valuation_snapshot_version, v.valuation_snapshot_sha256)
       = (u.tenant_id, u.valuation_snapshot_id, u.valuation_snapshot_version, u.valuation_snapshot_sha256)
    JOIN dayu_platform.quant_market_event_snapshots AS m
      ON (m.tenant_id, m.market_event_snapshot_id, m.market_event_snapshot_version, m.market_event_snapshot_sha256)
       = (u.tenant_id, u.market_event_snapshot_id, u.market_event_snapshot_version, u.market_event_snapshot_sha256)
    JOIN dayu_platform.quant_evidence_bundles AS b
      ON (b.tenant_id, b.evidence_bundle_id, b.evidence_bundle_version, b.evidence_bundle_sha256)
       = (u.tenant_id, u.evidence_bundle_id, u.evidence_bundle_version, u.evidence_bundle_sha256)
    JOIN dayu_platform.quant_policy_snapshots AS p
      ON (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256)
       = (u.tenant_id, u.policy_snapshot_id, u.policy_snapshot_version, u.policy_snapshot_sha256)
    WHERE {_UNIT_KEY} AND i.state='SEALED' AND v.state='SEALED' AND m.state='SEALED'
      AND b.state='SEALED' AND p.state='SEALED'
""")


def _clone_sealed_snapshot(
    connection: Connection,
    table: phase.snapshots._SnapshotTable,
    original: dict[str, SqlScalar],
    label: str,
    parents: dict[str, SqlScalar],
) -> dict[str, SqlScalar]:
    """复制一份固定类型的封存合成快照，返回新全键。数据库拒绝时传播异常。"""
    source = dict(
        connection.execute(
            text(f"SELECT * FROM {table.name_sql} WHERE {table.where_sql} AND state='SEALED'"),
            original,
        )
        .mappings()
        .one()
    )
    prefix = table.key_prefix
    identity: dict[str, SqlScalar] = {
        f"{prefix}_id": uuid4(),
        f"{prefix}_version": 2,
        f"{prefix}_sha256": phase._named_digest(label),
    }
    assert original[f"{prefix}_sha256"] != identity[f"{prefix}_sha256"]
    phase.snapshots._insert(connection, table.name, {**source, **parents, **identity})
    return identity


def _commit_sources_and_units(engine: Engine) -> list[tuple[dict[str, SqlScalar], tuple[bool, bool, bool, bool]]]:
    """用相同租户、相同实验和不同批次提交正常来源及逐项拼接，返回只读断言。"""
    original = phase._seed(engine, phase._CHILDREN[1])
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, original["tenant_id"])
        market_sibling = _clone_sealed_snapshot(connection, _MARKET, original, "coherence-market", {})
        input_sibling = _clone_sealed_snapshot(connection, _INPUT, original, "coherence-input", {})
        input_other_market = _clone_sealed_snapshot(
            connection, _INPUT, original, "coherence-input-other-market", market_sibling
        )
        valuation_other_input = _clone_sealed_snapshot(
            connection, _VALUATION, original, "coherence-valuation-other-input", input_sibling
        )
        valuation_other_market = _clone_sealed_snapshot(
            connection, _VALUATION, original, "coherence-valuation-other-market", market_sibling
        )
        valuation_following_input = _clone_sealed_snapshot(
            connection, _VALUATION, original, "coherence-valuation-following-input", input_other_market
        )
        policy_sibling = phase._insert_policy(connection, original["tenant_id"])
        cases = (
            ({}, (True, True, True, True)),
            (valuation_other_input, (False, True, True, True)),
            (valuation_other_market, (True, False, True, True)),
            ({**input_other_market, **valuation_following_input}, (True, True, False, True)),
            (market_sibling, (True, False, False, True)),
            (policy_sibling, (True, True, True, False)),
        )
        rows = []
        experiment = {name: original[name] for name in phase._EXPERIMENT_KEY}
        for changes, expected in cases:
            batch = phase._insert_batch(connection, experiment)
            unit = {**original, **batch, **phase.snapshots._ids("unit"), **changes}
            phase._insert(connection, phase._UNITS, unit)
            rows.append((unit, expected))
    return rows


def test_q12_independent_fks_admit_sibling_source_splices(experiment_phase_pg: tuple[PlatformCluster, Engine]) -> None:
    """核验已提交的正常行和五种拼接，逐项区分所选快照等式与拟议的 QP 等式。"""
    _, engine = experiment_phase_pg
    rows = _commit_sources_and_units(engine)
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, rows[0][0]["tenant_id"])
        for row, expected in rows:
            actual = connection.execute(_COHERENCE, row).one()
            assert actual == expected


def test_q12_original_fks_reject_individual_source_digest_mismatch(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
) -> None:
    """逐项改动摘要并核验原 FK 名，证明全键校验本身仍然生效。"""
    _, engine = experiment_phase_pg
    original = phase._seed(engine, phase._CHILDREN[1])
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, original["tenant_id"])
        for column, constraint in (
            ("input_snapshot_sha256", "fk_unit_input"),
            ("valuation_snapshot_sha256", "fk_unit_valuation"),
            ("market_event_snapshot_sha256", "fk_unit_market_event"),
            ("evidence_bundle_sha256", "fk_unit_evidence"),
            ("policy_snapshot_sha256", "fk_unit_policy"),
        ):
            wrong = {**original, column: phase._named_digest(f"coherence-wrong-{column}")}
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                phase._insert(connection, phase._UNITS, wrong)
            cause = error.value.orig
            assert isinstance(cause, ForeignKeyViolation)
            assert (cause.sqlstate, cause.diag.constraint_name) == ("23503", constraint)
        phase._insert(connection, phase._UNITS, original)
        assert connection.execute(_COHERENCE, original).one() == (True, True, True, True)
