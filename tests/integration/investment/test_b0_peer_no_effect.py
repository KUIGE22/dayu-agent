"""验证两臂首个零增量经济效果、原 Q48 转移和 ACK 恢复。"""

from uuid import UUID

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_checkpoint_progression as progression
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_no_effect import assert_empty_ledger_plan, read_financial_rows
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_same_unit_peer_veto import prepare_peer_no_effect
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PATH = admission._PLAN / "peer-no-effect.sql"
_SHA = "ea60feccf1f73741ff9649d56d14311b206b1c9d051d27c7cec88cebea695270"
_CALL = text("""
    SELECT pg_catalog.to_jsonb(p) FROM dayu_shadow_execution._commit_peer_no_effect_v1(
        :tenant_id,:proposal_id,:proposal_version,CAST(:proposal_sha256 AS char(64))) AS p
""")
_PORTFOLIO_FILTER = " AND ".join(f"{key}=:{key}" for key in genesis._IDENTITY)
_INVALID = "SHADOW_PEER_NO_EFFECT_INVALID"
_ACK = "synthetic peer O28 economic COMMIT acknowledgement loss"
_LATE = "SYNTHETIC_PEER_CAS_ROLLBACK"
_SNAPSHOT_TABLES = (
    "shadow_portfolios",
    "shadow_projection_receipts",
    "execution_effect_bundles",
    "shadow_admission_receipts",
    "unit_arm_continuation_checkpoints",
)


def install_peer_no_effect_fixture(conn: Connection, *, guard_installed: bool = False) -> None:
    """在连接上安装候选和 CAS 探针，装载或核对 Q48 守卫。安装或摘要失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_PATH, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
    if guard_installed:
        assert conn.exec_driver_sql("""
            SELECT EXISTS (
                SELECT 1 FROM pg_catalog.pg_trigger t
                WHERE t.tgrelid='dayu_platform.unit_arm_continuation_checkpoints'::regclass
                  AND t.tgfoid='dayu_platform.guard_q048_storage_v1()'::regprocedure
                  AND t.tgenabled='A' AND NOT t.tgisinternal
            )
        """).scalar_one()
    else:
        guard = archive._archived_sql(progression._ARCHIVED_STORAGE_GUARD, progression._ARCHIVED_STORAGE_GUARD_SHA)
        conn.exec_driver_sql(guard.decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql("""
            CREATE TRIGGER fixture_peer_q48_storage_guard BEFORE UPDATE ON dayu_platform.unit_arm_continuation_checkpoints
            FOR EACH ROW WHEN (OLD.arm_code IN ('A1','A2')) EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1();
        """, execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(
        """
        CREATE TABLE public.fixture_peer_cas (portfolio_id uuid PRIMARY KEY);
        CREATE FUNCTION public.fixture_peer_cas_proof() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path=pg_catalog,dayu_platform,pg_temp AS $proof$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM dayu_platform.shadow_projection_receipts a
                JOIN dayu_platform.execution_effect_bundles b
                  ON (b.tenant_id,b.portfolio_id,b.economic_commit_ordinal,b.economic_commit_sha256)=
                     (a.tenant_id,a.portfolio_id,a.authority_commit_ordinal,a.authority_commit_sha256)
                JOIN dayu_platform.shadow_admission_receipts r
                  ON (r.tenant_id,r.execution_effect_bundle_id,r.effect_bundle_version,r.effect_bundle_sha256)=
                     (b.tenant_id,b.execution_effect_bundle_id,b.effect_bundle_version,b.effect_bundle_sha256)
                JOIN dayu_platform.unit_arm_continuation_checkpoints c
                  ON (c.tenant_id,c.portfolio_id,c.unit_id)=(b.tenant_id,b.portfolio_id,b.unit_id)
                WHERE (a.tenant_id,a.portfolio_id,a.authority_commit_ordinal,a.authority_commit_sha256)=
                    (NEW.tenant_id,NEW.portfolio_id,NEW.head_economic_commit_ordinal,NEW.head_economic_commit_sha256)
                    AND a.subject_kind='ECONOMIC_COMMIT' AND c.state='NO_EFFECT_CLOSED' AND c.row_version=3
                    AND r.ordered_quantity=0 AND b.expected_ledger_transaction_count=0
            ) THEN RAISE EXCEPTION 'fixture: peer children must exist before Q15 CAS'; END IF;
            IF pg_catalog.current_setting('fixture.peer_cas_rollback',true)='on' THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_PEER_CAS_ROLLBACK';
            END IF;
            INSERT INTO public.fixture_peer_cas VALUES (NEW.portfolio_id);
            RETURN NEW;
        END;
        $proof$;
        CREATE TRIGGER fixture_peer_cas_proof BEFORE UPDATE OF head_economic_commit_ordinal ON dayu_platform.shadow_portfolios
        FOR EACH ROW WHEN (NEW.arm_code IN ('A1','A2') AND OLD.head_economic_commit_ordinal=1
            AND NEW.head_economic_commit_ordinal=2) EXECUTE FUNCTION public.fixture_peer_cas_proof();
    """,
        execution_options=archive._NO_PARAMETERS,
    )


def commit_peer_no_effect(conn: Connection, proposal: Row) -> dict[str, JsonValue]:
    """以私有 owner 执行或重放同一提案，返回原生 Q48/Q66/Q43/Q74；数据库拒绝向上传递。"""
    phase.snapshots._set_tenant(conn, proposal["tenant_id"])
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = conn.execute(_CALL, proposal).scalar_one()
    conn.exec_driver_sql("RESET ROLE")
    assert isinstance(result, dict) and set(result) == {"checkpoint", "effect", "admission", "authority"}
    return result


def _snapshot(conn: Connection, scope: Row) -> tuple[tuple[str, ...], ...]:
    """读同一臂五组完整原生行，数据库失败时传播异常。"""
    return tuple(
        tuple(
            conn.execute(
                text(f"""
        SELECT pg_catalog.to_jsonb(r)::text FROM dayu_platform.{table} r WHERE {_PORTFOLIO_FILTER} ORDER BY 1
    """),
                scope,
            ).scalars()
        )
        for table in _SNAPSHOT_TABLES
    )


def test_peer_no_effect_closes_both_arms_with_original_prefix_and_recovers_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从两个真实 VETO 提案关闭原生 Q48，在失去提交确认后恢复同一经济效果。"""
    admin, app = shadow_v6_candidate_pg
    q0, claim, prepared, peers = prepare_peer_no_effect(admin, app, monkeypatch)
    with admin.begin() as conn:
        install_peer_no_effect_fixture(conn)
    for peer in peers:
        params = {**peer.proposal, "tenant": peer.proposal["tenant_id"]}
        v6._assert_rejected(app, _CALL, params, "42501", "permission denied for function _commit_peer_no_effect_v1")
        with pytest.raises(DBAPIError) as rejected, admin.begin() as conn:
            commit_peer_no_effect(conn, {**peer.proposal, "proposal_sha256": "0" * 64})
        assert isinstance(rejected.value.orig, CheckViolation) and rejected.value.orig.diag.message_primary == _INVALID

    first, second = peers
    with admin.begin() as conn:
        before = _snapshot(conn, first.scope)
    with pytest.raises(DBAPIError, match=_LATE) as late, admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL fixture.peer_cas_rollback = 'on'")
        commit_peer_no_effect(conn, first.proposal)
    assert isinstance(late.value.orig, CheckViolation)
    with admin.begin() as conn:
        assert _snapshot(conn, first.scope) == before and read_financial_rows(conn, first.scope) == first.before
        assert not conn.execute(text("SELECT 1 FROM public.fixture_peer_cas")).all()
    commit = admin.dialect.do_commit
    with admin.connect() as writer, admin.connect() as reader:
        driver = writer.connection.driver_connection
        assert driver is not reader.connection.driver_connection

        def lose_ack(conn: PoolProxiedConnection) -> None:
            """实际 COMMIT 后向唯一指定后端丢弃确认。"""
            commit(conn)
            if conn.driver_connection is driver:
                raise OSError(_ACK)

        tx = writer.begin()
        won = commit_peer_no_effect(writer, first.proposal)
        with monkeypatch.context() as patch:
            patch.setattr(admin.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK):
                tx.commit()
        writer.invalidate()
        with reader.begin():
            assert commit_peer_no_effect(reader, first.proposal) == won
    with admin.begin() as conn:
        other = commit_peer_no_effect(conn, second.proposal)
    for peer, expected in zip(peers, (won, other), strict=True):
        cp, effect, admission_row, authority = (
            expected[key] for key in ("checkpoint", "effect", "admission", "authority")
        )
        assert (
            isinstance(cp, dict)
            and isinstance(effect, dict)
            and isinstance(admission_row, dict)
            and isinstance(authority, dict)
        )
        assert (cp["state"], cp["row_version"], cp["consumption_disposition"]) == ("NO_EFFECT_CLOSED", 3, "USABLE")
        assert cp["assessment_execution_evidence_id"] == str(prepared.binding["assessment_execution_evidence_id"])
        assert all(
            cp[key] is None
            for key in (
                *(
                    "proposal_id",
                    "proposal_version",
                    "proposal_sha256",
                    "proposal_line_ordinal",
                    "proposal_line_sha256",
                ),
                "created_effect_bundle_id",
                "last_effect_bundle_id",
            )
        )
        assert (
            admission_row["accepted_delta_quantity"],
            admission_row["ordered_quantity"],
            admission_row["side"],
            admission_row["expected_reservation_member_count"],
        ) == (0, 0, None, 0)
        assert (
            effect["expected_child_count"],
            effect["expected_checkpoint_count"],
            effect["expected_ledger_transaction_count"],
        ) == (1, 1, 0)
        assert (
            authority["economic_operation_kind"],
            authority["authority_commit_ordinal"],
            authority["prior_commit_ordinal"],
        ) == ("ADMISSION", 2, 1)
        assert authority["authority_commit_sha256"] == effect["economic_commit_sha256"]
        assert effect["cash_projection_before_root_sha256"] == effect["cash_projection_after_root_sha256"]
        assert effect["lot_projection_before_root_sha256"] == effect["lot_projection_after_root_sha256"]
        bundle = effect["execution_effect_bundle_id"]
        assert isinstance(bundle, str)
        with admin.begin() as observer:
            assert commit_peer_no_effect(observer, peer.proposal) == expected
            assert_empty_ledger_plan(
                observer, {**peer.scope, "execution_effect_bundle_id": UUID(bundle), "effect_bundle_version": 1}
            )
            assert read_financial_rows(observer, peer.scope) == peer.before
            assert observer.execute(
                text("SELECT portfolio_id FROM public.fixture_peer_cas WHERE portfolio_id=:portfolio_id"), peer.scope
            ).one()
    same_cut._settle_buy(admin, app, q0, claim)
