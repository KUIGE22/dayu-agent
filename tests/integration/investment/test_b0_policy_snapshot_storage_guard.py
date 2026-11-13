"""在原 0008 的独占 PG16 核验 Q09 原 S 守卫和 P1 的策略引用。

合成策略字段只验证物理封存边界。O08 的 canonical decode、重算和 owner 事务需独立验收。
"""

from collections.abc import Iterator
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.conftest import PlatformCluster, create_temporary_login, drop_temporary_login
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_FIXTURE = Path(__file__).with_name("fixtures") / "q09"
_SQL_FILES = (
    ("function.sql", "a10382e8bc913905834456e964c95e691e7c93c5cc7460aa981716e5de7a50b1"),
    ("install.sql", "5903ba76ccacc4d73dfa86da6d7ca21d23fab39aa7e2840ba8d1ec5511946872"),
)
_BODY_SHA256 = "a154918897b7af5976108d395bfb0fa8e47bb89f228a6260001987e973dc1c0a"
_TABLE = "dayu_platform.quant_policy_snapshots"
_KEY = "tenant_id=:tenant_id AND policy_snapshot_id=:policy_snapshot_id AND policy_snapshot_version=:policy_snapshot_version"
_POLICY_IDENTITY = ("policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_READ = text(f"SELECT * FROM {_TABLE} WHERE {_KEY}")
_DELETE = text(f"DELETE FROM {_TABLE} WHERE {_KEY}")
_DRAFT_DIGEST = phase._named_digest("policy-draft")
_FINAL_DIGEST = phase._named_digest("policy-final")
_SEALED_AT = phase._STAMP + timedelta(seconds=1)
_STORAGE_ERROR = phase.snapshots._STORAGE_ERROR


@pytest.fixture(scope="module")
def policy_guard_pg(experiment_phase_pg: tuple[PlatformCluster, Engine]) -> Iterator[tuple[PlatformCluster, Engine]]:
    """在隔离的 P1 实验夹具安装经哈希核对的 Q09 函数与目录声明，失败时回滚。"""
    _, engine = experiment_phase_pg
    with engine.begin() as connection:
        for name, expected in _SQL_FILES:
            body = (_FIXTURE / name).read_bytes()
            assert sha256(body).hexdigest() == expected
            connection.exec_driver_sql(body.decode("utf-8"), execution_options={"no_parameters": True})
    yield experiment_phase_pg


def _insert_draft(connection: Connection, tenant: SqlScalar) -> dict[str, SqlScalar]:
    """参数为连接和现有租户。插入固定展开字段的合成 DRAFT，数据库失败时传播异常。"""
    draft: dict[str, SqlScalar] = {
        "tenant_id": tenant,
        "policy_snapshot_id": uuid4(),
        "policy_snapshot_version": 1,
        "policy_snapshot_sha256": _DRAFT_DIGEST,
        "policy_bytes": b'{"fixture":"q09"}',
        "lot_rounding": "TOWARD_ZERO",
        "caution_cap_ppm": 100_000,
        "currency": "USD",
        "fee_tax_slippage_sha256": phase._named_digest("fees"),
        "risk_t1_fallback_sha256": phase._named_digest("risk"),
        "threshold_policy_version": 1,
        "threshold_policy_sha256": phase._named_digest("threshold"),
        "return_method_version": 1,
        "return_window_seconds": 60,
        "return_anchor_kind": "OUTCOME_AS_OF",
        "return_anchor_timezone": "UTC",
        "brief_policy_version": 1,
        "brief_policy_sha256": phase._named_digest("brief"),
        "billing_limitation_mode": "REQUIRE_ACTUAL_ALWAYS",
        "state": "DRAFT",
        "row_version": 0,
        "created_at": phase._STAMP,
        "sealed_at": None,
    }
    phase._insert(connection, phase._POLICY, draft)
    return draft


def _seed_draft(engine: Engine) -> dict[str, SqlScalar]:
    """参数为隔离引擎。独立提交合成租户和策略草稿，数据库失败时传播异常。"""
    tenant = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("""
                INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
                VALUES (:id, :slug, 'Q09 synthetic fixture', 'active')
            """),
            {"id": tenant, "slug": f"q09-{tenant.hex}"},
        )
        phase.snapshots._set_tenant(connection, tenant)
        return _insert_draft(connection, tenant)


def _seal(connection: Connection, draft: dict[str, SqlScalar], **overrides: SqlScalar) -> dict[str, SqlScalar]:
    """参数为原行和本用例的固定覆盖字段。返回一次 UPDATE 的完整行，拒绝时传播数据库异常。"""
    changes: dict[str, SqlScalar] = {
        "state": "SEALED",
        "row_version": 1,
        "sealed_at": _SEALED_AT,
        "policy_snapshot_sha256": _FINAL_DIGEST,
        **overrides,
    }
    assignments = ", ".join(f"{column}=:new_{column}" for column in changes)
    return dict(
        connection.execute(
            text(f"UPDATE {_TABLE} SET {assignments} WHERE {_KEY} RETURNING *"),
            {**draft, **{f"new_{column}": value for column, value in changes.items()}},
        )
        .mappings()
        .one()
    )


def test_q09_single_seal_rollback_and_frozen_projection(policy_guard_pg: tuple[PlatformCluster, Engine]) -> None:
    """验证一次封存可替换自身摘要，并拒绝展开字段、旧字段、重封存与删除。"""
    _, engine = policy_guard_pg
    draft = _seed_draft(engine)
    other_tenant = _seed_draft(engine)["tenant_id"]
    sealed = {
        **draft,
        "state": "SEALED",
        "row_version": 1,
        "sealed_at": _SEALED_AT,
        "policy_snapshot_sha256": _FINAL_DIGEST,
    }
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, draft["tenant_id"])
        assert dict(connection.execute(_READ, draft).mappings().one()) == draft
        assert _seal(connection, draft) == sealed
        assert dict(connection.execute(_READ, draft).mappings().one()) == sealed
        connection.rollback()
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, draft["tenant_id"])
        assert dict(connection.execute(_READ, draft).mappings().one()) == draft
        rejected: dict[str, SqlScalar] = {
            "row_version": 2,
            "state": "DRAFT",
            "sealed_at": None,
            "tenant_id": other_tenant,
            "policy_snapshot_id": uuid4(),
            "policy_snapshot_version": 2,
            "policy_bytes": b'{"fixture":"changed"}',
            "lot_rounding": "ROUND_UP",
            "caution_cap_ppm": 100_001,
            "currency": "EUR",
            "fee_tax_slippage_sha256": _FINAL_DIGEST,
            "risk_t1_fallback_sha256": _FINAL_DIGEST,
            "threshold_policy_version": 2,
            "threshold_policy_sha256": _FINAL_DIGEST,
            "return_method_version": 2,
            "return_window_seconds": 61,
            "return_anchor_kind": "MARKET_CLOSE",
            "return_anchor_timezone": "Europe/London",
            "brief_policy_version": 2,
            "brief_policy_sha256": _FINAL_DIGEST,
            "billing_limitation_mode": "REQUIRE_ACTUAL_FOR_PROMOTION",
            "created_at": _SEALED_AT,
        }
        for field, value in rejected.items():
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                _seal(connection, draft, **{field: value})
            phase._assert_check(error.value, _STORAGE_ERROR)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            connection.execute(_DELETE, draft)
        phase._assert_check(error.value, _STORAGE_ERROR)
        assert _seal(connection, draft) == sealed

    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, draft["tenant_id"])
        assert dict(connection.execute(_READ, draft).mappings().one()) == sealed
        for statement in (
            f"UPDATE {_TABLE} SET policy_snapshot_sha256=:policy_snapshot_sha256 WHERE {_KEY}",
            f"UPDATE {_TABLE} SET state='DRAFT', row_version=0, sealed_at=NULL WHERE {_KEY}",
            f"UPDATE {_TABLE} SET row_version=row_version WHERE {_KEY}",
        ):
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                connection.execute(text(statement), draft)
            phase._assert_check(error.value, _STORAGE_ERROR)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            connection.execute(_DELETE, draft)
        phase._assert_check(error.value, _STORAGE_ERROR)
        assert dict(connection.execute(_READ, draft).mappings().one()) == sealed


@pytest.mark.parametrize("child_table", [phase._EXPERIMENTS, phase._UNITS], ids=["q10", "q12"])
def test_q09_p1_exact_policy_edges(policy_guard_pg: tuple[PlatformCluster, Engine], child_table: str) -> None:
    """核验 Q10/Q12 真实策略外键及 Q10 币种边。外键只匹配身份，不检查 Q09 相位。"""
    _, engine = policy_guard_pg
    other_tenant_draft = _seed_draft(engine)
    unit = phase._seed(engine, phase._CHILDREN[1])
    tenant = unit["tenant_id"]
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, tenant)
        draft = _insert_draft(connection, tenant)
        identity = {column: draft[column] for column in _POLICY_IDENTITY}

        def insert_child(policy: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
            """以固定表和策略身份插入合成子行，返回可读回的键或传播数据库错误。"""
            if child_table == phase._EXPERIMENTS:
                return phase._insert_experiment(connection, tenant, policy)
            row = {**unit, **policy}
            phase._insert(connection, phase._UNITS, row)
            return row

        wrong_identities: tuple[dict[str, SqlScalar], ...] = (
            {**identity, "policy_snapshot_id": uuid4()},
            {**identity, "policy_snapshot_version": 2},
            {**identity, "policy_snapshot_sha256": _FINAL_DIGEST},
            {column: other_tenant_draft[column] for column in _POLICY_IDENTITY},
        )
        policy_fk = "fk_experiment_policy" if child_table == phase._EXPERIMENTS else "fk_unit_policy"
        expected_fks = {policy_fk, "fk_experiment_cost_currency"} if child_table == phase._EXPERIMENTS else {policy_fk}
        for wrong in wrong_identities:
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                insert_child(wrong)
            cause = error.value.orig
            assert isinstance(cause, ForeignKeyViolation)
            # Q10 两个立即外键均须匹配完整策略身份。
            assert cause.sqlstate == "23503"
            assert cause.diag.constraint_name in expected_fks

        child = insert_child(identity)
        child_id = "experiment_id" if child_table == phase._EXPERIMENTS else "unit_id"
        join_policy = text(f"""
            SELECT p.state, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256
            FROM dayu_platform.{child_table} AS child
            JOIN {_TABLE} AS p USING (tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256)
            WHERE child.tenant_id=:tenant_id AND child.{child_id}=:{child_id}
        """)
        assert connection.execute(join_policy, child).one() == ("DRAFT", *identity.values())
        if child_table == phase._EXPERIMENTS:
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                connection.execute(
                    text("""
                        UPDATE dayu_platform.quant_experiments SET cost_base_currency='EUR'
                        WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id AND experiment_version=:experiment_version
                    """),
                    child,
                )
            cause = error.value.orig
            assert isinstance(cause, ForeignKeyViolation)
            assert cause.diag.constraint_name == "fk_experiment_cost_currency"
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _seal(connection, draft)
        cause = error.value.orig
        assert isinstance(cause, ForeignKeyViolation)
        assert cause.diag.constraint_name in expected_fks
        assert _seal(connection, draft, policy_snapshot_sha256=_DRAFT_DIGEST)["state"] == "SEALED"
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, tenant)
        assert connection.execute(join_policy, child).one() == ("SEALED", *identity.values())


def test_q09_catalog_and_runtime_roles(policy_guard_pg: tuple[PlatformCluster, Engine]) -> None:
    """核验原触发器和函数目录、无额外函数权限，以及 app/audit 的实际写拒绝。"""
    cluster, engine = policy_guard_pg
    draft = _seed_draft(engine)
    with engine.connect() as connection:
        catalog = connection.execute(
            text("""
                SELECT t.tgname::text, t.tgtype::integer, t.tgenabled::text, t.tgdeferrable, t.tginitdeferred,
                       p.proname::text, p.proowner = CAST(:owner AS regrole), p.prosecdef,
                       p.provolatile::text, p.proparallel::text, p.proisstrict, p.pronargs,
                       p.prorettype = 'pg_catalog.trigger'::regtype,
                       p.proconfig, pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
                       ARRAY(SELECT privilege.grantee
                             FROM pg_catalog.aclexplode(p.proacl) AS privilege
                             WHERE privilege.grantee <> p.proowner)
                FROM pg_catalog.pg_trigger AS t
                JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
                WHERE t.tgrelid = CAST(:table AS regclass) AND NOT t.tgisinternal
            """),
            {"owner": phase._OWNER, "table": _TABLE},
        ).one()
        assert catalog == (
            "tr_q009_storage_v1",
            27,
            "O",
            False,
            False,
            "guard_q009_storage_v1",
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

    for member in (phase._APP, phase._AUDIT):
        login = create_temporary_login(cluster, "postgres", member_of=member)
        runtime = create_engine(login.dsn, hide_parameters=True)
        try:
            with runtime.begin() as connection:
                assert connection.exec_driver_sql("SELECT session_user").scalar_one() == login.role
                if member == phase._AUDIT:
                    connection.exec_driver_sql(f"SET LOCAL ROLE {phase._AUDIT}")
                else:
                    phase.snapshots._set_tenant(connection, uuid4())
                    assert connection.execute(_READ, draft).mappings().one_or_none() is None
                    phase.snapshots._set_tenant(connection, draft["tenant_id"])
                assert dict(connection.execute(_READ, draft).mappings().one()) == draft
                for statement in (
                    text(f"UPDATE {_TABLE} SET row_version=2 WHERE {_KEY}"),
                    _DELETE,
                    text("SELECT dayu_platform.guard_q009_storage_v1()"),
                ):
                    with pytest.raises(DBAPIError) as error, connection.begin_nested():
                        connection.execute(statement, draft)
                    assert isinstance(error.value.orig, InsufficientPrivilege)
                with pytest.raises(DBAPIError) as error, connection.begin_nested():
                    phase._insert(connection, phase._POLICY, {**draft, "policy_snapshot_id": uuid4()})
                assert isinstance(error.value.orig, InsufficientPrivilege)
        finally:
            runtime.dispose()
            drop_temporary_login(cluster, login)
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, draft["tenant_id"])
        assert dict(connection.execute(_READ, draft).mappings().one()) == draft
