"""在独占 Genesis8 库验证原生 O08 封存和精确来源重放。"""

from base64 import b64decode
from datetime import datetime
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, SerializationFailure
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_genesis8_q09 as genesis
from tests.integration.investment import test_b0_human_brief_eligible_pause as prior_ack
from tests.integration.investment import test_b0_human_brief_external_gate as reviewers
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_policy_artifact_fixture import seed_o08_policy_artifacts
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_genesis8_q09 import genesis8_pg as genesis8_pg

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_GUARD = Path(__file__).with_name("fixtures") / "q09"
_AUTH_PIN = "4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6"
_SYSTEM_AUTH_SHA256 = "b62dda1586c256ad544c31b431e1853cb993a9ccb4e0bcbf78013660ec6a8c14"
_Q09_SOURCES = (
    ("function.sql", "a10382e8bc913905834456e964c95e691e7c93c5cc7460aa981716e5de7a50b1"),
    ("install.sql", "5903ba76ccacc4d73dfa86da6d7ca21d23fab39aa7e2840ba8d1ec5511946872"),
)
_O08_SOURCES = (
    ("staged-o08-genesis-origin.sql", "caeb8d67339766f33104edff3f465fa6a4e63f99959e89b9c61dc3b6366f890d"),
    ("staged-o08-policy-source.sql", "110ef7b04d7ed22bdd9fea12fca559a6e7c90e6e3f1d867ce54e59cdf3f83465"),
    ("staged-o08-policy-seal.sql", "0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60"),
)
_ORIGINAL_ORIGIN_VERIFIER_SHA = "f75f705a27b8a8e1dd4afff96d37da792af09441818d8614260482ccb7b76999"
_REVIEWER = "dayu_o08_policy_source_reviewer"
_ENTRY = "seal_staged_execution_policy_snapshot_v1"
_APPROVE = text("""
    INSERT INTO dayu_o08_policy_source.approvals_v1 (
        tenant_id,policy_snapshot_id,policy_snapshot_version,aggregate_identity,aggregate_raw_sha256,producer_id,
        producer_profile_binding_sha256,producer_configuration_sha256,direct_sources,policy_sources,
        unit_instrument_sources,review_id,review_sha256
    ) VALUES (:tenant_id,:policy_snapshot_id,:policy_snapshot_version,CAST(:aggregate_identity AS jsonb),
        :aggregate_raw_sha256,:producer_id,:producer_profile_binding_sha256,:producer_configuration_sha256,
        CAST(:direct_sources AS jsonb),CAST(:policy_sources AS jsonb),CAST(:unit_instrument_sources AS jsonb),
        :review_id,:review_sha256)
""")
_REGISTRATION = (
    ":tenant_id,:deployment_id,:manifest_version,:genesis_producer_id,:profile_name,:profile_version"
)
_CAPTURE = text(f"SELECT dayu_platform.capture_staged_o08_genesis_origin_v1({_REGISTRATION})")
_ORIGINS = text("""
    SELECT to_jsonb(g) FROM dayu_o08_stage.genesis_origin_v1 s
    CROSS JOIN LATERAL unnest(s.origin_refs) g
    WHERE (s.tenant_id,s.deployment_id,s.manifest_version,s.producer_id,s.profile_name,s.profile_version)
        =(:tenant_id,:deployment_id,:manifest_version,:genesis_producer_id,:profile_name,:profile_version)
    ORDER BY g.ordinal
""")
_SEAL = text(f"""
    SELECT q.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:policy_snapshot_id,:policy_snapshot_version,:artifact_id,:artifact_version,
        CAST(:artifact_content_sha256 AS character(64)),:deployment_id,:manifest_version,
        :genesis_producer_id,:profile_name,:profile_version) q
""")
_POLICY_KEY = """
    (tenant_id,policy_snapshot_id,policy_snapshot_version)=(:tenant_id,:policy_snapshot_id,:policy_snapshot_version)
"""
_OBSERVE = text(f"SELECT * FROM dayu_platform.quant_policy_snapshots WHERE {_POLICY_KEY}")
_RECEIPT = text(f"SELECT * FROM dayu_o08_policy_source.seal_receipts_v1 WHERE {_POLICY_KEY}")
_OBSERVE_XMIN = text(f"SELECT xmin::text::bigint FROM dayu_platform.quant_policy_snapshots WHERE {_POLICY_KEY}")
_FEE = text(f"""
    SELECT dayu_platform.fee_policy_projection_json_v1(q),dayu_platform.fee_cumulative_v1(q,'BUY',2,274)
    FROM dayu_platform.quant_policy_snapshots q WHERE {_POLICY_KEY}
""")
_DRIFT = text(f"UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=policy_bytes WHERE {_POLICY_KEY}")
_HASH_FUNCTIONS = ("count_pg_retained_nested_payload_nodes_v1", "hash_pg_retained_candidate_business_content_v1",
                   "profile_pg_retained_target_v1", "sources_pg_retained_business_v1")


def _install(
    conn: Connection, *, genesis_verifier_sha: str = _ORIGINAL_ORIGIN_VERIFIER_SHA, system_auth_installed: bool = False,
) -> None:
    """安装 Q09 和 O08。参数指定隔离事务、Genesis 校验摘要和现有 SYSTEM 授权状态。摘要或权限漂移时抛异常。"""
    if not system_auth_installed:
        auth_path = _SQL / "staged-o15-buy-t1-confirmation.sql"
        auth = codec._pinned(auth_path, _AUTH_PIN)
        conn.exec_driver_sql(full34._definitions(
            auth, b"CREATE FUNCTION dayu_platform._stage_o15_assert_system_v1",
            b"CREATE FUNCTION dayu_platform._stage_o15_confirmation_request_v1",
        ), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql("""
            ALTER FUNCTION dayu_platform._stage_o15_assert_system_v1(uuid) OWNER TO dayu_platform_function_owner;
            REVOKE ALL ON FUNCTION dayu_platform._stage_o15_assert_system_v1(uuid)
                FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
        """, execution_options=archive._NO_PARAMETERS)
    # 直接核对同一个 O15 授权函数，独立安装后的 O08 仍复用原函数身份和保护。
    assert conn.exec_driver_sql("""
        SELECT pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex'),
               pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef,
               ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(p.proacl) a
                     WHERE a.privilege_type='EXECUTE' AND a.grantee <> p.proowner)
        FROM pg_catalog.pg_proc p
        WHERE p.oid='dayu_platform._stage_o15_assert_system_v1(uuid)'::pg_catalog.regprocedure
    """).one() == (_SYSTEM_AUTH_SHA256, "dayu_platform_function_owner", False, [])
    for directory, sources in ((_GUARD, _Q09_SOURCES), (_SQL, _O08_SOURCES)):
        for name, digest in sources:
            source = codec._pinned(directory / name, digest).decode()
            if name == _O08_SOURCES[0][0]:
                assert source.count(_ORIGINAL_ORIGIN_VERIFIER_SHA) == 1
                source = source.replace(_ORIGINAL_ORIGIN_VERIFIER_SHA, genesis_verifier_sha)
            conn.exec_driver_sql(source, execution_options=archive._NO_PARAMETERS)


def _read_committed(admin: Engine, keys: Row) -> tuple[Row | None, str | None, int | None]:
    """在独立只读事务比较 Q09 整行、来源回执和物理写入版本。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        row = conn.execute(_OBSERVE, keys).mappings().one_or_none()
        origin = conn.execute(_RECEIPT, keys).mappings().one_or_none()
        xmin = conn.execute(_OBSERVE_XMIN, keys).scalar_one_or_none()
    return (dict(row) if row is not None else None,
            origin["genesis_origin_sha256"] if origin is not None else None, xmin)


def _artifact_locator(aggregate: dict[str, JsonValue]) -> Row:
    """为原生 O08 提取已存储聚合工件的准确三元组。"""
    locator: Row = {}
    for field in ("artifact_id", "artifact_version", "artifact_content_sha256"):
        value = aggregate[field]
        assert isinstance(value, (str, int))
        locator[field] = value
    return locator


def test_native_o08_seals_guarded_policy_from_reviewed_aggregate_and_native_genesis(
    genesis8_pg: tuple[Engine, Row], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用原生 Q02 组件和审批后聚合策略验证 O08 真提交及确认丢失恢复。"""
    admin, initial = genesis8_pg
    vectors = loads(archive._archived_sql(f"{full34._VECTORS}/vectors.json", full34._VECTOR_SHA))
    tenant = UUID(vectors["tenant_id"])
    policy_id = UUID(vectors["policy_snapshot_id"])
    version = vectors["policy_snapshot_version"]
    assert type(version) is int
    original = b64decode(vectors["policy_bytes_base64"], validate=True)
    profile = dict(genesis._REGISTRATION)
    genesis_producer = profile.pop("producer_id")
    keys: Row = {**profile, "tenant": tenant, "genesis_producer_id": genesis_producer,
                 "policy_snapshot_id": policy_id, "policy_snapshot_version": version}
    assert initial["verified"] is True and keys["tenant_id"] == tenant
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        prior_walkers = conn.execute(full34._FUNCTION_CATALOG, {"names": list(_HASH_FUNCTIONS)}).all()
        _install(conn)
        assert conn.execute(full34._FUNCTION_CATALOG, {"names": list(_HASH_FUNCTIONS)}).all() == prior_walkers
        origin_sha = conn.execute(_CAPTURE, keys).scalar_one()
        refs = conn.execute(_ORIGINS, keys).scalars().all()
        assert len(refs) == 8
        artifacts = seed_o08_policy_artifacts(
            conn, original, refs, tenant_id=tenant, policy_snapshot_id=policy_id,
            policy_snapshot_version=version,
        )
        faults = [
            seed_o08_policy_artifacts(
                conn, original, refs, tenant_id=tenant, policy_snapshot_id=uuid4(),
                policy_snapshot_version=version, strategy_fault=fault,
            )
            for fault in ("root", "security")
        ]
    assert isinstance(origin_sha, str) and len(origin_sha) == 64
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(_CAPTURE, keys).scalar_one() == origin_sha
    keys.update(_artifact_locator(artifacts.aggregate))
    assert _read_committed(admin, keys) == (None, None, None)

    wrong_scope = {**keys, "policy_snapshot_id": uuid4()}
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _SEAL, keys, "55000", "STAGED_O08_POLICY_SOURCE_APPROVAL_UNAVAILABLE")
        v6._assert_rejected(executor, _SEAL, keys, "25001", "STAGED_O08_POLICY_SEAL_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, _SEAL, {**keys, "tenant_id": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with monkeypatch.context() as patch:
            patch.setattr(reviewers, "_ROLE", _REVIEWER)
            with reviewers._reviewer(admin) as reviewer:
                v6._assert_rejected(reviewer, _SEAL, keys, "42501", "permission denied for schema dayu_platform")
                with reviewer.begin() as conn:
                    v6._tenant(conn, keys)
                    assert conn.execute(_APPROVE, artifacts.approval).rowcount == 1
                    assert conn.execute(_APPROVE, {
                        **artifacts.approval, "policy_snapshot_id": wrong_scope["policy_snapshot_id"],
                        "review_id": uuid4(),
                    }).rowcount == 1
                    for authored in faults:
                        assert conn.execute(_APPROVE, authored.approval).rowcount == 1
        v6._assert_rejected(rr, _SEAL, wrong_scope, "23514", "STAGED_O08_POLICY_SOURCE_INVALID")
        reasons = ("STRATEGY_WEIGHT_PLAN_ROOT_MISMATCH", "STRATEGY_WEIGHT_UNIT_ROSTER_MISMATCH")
        for authored, reason in zip(faults, reasons, strict=True):
            bad_keys = {**keys, **_artifact_locator(authored.aggregate),
                        "policy_snapshot_id": authored.approval["policy_snapshot_id"]}
            with pytest.raises(DBAPIError) as detected, rr.begin() as check:
                v6._tenant(check, bad_keys)
                check.execute(_SEAL, bad_keys).one()
            assert isinstance(detected.value.orig, CheckViolation)
            assert (detected.value.orig.diag.message_primary, detected.value.orig.diag.message_detail) == (
                "STAGED_O08_POLICY_SOURCE_INVALID", reason,
            )
            assert _read_committed(admin, bad_keys) == (None, None, None)
        v6._assert_rejected(rr, _SEAL, {**keys, "manifest_version": 2}, "23514", "O08_GENESIS_ORIGIN_INVALID")
        assert _read_committed(admin, wrong_scope) == (None, None, None)
        with rr.begin() as trial:
            v6._tenant(trial, keys)
            with trial.begin_nested() as rollback:
                assert trial.execute(_SEAL, keys).mappings().one()["state"] == "SEALED"
                assert _read_committed(admin, keys) == (None, None, None)
                rollback.rollback()
        assert _read_committed(admin, keys) == (None, None, None)
        with admin.begin() as blocker:
            scope_digest = codec._domain_hash("DAYU_STAGED_O08_POLICY_SCOPE_V1",
                                              codec._canonical([str(tenant), str(policy_id), version]))
            blocker.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:digest,0))"), {"digest": scope_digest})
            v6._assert_rejected(rr, _SEAL, keys, "40001", "STAGED_O08_POLICY_SEAL_RETRY")
        assert _read_committed(admin, keys) == (None, None, None)
        with rr.begin() as stale:
            v6._tenant(stale, keys)
            stale.exec_driver_sql("SELECT pg_current_snapshot()")
            written = prior_ack._commit_replay(rr, _SEAL, keys, monkeypatch)
            with pytest.raises(DBAPIError) as retry, stale.begin_nested():
                stale.execute(_SEAL, keys).one()
            assert isinstance(retry.value.orig, SerializationFailure)
            assert retry.value.orig.diag.message_primary == "STAGED_O08_POLICY_SEAL_RETRY"
        physical = _read_committed(admin, keys)
        v6._assert_rejected(rr, _SEAL, {**keys, "artifact_content_sha256": "0" * 64},
                            "23505", "STAGED_O08_POLICY_SOURCE_CONFLICT")
        assert _read_committed(admin, keys) == physical
    assert physical[:2] == (written, origin_sha)
    final = loads(artifacts.policy_bytes)
    assert type(physical[2]) is int
    assert (written["state"], written["row_version"], written["policy_snapshot_sha256"], written["policy_bytes"]) == (
        "SEALED", 1, vectors["expected_policy_semantic_digest"], artifacts.policy_bytes,
    )
    assert all(written[name] == final[name] for name in full34._POLICY_COLUMNS)
    assert written["currency"] == final["currency_unit"]["currency"]
    assert isinstance(stamp := written["created_at"], datetime) and stamp == written["sealed_at"]
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        fee, charge = conn.execute(_FEE, keys).one()
        assert loads(fee) == {name: final[name] for name in full34._FEE_KEYS} and charge == 0
    v6._assert_rejected(admin, _DRIFT, keys, "23514", "QUANT_STORAGE_PROFILE_VIOLATION")
