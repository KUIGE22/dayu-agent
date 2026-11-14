"""在隔离 PostgreSQL 核对应用身份不能转为真人会话权威。"""

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_human_review_action as action
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration
_PATH = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-session-provenance.sql"
_PIN = "c4e7254e4f6515983edc8b1b536f01883578a4168f4c16cf3746b4b66b10ec7d"
_ENTRY = "_require_human_brief_session_v1"
_REQUIRE = text(f"""
    SELECT dayu_shadow_execution.{_ENTRY}(:tenant,:operation,:brief,CAST(:version AS bigint),:digest)
""")
_ACTION_COUNT = text(f"SELECT count(*) FROM {action._ACTION}")
_ACTION_ACTOR = text(f"SELECT actor_id,token_id FROM {action._ACTION} WHERE (tenant_id,operation_id)=(:tenant,:operation)")
_Q60_COUNT = text("SELECT count(*) FROM dayu_platform.human_decision_briefs")


def test_valid_bearer_has_no_human_session_authority(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """参数为隔离管理员和应用引擎。无返回值，鉴权、ACL 或副作用失配时抛出断言。"""
    admin, app = shadow_v6_pg
    tenant = uuid4()
    with admin.begin() as conn:
        review._install_review(conn)
        conn.exec_driver_sql(codec._pinned(_PATH, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
            VALUES (:tenant,:slug,'Synthetic session provenance','active')
        """), {"tenant": tenant, "slug": f"synthetic-human-session-{tenant.hex}"})
        v6._tenant(conn, {"tenant": tenant})
        keys, _ = review._review_actor(conn, tenant)
    sealed, _ = action._seed_targets(admin, tenant)
    request = {**keys, "brief": uuid4(), "version": 1, "digest": "a" * 64}
    v6._assert_rejected(app, _REQUIRE, request, "42501", f"permission denied for function {_ENTRY}")

    # 独立动作确认只证明有效用户、令牌和 RBAC，不能填入未签发的会话。
    with app.begin() as conn:
        v6._tenant(conn, request)
        assert conn.execute(action._RECORD, {**keys, **sealed}).scalar_one()
    with admin.begin() as conn:
        v6._tenant(conn, request)
        assert conn.execute(_ACTION_COUNT).scalar_one() == 1
        assert conn.execute(_ACTION_ACTOR, request).one() == (keys["actor"], keys["token"])
        assert conn.execute(_Q60_COUNT).scalar_one() == 0
        assert conn.execute(text("""
            SELECT array_agg(g::text ORDER BY g::text)
            FROM unnest(ARRAY['dayu_platform_app','dayu_platform_audit','dayu_platform_system_executor']) g
            WHERE has_function_privilege(g,
                'dayu_shadow_execution._require_human_brief_session_v1(uuid,uuid,uuid,bigint,text)','EXECUTE')
        """)).scalar_one() is None
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        for changes, code, message in (
            ({}, "55000", "HUMAN_SESSION_AUTHORITY_UNAVAILABLE"),
            ({"digest": "x" * 64}, "22023", "HUMAN_SESSION_ACTION_LOCATOR_INVALID"),
            ({"tenant": uuid4()}, "42501", "SHADOW_AUTHORIZATION_DENIED"),
        ):
            with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                conn.execute(_REQUIRE, {**request, **changes}).one()
            runtime._assert_rejection(denied.value, code, message)
        conn.exec_driver_sql("RESET ROLE")
        assert conn.execute(_ACTION_COUNT).scalar_one() == 1
        assert conn.execute(_Q60_COUNT).scalar_one() == 0
