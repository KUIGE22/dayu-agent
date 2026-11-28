"""验收独占 PostgreSQL 中原 Q0 配置的真实发行、护栏和两代 v6 请求绑定。"""

from collections.abc import Iterator
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from pathlib import Path
from secrets import token_hex
from subprocess import CompletedProcess
from uuid import UUID, uuid4

import pytest
from psycopg.sql import Literal
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as source_fixture
from tests.integration.investment import test_b0_shadow_o16_prerequisite_install as p1
from tests.integration.investment import test_b0_shadow_r21_cohort_approval as r21
from tests.integration.investment import test_b0_shadow_research_continuation_worker as research
from tests.integration.investment.o08_native_buy_execution_fixture import (
    NativeBuyMarket,
    _read_economic_rows,
    _read_source,
    prepare_native_buy_market,
)
from tests.integration.investment.o28_research_parent import Row
from utils.install_shadow_o16_q0_owner import _CHECK_TRADABILITY
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
)

pytestmark = pytest.mark.integration
_CLI = "utils.install_shadow_o16_q0_owner"
_ADMIN_DSN = "DAYU_SHADOW_O16_Q0_OWNER_DSN"
_PUBLISH_DSN = "DAYU_SHADOW_O16_Q0_PUBLISH_DSN"
_ORDERED_SHA = "7cc161b9e25a663c38fa26292c88b6ff62d5182fa1e5a5978bc6a678e06f1944"
_PROFILE_SHA = "474582eca928ed78ba882bf0fdc947686d62616e0740aad7a8d6a5e9e1e55b2f"
_PRODUCER_SHA = "7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517"
_APP_ROLE = "dayu_platform_app"
_RO = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
_CAS_UNAVAILABLE = "SHADOW_FILL_CONFIG_UNAVAILABLE"
_CONFIG_TABLE = "dayu_fill_control.producer_config_v1"
_BIND_TABLE = "dayu_fill_control.request_config_binding_v1"
_RELEASE_TABLE = "dayu_fill_source.release_approvals_v1"
_SOURCE_TABLE = "dayu_fill_source.source_approvals_v1"
_ECONOMIC = (
    "dayu_platform.shadow_portfolios", "dayu_platform.shadow_projection_receipts",
    "dayu_platform.settlement_knowledge_heads", "dayu_platform.settlement_knowledge_commits",
    "dayu_platform.shadow_ledger_transactions", "dayu_platform.execution_effect_bundles",
)
_PROTECTED = ("dayu_platform.quant_artifacts", v6._REQUESTS, *_ECONOMIC)
_Q0_TABLES = (_CONFIG_TABLE, _BIND_TABLE, _RELEASE_TABLE, _SOURCE_TABLE)
_V6_BEFORE = (
    "c2048607910cb84dd8704ed2ffd2ea876ef260b738ce2c10ebddbcd37967cee6",
    "4e5c227141f29d560226b2674d4fedc43c777329e08deb67a1750d79138031d4",
    "8f6db31cf0107d3961240a40f98881c728e0f29c08e3c6b111ce122715970e3b",
)
_V6_AFTER = (
    "7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921",
    "4baa4c79258eba347734b77fb68df83f81141232069ba493022afb203927f8d1",
    "adbb945140dff5ca5fd9fd67d0b2e0aeba8752782b4232f3cad7b17b9707f745",
)
_V6_ROUTINES = text("""
    SELECT to_jsonb(p)-'prosrc',encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
    FROM pg_catalog.pg_proc p
    WHERE p.pronamespace='dayu_shadow_execution'::pg_catalog.regnamespace
      AND p.proname IN ('execute_request_v1','issue_request_v1','lookup_request_v1')
    ORDER BY p.proname
""")
_NATIVE_BIND = text(f"""
    SELECT b.binding_kind,b.producer_rule_version,b.config_version,b.config_hash,
           b.request_record_sha256,b.created_at,b.xmin::text,
           q.request_record_sha256,q.created_at,q.xmin::text,dayu_shadow_execution._request_hash_v1(q)
    FROM {_BIND_TABLE} b JOIN {v6._REQUESTS} q USING (tenant_id,request_id)
    WHERE (b.tenant_id,b.request_id)=(:tenant,:request)
""")
_SOURCE_ASSERT = text("""
    SELECT dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
       :tenant,CAST(:identity AS json),CAST(:config_hash AS char(64)))
""")
_ORIGINAL_RECEIPT = text(f"""
    SELECT q.inline_bytes,q.producer_receipt_bytes,q.state,q.row_version,
           q.artifact_content_sha256,q.producer_receipt_sha256,c.config_hash,c.producer_receipt_sha256,
           c.producer_body_sha256,c.is_current,c.row_version,r.issuer_profile_sha256,
           r.publisher_login::text,r.publisher_login_oid,r.config_body_sha256,r.config_hash,
           dayu_shadow_execution._shadow_fill_config_receipt_v1(r,q.artifact_content_sha256)
    FROM {_RELEASE_TABLE} r JOIN {_CONFIG_TABLE} c USING (tenant_id,producer_rule_version,config_version)
    JOIN dayu_platform.quant_artifacts q
      ON (q.tenant_id,q.artifact_id,q.artifact_version,q.artifact_content_sha256)
        =(c.tenant_id,c.config_artifact_id,c.config_artifact_version,c.config_artifact_content_sha256)
    WHERE r.tenant_id=:tenant AND r.config_version=:version
""")
_LEGACY_RELEASE = text(f"""
    INSERT INTO {_RELEASE_TABLE} (
      tenant_id,producer_rule_version,config_version,artifact_id,artifact_version,
      config_body_sha256,config_hash,issuer_profile_sha256,publisher_login
    ) VALUES (:tenant,1,:version,:artifact,1,:body,:config_hash,:profile,:login)
""")


@dataclass(frozen=True, slots=True)
class _Candidate:
    """合成配置的原 canonical bytes、工件键以及独立摘要。"""

    version: int
    artifact: UUID
    file: Path
    raw: bytes
    digest: str


@contextmanager
def _login(admin: Engine, label: str) -> Iterator[tuple[Engine, str]]:
    """建立隔离的真实普通登录并关闭对应连接，失败时传播数据库异常。"""
    login = f"dayu_q0_{label}_{uuid4().hex}"
    secret = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(f'CREATE ROLE "{login}" LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE '
                             f"NOREPLICATION NOBYPASSRLS PASSWORD '{secret}'")
    engine = create_engine(admin.url.set(username=login, password=secret), poolclass=NullPool, hide_parameters=True)
    try:
        yield engine, login
    finally:
        engine.dispose()


def _command(
    engine: Engine, database: str, tenant: UUID, verb: str, args: list[str], *, publisher: bool = False,
) -> CompletedProcess[str]:
    """按指定实际登录运行独立 Q0 CLI，返回退出结果，启动失败时传播异常。"""
    return r21._run(_CLI, _PUBLISH_DSN if publisher else _ADMIN_DSN, engine.url.render_as_string(hide_password=False),
                    [verb, "--database", database, "--tenant-id", str(tenant), *args])


def _installed(result: CompletedProcess[str]) -> None:
    """验证成功 CLI 只返回冻结的十二项有序 SHA；状态或摘要异常时失败。"""
    assert result.returncode == 0, "Q0 owner install did not succeed"
    assert result.stdout == f"SHADOW_Q0_FILL_OWNER_INSTALLED {_ORDERED_SHA}\n"


def _receipt(result: CompletedProcess[str]) -> dict[str, JsonValue]:
    """读取实际 CLI 产生的一份 JSON 回执，状态或形状不匹配时失败。"""
    assert result.returncode == 0, "Q0 owner command did not commit"
    parsed: JsonValue = loads(result.stdout)
    assert isinstance(parsed, dict)
    return parsed


def _make_candidate(directory: Path, tenant: UUID, market: NativeBuyMarket, version: int) -> _Candidate:
    """以原配置形状和真实市场源构造合成版本，返回独立原摘要，格式或文件失败时抛错。"""
    document, _ = config._config(tenant, [market.quote_source, market.tradability, market.calendar])
    assert isinstance(producer := document["producer"], dict) and isinstance(selection := document["selection"], dict)
    producer["body_sha256"] = _PRODUCER_SHA
    selection["max_quote_age_us"] = min(2_000_000, market.max_quote_age_us)
    document["window"] = {**market.window, "knowledge_cutoff": source_fixture._wire_timestamp(market.cutoff_at)}
    document["config_version"] = version
    raw = codec._canonical(document)
    target = directory / f"q0-config-{version}.json"
    target.write_bytes(raw)
    return _Candidate(version, uuid4(), target, raw, codec._domain_hash("DAYU_FILL_PRODUCER_CONFIG_V1", raw))


def _config_args(candidate: _Candidate) -> list[str]:
    """生成批准或发布所需的原工件全键和 canonical 路径，无外部副作用。"""
    return ["--artifact-id", str(candidate.artifact), "--artifact-version", "1", "--config-file", str(candidate.file)]


def _activate_args(candidate: _Candidate, expected: tuple[int, int, int] | None) -> list[str]:
    """返回首代或精确 CAS 参数，输入版本错误由后端原约束处理。"""
    args = ["--rule-version", "1", "--config-version", str(candidate.version)]
    if expected is not None:
        for field, value in zip(("rule-version", "config-version", "row-version"), expected, strict=True):
            args.extend((f"--expected-{field}", str(value)))
    return args


def _source_args(directory: Path, candidate: _Candidate, identity: dict[str, JsonValue], raw: bytes) -> list[str]:
    """持久化独立审批输入，向模组传入 exact typed 10 键和实际原始字节 SHA。"""
    file = directory / f"q0-source-{identity['artifact_id']}.json"
    file.write_bytes(codec._canonical(identity))
    return ["--rule-version", "1", "--config-version", str(candidate.version),
            "--source-file", str(file), "--inline-sha256", sha256(raw).hexdigest()]


def _rows(cold: Engine, tenant: UUID, relations: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    """从新物理只读后端观察真实行及其版本，查询出错时传播异常。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        return _read_economic_rows(conn, tenant, relations)


def _canonical_closure(
    cold: Engine, tenant: UUID, market: NativeBuyMarket,
) -> tuple[tuple[dict[str, JsonValue], bytes], ...]:
    """按已持久的三个根与其原有序来源建立独立见证。父字节或回执缺失时失败。"""
    direct = (market.quote_source, market.tradability, market.calendar)
    identities = {str(source["artifact_id"]): source for source in direct}
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        for root in direct[:2]:
            artifact = _read_source(conn, tenant, root)
            raw = artifact["inline_bytes"]
            assert isinstance(raw, bytes)
            document: JsonValue = loads(raw)
            assert isinstance(document, dict) and isinstance(sources := document["sources"], dict)
            assert isinstance(members := sources["sources"], list)
            for member in members:
                assert isinstance(member, dict)
                identity = {key: value for key, value in member.items() if key not in ("ordinal", "role")}
                assert identities.setdefault(str(identity["artifact_id"]), identity) == identity
        proved: list[tuple[dict[str, JsonValue], bytes]] = []
        for identity in identities.values():
            row = _read_source(conn, tenant, identity)
            assert isinstance(raw := row["inline_bytes"], bytes) and isinstance(receipt := row["producer_receipt_bytes"], bytes)
            assert sha256(receipt).hexdigest() == identity["producer_receipt_sha256"]
            proved.append((identity, raw))
    return tuple(proved)


def _assert_origin(
    cold: Engine, tenant: UUID, publisher: str, candidate: _Candidate, expected_state: tuple[bool, int],
) -> None:
    """用独立物理后端和原 PG canonical encoder 核 Q02、registry 和原发行批准。不一致时失败。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        row = conn.execute(_ORIGINAL_RECEIPT, {"tenant": tenant, "version": candidate.version}).one()
        oid = conn.execute(text("SELECT oid FROM pg_catalog.pg_roles WHERE rolname=:name"), {"name": publisher}).scalar_one()
    inline, receipt, state, version, content_sha, receipt_sha, config_hash, registry_receipt, body, current, cas, profile, \
        login, bound_oid, release_body, release_hash, encoded = row
    assert isinstance(receipt, bytes)
    assert (state, version, inline, content_sha) == ("SEALED", 2, candidate.raw, sha256(candidate.raw).hexdigest())
    assert receipt == encoded and sha256(receipt).hexdigest() == receipt_sha == registry_receipt
    assert (config_hash, release_hash, body, release_body, current, cas, profile, login, bound_oid) == (
        candidate.digest, candidate.digest, _PRODUCER_SHA, _PRODUCER_SHA, *expected_state, _PROFILE_SHA, publisher, oid,
    )
    decoded: JsonValue = loads(receipt)
    assert isinstance(decoded, dict) and codec._canonical(decoded) == receipt
    assert isinstance(profile_doc := decoded["profile"], dict) and profile_doc["profile_binding_sha256"] == _PROFILE_SHA
    assert decoded["config_hash"] == candidate.digest


def _binding(cold: Engine, request: Row, candidate: _Candidate) -> tuple[str | int | bool | UUID | datetime | None, ...]:
    """核原请求行、持久 CONFIG 绑定的确切哈希及创建时点，返回物理投影供跨代比较。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        row = conn.execute(_NATIVE_BIND, request).one()
    assert row[:4] == ("CONFIG", 1, candidate.version, candidate.digest)
    assert row[4] == row[7] == row[10]
    assert isinstance(row[5], datetime) and isinstance(row[8], datetime) and row[5] >= row[8]
    return tuple(row)


def _issue(app: Engine, request: Row, *, replay: bool = False) -> None:
    """使用真实 APP 登录签发原请求，必要时查找重放，键不一致时失败。"""
    with app.begin() as conn:
        v6._tenant(conn, request)
        if replay:
            assert conn.execute(v6._LOOKUP, request).scalar_one() == request["request"]
        assert conn.execute(v6._ISSUE, request).scalar_one() == request["request"]


def _assert_producer_unavailable(app: Engine, cold: Engine, tenant: UUID, request: Row) -> None:
    """真实领取签发请求并调用原 execute，验证未安装 producer 不产生经济写入。"""
    worker_id = "synthetic-q0-owner-worker"
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker_id).to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    claim = store.claim(scope, worker_id)
    assert claim is not None and claim.job_id == request["job"]
    before = _rows(cold, tenant, (*_PROTECTED, _BIND_TABLE))
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        assert conn.exec_driver_sql("""
            SELECT to_regprocedure('dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)')
        """).scalar_one() is None
    v6._assert_rejected(app, v6._EXECUTE, {
        **request, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
    }, "55000", "SHADOW_PRODUCER_UNAVAILABLE")
    assert _rows(cold, tenant, (*_PROTECTED, _BIND_TABLE)) == before


def _assert_installed_catalog(cold: Engine, before: tuple[tuple[JsonValue, str], ...]) -> None:
    """核验三个原生 v6 例程只改批准正文，原 AFTER INSERT 和四表物理守卫均存在。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        after = tuple(tuple(row) for row in conn.execute(_V6_ROUTINES))
        assert tuple(row[1] for row in after) == _V6_AFTER
        assert tuple(row[0] for row in after) == tuple(row[0] for row in before)
        assert conn.exec_driver_sql("""
            SELECT t.tgtype,t.tgenabled::text,t.tgisinternal,t.tgnargs,t.tgqual IS NULL,t.tgconstraint,
                   p.oid='dayu_fill_control._bind_fill_request_config_v1()'::pg_catalog.regprocedure,
                   pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef
            FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
            WHERE t.tgrelid='dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regclass
              AND t.tgname='bind_fill_request_config_v1'
        """).one() == (5, "A", False, 0, True, 0, True, v6._OWNER, True)
        for table in _Q0_TABLES:
            protected = conn.execute(text("""
                SELECT c.relrowsecurity,c.relforcerowsecurity,
                       count(k.oid) FILTER (WHERE k.contype='p' AND k.convalidated),
                       count(k.oid) FILTER (WHERE k.contype='f' AND k.convalidated)
                FROM pg_catalog.pg_class c LEFT JOIN pg_catalog.pg_constraint k ON k.conrelid=c.oid
                WHERE c.oid=CAST(:relation AS pg_catalog.regclass)
                GROUP BY c.oid
            """), {"relation": table}).one()
            assert protected[:3] == (True, True, 1) and protected[3] >= 1
        assert conn.exec_driver_sql("""
            SELECT pg_get_expr(i.indpred,i.indrelid) FROM pg_catalog.pg_index i
            WHERE i.indexrelid='dayu_fill_control.producer_config_v1_current'::pg_catalog.regclass
              AND i.indisunique AND i.indisvalid
        """).scalar_one() == "is_current"


def _assert_absent(cold: Engine, *, partial: bool = False) -> None:
    """证明失败安装保留原目录，只有测试预置的 partial schema 可存在。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        got = conn.exec_driver_sql("""
            SELECT to_regnamespace('dayu_fill_control') IS NOT NULL,
                   to_regnamespace('dayu_fill_source'),to_regrole('dayu_shadow_fill_publisher'),
                   to_regclass('dayu_fill_control.request_config_binding_v1')
        """).one()
        assert got == (partial, None, None, None)
        assert tuple(row[1] for row in conn.execute(_V6_ROUTINES)) == _V6_BEFORE


def _refuse_incomplete_config(
    admin: Engine, cold: Engine, database: str, tenant: UUID, candidate: _Candidate, directory: Path,
) -> None:
    """拒绝合法 JSON 字节中作用上无效的原配置，保留同一版本待后续完整配置批准。"""
    source: JsonValue = loads(candidate.raw)
    assert isinstance(source, dict) and isinstance(settlement := source["settlement"], dict)
    bad = directory / "q0-invalid-config.json"
    # JSON true 合法，但原整数型微秒字段不能从布尔值取得。
    bad.write_bytes(codec._canonical({**source, "settlement": {**settlement, "deadline_after_open_us": True}}))
    existing = _rows(cold, tenant, _Q0_TABLES)
    r21._assert_cli_refused(_command(admin, database, tenant, "approve-release", [*_config_args(candidate)[:-1], str(bad)]))
    assert _rows(cold, tenant, _Q0_TABLES) == existing


def _assert_native_tradability_cutoff(cold: Engine, tenant: UUID, market: NativeBuyMarket, candidate: _Candidate) -> None:
    """原生 SQL 直接验证真实文件；只改知识时点的一份临时投影应在原截点条件拒绝。"""
    config_document: JsonValue = loads(candidate.raw)
    assert isinstance(config_document, dict)
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        artifact = _read_source(conn, tenant, market.tradability)
        assert isinstance(raw := artifact["inline_bytes"], bytes)
        document: JsonValue = loads(raw)
        assert isinstance(document, dict) and isinstance(knowledge := document["knowledge"], dict)
        params = {
            "tenant": tenant, "schema": codec._canonical(document["schema"]).decode(),
            "sources": codec._canonical(document["sources"]).decode(),
            "calendar": codec._canonical(config_document["calendar"]).decode(),
            "window": codec._canonical(config_document["window"]).decode(),
        }
        assert conn.execute(_CHECK_TRADABILITY, {**params, "knowledge": codec._canonical(knowledge).decode()}).one()[-1] is True
        late = {**knowledge, "as_of_at": source_fixture._wire_timestamp(market.cutoff_at + timedelta(microseconds=1))}
        assert conn.execute(_CHECK_TRADABILITY, {**params, "knowledge": codec._canonical(late).decode()}).one()[-1] is False


def _refuse_persisted_source_drift(
    admin: Engine, cold: Engine, database: str, tenant: UUID, market: NativeBuyMarket, candidate: _Candidate,
    directory: Path,
) -> None:
    """改变原生合成市场回执后断言同一实际审批失败，恢复后读回原审批。字节或状态失配时失败。"""
    identity = market.quote_source
    key = r21._artifact_identity(tenant, identity)
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        inline, producer_receipt = conn.execute(r21._ARTIFACT_BYTES, key).one()
        assert isinstance(inline, bytes) and isinstance(producer_receipt, bytes)
    source_args = _source_args(directory, candidate, identity, inline)
    existing = _rows(cold, tenant, _Q0_TABLES)
    corrupted = producer_receipt + b" "
    r21._replace_synthetic_artifact_bytes(admin, key, "producer_receipt_bytes", corrupted)
    try:
        with cold.begin() as conn:
            conn.exec_driver_sql(_RO)
            assert conn.execute(r21._ARTIFACT_BYTES, key).one().producer_receipt_bytes == corrupted
        r21._assert_cli_refused(_command(admin, database, tenant, "approve-source", source_args))
        assert _rows(cold, tenant, _Q0_TABLES) == existing
    finally:
        r21._replace_synthetic_artifact_bytes(admin, key, "producer_receipt_bytes", producer_receipt)
    _receipt(_command(admin, database, tenant, "approve-source", source_args))
    assert _rows(cold, tenant, _Q0_TABLES) == existing


def _prove_release_and_sources(
    admin: Engine, cold: Engine, publisher: Engine, login: str, database: str, tenant: UUID,
    candidate: _Candidate, closure: tuple[tuple[dict[str, JsonValue], bytes], ...], temp: Path,
    *, unrelated: tuple[dict[str, JsonValue], bytes] | None = None,
) -> None:
    """用真实批准人和发布者交替履行发行与来源许可，验证未发布或绕过闭包均无写入。"""
    config_args = _config_args(candidate)
    identity, raw = closure[0]
    source_args = _source_args(temp, candidate, identity, raw)
    initial = _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts"))
    r21._assert_cli_refused(_command(publisher, database, tenant, "publish", config_args, publisher=True))
    assert _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts")) == initial
    release = _receipt(_command(admin, database, tenant, "approve-release", config_args))
    assert {name: release[name] for name in (
        "tenant_id", "producer_rule_version", "config_version", "artifact_id", "artifact_version",
        "config_hash", "issuer_profile_sha256", "publisher_login",
    )} == {
        "tenant_id": str(tenant), "producer_rule_version": 1, "config_version": candidate.version,
        "artifact_id": str(candidate.artifact), "artifact_version": 1, "config_hash": candidate.digest,
        "issuer_profile_sha256": _PROFILE_SHA, "publisher_login": login,
    }
    approved = _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts"))
    assert _receipt(_command(admin, database, tenant, "approve-release", config_args)) == release
    r21._assert_cli_refused(_command(admin, database, tenant, "approve-source", source_args))
    assert _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts")) == approved

    published = _receipt(_command(publisher, database, tenant, "publish", config_args, publisher=True))
    assert (published["config_hash"], published["is_current"], published["row_version"]) == (candidate.digest, False, 0)
    _assert_origin(cold, tenant, login, candidate, (False, 0))
    before_sources = _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts"))
    assert _receipt(_command(publisher, database, tenant, "publish", config_args, publisher=True)) == published
    if unrelated is not None:
        r21._assert_cli_refused(_command(admin, database, tenant, "approve-source", _source_args(temp, candidate, *unrelated)))
    r21._assert_cli_refused(_command(admin, database, tenant, "approve-source", [*source_args[:-1], "f" * 64]))
    r21._assert_cli_refused(_command(publisher, database, tenant, "approve-source", source_args))
    assert _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts")) == before_sources
    native_scope: Row = {"tenant": tenant, "identity": codec._canonical(identity).decode(), "config_hash": candidate.digest}
    v6._assert_rejected(admin, _SOURCE_ASSERT, native_scope, "23514", "SHADOW_FILL_SOURCE_APPROVAL_INVALID")
    for member, inline in closure:
        args = _source_args(temp, candidate, member, inline)
        observed = _receipt(_command(admin, database, tenant, "approve-source", args))
        assert observed == {
            "tenant_id": str(tenant), "config_hash": candidate.digest, "artifact_id": member["artifact_id"],
            "artifact_version": member["artifact_version"], "inline_bytes_sha256": sha256(inline).hexdigest(),
            "producer_receipt_sha256": member["producer_receipt_sha256"],
        }
    sealed = _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts"))
    assert len(sealed[_SOURCE_TABLE]) - len(before_sources[_SOURCE_TABLE]) == len(closure)
    _receipt(_command(admin, database, tenant, "approve-source", source_args))
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        v6._tenant(conn, {"tenant": tenant})
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        for member, _ in closure:
            conn.execute(_SOURCE_ASSERT, {**native_scope, "identity": codec._canonical(member).decode()}).one()
    assert _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts")) == sealed


@pytest.mark.parametrize("retain_request", (False, True), ids=("two-generations", "reject-old-request"))
def test_shadow_q0_owner_cli_binds_two_generations_without_executing_a_producer(
    empty_research_pg: tuple[research.PlatformCluster, Engine, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    retain_request: bool,
) -> None:
    """执行真实原生安装、发行、来源审批和应用签发，绑定身份、字节或权限失配时失败。"""
    _, admin, database = empty_research_pg
    archive = research._archive_root()
    with ExitStack() as cleanup:
        cold = create_engine(admin.url, poolclass=NullPool, hide_parameters=True)
        cleanup.callback(cold.dispose)
        research_result = research._run_installer(admin, database, archive)
        assert research_result.returncode == 0 and research_result.stdout == p1._RESEARCH_INSTALL_OUTPUT
        p1._checked_install_stdout(p1._launch(admin, database, archive))
        original_request, _ = v6._seed_request(admin, enqueue_job=False)
        assert isinstance(tenant := original_request["tenant"], UUID)
        foreign = uuid4()
        with admin.begin() as conn:
            conn.execute(r21._ACTIVE_ORG, {"tenant": foreign, "slug": f"q0-foreign-{foreign.hex}"})
        app, app_login = cleanup.enter_context(_login(admin, "app"))
        publisher, login = cleanup.enter_context(_login(admin, "publisher"))
        with admin.begin() as conn:
            conn.exec_driver_sql(f'GRANT {_APP_ROLE} TO "{app_login}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')
        event.listen(app, "begin", v6._assume_app_role)
        reviewer_name, runner_name = (f"dayu_q0_{suffix}_{uuid4().hex}" for suffix in ("review", "run"))
        reviewer, runner = r21._login(admin, reviewer_name), r21._login(admin, runner_name)
        cleanup.callback(reviewer.dispose)
        cleanup.callback(runner.dispose)
        r21._install_output(r21._install(admin, database, archive, tenant, reviewer_name, runner_name))
        install_args = ["--archive-root", str(archive), "--publisher", login]
        before_no_review = _rows(cold, tenant, _PROTECTED)
        r21._assert_cli_refused(_command(admin, database, tenant, "install", install_args))
        _assert_absent(cold)
        assert r21._observed_approvals(cold, tenant) == ((), ())
        assert _rows(cold, tenant, _PROTECTED) == before_no_review
        members, _ = r21._stage_cohort(admin, tenant, monkeypatch)
        r21_member = members[0]
        for member in members:
            for is_reference in (False, True):
                approved = r21._approval_cli(reviewer, member.approval(reference=is_reference), reference=is_reference)
                r21._assert_committed(approved, cold, member, reference=is_reference)
        retained_r21 = r21._observed_approvals(cold, tenant)
        assert tuple(map(len, retained_r21)) == (3, 3)
        with cold.begin() as conn:
            conn.exec_driver_sql(_RO)
            before_v6 = tuple(tuple(row) for row in conn.execute(_V6_ROUTINES))
            before_catalog = p1._preserved_research_catalog(conn)
            approved_policy = dict(conn.execute(text("""
                SELECT * FROM dayu_platform.quant_policy_snapshots
                WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)=
                      (:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
            """), r21_member.unit).mappings().one())
            p2_marker = conn.execute(r21._INSTALL_MARKER, {"schema": "dayu_shadow_o16"}).scalar_one()
        assert tuple(row[1] for row in before_v6) == _V6_BEFORE
        before_install = _rows(cold, tenant, _PROTECTED)
        assert before_install[v6._REQUESTS] == ()
        if retain_request:
            old_request = binding._seed_additional_job(admin, original_request)
            _issue(app, old_request)
            retained = _rows(cold, tenant, _PROTECTED)
            assert len(retained[v6._REQUESTS]) == 1
            r21._assert_cli_refused(_command(admin, database, tenant, "install", install_args))
            _assert_absent(cold)
            assert _rows(cold, tenant, _PROTECTED) == retained
            assert r21._observed_approvals(cold, tenant) == retained_r21
            return

        r21._assert_cli_refused(_command(admin, database, tenant, "install", [
            "--archive-root", str(tmp_path), "--publisher", login,
        ]))
        _assert_absent(cold)
        with admin.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA dayu_fill_control")
        r21._assert_cli_refused(_command(admin, database, tenant, "install", install_args))
        _assert_absent(cold, partial=True)
        with admin.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA dayu_fill_control")
        with cold.begin() as conn:
            conn.exec_driver_sql(_RO)
            original_marker = conn.execute(r21._INSTALL_MARKER, {"schema": "dayu_o08_stage"}).scalar_one()
            assert isinstance(original_marker, str)
            prefix, ordered, catalog = original_marker.split(":")
            assert ordered == p1._INSTALL_SOURCE_SHA256
        with admin.begin() as conn:
            wrong_marker = Literal(f"{prefix}:{'a' * 64}:{catalog}").as_string()
            conn.exec_driver_sql(f"COMMENT ON SCHEMA dayu_o08_stage IS {wrong_marker}")
        try:
            r21._assert_cli_refused(_command(admin, database, tenant, "install", install_args))
            _assert_absent(cold)
            with cold.begin() as conn:
                conn.exec_driver_sql(_RO)
                assert conn.execute(r21._INSTALL_MARKER, {"schema": "dayu_o08_stage"}).scalar_one() == (
                    f"{prefix}:{'a' * 64}:{catalog}"
                )
        finally:
            with admin.begin() as conn:
                conn.exec_driver_sql(f"COMMENT ON SCHEMA dayu_o08_stage IS {Literal(original_marker).as_string()}")
        issue_signature = "dayu_shadow_execution.issue_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)"
        with admin.begin() as conn:
            conn.exec_driver_sql(f"ALTER FUNCTION {issue_signature} SET row_security TO off")
        try:
            r21._assert_cli_refused(_command(admin, database, tenant, "install", install_args))
            _assert_absent(cold)
        finally:
            with admin.begin() as conn:
                conn.exec_driver_sql(f"ALTER FUNCTION {issue_signature} SET row_security TO on")
        with admin.begin() as conn:
            assert conn.execute(r21._DEFAULT_SCHEMA_CREATE).scalar_one() is False
            conn.exec_driver_sql("ALTER DEFAULT PRIVILEGES FOR ROLE postgres GRANT CREATE ON SCHEMAS TO dayu_platform_app")
        try:
            r21._assert_cli_refused(_command(admin, database, tenant, "install", install_args))
            _assert_absent(cold)
        finally:
            with admin.begin() as conn:
                conn.exec_driver_sql("ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE CREATE ON SCHEMAS FROM dayu_platform_app")
                assert conn.execute(r21._DEFAULT_SCHEMA_CREATE).scalar_one() is False
        assert _rows(cold, tenant, _PROTECTED) == before_install

        _installed(_command(admin, database, tenant, "install", install_args))
        _installed(_command(admin, database, tenant, "install", install_args))
        _assert_installed_catalog(cold, before_v6)
        assert _rows(cold, tenant, _PROTECTED) == before_install
        assert r21._observed_approvals(cold, tenant) == retained_r21
        with cold.begin() as conn:
            conn.exec_driver_sql(_RO)
            assert p1._preserved_research_catalog(conn) == before_catalog
            assert conn.execute(r21._INSTALL_MARKER, {"schema": "dayu_shadow_o16"}).scalar_one() == p2_marker

        market = prepare_native_buy_market(admin, approved_policy)
        closure = _canonical_closure(cold, tenant, market)
        v1, v2, bad = (_make_candidate(tmp_path, tenant, market, version) for version in (1, 2, 3))
        _assert_native_tradability_cutoff(cold, tenant, market, v1)
        member, raw = closure[-1]
        assert isinstance(member_schema := member["schema_name"], str)
        with admin.begin() as conn:
            v6._tenant(conn, {"tenant": tenant})
            unrelated = source_fixture._artifact(conn, tenant, member_schema, raw)
            assert conn.execute(_LEGACY_RELEASE, {
                "tenant": tenant, "version": bad.version, "artifact": bad.artifact, "body": _PRODUCER_SHA,
                "config_hash": bad.digest, "profile": "a" * 64, "login": login,
            }).rowcount == 1
        bad_before = _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts"))
        for verb, engine, publisher_flag in (("approve-release", admin, False), ("publish", publisher, True)):
            r21._assert_cli_refused(_command(engine, database, tenant, verb, _config_args(bad), publisher=publisher_flag))
        for rejected in (app, reviewer, runner):
            r21._assert_cli_refused(_command(rejected, database, tenant, "publish", _config_args(v1), publisher=True))
        r21._assert_cli_refused(_command(publisher, database, foreign, "publish", _config_args(v1), publisher=True))
        assert _rows(cold, tenant, (*_Q0_TABLES, "dayu_platform.quant_artifacts")) == bad_before

        first = binding._seed_additional_job(admin, original_request)
        no_config = _rows(cold, tenant, (v6._REQUESTS, _BIND_TABLE))
        assert tuple(no_config.values()) == ((), ())
        v6._assert_rejected(app, v6._ISSUE, first, "55000", _CAS_UNAVAILABLE)
        assert _rows(cold, tenant, (v6._REQUESTS, _BIND_TABLE)) == no_config
        _refuse_incomplete_config(admin, cold, database, tenant, v1, tmp_path)
        _prove_release_and_sources(admin, cold, publisher, login, database, tenant, v1, closure, tmp_path,
                                   unrelated=(unrelated, raw))
        _refuse_persisted_source_drift(admin, cold, database, tenant, market, v1, tmp_path)
        r21._assert_cli_refused(_command(publisher, database, tenant, "activate", _activate_args(bad, None), publisher=True))
        v6._assert_rejected(app, v6._ISSUE, first, "55000", _CAS_UNAVAILABLE)
        assert _rows(cold, tenant, (v6._REQUESTS, _BIND_TABLE)) == no_config
        _receipt(_command(publisher, database, tenant, "activate", _activate_args(v1, None), publisher=True))
        _assert_origin(cold, tenant, login, v1, (True, 1))
        _issue(app, first)
        first_binding = _binding(cold, first, v1)
        _assert_producer_unavailable(app, cold, tenant, first)

        _prove_release_and_sources(admin, cold, publisher, login, database, tenant, v2, closure, tmp_path)
        pre_cas = _rows(cold, tenant, (*_Q0_TABLES, *_PROTECTED))
        r21._assert_cli_refused(_command(publisher, database, tenant, "activate", _activate_args(v2, (1, 1, 0)), publisher=True))
        assert _rows(cold, tenant, (*_Q0_TABLES, *_PROTECTED)) == pre_cas
        _receipt(_command(publisher, database, tenant, "activate", _activate_args(v2, (1, 1, 1)), publisher=True))
        _assert_origin(cold, tenant, login, v1, (False, 2))
        _assert_origin(cold, tenant, login, v2, (True, 1))
        second = binding._seed_additional_job(admin, original_request)
        _issue(app, second)
        second_binding = _binding(cold, second, v2)
        issued = _rows(cold, tenant, (*_Q0_TABLES, *_PROTECTED))
        assert len(issued[_BIND_TABLE]) == len(issued[v6._REQUESTS]) == 2
        _issue(app, first, replay=True)
        _issue(app, second, replay=True)
        assert _binding(cold, first, v1) == first_binding and _binding(cold, second, v2) == second_binding
        assert _rows(cold, tenant, (*_Q0_TABLES, *_PROTECTED)) == issued
        assert r21._observed_approvals(cold, tenant) == retained_r21
        assert _rows(cold, tenant, _ECONOMIC) == {table: before_install[table] for table in _ECONOMIC}
