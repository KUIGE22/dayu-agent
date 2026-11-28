"""Q60 自有安装回执；只记录本包结果，不借用 F0 的迁移回执。"""

from dataclasses import dataclass
import json

from sqlalchemy import Connection

from dayu.investment.storage.q60_formal.identity import canonical, record, text

RECEIPT_RELATION = "dayu_q60_original_install.receipt"
# 该基础设施也是 N/D 的一部分，独立参考期望必须包含它，禁止运行时忽略。
RECEIPT_DDL = """CREATE SCHEMA dayu_q60_original_install;
REVOKE ALL ON SCHEMA dayu_q60_original_install FROM PUBLIC;
CREATE TABLE dayu_q60_original_install.receipt (
 singleton boolean PRIMARY KEY CHECK (singleton), payload text NOT NULL);
REVOKE ALL ON dayu_q60_original_install.receipt FROM PUBLIC;"""


@dataclass(frozen=True)
class BlockReceipt:
    """按真实发送次序记录原文块身份、UTF-8 字节数及摘要。"""

    block_id: str
    byte_count: int
    sha256: str


@dataclass(frozen=True)
class InstallReceipt:
    """绑定发布包、目录期望、完整块账与本实例目录结果的不可变回执。"""

    manifest_sha256: str
    expected_sha256: str
    blocks: tuple[BlockReceipt, ...]
    baseline_raw: str
    final_raw: str
    final_logical: str

    def payload(self) -> str:
        """参数无；返回规范回执 JSON；非法 JSON 值抛 ValueError。"""
        return canonical({"format": "DAYU_Q60_ORIGINAL_RECEIPT_V1", "result": "catalog_verified",
                          "manifest_sha256": self.manifest_sha256, "expected_sha256": self.expected_sha256,
                          "blocks": [{"id": block.block_id, "bytes": block.byte_count, "sha256": block.sha256}
                                     for block in self.blocks],
                          "baseline_raw": self.baseline_raw, "final_raw": self.final_raw,
                          "final_logical": self.final_logical,
                          "installable": False, "live_acl_verified": False})


def read_receipt(connection: Connection) -> str | None:
    """参数为原锁根连接；返回唯一规范回执或不存在；残缺结构、多行及数据库错误传播。"""
    if connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)", (RECEIPT_RELATION,)).scalar_one() is None:
        return None
    rows = connection.exec_driver_sql("SELECT singleton,payload FROM " + RECEIPT_RELATION).all()
    if len(rows) != 1 or rows[0][0] is not True:
        raise ValueError("Q60_RECEIPT_INCOMPLETE")
    payload = text(rows[0][1])
    if canonical(record(json.loads(payload))) != payload:
        raise ValueError("Q60_RECEIPT_NONCANONICAL")
    return payload


def write_receipt(connection: Connection, receipt: InstallReceipt) -> None:
    """参数为原锁根连接和已验收回执；插入一次并返回无；重复回执或数据库错误原样传播。"""
    connection.exec_driver_sql("INSERT INTO " + RECEIPT_RELATION + " (singleton,payload) VALUES (true,%s)",
                               (receipt.payload(),))
