"""在同一隔离 PostgreSQL 验收正式 D.2、Q0 与 G02 开仓基线。"""

from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.sql import Identifier
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o26_eligible_preproposal_sources as economics
from tests.integration.investment import test_b0_shadow_o16_cohort_runtime as original
from tests.integration.investment.test_b0_shadow_research_continuation_worker import empty_research_pg as empty_research_pg
from tests.integration.investment.test_b0_shadow_research_continuation_worker import PlatformCluster
from utils import install_shadow_o16_q0_owner as q0_runtime
from utils.install_shadow_o16_mixed_runtime import install_shadow_o16_mixed_runtime

pytestmark = pytest.mark.integration
_MARKER = text("""
    SELECT pg_catalog.pg_backend_pid(),phase_sha256,historical_preimage_sha256,xmin::text,ctid::text
    FROM dayu_shadow_o16.d2_installations_v1 WHERE tenant_id=:tenant
""")
_ACTIVE_CLOSURE = text("""
    SELECT c.is_current,c.row_version,r.phase_sha256,r.closure_bytes,r.closure_sha256
    FROM dayu_fill_control.producer_config_v1 c
    JOIN dayu_fill_source.mixed_closure_receipts_v1 r
        USING (tenant_id,producer_rule_version,config_version,config_hash)
    WHERE c.tenant_id=:tenant AND c.config_version=:version
""")


def _mixed_config(
    admin: Engine, publisher: Engine, database: str, tenant: UUID, cohort: original._Cohort, tmp_path: Path,
) -> original.q0._Candidate:
    """在原 Q0 CLI 发布并批准 cohort 的混合配置，来源闭包齐全时才允许激活。"""
    q0 = original.q0
    candidate = q0._make_candidate(tmp_path, tenant, cohort.market, 2)
    document: dict[str, JsonValue] = loads(candidate.raw)
    producer = document["producer"]
    assert isinstance(producer, dict)
    producer["body_sha256"] = q0_runtime._MIXED_BODY_SHA
    raw = q0.codec._canonical(document)
    candidate.file.write_bytes(raw)
    candidate = replace(candidate, raw=raw, digest=q0_runtime._config_hash(raw))
    args = q0._config_args(candidate)
    approved = q0._receipt(q0._command(admin, database, tenant, "approve-release", args))
    published = q0._receipt(q0._command(publisher, database, tenant, "publish", args, publisher=True))
    assert approved["config_hash"] == published["config_hash"] == candidate.digest
    activate = q0._activate_args(candidate, (1, 1, 1))
    incomplete = q0._command(publisher, database, tenant, "activate", activate, publisher=True)
    assert incomplete.returncode == 2
    sources = q0._canonical_closure(admin, tenant, cohort.market)
    assert len(sources) == 6
    for identity, inline in sources:
        approval = q0._source_args(tmp_path, candidate, identity, inline)
        q0._receipt(q0._command(admin, database, tenant, "approve-source", approval))
    active = q0._receipt(q0._command(publisher, database, tenant, "activate", activate, publisher=True))
    assert active["config_hash"] == candidate.digest
    return candidate


def test_mixed_runtime_commits_original_same_cohort_opening_baselines(
    empty_research_pg: tuple[PlatformCluster, Engine, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """同库以原生来源审批、G02、O44 和 O16 物化三臂，冷读或业务父键失配时报错。"""
    _, admin, database = empty_research_pg
    archive = original.research._archive_root()
    tenant = uuid4()
    q0, r21 = original.q0, original.r21
    with ExitStack() as cleanup:
        cold = create_engine(admin.url, poolclass=NullPool, hide_parameters=True)
        cleanup.callback(cold.dispose)
        installed = original.research._run_installer(admin, database, archive)
        assert installed.returncode == 0 and installed.stdout == original.p1._RESEARCH_INSTALL_OUTPUT
        original.p1._checked_install_stdout(original.p1._launch(admin, database, archive))
        with admin.begin() as connection:
            connection.execute(r21._ACTIVE_ORG, {"tenant": tenant, "slug": f"o16-mixed-cohort-{tenant.hex}"})
        reviewer_name, runner_name = (f"dayu_o16_{purpose}_{uuid4().hex}" for purpose in ("review", "run"))
        reviewer, runner = r21._login(admin, reviewer_name), r21._login(admin, runner_name)
        cleanup.callback(reviewer.dispose)
        cleanup.callback(runner.dispose)
        r21._install_output(r21._install(admin, database, archive, tenant, reviewer_name, runner_name))
        cohort = original._stage_cohort(
            admin, cold, reviewer, tenant, monkeypatch, (200, 100, None), shared_opening_funding=True,
        )
        publisher, publisher_name = cleanup.enter_context(q0._login(admin, "publisher"))
        q0._installed(q0._command(admin, database, tenant, "install", [
            "--archive-root", str(archive), "--publisher", publisher_name,
        ]))
        original._activate_q0(admin, cold, publisher, publisher_name, database, tenant, cohort.market, tmp_path)
        original._install(admin, database, archive, tenant)
        app, app_name = cleanup.enter_context(q0._login(admin, "app"))
        with admin.begin() as connection:
            name = Identifier(app_name).as_string()
            connection.exec_driver_sql(f"GRANT dayu_platform_app TO {name} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE")
        with app.begin() as connection:
            connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
            assert connection.exec_driver_sql("SELECT session_user,current_user").one() == (app_name, "dayu_platform_app")

        phase = install_shadow_o16_mixed_runtime(cold, database, archive, tenant, app_name)
        with cold.begin() as connection:
            before = connection.execute(_MARKER, {"tenant": tenant}).one()
        config = _mixed_config(cold, publisher, database, tenant, cohort, tmp_path)
        with cold.begin() as connection:
            active = connection.execute(_ACTIVE_CLOSURE, {"tenant": tenant, "version": config.version}).one()
        assert active[:3] == (True, 1, phase)
        assert sha256(q0_runtime._MIXED_CLOSURE_DOMAIN + active[3]).hexdigest() == active[4]
        assert install_shadow_o16_mixed_runtime(cold, database, archive, tenant, app_name) == phase
        with cold.begin() as connection:
            retained = connection.execute(_MARKER, {"tenant": tenant}).one()
        assert before[0] != retained[0] and before[1:] == retained[1:]

        economics._authorize_mixed_opening(admin, monkeypatch, {**cohort.scope, "tenant": tenant})
        heads = original._economic(cold, cohort)
        first = original._published_response(original._command(runner, database, "materialize", cohort.scope), "FOUND")
        assert original._published_response(original._command(runner, database, "read", cohort.scope), "FOUND") == first
        observed = original._observe(cold, cohort)
        original._verify_published(cold, cohort, observed, first, shared_opening_funding=True)
        replay = original._command(runner, database, "materialize", cohort.scope)
        assert original._published_response(replay, "FOUND") == first
        assert original._observe(cold, cohort) == observed
        assert original._economic(cold, cohort) == heads
        assert install_shadow_o16_mixed_runtime(cold, database, archive, tenant, app_name) == phase
