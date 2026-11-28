"""只读采集显式声明对象的规范目录；不签发清单，也不实现 namespace 并集准入。"""

from hashlib import sha256
import json

from psycopg.pq import TransactionStatus
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_extension_manifest import (
    F0ExtensionManifest, F0ExtensionObject, F0ExtensionObjectKind, F0ExtensionPhase,
    assert_f0_extension_catalog,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_BOOTSTRAP_REQUIRED = "F0_EXTENSION_BOOTSTRAP_REQUIRED"
_B_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_I_DRIFT = "F0_INSTALLED_CATALOG_CONFLICT"
_BOOTSTRAP = text("""SELECT current_user=session_user AND pg_catalog.current_setting('role')='none'
 AND pg_catalog.current_setting('transaction_isolation')='read committed'
 AND pg_catalog.current_setting('session_replication_role')='origin' AND pg_catalog.pg_my_temp_schema()=0
 AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)
 AND pg_catalog.current_setting('server_version_num')::integer BETWEEN 160000 AND 169999""")
_GET_PATH = text("SELECT pg_catalog.current_setting('search_path')")
_SET_PATH = text("SELECT pg_catalog.set_config('search_path',:path,true)")
_FUNCTION_SIGNATURE = """n.nspname||'.'||p.proname||'('||COALESCE((
 SELECT string_agg(pg_catalog.format_type(argument.type_oid,NULL),', ' ORDER BY argument.ordinal)
 FROM unnest(p.proargtypes::oid[]) WITH ORDINALITY argument(type_oid,ordinal)), '')||')'"""


def _acl_sql(acl: str, owner: str, kind: str) -> str:
    """为内部固定 SQL 列生成具名且完整有序的有效 ACL 投影。

    Args:
        acl: 模块内部的 ACL 列表达式，不接受调用方输入。
        owner: 同一查询的 owner 列表达式。
        kind: PostgreSQL 内建 ACL 对象类别字面量。
    Returns:
        包含 grantor、grantee、权限与 grant option 的 JSON 数组查询。
    Raises:
        无；不执行 SQL。
    """
    fallback = "NULL::pg_catalog.aclitem[]" if kind == "c" else f"pg_catalog.acldefault('{kind}',{owner})"
    return f"""COALESCE((SELECT jsonb_agg(jsonb_build_array(
        pg_catalog.pg_get_userbyid(a.grantor),
        CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(a.grantee) END,
        a.privilege_type,a.is_grantable) ORDER BY
        CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(a.grantee) END COLLATE \"C\",
        a.privilege_type COLLATE \"C\",pg_catalog.pg_get_userbyid(a.grantor) COLLATE \"C\",a.is_grantable)
        FROM pg_catalog.aclexplode(NULLIF(COALESCE({acl},{fallback}),'{{}}'::pg_catalog.aclitem[])) a),'[]'::jsonb)"""


_SCHEMA = text(f"""SELECT jsonb_build_object(
 'owner',pg_catalog.pg_get_userbyid(n.nspowner),'signature','','body',NULL,
 'definition',jsonb_build_object('schema',n.nspname),
 'acl',{_acl_sql('n.nspacl', 'n.nspowner', 'n')})::text,n.oid::bigint
 FROM pg_catalog.pg_namespace n WHERE n.nspname=:schema AND n.nspname=:name""")
_FUNCTION = text(f"""SELECT jsonb_build_object(
 'owner',pg_catalog.pg_get_userbyid(p.proowner),'signature',{_FUNCTION_SIGNATURE},'body',p.prosrc,
 'definition',jsonb_build_object(
   'schema',n.nspname,'name',p.proname,'language',l.lanname,'kind',p.prokind,
   'result',pg_catalog.pg_get_function_result(p.oid),'argument_names',p.proargnames,
   'argument_modes',p.proargmodes,'all_argument_types',(
     SELECT jsonb_agg(pg_catalog.format_type(t,NULL) ORDER BY ordinal)
     FROM unnest(p.proallargtypes) WITH ORDINALITY a(t,ordinal)),
   'defaults',pg_catalog.pg_get_expr(p.proargdefaults,0),
   'volatility',p.provolatile,'strict',p.proisstrict,'security_definer',p.prosecdef,
   'parallel',p.proparallel,'leakproof',p.proleakproof,'returns_set',p.proretset,
   'cost',p.procost,'rows',p.prorows,'config',p.proconfig,'binary',p.probin,
   'variadic_type',CASE WHEN p.provariadic=0 THEN NULL ELSE pg_catalog.format_type(p.provariadic,NULL) END,
   'support',CASE WHEN p.prosupport=0 THEN NULL ELSE pg_catalog.pg_describe_object('pg_proc'::regclass,p.prosupport,0) END,
   'transforms',(SELECT jsonb_agg(pg_catalog.format_type(t,NULL) ORDER BY ordinal)
     FROM unnest(p.protrftypes) WITH ORDINALITY a(t,ordinal)),
   'sql_body',CASE WHEN p.prosqlbody IS NULL THEN NULL ELSE pg_catalog.pg_get_functiondef(p.oid) END),
 'acl',{_acl_sql('p.proacl', 'p.proowner', 'f')})::text,p.oid::bigint
 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 JOIN pg_catalog.pg_language l ON l.oid=p.prolang
 WHERE n.nspname=:schema AND p.proname=:name AND p.prokind='f'
   AND ({_FUNCTION_SIGNATURE})=:signature""")
_TABLE = text(f"""SELECT jsonb_build_object(
 'owner',pg_catalog.pg_get_userbyid(c.relowner),'signature','','body',NULL,
 'definition',jsonb_build_object(
   'schema',n.nspname,'name',c.relname,'kind',c.relkind,'persistence',c.relpersistence,
   'rls',c.relrowsecurity,'force_rls',c.relforcerowsecurity,'replica_identity',c.relreplident,
   'access_method',am.amname,'options',c.reloptions,'tablespace',ts.spcname,
   'partition_key',pg_catalog.pg_get_partkeydef(c.oid),
   'partition_bound',pg_catalog.pg_get_expr(c.relpartbound,c.oid),
   'parents',COALESCE((SELECT jsonb_agg(pn.nspname||'.'||pc.relname ORDER BY i.inhseqno)
     FROM pg_catalog.pg_inherits i JOIN pg_catalog.pg_class pc ON pc.oid=i.inhparent
     JOIN pg_catalog.pg_namespace pn ON pn.oid=pc.relnamespace WHERE i.inhrelid=c.oid),'[]'::jsonb),
   'columns',COALESCE((SELECT jsonb_agg(jsonb_build_object(
     'ordinal',a.attnum,'name',a.attname,'type',pg_catalog.format_type(a.atttypid,a.atttypmod),
     'not_null',a.attnotnull,'dropped',a.attisdropped,'identity',a.attidentity,'generated',a.attgenerated,
     'default',pg_catalog.pg_get_expr(d.adbin,d.adrelid),'storage',a.attstorage,
     'compression',a.attcompression,'statistics',a.attstattarget,'options',a.attoptions,
     'collation',cn.nspname||'.'||co.collname) ORDER BY a.attnum)
     FROM pg_catalog.pg_attribute a LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
     LEFT JOIN pg_catalog.pg_collation co ON co.oid=a.attcollation
     LEFT JOIN pg_catalog.pg_namespace cn ON cn.oid=co.collnamespace
     WHERE a.attrelid=c.oid AND a.attnum>0),'[]'::jsonb),
   'constraints',COALESCE((SELECT jsonb_agg(jsonb_build_object(
     'name',k.conname,'type',k.contype,'definition',pg_catalog.pg_get_constraintdef(k.oid,false),
     'deferrable',k.condeferrable,'deferred',k.condeferred,'validated',k.convalidated,
     'local',k.conislocal,'inheritance_count',k.coninhcount,'no_inherit',k.connoinherit)
     ORDER BY k.conname COLLATE "C") FROM pg_catalog.pg_constraint k WHERE k.conrelid=c.oid),'[]'::jsonb),
   'indexes',COALESCE((SELECT jsonb_agg(jsonb_build_object(
     'name',ic.relname,'owner',pg_catalog.pg_get_userbyid(ic.relowner),
     'definition',pg_catalog.pg_get_indexdef(i.indexrelid,0,false),'options',ic.reloptions,
     'tablespace',its.spcname,'valid',i.indisvalid,'ready',i.indisready,'live',i.indislive,
     'unique',i.indisunique,'primary',i.indisprimary,'immediate',i.indimmediate,
     'nulls_not_distinct',i.indnullsnotdistinct,'replica_identity',i.indisreplident,'check_xmin',i.indcheckxmin)
     ORDER BY ic.relname COLLATE "C") FROM pg_catalog.pg_index i
     JOIN pg_catalog.pg_class ic ON ic.oid=i.indexrelid
     LEFT JOIN pg_catalog.pg_tablespace its ON its.oid=ic.reltablespace WHERE i.indrelid=c.oid),'[]'::jsonb),
   'policies',COALESCE((SELECT jsonb_agg(jsonb_build_object(
     'name',p.polname,'command',p.polcmd,'permissive',p.polpermissive,
     'roles',(SELECT jsonb_agg(CASE WHEN role_id=0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(role_id) END
       ORDER BY CASE WHEN role_id=0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(role_id) END COLLATE "C")
       FROM unnest(p.polroles) a(role_id)),
     'using',pg_catalog.pg_get_expr(p.polqual,p.polrelid),'check',pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid))
     ORDER BY p.polname COLLATE "C") FROM pg_catalog.pg_policy p WHERE p.polrelid=c.oid),'[]'::jsonb),
   'triggers',COALESCE((SELECT jsonb_agg(jsonb_build_object(
     'name',CASE WHEN t.tgisinternal THEN NULL ELSE t.tgname END,'internal',t.tgisinternal,
     'type',t.tgtype,'enabled',t.tgenabled,'function',pg_catalog.pg_describe_object('pg_proc'::regclass,t.tgfoid,0),
     'arguments',pg_catalog.encode(t.tgargs,'hex'),'columns',t.tgattr::text,
     'when',CASE WHEN t.tgqual IS NULL THEN NULL ELSE pg_catalog.pg_get_triggerdef(t.oid,false) END,
     'deferrable',t.tgdeferrable,
     'deferred',t.tginitdeferred,'constraint',k.conname,'constraint_table',kn.nspname||'.'||kc.relname,
     'old_table',t.tgoldtable,'new_table',t.tgnewtable,
     'definition',CASE WHEN t.tgisinternal THEN NULL ELSE pg_catalog.pg_get_triggerdef(t.oid,false) END)
     ORDER BY t.tgisinternal,CASE WHEN t.tgisinternal THEN k.conname ELSE t.tgname END COLLATE "C",t.tgtype,
       pg_catalog.pg_describe_object('pg_proc'::regclass,t.tgfoid,0) COLLATE "C",pg_catalog.encode(t.tgargs,'hex'))
     FROM pg_catalog.pg_trigger t LEFT JOIN pg_catalog.pg_constraint k ON k.oid=t.tgconstraint
     LEFT JOIN pg_catalog.pg_class kc ON kc.oid=k.conrelid
     LEFT JOIN pg_catalog.pg_namespace kn ON kn.oid=kc.relnamespace WHERE t.tgrelid=c.oid),'[]'::jsonb),
   'rules',COALESCE((SELECT jsonb_agg(jsonb_build_object('name',r.rulename,'enabled',r.ev_enabled,
     'definition',pg_catalog.pg_get_ruledef(r.oid,false)) ORDER BY r.rulename COLLATE "C")
     FROM pg_catalog.pg_rewrite r WHERE r.ev_class=c.oid),'[]'::jsonb)),
 'acl',jsonb_build_object('table',{_acl_sql('c.relacl', 'c.relowner', 'r')},'columns',
   COALESCE((SELECT jsonb_agg(jsonb_build_object('column',a.attname,'acl',
     {_acl_sql('a.attacl', 'c.relowner', 'c')}) ORDER BY a.attnum)
     FROM pg_catalog.pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0),'[]'::jsonb)))::text,c.oid::bigint
 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 LEFT JOIN pg_catalog.pg_am am ON am.oid=c.relam
 LEFT JOIN pg_catalog.pg_tablespace ts ON ts.oid=c.reltablespace
 WHERE n.nspname=:schema AND c.relname=:name AND c.relkind IN ('r','p')""")
_READERS = {F0ExtensionObjectKind.SCHEMA: (_SCHEMA, "pg_namespace"),
            F0ExtensionObjectKind.TABLE: (_TABLE, "pg_class"),
            F0ExtensionObjectKind.FUNCTION: (_FUNCTION, "pg_proc")}
_DEPENDENCIES = text("""WITH members AS (
 SELECT CAST(CAST(:class AS text) AS regclass) AS class_id,CAST(:oid AS oid) AS object_id,'object'::text AS source
 UNION ALL SELECT 'pg_attrdef'::regclass,d.oid,'default:'||a.attname
 FROM pg_catalog.pg_attrdef d JOIN pg_catalog.pg_attribute a ON a.attrelid=d.adrelid AND a.attnum=d.adnum
 WHERE :class='pg_class' AND d.adrelid=:oid
 UNION ALL SELECT 'pg_constraint'::regclass,k.oid,'constraint:'||k.conname FROM pg_catalog.pg_constraint k
 WHERE :class='pg_class' AND k.conrelid=:oid
 UNION ALL SELECT 'pg_class'::regclass,i.indexrelid,'index:'||c.relname FROM pg_catalog.pg_index i
 JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid WHERE :class='pg_class' AND i.indrelid=:oid
 UNION ALL SELECT 'pg_policy'::regclass,p.oid,'policy:'||p.polname FROM pg_catalog.pg_policy p
 WHERE :class='pg_class' AND p.polrelid=:oid
 UNION ALL SELECT 'pg_trigger'::regclass,t.oid,CASE WHEN t.tgisinternal
 THEN 'internal-trigger:'||k.conname||':'||t.tgtype ELSE 'trigger:'||t.tgname END
 FROM pg_catalog.pg_trigger t LEFT JOIN pg_catalog.pg_constraint k ON k.oid=t.tgconstraint
 WHERE :class='pg_class' AND t.tgrelid=:oid
 UNION ALL SELECT 'pg_rewrite'::regclass,r.oid,'rule:'||r.rulename FROM pg_catalog.pg_rewrite r
 WHERE :class='pg_class' AND r.ev_class=:oid
), entries AS (
 SELECT DISTINCT jsonb_build_object('source',m.source,'kind',d.deptype,
   'class',d.refclassid::regclass::text,
   'identity',pg_catalog.pg_describe_object(d.refclassid,d.refobjid,d.refobjsubid)) AS entry
 FROM members m JOIN pg_catalog.pg_depend d ON d.classid=m.class_id AND d.objid=m.object_id
 WHERE NOT EXISTS(SELECT FROM members own WHERE own.class_id=d.refclassid AND own.object_id=d.refobjid)
) SELECT COALESCE(jsonb_agg(entry ORDER BY entry::text COLLATE "C"),'[]'::jsonb)::text FROM entries""")


def _record(raw: str) -> dict[str, JsonValue]:
    """将数据库的固定 JSON 文本转为严格记录。

    Args:
        raw: 查询返回的 JSON 文本。
    Returns:
        顶层 JSON 对象。
    Raises:
        ValueError: 返回值不是对象。
    """
    value: JsonValue = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError
    return value


def _collect(connection: Connection, declaration: F0ExtensionObject) -> F0ExtensionObject:
    """读取单个精确对象和其附属目录，不寻找未声明对象。

    Args:
        connection: 已固定 search_path 的真实 bootstrap 根连接。
        declaration: 已解析声明；函数按精确类型签名匹配。
    Returns:
        由实际目录生成的不可变投影，全部摘要均不包含 OID。
    Raises:
        ValueError: 对象缺失、重载不符或查询结果类型异常。
        DBAPIError: 数据库读取失败。
    """
    query, catalog = _READERS[declaration.kind]
    rows = connection.execute(query, {"schema": declaration.schema_name, "name": declaration.name,
                                      "signature": declaration.signature}).fetchmany(2)
    if len(rows) != 1:
        raise ValueError
    raw, identity = rows[0]
    if type(raw) is not str or type(identity) is not int:
        raise ValueError
    document = _record(raw)
    owner, signature, body = document["owner"], document["signature"], document["body"]
    if type(owner) is not str or type(signature) is not str or (body is not None and type(body) is not str):
        raise ValueError
    dependency_raw = connection.execute(_DEPENDENCIES, {"class": catalog, "oid": identity}).scalar_one()
    if type(dependency_raw) is not str:
        raise ValueError
    dependencies: JsonValue = json.loads(dependency_raw)
    definition: JsonValue = {"kind": declaration.kind.value, "owner": owner, "signature": signature,
                             "definition": document["definition"], "body": body,
                             "acl": document["acl"], "dependencies": dependencies}
    return F0ExtensionObject(
        declaration.kind, declaration.schema_name, declaration.name, signature, owner,
        sha256(canonical_json_bytes(definition)).hexdigest(),
        sha256(canonical_json_bytes(document["acl"])).hexdigest(),
        sha256(body.encode("utf-8")).hexdigest() if body is not None else None,
    )


def read_f0_extension_catalog(
    connection: Connection, lock: MigrationLockWitness, manifest: F0ExtensionManifest, *, phase: F0ExtensionPhase,
) -> tuple[F0ExtensionObject, ...]:
    """在同根迁移锁下只读核验声明对象；不承担原扫描器的 namespace 并集责任。

    Args:
        connection: 真实 PostgreSQL 16 bootstrap 连接，已有独占迁移根事务。
        lock: 同一物理连接和顶层事务取得的原锁见证。
        manifest: 独立发行并已解析的声明，不从 observed 反向生成。
        phase: B 或 I，缺失与漂移沿用原阶段错误码。
    Returns:
        实库规范投影；只有精确匹配全部声明才返回。
    Raises:
        PlatformMigrationAdmissionError: bootstrap/锁不符、缺对象或属性漂移。
        DBAPIError: 数据库读取失败；调用方必须回滚根事务，事务局部路径亦随之恢复。

    正常返回及逻辑拒绝均恢复原 search_path；SQL 异常导致事务中止时不抢占调用方回滚权。
    此函数只 SELECT 和设置事务局部路径，不执行对象 DDL/DML，也不提交、回滚或签发回执。
    """
    assert_migration_lock(connection, lock)
    if connection.execute(_BOOTSTRAP).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_BOOTSTRAP_REQUIRED)
    original_path = connection.execute(_GET_PATH).scalar_one()
    if type(original_path) is not str:
        raise PlatformMigrationAdmissionError(_BOOTSTRAP_REQUIRED)
    connection.execute(_SET_PATH, {"path": "pg_catalog"})
    try:
        try:
            observed = tuple(_collect(connection, declaration) for declaration in manifest.objects)
        except (ValueError, TypeError, KeyError):
            code = _B_DRIFT if phase is F0ExtensionPhase.BASELINE else _I_DRIFT
            raise PlatformMigrationAdmissionError(code) from None
        assert_f0_extension_catalog(manifest, observed, phase=phase)
        assert_migration_lock(connection, lock)
        return observed
    finally:
        if lock._driver.info.transaction_status is TransactionStatus.INTRANS:
            connection.execute(_SET_PATH, {"path": original_path})
