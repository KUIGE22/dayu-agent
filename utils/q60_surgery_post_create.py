"""Q60 精确源钉住的有限 DO 手术执行器；首个已证明类为七表 source_locks，其余类显式 fail closed。"""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import audit_q60_unparsed_surgery as audit
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[1]
_SUPPORTED = "a102:s0008"
_FUNCTION_CREATOR = "a017:s0016"
_TRIGGER_CLASS = "2620"
_RELATION_CLASS = "1259"
_ROUTINE_CLASS = "1255"
_ROW_TRIGGER_FLAG = 1
_PROTECTED = "Q60_SURGERY_PROTECTED_OBJECT_CHANGE"
_TABLE_CREATORS = {
    "dayu_platform.quant_experiments": "a015:p0012",
    "dayu_platform.quant_experiment_arms": "a015:p0013",
    "dayu_platform.quant_experiment_units": "a015:p0014",
    "dayu_platform.quant_decision_batches": "a015:p0015",
    "dayu_platform.shadow_portfolios": "a015:p0017",
    "dayu_platform.baseline_allocation_batches": "a015:p0024",
    "dayu_platform.baseline_allocation_lines": "a015:p0025",
}
_BLOCKERS = {
    "assertion_only_syntax": "Q60_SURGERY_ASSERTION_PREDICATE_HANDLER_REQUIRED",
    "derive_functions_from_prosrc": "Q60_SURGERY_DERIVATION_PREDECESSOR_CLOSURE_REQUIRED",
    "derive_function_from_definition": "Q60_SURGERY_CLONE_EXPECTED_ROW_REQUIRED",
    "replace_existing_prosrc": "Q60_SURGERY_PROSRC_EXPECTED_RECIPE_REQUIRED",
    "create_always_triggers": "Q60_SURGERY_BATCH_PREDECESSOR_PROFILE_REQUIRED",
    "replace_trigger_attachments": "Q60_SURGERY_REATTACH_EXPECTED_DELTA_REQUIRED",
}


@dataclass(frozen=True)
class TriggerExpectation:
    """执行前从原件、真实前像及实际依赖独立构造的完整新触发器属性；不预测分配的 OID。"""

    relation: str
    fields: dict[str, JsonValue]
    column_number: int


def _inventory_source(source: bytes) -> dict[str, JsonValue]:
    """参数为原 DO 字节；返回重新核验全部源钉后的唯一模型；非固定原件或源漂移抛 ValueError。"""
    document = audit.build_inventory(_ROOT)
    digest = sha256(source).hexdigest()
    rows = [row for row in order.rows(document, "entries")
            if row["statement_sha256"] == digest and row["source_text"] == source.decode()]
    if len(rows) != 1:
        raise ValueError("Q60_SURGERY_SOURCE_NOT_ALLOWLISTED")
    return rows[0]


def _unit(identity: str) -> bytes:
    """参数为固定原前驱步骤键；返回原字节；基线、完整源或selector漂移抛 ValueError/OSError。"""
    raw = (_ROOT / audit._BASE).read_bytes()
    if sha256(raw).hexdigest() != audit._BASE_SHA:
        raise ValueError("Q60_SURGERY_BASE_DRIFT")
    base = pgast.record(json.loads(raw, object_pairs_hook=order._unique))
    step = next(row for row in order.rows(base, "steps") if row["id"] == identity)
    path = order.text_value(step["source"])
    asset = next(row for row in order.rows(base, "assets") if row["path"] == path)
    source = read_source(_ROOT, _ROOT.parent, path)
    if len(source) != asset["bytes"] or sha256(source).hexdigest() != asset["sha256"]:
        raise ValueError("Q60_SURGERY_PREDECESSOR_SOURCE_DRIFT")
    left, right = pgast.array(step["selector"])
    if type(left) is not int or type(right) is not int or not 0 <= left < right <= len(source):
        raise ValueError("Q60_SURGERY_PREDECESSOR_SELECTOR_INVALID")
    result = source[left:right]
    if sha256(result).hexdigest() != step["sha256"]:
        raise ValueError("Q60_SURGERY_PREDECESSOR_SELECTOR_DRIFT")
    return result


def _protected_targets(conn: Connection, before: dict[str, JsonValue], protected: dict[str, JsonValue], model: dict[str, JsonValue]) -> None:
    """参数为原连接、前像、根保护像及模型；返回无；已证明将改保护表/函数时在原 DO 前抛42501。"""
    namespaces = {row["oid"]: order.text_value(row["nspname"]) for row in guard._entries(before, "namespaces")}
    relations = {namespaces[row["relnamespace"]] + "." + order.text_value(row["relname"]): row["oid"]
                 for row in guard._entries(before, "relations")}
    protected_tables = {guard._oid(row) for row in guard._entries(protected, "relations")}
    for operation in order.rows(model, "dynamic_operations"):
        ddl = operation["ddl"]
        if isinstance(ddl, dict) and ddl.get("statement_tag") == "CreateTrigStmt":
            relation = order.text_value(ddl["relation"])
            if relations.get(relation) in protected_tables:
                guard._deny(conn, "42501", _PROTECTED)
    if model["classification"] == "replace_existing_prosrc":
        names = {order.text_value(value).split("(", 1)[0] for value in pgast.array(model["existing_definition_targets"])}
        protected_routines = {guard._oid(row) for row in guard._entries(protected, "routines")}
        for row in guard._entries(before, "routines"):
            name = namespaces[row["pronamespace"]] + "." + order.text_value(row["proname"])
            if name in names and row["oid"] in protected_routines:
                guard._deny(conn, "42501", _PROTECTED)


def _function_predecessor(conn: Connection, before: dict[str, JsonValue], name: str) -> dict[str, JsonValue]:
    """参数为连接、原前像及触发器函数限定名；返回按原件逐属性核验的依赖行；缺证据抛稳定0A000。"""
    if not any(row["nspname"] == name.split(".", 1)[0] for row in guard._entries(before, "namespaces")):
        guard._deny(conn, "0A000", "Q60_SURGERY_TRIGGER_FUNCTION_PREDECESSOR_REQUIRED")
    identity: JsonValue = conn.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", (name + "()",)).scalar_one()
    rows = [row for row in guard._entries(before, "routines") if row["oid"] == identity]
    if len(rows) != 1:
        guard._deny(conn, "0A000", "Q60_SURGERY_TRIGGER_FUNCTION_PREDECESSOR_REQUIRED")
    row = rows[0]
    source = guard.compile_function_source(_unit(_FUNCTION_CREATOR))
    owner: JsonValue = conn.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_roles WHERE rolname='dayu_platform_function_owner'").scalar_one()
    language: JsonValue = conn.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_language WHERE lanname=%s", (source.language,)).scalar_one()
    trigger_type: JsonValue = conn.exec_driver_sql("SELECT 'pg_catalog.trigger'::regtype::oid::text").scalar_one()
    expected: dict[str, JsonValue] = {"prosrc": source.body, "proowner": owner, "proname": "_immutable_request_v1",
        "pronargs": 0, "proargtypes": [], "prorettype": trigger_type, "prolang": language,
        "prosecdef": source.security_definer, "provolatile": source.volatility, "proparallel": source.parallel,
        "proisstrict": source.strict, "proretset": False, "prokind": "f", "procost": source.cost,
        "prorows": 0.0, "proargnames": None, "proallargtypes": None, "proargmodes": None,
        "proargdefaults": None, "pronargdefaults": 0, "provariadic": "0", "proconfig": guard._configs(conn, source)}
    if any(row.get(key) != value for key, value in expected.items()):
        guard._deny(conn, "0A000", "Q60_SURGERY_TRIGGER_FUNCTION_PREDECESSOR_REQUIRED")
    return row


def _table_predecessor(conn: Connection, before: dict[str, JsonValue], name: str) -> dict[str, JsonValue]:
    """参数为连接、前像及原表名；返回逐原件列核验的非分区普通表；缺原前驱或漂移抛稳定0A000。"""
    identity: JsonValue = conn.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (name,)).scalar_one()
    rows = [row for row in guard._entries(before, "relations") if row["oid"] == identity]
    if len(rows) != 1 or rows[0]["relkind"] != "r" or rows[0]["relispartition"] is not False:
        guard._deny(conn, "0A000", "Q60_SURGERY_TABLE_PREDECESSOR_REQUIRED")
    row = rows[0]
    if conn.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_inherits WHERE inhrelid=%s OR inhparent=%s)", (identity, identity)).scalar_one() is not False:
        guard._deny(conn, "0A000", "Q60_SURGERY_TABLE_PREDECESSOR_REQUIRED")
    specification = tables.compile_table_source(_unit(_TABLE_CREATORS[name]))
    columns = [column for column in guard._entries(before, "columns")
               if column["attrelid"] == identity and type(column["attnum"]) is int and column["attnum"] > 0]
    if len(columns) != len(specification.columns):
        guard._deny(conn, "0A000", "Q60_SURGERY_TABLE_SOURCE_PROFILE_REQUIRED")
    for number, (actual, source) in enumerate(zip(columns, specification.columns, strict=True), 1):
        canonical_type = order._BUILTIN_TYPES.get(source.type_name, source.type_name)
        type_oid: JsonValue = conn.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid::text", ("pg_catalog." + canonical_type,)).scalar_one()
        expected: dict[str, JsonValue] = {"attnum": number, "attname": source.name, "atttypid": type_oid,
            "atttypmod": source.type_modifier, "attnotnull": source.not_null, "attisdropped": False,
            "atthasdef": False, "attidentity": "", "attgenerated": ""}
        if any(actual.get(key) != value for key, value in expected.items()):
            guard._deny(conn, "0A000", "Q60_SURGERY_TABLE_SOURCE_PROFILE_REQUIRED")
    return row


def _expected_triggers(conn: Connection, before: dict[str, JsonValue], model: dict[str, JsonValue]) -> tuple[TriggerExpectation, ...]:
    """参数为原连接、前像及固定有限展开；返回执行前完整新触发器期望；任何未知范围/前驱/既有对象抛拒绝。"""
    operations = order.rows(model, "dynamic_operations")
    create = [pgast.record(operation["ddl"]) for operation in operations if isinstance(operation["ddl"], dict)
              and operation["ddl"]["statement_tag"] == "CreateTrigStmt"]
    if len(create) != len(_TABLE_CREATORS) or model["dynamic_statement_counts"] != {"CreateTrigStmt": 7, "AlterTableStmt": 7}:
        guard._deny(conn, "0A000", "Q60_SURGERY_SOURCE_LOCKS_PLAN_REQUIRED")
    function = _function_predecessor(conn, before, "dayu_shadow_execution._immutable_request_v1")
    result: list[TriggerExpectation] = []
    for ddl in create:
        name = order.text_value(ddl["relation"])
        if name not in _TABLE_CREATORS:
            guard._deny(conn, "0A000", "Q60_SURGERY_SOURCE_LOCKS_PLAN_REQUIRED")
        parent = _table_predecessor(conn, before, name)
        column = next(column for column in guard._entries(before, "columns")
                      if column["attrelid"] == parent["oid"] and column["attname"] == "created_at")
        column_number = column["attnum"]
        assert type(column_number) is int
        events, timing, row_level = ddl["events"], ddl["timing"], ddl["row"]
        if type(events) is not int or type(timing) is not int or type(row_level) is not bool:
            guard._deny(conn, "0A000", "Q60_SURGERY_SOURCE_LOCKS_PLAN_REQUIRED")
        assert type(events) is int and type(timing) is int and type(row_level) is bool
        if any(row["tgrelid"] == parent["oid"] and row["tgname"] == ddl["name"] for row in guard._entries(before, "triggers")):
            guard._deny(conn, "55000", "Q60_SURGERY_TARGET_ALREADY_EXISTS")
        # 所有语义字段均在执行前确定；唯有新 OID 在创建后按关系/名称唯一绑定。
        fields: dict[str, JsonValue] = {"tgrelid": parent["oid"], "tgparentid": "0", "tgname": ddl["name"],
            "tgfoid": function["oid"], "tgtype": events | timing | (_ROW_TRIGGER_FLAG if row_level else 0), "tgenabled": "A", "tgisinternal": False,
            "tgconstrrelid": "0", "tgconstrindid": "0", "tgconstraint": "0", "tgdeferrable": False,
            "tginitdeferred": False, "tgnargs": 0, "tgattr": [column_number], "tgargs": "\\x",
            "tgqual": None, "tgoldtable": None, "tgnewtable": None}
        result.append(TriggerExpectation(name, fields, column_number))
    return tuple(result)


def _dependency_order(row: dict[str, JsonValue]) -> tuple[int, int, int, int, int, int, str]:
    """参数为PG依赖行；返回与完整快照SQL一致的排序键；非法数字字段抛ValueError。"""
    return (int(str(row["classid"])), int(str(row["objid"])), int(str(row["objsubid"])),
            int(str(row["refclassid"])), int(str(row["refobjid"])), int(str(row["refobjsubid"])), str(row["deptype"]))


def _protected_unchanged(conn: Connection, before: dict[str, JsonValue], protected: dict[str, JsonValue]) -> None:
    """参数为当前前像与根初始完整保护像；返回无；任意旧记录改变/丢失或角色治理扩张抛42501。"""
    if set(before) != set(protected):
        guard._deny(conn, "55000", "Q60_SURGERY_PROTECTED_KEYS_MISMATCH")
    for key, original in protected.items():
        if key in ("members", "default_acl", "head", "m3_head", "history"):
            if before[key] != original:
                guard._deny(conn, "42501", _PROTECTED)
        elif not isinstance(original, list):
            if before[key] != original:
                guard._deny(conn, "42501", _PROTECTED)
        else:
            prior = guard._entries(protected, key)
            current = {json.dumps(row, sort_keys=True, separators=(",", ":")) for row in guard._entries(before, key)}
            if any(json.dumps(row, sort_keys=True, separators=(",", ":")) not in current for row in prior):
                guard._deny(conn, "42501", _PROTECTED)


def _verify_after(conn: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                  expected: tuple[TriggerExpectation, ...]) -> list[JsonValue]:
    """参数为完整前后像及执行前期望；返回实际新对象；逐字段/依赖/其它目录任何多少或漂移均抛55000。"""
    added = tables._new_rows(conn, before, after, "triggers", ("oid",))
    if len(added) != len(expected):
        guard._deny(conn, "55000", "Q60_SURGERY_TRIGGER_OBJECT_SET_MISMATCH")
    dependencies = list(guard._entries(before, "all_dependencies"))
    for specification in expected:
        matches = [row for row in added if row["tgrelid"] == specification.fields["tgrelid"] and row["tgname"] == specification.fields["tgname"]]
        if len(matches) != 1:
            guard._deny(conn, "55000", "Q60_SURGERY_TRIGGER_IDENTITY_MISMATCH")
        row = matches[0]
        if row != {**specification.fields, "oid": row["oid"]}:
            guard._deny(conn, "55000", "Q60_SURGERY_TRIGGER_SOURCE_MISMATCH")
        identity = guard._oid(row)
        for classid, objectid, subid, dependency in (
            (_RELATION_CLASS, specification.fields["tgrelid"], 0, "a"),
            (_RELATION_CLASS, specification.fields["tgrelid"], specification.column_number, "n"),
            (_ROUTINE_CLASS, specification.fields["tgfoid"], 0, "n"),
        ):
            dependencies.append({"classid": _TRIGGER_CLASS, "objid": identity, "objsubid": 0,
                "refclassid": classid, "refobjid": objectid, "refobjsubid": subid, "deptype": dependency})
    if sorted(dependencies, key=_dependency_order) != guard._entries(after, "all_dependencies"):
        guard._deny(conn, "55000", "Q60_SURGERY_TRIGGER_DEPENDENCY_MISMATCH")
    if set(before) != set(after):
        guard._deny(conn, "55000", "Q60_SURGERY_CATALOG_KEYS_MISMATCH")
    relation_ids = {guard._oid(specification.fields, "tgrelid") for specification in expected}
    for key, old in before.items():
        if key in ("triggers", "all_dependencies"):
            continue
        if key == "relations":
            old = [{**row, "relhastriggers": True} if row["oid"] in relation_ids else row
                   for row in guard._entries(before, key)]
        # 完整 routines 和全部 TOAST 字段原样比较，不截掉 prosrc/owner/ACL/ABI 或物理字段。
        if old != after[key]:
            guard._deny(conn, "55000", "Q60_SURGERY_UNEXPECTED_CATALOG_MUTATION:" + key)
    return [row for row in added]


def execute_verified_surgery(conn: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                             source: bytes, protected: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为同根连接/原锁、完整前像、固定原DO及初始保护像；原字节只执行一次并返回完整后像；未证明类0A、保护面42501、后验漂移55000且必须全根回滚。"""
    assert_migration_lock(conn, witness)
    try:
        model = _inventory_source(source)
    except (ValueError, UnicodeError):
        guard._deny(conn, "0A000", "Q60_SURGERY_SOURCE_NOT_ALLOWLISTED")
        raise AssertionError("unreachable")
    _protected_unchanged(conn, before, protected)
    _protected_targets(conn, before, protected, model)
    if model["id"] != _SUPPORTED:
        guard._deny(conn, "0A000", _BLOCKERS[order.text_value(model["classification"])])
    current = tables.capture_table_catalog(conn, witness)
    if current != before:
        guard._deny(conn, "55000", "Q60_SURGERY_BEFORE_CATALOG_DRIFT")
    if conn.exec_driver_sql("SELECT current_user=session_user AND current_setting('role')='none' AND current_setting('session_replication_role')='origin' AND pg_catalog.pg_my_temp_schema()=0 AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=current_user AND rolsuper)").scalar_one() is not True:
        guard._deny(conn, "42501", "Q60_SURGERY_BOOTSTRAP_REQUIRED")
    expected = _expected_triggers(conn, before, model)
    conn.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    after = tables.capture_table_catalog(conn, witness)
    objects = _verify_after(conn, before, after, expected)
    assert_migration_lock(conn, witness)
    return {"validation_status": "ran", "result": "pass", "catalog": after,
        "source_sha256": sha256(source).hexdigest(), "source_id": _SUPPORTED, "source_execution_count": 1,
        "source_semantics_match": True, "exact_object_delta": True, "protected_unchanged": True,
        "created_triggers": objects, "expected_triggers": [item.fields for item in expected],
        "body": {"validation_status": "ran", "result": "pass", "reason": "entire original source_locks DO and exact finite catalog transition verified"}}
