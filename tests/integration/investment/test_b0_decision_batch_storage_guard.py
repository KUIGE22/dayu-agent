"""在独占 PG16 核验原 C13 存储守卫与 Q-POP 的物理组合。

直接 SQL 使用合成行，覆盖行内 CAS 和冻结群体。O10/O11/O26 owner、清单、
disposition 和处理/提案行的完整性由独立的跨表验证负责。
"""

from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment.conftest import PlatformCluster, create_temporary_login, drop_temporary_login
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_b0_experiment_population_guards import qpop_pg as qpop_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).with_name("fixtures") / "q13_storage" / "q013_storage.sql"
_SOURCE_SHA256 = "5288537748d51fb3d0994897f9ac42106b400dbd2cec300f53fa0a58db224d4b"
_BODY_SHA256 = "7dd9ede49153f432b65619c992fdd92cc64aabb325d3a6e5d5c117318f4b2f44"
_TABLE = "dayu_platform.quant_decision_batches"
_KEY = population._BATCH_KEY
_STORAGE_ERROR = phase.snapshots._STORAGE_ERROR
_DELETE = text(f"DELETE FROM {_TABLE} WHERE {_KEY}")
_COMPLETE: dict[str, SqlScalar] = {"input_state": "INPUT_COMPLETE", "input_row_version": 1}
_FREEZE: dict[str, SqlScalar] = {"input_state": "FROZEN", "input_row_version": 2, "sealed_at": phase._STAMP}


@pytest.fixture(scope="module")
def batch_storage_pg(
    experiment_phase_pg: tuple[PlatformCluster, Engine], qpop_pg: Engine
) -> Iterator[tuple[PlatformCluster, Engine]]:
    """在隔离 Q-POP 集群安装精确冻结的 C13 片段，哈希或 SQL 失配时失败。"""
    cluster, engine = experiment_phase_pg
    assert qpop_pg is engine
    body = _SOURCE.read_bytes()
    assert sha256(body).hexdigest() == _SOURCE_SHA256
    with engine.begin() as connection:
        connection.exec_driver_sql(body.decode("utf-8"), execution_options={"no_parameters": True})
    yield cluster, engine


def _write_projection(
    connection: Connection, row: dict[str, SqlScalar], changes: dict[str, SqlScalar]
) -> dict[str, SqlScalar]:
    """按完整批次键更新指定测试投影，返回完整后像，数据库失败时传播异常。"""
    assignments = ", ".join(f"{name}=:new_{name}" for name in changes)
    return dict(
        connection.execute(
            text(f"UPDATE {_TABLE} SET {assignments} WHERE {_KEY} RETURNING *"),
            {**row, **{f"new_{name}": value for name, value in changes.items()}},
        )
        .mappings()
        .one()
    )


def _assert_projection_rejected(
    connection: Connection, row: dict[str, SqlScalar], changes: dict[str, SqlScalar]
) -> None:
    """在保存点核验原 C13 拒绝诊断和完整前像，失配时抛断言。"""
    with pytest.raises(DBAPIError) as error, connection.begin_nested():
        _write_projection(connection, row, changes)
    phase._assert_check(error.value, _STORAGE_ERROR)
    assert population._read_batch_projection(connection, row) == row


def _execution_close(failed: bool) -> dict[str, SqlScalar]:
    """返回固定的合成终态执行投影。"""
    return {
        "execution_state": "FAILED_CLOSED" if failed else "ALL_SLOTS_TERMINAL",
        "execution_failure_code": "FIXTURE_ABORTED" if failed else None,
        "execution_row_version": 1,
        "execution_closed_at": phase._STAMP,
    }


def _finalization(count: int) -> dict[str, SqlScalar]:
    """根据合成的 INELIGIBLE 数量生成测试收据投影，不执行 owner 或根验证。"""
    return {
        "ineligible_finalization_state": "SEALED",
        "ineligible_expected_treatment_count": 3 * count,
        "ineligible_expected_proposal_line_count": 3 * count,
        "ineligible_treatment_root_sha256": phase._named_digest("q13-synthetic-treatment-root"),
        "ineligible_proposal_line_root_sha256": phase._named_digest("q13-synthetic-proposal-root"),
        "ineligible_finalization_receipt_id": uuid4(),
        "ineligible_finalization_receipt_version": 1,
        "ineligible_finalization_receipt_sha256": phase._named_digest("q13-synthetic-finalization"),
        "ineligible_finalized_at": phase._STAMP,
        "ineligible_finalization_row_version": 1,
    }


@pytest.mark.parametrize("failed", [False, True], ids=["terminal-slots", "failed-closed"])
def test_q13_cas_groups_and_qpop_freeze(batch_storage_pg: tuple[PlatformCluster, Engine], failed: bool) -> None:
    """分别推进 O10 input、O11 execution、O11 freeze 和合成 Q12，再核验实际 Q-POP 冻结。"""
    _, engine = batch_storage_pg
    unit = phase._seed(engine, phase._CHILDREN[1])
    close = _execution_close(failed)
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, unit["tenant_id"])
        phase._insert(connection, phase._UNITS, unit)
        phase._seed_unit_eligibility(connection, unit, "ELIGIBLE")
        draft = population._read_batch_projection(connection, unit)
        assert (
            draft["input_state"],
            draft["execution_state"],
            draft["input_row_version"],
            draft["execution_row_version"],
        ) == ("MATERIALIZING", "OPEN", 0, 0)
        _assert_projection_rejected(connection, draft, close)
        _assert_projection_rejected(connection, draft, {**_COMPLETE, **close})
        _assert_projection_rejected(connection, draft, {"input_state": "MATERIALIZING"})
        _assert_projection_rejected(connection, draft, {**_COMPLETE, "input_row_version": 2})
        _assert_projection_rejected(connection, draft, {**_COMPLETE, "sealed_at": phase._STAMP})

        complete = {**draft, **_COMPLETE}
        assert _write_projection(connection, draft, _COMPLETE) == complete
        _assert_projection_rejected(connection, complete, _FREEZE)
        _assert_projection_rejected(connection, complete, {**close, "execution_row_version": 2})
        _assert_projection_rejected(connection, complete, {**close, "execution_closed_at": None})
        _assert_projection_rejected(
            connection, complete, {**close, "execution_failure_code": None if failed else "FIXTURE_WRONG"}
        )
        for name in ("unit_manifest_root_sha256", "slot_manifest_root_sha256"):
            _assert_projection_rejected(connection, complete, {**close, name: phase._named_digest(f"wrong-{name}")})
        _assert_projection_rejected(
            connection,
            complete,
            {**close, "expected_unit_count": 2, "eligible_unit_count": 2, "expected_slot_count": 6},
        )

        terminal = {**complete, **close}
        assert _write_projection(connection, complete, close) == terminal
        frozen = {**terminal, **_FREEZE}
        assert _write_projection(connection, terminal, _FREEZE) == frozen

        # 此处只写合成 Q12 版本链；owner 的 slot/checkpoint 证据由其它任务验收。
        for old_state, state, source_kind in (
            ("ELIGIBLE", "DECIDED", "ELIGIBLE_DECISION"),
            ("DECIDED", "OUTCOME_PENDING", "CHECKPOINT_COMPLETION"),
        ):
            result = connection.execute(
                text(f"""
                    UPDATE dayu_platform.quant_experiment_units
                    SET unit_state=:state, last_transition_source_kind=:source_kind,
                        transition_source_manifest_sha256=:manifest, row_version=row_version+1
                    WHERE {population._UNIT_KEY} AND unit_state=:old_state
                """),
                {
                    **unit,
                    "state": state,
                    "source_kind": source_kind,
                    "old_state": old_state,
                    "manifest": phase._named_digest(source_kind),
                },
            )
            assert result.rowcount == 1
        members = population._members(connection, unit)
        assert len(members) == 1
        root = population._root(unit, members)
        population._freeze(connection, unit, 1, root)
        connection.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_experiment_population_frozen_exact IMMEDIATE")

    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, unit["tenant_id"])
        assert population._read_batch_projection(connection, unit) == frozen
        for changes in (
            {"input_state": "INPUT_COMPLETE", "input_row_version": 3, "sealed_at": None},
            {
                "execution_state": "OPEN",
                "execution_row_version": 2,
                "execution_failure_code": None,
                "execution_closed_at": None,
            },
        ):
            _assert_projection_rejected(connection, frozen, changes)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            connection.execute(_DELETE, unit)
        phase._assert_check(error.value, _STORAGE_ERROR)
        assert population._read_batch_projection(connection, unit) == frozen
        finalize = _finalization(0)
        assert _write_projection(connection, frozen, finalize) == {**frozen, **finalize}
        parent = connection.execute(
            text(f"""
                SELECT state, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256
                FROM dayu_platform.quant_experiments WHERE {population._PARENT_KEY}
            """),
            unit,
        ).one()
        assert parent == ("FROZEN", 1, root)
        assert population._members(connection, unit) == members
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, unit["tenant_id"])
        assert population._read_batch_projection(connection, unit) == {**frozen, **finalize}
        assert population._root(unit, population._members(connection, unit)) == root


@pytest.mark.parametrize("count", [0, 1], ids=["empty-receipt", "three-lines"])
def test_q13_finalization_projection(batch_storage_pg: tuple[PlatformCluster, Engine], count: int) -> None:
    """核验独立 O26 行组、完整收据形态、次数和行级回滚，不读取处理或提案行。"""
    _, engine = batch_storage_pg
    experiment = population._empty_experiment(engine)
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        with connection.begin_nested() as temporary:
            key = phase._insert_batch(connection, experiment)
            batch = population._read_batch_projection(connection, key)
            temporary.rollback()
        draft = {
            **batch,
            "eligible_unit_count": 1 - count,
            "ineligible_unit_count": count,
            "expected_slot_count": 3 * (1 - count),
            "ineligible_expected_treatment_count": 3 * count,
            "ineligible_expected_proposal_line_count": 3 * count,
        }
        phase._insert(connection, phase._BATCHES, draft)
        complete = _write_projection(connection, draft, _COMPLETE)
        terminal = _write_projection(connection, complete, _execution_close(False))
        before = _write_projection(connection, terminal, _FREEZE)
    finalize = _finalization(count)
    sealed = {**before, **finalize}
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        for column, value in (
            ("ineligible_treatment_root_sha256", None),
            ("ineligible_proposal_line_root_sha256", None),
            ("ineligible_finalization_receipt_id", None),
            ("ineligible_finalization_receipt_sha256", None),
            ("ineligible_finalization_receipt_version", 2),
            ("ineligible_finalized_at", None),
            ("ineligible_finalization_row_version", 2),
            ("ineligible_expected_treatment_count", 3 * count + 1),
            ("ineligible_expected_proposal_line_count", 3 * count + 1),
            ("execution_row_version", 2),
            ("input_row_version", 3),
        ):
            _assert_projection_rejected(connection, before, {**finalize, column: value})
        assert _write_projection(connection, before, finalize) == sealed
        connection.rollback()
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        assert population._read_batch_projection(connection, before) == before
        assert _write_projection(connection, before, finalize) == sealed
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        _assert_projection_rejected(
            connection,
            sealed,
            {"ineligible_finalization_row_version": 2, "ineligible_finalization_receipt_id": uuid4()},
        )
        _assert_projection_rejected(
            connection, sealed, {"ineligible_finalization_state": "DRAFT", "ineligible_finalization_row_version": 2}
        )
        assert population._read_batch_projection(connection, sealed) == sealed


def test_q13_original_catalog_and_runtime_acl(batch_storage_pg: tuple[PlatformCluster, Engine]) -> None:
    """核验精确原守卫、触发器及应用与审计角色的实际写入和执行权限。"""
    cluster, engine = batch_storage_pg
    experiment = population._empty_experiment(engine)
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        batch = phase._insert_batch(connection, experiment)
        catalog = connection.execute(
            text("""
                SELECT t.tgtype::integer, t.tgenabled::text, t.tgdeferrable, t.tginitdeferred, t.tgconstraint,
                       p.proname::text, p.proowner = CAST(:owner AS regrole), p.prosecdef,
                       p.provolatile::text, p.proparallel::text, p.proisstrict, p.pronargs,
                       p.prorettype = 'pg_catalog.trigger'::regtype,
                       p.proconfig, pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
                       ARRAY(SELECT acl.grantee FROM pg_catalog.aclexplode(p.proacl) AS acl
                             WHERE acl.grantee <> p.proowner)
                FROM pg_catalog.pg_trigger AS t
                JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
                WHERE t.tgrelid = CAST(:table AS regclass) AND NOT t.tgisinternal AND t.tgname='tr_q013_storage_v1'
            """),
            {"owner": phase._OWNER, "table": _TABLE},
        ).one()
        assert catalog == (
            27,
            "O",
            False,
            False,
            0,
            "guard_q013_storage_v1",
            True,
            True,
            "v",
            "u",
            False,
            0,
            True,
            ["search_path=pg_catalog, dayu_platform", "row_security=on"],
            _BODY_SHA256,
            [],
        )
        before = population._read_batch_projection(connection, batch)
    for member in (phase._APP, phase._AUDIT):
        login = create_temporary_login(cluster, "postgres", member_of=member)
        runtime = create_engine(login.dsn, hide_parameters=True)
        try:
            with runtime.begin() as connection:
                assert connection.exec_driver_sql("SELECT session_user").scalar_one() == login.role
                if member == phase._AUDIT:
                    connection.exec_driver_sql(f"SET LOCAL ROLE {phase._AUDIT}")
                phase.snapshots._set_tenant(connection, batch["tenant_id"])
                assert population._read_batch_projection(connection, batch) == before
                for statement in (
                    text(f"UPDATE {_TABLE} SET input_row_version=1 WHERE {_KEY}"),
                    _DELETE,
                    text("SELECT dayu_platform.guard_q013_storage_v1()"),
                ):
                    with pytest.raises(DBAPIError) as error, connection.begin_nested():
                        connection.execute(statement, batch)
                    assert isinstance(error.value.orig, InsufficientPrivilege)
                with pytest.raises(DBAPIError) as error, connection.begin_nested():
                    phase._insert(connection, phase._BATCHES, {**before, "decision_batch_id": uuid4()})
                assert isinstance(error.value.orig, InsufficientPrivilege)
        finally:
            runtime.dispose()
            drop_temporary_login(cluster, login)
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, batch["tenant_id"])
        assert population._read_batch_projection(connection, batch) == before
