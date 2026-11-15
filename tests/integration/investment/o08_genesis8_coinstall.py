"""在受保护 BUY 测试库安装独立的八源原生发布、读回与语义验证。"""

from hashlib import sha256
from re import DOTALL, finditer

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_genesis8_q09 as genesis
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment.test_b0_o15_replay_runtime import _NATIVE, _NATIVE_SHA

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
    conn.exec_driver_sql(sql, execution_options=archive._NO_PARAMETERS)


def _slice(source: bytes, first: str, end: str) -> str:
    """在固定归档内按精确起止锚截取定义，边界缺失则抛异常。"""
    return full34._definitions(source, first.encode(), end.encode())


def _replace_once(sql: str, original: str, replacement: str) -> str:
    """仅允许一个已知替换点，源结构不符时抛异常。"""
    assert sql.count(original) == 1, original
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
    assert len(rows) == len(expected) and dict(rows) == expected


def _private_walkers(publisher: bytes, native: bytes) -> str:
    """私有复制四个改进 walker 及冻结收据与工件读取器，保留其原授权属性。"""
    sql = _slice(
        publisher, f"CREATE OR REPLACE FUNCTION {_PLATFORM}.{_COUNT}(",
        "GRANT USAGE ON SCHEMA dayu_shadow_bootstrap TO dayu_platform_function_owner;",
    ).replace("CREATE OR REPLACE FUNCTION ", "CREATE FUNCTION ")
    for function in (_ARTIFACT, _RECEIPT):
        original = _function_sql(native, _PLATFORM, function, "rr")
        assert _bodies(original, _PLATFORM)[function] == _GLOBAL_PINS[f"{function}({_PRIVATE[function]})"]
        sql += original + "\n"

    for function, arguments in _PRIVATE.items():
        sql = sql.replace(f"{_PLATFORM}.{function}(", f"{_PUBLISHER}.{function}(")
        signature = f"{_PUBLISHER}.{function}({arguments})"
        sql += f"""
ALTER FUNCTION {signature} OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION {signature} FROM PUBLIC;
"""
    return sql


def _install_semantics(conn: Connection, threshold: bytes, semantic: bytes) -> None:
    """仅引入未安装的精确语义例程，不替换受保护 BUY 使用的闭文档分派器。"""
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
    for sql, count in ((threshold_sql, 1), (semantic_sql, 5)):
        expected = _bodies(sql, _PLATFORM)
        assert len(expected) == count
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
        assert len(signatures) == count
        assert conn.execute(_OWNER_ONLY, {
            "signatures": signatures, "definer": count == 1,
        }).scalar_one() == len(signatures)


def install_genesis8_for_protected_buy(conn: Connection) -> None:
    """在已有原生 v6 的隔离管理员事务安装专用八源发布图并核对目录，失败时抛异常。"""
    registry = archive._archived_sql(*genesis._INSTALLS[0])
    threshold = archive._archived_sql(*genesis._INSTALLS[1])
    semantic = archive._archived_sql(*genesis._INSTALLS[2])
    publisher = archive._archived_sql(*genesis._INSTALLS[3])
    native = archive._archived_sql(_NATIVE, _NATIVE_SHA)
    catalog_keys = {"signatures": [f"{_PLATFORM}.{signature}" for signature in _GLOBAL_PINS]}
    original = conn.execute(_CATALOG, catalog_keys).all()
    assert {row.signature: row.sha for row in original} == {
        f"{_PLATFORM}.{signature}": digest for signature, digest in _GLOBAL_PINS.items()
    }
    _execute(conn, """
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
    """)
    # Registry preflight + exact independent source pins, tables, policy, routines and initial ACL postflight.
    _execute(conn, _slice(registry, "DO $preflight$", "DO $original_effective_execute_postflight$"))
    _execute(conn, _slice(
        publisher, "LOCK TABLE dayu_platform.quant_artifacts IN SHARE ROW EXCLUSIVE MODE;",
        "CREATE TEMP TABLE _genesis_catalog_before",
    ))
    _execute(conn, _Q02_AUTHORITY)
    _install_semantics(conn, threshold, semantic)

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
    assert len(expected) == 10 and expected[_VERIFY] == GENESIS_VERIFY_SHA256
    private_expected = _bodies(walker_sql, _PUBLISHER)
    assert private_expected.keys() == _PRIVATE.keys()
    # Reuse the full native ABI, owner and ACL postflight while only its ten
    # original named routines exist. Only the two adapted prosrc digests differ.
    native_routines = _slice(publisher, "DO $new_routines$", "DO $new_catalog$")
    untouched = _bodies(_slice(
        publisher, f"CREATE SCHEMA {_PUBLISHER} AUTHORIZATION postgres;",
        f"CREATE OR REPLACE FUNCTION {_PLATFORM}.{_COUNT}(",
    ), _PUBLISHER)
    for adapted in (_VERIFY, "_genesis_component_sources_v1"):
        native_routines = _replace_once(native_routines, untouched[adapted], expected[adapted])
    _execute(conn, publisher_sql)
    _execute(conn, native_routines)
    _execute(conn, walker_sql)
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
    _execute(conn, grants_and_triggers)
    _execute(conn, _slice(publisher, "DO $registry_routines$", "DO $registry_acl$"))
    _body_pins(conn, _PUBLISHER, {**expected, **private_expected})
    assert conn.execute(_PUBLISHER_ACL, {"namespace": _PUBLISHER}).scalar_one() is True
    assert conn.execute(_OWNER_ONLY, {
        "signatures": [f"{_PUBLISHER}.{name}({arguments})" for name, arguments in _PRIVATE.items()],
        "definer": True,
    }).scalar_one() == len(_PRIVATE)
    actual = conn.execute(_PUBLISH_TRIGGERS, {"names": [shape[0] for shape in _TRIGGER_SHAPES]}).tuples().all()
    assert {row[:-1] for row in actual} == _TRIGGER_SHAPES
    for name, *_, ddl in actual:
        condition = ddl.partition(" WHEN (")[2].partition(") EXECUTE FUNCTION ")[0]
        if name == "ct_genesis_policy_components_final_v1":
            # pg_get_triggerdef adds relabel casts and parentheses for varchar.
            canonical = condition.translate(str.maketrans("", "", '()"')).replace("pg_catalog.", "")
            canonical = canonical.replace("::character varying", "").replace("::text", "")
            assert canonical == "new.schema_name COLLATE C = 'investment.shadow-policy-component' COLLATE C", ddl
        else:
            assert not condition, ddl
    assert conn.execute(_CATALOG, catalog_keys).all() == original
