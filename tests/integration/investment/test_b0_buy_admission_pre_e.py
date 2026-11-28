"""从实际持锁合成 BUY 前像核对 v5 字节及原 O44 经济权威。"""

from base64 import b64encode
from datetime import date, datetime
from decimal import Decimal
from json import loads

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import admission_pre_e_native as native
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_admission_intent as intent
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_SCHEMA = "dayu_shadow_execution"
_PLAN = f"{_SCHEMA}._plan_locked_buy_admission_pre_e_v5"
_BRIDGE = f"{_SCHEMA}._fixture_buy_admission_pre_e"
_FILE = locked.funding._PLAN / "buy-admission-pre-e.sql"
_SHA = "649de2dbcac306e0838b18d7d525b982e3788087e0d20837d15a1ae408cb9cfa"
_BRIDGE_CALL = text(f"SELECT {_BRIDGE}({preflight._ARGS})")
_DIRECT = text(f"SELECT {_PLAN}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint))")
_ANCHOR = text("""
    SELECT * FROM dayu_platform._append_shadow_projection_receipt_v1_internal(
        :tenant, :portfolio, :version, 'ECONOMIC_COMMIT', NULL::uuid,
        CAST(:operation_key AS char(64)), 'ADMISSION', :raw, :stamp)
""")
_STAMP = datetime.fromisoformat("2026-01-02T03:04:05+00:00")


def _install(admin: Engine) -> None:
    """安装合成执行桥接与 v5 前像，安装漂移或拒绝时传播异常。"""
    locked._install(admin)
    with admin.begin() as conn:
        native.install_admission_pre_e_native(conn)
        conn.exec_driver_sql(codec._pinned(_FILE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $$
            DECLARE candidate record;
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1($1,$2,$3,$4,$5,$6);
                SELECT * INTO STRICT candidate FROM {_PLAN}($1,$2,$3,$4,$5);
                RETURN pg_catalog.to_jsonb(candidate);
            END;
            $$;
            ALTER FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} TO dayu_platform_app;
        """,
            execution_options=archive._NO_PARAMETERS,
        )


def _wire(value: SqlScalar | date | Decimal, kind: str) -> JsonValue:
    """按原标量约定编码独立连接的原生值，未知类型时传播断言。"""
    if value is None:
        return None
    if isinstance(value, bytes):
        assert kind == "bytea"
        return b64encode(value).decode("ascii")
    if isinstance(value, Decimal):
        assert kind == "numeric(38,0)" and value == int(value)
        return str(int(value))
    if isinstance(value, date) and not isinstance(value, datetime):
        assert kind == "date"
        return str((value - date(2000, 1, 1)).days)
    if type(value) is bool:
        assert kind == "boolean"
        return value
    return codec._wire_value(value)


def _native_rows(conn: Connection, relation: str, claim: Row) -> list[list[dict[str, JsonValue]]]:
    """按冻结矩阵对独立 PostgreSQL 行编码，读不到合成来源时传播断言。"""
    fields = native._read_matrix()[relation]
    rows = conn.execute(text(f"SELECT * FROM dayu_platform.{relation} WHERE tenant_id=:tenant"), claim).mappings().all()
    return [
        [
            {"name": field.name, "sql_type": field.sql_type, "value": _wire(row[field.name], field.sql_type)}
            for field in fields
        ]
        for row in rows
    ]


def _entry_values(row: JsonValue) -> dict[str, JsonValue]:
    """抽取已解码字段并核对封闭字段形状，格式错误时抛断言。"""
    assert isinstance(row, list)
    result: dict[str, JsonValue] = {}
    for field in row:
        assert isinstance(field, dict) and list(field) == ["name", "sql_type", "value"]
        name = field["name"]
        assert isinstance(name, str) and name not in result
        result[name] = field["value"]
    return result


def _assert_native_groups(conn: Connection, doc: list[JsonValue], claim: Row) -> None:
    """独立核对已提交行的完整原生字段、人口、顺序和持久 Q48。"""
    for slot, relation in (
        (3, "quant_policy_snapshots"),
        (4, "trade_proposals"),
        (6, "risk_verdicts"),
        (7, "baseline_allocation_lines"),
        (8, "treatment_lines"),
        (9, "shadow_portfolios"),
    ):
        (row,) = _native_rows(conn, relation, claim)
        assert doc[slot] == row
    for slot, relation in ((5, "trade_proposal_lines"), (10, "shadow_cash_accounts"), (11, "shadow_position_lots")):
        assert doc[slot] == _native_rows(conn, relation, claim)
    assert doc[12] == _native_rows(conn, "shadow_reservations", claim) == []
    receipts = _native_rows(conn, "shadow_projection_receipts", claim)
    assert len(receipts) >= 2
    receipt_id_index = next(
        i
        for i, field in enumerate(native._read_matrix()["shadow_projection_receipts"])
        if field.name == "projection_receipt_id"
    )
    assert isinstance(doc[13], list) and all(isinstance(row, list) for row in doc[13])
    assert doc[13] == sorted(receipts, key=lambda row: str(row[receipt_id_index]["value"]))
    checkpoint_wire = conn.execute(
        text("""
        SELECT dayu_platform._economic_q048_full_json_v1_internal(c)
        FROM dayu_platform.unit_arm_continuation_checkpoints c WHERE c.tenant_id=:tenant
    """),
        claim,
    ).scalar_one()
    assert isinstance(doc[17], list) and len(doc[17]) == 77
    assert codec._canonical(doc[17], sorted_keys=False) == checkpoint_wire.encode("utf-8")


def test_buy_pre_e_binds_native_rows_and_original_economic_authority(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """对同一实际领取比对固定前像、派生身份、原 O44 首次调用与重放。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    claim, _, _ = locked._issued_locked_capture(admin, app)
    v6._assert_rejected(
        app, _DIRECT, claim, "42501", "permission denied for function _plan_locked_buy_admission_pre_e_v5"
    )
    with app.begin() as conn:
        v6._tenant(conn, claim)
        captured = conn.execute(locked._READ, claim).scalar_one()
        plan = conn.execute(_BRIDGE_CALL, claim).scalar_one()
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(_BRIDGE_CALL, claim).scalar_one() == plan
    raw = bytes.fromhex(plan["pre_e_bytes"][2:])
    doc: JsonValue = loads(raw)
    assert isinstance(doc, list) and len(doc) == 18 and codec._canonical(doc, sorted_keys=False) == raw
    assert str(claim["lease_token"]).encode("ascii") not in raw
    assert doc[0] == [{"name": "schema_version", "sql_type": "integer", "value": 5}]
    request = _entry_values(doc[1])
    simulation = _entry_values(doc[2])
    assert request["request_id"] == str(claim["request"])
    assert simulation["artifact_id"] == captured["simulation_artifact"]["artifact_id"]
    assert simulation["content_sha256"] == captured["simulation_artifact"]["artifact_content_sha256"]
    assert simulation["state"] == "SEALED"
    assert tuple(_entry_values(doc[15]).values()) == (2, 0, 0, 1, 1, 1, 2, 0, 0, 0, 0, 1, 0, 0)
    assert isinstance(doc[14], list) and isinstance(doc[16], list)
    member, reserve_tx = _entry_values(doc[14][0]), _entry_values(doc[16][0])
    assert member["required_amount"] == reserve_tx["amount"] == "274"
    assert member["resource_identity_sha256"] == plan["resource_identity_sha256"]
    root = codec._domain_hash("DAYU_ADMISSION_PRE_E_INTENT_V5", raw)
    assert plan["intent_root"] == root
    assert plan["operation_key"] == codec._domain_hash("DAYU_ADMISSION_OPERATION_KEY_V5", root.encode("ascii"))
    for name, prefix, suffix in (
        ("effect_id", "ADMISSION_EFFECT_V5", ""),
        ("admission_id", "ADMISSION_RECEIPT_V5", ""),
        ("reservation_id", "ADMISSION_RESERVATION_V5", ":0"),
        ("order_id", "ADMISSION_ORDER_V6", ""),
        ("ledger_transaction_id", "ADMISSION_RESERVE_TX_V8", ":0"),
    ):
        assert plan[name] == intent._uuid8(f"{prefix}:{root}{suffix}")
    before = v6._snapshot(admin)
    with admin.connect() as conn:
        transaction = conn.begin()
        v6._tenant(conn, claim)
        _assert_native_groups(conn, doc, claim)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        anchor_params = {
            **claim,
            "portfolio": plan["portfolio_before"]["portfolio_id"],
            "version": plan["portfolio_before"]["portfolio_version"],
            "operation_key": plan["operation_key"],
            "raw": raw,
            "stamp": _STAMP,
        }
        actual = conn.execute(_ANCHOR, anchor_params).mappings().one()
        assert actual["economic_business_manifest_sha256"] == codec._domain_hash(
            "DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", raw
        )
        assert actual["economic_commit_ordinal"] == 2 and actual["prior_commit_ordinal"] == 1
        assert actual["prior_commit_sha256"] == plan["portfolio_before"]["head_economic_commit_sha256"]
        conn.exec_driver_sql("RESET ROLE")
        portfolio = dict(
            conn.execute(
                text("""
            SELECT * FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant AND portfolio_id=:portfolio
        """),
                anchor_params,
            )
            .mappings()
            .one()
        )
        assert genesis._cas_head(conn, portfolio, dict(actual)) is not None
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_ANCHOR, anchor_params).mappings().one() == actual
        with pytest.raises(DBAPIError) as drifted, conn.begin_nested():
            conn.execute(_ANCHOR, {**anchor_params, "raw": raw + b" "}).one()
        runtime._assert_rejection(drifted.value, "23505", "ECONOMIC_IDEMPOTENCY_CONFLICT")
        transaction.rollback()
    assert v6._snapshot(admin) == before
