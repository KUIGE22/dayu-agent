"""以独立 SYSTEM 事务确认 Q21，并从原 Q77 恢复提交响应。"""

from uuid import UUID, uuid4

from psycopg import OperationalError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.jobs import JobIdempotencyRecord
from dayu.investment.storage._settlement_job_enqueue import PendingSettlementRequest, SettlementJobIdentityError
from dayu.investment.storage.db import TENANT_CONTEXT_SETTING
from dayu.investment.storage.postgres_jobs import _RowLike, _rv_bytes, _rv_dt, _rv_str, _rv_uuid

_TENANT = text(f"SELECT pg_catalog.set_config('{TENANT_CONTEXT_SETTING}',:tenant,true)")
_LIMITS = text("""
    SELECT pg_catalog.set_config('lock_timeout','2s',true),
           pg_catalog.set_config('statement_timeout','8s',true)
""")
_CONFIRM_SIGNATURE = "dayu_platform.confirm_settlement_job_request_v1(uuid,uuid,bigint,character)"
_CONFIRM = text("""
    SELECT x.* FROM dayu_platform.confirm_settlement_job_request_v1(
        :tenant,:obligation,0,CAST(:identity AS char(64))) x
""")
_READ = text("""
    SELECT x.* FROM dayu_platform.read_settlement_job_confirmation_v1(
        :tenant,:job,CAST(:identity AS char(64))) x
""")


def probe_settlement_system_engine(engine: Engine) -> None:
    """参数为隔离 SYSTEM 引擎。只读运行原授权并检查确认例程权限，失配则抛异常。"""
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        tenant = uuid4()
        _prepare_transaction(conn, tenant)
        if conn.execute(_READ, {"tenant": tenant, "job": uuid4(), "identity": "0" * 64}).one_or_none() is not None:
            raise SettlementJobIdentityError("SETTLEMENT_SYSTEM_PROBE_RESULT_INVALID")
        if conn.execute(text("""
            SELECT pg_catalog.has_function_privilege(current_user,pg_catalog.to_regprocedure(:signature),'EXECUTE')
        """), {"signature": _CONFIRM_SIGNATURE}).scalar_one() is not True:
            raise SettlementJobIdentityError("SETTLEMENT_SYSTEM_CONFIRM_PERMISSION_MISSING")


def _prepare_transaction(conn: Connection, tenant: UUID) -> None:
    """参数为独立 SYSTEM 事务与租户。设置本地边界，数据库失败时传播异常。"""
    conn.execute(_LIMITS).one()
    conn.execute(_TENANT, {"tenant": str(tenant)}).one()


def _assert_confirmation(row: _RowLike, queued: JobIdempotencyRecord, pending: PendingSettlementRequest) -> None:
    """参数为原 Q77 回执、应用已提交 Job 与原义务身份。对应关系错误时抛异常。"""
    if (
        _rv_uuid(row, "tenant_id") != UUID(queued.tenant_id.value)
        or _rv_uuid(row, "job_run_id") != queued.job_id
        or _rv_uuid(row, "job_definition_id") != queued.definition_id
        or _rv_str(row, "request_identity_sha256") != pending.request_identity_sha256
        or _rv_str(row, "request_fingerprint") != queued.request_fingerprint
        or _rv_bytes(row, "payload_bytes") != queued.payload.canonical_bytes
        or _rv_str(row, "payload_sha256") != queued.payload_sha256
        or _rv_dt(row, "original_available_at") != queued.original_available_at
        or _rv_dt(row, "deadline_at") != queued.deadline_at
    ):
        raise SettlementJobIdentityError("SETTLEMENT_CONFIRMATION_RECEIPT_MISMATCH")


def _connection_outcome_unknown(error: DBAPIError) -> bool:
    """参数为数据库异常。返回是否可能丢失提交响应，不修改连接。"""
    return error.connection_invalidated or (
        isinstance(error.orig, OperationalError) and error.orig.sqlstate is None
    )


def confirm_settlement_job(
    system_engine: Engine, pending: PendingSettlementRequest, queued: JobIdempotencyRecord,
) -> None:
    """以 SYSTEM 确认应用提交的原 Job。

    参数为受限 SYSTEM 引擎、义务定位键和应用入队回执。无返回值。连接中断后仅接受
    同一原生回执的独立读回。无法确认、原回执不符或数据库失败时抛异常。
    """
    tenant = UUID(queued.tenant_id.value)
    params = {"tenant": tenant, "job": queued.job_id, "obligation": pending.obligation_id,
              "identity": pending.request_identity_sha256}
    try:
        with system_engine.connect() as conn:
            try:
                with conn.begin():
                    _prepare_transaction(conn, tenant)
                    _assert_confirmation(conn.execute(_CONFIRM, params).one(), queued, pending)
            except DBAPIError as error:
                if _connection_outcome_unknown(error):
                    # 已丢失结果的连接不得供后续读回使用。
                    conn.invalidate()
                raise
    except DBAPIError as error:
        if not _connection_outcome_unknown(error):
            raise
        with system_engine.begin() as observer:
            _prepare_transaction(observer, tenant)
            recovered = observer.execute(_READ, params).one_or_none()
            if recovered is None:
                raise
            _assert_confirmation(recovered, queued, pending)
