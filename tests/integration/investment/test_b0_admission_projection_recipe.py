"""在原 P1 物理结构上验证冻结的 ADMISSION 现金投影函数。"""

from json import loads

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import admission_projection_recipe as recipe
from tests.integration.investment import o15_admission_history as admission
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg

pytestmark = pytest.mark.integration

_SCHEMA = recipe._SCHEMA
_CASH = recipe._CASH
_NON_OWNERS = ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor")
_EXPAND = text(f"""
    SELECT to_jsonb((result.cash_after)[1])=CAST(:actual_cash AS jsonb),
           result.lot_after=ARRAY[l], result.cash_after_bytes, result.lot_after_bytes
    {recipe._DETACHED_INPUTS}
    CROSS JOIN LATERAL {_SCHEMA}._admission_recipe_expand_v1({recipe._ARGS}) result
    WHERE {recipe._LOT_WHERE}
""")
_STATS = """
    SELECT coalesce(sum(n_tup_ins),0), coalesce(sum(n_tup_upd),0), coalesce(sum(n_tup_del),0)
    FROM pg_catalog.pg_stat_xact_all_tables WHERE schemaname='dayu_platform'
"""


def _assert_owner_acl(conn: Connection) -> None:
    """参数为隔离连接，核对三类调用方均无实际权限，并验证真实调用拒绝。"""
    assert set(conn.exec_driver_sql(f"""
        SELECT p.proname::text, owner.rolname::text, p.prosecdef, p.provolatile::text
        FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles owner ON p.proowner=owner.oid
        WHERE p.pronamespace='{_SCHEMA}'::regnamespace
    """).tuples()) == {
        (name, recipe._OWNER, True, "s") for name in (
            "_admission_q016_projection_v1", "_admission_recipe_roots_v1",
            "_admission_recipe_expand_v1", "_admission_recipe_assert_actual_v1",
        )
    }
    assert conn.exec_driver_sql(f"""
        SELECT count(*) FROM pg_catalog.pg_proc p,
             LATERAL pg_catalog.aclexplode(coalesce(p.proacl, pg_catalog.acldefault('f',p.proowner))) a
        WHERE p.pronamespace='{_SCHEMA}'::regnamespace AND a.grantee<>p.proowner
    """).scalar_one() == 0
    for role in _NON_OWNERS:
        assert conn.exec_driver_sql(f"""
            SELECT NOT pg_catalog.has_schema_privilege('{role}', n.oid, 'USAGE')
              AND NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_proc p
                WHERE p.pronamespace=n.oid AND pg_catalog.has_function_privilege('{role}', p.oid, 'EXECUTE')
              ) AND NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_type t
                WHERE t.typnamespace=n.oid AND pg_catalog.has_type_privilege('{role}', t.oid, 'USAGE')
              )
            FROM pg_catalog.pg_namespace n WHERE n.nspname='{_SCHEMA}'
        """).scalar_one() is True
        with pytest.raises(DBAPIError) as error, conn.begin_nested():
            conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
            conn.exec_driver_sql(f"SELECT {_SCHEMA}._admission_q016_projection_v1(NULL::{_CASH})")
        assert isinstance(error.value.orig, Error)
        assert error.value.orig.sqlstate == "42501"


def _seed(engine: Engine) -> recipe.AdmissionProjection:
    """参数为隔离引擎。构造真实前后像、原 P1 预约父链及原 O14 账本，失败时传播异常。"""
    original, _ = runtime._genesis(engine)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, original["tenant_id"])
        opened, opening_authority = runtime._advance(conn, original, runtime._OPENING)
        lot = runtime._lot(conn, opened)
        risk = physical.seed_risk_chain(conn, opened, lot, side="BUY")
        cash = admission.seed_cash(conn, opened)
        seed_opening_cash_ledger(conn, opening_authority, cash)
        authority = runtime._append(conn, opened, o15._ADMISSION)
        history = admission.seed_admission_history(conn, opened, risk, authority, lot, operation=o15._ADMISSION, cash=cash)
        projection = history.projection
        assert genesis._cas_head(conn, opened, authority) is not None
        assert conn.execute(text("""
            SELECT json_array_length(dayu_platform._ledger_effect_plan_v2(
                :tenant_id, :execution_effect_bundle_id, :effect_bundle_version
            ))
        """), projection.effect).scalar_one() == 1
    return projection


def _assert_root_evidence(case: recipe.AdmissionProjection) -> None:
    """参数为规划及合成前后像，核对四份规范字节和独立摘要，失配时抛断言。"""
    for resource in ("cash", "lot"):
        for stage in ("before", "after"):
            raw = case.roots[f"{resource}_{stage}_bytes"]
            assert isinstance(raw, bytes)
            assert raw == codec._canonical(loads(raw))
            assert codec._domain_hash(f"DAYU_ADMISSION_{resource.upper()}_RECIPE_ROOT_V1", raw) == (
                case.roots[f"{resource}_{stage}_root"]
            )
    cash_before, cash_after = case.roots["cash_before_bytes"], case.roots["cash_after_bytes"]
    assert isinstance(cash_before, bytes) and isinstance(cash_after, bytes)
    before = loads(cash_before)["entries"][0]["projection"]
    after = loads(cash_after)["entries"][0]["projection"]
    assert before == {"kind": "STORED_NATIVE_SHA256", "sha256": loads(case.cash_before)["projection_sha256"]}
    assert after["kind"] == "FULL_NATIVE_RECIPE"
    fields = {field["name"]: field["value"] for field in after["fields"]}
    assert len(fields) == 45 and fields["row_version"] == fields["ledger_cursor"] == 1
    assert fields["balance_minor"] == "1000" and fields["reserved_minor"] == "274"
    ref = fields["last_effect_bundle_sha256"]
    assert (ref["schema"], ref["target_table"], ref["field_path"]) == (
        "investment.current-effect-hash-ref", "Q016", "last_effect_bundle_sha256",
    )


def test_admission_recipe_matches_committed_native_cash_without_writing(normal_settlement_pg: Engine) -> None:
    """参数为独占 PG16。冻结函数核对独立写入的实际 Q16，权限或回读失配时抛异常。"""
    engine = normal_settlement_pg
    with engine.begin() as conn:
        _assert_owner_acl(conn)
    case = _seed(engine)
    _assert_root_evidence(case)
    params = recipe._comparison_args(case)
    engine.dispose()  # 使用未承担夹具写入的新物理连接读取事务统计。

    with engine.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, case.scope["tenant_id"])
        before = o15._snapshot(reader, case.scope)
        actual_cash = reader.execute(recipe._CASH_JSON, case.scope).scalar_one()
        assert tuple(reader.exec_driver_sql(_STATS).one()) == (0, 0, 0)
        assert loads(actual_cash)["projection_sha256"] == case.cash["projection_sha256"]
        recipe.assert_admission_projection_actual(reader, case)
        reader.exec_driver_sql(f"SET LOCAL ROLE {recipe._OWNER}")
        expanded = reader.execute(_EXPAND, {**params, "actual_cash": actual_cash}).one()
        assert tuple(expanded) == (True, True, case.roots["cash_after_bytes"], case.roots["lot_after_bytes"])
        reader.exec_driver_sql("RESET ROLE")
        assert tuple(reader.exec_driver_sql(_STATS).one()) == (0, 0, 0)
        assert o15._snapshot(reader, case.scope) == before

    with engine.connect() as writer:
        transaction = writer.begin()
        phase.snapshots._set_tenant(writer, case.scope["tenant_id"])
        # 金额篡改后重算有效行摘要，原 expected 根依旧能识别持久行偏离。
        changed = dict(writer.execute(text(f"""
            UPDATE {_CASH} SET reserved_minor=reserved_minor+1
            WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id RETURNING *
        """), case.scope).mappings().one())
        for field in ("balance_minor", "reserved_minor"):
            changed[field] = int(changed[field])
        writer.execute(text(f"""
            UPDATE {_CASH} SET projection_sha256=:projection
            WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id
        """), {**case.scope, "projection": recipe.cash_projection(writer, changed)})
        with pytest.raises(DBAPIError) as error, writer.begin_nested():
            recipe.assert_admission_projection_actual(writer, case)
        runtime._assert_rejection(error.value, "23514", "ADMISSION_RECIPE_CONSTRAINT")
        transaction.rollback()
