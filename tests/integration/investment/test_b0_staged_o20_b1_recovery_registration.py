"""在专属 PG 16.14 合成库验证 B1 的安装身份、恢复登记、事务和权限。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from queue import Queue
from secrets import token_urlsafe
from time import monotonic, sleep
from traceback import extract_tb
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PgConnection
from psycopg import Error as PgError
from psycopg import sql
from psycopg.errors import Diagnostic
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from tests.integration.investment import test_b0_staged_o20_issue_send_authority as issuer
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_READER = "staged_o20_job_recovery"
_RELAY = "staged_o20_host_relay"
_OWNER = "dayu_platform_function_owner"
_SCHEMA = "staged_o20_b1"
_TABLES = ("install_ledger", "admissions", "admission_ends", "recovery_scopes", "recovery_revocations")
_ROOT = Path(__file__).resolve().parents[3]
_ASSET = _ROOT / "docs/plans/shadow-execution-owner-20261114/staged-o20-b1-recovery-registration.sql"
_ASSET_SHA = "1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8"
_PROFILE = "ISOLATED_B1_FIXTURE_ONLY"
_ARGS = "uuid,uuid,uuid,bigint,bytea"
_KEYS = "(tenant_id,ledger_id,reader_oid,job_run_id,invocation_id,invocation_version,intent_sha)"
_CALL = "(:tenant,:job,:invocation,:version,:intent)"
_RETURN = (
    "installation_id",
    "ledger_id",
    "source_admission_id",
    "generation",
    "admission_ended",
    "tenant_id",
    "job_run_id",
    "invocation_id",
    "invocation_version",
    "intent_sha",
    "observed_q29_state",
    "observed_q29_row_version",
)
_FENCE = text("SELECT singleton FROM staged_o20_b1.install_ledger WHERE singleton FOR UPDATE")
_ROLE_SHAPE = """
    r.rolcanlogin AND NOT (r.rolinherit OR r.rolsuper OR r.rolbypassrls OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication)
    AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE r.oid IN (m.member,m.roleid))
"""
_IDENTITY = text("""
    SELECT s.system_identifier,d.oid::bigint,d.datname::text,r.oid::bigint,r.rolname::text
    FROM pg_control_system() s JOIN pg_database d ON d.datname=current_database()
    JOIN pg_roles r ON r.rolname=session_user AND r.rolsuper
    WHERE current_user=session_user AND current_setting('role')='none' AND pg_my_temp_schema()=0
      AND current_setting('session_replication_role')='origin' AND current_setting('server_version_num')='160014'
      AND current_setting('transaction_isolation')='read committed' AND current_setting('transaction_read_only')='off'
""")
_READ_SQL = {
    True: text(f"SELECT * FROM staged_o20_b1.lock_recovery_registration_v1{_CALL}"),
    False: text(f"SELECT * FROM staged_o20_b1.snapshot_recovery_registration_v1{_CALL}"),
}
_Value = str | int | bytes | bool | UUID | None
_Reason = Literal["REPLACED", "STOPPED", "CONTINUITY_LOST"]


class _ControlRefused(ValueError):
    """安装控制面拒绝受控清单、现行尾或安装身份。"""


def _require(condition: bool) -> None:
    """校验控制前置或事务内写后见证。条件为假时抛固定拒绝，优化模式下同样执行。"""
    if not condition:
        raise _ControlRefused("B1_CONTROL_REFUSED")


@dataclass(frozen=True)
class _Identity:
    """安装者冷读的真实集群、数据库和角色身份。"""

    system: int
    database: int
    database_name: str
    installer: int
    installer_name: str


def _identity(conn: Connection) -> _Identity:
    """由安装连接取真实身份并返回冻结值；事务条件不合或目录无行时失败。"""
    system, database, name, installer, role = conn.execute(_IDENTITY).one()
    assert type(system) is int and type(database) is int and type(installer) is int
    assert type(name) is str and type(role) is str
    return _Identity(system, database, name, installer, role)


@dataclass(frozen=True)
class _Admission:
    """控制方合成证据清单，身份和摘要在绑定查询前独立固定。"""

    installation: UUID
    ledger: UUID
    tenant: UUID
    admission: UUID
    generation: int
    previous: UUID | None
    floor: int
    head: bytes

    def document(self) -> dict[str, str | int | None]:
        """返回本代具有固定字段/类型的非秘密 JSON 文档；非法字段在生成数据库参数时拒绝。"""
        fixed = {
            name: sha256(("synthetic B1 " + name).encode()).hexdigest()
            for name in (
                "workspace_scope",
                "database_slot",
                "broker_build_sha",
                "activation_M",
                "db_observation",
                "catalog_sha",
                "defining_receipt",
            )
        }
        return {
            **fixed,
            "profile": _PROFILE,
            "installation_id": str(self.installation),
            "ledger_id": str(self.ledger),
            "tenant_id": str(self.tenant),
            "admission_id": str(self.admission),
            "generation": self.generation,
            "previous_id": None if self.previous is None else str(self.previous),
            "fence_device": 17,
            "fence_inode": 41,
            "schema_version": 1,
            "bitmap": 3,
            "floor_ordinal": self.floor,
            "floor_head": self.head.hex(),
            "defining_ordinal": 3,
        }

    def canonical(self) -> bytes:
        """从部署方字段生成精确无换行 UTF-8；清单的类型、标识或界限不合时拒绝。"""
        ids = [self.installation, self.ledger, self.tenant, self.admission]
        if self.previous is not None:
            ids.append(self.previous)
        _require(all(type(value) is UUID and value.int != 0 for value in ids))
        _require(type(self.generation) is int and 1 <= self.generation <= 2**63 - 1)
        _require(type(self.floor) is int and 3 <= self.floor <= 2**63 - 1)
        _require(type(self.head) is bytes and len(self.head) == 32)
        return json.dumps(self.document(), sort_keys=True, separators=(",", ":")).encode("utf-8")

    def bindings(self) -> dict[str, _Value]:
        """返回固定 DML 的强类型参数并复算本代摘要；不合法清单抛出断言。"""
        canonical = self.canonical()
        doc = self.document()
        values: dict[str, _Value] = dict(doc)
        for key in (
            "workspace_scope",
            "database_slot",
            "broker_build_sha",
            "activation_M",
            "db_observation",
            "catalog_sha",
            "floor_head",
            "defining_receipt",
        ):
            value = doc[key]
            assert isinstance(value, str)
            values[key] = bytes.fromhex(value)
        values.update(
            installation_id=self.installation,
            ledger_id=self.ledger,
            tenant_id=self.tenant,
            admission_id=self.admission,
            previous_id=self.previous,
            bootstrap_sha=sha256(canonical).digest(),
        )
        return values


@dataclass(frozen=True)
class _Key:
    """精确到租户、任务与调用的独立恢复授权键。"""

    tenant: UUID
    job: UUID
    invocation: UUID
    version: int
    intent: bytes

    def bind(self) -> dict[str, _Value]:
        """按函数签名返回五个具名参数，数据库负责拒绝非法输入。"""
        return {
            "tenant": self.tenant,
            "job": self.job,
            "invocation": self.invocation,
            "version": self.version,
            "intent": self.intent,
        }


def _install(conn: Connection, expected: _Identity) -> None:
    """在已开启的安装事务中校验身份和 SQL 字节，安装失败由外部事务回滚。"""
    _require(_identity(conn) == expected)
    content = _ASSET.read_bytes()
    _require(sha256(content).hexdigest() == _ASSET_SHA)
    conn.exec_driver_sql(content.decode("utf-8"), execution_options=issuer.archive._NO_PARAMETERS)


def _create_ledger(conn: Connection, expected: _Identity, manifest: _Admission) -> None:
    """在安装者可写 RC 事务插入并回读单例；已有单例或角色恶化时拒绝。"""
    _require(_identity(conn) == expected)
    row = conn.execute(
        text(f"""
        WITH safe AS (SELECT r.oid,r.rolname FROM pg_roles r WHERE {_ROLE_SHAPE})
        INSERT INTO staged_o20_b1.install_ledger
        SELECT true,:installation_id,:ledger_id,:tenant_id,s.system_identifier,d.oid,d.datname,i.oid,i.rolname,
               relay.oid,relay.rolname,reader.oid,reader.rolname,:workspace_scope,:database_slot,:profile,clock_timestamp()
        FROM pg_control_system() s JOIN pg_database d ON d.datname=current_database()
        JOIN pg_roles i ON i.rolname=session_user
        JOIN safe relay ON relay.rolname='staged_o20_host_relay' JOIN safe reader ON reader.rolname='staged_o20_job_recovery'
        RETURNING installation_id,ledger_id,tenant_id
    """),
        manifest.bindings(),
    ).one()
    _require(row == (manifest.installation, manifest.ledger, manifest.tenant))
    _require(
        conn.execute(text("SELECT installation_id,ledger_id,tenant_id FROM staged_o20_b1.install_ledger")).one() == row
    )


def _lock_ledger(conn: Connection, expected: _Identity, manifest: _Admission) -> int:
    """核安装会话，先锁 ledger，再用新快照核目录、路由和当前双角色。返回 reader OID，失配拒绝。"""
    _require(_identity(conn) == expected)
    _require(conn.execute(_FENCE).scalar_one() is True)
    oid = conn.execute(
        text(f"""
        WITH safe AS (SELECT r.oid,r.rolname FROM pg_roles r WHERE {_ROLE_SHAPE})
        SELECT l.reader_oid::bigint FROM staged_o20_b1.install_ledger l
        JOIN pg_database d ON d.oid=l.database_oid AND d.datname=l.database_name
        JOIN pg_roles i ON (i.oid,i.rolname)=(l.installer_oid,l.installer_name)
        JOIN safe reader ON (reader.oid,reader.rolname)=(l.reader_oid,l.reader_name)
        JOIN safe relay ON (relay.oid,relay.rolname)=(l.relay_oid,l.relay_name)
        WHERE l.singleton AND d.datname=current_database() AND i.rolname=session_user
            AND (SELECT system_identifier FROM pg_control_system())=l.cluster_system_identifier
            AND (l.installation_id,l.ledger_id,l.tenant_id,l.workspace_scope,l.database_slot,l.profile)
               =(:installation_id,:ledger_id,:tenant_id,:workspace_scope,:database_slot,:profile)
    """),
        manifest.bindings(),
    ).scalar_one()
    assert type(oid) is int
    return oid


_TAIL = text("""
    SELECT a.admission_id,a.generation,a.floor_ordinal,a.floor_head,e.reason
    FROM staged_o20_b1.admissions a LEFT JOIN staged_o20_b1.admission_ends e USING(tenant_id,ledger_id,admission_id)
    WHERE a.tenant_id=:tenant_id AND a.ledger_id=:ledger_id
      AND NOT EXISTS (SELECT FROM staged_o20_b1.admissions n WHERE n.ledger_id=a.ledger_id AND n.previous_id=a.admission_id)
""")


def _enroll(
    conn: Connection,
    identity: _Identity,
    admission: _Admission,
    *,
    continuity: tuple[UUID, int, bytes, int, bytes] | None = None,
) -> None:
    """持 ledger 行锁验首代或精确后继并冷核本事务记录；来源或连续性错误时拒绝。"""
    _lock_ledger(conn, identity, admission)
    params = admission.bindings()
    tail = conn.execute(_TAIL, params).one_or_none()
    if tail is None:
        _require(admission.generation == 1 and admission.previous is None)
    else:
        prior, generation, floor, head, reason = tail
        _require(reason in ("REPLACED", "STOPPED") and prior == admission.previous)
        _require(admission.generation == generation + 1 and admission.floor >= floor)
        if admission.floor == floor:
            _require(admission.head == head)
        else:
            # 增长 floor 需要独立部署观察；单一新清单的数字和 head 不足以续接。
            _require(continuity == (admission.ledger, floor, head, admission.floor, admission.head))
    conn.execute(
        text("""
        INSERT INTO staged_o20_b1.admissions
        VALUES (:tenant_id,:ledger_id,:admission_id,:generation,:previous_id,:bootstrap_sha,:broker_build_sha,:activation_M,
                :db_observation,:catalog_sha,:fence_device,:fence_inode,:schema_version,:bitmap,:floor_ordinal,:floor_head,
                :defining_ordinal,:defining_receipt,clock_timestamp())
    """),
        params,
    )
    _require(
        conn.execute(_TAIL, params).one()
        == (admission.admission, admission.generation, admission.floor, admission.head, None)
    )
    stored_digest = conn.execute(
        text("SELECT bootstrap_sha FROM staged_o20_b1.admissions WHERE admission_id=:admission_id"), params
    ).scalar_one()
    _require(stored_digest == sha256(admission.canonical()).digest())


def _end(conn: Connection, identity: _Identity, admission: _Admission, reason: _Reason) -> None:
    """只终止确切的现行尾代并回读原因；重复、尾代不符或无权限时拒绝。"""
    _lock_ledger(conn, identity, admission)
    params = admission.bindings()
    tail = conn.execute(_TAIL, params).one()
    _require(tail == (admission.admission, admission.generation, admission.floor, admission.head, None))
    conn.execute(
        text("""INSERT INTO staged_o20_b1.admission_ends
        VALUES (:tenant_id,:ledger_id,:admission_id,:reason,clock_timestamp())"""),
        {**params, "reason": reason},
    )
    _require(conn.execute(_TAIL, params).one()[-1] == reason)


def _scope(conn: Connection, identity: _Identity, admission: _Admission, key: _Key, *, revoke: bool = False) -> None:
    """由部署方对精确键授予或永久撤销授权；身份、当前源或业务定位不符时拒绝。"""
    reader = _lock_ledger(conn, identity, admission)
    _require(key.tenant == admission.tenant)
    params = {**admission.bindings(), **key.bind(), "reader": reader}
    if revoke:
        conn.execute(
            text(f"""INSERT INTO staged_o20_b1.recovery_revocations
            SELECT tenant_id,ledger_id,reader_oid,job_run_id,invocation_id,invocation_version,intent_sha,clock_timestamp()
            FROM staged_o20_b1.recovery_scopes WHERE {_KEYS}
                =(:tenant,:ledger_id,:reader,:job,:invocation,:version,:intent) RETURNING reader_oid"""),
            params,
        ).one()
        table = "recovery_revocations"
    else:
        _require(
            conn.execute(_TAIL, params).one()
            == (admission.admission, admission.generation, admission.floor, admission.head, None)
        )
        conn.execute(
            text("""SELECT i.invocation_id FROM dayu_platform.agent_research_invocations i
            WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
                 =(:tenant,:job,:invocation,:version,encode(:intent,'hex'),'PRIMARY')"""),
            params,
        ).one()
        conn.execute(
            text("""INSERT INTO staged_o20_b1.recovery_scopes
            VALUES (:tenant,:ledger_id,:reader,:job,:invocation,:version,:intent,:admission_id,clock_timestamp())"""),
            params,
        )
        table = "recovery_scopes"
    actual_reader = conn.execute(
        text(f"""SELECT reader_oid::bigint FROM staged_o20_b1.{table} WHERE {_KEYS}
        =(:tenant,:ledger_id,:reader,:job,:invocation,:version,:intent)"""),
        params,
    ).scalar_one()
    _require(actual_reader == reader)


@dataclass(frozen=True, repr=False)
class _Credential:
    """只在驱动作用域保存合成秘密；测试对象的 repr 不显示值。"""

    value: str


def _provision(conn: Connection, role: str, credential: _Credential) -> None:
    """用真实安装事务的 libpq 客户端生成 SCRAM verifier。出错只报告安全分类。"""
    assert role in (_READER, _RELAY)
    state = "CLIENT"
    try:
        raw = conn.connection.driver_connection
        if not isinstance(raw, PgConnection):
            raise RuntimeError
        with raw.cursor() as cursor:
            cursor.execute("SET LOCAL log_statement='none'")
            cursor.execute("SET LOCAL log_min_duration_statement=-1")
            cursor.execute("SET LOCAL log_min_duration_sample=-1")
            cursor.execute("SET LOCAL log_duration=off")
            cursor.execute("SET LOCAL log_min_error_statement='panic'")
            cursor.execute("SET LOCAL log_parameter_max_length_on_error=0")
            encrypted = raw.pgconn.encrypt_password(credential.value.encode(), role.encode(), b"scram-sha-256")
            if not encrypted.startswith(b"SCRAM-SHA-256$"):
                raise RuntimeError
            cursor.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(encrypted.decode("ascii"))
                )
            )
        return
    except PgError as exc:
        state = exc.sqlstate or "CLIENT"
    except (RuntimeError, ValueError, UnicodeError):
        pass
    finally:
        encrypted = b""
    raise RuntimeError(f"B1_CREDENTIAL_SETUP_FAILURE {state}")


def _login(admin: Engine, role: str, tenant: UUID) -> Engine:
    """给指定专用 LOGIN 设置独立短期凭据；返回逐次真连接引擎，认证诊断去秘密。"""
    credential = _Credential(token_urlsafe(32))
    with admin.begin() as conn:
        _provision(conn, role, credential)

    def connect() -> PgConnection[tuple[_Value, ...]]:
        """建立全新物理连接，无参数；失败只交付安全错误码。"""
        state = "CLIENT"
        try:
            return PgConnection.connect(
                dbname=admin.url.database,
                host=admin.url.host,
                port=str(admin.url.port),
                user=role,
                password=credential.value,
                options=f"-c app.tenant_id={tenant}",
            )
        except PgError as exc:
            state = exc.sqlstate or "CLIENT"
        raise RuntimeError(f"B1_LOGIN_FAILURE {state}")

    address = URL.create(
        "postgresql+psycopg", username=role, host=admin.url.host, port=admin.url.port, database=admin.url.database
    )
    return create_engine(address, creator=connect, poolclass=NullPool, hide_parameters=True, echo=False)


@dataclass(frozen=True)
class _Observation:
    """独立发行后冷读的非秘密登记键和业务读值。"""

    key: _Key
    state: str
    version: int


def _issue_case(admin: Engine, app: Engine, case: issuer._IssueCase) -> _Observation:
    """真实提交指定场景的原发行并核原三表；只返回安全业务键和 Q29 观察值。"""
    before = issuer._read_rows(admin, case)
    store = issuer.jobs.PostgresJobStore(issuer.create_platform_session_factory(app))
    result = store.issue_bound_agent_send_authority(case.scope, case.claim.lease, request=case.request)
    issuer._assert_issue(admin, case, before, result)
    row = issuer._read_rows(admin, case).invocation
    intent, state, version = row["intent_sha256"], row["state"], row["row_version"]
    assert isinstance(intent, str) and isinstance(state, str) and type(version) is int
    return _Observation(
        _Key(
            case.tenant,
            case.claim.job_id,
            case.request.invocation_id,
            case.request.invocation_version,
            bytes.fromhex(intent),
        ),
        state,
        version,
    )


def _archive_pins() -> None:
    """复算本片冻结清单中 90 项源字节；缺件、乱序或摘要不符时抛出断言。"""
    freeze = _ROOT / "docs/reviews/b1-isolated-install-recovery-acl-20261122/source-freeze.json"
    blob = freeze.read_bytes()
    assert sha256(blob).hexdigest() == "57dc538600773a14e7e5ce2fe33bc7f36131235387f199c9eb2ef9716a07b696"
    items = json.loads(blob)["original_archive_assets"]
    assert len(items) == 90
    for number, entry in enumerate(items):
        assert entry["ordinal"] == number and sha256(Path(entry["path"]).read_bytes()).hexdigest() == entry["sha256"]


def _issue_originals(admin: Engine, app: Engine) -> tuple[_Observation, _Observation, _Observation]:
    """按获审前驱建立三个受控原件；只从真实发行/冷读提取可交付的非秘密列。"""
    first = issuer._seed_case(admin, app)
    issuer._install_issuer(admin)
    with admin.begin() as conn:
        assert (
            conn.execute(
                text("SELECT has_function_privilege('dayu_platform_app',:sig,'EXECUTE')"), {"sig": issuer._SIGNATURE}
            ).scalar_one()
            is True
        )
    observed = _issue_case(admin, app, first)
    second = _issue_case(admin, app, _second_case(admin, app, first))
    foreign = _issue_case(admin, app, issuer._seed_case(admin, app))
    assert observed.key.tenant == second.key.tenant != foreign.key.tenant and observed.key.job != second.key.job
    return observed, second, foreign


def _prepare_issuance(admin: Engine, app: Engine) -> tuple[_Observation, _Observation, _Observation]:
    """只在内层处理真实 JobClaim；原夹具错误按类型与 SQLSTATE 报告，防止测试输出原 token。"""
    try:
        return _issue_originals(admin, app)
    except Exception as exc:
        frames = extract_tb(exc.__traceback__)
        failure = " ".join([type(exc).__name__, *(f"{Path(frame.filename).name}:{frame.lineno}" for frame in frames)])
        if isinstance(exc, DBAPIError) and isinstance(exc.orig, PgError):
            failure += f" {exc.orig.sqlstate}"
    raise AssertionError(f"B1_ORIGINAL_ISSUANCE_FAILURE {failure}")


@dataclass(frozen=True)
class _Installed:
    """单例隔离库的管理身份和两个实际非特权 LOGIN；不携带 DSN。"""

    admin: Engine
    reader: Engine
    relay: Engine
    identity: _Identity
    original: _Admission
    observed: _Observation
    foreign: _Observation
    other: _Observation


@dataclass(frozen=True)
class _RegisteredLedger:
    """原发行已经冷读、B1 单例已提交、尚无 admission 的隔离库。"""

    admin: Engine
    identity: _Identity
    first: _Admission
    observed: _Observation
    other: _Observation
    foreign: _Observation


@pytest.fixture()
def registered_ledger(shadow_v6_candidate_pg: tuple[Engine, Engine], tmp_path: Path) -> _RegisteredLedger:
    """装配独占原发行和 B1 单例 ledger，返回干净首代起点，目录或来源失配时失败。"""
    _archive_pins()
    admin, app = shadow_v6_candidate_pg
    issuer._install_predecessors(admin)
    observed, other, foreign = _prepare_issuance(admin, app)
    protected = issuer._catalog(admin)
    with admin.begin() as conn:
        identity = _identity(conn)
        original_catalog = _cold_catalog(conn)
    (tmp_path / "pre-install-catalog.json").write_text(json.dumps(original_catalog, ensure_ascii=False))
    with admin.begin() as conn:
        _install(conn, identity)
    assert issuer._catalog(admin) == protected
    with pytest.raises(DBAPIError) as rejected, app.begin() as app_conn:
        _read(app_conn, observed.key, True)
    assert _diagnosis(rejected.value)[0] == "42501"
    with admin.begin() as conn:
        after = _cold_catalog(conn)
        assert _identity(conn) == identity
    (tmp_path / "post-install-catalog.json").write_text(json.dumps(after, ensure_ascii=False))
    _archive_pins()
    first = _Admission(
        uuid4(), uuid4(), observed.key.tenant, uuid4(), 1, None, 3, sha256(b"synthetic B1 floor 3").digest()
    )
    (tmp_path / "admission-manifest.json").write_bytes(first.canonical())
    (tmp_path / "scope-manifest.json").write_text(
        json.dumps(
            {
                "profile": _PROFILE,
                "tenant": str(observed.key.tenant),
                "job": str(observed.key.job),
                "invocation": str(observed.key.invocation),
                "version": observed.key.version,
                "intent": observed.key.intent.hex(),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    with admin.begin() as conn:
        _create_ledger(conn, identity, first)
    return _RegisteredLedger(admin, identity, first, observed, other, foreign)


@pytest.fixture()
def installed(registered_ledger: _RegisteredLedger) -> Iterator[_Installed]:
    """提交首代、scope 并启用两个真实登录；目录、身份或认证失败时结束。"""
    b = registered_ledger
    admin, identity, first = b.admin, b.identity, b.first
    observed, other, foreign = b.observed, b.other, b.foreign
    with admin.begin() as conn:
        _enroll(conn, identity, first)
    with admin.begin() as conn:
        _scope(conn, identity, first, observed.key)
    reader = _login(admin, _READER, first.tenant)
    try:
        relay = _login(admin, _RELAY, first.tenant)
        try:
            yield _Installed(admin, reader, relay, identity, first, observed, foreign, other)
        finally:
            relay.dispose()
    finally:
        reader.dispose()


def _read(conn: Connection, key: _Key, lock: bool) -> tuple[_Value, ...]:
    """在调用方已开启的事务中执行唯一 B1 入口，返回唯一登记行；拒绝时透传诊断。"""
    result = conn.execute(_READ_SQL[lock], key.bind())
    assert tuple(result.keys()) == _RETURN
    return tuple(result.one())


def _expected(b: _Installed, *, ended: bool = False) -> tuple[_Value, ...]:
    """从独立发行真值与授权清单生成期望列；不接触读取体。"""
    row, src = b.observed, b.original
    k = row.key
    return (
        src.installation,
        src.ledger,
        src.admission,
        src.generation,
        ended,
        k.tenant,
        k.job,
        k.invocation,
        k.version,
        k.intent,
        row.state,
        row.version,
    )


@contextmanager
def _reader_tx(engine: Engine, lock: bool) -> Iterator[Connection]:
    """开 RC 可写或 RR 只读真事务。结束时提交，异常回滚并关闭物理连接。"""
    mode = "READ COMMITTED" if lock else "REPEATABLE READ"
    with engine.connect().execution_options(isolation_level=mode) as conn, conn.begin():
        if not lock:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        yield conn


def _diagnosis(exc: DBAPIError) -> tuple[str, str]:
    """提取原数据库的 SQLSTATE 与安全主消息，缺失时失败。"""
    cause = exc.orig
    assert isinstance(cause, PgError)
    state, message = cause.sqlstate, cause.diag.message_primary
    assert isinstance(state, str) and isinstance(message, str)
    return state, message


def _expect_denial(engine: Engine, key: _Key, lock: bool, state: str, message: str) -> None:
    """让实际登录以新事务发起读取，核精确拒绝诊断，无结果则回滚。"""
    with pytest.raises(DBAPIError) as caught, _reader_tx(engine, lock) as conn:
        _read(conn, key, lock)
    assert _diagnosis(caught.value) == (state, message)


def _snapshot(b: _Installed) -> dict[str, tuple[str, ...]]:
    """冷取五表及原账本、经济与调用关系的全部逻辑行摘要；拒绝泄漏原 token/DSN。"""
    relations = [f"staged_o20_b1.{n}" for n in _TABLES] + list(
        dict.fromkeys(f"dayu_platform.{n}" for n in (*issuer._PROTECTED_TABLES, *issuer._ISSUE_TABLES))
    )
    with b.admin.connect().execution_options(isolation_level="REPEATABLE READ") as conn, conn.begin():
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        return {
            name: tuple(
                conn.exec_driver_sql(
                    f"SELECT encode(sha256(convert_to(row_to_json(r)::text,'UTF8')),'hex') FROM {name} r ORDER BY 1"
                ).scalars()
            )
            for name in relations
        }


def test_registration_acl_and_recovery(installed: _Installed, tmp_path: Path) -> None:
    """核真实登录、五字段授权、目录和固定行为。任一接受错误数据或原关系产生写入即失败。"""
    b = installed
    before = _snapshot(b)
    k = b.observed.key
    with b.reader.connect() as reader, b.relay.connect() as relay:
        meta = "SELECT session_user,current_user,pg_backend_pid(),current_database(),session_user::regrole::oid"
        reader_meta, relay_meta = reader.exec_driver_sql(meta).one(), relay.exec_driver_sql(meta).one()
        assert reader_meta[:2] == (_READER, _READER) and relay_meta[:2] == (_RELAY, _RELAY)
        assert reader_meta[2] != relay_meta[2] and reader_meta[3] == relay_meta[3] == b.identity.database_name
        assert reader_meta[4] != relay_meta[4]
        (tmp_path / "native-login-evidence.json").write_text(
            json.dumps({"reader": list(reader_meta), "relay": list(relay_meta)})
        )
    for lock in (True, False):
        with _reader_tx(b.reader, lock) as conn:
            assert _read(conn, k, lock) == _expected(b)
            tx = conn.exec_driver_sql(
                "SELECT current_setting('transaction_isolation'),current_setting('transaction_read_only')"
            ).one()
            assert tx == (("read committed", "off") if lock else ("repeatable read", "on"))
        for denied in (
            replace(k, job=uuid4()),
            replace(k, invocation=uuid4()),
            replace(k, version=k.version + 1),
            replace(k, intent=sha256(k.intent).digest()),
            b.foreign.key,
            b.other.key,
        ):
            _expect_denial(b.reader, denied, lock, "42501", "B1_SCOPE_DENIED")
        for bad in (replace(k, tenant=UUID(int=0)), replace(k, version=0), replace(k, intent=b"")):
            _expect_denial(b.reader, bad, lock, "22023", "B1_INPUT_INVALID")
        with pytest.raises(DBAPIError) as caught, _reader_tx(b.reader, not lock) as conn:
            _read(conn, k, lock)
        assert _diagnosis(caught.value) == ("25001", "B1_TX_MODE")
    for setup in (
        "SET LOCAL app.tenant_id='invalid'",
        "SET LOCAL ROLE staged_o20_job_recovery",
        "CREATE TEMP TABLE b1_observed_temp (id integer)",
    ):
        with pytest.raises(DBAPIError) as caught, _reader_tx(b.reader, True) as conn:
            conn.exec_driver_sql(setup)
            _read(conn, k, True)
        assert _diagnosis(caught.value) == ("42501", "B1_SCOPE_DENIED")
    assert _snapshot(b) == before


def test_effective_access_and_immutability(installed: _Installed) -> None:
    """逐条核有效对象权限、约束和 RLS；实际表修改及私有函数调用须遭对应拒绝。"""
    b = installed
    before = _snapshot(b)
    with b.admin.begin() as conn:
        facts = conn.execute(
            text("""
            SELECT c.relname,c.relowner::bigint,c.relrowsecurity,c.relforcerowsecurity,
                   (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal AND t.tgenabled='A'
                    AND t.tgname IN ('deny_change','deny_truncate')),
                   has_table_privilege(:owner,c.oid,'SELECT'),has_table_privilege(:owner,c.oid,'UPDATE'),
                   has_any_column_privilege(:owner,c.oid,'UPDATE'),
                   (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid)
            FROM pg_class c WHERE c.relnamespace='staged_o20_b1'::regnamespace AND c.relkind='r'
        """),
            {"owner": _OWNER},
        ).all()
        assert {row[0] for row in facts} == set(_TABLES)
        for name, owner, rls, force, triggers, select, update, column_update, policies in facts:
            assert (owner, rls, force, triggers, select, update, column_update, policies) == (
                b.identity.installer,
                True,
                True,
                2,
                True,
                False,
                name == "install_ledger",
                1 + int(name == "install_ledger"),
            )
        rels = conn.exec_driver_sql("""
            SELECT pg_get_constraintdef(c.oid),c.convalidated,c.condeferrable,c.confdeltype,c.confupdtype,c.confmatchtype
            FROM pg_constraint c WHERE c.connamespace='staged_o20_b1'::regnamespace AND c.contype='f'
        """).all()
        assert len(rels) == 5
        for definition, valid, deferred, delete, update, match in rels:
            assert (valid, deferred, delete, update, match) == (
                True,
                False,
                "r",
                "r",
                "s" if "previous_id" in definition else "f",
            )
        assert (
            conn.exec_driver_sql("""
            SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid
            WHERE c.relnamespace='staged_o20_b1'::regnamespace AND i.indisunique AND i.indisvalid
              AND i.indnullsnotdistinct
        """).scalar_one()
            == 1
        )
        for role in (_READER, _RELAY, "dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor"):
            assert conn.execute(
                text("SELECT has_schema_privilege(:r,'staged_o20_b1','USAGE')"), {"r": role}
            ).scalar_one() is (role == _READER)
            for table in _TABLES:
                assert (
                    conn.execute(
                        text("""SELECT has_table_privilege(:r,:t,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                    OR has_any_column_privilege(:r,:t,'SELECT,UPDATE,INSERT,REFERENCES')"""),
                        {"r": role, "t": f"{_SCHEMA}.{table}"},
                    ).scalar_one()
                    is False
                )
            for name in (
                "lock_recovery_registration_v1",
                "snapshot_recovery_registration_v1",
                "_read_registration_v1",
                "reject_change_v1",
            ):
                sig = f"{_SCHEMA}.{name}({_ARGS if name != 'reject_change_v1' else ''})"
                assert conn.execute(
                    text("SELECT has_function_privilege(:r,:s,'EXECUTE')"), {"r": role, "s": sig}
                ).scalar_one() is (role == _READER and name[0] in "ls")
        defaults = conn.exec_driver_sql("""SELECT d.datacl::text,
            has_database_privilege('staged_o20_host_relay',d.oid,'CONNECT'),
            has_database_privilege('staged_o20_job_recovery',d.oid,'TEMPORARY'),
            EXISTS(SELECT FROM aclexplode(COALESCE(d.datacl,acldefault('d',d.datdba))) a WHERE a.grantee=0)
            FROM pg_database d WHERE d.datname=current_database()""").one()
        assert defaults[1] is True
        public = conn.exec_driver_sql("""SELECT p.proname,p.prosecdef,p.provolatile::text,p.proparallel::text,p.proconfig,
            (SELECT count(*) FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0),
            p.proowner::regrole::text
            FROM pg_proc p WHERE p.pronamespace='staged_o20_b1'::regnamespace""").all()
        assert len(public) == 4
        for name, definer, volatility, parallel, config, count, owner in public:
            assert count == 0
            if name == "reject_change_v1":
                assert (definer, owner) == (False, b.identity.installer_name)
            else:
                assert (definer, volatility, parallel, config, owner) == (
                    not name.startswith("_"),
                    "v" if name.startswith("lock") else "s",
                    "u",
                    ["search_path=pg_catalog, dayu_platform", "row_security=on"],
                    _OWNER,
                )
    for eng in (b.reader, b.relay):
        for stmt in (
            "SELECT dayu_platform.issue_bound_agent_send_authority_v1(NULL::uuid,NULL::uuid,NULL::uuid,NULL::bigint,"
            "NULL::text,NULL::integer,NULL::uuid,NULL::text,NULL::uuid,NULL::bigint,NULL::text,NULL::text,NULL::bigint,NULL::text)",
            "CREATE TABLE staged_o20_b1.b1_denied_fixture_column (n integer)",
            "SELECT * FROM staged_o20_b1.install_ledger",
            "INSERT INTO staged_o20_b1.install_ledger DEFAULT VALUES",
            "UPDATE staged_o20_b1.install_ledger SET singleton=true",
            "DELETE FROM staged_o20_b1.install_ledger",
            "TRUNCATE staged_o20_b1.recovery_revocations",
            f"SELECT * FROM staged_o20_b1._read_registration_v1{_CALL}",
            "UPDATE dayu_platform.agent_research_invocations SET row_version=row_version WHERE false",
        ):
            with pytest.raises(DBAPIError) as caught, eng.begin() as conn:
                conn.execute(text(stmt), b.observed.key.bind())
            assert _diagnosis(caught.value)[0] == "42501"
    with pytest.raises(DBAPIError) as caught, b.relay.begin() as conn:
        _read(conn, b.observed.key, True)
    assert _diagnosis(caught.value)[0] == "42501"
    # reader 有 schema USAGE，未知消费函数由 PG 实际报告 undefined_function。
    with pytest.raises(DBAPIError) as missing, b.reader.begin() as conn:
        conn.exec_driver_sql("SELECT staged_o20_b1.consume_dispatch_v1()")
    assert _diagnosis(missing.value)[0] == "42883"
    for stmt in (
        "UPDATE staged_o20_b1.install_ledger SET singleton=singleton",
        "DELETE FROM staged_o20_b1.recovery_scopes",
        "TRUNCATE staged_o20_b1.recovery_revocations",
    ):
        with pytest.raises(DBAPIError) as caught, b.admin.begin() as conn:
            conn.exec_driver_sql(stmt)
        assert _diagnosis(caught.value) == ("55000", "B1_IMMUTABLE")
    assert _snapshot(b) == before


def test_admission_lineage_and_revocation(installed: _Installed) -> None:
    """覆盖结束后历史读、授权永久撤销、连续性和失败轮换原子性。预期外结果即失败。"""
    b = installed
    a, key = b.original, b.observed.key
    valid = replace(a, previous=a.admission, admission=uuid4(), generation=2)
    # 同租户另一个真实 job 得到独立 grant，不随第一个 job 撤销。
    with b.admin.begin() as conn:
        _scope(conn, b.identity, a, b.other.key)
    for bad in (
        replace(valid, head=sha256(b"other head").digest()),
        replace(valid, generation=3),
        replace(valid, previous=uuid4()),
        replace(valid, admission=a.admission),
    ):
        with pytest.raises((_ControlRefused, DBAPIError)), b.admin.begin() as conn:
            _end(conn, b.identity, a, "REPLACED")
            _enroll(conn, b.identity, bad)
        with _reader_tx(b.reader, True) as conn:
            assert _read(conn, key, True) == _expected(b)
    with b.admin.begin() as conn:
        _end(conn, b.identity, a, "REPLACED")
        _enroll(conn, b.identity, valid)
    with _reader_tx(b.reader, False) as old:
        assert _read(old, key, False) == _expected(b, ended=True)
        with b.admin.begin() as conn:
            _scope(conn, b.identity, a, key, revoke=True)
        assert _read(old, key, False) == _expected(b, ended=True)
        _expect_denial(b.reader, key, False, "42501", "B1_SCOPE_DENIED")
    _expect_denial(b.reader, key, True, "42501", "B1_SCOPE_DENIED")
    with _reader_tx(b.reader, True) as conn:
        assert _read(conn, b.other.key, True)[-2:] == (b.other.state, b.other.version)
    with pytest.raises(DBAPIError), b.admin.begin() as conn:
        _scope(conn, b.identity, valid, key)
    with b.admin.begin() as conn:
        _end(conn, b.identity, valid, "CONTINUITY_LOST")
    with pytest.raises(_ControlRefused), b.admin.begin() as conn:
        _enroll(conn, b.identity, replace(valid, admission=uuid4(), generation=3, previous=valid.admission))


def _wait_for_block(admin: Engine, blocker: int, waiter: int, pending: Future[tuple[str, str] | None]) -> None:
    """第三个物理 backend 确认指定真实 PID 阻塞关系；提前结束或超界均为失败。"""
    until = monotonic() + 8
    with admin.connect() as observer:
        assert observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() not in (blocker, waiter)
        while not observer.execute(
            text("SELECT :blocker=ANY(pg_blocking_pids(:waiter))"), {"blocker": blocker, "waiter": waiter}
        ).scalar_one():
            assert not pending.done() and monotonic() < until
            sleep(0.02)


_OWNED_LOCKS = {
    "ledger": "SELECT singleton FROM staged_o20_b1.install_ledger WHERE singleton",
    "job": "SELECT j.id FROM dayu_platform.job_runs j WHERE (j.tenant_id,j.id)=(:tenant,:job)",
    "account": """SELECT a.budget_account_id FROM dayu_platform.model_budget_accounts a
        JOIN dayu_platform.agent_research_invocations i USING(tenant_id,budget_account_id,budget_account_version,
              period_start,period_end,currency,budget_policy_sha256)
        WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256)
              =(:tenant,:job,:invocation,:version,encode(:intent,'hex'))""",
    "reservation": """SELECT r.reservation_id FROM dayu_platform.model_budget_reservations r
        JOIN dayu_platform.agent_research_invocations i USING(tenant_id,reservation_id,reservation_fingerprint)
        WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256)
              =(:tenant,:job,:invocation,:version,encode(:intent,'hex'))""",
    "invocation": """SELECT i.invocation_id FROM dayu_platform.agent_research_invocations i
        WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256)
               =(:tenant,:job,:invocation,:version,encode(:intent,'hex'))""",
}
_LOCK_ALIAS = {"ledger": "", "job": " OF j", "account": " OF a", "reservation": " OF r", "invocation": " OF i"}


def _reader_while_blocked(b: _Installed, pids: Queue[int], timer: str) -> tuple[str, str] | None:
    """经真正 recovery LOGIN 读取，返回已回滚的错误诊断或成功；PID 在开始读取前发布。"""
    try:
        with _reader_tx(b.reader, True) as conn:
            conn.exec_driver_sql("SET LOCAL statement_timeout='12s'")
            conn.exec_driver_sql("SET LOCAL lock_timeout='0'")
            if timer == "lock":
                conn.exec_driver_sql("SET LOCAL lock_timeout='3s'")
            elif timer == "cancel":
                conn.exec_driver_sql("SET LOCAL statement_timeout='3s'")
            pids.put(conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one())
            assert _read(conn, b.observed.key, True) == _expected(b)
    except DBAPIError as exc:
        return _diagnosis(exc)
    return None


def test_distinct_lock_and_cancel_diagnostics(installed: _Installed, tmp_path: Path) -> None:
    """区分 ledger、原 reconcile 内部及其后各锁与取消；核实零交付、回滚/释放和业务前后像。"""
    b = installed
    for target, timer in [(target, "lock") for target in _OWNED_LOCKS] + [
        (target, "cancel") for target in ("ledger", "job", "account")
    ]:
        before = _snapshot(b)
        stmt = _OWNED_LOCKS[target] + " FOR UPDATE" + _LOCK_ALIAS[target]
        with ThreadPoolExecutor(max_workers=1) as pool, b.admin.begin() as blocker:
            blocker_pid = blocker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            blocker.execute(text(stmt), b.observed.key.bind()).one()
            pids: Queue[int] = Queue()
            future = pool.submit(_reader_while_blocked, b, pids, timer)
            waiter_pid = pids.get(timeout=8)
            _wait_for_block(b.admin, blocker_pid, waiter_pid, future)
            seen = future.result(timeout=9)
            assert seen is not None
            if timer == "lock" and target == "job":
                assert seen == ("P0001", "JOB_REPOSITORY_FAILURE")
            else:
                assert seen[0] == ("57014" if timer == "cancel" else "55P03") and seen[1]
                assert not seen[1].startswith("B1_")
        with b.admin.begin() as probe:
            probe.execute(text(stmt + " NOWAIT"), b.observed.key.bind()).one()
        assert _snapshot(b) == before


def _revoke_locked(b: _Installed, pids: Queue[int]) -> tuple[str, str] | None:
    """使用独立安装连接撤销真实 scope，发布等待 PID；成功提交或传播原错误。"""
    with b.admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL lock_timeout='10s'")
        pids.put(conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one())
        _scope(conn, b.identity, b.original, b.observed.key, revoke=True)
    return None


@pytest.mark.parametrize("reader_first", [True, False])
def test_revocation_lock_order(installed: _Installed, reader_first: bool) -> None:
    """验证撤销与 RC reader 两种锁顺序；持锁、提交可见性或释放失配时失败。"""
    b = installed
    pids: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        if reader_first:
            with _reader_tx(b.reader, True) as first:
                assert _read(first, b.observed.key, True) == _expected(b)
                owner = first.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                future = pool.submit(_revoke_locked, b, pids)
                _wait_for_block(b.admin, owner, pids.get(timeout=8), future)
            assert future.result(timeout=8) is None
        else:
            with b.admin.begin() as first:
                _scope(first, b.identity, b.original, b.observed.key, revoke=True)
                owner = first.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                future = pool.submit(_reader_while_blocked, b, pids, "release")
                _wait_for_block(b.admin, owner, pids.get(timeout=8), future)
            assert future.result(timeout=8) == ("42501", "B1_SCOPE_DENIED")
    _expect_denial(b.reader, b.observed.key, True, "42501", "B1_SCOPE_DENIED")


def _next_writer(admin: Engine, identity: _Identity, candidate: _Admission, pids: Queue[int]) -> tuple[str, str] | None:
    """向同一安装尾提交候选；先行事务获胜时返回明确的现行尾冲突，其他错误原样传播。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL lock_timeout='10s'")
        pids.put(conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one())
        try:
            _enroll(conn, identity, candidate)
        except _ControlRefused:
            tail = conn.execute(_TAIL, candidate.bindings()).one()
            assert tail[0] != candidate.admission and tail[1] == candidate.generation
            return "B1_FIXTURE", "ADMISSION_TAIL_CONFLICT"
    return None


def test_concurrent_next_admission(installed: _Installed) -> None:
    """让两个真实部署事务竞争同一后继；观察到实际等待后只允许一个有效尾。"""
    b = installed
    a = b.original
    winner = replace(a, admission=uuid4(), previous=a.admission, generation=2)
    loser = replace(winner, admission=uuid4())
    pids: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with b.admin.begin() as conn:
            owner = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            _end(conn, b.identity, a, "REPLACED")
            _enroll(conn, b.identity, winner)
            future = pool.submit(_next_writer, b.admin, b.identity, loser, pids)
            _wait_for_block(b.admin, owner, pids.get(timeout=8), future)
        assert future.result(timeout=8) == ("B1_FIXTURE", "ADMISSION_TAIL_CONFLICT")
    with b.admin.begin() as cold:
        assert cold.execute(_TAIL, a.bindings()).one()[0] == winner.admission
        assert cold.exec_driver_sql("SELECT count(*) FROM staged_o20_b1.admissions").scalar_one() == 2


def test_scoped_missing_parent_and_denial_priority(installed: _Installed) -> None:
    """以部署方隔离负例造已授权但不存在的 Q29；区分授权拒绝和来源错误并核零写。"""
    b = installed
    orphan = replace(b.observed.key, job=uuid4(), invocation=uuid4())
    with b.admin.begin() as conn:
        reader = _lock_ledger(conn, b.identity, b.original)
        # 此测试的安装超管直接构造独立孤儿；真正 grant_scope 会先核原 Q29。
        conn.execute(
            text("""INSERT INTO staged_o20_b1.recovery_scopes
            VALUES (:tenant,:ledger,:reader,:job,:invocation,:version,:intent,:source,clock_timestamp())"""),
            {**orphan.bind(), "ledger": b.original.ledger, "reader": reader, "source": b.original.admission},
        )
    before = _snapshot(b)
    for lock in (True, False):
        _expect_denial(b.reader, orphan, lock, "55000", "B1_SOURCE_INTEGRITY")
        _expect_denial(b.reader, replace(orphan, version=orphan.version + 1), lock, "42501", "B1_SCOPE_DENIED")
    assert _snapshot(b) == before


def _second_case(admin: Engine, app: Engine, original: issuer._IssueCase) -> issuer._IssueCase:
    """在同一租户的独立单元上真实领取并绑定第二个 PRIMARY；父键或预算原写失败时中止。"""
    with admin.begin() as conn:
        issuer.b1._set_tenant(conn, original.tenant)
        portfolio = dict(
            conn.execute(
                text("""SELECT * FROM dayu_platform.shadow_portfolios
            WHERE tenant_id=:tenant"""),
                {"tenant": original.tenant},
            )
            .mappings()
            .one()
        )
        lot = dict(
            conn.execute(
                text("""SELECT * FROM dayu_platform.shadow_position_lots
            WHERE tenant_id=:tenant"""),
                {"tenant": original.tenant},
            )
            .mappings()
            .one()
        )
        unit, _ = issuer.physical._unit_scope(conn, portfolio, lot)
        issuer.phase._set_batch_phase(conn, unit, "FROZEN")
    scope, claim = issuer.enqueue_research_claim(admin, app, unit, run_name="second-controlled")
    arc = issuer.reserve_research_claim(app, scope, claim)
    with admin.begin() as conn:
        issuer.b1._set_tenant(conn, original.tenant)
        invocation = issuer.seed_bound_research_invocation(conn, unit, arc, guarded_hold=True)
        issuer.writers._record_initial_hold(conn, invocation)
        conn.execute(
            text("""INSERT INTO dayu_platform.agent_research_invocation_events
            VALUES (:tenant_id,:invocation_id,:invocation_version,:intent_sha256,0,'BOUND',:event_bytes,
                    encode(sha256(CAST(:event_bytes AS bytea)),'hex'),:created_at)"""),
            {**invocation, "event_bytes": issuer._BOUND},
        )
    correlation, run = arc["id"], arc["reserved_host_run_id"]
    inv, version, sink, binding = (
        invocation[name] for name in ("invocation_id", "invocation_version", "sink_key_sha256", "binding_fingerprint")
    )
    assert isinstance(correlation, UUID) and isinstance(run, str) and isinstance(inv, UUID) and type(version) is int
    assert isinstance(sink, str) and isinstance(binding, str)
    request = replace(
        original.request,
        correlation_id=correlation,
        reserved_host_run_id=run,
        invocation_id=inv,
        invocation_version=version,
        sink_key_sha256=sink,
        binding_fingerprint=binding,
    )
    return issuer._IssueCase(original.tenant, scope, claim, unit, arc, invocation, request)


def _cold_catalog(conn: Connection) -> dict[str, list[list[str]]]:
    """在当前数据库读取公共目录中无秘密的原对象和 B1 身份、权限、约束/索引/策略。"""
    queries = {
        "database": """SELECT d.oid,d.datname,r.oid,r.rolname,s.system_identifier,d.datacl::text
            FROM pg_database d,pg_roles r,pg_control_system() s WHERE d.datname=current_database() AND r.rolname=session_user""",
        "roles": """SELECT oid,rolname,rolcanlogin,rolinherit,rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls
            FROM pg_roles WHERE rolname IN ('staged_o20_host_relay','staged_o20_job_recovery','dayu_platform_app',
              'dayu_platform_audit','dayu_platform_system_executor','dayu_platform_function_owner') ORDER BY oid""",
        "members": "SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY 1,2,3",
        "functions": """SELECT n.nspname,p.oid,p.oid::regprocedure,p.proowner,p.prosecdef,p.provolatile,p.proparallel,p.proconfig,
            encode(sha256(convert_to(p.prosrc,'UTF8')),'hex'),x.grantor,x.grantee,x.privilege_type,x.is_grantable
            FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) x
            WHERE n.nspname='staged_o20_b1' OR (n.nspname='dayu_platform' AND p.proname IN
                ('issue_bound_agent_send_authority_v1','close_staged_no_send_authority_v1','reconcile_agent_run_correlation_v2',
                 '_assert_staged_o20_no_send_guards_v1','guard_q029_storage_v1','guard_q030_storage_v1'))
            ORDER BY 1,2,10,11,12""",
        "tables": """SELECT c.oid,c.relname,c.relowner,c.relrowsecurity,c.relforcerowsecurity,x.grantor,x.grantee,x.privilege_type,x.is_grantable
            FROM pg_class c CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) x
            WHERE c.relnamespace=to_regnamespace('staged_o20_b1') AND c.relkind='r' ORDER BY 1,6,7,8""",
        "guard": """SELECT t.tgrelid,t.oid,t.tgname,t.tgenabled,t.tgfoid,pg_get_triggerdef(t.oid)
            FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE NOT t.tgisinternal AND
            (c.relnamespace=to_regnamespace('staged_o20_b1') OR (c.relnamespace='dayu_platform'::regnamespace AND c.relname IN
            ('agent_research_invocations','agent_research_invocation_events','agent_run_correlations'))) ORDER BY 1,2""",
        "policies": """SELECT c.oid,p.polname,p.polcmd,p.polroles,pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)
            FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid WHERE c.relnamespace=to_regnamespace('staged_o20_b1')
            OR (c.relnamespace='dayu_platform'::regnamespace AND p.polname='f0_parent_owner_lock_only_v1') ORDER BY 1,2""",
        "constraints": """SELECT oid,conrelid,conname,convalidated,condeferrable,pg_get_constraintdef(oid)
            FROM pg_constraint WHERE connamespace=to_regnamespace('staged_o20_b1') ORDER BY 1""",
        "indexes": """SELECT i.indexrelid,i.indisvalid,i.indisunique,i.indnullsnotdistinct,pg_get_indexdef(i.indexrelid)
            FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid WHERE c.relnamespace=to_regnamespace('staged_o20_b1') ORDER BY 1""",
        "original_lock_privileges": """SELECT c.oid,a.attname,has_column_privilege('dayu_platform_function_owner',c.oid,a.attname,'SELECT'),
            has_column_privilege('dayu_platform_function_owner',c.oid,a.attname,'UPDATE'),
            has_table_privilege('dayu_platform_function_owner',c.oid,'UPDATE')
            FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid WHERE a.attnum>0 AND NOT a.attisdropped
              AND c.relnamespace='dayu_platform'::regnamespace AND c.relname IN
               ('organizations','job_runs','job_attempts','job_leases','agent_run_correlations','model_budget_accounts',
                'model_budget_reservations','agent_research_invocations') ORDER BY c.oid,a.attnum""",
    }
    return {
        name: [[str(value) for value in row] for row in conn.exec_driver_sql(stmt)] for name, stmt in queries.items()
    }


def _verify_absent(admin: Engine) -> None:
    """冷连接核同一失败安装事务的两角色与 schema 均缺席；若遗留对象即失败。"""
    with admin.begin() as conn:
        assert conn.exec_driver_sql("""SELECT to_regrole('staged_o20_host_relay'),to_regrole('staged_o20_job_recovery'),
            to_regnamespace('staged_o20_b1')""").one() == (None, None, None)


def test_b1_install_denials_and_ddl_rollback(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """在新专属集群验证目录前置拒绝及安装中途两处 DDL 错误整笔回滚。"""
    admin, app = shadow_v6_candidate_pg
    _archive_pins()
    issuer._install_predecessors(admin)
    _prepare_issuance(admin, app)
    with admin.begin() as conn:
        identity = _identity(conn)
    for setup in (
        "CREATE ROLE staged_o20_host_relay NOLOGIN",
        "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO dayu_platform_audit",
        "ALTER TABLE dayu_platform.agent_research_invocations DISABLE TRIGGER tr_q029_storage_v1",
    ):
        with pytest.raises(DBAPIError) as caught, admin.begin() as conn:
            conn.exec_driver_sql(setup)
            _install(conn, identity)
        assert _diagnosis(caught.value) == ("55000", "B1_INSTALL_PREDECESSOR_INVALID")
        _verify_absent(admin)
    # 新建固定负例仅在此事务中存在；DDL 错误回滚后，原 guards 仍生效。
    for tag in ("CREATE TABLE", "GRANT"):
        with pytest.raises(DBAPIError) as caught, admin.begin() as conn:
            conn.exec_driver_sql("""CREATE FUNCTION public.b1_install_fault_test() RETURNS event_trigger
                LANGUAGE plpgsql SET search_path=pg_catalog AS $$
                BEGIN
                    IF to_regrole('staged_o20_host_relay') IS NOT NULL AND to_regrole('staged_o20_job_recovery') IS NOT NULL THEN
                        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='B1_TEST_DDL_STOP';
                    END IF;
                END; $$""")
            conn.exec_driver_sql(f"""CREATE EVENT TRIGGER b1_abort_install ON ddl_command_start WHEN TAG IN ('{tag}')
                EXECUTE FUNCTION public.b1_install_fault_test()""")
            _install(conn, identity)
        assert _diagnosis(caught.value) == ("P0001", "B1_TEST_DDL_STOP")
        _verify_absent(admin)
    foreign_name = f"b1_foreign_fixture_{uuid4().hex}"
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as host:
        host.exec_driver_sql(f'CREATE DATABASE "{foreign_name}"')
    foreign_db = create_engine(admin.url.set(database=foreign_name), poolclass=NullPool, hide_parameters=True)
    try:
        with pytest.raises(_ControlRefused), foreign_db.begin() as conn:
            other = _identity(conn)
            assert other.system == identity.system and other.database != identity.database
            _install(conn, identity)
        _verify_absent(foreign_db)
    finally:
        foreign_db.dispose()
    _verify_absent(admin)


def test_recreated_reader_oid_is_denied(installed: _Installed) -> None:
    """在专库真实更名并重新建立同名登录；只有原 OID 保有可靠身份，旧登记必须拒绝。"""
    b = installed
    with b.admin.begin() as conn:
        old = conn.exec_driver_sql("SELECT reader_oid::bigint FROM staged_o20_b1.install_ledger").scalar_one()
        conn.exec_driver_sql("ALTER ROLE staged_o20_job_recovery RENAME TO b1_superseded_recovery")
        conn.exec_driver_sql("""CREATE ROLE staged_o20_job_recovery LOGIN NOINHERIT NOSUPERUSER
            NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD NULL""")
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA staged_o20_b1 TO staged_o20_job_recovery")
        for name in ("lock_recovery_registration_v1", "snapshot_recovery_registration_v1"):
            conn.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION staged_o20_b1.{name}({_ARGS}) TO staged_o20_job_recovery")
        new = conn.exec_driver_sql("SELECT 'staged_o20_job_recovery'::regrole::oid::bigint").scalar_one()
        assert new != old
    replacement = _login(b.admin, _READER, b.original.tenant)
    try:
        with replacement.begin() as conn:
            assert conn.exec_driver_sql("SELECT session_user::regrole::oid::bigint").scalar_one() == new
        for lock in (True, False):
            _expect_denial(replacement, b.observed.key, lock, "42501", "B1_SCOPE_DENIED")
    finally:
        replacement.dispose()


def test_refusal_precedes_business_lock(installed: _Installed) -> None:
    """独立 backend 持有真实未授权 Job 冲突行时，两个 reader 均直接拒绝并保持零写。"""
    b = installed
    before = _snapshot(b)
    with b.admin.begin() as blocker:
        blocker.execute(text(_OWNED_LOCKS["job"] + " FOR UPDATE OF j"), b.other.key.bind()).one()
        for lock in (True, False):
            with pytest.raises(DBAPIError) as caught, _reader_tx(b.reader, lock) as conn:
                conn.exec_driver_sql("SET LOCAL lock_timeout='500ms'")
                _read(conn, b.other.key, lock)
            assert _diagnosis(caught.value) == ("42501", "B1_SCOPE_DENIED")
    assert _snapshot(b) == before


def test_concurrent_first_admission(registered_ledger: _RegisteredLedger) -> None:
    """在真正空代链上等待同一 ledger 锁；两个首代只提交一个，并由新连接读取。"""
    b = registered_ledger
    pids: Queue[int] = Queue()
    loser = replace(b.first, admission=uuid4())
    with ThreadPoolExecutor(max_workers=1) as pool:
        with b.admin.begin() as first:
            owner = first.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            _enroll(first, b.identity, b.first)
            pending = pool.submit(_next_writer, b.admin, b.identity, loser, pids)
            _wait_for_block(b.admin, owner, pids.get(timeout=8), pending)
        assert pending.result(timeout=8) == ("B1_FIXTURE", "ADMISSION_TAIL_CONFLICT")
    with b.admin.begin() as conn:
        assert conn.execute(_TAIL, b.first.bindings()).one()[0] == b.first.admission
        assert conn.exec_driver_sql("SELECT count(*) FROM staged_o20_b1.admissions").scalar_one() == 1


def test_growing_floor_needs_independent_fixture_observation(installed: _Installed) -> None:
    """以另一份部署观察核增长的 floor；缺观察先整笔回滚，匹配时另起事务登记。"""
    b = installed
    first = b.original
    successor = replace(
        first,
        admission=uuid4(),
        previous=first.admission,
        generation=2,
        floor=7,
        head=sha256(b"synthetic B1 floor 7").digest(),
    )
    with pytest.raises(_ControlRefused), b.admin.begin() as conn:
        _end(conn, b.identity, first, "STOPPED")
        _enroll(conn, b.identity, successor)
    observed = (first.ledger, 3, sha256(b"synthetic B1 floor 3").digest(), 7, sha256(b"synthetic B1 floor 7").digest())
    with b.admin.begin() as conn:
        _end(conn, b.identity, first, "STOPPED")
        _enroll(conn, b.identity, successor, continuity=observed)
    with b.admin.begin() as conn:
        assert conn.execute(_TAIL, successor.bindings()).one()[:4] == (successor.admission, 2, 7, successor.head)


@pytest.mark.parametrize("grant_kind", ["column_update", "table_select", "sequence_usage"])
def test_install_rejects_existing_public_data_privileges(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    tmp_path: Path,
    grant_kind: str,
) -> None:
    """原发行后分别给空夹具授列、表、序列权，记录新 OID 的有效权限、拒装和原目录回滚边界。"""
    admin, app = shadow_v6_candidate_pg
    _archive_pins()
    issuer._install_predecessors(admin)
    _prepare_issuance(admin, app)
    # 每一参数例独占新库。空表与 Q29 属于同一既有业务 schema，表结构只包含权限见证列。
    grants = {
        "column_update": "GRANT UPDATE (state) ON dayu_platform.b1_acl_fixture TO PUBLIC",
        "table_select": "GRANT SELECT ON dayu_platform.b1_acl_fixture TO PUBLIC",
        "sequence_usage": "GRANT USAGE ON SEQUENCE dayu_platform.b1_acl_sequence TO PUBLIC",
    }
    with admin.begin() as conn:
        identity = _identity(conn)
        conn.exec_driver_sql("CREATE TABLE dayu_platform.b1_acl_fixture (state text)")
        conn.exec_driver_sql("CREATE SEQUENCE dayu_platform.b1_acl_sequence")
        conn.exec_driver_sql("CREATE SCHEMA b1_acl_witness")
        # 观察器仅在专属测试库出现。新 schema 的默认 ACL 使两候选 LOGIN 均不能调用它。
        conn.exec_driver_sql("""CREATE FUNCTION b1_acl_witness.observe() RETURNS event_trigger
            LANGUAGE plpgsql SET search_path=pg_catalog AS $witness$
            DECLARE
                role_row record;
            BEGIN
                IF to_regnamespace('staged_o20_b1') IS NOT NULL THEN
                    FOR role_row IN SELECT oid,rolname FROM pg_roles
                        WHERE rolname IN ('staged_o20_host_relay','staged_o20_job_recovery')
                    LOOP
                        RAISE NOTICE 'B1_ACL_WITNESS % % % % % %', role_row.rolname, role_row.oid,
                            has_column_privilege(role_row.oid,'dayu_platform.b1_acl_fixture','state','UPDATE')::int,
                            has_table_privilege(role_row.oid,'dayu_platform.b1_acl_fixture','UPDATE')::int,
                            has_table_privilege(role_row.oid,'dayu_platform.b1_acl_fixture','SELECT')::int,
                            has_sequence_privilege(role_row.oid,'dayu_platform.b1_acl_sequence','USAGE')::int;
                    END LOOP;
                END IF;
            END;
            $witness$""", execution_options=issuer.archive._NO_PARAMETERS)
        conn.exec_driver_sql("""CREATE EVENT TRIGGER b1_test_public_acl ON ddl_command_end WHEN TAG IN ('CREATE SCHEMA')
            EXECUTE FUNCTION b1_acl_witness.observe()""")
        conn.exec_driver_sql(grants[grant_kind])

    snapshot = text("""
        SELECT c.oid,c.relacl::text,a.attacl::text,s.oid,s.relacl::text,q.oid,q.relacl::text,qa.attacl::text
        FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='state'
        CROSS JOIN pg_class s CROSS JOIN pg_class q JOIN pg_attribute qa ON qa.attrelid=q.oid AND qa.attname='state'
        WHERE c.oid='dayu_platform.b1_acl_fixture'::regclass AND s.oid='dayu_platform.b1_acl_sequence'::regclass
          AND q.oid='dayu_platform.agent_research_invocations'::regclass AND q.relnamespace=c.relnamespace
          AND c.relkind=q.relkind AND c.relkind='r'
    """)
    with admin.begin() as conn:
        before = conn.execute(snapshot).one()
        before_guards = _cold_catalog(conn)["guard"]
        assert before_guards

    notices: list[str] = []

    def observe(diagnostic: Diagnostic) -> None:
        """仅保留本次事件的两个非秘密角色名、OID 和权限位。其他服务端消息直接忽略。"""
        message = diagnostic.message_primary
        if message is not None and message.startswith("B1_ACL_WITNESS "):
            notices.append(message)

    with pytest.raises(DBAPIError) as caught, admin.begin() as conn:
        raw = conn.connection.driver_connection
        assert isinstance(raw, PgConnection)
        conn.exec_driver_sql("SET LOCAL client_min_messages='notice'")
        raw.add_notice_handler(observe)
        try:
            _install(conn, identity)
        finally:
            raw.remove_notice_handler(observe)
    assert _diagnosis(caught.value) == ("55000", "B1_INSTALL_ACL_INVALID")
    _verify_absent(admin)
    expected = {"column_update": (1, 0, 0, 0), "table_select": (0, 0, 1, 0), "sequence_usage": (0, 0, 0, 1)}
    observed: dict[str, int] = {}
    assert len(notices) == 2
    for message in notices:
        prefix, role, oid, *bits = message.split()
        assert prefix == "B1_ACL_WITNESS" and tuple(map(int, bits)) == expected[grant_kind]
        observed[role] = int(oid)
    assert set(observed) == {_READER, _RELAY}
    assert len(set(observed.values())) == 2 and min(observed.values()) > 0

    # 误授独立提交在 B1 之前，失败后的新连接须仍看到相同 ACL。Q29 身份与原 guard 也逐条比对。
    with admin.begin() as conn:
        assert conn.execute(snapshot).one() == before
        assert _cold_catalog(conn)["guard"] == before_guards
    (tmp_path / "existing-acl-install-rejection.json").write_text(
        json.dumps(
            {
                "case": grant_kind,
                "server_diagnostic": list(_diagnosis(caught.value)),
                "role_oids": observed,
                "effective_permissions": notices,
                "fixture_table_oid": before[0],
                "q29_oid": before[5],
                "same_original_guards": True,
                "same_preexisting_acls": True,
                "both_roles_and_schema_absent": True,
            },
            sort_keys=True,
        )
    )
