"""在隔离 PostgreSQL 验证零增量 ADMISSION 的真实父键、清单和经济静止。"""

from decimal import Decimal
from json import loads

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o15_admission_history import seed_cash
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.o28_no_effect import (
    _SCOPE,
    assert_empty_ledger_plan,
    persist_no_effect,
    read_financial_rows,
    seed_q0_zero_risk,
)
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg

pytestmark = pytest.mark.integration

_READ = text(f"""
    SELECT a.current_quantity, a.accepted_target_quantity, a.accepted_delta_quantity, a.ordered_quantity,
           a.side, a.expected_reservation_member_count, e.expected_checkpoint_count, e.expected_child_count,
           c.state, c.row_version, c.closed_at, p.head_economic_commit_ordinal,
           h.authority_commit_ordinal, h.prior_commit_ordinal, h.authority_commit_sha256
    FROM dayu_platform.shadow_admission_receipts a
    JOIN dayu_platform.execution_effect_bundles e USING (
        {', '.join(_SCOPE)}, execution_effect_bundle_id, effect_bundle_version, effect_bundle_sha256
    )
    JOIN dayu_platform.unit_arm_continuation_checkpoints c USING ({', '.join(_SCOPE)})
    JOIN dayu_platform.shadow_portfolios p USING ({', '.join(genesis._IDENTITY)})
    JOIN dayu_platform.shadow_projection_receipts h USING ({', '.join(genesis._IDENTITY)})
    WHERE a.tenant_id=:tenant_id AND a.admission_id=:admission_id AND h.subject_kind='ECONOMIC_COMMIT'
      AND (e.economic_commit_ordinal, e.economic_manifest_root_sha256, e.economic_commit_sha256)
        = (h.authority_commit_ordinal, h.authority_manifest_root_sha256, h.authority_commit_sha256)
""")


def test_native_zero_delta_checkpoint_does_not_move_financial_rows(normal_settlement_pg: Engine) -> None:
    """参数为 P1 隔离引擎。核验 Q43/Q48/Q66、原 O44 与真实账本验证，失配时抛异常。"""
    engine = normal_settlement_pg
    portfolio, _ = runtime._genesis(engine)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        opened, authority = runtime._advance(conn, portfolio, runtime._OPENING)
        lot = runtime._lot(conn, opened)
        seed_opening_cash_ledger(conn, authority, seed_cash(conn, opened))
        risk = seed_q0_zero_risk(conn, opened, lot)
        before = read_financial_rows(conn, opened)
        history = persist_no_effect(conn, opened, risk)
        assert read_financial_rows(conn, opened) == before

    engine.dispose()
    with engine.begin() as observer:
        native = tuple(observer.execute(_READ, history.admission).one())
        assert native == (
            Decimal(10), Decimal(10), Decimal(0), Decimal(0), None, 0, 1, 1, "NO_EFFECT_CLOSED", 2,
            history.authority["created_at"], 2, 2, 1, history.authority["authority_commit_sha256"],
        )
        assert read_financial_rows(observer, opened) == before
        assert_empty_ledger_plan(observer, history.effect)
        with pytest.raises(DBAPIError) as invalid, observer.begin_nested():
            observer.execute(text("""
                UPDATE dayu_platform.shadow_admission_receipts SET ordered_quantity=-1
                WHERE tenant_id=:tenant_id AND admission_id=:admission_id
            """), history.admission)
        assert isinstance(invalid.value.orig, CheckViolation)
        assert invalid.value.orig.diag.constraint_name == "ck_q43_inline_04"
        raw_manifest = history.effect["child_manifest_bytes"]
        assert isinstance(raw_manifest, bytes)
        manifest = loads(raw_manifest)
        manifest["families"]["checkpoints"][0]["identity"]["checkpoint_id"] = str(history.admission["admission_id"])
        manifest["families"]["checkpoints"][0]["detail"]["checkpoint_id"] = str(history.admission["admission_id"])
        splice = codec._canonical(manifest)
        with pytest.raises(DBAPIError) as rejected, observer.begin_nested():
            # 同时重算合法外层摘要，让原计划以实际 Q48 验证内部身份。
            assert observer.execute(text("""
                UPDATE dayu_platform.execution_effect_bundles
                SET child_manifest_bytes=:manifest, child_manifest_root_sha256=:root
                WHERE tenant_id=:tenant_id AND execution_effect_bundle_id=:execution_effect_bundle_id
                  AND effect_bundle_version=:effect_bundle_version
            """), {**history.effect, "manifest": splice,
                   "root": codec._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", splice)}).rowcount == 1
            assert_empty_ledger_plan(observer, history.effect)
        assert isinstance(rejected.value.orig, CheckViolation)
        assert rejected.value.orig.diag.message_primary == "LEDGER_POSTING_CONSTRAINT_VIOLATION"
        assert_empty_ledger_plan(observer, history.effect)
        assert tuple(observer.execute(_READ, history.admission).one()) == native
