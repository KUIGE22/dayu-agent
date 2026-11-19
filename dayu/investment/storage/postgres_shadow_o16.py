"""提交经独立登录审核的原 R21 市场父项。"""

from argparse import ArgumentParser
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from json import dumps
from os import environ
from re import fullmatch
from sys import stderr
from uuid import UUID

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

_REVIEW_DSN = "DAYU_SHADOW_R21_REVIEW_DSN"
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


def _sha256(value: object) -> bool:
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
    args = parser.parse_args()
    try:
        if not (dsn := environ.get(_REVIEW_DSN)):
            raise ValueError(f"缺少 {_REVIEW_DSN}")
        url = make_url(dsn)
        if url.drivername != _DRIVER:
            raise ValueError("审批 DSN 需要 PostgreSQL psycopg 驱动")
        request = ApprovalRequest(
            args.tenant_id, args.unit_id, args.unit_version, args.unit_sha256, args.content_sha256,
            args.market_bytes_sha256, args.source_roster_sha256, getattr(args, "decision_slot_id", None),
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
