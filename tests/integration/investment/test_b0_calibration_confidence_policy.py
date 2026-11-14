"""复验原 Q09 与独立审批的置信度分区。"""

from base64 import b64decode, b64encode
from datetime import datetime
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_policy_full34 as full
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/calibration-confidence-policy.sql"
_PIN = "1ff7526033df5808d22b966f26144b7cefb2033730bcb31944cded98ba09e52f"
_TABLE = "dayu_platform.staged_confidence_partition_approvals_v1"
_ARGUMENTS = """
    CAST(:tenant_id AS uuid),CAST(:policy_snapshot_id AS uuid),CAST(:policy_snapshot_version AS bigint),
    CAST(:policy_snapshot_sha256 AS char(64)),CAST(:threshold_policy_version AS bigint),
    CAST(:threshold_policy_sha256 AS char(64))
"""
_READ = text(f"SELECT * FROM dayu_platform._read_approved_confidence_partition_v1({_ARGUMENTS})")
_REGISTER = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,threshold_policy_version,
        threshold_policy_sha256,policy_bytes_sha256,review_id,review_sha256,partition_bytes,partition_sha256,approved_at)
    VALUES ({_ARGUMENTS},:policy_bytes_sha256,:review_id,:review_sha256,:partition_bytes,:partition_sha256,'2000-01-01Z')
    RETURNING partition_sha256,approved_at
""")
_POLICY = text("""
    UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire
    WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version)
        =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version)
""")
_HASH_DOMAIN = "DAYU_STAGED_CALIBRATION_CONFIDENCE_PARTITION_V1"
_Row = dict[str, SqlScalar]


def _partition(buckets: list[JsonValue]) -> bytes:
    """编码新的独立置信度分区，保留数组顺序。"""
    return codec._canonical({
        "schema_name": "investment.staged-calibration-confidence-partition",
        "schema_version": 1,
        "buckets": buckets,
    })


def install_calibration_confidence_policy_fixture(conn: Connection) -> None:
    """安装经固定摘要验证的原阈值语法、语义摘要和新候选。"""
    full._install(conn)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _as_owner(conn: Connection, params: _Row) -> None:
    """绑定原非登录 owner 与明确测试租户。"""
    v6._tenant(conn, {**params, "tenant": params["tenant_id"]})
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")


def _reject(conn: Connection, query: str, params: _Row, state: str, primary: str) -> None:
    """验证固定数据库拒绝并回滚当前保存点。"""
    with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
        conn.execute(text(query), params).all()
    runtime._assert_rejection(rejected.value, state, primary)


def test_o08_partition_requires_immutable_independent_approval_bound_to_full_q09(
    shadow_v6_pg: tuple[Engine, Engine],
) -> None:
    """使用冻结 full34 策略验证准确分区、身份、长度与原阈值语义。"""
    admin, app = shadow_v6_pg
    vectors = loads(archive._archived_sql(f"{full._VECTORS}/vectors.json", full._VECTOR_SHA))
    raw = b64decode(vectors["policy_bytes_base64"], validate=True)
    original: JsonValue = loads(raw)
    assert isinstance(original, dict)
    threshold_version, threshold_sha = original["threshold_policy_version"], original["threshold_policy_sha256"]
    assert type(threshold_version) is int and isinstance(threshold_sha, str)
    low: dict[str, JsonValue] = {"lower_ppm": 0, "upper_ppm": 31}
    middle: dict[str, JsonValue] = {"lower_ppm": 31, "upper_ppm": 500000}
    high: dict[str, JsonValue] = {"lower_ppm": 500000, "upper_ppm": 1000000}
    partition = _partition([low, middle, high])
    expected_digest = codec._domain_hash(_HASH_DOMAIN, partition)
    with admin.begin() as conn:
        with pytest.raises(DBAPIError) as unbound, conn.begin_nested():
            conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        runtime._assert_rejection(unbound.value, "55000", "CALIBRATION_CONFIDENCE_Q09_VALIDATOR_UNAVAILABLE")
        install_calibration_confidence_policy_fixture(conn)
        keys = full._seed_q09(conn, raw, UUID(vectors["tenant_id"]), UUID(vectors["policy_snapshot_id"]),
                             vectors["expected_policy_semantic_digest"])
        params: _Row = {
            **keys, "threshold_policy_version": threshold_version, "threshold_policy_sha256": threshold_sha,
            "policy_bytes_sha256": sha256(raw).hexdigest(), "review_id": uuid4(),
            "review_sha256": sha256(b"synthetic independently approved partition").hexdigest(),
            "partition_bytes": partition, "partition_sha256": "f" * 64,
        }
        with conn.begin_nested():
            _as_owner(conn, params)
            _reject(conn, _READ.text, params, "55000", "CALIBRATION_CONFIDENCE_APPROVAL_UNAVAILABLE")
            conn.exec_driver_sql("RESET ROLE")
        for malformed in (
            b" " + partition,
            _partition([]),
            _partition([middle, high]),
            _partition([low, high]),
            _partition([low, {"lower_ppm": 30, "upper_ppm": 500000}, high]),
            _partition([low, middle, {"lower_ppm": 500000, "upper_ppm": 999999}]),
            _partition([low, {"lower_ppm": 31, "upper_ppm": 31}, {"lower_ppm": 31, "upper_ppm": 1000000}]),
            _partition([low, {"lower_ppm": 31, "upper_ppm": "1000000"}]),
            _partition([{"lower_ppm": 0, "upper_ppm": 1000000, "midpoint_ppm": 500000}]),
            partition.replace(b'"lower_ppm":0', b'"lower_ppm":0,"lower_ppm":0'),
            partition.replace(b'"upper_ppm":31', b'"upper_ppm":31.0'),
        ):
            _reject(conn, _REGISTER.text, {**params, "partition_bytes": malformed},
                    "23514", "CALIBRATION_CONFIDENCE_PARTITION_INVALID")
        for drift in (
            {"policy_snapshot_sha256": "0" * 64}, {"threshold_policy_version": threshold_version + 1},
            {"threshold_policy_sha256": "0" * 64}, {"policy_bytes_sha256": "0" * 64},
        ):
            _reject(conn, _REGISTER.text, {**params, **drift}, "23514", "CALIBRATION_CONFIDENCE_Q09_INVALID")
        # Even a second reviewer cannot use structurally canonical bytes with a spliced nested policy.
        envelope = original["threshold_policy"]
        assert isinstance(envelope, dict) and isinstance(envelope["canonical_bytes_base64"], str)
        nested: JsonValue = loads(b64decode(envelope["canonical_bytes_base64"], validate=True))
        assert isinstance(nested, dict)
        replacement = codec._canonical({**nested, "threshold_policy_version": threshold_version + 1})
        forged = codec._canonical({
            **original, "threshold_policy": {
                **envelope, "canonical_bytes_base64": b64encode(replacement).decode(),
                "byte_length": len(replacement), "raw_sha256": sha256(replacement).hexdigest(),
            },
        })
        with conn.begin_nested() as nested_drift:
            assert conn.execute(_POLICY, {**params, "wire": forged}).rowcount == 1
            _reject(conn, _REGISTER.text, {**params, "policy_bytes_sha256": sha256(forged).hexdigest()},
                    "23514", "CALIBRATION_CONFIDENCE_Q09_INVALID")
            nested_drift.rollback()
        with conn.begin_nested() as draft:
            assert conn.execute(text("""
                UPDATE dayu_platform.quant_policy_snapshots SET state='DRAFT',sealed_at=NULL,row_version=0
                WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version)
                    =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version)
            """), params).rowcount == 1
            _reject(conn, _REGISTER.text, params, "23514", "CALIBRATION_CONFIDENCE_Q09_INVALID")
            draft.rollback()
        before = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        digest, approved = conn.execute(_REGISTER, params).one()
        after = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(approved, datetime) and before <= approved <= after
        assert digest == expected_digest and digest != params["partition_sha256"]
        _reject(conn, _REGISTER.text, params, "23505", 'duplicate key value violates unique constraint '
                '"staged_confidence_partition_approvals_v1_pkey"')
        _reject(conn, f"UPDATE {_TABLE} SET review_sha256=repeat('f',64)", params,
                "55000", "SHADOW_REQUEST_IMMUTABLE")
        _reject(conn, f"TRUNCATE {_TABLE}", params, "55000", "SHADOW_REQUEST_IMMUTABLE")

    with app.begin() as conn:
        v6._tenant(conn, {**params, "tenant": params["tenant_id"]})
        _reject(conn, _READ.text, params, "42501", "permission denied for function _read_approved_confidence_partition_v1")
        _reject(conn, f"SELECT * FROM {_TABLE}", params, "42501",
                "permission denied for table staged_confidence_partition_approvals_v1")
    admin.dispose()
    with admin.begin() as conn:
        _as_owner(conn, params)
        assert conn.execute(_READ, params).all() == [
            (0, 0, 31, 15, expected_digest, approved),
            (1, 31, 500000, 250015, expected_digest, approved),
            (2, 500000, 1000000, 750000, expected_digest, approved),
        ]
        _reject(conn, _READ.text, {**params, "tenant_id": uuid4()},
                "42501", "CALIBRATION_CONFIDENCE_SCOPE_DENIED")
        _reject(conn, _READ.text, {**params, "threshold_policy_sha256": "0" * 64},
                "55000", "CALIBRATION_CONFIDENCE_APPROVAL_UNAVAILABLE")
        _reject(conn, _REGISTER.text, params, "42501",
                "permission denied for table staged_confidence_partition_approvals_v1")
        conn.exec_driver_sql("RESET ROLE")
        # The outer wire can retain valid structure and nevertheless drift from its approved raw SHA.
        changed = codec._canonical({**original, "reference_max_age_microseconds": 1})
        with conn.begin_nested() as drift:
            assert conn.execute(_POLICY, {**params, "wire": changed}).rowcount == 1
            _as_owner(conn, params)
            _reject(conn, _READ.text, params, "23514", "CALIBRATION_CONFIDENCE_Q09_INVALID")
            drift.rollback()
