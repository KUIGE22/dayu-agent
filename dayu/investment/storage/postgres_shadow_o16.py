"""提交原 R21 市场审批和 O16 cohort，独立确认已保留的物理回执。"""

from argparse import ArgumentParser, Namespace
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from json import dumps
from os import environ
from re import fullmatch
from sys import stderr
from typing import Literal
from uuid import UUID

from psycopg import Error as PsycopgError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue

_REVIEW_DSN = "DAYU_SHADOW_R21_REVIEW_DSN"
_RUNTIME_DSN = "DAYU_SHADOW_O16_RUNTIME_DSN"
_DRIVER = "postgresql+psycopg"
_MARK = text("""
    SELECT * FROM dayu_shadow_o16.approve_r21_mark_v1(
        :tenant_id,:unit_id,:unit_version,CAST(:unit_sha256 AS char(64)),
        CAST(:content_sha256 AS char(64)),CAST(:market_bytes_sha256 AS char(64)),
        CAST(:source_roster_sha256 AS char(64)))
""")
_REFERENCE = text("""
    SELECT * FROM dayu_shadow_o16.approve_r21_prior_close_v1(
        :tenant_id,:unit_id,:unit_version,CAST(:unit_sha256 AS char(64)),:decision_slot_id,
        CAST(:content_sha256 AS char(64)),CAST(:market_bytes_sha256 AS char(64)),
        CAST(:source_roster_sha256 AS char(64)))
""")
_COHORT_READ = text("""
    SELECT * FROM dayu_shadow_o16.read_cohort_v1(
        :tenant_id,:experiment_id,:experiment_version,CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,:decision_batch_version,CAST(:decision_batch_sha256 AS char(64)))
""")
_COHORT_WRITE = text("""
    SELECT * FROM dayu_shadow_o16.materialize_cohort_v1(
        :tenant_id,:experiment_id,:experiment_version,CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,:decision_batch_version,CAST(:decision_batch_sha256 AS char(64)))
""")
_COHORT_COLLISION = "SHADOW_O16_SCOPED_PUBLICATION_COLLISION"
_COHORT_UNIQUE_KEYS = frozenset((
    ("dayu_platform", "quant_artifacts", "pk_quant_artifacts"),
    ("dayu_platform", "baseline_allocation_batches", "pk_baseline_allocation_batches"),
    ("dayu_platform", "baseline_allocation_batches", "uq_one_baseline_per_batch_arm_portfolio"),
    ("dayu_platform", "baseline_allocation_lines", "pk_baseline_allocation_lines"),
))
_ARMS = ("Q0", "A1", "A2")
_BASELINE_INPUT = "investment.baseline-input-snapshot"
_OWN_CAPTURE = "investment.own-economic-capture"
_ARTIFACT_RECEIPT = "investment.artifact-producer-receipt"
_DATABASES_RESERVED = ("postgres", "template0", "template1")
_MAX_I64 = 2**63 - 1
_MAX_C13_COUNT = 2**31 - 1
_BAD_RECEIPT = "O16 原生回执形状不符"


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """绑定实际 Q12 及独立审核者认可的三个原始摘要。"""

    tenant_id: UUID
    unit_id: UUID
    unit_version: int
    unit_sha256: str
    content_sha256: str
    market_bytes_sha256: str
    source_roster_sha256: str
    decision_slot_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ApprovalReceipt:
    """原审批行的 WORM 父键、三个实际摘要和数据库时刻。"""

    tenant_id: UUID
    parent_id: UUID
    parent_version: int
    parent_sha256: str
    content_sha256: str
    market_bytes_sha256: str
    source_roster_sha256: str
    approved_at: datetime


@dataclass(frozen=True, slots=True)
class CohortRequest:
    """唯一绑定原租户、实验和 C13 决策批次的七个键。"""

    tenant_id: UUID
    experiment_id: UUID
    experiment_version: int
    experiment_config_sha256: str
    decision_batch_id: UUID
    decision_batch_version: int
    decision_batch_sha256: str


@dataclass(frozen=True, slots=True)
class CohortArtifactReceipt:
    """一份原 Q02 工件全身份、发行回执和原始内联字节摘要。"""

    tenant_id: str
    artifact_id: str
    artifact_version: int
    artifact_content_sha256: str
    schema_name: str
    schema_version: int
    state: str
    producer_receipt_schema_name: str
    producer_receipt_schema_version: int
    producer_receipt_sha256: str
    inline_bytes_sha256: str


@dataclass(frozen=True, slots=True)
class CohortLineReceipt:
    """在原 Q22 父键下按 C13 顺序保存的 Q23 键和动作。"""

    line_ordinal: int
    line_sha256: str
    unit_id: str
    unit_version: int
    unit_sha256: str
    candidate_id: str
    security_id: str
    side: str


@dataclass(frozen=True, slots=True)
class CohortArmReceipt:
    """一臂原组合、Q22、Q23 和两份 Q02 的持久身份。"""

    arm_id: str
    arm_code: str
    portfolio_id: str
    portfolio_version: int
    portfolio_sha256: str
    baseline_allocation_batch_id: str
    baseline_version: int
    baseline_sha256: str
    lines: tuple[CohortLineReceipt, ...]
    baseline_input: CohortArtifactReceipt
    own_capture: CohortArtifactReceipt


@dataclass(frozen=True, slots=True)
class CohortReceipt:
    """由原生只读验证的 Q0、A1、A2 原有序持久结果。"""

    arms: tuple[CohortArmReceipt, ...]


@dataclass(frozen=True, slots=True)
class CohortReadback:
    """完整作用域的确定读结果，只有 FOUND 携带回执。"""

    disposition: Literal["ABSENT", "FOUND", "CONFLICT"]
    receipt: CohortReceipt | None = None


class CohortConflictError(ValueError):
    """原作用域存在部分数据或持久完整性冲突。"""


class CohortUnconfirmedError(ValueError):
    """新物理快照未确认本次原发布。"""


def _sha256(value: JsonValue) -> bool:
    """判断原值是否为小写十六进制 SHA-256 摘要。

    Args:
        value: 原请求或物理回执中的候选值。
    Returns:
        仅合法的 64 位十六进制字符串返回 True。
    Raises:
        无。
    """
    return isinstance(value, str) and fullmatch("[0-9a-f]{64}", value) is not None


def _approve(engine: Engine, request: ApprovalRequest, *, mark: bool) -> ApprovalReceipt:
    """通过受限 SQL 执行原审批，返回已确认提交的持久回执。"""
    if engine.url.drivername != _DRIVER or not engine.url.database:
        raise ValueError("R21 审批连接无明确 PostgreSQL 目标")
    if (
        type(request) is not ApprovalRequest
        or type(request.tenant_id) is not UUID
        or type(request.unit_id) is not UUID
        or type(request.unit_version) is not int
        or not 1 <= request.unit_version <= 2**63 - 1
        or (request.decision_slot_id is not None and (mark or type(request.decision_slot_id) is not UUID))
        or not all(map(_sha256, (
            request.unit_sha256, request.content_sha256, request.market_bytes_sha256, request.source_roster_sha256,
        )))
    ):
        raise ValueError("R21 审批请求属性不符")

    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ WRITE")
        row = conn.execute(_MARK if mark else _REFERENCE, asdict(request)).one()
        tenant, parent, version, parent_sha, content, market, roster, stamp = row
        if (
            type(tenant) is not UUID or tenant != request.tenant_id or type(parent) is not UUID
            or type(version) is not int or version <= 0 or not _sha256(parent_sha)
            or (content, market, roster) != (request.content_sha256, request.market_bytes_sha256, request.source_roster_sha256)
            or not isinstance(stamp, datetime) or stamp.utcoffset() is None
        ):
            raise ValueError("R21 审批物理回执不符")
        receipt = ApprovalReceipt(tenant, parent, version, parent_sha, content, market, roster, stamp)
    return receipt


def approve_r21_mark(engine: Engine, request: ApprovalRequest) -> ApprovalReceipt:
    """由已绑定审核者写一次原 Q06 估值审批。源或身份不符时数据库拒绝。"""
    return _approve(engine, request, mark=True)


def approve_r21_prior_close(engine: Engine, request: ApprovalRequest) -> ApprovalReceipt:
    """由已绑定审核者写一次原 Q03 参考价审批，保留真实缺价分支。"""
    return _approve(engine, request, mark=False)


def _id_string(value: JsonValue) -> str:
    """验证 PostgreSQL JSON UUID 字符串，返回原文本，失配时拒绝。"""
    if type(value) is not str or len(value) != 36:
        raise ValueError(_BAD_RECEIPT)
    parsed = UUID(value)
    if parsed.int == 0 or str(parsed) != value:
        raise ValueError(_BAD_RECEIPT)
    return value


def _digest(value: JsonValue) -> str:
    """验证物理摘要 value 并返回完整原文本，形状错误时拒绝。"""
    if type(value) is not str or not _sha256(value):
        raise ValueError(_BAD_RECEIPT)
    return value


def _positive_integer(value: JsonValue) -> int:
    """返回 JSON 中正原生 i64，布尔值、非整数值及溢出均拒绝。"""
    if type(value) is not int or not 1 <= value <= _MAX_I64:
        raise ValueError(_BAD_RECEIPT)
    return value


def _fields(value: JsonValue, fields: frozenset[str]) -> dict[str, JsonValue]:
    """固定 JSON 对象 value 到精确字段集，缺项或附加项均拒绝。"""
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError(_BAD_RECEIPT)
    return value


def _artifact_receipt(value: JsonValue, tenant: UUID, schema: str) -> CohortArtifactReceipt:
    """从 value 核同租户及预期 schema 的 Q02 完整身份，形状错误时拒绝。"""
    doc = _fields(value, frozenset(CohortArtifactReceipt.__dataclass_fields__))
    tenant_id = _id_string(doc["tenant_id"])
    if (
        tenant_id != str(tenant) or doc["schema_name"] != schema or doc["state"] != "SEALED"
        or doc["producer_receipt_schema_name"] != _ARTIFACT_RECEIPT
        or any(_positive_integer(doc[name]) != 1 for name in (
            "artifact_version", "schema_version", "producer_receipt_schema_version",
        ))
    ):
        raise ValueError(_BAD_RECEIPT)
    return CohortArtifactReceipt(
        tenant_id, _id_string(doc["artifact_id"]), 1, _digest(doc["artifact_content_sha256"]), schema, 1, "SEALED",
        _ARTIFACT_RECEIPT, 1, _digest(doc["producer_receipt_sha256"]), _digest(doc["inline_bytes_sha256"]),
    )


def _line_receipt(value: JsonValue, ordinal: int) -> CohortLineReceipt:
    """验证一条 JSON 原线的 ordinal 和身份，失配时拒绝。"""
    doc = _fields(value, frozenset(CohortLineReceipt.__dataclass_fields__))
    side = doc["side"]
    if type(doc["line_ordinal"]) is not int or doc["line_ordinal"] != ordinal or type(side) is not str or side not in (
        "BUY", "SELL", "HOLD",
    ):
        raise ValueError(_BAD_RECEIPT)
    return CohortLineReceipt(
        ordinal, _digest(doc["line_sha256"]), _id_string(doc["unit_id"]), _positive_integer(doc["unit_version"]),
        _digest(doc["unit_sha256"]), _id_string(doc["candidate_id"]), _id_string(doc["security_id"]), side,
    )


def _arm_receipt(value: JsonValue, tenant: UUID, code: str) -> CohortArmReceipt:
    """验证一个臂的输入 value 和原顺序，返回不可变回执，失配时拒绝。"""
    doc = _fields(value, frozenset(CohortArmReceipt.__dataclass_fields__))
    lines = doc["lines"]
    if (
        doc["arm_code"] != code or _positive_integer(doc["baseline_version"]) != 1
        or not isinstance(lines, list) or not 1 <= len(lines) <= _MAX_C13_COUNT
    ):
        raise ValueError(_BAD_RECEIPT)
    return CohortArmReceipt(
        _id_string(doc["arm_id"]), code, _id_string(doc["portfolio_id"]), _positive_integer(doc["portfolio_version"]),
        _digest(doc["portfolio_sha256"]), _id_string(doc["baseline_allocation_batch_id"]), 1, _digest(doc["baseline_sha256"]),
        tuple(_line_receipt(line, ordinal) for ordinal, line in enumerate(lines)),
        _artifact_receipt(doc["baseline_input"], tenant, _BASELINE_INPUT),
        _artifact_receipt(doc["own_capture"], tenant, _OWN_CAPTURE),
    )


def _cohort_receipt(value: JsonValue, tenant: UUID) -> CohortReceipt:
    """从 value 读取三臂和相同 C13 人口，空、失序或重复身份均拒绝。"""
    arms = _fields(value, frozenset(("arms",)))["arms"]
    if not isinstance(arms, list) or len(arms) != len(_ARMS):
        raise ValueError(_BAD_RECEIPT)
    parsed = tuple(_arm_receipt(arm, tenant, code) for arm, code in zip(arms, _ARMS, strict=True))
    if (
        len({arm.arm_id for arm in parsed}) != len(_ARMS) or len({arm.portfolio_id for arm in parsed}) != len(_ARMS)
        or len({arm.baseline_allocation_batch_id for arm in parsed}) != len(_ARMS)
        or len({part.artifact_id for arm in parsed for part in (arm.baseline_input, arm.own_capture)}) != 2 * len(_ARMS)
        or len({len(arm.lines) for arm in parsed}) != 1
    ):
        raise ValueError(_BAD_RECEIPT)
    for cohort_lines in zip(*(arm.lines for arm in parsed), strict=True):
        first = cohort_lines[0]
        if any((line.unit_id, line.unit_version, line.unit_sha256, line.candidate_id, line.security_id) !=
               (first.unit_id, first.unit_version, first.unit_sha256, first.candidate_id, first.security_id)
               for line in cohort_lines[1:]):
            raise ValueError(_BAD_RECEIPT)
    return CohortReceipt(parsed)


def _check_cohort_request(engine: Engine, request: CohortRequest, database: str) -> None:
    """验证实际使用独立连接的 engine、指定专用库和 exact scope，错误时拒绝。"""
    if (
        engine.url.drivername != _DRIVER or not isinstance(engine.pool, NullPool)
        or not database or database in _DATABASES_RESERVED or engine.url.database != database
        or type(request) is not CohortRequest
        or not all(type(key) is UUID and key.int != 0 for key in (
            request.tenant_id, request.experiment_id, request.decision_batch_id,
        ))
        or not all(type(n) is int and 1 <= n <= _MAX_I64 for n in (
            request.experiment_version, request.decision_batch_version,
        ))
        or not all(_sha256(value) for value in (request.experiment_config_sha256, request.decision_batch_sha256))
    ):
        raise ValueError("O16 请求或专用 PostgreSQL 连接不符")


def _cohort_operation(conn: Connection, request: CohortRequest, *, database: str, write: bool) -> CohortReadback:
    """核对 conn 的实际数据库、设置 RR 模式并执行 request。数据库或回执不符时拒绝。"""
    conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, " + ("READ WRITE" if write else "READ ONLY"))
    if conn.exec_driver_sql("SELECT pg_catalog.current_database()").scalar_one() != database:
        raise ValueError("O16 物理连接与指定专用数据库不符")
    row = conn.execute(_COHORT_WRITE if write else _COHORT_READ, asdict(request)).mappings().one()
    if len(row) != 2 or set(row.keys()) != {"disposition", "receipt"}:
        raise ValueError(_BAD_RECEIPT)
    disposition: JsonValue = row["disposition"]
    payload: JsonValue = row["receipt"]
    if type(disposition) is not str:
        raise ValueError(_BAD_RECEIPT)
    if disposition == "FOUND" and type(payload) is dict:
        return CohortReadback("FOUND", _cohort_receipt(payload, request.tenant_id))
    if payload is None and disposition in ("ABSENT", "CONFLICT"):
        return CohortReadback(disposition)
    raise ValueError(_BAD_RECEIPT)


def read_cohort(engine: Engine, request: CohortRequest, *, database: str) -> CohortReadback:
    """使用 engine 的新物理只读连接验证 request，返回原状态及回执，异常保持失败。"""
    _check_cohort_request(engine, request, database)
    with engine.connect() as conn:
        return _cohort_operation(conn, request, database=database, write=False)


def _possible_publication_race(exc: DBAPIError) -> bool:
    """只识别原材料化抛出的本次作用域竞争；其它异常均返回 False。"""
    cause = exc.orig
    if not isinstance(cause, PsycopgError) or cause.sqlstate not in ("40001", "23505"):
        return False
    diag = cause.diag
    if diag.message_primary != _COHORT_COLLISION:
        return False
    return cause.sqlstate == "40001" or (
        diag.schema_name, diag.table_name, diag.constraint_name,
    ) in _COHORT_UNIQUE_KEYS


def _mark_known_result(result: CohortReadback) -> CohortReceipt:
    """从已知持久态 result 取完整回执，冲突和未确认使用独立错误。"""
    if result.disposition == "CONFLICT":
        raise CohortConflictError("O16 持久回执冲突")
    if result.receipt is None:
        raise CohortUnconfirmedError("O16 持久回执未确认")
    return result.receipt


def _write_once(engine: Engine, request: CohortRequest, *, database: str) -> CohortReceipt | None:
    """运行一次原写入。完成 COMMIT 返回预期回执，可恢复冲突或丢确认返回 None。"""
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            expected = _mark_known_result(_cohort_operation(conn, request, database=database, write=True))
        except DBAPIError as exc:
            if not _possible_publication_race(exc):
                raise
            transaction.rollback()
            return None
        try:
            transaction.commit()
        except DBAPIError as exc:
            cause = exc.orig
            state = cause.sqlstate if isinstance(cause, PsycopgError) else None
            if not exc.connection_invalidated and not (isinstance(state, str) and state.startswith("08")):
                raise
            conn.invalidate()
            return None
        return expected


def materialize_cohort(engine: Engine, request: CohortRequest, *, database: str) -> CohortReadback:
    """最多尝试两次同键原发布且只按新物理冷读确认。已知错误或完整性冲突直接失败。"""
    initial = read_cohort(engine, request, database=database)
    if initial.disposition != "ABSENT":
        _mark_known_result(initial)
        return initial

    for retry in (False, True):
        expected = _write_once(engine, request, database=database)
        retained = read_cohort(engine, request, database=database)
        if retained.disposition == "ABSENT" and expected is None and not retry:
            continue
        committed = _mark_known_result(retained)
        if expected is not None and expected != committed:
            raise CohortConflictError("O16 当前读回与已提交回执冲突")
        return retained
    raise CohortUnconfirmedError("O16 持久回执未确认")


def _runtime_cli(args: Namespace) -> int:
    """运行指定槽的 O16 命令，输出固定 JSON 或安全错误并返回退出状态。"""
    try:
        if not (dsn := environ.get(_RUNTIME_DSN)):
            raise ValueError("缺少 O16 运行连接")
        engine = create_engine(make_url(dsn), hide_parameters=True, poolclass=NullPool, connect_args={"connect_timeout": 10})
        request = CohortRequest(
            args.tenant_id, args.experiment_id, args.experiment_version, args.experiment_config_sha256,
            args.decision_batch_id, args.decision_batch_version, args.decision_batch_sha256,
        )
        try:
            run = materialize_cohort if args.operation == "materialize" else read_cohort
            result = run(engine, request, database=args.database)
        finally:
            engine.dispose()
    except CohortConflictError:
        print("O16 持久回执冲突", file=stderr)
        return 2
    except (OSError, ValueError, SQLAlchemyError):
        print("O16 操作未确认", file=stderr)
        return 2
    print(dumps(asdict(result), separators=(",", ":")))
    return 0


def main() -> int:
    """通过专用审批 DSN 运行一个操作，仅输出安全的持久回执。"""
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("approve-mark", "approve-reference"):
        command = commands.add_parser(operation)
        command.add_argument("--tenant-id", type=UUID, required=True)
        command.add_argument("--unit-id", type=UUID, required=True)
        command.add_argument("--unit-version", type=int, required=True)
        command.add_argument("--unit-sha256", required=True)
        command.add_argument("--content-sha256", required=True)
        command.add_argument("--market-bytes-sha256", required=True)
        command.add_argument("--source-roster-sha256", required=True)
        if operation == "approve-reference":
            command.add_argument("--decision-slot-id", type=UUID)
        else:
            command.set_defaults(decision_slot_id=None)
    for operation in ("read", "materialize"):
        command = commands.add_parser(operation)
        command.add_argument("--database", required=True)
        command.add_argument("--tenant-id", type=UUID, required=True)
        command.add_argument("--experiment-id", type=UUID, required=True)
        command.add_argument("--experiment-version", type=int, required=True)
        command.add_argument("--experiment-config-sha256", required=True)
        command.add_argument("--decision-batch-id", type=UUID, required=True)
        command.add_argument("--decision-batch-version", type=int, required=True)
        command.add_argument("--decision-batch-sha256", required=True)
    args = parser.parse_args()
    if args.operation in ("read", "materialize"):
        return _runtime_cli(args)
    try:
        if not (dsn := environ.get(_REVIEW_DSN)):
            raise ValueError(f"缺少 {_REVIEW_DSN}")
        url = make_url(dsn)
        if url.drivername != _DRIVER:
            raise ValueError("审批 DSN 需要 PostgreSQL psycopg 驱动")
        request = ApprovalRequest(
            args.tenant_id, args.unit_id, args.unit_version, args.unit_sha256, args.content_sha256,
            args.market_bytes_sha256, args.source_roster_sha256, args.decision_slot_id,
        )
        engine = create_engine(url, hide_parameters=True, poolclass=NullPool, connect_args={"connect_timeout": 10})
        try:
            approve = approve_r21_mark if args.operation == "approve-mark" else approve_r21_prior_close
            receipt = approve(engine, request)
        finally:
            engine.dispose()
    except (OSError, ValueError, SQLAlchemyError):
        print("R21 审批未确认", file=stderr)
        return 2
    output = asdict(receipt)
    output["tenant_id"] = str(receipt.tenant_id)
    output["parent_id"] = str(receipt.parent_id)
    output["approved_at"] = receipt.approved_at.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    print(dumps(output, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
