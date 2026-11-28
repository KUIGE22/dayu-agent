"""在原生 BUY 鉴权入口验收受审部署身份。"""

import pytest
from sqlalchemy import Connection, Engine, text

from tests.integration.investment import test_b0_buy_admission_write as writer
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_SQL = writer._PLAN / "buy-admission-deployment-pin.sql"
_SQL_SHA = "84ea0b25daab6db4bf05d8265f828cd100f37b6ae7bc5e5dbef40d1b9f780d27"
_BODY_SHA = "11929544f27bf6f21cabe06c7926109f28b272c507ca3a091d130a4388474290"
_INVALID = "SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID"
_EXECUTE = "dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)"
_GATE = "dayu_shadow_execution._assert_deployed_buy_producer_v1(uuid,uuid)"
_PRODUCER = "dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)"
_ORDER_PLAN = "dayu_shadow_execution._plan_buy_admission_order_id_v1(character)"


def _source(conn: Connection, signature: str) -> tuple[str, str]:
    """读取精确函数定义及函数体。签名缺失或不唯一时传播查询异常。"""
    return (
        conn.execute(
            text("""
        SELECT pg_catalog.pg_get_functiondef(p.oid),p.prosrc
        FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
    """),
            {"signature": signature},
        )
        .tuples()
        .one()
    )


def test_admission_execute_verifies_request_body_and_actual_catalog(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证生产者及依赖漂移拒绝写入，并验证已登记版本的原生首写与重放。"""
    admin, app = shadow_v6_candidate_pg
    writer._install(admin)
    with admin.begin() as conn:
        metadata = text("""
            SELECT pg_catalog.to_jsonb(p)-'prosrc' FROM pg_catalog.pg_proc p
            WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """)
        before = conn.execute(metadata, {"signature": _EXECUTE}).scalar_one()
        conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(metadata, {"signature": _EXECUTE}).scalar_one() == before
        assert not conn.execute(
            text("""
            SELECT pg_catalog.has_function_privilege('dayu_platform_app',:signature,'EXECUTE')
        """),
            {"signature": _GATE},
        ).scalar_one()

    monkeypatch.setattr(config, "_BODY", _BODY_SHA)
    claim, _, _ = locked._issued_locked_capture(admin, app)
    before_write = writer._snapshot(admin)
    for signature in (_PRODUCER, _ORDER_PLAN):
        with admin.begin() as conn:
            original, body = _source(conn, signature)
            assert original.count(body) == 1
            changed = original.replace(body, body + "\n-- synthetic catalog drift\n")
            conn.exec_driver_sql(changed, execution_options=archive._NO_PARAMETERS)
        v6._assert_rejected(app, writer._CALL, claim, "55000", _INVALID)
        assert writer._snapshot(admin) == before_write
        with admin.begin() as conn:
            conn.exec_driver_sql(original, execution_options=archive._NO_PARAMETERS)

    with app.begin() as conn:
        v6._tenant(conn, claim)
        result = conn.execute(writer._CALL, claim).scalar_one()
        assert isinstance(result, dict) and result["replayed"] is False
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(writer._CALL, claim).scalar_one() == {**result, "replayed": True}


def test_admission_execute_rejects_approved_but_unregistered_config_body(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证已审批但未登记的代码摘要在原入口拒绝写入。"""
    admin, app = shadow_v6_candidate_pg
    writer._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
    claim, _, _ = locked._issued_locked_capture(admin, app)
    before = writer._snapshot(admin)
    v6._assert_rejected(app, writer._CALL, claim, "55000", _INVALID)
    assert writer._snapshot(admin) == before
