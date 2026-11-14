"""在原 575 隔离库验证管理员独立发布的八个组件与持久化 Q09 的语义一致性。"""

from base64 import b64decode
from collections.abc import Iterator
from json import loads
from uuid import UUID

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment.conftest import _cleanup_cluster, _create_database, _start_cluster, run_alembic_upgrade
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_C9 = "c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation"
_FIXTURE = "full88-genesis8-native-initial-positive-fixture-v7b-stage-20261028"
_RUNNER = "full88-genesis8-first-native-Root-runner-v11b-stage-20261028"
_REGISTRY = "full88-M1-bootstrap-genesis-registry-SQL-v4-stage-20261027"
_PUBLISHER = "full88-M1-genesis-eight-policy-components-SQL-v5b-stage-20261028"
_STAGED = (
    (f"{_C9}/staged0009-baseline-bridge.sql", "3817547708d1d3d88062f20b78eda33b4826277f0dab2d9ce2491542af16cd56"),
    (f"{_C9}/install-unit.sql", "c759dfb359f1cba529c1e13b0b75461accf1ba2e8a775e5ac424bc3296e918dd"),
    (f"{_C9}/install-reservation-unit.sql", "3cbe4fec9a5962b9a8d1376be1d6ae273a7f9b09cc4adbfa39842ff503e8fbf2"),
)
_INSTALLS = (
    (f"{_REGISTRY}/install.sql", "dfb3e2c4032599bb4bf455b4e6216796e032586c476e901ca4ce2ad9072afaf9"),
    (f"{full34._THRESHOLD}/install.sql", full34._THRESHOLD_SHA),
    (f"{full34._SEMANTIC}/install.sql", full34._SEMANTIC_SHA),
    (f"{_PUBLISHER}/install.sql", "26acb3d1d74e8519251795a36884c56d42e1a137ee150b9e69d8a058e8211529"),
    (f"{_RUNNER}/organization-seed.sql", "20a8dd85cebbd5d18cb7bdf2e4aaad46fdb62dfc8857135bcda514c97a7e779b"),
)
_BEGIN = (f"{_FIXTURE}/00-begin.sql", "d8fb18894ca79a32e9ca4df2645a93ec5779e8278ed55d0bf2971df2d9d50a3f")
_CONTEXT = (f"{_FIXTURE}/01-context.sql", "05def3cb776ad1193dbe264fc6371313e96014288180fad14bc7b05c57cf252a")
_REGISTER = (f"{_FIXTURE}/10-register.sql", "0db9450dd9ee4595a91de75bc32efd8be225cb45f95799dd44eb6392f98231d0")
_PUBLISH = (f"{_FIXTURE}/11-publish.sql", "b88d6a0b1b9fd2805974c3fe6a3d382caf2e32dc680e4d44ab5578490339e44b")
_VERIFY = (f"{_FIXTURE}/12-verify-actual.sql", "eaad01a6d12779b5cb4925cc18d0375302b243d154624cc0516632e23066fb1d")
_LOAD = (f"{_FIXTURE}/20-load-existing.sql", "63d7e01af2e9eb69ae0234191b2a2be6c8b7fe5ef7b157e32b7d811be715e979")
_REPLAY = (f"{_FIXTURE}/21-replay.sql", "1082f2775a9a2ff3cff3ed60ecd36576df6424010d53e697281737440636c140")
_COMMIT = (f"{_FIXTURE}/30-commit.sql", "e83e8c1f4ad612a5bd92067c29bdb9b1597fd541ebed41026079aabd6a4a5bf3")
_SUMMARY = (f"{_FIXTURE}/31-summary.sql", "1a46d119fa6bddcb84e02e697b6d4a5bedf9340c6959c5e65bbe3dadc99c1787")
_REGISTRATION = {
    "tenant_id": UUID("11111111-1111-4111-8111-111111111111"),
    "deployment_id": UUID("22222222-2222-4222-8222-222222222222"),
    "producer_id": UUID("33333333-3333-4333-8333-333333333333"),
    "profile_name": "SHADOW_SOURCE_BOOTSTRAP_V1", "profile_version": 1, "manifest_version": 1,
}
_KINDS = ("EXECUTION", "FEE", "RISK", "THRESHOLD", "RETURN", "BRIEF", "BILLING", "LIMITS")
_SCOPE = ":tenant_id, :deployment_id, :manifest_version, :producer_id, :profile_name, :profile_version"
_PUBLISH_SCOPE = text(f"""
    SELECT pg_catalog.cardinality(dayu_shadow_bootstrap_publish.publish_genesis_policy_components_v1({_SCOPE}))
""")
_REGISTER_FEE_DRIFT = text("""
    SELECT (dayu_shadow_bootstrap.register_shadow_source_bootstrap_v1(
        dayu_platform.encode_pg_retained_json_value_v1(
            pg_catalog.jsonb_set(
                pg_catalog.jsonb_set(m.document, '{manifest_version}', pg_catalog.to_jsonb(:new_version)),
                '{producer_configuration,canonical_bytes_hex}', pg_catalog.to_jsonb(pg_catalog.encode(
                    dayu_platform.encode_pg_retained_json_value_v1(
                        pg_catalog.jsonb_set(m.config, '{components,1,values,slippage_ppm}', '1'::jsonb)::json,
                        1), 'hex')))::json, 1))).manifest_version
    FROM dayu_shadow_bootstrap.registrations_v1 AS r
    CROSS JOIN LATERAL (SELECT
        dayu_platform.parse_pg_retained_canonical_document_v1(r.manifest_bytes)::jsonb AS document,
        dayu_platform.parse_pg_retained_canonical_document_v1(r.producer_configuration_bytes)::jsonb AS config
    ) AS m
    WHERE (r.tenant_id, r.deployment_id, r.manifest_version, r.producer_id, r.profile_name, r.profile_version)
          = (:tenant_id, :deployment_id, :manifest_version, :producer_id, :profile_name, :profile_version)
""")
_NATIVE_WRITES = text("""
    SELECT coalesce(sum(n_tup_ins + n_tup_upd + n_tup_del), 0)
    FROM pg_catalog.pg_stat_xact_user_tables
    WHERE relid IN ('dayu_shadow_bootstrap.registrations_v1'::regclass,
                    'dayu_platform.quant_artifacts'::regclass,
                    'dayu_platform.quant_policy_snapshots'::regclass)
""")
_MATCH = text(f"""
    WITH parents AS MATERIALIZED (
        SELECT g.ordinal, g.kind, a.artifact_id, a.inline_bytes
        FROM pg_catalog.unnest(dayu_shadow_bootstrap_publish._verify_genesis_components_origin_v1({_SCOPE})) AS g
        JOIN dayu_platform.quant_artifacts AS a ON (
            a.tenant_id, a.artifact_id, a.artifact_version, a.artifact_content_sha256, a.schema_name,
            a.schema_version, a.state, a.producer_receipt_schema_name, a.producer_receipt_schema_version,
            a.producer_receipt_sha256
        ) = (
            g.tenant_id, g.artifact_id, g.artifact_version, g.artifact_content_sha256, g.schema_name,
            g.schema_version, g.state, g.producer_receipt_schema_name, g.producer_receipt_schema_version,
            g.producer_receipt_sha256
        )
        WHERE a.content_mode='INLINE' AND a.state='SEALED'
    ), ordered AS (
        SELECT array_agg(ordinal ORDER BY ordinal) AS ordinals, array_agg(kind ORDER BY ordinal) AS kinds,
               array_agg(inline_bytes ORDER BY ordinal) AS documents, count(DISTINCT artifact_id) AS distinct_ids
        FROM parents
    )
    SELECT ordinals, kinds, distinct_ids,
           dayu_platform._m1_new_policy_semantic_match_candidate_v1(
               p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, documents, p.policy_bytes
           ), dayu_platform._m1_new_policy_semantic_digest_candidate_v1(
               p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, documents
           ), p.policy_bytes, p.policy_snapshot_sha256, p.threshold_policy_sha256
    FROM dayu_platform.quant_policy_snapshots AS p CROSS JOIN ordered
    WHERE (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256)
          = (:tenant_id, :policy_snapshot_id, :policy_snapshot_version, :policy_snapshot_sha256)
      AND p.state='SEALED'
""")


def _execute_frozen(conn: Connection, *sources: tuple[str, str]) -> None:
    """参数为隔离连接及归档文件与 SHA 对。执行完整源字节，缺件或 SQL 错误时抛异常。"""
    for path, digest in sources:
        conn.exec_driver_sql(archive._archived_sql(path, digest).decode(), execution_options=archive._NO_PARAMETERS)


@pytest.fixture
def genesis8_pg() -> Iterator[tuple[Engine, dict[str, SqlScalar]]]:
    """无参数。产出安装原 575 和八源发布器的隔离引擎，失败时清理独占集群。"""
    cluster = _start_cluster()
    database = f"dayu_genesis8_{cluster.suffix}".replace("-", "")
    try:
        _create_database(cluster.bootstrap_dsn, database)
        dsn = cluster.dsn_for_database(database, "postgres")
        run_alembic_upgrade(dsn)
        engine = create_engine(dsn, hide_parameters=True, poolclass=NullPool)
        try:
            with engine.begin() as conn:
                assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                assert conn.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                    "0008_candidate_intake"
                )
                conn.exec_driver_sql("SET LOCAL dayu.bootstrap_profile = 'root-owned-fresh-empty-v1'")
                _execute_frozen(conn, *_STAGED)
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                _execute_frozen(conn, *_INSTALLS)
                _execute_frozen(conn, _BEGIN, _CONTEXT, _REGISTER, _PUBLISH, _VERIFY, _COMMIT)
                initial = _read_summary(conn)
            yield engine, initial
        finally:
            engine.dispose()
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _read_summary(conn: Connection) -> dict[str, SqlScalar]:
    """参数为已提交发布或重放的连接。返回原摘要行，无记录或摘要失配时抛异常。"""
    path, digest = _SUMMARY
    return dict(conn.exec_driver_sql(archive._archived_sql(path, digest).decode()).mappings().one())


def test_published_genesis8_matches_persisted_q09(genesis8_pg: tuple[Engine, dict[str, SqlScalar]]) -> None:
    """以实际发布的独立组件验证持久 Q09，并用已发布的费率偏移组验证拒绝。"""
    engine, initial = genesis8_pg
    vectors = loads(archive._archived_sql(f"{full34._VECTORS}/vectors.json", full34._VECTOR_SHA))
    policy_bytes = b64decode(vectors["policy_bytes_base64"], validate=True)
    doc = loads(policy_bytes)
    digest = vectors["expected_policy_semantic_digest"]
    key: dict[str, SqlScalar] = {
        "tenant_id": _REGISTRATION["tenant_id"], "policy_snapshot_id": UUID(vectors["policy_snapshot_id"]),
        "policy_snapshot_version": vectors["policy_snapshot_version"], "policy_snapshot_sha256": digest,
    }
    assert key["tenant_id"] == UUID(vectors["tenant_id"])
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        _execute_frozen(conn, _BEGIN, _CONTEXT, _LOAD, _VERIFY, _REPLAY, _VERIFY, _COMMIT)
        replay = _read_summary(conn)
        assert initial["verified"] is replay["verified"] is True
        assert initial["checked_count"] == replay["checked_count"] == len(_KINDS)
        assert replay["backend_pid"] != initial["backend_pid"]
        for field in ("database_oid", "bundle_sha256", "physical_sha256", "refs_sha256", "registry_sha256"):
            assert replay[field] == initial[field]
        assert (replay["native_insert_count"], replay["native_update_count"], replay["native_delete_count"]) == (0, 0, 0)
        assert (replay["registry_insert_count"], replay["registry_update_count"], replay["registry_delete_count"]) == (0, 0, 0)
    drift = {**_REGISTRATION, "manifest_version": 2}
    with engine.begin() as conn:
        phase._insert(conn, phase._POLICY, {
            **key, **{column: doc[column] for column in full34._POLICY_COLUMNS},
            "policy_bytes": policy_bytes, "currency": doc["currency_unit"]["currency"],
            "state": "SEALED", "row_version": 1, "created_at": phase._STAMP, "sealed_at": phase._STAMP,
        })
        assert conn.execute(_REGISTER_FEE_DRIFT, {**_REGISTRATION, "new_version": 2}).scalar_one() == 2
        assert conn.execute(_PUBLISH_SCOPE, drift).scalar_one() == len(_KINDS)

    with engine.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        # 原来源校验对实际组件取得 FOR SHARE，使用零 DML 计数验证观察范围。
        assert conn.execute(_NATIVE_WRITES).scalar_one() == 0
        installed = conn.execute(full34._FUNCTION_CATALOG, {"names": [full34._EXTRACTOR]}).one()
        assert tuple(installed) == (full34._EXTRACTOR, full34._EXTRACTOR_SHA)
        expected = (
            list(range(len(_KINDS))), list(_KINDS), len(_KINDS),
            b64decode(vectors["expected_semantic_projection_base64"], validate=True), digest, policy_bytes, digest,
            vectors["expected_threshold_semantic_digest"],
        )
        assert tuple(conn.execute(_MATCH, {**key, **_REGISTRATION}).one()) == expected
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(_MATCH, {**key, **drift}).one()
        assert isinstance(rejected.value.orig, CheckViolation)
        assert rejected.value.orig.diag.message_primary == "M1_NEW_POLICY_SEMANTIC_CANDIDATE_INVALID"
        assert tuple(conn.execute(_MATCH, {**key, **_REGISTRATION}).one()) == expected
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(full34._ORIGINAL_EXTRACT, key)
        assert isinstance(denied.value.orig, CheckViolation)
        assert denied.value.orig.diag.message_detail == full34._EXTRACTOR_DETAIL
        assert conn.execute(_NATIVE_WRITES).scalar_one() == 0
