"""按已验证安装差量读取同一物理事务中的原 D.1 目录及例程。"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from re import fullmatch
from typing import TypeAlias, TypeVar, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, CursorResult
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations import _f0_parent_security as f0
from utils import install_shadow_o16_cohort as r21
from utils import install_shadow_o16_prerequisites as p1
from utils import install_shadow_o16_q0_owner as q0
from utils import install_shadow_o16_runtime as runtime_cli
from utils import install_shadow_research_staging as research
from utils import shadow_o16_catalog as d1
from utils import shadow_o16_genesis8 as genesis
from utils import shadow_o16_mixed_overlay_readback as overlay_readback
from utils import shadow_o16_overlay_evidence as overlay_evidence


class HistoricalProofError(research.ShadowResearchInstallError):
    """历史目录的已验证绑定或原读者身份漂移。"""


@dataclass(frozen=True, slots=True)
class CataloguePatch:
    """原目录查询可见的一个已验物理差量。

    空路径移除已按完整本库定义验证的新增对象。非空路径复原一个字段。
    JSON 的 null 用字符串 "null" 表示，与无旧值的 None 区分。
    """

    kind: str
    oid: int
    subid: int
    name: str | None
    path: tuple[str, ...]
    live_json: str
    old_json: str | None


@dataclass(frozen=True, slots=True)
class RoutinePatch:
    """经本库 pg_proc 元数据绑定的原例程正文逆转。"""

    signature: str
    oid: int
    old_body: str
    live_body_sha256: str
    metadata_json: str


@dataclass(frozen=True, slots=True)
class LiveDelta:
    """上游同库目录验证器的 V2 前像与实时绑定。"""

    compiled_descriptor_sha256: str
    database_name: str
    database_oid: int
    backend_pid: int
    transaction_id: str
    tenant_id: UUID
    quote_oid: int
    catalogue: tuple[CataloguePatch, ...]
    routines: tuple[RoutinePatch, ...]


@dataclass(frozen=True, slots=True)
class OverlayDelta:
    """同根叠加到 V2 的前像和两条直接查询的目标。"""

    base: LiveDelta
    catalogue: tuple[CataloguePatch, ...]
    publisher: RoutinePatch
    tables: overlay_readback.Q0TableOids
    policies: overlay_readback.OpeningPolicyOids


_SqlParameter: TypeAlias = str | int | bytes | UUID | list[str] | list[int] | None
_SqlCell: TypeAlias = JsonValue | bytes | UUID | date | datetime | Decimal
_HistoricalResult: TypeAlias = CursorResult[tuple[_SqlCell, ...]]
_RoutineValues: TypeAlias = tuple[JsonValue, JsonValue, str | None]
_ReaderOutput = TypeVar("_ReaderOutput")

_DESCRIPTOR_SHA = "8a52e243626bc9609f36178366cfca8d8f97eee5bd2026b811b248699d67707e"
_CATALOGUE_PATCH_COUNT = 863
_ACL_KEYS_SHA = "08a54864574f577b9bb214ca20dd7f18f8a2f323594e04ebde803bd3e1151584"
_MODULE_PINS = (
    (d1, "373c20246bcbc5fff2a953e195a7f4af19d057886a1f81dc30d1e89604e96ede"),
    (p1, "82dcb0b567a53e49f0b5ba1f16101414e62ab780e36f27f532d9faa97f19c290"),
    (q0, "5433fdc00d144faf590eab3336b14f8398a53b8134eae85529873a370816b7f8"),
    (r21, "1d92228d934a188dcd21d7165f3580054da94cde372b5cbaf639c0999423eb25"),
    (runtime_cli, "324fdf18df34ae4ce4a074b7af7c4721dc2aeb2a0c1a368f24dbd1eef416c374"),
    (research, "6af89ed6a7a2e146e6f3fc82d72fb379184ce51f3afa85fa72ede8b9647622ba"),
    (genesis, "f200e35f788b4706b8012bc961f2465c60ffb0f0e9fc6de0e2aa0b70e7d0014b"),
    (f0, "95f386fe903048c56b4487da5b47620d4547a7057e5000137bce573897326204"),
)
_QUERY_PINS = {
    "catalogue": (d1.CATALOG, "6c3050677ecaf28c4e9a3c7af77b57b93d7cbdf83c98385fcaa4814902030705"),
    "prior": (d1._PROJECTED, "e0fc7594e0866490666d49e3263c8c519894bf565f3f93f270ed9607f861d237"),
    "acl": (d1._ACTUAL_ACL, "ae9a98b7b4d35efb2379202adb5ecf07e2bc8a701426d4b995532439a817b13d"),
    "protected": (p1._PROTECTED, "cea0519117737b7e7e943fcec5dab4ba48e61828ebc4568f3054e68231d883e5"),
    "hooks": (q0._HOOKS, "9b8a6052e9612905d652613032eb79804538f5a9ade9cd7ef607b0882a19c1f8"),
    "owner": (q0._NEW_ROUTINES, "bacd7b26520f066ccb72960b910fead3fa48f13192752036c37e02b6ae4113fe"),
}
_BODY_PINS = {
    "dayu_platform._append_shadow_projection_receipt_v1_internal(uuid,uuid,bigint,text,uuid,character,text,bytea,timestamptz)": (
        "916f99b0149faf6a178919a1cff576cf7d448ccb9914181d3aaccd87d3846154",
        "30760b631eeca336321a3eaf1184d3bccdb1e7cf768216eb9fab3077625e57fc",
    ),
    "dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,character,text,bytea,timestamptz)": (
        "23e06cf518bc38f545a2e8b7c7f621525a946e790e09e1685e21134b017d3a47",
        "fa442833ee745927899e776c9159e105689c122bd01a14e5b0afb43eb0469c4c",
    ),
    "dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)": (
        "7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921",
        "76ee4020ff9e9a1ba28cef785cc5066fbe4a0fd07e9b7376cc0186c52abbc238",
    ),
    "dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)": (
        "ddc0a6baf2200aa64351c18659a4361492ef9cc772af50c69c75ec3732fd6b5a",
        "3864ec2ee7777dfbd1cfc6f66fafa9907124feec6bf0c6c66548115026dd742a",
    ),
    "dayu_shadow_execution._check_buy_market_reference_v1(uuid,uuid)": (
        "c647d5e0b16b28910a7250f901fdfc43226ce965ac21bf031d2604936e183564",
        "07ba763a9d5aa5a36ee1cb41f23b23bce3646aa4b6a0287d6b27404d5483c13d",
    ),
    "dayu_shadow_execution._read_single_buy_population_v1(uuid,uuid)": (
        "6c88c58ddae3a16392865c73de4988e990be1849d9fac1cdcb4d2c9a3e2fe0db",
        "be02b90decd9ba09cfba6cdfd2c1efb5c93165fc559973f9641cd4466f8eb5b9",
    ),
}
_PATHS = {
    "schema": ("nspacl",),
    "function": ("prosrc",),
    "relation": ("15",),
    "column": ("attacl",),
    "trigger": ("tgdeferrable",),
    "constraint": ("condeferrable",),
}
_NAMED_KINDS = {"schema", "function", "relation", "column", "policy", "principal"}
_KINDS = _NAMED_KINDS | {"default", "type", "trigger", "constraint", "index"}
_Q0_INDEX_CHECK = """
        SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
        WHERE i.indrelid='dayu_fill_control.producer_config_v1'::regclass AND c.relname='producer_config_v1_current'
          AND i.indisunique AND i.indisvalid AND pg_get_expr(i.indpred,i.indrelid)='is_current'
          AND i.indnkeyatts=1 AND pg_get_indexdef(i.indexrelid,1,false)='tenant_id'
    """
_DIRECT = {
    f0._LOCK_ONLY_CATALOG,
    r21._POLICY_CATALOG,
    r21._ACL_CATALOG,
    _Q0_INDEX_CHECK,
    "SET LOCAL ROLE dayu_platform_function_owner",
    "RESET ROLE",
}
_ORIGINAL_READS = (
    d1._QUOTE_CATALOG, d1._OPENING_PARENTS, d1._ROLE, d1._ACTUAL_POLICIES, d1._ACTUAL_ROUTINES,
    d1._PREDECESSORS, d1.MARKER, p1._ROLE_SHAPE, p1._ROLE_MEMBERSHIP, research._ROUTINE,
    genesis._CATALOG, r21._P1_MARKER, r21._MARKER, r21._SCHEMA_AUTHORITY, r21._FUNCTIONS,
    r21._APPROVAL_CATALOG, r21._BINDING_ROWS, r21._LOGIN, r21._MEMBERSHIPS, r21._ROLE_SHAPE,
    q0._MARKER, q0._ROLE, q0._GROUP, q0._MEMBERS, q0._SCHEMA_ACL, q0._TABLES, q0._TRIGGER,
    q0._ACTIVE, q0._R21_COHORT, runtime_cli._CURRENT, q0._CFG, q0._RELEASE, q0._READ_CONFIG,
    q0._PARSE, q0._ID_SHAPE, q0._READ_ARTIFACT, q0._SLICE, q0._MARKET_ROSTER, q0._INLINE,
    q0._CHECK_TRADABILITY, q0._CHECK_TRADABILITY_RECORD, q0._CHECK_TRADABILITY_CONFLICT,
    q0._ROSTER_TRADABILITY, q0._INTRINSIC, q0._SOURCE_APPROVED,
)
_TENANT_GUC = "SELECT set_config('app.tenant_id',:tenant,true)"
_IDENTITY = text("""
    SELECT current_database(),d.oid,pg_backend_pid(),pg_current_xact_id_if_assigned()::text,
           current_setting('server_version_num'),session_user=current_user,
           to_regprocedure(:quote_signature)::oid
    FROM pg_catalog.pg_database d WHERE d.datname=current_database()
""")
_CATALOGUE_PATCH_CTES = """
    , physical_catalogue AS (
        SELECT c.*,
            CASE c.kind
                WHEN 'relation' THEN (definition->>0)::oid
                WHEN 'principal' THEN (definition->>0)::oid
                WHEN 'column' THEN (definition->>'attrelid')::oid
                WHEN 'index' THEN (definition->>'indexrelid')::oid
                ELSE (definition->>'oid')::oid
            END AS object_oid,
            CASE WHEN c.kind='column' THEN (definition->>'attnum')::integer ELSE 0 END AS object_subid
        FROM catalogue c
    ), exact_patch AS (
        SELECT x.* FROM pg_catalog.jsonb_to_recordset(CAST(:historical_catalogue_delta AS jsonb))
        AS x(kind text,object_oid oid,object_subid integer,object_name text,
             path text[],remove_object boolean,live_value jsonb,old_value jsonb)
    ), projected_catalogue AS (
        SELECT c.kind,c.name,c.acl_path,
            CASE WHEN x.kind IS NULL THEN c.definition
                 ELSE pg_catalog.jsonb_set(c.definition,x.path,COALESCE(x.old_value,'null'::jsonb),false)
            END AS definition
        FROM physical_catalogue c LEFT JOIN exact_patch x
          ON (c.kind,c.object_oid,c.object_subid)=(x.kind,x.object_oid,x.object_subid)
        WHERE x.remove_object IS DISTINCT FROM true
    )
"""
_CATALOGUE_GUARD_SQL = """
    SELECT count(*),count(*) FILTER (
        WHERE c.kind IS NOT NULL AND c.name IS NOT DISTINCT FROM x.object_name AND
          (CASE WHEN x.remove_object THEN c.definition ELSE c.definition#>x.path END)
            IS NOT DISTINCT FROM COALESCE(x.live_value,'null'::jsonb)
    )
    FROM exact_patch x LEFT JOIN physical_catalogue c
      ON (c.kind,c.object_oid,c.object_subid)=(x.kind,x.object_oid,x.object_subid)
"""
_CATALOGUE_GUARD = text(d1._OBJECTS + _CATALOGUE_PATCH_CTES + _CATALOGUE_GUARD_SQL)
_OVERLAY_CTE_NAMES = ("physical_catalogue", "exact_patch", "projected_catalogue", "historical_catalogue_delta")
_ROUTINE_CTE = """
    WITH exact_body AS (
        SELECT x.* FROM pg_catalog.jsonb_to_recordset(CAST(:historical_routine_delta AS jsonb))
        AS x(signature text,object_oid oid,old_body text,live_body_sha256 text,metadata jsonb)
    )
"""
_ROUTINE_GUARD = text(_ROUTINE_CTE + """
    SELECT count(*),count(*) FILTER (
        WHERE p.oid IS NOT NULL
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
              =x.live_body_sha256
          AND (pg_catalog.to_jsonb(p)-'prosrc')=x.metadata
    )
    FROM exact_body x LEFT JOIN pg_catalog.pg_proc p
      ON p.oid=x.object_oid AND p.oid=pg_catalog.to_regprocedure(x.signature)
""")
_BODY = "COALESCE((SELECT x.old_body FROM exact_body x WHERE x.object_oid=p.oid),p.prosrc)"
_EXPECTED_PARENT_READS = {
    "catalogue": 1, "prior-r21": 1, "prior-q0": 1, "acl": 1, "protected": 1, "hooks": 1, "owner": 1,
}
_OVERLAY_PARENT_READS = {"q0-tables": 1, "opening-policies": 1}
_OVERLAY_PATCH_COUNT = 153
_OVERLAY_PATHS = {
    "column": ("attacl",), "relation": ("15",), "policy": ("polwithcheck",), "function": ("prosrc",),
}


def _require(ok: bool, code: str) -> None:
    """要求 ok 条件成立，失败时抛出含 code 的历史读回异常。"""
    if not ok:
        raise HistoricalProofError(code)


def _sha(raw: str | bytes) -> str:
    """计算 raw 的 UTF-8 或原字节 SHA-256，返回十六进制摘要。"""
    return sha256(raw.encode("utf-8") if isinstance(raw, str) else raw).hexdigest()


def _json(value: JsonValue) -> str:
    """将结构 value 编码为稳定 JSON 文本，拒绝非有限数。"""
    return dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _unique_json_keys(items: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """从有序 items 构造 JSON 对象，重名键触发历史读回拒绝。"""
    mapping = dict(items)
    _require(len(mapping) == len(items), "DUPLICATE_JSON_KEY")
    return mapping


def _strict_json(raw: str) -> JsonValue:
    """解析历史字段 raw，返回已验证 JSON，拒绝不合法结构或重名键。"""
    try:
        value = cast(JsonValue, loads(raw, object_pairs_hook=_unique_json_keys))
        _json(value)
    except (ValueError, TypeError):
        raise HistoricalProofError("INVALID_PATCH_JSON") from None
    return value


def _positive_oid(value: int) -> bool:
    """判断 value 是否为原生 OID 范围内的非布尔整数。"""
    return type(value) is int and 0 < value < 2**32


def _anchored(source: str, old: str, new: str) -> str:
    """在 source 中仅将唯一 old 替成 new，锚点漂移时拒绝。"""
    _require(source.count(old) == 1, "ORIGINAL_SQL_ANCHOR_DRIFT")
    return source.replace(old, new, 1)


def _overlay_ctes(sql: str) -> str:
    """将固定 SQL 中的差量名称改为叠加作用域，返回 SQL 文本。"""
    for name in _OVERLAY_CTE_NAMES:
        sql = sql.replace(name, f"overlay_{name}")
    return sql


def _catalogue_ctes(use_overlay: bool) -> str:
    """按 use_overlay 选择原 V2 或逐层投影，固定锚点失配时拒绝。"""
    if not use_overlay:
        return d1._OBJECTS + _CATALOGUE_PATCH_CTES
    original = _anchored(_CATALOGUE_PATCH_CTES, "FROM catalogue c", "FROM overlay_projected_catalogue c")
    return d1._OBJECTS + _overlay_ctes(_CATALOGUE_PATCH_CTES) + original


def _compile_statements(use_overlay: bool = False) -> dict[str, TextClause]:
    """按 use_overlay 构造原读栈投影，原文件和 SQL 锚点漂移时拒绝。"""
    for module, expected in _MODULE_PINS:
        path = Path(module.__file__ or "").resolve()
        _require(path.is_file() and _sha(path.read_bytes()) == expected, "ORIGINAL_HISTORICAL_SOURCE_DRIFT")
    for source, expected in _QUERY_PINS.values():
        _require(_sha(source.text) == expected, "ORIGINAL_SQL_PIN_DRIFT")
    ctes = _catalogue_ctes(use_overlay)
    queries = {
        "catalogue": ctes + ", objects AS (SELECT kind,definition FROM projected_catalogue)" + d1._FINGERPRINT,
    }
    for name, anchor in (("prior", "FROM catalogue LEFT JOIN acl"), ("acl", "FROM catalogue\n")):
        source = _QUERY_PINS[name][0].text
        _require(source.startswith(d1._OBJECTS), "ORIGINAL_CATALOGUE_PREFIX_DRIFT")
        queries[name] = ctes + _anchored(source[len(d1._OBJECTS):], anchor, anchor.replace("catalogue", "projected_catalogue"))
    protected = p1._PROTECTED.text
    attrs = f"pg_catalog.jsonb_set(pg_catalog.to_jsonb(p),ARRAY['prosrc'],pg_catalog.to_jsonb({_BODY}),false)"
    queries["protected"] = _ROUTINE_CTE + _anchored(
        protected, "pg_catalog.to_jsonb(p)::text,p.prosrc,", f"{attrs}::text AS to_jsonb,{_BODY} AS prosrc,",
    )
    queries["hooks"] = _ROUTINE_CTE + _anchored(
        q0._HOOKS.text, "p.oid,p.prosrc,to_jsonb(p)", f"p.oid,{_BODY} AS prosrc,to_jsonb(p)",
    )
    queries["owner"] = _ROUTINE_CTE + _anchored(
        q0._NEW_ROUTINES.text, "convert_to(p.prosrc,'UTF8')", f"convert_to({_BODY},'UTF8')",
    )
    return {name: text(query) for name, query in queries.items()}


def _catalogue_parameters(delta: LiveDelta) -> tuple[str, dict[int, _RoutineValues]]:
    """将同库 delta 转成 SQL 参数及例程交叉索引，拒绝未知路径和原 ACL 漂移。"""
    _require(len(delta.catalogue) == _CATALOGUE_PATCH_COUNT, "ORIGINAL_CATALOGUE_PATCH_ROSTER")
    output: list[JsonValue] = []
    seen: set[tuple[str, int, int]] = set()
    legacy_keys: list[str] = []
    bodies: dict[int, _RoutineValues] = {}
    for patch in delta.catalogue:
        identity = (patch.kind, patch.oid, patch.subid)
        removed = patch.old_json is None
        _require(
            patch.kind in _KINDS and _positive_oid(patch.oid)
            and type(patch.subid) is int and 0 <= patch.subid < 32768
            and (patch.subid > 0) == (patch.kind == "column")
            and (type(patch.name) is str and bool(patch.name) if patch.kind in _NAMED_KINDS else patch.name is None)
            and identity not in seen
            and patch.path == (() if removed else _PATHS.get(patch.kind)),
            "CATALOGUE_PATCH_SHAPE",
        )
        seen.add(identity)
        live = _strict_json(patch.live_json)
        old = None if patch.old_json is None else _strict_json(patch.old_json)
        if removed:
            _require(isinstance(live, dict | list), "ADDED_DEFINITION_SHAPE")
        else:
            _require(_json(live) != _json(old), "UNCHANGED_CATALOGUE_PATCH")
            legacy_key = f"{patch.kind}:{patch.name}"
            if legacy_key in d1._LEGACY_ACL:
                predecessor = d1._LEGACY_ACL[legacy_key][1]
                expected_acl = None if predecessor is None else list[JsonValue](predecessor)
                _require(_json(old) == _json(expected_acl), "ORIGINAL_ACL_BEFORE_MISMATCH")
                legacy_keys.append(legacy_key)
                if legacy_key == "schema:dayu_platform":
                    _require(isinstance(old, list) and live == [*old, "dayu_shadow_buy_intent_writer=U/postgres"],
                             "ORIGINAL_SCHEMA_ACL_AFTER_MISMATCH")
            if patch.kind == "function":
                bodies[patch.oid] = (live, old, patch.name)
        output.append({
            "kind": patch.kind, "object_oid": patch.oid, "object_subid": patch.subid,
            "object_name": patch.name, "path": list[JsonValue](patch.path), "remove_object": removed,
            "live_value": live, "old_value": old,
        })
    _require(len(legacy_keys) == 37 and _sha("\n".join(sorted(legacy_keys))) == _ACL_KEYS_SHA,
             "ORIGINAL_37_ACL_PATCH_KEYS_MISMATCH")
    _require(len(bodies) == 12, "ORIGINAL_12_CATALOGUE_BODY_PATCHES_MISMATCH")
    return _json(output), bodies


def _routine_parameters(delta: LiveDelta, bodies: dict[int, _RoutineValues]) -> str:
    """绑定 delta 直接例程及目录正文 bodies，返回 SQL 参数或拒绝正文差异。"""
    _require(len(delta.routines) == 6 and {patch.signature for patch in delta.routines} == set(_BODY_PINS)
             and len({patch.oid for patch in delta.routines}) == 6, "ROUTINE_PATCH_ROSTER")
    output: list[JsonValue] = []
    for patch in delta.routines:
        metadata = _strict_json(patch.metadata_json)
        live, old, name = bodies.get(patch.oid, (None, None, None))
        _require(
            isinstance(metadata, dict) and metadata.get("oid") == str(patch.oid) and "prosrc" not in metadata
            and type(live) is str and type(old) is str and name == patch.signature.partition("(")[0]
            and old == patch.old_body and _sha(live) == patch.live_body_sha256
            and (_sha(patch.old_body), patch.live_body_sha256) == _BODY_PINS[patch.signature],
            "ROUTINE_PATCH_PREIMAGE",
        )
        output.append({
            "signature": patch.signature, "object_oid": patch.oid, "old_body": patch.old_body,
            "live_body_sha256": patch.live_body_sha256, "metadata": metadata,
        })
    return _json(output)


def _overlay_parameters(overlay: OverlayDelta, original_routines: str) -> tuple[str, str]:
    """把 overlay 及原例程 SQL 参数合并，拒绝叠加行数、路径或发布者前后像漂移。"""
    _require(len(overlay.catalogue) == _OVERLAY_PATCH_COUNT, "OVERLAY_CATALOGUE_PATCH_ROSTER")
    publisher = overlay.publisher
    metadata = _strict_json(publisher.metadata_json)
    _require(
        isinstance(metadata, dict) and metadata.get("oid") == str(publisher.oid) and "prosrc" not in metadata
        and publisher.signature == overlay_evidence._PUBLISHER
        and (_sha(publisher.old_body), publisher.live_body_sha256) == overlay_evidence._PUBLISHER_BODIES
        and all(item.oid != publisher.oid for item in overlay.base.routines),
        "OVERLAY_PUBLISHER_PATCH_PREIMAGE",
    )
    output: list[JsonValue] = []
    seen: set[tuple[str, int, int]] = set()
    removed: Counter[str] = Counter()
    changed: Counter[str] = Counter()
    for patch in overlay.catalogue:
        key = (patch.kind, patch.oid, patch.subid)
        is_new = patch.old_json is None
        _require(
            patch.kind in _KINDS and _positive_oid(patch.oid)
            and type(patch.subid) is int and 0 <= patch.subid < 32768
            and (patch.subid > 0) == (patch.kind == "column")
            and (type(patch.name) is str and bool(patch.name) if patch.kind in _NAMED_KINDS else patch.name is None)
            and key not in seen and patch.path == (() if is_new else _OVERLAY_PATHS.get(patch.kind)),
            "OVERLAY_CATALOGUE_PATCH_SHAPE",
        )
        seen.add(key)
        live = _strict_json(patch.live_json)
        old = None if patch.old_json is None else _strict_json(patch.old_json)
        if is_new:
            _require(isinstance(live, dict | list), "OVERLAY_NEW_CATALOGUE_SHAPE")
            removed[patch.kind] += 1
        else:
            _require(_json(live) != _json(old), "OVERLAY_UNCHANGED_CATALOGUE_PATCH")
            changed[patch.kind] += 1
            if patch.kind == "function":
                _require(
                    patch.oid == publisher.oid and patch.name == publisher.signature.partition("(")[0]
                    and isinstance(live, str) and _sha(live) == publisher.live_body_sha256 and old == publisher.old_body,
                    "OVERLAY_CATALOGUE_PUBLISHER_BINDING",
                )
        output.append({
            "kind": patch.kind, "object_oid": patch.oid, "object_subid": patch.subid,
            "object_name": patch.name, "path": list[JsonValue](patch.path), "remove_object": is_new,
            "live_value": live, "old_value": old,
        })
    _require(
        removed == {("function" if kind == "routine" else kind): count for kind, count in overlay_evidence._ADDED.items()}
        and changed == {"column": 57, "function": 1, "policy": 3, "relation": 1},
        "OVERLAY_CATALOGUE_PATCH_KINDS",
    )
    routines = _strict_json(original_routines)
    _require(isinstance(routines, list), "ORIGINAL_ROUTINE_PARAMETER_SHAPE")
    assert isinstance(routines, list)
    return _json(output), _json([*routines, {
        "signature": publisher.signature, "object_oid": publisher.oid, "old_body": publisher.old_body,
        "live_body_sha256": publisher.live_body_sha256, "metadata": metadata,
    }])


class HistoricalReaderAdapter:
    """在指定物理事务按 V2 或叠加阶段执行原读栈。"""

    def __init__(self, connection: Connection, delta: LiveDelta, *, overlay: OverlayDelta | None = None) -> None:
        """绑定 connection、已验 delta 和可选 overlay，任一阶段或证据失配时拒绝。"""
        _require(
            connection.in_transaction()
            and delta.compiled_descriptor_sha256 == _DESCRIPTOR_SHA
            and fullmatch(r"[1-9][0-9]*", delta.transaction_id) is not None
            and all(_positive_oid(oid) for oid in (delta.database_oid, delta.backend_pid, delta.quote_oid))
            and type(delta.tenant_id) is UUID and delta.tenant_id.int != 0
            and type(delta.database_name) is str and bool(delta.database_name),
            "INVALID_LIVE_DELTA_IDENTITY",
        )
        _require(overlay is None or overlay.base is delta, "OVERLAY_PREDECESSOR_DELTA_DRIFT")
        self.connection = connection
        self.delta = delta
        self.overlay = overlay
        self.statements = _compile_statements(overlay is not None)
        self.catalogue_delta, bodies = _catalogue_parameters(delta)
        self.routine_delta = _routine_parameters(delta, bodies)
        self.overlay_catalogue = None
        if overlay is not None:
            self.overlay_catalogue, self.routine_delta = _overlay_parameters(overlay, self.routine_delta)
        runtime = d1.load_runtime_catalog(r21._ASSETS, r21._ORDERED_SHA)
        self.prior_common: dict[str, _SqlParameter] = {
            "legacy": dumps({key: pair[0] for key, pair in d1._LEGACY_ACL.items()}),
            "routines": runtime.names, "policies": list(d1._POLICY_NAMES), "writer": d1._WRITER,
            "quote_name": d1._QUOTE_NAME, "quote_oid": str(delta.quote_oid),
        }
        self.owner_names = sorted(f"{schema}.{name}" for schema, name in q0._source()[1])
        self.dispatch_counts: Counter[str] = Counter()
        self._verified = False

    def verify_live_delta(self) -> None:
        """核对连接实际事务和差量逐项前置条件，失配时拒绝使用。"""
        self._verified = False
        self._identity()
        scopes = {"schemas": list(d1._SCHEMAS), "roles": list(dict.fromkeys((*d1._ROLES, *r21._ROLES)))}
        total = len(self.delta.catalogue)
        params = {**scopes, "historical_catalogue_delta": self.catalogue_delta}
        guard = _CATALOGUE_GUARD
        if self.overlay is not None:
            overlay_readback.validate_readback_oids(self.connection, self.overlay.tables, self.overlay.policies)
            overlay_rows = self.connection.execute(
                text(d1._OBJECTS + _overlay_ctes(_CATALOGUE_PATCH_CTES + _CATALOGUE_GUARD_SQL)),
                {**scopes, "overlay_historical_catalogue_delta": self.overlay_catalogue},
            ).one()
            _require(overlay_rows == (_OVERLAY_PATCH_COUNT, _OVERLAY_PATCH_COUNT), "OVERLAY_LIVE_CATALOGUE_PATCH_SCOPE")
            params["overlay_historical_catalogue_delta"] = self.overlay_catalogue
            guard = text(_catalogue_ctes(True) + _CATALOGUE_GUARD_SQL)
        actual = self.connection.execute(guard, params).one()
        _require(actual == (total, total), "LIVE_CATALOGUE_PATCH_SCOPE_MISMATCH")
        body_rows = self.connection.execute(_ROUTINE_GUARD, {"historical_routine_delta": self.routine_delta}).one()
        count = len(self.delta.routines) + int(self.overlay is not None)
        _require(body_rows == (count, count), "LIVE_ROUTINE_PATCH_SCOPE_MISMATCH")
        self._verified = True

    def _identity(self) -> None:
        """比对当前库、连接后端、事务和原 quote OID，漂移时拒绝。"""
        expected = self.delta
        live = self.connection.execute(_IDENTITY, {"quote_signature": d1._QUOTE_SIGNATURE}).one()
        _require(
            live == (expected.database_name, expected.database_oid, expected.backend_pid, expected.transaction_id,
                     "160014", True, expected.quote_oid),
            "HISTORICAL_READER_PHYSICAL_IDENTITY_DRIFT",
        )

    def _validate_bindings(self, route: str, params: dict[str, _SqlParameter]) -> str:
        """核对 route 的原参数 params，返回精确读者名称或拒绝。"""
        if route == "prior":
            scopes = (
                ("r21", [r21._SCHEMA], list(r21._ROLES)),
                ("q0", list(q0._CATALOG_SCHEMAS), [q0._PUBLISHER, q0._WRITER]),
            )
            quote = params.get("quote_predecessor")
            _require(type(quote) is str and _sha(quote) == d1._QUOTE_BEFORE_SHA, "ORIGINAL_QUOTE_BINDING_DRIFT")
            matched = [tag for tag, schemas, roles in scopes if params == {
                **self.prior_common, "schemas": schemas, "roles": roles, "quote_predecessor": quote,
            }]
            _require(len(matched) == 1, "ORIGINAL_PRIOR_SCOPE_DRIFT")
            return f"prior-{matched[0]}"
        if route == "catalogue":
            expected: dict[str, _SqlParameter] = {"schemas": list(d1._SCHEMAS), "roles": list(d1._ROLES)}
        elif route == "acl":
            expected = {"schemas": ["dayu_platform"], "roles": [], "keys": list(d1._LEGACY_ACL)}
        elif route == "protected":
            names = list(p1._PROTECTED_BODIES)
            expected = {"names": names, "signatures": [f"dayu_platform.{n}({p1._PROTECTED_ARGUMENTS[n]})" for n in names]}
        elif route == "hooks":
            expected = {"names": list(q0._SIGNATURES)}
        else:
            _require(route == "owner", "UNKNOWN_HISTORICAL_ROUTE")
            expected = {"routines": self.owner_names}
        _require(params == expected, "ORIGINAL_HISTORICAL_BINDING_DRIFT")
        return route

    def execute(
        self, statement: TextClause, parameters: dict[str, _SqlParameter] | None = None,
    ) -> _HistoricalResult:
        """在同根执行固定 statement 和 parameters，返回原生游标，越过读边界时拒绝。"""
        _require(self._verified, "HISTORICAL_DELTA_NOT_VERIFIED")
        for route, (source, pin) in _QUERY_PINS.items():
            if statement is not source:
                continue
            _require(_sha(statement.text) == pin and type(parameters) is dict, "ORIGINAL_HISTORICAL_QUERY_DRIFT")
            assert parameters is not None
            self._identity()
            hit = self._validate_bindings(route, parameters)
            extra = (
                {"historical_catalogue_delta": self.catalogue_delta}
                if route in {"catalogue", "prior", "acl"}
                else {"historical_routine_delta": self.routine_delta}
            )
            if self.overlay_catalogue is not None and route in {"catalogue", "prior", "acl"}:
                extra["overlay_historical_catalogue_delta"] = self.overlay_catalogue
            self.dispatch_counts[hit] += 1
            return self.connection.execute(self.statements[route], {**parameters, **extra})
        overlay = self.overlay
        if overlay is not None and statement is q0._TABLES:
            _require(parameters == {"schemas": list(q0._SCHEMAS)}, "OVERLAY_Q0_TABLE_SCOPE_DRIFT")
            self._identity()
            self.dispatch_counts["q0-tables"] += 1
            return self.connection.execute(*overlay_readback.q0_tables_query(q0._SCHEMAS, overlay.tables))
        if overlay is not None and statement is d1._ACTUAL_POLICIES:
            _require(parameters == {"names": list(d1._POLICY_NAMES)}, "OVERLAY_OPENING_POLICY_SCOPE_DRIFT")
            self._identity()
            self.dispatch_counts["opening-policies"] += 1
            return self.connection.execute(*overlay_readback.opening_policies_query(d1._POLICY_NAMES, overlay.policies))
        approved = any(statement is candidate for candidate in _ORIGINAL_READS)
        tenant_guc = (
            isinstance(statement, TextClause) and statement.text == _TENANT_GUC
            and parameters == {"tenant": str(self.delta.tenant_id)}
        )
        _require(approved or tenant_guc, "UNRECOGNIZED_HISTORICAL_READ")
        return self.connection.execute(statement, parameters)

    def exec_driver_sql(self, statement: str) -> _HistoricalResult:
        """在实际事务转发固定原目录 SQL 或原局部角色命令，未知 statement 拒绝。"""
        _require(self._verified, "HISTORICAL_DELTA_NOT_VERIFIED")
        _require(statement in _DIRECT, "UNRECOGNIZED_HISTORICAL_DIRECT_SQL")
        return self.connection.exec_driver_sql(statement)


def replay_historical(
    connection: Connection, delta: LiveDelta, original_reader: Callable[[HistoricalReaderAdapter, UUID], _ReaderOutput],
    *, overlay: OverlayDelta | None = None,
) -> tuple[_ReaderOutput, dict[str, int]]:
    """按同根 delta 和可选 overlay 调用原读者，返回实际结果及调用次数，任一路径漂移时拒绝。"""
    adapter = HistoricalReaderAdapter(connection, delta, overlay=overlay)
    adapter.verify_live_delta()
    result = original_reader(adapter, delta.tenant_id)
    expected = _EXPECTED_PARENT_READS if overlay is None else {**_EXPECTED_PARENT_READS, **_OVERLAY_PARENT_READS}
    _require(adapter.dispatch_counts == expected, "ORIGINAL_HISTORICAL_READER_COVERAGE_DRIFT")
    adapter.verify_live_delta()
    return result, dict(adapter.dispatch_counts)
