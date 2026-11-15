"""以相同领取验证隔离 PostgreSQL 的 SELL 原始来源、原生写入和 ACK 恢复。"""

from json import loads
from secrets import token_hex

import pytest
from psycopg import OperationalError as PsycopgOperationalError
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_sell_admission_job as admission
from tests.integration.investment import test_b0_staged_sell_admission_resources as resources
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment import test_b0_staged_sell_fill_t0_write as writer
from tests.integration.investment.sell_fill_fresh_source_fixture import seed_fresh_sell_fill_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_BRIDGE = "dayu_shadow_execution._fixture_execute_fresh_sell_fill_v1"
_SIGNATURE = "(uuid,uuid,uuid,uuid,bigint,text)"
_EXECUTE = "dayu_shadow_execution._execute_locked_sell_fill_t0_zero_v1"
_CALL = text(f"""
    SELECT {_BRIDGE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token)
""")
_DIRECT = text(f"""
    SELECT {_EXECUTE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint))
""")


def _install_fresh_bridge(admin: Engine) -> None:
    """装入原生写入候选和只接受原领取凭据的隔离测试入口。"""
    writer._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{_SIGNATURE} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $body$
            BEGIN
                PERFORM dayu_shadow_execution._check_execution_claim_v1_internal($1,$2,$3,$4,$5,$6,true);
                RETURN pg_catalog.to_jsonb({_EXECUTE}($1,$2,$3,$4,$5));
            END;
            $body$;
            ALTER FUNCTION {_BRIDGE}{_SIGNATURE} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{_SIGNATURE} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{_SIGNATURE} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)


def test_sell_fill_fresh_source_writes_and_replays_after_lost_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原应用 SELL 准入后，以新来源写入 T0 并在另一后台恢复实际 COMMIT ACK。"""
    admin, app = shadow_v6_candidate_pg
    fixture = seed_fresh_sell_fill_fixture(admin, app, monkeypatch, profile=prior._install(admin))
    params = fixture.params
    with app.begin() as conn:
        v6._tenant(conn, params)
        plan = conn.execute(prior._PLAN, params).scalar_one()
        assert (plan["effect_shell"]["effect_kind"], plan["effect_shell"]["economic_commit_ordinal"]) == ("FILL", 6)
        assert plan["fill_row"]["simulation_policy_sha256"] == fixture.config_sha256
        operation = loads(bytes.fromhex(plan["operation_bytes"].removeprefix("\\x")))
        assert operation[0] == "DAYU_STAGED_SELL_FILL_SOURCE_V1"
        assert operation[-5:] == ["2", "137", "274", "0", "0"]
    _install_fresh_bridge(admin)
    lease = fixture.store.heartbeat(fixture.scope, fixture.claim.lease).claim.lease
    params = {**params, "fence": lease.fence, "lease_token": lease.raw_token}
    v6._assert_rejected(
        app, _DIRECT, params, "42501", "permission denied for function _execute_locked_sell_fill_t0_zero_v1",
    )
    v6._assert_rejected(app, _CALL, {**params, "lease_token": token_hex(32)}, "55000", "SHADOW_CLAIM_LOST")
    with admin.begin() as conn:
        v6._tenant(conn, params)
        _, cash, lot, _ = resources._source_rows(conn, fixture.prior_obligation)
    before = writer._snapshot(admin, params)
    assert not before[writer._REPLAY] and not before[writer._WITNESS]

    first: dict[str, JsonValue] | None = None
    with admission._lose_ack(app, monkeypatch) as commits:
        with pytest.raises(OperationalError, match=writer._ACK) as dropped:
            with app.begin() as conn:
                v6._tenant(conn, params)
                first = conn.execute(_CALL, params).scalar_one()
                assert first is not None and first["replayed"] is False
    assert isinstance(dropped.value.orig, PsycopgOperationalError)
    assert len(commits) == 1 and first is not None
    after = writer._snapshot(admin, params)
    assert after["shadow_settlement_obligations"] == before["shadow_settlement_obligations"]
    assert len(after[writer._REPLAY]) == len(after[writer._WITNESS]) == 1
    with admin.begin() as conn:
        writer._verify_persisted(conn, params, cash, lot, first)
    lease = fixture.store.heartbeat(fixture.scope, lease).claim.lease
    params = {**params, "fence": lease.fence, "lease_token": lease.raw_token}
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != commits[0]
        assert conn.execute(_CALL, params).scalar_one() == {**first, "replayed": True}
    assert writer._snapshot(admin, params) == after
