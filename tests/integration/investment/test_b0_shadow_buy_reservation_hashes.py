"""用原生 CASH RESERVATION 核对首笔 BUY Q18 的创建与投影哈希。"""

from datetime import datetime, timedelta
from decimal import Decimal
from json import dumps, loads
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/buy-admission-reservation-hashes.sql"
_SQL_SHA = "201e6dcacd137481b037d79510c50d9c5f19c8e5c0c6e2d91f19ca8d1669b09d"
_MATRIX = "full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
_MATRIX_SHA = "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce"
_SIGNATURE = "dayu_shadow_execution._seal_buy_admission_reservation_v1(dayu_platform.shadow_reservations)"
_SEAL = text("""
    SELECT row_to_json(s.reservation)::text, s.projection_preimage,
           convert_to(dayu_platform._economic_q018_hash_json_v1_internal(s.reservation),'UTF8')
    FROM dayu_shadow_execution._seal_buy_admission_reservation_v1(
        json_populate_record(NULL::dayu_platform.shadow_reservations,CAST(:row AS json))
    ) s
""")
_APP_PROBE = text("""
    SELECT dayu_shadow_execution._seal_buy_admission_reservation_v1(NULL::dayu_platform.shadow_reservations)
""")
_CREATION = "DAYU_ADMISSION_RESERVATION_CREATION_V1"
_PROJECTION = "DAYU_ADMISSION_RESERVATION_FULL_PROJECTION_V1"
_INVALID = "SHADOW_BUY_ADMISSION_RESERVATION_INVALID"


def _typed_fields(entries: JsonValue, row: Row) -> list[JsonValue]:
    """按冻结字段矩阵重建独立的 Q18 typed wire。

    Args:
        entries: v5 中原顺序的列名和 SQL 类型。
        row: PostgreSQL 原生复合行。
    Returns:
        按原顺序的规范字段数组。
    Raises:
        AssertionError: 存在类型、列或标量不一致。
    """
    assert isinstance(entries, list)
    fields: list[JsonValue] = []
    for field in entries:
        assert isinstance(field, dict)
        name, kind = field["name"], field["sql_type"]
        assert isinstance(name, str) and isinstance(kind, str)
        value = row[name]
        if value is not None and kind == "numeric(38,0)":
            assert isinstance(value, (Decimal, int)) and value == int(value)
            value = str(int(value))
        fields.append({"name": name, "sql_type": kind, "value": codec._wire_value(value)})
    return fields


def _seal_and_verify(conn: Connection, row: Row, creation: JsonValue, projection: JsonValue) -> tuple[str, str]:
    """从实际复合行计算摘要，并独立核对创建前像和原投影字节。

    Args:
        conn: 隔离数据库的 owner 事务。
        row: 已擦除输出摘要的初始 Q18。
        creation: 44 个创建字段的冻结矩阵。
        projection: 65 个原投影字段的冻结矩阵。
    Returns:
        创建 SHA 与投影 SHA。
    Raises:
        AssertionError: 候选创建或投影哈希与独立原像不符。
        DBAPIError: PostgreSQL 拒绝初始行。
    """
    sealed, projected, original = conn.execute(_SEAL, {"row": dumps(row, default=str)}).one()
    assert isinstance(sealed, str) and isinstance(projected, bytes) and isinstance(original, bytes)
    actual: JsonValue = loads(sealed)
    assert isinstance(actual, dict)
    creation_sha = codec._domain_hash(_CREATION, codec._canonical(_typed_fields(creation, row)))
    assert actual["reservation_creation_sha256"] == creation_sha
    independent_projection = codec._canonical(_typed_fields(
        projection, {**row, "reservation_creation_sha256": creation_sha},
    ), sorted_keys=False)
    assert projected == original == independent_projection
    projection_sha = codec._domain_hash(_PROJECTION, projected)
    assert actual["projection_sha256"] == projection_sha
    return creation_sha, projection_sha


def test_buy_reservation_hashes_consume_real_native_row_and_do_not_write(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """以真实 Q66/Q18/Q74 父链验证纯哈希、字段漂移和应用权限。

    Args:
        shadow_v6_candidate_pg: 原生 PostgreSQL 管理与受限应用引擎。
    Returns:
        无。
    Raises:
        AssertionError: 固定矩阵、摘要或持久行不一致。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    admin, app = shadow_v6_candidate_pg
    matrix: JsonValue = loads(archive._archived_sql(_MATRIX, _MATRIX_SHA))
    assert isinstance(matrix, dict)
    preimages, native = matrix["new_preimages"], matrix["ordered_full_native_rows"]
    assert isinstance(preimages, dict) and isinstance(native, dict)
    creation_shape = preimages["creation_actual"]
    assert isinstance(creation_shape, dict) and creation_shape["domain"] == _CREATION
    creation, native_q18 = creation_shape["fields"], native["shadow_reservations"]
    assert isinstance(creation, list) and isinstance(native_q18, list)
    projection: list[JsonValue] = [
        entry for entry in native_q18 if isinstance(entry, dict) and entry["name"] != "projection_sha256"
    ]
    assert len(creation) == 44 and len(projection) == 65

    with admin.begin() as conn:
        treatment._install_execution_fixtures(conn)
        conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile,
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
            FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"signature": _SIGNATURE}).one() == (v6._OWNER, True, "i", [])
    portfolio, _ = runtime._genesis(admin)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        opened, _ = runtime._advance(conn, portfolio, runtime._OPENING)
        lot = runtime._lot(conn, opened)
        risk = physical.seed_risk_chain(conn, opened, lot, side="BUY")
        _, reservation, _, _ = physical._write_reservation_before_cas(conn, opened, lot, risk, "CASH")

    params = {"tenant": reservation["tenant_id"]}
    v6._assert_rejected(app, _APP_PROBE, params, "42501",
                        "permission denied for function _seal_buy_admission_reservation_v1")
    before = v6._snapshot(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, params)
        persisted = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_reservations
            WHERE (tenant_id,reservation_id)=(:tenant_id,:reservation_id)
        """), reservation).mappings().one())
        draft = {**persisted, "row_version": 1, "reservation_creation_sha256": None, "projection_sha256": None}
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        baseline = _seal_and_verify(conn, draft, creation, projection)
        assert _seal_and_verify(conn, draft, creation, projection) == baseline
        changed_effect = {**draft, "created_effect_bundle_sha256": "1" * 64, "last_effect_bundle_sha256": "1" * 64}
        assert all(new != old for new, old in zip(_seal_and_verify(conn, changed_effect, creation, projection), baseline,
                                                  strict=True))
        created_at = draft["created_at"]
        assert isinstance(created_at, datetime)
        changed_time = {**draft, "created_at": created_at + timedelta(microseconds=1)}
        assert all(new != old for new, old in zip(_seal_and_verify(conn, changed_time, creation, projection), baseline,
                                                  strict=True))
        for changes in (
            {"row_version": 2}, {"filled_amount": 1}, {"released_amount": 1}, {"state": "RELEASED"},
            {"last_effect_bundle_sha256": "2" * 64}, {"reservation_creation_sha256": baseline[0]},
        ):
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                conn.execute(_SEAL, {"row": dumps({**draft, **changes}, default=str)}).one()
            v6.runtime._assert_rejection(rejected.value, "23514", _INVALID)
    assert v6._snapshot(admin) == before
