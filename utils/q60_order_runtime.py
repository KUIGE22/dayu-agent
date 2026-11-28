"""Q60 同根逐步前驱断言；只守执行顺序与失败回滚，不取代目录、ACL或完整安装准入。"""

from collections.abc import Callable
from hashlib import sha256
import re
from typing import TypeAlias

from psycopg import Error as PgError
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_creation_policy_baseline as creation
from utils import check_q60_install_order as order
from utils import q60_post_create as guard
from utils.q60_provenance_registry import ProvenanceRegistry

OrderedStepAction: TypeAlias = Callable[[Connection, MigrationLockWitness, bytes], None]
_PREDECESSOR_STATE = "55000"
_PREDECESSOR_MISSING = "Q60_ORDER_PREDECESSOR_NOT_EXECUTED:"
_EDGE_MISSING = "Q60_ORDER_EDGE_MISSING:"
_BODY_DEPENDENCY_MISSING = "Q60_BODY_DEPENDENCY_MISSING:"
_UNDEFINED_STATES = frozenset(("42704", "42P01", "42883"))
_MISSING_IDENTITY = re.compile(r"^(?:relation|type|function|schema|operator|collation) (.+?) does not exist(?:$|\n)")


class Q60OrderEdgeMissing(RuntimeError):
    """规范缺边错误，保留原 SQLSTATE、原生消息及完整数据库异常链。"""

    def __init__(self, identity: str, sqlstate: str, native_message: str) -> None:
        """构造不覆写原生诊断的规范异常。

        Args:
            identity: 实际数据库诊断指出的缺失身份。
            sqlstate: 原 PostgreSQL SQLSTATE，禁止改写为统一错误码。
            native_message: 原 PostgreSQL 主消息，不删改内容。
        Returns:
            无。
        Raises:
            无；原始 DBAPIError 由调用点作为异常原因保留。
        """
        super().__init__(_EDGE_MISSING + identity)
        self.identity = identity
        self.sqlstate = sqlstate
        self.native_message = native_message


def assert_completed_predecessors(connection: Connection, step: dict[str, JsonValue], completed: set[str]) -> None:
    """在实际 SQL 前要求全部声明前驱都已完成，拒绝用实物存在替代执行证据。

    Args:
        connection: 已核锁的原根连接。
        step: 当前策略步骤，包含完整 requires。
        completed: 仅本根事务已经实际完成并验后的步骤身份集合。
    Returns:
        无；空 requires 是合法的无前驱步骤。
    Raises:
        DBAPIError: 任一前驱未完成，以真实 PG 55000 和缺失前驱身份拒绝。
        ValueError: 前驱列表形状非法或含重复身份。
    """
    required = creation._strings(step["requires"])
    if len(required) != len(set(required)):
        raise ValueError("Q60_ORDER_DUPLICATE_PREDECESSOR")
    for predecessor in required:
        if predecessor not in completed:
            guard._deny(connection, _PREDECESSOR_STATE, _PREDECESSOR_MISSING + predecessor)


def _missing_identity(error: PgError, fallback: str) -> str:
    """从原生目录身份或原消息取得缺失依赖，不把消费者冒称为缺失对象。

    Args:
        error: 原 PostgreSQL 异常。
        fallback: 无结构化身份且无法提取消息时的步骤对象身份。
    Returns:
        缺失的 schema/table/type/function 身份，函数保留参数签名。
    Raises:
        无；原生消息另行原样保存，不依赖此提取来决定是否拒绝。
    """
    diagnostic = error.diag
    message = diagnostic.message_primary or ""
    if message.startswith(_BODY_DEPENDENCY_MISSING):
        return message[len(_BODY_DEPENDENCY_MISSING):]
    for prefix in ("Q60_BODY_EXTERNAL_CALL_MISSING:", "Q60_GROUP_EXTERNAL_MISSING:"):
        if message.startswith(prefix):
            return message[len(prefix):]
    name = diagnostic.table_name or diagnostic.datatype_name
    if name:
        return f"{diagnostic.schema_name}.{name}" if diagnostic.schema_name else name
    matched = _MISSING_IDENTITY.match(message)
    if matched:
        return matched[1].removeprefix('"').removesuffix('"')
    return fallback


def execute_ordered_step(
    connection: Connection, witness: MigrationLockWitness, step: dict[str, JsonValue], source: bytes,
    completed: set[str], execute_and_verify: OrderedStepAction,
    *, provenance: ProvenanceRegistry | None = None,
) -> None:
    """执行已获上层准入的单步原文，验后成功才登记完成，任何失败立即全根回滚。

    Args:
        connection: 调用方已开启的原根连接；本函数绝不提交或创建保存点。
        witness: 同物理连接、同数据库、同顶层事务原见证；不重复 acquire。
        step: 已验证策略的步骤，必须含 id、requires、static_unresolved 和 source_reference.sha256。
        source: 由固定 selector 读取的原始 SQL，摘要须与步骤一致。
        completed: 本根已经实际执行和验后的步骤集合；失败后全部清空，禁止跨根复用。
        execute_and_verify: 不可省略的类型处理器；必须执行原文一次并完成验后。
            ACL/ALTER 还必须先独立推导状态转移并保护原目录，不能在原文执行后才做预检。
    Returns:
        无；仅在 SQL、handler 和原锁均核验成功后把当前步骤加入 completed。
    Raises:
        Q60OrderEdgeMissing: 原生 42704/42P01/42883，规范缺边但保留原码、消息和异常原因。
        DBAPIError: 未完成前驱、静态未决、来源漂移、重复完成或其它数据库拒绝。
        ValueError: 步骤结构非法；同样全根回滚。
        BaseException: handler 或调用中断原样传播；同样全根回滚。
    """
    try:
        assert_migration_lock(connection, witness)
        identity = order.text_value(step["id"])
        assert_completed_predecessors(connection, step, completed)
        if identity in completed:
            guard._deny(connection, _PREDECESSOR_STATE, "Q60_ORDER_ALREADY_COMPLETED:" + identity)
        issues = creation._strings(step["static_unresolved"])
        if "implementation_conflict" in issues:
            guard._deny(connection, "0A000", "Q60_FUNCTION_IMPLEMENTATION_CONFLICT:" + order.text_value(step["object"]))
        if issues:
            guard._deny(connection, "0A000", "Q60_ORDER_STATIC_UNRESOLVED:" + identity)
        reference = step["source_reference"]
        if not isinstance(reference, dict) or sha256(source).hexdigest() != reference.get("sha256"):
            guard._deny(connection, _PREDECESSOR_STATE, "Q60_ORDER_SOURCE_DRIFT:" + identity)
        if provenance is not None:
            provenance.begin_step(step, source)
        execute_and_verify(connection, witness, source)
        assert_migration_lock(connection, witness)
        completed.add(identity)
        if provenance is not None:
            provenance.complete_step(identity)
    except BaseException as error:
        # 前面各步都属于这个根，失败后其完成标记也必须失效，不能吞错后跨根继续。
        if provenance is not None:
            provenance.invalidate_root()
        connection.rollback()
        completed.clear()
        if isinstance(error, DBAPIError) and isinstance(error.orig, PgError):
            native = error.orig
            if native.sqlstate in _UNDEFINED_STATES:
                assert native.sqlstate is not None
                fallback = order.text_value(step.get("object") or step["id"])
                raise Q60OrderEdgeMissing(
                    _missing_identity(native, fallback), native.sqlstate, native.diag.message_primary or str(native),
                ) from error
        raise
