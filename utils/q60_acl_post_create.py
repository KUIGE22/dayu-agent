"""Q60 原 DCL 的执行前保护与精确 ACL 状态转移后验；不改源、不提交、不接纳旧对象权限漂移。"""

from dataclasses import dataclass
from hashlib import sha256
import json

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_acl_resolution as parser
from utils import q60_post_create as guard
from utils import q60_table_post_create as tableguard
from utils.q60_cross_migration_preconditions import assert_acl_cross_preconditions

_PROTECTED = "Q60_ACL_PROTECTED_OBJECT_CHANGE"
_COLUMN_PRIVILEGES = frozenset(("select", "insert", "update", "references"))
_CATALOGS = {
    "table": ("relations", "pg_catalog.pg_class", "relowner", "relacl", "1259", "r"),
    "function": ("routines", "pg_catalog.pg_proc", "proowner", "proacl", "1255", "f"),
    "schema": ("namespaces", "pg_catalog.pg_namespace", "nspowner", "nspacl", "2615", "n"),
    "type": ("types", "pg_catalog.pg_type", "typowner", "typacl", "1247", "T"),
}
_DEPENDENCY_FIELDS = ("dbid", "classid", "objid", "objsubid", "refclassid", "refobjid")


@dataclass(frozen=True, order=True)
class Privilege:
    """aclexplode 的实际 grantor/grantee/privilege/grant option 四元组。"""

    grantor: str
    grantee: str
    name: str
    grantable: bool


@dataclass(frozen=True)
class Target:
    """执行前真实解析的精确对象身份及属主；列权限复用父表的类/OID。"""

    kind: str
    name: str
    oid: str
    owner: str


@dataclass(frozen=True)
class AclState:
    """目标或列的原始 ACL、规范权限集与列号；NULL 默认值不与空 ACL 混同。"""

    target: Target
    subid: int
    raw: tuple[str, ...] | None
    privileges: frozenset[Privilege]


def _identity(state: AclState) -> tuple[str, str, int]:
    """参数为 ACL 状态；返回跨目录无冲突的三元身份；不支持对象种类抛 KeyError。"""
    return _CATALOGS[state.target.kind][4], state.target.oid, state.subid


def _raw(value: JsonValue) -> tuple[str, ...] | None:
    """参数为目录原始 ACL；返回保留 NULL/空数组区别的值；坏形状抛 ValueError。"""
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError("Q60_ACL_RAW_SHAPE")
    return tuple(item for item in value if isinstance(item, str))


def _explode(connection: Connection, raw: tuple[str, ...] | None, default_kind: str, owner: str) -> frozenset[Privilege]:
    """参数为真实原 ACL、对象默认种类及属主；返回 PG aclexplode 规范四元组；重复/坏行或查询失败抛异常。"""
    if default_kind == "c" and not raw:
        return frozenset()
    rows = connection.exec_driver_sql(
        'SELECT x.grantor::text,x.grantee::text,x.privilege_type,x.is_grantable FROM pg_catalog.aclexplode(COALESCE(%s::aclitem[],pg_catalog.acldefault(%s::"char",%s::oid))) x',
        (list(raw) if raw is not None else None, default_kind, owner))
    result: set[Privilege] = set()
    for grantor, grantee, name, grantable in rows:
        if not isinstance(grantor, str) or not isinstance(grantee, str) or not isinstance(name, str) or type(grantable) is not bool:
            guard._deny(connection, "55000", "Q60_ACL_EXPLODE_SHAPE")
        assert isinstance(grantor, str) and isinstance(grantee, str) and isinstance(name, str) and type(grantable) is bool
        item = Privilege(grantor, grantee, name.lower(), grantable)
        if item in result:
            guard._deny(connection, "55000", "Q60_ACL_DUPLICATE_PRIVILEGE")
        result.add(item)
    return frozenset(result)


def _role_ids(connection: Connection, specification: parser.DCL) -> tuple[str, ...]:
    """参数为连接及完整 DCL；返回全部实际角色 OID（PUBLIC 为0）；缺角色立即抛 PG 拒绝。"""
    result: list[str] = []
    for name in specification.roles:
        identity: JsonValue = "0" if name == "public" else connection.exec_driver_sql(
            "SELECT oid::text FROM pg_catalog.pg_roles WHERE rolname=%s", (name,)).scalar_one_or_none()
        if not isinstance(identity, str):
            guard._deny(connection, "42704", "Q60_ACL_ROLE_MISSING:" + name)
        assert isinstance(identity, str)
        result.append(identity)
    return tuple(result)


def _resolve(connection: Connection, before: dict[str, JsonValue], kind: str, name: str) -> Target:
    """参数为连接、真实前像、种类及精确源身份；返回实际目标/owner；不存在、越界或前像漂移抛 PG 拒绝。"""
    if kind == "table":
        query = "SELECT pg_catalog.to_regclass(%s)::oid::text"
    elif kind == "function":
        query = "SELECT pg_catalog.to_regprocedure(%s)::oid::text"
    elif kind == "schema":
        query = "SELECT oid::text FROM pg_catalog.pg_namespace WHERE nspname=%s"
    else:
        query = "SELECT pg_catalog.to_regtype(%s)::oid::text"
    identity: JsonValue = connection.exec_driver_sql(query, (name,)).scalar_one_or_none()
    if not isinstance(identity, str):
        guard._deny(connection, "42704", "Q60_ACL_TARGET_MISSING:" + name)
    key, catalog, owner_field, _acl, _classid, _default = _CATALOGS[kind]
    candidates = [row for row in guard._entries(before, key) if row["oid"] == identity]
    if len(candidates) != 1:
        guard._deny(connection, "55000", "Q60_ACL_TARGET_OUTSIDE_BEFORE:" + name)
    row = candidates[0]
    actual: JsonValue = connection.exec_driver_sql(f"SELECT pg_catalog.to_jsonb(c)::text FROM {catalog} c WHERE c.oid=%s", (identity,)).scalar_one()
    if not isinstance(actual, str) or json.loads(actual) != row:
        guard._deny(connection, "55000", "Q60_ACL_TARGET_BEFORE_DRIFT:" + name)
    if kind == "table" and row["relkind"] not in ("r", "p", "v", "m", "f"):
        guard._deny(connection, "0A000", "Q60_ACL_RELATION_KIND_UNSUPPORTED")
    if kind == "function" and row["prokind"] != "f":
        guard._deny(connection, "0A000", "Q60_ACL_ROUTINE_KIND_UNSUPPORTED")
    owner = guard._oid(row, owner_field)
    if connection.exec_driver_sql("SELECT rolsuper OR oid=%s::oid FROM pg_catalog.pg_roles WHERE rolname=current_user", (owner,)).scalar_one() is not True:
        guard._deny(connection, "0A000", "Q60_ACL_GRANTOR_OWNER_OR_SUPERUSER_REQUIRED")
    assert isinstance(identity, str)
    return Target(kind, name, identity, owner)


def _states(connection: Connection, catalog: dict[str, JsonValue], targets: tuple[Target, ...]) -> dict[tuple[str, str, int], AclState]:
    """参数为连接、目录快照及真实目标；返回对象和全部列的规范 ACL 状态；缺对象/列或坏形状抛异常。"""
    result: dict[tuple[str, str, int], AclState] = {}
    for target in targets:
        key, _catalog, owner_field, acl_field, _classid, default = _CATALOGS[target.kind]
        rows = [row for row in guard._entries(catalog, key) if row["oid"] == target.oid]
        if len(rows) != 1 or rows[0][owner_field] != target.owner:
            guard._deny(connection, "55000", "Q60_ACL_OWNER_OR_OBJECT_CHANGED")
        raw = _raw(rows[0][acl_field])
        state = AclState(target, 0, raw, _explode(connection, raw, default, target.owner))
        result[_identity(state)] = state
        if target.kind == "table":
            for column in guard._entries(catalog, "columns"):
                if column["attrelid"] != target.oid or column["attisdropped"] is True:
                    continue
                subid = column["attnum"]
                if type(subid) is not int or subid <= 0:
                    continue
                raw = _raw(column["attacl"])
                state = AclState(target, subid, raw, _explode(connection, raw, "c", target.owner))
                result[_identity(state)] = state
    return result


def _protected_projection(connection: Connection, catalog: dict[str, JsonValue], protected: dict[str, JsonValue]) -> None:
    """参数为当前快照和原根初始保护像；返回无；旧对象 ACL/owner/列权限/角色治理改变或消失抛42501。"""
    if set(catalog) != set(protected):
        guard._deny(connection, "55000", "Q60_ACL_PROTECTED_KEYS_MISMATCH")
    for key, _catalog, owner_field, acl_field, _classid, _default in _CATALOGS.values():
        current = {guard._oid(row): row for row in guard._entries(catalog, key)}
        for original in guard._entries(protected, key):
            row = current.get(guard._oid(original))
            if row is None or row[owner_field] != original[owner_field] or row[acl_field] != original[acl_field]:
                guard._deny(connection, "42501", _PROTECTED)
    columns = {(row["attrelid"], row["attnum"]): row for row in guard._entries(catalog, "columns")}
    for original in guard._entries(protected, "columns"):
        row = columns.get((original["attrelid"], original["attnum"]))
        if row is None or row["attacl"] != original["attacl"]:
            guard._deny(connection, "42501", _PROTECTED)
    roles = {guard._oid(row): row for row in guard._entries(catalog, "roles")}
    if any(roles.get(guard._oid(row)) != row for row in guard._entries(protected, "roles")):
        guard._deny(connection, "42501", _PROTECTED)
    if catalog["members"] != protected["members"] or catalog["default_acl"] != protected["default_acl"]:
        guard._deny(connection, "42501", _PROTECTED)


def _affected(connection: Connection, before: dict[str, JsonValue], states: dict[tuple[str, str, int], AclState],
              target: Target, privilege: str, columns: tuple[str, ...], revoke: bool) -> tuple[tuple[str, str, int], ...]:
    """参数为前像、状态、目标及源权限/列范围；返回精确受影响状态身份；缺列抛PG拒绝，不吞表级REVOKE的列副作用。"""
    classid = _CATALOGS[target.kind][4]
    if columns:
        result: list[tuple[str, str, int]] = []
        for name in columns:
            matches = [row for row in guard._entries(before, "columns") if row["attrelid"] == target.oid and row["attname"] == name and row["attisdropped"] is False]
            if len(matches) != 1 or type(matches[0]["attnum"]) is not int or matches[0]["attnum"] <= 0:
                guard._deny(connection, "42703", "Q60_ACL_COLUMN_MISSING:" + name)
            subid = matches[0]["attnum"]
            assert type(subid) is int
            result.append((classid, target.oid, subid))
        return tuple(result)
    result = [(classid, target.oid, 0)]
    if target.kind == "table" and revoke and privilege in _COLUMN_PRIVILEGES:
        # PG 表级 REVOKE 同时清理对应列权限；不能只核验 relacl。
        result.extend(identity for identity, state in states.items()
                      if state.target == target and state.subid > 0 and state.raw is not None)
    return tuple(result)


def _transition(connection: Connection, before: dict[str, JsonValue], states: dict[tuple[str, str, int], AclState],
                targets: tuple[Target, ...], roles: tuple[str, ...], specification: parser.DCL) -> tuple[
                    dict[tuple[str, str, int], frozenset[Privilege]], frozenset[tuple[str, str, int]]]:
    """参数为原状态和完整源DCL；返回独立模拟的全部期望权限及受影响身份；依赖授权链或未知语义抛PG拒绝。"""
    expected = {identity: state.privileges for identity, state in states.items()}
    affected: set[tuple[str, str, int]] = set()
    for target in targets:
        for name, columns in specification.privileges:
            names = (_COLUMN_PRIVILEGES if columns else parser._PRIVILEGES[specification.kind] - {"all"}) if name == "all" else frozenset((name,))
            for privilege in names:
                for identity in _affected(connection, before, states, target, privilege, columns, specification.operation == "revoke"):
                    affected.add(identity)
                    entries = set(expected[identity])
                    for role in roles:
                        matches = {item for item in entries if item.grantor == target.owner and item.grantee == role and item.name == privilege}
                        if specification.operation == "grant":
                            grantable = specification.grant_option or any(item.grantable for item in matches)
                            entries.difference_update(matches)
                            entries.add(Privilege(target.owner, role, privilege, grantable))
                        else:
                            if role != target.owner and any(item.grantor == role and item.name == privilege for item in entries) and any(item.grantable for item in matches):
                                guard._deny(connection, "0A000", "Q60_ACL_DEPENDENT_GRANTS_REQUIRE_VERIFIER")
                            entries.difference_update(matches)
                            if specification.grant_option_only:
                                entries.update(Privilege(item.grantor, item.grantee, item.name, False) for item in matches)
                    expected[identity] = frozenset(entries)
    return expected, frozenset(affected)


def _preflight_protected(connection: Connection, protected: dict[str, JsonValue], states: dict[tuple[str, str, int], AclState],
                         expected: dict[tuple[str, str, int], frozenset[Privilege]], affected: frozenset[tuple[str, str, int]]) -> None:
    """参数为初始保护像、执行前状态及独立转移；返回无；源DCL将改旧对象的ACL/权限时在执行前抛42501。"""
    protected_ids = {(_CATALOGS[kind][4], guard._oid(row))
                     for kind in _CATALOGS for row in guard._entries(protected, _CATALOGS[kind][0])}
    for identity in affected:
        state = states[identity]
        # 首次 DCL 会把 NULL 默认 ACL 实体化，即使权限集合相同也会改保护像。
        if (identity[0], identity[1]) in protected_ids and (
            expected[identity] != state.privileges or state.raw is None
        ):
            guard._deny(connection, "42501", _PROTECTED)


def _dependency_order(row: dict[str, JsonValue]) -> tuple[int, int, int, int, int, int, str]:
    """参数为PG共享依赖行；返回与原快照SQL一致的数字OID排序键；坏字段抛ValueError。"""
    values = [int(str(row[field])) for field in _DEPENDENCY_FIELDS]
    return values[0], values[1], values[2], values[3], values[4], values[5], str(row["deptype"])


def _shared_dependencies(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                         states: dict[tuple[str, str, int], AclState], affected: frozenset[tuple[str, str, int]]) -> None:
    """参数为真实前后像、后ACL与受影响身份；返回无；owner以外的精确ACL角色依赖不符或有无关变化抛PG拒绝。"""
    # 同一数值 OID 可出现在不同目录；共享依赖必须按类、对象及列三元身份匹配。
    expected = [row for row in guard._entries(before, "shared_dependencies") if not (
        row["deptype"] == "a" and (str(row["classid"]), str(row["objid"]), int(str(row["objsubid"]))) in affected)]
    dbid: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()").scalar_one()
    for identity in affected:
        state = states[identity]
        roles = {role for item in state.privileges for role in (item.grantor, item.grantee)
                 if role not in ("0", state.target.owner)}
        for role in roles:
            expected.append({"dbid": dbid, "classid": identity[0], "objid": identity[1], "objsubid": identity[2],
                             "refclassid": "1260", "refobjid": role, "deptype": "a"})
    if sorted(expected, key=_dependency_order) != guard._entries(after, "shared_dependencies"):
        guard._deny(connection, "55000", "Q60_ACL_SHARED_DEPENDENCY_MISMATCH")


def _catalog_transition(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                        states: dict[tuple[str, str, int], AclState], affected: frozenset[tuple[str, str, int]]) -> None:
    """参数为完整前后像及已经验明的ACL范围；返回无；除源ACL字段和精确角色依赖以外任何对象/旧字段变化抛PG拒绝。"""
    if set(before) != set(after):
        guard._deny(connection, "55000", "Q60_ACL_CATALOG_KEYS_MISMATCH")
    for key in before:
        if key == "shared_dependencies":
            continue
        old = before[key]
        if key in {value[0] for value in _CATALOGS.values()} | {"columns"}:
            rows: list[JsonValue] = []
            for original in guard._entries(before, key):
                row = dict(original)
                for identity in affected:
                    state = states[identity]
                    category, _catalog, _owner, acl_field, _classid, _default = _CATALOGS[state.target.kind]
                    if state.subid:
                        matches = key == "columns" and row["attrelid"] == state.target.oid and row["attnum"] == state.subid
                        field = "attacl"
                    else:
                        matches = key == category and row["oid"] == state.target.oid
                        field = acl_field
                    if matches:
                        row[field] = [value for value in state.raw] if state.raw is not None else None
                rows.append(row)
            old = rows if before[key] is not None else None
        if old != after[key]:
            guard._deny(connection, "55000", "Q60_ACL_UNEXPECTED_CATALOG_MUTATION:" + key)
    _shared_dependencies(connection, before, after, states, affected)


def _proof(state: AclState, expected: frozenset[Privilege], actual: AclState) -> dict[str, JsonValue]:
    """参数为原状态、独立期望与真实后状态；返回含grantor/owner/列/option的完整证明；无预期异常。"""
    return {"classid": _identity(state)[0], "oid": state.target.oid, "column_number": state.subid,
        "source_target": state.target.name, "owner": state.target.owner,
        "before_acl": [value for value in state.raw] if state.raw is not None else None,
        "actual_acl": [value for value in actual.raw] if actual.raw is not None else None,
        "before_privileges": [{"grantor": item.grantor, "grantee": item.grantee, "privilege": item.name,
            "grant_option": item.grantable} for item in sorted(state.privileges)],
        "expected_privileges": [{"grantor": item.grantor, "grantee": item.grantee, "privilege": item.name,
            "grant_option": item.grantable} for item in sorted(expected)],
        "actual_privileges": [{"grantor": item.grantor, "grantee": item.grantee, "privilege": item.name,
            "grant_option": item.grantable} for item in sorted(actual.privileges)], "source_transition_match": True}


def execute_verified_acl(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                         source: bytes, protected: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为同根连接/原锁、完整前像、原DCL及根初始保护像；执行原文并返回精确ACL后验；旧权限改变预先42501拒绝，其余异常整根回滚。"""
    assert_migration_lock(connection, witness)
    cross_checks = assert_acl_cross_preconditions(connection, witness, source)
    try:
        specification = validate_acl_source(source)
    except ValueError:
        guard._deny(connection, "0A000", "Q60_ACL_SOURCE_UNSUPPORTED")
        raise AssertionError("unreachable")
    _protected_projection(connection, before, protected)
    roles = _role_ids(connection, specification)
    targets = tuple(_resolve(connection, before, specification.kind, name) for name in specification.targets)
    states = _states(connection, before, targets)
    expected, affected = _transition(connection, before, states, targets, roles, specification)
    _preflight_protected(connection, protected, states, expected, affected)
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    after = tableguard.capture_table_catalog(connection, witness)
    observed = _states(connection, after, targets)
    if set(observed) != set(states) or any(observed[identity].privileges != value for identity, value in expected.items()):
        guard._deny(connection, "55000", "Q60_ACL_SOURCE_TRANSITION_MISMATCH")
    _catalog_transition(connection, before, after, observed, affected)
    _protected_projection(connection, after, protected)
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "source_sha256": sha256(source).hexdigest(),
        "cross_migration_preconditions": [check for check in cross_checks],
        "source_semantics_match": True, "exact_object_delta": True, "protected_unchanged": True,
        "actual_acl": [_proof(states[identity], expected[identity], observed[identity]) for identity in sorted(affected)],
        "source_transition_proof": parser._semantic(specification), "catalog": after,
        "body": {"validation_status": "ran", "result": "not_applicable", "reason": "GRANT/REVOKE has no function body"}}


def validate_acl_source(source: bytes) -> parser.DCL:
    """参数为原DCL；返回可精确转移的完整语义；wildcard/CASCADE/PUBLIC授权选项或未知语法抛ValueError，不访问数据库。"""
    specification = parser.parse_dcl(source)
    if specification.kind not in _CATALOGS or specification.behavior == "cascade":
        raise ValueError("Q60_ACL_WILDCARD_OR_CASCADE_UNSUPPORTED")
    if specification.grant_option and "public" in specification.roles:
        raise ValueError("Q60_ACL_PUBLIC_GRANT_OPTION_UNSUPPORTED")
    return specification
