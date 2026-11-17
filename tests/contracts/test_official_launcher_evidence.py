"""以独立冻结字节和敌手变异核验官方启动器中立证据合同。"""

from __future__ import annotations

import ast
import base64
import hashlib
import inspect
import json
import struct
from dataclasses import FrozenInstanceError, fields, replace
from pathlib import Path
from typing import Literal, TypeAlias, cast

import pytest

import dayu.contracts.official_launcher_evidence as evidence
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1,
    HostStoreQuiescenceMonotonicClockV1,
    OfficialLauncherClassV1,
    OfficialLauncherEvidenceError,
    OfficialLauncherEvidenceErrorCodeV1,
    OfficialLauncherFdRoleV1,
    OfficialLauncherObservationKindV1,
    OfficialLauncherObservationRowV1,
    OfficialLauncherObservedStateV1,
    OfficialLauncherRegistryMemberV1,
    OfficialLauncherRegistrySnapshotProviderV1,
    OfficialLauncherRegistrySnapshotV1,
    build_official_launcher_registry_snapshot_v1,
    decode_official_launcher_registry_snapshot_v1,
    encode_official_launcher_registry_snapshot_v1,
)

pytestmark = pytest.mark.unit
_JsonValue: TypeAlias = str | int | float | bool | None | list["_JsonValue"] | dict[str, "_JsonValue"]
_JsonRecord: TypeAlias = dict[str, _JsonValue]
_FIXTURE = Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_quiescence_v1.json"
_ZERO_HASH = "0" * 64
_LAUNCHER = "1" * 64
_START = "2" * 64
_PROCESS_DOMAIN = b"DAYU_OFFICIAL_LAUNCHER_PROCESS_ROOT_V1"
_EVIDENCE_DOMAIN = b"DAYU_OFFICIAL_LAUNCHER_EVIDENCE_ROOT_V1"
_MEMBER_DOMAIN = b"DAYU_OFFICIAL_LAUNCHER_MEMBER_ROOT_V1"
_DISCOVERY_ROOT = "a3dfb448b57620c328e8b43040a91514238d69ba7714fd32e9157f21ee91bf01"


def _json_bytes(value: _JsonValue) -> bytes:
    """用 stdlib 独立编码期望值及负向 wire。

    Args:
        value: 合成 JSON 值。
    Returns:
        排序且无空白的 UTF-8。
    Raises:
        ValueError: 合成值不能编码。
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _record(value: _JsonValue) -> _JsonRecord:
    """收窄测试中的已知对象。

    Args:
        value: 已知合成对象。
    Returns:
        同一字典。
    Raises:
        AssertionError: 测试数据不是对象。
    """
    assert type(value) is dict
    return value


def _items(value: _JsonValue) -> list[_JsonValue]:
    """收窄测试中的已知数组。

    Args:
        value: 已知合成数组。
    Returns:
        同一列表。
    Raises:
        AssertionError: 测试数据不是数组。
    """
    assert type(value) is list
    return value


def _fixture_raw(name: str) -> bytes:
    """读取从 V9 独立提取并检查固定身份的原字节。

    Args:
        name: 当前分片使用的冻结向量。
    Returns:
        原始规范字节。
    Raises:
        AssertionError: 长度或文件摘要与冻结记录不符。
    """
    fixture = cast(dict[str, str | int], json.loads(_FIXTURE.read_text()))
    encoded = fixture[name + "_b64u"]
    assert type(encoded) is str
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    assert len(raw) == fixture[name + "_bytes"]
    assert hashlib.sha256(raw).hexdigest() == fixture[name + "_sha256"]
    return raw


def _snapshot_wire() -> _JsonRecord:
    """每次解析独立非空冻结快照以便变异。

    Args:
        无。
    Returns:
        测试拥有的独立字典。
    Raises:
        ValueError: 冻结 fixture 无法解析。
    """
    return cast(_JsonRecord, json.loads(_fixture_raw("nonempty_launcher_snapshot")))


def _member_wire(snapshot: _JsonRecord) -> _JsonRecord:
    """取得已知单成员测试快照中的成员。

    Args:
        snapshot: 非空测试快照。
    Returns:
        原成员字典。
    Raises:
        AssertionError: 测试 fixture 结构错误。
    """
    return _record(_items(snapshot["members"])[0])


def _row_wire(snapshot: _JsonRecord) -> _JsonRecord:
    """取得已知单观察测试快照中的原观察。

    Args:
        snapshot: 非空测试快照。
    Returns:
        原观察字典。
    Raises:
        AssertionError: 测试 fixture 结构错误。
    """
    return _record(_items(_member_wire(snapshot)["observations"])[0])


def _root(domain: bytes, rows: list[_JsonValue]) -> str:
    """以 stdlib 单独实现冻结长度帧。

    Args:
        domain: 测试独立固定域。
        rows: 已排列的测试行。
    Returns:
        独立内容摘要。
    Raises:
        ValueError: 测试 JSON 不能编码。
    """
    preimage = bytearray(domain + b"\0" + struct.pack(">I", len(rows)))
    for row in rows:
        raw = _json_bytes(row)
        preimage.extend(struct.pack(">I", len(raw)))
        preimage.extend(raw)
    return hashlib.sha256(preimage).hexdigest()


def _seal(snapshot: _JsonRecord) -> bytes:
    """只重算最外层自摘要，使坏语义不依赖摘要错误被拒绝。

    Args:
        snapshot: 已变异字典。
    Returns:
        重算外层摘要后的规范字节。
    Raises:
        ValueError: 测试值不能编码。
    """
    body = {key: value for key, value in snapshot.items() if key != "canonical_snapshot_sha256"}
    snapshot["canonical_snapshot_sha256"] = hashlib.sha256(_json_bytes(body)).hexdigest()
    return _json_bytes(snapshot)


def _refresh(snapshot: _JsonRecord) -> bytes:
    """独立重算所有嵌套根和计数，保留敌手身份及排序。

    Args:
        snapshot: 含合成变异的完整字典。
    Returns:
        各根均正确的规范字节。
    Raises:
        AssertionError: 测试结构不合法。
    """
    members = _items(snapshot["members"])
    for value in members:
        member = _record(value)
        rows = _items(member["observations"])
        processes = [row for row in rows if _record(row)["kind"] == "PROCESS"]
        member["process_count"] = len(processes)
        member["evidence_count"] = len(rows)
        member["process_root_sha256"] = _root(_PROCESS_DOMAIN, processes)
        member["evidence_root_sha256"] = _root(_EVIDENCE_DOMAIN, rows)
    snapshot["member_count"] = len(members)
    snapshot["member_root_sha256"] = _root(_MEMBER_DOMAIN, members)
    return _seal(snapshot)


def _snapshot() -> OfficialLauncherRegistrySnapshotV1:
    """提供不可变的非空冻结 DTO。

    Args:
        无。
    Returns:
        原始冻结快照。
    Raises:
        OfficialLauncherEvidenceError: fixture 不符合合同。
    """
    return decode_official_launcher_registry_snapshot_v1(_fixture_raw("nonempty_launcher_snapshot"))


def _builder(
    members: tuple[OfficialLauncherRegistryMemberV1, ...], *, os_family: Literal["MACOS", "LINUX"] = "LINUX",
) -> OfficialLauncherRegistrySnapshotV1:
    """从显式成员调用真实公开 builder。

    Args:
        members: 完整不可变成员。
        os_family: 合成操作系统。
    Returns:
        真实公开 API 的结果。
    Raises:
        OfficialLauncherEvidenceError: 输入语义非法。
    """
    return build_official_launcher_registry_snapshot_v1(
        os_family=os_family, generation=7, discovery_source_count=0,
        discovery_source_root_sha256=_DISCOVERY_ROOT, members=members,
    )


def _assert_invalid(raw: bytes, *, detail: str | None = None) -> None:
    """断言公开 decoder 用固定 INVALID_CODEC 拒绝。

    Args:
        raw: 独立合成 wire。
        detail: 可选冻结细分原因。
    Returns:
        无。
    Raises:
        AssertionError: 错误类型、代码或细分原因不符。
    """
    with pytest.raises(OfficialLauncherEvidenceError) as caught:
        decode_official_launcher_registry_snapshot_v1(raw)
    assert caught.value.code is OfficialLauncherEvidenceErrorCodeV1.INVALID_CODEC
    if detail is not None:
        assert caught.value.detail_code == detail


@pytest.mark.parametrize("name", ("launcher_snapshot", "nonempty_launcher_snapshot"))
def test_frozen_snapshot_public_builder_encoder_and_decoder_match(name: str) -> None:
    """公开三入口与独立空/非空冻结字节逐字相同。

    Args:
        name: 冻结向量名。
    Returns:
        无。
    Raises:
        AssertionError: 字节、内容根或 self hash 不符。
    """
    raw = _fixture_raw(name)
    snapshot = decode_official_launcher_registry_snapshot_v1(raw)
    assert encode_official_launcher_registry_snapshot_v1(snapshot) == raw
    assert encode_official_launcher_registry_snapshot_v1(_builder(snapshot.members)) == raw
    body = cast(_JsonRecord, json.loads(raw))
    actual = body.pop("canonical_snapshot_sha256")
    assert hashlib.sha256(_json_bytes(body)).hexdigest() == actual
    if snapshot.members:
        assert _json_bytes(_row_wire(_snapshot_wire())) == _fixture_raw("nonempty_observation_row")


@pytest.mark.parametrize("state", (OfficialLauncherObservedStateV1.ABSENT, OfficialLauncherObservedStateV1.STOPPED))
@pytest.mark.parametrize("launcher_class", tuple(OfficialLauncherClassV1))
def test_all_official_classes_support_empty_stopped_or_absent_members(
    state: OfficialLauncherObservedStateV1, launcher_class: OfficialLauncherClassV1,
) -> None:
    """每个官方启动器类别可表示无进程且无 FD 的两种状态。

    Args:
        state: 无进程状态。
        launcher_class: 官方启动器类别。
    Returns:
        无。
    Raises:
        AssertionError: 公开往返丢失语义。
    """
    wire = _snapshot_wire()
    member = _member_wire(wire)
    member.update(observations=[], observed_state=state.value, launcher_class=launcher_class.value)
    raw = _refresh(wire)
    snapshot = decode_official_launcher_registry_snapshot_v1(raw)
    assert encode_official_launcher_registry_snapshot_v1(snapshot) == raw
    assert snapshot.members[0].observed_state is state
    assert snapshot.members[0].launcher_class is launcher_class
    assert snapshot.members[0].process_count == snapshot.members[0].evidence_count == 0


@pytest.mark.parametrize("role", tuple(OfficialLauncherFdRoleV1))
@pytest.mark.parametrize("fd,pid,dev,ino", ((0, 1, 0, 0), ((1 << 20) - 1, (1 << 31) - 1, (1 << 63) - 1, (1 << 63) - 1)))
def test_valid_fd_evidence_keeps_exact_process_identity_and_numeric_endpoints(
    role: OfficialLauncherFdRoleV1, fd: int, pid: int, dev: int, ino: int,
) -> None:
    """三种 FD 角色与全部整数端点由公开 codec 完整保留。

    Args:
        role: 声明的文件角色。
        fd: 合法描述符端点。
        pid: 合法 PID 端点。
        dev: 合法设备号端点。
        ino: 合法 inode 端点。
    Returns:
        无。
    Raises:
        AssertionError: 合法运行证据被拒绝或改变。
    """
    wire = _snapshot_wire()
    process = _row_wire(wire)
    process["pid"] = pid
    fd_row = {**process, "kind": "HOST_STORE_FD", "fd": fd, "fd_role": role.value, "st_dev": dev, "st_ino": ino}
    _member_wire(wire)["observations"] = sorted([process, fd_row], key=_json_bytes)
    raw = _refresh(wire)
    result = decode_official_launcher_registry_snapshot_v1(raw)
    assert encode_official_launcher_registry_snapshot_v1(result) == raw
    observed = next(row for row in result.members[0].observations if row.kind is OfficialLauncherObservationKindV1.HOST_STORE_FD)
    assert (observed.pid, observed.fd, observed.fd_role, observed.st_dev, observed.st_ino) == (pid, fd, role, dev, ino)
    assert encode_official_launcher_registry_snapshot_v1(_builder(result.members, os_family="MACOS")) != raw


@pytest.mark.parametrize("level,field,bad", [
    ("snapshot", "schema_name", "OTHER"), ("snapshot", "schema_version", True),
    ("snapshot", "schema_version", 2), ("snapshot", "schema_version", None),
    ("snapshot", "os_family", "WINDOWS"), ("snapshot", "os_family", None),
    ("snapshot", "generation", -1), ("snapshot", "generation", 1 << 63),
    ("snapshot", "generation", True), ("snapshot", "generation", 1.0),
    ("snapshot", "discovery_source_count", -1), ("snapshot", "discovery_source_count", 4097),
    ("snapshot", "discovery_source_count", False), ("snapshot", "member_count", 4097),
    ("snapshot", "member_count", True), ("snapshot", "members", None),
    ("member", "launcher_class", "OTHER"), ("member", "launcher_class", True),
    ("member", "observed_state", "UNKNOWN"), ("member", "observed_state", "OTHER"),
    ("member", "observed_state", None), ("member", "process_count", -1),
    ("member", "process_count", 65536), ("member", "process_count", True),
    ("member", "evidence_count", -1), ("member", "evidence_count", 65536),
    ("member", "evidence_count", 1.0), ("member", "instance_id", ""),
    ("member", "instance_id", "x" * 1025), ("member", "instance_id", "α" * 513),
    ("member", "instance_id", "e\u0301"), ("member", "instance_id", None),
    ("member", "observations", None),
    ("row", "kind", "OTHER"), ("row", "kind", None),
    ("row", "pid", 0), ("row", "pid", 1 << 31), ("row", "pid", True),
    ("row", "pid", "1234"), ("row", "pid", 1.0), ("row", "pid", None),
    ("row", "fd", 0), ("row", "fd_role", "HOST_STORE_SQLITE"),
    ("row", "st_dev", 0), ("row", "st_ino", 0),
])
def test_closed_types_enums_nullability_and_integer_boundaries(
    level: str, field: str, bad: _JsonValue,
) -> None:
    """重算 self hash 后，字段闭集和边界错误仍被拒绝。

    Args:
        level: 变异层。
        field: 单字段名。
        bad: 独立构造的坏值。
    Returns:
        无。
    Raises:
        AssertionError: 公开入口接受非法字段。
    """
    wire = _snapshot_wire()
    target = wire if level == "snapshot" else _member_wire(wire) if level == "member" else _row_wire(wire)
    target[field] = bad
    _assert_invalid(_seal(wire))


@pytest.mark.parametrize("field,bad", [
    ("fd", None), ("fd", -1), ("fd", 1 << 20), ("fd", True), ("fd", 1.0),
    ("fd_role", None), ("fd_role", "OTHER"), ("fd_role", 1),
    ("st_dev", None), ("st_dev", -1), ("st_dev", 1 << 63), ("st_dev", True),
    ("st_ino", None), ("st_ino", -1), ("st_ino", 1 << 63), ("st_ino", True),
])
def test_fd_matrix_rejects_missing_or_invalid_descriptor_identity(field: str, bad: _JsonValue) -> None:
    """完整 FD 记录经单字段变异后必须失败。

    Args:
        field: 变异 FD 字段。
        bad: 非法值。
    Returns:
        无。
    Raises:
        AssertionError: 非法 FD 证据通过。
    """
    wire = _snapshot_wire()
    process = _row_wire(wire)
    row = {**process, "kind": "HOST_STORE_FD", "fd": 3, "fd_role": "HOST_STORE_SQLITE", "st_dev": 0, "st_ino": 0}
    row[field] = bad
    _member_wire(wire)["observations"] = sorted([row, process], key=_json_bytes)
    _assert_invalid(_refresh(wire))


@pytest.mark.parametrize("level,field", [
    ("snapshot", "discovery_source_root_sha256"), ("snapshot", "member_root_sha256"),
    ("snapshot", "canonical_snapshot_sha256"), ("member", "process_root_sha256"),
    ("member", "evidence_root_sha256"), ("row", "process_start_identity_sha256"),
])
@pytest.mark.parametrize("bad", ("", "a" * 63, "a" * 65, "A" * 64, "g" * 64, "α" * 64, None, True))
def test_all_digest_fields_require_exact_lowercase_ascii_hashes(level: str, field: str, bad: _JsonValue) -> None:
    """每个摘要字段拒绝类型、长度、字符及大小写偏差。

    Args:
        level: 摘要层级。
        field: 摘要字段。
        bad: 非法摘要。
    Returns:
        无。
    Raises:
        AssertionError: 摘要语法未被拒绝。
    """
    wire = _snapshot_wire()
    target = wire if level == "snapshot" else _member_wire(wire) if level == "member" else _row_wire(wire)
    target[field] = bad
    _assert_invalid(_json_bytes(wire))


@pytest.mark.parametrize("level,expected", (("row", "OBSERVATION_LAUNCHER_ID_INVALID"), ("member", "MEMBER_LAUNCHER_ID_INVALID")))
@pytest.mark.parametrize("bad", ("", "a" * 63, "a" * 65, "A" * 64, "g" * 64, "α" * 64))
def test_launcher_id_grammar_has_frozen_error_detail(level: str, expected: str, bad: str) -> None:
    """两个启动器 ID 字段分别使用冻结细分错误。

    Args:
        level: 启动器字段层级。
        expected: 冻结错误原因。
        bad: 非法启动器 ID。
    Returns:
        无。
    Raises:
        AssertionError: 错误优先级或 detail 发生漂移。
    """
    wire = _snapshot_wire()
    target = _row_wire(wire) if level == "row" else _member_wire(wire)
    target["launcher_id"] = bad
    _assert_invalid(_refresh(wire), detail=expected)


def test_launcher_error_precedence_and_rehashed_identity_splice() -> None:
    """语法先于跨成员相等，类型和完整键集先于语法。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: detail 或身份拒绝顺序不符。
    """
    wire = _snapshot_wire()
    _member_wire(wire)["launcher_id"] = "bad-member"
    _row_wire(wire)["launcher_id"] = "bad-row"
    _assert_invalid(_refresh(wire), detail="OBSERVATION_LAUNCHER_ID_INVALID")
    _row_wire(wire)["pid"] = True
    _assert_invalid(_seal(wire), detail="FIELD_INVALID")
    del _member_wire(wire)["instance_id"]
    _assert_invalid(_seal(wire), detail="FIELD_INVALID")
    wire = _snapshot_wire()
    _row_wire(wire)["launcher_id"] = "3" * 64
    _assert_invalid(_refresh(wire), detail="OBSERVATION_MEMBER_LAUNCHER_ID_MISMATCH")


@pytest.mark.parametrize("mutation", (
    "fd_without_process", "fd_other_pid", "fd_other_start", "same_pid_second_start",
    "duplicate_row", "reordered_rows", "absent_with_process", "stopped_with_process", "running_without_process",
))
def test_rehashed_process_fd_identity_state_and_order_splices_fail(mutation: str) -> None:
    """全部根重算后，身份拼接、重复及状态排序错误仍被拒绝。

    Args:
        mutation: 单一语义变异。
    Returns:
        无。
    Raises:
        AssertionError: 语义坏证据被接受。
    """
    wire = _snapshot_wire()
    member = _member_wire(wire)
    process = _row_wire(wire)
    fd: _JsonRecord = {**process, "kind": "HOST_STORE_FD", "fd": 3, "fd_role": "HOST_STORE_WAL", "st_dev": 0, "st_ino": 0}
    rows: list[_JsonValue] = sorted([process, fd], key=_json_bytes)
    if mutation == "fd_without_process":
        rows = [fd]
    elif mutation == "fd_other_pid":
        fd["pid"] = 4321
    elif mutation == "fd_other_start":
        fd["process_start_identity_sha256"] = "3" * 64
    elif mutation == "same_pid_second_start":
        rows = sorted([process, {**process, "process_start_identity_sha256": "3" * 64}], key=_json_bytes)
    elif mutation == "duplicate_row":
        rows = [process, process]
    elif mutation == "reordered_rows":
        rows = list(reversed(rows))
    elif mutation == "absent_with_process":
        member["observed_state"] = "ABSENT"
    elif mutation == "stopped_with_process":
        member["observed_state"] = "STOPPED"
    else:
        rows = []
    member["observations"] = rows
    _assert_invalid(_refresh(wire))


@pytest.mark.parametrize("field", ("process_count", "evidence_count", "process_root_sha256", "evidence_root_sha256"))
def test_member_counts_and_roots_are_recomputed(field: str) -> None:
    """合法类型的错误计数或内容根在重算外层 hash 后失败。

    Args:
        field: 变异成员字段。
    Returns:
        无。
    Raises:
        AssertionError: 派生字段被信任。
    """
    wire = _snapshot_wire()
    _member_wire(wire)[field] = _ZERO_HASH if field.endswith("sha256") else 0
    _assert_invalid(_seal(wire))


@pytest.mark.parametrize("field", ("member_count", "member_root_sha256", "canonical_snapshot_sha256"))
def test_snapshot_roots_counts_and_self_hash_are_recomputed(field: str) -> None:
    """快照的完整成员数量、内容根和自摘要均独立重算。

    Args:
        field: 变异快照字段。
    Returns:
        无。
    Raises:
        AssertionError: 快照派生字段被信任。
    """
    wire = _snapshot_wire()
    wire[field] = 0 if field == "member_count" else _ZERO_HASH
    _assert_invalid(_json_bytes(wire) if field == "canonical_snapshot_sha256" else _seal(wire))


@pytest.mark.parametrize("level", ("snapshot", "member", "row"))
@pytest.mark.parametrize("mode", ("missing", "extra", "duplicate"))
def test_exact_keys_at_every_level(level: str, mode: str) -> None:
    """每一层拒绝缺失、多余和重复键。

    Args:
        level: 变异层。
        mode: 键集变异类别。
    Returns:
        无。
    Raises:
        AssertionError: 变异键集被接受。
    """
    wire = _snapshot_wire()
    target = wire if level == "snapshot" else _member_wire(wire) if level == "member" else _row_wire(wire)
    key = next(iter(target))
    if mode == "missing":
        del target[key]
        raw = _seal(wire) if key != "canonical_snapshot_sha256" else _json_bytes(wire)
    elif mode == "extra":
        target["unexpected"] = None
        raw = _seal(wire)
    else:
        needle = _json_bytes(key) + b":" + _json_bytes(target[key])
        raw = _json_bytes(wire).replace(needle, needle + b"," + needle, 1)
    _assert_invalid(raw)


@pytest.mark.parametrize("mode", ("whitespace", "bom", "lf", "reordered", "escaped", "invalid_utf8", "nan", "infinity", "surrogate", "negative_zero"))
def test_canonical_representation_has_one_wire(mode: str) -> None:
    """拒绝非规范空白、Unicode、键顺序和数字表示。

    Args:
        mode: 编码变异类别。
    Returns:
        无。
    Raises:
        AssertionError: 非规范表示被接受。
    """
    raw = _fixture_raw("nonempty_launcher_snapshot")
    if mode == "whitespace":
        raw = raw.replace(b":", b": ", 1)
    elif mode == "bom":
        raw = b"\xef\xbb\xbf" + raw
    elif mode == "lf":
        raw += b"\n"
    elif mode == "reordered":
        wire = _snapshot_wire()
        raw = json.dumps(dict(reversed(tuple(wire.items()))), ensure_ascii=False, separators=(",", ":")).encode()
    elif mode == "escaped":
        raw = raw.replace("α".encode(), b"\\u03b1")
    elif mode == "invalid_utf8":
        raw = raw.replace("α".encode(), b"\xff")
    elif mode == "surrogate":
        raw = raw.replace("α".encode(), b"\\ud800")
    elif mode == "negative_zero":
        raw = raw.replace(b'"discovery_source_count":0', b'"discovery_source_count":-0')
    else:
        raw = raw.replace(b'"generation":7', b'"generation":' + (b"NaN" if mode == "nan" else b"Infinity"))
    _assert_invalid(raw)


@pytest.mark.parametrize("raw", (b"", b"[]", b"null", b"{", b"true"))
def test_non_snapshot_roots_and_truncated_json_fail(raw: bytes) -> None:
    """空、截断和非对象根使用同一 codec 错误。

    Args:
        raw: 非快照输入。
    Returns:
        无。
    Raises:
        AssertionError: 非对象输入通过。
    """
    _assert_invalid(raw)


def test_boundary_metadata_and_large_legal_payload_have_no_extra_byte_cap() -> None:
    """验证整数端点、UTF-8 长度端点和超过常见 64KiB 的合法快照。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 合法边界被截断或追加未冻结字节上限。
    """
    original = _snapshot().members[0]
    members = tuple(replace(original, instance_id=f"{index:04d}" + "α" * 510) for index in range(80))
    snapshot = build_official_launcher_registry_snapshot_v1(
        os_family="MACOS", generation=(1 << 63) - 1, discovery_source_count=4096,
        discovery_source_root_sha256=_ZERO_HASH, members=members,
    )
    raw = encode_official_launcher_registry_snapshot_v1(snapshot)
    assert len(raw) > 65536
    assert decode_official_launcher_registry_snapshot_v1(raw) == snapshot
    assert len(members[0].instance_id.encode()) == 1024
    assert _builder((), os_family="MACOS").member_count == 0
    lowest = build_official_launcher_registry_snapshot_v1(
        os_family="LINUX", generation=0, discovery_source_count=0,
        discovery_source_root_sha256=_DISCOVERY_ROOT, members=(),
    )
    assert lowest.generation == 0


@pytest.mark.parametrize("mode", ("duplicate", "order"))
def test_member_order_and_uniqueness_use_complete_declared_key(mode: str) -> None:
    """正确重算成员根也不能接受重复或倒序成员。

    Args:
        mode: 排序或重复变异。
    Returns:
        无。
    Raises:
        AssertionError: 非规范成员序列通过。
    """
    wire = _snapshot_wire()
    first = _member_wire(wire)
    second = {**first, "instance_id": "aaa"}
    wire["members"] = [first, first] if mode == "duplicate" else [first, second]
    _assert_invalid(_refresh(wire))
    with pytest.raises(OfficialLauncherEvidenceError):
        _builder((_snapshot().members[0], _snapshot().members[0]))


@pytest.mark.parametrize("level,field,bad", (
    ("snapshot", "schema_name", "OTHER"), ("snapshot", "member_count", True),
    ("snapshot", "schema_version", True), ("snapshot", "members", []),
    ("snapshot", "canonical_snapshot_sha256", _ZERO_HASH),
    ("member", "launcher_class", "PLATFORM_WORKER"), ("member", "observed_state", "RUNNING"),
    ("member", "observations", []), ("member", "instance_id", "e\u0301"),
    ("member", "process_count", True), ("member", "launcher_id", "invalid"),
    ("row", "kind", "PROCESS"), ("row", "fd", 0), ("row", "pid", False),
    ("row", "launcher_id", "invalid"), ("row", "process_start_identity_sha256", "wrong"),
))
def test_encoder_and_builder_revalidate_mutated_dtos(level: str, field: str, bad: _JsonValue) -> None:
    """模拟突破冻结对象的敌手，公开入口仍重新校验完整语义。

    Args:
        level: 破坏的 DTO 层。
        field: 变异字段。
        bad: 运行时敌手值。
    Returns:
        无。
    Raises:
        AssertionError: 编码器或 builder 仅信任构造时验证。
    """
    snapshot = _snapshot()
    if level == "snapshot":
        target = snapshot
    elif level == "member":
        target = snapshot.members[0]
    else:
        target = snapshot.members[0].observations[0]
    # 仅测试中绕过 frozen，以证明后续真实公开入口不信任先前验证。
    object.__setattr__(target, field, bad)
    with pytest.raises(OfficialLauncherEvidenceError):
        encode_official_launcher_registry_snapshot_v1(snapshot)
    if level != "snapshot":
        with pytest.raises(OfficialLauncherEvidenceError):
            _builder(snapshot.members)


@pytest.mark.parametrize("field,bad", (
    ("os_family", "WINDOWS"), ("os_family", True), ("generation", True),
    ("generation", -1), ("generation", 1 << 63), ("discovery_source_count", True),
    ("discovery_source_count", 4097), ("discovery_source_root_sha256", "A" * 64), ("members", []),
))
def test_builder_rejects_invalid_semantic_inputs(field: str, bad: _JsonValue) -> None:
    """公开 builder 不通过内部推导修补非法输入。

    Args:
        field: 变异输入参数。
        bad: 运行时坏值。
    Returns:
        无。
    Raises:
        AssertionError: builder 接受不符合合同的语义输入。
    """
    values: dict[str, _JsonValue] = {
        "os_family": "LINUX", "generation": 7, "discovery_source_count": 0,
        "discovery_source_root_sha256": _DISCOVERY_ROOT,
    }
    values[field] = bad
    with pytest.raises(OfficialLauncherEvidenceError):
        build_official_launcher_registry_snapshot_v1(
            os_family=cast(Literal["MACOS", "LINUX"], values["os_family"]),
            generation=cast(int, values["generation"]), discovery_source_count=cast(int, values["discovery_source_count"]),
            discovery_source_root_sha256=cast(str, values["discovery_source_root_sha256"]),
            members=cast(tuple[OfficialLauncherRegistryMemberV1, ...], bad) if field == "members" else (),
        )


def test_exact_classes_and_constructor_validation_cannot_be_bypassed() -> None:
    """直接构造、字段替换、错误根类型和非 bytes 输入全部校验。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 精确类型或构造时检查可绕过。
    """
    snapshot = _snapshot()
    with pytest.raises(OfficialLauncherEvidenceError):
        replace(snapshot, canonical_snapshot_sha256=_ZERO_HASH)
    with pytest.raises(OfficialLauncherEvidenceError):
        replace(snapshot.members[0], evidence_count=2)
    with pytest.raises(OfficialLauncherEvidenceError):
        replace(snapshot.members[0].observations[0], pid=0)
    with pytest.raises(OfficialLauncherEvidenceError):
        encode_official_launcher_registry_snapshot_v1(cast(OfficialLauncherRegistrySnapshotV1, None))
    with pytest.raises(OfficialLauncherEvidenceError):
        decode_official_launcher_registry_snapshot_v1(cast(bytes, bytearray(_fixture_raw("launcher_snapshot"))))
    with pytest.raises(OfficialLauncherEvidenceError):
        _builder(cast(tuple[OfficialLauncherRegistryMemberV1, ...], (None,)))
    row = snapshot.members[0].observations[0]
    member = snapshot.members[0]
    object.__setattr__(member, "observations", cast(tuple[OfficialLauncherObservationRowV1, ...], (None,)))
    with pytest.raises(OfficialLauncherEvidenceError):
        _builder((member,))
    with pytest.raises(FrozenInstanceError):
        setattr(row, "pid", 2)
    with pytest.raises(FrozenInstanceError):
        setattr(snapshot, "generation", 2)
    assert not hasattr(row, "__dict__")
    assert not hasattr(snapshot, "__dict__")


def test_member_count_exact_maximum_is_supported_and_one_over_rejected() -> None:
    """公开 builder 支持冻结成员上界并拒绝上界加一。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 冻结计数边界被收窄或放宽。
    """
    original = _snapshot().members[0]
    members = tuple(replace(original, instance_id=f"worker-{index:04d}") for index in range(4096))
    snapshot = _builder(members)
    assert snapshot.member_count == 4096
    assert decode_official_launcher_registry_snapshot_v1(encode_official_launcher_registry_snapshot_v1(snapshot)) == snapshot
    extra = replace(original, instance_id="worker-4096")
    with pytest.raises(OfficialLauncherEvidenceError):
        _builder((*members, extra))


class _NeutralProtocolShape:
    """只用于 runtime Protocol 形状检查，不执行观察或时钟动作。"""

    def raise_if_cancelled(self) -> None:
        """声明取消方法形状。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 测试错误调用该形状占位方法。
        """
        raise AssertionError("形状检查不执行取消")

    def monotonic_epoch_identity_sha256(self) -> str:
        """声明时钟代方法形状。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 测试错误调用该形状占位方法。
        """
        raise AssertionError("形状检查不读取时钟")

    def now_monotonic_ns(self) -> int:
        """声明读时方法形状。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 测试错误调用该形状占位方法。
        """
        raise AssertionError("形状检查不读取时钟")

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> None:
        """声明等待方法形状。

        Args:
            target_monotonic_ns: 形状参数。
            cancellation: 形状参数。
        Returns:
            无。
        Raises:
            AssertionError: 测试错误调用该形状占位方法。
        """
        raise AssertionError("形状检查不等待")

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> OfficialLauncherRegistrySnapshotV1:
        """声明快照 provider 方法形状。

        Args:
            deadline_monotonic_ns: 形状参数。
            cancellation: 形状参数。
        Returns:
            无。
        Raises:
            AssertionError: 测试错误调用该形状占位方法。
        """
        raise AssertionError("形状检查不采集证据")


def test_exact_public_symbols_dto_field_order_signatures_and_protocol_shapes() -> None:
    """冻结精确公共符号、字段、关键字构造和三个 runtime Protocol。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 公共图或构造合同漂移。
    """
    assert evidence.__all__ == (
        "OfficialLauncherClassV1", "OfficialLauncherObservedStateV1", "OfficialLauncherObservationKindV1",
        "OfficialLauncherFdRoleV1", "OfficialLauncherEvidenceErrorCodeV1", "OfficialLauncherObservationRowV1",
        "OfficialLauncherRegistryMemberV1", "OfficialLauncherRegistrySnapshotV1",
        "OfficialLauncherRegistrySnapshotProviderV1", "HostStoreQuiescenceMonotonicClockV1",
        "HostStoreQuiescenceCancellationV1", "OfficialLauncherEvidenceError",
        "build_official_launcher_registry_snapshot_v1", "encode_official_launcher_registry_snapshot_v1",
        "decode_official_launcher_registry_snapshot_v1",
    )
    assert tuple(field.name for field in fields(OfficialLauncherObservationRowV1)) == (
        "kind", "launcher_id", "pid", "process_start_identity_sha256", "fd", "fd_role", "st_dev", "st_ino",
    )
    assert tuple(field.name for field in fields(OfficialLauncherRegistryMemberV1)) == (
        "launcher_id", "launcher_class", "instance_id", "observed_state", "process_count", "process_root_sha256",
        "evidence_count", "observations", "evidence_root_sha256",
    )
    assert tuple(field.name for field in fields(OfficialLauncherRegistrySnapshotV1)) == (
        "schema_name", "schema_version", "os_family", "generation", "discovery_source_count",
        "discovery_source_root_sha256", "member_count", "members", "member_root_sha256", "canonical_snapshot_sha256",
    )
    for dto in (OfficialLauncherObservationRowV1, OfficialLauncherRegistryMemberV1, OfficialLauncherRegistrySnapshotV1):
        for parameter in inspect.signature(dto).parameters.values():
            assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
            assert parameter.default is inspect.Parameter.empty
    assert tuple(inspect.signature(build_official_launcher_registry_snapshot_v1).parameters) == (
        "os_family", "generation", "discovery_source_count", "discovery_source_root_sha256", "members",
    )
    shape = _NeutralProtocolShape()
    assert isinstance(shape, HostStoreQuiescenceCancellationV1)
    assert isinstance(shape, HostStoreQuiescenceMonotonicClockV1)
    assert isinstance(shape, OfficialLauncherRegistrySnapshotProviderV1)
    assert tuple(name for name in vars(HostStoreQuiescenceCancellationV1) if not name.startswith("_")) == ("raise_if_cancelled",)
    assert tuple(name for name in vars(HostStoreQuiescenceMonotonicClockV1) if not name.startswith("_")) == (
        "monotonic_epoch_identity_sha256", "now_monotonic_ns", "wait_until_monotonic_ns",
    )
    assert tuple(name for name in vars(OfficialLauncherRegistrySnapshotProviderV1) if not name.startswith("_")) == ("build_snapshot_v1",)


@pytest.mark.parametrize("code", tuple(OfficialLauncherEvidenceErrorCodeV1))
def test_error_codes_are_exact_and_public_properties_are_read_only(code: OfficialLauncherEvidenceErrorCodeV1) -> None:
    """六种稳定错误只暴露不可改写的两个公开属性。

    Args:
        code: 冻结错误枚举。
    Returns:
        无。
    Raises:
        AssertionError: 代码、原因或可变性不符。
    """
    error = OfficialLauncherEvidenceError(code, detail_code="TOKEN_CANCELLED")
    assert error.code is code and error.detail_code == "TOKEN_CANCELLED"
    assert str(error) == code.value + " TOKEN_CANCELLED"
    with pytest.raises(AttributeError):
        setattr(error, "code", OfficialLauncherEvidenceErrorCodeV1.INVALID_CODEC)
    with pytest.raises(AttributeError):
        setattr(error, "detail_code", "different")
    with pytest.raises(ValueError):
        OfficialLauncherEvidenceError(cast(OfficialLauncherEvidenceErrorCodeV1, code.value), detail_code="bad")
    with pytest.raises(ValueError):
        OfficialLauncherEvidenceError(code, detail_code=cast(str, None))


def test_neutral_owner_imports_only_stdlib_and_same_layer_contracts() -> None:
    """静态检查中立 owner 不依赖运行时和上层实现。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 依赖图或签名类型引入禁止项目。
    """
    source = Path(evidence.__file__).read_text()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name in {"hashlib", "re", "struct", "unicodedata"} for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module in {"__future__", "dataclasses", "enum", "typing", "dayu.contracts.agent_canonical_json"}
        elif isinstance(node, ast.Name):
            assert node.id not in {"Any", "object"}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assert node.returns is not None
            for argument in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                if argument.arg != "self":
                    assert argument.annotation is not None


def test_launcher_validation_precedence_applies_across_all_members() -> None:
    """后一个成员的观察语法错误先于前一个成员的 ID 语法错误。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误优先级只在局部成员内成立。
    """
    wire = _snapshot_wire()
    first = _member_wire(wire)
    first["launcher_id"] = "invalid-first-member"
    second: _JsonRecord = {**first, "launcher_id": _LAUNCHER, "instance_id": "z-second"}
    second["observations"] = [{**_row_wire(wire), "launcher_id": "invalid-second-row"}]
    wire["members"] = [first, second]
    _assert_invalid(_refresh(wire), detail="OBSERVATION_LAUNCHER_ID_INVALID")
    _record(_items(second["observations"])[0])["pid"] = False
    _assert_invalid(_seal(wire), detail="FIELD_INVALID")


def test_all_five_enum_closed_sets_match_frozen_literals() -> None:
    """五组枚举必须保留精确字面闭集。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一字面增加、删除或重排。
    """
    assert tuple(value.value for value in OfficialLauncherClassV1) == (
        "PLATFORM_WORKER", "PLATFORM_SCHEDULER", "STREAMLIT_UI", "DAYU_CLI", "WECHAT_FOREGROUND", "WECHAT_USER_SERVICE",
    )
    assert tuple(value.value for value in OfficialLauncherObservedStateV1) == ("ABSENT", "STOPPED", "RUNNING", "UNKNOWN")
    assert tuple(value.value for value in OfficialLauncherObservationKindV1) == ("PROCESS", "HOST_STORE_FD")
    assert tuple(value.value for value in OfficialLauncherFdRoleV1) == ("HOST_STORE_SQLITE", "HOST_STORE_WAL", "HOST_STORE_SHM")
    assert tuple(value.value for value in OfficialLauncherEvidenceErrorCodeV1) == (
        "INVALID_CODEC", "PROVIDER_FAILED", "DEADLINE_EXCEEDED", "CANCELLED", "SNAPSHOT_DRIFT", "WRITER_PRESENT",
    )
