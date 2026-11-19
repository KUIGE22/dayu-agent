"""验收签发和决定提交后进程退出时的持久恢复。"""

from datetime import datetime
from hashlib import sha256
from hmac import digest
from json import dumps, load, loads
from os import _exit, defpath, environ
from subprocess import run
from sys import argv, executable, stdin
from typing import Never
from uuid import UUID, uuid4

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.postgres_published_briefs import (
    BriefDecisionAction,
    BriefKey,
    PostgresPublishedBriefs,
    PostgresSyntheticBriefSessionIssuer,
    PublishedBrief,
)
from dayu.services.investment_brief_review import SyntheticBriefProviderTrust, SyntheticBriefReviewService

_MODULE = "tests.integration.investment.synthetic_brief_process_recovery"
_ISSUE_EXIT = 77
_DECISION_EXIT = 78
_DECISION = BriefDecisionAction.ACCEPT_SHADOW_RECOMMENDATION
_SIGNATURE_DOMAIN = b"dayu.synthetic-brief-provider.v1\0"
_STATE = text("""
    SELECT
        (SELECT count(*) FROM dayu_shadow_execution.synthetic_brief_sessions_v1
         WHERE (tenant_id,operation_id)=(:tenant,:operation)),
        (SELECT count(*) FROM dayu_shadow_execution.synthetic_brief_decision_intents_v1
         WHERE (tenant_id,operation_id)=(:tenant,:operation)),
        (SELECT count(*) FROM dayu_shadow_execution.synthetic_brief_session_acks_v1
         WHERE (tenant_id,operation_id)=(:tenant,:operation)),
        (SELECT count(*) FROM dayu_shadow_execution.synthetic_brief_decisions_v1
         WHERE (tenant_id,operation_id)=(:tenant,:operation))
""")


def _committed_state(admin: Engine, tenant: UUID, operation: UUID) -> tuple[int, int, int, int]:
    """参数为隔离库和原决定键。以新只读连接返回四类记录数，缺失时抛数据库异常。"""
    admin.dispose()
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})
        session, intent, ack, decision = conn.execute(_STATE, {"tenant": tenant, "operation": operation}).one()
    assert all(isinstance(value, int) for value in (session, intent, ack, decision))
    return session, intent, ack, decision


def _child(mode: str, request: dict[str, str], expected_exit: int = 0) -> bytes:
    """参数含固定子进程阶段、合成输入和期望状态。返回公开回读，超时或调用失配时抛异常。"""
    completed = run(
        [executable, "-B", "-m", _MODULE, mode],
        input=dumps(request).encode(), capture_output=True, timeout=25,
        env={"PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert completed.returncode == expected_exit, (mode, completed.returncode)
    assert not completed.stderr
    if expected_exit:
        assert not completed.stdout
    return completed.stdout


def verify_decision_process_recovery(
    admin: Engine, app: Engine, issuer: Engine, trust: SyntheticBriefProviderTrust,
    target: PublishedBrief, bearer: bytes, claims: dict[str, JsonValue], actor: UUID,
) -> None:
    """验证原 Q60 的两个提交边界与完整进程重启。

    Args:
        admin: 原研究安装的隔离库管理连接。
        app: 原应用受限连接。
        issuer: 同库的独立合成签发登录。
        trust: 仅供测试的合成签发配置。
        target: 后继成本截点的 Q60。
        bearer: 已授权合成主体的应用凭据。
        claims: 覆盖后继 Q60 的签名声明模板。
        actor: 原主体 ID。
    Returns:
        无。
    Raises:
        AssertionError: 提交边界、恢复身份或历史发生变化。
    """
    session, operation = uuid4(), uuid4()
    raw = canonical_json_bytes({**claims, "session": str(session), "operation": str(operation), "action": _DECISION.value})
    signature = digest(trust.key, _SIGNATURE_DOMAIN + raw, "sha256")
    read = {
        "app": app.url.render_as_string(hide_password=False), "tenant": str(target.tenant_id),
        "operation": str(operation), "input_id": str(target.input_key.id), "input_version": str(target.input_key.version),
        "input_sha": target.input_key.sha256, "bearer": bearer.hex(),
    }
    write = {
        **read, "issuer": issuer.url.render_as_string(hide_password=False), "issuer_id": str(trust.issuer),
        "approval": str(trust.approval), "key": trust.key.hex(), "claim": raw.hex(), "signature": signature.hex(),
    }
    assert _committed_state(admin, target.tenant_id, operation) == (0, 0, 0, 0)
    _child("issue-exit", write, _ISSUE_EXIT)
    assert _committed_state(admin, target.tenant_id, operation) == (1, 1, 0, 0)
    _child("decision-exit", write, _DECISION_EXIT)
    assert _committed_state(admin, target.tenant_id, operation) == (1, 1, 1, 1)
    recovered = _child("read", read)
    recovered_fields = loads(recovered)
    assert isinstance(recorded_at := recovered_fields.pop("recorded_at"), str)
    assert datetime.fromisoformat(recorded_at).utcoffset() is not None
    assert recovered_fields == {
        "operation": str(operation),
        "session": str(session),
        "actor": str(actor),
        "brief": str(target.brief_key.id),
        "brief_version": target.brief_key.version,
        "brief_sha256": target.brief_key.sha256,
        "brief_bytes_sha256": sha256(target.body).hexdigest(),
        "action": _DECISION.value,
        "claim_sha256": sha256(_SIGNATURE_DOMAIN + raw + signature).hexdigest(),
    }
    assert _child("replay", write) == recovered
    assert _child("read", read) == recovered
    assert _committed_state(admin, target.tenant_id, operation) == (1, 1, 1, 1)


def _exit_after_commit(engine: Engine, status: int) -> None:
    """参数为当前子进程的目标引擎和退出码。完成真实提交后立即退出。"""
    commit = engine.dialect.do_commit

    def finish(dbapi_connection: PoolProxiedConnection) -> Never:
        """参数为测试数据库连接。提交成功后直接退出进程，提交失败时抛原数据库错误。"""
        commit(dbapi_connection)
        _exit(status)

    engine.dialect.do_commit = finish


def _main() -> None:
    """从标准输入获取合成输入并用正常服务或原只读仓储执行。异常时子进程以失败状态结束。"""
    mode = argv[1]
    request: dict[str, str] = load(stdin)
    bearer = bytes.fromhex(request["bearer"])
    operation = UUID(request["operation"])
    app = create_engine(request["app"], poolclass=NullPool, hide_parameters=True)
    briefs = PostgresPublishedBriefs(app)
    target = briefs.read(UUID(request["tenant"]), BriefKey(
        UUID(request["input_id"]), int(request["input_version"]), request["input_sha"],
    ), bearer)
    if mode != "read":
        issuer = create_engine(request["issuer"], poolclass=NullPool, hide_parameters=True)
        trust = SyntheticBriefProviderTrust(UUID(request["issuer_id"]), UUID(request["approval"]), bytes.fromhex(request["key"]))
        service = SyntheticBriefReviewService(trust, PostgresSyntheticBriefSessionIssuer(issuer), briefs)
        if mode == "issue-exit":
            _exit_after_commit(issuer, _ISSUE_EXIT)
        elif mode == "decision-exit":
            _exit_after_commit(app, _DECISION_EXIT)
        else:
            assert mode == "replay"
        receipt = service.record_decision(
            target, operation, bearer, _DECISION, bytes.fromhex(request["claim"]), bytes.fromhex(request["signature"]),
        )
        assert receipt == briefs.read_session_evidence(target, operation, bearer).receipt

    evidence = briefs.read_session_evidence(target, operation, bearer)
    print(dumps({
        "operation": str(evidence.receipt.operation_id), "session": str(evidence.session_id),
        "recorded_at": evidence.receipt.recorded_at.isoformat(),
        "actor": str(evidence.receipt.actor_id), "brief": str(evidence.receipt.brief_key.id),
        "brief_version": evidence.receipt.brief_key.version, "brief_sha256": evidence.receipt.brief_key.sha256,
        "brief_bytes_sha256": sha256(target.body).hexdigest(),
        "action": briefs.read_decision(target, operation, bearer).value, "claim_sha256": evidence.claim_sha256,
    }, sort_keys=True))


if __name__ == "__main__":
    _main()
