"""原文块来源、宿主事务边界及取消预算的离线拒绝测试。"""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event
from time import monotonic

import pytest

from dayu.investment.storage.q60_formal.bundle import (
    AssetPin, Blocker, BoundaryEvidence, BundleManifest, ByteRange, Disposition,
    MemberMapping, OriginalBlock, UnitMapping,
)
from dayu.investment.storage.q60_formal.executor import _check_cancel, _validate_sources


def make_bundle(root: Path, sqls: tuple[str, ...]) -> BundleManifest:
    """参数为测试目录和固定 SQL；返回完全有来源的小型包；写文件错误传播。"""
    assets: list[AssetPin] = []
    blocks: list[OriginalBlock] = []
    units: list[UnitMapping] = []
    for number, sql in enumerate(sqls):
        name = f"block-{number}"
        raw = sql.encode("utf-8")
        digest = sha256(raw).hexdigest()
        path = name + ".sql"
        (root / path).write_bytes(raw)
        selector = ByteRange(path, 0, len(raw), digest)
        assets.append(AssetPin(path, len(raw), digest))
        blocks.append(OriginalBlock(name, (name,), (selector,), sql, digest, (), (), ()))
        units.append(UnitMapping(name, (MemberMapping(name, name, Disposition.EXECUTE, selector, (0,), "测试来源"),)))
    return BundleManifest("executor-test-v1", (), tuple(assets), tuple(blocks), tuple(units), (), (),
                          BoundaryEvidence((), (), (), {}, ()), ())


def bundle_sha(bundle: BundleManifest) -> str:
    """参数为测试包；返回固定发布摘要；非法映射抛 ValueError。"""
    return sha256(bundle.to_bytes()).hexdigest()


def test_utf8_original_bytes_and_source_drift(tmp_path: Path) -> None:
    """参数为临时目录；验证中文 UTF-8 字节账和源漂移拒绝；不符抛断言。"""
    bundle = make_bundle(tmp_path, ("CREATE SCHEMA 测试;",))
    receipts = _validate_sources(bundle, tmp_path, bundle_sha(bundle))
    assert receipts[0].byte_count == len(bundle.blocks[0].sql.encode())
    with pytest.raises(ValueError, match="MANIFEST_DRIFT"):
        _validate_sources(bundle, tmp_path, "0" * 64)
    (tmp_path / bundle.assets[0].path).write_text("tampered")
    with pytest.raises(ValueError, match="SOURCE_DRIFT"):
        _validate_sources(bundle, tmp_path, bundle_sha(bundle))


@pytest.mark.parametrize("sql", ("COMMIT;", "ROLLBACK;", "SAVEPOINT x;", "BEGIN;", "VACUUM;",
                                  "CREATE DATABASE x;", "ALTER SYSTEM SET work_mem='8MB';",
                                  "CREATE INDEX CONCURRENTLY x ON y(z);", "DROP INDEX CONCURRENTLY x;"))
def test_transaction_escape_rejected(tmp_path: Path, sql: str) -> None:
    """参数为临时目录和非原子 SQL；验证任何数据库访问前拒绝；不符抛断言。"""
    bundle = make_bundle(tmp_path, (sql,))
    with pytest.raises(ValueError, match="TRANSACTION|NONTRANSACTIONAL"):
        _validate_sources(bundle, tmp_path, bundle_sha(bundle))


def test_blocker_selector_and_empty_bundle_rejected(tmp_path: Path) -> None:
    """参数为临时目录；验证未决、空包、伪 selector 和原文不符；不符抛断言。"""
    bundle = make_bundle(tmp_path, ("SELECT 1;",))
    blocked = replace(bundle, blockers=(Blocker("x", "pending", "未签发"),))
    with pytest.raises(ValueError, match="UNRESOLVED"):
        _validate_sources(blocked, tmp_path, bundle_sha(blocked))
    empty = make_bundle(tmp_path, ())
    with pytest.raises(ValueError, match="UNRESOLVED"):
        _validate_sources(empty, tmp_path, bundle_sha(empty))
    block = bundle.blocks[0]
    wrong = replace(bundle, blocks=(replace(block, selectors=(replace(block.selectors[0], sha256="0" * 64),)),))
    with pytest.raises(ValueError, match="SELECTOR_DRIFT"):
        _validate_sources(wrong, tmp_path, bundle_sha(wrong))
    wrong = replace(bundle, blocks=(replace(block, selectors=(block.selectors[0], block.selectors[0])),))
    with pytest.raises(ValueError, match="ORIGINAL_BYTES"):
        _validate_sources(wrong, tmp_path, bundle_sha(wrong))


def test_cancellation_and_budget() -> None:
    """参数无；验证取消和预算均为宿主失败；不符合预期抛断言。"""
    cancel = Event()
    _check_cancel(cancel, monotonic() + 10)
    cancel.set()
    with pytest.raises(InterruptedError, match="CANCELLED"):
        _check_cancel(cancel, monotonic() + 10)
    with pytest.raises(TimeoutError, match="BUDGET"):
        _check_cancel(Event(), monotonic() - 1)
