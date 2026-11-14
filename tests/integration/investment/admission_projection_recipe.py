"""隔离 PostgreSQL 夹具使用的冻结 ADMISSION 投影入口。"""

from dataclasses import dataclass
from decimal import Decimal
from json import dumps

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

Row = dict[str, SqlScalar]

_SQL = "full88-ADMISSION-recipe-Root-native-runner-v18-stage-20261029/proposed/009_admission_projection_recipe.sql"
_SQL_SHA = "3da889ddc6c14bb058cbaec472c66738254ce20b8dab74309f6f4cb749297757"
_SCHEMA = "dayu_fill_control"
_OWNER = archive._OWNER
_CASH = "dayu_platform.shadow_cash_accounts"
_EFFECT = "dayu_platform.execution_effect_bundles"
_LOT = "dayu_platform.shadow_position_lots"
_RULE = {
    "state_root_mode": "ADMISSION_FULL_PROJECTION_RECIPE_V1",
    "q016_projection_rule": "Q016_V1",
    "q017_projection_rule": "Q017_V1",
    "q018_projection_rule": "Q018_V1",
    "q044_projection_rule": "Q044_V1",
    "producer_contract_version": "ADMISSION_V1",
    "release_key": "fixture-release",
    "manifest_sha256": _SQL_SHA,
}
_ROOT_COLUMNS = {
    "cash_projection_before_root_sha256": "cash_before_root",
    "cash_projection_after_root_sha256": "cash_after_root",
    "lot_projection_before_root_sha256": "lot_before_root",
    "lot_projection_after_root_sha256": "lot_after_root",
}
_FUTURE = (*_ROOT_COLUMNS, "effect_bundle_sha256", "economic_manifest_root_sha256", "economic_commit_sha256")
_ARGS = f"""
    json_populate_record(NULL::{_SCHEMA}.admission_recipe_rule_v1, CAST(:rule AS json)),
    e, ARRAY[json_populate_record(NULL::{_CASH}, CAST(:cash_before AS json))],
    ARRAY[c], ARRAY[json_populate_record(NULL::{_LOT}, CAST(:lot_before AS json))],
    ARRAY[l], ARRAY[c.cash_account_id], ARRAY[]::uuid[]
"""
_DETACHED_INPUTS = f"""
    FROM json_populate_record(NULL::{_EFFECT}, CAST(:effect AS json)) e,
         json_populate_record(NULL::{_CASH}, CAST(:cash_after AS json)) c,
         {_LOT} l
"""
_EFFECT_LOCATION = (
    "decision_batch_id", "decision_batch_version", "decision_batch_sha256",
    "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id",
    "execution_window_id", "effect_kind", "effect_ordinal",
)
_LOT_WHERE = "l.tenant_id=:tenant_id AND l.lot_id=:lot_id"
_ROOTS = text(f"""
    SELECT roots.* {_DETACHED_INPUTS}
    CROSS JOIN LATERAL {_SCHEMA}._admission_recipe_roots_v1({_ARGS}) roots
    WHERE {_LOT_WHERE}
""")
_COMPARE = text(f"""
    SELECT {_SCHEMA}._admission_recipe_assert_actual_v1(
        {_ARGS}, json_populate_record(NULL::{_SCHEMA}.admission_recipe_roots_v1, CAST(:roots AS json))
    )
    FROM {_EFFECT} e, {_CASH} c, {_LOT} l
    WHERE e.tenant_id=:tenant_id AND e.execution_effect_bundle_id=:execution_effect_bundle_id
      AND c.tenant_id=e.tenant_id AND c.cash_account_id=:cash_account_id AND {_LOT_WHERE}
""")
_CASH_ROW = text(f"""
    SELECT c.*, to_jsonb(c)::text AS wire
    FROM {_CASH} c WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id
""")
_LOT_JSON = text(f"SELECT to_jsonb(l)::text FROM {_LOT} l WHERE {_LOT_WHERE}")
_CASH_JSON = text(f"""
    SELECT to_jsonb(c)::text FROM {_CASH} c WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id
""")
_HASH_EFFECT = text("""
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
      convert_to(dayu_platform._economic_q066_hash_json_v1_internal(
        json_populate_record(NULL::dayu_platform.execution_effect_bundles, CAST(:effect AS json))
      ), 'UTF8'))::text
""")


@dataclass(frozen=True, slots=True)
class AdmissionProjection:
    """同次合成 ADMISSION 的原生数据库范围和冻结投影结果。"""

    scope: Row
    cash_before: str
    lot_before: str
    carrier: Row
    effect: Row
    cash: Row
    roots: Row


def cash_projection(conn: Connection, cash: Row) -> str:
    """参数为隔离连接及 Q16，独立用原目录列序重建摘要，形状失配时抛断言。"""
    fields = []
    for name, native_type in conn.exec_driver_sql(f"""
        SELECT attname::text, pg_catalog.format_type(atttypid, atttypmod)
        FROM pg_catalog.pg_attribute
        WHERE attrelid='{_CASH}'::regclass AND attnum>0 AND NOT attisdropped
          AND attname<>'projection_sha256'
        ORDER BY attnum
    """):
        sql_type = native_type.replace("character varying", "varchar").replace("character", "char")
        sql_type = sql_type.replace("timestamp with time zone", "timestamptz")
        value = cash[name]
        encoded = str(value) if sql_type.startswith("numeric") and value is not None else codec._wire_value(value)
        fields.append({"name": name, "sql_type": sql_type, "value": encoded})
    assert len(fields) == 45
    return codec._domain_hash("DAYU_ADMISSION_CASH_FULL_PROJECTION_V1", codec._canonical(fields))


def plan_admission_projection(
    conn: Connection, effect: Row, cash: Row, lot: Row, reserved_minor: int,
) -> AdmissionProjection:
    """参数为真实 Q16/Q17 前像及合成 Q66，计算规划根和待填摘要行，数据库拒绝时传播异常。"""
    cash = dict(conn.execute(_CASH_ROW, cash).mappings().one())
    cash_before = cash.pop("wire")
    lot_before = conn.execute(_LOT_JSON, lot).scalar_one()
    assert isinstance(cash_before, str) and isinstance(lot_before, str)
    for name in ("balance_minor", "reserved_minor"):
        value = cash[name]
        assert isinstance(value, Decimal) and value == value.to_integral_value()
        cash[name] = int(value)
    cursor, version = cash["ledger_cursor"], cash["row_version"]
    assert type(cursor) is int and type(version) is int
    carrier: Row = {
        **cash, **{f"last_{name}": effect[name] for name in _EFFECT_LOCATION},
        "last_effect_bundle_id": effect["execution_effect_bundle_id"],
        "last_effect_bundle_version": effect["effect_bundle_version"], "last_effect_bundle_sha256": None,
        "reserved_minor": reserved_minor, "ledger_cursor": cursor + 1, "row_version": version + 1,
        "projection_sha256": None,
    }
    conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
    roots = dict(conn.execute(_ROOTS, {
        **lot, "rule": dumps(_RULE), "cash_before": cash_before, "lot_before": lot_before,
        "cash_after": _row_json(carrier),
        "effect": _row_json({**effect, **dict.fromkeys(_FUTURE)}),
    }).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    effect = {**effect, **{field: roots[root] for field, root in _ROOT_COLUMNS.items()},
              "effect_bundle_sha256": roots["effect_sha256"]}
    assert conn.execute(_HASH_EFFECT, {"effect": _row_json(effect)}).scalar_one() == roots["effect_sha256"]
    actual_cash = {**carrier, "last_effect_bundle_sha256": effect["effect_bundle_sha256"]}
    actual_cash["projection_sha256"] = cash_projection(conn, actual_cash)
    scope = {
        "tenant_id": cash["tenant_id"], "cash_account_id": cash["cash_account_id"],
        "lot_id": lot["lot_id"], "execution_effect_bundle_id": effect["execution_effect_bundle_id"],
    }
    return AdmissionProjection(scope, cash_before, lot_before, carrier, effect, actual_cash, roots)


def _comparison_args(case: AdmissionProjection) -> Row:
    """参数为夹具快照，返回 owner 调用的绑定，编码失败时传播异常。"""
    return {
        **case.scope, "rule": dumps(_RULE), "cash_before": case.cash_before, "lot_before": case.lot_before,
        "cash_after": _row_json(case.carrier), "effect": _row_json(case.effect),
        "roots": _row_json(case.roots),
    }


def _row_json(row: Row) -> str:
    """参数为原生行，返回 PG composite 输入 JSON。编码失败时传播异常。"""
    return dumps({name: "\\x" + value.hex() if isinstance(value, bytes) else value for name, value in row.items()},
                 default=str)


def install_admission_projection_recipe(conn: Connection) -> None:
    """参数为独占夹具连接。安装已核验 SQL，摘要或数据库拒绝时传播异常。"""
    sql = archive._archived_sql(_SQL, _SQL_SHA)
    conn.exec_driver_sql(sql.decode(), execution_options=archive._NO_PARAMETERS)


def assert_admission_projection_actual(conn: Connection, projection: AdmissionProjection) -> None:
    """参数为连接与规划。以原 owner 对照实际 Q66/Q16/Q17，失配时传播数据库异常。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
    conn.execute(_COMPARE, _comparison_args(projection)).one()
    conn.exec_driver_sql("RESET ROLE")
