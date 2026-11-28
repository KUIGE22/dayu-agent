"""在隔离 PostgreSQL 捕获合成首笔 BUY 的原生 Q48 前态。"""

from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as inputs
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = inputs._PLAN / "buy-admission-checkpoint-before.sql"
_SHA = "15197899972ac7a3e4166310e00d0973b31b2edf8ab3fa57c16e734debbf04d3"
_FUNCTION = "dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1"
_SIGNATURE = f"{_FUNCTION}(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,uuid)"
_ERROR = "SHADOW_BUY_ADMISSION_CHECKPOINT_INVALID"
_CHECKPOINT = "dayu_platform.unit_arm_continuation_checkpoints"
_SCOPE = (*phase._UNIT_KEY, "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256")
_KEYS = text("""
    SELECT l.*,s.execution_window_id
    FROM dayu_platform.trade_proposal_lines l
    JOIN dayu_platform.quant_decision_slots s USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code
    )
    WHERE (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256)
        = (:tenant,:proposal,:proposal_version,:proposal_sha)
""")
_READ = text(f"""
    WITH native AS (
        SELECT l,v
        FROM dayu_platform.trade_proposal_lines l
        JOIN dayu_platform.risk_verdicts v
          ON (v.tenant_id,v.proposal_id,v.proposal_version,v.proposal_sha256)
           = (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256)
        WHERE (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256)
            = (:tenant,:proposal,:proposal_version,:proposal_sha)
    )
    SELECT pg_catalog.row_to_json(r.checkpoint)::text,r.checkpoint_full_json
    FROM native n
    CROSS JOIN LATERAL {_FUNCTION}(
        pg_catalog.jsonb_populate_record(n.l,CAST(:line_override AS jsonb)),
        pg_catalog.jsonb_populate_record(n.v,CAST(:risk_override AS jsonb)),:execution_window_id
    ) r
""")


def _install(admin: Engine) -> None:
    """安装本回归的私有候选并核对 app 授权。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
    Returns:
        无。
    Raises:
        AssertionError: 固定 SQL 或目录授权不一致。
        DBAPIError: 安装失败。
    """
    inputs._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(codec._pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile,p.proretset,
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
            FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"signature": _SIGNATURE}).one() == (v6._OWNER, True, "v", True, [])


def _rehash(conn: Connection, row: Row) -> str:
    """在合成写入事务调用原 Q48 完整摘要。

    Args:
        conn: 隔离管理员连接。
        row: 当前合成 Q48 的主键。
    Returns:
        原生完整摘要。
    Raises:
        DBAPIError: 原始 hash 或持久更新失败。
    """
    digest = conn.execute(text(f"""
        UPDATE {_CHECKPOINT} q
        SET checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(q)
        WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
        RETURNING q.checkpoint_sha256
    """), row).scalar_one()
    assert isinstance(digest, str)
    return digest


def _seed_checkpoint(admin: Engine, params: Row) -> Row:
    """以实际 proposal line、slot 和原 P1 约束插入合成 Q48 前态。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
        params: 已签发、已领取的原生 BUY 请求。
    Returns:
        实际物理 Q48 键、当前源绑定和原生摘要。
    Raises:
        AssertionError: 本夹具没有绑定唯一合成 Q0。
        DBAPIError: 真实父键或摘要失败。
    """
    with admin.begin() as conn:
        v6._tenant(conn, params)
        line: Row = dict(conn.execute(_KEYS, params).mappings().one())
        assert line["arm_code"] == "Q0"
        row: Row = {
            **{name: line[name] for name in _SCOPE},
            "execution_window_id": line["execution_window_id"],
            "checkpoint_id": uuid4(), "checkpoint_version": 1, "state": "PROPOSAL_INCLUDED",
            "supersession_version": 0, "row_version": 2, "created_at": phase._STAMP,
            "checkpoint_sha256": "0" * 64,
        }
        columns, binds = ", ".join(row), ", ".join(f":{name}" for name in row)
        conn.execute(text(f"INSERT INTO {_CHECKPOINT} ({columns}) VALUES ({binds})"), row)
        row["checkpoint_sha256"] = _rehash(conn, row)
        return row


def _expected(conn: Connection, keys: Row) -> tuple[str, str]:
    """独立读取实际 native 行与冻结 Q48 完整序列化。

    Args:
        conn: 隔离管理事务。
        keys: 原 Q48 完整主键。
    Returns:
        原生整行 JSON 与原 Q48 完整 JSON 字节对应的文本。
    Raises:
        DBAPIError: 原行不存在或原始序列化失败。
    """
    observed = conn.execute(text(f"""
        SELECT pg_catalog.row_to_json(q)::text,dayu_platform._economic_q048_full_json_v1_internal(q)
        FROM {_CHECKPOINT} q
        WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
    """), keys).one()
    assert isinstance(observed[0], str) and isinstance(observed[1], str)
    return observed[0], observed[1]


def test_admission_captures_original_q48_before_and_exact_proposal_lineage(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证真实 PostgreSQL 前态读取和错误作用域、源、状态与摘要的拒绝。

    Args:
        shadow_v6_candidate_pg: 固定原生表的隔离管理与受限应用引擎。
    Returns:
        无。
    Raises:
        AssertionError: 原生绑定、失败分类或持久行不一致。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    params, _ = inputs._issued_claim(admin, app, 1000)
    keys = _seed_checkpoint(admin, params)
    bind = {**params, "execution_window_id": keys["execution_window_id"], "line_override": "{}", "risk_override": "{}"}
    v6._assert_rejected(
        app, text(f"SELECT {_FUNCTION}(NULL::dayu_platform.trade_proposal_lines,NULL::dayu_platform.risk_verdicts,NULL)"),
        params, "42501", "permission denied for function _capture_buy_admission_checkpoint_before_v1",
    )

    with admin.begin() as conn:
        expected = _expected(conn, keys)
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_READ, bind).one() == expected
        with pytest.raises(DBAPIError) as contended, admin.begin() as observer:
            observer.exec_driver_sql("SET LOCAL lock_timeout='200ms'")
            observer.execute(text(f"""
                SELECT checkpoint_id FROM {_CHECKPOINT}
                WHERE (tenant_id,checkpoint_id,checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
                FOR UPDATE
            """), keys).scalar_one()
        runtime._assert_rejection(contended.value, "55P03", "canceling statement due to lock timeout")
        for changes in (
            {"execution_window_id": uuid4()},
            {"line_override": '{"line_sha256":"' + "1" * 64 + '"}'},
            {"risk_override": '{"verdict_sha256":"' + "2" * 64 + '"}'},
        ):
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                conn.execute(_READ, {**bind, **changes}).one()
            runtime._assert_rejection(rejected.value, "23514", _ERROR)

    with admin.begin() as conn:
        with pytest.raises(IntegrityError) as bad_fk, conn.begin_nested():
            conn.execute(text(f"""
                UPDATE {_CHECKPOINT}
                SET (proposal_id,proposal_version,proposal_sha256,proposal_line_ordinal,proposal_line_sha256)
                    =(:proposal,:proposal_version,:proposal_sha,0,repeat('f',64))
                WHERE (tenant_id,checkpoint_id,checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
            """), {**params, **keys})
        assert isinstance(bad_fk.value.orig, ForeignKeyViolation)
        assert bad_fk.value.orig.diag.constraint_name == "fk_checkpoint_proposal_line"

    for state, hash_is_current in (("PROPOSAL_INCLUDED", False), ("TREATMENT_TERMINAL", True)):
        with admin.connect() as conn, conn.begin() as transaction:
            conn.execute(text(f"""
                UPDATE {_CHECKPOINT} SET state=:state,checkpoint_sha256=repeat('0',64)
                WHERE (tenant_id,checkpoint_id,checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
            """), {**keys, "state": state})
            if hash_is_current:
                _rehash(conn, keys)
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                conn.execute(_READ, bind).one()
            runtime._assert_rejection(rejected.value, "23514", _ERROR)
            transaction.rollback()

    with admin.begin() as conn:
        assert _expected(conn, keys) == expected
