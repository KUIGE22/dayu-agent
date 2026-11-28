"""真实八 revision 基线的 F3 阻断反例；没有 stamp、诊断起库或修改 F0 校验。"""

from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from psycopg import Error as PgError
import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from utils.audit_m3_predecessor_closure import build_manifest, render_manifest, split_statements

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_P1 = _ROOT.parent / "full88-native-original-schema-bootstrap-v2-parent-source-20261025/p1.sql"
_MANIFEST = _ROOT / "docs/plans/m3-f3-predecessor-20261125/structure-manifest.json"
_P1_SHA256 = "e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac"
_Q60_CREATE = 62
_Q01_CREATE = 3
_Q01_ARC_FOREIGN_KEY = 2044


@pytest.fixture(scope="module")
def formal_pg() -> Iterator[Engine]:
    """参数无；先核清单再运行真实八 revision 产出独占 PG16；漂移或起库失败传播异常并清理资源。"""
    assert _MANIFEST.read_bytes() == render_manifest(build_manifest(_ROOT.parent)).encode()
    with contextmanager(_original_cluster)() as engine:
        yield engine


def _catalog(engine: Engine) -> bytes:
    """参数为独占正式基线引擎；返回原目录全部规范字节；头、守卫或 ACL 漂移即抛异常。"""
    with engine.begin() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0008_candidate_intake"
        assert connection.exec_driver_sql("SELECT to_regnamespace('dayu_human_session_v1')").scalar_one() is None
        return capture_f0_baseline_receipt(connection, acquire_migration_lock(connection)).catalog_bytes


def _statement(ordinal: int) -> bytes:
    """参数为原 P1 编号；返回刚核验摘要的原 SQL 体；漂移或越界抛断言/索引异常。"""
    raw = _P1.read_bytes()
    assert sha256(raw).hexdigest() == _P1_SHA256
    statement = split_statements(raw)[ordinal - 1]
    assert statement.ordinal == ordinal
    return statement.body


def test_real_q60_addition_is_not_admitted_by_closed_f0_baseline(formal_pg: Engine) -> None:
    """参数为正式 0008；原字节新建真实 Q60 即被原校验拒绝，整根回滚后字节/头不变；失配抛断言。"""
    before = _catalog(formal_pg)
    statement = _statement(_Q60_CREATE)
    with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"), formal_pg.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(statement.decode(), execution_options={"no_parameters": True})
        capture_f0_baseline_receipt(connection, witness)
    assert _catalog(formal_pg) == before
    print("F3_Q60_VS_F0_BASELINE: REJECTED; root rollback, original head/catalog bytes unchanged")


def test_q01_exact_arc_key_cannot_be_supplied_by_unmodified_0008(formal_pg: Engine) -> None:
    """参数为正式 0008；真实 Q01 FK 因缺原权威列被拒绝，不替换 ARC/lease，回滚后字节/头不变；失配抛断言。"""
    before = _catalog(formal_pg)
    with pytest.raises(DBAPIError) as refused, formal_pg.begin() as connection:
        acquire_migration_lock(connection)
        for ordinal in (_Q01_CREATE, _Q01_ARC_FOREIGN_KEY):
            connection.exec_driver_sql(_statement(ordinal).decode(), execution_options={"no_parameters": True})
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "42703"
    assert _catalog(formal_pg) == before
    print("F3_Q01_VS_ORIGINAL_ARC: REJECTED 42703; root rollback, original head/catalog bytes unchanged")


def test_repeated_audit_is_byte_identical_without_installing_anything(formal_pg: Engine) -> None:
    """参数为正式基线；返回无，重复重算结构清单及原目录完全一致；不是重复安装成功声明，失配抛断言。"""
    before = _catalog(formal_pg)
    first = render_manifest(build_manifest(_ROOT.parent)).encode()
    assert render_manifest(build_manifest(_ROOT.parent)).encode() == first == _MANIFEST.read_bytes()
    assert _catalog(formal_pg) == before
    print("F3_AUDIT_REPLAY: byte-identical; installable=false; NOT an install acceptance")
