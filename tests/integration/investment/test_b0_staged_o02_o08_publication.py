"""验证审批后的 O02 工件发布和同一来源上的 O08 原生封存。"""

from base64 import b64decode
from datetime import datetime
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_genesis8_q09 as genesis
from tests.integration.investment import test_b0_human_brief_eligible_pause as prior_ack
from tests.integration.investment import test_b0_human_brief_external_gate as reviewers
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment import test_b0_staged_o08_policy_seal as o08
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_policy_artifact_fixture import (
    O08PolicyArtifacts,
    o02_intake_parameters,
    plan_o08_policy_artifacts,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_genesis8_q09 import genesis8_pg as genesis8_pg

pytestmark = pytest.mark.integration
_GUARD = Path(__file__).with_name("fixtures") / "q02_q08_chain" / "q02.sql"
_GUARD_PIN = "88542995393b01315581fa4c4456cd9576c2ac507825c46913c6635718a49734"
_SOURCE = o08._SQL / "staged-o02-o08-publication.sql"
_PIN = "333511b7b78ce5a2ffce3864cdf4055ea7bb25167c2aabc2e4abc9f94f3aea6d"
_ACK = "synthetic O02 publication commit acknowledgement loss"
_COUNT = 6
_INTAKE_REVIEWER = "dayu_o02_o08_intake_reviewer"
_INTAKE = text("""
    INSERT INTO dayu_o08_policy_source.publication_intakes_v1 (tenant_id,intake_id,approval,artifacts)
    VALUES (:tenant_id,:intake_id,CAST(:approval AS jsonb),CAST(:artifacts AS jsonb))
""")
_INTAKE_IDENTITY = text("""
    SELECT intake_sha256 FROM dayu_o08_policy_source.publication_intakes_v1
    WHERE (tenant_id,intake_id)=(:tenant_id,:intake_id)
""")
_PUBLICATION_COUNT = text("""
    SELECT count(*) FROM dayu_o08_policy_source.publication_receipts_v1
    WHERE (tenant_id,intake_id)=(:tenant_id,:intake_id)
""")
_PUBLISH = text("""
    SELECT q.* FROM dayu_platform.publish_staged_o08_policy_artifacts_v1(
        :tenant_id,:intake_id,CAST(:intake_sha256 AS character(64))) q
""")
_ARTIFACTS = text("""
    SELECT a.* FROM dayu_platform.quant_artifacts a
    WHERE a.tenant_id=:tenant_id AND a.artifact_id IN (
        SELECT value::uuid FROM jsonb_array_elements_text(CAST(:artifact_ids AS jsonb)))
    ORDER BY a.artifact_id
""")
_DML = text("""
    SELECT n_tup_ins,n_tup_upd,n_tup_del FROM pg_stat_xact_user_tables
    WHERE relid='dayu_platform.quant_artifacts'::regclass
""")
_CLOCK = text("SELECT clock_timestamp()")
_DRIFT = text("""
    UPDATE dayu_platform.quant_artifacts SET inline_bytes=inline_bytes
    WHERE (tenant_id,artifact_id,artifact_version)=(:tenant_id,:artifact_id,:artifact_version)
""")


def _install(
    conn: Connection, *, genesis_verifier_sha: str = o08._ORIGINAL_ORIGIN_VERIFIER_SHA, system_auth_installed: bool = False,
) -> None:
    """参数为隔离事务及 Genesis 校验摘要。按序安装 Q09、O08、原 Q02 守卫和 O02 发布链，失败时抛异常。"""
    o08._install(conn, genesis_verifier_sha=genesis_verifier_sha, system_auth_installed=system_auth_installed)
    conn.exec_driver_sql(codec._pinned(_GUARD, _GUARD_PIN).decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER tr_q002_storage_v1")
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _observe(admin: Engine, plans: O08PolicyArtifacts, keys: Row) -> tuple[list[Row], int]:
    """从独立只读连接按实际工件集合读取物理行和发布回执。"""
    params = {**keys, "artifact_ids": codec._canonical([str(row["artifact_id"]) for row in plans.planned_rows]).decode()}
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, params)
        rows = [dict(row) for row in conn.execute(_ARTIFACTS, params).mappings()]
        receipts = conn.execute(_PUBLICATION_COUNT, params).scalar_one()
        assert type(receipts) is int
    return rows, receipts


def _execute_publication(conn: Connection, keys: Row, expected: tuple[int, int, int]) -> list[Row]:
    """运行一次原生发布或重放并核对本事务中 Q02 的实际写入数。"""
    v6._tenant(conn, keys)
    before = conn.execute(_DML).one()
    rows = [dict(row) for row in conn.execute(_PUBLISH, keys).mappings()]
    after = conn.execute(_DML).one()
    assert tuple(new - old for old, new in zip(before, after, strict=True)) == expected
    return rows


def _publish_with_unknown_commit(
    executor: Engine, admin: Engine, plans: O08PolicyArtifacts, keys: Row, monkeypatch: pytest.MonkeyPatch,
) -> list[Row]:
    """验证服务器真正提交后丢失响应，并从不同连接零写入重放。"""
    captured: list[Row] = []
    pid: int | None = None
    commit = executor.dialect.do_commit
    with executor.connect() as writer:
        backend = writer.connection.driver_connection

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """仅在目标物理连接已完成 COMMIT 时注入确认丢失。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                captured.extend(_execute_publication(writer, keys, (_COUNT, 2 * _COUNT, 0)))
                assert _observe(admin, plans, keys) == ([], 0)
                v6._assert_rejected(executor, _PUBLISH, keys, "40001", "STAGED_O02_O08_PUBLICATION_RETRY")
        writer.invalidate()
    assert len(captured) == _COUNT and type(pid) is int
    physical, receipt_count = _observe(admin, plans, keys)
    assert len(physical) == _COUNT and receipt_count == 1
    assert {row["artifact_id"]: row for row in physical} == {row["artifact_id"]: row for row in captured}
    with executor.begin() as retry:
        assert retry.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
        assert _execute_publication(retry, keys, (0, 0, 0)) == captured
    assert _observe(admin, plans, keys) == (physical, receipt_count)
    return captured


def test_native_o02_publishes_all_q02_before_independent_o08_seal(
    genesis8_pg: tuple[Engine, Row], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原生 Q02 发布六件工件，随后让原 Q09 入口消费相同物理来源。"""
    admin, initial = genesis8_pg
    assert initial["verified"] is True
    vectors = loads(archive._archived_sql(f"{full34._VECTORS}/vectors.json", full34._VECTOR_SHA))
    tenant = UUID(vectors["tenant_id"])
    policy_id = UUID(vectors["policy_snapshot_id"])
    version = vectors["policy_snapshot_version"]
    assert type(version) is int
    policy = b64decode(vectors["policy_bytes_base64"], validate=True)
    profile = dict(genesis._REGISTRATION)
    genesis_producer = profile.pop("producer_id")
    scope: Row = {**profile, "tenant": tenant, "genesis_producer_id": genesis_producer,
                  "policy_snapshot_id": policy_id, "policy_snapshot_version": version}
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        walker_params = {"names": list(o08._HASH_FUNCTIONS)}
        prior_walkers = set(conn.execute(full34._FUNCTION_CATALOG, walker_params))
        assert len(prior_walkers) == len(o08._HASH_FUNCTIONS)
        _install(conn)
        assert set(conn.execute(full34._FUNCTION_CATALOG, walker_params)) == prior_walkers
        origin_sha = conn.execute(o08._CAPTURE, scope).scalar_one()
        refs = conn.execute(o08._ORIGINS, scope).scalars().all()
        assert len(refs) == 8
        plans = plan_o08_policy_artifacts(
            conn, policy, refs, tenant_id=tenant, policy_snapshot_id=policy_id, policy_snapshot_version=version,
        )
        fault = plan_o08_policy_artifacts(
            conn, policy, refs, tenant_id=tenant, policy_snapshot_id=uuid4(), policy_snapshot_version=version,
            strategy_fault="root",
        )
    keys = {**scope, **o02_intake_parameters(plans, uuid4())}
    bad_keys = {**scope, **o02_intake_parameters(fault, uuid4())}
    assert _observe(admin, plans, keys) == _observe(admin, fault, bad_keys) == ([], 0)

    with system.staged_system_engine(admin) as executor, monkeypatch.context() as patch:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(executor, _PUBLISH, {**keys, "tenant_id": uuid4()},
                            "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        v6._assert_rejected(rr, _PUBLISH, keys, "25001", "STAGED_O02_O08_REQUIRES_READ_COMMITTED")
        v6._assert_rejected(executor, _PUBLISH, keys, "55000", "STAGED_O02_O08_INTAKE_UNAVAILABLE")
        patch.setattr(reviewers, "_ROLE", _INTAKE_REVIEWER)
        with reviewers._reviewer(admin) as reviewer:
            v6._assert_rejected(reviewer, _PUBLISH, keys, "42501", "permission denied for schema dayu_platform")
            with reviewer.begin() as conn:
                v6._tenant(conn, keys)
                assert conn.execute(_INTAKE, keys).rowcount == 1
                assert conn.execute(_INTAKE, bad_keys).rowcount == 1
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_INTAKE_IDENTITY, keys).scalar_one() == keys["intake_sha256"]
            assert conn.execute(_INTAKE_IDENTITY, bad_keys).scalar_one() == bad_keys["intake_sha256"]
        v6._assert_rejected(
            executor, _PUBLISH, {**keys, "intake_sha256": "0" * 64}, "23514", "STAGED_O02_O08_INTAKE_INVALID",
        )
        with pytest.raises(DBAPIError) as rejected, executor.begin() as invalid:
            v6._tenant(invalid, bad_keys)
            invalid.execute(_PUBLISH, bad_keys).all()
        assert isinstance(rejected.value.orig, CheckViolation)
        assert rejected.value.orig.diag.message_detail == "STRATEGY_WEIGHT_PLAN_ROOT_MISMATCH"
        assert _observe(admin, fault, bad_keys) == ([], 0)

        with executor.begin() as trial:
            trial.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_genesis_policy_components_final_v1 IMMEDIATE")
            with trial.begin_nested() as rollback:
                rows = _execute_publication(trial, keys, (_COUNT, 2 * _COUNT, 0))
                assert len(rows) == _COUNT and _observe(admin, plans, keys) == ([], 0)
                rollback.rollback()
        assert _observe(admin, plans, keys) == ([], 0)

        with admin.begin() as conn:
            began_at = conn.execute(_CLOCK).scalar_one()
        published = _publish_with_unknown_commit(executor, admin, plans, keys, monkeypatch)
        with admin.begin() as conn:
            ended_at = conn.execute(_CLOCK).scalar_one()
        assert isinstance(began_at, datetime) and isinstance(ended_at, datetime)
        assert len({row["sealed_at"] for row in published}) == 1
        for planned, row in zip(plans.planned_rows, published, strict=True):
            assert isinstance(sealed := row["sealed_at"], datetime) and began_at <= sealed <= ended_at
            assert row == {**planned, "sealed_at": sealed}
            assert (row["state"], row["row_version"]) == ("SEALED", 2)

        policy_scope = {**scope, **o08._artifact_locator(plans.aggregate)}
        assert o08._read_committed(admin, policy_scope) == (None, None, None)
        v6._assert_rejected(rr, o08._SEAL, policy_scope, "55000", "STAGED_O08_POLICY_SOURCE_APPROVAL_UNAVAILABLE")
        patch.setattr(reviewers, "_ROLE", o08._REVIEWER)
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as conn:
            v6._tenant(conn, policy_scope)
            assert conn.execute(o08._APPROVE, plans.approval).rowcount == 1
        sealed_policy = prior_ack._commit_replay(rr, o08._SEAL, policy_scope, monkeypatch)
    assert o08._read_committed(admin, policy_scope)[:2] == (sealed_policy, origin_sha)
    assert sealed_policy["policy_bytes"] == plans.policy_bytes
    assert sealed_policy["policy_snapshot_sha256"] == vectors["expected_policy_semantic_digest"]
    assert (sealed_policy["state"], sealed_policy["row_version"]) == ("SEALED", 1)
    v6._assert_rejected(admin, _DRIFT, policy_scope, "23514", "QUANT_STORAGE_PROFILE_VIOLATION")
