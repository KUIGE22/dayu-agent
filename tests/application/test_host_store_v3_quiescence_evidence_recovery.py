"""合成 V2 字节 owner 的独立冻结向量、字段闭集与重新摘要 hostile 验收。"""

from __future__ import annotations

import ast
import base64
import hashlib
import inspect
import json
import struct
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import os
import sqlite3
import sys
from dayu.contracts.official_launcher_evidence import OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1, OfficialLauncherRegistrySnapshotV1, encode_official_launcher_registry_snapshot_v1, decode_official_launcher_registry_snapshot_v1
from tests.application import test_host_store_v3_cutover_protocol as l0
from tests.application import test_host_store_v3_quiescence as p0_cases
from typing import TypeAlias, Literal, Protocol, cast
from types import FrameType
from contextlib import AbstractContextManager

import pytest

from dayu.host import host_store_v3_quiescence_evidence as e
from dayu.host import host_store_v3_quiescence as p0

pytestmark = pytest.mark.unit
_JsonValue: TypeAlias = None | bool | int | float | str | list["_JsonValue"] | dict[str, "_JsonValue"]
_JsonRecord: TypeAlias = dict[str, _JsonValue]
_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "tests/fixtures/host_store_v3/f0_core_cutover_protocol_v1.json"
_SOURCE = _ROOT / "dayu/host/host_store_v3_quiescence_evidence.py"
_NAMES = ("attempt", "allocation", "binding", "begin", "sample1", "sample2", "final", "terminal")
_RECOVERY = "F0_CORE_QUIESCENCE_EVIDENCE_RECOVERY_INVALID"
_ALLOCATION = "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID"
_BINDING = "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID"
_TERMINAL = "F0_CORE_QUIESCENCE_TERMINAL_INVALID"
_DTO_SPECS: dict[str, tuple[tuple[str, str], ...]] = {'HostStoreQuiescenceAttemptKeyV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2']"), ('schema_version', 'Literal[2]'), ('scope_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('attempt_key_sha256', 'str')), 'HostStoreQuiescenceEpochAllocationV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2']"), ('schema_version', 'Literal[2]'), ('attempt_key_sha256', 'str'), ('scope_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('admission_block_epoch', 'int'), ('predecessor_state_sha256', 'None'), ('state', "Literal['EPOCH_ALLOCATED']"), ('allocation_sha256', 'str')), 'HostStoreQuiescenceRequestBindingV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2']"), ('schema_version', 'Literal[2]'), ('allocation_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('canonical_request_bytes', 'bytes'), ('canonical_request_sha256', 'str'), ('admission_block_epoch', 'int'), ('predecessor_state_sha256', 'str'), ('state', "Literal['REQUEST_BOUND']"), ('binding_sha256', 'str')), 'HostStoreQuiescenceBeginPublicationV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2']"), ('schema_version', 'Literal[2]'), ('binding_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('canonical_request_sha256', 'str'), ('admission_block_epoch', 'int'), ('begin_bytes', 'bytes'), ('begin_semantic_sha256', 'str'), ('predecessor_state_sha256', 'str'), ('state', "Literal['BEGIN_PUBLISHED']"), ('publication_sha256', 'str')), 'HostStoreQuiescenceSamplePublicationV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2']"), ('schema_version', 'Literal[2]'), ('binding_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('canonical_request_sha256', 'str'), ('admission_block_epoch', 'int'), ('sample_ordinal', 'Literal[1, 2]'), ('continuation_schema_name', "Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1', 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1']"), ('continuation_bytes', 'bytes'), ('continuation_semantic_sha256', 'str'), ('predecessor_state_sha256', 'str'), ('state', "Literal['SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED']"), ('publication_sha256', 'str')), 'HostStoreQuiescenceAttestationPublicationV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2']"), ('schema_version', 'Literal[2]'), ('binding_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('canonical_request_sha256', 'str'), ('admission_block_epoch', 'int'), ('readback_bytes', 'bytes'), ('readback_semantic_sha256', 'str'), ('predecessor_state_sha256', 'str'), ('state', "Literal['ATTESTATION_PUBLISHED']"), ('publication_sha256', 'str')), 'HostStoreQuiescenceTerminalV2': (('schema_name', "Literal['HOST_STORE_QUIESCENCE_TERMINAL_V2']"), ('schema_version', 'Literal[2]'), ('binding_sha256', 'str'), ('outer_attempt_id', 'bytes'), ('canonical_request_sha256', 'str'), ('admission_block_epoch', 'int'), ('expected_state', "Literal['REQUEST_BOUND', 'BEGIN_PUBLISHED', 'SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED']"), ('expected_state_sha256', 'str'), ('reason', "Literal['MONOTONIC_EPOCH_DRIFT', 'REQUEST_EXPIRED', 'OPERATOR_ABORT']"), ('predecessor_state_sha256', 'str'), ('state', "Literal['TERMINAL']"), ('terminal_sha256', 'str')), 'HostStoreQuiescenceEvidenceStateV2': (('attempt_key', 'HostStoreQuiescenceAttemptKeyV2'), ('allocation', 'HostStoreQuiescenceEpochAllocationV2'), ('binding', 'HostStoreQuiescenceRequestBindingV2 | None'), ('begin', 'HostStoreQuiescenceBeginPublicationV2 | None'), ('sample1', 'HostStoreQuiescenceSamplePublicationV2 | None'), ('sample2', 'HostStoreQuiescenceSamplePublicationV2 | None'), ('final', 'HostStoreQuiescenceAttestationPublicationV2 | None'), ('terminal', 'HostStoreQuiescenceTerminalV2 | None'), ('state', "Literal['EPOCH_ALLOCATED', 'REQUEST_BOUND', 'BEGIN_PUBLISHED', 'SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED', 'ATTESTATION_PUBLISHED', 'TERMINAL']"))}
_BYTE_EXPORTS = ('HostStoreQuiescenceAttemptKeyV2', 'HostStoreQuiescenceEpochAllocationV2', 'HostStoreQuiescenceRequestBindingV2', 'HostStoreQuiescenceBeginPublicationV2', 'HostStoreQuiescenceSamplePublicationV2', 'HostStoreQuiescenceAttestationPublicationV2', 'HostStoreQuiescenceTerminalV2', 'HostStoreQuiescenceEvidenceStateV2', 'HostStoreQuiescenceEvidenceRecordV2', 'HostStoreQuiescenceEvidenceErrorV2', 'build_quiescence_attempt_key_v2', 'encode_host_store_quiescence_evidence_record_v2', 'decode_host_store_quiescence_evidence_record_v2')
_EXPORTS = _BYTE_EXPORTS + ("HostStoreQuiescenceEvidenceOwnerV2", "run_host_store_quiescence_evidence_v2")
_ERRORS: dict[str, tuple[str, ...]] = {'F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID': ('ATTEMPT_KEY_CODEC_INVALID', 'SCOPE_COUNTER_OVERFLOW', 'SCOPE_COUNTER_REGRESSION', 'ATTEMPT_KEY_CONFLICT'), 'F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID': ('ALLOCATION_NOT_FOUND', 'REQUEST_CODEC_INVALID', 'OUTER_ATTEMPT_ID_MISMATCH', 'REQUEST_EPOCH_MISMATCH', 'REQUEST_SCOPE_MISMATCH', 'REQUEST_DATABASE_IDENTITY_MISMATCH', 'REQUEST_HASH_CONFLICT', 'BINDING_KEY_CONFLICT'), 'F0_CORE_QUIESCENCE_EVIDENCE_RECOVERY_INVALID': ('STATE_SCHEMA_INVALID', 'STATE_CODEC_INVALID', 'STATE_HASH_MISMATCH', 'STATE_ORDER_INVALID', 'PREDECESSOR_HASH_MISMATCH', 'PUBLIC_TRANSITION_BYTES_INVALID', 'STATE_KEY_CONFLICT', 'ACK_READBACK_MISMATCH'), 'F0_CORE_QUIESCENCE_TERMINAL_INVALID': ('TERMINAL_EXPECTED_STATE_MISMATCH', 'TERMINAL_EXPECTED_HASH_MISMATCH', 'TERMINAL_REASON_CONFLICT', 'FINAL_TERMINAL_CONFLICT')}


def _record(value: _JsonValue) -> _JsonRecord:
    """收窄独立 stdlib JSON 对象。

    Args:
        value: 标准库解析的闭合测试值。
    Returns:
        文本键对象。
    Raises:
        AssertionError: fixture 不是对象。
    """
    assert isinstance(value, dict)
    return value


def _text(value: _JsonValue) -> str:
    """读取 fixture 文本。

    Args:
        value: 测试字段。
    Returns:
        精确文本。
    Raises:
        AssertionError: 类型不符。
    """
    assert type(value) is str
    return value


def _items(value: _JsonValue) -> list[_JsonValue]:
    """读取 fixture 序列。

    Args:
        value: 测试字段。
    Returns:
        闭合测试列表。
    Raises:
        AssertionError: 类型不符。
    """
    assert isinstance(value, list)
    return value


def _load(raw: bytes) -> _JsonRecord:
    """只用标准库读取独立 fixture 或测试变异对象。

    Args:
        raw: 完整 JSON 字节。
    Returns:
        测试对象。
    Raises:
        ValueError: 标准库拒绝该 JSON。
    """
    value: _JsonValue = json.loads(raw)
    return _record(value)


def _json(value: _JsonValue) -> bytes:
    """用独立标准库生成合成规范字节。

    Args:
        value: 测试对象。
    Returns:
        排序无空白 UTF-8 字节。
    Raises:
        ValueError: 标准库不能编码值。
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _unb64(value: str) -> bytes:
    """独立读取无填充 base64url。

    Args:
        value: fixture 文本。
    Returns:
        原字节。
    Raises:
        ValueError: base64 无法读取。
    """
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _b64(value: bytes) -> str:
    """独立生成 payload 文本。

    Args:
        value: 合成载荷。
    Returns:
        不带填充的 base64url。
    Raises:
        无。
    """
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _entry(name: str) -> _JsonRecord:
    """从只读 corpus 选择一个完整向量。

    Args:
        name: 固定向量名称。
    Returns:
        独立 fixture 元数据。
    Raises:
        AssertionError: 名称缺席。
    """
    for value in _items(_load(_FIXTURE.read_bytes())["records"]):
        row = _record(value)
        if row["name"] == name:
            return row
    raise AssertionError(name)


def _wire(name: str) -> bytes:
    """读取原冻结向量字节。

    Args:
        name: 固定名称。
    Returns:
        原始完整字节。
    Raises:
        AssertionError: fixture 无效。
    """
    return _unb64(_text(_entry(name)["payload_b64u"]))


def _rehash(name: str, value: _JsonRecord) -> bytes:
    """独立重算变异 V2 的域分离摘要，避免坏 hash 屏蔽语义负例。

    Args:
        name: 决定冻结 domain 的原向量。
        value: 完整合成字段。
    Returns:
        已重新摘要的规范测试字节。
    Raises:
        AssertionError: 元数据非法。
    """
    meta = _entry(name)
    self_key = _text(meta["self_hash_field"])
    body = dict(value)
    body.pop(self_key)
    raw = _json(body)
    value[self_key] = hashlib.sha256(_text(meta["domain"]).encode("ascii") + b"\0" + struct.pack(">I", len(raw)) + raw).hexdigest()
    return _json(value)


def _reject(payload: bytes, *, detail: str | None = None, code: str | None = None) -> None:
    """从公开 decoder 断言精确拒绝。

    Args:
        payload: 完整 hostile 字节。
        detail: 可选的固定 detail oracle。
        code: 可选的固定 code oracle。
    Returns:
        无返回值。
    Raises:
        AssertionError: 接纳 hostile 或错误对不符。
    """
    with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
        e.decode_host_store_quiescence_evidence_record_v2(payload)
    if detail is not None:
        assert caught.value.detail_code == detail
    if code is not None:
        assert caught.value.code == code


def test_original_corpus_metadata_hashes_frames_and_graph() -> None:
    """独立核原 block、八向量、帧和前驱。

    Args:
        无。
    Returns:
        无返回值。
    Raises:
        AssertionError: 任一冻结身份不符。
    """
    fixture = _load(_FIXTURE.read_bytes())
    authority = _record(fixture["authority"])
    tagged = _unb64(_text(authority["tagged_preimage_b64u"]))
    tag = b"~~~work-unit-contract id=F0_CORE_QUIESCENCE_EVIDENCE_V2\n"
    assert tagged.startswith(tag) and tagged.endswith(b"~~~\n")
    interior = tagged[len(tag):-4]
    assert len(interior) == authority["interior_byte_count"] == 34190
    assert len(interior.splitlines()) == authority["interior_line_count"] == 78
    assert hashlib.sha256(interior).hexdigest() == authority["interior_sha256"] == "6cf519618b81edada77a4b0100687b58fd7964ecc8653efc2d8880454a9ab863"
    rows = dict(line.split("=", 1) for line in interior.decode().splitlines())
    assert tuple(_text(x) for x in _items(fixture["record_order"])) == _NAMES
    assert tuple(_text(_record(x)["name"]) for x in _items(fixture["records"])) == _NAMES
    assert fixture["source_design_sha256"] == "89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81"
    framed = _FIXTURE.with_suffix(".bin").read_bytes()
    offset = 0
    records: dict[str, _JsonRecord] = {}
    for name in _NAMES:
        row = _entry(name)
        original_hash, original_size, original_b64 = rows["state_golden." + name].split("/")
        raw = _wire(name)
        value = _load(raw)
        assert _json(value) == raw
        assert list(value) == _items(row["keys"])
        assert _text(row["payload_b64u"]) == original_b64
        assert len(raw) == row["byte_count"] == int(original_size)
        assert hashlib.sha256(raw).hexdigest() == row["file_sha256"] == original_hash
        self_key = _text(row["self_hash_field"])
        assert value[self_key] == row["semantic_sha256"]
        assert _rehash(name, dict(value)) == raw
        size = struct.unpack(">I", framed[offset:offset + 4])[0]
        assert size == len(raw) and framed[offset + 4:offset + 4 + size] == raw
        offset += 4 + size
        records[name] = value
    assert offset == len(framed)
    assert records["allocation"]["predecessor_state_sha256"] is None
    assert records["allocation"]["attempt_key_sha256"] == records["attempt"]["attempt_key_sha256"]
    for name, predecessor, key in (("binding", "allocation", "allocation_sha256"), ("begin", "binding", "binding_sha256"), ("sample1", "begin", "publication_sha256"), ("sample2", "sample1", "publication_sha256"), ("final", "sample2", "publication_sha256"), ("terminal", "sample1", "publication_sha256")):
        assert records[name]["predecessor_state_sha256"] == records[predecessor][key]
    assert records["terminal"]["expected_state_sha256"] == records["sample1"]["publication_sha256"]


@pytest.mark.parametrize("name", _NAMES)
def test_original_public_roundtrip(name: str) -> None:
    """公开 codec 原字节往返不制造存储证明。

    Args:
        name: 八向量名称。
    Returns:
        无返回值。
    Raises:
        AssertionError: 完整原字节改变。
    """
    raw = _wire(name)
    dto = e.decode_host_store_quiescence_evidence_record_v2(raw)
    assert e.encode_host_store_quiescence_evidence_record_v2(dto) == raw
    with pytest.raises(FrozenInstanceError):
        setattr(dto, "schema_version", 3)
    assert not hasattr(dto, "__dict__")
    if isinstance(dto, e.HostStoreQuiescenceAttemptKeyV2):
        assert e.build_quiescence_attempt_key_v2(scope_sha256=dto.scope_sha256, outer_attempt_id=dto.outer_attempt_id) == dto


@pytest.mark.parametrize("name,field,p0_key", (("binding", "canonical_request_bytes", "nonempty_quiescence_request"), ("begin", "begin_bytes", "begin"), ("sample1", "continuation_bytes", "sample1_continuation"), ("sample2", "continuation_bytes", "sample2_continuation"), ("final", "readback_bytes", "nonempty_quiescence_readback")))
def test_nested_p0_original_bytes(name: str, field: str, p0_key: str) -> None:
    """嵌套向量与已接受 P0 fixture 完整字节一致。

    Args:
        name: V2 名称。
        field: 完整嵌套字节字段。
        p0_key: 独立 P0 fixture 键。
    Returns:
        无返回值。
    Raises:
        AssertionError: 原字节被重新构造或替换。
    """
    fixture = _load((_FIXTURE.parent / "p0_admission_quiescence_v1.json").read_bytes())
    assert _unb64(_text(_load(_wire(name))[field])) == _unb64(_text(fixture[p0_key + "_b64u"]))


@pytest.mark.parametrize("name", _NAMES)
@pytest.mark.parametrize("mode", ("missing", "extra", "duplicate", "wrong_type", "null"))
def test_each_field_closed_grammar(name: str, mode: str) -> None:
    """逐记录逐字段拒绝缺多重键、类型和非法空值。

    Args:
        name: 原向量。
        mode: 独立语法变异类别。
    Returns:
        无返回值。
    Raises:
        AssertionError: 公开边界接受非法字段。
    """
    original = _load(_wire(name))
    for field in original:
        value = dict(original)
        if mode == "missing":
            value.pop(field)
        elif mode == "extra":
            value[field + "_extra"] = value[field]
        elif mode == "duplicate":
            raw = _wire(name)[:-1] + b"," + _json(field) + b":" + _json(value[field]) + b"}"
            _reject(raw)
            continue
        elif mode == "wrong_type":
            value[field] = []
        elif mode == "null":
            if name == "allocation" and field == "predecessor_state_sha256":
                continue
            value[field] = None
        _reject(_json(value))


@pytest.mark.parametrize("name", _NAMES)
@pytest.mark.parametrize("mode", ("bom", "lf", "reorder", "utf8", "nfc", "array", "empty", "space"))
def test_wire_grammar(name: str, mode: str) -> None:
    """独立拒绝非规范 wire，不依赖 selfhash 拒绝。

    Args:
        name: 原向量。
        mode: 字节语法变异。
    Returns:
        无返回值。
    Raises:
        AssertionError: 非规范字节被接受。
    """
    raw = _wire(name)
    if mode == "bom":
        raw = b"\xef\xbb\xbf" + raw
    elif mode == "lf":
        raw += b"\n"
    elif mode == "reorder":
        value = _load(raw)
        raw = json.dumps(dict(reversed(tuple(value.items()))), separators=(",", ":")).encode()
    elif mode == "utf8":
        raw = raw.replace(b"schema_name", b"schema_\xffname")
    elif mode == "nfc":
        raw = raw.replace(b"schema_name", "schema_éname".encode())
    elif mode == "array":
        raw = b"[" + raw + b"]"
    elif mode == "empty":
        raw = b""
    elif mode == "space":
        raw = b" " + raw
    _reject(raw, code=_RECOVERY, detail="STATE_CODEC_INVALID")


@pytest.mark.parametrize("name", _NAMES)
def test_unknown_schema_and_selfhash(name: str) -> None:
    """分别核未知 schema 与实际自摘要损坏。

    Args:
        name: 原向量。
    Returns:
        无返回值。
    Raises:
        AssertionError: 错误闭集映射不符。
    """
    value = _load(_wire(name))
    value["schema_name"] = "UNKNOWN_V2"
    _reject(_json(value), code=_RECOVERY, detail="STATE_SCHEMA_INVALID")
    value = _load(_wire(name))
    value[_text(_entry(name)["self_hash_field"])] = "00" * 32
    _reject(_json(value), code=_ALLOCATION if name == "attempt" else _RECOVERY, detail="ATTEMPT_KEY_CODEC_INVALID" if name == "attempt" else "STATE_HASH_MISMATCH")


@pytest.mark.parametrize("name", _NAMES)
def test_typed_scalar_boundaries(name: str) -> None:
    """核所有 hash、raw16、版本及 epoch 的实际字段边界。

    Args:
        name: 原向量。
    Returns:
        无返回值。
    Raises:
        AssertionError: 非法标量被接受。
    """
    original = _load(_wire(name))
    for key, field in original.items():
        variants: tuple[_JsonValue, ...] = ()
        if key.endswith("sha256") and field is not None:
            variants = ("A" * 64, "0" * 63, "0" * 65, "g" * 64, 0)
        elif key == "outer_attempt_id":
            variants = ("A" * 32, "a" * 31, "a" * 33, "ag" * 16, 0)
        elif key == "schema_version":
            variants = (True, False, 1, 3, -1, 2.0, "2")
        elif key == "admission_block_epoch":
            variants = (True, False, -1, 9223372036854775808, 7.0, "7")
        elif key == "sample_ordinal":
            variants = (True, False, 0, 3, -1, 1.0, "1")
        for bad in variants:
            mutated = dict(original)
            mutated[key] = bad
            _reject(_json(mutated) if key == _text(_entry(name)["self_hash_field"]) else _rehash(name, mutated))


@pytest.mark.parametrize("epoch", (0, 9223372036854775807))
def test_allocation_valid_epoch_boundaries(epoch: int) -> None:
    """空 scope 的 epoch0 与 int64 最大值属于纯 codec 合法值。

    Args:
        epoch: 冻结闭区间端点。
    Returns:
        无返回值。
    Raises:
        AssertionError: codec 擅加分配策略。
    """
    value = _load(_wire("allocation"))
    value["admission_block_epoch"] = epoch
    raw = _rehash("allocation", value)
    assert e.encode_host_store_quiescence_evidence_record_v2(e.decode_host_store_quiescence_evidence_record_v2(raw)) == raw


@pytest.mark.parametrize("name", ("binding", "begin", "sample1", "sample2", "final"))
@pytest.mark.parametrize("mode", ("padding", "alphabet", "short", "truncated", "nonminimal", "garbage", "nested_bad_hash", "nested_true_hostile"))
def test_nested_payload_hostiles(name: str, mode: str) -> None:
    """外层重hash后仍拒绝非规范 b64 和公开 P0 语义 hostile。

    Args:
        name: 含完整 P0 payload 的记录。
        mode: 明确 payload 变异。
    Returns:
        无返回值。
    Raises:
        AssertionError: 嵌套 owner 被绕过。
    """
    value = _load(_wire(name))
    field = {"binding": "canonical_request_bytes", "begin": "begin_bytes", "sample1": "continuation_bytes", "sample2": "continuation_bytes", "final": "readback_bytes"}[name]
    text = _text(value[field])
    if mode == "padding":
        value[field] = text + "="
    elif mode == "alphabet":
        value[field] = "+" + text[1:]
    elif mode == "short":
        value[field] = "A"
    elif mode == "truncated":
        value[field] = text[:-2]
    elif mode == "nonminimal":
        value[field] = "AB"
    elif mode == "garbage":
        value[field] = _b64(b"not-json")
    else:
        nested = _load(_unb64(text))
        self_key = {"binding": "canonical_request_sha256", "begin": "begin_sha256", "sample1": "continuation_sha256", "sample2": "continuation_sha256", "final": "record_sha256"}[name]
        if mode == "nested_bad_hash":
            nested[self_key] = "00" * 32
        else:
            nested["schema_version"] = 2
            body = dict(nested)
            body.pop(self_key)
            nested[self_key] = hashlib.sha256(_json(body)).hexdigest()
        value[field] = _b64(_json(nested))
    _reject(_rehash(name, value))


@pytest.mark.parametrize("name", ("binding", "begin", "sample1", "sample2", "final"))
@pytest.mark.parametrize("field", ("canonical_request_sha256", "admission_block_epoch"))
def test_rehashed_nested_lineage_mismatch(name: str, field: str) -> None:
    """正确 V2 自摘要不能隐藏 wrapper/request hash 或 epoch 串接。

    Args:
        name: 含 P0 payload 的记录。
        field: 修改的 lineage 字段。
    Returns:
        无返回值。
    Raises:
        AssertionError: 重新摘要的串接被接受。
    """
    value = _load(_wire(name))
    value[field] = 8 if field == "admission_block_epoch" else "ab" * 32
    detail = ("REQUEST_EPOCH_MISMATCH" if field == "admission_block_epoch" else "REQUEST_HASH_CONFLICT") if name == "binding" else "PUBLIC_TRANSITION_BYTES_INVALID"
    _reject(_rehash(name, value), detail=detail, code=_BINDING if name == "binding" else _RECOVERY)


@pytest.mark.parametrize("name,field,detail", (("allocation", "attempt_key_sha256", "PREDECESSOR_HASH_MISMATCH"), ("binding", "predecessor_state_sha256", "PREDECESSOR_HASH_MISMATCH"), ("begin", "predecessor_state_sha256", "PREDECESSOR_HASH_MISMATCH"), ("terminal", "expected_state_sha256", "TERMINAL_EXPECTED_HASH_MISMATCH"), ("binding", "outer_attempt_id", "OUTER_ATTEMPT_ID_MISMATCH"), ("begin", "begin_semantic_sha256", "PUBLIC_TRANSITION_BYTES_INVALID"), ("sample1", "continuation_semantic_sha256", "PUBLIC_TRANSITION_BYTES_INVALID"), ("sample2", "continuation_semantic_sha256", "PUBLIC_TRANSITION_BYTES_INVALID"), ("final", "readback_semantic_sha256", "PUBLIC_TRANSITION_BYTES_INVALID")))
def test_rehashed_local_reference_mismatch(name: str, field: str, detail: str) -> None:
    """核本记录有直接证据的相等约束与精确错误。

    Args:
        name: 原向量。
        field: 串接字段。
        detail: 独立固定错误细节。
    Returns:
        无返回值。
    Raises:
        AssertionError: 错误不符或接纳 hostile。
    """
    value = _load(_wire(name))
    value[field] = "ab" * (16 if field == "outer_attempt_id" else 32)
    _reject(_rehash(name, value), detail=detail)


@pytest.mark.parametrize("name", ("sample1", "sample2"))
@pytest.mark.parametrize("field", ("sample_ordinal", "state", "continuation_schema_name"))
def test_sample_cross_product(name: str, field: str) -> None:
    """重hash样本仍须 ordinal/schema/state 同步。

    Args:
        name: 首或次样本。
        field: 单独交叉的字段。
    Returns:
        无返回值。
    Raises:
        AssertionError: 错误样本组合被接受。
    """
    value = _load(_wire(name))
    other = _load(_wire("sample2" if name == "sample1" else "sample1"))
    value[field] = other[field]
    _reject(_rehash(name, value), detail="STATE_ORDER_INVALID")


@pytest.mark.parametrize("field,values", (("reason", ("", "FAILED", "OPERATOR_ABORT ")), ("expected_state", ("ABSENT", "EPOCH_ALLOCATED", "ATTESTATION_PUBLISHED", "TERMINAL")), ("state", ("REQUEST_BOUND", "terminal"))))
def test_terminal_closed_literals(field: str, values: tuple[str, ...]) -> None:
    """终态 reason/state 闭集不可扩张。

    Args:
        field: 终态字段。
        values: 不合法候选。
    Returns:
        无返回值。
    Raises:
        AssertionError: 新字面量被接受。
    """
    for bad in values:
        value = _load(_wire("terminal"))
        value[field] = bad
        _reject(_rehash("terminal", value))


@pytest.mark.parametrize("reason", ("MONOTONIC_EPOCH_DRIFT", "REQUEST_EXPIRED", "OPERATOR_ABORT"))
@pytest.mark.parametrize("state", ("REQUEST_BOUND", "BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED", "SAMPLE2_PUBLISHED"))
def test_terminal_valid_literal_cross_product(reason: str, state: str) -> None:
    """纯 codec 接受全部冻结终态字面量，不冒称已有真实当前状态。

    Args:
        reason: 合法 reason。
        state: 合法非终态。
    Returns:
        无返回值。
    Raises:
        AssertionError: 合法字面量遭拒绝。
    """
    value = _load(_wire("terminal"))
    value["reason"] = reason
    value["expected_state"] = state
    raw = _rehash("terminal", value)
    assert e.encode_host_store_quiescence_evidence_record_v2(e.decode_host_store_quiescence_evidence_record_v2(raw)) == raw


@pytest.mark.parametrize("scope,raw", (("A" * 64, b"a" * 16), ("a" * 63, b"a" * 16), ("a" * 64, b"a" * 15), ("a" * 64, b"a" * 17)))
def test_pure_builder_invalid(scope: str, raw: bytes) -> None:
    """pure builder 拒绝非法 scope 或原始 ID。

    Args:
        scope: 合成 scope。
        raw: 合成 raw16。
    Returns:
        无返回值。
    Raises:
        AssertionError: 非法 build 未按固定错误拒绝。
    """
    with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
        e.build_quiescence_attempt_key_v2(scope_sha256=scope, outer_attempt_id=raw)
    assert (caught.value.code, caught.value.detail_code) == (_ALLOCATION, "ATTEMPT_KEY_CODEC_INVALID")


def test_pure_final_nested_p0_public_steps() -> None:
    """黄金最终回执等于已接受 public pure finalize 的完整输出。

    Args:
        无。
    Returns:
        无返回值。
    Raises:
        AssertionError: V2 wrapper 隐藏了不同 P0 输出。
    """
    binding = e.decode_host_store_quiescence_evidence_record_v2(_wire("binding"))
    first = e.decode_host_store_quiescence_evidence_record_v2(_wire("sample1"))
    second = e.decode_host_store_quiescence_evidence_record_v2(_wire("sample2"))
    final = e.decode_host_store_quiescence_evidence_record_v2(_wire("final"))
    assert isinstance(binding, e.HostStoreQuiescenceRequestBindingV2)
    assert isinstance(first, e.HostStoreQuiescenceSamplePublicationV2)
    assert isinstance(second, e.HostStoreQuiescenceSamplePublicationV2)
    assert isinstance(final, e.HostStoreQuiescenceAttestationPublicationV2)
    request = p0.decode_host_store_legacy_writer_quiescence_request_v1(binding.canonical_request_bytes)
    sample1 = p0.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(first.continuation_bytes)
    sample2 = p0.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(second.continuation_bytes)
    output = p0.finalize_host_store_legacy_writer_quiescence_v1(request=request, sample1=sample1, sample2=sample2)
    assert p0.encode_host_store_legacy_writer_quiescence_v1(output) == final.readback_bytes


def _annotation_valid(node: ast.expr, *, generic_root: bool = False) -> bool:
    """窄范围核本 owner 的严格 annotation，含限定名和引号形式。

    Args:
        node: 待核的 annotation AST。
        generic_root: 是否位于带参数泛型的构造器位置。
    Returns:
        是否不含禁止类型和裸泛型。
    Raises:
        无。
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return _annotation_valid(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return False
    if isinstance(node, ast.Name):
        return node.id not in {"Any", "object"} and (generic_root or node.id not in {"list", "dict", "tuple", "set", "frozenset", "type", "Callable", "Mapping", "Sequence", "Iterable"})
    if isinstance(node, ast.Attribute):
        return node.attr not in {"Any", "object"} and (generic_root or node.attr not in {"List", "Dict", "Tuple", "Set", "FrozenSet", "Type", "Callable", "Mapping", "Sequence", "Iterable"})
    if isinstance(node, ast.Subscript):
        return _annotation_valid(node.value, generic_root=True) and _annotation_valid(node.slice)
    return all(_annotation_valid(child) for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr))


def _contract_errors(source: str) -> list[str]:
    """独立检查本片 exact public、DTO、typed signatures 及纯依赖边界。

    Args:
        source: 生产源码或单项 poison。
    Returns:
        合同偏差标签。
    Raises:
        SyntaxError: 源码不能解析。
    """
    tree = ast.parse(source)
    errors: list[str] = []
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    public_functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")}
    if tuple(public_functions) != _BYTE_EXPORTS[-3:] + ("run_host_store_quiescence_evidence_v2",):
        errors.append("public-functions")
    if tuple(name for name in classes if not name.startswith("_")) != _EXPORTS[9:10] + _EXPORTS[:8] + ("HostStoreQuiescenceEvidenceOwnerV2",):
        errors.append("public-classes")
    exports = [node for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets)]
    if len(exports) != 1 or not isinstance(exports[0].value, (ast.List, ast.Tuple)):
        errors.append("exports")
    elif tuple(node.value for node in exports[0].value.elts if isinstance(node, ast.Constant)) != _EXPORTS:
        errors.append("exports")
    for name, expected in _DTO_SPECS.items():
        cls = classes.get(name)
        if cls is None:
            errors.append("dto-missing")
            continue
        actual = tuple((node.target.id, ast.unparse(node.annotation)) for node in cls.body if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name))
        normalized = tuple((field, ast.unparse(ast.parse(annotation, mode="eval").body)) for field, annotation in expected)
        if actual != normalized:
            errors.append("dto-fields")
        if any(node.value is not None for node in cls.body if isinstance(node, ast.AnnAssign)):
            errors.append("dto-default")
        decorators = [node for node in cls.decorator_list if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dataclass"]
        flags = {kw.arg: kw.value.value for node in decorators for kw in node.keywords if isinstance(kw.value, ast.Constant)}
        if flags != {"frozen": True, "slots": True, "kw_only": True}:
            errors.append("dto-flags")
    aliases = [node for node in tree.body if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "HostStoreQuiescenceEvidenceRecordV2"]
    if len(aliases) != 1 or aliases[0].value is None or ast.unparse(aliases[0].value) != " | ".join(_EXPORTS[:7]):
        errors.append("record-union")
    expected_signatures = {
        _BYTE_EXPORTS[-3]: "def f(*, scope_sha256: str, outer_attempt_id: bytes) -> HostStoreQuiescenceAttemptKeyV2: pass",
        _BYTE_EXPORTS[-2]: "def f(record: HostStoreQuiescenceEvidenceRecordV2) -> bytes: pass",
        _BYTE_EXPORTS[-1]: "def f(payload: bytes) -> HostStoreQuiescenceEvidenceRecordV2: pass",
    }
    for name, expected in expected_signatures.items():
        actual_func = public_functions.get(name)
        expected_func = ast.parse(expected).body[0]
        assert isinstance(expected_func, ast.FunctionDef)
        if actual_func is None or ast.dump(actual_func.args) != ast.dump(expected_func.args) or actual_func.returns is None or expected_func.returns is None or ast.dump(actual_func.returns) != ast.dump(expected_func.returns):
            errors.append("public-signature")
    runner = public_functions.get("run_host_store_quiescence_evidence_v2")
    expected_runner = ast.parse(_E2_RUNNER_SIGNATURE).body[0]
    assert isinstance(expected_runner, ast.FunctionDef) and expected_runner.returns is not None
    if runner is None or ast.dump(runner.args) != ast.dump(expected_runner.args) or runner.returns is None or ast.dump(runner.returns) != ast.dump(expected_runner.returns):
        errors.append("runner-signature")
    owner = classes.get("HostStoreQuiescenceEvidenceOwnerV2")
    methods = {} if owner is None else {n.name:n for n in owner.body if isinstance(n,ast.FunctionDef)}
    actual_public = {name for name in methods if not name.startswith("_")}
    if actual_public != set(_E2_METHOD_SPECS)-{"__init__","_admit_quiescence_observation_v2"}:
        errors.append("owner-public-methods")
    for name, signature in _E2_METHOD_SPECS.items():
        expected = ast.parse(signature).body[0]
        assert isinstance(expected,ast.FunctionDef) and expected.returns is not None
        actual = methods.get(name)
        if actual is None or ast.dump(actual.args) != ast.dump(expected.args) or actual.returns is None or ast.dump(actual.returns) != ast.dump(expected.returns):
            errors.append("owner-signature")
    error_class = classes.get("HostStoreQuiescenceEvidenceErrorV2")
    constructors = [] if error_class is None else [node for node in error_class.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"]
    expected_constructor = ast.parse("def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> None: pass").body[0]
    assert isinstance(expected_constructor, ast.FunctionDef)
    if len(constructors) != 1 or ast.dump(constructors[0].args) != ast.dump(expected_constructor.args) or constructors[0].returns is None or expected_constructor.returns is None or ast.dump(constructors[0].returns) != ast.dump(expected_constructor.returns):
        errors.append("error-constructor-signature")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [entry.name for entry in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(module.split(".")[0] not in {"__future__", "base64", "binascii", "hashlib", "re", "struct", "dataclasses", "typing", "dayu", "os", "sqlite3", "contextlib"} or (module.startswith("dayu.") and module not in {"dayu.contracts.agent_canonical_json", "dayu.contracts.official_launcher_evidence", "dayu.host.host_store_v3_quiescence", "dayu.host.host_store_v3_cutover_protocol"}) for module in modules):
                errors.append("dependency")
        if isinstance(node, ast.FunctionDef):
            args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            if node.args.vararg:
                args.append(node.args.vararg)
            if node.args.kwarg:
                args.append(node.args.kwarg)
            annotations = [arg.annotation for arg in args if arg.arg != "self"] + [node.returns]
            if any(annotation is None or not _annotation_valid(annotation) for annotation in annotations):
                errors.append("typed-function")
            doc = ast.get_docstring(node) or ""
            if not all(label in doc for label in ("Args:", "Returns:", "Raises:")):
                errors.append("function-doc")
        if isinstance(node, ast.AnnAssign) and not _annotation_valid(node.annotation):
            errors.append("typed-field")
    return errors


def test_exact_public_contract_and_ast() -> None:
    """本片 public/DTO/union/signatures 与独立 literal oracle 相同。

    Args:
        无。
    Returns:
        无返回值。
    Raises:
        AssertionError: 任一公开面漂移。
    """
    assert tuple(e.__all__) == _EXPORTS
    assert _contract_errors(_SOURCE.read_text()) == []
    assert tuple(inspect.signature(e.build_quiescence_attempt_key_v2).parameters) == ("scope_sha256", "outer_attempt_id")
    assert all(param.kind is inspect.Parameter.KEYWORD_ONLY for param in inspect.signature(e.build_quiescence_attempt_key_v2).parameters.values())
    constructor_signature = inspect.Signature(
        parameters=(
            inspect.Parameter("self", inspect.Parameter.POSITIONAL_OR_KEYWORD),
            inspect.Parameter("code", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation="_EvidenceErrorCodeV2"),
            inspect.Parameter("detail_code", inspect.Parameter.KEYWORD_ONLY, annotation="_EvidenceErrorDetailV2"),
        ),
        return_annotation="None",
    )
    assert inspect.signature(e.HostStoreQuiescenceEvidenceErrorV2.__init__) == constructor_signature
    assert inspect.signature(e.HostStoreQuiescenceEvidenceErrorV2) == constructor_signature.replace(parameters=tuple(constructor_signature.parameters.values())[1:])


@pytest.mark.parametrize("poison", ("exports", "extra_public", "dto_field", "dto_type", "dto_default", "frozen", "slots", "kw_only", "union", "signature", "missing_annotation", "any", "qualified_any", "quoted_any", "object", "qualified_object", "bare_generic", "qualified_generic", "import", "doc"))
def test_ast_oracle_rejects_independent_poisons(poison: str) -> None:
    """用明确 mutant 证明静态 oracle 会识别被禁止的公开面与类型漂移。

    Args:
        poison: 独立变异类别。
    Returns:
        无返回值。
    Raises:
        AssertionError: oracle 对明显禁止的变异漏识。
    """
    source = _SOURCE.read_text()
    if poison == "exports":
        source = source.replace("__all__ = [", "__all__ = ['EXTRA', ", 1)
    elif poison == "extra_public":
        source += "\ndef unexpected() -> None:\n    pass\n"
    elif poison == "dto_field":
        source = source.replace("    scope_sha256: str", "    extra: str\n    scope_sha256: str", 1)
    elif poison == "dto_type":
        source = source.replace("    scope_sha256: str", "    scope_sha256: bytes", 1)
    elif poison == "dto_default":
        source = source.replace("    scope_sha256: str", "    scope_sha256: str = ''", 1)
    elif poison in ("frozen", "slots", "kw_only"):
        source = source.replace(poison + "=True", poison + "=False", 1)
    elif poison == "union":
        source = source.replace("    HostStoreQuiescenceTerminalV2\n)", "    HostStoreQuiescenceEvidenceStateV2\n)", 1)
    elif poison == "signature":
        source = source.replace("def build_quiescence_attempt_key_v2(*,", "def build_quiescence_attempt_key_v2(", 1)
    elif poison == "missing_annotation":
        source += "\ndef _poison(value) -> None:\n    pass\n"
    elif poison == "import":
        source += "\nfrom dayu.services import official_launcher_registry\n"
    elif poison == "doc":
        source = source.replace("    Returns:", "    Result:", 1)
    else:
        annotation = {"any": "Any", "qualified_any": "typing.Any", "quoted_any": "'typing.Any'", "object": "object", "qualified_object": "builtins.object", "bare_generic": "list", "qualified_generic": "typing.List"}[poison]
        source += f"\ndef _poison(value: {annotation}) -> None:\n    pass\n"
    assert _contract_errors(source), poison


@pytest.mark.parametrize("signature", (
    "def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2, extra: str = 'SYNTHETIC') -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2 = 'STATE_CODEC_INVALID') -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, *extra: str, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2, **extra: str) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, /, *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, /, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, *, code: _EvidenceErrorCodeV2, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2 = 'F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID', *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, extra: str, *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2) -> None:",
    "def __init__(self, code: str, *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: str) -> None:",
    "def __init__(self: HostStoreQuiescenceEvidenceErrorV2, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> None:",
    "def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> str:",
))
def test_error_constructor_exact_ast_shape_rejects_independent_poisons(signature: str) -> None:
    """只变异构造器签名，证明精确 oracle 覆盖完整调用形状而非其它错误。

    Args:
        signature: 独立的 typed AST-only 反例签名。
    Returns:
        无返回值。
    Raises:
        AssertionError: 反例未被唯一签名守卫拒绝或基线不合法。
    """
    source = _SOURCE.read_text()
    original = "def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> None:"
    assert source.count(original) == 1
    assert _contract_errors(source) == []
    poisoned = source.replace(original, signature, 1)
    assert _contract_errors(poisoned) == ["error-constructor-signature"]


def _error_call(code: _JsonValue, detail: _JsonValue) -> e.HostStoreQuiescenceEvidenceErrorV2:
    """通过真实签名构造运行时 hostile argv，保留公开 Literal 类型约束。

    Args:
        code: 合成输入，包括故意非法的运行时值。
        detail: 合成输入，包括故意非法的运行时值。
    Returns:
        公开构造器的真实返回值。
    Raises:
        ValueError: 公开构造器拒绝非法 pair。
    """
    bound = inspect.signature(e.HostStoreQuiescenceEvidenceErrorV2).bind(code, detail_code=detail)
    return e.HostStoreQuiescenceEvidenceErrorV2(*bound.args, **bound.kwargs)


def test_all_error_pairs_and_readonly_unknown_boundary() -> None:
    """逐对验证有限错误关系和只读属性，动态调用只用于故意越过类型的 hostile。

    Args:
        无。
    Returns:
        无返回值。
    Raises:
        AssertionError: 闭集、非法 pair 或 readonly 不符。
    """
    # inspect.bind 只在 hostile 调用边界构造 argv；不将非法值谎称为合法 Literal。
    details = tuple(detail for group in _ERRORS.values() for detail in group)
    for code, allowed in _ERRORS.items():
        for detail in details:
            if detail in allowed:
                error = _error_call(code, detail)
                assert (error.code, error.detail_code) == (code, detail)
                with pytest.raises(AttributeError):
                    setattr(error, "code", "UNKNOWN")
                with pytest.raises(AttributeError):
                    setattr(error, "detail_code", "UNKNOWN")
            else:
                with pytest.raises(ValueError):
                    _error_call(code, detail)
    for code, detail in (("UNKNOWN", details[0]), (tuple(_ERRORS)[0], "UNKNOWN"), (None, None), ([], [])):
        with pytest.raises(ValueError):
            _error_call(code, detail)


@pytest.mark.parametrize("name", _NAMES)
def test_encoder_validates_direct_dto_fields(name: str) -> None:
    """直接 DTO 的错误字段不因已构造就被信任。

    Args:
        name: 冻结向量名称。
    Returns:
        无返回值。
    Raises:
        AssertionError: encoder 接受非法字段或摘要。
    """
    dto = e.decode_host_store_quiescence_evidence_record_v2(_wire(name))
    for field, bad in (("schema_version", True), ("outer_attempt_id", b"short"), (_text(_entry(name)["self_hash_field"]), "00" * 32)):
        altered = replace(dto, **{field: bad})
        with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2):
            e.encode_host_store_quiescence_evidence_record_v2(altered)
    for field in _load(_wire(name)):
        if field.endswith("sha256") and field != "predecessor_state_sha256":
            altered = replace(dto, **{field: "BAD"})
            with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2):
                e.encode_host_store_quiescence_evidence_record_v2(altered)


def test_aggregate_is_readonly_and_has_no_wire() -> None:
    """EvidenceState 是只读聚合而非第八种持久 wire。

    Args:
        无。
    Returns:
        无返回值。
    Raises:
        AssertionError: 聚合可修改或被 codec 接受。
    """
    attempt = e.decode_host_store_quiescence_evidence_record_v2(_wire("attempt"))
    allocation = e.decode_host_store_quiescence_evidence_record_v2(_wire("allocation"))
    assert isinstance(attempt, e.HostStoreQuiescenceAttemptKeyV2)
    assert isinstance(allocation, e.HostStoreQuiescenceEpochAllocationV2)
    aggregate = e.HostStoreQuiescenceEvidenceStateV2(attempt_key=attempt, allocation=allocation, binding=None, begin=None, sample1=None, sample2=None, final=None, terminal=None, state="EPOCH_ALLOCATED")
    assert not hasattr(aggregate, "__dict__")
    with pytest.raises(FrozenInstanceError):
        setattr(aggregate, "state", "TERMINAL")
    with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
        bound = inspect.signature(e.encode_host_store_quiescence_evidence_record_v2).bind(aggregate)
        e.encode_host_store_quiescence_evidence_record_v2(*bound.args, **bound.kwargs)
    assert caught.value.detail_code == "STATE_CODEC_INVALID"
    for bad in (None, "text", [], {}):
        with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2):
            bound = inspect.signature(e.decode_host_store_quiescence_evidence_record_v2).bind(bad)
            e.decode_host_store_quiescence_evidence_record_v2(*bound.args, **bound.kwargs)


def _run_e2_child_case(workspace: Path, case: str) -> None:
    """用真实L0/P0执行本case，fresh实际读回后才断言durability。

    Args:
        workspace: 本case独占合成workspace。
        case: 固定切点或输入场景。
    Returns:
        无；输出实际合成证据。
    Raises:
        AssertionError: 真实结果、谱系或外部ledger不符。
    """
    if case.startswith("e2-io-"):
        _e2_io_child(workspace, case)
        return
    authority = p0.establish_host_store_private_creation_umask_authority_v1()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    (workspace / ".dayu/host").mkdir(mode=0o700, parents=True, exist_ok=True)
    scope = p0.resolve_host_store_maintenance_scope(
        str(workspace / ".dayu/host/dayu_host.db"), filesystem_limits=p0.HOST_STORE_FILESYSTEM_LIMITS_V1
    )
    control = l0.p.open_host_store_cutover_control_v2(
        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
    )
    if case == "e2-contender-busy":
        with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="LEASE_BUSY"):
            control.acquire_lease()
        control.close()
        print("RESULT busy", flush=True)
        return
    lease = control.acquire_lease()
    readback = lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=b"A" * 16)
    if readback is None:
        request = l0._request(workspace, scope)
        lease.create_outer_request(request=request)
        _e2_event(workspace, "intent-first")
    else:
        request = readback.request
    p0.publish_host_store_maintenance_marker_v1(
        scope=scope, marker=l0._marker(request), private_creation_umask_authority=authority
    )
    prep = readback.preparation if readback is not None else None
    candidate_prep = prep if prep is not None else l0._preparation(request)
    if case in _E2_WRITER_CASES:
        candidate_prep = _e2_writer_preparation(case, candidate_prep)
    ready = lease.publish_outer_preparation(preparation=candidate_prep)
    owner = e.HostStoreQuiescenceEvidenceOwnerV2(
        control_lease=lease, maintenance_scope=scope, outer=ready, private_creation_umask_authority=authority
    )
    if case in _E2_LEASE_CASES:
        _e2_lease_case(case, owner, lease, scope, ready, authority)
        lease.close()
        control.close()
        return
    if case in ("e2-holder", "e2-replay-same", "e2-replay-different"):
        _e2_concurrency_case(workspace, case, owner, lease, ready)
        lease.close()
        control.close()
        return
    key = e.build_quiescence_attempt_key_v2(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
    native = lease._connection()
    mappings = native.execute(
        "SELECT allocation_bytes FROM quiescence_attempt_v2 WHERE attempt_key_sha256=?", (key.attempt_key_sha256,)
    ).fetchall()
    before = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256) if mappings else None
    before_name = before.state if before is not None else "ABSENT"
    if case.startswith("e2-recover-"):
        cut = case.removeprefix("e2-recover-")
        expected = _E2_CUT_STATES[cut]
        assert before_name == expected, (cut, before_name, expected)
        assert native.execute("SELECT count(*) FROM quiescence_scope_counter_v2").fetchone()[0] == (
            0 if expected == "ABSENT" else 1
        )
        assert len(mappings) == (0 if expected == "ABSENT" else 1)
    if case in _E2_API_CASES:
        _e2_api_case(workspace, case, owner, lease, ready)
        lease.close()
        control.close()
        return
    if case in _E2_WRITER_CASES:
        _e2_writer_case(workspace, case, owner, ready)
        lease.close()
        control.close()
        return
    if case in _E2_DATA_CASES:
        _e2_data_case(workspace, case, owner, lease, scope, ready)
        lease.close()
        control.close()
        return
    if case in _E2_PHASE_CASES:
        _e2_phase_case(workspace, case, owner, lease, scope, ready, authority)
        lease.close()
        control.close()
        return
    if case in _E2_CURRENT_ADMIN_CASES:
        _e2_current_admin_case(workspace, case, owner, lease, ready, scope)
        lease.close()
        control.close()
        return
    if case.startswith("e2-pause-"):
        _e2_install_barrier(native, case.removeprefix("e2-pause-"))
    times = (
        (500000010, 500000010, 500000011)
        if before_name == "SAMPLE1_PUBLISHED"
        else (11, 500000010, 500000010, 500000011)
        if before_name == "BEGIN_PUBLISHED"
        else (10, 11, 500000010, 500000010, 500000011)
    )
    clock = _E2Clock(workspace, times, "e" * 64 if case == "e2-pause-terminal" else "d" * 64, case)
    cancel = _E2Cancellation(workspace)
    provider = _E2Provider(workspace, l0._p0_request(request, ready.preparation))
    try:
        result = e.run_host_store_quiescence_evidence_v2(
            owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
        )
        assert result.allocation.admission_block_epoch == 0
        assert result.final is not None or result.terminal is not None
        if result.terminal is not None:
            abort = l0.p.build_host_store_cutover_outer_abort_v2(
                outer_attempt_id=request.outer_attempt_id,
                outer_request_sha256=request.outer_request_sha256,
                scope_sha256=scope.scope_sha256,
                expected_state="TERMINAL",
                expected_state_sha256=result.terminal.terminal_sha256,
                reason=result.terminal.reason,
            )
            closed = lease.close_outer_attempt(abort=abort)
            assert closed.abort == abort
        expected_ledger = (
            (0, 0, 0, 0, 0)
            if before_name in ("SAMPLE2_PUBLISHED", "ATTESTATION_PUBLISHED", "TERMINAL")
            else (1, 1, 3, 3, 3)
            if before_name == "SAMPLE1_PUBLISHED"
            else (2, 1, 4, 4, 4)
            if before_name == "BEGIN_PUBLISHED"
            else (2, 1, 5, 5, 5)
        )
        actual = (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows)
        assert actual == expected_ledger, (actual, expected_ledger)
        changes = native.total_changes
        assert (
            e.run_host_store_quiescence_evidence_v2(
                owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
            )
            == result
        )
        assert native.total_changes == changes
        assert (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows) == actual
        assert not scope.canonical_db_path.exists()
        print(
            "RESULT "
            + json.dumps(
                {
                    "case": case,
                    "before": before_name,
                    "state": result.state,
                    "epoch": 0,
                    "ledger": actual,
                    "exact_no_dml": True,
                },
                sort_keys=True,
            ),
            flush=True,
        )
    finally:
        sys.setprofile(None)
        lease.close()
        control.close()


def test_e2_actual_normal_runner(tmp_path: Path) -> None:
    """真实SQLite/L0/P0完整链，外部ledger和首次epoch精确。

    Args:
        tmp_path: pytest独占临时目录。
    Returns:
        无。
    Raises:
        AssertionError: child真实结果不符。
    """
    result = l0._child(tmp_path, "e2-normal")
    assert "ATTESTATION_PUBLISHED" in result.stdout


_E2_CUT_STATES: dict[str, str] = {
    "before-lock": "ABSENT",
    "counter-before-commit": "ABSENT",
    "allocation-commit": "EPOCH_ALLOCATED",
    "allocation-return": "EPOCH_ALLOCATED",
    "binding-commit": "REQUEST_BOUND",
    "begin-return": "REQUEST_BOUND",
    "begin-commit": "BEGIN_PUBLISHED",
    "sample1-return": "BEGIN_PUBLISHED",
    "sample1-commit": "SAMPLE1_PUBLISHED",
    "wait-before": "SAMPLE1_PUBLISHED",
    "wait-after": "SAMPLE1_PUBLISHED",
    "sample2-return": "SAMPLE1_PUBLISHED",
    "sample2-commit": "SAMPLE2_PUBLISHED",
    "final-commit": "ATTESTATION_PUBLISHED",
    "terminal": "TERMINAL",
}


def _e2_event(workspace: Path, event: str) -> None:
    """仅写owned合成ledger，不读元数据库或业务文件。

    Args:
        workspace: 独占合成根。
        event: 固定事件标签。
    Returns:
        无。
    Raises:
        OSError: ledger未可靠写入。
    """
    with (workspace / "e2-calls.jsonl").open("a") as output:
        output.write(json.dumps({"event": event}, sort_keys=True) + "\n")
        output.flush()
        os.fsync(output.fileno())


def _e2_pause() -> None:
    """只发native边界事件并阻塞本owned child，不声明durable。

    Args:
        无。
    Returns:
        仅未被kill且stdin有字节时返回。
    Raises:
        OSError: pipe失败。
    """
    print("READY", flush=True)
    os.read(0, 1)


class _ProfileArgument(Protocol):
    """CPython profile原始payload的非空结构接口；不读取或保存其值。"""

    def __repr__(self) -> str:
        """只表达所有本case原生返回值具备的文本接口，observer不调用。

        Args:
            无。
        Returns:
            文本表示。
        Raises:
            Exception: 原值实现自身的失败；本observer不触发。
        """
        ...


def _e2_install_barrier(db: sqlite3.Connection, cut: str) -> None:
    """观察真实SQL/公开return边界；不替换事务或P0函数。

    Args:
        db: child真实L0连接。
        cut: 明确冻结切点。
    Returns:
        无。
    Raises:
        AssertionError: 不支持切点。
    """
    assert cut in _E2_CUT_STATES
    state = {"last": "", "pending": "", "fired": False}
    commits = {
        "allocation-commit": "allocation",
        "binding-commit": "REQUEST_BOUND",
        "begin-commit": "BEGIN_PUBLISHED",
        "sample1-commit": "SAMPLE1_PUBLISHED",
        "sample2-commit": "SAMPLE2_PUBLISHED",
        "final-commit": "ATTESTATION_PUBLISHED",
        "terminal": "TERMINAL",
    }

    def trace(sql: str) -> None:
        """COMMIT trace为执行前，随后BEGIN才证明上次COMMIT已返回。

        Args:
            sql: SQLite实际展开的本child语句，不输出载荷。
        Returns:
            无。
        Raises:
            OSError: 合成pipe失败。
        """
        if state["fired"]:
            return
        if sql == "BEGIN IMMEDIATE":
            if cut == "before-lock" or state["pending"] == commits.get(cut, "__absent__"):
                state["fired"] = True
                _e2_pause()
            state["last"] = ""
            state["pending"] = ""
        elif sql.startswith("INSERT INTO quiescence_attempt_v2"):
            state["last"] = "allocation"
        elif sql.startswith("INSERT INTO quiescence_state_v2"):
            for kind in (
                "REQUEST_BOUND",
                "BEGIN_PUBLISHED",
                "SAMPLE1_PUBLISHED",
                "SAMPLE2_PUBLISHED",
                "ATTESTATION_PUBLISHED",
                "TERMINAL",
            ):
                if "'" + kind + "'" in sql:
                    state["last"] = kind
                    break
        elif sql == "COMMIT":
            if cut == "counter-before-commit" and state["last"] == "allocation":
                state["fired"] = True
                _e2_pause()
            state["pending"] = state["last"]

    def profile(
        frame: FrameType,
        event: str,
        result: _ProfileArgument,
    ) -> None:
        """只匹配真实public code object的return，不消费或改返回结果。

        Args:
            frame: 原实际调用帧。
            event: 原profile事件。
            result: 本回调不使用的有界返回分类。
        Returns:
            无。
        Raises:
            OSError: pipe失败。
        """
        targets = {
            "allocation-return": e.HostStoreQuiescenceEvidenceOwnerV2.allocate_quiescence_epoch_v2.__code__,
            "begin-return": p0.begin_host_store_legacy_writer_quiescence_v1.__code__,
            "sample1-return": p0.capture_host_store_legacy_writer_quiescence_sample1_v1.__code__,
            "sample2-return": p0.resume_host_store_legacy_writer_quiescence_sample2_v1.__code__,
        }
        if not state["fired"] and event == "return" and frame.f_code is targets.get(cut):
            state["fired"] = True
            _e2_pause()

    db.set_trace_callback(trace)
    if cut in ("allocation-return", "begin-return", "sample1-return", "sample2-return"):
        sys.setprofile(profile)


class _E2Clock:
    """合成显式clock，记录原P0真实调用而非真实boot证明。"""

    def __init__(self, workspace: Path, times: tuple[int, ...], epoch: str, case: str) -> None:
        """只绑定固定输入，不进行读取。

        Args:
            workspace: owned ledger根。
            times: 明确的单调值。
            epoch: 明确的合成epoch。
            case: 固定故障场景。
        Returns:
            无。
        Raises:
            无。
        """
        self.workspace, self.times, self.epoch, self.case = workspace, iter(times), epoch, case
        self.epochs = self.nows = self.waits = 0

    def monotonic_epoch_identity_sha256(self) -> str:
        """记录一次实际epoch调用。

        Args:
            无。
        Returns:
            明确合成代。
        Raises:
            OSError: owned ledger失败。
        """
        self.epochs += 1
        _e2_event(self.workspace, "epoch")
        if self.case == "e2-initial-epoch-exception":
            raise RuntimeError("SYNTHETIC_EPOCH")
        if self.case == "e2-initial-epoch-malformed":
            return "malformed"
        for phase, position in _E2_PHASE_POS.items():
            if self.case.startswith("e2-phase-" + phase + "-") and self.epochs == position:
                if self.case.endswith("-exception"):
                    raise RuntimeError("SYNTHETIC_EPOCH")
                if self.case.endswith("-malformed"):
                    return "malformed"
                if self.case.endswith("-change"):
                    return "e" * 64
        return self.epoch

    def now_monotonic_ns(self) -> int:
        """记录一次原P0真实now调用。

        Args:
            无。
        Returns:
            下一明确合成值。
        Raises:
            StopIteration: 多调用即测试失败。
        """
        self.nows += 1
        _e2_event(self.workspace, "now")
        if self.case == "e2-initial-now-exception":
            raise RuntimeError("SYNTHETIC_NOW")
        return next(self.times)

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: p0.HostStoreQuiescenceCancellationV1
    ) -> None:
        """原P0实际wait的前后切点，未声明真实sleep。

        Args:
            target_monotonic_ns: 原等待目标。
            cancellation: 原取消能力。
        Returns:
            无。
        Raises:
            AssertionError: 等待目标被改变。
        """
        assert target_monotonic_ns == 500000010
        self.waits += 1
        _e2_event(self.workspace, "wait-before")
        if self.case == "e2-pause-wait-before":
            _e2_pause()
        _e2_event(self.workspace, "wait-after")
        if self.case == "e2-pause-wait-after":
            _e2_pause()


class _E2Cancellation:
    """明确合成取消能力及调用ledger。"""

    def __init__(self, workspace: Path, case: str = "") -> None:
        """绑定owned ledger。

        Args:
            workspace: 独占根。
            case: 固定合成取消用例。
        Returns:
            无。
        Raises:
            无。
        """
        self.workspace, self.calls, self.case = workspace, 0, case

    def raise_if_cancelled(self) -> None:
        """记录原P0实际cancel检查。

        Args:
            无。
        Returns:
            无。
        Raises:
            OSError: owned ledger失败。
        """
        self.calls += 1
        _e2_event(self.workspace, "cancel")
        if self.case == "e2-initial-cancel":
            raise OfficialLauncherEvidenceError(
                OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="SYNTHETIC_CANCEL"
            )


class _E2Provider:
    """只返回显式合成R0，不扫描真实launcher或账户。"""

    def __init__(self, workspace: Path, request: p0.HostStoreLegacyWriterQuiescenceRequestV1) -> None:
        """保存typed模板。

        Args:
            workspace: 独占根。
            request: 原持久模板。
        Returns:
            无。
        Raises:
            无。
        """
        self.workspace, self.request, self.calls = workspace, request, 0

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: p0.HostStoreQuiescenceCancellationV1
    ) -> OfficialLauncherRegistrySnapshotV1:
        """记录真实provider调用并返回合成snapshot。

        Args:
            deadline_monotonic_ns: 原截止时间。
            cancellation: 原取消能力。
        Returns:
            明确合成R0。
        Raises:
            AssertionError: 截止时间或target边界改变。
        """
        assert deadline_monotonic_ns == self.request.expires_monotonic_ns
        assert all(not Path(str(self.request.db_path) + suffix).exists() for suffix in ("", "-wal", "-shm"))
        self.calls += 1
        _e2_event(self.workspace, "provider")
        return self.request.official_launcher_registry


@pytest.mark.parametrize("cut", tuple(_E2_CUT_STATES))
def test_e2_frozen_restart_cuts(tmp_path: Path, cut: str) -> None:
    """父只收事件、kill/reap后fresh实际lease核原图；保留14切点及双wait。

    Args:
        tmp_path: 独占合成临时目录。
        cut: 冻结切点。
    Returns:
        无。
    Raises:
        AssertionError: native切点或fresh恢复失败。
    """
    l0.test_real_sigkill_cut_and_fresh_process_exact_recovery(tmp_path, "e2-pause-" + cut, "e2-recover-" + cut)


_E2_PHASE_POS = {"post-provider1": 2, "before-wait": 3, "post-wait": 4, "post-provider2": 5}
_E2_PHASE_CASES = tuple(
    "e2-initial-" + case
    for case in (
        "new-low",
        "new-window",
        "new-expiry",
        "new-short",
        "same-expiry",
        "same-rollback",
        "same-short",
        "negative",
        "epoch-exception",
        "epoch-malformed",
        "now-exception",
        "cancel",
    )
) + tuple(
    "e2-phase-" + phase + "-" + mode
    for phase in _E2_PHASE_POS
    for mode in ("change", "exception", "malformed", "expiry")
)


def _e2_phase_case(
    workspace: Path,
    case: str,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    scope: p0.HostStoreMaintenanceScopeV1,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
    authority: p0.HostStorePrivateCreationUmaskAuthorityV1,
) -> None:
    """真实P0原诊断驱动归责或原失败，不直接抛造P0错误。

    Args:
        workspace: owned ledger根。
        case: 明确INITIAL或later输入。
        owner: 真实E2所有者。
        lease: 同一实际L0租约。
        scope: 实际完整范围。
        ready: 实际已持久outer/PREPARED。
        authority: 原真实权限。
    Returns:
        无；断言完整终态、重放和下一代。
    Raises:
        AssertionError: 顺序、ledger或真实状态不符。
    """
    key = e.build_quiescence_attempt_key_v2(
        scope_sha256=scope.scope_sha256, outer_attempt_id=ready.request.outer_attempt_id
    )
    allocation = owner.allocate_quiescence_epoch_v2(
        attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key)
    )
    request = l0._p0_request(ready.request, ready.preparation)
    binding = owner.bind_quiescence_request_v2(
        allocation_sha256=allocation.allocation_sha256,
        canonical_request_bytes=p0.encode_host_store_legacy_writer_quiescence_request_v1(request),
    )
    expires = request.expires_monotonic_ns
    times = [10, 11, 500000010, 500000010, 500000011]
    epoch = "e" * 64 if case.startswith("e2-initial-new-") else "d" * 64
    if case in ("e2-initial-new-low", "e2-initial-same-rollback", "e2-initial-negative"):
        times[0] = 0 if case.endswith("low") else 9 if case.endswith("rollback") else -1
    if case in ("e2-initial-new-expiry", "e2-initial-same-expiry"):
        times[0] = expires
    if case in ("e2-initial-new-short", "e2-initial-same-short"):
        times[0] = expires - 1
    position = 0
    for phase, value in _E2_PHASE_POS.items():
        if case.startswith("e2-phase-" + phase + "-"):
            position = value
            if case.endswith("-expiry"):
                times[value - 1] = expires
    clock = _E2Clock(workspace, tuple(times), epoch, case)
    cancel = _E2Cancellation(workspace, case)
    provider = _E2Provider(workspace, request)
    native = lease._connection()
    changes = native.total_changes
    retained = {
        "e2-initial-same-rollback": "CLOCK_NEGATIVE_INITIAL",
        "e2-initial-same-short": "DEADLINE_BEFORE_START",
        "e2-initial-negative": "CLOCK_NEGATIVE_INITIAL",
        "e2-initial-epoch-exception": "MONOTONIC_EPOCH_IDENTITY_INVALID_INITIAL",
        "e2-initial-epoch-malformed": "MONOTONIC_EPOCH_IDENTITY_INVALID_INITIAL",
        "e2-initial-now-exception": "CLOCK_EXCEPTION_INITIAL",
        "e2-initial-cancel": "CANCEL_BEFORE_START",
    }
    if case in retained:
        with pytest.raises(p0.HostStoreQuiescenceError) as caught:
            e.run_host_store_quiescence_evidence_v2(
                owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
            )
        assert caught.value.detail_code == retained[case]
        state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
        assert state.state == "REQUEST_BOUND" and state.terminal is None and native.total_changes == changes
        expected = (
            (0, 0, 1, 0, 0) if case.endswith("-cancel") else (0, 0, 1, 1, 0) if "-epoch-" in case else (0, 0, 1, 1, 1)
        )
        assert (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows) == expected
        print(
            "RESULT "
            + json.dumps(
                {"case": case, "retained": caught.value.detail_code, "state": state.state, "zero_dml": True},
                sort_keys=True,
            ),
            flush=True,
        )
        return
    result = e.run_host_store_quiescence_evidence_v2(
        owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
    )
    assert result.terminal is not None and result.final is None
    reason = (
        "REQUEST_EXPIRED"
        if case.endswith("-expiry") and not case.startswith("e2-initial-new-")
        else "MONOTONIC_EPOCH_DRIFT"
    )
    assert result.terminal.reason == reason
    if position:
        expected = (
            1 if position < 5 else 2,
            0 if position < 4 else 1,
            position,
            position,
            position if case.endswith("-expiry") else position - 1,
        )
        assert result.terminal.expected_state == ("BEGIN_PUBLISHED" if position == 2 else "SAMPLE1_PUBLISHED")
    else:
        expected = (0, 0, 1, 1, 1)
        assert result.terminal.expected_state == "REQUEST_BOUND"
    assert (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows) == expected
    assert (
        owner.terminalize_quiescence_evidence_v2(
            binding_sha256=binding.binding_sha256,
            reason=result.terminal.reason,
            expected_state=result.terminal.expected_state,
            expected_state_sha256=result.terminal.expected_state_sha256,
        )
        == result.terminal
    )
    abort = l0.p.build_host_store_cutover_outer_abort_v2(
        outer_attempt_id=ready.request.outer_attempt_id,
        outer_request_sha256=ready.request.outer_request_sha256,
        scope_sha256=scope.scope_sha256,
        expected_state="TERMINAL",
        expected_state_sha256=result.terminal.terminal_sha256,
        reason=result.terminal.reason,
    )
    assert lease.close_outer_attempt(abort=abort).abort == abort
    stable_changes = native.total_changes
    assert (
        e.run_host_store_quiescence_evidence_v2(
            owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
        )
        == result
    )
    assert (
        native.total_changes == stable_changes
        and (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows) == expected
    )
    # 明确受控测试入口在审计关闭后走原public移除/发布边界；CLOSE本身没有解除维护权限。
    p0.remove_host_store_maintenance_marker_v1(
        scope=scope, expected_marker_sha256=ready.preparation.marker_sha256, private_creation_umask_authority=authority
    )
    next_request = l0._request(workspace, scope, b"B" * 16)
    lease.create_outer_request(request=next_request)
    p0.publish_host_store_maintenance_marker_v1(
        scope=scope, marker=l0._marker(next_request), private_creation_umask_authority=authority
    )
    next_ready = lease.publish_outer_preparation(preparation=l0._preparation(next_request))
    next_owner = e.HostStoreQuiescenceEvidenceOwnerV2(
        control_lease=lease, maintenance_scope=scope, outer=next_ready, private_creation_umask_authority=authority
    )
    next_key = e.build_quiescence_attempt_key_v2(
        scope_sha256=scope.scope_sha256, outer_attempt_id=next_request.outer_attempt_id
    )
    assert (
        next_owner.allocate_quiescence_epoch_v2(
            attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(next_key)
        ).admission_block_epoch
        == 1
    )
    assert (
        owner.allocate_quiescence_epoch_v2(attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key))
        == allocation
    )
    assert owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256) == result
    print(
        "RESULT "
        + json.dumps(
            {"case": case, "reason": reason, "ledger": expected, "old_exact": True, "next_epoch": 1}, sort_keys=True
        ),
        flush=True,
    )


@pytest.mark.parametrize("case", _E2_PHASE_CASES)
def test_e2_actual_initial_and_later_phase_recovery(tmp_path: Path, case: str) -> None:
    """实际原P0错误、调用ledger、唯一终态及CLOSE后新代。

    Args:
        tmp_path: 独占合成根。
        case: 固定phase输入。
    Returns:
        无。
    Raises:
        AssertionError: child真实终态或失败路径不符。
    """
    assert "RESULT " in l0._child(tmp_path, case).stdout


def _e2_next_bytes(workspace: Path, state: e.HostStoreQuiescenceEvidenceStateV2) -> bytes:
    """独立显式调用真正P0下一步，不经待测runner。

    Args:
        workspace: owned ledger根。
        state: 已持久真实前驱。
    Returns:
        下一public P0原始字节。
    Raises:
        AssertionError: 缺少合法前驱。
        p0.HostStoreQuiescenceError: 原P0拒绝。
    """
    assert state.binding is not None
    request = p0.decode_host_store_legacy_writer_quiescence_request_v1(state.binding.canonical_request_bytes)
    clock = _E2Clock(
        workspace,
        (10,)
        if state.state == "REQUEST_BOUND"
        else (11,)
        if state.state == "BEGIN_PUBLISHED"
        else (500000010, 500000010, 500000011),
        "d" * 64,
        "",
    )
    cancel = _E2Cancellation(workspace)
    provider = _E2Provider(workspace, request)
    if state.state == "REQUEST_BOUND":
        return p0.encode_host_store_legacy_writer_quiescence_begin_v1(
            p0.begin_host_store_legacy_writer_quiescence_v1(request=request, monotonic_clock=clock, cancellation=cancel)
        )
    if state.state == "BEGIN_PUBLISHED":
        assert state.begin is not None
        return p0.encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
            p0.capture_host_store_legacy_writer_quiescence_sample1_v1(
                request=request,
                begin=p0.decode_host_store_legacy_writer_quiescence_begin_v1(state.begin.begin_bytes),
                registry_provider=provider,
                monotonic_clock=clock,
                cancellation=cancel,
            )
        )
    assert state.sample1 is not None
    first = p0.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(state.sample1.continuation_bytes)
    if state.state == "SAMPLE1_PUBLISHED":
        return p0.encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(
            p0.resume_host_store_legacy_writer_quiescence_sample2_v1(
                request=request, sample1=first, registry_provider=provider, monotonic_clock=clock, cancellation=cancel
            )
        )
    assert state.state == "SAMPLE2_PUBLISHED" and state.sample2 is not None
    second = p0.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(state.sample2.continuation_bytes)
    return p0.encode_host_store_legacy_writer_quiescence_v1(
        p0.finalize_host_store_legacy_writer_quiescence_v1(request=request, sample1=first, sample2=second)
    )


def _e2_seed_state(
    workspace: Path, owner: e.HostStoreQuiescenceEvidenceOwnerV2, ready: l0.p.HostStoreCutoverOuterReadyV2, target: str
) -> e.HostStoreQuiescenceEvidenceStateV2:
    """只经实际public存储和P0生成测试前驱，不native伪造正常链。

    Args:
        workspace: owned根。
        owner: 实际所有者。
        ready: durable原外层。
        target: 明确目标状态。
    Returns:
        实际已提交图。
    Raises:
        AssertionError: 状态不能由正常public路径达到。
    """
    key = e.build_quiescence_attempt_key_v2(
        scope_sha256=ready.request.target.scope_sha256, outer_attempt_id=ready.request.outer_attempt_id
    )
    allocation = owner.allocate_quiescence_epoch_v2(
        attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key)
    )
    assert allocation.admission_block_epoch == 0
    request = l0._p0_request(ready.request, ready.preparation)
    binding = owner.bind_quiescence_request_v2(
        allocation_sha256=allocation.allocation_sha256,
        canonical_request_bytes=p0.encode_host_store_legacy_writer_quiescence_request_v1(request),
    )
    state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
    for _ in range(4):
        if state.state == target:
            return state
        payload = _e2_next_bytes(workspace, state)
        if state.state == "REQUEST_BOUND":
            owner.publish_quiescence_begin_v2(binding_sha256=binding.binding_sha256, begin_bytes=payload)
        elif state.state in ("BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED"):
            owner.publish_quiescence_continuation_v2(
                binding_sha256=binding.binding_sha256,
                sample_ordinal=1 if state.state == "BEGIN_PUBLISHED" else 2,
                continuation_bytes=payload,
            )
        elif state.state == "SAMPLE2_PUBLISHED":
            owner.publish_quiescence_attestation_v2(binding_sha256=binding.binding_sha256, readback_bytes=payload)
        else:
            raise AssertionError(state.state)
        state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
    assert state.state == target
    return state


def _e2_snapshot(db: sqlite3.Connection) -> tuple[str, ...]:
    """对同一actual连接全部五表完整行取摘要，非持久性替代证明。

    Args:
        db: 本child实际已获lease的连接。
    Returns:
        五表完整原值摘要。
    Raises:
        sqlite3.Error: 实际SQL失败。
    """
    result = []
    for table in (
        "f0_core_outer_cutover_requests_v2",
        "f0_core_outer_cutover_events_v2",
        "quiescence_scope_counter_v2",
        "quiescence_attempt_v2",
        "quiescence_state_v2",
    ):
        rows = tuple(tuple(row) for row in db.execute("SELECT * FROM " + table + " ORDER BY 1,2"))
        result.append(hashlib.sha256(repr(rows).encode()).hexdigest())
    return tuple(result)


def _e2_resign_p0(raw: _JsonRecord) -> bytes:
    """只用stdlib重算完整P0 continuation，不靠坏hash拒绝。

    Args:
        raw: 待变异完整记录。
    Returns:
        完整重摘要规范字节。
    Raises:
        KeyError: 非continuation输入。
    """
    body = dict(raw)
    body.pop("continuation_sha256")
    raw["continuation_sha256"] = hashlib.sha256(_json(body)).hexdigest()
    return _json(raw)


def _e2_mutate_physical(
    scope: p0.HostStoreMaintenanceScopeV1, ready: l0.p.HostStoreCutoverOuterReadyV2, kind: str
) -> None:
    """仅改变owned合成target或ACTIVE前像，不打开业务SQLite。

    Args:
        scope: 合成实际范围。
        ready: 原持久外层。
        kind: 明确漂移种类。
    Returns:
        无。
    Raises:
        OSError: 合成文件操作失败。
    """
    if kind == "target":
        scope.canonical_db_path.write_bytes(b"synthetic regular target; never SQLite")
    elif kind == "missing":
        scope.marker_path.unlink()
    else:
        other = l0._request(ready.request.target.workspace_root, scope, b"Z" * 16)
        scope.marker_path.write_bytes(p0.encode_host_store_maintenance_marker_v1(l0._marker(other)))


class _E2RacingClock(_E2Clock):
    """原BEGIN读now之后注入一次owned文件竞态，原P0仍真实执行。"""

    def __init__(
        self,
        workspace: Path,
        scope: p0.HostStoreMaintenanceScopeV1,
        ready: l0.p.HostStoreCutoverOuterReadyV2,
        kind: str,
        *,
        times: tuple[int, ...] = (10,),
    ) -> None:
        """绑定本case对象。

        Args:
            workspace: owned根。
            scope: 实际范围。
            ready: 实际外层。
            kind: 合成漂移种类。
            times: 本次发生合成漂移的读数。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(workspace, times, "d" * 64, "")
        self.scope, self.ready, self.kind = scope, ready, kind

    def now_monotonic_ns(self) -> int:
        """先完成原读，再注入准入之后的变化。

        Args:
            无。
        Returns:
            原合成值。
        Raises:
            OSError: 合成文件变化失败。
        """
        value = super().now_monotonic_ns()
        _e2_mutate_physical(self.scope, self.ready, self.kind)
        return value


class _E2RacingProvider(_E2Provider):
    """原provider真实返回边界后的owned竞态，不更改原P0代码。"""

    def __init__(
        self,
        workspace: Path,
        request: p0.HostStoreLegacyWriterQuiescenceRequestV1,
        scope: p0.HostStoreMaintenanceScopeV1,
        ready: l0.p.HostStoreCutoverOuterReadyV2,
        kind: str,
    ) -> None:
        """绑定本case资源。

        Args:
            workspace: owned根。
            request: 原模板。
            scope: 原实际范围。
            ready: 原外层。
            kind: 漂移种类。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(workspace, request)
        self.scope, self.ready, self.kind = scope, ready, kind

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: p0.HostStoreQuiescenceCancellationV1
    ) -> OfficialLauncherRegistrySnapshotV1:
        """先获得合法原样本，再在publish前造成物理变化。

        Args:
            deadline_monotonic_ns: 原截止。
            cancellation: 原取消。
        Returns:
            原合法合成snapshot。
        Raises:
            OSError: 合成漂移失败。
        """
        value = super().build_snapshot_v1(deadline_monotonic_ns=deadline_monotonic_ns, cancellation=cancellation)
        _e2_mutate_physical(self.scope, self.ready, self.kind)
        return value


_E2_DATA_CASES = (
    tuple("e2-s2-" + place + "-" + kind for place in ("new", "history") for kind in ("wait", "registry"))
    + ("e2-counter-exact", "e2-orphan-allocation", "e2-orphan-slot")
    + tuple(
        "e2-" + when + "-" + state + "-" + kind
        for when in ("pre", "race")
        for state in ("REQUEST_BOUND", "BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED")
        for kind in ("target", "missing", "changed")
    )
)


def _e2_data_case(
    workspace: Path,
    case: str,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    scope: p0.HostStoreMaintenanceScopeV1,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
) -> None:
    """重哈希、真实FK孤立、current损坏和物理竞态的实际入口回归。

    Args:
        workspace: owned根。
        case: 明确输入种类。
        owner: 真实E2所有者。
        lease: 同一实际租约。
        scope: 原完整范围。
        ready: 原持久准备。
    Returns:
        无；断言原图/零DML和错误。
    Raises:
        AssertionError: 错误位置或实际状态不符。
    """
    native = lease._connection()
    if case.startswith("e2-s2-"):
        state = _e2_seed_state(workspace, owner, ready, "SAMPLE1_PUBLISHED")
        assert state.binding is not None and state.sample1 is not None
        valid = _e2_next_bytes(workspace, state)
        raw = _load(valid)
        if case.endswith("-wait"):
            target = raw["wait_target_monotonic_ns"]
            assert type(target) is int
            raw["wait_target_monotonic_ns"] = target - 1
        else:
            snapshot = p0.decode_host_store_legacy_writer_quiescence_request_v1(
                state.binding.canonical_request_bytes
            ).official_launcher_registry
            changed = l0.build_official_launcher_registry_snapshot_v1(
                os_family=snapshot.os_family,
                generation=snapshot.generation + 1,
                discovery_source_count=snapshot.discovery_source_count,
                discovery_source_root_sha256=snapshot.discovery_source_root_sha256,
                members=snapshot.members,
            )
            snapshot_wire = encode_official_launcher_registry_snapshot_v1(changed)
            raw["official_launcher_registry"] = _load(snapshot_wire)
            raw["sample2_snapshot_file_sha256"] = hashlib.sha256(snapshot_wire).hexdigest()
        altered = _e2_resign_p0(raw)
        p0.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(altered)
        body: _JsonRecord = {
            "schema_name": "HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2",
            "schema_version": 2,
            "binding_sha256": state.binding.binding_sha256,
            "outer_attempt_id": ready.request.outer_attempt_id.hex(),
            "canonical_request_sha256": state.binding.canonical_request_sha256,
            "admission_block_epoch": 0,
            "sample_ordinal": 2,
            "continuation_schema_name": "HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1",
            "continuation_bytes": _b64(altered),
            "continuation_semantic_sha256": _text(raw["continuation_sha256"]),
            "predecessor_state_sha256": state.sample1.publication_sha256,
            "state": "SAMPLE2_PUBLISHED",
            "publication_sha256": "0" * 64,
        }
        wire = _rehash("sample2", body)
        assert (
            e.encode_host_store_quiescence_evidence_record_v2(e.decode_host_store_quiescence_evidence_record_v2(wire))
            == wire
        )
        if "-history-" in case:
            # 仅离线损坏fixture native INSERT；不是宣称public owner可写坏行。
            native.execute(
                "INSERT INTO quiescence_state_v2 VALUES(?,?,?,?,?,?,?)",
                (
                    state.attempt_key.attempt_key_sha256,
                    "SAMPLE2",
                    "SAMPLE2_PUBLISHED",
                    state.binding.binding_sha256,
                    _text(body["publication_sha256"]),
                    state.sample1.publication_sha256,
                    wire,
                ),
            )
            before = _e2_snapshot(native)
            changes = native.total_changes
            with pytest.raises(p0.HostStoreQuiescenceError):
                owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
            assert _e2_snapshot(native) == before and native.total_changes == changes
        else:
            before = _e2_snapshot(native)
            changes = native.total_changes
            with pytest.raises(p0.HostStoreQuiescenceError):
                owner.publish_quiescence_continuation_v2(
                    binding_sha256=state.binding.binding_sha256, sample_ordinal=2, continuation_bytes=altered
                )
            assert _e2_snapshot(native) == before and native.total_changes == changes
            owner.publish_quiescence_continuation_v2(
                binding_sha256=state.binding.binding_sha256, sample_ordinal=2, continuation_bytes=valid
            )
            actual = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
            owner.publish_quiescence_attestation_v2(
                binding_sha256=state.binding.binding_sha256, readback_bytes=_e2_next_bytes(workspace, actual)
            )
        print(
            "RESULT " + json.dumps({"case": case, "codec_roundtrip": True, "zero_dml_on_reject": True}, sort_keys=True),
            flush=True,
        )
        return
    if case in ("e2-counter-exact", "e2-orphan-allocation", "e2-orphan-slot"):
        selected = None if case == "e2-orphan-allocation" else _e2_seed_state(workspace, owner, ready, "REQUEST_BOUND")
        if case == "e2-counter-exact":
            native.execute(
                "UPDATE quiescence_scope_counter_v2 SET last_epoch=1 WHERE scope_sha256=?", (scope.scope_sha256,)
            )
        else:
            other = e.build_quiescence_attempt_key_v2(scope_sha256=scope.scope_sha256, outer_attempt_id=b"B" * 16)
            epoch = 0 if selected is None else 1
            payload: _JsonRecord = {
                "schema_name": "HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2",
                "schema_version": 2,
                "attempt_key_sha256": other.attempt_key_sha256,
                "scope_sha256": scope.scope_sha256,
                "outer_attempt_id": other.outer_attempt_id.hex(),
                "admission_block_epoch": epoch,
                "predecessor_state_sha256": None,
                "state": "EPOCH_ALLOCATED",
                "allocation_sha256": "0" * 64,
            }
            wire = _rehash("allocation", payload)
            assert (
                type(e.decode_host_store_quiescence_evidence_record_v2(wire)) is e.HostStoreQuiescenceEpochAllocationV2
            )
            native.execute("PRAGMA foreign_keys=OFF")
            if epoch == 0:
                native.execute("INSERT INTO quiescence_scope_counter_v2 VALUES(?,0)", (scope.scope_sha256,))
            else:
                native.execute(
                    "UPDATE quiescence_scope_counter_v2 SET last_epoch=1 WHERE scope_sha256=?", (scope.scope_sha256,)
                )
            native.execute(
                "INSERT INTO quiescence_attempt_v2 VALUES(?,?,?,?,?,?,?)",
                (
                    other.attempt_key_sha256,
                    scope.scope_sha256,
                    other.outer_attempt_id,
                    epoch,
                    e.encode_host_store_quiescence_evidence_record_v2(other),
                    wire,
                    _text(payload["allocation_sha256"]),
                ),
            )
            native.execute("PRAGMA foreign_keys=ON")
            assert native.execute("PRAGMA foreign_key_check").fetchall()
        before = _e2_snapshot(native)
        changes = native.total_changes
        if selected is not None:
            assert selected.binding is not None
            assert (
                owner.allocate_quiescence_epoch_v2(
                    attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(selected.attempt_key)
                )
                == selected.allocation
            )
            assert (
                owner.read_quiescence_evidence_state_v2(attempt_key_sha256=selected.attempt_key.attempt_key_sha256)
                == selected
            )
            assert (
                owner.bind_quiescence_request_v2(
                    allocation_sha256=selected.allocation.allocation_sha256,
                    canonical_request_bytes=selected.binding.canonical_request_bytes,
                )
                == selected.binding
            )
            with pytest.raises((e.HostStoreQuiescenceEvidenceErrorV2, l0.p.HostStoreCutoverOuterErrorV2)) as caught:
                owner.publish_quiescence_begin_v2(
                    binding_sha256=selected.binding.binding_sha256, begin_bytes=_e2_next_bytes(workspace, selected)
                )
            assert caught.value.detail_code == (
                "SCOPE_COUNTER_REGRESSION" if case == "e2-counter-exact" else "CONTEXT_MISMATCH"
            )
        else:
            key = e.build_quiescence_attempt_key_v2(
                scope_sha256=scope.scope_sha256, outer_attempt_id=ready.request.outer_attempt_id
            )
            with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="CONTEXT_MISMATCH"):
                owner.allocate_quiescence_epoch_v2(
                    attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key)
                )
        assert _e2_snapshot(native) == before and native.total_changes == changes
        print(
            "RESULT "
            + json.dumps(
                {"case": case, "old_exact_first": selected is not None, "new_reject_zero_dml": True}, sort_keys=True
            ),
            flush=True,
        )
        return
    pieces = case.split("-")
    when, target, kind = pieces[1:]
    state = _e2_seed_state(workspace, owner, ready, target)
    assert state.binding is not None
    request = p0.decode_host_store_legacy_writer_quiescence_request_v1(state.binding.canonical_request_bytes)
    clock: _E2Clock = _E2Clock(
        workspace,
        (10,)
        if target == "REQUEST_BOUND"
        else (11,)
        if target == "BEGIN_PUBLISHED"
        else (500000010, 500000010, 500000011),
        "d" * 64,
        "",
    )
    provider: _E2Provider = _E2Provider(workspace, request)
    cancel = _E2Cancellation(workspace)
    if when == "pre":
        _e2_mutate_physical(scope, ready, kind)
    elif target == "REQUEST_BOUND":
        clock = _E2RacingClock(workspace, scope, ready, kind)
    else:
        provider = _E2RacingProvider(workspace, request, scope, ready, kind)
    assert owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256) == state
    before = _e2_snapshot(native)
    changes = native.total_changes
    with pytest.raises((l0.p.HostStoreCutoverOuterErrorV2, p0.HostStoreMaintenancePersistenceError)):
        e.run_host_store_quiescence_evidence_v2(
            owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
        )
    assert owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256) == state
    assert _e2_snapshot(native) == before and native.total_changes == changes
    if when == "pre":
        assert (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows) == (0, 0, 0, 0, 0)
    else:
        assert clock.epochs > 0 and clock.nows > 0
    print(
        "RESULT " + json.dumps({"case": case, "pre_external_zero": when == "pre", "zero_dml": True}, sort_keys=True),
        flush=True,
    )


@pytest.mark.parametrize("case", _E2_DATA_CASES)
def test_e2_actual_lineage_current_and_physical_hostiles(tmp_path: Path, case: str) -> None:
    """独立重hash和真实物理/SQL损坏必须在正确边界拒绝。

    Args:
        tmp_path: owned临时根。
        case: 明确hostile输入。
    Returns:
        无。
    Raises:
        AssertionError: 真实结果不符。
    """
    assert "RESULT " in l0._child(tmp_path, case).stdout


_E2_IO_CASES = (
    "commit-before",
    "commit-after",
    "commit-sigint",
    "commit-systemexit",
    "commit-no-autocommit",
    "begin-error",
    "write-error",
    "ack-read-error",
    "ack-mismatch",
    "rollback-error",
    "namespace-error",
    "close-unknown",
    "pending",
    "entry-physical",
    "entry-native-closed",
    "entry-close-unknown",
    "active-physical",
    "active-close-unknown",
)


def _e2_io_child(workspace: Path, case: str) -> None:
    """只在真实底层返回边界注入故障，fresh实际连接判durability。

    Args:
        workspace: owned根。
        case: 固定native故障或fatal后fresh恢复。
    Returns:
        无；输出完整合成事实。
    Raises:
        AssertionError: 实际前驱、清理或ACK结果不符。
    """
    authority = p0.establish_host_store_private_creation_umask_authority_v1()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    (workspace / ".dayu/host").mkdir(mode=0o700, parents=True, exist_ok=True)
    scope = p0.resolve_host_store_maintenance_scope(
        str(workspace / ".dayu/host/dayu_host.db"), filesystem_limits=p0.HOST_STORE_FILESYSTEM_LIMITS_V1
    )
    root = workspace / ".dayu/host-store-v3/quiescence-evidence-v2"
    original_connect, original_sync = sqlite3.connect, os.fsync
    flags = {"armed": False, "fired": False, "native_committed": False, "closed": False, "root_sync": False}
    mode = case.removeprefix("e2-io-")
    ready: l0.p.HostStoreCutoverOuterReadyV2 | None = None
    real_connections: list[sqlite3.Connection] = []
    metadata_path = root / "evidence.sqlite3"
    mode_changed = mode in ("entry-physical", "entry-close-unknown", "active-physical", "active-close-unknown")
    close_unknown = mode in ("close-unknown", "entry-close-unknown", "active-close-unknown")

    def deny(action: int, first: str | None, second: str | None, database: str | None, source: str | None) -> int:
        """真实SQLite授权失败，不伪造cursor或事务结果。

        Args:
            action: 原生动作。
            first: 原生对象名。
            second: 原生补充参数。
            database: 原生数据库名。
            source: 原生触发来源。
        Returns:
            真实allow或deny。
        Raises:
            无。
        """
        if flags["armed"] and not flags["fired"]:
            if mode in ("active-physical", "active-close-unknown") and action == sqlite3.SQLITE_TRANSACTION and first == "BEGIN":
                metadata_path.chmod(0o644)
                flags["fired"] = True
                return sqlite3.SQLITE_OK
            matched = (
                (mode == "begin-error" and action == sqlite3.SQLITE_TRANSACTION and first == "BEGIN")
                or (mode == "write-error" and action == sqlite3.SQLITE_INSERT and first == "quiescence_attempt_v2")
                or (mode == "ack-read-error" and flags["native_committed"] and action == sqlite3.SQLITE_READ)
            )
            if matched:
                flags["fired"] = True
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    class NativeFault(sqlite3.Connection):
        """保留真实native操作，仅控制其已知返回边界。"""

        def commit(self) -> None:
            """真实commit前后可异常、留actual pending或插入额外合法绑定。

            Args:
                无。
            Returns:
                无。
            Raises:
                RuntimeError, KeyboardInterrupt, SystemExit: 明确返回故障。
            """
            if not flags["armed"] or flags["fired"]:
                super().commit()
                return
            if mode in ("commit-before", "close-unknown"):
                flags["fired"] = True
                if mode == "commit-before":
                    assert self.in_transaction
                    raise RuntimeError("OWNED_COMMIT_BEFORE")
            super().commit()
            flags["native_committed"] = True
            if mode == "ack-read-error":
                self.set_authorizer(deny)
            elif mode in ("commit-after", "close-unknown"):
                flags["fired"] = True
                raise RuntimeError("OWNED_COMMIT_AFTER")
            elif mode == "commit-sigint":
                flags["fired"] = True
                l0.signal.raise_signal(l0.signal.SIGINT)
            elif mode == "commit-systemexit":
                flags["fired"] = True
                raise SystemExit(29)
            elif mode == "commit-no-autocommit":
                flags["fired"] = True
                self.execute("BEGIN IMMEDIATE")
            elif mode == "ack-mismatch":
                flags["fired"] = True
                assert ready is not None
                row = self.execute("SELECT attempt_key_sha256,allocation_bytes FROM quiescence_attempt_v2").fetchone()
                raw = row["allocation_bytes"]
                assert type(raw) is bytes
                allocation = e.decode_host_store_quiescence_evidence_record_v2(raw)
                assert type(allocation) is e.HostStoreQuiescenceEpochAllocationV2
                request = l0._p0_request(ready.request, ready.preparation)
                body: _JsonRecord = {
                    "schema_name": "HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2",
                    "schema_version": 2,
                    "allocation_sha256": allocation.allocation_sha256,
                    "outer_attempt_id": ready.request.outer_attempt_id.hex(),
                    "canonical_request_bytes": _b64(p0.encode_host_store_legacy_writer_quiescence_request_v1(request)),
                    "canonical_request_sha256": request.canonical_request_sha256,
                    "admission_block_epoch": 0,
                    "predecessor_state_sha256": allocation.allocation_sha256,
                    "state": "REQUEST_BOUND",
                    "binding_sha256": "0" * 64,
                }
                wire = _rehash("binding", body)
                value = e.decode_host_store_quiescence_evidence_record_v2(wire)
                assert type(value) is e.HostStoreQuiescenceRequestBindingV2
                self.execute(
                    "INSERT INTO quiescence_state_v2 VALUES(?,?,?,?,?,?,?)",
                    (
                        allocation.attempt_key_sha256,
                        "BINDING",
                        "REQUEST_BOUND",
                        value.binding_sha256,
                        value.binding_sha256,
                        allocation.allocation_sha256,
                        wire,
                    ),
                )

        def rollback(self) -> None:
            """真正rollback之后模拟结果未知。

            Args:
                无。
            Returns:
                无。
            Raises:
                RuntimeError: 明确未知返回。
            """
            super().rollback()
            if flags["armed"] and mode == "rollback-error" and not flags["fired"]:
                flags["fired"] = True
                raise RuntimeError("OWNED_ROLLBACK_UNKNOWN")

        def close(self) -> None:
            """先观察poison-before-I/O，再真正close并可抛未知。

            Args:
                无。
            Returns:
                无。
            Raises:
                RuntimeError: close返回未知。
            """
            if flags["armed"]:
                assert control._poisoned and not lease._live_flag
            super().close()
            flags["closed"] = True
            if flags["armed"] and close_unknown:
                raise RuntimeError("OWNED_CLOSE_UNKNOWN")

    def connect(
        database: str | Path,
        *,
        timeout: float = 5.0,
        isolation_level: Literal["DEFERRED", "EXCLUSIVE", "IMMEDIATE"] | None = None,
    ) -> sqlite3.Connection:
        """只为actual metadata使用真实Connection子类。

        Args:
            database: owner固定路径。
            timeout: 原参数。
            isolation_level: 原native参数。
        Returns:
            原生连接。
        Raises:
            sqlite3.Error: 实际打开失败。
        """
        if Path(str(database)) == root / "evidence.sqlite3":
            conn = original_connect(database, timeout=timeout, isolation_level=isolation_level, factory=NativeFault)
            real_connections.append(conn)
            return conn
        return original_connect(database, timeout=timeout, isolation_level=isolation_level)

    def sync(fd: int) -> None:
        """实际root fsync后模拟namespace响应错误，不冒称SQLite VFS失败。

        Args:
            fd: 原实际描述符。
        Returns:
            无。
        Raises:
            OSError: 明确root同步返回故障。
        """
        original_sync(fd)
        if flags["armed"] and mode == "namespace-error" and flags["native_committed"] and fd == control._tree.root_fd:
            flags["root_sync"] = True
            flags["fired"] = True
            raise OSError("OWNED_NAMESPACE_RETURN")

    sqlite3.connect = connect
    os.fsync = sync
    control = l0.p.open_host_store_cutover_control_v2(
        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
    )
    lease = control.acquire_lease()
    read = lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=b"A" * 16)
    outer = read.request if read is not None else l0._request(workspace, scope)
    if read is None:
        lease.create_outer_request(request=outer)
    p0.publish_host_store_maintenance_marker_v1(
        scope=scope, marker=l0._marker(outer), private_creation_umask_authority=authority
    )
    ready = lease.publish_outer_preparation(
        preparation=read.preparation if read is not None and read.preparation is not None else l0._preparation(outer)
    )
    owner = e.HostStoreQuiescenceEvidenceOwnerV2(
        control_lease=lease, maintenance_scope=scope, outer=ready, private_creation_umask_authority=authority
    )
    key = e.build_quiescence_attempt_key_v2(scope_sha256=scope.scope_sha256, outer_attempt_id=outer.outer_attempt_id)
    wire = e.encode_host_store_quiescence_evidence_record_v2(key)
    if mode == "recover-close-unknown":
        result = owner.allocate_quiescence_epoch_v2(attempt_key_bytes=wire)
        assert result.admission_block_epoch == 0
        print("RESULT " + json.dumps({"case": case, "fresh_actual_exact": True, "epoch": 0}), flush=True)
        lease.close()
        control.close()
        return
    db = lease._connection()
    prior = owner.allocate_quiescence_epoch_v2(attempt_key_bytes=wire) if mode.startswith(("entry-", "active-")) else None
    if prior is not None:
        flags["native_committed"] = True
    db.set_authorizer(deny)
    flags["armed"] = True
    try:
        if mode in ("entry-physical", "entry-close-unknown"):
            metadata_path.chmod(0o644)
        elif mode == "entry-native-closed":
            sqlite3.Connection.close(db)
        if mode == "pending":
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO quiescence_scope_counter_v2 VALUES(?,0)", (scope.scope_sha256,))
        with pytest.raises((l0.p.HostStoreCutoverOuterErrorV2, e.HostStoreQuiescenceEvidenceErrorV2)) as caught:
            if mode == "rollback-error":
                with lease._evidence_transaction_v2() as actual:
                    actual.execute("INSERT INTO quiescence_scope_counter_v2 VALUES(?,0)", (scope.scope_sha256,))
                    raise e.HostStoreQuiescenceEvidenceErrorV2(_RECOVERY, detail_code="STATE_ORDER_INVALID")
            else:
                owner.allocate_quiescence_epoch_v2(attempt_key_bytes=wire)
        assert control._poisoned and not lease._live_flag
        expected = {
            "begin-error": "HANDLE_INVALID",
            "write-error": "FORMAT_INVALID",
            "ack-read-error": "ACK_READBACK_MISMATCH",
            "ack-mismatch": "ACK_READBACK_MISMATCH",
            "namespace-error": "NAMESPACE_SYNC_FAILED",
            "pending": "HANDLE_INVALID",
            "close-unknown": "CLOSE_FAILED",
            "entry-close-unknown": "CLOSE_FAILED",
            "entry-physical": "ROOT_INVALID",
            "entry-native-closed": "HANDLE_INVALID",
            "active-physical": "ROOT_INVALID",
            "active-close-unknown": "CLOSE_FAILED",
        }.get(mode, "COMMIT_UNKNOWN")
        assert caught.value.detail_code == expected, (mode, caught.value.detail_code)
        if mode.startswith("active-"):
            assert flags["fired"]
        flags["armed"] = False
        if mode_changed:
            metadata_path.chmod(0o600)
        with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
            owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
        if close_unknown:
            with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                l0.p.open_host_store_cutover_control_v2(
                    workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
                )
        else:
            fresh = l0.p.open_host_store_cutover_control_v2(
                workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
            )
            new = fresh.acquire_lease()
            native = new._connection()
            rows = native.execute("SELECT allocation_bytes FROM quiescence_attempt_v2").fetchall()
            committed = mode in (
                "commit-after",
                "commit-sigint",
                "commit-systemexit",
                "commit-no-autocommit",
                "ack-read-error",
                "ack-mismatch",
                "namespace-error",
                "entry-physical",
                "entry-native-closed",
                "active-physical",
            )
            assert len(rows) == int(committed)
            recovered = e.HostStoreQuiescenceEvidenceOwnerV2(
                control_lease=new, maintenance_scope=scope, outer=ready, private_creation_umask_authority=authority
            )
            exact = recovered.allocate_quiescence_epoch_v2(attempt_key_bytes=wire)
            assert exact.admission_block_epoch == 0
            if prior is not None:
                assert exact == prior
            assert native.execute("SELECT count(*) FROM quiescence_attempt_v2").fetchone()[0] == 1
            new.close()
            fresh.close()
        print(
            "RESULT "
            + json.dumps(
                {
                    "case": case,
                    "detail": caught.value.detail_code,
                    "native_committed": flags["native_committed"],
                    "poison_before_cleanup": True,
                    "fresh_required": True,
                }
            ),
            flush=True,
        )
    finally:
        flags["armed"] = False
        sqlite3.connect, os.fsync = original_connect, original_sync
        if not control._close_uncertain:
            control.close()


@pytest.mark.parametrize("case", _E2_IO_CASES)
def test_e2_actual_native_io_and_uncertainty(tmp_path: Path, case: str) -> None:
    """实际native故障必须先失效，fresh实际图判原key而非换ID。

    Args:
        tmp_path: owned根。
        case: 明确故障。
    Returns:
        无。
    Raises:
        AssertionError: 实际结果不符。
    """
    assert "RESULT " in l0._child(tmp_path, "e2-io-" + case).stdout
    if case in ("close-unknown", "entry-close-unknown", "active-close-unknown"):
        assert "fresh_actual_exact" in l0._child(tmp_path, "e2-io-recover-close-unknown").stdout


_E2_RUNNER_SIGNATURE = "def f(*, owner: HostStoreQuiescenceEvidenceOwnerV2, snapshot_provider: OfficialLauncherRegistrySnapshotProviderV1, monotonic_clock: HostStoreQuiescenceMonotonicClockV1, cancellation: HostStoreQuiescenceCancellationV1) -> HostStoreQuiescenceEvidenceStateV2: pass"
_E2_METHOD_SPECS = {
    "__init__": "def f(self, *, control_lease: HostStoreCutoverControlLeaseV2, maintenance_scope: HostStoreMaintenanceScopeV1, outer: HostStoreCutoverOuterReadyV2, private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1) -> None: pass",
    "allocate_quiescence_epoch_v2": "def f(self, *, attempt_key_bytes: bytes) -> HostStoreQuiescenceEpochAllocationV2: pass",
    "bind_quiescence_request_v2": "def f(self, *, allocation_sha256: str, canonical_request_bytes: bytes) -> HostStoreQuiescenceRequestBindingV2: pass",
    "publish_quiescence_begin_v2": "def f(self, *, binding_sha256: str, begin_bytes: bytes) -> HostStoreQuiescenceBeginPublicationV2: pass",
    "read_quiescence_evidence_state_v2": "def f(self, *, attempt_key_sha256: str) -> HostStoreQuiescenceEvidenceStateV2: pass",
    "publish_quiescence_continuation_v2": "def f(self, *, binding_sha256: str, sample_ordinal: Literal[1,2], continuation_bytes: bytes) -> HostStoreQuiescenceSamplePublicationV2: pass",
    "publish_quiescence_attestation_v2": "def f(self, *, binding_sha256: str, readback_bytes: bytes) -> HostStoreQuiescenceAttestationPublicationV2: pass",
    "terminalize_quiescence_evidence_v2": "def f(self, *, binding_sha256: str, reason: Literal['MONOTONIC_EPOCH_DRIFT','REQUEST_EXPIRED','OPERATOR_ABORT'], expected_state: str, expected_state_sha256: str) -> HostStoreQuiescenceTerminalV2: pass",
    "_admit_quiescence_observation_v2": "def f(self, *, attempt_key_sha256: str, expected_state: Literal['REQUEST_BOUND','BEGIN_PUBLISHED','SAMPLE1_PUBLISHED'], expected_state_sha256: str) -> HostStoreQuiescenceEvidenceStateV2: pass",
}


@pytest.mark.parametrize("method", tuple(_E2_METHOD_SPECS))
@pytest.mark.parametrize("mutation", ("extra", "default", "positional", "vararg", "return"))
def test_e2_independent_signature_mutants(method: str, mutation: str) -> None:
    """对新增完整arguments和return做独立AST poison，不只查参数数量。

    Args:
        method: 精确合同方法。
        mutation: 单项非法签名。
    Returns:
        无。
    Raises:
        AssertionError: oracle没有识别真实变异。
    """
    tree = ast.parse(_SOURCE.read_text())
    owner = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HostStoreQuiescenceEvidenceOwnerV2")
    function = next(n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == method)
    if mutation == "extra":
        function.args.kwonlyargs.append(ast.arg(arg="extra", annotation=ast.Name(id="str")))
        function.args.kw_defaults.append(None)
    elif mutation == "default":
        function.args.kw_defaults[-1] = ast.Constant(value="SYNTHETIC")
    elif mutation == "positional":
        function.args.args.append(function.args.kwonlyargs.pop(0))
        function.args.kw_defaults.pop(0)
    elif mutation == "vararg":
        function.args.vararg = ast.arg(arg="extra", annotation=ast.Name(id="str"))
    else:
        function.returns = ast.Name(id="str")
    assert "owner-signature" in _contract_errors(ast.unparse(ast.fix_missing_locations(tree)))


class _E2DuckLease:
    """同形方法不得被runtime admission调用。"""

    def _evidence_transaction_v2(self) -> AbstractContextManager[sqlite3.Connection]:
        """若被调用就证明能力检查失败。

        Args:
            无。
        Returns:
            不返回。
        Raises:
            AssertionError: 假能力被调用。
        """
        raise AssertionError("DUCK_CAPABILITY_CALLED")


class _E2LeaseSubclass(l0.p.HostStoreCutoverControlLeaseV2):
    """即使拥有真实control引用也不能作为exact L0类入场。"""


_E2_LEASE_CASES = (
    "e2-lease-duck",
    "e2-lease-subclass",
    "e2-lease-forged",
    "e2-lease-uninitialized",
    "e2-lease-closed",
    "e2-lease-fork",
)


def _e2_lease_case(
    case: str,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    scope: p0.HostStoreMaintenanceScopeV1,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
    authority: p0.HostStorePrivateCreationUmaskAuthorityV1,
) -> None:
    """runtime exact/创建capability/PID在动态方法及FD/SQL I/O前拒绝。

    Args:
        case: 明确能力负例。
        owner: 已绑定真实所有者。
        lease: 真实租约。
        scope: 实际范围。
        ready: 实际准备。
        authority: 原真实权限。
    Returns:
        无；断言能力和I/O边界。
    Raises:
        AssertionError: 错误能力触达底层。
    """
    if case == "e2-lease-closed":
        lease.close()
    native = lease._control._db
    calls: list[str] = []
    original_stat, original_fstat, original_open = os.stat, os.fstat, os.open

    def stat_fail(path: str | Path, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> os.stat_result:
        """任何路径观察均是本负例失败。

        Args:
            path: 不允许访问的路径。
            dir_fd: 原参数。
            follow_symlinks: 原参数。
        Returns:
            不返回。
        Raises:
            AssertionError: 触达I/O。
        """
        calls.append("stat")
        raise AssertionError("CAPABILITY_STAT")

    def fstat_fail(fd: int) -> os.stat_result:
        """任何FD观察均失败。

        Args:
            fd: 不允许访问的FD。
        Returns:
            不返回。
        Raises:
            AssertionError: 触达I/O。
        """
        calls.append("fstat")
        raise AssertionError("CAPABILITY_FSTAT")

    def open_fail(path: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """任何文件打开均失败。

        Args:
            path: 不允许访问的路径。
            flags: 原参数。
            mode: 原参数。
            dir_fd: 原参数。
        Returns:
            不返回。
        Raises:
            AssertionError: 触达I/O。
        """
        calls.append("open")
        raise AssertionError("CAPABILITY_OPEN")

    def trace(sql: str) -> None:
        """收集不应发生的实际SQL。

        Args:
            sql: 实际语句。
        Returns:
            无。
        Raises:
            无。
        """
        calls.append("sql")

    if native is not None:
        native.set_trace_callback(trace)
    os.stat, os.fstat, os.open = stat_fail, fstat_fail, open_fail
    try:
        if case == "e2-lease-fork":
            pid = os.fork()
            if pid == 0:
                try:
                    owner.read_quiescence_evidence_state_v2(attempt_key_sha256="a" * 64)
                except l0.p.HostStoreCutoverOuterErrorV2 as error:
                    os._exit(0 if error.detail_code == "PID_INVALID" and not calls else 2)
                os._exit(3)
            waited, status = os.waitpid(pid, 0)
            assert waited == pid and os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
        elif case == "e2-lease-closed":
            with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                owner.read_quiescence_evidence_state_v2(attempt_key_sha256="a" * 64)
        else:
            fake = (
                _E2DuckLease()
                if case == "e2-lease-duck"
                else _E2LeaseSubclass(lease._control)
                if case == "e2-lease-subclass"
                else l0.p.HostStoreCutoverControlLeaseV2(lease._control)
                if case == "e2-lease-forged"
                else l0.p.HostStoreCutoverControlLeaseV2.__new__(l0.p.HostStoreCutoverControlLeaseV2)
            )
            arguments = inspect.signature(e.HostStoreQuiescenceEvidenceOwnerV2).bind(
                control_lease=fake, maintenance_scope=scope, outer=ready, private_creation_umask_authority=authority
            )
            with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                e.HostStoreQuiescenceEvidenceOwnerV2(*arguments.args, **arguments.kwargs)
        assert not calls
    finally:
        os.stat, os.fstat, os.open = original_stat, original_fstat, original_open
        if native is not None:
            native.set_trace_callback(None)
    print("RESULT " + json.dumps({"case": case, "io_zero": True}), flush=True)


@pytest.mark.parametrize("case", _E2_LEASE_CASES)
def test_e2_actual_exact_lease_admission(tmp_path: Path, case: str) -> None:
    """同形/subclass/伪造/closed/fork都先拒绝，真实owner已正常构造。

    Args:
        tmp_path: owned根。
        case: 明确能力场景。
    Returns:
        无。
    Raises:
        AssertionError: child能力检查失效。
    """
    assert "io_zero" in l0._child(tmp_path, case).stdout


def _e2_concurrency_case(
    workspace: Path,
    case: str,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
) -> None:
    """实际holder持完整S1，release后loser核same或different bytes。

    Args:
        workspace: 共享同case owned根。
        case: holder或重放模式。
        owner: 实际所有者。
        lease: 同一实际租约。
        ready: 实际durable准备。
    Returns:
        无。
    Raises:
        AssertionError: exact或conflict不符合原图。
    """
    native = lease._connection()
    changes = native.total_changes
    state = _e2_seed_state(workspace, owner, ready, "SAMPLE1_PUBLISHED")
    assert state.binding is not None and state.begin is not None
    if case == "e2-holder":
        _e2_pause()
    else:
        assert native.total_changes == changes
        if case == "e2-replay-different":
            raw = _load(state.begin.begin_bytes)
            now = raw["now0_monotonic_ns"]
            target = raw["wait_target_monotonic_ns"]
            assert type(now) is int and type(target) is int
            raw["now0_monotonic_ns"] = now + 1
            raw["wait_target_monotonic_ns"] = target + 1
            raw.pop("begin_sha256")
            raw["begin_sha256"] = hashlib.sha256(_json(raw)).hexdigest()
            altered = _json(raw)
            p0.decode_host_store_legacy_writer_quiescence_begin_v1(altered)
            with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2, match="STATE_KEY_CONFLICT"):
                owner.publish_quiescence_begin_v2(binding_sha256=state.binding.binding_sha256, begin_bytes=altered)
        else:
            assert (
                owner.publish_quiescence_begin_v2(
                    binding_sha256=state.binding.binding_sha256, begin_bytes=state.begin.begin_bytes
                )
                == state.begin
            )
        assert owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256) == state
        assert native.total_changes == changes
    print(
        "RESULT " + json.dumps({"case": case, "state": state.state, "epoch": 0, "replayed": case != "e2-holder"}),
        flush=True,
    )


@pytest.mark.parametrize("replay", ("same", "different"))
def test_e2_actual_two_process_exact_after_release(tmp_path: Path, replay: str) -> None:
    """真实第二进程先LEASE_BUSY，确认holder释放后才exact/conflict。

    Args:
        tmp_path: owned共享根。
        replay: 明确同/异字节。
    Returns:
        无。
    Raises:
        AssertionError: 永久锁或重放不成立。
    """
    command, env = l0._child_command(tmp_path, "e2-holder")
    process = l0.subprocess.Popen(
        command,
        stdin=l0.subprocess.PIPE,
        stdout=l0.subprocess.PIPE,
        stderr=l0.subprocess.PIPE,
        cwd=tmp_path,
        env=env,
        text=True,
        close_fds=True,
        start_new_session=True,
    )
    try:
        assert process.stdout is not None and process.stdin is not None
        assert l0.select.select([process.stdout], [], [], 20)[0]
        assert process.stdout.readline().strip() == "READY"
        assert "RESULT busy" in l0._child(tmp_path, "e2-contender-busy").stdout
        process.stdin.write("x")
        process.stdin.flush()
        out, err = process.communicate(timeout=20)
        assert process.wait(timeout=5) == 0 and "RESULT " in out, out + err
        l0._receipt(tmp_path, "e2-holder", command, 0, "READY\n" + out, err)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, l0.signal.SIGKILL)
            process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()
    assert "replayed" in l0._child(tmp_path, "e2-replay-" + replay).stdout


_E2_API_CASES = tuple(
    "e2-api-" + name
    for name in (
        "read-missing",
        "bad-key",
        "record-key",
        "other-key",
        "allocation-missing",
        "request-bad",
        "request-outer",
        "request-epoch",
        "request-divergent",
        "binding-missing",
        "bad-ordinal",
        "begin-epoch",
        "begin-request",
        "begin-bad-wire",
        "sample1-order",
        "final-order",
        "terminal-state",
        "terminal-hash",
        "terminal-malformed-hash",
        "terminal-reason",
        "terminal-exact",
        "terminal-divergent",
        "terminal-final-conflict",
        "final-terminal-conflict",
        "selected-bad-column",
        "selected-bad-kind",
        "selected-rehashed-predecessor",
        "sample1-relative-context",
        "current-double-open",
        "current-false-closed",
        "current-missing-prep",
        "current-false-terminal",
    )
) + ("e2-api-two-scopes", "e2-api-binding-physical-scope", "e2-api-binding-physical-database", "e2-api-hash-inputs")


def _e2_patch_p0(raw: bytes, field: str, value: _JsonValue, self_field: str) -> bytes:
    """独立重hash已知P0记录，不让无效hash屏蔽上下文。

    Args:
        raw: 合法原始字节。
        field: 明确变异字段。
        value: 新合成值。
        self_field: 固定自摘要字段。
    Returns:
        重算完整规范字节。
    Raises:
        AssertionError: 原字段不存在。
    """
    body = _load(raw)
    assert field in body
    body[field] = value
    body.pop(self_field)
    body[self_field] = hashlib.sha256(_json(body)).hexdigest()
    return _json(body)


def _e2_hash_input_case(
    workspace: Path,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
) -> None:
    """核对公共摘要参数的类型和规范格式在事务前失败，原租约仍可继续操作。

    Args:
        workspace: 合成工作区。
        owner: 已绑定的真实证据所有者。
        lease: 现有活动租约。
        ready: 已发布的外层准备记录。
    Returns:
        无。
    Raises:
        AssertionError: 错误分类、SQL 调用或后续读写不符。
    """
    state = _e2_seed_state(workspace, owner, ready, "SAMPLE2_PUBLISHED")
    assert state.binding is not None and state.begin is not None
    assert state.sample1 is not None and state.sample2 is not None
    request = state.binding.canonical_request_bytes
    begin = state.begin.begin_bytes
    sample1 = state.sample1.continuation_bytes
    sample2 = state.sample2.continuation_bytes
    binding_sha = state.binding.binding_sha256
    predecessor = state.sample2.publication_sha256
    final = _e2_next_bytes(workspace, state)
    db = lease._connection()
    statements: list[str] = []
    db.set_trace_callback(statements.append)
    try:
        for malformed in ("F" * 64, "f" * 63, cast(str, ["f" * 64])):
            calls = (
                ("ALLOCATION_NOT_FOUND", lambda: owner.bind_quiescence_request_v2(
                    allocation_sha256=malformed, canonical_request_bytes=request)),
                ("STATE_KEY_CONFLICT", lambda: owner.read_quiescence_evidence_state_v2(
                    attempt_key_sha256=malformed)),
                ("BINDING_KEY_CONFLICT", lambda: owner.publish_quiescence_begin_v2(
                    binding_sha256=malformed, begin_bytes=begin)),
                ("BINDING_KEY_CONFLICT", lambda: owner.publish_quiescence_continuation_v2(
                    binding_sha256=malformed, sample_ordinal=1, continuation_bytes=sample1)),
                ("BINDING_KEY_CONFLICT", lambda: owner.publish_quiescence_continuation_v2(
                    binding_sha256=malformed, sample_ordinal=2, continuation_bytes=sample2)),
                ("BINDING_KEY_CONFLICT", lambda: owner.publish_quiescence_attestation_v2(
                    binding_sha256=malformed, readback_bytes=final)),
                ("BINDING_KEY_CONFLICT", lambda: owner.terminalize_quiescence_evidence_v2(
                    binding_sha256=malformed, reason="OPERATOR_ABORT", expected_state="SAMPLE2_PUBLISHED",
                    expected_state_sha256=predecessor)),
                ("TERMINAL_EXPECTED_HASH_MISMATCH", lambda: owner.terminalize_quiescence_evidence_v2(
                    binding_sha256=binding_sha, reason="OPERATOR_ABORT",
                    expected_state="SAMPLE2_PUBLISHED", expected_state_sha256=malformed)),
            )
            for detail, call in calls:
                with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
                    call()
                assert caught.value.detail_code == detail
        assert statements == []
    finally:
        db.set_trace_callback(None)
    assert not db.in_transaction
    assert lease._connection() is db
    assert owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256) == state
    assert owner.publish_quiescence_attestation_v2(
        binding_sha256=binding_sha, readback_bytes=final
    ).readback_bytes == final
    print("RESULT malformed hashes rejected before SQL; same lease read and publish passed", flush=True)


def _e2_api_case(
    workspace: Path,
    case: str,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
) -> None:
    """实际public入口和完整选中/当前图hostile闭集回归。

    Args:
        workspace: owned根。
        case: 明确API或真实投影损坏。
        owner: 实际所有者。
        lease: 同一真实租约。
        ready: 原durable准备。
    Returns:
        无；assert错误类型/位置/零DML。
    Raises:
        AssertionError: 非预期接受、错误对或原图变化。
    """
    name = case.removeprefix("e2-api-")
    if name == "hash-inputs":
        _e2_hash_input_case(workspace, owner, lease, ready)
        return
    if name.startswith("binding-physical-"):
        _e2_binding_physical_case(workspace, name, owner, lease, ready)
        return
    state = _e2_seed_state(workspace, owner, ready, "REQUEST_BOUND")
    assert state.binding is not None
    binding = state.binding
    final_bytes = b""
    native = lease._connection()
    begin = _e2_next_bytes(workspace, state)
    if name == "two-scopes":
        second = workspace / "second-owned-scope"
        second.mkdir(mode=0o700)
        (second / ".dayu/host").mkdir(mode=0o700, parents=True)
        scope2 = p0.resolve_host_store_maintenance_scope(
            str(second / ".dayu/host/dayu_host.db"), filesystem_limits=p0.HOST_STORE_FILESYSTEM_LIMITS_V1
        )
        authority = lease._control._authority
        control2 = l0.p.open_host_store_cutover_control_v2(
            workspace_root=second, maintenance_scope=scope2, private_creation_umask_authority=authority
        )
        lease2 = control2.acquire_lease()
        request2 = l0._request(second, scope2)
        lease2.create_outer_request(request=request2)
        p0.publish_host_store_maintenance_marker_v1(
            scope=scope2, marker=l0._marker(request2), private_creation_umask_authority=authority
        )
        ready2 = lease2.publish_outer_preparation(preparation=l0._preparation(request2))
        owner2 = e.HostStoreQuiescenceEvidenceOwnerV2(
            control_lease=lease2, maintenance_scope=scope2, outer=ready2, private_creation_umask_authority=authority
        )
        key2 = e.build_quiescence_attempt_key_v2(
            scope_sha256=scope2.scope_sha256, outer_attempt_id=request2.outer_attempt_id
        )
        assert key2.attempt_key_sha256 != state.attempt_key.attempt_key_sha256
        assert lease2._connection() is not native
        assert (
            owner2.allocate_quiescence_epoch_v2(
                attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key2)
            ).admission_block_epoch
            == 0
        )
        before = _e2_snapshot(native)
        changes = native.total_changes
        with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2, match="ATTEMPT_KEY_CONFLICT"):
            owner.allocate_quiescence_epoch_v2(
                attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key2)
            )
        with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2, match="STATE_KEY_CONFLICT"):
            owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key2.attempt_key_sha256)
        with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2, match="STATE_KEY_CONFLICT"):
            owner2.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
        assert _e2_snapshot(native) == before and native.total_changes == changes
        lease2.close()
        control2.close()
        print("RESULT two isolated scopes each epoch0; cross-read/write rejected", flush=True)
        return
    if name in ("terminal-final-conflict", "final-terminal-conflict"):
        full = _e2_seed_state(workspace, owner, ready, "SAMPLE2_PUBLISHED")
        final_bytes = _e2_next_bytes(workspace, full)
        if name == "terminal-final-conflict":
            owner.publish_quiescence_attestation_v2(binding_sha256=binding.binding_sha256, readback_bytes=final_bytes)
        else:
            assert full.sample2 is not None
            owner.terminalize_quiescence_evidence_v2(
                binding_sha256=binding.binding_sha256,
                reason="OPERATOR_ABORT",
                expected_state="SAMPLE2_PUBLISHED",
                expected_state_sha256=full.sample2.publication_sha256,
            )
    if name.startswith("selected-") or name == "sample1-relative-context":
        if name in ("selected-rehashed-predecessor", "sample1-relative-context"):
            state = _e2_seed_state(workspace, owner, ready, "BEGIN_PUBLISHED")
            assert state.begin is not None
            first = _e2_next_bytes(workspace, state)
            body: _JsonRecord = {
                "schema_name": "HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2",
                "schema_version": 2,
                "binding_sha256": binding.binding_sha256,
                "outer_attempt_id": ready.request.outer_attempt_id.hex(),
                "canonical_request_sha256": binding.canonical_request_sha256,
                "admission_block_epoch": 0,
                "sample_ordinal": 1,
                "continuation_schema_name": "HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1",
                "continuation_bytes": _b64(first),
                "continuation_semantic_sha256": p0.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
                    first
                ).continuation_sha256,
                "predecessor_state_sha256": "f" * 64,
                "state": "SAMPLE1_PUBLISHED",
                "publication_sha256": "0" * 64,
            }
            if name == "sample1-relative-context":
                raw = _load(first)
                request = p0.decode_host_store_legacy_writer_quiescence_request_v1(binding.canonical_request_bytes)
                changed = l0.build_official_launcher_registry_snapshot_v1(
                    os_family=request.os_family,
                    generation=request.official_launcher_registry.generation + 1,
                    discovery_source_count=6,
                    discovery_source_root_sha256="c" * 64,
                    members=(),
                )
                snapshot = encode_official_launcher_registry_snapshot_v1(changed)
                raw["official_launcher_registry"] = _load(snapshot)
                raw["sample1_snapshot_file_sha256"] = hashlib.sha256(snapshot).hexdigest()
                first = _e2_resign_p0(raw)
                p0.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(first)
                owner.publish_quiescence_continuation_v2(
                    binding_sha256=binding.binding_sha256, sample_ordinal=1, continuation_bytes=first
                )
                saved = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
                clock = _E2Clock(workspace, (500000010, 500000010, 500000011), "d" * 64, "")
                cancel = _E2Cancellation(workspace)
                provider = _E2Provider(workspace, request)
                before = _e2_snapshot(native)
                changes = native.total_changes
                with pytest.raises(p0.HostStoreQuiescenceError, match="SNAPSHOT1_REQUEST_MISMATCH"):
                    e.run_host_store_quiescence_evidence_v2(
                        owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
                    )
                assert (provider.calls, clock.waits, cancel.calls, clock.epochs, clock.nows) == (0, 0, 0, 0, 0)
                assert (
                    owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
                    == saved
                )
            else:
                wire = _rehash("sample1", body)
                e.decode_host_store_quiescence_evidence_record_v2(wire)
                native.execute(
                    "INSERT INTO quiescence_state_v2 VALUES(?,?,?,?,?,?,?)",
                    (
                        state.attempt_key.attempt_key_sha256,
                        "SAMPLE1",
                        "SAMPLE1_PUBLISHED",
                        binding.binding_sha256,
                        _text(body["publication_sha256"]),
                        "f" * 64,
                        wire,
                    ),
                )
                before = _e2_snapshot(native)
                changes = native.total_changes
                with pytest.raises((e.HostStoreQuiescenceEvidenceErrorV2, l0.p.HostStoreCutoverOuterErrorV2)):
                    owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
        else:
            payload = e.encode_host_store_quiescence_evidence_record_v2(binding)
            if name == "selected-bad-column":
                value = p0.decode_host_store_legacy_writer_quiescence_begin_v1(begin)
                valid_body: _JsonRecord = {
                    "schema_name": "HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2",
                    "schema_version": 2,
                    "binding_sha256": binding.binding_sha256,
                    "outer_attempt_id": ready.request.outer_attempt_id.hex(),
                    "canonical_request_sha256": binding.canonical_request_sha256,
                    "admission_block_epoch": 0,
                    "begin_bytes": _b64(begin),
                    "begin_semantic_sha256": value.begin_sha256,
                    "predecessor_state_sha256": binding.binding_sha256,
                    "state": "BEGIN_PUBLISHED",
                    "publication_sha256": "0" * 64,
                }
                payload = _rehash("begin", valid_body)
                assert (
                    type(e.decode_host_store_quiescence_evidence_record_v2(payload))
                    is e.HostStoreQuiescenceBeginPublicationV2
                )
            native.execute(
                "INSERT INTO quiescence_state_v2 VALUES(?,?,?,?,?,?,?)",
                (
                    state.attempt_key.attempt_key_sha256,
                    "BEGIN",
                    "BEGIN_PUBLISHED",
                    binding.binding_sha256,
                    "f" * 64,
                    binding.binding_sha256,
                    payload,
                ),
            )
            before = _e2_snapshot(native)
            changes = native.total_changes
            with pytest.raises((e.HostStoreQuiescenceEvidenceErrorV2, l0.p.HostStoreCutoverOuterErrorV2)):
                owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
        assert _e2_snapshot(native) == before and native.total_changes == changes
        print("RESULT " + json.dumps({"case": case, "selected_reject_or_next_guard_zero": True}), flush=True)
        return
    if name.startswith("current-"):
        other = l0._request(workspace, owner._scope, b"B" * 16)
        prep = l0._preparation(other)
        wire = l0._wire(other)
        native.execute(
            "INSERT INTO f0_core_outer_cutover_requests_v2 VALUES(?,?,?,?)",
            (other.outer_attempt_id, other.target.scope_sha256, wire, hashlib.sha256(wire).hexdigest()),
        )
        if name != "current-missing-prep":
            native.execute(
                "INSERT INTO f0_core_outer_cutover_events_v2 VALUES(?,?,?,?,?,?)",
                (
                    other.outer_attempt_id,
                    other.target.scope_sha256,
                    "PREPARED",
                    "PREPARED",
                    prep.preparation_sha256,
                    l0._wire(prep),
                ),
            )
        if name in ("current-missing-prep", "current-false-terminal"):
            key = e.build_quiescence_attempt_key_v2(
                scope_sha256=other.target.scope_sha256, outer_attempt_id=other.outer_attempt_id
            )
            allocation_body: _JsonRecord = {
                "schema_name": "HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2",
                "schema_version": 2,
                "attempt_key_sha256": key.attempt_key_sha256,
                "scope_sha256": key.scope_sha256,
                "outer_attempt_id": key.outer_attempt_id.hex(),
                "admission_block_epoch": 1,
                "predecessor_state_sha256": None,
                "state": "EPOCH_ALLOCATED",
                "allocation_sha256": "0" * 64,
            }
            allocation_wire = _rehash("allocation", allocation_body)
            allocation_sha = _text(allocation_body["allocation_sha256"])
            native.execute(
                "UPDATE quiescence_scope_counter_v2 SET last_epoch=1 WHERE scope_sha256=?", (key.scope_sha256,)
            )
            native.execute(
                "INSERT INTO quiescence_attempt_v2 VALUES(?,?,?,?,?,?,?)",
                (
                    key.attempt_key_sha256,
                    key.scope_sha256,
                    key.outer_attempt_id,
                    1,
                    e.encode_host_store_quiescence_evidence_record_v2(key),
                    allocation_wire,
                    allocation_sha,
                ),
            )
        if name in ("current-false-closed", "current-false-terminal"):
            abort = l0.p.build_host_store_cutover_outer_abort_v2(
                outer_attempt_id=other.outer_attempt_id,
                outer_request_sha256=other.outer_request_sha256,
                scope_sha256=other.target.scope_sha256,
                expected_state="TERMINAL" if name == "current-false-terminal" else "PREPARED",
                expected_state_sha256="f" * 64 if name == "current-false-terminal" else prep.preparation_sha256,
                reason="OPERATOR_ABORT",
            )
            native.execute(
                "INSERT INTO f0_core_outer_cutover_events_v2 VALUES(?,?,?,?,?,?)",
                (
                    other.outer_attempt_id,
                    other.target.scope_sha256,
                    "CLOSED",
                    "ABORTED",
                    abort.abort_sha256,
                    l0._wire(abort) if name == "current-false-terminal" else b"not canonical",
                ),
            )
        before = _e2_snapshot(native)
        changes = native.total_changes
        assert owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256) == state
        assert (
            owner.allocate_quiescence_epoch_v2(
                attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(state.attempt_key)
            )
            == state.allocation
        )
        with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2) as caught:
            owner.publish_quiescence_begin_v2(binding_sha256=binding.binding_sha256, begin_bytes=begin)
        assert (
            caught.value.detail_code
            == {
                "current-double-open": "UNFINISHED_SCOPE_ATTEMPT",
                "current-false-closed": "CANONICAL_INVALID",
                "current-missing-prep": "CONTEXT_MISMATCH",
                "current-false-terminal": "CONTEXT_MISMATCH",
            }[name]
        )
        assert _e2_snapshot(native) == before and native.total_changes == changes
        print(
            "RESULT " + json.dumps({"case": case, "current_reject": caught.value.detail_code, "old_exact": True}),
            flush=True,
        )
        return
    if name in ("terminal-exact", "terminal-divergent"):
        terminal = owner.terminalize_quiescence_evidence_v2(
            binding_sha256=binding.binding_sha256,
            reason="OPERATOR_ABORT",
            expected_state="REQUEST_BOUND",
            expected_state_sha256=binding.binding_sha256,
        )
        before = _e2_snapshot(native)
        changes = native.total_changes
        if name == "terminal-exact":
            assert (
                owner.terminalize_quiescence_evidence_v2(
                    binding_sha256=binding.binding_sha256,
                    reason="OPERATOR_ABORT",
                    expected_state="REQUEST_BOUND",
                    expected_state_sha256=binding.binding_sha256,
                )
                == terminal
            )
        else:
            with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2, match="TERMINAL_REASON_CONFLICT"):
                owner.terminalize_quiescence_evidence_v2(
                    binding_sha256=binding.binding_sha256,
                    reason="REQUEST_EXPIRED",
                    expected_state="REQUEST_BOUND",
                    expected_state_sha256=binding.binding_sha256,
                )
    else:
        before = _e2_snapshot(native)
        changes = native.total_changes
        expected = {
            "read-missing": "STATE_KEY_CONFLICT",
            "bad-key": "ATTEMPT_KEY_CODEC_INVALID",
            "record-key": "ATTEMPT_KEY_CODEC_INVALID",
            "other-key": "ATTEMPT_KEY_CONFLICT",
            "allocation-missing": "ALLOCATION_NOT_FOUND",
            "request-bad": "REQUEST_CODEC_INVALID",
            "request-outer": "OUTER_ATTEMPT_ID_MISMATCH",
            "request-epoch": "REQUEST_EPOCH_MISMATCH",
            "request-divergent": "REQUEST_HASH_CONFLICT",
            "binding-missing": "BINDING_KEY_CONFLICT",
            "bad-ordinal": "PUBLIC_TRANSITION_BYTES_INVALID",
            "begin-epoch": "PUBLIC_TRANSITION_BYTES_INVALID",
            "begin-request": "PUBLIC_TRANSITION_BYTES_INVALID",
            "begin-bad-wire": "PUBLIC_TRANSITION_BYTES_INVALID",
            "sample1-order": "STATE_ORDER_INVALID",
            "final-order": "PUBLIC_TRANSITION_BYTES_INVALID",
            "terminal-state": "TERMINAL_EXPECTED_STATE_MISMATCH",
            "terminal-hash": "TERMINAL_EXPECTED_HASH_MISMATCH",
            "terminal-malformed-hash": "TERMINAL_EXPECTED_HASH_MISMATCH",
            "terminal-reason": "TERMINAL_REASON_CONFLICT",
            "terminal-final-conflict": "FINAL_TERMINAL_CONFLICT",
            "final-terminal-conflict": "FINAL_TERMINAL_CONFLICT",
        }[name]
        with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
            if name == "read-missing":
                owner.read_quiescence_evidence_state_v2(attempt_key_sha256="f" * 64)
            elif name in ("bad-key", "record-key", "other-key"):
                value = (
                    b"{}"
                    if name == "bad-key"
                    else e.encode_host_store_quiescence_evidence_record_v2(state.allocation)
                    if name == "record-key"
                    else e.encode_host_store_quiescence_evidence_record_v2(
                        e.build_quiescence_attempt_key_v2(
                            scope_sha256=ready.request.target.scope_sha256, outer_attempt_id=b"B" * 16
                        )
                    )
                )
                owner.allocate_quiescence_epoch_v2(attempt_key_bytes=value)
            elif name in ("allocation-missing", "request-bad", "request-outer", "request-epoch", "request-divergent"):
                payload = (
                    b"{}"
                    if name == "request-bad"
                    else _e2_patch_p0(
                        binding.canonical_request_bytes,
                        "outer_attempt_id",
                        (b"B" * 16).hex(),
                        "canonical_request_sha256",
                    )
                    if name == "request-outer"
                    else _e2_patch_p0(
                        binding.canonical_request_bytes, "admission_block_epoch", 1, "canonical_request_sha256"
                    )
                    if name == "request-epoch"
                    else _e2_patch_p0(
                        binding.canonical_request_bytes, "issued_at_utc_us", 3, "canonical_request_sha256"
                    )
                    if name == "request-divergent"
                    else binding.canonical_request_bytes
                )
                if name != "request-bad":
                    p0.decode_host_store_legacy_writer_quiescence_request_v1(payload)
                owner.bind_quiescence_request_v2(
                    allocation_sha256="f" * 64 if name == "allocation-missing" else state.allocation.allocation_sha256,
                    canonical_request_bytes=payload,
                )
            elif name == "bad-ordinal":
                arguments = inspect.signature(owner.publish_quiescence_continuation_v2).bind(
                    binding_sha256=binding.binding_sha256, sample_ordinal=True, continuation_bytes=b"{}"
                )
                owner.publish_quiescence_continuation_v2(*arguments.args, **arguments.kwargs)
            elif name.startswith("begin-") or name == "binding-missing":
                payload = (
                    b"{}"
                    if name == "begin-bad-wire"
                    else _e2_patch_p0(begin, "monotonic_epoch_identity_sha256", "e" * 64, "begin_sha256")
                    if name == "begin-epoch"
                    else _e2_patch_p0(begin, "canonical_request_sha256", "f" * 64, "begin_sha256")
                    if name == "begin-request"
                    else begin
                )
                owner.publish_quiescence_begin_v2(
                    binding_sha256="f" * 64 if name == "binding-missing" else binding.binding_sha256,
                    begin_bytes=payload,
                )
            elif name == "sample1-order":
                owner.publish_quiescence_continuation_v2(
                    binding_sha256=binding.binding_sha256,
                    sample_ordinal=1,
                    continuation_bytes=p0_cases._fixture_raw("sample1_continuation"),
                )
            elif name == "final-order":
                owner.publish_quiescence_attestation_v2(binding_sha256=binding.binding_sha256, readback_bytes=b"{}")
            elif name == "final-terminal-conflict":
                owner.publish_quiescence_attestation_v2(
                    binding_sha256=binding.binding_sha256, readback_bytes=final_bytes
                )
            else:
                arguments = inspect.signature(owner.terminalize_quiescence_evidence_v2).bind(
                    binding_sha256=binding.binding_sha256,
                    reason="unknown" if name == "terminal-reason" else "OPERATOR_ABORT",
                    expected_state="BEGIN_PUBLISHED" if name == "terminal-state" else "REQUEST_BOUND",
                    expected_state_sha256="malformed"
                    if name == "terminal-malformed-hash"
                    else "f" * 64
                    if name == "terminal-hash"
                    else binding.binding_sha256,
                )
                owner.terminalize_quiescence_evidence_v2(*arguments.args, **arguments.kwargs)
        assert caught.value.detail_code == expected, (name, caught.value.detail_code, expected)
    assert _e2_snapshot(native) == before and native.total_changes == changes
    print("RESULT " + json.dumps({"case": case, "zero_dml": True}), flush=True)


@pytest.mark.parametrize("case", _E2_API_CASES)
def test_e2_actual_closed_api_and_graph_hostiles(tmp_path: Path, case: str) -> None:
    """真实API及已选/当前坏图各守原边界，不靠坏hash负例。

    Args:
        tmp_path: owned根。
        case: 明确负例。
    Returns:
        无。
    Raises:
        AssertionError: 实际行为不符。
    """
    assert "RESULT " in l0._child(tmp_path, case).stdout


_E2_CURRENT_ADMIN_CASES = tuple(
    "e2-current-admin-" + name
    for name in (
        "at-sample2", "before-expiry", "allocation-missing", "partial", "terminal", "counter",
        "marker-missing", "marker-changed", "target-changed", "marker-during-clock",
        "before-sample2", "expired", "other-clock-epoch", "malformed-clock-epoch",
        "clock-epoch-exception", "clock-now-exception", "bool-clock",
    )
)


def _e2_current_admin_case(
    workspace: Path, case: str, owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2, ready: l0.p.HostStoreCutoverOuterReadyV2,
    scope: p0.HostStoreMaintenanceScopeV1,
) -> None:
    """从真实持久图与标记验证当前停写证据，观测 SQL 及目标是否打开。

    Args:
        workspace: 本 case 独占的合成物理根。
        case: 原始阈值或单一真实状态变化。
        owner: 真实 L0 绑定的 E2 owner。
        lease: 同一保持登记的原 L0 租约。
        ready: 真实提交后回读的 PREPARED 聚合。
        scope: 此 case 的实际目标槽位。
    Returns:
        无。输出仅含本 case 的结构化验收事实。
    Raises:
        AssertionError: 状态、时钟、打开边界或 SQL 写入与预期不符。
    """
    name = case.removeprefix("e2-current-admin-")
    native = lease._connection()
    state: e.HostStoreQuiescenceEvidenceStateV2 | None = None
    if name != "allocation-missing":
        target = {"terminal": "REQUEST_BOUND", "partial": "SAMPLE2_PUBLISHED"}.get(name, "ATTESTATION_PUBLISHED")
        state = _e2_seed_state(workspace, owner, ready, target)
    if name == "terminal":
        assert state is not None and state.binding is not None
        owner.terminalize_quiescence_evidence_v2(
            binding_sha256=state.binding.binding_sha256, reason="OPERATOR_ABORT", expected_state="REQUEST_BOUND",
            expected_state_sha256=state.binding.binding_sha256,
        )
    if name == "counter":
        native.execute(
            "UPDATE quiescence_scope_counter_v2 SET last_epoch=last_epoch+1 WHERE scope_sha256=?", (scope.scope_sha256,),
        )
    if name in ("marker-missing", "marker-changed", "target-changed"):
        _e2_mutate_physical(scope, ready, "target" if name == "target-changed" else name.removeprefix("marker-"))
    final = None if state is None else state.final
    sample2 = -1 if final is None else p0.decode_host_store_legacy_writer_quiescence_v1(
        final.readback_bytes,
    ).sample2_monotonic_ns
    expires = ready.preparation.expires_monotonic_ns
    now = {
        "before-expiry": expires - 1, "before-sample2": sample2 - 1, "expired": expires, "bool-clock": True,
    }.get(name, sample2)
    epoch = "e" * 64 if name == "other-clock-epoch" else ready.preparation.monotonic_epoch_identity_sha256
    special_clock = {
        "malformed-clock-epoch": "e2-initial-epoch-malformed",
        "clock-epoch-exception": "e2-initial-epoch-exception",
        "clock-now-exception": "e2-initial-now-exception",
    }.get(name, "")
    clock = (
        _E2RacingClock(workspace, scope, ready, "missing", times=(now,))
        if name == "marker-during-clock" else _E2Clock(workspace, (now,), epoch, special_clock)
    )
    before = _e2_snapshot(native)
    changes = native.total_changes
    statements: list[str] = []
    original_connect = sqlite3.connect
    new_opens = 0

    def probe_connect(
        database: Path | str, *, timeout: float = 5.0,
        isolation_level: Literal["DEFERRED", "EXCLUSIVE", "IMMEDIATE"] | None = "DEFERRED", uri: bool = False,
    ) -> sqlite3.Connection:
        """允许原内存目录基准，拒绝任何新增持久库连接。"""
        nonlocal new_opens
        if database == ":memory:":
            return original_connect(database, timeout=timeout, isolation_level=isolation_level, uri=uri)
        new_opens += 1
        raise AssertionError("current attestation must use the existing metadata connection")

    native.set_trace_callback(statements.append)
    try:
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(sqlite3, "connect", probe_connect)
            if name in ("at-sample2", "before-expiry"):
                assert final is not None
                observed, publication = owner._read_current_admin_attestation_v2(monotonic_clock=clock)
                assert observed == ready and publication == final
            elif name in ("allocation-missing", "partial", "terminal", "counter"):
                detail = {
                    "allocation-missing": "STATE_KEY_CONFLICT", "partial": "STATE_ORDER_INVALID",
                    "terminal": "STATE_ORDER_INVALID", "counter": "SCOPE_COUNTER_REGRESSION",
                }[name]
                with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2, match=detail):
                    owner._read_current_admin_attestation_v2(monotonic_clock=clock)
            elif name in ("marker-missing", "marker-changed", "target-changed", "marker-during-clock"):
                with pytest.raises(l0.p.HostStoreCutoverOuterErrorV2, match="TARGET_IDENTITY_INVALID"):
                    owner._read_current_admin_attestation_v2(monotonic_clock=clock)
            else:
                with pytest.raises(RuntimeError, match="^F0_CORE_QUIESCENCE_ADMIN_CLOCK_INVALID$"):
                    owner._read_current_admin_attestation_v2(monotonic_clock=clock)
    finally:
        native.set_trace_callback(None)
    assert sqlite3.connect is original_connect and new_opens == 0
    assert native is lease._connection() and not native.in_transaction
    assert native.total_changes == changes and _e2_snapshot(native) == before
    assert statements.count("BEGIN IMMEDIATE") == 1
    settlement = "COMMIT" if name in ("at-sample2", "before-expiry") else "ROLLBACK"
    assert [statement for statement in statements if statement in ("COMMIT", "ROLLBACK")] == [settlement]
    assert not any(statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")) for statement in statements)
    assert clock.waits == 0
    if name in ("allocation-missing", "partial", "terminal", "counter", "marker-missing", "marker-changed", "target-changed"):
        assert (clock.epochs, clock.nows) == (0, 0)
    elif name in ("other-clock-epoch", "malformed-clock-epoch", "clock-epoch-exception"):
        assert (clock.epochs, clock.nows) == (1, 0)
    else:
        assert (clock.epochs, clock.nows) == (1, 1)
    print("RESULT " + json.dumps({"case": case, "zero_dml": True, "target_open_count": new_opens}), flush=True)


@pytest.mark.parametrize("case", _E2_CURRENT_ADMIN_CASES)
def test_e2_current_admin_uses_only_held_durable_evidence(tmp_path: Path, case: str) -> None:
    """现时证明必须从同一真实副库读出，并与原准备和时钟对应。

    Args:
        tmp_path: 本 case 合成工作区。
        case: 对应的原读取或单一负例。
    Returns:
        无。
    Raises:
        AssertionError: 原生子进程观察到写入、开库或判定漂移。
    """
    completed = l0._child(tmp_path, case)
    assert '"zero_dml": true, "target_open_count": 0' in completed.stdout


_E2_WRITER_CASES = tuple(
    "e2-writer-" + stage + "-" + role
    for stage in ("sample1", "sample2")
    for role in ("HOST_STORE_SQLITE", "HOST_STORE_WAL", "HOST_STORE_SHM")
)


def _e2_writer_snapshot(
    role: str, os_family: Literal["MACOS", "LINUX"], fd: bool
) -> OfficialLauncherRegistrySnapshotV1:
    """由独立冻结P0合成观察构建PROCESS与同代FD正负snapshot。

    Args:
        role: 三个target FD角色之一。
        os_family: 本case原OS。
        fd: 是否明确加入FD观察。
    Returns:
        经neutral公开codec和builder核验的合成snapshot。
    Raises:
        OfficialLauncherEvidenceError: fixture非法。
    """
    raw = p0_cases._fd_snapshot(role) if fd else p0_cases._snapshot_wire()
    decoded = decode_official_launcher_registry_snapshot_v1(
        json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    )
    return l0.build_official_launcher_registry_snapshot_v1(
        os_family=os_family,
        generation=0,
        discovery_source_count=6,
        discovery_source_root_sha256="c" * 64,
        members=decoded.members,
    )


def _e2_writer_preparation(
    case: str, prep: l0.p.HostStoreCutoverOuterPreparationV2
) -> l0.p.HostStoreCutoverOuterPreparationV2:
    """合成R0明确含PROCESS或writer，完整准备仍由public builder签发。

    Args:
        case: sample1已有FD或sample2新增FD。
        prep: 原完整准备模板。
    Returns:
        typed且自摘要完整的准备。
    Raises:
        l0.p.HostStoreCutoverOuterErrorV2: 新模板不合法。
    """
    role = case.split("-")[-1]
    snapshot = _e2_writer_snapshot(role, prep.official_launcher_registry.os_family, "-sample1-" in case)
    return l0.p.build_host_store_cutover_outer_preparation_v2(
        outer_attempt_id=prep.outer_attempt_id,
        outer_request_sha256=prep.outer_request_sha256,
        marker_sha256=prep.marker_sha256,
        official_launcher_registry=snapshot,
        issued_at_utc_us=prep.issued_at_utc_us,
        expires_at_utc_us=prep.expires_at_utc_us,
        issued_monotonic_ns=prep.issued_monotonic_ns,
        expires_monotonic_ns=prep.expires_monotonic_ns,
        monotonic_epoch_identity_sha256=prep.monotonic_epoch_identity_sha256,
    )


class _E2FdProvider(_E2Provider):
    """第二次真实provider调用才新增同进程同代FD。"""

    def __init__(self, workspace: Path, request: p0.HostStoreLegacyWriterQuiescenceRequestV1, role: str) -> None:
        """绑定明确观察。

        Args:
            workspace: owned根。
            request: 原持久请求。
            role: 明确FD角色。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(workspace, request)
        self.fd_snapshot = _e2_writer_snapshot(role, request.os_family, True)

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: p0.HostStoreQuiescenceCancellationV1
    ) -> OfficialLauncherRegistrySnapshotV1:
        """第一次合法无FD，第二次返回真实typed hostile而非伪造错误。

        Args:
            deadline_monotonic_ns: 原截止。
            cancellation: 原取消能力。
        Returns:
            明确合成原观察或新增FD观察。
        Raises:
            AssertionError: 请求边界错。
        """
        original = super().build_snapshot_v1(deadline_monotonic_ns=deadline_monotonic_ns, cancellation=cancellation)
        return self.fd_snapshot if self.calls == 2 else original


def _e2_writer_case(
    workspace: Path, case: str, owner: e.HostStoreQuiescenceEvidenceOwnerV2, ready: l0.p.HostStoreCutoverOuterReadyV2
) -> None:
    """三FD角色触发原P0 writer或snapshot漂移，runner保持原失败。

    Args:
        workspace: owned根。
        case: 明确FD负例。
        owner: 实际所有者。
        ready: 实际durable准备。
    Returns:
        无。
    Raises:
        AssertionError: 把writer错误归责成epoch/expiry或错误放行。
    """
    state = _e2_seed_state(workspace, owner, ready, "REQUEST_BOUND")
    assert state.binding is not None
    request = p0.decode_host_store_legacy_writer_quiescence_request_v1(state.binding.canonical_request_bytes)
    clock = _E2Clock(workspace, (10, 11, 500000010, 500000010, 500000011), "d" * 64, "")
    cancel = _E2Cancellation(workspace)
    provider: _E2Provider = (
        _E2FdProvider(workspace, request, case.split("-")[-1])
        if "-sample2-" in case
        else _E2Provider(workspace, request)
    )
    with pytest.raises(p0.HostStoreQuiescenceError) as caught:
        e.run_host_store_quiescence_evidence_v2(
            owner=owner, snapshot_provider=provider, monotonic_clock=clock, cancellation=cancel
        )
    saved = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
    if "-sample1-" in case:
        assert (caught.value.code, caught.value.detail_code) == (
            "HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT",
            "WRITER_PRESENT_SAMPLE1",
        )
        assert saved.state == "BEGIN_PUBLISHED" and (
            provider.calls,
            clock.waits,
            cancel.calls,
            clock.epochs,
            clock.nows,
        ) == (1, 0, 2, 2, 2)
    else:
        assert (caught.value.code, caught.value.detail_code) == (
            "HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT",
            "SNAPSHOT2_REQUEST_MISMATCH",
        )
        assert saved.state == "SAMPLE1_PUBLISHED" and (
            provider.calls,
            clock.waits,
            cancel.calls,
            clock.epochs,
            clock.nows,
        ) == (2, 1, 5, 5, 5)
    assert saved.terminal is None and saved.final is None
    print(
        "RESULT "
        + json.dumps(
            {
                "case": case,
                "code": caught.value.code,
                "detail": caught.value.detail_code,
                "state": saved.state,
                "terminal_absent": True,
            }
        ),
        flush=True,
    )


@pytest.mark.parametrize("case", _E2_WRITER_CASES)
def test_e2_actual_fd_hostiles_preserve_p0_errors(tmp_path: Path, case: str) -> None:
    """真实原step检查所有FD角色，不能伪造S2 writer不可达前驱。

    Args:
        tmp_path: owned根。
        case: 明确FD场景。
    Returns:
        无。
    Raises:
        AssertionError: 原P0闭集被改变。
    """
    assert "terminal_absent" in l0._child(tmp_path, case).stdout


@pytest.mark.parametrize(("last", "next_epoch"), ((None, 0), (0, 1), ((1 << 63) - 2, (1 << 63) - 1)))
def test_e2_checked_epoch_arithmetic_without_fabricated_history(last: int | None, next_epoch: int) -> None:
    """验证纯int64数学边界，不把seed MAX当合法public历史。

    Args:
        last: 独立数学输入。
        next_epoch: 正确输出。
    Returns:
        无。
    Raises:
        AssertionError: checked递增错误。
    """
    assert e._next_epoch_v2(last) == next_epoch


@pytest.mark.parametrize(
    ("last", "detail"),
    (((1 << 63) - 1, "SCOPE_COUNTER_OVERFLOW"), (-1, "SCOPE_COUNTER_REGRESSION"), (True, "SCOPE_COUNTER_REGRESSION")),
)
def test_e2_checked_epoch_overflow_and_invalid(last: int, detail: str) -> None:
    """纯防御分支实测，完整历史的public MAX因更早不变量另行披露。

    Args:
        last: 不可递增或非法数学输入。
        detail: 冻结错误细分。
    Returns:
        无。
    Raises:
        AssertionError: 错误边界不符。
    """
    with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
        e._next_epoch_v2(last)
    assert caught.value.detail_code == detail


def _e2_binding_physical_case(
    workspace: Path,
    name: str,
    owner: e.HostStoreQuiescenceEvidenceOwnerV2,
    lease: l0.p.HostStoreCutoverControlLeaseV2,
    ready: l0.p.HostStoreCutoverOuterReadyV2,
) -> None:
    """同次真实resolver区分新绑定身份；旧exact不重施current物理fence。

    Args:
        workspace: owned合成根。
        name: 明确scope或database漂移。
        owner: 真实同源所有者。
        lease: 同一实际租约。
        ready: 原durable准备。
    Returns:
        无；核定原错误、零DML、恢复成功及历史exact。
    Raises:
        AssertionError: 诊断错误或改写已有事实。
        OSError: 合成目录或普通叶操作失败。
    """
    key = e.build_quiescence_attempt_key_v2(
        scope_sha256=ready.request.target.scope_sha256, outer_attempt_id=ready.request.outer_attempt_id
    )
    owner.allocate_quiescence_epoch_v2(attempt_key_bytes=e.encode_host_store_quiescence_evidence_record_v2(key))
    state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
    assert state.state == "EPOCH_ALLOCATED" and state.binding is None
    request = l0._p0_request(ready.request, ready.preparation)
    request_bytes = p0.encode_host_store_legacy_writer_quiescence_request_v1(request)
    native = lease._connection()
    bound: e.HostStoreQuiescenceRequestBindingV2 | None = None
    for existing in (False, True):
        before, changes = _e2_snapshot(native), native.total_changes
        parent = ready.request.target.parent_path
        saved = workspace / "original-target-parent"
        if name.endswith("-scope"):
            parent.rename(saved)
            parent.mkdir(mode=0o700)
        else:
            ready.request.target.db_path.write_bytes(b"synthetic regular leaf; never SQLite")
        try:
            if existing:
                assert bound is not None
                assert (
                    owner.bind_quiescence_request_v2(
                        allocation_sha256=state.allocation.allocation_sha256,
                        canonical_request_bytes=request_bytes,
                    )
                    == bound
                )
            else:
                detail = "REQUEST_SCOPE_MISMATCH" if name.endswith("-scope") else "REQUEST_DATABASE_IDENTITY_MISMATCH"
                with pytest.raises(e.HostStoreQuiescenceEvidenceErrorV2) as caught:
                    owner.bind_quiescence_request_v2(
                        allocation_sha256=state.allocation.allocation_sha256,
                        canonical_request_bytes=request_bytes,
                    )
                assert (caught.value.code, caught.value.detail_code) == (
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID",
                    detail,
                )
            assert _e2_snapshot(native) == before and native.total_changes == changes
        finally:
            if name.endswith("-scope"):
                parent.rmdir()
                saved.rename(parent)
            else:
                ready.request.target.db_path.unlink()
        if not existing:
            bound = owner.bind_quiescence_request_v2(
                allocation_sha256=state.allocation.allocation_sha256, canonical_request_bytes=request_bytes
            )
    print("RESULT " + json.dumps({"case": name, "new_rejected_zero_dml": True, "old_exact": True}), flush=True)
