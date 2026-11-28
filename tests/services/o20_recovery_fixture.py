"""合成恢复证据原件，使用原 F 与归档编码。"""

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID

from dayu.contracts.agent_execution import ProviderObservationAuthorityV1
from dayu.packaging.host_store_v3.receipt_archive import (
    HostStoreOperationReceiptBodyV1,
    HostStoreReceiptArchiveSerializerV1,
    HostStoreReceiptScalarV1,
)
from dayu.services.internal.o20_canonical_f_decoder import (
    CanonicalFCandidateV1,
    decode_canonical_f_candidate_v1,
)
from dayu.services.internal.o20_f_ipc_codec import BusinessParentV1, DefinitionOperation, OriginRole, decode_origin_manifest_v1
from dayu.services.internal.o20_f_record_store import OriginBundleCandidateV1, OriginItemBytesV1
from tests.services.test_o20_canonical_f_decoder import _golden, _rebuild_authority_vector


def build_recovery_fixture(
    parent: BusinessParentV1,
    authority: ProviderObservationAuthorityV1,
    registration: tuple[UUID, UUID, UUID],
    *, generation: int, database_oid: int, relay_oid: int,
    definition_override: tuple[int, int, HostStoreReceiptScalarV1] | None = None,
) -> tuple[CanonicalFCandidateV1, OriginBundleCandidateV1]:
    """使用合成原件模板，按指定已发行身份重封一套 F。"""
    raw = bytearray(_golden())
    raw[29:93] = b"".join(value.bytes for value in (*registration, parent.invocation_id))
    raw[93:101] = database_oid.to_bytes(4, "big") + relay_oid.to_bytes(4, "big")
    raw[101:141] = parent.invocation_version.to_bytes(8, "big") + parent.intent_sha256
    template = decode_canonical_f_candidate_v1(bytes(raw)).no_io.receipt.body.fields
    wrappers: list[bytes] = []
    previous = bytes(32)
    for index, operation in enumerate(DefinitionOperation, 1):
        fields = list(template)
        fields[:6] = [index, 1, index, operation.value, 1, "ADMIN"]
        fields[9:11] = [index - 1, index]
        fields[102] = previous
        fields[13] = "INITIALIZED" if index == 1 else "TRANSFORM_NOOP"
        if index > 1:
            fields[17:21] = [operation.value, 1, index - 2, (1 << (index - 1)) - 1]
        if definition_override is not None and definition_override[0] == index:
            _, field_index, value = definition_override
            fields[field_index] = value
        receipt = HostStoreReceiptArchiveSerializerV1.seal(HostStoreOperationReceiptBodyV1(tuple(fields)))
        previous = bytes.fromhex(receipt.receipt_sha256)
        offset = 323 + (index - 1) * 81 + 16
        raw[offset:offset + 32] = previous
        wrappers.append(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt))
    full = _rebuild_authority_vector(bytes(raw), authority, authority[7], authority[7])
    candidate = decode_canonical_f_candidate_v1(full)

    path = Path(__file__).parents[1] / "fixtures/o20/origin-template-v1.json"
    doc = json.loads(path.read_bytes())
    doc["parent"] = {
        "tenant_id": str(parent.tenant_id), "job_run_id": str(parent.job_run_id),
        "invocation_id": str(parent.invocation_id), "invocation_version": parent.invocation_version,
        "intent_sha256": parent.intent_sha256.hex(),
    }
    doc["f_identity"] = {"byte_count": len(full), "transport_sha256": sha256(full).hexdigest()}
    doc["registration"]["generation"] = generation
    for field, value in zip(("installation_id", "ledger_id", "admission_id"), registration, strict=True):
        doc["registration"][field] = str(value)
    doc["scope_observation"].update({
        key: value.hex() if isinstance(value, bytes) else value for key, value in asdict(candidate.scope).items()
    })
    last = candidate.definition[-1]
    doc["scope_observation"].update(
        defining_segment_id=last.segment_id, defining_ordinal=last.ordinal, defining_sha256=last.receipt_sha256.hex(),
    )
    for row, ref in zip(doc["definition"], candidate.definition, strict=True):
        row.update(segment_id=ref.segment_id, ordinal=ref.ordinal, receipt_sha256=ref.receipt_sha256.hex(), post_M=ref.post_M.hex())
    for label, record in (("no_io", candidate.no_io), ("send", candidate.send)):
        doc["a0_locators"][label].update(
            segment_id=record.receipt.body.fields[1], segment_receipt_ordinal=record.receipt.body.fields[2],
            ordinal=record.ordinal, receipt_sha256=record.receipt_sha256.hex(),
        )
    for row in doc["items"]:
        if row["role"] == OriginRole.DEFINER_WRAPPER:
            item = wrappers[row["index"] - 1]
            row.update(byte_count=len(item), raw_sha256=sha256(item).hexdigest())
    manifest = decode_origin_manifest_v1(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii"))
    return candidate, OriginBundleCandidateV1(
        manifest.canonical_bytes,
        tuple(OriginItemBytesV1(
            item.ref.role, item.ref.index,
            wrappers[item.ref.index - 1] if item.ref.role is OriginRole.DEFINER_WRAPPER else b"x",
        ) for item in manifest.items),
    )
