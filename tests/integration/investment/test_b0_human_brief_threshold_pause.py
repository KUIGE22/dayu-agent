"""用独立审核验收原生阈值暂停发布和同一简报的应用确认。"""

from functools import partial
from hashlib import sha256
from json import loads
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from psycopg import ClientCursor, Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, PoolProxiedConnection, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.postgres_published_briefs import BriefKey, PostgresPublishedBriefs, PublishedBriefError
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_pause as eligible
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_incident_items as safety
from tests.integration.investment import test_b0_human_brief_input_seal as seal
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_human_brief_threshold_pause_witness as threshold
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = final._Row
_SQL = threshold._SOURCE.with_name("human-brief-threshold-pause.sql")
_PIN = "4b77dc8dd7ce22667f55d58b6f94d5c2079283cae1c63246897e0b9f7e167889"
_ROLE = "dayu_threshold_brief_registry_reviewer"
_TABLE = "dayu_platform.staged_threshold_brief_pause_registry_reviews_v3"
_REVIEW = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,3,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_ENTRY = "persist_threshold_brief_pause_v3"
_SAVE = text(f"""
    SELECT b.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) b
""")
_MATCHED = text("""
    SELECT t.* FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)
        =(:tenant_id,:brief_input_id,:brief_input_version)
""")


def _install(conn: Connection) -> None:
    """在冻结发布守卫和只读阈值见证之后安装独立发布入口。"""
    conn.exec_driver_sql(codec._pinned(threshold._SOURCE, threshold._PIN).decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
    actual = conn.execute(text(f"""
        SELECT p.proname,r.role_name FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        CROSS JOIN unnest(ARRAY['dayu_platform_app','dayu_platform_system_executor','dayu_platform_audit',
            'dayu_brief_gate_reviewer','dayu_bounded_brief_registry_reviewer','dayu_eligible_brief_registry_reviewer',
            '{_ROLE}']) r(role_name)
        JOIN pg_roles catalog_role ON catalog_role.rolname=r.role_name
        WHERE n.nspname='dayu_platform' AND p.proname LIKE '%threshold_brief_pause%v3'
            AND has_function_privilege(catalog_role.oid,p.oid,'EXECUTE')
    """)).all()
    assert actual == [(_ENTRY, "dayu_platform_system_executor")]


def _approve(
    admin: Engine, monkeypatch: pytest.MonkeyPatch, unit: _Row, manifest: dict[str, JsonValue], *, release: bool,
) -> _Row:
    """先审核原生账本门槛，再由另一个实际登录审核固定发布范围。"""
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        authority = dict(conn.execute(policy._POLICY, unit).mappings().one())
    raw = authority["policy_bytes"]
    assert isinstance(raw, bytes)
    ledger_review = {
        **authority, **unit, "profile_code": gate._PROFILE, "gate_code": gate._GATE,
        "review_id": uuid4(), "review_sha256": sha256(b"synthetic V3 native ledger gate").hexdigest(),
        "policy_bytes_sha256": sha256(raw).hexdigest(),
    }
    release_review = {
        **ledger_review, "gate_review_id": ledger_review["review_id"], "review_id": uuid4(),
        "review_sha256": sha256(b"synthetic V3 threshold release").hexdigest(),
        "registry_sha256": codec._domain_hash("DAYU_THRESHOLD_BRIEF_PAUSE_REGISTRY_V3", codec._canonical(manifest)),
    }
    with gate._reviewer(admin) as reviewer:
        with reviewer.begin() as conn:
            v6._tenant(conn, ledger_review)
            assert conn.execute(gate._INSERT, ledger_review).rowcount == 1
        v6._assert_rejected(reviewer, _REVIEW, release_review, "42501",
                            "permission denied for table staged_threshold_brief_pause_registry_reviews_v3")
    if release:
        with monkeypatch.context() as patch:
            patch.setattr(gate, "_ROLE", _ROLE)
            with gate._reviewer(admin) as reviewer:
                v6._assert_rejected(reviewer, _REVIEW, {**release_review, "registry_sha256": "f" * 64},
                                    "23514", "THRESHOLD_BRIEF_PAUSE_REVIEW_INVALID")
                with reviewer.begin() as conn:
                    v6._tenant(conn, release_review)
                    assert conn.execute(_REVIEW, release_review).rowcount == 1
    return release_review



def _verify_application_adapter(admin: Engine, app: Engine, written: _Row, actor: _Row, patch: pytest.MonkeyPatch) -> None:
    """验证显式读取、一次真实提交丢失回执和独立连接精确恢复。"""
    tenant, operation, bearer = actor["tenant"], actor["operation"], actor["bearer"]
    input_id, version, digest = (written[name] for name in ("brief_input_id", "brief_input_version", "brief_input_sha256"))
    assert isinstance(tenant, UUID) and isinstance(operation, UUID) and isinstance(bearer, bytes)
    assert isinstance(input_id, UUID) and isinstance(version, int) and isinstance(digest, str)
    store = PostgresPublishedBriefs(app)
    key = BriefKey(input_id, version, digest)
    brief = store.read(tenant, key, bearer)
    assert brief.body == written["brief_bytes"] and brief.brief_key.sha256 == written["brief_sha256"]
    assert brief.input_key == key
    with pytest.raises(PublishedBriefError, match="SHADOW_AUTHORIZATION_DENIED") as denied:
        store.read(uuid4(), key, bearer)
    assert bearer.decode() not in str(denied.value)
    autocommit = PostgresPublishedBriefs(app.execution_options(isolation_level="AUTOCOMMIT"))
    with pytest.raises(PublishedBriefError, match="PUBLISHED_BRIEF_ENGINE_INVALID"):
        autocommit.acknowledge(brief, operation, bearer)
    unsafe = create_engine(app.url, hide_parameters=True, connect_args={"cursor_factory": ClientCursor})
    try:
        with pytest.raises(PublishedBriefError, match="PUBLISHED_BRIEF_ENGINE_INVALID"):
            PostgresPublishedBriefs(unsafe).acknowledge(brief, operation, bearer)
    finally:
        unsafe.dispose()
    bad_input = replace(brief, input_key=replace(key, sha256="f" * 64))
    with pytest.raises(PublishedBriefError, match="PUBLISHED_BRIEF_RESPONSE_INVALID"):
        store.acknowledge(bad_input, operation, bearer)
    with admin.begin() as conn:
        v6._tenant(conn, actor)
        assert conn.exec_driver_sql("""
            SELECT count(*) FROM dayu_shadow_execution.published_brief_acknowledgements_v1
        """).scalar_one() == 0

    commit = app.dialect.do_commit
    backends: list[int] = []

    def lose_first_ack(connection: PoolProxiedConnection) -> None:
        """第一次实际提交后断开响应，记录重试用物理连接。"""
        commit(connection)
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backends.append(driver.info.backend_pid)
        if len(backends) == 1:
            raise OSError("synthetic application adapter ACK loss")

    with patch.context() as fault:
        fault.setattr(app.dialect, "do_commit", lose_first_ack)
        receipt = store.acknowledge(brief, operation, bearer)
    assert len(backends) == 2 and backends[0] != backends[1]
    assert receipt == store.acknowledge(brief, operation, bearer)
    assert (receipt.tenant_id, receipt.actor_id, receipt.operation_id, receipt.brief_key, receipt.input_key) == (
        tenant, actor["actor"], operation, brief.brief_key, key,
    )
    with admin.begin() as conn:
        v6._tenant(conn, actor)
        assert conn.execute(text("""
            SELECT recorded_at,brief_sha256 FROM dayu_shadow_execution.published_brief_acknowledgements_v1
            WHERE tenant_id=:tenant AND actor_id=:actor AND operation_id=:operation
        """), actor).all() == [(receipt.recorded_at, brief.brief_key.sha256)]

@pytest.mark.parametrize("case", ["threshold", "portfolio_stop", "no_stop_violation", "unreviewed", "earlier_incident"])
def test_native_threshold_pause_publication_and_exact_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    """独立授权可提交阈值暂停，缺少授权或已有事故时只保留原始证据。"""
    admin, app = shadow_v6_candidate_pg
    rules = policy._RULES
    if case in ("portfolio_stop", "no_stop_violation"):
        cost, portfolio = rules
        assert isinstance(cost, dict) and isinstance(portfolio, dict)
        cost = {**cost, "threshold": {"kind": "I38_MINOR", "value": 0}}
        if case == "portfolio_stop":
            portfolio = {**portfolio, "purpose": "STOP", "missing_behavior": "PAUSE",
                         "threshold": {"kind": "I32_PPM", "value": 1}}
        rules = (cost, portfolio)
    unit = publication._install_and_seed(admin, prepare_brief_policy=partial(threshold._prepare, rules=rules))
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        seal.install_human_brief_input_seal_fixture(conn)
        for source, digest in (
            (gate._SOURCE, gate._PIN),
            (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
            (bounded._SOURCE, bounded._PIN),
        ):
            conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
        head, _ = seal.settlement.seed_settlement_knowledge_genesis(conn, unit)
        seal.settlement._insert(conn, "settlement_knowledge_heads", head)
        if case == "earlier_incident":
            conn.exec_driver_sql(codec._pinned(trace._PATH / "human-brief-thresholds.sql", trace._THRESHOLD_PIN).decode(),
                                 execution_options=archive._NO_PARAMETERS)
        else:
            bounded._install_eligible_successor(conn)
        _install(conn)
        human._install_review(conn)
        for source, digest in ((bounded._ACK_SOURCE, bounded._ACK_PIN), (eligible._READ_SOURCE, eligible._READ_PIN)):
            conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
        manifest: JsonValue = conn.exec_driver_sql("SELECT dayu_platform._threshold_brief_pause_registry_manifest_v3()").scalar_one()
        assert isinstance(manifest, dict) and manifest["global_registry_ready"] is False
    release_review = _approve(admin, monkeypatch, unit, manifest, release=case != "unreviewed")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(final._FINAL, keys).one()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            prior = incident.seed_brief_incident_genesis_fixture(conn, keys)
            if case == "earlier_incident":
                safety._append_fixture(conn, keys, prior, kind="REVERSAL_GAP")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            params = {**keys, **dict(conn.execute(seal._SEAL, keys).mappings().one())}
        v6._assert_rejected(app, _SAVE, params, "42501", f"permission denied for function {_ENTRY}")
        if case in ("unreviewed", "earlier_incident", "no_stop_violation"):
            error = ("BRIEF_THRESHOLD_PAUSE_WITNESS_UNPROVEN" if case == "no_stop_violation"
                     else "THRESHOLD_BRIEF_PAUSE_PROFILE_UNAVAILABLE")
            v6._assert_rejected(rr, _SAVE, params, "55000", error)
            with admin.begin() as conn:
                v6._tenant(conn, params)
                assert conn.execute(trace._NO_WRITES).one() == (0, 0)
            return
        v6._assert_rejected(rr, _SAVE, {**params, "brief_input_sha256": "f" * 64}, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, params)
            with conn.begin_nested() as candidate:
                conn.execute(_SAVE, params).one()
                candidate.rollback()
        with admin.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        with pytest.raises(DBAPIError) as orphan, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(text("""
                INSERT INTO dayu_platform.human_decision_brief_precedence_traces
                SELECT (x.trace).* FROM dayu_platform.human_decision_brief_inputs b
                CROSS JOIN LATERAL dayu_platform._build_threshold_brief_pause_v3(b,clock_timestamp()) x
                WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
                    =(:tenant_id,:brief_input_id,:brief_input_version)
            """), params).rowcount == 1
        o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        written = eligible._commit_replay(rr, _SAVE, params, monkeypatch)

    stable = admin.execution_options(isolation_level="REPEATABLE READ")
    with stable.begin() as conn:
        v6._tenant(conn, params)
        expected = threshold._read(conn, params)
        matched = dict(conn.execute(_MATCHED, params).mappings().one())
        assert (matched["condition_code"], matched["incident_id"], matched["matched"], matched["trace_sha256"]) == (
            "PAUSE_SAFETY_OR_INTEGRITY", None, True, written["matched_trace_sha256"],
        )
        assert all(matched[field] is None for field in (
            "incident_id", "incident_version", "incident_kind", "incident_state", "incident_commit_ordinal",
            "incident_manifest_root_sha256", "incident_commit_sha256", "incident_sha256",
        ))
        for field in ("input_item_ordinal", "input_item_sha256", "observed_value_bytes", "threshold_value_bytes"):
            assert matched[field] == expected[field]
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)

    binary, observations = written["brief_bytes"], expected["observations_bytes"]
    assert isinstance(binary, bytes) and isinstance(observations, bytes)
    document: JsonValue = loads(binary)
    assert isinstance(document, dict) and codec._canonical(document) == binary
    assert tuple(written[key] for key in ("algorithm_version", "brief_version", "verdict", "review_status",
                                          "executable", "live_activation_allowed", "writes_broker")) == (
        3, 1, "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED", False, False, False,
    )
    assert document["global_registry_ready"] is False
    assert document["registry_sha256"] == release_review["registry_sha256"]
    assert document["threshold_observations_sha256"] == expected["observations_sha256"]
    assert document["ledger_gate_evidence_sha256"] == expected["ledger_gate_evidence_sha256"]
    assert codec._canonical(document["threshold_observations"]) == observations
    selection = document["matched_observation"]
    assert isinstance(selection, dict)
    assert selection["rule_ordinal"] == (1 if case == "portfolio_stop" else 0)
    assert document["matched_threshold"] == {
        "brief_policy_sha256": params["brief_policy_sha256"],
        "comparison": "AT_LEAST",
        "kind": "I32_PPM" if case == "portfolio_stop" else "I38_MINOR",
        "rule_ordinal": selection["rule_ordinal"],
        "threshold_code": "A1_RETURN_MIN" if case == "portfolio_stop" else "ABOVE_MIN_COST",
        "value": "1",
    }

    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        actor, _ = human._review_actor(conn, tenant)
    if case == "threshold":
        _verify_application_adapter(admin, app, written, actor, monkeypatch)
        return
    with app.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, actor)
        read = dict(conn.execute(eligible._READ, {**params, **actor}).mappings().one())
        assert read == {name: written[name] for name in read}
    saved = eligible._commit_replay(app, bounded._HUMAN_ACK, {**read, **actor}, monkeypatch)
    assert saved["brief_sha256"] == written["brief_sha256"]
