"""在原 0008 的独占 PG16 验证实验臂、单元和槽的物理相位守卫。

原冻结相位片段 SHA-256 为 c7dc38e2336e01619a9b7c6ab0911ffd1302cacf9584cae5b70f7bab39e7eb87。
前一夹具候选 SHA-256 为 9d0a138e67a77553fd1e3947db304e10782df91a7a1134388f18d7704d7d477f。
当前候选保留 Q12/Q14 的 ADMITTED/RUNNING 准入，并让 Q14 锁定原 Q12 后核对已持久化资格。
仅扩充函数 owner 读取这九列所需的权限。原 Q11/Q12、锁顺序及完整外键保留。
此夹具用于隔离验证，业务 owner、完整迁移及部署验收另行完成。
"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_snapshot_storage_guards as snapshots
from tests.integration.investment.conftest import (
    PlatformCluster,
    _cleanup_cluster,
    _start_cluster,
    create_temporary_login,
    drop_temporary_login,
    run_alembic_upgrade,
)
from tests.integration.investment.test_b0_f0_predecessor_lineage import _await_f0_lock_wait
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_FIXTURE = Path(__file__).with_name("fixtures") / "q11_q12_q14"
_SQL_FILES = (
    (snapshots._FIXTURE / "p1.sql", "eef51a3313248f653421a878996038146eb9a88ac89b147bcbfe431646313c0e"),
    (_FIXTURE / "p1.sql", "1d20303a7261be1eb4ca7178864311b117b562b1fe68ddcd9bb6bdfb88d843d1"),
    (_FIXTURE / "phase.sql", "867bef14f122d5f0b4a64c3ae5c164c4012e31c53a7f0ec70709a1b0695e7975"),
)
_SCHEMA = "dayu_platform"
_OWNER = "dayu_platform_function_owner"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_STAMP = snapshots._TIMESTAMP
_WAIT_SECONDS = 15
_PHASE_ERROR = "QUANT_PARENT_PHASE_INVALID"
_EXPERIMENT_ERROR = "COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID"
_EXPERIMENT_KEY = ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256")
_BATCH_KEY = (*_EXPERIMENT_KEY, "decision_batch_id", "decision_batch_version", "decision_batch_sha256")
_UNIT_KEY = (*_BATCH_KEY, "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id")
_EXPERIMENTS = "quant_experiments"
_BATCHES = "quant_decision_batches"
_ARMS = "quant_experiment_arms"
_UNITS = "quant_experiment_units"
_SLOTS = "quant_decision_slots"
_POLICY = "quant_policy_snapshots"
_EVIDENCE = "quant_evidence_bundles"
_FIXTURE_TABLES = frozenset((_EXPERIMENTS, _BATCHES, _ARMS, _UNITS, _SLOTS, _POLICY, _EVIDENCE))


@dataclass(frozen=True, slots=True)
class _Child:
    """一个固定子表及其直接父表锁的已知物理期望。"""

    table: str
    row_key: str
    guard: str
    body_sha256: str
    close_sql: str


_CHILDREN = (
    _Child(
        _ARMS,
        "arm_id",
        "q011_parent_phase_v1",
        "943a6bfdc10230068388dd983218eb39d2e76bd0ee15c83fe0a7b4eee098bb63",
        "UPDATE dayu_platform.quant_experiments SET state='ADMITTED', row_version=1 WHERE tenant_id=:tenant_id",
    ),
    _Child(
        _UNITS,
        "unit_id",
        "q012_parent_phase_v1",
        "69f6fe8b1931d05e64bb908fb3ca19088bd681211f05817e0a78aa25b4786e58",
        "UPDATE dayu_platform.quant_decision_batches SET input_state='INPUT_COMPLETE', input_row_version=1 "
        "WHERE tenant_id=:tenant_id",
    ),
    _Child(
        _SLOTS,
        "decision_slot_id",
        "q014_parent_phase_v1",
        "9f6009ea3a3e974e91f5c6b50fe595fe201d9f8b5b96456db258f8ae71bc135b",
        "UPDATE dayu_platform.quant_decision_batches SET input_state='INPUT_COMPLETE', input_row_version=1 "
        "WHERE tenant_id=:tenant_id",
    ),
)


@pytest.fixture(scope="module")
def experiment_phase_pg() -> Iterator[tuple[PlatformCluster, Engine]]:
    """启动原 0008 独占集群、安装字节核验的 P1 和相位守卫，结束时清理。"""
    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        run_alembic_upgrade(cluster.bootstrap_dsn)
        with engine.begin() as connection:
            assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                "0008_candidate_intake"
            )
            for source, expected in _SQL_FILES:
                body = source.read_bytes()
                assert sha256(body).hexdigest() == expected
                connection.exec_driver_sql(body.decode("utf-8"), execution_options={"no_parameters": True})
            connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {_OWNER}")
        yield cluster, engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _insert(connection: Connection, table: str, values: dict[str, SqlScalar]) -> None:
    """参数为连接、固定合成表及列值。插入一行，数据库拒绝时传播异常。"""
    assert table in _FIXTURE_TABLES
    columns = ", ".join(values)
    binds = ", ".join(f":{column}" for column in values)
    connection.execute(text(f"INSERT INTO {_SCHEMA}.{table} ({columns}) VALUES ({binds})"), values)


def _named_digest(label: str) -> str:
    """参数为合成标识。返回稳定摘要，编码失败时传播异常。"""
    return snapshots._digest(f"phase-fixture:{label}")


def _insert_policy(connection: Connection, tenant: SqlScalar) -> dict[str, SqlScalar]:
    """参数为连接及租户。写入合成策略父行并返回完整身份，数据库失败时传播异常。"""
    keys = snapshots._ids("policy_snapshot")
    _insert(
        connection,
        _POLICY,
        {
            "tenant_id": tenant,
            **keys,
            "policy_bytes": b'{"fixture":"phase policy"}',
            "lot_rounding": "TOWARD_ZERO",
            "caution_cap_ppm": 100_000,
            "currency": "USD",
            "fee_tax_slippage_sha256": _named_digest("fees"),
            "risk_t1_fallback_sha256": _named_digest("risk"),
            "threshold_policy_version": 1,
            "threshold_policy_sha256": _named_digest("threshold"),
            "return_method_version": 1,
            "return_window_seconds": 60,
            "return_anchor_kind": "OUTCOME_AS_OF",
            "return_anchor_timezone": "UTC",
            "brief_policy_version": 1,
            "brief_policy_sha256": _named_digest("brief"),
            "billing_limitation_mode": "REQUIRE_ACTUAL_ALWAYS",
            "state": "SEALED",
            "row_version": 1,
            "created_at": _STAMP,
            "sealed_at": _STAMP,
        },
    )
    return keys


def _insert_experiment(connection: Connection, tenant: SqlScalar, policy: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """参数为连接、租户和策略键。写入合成 DRAFT 实验并返回其键，数据库失败时传播异常。"""
    keys: dict[str, SqlScalar] = {
        "tenant_id": tenant,
        "experiment_id": uuid4(),
        "experiment_version": 1,
        "experiment_config_sha256": _named_digest("config"),
    }
    _insert(
        connection,
        _EXPERIMENTS,
        {
            **keys,
            **policy,
            "cost_base_currency": "USD",
            "eligibility_sha256": _named_digest("eligibility"),
            "assignment_mode": "PAIRED_WITHIN_UNIT",
            "horizon_id": "fixture-horizon",
            "minimum_window_seconds": 60,
            "stop_policy_sha256": _named_digest("stop"),
            "cost_allocation_policy_version": 1,
            "cost_allocation_policy_sha256": _named_digest("allocation-policy"),
            "cost_recipient_manifest_sha256": _named_digest("recipient-manifest"),
            "shared_pool_recipient_id": uuid4(),
            "shared_pool_recipient_sha256": _named_digest("shared-recipient"),
            "shared_pool_weight_ppm": 0,
            "positive_cost_weight_recipient_count": 1,
            "state": "DRAFT",
            "row_version": 0,
            "created_at": _STAMP,
        },
    )
    return keys


def _arm(experiment: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """参数为实验键。返回 Q0 合成实验臂，编码失败时传播异常。"""
    return {
        **experiment,
        "arm_id": uuid4(),
        "arm_code": "Q0",
        "treatment_policy_sha256": _named_digest("treatment"),
        "cost_allocation_weight_ppm": 1_000_000,
        "cost_recipient_sha256": _named_digest("arm-recipient"),
        "created_at": _STAMP,
    }


def _set_experiment_phase(connection: Connection, tenant: SqlScalar, state: str) -> None:
    """参数为连接、租户及测试阶段。设置合成父状态，数据库拒绝时传播异常。"""
    frozen = state in ("FROZEN", "EVALUATED")
    connection.execute(
        text("""
        UPDATE dayu_platform.quant_experiments
        SET state=:state, frozen_materialized_unit_count=:count,
            frozen_materialized_unit_manifest_root_sha256=:root
        WHERE tenant_id=:tenant
    """),
        {
            "state": state,
            "count": 1 if frozen else None,
            "root": _named_digest("unit-manifest") if frozen else None,
            "tenant": tenant,
        },
    )


def _insert_batch(connection: Connection, experiment: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """参数为连接和实验键。写入合成 MATERIALIZING 批次并返回其键，失败时传播异常。"""
    keys = {**experiment, **snapshots._ids("decision_batch")}
    _insert(
        connection,
        _BATCHES,
        {
            **keys,
            "expected_unit_count": 1,
            "eligible_unit_count": 1,
            "ineligible_unit_count": 0,
            "expected_slot_count": 3,
            "unit_manifest_root_sha256": _named_digest("unit-manifest"),
            "slot_manifest_root_sha256": _named_digest("slot-manifest"),
            "batch_cutoff_at": _STAMP,
            "input_state": "MATERIALIZING",
            "execution_state": "OPEN",
            "ineligible_finalization_state": "DRAFT",
            "ineligible_expected_treatment_count": 0,
            "ineligible_expected_proposal_line_count": 0,
            "input_row_version": 0,
            "execution_row_version": 0,
            "ineligible_finalization_row_version": 0,
            "created_at": _STAMP,
        },
    )
    return keys


def _insert_evidence(connection: Connection, tenant: SqlScalar) -> dict[str, SqlScalar]:
    """参数为连接及租户。写入合成证据包并返回其键，数据库拒绝时传播异常。"""
    keys = snapshots._ids("evidence_bundle")
    _insert(
        connection,
        _EVIDENCE,
        {
            "tenant_id": tenant,
            **keys,
            "expected_item_count": 0,
            "manifest_bytes": b'{"fixture":"phase evidence"}',
            "state": "SEALED",
            "row_version": 1,
            "created_at": _STAMP,
            "sealed_at": _STAMP,
        },
    )
    return keys


def _seed_unit_eligibility(
    connection: Connection, unit: dict[str, SqlScalar], eligibility: str, *, ineligible_reason: str = "MARK_QUOTE_MISSING",
) -> None:
    """参数为连接、完整单元键及合成资格。用测试 bootstrap 写入，数据库失败时传播异常。"""
    assert eligibility in {"ELIGIBLE", "INELIGIBLE"}
    unit_key = " AND ".join(f"{name}=:{name}" for name in _UNIT_KEY)
    updated = connection.execute(
        text(f"""
            UPDATE dayu_platform.quant_experiment_units
            SET unit_state=:eligibility, eligibility_result=:eligibility, ineligible_reason=:reason,
                eligibility_policy_version=1, eligibility_policy_sha256=:policy,
                eligibility_input_sha256=:input, eligibility_receipt_id=:receipt_id,
                eligibility_receipt_version=1, eligibility_receipt_sha256=:receipt,
                last_transition_source_kind='ELIGIBILITY_RESOLUTION',
                transition_source_manifest_sha256=:transition, row_version=1
            WHERE {unit_key} AND unit_state='MATERIALIZED'
        """),
        {
            **unit,
            "eligibility": eligibility,
            "reason": ineligible_reason if eligibility == "INELIGIBLE" else None,
            "policy": _named_digest("eligibility-policy"),
            "input": _named_digest("eligibility-input"),
            "receipt_id": uuid4(),
            "receipt": _named_digest("eligibility-receipt"),
            "transition": _named_digest("eligibility-transition"),
        },
    )
    assert updated.rowcount == 1


def _seed(
    engine: Engine,
    child: _Child,
    *,
    experiment_phase: str = "RUNNING",
    unit_state: str = "ELIGIBLE",
) -> dict[str, SqlScalar]:
    """参数为引擎、目标子表、实验相位及合成单元状态。提交父行，失败时传播数据库异常。"""
    valuation_table = snapshots._TABLES[-1]
    valuation = snapshots._seed(engine, valuation_table)
    tenant = valuation["tenant_id"]
    with engine.begin() as connection:
        snapshots._set_tenant(connection, tenant)
        snapshots._seal(connection, valuation_table, valuation)
        policy = _insert_policy(connection, tenant)
        experiment = _insert_experiment(connection, tenant, policy)
        arm = _arm(experiment)
        if child.table == _ARMS:
            return arm
        _insert(connection, _ARMS, arm)
        _set_experiment_phase(connection, tenant, experiment_phase)
        batch = _insert_batch(connection, experiment)
        evidence = _insert_evidence(connection, tenant)
        company, security = uuid4(), uuid4()
        connection.execute(
            text("INSERT INTO dayu_platform.companies (id, legal_name) VALUES (:id, 'Phase fixture')"),
            {"id": company},
        )
        connection.execute(
            text("""
            INSERT INTO dayu_platform.securities (id, company_id, ticker, exchange_mic, security_type, currency)
            VALUES (:id, :company, :ticker, 'XNYS', 'equity', 'USD')
        """),
            {"id": security, "company": company, "ticker": f"FIXTURE-{security.hex}"},
        )
        snapshot_keys = {
            key: value
            for key, value in snapshots._sealed(valuation_table, valuation).items()
            if key.startswith(("input_snapshot_", "valuation_snapshot_", "market_event_snapshot_"))
        }
        unit: dict[str, SqlScalar] = {
            **batch,
            **snapshots._ids("unit"),
            "candidate_id": uuid4(),
            "security_id": security,
            **snapshot_keys,
            **evidence,
            **policy,
            "unit_ordinal": 0,
            "horizon_id": "fixture-horizon",
            "unit_state": "MATERIALIZED",
            "last_transition_source_kind": "INITIAL_MATERIALIZATION",
            "transition_source_manifest_sha256": _named_digest("unit-transition"),
            "row_version": 0,
            "created_at": _STAMP,
        }
        if child.table == _UNITS:
            return unit
        _insert(connection, _UNITS, unit)
        if unit_state != "MATERIALIZED":
            _seed_unit_eligibility(connection, unit, unit_state)
        return {
            **{key: unit[key] for key in _UNIT_KEY},
            "arm_id": arm["arm_id"],
            "arm_code": arm["arm_code"],
            "decision_slot_id": uuid4(),
            "execution_window_id": uuid4(),
            "slot_policy_sha256": _named_digest("slot-policy"),
            "slot_sha256": _named_digest("slot"),
            "created_at": _STAMP,
        }


def _assert_check(error: DBAPIError, expected: str) -> None:
    """参数为数据库错误和期望诊断。核验拒绝来自相位守卫，失配时抛断言。"""
    cause = error.orig
    assert isinstance(cause, CheckViolation)
    assert (cause.sqlstate, cause.diag.message_primary) == ("23514", expected)


def _select_child(connection: Connection, child: _Child, row: dict[str, SqlScalar]) -> list[dict[str, SqlScalar]]:
    """参数为连接、固定表及键。返回实际子行，无记录时返回空列表。"""
    result = connection.execute(
        text(f"SELECT * FROM {_SCHEMA}.{child.table} WHERE tenant_id=:tenant_id AND {child.row_key}=:{child.row_key}"),
        row,
    )
    return [dict(row) for row in result.mappings()]


def _set_batch_phase(connection: Connection, row: dict[str, SqlScalar], phase: str) -> None:
    """参数为连接、父键及相位。更新合成批次，数据库拒绝时传播异常。"""
    connection.execute(
        text("""
        UPDATE dayu_platform.quant_decision_batches
        SET input_state=:phase, sealed_at=:sealed_at WHERE tenant_id=:tenant_id
    """),
        {**row, "phase": phase, "sealed_at": _STAMP if phase == "FROZEN" else None},
    )


@pytest.mark.parametrize("child", _CHILDREN, ids=lambda child: child.table)
def test_experiment_phase_guards_admit_exact_parent_and_reject_wrong_identity(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
    child: _Child,
) -> None:
    """参数为隔离集群及子表。校验真实入库、完整父身份与租户隔离，失配时抛断言。"""
    _, engine = experiment_phase_pg
    row = _seed(engine, child)
    wrong_keys = {
        _ARMS: ("experiment_config_sha256", _PHASE_ERROR),
        _UNITS: ("decision_batch_sha256", _PHASE_ERROR),
        _SLOTS: ("unit_sha256", _PHASE_ERROR),
    }
    key, message = wrong_keys[child.table]
    with engine.begin() as connection:
        snapshots._set_tenant(connection, uuid4())
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, row)
        _assert_check(error.value, _PHASE_ERROR if child.table == _ARMS else _EXPERIMENT_ERROR)
        snapshots._set_tenant(connection, row["tenant_id"])
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, {**row, key: _named_digest("wrong-existing-parent-key")})
        _assert_check(error.value, message)
        _insert(connection, child.table, row)

    with engine.connect() as connection:
        records = _select_child(connection, child, row)
        assert len(records) == 1
        assert {key: records[0][key] for key in row} == row


@pytest.mark.parametrize("child", _CHILDREN[1:], ids=lambda child: child.table)
@pytest.mark.parametrize("closed", ["INPUT_COMPLETE", "FROZEN"])
def test_experiment_units_and_slots_stop_at_closed_batch(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
    child: _Child,
    closed: str,
) -> None:
    """参数为隔离集群、子表及关闭状态。验证闭合批次在同一数据库拒绝追加。"""
    _, engine = experiment_phase_pg
    row = _seed(engine, child, experiment_phase="ADMITTED")
    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        _set_batch_phase(connection, row, closed)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, row)
        _assert_check(error.value, _PHASE_ERROR)
        _set_batch_phase(connection, row, "MATERIALIZING")
        _insert(connection, child.table, row)
    with engine.connect() as connection:
        assert len(_select_child(connection, child, row)) == 1


@pytest.mark.parametrize("child", _CHILDREN[1:], ids=lambda child: child.table)
@pytest.mark.parametrize("wrong", ["FROZEN", "EVALUATED", "digest"])
def test_experiment_population_rejects_frozen_or_digest_drift(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
    child: _Child,
    wrong: str,
) -> None:
    """参数为隔离集群、子表和偏离类型。验证错误实验先于批次被拒绝，失配时抛断言。"""
    _, engine = experiment_phase_pg
    row = _seed(engine, child)
    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        if wrong == "digest":
            rejected = {**row, "experiment_config_sha256": _named_digest("wrong-existing-experiment")}
        else:
            _set_experiment_phase(connection, row["tenant_id"], wrong)
            rejected = row
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, rejected)
        _assert_check(error.value, _EXPERIMENT_ERROR)
        assert _select_child(connection, child, row) == []


@pytest.mark.parametrize("child", _CHILDREN[1:], ids=lambda child: child.table)
def test_experiment_phase_guard_rejects_draft_before_membership(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
    child: _Child,
) -> None:
    """参数为隔离集群和子表。核对 DRAFT 父不能新增单元或槽，失配时抛断言。"""
    _, engine = experiment_phase_pg
    # 先在 ADMITTED 下准备槽所需的确切单元，隔离夹具再恢复父相位以独立验证 Q14。
    row = _seed(engine, child, experiment_phase="ADMITTED")
    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        _set_experiment_phase(connection, row["tenant_id"], "DRAFT")
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, row)
        _assert_check(error.value, _EXPERIMENT_ERROR)
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT state FROM dayu_platform.quant_experiments WHERE tenant_id=:tenant_id"),
                row,
            ).scalar_one()
            == "DRAFT"
        )
        assert _select_child(connection, child, row) == []


@pytest.mark.parametrize("state", ["MATERIALIZED", "INELIGIBLE", "ELIGIBLE"])
def test_decision_slot_checks_exact_persisted_unit_eligibility(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
    state: str,
) -> None:
    """参数为隔离集群和单位状态。验证完整已持久化资格、原父键及实际子行，失配时抛断言。"""
    _, engine = experiment_phase_pg
    child = _CHILDREN[-1]
    row = _seed(engine, child, unit_state=state)
    unit_key = " AND ".join(f"{name}=:{name}" for name in _UNIT_KEY)
    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        actual = connection.execute(
            text(f"""
                SELECT unit_state, eligibility_result, ineligible_reason, eligibility_policy_version,
                       eligibility_policy_sha256, eligibility_input_sha256, eligibility_receipt_id,
                       eligibility_receipt_version, eligibility_receipt_sha256
                FROM dayu_platform.quant_experiment_units WHERE {unit_key}
            """),
            row,
        ).one()
        assert actual.unit_state == state
        if state == "MATERIALIZED":
            assert tuple(actual)[1:] == (None,) * 8
        else:
            assert actual.eligibility_result == state
            assert actual.ineligible_reason == ("MARK_QUOTE_MISSING" if state == "INELIGIBLE" else None)
            assert actual.eligibility_policy_version == actual.eligibility_receipt_version == 1
            assert actual.eligibility_policy_sha256 == _named_digest("eligibility-policy")
            assert actual.eligibility_input_sha256 == _named_digest("eligibility-input")
            assert actual.eligibility_receipt_id is not None
            assert actual.eligibility_receipt_sha256 == _named_digest("eligibility-receipt")

        if state == "ELIGIBLE":
            _insert(connection, child.table, row)
        else:
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                _insert(connection, child.table, row)
            _assert_check(error.value, _PHASE_ERROR)
    with engine.connect() as connection:
        assert _select_child(connection, child, row) == ([row] if state == "ELIGIBLE" else [])


def test_decision_slot_remains_readable_after_input_closes(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
) -> None:
    """参数为隔离集群。独立回读已提交槽，确认关闭后拒绝再次插入，失配时抛断言。"""
    _, engine = experiment_phase_pg
    child = _CHILDREN[-1]
    row = _seed(engine, child)
    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        _insert(connection, child.table, row)
        _close(connection, child, row)

    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        assert _select_child(connection, child, row) == [row]
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, row)
        _assert_check(error.value, _PHASE_ERROR)
        assert _select_child(connection, child, row) == [row]


def test_decision_slot_retains_exact_arm_foreign_key(experiment_phase_pg: tuple[PlatformCluster, Engine]) -> None:
    """参数为隔离集群。让原相位守卫通过，核对错误 arm_code 仍被原外键拒绝。"""
    _, engine = experiment_phase_pg
    child = _CHILDREN[-1]
    row = _seed(engine, child)
    with engine.begin() as connection:
        snapshots._set_tenant(connection, row["tenant_id"])
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, child.table, {**row, "arm_code": "A1"})
        cause = error.value.orig
        assert isinstance(cause, ForeignKeyViolation)
        assert (cause.sqlstate, cause.diag.constraint_name) == ("23503", "fk_slot_arm")
        _insert(connection, child.table, row)


def _close(connection: Connection, child: _Child, row: dict[str, SqlScalar]) -> None:
    """参数为连接、受测子表及其父键。变更合成父相位，失配时抛断言。"""
    result = connection.execute(text(child.close_sql), row)
    assert result.rowcount == 1


def _waiting_writer(
    engine: Engine,
    backend: Queue[int],
    child: _Child,
    row: dict[str, SqlScalar],
    *,
    insert: bool,
) -> bool:
    """参数为引擎、后端队列、子表、行和操作。报告独立回读，数据库拒绝时传播异常。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        snapshots._set_tenant(connection, row["tenant_id"])
        pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert type(pid) is int
        backend.put(pid)
        if insert:
            _insert(connection, child.table, row)
        else:
            _close(connection, child, row)
        return bool(_select_child(connection, child, row))


@pytest.mark.parametrize("child", _CHILDREN, ids=lambda child: child.table)
@pytest.mark.parametrize("close_first", [True, False], ids=["close-first", "insert-first"])
@pytest.mark.parametrize("commit_first", [True, False], ids=["commit-first", "rollback-first"])
def test_experiment_child_append_and_parent_close_share_actual_row_lock(
    experiment_phase_pg: tuple[PlatformCluster, Engine],
    child: _Child,
    close_first: bool,
    commit_first: bool,
) -> None:
    """参数为隔离集群、子表及写者顺序。证明真实锁等待和提交或回滚后可见性。"""
    _, engine = experiment_phase_pg
    row = _seed(engine, child)
    backend: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as first, engine.connect() as observer:
            snapshots._set_tenant(first, row["tenant_id"])
            if close_first:
                _close(first, child, row)
            else:
                _insert(first, child.table, row)
            first_pid = first.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert type(first_pid) is int
            contender = pool.submit(_waiting_writer, engine, backend, child, row, insert=close_first)
            _await_f0_lock_wait(observer, backend.get(timeout=_WAIT_SECONDS), first_pid)
            if not commit_first:
                first.rollback()

        if close_first and commit_first:
            with pytest.raises(DBAPIError) as error:
                contender.result(timeout=_WAIT_SECONDS)
            _assert_check(error.value, _PHASE_ERROR)
        else:
            assert contender.result(timeout=_WAIT_SECONDS) is (close_first or commit_first)
    with engine.connect() as connection:
        assert bool(_select_child(connection, child, row)) is (close_first != commit_first)


def test_experiment_phase_guard_catalog_and_login_boundary(experiment_phase_pg: tuple[PlatformCluster, Engine]) -> None:
    """参数为隔离集群。核对实际触发器、属主、封存源码、RLS 和独立登录写权限。"""
    cluster, engine = experiment_phase_pg
    cases = tuple((child, _seed(engine, child)) for child in _CHILDREN)
    with engine.begin() as connection:
        for child, row in cases:
            catalog = connection.execute(
                text("""
                SELECT t.tgname::text, t.tgtype::integer, t.tgenabled::text, t.tgdeferrable,
                       p.proname::text, p.proowner = CAST(:owner AS regrole), p.prosecdef, p.proconfig,
                       pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
                       ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee <> p.proowner)
                FROM pg_catalog.pg_trigger AS t JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
                WHERE t.tgrelid = CAST(:child AS regclass) AND NOT t.tgisinternal
            """),
                {"owner": _OWNER, "child": f"{_SCHEMA}.{child.table}"},
            ).one()
            assert catalog == (
                f"tr_{child.guard}",
                7,
                "O",
                False,
                f"guard_{child.guard}",
                True,
                True,
                ["search_path=pg_catalog, dayu_platform", "row_security=on"],
                child.body_sha256,
                [],
            )
            snapshots._set_tenant(connection, row["tenant_id"])
            _insert(connection, child.table, row)
    for member in (_APP, _AUDIT):
        login = create_temporary_login(cluster, "postgres", member_of=member)
        runtime = create_engine(login.dsn, hide_parameters=True)
        try:
            with runtime.begin() as connection:
                assert connection.exec_driver_sql("SELECT session_user").scalar_one() == login.role
                for child, row in cases:
                    snapshots._set_tenant(connection, uuid4())
                    assert _select_child(connection, child, row) == []
                    if member == _AUDIT:
                        connection.exec_driver_sql(f"SET LOCAL ROLE {_AUDIT}")
                    else:
                        snapshots._set_tenant(connection, row["tenant_id"])
                    assert len(_select_child(connection, child, row)) == 1
                    with pytest.raises(DBAPIError) as error, connection.begin_nested():
                        _insert(connection, child.table, row)
                    assert isinstance(error.value.orig, InsufficientPrivilege)
                    for statement in (
                        f"DELETE FROM {_SCHEMA}.{child.table} WHERE tenant_id=:tenant_id",
                        f"SELECT {_SCHEMA}.guard_{child.guard}()",
                    ):
                        with pytest.raises(DBAPIError) as error, connection.begin_nested():
                            connection.execute(text(statement), row)
                        assert isinstance(error.value.orig, InsufficientPrivilege)
                    if member == _AUDIT:
                        connection.exec_driver_sql("RESET ROLE")
        finally:
            runtime.dispose()
            drop_temporary_login(cluster, login)
