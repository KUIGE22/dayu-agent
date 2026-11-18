"""用真实领取组合首笔 BUY 的原生前像与封存模拟意图。"""

from base64 import b64decode
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import o15_fill_history
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_admission_intent as admission
from tests.integration.investment import test_b0_shadow_buy_checkpoint_before as checkpoint
from tests.integration.investment import test_b0_shadow_buy_checkpoint_progression as progression
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as funding
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SCHEMA = "investment.shadow-buy-simulation-intent"
_CAPTURE = "dayu_shadow_execution._capture_locked_buy_admission_v1"
_BRIDGE = "dayu_shadow_execution._fixture_capture_locked_buy"
_READ = text(f"SELECT {_BRIDGE}({preflight._ARGS})")
_ACK_LOSS = "synthetic locked BUY capture commit acknowledgement loss"
_SOURCES = (
    (funding._ECONOMIC_SOURCE, funding._ECONOMIC_SHA),
    (funding._FUNDING_SOURCE, funding._FUNDING_SHA),
    (admission._RESERVE_SOURCE, admission._RESERVE_SHA),
    (admission._SOURCE, admission._SHA),
    (checkpoint._SOURCE, checkpoint._SHA),
    (progression._TREATMENT_FILE, progression._TREATMENT_SHA),
    (progression._PROPOSAL_FILE, progression._PROPOSAL_SHA),
    (funding._PLAN / "shadow-execution-late-claim.sql", "8eafe607e420617552c5ac29aa2b8c4105758af837cce7b5043e71474b86686d"),
    (funding._PLAN / "buy-admission-owner-plan.sql", "83ed50242b7eaaa477ff8c3396a9f4194398eced63eaf63563669405976ec3e9"),
    (funding._PLAN / "shadow-fill-intent.sql", "aeb66654bad25e6c8e2f49b4e4e4be7a287fb20337c4fd7b713af7d5d3a09424"),
    (funding._PLAN / "buy-admission-locked-capture.sql", "2ab4bd4da2ce344791da4e0583c0c9fb78388c5d112c19cc563dfeecc1204260"),
)


def _install(admin: Engine) -> None:
    """按已固定的合成来源、原 O44 后继和锁后前像候选顺序安装。"""
    sources._install(admin)
    with admin.begin() as conn:
        successor = codec._pinned(codec._SUCCESSOR, codec._SUCCESSOR_SHA).decode()
        conn.exec_driver_sql(successor.replace("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION "),
                             execution_options=archive._NO_PARAMETERS)
        for path, digest in _SOURCES:
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            GRANT SELECT ON dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,
                dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations,
                dayu_platform.execution_effect_bundles,dayu_platform.shadow_projection_receipts TO {v6._OWNER};
            GRANT UPDATE (row_version) ON dayu_platform.unit_arm_continuation_checkpoints,
                dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,
                dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT INSERT ON dayu_platform.shadow_projection_receipts TO {v6._OWNER};
            GRANT UPDATE (projection_receipt_sha256) ON dayu_platform.shadow_projection_receipts TO {v6._OWNER};
            GRANT SELECT ON dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings
                TO {v6._OWNER};
            CREATE FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $$
            DECLARE captured record;
                    q48 dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
                    source record;
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1($1,$2,$3,$4,$5,$6);
                q48:=dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1($1,$2,$3,$4,$5,$6);
                IF q48.state='TREATMENT_TERMINAL' THEN
                    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_single_buy_population_v1($1,$2);
                    PERFORM dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(q48,source.line,source.risk);
                END IF;
                SELECT * INTO STRICT captured FROM {_CAPTURE}($1,$2,$3,$4,$5);
                RETURN pg_catalog.to_jsonb(captured);
            END;
            $$;
            ALTER FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)


def _seed(
    conn: Connection, proposal: Row, *, captures: dict[str, JsonValue | bytes], next_open: datetime = sources._NEXT_OPEN,
) -> str:
    """组合现有原生夹具，保留同一配置的实际 Q04、开仓账本与 R19 策略。"""
    digest = sources._seal_sources(conn, proposal, captures=captures, mode="candidate", next_open=next_open)
    o15_fill_history._seed_zero_fee_policy(conn, proposal)
    policy_bytes = conn.execute(text("""
        SELECT p.policy_bytes FROM dayu_platform.quant_policy_snapshots p WHERE p.tenant_id=:tenant_id
    """), proposal).scalar_one()
    policy = loads(policy_bytes)
    policy["reference_max_age_microseconds"] = 2_000_000
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:policy_bytes WHERE tenant_id=:tenant_id
    """), {**proposal, "policy_bytes": codec._canonical(policy)}).rowcount == 1
    funding._seed_opening_funding(conn, proposal, balance=1000)
    return digest


def _issued_locked_capture(
    admin: Engine, app: Engine, *, next_open: datetime = sources._NEXT_OPEN,
    issue_only: bool = False,
    source_callback: Callable[[Connection, Row, dict[str, JsonValue | bytes]], None] | None = None,
    grant_base: int = v6._DEFAULT_GRANT_BASE,
) -> tuple[Row, dict[str, JsonValue | bytes], str]:
    """发布合成配置和来源，通过原入口领取对应 BUY。

    Args:
        admin: 隔离管理引擎。
        app: 受限应用引擎。
        next_open: 合成日历的下一市场开盘时间。
        issue_only: 在真实签发后把领取交给调用方。
        source_callback: 领取前在隔离库补足合成已批准来源。
        grant_base: 全库唯一的合成授权身份基数。
    Returns:
        实际领取绑定、合成来源和配置摘要。
    Raises:
        AssertionError: 合成来源结构或摘要类型不符。
        DBAPIError: PostgreSQL 拒绝发布或领取。
    """
    captures: dict[str, JsonValue | bytes] = {}
    def seed(conn: Connection, proposal: Row) -> str:
        """固定原合成种子，再添加当前回归需要的真实来源行。"""
        digest = _seed(conn, proposal, captures=captures, next_open=next_open)
        if source_callback is not None:
            source_callback(conn, proposal, captures)
        return digest

    params, _ = v6._seed_request(admin, seal_fixture=seed, grant_base=grant_base)
    tenant = params["tenant"]
    assert isinstance(tenant, UUID)
    document, identities = captures["document"], captures["identities"]
    assert isinstance(document, dict) and isinstance(identities, list)
    with binding._publisher_engine(admin) as (publisher, login):
        with admin.begin() as conn:
            release = binding._release(conn, tenant, login, document, version=1)
            digest = release["config_hash"]
            assert isinstance(digest, str)
            for source in identities:
                assert isinstance(source, dict)
                sources._approve(conn, tenant, digest, source)
        with publisher.begin() as conn:
            binding._scope_publisher(conn, release)
            conn.execute(binding._PUBLISH, release).one()
            conn.execute(binding._ACTIVATE, binding._activate_params(release, expected=(None, None, None))).one()
    if issue_only:
        with app.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
        return params, captures, digest
    return sources._issue_and_claim(app, params), captures, digest


def test_locked_buy_capture_seals_and_replays_without_economic_writes(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从真实领取验证稳定封存字节、原生前像和普通应用权限。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    claim, captures, digest = _issued_locked_capture(admin, app)
    before = v6._snapshot(admin)
    with admin.begin() as conn:
        assert conn.execute(progression._ROW, claim).one_or_none() is None
    driver_commit = app.dialect.do_commit
    with app.connect() as conn:
        writer = conn.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """提交持久来源后仅对该合成写连接丢弃确认。"""
            driver_commit(connection)
            if connection.driver_connection is writer:
                raise OSError(_ACK_LOSS)

        transaction = conn.begin()
        v6._tenant(conn, claim)
        result = conn.execute(_READ, claim).scalar_one()
        assert isinstance(result, dict)
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                transaction.commit()
        conn.invalidate()
    app.dispose()
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(_READ, claim).scalar_one() == result
        with admin.begin() as observer:
            observer.exec_driver_sql("SET LOCAL lock_timeout='200ms'")
            for relation in ("shadow_portfolios", "shadow_cash_accounts", "shadow_position_lots",
                             "unit_arm_continuation_checkpoints"):
                with pytest.raises(DBAPIError) as contended, observer.begin_nested():
                    observer.execute(text(f"""
                        SELECT tenant_id FROM dayu_platform.{relation} WHERE tenant_id=:tenant FOR UPDATE
                    """), claim).scalar_one()
                runtime._assert_rejection(contended.value, "55P03", "canceling statement due to lock timeout")
        assert conn.execute(text("""
            SELECT artifact_id FROM dayu_platform.quant_artifacts WHERE tenant_id=:tenant AND schema_name=:schema
        """), {**claim, "schema": _SCHEMA}).one_or_none() is None

    artifact = result["simulation_artifact"]
    assert artifact["state"] == "SEALED" and artifact["row_version"] == 2
    raw = bytes.fromhex(artifact["inline_bytes"][2:])
    sealed = loads(raw)
    assert sha256(raw).hexdigest() == artifact["artifact_content_sha256"]
    assert sealed["decision"] == "CANDIDATE" and sealed["request"]["request_id"] == str(claim["request"])
    assert sealed["config"]["config_hash"] == digest
    assert b64decode(sealed["market"]["resolved_raw_bytes"], validate=True) == captures["quote_raw"]
    assert b64decode(sealed["tradability"]["resolved_raw_bytes"], validate=True) == captures["trading_raw"]
    assert str(claim["lease_token"]).encode() not in raw
    assert result["checkpoint_before"]["state"] == "PROPOSAL_INCLUDED"
    assert result["checkpoint_before"]["row_version"] == 2
    assert result["portfolio_before"]["head_economic_commit_ordinal"] == 1
    assert result["cash_before"]["balance_minor"] == 1000
    assert len(result["lots_before"]) == 1 and result["reservations_before"] == []
    assert result["reserve_plan"]["reserve_amount_minor"] == 274
    assert len(result["economic_before"]) >= 2
    with admin.begin() as conn:
        persisted_checkpoint, valid_hash = conn.execute(progression._ROW, claim).one()
        assert valid_hash and loads(persisted_checkpoint) == result["checkpoint_before"]
        assert conn.execute(text("""
            SELECT count(*) FROM dayu_platform.quant_artifacts WHERE tenant_id=:tenant AND schema_name=:schema
        """), {**claim, "schema": _SCHEMA}).scalar_one() == 1
        conn.exec_driver_sql(f"DROP FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RESTRICT")
    with admin.begin() as conn:
        with pytest.raises(DBAPIError) as changed, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.quant_artifacts SET inline_bytes=decode('00','hex')
                WHERE tenant_id=:tenant AND schema_name=:schema
            """), {**claim, "schema": _SCHEMA})
        runtime._assert_rejection(changed.value, "23514", "SHADOW_BUY_SIMULATION_INTENT_IMMUTABLE")
    assert v6._snapshot(admin) == before
