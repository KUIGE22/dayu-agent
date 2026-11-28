"""固定 bounded guard 的严格相邻哈希升级；真实执行原 verify DO，不替代正文图或正式安装前驱。"""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import audit_q60_implementation_conflicts as audit
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils import q60_unparsed_control as control
from utils.q60_pg16_ast import array, record

_ROOT = Path(__file__).resolve().parents[1]
_CONFLICT = "Q60_FUNCTION_IMPLEMENTATION_CONFLICT"
_SIGNATURE = "dayu_platform._guard_bounded_brief_rows_v1()"
_OWNER = "dayu_platform_function_owner"
_ABI_SHA = "0d8e37c2d787d9f1434321f6b29f406b0be7f5c759100cdfa85485cbf719e0de"
_CREATE_PINS = (
    ("a083:s0012", "eee132e3b2641da3abad9e9f9fc7a6dd7f52957518c2e96cbb71a1146cc49afc", "ab95d7105eb005e4c201776b9546372ef27655f4b6672c35d992c297277ecef8"),
    ("a086:s0033", "e2dc30f37a9ea806300d4fdd8e30b1a3657c7625df96ab39c970d8e61573875a", "3572734cce01e62b89061e04b9d3ae138d5622e02f945bc6b6cbea3a8d14f88a"),
    ("a097:s0031", "93ad04bf084eedcd8105a6be58813fe0295842a1833236bbef7c3a6a0cce0459", "28834de07fbba4fbbb051c180c689ffda208d04d9c7464f43ed9c17555f87838"),
    ("a113:s0031", "e3ea838d917a8794744e3849acfa73269ca59df916989c44aa89bebabe9b46fc", "f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e"),
)
_VERIFY_PINS = (
    ("a086:s0032", "1b4724fe161d53d90493c66387b9578036bd6c7fe7a5a6954153895dad067385"),
    ("a097:s0030", "c7c457521b20bd7d0ebcc799745c3f6e67ef2bebaa1835ae6d794134aff47b47"),
    ("a113:s0030", "ab80a922ab297ce58c1330b008870b622485265fc23ae39e2a2deac29e45b3d9"),
)


@dataclass(frozen=True)
class GuardUpgradeSource:
    """从纯 v2 契约及独立七份 SHA 共同核验的原件；不包含运行期成功标记。"""

    identity: str
    source: bytes
    body: str
    predecessor_sha256: str | None
    verify_identity: str | None
    verify_source: bytes | None


def _text(value: JsonValue) -> str:
    """参数为 JSON 值；返回严格文本；非文本抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError(_CONFLICT)
    return value


def _selected(reference: JsonValue, sql: JsonValue, digest: str) -> bytes:
    """参数为契约来源、原 SQL 和独立 SHA；返回复核完整源/selector 后的原字节；任何漂移抛异常。"""
    source, _ = audit._selected(_ROOT, {"source_reference": reference})
    if source != _text(sql).encode() or sha256(source).hexdigest() != digest:
        raise ValueError(_CONFLICT)
    return source


def guard_upgrade_sourceinfo() -> tuple[GuardUpgradeSource, ...]:
    """参数无；返回重新读盘核验的四份原件与严格相邻前驱；v2 契约、源钉、原 DO 或 ABI 漂移抛异常。"""
    chain = record(record(audit.build_report(_ROOT)["barrier_contract"])["guard_upgrade_chain"])
    sequence = [_CREATE_PINS[0][0]]
    for create, verify in zip(_CREATE_PINS[1:], _VERIFY_PINS, strict=True):
        sequence.extend((verify[0], create[0]))
    terminal: dict[str, JsonValue] = {"step_id": _CREATE_PINS[-1][0], "prosrc_sha256": _CREATE_PINS[-1][2], "native_abi_sha256": _ABI_SHA}
    if (chain["required_action_sequence"] != sequence or chain["terminal"] != terminal or
            chain["allowed_abi_delta"] != [] or chain["stable_conflict"] != _CONFLICT or
            chain["root_rollback_required"] is not True or chain["must_execute_original_do_and_create"] is not True):
        raise ValueError(_CONFLICT)
    steps = array(chain["steps"])
    if len(steps) != len(_CREATE_PINS):
        raise ValueError(_CONFLICT)
    result: list[GuardUpgradeSource] = []
    for index, (value, pins) in enumerate(zip(steps, _CREATE_PINS, strict=True)):
        step = record(value)
        identity, source_sha, body_sha = pins
        source = _selected(step["create_source_reference"], step["create_sql"], source_sha)
        inspection = audit.inspect_function(source)
        previous = _CREATE_PINS[index - 1][2] if index else None
        if (step["create_step_id"] != identity or step["create_sha256"] != source_sha or
                step["prosrc_sha256"] != body_sha or inspection["prosrc_sha256"] != body_sha or
                step["native_abi_sha256"] != _ABI_SHA or inspection["native_abi_sha256"] != _ABI_SHA or
                inspection["replace_keyword"] is not bool(index) or step["allowed_abi_delta"] != [] or
                step["authorized_predecessor_prosrc_sha256"] != ([previous] if previous else []) or
                step["requires_original_do"] is not bool(index) or step["predecessor_must_be_absent"] is not (not index)):
            raise ValueError(_CONFLICT)
        verify_source: bytes | None = None
        verify_identity: str | None = None
        if index:
            verify = record(step["verify_do"])
            verify_identity, verify_sha = _VERIFY_PINS[index - 1]
            verify_source = _selected(verify["source_reference"], verify["sql"], verify_sha)
            if verify["step_id"] != verify_identity or verify["sha256"] != verify_sha or verify["must_execute_original_sql"] is not True:
                raise ValueError(_CONFLICT)
        elif step["verify_do"] is not None:
            raise ValueError(_CONFLICT)
        result.append(GuardUpgradeSource(identity, source, _text(inspection["prosrc"]), previous, verify_identity, verify_source))
    return tuple(result)


def _protected_unchanged(conn: Connection, before: dict[str, JsonValue], protected: dict[str, JsonValue]) -> None:
    """参数为同根连接、当前前像和根初始像；返回无；任意原保护记录/治理状态变化抛真实冲突并要求根回滚。"""
    if set(before) != set(protected):
        guard._deny(conn, "55000", _CONFLICT)
    for key, original in protected.items():
        if key in ("members", "default_acl", "head", "m3_head", "history"):
            if before[key] != original:
                guard._deny(conn, "55000", _CONFLICT)
        elif not isinstance(original, list):
            if before[key] != original:
                guard._deny(conn, "55000", _CONFLICT)
        else:
            current = {json.dumps(row, sort_keys=True) for row in guard._entries(before, key)}
            if any(json.dumps(row, sort_keys=True) not in current for row in guard._entries(protected, key)):
                guard._deny(conn, "55000", _CONFLICT)


def _predecessor(conn: Connection, before: dict[str, JsonValue], previous_sha: str) -> dict[str, JsonValue]:
    """参数为原连接、完整前像和严格紧邻正文 SHA；返回已核身份/完整 ABI 的函数；缺失或漂移抛稳定冲突，未知字段0A。"""
    identity: JsonValue = conn.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", (_SIGNATURE,)).scalar_one()
    rows = [row for row in guard._entries(before, "routines") if row["oid"] == identity]
    if len(rows) != 1:
        guard._deny(conn, "55000", _CONFLICT)
    row = rows[0]
    owners = [role for role in guard._entries(before, "roles") if role["rolname"] == _OWNER]
    namespaces = [entry for entry in guard._entries(before, "namespaces") if entry["nspname"] == "dayu_platform"]
    languages = [entry for entry in guard._entries(before, "languages") if entry["lanname"] == "plpgsql"]
    if len(owners) != 1 or len(namespaces) != 1 or len(languages) != 1:
        guard._deny(conn, "55000", _CONFLICT)
    result_type: JsonValue = conn.exec_driver_sql("SELECT 'pg_catalog.trigger'::regtype::oid::text").scalar_one()
    expected: dict[str, JsonValue] = {"proname": "_guard_bounded_brief_rows_v1", "pronamespace": namespaces[0]["oid"],
        "proowner": owners[0]["oid"], "prolang": languages[0]["oid"], "procost": 100.0, "prorows": 0.0,
        "provariadic": "0", "prosupport": "-", "prokind": "f", "prosecdef": False, "proleakproof": False,
        "proisstrict": False, "proretset": False, "provolatile": "v", "proparallel": "u", "pronargs": 0,
        "pronargdefaults": 0, "prorettype": result_type, "proargtypes": [], "proallargtypes": None,
        "proargmodes": None, "proargnames": None, "proargdefaults": None, "protrftypes": None,
        "probin": None, "prosqlbody": None, "proconfig": ["search_path=pg_catalog, pg_temp", "row_security=on", "TimeZone=UTC"]}
    if set(row) != set(expected) | {"oid", "prosrc", "proacl"}:
        guard._deny(conn, "0A000", "Q60_GUARD_UPGRADE_UNKNOWN_EXPECTED_FIELDS")
    if (any(row[key] != value for key, value in expected.items()) or
            sha256(_text(row["prosrc"]).encode()).hexdigest() != previous_sha):
        guard._deny(conn, "55000", _CONFLICT)
    # 不把 NULL ACL 当成私有；按真实有效 ACL 展开拒绝 PUBLIC/其它角色的权限。
    if conn.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_proc p CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a WHERE p.oid=%s::oid AND a.grantee<>p.proowner)", (identity,)).scalar_one() is not False:
        guard._deny(conn, "55000", _CONFLICT)
    return row


def execute_verified_guard_upgrade(conn: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                                   source: bytes, protected: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为原根连接/锁、完整前像、原升级字节及根保护像；返回仅 prosrc 改变的完整后像；冲突55000、未知字段0A、缺实际原DO闭包原样拒绝且全根回滚。

    初版 CREATE 由原创建 handler 负责。此入口仅执行三个已授权替换；不提交、不补前驱、不宣称正文图或正式安装完成。
    """
    assert_migration_lock(conn, witness)
    try:
        sources = guard_upgrade_sourceinfo()
        matches = [item for item in sources[1:] if item.source == source]
        if len(matches) != 1:
            raise ValueError(_CONFLICT)
        item = matches[0]
    except (ValueError, KeyError, OSError, UnicodeError):
        guard._deny(conn, "55000", _CONFLICT)
        raise AssertionError("unreachable")
    _protected_unchanged(conn, before, protected)
    if tables.capture_table_catalog(conn, witness) != before:
        guard._deny(conn, "55000", _CONFLICT)
    if conn.exec_driver_sql("SELECT current_user=session_user AND current_setting('role')='none' AND current_setting('session_replication_role')='origin' AND pg_catalog.pg_my_temp_schema()=0 AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=current_user AND rolsuper)").scalar_one() is not True:
        guard._deny(conn, "55000", _CONFLICT)
    assert item.predecessor_sha256 is not None and item.verify_source is not None
    previous = _predecessor(conn, before, item.predecessor_sha256)
    if any(row["oid"] == previous["oid"] for row in guard._entries(protected, "routines")):
        guard._deny(conn, "55000", _CONFLICT)
    # 原只读断言器先证明真实 callee 闭包，再执行原 DO 并读回实际谓词；失败绝不走 CREATE。
    verify = control.execute_verified_unparsed_control(conn, witness, before, item.verify_source)
    if verify["catalog"] != before or tables.capture_table_catalog(conn, witness) != before:
        guard._deny(conn, "55000", _CONFLICT)
    _predecessor(conn, before, item.predecessor_sha256)
    expected = {**before, "routines": [{**row, "prosrc": item.body} if row["oid"] == previous["oid"] else row
                                      for row in guard._entries(before, "routines")]}
    conn.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    after = tables.capture_table_catalog(conn, witness)
    if after != expected:
        guard._deny(conn, "55000", _CONFLICT)
    if item.identity == _CREATE_PINS[-1][0] and sha256(item.body.encode()).hexdigest() != _CREATE_PINS[-1][2]:
        guard._deny(conn, "55000", _CONFLICT)
    assert_migration_lock(conn, witness)
    return {"validation_status": "ran", "result": "pass", "catalog": after, "source_id": item.identity,
        "source_sha256": sha256(source).hexdigest(), "prosrc_sha256": sha256(item.body.encode()).hexdigest(),
        "classid": "pg_catalog.pg_proc", "oid": previous["oid"], "owner": previous["proowner"],
        "catalog_row": {**previous, "prosrc": item.body}, "verify_do": verify, "source_execution_count": 1,
        "source_semantics_match": True, "exact_object_delta": True, "only_prosrc_changed": True,
        "formal_installation_verified": False, "body_dependencies_validation_status": "not_run"}
