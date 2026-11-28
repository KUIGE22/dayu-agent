"""在独占 PostgreSQL 中验证 P-REAL 草案的安装和登记。"""

from collections.abc import Iterator
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg import Error as PgError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.contracts.agent_execution import (
    encode_run_provider_receipt_v1,
    parse_receipt_set_v1,
    parse_run_provider_receipt_v1,
)
from dayu.investment.storage import _o20_recovery_reader as recovery_reader
from dayu.investment.storage._o20_recovery_reader import O20RecoveryEvidenceV1, O20RecoveryProfileV1
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingError,
    ConsumedSendIntentHostCaptureV1,
)
from dayu.investment.storage._provider_lifecycle_receipts import (
    ProviderLifecycleSourceError,
    import_verified_o20_provider_lifecycle_receipts_v1,
    verify_locked_q32_consumption_source_v1,
)
from dayu.services.internal.o20_f_ipc_codec import BusinessParentV1
from dayu.services.internal.o20_recovery_comparison import read_verified_o20_recovery_v1, recover_o20_v1
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_staged_assessment_rejection as assessment
from tests.integration.investment import test_b0_staged_o20_issue_send_authority as issuer
from tests.integration.investment import test_b0_staged_o20_b1_recovery_registration as registration
from tests.integration.investment.o28_research_parent import commit_generic_fixture
from tests.integration.investment.test_b0_provider_lifecycle_receipt_import import _install_import
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from dayu.investment.storage import o20_profile_schema as recovery_install

pytestmark = pytest.mark.integration
_BUNDLE = Path(__file__).resolve().parents[3] / "docs/reviews/g3-profile-mutual-recognition-20261123/preal-install"
_ORDER = (
    "preal-o20-recovery-registration.sql",
    "preal-o20-recovery-event-evidence.sql",
    "preal-o20-consumed-send-intent-binding.sql",
    "preal-o20-q32-binding-reader.sql",
    "preal-o20-consume-locks.sql",
    "preal-o20-consume-dispatch-codec.sql",
    "preal-o20-consume-send-authority.sql",
    "preal-o20-host-projection-consume-guard.sql",
    "preal-o30-consumed-research-result.sql",
)
_REGISTER = text("""
    INSERT INTO o20_f_runtime.install_ledger
    SELECT :installation,:ledger,:tenant,s.system_identifier,d.oid,d.datname,
           i.oid,i.rolname,l.oid,l.rolname,r.oid,r.rolname,:workspace,:slot,'DAYU_PRODUCTION_V1',clock_timestamp()
    FROM pg_control_system() s
    JOIN pg_database d ON d.datname=current_database()
    JOIN pg_roles i ON i.rolname=session_user
    JOIN pg_roles l ON l.rolname='o20_host_relay'
    JOIN pg_roles r ON r.rolname='o20_job_recovery'
    RETURNING tenant_id
""")
_LOCK = text("SELECT l.tenant_id FROM o20_f_runtime.install_ledger l WHERE tenant_id=:tenant FOR SHARE OF l")

_ADMIT = text("""
    INSERT INTO o20_f_runtime.admissions
    VALUES (:tenant_id,:ledger_id,:admission_id,:generation,:previous_id,:bootstrap_sha,:broker_build_sha,:activation_M,
            :db_observation,:catalog_sha,:fence_device,:fence_inode,:schema_version,:bitmap,:floor_ordinal,:floor_head,
            :defining_ordinal,:defining_receipt,clock_timestamp())
""")
_SCOPE = text("""
    INSERT INTO o20_f_runtime.recovery_scopes
    SELECT :tenant,:ledger_id,oid,:job,:invocation,:version,:intent,:admission_id,clock_timestamp()
    FROM pg_roles WHERE rolname='o20_job_recovery'
""")
_END = text("""
    INSERT INTO o20_f_runtime.admission_ends
    VALUES (:tenant_id,:ledger_id,:admission_id,'STOPPED',clock_timestamp())
""")
_REVOKE = text("""
    INSERT INTO o20_f_runtime.recovery_revocations
    SELECT tenant_id,ledger_id,reader_oid,job_run_id,invocation_id,invocation_version,intent_sha,clock_timestamp()
    FROM o20_f_runtime.recovery_scopes WHERE tenant_id=:tenant
""")
_READ_LOCK = text("""
    SELECT * FROM o20_f_runtime.lock_recovery_registration_v1(:tenant,:job,:invocation,:version,:intent)
""")
_ISSUER_SIGNATURE = (
    "dayu_platform.issue_bound_agent_send_authority_v1("
    "uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text)"
)
_RECONCILE_SIGNATURE = "dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid)"
_NO_SEND_GUARD_SIGNATURE = "dayu_platform._assert_staged_o20_no_send_guards_v1()"
_FRAME_SIGNATURE = "dayu_platform.canonical_frame_v1(bytea)"
_FUNCTION_DEFINITION = text("SELECT pg_catalog.pg_get_functiondef(CAST(:signature AS regprocedure))")
_INSTALL_FOOTPRINT = text("""
    SELECT to_regnamespace('o20_f_runtime'),to_regrole('o20_job_recovery'),to_regrole('o20_host_relay')
""")
_SNAPSHOT = text("""
    SELECT * FROM o20_f_runtime.snapshot_recovery_registration_v1(:tenant,:job,:invocation,:version,:intent)
""")
_EVENTS = text("""
    SELECT * FROM o20_f_runtime.snapshot_recovery_events_v1(:tenant,:job,:invocation,:version,:intent,:budget)
""")
_RECEIPTS = text("""
    SELECT lifecycle_ordinal,raw_receipt_bytes,receipt_sha256
    FROM dayu_platform.model_provider_request_receipts
    WHERE (tenant_id,invocation_id,invocation_version,intent_sha256)
        =(:tenant,:invocation,:version,encode(:intent,'hex'))
    ORDER BY lifecycle_ordinal
""")
_MUTATION_KEYS = {
    "install_ledger": "registered_at",
    "admissions": "registered_at",
    "admission_ends": "ended_at",
    "recovery_scopes": "granted_at",
    "recovery_revocations": "revoked_at",
}


@pytest.fixture()
def host_projection_case(
    shadow_v6_candidate_pg: tuple[Engine, Engine], tmp_path: Path,
) -> Iterator[registration._ProjectionCase]:
    """参数为隔离 PG 引擎与目录；产出装好 P-REAL 守卫且尚无投影的场景；安装或来源失败透传异常。"""
    admin, app = shadow_v6_candidate_pg
    issuer._install_predecessors(admin)
    original = issuer._seed_case(admin, app, seed_research_source=registration._seed_assessment_source)
    issuer._install_issuer(admin)
    observed = registration._issue_case(admin, app, original)
    database = admin.url.database
    assert isinstance(database, str) and database
    with admin.begin() as conn:
        identity = registration._identity(conn)
        assessment.install_assessment_rejection(conn)
        recovery_install.install_preal_o20_recovery_draft(
            conn, expected_database=database, expected_system_identifier=identity.system,
            expected_database_oid=identity.database,
        )
        admission = _register(conn, uuid4(), observed)
    with registration._projection_case(
        admin, app, observed.key, admission, tmp_path / "host-projection", preal=True,
    ) as case:
        yield case


@pytest.mark.parametrize(("field", "value"), registration._HOST_DRIFTS)
def test_preal_host_projection_rejects_each_host_field_before_first_update(
    host_projection_case: registration._ProjectionCase, field: str, value: registration._Value,
) -> None:
    """参数为 P-REAL 场景与逐字段漂移；无返回值，验证 12 项写前守卫及四表零变化；失配抛断言。"""
    assert host_projection_case.params[field] != value
    registration._assert_projection_guard(host_projection_case, {field: value})


@pytest.mark.parametrize("locator", ["missing", "tenant", "job", "invocation", "version", "intent", "guc", "empty-guc", "invalid-guc"])
def test_preal_host_projection_rejects_missing_and_wrong_locator(
    host_projection_case: registration._ProjectionCase, locator: str,
) -> None:
    """参数为 P-REAL 场景与定位错误；无返回值，验证缺失和定位错误统一拒绝且无写入；失配抛断言。"""
    registration._assert_projection_locator(host_projection_case, locator)


def test_preal_host_projection_relay_exact_replay_and_conflicts(
    host_projection_case: registration._ProjectionCase,
) -> None:
    """参数为隔离 P-REAL 场景；无返回值，验证 relay 换连重放和漂移冲突；失配抛断言。"""
    registration._assert_relay_replay(host_projection_case)


def test_preal_host_projection_relay_login_tenant_and_profile(
    host_projection_case: registration._ProjectionCase,
) -> None:
    """参数为隔离 P-REAL 场景；无返回值，验证直接登录与租户/profile 准入；失配抛断言。"""
    registration._assert_relay_identity(host_projection_case)


def test_preal_host_projection_acl_rls_and_always_triggers(
    host_projection_case: registration._ProjectionCase,
) -> None:
    """参数为隔离 P-REAL 场景；无返回值，验证精确 ACL、RLS 与 ALWAYS 不可变；失配抛断言。"""
    registration._assert_projection_acl(host_projection_case)


def test_preal_host_projection_consumes_and_reader_accepts_uppercase_guc(
    host_projection_case: registration._ProjectionCase,
) -> None:
    """参数为隔离 P-REAL 场景；无返回值，验证合法四写与大写租户读取；失配抛断言。"""
    registration._assert_projection_success(host_projection_case)


def _register(
    conn: Connection, installation: UUID, observation: registration._Observation,
) -> registration._Admission:
    """为已签发的合成调用登记账本和授权。参数为安装事务、安装键及冷读值，失败时抛数据库异常。"""
    key = observation.key
    admitted = registration._Admission(installation, uuid4(), key.tenant, uuid4(), 1, None, 3, bytes(32))
    args = admitted.bindings()
    assert conn.execute(_REGISTER, {
        "installation": installation, "ledger": admitted.ledger, "tenant": key.tenant,
        "workspace": args["workspace_scope"], "slot": args["database_slot"],
    }).scalar_one() == key.tenant
    assert conn.execute(_ADMIT, args).rowcount == 1
    assert conn.execute(_SCOPE, {**args, **key.bind()}).rowcount == 1
    return admitted


def _assert_immutable(conn: Connection) -> None:
    """在管理事务实测五个有记录的登记表拒绝修改、删除和清空，失配时抛断言。"""
    triggers = conn.exec_driver_sql("""
        SELECT c.relname
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        WHERE c.relnamespace='o20_f_runtime'::regnamespace
          AND t.tgname='deny_truncate' AND t.tgenabled='A' AND (t.tgtype & 32) = 32
    """).scalars().all()
    assert set(triggers) == set(_MUTATION_KEYS)
    for table, column in _MUTATION_KEYS.items():
        assert conn.exec_driver_sql(f"SELECT count(*) FROM o20_f_runtime.{table}").scalar_one() > 0
        commands = (
            f"UPDATE o20_f_runtime.{table} SET {column}={column}",
            f"DELETE FROM o20_f_runtime.{table}",
            f"TRUNCATE o20_f_runtime.{table} CASCADE",
        )
        for command in commands:
            with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                conn.exec_driver_sql(command)
            assert registration._diagnosis(denied.value) == ("55000", "PREAL_IMMUTABLE")


def _read_bundle() -> list[str]:
    """返回按依赖顺序排列的草案 SQL，文件集合或摘要不符时抛断言。"""
    entries = json.loads((_BUNDLE / "manifest.json").read_bytes())["files"]
    sources: dict[str, str] = {}
    for entry in entries:
        wire = (_BUNDLE / entry["output"]).read_bytes()
        assert sha256(wire).hexdigest() == entry["output_sha256"]
        sources[entry["output"]] = wire.decode()
    assert set(sources) == set(_ORDER)
    return [sources[name] for name in _ORDER]


def _consume_and_recover(
    admin: Engine, app: Engine, reader: Engine,
    issued: registration._Observation, admitted: registration._Admission, root: Path,
) -> tuple[O20RecoveryEvidenceV1, ConsumedSendIntentHostCaptureV1]:
    """消费合成调用并验证提交 ACK 丢失后的独立恢复。"""
    key = issued.key
    original_parent = BusinessParentV1(key.tenant, key.job, key.invocation, key.version, key.intent)
    with registration._reader_tx(reader, False) as conn:
        issuer.b1._set_tenant(conn, key.tenant)
        before = conn.execute(_EVENTS, {**key.bind(), "budget": 100_000}).one()
        assert (before.event_ordinal, before.event_kind) == (1, "SEND_AUTHORITY_ISSUED")
        assert read_verified_o20_recovery_v1(
            conn, -1, original_parent, profile=O20RecoveryProfileV1.PREAL, max_event_bytes=100_000,
        ) is None

    with registration._consume_fixture_writer(admin, True) as conn:
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        issuer.b1._set_tenant(conn, key.tenant)
        dispatch, parent, source_host, stored = registration._write_synthetic_consumption(
            conn, key, admitted, root, preal_draft=True,
        )
        assert parent == original_parent
        writer_pid = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()

    budget = len(dispatch.event_bytes)
    args = {**key.bind(), "budget": budget}
    with registration._reader_tx(reader, False) as conn:
        issuer.b1._set_tenant(conn, key.tenant)
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
        assert conn.execute(_EVENTS, args).all() == [before, dispatch]
        snapshot = conn.execute(_SNAPSHOT, key.bind()).one()
        assert (snapshot.observed_q29_state, snapshot.observed_q29_row_version) == (
            "SEND_AUTHORITY_CONSUMED", issued.version + 1,
        )
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            read_verified_o20_recovery_v1(
                conn, -1, parent, profile=O20RecoveryProfileV1.PREAL, max_event_bytes=budget - 1,
            )
        assert registration._diagnosis(denied.value) == ("22023", "O20_RECOVERY_EVENT_BUDGET_EXCEEDED")

    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        recovered = recover_o20_v1(reader, root_fd, parent, profile=O20RecoveryProfileV1.PREAL, max_event_bytes=budget)
    finally:
        os.close(root_fd)
    assert recovered is not None
    evidence, host = recovered
    assert evidence.issued_event_bytes == before.event_bytes
    assert evidence.dispatch_event_bytes == dispatch.event_bytes
    assert evidence.binding.q30.event_sha256 == dispatch.event_sha256
    assert evidence.dispatch_occurred_at == dispatch.occurred_at
    assert evidence.f_transport_sha256 == stored.f_transport_sha256.hex()
    assert evidence.origin_sha256 == stored.origin_sha256.hex()
    assert host.send_intent_receipt_bytes == source_host.send_intent_receipt_bytes

    with pytest.raises(DBAPIError) as wrong_profile:
        recover_o20_v1(reader, -1, parent, profile=O20RecoveryProfileV1.B1, max_event_bytes=budget)
    assert isinstance(wrong_profile.value.orig, PgError) and wrong_profile.value.orig.sqlstate == "3F000"
    with pytest.raises(DBAPIError) as wrong_role:
        recover_o20_v1(app, -1, parent, profile=O20RecoveryProfileV1.PREAL, max_event_bytes=budget)
    assert isinstance(wrong_role.value.orig, PgError) and wrong_role.value.orig.sqlstate == "42501"

    return recovered


def _assert_recovered_consumption(
    admin: Engine, app: Engine, reader: Engine, case: issuer._IssueCase,
    issued: registration._Observation, admitted: registration._Admission, root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """消费一次已发行授权并断言恢复证据与原 Host 投影一致。

    Args:
        admin: admin 引擎，用于安装与独立核对。
        app: app 引擎，用于执行受限消费调用。
        reader: 恢复库引擎，用于只读恢复。
        case: 发行用例提供的原键与夹具。
        issued: 已发行的发送授权观测。
        admitted: 已准入的消费观测。
        root: 本次 F 目录。
        monkeypatch: 用于替换提交与连接行为的补丁。
    Raises:
        AssertionError: 恢复证据或 Host 投影与预期不符。
    """
    key = issued.key
    evidence, host = _consume_and_recover(admin, app, reader, issued, admitted, root)
    budget = len(evidence.dispatch_event_bytes)
    parent = BusinessParentV1(key.tenant, key.job, key.invocation, key.version, key.intent)
    # 只在测试读回投影中模拟一个微秒的证据漂移，保留原 SQL 授权与持久行。
    shifted_clock = text("""
        SELECT (EXTRACT(EPOCH FROM occurred_at) * 1000000)::bigint + 1
        FROM o20_f_runtime.snapshot_recovery_events_v1(:tenant, :job, :invocation, :version, :intent, :budget)
        WHERE event_ordinal = 1
    """)
    with monkeypatch.context() as patch, registration._reader_tx(reader, False) as conn:
        patch.setitem(recovery_reader._ISSUED_CLOCK, O20RecoveryProfileV1.PREAL, shifted_clock)
        issuer.b1._set_tenant(conn, key.tenant)
        with pytest.raises(ConsumedSendIntentBindingError, match="恢复原发行时间与持久行失配"):
            read_verified_o20_recovery_v1(
                conn, -1, parent, profile=O20RecoveryProfileV1.PREAL, max_event_bytes=budget,
            )
    with admin.begin() as conn:
        issuer.b1._set_tenant(conn, key.tenant)
        context, _ = research._read_assessment_context(conn, case.unit)
    payload = research._fixture_raw(context, research.AssessmentDecisionV1.REJECT)
    envelope, usage = research._typed_outcome(
        case.arc, case.invocation, payload,
        first_send=(parse_run_provider_receipt_v1(host.send_intent_receipt_bytes), host.provider_request_fingerprint),
    )
    outcome = commit_generic_fixture(app, case.arc, envelope=envelope)
    with issuer._probe_login(admin, ("dayu_platform_system_executor",)) as system:
        with system.begin() as conn:
            issuer.b1._set_tenant(conn, key.tenant)
            result = conn.execute(assessment._COMMITTED_RESULT, case.invocation).one()
        with system.begin() as conn:
            issuer.b1._set_tenant(conn, key.tenant)
            assert conn.execute(assessment._COMMITTED_RESULT, case.invocation).one() == result
    assert result.invocation_id == key.invocation
    assert (result.generic_envelope_sha256, result.usage_observation_sha256, result.result_bytes) == (
        outcome["envelope_sha256"], usage, envelope.result_canonical_bytes,
    )

    with admin.begin() as conn:
        _install_import(conn)
        assert conn.execute(_RECEIPTS, key.bind()).all() == []
        assert conn.exec_driver_sql("""
            SELECT
                has_any_column_privilege(
                    'dayu_platform_app','dayu_platform.agent_research_invocations','UPDATE'),
                has_any_column_privilege(
                    'dayu_platform_app','dayu_platform.model_provider_request_receipts','INSERT'),
                has_function_privilege(
                    'dayu_platform_app',
                    'dayu_platform.provider_send_authority_encoder_v1(text,integer,uuid,text,uuid,bigint,bigint,bigint,text,text,bigint)',
                    'EXECUTE'),
                has_function_privilege(
                    'dayu_platform_audit','dayu_platform.lock_q32_native_issuer_v1(uuid,uuid,bigint,text)','EXECUTE')
        """).one() == (False, False, False, False)

    mismatched_slot = replace(
        evidence.original_slot,
        original_invocation_attempt_fence=evidence.original_slot.original_invocation_attempt_fence + 1,
    )
    with app.begin() as conn:
        issuer.b1._set_tenant(conn, key.tenant)
        with pytest.raises(ProviderLifecycleSourceError, match="^PROVIDER_LIFECYCLE_SOURCE_CONFLICT$"):
            verify_locked_q32_consumption_source_v1(
                conn, replace(evidence, original_slot=mismatched_slot), host, max_q30_bytes=budget,
            )

    receipts = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
    expected = [
        (entry.lifecycle_ordinal, encode_run_provider_receipt_v1(entry.receipt), entry.receipt_sha256)
        for entry in receipts.entries
    ]
    with app.begin() as conn:
        issuer.b1._set_tenant(conn, uuid4())
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(text("""
                SELECT * FROM dayu_platform.lock_q32_native_issuer_v1(
                    :tenant, :invocation, :version, encode(:intent, 'hex'))
            """), key.bind()).all()
        assert registration._diagnosis(denied.value) == ("42501", "Q32_TENANT_MISMATCH")
        with pytest.raises(ProviderLifecycleSourceError, match="^PROVIDER_LIFECYCLE_SOURCE_CONFLICT$"):
            import_verified_o20_provider_lifecycle_receipts_v1(conn, evidence, host, max_q30_bytes=budget)

    with registration._consume_fixture_writer(app, True) as conn:
        writer_pid = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        issuer.b1._set_tenant(conn, key.tenant)
        inserted = import_verified_o20_provider_lifecycle_receipts_v1(conn, evidence, host, max_q30_bytes=budget)
        assert (inserted.disposition, inserted.envelope_sha256, inserted.lifecycle_count) == (
            "INSERTED", envelope.envelope_sha256, 5,
        )

    app.dispose()
    with app.begin() as conn:
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
        issuer.b1._set_tenant(conn, key.tenant)
        replayed = import_verified_o20_provider_lifecycle_receipts_v1(conn, evidence, host, max_q30_bytes=budget)
        assert (replayed.disposition, replayed.sink_key_sha256, replayed.envelope_sha256, replayed.lifecycle_count) == (
            "REPLAYED", inserted.sink_key_sha256, envelope.envelope_sha256, 5,
        )
    with admin.begin() as conn:
        assert conn.execute(_RECEIPTS, key.bind()).all() == expected


def test_preal_draft_install_and_tenant_ledger_lock(
    shadow_v6_candidate_pg: tuple[Engine, Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以真实应用与恢复登录验证草案。参数为隔离引擎，任何不符均抛断言或数据库异常。"""
    admin, app = shadow_v6_candidate_pg
    scripts = _read_bundle()
    database = admin.url.database
    assert isinstance(database, str) and database
    with admin.begin() as conn:
        identity = registration._identity(conn)
    install = partial(
        recovery_install.install_preal_o20_recovery_draft,
        expected_database=database, expected_system_identifier=identity.system,
        expected_database_oid=identity.database,
    )
    for system_id, database_oid in (
        (identity.system + 1, identity.database),
        (identity.system, identity.database + 1),
    ):
        with admin.begin() as conn:
            with pytest.raises(recovery_install.ShadowO20RecoveryInstallError, match="target instance identity mismatch"):
                install(conn, expected_system_identifier=system_id, expected_database_oid=database_oid)
            assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)

    with monkeypatch.context() as patch, admin.begin() as conn:
        corrupted = tmp_path / _ORDER[0]
        corrupted.write_bytes(b"-- synthetic invalid asset")
        patch.setattr(recovery_install, "_PREAL_ASSETS", tmp_path)
        with pytest.raises(recovery_install.ShadowO20RecoveryInstallError, match="SQL digest mismatch"):
            install(conn)
        assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)
    with admin.begin() as conn:
        with pytest.raises(recovery_install.ShadowO20RecoveryInstallError, match="target database mismatch"):
            install(conn, expected_database=f"{database}-mismatch")
        assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)
    with pytest.raises(DBAPIError) as denied, admin.begin() as conn:
        install(conn)
    assert registration._diagnosis(denied.value) == ("55000", "PREAL_INSTALL_PREDECESSOR_INVALID")

    issuer._install_predecessors(admin)
    cases = (
        issuer._seed_case(admin, app, seed_research_source=registration._seed_assessment_source),
        issuer._seed_case(admin, app),
    )
    issuer._install_issuer(admin)
    observed = tuple(registration._issue_case(admin, app, case) for case in cases)
    with admin.begin() as conn:
        with pytest.raises(DBAPIError) as denied:
            install(conn)
        assert registration._diagnosis(denied.value) == ("55000", "STAGED_O30_CONSUMED_PREDECESSOR_INVALID")
        registration._assert_failed_consumption_install_absent(conn, preal=True)
        assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)
        assert conn.exec_driver_sql("""
            SELECT pg_catalog.to_regclass('dayu_platform.staged_o20_consumed_send_intent_bindings_v1')
        """).scalar_one() is None
    with admin.begin() as conn:
        assessment.install_assessment_rejection(conn)
    with monkeypatch.context() as patch, admin.begin() as conn:
        def refuse_lock(
            check_conn: Connection, _witness: MigrationLockWitness, *, allow_savepoint: bool,
        ) -> None:
            """模拟迁移锁回执漂移，使安装在后段失败。

            Args:
                check_conn: 当前安装连接。
                _witness: 本次获取锁时记录的回执，本替身不读取其内容。
                allow_savepoint: 调用方是否允许保存点安装。
            Raises:
                ShadowO20RecoveryInstallError: 始终抛出以模拟锁回执漂移。
            """
            assert allow_savepoint and check_conn.in_nested_transaction()
            raise recovery_install.ShadowO20RecoveryInstallError("synthetic lock witness drift")

        patch.setattr(recovery_install, "assert_migration_lock", refuse_lock)
        with pytest.raises(recovery_install.ShadowO20RecoveryInstallError, match="lock witness drift"):
            install(conn)
        assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)
    with admin.begin() as conn:
        assert recovery_install.ensure_preal_o20_profile_schema(
            conn, expected_database=database, expected_system_identifier=identity.system,
            expected_database_oid=identity.database,
        ) == tuple(
            (name, sha256(sql.encode("utf-8")).hexdigest()) for name, sql in zip(_ORDER, scripts, strict=True)
        )
        assert conn.exec_driver_sql("""
            SELECT NOT has_table_privilege('dayu_platform_app',
                           'dayu_platform.staged_o20_consumed_send_intent_bindings_v1','SELECT'),
                   NOT has_any_column_privilege('dayu_platform_app',
                           'dayu_platform.staged_o20_consumed_send_intent_bindings_v1','SELECT'),
                   has_function_privilege('dayu_platform_app',
                           'dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)','EXECUTE')
        """).one() == (True, True, True)

    with pytest.raises(DBAPIError) as repeated, admin.begin() as conn:
        install(conn)
    assert registration._diagnosis(repeated.value) == ("55000", "PREAL_INSTALL_PREDECESSOR_INVALID")

    for _ in range(2):
        with admin.begin() as conn:
            assert recovery_install.ensure_preal_o20_profile_schema(
                conn, expected_database=database, expected_system_identifier=identity.system,
                expected_database_oid=identity.database,
            ) == recovery_install._PREAL_PINS
    installation = uuid4()
    tenants = tuple(item.key.tenant for item in observed)
    assert tenants[0] != tenants[1]
    with admin.begin() as conn:
        admissions = tuple(_register(conn, installation, item) for item in observed)

    with admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert conn.exec_driver_sql("""
            SELECT has_table_privilege(current_user,'o20_f_runtime.install_ledger','UPDATE'),
                   has_column_privilege(current_user,'o20_f_runtime.install_ledger','tenant_id','UPDATE')
        """).one() == (False, True)
        for tenant in tenants:
            issuer.b1._set_tenant(conn, tenant)
            assert conn.execute(_LOCK, {"tenant": tenant}).scalar_one() == tenant

    reader = registration._login(admin, "o20_job_recovery", tenants[0])
    try:
        for item, other, admitted in zip(observed, reversed(observed), admissions, strict=True):
            key = item.key
            expected = (
                installation, admitted.ledger, admitted.admission, 1, False,
                key.tenant, key.job, key.invocation, key.version, key.intent, item.state, item.version,
            )
            with registration._reader_tx(reader, True) as conn:
                issuer.b1._set_tenant(conn, key.tenant)
                assert tuple(conn.execute(_READ_LOCK, key.bind()).one()) == expected
                with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                    conn.execute(_READ_LOCK, other.key.bind()).one()
                assert registration._diagnosis(denied.value) == ("42501", "PREAL_SCOPE_DENIED")
            with registration._reader_tx(reader, False) as conn:
                issuer.b1._set_tenant(conn, key.tenant)
                assert tuple(conn.execute(_SNAPSHOT, key.bind()).one()) == expected
                with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                    conn.execute(_SNAPSHOT, other.key.bind()).one()
                assert registration._diagnosis(denied.value) == ("42501", "PREAL_SCOPE_DENIED")

        _assert_recovered_consumption(
            admin, app, reader, cases[0], observed[0], admissions[0], tmp_path / "independent-f",
            monkeypatch,
        )
        with admin.begin() as conn:
            assert conn.execute(_END, admissions[0].bindings()).rowcount == 1
            assert conn.execute(_REVOKE, {"tenant": tenants[0]}).rowcount == 1
            _assert_immutable(conn)
        with pytest.raises(DBAPIError) as denied, registration._reader_tx(reader, True) as conn:
            issuer.b1._set_tenant(conn, tenants[0])
            conn.execute(_READ_LOCK, observed[0].key.bind()).one()
        assert registration._diagnosis(denied.value) == ("42501", "PREAL_SCOPE_DENIED")
        with registration._reader_tx(reader, False) as conn:
            issuer.b1._set_tenant(conn, tenants[1])
            other_key = observed[1].key
            assert conn.execute(_SNAPSHOT, other_key.bind()).one().ledger_id == admissions[1].ledger
            other_parent = BusinessParentV1(
                other_key.tenant, other_key.job, other_key.invocation, other_key.version, other_key.intent,
            )
            assert read_verified_o20_recovery_v1(
                conn, -1, other_parent, profile=O20RecoveryProfileV1.PREAL, max_event_bytes=100_000,
            ) is None
        wrong_root = tmp_path / "wrong-registration"
        with registration._consume_fixture_writer(admin, False) as conn:
            conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            issuer.b1._set_tenant(conn, other_key.tenant)
            wrong_dispatch, _, _, _ = registration._write_synthetic_consumption(
                conn, other_key, replace(admissions[1], admission=uuid4()), wrong_root, preal_draft=True,
            )
        fd = os.open(wrong_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            with registration._reader_tx(reader, False) as conn:
                issuer.b1._set_tenant(conn, other_key.tenant)
                with pytest.raises(ConsumedSendIntentBindingError, match="恢复 F 与授权登记失配"):
                    read_verified_o20_recovery_v1(
                        conn, fd, other_parent, profile=O20RecoveryProfileV1.PREAL,
                        max_event_bytes=len(wrong_dispatch.event_bytes),
                    )
        finally:
            os.close(fd)
    finally:
        reader.dispose()

    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        conn.execute(_LOCK, {"tenant": tenants[0]})
    assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "42501"


@pytest.mark.parametrize("install_order", ["o20-q32", "q32-o20"])
def test_preal_q32_binding_reader_acl_is_install_order_independent(
    shadow_v6_candidate_pg: tuple[Engine, Engine], install_order: str,
) -> None:
    """验证 P-REAL 的 Q32/O20 两种安装顺序收敛到同一最小 ACL。

    Args:
        shadow_v6_candidate_pg: 临时 PostgreSQL 的管理与应用引擎。
        install_order: O20→Q32 或 Q32→O20 的安装顺序。
    Returns:
        无。
    Raises:
        AssertionError: 任一顺序未形成函数唯一入口或出现 app 绑定表权限。
    """
    admin, app = shadow_v6_candidate_pg
    database = admin.url.database
    assert isinstance(database, str) and database
    with admin.begin() as conn:
        identity = registration._identity(conn)
    install = partial(
        recovery_install.install_preal_o20_recovery_draft,
        expected_database=database,
        expected_system_identifier=identity.system,
        expected_database_oid=identity.database,
    )
    issuer._install_predecessors(admin)
    case = issuer._seed_case(admin, app)
    issuer._install_issuer(admin)
    registration._issue_case(admin, app, case)
    with admin.begin() as conn:
        assessment.install_assessment_rejection(conn)
        if install_order == "q32-o20":
            _install_import(conn)
            install(conn)
        else:
            install(conn)
            _install_import(conn)
        registration._assert_projection_install_order_acl(conn, preal=True)
        assert conn.exec_driver_sql("""
            SELECT NOT has_table_privilege('dayu_platform_app',
                           'dayu_platform.staged_o20_consumed_send_intent_bindings_v1','SELECT'),
                   NOT has_any_column_privilege('dayu_platform_app',
                           'dayu_platform.staged_o20_consumed_send_intent_bindings_v1','SELECT'),
                   has_function_privilege('dayu_platform_app',
                           'dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)','EXECUTE'),
                   NOT EXISTS (
                       SELECT FROM pg_policies
                       WHERE schemaname='dayu_platform'
                         AND tablename='staged_o20_consumed_send_intent_bindings_v1'
                         AND 'dayu_platform_app'=ANY(roles)
                   )
        """).one() == (True, True, True, True)


def test_preal_draft_refuses_invalid_install_catalog(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """参数为隔离引擎。验证不合格的会话或目录被拒且安装完整回滚，失配时抛断言。"""
    admin, _ = shadow_v6_candidate_pg
    registration_sql = _read_bundle()[0]
    issuer._install_predecessors(admin)
    issuer._install_issuer(admin)
    with admin.begin() as conn:
        quoted_database = conn.exec_driver_sql("SELECT pg_catalog.quote_ident(current_database())").scalar_one()
    assert isinstance(quoted_database, str)
    precondition = ("55000", "PREAL_INSTALL_PREDECESSOR_INVALID")
    isolation = ("55000", "PREAL_INSTALL_ACL_INVALID")
    cases = (
        ("SET LOCAL ROLE dayu_platform_function_owner", precondition),
        ("SET LOCAL SESSION AUTHORIZATION dayu_platform_app", precondition),
        ("SET TRANSACTION READ ONLY", precondition),
        ("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ", precondition),
        ("SET LOCAL session_replication_role=replica", precondition),
        ("CREATE TEMP TABLE synthetic_preal_probe(id integer)", precondition),
        ("CREATE SCHEMA o20_f_runtime", precondition),
        ("CREATE ROLE o20_job_recovery", precondition),
        ("ALTER ROLE dayu_platform_function_owner LOGIN", precondition),
        ("GRANT dayu_platform_function_owner TO dayu_platform_app", precondition),
        ("GRANT dayu_platform_app TO dayu_platform_function_owner", precondition),
        (f"ALTER FUNCTION {_ISSUER_SIGNATURE} SECURITY INVOKER", precondition),
        (f"GRANT EXECUTE ON FUNCTION {_ISSUER_SIGNATURE} TO dayu_platform_audit", precondition),
        (f"GRANT EXECUTE ON FUNCTION {_ISSUER_SIGNATURE} TO dayu_platform_app WITH GRANT OPTION", precondition),
        (f"ALTER FUNCTION {_FRAME_SIGNATURE} CALLED ON NULL INPUT", precondition),
        (f"GRANT EXECUTE ON FUNCTION {_FRAME_SIGNATURE} TO dayu_platform_app", precondition),
        ("ALTER TABLE dayu_platform.agent_research_invocations NO FORCE ROW LEVEL SECURITY", precondition),
        ("ALTER TABLE dayu_platform.agent_research_invocation_events DISABLE TRIGGER tr_q030_storage_v1", precondition),
        ("DROP POLICY f0_parent_owner_lock_only_v1 ON dayu_platform.job_runs", precondition),
        ("GRANT UPDATE ON dayu_platform.model_budget_accounts TO dayu_platform_function_owner", precondition),
        ("ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO PUBLIC", precondition),
        (f"REVOKE CONNECT ON DATABASE {quoted_database} FROM PUBLIC", isolation),
        (f"GRANT CREATE ON DATABASE {quoted_database} TO PUBLIC", isolation),
        ("GRANT CREATE ON SCHEMA public TO PUBLIC", isolation),
        ("GRANT USAGE ON SCHEMA dayu_platform TO PUBLIC", isolation),
        ("GRANT SELECT ON dayu_platform.organizations TO PUBLIC", isolation),
        ("GRANT SELECT (id) ON dayu_platform.organizations TO PUBLIC", isolation),
        ("CREATE SEQUENCE dayu_platform.synthetic_preal_probe;"
         "GRANT USAGE ON SEQUENCE dayu_platform.synthetic_preal_probe TO PUBLIC", isolation),
        ("CREATE FUNCTION public.synthetic_preal_volatile() RETURNS integer LANGUAGE sql VOLATILE AS 'SELECT 1'", isolation),
        # SQL:44–45 的负向断言：该触发器一旦存在即拒绝安装，与 :35–43 的两条正向断言互斥。
        ("CREATE TRIGGER ct_q029_transition_evidence_exact BEFORE UPDATE"
         " ON dayu_platform.agent_research_invocations FOR EACH ROW"
         " EXECUTE FUNCTION dayu_platform.guard_q029_storage_v1()", precondition),
    )
    for adjustment, expected in cases:
        with pytest.raises(DBAPIError) as denied, admin.begin() as conn:
            conn.exec_driver_sql(adjustment, execution_options={"no_parameters": True})
            conn.exec_driver_sql(registration_sql, execution_options={"no_parameters": True})
        assert registration._diagnosis(denied.value) == expected, adjustment
        with admin.begin() as conn:
            assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)

    # 逐个修改源正文的注释，保留行为和签名，仅触发函数正文摘要拒绝。
    for signature in (
        _ISSUER_SIGNATURE, _RECONCILE_SIGNATURE, _NO_SEND_GUARD_SIGNATURE, _FRAME_SIGNATURE,
        "dayu_platform.guard_q029_storage_v1()", "dayu_platform.guard_q030_storage_v1()",
    ):
        with pytest.raises(DBAPIError) as denied, admin.begin() as conn:
            definition = conn.execute(_FUNCTION_DEFINITION, {"signature": signature}).scalar_one()
            assert isinstance(definition, str)
            body, terminator, tail = definition.rpartition("$function$")
            assert terminator and "$function$" in body
            conn.exec_driver_sql(body + "\n-- synthetic body drift\n" + terminator + tail,
                                 execution_options={"no_parameters": True})
            conn.exec_driver_sql(registration_sql, execution_options={"no_parameters": True})
        assert registration._diagnosis(denied.value) == precondition, signature
        with admin.begin() as conn:
            assert conn.execute(_INSTALL_FOOTPRINT).one() == (None, None, None)


@pytest.mark.parametrize("alter_policy", [
    "ALTER POLICY tenant_read ON dayu_platform.o20_host_send_projections_v1 USING (false)",
    "ALTER POLICY tenant_read ON dayu_platform.o20_host_send_projections_v1 USING (true)",
    "ALTER POLICY tenant_insert ON dayu_platform.o20_host_send_projections_v1 WITH CHECK (false)",
    "ALTER POLICY tenant_insert ON dayu_platform.o20_host_send_projections_v1 WITH CHECK (true)",
])
def test_installed_profile_rejects_tenant_policy_expression_drift(
    shadow_v6_candidate_pg: tuple[Engine, Engine], alter_policy: str,
) -> None:
    """参数为独占合成安装和固定策略变更，原重复初始化须拒绝漂移，不修复策略。"""
    admin, _ = shadow_v6_candidate_pg
    issuer._install_predecessors(admin)
    issuer._install_issuer(admin)
    database = admin.url.database
    assert isinstance(database, str)
    with admin.begin() as conn:
        identity = registration._identity(conn)
        assessment.install_assessment_rejection(conn)
        recovery_install.install_preal_o20_recovery_draft(
            conn, expected_database=database, expected_system_identifier=identity.system,
            expected_database_oid=identity.database,
        )
    with admin.begin() as conn:
        assert recovery_install.ensure_preal_o20_profile_schema(
            conn, expected_database=database, expected_system_identifier=identity.system,
            expected_database_oid=identity.database,
        ) == recovery_install._PREAL_PINS
    with admin.begin() as conn:
        conn.exec_driver_sql(alter_policy)
    with admin.begin() as conn:
        with pytest.raises(recovery_install.ShadowO20RecoveryInstallError, match="Host projection storage authority mismatch"):
            recovery_install.ensure_preal_o20_profile_schema(
                conn, expected_database=database, expected_system_identifier=identity.system,
                expected_database_oid=identity.database,
            )
