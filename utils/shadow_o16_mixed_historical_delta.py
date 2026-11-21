"""把同库已验证的 V2 和叠加目录差量转换为原历史读者输入。"""

from collections import Counter
from dataclasses import dataclass
from re import fullmatch
from typing import TypeAlias
from uuid import UUID

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from utils import install_shadow_o16_cohort as r21
from utils import shadow_o16_catalog as d1
from utils import shadow_o16_mixed_historical as historical
from utils import shadow_o16_mixed_match as match
from utils import shadow_o16_mixed_overlay_readback as readback
from utils import shadow_o16_overlay_evidence as overlay_evidence
from utils.shadow_o16_mixed_historical import CataloguePatch, HistoricalProofError, LiveDelta, OverlayDelta, RoutinePatch
from utils.shadow_o16_mixed_match import SnapshotHashes, SnapshotInput, ValidatedLocalRowDelta
from utils.shadow_o16_mixed_match_rows import Address, RawCatalog, address, as_array, as_row


@dataclass(frozen=True, slots=True)
class HistoricalInstallContext:
    """已持原 migration lock 的物理安装事务和合成租户绑定。"""

    tenant_id: UUID
    database_name: str
    quote_oid: int
    lock: MigrationLockWitness


_Row: TypeAlias = dict[str, JsonValue]
_Carrier: TypeAlias = tuple[str, str | None, JsonValue]
_BoundChange: TypeAlias = tuple[str, str, int, int, tuple[str, ...]]

_ADD_COUNTS = {
    "column": 167, "constraint": 49, "index": 15, "policy": 21, "relation": 30,
    "role": 2, "routine": 229, "schema": 2, "trigger": 107, "type": 30,
}
_CHANGE_FIELDS = {
    "column": {"attacl"},
    "constraint": {"condeferrable", "definition"},
    "relation": {"relacl"},
    "routine": {"prosrc", "definition"},
    "schema": {"nspacl"},
    "trigger": {"tgdeferrable", "definition"},
}
_CHANGE_COUNTS = {"column": 228, "constraint": 2, "relation": 24, "routine": 12, "schema": 2, "trigger": 6}
_ORIGINAL_ADDS = {
    "column": 142, "constraint": 44, "function": 216, "index": 12, "policy": 20,
    "relation": 26, "trigger": 101, "type": 28,
}
_RAW_ONLY = {
    "schema": {"comment"},
    "column": {"comment"},
    "routine": {"definition", "signature", "owner", "comment"},
    "default": {"definition"},
    "constraint": {"definition"},
    "trigger": {"definition"},
    "index": {"definition"},
    "policy": {"using", "with_check"},
}
_RELATION_REFS = {"column": "attrelid", "default": "adrelid", "trigger": "tgrelid", "index": "indrelid", "policy": "polrelid"}
_NAMESPACE_REFS = {"relation": "relnamespace", "routine": "pronamespace", "constraint": "connamespace", "type": "typnamespace"}
_RELATION_VALUES = (
    "oid", "relname", "relnamespace", "reltype", "reloftype", "relowner", "relam", "relpersistence", "relkind",
    "relnatts", "relchecks", "relrowsecurity", "relforcerowsecurity", "relreplident", "relispartition",
    "relacl", "reloptions",
)
_ROLE_VALUES = (
    "oid", "rolname", "rolsuper", "rolinherit", "rolcreaterole", "rolcreatedb", "rolcanlogin",
    "rolreplication", "rolbypassrls",
)
_SCOPE_SCHEMAS = frozenset(d1._SCHEMAS)
_SCOPE_ROLES = frozenset((*d1._ROLES, *r21._ROLES))
_NATIVE_ROUTINES = {name.replace("timestamptz", "timestamp with time zone"): name for name in historical._BODY_PINS}
_OBJECTS_PIN = "73d90a95e578a204b0c949817985052fead6227112c0d532a0ece0298516b33e"
_CLOSURE_RELATION = "dayu_fill_source.mixed_closure_receipts_v1"
_CONFIG_RELATION = "dayu_fill_control.producer_config_v1"
_INSERT_TRIGGER = "guard_producer_config_v1_d2_insert"
_ACTIVATE_TRIGGER = "guard_producer_config_v1_d2_activate"
_OPENING_RELATIONS = ("shadow_portfolios", "shadow_cash_accounts", "shadow_position_lots")
_OPENING_POLICY = "o16_opening_owner_lock_only_v1"


def _verify_context(context: HistoricalInstallContext) -> None:
    """验证 context 的原锁身份及租户形状，失配时拒绝构造历史输入。"""
    lock = context.lock
    historical._require(
        type(context.tenant_id) is UUID and context.tenant_id.int != 0
        and isinstance(context.database_name, str) and bool(context.database_name)
        and type(lock) is MigrationLockWitness
        and all(historical._positive_oid(value) for value in (lock.database_oid, lock.backend_pid, context.quote_oid))
        and fullmatch(r"[1-9][0-9]{0,19}", lock.top_xid8) is not None and int(lock.top_xid8) < 2**64,
        "HISTORICAL_BUILDER_TARGET_IDENTITY",
    )


def _verified_packet(
    snapshot: SnapshotInput, stage: str, expected: SnapshotHashes, context: HistoricalInstallContext,
) -> match.ParsedCataloguePacket:
    """关联 snapshot 与 MATCH 摘要及当前锁身份，返回 stage 原包或拒绝。"""
    packet = match._packet(snapshot, stage)
    lock = context.lock
    roles = [as_row(row) for row in as_array(packet.witness["role_slots"])]
    historical._require(
        packet.hashes == expected and
        (packet.witness["database_oid"], packet.witness["backend_pid"], packet.witness["server_version"])
        == (lock.database_oid, lock.backend_pid, match._SERVER_VERSION)
        and all(role["tenant_id"] == str(context.tenant_id) for role in roles),
        "HISTORICAL_VALIDATED_DELTA_PROVENANCE",
    )
    return packet


def _row(rows: RawCatalog, key: str) -> _Row:
    """解析 rows 中精确 key 的原始 JSON，缺行、非对象或异常 JSON 时拒绝。"""
    raw = rows.get(key)
    if raw is None:
        raise HistoricalProofError("HISTORICAL_RAW_REFERENCE_ABSENT")
    row = historical._strict_json(raw)
    if not isinstance(row, dict):
        raise HistoricalProofError("HISTORICAL_RAW_ROW_SHAPE")
    return row


def _string(value: JsonValue) -> str:
    """返回实际字符串 value，形状不符时拒绝。"""
    if type(value) is not str:
        raise HistoricalProofError("HISTORICAL_RAW_TEXT_SHAPE")
    return value


def _oid(value: JsonValue) -> int:
    """解析原目录字符串 value 为正 OID，歧义或越界时拒绝。"""
    token = _string(value)
    if fullmatch(r"[1-9][0-9]{0,9}", token) is None or not historical._positive_oid(parsed := int(token)):
        raise HistoricalProofError("HISTORICAL_RAW_OID_SHAPE")
    return parsed


def _identity(raw_key: str) -> tuple[str, int, int]:
    """返回 raw_key 的目录种类、OID 和列编号，边界不符时拒绝。"""
    kind, *parts = raw_key.split(":")
    if kind not in (_ADD_COUNTS.keys() | _CHANGE_COUNTS.keys()) or len(parts) != (2 if kind == "column" else 1):
        raise HistoricalProofError("HISTORICAL_RAW_CHANGE_KIND")
    ordinal = _oid(parts[1]) if kind == "column" else 0
    historical._require(ordinal < 32768, "HISTORICAL_RAW_ATTNUM_RANGE")
    return kind, _oid(parts[0]), ordinal


def _namespace(rows: RawCatalog, oid: JsonValue) -> str:
    """从 rows 解析实体的 namespace OID，目标缺失或名称非法时拒绝。"""
    value = _string(_row(rows, f"schema:{_oid(oid)}")["nspname"])
    historical._require(bool(value), "HISTORICAL_RAW_NAMESPACE_NAME")
    return value


def _carrier(rows: RawCatalog, kind: str, row: _Row) -> _Carrier | None:
    """按真实 _OBJECTS 规则裁定 row 的目录形状，返回范围内定义或空值。"""
    if kind == "role":
        name = _string(row["rolname"])
        return ("principal", name, [row[key] for key in _ROLE_VALUES]) if name in _SCOPE_ROLES else None
    name: str | None
    if kind == "schema":
        namespace = name = _string(row["nspname"])
    elif kind in _NAMESPACE_REFS:
        namespace = _namespace(rows, row[_NAMESPACE_REFS[kind]])
        name_field = {"routine": "proname", "relation": "relname"}.get(kind)
        name = None if name_field is None else f"{namespace}.{_string(row[name_field])}"
    else:
        parent = _row(rows, f"relation:{_oid(row[_RELATION_REFS[kind]])}")
        namespace = _namespace(rows, parent["relnamespace"])
        suffix = {"column": "attname", "policy": "polname"}.get(kind)
        name = None if suffix is None else f"{namespace}.{_string(parent['relname'])}.{_string(row[suffix])}"
    if namespace not in _SCOPE_SCHEMAS:
        return None
    if kind == "relation":
        return kind, name, [row[key] for key in _RELATION_VALUES]
    return ("function" if kind == "routine" else kind), name, {
        key: value for key, value in row.items() if key not in _RAW_ONLY.get(kind, set())
    }


def _catalogue_address(packet: match.ParsedCataloguePacket, key: str) -> Address:
    """从绑定 packet 读取 key 的原生三元组，缺失或形状漂移时拒绝。"""
    return address(as_array(as_row(packet.witness["raw_catalog_keys"])[key]))


def _bound_roster(
    before: match.ParsedCataloguePacket, after: match.ParsedCataloguePacket, validated: ValidatedLocalRowDelta,
    added_counts: dict[str, int], changed_counts: dict[str, int],
) -> tuple[list[_BoundChange], set[str]]:
    """校准原行和 MATCH 的完整键集、地址及摘要，返回排序差量或拒绝。"""
    added = after.raw.keys() - before.raw.keys()
    changed = {key for key in before.raw.keys() & after.raw.keys() if before.raw[key] != after.raw[key]}
    supplied = {change.raw_key: change for change in validated.changes}
    historical._require(
        not (before.raw.keys() - after.raw.keys()) and len(supplied) == len(validated.changes)
        and supplied.keys() == (added | changed)
        and Counter(key.partition(":")[0] for key in added) == added_counts
        and Counter(key.partition(":")[0] for key in changed) == changed_counts,
        "HISTORICAL_VALIDATED_PHYSICAL_ROSTER",
    )
    result: list[_BoundChange] = []
    for key, change in sorted(supplied.items()):
        kind, oid, subid = _identity(key)
        old_hash = historical._sha(before.raw[key]) if key in changed else None
        historical._require(
            (change.before_row_sha256, change.after_row_sha256) == (old_hash, historical._sha(after.raw[key]))
            and change.physical_address == _catalogue_address(after, key)
            and change.physical_address[1:] == (oid, subid)
            and (change.physical_address == _catalogue_address(before, key) if key in changed else not change.changed_fields),
            "HISTORICAL_VALIDATED_ROW_DIGEST_ADDRESS_DRIFT",
        )
        result.append((key, kind, oid, subid, change.changed_fields))
    return result, added


def _value_at(kind: str, definition: JsonValue, slot: str) -> JsonValue:
    """读取 kind 的精确目录字段 slot，载体形状不符时拒绝。"""
    if kind == "relation" and isinstance(definition, list):
        return definition[int(slot)]
    if kind != "relation" and isinstance(definition, dict):
        return definition[slot]
    raise HistoricalProofError("HISTORICAL_CARRIER_VALUE_SHAPE")


def _patches(
    before: match.ParsedCataloguePacket, after: match.ParsedCataloguePacket, validated: ValidatedLocalRowDelta,
) -> tuple[tuple[CataloguePatch, ...], tuple[RoutinePatch, ...]]:
    """将已验证变更翻译为原查询真实载体字段与直接例程集合，额外变化均拒绝。"""
    roster, added_keys = _bound_roster(before, after, validated, _ADD_COUNTS, _CHANGE_COUNTS)
    catalogue: list[CataloguePatch] = []
    routines: list[RoutinePatch] = []
    added_scoped: Counter[str] = Counter()
    for key, kind, oid, subid, expected_fields in roster:
        new = _row(after.raw, key)
        oid_column = {"column": "attrelid", "index": "indexrelid"}.get(kind, "oid")
        historical._require(_oid(new[oid_column]) == oid and (kind != "column" or new["attnum"] == subid),
                            "HISTORICAL_RAW_RECORD_ADDRESS")
        carrier = _carrier(after.raw, kind, new)
        if key in added_keys:
            if carrier is not None:
                object_kind, name, definition = carrier
                added_scoped[object_kind] += 1
                catalogue.append(CataloguePatch(object_kind, oid, subid, name, (), historical._json(definition), None))
            continue
        old = _row(before.raw, key)
        fields = {field for field in old.keys() | new.keys() if field not in old or field not in new or old[field] != new[field]}
        prior = _carrier(before.raw, kind, old)
        if (
            tuple(sorted(fields)) != expected_fields or fields != _CHANGE_FIELDS.get(kind)
            or prior is None or carrier is None or prior[:2] != carrier[:2]
        ):
            raise HistoricalProofError("HISTORICAL_CHANGED_CARRIER_FIELDS")
        object_kind, name, live_definition = carrier
        path = historical._PATHS[object_kind]
        live_value = _value_at(object_kind, live_definition, path[0])
        old_value = _value_at(object_kind, prior[2], path[0])
        catalogue.append(CataloguePatch(object_kind, oid, subid, name, path, historical._json(live_value),
                                        historical._json(old_value)))
        if object_kind == "function" and (signature := _NATIVE_ROUTINES.get(_string(new["signature"]))) is not None:
            if not isinstance(live_definition, dict):
                raise HistoricalProofError("HISTORICAL_ROUTINE_CARRIER_SHAPE")
            metadata = {k: v for k, v in live_definition.items() if k != "prosrc"}
            routines.append(RoutinePatch(signature, oid, _string(old_value), historical._sha(_string(live_value)),
                                         historical._json(metadata)))
    historical._require(added_scoped == _ORIGINAL_ADDS and len(catalogue) == historical._CATALOGUE_PATCH_COUNT,
                        "HISTORICAL_ORIGINAL_CATALOGUE_DELTA_ROSTER")
    return tuple(catalogue), tuple(routines)


def build_live_delta(
    before: SnapshotInput, after: SnapshotInput, validated: ValidatedLocalRowDelta, context: HistoricalInstallContext,
) -> LiveDelta:
    """用当前锁定 context 和 MATCH 结果将实际快照转为历史读者输入，任一不符即拒绝。"""
    _verify_context(context)
    historical._require(
        type(validated) is ValidatedLocalRowDelta
        and validated.compiled_descriptor_sha256 == match.CATALOGUE_DESCRIPTOR_SHA256
        and historical._sha(d1._OBJECTS) == _OBJECTS_PIN,
        "HISTORICAL_VALIDATED_DELTA_PROVENANCE",
    )
    prior = _verified_packet(before, "before", validated.before, context)
    current = _verified_packet(after, "after-uncommitted", validated.after, context)
    quote_key = f"routine:{context.quote_oid}"
    quote = _row(current.raw, quote_key)
    historical._require(
        prior.raw.get(quote_key) == current.raw[quote_key] and _oid(quote["oid"]) == context.quote_oid
        and quote["signature"] == d1._QUOTE_SIGNATURE and historical._sha(_string(quote["prosrc"])) == d1._QUOTE_AFTER_SHA,
        "HISTORICAL_SAME_ROOT_QUOTE_IDENTITY",
    )
    catalogue, routines = _patches(prior, current, validated)
    lock = context.lock
    delta = LiveDelta(validated.compiled_descriptor_sha256, context.database_name, lock.database_oid, lock.backend_pid,
                      lock.top_xid8, context.tenant_id, context.quote_oid, catalogue, routines)
    _, catalogue_bodies = historical._catalogue_parameters(delta)
    historical._routine_parameters(delta, catalogue_bodies)
    return delta


def _overlay_patches(
    before: match.ParsedCataloguePacket, after: match.ParsedCataloguePacket, validated: ValidatedLocalRowDelta, base: LiveDelta,
) -> OverlayDelta:
    """按 B/C 同根目录和已验 validated 翻译前像，偏离原读栈载体或标识时拒绝。"""
    roster, added = _bound_roster(before, after, validated, overlay_evidence._ADDED, overlay_evidence._CHANGED)
    catalogue: list[CataloguePatch] = []
    publisher: RoutinePatch | None = None
    closure_oid: int | None = None
    triggers: dict[str, tuple[int, int]] = {}
    policies: dict[str, tuple[int, int]] = {}
    for key, raw_kind, oid, subid, expected_fields in roster:
        live_row = _row(after.raw, key)
        live = _carrier(after.raw, raw_kind, live_row)
        if live is None:
            raise HistoricalProofError("OVERLAY_CARRIER_OUT_OF_SCOPE")
        kind, name, definition = live
        if key in added:
            catalogue.append(CataloguePatch(kind, oid, subid, name, (), historical._json(definition), None))
            if kind == "relation" and name == _CLOSURE_RELATION:
                closure_oid = oid
            if kind == "trigger" and live_row["tgname"] in (_INSERT_TRIGGER, _ACTIVATE_TRIGGER):
                trigger_name = _string(live_row["tgname"])
                target = _oid(live_row["tgrelid"])
                config = _carrier(after.raw, "relation", _row(after.raw, f"relation:{target}"))
                if trigger_name in triggers or config is None or config[1] != _CONFIG_RELATION:
                    raise HistoricalProofError("OVERLAY_Q0_TRIGGER_IDENTITY")
                triggers[trigger_name] = (target, oid)
            continue
        old_row = _row(before.raw, key)
        prior = _carrier(before.raw, raw_kind, old_row)
        fields = tuple(sorted(field for field in old_row if old_row[field] != live_row[field]))
        if (
            prior is None or prior[:2] != live[:2] or old_row.keys() != live_row.keys()
            or fields != expected_fields or fields != overlay_evidence._CHANGED_MASKS[raw_kind]
        ):
            raise HistoricalProofError("OVERLAY_CARRIER_CHANGED_FIELDS")
        path = historical._OVERLAY_PATHS[kind]
        old_value = _value_at(kind, prior[2], path[0])
        live_value = _value_at(kind, definition, path[0])
        catalogue.append(CataloguePatch(kind, oid, subid, name, path, historical._json(live_value),
                                        historical._json(old_value)))
        if kind == "function":
            signature = _string(live_row["signature"])
            if publisher is not None or signature != overlay_evidence._PUBLISHER or not isinstance(definition, dict):
                raise HistoricalProofError("OVERLAY_PUBLISHER_DELTA_IDENTITY")
            publisher = RoutinePatch(
                signature, oid, _string(old_value), historical._sha(_string(live_value)),
                historical._json({field: value for field, value in definition.items() if field != "prosrc"}),
            )
        if kind == "policy":
            relation = _oid(live_row["polrelid"])
            policy_name = _string(name)
            if policy_name in policies:
                raise HistoricalProofError("OVERLAY_POLICY_DELTA_DUPLICATE")
            policies[policy_name] = (relation, oid)
    names = tuple(f"dayu_platform.{relation}.{_OPENING_POLICY}" for relation in _OPENING_RELATIONS)
    if publisher is None or closure_oid is None or triggers.keys() != {_INSERT_TRIGGER, _ACTIVATE_TRIGGER}:
        raise HistoricalProofError("OVERLAY_DIRECT_READBACK_TARGETS_ABSENT")
    if policies.keys() != set(names):
        raise HistoricalProofError("OVERLAY_POLICY_DELTA_SCOPE")
    config, insert = triggers[_INSERT_TRIGGER]
    active_config, activate = triggers[_ACTIVATE_TRIGGER]
    historical._require(config == active_config, "OVERLAY_Q0_TRIGGER_PARENT_DRIFT")
    portfolio, cash, lots = (policies[name] for name in names)
    return OverlayDelta(
        base, tuple(catalogue), publisher, readback.Q0TableOids(config, closure_oid, insert, activate),
        readback.OpeningPolicyOids(*portfolio, *cash, *lots),
    )


def build_overlay_delta(
    before: SnapshotInput, after: SnapshotInput, validated: ValidatedLocalRowDelta,
    context: HistoricalInstallContext, base: LiveDelta,
) -> OverlayDelta:
    """将已匹配的叠加前后像绑定到同笔原安装事务及其 V2 差量，失配时拒绝。"""
    _verify_context(context)
    lock = context.lock
    historical._require(
        (base.database_name, base.database_oid, base.backend_pid, base.transaction_id, base.tenant_id, base.quote_oid)
        == (context.database_name, lock.database_oid, lock.backend_pid, lock.top_xid8, context.tenant_id, context.quote_oid)
        and base.compiled_descriptor_sha256 == match.CATALOGUE_DESCRIPTOR_SHA256
        and type(validated) is ValidatedLocalRowDelta
        and validated.compiled_descriptor_sha256 == overlay_evidence.OVERLAY_DESCRIPTOR_SHA256
        and historical._sha(d1._OBJECTS) == _OBJECTS_PIN,
        "OVERLAY_VALIDATED_DELTA_PROVENANCE",
    )
    prior = _verified_packet(before, "before", validated.before, context)
    current = _verified_packet(after, "after-uncommitted", validated.after, context)
    return _overlay_patches(prior, current, validated, base)
