"""用合成 BUY 的真实领取验证无写入的 ADMISSION 意图。"""

from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage._shadow_buy_digests import (
    _READ_DIGEST_INPUT,
    BuyDigestRows,
    verify_single_buy_digest_rows,
)
from tests.integration.investment import o15_admission_history as native_ledger
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as inputs
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = inputs._PLAN / "buy-admission-intent.sql"
_SHA = "3688112f3435f2b0bb271385a04cea3aed4eedfa31b0bc0e2f498e2c42ffeb59"
_RESERVE_SOURCE = inputs._PLAN / "buy-admission-reserve-plan.sql"
_RESERVE_SHA = "b8235e58c43829053373c8b368a9880d1085d6858530e6c13468521a5c47232f"
_LEDGER_SOURCE = inputs._PLAN / "buy-admission-ledger-plan.sql"
_LEDGER_SHA = "9b2f40fe8184fbd7596e9a50765f2c5c8f5ee3da8f1ffa2e47755b8a0f35a99e"
_NAME = "_plan_locked_buy_admission_v1"
_FUNCTION = f"{inputs._SCHEMA}.{_NAME}"
_BRIDGE = f"{inputs._SCHEMA}._fixture_buy_admission_intent"
_CALL = text(f"SELECT plan FROM {_BRIDGE}({preflight._ARGS})")
_VERIFIED_CALL = text(f"SELECT * FROM {_BRIDGE}({preflight._ARGS})")
_INTENT_DOMAIN = "DAYU_BUY_ADMISSION_RESERVE_INTENT_V1"
_OPERATION_DOMAIN = "DAYU_BUY_ADMISSION_RESERVE_OPERATION_V1"
_RESOURCE_DOMAIN = "DAYU_ADMISSION_RESOURCE_IDENTITY_V1"
_RESOURCE_FIELDS = (
    ("tenant_id", "uuid"), ("experiment_id", "uuid"), ("experiment_version", "bigint"),
    ("experiment_config_sha256", "char(64)"), ("arm_id", "uuid"), ("arm_code", "varchar(2)"),
    ("portfolio_id", "uuid"), ("portfolio_version", "bigint"), ("portfolio_sha256", "char(64)"),
    ("resource_kind", "varchar(8)"), ("cash_account_id", "uuid"), ("cash_currency", "char(3)"),
    ("position_lot_id", "uuid"), ("position_security_id", "uuid"), ("position_lot_creation_sha256", "char(64)"),
)
_UUID_DOMAIN = b"DAYU_ECONOMIC_UUID8_V1\x00"
_UUID_SEEDS = {
    "effect_id": ("BUY_ADMISSION_EFFECT_V1:", ""),
    "admission_id": ("BUY_ADMISSION_RECEIPT_V1:", ""),
    "reservation_id": ("BUY_ADMISSION_RESERVATION_V1:", ":0"),
    "order_id": ("BUY_ADMISSION_ORDER_V1:", ""),
    "ledger_transaction_id": ("BUY_ADMISSION_RESERVE_TX_V1:", ":0"),
}
_MORE_RELATIONS = (
    "shadow_admission_receipts", "shadow_admission_reservation_memberships", "shadow_order_events",
    "shadow_settlement_obligations", "unit_arm_continuation_checkpoints",
)
_LEDGER_PLAN = text("""
    SELECT to_jsonb(h.transaction_row) AS tx, to_jsonb(h.posting_rows) AS postings,
           h.transaction_plan::jsonb AS plan
    FROM dayu_shadow_execution._read_single_buy_population_v1(:tenant,:request) AS source
    JOIN dayu_platform.shadow_cash_accounts AS cash
      ON cash.tenant_id=(source.line).tenant_id AND cash.cash_account_id=:cash_account
    CROSS JOIN LATERAL dayu_shadow_execution._plan_buy_admission_ledger_v1(
        jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,
            to_jsonb(source.line)||jsonb_build_object(
                'effect_kind','ADMISSION','effect_ordinal',0,'effect_bundle_version',1,
                'economic_commit_ordinal',CAST(:economic_ordinal AS bigint),
                'economic_manifest_root_sha256',CAST(:manifest_sha AS text),
                'economic_commit_sha256',CAST(:commit_sha AS text),'created_at',CAST(:stamp AS timestamptz),
                'execution_window_id',CAST(:window AS uuid),'effect_key_sha256',CAST(:operation AS text),
                'execution_effect_bundle_id',CAST(:effect AS uuid))),
        source.line,cash,CAST(:admission AS uuid),CAST(:reservation AS uuid),CAST(:resource AS char(64)),
        CAST(:transaction AS uuid),CAST(:amount AS numeric)
    ) h
""")


def _assert_private(conn: Connection) -> None:
    """核对原生函数目录的 owner、执行权限和固定函数属性。

    Args:
        conn: 隔离数据库管理连接。
    Returns:
        无。
    Raises:
        AssertionError: 私有函数权限或属性偏离冻结候选。
        DBAPIError: PostgreSQL 目录读取失败。
    """
    assert conn.execute(text("""
        SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile,p.proretset,
               ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                     WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
        FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
    """), {"signature": f"{_FUNCTION}{inputs._ARGS}"}).one() == (v6._OWNER, True, "v", True, [])


def _install(admin: Engine) -> None:
    """装入冻结父链和本次意图候选，创建受限合成桥接。

    Args:
        admin: 隔离 PostgreSQL 管理员引擎。
    Returns:
        无。
    Raises:
        AssertionError: SQL 摘要或私有权限错误。
        DBAPIError: 安装失败。
    """
    inputs._install(admin)
    with admin.begin() as conn:
        for path, digest in ((_RESERVE_SOURCE, _RESERVE_SHA), (_SOURCE, _SHA), (_LEDGER_SOURCE, _LEDGER_SHA)):
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        _assert_private(conn)
        digest_query = _READ_DIGEST_INPUT.text.replace(":tenant", "$1").replace(":request", "$2")
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{inputs._ARGS} RETURNS TABLE (
                plan jsonb, c0_proposal text, c0_line text, c0_risk text, c0_treatment text,
                c0_baseline text, c0_baseline_line text
            )
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $$
                DECLARE r record; c record;
                BEGIN
                    SELECT * INTO STRICT r FROM {_FUNCTION}($1,$2,$3,$4,$5,$6);
                    SELECT * INTO STRICT c FROM ({digest_query}) AS snapshot;
                    RETURN QUERY SELECT pg_catalog.to_jsonb(r), c.proposal, c.line, c.risk,
                                        c.treatment, c.baseline, c.baseline_line;
                END;
            $$;
            ALTER FUNCTION {_BRIDGE}{inputs._ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{inputs._ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{inputs._ARGS} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)


def _additional_rows(admin: Engine) -> dict[str, tuple[str, ...]]:
    """独立读回意图若意外物化时会改变的其他表。

    Args:
        admin: 隔离数据库管理员引擎。
    Returns:
        每个关系的全部排序持久行。
    Raises:
        DBAPIError: 数据库读回失败。
    """
    with admin.connect() as conn:
        return {
            name: tuple(conn.exec_driver_sql(
                f"SELECT row_to_json(source)::text FROM dayu_platform.{name} AS source ORDER BY 1"
            ).scalars())
            for name in _MORE_RELATIONS
        }


def _uuid8(seed: str) -> str:
    """独立执行原经济 UUID 位布局，供计划跨语言比对。

    Args:
        seed: 计划使用的 ASCII 域与请求语义摘要。
    Returns:
        标准小写 UUID 字符串。
    Raises:
        UnicodeEncodeError: 传入非 ASCII 计划种子。
    """
    digest = bytearray(sha256(_UUID_DOMAIN + seed.encode("ascii")).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    return str(UUID(bytes=bytes(digest)))


def _assert_plan(plan: dict[str, JsonValue], params: Row) -> tuple[dict[str, JsonValue], bytes]:
    """核对计划线字节、域隔离摘要和各实体 ID 派生。

    Args:
        plan: 经真实 PostgreSQL 生成的一个完整意图结果。
        params: 原请求和真实领取参数，用于核对意图绑定和字段白名单。
    Returns:
        由原 bytes 解码的计划文档及原字节。
    Raises:
        AssertionError: bytes、金额、摘要或种子不匹配。
    """
    encoded, operation = plan["intent_bytes"], plan["operation_key_sha256"]
    assert isinstance(encoded, str) and encoded.startswith("\\x")
    assert isinstance(operation, str) and len(operation) == 64
    raw = bytes.fromhex(encoded[2:])
    document: JsonValue = loads(raw)
    assert isinstance(document, dict)
    assert codec._canonical(document) == raw
    digest = codec._domain_hash(_INTENT_DOMAIN, raw)
    assert digest == plan["intent_sha256"]
    assert codec._domain_hash(_OPERATION_DOMAIN, digest.encode("ascii")) == operation
    assert plan["reserve_amount_minor"] == 290
    assert len(set(plan[name] for name in _UUID_SEEDS)) == len(_UUID_SEEDS)
    for field, (prefix, suffix) in _UUID_SEEDS.items():
        assert plan[field] == _uuid8(f"{prefix}{digest}{suffix}")
    assert set(document) == {
        "schema_version", "request", "slot", "proposal", "line", "risk", "policy", "market", "portfolio",
        "cash", "positions", "reservation",
    }
    assert document["schema_version"] == 1
    request = document["request"]
    assert isinstance(request, dict) and set(request) == {"id", "sha256", "job_id", "payload_sha256"}
    assert (request["id"], request["job_id"]) == (str(params["request"]), str(params["job"]))
    assert str(params["lease_token"]).encode("ascii") not in raw
    assert document["proposal"] == {
        "id": str(params["proposal"]), "version": params["proposal_version"], "sha256": params["proposal_sha"],
    }
    risk = document["risk"]
    assert isinstance(risk, dict) and risk["quantity"] == "2"
    market = document["market"]
    assert isinstance(market, dict)
    assert (market["price_minor"], market["upper_price_minor"], market["upper_notional_minor"],
            market["cumulative_fee_minor"], market["slippage_ppm"]) == ("137", "141", "282", "8", 25000)
    assert document["reservation"] == {
        "ordinal": 0, "purpose": "BUY_CASH_CEILING", "resource_kind": "CASH",
        "resource_identity_sha256": plan["resource_identity_sha256"], "amount_minor": "290",
    }
    portfolio, cash, line = document["portfolio"], document["cash"], document["line"]
    assert isinstance(portfolio, dict) and isinstance(portfolio["scope"], dict)
    assert isinstance(cash, dict) and isinstance(line, dict)
    resource: dict[str, JsonValue] = {
        **portfolio["scope"], "resource_kind": "CASH", "cash_account_id": cash["id"],
        "cash_currency": cash["currency"], "position_lot_id": None, "position_security_id": None,
        "position_lot_creation_sha256": None,
    }
    typed: list[JsonValue] = [
        {"name": name, "sql_type": sql_type, "value": resource[name]} for name, sql_type in _RESOURCE_FIELDS
    ]
    assert plan["resource_identity_sha256"] == codec._domain_hash(_RESOURCE_DOMAIN, codec._canonical(typed))
    source = plan["reserve_source"]
    resources = plan["reserve_resources"]
    assert isinstance(source, dict) and source["kind"] == "ADMISSION_MEMBER"
    assert isinstance(resources, dict) and set(resources) == {"debit", "credit"}
    assert isinstance(source["fields"], dict)
    assert (source["fields"]["admission_id"], source["fields"]["membership_ordinal"],
            source["fields"]["reservation_resource_identity_sha256"]) == (
        plan["admission_id"], 0, plan["resource_identity_sha256"],
    )
    debit, credit = resources["debit"], resources["credit"]
    assert isinstance(debit, dict) and isinstance(credit, dict)
    assert debit["account_kind"] == "CASH_RESERVED" and credit["account_kind"] == "CASH_AVAILABLE"
    for leg in (debit, credit):
        assert leg["cash_account_id"] == cash["id"] and leg["cash_currency"] == cash["currency"]
        assert leg["security_id"] == line["security_id"] and leg["security_id"] is not None
    assert debit["reservation_id"] == plan["reservation_id"]
    assert debit["reservation_effect_key_sha256"] == operation
    assert "reservation_creation_sha256" not in debit
    assert all(value is None for key, value in credit.items() if key.startswith("reservation_"))
    return document, raw


def _assert_o44_plan(
    admin: Engine, params: Row, plan: dict[str, JsonValue], document: dict[str, JsonValue], raw: bytes,
) -> None:
    """用原 O44 的只读计划核对 ADMISSION 前驱和确切业务原像。

    Args:
        admin: 独立的隔离管理引擎。
        params: 当前合成请求。
        plan: 受保护意图计划结果。
        document: 意图原字节解码对象。
        raw: 受保护计划返回的原字节。
    Returns:
        无。
    Raises:
        AssertionError: 原 O44 计划、开仓父链或摘要漂移。
        DBAPIError: 数据库查询失败。
    """
    portfolio = document["portfolio"]
    assert isinstance(portfolio, dict) and isinstance(portfolio["scope"], dict)
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, params)
        stamp = conn.execute(text("""
            SELECT created_at + interval '1 microsecond'
            FROM dayu_platform.shadow_projection_receipts
            WHERE tenant_id=:tenant AND portfolio_id=:portfolio AND economic_operation_kind='OPENING'
              AND subject_kind='ECONOMIC_COMMIT'
        """), {"tenant": params["tenant"], "portfolio": portfolio["scope"]["portfolio_id"]}).scalar_one()
        planned = conn.execute(o44._PLAN, {
            "tenant_id": params["tenant"], "portfolio_id": portfolio["scope"]["portfolio_id"],
            "portfolio_version": portfolio["scope"]["portfolio_version"],
            "operation_key": plan["operation_key_sha256"], "operation_kind": "ADMISSION", "manifest": raw,
            "operation_time": stamp,
        }).mappings().one()
        assert planned["economic_operation_kind"] == "ADMISSION"
        assert planned["prior_commit_ordinal"] == 1 and planned["economic_commit_ordinal"] == 2
        assert planned["prior_commit_sha256"] == portfolio["commit_sha256"]
        assert planned["prior_manifest_root_sha256"] == portfolio["manifest_sha256"]
        assert planned["economic_business_manifest_sha256"] == codec._domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", raw)
        cash, slot = document["cash"], document["slot"]
        assert isinstance(cash, dict) and isinstance(slot, dict)
        ledger_params = {
            **params, "cash_account": cash["id"], "window": slot["window"], "operation": plan["operation_key_sha256"],
            "effect": plan["effect_id"], "admission": plan["admission_id"], "reservation": plan["reservation_id"],
            "resource": plan["resource_identity_sha256"], "transaction": plan["ledger_transaction_id"],
            "amount": plan["reserve_amount_minor"], "economic_ordinal": planned["economic_commit_ordinal"],
            "manifest_sha": planned["economic_manifest_root_sha256"], "commit_sha": planned["economic_commit_sha256"],
            "stamp": stamp,
        }
        ledger = conn.execute(_LEDGER_PLAN, ledger_params).one()
        assert ledger.plan == {
            "economic_transaction_ordinal": 0, "role": "RESERVE_CASH", "source_child_ordinal": 0,
            "ledger_transaction_id": plan["ledger_transaction_id"], "transaction_version": 1,
            "source_identity": plan["reserve_source"], "amount": "290", "currency": cash["currency"],
            "security_id": ledger.tx["security_id"], "resource_identity": plan["reserve_resources"],
        }
        assert ledger.tx["transaction_amount_minor"] == 290 and ledger.tx["effect_effect_bundle_sha256"] is None
        debit, credit = ledger.postings
        assert (debit["debit"], debit["credit"], credit["debit"], credit["credit"]) == (290, 0, 0, 290)
        assert debit["reservation_creation_sha256"] is None and credit["reservation_id"] is None
        # 在 detached 行回填两项后置摘要，原 O14 指纹和叶摘要仍须一致。
        bound_tx, bound_postings = native_ledger.build_ledger_hashes(
            conn, {**ledger.tx, "effect_effect_bundle_sha256": "e" * 64},
            ({**debit, "reservation_creation_sha256": "c" * 64}, credit), "ADMISSION", "RESERVE_CASH",
        )
        assert bound_tx["transaction_fingerprint"] == ledger.tx["transaction_fingerprint"]
        assert [post["posting_sha256"] for post in bound_postings] == [
            post["posting_sha256"] for post in ledger.postings
        ]
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(_LEDGER_PLAN, {**ledger_params, "amount": "100000000000000000000000000"}).one()
        o44._assert_rejection(denied.value, "23514", "SHADOW_BUY_ADMISSION_LEDGER_INVALID")


def test_buy_admission_intent_replays_exactly_without_materializing_effects(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """实际领取后跨两个应用事务验证相同意图，以及源账本漂移拒绝。

    Args:
        shadow_v6_candidate_pg: 原生 PostgreSQL 管理与受限应用引擎。
    Returns:
        无。
    Raises:
        AssertionError: 计划重放、锁后源链或应用授权不符。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    params, _ = inputs._issued_claim(admin, app, 1000)
    before = v6._snapshot(admin)
    additional = _additional_rows(admin)
    try:
        v6._assert_rejected(
            app, text(f"SELECT * FROM {_FUNCTION}({preflight._ARGS})"),
            params, "42501", f"permission denied for function {_NAME}",
        )
        v6._assert_rejected(app, v6._EXECUTE, params, "55000", "SHADOW_PRODUCER_UNAVAILABLE")
        token = str(params["lease_token"])
        wrong = ("1" if token.startswith("0") else "0") + token[1:]
        v6._assert_rejected(app, _CALL, {**params, "lease_token": wrong}, "55000", "SHADOW_CLAIM_LOST")

        actual = []
        for _ in range(2):
            with app.begin() as conn:
                v6._tenant(conn, params)
                plan, *rows = conn.execute(_VERIFIED_CALL, params).one()
                verified = verify_single_buy_digest_rows(BuyDigestRows(*rows))
                assert isinstance(plan, dict)
                document, raw = _assert_plan(plan, params)
                for field, source, digest in (
                    ("proposal", verified.proposal, "proposal_sha256"),
                    ("line", verified.line, "line_sha256"),
                    ("risk", verified.risk, "verdict_sha256"),
                ):
                    bound = document[field]
                    assert isinstance(bound, dict) and bound["sha256"] == loads(source)[digest]
                actual.append((plan, verified, document, raw))
            app.dispose()
        first, _, document, raw = actual[0]
        assert actual[1] == actual[0]
        _assert_o44_plan(admin, params, first, document, raw)

        drifted_risk = text("""
            UPDATE dayu_platform.risk_verdicts SET reason_code=:reason
            WHERE tenant_id=:tenant AND proposal_id=:proposal AND proposal_version=:proposal_version
            RETURNING risk_verdict_id
        """)
        original_reason = loads(actual[0][1].risk)["reason_code"]
        with admin.begin() as conn:
            risk_id = conn.execute(drifted_risk, {**params, "reason": "SYNTHETIC_STALE_REASON"}).scalar_one()
        try:
            with app.begin() as conn:
                v6._tenant(conn, params)
                plan, *rows = conn.execute(_VERIFIED_CALL, params).one()
                assert plan["reserve_amount_minor"] == first["reserve_amount_minor"]
                with pytest.raises(ValueError, match="SHADOW_BUY_DIGEST_MISMATCH"):
                    verify_single_buy_digest_rows(BuyDigestRows(*rows))
        finally:
            with admin.begin() as conn:
                assert conn.execute(drifted_risk, {**params, "reason": original_reason}).scalar_one() == risk_id

        changed = text("""
            UPDATE dayu_platform.shadow_cash_accounts SET balance_minor=:balance
            WHERE tenant_id=:tenant AND cash_account_id=:account
            RETURNING cash_account_id
        """)
        with admin.begin() as conn:
            account = conn.execute(text("""
                SELECT cash_account_id FROM dayu_platform.shadow_cash_accounts WHERE tenant_id=:tenant
            """), params).scalar_one()
            assert conn.execute(changed, {**params, "account": account, "balance": 1001}).scalar_one() == account
        try:
            v6._assert_rejected(app, _CALL, params, "23514", "SHADOW_BUY_OPENING_LEDGER_INVALID")
        finally:
            with admin.begin() as conn:
                assert conn.execute(changed, {**params, "account": account, "balance": 1000}).scalar_one() == account
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION {_BRIDGE}{inputs._ARGS} RESTRICT")
            _assert_private(conn)
    assert v6._snapshot(admin) == before
    assert _additional_rows(admin) == additional
