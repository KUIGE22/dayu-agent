"""验证 Q32 所有者从实际 O01 原字节导入并在 ACK 丢失后精确重放。"""

from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.contracts.agent_execution import (
    encode_run_provider_receipt_v1,
    parse_receipt_set_v1,
    parse_run_outcome_envelope_v1,
)
from dayu.investment.domain.agent_assessment import AssessmentDecisionV1
from dayu.investment.storage._provider_lifecycle_receipts import (
    ProviderLifecycleSourceError,
    import_success_provider_lifecycle_receipts,
)
from tests.integration.investment.test_b0_native_assessment_lineage import AssessmentChain, seed_assessment_chain
from tests.integration.investment.test_b0_provider_operation_c1_compat import _install_candidate, _install_legacy
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration

_AUTHORITY_SHA256 = sha256(b"synthetic.consumed.arc").hexdigest()
_CONFLICT = "PROVIDER_LIFECYCLE_SOURCE_CONFLICT"
_Scope = tuple[UUID, UUID, int, str]
_READ_PHYSICAL = text("""
    SELECT r.*,r.xmin::text AS physical_xmin,r.ctid::text AS physical_ctid
    FROM dayu_platform.model_provider_request_receipts r
    WHERE tenant_id=:tenant AND invocation_id=:invocation
    ORDER BY request_ordinal,lifecycle_ordinal
""")
_READ = text("""
    SELECT lifecycle_ordinal, host_lifecycle_state, raw_receipt_bytes, receipt_sha256, authority_fingerprint,
           host_manifest_root_sha256, provider_operation_identity_sha256, usage_classification
    FROM dayu_platform.model_provider_request_receipts
    WHERE tenant_id=:tenant AND invocation_id=:invocation ORDER BY lifecycle_ordinal
""")


def _identity(chain: AssessmentChain) -> _Scope:
    """从合成评估结果取得精确 Q29 主体和租户。"""
    tenant, invocation, version, intent = (chain.result[key] for key in (
        "tenant_id", "invocation_id", "invocation_version", "intent_sha256",
    ))
    assert isinstance(tenant, UUID) and isinstance(invocation, UUID)
    assert isinstance(version, int) and isinstance(intent, str)
    return tenant, invocation, version, intent


def _set_owner(conn: Connection, tenant: UUID) -> None:
    """在隔离后台切换至 NOLOGIN 所有者并设置同一租户。"""
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
    conn.execute(text("SELECT pg_catalog.set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})


def _retain_consumed_fixture(conn: Connection, tenant: UUID, invocation: UUID) -> None:
    """按真实物理形状补合成 ARC 已消费后像及 Q29 完整外键。"""
    assert conn.execute(text("""
        UPDATE dayu_platform.agent_run_correlations a
        SET send_authority_state='ISSUED', send_authority_id=:authority,
            send_authority_fence=a.original_invocation_attempt_fence, send_authority_issued_at=transaction_timestamp(),
            send_authority_expires_at=transaction_timestamp()+interval '5 minutes',
            send_authority_request_fingerprint=:request, send_authority_fingerprint=:fingerprint,
            sink_key_sha256=i.sink_key_sha256
        FROM dayu_platform.agent_research_invocations i
        WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation AND a.tenant_id=i.tenant_id AND a.id=i.correlation_id
          AND a.send_authority_state='UNISSUED'
    """), {"tenant": tenant, "invocation": invocation, "authority": uuid4(), "request": "a" * 64,
           "fingerprint": _AUTHORITY_SHA256}).rowcount == 1
    assert conn.execute(text("""
        UPDATE dayu_platform.agent_run_correlations a SET send_authority_state='CONSUMED'
        FROM dayu_platform.agent_research_invocations i
        WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation AND a.tenant_id=i.tenant_id AND a.id=i.correlation_id
          AND a.send_authority_state='ISSUED' AND a.send_authority_fingerprint=:fingerprint
    """), {"tenant": tenant, "invocation": invocation, "fingerprint": _AUTHORITY_SHA256}).rowcount == 1
    assert conn.execute(text("""
        UPDATE dayu_platform.agent_research_invocations i
        SET send_authority_id=a.send_authority_id, send_authority_fence=a.send_authority_fence,
            send_authority_issued_at=a.send_authority_issued_at, send_authority_expires_at=a.send_authority_expires_at,
            send_authority_request_fingerprint=a.send_authority_request_fingerprint,
            send_authority_fingerprint=a.send_authority_fingerprint, authority_sink_key_sha256=a.sink_key_sha256,
            start_dispatch_version=a.start_dispatch_version, state='SEND_AUTHORITY_CONSUMED', row_version=2
        FROM dayu_platform.agent_run_correlations a
        WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation AND a.tenant_id=i.tenant_id AND a.id=i.correlation_id
    """), {"tenant": tenant, "invocation": invocation}).rowcount == 1


def test_private_lifecycle_import_replays_committed_success_without_duplicate_rows(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """覆盖未签发、错误租户、真实 ACK 丢失、精确历史与已存字节漂移。"""
    admin, app = shadow_v6_pg
    chain = seed_assessment_chain(admin, app, AssessmentDecisionV1.SUPPORT)
    tenant, invocation, version, intent = _identity(chain)
    with admin.begin() as conn:
        _install_legacy(conn)
        _install_candidate(conn)
        conn.exec_driver_sql("GRANT INSERT ON dayu_platform.model_provider_request_receipts TO dayu_platform_function_owner")
    with admin.begin() as conn:
        _set_owner(conn, tenant)
        with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
            import_success_provider_lifecycle_receipts(conn, tenant, invocation, version, intent)
    with admin.begin() as conn:
        _retain_consumed_fixture(conn, tenant, invocation)
    with app.begin() as conn:
        with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
            import_success_provider_lifecycle_receipts(conn, tenant, invocation, version, intent)

    params = {"tenant": tenant, "invocation": invocation}
    with admin.connect() as writer, admin.connect() as observer:
        with writer.begin() as transaction:
            _set_owner(writer, tenant)
            rolled_back = import_success_provider_lifecycle_receipts(writer, tenant, invocation, version, intent)
            assert rolled_back.disposition == "INSERTED"
            # 回到测试管理员读取物理列，继续保留同一写者尚未提交的行。
            writer.exec_driver_sql("SET LOCAL ROLE NONE")
            assert len(writer.execute(_READ_PHYSICAL, params).all()) == rolled_back.lifecycle_count
            assert observer.execute(_READ_PHYSICAL, params).all() == []
            observer.rollback()
            transaction.rollback()
        assert observer.execute(_READ_PHYSICAL, params).all() == []
        observer.rollback()
        with writer.begin():
            _set_owner(writer, uuid4())
            with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
                import_success_provider_lifecycle_receipts(writer, tenant, invocation, version, intent)
            _set_owner(writer, tenant)
            imported = import_success_provider_lifecycle_receipts(writer, tenant, invocation, version, intent)
            assert imported.disposition == "INSERTED" and imported.lifecycle_count > 1
            assert observer.execute(_READ, {"tenant": tenant, "invocation": invocation}).all() == []
            observer.rollback()
            driver = writer.connection.driver_connection
            original_commit = admin.dialect.do_commit

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """原 PostgreSQL 提交成功后仅丢弃目标连接的 ACK。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError("synthetic Q32 import ACK loss")

            with monkeypatch.context() as patch:
                patch.setattr(admin.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match="synthetic Q32 import ACK loss"):
                    writer.commit()
            writer.invalidate()
        with observer.begin():
            raw = observer.execute(text("""
                SELECT envelope_bytes FROM dayu_platform.agent_run_outcome_commits
                WHERE tenant_id=:tenant AND sink_key_sha256=:sink
            """), {"tenant": tenant, "sink": imported.sink_key_sha256}).scalar_one()
            envelope = parse_run_outcome_envelope_v1(raw)
            history = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
            physical_before = observer.execute(_READ_PHYSICAL, params).all()
            assert len(physical_before) == imported.lifecycle_count
            _set_owner(observer, tenant)
            replay = import_success_provider_lifecycle_receipts(observer, tenant, invocation, version, intent)
            observer.exec_driver_sql("SET LOCAL ROLE NONE")
            assert observer.execute(_READ_PHYSICAL, params).all() == physical_before
            assert replay.disposition == "REPLAYED" and replay.lifecycle_count == imported.lifecycle_count
            assert replay.envelope_sha256 == imported.envelope_sha256 == envelope.envelope_sha256
            classifications = ("NO_USAGE_YET", "NO_USAGE_YET", "NO_USAGE_YET", "USAGE_CANDIDATE", "TERMINAL_USAGE")
            _set_owner(observer, tenant)
            assert observer.execute(_READ, {"tenant": tenant, "invocation": invocation}).all() == [
                (entry.lifecycle_ordinal, entry.receipt.lifecycle_state.value,
                 encode_run_provider_receipt_v1(entry.receipt), entry.receipt_sha256, _AUTHORITY_SHA256,
                 envelope.lifecycle_receipt_set_sha256, entry.provider_operation_identity_sha256, classification)
                for entry, classification in zip(history.entries, classifications, strict=True)
            ]

    with admin.begin() as conn:
        assert conn.execute(text("""
            UPDATE dayu_platform.model_provider_request_receipts SET raw_receipt_bytes='\\x01'
            WHERE tenant_id=:tenant AND invocation_id=:invocation AND lifecycle_ordinal=0
        """), {"tenant": tenant, "invocation": invocation}).rowcount == 1
        _set_owner(conn, tenant)
        with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
            import_success_provider_lifecycle_receipts(conn, tenant, invocation, version, intent)
