"""从原 V2 校验视图中剥离一个实物证据完整的 APP 登录绑定。"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from utils.shadow_o16_mixed_match_rows import (
    Address,
    Json,
    MatchError,
    RawCatalog,
    Row,
    address,
    as_array,
    as_int,
    as_row,
    as_text,
    catalog_oid,
    class_ids,
    kind_of,
    native_address,
    read_json,
    require,
)

if TYPE_CHECKING:
    from utils.shadow_o16_mixed_match import ParsedCataloguePacket

_APP_GROUP = "dayu_platform_app"
_GRANTOR = "postgres"
_ROLE_CATALOG = "pg_authid"
_MEMBER_CATALOG = "pg_auth_members"
_ADMIN_FLAGS = ("rolsuper", "rolcreaterole", "rolcreatedb", "rolreplication", "rolbypassrls")
_ROLE_FLAGS = ("rolinherit", *_ADMIN_FLAGS)
_ROLE_KEYS = frozenset((*_ROLE_FLAGS, "oid", "rolname", "rolcanlogin", "rolconnlimit", "rolconfig", "rolvaliduntil"))
_MEMBERSHIP_FIELDS = ("roleid", "member", "grantor")
_MEMBERSHIP_KEYS = frozenset((*_MEMBERSHIP_FIELDS, "oid", "admin_option", "set_option", "inherit_option"))
_NATIVE_KEYS = frozenset((
    "classid", "objid", "objsubid", "catalog_class", "address_type", "object_names", "object_args",
    "display_type", "display_schema", "display_name", "display_identity", "status",
))
_DIRECT_KEYS = frozenset((
    "classid", "objid", "objsubid", "source_scope", "source_catalog", "raw_key", "field", "raw_value",
    "shape", "lower_bound", "upper_bound", "items",
))
_ITEM_KEYS = frozenset(("ordinal", "subscript", "value", "disposition", "target"))


@dataclass(frozen=True, slots=True)
class AppLogin:
    """由当前数据库管理员显式读取并准入的 APP 登录名及 OID。"""

    login_name: str
    login_oid: int


@dataclass(frozen=True, slots=True)
class _Binding:
    """本库被证明可剥离的两条物理记录与已有权威端点。"""

    login: Address
    membership: Address
    group: Address
    grantor: Address

    @property
    def raw_keys(self) -> frozenset[str]:
        """返回该绑定的两条原目录键。"""
        return frozenset((f"role:{self.login[1]}", f"membership:{self.membership[1]}"))

    @property
    def removed_addresses(self) -> frozenset[Address]:
        """返回该绑定的两条可剥离物理地址。"""
        return frozenset((self.login, self.membership))

    def references(self) -> dict[str, Address]:
        """返回实际成员记录的三个目标地址。"""
        return {"roleid": self.group, "member": self.login, "grantor": self.grantor}


def _roles(raw: RawCatalog, app: AppLogin) -> dict[str, tuple[int, Row]]:
    """从 raw 读取 app、原 APP 组及 postgres，歧义或缺失时抛 MatchError。"""
    names = {app.login_name, _APP_GROUP, _GRANTOR}
    require(len(names) == 3 and bool(app.login_name) and "\x00" not in app.login_name
            and type(app.login_oid) is int and 0 < app.login_oid < 2**32, "MATCH_APP_ADMITTED_IDENTITY")
    roles: dict[str, tuple[int, Row]] = {}
    for key, value in raw.items():
        if kind_of(key) != "role":
            continue
        row = as_row(read_json(value))
        for name in names:
            if row["rolname"] == name:
                oid = catalog_oid(row["oid"])
                require(oid > 0 and name not in roles and key == f"role:{oid}", "MATCH_APP_ROLE_ADDRESS")
                roles[name] = oid, row
    require(roles.keys() == names and len({oid for oid, _ in roles.values()}) == 3, "MATCH_APP_ROLE_SCOPE")
    return roles


def _membership(raw: RawCatalog, app_oid: int, group_oid: int, grantor_oid: int) -> int:
    """读取 raw 中 app_oid 的唯一 SET-only 成员关系，越权或缺失时抛 MatchError。"""
    result: int | None = None
    for key, value in raw.items():
        if kind_of(key) != "membership":
            continue
        row = as_row(read_json(value))
        ends = tuple(catalog_oid(row[field]) for field in _MEMBERSHIP_FIELDS)
        if app_oid not in ends:
            continue
        oid = catalog_oid(row["oid"])
        require(result is None and oid > 0 and key == f"membership:{oid}" and frozenset(row) == _MEMBERSHIP_KEYS
                and ends == (group_oid, app_oid, grantor_oid) and row["admin_option"] is False
                and row["inherit_option"] is False and row["set_option"] is True, "MATCH_APP_DIRECT_MEMBERSHIP")
        result = oid
    if result is None:
        raise MatchError("MATCH_APP_MEMBERSHIP_MISSING")
    return result


def _bind(packet: "ParsedCataloguePacket", app: AppLogin) -> _Binding:
    """核对 packet 中 APP 登录、权限和物理前驱，失配抛 MatchError。"""
    roles = _roles(packet.raw, app)
    app_oid, login = roles[app.login_name]
    group_oid, group = roles[_APP_GROUP]
    grantor_oid, grantor = roles[_GRANTOR]
    require(app_oid == app.login_oid and frozenset(login) == _ROLE_KEYS and login["rolcanlogin"] is True
            and all(login[flag] is False for flag in _ROLE_FLAGS) and as_int(login["rolconnlimit"]) == -1
            and login["rolconfig"] is None and login["rolvaliduntil"] is None, "MATCH_APP_LOGIN_FLAGS")
    require(group["rolcanlogin"] is False and all(group[flag] is False for flag in _ADMIN_FLAGS)
            and grantor["rolcanlogin"] is True and grantor["rolsuper"] is True,
            "MATCH_APP_ORIGINAL_GROUP_OR_GRANTOR")
    roles_seen = frozenset((app_oid, group_oid, grantor_oid))
    for slot in map(as_row, as_array(packet.witness["role_slots"])):
        require(as_int(slot["login_oid"]) not in roles_seen and slot["login_name"] != app.login_name,
                "MATCH_APP_OVERLAPS_ORIGINAL_LOGIN")
    member_oid = _membership(packet.raw, app_oid, group_oid, grantor_oid)
    classes = class_ids(packet.witness)
    role_class = classes[_ROLE_CATALOG]
    binding = _Binding((role_class, app_oid, 0), (classes[_MEMBER_CATALOG], member_oid, 0),
                       (role_class, group_oid, 0), (role_class, grantor_oid, 0))
    physical_by_key = as_row(packet.witness["raw_catalog_keys"])
    observed = {key: physical for key, value in physical_by_key.items()
                if (physical := address(as_array(value))) in binding.removed_addresses}
    require(observed == {f"role:{app_oid}": binding.login, f"membership:{member_oid}": binding.membership}
            and physical_by_key[f"role:{group_oid}"] == list(binding.group)
            and physical_by_key[f"role:{grantor_oid}"] == list(binding.grantor), "MATCH_APP_RAW_WITNESS_SCOPE")
    return binding


def _native_rows(witness: Row, app: AppLogin, binding: _Binding) -> tuple[list[Json], Row]:
    """验证 witness 的四个实物端点并返回保留的行及 APP 角色行；失配抛 MatchError。"""
    expected: dict[Address, tuple[str, str, list[str]]] = {
        binding.login: (_ROLE_CATALOG, "role", [app.login_name]),
        binding.group: (_ROLE_CATALOG, "role", [_APP_GROUP]),
        binding.grantor: (_ROLE_CATALOG, "role", [_GRANTOR]),
        binding.membership: (_MEMBER_CATALOG, "role membership", []),
    }
    retained: list[Json] = []
    observed: dict[Address, Row] = {}
    for value in as_array(witness["native_identities"]):
        row = as_row(value)
        physical = native_address(row)
        if physical in expected:
            require(physical not in observed and frozenset(row) == _NATIVE_KEYS and row["status"] == "NATIVE_IDENTIFIED"
                    and (row["catalog_class"], row["address_type"], row["object_names"]) == expected[physical]
                    and row["object_args"] == [] and row["display_type"] == row["address_type"]
                    and row["display_schema"] is None and isinstance(row["display_identity"], str)
                    and row["display_name"] == (expected[physical][2][0] if physical != binding.membership else None),
                    "MATCH_APP_NATIVE_ADDRESS")
            observed[physical] = row
        if physical not in binding.removed_addresses:
            retained.append(row)
    require(observed.keys() == expected.keys(), "MATCH_APP_NATIVE_ADDRESS_SCOPE")
    return retained, observed[binding.login]


def _reject_grants(witness: Row, binding: _Binding) -> None:
    """检查完整 witness 中 binding 无额外依赖和 ACL 项，出现即抛 MatchError。"""
    removed = binding.removed_addresses
    for name in ("pg_depend", "pg_shdepend"):
        for row in map(as_row, as_array(witness[name])):
            require(native_address(row) not in removed and native_address(row, "ref") not in removed,
                    "MATCH_APP_EXTRA_DEPENDENCY")
    for rows in as_row(witness["ordered_acl"]).values():
        for row in map(as_row, as_array(rows)):
            for item in map(as_row, as_array(row["per_item_privileges"])):
                require(binding.login[1] not in (catalog_oid(item["grantor"]), catalog_oid(item["grantee"])),
                        "MATCH_APP_EXTRA_ACL")


def _direct_membership(row: Row, field: str, target: Address, binding: _Binding) -> None:
    """验证 row 只证明 binding 的原生 field 到 target 引用，失配抛 MatchError。"""
    require(frozenset(row) == _DIRECT_KEYS and row["source_scope"] == "RAW" and row["source_catalog"] == _MEMBER_CATALOG
            and row["raw_key"] == f"membership:{binding.membership[1]}"
            and row["field"] == field and row["shape"] == "SCALAR" and row["raw_value"] == str(target[1])
            and row["lower_bound"] is None and row["upper_bound"] is None, "MATCH_APP_DIRECT_FIELD_SHAPE")
    items = as_array(row["items"])
    require(len(items) == 1, "MATCH_APP_DIRECT_ITEM_COUNT")
    item = as_row(items[0])
    require(frozenset(item) == _ITEM_KEYS and as_int(item["ordinal"]) == 0
            and item["subscript"] is None and item["disposition"] == "TARGET"
            and as_int(item["value"]) == target[1] and address(as_array(item["target"])) == target,
            "MATCH_APP_DIRECT_FIELD_TARGET")


def _source_fields(typed: Row, binding: _Binding) -> list[Json]:
    """从 typed 中移除 binding 的三个准确直接字段，额外引用抛 MatchError。"""
    expected = binding.references()
    removed = binding.removed_addresses
    observed: set[str] = set()
    retained: list[Json] = []
    for row in map(as_row, as_array(typed["source_fields"])):
        physical = native_address(row)
        if physical == binding.membership:
            name = as_text(row["field"])
            require(name in expected and name not in observed, "MATCH_APP_EXTRA_MEMBERSHIP_FIELD")
            _direct_membership(row, name, expected[name], binding)
            observed.add(name)
            continue
        require(physical not in removed and row["raw_key"] not in binding.raw_keys, "MATCH_APP_EXTRA_DIRECT_SOURCE")
        for item in map(as_row, as_array(row["items"])):
            ref = item["target"]
            require(ref is None or address(as_array(ref)) not in removed, "MATCH_APP_EXTRA_DIRECT_TARGET")
        retained.append(row)
    require(observed == expected.keys(), "MATCH_APP_DIRECT_FIELD_SCOPE")
    return retained


def _targets(typed: Row, native_login: Row, binding: _Binding) -> list[Json]:
    """移除 typed 中 binding 的唯一角色目标，并核对完全相同的 native_login。"""
    found = False
    retained: list[Json] = []
    for row in map(as_row, as_array(typed["targets"])):
        physical = native_address(row)
        if physical not in binding.removed_addresses:
            retained.append(row)
            continue
        require(physical == binding.login and not found and "facts" in row and row["facts"] is None
                and {k: v for k, v in row.items() if k != "facts"} ==
                {k: v for k, v in native_login.items() if k != "status"}, "MATCH_APP_TYPED_ROLE_TARGET")
        found = True
    require(found, "MATCH_APP_TYPED_ROLE_TARGET_MISSING")
    return retained


def _normalize(packet: "ParsedCataloguePacket", app: AppLogin) -> tuple["ParsedCataloguePacket", _Binding]:
    """核对 packet 的 app 全套证据，并返回仅移除其两条记录的校验视图。"""
    binding = _bind(packet, app)
    native, login = _native_rows(packet.witness, app, binding)
    _reject_grants(packet.witness, binding)
    raw_keys = binding.raw_keys
    witness: dict[str, Json] = dict(packet.witness)
    witness["native_identities"] = native
    witness["raw_catalog_keys"] = {key: value for key, value in as_row(packet.witness["raw_catalog_keys"]).items()
                                   if key not in raw_keys}
    typed: dict[str, Json] = dict(packet.typed)
    typed["source_fields"] = _source_fields(packet.typed, binding)
    typed["targets"] = _targets(packet.typed, login, binding)
    raw = {key: value for key, value in packet.raw.items() if key not in raw_keys}
    return replace(packet, raw=raw, witness=witness, typed=typed), binding


def normalize_app_login(packet: "ParsedCataloguePacket", app: AppLogin) -> "ParsedCataloguePacket":
    """校验证据内 app 的单阶段绑定并返回视图，失配抛 MatchError。"""
    try:
        normalized, _ = _normalize(packet, app)
    except (KeyError, TypeError, ValueError) as exc:
        raise MatchError(f"MATCH_APP_PACKET:{type(exc).__name__}") from None
    return normalized


def normalize_app_login_pair(before: "ParsedCataloguePacket", after: "ParsedCataloguePacket", app: AppLogin) -> tuple["ParsedCataloguePacket", "ParsedCataloguePacket"]:
    """要求 before 与 after 同根保持 app 和成员对象，返回两份摘要不变的视图。"""
    try:
        prior, left = _normalize(before, app)
        current, right = _normalize(after, app)
    except (KeyError, TypeError, ValueError) as exc:
        raise MatchError(f"MATCH_APP_PACKET:{type(exc).__name__}") from None
    require(left == right and all(before.witness[key] == after.witness[key] for key in ("database_oid", "backend_pid")),
            "MATCH_APP_STAGE_BINDING_CHANGED")
    return prior, current
