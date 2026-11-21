"""在原迁移锁根内封存和验证 D.2 安装标记及历史前像。"""

from dataclasses import dataclass
from hashlib import sha256
from re import fullmatch
from typing import TypeAlias
from uuid import UUID

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import assert_migration_lock
from utils import install_shadow_o16_q0_owner as q0
from utils import shadow_o16_mixed_historical as historical
from utils import shadow_o16_mixed_overlay_readback as readback
from utils import shadow_o16_overlay_evidence as overlay_evidence
from utils.shadow_o16_mixed_historical import CataloguePatch, HistoricalProofError, LiveDelta, OverlayDelta, RoutinePatch
from utils.shadow_o16_mixed_historical_delta import HistoricalInstallContext, _verify_context
from utils.shadow_o16_mixed_match import CATALOGUE_DESCRIPTOR_SHA256

_PHASE = "DAYU_O16_D2_PHASE_V1"
_PREIMAGE = "DAYU_O16_D2_HISTORICAL_PREIMAGE_V1"
_PHASE_MAX_BYTES = 16_384
_PREIMAGE_MAX_BYTES = 16_777_216
_SOURCE_MANIFEST_SHA = "4f89951be4f2b4cc159e19133fdc4684608d9b85c760a49cfa5222f038a42103"
_EXECUTABLE_MANIFEST_SHA = "5d5e09837317252e9cf3ed979e5dd552309df39ff48ff338b961ed1515949854"
_SELL_T0_BODY_SHA = "c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2"

_MARKER_COLUMNS = """
    tenant_id,database_oid,publisher_login_name,publisher_login_oid,app_login_name,app_login_oid,
    admin_login_name,admin_login_oid,phase_bytes,phase_sha256,historical_preimage_bytes,historical_preimage_sha256
"""
_INSERT = text(f"""
    INSERT INTO dayu_shadow_o16.d2_installations_v1 ({_MARKER_COLUMNS})
    VALUES (:tenant,CAST(:database_oid AS oid),CAST(:publisher_name AS name),CAST(:publisher_oid AS oid),
            CAST(:app_name AS name),CAST(:app_oid AS oid),CAST(:admin_name AS name),CAST(:admin_oid AS oid),
            :phase_bytes,:phase_sha,:preimage_bytes,:preimage_sha)
    RETURNING {_MARKER_COLUMNS}
""")
_READ = text(f"""
    SELECT {_MARKER_COLUMNS} FROM dayu_shadow_o16.d2_installations_v1 WHERE tenant_id=:tenant
""")
_READ_APP = text("""
    SELECT app_login_name::text,app_login_oid FROM dayu_shadow_o16.d2_installations_v1 WHERE tenant_id=:tenant
""")


@dataclass(frozen=True, slots=True)
class LoginBinding:
    """实际 PostgreSQL 登录名与当前集群的角色 OID。"""

    name: str
    oid: int


@dataclass(frozen=True, slots=True)
class PhaseAuthorities:
    """安装或复核时实际取得的三种角色及原 P1、D.1、Q0 标记摘要。"""

    publisher: LoginBinding
    app: LoginBinding
    admin: LoginBinding
    p1_marker_sha256: str
    d1_marker_sha256: str
    q0_marker_sha256: str


@dataclass(frozen=True, slots=True)
class InstalledPhase:
    """原生读回的标记摘要、冻结的终态范围摘要及重绑到当前事务的读回输入。"""

    phase_sha256: str
    historical_preimage_sha256: str
    terminal_scope_sha256: str
    overlay: OverlayDelta


_MarkerRow: TypeAlias = tuple[UUID, int, str, int, str, int, str, int, bytes, str, bytes, str]
_PATCH_KEYS = frozenset(("kind", "oid", "subid", "name", "path", "live_json", "old_json"))
_ROUTINE_KEYS = frozenset(("signature", "oid", "old_body", "live_body_sha256", "metadata_json"))
_TABLE_KEYS = frozenset(("config_relation", "closure_relation", "insert_trigger", "activate_trigger"))
_POLICY_KEYS = frozenset(("portfolio_relation", "portfolio_policy", "cash_relation", "cash_policy", "lots_relation", "lots_policy"))
_PREIMAGE_KEYS = frozenset((
    "format", "database_name", "database_oid", "tenant_id", "quote_oid",
    "base_descriptor_sha256", "overlay_descriptor_sha256", "terminal_scope_sha256",
    "base_catalogue", "base_routines", "overlay_catalogue", "publisher", "tables", "policies",
))


def _bounded(data: bytes, limit: int) -> None:
    """核对 data 的实际字节范围 limit，空值或超限时拒绝。"""
    historical._require(type(data) is bytes and 1 <= len(data) <= limit, "MIXED_PHASE_BYTES_BOUND")


def _domain_sha(domain: str, data: bytes) -> str:
    """返回 domain、NUL 与原 data 的 SHA-256。"""
    return sha256(domain.encode("ascii") + b"\0" + data).hexdigest()


def _digest(value: JsonValue) -> str:
    """核对 value 的小写 SHA-256 格式，错误时拒绝。"""
    if not isinstance(value, str) or fullmatch(r"[0-9a-f]{64}", value) is None:
        raise HistoricalProofError("MIXED_PHASE_DIGEST_SHAPE")
    return value


def _text(value: JsonValue) -> str:
    """读取 value 的非空字符串，否则拒绝。"""
    if not isinstance(value, str) or not value:
        raise HistoricalProofError("MIXED_PHASE_TEXT_SHAPE")
    return value


def _optional_text(value: JsonValue) -> str | None:
    """读取 value 的可空文本，错误类型时拒绝。"""
    return None if value is None else _text(value)


def _oid(value: JsonValue) -> int:
    """读取 value 的 PostgreSQL 正 OID，错误时拒绝。"""
    if type(value) is not int or not historical._positive_oid(value):
        raise HistoricalProofError("MIXED_PHASE_OID_SHAPE")
    return value


def _object(value: JsonValue, keys: frozenset[str]) -> dict[str, JsonValue]:
    """读取 value 的精确对象 keys，缺失或多余字段均拒绝。"""
    if not isinstance(value, dict) or value.keys() != keys:
        raise HistoricalProofError("MIXED_PHASE_OBJECT_SHAPE")
    return value


def _array(value: JsonValue, count: int | None = None) -> list[JsonValue]:
    """读取 value 的实际数组，count 指定时同时校对长度，错误时拒绝。"""
    if not isinstance(value, list) or (count is not None and len(value) != count):
        raise HistoricalProofError("MIXED_PHASE_ARRAY_SHAPE")
    return value


def _canonical_embedded(value: JsonValue) -> str:
    """核对嵌入 JSON 文本 value 的精确字节，异常时拒绝。"""
    data = _text(value)
    parsed = historical._strict_json(data)
    historical._require(historical._json(parsed) == data, "MIXED_PHASE_EMBEDDED_JSON")
    return data


def _patch_document(patch: CataloguePatch) -> dict[str, JsonValue]:
    """按稳定字段生成一个原目录 patch 的可持久化对象。"""
    return {
        "kind": patch.kind, "oid": patch.oid, "subid": patch.subid, "name": patch.name,
        "path": list[JsonValue](patch.path), "live_json": _canonical_embedded(patch.live_json),
        "old_json": None if patch.old_json is None else _canonical_embedded(patch.old_json),
    }


def _patch(value: JsonValue) -> CataloguePatch:
    """从 value 恢复精确载体补丁，任一字段或嵌入 JSON 形状异常时拒绝。"""
    data = _object(value, _PATCH_KEYS)
    subid = data["subid"]
    if type(subid) is not int or not 0 <= subid < 32768:
        raise HistoricalProofError("MIXED_PHASE_ATTNUM_SHAPE")
    return CataloguePatch(
        _text(data["kind"]), _oid(data["oid"]), subid, _optional_text(data["name"]),
        tuple(_text(part) for part in _array(data["path"])), _text(data["live_json"]), _optional_text(data["old_json"]),
    )


def _routine_document(routine: RoutinePatch) -> dict[str, JsonValue]:
    """按稳定字段生成一个直接例程 routine 的可持久化对象。"""
    return {"signature": routine.signature, "oid": routine.oid, "old_body": routine.old_body,
            "live_body_sha256": routine.live_body_sha256, "metadata_json": _canonical_embedded(routine.metadata_json)}


def _routine(value: JsonValue) -> RoutinePatch:
    """从 value 恢复直接例程，异常字段或元数据 JSON 时拒绝。"""
    data = _object(value, _ROUTINE_KEYS)
    return RoutinePatch(_text(data["signature"]), _oid(data["oid"]), _text(data["old_body"]),
                        _digest(data["live_body_sha256"]), _text(data["metadata_json"]))


def _validate_overlay(overlay: OverlayDelta) -> None:
    """沿实际历史读者的验证器核对 overlay 补丁、路径和窄读目标，漂移时拒绝。"""
    _, bodies = historical._catalogue_parameters(overlay.base)
    routines = historical._routine_parameters(overlay.base, bodies)
    historical._overlay_parameters(overlay, routines)
    readback._table_parameters(overlay.tables)
    readback._policy_parameters(overlay.policies)


def _preimage_document(
    overlay: OverlayDelta, context: HistoricalInstallContext, terminal_scope_sha256: str,
) -> dict[str, JsonValue]:
    """生成与本库及已固定终态范围绑定的最小持久对象，输入身份失配时拒绝。"""
    _verify_context(context)
    base = overlay.base
    historical._require(
        (base.database_name, base.database_oid, base.tenant_id, base.quote_oid, base.backend_pid, base.transaction_id)
        == (context.database_name, context.lock.database_oid, context.tenant_id, context.quote_oid,
            context.lock.backend_pid, context.lock.top_xid8)
        and base.compiled_descriptor_sha256 == CATALOGUE_DESCRIPTOR_SHA256,
        "MIXED_PHASE_PREIMAGE_ROOT_DRIFT",
    )
    return {
        "format": _PREIMAGE, "database_name": base.database_name, "database_oid": base.database_oid,
        "tenant_id": str(base.tenant_id), "quote_oid": base.quote_oid,
        "base_descriptor_sha256": base.compiled_descriptor_sha256,
        "overlay_descriptor_sha256": overlay_evidence.OVERLAY_DESCRIPTOR_SHA256,
        "terminal_scope_sha256": _digest(terminal_scope_sha256),
        "base_catalogue": [_patch_document(patch) for patch in base.catalogue],
        "base_routines": [_routine_document(routine) for routine in base.routines],
        "overlay_catalogue": [_patch_document(patch) for patch in overlay.catalogue],
        "publisher": _routine_document(overlay.publisher),
        "tables": {**readback._table_parameters(overlay.tables)},
        "policies": {**readback._policy_parameters(overlay.policies)},
    }


def encode_preimage(overlay: OverlayDelta, context: HistoricalInstallContext, terminal_scope_sha256: str) -> bytes:
    """编码同根 overlay 与终态范围摘要为有界 UTF-8 前像，输入越界或漂移时拒绝。"""
    _validate_overlay(overlay)
    raw = historical._json(_preimage_document(overlay, context, terminal_scope_sha256)).encode("utf-8")
    _bounded(raw, _PREIMAGE_MAX_BYTES)
    return raw


def decode_preimage(raw: bytes, context: HistoricalInstallContext) -> tuple[OverlayDelta, str]:
    """读有界原字节并重绑 context 当前锁，返回历史差量与终态范围摘要或拒绝。"""
    _bounded(raw, _PREIMAGE_MAX_BYTES)
    _verify_context(context)
    try:
        data = _object(historical._strict_json(raw.decode("utf-8")), _PREIMAGE_KEYS)
        historical._require(
            (data["format"], data["database_name"], _oid(data["database_oid"]), data["tenant_id"],
             _oid(data["quote_oid"]), data["base_descriptor_sha256"], data["overlay_descriptor_sha256"])
            == (_PREIMAGE, context.database_name, context.lock.database_oid, str(context.tenant_id), context.quote_oid,
                CATALOGUE_DESCRIPTOR_SHA256, overlay_evidence.OVERLAY_DESCRIPTOR_SHA256),
            "MIXED_PHASE_PREIMAGE_ROOT_DRIFT",
        )
        base = LiveDelta(
            CATALOGUE_DESCRIPTOR_SHA256, context.database_name, context.lock.database_oid,
            context.lock.backend_pid, context.lock.top_xid8, context.tenant_id, context.quote_oid,
            tuple(_patch(row) for row in _array(data["base_catalogue"], historical._CATALOGUE_PATCH_COUNT)),
            tuple(_routine(row) for row in _array(data["base_routines"], len(historical._BODY_PINS))),
        )
        tables, policies = _object(data["tables"], _TABLE_KEYS), _object(data["policies"], _POLICY_KEYS)
        overlay = OverlayDelta(
            base,
            tuple(_patch(row) for row in _array(data["overlay_catalogue"], historical._OVERLAY_PATCH_COUNT)),
            _routine(data["publisher"]),
            readback.Q0TableOids(_oid(tables["config_relation"]), _oid(tables["closure_relation"]),
                                 _oid(tables["insert_trigger"]), _oid(tables["activate_trigger"])),
            readback.OpeningPolicyOids(_oid(policies["portfolio_relation"]), _oid(policies["portfolio_policy"]),
                                       _oid(policies["cash_relation"]), _oid(policies["cash_policy"]),
                                       _oid(policies["lots_relation"]), _oid(policies["lots_policy"])),
        )
        terminal_scope_sha256 = _digest(data["terminal_scope_sha256"])
        historical._require(encode_preimage(overlay, context, terminal_scope_sha256) == raw, "MIXED_PHASE_PREIMAGE_CANONICAL")
    except (ValueError, TypeError, RecursionError):
        raise HistoricalProofError("MIXED_PHASE_PREIMAGE_INVALID") from None
    return overlay, terminal_scope_sha256


def _login(login: LoginBinding) -> LoginBinding:
    """核对 login 为原 CLI 接受的角色名及正 OID，错误时拒绝。"""
    historical._require(
        type(login.name) is str and fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", login.name) is not None
        and historical._positive_oid(login.oid), "MIXED_PHASE_LOGIN_SHAPE",
    )
    return login


def _marker_values(
    context: HistoricalInstallContext, authorities: PhaseAuthorities, preimage: bytes,
) -> _MarkerRow:
    """构造 22 字段 canonical 标记及同一物理行，角色或源承诺失配时拒绝。"""
    _verify_context(context)
    _bounded(preimage, _PREIMAGE_MAX_BYTES)
    publisher, app, admin = map(_login, (authorities.publisher, authorities.app, authorities.admin))
    historical._require(len({publisher.oid, app.oid, admin.oid}) == 3, "MIXED_PHASE_LOGIN_IDENTITY")
    preimage_sha = _domain_sha(_PREIMAGE, preimage)
    db_oid, tenant = context.lock.database_oid, context.tenant_id
    document: dict[str, JsonValue] = {
        "format": _PHASE, "tenant_id": str(tenant), "database_oid": db_oid,
        "publisher_login_name": publisher.name, "publisher_login_oid": publisher.oid,
        "app_login_name": app.name, "app_login_oid": app.oid,
        "admin_login_name": admin.name, "admin_login_oid": admin.oid,
        "p1_marker_sha256": _digest(authorities.p1_marker_sha256),
        "d1_marker_sha256": _digest(authorities.d1_marker_sha256),
        "q0_marker_sha256": _digest(authorities.q0_marker_sha256),
        "source_manifest_sha256": _SOURCE_MANIFEST_SHA, "executable_manifest_sha256": _EXECUTABLE_MANIFEST_SHA,
        "descriptor_sha256": CATALOGUE_DESCRIPTOR_SHA256, "historical_preimage_sha256": preimage_sha,
        "q0_authority_sha256": overlay_evidence._OVERLAY_ASSET_SHA256["q0-authority-a2-v2.sql"],
        "economic_authority_sha256": overlay_evidence._OVERLAY_ASSET_SHA256["economic-authority-v1.sql"],
        "buy_combined_body_sha256": q0._BODY_SHA, "sell_t0_body_sha256": _SELL_T0_BODY_SHA,
        "mixed_buy_body_sha256": q0._MIXED_BODY_SHA, "mixed_issuer_profile_sha256": q0._MIXED_PROFILE_SHA,
    }
    phase = historical._json(document).encode("utf-8")
    _bounded(phase, _PHASE_MAX_BYTES)
    return (tenant, db_oid, publisher.name, publisher.oid, app.name, app.oid, admin.name, admin.oid,
            phase, _domain_sha(_PHASE, phase), preimage, preimage_sha)


def _read_row(conn: Connection, tenant: UUID) -> _MarkerRow:
    """在 conn 读取 tenant 的唯一原生标记行，缺行或类型漂移时拒绝。"""
    row = conn.execute(_READ, {"tenant": tenant}).one_or_none()
    if row is None:
        raise HistoricalProofError("MIXED_PHASE_MARKER_ABSENT")
    (actual_tenant, database_oid, publisher_name, publisher_oid, app_name, app_oid, admin_name, admin_oid,
     phase, phase_sha, preimage, preimage_sha) = row
    if type(actual_tenant) is not UUID or not isinstance(phase, bytes) or not isinstance(preimage, bytes):
        raise HistoricalProofError("MIXED_PHASE_MARKER_ROW_SHAPE")
    return (
        actual_tenant, _oid(database_oid), _text(publisher_name), _oid(publisher_oid),
        _text(app_name), _oid(app_oid), _text(admin_name), _oid(admin_oid),
        phase, _digest(phase_sha), preimage, _digest(preimage_sha),
    )


def _checked_phase(row: _MarkerRow, context: HistoricalInstallContext, authorities: PhaseAuthorities) -> InstalledPhase:
    """验证 row 的同根角色、原标记、原字节和域摘要，返回当前事务可用的历史输入。"""
    preimage = row[10]
    expected = _marker_values(context, authorities, preimage)
    historical._require(row == expected, "MIXED_PHASE_MARKER_IDENTITY_DRIFT")
    overlay, terminal_scope_sha256 = decode_preimage(preimage, context)
    return InstalledPhase(expected[9], expected[11], terminal_scope_sha256, overlay)


def read_bound_app(conn: Connection, tenant: UUID) -> LoginBinding:
    """读 conn 当前事务下 tenant 的 APP 候选身份，缺失或形状不符时拒绝。"""
    historical._require(conn.in_transaction(), "MIXED_PHASE_TRANSACTION_REQUIRED")
    row = conn.execute(_READ_APP, {"tenant": tenant}).one_or_none()
    if row is None:
        raise HistoricalProofError("MIXED_PHASE_APP_BINDING_ABSENT")
    name, oid = row
    return _login(LoginBinding(_text(name), _oid(oid)))


def read_phase(conn: Connection, context: HistoricalInstallContext, authorities: PhaseAuthorities) -> InstalledPhase:
    """在 conn 持有 context 原锁时读取已装标记并重绑，原事实与 authority 漂移时拒绝。"""
    assert_migration_lock(conn, context.lock)
    result = _checked_phase(_read_row(conn, context.tenant_id), context, authorities)
    assert_migration_lock(conn, context.lock)
    return result


def write_phase(
    conn: Connection, context: HistoricalInstallContext, authorities: PhaseAuthorities, overlay: OverlayDelta,
    terminal_scope_sha256: str,
) -> InstalledPhase:
    """在 conn 原锁根末封存已验内容并实际读回，任一字节或根身份漂移时拒绝。"""
    assert_migration_lock(conn, context.lock)
    preimage = encode_preimage(overlay, context, terminal_scope_sha256)
    expected = _marker_values(context, authorities, preimage)
    params: dict[str, UUID | int | str | bytes] = dict(zip(
        ("tenant", "database_oid", "publisher_name", "publisher_oid", "app_name", "app_oid",
         "admin_name", "admin_oid", "phase_bytes", "phase_sha", "preimage_bytes", "preimage_sha"),
        expected, strict=True,
    ))
    inserted = conn.execute(_INSERT, params).one()
    observed = _read_row(conn, context.tenant_id)
    historical._require(tuple(inserted) == expected == observed, "MIXED_PHASE_INSERT_READBACK_DRIFT")
    result = _checked_phase(observed, context, authorities)
    assert_migration_lock(conn, context.lock)
    return result
