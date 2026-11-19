"""安装 O16 已验的 Genesis8、策略发布和 C13 PostgreSQL 前置。"""

from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import sha256
from os import environ
from pathlib import Path
from re import DOTALL, MULTILINE, compile as pattern
from sys import stderr

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import Row, make_url
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_parent_security import read_f0_parent_lock_only_identities
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from utils.install_shadow_research_staging import (
    _DRIVER,
    _NO_PARAMETERS,
    _ROOT,
    _SERVER_VERSION,
    _STAGED,
    _SYSTEM_DATABASES,
    ShadowResearchInstallError,
    _bundle_sha256,
    _load_bundle,
    _read_sql,
    _verify_protected_routines,
)
from utils.shadow_o16_genesis8 import (
    GENESIS_VERIFY_SHA256,
    Genesis8Plan,
    load_genesis8_plan,
    read_genesis8_globals,
    verify_genesis8_installation,
    install_genesis8,
)

_INSTALL_DSN = "DAYU_SHADOW_O16_PREREQUISITE_INSTALL_DSN"
_RESEARCH_SHA256 = "951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac"
_GUARDS = _ROOT / "tests/integration/investment/fixtures"
_MARKER_PREFIX = "DAYU_SHADOW_O16_PREREQUISITES_V1"
_NEW_SCHEMAS = ("dayu_shadow_bootstrap", "dayu_shadow_bootstrap_publish", "dayu_o08_stage", "dayu_o08_policy_source")
_NEW_ROLES = (
    "dayu_shadow_bootstrap_owner", "dayu_o02_o08_intake_reviewer", "dayu_o02_o08_artifact_writer",
    "dayu_o08_policy_source_reviewer",
)
_CORE_ROLES = ("dayu_platform_function_owner", "dayu_platform_system_executor")
_PRIVATE_ROLES = ("dayu_platform_function_owner", "dayu_shadow_bootstrap_owner", "dayu_o02_o08_artifact_writer")
_SCHEMAS = (*_NEW_SCHEMAS, "dayu_platform", "dayu_shadow_execution")
_SHA_LENGTH = 64
_ORIGIN_PIN = "f75f705a27b8a8e1dd4afff96d37da792af09441818d8614260482ccb7b76999"
_PROTECTED_BODIES = {
    "_normal_settlement_economic_v1_internal": "75588cb499ba59e468e39df690d1fb583e0b27e219a7aa36bbdb8531cf550d71",
    "_append_shadow_projection_receipt_v1_internal": "916f99b0149faf6a178919a1cff576cf7d448ccb9914181d3aaccd87d3846154",
    "_economic_plan_authority_v1_internal": "23e06cf518bc38f545a2e8b7c7f621525a946e790e09e1685e21134b017d3a47",
    "_stage_o15_assert_system_v1": "b62dda1586c256ad544c31b431e1853cb993a9ccb4e0bcbf78013660ec6a8c14",
    "_normal_settlement_effect_v1_internal": "db81d87578cc1ec089c072cb11525badd6f134c8a942ec9f31eff94a233db1a3",
    "_normal_settlement_append_event_v2_internal": "af7a62c5b9ce00963055ad426e48be3ab696acd762c412fee5ce400f22bda0ac",
    "_post_ledger_transaction_v1_internal": "d5a02b72279c4a8fc13bf2cb89b2d9f8143d14246f118253b55d285920e635ee",
}
_O15 = "_normal_settlement_economic_v1_internal"
_APPEND = "_append_shadow_projection_receipt_v1_internal"
_PLANNER = "_economic_plan_authority_v1_internal"
_SYSTEM_AUTH = "_stage_o15_assert_system_v1"
_EFFECT = "_normal_settlement_effect_v1_internal"
_EVENT = "_normal_settlement_append_event_v2_internal"
_LEDGER = "_post_ledger_transaction_v1_internal"
_PROTECTED_ARGUMENTS = {
    _O15: "uuid,uuid",
    _APPEND: "uuid,uuid,bigint,text,uuid,character,text,bytea,timestamptz",
    _PLANNER: "dayu_platform.shadow_portfolios,character,text,bytea,timestamptz",
    _SYSTEM_AUTH: "uuid",
    _EFFECT: (
        "dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,"
        "dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,"
        "dayu_platform.shadow_portfolios,timestamptz,integer,dayu_platform.execution_effect_bundles,"
        "dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],"
        "dayu_platform.shadow_projection_receipts,dayu_platform.shadow_position_lots,"
        "dayu_platform.unit_arm_continuation_checkpoints,bytea"
    ),
    _EVENT: (
        "dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligations,"
        "dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_heads,"
        "dayu_platform.execution_effect_bundles,text,timestamptz"
    ),
    _LEDGER: "dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[]",
}
_PROTECTED_RESULTS = {
    _O15: ("record", True), _EFFECT: ("record", True), _EVENT: ("record", True),
    _APPEND: ("dayu_platform.shadow_projection_receipts", False),
    _PLANNER: ("dayu_platform.shadow_projection_receipts", False),
    _SYSTEM_AUTH: ("void", False),
    _LEDGER: ("dayu_platform.shadow_ledger_transactions[]", False),
}
_NATIVE_PROCONFIG = ("search_path=pg_catalog, dayu_platform", "row_security=on", "TimeZone=UTC")
_AUTH_PROCONFIG = ("search_path=pg_catalog, dayu_platform, pg_temp", "row_security=on")
_Q09_ASSETS = (
    ("q09/function.sql", "a10382e8bc913905834456e964c95e691e7c93c5cc7460aa981716e5de7a50b1"),
    ("q09/install.sql", "5903ba76ccacc4d73dfa86da6d7ca21d23fab39aa7e2840ba8d1ec5511946872"),
)
_O08_ASSETS = (
    ("staged-o08-genesis-origin.sql", "caeb8d67339766f33104edff3f465fa6a4e63f99959e89b9c61dc3b6366f890d"),
    ("staged-o08-policy-source.sql", "110ef7b04d7ed22bdd9fea12fca559a6e7c90e6e3f1d867ce54e59cdf3f83465"),
    ("staged-o08-policy-seal.sql", "0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60"),
)
_C13_ASSETS = (
    ("q03_q06/q03-q06.sql", "33a857b90f8eeba197e817b46c7ba815884331d0916256ce097f1305d5803a4e"),
    ("q11_q12_q14/phase.sql", "867bef14f122d5f0b4a64c3ae5c164c4012e31c53a7f0ec70709a1b0695e7975"),
    ("q13_storage/q013_storage.sql", "5288537748d51fb3d0994897f9ac42106b400dbd2cec300f53fa0a58db224d4b"),
    ("q02_q08_chain/q07.sql", "00ffc305794840d4d7a61ee14b7c94d2ca7f973f6e2804465400765b445b3e40"),
    ("q02_q08_chain/q08.sql", "cf0d3c63d0a0974b229b5c487b9590cf639a5ab10e4c5e1a24bcc2756365431d"),
)
_Q02 = ("q02_q08_chain/q02.sql", "88542995393b01315581fa4c4456cd9576c2ac507825c46913c6635718a49734")
_O02 = ("staged-o02-o08-publication.sql", "333511b7b78ce5a2ffce3864cdf4055ea7bb25167c2aabc2e4abc9f94f3aea6d")
_ENABLE_Q02 = "ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER tr_q002_storage_v1;"
_ENABLE_EVIDENCE = """
ALTER TABLE dayu_platform.quant_evidence_bundles ENABLE ALWAYS TRIGGER tr_q007_storage_v1;
ALTER TABLE dayu_platform.quant_evidence_bundle_items ENABLE ALWAYS TRIGGER tr_q008_parent_phase_v1;
ALTER TABLE dayu_platform.quant_evidence_bundle_items ENABLE ALWAYS TRIGGER tr_q008_storage_v1;
"""
_SQL_BODY = pattern(
    r'^CREATE FUNCTION "?([a-z_0-9]+)"?\."?([a-z_0-9]+)"?\(.*?\bAS (\$[a-z_0-9]*\$)(.*?)\3;',
    DOTALL | MULTILINE,
)
_TRIGGER_SOURCE = pattern(r'^CREATE (?:CONSTRAINT )?TRIGGER "?([a-z_0-9]+)"?', MULTILINE)
_TARGET = text("""
    SELECT pg_catalog.current_database(),current_setting('server_version_num'),session_user::text,current_user::text,
           current_setting('session_replication_role'),current_setting('transaction_isolation'),
           current_setting('transaction_read_only'),current_setting('role'),pg_my_temp_schema(),
           (SELECT r.rolsuper FROM pg_roles r WHERE r.rolname=session_user),
           NOT EXISTS (SELECT FROM pg_database d
             WHERE d.datname NOT IN (current_database(),'postgres','template0','template1'))
""")
_PROTECTED = text("""
    SELECT p.proname::text,p.oid,pg_catalog.to_jsonb(p)::text,p.prosrc,pg_get_userbyid(p.proowner),p.prosecdef,
           ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
                 WHERE a.privilege_type='EXECUTE' AND a.grantee<>p.proowner ORDER BY a.grantee),
           p.oid=to_regprocedure(e.signature),p.provolatile::text,p.proconfig,p.prorettype::regtype::text,p.proretset,
           p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
           AND p.prokind='f' AND p.proparallel='u' AND NOT (p.proisstrict OR p.proleakproof)
           AND p.pronargdefaults=0 AND p.provariadic=0 AND p.prosupport=0
    FROM unnest(CAST(:names AS text[]),CAST(:signatures AS text[])) AS e(name,signature)
    JOIN pg_catalog.pg_proc p ON p.pronamespace='dayu_platform'::regnamespace AND p.proname::text=e.name
    ORDER BY p.proname,p.oid
""")
_NEW_OBJECTS = text("""
    SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname::text=ANY(:new_schemas))
        OR EXISTS (SELECT FROM pg_roles WHERE rolname::text=ANY(:roles))
        OR EXISTS (SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                   WHERE (n.nspname::text || '.' || p.proname::text)=ANY(:functions))
        OR EXISTS (SELECT FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
                   JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname::text=ANY(:schemas) AND t.tgname::text=ANY(:triggers))
""")
_FUNCTIONS = text("""
    SELECT n.nspname::text,p.proname::text,encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE (n.nspname::text || '.' || p.proname::text)=ANY(:functions)
""")
_TRIGGERS = text("""
    SELECT t.tgname::text,t.tgenabled::text,t.tgisinternal
    FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname::text=ANY(:schemas) AND t.tgname::text=ANY(:triggers)
""")
_MARKER = text("SELECT pg_catalog.obj_description(pg_catalog.to_regnamespace('dayu_o08_stage'),'pg_namespace')")
_F0_PARENT_LOCK = """
    LOCK TABLE dayu_platform.organizations,dayu_platform.job_runs,dayu_platform.job_attempts,dayu_platform.job_leases
    IN ACCESS SHARE MODE
"""
_PREDECESSOR_RELS = (
    "quant_artifacts", "quant_data_snapshots", "quant_market_event_snapshots", "quant_input_snapshots",
    "quant_valuation_snapshots", "quant_evidence_bundles", "quant_evidence_bundle_items", "quant_policy_snapshots",
    "quant_experiments", "quant_experiment_units", "quant_decision_batches", "quant_decision_slots",
)
_BASE_TENANT_EXPR = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = tenant_id)"
_Q02_ADDED_POLICIES = frozenset((
    "o08_genesis_owner_insert_v1", "o08_genesis_owner_insert_boundary_v1",
    "o08_genesis_owner_update_v1", "o08_genesis_owner_update_boundary_v1",
    "o02_o08_q02_writer_select_v1", "o02_o08_q02_writer_insert_v1", "o02_o08_q02_writer_update_v1",
))
_BASE_TABLE_READ = {
    ("dayu_platform_app", "SELECT"), ("dayu_platform_audit", "SELECT"),
}
_COLUMN_OWNER = "dayu_platform_function_owner"
_BASE_COLUMN_SELECT = {
    "quant_artifacts", "quant_experiments", "quant_experiment_units", "quant_decision_slots",
}
_ADDED_COLUMN_SELECT = {"quant_evidence_bundles", "quant_decision_batches"}
_Q02_WRITER = "dayu_o02_o08_artifact_writer"
_PHASE_COLUMNS = frozenset(("state", "row_version", "sealed_at"))
_REL_AUTHORIZATION = text("""
    SELECT c.relname::text,c.relkind::text,c.relpersistence::text,c.relrowsecurity,c.relforcerowsecurity,
           pg_get_userbyid(c.relowner),ARRAY(SELECT p.polname::text FROM pg_policy p
               WHERE p.polrelid=c.oid ORDER BY p.polname),
           EXISTS (SELECT FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='tenant_isolation'
                     AND p.polpermissive AND p.polcmd='*'
                     AND cardinality(p.polroles)=2 AND p.polroles @>
                         ARRAY['dayu_platform_app'::regrole::oid,'dayu_platform_function_owner'::regrole::oid]
                     AND pg_get_expr(p.polqual,c.oid)=:expr AND pg_get_expr(p.polwithcheck,c.oid)=:expr),
           COALESCE((SELECT jsonb_agg(jsonb_build_array(
               pg_get_userbyid(x.grantee),x.privilege_type,x.grantor=c.relowner,x.is_grantable))
               FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) x
               WHERE x.grantee<>c.relowner),'[]'::jsonb),
           COALESCE((SELECT jsonb_agg(jsonb_build_array(
               a.attname::text,pg_get_userbyid(x.grantee),x.privilege_type,x.grantor=c.relowner,x.is_grantable))
               FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) x
               WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped AND x.grantee<>c.relowner),'[]'::jsonb)
    FROM pg_class c WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:tables)
""")

_CATALOG = text("""
    WITH ns AS (
        SELECT n.* FROM pg_namespace n WHERE nspname::text=ANY(:schemas)
    ), rel AS (
        SELECT c.* FROM pg_class c JOIN ns n ON n.oid=c.relnamespace
    ), objects(kind, definition) AS (
        SELECT 'schema',to_jsonb(n) FROM ns n
        UNION ALL SELECT 'function',to_jsonb(p) FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace
        UNION ALL SELECT 'relation',jsonb_build_array(
            c.oid,c.relname,c.relnamespace,c.reltype,c.reloftype,c.relowner,c.relam,c.relpersistence,c.relkind,
            c.relnatts,c.relchecks,c.relrowsecurity,c.relforcerowsecurity,c.relreplident,c.relispartition,
            c.relacl,c.reloptions
        ) FROM rel c
        UNION ALL SELECT 'column',to_jsonb(a) FROM pg_attribute a JOIN rel c ON c.oid=a.attrelid
            WHERE a.attnum > 0
        UNION ALL SELECT 'default',to_jsonb(a) FROM pg_attrdef a JOIN rel c ON c.oid=a.adrelid
        UNION ALL SELECT 'type',to_jsonb(t) FROM pg_type t JOIN ns n ON n.oid=t.typnamespace
        UNION ALL SELECT 'policy',to_jsonb(p) FROM pg_policy p JOIN rel c ON c.oid=p.polrelid
        UNION ALL SELECT 'trigger',to_jsonb(t) FROM pg_trigger t JOIN rel c ON c.oid=t.tgrelid
        UNION ALL SELECT 'constraint',to_jsonb(k) FROM pg_constraint k JOIN ns n ON n.oid=k.connamespace
        UNION ALL SELECT 'index',to_jsonb(i) FROM pg_index i JOIN rel c ON c.oid=i.indrelid
        UNION ALL SELECT 'principal',jsonb_build_array(r.oid,r.rolname,r.rolsuper,r.rolinherit,r.rolcreaterole,
            r.rolcreatedb,r.rolcanlogin,r.rolreplication,r.rolbypassrls)
        FROM pg_roles r WHERE r.rolname::text=ANY(:roles)
    )
    SELECT encode(sha256(convert_to(
        string_agg(kind || ':' || definition::text,chr(10) ORDER BY kind COLLATE "C",definition::text COLLATE "C"),
        'UTF8'
    )),'hex') FROM objects
""")
_ROLE_SHAPE = text("""
    SELECT rolname::text FROM pg_roles WHERE rolname::text=ANY(:roles)
      AND NOT (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolcanlogin OR rolreplication OR rolbypassrls)
""")
_ROLE_MEMBERSHIP = text("""
    SELECT EXISTS (
        SELECT FROM pg_auth_members m
        JOIN pg_roles source ON source.oid=m.roleid JOIN pg_roles target ON target.oid=m.member
        WHERE source.rolname::text=ANY(:private_roles) OR target.rolname::text=ANY(:roles)
          OR (m.admin_option AND source.rolname::text=ANY(:roles))
    )
""")
_REQUIRED_TABLES = text("""
    SELECT n.nspname::text,c.relname::text FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname::text=ANY(:schemas) AND c.relname::text=ANY(:tables) AND c.relkind='r'
      AND c.relrowsecurity AND c.relforcerowsecurity
""")
_APPROVAL_TABLES = frozenset((
    ("dayu_o08_stage", "genesis_origin_v1"), ("dayu_o08_policy_source", "approvals_v1"),
    ("dayu_o08_policy_source", "seal_receipts_v1"), ("dayu_o08_policy_source", "publication_intakes_v1"),
    ("dayu_o08_policy_source", "publication_receipts_v1"),
))
_FULL34_BODY_SHA256 = "9e53703a5ca8fc1a33a73136580ca55a91dd4a9e2d0b9675687e5f376d6e09c4"
_ALWAYS_TRIGGERS = frozenset((
    "tr_q002_storage_v1", "tr_q007_storage_v1", "tr_q008_parent_phase_v1", "tr_q008_storage_v1",
))


@dataclass(frozen=True, slots=True)
class _Plan:
    """固定发布 SQL、完整有序 SHA 和由源生成的新增目录边界。"""

    genesis: Genesis8Plan
    tail: tuple[str, ...]
    digest: str
    functions: dict[tuple[str, str], str]
    triggers: frozenset[str]

    def names(self) -> dict[str, list[str]]:
        """返回校验使用的固定 schema、角色、function 和 trigger 名。"""
        return {
            "new_schemas": list(_NEW_SCHEMAS), "schemas": list(_SCHEMAS), "roles": list(_NEW_ROLES),
            "functions": sorted(f"{schema}.{name}" for schema, name in self.functions), "triggers": sorted(self.triggers),
        }


def _load_plan(archive_root: Path) -> _Plan:
    """从既有原 53 项和实际 SHA 固定资产读取并编制全部安装语句。"""
    if _bundle_sha256(_load_bundle(archive_root)) != _RESEARCH_SHA256:
        raise ShadowResearchInstallError("原研究安装源摘要失配")
    genesis = load_genesis8_plan(archive_root)
    q09 = tuple(_read_sql(_GUARDS / path, digest) for path, digest in _Q09_ASSETS)
    origin, policy, seal = (_read_sql(_STAGED / path, digest) for path, digest in _O08_ASSETS)
    if origin.count(_ORIGIN_PIN) != 1:
        raise ShadowResearchInstallError("原 O08 Genesis 保留身份失配")
    q02, o02 = _read_sql(_GUARDS / _Q02[0], _Q02[1]), _read_sql(_STAGED / _O02[0], _O02[1])
    c13 = tuple(_read_sql(_GUARDS / path, digest) for path, digest in _C13_ASSETS)
    tail = (
        *q09, origin.replace(_ORIGIN_PIN, GENESIS_VERIFY_SHA256), policy, seal, q02, _ENABLE_Q02, o02,
        *c13, _ENABLE_EVIDENCE,
    )
    scripts = (*genesis.statements(), *tail)
    bodies = [(schema, name, sha256(body.encode()).hexdigest())
              for script in scripts for schema, name, _, body in _SQL_BODY.findall(script)]
    functions = {(schema, name): digest for schema, name, digest in bodies}
    triggers = frozenset(name for script in scripts for name in _TRIGGER_SOURCE.findall(script))
    if len(bodies) != len(functions) or not functions or not _ALWAYS_TRIGGERS <= triggers:
        raise ShadowResearchInstallError("前置安装源目录不闭合")
    # O02 原装配通过 PostgreSQL format(%L) 从已冻结的 O08 核验器生成这个私有变体。
    source, = (body for _, name, _, body in _SQL_BODY.findall(policy) if name == "_read_staged_o08_policy_source_v1")
    original, adapted = (o02.split(f"${tag}$", 2)[1] for tag in ("lookup", "bind"))
    if source.count(original) != 1:
        raise ShadowResearchInstallError("O02 已验派生替换边界不符")
    functions["dayu_platform", "_check_staged_o08_full34_v1"] = _FULL34_BODY_SHA256
    functions["dayu_o08_policy_source", "_verify_published_sources_v1"] = sha256(
        source.replace(original, adapted).encode(),
    ).hexdigest()
    return _Plan(genesis, tail, _bundle_sha256(scripts), functions, triggers)


def _read_protected(conn: Connection) -> tuple[tuple[Row, ...], tuple[Row, ...], tuple[tuple[str, int, int], ...]]:
    """核对原投入链、原 O44/O15 和父行锁，保留物理前像用于提交前比较。"""
    _verify_protected_routines(conn)
    _verify_roles(conn, installed=False)
    f0 = read_f0_parent_lock_only_identities(conn)
    globals_ = read_genesis8_globals(conn)
    names = tuple(_PROTECTED_BODIES)
    rows = tuple(conn.execute(_PROTECTED, {
        "names": list(names), "signatures": [f"dayu_platform.{name}({_PROTECTED_ARGUMENTS[name]})" for name in names],
    }))
    if len(rows) != len(names) or {row[0] for row in rows} != set(names):
        raise ShadowResearchInstallError("原 O15/O44 安装目录不符")
    for name, _, _, body, owner, definer, acl, signature, volatility, cfg, returns, retset, shape in rows:
        if sha256(body.encode()).hexdigest() != _PROTECTED_BODIES[name]:
            raise ShadowResearchInstallError("原 O15/O44 例程正文不符")
        if owner != "dayu_platform_function_owner" or acl or definer == (name == _SYSTEM_AUTH):
            raise ShadowResearchInstallError("原 O15/O44 例程权属不符")
        expected_config = _AUTH_PROCONFIG if name == _SYSTEM_AUTH else _NATIVE_PROCONFIG
        expected_volatility = {_SYSTEM_AUTH: "s", _PLANNER: "i"}.get(name, "v")
        if not signature or not shape or volatility != expected_volatility or tuple(cfg or ()) != expected_config or (
            returns, retset,
        ) != _PROTECTED_RESULTS[name]:
            raise ShadowResearchInstallError("原 O15/O44 例程签名或执行属性不符")
        if name == _O15 and not (
            0 <= body.find("lr:=dayu_platform._append_shadow_projection_receipt_v1_internal(")
            < body.find("UPDATE dayu_platform.shadow_portfolios")
        ):
            raise ShadowResearchInstallError("原 O15 写入顺序不符")
    return rows, globals_, f0


def _verify_roles(conn: Connection, *, installed: bool) -> None:
    """核心及前置组角色不得越过原权限，保留原独立登录的授权方向。"""
    roles = [*_CORE_ROLES, *(_NEW_ROLES if installed else ())]
    if set(conn.execute(_ROLE_SHAPE, {"roles": roles}).scalars()) != set(roles) or conn.execute(_ROLE_MEMBERSHIP, {
        "roles": roles, "private_roles": list(_PRIVATE_ROLES),
    }).scalar_one() is not False:
        raise ShadowResearchInstallError("原安装角色或成员关系不符")


def _read_predecessor_relations(conn: Connection) -> tuple[tuple, ...]:
    """读取固定的原前驱关系、策略和列授予。"""
    return tuple(tuple(row) for row in conn.execute(
        _REL_AUTHORIZATION, {"tables": list(_PREDECESSOR_RELS), "expr": _BASE_TENANT_EXPR},
    ))


def _verify_predecessor_relation_rows(rows: tuple[tuple, ...], *, installed: bool) -> None:
    """核固定前驱关系视图的原 FORCE RLS 及有效写授权边界。"""
    if {row[0] for row in rows} != set(_PREDECESSOR_RELS):
        raise ShadowResearchInstallError("原 Q02–Q14 前驱关系缺失")
    for name, kind, persistence, enabled, force, owner, policies, tenant, table_acl, column_acl in rows:
        expected_policies = {"tenant_isolation"}
        expected_acl = set(_BASE_TABLE_READ)
        if name in ("quant_experiment_units", "quant_evidence_bundles", "quant_evidence_bundle_items"):
            expected_acl.add((_COLUMN_OWNER, "SELECT"))
        if installed and name == "quant_artifacts":
            expected_policies.update(_Q02_ADDED_POLICIES)
            expected_acl.add((_Q02_WRITER, "SELECT"))
        if installed and name == "quant_policy_snapshots":
            expected_acl.update(((_COLUMN_OWNER, "SELECT"), (_COLUMN_OWNER, "INSERT")))
        if (kind, persistence, enabled, force, owner, tenant) != ("r", "p", True, True, "postgres", True) or (
            set(policies) != expected_policies
        ):
            raise ShadowResearchInstallError("原 Q02–Q14 租户策略或关系属性不符")
        if {(role, access) for role, access, _, _ in table_acl} != expected_acl or any(
            not original_grant or grantable for _, _, original_grant, grantable in table_acl
        ):
            raise ShadowResearchInstallError("原 Q02–Q14 关系权限不符")
        allowed_select = name in _BASE_COLUMN_SELECT or (installed and name in _ADDED_COLUMN_SELECT)
        updates: set[str] = {"unit_id"} if name == "quant_experiment_units" else set()
        if installed:
            if name in ("quant_artifacts", "quant_policy_snapshots"):
                updates.update(_PHASE_COLUMNS)
            elif name in ("quant_evidence_bundles", "quant_experiments", "quant_experiment_units"):
                updates.add("row_version")
            elif name == "quant_decision_batches":
                updates.add("input_row_version")
        for column, role, access, original_grant, grantable in column_acl:
            own_write = (access == "UPDATE" and column in updates) or (
                installed and name == "quant_artifacts" and access == "INSERT"
            )
            publisher = installed and name == "quant_artifacts" and role == _Q02_WRITER and own_write
            function_owner = role == _COLUMN_OWNER and (own_write or (access == "SELECT" and allowed_select))
            if not original_grant or grantable or not (publisher or function_owner):
                raise ShadowResearchInstallError("原 Q02–Q14 列权限不符")
        if name == "quant_policy_snapshots" and {tuple(entry[:3]) for entry in column_acl} != (
            {(column, _COLUMN_OWNER, "UPDATE") for column in _PHASE_COLUMNS} if installed else set()
        ):
            raise ShadowResearchInstallError("原 Q09 核定列更新权限不符")


def _verify_predecessor_relations(conn: Connection, *, installed: bool) -> None:
    """使用同根物理快照执行原 P1 关系验收。"""
    _verify_predecessor_relation_rows(_read_predecessor_relations(conn), installed=installed)


def _verify_installed(conn: Connection, plan: _Plan) -> str:
    """从可信源重验新增定义、原 Genesis 权限和当前持久目录摘要。"""
    verify_genesis8_installation(conn, plan.genesis)
    names = plan.names()
    rows = tuple(conn.execute(_FUNCTIONS, names))
    actual = {(schema, name): digest for schema, name, digest in rows}
    if len(actual) != len(rows) or actual != plan.functions:
        raise ShadowResearchInstallError("已安装前置例程未匹配原输入")
    triggers = tuple(conn.execute(_TRIGGERS, names))
    if len(triggers) != len(plan.triggers) or {row[0] for row in triggers} != plan.triggers or any(
        internal or enabled not in ("O", "A") or (name in _ALWAYS_TRIGGERS and enabled != "A")
        for name, enabled, internal in triggers
    ):
        raise ShadowResearchInstallError("已安装前置触发器未匹配原输入")
    _verify_roles(conn, installed=True)
    if set(conn.execute(_REQUIRED_TABLES, {
        "schemas": list(_NEW_SCHEMAS), "tables": sorted({name for _, name in _APPROVAL_TABLES}),
    })) != _APPROVAL_TABLES:
        raise ShadowResearchInstallError("已安装前置 RLS 目录未匹配原输入")
    digest = conn.execute(_CATALOG, {**names, "roles": [*_CORE_ROLES, *_NEW_ROLES]}).scalar_one()
    if not isinstance(digest, str) or len(digest) != _SHA_LENGTH:
        raise ShadowResearchInstallError("无法证明已安装前置目录")
    return digest


def _configure_transaction(conn: Connection, database: str, *, reentry: bool) -> None:
    """只承认明确专用 PostgreSQL、原安装角色和固定事务状态。"""
    conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, " + ("READ ONLY" if reentry else "READ WRITE"))
    conn.exec_driver_sql("SET LOCAL search_path=pg_catalog")
    conn.exec_driver_sql("SET LOCAL row_security=on")
    conn.exec_driver_sql("SET LOCAL timezone='UTC'")
    if conn.execute(_TARGET).one() != (
        database, _SERVER_VERSION, "postgres", "postgres", "origin", "read committed",
        "on" if reentry else "off", "none", 0, True, True,
    ):
        raise ShadowResearchInstallError("目标必须是专用 PostgreSQL 16.14 及原安装登录")


def install_shadow_o16_prerequisites(engine: Engine, database: str, archive_root: Path) -> str:
    """共装固定前置或只读验收同版；成功返回实际有序安装 SHA-256。"""
    if not database or database in _SYSTEM_DATABASES or engine.url.database != database or engine.url.drivername != _DRIVER:
        raise ShadowResearchInstallError("显式目标库与专用 PostgreSQL 安装 DSN 不一致")
    plan = _load_plan(archive_root)
    with engine.connect() as observer:
        reentry = observer.execute(_MARKER).scalar_one() is not None
    with engine.begin() as conn:
        _configure_transaction(conn, database, reentry=reentry)
        witness = acquire_migration_lock(conn)
        conn.exec_driver_sql(_F0_PARENT_LOCK)
        relations = ",".join(f"dayu_platform.{name}" for name in _PREDECESSOR_RELS)
        conn.exec_driver_sql(f"LOCK TABLE {relations} IN ACCESS SHARE MODE")
        original = _read_protected(conn)
        marker = conn.execute(_MARKER).scalar_one()
        if not reentry:
            if marker is not None or conn.execute(_NEW_OBJECTS, plan.names()).scalar_one() is not False:
                raise ShadowResearchInstallError("检测到未完整验收的前置目录")
            _verify_predecessor_relations(conn, installed=False)
            install_genesis8(conn, plan.genesis)
            for sql in plan.tail:
                conn.exec_driver_sql(sql, execution_options=_NO_PARAMETERS)
        digest = _verify_installed(conn, plan)
        _verify_predecessor_relations(conn, installed=True)
        if _read_protected(conn) != original:
            raise ShadowResearchInstallError("原研究/O15/O44 前驱目录发生漂移")
        receipt = f"{_MARKER_PREFIX}:{plan.digest}:{digest}"
        if reentry:
            if marker != receipt:
                raise ShadowResearchInstallError("已安装前置目录摘要漂移")
        else:
            # 摘要由可信输入及实际目录生成，不接受调用者提供 SQL 或标记。
            conn.exec_driver_sql(f"COMMENT ON SCHEMA dayu_o08_stage IS '{receipt}'")
            if conn.execute(_MARKER).scalar_one() != receipt:
                raise ShadowResearchInstallError("缺少已安装目录标记回读")
        assert_migration_lock(conn, witness)
    return plan.digest


def main() -> int:
    """从环境获取专用 DSN，退出时只报告固定结果及可公开的安装摘要。"""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, help="明确专用 PostgreSQL 数据库名")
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
            digest = install_shadow_o16_prerequisites(engine, database, archive_root)
        finally:
            engine.dispose()
    except ShadowResearchInstallError as error:
        print(error, file=stderr)
        return 2
    except (OSError, ValueError, KeyError, SQLAlchemyError, PlatformMigrationAdmissionError):
        print("O16 前置安装或验证失败", file=stderr)
        return 2
    print(f"SHADOW_O16_PREREQUISITES_INSTALLED {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
