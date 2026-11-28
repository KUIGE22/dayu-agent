"""验证只在隔离库启用的零费用 SELL T0 原生写入及 ACK 恢复。"""

from hashlib import sha256
from json import dumps, loads
from secrets import token_hex

import pytest
from psycopg import OperationalError as PsycopgOperationalError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import JobClaim
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment import test_b0_staged_sell_admission_commit as commit
from tests.integration.investment import test_b0_staged_sell_admission_job as admission
from tests.integration.investment import test_b0_staged_sell_admission_resources as resources
from tests.integration.investment import test_b0_staged_sell_fill_fee_population as fees
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PINS = (
    (fees._SQL, fees._PIN),
    (fees._Q48_SQL, fees._Q48_PIN),
    ("sell-fill-effect-manifest.sql", "4cc12c7697341aa0fbc6d480d01a66fc7547e74f859880c5dc4530ebb2796f4c"),
    ("sell-fill-t0-positive-native.sql", "eca5e4eb5bff8a8f1695bdbed74037ca3a79e31ffc9463984c2163ab04e12608"),
    (fees._Q18_SQL, fees._Q18_PIN),
    ("sell-fill-t0-surplus-native.sql", "4285a4611dff5ce83b1fbe63e27a854c72bf0479c64b63bed055f45036ac68df"),
    ("sell-fill-t0-native-install.sql", "d13ccfdef9a14ddf251cde8bc5c6d4718df53a379530f349ad0d709cf9067946"),
    ("sell-fill-t0-write.sql", "112900fda11adf12c54905e3c844e12ba1acd3b48c451088e4b050def1eddc2b"),
)
_Q18_ARCHIVE = "full88-P2a-C9-transition-authoring-20261024/q018-storage.sql"
_Q18_PIN = "9af7426eeb58cdf53d024b8883350b9fe04b958c61dff471e3c4f2819d32863d"
_Q18_BODY = "262c22a338bafd7f5c5e5b54effd47774a1a1ff36a45a3e1cb264b8ac2458273"
_WRITE = "dayu_shadow_execution._write_sell_fill_t0_v1"
_BRIDGE = "dayu_shadow_execution._fixture_write_sell_fill_t0"
_BRIDGE_ARGS = "(uuid,uuid,uuid,uuid,bigint,text,jsonb)"
_REPLAY = "dayu_shadow_execution.sell_fill_t0_replay_v1"
_WITNESS = "dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1"
_FEE_WITNESS = "dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1"
_CALL = text(f"""
    SELECT {_BRIDGE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token,CAST(:candidate AS jsonb))
""")
_DIRECT = text(f"""
    SELECT {_WRITE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint),
        NULL::dayu_shadow_execution.sell_fill_candidate_plan_v1)
""")
_LATE_ABORT = "SYNTHETIC_SELL_T0_ROLLBACK_AFTER_O44"
_ACK = "synthetic protected SELL commit acknowledgement loss"
_HEAD_GUARD = """
    CREATE FUNCTION dayu_shadow_execution._fixture_assert_sell_t0_q15_cut()
    RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
    SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
    DECLARE subjects text[]; distinct_clocks bigint; reservation_count integer;
    BEGIN
        SELECT e.expected_reservation_delta_count INTO STRICT reservation_count
        FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
               e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.effect_kind,
               e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256)
            =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,NEW.arm_id,NEW.arm_code,
              NEW.portfolio_id,NEW.portfolio_version,NEW.portfolio_sha256,'FILL',
              NEW.head_economic_commit_ordinal,NEW.head_economic_manifest_root_sha256,NEW.head_economic_commit_sha256);
        SELECT array_agg(r.subject_kind::text ORDER BY r.subject_kind::text COLLATE "C"),count(DISTINCT r.created_at)
        INTO subjects,distinct_clocks
        FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
               r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
               r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256)
            =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,NEW.arm_id,NEW.arm_code,
              NEW.portfolio_id,NEW.portfolio_version,NEW.portfolio_sha256,
              NEW.head_economic_commit_ordinal,NEW.head_economic_manifest_root_sha256,NEW.head_economic_commit_sha256);
        IF OLD.head_economic_commit_ordinal<>5 OR reservation_count NOT IN (1,2)
            OR subjects IS DISTINCT FROM ARRAY['ECONOMIC_COMMIT','LOT']||array_fill('RESERVATION'::text,ARRAY[reservation_count])
            OR distinct_clocks<>1 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_Q15_BEFORE_O44';
        END IF;
        IF current_setting('test.sell_t0_late_abort',true)='on' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_SELL_T0_ROLLBACK_AFTER_O44';
        END IF;
        RETURN NEW;
    END;
    $body$;
    REVOKE ALL ON FUNCTION dayu_shadow_execution._fixture_assert_sell_t0_q15_cut() FROM PUBLIC;
    CREATE TRIGGER fixture_assert_sell_t0_q15_cut
    BEFORE UPDATE OF head_economic_commit_ordinal ON dayu_platform.shadow_portfolios
    FOR EACH ROW WHEN (NEW.head_economic_commit_ordinal=6)
    EXECUTE FUNCTION dayu_shadow_execution._fixture_assert_sell_t0_q15_cut();
    ALTER TABLE dayu_platform.shadow_portfolios ENABLE ALWAYS TRIGGER fixture_assert_sell_t0_q15_cut;
"""


def _install_q18(conn: Connection) -> None:
    """在原生准入完成后按冻结体和触发器语义装入 Q18 原守卫。"""
    if conn.exec_driver_sql("SELECT to_regprocedure('dayu_platform.guard_q018_storage_v1()')").scalar_one() is None:
        conn.exec_driver_sql(archive._archived_sql(_Q18_ARCHIVE, _Q18_PIN).decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        ALTER FUNCTION dayu_platform.guard_q018_storage_v1() OWNER TO dayu_platform_function_owner;
        REVOKE ALL ON FUNCTION dayu_platform.guard_q018_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
        DO $fixture$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_trigger
                WHERE tgrelid='dayu_platform.shadow_reservations'::regclass AND tgname='tr_q018_storage_v1'
            ) THEN
                CREATE TRIGGER tr_q018_storage_v1 BEFORE UPDATE OR DELETE ON dayu_platform.shadow_reservations
                FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q018_storage_v1();
            END IF;
        END;
        $fixture$;
        ALTER TABLE dayu_platform.shadow_reservations ENABLE ALWAYS TRIGGER tr_q018_storage_v1;
    """, execution_options=archive._NO_PARAMETERS)
    assert conn.execute(text("""
        SELECT t.tgtype,t.tgenabled,p.prosecdef,pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
        FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
        WHERE (t.tgrelid,t.tgname,t.tgfoid)
            =('dayu_platform.shadow_reservations'::regclass,'tr_q018_storage_v1',
              'dayu_platform.guard_q018_storage_v1()'::regprocedure)
    """)).one() == (27, "A", True, _Q18_BODY)


def _install(admin: Engine) -> None:
    """在原应用 BUY、O15 和 SELL 准入已提交后共装 T0 候选。"""
    with admin.begin() as conn:
        _install_q18(conn)
        for filename, pin in _PINS:
            staged._install_candidate(conn, filename, pin)
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{_BRIDGE_ARGS} RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
            DECLARE candidate dayu_shadow_execution.sell_fill_candidate_plan_v1;
            BEGIN
                PERFORM dayu_shadow_execution._check_execution_claim_v1_internal($1,$2,$3,$4,$5,$6,true);
                IF $7 IS NOT NULL THEN
                    candidate:=pg_catalog.jsonb_populate_record(candidate,$7);
                END IF;
                RETURN pg_catalog.to_jsonb({_WRITE}($1,$2,$3,$4,$5,candidate));
            END;
            $body$;
            ALTER FUNCTION {_BRIDGE}{_BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{_BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{_BRIDGE_ARGS} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(_HEAD_GUARD, execution_options=archive._NO_PARAMETERS)


def _capture_real_claims(monkeypatch: pytest.MonkeyPatch) -> list[tuple[TenantScope, JobClaim]]:
    """捕获真实 JobStore 返回的原始领取能力，不改变 claim 或 SQL 验证。"""
    received: list[tuple[TenantScope, JobClaim]] = []

    class _CapturingJobStore(PostgresJobStore):
        """只包装旧夹具使用的客户端，保留原生领取与凭据校验。"""

        def claim(self, scope: TenantScope, worker_id: str) -> JobClaim | None:
            """保存实际返回的领取对象，原方法拒绝时保留结果。"""
            claim = super().claim(scope, worker_id)
            if claim is not None:
                received.append((scope, claim))
            return claim

    monkeypatch.setattr(prior, "PostgresJobStore", _CapturingJobStore)
    return received


def _snapshot(admin: Engine, params: Row) -> dict[str, tuple[str, ...]]:
    """读取特定组合的经济数据和同租户不可变 T0 回执。"""
    rows = resources._snapshot(admin, params)
    with admin.connect() as conn:
        for relation in (_REPLAY, _WITNESS, _FEE_WITNESS):
            rows[relation] = tuple(conn.execute(text(f"""
                SELECT to_jsonb(r)::text FROM {relation} r WHERE r.tenant_id=:tenant ORDER BY 1
            """), params).scalars())
    return rows


def _call(app: Engine, params: Row) -> tuple[int, dict[str, JsonValue]]:
    """使用原 app 登录及隔离桥，提交并返回服务端结果和实际 backend PID。"""
    with app.begin() as conn:
        v6._tenant(conn, params)
        backend = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        output = conn.execute(_CALL, params).scalar_one()
        assert isinstance(backend, int) and isinstance(output, dict)
    return backend, output


def _verify_ledger(conn: Connection, effect: Row) -> list[Row]:
    """独立调用原 G04 并核对实际 Q19 与 Q20 借贷人口。"""
    plan = conn.execute(text("""
        SELECT dayu_platform._ledger_effect_plan_v2(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version)
    """), effect).scalar_one()
    assert [(tx["role"], tx["amount"]) for tx in plan] == [("FILL_CASH_SELL", "274"), ("FILL_POSITION_SELL", "2")]
    txs = [dict(r) for r in conn.execute(text("""
        SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
             =(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version,:effect_bundle_sha256)
        ORDER BY t.economic_transaction_ordinal
    """), effect).mappings()]
    assert [(row["transaction_kind"], row["transaction_amount_minor"]) for row in txs] == [
        ("FILL_CASH", 274), ("FILL_POSITION", 2),
    ]
    for i, (tx, accounts) in enumerate(zip(txs, (
        ("CASH_AVAILABLE", "SYSTEM_EQUITY"), ("SYSTEM_EQUITY", "POSITION_RESERVED"),
    ), strict=True)):
        assert tx["economic_transaction_ordinal"] == i
        assert tx["economic_commit_ordinal"] == 6
        amount = tx["transaction_amount_minor"]
        assert conn.execute(text("""
            SELECT posting_ordinal,account_kind,debit,credit
            FROM dayu_platform.shadow_ledger_postings
            WHERE (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
                =(:tenant_id,:ledger_transaction_id,:transaction_version,:transaction_fingerprint)
            ORDER BY posting_ordinal
        """), tx).all() == [(0, accounts[0], amount, 0), (1, accounts[1], 0, amount)]
    return txs


def _verify_persisted(
    conn: Connection, params: Row, cash_before: Row, lot_before: Row, result: dict[str, JsonValue],
) -> None:
    """核验 Q15/Q16/Q17/Q18、原生成交行、回执和全部 Q74 子项。"""
    v6._tenant(conn, params)
    admission_effect, effect = commit._read_rows(conn, "execution_effect_bundles", params, "economic_commit_ordinal")
    assert (admission_effect["effect_kind"], admission_effect["economic_commit_ordinal"]) == ("ADMISSION", 5)
    assert (effect["effect_kind"], effect["economic_commit_ordinal"], effect["expected_settlement_obligation_count"]) == (
        "FILL", 6, 0,
    )
    assert (effect["expected_ledger_transaction_count"], effect["expected_ledger_posting_count"]) == (2, 4)
    q44, = commit._read_rows(conn, "shadow_orders", params, "order_version")
    assert (q44["side"], q44["state"], q44["row_version"], q44["filled_quantity"]) == ("SELL", "FILLED", 3, 2)
    assert q44["closed_at"] == effect["created_at"]
    assert q44["last_effect_bundle_sha256"] == effect["effect_bundle_sha256"]
    events = commit._read_rows(conn, "shadow_order_events", params, "event_ordinal")
    assert [(row["event_ordinal"], row["event_kind"]) for row in events] == [(0, "CREATED"), (1, "ACCEPTED"), (2, "FILLED")]
    fill, = commit._read_rows(conn, "shadow_fills", params, "fill_ordinal")
    fee, = commit._read_rows(conn, "shadow_fee_accruals", params, "fee_ordinal")
    assert (fill["fill_side"], fill["quantity"], fill["price_minor"], fill["notional_minor"]) == ("SELL", 2, 137, 274)
    assert (fee["incremental_fee_minor"], fee["fee_accrual_transaction_id"], fee["fee_settlement_transaction_id"]) == (0, None, None)
    assert all(row["effect_bundle_sha256"] == effect["effect_bundle_sha256"] for row in (events[-1], fill, fee))
    checkpoint, = commit._read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
    assert (checkpoint["state"], checkpoint["row_version"], checkpoint["closed_at"]) == ("SETTLED", 3, effect["created_at"])
    assert checkpoint["last_effect_bundle_sha256"] == effect["effect_bundle_sha256"]
    assert conn.execute(text("""
        SELECT dayu_platform._normal_settlement_q048_hash_v1_internal(c)
        FROM dayu_platform.unit_arm_continuation_checkpoints c
        WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
    """), checkpoint).scalar_one() == checkpoint["checkpoint_sha256"]
    portfolio, cash, lot, lot_receipt = resources._source_rows(conn, {**params, **lot_before})
    assert portfolio["head_economic_commit_ordinal"] == 6
    assert portfolio["head_economic_commit_sha256"] == effect["economic_commit_sha256"]
    assert int(str(cash["balance_minor"])) == int(str(cash_before["balance_minor"])) + 274
    assert cash["reserved_minor"] == cash_before["reserved_minor"] == 0
    assert cash["row_version"] == int(str(cash_before["row_version"])) + 1
    assert cash["ledger_cursor"] == int(str(cash_before["ledger_cursor"])) + 1
    assert lot["quantity"] == lot_before["quantity"]
    assert lot["lot_creation_sha256"] == lot_before["lot_creation_sha256"]
    assert lot["row_version"] == int(str(lot_before["row_version"])) + 1
    assert int(str(lot["settled_quantity"])) == int(str(lot_before["settled_quantity"])) - 2
    assert int(str(lot["reserved_quantity"])) == int(str(lot_before["reserved_quantity"])) - 2
    reservation, = commit._read_rows(conn, "shadow_reservations", params, "reservation_id")
    assert (reservation["reservation_purpose"], reservation["state"], reservation["closed_at"]) == (
        "SELL_QUANTITY", "CONSUMED", effect["created_at"],
    )
    assert (reservation["filled_amount"], reservation["remaining_amount"], reservation["released_amount"]) == (2, 0, 0)
    assert reservation["row_version"] == 2
    anchors = commit._read_new_anchors(conn, params, effect)
    assert [r["subject_kind"] for r in anchors] == ["ECONOMIC_COMMIT", "LOT", "RESERVATION"]
    authority, observation, reserved_observation = anchors
    assert (authority["prior_commit_ordinal"], authority["economic_operation_kind"]) == (5, "FILL")
    assert authority["prior_commit_sha256"] == admission_effect["economic_commit_sha256"]
    assert lot_receipt == observation and observation["observed_projection_sha256"] == lot["projection_sha256"]
    assert reserved_observation["reservation_id"] == reservation["reservation_id"]
    assert reserved_observation["observed_projection_sha256"] == reservation["projection_sha256"]
    assert all(row["created_at"] == effect["created_at"] for row in anchors)
    txs = _verify_ledger(conn, effect)
    document = result["result_bytes"]
    assert isinstance(document, str) and document.startswith("\\x")
    raw = bytes.fromhex(document.removeprefix("\\x"))
    assert sha256(raw).hexdigest() == result["result_sha256"]
    parsed = loads(raw)
    assert [r["effect_id"] for r in parsed["effects"]] == [str(effect["execution_effect_bundle_id"])]
    assert [r["transaction_fingerprint"] for r in parsed["transactions"]] == [r["transaction_fingerprint"] for r in txs]
    assert conn.execute(text(f"""
        SELECT (r.result).result_sha256 FROM {_REPLAY} r WHERE (r.tenant_id,r.request_id)=(:tenant,:request)
    """), params).scalar_one() == result["result_sha256"]


def test_staged_sell_fill_t0_writes_and_replays_after_native_commit_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从真实已准入 SELL 写入零费用 T0 并核对原生整笔重复保护。"""
    admin, app = shadow_v6_candidate_pg
    real_claims = _capture_real_claims(monkeypatch)
    with prior._retained_sell_fill_component(admin, app, monkeypatch, 0) as source:
        candidate = source.conn.execute(prior._PROJECT, source.params).scalar_one()
        assert isinstance(candidate, dict)
        args = dict(source.params)
        cash, lot = source.cash, source.lot
    scope, claim = next((scope, claim) for scope, claim in real_claims if claim.job_id == args["job"])
    _install(admin)
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    claim = store.heartbeat(scope, claim.lease).claim
    args.update(attempt=claim.attempt_id, fence=claim.lease.fence, lease_token=claim.lease.raw_token, candidate=dumps(candidate))
    before = _snapshot(admin, args)
    v6._assert_rejected(app, _DIRECT, args, "42501", "permission denied for function _write_sell_fill_t0_v1")
    v6._assert_rejected(app, _CALL, {**args, "lease_token": token_hex(32)}, "55000", "SHADOW_CLAIM_LOST")
    with app.begin() as conn:
        v6._tenant(conn, args)
        conn.exec_driver_sql("SET LOCAL test.sell_t0_late_abort='on'")
        with pytest.raises(DBAPIError) as aborted, conn.begin_nested():
            conn.execute(_CALL, args).one()
        economic._assert_rejection(aborted.value, "23514", _LATE_ABORT)
    assert _snapshot(admin, args) == before
    store.heartbeat(scope, claim.lease)

    first: dict[str, JsonValue] | None = None
    with admission._lose_ack(app, monkeypatch) as commits:
        with pytest.raises(OperationalError, match=_ACK) as dropped:
            with app.begin() as conn:
                v6._tenant(conn, args)
                first = conn.execute(_CALL, args).scalar_one()
                assert isinstance(first, dict) and first["replayed"] is False
    assert len(commits) == 1 and first is not None
    assert isinstance(dropped.value.orig, PsycopgOperationalError)
    after = _snapshot(admin, args)
    assert after["shadow_settlement_obligations"] == before["shadow_settlement_obligations"]
    assert len(after[_REPLAY]) == len(after[_WITNESS]) == 1
    with admin.begin() as conn:
        _verify_persisted(conn, args, cash, lot, first)
    store.heartbeat(scope, claim.lease)
    replay_pid, replay = _call(app, {**args, "candidate": None})
    assert replay_pid != commits[0] and replay == {**first, "replayed": True}
    conflict = dumps({**candidate, "operation_bytes": "\\x6368616e676564"})
    v6._assert_rejected(app, _CALL, {**args, "candidate": conflict}, "23505", "SHADOW_REQUEST_CONFLICT")
    assert _call(app, {**args, "candidate": None})[1] == replay
    assert _snapshot(admin, args) == after
