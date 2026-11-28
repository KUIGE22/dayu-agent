"""在原 0008 独占 PG16 验证封存的 Q-POP 函数与触发器。

测试 bootstrap 写入合成资格、批次终态与结果待定状态。C10/C12/C13 完整转换守卫、
Q13 批次清单、O09/O10 原业务入口及真实迁移仍需单独验收。
"""

from base64 import b64encode
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from json import dumps
from pathlib import Path
from queue import Queue
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_b0_f0_predecessor_lineage import _await_f0_lock_wait
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_FIXTURE = Path(__file__).with_name("fixtures") / "qpop"
_FILES = (
    ("functions.sql", "d66d8080211806c321a34e3203759770b9eb7ccbfa24c8e841924b4a7292eeb7"),
    ("install.sql", "bff7c9af16d79739b70906c1f8587e23a08a3ac16664b3ff30cd590ab9b42108"),
)
_PARENT_KEY = "tenant_id=:tenant_id AND experiment_id=:experiment_id AND experiment_version=:experiment_version"
_BATCH_KEY = " AND ".join(f"{name}=:{name}" for name in phase._BATCH_KEY)
_UNIT_KEY = " AND ".join(f"{name}=:{name}" for name in phase._UNIT_KEY)
_EXPERIMENT_FIELDS = (
    ("tenant_id", "UUID"),
    ("experiment_id", "UUID"),
    ("experiment_version", "I64"),
    ("experiment_config_sha256", "TEXT_UTF8"),
)
_MEMBER_FIELDS = (
    *_EXPERIMENT_FIELDS,
    ("decision_batch_id", "UUID"),
    ("decision_batch_version", "I64"),
    ("decision_batch_sha256", "TEXT_UTF8"),
    ("unit_id", "UUID"),
    ("unit_version", "I64"),
    ("unit_sha256", "TEXT_UTF8"),
    ("candidate_id", "UUID"),
    ("security_id", "UUID"),
    ("input_snapshot_id", "UUID"),
    ("input_snapshot_version", "I64"),
    ("input_snapshot_sha256", "TEXT_UTF8"),
    ("valuation_snapshot_id", "UUID"),
    ("valuation_snapshot_version", "I64"),
    ("valuation_snapshot_sha256", "TEXT_UTF8"),
    ("market_event_snapshot_id", "UUID"),
    ("market_event_snapshot_version", "I64"),
    ("market_event_snapshot_sha256", "TEXT_UTF8"),
    ("evidence_bundle_id", "UUID"),
    ("evidence_bundle_version", "I64"),
    ("evidence_bundle_sha256", "TEXT_UTF8"),
    ("policy_snapshot_id", "UUID"),
    ("policy_snapshot_version", "I64"),
    ("policy_snapshot_sha256", "TEXT_UTF8"),
    ("unit_ordinal", "I32"),
    ("horizon_id", "TEXT_UTF8"),
    ("eligibility_result", "TEXT_UTF8"),
    ("ineligible_reason", "TEXT_UTF8"),
    ("eligibility_policy_version", "I64"),
    ("eligibility_policy_sha256", "TEXT_UTF8"),
    ("eligibility_input_sha256", "TEXT_UTF8"),
    ("eligibility_receipt_id", "UUID"),
    ("eligibility_receipt_version", "I64"),
    ("eligibility_receipt_sha256", "TEXT_UTF8"),
)
_MEMBER_PK = (
    "tenant_id",
    "experiment_id",
    "experiment_version",
    "decision_batch_id",
    "decision_batch_version",
    "unit_id",
    "unit_version",
)
_DOMAIN = b"DAYU_EXPERIMENT_FROZEN_UNIT_POPULATION_V1\x00"
_FUNCTIONS = {
    "experiment_frozen_unit_population_root_v1": "47081c0de8fdbfeff43c85bf62d44d51e7775464a5e69654e1d454e33daa7b0a",
    "guard_q012_experiment_population_v1": "f1279b12760019f3e0229631d4b83db62a516dc639df0fa249b3150e6a8f54d1",
    "guard_q013_experiment_population_v1": "e1f36d26bb3321c29229e0bb3edfb55bf3dd7e929401fdf9769fe8a17e43d2d9",
    "guard_q010_population_freeze_v1": "843bc089b7ccec23906aa4035d85b15760135c286017d8e30b0013590a88e9b3",
    "guard_experiment_population_frozen_exact_v1": "3d964c2f03f48fa8de887ab1f7bb96045e2a4b3f80aaefaa2b6363df5abcf69c",
}


@pytest.fixture(scope="module")
def qpop_pg(experiment_phase_pg: tuple[phase.PlatformCluster, Engine]) -> Iterator[Engine]:
    """在专属相位集群安装逐字节核对的五个函数与六个触发器，失败时回滚。"""
    _, engine = experiment_phase_pg
    with engine.begin() as connection:
        for name, expected in _FILES:
            source = (_FIXTURE / name).read_bytes()
            assert sha256(source).hexdigest() == expected
            connection.exec_driver_sql(source.decode("utf-8"), execution_options={"no_parameters": True})
    yield engine


def _typed(kind: str, value: SqlScalar) -> dict[str, str | int]:
    """参数为字段标签与实际类型值。构造独立规范投影，类型失配时抛断言。"""
    if value is None:
        return {"kind": "NULL"}
    if kind == "TEXT_UTF8":
        assert type(value) is str
        return {"kind": kind, "utf8_base64": b64encode(value.encode("utf-8")).decode("ascii")}
    if kind == "UUID":
        assert isinstance(value, UUID)
        return {"kind": kind, "value": str(value)}
    assert kind in {"I32", "I64"} and type(value) is int
    return {"kind": kind, "value": value}


def _projection(
    fields: tuple[tuple[str, str], ...], row: dict[str, SqlScalar]
) -> list[dict[str, str | dict[str, str | int]]]:
    """参数为有序字段及实际行。返回独立编码前像，缺字段或类型不符时抛异常。"""
    return [{"column_name": name, "value": _typed(kind, row[name])} for name, kind in fields]


def _root(experiment: dict[str, SqlScalar], members: list[dict[str, SqlScalar]]) -> str:
    """参数为实验键及任意顺序的成员。独立按原主键排序并计算规范根，失配时抛异常。"""
    assert len(_MEMBER_FIELDS) == 37
    ordered = sorted(
        members,
        key=lambda row: tuple(str(row[name]) if not isinstance(row[name], int) else row[name] for name in _MEMBER_PK),
    )
    body = {
        "experiment_fields": _projection(_EXPERIMENT_FIELDS, experiment),
        "member_count": len(ordered),
        "members": [{"fields": _projection(_MEMBER_FIELDS, member), "table_ordinal": 12} for member in ordered],
    }
    return sha256(
        _DOMAIN + dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _members(connection: Connection, experiment: dict[str, SqlScalar]) -> list[dict[str, SqlScalar]]:
    """参数为连接与实验键。读取实际完整成员，数据库失败时传播异常。"""
    rows = connection.execute(
        text(f"SELECT * FROM dayu_platform.quant_experiment_units WHERE {_PARENT_KEY}"), experiment
    ).mappings()
    return [dict(row) for row in rows]


def _empty_experiment(engine: Engine, *, published_vector: bool = False) -> dict[str, SqlScalar]:
    """参数为独占引擎及固定向量开关。提交 RUNNING 空实验，数据库失败时传播异常。"""
    tenant = UUID("10000000-0000-0000-0000-000000000001") if published_vector else uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:id, :slug, 'QPOP synthetic fixture', 'active')
        """),
            {"id": tenant, "slug": f"qpop-{tenant.hex}"},
        )
        phase.snapshots._set_tenant(connection, tenant)
        policy = phase._insert_policy(connection, tenant)
        if not published_vector:
            experiment = phase._insert_experiment(connection, tenant, policy)
        else:
            experiment = {
                "tenant_id": tenant,
                "experiment_id": UUID("20000000-0000-0000-0000-000000000002"),
                "experiment_version": 7,
                "experiment_config_sha256": "a" * 64,
            }
            # 在保存点内复用前像装配，回滚临时行后才录入固定向量身份。
            with connection.begin_nested() as preimage:
                temporary = phase._insert_experiment(connection, tenant, policy)
                parent = (
                    connection.execute(
                        text(f"SELECT * FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY}"),
                        temporary,
                    )
                    .mappings()
                    .one()
                )
                fields: dict[str, SqlScalar] = {**dict(parent), **experiment}
                preimage.rollback()
            phase._insert(connection, phase._EXPERIMENTS, fields)
        phase._set_experiment_phase(connection, tenant, "RUNNING")
    return experiment


def _ready_unit(connection: Connection, row: dict[str, SqlScalar], eligibility: str) -> None:
    """参数为合成单元及资格。写入待结果状态以验证物理冻结，数据库失败时传播异常。"""
    phase._seed_unit_eligibility(connection, row, eligibility)
    result = connection.execute(
        text(f"""
        UPDATE dayu_platform.quant_experiment_units
        SET unit_state='OUTCOME_PENDING', last_transition_source_kind='CHECKPOINT_COMPLETION', row_version=2
        WHERE {_UNIT_KEY}
    """),
        row,
    )
    assert result.rowcount == 1


def _finish_batch(connection: Connection, row: dict[str, SqlScalar]) -> None:
    """参数为连接和合成批次键。将批次设为终态，数据库失败时传播异常。"""
    result = connection.execute(
        text(f"""
        UPDATE dayu_platform.quant_decision_batches
        SET input_state='FROZEN', sealed_at=:stamp, input_row_version=2, execution_state='ALL_SLOTS_TERMINAL',
            execution_closed_at=:stamp, execution_row_version=1
        WHERE {_BATCH_KEY}
    """),
        {**row, "stamp": phase._STAMP},
    )
    assert result.rowcount == 1


def _insert_ready_members(engine: Engine) -> dict[str, SqlScalar]:
    """参数为独占引擎。提交两个不同资格的合成单元及终态批次，数据库失败时传播异常。"""
    first = phase._seed(engine, phase._CHILDREN[1])
    # 单元序号与主键顺序相反，确保按序号计算的根必定不同。
    first["unit_id"] = UUID("20000000-0000-0000-0000-000000000002")
    second = {
        **first,
        "unit_id": UUID("10000000-0000-0000-0000-000000000001"),
        "candidate_id": uuid4(),
        "unit_ordinal": 1,
    }
    security = uuid4()
    second["security_id"] = security
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, first["tenant_id"])
        connection.execute(
            text("""
            INSERT INTO dayu_platform.securities (id, company_id, ticker, exchange_mic, security_type, currency)
            SELECT :id, company_id, :ticker, 'XNYS', 'equity', 'USD' FROM dayu_platform.securities WHERE id=:original
        """),
            {"id": security, "ticker": f"FIXTURE-{security.hex}", "original": first["security_id"]},
        )
        for row in sorted((first, second), key=lambda member: str(member["unit_id"]), reverse=True):
            phase._insert(connection, phase._UNITS, row)
        _ready_unit(connection, first, "ELIGIBLE")
        _ready_unit(connection, second, "INELIGIBLE")
        _finish_batch(connection, first)
    return first


def _freeze(connection: Connection, experiment: dict[str, SqlScalar], count: int, digest: str) -> None:
    """参数为连接、实验键和独立根。执行普通 RUNNING→FROZEN 更新，数据库失败时传播异常。"""
    result = connection.execute(
        text(f"""
        UPDATE dayu_platform.quant_experiments
        SET state='FROZEN', row_version=row_version+1, sealed_at=:stamp,
            frozen_materialized_unit_count=:count, frozen_materialized_unit_manifest_root_sha256=:digest
        WHERE {_PARENT_KEY} AND state='RUNNING'
    """),
        {**experiment, "stamp": phase._STAMP, "count": count, "digest": digest},
    )
    assert result.rowcount == 1


@pytest.mark.parametrize("populated", [False, True], ids=["empty", "eligible-and-ineligible"])
def test_qpop_accepts_independent_root_and_exact_freeze(qpop_pg: Engine, populated: bool) -> None:
    """参数为独占引擎和群体模式。核验独立根、两个错误参数和真实冻结，失配时抛断言。"""
    experiment = _insert_ready_members(qpop_pg) if populated else _empty_experiment(qpop_pg, published_vector=True)
    with qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        members = _members(connection, experiment)
        assert len(members) == (2 if populated else 0)
        if populated:
            assert {row["eligibility_result"] for row in members} == {"ELIGIBLE", "INELIGIBLE"}
        digest = _root(experiment, members)
        if not populated:
            # 封存 canonical-byte-vectors.json c23efbb5… 的 empty 向量。
            assert digest == "fd8bbdf9547ef0a1a488f7bb73851fb4df97049c1ca5fcc454b7e3bb205f5b92"
        assert digest == _root(experiment, list(reversed(members)))
        for count, root in ((len(members) + 1, digest), (len(members), phase._named_digest("wrong-root"))):
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                _freeze(connection, experiment, count, root)
            phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
        _freeze(connection, experiment, len(members), digest)
        connection.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_experiment_population_frozen_exact IMMEDIATE")
    with qpop_pg.connect() as connection:
        assert (
            connection.execute(
                text(f"""
            SELECT state, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256
            FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY}
        """),
                experiment,
            ).one()
            == ("FROZEN", len(members), digest)
        )
        assert _root(experiment, _members(connection, experiment)) == digest


@pytest.mark.parametrize("unready", ["batch", "unit"])
def test_qpop_rejects_unready_batch_or_member(qpop_pg: Engine, unready: str) -> None:
    """参数为独占引擎与未就绪类别。验证给出正确根也不能冻结未就绪行。"""
    member = phase._seed(qpop_pg, phase._CHILDREN[1])
    with qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, member["tenant_id"])
        phase._insert(connection, phase._UNITS, member)
        if unready == "batch":
            _ready_unit(connection, member, "ELIGIBLE")
        else:
            _finish_batch(connection, member)
        members = _members(connection, member)
        assert len(members) == 1
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _freeze(connection, member, 1, _root(member, members))
        phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
    with qpop_pg.connect() as connection:
        assert (
            connection.execute(
                text(f"SELECT state FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY}"), member
            ).scalar_one()
            == "RUNNING"
        )


def test_qpop_frozen_membership_and_eligibility_stay_fixed(qpop_pg: Engine) -> None:
    """参数为独占引擎。验证冻结后的新增、删除及资格改变拒绝，原评价投影仍可推进。"""
    experiment = _insert_ready_members(qpop_pg)
    with qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        members = _members(connection, experiment)
        digest = _root(experiment, members)
        _freeze(connection, experiment, 2, digest)
    with qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            phase._insert_batch(connection, {name: experiment[name] for name in phase._EXPERIMENT_KEY})
        phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            phase._insert(connection, phase._UNITS, {**members[0], **phase.snapshots._ids("unit")})
        phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
        for query in (
            f"DELETE FROM dayu_platform.quant_experiment_units WHERE {_UNIT_KEY}",
            f"UPDATE dayu_platform.quant_experiment_units SET eligibility_receipt_sha256=:wrong WHERE {_UNIT_KEY}",
        ):
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                connection.execute(text(query), {**members[0], "wrong": phase._named_digest("wrong-receipt")})
            phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
        result = connection.execute(
            text(f"""
            UPDATE dayu_platform.quant_experiment_units
            SET unit_state='EVALUATED', evaluated_at=:stamp, last_transition_source_kind='OUTCOME_COMPLETION',
                row_version=row_version+1
            WHERE {_UNIT_KEY}
        """),
            {**members[0], "stamp": phase._STAMP},
        )
        assert result.rowcount == 1
    with qpop_pg.connect() as connection:
        actual = _members(connection, experiment)
        assert {row["unit_state"] for row in actual} == {"OUTCOME_PENDING", "EVALUATED"}
        assert _root(experiment, actual) == digest


def test_qpop_deferred_trigger_rechecks_final_batch_state(qpop_pg: Engine) -> None:
    """参数为独占引擎。已提交冻结后，迟发批次漂移必须回滚且保留前态。"""
    experiment = _insert_ready_members(qpop_pg)
    with qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        members = _members(connection, experiment)
        digest = _root(experiment, members)
        _freeze(connection, experiment, 2, digest)
    update_completed = False
    with pytest.raises(DBAPIError) as error, qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        changed = connection.execute(
            text(f"""
                UPDATE dayu_platform.quant_decision_batches
                SET execution_state='OPEN', execution_closed_at=NULL WHERE {_BATCH_KEY}
                RETURNING input_state, execution_state
            """),
            experiment,
        ).one()
        assert changed == ("FROZEN", "OPEN")
        update_completed = True
    assert update_completed
    phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
    with qpop_pg.connect() as connection:
        assert (
            connection.execute(
                text(f"""
            SELECT state, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256
            FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY}
        """),
                experiment,
            ).one()
            == ("FROZEN", 2, digest)
        )
        assert (
            connection.execute(
                text(f"""
            SELECT input_state, execution_state FROM dayu_platform.quant_decision_batches WHERE {_BATCH_KEY}
        """),
                experiment,
            ).one()
            == ("FROZEN", "ALL_SLOTS_TERMINAL")
        )


def _waiting_writer(
    engine: Engine,
    experiment: dict[str, SqlScalar],
    pid_queue: Queue[int],
    *,
    insert_batch: bool,
) -> None:
    """参数为引擎、实验键、PID 队列和操作。提交竞争事务或传播数据库拒绝。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        phase.snapshots._set_tenant(connection, experiment["tenant_id"])
        pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert type(pid) is int
        pid_queue.put(pid)
        if insert_batch:
            phase._insert_batch(connection, experiment)
        else:
            _freeze(connection, experiment, 0, _root(experiment, []))


@pytest.mark.parametrize("freeze_first", [True, False], ids=["freeze-first", "batch-first"])
@pytest.mark.parametrize("commit_first", [True, False], ids=["commit-first", "rollback-first"])
def test_qpop_freeze_and_batch_insert_use_actual_experiment_lock(
    qpop_pg: Engine,
    freeze_first: bool,
    commit_first: bool,
) -> None:
    """参数为独占引擎、持锁顺序和提交选择。核验实际阻塞及最终持久状态。"""
    experiment = _empty_experiment(qpop_pg)
    pid_queue: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with qpop_pg.begin() as first, qpop_pg.connect() as observer:
            phase.snapshots._set_tenant(first, experiment["tenant_id"])
            if freeze_first:
                _freeze(first, experiment, 0, _root(experiment, []))
            else:
                phase._insert_batch(first, experiment)
            first_pid = first.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert type(first_pid) is int
            contender = pool.submit(_waiting_writer, qpop_pg, experiment, pid_queue, insert_batch=freeze_first)
            _await_f0_lock_wait(observer, pid_queue.get(timeout=phase._WAIT_SECONDS), first_pid)
            if not commit_first:
                first.rollback()
        if commit_first:
            with pytest.raises(DBAPIError) as error:
                contender.result(timeout=phase._WAIT_SECONDS)
            phase._assert_check(error.value, phase._EXPERIMENT_ERROR)
        else:
            contender.result(timeout=phase._WAIT_SECONDS)
    frozen = freeze_first == commit_first
    with qpop_pg.connect() as connection:
        assert (
            connection.execute(
                text(f"""
            SELECT count(*) FROM dayu_platform.quant_decision_batches WHERE {_PARENT_KEY}
        """),
                experiment,
            ).scalar_one()
            == (0 if frozen else 1)
        )
        assert (
            connection.execute(
                text(f"""
            SELECT state, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256
            FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY}
        """),
                experiment,
            ).one()
            == (("FROZEN", 0, _root(experiment, [])) if frozen else ("RUNNING", None, None))
        )


def _lock_population_experiment(connection: Connection, key: dict[str, SqlScalar]) -> None:
    """锁住完整 Q10 主键，缺行或数据库错误时传播异常。"""
    assert (
        connection.execute(
            text(f"SELECT state FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY} FOR UPDATE"),
            key,
        ).scalar_one()
        == "RUNNING"
    )


def _read_batch_projection(connection: Connection, key: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """按完整 Q13 键读取实际批次前像或后像，行不唯一时抛异常。"""
    return dict(
        connection.execute(
            text(f"SELECT * FROM dayu_platform.quant_decision_batches WHERE {_BATCH_KEY}"),
            key,
        )
        .mappings()
        .one()
    )


def _fail_batch_execution(
    connection: Connection,
    batch_before: dict[str, SqlScalar],
) -> dict[str, SqlScalar] | None:
    """更新合成批次的执行投影，比较交换失配时返回空，数据库错误时传播异常。"""
    result = (
        connection.execute(
            text(f"""
        UPDATE dayu_platform.quant_decision_batches
        SET execution_state='FAILED_CLOSED', execution_failure_code='FIXTURE_ABORTED',
            execution_row_version=execution_row_version+1, execution_closed_at=:stamp
        WHERE {_BATCH_KEY} AND execution_state='OPEN' AND execution_row_version=:execution_row_version
        RETURNING *
        """),
            {**batch_before, "stamp": phase._STAMP},
        )
        .mappings()
        .one_or_none()
    )
    return None if result is None else dict(result)


def _competing_execution_projection(
    engine: Engine,
    batch_before: dict[str, SqlScalar],
    batch_failed: dict[str, SqlScalar],
    pid_queue: Queue[int],
    *,
    q10_first: bool,
) -> None:
    """运行竞争写事务并回滚。核验本事务的完整 Q13 投影，失配时抛断言。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        phase.snapshots._set_tenant(connection, batch_before["tenant_id"])
        pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert type(pid) is int
        if q10_first:
            pid_queue.put(pid)
            _lock_population_experiment(connection, batch_before)
            assert _read_batch_projection(connection, batch_before) == batch_failed
            assert _fail_batch_execution(connection, batch_before) is None
        else:
            assert _fail_batch_execution(connection, batch_before) == batch_failed
            assert _read_batch_projection(connection, batch_before) == batch_failed
            pid_queue.put(pid)
            connection.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_experiment_population_frozen_exact IMMEDIATE")
        connection.rollback()


@pytest.mark.parametrize("q10_first", [False, True], ids=["q13-first-rollback", "q10-first-commit"])
def test_qpop_q13_execution_projection_lock_order(qpop_pg: Engine, q10_first: bool) -> None:
    """对照两种实际持锁顺序，并逐字段校验提交或回滚后的 Q10、Q12、Q13。"""
    unit = phase._seed(qpop_pg, phase._CHILDREN[1])
    select_experiment = text(f"SELECT * FROM dayu_platform.quant_experiments WHERE {_PARENT_KEY}")
    select_root = text(
        "SELECT dayu_platform.experiment_frozen_unit_population_root_v1"
        "(:tenant_id, :experiment_id, :experiment_version)"
    )
    with qpop_pg.begin() as connection:
        phase.snapshots._set_tenant(connection, unit["tenant_id"])
        phase._insert(connection, phase._UNITS, unit)
        phase._seed_unit_eligibility(connection, unit, "ELIGIBLE")
        result = connection.execute(
            text(f"""
            UPDATE dayu_platform.quant_decision_batches
            SET input_state='INPUT_COMPLETE', input_row_version=input_row_version+1
            WHERE {_BATCH_KEY}
            """),
            unit,
        )
        assert result.rowcount == 1
        experiment_before = dict(connection.execute(select_experiment, unit).mappings().one())
        assert experiment_before["state"] == "RUNNING"
        assert experiment_before["frozen_materialized_unit_count"] is None
        assert experiment_before["frozen_materialized_unit_manifest_root_sha256"] is None
        members_before = _members(connection, unit)
        assert len(members_before) == 1
        root_before = _root(unit, members_before)
        assert connection.execute(select_root, unit).scalar_one() == root_before
        batch_before = _read_batch_projection(connection, unit)
    assert (batch_before["input_state"], batch_before["execution_state"], batch_before["execution_row_version"]) == (
        "INPUT_COMPLETE",
        "OPEN",
        0,
    )
    batch_failed = {
        **batch_before,
        "execution_state": "FAILED_CLOSED",
        "execution_failure_code": "FIXTURE_ABORTED",
        "execution_row_version": 1,
        "execution_closed_at": phase._STAMP,
    }
    pid_queue: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with qpop_pg.begin() as first, qpop_pg.connect() as observer:
            first.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
            phase.snapshots._set_tenant(first, unit["tenant_id"])
            _lock_population_experiment(first, unit)
            if q10_first:
                assert _fail_batch_execution(first, batch_before) == batch_failed
                assert _read_batch_projection(first, unit) == batch_failed
                first.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_experiment_population_frozen_exact IMMEDIATE")
            first_pid = first.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert type(first_pid) is int
            contender = pool.submit(
                _competing_execution_projection, qpop_pg, batch_before, batch_failed, pid_queue, q10_first=q10_first
            )
            _await_f0_lock_wait(observer, pid_queue.get(timeout=phase._WAIT_SECONDS), first_pid)
            phase.snapshots._set_tenant(observer, unit["tenant_id"])
            assert _read_batch_projection(observer, unit) == batch_before
            if not q10_first:
                first.rollback()
        contender.result(timeout=phase._WAIT_SECONDS)
    with qpop_pg.connect() as connection:
        phase.snapshots._set_tenant(connection, unit["tenant_id"])
        assert _read_batch_projection(connection, unit) == (batch_failed if q10_first else batch_before)
        assert dict(connection.execute(select_experiment, unit).mappings().one()) == experiment_before
        members_after = _members(connection, unit)
        assert members_after == members_before
        assert _root(unit, members_after) == connection.execute(select_root, unit).scalar_one() == root_before


def test_qpop_frozen_source_functions_and_triggers_match_catalog(qpop_pg: Engine) -> None:
    """参数为独占引擎。核对五个封存源码、属主、ACL 与六个触发器的目录形态。"""
    with qpop_pg.connect() as connection:
        functions = connection.execute(
            text("""
            SELECT p.proname::text,
                   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
                   p.proowner = CAST(:owner AS regrole), p.prosecdef, p.proconfig,
                   ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee <> p.proowner)
            FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='dayu_platform' AND p.proname::text = ANY(:functions)
        """),
            {"owner": phase._OWNER, "functions": list(_FUNCTIONS)},
        ).all()
        assert len(functions) == 5
        for name, digest, owner, security, config, acl in functions:
            assert (digest, owner, security, config, acl) == (
                _FUNCTIONS[name],
                True,
                True,
                ["search_path=pg_catalog, dayu_platform", "row_security=on"],
                [],
            )
        triggers = connection.execute(
            text("""
            SELECT c.relname::text, t.tgname::text, t.tgtype::integer, t.tgdeferrable, t.tginitdeferred,
                   t.tgoldtable, t.tgnewtable, p.proname::text
            FROM pg_catalog.pg_trigger t
            JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
            JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='dayu_platform' AND p.proname::text=ANY(:functions)
        """),
            {"functions": list(_FUNCTIONS)},
        ).all()
        assert set(triggers) == {
            (
                phase._EXPERIMENTS,
                "tr_q010_population_freeze_v1",
                19,
                False,
                False,
                None,
                None,
                "guard_q010_population_freeze_v1",
            ),
            (
                phase._UNITS,
                "tr_q012_experiment_population_v1",
                31,
                False,
                False,
                None,
                None,
                "guard_q012_experiment_population_v1",
            ),
            (
                phase._BATCHES,
                "tr_q013_experiment_population_v1",
                7,
                False,
                False,
                None,
                None,
                "guard_q013_experiment_population_v1",
            ),
            *(
                (
                    relation,
                    "ct_experiment_population_frozen_exact",
                    29,
                    True,
                    True,
                    None,
                    None,
                    "guard_experiment_population_frozen_exact_v1",
                )
                for relation in (phase._EXPERIMENTS, phase._UNITS, phase._BATCHES)
            ),
        }
