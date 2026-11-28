"""用真实 O33 Q85 证明独立审批的单一简报外部门槛。"""

from base64 import b64decode, b64encode
from contextlib import contextmanager
from hashlib import sha256
from json import loads
from pathlib import Path
from secrets import token_hex
from typing import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_policy as brief
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-external-gate.sql"
_PIN = "70238832260554c74042bfa93181ced7b46f7e1c8987d6db3a4b71b927580d31"
_GATE = "LEDGER_CUT_REPLAY_EXACT"
_PROFILE = "NATIVE_LEDGER_PREFIX_V1"
_ROLE = "dayu_brief_gate_reviewer"
_APPROVAL = "dayu_platform.staged_brief_external_gate_approvals_v1"
_INSERT = text(f"""
    INSERT INTO {_APPROVAL} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,policy_bytes_sha256,
        profile_code,profile_version,gate_code,review_id,review_sha256
    ) VALUES (
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256,:policy_bytes_sha256,
        :profile_code,1,:gate_code,:review_id,:review_sha256
    )
""")
_READ = text("""
    SELECT x.* FROM dayu_platform.common_outcome_snapshots s
    CROSS JOIN LATERAL dayu_platform._read_brief_ledger_external_gate_v1(s) x
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_Row = final._Row


@contextmanager
def _reviewer(admin: Engine) -> Iterator[Engine]:
    """建立只有独立门槛审批权限的测试登录，最终销毁该登录。"""
    login = f"dayu_fixture_brief_gate_{token_hex(8)}"
    secret = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE ROLE "{login}" LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION '
            f"NOBYPASSRLS PASSWORD '{secret}'",
        )
        conn.exec_driver_sql(f'GRANT {_ROLE} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    reviewer = create_engine(admin.url.set(username=login, password=secret), hide_parameters=True)
    try:
        yield reviewer
    finally:
        reviewer.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')


def _prepare_policy(conn: Connection, scope: _Row) -> _Row:
    """只为合成简报装配这一固定门槛声明，其余 full34 前像保持不变。"""
    policy = brief.prepare_brief_policy_fixture(conn, scope)
    wire = policy["policy_bytes"]
    assert isinstance(wire, bytes)
    document: JsonValue = loads(wire)
    assert isinstance(document, dict) and isinstance(envelope := document["brief_policy"], dict)
    encoded = envelope["canonical_bytes_base64"]
    assert isinstance(encoded, str)
    body: JsonValue = loads(b64decode(encoded, validate=True))
    assert isinstance(body, dict)
    body["required_external_gate_codes"] = [_GATE]
    raw = codec._canonical(body)
    digest = sha256(raw).hexdigest()
    envelope.update(byte_length=len(raw), canonical_bytes_base64=b64encode(raw).decode(), raw_sha256=digest)
    document["brief_policy_sha256"] = digest
    updated = codec._canonical(document)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire,brief_policy_sha256=:digest
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), {**policy, "wire": updated, "digest": digest}).rowcount == 1
    return {**policy, "policy_bytes": updated, "policy_bytes_sha256": sha256(updated).hexdigest(),
            "brief_policy_sha256": digest}


def _read(conn: Connection, keys: _Row) -> _Row:
    """作为固定 owner 读取同一 Q85 门槛证据，数据库拒绝向调用方传播。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = dict(conn.execute(_READ, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return result


@pytest.mark.parametrize("approved", [True, False], ids=["reviewed", "unapproved"])
def test_brief_gate_uses_independent_review_and_exact_retained_q85(
    shadow_v6_candidate_pg: tuple[Engine, Engine], approved: bool,
) -> None:
    """原生三臂发布后精确验证独立批准、来源证明和无完整注册表就绪声明。"""
    admin, _ = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=_prepare_policy)
    with admin.begin() as conn:
        brief.install_human_brief_policy_fixture(conn)
        conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        policy = dict(conn.execute(brief._POLICY, unit).mappings().one())
        wire = policy["policy_bytes"]
        assert isinstance(wire, bytes)
    params = {**policy, **unit, "profile_code": _PROFILE, "gate_code": _GATE, "review_id": uuid4(),
              "review_sha256": sha256(b"synthetic independent ledger gate review").hexdigest(),
              "policy_bytes_sha256": sha256(wire).hexdigest()}
    with _reviewer(admin) as reviewer:
        with pytest.raises(DBAPIError) as wrong, reviewer.begin() as conn:
            v6._tenant(conn, params)
            conn.execute(_INSERT, {**params, "policy_bytes_sha256": "f" * 64})
        o44._assert_rejection(wrong.value, "23514", "BRIEF_EXTERNAL_GATE_APPROVAL_INVALID")
        if approved:
            with reviewer.begin() as conn:
                v6._tenant(conn, params)
                assert conn.execute(_INSERT, params).rowcount == 1
        with system.staged_system_engine(admin) as executor:
            rr = executor.execution_options(isolation_level="REPEATABLE READ")
            keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
            with rr.begin() as writer:
                v6._tenant(writer, keys)
                writer.execute(final._FINAL, keys).one()
        db_read = admin.execution_options(isolation_level="REPEATABLE READ")
        if not approved:
            with pytest.raises(DBAPIError) as missing, db_read.begin() as conn:
                v6._tenant(conn, keys)
                _read(conn, keys)
            o44._assert_rejection(missing.value, "55000", "BRIEF_EXTERNAL_GATE_APPROVAL_UNAVAILABLE")
            with pytest.raises(DBAPIError) as late, reviewer.begin() as conn:
                v6._tenant(conn, params)
                conn.execute(_INSERT, params)
            o44._assert_rejection(late.value, "23514", "BRIEF_EXTERNAL_GATE_APPROVAL_INVALID")
            return
        with db_read.begin() as conn:
            v6._tenant(conn, keys)
            receipt = _read(conn, keys)
            assert (receipt["gate_code"], receipt["profile_code"], receipt["profile_version"],
                    receipt["full_registry_ready"]) == (_GATE, _PROFILE, 1, False)
            assert isinstance(receipt["evidence_sha256"], str) and len(receipt["evidence_sha256"]) == 64
            with pytest.raises(DBAPIError) as drift, conn.begin_nested():
                conn.exec_driver_sql("""
                    ALTER TABLE dayu_platform.common_outcome_ledger_cuts DISABLE TRIGGER common_outcome_ledger_cut_no_change_v1
                """)
                assert conn.execute(text("""
                    UPDATE dayu_platform.common_outcome_ledger_cuts SET cash_root_sha256=repeat('f',64)
                    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND arm_code='A2'
                """), keys).rowcount == 1
                _read(conn, keys)
            o44._assert_rejection(drift.value, "23514", "BRIEF_EXTERNAL_GATE_EVIDENCE_INVALID")
            with pytest.raises(DBAPIError) as acl, conn.begin_nested():
                conn.exec_driver_sql("""
                    GRANT EXECUTE ON FUNCTION dayu_platform._outcome_cut_hash_v1(text,jsonb) TO dayu_platform_app
                """)
                _read(conn, keys)
            o44._assert_rejection(acl.value, "55000", "BRIEF_EXTERNAL_GATE_PROFILE_UNAVAILABLE")
        with db_read.begin() as conn:
            v6._tenant(conn, keys)
            assert _read(conn, keys) == receipt
