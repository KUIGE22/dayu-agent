"""在隔离 PostgreSQL 验证受保护配置发布及实际 v6 请求绑定。"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import JobEnqueueRequest, build_canonical_document, job_enqueue_request_fingerprint
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as inputs
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_PLAN = inputs._PLAN
_RELEASE_SHA = "b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3"
_BINDING_SHA = "0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1"
_PUBLISHER_SHA = "e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c"
_HOOK_SHA = "3745c9aa84de5c67ccb23ec4384f9747c090233d53b462096c784ba1373a2a52"
_ROLE = "dayu_shadow_fill_publisher"
_WRITER = "dayu_shadow_fill_artifact_writer"
_WRITE_SIGNATURE = (
    "dayu_shadow_execution._write_shadow_fill_config_artifact_v1(uuid,uuid,bigint,bytea,char(64),bytea,char(64))"
)
_REGISTRY = "dayu_fill_control.producer_config_v1"
_BINDINGS = "dayu_fill_control.request_config_binding_v1"
_APPROVALS = "dayu_fill_source.release_approvals_v1"
_CONFIG_DOMAIN = "DAYU_FILL_PRODUCER_CONFIG_V1"
_UNAVAILABLE = "SHADOW_FILL_CONFIG_UNAVAILABLE"
_ACTIVATION_CONFLICT = "SHADOW_FILL_CONFIG_ACTIVATION_CONFLICT"
_PUBLISH = text("""
    SELECT pg_catalog.to_jsonb(x)
    FROM dayu_shadow_execution.publish_shadow_fill_config_v1(:tenant,:artifact,:artifact_version,:config_bytes) x
""")
_ACTIVATE = text("""
    SELECT pg_catalog.to_jsonb(x)
    FROM dayu_shadow_execution.activate_shadow_fill_config_v1(
        :tenant,:rule,:version,:expected_rule,:expected_config,:expected_row_version
    ) x
""")
_RESOLVE = text("""
    SELECT pg_catalog.to_jsonb(x)
    FROM dayu_fill_control._resolve_fill_request_config_v1(:tenant,:request) x
""")
_BINDING = text(f"""
    SELECT pg_catalog.to_jsonb(x) FROM {_BINDINGS} x
    WHERE (x.tenant_id,x.request_id)=(:tenant,:request)
""")
_TRACKED_TABLES = (
    "dayu_platform.quant_artifacts", _REGISTRY, _BINDINGS, _APPROVALS, v6._REQUESTS,
    "dayu_platform.execution_effect_bundles", "dayu_platform.shadow_ledger_transactions",
    "dayu_platform.shadow_orders", "dayu_platform.shadow_fills",
)


def _install(admin: Engine) -> None:
    """按依赖顺序安装固定来源、发布和绑定候选。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
    Returns:
        无。
    Raises:
        AssertionError: 任一候选 SQL 摘要漂移。
        DBAPIError: 原生目录安装失败。
    """
    with admin.begin() as conn:
        for path, digest in (
            (market._SQL, market._SQL_SHA), (config._SOURCE, config._SOURCE_SHA),
            (_PLAN / "shadow-fill-config-release.sql", _RELEASE_SHA),
            (_PLAN / "shadow-fill-config-binding.sql", _BINDING_SHA),
            (_PLAN / "shadow-fill-config-publisher.sql", _PUBLISHER_SHA),
            (_PLAN / "shadow-fill-config-request-hooks.sql", _HOOK_SHA),
        ):
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(text("""
            SELECT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls),
                   pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1),
                   pg_catalog.has_any_column_privilege('dayu_platform_app','dayu_platform.quant_artifacts','INSERT'),
                   pg_catalog.has_any_column_privilege(:publisher,'dayu_platform.quant_artifacts','INSERT')
            FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
            WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"publisher": _ROLE, "signature": _WRITE_SIGNATURE}).one() == (
            False, _WRITER, True, [v6._OWNER], False, False,
        )


@contextmanager
def _publisher_engine(admin: Engine) -> Iterator[tuple[Engine, str]]:
    """创建受限可信发布连接并清理该合成登录。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
    Yields:
        独立登录引擎及其数据库身份，使用时必须显式 SET LOCAL ROLE。
    Raises:
        DBAPIError: 数据库角色创建、清理或授权失败。
    """
    login = f"dayu_fixture_fill_publisher_{token_hex(8)}"
    secret = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE ROLE "{login}" LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE '
            f"NOREPLICATION NOBYPASSRLS PASSWORD '{secret}'",
        )
        conn.exec_driver_sql(f'GRANT {_ROLE} TO "{login}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')
    publisher = create_engine(admin.url.set(username=login, password=secret), hide_parameters=True)
    try:
        yield publisher, login
    finally:
        publisher.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')


def _scope_publisher(conn: Connection, params: Row) -> None:
    """在一次实际登录事务内选用发布角色和原租户。

    Args:
        conn: 发布连接。
        params: 包含合成租户 UUID 的绑定值。
    Returns:
        无。
    Raises:
        DBAPIError: 发布者角色或租户配置失败。
    """
    conn.exec_driver_sql(f"SET LOCAL ROLE {_ROLE}")
    v6._tenant(conn, params)


def _seed_additional_job(admin: Engine, original: Row) -> Row:
    """复用原 tenant、actor、proposal 与已存在的真实定义，构造独立 v6 Job。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
        original: v6 合成夹具第一次签发使用的真实输入。
    Returns:
        同一源提案下的新请求及其 Job 绑定参数。
    Raises:
        AssertionError: 原定义或数据库时钟类型失配。
        DBAPIError: 原生 Job 持久约束拒绝。
    """
    request, job = uuid4(), uuid4()
    params = {**original, "request": request, "job": job}
    version = params["proposal_version"]
    assert isinstance(version, int)
    payload = build_canonical_document(
        {"proposal_id": str(params["proposal"]), "proposal_sha256": str(params["proposal_sha"]),
         "proposal_version": version, "request_id": str(request), "schema_version": 1},
        schema_name=v6._DESCRIPTOR.payload_schema_name, schema_version=v6._DESCRIPTOR.payload_schema_version,
    )
    with admin.begin() as conn:
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        enqueue = JobEnqueueRequest(
            v6._DESCRIPTOR, f"shadow-execution/v1/{request}", payload, stamp, stamp + timedelta(seconds=119),
        )
        conn.execute(text("""
            INSERT INTO dayu_platform.job_runs (
                id,tenant_id,definition_id,idempotency_key,request_fingerprint,payload_bytes,payload_sha256,
                state,available_at,deadline_at,created_at,updated_at,original_available_at,
                request_payload_schema_name,request_payload_schema_version
            ) VALUES (
                :job,:tenant,:definition,:key,:fingerprint,:payload,:payload_sha,'ready',:stamp,:deadline,
                :stamp,:stamp,:stamp,:schema,:schema_version
            )
        """), {**params, "key": enqueue.idempotency_key, "fingerprint": job_enqueue_request_fingerprint(enqueue),
               "payload": payload.canonical_bytes, "payload_sha": payload.sha256,
               "stamp": stamp, "deadline": enqueue.deadline_at, "schema": payload.schema_name,
               "schema_version": payload.schema_version})
    return params


def _release(
    conn: Connection, tenant: UUID, login: str, document: dict[str, JsonValue], *, version: int,
) -> Row:
    """以管理员独立提供受信发布许可，准备 publisher 的原生实参。

    Args:
        conn: 隔离管理员事务。
        tenant: 与真实 v6 请求一致的合成租户。
        login: 本数据库的独占发布者登录。
        document: 已按原 config 结构构造的合成文档。
        version: 预置的配置版本。
    Returns:
        受保护发布和激活使用的固定实参。
    Raises:
        DBAPIError: 许可写入违反原生约束。
    """
    raw = codec._canonical({**document, "config_version": version})
    params: Row = {
        "tenant": tenant, "artifact": uuid4(), "artifact_version": 1, "config_bytes": raw, "rule": 1,
        "version": version, "config_hash": codec._domain_hash(_CONFIG_DOMAIN, raw),
        "profile_sha256": config._PROFILE, "body_sha256": config._BODY, "login": login,
    }
    conn.execute(text(f"""
        INSERT INTO {_APPROVALS} (
            tenant_id,producer_rule_version,config_version,artifact_id,artifact_version,
            config_body_sha256,config_hash,issuer_profile_sha256,publisher_login
        ) VALUES (:tenant,:rule,:version,:artifact,:artifact_version,:body_sha256,:config_hash,:profile_sha256,:login)
    """), params)
    return params


def _snapshot(admin: Engine) -> dict[str, tuple[str, ...]]:
    """从独立后台记录受保护配置和经济表的完整物理行。

    Args:
        admin: 隔离管理员引擎。
    Returns:
        每个表按完整 JSON 排序的持久行。
    Raises:
        DBAPIError: 数据库读回失败。
    """
    with admin.connect() as conn:
        return {
            relation: tuple(conn.exec_driver_sql(f"SELECT to_jsonb(x)::text FROM {relation} x ORDER BY 1").scalars())
            for relation in _TRACKED_TABLES
        }


def _activate_params(
    target: Row, *, expected: tuple[int, int, int] | tuple[None, None, None],
) -> Row:
    """为受保护激活添加精确期望前驱。

    Args:
        target: 已注册候选。
        expected: 当前规则、配置和行版本，首次激活全部为空。
    Returns:
        原生 CAS 入口参数。
    Raises:
        无。
    """
    rule, config_version, version = expected
    return {**target, "expected_rule": rule, "expected_config": config_version, "expected_row_version": version}


def _assert_publications(conn: Connection, params: Row, v1: Row, v2: Row) -> None:
    """独立核对两代配置、原生 Q02 及审批登录 OID。

    Args:
        conn: 隔离管理连接。
        params: 原合成租户。
        v1: 最初配置的授权参数。
        v2: 当前配置的授权参数。
    Returns:
        无。
    Raises:
        AssertionError: 注册、切换、回执字节或审批身份不符。
        DBAPIError: 持久读回失败。
    """
    rows = conn.execute(text(f"""
        SELECT c.config_version,c.is_current,c.row_version,c.retired_at IS NOT NULL,
               q.state,q.row_version,q.created_at=q.sealed_at,q.inline_bytes,q.artifact_content_sha256,
               q.producer_receipt_bytes,q.producer_receipt_sha256,c.producer_receipt_sha256,
               a.publisher_login_oid=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=a.publisher_login)
        FROM {_REGISTRY} c
        JOIN {_APPROVALS} a USING (tenant_id,producer_rule_version,config_version)
        JOIN dayu_platform.quant_artifacts q
          ON (q.tenant_id,q.artifact_id,q.artifact_version,q.artifact_content_sha256)=
             (c.tenant_id,c.config_artifact_id,c.config_artifact_version,c.config_artifact_content_sha256)
        WHERE c.tenant_id=:tenant ORDER BY c.config_version
    """), params).all()
    assert len(rows) == 2
    for row, approved, state in zip(rows, (v1, v2), ((1, False, 2, True), (2, True, 1, False)), strict=True):
        assert tuple(row[:7]) == (*state, "SEALED", 2, True)
        content, content_sha, receipt, receipt_sha, retained_receipt_sha, origin_matches = row[7:]
        assert origin_matches is True
        assert isinstance(content, bytes) and isinstance(receipt, bytes)
        assert content == approved["config_bytes"] and sha256(content).hexdigest() == content_sha
        assert sha256(receipt).hexdigest() == receipt_sha == retained_receipt_sha
        receipt_doc = loads(receipt)
        assert codec._canonical(receipt_doc) == receipt
        assert receipt_doc["artifact"]["artifact_id"] == str(approved["artifact"])
        assert receipt_doc["artifact"]["artifact_content_sha256"] == content_sha
        assert receipt_doc["profile"]["profile_binding_sha256"] == approved["profile_sha256"]
        assert receipt_doc["config_hash"] == approved["config_hash"]


def test_protected_fill_config_publish_activate_and_bind_real_v6_request(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """证明两个配置代次各自绑定真实请求，失败及重放保持原物理事实。

    Args:
        shadow_v6_candidate_pg: 原 v6 及窄 Job ACL 的隔离管理和应用引擎。
    Returns:
        无。
    Raises:
        AssertionError: 保护边界、配置代次或持久请求回放失配。
        DBAPIError: 意外的数据库错误。
    """
    admin, app = shadow_v6_candidate_pg
    legacy, _ = v6._seed_request(admin)
    with app.begin() as conn:
        v6._tenant(conn, legacy)
        assert conn.execute(v6._ISSUE, legacy).scalar_one() == legacy["request"]
    _install(admin)
    tenant = legacy["tenant"]
    assert isinstance(tenant, UUID)
    first = _seed_additional_job(admin, legacy)
    second = _seed_additional_job(admin, legacy)

    initial = _snapshot(admin)
    v6._assert_rejected(app, v6._ISSUE, first, "55000", _UNAVAILABLE)
    v6._assert_rejected(app, v6._LOOKUP, legacy, "55000", _UNAVAILABLE)
    v6._assert_rejected(app, v6._ISSUE, legacy, "55000", _UNAVAILABLE)
    assert _snapshot(admin) == initial

    with _publisher_engine(admin) as (publisher, login):
        with admin.begin() as conn:
            parents = [config._seed_parent(conn, tenant, schema) for _, schema in config._PARENT_SCHEMAS]
            document, _ = config._config(tenant, parents)
            v1 = _release(conn, tenant, login, document, version=1)
            v2 = _release(conn, tenant, login, document, version=2)
            invalid = _release(conn, tenant, login, {**document, "unbound_extension": True}, version=3)
        denied = _snapshot(admin)
        v6._assert_rejected(app, _PUBLISH, v1, "42501", "permission denied for function publish_shadow_fill_config_v1")
        with pytest.raises(DBAPIError) as missing_role, publisher.begin() as conn:
            v6._tenant(conn, v1)
            conn.execute(_PUBLISH, v1).one()
        assert isinstance(missing_role.value.orig, PsycopgError) and missing_role.value.orig.sqlstate == "42501"
        with pytest.raises(DBAPIError) as bad, publisher.begin() as conn:
            _scope_publisher(conn, invalid)
            conn.execute(_PUBLISH, invalid).one()
        assert isinstance(bad.value.orig, PsycopgError) and bad.value.orig.sqlstate == "23514"
        assert _snapshot(admin) == denied

        with publisher.begin() as conn:
            _scope_publisher(conn, v1)
            published = conn.execute(_PUBLISH, v1).scalar_one()
        assert isinstance(published, dict) and published["config_hash"] == v1["config_hash"]
        with publisher.begin() as conn:
            _scope_publisher(conn, v1)
            assert conn.execute(_PUBLISH, v1).scalar_one() == published
        v6._assert_rejected(app, v6._ISSUE, first, "55000", _UNAVAILABLE)
        with publisher.begin() as conn:
            _scope_publisher(conn, v1)
            conn.execute(_ACTIVATE, _activate_params(v1, expected=(None, None, None))).one()
        with app.begin() as conn:
            v6._tenant(conn, first)
            assert conn.execute(v6._ISSUE, first).scalar_one() == first["request"]
        with admin.begin() as conn:
            first_binding = conn.execute(_BINDING, first).scalar_one()
        assert isinstance(first_binding, dict) and first_binding["config_version"] == 1

        with publisher.begin() as conn:
            _scope_publisher(conn, v2)
            conn.execute(_PUBLISH, v2).one()
        before_conflict = _snapshot(admin)
        with pytest.raises(DBAPIError) as conflict, publisher.begin() as conn:
            _scope_publisher(conn, v2)
            conn.execute(_ACTIVATE, _activate_params(v2, expected=(1, 1, 0))).one()
        runtime._assert_rejection(conflict.value, "40001", _ACTIVATION_CONFLICT)
        assert _snapshot(admin) == before_conflict
        with publisher.begin() as conn:
            _scope_publisher(conn, v2)
            conn.execute(_ACTIVATE, _activate_params(v2, expected=(1, 1, 1))).one()
            v6._assert_rejected(app, v6._ISSUE, second, "40001", _ACTIVATION_CONFLICT)
            assert _snapshot(admin) == before_conflict
        with admin.begin() as conn:
            _assert_publications(conn, first, v1, v2)

    with app.begin() as conn:
        v6._tenant(conn, second)
        assert conn.execute(v6._ISSUE, second).scalar_one() == second["request"]
        assert conn.execute(v6._LOOKUP, first).scalar_one() == first["request"]
        assert conn.execute(v6._ISSUE, first).scalar_one() == first["request"]
    v6._assert_rejected(app, v6._LOOKUP, legacy, "55000", _UNAVAILABLE)
    v6._assert_rejected(app, v6._ISSUE, legacy, "55000", _UNAVAILABLE)
    with admin.begin() as conn:
        assert conn.execute(_BINDING, legacy).one_or_none() is None
        assert conn.execute(_BINDING, first).scalar_one() == first_binding
        second_binding = conn.execute(_BINDING, second).scalar_one()
        assert isinstance(second_binding, dict) and second_binding["config_version"] == 2
        v6._tenant(conn, first)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        for params, version in ((first, 1), (second, 2)):
            retained = conn.execute(_RESOLVE, params).scalar_one()
            assert isinstance(retained, dict) and retained["config_version"] == version
    assert {name: rows for name, rows in _snapshot(admin).items()
            if name.startswith("dayu_platform.") and name != "dayu_platform.quant_artifacts"} == {
        name: rows for name, rows in initial.items()
        if name.startswith("dayu_platform.") and name != "dayu_platform.quant_artifacts"
    }

    # 临时 owner 端口只抛出可区分的标记，以核对原 execute 的门槛和实际调用顺序。
    producer = "dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)"
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {producer} RETURNS dayu_shadow_execution.shadow_commit_result_v1
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
            AS $$
            BEGIN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SYNTHETIC_PRODUCER_REACHED';
            END;
            $$;
            ALTER FUNCTION {producer} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {producer} FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
        """, execution_options=archive._NO_PARAMETERS)
    try:
        worker = "synthetic-fill-config-worker"
        scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
        store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
        for params, expected in (
            (legacy, _UNAVAILABLE), (first, "SYNTHETIC_PRODUCER_REACHED"), (second, "SYNTHETIC_PRODUCER_REACHED"),
        ):
            claim = store.claim(scope, worker)
            assert claim is not None and claim.job_id == params["job"]
            v6._assert_rejected(app, v6._EXECUTE, {
                **params, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
            }, "55000", expected)
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION {producer} RESTRICT")
