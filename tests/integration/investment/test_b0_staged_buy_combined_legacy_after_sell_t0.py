"""验证 T0 共装后，专用 Worker 仍能消费升级前已签发的组合 BUY。"""

import asyncio
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from dayu.host.process_intake import ProcessIntakeGate
from dayu.host.worker import PlatformWorker
from dayu.investment.config import PlatformQueueMode, PlatformQueueSettings
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.services._shadow_execution_worker import ShadowExecutionWorkerGateway
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_combined_public_deployment as public
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_platform_worker as lane
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.sell_fill_t0_protected_install_fixture import install_sell_fill_t0_protected
from tests.integration.investment.test_b0_settlement_job_claim_admission import _JOB_STATE, _enqueue_control
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_WORKER = "synthetic-legacy-buy-after-sell-t0"
_BOUND = text("""
    SELECT c.producer_body_sha256,b.config_version,b.config_hash,b.request_record_sha256,r.job_run_id
    FROM dayu_fill_control.request_config_binding_v1 b
    JOIN dayu_fill_control.producer_config_v1 c USING (tenant_id,producer_rule_version,config_version,config_hash)
    JOIN dayu_shadow_execution.shadow_execution_requests r USING (tenant_id,request_id,request_record_sha256)
    WHERE (b.tenant_id,b.request_id)=(:tenant,:request)
""")
_EFFECTS = text("""
    SELECT effect_kind,economic_commit_ordinal,effect_bundle_sha256
    FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant ORDER BY economic_commit_ordinal
""")
_SELL_ROWS = text("""
    SELECT (SELECT count(*) FROM dayu_shadow_execution.sell_fill_t0_replay_v1 WHERE tenant_id=:tenant),
           (SELECT count(*) FROM dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 WHERE tenant_id=:tenant),
           (SELECT count(*) FROM dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 WHERE tenant_id=:tenant)
""")


def test_already_issued_combined_buy_completes_on_shadow_worker_after_sell_t0_coinstall(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为隔离双引擎和合成配置注入器。核对旧绑定、实际组合结果和专用领取。"""
    admin, app = shadow_v6_candidate_pg
    prior._install(admin)
    monkeypatch.setattr(config, "_BODY", public._COMBINED_BODY_SHA)
    with admin.begin() as conn:
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    due = stamp + timedelta(days=1)
    params, _, config_sha256 = locked._issued_locked_capture(
        admin, app, issue_only=True, next_open=due, source_callback=seed_buy_fill_unit_policy,
    )
    tenant, job = params["tenant"], params["job"]
    assert isinstance(tenant, UUID) and isinstance(job, UUID)
    with admin.begin() as conn:
        binding = tuple(conn.execute(_BOUND, params).one())
        assert binding[:3] == (public._COMBINED_BODY_SHA, 1, config_sha256) and binding[-1] == job
        assert conn.execute(_EFFECTS, params).all() == []
        o15._seed_pending_job_definition(conn, tenant, UUID(int=1), due, due + timedelta(seconds=30))
        scope_row = dict(conn.execute(text("""
            SELECT tenant_id,experiment_id,experiment_version,experiment_config_sha256
            FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
        """), params).mappings().one())
        head, _ = o15.seed_settlement_knowledge_genesis(conn, scope_row)
        o15._insert(conn, "settlement_knowledge_heads", head)
    assert lane._state(admin, tenant, job) == "ready"

    assert install_sell_fill_t0_protected(admin) != public._COMBINED_BODY_SHA
    with admin.connect() as conn:
        assert tuple(conn.execute(_BOUND, params).one()) == binding
        assert conn.execute(_EFFECTS, params).all() == []
    assert lane._state(admin, tenant, job) == "ready"

    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    sessions = create_platform_session_factory(app)
    generic = PostgresJobStore(sessions)
    assert generic.claim(scope, "synthetic-post-coinstall-generic") is None
    ordinary = _enqueue_control(generic, scope, stamp, "synthetic-legacy-buy-ordinary")
    worker = PlatformWorker(
        gateway=ShadowExecutionWorkerGateway(sessions), scope=scope, worker_id=_WORKER,
        intake_gate=ProcessIntakeGate(), settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
    )
    asyncio.run(lane._run_to_terminal(worker, admin, tenant, job, "succeeded"))
    retained = fill._snapshot(admin)
    assert len(retained[admission._RETAINED]) == len(retained[fill._RETAINED]) == 1
    with admin.connect() as conn:
        assert conn.execute(_SELL_ROWS, params).one() == (0, 0, 0)
        assert tuple(conn.execute(_BOUND, params).one()) == binding
        who, fence, release, outcome, raw, digest, error = conn.execute(lane._TERMINAL, params).one()
        assert (who, fence, release, outcome, error) == (_WORKER, 1, "completion", "succeeded", None)
        assert sha256(raw).hexdigest() == digest
        result = loads(raw)
        assert (result["tenant_id"], result["request_id"], result["job_run_id"]) == (
            str(tenant), str(params["request"]), str(job),
        )
        effects = conn.execute(_EFFECTS, params).all()
        assert [(kind, ordinal) for kind, ordinal, _ in effects] == [("ADMISSION", 2), ("FILL", 3)]
        assert [(ref["economic_commit_ordinal"], ref["effect_sha256"]) for ref in result["effects"]] == [
            (ordinal, effect_sha) for _, ordinal, effect_sha in effects
        ]
        assert [(ref["economic_commit_ordinal"], ref["economic_transaction_ordinal"])
                for ref in result["transactions"]] == [(2, 0), (3, 0), (3, 1), (3, 2)]
        ledger = conn.execute(text("""
            SELECT transaction_fingerprint FROM dayu_platform.shadow_ledger_transactions
            WHERE tenant_id=:tenant AND economic_commit_ordinal IN (2,3)
            ORDER BY economic_commit_ordinal,economic_transaction_ordinal
        """), params).scalars()
        assert list(ledger) == [ref["transaction_fingerprint"] for ref in result["transactions"]]
        assert conn.execute(text("""
            SELECT q.state,s.economic_state,s.original_available_at
            FROM dayu_platform.unit_arm_continuation_checkpoints q
            JOIN dayu_platform.shadow_settlement_obligations s USING (tenant_id,execution_window_id)
            WHERE q.tenant_id=:tenant
        """), params).one() == ("FILLED_SETTLEMENT_PENDING", "PENDING_T1", due)
        assert conn.execute(_JOB_STATE, {"tenant": tenant, "job": ordinary}).one() == (
            "ready", 0, ["job_created"], 0, 0, 0,
        )
