"""从固定原生 SQL 在独占空 PostgreSQL 安装隔离研究续接。"""

from argparse import ArgumentParser
from hashlib import sha256
from os import environ
from pathlib import Path
from subprocess import SubprocessError, run
from sys import stderr

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_correlation_v2_sql import _CORRELATION_ACL, _CREATE, _FUNCTION_ACL
from dayu.investment.storage.migrations._f0_parent_security import (
    _OWNER_GRANTS,
    _POLICY_DDL,
    read_f0_parent_lock_only_ddl,
    read_f0_parent_lock_only_identities,
)
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock

_ROOT = Path(__file__).resolve().parents[1]
_STAGED = _ROOT / "docs/plans/shadow-execution-owner-20261114"
_INSTALL_DSN = "DAYU_SHADOW_RESEARCH_INSTALL_DSN"
_DRIVER = "postgresql+psycopg"
_SERVER_VERSION = "160014"
_SYSTEM_DATABASES = ("postgres", "template0", "template1")
_BOOTSTRAP = "full88-native-original-schema-bootstrap-v2-parent-source-20261025/bootstrap.sql"
_BOOTSTRAP_PIN = "9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6"
_NATIVE = "c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql"
_NATIVE_PIN = "2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e"
_V6 = (
    "full88-next-business-owner-existing22-corrective-runtime-v6-20261026/"
    "dayu/investment/storage/sql/shadow_execution"
)
_V6_PINS = (
    ("001_schema.sql", "fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8"),
    ("002_codecs.sql", "5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b"),
    ("003_auth.sql", "85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa"),
    ("004_requests.sql", "dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671"),
    ("005_execution.sql", "bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b"),
    ("006_finalizer.sql", "38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36"),
    ("007_grants.sql", "5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963"),
)
_JOB_OWNER_PIN = "bece54368c933f5a45e44006da18b03427466834a43ae845b8a5478e17809f65"
_F0_PIN = "56ffbf67fa47230788e5a761056aa64ceef18a7eaf11b295a6e8274e9b0c731d"
_F0_PARENT_LOCK_ONLY_PIN = "4f9db647d486497efc446470c2c0d8b3ab66296da40af3ed9887318bc933a9c4"
_O01 = "docs/plans/f0-o01-owner-successor-20261114/literal-o01-functions.sql"
_O01_PIN = "1bad0aa53ccfa39ceb6444ec87ceecdb7cc08b520d0be6dee596c12f6c72788f"
_O01_ACL = (
    "f8e93c30ad8716e1ac281d76a3e7086b0f814558:"
    "docs/plans/f0-pg-owner-contract-20261024/literal-f0-acl-DRAFT.sql"
)
_O01_ACL_PIN = "8d3be7804c22a2d7a5ab746d5e68119eacf5e398855bad5fc20d4f490d3868da"
_STAGED_PINS = (
    ("staged-o15-q77-request-codecs.sql", "73c19363ab22d8714298f2ef32031e1eee76b40c27233b67983a64fff5ae29dd"),
    ("staged-o15-buy-t1-confirmation.sql", "4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6"),
    ("staged-o15-buy-t1-dispatch.sql", "859c0d50fee4b71f9378c2a9d42c310f3fcd69ab3e528009e9d83d5ee57d4f33"),
    ("staged-o15-buy-t1-claim.sql", "311c072fbf2e1265ffa6f2b71367414b684a5365be58390eb3927eff44f3d236"),
    ("staged-o15-research-owner-coinstall.sql", "6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa"),
    ("staged-o30-committed-research-result.sql", "89875e7773953f833927211edf03fb1bc4496103c8c79230da0ecf3b87671189"),
    ("staged-o34-o25-empty-assessment-rejection.sql", "2f5ec444ce4c9a79ba829fe3123b5631283abe82492433c919f213a7e0f7a53e"),
    ("staged-o34-assessment-source.sql", "bd35df6636ee864b52c3864dd2c8716cddde2e86ca9aaee34439582322054fd7"),
    ("staged-o34-accepted-assessment.sql", "f7fb2ac184be230e5c4d677d1bcc59904e35ad6984c6d5282f4ca83274bf6bcc"),
)
_PROTECTED_ROUTINES = (
    ("confirm_settlement_job_request_v1(uuid,uuid,bigint,character)", "v", True, False),
    ("commit_settlement_continuation_v1(uuid,uuid,uuid,bigint,text,uuid,character)", "v", False, True),
    ("list_staged_research_continuations_v1(uuid,integer)", "s", True, False),
    ("assert_staged_research_continuation_v1(uuid,uuid,uuid,integer,uuid)", "v", True, False),
    ("stage_assessment_rejection_v1(uuid,uuid,bigint,character,uuid,bigint,character)", "v", True, False),
    ("stage_accepted_assessment_v1(uuid,uuid,bigint,text,uuid,bigint,text,text)", "v", True, False),
)
_NO_PARAMETERS = {"no_parameters": True}
_TARGET = text("""
    SELECT pg_catalog.current_database(),
           pg_catalog.current_setting('server_version_num'),
           pg_catalog.current_setting('session_replication_role'),
           (SELECT r.rolsuper FROM pg_catalog.pg_roles r WHERE r.rolname = session_user),
           current_user = session_user,
           NOT EXISTS (
               SELECT FROM pg_catalog.pg_database d
               WHERE d.datname NOT IN (pg_catalog.current_database(), 'postgres', 'template0', 'template1')
           ),
           NOT EXISTS (
               SELECT FROM pg_catalog.pg_roles r
               WHERE r.rolname IN ('dayu_platform_app', 'dayu_platform_audit',
                                   'dayu_platform_function_owner', 'dayu_platform_system_executor')
           )
""")
_ROUTINE = text("""
    SELECT p.prosecdef, CAST(p.provolatile AS text), pg_catalog.pg_get_userbyid(p.proowner),
           pg_catalog.has_function_privilege('dayu_platform_system_executor', p.oid, 'EXECUTE'),
           pg_catalog.has_function_privilege('dayu_platform_app', p.oid, 'EXECUTE'),
           pg_catalog.has_function_privilege('dayu_platform_audit', p.oid, 'EXECUTE'),
           EXISTS (
               SELECT FROM pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) a
               WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE'
           )
    FROM pg_catalog.pg_proc p
    WHERE p.oid = pg_catalog.to_regprocedure(:signature)
""")


class ShadowResearchInstallError(RuntimeError):
    """隔离研究安装准入或源校验失败。"""


def _verified_sql(source: bytes, expected: str, label: str) -> str:
    """核对源字节及预期摘要，返回 SQL。摘要失配时以源标识抛错。"""
    if sha256(source).hexdigest() != expected:
        raise ShadowResearchInstallError(f"SQL 摘要失配 {label}")
    return source.decode("utf-8")


def _read_sql(path: Path, expected: str) -> str:
    """读取指定固定文件并核验摘要。缺件或失配时抛安装错误。"""
    try:
        source = path.read_bytes()
    except OSError:
        raise ShadowResearchInstallError(f"无法读取固定 SQL {path.name}") from None
    return _verified_sql(source, expected, path.name)


def _caller_transaction(sql: str) -> str:
    """移除已验哈希归档的外层事务壳，返回事务体。事务边界失配时拒绝安装。"""
    lines = sql.splitlines(keepends=True)
    boundaries = [
        (index, line.strip()) for index, line in enumerate(lines)
        if line in ("BEGIN;\n", "COMMIT;\n", "COMMIT;")
    ]
    if boundaries != [(1, "BEGIN;"), (len(lines) - 1, "COMMIT;")]:
        raise ShadowResearchInstallError("归档 SQL 外层事务边界失配")
    return "".join(lines[2:-1])


def _bundle_sha256(bundle: tuple[str, ...]) -> str:
    """对有序 SQL 计算摘要，返回十六进制文本。编码失败时传播异常。"""
    return sha256(b"\0".join(sql.encode("utf-8") for sql in bundle)).hexdigest()


def _load_bundle(archive_root: Path) -> tuple[str, ...]:
    """按归档父目录读取、核验并排序安装 SQL。缺件或摘要失配时拒绝。"""
    bootstrap = _caller_transaction(_read_sql(archive_root / _BOOTSTRAP, _BOOTSTRAP_PIN))
    native = _caller_transaction(_read_sql(archive_root / _NATIVE, _NATIVE_PIN))
    v6 = tuple(_read_sql(archive_root / _V6 / name, digest) for name, digest in _V6_PINS)
    job_owner = _read_sql(_STAGED / "job-owner-access.sql", _JOB_OWNER_PIN)
    f0_before_owner_grants = (*_CREATE, *_FUNCTION_ACL, *_CORRELATION_ACL, _POLICY_DDL)
    owner_grants = _OWNER_GRANTS
    if _bundle_sha256((*f0_before_owner_grants, *owner_grants)) != _F0_PIN:
        raise ShadowResearchInstallError("F0 例程与权限摘要失配")
    parent_lock_policies = read_f0_parent_lock_only_ddl()
    if _bundle_sha256(parent_lock_policies) != _F0_PARENT_LOCK_ONLY_PIN:
        raise ShadowResearchInstallError("F0 父表行锁策略摘要失配")
    o01 = _read_sql(_ROOT / _O01, _O01_PIN)
    try:
        acl_source = run(["git", "show", _O01_ACL], cwd=_ROOT, check=True, capture_output=True, timeout=10).stdout
    except (OSError, SubprocessError):
        raise ShadowResearchInstallError("无法读取固定 O01 ACL Git 对象") from None
    acl = _verified_sql(acl_source, _O01_ACL_PIN, "O01 ACL")
    staged = tuple(_read_sql(_STAGED / name, digest) for name, digest in _STAGED_PINS)
    return (
        bootstrap, native, *v6, job_owner, *f0_before_owner_grants,
        *parent_lock_policies, *owner_grants, o01, acl, *staged,
    )


def _verify_protected_routines(conn: Connection) -> None:
    """在安装事务内读回受保护原生例程权限。目录或权限失配时抛错。"""
    for signature, volatility, system_exec, app_exec in _PROTECTED_ROUTINES:
        actual = conn.execute(_ROUTINE, {"signature": f"dayu_platform.{signature}"}).one_or_none()
        if actual != (True, volatility, "dayu_platform_function_owner", system_exec, app_exec, False, False):
            raise ShadowResearchInstallError(f"安装后的权限或例程属性失配 {signature}")


def install_shadow_research_staging(engine: Engine, database: str, archive_root: Path) -> str:
    """在已确认独占的空库安装冻结研究续接。

    参数为专用管理引擎、显式目标库名及原 SQL 归档父目录。返回有序执行 SQL 的 SHA-256。
    目标、源或目录校验失败时抛安装错误，数据库和迁移锁异常向调用方传播。
    """
    if not database or database in _SYSTEM_DATABASES or engine.url.database != database:
        raise ShadowResearchInstallError("显式目标与专用安装 DSN 不一致")
    if engine.url.drivername != _DRIVER:
        raise ShadowResearchInstallError("安装 DSN 需要使用 PostgreSQL psycopg 驱动")
    bundle = _load_bundle(archive_root)
    digest = _bundle_sha256(bundle)
    bootstrap, *dependents = bundle
    with engine.begin() as conn:
        # 忽略会话预先配置的搜索路径，保留原归档在 public 中安装扩展的行为。
        conn.exec_driver_sql("SET LOCAL search_path TO public")
        witness = acquire_migration_lock(conn)
        if conn.execute(_TARGET).one() != (database, _SERVER_VERSION, "origin", True, True, True, True):
            raise ShadowResearchInstallError("目标必须是独占 PostgreSQL 16.14 的空库并使用管理登录")
        conn.exec_driver_sql("SET LOCAL dayu.bootstrap_profile = 'root-owned-fresh-empty-v1'")
        conn.exec_driver_sql(bootstrap, execution_options=_NO_PARAMETERS)
        conn.exec_driver_sql("SET LOCAL dayu.bootstrap_profile TO DEFAULT")
        for sql in dependents:
            conn.exec_driver_sql(sql, execution_options=_NO_PARAMETERS)
        _verify_protected_routines(conn)
        read_f0_parent_lock_only_identities(conn)
        assert_migration_lock(conn, witness)
    return digest


def main() -> int:
    """从命令行读取库名和归档路径，从环境获取专用 DSN。返回退出码，屏蔽敏感数据库错误。"""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, help="显式指定新建的独占空数据库")
    parser.add_argument("--archive-root", required=True, type=Path, help="固定原生 SQL 的归档父目录")
    args = parser.parse_args()
    database: str = args.database
    archive_root: Path = args.archive_root
    try:
        if not (dsn := environ.get(_INSTALL_DSN)):
            raise ShadowResearchInstallError(f"缺少 {_INSTALL_DSN}")
        url = make_url(dsn)
        if url.drivername != _DRIVER:
            raise ShadowResearchInstallError("安装 DSN 需要使用 PostgreSQL psycopg 驱动")
        engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 10})
        try:
            digest = install_shadow_research_staging(engine, database, archive_root)
        finally:
            engine.dispose()
    except ShadowResearchInstallError as error:
        print(error, file=stderr)
        return 2
    except (SQLAlchemyError, PlatformMigrationAdmissionError):
        print("隔离研究安装事务或目标准入失败", file=stderr)
        return 2
    print(f"SHADOW_RESEARCH_STAGING_INSTALLED {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
