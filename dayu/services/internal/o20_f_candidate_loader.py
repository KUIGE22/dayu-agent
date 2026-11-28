"""按原业务父键冷读并复核独立 F 候选。"""

from dataclasses import dataclass, field

from dayu.host.host_store_v3_operation_contracts import admin_transform_spec_v1
from dayu.packaging.host_store_v3.receipt_archive import (
    HostStoreOperationReceiptSchemaError,
    HostStoreReceiptArchiveSerializerV1,
    HostStoreReceiptScalarV1,
)

from .o20_canonical_f_decoder import CandidateA0V1, CanonicalFCandidateV1, decode_canonical_f_candidate_v1
from .o20_f_ipc_codec import (
    A0LocatorV1,
    BusinessParentV1,
    CandidateCodecError,
    DefinitionOperation,
    OpaqueObservedCandidateV1,
    OriginRegistrationV1,
    decode_origin_manifest_v1,
)
from .o20_f_record_store import read_candidate_with_definition_v1

_DEFINITION_OPERATIONS = (
    DefinitionOperation.INITIALIZE,
    DefinitionOperation.REWRITE,
    DefinitionOperation.STRIP,
)


@dataclass(frozen=True, slots=True)
class ObservedCanonicalFCandidateV1:
    """冷读事实和解码后的候选，保留存储层的历史 UNKNOWN。"""

    observation: OpaqueObservedCandidateV1 = field(repr=False)
    candidate: CanonicalFCandidateV1 = field(repr=False)
    registration: OriginRegistrationV1 = field(repr=False)


def _locator_matches(locator: A0LocatorV1, candidate: CandidateA0V1) -> bool:
    fields = candidate.receipt.body.fields
    return (
        locator.ordinal == candidate.ordinal
        and locator.segment_id == fields[1]
        and locator.segment_receipt_ordinal == fields[2]
        and locator.receipt_sha256 == candidate.receipt_sha256
    )


def _verify_definition_wrappers(
    wrappers: tuple[bytes, bytes, bytes], candidate: CanonicalFCandidateV1,
) -> None:
    """核对原定义 wrapper 的归档身份、连续位置和 Host 阶段字段。

    Args:
        wrappers: 独立冷读取得的三条原 wrapper。
        candidate: 按原 wire 解码的 F 候选及其短定位。
    Returns:
        无。
    Raises:
        CandidateCodecError: 归档编码、阶段或前驱失配。
    """
    previous_hash: bytes | None = None
    for ordinal, (raw, expected) in enumerate(zip(wrappers, candidate.definition, strict=True), 1):
        try:
            receipt = HostStoreReceiptArchiveSerializerV1.decode_receipt(raw)
            canonical = HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)
        except HostStoreOperationReceiptSchemaError as error:
            raise CandidateCodecError("canonical F definition wrapper invalid") from error
        fields = receipt.body.fields
        if (
            canonical != raw
            or receipt.receipt_sha256 != expected.receipt_sha256.hex()
            or fields[0] != expected.ordinal
            or fields[1] != expected.segment_id
            or fields[3] != _DEFINITION_OPERATIONS[expected.operation - 1].value
            or fields[4] != 1
            or fields[5] != "ADMIN"
            or fields[16] != expected.post_M
        ):
            raise CandidateCodecError("canonical F definition wrapper identity mismatch")
        if ordinal == 1:
            operation = DefinitionOperation.INITIALIZE.value
            transform: tuple[HostStoreReceiptScalarV1, ...] = (None, None, None, None)
        else:
            operation, _, before, after = admin_transform_spec_v1(ordinal)
            transform = (operation, 1, before, after)
        if fields[:3] != (ordinal, 1, ordinal) or fields[3] != operation or fields[17:21] != transform:
            raise CandidateCodecError("canonical F definition wrapper stage mismatch")
        if previous_hash is not None and fields[102] != previous_hash:
            raise CandidateCodecError("canonical F definition wrapper predecessor mismatch")
        previous_hash = expected.receipt_sha256


def load_observed_canonical_f_candidate_v1(
    root_fd: int, parent: BusinessParentV1,
) -> ObservedCanonicalFCandidateV1:
    """从调用方持有的根按父键读 F。格式或来源声明冲突时抛候选错误。"""
    observation, wrappers = read_candidate_with_definition_v1(root_fd, parent)
    candidate = decode_canonical_f_candidate_v1(observation.f_bytes)
    manifest = decode_origin_manifest_v1(observation.origin_manifest_bytes)
    route, scope = candidate.route, candidate.scope
    if (
        (candidate.authority[0], candidate.authority[1]) != (parent.tenant_id, parent.job_run_id)
        or (route.invocation_id, route.invocation_version, route.intent_sha256)
        != (parent.invocation_id, parent.invocation_version, parent.intent_sha256)
    ):
        raise CandidateCodecError("canonical F business parent mismatch")
    registration = manifest.registration
    if (route.installation_id, route.ledger_id, route.admission_id) != (
        registration.installation_id, registration.ledger_id, registration.admission_id,
    ):
        raise CandidateCodecError("canonical F registration mismatch")

    recorded_scope = manifest.scope_observation
    if (
        scope.scope_sha256, scope.slot_sha256, scope.database_observation_sha256,
        scope.catalog_sha256, scope.activation_manifest_sha256, scope.fence_device,
        scope.fence_inode, scope.schema_user_version, scope.transform_bitmap,
    ) != (
        recorded_scope.scope_sha256, recorded_scope.slot_sha256, recorded_scope.database_observation_sha256,
        recorded_scope.catalog_sha256, recorded_scope.activation_manifest_sha256, recorded_scope.fence_device,
        recorded_scope.fence_inode, recorded_scope.schema_user_version, recorded_scope.transform_bitmap,
    ):
        raise CandidateCodecError("canonical F scope mismatch")
    for parsed, declared in zip(candidate.definition, manifest.definition, strict=True):
        if (parsed.segment_id, parsed.ordinal, parsed.receipt_sha256, parsed.post_M) != (
            declared.segment_id, declared.ordinal, declared.receipt_sha256, declared.post_M,
        ) or _DEFINITION_OPERATIONS[parsed.operation - 1] != declared.operation_id:
            raise CandidateCodecError("canonical F definition mismatch")
    final_definition = candidate.definition[-1]
    if (recorded_scope.defining_segment_id, recorded_scope.defining_ordinal, recorded_scope.defining_sha256) != (
        final_definition.segment_id, final_definition.ordinal, final_definition.receipt_sha256,
    ):
        raise CandidateCodecError("canonical F defining scope mismatch")

    heads = manifest.capture_heads
    if heads.observed_writer_epoch < candidate.send.post_writer_epoch or (
        heads.observed_writer_epoch == candidate.send.post_writer_epoch
        and heads.observed_chain_head_sha256 != candidate.send.receipt_sha256
    ):
        raise CandidateCodecError("canonical F capture head mismatch")
    if not (
        _locator_matches(manifest.no_io, candidate.no_io)
        and _locator_matches(manifest.send, candidate.send)
    ):
        raise CandidateCodecError("canonical F A0 locator mismatch")
    _verify_definition_wrappers(wrappers, candidate)
    return ObservedCanonicalFCandidateV1(observation, candidate, registration)
