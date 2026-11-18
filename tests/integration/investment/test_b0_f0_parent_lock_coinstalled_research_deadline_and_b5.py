"""串联真实研究安装、原经济结算和同库截止签发。"""

from datetime import datetime, timedelta
from pathlib import Path
from re import search
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import o15_deadline_commit_install as deadline_install
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_o15_deadline_commit as deadline
from tests.integration.investment import test_b0_o15_deadline_proof as proof
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o26_eligible_preproposal_sources as mixed
from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment import test_b0_o44_replay as o44
from tests.integration.investment import test_b0_p09_deadline_observation as p09
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import o08_native_buy_settlement_fixture as settlement
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
)

pytestmark = pytest.mark.integration
_IDENTITY = text("""
    SELECT d.oid::bigint, d.datname, current_setting('server_version_num'),
           pg_backend_pid(), r.oid::bigint
    FROM pg_database AS d CROSS JOIN pg_roles AS r
    WHERE d.datname=current_database() AND r.rolname=current_user
""")
_GUARDS = text("""
    SELECT c.relname, p.polcmd::text, p.polpermissive,
           p.polroles=ARRAY['dayu_platform_function_owner'::regrole::oid],
           pg_get_expr(p.polqual,p.polrelid), pg_get_expr(p.polwithcheck,p.polrelid),
           c.relrowsecurity AND c.relforcerowsecurity
    FROM pg_policy AS p JOIN pg_class AS c ON c.oid=p.polrelid
    WHERE c.relnamespace='dayu_platform'::regnamespace
      AND p.polname='f0_parent_owner_lock_only_v1'
    ORDER BY c.relname
""")
_RELEASE = text("""
    SELECT to_jsonb(r)::text, r.catalogue_sha256, r.system_login_oid::bigint, r.reviewer_oid::bigint
    FROM dayu_shadow_execution.settlement_deadline_releases_v1 AS r WHERE tenant_id=:tenant_id
""")
_RELEASE_MUTATIONS = (
    text("""
        UPDATE dayu_shadow_execution.settlement_deadline_releases_v1 SET catalogue_sha256=catalogue_sha256
        WHERE tenant_id=:tenant_id
    """),
    text("DELETE FROM dayu_shadow_execution.settlement_deadline_releases_v1 WHERE tenant_id=:tenant_id"),
)
_CATALOGUE = text("SELECT dayu_shadow_execution._settlement_deadline_catalogue_sha_v1()")
_ROUTINE = text("""
    SELECT p.prosrc,p.prosecdef,pg_get_userbyid(p.proowner),
           has_function_privilege('dayu_platform_app',p.oid,'EXECUTE'),
           has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE'),
           has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE'),
           EXISTS (SELECT FROM aclexplode(p.proacl) WHERE grantee=0)
    FROM pg_proc AS p WHERE p.oid=to_regprocedure(:signature)
""")
_O44_PLANNER = (
    f"dayu_platform.{planner._PLANNER}(dayu_platform.shadow_portfolios,character,text,bytea,timestamptz)"
)
_GUARD_TABLES = ("job_attempts", "job_leases", "job_runs", "organizations")
_SECOND_BUY_GRANT_BASE = 5300
_MIXED_OBSERVER = text("""
    SELECT t.tgfoid='dayu_platform._fixture_o15_receipts_before_head()'::regprocedure,
           t.tgtype=19 AND t.tgenabled='O' AND NOT t.tgisinternal
    FROM pg_trigger AS t
    WHERE t.tgrelid='dayu_platform.shadow_portfolios'::regclass
      AND t.tgname='fixture_o15_receipts_before_head'
""")
_MIXED_TENANT = text("SELECT DISTINCT tenant_id FROM dayu_shadow_execution.sell_admission_replay_v1")
_SELL_ANCHORS = text("""
    SELECT e.arm_code::text, e.execution_effect_bundle_id,
           array_agg(CASE q.subject_kind WHEN 'RESERVATION' THEN q.reservation_resource_kind::text
                     ELSE q.subject_kind::text END ORDER BY
                     CASE q.subject_kind WHEN 'RESERVATION' THEN q.reservation_resource_kind::text
                     ELSE q.subject_kind::text END),
           bool_and(ROW(q.economic_commit_ordinal,q.economic_manifest_root_sha256,q.economic_commit_sha256,
                        q.created_at,q.observed_at,q.projection_receipt_version)
                      IS NOT DISTINCT FROM
                    ROW(e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256,
                        e.created_at,e.created_at,1::bigint)),
           bool_and(p.head_economic_commit_ordinal>e.economic_commit_ordinal)
    FROM dayu_shadow_execution.sell_admission_replay_v1 AS r
    JOIN dayu_platform.execution_effect_bundles AS e
      ON (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,e.effect_key_sha256)
       = (r.tenant_id,r.effect_id,r.effect_version,r.effect_sha256,r.operation_key_sha256)
    JOIN dayu_platform.shadow_projection_receipts AS q
      ON (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,q.arm_id,q.arm_code,
          q.portfolio_id,q.portfolio_version,q.portfolio_sha256,q.economic_operation_key_sha256)
       = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
          e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.effect_key_sha256)
    JOIN dayu_platform.shadow_portfolios AS p
      ON (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
          p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
       = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
          e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
    WHERE e.tenant_id=:tenant_id AND e.effect_kind='ADMISSION'
    GROUP BY e.arm_code,e.execution_effect_bundle_id ORDER BY e.arm_code
""")
_SELL_ADMISSION_REPLAY = text("""
    SELECT (actual.effect).arm_code::text,(actual.effect).execution_effect_bundle_id
    FROM dayu_shadow_execution.sell_admission_replay_v1 AS r
    CROSS JOIN LATERAL dayu_shadow_execution._read_sell_admission_commit_v1(r) AS actual
    WHERE r.tenant_id=:tenant_id ORDER BY (actual.effect).arm_code
""")
_SELL_SUBJECTS = ["CASH", "ECONOMIC_COMMIT", "LOT", "QUANTITY"]
_MIXED_ARMS = ("A1", "A2", "Q0")


def _identity(engine: Engine) -> tuple[int, str, str, int, int]:
    """参数为专用管理或业务连接。返回库、实例版本、后端与角色身份，缺失或失配时抛断言。"""
    with engine.connect() as conn:
        database, name, version, backend, role = conn.execute(_IDENTITY).one()
    assert isinstance(database, int) and isinstance(name, str) and version == "160014"
    assert isinstance(backend, int) and isinstance(role, int)
    return database, name, version, backend, role


def _release(admin: Engine, keys: Row) -> tuple[str, str, int, int]:
    """参数为隔离管理引擎和固定租户键。用冷连接返回签发字节、目录摘要及两个角色 OID，缺失时抛异常。"""
    admin.dispose()
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        row, digest, system_oid, reviewer_oid = conn.execute(_RELEASE, keys).one()
    assert isinstance(row, str) and isinstance(digest, str) and len(digest) == 64
    assert isinstance(system_oid, int) and isinstance(reviewer_oid, int) and system_oid != reviewer_oid
    return row, digest, system_oid, reviewer_oid


def _confirm(admin: Engine, app: Engine, system: Engine, unit: Row) -> Row:
    """参数为同库管理、应用、SYSTEM 引擎和真实 BUY 义务。返回实际 Q21/Q77 作业键，失配时抛断言。"""
    assert _identity(admin)[:3] == _identity(app)[:3] == _identity(system)[:3]
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(obligation := unit["obligation_id"], UUID)
    assert isinstance(identity := unit["continuation_request_identity_sha256"], str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=buy.settlement._SETTLEMENT_WORKER).to_scope()
    job = enqueue_settlement_job(PostgresJobStore(create_platform_session_factory(app)), scope, obligation, identity)
    assert job.deadline_at == unit["deadline_at"]
    with system.begin() as conn:
        buy.v6._tenant(conn, {**unit, "tenant": tenant})
        assert conn.execute(buy.confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == job.job_id
    return {**unit, "tenant": tenant, "job": job.job_id, "request_identity": identity}


def _reject_narrowed_q02_trigger(conn: Connection) -> None:
    """在混排库保存点替换同名触发器，只缩窄 UPDATE 列。核验必须拒绝，回滚未恢复原定义时抛断言。"""
    q02_sql = planner._pinned(deadline_install._Q02_GUARD, deadline_install._Q02_PIN).decode()
    original = deadline_install.assert_original_q02_storage_guard(conn, q02_sql)
    trigger, = (line for line in q02_sql.splitlines() if line.startswith('CREATE TRIGGER "tr_q002_storage_v1" '))
    assert trigger.count("BEFORE UPDATE OR DELETE") == 1
    with conn.begin_nested() as probe:
        conn.exec_driver_sql("DROP TRIGGER tr_q002_storage_v1 ON dayu_platform.quant_artifacts RESTRICT")
        conn.exec_driver_sql(trigger.replace("BEFORE UPDATE OR DELETE", "BEFORE UPDATE OF state OR DELETE", 1))
        conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER tr_q002_storage_v1")
        with pytest.raises(AssertionError, match=deadline_install._Q02_COLUMN_SCOPE):
            deadline_install.assert_original_q02_storage_guard(conn, q02_sql)
        probe.rollback()
    assert deadline_install.assert_original_q02_storage_guard(conn, q02_sql) == original


def _install_deadline_lanes(admin: Engine, *, mixed_prepared: bool) -> int:
    """参数为研究 CLI 管理引擎及已完成混排标志。补齐原经济和截止入口，返回安装后端 PID，目录漂移时抛异常。"""
    if not mixed_prepared:
        buy.deployment._install(admin)
        settlement.install_native_buy_settlement(admin, job_routines_installed=True)
    original = o44._archived_sql(o15._NATIVE, o15._NATIVE_SHA).decode()
    candidate = planner._pinned(planner._SUCCESSOR, planner._SUCCESSOR_SHA).decode()
    with admin.begin() as conn:
        guards = conn.execute(_GUARDS).all()
        assert guards == [
            (name, "w", False, True, "true", "false", True) for name in _GUARD_TABLES
        ]
        writer, *_ = conn.execute(_ROUTINE, {"signature": f"dayu_platform.{o15._O15}(uuid,uuid)"}).one()
        assert writer == _frozen_body(original, o15._O15)
        assert writer.index("lr:=dayu_platform._append_shadow_projection_receipt_v1_internal(") < writer.index(
            "UPDATE dayu_platform.shadow_portfolios"
        )
        for signature, name in ((_O44_PLANNER, planner._PLANNER), (o44._APPEND_SIGNATURE, o44._APPEND)):
            body, *access = conn.execute(_ROUTINE, {"signature": signature}).one()
            assert body == _frozen_body(candidate, name)
            assert access == [True, o44._OWNER, False, False, False, False]
        if mixed_prepared:
            _reject_narrowed_q02_trigger(conn)
        deadline.install_staged_settlement_deadline_commit_fixture(conn, q02_installed=mixed_prepared)
        assert settlement._routine(conn, proof._OBSERVER)[2] == proof._SUCCESSOR_BODY_PIN
        assert conn.execute(_GUARDS).all() == guards
        if mixed_prepared:
            assert settlement._routine(conn, settlement.SETTLEMENT_PLANNER)[2] == settlement._MIXED_SETTLEMENT_PLANNER_SHA256
            assert conn.execute(_MIXED_OBSERVER).one() == (True, True)
        backend = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert isinstance(backend, int)
        return backend


def _frozen_body(sql: str, name: str) -> str:
    """参数为已核冻结 SQL 与函数名。返回原正文，缺失或定界符偏离时抛断言。"""
    found = search(rf"(?ms)^CREATE FUNCTION dayu_platform\.{name}\(.*?\bAS (\$\w+\$)(.*?)^\1;", sql)
    assert found is not None
    return found[2]


def _verify_mixed_o44(admin: Engine) -> tuple[Row, dict[str, tuple[str, ...]]]:
    """参数为已完成混排的唯一隔离库。冷重放四种观察，返回租户键和原历史；账本或锚点失配时抛异常。"""
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert isinstance(tenant := reader.execute(_MIXED_TENANT).scalar_one(), UUID)
        keys: Row = {"tenant": tenant, "tenant_id": tenant}
        history = o15._snapshot(reader, keys)
        rows = reader.execute(_SELL_ANCHORS, keys).all()
        assert tuple(row[0] for row in rows) == _MIXED_ARMS
        assert all(isinstance(effect, UUID) and subjects == _SELL_SUBJECTS and anchor is True and successor is True
                   for _, effect, subjects, anchor, successor in rows)

    # 原 SELL 回读从持久 pre_e_bytes 执行 O44 的经济、LOT 和两项 RESERVATION 重放。
    admin.dispose()
    with admin.begin() as replay:
        buy.v6._tenant(replay, keys)
        replay.exec_driver_sql(f"SET LOCAL ROLE {o44._OWNER}")
        assert replay.execute(_SELL_ADMISSION_REPLAY, keys).all() == [tuple(row[:2]) for row in rows]
    admin.dispose()
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert o15._snapshot(observer, keys) == history
    return keys, history


def test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """从同一个真实 CLI 起库完成混排及截止装配，隔离库、受限 worker 或原回执失配时抛异常。"""
    admin, app = installed_research_pg
    initial_database = _identity(admin)[:3]
    with monkeypatch.context() as work:
        mixed.verify_mixed_cohort_in_database(admin, app, work, tmp_path, "citation-rejected-buy-outcome")
    assert initial_database == _identity(admin)[:3] == _identity(app)[:3]
    keys, history = _verify_mixed_o44(admin)
    installer = _install_deadline_lanes(admin, mixed_prepared=True)
    admin.dispose()
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        observed = observer.execute(_IDENTITY).one()
        assert observed[:3] == initial_database and observed[3] != installer
        assert o15._snapshot(observer, keys) == history


def test_coinstalled_costed_buy_sell_reconciles_same_cut(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """在原研究 CLI 创建的同一库执行有费买卖，原账本或人工决策失配时抛断言。"""
    admin, app = installed_research_pg
    database = _identity(admin)[:3]
    with monkeypatch.context() as work:
        mixed.verify_mixed_cohort_in_database(
            admin, app, work, tmp_path, "costed-buy-sell", research_cli_installed=True,
        )
    assert database == _identity(admin)[:3] == _identity(app)[:3]
    _verify_mixed_o44(admin)


def test_coinstalled_deadline_preserves_sql_and_rejects_stale_release(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """使用真实 CLI 起唯一隔离库。在两个租户验证旧签发拒绝和新签发真实提交，父键和回读失配时抛断言。"""
    admin, app = installed_research_pg
    _install_deadline_lanes(admin, mixed_prepared=False)
    monkeypatch.setattr(buy.settlement, "_DUE_LEAD", timedelta(seconds=20))
    monkeypatch.setattr(buy.settlement, "_DEADLINE_SPAN", timedelta(seconds=18))
    previous, _ = buy._fill_buy(admin, app, monkeypatch)
    current, _ = buy._fill_buy(admin, app, monkeypatch, grant_base=_SECOND_BUY_GRANT_BASE)
    with buy.confirmation.staged_system_engine(admin) as old_system, buy.confirmation.staged_system_engine(admin) as new_system:
        old_keys = _confirm(admin, app, old_system, previous)
        new_keys = _confirm(admin, app, new_system, current)
        assert isinstance(old_tenant := old_keys["tenant_id"], UUID)
        assert isinstance(new_tenant := new_keys["tenant_id"], UUID) and old_tenant != new_tenant
        assert isinstance(old_login := old_system.url.username, str)
        assert isinstance(new_login := new_system.url.username, str)
        assert old_login != new_login

        deadline.approve_staged_settlement_deadline_fixture(admin, old_tenant, old_login)
        old_release = _release(admin, old_keys)
        assert old_release[2] == _identity(old_system)[4]

        # 可恢复原 Q21 成交结果的既有原生入口属于目录摘要，最后装配后才签发当前租户。
        recovery.install_staged_o15_recovery_fixture(admin)
        with admin.connect() as conn:
            final_digest = conn.execute(_CATALOGUE).scalar_one()
        assert isinstance(final_digest, str) and final_digest != old_release[1]
        deadline.approve_staged_settlement_deadline_fixture(admin, new_tenant, new_login)
        new_release = _release(admin, new_keys)
        assert new_release[1] == final_digest and new_release[2] == _identity(new_system)[4]
        assert new_release[3] != old_release[3]

        assert proof._observe(admin, new_system, new_keys)["deadline_reached"] is False
        assert isinstance(old_end := old_keys["deadline_at"], datetime)
        assert isinstance(new_end := new_keys["deadline_at"], datetime)
        p09._wait_until(admin, max(old_end, new_end))
        before = proof._source_snapshot(admin, old_keys)
        old_jobs = recovery._job_snapshot(admin, old_tenant)
        buy.v6._assert_rejected(old_system, deadline._CALL, old_keys, "55000", "SETTLEMENT_DEADLINE_RELEASE_UNAVAILABLE")
        assert proof._source_snapshot(admin, old_keys) == before
        assert recovery._job_snapshot(admin, old_tenant) == old_jobs
        for mutation in _RELEASE_MUTATIONS:
            buy.v6._assert_rejected(admin, mutation, old_keys, "23514", "SETTLEMENT_DEADLINE_RELEASE_IMMUTABLE")
        assert _release(admin, old_keys) == old_release

        buy.v6._assert_rejected(app, deadline._CALL, new_keys, "42501",
                               "permission denied for function commit_staged_settlement_deadline_v1")
        with admin.begin() as observer:
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            observer.exec_driver_sql("SET LOCAL TimeZone='UTC'")
            observer.exec_driver_sql("SET LOCAL bytea_output='hex'")
            before, previous_event, receipt, job, definition, *_ = observer.execute(
                deadline.preview._NATIVE_SOURCES, new_keys,
            ).one()
            projections = dict(observer.execute(deadline._PARENT_PROJECTIONS, new_keys).mappings().one())
        original_jobs = recovery._job_snapshot(admin, new_tenant)
        original_sources = proof._source_snapshot(admin, new_keys)
        committed, writer_xid, lost_backend = deadline._commit_without_ack(new_system, new_keys, monkeypatch)
        deadline._replay(new_system, new_keys, committed, lost_backend)
        assert _release(admin, new_keys) == new_release
        deadline._verify_native_rows(
            admin, new_keys, (before, previous_event, receipt, job, definition), projections, committed, writer_xid,
        )
        retained_sources = proof._source_snapshot(admin, new_keys)
        assert recovery._job_snapshot(admin, new_tenant) == original_jobs
        for table in original_sources.keys() - deadline._PROGRESS_TABLES:
            assert retained_sources[table] == original_sources[table], table
