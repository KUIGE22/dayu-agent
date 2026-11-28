"""原 real-I 上固定 guard 升级的字节/中间正文/ABI负例、原DO实际失败与完整根恢复；不冒充正式链安装。"""

from dataclasses import dataclass, field
from hashlib import sha256
import time

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_unparsed_control import _prepare_original_p1_tables
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import q60_guard_upgrade as upgrade
from utils import q60_table_post_create as tables
from utils import q60_unparsed_control as control

pytestmark = pytest.mark.integration
_SIGNATURE = "dayu_platform._guard_bounded_brief_rows_v1()"
_CONFLICT = "Q60_FUNCTION_IMPLEMENTATION_CONFLICT"
_QUIET_SECONDS = 30.0
_POLL_SECONDS = 0.1
_PROFILES = (
    ("_assert_eligible_brief_pause_profile_v2", "_eligible_brief_pause_registry_manifest_v2", "ELIGIBLE_BRIEF_PAUSE_PROFILE_UNAVAILABLE"),
    ("_assert_threshold_brief_pause_profile_v3", "_threshold_brief_pause_registry_manifest_v3", "THRESHOLD_BRIEF_PAUSE_PROFILE_UNAVAILABLE"),
    ("_assert_p09_brief_pause_profile_v4", "_p09_brief_pause_registry_manifest_v4", "P09_BRIEF_PAUSE_PROFILE_UNAVAILABLE"),
)


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为本文件独占真实I；返回无；只暂停本临时集群autovacuum并等零worker，超时抛异常，不删目录字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _QUIET_SECONDS
        while conn.exec_driver_sql("SELECT current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_GUARD_TEST_CLUSTER_NOT_QUIET")
            time.sleep(_POLL_SECONDS)


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为真实I；返回原锁/严格M3下全目录含全部TOAST及依赖；准入或查询失败传播异常。"""
    with state.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        require_human_session_schema(conn, witness)
        return tables.capture_table_catalog(conn, witness)


def _restored(state: RealIState, original: dict[str, JsonValue], anchor: bytes) -> None:
    """参数为真实I与根初始目录/anchor；返回无；任何旧/新对象、TOAST、依赖或身份残留抛断言。"""
    assert _snapshot(state) == original
    assert state.anchor.read_bytes() == anchor


def _original_base_guard(conn: Connection, prior_index: int) -> tuple[upgrade.GuardUpgradeSource, ...]:
    """参数为独占根与原件版本序号；返回四份核钉原件；只装原P1行类型及原guard，不运行/伪造正式前驱闭包，DDL失败传播。"""
    sources = upgrade.guard_upgrade_sourceinfo()
    _prepare_original_p1_tables(conn)
    conn.exec_driver_sql(sources[0].source.decode(), execution_options={"no_parameters": True})
    conn.exec_driver_sql(f"ALTER FUNCTION {_SIGNATURE} OWNER TO dayu_platform_function_owner")
    conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")
    # 仅布置原字节的中间版本负控制；这不是成功执行原 verify DO 或正式升级链的证据。
    for item in sources[1:prior_index + 1]:
        conn.exec_driver_sql(item.source.decode(), execution_options={"no_parameters": True})
    return sources


@dataclass(eq=False)
class SourceTap:
    """记录真实驱动收到的SQL；仅显式负例可改发其它SQL，不修改磁盘原件或handler。"""

    expected: str = ""
    replacement: str | None = None
    statements: list[str] = field(default_factory=list)

    def __call__(self, conn: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                 context: ExecutionContext, executemany: bool) -> tuple[str, SqlParameters]:
        """参数为真实驱动事件；返回原语句/显式错执行语句及原参数；无预期异常。"""
        del conn, cursor, context, executemany
        self.statements.append(statement)
        return (self.replacement if statement == self.expected and self.replacement is not None else statement), parameters


def _invoke(conn: Connection, witness: MigrationLockWitness, source: bytes, protected: dict[str, JsonValue], tap: SourceTap) -> dict[str, JsonValue]:
    """参数为原根、原锁、待测原件、保护像与观测器；返回升级结果；原生拒绝传播且必移除监听器。"""
    before = tables.capture_table_catalog(conn, witness)
    event.listen(conn, "before_cursor_execute", tap, retval=True)
    try:
        return upgrade.execute_verified_guard_upgrade(conn, witness, before, source, protected)
    finally:
        event.remove(conn, "before_cursor_execute", tap)


def _assert_no_upgrade_sql(tap: SourceTap, sources: tuple[upgrade.GuardUpgradeSource, ...]) -> None:
    """参数为驱动观测及四份原件；返回无；任何原CREATE或原DO曾发送时抛断言。"""
    for item in sources:
        assert item.source.decode() not in tap.statements
        if item.verify_source is not None:
            assert item.verify_source.decode() not in tap.statements


def test_seven_original_pins_and_terminal_are_not_runtime_success() -> None:
    """参数无；返回无；四CREATE/三DO、严格相邻及完整终态源钉不符抛断言；本项不执行SQL。"""
    sources = upgrade.guard_upgrade_sourceinfo()
    assert tuple(item.identity for item in sources) == ("a083:s0012", "a086:s0033", "a097:s0031", "a113:s0031")
    assert sum(item.verify_source is not None for item in sources) == 3
    assert sources[0].predecessor_sha256 is None
    assert sources[-1].identity == "a113:s0031"
    assert sha256(sources[-1].body.encode()).hexdigest() == "f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e"


@pytest.mark.parametrize("index", (1, 2, 3))
def test_input_create_one_byte_drift_is_pin_conflict_before_sql(real_i: RealIState, index: int) -> None:
    """参数为真实I及升级序号；返回无；输入原件单字节漂移未被源pin拒绝、发DO/CREATE或根恢复失败抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    sources = upgrade.guard_upgrade_sourceinfo()
    changed = sources[index].source + b" "
    tap = SourceTap()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _original_base_guard(conn, index - 1)
        _invoke(conn, witness, changed, protected, tap)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == _CONFLICT
    assert changed.decode() not in tap.statements
    _assert_no_upgrade_sql(tap, sources)
    _restored(real_i, original, anchor)
    print(f"Q60_GUARD_INPUT_PIN_REJECTED: {sources[index].identity}; SQLSTATE=55000; {_CONFLICT}; DO=0 CREATE=0; complete catalog/TOAST/dependencies/anchor root restore PASS")


@pytest.mark.parametrize("index", (1, 2, 3))
def test_actual_predecessor_prosrc_single_byte_drift_rejects_and_restores_root(real_i: RealIState, index: int) -> None:
    """参数为真实I及升级序号；返回无；实际pg_proc前驱正文多一个空格却未冲突/有SQL发送/根有残留抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    sources = upgrade.guard_upgrade_sourceinfo()
    tap = SourceTap()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _original_base_guard(conn, index - 1)
        prior = sources[index - 1]
        wrong = prior.source.replace(b"CREATE FUNCTION", b"CREATE OR REPLACE FUNCTION", 1).replace(b"\n$body$;", b"\n $body$;", 1)
        conn.exec_driver_sql(wrong.decode(), execution_options={"no_parameters": True})
        actual: JsonValue = conn.exec_driver_sql("SELECT prosrc FROM pg_catalog.pg_proc WHERE oid=pg_catalog.to_regprocedure(%s)", (_SIGNATURE,)).scalar_one()
        assert actual == prior.body + " "
        _invoke(conn, witness, sources[index].source, protected, tap)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == _CONFLICT
    _assert_no_upgrade_sql(tap, sources)
    _restored(real_i, original, anchor)
    print(f"Q60_GUARD_ACTUAL_PROSRC_DRIFT_REJECTED: {sources[index - 1].identity}; one actual body byte; SQLSTATE=55000; {_CONFLICT}; DO=0 CREATE=0; complete catalog/TOAST/dependencies/anchor root restore PASS")


@pytest.mark.parametrize("mutation", (
    f"ALTER FUNCTION {_SIGNATURE} COST 123",
    f"ALTER FUNCTION {_SIGNATURE} PARALLEL SAFE",
    f"ALTER FUNCTION {_SIGNATURE} SECURITY DEFINER",
    f"ALTER FUNCTION {_SIGNATURE} STRICT",
    f"ALTER FUNCTION {_SIGNATURE} STABLE",
    f"ALTER FUNCTION {_SIGNATURE} SET search_path=public",
    f"ALTER FUNCTION {_SIGNATURE} SET row_security=off",
    f"ALTER FUNCTION {_SIGNATURE} SET TimeZone='Europe/London'",
    f"ALTER FUNCTION {_SIGNATURE} OWNER TO dayu_platform_app",
    f"GRANT EXECUTE ON FUNCTION {_SIGNATURE} TO PUBLIC",
))
def test_actual_abi_owner_config_or_acl_drift_is_stable_conflict(real_i: RealIState, mutation: str) -> None:
    """参数为真实I和实际属性/权限漂移DDL；返回无；源正文未改但ABI/owner/config/ACL漂移放行或根残留抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    sources = upgrade.guard_upgrade_sourceinfo()
    tap = SourceTap()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _original_base_guard(conn, 0)
        conn.exec_driver_sql(mutation)
        _invoke(conn, witness, sources[1].source, protected, tap)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == _CONFLICT
    _assert_no_upgrade_sql(tap, sources)
    _restored(real_i, original, anchor)


@pytest.mark.parametrize(("prior", "target"), ((0, 2), (0, 3), (1, 3)))
def test_owner_strict_chain_rejects_skipping_middle_even_if_threshold_do_accepts_base(real_i: RealIState, prior: int, target: int) -> None:
    """参数为真实I及实际/目标版本；返回无；threshold原DO较宽被误作跳步授权或根恢复失败抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    sources = upgrade.guard_upgrade_sourceinfo()
    tap = SourceTap()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _original_base_guard(conn, prior)
        _invoke(conn, witness, sources[target].source, protected, tap)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == _CONFLICT
    _assert_no_upgrade_sql(tap, sources)
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("index", (1, 2, 3))
def test_missing_real_profile_blocks_instead_of_skipping_original_do(real_i: RealIState, index: int) -> None:
    """参数为真实I及升级序号；返回无；缺原profile被跳过并发CREATE、错误被伪装成功或根恢复失败抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    sources = upgrade.guard_upgrade_sourceinfo()
    tap = SourceTap()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _original_base_guard(conn, index - 1)
        _invoke(conn, witness, sources[index].source, protected, tap)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42883"
    assert str(refused.value.orig.diag.message_primary).startswith("Q60_CONTROL_PREDECESSOR_FUNCTION_MISSING:")
    _assert_no_upgrade_sql(tap, sources)
    _restored(real_i, original, anchor)


def _prepare_original_profile(conn: Connection, index: int) -> None:
    """参数为真实根及升级序号；返回无并仅装原profile/manifest及私有ownerACL；不合成registry目标，DDL失败传播。"""
    profile, manifest, _ = _PROFILES[index - 1]
    for name in (manifest, profile):
        source = control._read_function_source(name)
        conn.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        conn.exec_driver_sql(f"ALTER FUNCTION dayu_platform.{name}() OWNER TO dayu_platform_function_owner")
        conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION dayu_platform.{name}() FROM PUBLIC")


@pytest.mark.parametrize("index", (1, 2, 3))
def test_original_verify_do_really_executes_and_refuses_unavailable_profile_no_create(real_i: RealIState, index: int) -> None:
    """参数为真实I及升级序号；返回无；原DO必须实际执行且真实profile因缺registry目标拒绝，不能只解析或发CREATE，最后全根恢复。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    sources = upgrade.guard_upgrade_sourceinfo()
    tap = SourceTap()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _original_base_guard(conn, index - 1)
        _prepare_original_profile(conn, index)
        _invoke(conn, witness, sources[index].source, protected, tap)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == _PROFILES[index - 1][2]
    verify_source = sources[index].verify_source
    assert verify_source is not None and tap.statements.count(verify_source.decode()) == 1
    assert sources[index].source.decode() not in tap.statements
    _restored(real_i, original, anchor)
    print(f"Q60_GUARD_ORIGINAL_DO_RAN: {sources[index].verify_identity}; SQLSTATE={refused.value.orig.sqlstate}; {refused.value.orig.diag.message_primary}; DO=1 CREATE=0; complete catalog/TOAST/dependencies/anchor root restore PASS; not formal chain")
