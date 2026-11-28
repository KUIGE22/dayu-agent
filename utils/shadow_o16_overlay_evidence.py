"""验证原 V2 到 D.2 正式叠加的本库目录差量。"""

from collections import Counter

from utils.shadow_o16_mixed_match import (
    SnapshotInput,
    ValidatedLocalRowDelta,
    ValidatedRowChange,
    _graph_delta,
    _ordered,
    _packet,
    _physical_graphs,
    _scope_digest,
    _verify_persistence,
)
from utils.shadow_o16_mixed_roster import AppLogin, normalize_app_login_pair
from utils.shadow_o16_mixed_match_rows import (
    Json,
    MatchError,
    Symbol,
    as_row,
    as_text,
    digest,
    index_row_witness,
    json_bytes,
    kind_of,
    native_symbols,
    project_row,
    read_json,
    require,
)

OVERLAY_DESCRIPTOR_SHA256 = "8a2bc3f87e2075bd9018e8e069d7de9adfecde5292fa5d589c85659cd9439ee8"
_OVERLAY_FORMAT = "DAYU_O16_D2_PORTABLE_OVERLAY_CATALOG_DELTA_V1"
_OVERLAY_ASSET_SHA256 = {
    "q0-authority-a2-v2.sql": "11a27a50abd3c39afff15e22323b24a3b183ae2f7c6505b2f0c62405c098551f",
    "economic-authority-v1.sql": "1c55d4d3faa7a6d7f55a5ab76fdd4ea17a95626d02d7bb7e023fc1574abb2e04",
}
_ADDED = {"column": 27, "constraint": 14, "index": 4, "policy": 3, "relation": 6, "routine": 11,
          "trigger": 22, "type": 4}
_CHANGED = {"column": 57, "relation": 1, "policy": 3, "routine": 1}
_CHANGED_MASKS = {
    "column": ("attacl",), "relation": ("relacl",), "policy": ("polwithcheck", "with_check"),
    "routine": ("definition", "prosrc"),
}
_PUBLISHER = "dayu_shadow_execution._assert_shadow_fill_publisher_v1(uuid,name,oid)"
_PUBLISHER_BODIES = (
    "d6252f466805497f2b2e2ea63b2c17984d2a4be7f0c702df1774886890f7ba3b",
    "bc2ef3e93f4cd16d1caed43521b543afb5c2f22829f23e7db914bc36bc4979b3",
)
_RELATION_MAINTENANCE_FIELDS = frozenset(("relpages", "reltuples", "relallvisible", "relfrozenxid", "relminmxid"))


def _compile_overlay(
    predecessor: SnapshotInput, installed: SnapshotInput,
    app: AppLogin | None,
) -> tuple[bytes, ValidatedLocalRowDelta]:
    """重制已批准叠加描述符，任何原生字段、绑定或范围偏差均拒绝。"""
    before = _packet(predecessor, "before")
    after = _packet(installed, "after-uncommitted")
    if app is not None:
        before, after = normalize_app_login_pair(before, after, app)
    require(all(before.witness[name] == after.witness[name] for name in ("database_oid", "backend_pid", "role_slots")),
            "OVERLAY_CATALOGUE_ROOT_MIXED")
    added = after.raw.keys() - before.raw.keys()
    changed = {key for key in before.raw.keys() & after.raw.keys() if before.raw[key] != after.raw[key]}
    require(before.raw.keys() <= after.raw.keys() and Counter(map(kind_of, added)) == _ADDED
            and Counter(map(kind_of, changed)) == _CHANGED,
            "OVERLAY_CATALOGUE_ROW_SCOPE")
    old_symbols = native_symbols(before.witness, before.raw, before.typed)
    new_symbols = native_symbols(after.witness, after.raw, after.typed)
    _verify_persistence(old_symbols, new_symbols)
    edges = _graph_delta(_physical_graphs(before.witness), _physical_graphs(after.witness), old_symbols, new_symbols)
    scope = {"before": _scope_digest(before, old_symbols), "after-uncommitted": _scope_digest(after, new_symbols)}
    older = index_row_witness(before.raw, before.witness, before.typed, changed, old_symbols)
    newer = index_row_witness(after.raw, after.witness, after.typed, added | changed, new_symbols)
    additions: list[Json] = []
    changes: list[Json] = []
    local: list[tuple[str, Symbol, ValidatedRowChange]] = []
    for key in sorted(added | changed):
        kind = kind_of(key)
        post = as_row(read_json(after.raw[key]))
        identity, new_values = project_row(key, post, newer)
        target = newer.raw_keys[key]
        old_hash = None
        fields: tuple[str, ...] = ()
        if key in added:
            additions.append((kind, identity, new_values))
        else:
            prior = as_row(read_json(before.raw[key]))
            old_identity, old_values = project_row(key, prior, older)
            require(identity == old_identity and target == older.raw_keys[key], "OVERLAY_CATALOGUE_ROW_REIDENTIFIED")
            fields = tuple(sorted(field for field in post if prior[field] != post[field]))
            require(fields == _CHANGED_MASKS[kind], "OVERLAY_CATALOGUE_CHANGED_FIELD_SCOPE")
            if kind == "routine":
                require(prior["signature"] == _PUBLISHER and
                        tuple(digest(as_text(row["prosrc"])) for row in (prior, post)) == _PUBLISHER_BODIES,
                        "OVERLAY_PUBLISHER_BODY_DRIFT")
            changes.append((kind, identity, fields, old_values, new_values))
            old_hash = digest(before.raw[key])
        local.append((kind, identity, ValidatedRowChange(key, old_hash, digest(after.raw[key]), target, fields)))

    old_ids, new_ids = set(old_symbols.values()), set(new_symbols.values())
    descriptor = json_bytes({
        "format": _OVERLAY_FORMAT,
        "server_version_num": 160014,
        "overlay_assets_sha256": _OVERLAY_ASSET_SHA256,
        "input_scope_schema_sha256": digest(json_bytes(scope)),
        "identities": _ordered((symbol, symbol in old_ids, symbol in new_ids) for symbol in old_ids | new_ids),
        "added": _ordered(additions),
        "changed": _ordered(changes),
        "dependency_edges": edges,
    })
    bindings = tuple(value for _, _, value in sorted(local, key=lambda item: json_bytes((item[0], item[1]))))
    return descriptor, ValidatedLocalRowDelta(digest(descriptor), before.hashes, after.hashes, bindings)


def validate_overlay_delta(
    descriptor_bytes: bytes, predecessor: SnapshotInput, installed: SnapshotInput,
    *, app: AppLogin | None = None,
) -> ValidatedLocalRowDelta:
    """从原 V2 和叠加后的同库证据重制已批准描述符，并绑定每条改变的本库记录。

    输入为固定描述符字节、叠加前后的原生目录快照。任一证据失配时抛出 MatchError。
    """
    require(digest(descriptor_bytes) == OVERLAY_DESCRIPTOR_SHA256, "OVERLAY_DESCRIPTOR_PIN_DRIFT")
    try:
        candidate, result = _compile_overlay(predecessor, installed, app)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MatchError(f"OVERLAY_CATALOGUE_EVIDENCE:{type(exc).__name__}") from None
    require(candidate == descriptor_bytes, "OVERLAY_CATALOGUE_DESCRIPTOR_DRIFT")
    return result


def installed_catalogue_sha256(source: SnapshotInput) -> str:
    """从当前 source 复算本库已装目录摘要，字段或依赖证据失配时拒绝。

    保留本库对象地址、关系文件身份、成员授权及每条依赖边。关系计数与冻结事务位点允许原维护更新。
    """
    try:
        packet = _packet(source, "after-uncommitted")
        symbols = native_symbols(packet.witness, packet.raw, packet.typed)
        scope = _scope_digest(packet, symbols)
        raw_hashes = {
            key: digest(json_bytes({field: value for field, value in as_row(read_json(row)).items()
                                   if field not in _RELATION_MAINTENANCE_FIELDS}))
            if kind_of(key) == "relation" else digest(row)
            for key, row in packet.raw.items()
        }
        dependencies = {
            name: digest(json_bytes(_ordered(edges.items())))
            for name, edges in _physical_graphs(packet.witness).items()
        }
        return digest(json_bytes({
            "format": "DAYU_O16_D2_INSTALLED_CATALOGUE_V1",
            "database_oid": packet.witness["database_oid"],
            "roles": packet.witness["role_slots"],
            "addresses": _ordered((physical, name) for physical, name in symbols.items()),
            "raw_rows": raw_hashes,
            "typed_scope_sha256": scope,
            "dependency_sha256": dependencies,
        }))
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MatchError(f"OVERLAY_INSTALLED_CATALOGUE_EVIDENCE:{type(exc).__name__}") from None
