"""在独占 PG16 联合核验原 C10/C12、C13 和 Q-POP。

测试 SQL 写入合成资格、收据和结果投影，只覆盖行内 CAS、真实锁和冻结群体。
O09/O10 的业务入口、源清单、checkpoint 和 common outcome 仍需独立验收。
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_decision_batch_storage_guard as batches
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_decision_batch_storage_guard import batch_storage_pg as batch_storage_pg
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_b0_experiment_population_guards import qpop_pg as qpop_pg
from tests.integration.investment.test_b0_f0_predecessor_lineage import _await_f0_lock_wait
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_FIXTURE = Path(__file__).with_name("fixtures") / "q10_q12_storage"
_SOURCES = (
    ("q010_storage.sql", "aa50acb9d1c36fa78dc4b6e355fe2f64c639ab8e0704abf54fba9e6e6e1a0c21"),
    ("q012_storage.sql", "48a4add0ad87b9f12f11360818db804ff13493cc674a187d08f1cedf8a78d8e7"),
)
_EXPERIMENT = ("dayu_platform.quant_experiments", population._PARENT_KEY, "state")
_UNIT = ("dayu_platform.quant_experiment_units", population._UNIT_KEY, "unit_state")
_STORAGE_ERROR = phase.snapshots._STORAGE_ERROR
_QPOP_ERROR = phase._EXPERIMENT_ERROR
_SQL_ROOT = text(
    "SELECT dayu_platform.experiment_frozen_unit_population_root_v1(:tenant_id, :experiment_id, :experiment_version)"
)


@pytest.fixture(scope="module")
def experiment_cas_pg(batch_storage_pg: tuple[PlatformCluster, Engine]) -> Engine:
    """在 C13 和 Q-POP 夹具安装冻结的两个 C 守卫，哈希失配或 SQL 拒绝时失败。"""
    _, engine = batch_storage_pg
    with engine.begin() as connection:
        for file, expected in _SOURCES:
            source = (_FIXTURE / file).read_bytes()
            assert sha256(source).hexdigest() == expected
            connection.exec_driver_sql(source.decode("utf-8"), execution_options={"no_parameters": True})
    return engine


def _read(connection: Connection, relation: tuple[str, str, str], key: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """按测试固定关系与完整键读取整行，行不唯一时抛异常。"""
    table, where, _ = relation
    return dict(connection.execute(text(f"SELECT * FROM {table} WHERE {where}"), key).mappings().one())


def _cas(
    connection: Connection,
    relation: tuple[str, str, str],
    before: dict[str, SqlScalar],
    changes: dict[str, SqlScalar],
) -> dict[str, SqlScalar] | None:
    """以固定键、旧状态和版本更新合成行。CAS 失配返回空，守卫拒绝时传播数据库异常。"""
    table, where, state_column = relation
    assignments = ", ".join(f"{column}=:new_{column}" for column in changes)
    result = (
        connection.execute(
            text(f"""
            UPDATE {table} SET {assignments}
            WHERE {where} AND {state_column}=:{state_column} AND row_version=:row_version
            RETURNING *
        """),
            {**before, **{f"new_{column}": value for column, value in changes.items()}},
        )
        .mappings()
        .one_or_none()
    )
    return None if result is None else dict(result)


def _rejected(
    connection: Connection,
    relation: tuple[str, str, str],
    before: dict[str, SqlScalar],
    changes: dict[str, SqlScalar],
    *,
    error_message: str = _STORAGE_ERROR,
) -> None:
    """核验固定错误诊断和保存点后的整行前像，失配时抛断言。"""
    with pytest.raises(DBAPIError) as error, connection.begin_nested():
        _cas(connection, relation, before, changes)
    phase._assert_check(error.value, error_message)
    assert _read(connection, relation, before) == before


def _materialize(engine: Engine, eligible: bool) -> tuple[dict[str, SqlScalar], dict[str, SqlScalar]]:
    """以合法 Q10 版本推进合成实验并插入未裁决 Q12，返回完整两行。"""
    snapshots = phase.snapshots
    valuation_table = snapshots._TABLES[-1]
    valuation = snapshots._seed(engine, valuation_table)
    tenant = valuation["tenant_id"]
    with engine.begin() as connection:
        snapshots._set_tenant(connection, tenant)
        snapshots._seal(connection, valuation_table, valuation)
        policy = phase._insert_policy(connection, tenant)
        experiment = phase._insert_experiment(connection, tenant, policy)
        draft = _read(connection, _EXPERIMENT, experiment)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            connection.execute(text(f"DELETE FROM {_EXPERIMENT[0]} WHERE {_EXPERIMENT[1]}"), draft)
        phase._assert_check(error.value, _STORAGE_ERROR)
        phase._insert(connection, phase._ARMS, phase._arm(experiment))
        admitted = {"state": "ADMITTED", "row_version": 1}
        _rejected(connection, _EXPERIMENT, draft, {"state": "RUNNING", "row_version": 1})
        _rejected(connection, _EXPERIMENT, draft, {**admitted, "row_version": 2})
        _rejected(connection, _EXPERIMENT, draft, {**admitted, "minimum_window_seconds": 61})
        _rejected(
            connection,
            _EXPERIMENT,
            draft,
            {
                **admitted,
                "frozen_materialized_unit_count": 0,
                "frozen_materialized_unit_manifest_root_sha256": "0" * 64,
            },
        )
        assert _cas(connection, _EXPERIMENT, draft, admitted) == {**draft, **admitted}
        running = {**draft, **admitted, "state": "RUNNING", "row_version": 2}
        assert _cas(connection, _EXPERIMENT, {**draft, **admitted}, {"state": "RUNNING", "row_version": 2}) == running
        assert _cas(connection, _EXPERIMENT, draft, admitted) is None

        with connection.begin_nested() as temporary:
            batch_key = phase._insert_batch(connection, experiment)
            batch = population._read_batch_projection(connection, batch_key)
            temporary.rollback()
        phase._insert(
            connection,
            phase._BATCHES,
            {
                **batch,
                "eligible_unit_count": int(eligible),
                "ineligible_unit_count": int(not eligible),
                "expected_slot_count": 3 if eligible else 0,
                "ineligible_expected_treatment_count": 0 if eligible else 3,
                "ineligible_expected_proposal_line_count": 0 if eligible else 3,
            },
        )
        evidence = phase._insert_evidence(connection, tenant)
        company, security = uuid4(), uuid4()
        connection.execute(
            text("INSERT INTO dayu_platform.companies (id, legal_name) VALUES (:id, 'CAS synthetic fixture')"),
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
        unit = {
            **batch_key,
            **snapshots._ids("unit"),
            **snapshot_keys,
            **evidence,
            **policy,
            "candidate_id": uuid4(),
            "security_id": security,
            "unit_ordinal": 0,
            "horizon_id": "fixture-horizon",
            "unit_state": "MATERIALIZED",
            "last_transition_source_kind": "INITIAL_MATERIALIZATION",
            "transition_source_manifest_sha256": phase._named_digest("cas-materialization"),
            "row_version": 0,
            "created_at": phase._STAMP,
        }
        phase._insert(connection, phase._UNITS, unit)
        return running, _read(connection, _UNIT, unit)


def _unit_step(state: str, source: str, version: int) -> dict[str, SqlScalar]:
    """返回合成单元推进的版本、source 和评价时间投影。"""
    return {
        "unit_state": state,
        "last_transition_source_kind": source,
        "transition_source_manifest_sha256": phase._named_digest(f"cas-{source}"),
        "row_version": version,
        "evaluated_at": phase._STAMP if state == "EVALUATED" else None,
    }


def _resolve_and_ready(engine: Engine, materialized: dict[str, SqlScalar], eligible: bool) -> dict[str, SqlScalar]:
    """验证首次资格与随后两次推进，并保留原资格字段。业务所需源行在本夹具只以合成投影表示。"""
    label = "ELIGIBLE" if eligible else "INELIGIBLE"
    resolution = {
        **_unit_step(label, "ELIGIBILITY_RESOLUTION", 1),
        "eligibility_result": label,
        "ineligible_reason": None if eligible else "MARK_QUOTE_MISSING",
        "eligibility_policy_version": 1,
        "eligibility_policy_sha256": phase._named_digest("cas-eligibility-policy"),
        "eligibility_input_sha256": phase._named_digest("cas-eligibility-input"),
        "eligibility_receipt_id": uuid4(),
        "eligibility_receipt_version": 1,
        "eligibility_receipt_sha256": phase._named_digest("cas-eligibility-receipt"),
    }
    decided = _unit_step("DECIDED", f"{label}_DECISION", 2)
    pending = _unit_step("OUTCOME_PENDING", "CHECKPOINT_COMPLETION", 3)
    opposite = "INELIGIBLE" if eligible else "ELIGIBLE"
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, materialized["tenant_id"])
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            connection.execute(text(f"DELETE FROM {_UNIT[0]} WHERE {_UNIT[1]}"), materialized)
        phase._assert_check(error.value, _STORAGE_ERROR)
        for column, value in (
            ("eligibility_receipt_sha256", None),
            ("eligibility_policy_version", 0),
            ("eligibility_receipt_version", 2),
            ("ineligible_reason", "MARK_QUOTE_MISSING" if eligible else None),
            ("row_version", 2),
            ("last_transition_source_kind", "INITIAL_MATERIALIZATION"),
            ("horizon_id", "wrong-horizon"),
        ):
            _rejected(
                connection,
                _UNIT,
                materialized,
                {**resolution, column: value},
                error_message=_QPOP_ERROR if column == "horizon_id" else _STORAGE_ERROR,
            )
        assert _cas(connection, _UNIT, materialized, resolution) == {**materialized, **resolution}
        connection.rollback()
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, materialized["tenant_id"])
        assert _read(connection, _UNIT, materialized) == materialized
        resolved = {**materialized, **resolution}
        assert _cas(connection, _UNIT, materialized, resolution) == resolved
        assert _cas(connection, _UNIT, materialized, resolution) is None

        batch = population._read_batch_projection(connection, materialized)
        complete = batches._write_projection(connection, batch, batches._COMPLETE)
        terminal = batches._write_projection(connection, complete, batches._execution_close(False))
        frozen = batches._write_projection(connection, terminal, batches._FREEZE)
        if not eligible:
            batches._write_projection(connection, frozen, batches._finalization(1))

        _rejected(connection, _UNIT, resolved, {**pending, "row_version": 2})
        _rejected(connection, _UNIT, resolved, {**decided, "last_transition_source_kind": f"{opposite}_DECISION"})
        _rejected(connection, _UNIT, resolved, {**decided, "eligibility_receipt_id": uuid4()})
        _rejected(connection, _UNIT, resolved, {**decided, "eligibility_policy_sha256": "0" * 64})
        assert _cas(connection, _UNIT, resolved, decided) == {**resolved, **decided}
        decided_row = {**resolved, **decided}
        _rejected(connection, _UNIT, decided_row, {**pending, "evaluated_at": phase._STAMP})
        _rejected(connection, _UNIT, decided_row, {**pending, "transition_source_manifest_sha256": None})
        pending_row = {**decided_row, **pending}
        assert _cas(connection, _UNIT, decided_row, pending) == pending_row
        return pending_row


def _freeze_writer(engine: Engine, experiment: dict[str, SqlScalar], root: str, queue: Queue[int]) -> None:
    """提交锁定 Q10 的冻结 CAS，超时或守卫拒绝时传播异常。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        population._lock_population_experiment(connection, experiment)
        pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert type(pid) is int
        queue.put(pid)
        population._freeze(connection, experiment, 1, root)


@pytest.mark.parametrize("eligible", [True, False], ids=["eligible", "ineligible"])
def test_q10_q12_cas_sequence_and_frozen_root(experiment_cas_pg: Engine, eligible: bool) -> None:
    """实际推进两种资格版本链，冻结时验证 Q13 行锁，评价后逐字段核验根与资格。"""
    engine = experiment_cas_pg
    running, materialized = _materialize(engine, eligible)
    pending = _resolve_and_ready(engine, materialized, eligible)
    root = population._root(running, [pending])
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, running["tenant_id"])
        assert connection.execute(_SQL_ROOT, running).scalar_one() == root
        wrong_root = {
            "state": "FROZEN",
            "row_version": 3,
            "sealed_at": phase._STAMP,
            "frozen_materialized_unit_count": 1,
            "frozen_materialized_unit_manifest_root_sha256": "0" * 64,
        }
        _rejected(connection, _EXPERIMENT, running, wrong_root, error_message=_QPOP_ERROR)
    queue: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as executor:
        with engine.begin() as blocker, engine.connect() as observer:
            phase.snapshots._set_tenant(blocker, running["tenant_id"])
            assert (
                blocker.execute(
                    text(f"SELECT input_state FROM {batches._TABLE} WHERE {batches._KEY} FOR UPDATE"), materialized
                ).scalar_one()
                == "FROZEN"
            )
            blocker_pid = blocker.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert type(blocker_pid) is int
            contender = executor.submit(_freeze_writer, engine, running, root, queue)
            _await_f0_lock_wait(observer, queue.get(timeout=phase._WAIT_SECONDS), blocker_pid)
            blocker.rollback()
        contender.result(timeout=phase._WAIT_SECONDS)
    frozen = {
        **running,
        "state": "FROZEN",
        "row_version": 3,
        "sealed_at": phase._STAMP,
        "frozen_materialized_unit_count": 1,
        "frozen_materialized_unit_manifest_root_sha256": root,
    }
    evaluated_unit = _unit_step("EVALUATED", "OUTCOME_COMPLETION", 4)
    evaluated_experiment = {"state": "EVALUATED", "row_version": 4}
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, running["tenant_id"])
        assert _read(connection, _EXPERIMENT, frozen) == frozen
        assert _read(connection, _UNIT, pending) == pending
        assert connection.execute(_SQL_ROOT, running).scalar_one() == root
        _rejected(connection, _EXPERIMENT, frozen, {"state": "RUNNING", "row_version": 4})
        _rejected(
            connection,
            _EXPERIMENT,
            frozen,
            {**evaluated_experiment, "frozen_materialized_unit_count": 2},
            error_message=_QPOP_ERROR,
        )
        _rejected(connection, _UNIT, pending, {**evaluated_unit, "evaluated_at": None})
        _rejected(
            connection, _UNIT, pending, {**evaluated_unit, "eligibility_receipt_id": uuid4()}, error_message=_QPOP_ERROR
        )
        assert _cas(connection, _UNIT, pending, evaluated_unit) == {**pending, **evaluated_unit}
        assert _cas(connection, _EXPERIMENT, frozen, evaluated_experiment) == {**frozen, **evaluated_experiment}
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, running["tenant_id"])
        assert _read(connection, _EXPERIMENT, frozen) == {**frozen, **evaluated_experiment}
        assert population._members(connection, running) == [{**pending, **evaluated_unit}]
        assert population._root(running, population._members(connection, running)) == root
        assert connection.execute(_SQL_ROOT, running).scalar_one() == root


def test_q10_q12_exact_catalog(experiment_cas_pg: Engine) -> None:
    """核验冻结 prosrc、原触发器属性、属主和私有 ACL，失配时抛断言。"""
    with experiment_cas_pg.connect() as connection:
        for relation, ordinal, digest in (
            (_EXPERIMENT, "010", "fab0ebf64c7205212f9f639081359f03a2ad7b7076eb880193e07054ec94b34d"),
            (_UNIT, "012", "921cd44c7069ed2f640f45bd752eb849ea67b687b12c4a8148bc63df5150eed8"),
        ):
            observed = connection.execute(
                text("""
                    SELECT t.tgtype::integer, t.tgenabled::text, t.tgconstraint, t.tgdeferrable, t.tginitdeferred,
                           p.proname::text, p.proowner = CAST(:owner AS regrole), p.prosecdef, p.proconfig,
                           p.provolatile::text, p.proparallel::text, p.proisstrict, p.pronargs,
                           pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
                           ARRAY(
                               SELECT acl.grantee FROM pg_catalog.aclexplode(
                                   COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))
                               ) AS acl WHERE acl.grantee <> p.proowner
                           )
                    FROM pg_catalog.pg_trigger AS t JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
                    WHERE t.tgrelid = CAST(:table AS regclass) AND NOT t.tgisinternal AND t.tgname = :trigger
                """),
                {"owner": phase._OWNER, "table": relation[0], "trigger": f"tr_q{ordinal}_storage_v1"},
            ).one()
            assert observed == (
                27,
                "O",
                0,
                False,
                False,
                f"guard_q{ordinal}_storage_v1",
                True,
                True,
                ["search_path=pg_catalog, dayu_platform", "row_security=on"],
                "v",
                "u",
                False,
                0,
                digest,
                [],
            )
