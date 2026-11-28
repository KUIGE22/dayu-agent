"""装配专用合成 Q0 owner，批准并发布原 PostgreSQL 成交配置。"""

from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from os import environ
from pathlib import Path
from re import fullmatch
from sys import stderr
from typing import NoReturn, Protocol, TypeAlias, cast
from uuid import UUID

from psycopg.sql import Identifier
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import Row, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import (
    _probe,
    acquire_migration_lock,
    assert_migration_lock,
    require_idle_migration_connection,
)
from utils import install_shadow_o16_cohort as r21
from utils import install_shadow_o16_prerequisites as p1
from utils import shadow_o16_catalog as runtime_catalog
from utils.install_shadow_research_staging import (
    _DRIVER,
    _NO_PARAMETERS,
    _STAGED,
    _SYSTEM_DATABASES,
    ShadowResearchInstallError,
    _bundle_sha256,
    _read_sql,
)

_OWNER_DSN = "DAYU_SHADOW_O16_Q0_OWNER_DSN"
_PUBLISH_DSN = "DAYU_SHADOW_O16_Q0_PUBLISH_DSN"
# 同原 P10A xact 锁键。会话锁必须先于审批 RR 快照获得。
_APPROVAL_FENCE = "SELECT pg_catalog.pg_try_advisory_lock(1145133397::integer,1296648018::integer)"
_PREFIX = "DAYU_SHADOW_Q0_FILL_OWNER_V1"
_PUBLISHER = "dayu_shadow_fill_publisher"
_WRITER = "dayu_shadow_fill_artifact_writer"
_OWNER = "dayu_platform_function_owner"
_CONFIG_SCHEMA = "investment.shadow-fill-simulation-config"
_RECEIPT_SCHEMA = "investment.shadow-fill-simulation-config-receipt"
_PROFILE_SHA = "474582eca928ed78ba882bf0fdc947686d62616e0740aad7a8d6a5e9e1e55b2f"
_PROFILE = b'{"approval_relation":"dayu_fill_source.release_approvals_v1","config_reader_sql_sha256":"2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485","config_schema_name":"investment.shadow-fill-simulation-config","config_schema_version":1,"deployment_sql_sha256":"e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989","owner_role":"dayu_platform_function_owner","producer_body_sha256":"7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517","profile_name":"SHADOW_FILL_CONFIG_V1","profile_version":1,"publish_function":"dayu_shadow_execution.publish_shadow_fill_config_v1(uuid,uuid,bigint,bytea)","publish_sql_sha256":"e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c","publisher_role":"dayu_shadow_fill_publisher","receipt_schema_name":"investment.shadow-fill-simulation-config-receipt","receipt_schema_version":1,"release_sql_sha256":"b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3"}'
_BODY_SHA = "7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517"
_MIXED_BODY_SHA = "8af1d32e73c1feef371aa8e49339bdcef4b71ad6949debc71d5cdfb85476bd16"
_MIXED_PROFILE_SHA = "5421d0403d3be91ea665165d54f68809403468f43c4d081f90131dac3acafb8c"
_MIXED_PROFILE_BYTES_SHA = "1f738a6c52a53bbd904835b1f685fb0afc5912dbc39e384c23b6555b32806927"
_MIXED_PROFILE_FILE = (
    _STAGED.parents[1] / "reviews" / "shadow-o16-cohort-20261120" / "o16-d2-a2-mixed-issuer-profile-v2.canonical.json"
)
_SELL_BODY_SHA = "c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2"
_SELL_PROFILE_SHA = "a657f3b4e2eb8ea042a194385c0ead551fb485cf23f505f70ee3686e046b5785"
_SELL_PROFILE_BYTES_SHA = "9eb05ce200df374aa7a4cdf372f36a7b06b071414a5873e3829a04f2129d2223"
_SELL_PROFILE_FILE = _MIXED_PROFILE_FILE.with_name("o16-d2-sell-issuer-profile-v1.canonical.json")
_D2_BODY_SHAS = (_MIXED_BODY_SHA, _SELL_BODY_SHA)
_ISSUER_PROFILE_DOMAIN = b"DAYU_SHADOW_FILL_ISSUER_PROFILE_V1\0"
_MIXED_CLOSURE_DOMAIN = b"DAYU_SHADOW_FILL_MIXED_CLOSURE_V1\0"
_COHORT_KEYS = frozenset((
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
    "decision_batch_id", "decision_batch_version", "decision_batch_sha256",
))
_COHORT_POLICY_KEYS = _COHORT_KEYS | {"policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256"}
_SourcePlan: TypeAlias = dict[bytes, tuple[dict[str, JsonValue], str]]
_ApprovalParameter: TypeAlias = UUID | str | int
_ORDERED_SHA = "7cc161b9e25a663c38fa26292c88b6ff62d5182fa1e5a5978bc6a678e06f1944"
_ASSETS = (
    ("buy-source-population.sql", "ac83c161c6ff94ef7d3101204e793321bb3c584eab34aa6f741bbcdbecc584e8"),
    ("post-lock-buy-preflight.sql", "4c15d313c535a823e1d6b2ed6bbebf9c37ccc194b2788d46f2de65acd048245d"),
    ("buy-market-reference.sql", "0b0540dd838a6921e0bb7ef0d4fce8681790ac799b23286bfb022eed57af29dc"),
    ("shadow-fill-config-source.sql", "2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485"),
    ("shadow-fill-config-release.sql", "b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3"),
    ("shadow-fill-config-binding.sql", "0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1"),
    ("shadow-fill-config-publisher.sql", "e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c"),
    ("shadow-fill-config-request-hooks.sql", "3745c9aa84de5c67ccb23ec4384f9747c090233d53b462096c784ba1373a2a52"),
    ("shadow-fill-source-approvals.sql", "969f43d312cecdb2c18e2989f6024bab273b8788a25c0424e267292b118267dd"),
    ("shadow-fill-tradability-source.sql", "6311a1d228faddd24778780a6618a5980334f3d2a4a3e1c54084bebf6b7781ac"),
    ("shadow-fill-market-source.sql", "d187502c0f168619e60d4185d38149612722bda187d3bb6d7b01250d64a3b235"),
    ("shadow-fill-source-selection.sql", "a2609c282e529d7b989a2a417d4cba69a9d1edfe407ddfa18af5c980b749f67f"),
)
_SIGNATURES = (
    "dayu_shadow_execution.lookup_request_v1(uuid,uuid,uuid,bigint,character,bytea)",
    "dayu_shadow_execution.issue_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)",
    "dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)",
)
_BEFORE = (
    "8f6db31cf0107d3961240a40f98881c728e0f29c08e3c6b111ce122715970e3b",
    "4e5c227141f29d560226b2674d4fedc43c777329e08deb67a1750d79138031d4",
    "c2048607910cb84dd8704ed2ffd2ea876ef260b738ce2c10ebddbcd37967cee6",
)
_PREFLIGHT_SHA = "220f4fe65d63a4181e7c0a1006296f4a210c40241e5e255f55bbd41f7c737604"
_AFTER = (
    "adbb945140dff5ca5fd9fd67d0b2e0aeba8752782b4232f3cad7b17b9707f745",
    "4baa4c79258eba347734b77fb68df83f81141232069ba493022afb203927f8d1",
    "7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921",
)
_SCHEMAS = ("dayu_fill_control", "dayu_fill_source")
_CATALOG_SCHEMAS = (*p1._SCHEMAS, r21._SCHEMA, *_SCHEMAS)
_MARKER = text("SELECT obj_description(to_regnamespace('dayu_fill_control'),'pg_namespace')")
_REQUESTS = "dayu_shadow_execution.shadow_execution_requests"
_ACTIVE = text("SELECT status='active' FROM dayu_platform.organizations WHERE id=:tenant")
_HAS_MIXED_STAGE = text("""
    SELECT to_regclass('dayu_shadow_o16.d2_installations_v1') IS NOT NULL
        OR to_regclass('dayu_fill_source.mixed_closure_receipts_v1') IS NOT NULL
        OR to_regprocedure('dayu_shadow_o16._guard_d2_fill_config_v1()') IS NOT NULL
""")
_SCHEMA_DEFAULT_ACL = text("""
    SELECT NOT EXISTS (
        SELECT FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) a
        WHERE d.defaclrole='postgres'::regrole AND d.defaclobjtype='n'
          AND (a.grantee<>d.defaclrole OR a.grantor<>d.defaclrole)
    )
""")
_ROLE = text("""
    SELECT r.oid,r.rolname::text FROM pg_roles r
    WHERE r.rolname::text=:login AND r.rolcanlogin AND NOT r.rolinherit
      AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
      AND NOT EXISTS (SELECT FROM pg_auth_members WHERE roleid=r.oid)
""")
_MEMBERS = text("""
    SELECT g.rolname::text,m.member,m.inherit_option,m.set_option,m.admin_option,pg_get_userbyid(m.grantor)
    FROM pg_auth_members m JOIN pg_roles g ON g.oid=m.roleid JOIN pg_roles r ON r.oid=m.member
    WHERE g.rolname::text=ANY(:groups) OR r.rolname::text=ANY(:groups) OR m.member=:oid
""")
_GROUP = text("""
    SELECT r.rolname::text FROM pg_roles r
    WHERE r.rolname::text=ANY(:groups) AND r.rolconnlimit=-1 AND r.rolvaliduntil IS NULL
      AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
""")
_PARTIAL = text("""
    SELECT EXISTS(SELECT FROM pg_namespace WHERE nspname::text=ANY(:schemas))
        OR EXISTS(SELECT FROM pg_roles WHERE rolname::text=ANY(:groups))
        OR EXISTS(SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                  WHERE concat(n.nspname,'.',p.proname)=ANY(:routines))
        OR EXISTS(SELECT FROM pg_trigger WHERE tgrelid='dayu_shadow_execution.shadow_execution_requests'::regclass
                  AND tgname='bind_fill_request_config_v1')
""")
_HOOKS = text("""
    SELECT p.oid,p.prosrc,to_jsonb(p)-'prosrc',pg_get_userbyid(p.proowner),
           p.prosecdef AND p.provolatile='v' AND p.proparallel='u' AND NOT (p.proisstrict OR p.proleakproof)
           AND p.pronargdefaults=0 AND p.prokind='f' AND p.proconfig=ARRAY[
              'search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC'],
           p.prorettype::regtype::text,p.proretset,ARRAY(
               SELECT pg_get_userbyid(g.grantee) FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) g
               WHERE g.grantee<>p.proowner AND g.grantor=p.proowner AND NOT g.is_grantable AND g.privilege_type='EXECUTE'
           ), NOT EXISTS(
               SELECT FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) g
               WHERE g.grantee NOT IN (p.proowner,'dayu_platform_app'::regrole) OR g.grantor<>p.proowner
                  OR g.is_grantable OR g.privilege_type<>'EXECUTE')
    FROM unnest(CAST(:names AS text[])) WITH ORDINALITY AS n(signature,position)
    JOIN pg_proc p ON p.oid=to_regprocedure(n.signature) ORDER BY n.position
""")
_OLD_ROUTINES = text("""
    SELECT p.oid,to_jsonb(p)::text FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname::text=ANY(:schemas) AND p.oid NOT IN (
        SELECT to_regprocedure(x) FROM unnest(CAST(:excluded AS text[])) x)
      AND (CAST(:original AS oid[]) IS NULL OR p.oid=ANY(CAST(:original AS oid[])))
    ORDER BY p.oid
""")
_NEW_ROUTINES = text("""
    SELECT n.nspname::text,p.proname::text,encode(sha256(convert_to(p.prosrc,'UTF8')),'hex'),
        pg_get_userbyid(p.proowner),p.prokind='f' AND NOT p.proleakproof AND p.proconfig IS NOT NULL,
        ARRAY(SELECT pg_get_userbyid(g.grantee) FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) g
              WHERE g.grantee<>p.proowner AND g.privilege_type='EXECUTE'),
        NOT EXISTS(SELECT FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) g
                   WHERE g.grantee<>p.proowner AND (g.grantor<>p.proowner OR g.is_grantable))
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE concat(n.nspname,'.',p.proname)=ANY(:routines)
""")
_SCHEMA_ACL = text("""
    SELECT n.nspname::text,pg_get_userbyid(n.nspowner),COALESCE((SELECT jsonb_agg(jsonb_build_array(
        pg_get_userbyid(g.grantee),g.privilege_type,g.grantor=n.nspowner,g.is_grantable))
        FROM aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) g
        WHERE g.grantee<>n.nspowner),'[]'::jsonb)
    FROM pg_namespace n WHERE n.nspname::text=ANY(:schemas)
""")
_TABLES = text("""
    SELECT n.nspname::text,c.relname::text,c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity,
        pg_get_userbyid(c.relowner),ARRAY(SELECT p.polname::text FROM pg_policy p WHERE p.polrelid=c.oid),
        ARRAY(SELECT k.contype::text FROM pg_constraint k WHERE k.conrelid=c.oid),
        ARRAY(SELECT t.tgname::text FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal AND t.tgenabled='A'),
        COALESCE((SELECT jsonb_agg(jsonb_build_array(
            pg_get_userbyid(g.grantee),g.privilege_type,g.grantor=c.relowner,g.is_grantable))
          FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) g WHERE g.grantee<>c.relowner),'[]'::jsonb),
        COALESCE((SELECT jsonb_agg(jsonb_build_array(
            a.attname::text,pg_get_userbyid(g.grantee),g.privilege_type,g.grantor=c.relowner,g.is_grantable))
          FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) g
          WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped AND g.grantee<>c.relowner),'[]'::jsonb)
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname::text=ANY(:schemas) AND c.relkind IN ('r','p')
""")
_TRIGGER = text("""
    SELECT t.tgtype,t.tgenabled::text,t.tgfoid=to_regprocedure(:routine),t.tgisinternal,
           t.tgnargs,t.tgqual IS NULL,t.tgconstraint=0,
           p.prosecdef AND pg_get_userbyid(p.proowner)='dayu_platform_function_owner'
    FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
    WHERE t.tgrelid=to_regclass(:relation) AND t.tgname::text=:name
""")
_SCOPE = text("""
    SELECT pg_get_userbyid(r.oid),r.oid,current_user=session_user,current_setting('role',true),
           current_setting('server_version_num'),current_database(),current_setting('session_replication_role'),
           pg_my_temp_schema()
    FROM pg_roles r WHERE r.rolname=session_user
""")
_R21_COHORT = text("""
    SELECT b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
           b.decision_batch_version,b.decision_batch_sha256
    FROM dayu_platform.quant_decision_batches b
    WHERE b.tenant_id=:tenant AND b.input_state IN ('INPUT_COMPLETE','FROZEN') AND b.expected_unit_count>0
      AND b.expected_unit_count=(
         SELECT count(*) FROM dayu_platform.quant_experiment_units u
         JOIN dayu_platform.staged_r21_mark_approvals_v1 m USING
             (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256)
         JOIN dayu_platform.quant_input_snapshots i USING
             (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
              market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
         JOIN dayu_platform.staged_r21_reference_approvals_v1 a USING
             (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
         WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.decision_batch_id,
                u.decision_batch_version,u.decision_batch_sha256)=
               (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
                b.decision_batch_version,b.decision_batch_sha256))
    ORDER BY b.experiment_id,b.experiment_version,b.decision_batch_id,b.decision_batch_version LIMIT 1
""")
_R21_DATA_HASH = text("""
    SELECT encode(sha256(convert_to(jsonb_build_array(
      (SELECT jsonb_agg(to_jsonb(a) ORDER BY a.valuation_snapshot_id,a.valuation_snapshot_version)
        FROM dayu_platform.staged_r21_mark_approvals_v1 a WHERE a.tenant_id=:tenant),
      (SELECT jsonb_agg(to_jsonb(a) ORDER BY a.data_snapshot_id,a.data_snapshot_version)
        FROM dayu_platform.staged_r21_reference_approvals_v1 a WHERE a.tenant_id=:tenant))::text,'UTF8')),'hex')
""")


def _fail(message: str) -> NoReturn:
    raise ShadowResearchInstallError(message)


def _source() -> tuple[tuple[str, ...], dict[tuple[str, str], str]]:
    scripts = tuple(_read_sql(_STAGED / file, pin) for file, pin in _ASSETS)
    if _bundle_sha256(scripts) != _ORDERED_SHA:
        _fail("原 Q0 owner SQL 顺序失配")
    _read_sql(_STAGED / "buy-combined-deployment-pin.sql", "e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989")
    _profile_sha()
    entries = [(schema, name, sha256(body.encode()).hexdigest())
               for script in scripts for schema, name, _, body in p1._SQL_BODY.findall(script)]
    routines = {(schema, name): digest for schema, name, digest in entries}
    if not routines or len(entries) != len(routines):
        _fail("原 Q0 owner 例程目录失配")
    return scripts, routines


def _profile_sha() -> str:
    result = sha256(_ISSUER_PROFILE_DOMAIN + _PROFILE).hexdigest()
    if result != _PROFILE_SHA:
        _fail("Q0 固定发行档案失配")
    return result


@dataclass(frozen=True, slots=True)
class _IssuerProfile:
    """固定的 producer 正文与 issuer 档案摘要。"""

    body_sha256: str
    profile_sha256: str


def _retained_issuer(body_sha256: str) -> _IssuerProfile:
    """按受保护的 producer 正文返回确切档案对，未知正文或档案漂移时拒绝。"""
    if body_sha256 == _BODY_SHA:
        return _IssuerProfile(_BODY_SHA, _profile_sha())
    if body_sha256 == _MIXED_BODY_SHA:
        file, raw_sha, profile_sha = _MIXED_PROFILE_FILE, _MIXED_PROFILE_BYTES_SHA, _MIXED_PROFILE_SHA
        invalid = "Q0 mixed 固定发行档案失配"
    elif body_sha256 == _SELL_BODY_SHA:
        file, raw_sha, profile_sha = _SELL_PROFILE_FILE, _SELL_PROFILE_BYTES_SHA, _SELL_PROFILE_SHA
        invalid = "Q0 SELL 固定发行档案失配"
    else:
        _fail("Q0 原配置 producer 不符")
    canonical = _read_input(file, maximum=948)
    if (
        sha256(canonical).hexdigest() != raw_sha
        or sha256(_ISSUER_PROFILE_DOMAIN + canonical).hexdigest() != profile_sha
    ):
        _fail(invalid)
    return _IssuerProfile(body_sha256, profile_sha)


def _hook_rows(conn: Connection, hashes: tuple[str, ...]) -> tuple[tuple, ...]:
    rows = tuple(conn.execute(_HOOKS, {"names": list(_SIGNATURES)}))
    if len(rows) != len(hashes):
        _fail("原 v6 请求函数缺失")
    for index, (_, body, _, owner, shape, result, retset, acl, exact) in enumerate(rows):
        expected = "shadow_commit_result_v1" if index == 2 else "shadow_execution_requests"
        if (
            sha256(body.encode()).hexdigest() != hashes[index] or
            (owner, shape, result, retset, acl, exact) !=
            (_OWNER, True, f"dayu_shadow_execution.{expected}", index == 0, ["dayu_platform_app"], True)
        ):
            _fail("原 v6 请求函数正文或调用属性不符")
    return tuple((oid, attrs) for oid, _, attrs, *_ in rows)


def _verify_groups(conn: Connection, oid: int, *, installed: bool) -> None:
    params = {"groups": [_PUBLISHER, _WRITER], "oid": oid}
    members = list(conn.execute(_MEMBERS, params))
    if installed:
        if (
            members != [(_PUBLISHER, oid, False, True, False, "postgres")]
            or set(conn.execute(_GROUP, params).scalars()) != {_PUBLISHER, _WRITER}
        ):
            _fail("Q0 原发布者与私有写角色关系不符")
    elif members:
        _fail("Q0 预配账号已有角色成员关系")


def _verify_owner_catalog(
    conn: Connection, routines: dict[tuple[str, str], str], *, runtime: runtime_catalog.RuntimeCatalog | None = None,
) -> str:
    """独立核对源正文、原角色权限和真实触发器，再计算目录摘要。"""
    qualified = sorted(f"{schema}.{name}" for schema, name in routines)
    rows = tuple(conn.execute(_NEW_ROUTINES, {"routines": qualified}))
    if len(rows) != len(routines) or {(schema, name): digest for schema, name, digest, *_ in rows} != routines:
        _fail("Q0 原例程正文目录不符")
    for schema, name, _, owner, shape, acl, exact in rows:
        expected_owner = "postgres" if schema == "dayu_fill_source" else _OWNER
        expected_acl: set[str] = set()
        if name == "_write_shadow_fill_config_artifact_v1":
            expected_owner = _WRITER
            expected_acl = {_OWNER}
        elif name in ("publish_shadow_fill_config_v1", "activate_shadow_fill_config_v1"):
            expected_acl = {_PUBLISHER}
        if (owner, shape, set(acl), exact) != (expected_owner, True, expected_acl, True):
            _fail("Q0 原例程访问形状不符")

    namespaces = tuple(conn.execute(_SCHEMA_ACL, {"schemas": list(_SCHEMAS)}))
    expected_usages = {"dayu_fill_control": {_PUBLISHER, _OWNER}, "dayu_fill_source": {_OWNER}}
    if {row[0] for row in namespaces} != set(_SCHEMAS) or any(
        owner != "postgres" or {tuple(g) for g in grants} != {
            (role, "USAGE", True, False) for role in expected_usages[schema]
        }
        for schema, owner, grants in namespaces
    ):
        _fail("Q0 原 owner 命名空间权限不符")

    expected = {
        ("dayu_fill_control", "producer_config_v1"): (
            {"producer_config_v1_read", "producer_config_v1_append", "producer_config_v1_activate"},
            {"guard_producer_config_v1", "guard_producer_config_v1_truncate"}, {"SELECT", "INSERT"},
            {"is_current", "row_version", "retired_at"},
        ),
        ("dayu_fill_control", "request_config_binding_v1"): (
            {"request_config_binding_v1_read", "request_config_binding_v1_append"},
            {"guard_request_config_binding_v1", "guard_request_config_binding_v1_truncate"}, {"SELECT", "INSERT"}, set(),
        ),
        ("dayu_fill_source", "release_approvals_v1"): (
            {"release_approval_tenant_read"},
            {"release_approval_bind_publisher", "release_approval_deny_change", "release_approval_deny_truncate"},
            {"SELECT"}, set(),
        ),
        ("dayu_fill_source", "source_approvals_v1"): (
            {"source_approval_tenant_read"}, {"source_approval_deny_change", "source_approval_deny_truncate"}, {"SELECT"}, set(),
        ),
    }
    physical = tuple(conn.execute(_TABLES, {"schemas": list(_SCHEMAS)}))
    if {(row[0], row[1]) for row in physical} != set(expected):
        _fail("Q0 原表目录不闭合")
    for schema, name, rls, owner, policies, constraints, triggers, acl, columns in physical:
        ep, et, ea, ec = expected[schema, name]
        if (
            not rls or owner != "postgres" or not {"f", "p"} <= set(constraints)
            or set(policies) != ep or set(triggers) != et
            or {tuple(row) for row in acl} != {(_OWNER, action, True, False) for action in ea}
            or {tuple(row) for row in columns} != {(column, _OWNER, "UPDATE", True, False) for column in ec}
        ):
            _fail("Q0 原表的 RLS、守卫或最小权限不符")

    for relation, name, signature, kind in (
        (_REQUESTS, "bind_fill_request_config_v1", "dayu_fill_control._bind_fill_request_config_v1()", 5),
        ("dayu_platform.quant_artifacts", "guard_shadow_fill_config_artifact_v1",
         "dayu_shadow_execution._guard_shadow_fill_config_artifact_v1()", 31),
    ):
        observed = conn.execute(_TRIGGER, {"relation": relation, "routine": signature, "name": name}).one_or_none()
        if observed != (kind, "A", True, False, 0, True, True, True):
            _fail("Q0 原受保护触发器形状不符")
    if conn.exec_driver_sql("""
        SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
        WHERE i.indrelid='dayu_fill_control.producer_config_v1'::regclass AND c.relname='producer_config_v1_current'
          AND i.indisunique AND i.indisvalid AND pg_get_expr(i.indpred,i.indrelid)='is_current'
          AND i.indnkeyatts=1 AND pg_get_indexdef(i.indexrelid,1,false)='tenant_id'
    """).scalar_one() != 1:
        _fail("Q0 原唯一当前配置索引不符")

    return runtime_catalog.prior_catalog_digest(conn, _CATALOG_SCHEMAS, (_PUBLISHER, _WRITER), runtime)


def _r21_state(
    conn: Connection, tenant: UUID, *, archive: Path, initial: bool, runtime: runtime_catalog.RuntimeCatalog | None = None,
) -> tuple[str, set[int]]:
    scripts, functions = r21._read_sources()
    source = _bundle_sha256(scripts)
    predecessor = p1._load_plan(archive)
    p1_marker = conn.execute(r21._P1_MARKER).scalar_one()
    marker = conn.execute(r21._MARKER).scalar_one()
    catalog = r21._verify_new_catalog(conn, functions, runtime=runtime)
    if not isinstance(p1_marker, str) or fullmatch(f"{r21._P1_PREFIX}:{predecessor.digest}:[0-9a-f]{{64}}", p1_marker) is None:
        _fail("缺少原 P1 物理前驱")
    if not isinstance(marker, str) or fullmatch(
        f"{r21._PREFIX}:{p1_marker.rsplit(':', 1)[-1]}:{source}:[0-9a-f]{{64}}:{catalog}", marker,
    ) is None:
        _fail("原 R21 目录或安装证明漂移")
    bindings = list(conn.execute(r21._BINDING_ROWS))
    if [(kind, scope) for kind, _, _, scope in bindings] != [("O16_RUN", tenant), ("R21_REVIEW", tenant)]:
        _fail("原 R21 与 Q0 租户绑定失配")
    o16, review = bindings
    if r21._read_logins(conn, review[2], o16[2]) != (review[1], o16[1]):
        _fail("原 R21 登录身份漂移")
    r21._verify_logins(conn, (review[1], o16[1]), installed=True)
    if initial:
        catalog_after_r21 = p1._verify_installed(conn, predecessor)
        if marker.split(":")[-2] != catalog_after_r21:
            _fail("原 R21 所有者安装目录漂移")
        r21._read_predecessor_projection(conn, installed=True)
    return f"{p1_marker}\n{marker}", {review[1], o16[1]}


def _marker_value(publisher: str, oid: int, tenant: UUID, r21_marker: str, catalog: str) -> str:
    return f"{_PREFIX}:{tenant}:{oid}:{publisher}:{_ORDERED_SHA}:{_profile_sha()}:{sha256(r21_marker.encode()).hexdigest()}:{catalog}"


def _read_marker(conn: Connection, tenant: UUID) -> tuple[str, int, str]:
    marker = conn.execute(_MARKER).scalar_one()
    shape = f"{_PREFIX}:{tenant}:([0-9]{{1,10}}):([A-Za-z_][A-Za-z0-9_]{{0,62}}):{_ORDERED_SHA}:{_PROFILE_SHA}:[0-9a-f]{{64}}:[0-9a-f]{{64}}"
    decoded = fullmatch(shape, marker) if isinstance(marker, str) else None
    if decoded is None:
        raise ShadowResearchInstallError("Q0 owner 尚未针对该租户完成安装")
    return decoded[2], int(decoded[1]), marker


def install_shadow_o16_q0_owner(engine: Engine, database: str, archive_root: Path, tenant: UUID, publisher: str) -> str:
    """原子安装并独立核对实际 Q0 owner；同版已装时仅只读验证。"""
    _verify_engine(engine, database)
    if type(tenant) is not UUID or fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}", publisher) is None:
        _fail("Q0 安装租户或真实发布账号不符")
    scripts, routines = _source()
    with engine.connect() as observer:
        reentry = observer.execute(_MARKER).scalar_one() is not None

    with engine.begin() as conn:
        p1._configure_transaction(conn, database, reentry=reentry)
        witness = acquire_migration_lock(conn)
        if conn.execute(_SCHEMA_DEFAULT_ACL).scalar_one() is not True:
            _fail("Q0 安装登录的默认命名空间授权不符")
        # 同根保护原 F0、Q02、请求及再次选读的目录。
        conn.exec_driver_sql(p1._F0_PARENT_LOCK)
        conn.exec_driver_sql("LOCK TABLE dayu_platform.quant_artifacts IN ACCESS SHARE MODE")
        request_lock = "ACCESS SHARE" if reentry else "SHARE ROW EXCLUSIVE"
        conn.exec_driver_sql(f"LOCK TABLE {_REQUESTS} IN {request_lock} MODE")
        r21_lock = "ACCESS SHARE" if reentry else "SHARE"
        conn.exec_driver_sql(
            f"LOCK TABLE dayu_platform.{r21._MARK},dayu_platform.{r21._REF} IN {r21_lock} MODE",
        )
        if conn.execute(_R21_COHORT, {"tenant": tenant}).one_or_none() is None:
            _fail("Q0 安装需要实际持久 R21 审批的同租户批次")
        r21_data = None if reentry else conn.execute(_R21_DATA_HASH, {"tenant": tenant}).scalar_one()
        original = p1._read_protected(conn)
        f0 = r21._f0_predecessor(conn)
        runtime = runtime_catalog.verify_installed_runtime(conn, r21._ASSETS, r21._ORDERED_SHA) if reentry else None
        r21_marker, r21_oids = _r21_state(conn, tenant, archive=archive_root, initial=not reentry, runtime=runtime)
        login = conn.execute(_ROLE, {"login": publisher}).one_or_none()
        if login is None or login[0] in r21_oids:
            _fail("Q0 需要独立非特权发布账号")
        oid = login[0]
        _verify_groups(conn, oid, installed=reentry)
        if not reentry:
            if conn.execute(_ACTIVE, {"tenant": tenant}).scalar_one_or_none() is not True:
                _fail("Q0 安装需要已绑定的活跃租户")
            if conn.exec_driver_sql(f"SELECT EXISTS(SELECT FROM {_REQUESTS})").scalar_one() is not False:
                _fail("原 v6 有未绑定存量请求")
            names = sorted(f"{schema}.{name}" for schema, name in routines)
            if conn.execute(_PARTIAL, {"schemas": list(_SCHEMAS), "groups": [_PUBLISHER, _WRITER], "routines": names}).scalar_one():
                _fail("Q0 发现未完整安装的原对象")
            old_hooks = _hook_rows(conn, _BEFORE)
            old_params = {"schemas": list(p1._SCHEMAS), "excluded": list(_SIGNATURES)}
            old_routines = tuple(conn.execute(_OLD_ROUTINES, {**old_params, "original": None}))
            for index, sql in enumerate(scripts):
                conn.exec_driver_sql(sql, execution_options=_NO_PARAMETERS)
                if index == 1 and _hook_rows(conn, (*_BEFORE[:2], _PREFLIGHT_SHA)) != old_hooks:
                    _fail("原锁后请求 ABI 发生漂移")
            if _hook_rows(conn, _AFTER) != old_hooks or tuple(conn.execute(
                _OLD_ROUTINES, {**old_params, "original": [row[0] for row in old_routines]},
            )) != old_routines:
                _fail("安装改变原 v6 之外的例程或原调用 ABI")
            conn.exec_driver_sql(
                f"GRANT {_PUBLISHER} TO {Identifier(publisher).as_string()} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE",
            )
            _verify_groups(conn, oid, installed=True)
        else:
            _hook_rows(conn, _AFTER)

        if p1._read_protected(conn) != original or r21._f0_predecessor(conn) != f0:
            _fail("Q0 安装改变原 F0/O15/O44 受保护原定义")
        if _r21_state(conn, tenant, archive=archive_root, initial=False, runtime=runtime) != (r21_marker, r21_oids):
            _fail("Q0 安装改变原 R21 审批或登录范围")
        if not reentry and conn.execute(_R21_DATA_HASH, {"tenant": tenant}).scalar_one() != r21_data:
            _fail("Q0 安装改变原 R21 物理审批")
        result = _marker_value(publisher, oid, tenant, r21_marker, _verify_owner_catalog(conn, routines, runtime=runtime))
        if not reentry:
            conn.exec_driver_sql(f"COMMENT ON SCHEMA dayu_fill_control IS '{result}'")
        if conn.execute(_MARKER).scalar_one() != result:
            _fail("Q0 实物安装目录摘要漂移")
        assert_migration_lock(conn, witness)
    return _ORDERED_SHA


_CFG = text("""
    SELECT c.* FROM dayu_fill_control.producer_config_v1 c
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version)=(:tenant,:rule,:version)
""")
_RELEASE = text("""
    SELECT tenant_id,producer_rule_version,config_version,artifact_id,artifact_version,config_hash,
           issuer_profile_sha256,publisher_login::text,publisher_login_oid,config_body_sha256
    FROM dayu_fill_source.release_approvals_v1
    WHERE (tenant_id,producer_rule_version,config_version)=(:tenant,:rule,:version)
""")
_WRITE_RELEASE = text("""
    INSERT INTO dayu_fill_source.release_approvals_v1
        (tenant_id,producer_rule_version,config_version,artifact_id,artifact_version,config_body_sha256,
         config_hash,issuer_profile_sha256,publisher_login)
    VALUES(:tenant,:rule,:version,:artifact,:artifact_version,:body,:hash,:profile,:login)
""")
_READ_CONFIG = text("""
    SELECT config_bytes,config_sha256,issuer_profile_sha256,source_roster
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        :tenant,:artifact,:artifact_version,CAST(:content AS char(64)))
""")
_READ_ARTIFACT = text("""
    WITH expected AS (
        SELECT * FROM json_to_record(CAST(:identity AS json)) AS x(
            tenant_id uuid,artifact_id uuid,artifact_version bigint,artifact_content_sha256 char(64),
            schema_name text,schema_version integer,state text,producer_receipt_schema_name text,
            producer_receipt_schema_version integer,producer_receipt_sha256 char(64))
    )
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.media_type,a.content_mode
    FROM dayu_platform.quant_artifacts a JOIN expected e USING(
        tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state,
        producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256)
    WHERE a.tenant_id=:tenant AND e.state='SEALED' AND a.content_mode='INLINE'
      AND octet_length(a.inline_bytes) BETWEEN 1 AND 268435456
      AND octet_length(a.producer_receipt_bytes) BETWEEN 1 AND 402653184
      AND encode(sha256(a.producer_receipt_bytes),'hex')=e.producer_receipt_sha256
""")
_MARKET_ROSTER = text("""
    WITH original AS (
        SELECT dayu_platform.parse_pg_retained_canonical_document_v1(:body) AS doc,
               dayu_platform.check_pg_retained_original_receipt_v1(
                 json_build_object('source',CAST(:identity AS json),'producer_receipt_bytes_hex',encode(:receipt,'hex'),
                                   'media_type',CAST(:media AS text),'content_mode','INLINE')) AS receipt
    ), expanded AS (
        SELECT doc,receipt,dayu_platform.sources_pg_retained_market_price_input_v1(
            doc,CAST(:identity AS json),receipt) AS refs FROM original
    )
    SELECT doc,ARRAY(SELECT dayu_platform.intrinsic_pg_retained_source_v1(s) FROM unnest(refs) s)
    FROM expanded
    WHERE dayu_platform.encode_pg_retained_json_value_v1(to_json(refs),1)=
          dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs',1)
      AND dayu_platform.hash_pg_retained_candidate_business_content_v1(
          CAST(:identity AS json),doc,'INLINE',NULL,refs)=CAST(:content AS text)
""")
_INLINE = text("SELECT dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(:tenant,CAST(:identity AS json))")
_SLICE = text("SELECT dayu_shadow_execution._read_shadow_fill_source_slice_v1(:tenant,CAST(:record AS json))")
_PARSE = text("SELECT dayu_platform.parse_pg_retained_canonical_document_v1(:raw)")
_ID_SHAPE = text("SELECT dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(CAST(:identity AS json))")
_RELEASE_TYPES = text("""
    SELECT dayu_platform._rr_t_i64nonnegative_aea0c137(CAST(:age AS json)),
           dayu_platform._rr_t_i38positive_0a455c49(CAST(:quantity AS json)),
           dayu_platform._rr_t_i64positive_e9bd5965(CAST(:deadline AS json)),
           dayu_platform._rr_t_uuid_2a898bc9(CAST(:window AS json)),
           dayu_platform._rr_t_timestampv1_4a121f84(CAST(:start AS json)),
           dayu_platform._rr_t_timestampv1_4a121f84(CAST(:end AS json)),
           dayu_platform._rr_t_timestampv1_4a121f84(CAST(:cutoff AS json)),
           CAST(:start_text AS timestamptz)<CAST(:end_text AS timestamptz)
""")
_RELEASE_ROSTER = text("""
    SELECT dayu_platform.check_pg_retained_whole_source_set_v1(
        CAST(:sources AS json),:tenant,CAST(:schema AS json),
        ARRAY[json_build_object('kind','FIELD','name','source_set')])
""")
_SOURCE_APPROVED = text("""
    SELECT dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
        :tenant,CAST(:identity AS json),CAST(:hash AS char(64)))
""")
_SOURCE_ROW = text("""
    SELECT tenant_id,config_hash,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
           producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256,inline_bytes_sha256
    FROM dayu_fill_source.source_approvals_v1
    WHERE (tenant_id,config_hash,artifact_id,artifact_version)=(:tenant,:hash,:artifact,:version)
""")
_WRITE_SOURCE = text("""
    INSERT INTO dayu_fill_source.source_approvals_v1
        (tenant_id,config_hash,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
         producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256,inline_bytes_sha256)
    VALUES (:tenant,:hash,:artifact,:version,:content,:schema,:schema_version,:receipt_schema,:receipt_version,:receipt,:raw)
""")
_APPROVED_SOURCE_SET = text("""
    SELECT json_build_object(
        'tenant_id',tenant_id,'artifact_id',artifact_id,'artifact_version',artifact_version,
        'artifact_content_sha256',artifact_content_sha256::text,'schema_name',schema_name,
        'schema_version',schema_version,'state',artifact_state,
        'producer_receipt_schema_name',producer_receipt_schema_name,
        'producer_receipt_schema_version',producer_receipt_schema_version,
        'producer_receipt_sha256',producer_receipt_sha256::text
    )
    FROM dayu_fill_source.source_approvals_v1 WHERE (tenant_id,config_hash)=(:tenant,:hash)
""")
_BUILD_MIXED_CLOSURE = text("""
    SELECT i.phase_sha256,dayu_shadow_o16._d2_mixed_closure_bytes_v1(
        i.phase_sha256,c,dayu_shadow_o16._d2_mixed_release_for_config_v1(c)
    )
    FROM dayu_fill_control.producer_config_v1 c
    JOIN dayu_shadow_o16.d2_installations_v1 i USING (tenant_id)
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.config_hash)=(:tenant,:rule,:version,:hash)
""")
_READ_BASELINE_COHORT = text("""
    SELECT true FROM dayu_platform._read_o16_baseline_cohort_v1(
        CAST(:tenant_id AS uuid),CAST(:experiment_id AS uuid),CAST(:experiment_version AS bigint),
        CAST(:experiment_config_sha256 AS char(64)),CAST(:decision_batch_id AS uuid),
        CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),false)
""")
_READ_COHORT_POLICY_SOURCES = text("""
    SELECT s.cohort_policy,s.identity,s.inline_bytes_sha256
    FROM dayu_fill_control.producer_config_v1 c
    CROSS JOIN LATERAL dayu_shadow_o16._read_d2_cohort_policy_sources_v1(c,CAST(:cohort AS json)) s
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.config_hash)=(:tenant,:rule,:version,:hash)
""")
_BUILD_MIXED_COHORT_CLOSURE = text("""
    SELECT i.phase_sha256,dayu_shadow_o16._d2_mixed_cohort_closure_bytes_v1(
        i.phase_sha256,c,dayu_shadow_o16._d2_mixed_release_for_config_v1(c),CAST(:cohort_policy AS json)
    )
    FROM dayu_fill_control.producer_config_v1 c
    JOIN dayu_shadow_o16.d2_installations_v1 i USING (tenant_id)
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.config_hash)=(:tenant,:rule,:version,:hash)
""")
_MIXED_CLOSURE = text("""
    SELECT phase_sha256,closure_bytes,closure_sha256 FROM dayu_fill_source.mixed_closure_receipts_v1
    WHERE (tenant_id,producer_rule_version,config_version,config_hash)=(:tenant,:rule,:version,:hash)
""")
_WRITE_MIXED_CLOSURE = text("""
    INSERT INTO dayu_fill_source.mixed_closure_receipts_v1
        (tenant_id,producer_rule_version,config_version,config_hash,phase_sha256,closure_bytes,closure_sha256)
    VALUES (:tenant,:rule,:version,:hash,:phase,:bytes,:digest)
""")
_PUBLISH = text("""
    SELECT c.* FROM dayu_shadow_execution.publish_shadow_fill_config_v1(:tenant,:artifact,:artifact_version,:raw) c
""")
_ACTIVATE = text("""
    SELECT c.* FROM dayu_shadow_execution.activate_shadow_fill_config_v1(
        :tenant,:rule,:version,:expected_rule,:expected_config,:expected_row) c
""")


def _verify_engine(engine: Engine, database: str) -> None:
    if engine.url.drivername != _DRIVER or not database or database in _SYSTEM_DATABASES or engine.url.database != database:
        _fail("Q0 需要明确的专用 PostgreSQL 目标")


def _configure_approval_transaction(conn: Connection, database: str, *, source_approval: bool) -> None:
    """在 conn 首条业务查询前固定 database、原审批隔离级别及部署身份，不符时拒绝。"""
    if source_approval:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ WRITE")
        conn.exec_driver_sql("SET LOCAL search_path=pg_catalog")
        conn.exec_driver_sql("SET LOCAL row_security=on")
        conn.exec_driver_sql("SET LOCAL timezone='UTC'")
        if conn.execute(p1._TARGET).one() != (
            database, "160014", "postgres", "postgres", "origin", "repeatable read", "off", "none", 0, True, True,
        ):
            _fail("Q0 来源审批需要真实部署根事务")
    else:
        p1._configure_transaction(conn, database, reentry=False)


@dataclass(frozen=True, slots=True)
class _ApprovalDeployment:
    """已同根复验的 Q0 发布登录及可选的 D.2 安装摘要。"""

    login: str
    oid: int
    mixed_phase_sha256: str | None = None


class _MixedApprovalVerifier(Protocol):
    """D.2 装配器在实际同根完成的原读回与新阶段验证。"""

    def __call__(
        self, conn: Connection, tenant: UUID, *, legacy_check: Callable[[Connection, UUID], tuple[str, int]],
    ) -> tuple[str, int, str]:
        """返回该租户验证后的发布角色名称、OID 和阶段摘要，任一事实漂移时拒绝。"""
        ...


def _legacy_deployment(conn: Connection, tenant: UUID) -> tuple[str, int]:
    """沿已持迁移锁的审批根 conn 重证 tenant 的目录和实际发布身份，不符时拒绝。"""
    login, oid, marker = _read_marker(conn, tenant)
    _, routines = _source()
    r21_marker = conn.execute(r21._MARKER).scalar_one()
    p1_marker = conn.execute(r21._P1_MARKER).scalar_one()
    expected_login = conn.execute(_ROLE, {"login": login}).one_or_none()
    if expected_login != (oid, login) or not isinstance(r21_marker, str) or not isinstance(p1_marker, str):
        raise ShadowResearchInstallError("Q0 安装绑定漂移")
    _verify_groups(conn, oid, installed=True)
    _hook_rows(conn, _AFTER)
    runtime = runtime_catalog.verify_installed_runtime(conn, r21._ASSETS, r21._ORDERED_SHA)
    old_catalog = _verify_owner_catalog(conn, routines, runtime=runtime)
    if marker != _marker_value(login, oid, tenant, f"{p1_marker}\n{r21_marker}", old_catalog):
        _fail("Q0 owner 当前安装目录漂移")
    if conn.execute(_ACTIVE, {"tenant": tenant}).scalar_one_or_none() is not True:
        _fail("Q0 批准需要活跃的已绑定租户")
    conn.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})
    return login, oid


def _deployment(conn: Connection, tenant: UUID) -> _ApprovalDeployment:
    """按实际安装阶段验证当前事务中的 Q0 发行身份，叠加层未完成或漂移时拒绝。"""
    if conn.execute(_HAS_MIXED_STAGE).scalar_one() is not True:
        return _ApprovalDeployment(*_legacy_deployment(conn, tenant))

    # D.2 的完整验证包含并调用原 Q0 读栈，避免模块载入环；缺少该验证时拒绝写入。
    from utils import install_shadow_o16_mixed_runtime as mixed_runtime

    verify: _MixedApprovalVerifier | None = getattr(mixed_runtime, "verify_q0_approval_phase", None)
    if verify is None:
        _fail("Q0 mixed 原读栈与安装验证尚未就绪")
    login, oid, phase_sha256 = verify(conn, tenant, legacy_check=_legacy_deployment)
    return _ApprovalDeployment(login, oid, _hash(phase_sha256))


def _read_input(path: Path, maximum: int = 268_435_456) -> bytes:
    with path.open("rb") as stream:
        body = stream.read(maximum + 1)
    if not 1 <= len(body) <= maximum:
        _fail("Q0 输入文件长度不符")
    return body


def _canonical(value: object) -> bytes:
    return dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _config_hash(raw: bytes) -> str:
    return sha256(b"DAYU_FILL_PRODUCER_CONFIG_V1\0" + raw).hexdigest()


def _version(value: object, *, minimum: int = 1) -> int:
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise ShadowResearchInstallError("Q0 版本或行版本不符")
    return value


def _hash(value: object) -> str:
    if not isinstance(value, str) or fullmatch("[0-9a-f]{64}", value) is None:
        raise ShadowResearchInstallError("Q0 摘要类型不符")
    return value


def _returned_config(row: Row, tenant: UUID) -> dict[str, object]:
    c = row._mapping
    if c["tenant_id"] != tenant:
        _fail("Q0 原配置作用域不符")
    issuer = _retained_issuer(_hash(c["producer_body_sha256"]))
    artifact = c["config_artifact_id"]
    if type(artifact) is not UUID:
        raise ShadowResearchInstallError("Q0 原配置工件键不符")
    version = _version(c["config_artifact_version"])
    content = _hash(c["config_artifact_content_sha256"])
    config_hash = _hash(c["config_hash"])
    profile = issuer.profile_sha256
    expected = _canonical({
        "schema": {"schema_name": _RECEIPT_SCHEMA, "schema_version": 1},
        "tenant_id": str(tenant),
        "profile": {"profile_name": "SHADOW_FILL_CONFIG_V1", "profile_version": 1,
                    "profile_binding_sha256": profile, "producer_configuration_sha256": config_hash},
        "artifact": {"tenant_id": str(tenant), "artifact_id": str(artifact), "artifact_version": version,
                     "artifact_content_sha256": content, "schema_name": _CONFIG_SCHEMA, "schema_version": 1, "state": "SEALED"},
        "producer_body_sha256": issuer.body_sha256, "config_hash": config_hash,
    })
    receipt = _hash(c["producer_receipt_sha256"])
    if (
        sha256(expected).hexdigest() != receipt or
        (c["config_schema_name"], c["config_schema_version"], c["config_artifact_state"],
         c["producer_receipt_schema_name"], c["producer_receipt_schema_version"]) !=
        (_CONFIG_SCHEMA, 1, "SEALED", _RECEIPT_SCHEMA, 1) or type(c["is_current"]) is not bool
    ):
        _fail("Q0 原发行收据或固定档案不符")
    return {
        "tenant_id": str(tenant), "producer_rule_version": _version(c["producer_rule_version"]),
        "config_version": _version(c["config_version"]), "artifact_id": str(artifact), "artifact_version": version,
        "config_hash": config_hash, "issuer_profile_sha256": profile, "config_artifact_content_sha256": content,
        "producer_receipt_sha256": receipt, "is_current": c["is_current"], "row_version": _version(c["row_version"], minimum=0),
    }


def _publish_session(conn: Connection, database: str, tenant: UUID) -> None:
    conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE")
    conn.exec_driver_sql("SET LOCAL search_path=pg_catalog")
    conn.exec_driver_sql("SET LOCAL row_security=on")
    conn.exec_driver_sql("SET LOCAL timezone='UTC'")
    login, oid, _ = _read_marker(conn, tenant)
    if conn.execute(_SCOPE).one() != (login, oid, True, "none", "160014", database, "origin", 0):
        _fail("Q0 发布需要绑定的真实非特权会话")
    if conn.execute(_ROLE, {"login": login}).one_or_none() != (oid, login):
        _fail("Q0 绑定发布者实际登录形状漂移")
    _verify_groups(conn, oid, installed=True)
    conn.exec_driver_sql("SET LOCAL ROLE dayu_shadow_fill_publisher")
    conn.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})


def _release_document(conn: Connection, tenant: UUID, raw: bytes) -> tuple[int, int, _IssuerProfile]:
    """核对原配置类型、三件直接来源和时窗，返回版本及配置正文所属档案，失配时拒绝。"""
    doc = _object(conn.execute(_PARSE, {"raw": raw}).scalar_one())
    schema = {"schema_name": _CONFIG_SCHEMA, "schema_version": 1}
    if (
        set(doc) != {"schema", "tenant_id", "config_version", "producer", "selection", "window", "calendar", "source_set", "settlement"}
        or doc["tenant_id"] != str(tenant) or _canonical(doc["schema"]) != _canonical(schema)
    ):
        _fail("Q0 待批准原配置类型或租户不符")
    producer = _object(doc["producer"])
    selection = _object(doc["selection"])
    window = _object(doc["window"])
    settlement = _object(doc["settlement"])
    sources = _object(doc["source_set"])
    required = {
        "max_quote_age_us", "max_fill_quantity_per_event", "no_quote_behavior", "tradability_required",
        "market_price_source", "tradability_source", "quote_purpose", "calendar_session_id_scheme",
    }
    if (
        set(producer) != {"rule_version", "body_sha256", "cost_component_sha256", "cost_rule", "simulation_method"}
        or (producer["cost_component_sha256"], producer["cost_rule"], producer["simulation_method"]) != (
            "c375d09cc9e731b92c626c8772b370deba773cbabecaacc93e156771aab99902",
            "TRADE_PRICE_FEE_EXPENSE_V1", "REFERENCE_PRICE_SHADOW_V1",
        )
        or set(selection) != required or selection["no_quote_behavior"] != "NO_FILL"
        or selection["tradability_required"] is not True or selection["quote_purpose"] not in ("MARK", "OFFICIAL_UNADJUSTED_CLOSE")
        or selection["calendar_session_id_scheme"] != "ISO_MARKET_DATE_V1"
        or set(window) != {"execution_window_id", "window_start", "window_end", "knowledge_cutoff"}
        or set(settlement) != {"deadline_after_open_us"}
        or type(sources.get("declared_count")) is not int or sources["declared_count"] != 3
    ):
        _fail("Q0 待批准原配置条件不符")
    issuer = _retained_issuer(_hash(producer["body_sha256"]))
    rule, version = _version(producer["rule_version"]), _version(doc["config_version"])
    window_id = window["execution_window_id"]
    if not isinstance(window_id, str) or UUID(window_id).int == 0 or conn.execute(_RELEASE_TYPES, {
        "age": _json(selection["max_quote_age_us"]), "quantity": _json(selection["max_fill_quantity_per_event"]),
        "deadline": _json(settlement["deadline_after_open_us"]), "window": _json(window["execution_window_id"]),
        "start": _json(window["window_start"]), "end": _json(window["window_end"]), "cutoff": _json(window["knowledge_cutoff"]),
        "start_text": window["window_start"], "end_text": window["window_end"],
    }).one()[-1] is not True:
        _fail("Q0 待批准原配置时窗不符")

    expected_sources = []
    for index, (value, role, name) in enumerate((
        (selection["market_price_source"], "MARKET_PRICE", "investment.market-price-input"),
        (selection["tradability_source"], "TRADABILITY", "investment.shadow-tradability-input"),
        (doc["calendar"], "CALENDAR", "investment.shadow-market-calendar"),
    )):
        identity = _identity(conn, tenant, value)
        if (identity["schema_name"], identity["schema_version"]) != (name, 1):
            _fail("Q0 待批准原配置来源类型不符")
        body, _, media, _ = _artifact(conn, tenant, identity)
        if role == "CALENDAR" and (media != "application/json" or sha256(body).hexdigest() != identity["artifact_content_sha256"]):
            _fail("Q0 待批准原配置日历不符")
        expected_sources.append({**identity, "role": role, "ordinal": index})
    if _canonical(sources.get("sources")) != _canonical(expected_sources):
        _fail("Q0 待批准原配置来源顺序不符")
    conn.execute(_RELEASE_ROSTER, {"tenant": tenant, "schema": _json(schema), "sources": _json(sources)}).scalar_one()
    return rule, version, issuer


def _approve_release(conn: Connection, args: Namespace, deployment: _ApprovalDeployment) -> dict[str, JsonValue]:
    """在已复验安装阶段批准确切发行，返回不可变收据，拒绝新增旧代和阶段失配。"""
    raw = _read_input(args.config_file)
    rule, version, issuer = _release_document(conn, args.tenant_id, raw)
    d2_body = issuer.body_sha256 in _D2_BODY_SHAS
    if d2_body and deployment.mixed_phase_sha256 is None:
        _fail("Q0 mixed 发行需要完整安装")
    artifact_version = _version(args.artifact_version)
    config_hash = _config_hash(raw)
    profile = issuer.profile_sha256
    login, oid = deployment.login, deployment.oid
    params = {"tenant": args.tenant_id, "rule": rule, "version": version, "artifact": args.artifact_id,
              "artifact_version": artifact_version, "body": issuer.body_sha256, "hash": config_hash,
              "profile": profile, "login": login}
    expected = (
        args.tenant_id, rule, version, args.artifact_id, artifact_version, config_hash, profile, login, oid, issuer.body_sha256,
    )
    stored = conn.execute(_RELEASE, params).one_or_none()
    if stored is None:
        if deployment.mixed_phase_sha256 is not None and not d2_body:
            _fail("Q0 mixed 安装只批准新的 mixed 发行")
        conn.execute(_WRITE_RELEASE, params)
        stored = conn.execute(_RELEASE, params).one()
    if stored != expected:
        _fail("Q0 已审批发行档案或范围不符")
    return {
        "tenant_id": str(args.tenant_id), "producer_rule_version": rule, "config_version": version,
        "artifact_id": str(args.artifact_id), "artifact_version": artifact_version, "config_hash": config_hash,
        "issuer_profile_sha256": profile, "publisher_login": login, "publisher_login_oid": oid,
    }


def _published(
    conn: Connection, scope: Mapping[str, _ApprovalParameter], tenant: UUID, login: str, oid: int,
) -> tuple[dict, list[dict], str]:
    """读取实际已封存配置的原文、来源与摘要，拒绝持久发行或原 Q02 身份不符。"""
    row = conn.execute(_CFG, scope).one_or_none()
    if row is None:
        raise ShadowResearchInstallError("Q0 未见真正已发布配置")
    cfg = _returned_config(row, tenant)
    hash_ = _hash(cfg["config_hash"])
    body_sha = _hash(row._mapping["producer_body_sha256"])
    profile_sha = _hash(cfg["issuer_profile_sha256"])
    expected_release = (
        tenant, cfg["producer_rule_version"], cfg["config_version"], UUID(str(cfg["artifact_id"])), cfg["artifact_version"],
        hash_, profile_sha, login, oid, body_sha,
    )
    if conn.execute(_RELEASE, scope).one_or_none() != expected_release:
        _fail("Q0 发布配置的原许可不符")
    retained = conn.execute(_READ_CONFIG, {
        "tenant": tenant, "artifact": expected_release[3], "artifact_version": cfg["artifact_version"],
        "content": cfg["config_artifact_content_sha256"],
    }).one()
    raw, config_hash, profile, roster = retained
    if (config_hash, profile, _config_hash(raw), sha256(raw).hexdigest()) != (
        hash_, profile_sha, hash_, cfg["config_artifact_content_sha256"],
    ):
        _fail("Q0 原已发布配置身份或摘要漂移")
    doc = conn.execute(_PARSE, {"raw": raw}).scalar_one()
    if not isinstance(doc, dict) or not isinstance(roster, list):
        raise ShadowResearchInstallError("Q0 原配置来源无效")
    return doc, roster, hash_


_CHECK_TRADABILITY = text("""
    WITH inputs AS (
        SELECT CAST(:knowledge AS json) AS knowledge,CAST(:window AS json) AS execution
    )
    SELECT dayu_platform._rr_t_knowledgewindowv1_a9ed219d(knowledge),
           dayu_platform.check_pg_retained_whole_source_set_v1(
              CAST(:sources AS json),:tenant,CAST(:schema AS json),
              ARRAY[json_build_object('kind','FIELD','name','sources')]),
           (knowledge->'calendar')::jsonb=CAST(:calendar AS jsonb)
           AND knowledge->'window'->>'execution_window_id'=execution->>'execution_window_id'
           AND (knowledge->'window'->>'window_start')::timestamptz=(execution->>'window_start')::timestamptz
           AND (knowledge->'window'->>'window_end')::timestamptz=(execution->>'window_end')::timestamptz
           AND (knowledge->>'cutoff_at')::timestamptz=(execution->>'knowledge_cutoff')::timestamptz
           AND (knowledge->>'as_of_at')::timestamptz<=(execution->>'knowledge_cutoff')::timestamptz
    FROM inputs
""")
_CHECK_TRADABILITY_RECORD = text("""
    SELECT dayu_platform._rr_t_i64nonnegative_aea0c137(CAST(:ordinal AS json)),
           dayu_platform._rr_t_uuid_2a898bc9(CAST(:security AS json)),
           dayu_platform._rr_t_uuid_2a898bc9(CAST(:window AS json)),
           dayu_platform._rr_t_timestampv1_4a121f84(CAST(:event AS json)),
           dayu_platform._rr_t_timestampv1_4a121f84(CAST(:published AS json)),
           dayu_platform._rr_t_sourcerecordv1_1aa24c83(CAST(:record AS json)),
           CAST(:event_text AS timestamptz)<=CAST(:published_text AS timestamptz)
""")
_CHECK_TRADABILITY_CONFLICT = text("""
    WITH inputs AS (
        SELECT dayu_platform.parse_pg_retained_canonical_document_v1(:raw) AS doc,
               CAST(:window AS json) AS execution
    )
    SELECT EXISTS (
        SELECT 1
        FROM inputs CROSS JOIN LATERAL json_array_elements(doc->'records') AS item(value)
        WHERE value->>'execution_window_id'=execution->>'execution_window_id'
          AND (value->>'event_at')::timestamptz>=(execution->>'window_start')::timestamptz
          AND (value->>'event_at')::timestamptz<(execution->>'window_end')::timestamptz
          AND (value->>'event_at')::timestamptz<=(execution->>'knowledge_cutoff')::timestamptz
          AND (value->>'published_at')::timestamptz<=(execution->>'knowledge_cutoff')::timestamptz
        GROUP BY value->>'security_id',value->>'execution_window_id',
            (value->>'event_at')::timestamptz,(value->>'published_at')::timestamptz,
            dayu_platform.encode_pg_retained_json_value_v1(value->'source_record'->'raw_record'->'source',1),
            (value->'source_record'->>'record_ordinal')::bigint
        HAVING count(DISTINCT dayu_platform.encode_pg_retained_json_value_v1(value->'source_record',1))>1
    )
""")
_ROSTER_TRADABILITY = text("""
    SELECT to_json(dayu_platform.firstunique_pg_retained_roster_v1(ARRAY(
       SELECT value FROM json_array_elements(CAST(:items AS json)) WITH ORDINALITY x(value,ordinality) ORDER BY ordinality)))
""")
_INTRINSIC = text("SELECT dayu_platform.intrinsic_pg_retained_source_v1(CAST(:ref AS json))")


def _json(value: object) -> str:
    return _canonical(value).decode("utf-8")


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ShadowResearchInstallError("Q0 原 JSON 对象形状不符")
    return value


def _array(value: object) -> list:
    if not isinstance(value, list):
        raise ShadowResearchInstallError("Q0 原 JSON 有序数组形状不符")
    return value


def _identity(conn: Connection, tenant: UUID, value: object) -> dict:
    doc = _object(value)
    if doc.get("tenant_id") != str(tenant):
        _fail("Q0 来源租户与原 scope 不符")
    conn.execute(_ID_SHAPE, {"identity": _json(doc)}).scalar_one()
    return doc


def _artifact(conn: Connection, tenant: UUID, identity: dict) -> Row:
    row = conn.execute(_READ_ARTIFACT, {"tenant": tenant, "identity": _json(identity)}).one_or_none()
    if row is None:
        raise ShadowResearchInstallError("Q0 原 SEALED 来源或回执不符")
    return row


def _source_slice(conn: Connection, tenant: UUID, value: object) -> dict | None:
    raw = _object(value)
    if raw.get("kind") == "INLINE":
        # 已由原 market source extractor 验证 inline 记录。
        return None
    if raw.get("kind") != "SOURCE_SLICE":
        _fail("Q0 来源记录存储类型不符")
    source = _identity(conn, tenant, raw.get("source"))
    conn.execute(_SLICE, {"tenant": tenant, "record": _json(raw)}).scalar_one()
    return source


def _market_sources(conn: Connection, tenant: UUID, source: dict, calendar: dict, window: dict) -> list[dict]:
    body, receipt, media, _ = _artifact(conn, tenant, source)
    row = conn.execute(_MARKET_ROSTER, {"body": body, "receipt": receipt, "media": media,
                                      "identity": _json(source), "content": source["artifact_content_sha256"]}).one_or_none()
    if row is None:
        raise ShadowResearchInstallError("Q0 原市场来源闭包不符")
    doc, members = _object(row[0]), [_identity(conn, tenant, item) for item in _array(row[1])]
    knowledge = _object(doc.get("knowledge"))
    if knowledge.get("calendar") != calendar or knowledge.get("window") != {
        key: val for key, val in window.items() if key != "knowledge_cutoff"
    }:
        _fail("Q0 原市场日历或执行窗口不符")
    coverage = _object(doc.get("coverage"))
    records = (
        coverage.get("coverage_assertion"),
        *(_object(item).get("raw_record") for item in _array(coverage.get("records"))),
        *(_object(_object(quote).get("source_record")).get("raw_record") for quote in _array(doc.get("quotes"))),
    )
    for value in records:
        carrier = _source_slice(conn, tenant, value)
        if carrier is not None and carrier not in members:
            _fail("Q0 市场记录载体缺少原来源成员")
    return members


def _tradability_sources(conn: Connection, tenant: UUID, source: dict, calendar: dict, window: dict) -> list[dict]:
    raw = conn.execute(_INLINE, {"tenant": tenant, "identity": _json(source)}).scalar_one()
    doc = _object(conn.execute(_PARSE, {"raw": raw}).scalar_one())
    schema = {"schema_name": "investment.shadow-tradability-input", "schema_version": 1}
    records = _array(doc.get("records"))
    if (
        set(doc) != {"schema", "tenant_id", "knowledge", "records", "sources"}
        or _canonical(doc["schema"]) != _canonical(schema) or doc["tenant_id"] != str(tenant) or len(records) > 1_048_576
    ):
        _fail("Q0 原可交易性文件形状不符")
    knowledge = _object(doc["knowledge"])
    sources = _object(doc["sources"])
    if conn.execute(_CHECK_TRADABILITY, {
        "knowledge": _json(knowledge), "sources": _json(sources), "schema": _json(schema),
        "calendar": _json(calendar), "window": _json(window), "tenant": tenant,
    }).one()[-1] is not True:
        _fail("Q0 原可交易性日历、知识切点或窗口不符")

    sources_with_roles: list[tuple[dict, str]] = []
    for ordinal, value in enumerate(records):
        record = _object(value)
        selected = _object(record.get("source_record"))
        raw_record = _object(selected.get("raw_record"))
        raw_type = {"schema_name": "investment.shadow-tradability-raw-record", "schema_version": 1}
        if (
            set(record) != {"ordinal", "security_id", "execution_window_id", "tradable", "event_at", "published_at", "source_record"}
            or type(record["ordinal"]) is not int or record["ordinal"] != ordinal
            or type(record["tradable"]) is not bool
            or _canonical(selected.get("source_record_schema")) != _canonical(raw_type)
            or raw_record.get("kind") != "SOURCE_SLICE"
        ):
            _fail("Q0 原可交易性记录形状不符")
        if conn.execute(_CHECK_TRADABILITY_RECORD, {
            "ordinal": _json(record["ordinal"]), "security": _json(record["security_id"]),
            "window": _json(record["execution_window_id"]), "event": _json(record["event_at"]),
            "published": _json(record["published_at"]), "record": _json(selected),
            "event_text": record["event_at"], "published_text": record["published_at"],
        }).one()[-1] is not True:
            _fail("Q0 原可交易性记录时序不符")
        raw_source = _identity(conn, tenant, raw_record.get("source"))
        raw_bytes = conn.execute(_SLICE, {"tenant": tenant, "record": _json(raw_record)}).scalar_one()
        raw_doc = conn.execute(_PARSE, {"raw": raw_bytes}).scalar_one()
        if _canonical(raw_doc) != _canonical({
            "schema": raw_type, "source_record_key": selected.get("source_record_key"), "security_id": record["security_id"],
            "execution_window_id": record["execution_window_id"], "tradable": record["tradable"],
            "event_at": record["event_at"], "published_at": record["published_at"],
        }):
            _fail("Q0 原可交易性记录与载体原字节不符")
        sources_with_roles.append((raw_source, "RAW_SOURCE"))

    # 配置闭包涵盖整个窗口；按原选择键分别检查其中每只证券。
    if conn.execute(_CHECK_TRADABILITY_CONFLICT, {"raw": raw, "window": _json(window)}).scalar_one():
        _fail("Q0 原可交易性选择键指向不同载体记录")

    timezone = _identity(conn, tenant, knowledge.get("timezone_material"))
    sources_with_roles.extend(((calendar, "CALENDAR"), (timezone, "TIMEZONE_MATERIAL")))
    expanded = [{**item, "role": role, "ordinal": index} for index, (item, role) in enumerate(sources_with_roles)]
    normalized = conn.execute(_ROSTER_TRADABILITY, {"items": _json(expanded)}).scalar_one()
    if _canonical(normalized) != _canonical(sources.get("sources")):
        _fail("Q0 原可交易性来源顺序或闭包不符")
    return [item for item, _ in sources_with_roles]


def _source_closure(conn: Connection, tenant: UUID, doc: dict, roster: list[dict]) -> set[bytes]:
    if len(roster) != 3:
        _fail("Q0 原配置三项直接来源不符")
    identities = []
    for index, (ref, role) in enumerate(zip(roster, ("MARKET_PRICE", "TRADABILITY", "CALENDAR"), strict=True)):
        if (ref.get("ordinal"), ref.get("role")) != (index, role):
            _fail("Q0 原配置来源顺序不符")
        identities.append(_identity(conn, tenant, conn.execute(_INTRINSIC, {"ref": _json(ref)}).scalar_one()))
    market, tradability, calendar = identities
    window = _object(doc.get("window"))
    conn.execute(_INLINE, {"tenant": tenant, "identity": _json(calendar)}).scalar_one()
    closed = {_canonical(item): item for item in (
        *identities, *_market_sources(conn, tenant, market, calendar, window),
        *_tradability_sources(conn, tenant, tradability, calendar, window),
    )}
    for identity in closed.values():
        body, _, _, _ = _artifact(conn, tenant, identity)
        schema = identity["schema_name"]
        if schema in ("investment.artifact-resource-bytes", "investment.shadow-tradability-raw-record",
                      "investment.shadow-tradability-input", "investment.shadow-market-calendar"):
            conn.execute(_INLINE, {"tenant": tenant, "identity": _json(identity)}).scalar_one()
        elif schema in ("investment.shadow-instrument-map", "investment.shadow-timezone-material"):
            if sha256(body).hexdigest() != identity["artifact_content_sha256"]:
                _fail("Q0 闭包原始来源内容摘要不符")
        elif schema != "investment.market-price-input" or identity != market:
            _fail("Q0 原闭包包含未知或非直接市场记录")
    return set(closed)


def _cohort_uuid(value: JsonValue) -> UUID:
    """校验非空规范 UUID 文本，返回 UUID；参数类型或文本不符时拒绝。"""
    if not isinstance(value, str):
        _fail("Q0 cohort UUID 必须是规范文本")
    result = UUID(value)
    if result.int == 0 or str(result) != value:
        _fail("Q0 cohort UUID 为空或不是规范文本")
    return result


def _cohort_input(conn: Connection, path: Path, tenant: UUID) -> dict[str, JsonValue]:
    """读取严格七键 C13 文件并核对租户，返回 locator；字段、版本或摘要无效时拒绝。"""
    cohort = cast(dict[str, JsonValue], _object(conn.execute(_PARSE, {"raw": _read_input(path, maximum=1024)}).scalar_one()))
    if cohort.keys() != _COHORT_KEYS or _cohort_uuid(cohort["tenant_id"]) != tenant:
        _fail("Q0 cohort 文件范围或字段不符")
    for key in ("experiment_id", "decision_batch_id"):
        _cohort_uuid(cohort[key])
    for key in ("experiment_version", "decision_batch_version"):
        _version(cohort[key])
    for key in ("experiment_config_sha256", "decision_batch_sha256"):
        _hash(cohort[key])
    return cohort


def _cohort_source_plan(
    conn: Connection, scope: dict[str, _ApprovalParameter], cohort: dict[str, JsonValue],
) -> tuple[dict[str, JsonValue], _SourcePlan]:
    """以原 owner 验证完整 C13 并读取 policy 来源，返回十字段 scope 和来源计划；任何漂移时拒绝。"""
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
    if conn.execute(_READ_BASELINE_COHORT, cohort).scalar_one() is not True:
        _fail("Q0 cohort 原生人口验证失败")
    rows = conn.execute(_READ_COHORT_POLICY_SOURCES, {**scope, "cohort": _json(cohort)}).all()
    policy: dict[str, JsonValue] | None = None
    sources: _SourcePlan = {}
    for native_policy, native_identity, raw_sha in rows:
        current = cast(dict[str, JsonValue], _object(native_policy))
        if current.keys() != _COHORT_POLICY_KEYS or any(current[key] != value for key, value in cohort.items()):
            _fail("Q0 cohort 原生策略范围不符")
        if policy is not None and _canonical(current) != _canonical(policy):
            _fail("Q0 cohort 原生策略范围不唯一")
        policy = current
        identity = cast(dict[str, JsonValue], _identity(conn, UUID(str(scope["tenant"])), native_identity))
        key = _canonical(identity)
        if key in sources:
            _fail("Q0 cohort 原生来源重复")
        sources[key] = (identity, _hash(raw_sha))
    conn.exec_driver_sql("RESET ROLE")
    if policy is None or not sources:
        _fail("Q0 cohort 原生策略来源缺失")
    return policy, sources


def _source_parameters(
    tenant: UUID, config_hash: str, identity: dict[str, JsonValue], raw_sha: str,
) -> dict[str, _ApprovalParameter]:
    """由已验证 identity 构造原 source 行参数，返回完整列值；非法身份字段时拒绝。"""
    return {
        "tenant": tenant, "hash": config_hash, "artifact": _cohort_uuid(identity["artifact_id"]),
        "version": _version(identity["artifact_version"]), "content": _hash(identity["artifact_content_sha256"]),
        "schema": cast(str, identity["schema_name"]), "schema_version": _version(identity["schema_version"]),
        "receipt_schema": cast(str, identity["producer_receipt_schema_name"]),
        "receipt_version": _version(identity["producer_receipt_schema_version"]),
        "receipt": _hash(identity["producer_receipt_sha256"]), "raw": _hash(raw_sha),
    }


def _approve_cohort_rows(
    conn: Connection, tenant: UUID, config_hash: str, sources: _SourcePlan, *, replay: bool,
) -> None:
    """核对完整来源计划并补齐原审批行；返回无值，重放缺行、已有异行或真实字节漂移时拒绝。"""
    approved = {_canonical(row) for row in conn.execute(_APPROVED_SOURCE_SET, {
        "tenant": tenant, "hash": config_hash,
    }).scalars()}
    if not approved <= sources.keys() or (replay and approved != sources.keys()):
        _fail("Q0 cohort 既有来源集合与完整闭包不符")
    for _, (identity, raw_sha) in sorted(sources.items()):
        actual, _, _, _ = _artifact(conn, tenant, identity)
        if sha256(actual).hexdigest() != raw_sha:
            _fail("Q0 cohort 来源实际字节漂移")
        params = _source_parameters(tenant, config_hash, identity, raw_sha)
        expected = tuple(params.values())
        stored = conn.execute(_SOURCE_ROW, params).one_or_none()
        if stored is None and not replay:
            conn.execute(_WRITE_SOURCE, params)
            stored = conn.execute(_SOURCE_ROW, params).one()
        if stored != expected:
            _fail("Q0 cohort 原审批行缺失或漂移")


def _cohort_closure(
    conn: Connection, scope: dict[str, _ApprovalParameter], policy: dict[str, JsonValue], phase: str,
) -> tuple[str, bytes, str]:
    """在原 owner 下重算完整 extended 闭包，返回阶段、字节及摘要；来源或阶段漂移时拒绝。"""
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
    for identity in conn.execute(_APPROVED_SOURCE_SET, scope).scalars():
        conn.execute(_SOURCE_APPROVED, {**scope, "identity": _json(identity)}).scalar_one()
    native_phase, body = conn.execute(_BUILD_MIXED_COHORT_CLOSURE, {
        **scope, "cohort_policy": _json(policy),
    }).one()
    conn.exec_driver_sql("RESET ROLE")
    if native_phase != phase or not isinstance(body, bytes) or not body:
        _fail("Q0 cohort 原生闭包阶段或字节不符")
    return phase, body, sha256(_MIXED_CLOSURE_DOMAIN + body).hexdigest()


def _retained_cohort_policy(conn: Connection, retained: Row) -> dict[str, JsonValue] | None:
    """解析既有闭包中的十字段 scope；返回 scope 或 legacy 的空值，字段或字节异常时拒绝。"""
    body = retained[1]
    if not isinstance(body, bytes) or not body:
        _fail("Q0 已封闭包字节不符")
    document = cast(dict[str, JsonValue], _object(conn.execute(_PARSE, {"raw": body}).scalar_one()))
    if "cohort_policy" not in document:
        return None
    policy = cast(dict[str, JsonValue], _object(document["cohort_policy"]))
    if policy.keys() != _COHORT_POLICY_KEYS:
        _fail("Q0 已封 cohort 策略范围不符")
    return policy


def _approve_cohort_sources(
    conn: Connection, args: Namespace, deployment: _ApprovalDeployment,
) -> dict[str, JsonValue]:
    """原子批准市场和完整 cohort 策略来源，返回持久闭包收据；legacy WORM、不同范围或来源漂移时回滚。"""
    tenant: UUID = args.tenant_id
    scope: dict[str, _ApprovalParameter] = {
        "tenant": tenant, "rule": _version(args.rule_version), "version": _version(args.config_version),
    }
    doc, roster, config_hash = _published(conn, scope, tenant, deployment.login, deployment.oid)
    phase = deployment.mixed_phase_sha256
    if _object(doc["producer"])["body_sha256"] not in _D2_BODY_SHAS or phase is None:
        _fail("Q0 cohort 来源审批需要完整 mixed 部署")
    scope["hash"] = config_hash
    cohort = _cohort_input(conn, args.cohort_file, tenant)
    policy, sources = _cohort_source_plan(conn, scope, cohort)
    for key in _source_closure(conn, tenant, doc, roster):
        identity = cast(dict[str, JsonValue], _identity(conn, tenant, conn.execute(_PARSE, {"raw": key}).scalar_one()))
        actual, _, _, _ = _artifact(conn, tenant, identity)
        planned = (identity, sha256(actual).hexdigest())
        if key in sources and sources[key] != planned:
            _fail("Q0 cohort 市场和策略来源字节矛盾")
        sources[key] = planned
    retained = conn.execute(_MIXED_CLOSURE, scope).one_or_none()
    if retained is not None:
        prior_policy = _retained_cohort_policy(conn, retained)
        if prior_policy is None or _canonical(prior_policy) != _canonical(policy):
            _fail("Q0 已封 legacy 闭包或 cohort 范围不可追加")
    _approve_cohort_rows(conn, tenant, config_hash, sources, replay=retained is not None)
    expected = _cohort_closure(conn, scope, policy, phase)
    if retained is None:
        native_phase, body, digest = expected
        conn.execute(_WRITE_MIXED_CLOSURE, {**scope, "phase": native_phase, "bytes": body, "digest": digest})
        retained = conn.execute(_MIXED_CLOSURE, scope).one()
    if retained != expected:
        _fail("Q0 已封 cohort 闭包与完整原生来源不符")
    return {
        "tenant_id": str(tenant), "config_hash": config_hash, "cohort_policy": policy,
        "source_count": len(sources), "phase_sha256": phase, "closure_sha256": expected[2],
    }


def _approve_source(conn: Connection, args: Namespace, deployment: _ApprovalDeployment) -> dict[str, JsonValue]:
    """核对并批准原来源，在同一审批根仅为齐全 mixed 闭包封存精确回执。"""
    tenant: UUID = args.tenant_id
    scope = {"tenant": tenant, "rule": _version(args.rule_version), "version": _version(args.config_version)}
    doc, roster, config_hash = _published(conn, scope, tenant, deployment.login, deployment.oid)
    producer_body = _object(doc["producer"])["body_sha256"]
    d2_body = producer_body in _D2_BODY_SHAS
    phase_sha = deployment.mixed_phase_sha256 if d2_body else None
    if d2_body and phase_sha is None:
        _fail("Q0 mixed 来源审批需要完整安装")
    raw_identity = _read_input(args.source_file)
    source = _identity(conn, tenant, conn.execute(_PARSE, {"raw": raw_identity}).scalar_one())
    identity_bytes = _canonical(source)
    closure = _source_closure(conn, tenant, doc, roster)
    if identity_bytes not in closure:
        _fail("Q0 原已发布配置没有到达此来源")
    actual, _, _, _ = _artifact(conn, tenant, source)
    raw_sha = _hash(args.inline_sha256)
    if sha256(actual).hexdigest() != raw_sha:
        _fail("Q0 原来源字节摘要不符")
    params = {"tenant": tenant, "hash": config_hash, "artifact": UUID(source["artifact_id"]),
              "version": source["artifact_version"], "content": source["artifact_content_sha256"],
              "schema": source["schema_name"], "schema_version": source["schema_version"],
              "receipt_schema": source["producer_receipt_schema_name"], "receipt_version": source["producer_receipt_schema_version"],
              "receipt": source["producer_receipt_sha256"], "raw": raw_sha}
    expected = tuple(params.values())
    if phase_sha is not None:
        closure_scope = {**scope, "hash": config_hash}
        retained = conn.execute(_MIXED_CLOSURE, closure_scope).one_or_none()
        if retained is not None:
            cohort_policy = _retained_cohort_policy(conn, retained)
            if cohort_policy is not None:
                # 旧命令只允许市场成员的完整只读重放，不能向 extended 闭包补写任何来源。
                if conn.execute(_SOURCE_ROW, params).one_or_none() != expected:
                    _fail("Q0 cohort 旧市场来源重放缺行或漂移")
                if retained != _cohort_closure(conn, closure_scope, cohort_policy, phase_sha):
                    _fail("Q0 cohort 旧市场来源重放闭包漂移")
                return {"tenant_id": str(tenant), "config_hash": config_hash, "artifact_id": source["artifact_id"],
                        "artifact_version": source["artifact_version"], "inline_bytes_sha256": raw_sha,
                        "producer_receipt_sha256": source["producer_receipt_sha256"]}
    if producer_body == _SELL_BODY_SHA:
        # SELL 的市场来源必须与完整同批策略一起封存，单项命令仅能重放。
        _fail("Q0 SELL 来源需要已封同批策略闭包")
    stored = conn.execute(_SOURCE_ROW, params).one_or_none()
    if stored is None:
        conn.execute(_WRITE_SOURCE, params)
        stored = conn.execute(_SOURCE_ROW, params).one()
    if stored != expected:
        _fail("Q0 原已审批来源与当前事实不符")

    approval_params = {"tenant": tenant, "hash": config_hash}
    approved = {identity_bytes}
    if phase_sha is not None:
        approved = {_canonical(row) for row in conn.execute(_APPROVED_SOURCE_SET, approval_params).scalars()}
        if identity_bytes not in approved or not approved <= closure:
            _fail("Q0 mixed 已批准集合超出原闭包或缺失本次来源")
    closure_scope = {**scope, "hash": config_hash}
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
    for approved_identity in sorted(approved):
        # 原 helper 逐一核对保留 artifact 的真实 inline SHA 和 producer receipt。
        conn.execute(_SOURCE_APPROVED, {**approval_params, "identity": approved_identity.decode("utf-8")}).scalar_one()
    mixed_closure = None
    if phase_sha is not None and approved == closure:
        native_phase, native_bytes = conn.execute(_BUILD_MIXED_CLOSURE, closure_scope).one()
        if native_phase != phase_sha or not isinstance(native_bytes, bytes) or not native_bytes:
            _fail("Q0 mixed 闭包的已部署阶段或原生字节不符")
        mixed_closure = (phase_sha, native_bytes, sha256(_MIXED_CLOSURE_DOMAIN + native_bytes).hexdigest())
    conn.exec_driver_sql("RESET ROLE")
    if mixed_closure is not None:
        retained = conn.execute(_MIXED_CLOSURE, closure_scope).one_or_none()
        if retained is None:
            phase, body, digest = mixed_closure
            conn.execute(_WRITE_MIXED_CLOSURE, {**closure_scope, "phase": phase, "bytes": body, "digest": digest})
            retained = conn.execute(_MIXED_CLOSURE, closure_scope).one()
        if retained != mixed_closure:
            _fail("Q0 mixed 已封闭包与当前原来源及字节不符")
    return {"tenant_id": str(tenant), "config_hash": config_hash, "artifact_id": source["artifact_id"],
            "artifact_version": source["artifact_version"], "inline_bytes_sha256": raw_sha,
            "producer_receipt_sha256": source["producer_receipt_sha256"]}


def _publish_or_activate(conn: Connection, args: Namespace) -> dict[str, object]:
    _publish_session(conn, args.database, args.tenant_id)
    if args.operation == "publish":
        ver = _version(args.artifact_version)
        raw = _read_input(args.config_file)
        r = conn.execute(_PUBLISH, {"tenant": args.tenant_id, "artifact": args.artifact_id,
                                   "artifact_version": ver, "raw": raw}).one()
        result = _returned_config(r, args.tenant_id)
        if (result["artifact_id"], result["artifact_version"], result["config_hash"], result["config_artifact_content_sha256"]) != (
            str(args.artifact_id), ver, _config_hash(raw), sha256(raw).hexdigest(),
        ):
            _fail("Q0 提交的配置与物理回执不符")
        return result

    expected = (args.expected_rule_version, args.expected_config_version, args.expected_row_version)
    if expected != (None, None, None):
        _version(expected[0])
        _version(expected[1])
        _version(expected[2], minimum=0)
    rule, version = _version(args.rule_version), _version(args.config_version)
    row = conn.execute(_ACTIVATE, {"tenant": args.tenant_id, "rule": rule, "version": version,
                                   "expected_rule": expected[0], "expected_config": expected[1], "expected_row": expected[2]}).one()
    result = _returned_config(row, args.tenant_id)
    if (result["producer_rule_version"], result["config_version"], result["is_current"]) != (rule, version, True):
        _fail("Q0 原配置激活回执不符")
    return result


def _approve_in_locked_root(engine: Engine, args: Namespace) -> dict[str, JsonValue]:
    """在同一物理连接先围住迁移，再提交 args 的原 Q0 审批。锁、事务或审批失败时报错。"""
    if not isinstance(engine.pool, NullPool):
        _fail("Q0 审批需要独立物理连接")
    source_approval = args.operation in ("approve-source", "approve-cohort-sources")
    with engine.connect() as conn:
        driver = require_idle_migration_connection(conn)
        # 前置 RC 根只验证原数据库/部署身份与锁，未读取任何审批事实。
        with conn.begin():
            p1._configure_transaction(conn, args.database, reentry=False)
            before, count, exclusive = _probe(conn, driver)
            if (count, exclusive) != (0, 0) or conn.exec_driver_sql(_APPROVAL_FENCE).scalar_one() is not True:
                _fail("Q0 审批无法获得原迁移锁")
            assert_migration_lock(conn, before)
            mixed = conn.execute(_HAS_MIXED_STAGE).scalar_one() is True

        # 会话排他锁跨根保留。业务根的首个快照一定晚于该锁的获取。
        with conn.begin():
            _configure_approval_transaction(conn, args.database, source_approval=source_approval or mixed)
            approval, count, exclusive = _probe(conn, driver)
            if (
                (approval.backend_pid, approval.database_oid) != (before.backend_pid, before.database_oid)
                or approval.top_xid8 == before.top_xid8
                or (count, exclusive) != (1, 1)
            ):
                _fail("Q0 审批物理根事务或锁身份漂移")
            deployment = _deployment(conn, args.tenant_id)
            if args.operation == "approve-cohort-sources":
                result = dict(_approve_cohort_sources(conn, args, deployment))
            else:
                approve = _approve_source if source_approval else _approve_release
                result = approve(conn, args, deployment)
            assert_migration_lock(conn, approval)
        # NullPool 在提交后关闭物理连接，异常回滚后也关闭。关闭会话释放该锁。
        return result


def main() -> int:
    """执行明确的安装或原 Q0 操作，仅输出已持久回执。"""
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("install", "approve-release", "approve-source", "approve-cohort-sources", "publish", "activate"):
        command = commands.add_parser(operation)
        command.add_argument("--database", required=True)
        command.add_argument("--tenant-id", type=UUID, required=True)
        if operation == "install":
            command.add_argument("--archive-root", type=Path, required=True)
            command.add_argument("--publisher", required=True)
        elif operation in ("approve-release", "publish"):
            command.add_argument("--artifact-id", type=UUID, required=True)
            command.add_argument("--artifact-version", type=int, required=True)
            command.add_argument("--config-file", type=Path, required=True)
        else:
            command.add_argument("--rule-version", type=int, required=True)
            command.add_argument("--config-version", type=int, required=True)
            if operation == "approve-source":
                command.add_argument("--source-file", type=Path, required=True)
                command.add_argument("--inline-sha256", required=True)
            elif operation == "approve-cohort-sources":
                command.add_argument("--cohort-file", type=Path, required=True)
            else:
                command.add_argument("--expected-rule-version", type=int)
                command.add_argument("--expected-config-version", type=int)
                command.add_argument("--expected-row-version", type=int)

    args = parser.parse_args()
    publish = args.operation in ("publish", "activate")
    try:
        dsn = environ.get(_PUBLISH_DSN if publish else _OWNER_DSN)
        if not dsn:
            raise ShadowResearchInstallError("缺少本次原 Q0 操作的专用 DSN")
        url = make_url(dsn)
        if url.drivername != _DRIVER:
            raise ShadowResearchInstallError("Q0 DSN 需要 PostgreSQL psycopg 驱动")
        engine = create_engine(url, poolclass=NullPool, hide_parameters=True, connect_args={"connect_timeout": 10})
        try:
            _verify_engine(engine, args.database)
            if args.operation == "install":
                source = install_shadow_o16_q0_owner(engine, args.database, args.archive_root, args.tenant_id, args.publisher)
                output = f"SHADOW_Q0_FILL_OWNER_INSTALLED {source}"
            elif publish:
                with engine.begin() as conn:
                    result = _publish_or_activate(conn, args)
                output = _json(result)
            else:
                output = _json(_approve_in_locked_root(engine, args))
        finally:
            engine.dispose()
    except ShadowResearchInstallError as error:
        print(error, file=stderr)
        return 2
    except (OSError, TypeError, ValueError, KeyError, SQLAlchemyError, PlatformMigrationAdmissionError):
        print("原 Q0 成交配置操作未确认", file=stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    # 原历史读者按固定 SQL 对象识别查询。模块命令和导入调用必须共用同一套原读者。
    from utils.install_shadow_o16_q0_owner import main as cli_main

    raise SystemExit(cli_main())
