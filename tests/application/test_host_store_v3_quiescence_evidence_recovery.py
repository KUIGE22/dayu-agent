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
from typing import TypeAlias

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
_EXPORTS = ('HostStoreQuiescenceAttemptKeyV2', 'HostStoreQuiescenceEpochAllocationV2', 'HostStoreQuiescenceRequestBindingV2', 'HostStoreQuiescenceBeginPublicationV2', 'HostStoreQuiescenceSamplePublicationV2', 'HostStoreQuiescenceAttestationPublicationV2', 'HostStoreQuiescenceTerminalV2', 'HostStoreQuiescenceEvidenceStateV2', 'HostStoreQuiescenceEvidenceRecordV2', 'HostStoreQuiescenceEvidenceErrorV2', 'build_quiescence_attempt_key_v2', 'encode_host_store_quiescence_evidence_record_v2', 'decode_host_store_quiescence_evidence_record_v2')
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
    if tuple(public_functions) != _EXPORTS[-3:]:
        errors.append("public-functions")
    if tuple(classes) != _EXPORTS[9:10] + _EXPORTS[:8]:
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
        _EXPORTS[-3]: "def f(*, scope_sha256: str, outer_attempt_id: bytes) -> HostStoreQuiescenceAttemptKeyV2: pass",
        _EXPORTS[-2]: "def f(record: HostStoreQuiescenceEvidenceRecordV2) -> bytes: pass",
        _EXPORTS[-1]: "def f(payload: bytes) -> HostStoreQuiescenceEvidenceRecordV2: pass",
    }
    for name, expected in expected_signatures.items():
        actual_func = public_functions.get(name)
        expected_func = ast.parse(expected).body[0]
        assert isinstance(expected_func, ast.FunctionDef)
        if actual_func is None or ast.dump(actual_func.args) != ast.dump(expected_func.args) or actual_func.returns is None or expected_func.returns is None or ast.dump(actual_func.returns) != ast.dump(expected_func.returns):
            errors.append("public-signature")
    error_class = classes.get("HostStoreQuiescenceEvidenceErrorV2")
    constructors = [] if error_class is None else [node for node in error_class.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"]
    expected_constructor = ast.parse("def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> None: pass").body[0]
    assert isinstance(expected_constructor, ast.FunctionDef)
    if len(constructors) != 1 or ast.dump(constructors[0].args) != ast.dump(expected_constructor.args) or constructors[0].returns is None or expected_constructor.returns is None or ast.dump(constructors[0].returns) != ast.dump(expected_constructor.returns):
        errors.append("error-constructor-signature")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [entry.name for entry in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(module.split(".")[0] not in {"__future__", "base64", "binascii", "hashlib", "re", "struct", "dataclasses", "typing", "dayu"} or (module.startswith("dayu.") and module not in {"dayu.contracts.agent_canonical_json", "dayu.contracts.official_launcher_evidence", "dayu.host.host_store_v3_quiescence"}) for module in modules):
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
