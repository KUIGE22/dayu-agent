"""持原迁移锁安装与校验固定摘要的 O20 profile，供 init 与隔离工具共享。"""

from hashlib import sha256
from pathlib import Path
import re

from sqlalchemy import Connection, text

from dayu.investment.storage._o20_recovery_reader import O20RecoveryProfileV1
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness, acquire_migration_lock, assert_migration_lock,
)

_ASSETS = Path(__file__).with_name("o20_profile_assets") / "b1"
_PREAL_ASSETS = Path(__file__).with_name("o20_profile_assets") / "preal"
_FUNCTION_BODY = re.compile(
    r"CREATE(?:\s+OR\s+REPLACE)?\s+FUNCTION\s+([a-z_][a-z_0-9]*)\.([a-z_][a-z_0-9]*)"
    r".*?\bAS\s+(\$[a-z_0-9]*\$)(.*?)\3\s*;",
    re.DOTALL | re.IGNORECASE,
)
_ROUTINE_BODY = text("""
    SELECT p.prosrc FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname=:schema AND p.proname=:routine
""")
_PINS = (
    ("staged-o20-recovery-event-evidence.sql", "0135f00876cdbee7c11474c27605faa038543885ea667b77a1e3a476c841116c"),
    ("staged-o20-consumed-send-intent-binding.sql", "399a3e4d48eec5821f7ef50fdb57509384467bf16150b0c4c1d8725ef3fa7514"),
    ("staged-o20-q32-binding-reader.sql", "e020a1f969277c88e3a6acd28f2e16fd396c9b0d7b3cf43bfc89efae68e57eb9"),
    ("staged-o20-consume-locks.sql", "141d499f981fa8c5f81742519a985c0da2b3b22f354075e1eb9a929cd46ca0d2"),
    ("staged-o20-consume-dispatch-codec.sql", "1b4ad0ac1e45c6884ab1e1323c9edbdedbd687b34b9860f882559ac0f1917420"),
    ("staged-o20-consume-send-authority.sql", "eee3ce0fd17a9e64233212c8a5ed9150373bf9d78b4687d8c6bb026f7ae6466d"),
    ("staged-o20-host-projection-consume-guard.sql", "a559b808c3f1b4a1a42a5e59d52457a53dd28bc14089aca84d8034911c19814a"),
    ("staged-o30-consumed-research-result.sql", "d1ff075aa96b5cea57059d593a88c10bbda20c0993544ad823a0e60aefa905a3"),
)
_PREAL_PINS = (
    ("preal-o20-recovery-registration.sql", "d2b194983b0c804179278297715b88842ab57642c4c0d108b1d1f539ab523c65"),
    ("preal-o20-recovery-event-evidence.sql", "4072213e6ead5305b65ee7443e62553c044a1d4ade335aa2eb370673a062664a"),
    ("preal-o20-consumed-send-intent-binding.sql", "a8b0e43211aa1ed7966f3875271aba9889e6c227ecb30efcc3e3ed63e7f27c17"),
    ("preal-o20-q32-binding-reader.sql", "b94579a75f8847de5f57b358752af40799c8c2c7e404907626c579c235fe044b"),
    ("preal-o20-consume-locks.sql", "e7db0a4109b9c0c4b8203690df8c086392aa621043978986b724ca0699579bfa"),
    ("preal-o20-consume-dispatch-codec.sql", "efda27bb2298b0d91a0da444fba8e2a3641ff894497f1c44e4437857bb9e8719"),
    ("preal-o20-consume-send-authority.sql", "42e895de8866c99f84666c699d0503c4ae39cd4edd607f248441cf3d50d34d5f"),
    ("preal-o20-host-projection-consume-guard.sql", "4c316eb055db27b510d49f3b5642dd61de29d38de1dafc799e0812baeeeb0204"),
    ("preal-o30-consumed-research-result.sql", "01c5941651a34a0e7f805a5d3823c1b216d67a94282a4b599337a6bef3be5ed1"),
)
# 固定安装 SQL 中租户谓词在 PostgreSQL 16.14 目录中的标准展开。
_TENANT_POLICY_EXPRESSION = "(tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)"
_VERIFY_OWNER = text("""
    SELECT pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef,
           ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(p.proacl) a
                 WHERE a.privilege_type='EXECUTE' ORDER BY a.grantee),
           p.proowner
    FROM pg_catalog.pg_proc p
    WHERE p.oid=pg_catalog.to_regprocedure(:signature)
""")

_VERIFY_READERS = text("""
    SELECT count(*) = cardinality(CAST(:signatures AS text[])) AND bool_and(
        p.proowner = 'dayu_platform_function_owner'::regrole
        AND p.prosecdef
        AND NOT EXISTS (
            SELECT 1 FROM pg_catalog.aclexplode(p.proacl) a
            WHERE a.privilege_type='EXECUTE' AND a.grantee<>p.proowner AND a.is_grantable
        )
        AND (
            SELECT array_agg(a.grantee ORDER BY a.grantee)
            FROM pg_catalog.aclexplode(p.proacl) a
            WHERE a.privilege_type='EXECUTE'
        ) = ARRAY(
            SELECT oid FROM pg_catalog.pg_roles
            WHERE rolname IN ('dayu_platform_function_owner',:reader_role) ORDER BY oid
        )
    )
    FROM pg_catalog.pg_proc p
    WHERE p.oid IN (SELECT pg_catalog.to_regprocedure(s) FROM unnest(CAST(:signatures AS text[])) s)
""")
_VERIFY_BINDING = text("""
    SELECT c.relrowsecurity AND c.relforcerowsecurity
    FROM pg_catalog.pg_class c
    WHERE c.oid=to_regclass('dayu_platform.staged_o20_consumed_send_intent_bindings_v1')
""")
_VERIFY_Q32_READER = text("""
    SELECT p.proowner = 'dayu_platform_function_owner'::regrole
       AND n.nspowner = 'dayu_platform_function_owner'::regrole
       AND p.prosecdef AND p.provolatile = 's' AND p.proparallel = 'u'
       AND p.proconfig @> ARRAY['search_path=pg_catalog','row_security=on']::text[]
       AND pg_catalog.cardinality(p.proconfig) = 2
       AND ARRAY(
           SELECT COALESCE(r.rolname::text, 'PUBLIC')
           FROM pg_catalog.aclexplode(p.proacl) a
           LEFT JOIN pg_catalog.pg_roles r ON r.oid = a.grantee
           WHERE a.privilege_type = 'EXECUTE' ORDER BY 1
       ) = ARRAY['dayu_platform_app','dayu_platform_function_owner']::text[]
       AND NOT EXISTS (
           SELECT FROM pg_catalog.aclexplode(p.proacl) a
           WHERE a.privilege_type = 'EXECUTE' AND a.is_grantable
       )
       AND pg_catalog.has_schema_privilege('dayu_platform_app', n.oid, 'USAGE')
       AND NOT pg_catalog.has_schema_privilege('dayu_platform_app', n.oid, 'CREATE')
       AND ARRAY(
           SELECT COALESCE(r.rolname::text, 'PUBLIC')
           FROM pg_catalog.aclexplode(n.nspacl) a
           LEFT JOIN pg_catalog.pg_roles r ON r.oid = a.grantee
           WHERE a.privilege_type = 'USAGE' ORDER BY 1
       ) = ARRAY(SELECT name FROM unnest(ARRAY[
           'dayu_platform_app','dayu_platform_function_owner',CAST(:relay_role AS text)
       ]) name ORDER BY name)
       AND NOT EXISTS (
           SELECT FROM pg_catalog.aclexplode(n.nspacl) a
           WHERE a.is_grantable
       )
       AND NOT pg_catalog.has_table_privilege(
           'dayu_platform_app', 'dayu_platform.staged_o20_consumed_send_intent_bindings_v1', 'SELECT'
       )
       AND NOT pg_catalog.has_any_column_privilege(
           'dayu_platform_app', 'dayu_platform.staged_o20_consumed_send_intent_bindings_v1', 'SELECT'
       )
       AND NOT EXISTS (
           SELECT FROM pg_catalog.pg_policies policy
           WHERE policy.schemaname = 'dayu_platform'
             AND policy.tablename = 'staged_o20_consumed_send_intent_bindings_v1'
             AND 'dayu_platform_app' = ANY(policy.roles)
       )
    FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
    WHERE p.oid = pg_catalog.to_regprocedure(
        'dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)'
    )
""")
_HOST_PROJECTION_WRITER = (
    "dayu_o20_api.record_host_send_projection_v1("
    "uuid,uuid,uuid,bigint,text,text,bigint,text,text,text,bigint,text,bigint,bigint,text,bytea,text)"
)
_VERIFY_HOST_PROJECTION = text("""
    SELECT c.relowner = 'dayu_platform_function_owner'::regrole
       AND c.relrowsecurity AND c.relforcerowsecurity
       AND ARRAY(
           SELECT a.privilege_type FROM pg_catalog.aclexplode(c.relacl) a ORDER BY 1
       ) = ARRAY['INSERT','SELECT']::text[]
       AND NOT EXISTS (
           SELECT FROM pg_catalog.aclexplode(c.relacl) a
           WHERE a.grantee <> c.relowner OR a.is_grantable
       )
       AND NOT EXISTS (
           SELECT FROM pg_catalog.pg_attribute a
           WHERE a.attrelid = c.oid AND a.attacl IS NOT NULL
       )
       AND (SELECT count(*) FROM pg_catalog.pg_policy policy WHERE policy.polrelid = c.oid) = 2
       AND (SELECT count(*) FROM pg_catalog.pg_policy policy
            WHERE policy.polrelid = c.oid AND policy.polpermissive
              AND policy.polroles = ARRAY[c.relowner]
              AND ((policy.polname = 'tenant_read' AND policy.polcmd = 'r'
                    AND pg_catalog.pg_get_expr(policy.polqual, policy.polrelid) = :tenant_policy
                    AND policy.polwithcheck IS NULL)
                OR (policy.polname = 'tenant_insert' AND policy.polcmd = 'a'
                    AND policy.polqual IS NULL
                    AND pg_catalog.pg_get_expr(policy.polwithcheck, policy.polrelid) = :tenant_policy))) = 2
       AND (SELECT count(*) FROM pg_catalog.pg_trigger t
            WHERE t.tgrelid = c.oid AND NOT t.tgisinternal) = 2
       AND (SELECT count(*) FROM pg_catalog.pg_trigger t
            WHERE t.tgrelid = c.oid AND NOT t.tgisinternal AND t.tgenabled = 'A'
              AND t.tgfoid = pg_catalog.to_regprocedure(:reject_signature)
              AND t.tgnargs = 0 AND t.tgqual IS NULL
              AND ((t.tgname = 'deny_change' AND t.tgtype = 27)
                OR (t.tgname = 'deny_truncate' AND t.tgtype = 34))) = 2
    FROM pg_catalog.pg_class c
    WHERE c.oid = pg_catalog.to_regclass('dayu_platform.o20_host_send_projections_v1')
""")
_VERIFY_HOST_RELAY = text("""
    SELECT p.proowner = 'dayu_platform_function_owner'::regrole
       AND p.prosecdef AND p.provolatile = 'v' AND p.proparallel = 'u'
       AND NOT p.proisstrict
       AND p.proconfig @> ARRAY['search_path=pg_catalog','row_security=on']::text[]
       AND pg_catalog.cardinality(p.proconfig) = 2
       AND ARRAY(
           SELECT COALESCE(r.rolname::text, 'PUBLIC') FROM pg_catalog.aclexplode(p.proacl) a
           LEFT JOIN pg_catalog.pg_roles r ON r.oid = a.grantee
           WHERE a.privilege_type = 'EXECUTE' ORDER BY 1
       ) = ARRAY(SELECT name FROM unnest(ARRAY[
           'dayu_platform_function_owner',CAST(:relay_role AS text)
       ]) name ORDER BY name)
       AND NOT EXISTS (SELECT FROM pg_catalog.aclexplode(p.proacl) a WHERE a.is_grantable)
    FROM pg_catalog.pg_proc p WHERE p.oid = pg_catalog.to_regprocedure(:signature)
""")
_VERIFY_HOST_CONSUMERS = text("""
    SELECT count(*) = 2 AND bool_and(
        p.proowner = 'dayu_platform_function_owner'::regrole
        AND NOT p.prosecdef AND p.provolatile = 'v' AND p.proparallel = 'u'
        AND NOT p.proisstrict
        AND p.proconfig @> ARRAY['search_path=pg_catalog','row_security=on']::text[]
        AND pg_catalog.cardinality(p.proconfig) = 2
        AND NOT EXISTS (
            SELECT FROM pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) a
            WHERE a.grantee <> p.proowner OR a.is_grantable
        )
    ) FROM pg_catalog.pg_proc p
    WHERE p.oid IN (pg_catalog.to_regprocedure(:guard), pg_catalog.to_regprocedure(:core))
""")
class ShadowO20RecoveryInstallError(RuntimeError):
    """O20 或 Q32 安装资产、目标数据库或目录授权失配。"""


def install_shadow_o20_recovery_staging(conn: Connection) -> tuple[tuple[str, str], ...]:
    """在调用方的隔离 PostgreSQL 事务内安装 B1 后继。

    B1 登记、原发行和原 Q31 须先安装。返回按执行顺序排列的摘要。
    资产、权限或数据库失配时抛异常，安装失败回滚本次写入。
    """
    return _install(conn, _ASSETS, _PINS, O20RecoveryProfileV1.B1)


def install_preal_o20_recovery_draft(
    conn: Connection, *, expected_database: str, expected_system_identifier: int, expected_database_oid: int,
) -> tuple[tuple[str, str], ...]:
    """在显式指定的隔离数据库中安装九份 P-REAL 草案。

    参数为调用方持有的 PostgreSQL 根事务与预期库名、集群系统标识和数据库 OID。原发行与原 Q31
    须已安装。返回有序摘要，草案资产、目标身份或授权失配时抛异常。
    """
    return _install(conn, _PREAL_ASSETS, _PREAL_PINS, O20RecoveryProfileV1.PREAL,
                    expected_database=expected_database,
                    expected_identity=(expected_system_identifier, expected_database_oid))


def read_pinned_sql_scripts(assets: Path, pins: tuple[tuple[str, str], ...]) -> list[str]:
    """读取固定 SQL 原字节，任一摘要不符时拒绝整个资产集合。

    Args:
        assets: 已声明的 SQL 资产目录。
        pins: 执行顺序固定的文件名与 SHA-256。
    Returns:
        按原顺序解码的 SQL，不改变任何字节。
    Raises:
        ShadowO20RecoveryInstallError: 任一实际摘要失配。
        OSError: 固定资产无法读取。
        UnicodeError: 原字节不是 UTF-8。
    """
    scripts: list[str] = []
    for name, digest in pins:
        raw = (assets / name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ShadowO20RecoveryInstallError(f"O20 recovery SQL digest mismatch for {name}")
        scripts.append(raw.decode("utf-8"))
    return scripts


def require_matching_preal_database(
    conn: Connection, expected_database: str | None, expected_identity: tuple[int, int] | None,
) -> None:
    """核对固定 PostgreSQL 版本、数据库名称、集群标识和 OID。

    Args:
        conn: 当前同根安装连接。
        expected_database: 已签发的预期库名，不能以发现值代替。
        expected_identity: 已签发的集群系统标识与数据库 OID。
    Returns:
        无。
    Raises:
        ShadowO20RecoveryInstallError: 任一实例身份或版本失配。
        DBAPIError: 实例控制信息不可读取。
    """
    database, version = conn.exec_driver_sql("""
        SELECT pg_catalog.current_database(), pg_catalog.current_setting('server_version_num')
    """).one()
    if not expected_database or database != expected_database:
        raise ShadowO20RecoveryInstallError("P-REAL draft target database mismatch")
    if version != "160014":
        raise ShadowO20RecoveryInstallError("P-REAL draft requires PostgreSQL 16.14")
    identity = conn.exec_driver_sql("""
        SELECT control.system_identifier, db.oid::bigint
        FROM pg_catalog.pg_control_system() AS control
        JOIN pg_catalog.pg_database AS db ON db.datname = pg_catalog.current_database()
    """).one_or_none()
    if identity is None or tuple(identity) != expected_identity:
        raise ShadowO20RecoveryInstallError("P-REAL draft target instance identity mismatch")


def _install(
    conn: Connection, assets: Path, pins: tuple[tuple[str, str], ...],
    profile: O20RecoveryProfileV1, *, expected_database: str | None = None,
    expected_identity: tuple[int, int] | None = None,
    lock_witness: MigrationLockWitness | None = None,
) -> tuple[tuple[str, str], ...]:
    """校验指定配置的全部 SQL，再持原迁移锁安装及读回。

    参数：conn 为调用方的 PostgreSQL 事务连接，assets/pins 为资产目录与有序摘要，profile 为安装配置；
    expected_database/expected_identity 为 P-REAL 的预期库名与集群、数据库标识。
    返回：已执行的有序资产名称与摘要。
    异常：ShadowO20RecoveryInstallError 表示资产、身份或权限失配；数据库异常原样传播。
    安装或读回失败时保存点回滚本次安装，调用方仍负责根事务提交或回滚。
    """
    if conn.dialect.name != "postgresql" or not conn.in_transaction():
        raise ShadowO20RecoveryInstallError("O20 recovery installation requires a PostgreSQL transaction")

    scripts = read_pinned_sql_scripts(assets, pins)
    if profile is O20RecoveryProfileV1.PREAL:
        require_matching_preal_database(conn, expected_database, expected_identity)

    witness = acquire_migration_lock(conn) if lock_witness is None else lock_witness
    with conn.begin_nested():
        assert_migration_lock(conn, witness, allow_savepoint=True)
        for sql in scripts:
            conn.exec_driver_sql(sql, execution_options={"no_parameters": True})
        require_o20_profile_schema(conn, profile)
        assert_migration_lock(conn, witness, allow_savepoint=True)
    return pins




def require_o20_profile_schema(conn: Connection, profile: O20RecoveryProfileV1) -> None:
    """核对已安装 profile 的实际所有权、精确 ACL、行策略及不可变触发器。

    Args:
        conn: 调用方持有的 PostgreSQL 事务连接。
        profile: 精确的 B1 或 P-REAL profile。
    Returns:
        无。
    Raises:
        ShadowO20RecoveryInstallError: 任一边界不存在或权限/配置失配。
        DBAPIError: 目录查询失败。
    """
    schema = profile.value
    signatures = [
        f"{schema}.snapshot_recovery_events_v1(uuid,uuid,uuid,bigint,bytea,bigint)",
        f"{schema}.snapshot_recovery_binding_v1(uuid,uuid,uuid,bigint,bytea,bigint)",
    ]
    if profile is O20RecoveryProfileV1.PREAL:
        signatures.extend((
            f"{schema}.lock_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea)",
            f"{schema}.snapshot_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea)",
        ))
    reader_role = "o20_job_recovery" if profile is O20RecoveryProfileV1.PREAL else "staged_o20_job_recovery"
    relay_role = "o20_host_relay" if profile is O20RecoveryProfileV1.PREAL else "staged_o20_host_relay"
    writer_signature = (
        f"{schema}.consume_issued_send_authority_v1(uuid,uuid,bigint,text,"
        "dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint)"
    )
    owner = conn.execute(_VERIFY_OWNER, {"signature": writer_signature}).one_or_none()
    if owner is None or tuple(owner[:3]) != ("dayu_platform_function_owner", False, [owner[3]]):
        raise ShadowO20RecoveryInstallError("O20 consumption writer authority mismatch")
    if conn.execute(_VERIFY_READERS, {"reader_role": reader_role, "signatures": signatures}).scalar_one() is not True:
        raise ShadowO20RecoveryInstallError("O20 recovery reader authority mismatch")
    if conn.execute(_VERIFY_BINDING).scalar_one_or_none() is not True:
        raise ShadowO20RecoveryInstallError("O20 consumed binding row security mismatch")
    if conn.execute(_VERIFY_Q32_READER, {"relay_role": relay_role}).scalar_one_or_none() is not True:
        raise ShadowO20RecoveryInstallError("O20 Q32 binding reader authority mismatch")
    if conn.execute(_VERIFY_HOST_PROJECTION, {
        "reject_signature": f"{schema}.reject_change_v1()",
        "tenant_policy": _TENANT_POLICY_EXPRESSION,
    }).scalar_one_or_none() is not True:
        raise ShadowO20RecoveryInstallError("O20 Host projection storage authority mismatch")
    if conn.execute(_VERIFY_HOST_RELAY, {
        "relay_role": relay_role, "signature": _HOST_PROJECTION_WRITER,
    }).scalar_one_or_none() is not True:
        raise ShadowO20RecoveryInstallError("O20 Host relay authority mismatch")
    if conn.execute(_VERIFY_HOST_CONSUMERS, {
        "guard": writer_signature,
        "core": writer_signature.replace(
            ".consume_issued_send_authority_v1(", "._consume_issued_send_authority_core_v1(",
        ),
    }).scalar_one() is not True:
        raise ShadowO20RecoveryInstallError("O20 Host consumption guard authority mismatch")


def _require_routine_bodies(conn: Connection, scripts: list[str]) -> None:
    """把固定资产的原函数体与真实目录逐个比对，包含改名后的私有 core。

    Args:
        conn: 当前同根目录读取连接。
        scripts: 已通过原字节 pin 的 P-REAL SQL。
    Returns:
        无。
    Raises:
        ShadowO20RecoveryInstallError: 同名重载、缺函数或实际函数体漂移。
    """
    expected: dict[tuple[str, str], str] = {}
    for (asset, _), script in zip(_PREAL_PINS, scripts, strict=True):
        for matched in _FUNCTION_BODY.finditer(script):
            schema, routine, _, body = matched.groups()
            if asset == "preal-o20-consume-send-authority.sql" and routine == "consume_issued_send_authority_v1":
                routine = "_consume_issued_send_authority_core_v1"
            expected[schema, routine] = body
    if not expected:
        raise ShadowO20RecoveryInstallError("O20 profile routine source missing")
    for (schema, routine), body in expected.items():
        actual = conn.execute(_ROUTINE_BODY, {"schema": schema, "routine": routine}).scalars().all()
        if actual != [body]:
            raise ShadowO20RecoveryInstallError("O20 profile routine source mismatch")


def ensure_preal_o20_profile_schema(
    conn: Connection, *, expected_database: str, expected_system_identifier: int, expected_database_oid: int,
) -> tuple[tuple[str, str], ...]:
    """在根事务幂等安装，已有安装只读核验真实函数体和 ACL，不盲目跳过。

    Args:
        conn: init 持有的 PostgreSQL 根事务。
        expected_database: 已签发库名。
        expected_system_identifier: 已签发集群标识。
        expected_database_oid: 已签发数据库 OID。
    Returns:
        已确认的有序固定摘要。
    Raises:
        ShadowO20RecoveryInstallError: 事务、资产、实例、函数体或 ACL 不符。
        DBAPIError: 缺原前驱或安装失败，由根事务回滚。
    """
    if conn.dialect.name != "postgresql" or not conn.in_transaction() or conn.in_nested_transaction():
        raise ShadowO20RecoveryInstallError("O20 profile requires a PostgreSQL root transaction")
    scripts = read_pinned_sql_scripts(_PREAL_ASSETS, _PREAL_PINS)
    require_matching_preal_database(conn, expected_database, (expected_system_identifier, expected_database_oid))
    witness = acquire_migration_lock(conn)
    installed = conn.exec_driver_sql(
        "SELECT pg_catalog.to_regclass('dayu_platform.o20_host_send_projections_v1') IS NOT NULL"
    ).scalar_one()
    if not installed:
        _install(
            conn, _PREAL_ASSETS, _PREAL_PINS, O20RecoveryProfileV1.PREAL,
            expected_database=expected_database, expected_identity=(expected_system_identifier, expected_database_oid),
            lock_witness=witness,
        )
    require_o20_profile_schema(conn, O20RecoveryProfileV1.PREAL)
    _require_routine_bodies(conn, scripts)
    assert_migration_lock(conn, witness)
    return _PREAL_PINS
