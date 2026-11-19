"""在固定原生目录中安装专用 Genesis8 发布图，保留原有全局读取器。"""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from re import DOTALL, finditer

from sqlalchemy import Connection, text
from sqlalchemy.engine import Row

from utils.install_shadow_research_staging import (
    _NATIVE,
    _NATIVE_PIN,
    _NO_PARAMETERS,
    ShadowResearchInstallError,
    _read_sql,
)

_ARCHIVES = (
    ("full88-M1-bootstrap-genesis-registry-SQL-v4-stage-20261027/install.sql",
     "dfb3e2c4032599bb4bf455b4e6216796e032586c476e901ca4ce2ad9072afaf9"),
    ("full88-M1-NEW-threshold-policy-closed-context-SQL-v3-stage-20261027/install.sql",
     "4df6a36642489401f19cb50841a4422c3e8c060e867d2660ea9f48062a84dd92"),
    ("full88-M1-NEW-policy-semantic-digests-SQL-v4-stage-20261027/install.sql",
     "026d84a0715830c1d8a59e06ad0ca3b52645852489d58e9f28adaf61c1e36ab9"),
    ("full88-M1-genesis-eight-policy-components-SQL-v5b-stage-20261028/install.sql",
     "26acb3d1d74e8519251795a36884c56d42e1a137ee150b9e69d8a058e8211529"),
    (_NATIVE, _NATIVE_PIN),
)

GENESIS_VERIFY_SHA256 = "7b7a7b032d798309755119c81febb554caf0c60ff4ec500ab4bb52c2d8f72fa6"

_PLATFORM = "dayu_platform"
_PUBLISHER = "dayu_shadow_bootstrap_publish"
_ARTIFACT = "artifact_pg_retained_bytes_v1"
_RECEIPT = "check_pg_retained_original_receipt_v1"
_COUNT = "count_pg_retained_nested_payload_nodes_v1"
_HASH = "hash_pg_retained_candidate_business_content_v1"
_PROFILE = "profile_pg_retained_target_v1"
_SOURCES = "sources_pg_retained_business_v1"
_CLOSED = "check_pg_retained_nested_closed_document_v1"
_VERIFY = "_verify_genesis_components_origin_v1"
_ARTIFACT_ARGS = "json,json[],json[],json,bigint,json[],json[],integer,json[],json[],bigint,bigint,bigint,bigint"
_PRIVATE = {
    _COUNT: "json,json",
    _HASH: "json,json,text,json,json[]",
    _PROFILE: "json",
    _SOURCES: "json,json,json",
    _ARTIFACT: _ARTIFACT_ARGS,
    _RECEIPT: "json",
}
_GLOBAL_PINS = {
    f"{_ARTIFACT}({_ARTIFACT_ARGS})": "bc37c67ad088b29970a35d6ff7dab577a9fdf63e7c12e592c8658086fbf185c2",
    f"{_CLOSED}(json,json)": "ab25b4a8d740d5862320bdecc227ac9b539aa5c538bb42f5e52fe22863bc8fbe",
    f"{_RECEIPT}(json)": "9a827b361d399094ac1b51c87d05ea12f0c0a88e9ef58ea8c5592fb2e90ecfc6",
    f"{_COUNT}(json,json)": "1cecaa49ff47f389c2926682c030d0442353562e311af55928eafedb3ed94db5",
    f"{_HASH}(json,json,text,json,json[])": "365ce07a3b29169fd8b9e5692d477ea216052baa3ffe21a1174146317413acf6",
    f"{_PROFILE}(json)": "270595ce0a75f0e9dc210885f38aa8bf6e706d4ac757e910bb3914bb2e665e19",
    f"{_SOURCES}(json,json,json)": "bb78ce0a145ec1145372b1348fd2af257897b68e10d437560b43561c87d27c1e",
}
_CATALOG = text("""
    SELECT v.signature, p.oid, pg_catalog.to_jsonb(p)-'prosrc' AS metadata,
           pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex') AS sha
    FROM pg_catalog.unnest(CAST(:signatures AS text[])) AS v(signature)
    LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(v.signature)
    ORDER BY v.signature
""")
_OWNER_ONLY = text("""
    SELECT count(*) FROM pg_catalog.pg_proc p
    WHERE p.oid IN (SELECT pg_catalog.to_regprocedure(signature)
                    FROM pg_catalog.unnest(CAST(:signatures AS text[])) AS v(signature))
       AND p.proowner='dayu_platform_function_owner'::regrole
       AND p.prokind='f' AND p.prosecdef=:definer
       AND p.provolatile='i' AND p.proparallel='s'
       AND p.prolang=(SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
       AND NOT (p.proisstrict OR p.proleakproof)
       AND p.pronargdefaults=0 AND p.provariadic=0
       AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
       AND NOT EXISTS (
           SELECT 1 FROM pg_catalog.aclexplode(
               coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))
           ) AS acl WHERE acl.grantee<>p.proowner
       )
       AND NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_roles AS role
           WHERE NOT role.rolsuper AND role.oid<>p.proowner
             AND pg_catalog.has_function_privilege(role.oid,p.oid,'EXECUTE')
       )
""")
_PUBLISHER_ACL = text("""
    WITH namespace AS (
        SELECT oid,nspowner,nspacl FROM pg_catalog.pg_namespace WHERE nspname=:namespace
    ), type AS (
        SELECT t.oid,t.typowner,t.typacl FROM pg_catalog.pg_type t JOIN namespace n ON n.oid=t.typnamespace
        WHERE t.typname='genesis_component_ref_v1'
    ), role_ids AS (
        SELECT 'postgres'::regrole::oid AS admin, 'dayu_platform_function_owner'::regrole::oid AS writer
    )
    SELECT (n.nspowner,t.typowner)=(r.admin,r.admin)
       AND (SELECT pg_catalog.array_agg(x.privilege_type ORDER BY x.privilege_type)
            FROM pg_catalog.aclexplode(n.nspacl) AS x
            WHERE (x.grantee,x.grantor,x.is_grantable)=(r.writer,r.admin,false))=ARRAY['USAGE']
       AND (SELECT pg_catalog.array_agg(x.privilege_type ORDER BY x.privilege_type)
            FROM pg_catalog.aclexplode(t.typacl) AS x
            WHERE (x.grantee,x.grantor,x.is_grantable)=(r.writer,r.admin,false))=ARRAY['USAGE']
       AND NOT EXISTS (
           SELECT 1 FROM (
               SELECT * FROM pg_catalog.aclexplode(n.nspacl)
               UNION ALL SELECT * FROM pg_catalog.aclexplode(t.typacl)
           ) AS x
           WHERE x.grantee<>r.admin AND
                 (x.grantee,x.grantor,x.privilege_type,x.is_grantable)<>(r.writer,r.admin,'USAGE',false)
       )
    FROM namespace n CROSS JOIN type t CROSS JOIN role_ids r
""")
_PUBLISH_TRIGGERS = text("""
    SELECT t.tgname::text,t.tgtype,t.tgenabled::text,t.tgdeferrable,t.tginitdeferred,
           p.proname::text,n.nspname::text,pg_catalog.pg_get_triggerdef(t.oid,true)
    FROM pg_catalog.pg_trigger t
    JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE t.tgrelid='dayu_platform.quant_artifacts'::regclass
      AND t.tgname::text=ANY(:names) AND NOT t.tgisinternal
""")
_TRIGGER_SHAPES = {
    ("tr_genesis_policy_component_before_v1", 31, "A", False, False, "_guard_genesis_component_v1", _PUBLISHER),
    ("tr_genesis_policy_components_truncate_v1", 34, "A", False, False,
     "_guard_genesis_components_truncate_v1", _PUBLISHER),
    ("ct_genesis_policy_components_final_v1", 21, "A", True, True,
     "_guard_genesis_components_final_v1", _PUBLISHER),
}
_Q02_SCOPE = """
    tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
    AND SESSION_USER='postgres'
    AND schema_name COLLATE pg_catalog."C"='investment.shadow-policy-component'::text COLLATE pg_catalog."C"
"""
_Q02_AUTHORITY = f"""
    DO $q02_authority$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_class
            WHERE oid='dayu_platform.quant_artifacts'::regclass
              AND relrowsecurity AND relforcerowsecurity
              AND relowner<>'dayu_platform_function_owner'::regrole
        ) OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_roles
            WHERE oid='dayu_platform_function_owner'::regrole AND (rolsuper OR rolbypassrls)
        ) OR has_any_column_privilege(
            'dayu_platform_function_owner','dayu_platform.quant_artifacts','INSERT'
        ) OR has_any_column_privilege(
            'dayu_platform_function_owner','dayu_platform.quant_artifacts','UPDATE'
        ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='GENESIS8_COINSTALL_Q02_AUTHORITY_CONFLICT';
        END IF;
    END;
    $q02_authority$;
    CREATE POLICY o08_genesis_owner_insert_v1 ON dayu_platform.quant_artifacts
        FOR INSERT TO dayu_platform_function_owner WITH CHECK ({_Q02_SCOPE});
    CREATE POLICY o08_genesis_owner_insert_boundary_v1 ON dayu_platform.quant_artifacts
        AS RESTRICTIVE FOR INSERT TO dayu_platform_function_owner WITH CHECK ({_Q02_SCOPE});
    CREATE POLICY o08_genesis_owner_update_v1 ON dayu_platform.quant_artifacts
        FOR UPDATE TO dayu_platform_function_owner USING ({_Q02_SCOPE}) WITH CHECK ({_Q02_SCOPE});
    CREATE POLICY o08_genesis_owner_update_boundary_v1 ON dayu_platform.quant_artifacts
        AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING ({_Q02_SCOPE}) WITH CHECK ({_Q02_SCOPE});
    GRANT INSERT (tenant_id, artifact_id, artifact_version, artifact_content_sha256, schema_name,
        schema_version, media_type, content_mode, inline_bytes, resource_reference_bytes,
        producer_receipt_schema_name, producer_receipt_schema_version, producer_receipt_bytes,
        producer_receipt_sha256, state, row_version, created_at, sealed_at),
        UPDATE (state,row_version,sealed_at) ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;
"""


def _execute(conn: Connection, sql: str) -> None:
    """执行已固定来源的 SQL，使用调用方事务，不吞掉数据库错误。"""
    conn.exec_driver_sql(sql, execution_options=_NO_PARAMETERS)


def _slice(source: bytes, first: str, end: str) -> str:
    """在固定归档内按精确起止锚截取定义，边界缺失则抛异常。"""
    start = source.index(first.encode())
    return source[start:source.index(end.encode(), start)].decode()


def _replace_once(sql: str, original: str, replacement: str) -> str:
    """仅允许一个已知替换点，源结构不符时抛异常。"""
    _require(sql.count(original) == 1)
    return sql.replace(original, replacement)


def _function_sql(source: bytes, namespace: str, function: str, tag: str) -> str:
    """按原实现的签名起点与查询块终点截取一条函数定义。"""
    start = source.index(f"CREATE FUNCTION {namespace}.{function}(".encode())
    end = source.index(f"${tag}$;".encode(), source.index(f"AS ${tag}$".encode(), start))
    return source[start:end + len(tag) + 3].decode()


def _bodies(sql: str, namespace: str) -> dict[str, str]:
    """从固定 DDL 取得用于目录校验的例程体摘要，保留原换行。"""
    return {
        match[1]: sha256(match[3].encode()).hexdigest()
        for match in finditer(
            rf"CREATE FUNCTION {namespace}\.([a-z0-9_]+)\(.*?\bAS \$([a-z0-9_]+)\$(.*?)\$\2\$;",
            sql,
            DOTALL,
        )
    }


def _body_pins(conn: Connection, namespace: str, expected: dict[str, str]) -> None:
    """验证指定命名空间例程无重载且正文与固定定义完全相同。"""
    rows = conn.execute(text("""
        SELECT p.proname::text,pg_catalog.encode(pg_catalog.sha256(
                    pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
        FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=:namespace AND p.proname::text=ANY(:names)
    """), {"namespace": namespace, "names": list(expected)}).tuples().all()
    _require(len(rows) == len(expected) and dict(rows) == expected)


def _private_walkers(publisher: bytes, native: bytes) -> str:
    """私有复制四个改进 walker 及冻结收据与工件读取器，保留其原授权属性。"""
    sql = _slice(
        publisher, f"CREATE OR REPLACE FUNCTION {_PLATFORM}.{_COUNT}(",
        "GRANT USAGE ON SCHEMA dayu_shadow_bootstrap TO dayu_platform_function_owner;",
    ).replace("CREATE OR REPLACE FUNCTION ", "CREATE FUNCTION ")
    for function in (_ARTIFACT, _RECEIPT):
        original = _function_sql(native, _PLATFORM, function, "rr")
        _require(_bodies(original, _PLATFORM)[function] == _GLOBAL_PINS[f"{function}({_PRIVATE[function]})"])
        sql += original + "\n"

    for function, arguments in _PRIVATE.items():
        sql = sql.replace(f"{_PLATFORM}.{function}(", f"{_PUBLISHER}.{function}(")
        signature = f"{_PUBLISHER}.{function}({arguments})"
        sql += f"""
ALTER FUNCTION {signature} OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION {signature} FROM PUBLIC;
"""
    return sql




def _require(condition: bool) -> None:
    """固定源或目录不成立时关闭安装。"""
    if not condition:
        raise ShadowResearchInstallError("Genesis8 共装原字节或目录身份不符")


@dataclass(frozen=True, slots=True)
class Genesis8Plan:
    """已验证原始归档编成的有序 SQL，保留原 PostgreSQL 边界。"""

    registry: str
    lock: str
    semantics: tuple[str, str]
    publisher: str
    publisher_checks: str
    walkers: str
    grants: str
    registry_checks: str

    def statements(self) -> tuple[str, ...]:
        """返回真实共装顺序，用于固定安装摘要。"""
        return (
            _CONTEXT, self.registry, self.lock, _Q02_AUTHORITY, *self.semantics, self.publisher,
            self.publisher_checks, self.walkers, self.grants, self.registry_checks,
        )


_CONTEXT = """
        SET LOCAL search_path=pg_catalog;
        SET LOCAL row_security=on;
        SET LOCAL timezone='UTC';
        DO $install$
        BEGIN
            IF current_setting('session_replication_role') IS DISTINCT FROM 'origin'
               OR current_setting('transaction_isolation') IS DISTINCT FROM 'read committed'
               OR pg_my_temp_schema()<>0 THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='GENESIS8_COINSTALL_CONTEXT_INVALID';
            END IF;
        END;
        $install$;
    """


def _semantic_statements(threshold: bytes, semantic: bytes) -> tuple[str, str]:
    """获取原程序精确使用的阈值和语义验证子集。"""
    threshold_sql = _slice(
        threshold, f"CREATE FUNCTION {_PLATFORM}._rr_t_shadow_threshold_policy_body_v1(",
        f"CREATE OR REPLACE FUNCTION {_PLATFORM}.{_CLOSED}(",
    )
    semantic_sql = _slice(
        semantic, f"CREATE FUNCTION {_PLATFORM}._m1_new_policy_component_values_candidate_v1(",
        "DO $metadata_guard$",
    )
    semantic_sql = _replace_once(
        semantic_sql,
        "PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(v_doc);",
        "PERFORM dayu_platform._check_staged_o08_full34_v1(v_doc);",
    )
    return threshold_sql, semantic_sql


def load_genesis8_plan(archive_root: Path) -> Genesis8Plan:
    """校验五份原源并编译共装；任何摘要、锚点或函数数不符均拒绝。"""
    registry, threshold, semantic, publisher, native = (
        _read_sql(archive_root / path, digest).encode() for path, digest in _ARCHIVES
    )
    publisher_sql = _slice(
        publisher, f"CREATE SCHEMA {_PUBLISHER} AUTHORIZATION postgres;",
        f"CREATE OR REPLACE FUNCTION {_PLATFORM}.{_COUNT}(",
    )
    publisher_sql = _replace_once(
        publisher_sql, f"v_actual_receipt:={_PLATFORM}.{_RECEIPT}(",
        f"v_actual_receipt:={_PUBLISHER}.{_RECEIPT}(",
    )
    for function in (_RECEIPT, _HASH, _ARTIFACT):
        publisher_sql = _replace_once(
            publisher_sql, f"{_PLATFORM}.{function}(", f"{_PUBLISHER}.{function}(",
        )
    walker_sql = _private_walkers(publisher, native)
    expected = _bodies(publisher_sql, _PUBLISHER)
    _require(len(expected) == 10 and expected[_VERIFY] == GENESIS_VERIFY_SHA256)
    private_expected = _bodies(walker_sql, _PUBLISHER)
    _require(private_expected.keys() == _PRIVATE.keys())
    # Reuse the full native ABI, owner and ACL postflight while only its ten
    # original named routines exist. Only the two adapted prosrc digests differ.
    native_routines = _slice(publisher, "DO $new_routines$", "DO $new_catalog$")
    untouched = _bodies(_slice(
        publisher, f"CREATE SCHEMA {_PUBLISHER} AUTHORIZATION postgres;",
        f"CREATE OR REPLACE FUNCTION {_PLATFORM}.{_COUNT}(",
    ), _PUBLISHER)
    for adapted in (_VERIFY, "_genesis_component_sources_v1"):
        native_routines = _replace_once(native_routines, untouched[adapted], expected[adapted])
    grants_and_triggers = _slice(
        publisher, "GRANT USAGE ON SCHEMA dayu_shadow_bootstrap TO dayu_platform_function_owner;",
        "DO $metadata_guard$",
    )
    # The BEFORE guard already rejects changing a Genesis row to another schema.
    # Unrelated Q02 writes must never queue the Genesis-only deferred invoker.
    grants_and_triggers = _replace_once(
        grants_and_triggers,
        f"FOR EACH ROW EXECUTE FUNCTION {_PUBLISHER}._guard_genesis_components_final_v1();",
        'FOR EACH ROW WHEN (NEW.schema_name COLLATE pg_catalog."C" = '
        "'investment.shadow-policy-component'::text COLLATE pg_catalog.\"C\") "
        f"EXECUTE FUNCTION {_PUBLISHER}._guard_genesis_components_final_v1();",
    )
    return Genesis8Plan(
        registry=_slice(registry, "DO $preflight$", "DO $original_effective_execute_postflight$"),
        lock=_slice(publisher, "LOCK TABLE dayu_platform.quant_artifacts IN SHARE ROW EXCLUSIVE MODE;",
                    "CREATE TEMP TABLE _genesis_catalog_before"),
        semantics=_semantic_statements(threshold, semantic),
        publisher=publisher_sql, publisher_checks=native_routines, walkers=walker_sql, grants=grants_and_triggers,
        registry_checks=_slice(publisher, "DO $registry_routines$", "DO $registry_acl$"),
    )


def _check_semantic(conn: Connection, sql: str, count: int, *, install: bool) -> None:
    """核对精确原语义例程。允许安装时先补全一组完全不存在的语义例程。"""
    expected = _bodies(sql, _PLATFORM)
    _require(len(expected) == count)
    if install:
        present = conn.execute(text("""
            SELECT count(*) FROM pg_catalog.pg_proc p
            WHERE p.pronamespace='dayu_platform'::regnamespace AND p.proname::text=ANY(:names)
        """), {"names": list(expected)}).scalar_one()
        if present == 0:
            _execute(conn, sql)
    _body_pins(conn, _PLATFORM, expected)
    signatures = [
        f"{_PLATFORM}.{match[1]}"
        for match in finditer(r"ALTER FUNCTION dayu_platform\.([a-z0-9_]+\([^\n]*?\)) OWNER", sql)
    ]
    _require(len(signatures) == count)
    _require(conn.execute(_OWNER_ONLY, {
        "signatures": signatures, "definer": count == 1,
    }).scalar_one() == len(signatures))


def read_genesis8_globals(conn: Connection) -> tuple[Row, ...]:
    """读取七个原全局函数的物理身份及目录，并核对固定 prosrc。"""
    params = {"signatures": [f"{_PLATFORM}.{signature}" for signature in _GLOBAL_PINS]}
    original = tuple(conn.execute(_CATALOG, params))
    _require({row.signature: row.sha for row in original} == {
        f"{_PLATFORM}.{signature}": digest for signature, digest in _GLOBAL_PINS.items()
    })
    return original


def verify_genesis8_installation(conn: Connection, plan: Genesis8Plan) -> None:
    """核对原共装新增函数、ACL 及原强制和延迟触发器。"""
    for sql, count in zip(plan.semantics, (1, 5), strict=True):
        _check_semantic(conn, sql, count, install=False)
    _body_pins(conn, _PUBLISHER, {**_bodies(plan.publisher, _PUBLISHER), **_bodies(plan.walkers, _PUBLISHER)})
    _require(conn.execute(_PUBLISHER_ACL, {"namespace": _PUBLISHER}).scalar_one() is True)
    _require(conn.execute(_OWNER_ONLY, {
        "signatures": [f"{_PUBLISHER}.{name}({arguments})" for name, arguments in _PRIVATE.items()],
        "definer": True,
    }).scalar_one() == len(_PRIVATE))
    actual = conn.execute(_PUBLISH_TRIGGERS, {"names": [shape[0] for shape in _TRIGGER_SHAPES]}).tuples().all()
    _require({row[:-1] for row in actual} == _TRIGGER_SHAPES)
    for name, *_, ddl in actual:
        condition = ddl.partition(" WHEN (")[2].partition(") EXECUTE FUNCTION ")[0]
        if name == "ct_genesis_policy_components_final_v1":
            # pg_get_triggerdef adds relabel casts and parentheses for varchar.
            canonical = condition.translate(str.maketrans("", "", '()"')).replace("pg_catalog.", "")
            canonical = canonical.replace("::character varying", "").replace("::text", "")
            _require(canonical == "new.schema_name COLLATE C = 'investment.shadow-policy-component' COLLATE C")
        else:
            _require(not condition)


def install_genesis8(conn: Connection, plan: Genesis8Plan) -> None:
    """在调用者的真实事务装原共装，并证实原全局函数保持不变。"""
    original = read_genesis8_globals(conn)
    for sql in (_CONTEXT, plan.registry, plan.lock, _Q02_AUTHORITY):
        _execute(conn, sql)
    for sql, count in zip(plan.semantics, (1, 5), strict=True):
        _check_semantic(conn, sql, count, install=True)
    for sql in (plan.publisher, plan.publisher_checks, plan.walkers, plan.grants, plan.registry_checks):
        _execute(conn, sql)
    verify_genesis8_installation(conn, plan)
    _require(read_genesis8_globals(conn) == original)
