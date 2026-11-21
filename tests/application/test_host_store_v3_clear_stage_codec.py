"""核对会话清理 StageBody 的独立向量和真实 A0 编解码。"""

from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
from json import loads
from pathlib import Path
from subprocess import run
from sys import executable
from typing import TypeAlias

import pytest

from dayu.contracts import host_cancel_serialization as codec
from dayu.packaging.host_store_v3 import receipt_archive as a0

pytestmark = pytest.mark.unit
_FIXTURE = Path(__file__).parents[1] / "fixtures" / "host_store_v3" / "session_clear_stage_bodies_v1"
_Json: TypeAlias = int | str | None | list["_Json"] | dict[str, "_Json"]
_Raw: TypeAlias = int | str | bytes | None | list["_Raw"]
_Atom: TypeAlias = int | str | bytes | None
_Codec = codec.HostStoreSessionClearStageBodyCodecV1
_Error = codec.HostStoreSessionClearStageBodySchemaError


@dataclass(frozen=True, slots=True)
class _Vector:
    """同一个独立 literal 向量的原业务和物理证据。"""

    name: str
    draft: list[_Raw]
    proof: codec.HostStoreSessionClearBusinessProofV1
    body_raw: bytes
    pre_root_sha: bytes
    post_root_sha: bytes
    stage_root_sha: bytes
    result_sha: bytes
    a0_fields: tuple[_Atom, ...]
    receipt_raw: bytes
    receipt_sha: bytes
    archive_evidence: codec.HostStoreSessionClearArchiveEvidenceV1 | None


def _decode_literal(value: _Json) -> _Raw:
    """还原独立 fixture 中标记的原 bstr，保留物理标量。

    Args:
        value: 原 JSON literal。
    Returns:
        原闭合 wire 值。
    Raises:
        AssertionError: 原 fixture 包含未知对象或类型。
    """
    if isinstance(value, dict):
        assert tuple(value) == ("hex",)
        digest = value["hex"]
        assert type(digest) is str
        return bytes.fromhex(digest)
    if isinstance(value, list):
        return [_decode_literal(entry) for entry in value]
    assert value is None or type(value) is int or type(value) is str
    return value


def _scalar(value: _Raw) -> _Atom:
    """将已分配的 fixture 物理值收窄为一个标量。

    Args:
        value: 读取的原完整候选节点。
    Returns:
        确切物理标量。
    Raises:
        AssertionError: 原 literal 形状错误。
    """
    assert not isinstance(value, list)
    return value


def _list(value: _Raw) -> list[_Raw]:
    """收窄 fixture 中确切数组。

    Args:
        value: 读取的原候选节点。
    Returns:
        原 literal 数组。
    Raises:
        AssertionError: 原 literal 形状错误。
    """
    assert isinstance(value, list)
    return value


def _rows(value: _Json) -> tuple[codec.HostStoreSessionClearBusinessRowV1, ...]:
    """以独立原 literal 提供精确物理列。

    Args:
        value: 根成员的原 literal 资料。
    Returns:
        单列 PK 及全列原值。
    Raises:
        AssertionError: 类型、行结构不合法。
    """
    result = []
    for entry in _list(_decode_literal(value)):
        table, key, io = _list(entry)
        assert type(table) is int and type(key) is str
        row = None if io is None else tuple(_scalar(field) for field in _list(io))
        result.append(codec.HostStoreSessionClearBusinessRowV1(table, key, row))
    return tuple(result)


def _str(value: _Json) -> str:
    """收窄 fixture 确切 TEXT。

    Args:
        value: 真实 literal 值。
    Returns:
        原 TEXT。
    Raises:
        AssertionError: 非文本。
    """
    assert type(value) is str
    return value


def _archive(value: _Json) -> codec.HostStoreSessionClearArchiveEvidenceV1 | None:
    """还原 fixture 独立历史来源字面值。

    Args:
        value: 独立历史原 BEGIN、归档原 bytes 和原六字段。
    Returns:
        原结构读证或不适用。
    Raises:
        AssertionError: 历史来源结构错误。
    """
    if value is None:
        return None
    assert isinstance(value, dict)
    request, receipt, digest = (_decode_literal(value[key]) for key in (
        "begin_request_bytes", "historical_receipt_bytes", "historical_receipt_sha256",
    ))
    assert type(request) is bytes and type(receipt) is bytes and type(digest) is bytes
    kind, build, original, generation, lease, fence = _list(_decode_literal(value["historical_authority"]))
    assert type(kind) is str and type(build) is bytes
    assert original is None or type(original) is bytes
    assert generation is None or type(generation) is int
    assert lease is None or type(lease) is bytes
    assert fence is None or type(fence) is int
    archive_id, version, before, after, prior, new, envelope, file_sha = _list(_decode_literal(value["historical_base"]))
    assert type(archive_id) is str and type(version) is int and (before is None or type(before) is str) and type(after) is str
    assert type(prior) is bytes and type(new) is bytes and type(envelope) is bytes and type(file_sha) is bytes
    return codec.HostStoreSessionClearArchiveEvidenceV1(
        request, receipt, digest,
        codec.HostStoreSessionClearHistoricalArchiveAuthorityV1(kind, build, original, generation, lease, fence),
        codec.HostStoreSessionClearHistoricalArchiveBaseV1(archive_id, version, before, after, prior, new, envelope, file_sha),
    )


def _fixtures() -> tuple[_Vector, ...]:
    """从冻结的 JSON 文件读取明确的原独立向量。

    Returns:
        所有有序输入和预期真实 raw bytes。
    Raises:
        AssertionError: 夹具根、字面值或版本错。
        OSError: 实际 fixture 不可读。
    """
    value: _Json = loads(_FIXTURE.with_suffix(".json").read_text(encoding="utf-8"))
    assert isinstance(value, dict) and value["schema_version"] == 1
    entries = value["vectors"]
    assert isinstance(entries, list)
    vectors = []
    for item in entries:
        assert isinstance(item, dict)
        vectors.append(_Vector(
            _str(item["name"]), _list(_decode_literal(item["draft"])),
            codec.HostStoreSessionClearBusinessProofV1(_rows(item["pre_rows"]), _rows(item["post_rows"])),
            b64decode(_str(item["body_cbor_base64"]), validate=True),
            bytes.fromhex(_str(item["pre_root_sha256"])), bytes.fromhex(_str(item["post_root_sha256"])),
            bytes.fromhex(_str(item["stage_root_sha256"])), bytes.fromhex(_str(item["result_sha256"])),
            tuple(_scalar(entry) for entry in _list(_decode_literal(item["a0_fields"]))),
            b64decode(_str(item["a0_cbor_base64"]), validate=True), bytes.fromhex(_str(item["a0_receipt_sha256"])),
            _archive(item.get("archive_evidence")),
        ))
    assert len(vectors) == 15 and len({vector.name for vector in vectors}) == 15
    return tuple(vectors)


_VECTORS = _fixtures()
_BY_NAME = {item.name: item for item in _VECTORS}
_WITH_HISTORICAL_BEGIN = frozenset({"fail_recoverable", "repair_resume", "complete"})


def _native_receipt(vector: _Vector) -> a0.HostStoreOperationReceiptV1:
    """通过原唯一 A0 serializer 验 fixture 的物理 106 列和 wrapper。

    Args:
        vector: 独立 fixture 中的一项。
    Returns:
        从实际原 codec 重新查证的同一条 A0。
    Raises:
        a0.HostStoreOperationReceiptSchemaError: 原物理别名、值或字节失配。
    """
    actual = a0.HostStoreReceiptArchiveSerializerV1.decode_receipt(vector.receipt_raw)
    assert actual.body.fields == vector.a0_fields
    assert bytes.fromhex(actual.receipt_sha256) == vector.receipt_sha
    assert a0.HostStoreReceiptArchiveSerializerV1.encode_receipt(actual) == vector.receipt_raw
    begin = None
    if vector.name in _WITH_HISTORICAL_BEGIN:
        begin = a0.HostStoreReceiptArchiveSerializerV1.decode_receipt(_BY_NAME["history_begin"].receipt_raw)
    values = a0.HostStoreReceiptArchiveSerializerV1.project_physical_row(actual, begin=begin)
    assert len(values) == 106
    read = a0.HostStoreReceiptArchiveSerializerV1.read_physical_row(
        dict(zip(a0.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, values, strict=True)), begin=begin,
    )
    assert read == actual
    return read


@pytest.mark.parametrize("vector", _VECTORS, ids=lambda vector: vector.name)
def test_clear_stage_production_body_and_real_a0_serializer(vector: _Vector) -> None:
    """对每个独立向量逐字核验实际 encode、decode、A0 和原结果。

    Args:
        vector: 本次真实闭合的 synthetic StageBody 向量。
    Returns:
        无。
    Raises:
        AssertionError: 原字节、前后像、固定根或原回执关联漂移。
    """
    receipt = _native_receipt(vector)
    body = _Codec.decode(vector.body_raw)
    draft = body.draft
    assert vector.draft == [
        79, 1, int(draft.operation), draft.session_id, draft.session_incarnation, draft.clear_generation,
        int(draft.stage), draft.stage_version, draft.row_version_after, int(draft.outcome), list(draft.payload),
    ]
    assert _Codec.seal(draft, vector.proof) == body
    assert _Codec.encode(body) == vector.body_raw
    assert tuple(body[1:]) == (vector.pre_root_sha, vector.post_root_sha, vector.stage_root_sha)
    assert _Codec.result_sha256(body) == vector.result_sha
    assert receipt.body.fields[15] == vector.body_raw
    result = _Codec.assemble_result(
        codec.HostStoreSessionClearA0EvidenceV1(receipt.body.fields, vector.receipt_sha), vector.proof,
        archive_evidence=vector.archive_evidence,
    )
    assert result == (body, receipt.body.fields[0], vector.receipt_sha, receipt.body.fields[10], vector.post_root_sha)
    assert len(result) == 5 and result.body is not result


def _reseal(vector: _Vector, fields: list[_Atom]) -> codec.HostStoreSessionClearA0EvidenceV1:
    """用真实外层 A0 serializer 封存一条独立的新证据。

    Args:
        vector: 原对应阶段。
        fields: 此次改变后完整的原 103 字段。
    Returns:
        经过原 A0 验证的 typed 投影。
    Raises:
        a0.HostStoreOperationReceiptSchemaError: 外层 A0 不具备实际原结构。
    """
    actual = a0.HostStoreReceiptArchiveSerializerV1.seal(a0.HostStoreOperationReceiptBodyV1(tuple(fields)))
    raw = a0.HostStoreReceiptArchiveSerializerV1.encode_receipt(actual)
    assert a0.HostStoreReceiptArchiveSerializerV1.decode_receipt(raw) == actual
    assert raw != vector.receipt_raw
    return codec.HostStoreSessionClearA0EvidenceV1(actual.body.fields, bytes.fromhex(actual.receipt_sha256))


def _with_body(vector: _Vector, body: codec.HostStoreSessionClearStageBodyV1) -> list[_Atom]:
    """替换合法 A0 的三个结果域和两个业务根。

    Args:
        vector: 此阶段原 A0 字节向量。
        body: 当前变体原 claims。
    Returns:
        可交给原 A0 serializer 的真实列集合。
    Raises:
        HostStoreSessionClearStageBodySchemaError: Body 自身非法。
    """
    fields = list(vector.a0_fields)
    fields[11:16] = (
        body.pre_business_root_sha256, body.post_business_root_sha256, fields[13], _Codec.result_sha256(body), _Codec.encode(body),
    )
    fields[46] = body.stage_result_root_sha256
    return fields


@pytest.mark.parametrize("failure", ("extra", "outer_reorder", "inner_duplicate", "inner_nonminimal", "float", "tag", "indefinite", "utf8", "root"))
def test_stage_strict_noncanonical_key_and_value_rejection(failure: str) -> None:
    """拒绝外层和嵌套阶段中的非规范语法或独立根破坏。

    Args:
        failure: 精确单独变化的测试输入。
    Returns:
        无。
    Raises:
        AssertionError: 非规范或已损坏的正文被接纳。
    """
    raw = _BY_NAME["history_begin"].body_raw
    marker = raw.index(b"\x0a\xb0\x00")
    if failure == "extra":
        raw = b"\xaf" + raw[1:] + b"\x0e\x00"
    elif failure == "outer_reorder":
        raw = raw[:1] + b"\x01\x01\x00\x18\x4f" + raw[6:]
    elif failure == "inner_duplicate":
        raw = raw[:marker + 2] + b"\x01" + raw[marker + 3:]
    elif failure == "inner_nonminimal":
        raw = raw[:marker + 2] + b"\x18\x00" + raw[marker + 3:]
    elif failure == "float":
        raw = raw[:marker + 3] + b"\xf9\x00\x00" + raw[marker + 4:]
    elif failure == "tag":
        raw = raw[:marker + 3] + b"\xc0" + raw[marker + 3:]
    elif failure == "indefinite":
        raw = raw[:marker + 1] + b"\xbf" + raw[marker + 2:]
    elif failure == "utf8":
        raw = raw.replace("历史—B".encode(), b"\xff" + "历史—B".encode()[1:], 1)
    else:
        raw = raw[:-1] + bytes((raw[-1] ^ 1,))
    with pytest.raises(_Error):
        _Codec.decode(raw)


def test_clear_stage_rejects_bad_inner_even_after_real_a0_reseal() -> None:
    """实际原 A0 结构和摘要合法也不能批准坏语义正文。

    Returns:
        无。
    Raises:
        AssertionError: 不合原内层语法的回执获得了五项结果。
    """
    vector = _BY_NAME["history_begin"]
    fields = list(vector.a0_fields)
    raw = vector.body_raw + b"\x00"
    op = b"SESSION_CLEAR_INTENT_BEGIN_V1"
    fields[14] = sha256(
        b"DAYU_HOST_STORE_CANONICAL_RESULT_V1\0" + len(op).to_bytes(4, "big") + op
        + b"\x00\x00\x00\x01" + len(raw).to_bytes(4, "big") + raw
    ).digest()
    fields[15] = raw
    evidence = _reseal(vector, fields)
    with pytest.raises(_Error):
        _Codec.assemble_result(evidence, vector.proof, archive_evidence=vector.archive_evidence)


@pytest.mark.parametrize(("name", "field", "value"), (
    ("history_begin", 35, b"x" * 32),
    ("connection_dead", 41, b"x" * 32),
    ("recovery_lease", 85, 2222),
    ("session_close_finalize", 67, 777),
    ("archive_worker", 56, b"x" * 32),
    ("sweep", 74, 4),
    ("complete", 24, 1999),
    ("fail_recoverable", 8, b"x" * 32),
    ("repair_resume", 92, b"x" * 32),
    ("aggregate_pending", 80, b"x" * 32),
))
def test_stage_rejects_physically_drifted_resealed_echo(name: str, field: int, value: _Atom) -> None:
    """每个独立漂移原物理字段保留合法外层 A0 时也必须拒绝。

    Args:
        name: 独立原阶段向量。
        field: 要篡改的原 A0 数值位。
        value: 唯一动过的原物理值。
    Returns:
        无。
    Raises:
        AssertionError: 重封后的错误原数据被接受。
    """
    vector = _BY_NAME[name]
    fields = list(vector.a0_fields)
    fields[field] = value
    evidence = _reseal(vector, fields)
    with pytest.raises(_Error):
        _Codec.assemble_result(evidence, vector.proof, archive_evidence=vector.archive_evidence)


def test_sweep_actual_pk_permutation_and_replacement_are_distinct() -> None:
    """同键载荷交换只改前根，新真实 PK 改两根。

    Returns:
        无。
    Raises:
        AssertionError: 使用 session filter、载荷或扫描位置代替物理 PK。
    """
    vector = _BY_NAME["sweep"]
    original = _Codec.decode(vector.body_raw)
    old, new, *rest = vector.proof.before
    assert old.row is not None and new.row is not None
    shuffled = codec.HostStoreSessionClearBusinessProofV1(tuple(reversed(vector.proof.before)), tuple(reversed(vector.proof.after)))
    assert _Codec.seal(original.draft, shuffled) == original
    swapped = vector.proof._replace(before=(
        old._replace(row=(old.primary_key, *new.row[1:])), new._replace(row=(new.primary_key, *old.row[1:])), *rest,
    ))
    after_swap = _Codec.seal(original.draft, swapped)
    assert after_swap.pre_business_root_sha256 != original.pre_business_root_sha256
    assert after_swap.post_business_root_sha256 == original.post_business_root_sha256
    replacement = "新实体主键"
    changed = vector.proof._replace(
        before=(old._replace(primary_key=replacement, row=(replacement, *old.row[1:])), new, *rest),
        after=tuple(row._replace(primary_key=replacement) if row.primary_key == old.primary_key else row for row in vector.proof.after),
    )
    after_replace = _Codec.seal(original.draft, changed)
    assert after_replace.pre_business_root_sha256 != original.pre_business_root_sha256
    assert after_replace.post_business_root_sha256 != original.post_business_root_sha256
    for malformed in (
        vector.proof._replace(after=vector.proof.after[1:]),
        vector.proof._replace(before=(old, old, *rest)),
        vector.proof._replace(before=(old._replace(row=(old.row[0], "wrong-filter", *old.row[2:])), new, *rest)),
    ):
        with pytest.raises(_Error):
            _Codec.seal(original.draft, malformed)


def _replace_column(
    row: codec.HostStoreSessionClearBusinessRowV1, index: int, value: _Atom,
) -> codec.HostStoreSessionClearBusinessRowV1:
    """只修改测试副本的一个原具名位置。

    Args:
        row: 原物理成员。
        index: 实际存储列位置。
        value: 此测试独立变更的原值。
    Returns:
        新的物理测试成员。
    Raises:
        AssertionError: 传入缺席原像。
    """
    assert row.row is not None
    return row._replace(row=(*row.row[:index], value, *row.row[index + 1:]))


@pytest.mark.parametrize(("purpose", "mode", "peer", "authority", "purpose_name", "mode_name", "peer_name", "authority_name"), (
    (3, 2, 2, 3, "INTERACTIVE_NEW_SESSION", "REPLACEMENT_PRESENT_OR_ABSENT", "CLI", "SESSION_REBIND_PURGE"),
    (4, 3, 3, 4, "WECHAT_UNINSTALL", "MAINTENANCE_PRESENT_OR_ABSENT", "WECHAT_SERVICE_MANAGER", "SESSION_UNINSTALL_PURGE"),
))
def test_begin_absence_requires_exact_permitted_mode_and_actual_null_preimage(
    purpose: int, mode: int, peer: int, authority: int, purpose_name: str, mode_name: str, peer_name: str, authority_name: str,
) -> None:
    """许可分支的 absence0 绑定真实 null，并仅形成 tombstone5。

    Args:
        purpose: 原用途编号。
        mode: 原许可模式编号。
        peer: 原角色编号。
        authority: 原 capability 编号。
        purpose_name: 对应物理原值。
        mode_name: 对应物理模式。
        peer_name: 对应物理角色。
        authority_name: 对应物理能力名。
    Returns:
        无。
    Raises:
        AssertionError: 合规墓碑不通，或错误基线获得同样结果。
    """
    vector = _BY_NAME["history_begin"]
    draft = _Codec.decode(vector.body_raw).draft
    assert isinstance(draft.payload, codec.SessionClearBeginPayloadV1)
    payload = draft.payload._replace(
        purpose=purpose, authority_mode=mode, peer_class=peer, capability=authority, state_before=0, state_after=5,
    )
    draft = draft._replace(payload=payload, row_version_after=1)
    original = vector.proof.after[0]
    assert original.row is not None
    fields = list(original.row)
    fields[1:3] = ("__system_clear_intent__", "clear_intent_absent_tombstone")
    fields[8], fields[14:18] = 1, (mode_name, purpose_name, peer_name, authority_name)
    fields[29:34] = ["NOT_REQUIRED", "NOT_REQUIRED", "NOT_REQUIRED", "PENDING", "NOT_REQUIRED"]
    post = original._replace(row=tuple(fields))
    proof = codec.HostStoreSessionClearBusinessProofV1((vector.proof.before[0]._replace(row=None),), (post,))
    body = _Codec.seal(draft, proof)
    a0_fields = _with_body(vector, body)
    a0_fields[27:34] = (mode_name, purpose_name, draft.session_incarnation, 0, 1, peer_name, authority_name)
    assert _Codec.assemble_result(_reseal(vector, a0_fields), proof).body == body
    for invalid, changes in (
        (draft, proof._replace(before=vector.proof.before)),
        (draft, proof._replace(after=(_replace_column(post, 1, "internal"),))),
        (draft._replace(payload=payload._replace(state_after=0)), proof),
        (draft._replace(payload=payload._replace(state_after=3)), proof),
        (draft._replace(payload=payload._replace(authority_mode=1)), proof),
        (draft._replace(payload=payload._replace(purpose=2, authority_mode=1, peer_class=1, capability=2)), proof),
    ):
        with pytest.raises(_Error):
            _Codec.seal(invalid, changes)


@pytest.mark.parametrize("state", (0, 2, 3, 6))
def test_complete_rejects_nonterminal_session_states(state: int) -> None:
    """完成 Body 拒绝 absence 和三种非完成会话状态。

    Args:
        state: 非法完成状态。
    Returns:
        无。
    Raises:
        AssertionError: 原语义状态组合被接受。
    """
    vector = _BY_NAME["complete"]
    draft = _Codec.decode(vector.body_raw).draft
    assert isinstance(draft.payload, codec.SessionClearCompletePayloadV1)
    with pytest.raises(_Error):
        _Codec.seal(draft._replace(payload=draft.payload._replace(final_session_state=state)), vector.proof)


def test_complete_rejects_shape_consistent_wrong_purpose_or_required_root() -> None:
    """即使物理状态和 Body 枚举相等，也需核原用途及实际阶段根。

    Returns:
        无。
    Raises:
        AssertionError: 旧清理用途或后根被其他合法形状替换。
    """
    vector = _BY_NAME["complete"]
    original = _Codec.decode(vector.body_raw).draft
    assert isinstance(original.payload, codec.SessionClearCompletePayloadV1)
    proof = vector.proof._replace(after=(_replace_column(vector.proof.after[0], 2, "closed"),))
    with pytest.raises(_Error):
        _Codec.seal(original._replace(payload=original.payload._replace(final_session_state=4)), proof)
    with pytest.raises(_Error):
        _Codec.seal(original._replace(payload=original.payload._replace(archive_root_sha256=None)), vector.proof)


@pytest.mark.parametrize(("action", "old_expiry", "valid"), ((2, 1000, True), (3, 1000, True), (2, 1001, False), (3, 1001, False)))
def test_recover_checks_original_prior_lease_and_commit_time(action: int, old_expiry: int, valid: bool) -> None:
    """RENEW/STEAL 必须有合法实际旧租约，并按同一提交时钟分类。

    Args:
        action: 当前合成恢复动作。
        old_expiry: 原持久租约恰当边界。
        valid: 此次原组合是否应当成立。
    Returns:
        无。
    Raises:
        AssertionError: 错动作、错原 fence 或边界通过。
    """
    vector = _BY_NAME["recovery_lease"]
    original = _Codec.decode(vector.body_raw).draft
    assert isinstance(original.payload, codec.SessionClearRecoveryLeasePayloadV1)
    with pytest.raises(_Error):
        _Codec.seal(original._replace(payload=original.payload._replace(action=action)), vector.proof)
    new = original.payload._replace(action=action, fence=2, prior_fence=1)
    draft = original._replace(stage_version=2, payload=new)
    before, after = vector.proof.before[0], vector.proof.after[0]
    assert before.row is not None
    old = (*before.row[:52], b"L" * 16, 1, new.owner_build_sha256.hex(), old_expiry, *before.row[56:])
    proof = vector.proof._replace(before=(before._replace(row=old),), after=(_replace_column(after, 53, 2),))
    body = _Codec.seal(draft, proof)
    fields = _with_body(vector, body)
    fields[45] = fields[83] = 2
    evidence = _reseal(vector, fields)
    if valid:
        assert _Codec.assemble_result(evidence, proof).body == body
    else:
        with pytest.raises(_Error):
            _Codec.assemble_result(evidence, proof)


def test_member_and_terminal_original_shapes_reject_undefined_codes_and_noncanonical_keys() -> None:
    """私有必要 shape 校验保持原 u64 最大值及 49 字节 proof。

    Returns:
        无。
    Raises:
        AssertionError: 原结构、字节限额、排序或发生别名。
    """
    maximum = (1 << 64) - 1
    raw = codec._encode_active_members_v1((codec._ActiveMemberV1(2, "000-" + "r" * 252, maximum),))
    assert len(raw) == 296 and codec._decode_active_members_v1(raw)[0].run_version == maximum
    a, b = codec._ActiveMemberV1(1, "X", 1), codec._ActiveMemberV1(3, "Y", 2)
    for invalid in ((b, a), (a, a), (a._replace(state=4),)):
        with pytest.raises(_Error):
            codec._encode_active_members_v1(invalid)
    terminal = codec._TerminalProofV1(b"\x00\x01", 9, maximum, b"t" * 32, 2)
    raw_proof = codec._encode_terminal_proof_v1(terminal)
    assert len(raw_proof) == 49 and codec._decode_terminal_proof_v1(raw_proof) == terminal
    for invalid_proof in (terminal._replace(terminal_state=3), terminal._replace(disposition=0), terminal._replace(member_ordinal_be16=b"\x00\x00")):
        with pytest.raises(_Error):
            codec._encode_terminal_proof_v1(invalid_proof)
    with pytest.raises(_Error):
        codec._decode_terminal_proof_v1(raw_proof + b"\x00")


@pytest.mark.parametrize("before_only", (False, True))
def test_complete_refuses_a0_reseal_removing_required_replay(before_only: bool) -> None:
    """历史清理不得把必需 REPLAY 改成 NOT_REQUIRED 再自封回执。

    Args:
        before_only: 只破坏前像时完整正确的后像和原 payload 仍保留。
    Returns:
        无。
    Raises:
        AssertionError: 自洽但错误的原目的 stage mask 获得结果。
    """
    vector = _BY_NAME["complete"]
    draft = _Codec.decode(vector.body_raw).draft
    assert isinstance(draft.payload, codec.SessionClearCompletePayloadV1)
    state = "PENDING" if before_only else "NOT_REQUIRED"
    before = tuple(_replace_column(_replace_column(row, 33, state), 51, None) for row in vector.proof.before)
    after = vector.proof.after
    if not before_only:
        draft = draft._replace(payload=draft.payload._replace(replay_root_sha256=None))
        after = tuple(_replace_column(_replace_column(row, 33, "NOT_REQUIRED"), 51, None) for row in after)
    pre, post = codec._business_root(before), codec._business_root(after)
    body = codec.HostStoreSessionClearStageBodyV1(draft, pre, post, codec._stage_root(codec._draft_prefix(draft), pre, post))
    evidence = _reseal(vector, _with_body(vector, body))
    with pytest.raises(_Error):
        _Codec.assemble_result(evidence, codec.HostStoreSessionClearBusinessProofV1(before, after))


@pytest.mark.parametrize(("state_index", "root_index"), ((31, 43), (32, 50)))
def test_replay_refuses_a0_reseal_before_required_archive_and_sweep(state_index: int, root_index: int) -> None:
    """物理先行 ARCHIVE 或 SWEEP 仍待处理时，后像和重封 A0 也不能证明 REPLAY。

    Args:
        state_index: 唯一破坏的先行阶段列。
        root_index: 同一前置阶段的当前原根列。
    Returns:
        无。
    Raises:
        AssertionError: 同一物理前像的原阶段越级。
    """
    vector = _BY_NAME["replay"]
    original = _Codec.decode(vector.body_raw)
    before = tuple(_replace_column(_replace_column(row, state_index, "PENDING"), root_index, None) for row in vector.proof.before)
    pre = codec._business_root(before)
    root = codec._stage_root(codec._draft_prefix(original.draft), pre, original.post_business_root_sha256)
    body = original._replace(pre_business_root_sha256=pre, stage_result_root_sha256=root)
    evidence = _reseal(vector, _with_body(vector, body))
    with pytest.raises(_Error):
        _Codec.assemble_result(evidence, vector.proof._replace(before=before))


def test_archive_needs_independent_history_and_rejects_consistently_resealed_history_splice() -> None:
    """实际原 A0 重封也不能替代独立的原 BEGIN 与历史归档三重锚。

    Returns:
        无。
    Raises:
        AssertionError: 缺少原证据、跨历史 authority 或重封拼接仍返回成功。
    """
    vector = _BY_NAME["archive_worker"]
    witness = vector.archive_evidence
    assert witness is not None and witness.begin_request_bytes == _BY_NAME["history_begin"].a0_fields[7]
    receipt = _native_receipt(vector)
    evidence = codec.HostStoreSessionClearA0EvidenceV1(receipt.body.fields, vector.receipt_sha)
    with pytest.raises(_Error):
        _Codec.assemble_result(evidence, vector.proof)
    body = _Codec.decode(vector.body_raw)
    value = body.draft.payload
    assert isinstance(value, codec.SessionClearArchivePayloadV1)
    assert (witness.historical_authority.kind, value.current_authority) == ("ORIGINAL_ONLINE_CALLER", 2)
    wrong = value._replace(
        historical_receipt_bytes=b"\xf6", historical_receipt_sha256=bytes(32), canonical_begin_request_sha256=bytes(32),
    )
    candidate = _Codec.seal(body.draft._replace(payload=wrong), vector.proof)
    rehashed = _reseal(vector, _with_body(vector, candidate))
    assert _Codec.decode(_Codec.encode(candidate)) == candidate
    with pytest.raises(_Error):
        _Codec.assemble_result(rehashed, vector.proof, archive_evidence=witness)
    edited = list(vector.a0_fields)
    edited[59] = b"x" * 32
    with pytest.raises(_Error):
        _Codec.assemble_result(_reseal(vector, edited), vector.proof, archive_evidence=witness)
    wrong_revision = "0" * 32
    revised = vector.proof._replace(after=(_replace_column(vector.proof.after[0], 47, wrong_revision),))
    coherent = _Codec.seal(body.draft._replace(payload=value._replace(revision_after=wrong_revision)), revised)
    fields = _with_body(vector, coherent)
    fields[53] = wrong_revision
    with pytest.raises(_Error):
        _Codec.assemble_result(_reseal(vector, fields), revised, archive_evidence=witness)


_INDEPENDENT_PROGRAM = r"""
from base64 import b64decode
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from sys import argv

def integer(kind, value):
    if value < 24:
        return bytes([32 * kind + value])
    for exponent in range(4):
        size = 2 ** exponent
        if value < 256 ** size:
            return bytes([32 * kind + 24 + exponent]) + value.to_bytes(size, 'big')
    raise AssertionError('integer overflow')

def pack(value):
    if value is None:
        return bytes([246])
    if type(value) is int:
        return integer(0, value) if value >= 0 else integer(1, -(value+1))
    if type(value) is list:
        return integer(4, len(value)) + b''.join(pack(item) for item in value)
    if type(value) is tuple:
        return integer(5, len(value)) + b''.join(integer(0, i) + pack(item) for i, item in enumerate(value))
    if type(value) is str:
        raw = value.encode('utf-8')
        return integer(3, len(raw)) + raw
    if type(value) is bytes:
        return integer(2, len(value)) + value
    raise AssertionError('not a wire value')

def restore(value):
    if type(value) is dict:
        assert tuple(value) == ('hex',)
        return bytes.fromhex(value['hex'])
    return list(map(restore, value)) if type(value) is list else value

def frame(data, width=4):
    return len(data).to_bytes(width, 'big') + data

def rooted(rows):
    observed = [(table, pack([key]), pack(row)) for table, key, row in rows]
    assert len({(table, key) for table, key, _ in observed}) == len(rows)
    digest = sha256(b'DAYU_HOST_STORE_BUSINESS_ROOT_V1\0' + len(rows).to_bytes(4, 'big'))
    for table, key, row in sorted(observed):
        digest.update(frame(bytes([table]) + frame(key) + frame(row)))
    return digest.digest()

def canonical(value):
    return dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')).encode('utf-8')

path = Path(argv[1])
doc = loads(path.with_suffix('.json').read_bytes())
assert doc['schema_version'] == 1 and len(doc['vectors']) == 15
begin = next(item for item in doc['vectors'] if item['name'] == 'history_begin')
begin_request = restore(begin['a0_fields'][7])
stream = []
for vector in doc['vectors']:
    values = restore(vector['draft'])
    values[10] = tuple(values[10])
    pre = rooted(restore(vector['pre_rows']))
    post = rooted(restore(vector['post_rows']))
    stage = sha256(b'DAYU_SESSION_CLEAR_STAGE_RESULT_V1\0' + frame(pack(tuple(values))) + pre + post).digest()
    expected = pack((*values, pre, post, stage))
    fields = restore(vector['a0_fields'])
    result = sha256(
        b'DAYU_HOST_STORE_CANONICAL_RESULT_V1\0' + frame(fields[3].encode('ascii')) + (1).to_bytes(4,'big') + frame(expected)
    ).digest()
    assert fields[11:16] == [pre, post, fields[13], result, expected] and fields[46] == stage
    assert [vector[k] for k in ('pre_root_sha256', 'post_root_sha256', 'stage_root_sha256', 'result_sha256')] == [
        pre.hex(), post.hex(), stage.hex(), result.hex()]
    serialized = pack(tuple(fields))
    receipt = sha256(b'DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1\0' + frame(serialized,8)).digest()
    assert receipt.hex() == vector['a0_receipt_sha256']
    assert b64decode(vector['a0_cbor_base64'],validate=True) == pack((tuple(fields), receipt))
    assert expected == b64decode(vector['body_cbor_base64'],validate=True)
    if vector['name'] == 'archive_worker':
        proof = vector['archive_evidence']
        assert begin_request == restore(proof['begin_request_bytes'])
        assert values[10][16] == sha256(begin_request).digest()
        assert values[10][8:10] == tuple(restore(proof[k]) for k in ('historical_receipt_bytes','historical_receipt_sha256'))
        assert fields[58:64] == restore(proof['historical_authority'])
        assert fields[50:58] == restore(proof['historical_base']) == list(values[10][:8])
        prior = restore(proof['prior_archive_payload_bytes'])
        final = restore(proof['historical_final_file_bytes'])
        pre_archive, archived_file = loads(prior), loads(final)
        assert canonical(pre_archive) == prior and canonical(archived_file) + b'\n' == final
        assert tuple(archived_file) == ('archive_payload','history_clear_receipt_v1')
        payload, history = archived_file['archive_payload'], archived_file['history_clear_receipt_v1']
        assert set(payload) == {'schema','session_id','revision','created_at','updated_at','runtime_transcript','history_archive'}
        assert tuple(history) == (
            'clear_generation','envelope_sha256','expected_request_sha256','historical_mutation_authority','mutation_id',
            'mutation_version','new_payload_semantic_root_sha256','prior_payload_semantic_root_sha256','purpose',
            'revision_after','revision_before','schema_name','schema_version','session_id','session_incarnation','stage',
        )
        historical_raw = canonical(history)
        assert historical_raw == values[10][8] and sha256(historical_raw).digest() == values[10][9]
        assert (history['session_id'], history['session_incarnation'], history['clear_generation']) == tuple(values[3:6])
        assert (history['schema_name'], history['schema_version'], history['purpose'], history['stage']) == (
            'history_clear_receipt_v1',1,'HISTORY_CLEAR','ARCHIVE_PENDING')
        assert (history['mutation_id'],history['mutation_version']) == values[10][:2]
        assert history['expected_request_sha256'] == sha256(begin_request).hexdigest()
        assert (pre_archive['revision'], payload['revision']) == values[10][2:4]
        assert (history['revision_before'], history['revision_after']) == values[10][2:4]
        old_root = sha256(b'DAYU_HISTORY_CLEAR_ARCHIVE_PAYLOAD_V1\0' + prior).digest()
        new_root = sha256(b'DAYU_HISTORY_CLEAR_ARCHIVE_PAYLOAD_V1\0' + canonical(payload)).digest()
        assert (old_root, new_root) == values[10][4:6]
        assert (history['prior_payload_semantic_root_sha256'],history['new_payload_semantic_root_sha256']) == (old_root.hex(),new_root.hex())
        assert tuple(restore(begin['draft'][10])[14:16]) == (history['revision_before'], old_root)
        actual = dict(history)
        envelope_sha = actual.pop('envelope_sha256')
        envelope_base = {'archive_payload':payload,'history_clear_receipt_v1':actual}
        assert sha256(b'DAYU_HISTORY_CLEAR_ENVELOPE_V1\0' + canonical(envelope_base)).hexdigest() == envelope_sha
        assert (bytes.fromhex(envelope_sha), sha256(final).digest()) == values[10][6:8]
        auth = history['historical_mutation_authority']
        assert [auth['kind'],bytes.fromhex(auth['owner_build_sha256']),bytes.fromhex(auth['original_caller_instance_id']),
                auth['original_connection_generation'],auth['recovery_lease_id'],auth['recovery_fence']] == fields[58:64]
    stream.append(expected)
assert b''.join(stream) == path.with_suffix('.cbor').read_bytes()
"""


def test_independent_fixture_oracle_recomputes_all_bytes_without_product_imports() -> None:
    """从隔离新解释器使用独立 stdlib 复算所有匹配原字节。

    Returns:
        无。
    Raises:
        subprocess.CalledProcessError: 独立验证或拼接产物不匹配。
    """
    run((executable, "-I", "-c", _INDEPENDENT_PROGRAM, str(_FIXTURE)), check=True, timeout=15)
