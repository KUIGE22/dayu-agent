"""Q60 新读取资产的独立列集合与逐字节原写块保护；不把原整函误称为不变。"""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.q60_formal import parent_read

_ROOT = Path(__file__).resolve().parents[2]
_ASSETS = _ROOT / "docs/plans/q60-formal-20261125"
_SOURCE = _ROOT / "docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql"
_TAIL_START = b"    SELECT x.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions AS x\n"
_TAIL_SHA256 = "22eaf9c09342a2d7d369556c37ff47752a1f3036b0b0150363adb2487071cb04"
_TAIL_BYTES = 12049


def _write_tail() -> bytes:
    """从固定原件独立定位经济/写入后缀。

    Args:
        无。
    Returns:
        原第86至231行的字节，不读取数据库。
    Raises:
        AssertionError: 独立固定长度或摘要失配。
    """
    source = _SOURCE.read_bytes()
    start = source.index(_TAIL_START)
    end = source.index(b"$body$;", start)
    tail = source[start:end]
    assert len(tail) == _TAIL_BYTES and sha256(tail).hexdigest() == _TAIL_SHA256
    return tail


def test_pinned_assets_change_only_read_region_and_preserve_original_write_tail() -> None:
    """参数无；资产、三个reader契约及后继读段均固定，原写块相同；漂移抛断言。"""
    assets = parent_read.load_parent_read_assets()
    parent_read.verify_parent_read_columns(assets.reader_sql)
    parent_read.verify_o15_successor_source(_SOURCE.read_bytes(), assets.successor_sql)
    parent_read.verify_write_tail(_write_tail())
    assert len(assets.routines) == 4
    assert assets.routines[1].owner == assets.routines[2].owner == "dayu_platform_app"
    assert assets.routines[-1].prosrc_sha256 == "c3a1f074a60e7b384b3fe49577c12800a026514be771b2b35a67a7f77ef32669"
    assert assets.routines[-1].execute_roles == ("dayu_platform_function_owner",)


def test_every_single_byte_mutation_of_protected_write_tail_is_rejected() -> None:
    """参数无；逐一翻转12049个原字节，每一例均拒绝；无漏拒绝才返回，否则抛断言。"""
    original = _write_tail()
    for position in range(len(original)):
        changed = original[:position] + bytes((original[position] ^ 1,)) + original[position + 1:]
        with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_O15_WRITE_TAIL_DRIFT$"):
            parent_read.verify_write_tail(changed)


@pytest.mark.parametrize("field", ("created_at", "updated_at", "version"))
def test_read_column_expansion_is_independently_rejected(field: str) -> None:
    """参数为不必要列；即使还未核整份资产hash，扩大读取集合也必须先拒绝；失配抛断言。"""
    raw = parent_read.load_parent_read_assets().reader_sql
    expanded = raw.replace(b"SELECT d.id INTO definition_id", f"SELECT d.id,d.{field} INTO definition_id".encode())
    assert expanded != raw
    with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_PARENT_READ_COLUMN_SET_MISMATCH$"):
        parent_read.verify_parent_read_columns(expanded)


@pytest.mark.parametrize("change", ("wildcard", "duplicate", "marker", "encoding"))
def test_unclosed_or_whole_row_read_source_is_rejected(change: str) -> None:
    """参数为整行/重复/边界/编码损坏；封闭源码校验拒绝；未拒绝抛断言。"""
    raw = parent_read.load_parent_read_assets().reader_sql
    if change == "wildcard":
        raw = raw.replace(b"SELECT d.id INTO definition_id", b"SELECT d.* INTO definition_id")
    elif change == "duplicate":
        raw = raw.replace(b"    RETURN NEXT;", b"    PERFORM d.id FROM dayu_platform.job_definitions d;\n    RETURN NEXT;", 1)
    elif change == "marker":
        raw += b"$definition_reader$"
    else:
        raw = raw.replace(b"BEGIN", b"BEGIN\xff", 1)
    with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_PARENT_READ_COLUMN_SET_MISMATCH$"):
        parent_read.verify_parent_read_columns(raw)


@pytest.mark.parametrize("change", ("write-byte", "read-call", "source-byte", "missing-marker"))
def test_o15_successor_disallows_unapproved_deltas(change: str) -> None:
    """参数为写块或读段偏离；原件及最小后继均不能自我背书；失配抛断言。"""
    predecessor, successor = _SOURCE.read_bytes(), parent_read.load_parent_read_assets().successor_sql
    if change == "write-byte":
        successor = successor.replace(b"INSERT INTO dayu_platform.settlement_knowledge_commits", b"INSERT  INTO dayu_platform.settlement_knowledge_commits")
    elif change == "read-call":
        successor = successor.replace(b"read_t1_definition_v1(ob.tenant_id", b"read_t1_definition_v1(NULL")
    elif change == "source-byte":
        predecessor += b"\n"
    else:
        successor += b"$body$"
    with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_(?:O15_WRITE_TAIL_DRIFT|PARENT_READ_ASSET_MISMATCH)$"):
        parent_read.verify_o15_successor_source(predecessor, successor)


@pytest.mark.parametrize("name", ("parent-read-manifest.json", "parent-read-v1.sql", "o15-obligation-read-successor-v1.sql"))
def test_on_disk_asset_tampering_cannot_refresh_its_own_trust(name: str, tmp_path: Path) -> None:
    """参数为副本资产与临时目录；单字节或清单列扩张不能刷新固定信任摘要；失配抛断言。"""
    for asset in ("parent-read-manifest.json", "parent-read-v1.sql", "o15-obligation-read-successor-v1.sql"):
        (tmp_path / asset).write_bytes((_ASSETS / asset).read_bytes())
    target = tmp_path / name
    if name.endswith("json"):
        manifest = json.loads(target.read_text())
        manifest["read_columns"]["read_t1_definition_v1"]["job_definitions"].append("created_at")
        target.write_text(json.dumps(manifest))
    else:
        target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_PARENT_READ_ASSET_MISMATCH$"):
        parent_read.load_parent_read_assets(tmp_path)


def test_missing_asset_is_fail_closed(tmp_path: Path) -> None:
    """参数为真实空目录；缺件必须拒绝而不是生成兼容SQL；失配抛断言。"""
    with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_PARENT_READ_ASSET_MISMATCH$"):
        parent_read.load_parent_read_assets(tmp_path)
