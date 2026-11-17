"""使用真实影子结算 CLI 并由独立连接核对其原生回执。"""

from os import defpath, environ
from pathlib import Path
from signal import SIGTERM
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired
from sys import executable
from time import monotonic, sleep
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.jobs import build_canonical_document
from dayu.investment.storage._shadow_settlement_readback import ShadowSettlementReadback

SETTLEMENT_CLI_WORKER = "synthetic-platform-settlement"
_READY_JOB_STATES = ("ready", "leased", "succeeded")
_JOB_STATES = text("""
    SELECT id,state FROM dayu_platform.job_runs
    WHERE tenant_id=:tenant AND id=ANY(CAST(:jobs AS uuid[]))
""")


def settlement_cli_args(workspace: Path, tenant: UUID) -> list[str]:
    """返回隔离工作区和租户的 CLI 参数，无外部 I/O。"""
    return [executable, "-m", "dayu", "platform", "worker", "--tenant-id", str(tenant),
            "--queue", "shadow-settlement", "--worker-id", SETTLEMENT_CLI_WORKER, "--base", str(workspace)]


def settlement_cli_env(app: Engine) -> dict[str, str]:
    """参数为受限应用引擎。返回隔离进程环境，连接地址只在环境传递。"""
    return {
        "PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
        "DAYU_PLATFORM_ENABLED": "1", "DAYU_PLATFORM_PROFILE": "integration",
        "DAYU_PLATFORM_POSTGRES_DSN": app.url.render_as_string(hide_password=False),
    }


def run_settlement_cli_jobs(
    admin: Engine, app: Engine, tenant: UUID, jobs: tuple[UUID, ...], workspace: Path,
) -> None:
    """运行一个真实 CLI Worker，直到独立连接读回指定任务的成功状态。

    参数为隔离管理与应用引擎、合成租户、已确认 Job 和进程工作区。无返回值。
    Job 不存在、超时、失败或进程未正常停止时抛断言或进程异常。
    """
    assert jobs and len(set(jobs)) == len(jobs)
    workspace.mkdir(parents=True, exist_ok=True)
    output = workspace / "settlement-worker.log"
    completed = False
    with output.open("w", encoding="utf-8") as log:
        process = Popen(
            settlement_cli_args(workspace, tenant), stdin=DEVNULL, stdout=log, stderr=STDOUT,
            env=settlement_cli_env(app), text=True,
        )
        try:
            until = monotonic() + 90
            while process.poll() is None and monotonic() < until:
                with admin.connect() as observer:
                    states = observer.execute(_JOB_STATES, {"tenant": tenant, "jobs": list(jobs)}).all()
                assert len(states) == len(jobs) and all(state in _READY_JOB_STATES for _, state in states), states
                if all(state == "succeeded" for _, state in states):
                    completed = True
                    break
                sleep(0.05)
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
