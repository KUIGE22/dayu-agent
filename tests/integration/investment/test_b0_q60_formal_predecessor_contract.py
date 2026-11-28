"""在真实 F0 安装协议上验证 Q60 还涉及旧对象和 M3 前沿契约，绝不伪造 I。"""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from tests.integration.investment.test_b0_m3_decoupled_install import _migrate

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_JOB_ACCESS = _ROOT / "docs/plans/shadow-execution-owner-20261114/job-owner-access.sql"
_JOB_ACCESS_SHA256 = "bece54368c933f5a45e44006da18b03427466834a43ae845b8a5478e17809f65"


def test_real_f0_successor_does_not_silently_admit_old_q60_access_or_m3_frontier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实安装 F0 后验证既有两个不同契约均不会被目录扩展自动修复。

    Args:
        tmp_path: 本测试独占的临时 authority 目录根。
        monkeypatch: 只向本测试提供原 anchor 环境变量。
    Returns:
        无；保留真实 P/B/F/E/I，验证拒绝及回滚后的 F0 当前准入与私有0009头。
    Raises:
        AssertionError: 前沿、SQL错误、回滚后准入或原件摘要不符。
        DBAPIError: 隔离集群或真正 F0 安装失败。
        PlatformMigrationAdmissionError: 非本用例预期的正式准入失败。
    """
    raw = _JOB_ACCESS.read_bytes()
    assert sha256(raw).hexdigest() == _JOB_ACCESS_SHA256
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
    with contextmanager(_original_cluster)() as engine:
        _migrate(engine)
        monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
        with engine.connect() as installer:
            carrier = provision_migration_authority(installer, anchor)
            config = Config(str(_ROOT / "alembic.ini"), ini_section="shadow_f0", attributes={
                "connection": installer, _OPERATION: uuid4(),
            })
            command.upgrade(config, "head")
            del config.attributes[_OPERATION]
            command.current(config)
            with installer.begin():
                witness = acquire_migration_lock(installer)
                history = read_locked_migration_authority_history(installer, witness, carrier)
                assert tuple(receipt.node for receipt in history) == tuple("PBFEI")
                assert installer.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0010_agent_run_outcomes"
                assert installer.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalar_one() == "0009_human_sessions"
                require_human_session_schema(installer, witness)
            with pytest.raises(DBAPIError) as refused, installer.begin():
                acquire_migration_lock(installer)
                installer.exec_driver_sql(raw.decode("utf-8"), execution_options={"no_parameters": True})
            assert isinstance(refused.value.orig, PgError)
            assert refused.value.orig.sqlstate == "55000"
            assert refused.value.orig.diag.message_primary == "SHADOW_JOB_OWNER_BASELINE_DRIFT"
            with monkeypatch.context() as absent_anchor:
                absent_anchor.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
                with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_ANCHOR_REQUIRED$"):
                    _migrate(engine)
            with pytest.raises(PlatformMigrationAdmissionError, match="^F0_OUTCOME_CATALOG_CONFLICT$"), installer.begin():
                witness = acquire_migration_lock(installer)
                installer.exec_driver_sql("ALTER TABLE dayu_platform.agent_run_outcome_commits SET (fillfactor=80)")
                require_human_session_schema(installer, witness)
            _migrate(engine)
            command.current(config)
            with installer.begin():
                assert read_locked_migration_authority_history(installer, acquire_migration_lock(installer), carrier) == history
                assert installer.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0010_agent_run_outcomes"
                assert installer.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalar_one() == "0009_human_sessions"
    print("Q60_REAL_PREDECESSOR: genuine PBFEI/0010; M3 accepted/replayed; old Job access rejected; history unchanged")
