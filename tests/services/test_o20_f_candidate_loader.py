"""使用独立合成 F 包验证冷读的原 Host 定义边界。"""

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import TypeAlias
from uuid import UUID

import pytest

from dayu.packaging.host_store_v3.receipt_archive import HostStoreReceiptScalarV1
from dayu.services.internal.o20_canonical_f_decoder import CanonicalFCandidateV1, decode_canonical_f_candidate_v1
from dayu.services.internal.o20_f_candidate_loader import (
    ObservedCanonicalFCandidateV1,
    load_observed_canonical_f_candidate_v1,
)
from dayu.services.internal.o20_f_ipc_codec import (
    BusinessParentV1,
    CandidateCodecError,
    DefinitionOperation,
    JsonValue,
    decode_origin_manifest_v1,
)
from dayu.services.internal.o20_f_record_store import OriginBundleCandidateV1, store_candidate_once_v1
from tests.services.o20_recovery_fixture import build_recovery_fixture
from tests.services.test_o20_canonical_f_decoder import _golden

pytestmark = pytest.mark.unit
_ManifestPath: TypeAlias = tuple[str | int, ...]
_DRIFT_UUID = UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")
_DRIFT_SHA256_HEX = "ff" * 32


def _candidate_fixture(
    override: tuple[int, int, HostStoreReceiptScalarV1] | None = None,
) -> tuple[BusinessParentV1, CanonicalFCandidateV1, OriginBundleCandidateV1]:
    """构造可完整冷读的合成 F 与独立来源包。

    Args:
        override: 可选的定义序号、原字段索引及替换值。
    Returns:
        原业务父键、已解码的 F 候选及来源包。
    Raises:
        ValueError: 合成模板或原 codec 拒绝构造数据。
    """
    seed = decode_canonical_f_candidate_v1(_golden())
    parent = BusinessParentV1(
        seed.authority[0], seed.authority[1], seed.route.invocation_id,
        seed.route.invocation_version, seed.route.intent_sha256,
    )
    candidate, origin = build_recovery_fixture(
        parent, seed.authority,
        (seed.route.installation_id, seed.route.ledger_id, seed.route.admission_id),
        generation=1, database_oid=seed.route.actual_database_oid, relay_oid=seed.route.relay_oid,
        definition_override=override,
    )
    return parent, candidate, origin


def _cold_load(
    tmp_path: Path, parent: BusinessParentV1, candidate: CanonicalFCandidateV1, origin: OriginBundleCandidateV1,
) -> ObservedCanonicalFCandidateV1:
    """先持久化合成原件，再以新 FD 完整冷读。

    Args:
        tmp_path: 本次合成包的隔离目录。
        parent: 写入与冷读使用的同一原业务父键。
        candidate: 保留完整原字节的 F 候选。
        origin: 独立来源声明及其全部材料。
    Returns:
        完整冷读并通过 loader 校验的候选。
    Raises:
        CandidateCodecError: loader 发现声明与 F 不一致。
        OSError: 隔离目录或 FD 操作失败。
        CandidateReadErrorV1: 存储层读写或一致性检查失败。
    """
    root = tmp_path / "observed-f"
    root.mkdir(mode=0o700)
    writer = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        store_candidate_once_v1(writer, parent, candidate.raw_bytes, origin)
    finally:
        os.close(writer)

    reader = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return load_observed_canonical_f_candidate_v1(reader, parent)
    finally:
        os.close(reader)


def _cold_load_with_definition_override(
    tmp_path: Path, override: tuple[int, int, HostStoreReceiptScalarV1],
) -> None:
    """重封定义 wrapper 后冷读，让调用方核对确切拒绝。

    Args:
        tmp_path: 本次合成包的隔离目录。
        override: 被修改的定义序号、原字段索引及新值。
    Returns:
        无。
    Raises:
        CandidateCodecError: 定义 wrapper 与 F 的阶段、身份或前驱失配。
        OSError: 隔离目录或 FD 操作失败。
        CandidateReadErrorV1: 存储层读写或一致性检查失败。
    """
    parent, candidate, origin = _candidate_fixture(override)
    _cold_load(tmp_path, parent, candidate, origin)


def _replace_origin_fields(
    origin: OriginBundleCandidateV1, replacements: tuple[tuple[_ManifestPath, JsonValue], ...],
) -> OriginBundleCandidateV1:
    """只修改来源声明并重编码，确保负例通过来源 codec 的形状检查。

    Args:
        origin: 原始独立来源声明与材料。
        replacements: 从根开始的字段路径及对应替换值。
    Returns:
        已通过原来源 codec 校验、材料字节不变的来源包。
    Raises:
        CandidateCodecError: 修改后的来源声明不满足原 codec 约束。
        AssertionError: 字段路径类型不符或修改没有改变声明。
        KeyError: 声明中不存在给定字段。
        IndexError: 数组字段路径越界。
        ValueError: 原 JSON 或重编码内容无效。
    """
    document: JsonValue = json.loads(origin.manifest_bytes)
    for path, value in replacements:
        current = document
        for component in path[:-1]:
            if isinstance(component, int):
                assert isinstance(current, list)
                current = current[component]
            else:
                assert isinstance(current, dict)
                current = current[component]
        final = path[-1]
        if isinstance(final, int):
            assert isinstance(current, list)
            current[final] = value
        else:
            assert isinstance(current, dict)
            current[final] = value
    canonical = json.dumps(
        document, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii")
    assert canonical != origin.manifest_bytes
    return replace(origin, manifest_bytes=decode_origin_manifest_v1(canonical).canonical_bytes)


@pytest.mark.parametrize(("field_index", "value"), [
    pytest.param(2, 3, id="local-ordinal"),
    pytest.param(17, DefinitionOperation.STRIP.value, id="transform-id"),
    pytest.param(19, 1, id="bitmap-before"),
    pytest.param(20, 3, id="bitmap-after"),
])
def test_cold_f_rejects_definition_wrapper_with_invalid_stage(
    tmp_path: Path, field_index: int, value: HostStoreReceiptScalarV1,
) -> None:
    """重封第 2 条原格式回执并冷读，阶段失配时应抛出候选错误。

    Args:
        tmp_path: 本次合成包的隔离目录。
        field_index: 在第 2 条定义回执修改的原字段索引。
        value: 合法编码但不符当前阶段的值。
    Returns:
        无。
    Raises:
        AssertionError: 未在阶段检查处得到精确的候选错误。
    """
    with pytest.raises(CandidateCodecError, match="^canonical F definition wrapper stage mismatch$"):
        _cold_load_with_definition_override(tmp_path, (2, field_index, value))


@pytest.mark.parametrize(("ordinal", "field_index", "value"), [
    pytest.param(2, 4, 2, id="schema-version"),
    pytest.param(3, 16, bytes(range(32)), id="post-m"),
])
def test_cold_f_rejects_definition_wrapper_with_identity_drift(
    tmp_path: Path, ordinal: int, field_index: int, value: HostStoreReceiptScalarV1,
) -> None:
    """重封原格式定义回执使其身份字段偏离 F 声明，冷读应在身份检查处拒绝。

    Args:
        tmp_path: 本次合成包的隔离目录。
        ordinal: 被修改的定义回执序号。
        field_index: 被修改的原字段索引。
        value: 合法编码但与 F 声明不符的值。
    Returns:
        无。
    Raises:
        AssertionError: 未在身份检查处得到精确的候选错误。
    """
    with pytest.raises(CandidateCodecError, match="^canonical F definition wrapper identity mismatch$"):
        _cold_load_with_definition_override(tmp_path, (ordinal, field_index, value))


@pytest.mark.parametrize("ordinal", [
    pytest.param(2, id="second-wrapper"),
    pytest.param(3, id="third-wrapper"),
])
def test_cold_f_rejects_definition_wrapper_with_broken_predecessor(tmp_path: Path, ordinal: int) -> None:
    """将定义回执的前驱摘要换成全零，冷读应在前驱检查处拒绝。

    Args:
        tmp_path: 本次合成包的隔离目录。
        ordinal: 前驱摘要被改写的定义回执序号，首条无前驱不在范围内。
    Returns:
        无。
    Raises:
        AssertionError: 未在前驱检查处得到精确的候选错误。
    """
    with pytest.raises(CandidateCodecError, match="^canonical F definition wrapper predecessor mismatch$"):
        _cold_load_with_definition_override(tmp_path, (ordinal, 102, bytes(32)))


def test_cold_f_accepts_matching_parent_and_origin(tmp_path: Path) -> None:
    """核对基准包通过完整 loader 而非只通过 decoder。

    Args:
        tmp_path: 本次合成包的隔离目录。
    Returns:
        无。
    Raises:
        AssertionError: loader 未保留原 F、来源或独立登记。
    """
    parent, candidate, origin = _candidate_fixture()
    observed = _cold_load(tmp_path, parent, candidate, origin)
    assert observed.candidate == candidate
    assert observed.observation.f_bytes == candidate.raw_bytes
    assert observed.observation.origin_manifest_bytes == origin.manifest_bytes
    assert observed.registration == decode_origin_manifest_v1(origin.manifest_bytes).registration


def test_cold_f_rejects_business_parent_mismatch(tmp_path: Path) -> None:
    """以另一合法 job 保存和冷读原 F，确认拒绝发生在业务父键比较处。

    Args:
        tmp_path: 本次合成包的隔离目录。
    Returns:
        无。
    Raises:
        AssertionError: 声明未改变父键或未得到精确的业务父键错误。
    """
    parent, candidate, origin = _candidate_fixture()
    assert parent.job_run_id != _DRIFT_UUID
    changed_parent = replace(parent, job_run_id=_DRIFT_UUID)
    changed_origin = _replace_origin_fields(origin, ((("parent", "job_run_id"), str(_DRIFT_UUID)),))
    with pytest.raises(CandidateCodecError, match="^canonical F business parent mismatch$"):
        _cold_load(tmp_path, changed_parent, candidate, changed_origin)


@pytest.mark.parametrize(("path", "value", "message"), [
    pytest.param(("registration", "installation_id"), str(_DRIFT_UUID),
                 "canonical F registration mismatch", id="registration"),
    pytest.param(("scope_observation", "scope_sha256"), _DRIFT_SHA256_HEX,
                 "canonical F scope mismatch", id="scope"),
    pytest.param(("definition", 1, "segment_id"), 2,
                 "canonical F definition mismatch", id="definition-segment"),
    pytest.param(("definition", 1, "receipt_sha256"), _DRIFT_SHA256_HEX,
                 "canonical F definition mismatch", id="definition-receipt"),
    pytest.param(("definition", 1, "post_M"), _DRIFT_SHA256_HEX,
                 "canonical F definition mismatch", id="definition-post-m"),
    pytest.param(("scope_observation", "defining_sha256"), _DRIFT_SHA256_HEX,
                 "canonical F defining scope mismatch", id="defining-scope"),
    pytest.param(("a0_locators", "no_io", "receipt_sha256"), _DRIFT_SHA256_HEX,
                 "canonical F A0 locator mismatch", id="no-io-locator"),
    pytest.param(("a0_locators", "send", "receipt_sha256"), _DRIFT_SHA256_HEX,
                 "canonical F A0 locator mismatch", id="send-locator"),
])
def test_cold_f_rejects_origin_relationship_mismatch(
    tmp_path: Path, path: _ManifestPath, value: JsonValue, message: str,
) -> None:
    """仅篡改可通过来源 codec 的声明字段，核对 loader 的确切拒绝分支。

    Args:
        tmp_path: 本次合成包的隔离目录。
        path: 来源声明中待修改的字段路径。
        value: 类型合法但与 F 不一致的替换值。
        message: 对应 loader 分支的完整错误文案。
    Returns:
        无。
    Raises:
        AssertionError: 修改未到达指定拒绝分支或错误文案不完全一致。
    """
    parent, candidate, origin = _candidate_fixture()
    changed_origin = _replace_origin_fields(origin, ((path, value),))
    with pytest.raises(CandidateCodecError, match=f"^{message}$"):
        _cold_load(tmp_path, parent, candidate, changed_origin)


@pytest.mark.parametrize("epoch_delta", [-1, 0], ids=["head-behind-send", "same-epoch-wrong-head"])
def test_cold_f_rejects_capture_head_mismatch(tmp_path: Path, epoch_delta: int) -> None:
    """分别核对 capture epoch 落后及同 epoch 摘要失配的两条拒绝条件。

    Args:
        tmp_path: 本次合成包的隔离目录。
        epoch_delta: 相对 SEND 后像 epoch 的偏移。
    Returns:
        无。
    Raises:
        AssertionError: 来源声明无效或未得到精确的 capture head 错误。
    """
    parent, candidate, origin = _candidate_fixture()
    changed_origin = _replace_origin_fields(origin, (
        (("capture_heads", "observed_writer_epoch"), candidate.send.post_writer_epoch + epoch_delta),
        (("capture_heads", "observed_chain_head_sha256"), _DRIFT_SHA256_HEX),
    ))
    with pytest.raises(CandidateCodecError, match="^canonical F capture head mismatch$"):
        _cold_load(tmp_path, parent, candidate, changed_origin)
