"""从真实影子执行 CLI 获得独立读回的持久 Job 结果。"""

from os import defpath, environ
from pathlib import Path
from signal import SIGTERM
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired
from sys import executable
from time import monotonic, sleep
from uuid import UUID

from sqlalchemy import Engine, text

from dayu.investment.domain.jobs import CanonicalJobDocument, parse_canonical_document
from dayu.investment.storage._shadow_execution_issue import IssuedShadowExecution

_WORKER = "synthetic-native-shadow-execution"
_JOB = text("SELECT state,current_attempt_number FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant,:job)")
_RECEIPT = text("""
    SELECT a.worker_id,a.fence,l.release_reason,r.outcome,r.result_bytes,r.result_sha256
    FROM dayu_platform.job_attempts a
    JOIN dayu_platform.job_leases l
      ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(a.tenant_id,a.job_run_id,a.id,a.fence)
    JOIN dayu_platform.job_attempt_receipts r
      ON (r.tenant_id,r.job_run_id,r.attempt_id)=(a.tenant_id,a.job_run_id,a.id)
    WHERE (a.tenant_id,a.job_run_id)=(:tenant,:job)
""")


def run_shadow_execution_cli(
    admin: Engine, app: Engine, issued: IssuedShadowExecution, workspace: Path,
) -> CanonicalJobDocument:
    """参数为隔离管理和应用引擎、真实签发回执及工作区。返回独立读回的完成文档，失配或超时抛断言。"""
    tenant = UUID(issued.job.tenant_id.value)
    keys = {"tenant": tenant, "job": issued.job.job_id}
    with admin.connect() as observer:
        assert observer.execute(_JOB, keys).one() == ("ready", 0)
    workspace.mkdir(parents=True, exist_ok=True)
    output = workspace / "shadow-execution-worker.log"
    completed = False
    with output.open("w", encoding="utf-8") as log:
        process = Popen(
            [executable, "-m", "dayu", "platform", "worker", "--tenant-id", str(tenant),
             "--queue", "shadow-execution", "--worker-id", _WORKER, "--base", str(workspace)],
            stdin=DEVNULL, stdout=log, stderr=STDOUT, text=True,
            env={
                "PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
                "DAYU_PLATFORM_ENABLED": "1", "DAYU_PLATFORM_PROFILE": "integration",
                "DAYU_PLATFORM_POSTGRES_DSN": app.url.render_as_string(hide_password=False),
            },
        )
        try:
            until = monotonic() + 45
            while process.poll() is None and monotonic() < until:
                with admin.connect() as observer:
                    state, attempts = observer.execute(_JOB, keys).one()
                if (state, attempts) == ("succeeded", 1):
                    completed = True
                    break
                assert (state, attempts) in (("ready", 0), ("leased", 1)), (state, attempts)
                sleep(0.1)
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
    with admin.connect() as observer:
        worker, fence, reason, outcome, raw, digest = observer.execute(_RECEIPT, keys).one()
    assert (worker, fence, reason, outcome) == (_WORKER, 1, "completion", "succeeded")
    assert isinstance(raw, bytes)
    document = parse_canonical_document(raw.decode(), schema_name="shadow_execution_result.v1", schema_version=1)
    assert (document.canonical_bytes, document.sha256) == (raw, digest)
    return document
