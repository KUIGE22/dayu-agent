"""在独占 PostgreSQL 验证 O16 前驱安装、原生发布与 C13 物理守卫。"""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from os import defpath, environ
from pathlib import Path
from subprocess import DEVNULL, CompletedProcess, run
from sys import executable
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5 as coinstall
from tests.integration.investment import test_b0_human_brief_external_gate as reviewers
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o26_eligible_preproposal_sources as preproposal
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_research_continuation_worker as research
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment import test_b0_staged_o08_policy_seal as o08
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_native_buy_genesis_profile import publish_buy_genesis_profile
from tests.integration.investment.o08_native_buy_policy_parents import (
    attach_native_buy_policy_parents,
    plan_native_buy_population,
)
from tests.integration.investment.o08_policy_artifact_fixture import o02_intake_parameters, plan_o08_policy_artifacts
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration
_RESEARCH_INSTALL_OUTPUT = (
    "SHADOW_RESEARCH_STAGING_INSTALLED 951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac\n"
)
_INSTALL_LABEL = "SHADOW_O16_PREREQUISITES_INSTALLED"
_INSTALL_SOURCE_SHA256 = "886968348931bada7ac1bb7ed1cbcf052c15086198fc9690f74a0b619e9078cd"
_INSTALL_SCHEMA = "dayu_o08_stage"
_O02_WRITER = "dayu_o02_o08_artifact_writer"
_UNAUTHORIZED_MEMBER = "dayu_platform_app"
_SCOPE_NAMES = (
    "dayu_shadow_bootstrap", "dayu_shadow_bootstrap_publish", "dayu_o08_policy_source", _INSTALL_SCHEMA,
)
_PLATFORM_SOURCE = text("""
    SELECT p.oid, p.prosrc, p.proowner, p.proacl::text, p.proconfig, pg_catalog.pg_get_functiondef(p.oid)
    FROM pg_catalog.pg_proc p WHERE p.oid=CAST(:signature AS pg_catalog.regprocedure)
""")
_GUARD_SOURCE = text("""
    SELECT tr.tgenabled, tr.tgtype, p.proname, p.prosrc, p.prosecdef,
           pg_catalog.pg_get_userbyid(p.proowner),
           ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(p.proacl) a
                 WHERE a.privilege_type='EXECUTE' AND a.grantee <> p.proowner)
    FROM pg_catalog.pg_trigger tr
    JOIN pg_catalog.pg_proc p ON p.oid=tr.tgfoid
    WHERE tr.tgrelid=CAST(:table AS pg_catalog.regclass) AND tr.tgname=:trigger AND NOT tr.tgisinternal
""")
_SCHEMAS = text("""
    SELECT nspname FROM pg_catalog.pg_namespace
    WHERE nspname IN (:registry,:publish,:policy,:stage) ORDER BY nspname
""")
_Q09_RLS = text("""
    SELECT oid, relrowsecurity, relforcerowsecurity FROM pg_catalog.pg_class
    WHERE oid='dayu_platform.quant_policy_snapshots'::pg_catalog.regclass
""")
_MARKER_SQL = text("""
    SELECT pg_catalog.obj_description('dayu_o08_stage'::pg_catalog.regnamespace,'pg_namespace')
""")
_O02_WRITER_MEMBER_SQL = text("""
    SELECT pg_catalog.pg_has_role(:member,:role,'MEMBER')
""")
_SOURCE_SIGNATURES = (
    f"dayu_platform.{o15._O15}(uuid,uuid)", o44._APPEND_SIGNATURE,
    "dayu_platform._stage_o15_assert_system_v1(uuid)",
)


def _launch(admin: Engine, database: str, archive_root: Path) -> CompletedProcess[str]:
    """在独立 Python 进程执行真实安装入口，返回进程结果。超时或启动失败时传播异常。"""
    return run(
        [executable, "-B", "-m", "utils.install_shadow_o16_prerequisites",
         "--database", database, "--archive-root", str(archive_root)],
        stdin=DEVNULL, capture_output=True, text=True, timeout=120,
        env={"PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
             "DAYU_SHADOW_O16_PREREQUISITE_INSTALL_DSN": admin.url.render_as_string(hide_password=False)},
    )


def _schemas(conn: Connection) -> tuple[str, ...]:
    """返回隔离连接实际可见的发布命名空间。SQL 失败时传播异常。"""
    return tuple(conn.execute(
        _SCHEMAS, dict(zip(("registry", "publish", "policy", "stage"), _SCOPE_NAMES, strict=True)),
    ).scalars())


def _preserved_research_catalog(conn: Connection) -> tuple[tuple[str, ...], tuple[tuple[SqlScalar, ...], ...]]:
    """核对原 O15/O44 函数、ACL 与父锁并返回实际目录。原字节、顺序或权限失配时失败。"""
    retained = preproposal._mixed_routine_definitions(conn, installed=False)
    native = o44._archived_sql(o15._NATIVE, o15._NATIVE_SHA).decode()
    identities = tuple(tuple(conn.execute(_PLATFORM_SOURCE, {"signature": signature}).one())
                       for signature in _SOURCE_SIGNATURES)
    writer, *_ = identities
    body = writer[1]
    assert isinstance(body, str) and body == coinstall._frozen_body(native, o15._O15)
    assert body.index("lr:=dayu_platform._append_shadow_projection_receipt_v1_internal(") < body.index(
        "UPDATE dayu_platform.shadow_portfolios",
    )
    return retained, identities


def _checked_install_stdout(result: CompletedProcess[str]) -> str:
    """检查安装子进程状态和唯一有序摘要行，返回该摘要。格式或执行失配时失败。"""
    assert result.returncode == 0, "O16 prerequisite installer failed"
    assert result.stdout == f"{_INSTALL_LABEL} {_INSTALL_SOURCE_SHA256}\n"
    return _INSTALL_SOURCE_SHA256


def _assert_c13_catalog(conn: Connection) -> None:
    """查验真实 Q11/Q12/Q13/Q14 守卫的触发器、函数体及权限。目录失配时失败。"""
    for child in phase._CHILDREN:
        enabled, events, name, body, definer, owner, grants = conn.execute(_GUARD_SOURCE, {
            "table": f"dayu_platform.{child.table}", "trigger": f"tr_{child.guard}",
        }).one()
        assert (enabled, events, name, definer, owner, grants) == (
            "O", 7, f"guard_{child.guard}", True, "dayu_platform_function_owner", [],
        )
        assert sha256(body.encode()).hexdigest() == child.body_sha256
    row = conn.execute(_GUARD_SOURCE, {
        "table": "dayu_platform.quant_decision_batches", "trigger": "tr_q013_storage_v1",
    }).one()
    assert row[:3] == ("O", 27, "guard_q013_storage_v1")
    assert sha256(row[3].encode()).hexdigest() == batch_guard._BODY_SHA256
    assert row[4:] == (True, "dayu_platform_function_owner", [])


def _assert_reviewer_identity(conn: Connection, role: str) -> str:
    """验证当前连接来自独立继承型审批登录，返回登录名。身份或角色异常时失败。"""
    login, role_name, inherited, app, publisher, isolation = conn.execute(text("""
        SELECT session_user,current_user,pg_catalog.pg_has_role(session_user,:role,'USAGE'),
               pg_catalog.pg_has_role(session_user,'dayu_platform_app','MEMBER'),
               pg_catalog.pg_has_role(session_user,'dayu_platform_system_executor','MEMBER'),
               pg_catalog.current_setting('transaction_isolation')
    """), {"role": role}).one()
    assert isinstance(login, str) and login == role_name and login != "postgres"
    assert (inherited, app, publisher, isolation) == (True, False, False, "read committed")
    return login


def _produce_policy(
    admin: Engine, cold: Engine, tenant: UUID, cutoff: datetime, monkeypatch: pytest.MonkeyPatch,
) -> tuple[Row, UUID, UUID]:
    """用 Genesis8 和独立 O02/O08 登录产生已封存原生策略，返回策略、证券及窗口。源或权限失配时失败。"""
    window = uuid4()
    genesis = publish_buy_genesis_profile(
        admin, tenant, as_of_at=cutoff, execution_window_id=window,
        window_start=cutoff - timedelta(seconds=1), window_end=cutoff + timedelta(seconds=1),
    )
    policy_id = uuid4()
    scope: Row = {**genesis.scope, "policy_snapshot_id": policy_id, "policy_snapshot_version": 1}
    securities = sorted(uuid4() for _ in range(3))
    weights = tuple(zip(securities, (400_000, 100_000, 500_000), strict=True))
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        origin_sha = conn.execute(o08._CAPTURE, scope).scalar_one()
        refs = conn.execute(o08._ORIGINS, scope).scalars().all()
        assert refs == list(genesis.refs) and len(refs) == 8
        opens = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
        plan = plan_o08_policy_artifacts(
            conn, genesis.policy_bytes, refs, tenant_id=tenant, policy_snapshot_id=policy_id,
            market_opens=(opens, opens + timedelta(days=1)), security_weights=weights,
        )
    intake = {**scope, **o02_intake_parameters(plan, uuid4())}
    with monkeypatch.context() as patch:
        patch.setattr(reviewers, "_ROLE", o02._INTAKE_REVIEWER)
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
            intake_login = _assert_reviewer_identity(conn, o02._INTAKE_REVIEWER)
            v6._tenant(conn, intake)
            assert conn.execute(o02._INTAKE, intake).rowcount == 1
    with cold.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, intake)
        assert conn.execute(o02._INTAKE_IDENTITY, intake).scalar_one() == intake["intake_sha256"]

    locator = {**scope, **o08._artifact_locator(plan.aggregate)}
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, o02._PUBLISH, intake, "25001", "STAGED_O02_O08_REQUIRES_READ_COMMITTED")
        v6._assert_rejected(executor, o02._PUBLISH, {**intake, "tenant_id": uuid4()}, "42501",
                            "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        assert o02._observe(cold, plan, intake) == ([], 0)
        with executor.begin() as conn:
            assert conn.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "read committed"
            published = o02._execute_publication(conn, intake, (8, 16, 0))
        rows, receipt_count = o02._observe(cold, plan, intake)
        assert receipt_count == 1 and len(published) == len(rows) == 8
        assert {row["artifact_id"]: row for row in rows} == {row["artifact_id"]: row for row in published}
        for source, stored in zip(plan.planned_rows, published, strict=True):
            assert isinstance(sealed := stored["sealed_at"], datetime)
            assert stored == {**source, "sealed_at": sealed}
            assert (stored["state"], stored["row_version"]) == ("SEALED", 2)
            assert isinstance(receipt := stored["producer_receipt_bytes"], bytes)
            assert sha256(receipt).hexdigest() == stored["producer_receipt_sha256"]
        with executor.begin() as conn:
            assert o02._execute_publication(conn, intake, (0, 0, 0)) == published
        assert o02._observe(cold, plan, intake) == (rows, receipt_count)

        v6._assert_rejected(rr, o08._SEAL, locator, "55000", "STAGED_O08_POLICY_SOURCE_APPROVAL_UNAVAILABLE")
        assert o08._read_committed(cold, locator)[0] is None
        with monkeypatch.context() as patch:
            patch.setattr(reviewers, "_ROLE", o08._REVIEWER)
            with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
                seal_login = _assert_reviewer_identity(conn, o08._REVIEWER)
                assert seal_login != intake_login and seal_login != executor.url.username
                v6._tenant(conn, locator)
                assert conn.execute(o08._APPROVE, plan.approval).rowcount == 1
        v6._assert_rejected(executor, o08._SEAL, locator, "25001", "STAGED_O08_POLICY_SEAL_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, o08._SEAL, {**locator, "tenant_id": uuid4()}, "42501",
                            "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with rr.begin() as conn:
            assert conn.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "repeatable read"
            v6._tenant(conn, locator)
            policy = dict(conn.execute(o08._SEAL, locator).mappings().one())
        before = o08._read_committed(cold, locator)
        assert before[:2] == (policy, origin_sha)
        with cold.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(conn, locator)
            seal = conn.execute(o08._RECEIPT, locator).mappings().one()
            aggregate = published[-1]
            assert (seal["aggregate_artifact_id"], seal["aggregate_artifact_version"],
                    seal["aggregate_content_sha256"], seal["aggregate_receipt_sha256"]) == (
                aggregate["artifact_id"], aggregate["artifact_version"], aggregate["artifact_content_sha256"],
                aggregate["producer_receipt_sha256"],
            )
            assert (seal["policy_snapshot_sha256"], seal["genesis_origin_sha256"]) == (
                policy["policy_snapshot_sha256"], origin_sha,
            )
        with rr.begin() as conn:
            v6._tenant(conn, locator)
            assert dict(conn.execute(o08._SEAL, locator).mappings().one()) == policy
        assert o08._read_committed(cold, locator) == before
    assert policy["policy_bytes"] == plan.policy_bytes
    assert (policy["state"], policy["row_version"], policy["currency"]) == ("SEALED", 1, "USD")
    return policy, plan.security_id, window


def _stage_c13(admin: Engine, cold: Engine, policy: Row, security: UUID, window: UUID) -> None:
    """用已封存策略构造合成 Q11–Q14，核验相位守卫、父键、版本及双根。数据库拒绝或失配时失败。"""
    population = plan_native_buy_population()
    arms: tuple[Row, ...] = tuple({
        **phase._arm({}), "arm_code": code, "cost_allocation_weight_ppm": 1_000_000 if code == "Q0" else 0,
    } for code in population.slot_sha256)
    experiment, unit = attach_native_buy_policy_parents(
        admin, policy, security, population=population, planned_arms=arms,
    )
    assert isinstance(tenant := policy["tenant_id"], UUID)
    assert experiment["state"] == "RUNNING"
    unit_key = {key: unit[key] for key in phase._UNIT_KEY}
    scope: Row = {**unit_key, "execution_window_id": window}
    tenant_scope: Row = {"tenant": tenant}
    with admin.begin() as conn:
        v6._tenant(conn, tenant_scope)
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        slots: list[Row] = []
        for arm in arms:
            assert isinstance(code := arm["arm_code"], str)
            slots.append({
                **scope, "arm_id": arm["arm_id"], "arm_code": code, "decision_slot_id": uuid4(),
                "slot_policy_sha256": phase._named_digest(f"o16-p1-{code}-slot-policy"),
                "slot_sha256": population.slot_sha256[code], "created_at": stamp,
            })
        next_arm = {**{key: experiment[key] for key in phase._EXPERIMENT_KEY}, **phase._arm({})}
        with pytest.raises(DBAPIError) as arm_error, conn.begin_nested():
            phase._insert(conn, phase._ARMS, next_arm)
        phase._assert_check(arm_error.value, "QUANT_PARENT_PHASE_INVALID")
        with pytest.raises(DBAPIError) as slot_error, conn.begin_nested():
            phase._insert(conn, phase._SLOTS, slots[0])
        phase._assert_check(slot_error.value, "QUANT_PARENT_PHASE_INVALID")
        phase._seed_unit_eligibility(conn, unit, "ELIGIBLE")
        for slot in slots:
            phase._insert(conn, phase._SLOTS, slot)
        before = batch_guard.population._read_batch_projection(conn, unit)
        assert (before["input_state"], before["input_row_version"]) == ("MATERIALIZING", 0)
        batch_guard._assert_projection_rejected(conn, before, {**batch_guard._COMPLETE, "input_row_version": 2})
        after = o11._complete_inputs(conn, unit)
        with pytest.raises(DBAPIError) as closed_error, conn.begin_nested():
            phase._insert(conn, phase._SLOTS, {**slots[0], "decision_slot_id": uuid4()})
        phase._assert_check(closed_error.value, "QUANT_PARENT_PHASE_INVALID")
        with pytest.raises(DBAPIError) as unit_error, conn.begin_nested():
            phase._insert(conn, phase._UNITS, {**unit, "unit_id": uuid4()})
        phase._assert_check(unit_error.value, "QUANT_PARENT_PHASE_INVALID")
    with cold.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        v6._tenant(conn, tenant_scope)
        assert batch_guard.population._read_batch_projection(conn, unit) == after
        assert (after["input_state"], after["input_row_version"]) == ("INPUT_COMPLETE", 1)
        match = " AND ".join(f"{name}=:{name}" for name in phase._UNIT_KEY)
        retained = conn.execute(text(f"""
            SELECT unit_ordinal,unit_sha256,unit_state,eligibility_result,row_version
            FROM dayu_platform.quant_experiment_units WHERE {match}
        """), unit_key).one()
        assert retained == (0, population.unit_sha256, "ELIGIBLE", "ELIGIBLE", 1)
        actual_slots = conn.execute(text(f"""
            SELECT arm_code,arm_id,decision_slot_id,slot_sha256 FROM dayu_platform.quant_decision_slots
            WHERE {match} ORDER BY arm_code
        """), unit_key).all()
        slot_digest_by_arm = {row.arm_code: row.slot_sha256 for row in actual_slots}
        units: list[JsonValue] = [[retained.unit_ordinal, retained.unit_sha256]]
        slot_members: list[JsonValue] = [[arm, slot_digest_by_arm[arm]] for arm in o11._ARMS]
        assert after["unit_manifest_root_sha256"] == codec._domain_hash(o11._UNIT_DOMAIN, codec._canonical(units))
        assert after["slot_manifest_root_sha256"] == codec._domain_hash(o11._SLOT_DOMAIN, codec._canonical(slot_members))
        assert [tuple(row) for row in actual_slots] == sorted(
            tuple(slot[key] for key in ("arm_code", "arm_id", "decision_slot_id", "slot_sha256")) for slot in slots
        )


def test_shadow_o16_prerequisite_cli_installs_original_producers_and_c13(
    empty_research_pg: tuple[research.PlatformCluster, Engine, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在一次性 PG16.14 执行两个真实安装命令并读回前驱，不启动投资 Worker。安装或业务断言失配时失败。"""
    _, admin, database = empty_research_pg
    archive = research._archive_root()
    cold = create_engine(admin.url, poolclass=NullPool, hide_parameters=True)
    try:
        refused = _launch(admin, database, archive)
        assert refused.returncode != 0 and _INSTALL_LABEL not in refused.stdout
        with cold.begin() as conn:
            assert not _schemas(conn)
        original = research._run_installer(admin, database, archive)
        assert original.returncode == 0 and original.stdout == _RESEARCH_INSTALL_OUTPUT
        with cold.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            original_catalog = _preserved_research_catalog(conn)
            policy_relation, enabled, forced = conn.execute(_Q09_RLS).one()
            assert isinstance(policy_relation, int) and (enabled, forced) == (True, True)
            assert not _schemas(conn)

        with admin.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA dayu_o08_stage")
        partial = _launch(admin, database, archive)
        assert partial.returncode != 0 and _INSTALL_LABEL not in partial.stdout
        with cold.begin() as conn:
            assert _schemas(conn) == (_INSTALL_SCHEMA,)
            assert _preserved_research_catalog(conn) == original_catalog
        with admin.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA dayu_o08_stage")

        for index, signature in enumerate(_SOURCE_SIGNATURES[:2]):
            with admin.begin() as conn:
                conn.exec_driver_sql(f"ALTER FUNCTION {signature} SET search_path TO public")
            drifted = _launch(admin, database, archive)
            assert drifted.returncode != 0 and _INSTALL_LABEL not in drifted.stdout
            with cold.begin() as conn:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                assert not _schemas(conn)
                current = tuple(conn.execute(_PLATFORM_SOURCE, {"signature": signature}).one())
                prior = original_catalog[1][index]
                assert current[:4] == prior[:4] and "search_path=public" in tuple(current[4])
            with admin.begin() as conn:
                conn.exec_driver_sql(f"ALTER FUNCTION {signature} SET search_path TO pg_catalog,dayu_platform")
            with cold.begin() as conn:
                assert _preserved_research_catalog(conn) == original_catalog

        with admin.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_policy_snapshots DISABLE ROW LEVEL SECURITY")
        drifted_rls = _launch(admin, database, archive)
        assert drifted_rls.returncode != 0 and _INSTALL_LABEL not in drifted_rls.stdout
        with cold.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert conn.execute(_Q09_RLS).one() == (policy_relation, False, True)
            assert not _schemas(conn) and _preserved_research_catalog(conn) == original_catalog
        with admin.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_policy_snapshots ENABLE ROW LEVEL SECURITY")
        with cold.begin() as conn:
            assert conn.execute(_Q09_RLS).one() == (policy_relation, True, True)

        with admin.begin() as holder:
            migration_lock = acquire_migration_lock(holder)
            overlap = _launch(admin, database, archive)
            assert overlap.returncode != 0 and _INSTALL_LABEL not in overlap.stdout
            assert_migration_lock(holder, migration_lock)
            with cold.begin() as conn:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                assert not _schemas(conn) and _preserved_research_catalog(conn) == original_catalog
                assert conn.execute(_Q09_RLS).one() == (policy_relation, True, True)

        installation = _checked_install_stdout(_launch(admin, database, archive))
        with cold.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert _schemas(conn) == tuple(sorted(_SCOPE_NAMES))
            assert _preserved_research_catalog(conn) == original_catalog
            _assert_c13_catalog(conn)
            for table, trigger, events in (
                ("quant_artifacts", "tr_q002_storage_v1", 27),
                ("quant_evidence_bundles", "tr_q007_storage_v1", 27),
                ("quant_evidence_bundle_items", "tr_q008_parent_phase_v1", 7),
                ("quant_evidence_bundle_items", "tr_q008_storage_v1", 27),
            ):
                row = conn.execute(_GUARD_SOURCE, {"table": f"dayu_platform.{table}", "trigger": trigger}).one()
                assert row[:3] == ("A", events, trigger.replace("tr_", "guard_", 1))
                assert row[4:] == (True, "dayu_platform_function_owner", [])
            marker = conn.execute(_MARKER_SQL).scalar_one()
            assert isinstance(marker, str) and marker.startswith(f"DAYU_SHADOW_O16_PREREQUISITES_V1:{installation}:")
            assert conn.exec_driver_sql("""
                SELECT count(*) FROM pg_catalog.pg_proc
                WHERE pronamespace='dayu_platform'::regnamespace AND strpos(proname::text,'o16') > 0
                  AND strpos(proname::text,'baseline') > 0
            """).scalar_one() == 0
        membership = {"member": _UNAUTHORIZED_MEMBER, "role": _O02_WRITER}
        with admin.begin() as conn:
            assert conn.execute(_O02_WRITER_MEMBER_SQL, membership).scalar_one() is False
            conn.exec_driver_sql(f"GRANT {_O02_WRITER} TO {_UNAUTHORIZED_MEMBER} WITH INHERIT TRUE, SET FALSE")
        unauthorized = _launch(admin, database, archive)
        assert unauthorized.returncode != 0 and _INSTALL_LABEL not in unauthorized.stdout
        with cold.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert conn.execute(_O02_WRITER_MEMBER_SQL, membership).scalar_one() is True
            assert conn.execute(_MARKER_SQL).scalar_one() == marker
            assert _preserved_research_catalog(conn) == original_catalog
        with admin.begin() as conn:
            conn.exec_driver_sql(f"REVOKE {_O02_WRITER} FROM {_UNAUTHORIZED_MEMBER}")
        assert _checked_install_stdout(_launch(admin, database, archive)) == installation
        tenant = uuid4()
        with admin.begin() as conn:
            conn.execute(text("""
                INSERT INTO dayu_platform.organizations(id,slug,display_name,status)
                VALUES (:tenant,:slug,'Synthetic O16 prerequisite','active')
            """), {"tenant": tenant, "slug": f"o16-p1-{tenant.hex}"})
            now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        cutoff = now.astimezone(timezone.utc).replace(microsecond=0) - timedelta(seconds=2)
        policy, security, window = _produce_policy(admin, cold, tenant, cutoff, monkeypatch)
        _stage_c13(admin, cold, policy, security, window)
    finally:
        cold.dispose()
