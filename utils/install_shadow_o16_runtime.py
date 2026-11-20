"""在已验实际 Q0 前驱上装配原 O16 发布与冷读门。"""

from argparse import ArgumentParser
from os import environ
from pathlib import Path
from sys import stderr
from uuid import UUID

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from utils import install_shadow_o16_cohort as r21
from utils import install_shadow_o16_prerequisites as p1
from utils import install_shadow_o16_q0_owner as q0
from utils import shadow_o16_catalog as catalog
from utils.install_shadow_research_staging import _NO_PARAMETERS, ShadowResearchInstallError

_INSTALL_DSN = "DAYU_SHADOW_O16_RUNTIME_INSTALL_DSN"
_SUCCESS = "SHADOW_O16_RUNTIME_INSTALLED"
# 固定受影响关系及原审批、配置目录的锁序，保持早期装配的相对顺序。
_STAGED_RELS = (
    "dayu_platform.quant_artifacts",
    "dayu_platform.staged_r21_mark_approvals_v1",
    "dayu_platform.staged_r21_reference_approvals_v1",
    "dayu_fill_control.producer_config_v1",
    "dayu_fill_source.release_approvals_v1",
    "dayu_fill_source.source_approvals_v1",
    "dayu_platform.quant_input_snapshots",
    "dayu_platform.quant_market_event_snapshots",
    "dayu_platform.quant_evidence_bundles",
    "dayu_platform.quant_evidence_bundle_items",
    "dayu_platform.quant_decision_batches",
    "dayu_platform.shadow_portfolios",
    "dayu_platform.shadow_cash_accounts",
    "dayu_platform.shadow_position_lots",
    "dayu_platform.baseline_allocation_batches",
    "dayu_platform.baseline_allocation_lines",
)
_CURRENT = text("""
    SELECT producer_rule_version,config_version FROM dayu_fill_control.producer_config_v1
    WHERE tenant_id=:tenant AND is_current AND retired_at IS NULL
""")


def _verify_q0(
    conn: Connection, tenant: UUID, archive: Path, runtime: catalog.RuntimeCatalog | None,
) -> tuple[str, int, str]:
    """对同根 conn 重证 tenant 的 Q0/R21 marker、原发布登录和 hooks，失配时拒绝。"""
    publisher, oid, marker = q0._read_marker(conn, tenant)
    r21_marker, other_oids = q0._r21_state(conn, tenant, archive=archive, initial=False, runtime=runtime)
    if oid in other_oids or conn.execute(q0._ROLE, {"login": publisher}).one_or_none() != (oid, publisher):
        raise ShadowResearchInstallError("O16 原独立 Q0 发行身份漂移")
    q0._verify_groups(conn, oid, installed=True)
    q0._hook_rows(conn, q0._AFTER)
    _, routines = q0._source()
    prior = q0._verify_owner_catalog(conn, routines, runtime=runtime)
    if marker != q0._marker_value(publisher, oid, tenant, r21_marker, prior):
        raise ShadowResearchInstallError("O16 原 Q0 owner 目录及标记不符")
    return publisher, oid, marker


def _active_q0(conn: Connection, tenant: UUID, publisher: str, oid: int) -> tuple[int, int, str]:
    """复验真正启用的原配置、当前租户及每一件原闭包审批，返回配置期望键或拒绝。"""
    if conn.execute(q0._ACTIVE, {"tenant": tenant}).scalar_one_or_none() is not True:
        raise ShadowResearchInstallError("O16 安装需要活跃已绑定的合成租户")
    if conn.execute(q0._R21_COHORT, {"tenant": tenant}).one_or_none() is None:
        raise ShadowResearchInstallError("O16 安装需要实际原 R21 开仓审批")
    row = conn.execute(_CURRENT, {"tenant": tenant}).one_or_none()
    if row is None:
        raise ShadowResearchInstallError("O16 安装需要真正启用的原 Q0 配置")
    rule, version = row
    conn.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})
    document, sources, config_hash = q0._published(
        conn, {"tenant": tenant, "rule": rule, "version": version}, tenant, publisher, oid,
    )
    identities = q0._source_closure(conn, tenant, document, sources)
    # 用持有原最小执行权的身份复验收据，不以管理员权限读值替代原批准。
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
    for identity in sorted(identities):
        conn.execute(q0._SOURCE_APPROVED, {
            "tenant": tenant, "identity": identity.decode("utf-8"), "hash": config_hash,
        }).scalar_one()
    conn.exec_driver_sql("RESET ROLE")
    return rule, version, config_hash


def install_shadow_o16_runtime(engine: Engine, database: str, archive_root: Path, tenant: UUID) -> str:
    """在指定 database 的经审前驱上提交 O16 runtime；同版只读，失配即整笔拒绝。"""
    q0._verify_engine(engine, database)
    if type(tenant) is not UUID or tenant.int == 0:
        raise ShadowResearchInstallError("O16 安装租户标识不符")
    runtime = catalog.load_runtime_catalog(r21._ASSETS, r21._ORDERED_SHA)
    with engine.connect() as observer:
        reentry = catalog.read_runtime_marker(observer) is not None
    with engine.begin() as conn:
        p1._configure_transaction(conn, database, reentry=reentry)
        witness = acquire_migration_lock(conn)
        conn.exec_driver_sql(p1._F0_PARENT_LOCK)
        lock_mode = "ACCESS SHARE" if reentry else "SHARE ROW EXCLUSIVE"
        conn.exec_driver_sql("LOCK TABLE " + ",".join(_STAGED_RELS) + " IN " + lock_mode + " MODE")
        original = p1._read_protected(conn)
        f0 = r21._f0_predecessor(conn)
        installed = catalog.verify_installed_runtime(conn, r21._ASSETS, r21._ORDERED_SHA)
        if reentry != (installed is not None):
            raise ShadowResearchInstallError("O16 运行层安装状态已改变")
        prior = _verify_q0(conn, tenant, archive_root, installed)
        if not reentry:
            catalog.verify_runtime_absent(conn, runtime)
            _, _, config_hash = _active_q0(conn, tenant, prior[0], prior[1])
            retained_r21 = conn.execute(q0._R21_DATA_HASH, {"tenant": tenant}).scalar_one()
            for sql in runtime.scripts:
                conn.exec_driver_sql(sql, execution_options=_NO_PARAMETERS)
            catalog.install_canonical_quote(conn, runtime)
            catalog.seal_runtime_catalog(conn, runtime)
            if (
                _verify_q0(conn, tenant, archive_root, runtime) != prior
                or conn.execute(q0._R21_DATA_HASH, {"tenant": tenant}).scalar_one() != retained_r21
            ):
                raise ShadowResearchInstallError("O16 安装改变原 R21 或 Q0 前驱")
            rule, version = conn.execute(_CURRENT, {"tenant": tenant}).one()
            if conn.execute(q0._CFG, {"tenant": tenant, "rule": rule, "version": version}).one()._mapping[
                "config_hash"
            ] != config_hash:
                raise ShadowResearchInstallError("O16 安装改变原生 Q0 当前配置")
        if p1._read_protected(conn) != original or r21._f0_predecessor(conn) != f0:
            raise ShadowResearchInstallError("O16 安装改变原 F0/O15/O44 前像")
        assert_migration_lock(conn, witness)
    return runtime.source_sha256


def main() -> int:
    """接受明确专用目标、归档和租户；返回安全失败状态或实际安装摘要。"""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--tenant-id", required=True, type=UUID)
    args = parser.parse_args()
    try:
        if not (dsn := environ.get(_INSTALL_DSN)):
            raise ShadowResearchInstallError("缺少 O16 专用安装连接")
        engine = create_engine(make_url(dsn), hide_parameters=True, poolclass=NullPool, connect_args={"connect_timeout": 10})
        try:
            digest = install_shadow_o16_runtime(engine, args.database, args.archive_root, args.tenant_id)
        finally:
            engine.dispose()
    except (OSError, ValueError, SQLAlchemyError, PlatformMigrationAdmissionError, ShadowResearchInstallError):
        print("O16 运行层安装未确认", file=stderr)
        return 2
    print(_SUCCESS, digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
