"""按冻结列矩阵独立核对首笔 BUY 实际预约、准入及观察。"""

from decimal import Decimal
from json import loads
from uuid import UUID

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_reservation_hashes as reservation
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_READSET = "full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v7/actual-readset-matrix.json"
_READSET_SHA = "177adc0564b51beab2af91025a96248c7e96c3a0d5e279347ed22e7cccce46ac"
_EFFECT = text("""
    SELECT * FROM dayu_platform.execution_effect_bundles
    WHERE (tenant_id,execution_effect_bundle_id,effect_bundle_version)=(:tenant,:effect,1)
""")
_ADMISSION = text("""
    SELECT * FROM dayu_platform.shadow_admission_receipts
    WHERE (tenant_id,execution_effect_bundle_id,effect_bundle_version)=(:tenant,:effect,1)
""")
_MEMBER = text("""
    SELECT * FROM dayu_platform.shadow_admission_reservation_memberships
    WHERE (tenant_id,admission_id,membership_ordinal)=(:tenant,:admission,0)
""")
_RESERVATION = text("""
    SELECT * FROM dayu_platform.shadow_reservations WHERE (tenant_id,reservation_id)=(:tenant,:reservation)
""")
_OBSERVATION = text("""
    SELECT * FROM dayu_platform.shadow_projection_receipts
    WHERE (tenant_id,projection_receipt_id,projection_receipt_version)=(:tenant,:observation,1)
""")


def _digest(spec: JsonValue, row: Row) -> str:
    """按固定原列次序独立重算实际行摘要，非法矩阵值抛断言。"""
    assert isinstance(spec, dict) and isinstance(spec["domain"], str)
    return codec._domain_hash(spec["domain"], codec._canonical(reservation._typed_fields(spec["fields"], row)))


def _value(value: SqlScalar) -> JsonValue:
    """返回 G04 原标量，精确整数金额编码成字符串。"""
    if isinstance(value, Decimal):
        assert value == int(value)
        return str(int(value))
    return codec._wire_value(value)


def _projection(readset: dict[str, JsonValue], name: str, row: Row, count: int) -> dict[str, JsonValue]:
    """读取原 G04 指定列集合。列数量、类型或成员缺失时抛断言。"""
    keys = readset[name]
    assert isinstance(keys, list) and len(keys) == count
    projection = {key: _value(row[key]) for key in keys if isinstance(key, str)}
    assert len(projection) == count
    return projection


def assert_buy_admission_reservation_chain(conn: Connection, tenant: UUID, effect: UUID) -> None:
    """从独立隔离事务复核 Q43/Q73/Q18 摘要、真实 Q74 与原 G04 前投影。"""
    params: Row = {"tenant": tenant, "effect": effect}
    actual_effect: Row = dict(conn.execute(_EFFECT, params).mappings().one())
    admission: Row = dict(conn.execute(_ADMISSION, params).mappings().one())
    member: Row = dict(conn.execute(_MEMBER, {**params, "admission": admission["admission_id"]}).mappings().one())
    q18: Row = dict(conn.execute(_RESERVATION, {**params, "reservation": member["reservation_id"]}).mappings().one())
    observation: Row = dict(
        conn.execute(
            _OBSERVATION,
            {
                **params,
                "observation": member["reservation_projection_receipt_id"],
            },
        )
        .mappings()
        .one()
    )

    matrix: JsonValue = loads(archive._archived_sql(reservation._MATRIX, reservation._MATRIX_SHA))
    assert isinstance(matrix, dict)
    specs, native = matrix["new_preimages"], matrix["ordered_full_native_rows"]
    assert isinstance(specs, dict) and isinstance(native, dict)
    assert admission["admission_fingerprint"] == _digest(specs["admission_fingerprint_actual"], admission)
    assert member["member_sha256"] == _digest(specs["member_actual"], member)
    assert q18["reservation_creation_sha256"] == _digest(specs["creation_actual"], q18)
    q18_columns = native["shadow_reservations"]
    assert isinstance(q18_columns, list)
    projection_fields: list[JsonValue] = [
        item for item in q18_columns if isinstance(item, dict) and item["name"] != "projection_sha256"
    ]
    assert len(projection_fields) == 65
    assert q18["projection_sha256"] == codec._domain_hash(
        reservation._PROJECTION,
        codec._canonical(reservation._typed_fields(projection_fields, q18), sorted_keys=False),
    )

    assert observation["subject_kind"] == "RESERVATION"
    assert (
        observation["reservation_creation_sha256"]
        == q18["reservation_creation_sha256"]
        == member["reservation_creation_sha256"]
    )
    assert (
        observation["observed_projection_sha256"]
        == q18["projection_sha256"]
        == member["reservation_observed_projection_sha256"]
    )
    assert observation["observed_row_version"] == q18["row_version"] == member["reservation_observed_row_version"] == 1
    assert observation["projection_receipt_sha256"] == member["reservation_projection_receipt_sha256"]
    assert observation["economic_commit_sha256"] == actual_effect["economic_commit_sha256"]

    readset: JsonValue = loads(archive._archived_sql(_READSET, _READSET_SHA))
    assert isinstance(readset, dict)
    raw_manifest = actual_effect["child_manifest_bytes"]
    assert isinstance(raw_manifest, bytes)
    document = loads(raw_manifest)
    delta = document["families"]["reservation_deltas"][0]["detail"]["delta"]
    assert delta == {
        "member": _projection(readset, "admission_delta_member_exact_order", member, 37),
        "reservation_identity": _projection(readset, "admission_delta_reservation_identity_exact_order", q18, 43),
        "before": None,
        "after": {
            "filled": _value(q18["filled_amount"]),
            "released": _value(q18["released_amount"]),
            "remaining": _value(q18["remaining_amount"]),
            "state": q18["state"],
            "row_version": 1,
            "closed_at": None,
        },
        "source_kind": "ADMISSION",
        "source": {
            "operation": _projection(readset, "admission_delta_operation_exact_order", actual_effect, 22),
            "source_child_ordinal": 0,
            "member_ordinal": 0,
            "original_effect": None,
        },
        "consumed_delta": "0",
        "released_delta": "0",
    }
