"""核对候选 O15 到期结算入口的应用角色、签名和终态输出。"""

from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = confirmation._SOURCE.with_name("staged-o15-buy-t1-dispatch.sql")
_SHA = "859c0d50fee4b71f9378c2a9d42c310f3fcd69ab3e528009e9d83d5ee57d4f33"
_SIGNATURE = "dayu_platform.commit_settlement_continuation_v1(uuid,uuid,uuid,bigint,text,uuid,char(64))"
_RESULT_FIELDS = [
    "economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256", "ledger_transaction_id",
    "transaction_fingerprint", "event_ordinal", "event_sha256", "knowledge_commit_ordinal", "knowledge_commit_sha256",
]
_COMMIT = text("""
    SELECT x.* FROM dayu_platform.commit_settlement_continuation_v1(
        :tenant_id,:job_id,:attempt_id,:fence,:raw_lease_token,:obligation_id,
        CAST(:continuation_request_identity_sha256 AS bpchar)
    ) x
""")


def install_staged_o15_dispatch_fixture(admin: Engine) -> None:
    """安装固定候选并比对权限、返回字段以及保留的原结算私有性。"""
    with admin.begin() as conn:
        conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        actual = conn.execute(text("""
            SELECT p.prosecdef,p.provolatile,p.proretset,p.proparallel,pg_catalog.pg_get_userbyid(p.proowner),
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1),
                   p.proargnames[8:16]
            FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"signature": _SIGNATURE}).one()
        assert actual == (True, "v", True, "u", v6._OWNER, ["dayu_platform_app"], _RESULT_FIELDS)
        assert conn.exec_driver_sql("""
            SELECT pg_catalog.has_function_privilege(
                       'dayu_platform_app','dayu_platform._normal_settlement_economic_v1_internal(uuid,uuid)','EXECUTE'),
                   pg_catalog.has_function_privilege(
                       'dayu_platform_system_executor','dayu_platform._normal_settlement_economic_v1_internal(uuid,uuid)','EXECUTE')
        """).one() == (False, False)


def test_staged_o15_dispatch_requires_exact_application_and_claim(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """受保护入口拒绝 SYSTEM、错租户和缺少持久 Job 的尝试。"""
    admin, app = shadow_v6_candidate_pg
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    tenant = uuid4()
    params = {
        "tenant_id": tenant, "job_id": uuid4(), "attempt_id": uuid4(), "fence": 1,
        "raw_lease_token": "c" * 64, "obligation_id": uuid4(), "continuation_request_identity_sha256": "b" * 64,
    }
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        phase.snapshots._set_tenant(conn, uuid4())
        conn.execute(_COMMIT, params)
    runtime._assert_rejection(denied.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
    with pytest.raises(DBAPIError) as absent, app.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        conn.execute(_COMMIT, params)
    runtime._assert_rejection(absent.value, "55000", "SETTLEMENT_CLAIM_LOST")
    with confirmation.staged_system_engine(admin) as system:
        with pytest.raises(DBAPIError) as denied, system.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            conn.execute(_COMMIT, params)
        runtime._assert_rejection(denied.value, "42501", "permission denied for function commit_settlement_continuation_v1")
