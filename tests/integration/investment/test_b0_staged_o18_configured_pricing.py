"""验证合成 O18 价格封存、租户授权及 PostgreSQL 原子恢复。"""

from ast import Call, Name, literal_eval, parse, walk
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from json import dumps
from pathlib import Path
from queue import Queue
from secrets import token_urlsafe
from time import monotonic, sleep
from typing import TypeAlias
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.configured_pricing import (
    ConfiguredPricingCommitUnknownError,
    ConfiguredPricingNotAuthorizedError,
    ConfiguredPricingPredecessorError,
    SealConfiguredPricingRequestV1,
    build_configured_pricing_document,
)
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.storage.postgres_configured_pricing import PostgresConfiguredPricingStore
from tests.integration.investment import o28_research_parent as research
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_staged_complete_estimate as estimate
from tests.integration.investment import test_b0_staged_o20_issue_send_authority as issuer
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
    shadow_v6_pg as shadow_v6_pg,
)

pytestmark = pytest.mark.integration

_Field: TypeAlias = str | int | Decimal | UUID | datetime | bytes | None
_Row: TypeAlias = dict[str, _Field]
_Snapshot: TypeAlias = dict[str, tuple[str, ...]]
_PricingPK: TypeAlias = tuple[UUID, UUID, int]
_Q24 = "dayu_platform.provider_billing_accounts"
_Q25 = "dayu_platform.model_pricing_snapshots"
_FUNCTION = "dayu_platform.seal_model_pricing_snapshot_v1"
_ENCODER = "dayu_platform._encode_staged_o18_configured_pricing_v1"
_SIGNATURE = f"{_FUNCTION}(uuid,uuid,bigint,bytea,bytea)"
_OWNER = "dayu_staged_o18_owner"
_EXECUTOR = "dayu_staged_o18_executor"
_GUARD_OWNER = "dayu_platform_function_owner"
_C9 = "full88-P2a-C9-transition-authoring-20261024"
_Q24_SQL_PIN = "371ae50ba767365961a88bdb6826742632d044894e6431aa116812d4e9600108"
_Q24_DESCRIPTOR_PIN = "b0fa3a5bb6ed6855c85454e518a639b0f4a497f33de896f6295d1e2ef2293bb1"
_Q24_PROSRC_PIN = "d5edc0728c41cbe9cb173b3b5aecd1e34a39f16098701f431df7ae23e24a4347"
_Q25_PROSRC_PIN = "fd57655ebc6807c2b8fc240de1eee396f05dbdb5310b7ce0eb0acb1dde4675e7"
_CANDIDATE = (
    Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
    / "staged-o18-model-pricing-seal.sql"
)
_EXCLUSION_OLD = "ex_model_pricing_effective_window"
_EXCLUSION = "ex_model_pricing_snapshots_effective"
_EXCLUSION_BODY = "f30f4ce7abd094bcf4b167fa29c8775b1b684fba896ea1cf75547ff993cc81db"
_GUARD_MESSAGE = "QUANT_STORAGE_PROFILE_VIOLATION"
_CONFIG = b"synthetic-o18=\x00\xff\r\n"
_MODEL = ('组合"基准é', "影子\\路由")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)
_HOUR = timedelta(hours=1)
_LOCK_WAIT = 10
_PA_FIELDS = (
    "tenant_id", "provider_billing_account_id", "provider_account_version",
    "provider_account_digest", "route_digest",
)
_PK = ("tenant_id", "pricing_snapshot_id", "pricing_snapshot_version")
_FULL_KEY = (*_PK, "pricing_snapshot_sha256", *_PA_FIELDS[1:], "logical_model", "physical_model", "currency")
_Q25_COLUMNS = (
    *_PK, "pricing_snapshot_sha256", *_PA_FIELDS[1:], "logical_model", "physical_model",
    "currency", "currency_minor_exponent", *estimate._RATE_FIELDS[:3], "cache_creation_rate_mode",
    *estimate._RATE_FIELDS[3:], "formula_version", "effective_from", "effective_until",
    "config_source_sha256", "state", "row_version", "created_at", "sealed_at",
)
_PA_MATCH = " AND ".join(f"{key}=:{key}" for key in _PA_FIELDS)
_PK_MATCH = " AND ".join(f"{key}=:{key}" for key in _PK)
_READ = text(f"SELECT * FROM {_Q25} WHERE {_PK_MATCH}")
_READ_FULL = text(f"SELECT * FROM {_Q25} WHERE " + " AND ".join(f"{key}=:{key}" for key in _FULL_KEY))
_FREEZE = text(
    f"UPDATE {_Q24} SET state='FROZEN', row_version=row_version+1 "
    f"WHERE {_PA_MATCH} AND state='ACTIVE' RETURNING state,row_version"
)
_CALL = text(f"""
    SELECT (result.pricing_snapshot).*, result.provider_code, result.result_kind
    FROM {_FUNCTION}(
        CAST(:tenant_id AS uuid), CAST(:pricing_snapshot_id AS uuid), CAST(:pricing_snapshot_version AS bigint),
        CAST(:pricing_bytes AS bytea), CAST(:config_bytes AS bytea)
    ) AS result
""")
_GUARDS = text(f"""
    SELECT t.tgname::text, t.tgenabled::text, t.tgtype::integer, t.tgisinternal,
           t.tgconstraint::integer, t.tgdeferrable, t.tginitdeferred, t.tgattr::text,
           t.tgqual IS NULL, t.tgoldtable IS NULL, t.tgnewtable IS NULL,
           p.proname::text, pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef,
           pg_catalog.pg_get_function_identity_arguments(p.oid), p.prorettype::regtype::text, l.lanname::text,
           p.provolatile::text, p.proparallel::text, p.proisstrict, p.proleakproof, p.proconfig,
           p.prosrc, p.proacl::text, t.oid, p.oid
    FROM pg_catalog.pg_trigger t
    JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
    JOIN pg_catalog.pg_language l ON l.oid=p.prolang
    WHERE (t.tgrelid, t.tgname) IN (('{_Q24}'::regclass,'tr_q024_storage_v1'),
                                    ('{_Q25}'::regclass,'tr_q025_storage_v1'))
    ORDER BY t.tgname
""")


@dataclass(frozen=True, slots=True)
class _Lane:
    """隔离数据库的管理、普通应用和两个真实租户封存连接。"""

    admin: Engine
    app: Engine
    a: Engine
    b: Engine
    tenant_a: UUID
    tenant_b: UUID


def _install_guards(conn: Connection) -> None:
    """安装归档 Q24/Q25 原护栏，参数为隔离连接，失败传播数据库异常。"""
    raw_q24 = archive._archived_sql(f"{_C9}/q024-storage.sql", _Q24_SQL_PIN)
    descriptor = archive._archived_sql(f"{_C9}/c9_fragments_internal.py", _Q24_DESCRIPTOR_PIN)
    signature = "dayu_platform.guard_q024_storage_v1()"
    q24_install: list[str] = []
    q24_trigger: str | None = None
    for node in walk(parse(descriptor.decode())):
        if not isinstance(node, Call) or not isinstance(node.func, Name):
            continue
        fields = {field.arg: field.value for field in node.keywords}
        if node.func.id == "PhysicalFunctionV1" and literal_eval(fields["signature"]) == signature:
            owner, acl = (literal_eval(fields[key]) for key in ("owner_sql", "acl_sql"))
            assert isinstance(owner, str) and isinstance(acl, tuple)
            assert not q24_install
            q24_install.append(owner)
            for statement in acl:
                assert isinstance(statement, str)
                q24_install.append(statement)
        elif node.func.id == "TriggerV1" and literal_eval(fields["function_signature"]) == signature:
            trigger = literal_eval(fields["create_sql"])
            assert isinstance(trigger, str) and q24_trigger is None
            q24_trigger = trigger
    assert q24_install and q24_trigger is not None
    q25_functions = archive._archived_sql(
        f"{estimate._SEALED_ARCHIVE}/sealed-profile-functions.sql", estimate._SEALED_FUNCTIONS_PIN,
    )
    q25_install = archive._archived_sql(
        f"{estimate._SEALED_ARCHIVE}/sealed-profile-install-descriptors.sql", estimate._SEALED_INSTALL_PIN,
    )
    for statement in (
        raw_q24.decode(), *q24_install, q24_trigger,
        estimate._original_fragment(
            q25_functions, b"CREATE FUNCTION dayu_platform.guard_q025_storage_v1()", b"$q025_storage_v1$;",
        ),
        estimate._original_fragment(
            q25_install, b"ALTER FUNCTION dayu_platform.guard_q025_storage_v1()",
            b"EXECUTE FUNCTION dayu_platform.guard_q025_storage_v1();",
        ),
        f"ALTER TABLE {_Q25} ENABLE ALWAYS TRIGGER tr_q025_storage_v1",
    ):
        conn.exec_driver_sql(statement, execution_options=archive._NO_PARAMETERS)


def _assert_guards(conn: Connection) -> tuple[tuple[int, int], ...]:
    """核对原 guard 目录和正文，返回两组真实 OID，失配抛断言。"""
    ids: list[tuple[int, int]] = []
    pairs = conn.execute(_GUARDS).tuples().all()
    for row, (ordinal, enabled, digest) in zip(
        pairs, (("024", "O", _Q24_PROSRC_PIN), ("025", "A", _Q25_PROSRC_PIN)), strict=True,
    ):
        assert row[:21] == (
            f"tr_q{ordinal}_storage_v1", enabled, 27, False, 0, False, False, "", True, True, True,
            f"guard_q{ordinal}_storage_v1", _GUARD_OWNER, True, "", "trigger", "plpgsql",
            "v", "u", False, False,
        )
        assert row[21] == ["search_path=pg_catalog, dayu_platform", "row_security=on"]
        assert sha256(row[22].encode()).hexdigest() == digest
        assert row[23] == f"{{{_GUARD_OWNER}=X/{_GUARD_OWNER}}}"
        ids.append((row[24], row[25]))
    return tuple(ids)


def _exclusion(conn: Connection) -> tuple[int, int, int, str]:
    """读取并校验唯一原 GiST 排斥约束，返回持久 OID、文件号和名称。"""
    conn.exec_driver_sql("SET LOCAL search_path=pg_catalog, pg_temp")
    row = conn.exec_driver_sql(f"""
        SELECT c.oid, c.conindid, pg_catalog.pg_relation_filenode(c.conindid), c.conname::text,
               pg_catalog.pg_get_constraintdef(c.oid,false), c.convalidated, c.condeferrable,
               c.condeferred, i.indisvalid, i.indisready, i.indisexclusion, m.amname::text,
               ARRAY(SELECT op.oprname::text FROM unnest(c.conexclop) WITH ORDINALITY u(oid,n)
                     JOIN pg_catalog.pg_operator op ON op.oid=u.oid ORDER BY u.n)
        FROM pg_catalog.pg_constraint c JOIN pg_catalog.pg_index i ON i.indexrelid=c.conindid
        JOIN pg_catalog.pg_class x ON x.oid=c.conindid JOIN pg_catalog.pg_am m ON m.oid=x.relam
        WHERE c.conrelid='{_Q25}'::regclass AND c.contype='x'
    """).tuples().one()
    assert sha256(row[4].encode()).hexdigest() == _EXCLUSION_BODY
    assert row[5:12] == (True, False, False, True, True, True, "gist")
    assert row[12] == ["="] * 7 + ["&&"]
    return row[0], row[1], row[2], row[3]


def _make_login(admin: Engine, tenant: UUID) -> Engine:
    """为指定租户创建真实受限 LOGIN，返回同隔离库的独立连接池。"""
    role = f"dayu_staged_o18_exec_{tenant.hex}"
    password = token_urlsafe(32)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE ROLE "{role}" LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION '
            f"PASSWORD '{password}'"
        )
        conn.exec_driver_sql(f'GRANT {_EXECUTOR} TO "{role}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')
    return create_engine(admin.url.set(username=role, password=password), hide_parameters=True)


@contextmanager
def _candidate_lane(admin: Engine, app: Engine, *, existing_tenant: UUID | None = None) -> Iterator[_Lane]:
    """共装隔离 O18 原生候选和两个实际 LOGIN，可复用已持久的消费者租户。"""
    with admin.begin() as conn:
        _install_guards(conn)
        guards = _assert_guards(conn)
        before = _exclusion(conn)
        assert before[3] == _EXCLUSION_OLD
        conn.exec_driver_sql(_CANDIDATE.read_text(), execution_options=archive._NO_PARAMETERS)
        assert _exclusion(conn) == (*before[:3], _EXCLUSION)
        assert _assert_guards(conn) == guards
    tenants = existing_tenant or uuid4(), uuid4()
    a, b = (_make_login(admin, tenant) for tenant in tenants)
    try:
        with admin.begin() as conn:
            for tenant in tenants:
                if tenant == existing_tenant:
                    continue
                conn.execute(text("""
                    INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
                    VALUES (:tenant,:slug,'Synthetic O18 tenant','active')
                """), {"tenant": tenant, "slug": f"o18-{tenant.hex}"})
        yield _Lane(admin, app, a, b, *tenants)
    finally:
        a.dispose()
        b.dispose()


@pytest.fixture
def o18_lane(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> Iterator[_Lane]:
    """在原 V6 候选权限夹具装入真实 O18，退出时关闭独立连接池。"""
    with _candidate_lane(*shadow_v6_candidate_pg) as lane:
        yield lane


@pytest.fixture
def o18_readback(
    shadow_v6_pg: tuple[Engine, Engine],
) -> Iterator[tuple[_Lane, research.Row, research.Row]]:
    """按原研究夹具准备 Q12 和真实 Job/ARC 后，给同租户开放 O18。"""
    admin, app = shadow_v6_pg
    with admin.begin() as conn:
        research.install_fixture_research_routines(conn)
    portfolio, opening = genesis._parents_and_genesis(admin)
    tenant = portfolio["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        b1._set_tenant(conn, tenant)
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
    arc = research.enqueue_and_reserve(admin, app, unit)
    with _candidate_lane(admin, app, existing_tenant=tenant) as lane:
        yield lane, unit, arc


def _insert(conn: Connection, index: int, row: _Row) -> None:
    """按冻结原生 seed 写入一个合成前驱，失败抛断言或数据库异常。"""
    table, digest = research._SEEDS[index]
    source = archive._archived_sql(f"{research._C9_FIXTURE}/seed-{table}.sql", digest)
    assert conn.exec_driver_sql(source.decode(), {"full_native_row": dumps(row, default=str)}).rowcount == 1


def _parent(conn: Connection, tenant: UUID, *, state: str = "ACTIVE") -> _Row:
    """为指定租户建立无真实凭证的 Q24，返回完整合成物理行。"""
    now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    provider_id = uuid4()
    account: _Row = {
        "tenant_id": tenant, "provider_billing_account_id": provider_id, "provider_account_version": 1,
        "provider_account_digest": research._hash(f"o18-account:{provider_id}"),
        "route_digest": research._hash(f"o18-route:{provider_id}"),
        "provider_code": "openai", "credential_owner_digest": research._hash("no live credential"),
        "state": state, "row_version": 1, "created_at": now,
    }
    b1._set_tenant(conn, tenant)
    _insert(conn, 0, account)
    return account


def _pricing_row(
    conn: Connection, account: _Row, *, window: tuple[datetime, datetime] | None = None,
    model: tuple[str, str] = _MODEL, created_at: datetime | str | None = None,
    rate_mode: str = "SAME_AS_UNCACHED",
) -> _Row:
    """按实际数据库时钟构造合成价格前镜像，尚未持久化。"""
    now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    key = uuid4()
    assert isinstance(now, datetime)
    first, last = (now - _HOUR, now + _HOUR) if window is None else window
    row: _Row = {
        **{name: account[name] for name in _PA_FIELDS},
        "pricing_snapshot_id": key, "pricing_snapshot_version": 1,
        "pricing_snapshot_sha256": research._hash(f"provisional O18 {key}"),
        "logical_model": model[0], "physical_model": model[1],
        "currency": "USD", "currency_minor_exponent": 2,
        "uncached_input_rate_per_million": Decimal("1.25"),
        "cached_read_input_rate_per_million": Decimal("0.25"),
        "cache_creation_input_rate_per_million": Decimal("1.25"),
        "cache_creation_rate_mode": rate_mode,
        "ordinary_output_rate_per_million": Decimal("2"),
        "reasoning_rate_per_million": Decimal("3"), "formula_version": 2,
        "effective_from": first, "effective_until": last,
        "config_source_sha256": sha256(_CONFIG).hexdigest(), "state": "DRAFT",
        "row_version": 0, "created_at": now if created_at is None else created_at, "sealed_at": None,
    }
    return row


def _draft(
    conn: Connection, account: _Row, *, window: tuple[datetime, datetime] | None = None,
    model: tuple[str, str] = _MODEL, created_at: datetime | str | None = None,
    rate_mode: str = "SAME_AS_UNCACHED",
) -> _Row:
    """保存合成 DRAFT，返回独立 provisional SHA 和原配置摘要。"""
    row = _pricing_row(conn, account, window=window, model=model, created_at=created_at, rate_mode=rate_mode)
    tenant = row["tenant_id"]
    assert isinstance(tenant, UUID)
    b1._set_tenant(conn, tenant)
    _insert(conn, 1, row)
    return row


def _wire(row: _Row, provider_code: str = "openai") -> dict[str, str | int]:
    """从独立物理期望行生成 22 个 C2 内容键，未使用 SQL 参数解码器。"""
    values: dict[str, str | int] = {"provider_code": provider_code}
    for key in ("tenant_id", "pricing_snapshot_id", "provider_billing_account_id"):
        value = row[key]
        assert isinstance(value, UUID)
        values[key] = value.hex
    for key in ("effective_from", "effective_until"):
        value = row[key]
        assert isinstance(value, datetime)
        values[f"{key}_utc_us"] = (value - _EPOCH) // _MICROSECOND
    for key in estimate._RATE_FIELDS:
        value = row[key]
        assert isinstance(value, Decimal)
        values[key] = format(value, ".18f")
    for key in (
        "pricing_snapshot_version", "provider_account_version", "provider_account_digest", "route_digest",
        "logical_model", "physical_model", "currency", "currency_minor_exponent", "cache_creation_rate_mode",
        "formula_version", "config_source_sha256",
    ):
        value = row[key]
        assert isinstance(value, (str, int))
        values[key] = value
    assert len(values) == 22
    return values


def _independent_document(fields: dict[str, str | int]) -> bytes:
    """把已具名的 22 个价格字段编码成独立的完整 C2 UTF-8 期望字节。"""
    return dumps(
        {"schema_name": "investment.configured-pricing-snapshot", "schema_version": 1, **fields},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode()


def _request(row: _Row) -> SealConfiguredPricingRequestV1:
    """构造与独立 C2 JSON 逐字节相等的真实 Store 请求。"""
    key, version = row["pricing_snapshot_id"], row["pricing_snapshot_version"]
    assert isinstance(key, UUID) and type(version) is int
    fields = _wire(row)
    document = build_configured_pricing_document(fields)
    independent = _independent_document(fields)
    assert document.canonical_bytes == independent
    assert document.sha256 == sha256(independent).hexdigest() != row["pricing_snapshot_sha256"]
    return SealConfiguredPricingRequestV1(key, version, document, _CONFIG)


def _scope(tenant: UUID) -> TenantScope:
    """将真实合成 LOGIN 的租户绑定到 Store scope。"""
    return Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-o18-owner").to_scope()


def _params(row: _Row, request: SealConfiguredPricingRequestV1) -> _Row:
    """返回实际 SQL 五个 typed 参数，未信任 Q25 物理摘要。"""
    return {
        **{key: row[key] for key in _PK}, "pricing_bytes": request.document.canonical_bytes,
        "config_bytes": request.config_source_bytes,
    }


def _role(conn: Connection, tenant: UUID) -> None:
    """在同一真实 LOGIN 根事务内设置 executor 和指定 GUC。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {_EXECUTOR}")
    b1._set_tenant(conn, tenant)


def _call(conn: Connection, params: _Row) -> _Row:
    """通过真实 lower ABI 返回有序完整行，失配或拒绝传播。"""
    result = conn.execute(_CALL, params).mappings().one()
    assert tuple(result.keys()) == (*_Q25_COLUMNS, "provider_code", "result_kind")
    return dict(result)


def _pricing_pk(row: _Row) -> _PricingPK:
    """提取完整 Q25 物理主键，类型错位抛断言。"""
    tenant, price, version = (row[key] for key in _PK)
    assert isinstance(tenant, UUID) and isinstance(price, UUID) and type(version) is int
    return tenant, price, version


def _snapshot(admin: Engine, *, exclude: _PricingPK | None = None) -> _Snapshot:
    """独立只读事务捕获所有原业务关系，只可排除指定 Q25 行。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        names = conn.exec_driver_sql("""
            SELECT pg_catalog.quote_ident(t.tablename) FROM pg_catalog.pg_tables t
            WHERE t.schemaname='dayu_platform' ORDER BY t.tablename
        """).scalars().all()
        snapshot: _Snapshot = {}
        for name in names:
            assert isinstance(name, str)
            where = ""
            params: _Row = {}
            if exclude is not None and name == "model_pricing_snapshots":
                where = "WHERE ROW(t.tenant_id,t.pricing_snapshot_id,t.pricing_snapshot_version) <> ROW(:tenant,:price,:version)"
                tenant, price, version = exclude
                params = {"tenant": tenant, "price": price, "version": version}
            rows = conn.execute(text(
                f"SELECT pg_catalog.to_jsonb(t)::text FROM dayu_platform.{name} t {where} ORDER BY 1"
            ), params).scalars().all()
            snapshot[name] = tuple(rows)
        return snapshot


def _reject(conn: Connection, statement: TextClause, params: _Row, code: str, *, primary: str) -> None:
    """在原生 savepoint 中断言拒绝坐标，并让外层事务继续。"""
    with pytest.raises(DBAPIError) as denied, conn.begin_nested():
        conn.execute(statement, params).all()
    _diagnostic(denied.value, code, primary=primary)


def _diagnostic(error: DBAPIError, code: str, *, primary: str | None = None, constraint: str | None = None) -> None:
    """核对不含 SQL 参数的精确 Psycopg 诊断字段。"""
    cause = error.orig
    assert isinstance(cause, PsycopgError) and cause.sqlstate == code
    if primary is not None:
        assert cause.diag.message_primary == primary
    if constraint is not None:
        assert cause.diag.constraint_name == constraint


def _seed_o32_reader_q29(
    conn: Connection, unit: research.Row, arc: research.Row, retained: _Row,
) -> research.Row:
    """用原生 FK 给 O32 读回组装合成 Q29 与既有预算夹具，价格引用实际 O18 行。"""
    tenant, _, _ = _pricing_pk(retained)
    b1._set_tenant(conn, tenant)
    now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(now, datetime) and tenant == unit["tenant_id"] == arc["tenant_id"]
    pa: research.Row = {}
    for key in _FULL_KEY:
        value = retained[key]
        assert isinstance(value, (str, UUID, int))
        pa[key] = value
    parent = dict(conn.execute(text(f"""
        SELECT {', '.join((*phase._UNIT_KEY, *research._EVIDENCE))}
        FROM dayu_platform.quant_experiment_units WHERE {research._UNIT_FILTER}
    """), unit).mappings().one())
    budget: research.Row = {
        "budget_account_id": uuid4(), "budget_account_version": 1, "period_start": now - timedelta(days=1),
        "period_end": now + timedelta(days=1), "currency": pa["currency"],
        "budget_policy_sha256": research._hash("o18-reader-budget"),
    }
    hold: research.Row = {
        "reservation_id": uuid4(), "reservation_fingerprint": research._hash("o18-reader-hold"),
        "budget_subject_id": uuid4(), "budget_subject_version": 1,
        "budget_subject_sha256": research._hash("o18-reader-subject"),
    }
    _insert(conn, 2, {
        **{key: pa[key] for key in _PA_FIELDS}, **budget, "currency_minor_exponent": 2, "limit_minor": 1_000_000,
        "terminal_charged_minor": 0, "applied_adjustment_minor": 0, "effective_committed_minor": 100,
        "open_hold_minor": 100, "state": "ACTIVE", "freeze_reason": None, "row_version": 0, "created_at": now,
    })
    _insert(conn, 3, {
        "tenant_id": tenant, **budget, **hold, "max_hold_minor": 100, "charged_minor": 0, "released_minor": 0,
        "state": "HOLD_COMMITTED", "row_version": 0, "created_at": now, "settled_at": None,
    })
    return research.insert_fixture_invocation(conn, {
        **parent, **pa, **budget, **hold, "invocation_id": uuid4(), "invocation_version": 1,
        "intent_sha256": research._hash("o18-reader-intent"), "role": "PRIMARY",
        "job_run_id": arc["job_run_id"], "correlation_id": arc["id"], "reserved_host_run_id": arc["reserved_host_run_id"],
        **{key: arc[key] for key in ("original_invocation_attempt_id", "original_invocation_attempt_fence",
                                     "original_invocation_attempt_token_sha256")},
        "model_policy_version": 1, "sink_key_sha256": research._outcome_parameters(arc)["sink_key_sha256"],
        "binding_fingerprint": research._hash("o18-reader-bound"), "state": "BOUND_HOLD_COMMITTED",
        "row_version": 0, "created_at": now,
    })


def test_o18_commit_ack_recovers_exact_c2_price_after_expiry_and_parent_freeze(
    o18_readback: tuple[_Lane, research.Row, research.Row], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从 provisional DRAFT 真提交后丢 ACK，经普通 app/O32 原查询复核封存价格。"""
    lane, unit, arc = o18_readback
    with lane.admin.begin() as conn:
        parent = _parent(conn, lane.tenant_a)
        other = _parent(conn, lane.tenant_b)
        now = parent["created_at"]
        assert isinstance(now, datetime)
        ends = now + timedelta(seconds=5)
        draft = _draft(conn, parent, window=(now - _HOUR, ends))
        _draft(conn, other)
    key = _pricing_pk(draft)
    request = _request(draft)
    store = PostgresConfiguredPricingStore(lane.a)
    outside = _snapshot(lane.admin, exclude=key)
    real_commit = lane.a.dialect.do_commit
    committed: list[int] = []

    def lose_after_commit(proxy: PoolProxiedConnection) -> None:
        """先真实 COMMIT，然后关闭原物理后端并报告未知确认。"""
        driver = proxy.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        real_commit(proxy)
        driver.close()
        committed.append(pid)
        raise OSError("synthetic O18 confirmation lost")

    with monkeypatch.context() as patch:
        patch.setattr(lane.a.dialect, "do_commit", lose_after_commit)
        with pytest.raises(ConfiguredPricingCommitUnknownError) as unknown:
            store.seal(_scope(lane.tenant_a), request)
    assert len(committed) == 1
    assert "synthetic O18 confirmation lost" not in str(unknown.value)

    durable_key = {**draft, "pricing_snapshot_sha256": request.document.sha256}
    with lane.app.begin() as conn:
        b1._set_tenant(conn, lane.tenant_a)
        retained = dict(conn.execute(_READ_FULL, durable_key).mappings().one())
    sealed_at = retained["sealed_at"]
    assert isinstance(sealed_at, datetime) and sealed_at.tzinfo is not None
    assert isinstance(created_at := draft["created_at"], datetime) and created_at <= sealed_at < ends
    assert retained == {**durable_key, "state": "SEALED", "row_version": 1, "sealed_at": sealed_at}
    assert _snapshot(lane.admin, exclude=key) == outside

    with lane.admin.begin() as conn:
        rebuilt = conn.execute(text(f"""
            SELECT {_ENCODER}(p,a.provider_code::text)
            FROM {_Q25} p JOIN {_Q24} a USING ({', '.join(_PA_FIELDS)})
            WHERE (p.tenant_id,p.pricing_snapshot_id,p.pricing_snapshot_version)
                =(:tenant_id,:pricing_snapshot_id,:pricing_snapshot_version)
        """), draft).scalar_one()
        assert rebuilt == request.document.canonical_bytes
        invocation = _seed_o32_reader_q29(conn, unit, arc, retained)
        assert conn.execute(_FREEZE, parent).one() == ("FROZEN", 2)
    with lane.app.begin() as conn:
        b1._set_tenant(conn, lane.tenant_a)
        assert dict(conn.execute(estimate._PRICING, invocation).mappings().one()) == retained
    issuer._wait_clock(lane.admin, ends)
    historic_snapshot = _snapshot(lane.admin)

    with lane.a.begin() as conn:
        assert _pid(conn) != committed[0]
        _role(conn, lane.tenant_a)
        lower = _call(conn, _params(draft, request))
        assert lower == {**retained, "provider_code": "openai", "result_kind": "EXACT_REPLAY"}
    first = store.seal(_scope(lane.tenant_a), request)
    assert first.result_kind == "EXACT_REPLAY"
    assert first.pricing_key.pricing_snapshot_sha256 == retained["pricing_snapshot_sha256"]
    assert first.sealed_at == sealed_at and first.document == request.document
    assert store.seal(_scope(lane.tenant_a), request) == first
    assert _snapshot(lane.admin) == historic_snapshot


def test_o18_lower_closed_bytes_and_tenant_login_authorization(o18_lane: _Lane) -> None:
    """实际 LOGIN A 同时伪造 GUC/参数仍拒，并核对 lower 错误与两租户零变。"""
    lane = o18_lane
    with lane.admin.begin() as conn:
        draft_a = _draft(conn, _parent(conn, lane.tenant_a), rate_mode="INDEPENDENT")
        draft_b = _draft(conn, _parent(conn, lane.tenant_b))
    a = _params(draft_a, _request(draft_a))
    b = _params(draft_b, _request(draft_b))
    before = _snapshot(lane.admin)
    with lane.a.begin() as conn:
        assert conn.exec_driver_sql("SELECT session_user,current_user").one() == (lane.a.url.username,) * 2
        _role(conn, lane.tenant_b)
        assert conn.exec_driver_sql("SELECT session_user,current_user").one() == (lane.a.url.username, _EXECUTOR)
        _reject(conn, _CALL, b, "42501", primary="O18_PRICING_NOT_AUTHORIZED")
        _reject(conn, _CALL, a, "42501", primary="O18_PRICING_NOT_AUTHORIZED")
        b1._set_tenant(conn, lane.tenant_a)
        body = a["pricing_bytes"]
        assert isinstance(body, bytes)
        for bad in (None, b"", b"\xff", b"x" * 4097):
            _reject(conn, _CALL, {**a, "pricing_bytes": bad}, "P0001", primary="O18_PRICING_INVALID")
        for bad in (None, b"", b"x" * 16385):
            _reject(conn, _CALL, {**a, "config_bytes": bad}, "P0001", primary="O18_PRICING_INVALID")
        for conflict in (
            b"not json", b"[]", b" " + body, body[:-1] + b',"currency":"USD"}',
            body.replace("é".encode(), b"e\xcc\x81"), body.replace("组合".encode(), b"\\u7ec4\\u5408"),
        ):
            assert conflict != body
            _reject(conn, _CALL, {**a, "pricing_bytes": conflict}, "P0001", primary="O18_PRICING_IDENTITY_CONFLICT")
        wire = _wire(draft_a)
        first_us, last_us = wire["effective_from_utc_us"], wire["effective_until_utc_us"]
        assert type(first_us) is int and type(last_us) is int
        splices: dict[str, str | int] = {
            "tenant_id": lane.tenant_b.hex, "pricing_snapshot_id": uuid4().hex, "pricing_snapshot_version": 2,
            "provider_billing_account_id": uuid4().hex, "provider_account_version": 2,
            "provider_account_digest": research._hash("o18-other-account"),
            "route_digest": research._hash("o18-other-route"), "provider_code": "OPENAI",
            "logical_model": "other-logical", "physical_model": "other-physical",
            "currency": "EUR", "currency_minor_exponent": 3, "cache_creation_rate_mode": "SAME_AS_UNCACHED",
            "effective_from_utc_us": first_us + 1, "effective_until_utc_us": last_us - 1,
            "config_source_sha256": sha256(_CONFIG + b"\n").hexdigest(),
            **dict.fromkeys(estimate._RATE_FIELDS, "9.000000000000000000"),
        }
        for field, replacement in splices.items():
            conflict = build_configured_pricing_document({**wire, field: replacement}).canonical_bytes
            assert conflict != body, field
            _reject(conn, _CALL, {**a, "pricing_bytes": conflict}, "P0001", primary="O18_PRICING_IDENTITY_CONFLICT")
        _reject(
            conn, _CALL, {**a, "pricing_bytes": _independent_document({**wire, "formula_version": 1})},
            "P0001", primary="O18_PRICING_IDENTITY_CONFLICT",
        )
        _reject(conn, _CALL, {**a, "config_bytes": _CONFIG + b"\n"}, "P0001", primary="O18_PRICING_IDENTITY_CONFLICT")
    with pytest.raises(ConfiguredPricingNotAuthorizedError):
        PostgresConfiguredPricingStore(lane.a).seal(_scope(lane.tenant_b), _request(draft_b))
    assert _snapshot(lane.admin) == before
    result = PostgresConfiguredPricingStore(lane.b).seal(_scope(lane.tenant_b), _request(draft_b))
    assert result.result_kind == "SEALED"
    key_b = draft_b["pricing_snapshot_id"]
    assert isinstance(key_b, UUID)
    with lane.app.begin() as conn:
        b1._set_tenant(conn, lane.tenant_a)
        assert conn.execute(_READ, draft_b).one_or_none() is None
        assert dict(conn.execute(_READ, draft_a).mappings().one()) == draft_a


def test_o18_fresh_time_predecessors_and_future_interval(o18_lane: _Lane) -> None:
    """验证过期和畸形时间的拒绝，并以非 UTC 会话封存和重放上界。"""
    lane = o18_lane
    with lane.admin.begin() as conn:
        active = _parent(conn, lane.tenant_a)
        frozen = _parent(conn, lane.tenant_a, state="FROZEN")
        now = active["created_at"]
        assert isinstance(now, datetime)
        invalid = (
            _draft(conn, active, window=(now - _HOUR, now - _MICROSECOND)),
            _draft(conn, frozen),
            _draft(conn, active, created_at=now + _HOUR),
            _draft(conn, active, created_at="infinity"),
            _draft(conn, active, created_at="10000-01-01T00:00:00Z"),
        )
        future = _draft(conn, active, window=(now + _HOUR, datetime.max.replace(tzinfo=UTC)))
        invalid_windows = (
            _draft(conn, active, window=(now, now)),
            _draft(conn, active, window=(now + _MICROSECOND, now)),
        )
        historical: list[tuple[_Row, SealConfiguredPricingRequestV1]] = []
        for model in ("early-seal", "seal-at-end"):
            base = _pricing_row(conn, active, model=(model, "malformed-history"))
            created = base["created_at"]
            assert isinstance(created, datetime)
            sealed = created - _MICROSECOND if model == "early-seal" else base["effective_until"]
            assert isinstance(sealed, datetime)
            request = _request(base)
            corrupt: _Row = {
                **base, "pricing_snapshot_sha256": request.document.sha256,
                "sealed_at": sealed, "state": "SEALED", "row_version": 1,
            }
            # 仅写入历史负例。原 BEFORE guard 无 INSERT 事件。
            _insert(conn, 1, corrupt)
            historical.append((corrupt, request))
    store = PostgresConfiguredPricingStore(lane.a)
    before = _snapshot(lane.admin)
    for invalid_row in invalid:
        with pytest.raises(ConfiguredPricingPredecessorError):
            store.seal(_scope(lane.tenant_a), _request(invalid_row))
    with lane.a.begin() as conn:
        _role(conn, lane.tenant_a)
        for row in invalid_windows:
            params = {
                **{key: row[key] for key in _PK}, "pricing_bytes": _independent_document(_wire(row)), "config_bytes": _CONFIG,
            }
            _reject(conn, _CALL, params, "P0001", primary="O18_PRICING_PREDECESSOR_INVALID")
        for row, request in historical:
            _reject(conn, _CALL, _params(row, request), "P0001", primary="O18_PRICING_PREDECESSOR_INVALID")
    assert _snapshot(lane.admin) == before

    settings_sql = """
        SELECT pg_catalog.pg_backend_pid(), pg_catalog.current_setting('TimeZone'),
               pg_catalog.current_setting('DateStyle')
    """
    with lane.a.begin() as conn:
        # 提交会话默认值。适配器会在同一池的物理连接上订正本次事务的输出格式。
        conn.exec_driver_sql("SET TIME ZONE 'Asia/Shanghai'")
        conn.exec_driver_sql("SET DateStyle TO 'SQL, DMY'")
        settings = (_pid(conn), "Asia/Shanghai", "SQL, DMY")
        assert conn.exec_driver_sql(settings_sql).one() == settings

    scope, request = _scope(lane.tenant_a), _request(future)
    accepted = store.seal(scope, request)
    assert accepted.result_kind == "SEALED" and accepted.sealed_at < now + _HOUR
    assert accepted.document == request.document
    with lane.a.begin() as conn:
        assert conn.exec_driver_sql(settings_sql).one() == settings

    retained = _snapshot(lane.admin)
    replay = store.seal(scope, request)
    assert replay.result_kind == "EXACT_REPLAY"
    assert (replay.pricing_key, replay.document, replay.sealed_at) == (
        accepted.pricing_key, accepted.document, accepted.sealed_at,
    )
    with lane.a.begin() as conn:
        assert conn.exec_driver_sql(settings_sql).one() == settings
    assert _snapshot(lane.admin) == retained


def _pid(conn: Connection) -> int:
    """返回当前实际 PostgreSQL 后端 PID。"""
    result = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
    assert type(result) is int
    return result


def _wait_blocked(admin: Engine, waiter: int, holder: int, relation: str, *, tuple_lock: bool) -> None:
    """在有界时间确认真实后端和目标关系锁，未出现预期等待抛断言。"""
    deadline = monotonic() + _LOCK_WAIT
    statement = text("""
        SELECT pg_catalog.pg_blocking_pids(:waiter)=ARRAY[CAST(:holder AS integer)] AND EXISTS (
            SELECT FROM pg_catalog.pg_locks
            WHERE pid=:waiter AND relation=CAST(:relation AS regclass)
              AND (NOT :tuple_lock OR locktype='tuple')
        )
    """)
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while not conn.execute(statement, {
            "waiter": waiter, "holder": holder, "relation": relation, "tuple_lock": tuple_lock,
        }).scalar_one():
            assert monotonic() < deadline, "O18 未观察到指定实际后端的目标关系锁等待"
            sleep(0.025)


def _lower_worker(engine: Engine, tenant: UUID, params: _Row, started: Queue[int]) -> _Row:
    """独立后端直接调用真实 lower，返回物理提交投影或传播原生异常。"""
    with engine.begin() as conn:
        _role(conn, tenant)
        started.put(_pid(conn))
        return _call(conn, params)


def _freeze_worker(admin: Engine, account: _Row, started: Queue[int]) -> tuple[str, int]:
    """用另一管理后端提交合成 ACTIVE→FROZEN 非键 CAS。"""
    with admin.begin() as conn:
        started.put(_pid(conn))
        row = conn.execute(_FREEZE, account).tuples().one()
        assert row == ("FROZEN", 2)
        return row[0], row[1]


def test_o18_q24_original_guard_and_share_waits_for_nonkey_freeze(o18_lane: _Lane) -> None:
    """验证原护栏 23514、owner 的 Q24 RLS 42501 和两个真实锁等待方向。"""
    lane = o18_lane
    with lane.admin.begin() as conn:
        parent = _parent(conn, lane.tenant_a)
        second = _parent(conn, lane.tenant_a)
        draft = _draft(conn, parent)
        another = _draft(conn, second)
        original_guards = _assert_guards(conn)
        _reject(
            conn, text(f"""
                UPDATE {_Q24} SET provider_code='synthetic-change',state='FROZEN',row_version=row_version+1
                WHERE {_PA_MATCH}
            """), parent, "23514", primary=_GUARD_MESSAGE,
        )
        conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        update_version = text(f"UPDATE {_Q24} SET row_version=row_version+1 WHERE {_PA_MATCH}")
        # 原 BEFORE guard 先于 RLS WITH CHECK 执行。保留正常共装路径的精确拒绝。
        _reject(conn, update_version, parent, "23514", primary=_GUARD_MESSAGE)
    untouched = _snapshot(lane.admin)
    with lane.admin.connect() as conn, conn.begin() as rollback_probe:
        conn.exec_driver_sql(f"ALTER TABLE {_Q24} DISABLE TRIGGER tr_q024_storage_v1")
        assert conn.execute(_GUARDS).tuples().all()[0][1] == "D"
        b1._set_tenant(conn, lane.tenant_a)
        conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        _reject(
            conn, update_version, parent, "42501",
            primary='new row violates row-level security policy for table "provider_billing_accounts"',
        )
        rollback_probe.rollback()
    with lane.admin.begin() as conn:
        assert _assert_guards(conn) == original_guards
    assert _snapshot(lane.admin) == untouched
    queue: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with lane.admin.begin() as locker:
            assert locker.execute(_FREEZE, parent).one() == ("FROZEN", 2)
            blocked = pool.submit(_lower_worker, lane.a, lane.tenant_a, _params(draft, _request(draft)), queue)
            _wait_blocked(lane.admin, queue.get(timeout=_LOCK_WAIT), _pid(locker), _Q24, tuple_lock=True)
        with pytest.raises(DBAPIError) as denied:
            blocked.result(timeout=_LOCK_WAIT)
        _diagnostic(denied.value, "P0001", primary="O18_PRICING_PREDECESSOR_INVALID")
        with lane.a.begin() as seal:
            _role(seal, lane.tenant_a)
            assert _call(seal, _params(another, _request(another)))["result_kind"] == "SEALED"
            freeze = pool.submit(_freeze_worker, lane.admin, second, queue)
            _wait_blocked(lane.admin, queue.get(timeout=_LOCK_WAIT), _pid(seal), _Q24, tuple_lock=True)
        assert freeze.result(timeout=_LOCK_WAIT) == ("FROZEN", 2)
    with lane.app.begin() as conn:
        b1._set_tenant(conn, lane.tenant_a)
        assert dict(conn.execute(_READ, draft).mappings().one()) == draft
        assert conn.execute(_READ, another).mappings().one()["state"] == "SEALED"


def test_o18_same_key_and_overlap_use_real_postgres_wait_and_exact_exclusion(o18_lane: _Lane) -> None:
    """用独立实际后端验证同键重放、交叠候选拒绝、邻接与不同模型可封存。"""
    lane = o18_lane
    with lane.admin.begin() as conn:
        parent = _parent(conn, lane.tenant_a)
        other_route = _parent(conn, lane.tenant_a)
        clock = parent["created_at"]
        assert isinstance(clock, datetime)
        start, end = clock - _HOUR, clock + _HOUR
        first = _draft(conn, parent, window=(start, end))
        overlap = _draft(conn, parent, window=(end - _MICROSECOND, end + _HOUR))
        adjacent = _draft(conn, parent, window=(end, end + _HOUR))
        other_model = _draft(conn, parent, window=(start, end), model=("alt", "model"))
        other_account = _draft(conn, other_route, window=(start, end))
    queue: Queue[int] = Queue()
    first_params = _params(first, _request(first))
    with ThreadPoolExecutor(max_workers=2) as pool:
        with lane.a.begin() as winner:
            _role(winner, lane.tenant_a)
            persisted = _call(winner, first_params)
            assert persisted["result_kind"] == "SEALED"
            same = pool.submit(_lower_worker, lane.a, lane.tenant_a, first_params, queue)
            waiter = queue.get(timeout=_LOCK_WAIT)
            _wait_blocked(lane.admin, waiter, _pid(winner), _Q25, tuple_lock=True)
            competing = pool.submit(_lower_worker, lane.a, lane.tenant_a, _params(overlap, _request(overlap)), queue)
            _wait_blocked(lane.admin, queue.get(timeout=_LOCK_WAIT), _pid(winner), _Q25, tuple_lock=False)
        assert same.result(timeout=_LOCK_WAIT) == {**persisted, "result_kind": "EXACT_REPLAY"}
        with pytest.raises(DBAPIError) as excluded:
            competing.result(timeout=_LOCK_WAIT)
        _diagnostic(excluded.value, "23P01", primary="O18_PRICING_WINDOW_CONFLICT", constraint=_EXCLUSION)
    store = PostgresConfiguredPricingStore(lane.a)
    for nonconflicting in (adjacent, other_model, other_account):
        assert store.seal(_scope(lane.tenant_a), _request(nonconflicting)).result_kind == "SEALED"
    with lane.app.begin() as conn:
        b1._set_tenant(conn, lane.tenant_a)
        assert dict(conn.execute(_READ, overlap).mappings().one()) == overlap
        assert dict(conn.execute(_READ, first).mappings().one()) == {key: persisted[key] for key in _Q25_COLUMNS}


def test_o18_original_acl_and_staged_role_grants(o18_lane: _Lane) -> None:
    """核对角色目录最小授予以及普通角色直接写入或调用入口被拒。"""
    lane = o18_lane
    with lane.admin.begin() as conn:
        q24 = _parent(conn, lane.tenant_a)
        draft = _draft(conn, q24)
        exec_params = _params(draft, _request(draft))
        roles = conn.execute(text("""
            SELECT rolname::text,rolcanlogin,rolinherit,rolsuper,rolbypassrls,
                   rolcreaterole,rolcreatedb,rolreplication
            FROM pg_catalog.pg_roles
            WHERE rolname IN (:owner,:executor,:login_a,:login_b) ORDER BY rolname
        """), {
            "owner": _OWNER, "executor": _EXECUTOR,
            "login_a": lane.a.url.username, "login_b": lane.b.url.username,
        }).tuples().all()
        assert len(roles) == 4
        assert all(row[2:] == (False,) * 6 for row in roles)
        assert {row[0] for row in roles if row[1]} == {lane.a.url.username, lane.b.url.username}
        members = conn.execute(text("""
            SELECT parent.rolname::text,child.rolname::text,m.inherit_option,m.set_option,m.admin_option
            FROM pg_catalog.pg_auth_members m
            JOIN pg_catalog.pg_roles parent ON parent.oid=m.roleid
            JOIN pg_catalog.pg_roles child ON child.oid=m.member
            WHERE parent.rolname IN (:owner,:executor,:login_a,:login_b)
               OR child.rolname IN (:owner,:executor,:login_a,:login_b)
        """), {
            "owner": _OWNER, "executor": _EXECUTOR,
            "login_a": lane.a.url.username, "login_b": lane.b.url.username,
        }).tuples().all()
        assert set(members) == {
            (_EXECUTOR, lane.a.url.username, False, True, False),
            (_EXECUTOR, lane.b.url.username, False, True, False),
        }
        execute_grants = conn.exec_driver_sql(f"""
            SELECT CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(x.grantee) END,
                   x.is_grantable
            FROM pg_catalog.pg_proc p CROSS JOIN LATERAL pg_catalog.aclexplode(p.proacl) x
            WHERE p.oid='{_SIGNATURE}'::regprocedure AND x.privilege_type='EXECUTE'
        """).tuples().all()
        assert set(execute_grants) == {(_OWNER, False), (_EXECUTOR, False)}
        encoder_grants = conn.exec_driver_sql(f"""
            SELECT pg_catalog.pg_get_userbyid(x.grantee),x.is_grantable
            FROM pg_catalog.pg_proc p CROSS JOIN LATERAL pg_catalog.aclexplode(p.proacl) x
            WHERE p.oid='{_ENCODER}({_Q25},text)'::regprocedure AND x.privilege_type='EXECUTE'
        """).tuples().all()
        assert set(encoder_grants) == {(_OWNER, False)}
        updates = conn.exec_driver_sql(f"""
            SELECT c.relname::text,a.attname::text
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
            WHERE c.oid IN ('{_Q24}'::regclass,'{_Q25}'::regclass) AND a.attnum>0 AND NOT a.attisdropped
              AND pg_catalog.has_column_privilege('{_OWNER}',c.oid,a.attnum,'UPDATE')
        """).tuples().all()
        assert set(updates) == {
            ("provider_billing_accounts", "row_version"),
            *(("model_pricing_snapshots", key) for key in ("pricing_snapshot_sha256", "state", "row_version", "sealed_at")),
        }
        q24_reads = conn.exec_driver_sql(f"""
            SELECT a.attname::text FROM pg_catalog.pg_attribute a
            WHERE a.attrelid='{_Q24}'::regclass AND a.attnum>0 AND NOT a.attisdropped
              AND pg_catalog.has_column_privilege('{_OWNER}',a.attrelid,a.attnum,'SELECT')
        """).scalars().all()
        assert set(q24_reads) == {*_PA_FIELDS, "provider_code", "state", "row_version"}
        # SYSTEM 沿用 original395 安装的原角色。PUBLIC 探针只获 schema USAGE。
        conn.exec_driver_sql("CREATE ROLE dayu_o18_public_probe NOLOGIN NOINHERIT NOBYPASSRLS")
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA dayu_platform TO dayu_o18_public_probe")

    before = _snapshot(lane.admin)
    updates_q25 = text(f"UPDATE {_Q25} SET row_version=1 WHERE {_PK_MATCH}")
    updates_q24 = text(f"UPDATE {_Q24} SET row_version=2 WHERE {_PA_MATCH}")
    with lane.app.begin() as conn:
        b1._set_tenant(conn, lane.tenant_a)
        assert dict(conn.execute(_READ, draft).mappings().one()) == draft
        _reject(conn, updates_q25, draft, "42501", primary="permission denied for table model_pricing_snapshots")
        _reject(conn, _CALL, exec_params, "42501", primary="permission denied for function seal_model_pricing_snapshot_v1")
    with lane.a.begin() as conn:
        assert conn.exec_driver_sql("SELECT session_user=current_user").scalar_one() is True
        with pytest.raises(DBAPIError) as no_owner, conn.begin_nested():
            conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        _diagnostic(no_owner.value, "42501")
        _role(conn, lane.tenant_a)
        _reject(conn, updates_q25, draft, "42501", primary="permission denied for table model_pricing_snapshots")
        _reject(conn, updates_q24, q24, "42501", primary="permission denied for table provider_billing_accounts")
    for role in ("dayu_platform_audit", "dayu_platform_system_executor", "dayu_o18_public_probe"):
        with lane.admin.begin() as conn:
            b1._set_tenant(conn, lane.tenant_a)
            conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
            _reject(conn, updates_q25, draft, "42501", primary="permission denied for table model_pricing_snapshots")
            _reject(
                conn, _CALL, exec_params, "42501",
                primary="permission denied for function seal_model_pricing_snapshot_v1",
            )
    assert _snapshot(lane.admin) == before


def test_o18_cancel_before_commit_keeps_whole_draft(o18_lane: _Lane, monkeypatch: pytest.MonkeyPatch) -> None:
    """在真实写入完成后、COMMIT 之前断开，核对整体回滚和同键首次成功。"""
    lane = o18_lane
    with lane.admin.begin() as conn:
        draft = _draft(conn, _parent(conn, lane.tenant_a))
    before = _snapshot(lane.admin)
    store = PostgresConfiguredPricingStore(lane.a)
    scope, request = _scope(lane.tenant_a), _request(draft)
    cuts: list[int] = []

    def stop_before_commit(proxy: PoolProxiedConnection) -> None:
        """实际后端在写入后直接断开，使数据库回滚根事务。"""
        driver = proxy.driver_connection
        assert isinstance(driver, PsycopgConnection)
        cuts.append(driver.info.backend_pid)
        driver.close()
        raise OSError("synthetic O18 commit interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(lane.a.dialect, "do_commit", stop_before_commit)
        with pytest.raises(ConfiguredPricingCommitUnknownError) as unknown:
            store.seal(scope, request)
    assert len(cuts) == 1 and "synthetic O18 commit interrupted" not in str(unknown.value)
    assert _snapshot(lane.admin) == before
    assert store.seal(scope, request).result_kind == "SEALED"


@pytest.mark.parametrize("drift", ("q24-guard", "q24-active-index", "q25-side-trigger"))
def test_o18_install_rejects_original_directory_drift_atomically(
    shadow_v6_candidate_pg: tuple[Engine, Engine], drift: str,
) -> None:
    """原护栏、ACTIVE 索引及附加触发器漂移均须在安装中原子拒绝。"""
    admin, _ = shadow_v6_candidate_pg
    with admin.begin() as conn:
        _install_guards(conn)
        original = _exclusion(conn)
        assert original[3] == _EXCLUSION_OLD
        if drift == "q24-guard":
            conn.exec_driver_sql(f"ALTER TABLE {_Q24} DISABLE TRIGGER tr_q024_storage_v1")
        elif drift == "q24-active-index":
            conn.exec_driver_sql("DROP INDEX dayu_platform.uq_q24_active_provider_route")
        else:
            conn.exec_driver_sql(f"""
                CREATE TRIGGER extra_q25_update AFTER UPDATE ON {_Q25}
                FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q025_storage_v1()
            """)
    before = _snapshot(admin)
    with pytest.raises(DBAPIError) as denied, admin.begin() as conn:
        conn.exec_driver_sql(_CANDIDATE.read_text(), execution_options=archive._NO_PARAMETERS)
    _diagnostic(denied.value, "55000", primary="STAGED_O18_INSTALL_PREDECESSOR_INVALID")
    with admin.begin() as conn:
        assert _exclusion(conn) == original
        absent = conn.exec_driver_sql(f"""
            SELECT pg_catalog.to_regprocedure('{_SIGNATURE}') IS NULL,
                   pg_catalog.to_regrole('{_OWNER}') IS NULL,pg_catalog.to_regrole('{_EXECUTOR}') IS NULL
        """).one()
        assert absent == (True, True, True)
        assert conn.execute(_GUARDS).tuples().all()[0][1] == ("D" if drift == "q24-guard" else "O")
        physical = conn.exec_driver_sql(f"""
            SELECT pg_catalog.to_regclass('dayu_platform.uq_q24_active_provider_route') IS NOT NULL,
                   EXISTS (SELECT FROM pg_catalog.pg_trigger
                           WHERE tgrelid='{_Q25}'::regclass AND tgname='extra_q25_update')
        """).one()
        assert physical == (drift != "q24-active-index", drift == "q25-side-trigger")
    assert _snapshot(admin) == before
