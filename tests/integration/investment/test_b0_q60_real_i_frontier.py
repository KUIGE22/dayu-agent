"""真实0008/0009→0010/I、严格 M3 接纳、精确重放和原生中段故障回滚；不装 Q60。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from tests.integration.investment.test_b0_m3_decoupled_install import _migrate
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import check_q60_install_order as order

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_PLAN = _ROOT / "docs/plans/q60-formal-20261125/install-order-v1.json"
_PLAN_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_HEAD8 = "0008_candidate_intake"
_HEAD10 = "0010_agent_run_outcomes"
_M3 = "0009_human_sessions"
_IDENTITY_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_ANCHOR_REQUIRED = "MIGRATION_AUTHORITY_ANCHOR_REQUIRED"
_FAULT = "Q60_REAL_I_MIDDLE_FAILURE"
_CATALOG = """WITH namespaces AS (
 SELECT oid FROM pg_catalog.pg_namespace
 WHERE nspname IN ('public','dayu_platform','dayu_human_session_v1')
), relations AS (
 SELECT oid FROM pg_catalog.pg_class WHERE relnamespace IN (SELECT oid FROM namespaces)
)
SELECT pg_catalog.jsonb_build_object(
 'schemas',(SELECT jsonb_agg(to_jsonb(n) ORDER BY n.oid) FROM pg_catalog.pg_namespace n WHERE n.oid IN(SELECT oid FROM namespaces)),
 'relations',(SELECT jsonb_agg(to_jsonb(c) ORDER BY c.oid) FROM pg_catalog.pg_class c WHERE c.oid IN(SELECT oid FROM relations)),
 'attributes',(SELECT jsonb_agg(to_jsonb(a) ORDER BY a.attrelid,a.attnum) FROM pg_catalog.pg_attribute a WHERE a.attrelid IN(SELECT oid FROM relations)),
 'defaults',(SELECT jsonb_agg(to_jsonb(d) ORDER BY d.oid) FROM pg_catalog.pg_attrdef d WHERE d.adrelid IN(SELECT oid FROM relations)),
 'constraints',(SELECT jsonb_agg(to_jsonb(c) ORDER BY c.oid) FROM pg_catalog.pg_constraint c WHERE c.connamespace IN(SELECT oid FROM namespaces)),
 'indexes',(SELECT jsonb_agg(to_jsonb(i) ORDER BY i.indexrelid) FROM pg_catalog.pg_index i WHERE i.indrelid IN(SELECT oid FROM relations)),
 'policies',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_catalog.pg_policy p WHERE p.polrelid IN(SELECT oid FROM relations)),
 'triggers',(SELECT jsonb_agg(to_jsonb(t) ORDER BY t.oid) FROM pg_catalog.pg_trigger t WHERE t.tgrelid IN(SELECT oid FROM relations)),
 'types',(SELECT jsonb_agg(to_jsonb(t) ORDER BY t.oid) FROM pg_catalog.pg_type t WHERE t.typnamespace IN(SELECT oid FROM namespaces)),
 'routines',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_catalog.pg_proc p WHERE p.pronamespace IN(SELECT oid FROM namespaces)),
 'rules',(SELECT jsonb_agg(to_jsonb(r) ORDER BY r.oid) FROM pg_catalog.pg_rewrite r WHERE r.ev_class IN(SELECT oid FROM relations)),
 'default_acl',(SELECT jsonb_agg(to_jsonb(d) ORDER BY d.oid) FROM pg_catalog.pg_default_acl d),
 'roles',(SELECT jsonb_agg(to_jsonb(r) ORDER BY r.oid) FROM pg_catalog.pg_roles r WHERE rolname LIKE 'dayu_%'),
 'members',(SELECT jsonb_agg(to_jsonb(m) ORDER BY m.roleid,m.member,m.grantor) FROM pg_catalog.pg_auth_members m),
 'head',(SELECT jsonb_agg(to_jsonb(v) ORDER BY v.version_num) FROM public.alembic_version v),
 'm3_head',(SELECT jsonb_agg(to_jsonb(v) ORDER BY v.version_num) FROM dayu_human_session_v1.alembic_version v),
 'history',(SELECT jsonb_agg(to_jsonb(h) ORDER BY h.receipt_id) FROM public.dayu_migration_authority_receipts_v1 h)
)::text"""
_PERMISSIONS = """WITH roles AS (
 SELECT oid,rolname::text FROM pg_catalog.pg_roles WHERE rolname LIKE 'dayu_%'
), relations AS (
 SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname IN ('dayu_platform','dayu_human_session_v1') AND c.relkind='r'
)
SELECT c.oid::bigint,0::int,r.rolname,p.privilege,
 pg_catalog.has_table_privilege(r.oid,c.oid,p.privilege)
FROM relations c CROSS JOIN roles r CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) p(privilege)
UNION ALL SELECT a.attrelid::bigint,a.attnum::int,r.rolname,p.privilege,
 pg_catalog.has_column_privilege(r.oid,a.attrelid,a.attnum,p.privilege)
FROM pg_catalog.pg_attribute a JOIN relations c ON c.oid=a.attrelid CROSS JOIN roles r
CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES']) p(privilege)
WHERE a.attnum>0 AND NOT a.attisdropped"""


@dataclass(frozen=True, repr=False)
class RealIState:
    """独占原协议库与真实 anchor 身份；不携带业务数据或伪造的回执。"""

    engine: Engine
    anchor: Path
    carrier: CarrierIdentity
    operation: UUID


def _config(connection: Connection, operation: UUID | None = None) -> Config:
    """参数为专用连接和可选原操作键；返回原 shadow_f0 配置；配置文件失败传播异常。"""
    config = Config(str(_ROOT / "alembic.ini"), ini_section="shadow_f0", attributes={"connection": connection})
    if operation is not None:
        config.attributes[_OPERATION] = operation
    return config


def _snapshot(engine: Engine) -> bytes:
    """参数为独占引擎；返回持原根锁读取的目录、头、真实历史字节；查询或锁失败传播异常。"""
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        raw: JsonValue = connection.exec_driver_sql(_CATALOG, execution_options={"no_parameters": True}).scalar_one()
        assert isinstance(raw, str)
        assert_migration_lock(connection, witness)
        return raw.encode()


def _permissions(connection: Connection) -> dict[tuple[int, int, str, str], bool]:
    """参数为原连接；返回每个旧角色/表列的有效权限矩阵；类型或读取不符抛异常。"""
    result: dict[tuple[int, int, str, str], bool] = {}
    for relation, column, role, privilege, allowed in connection.exec_driver_sql(_PERMISSIONS, execution_options={"no_parameters": True}):
        assert type(relation) is int and type(column) is int
        assert isinstance(role, str) and isinstance(privilege, str) and type(allowed) is bool
        result[(relation, column, role, privilege)] = allowed
    return result


def _assert_heads(connection: Connection, public: str) -> None:
    """参数为连接和预期原平台头；返回无；公私版本头不是精确单行时抛断言。"""
    assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() == [public]
    assert connection.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalars().all() == [_M3]


def _reject_job_patch(connection: Connection, cursor: DBAPICursor, statement: str,
                      parameters: SqlParameters, context: ExecutionContext, executemany: bool) -> None:
    """参数为 SQLAlchemy 原执行事件；返回无；任何旧 Job 补丁执行均抛断言，不更改 SQL。"""
    del connection, cursor, parameters, context, executemany
    assert "SHADOW_JOB_OWNER_BASELINE_DRIFT" not in statement


@pytest.fixture(scope="module")
def real_i(tmp_path_factory: pytest.TempPathFactory) -> Iterator[RealIState]:
    """参数为测试临时目录工厂；产出真实 PBFEI/0010+0009；安装、ACL或清理失败传播异常。"""
    directory = tmp_path_factory.mktemp("q60-real-i").resolve()
    directory.chmod(0o700)
    anchor = directory / "anchor.json"
    operation = uuid4()
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
        with contextmanager(_original_cluster)() as engine:
            _migrate(engine)
            with engine.begin() as connection:
                before = _permissions(connection)
            patch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
            with engine.connect() as connection:
                carrier = provision_migration_authority(connection, anchor)
                event.listen(connection, "before_cursor_execute", _reject_job_patch)
                try:
                    command.upgrade(_config(connection, operation), "head")
                finally:
                    event.remove(connection, "before_cursor_execute", _reject_job_patch)
                with connection.begin():
                    witness = acquire_migration_lock(connection)
                    _assert_heads(connection, _HEAD10)
                    require_human_session_schema(connection, witness)
                    history = read_locked_migration_authority_history(connection, witness, carrier)
                    assert "".join(item.node for item in history) == "PBFEI"
                    assert history[-1].operation_id == operation
                    after = _permissions(connection)
                    assert all(not after[key] or allowed for key, allowed in before.items())
            print("REAL_I_CLEAN: original0008 + M3; original protocol -> PBFEI/0010; M3 strict PASS; old table/column ACL not expanded; no Job patch")
            yield RealIState(engine, anchor, carrier, operation)


def test_clean_install_and_exact_replay(real_i: RealIState) -> None:
    """参数为真实 I 场景；返回无；重复 upgrade/原键 reconcile/M3 重放改变目录或历史时抛断言。"""
    before = _snapshot(real_i.engine)
    with real_i.engine.connect() as connection:
        event.listen(connection, "before_cursor_execute", _reject_job_patch)
        try:
            command.upgrade(_config(connection), "head")
            config = _config(connection)
            config.attributes[_RECONCILE] = real_i.operation
            command.upgrade(config, _HEAD10)
            assert config.attributes[_RESULT] == "COMMITTED"
            command.current(_config(connection))
        finally:
            event.remove(connection, "before_cursor_execute", _reject_job_patch)
    _migrate(real_i.engine)
    assert _snapshot(real_i.engine) == before
    print(f"REAL_I_REPLAY: upgrade noop + exact original UUID COMMITTED + M3 replay; all catalog/head/history bytes identical sha256={sha256(before).hexdigest()}")


def test_missing_anchor_rejected(real_i: RealIState, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为真实 I 库与环境隔离器；返回无；缺 anchor 被接纳或回滚改变目录时抛断言。"""
    before = _snapshot(real_i.engine)
    with monkeypatch.context() as patch:
        patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
        with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_ANCHOR_REQUIRED}$") as refused, real_i.engine.begin() as connection:
            require_human_session_schema(connection, acquire_migration_lock(connection))
    assert _snapshot(real_i.engine) == before
    print(f"M3_REJECT: missing-anchor SQLSTATE=none error={refused.value}; 0010/0009/catalog/history unchanged")


@pytest.mark.parametrize(("case", "mutation", "diagnostic"), [
    ("missing-carrier", "ALTER TABLE public.dayu_migration_authority_receipts_v1 RENAME TO temporarily_absent_authority", _IDENTITY_CONFLICT),
    ("missing-I-history", "DELETE FROM public.dayu_migration_authority_receipts_v1 WHERE receipt_kind='REVISION_INSTALL'", _IDENTITY_CONFLICT),
    ("same-head-catalog-drift", "ALTER TABLE dayu_platform.agent_run_outcome_commits SET (fillfactor=80)", "F0_OUTCOME_CATALOG_CONFLICT"),
])
def test_real_I_still_rejects_missing_or_drifted_authority(real_i: RealIState, case: str,
        mutation: str, diagnostic: str) -> None:
    """参数为真实 I、负例和预期诊断；返回无；弱准入或根回滚残留抛断言，不构造新回执。"""
    before = _snapshot(real_i.engine)
    with pytest.raises(PlatformMigrationAdmissionError, match=f"^{diagnostic}$") as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(mutation)
        _assert_heads(connection, _HEAD10)
        require_human_session_schema(connection, witness)
    assert _snapshot(real_i.engine) == before
    print(f"M3_REJECT: {case} SQLSTATE=none error={refused.value}; native root rollback; 0010/0009/catalog/history unchanged")


def test_other_legitimately_issued_anchor_rejected(real_i: RealIState, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为真实 I、临时目录与环境隔离器；返回无；另一真实库签发的 anchor 被接纳时抛断言。"""
    before = _snapshot(real_i.engine)
    directory = tmp_path.resolve() / "other-authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    with monkeypatch.context() as patch:
        patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
        with contextmanager(_original_cluster)() as other:
            with other.connect() as issuer:
                provision_migration_authority(issuer, anchor)
            patch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
            with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_IDENTITY_CONFLICT}$") as refused, real_i.engine.begin() as connection:
                require_human_session_schema(connection, acquire_migration_lock(connection))
    assert _snapshot(real_i.engine) == before
    print(f"M3_REJECT: another genuine issuer anchor SQLSTATE=none error={refused.value}; no forged receipt; main catalog unchanged")


def _fail_after_real_q01(connection: Connection, cursor: DBAPICursor, statement: str,
        parameters: SqlParameters, context: ExecutionContext, executemany: bool) -> None:
    """参数为真实 DDL 后事件；返回无；Q01 已创建后注入原生 P0001，整根事务必须回滚。"""
    del cursor, parameters, context, executemany
    normalized = " ".join(statement.replace('"', '').lower().split())
    if not normalized.startswith("create table dayu_platform.agent_run_outcome_commits ("):
        return
    assert connection.exec_driver_sql("SELECT pg_catalog.to_regclass('dayu_platform.agent_run_outcome_commits') IS NOT NULL").scalar_one() is True
    assert connection.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_attribute WHERE attrelid='dayu_platform.agent_run_correlations'::regclass AND attname='original_invocation_attempt_id' AND NOT attisdropped").scalar_one() == 1
    _assert_heads(connection, _HEAD8)
    print("REAL_I_FAILURE_CHECKPOINT: genuine ARC successor columns and Q01 CREATE applied inside original root; heads=0008/0009")
    connection.exec_driver_sql(f"DO $fault$ BEGIN RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='{_FAULT}'; END $fault$;")


def test_middle_failure_restores_real_0008_0009_and_original_catalog(tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为独占 anchor 根和环境隔离器；返回无；中段原生故障不全根回滚或错误不符时抛断言。"""
    directory = tmp_path.resolve() / "failure-authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    with monkeypatch.context() as patch:
        patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
        with contextmanager(_original_cluster)() as engine:
            _migrate(engine)
            patch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
            with engine.connect() as connection:
                carrier = provision_migration_authority(connection, anchor)
                before = _snapshot(engine)
                anchor_before = anchor.read_bytes()
                with engine.begin() as reader:
                    baseline = capture_f0_baseline_receipt(reader, acquire_migration_lock(reader)).catalog_bytes
                event.listen(connection, "after_cursor_execute", _fail_after_real_q01)
                event.listen(connection, "before_cursor_execute", _reject_job_patch)
                try:
                    with pytest.raises(DBAPIError) as refused:
                        command.upgrade(_config(connection, uuid4()), "head")
                finally:
                    event.remove(connection, "after_cursor_execute", _fail_after_real_q01)
                    event.remove(connection, "before_cursor_execute", _reject_job_patch)
                assert isinstance(refused.value.orig, PgError)
                assert refused.value.orig.sqlstate == "P0001"
                assert refused.value.orig.diag.message_primary == _FAULT
                assert not connection.in_transaction()
            assert _snapshot(engine) == before and anchor.read_bytes() == anchor_before
            with engine.begin() as reader:
                witness = acquire_migration_lock(reader)
                assert capture_f0_baseline_receipt(reader, witness).catalog_bytes == baseline
                assert "".join(item.node for item in read_locked_migration_authority_history(reader, witness, carrier)) == "P"
                _assert_heads(reader, _HEAD8)
                assert reader.exec_driver_sql("SELECT pg_catalog.to_regclass('dayu_platform.agent_run_outcome_commits')").scalar_one() is None
                assert reader.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname IN ('dayu_platform_function_owner','dayu_platform_system_executor')").scalar_one() == 0
            print(f"REAL_I_FAILURE: SQLSTATE={refused.value.orig.sqlstate} message={refused.value.orig.diag.message_primary}; full root rollback PASS; 0008/0009 exact,0010 absent; original catalog/ACL/guards/history/anchor identical; residual=0 sha256={sha256(before).hexdigest()}")


def test_resume_q60_first_step_on_strict_real_I(real_i: RealIState) -> None:
    """参数为真实 I；返回无；首步不接受严格前沿或下一 unresolved 被执行时抛断言。"""
    raw = _PLAN.read_bytes()
    assert sha256(raw).hexdigest() == _PLAN_SHA
    expected = order.from_sources(_ROOT, _ROOT.parent)
    order.validate_order(raw, expected)
    steps = order.rows(expected, "steps")
    assert steps[0]["id"] == "external:original-0010-real-I-and-M3-0009"
    before = _snapshot(real_i.engine)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        _assert_heads(connection, _HEAD10)
        history = read_locked_migration_authority_history(connection, witness, real_i.carrier)
        assert "".join(item.node for item in history) == "PBFEI"
        assert steps[1]["status"] == "unresolved"
        assert steps[1]["id"] == "a004:s0008"
        print(f"Q60_RESUME: step 1 PASS real PBFEI/0010 + strict M3 0009; STOP step 2 id={steps[1]['id']} object={steps[1]['object']} error=Q60_INSTALL_STEP_UNRESOLVED SQLSTATE=none reasons={steps[1]['unresolved']}; Q60 DDL executed=0")
    assert _snapshot(real_i.engine) == before
