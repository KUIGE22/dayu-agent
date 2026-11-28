"""在真实 I 安装前根中核验已有创建对象并投影执行图；只读，不用存在性替代定义证明。"""

from hashlib import sha256
from pathlib import Path

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_install_order as order
from utils import q60_table_post_create as tables
from utils.q60_f0_provided_catalog import verify_f0_provided_index
from utils.q60_f0_provided_objects import build_f0_provided_inventory
from utils.q60_f0_provided_order import transform_f0_provided_order
from utils.q60_pg16_ast import record
from utils.q60_provider_order_v2 import canonical_bytes, prepare_provider_inputs
from utils.run_q60_creation_slice import _catalog_bytes

_REPORT_FORMAT = "DAYU_Q60_F0_PROVIDED_VERIFICATION_V1"
_VERIFIED = "f0_provided_verified"
_CONFLICT = "f0_definition_conflict"
_PENDING = "blocked_pending_f0_verification"
_CANONICAL_PATH = "pg_catalog, pg_temp"
_SOURCE_PATHS = (
    "utils/q60_f0_provided_preparation.py",
    "utils/q60_f0_provided_objects.py",
    "utils/q60_f0_provided_catalog.py",
    "utils/q60_f0_provided_order.py",
)


def _conflict(candidate: dict[str, JsonValue], reason: str) -> dict[str, JsonValue]:
    """参数为完整候选及缺失证据原因；返回明确阻断记录；缺少身份字段抛 KeyError，不猜测等价性。"""
    return {**candidate, "status": _CONFLICT, "definition_verified": False,
        "catalog_verified": False, "source_provenance_verified": False,
        "diagnostic": "Q60_F0_DEFINITION_CONFLICT:" + order.text_value(candidate["id"]),
        "reason": reason, "runtime_removed": False}


def _verify_candidates(connection: Connection, witness: MigrationLockWitness,
                       protected: dict[str, JsonValue], inventory: dict[str, JsonValue]) -> list[JsonValue]:
    """参数为原准入根、独立前像与全源候选；返回逐对象核验结果；PG 错误传播，未知类别只登记冲突。"""
    verified: list[JsonValue] = []
    for candidate in order.rows(inventory, "rows"):
        if candidate["status"] == _CONFLICT:
            verified.append(_conflict(candidate, "source_or_identity_provenance_unproven"))
            continue
        if candidate["status"] != _PENDING:
            raise ValueError("Q60_F0_PROVIDED_CANDIDATE_STATUS_INVALID")
        if candidate["kind"] != "index":
            verified.append(_conflict(candidate, "definition_verifier_not_supported_for_kind"))
            continue
        statement = record(candidate["p1_statement"])
        source = order.text_value(statement["sql"]).encode("utf-8")
        if sha256(source).hexdigest() != statement["sha256"]:
            raise ValueError("Q60_F0_PROVIDED_CANDIDATE_SOURCE_DRIFT:" + order.text_value(candidate["id"]))
        receipt = verify_f0_provided_index(connection, witness, protected, source, candidate)
        if any(receipt.get(key) != candidate[key] for key in ("id", "object", "kind", "name")):
            raise ValueError("Q60_F0_PROVIDED_RECEIPT_IDENTITY_DRIFT")
        if receipt["status"] not in (_VERIFIED, _CONFLICT):
            raise ValueError("Q60_F0_PROVIDED_RECEIPT_STATUS_INVALID")
        if receipt["status"] == _VERIFIED and any(receipt.get(key) is not True for key in (
                "definition_verified", "catalog_verified", "source_provenance_verified")):
            raise ValueError("Q60_F0_PROVIDED_VERIFIED_FACTS_REQUIRED")
        verified.append(receipt)
    return verified


def prepare_f0_provided_inputs(root: Path, connection: Connection,
                              witness: MigrationLockWitness) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为仓库根及同一真实 I 原迁移锁上下文；返回核验后活动图与策略，不执行任何安装 SQL。

    原强准入、全部来源与逐对象目录事实先核；只有相同根内前后目录精确不变才允许投影。
    不等价或尚无独立核验器的候选保持冲突阻断。来源/目录漂移抛 ValueError，原 PG 错误传播；
    不创建、修改或收养基线对象，不把证明过程计为安装执行，也不签发 authority 回执。
    """
    assert_migration_lock(connection, witness)
    require_human_session_schema(connection, witness)
    previous_path: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    if not isinstance(previous_path, str):
        raise ValueError("Q60_F0_PROVIDED_SEARCH_PATH_REQUIRED")
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (_CANONICAL_PATH,))
    protected = tables.capture_table_catalog(connection, witness)
    graph, policy = prepare_provider_inputs(root, connection, witness)
    inventory = build_f0_provided_inventory(root, graph, policy)
    rows = _verify_candidates(connection, witness, protected, inventory)
    after = tables.capture_table_catalog(connection, witness)
    if after != protected:
        raise ValueError("Q60_F0_PROVIDED_PREPARATION_CATALOG_CHANGED")
    require_human_session_schema(connection, witness)
    assert_migration_lock(connection, witness)
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (previous_path,))
    if connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one() != previous_path:
        raise ValueError("Q60_F0_PROVIDED_SEARCH_PATH_NOT_RESTORED")
    statuses = [record(row)["status"] for row in rows]
    report: dict[str, JsonValue] = {"format": _REPORT_FORMAT, "strict_I_verified": True,
        "source_inventory": inventory, "rows": rows,
        "counts": {"candidates": len(rows), "verified": statuses.count(_VERIFIED),
                   "conflicts": statuses.count(_CONFLICT)},
        "read_only": True, "catalog_unchanged": True, "search_path_restored": True,
        "baseline_catalog_sha256": sha256(_catalog_bytes(protected)).hexdigest(),
        "installable": False, "live_acl_verified": False}
    projected, selected = transform_f0_provided_order(graph, policy, report)
    pins: list[JsonValue] = []
    for path in _SOURCE_PATHS:
        raw = (root / path).read_bytes()
        pins.append({"path": path, "bytes": len(raw), "sha256": sha256(raw).hexdigest()})
    previous_pins = projected["generator_pins"]
    if not isinstance(previous_pins, list):
        raise ValueError("Q60_F0_PROVIDED_GENERATOR_PINS_REQUIRED")
    projected["generator_pins"] = [*previous_pins, *pins]
    projected["verified_artifact_sha256"] = sha256(canonical_bytes({key: value for key, value in projected.items()
        if key != "verified_artifact_sha256"})).hexdigest()
    return projected, selected
