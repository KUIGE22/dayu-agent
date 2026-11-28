"""在受保护的 BUY 数据库验证原生 O08 作为首次 Q10 和 Q12 的持久父行。"""

from base64 import b64decode
from json import loads
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_genesis8_q09 as genesis
from tests.integration.investment import test_b0_human_brief_external_gate as reviewers
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment import test_b0_staged_o08_policy_seal as o08
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_genesis8_coinstall import (
    GENESIS_VERIFY_SHA256,
    install_genesis8_for_protected_buy,
)
from tests.integration.investment.o08_native_buy_policy_parents import attach_native_buy_policy_parents
from tests.integration.investment.o08_policy_artifact_fixture import (
    o02_intake_parameters,
    plan_o08_policy_artifacts,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ROUTINES = text("""
    SELECT p.oid::bigint, to_jsonb(p)::text
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname IN ('dayu_platform','dayu_shadow_execution')
    ORDER BY p.oid
""")
_OLD_WORKER = "synthetic-buy-o08-coinstall"
_VERIFY_BUY = text("SELECT dayu_shadow_execution._verify_buy_combined_deployment_v1()")
_OLD_PROFILE = text("""
    SELECT dayu_platform.profile_pg_retained_target_v1(CAST(:component AS json))
""")
_MATCH = text("""
    SELECT dayu_platform._m1_new_policy_semantic_match_candidate_v1(
        :tenant_id,:policy_snapshot_id,:policy_snapshot_version,CAST(:components AS bytea[]),:policy_bytes)
""")
_COMPONENTS = text("""
    SELECT ARRAY(
        SELECT a.inline_bytes FROM unnest(origin.component_artifacts) WITH ORDINALITY a ORDER BY a.ordinality
    )
    FROM dayu_o08_stage.genesis_origin_v1 origin
    WHERE (tenant_id,deployment_id,manifest_version,producer_id,profile_name,profile_version)
        =(:tenant_id,:deployment_id,:manifest_version,:genesis_producer_id,:profile_name,:profile_version)
""")
_POLICY_KEY = ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")


def _protected_routines(conn: Connection) -> dict[int, str]:
    """参数为同一隔离数据库事务。返回原函数的完整目录元组，字段类型异常时抛断言。"""
    routines: dict[int, str] = {}
    for oid, fingerprint in conn.execute(_ROUTINES):
        assert isinstance(oid, int) and isinstance(fingerprint, str)
        routines[oid] = fingerprint
    assert routines
    return routines


def _publish_original_genesis(admin: Engine) -> None:
    """参数为已安装原注册和发布入口的引擎。提交八件原生 Q02，任一步失败时传播数据库异常。"""
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        genesis._execute_frozen(
            conn,
            genesis._BEGIN,
            genesis._CONTEXT,
            genesis._REGISTER,
            genesis._PUBLISH,
            genesis._COMMIT,
        )
        # 原归档用临时表见证同一 backend。O08 安装要求新后端从未创建临时 schema。
        conn.invalidate()


def test_protected_buy_first_q10_q12_use_native_o08(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在同一数据库验证受保护目录、原生来源、不可变策略和两级外键，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    buy._install(admin)
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        genesis._execute_frozen(conn, genesis._INSTALLS[-1])
    with monkeypatch.context() as patch:
        patch.setattr(buy.config, "_BODY", buy.deployment._BODY_SHA)
        old_request, _, _ = buy.locked._issued_locked_capture(admin, app, issue_only=True)
    with admin.begin() as conn:
        assert conn.execute(_VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        protected = _protected_routines(conn)
        install_genesis8_for_protected_buy(conn)

    _publish_original_genesis(admin)
    vectors = loads(archive._archived_sql(f"{full34._VECTORS}/vectors.json", full34._VECTOR_SHA))
    tenant = UUID(vectors["tenant_id"])
    scope: Row = {
        **genesis._REGISTRATION,
        "tenant": tenant,
        "genesis_producer_id": genesis._REGISTRATION["producer_id"],
        "policy_snapshot_id": UUID(vectors["policy_snapshot_id"]),
        "policy_snapshot_version": vectors["policy_snapshot_version"],
    }
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        o02._install(conn, genesis_verifier_sha=GENESIS_VERIFY_SHA256)
        installed = _protected_routines(conn)
        assert all(installed.get(oid) == value for oid, value in protected.items())
        origin_sha = conn.execute(o08._CAPTURE, scope).scalar_one()
        refs = conn.execute(o08._ORIGINS, scope).scalars().all()
        assert len(refs) == 8
        policy_version = scope["policy_snapshot_version"]
        policy_id = scope["policy_snapshot_id"]
        assert type(policy_version) is int and isinstance(policy_id, UUID)
        plan = plan_o08_policy_artifacts(
            conn,
            b64decode(vectors["policy_bytes_base64"], validate=True),
            refs,
            tenant_id=tenant,
            policy_snapshot_id=policy_id,
            policy_snapshot_version=policy_version,
        )
    old_tenant = old_request["tenant"]
    assert isinstance(old_tenant, UUID)
    worker_scope = Principal(tenant_id=TenantId(str(old_tenant)), user_id=_OLD_WORKER).to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    claim = store.claim(worker_scope, _OLD_WORKER)
    assert claim is not None and claim.job_id == old_request["job"] and claim.descriptor == v6._DESCRIPTOR
    old_claim: Row = {
        **old_request, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
    }
    with app.begin() as conn:
        v6._tenant(conn, old_claim)
        old_result = conn.execute(buy.admission._CALL, old_claim).scalar_one()
    assert old_result["replayed"] is False
    assert len(old_result["effects"]) == len(old_result["transactions"]) == 1
    old_ledger = buy.fill._snapshot(admin)
    with app.begin() as conn:
        v6._tenant(conn, old_claim)
        assert conn.execute(buy.admission._CALL, old_claim).scalar_one() == {**old_result, "replayed": True}
    assert buy.fill._snapshot(admin) == old_ledger

    v6._assert_rejected(
        admin,
        _OLD_PROFILE,
        {**scope, "component": codec._canonical(refs[0]).decode()},
        "23514",
        "PG_RETAINED_RESOURCE_CLOSURE_INVALID",
    )

    intake = {**scope, **o02_intake_parameters(plan, uuid4())}
    with monkeypatch.context() as patch:
        patch.setattr(reviewers, "_ROLE", o02._INTAKE_REVIEWER)
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
            v6._tenant(conn, intake)
            assert conn.execute(o02._INTAKE, intake).rowcount == 1
    assert o02._observe(admin, plan, intake) == ([], 0)
    with system.staged_system_engine(admin) as executor, executor.begin() as conn:
        published = o02._execute_publication(conn, intake, (6, 12, 0))
    assert len(published) == 6
    policy_scope = {**scope, **o08._artifact_locator(plan.aggregate)}
    with monkeypatch.context() as patch:
        patch.setattr(reviewers, "_ROLE", o08._REVIEWER)
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
            v6._tenant(conn, policy_scope)
            assert conn.execute(o08._APPROVE, plan.approval).rowcount == 1
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, policy_scope)
            policy = dict(conn.execute(o08._SEAL, policy_scope).mappings().one())
    physical = o08._read_committed(admin, policy_scope)
    assert physical[:2] == (policy, origin_sha)
    assert policy["policy_snapshot_sha256"] == vectors["expected_policy_semantic_digest"]
    assert (policy["state"], policy["row_version"]) == ("SEALED", 1)
    with pytest.raises(DBAPIError) as ordinary_denied, admin.begin() as conn:
        v6._tenant(conn, policy_scope)
        conn.execute(full34._ORIGINAL_EXTRACT, policy).all()
    v6.runtime._assert_rejection(ordinary_denied.value, "23514", "PG_RETAINED_RESOURCE_CLOSURE_INVALID")
    assert isinstance(ordinary_denied.value.orig, CheckViolation)
    context = ordinary_denied.value.orig.diag.context
    assert isinstance(context, str) and "check_pg_retained_nested_closed_document_v1" in context
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        components = conn.execute(_COMPONENTS, scope).scalar_one()
        assert len(components) == 8
        fee = loads(components[1])
        fee["values"]["slippage_ppm"] += 1
        mismatched = [components[0], codec._canonical(fee), *components[2:]]
        with pytest.raises(DBAPIError) as mismatch, conn.begin_nested():
            conn.execute(_MATCH, {**policy, "components": mismatched}).one()
        v6.runtime._assert_rejection(mismatch.value, "23514", "M1_NEW_POLICY_SEMANTIC_CANDIDATE_INVALID")
    experiment, unit = attach_native_buy_policy_parents(admin, policy, plan.security_id)
    assert all(experiment[key] == unit[key] == policy[key] for key in _POLICY_KEY)
    assert o08._read_committed(admin, policy_scope) == physical
    with admin.begin() as conn:
        observed = _protected_routines(conn)
        assert all(observed.get(oid) == value for oid, value in protected.items())
        assert conn.execute(_VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
