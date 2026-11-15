"""在独占受保护 BUY 数据库共装并读取真实 M1 合成来源。"""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.o28_research_parent import Row

_B0 = Path(__file__).resolve().parents[3]
_M1 = _B0.parent / "M1-O07-Sealed-Readback-worktree-20261114"
_M1_HEAD = "539d23859a21ce81830e10dec0e37e8c5ce8dd43"
_BOOTSTRAP_ANCHOR = b"-- parent-001 four real existing parent tables"
_SUFFIX_SHA = "edf349a5aadc8ebfc6fa23711038fd30e6d0ed7bec505a121ad4b2d300e7754c"
_REVISION_BASE = "0008_candidate_intake"
_REVISION_M1 = "0018_candidate_timed_witness"
_MIGRATE = (
    "import sys; from tests.integration.investment.conftest import run_alembic_upgrade; "
    "run_alembic_upgrade(sys.stdin.read(), revision=sys.argv[1])"
)
_CHILD = Path(__file__).with_name("fixtures") / "m1_source_capture_child.py"
_BUNDLE_KEYS = ("evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256")
_READ_PHYSICAL = text(f"""
    SELECT jsonb_build_array(to_jsonb(b),b.xmin::text,b.ctid::text,to_jsonb(i),i.xmin::text,i.ctid::text,
               to_jsonb(a),a.xmin::text,a.ctid::text,to_jsonb(w),w.xmin::text,w.ctid::text)::text
    FROM (SELECT * FROM dayu_platform.quant_experiment_units
          WHERE {" AND ".join(f"{k}=:{k}" for k in phase._UNIT_KEY)}) u
    JOIN dayu_platform.quant_evidence_bundles b USING (tenant_id, {", ".join(_BUNDLE_KEYS)})
    JOIN dayu_platform.quant_evidence_bundle_items i USING (tenant_id, {", ".join(_BUNDLE_KEYS)})
    JOIN dayu_platform.quant_artifacts a USING (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
    JOIN dayu_capture_evidence_lifecycle_candidate.winners_v1 w USING (tenant_id, {", ".join(_BUNDLE_KEYS)})
""")


@dataclass(frozen=True, slots=True)
class M1BuyEvidence:
    """已提交来源所属租户、证券及实际 Q07 全键。"""

    tenant: UUID
    security: UUID
    bundle: Row


def _run_m1(admin: Engine, arguments: tuple[str, ...], *, stdin: str) -> str:
    """在固定 M1 工作树和隔离库执行测试子进程。摘要、退出状态或写入范围失配时抛异常。"""
    assert admin.url.host == "127.0.0.1" and admin.url.username == "postgres"
    assert isinstance(database := admin.url.database, str) and database.startswith("dayu_shadow_v6_")
    head = subprocess.check_output(("git", "-C", str(_M1), "rev-parse", "HEAD"), text=True).strip()
    assert head == _M1_HEAD
    assert not subprocess.check_output(("git", "-C", str(_M1), "status", "--porcelain"))
    pythonpath = [_M1]
    if dependency_path := os.environ.get("DAYU_M1_TEST_DEPENDENCIES"):
        pythonpath.append(Path(dependency_path).resolve(strict=True))
    completed = subprocess.run(
        (sys.executable, *arguments), cwd=_M1, input=stdin, text=True, capture_output=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(map(str, pythonpath)), "PYTHONDONTWRITEBYTECODE": "1"},
        check=False, timeout=60,
    )
    assert completed.returncode == 0, f"M1 integration child exited {completed.returncode}: {completed.stderr[-1800:]}"
    return completed.stdout


def _upgrade(admin: Engine, revision: str) -> None:
    """经 M1 原 Alembic 环境升级隔离库。版本或迁移错误时抛异常。"""
    assert revision in {_REVISION_BASE, _REVISION_M1}
    _run_m1(admin, ("-c", _MIGRATE, revision), stdin=admin.url.render_as_string(hide_password=False))
    with admin.begin() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == revision


def bootstrap_m1_protected_buy_database(admin: Engine, bootstrap: bytes) -> None:
    """以真实 0008 加冻结 B0 父链后缀建立隔离物理环境。发生碰撞或漂移时抛异常。"""
    assert bootstrap.count(_BOOTSTRAP_ANCHOR) == 1
    suffix = bootstrap[bootstrap.index(_BOOTSTRAP_ANCHOR):]
    assert sha256(suffix).hexdigest() == _SUFFIX_SHA
    _upgrade(admin, _REVISION_BASE)
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("BEGIN;\n" + suffix.decode(), execution_options=archive._NO_PARAMETERS)


def upgrade_protected_buy_to_m1_source_revision(admin: Engine) -> None:
    """在原 BUY Job 权限已装入的隔离库运行原 M1 0009–0018，迁移失败时抛异常。"""
    _upgrade(admin, _REVISION_M1)


def capture_m1_buy_evidence(admin: Engine, temp_path: Path) -> M1BuyEvidence:
    """由 M1 原服务和候选 S3 提交一个合成成员，返回已恢复的实际 Q07 键。"""
    raw = _run_m1(admin, (str(_CHILD),), stdin=json.dumps({
        "bootstrap_dsn": admin.url.render_as_string(hide_password=False), "temp_path": str(temp_path.resolve()),
    }))
    report = json.loads(raw)
    assert report.keys() == {"tenant_id", "security_id", *_BUNDLE_KEYS}
    tenant, security = UUID(report["tenant_id"]), UUID(report["security_id"])
    digest = report["evidence_bundle_sha256"]
    assert type(report["evidence_bundle_version"]) is int and report["evidence_bundle_version"] == 1
    assert isinstance(digest, str) and len(digest) == 64 and bytes.fromhex(digest).hex() == digest
    return M1BuyEvidence(tenant, security, {
        "tenant_id": tenant, "evidence_bundle_id": UUID(report["evidence_bundle_id"]),
        "evidence_bundle_version": 1, "evidence_bundle_sha256": digest,
    })


def read_native_m1_evidence_physical(conn: Connection, unit: Row) -> str:
    """沿实际 Q12 读取 Q02、Q07、Q08 及胜出的完整行和物理版本，失配时抛异常。"""
    value = conn.execute(_READ_PHYSICAL, unit).scalar_one()
    assert isinstance(value, str)
    return value
