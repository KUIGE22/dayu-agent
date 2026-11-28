"""I1 纯单测：外部字典拒绝、源边界与 v5 严格来源 pin；不连接数据库。"""

from dataclasses import FrozenInstanceError
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from utils import audit_q60_pending_obligations as audit
from utils import q60_body_trusted as trusted
from utils.q60_body_contract import SourceSpan, TrustedObject, TrustedPredecessors
from utils.q60_pg16_ast import record

_ROOT = Path(__file__).resolve().parents[3]
_READ = Path.read_bytes


def test_external_dictionary_cannot_supply_trusted_capability() -> None:
    """参数无；模拟 JSON/字典边界输入必须拒绝；误接受抛断言。"""
    # cast 仅用于把恶意边界输入送入运行时检查，不作为生产认证手段。
    forged = cast(TrustedPredecessors, {"installed": True, "receipt_sha256": "fake"})
    with pytest.raises(ValueError, match="真实来源能力"):
        trusted._capability(forged)


def test_exported_object_image_is_immutable() -> None:
    """参数无；外发的对象影像不可原地污染；没有拒绝修改时抛断言。"""
    value = TrustedObject((1255, 1, 0), "b.f()", 10, "null", "[]", "{}", "sha", "s", 1)
    with pytest.raises(FrozenInstanceError):
        value.__setattr__("owner", 20)


@pytest.mark.parametrize("body", ("SELECT b.f(1)", "SELECT b.f($1)", "SELECT b.f(1,2)"))
def test_source_nodes_retain_real_utf8_ranges(body: str) -> None:
    """参数为限定调用；节点逐个对应真实 UTF8 区间；位置丢失/错位抛断言。"""
    source = ("-- 中文\n" + body).encode()
    span = SourceSpan(len("-- 中文\n".encode()), len(source))
    nodes = trusted.source_nodes(source, span, relation=False)
    assert nodes[0] == ("SelectStmt", span)
    assert any(kind == "FuncCall" and position.extract(source).startswith(b"b.f(") for kind, position in nodes)


def _mutate_read(path: Path, *, relative: str) -> bytes:
    """参数为读路径和目标；返回单字节变异或原文；文件错误原样传播。"""
    raw = _READ(path)
    return raw + b"\n" if path == _ROOT / relative else raw


@pytest.mark.parametrize("relative", (
    "utils/q60_provenance_registry.py", "utils/q60_body_trusted.py", "utils/q60_body_contract.py",
    "utils/run_q60_dependency_closed.py", "utils/run_q60_ordered_prefix.py", "utils/q60_order_runtime.py",
))
def test_v5_rejects_each_new_provenance_source_drift(relative: str) -> None:
    """参数为 v5 来源；单字节漂移须在重算前拒绝；误忽略或自签抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_mutate_read, relative=relative)):
        with pytest.raises(ValueError, match="Q60_OBLIGATION_INPUT_DRIFT"):
            audit._read_inputs(_ROOT)


def test_v5_keeps_all_old_obligations_and_fixed_history() -> None:
    """参数无；v5 必须保留四版字节及所有未运行义务；缺项/放宽运行权威抛断言。"""
    before = audit.validate_historical_snapshot(_ROOT, version=4)
    raw = (_ROOT / audit._V5_REPORT).read_bytes()
    after = audit.validate_report(raw, _ROOT)
    assert sha256(raw).hexdigest() == audit.v5_pins.REPORT_SHA256
    assert after["format"] == "DAYU_Q60_RUNTIME_OBLIGATIONS_V5"
    for key in ("counts", "check_contracts", "pending_steps", "extension_blockers", "replacement_blockers",
                "acl_blockers", "generated_blockers", "selected_asset_pins", "runtime_validation_status",
                "runtime_handler_execution_verified", "installable", "body_requires_graph_complete"):
        assert before[key] == after[key]
    assert record(after["counts"])["runtime_verified_steps"] == 0
    assert set(audit._V4_INPUT_PINS) <= set(audit._V5_INPUT_PINS)
    for version in (1, 2, 3, 4):
        audit.validate_historical_snapshot(_ROOT, version=version)
