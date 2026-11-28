"""在真实 0008 加独立 0009 上复核 Q60 正式化阻断，不执行诊断父链。"""

from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path

import pytest
from sqlalchemy import Engine

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from tests.integration.investment.test_b0_m3_decoupled_install import _migrate
from tests.integration.investment.test_b0_m3_f3_formal_boundary import _statement

pytestmark = pytest.mark.integration

_Q60_CREATE = 62
_Q68_CREATE = 70
_Q69_CREATE = 71
_ROOT = Path(__file__).resolve().parents[3]
_MANIFEST = _ROOT / "docs/plans/q60-formal-20261125/manifest.json"
_UNVERIFIED_FLAGS = (
    "installable", "formal_q60_install_verified", "formal_q60_replay_verified",
    "formal_q60_middle_failure_verified", "formal_end_to_end_verified",
)
_ROOT_TABLES = (
    (_Q60_CREATE, "human_decision_briefs"),
    (_Q68_CREATE, "human_decision_brief_inputs"),
    (_Q69_CREATE, "human_decision_brief_precedence_traces"),
)
_M3_CATALOG = """WITH namespace AS (
    SELECT oid FROM pg_namespace WHERE nspname='dayu_human_session_v1'
), relations AS (
    SELECT c.* FROM pg_class c JOIN namespace n ON n.oid=c.relnamespace
)
SELECT jsonb_build_object(
  'namespace',(SELECT jsonb_agg(to_jsonb(n) ORDER BY n.oid) FROM pg_namespace n
    WHERE n.oid IN (SELECT oid FROM namespace)),
  'relations',(SELECT jsonb_agg(to_jsonb(c) ORDER BY c.oid) FROM relations c),
  'columns',(SELECT jsonb_agg(to_jsonb(a) ORDER BY a.attrelid,a.attnum) FROM pg_attribute a
    WHERE a.attrelid IN (SELECT oid FROM relations)),
  'constraints',(SELECT jsonb_agg(to_jsonb(k) ORDER BY k.oid) FROM pg_constraint k
    WHERE k.connamespace IN (SELECT oid FROM namespace)),
  'indexes',(SELECT jsonb_agg(to_jsonb(i) ORDER BY i.indexrelid) FROM pg_index i
    WHERE i.indrelid IN (SELECT oid FROM relations)),
  'triggers',(SELECT jsonb_agg(to_jsonb(t) ORDER BY t.oid) FROM pg_trigger t
    WHERE t.tgrelid IN (SELECT oid FROM relations)),
  'policies',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_policy p
    WHERE p.polrelid IN (SELECT oid FROM relations)),
  'types',(SELECT jsonb_agg(to_jsonb(t) ORDER BY t.oid) FROM pg_type t
    WHERE t.typnamespace IN (SELECT oid FROM namespace)),
  'routines',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_proc p
    WHERE p.pronamespace IN (SELECT oid FROM namespace)),
  'platform_head',(SELECT jsonb_agg(to_jsonb(v) ORDER BY v.version_num) FROM public.alembic_version v),
  'm3_head',(SELECT jsonb_agg(to_jsonb(v) ORDER BY v.version_num)
    FROM dayu_human_session_v1.alembic_version v)
)::text"""


def _assert_unverified_manifest(manifest: dict[str, JsonValue]) -> None:
    """阻止把旧阻断清单升级为未经验证的正式验收。

    Args:
        manifest: 原独立阻断清单的 JSON 对象。
    Returns:
        无；反例回滚的通过不能等同正式安装器验收。
    Raises:
        AssertionError: 任一未验证标志不是 false，或反例回滚标志不是 true。
    """
    for name in _UNVERIFIED_FLAGS:
        assert manifest[name] is False, name
    assert manifest["counterexample_root_rollback_verified"] is True


@pytest.mark.parametrize("flag", _UNVERIFIED_FLAGS)
def test_boundary_manifest_rejects_any_unearned_acceptance_flag(flag: str) -> None:
    """逐项证明把正式验收标志改成 true 必须失败。

    Args:
        flag: 五个尚未验收的状态字段之一。
    Returns:
        无；只在内存篡改副本，不改原清单。
    Raises:
        AssertionError: 篡改未被拒绝，或错误未定位具体字段。
        OSError: 清单不可读。
        ValueError: 清单不是有效 JSON。
    """
    manifest = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    _assert_unverified_manifest(manifest)
    manifest[flag] = True
    with pytest.raises(AssertionError, match=rf"^{flag}(?:\n|$)"):
        _assert_unverified_manifest(manifest)


def test_boundary_manifest_pins_exact_frozen_sources_without_execution_plan() -> None:
    """只读重算独立阻断清单的来源和三个反例原始字节。

    Args:
        无；来源路径均由本仓固定测试清单指定。
    Returns:
        无，不执行 SQL，也不把结构投影认作正式安装顺序。
    Raises:
        AssertionError: 清单状态、原件长度、摘要或反例集合漂移。
        OSError: 固定原件缺失或不可读。
        ValueError: JSON 格式无效。
    """
    manifest = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    _assert_unverified_manifest(manifest)
    assert manifest["status"] == "BLOCKED_F0_CATALOG_COEXISTENCE_REQUIRED"
    assert manifest["installable"] is False and manifest["execution_plan"] is None
    for name in ("structure_manifest", "m3_manifest", "p1_source"):
        pin = manifest[name]
        raw = (_ROOT / pin["path"]).read_bytes()
        assert sha256(raw).hexdigest() == pin["sha256"]
        if "bytes" in pin:
            assert len(raw) == pin["bytes"]
    assert tuple((pin["ordinal"], pin["table"]) for pin in manifest["counterexample_blocks"]) == _ROOT_TABLES
    for pin in manifest["counterexample_blocks"]:
        raw = _statement(pin["ordinal"])
        assert len(raw) == pin["bytes"] and sha256(raw).hexdigest() == pin["sha256"]


@pytest.fixture(scope="module")
def formal_m3_pg() -> Iterator[Engine]:
    """创建正式基线并安装已验收的独立 M3。

    Args:
        无；不读取部署凭据。
    Yields:
        本模块独占、真实执行八份旧迁移及 M3 插件的 PG16 引擎。
    Raises:
        Exception: 测试集群、真实迁移或资源清理失败时传播原异常。
    """
    with contextmanager(_original_cluster)() as engine:
        _migrate(engine)
        yield engine


def _snapshot(engine: Engine) -> tuple[bytes, bytes]:
    """读取原 F0 与 M3 的完整规范目录及双版本头。

    Args:
        engine: 本模块拥有的隔离测试引擎。
    Returns:
        原 F0 基线回执字节和 M3 原始目录行规范 JSON 字节。
    Raises:
        PlatformMigrationAdmissionError: 原目录、M3 权限或双版本头不符合既有准入。
        AssertionError: 目录序列化结果不是文本。
        DBAPIError: 目录查询失败。
    """
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        original = capture_f0_baseline_receipt(connection, witness).catalog_bytes
        installed = connection.exec_driver_sql(_M3_CATALOG).scalar_one()
        assert isinstance(installed, str)
        return original, installed.encode("utf-8")


@pytest.mark.parametrize(("ordinal", "table"), _ROOT_TABLES)
def test_each_real_q60_root_conflicts_with_original_catalog_after_m3(
    formal_m3_pg: Engine, ordinal: int, table: str,
) -> None:
    """证明独立 M3 安装不能使旧 F0 闭集自动容纳任何一个 Q60 根表。

    Args:
        formal_m3_pg: 真实 0008 加独立 0009 的隔离引擎。
        ordinal: 冻结 P1 原始 CREATE TABLE 源块编号。
        table: 与该源块对应的精确平台表名。
    Returns:
        无；只证明正式安装阻断及失败全根回滚，不声称正向安装成功。
    Raises:
        AssertionError: 原校验未拒绝，回滚残留，或原目录、M3 目录及双头字节改变。
        DBAPIError: 隔离测试基础设施失败。
    """
    before = _snapshot(formal_m3_pg)
    statement = _statement(ordinal)
    with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"), formal_m3_pg.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(statement.decode("utf-8"), execution_options={"no_parameters": True})
        assert connection.exec_driver_sql(f"SELECT to_regclass('dayu_platform.{table}')").scalar_one() is not None
        require_human_session_schema(connection, witness)
        capture_f0_baseline_receipt(connection, witness)
    assert _snapshot(formal_m3_pg) == before
    with formal_m3_pg.connect() as connection:
        assert connection.exec_driver_sql(f"SELECT to_regclass('dayu_platform.{table}')").scalar_one() is None
    _migrate(formal_m3_pg)
    assert _snapshot(formal_m3_pg) == before
    print(f"Q60_FORMAL_BLOCKED: {table}; real 0008+0009; root rollback + M3 replay; both catalog/head bytes unchanged")
