"""以原生物理目录复验 O16 增量，并重建未改变的各前驱投影。"""

from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from re import DOTALL, MULTILINE, findall, fullmatch, search, sub
from re import compile as pattern

from sqlalchemy import Connection, TextClause, text
from sqlalchemy.engine import Row

from utils.install_shadow_research_staging import (
    _NO_PARAMETERS,
    _ROOT,
    _STAGED,
    ShadowResearchInstallError,
    _bundle_sha256,
    _read_sql,
)

_OWNER = "dayu_platform_function_owner"
_WRITER = "dayu_o16_capture_writer"
_RUNNER = "dayu_o16_cohort_executor"
_Q0_ROLES = ("dayu_shadow_fill_publisher", "dayu_shadow_fill_artifact_writer")
_SCHEMAS = (
    "dayu_shadow_bootstrap", "dayu_shadow_bootstrap_publish", "dayu_o08_stage", "dayu_o08_policy_source",
    "dayu_platform", "dayu_shadow_execution", "dayu_shadow_o16", "dayu_fill_control", "dayu_fill_source",
)
_ROLES = (*_Q0_ROLES, _WRITER)
_ENTRY = "dayu_shadow_o16.read_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)"
_PREFIX = "DAYU_SHADOW_O16_RUNTIME_V1"
_LOCATION = _ROOT / "dayu/investment/storage/sql/shadow_o16"
_RUNTIME_ASSETS = (
    ("cohort_history_v1.sql", "6ff8d9379a56ada15427d9cc605bedf06b7cf8774e30ecf3dad79862a3440f71"),
    ("cohort_runtime_v1.sql", "15ca72dc57bc976d04f46ac30bfc4a21f22ae492524c9dff8b712358b771582d"),
)
_G02_BRIDGE = ("g02-native-opening-bridge.sql", "0435fc993b01d9adb95bb463241b17811dcd11503b7754b9574f8f0325c4a56c")
_QUOTE_NAME = "dayu_platform.quote_pg_retained_canonical_string_v1"
_QUOTE_SIGNATURE = _QUOTE_NAME + "(text)"
_QUOTE_BEFORE_SHA = "6bc7fa610565948c489f0c37139fef2151396cfb7e91e80cac39323ccfc0d86b"
_QUOTE_AFTER_SHA = "6cd84d32f63f15f9f1961e415b74990a35c27b31fd3a6a1f44cd4d36be06b4f3"
_QUOTE_TRANSITION_SHA = "ba9cd134cbe362f6b4469f138d4161cf1be938a0c3a7cb4a066c35d2c520ffc1"
_QUOTE_EDGE = pattern(
    r"\s+jsonb_build_array\(jsonb_build_array\(\$before\$(.*?)\$before\$,\$after\$(.*?)\$after\$",
    DOTALL,
)
_CREATES = pattern(
    r"^CREATE FUNCTION ([a-z0-9_]+\.[a-z0-9_]+)\((.*?)\)\s+RETURNS\s+(.*?)\s+"
    r"LANGUAGE\s+([a-z]+)(.*?)\bAS\s+(\$[a-z0-9_]*\$)(.*?)\6;",
    MULTILINE | DOTALL,
)
_TYPE_ALIASES = {
    "int8": "bigint", "int4": "integer", "bpchar": "character", "char": "character", "varchar": "character varying",
    "timestamptz": "timestamp with time zone", "bool": "boolean",
}
_POLICY_TENANT = "((tenant_id)::text = current_setting('app.tenant_id'::text, true))"
_POLICY_ARMS = ("((arm_code)::text = ANY ((ARRAY['Q0'::character varying, 'A1'::character varying, "
                "'A2'::character varying])::text[]))")
_POLICY_ARTIFACT = ("(schema_version = 1) AND (artifact_version = 1) AND ((content_mode)::text = 'INLINE'::text) "
                    "AND ((media_type)::text = 'application/json'::text)")
_POLICIES = {
    "dayu_platform.baseline_allocation_batches.o16_baseline_q22_writer": f"({_POLICY_TENANT} AND {_POLICY_ARMS})",
    "dayu_platform.baseline_allocation_lines.o16_baseline_q23_writer": f"({_POLICY_TENANT} AND {_POLICY_ARMS})",
    "dayu_platform.quant_artifacts.o16_capture_writer_scope": (
        f"({_POLICY_TENANT} AND ((schema_name)::text = 'investment.own-economic-capture'::text) AND {_POLICY_ARTIFACT})"
    ),
    "dayu_platform.quant_artifacts.o16_baseline_q02_writer": (
        f"({_POLICY_TENANT} AND (((schema_name)::text = 'investment.baseline-input-snapshot'::text) AND {_POLICY_ARTIFACT}))"
    ),
}
# 由隔离 PostgreSQL 16.14 复验的 exact read 缺口，安装不自适应增加列。
_OPENING_READ = {
    "quant_decision_batches": (
        "batch_cutoff_at", "created_at", "eligible_unit_count", "execution_closed_at", "execution_failure_code",
        "execution_row_version", "execution_state", "expected_slot_count", "expected_unit_count",
        "ineligible_expected_proposal_line_count", "ineligible_expected_treatment_count",
        "ineligible_finalization_receipt_id", "ineligible_finalization_receipt_sha256",
        "ineligible_finalization_receipt_version", "ineligible_finalization_row_version",
        "ineligible_finalization_state", "ineligible_finalized_at", "ineligible_proposal_line_root_sha256",
        "ineligible_treatment_root_sha256", "ineligible_unit_count", "input_row_version", "sealed_at",
        "slot_manifest_root_sha256", "unit_manifest_root_sha256",
    ),
    "shadow_portfolios": (
        "arm_code", "arm_id", "base_currency", "created_at", "experiment_config_sha256", "experiment_id",
        "experiment_version", "funding_artifact_content_sha256", "funding_artifact_id", "funding_artifact_state",
        "funding_artifact_version", "funding_schema_name", "funding_schema_version", "head_economic_commit_ordinal",
        "head_economic_commit_sha256", "head_economic_manifest_root_sha256", "opening_artifact_content_sha256",
        "opening_artifact_id", "opening_artifact_state", "opening_artifact_version", "opening_manifest_sha256",
        "opening_schema_name", "opening_schema_version", "portfolio_id", "portfolio_sha256", "portfolio_version",
        "row_version", "state", "tenant_id",
    ),
    "shadow_cash_accounts": (
        "arm_code", "arm_id", "balance_minor", "cash_account_id", "created_at", "created_candidate_id",
        "created_decision_batch_id", "created_decision_batch_sha256", "created_decision_batch_version",
        "created_effect_bundle_id", "created_effect_bundle_sha256", "created_effect_bundle_version",
        "created_effect_kind", "created_effect_ordinal", "created_execution_window_id", "created_security_id",
        "created_unit_id", "created_unit_sha256", "created_unit_version", "creation_origin", "currency",
        "experiment_config_sha256", "experiment_id", "experiment_version", "last_candidate_id",
        "last_decision_batch_id", "last_decision_batch_sha256", "last_decision_batch_version",
        "last_effect_bundle_id", "last_effect_bundle_sha256", "last_effect_bundle_version", "last_effect_kind",
        "last_effect_ordinal", "last_execution_window_id", "last_security_id", "last_unit_id", "last_unit_sha256",
        "last_unit_version", "ledger_cursor", "portfolio_id", "portfolio_sha256", "portfolio_version",
        "projection_sha256", "reserved_minor", "row_version", "tenant_id",
    ),
}
_LOCKED_OPENING = ("shadow_portfolios", "shadow_cash_accounts", "shadow_position_lots")
_OPENING_PARENT_NAMES = ("quant_decision_batches", *_LOCKED_OPENING)
_LOCK_POLICY = "o16_opening_owner_lock_only_v1"
_OPENING_POLICY_NAMES = tuple(f"dayu_platform.{name}.{_LOCK_POLICY}" for name in _LOCKED_OPENING)
_POLICY_NAMES = (*_POLICIES, *_OPENING_POLICY_NAMES)
_ORIGINAL_TENANT = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = tenant_id)"
_OWNER_READ = f"{_OWNER}=r/postgres"
_OWNER_UPDATE = f"{_OWNER}=w/postgres"
_OWNER_READ_UPDATE = f"{_OWNER}=rw/postgres"
_WRITER_UPDATE = f"{_WRITER}=w/postgres"
_ARTIFACT = "dayu_platform.quant_artifacts"
_BATCHES = "dayu_platform.baseline_allocation_batches"
_LINES = "dayu_platform.baseline_allocation_lines"
_ARTIFACT_LEGACY = (
    "postgres=arwdDxt/postgres", "dayu_platform_app=r/postgres", "dayu_platform_audit=r/postgres",
    "dayu_o02_o08_artifact_writer=r/postgres",
)
_ARTIFACT_COLUMNS = (f"{_OWNER}=arw/postgres", "dayu_o02_o08_artifact_writer=aw/postgres")
_OLD_SCHEMA_ACL = (
    "postgres=UC/postgres", "dayu_platform_app=U/postgres", "dayu_platform_audit=U/postgres",
    f"{_OWNER}=U/postgres", "dayu_platform_system_executor=U/postgres", "dayu_o02_o08_artifact_writer=U/postgres",
    "dayu_r21_approval_writer=U/postgres", "dayu_shadow_fill_artifact_writer=U/postgres",
)
_EVIDENCE_READ = {
    "quant_input_snapshots": ("manifest_bytes", "row_version", "input_schema_name", "input_schema_version"),
    "quant_market_event_snapshots": ("manifest_bytes", "row_version", "event_policy_sha256"),
    "quant_evidence_bundles": ("manifest_bytes", "sealed_at", "created_at", "expected_item_count"),
    "quant_evidence_bundle_items": (
        "tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256", "item_ordinal",
        "artifact_id", "artifact_version", "artifact_content_sha256", "extraction_identity_bytes",
        "extraction_identity_sha256", "evidence_at", "item_sha256", "created_at",
    ),
}
_LEGACY_ACL: dict[str, tuple[tuple[str, ...] | None, tuple[str, ...]]] = {
    "schema:dayu_platform": (_OLD_SCHEMA_ACL, (*_OLD_SCHEMA_ACL, f"{_WRITER}=U/postgres")),
    f"relation:{_ARTIFACT}": (_ARTIFACT_LEGACY, (*_ARTIFACT_LEGACY, f"{_WRITER}=ar/postgres")),
    **{f"relation:{name}": (_ARTIFACT_LEGACY[:3], (*_ARTIFACT_LEGACY[:3], f"{_WRITER}=ar/postgres", _OWNER_READ))
       for name in (_BATCHES, _LINES)},
    **{f"column:{_ARTIFACT}.{name}": ((*_ARTIFACT_COLUMNS, grant), (*_ARTIFACT_COLUMNS, grant, _WRITER_UPDATE))
       for name, grant in (
           ("state", "dayu_shadow_fill_artifact_writer=arw/postgres"),
           ("row_version", "dayu_shadow_fill_artifact_writer=arw/postgres"),
           ("sealed_at", "dayu_shadow_fill_artifact_writer=w/postgres"),
       )},
    f"column:{_BATCHES}.state": ((_OWNER_READ,), (_OWNER_READ, _WRITER_UPDATE)),
    f"column:{_BATCHES}.row_version": (None, (_WRITER_UPDATE,)),
    f"column:{_BATCHES}.sealed_at": (None, (_WRITER_UPDATE,)),
    **{f"column:dayu_platform.{table}.{name}": (None, (_OWNER_READ,))
       for table, names in _EVIDENCE_READ.items() for name in names},
    "column:dayu_platform.quant_evidence_bundles.row_version": ((f"{_OWNER}=w/postgres",), (f"{_OWNER}=rw/postgres",)),
    **{f"column:dayu_platform.{table}.{name}": (None, (_OWNER_READ,))
       for table, names in _OPENING_READ.items() for name in names},
    "column:dayu_platform.quant_decision_batches.input_row_version": ((_OWNER_UPDATE,), (_OWNER_READ_UPDATE,)),
    "column:dayu_platform.shadow_position_lots.row_version": ((_OWNER_READ,), (_OWNER_READ_UPDATE,)),
    "column:dayu_platform.shadow_portfolios.row_version": (None, (_OWNER_READ_UPDATE,)),
    "column:dayu_platform.shadow_cash_accounts.row_version": (None, (_OWNER_READ_UPDATE,)),
}
_FINGERPRINT = """
    SELECT encode(sha256(convert_to(
        string_agg(kind || ':' || definition::text,chr(10) ORDER BY kind COLLATE "C",definition::text COLLATE "C"),
        'UTF8'
    )),'hex') FROM objects
"""

# 共享原安装串行化。kind 和 definition 保持原 PostgreSQL JSONB 字节及 C 排序。
_OBJECTS = """
    WITH ns AS (
        SELECT n.* FROM pg_namespace n WHERE nspname::text=ANY(:schemas)
    ), rel AS (
        SELECT c.*,n.nspname AS scope_name FROM pg_class c JOIN ns n ON n.oid=c.relnamespace
    ), catalogue(kind, name, acl_path, definition) AS (
        SELECT 'schema',n.nspname::text,ARRAY['nspacl'],to_jsonb(n) FROM ns n
        UNION ALL SELECT 'function',concat(n.nspname,'.',p.proname),NULL,to_jsonb(p)
            FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace
        -- relacl precedes reloptions in the original zero-based JSONB relation row.
        UNION ALL SELECT 'relation',concat(c.scope_name,'.',c.relname),ARRAY['15'],jsonb_build_array(
            c.oid,c.relname,c.relnamespace,c.reltype,c.reloftype,c.relowner,c.relam,c.relpersistence,c.relkind,
            c.relnatts,c.relchecks,c.relrowsecurity,c.relforcerowsecurity,c.relreplident,c.relispartition,
            c.relacl,c.reloptions
        ) FROM rel c
        UNION ALL SELECT 'column',concat(c.scope_name,'.',c.relname,'.',a.attname),ARRAY['attacl'],to_jsonb(a)
            FROM pg_attribute a JOIN rel c ON c.oid=a.attrelid WHERE a.attnum > 0
        UNION ALL SELECT 'default',NULL,NULL,to_jsonb(a) FROM pg_attrdef a JOIN rel c ON c.oid=a.adrelid
        UNION ALL SELECT 'type',NULL,NULL,to_jsonb(t) FROM pg_type t JOIN ns n ON n.oid=t.typnamespace
        UNION ALL SELECT 'policy',concat(c.scope_name,'.',c.relname,'.',p.polname),NULL,to_jsonb(p)
            FROM pg_policy p JOIN rel c ON c.oid=p.polrelid
        UNION ALL SELECT 'trigger',NULL,NULL,to_jsonb(t) FROM pg_trigger t JOIN rel c ON c.oid=t.tgrelid
        UNION ALL SELECT 'constraint',NULL,NULL,to_jsonb(k) FROM pg_constraint k JOIN ns n ON n.oid=k.connamespace
        UNION ALL SELECT 'index',NULL,NULL,to_jsonb(i) FROM pg_index i JOIN rel c ON c.oid=i.indrelid
        UNION ALL SELECT 'principal',r.rolname::text,NULL,jsonb_build_array(r.oid,r.rolname,r.rolsuper,r.rolinherit,r.rolcreaterole,
            r.rolcreatedb,r.rolcanlogin,r.rolreplication,r.rolbypassrls)
        FROM pg_roles r WHERE r.rolname::text=ANY(:roles)
    )
"""
CATALOG = text(_OBJECTS + ", objects AS (SELECT kind,definition FROM catalogue)" + _FINGERPRINT)
_PROJECTED = text(_OBJECTS + """
    , acl AS (
        SELECT key,value FROM jsonb_each(CAST(:legacy AS jsonb))
    ), objects AS (
        SELECT kind,CASE
            WHEN kind='function' AND name=:quote_name AND definition->>'oid'=:quote_oid THEN
                jsonb_set(definition,ARRAY['prosrc'],to_jsonb(CAST(:quote_predecessor AS text)),false)
            WHEN acl.key IS NOT NULL THEN jsonb_set(definition,acl_path,acl.value,false)
            ELSE definition END AS definition
        FROM catalogue LEFT JOIN acl ON acl.key=kind||':'||name
        WHERE (kind <> 'function' OR NOT name=ANY(:routines))
          AND (kind <> 'policy' OR NOT name=ANY(:policies))
          AND (kind <> 'principal' OR name<>:writer)
    )
""" + _FINGERPRINT)
_ACTUAL_ACL = text(_OBJECTS + """
    SELECT kind||':'||name,definition#>acl_path FROM catalogue
    WHERE acl_path IS NOT NULL AND (kind||':'||name)=ANY(:keys)
""")
_ACTUAL_POLICIES = text("""
    SELECT n.nspname||'.'||c.relname||'.'||p.polname,p.polcmd,p.polpermissive,
           ARRAY(SELECT pg_get_userbyid(x) FROM unnest(p.polroles) x),
           pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)
    FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname||'.'||c.relname||'.'||p.polname=ANY(:names)
""")
_OPENING_PARENTS = text("""
    SELECT t.relname::text,t.relkind::text,t.relpersistence::text,pg_get_userbyid(t.relowner),
           t.relrowsecurity,t.relforcerowsecurity,has_any_column_privilege(:owner,t.oid,'UPDATE'),
           p.polcmd::text,p.polpermissive,
           ARRAY(SELECT pg_get_userbyid(x) FROM unnest(p.polroles) x),
           pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)
    FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
    JOIN pg_policy p ON p.polrelid=t.oid AND p.polname='tenant_isolation'
    WHERE n.nspname='dayu_platform' AND t.relname::text=ANY(:relations)
""")
_QUOTE_CATALOG = text("""
    SELECT p.oid,p.prosrc,pg_get_functiondef(p.oid),to_jsonb(p)-'prosrc',
           p.proowner=to_regrole(:owner) AND l.lanname='plpgsql'
           AND p.prokind='f' AND p.provolatile='i' AND p.proparallel='s' AND p.prosecdef
           AND NOT (p.proretset OR p.proisstrict OR p.proleakproof)
           AND p.prorettype='pg_catalog.text'::regtype AND p.proargnames=ARRAY['p_value']
           AND p.pronargs=1 AND p.pronargdefaults=0 AND p.procost=100 AND p.prorows=0
           AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
           AND to_jsonb(p.proacl)=jsonb_build_array(CAST(:acl AS text)) AS exact_shape
    FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(:signature)
""")
_ACTUAL_ROUTINES = text("""
    SELECT n.nspname||'.'||p.proname,pg_get_function_identity_arguments(p.oid),pg_get_function_result(p.oid),
           encode(sha256(convert_to(p.prosrc,'UTF8')),'hex'),l.lanname,p.provolatile::text,p.prosecdef,
           pg_get_userbyid(p.proowner),coalesce(p.proconfig,ARRAY[]::text[]),to_jsonb(p.proacl),
           p.prokind='f' AND p.proparallel='u' AND NOT p.proleakproof AND NOT p.proisstrict
             AND p.procost=100 AND p.prorows=CASE WHEN p.proretset THEN 1000 ELSE 0 END,
           COALESCE(pg_get_expr(p.proargdefaults,0),'')
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_language l ON l.oid=p.prolang
    WHERE n.nspname||'.'||p.proname=ANY(:names)
""")
_ROLE = text("""
    SELECT r.rolvaliduntil IS NULL AND r.rolconnlimit=-1
       AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
       AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE r.oid IN (m.roleid,m.member))
    FROM pg_roles r WHERE r.rolname=:writer
""")
_NO_DEFAULT_ACL = text("""
    SELECT NOT EXISTS (
        SELECT FROM pg_default_acl a LEFT JOIN pg_namespace n ON n.oid=a.defaclnamespace
        WHERE a.defaclrole=(SELECT oid FROM pg_roles WHERE rolname=current_user)
          AND a.defaclobjtype='f' AND (a.defaclnamespace=0 OR n.nspname=ANY(:schemas))
    )
""")
MARKER = text("SELECT obj_description(to_regprocedure(:entry),'pg_proc')")
_PREDECESSORS = text("""
    SELECT obj_description(to_regnamespace('dayu_o08_stage'),'pg_namespace'),
           obj_description(to_regnamespace('dayu_shadow_o16'),'pg_namespace'),
           obj_description(to_regnamespace('dayu_fill_control'),'pg_namespace'),b.tenant_id,b.login_oid,b.login_name
    FROM dayu_shadow_o16.principal_bindings_v1 b JOIN pg_roles r ON (r.oid,r.rolname)=(b.login_oid,b.login_name)
    JOIN pg_auth_members m ON m.member=r.oid AND m.roleid='dayu_o16_cohort_executor'::regrole
    WHERE b.access_kind='O16_RUN' AND r.rolcanlogin AND r.rolinherit
      AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
      AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
      AND NOT EXISTS (SELECT FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
""")


@dataclass(frozen=True, slots=True)
class _Routine:
    """只保存从原 SQL 解析出的 ABI、正文、角色及执行属性。"""

    arguments: str
    returns: str
    body_sha256: str
    language: str
    volatility: str
    definer: bool
    owner: str
    settings: tuple[str, ...]
    acl: tuple[str, ...]
    defaults: str


@dataclass(frozen=True, slots=True)
class _QuoteTransition:
    """从原 G02 资产固定的唯一前后文本锚点。"""

    before: str
    after: str


@dataclass(frozen=True, slots=True)
class RuntimeCatalog:
    """固定原 DDL、O16 新例程和原 G02 字符串快路径。"""

    scripts: tuple[str, ...]
    routines: dict[tuple[str, str], _Routine]
    quote: _QuoteTransition
    source_sha256: str

    @property
    def names(self) -> list[str]:
        """返回唯一例程名列表，用于检测同名越权重载。"""
        return sorted({name for name, _ in self.routines})


def _types(value: str) -> str:
    """将经审源的内置 SQL 类型拼写归一为原 PostgreSQL ABI 拼写。"""
    native = sub(r"\b(?:pg_catalog\.)?(int8|int4|bpchar|char|varchar|timestamptz|bool)\b",
                 lambda match: _TYPE_ALIASES[match[1]], value.replace("pg_catalog.", ""))
    # pg_proc 仅保存类型 OID。两处历史币种输出的 character(3) 在例程 ABI 中为 character。
    native = sub(r"\bcharacter\(3\)", "character", native)
    return sub(r"(?:\[\])+", "[]", native)


def _fields(spec: str) -> tuple[str, str]:
    """归一 named 参数及原 SQL 常量默认值，拒绝新未固定类型。"""
    fields, defaults = [], []
    for source in spec.split(",") if spec.strip() else ():
        source = " ".join(source.split())
        field, _, default = source.partition(" DEFAULT ")
        fields.append(_types(field))
        if default in ("false", "true"):
            defaults.append(default)
        elif default == "NULL":
            defaults.append("NULL::" + fields[-1].split(" ", 1)[1])
        elif default:
            raise ShadowResearchInstallError("O16 新例程默认值未固定")
    return ", ".join(fields), ", ".join(defaults)


def _routine_source(source: str) -> dict[tuple[str, str], _Routine]:
    """解析信任资产中的每个新函数，签名不重复，全部具已知角色与配置。"""
    result: dict[tuple[str, str], _Routine] = {}
    for name, spec, returns, language, header, _, body in _CREATES.findall(source):
        args, defaults = _fields(spec)
        if returns.startswith("TABLE"):
            returns = "TABLE(" + _fields(returns[returns.index("(") + 1:returns.rindex(")")])[0] + ")"
        else:
            returns = _types(" ".join(returns.split()))
        modes = findall(r"\b(?:IMMUTABLE|STABLE|VOLATILE)\b", header)
        if len(modes) != 1 or (name, args) in result or language not in ("sql", "plpgsql"):
            raise ShadowResearchInstallError("O16 新例程源签名不闭合")
        volatility = modes[0][0].lower()
        definer = "SECURITY DEFINER" in header
        settings_match = search(r"SET search_path\s*=\s*(.*?)\s+SET row_security\s*=\s*on", header, DOTALL)
        if settings_match is None or settings_match[1].replace(" ", "") != "pg_catalog,pg_temp":
            raise ShadowResearchInstallError("O16 新例程源搜索路径未固定")
        settings = ["search_path=pg_catalog, pg_temp", "row_security=on"]
        settings.extend(f"{key}={value}" for key, value in findall(r"SET (TimeZone|DateStyle)='([^']+)'", header))
        owner = _WRITER if name in (
            "dayu_platform._write_staged_o16_baseline_rows_v1", "dayu_platform._write_staged_o16_capture_q02_v1",
        ) else _OWNER
        acl = [f"{owner}=X/{owner}"]
        if owner == _WRITER:
            acl.append(f"{_OWNER}=X/{owner}")
        if name in ("dayu_shadow_o16.read_cohort_v1", "dayu_shadow_o16.materialize_cohort_v1"):
            acl.append(f"{_RUNNER}=X/{owner}")
        result[name, args] = _Routine(
            args, returns, sha256(body.encode()).hexdigest(), language, volatility, definer, owner, tuple(settings),
            tuple(acl), defaults,
        )
    if len(result) != len(findall(r"^CREATE FUNCTION ", source, MULTILINE)):
        raise ShadowResearchInstallError("O16 原例程源解析不完整")
    return result


def _load_quote_transition() -> _QuoteTransition:
    """从固定 G02 资产取唯一 quote 变换。签名、全文或锚点不符时拒绝。"""
    bridge = _read_sql(_STAGED / _G02_BRIDGE[0], _G02_BRIDGE[1])
    signature = f"'{_QUOTE_SIGNATURE}','{_QUOTE_BEFORE_SHA}','{_QUOTE_AFTER_SHA}',"
    if bridge.count(signature) != 1:
        raise ShadowResearchInstallError("O16 原 G02 编码后继签名不符")
    start = bridge.index(signature)
    match = _QUOTE_EDGE.match(bridge, start + len(signature))
    if match is None or sha256(bridge[start:match.end()].encode()).hexdigest() != _QUOTE_TRANSITION_SHA:
        raise ShadowResearchInstallError("O16 原 G02 编码后继锚点不符")
    return _QuoteTransition(match[1], match[2])


def load_runtime_catalog(assets: tuple[tuple[str, str], ...], ordered_sha256: str) -> RuntimeCatalog:
    """核十四项原源、新 SQL 与 G02 后继，任一检查失配时拒绝。"""
    original = tuple(_read_sql(_STAGED / name, digest) for name, digest in assets)
    if len(original) != 14 or _bundle_sha256(original) != ordered_sha256:
        raise ShadowResearchInstallError("O16 原十四项有序源不符")
    selected = original[:4] + original[6:]
    original_routines = _routine_source("\n".join(selected))
    if len(original_routines) != 44:
        raise ShadowResearchInstallError("O16 原十二项实际新增例程目录不符")
    added = tuple(_read_sql(_LOCATION / name, digest) for name, digest in _RUNTIME_ASSETS)
    new_routines = _routine_source("\n".join(added))
    if len(new_routines) != 17 or original_routines.keys() & new_routines.keys() or any(
        not name.startswith("dayu_shadow_o16.") for name, _ in new_routines
    ):
        raise ShadowResearchInstallError("O16 私有例程范围不符")
    scripts = (*selected, *added)
    quote = _load_quote_transition()
    source_sha = _bundle_sha256((_bundle_sha256(scripts), _G02_BRIDGE[1], _QUOTE_TRANSITION_SHA))
    return RuntimeCatalog(scripts, {**original_routines, **new_routines}, quote, source_sha)


def _catalog_digest(conn: Connection, query: TextClause, schemas: tuple[str, ...], roles: tuple[str, ...],
                    parameters: dict[str, list[str] | str] | None = None) -> str:
    """用 conn 读取阶段固定 schemas/roles 的原物理摘要，空目录或形状错误拒绝。"""
    value = conn.execute(query, {"schemas": list(schemas), "roles": list(roles), **(parameters or {})}).scalar_one()
    if type(value) is not str or fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ShadowResearchInstallError("O16 物理目录摘要不符")
    return value


def _quote_snapshot(conn: Connection, *, installed: bool) -> Row:
    """读取唯一原 quote 的实际 ABI、标记、正文及权限，阶段失配时拒绝。"""
    expected = _QUOTE_AFTER_SHA if installed else _QUOTE_BEFORE_SHA
    row = conn.execute(_QUOTE_CATALOG, {
        "signature": _QUOTE_SIGNATURE, "owner": _OWNER, "acl": f"{_OWNER}=X/{_OWNER}",
    }).one_or_none()
    if row is None or row.exact_shape is not True or sha256(row.prosrc.encode()).hexdigest() != expected:
        raise ShadowResearchInstallError("O16 原保留编码前驱或后继漂移")
    return row


def _replace_quote(source: str, before: str, after: str, expected: str) -> str:
    """把单一确切文本锚点前换或反换，并核 expected 内容 SHA。失配时拒绝。"""
    if source.count(before) != 1:
        raise ShadowResearchInstallError("O16 原保留编码变换锚点不唯一")
    result = source.replace(before, after, 1)
    if sha256(result.encode()).hexdigest() != expected:
        raise ShadowResearchInstallError("O16 原保留编码变换正文不符")
    return result


def install_canonical_quote(conn: Connection, runtime: RuntimeCatalog) -> None:
    """在安装根 conn 原 OID 上执行受审 G02 quote 更新。任何额外目录改动均拒绝。"""
    oid, original, definition, metadata, _ = _quote_snapshot(conn, installed=False)
    successor = _replace_quote(original, runtime.quote.before, runtime.quote.after, _QUOTE_AFTER_SHA)
    if not definition.startswith("CREATE OR REPLACE FUNCTION ") or definition.count(original) != 1:
        raise ShadowResearchInstallError("O16 原保留编码定义范围不符")
    conn.exec_driver_sql(definition.replace(original, successor, 1), execution_options=_NO_PARAMETERS)
    new_oid, new_body, _, new_metadata, _ = _quote_snapshot(conn, installed=True)
    if (new_oid, new_body, new_metadata) != (oid, successor, metadata):
        raise ShadowResearchInstallError("O16 原保留编码变换改变原 ABI 或授权")


def prior_catalog_digest(conn: Connection, schemas: tuple[str, ...], roles: tuple[str, ...],
                         runtime: RuntimeCatalog | None) -> str:
    """在同根重算指定老阶段。runtime 只能来自已复验的当前物理 phase。"""
    if runtime is None:
        return _catalog_digest(conn, CATALOG, schemas, roles)
    oid, successor, _, _, _ = _quote_snapshot(conn, installed=True)
    predecessor = _replace_quote(successor, runtime.quote.after, runtime.quote.before, _QUOTE_BEFORE_SHA)
    return _catalog_digest(conn, _PROJECTED, schemas, roles, {
        "legacy": dumps({key: pair[0] for key, pair in _LEGACY_ACL.items()}),
        "routines": runtime.names, "policies": list(_POLICY_NAMES), "writer": _WRITER,
        "quote_name": _QUOTE_NAME, "quote_oid": str(oid), "quote_predecessor": predecessor,
    })


def _verify_acl(conn: Connection, *, installed: bool) -> None:
    """按 exact 原序、NULL 与列路径验证当前阶段 ACL；未知变动拒绝。"""
    rows = conn.execute(_ACTUAL_ACL, {"schemas": ["dayu_platform"], "roles": [], "keys": list(_LEGACY_ACL)})
    expected = {key: pair[installed] for key, pair in _LEGACY_ACL.items()}
    actual = {key: None if acl is None else tuple(acl) for key, acl in rows}
    if actual != expected:
        raise ShadowResearchInstallError("O16 原目录授权差量漂移")


def _verify_opening_parents(conn: Connection, *, installed: bool) -> None:
    """重证四张表的原租户策略和 owner 上锁列。首次装配拒绝现有经济更新权限。"""
    rows = tuple(conn.execute(_OPENING_PARENTS, {"owner": _OWNER, "relations": list(_OPENING_PARENT_NAMES)}))
    expected = {
        (
            name, "r", "p", "postgres", True, True, installed or name not in _LOCKED_OPENING,
            "*", True, ("dayu_platform_app", _OWNER), _ORIGINAL_TENANT, _ORIGINAL_TENANT,
        )
        for name in _OPENING_PARENT_NAMES
    }
    if len(rows) != len(expected) or {(*row[:9], tuple(row[9]), *row[10:]) for row in rows} != expected:
        raise ShadowResearchInstallError("O16 原开仓表读锁或租户策略漂移")


def verify_runtime_absent(conn: Connection, runtime: RuntimeCatalog) -> None:
    """拒绝未标记的部分装配和可能隐式扩大权限的安装默认项。"""
    _quote_snapshot(conn, installed=False)
    _verify_acl(conn, installed=False)
    _verify_opening_parents(conn, installed=False)
    if (
        conn.execute(_ROLE, {"writer": _WRITER}).one_or_none() is not None
        or conn.execute(_ACTUAL_ROUTINES, {"names": runtime.names}).first() is not None
        or conn.execute(_ACTUAL_POLICIES, {"names": list(_POLICY_NAMES)}).first() is not None
        or conn.execute(_NO_DEFAULT_ACL, {"schemas": ["dayu_platform", "dayu_shadow_execution", "dayu_shadow_o16"]}).scalar_one()
           is not True
    ):
        raise ShadowResearchInstallError("O16 发现部分目录或越权默认授权")


def _verify_runtime(conn: Connection, runtime: RuntimeCatalog) -> str:
    """独立复验所有原值和准确新增 delta，再返回当前物理阶段摘要。"""
    _quote_snapshot(conn, installed=True)
    _verify_acl(conn, installed=True)
    _verify_opening_parents(conn, installed=True)
    if conn.execute(_ROLE, {"writer": _WRITER}).scalar_one_or_none() is not True:
        raise ShadowResearchInstallError("O16 原 capture writer 身份失配")
    actual_policies = {
        key: (command, permissive, roles, using, check)
        for key, command, permissive, roles, using, check in conn.execute(_ACTUAL_POLICIES, {"names": list(_POLICY_NAMES)})
    }
    expected_policies = {
        **{key: ("*", True, [_WRITER], expr, expr) for key, expr in _POLICIES.items()},
        **{key: ("w", False, [_OWNER], "true", "false") for key in _OPENING_POLICY_NAMES},
    }
    if actual_policies != expected_policies:
        raise ShadowResearchInstallError("O16 原受限写入策略漂移")
    rows = tuple(conn.execute(_ACTUAL_ROUTINES, {"names": runtime.names}))
    actual = {
        (name, args): _Routine(args, returns, digest, lang, volatility, definer, owner, tuple(settings), tuple(acl or ()), defaults)
        for name, args, returns, digest, lang, volatility, definer, owner, settings, acl, _, defaults in rows
    }
    if len(rows) != len(actual) or actual != runtime.routines or any(row[-2] is not True for row in rows):
        raise ShadowResearchInstallError("O16 原执行例程正文、身份或最小权限不符")
    return _catalog_digest(conn, CATALOG, _SCHEMAS, _ROLES)


def read_runtime_marker(conn: Connection) -> str | None:
    """读取原生 exact 入口的阶段标记；格式错误由实物复验拒绝。"""
    return conn.execute(MARKER, {"entry": _ENTRY}).scalar_one()


def runtime_marker(conn: Connection, runtime: RuntimeCatalog) -> str:
    """按主体验证、原三层标记和物理运行 delta 重制唯一标记。"""
    row = conn.execute(_PREDECESSORS).one()
    if not all(item is not None for item in row):
        raise ShadowResearchInstallError("O16 运行根前驱不完整")
    previous = sha256("\0".join(map(str, row)).encode()).hexdigest()
    digest = _verify_runtime(conn, runtime)
    return f"{_PREFIX}:{runtime.source_sha256}:{previous}:{digest}"


def verify_installed_runtime(conn: Connection, assets: tuple[tuple[str, str], ...], ordered_sha256: str) -> RuntimeCatalog | None:
    """早期入口在运行层已装时先逐项复验，才允许按 exact 差量投影此前目录。"""
    marker = read_runtime_marker(conn)
    if marker is None:
        return None
    runtime = load_runtime_catalog(assets, ordered_sha256)
    if marker != runtime_marker(conn, runtime):
        raise ShadowResearchInstallError("O16 运行层物理目录漂移")
    return runtime


def seal_runtime_catalog(conn: Connection, runtime: RuntimeCatalog) -> None:
    """以同一锁事务的实际目录生成并读回本次运行层标记，缺失或不符则拒绝。"""
    marker = runtime_marker(conn, runtime)
    conn.exec_driver_sql(f"COMMENT ON FUNCTION {_ENTRY} IS '{marker}'")
    if read_runtime_marker(conn) != marker:
        raise ShadowResearchInstallError("O16 运行层安装标记未持久")
