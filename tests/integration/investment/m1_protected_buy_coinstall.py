"""把冻结 M1 原始来源和签发候选装入原受保护 BUY 目录的隔离试验。"""

from hashlib import sha256
from pathlib import Path

from sqlalchemy.engine import Connection

_M1_SQL = (
    Path(__file__).resolve().parents[4] / "M1-O07-Sealed-Readback-worktree-20261114"
    / "dayu/investment/storage/sql"
)

# M1 539d23859a21ce81830e10dec0e37e8c5ce8dd43 的原文件，以及此共装投影的实际字节。
_PINS = {
    "reader_v1": (
        "bcd562832cce869641092ae5b85573cdeffa502d25c9a7b13f029ae89e168af0",
        "3c609e3bfc9ed77750f3afc8fc71c3c772a3f338934663097b5357bac6ba1911",
    ),
    "materialization_v1": (
        "a1a24ca12ac0c62ba03d88a3eb8f382eb62bb8838f0e68473eba2ac449aa2c67",
        "a1a24ca12ac0c62ba03d88a3eb8f382eb62bb8838f0e68473eba2ac449aa2c67",
    ),
    "materializations_relation_v1": (
        "0888d76d689efc41eaa8dc416c16b816d9ae19ac1bab2b0ef72846a6b08eb186",
        "0888d76d689efc41eaa8dc416c16b816d9ae19ac1bab2b0ef72846a6b08eb186",
    ),
    "read_actual_v1": (
        "3a02f9e6b22a95c460297a4cfca2894456008f23a7f078b2f371493c4350ae22",
        "d4e150b31e937db9e15bc99a5e6318813f0ec7306bf10fe8f470bd03010caec9",
    ),
    "q02_lifecycle_candidate_v1": (
        "96ebbbc5abe3a1259309bc6ed2ff90c76d66e06da6469bc8df71fc97165802f7",
        "17410fa1d33ac5002e2bfd2b19daa6d7cc06d3f60196bf90f6cb9efd8809d197",
    ),
    "o07_lifecycle_candidate_v1": (
        "96ad5ea8d3cd3f340a88336e096e632d592c26f62848dfbd752df15c7047f940",
        "e12c4c06c127f0333d3e09f235823d0ae690086d187eade6896e2e73422f7241",
    ),
    "s3_lifecycle_candidate_v1": (
        "0c46020733a069de11c8a846b504ca4ed540fa93e6f5797e7e3d1c7028846348",
        "c18ce0ac5ff043e5d840519fe62db0f5701ba77764b0e05aa3772947d6efc96b",
    ),
}
_OLD_ENCODER = "dayu_platform.encode_pg_retained_json_value_v1("
_BRIDGE_ENCODER = "dayu_m1_buy_coinstall._encode_retained_v1("
_ENCODER_GRANT = (
    "GRANT EXECUTE ON FUNCTION dayu_platform.encode_pg_retained_json_value_v1(json, integer)\n"
    "    TO dayu_source_capture_owner;\n"
)
_ALIASES = {
    "q02_lifecycle_candidate_v1": "g.tgtype = 27",
    "o07_lifecycle_candidate_v1": "g.tgtype = e.event_mask",
}
_BRIDGE_DDL = """
CREATE ROLE dayu_capture_evidence_owner NOLOGIN NOINHERIT NOSUPERUSER
    NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_capture_evidence_owner;
CREATE SCHEMA dayu_m1_buy_coinstall;
REVOKE ALL ON SCHEMA dayu_m1_buy_coinstall FROM PUBLIC, dayu_platform_app, dayu_platform_audit;
GRANT USAGE ON SCHEMA dayu_m1_buy_coinstall
    TO dayu_platform_function_owner, dayu_source_capture_owner, dayu_capture_evidence_owner;
CREATE FUNCTION dayu_m1_buy_coinstall._encode_retained_v1(value pg_catalog.json)
RETURNS pg_catalog.bytea
LANGUAGE sql IMMUTABLE SECURITY DEFINER
SET search_path = pg_catalog
SET row_security = on
AS $bridge$
    SELECT dayu_platform.encode_pg_retained_json_value_v1(value, 1);
$bridge$;
ALTER FUNCTION dayu_m1_buy_coinstall._encode_retained_v1(pg_catalog.json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_m1_buy_coinstall._encode_retained_v1(pg_catalog.json)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit;
GRANT EXECUTE ON FUNCTION dayu_m1_buy_coinstall._encode_retained_v1(pg_catalog.json)
    TO dayu_source_capture_owner, dayu_capture_evidence_owner;
"""
_PLATFORM_ROUTINES = """
SELECT pg_catalog.to_jsonb(p)::pg_catalog.text
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='dayu_platform'
ORDER BY p.oid
"""
_GUARDS = """
WITH expected(relation, name, routine, events, sha256) AS (
    VALUES
      ('quant_artifacts','tr_q002_storage_v1','guard_q002_storage_v1',27,
       '0de017806a18307112e9b1a9a4d27a19561acf3ba252ba1114afd787ffb97c1f'),
      ('quant_evidence_bundles','tr_q007_storage_v1','guard_q007_storage_v1',27,
       '399487769b0708670c5e5e1e069b52e6a205affd4018c9900aefb295f0691a4d'),
      ('quant_evidence_bundle_items','tr_q008_parent_phase_v1','guard_q008_parent_phase_v1',7,
       'bfe74beb5b610ada49c037204fd99487bfd575ab26d7149f58e45535ab6b899f'),
      ('quant_evidence_bundle_items','tr_q008_storage_v1','guard_q008_storage_v1',27,
       '8e4e8bf6159f1e4edd853efe5363e1062e46e2ff7bcd938d51ad7b3975bfff48')
)
SELECT count(*)=4 AND pg_catalog.bool_and(
    g.tgenabled='A' AND g.tgtype=e.events AND NOT g.tgisinternal AND g.tgqual IS NULL AND g.tgnargs=0
    AND p.proname::pg_catalog.text=e.routine AND p.pronamespace=n.oid
    AND p.proowner='dayu_platform_function_owner'::pg_catalog.regrole AND p.prosecdef
    AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
    AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')=e.sha256
    AND c.relrowsecurity AND c.relforcerowsecurity
)
FROM expected e
JOIN pg_catalog.pg_namespace n ON n.nspname='dayu_platform'
JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid AND c.relname::pg_catalog.text=e.relation
JOIN pg_catalog.pg_trigger g ON g.tgrelid=c.oid AND g.tgname::pg_catalog.text=e.name
JOIN pg_catalog.pg_proc p ON p.oid=g.tgfoid
"""
_BRIDGE_AUTHORITY = """
WITH roles AS (
    SELECT oid, rolname, rolcanlogin, rolinherit, rolsuper, rolcreaterole, rolcreatedb,
           rolreplication, rolbypassrls
    FROM pg_catalog.pg_roles
    WHERE rolname IN ('dayu_capture_evidence_owner','dayu_source_capture_owner')
), shared(oid) AS (
    VALUES ('dayu_platform.encode_pg_retained_json_value_v1(json,integer)'::pg_catalog.regprocedure),
           ('dayu_platform.uuid_pg_retained_raw_carrier_v1(uuid,uuid,text,json)'::pg_catalog.regprocedure)
), bridge AS (
    SELECT p.* FROM pg_catalog.pg_proc p
    WHERE p.oid='dayu_m1_buy_coinstall._encode_retained_v1(json)'::pg_catalog.regprocedure
)
SELECT
    (SELECT count(*)=2 AND pg_catalog.bool_and(
        NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreaterole OR r.rolcreatedb
             OR r.rolreplication OR r.rolbypassrls)
        AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.roleid,m.member))
    ) FROM roles r)
    AND NOT EXISTS (
        SELECT 1 FROM roles r CROSS JOIN shared s WHERE pg_catalog.has_function_privilege(r.oid,s.oid,'EXECUTE')
    )
    AND (SELECT count(*)=2 AND pg_catalog.bool_and(
        p.proowner='dayu_platform_function_owner'::pg_catalog.regrole
    ) FROM shared s JOIN pg_catalog.pg_proc p ON p.oid=s.oid)
    AND (SELECT ARRAY(
        SELECT CASE WHEN a.grantor=b.proowner AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
                    THEN pg_catalog.pg_get_userbyid(a.grantee)::pg_catalog.text END
        FROM pg_catalog.aclexplode(b.proacl) a
        ORDER BY pg_catalog.pg_get_userbyid(a.grantee)::pg_catalog.text COLLATE pg_catalog."C"
    )=ARRAY['dayu_capture_evidence_owner','dayu_platform_function_owner','dayu_source_capture_owner']
    AND b.proowner='dayu_platform_function_owner'::pg_catalog.regrole AND b.prosecdef
    AND b.proconfig=ARRAY['search_path=pg_catalog','row_security=on'] FROM bridge b)
"""


def _compile_coinstall_sql(kind: str, source_dir: Path) -> str:
    """参数为固定 M1 单元和源目录。返回逐字核验的共装 SQL，源或投影漂移时抛断言。"""
    source_sha, installed_sha = _PINS[kind]
    data = (source_dir / f"capture_evidence_{kind}.sql").read_bytes()
    assert sha256(data).hexdigest() == source_sha
    body = data.decode("utf-8")
    if kind == "reader_v1":
        assert body.count(_ENCODER_GRANT) == 1
        body = body.replace(_ENCODER_GRANT, "")
    if kind in {"reader_v1", "s3_lifecycle_candidate_v1"}:
        assert body.count(_OLD_ENCODER) == body.count("::json, 1)") == 5
        body = body.replace(_OLD_ENCODER, _BRIDGE_ENCODER).replace("::json, 1)", "::json)")
    if kind == "read_actual_v1":
        # 共装只使用旧读者的 18/10/13 列授权和租户 RLS，原 SEALED/1 入口在此库未装入。
        body = body[body.index("GRANT SELECT ("):body.index("CREATE FUNCTION dayu_capture_evidence.read_actual_v1(")]
    if (guard := _ALIASES.get(kind)) is not None:
        old = f"g.tgenabled = 'O' AND {guard}"
        assert body.count(old) == 1
        body = body.replace(old, f"g.tgenabled = 'A' AND {guard}")
    assert sha256(body.encode("utf-8")).hexdigest() == installed_sha
    return body


def install_m1_protected_buy_capture(connection: Connection, *, source_dir: Path = _M1_SQL) -> None:
    """参数为已含 M1 原来源及 B0 守卫的隔离管理根事务。安装候选，目录漂移或 SQL 错误时抛出。"""
    assert connection.in_transaction() and not connection.in_nested_transaction()
    sources = tuple(_compile_coinstall_sql(kind, source_dir) for kind in _PINS)
    assert connection.exec_driver_sql("""
        SELECT current_user=session_user AND r.rolsuper
           AND pg_catalog.current_setting('server_version_num')='160014'
           AND pg_catalog.current_setting('session_replication_role')='origin'
           AND pg_catalog.current_setting('transaction_isolation')='read committed'
           AND pg_catalog.current_setting('transaction_read_only')='off'
        FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
    """).scalar_one() is True
    assert connection.exec_driver_sql(_GUARDS).scalar_one() is True
    original = tuple(connection.exec_driver_sql(_PLATFORM_ROUTINES).scalars())
    for sql in (_BRIDGE_DDL, *sources):
        connection.exec_driver_sql(sql, execution_options={"no_parameters": True})
    assert connection.exec_driver_sql(_BRIDGE_AUTHORITY).scalar_one() is True
    assert connection.exec_driver_sql(_GUARDS).scalar_one() is True
    assert tuple(connection.exec_driver_sql(_PLATFORM_ROUTINES).scalars()) == original
