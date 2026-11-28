"""在独占 PG16.14 验收真实 PRIMARY HOLD、绑定提交恢复与原 R3 发行。"""

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from json import dumps, loads
from queue import Queue
from secrets import token_urlsafe
from threading import Event
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain import agent_jobs as c2
from dayu.investment.domain.jobs import (
    AgentRunCorrelation,
    CanonicalJobDocument,
    JobClaim,
    JobDeadlineExceededError,
    JobEnqueueRequest,
    JobHandlerDescriptor,
    JobHeartbeatAction,
    JsonValue,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from dayu.investment.domain.primary_hold_bind import (
    PrimaryHoldBindBudgetExceededError,
    PrimaryHoldBindCommitUnknownError,
    PrimaryHoldBindDeliveryV1,
    PrimaryHoldBindIdentityConflictError,
    PrimaryHoldBindPredecessorError,
    PrimaryHoldBindResultV1,
    _decode_delivery,
    _hold_identity,
)
from dayu.investment.storage._provider_lifecycle_receipts import (
    ProviderLifecycleSourceError,
    _read_native_provider_send_authority,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_configured_pricing import PostgresConfiguredPricingStore
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.postgres_primary_hold_bind import PostgresPrimaryHoldBindStore
from dayu.investment.storage.protocols import BoundAgentSendAuthorityStoreRequestV1
from tests.integration.investment import test_b0_b1_typed_reserve_pilot as b1_pilot
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_staged_o18_configured_pricing as o18
from utils.shadow_primary_hold_bind_assets import load_primary_hold_bind_installation

pytestmark = pytest.mark.integration
_ISSUER = b1_pilot.issuer
_PHASE = _ISSUER.phase
_B1 = b1_pilot.b1
_ARCHIVE = _ISSUER.archive
_DESCRIPTOR = b1_pilot._DESCRIPTOR
_LOG_SETTINGS = ("log_parameter_max_length", "log_parameter_max_length_on_error")
_COMPOSED_PINS = {
    "relation_acl": (64, "aef54b726a9f593db5fdef65ce1d8e3e065a510430cf6842c73fbbea779a8b03"),
    "column_acl": (160, "77047abb10aea27a7092aa7086e1afa16ab6669b11eda8e6eeaeb81ba29ab594"),
}
_BIND_LOGIN_PREFIX = "dayu_staged_primary_bind_"
_BIND_EXECUTOR = "dayu_staged_primary_bind_executor"
_ACCOUNT = "model_budget_accounts"
_HOLD = "model_budget_reservations"
_EFFECT = "model_budget_effects"
_INVOCATION = "agent_research_invocations"
_EVENT = "agent_research_invocation_events"
_ARC = "agent_run_correlations"
_BUDGET_WRITE_SET = {_ACCOUNT, _HOLD, _EFFECT}
_BIND_WRITE_SET = {*_BUDGET_WRITE_SET, _INVOCATION, _EVENT}
_ISSUE_WRITE_SET = {_ARC, _INVOCATION, _EVENT}
_Q32_SOURCE_CONFLICT = "PROVIDER_LIFECYCLE_SOURCE_CONFLICT"
_EVENT_PREFIX = b"dayu.agent.invocation-binding/v1\0"
_POLICY_SCHEMA = "investment.staged-primary-budget-policy"
_GRANT_SCHEMA = "investment.staged-primary-hold-bind-grant"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_SLICE = timedelta(microseconds=1)
_AMOUNT = 100
_NATIVE_WAIT = 16
_READ_JOB = text("""
    SELECT j.tenant_id,j.id AS job_run_id,j.definition_id,j.idempotency_key,
           j.payload_bytes,j.payload_sha256,j.request_fingerprint,j.available_at,j.original_available_at,j.deadline_at,
           j.state,j.current_attempt_number,d.job_type,d.payload_schema_name,d.payload_schema_version,
           d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,d.status
    FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
    ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    WHERE (j.tenant_id,j.id)=(:tenant,:job)
""")


@dataclass(frozen=True, slots=True)
class _ApprovedCase:
    """合成审批、确定性前驱、真实 B1 领取和本次绑定原请求。"""

    delivery: PrimaryHoldBindDeliveryV1
    claim: JobClaim
    correlation: AgentRunCorrelation
    static_plan: c2.StaticAgentJobPlanV1
    unit: b1_pilot.Row
    arc: b1_pilot.Row


def _json(value: JsonValue) -> bytes:
    """编码独立紧凑 UTF-8 JSON。

    Args:
        value: 受控原测试文档。
    Returns:
        固定排序、无额外间距的 JSON 原字节。
    Raises:
        TypeError: 测试值不符合 JSON 类型。
    """
    return dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _doc(value: CanonicalJobDocument) -> dict[str, JsonValue]:
    """投影原 C2 负载或审批文档。

    Args:
        value: 具名 canonical 文档。
    Returns:
        四字段 C2 document 节点。
    Raises:
        无。
    """
    return {
        "schema_name": value.schema_name, "schema_version": value.schema_version,
        "canonical_bytes": b64encode(value.canonical_bytes).decode("ascii"), "sha256": value.sha256,
    }


def _descriptor(value: JobHandlerDescriptor) -> dict[str, JsonValue]:
    """投影原 Job 定义的七字段。

    Args:
        value: 实际领取使用的 stock descriptor。
    Returns:
        完整冻结描述符。
    Raises:
        无。
    """
    return {
        "job_type": value.job_type, "payload_schema_name": value.payload_schema_name,
        "payload_schema_version": value.payload_schema_version, "max_attempts": value.max_attempts,
        "retry_base_seconds": value.retry_base_seconds, "retry_max_seconds": value.retry_max_seconds,
        "lease_duration_seconds": value.lease_duration_seconds,
    }


def _isolate_logs(owned: b1_pilot._Owned) -> None:
    """在原实际私有数据库落定两个受限日志值。

    Args:
        owned: 原 fixture 持有的隔离 PostgreSQL。
    Returns:
        无。
    Raises:
        AssertionError: 宿主、目标库或重新连接设置不符合隔离边界。
    """
    admin, app = owned.admin, owned.app
    database = admin.url.database
    assert isinstance(database, str) and database.startswith("dayu_shadow_v6_")
    assert app.url.database == database and admin.url.host == app.url.host == "127.0.0.1"
    quoted = admin.dialect.identifier_preparer.quote_identifier(database)
    with admin.begin() as conn:
        assert conn.exec_driver_sql("SELECT current_database()").scalar_one() == database
        for name in _LOG_SETTINGS:
            conn.exec_driver_sql(f"ALTER DATABASE {quoted} SET {name} = 0")
    admin.dispose()
    app.dispose()
    for engine in (admin, app):
        with engine.begin() as conn:
            assert tuple(
                conn.execute(text("SELECT pg_catalog.current_setting(:name,true)"), {"name": name}).scalar_one()
                for name in _LOG_SETTINGS
            ) == ("0", "0")


def _install_q12(conn: Connection) -> None:
    """安装原 Q12 相位和存储 guards，保持 Q14 及其额外权限在本夹具外。

    Args:
        conn: 有权装入原片段的隔离管理员连接。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError: 原字节、目录或安装前驱不符。
    """
    path, pin = _PHASE._SQL_FILES[2]
    phase = path.read_bytes()
    assert sha256(phase).hexdigest() == pin
    name, storage_pin = cas._SOURCES[1]
    storage = (cas._FIXTURE / name).read_bytes()
    assert sha256(storage).hexdigest() == storage_pin
    for statement in (
        o18.estimate._original_fragment(
            phase, b'CREATE FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"()', b"$q012_phase$;",
        ),
        o18.estimate._original_fragment(
            phase, b'ALTER FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"()',
            b'EXECUTE FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"();',
        ),
        storage.decode(),
    ):
        conn.exec_driver_sql(statement, execution_options=_ARCHIVE._NO_PARAMETERS)


def _seed_unit(admin: Engine, portfolio: b1_pilot.Row, opening: b1_pilot.Row, tenant: UUID) -> b1_pilot.Row:
    """在真实 Q12 guards 下准备合成 ELIGIBLE 单元。

    Args:
        admin: 隔离管理 Engine。
        portfolio: 原创世组合。
        opening: 真实合成开仓父收据。
        tenant: 原组合租户。
    Returns:
        持久化后的 Q12 完整投影。
    Raises:
        AssertionError 或 DBAPIError: 物理前驱或实际资格不符。
    """
    with admin.begin() as conn:
        _install_q12(conn)
        _B1._set_tenant(conn, tenant)
        _ISSUER.genesis._insert(conn, _ISSUER.genesis._PORTFOLIO, portfolio)
        _ISSUER.genesis._insert(conn, _ISSUER.genesis._RECEIPT, opening)
        return _materialize_unit(conn, portfolio)


def _materialize_unit(conn: Connection, portfolio: b1_pilot.Row) -> b1_pilot.Row:
    """同一原组合可以生成不同批次和原资格单元，各自按精确全键冻结。

    Args:
        conn: 已带真实租户的原受限隔离管理事务。
        portfolio: 已持久化的同租户合成组合。
    Returns:
        真实原 Q12 的完整可资格行。
    Raises:
        AssertionError 或 DBAPIError: 单元或封存没有持久化到正确键。
    """
    key, _ = _ISSUER.physical._unit_scope(conn, portfolio, _ISSUER.runtime._lot(conn, portfolio))
    batch = {field: key[field] for field in _PHASE._BATCH_KEY}
    batch_match = " AND ".join(f"{field}=:{field}" for field in batch)
    assert conn.execute(text(f"""
        UPDATE dayu_platform.quant_decision_batches
        SET input_state='FROZEN',sealed_at=:sealed_at WHERE {batch_match}
        RETURNING decision_batch_id
    """), {**batch, "sealed_at": _PHASE._STAMP}).scalar_one() == batch["decision_batch_id"]
    where = " AND ".join(f"{field}=:{field}" for field in _PHASE._UNIT_KEY)
    unit: b1_pilot.Row = dict(conn.execute(text(
        f"SELECT * FROM dayu_platform.quant_experiment_units WHERE {where}"
    ), key).mappings().one())
    assert unit["unit_state"] == unit["eligibility_result"] == "ELIGIBLE"
    return unit


def _node(row: b1_pilot.Row, fields: tuple[str, ...]) -> dict[str, JsonValue]:
    """按固定原生字段投影 C2 Key。

    Args:
        row: 实际 SQL 返回行。
        fields: C2 key 使用的固定字段名。
    Returns:
        原 UUID hex32、数字和摘要的具名节点。
    Raises:
        AssertionError: 物理行形状不符合原 C2 key。
    """
    result: dict[str, JsonValue] = {}
    for name in fields:
        value = row[name]
        assert isinstance(value, (UUID, int, str)) and type(value) is not bool
        result[name] = value.hex if isinstance(value, UUID) else value
    return result


def _us(value: datetime) -> int:
    """换算 UTC 时间，以免浮点改变原规范字节。

    Args:
        value: 真实 PostgreSQL aware 时间。
    Returns:
        Unix 起点以来的精确微秒数。
    Raises:
        TypeError: 时间无有效时区。
    """
    return (value - _EPOCH) // _SLICE


def _price_and_budget(
    lane: o18._Lane, tenant: UUID, *, limit_minor: int = 1000,
) -> tuple[CanonicalJobDocument, dict[str, JsonValue]]:
    """执行真实 O18，然后用存量价格和空 Q26 组装审批可引用的物理事实。

    Args:
        lane: 现有真实 O18 角色与同一隔离数据库。
        tenant: 同一个 B1/Q12 合成租户。
        limit_minor: 空预算账户的合成限额，以最小货币单位计。
    Returns:
        实际已封存的规范价格和模型预算审批投影。
    Raises:
        AssertionError 或 DBAPIError: 价格未真实封存或预算前驱不符。
    """
    with lane.admin.begin() as conn:
        parent = o18._parent(conn, tenant)
        draft = o18._draft(conn, parent)
    request = o18._request(draft)
    sealed = PostgresConfiguredPricingStore(lane.a).seal(o18._scope(tenant), request)
    assert sealed.result_kind == "SEALED" and sealed.document == request.document
    with lane.app.begin() as conn:
        _B1._set_tenant(conn, tenant)
        observed = dict(conn.execute(o18._READ_FULL, {
            **draft, "pricing_snapshot_sha256": sealed.pricing_key.pricing_snapshot_sha256,
        }).mappings().one())
        assert observed["sealed_at"] == sealed.sealed_at and observed["row_version"] == 1

    policy = build_canonical_document({
        "admission_upper_bound_minor": str(_AMOUNT), "currency": "USD", "currency_minor_exponent": 2,
        "max_provider_requests": 1, "schema_name": _POLICY_SCHEMA, "schema_version": 1,
    }, schema_name=_POLICY_SCHEMA, schema_version=1)
    policy_sha = sha256(b"dayu.investment.staged-primary-budget-policy/v1\0" + policy.canonical_bytes).hexdigest()
    now = _ISSUER._pg_clock(lane.admin)
    account_id, start, stop = uuid4(), now - timedelta(hours=1), now + timedelta(hours=1)
    with lane.admin.begin() as conn:
        _B1._set_tenant(conn, tenant)
        o18._insert(conn, 2, {
            **{name: parent[name] for name in o18._PA_FIELDS}, "budget_account_id": account_id,
            "budget_account_version": 1, "period_start": start, "period_end": stop, "currency": "USD",
            "budget_policy_sha256": policy_sha, "currency_minor_exponent": 2, "limit_minor": limit_minor,
            "terminal_charged_minor": 0, "applied_adjustment_minor": 0, "effective_committed_minor": 0,
            "open_hold_minor": 0, "state": "ACTIVE", "freeze_reason": None, "row_version": 0, "created_at": now,
        })
    source: dict[str, JsonValue] = loads(sealed.document.canonical_bytes)
    return sealed.document, {
        **{name: source[name] for name in (
            "provider_billing_account_id", "provider_account_version", "provider_account_digest", "route_digest",
            "provider_code", "logical_model", "physical_model", "currency_minor_exponent",
        )},
        "pricing_snapshot": {
            "pricing_snapshot_id": sealed.pricing_key.pricing_snapshot_id.hex,
            "pricing_snapshot_version": sealed.pricing_key.pricing_snapshot_version,
            "pricing_snapshot_sha256": sealed.pricing_key.pricing_snapshot_sha256,
        },
        "budget_account": {
            "budget_account_id": account_id.hex, "budget_account_version": 1, "currency": "USD",
            "period_start_utc_us": _us(start), "period_end_utc_us": _us(stop), "budget_policy_sha256": policy_sha,
        },
        "accepted_budget_policy_snapshot": _doc(policy),
    }


def _prepare_delivery(
    pilot: b1_pilot._Pilot, lane: o18._Lane, unit: b1_pilot.Row, tenant: UUID, *,
    pricing: tuple[CanonicalJobDocument, dict[str, JsonValue]] | None = None, key_suffix: str = "bind-approved",
    deadline_seconds: int = 180, shorten_before_arc: bool = False,
) -> _ApprovedCase:
    """使用实际 O18 和 B1 服务建立已持久、可核验的同一个批准 Delivery。

    Args:
        pilot: 已接受 post-R3 目录的 typed B1 接线。
        lane: 同一隔离库中已安装的 O18 入口。
        unit: 已提交的真实 Q12 资格行。
        tenant: 原资格租户。
        pricing: 可复用的真实封存价格和预算审批前驱。
        key_suffix: 相同单元中待批准的不同合成 Job 键后缀。
        deadline_seconds: 从真实服务器时钟起算的 Job 截止间隔。
        shorten_before_arc: 在原 ARC 之前执行真实普通续约并保留初始领取。
    Returns:
        批准输入、原领取、ARC 和完整静态计划。
    Raises:
        AssertionError 或 DBAPIError: 原持久权威或字节不全等。
    """
    admin = pilot.owned.admin
    price, pricing_fields = _price_and_budget(lane, tenant) if pricing is None else pricing
    e = _node(unit, _PHASE._EXPERIMENT_KEY[1:])
    d = _node(unit, _PHASE._BATCH_KEY[len(_PHASE._EXPERIMENT_KEY):])
    u = _node(unit, _PHASE._UNIT_KEY[len(_PHASE._BATCH_KEY):])
    accepted = {
        f"accepted_{name}_snapshot": _doc(build_canonical_document(
            {"name": f"synthetic-{name}", "fixture": "actual-primary-bind"},
            schema_name=f"example.synthetic.{name}", schema_version=1,
        ))
        for name in ("model", "prompt", "schema")
    }
    fields: dict[str, JsonValue] = {
        "tenant_id": tenant.hex, "experiment": e, "decision_batch": d, "unit": u,
        "input_snapshot": _node(unit, ("input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256")),
        "evidence_bundle": _node(unit, ("evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256")),
        **accepted, **pricing_fields, "model_policy_version": 1,
        "execution_contract_sha256": sha256(b"synthetic execution contract").hexdigest(),
        "toolset_sha256": sha256(b"synthetic toolset").hexdigest(),
    }
    grant = build_canonical_document(fields, schema_name=_GRANT_SCHEMA, schema_version=1)
    payload = build_canonical_document({
        **{name: str(unit[name]) for name in _PHASE._UNIT_KEY}, "approved_grant_sha256": grant.sha256,
    }, schema_name=_DESCRIPTOR.payload_schema_name, schema_version=_DESCRIPTOR.payload_schema_version)
    key = f"research-primary:{unit['unit_id']}:{key_suffix}"
    now = _ISSUER._pg_clock(admin)
    enqueue = JobEnqueueRequest(_DESCRIPTOR, key, payload, now - timedelta(seconds=1), now + timedelta(seconds=deadline_seconds))
    scope = o18._scope(tenant)
    checkpoint = len(pilot.accepted)
    queued = pilot.service.enqueue(scope, enqueue)
    claim = pilot.service.claim(scope, "synthetic-native-primary-bind")
    assert claim is not None and (claim.job_id, claim.payload, claim.descriptor) == (queued.job_id, payload, _DESCRIPTOR)
    if shorten_before_arc:
        shortened = _heartbeat(pilot.owned, tenant, claim)
        assert shortened == claim.deadline_at < claim.lease.expires_at
    correlation = pilot.service.reserve_agent_run_correlation(scope, claim.lease)
    assert len(pilot.accepted) - checkpoint == 3
    with b1_pilot._observer(admin, repeatable=True) as conn:
        _B1._set_tenant(conn, tenant)
        retained_arc = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.agent_run_correlations
            WHERE (tenant_id,job_run_id)=(:tenant,:job)
        """), {"tenant": tenant, "job": claim.job_id}).mappings().one())
        assert tuple(retained_arc) == _B1._COLUMNS
    assert (
        retained_arc["id"], retained_arc["job_run_id"], retained_arc["original_invocation_attempt_id"],
        retained_arc["original_invocation_attempt_fence"], retained_arc["send_authority_state"],
        retained_arc["invocation_authority_slot_active"],
    ) == (correlation.id, claim.job_id, claim.attempt_id, claim.lease.fence, "UNISSUED", True)
    assert retained_arc["original_invocation_attempt_token_sha256"] == sha256(claim.lease.raw_token.encode("ascii")).hexdigest()
    with b1_pilot._observer(admin, repeatable=True) as conn:
        actual = conn.execute(_READ_JOB, {"tenant": tenant, "job": claim.job_id}).mappings().one()
    expected = {
        **_descriptor(_DESCRIPTOR), "tenant_id": tenant, "job_run_id": claim.job_id,
        "definition_id": claim.definition_id, "idempotency_key": key, "payload_bytes": payload.canonical_bytes,
        "payload_sha256": payload.sha256, "request_fingerprint": job_enqueue_request_fingerprint(enqueue),
        "state": "leased", "status": "active", "current_attempt_number": 1,
        "available_at": enqueue.available_at, "original_available_at": enqueue.available_at, "deadline_at": enqueue.deadline_at,
    }
    assert dict(actual) == expected
    request_sha = actual["request_fingerprint"]
    assert isinstance(request_sha, str)
    original_available, deadline = actual["original_available_at"], actual["deadline_at"]
    assert isinstance(original_available, datetime) and isinstance(deadline, datetime) and deadline == claim.deadline_at
    delivery = PrimaryHoldBindDeliveryV1(
        tenant, claim.job_id, key, claim.definition_id, _DESCRIPTOR, payload, request_sha, grant,
        original_available, deadline,
    )
    plan = c2.parse_static_plan_body_v1(_json({
        "schema_version": 1, "tenant_id": tenant.hex, "definition_id": claim.definition_id.hex, "job_run_id": claim.job_id.hex,
        "registered_descriptor": _descriptor(_DESCRIPTOR), "payload": _doc(payload), "request_fingerprint": request_sha,
        "experiment": e, "decision_batch": d, "unit": u, **accepted,
        "accepted_pricing_snapshot": _doc(price),
        "accepted_budget_policy_snapshot": pricing_fields["accepted_budget_policy_snapshot"],
    }))
    return _ApprovedCase(delivery, claim, correlation, plan, unit, retained_arc)


@contextmanager
def _installed(admin: Engine, delivery: PrimaryHoldBindDeliveryV1) -> Iterator[Engine]:
    """在同一管理员事务安装两个精确候选并签发测试专用真实 LOGIN。

    Args:
        admin: 隔离管理员引擎。
        delivery: 已同独立授权前驱逐字比过的批准对象。
    Returns:
        只持有专用角色的实际 Psycopg Engine。
    Raises:
        AssertionError 或 DBAPIError: 原 renderer 或隔离权限安装不合法。
    """
    with _installed_deliveries(admin, (delivery,)) as engine:
        yield engine


@contextmanager
def _installed_deliveries(admin: Engine, deliveries: tuple[PrimaryHoldBindDeliveryV1, ...]) -> Iterator[Engine]:
    """按受保护目录的完整键顺序装入同租户的一批具体批准。

    Args:
        admin: 隔离管理员引擎。
        deliveries: 同一隔离租户中独立持久化的确切输入。
    Returns:
        只持有专用角色的实际 Psycopg Engine。
    Raises:
        AssertionError 或 DBAPIError: 原 renderer 或隔离权限安装不合法。
    """
    assets = load_primary_hold_bind_installation(deliveries)
    login = _BIND_LOGIN_PREFIX + assets.tenant_id.hex
    password = token_urlsafe(32)
    with admin.begin() as conn:
        conn.exec_driver_sql(assets.owners_sql, execution_options=_ARCHIVE._NO_PARAMETERS)
        conn.exec_driver_sql(assets.bridge_sql, execution_options=_ARCHIVE._NO_PARAMETERS)
        live_sha = conn.exec_driver_sql("""
            SELECT pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(prosrc,'UTF8')),'hex')
            FROM pg_catalog.pg_proc
            WHERE oid='dayu_platform._staged_primary_bind_deliveries_v1()'::regprocedure
        """).scalar_one()
        assert live_sha == assets.deliveries_prosrc_sha256
        conn.exec_driver_sql(
            f'CREATE ROLE "{login}" LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION '
            f"PASSWORD '{password}'"
        )
        conn.exec_driver_sql(f'GRANT {_BIND_EXECUTOR} TO "{login}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')
    engine = create_engine(admin.url.set(username=login, password=password), hide_parameters=True, echo=False)
    try:
        yield engine
    finally:
        engine.dispose()


def _changed(before: dict[str, tuple[str, ...]], after: dict[str, tuple[str, ...]]) -> set[str]:
    """计算实际发生持久行改变的关系集合。

    Args:
        before: 独立原只读快照。
        after: 操作后另一快照。
    Returns:
        实际改动的完整表名集合。
    Raises:
        AssertionError: 观察覆盖的物理表面改变。
    """
    assert before.keys() == after.keys()
    return {name for name, rows in before.items() if rows != after[name]}


def _read_bound(admin: Engine, case: _ApprovedCase) -> tuple[b1_pilot.Row, c2.BoundAgentInvocationV1]:
    """从独立 RR READ ONLY 见证五个已经提交的原事实与 event0。

    Args:
        admin: 隔离管理引擎。
        case: 仍持有原领取及已审批输入的调用。
    Returns:
        原 Q29 整行和 Q30 的原 C2 Bound。
    Raises:
        AssertionError 或 DBAPIError: 父链、同一写事务或原字节不一致。
    """
    d = case.delivery
    identity = _hold_identity(d.tenant_id, d.job_run_id, case.correlation.id, _decode_delivery(d))
    params = {"tenant": d.tenant_id, "invocation": identity.invocation_id, "reservation": identity.reservation.reservation_id}
    with b1_pilot._observer(admin, repeatable=True) as conn:
        r = conn.execute(text("""
            SELECT r.xmin::text AS hold_tx,e.xmin::text AS effect_tx,a.xmin::text AS account_tx,
                   i.xmin::text AS invocation_tx,v.xmin::text AS bound_tx,
                   r.reservation_fingerprint,r.max_hold_minor,e.amount_minor,e.effect_fingerprint,
                   r.created_at AS hold_at,e.created_at AS effect_at,i.created_at AS invocation_at,
                   v.occurred_at,v.event_bytes,v.event_sha256,i.binding_fingerprint
            FROM dayu_platform.agent_research_invocations i
            JOIN dayu_platform.model_budget_reservations r USING
                 (tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256,
                  reservation_id,reservation_fingerprint,budget_subject_id,budget_subject_version,budget_subject_sha256)
            JOIN dayu_platform.model_budget_accounts a USING
                 (tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256)
            JOIN dayu_platform.model_budget_effects e USING
                 (tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256,
                  reservation_id,reservation_fingerprint,budget_subject_id,budget_subject_version,budget_subject_sha256)
            JOIN dayu_platform.agent_research_invocation_events v USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            WHERE (i.tenant_id,i.invocation_id,i.invocation_version,r.reservation_id)
              =(:tenant,:invocation,1,:reservation)
              AND (e.effect_ordinal,e.effect_kind,v.event_ordinal,v.event_kind)=(0,'HOLD_COMMITTED',0,'BOUND')
        """), params).mappings().one()
        assert len({r[name] for name in ("hold_tx", "effect_tx", "account_tx", "invocation_tx", "bound_tx")}) == 1
        assert r["hold_at"] == r["effect_at"] == r["invocation_at"] == r["occurred_at"]
        assert r["max_hold_minor"] == r["amount_minor"] == Decimal(_AMOUNT)
        assert r["reservation_fingerprint"] == identity.reservation.reservation_fingerprint
        assert r["effect_fingerprint"] == identity.effect_fingerprint
        raw = r["event_bytes"]
        assert isinstance(raw, bytes) and raw.startswith(_EVENT_PREFIX)
        bound = c2.parse_bound_body_v1(raw[len(_EVENT_PREFIX):])
        assert r["event_sha256"] == r["binding_fingerprint"] == bound.binding_fingerprint == sha256(raw).hexdigest()
        invocation: b1_pilot.Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.agent_research_invocations
            WHERE (tenant_id,invocation_id,invocation_version,intent_sha256)=(:tenant,:invocation,1,:intent_sha)
        """), {**params, "intent_sha": bound.intent_sha256}).mappings().one())
    return invocation, bound


def _ack_and_recover(
    owned: b1_pilot._Owned, engine: Engine, case: _ApprovedCase, monkeypatch: pytest.MonkeyPatch,
) -> tuple[PrimaryHoldBindResultV1, b1_pilot.Row]:
    """丢弃真实已提交 ACK，独立观察事实，并从新物理连接同键恢复。

    Args:
        owned: 隔离管理员及应用连接。
        engine: 签核的真实 binder LOGIN。
        case: 原精确批准和领取句柄。
        monkeypatch: 仅用于真实 COMMIT 已完成后的客户端故障。
    Returns:
        新连接回读的原绑定及独立见证的 Q29。
    Raises:
        AssertionError 或 DBAPIError: 物理提交、读回与补集失配。
    """
    store = PostgresPrimaryHoldBindStore(engine, (case.delivery,))
    scope = o18._scope(case.delivery.tenant_id)
    prior = o18._snapshot(owned.admin)
    assert all(not prior[table] for table in (_HOLD, _EFFECT, _INVOCATION, _EVENT))
    real_commit = engine.dialect.do_commit
    lost: list[int] = []
    checkouts: list[int] = []

    def lose_ack(proxy: PoolProxiedConnection) -> None:
        """关闭真实已提交后端，丢弃本次客户端返回。

        Args:
            proxy: 当前 SQLAlchemy 实际驱动池代理。
        Returns:
            无。
        Raises:
            OSError: 原 COMMIT 已完成的合成客户端故障。
        """
        driver = proxy.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        real_commit(proxy)
        driver.close()
        lost.append(pid)
        raise OSError("synthetic primary HOLD bind confirmation lost")

    def checkout(driver: PsycopgConnection, _record: PoolProxiedConnection, _proxy: PoolProxiedConnection) -> None:
        """只记录恢复连接的安全 PID。

        Args:
            driver: 实际池 checkout 的 PostgreSQL 后端。
            _record: 池连接记录。
            _proxy: 池连接代理。
        Returns:
            无。
        Raises:
            无。
        """
        checkouts.append(driver.info.backend_pid)

    with monkeypatch.context() as patch:
        patch.setattr(engine.dialect, "do_commit", lose_ack)
        with pytest.raises(PrimaryHoldBindCommitUnknownError) as unknown:
            store.bind(scope, case.claim.lease, correlation=case.correlation, static_plan=case.static_plan)
    assert len(lost) == 1 and unknown.value.__context__ is None
    after = o18._snapshot(owned.admin)
    assert _changed(prior, after) == _BIND_WRITE_SET
    invocation, bound = _read_bound(owned.admin, case)
    event.listen(engine.pool, "checkout", checkout)
    try:
        replay = store.bind(scope, case.claim.lease, correlation=case.correlation, static_plan=case.static_plan)
    finally:
        event.remove(engine.pool, "checkout", checkout)
    assert len(checkouts) == 1 and checkouts[0] != lost[0]
    assert replay.result_kind == "EXACT_REPLAY" and replay.bound == bound and replay.hold_minor == _AMOUNT
    assert _us(replay.occurred_at) == bound.authorized_run.transaction_now_utc_us
    assert o18._snapshot(owned.admin) == after
    return replay, invocation


def test_primary_hold_bind_native_ack_recovery_and_original_r3_issue(monkeypatch: pytest.MonkeyPatch) -> None:
    """走真实 Q12/O18/B1、受限组合 binder 和原 R3，拒绝任何补集改动。

    Args:
        monkeypatch: 隔离 fixture 的固定目录 oracle 和可恢复客户端 ACK 故障。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError: 任一原生产者、权限、原子性或重放事实失配。
    """
    with b1_pilot._owned_candidate(monkeypatch, install=False) as owned:
        _isolate_logs(owned)
        portfolio, opening = _ISSUER.genesis._parents_and_genesis(owned.admin)
        tenant = portfolio["tenant_id"]
        assert type(tenant) is UUID
        with o18._candidate_lane(owned.admin, owned.app, existing_tenant=tenant) as lane:
            _ISSUER._install_predecessors(owned.admin)
            standalone = b1_pilot._directory(owned)
            _ISSUER._install_issuer(owned.admin)
            unit = _seed_unit(owned.admin, portfolio, opening, tenant)
            expected_directory = dict(b1_pilot._DIRECTORY_EXPECTED)
            with monkeypatch.context() as directory:
                directory.setattr(b1_pilot, "_DIRECTORY_EXPECTED", expected_directory | _COMPOSED_PINS)
                with b1_pilot._pilot(owned) as pilot:
                    assert pilot.identity.directory_sha256 != standalone.directory_sha256
                    case = _prepare_delivery(pilot, lane, unit, tenant)
                    with _installed(owned.admin, case.delivery) as engine:
                        assert b1_pilot._directory(owned).directory_sha256 == pilot.identity.directory_sha256
                        replay, invocation = _ack_and_recover(owned, engine, case, monkeypatch)
                        before_issue = o18._snapshot(owned.admin)
                        scope = o18._scope(tenant)
                        original = PostgresJobStore(create_platform_session_factory(owned.app))
                        bound = replay.bound
                        request = BoundAgentSendAuthorityStoreRequestV1(
                            1, case.correlation.id, case.correlation.reserved_host_run_id,
                            bound.invocation_id, bound.invocation_version, bound.sink_key_sha256,
                            bound.binding_fingerprint, bound.authorized_run.host_timeout_ms,
                        )
                        previous = _ISSUER._IssueCase(tenant, scope, case.claim, case.unit, case.arc, invocation, request)
                        with owned.admin.begin() as conn:
                            conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                            _B1._set_tenant(conn, tenant)
                            with pytest.raises(ProviderLifecycleSourceError, match=_Q32_SOURCE_CONFLICT):
                                _read_native_provider_send_authority(
                                    conn, tenant, bound.invocation_id, bound.invocation_version, bound.intent_sha256,
                                )
                        issued = original.issue_bound_agent_send_authority(scope, case.claim.lease, request=request)
                        assert issued.binding_fingerprint == bound.binding_fingerprint
                        after_issue = o18._snapshot(owned.admin)
                        assert _changed(before_issue, after_issue) == _ISSUE_WRITE_SET
                        actual = _ISSUER._read_rows(owned.admin, previous)
                        assert actual.arc["send_authority_id"] == actual.invocation["send_authority_id"] == issued.send_authority_id
                        assert tuple(row["event_kind"] for row in actual.events) == ("BOUND", "SEND_AUTHORITY_ISSUED")
                        assert actual.events[0]["event_sha256"] == bound.binding_fingerprint
                        issued_event = actual.events[1]
                        issue_key = (tenant, bound.invocation_id, bound.invocation_version, bound.intent_sha256)
                        with owned.app.begin() as conn:
                            _B1._set_tenant(conn, tenant)
                            with pytest.raises(ProviderLifecycleSourceError, match=_Q32_SOURCE_CONFLICT):
                                _read_native_provider_send_authority(conn, *issue_key)
                        with owned.admin.begin() as conn:
                            conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                            _B1._set_tenant(conn, uuid4())
                            with pytest.raises(ProviderLifecycleSourceError, match=_Q32_SOURCE_CONFLICT):
                                _read_native_provider_send_authority(conn, *issue_key)
                            _B1._set_tenant(conn, tenant)
                            with pytest.raises(ProviderLifecycleSourceError, match=_Q32_SOURCE_CONFLICT):
                                _read_native_provider_send_authority(
                                    conn, tenant, bound.invocation_id, bound.invocation_version, "0" * 64,
                                )
                            with pytest.raises(ProviderLifecycleSourceError, match=_Q32_SOURCE_CONFLICT):
                                _read_native_provider_send_authority(
                                    conn, tenant, bound.invocation_id, True, bound.intent_sha256,
                                )
                            retained = _read_native_provider_send_authority(conn, *issue_key)
                        assert retained.result == issued
                        assert retained.request_fingerprint == actual.arc["send_authority_request_fingerprint"]
                        assert retained.event_bytes == issued_event["event_bytes"]
                        assert retained.event_sha256 == issued_event["event_sha256"] == sha256(retained.event_bytes).hexdigest()
                        assert retained.event_occurred_at == issued_event["occurred_at"] == actual.arc["send_authority_issued_at"]
                        history = PostgresPrimaryHoldBindStore(engine, (case.delivery,)).bind(
                            scope, case.claim.lease, correlation=case.correlation, static_plan=case.static_plan,
                        )
                        assert history == replay and o18._snapshot(owned.admin) == after_issue
            assert b1_pilot._DIRECTORY_EXPECTED == expected_directory



@contextmanager
def _prepared_pilot(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[b1_pilot._Owned, b1_pilot._Pilot, o18._Lane, b1_pilot.Row, UUID, b1_pilot.Row]]:
    """从独占数据库组装原已审核的生产者接线。

    Args:
        monkeypatch: 原 typed B1 隔离夹具和固定目录 oracle。
    Returns:
        原物理数据库、已验证 B1、O18、原资格单元、租户和组合。
    Raises:
        AssertionError 或 DBAPIError: 任一原接线或目录不一致。
    """
    with b1_pilot._owned_candidate(monkeypatch, install=False) as owned:
        _isolate_logs(owned)
        portfolio, opening = _ISSUER.genesis._parents_and_genesis(owned.admin)
        tenant = portfolio["tenant_id"]
        assert type(tenant) is UUID
        with o18._candidate_lane(owned.admin, owned.app, existing_tenant=tenant) as lane:
            _ISSUER._install_predecessors(owned.admin)
            _ISSUER._install_issuer(owned.admin)
            unit = _seed_unit(owned.admin, portfolio, opening, tenant)
            with monkeypatch.context() as directory:
                directory.setattr(b1_pilot, "_DIRECTORY_EXPECTED", b1_pilot._DIRECTORY_EXPECTED | _COMPOSED_PINS)
                with b1_pilot._pilot(owned) as pilot:
                    yield owned, pilot, lane, unit, tenant, portfolio


def test_primary_hold_bind_native_distinct_jobs_contend_on_the_same_q12(monkeypatch: pytest.MonkeyPatch) -> None:
    """两个实际批准的 Job 争同一 Q12，数据库锁释放后只保留首个绑定。

    Args:
        monkeypatch: 隔离物理库和实际 COMMIT 前的测试闸口。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError: 两后端、目标 tuple 或持久结果失配。
    """
    with _prepared_pilot(monkeypatch) as (owned, pilot, lane, unit, tenant, _portfolio):
        pricing = _price_and_budget(lane, tenant)
        first = _prepare_delivery(pilot, lane, unit, tenant, pricing=pricing, key_suffix="first")
        second = _prepare_delivery(pilot, lane, unit, tenant, pricing=pricing, key_suffix="second")
        assert first.claim.job_id != second.claim.job_id and first.correlation.id != second.correlation.id
        assert first.delivery.grant == second.delivery.grant
        assert _heartbeat(owned, tenant, first.claim) > first.claim.lease.expires_at
        _assert_contention(
            owned, monkeypatch, first, second,
            relation="dayu_platform.quant_experiment_units", refusal=PrimaryHoldBindIdentityConflictError,
        )


def test_primary_hold_bind_native_distinct_units_contend_for_the_exact_q26_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """两个不同资格单元共用实际 Q26，等待后按剩余额度拒绝第二个 HOLD。

    Args:
        monkeypatch: 隔离库及首个真实事务的提交前闸口。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError: 预算全键、原生锁或持久结果失配。
    """
    with _prepared_pilot(monkeypatch) as (owned, pilot, lane, unit, tenant, portfolio):
        with owned.admin.begin() as conn:
            _B1._set_tenant(conn, tenant)
            other = _materialize_unit(conn, portfolio)
        assert unit["unit_id"] != other["unit_id"]
        pricing = _price_and_budget(lane, tenant, limit_minor=2 * _AMOUNT - 1)
        first = _prepare_delivery(pilot, lane, unit, tenant, pricing=pricing, key_suffix="budget-first")
        second = _prepare_delivery(pilot, lane, other, tenant, pricing=pricing, key_suffix="budget-second")
        assert first.claim.job_id != second.claim.job_id and first.correlation.id != second.correlation.id
        first_grant, second_grant = _decode_delivery(first.delivery), _decode_delivery(second.delivery)
        assert first_grant.budget == second_grant.budget and first_grant.unit != second_grant.unit
        _assert_contention(
            owned, monkeypatch, first, second,
            relation=f"dayu_platform.{_ACCOUNT}", refusal=PrimaryHoldBindBudgetExceededError,
        )


def _assert_contention(
    owned: b1_pilot._Owned, monkeypatch: pytest.MonkeyPatch, first: _ApprovedCase, second: _ApprovedCase, *,
    relation: str, refusal: type[Exception],
) -> None:
    """确认第二物理后端等待指定行锁，且只保留第一个根事务和五个结果。

    Args:
        owned: 独占物理数据库。
        monkeypatch: 原提交前的合成闸口。
        first: 第一个独立持有的实际已批准调用。
        second: 等待同一锁的另一个实际已批准调用。
        relation: 经原生目录解析的指定物理表。
        refusal: 等锁后第二个调用必须返回的闭合拒绝。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError: 阻塞、提交数、预算增量或原结果失配。
    """
    deliveries = (first.delivery, second.delivery)
    with _installed_deliveries(owned.admin, deliveries) as engine:
        before = o18._snapshot(owned.admin)
        scope = o18._scope(first.delivery.tenant_id)
        store = PostgresPrimaryHoldBindStore(engine, deliveries)
        queued: Queue[int] = Queue()
        committing, release = Event(), Event()
        committed: list[int] = []
        real_commit = engine.dialect.do_commit

        def checkout(driver: PsycopgConnection, _record: PoolProxiedConnection, _proxy: PoolProxiedConnection) -> None:
            """记录实际参与竞争的物理连接 PID。

            Args:
                driver: 当前 Psycopg 驱动连接。
                _record: 池中的连接记录。
                _proxy: 池代理。
            Returns:
                无。
            Raises:
                无。
            """
            queued.put(driver.info.backend_pid)

        def pause_before_commit(proxy: PoolProxiedConnection) -> None:
            """在实际 COMMIT 前保留首个完整写事务的目标行锁。

            Args:
                proxy: 当前根事务实际驱动池代理。
            Returns:
                无。
            Raises:
                AssertionError: 未释放有界测试闸口。
            """
            driver = proxy.driver_connection
            assert isinstance(driver, PsycopgConnection)
            committing.set()
            assert release.wait(_NATIVE_WAIT)
            real_commit(proxy)
            committed.append(driver.info.backend_pid)

        event.listen(engine.pool, "checkout", checkout)
        try:
            with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
                patch.setattr(engine.dialect, "do_commit", pause_before_commit)
                winner = pool.submit(
                    store.bind, scope, first.claim.lease, correlation=first.correlation, static_plan=first.static_plan,
                )
                try:
                    holder = queued.get(timeout=_NATIVE_WAIT)
                    assert committing.wait(_NATIVE_WAIT)
                    assert o18._snapshot(owned.admin) == before
                    loser = pool.submit(
                        store.bind, scope, second.claim.lease, correlation=second.correlation,
                        static_plan=second.static_plan,
                    )
                    waiter = queued.get(timeout=_NATIVE_WAIT)
                    assert holder != waiter
                    o18._wait_blocked(owned.admin, waiter, holder, relation, tuple_lock=True)
                    assert not loser.done() and committed == []
                finally:
                    release.set()
                created = winner.result(timeout=_NATIVE_WAIT)
                with pytest.raises(refusal) as refused:
                    loser.result(timeout=_NATIVE_WAIT)
                assert refused.value.__context__ is None and committed == [holder]
        finally:
            event.remove(engine.pool, "checkout", checkout)
        after = o18._snapshot(owned.admin)
        assert _changed(before, after) == _BIND_WRITE_SET
        assert all(len(after[name]) == 1 for name in _BIND_WRITE_SET)
        account_before: JsonValue = loads(before[_ACCOUNT][0])
        account_after: JsonValue = loads(after[_ACCOUNT][0])
        assert isinstance(account_before, dict) and account_before["open_hold_minor"] == account_before["row_version"] == 0
        assert account_after == {**account_before, "open_hold_minor": _AMOUNT, "row_version": 1}
        invocation, bound = _read_bound(owned.admin, first)
        assert invocation["job_run_id"] == first.claim.job_id
        assert created.result_kind == "BOUND" and created.bound == bound
        again = store.bind(scope, first.claim.lease, correlation=first.correlation, static_plan=first.static_plan)
        assert again.result_kind == "EXACT_REPLAY" and again.bound == bound
        assert o18._snapshot(owned.admin) == after


def _heartbeat(owned: b1_pilot._Owned, tenant: UUID, claim: JobClaim) -> datetime:
    """通过原普通应用续约，并独立核对可续 attempt 和原 lease 行的不同职责。

    Args:
        owned: 同一隔离库的原应用与管理引擎。
        tenant: 原 Job 租户。
        claim: 持有初始非持久领取句柄的原 Job。
    Returns:
        实际提交的同 fence attempt 截止时刻。
    Raises:
        AssertionError 或 DBAPIError: 续约更换原身份或没有留下真实原事实。
    """
    lease = claim.lease
    store = PostgresJobStore(create_platform_session_factory(owned.app))
    result = store.heartbeat(o18._scope(tenant), lease)
    renewed = result.claim.lease
    assert result.action is JobHeartbeatAction.RENEWED
    assert (renewed.attempt_id, renewed.fence, renewed.acquired_at) == (lease.attempt_id, lease.fence, lease.acquired_at)
    assert renewed.raw_token == lease.raw_token
    with b1_pilot._observer(owned.admin, repeatable=True) as conn:
        _B1._set_tenant(conn, tenant)
        actual = conn.execute(text("""
            SELECT a.lease_expires_at,l.expires_at,l.acquired_at,a.fence,l.fence
            FROM dayu_platform.job_attempts a JOIN dayu_platform.job_leases l
              ON (a.tenant_id,a.job_run_id,a.id)=(l.tenant_id,l.job_run_id,l.attempt_id)
            WHERE (a.tenant_id,a.job_run_id,a.id,l.fence)=(:tenant,:job,:attempt,:fence)
        """), {"tenant": tenant, "job": claim.job_id, "attempt": lease.attempt_id, "fence": lease.fence}).one()
    assert actual == (renewed.expires_at, lease.expires_at, lease.acquired_at, lease.fence, lease.fence)
    return renewed.expires_at


def test_primary_hold_bind_native_deadline_and_frozen_q24_preserve_original_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """真到期及等锁后的 Q24 冻结拒绝首次绑定，确切原 event0 仍可回读。

    Args:
        monkeypatch: 隔离库和原 B1 目录 oracle。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError: 原钟、冻结、续约或历史写集合失配。
    """
    with _prepared_pilot(monkeypatch) as (owned, pilot, lane, unit, tenant, portfolio):
        with owned.admin.begin() as conn:
            _B1._set_tenant(conn, tenant)
            other = _materialize_unit(conn, portfolio)
        assert other["unit_id"] != unit["unit_id"]
        pricing = _price_and_budget(lane, tenant)
        original = _prepare_delivery(pilot, lane, unit, tenant, pricing=pricing,
                                     key_suffix="before-deadline", deadline_seconds=42, shorten_before_arc=True)
        overdue = _prepare_delivery(pilot, lane, other, tenant, pricing=pricing,
                                    key_suffix="must-expire", deadline_seconds=42)
        blocked = _prepare_delivery(pilot, lane, other, tenant, pricing=pricing, key_suffix="must-freeze")
        deliveries = (original.delivery, overdue.delivery, blocked.delivery)
        with _installed_deliveries(owned.admin, deliveries) as engine:
            store = PostgresPrimaryHoldBindStore(engine, deliveries)
            scope = o18._scope(tenant)
            created = store.bind(scope, original.claim.lease, correlation=original.correlation,
                                 static_plan=original.static_plan)
            assert created.result_kind == "BOUND" and created.occurred_at < original.claim.deadline_at
            assert _heartbeat(owned, tenant, original.claim) > original.claim.lease.expires_at
            history_snapshot = o18._snapshot(owned.admin)

            target = max(original.claim.deadline_at, overdue.claim.deadline_at)
            _ISSUER._wait_clock(owned.admin, target)
            assert target < _ISSUER._pg_clock(owned.admin) < min(overdue.claim.lease.expires_at, blocked.claim.deadline_at)
            with pytest.raises(JobDeadlineExceededError):
                store.bind(scope, overdue.claim.lease, correlation=overdue.correlation, static_plan=overdue.static_plan)
            replay = store.bind(scope, original.claim.lease, correlation=original.correlation,
                                static_plan=original.static_plan)
            assert replay.result_kind == "EXACT_REPLAY" and replay.bound == created.bound
            assert replay.occurred_at == created.occurred_at and o18._snapshot(owned.admin) == history_snapshot

            route = _decode_delivery(original.delivery).route
            parent = {
                "tenant_id": tenant, "provider_billing_account_id": route.account_id,
                "provider_account_version": route.account_version,
                "provider_account_digest": route.account_digest, "route_digest": route.route_digest,
            }
            queued: Queue[int] = Queue()

            def checkout(driver: PsycopgConnection, _record: PoolProxiedConnection, _proxy: PoolProxiedConnection) -> None:
                """记录等待原 Q24 的实际物理连接。

                Args:
                    driver: 实际 Psycopg 驱动。
                    _record: 池连接记录。
                    _proxy: 池代理。
                Returns:
                    无。
                Raises:
                    无。
                """
                queued.put(driver.info.backend_pid)

            event.listen(engine.pool, "checkout", checkout)
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    with owned.admin.begin() as freezer:
                        _B1._set_tenant(freezer, tenant)
                        assert freezer.execute(o18._FREEZE, parent).one() == ("FROZEN", 2)
                        denied = pool.submit(store.bind, scope, blocked.claim.lease, correlation=blocked.correlation,
                                             static_plan=blocked.static_plan)
                        pid, holder = queued.get(timeout=_NATIVE_WAIT), o18._pid(freezer)
                        assert pid != holder
                        o18._wait_blocked(owned.admin, pid, holder, o18._Q24, tuple_lock=True)
                        assert not denied.done() and o18._snapshot(owned.admin) == history_snapshot
                    with pytest.raises(PrimaryHoldBindPredecessorError):
                        denied.result(timeout=_NATIVE_WAIT)
            finally:
                event.remove(engine.pool, "checkout", checkout)
            frozen = o18._snapshot(owned.admin)
            assert _changed(history_snapshot, frozen) == {"provider_billing_accounts"}
            assert store.bind(scope, original.claim.lease, correlation=original.correlation,
                              static_plan=original.static_plan) == replay
            assert o18._snapshot(owned.admin) == frozen
