"""已采纳 Q30 DISPATCHED 结构字节向量的离线回归。"""

from dataclasses import replace
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from types import MappingProxyType

import pytest

from dayu.investment.domain.jobs import JsonScalar, JsonValue
from dayu.investment.storage._q30_dispatch_codec import (
    Q30DispatchProjection,
    decode_q30_dispatch_v1,
    encode_q30_dispatch_v1,
)

# 原 C9 结构向量为占位合成值。黄金文件保留原域前缀及原字节。
_GOLDEN_PATH = Path(__file__).resolve().parents[1] / "fixtures/investment_agent/q30_dispatch_v1.bin"
_GOLDEN = _GOLDEN_PATH.read_bytes()
_DOMAIN, _SEPARATOR, _GOLDEN_JSON = _GOLDEN.partition(b"\0")
_GOLDEN_SHA256 = "5748ce5df9f9be905216bf9c817aa4e2c7015b5204e4388fe58f13d40e96df81"
_GOLDEN_SIZE = 8399
_BUDGET = 16_384


def _document() -> dict[str, JsonValue]:
    """返回原合成前像的 JSON 文档，形状不符时抛断言。"""
    document: JsonValue = loads(_GOLDEN_JSON)
    assert isinstance(document, dict)
    return document


def _scalars(values: JsonValue) -> dict[str, JsonScalar]:
    """将原向量字段列表各自按名投影，节点类型不符时抛断言。"""
    assert isinstance(values, list)
    row: dict[str, JsonScalar] = {}
    for field in values:
        assert isinstance(field, dict)
        name = field["name"]
        value = field["value"]
        assert isinstance(name, str) and (value is None or isinstance(value, (str, int, bool)))
        row[name] = value
    return row


def _golden_projection() -> Q30DispatchProjection:
    """独立从未改动的向量提取六行输入，结构不符时抛断言。"""
    fields = _document()["fields"]
    assert isinstance(fields, list)
    source_field = fields[-1]
    assert isinstance(source_field, dict)
    source = source_field["value"]
    assert isinstance(source, dict) and isinstance(records := source["records"], list)
    rows = [_scalars(record["fields"]) for record in records if isinstance(record, dict)]
    issued, job, attempt, lease, correlation = rows
    return Q30DispatchProjection(_scalars(fields[:-1]), issued, job, attempt, lease, correlation)


def _read(raw: bytes) -> Q30DispatchProjection:
    """以变更后的真实摘要触发严格语法读回，非法输入时抛 ValueError。"""
    return decode_q30_dispatch_v1(raw, sha256(raw).hexdigest(), max_bytes=_BUDGET)


def test_frozen_dispatch_vector() -> None:
    """用原向量独立验证两端，字节、摘要或只读返回值漂移时抛断言。"""
    assert len(_GOLDEN) == _GOLDEN_SIZE
    assert sha256(_GOLDEN).hexdigest() == _GOLDEN_SHA256
    expected = _golden_projection()
    assert encode_q30_dispatch_v1(expected, max_bytes=_GOLDEN_SIZE) == _GOLDEN
    actual = decode_q30_dispatch_v1(_GOLDEN, _GOLDEN_SHA256, max_bytes=_GOLDEN_SIZE)
    assert actual == expected
    assert isinstance(actual.correlation, MappingProxyType)


def test_native_text_and_timestamp_wire_values() -> None:
    """验证非 ASCII、原分解字符、固定填充和 PG epoch 字符串逐字节保留。"""
    baseline = _golden_projection()
    original_text = "中e\u0301"
    projection = replace(
        baseline, event={**baseline.event, "reserved_host_run_id": original_text, "occurred_at": "-1"},
        historical_lease={**baseline.historical_lease, "expires_at": "infinity", "created_at": "-infinity"},
        job={**baseline.job, "request_fingerprint": "原".ljust(64)},
    )
    raw = encode_q30_dispatch_v1(projection, max_bytes=_BUDGET)
    assert original_text.encode() in raw and "原".ljust(64).encode() in raw
    assert b"\\u4e2d" not in raw
    assert _read(raw) == projection


@pytest.mark.parametrize(("old", "new"), [
    (b'"schema_version":1', b'"schema_version":1,"schema_version":1'),
    (b'"name":"tenant_id"', b'"name":"tenant_id","name":"tenant_id"'),
    (b'"schema_version":1', b'"schema_version":true'),
    (b'"schema_version":1', b'"schema_version":1.0'),
    (b'"schema_version":1', b'"schema_version":1,"writer_xid":"1"'),
    (b'"schema_version":1', b'"schema_version": 1'),
    (b'"DISPATCH_CONSUMED_V1"', b'"AFFIRMATIVE_NO_SEND_V1"'),
    (b'"record":"Q030_FULL"', b'"record":"Q030_ISSUED_FULL"'),
    (b'"event_kind","sql_type":"varchar(32)","value":"DISPATCHED"',
     b'"event_kind","sql_type":"varchar(32)","value":"NO_SEND"'),
    (b'"event_ordinal","sql_type":"bigint","value":2',
     b'"event_ordinal","sql_type":"bigint","value":1'),
    (b'"event_ordinal","sql_type":"bigint","value":2',
     b'"event_ordinal","sql_type":"bigint","value":true'),
    (b'"event_ordinal","sql_type":"bigint","value":1',
     b'"event_ordinal","sql_type":"bigint","value":2'),
    (b'"event_ordinal","sql_type":"bigint","value":2',
     b'"event_ordinal","sql_type":"integer","value":2'),
    (b'"start_dispatch_version","sql_type":"bigint","value":0',
     b'"start_dispatch_version","sql_type":"bigint","value":null'),
    (b'"send_authority_fence","sql_type":"bigint","value":1',
     b'"send_authority_fence","sql_type":"bigint","value":null'),
    (b'"value":"AP9zeW50aGV0aWMK"', b'"value":"AP9zeW50aGV0aWM"'),
    (b'"invocation_authority_slot_active","sql_type":"boolean","value":false',
     b'"invocation_authority_slot_active","sql_type":"boolean","value":1'),
    (b'"occurred_at","sql_type":"timestamptz","value":"0"',
     b'"occurred_at","sql_type":"timestamptz","value":"-0"'),
    (b'"occurred_at","sql_type":"timestamptz","value":"0"',
     b'"occurred_at","sql_type":"timestamptz","value":"9223372036854775807"'),
    (b'"occurred_at","sql_type":"timestamptz","value":"0"',
     b'"occurred_at","sql_type":"timestamptz","value":"-9223372036854775808"'),
])
def test_readback_rejects_malformed_wire(old: bytes, new: bytes) -> None:
    """即使用改写后完整摘要，也拒绝结构漂移及非规范字节。"""
    assert old in _GOLDEN
    with pytest.raises(ValueError):
        _read(_GOLDEN.replace(old, new, 1))


def test_readback_rejects_missing_or_reordered_source_capture() -> None:
    """缺少整条来源行或对调来源都拒绝，未拒时由 pytest 抛断言。"""
    document = _document()
    fields = document["fields"]
    assert isinstance(fields, list) and isinstance(source_field := fields[-1], dict)
    source = source_field["value"]
    assert isinstance(source, dict) and isinstance(records := source["records"], list)
    records[0], records[1] = records[1], records[0]
    with pytest.raises(ValueError, match="记录次序"):
        _read(_DOMAIN + _SEPARATOR + dumps(document, sort_keys=True, separators=(",", ":")).encode())
    records.clear()
    with pytest.raises(ValueError, match="记录数"):
        _read(_DOMAIN + _SEPARATOR + dumps(document, sort_keys=True, separators=(",", ":")).encode())


@pytest.mark.parametrize(("column", "value"), [
    ("event_ordinal", True),
    ("invocation_version", 1 << 63),
    ("invocation_id", "00000000000000000000000000000002"),
    ("intent_sha256", "a" * 63),
    ("occurred_at", "9223372036854775808"),
    ("occurred_at", "9223372036854775807"),
    ("occurred_at", "-9223372036854775808"),
    ("occurred_at", 0),
    ("occurred_at", "+1"),
    ("reserved_host_run_id", "a\0b"),
    ("reserved_host_run_id", "\ud800"),
])
def test_encoder_rejects_non_native_outer_value(column: str, value: JsonScalar) -> None:
    """验证原生类型边界，类型错位或非法文本时编码器应抛 ValueError。"""
    baseline = _golden_projection()
    with pytest.raises(ValueError):
        encode_q30_dispatch_v1(replace(baseline, event={**baseline.event, column: value}), max_bytes=_BUDGET)


def test_encoder_rejects_extra_or_missing_field_and_emptied_source() -> None:
    """字段与来源必须闭合，违规时编码器应抛 ValueError。"""
    projection = _golden_projection()
    event = dict(projection.event)
    event.pop("job_run_id")
    with pytest.raises(ValueError, match="字段集合"):
        encode_q30_dispatch_v1(replace(projection, event=event), max_bytes=_BUDGET)
    with pytest.raises(ValueError, match="字段集合"):
        encode_q30_dispatch_v1(replace(projection, job={**projection.job, "extra": 0}), max_bytes=_BUDGET)
    with pytest.raises(ValueError, match="字段集合"):
        encode_q30_dispatch_v1(replace(projection, historical_lease={}), max_bytes=_BUDGET)


def test_rejects_wrong_digest_domain_and_budget() -> None:
    """拒绝错误摘要、域前缀、字节预算和尾随内容，未拒时由 pytest 抛断言。"""
    with pytest.raises(ValueError, match="摘要"):
        decode_q30_dispatch_v1(_GOLDEN, "0" * 64, max_bytes=_BUDGET)
    with pytest.raises(ValueError, match="事件域"):
        _read(b"X" + _GOLDEN[1:])
    with pytest.raises(ValueError, match="预算"):
        decode_q30_dispatch_v1(_GOLDEN, _GOLDEN_SHA256, max_bytes=_GOLDEN_SIZE - 1)
    with pytest.raises(ValueError, match="预算"):
        encode_q30_dispatch_v1(_golden_projection(), max_bytes=_GOLDEN_SIZE - 1)
    with pytest.raises(ValueError, match="预算"):
        decode_q30_dispatch_v1(_GOLDEN, _GOLDEN_SHA256, max_bytes=True)
    with pytest.raises(ValueError, match="不是规范前像"):
        _read(_GOLDEN + b"\n")
