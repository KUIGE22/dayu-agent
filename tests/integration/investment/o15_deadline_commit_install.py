"""装配隔离到期写入器和独立数据库发布审核。"""

from hashlib import sha256
from base64 import b64encode
from json import dumps
from re import DOTALL, MULTILINE, finditer
from secrets import token_hex
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from psycopg import Error as PsycopgError

from tests.integration.investment import o15_deadline_witness_install as witness
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive

_RECEIPT_SOURCE = (
    "full88-C9-O20-SQL-complete-corrective-v2-20261025/proposed/dayu/"
    "investment/storage/sql/c9_revocation/extra145-codecs-and-pure.sql"
)
_RECEIPT_PIN = "4a74fd7359726e72a5a95c307876e0b07fe34302f5f62546491bcaf2f949a5cc"
_RECEIPTS = {
    "c9_failure_execution_bytes_v1", "c9_failure_common_receipt_bytes_v1",
    "c9_trace_execution_bytes_v1", "c9_trace_common_receipt_bytes_v1",
}
_TRACE_ROOTS = (
    "c9_q048_full_native_fields_v1", "c9_q075_full_native_fields_v1", "c9_q002_full_native_fields_v1",
    "c9_trace_native_payload_v1", "c9_trace_artifact_id_v1", "c9_trace_content_sha256_v1",
)
_SOURCES = (
    ("staged-o15-deadline-release.sql", "ef7851e477a258de77af95268731eff178ec5703a520a4f33addb2a0ae28b05f"),
    ("staged-o02-deadline-artifacts.sql", "7400f4409040637ca45c844f037248fd8f710164f10e6a420f71ef097fb9270e"),
    ("staged-o15-deadline-knowledge.sql", "063c7254f24887eaf5c7f50c8167e3913fcc932a6fd5ddc5ead7569838073809"),
    ("staged-o28-deadline-checkpoint.sql", "86ed034534cde3b117d96633962e32bf9991ef7f555247534c32807ba36c4d79"),
    ("staged-o15-deadline-commit.sql", "edbc299a9132e06a181d7649a2f7b68f92754b6f22fbb15ec758349fe7f5d094"),
)
_REVIEWER_ROLE = "dayu_o15_deadline_release_reviewer"
_FAST_CODEC = "staged-c9-base64-validator.sql"
_FAST_PIN = "06e2e891ef0b625fca36143d4c83caaaf6ef60d151b82081c8f27c4496051884"
_DEPTH_CODEC = "staged-c9-depth-validator.sql"
_DEPTH_PIN = "efcccf7c8fdfdd1f10122a81c83e12be47328965ffa95528a2d92590509fd10e"
_Q02_GUARD = witness._STAGED.parents[2] / "tests/integration/investment/fixtures/q02_q08_chain/q02.sql"
_Q02_PIN = "88542995393b01315581fa4c4456cd9576c2ac507825c46913c6635718a49734"
_Q02_COLUMN_SCOPE = "原 Q02 守卫必须覆盖所有 UPDATE 列"
_Q02_CATALOGUE = text("""
    SELECT t.oid::bigint,p.oid::bigint,pg_get_triggerdef(t.oid),p.prosrc,
           c.relrowsecurity AND c.relforcerowsecurity
           AND t.tgenabled='A' AND t.tgtype=27 AND NOT t.tgisinternal
           AND t.tgconstraint=0 AND t.tgnargs=0 AND t.tgqual IS NULL
           AND p.proowner='dayu_platform_function_owner'::regrole AND p.prosecdef AND NOT p.proleakproof
           AND p.prorettype='trigger'::regtype AND p.provolatile='v' AND NOT p.proisstrict AND p.proparallel='u'
           AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
           AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
           AND (SELECT count(*)=1 AND bool_and(a.grantee=p.proowner AND a.grantor=p.proowner
                       AND NOT a.is_grantable AND a.privilege_type='EXECUTE')
                FROM aclexplode(p.proacl) AS a),
           t.tgattr=''::pg_catalog.int2vector
    FROM pg_class AS c JOIN pg_trigger AS t ON t.tgrelid=c.oid
    JOIN pg_proc AS p ON p.oid=t.tgfoid
    WHERE c.oid='dayu_platform.quant_artifacts'::regclass AND t.tgname='tr_q002_storage_v1'
      AND p.oid='dayu_platform.guard_q002_storage_v1()'::regprocedure
""")
_KNOWLEDGE_ROOT = "full88-knowledge-real-SQL-concentrated-fix-20261024/"
_KNOWLEDGE_GUARD_PIN = "c3e91b9a58f0d696b180adcbe2cd69ca3f503e209db2ff26564c489f222a83b6"
_KNOWLEDGE_TRIGGER_PIN = "ecc74874428b0a49ebcc84532579d6ef6f210157175be08ae17396735a622f10"
_KNOWLEDGE_ACL_PIN = "1ffe205cca1b03bf16a7fabd0d73fc35a85db5905c16992e761768df3420b91a"
_BASE64 = text("SELECT dayu_platform.c9_validate_bytea_json_v1(CAST(:value AS json))")
_BASE64_INPUTS = (
    "null", '""', '"Zg=="', '"Zm8="', '"Zm9v"', '"+/8="', '"+\\/8="',
    '"Zg"', '"Zm8"', '"Zg== "', '"Z g=="', '"Zg==\\n"', '"Zg==\\r"', '"Z\\tg=="',
    '"-_8="', '"Z@=="', '"Zg==="', "1", "{}", "true", None,
)
_APPROVE = text("""
    INSERT INTO dayu_shadow_execution.settlement_deadline_releases_v1
        (tenant_id,deployment_id,system_login,catalogue_sha256)
    VALUES (:tenant,:deployment,:login,:digest)
""")


def _install_receipts(conn: Connection) -> None:
    """安装四个冻结 C-profile 纯收据函数，按实际目录回验正文和权限。"""
    raw = archive._archived_sql(_RECEIPT_SOURCE, _RECEIPT_PIN).decode()
    pattern = (r"^CREATE FUNCTION dayu_platform\.([a-z0-9_]+)\(([^\n]*)\)\n"
               r".*?^AS \$c9pure\$(.*?)\$c9pure\$;")
    seen: set[str] = set()
    for match in finditer(pattern, raw, MULTILINE | DOTALL):
        name, args, body = match.groups()
        if name not in _RECEIPTS:
            continue
        seen.add(name)
        signature = f"dayu_platform.{name}(" + ",".join(a.split(maxsplit=1)[1] for a in args.split(",")) + ")"
        conn.exec_driver_sql(match[0], execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"ALTER FUNCTION {signature} OWNER TO {witness._OWNER}")
        conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        actual = conn.execute(witness._IDENTITY, {"signature": signature}).one()
        assert tuple(actual) == (sha256(body.encode()).hexdigest(), witness._OWNER, "i", False, False, "u",
                                 witness._ROUTINE_CONFIG, [])
    assert seen == _RECEIPTS


def _base64_observation(conn: Connection, value: str | None) -> tuple[str, str]:
    """记录一次编解码结果或原生 SQLSTATE，错误用保存点隔离。"""
    try:
        with conn.begin_nested():
            result = conn.execute(_BASE64, {"value": value}).scalar_one()
            assert isinstance(result, str)
            return "accepted", result
    except DBAPIError as exc:
        assert isinstance(exc.orig, PsycopgError) and exc.orig.sqlstate == "22003"
        return "rejected", exc.orig.diag.message_primary or ""


def _install_fast_base64(conn: Connection) -> None:
    """保留原生规范输出及拒绝语义，加速嵌套见证的 Base64 验证。"""
    expected = tuple(_base64_observation(conn, value) for value in _BASE64_INPUTS)
    conn.exec_driver_sql(codec._pinned(witness._STAGED / _FAST_CODEC, _FAST_PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    assert tuple(_base64_observation(conn, value) for value in _BASE64_INPUTS) == expected
    canonical = dumps(b64encode(bytes(range(256)) * 512).decode())
    assert _base64_observation(conn, canonical) == ("accepted", canonical)


def assert_original_q02_storage_guard(conn: Connection, q02_sql: str) -> tuple[int, int, str]:
    """参数为隔离事务及已核验 Q02 SQL。返回原触发器、函数 OID 和定义，目录或正文漂移时抛异常。"""
    _, original_body, _ = q02_sql.split("$q002$")
    trigger_oid, routine_oid, definition, installed_body, guarded, covers_every_column = conn.execute(_Q02_CATALOGUE).one()
    assert isinstance(trigger_oid, int) and isinstance(routine_oid, int) and isinstance(definition, str)
    assert installed_body == original_body and guarded is True
    assert covers_every_column is True, _Q02_COLUMN_SCOPE
    return trigger_oid, routine_oid, definition


def _install_original_storage_guards(conn: Connection, *, q02_installed: bool) -> None:
    """参数为同库隔离事务及已装标记。核对原 Q02，再装 Q75/Q78，来源漂移或数据库冲突时抛异常。"""
    q02_sql = codec._pinned(_Q02_GUARD, _Q02_PIN).decode()
    if not q02_installed:
        conn.exec_driver_sql(q02_sql, execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER tr_q002_storage_v1")
    assert_original_q02_storage_guard(conn, q02_sql)
    guard = archive._archived_sql(
        _KNOWLEDGE_ROOT + "guard_settlement_knowledge_exact_one_v1.sql", _KNOWLEDGE_GUARD_PIN,
    ).decode()
    conn.exec_driver_sql(guard, execution_options=archive._NO_PARAMETERS)
    signature = "dayu_platform.guard_settlement_knowledge_exact_one_v1()"
    conn.exec_driver_sql(f"ALTER FUNCTION {signature} OWNER TO {witness._OWNER}")
    conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    acl = archive._archived_sql(_KNOWLEDGE_ROOT + "knowledge-required-column-privileges.sql",
                                _KNOWLEDGE_ACL_PIN).decode().splitlines()
    for table, column in (("settlement_knowledge_commits", "knowledge_commit_ordinal"),
                          ("shadow_settlement_obligation_events", "event_ordinal")):
        grant = f"GRANT UPDATE ({column}) ON TABLE dayu_platform.{table} TO {witness._OWNER};"
        assert acl.count(grant) == 1
        conn.exec_driver_sql(grant)
        conn.exec_driver_sql(f"""
            CREATE POLICY staged_deadline_knowledge_lock_only_v1 ON dayu_platform.{table} AS RESTRICTIVE
            FOR UPDATE TO {witness._OWNER}
            USING (tenant_id::text=current_setting('app.tenant_id',true)) WITH CHECK (false)
        """)
    ddl = archive._archived_sql(_KNOWLEDGE_ROOT + "knowledge-triggers.sql", _KNOWLEDGE_TRIGGER_PIN).decode()
    first_family = ddl.split("CREATE CONSTRAINT TRIGGER ct_incident_knowledge_exact_one", 1)[0]
    assert first_family.count("CREATE CONSTRAINT TRIGGER") == 2
    conn.exec_driver_sql(first_family, execution_options=archive._NO_PARAMETERS)


def install_staged_settlement_deadline_commit_fixture(conn: Connection, *, q02_installed: bool = False) -> None:
    """参数为隔离事务和同源 Q02 是否已安装。补齐独立审核与失败事务，无返回值；来源漂移时拒绝。"""
    witness.install_settlement_deadline_witness_fixture(conn)
    witness._install_codecs(conn, (*witness._ROOTS, *_TRACE_ROOTS))
    _install_fast_base64(conn)
    conn.exec_driver_sql(codec._pinned(witness._STAGED / _DEPTH_CODEC, _DEPTH_PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    _install_receipts(conn)
    _install_original_storage_guards(conn, q02_installed=q02_installed)
    for name, digest in _SOURCES:
        conn.exec_driver_sql(codec._pinned(witness._STAGED / name, digest).decode(),
                             execution_options=archive._NO_PARAMETERS)


def approve_staged_settlement_deadline_fixture(admin: Engine, tenant: UUID, system_login: str) -> None:
    """用独立合成登录审核当前部署摘要，绑定指定租户与实际 SYSTEM 登录。"""
    reviewer_login = "dayu_deadline_review_" + token_hex(8)
    password = token_hex(24)
    with admin.begin() as conn:
        digest = conn.exec_driver_sql("SELECT dayu_shadow_execution._settlement_deadline_catalogue_sha_v1()").scalar_one()
        conn.exec_driver_sql(f'CREATE ROLE "{reviewer_login}" LOGIN INHERIT NOBYPASSRLS PASSWORD \'{password}\'')
        conn.exec_driver_sql(f'GRANT {_REVIEWER_ROLE} TO "{reviewer_login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    reviewer = create_engine(admin.url.set(username=reviewer_login, password=password), hide_parameters=True)
    try:
        with reviewer.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})
            assert conn.execute(_APPROVE, {
                "tenant": tenant, "deployment": uuid4(), "login": system_login, "digest": digest,
            }).rowcount == 1
    finally:
        reviewer.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{reviewer_login}"')
