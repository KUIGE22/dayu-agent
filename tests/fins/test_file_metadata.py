"""文件 metadata 严格格式与显式迁移测试。"""

from __future__ import annotations

import json
from uuid import UUID

import pytest

from dayu.fins.domain.document_models import SourceFileEntry
from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_history import (
    NativeFileLocationKind as Kind,
    NativeFileVersionReference,
    NativeHistoryError,
    NativeHistoryErrorCode,
)
from dayu.fins.domain.file_metadata import (
    decode_file_metadata,
    decode_native_file_reference,
    encode_native_file_reference,
    upgrade_file_metadata,
    validate_file_metadata,
    validate_file_name,
)


@pytest.mark.parametrize("kind", list(Kind))
@pytest.mark.parametrize("native", [False, True])
def test_reference_roundtrip(kind: Kind, native: bool) -> None:
    """三类清单保留空值或完整历史引用。

    Args:
        kind: 位置角色。
        native: 是否使用非空引用。
    Returns:
        无。
    Raises:
        AssertionError: 往返丢失字段。
    """
    ref = NativeFileVersionReference(UUID(int=1), UUID(int=2), "a" * 64) if native else None
    value = encode_native_file_reference(ref)
    payload: dict[str, JsonValue] = (
        {"files": ["a.json"], "file_history": {"a.json": value}}
        if kind == Kind.PROCESSED
        else {"files": [{"name": "a.json", "uri": "local://x", "native_history": value, "extra": [1, True]}]}
    )
    raw = json.dumps(payload).encode()
    assert decode_file_metadata(raw, location_kind=kind) == payload
    assert upgrade_file_metadata(raw, location_kind=kind) == (raw, False)
    assert decode_native_file_reference(value) == ref
    if kind != Kind.PROCESSED:
        items = payload["files"]
        assert isinstance(items, list) and isinstance(items[0], dict)
        entry = SourceFileEntry.from_dict(items[0])
        assert entry.native_history == ref
        assert entry.to_dict()["native_history"] == value


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b"[]",
        b'{"files":null}',
        b'{"files": [], "x":NaN}',
        b'{"files": [], "x":1e400}',
        b'{"files": [], "x":{"a":1,"a":2}}',
        b'{"files": []} {}',
        b"\xff",
    ],
)
def test_bad_json(raw: bytes) -> None:
    """损坏 JSON 不得被迁移补空。

    Args:
        raw: 损坏数据。
    Returns:
        无。
    Raises:
        AssertionError: 损坏数据被接受。
    """
    with pytest.raises(NativeHistoryError) as error:
        upgrade_file_metadata(raw, location_kind=Kind.SOURCE)
    assert error.value.code == NativeHistoryErrorCode.INVALID_RECORD


@pytest.mark.parametrize("name", ["", ".", "..", " a", "a ", "a/b", "a\\b", "a\x00b", "e\u0301", "a\x7fb"])
def test_names(name: str) -> None:
    """持久名称不可自动 trim 或 NFC 重写。

    Args:
        name: 非规范名称。
    Returns:
        无。
    Raises:
        AssertionError: 非规范名称被接受。
    """
    with pytest.raises(NativeHistoryError):
        validate_file_metadata(
            {"files": [{"name": name, "uri": "x", "native_history": None}]}, location_kind=Kind.SOURCE
        )


@pytest.mark.parametrize("kind", list(Kind))
def test_missing_fields_only_init(kind: Kind) -> None:
    """普通读取要求显式历史字段，只有迁移能补 null。

    Args:
        kind: 位置角色。
    Returns:
        无。
    Raises:
        AssertionError: 普通读取自动兼容旧格式。
    """
    payload = {"files": ["a"]} if kind == Kind.PROCESSED else {"files": [{"name": "a", "uri": "x"}]}
    raw = json.dumps(payload).encode()
    with pytest.raises(NativeHistoryError) as error:
        decode_file_metadata(raw, location_kind=kind)
    assert error.value.code == NativeHistoryErrorCode.MIGRATION_REQUIRED
    upgraded, changed = upgrade_file_metadata(raw, location_kind=kind)
    assert changed
    assert upgrade_file_metadata(upgraded, location_kind=kind) == (upgraded, False)


@pytest.mark.parametrize(
    "value",
    [
        {},
        {"repository_id": "x"},
        {"repository_id": str(UUID(int=1)), "file_version_id": str(UUID(int=2)), "record_sha256": "A" * 64},
        {"repository_id": str(UUID(int=0)), "file_version_id": str(UUID(int=2)), "record_sha256": "a" * 64},
        {"repository_id": str(UUID(int=1)), "file_version_id": str(UUID(int=2)), "record_sha256": "a" * 64, "extra": 1},
    ],
)
def test_invalid_reference(value: JsonValue) -> None:
    """部分引用、额外键与非法值固定拒绝。

    Args:
        value: 非法引用。
    Returns:
        无。
    Raises:
        AssertionError: 非法引用被接受。
    """
    with pytest.raises(NativeHistoryError):
        decode_native_file_reference(value)


@pytest.mark.parametrize(
    "payload",
    [
        {"files": ["a", "A"], "file_history": {"a": None, "A": None}},
        {"files": ["tool_SNAPSHOT_meta.JSON"], "file_history": {"tool_SNAPSHOT_meta.JSON": None}},
        {"files": ["a"], "file_history": {}},
        {"files": [], "file_history": {"a": None}},
        {"files": [], "file_history": []},
        {"files": [1], "file_history": {}},
    ],
)
def test_processed_inventory_rejects(payload: dict[str, JsonValue]) -> None:
    """processed inventory 与历史 map 必须精确一致。

    Args:
        payload: 非法清单。
    Returns:
        无。
    Raises:
        AssertionError: 非法清单被接受。
    """
    with pytest.raises(NativeHistoryError):
        validate_file_metadata(payload, location_kind=Kind.PROCESSED)


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), -float("inf"), "\ud800", {"\udfff": "x"}, ["ok", {"nested": "\ud800"}]]
)
@pytest.mark.parametrize("kind", list(Kind))
def test_complete_json_value_domain(value: JsonValue, kind: Kind) -> None:
    """未知业务字段也必须在相同 UTF-8/有限 JSON 值域中读写。

    Args:
        value: 非法业务值或对象键。
        kind: metadata 位置角色。
    Returns:
        无。
    Raises:
        AssertionError: 写入、读取或迁移的值域不一致。
    """
    payload: dict[str, JsonValue] = {"files": [], "business": value}
    if kind == Kind.PROCESSED:
        payload["file_history"] = {}
    raw = json.dumps(payload, ensure_ascii=True).encode("ascii")
    with pytest.raises(NativeHistoryError):
        validate_file_metadata(payload, location_kind=kind)
    with pytest.raises(NativeHistoryError):
        decode_file_metadata(raw, location_kind=kind)
    with pytest.raises(NativeHistoryError):
        upgrade_file_metadata(raw, location_kind=kind)


@pytest.mark.parametrize("field", ["name", "uri"])
def test_source_identity_rejects_unpaired_surrogate(field: str) -> None:
    """文件名和 URI 的 escaped surrogate 保持固定错误 ABI。

    Args:
        field: 非法字符所在的基础文件字段。
    Returns:
        无。
    Raises:
        AssertionError: surrogate 被接受或泄漏 UnicodeEncodeError。
    """
    entry: dict[str, JsonValue] = {"name": "a", "uri": "local://a", "native_history": None}
    entry[field] = "\ud800"
    raw = json.dumps({"files": [entry]}).encode("ascii")
    with pytest.raises(NativeHistoryError) as error:
        decode_file_metadata(raw, location_kind=Kind.SOURCE)
    assert error.value.code == NativeHistoryErrorCode.INVALID_RECORD
    with pytest.raises(NativeHistoryError):
        validate_file_name("\ud800")


def test_unicode_and_scalar_business_values_preserved() -> None:
    """合法 Unicode 与有限标量保持业务原值，不规范化未知业务字段。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 值被转换或未知文本被改写。
    """
    payload: dict[str, JsonValue] = {
        "files": [{"name": "报告.json", "uri": "local://报告", "native_history": None}],
        "é": [None, True, False, 7, 2**100, 0.125, "e\u0301"],
    }
    validate_file_metadata(payload, location_kind=Kind.SOURCE)
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    assert decode_file_metadata(raw, location_kind=Kind.SOURCE) == payload
    assert upgrade_file_metadata(raw, location_kind=Kind.SOURCE) == (raw, False)
