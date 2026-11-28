"""使用真实影子结算 CLI 并由独立连接核对其原生回执。"""

from os import defpath, environ
from pathlib import Path
from signal import SIGTERM
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired
from sys import executable
from time import monotonic, sleep
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import URL

from dayu.investment.domain.jobs import build_canonical_document
from dayu.investment.storage._shadow_settlement_readback import ShadowSettlementReadback

SETTLEMENT_CLI_WORKER = "synthetic-platform-settlement"
_READY_JOB_STATES = (None, "ready", "leased", "succeeded")
_JOB_STATES = text("""
    SELECT o.obligation_id,j.id,j.state
    FROM dayu_platform.shadow_settlement_obligations o
    LEFT JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(o.tenant_id,o.continuation_job_run_id)
    WHERE o.tenant_id=:tenant AND o.obligation_id=ANY(CAST(:obligations AS uuid[]))
""")


def settlement_cli_args(workspace: Path, tenant: UUID) -> list[str]:
    """返回隔离工作区和租户的 CLI 参数，无外部 I/O。"""
    return [executable, "-m", "dayu", "platform", "worker", "--tenant-id", str(tenant),
            "--queue", "shadow-settlement", "--worker-id", SETTLEMENT_CLI_WORKER, "--base", str(workspace)]


def settlement_cli_env(app: Engine, *, system_url: URL | None = None) -> dict[str, str]:
    """参数为受限应用引擎及可选 SYSTEM 目标。返回隔离进程环境，连接地址仅通过环境传递。"""
    env = {
        "PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
        "DAYU_PLATFORM_ENABLED": "1", "DAYU_PLATFORM_PROFILE": "integration",
        "DAYU_PLATFORM_POSTGRES_DSN": app.url.render_as_string(hide_password=False),
    }
    if system_url is not None:
        env["DAYU_SHADOW_SETTLEMENT_SYSTEM_DSN"] = system_url.render_as_string(hide_password=False)
    return env


def run_settlement_cli_for_obligations(
    admin: Engine, app: Engine, tenant: UUID, obligations: tuple[UUID, ...], workspace: Path,
    *, system_url: URL | None = None, timeout_seconds: float = 90,
) -> tuple[UUID, ...]:
    """运行一个真实 CLI Worker，直到独立连接读回指定任务的成功状态。

    参数为隔离引擎、合成租户、原义务、工作区、可选 SYSTEM 目标与最长等待时间。
    按义务顺序返回已完成的实际 Job ID。义务缺失、超时、失败或停机异常时抛异常。
    """
    assert obligations and len(set(obligations)) == len(obligations)
    workspace.mkdir(parents=True, exist_ok=True)
    output = workspace / "settlement-worker.log"
    completed: dict[UUID, UUID] = {}
    with output.open("w", encoding="utf-8") as log:
        process = Popen(
            settlement_cli_args(workspace, tenant), stdin=DEVNULL, stdout=log, stderr=STDOUT,
            env=settlement_cli_env(app, system_url=system_url), text=True,
        )
        try:
            until = monotonic() + timeout_seconds
            while process.poll() is None and monotonic() < until:
                with admin.connect() as observer:
                    states = observer.execute(_JOB_STATES, {
                        "tenant": tenant, "obligations": list(obligations),
                    }).all()
                assert len(states) == len(obligations) and all(state in _READY_JOB_STATES for _, _, state in states), states
                if all(state == "succeeded" for _, _, state in states):
                    for obligation, job, _ in states:
                        assert isinstance(obligation, UUID) and isinstance(job, UUID)
                        completed[obligation] = job
                    break
                sleep(0.2)
        finally:
            if process.poll() is None:
                process.send_signal(SIGTERM)
            try:
                exit_code = process.wait(timeout=20)
            except TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
    assert completed and exit_code == 0, output.read_text()
    return tuple(completed[obligation] for obligation in obligations)


def assert_worker_settlement_receipt(
    conn: Connection, tenant: UUID, job_id: UUID, retained: ShadowSettlementReadback,
) -> None:
    """用独立连接比对 Job 回执和已验证的原生结算结果。快照、字节或摘要不符时抛断言。"""
    expected = build_canonical_document({
        "obligation_id": str(retained.obligation_id),
        "economic_commit_ordinal": retained.economic_ordinal,
        "economic_manifest_root_sha256": retained.economic_manifest_sha256,
        "economic_commit_sha256": retained.economic_commit_sha256,
        "ledger_transaction_id": str(retained.ledger_transaction_id),
        "transaction_fingerprint": retained.ledger_transaction_sha256,
        "event_ordinal": retained.settlement_event_ordinal,
        "event_sha256": retained.settlement_event_sha256,
        "knowledge_commit_ordinal": retained.knowledge_ordinal,
        "knowledge_commit_sha256": retained.knowledge_commit_sha256,
    }, schema_name="investment.shadow-settlement-result", schema_version=1)
    assert conn.execute(text("""
        SELECT a.worker_id,a.fence,l.release_reason,r.outcome,r.result_bytes,r.result_sha256
        FROM dayu_platform.job_attempts a
        JOIN dayu_platform.job_leases l
          ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(a.tenant_id,a.job_run_id,a.id,a.fence)
        JOIN dayu_platform.job_attempt_receipts r
          ON (r.tenant_id,r.job_run_id,r.attempt_id)=(a.tenant_id,a.job_run_id,a.id)
        WHERE (a.tenant_id,a.job_run_id)=(:tenant,:job)
    """), {"tenant": tenant, "job": job_id}).one() == (
        SETTLEMENT_CLI_WORKER, 1, "completion", "succeeded", expected.canonical_bytes, expected.sha256,
    )
