"""用真实 Q09 和 Q53 父键验证区间审批来源及时间。"""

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
from tests.integration.investment import test_b0_calibration_confidence_policy as confidence
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_policy_full34 as full
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/calibration-interval-policy.sql"
_PIN = "165967585761d22f6a5df495855288e7e58a604db519950e12acbf10f511f21e"
_TABLE = "dayu_platform.staged_calibration_interval_approvals_v1"
_RAW = text(f"SELECT * FROM dayu_platform._read_approved_calibration_intervals_v1({confidence._ARGUMENTS})")
_CUT = text(f"SELECT * FROM dayu_platform._read_cut_calibration_intervals_v1({cuts._CUT_ARGS})")
_REGISTER = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,threshold_policy_version,
        threshold_policy_sha256,policy_bytes_sha256,review_id,review_sha256,interval_policy_bytes,interval_policy_sha256,
        approved_at)
    VALUES ({confidence._ARGUMENTS},:policy_bytes_sha256,:review_id,:review_sha256,:interval_policy_bytes,
            :interval_policy_sha256,'2000-01-01Z') RETURNING interval_policy_sha256,approved_at
""")
_CUT_SEAL = text("""
    UPDATE dayu_platform.common_outcome_snapshots SET snapshot_state='CUT_SEALED',row_version=1,
        cut_sealed_at=clock_timestamp()
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version) AND snapshot_state='DRAFT'
""")
_DOMAIN = "DAYU_STAGED_CALIBRATION_INTERVAL_POLICY_V1"


def _member(decision: str, lower: int, upper: int) -> dict[str, JsonValue]:
    """从合成边界构造一个闭区间。"""
    return {"decision": decision, "lower_ppm": lower, "upper_ppm": upper}


def _document(correctness: list[JsonValue], empirical: list[JsonValue]) -> bytes:
    """编码独立审批的两个有序清单。"""
    return codec._canonical({
        "schema_name": "investment.staged-calibration-interval-policy", "schema_version": 1,
        "correctness": correctness, "empirical_success": empirical,
    })


def install_calibration_interval_policy_fixture(conn: Connection) -> None:
    """在已安装的精确 Q09 审批校验器之后安装区间候选。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _draft(conn: Connection, params: Row) -> Row:
    """使用原物理 FK 构建单独实验和 Q53；该测试只核对审批时间守卫。"""
    experiment: Row = {
        **params, "experiment_id": uuid4(), "experiment_version": 1,
        "experiment_config_sha256": phase._named_digest("interval-config"),
        "eligibility_sha256": phase._named_digest("interval-eligibility"),
        "stop_policy_sha256": phase._named_digest("interval-stop"),
        "cost_allocation_policy_sha256": phase._named_digest("interval-allocation"),
        "cost_recipient_manifest_sha256": phase._named_digest("interval-recipients"),
        "shared_pool_recipient_id": uuid4(),
        "shared_pool_recipient_sha256": phase._named_digest("interval-pool"),
        "created_at": phase._STAMP,
    }
    conn.execute(text("""
        INSERT INTO dayu_platform.quant_experiments (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,cost_base_currency,eligibility_sha256,
            assignment_mode,horizon_id,minimum_window_seconds,stop_policy_sha256,
            cost_allocation_policy_version,cost_allocation_policy_sha256,cost_recipient_manifest_sha256,
            shared_pool_recipient_id,shared_pool_recipient_sha256,shared_pool_weight_ppm,
            positive_cost_weight_recipient_count,state,row_version,created_at)
        VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
            :policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256,:cost_base_currency,:eligibility_sha256,
            'PAIRED_WITHIN_UNIT','fixture-interval',60,:stop_policy_sha256,
            1,:cost_allocation_policy_sha256,:cost_recipient_manifest_sha256,
            :shared_pool_recipient_id,:shared_pool_recipient_sha256,0,1,'DRAFT',0,:created_at)
    """), experiment)
    boundary, _, _ = cuts.make_draft_in_transaction(conn, experiment, cost_at_cut=cuts.single._empty_cost_set,
                                                     forward_count=0)
    conn.exec_driver_sql("RESET ROLE")
    return boundary


def test_interval_policy_is_explicit_immutable_and_bound_to_original_q09_and_cut(
    shadow_v6_pg: tuple[Engine, Engine],
) -> None:
    """真实父键验证签名范围、哈希、不可变性、审批时序及应用权限。"""
    admin, app = shadow_v6_pg
    vectors = loads(archive._archived_sql(f"{full._VECTORS}/vectors.json", full._VECTOR_SHA))
    raw = b64decode(vectors["policy_bytes_base64"], validate=True)
    policy: JsonValue = loads(raw)
    assert isinstance(policy, dict)
    currency = policy["currency_unit"]
    assert isinstance(currency, dict) and isinstance(currency["currency"], str)
    threshold_version, threshold_hash = policy["threshold_policy_version"], policy["threshold_policy_sha256"]
    assert type(threshold_version) is int and isinstance(threshold_hash, str)
    reject, caution, support = (
        _member("REJECT", -2147483648, -501), _member("CAUTION", -500, 500), _member("SUPPORT", 501, 2147483647),
    )
    correct: list[JsonValue] = [reject, caution, support]
    empirical: list[JsonValue] = [
        _member("REJECT", -2500, 70), _member("CAUTION", -41, 73),
        _member("SUPPORT", 50, 5500), _member("ABSTAIN", -1, -1),
    ]
    wire = _document(correct, empirical)
    expected_digest = codec._domain_hash(_DOMAIN, wire)
    with admin.begin() as conn:
        with pytest.raises(DBAPIError) as missing, conn.begin_nested():
            install_calibration_interval_policy_fixture(conn)
        runtime._assert_rejection(missing.value, "55000", "CALIBRATION_INTERVAL_Q09_VALIDATOR_UNAVAILABLE")
        confidence.install_calibration_confidence_policy_fixture(conn)
        install_calibration_interval_policy_fixture(conn)
        keys = full._seed_q09(conn, raw, UUID(vectors["tenant_id"]), UUID(vectors["policy_snapshot_id"]),
                             vectors["expected_policy_semantic_digest"])
        params: Row = {
            **keys, "cost_base_currency": currency["currency"], "threshold_policy_version": threshold_version, "threshold_policy_sha256": threshold_hash,
            "policy_bytes_sha256": sha256(raw).hexdigest(), "review_id": uuid4(), "review_sha256": "b" * 64,
            "interval_policy_bytes": wire, "interval_policy_sha256": "f" * 64,
        }
        before_approval = _draft(conn, params)
        with conn.begin_nested():
            confidence._as_owner(conn, params)
            confidence._reject(conn, _RAW.text, params, "55000", "CALIBRATION_INTERVAL_APPROVAL_UNAVAILABLE")
            conn.exec_driver_sql("RESET ROLE")
        for invalid in (
            b" " + wire,
            _document([caution, reject, support], empirical),
            _document([reject, _member("CAUTION", -499, 500), support], empirical),
            _document([reject, _member("CAUTION", -501, 500), support], empirical),
            _document([_member("REJECT", -2147483647, -501), caution, support], empirical),
            _document([reject, caution, _member("SUPPORT", 501, 2147483646)], empirical),
            _document([reject, caution, _member("SUPPORT", 501, 2147483648)], empirical),
            _document([*correct, _member("ABSTAIN", 0, 1)], empirical),
            _document(correct, empirical[:-1]),
            _document(correct, [*empirical[:-1], _member("SUPPORT", -1, -1)]),
            _document(correct, [*empirical[:-1], _member("ABSTAIN", 0, -1)]),
            wire.replace(b'"lower_ppm":-500', b'"lower_ppm":"-500"'),
            wire.replace(b'"lower_ppm":-500', b'"lower_ppm":-500,"lower_ppm":-500'),
        ):
            confidence._reject(conn, _REGISTER.text, {**params, "interval_policy_bytes": invalid},
                               "23514", "CALIBRATION_INTERVAL_POLICY_INVALID")
        confidence._reject(conn, _REGISTER.text, {**params, "policy_bytes_sha256": "0" * 64},
                           "23514", "CALIBRATION_INTERVAL_Q09_INVALID")
        envelope = policy["threshold_policy"]
        assert isinstance(envelope, dict) and isinstance(envelope["canonical_bytes_base64"], str)
        threshold_doc: JsonValue = loads(b64decode(envelope["canonical_bytes_base64"], validate=True))
        assert isinstance(threshold_doc, dict)
        spliced = codec._canonical({**threshold_doc, "threshold_policy_version": threshold_version + 1})
        bad_policy = codec._canonical({
            **policy, "threshold_policy": {
                **envelope, "canonical_bytes_base64": b64encode(spliced).decode(),
                "byte_length": len(spliced), "raw_sha256": sha256(spliced).hexdigest(),
            },
        })
        with conn.begin_nested() as substituted:
            assert conn.execute(confidence._POLICY, {**params, "wire": bad_policy}).rowcount == 1
            confidence._reject(conn, _REGISTER.text, {**params, "policy_bytes_sha256": sha256(bad_policy).hexdigest()},
                               "23514", "CALIBRATION_INTERVAL_Q09_INVALID")
            substituted.rollback()
        before = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        digest, approved = conn.execute(_REGISTER, params).one()
        after = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(approved, datetime) and before <= approved <= after
        assert digest == expected_digest and digest != params["interval_policy_sha256"]
        confidence._reject(conn, _REGISTER.text, params, "23505", 'duplicate key value violates unique constraint '
                           '"staged_calibration_interval_approvals_v1_pkey"')
        confidence._reject(conn, f"DELETE FROM {_TABLE}", {}, "55000", "SHADOW_REQUEST_IMMUTABLE")
        assert conn.execute(_CUT_SEAL, before_approval).rowcount == 1

    with admin.begin() as conn:
        after_approval = _draft(conn, params)
        with conn.begin_nested():
            confidence._as_owner(conn, params)
            confidence._reject(conn, _CUT.text, after_approval, "23514", "CALIBRATION_INTERVAL_BOUNDARY_INVALID")
            conn.exec_driver_sql("RESET ROLE")
        assert conn.execute(_CUT_SEAL, after_approval).rowcount == 1

    with app.begin() as conn:
        confidence._reject(conn, _RAW.text, params, "42501",
                           "permission denied for function _read_approved_calibration_intervals_v1")
        confidence._reject(conn, _CUT.text, after_approval, "42501",
                           "permission denied for function _read_cut_calibration_intervals_v1")
        confidence._reject(conn, f"SELECT * FROM {_TABLE}", {}, "42501",
                           "permission denied for table staged_calibration_interval_approvals_v1")

    with admin.begin() as conn:
        confidence._as_owner(conn, params)
        expected = [
            (kind, member["decision"], member["lower_ppm"], member["upper_ppm"], expected_digest, approved)
            for kind, entries in (("CORRECTNESS", correct), ("EMPIRICAL_SUCCESS", empirical))
            for member in entries if isinstance(member, dict)
        ]
        assert conn.execute(_RAW, params).all() == expected
        assert conn.execute(_CUT, after_approval).all() == expected
        confidence._reject(conn, _CUT.text, before_approval, "23514", "CALIBRATION_INTERVAL_APPROVAL_TOO_LATE")
        confidence._reject(conn, _CUT.text, {**after_approval, "outcome_snapshot_sha256": "0" * 64},
                           "23514", "CALIBRATION_INTERVAL_BOUNDARY_INVALID")
        confidence._reject(conn, _RAW.text, {**params, "tenant_id": uuid4()},
                           "42501", "CALIBRATION_INTERVAL_SCOPE_DENIED")
        confidence._reject(conn, _RAW.text, {**params, "threshold_policy_sha256": "0" * 64},
                           "55000", "CALIBRATION_INTERVAL_APPROVAL_UNAVAILABLE")
        with conn.begin_nested() as drift:
            conn.exec_driver_sql("RESET ROLE")
            changed = codec._canonical({**policy, "reference_max_age_microseconds": 1})
            assert conn.execute(confidence._POLICY, {**params, "wire": changed}).rowcount == 1
            confidence._as_owner(conn, params)
            confidence._reject(conn, _CUT.text, after_approval, "23514", "CALIBRATION_INTERVAL_Q09_INVALID")
            drift.rollback()
