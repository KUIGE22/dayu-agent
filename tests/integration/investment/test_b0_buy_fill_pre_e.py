"""从原 execute 已提交 ADMISSION 生成第一笔合成 FILL 的锁后原生计划。"""

from datetime import datetime, timedelta
from hashlib import sha256
from json import dumps, loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_admission_deployment_pin as deployment
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_economic_source as economics
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_admission_intent as intent
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.buy_fill_key_native import install_buy_fill_key_native
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_STATE_VECTORS = (
    "full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/"
    "F2-state-root-known-answer-vectors-WORKING.json"
)
_STATE_VECTORS_SHA = "36f20fe9413820479bd1c25e2d6aa0fb69c44528ff86d355ab6055eb7586f9fb"
_FUNCTION = "dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1"
_BRIDGE = "dayu_shadow_execution._fixture_buy_fill_pre_e"
_CALL = text(f"SELECT {_BRIDGE}({preflight._ARGS})")
_DIRECT = text(f"SELECT {_FUNCTION}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint))")
_SQL = (
    (deployment._SQL, deployment._SQL_SHA),
    (economics._PATH, economics._SHA),
    (
        admission._PLAN / "buy-fill-native-leaves.sql",
        "1fe482a8d00f32428749dbab0d197b86917418dc0cf514c02ff2d62e66c99146",
    ),
    (admission._PLAN / "buy-fill-state-roots.sql", "59a76662b9a4886522879ebff902bde5456edb33c50eb48a60bcf2a131941247"),
    (admission._PLAN / "buy-fill-pre-e.sql", "cb45a143a5981358aff25159b71f2e49106ab46c7d319e54548f9c81f83a12ae"),
)


def _install(admin: Engine) -> None:
    """安装独立验收的 BUY 执行入口和私有 FILL 计划，目录或摘要漂移时抛异常。"""
    admission._install(admin)
    with admin.begin() as conn:
        install_buy_fill_key_native(conn)
        for path, digest in _SQL:
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
            SET row_security=on SET TimeZone='UTC'
            AS $$
            DECLARE planned record;
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1($1,$2,$3,$4,$5,$6);
                SELECT * INTO STRICT planned FROM {_FUNCTION}($1,$2,$3,$4,$5);
                RETURN pg_catalog.to_jsonb(planned);
            END;
            $$;
            ALTER FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} TO dayu_platform_app;
        """,
            execution_options=archive._NO_PARAMETERS,
        )


def _wire(value: str) -> bytes:
    """解码 PostgreSQL bytea JSON 表示，格式失配时抛异常。"""
    assert value.startswith("\\x")
    return bytes.fromhex(value[2:])


def _uuid8(domain: str, raw: bytes) -> str:
    """独立执行特定域的 UUID8 位布局，域编码失败时传播异常。"""
    data = bytearray(sha256(domain.encode("ascii") + b"\0" + raw).digest()[:16])
    data[6] = (data[6] & 15) | 128
    data[8] = (data[8] & 63) | 128
    return str(UUID(bytes=bytes(data)))


def _rows(document: JsonValue, name: str, expected: int) -> list[JsonValue]:
    """读回固定字段组并校验数量，形状错误时抛断言。"""
    assert isinstance(document, dict)
    values = document[name]
    assert isinstance(values, list) and len(values) == expected
    return values


def _assert_frozen_state_vectors(conn: Connection) -> None:
    """核对冻结的三个历史及本次状态根向量，摘要失配时抛异常。"""
    fixture: JsonValue = loads(archive._archived_sql(_STATE_VECTORS, _STATE_VECTORS_SHA))
    assert isinstance(fixture, dict) and isinstance(fixture["cases"], list)
    vector_names = {"historical_lot_before", "old_and_current_lot_after", "unchanged_cash_set"}
    validated: set[str] = set()
    for case in fixture["cases"]:
        assert isinstance(case, dict) and isinstance(case["name"], str)
        if case["name"] not in vector_names:
            continue
        assert isinstance(case["document_utf8"], str)
        doc: JsonValue = loads(case["document_utf8"])
        assert isinstance(doc, dict) and isinstance(doc["family"], str)
        actual = conn.execute(
            text("""
            SELECT dayu_shadow_execution._buy_fill_state_root_v1(
                :family,CAST(:scope AS jsonb),CAST(:records AS json))
        """),
            {"family": doc["family"], "scope": dumps(doc["scope"]), "records": dumps(doc["records"])},
        ).scalar_one()
        assert actual == case["sha256"]
        validated.add(case["name"])
    assert validated == vector_names


def test_native_fill_pre_e_reuses_registered_admission_and_original_leaves(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """认证实际合成领取并提交 ADMISSION，独立复算后续 FILL 前计划。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", deployment._BODY_SHA)
    with admin.begin() as conn:
        _assert_frozen_state_vectors(conn)
        clock = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(clock, datetime)
    next_open = clock + timedelta(days=1)
    claim, _, config_hash = locked._issued_locked_capture(
        admin,
        app,
        source_callback=seed_buy_fill_unit_policy,
        next_open=next_open,
    )
    with app.begin() as conn:
        v6._tenant(conn, claim)
        accepted = conn.execute(admission._CALL, claim).scalar_one()
    assert accepted["replayed"] is False
    before = admission._snapshot(admin)
    v6._assert_rejected(app, _DIRECT, claim, "42501", "permission denied for function _plan_locked_buy_fill_pre_e_v1")
    with app.begin() as conn:
        v6._tenant(conn, claim)
        plan = conn.execute(_CALL, claim).scalar_one()
        second = conn.execute(_CALL, claim).scalar_one()
    assert plan["operation_key"] == second["operation_key"] and plan["operation_bytes"] == second["operation_bytes"]
    raw = _wire(plan["operation_bytes"])
    source: JsonValue = loads(raw)
    assert codec._canonical(source) == raw
    _rows(source, "request", 23)
    _rows(source, "risk", 42)
    order_fields = _rows(source, "order_before", 64)
    assert isinstance(source, dict) and source["effect_kind"] == "FILL" and source["fill_ordinal"] == 0
    assert str(claim["lease_token"]).encode("ascii") not in raw
    operation_key = codec._domain_hash("DAYU_INITIAL_BUY_FILL_OPERATION_KEY_V1", raw)
    assert plan["operation_key"] == operation_key
    fill, fee, lot = plan["fill_leaf"], plan["fee_leaf"], plan["lot_leaf"]
    effect, anchor = plan["effect_shell"], plan["economic_anchor"]
    assert (fill["fill_id"], effect["execution_effect_bundle_id"]) == (
        intent._uuid8(f"{operation_key}:FILL"),
        intent._uuid8(f"{operation_key}:EFFECT"),
    )
    assert fill["effect_bundle_sha256"] is fee["effect_bundle_sha256"] is effect["effect_bundle_sha256"] is None
    assert (fill["quantity"], fill["price_minor"], fill["notional_minor"], fee["incremental_fee_minor"]) == (
        2,
        137,
        274,
        0,
    )
    assert fill["simulation_policy_sha256"] == config_hash
    assert datetime.fromisoformat(plan["next_open_at"]) == next_open
    assert anchor["prior_commit_ordinal"] == 2 and anchor["economic_commit_ordinal"] == 3
    assert anchor["prior_commit_sha256"] == plan["portfolio_before"]["head_economic_commit_sha256"]
    assert anchor["economic_business_manifest_sha256"] == codec._domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", raw)
    assert all(
        effect[name]
        for name in (
            "cash_projection_before_root_sha256",
            "cash_projection_after_root_sha256",
            "lot_projection_before_root_sha256",
            "lot_projection_after_root_sha256",
        )
    )

    fields: dict[str, JsonValue] = {}
    for entry in order_fields:
        assert isinstance(entry, dict) and isinstance(entry["name"], str)
        fields[entry["name"]] = entry
    order_key = [
        fields[name]
        for name in (
            "tenant_id",
            "experiment_id",
            "experiment_version",
            "experiment_config_sha256",
            "decision_batch_id",
            "decision_batch_version",
            "decision_batch_sha256",
            "arm_id",
            "arm_code",
            "portfolio_id",
            "portfolio_version",
            "portfolio_sha256",
            "unit_id",
            "unit_version",
            "unit_sha256",
            "candidate_id",
            "security_id",
            "execution_window_id",
            "order_id",
            "order_version",
            "order_sha256",
        )
    ]
    order_key.extend(
        (
            {"name": "fill_id", "sql_type": "uuid", "value": fill["fill_id"]},
            {"name": "fill_ordinal", "sql_type": "integer", "value": 0},
        )
    )
    assert lot["lot_id"] == _uuid8("DAYU_FILL_LOT_ID_V1", codec._canonical(order_key))
    lot_raw = _wire(plan["lot_creation_bytes"])
    assert lot["lot_creation_sha256"] == codec._domain_hash("DAYU_INITIAL_BUY_LOT_CREATION_F2_V1", lot_raw)
    lot_fields = _rows(loads(lot_raw), "fields", 37)
    proofs = [
        entry
        for entry in lot_fields
        if isinstance(entry, dict)
        and isinstance(entry["value"], dict)
        and entry["value"].get("kind") == "CURRENT_PARENT_EFFECT"
    ]
    assert len(proofs) == 1 and proofs[0]["name"] == "created_effect_bundle_sha256"
    assert lot["projection_sha256"] is None
    assert plan["cash_after_markers"][0]["balance_minor"] == 726
    assert plan["cash_after_markers"][0]["reserved_minor"] == 0
    assert plan["reservation_after_marker"]["state"] == "CONSUMED"
    assert len(plan["lots_before"]) == 1 and len(plan["lots_after_markers"]) == 2
    assert admission._snapshot(admin) == before
