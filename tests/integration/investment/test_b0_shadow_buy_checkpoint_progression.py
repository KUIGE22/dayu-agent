"""用真实 BUY 领取推动合成 Q48 前态的两条私有写路径。"""

from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage._shadow_buy_digests import read_and_verify_single_buy_digests
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_admission_intent as admission
from tests.integration.investment import test_b0_shadow_buy_checkpoint_before as before
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as inputs
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SCHEMA = inputs._SCHEMA
_TREATMENT = f"{_SCHEMA}._materialize_buy_treatment_checkpoint_v1"
_PROPOSAL = f"{_SCHEMA}._advance_buy_checkpoint_proposal_ready_v1"
_PROPOSAL_TYPES = (
    "dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts"
)
_TREATMENT_FILE = inputs._PLAN / "buy-checkpoint-treatment.sql"
_TREATMENT_SHA = "ac074271a37c0e5cddae96bb21a6c210bf54330e5b124bb84abb50037d6a3ee0"
_PROPOSAL_FILE = inputs._PLAN / "buy-admission-checkpoint-proposal-ready.sql"
_PROPOSAL_SHA = "c9844749154cd4aa98904be9bd0161354be75bcefbfffd4f4c722eb88035eef0"
_ARCHIVED_STORAGE_GUARD = "full88-P2a-C9-transition-authoring-20261024/q048-storage.sql"
_ARCHIVED_STORAGE_GUARD_SHA = "98b9af0196d4ec78b5205058aadfdc4861bc3c81d55aab5e8e8372c4e5a8088d"
_TREATMENT_BRIDGE = f"{_SCHEMA}._fixture_materialize_buy_treatment"
_PROPOSAL_BRIDGE = f"{_SCHEMA}._fixture_advance_buy_proposal"
_PROPOSAL_ARGS = "(uuid,uuid,uuid,uuid,bigint,text,jsonb,jsonb)"
_HISTORY = "dayu_platform._fixture_q48_transitions"
_PROPOSAL_INVALID = "SHADOW_BUY_CHECKPOINT_PROPOSAL_READY_INVALID"
_ACK_LOSS = "synthetic Q48 proposal COMMIT acknowledgement loss"
_MATERIALIZE = text(f"SELECT {_TREATMENT_BRIDGE}({preflight._ARGS})")
_ADVANCE = text(f"SELECT {_PROPOSAL_BRIDGE}({preflight._ARGS},CAST(:before AS jsonb),CAST(:line_override AS jsonb))")
_OBSERVED = text(f"""
    SELECT prior_state,state,row_version,valid_hash FROM {_HISTORY}
    WHERE tenant_id=:tenant ORDER BY sequence
""")
_ROW = text(f"""
    SELECT pg_catalog.row_to_json(q)::text,
           q.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(q)
    FROM {before._CHECKPOINT} q WHERE q.tenant_id=:tenant
""")
_TRIGGER = f"""
CREATE TABLE {_HISTORY} (
    sequence bigint GENERATED ALWAYS AS IDENTITY,tenant_id uuid,prior_state text,state text,row_version bigint,
    valid_hash boolean
);
CREATE FUNCTION dayu_platform._fixture_record_q48_transition() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,dayu_platform,pg_temp
AS $$
BEGIN
    INSERT INTO {_HISTORY}(tenant_id,prior_state,state,row_version,valid_hash)
    VALUES (NEW.tenant_id,CASE WHEN TG_OP='INSERT' THEN NULL ELSE OLD.state END,
            NEW.state,NEW.row_version,NEW.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(NEW));
    RETURN NEW;
END
$$;
CREATE TRIGGER fixture_record_q48_transition AFTER INSERT OR UPDATE ON {before._CHECKPOINT}
FOR EACH ROW EXECUTE FUNCTION dayu_platform._fixture_record_q48_transition();
"""
_INSTALL_BRIDGES = f"""
CREATE FUNCTION {_TREATMENT_BRIDGE}{inputs._ARGS} RETURNS text
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $$ SELECT pg_catalog.row_to_json({_TREATMENT}($1,$2,$3,$4,$5,$6))::text $$;
ALTER FUNCTION {_TREATMENT_BRIDGE}{inputs._ARGS} OWNER TO {v6._OWNER};
REVOKE ALL ON FUNCTION {_TREATMENT_BRIDGE}{inputs._ARGS} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_TREATMENT_BRIDGE}{inputs._ARGS} TO dayu_platform_app;

CREATE FUNCTION {_PROPOSAL_BRIDGE}{_PROPOSAL_ARGS} RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $$
DECLARE source record;
BEGIN
    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_admitted_single_buy_v1($1,$2,$3,$4,$5,$6);
    RETURN pg_catalog.row_to_json({_PROPOSAL}(
        pg_catalog.jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,$7),
        pg_catalog.jsonb_populate_record(source.line::dayu_platform.trade_proposal_lines,$8),
        source.risk::dayu_platform.risk_verdicts))::text;
END
$$;
ALTER FUNCTION {_PROPOSAL_BRIDGE}{_PROPOSAL_ARGS} OWNER TO {v6._OWNER};
REVOKE ALL ON FUNCTION {_PROPOSAL_BRIDGE}{_PROPOSAL_ARGS} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_PROPOSAL_BRIDGE}{_PROPOSAL_ARGS} TO dayu_platform_app;
"""


def _install(admin: Engine) -> None:
    """装入固定 Q48 私有候选及仅本测试使用的观察入口。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
    Returns:
        无。
    Raises:
        AssertionError: SQL 摘要失配。
        DBAPIError: 原生安装失败。
    """
    before._install(admin)
    with admin.begin() as conn:
        for path, digest in ((_TREATMENT_FILE, _TREATMENT_SHA), (_PROPOSAL_FILE, _PROPOSAL_SHA)):
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        # 仅挂载冻结的物理更新守卫。原 deferred evidence 例程另有独立来源要求。
        guard = archive._archived_sql(_ARCHIVED_STORAGE_GUARD, _ARCHIVED_STORAGE_GUARD_SHA)
        conn.exec_driver_sql(guard.decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            CREATE TRIGGER fixture_q48_storage_guard BEFORE UPDATE ON {before._CHECKPOINT}
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1()
        """)
        conn.exec_driver_sql(_TRIGGER, execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(_INSTALL_BRIDGES, execution_options=archive._NO_PARAMETERS)


def _checkpoint(raw: str) -> dict[str, JsonValue]:
    """读取 PostgreSQL 原生复合值的全部键和值。

    Args:
        raw: 原生 row_to_json 的文本。
    Returns:
        完整原生检查点。
    Raises:
        AssertionError: 返回对象形状不一致。
        ValueError: 数据无法解析。
    """
    document: JsonValue = loads(raw)
    assert isinstance(document, dict)
    return document


def _assert_observed(conn: Connection, params: Row, expected: tuple[tuple[str | int | bool | None, ...], ...]) -> None:
    """核对实际写触发器观测的顺序、版本和原始摘要。

    Args:
        conn: 隔离管理员连接。
        params: 当前合成租户范围。
        expected: 各状态变迁的预期原生事实。
    Returns:
        无。
    Raises:
        AssertionError: 事件或顺序不符。
        DBAPIError: 无法读回观察结果。
    """
    assert tuple(tuple(row) for row in conn.execute(_OBSERVED, params)) == expected


def test_claim_drives_native_q48_progression_and_exact_replay(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实应用领取后从空 Q48 前缀推进，并验证重放与后验失败回滚。

    Args:
        shadow_v6_candidate_pg: 原物理表和受限应用角色的隔离 PostgreSQL。
        monkeypatch: 隔离应用引擎的真实提交确认故障注入。
    Returns:
        无。
    Raises:
        AssertionError: Q48 状态、CAS、原哈希或经济快照不符。
        DBAPIError: 意外的数据库错误。
    """
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    params, _ = inputs._issued_claim(admin, app, 1000)
    unchanged = v6._snapshot(admin)
    extra_before = {name: rows for name, rows in admission._additional_rows(admin).items()
                    if name != "unit_arm_continuation_checkpoints"}
    with admin.begin() as conn:
        assert conn.execute(_ROW, params).one_or_none() is None
        source = conn.execute(before._KEYS, params).mappings().one()
        assert source["arm_code"] == "Q0"
        tenant, request = params["tenant"], params["request"]
        assert isinstance(tenant, UUID) and isinstance(request, UUID)
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        retained_c0 = read_and_verify_single_buy_digests(conn, tenant, request)
        assert loads(retained_c0.line)["line_sha256"] == source["line_sha256"]
    v6._assert_rejected(
        app, text(f"SELECT {_TREATMENT}({preflight._ARGS})"),
        params, "42501", "permission denied for function _materialize_buy_treatment_checkpoint_v1",
    )
    v6._assert_rejected(
        app, text(f"SELECT {_PROPOSAL}(NULL::dayu_platform.unit_arm_continuation_checkpoints,"
                  "NULL::dayu_platform.trade_proposal_lines,NULL::dayu_platform.risk_verdicts)"),
        params, "42501", "permission denied for function _advance_buy_checkpoint_proposal_ready_v1",
    )
    token = str(params["lease_token"])
    wrong = ("1" if token.startswith("0") else "0") + token[1:]
    v6._assert_rejected(app, _MATERIALIZE, {**params, "lease_token": wrong}, "55000", "SHADOW_CLAIM_LOST")

    try:
        with app.begin() as conn:
            v6._tenant(conn, params)
            treatment = conn.execute(_MATERIALIZE, params).scalar_one()
            assert isinstance(treatment, str)
        treated = _checkpoint(treatment)
        assert (treated["state"], treated["row_version"], treated["checkpoint_version"]) == ("TREATMENT_TERMINAL", 1, 1)
        assert treated["execution_window_id"] == str(source["execution_window_id"])
        assert treated["unit_id"] == str(source["unit_id"])
        identity: dict[str, JsonValue] = {
            name: codec._wire_value(source[name]) for name in (*before._SCOPE, "execution_window_id")
        }
        assert treated["checkpoint_id"] == admission._uuid8(
            "DAYU_BUY_CONTINUATION_CHECKPOINT_V1\x00" + codec._canonical(identity).decode("ascii")
        )
        assert treated["proposal_id"] is None and treated["last_effect_bundle_id"] is None
        treatment_steps = (
            (None, "PENDING_ASSESSMENT", 0, True),
            ("PENDING_ASSESSMENT", "TREATMENT_TERMINAL", 1, True),
        )
        with admin.begin() as conn:
            assert conn.execute(_ROW, params).one() == (treatment, True)
            _assert_observed(conn, params, treatment_steps)
        app.dispose()
        with app.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(_MATERIALIZE, params).scalar_one() == treatment

        advance = {**params, "before": treatment, "line_override": "{}"}
        v6._assert_rejected(app, _ADVANCE, {**advance, "line_override": '{"line_sha256":"' + "f" * 64 + '"}'},
                            "23514", before._ERROR)
        with admin.begin() as conn:
            assert conn.execute(_ROW, params).one() == (treatment, True)
            _assert_observed(conn, params, treatment_steps)

        driver_commit = app.dialect.do_commit
        with app.connect() as conn:
            writer = conn.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """真实提交候选推进，只让原写者丢失确认。

                Args:
                    connection: 当前应用驱动连接。
                Returns:
                    其他连接正常返回。
                Raises:
                    OSError: 原写者已提交且失去 ACK。
                """
                driver_commit(connection)
                if connection.driver_connection is writer:
                    raise OSError(_ACK_LOSS)

            transaction = conn.begin()
            v6._tenant(conn, params)
            proposal = conn.execute(_ADVANCE, advance).scalar_one()
            assert isinstance(proposal, str)
            with pytest.raises(DBAPIError) as contended, admin.begin() as observer:
                observer.exec_driver_sql("SET LOCAL lock_timeout='200ms'")
                observer.execute(text(f"""
                    SELECT checkpoint_id FROM {before._CHECKPOINT} WHERE tenant_id=:tenant FOR UPDATE
                """), params).scalar_one()
            runtime._assert_rejection(contended.value, "55P03", "canceling statement due to lock timeout")
            with monkeypatch.context() as patch:
                patch.setattr(app.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                    transaction.commit()
            conn.invalidate()
        included = _checkpoint(proposal)
        assert {name for name, value in treated.items() if value != included[name]} == {
            "state", "row_version", "checkpoint_sha256",
        }
        assert (included["state"], included["row_version"]) == ("PROPOSAL_INCLUDED", 2)
        with admin.begin() as conn:
            assert conn.execute(_ROW, params).one() == (proposal, True)

        app.dispose()
        with app.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(_ADVANCE, advance).scalar_one() == proposal
            assert conn.execute(_MATERIALIZE, params).scalar_one() == proposal
        v6._assert_rejected(app, _ADVANCE, {**advance, "before": proposal}, "23514", _PROPOSAL_INVALID)
        with admin.begin() as conn:
            assert conn.execute(_ROW, params).one() == (proposal, True)
            _assert_observed(conn, params, (*treatment_steps, ("TREATMENT_TERMINAL", "PROPOSAL_INCLUDED", 2, True)))
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION {_PROPOSAL_BRIDGE}{_PROPOSAL_ARGS} RESTRICT")
            conn.exec_driver_sql(f"DROP FUNCTION {_TREATMENT_BRIDGE}{inputs._ARGS} RESTRICT")
            conn.exec_driver_sql(f"DROP TRIGGER fixture_q48_storage_guard ON {before._CHECKPOINT}")
            conn.exec_driver_sql("DROP FUNCTION dayu_platform.guard_q048_storage_v1() RESTRICT")
            conn.exec_driver_sql(f"DROP TRIGGER fixture_record_q48_transition ON {before._CHECKPOINT}")
            conn.exec_driver_sql("DROP FUNCTION dayu_platform._fixture_record_q48_transition() RESTRICT")
            conn.exec_driver_sql(f"DROP TABLE {_HISTORY}")
    assert v6._snapshot(admin) == unchanged
    assert {name: rows for name, rows in admission._additional_rows(admin).items()
            if name != "unit_arm_continuation_checkpoints"} == extra_before
