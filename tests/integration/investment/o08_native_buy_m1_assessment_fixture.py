"""独立回读原 Q12 引用的单成员 M1 捕获及规范评估上下文。"""

from base64 import b64decode, b64encode
from datetime import UTC, datetime
from hashlib import sha256
from json import loads
from uuid import UUID, uuid5

from sqlalchemy import Connection, text

from dayu.investment.domain.agent_assessment import AssessmentExpectedContext, ExpectedBundleItemV1
from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _canonical, _domain_hash
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_PROFILE = "ARTIFACT_RESOURCE_BYTES_V1"
_PRODUCER = "fd843236-3f15-5487-a435-e6d63a8715e2"
_CONFIGURATION = "580fb211be186831e1ae5d6c8edc0c106a7d3487ebd82bc1887fc3d9435d3c4b"
_PROFILE_BINDING = "9205d870789e197f0bbe386db10697d49ead37fd9e5361ecb1150966a86df430"
_RESOURCE_NAMESPACE = UUID("6ba93d85-2094-42d9-a3cd-ecebae93edae")
_ARTIFACT_SCHEMA = "investment.artifact-resource-bytes"
_RECEIPT_SCHEMA = "investment.artifact-producer-receipt"
_EXECUTION_SCHEMA = "dayu.capture-evidence-execution"
_BUNDLE_SCHEMA = "dayu.capture-evidence-bundle"
_UNIT_FILTER = " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY)
_ADMIT_BUNDLE = text("""
    SELECT EXISTS (
        SELECT 1 FROM dayu_platform.quant_evidence_bundles b
        JOIN dayu_capture_evidence_lifecycle_candidate.winners_v1 w
            USING (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        JOIN dayu_source_capture.captures c ON (c.tenant_id,c.capture_id)=(w.tenant_id,w.capture_id)
        WHERE (b.tenant_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
            =(:tenant_id,:evidence_bundle_id,:evidence_bundle_version,:evidence_bundle_sha256)
          AND (b.state,b.row_version,b.expected_item_count,w.expected_item_count)=('SEALED',1,1,1)
          AND w.writer_xid IS DISTINCT FROM pg_catalog.pg_current_xact_id_if_assigned()
          AND c.sealed_at <= b.created_at AND b.sealed_at=b.created_at AND b.sealed_at<=:unit_clock
          AND c.manifest_sha256=w.source_wire->>'capture_manifest_sha256'
          AND c.snapshot_json->'binding'=w.source_wire->'binding'
          AND c.snapshot_json->'binding'->>'security_id'=:security_text
    )
""")
_READ = text(f"""
    SELECT u.tenant_id,u.experiment_id,u.unit_id,u.candidate_id,u.security_id,u.horizon_id,
           b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256,b.expected_item_count,b.manifest_bytes,
           b.state AS bundle_state,b.row_version AS bundle_row_version,b.created_at AS bundle_created_at,
           b.sealed_at AS bundle_sealed_at,
           w.capture_id,w.expected_item_count AS winner_item_count,w.source_wire::text AS source_wire,
           w.root_binding_wire::text AS root_wire,w.historic_grant_wire::text AS grant_wire,w.population_sha256,
           c.manifest_text AS capture_manifest_text,c.manifest_sha256 AS capture_manifest_sha256,
           c.sealed_at AS capture_sealed_at,
           i.evidence_bundle_sha256 AS item_bundle_sha256,i.item_ordinal,i.artifact_id,i.artifact_version,
           i.artifact_content_sha256,i.item_sha256,i.extraction_identity_bytes,i.extraction_identity_sha256,
           i.evidence_at,i.created_at AS item_created_at,
           a.schema_name,a.schema_version,a.media_type,a.content_mode,a.inline_bytes,a.resource_reference_bytes,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_bytes,
           a.producer_receipt_sha256,a.state AS artifact_state,a.row_version AS artifact_row_version,
           a.created_at AS artifact_created_at,a.sealed_at AS artifact_sealed_at
    FROM (SELECT * FROM dayu_platform.quant_experiment_units WHERE {_UNIT_FILTER}) u
    JOIN dayu_platform.quant_evidence_bundles b
      USING (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
    JOIN dayu_capture_evidence_lifecycle_candidate.winners_v1 w
      USING (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
    JOIN dayu_source_capture.captures c ON (c.tenant_id,c.capture_id) = (w.tenant_id,w.capture_id)
    LEFT JOIN dayu_platform.quant_evidence_bundle_items i
      ON (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version)
       = (b.tenant_id,b.evidence_bundle_id,b.evidence_bundle_version)
    LEFT JOIN dayu_platform.quant_artifacts a
      ON (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
       = (i.tenant_id,i.artifact_id,i.artifact_version,i.artifact_content_sha256)
    WHERE u.unit_state='ELIGIBLE'
""")


def _object(value: JsonValue | SqlScalar) -> dict[str, JsonValue]:
    """要求持久见证或其子项是 JSON 对象，失配时抛异常。"""
    if isinstance(value, dict):
        return value
    assert isinstance(value, str | bytes)
    decoded: JsonValue = loads(value)
    assert isinstance(decoded, dict)
    return decoded


def _utc(stamp: datetime) -> str:
    """按原 M1 时间语法编码实际数据库时钟。"""
    assert stamp.utcoffset() is not None
    return stamp.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _validate_capture(item: Row, source: dict[str, JsonValue], archive_ref: dict[str, JsonValue], locator_sha: str) -> None:
    """把 Q08 原件引用绑定到真实封存捕获的唯一成员和原定位字节。"""
    encoded, retained = source["capture_manifest_bytes"], item["capture_manifest_text"]
    assert isinstance(encoded, str) and isinstance(retained, str)
    raw_manifest = b64decode(encoded, validate=True)
    assert retained.encode("utf-8") == raw_manifest
    assert sha256(raw_manifest).hexdigest() == item["capture_manifest_sha256"] == source["capture_manifest_sha256"]
    capture = _object(raw_manifest)
    assert (capture["schema"], capture["version"], capture["member_count"]) == ("dayu.source-capture.manifest", 1, 1)
    assert all(capture[key] == source[key] for key in (
        "tenant_id", "capture_id", "archive_id", "repository_instance_id", "subscription_id", "generation",
        "total_bytes", "source_receipt_sha256", "snapshot_sha256",
    ))
    assert capture["operation_id"] == source["capture_operation_id"] and capture["idempotency_key"] == source["capture_key"]
    recorded = item["capture_sealed_at"]
    assert isinstance(recorded, datetime) and _utc(recorded) == source["capture_sealed_at"]
    members = capture["members"]
    assert isinstance(members, list) and len(members) == 1
    member = _object(members[0])
    assert member["ordinal"] == 0
    assert all(member[key] == archive_ref[key] for key in ("object_id", "byte_length", "content_sha256"))
    evidence = _object(member["evidence"])
    locator = _object(evidence["locator"])
    assert sha256(_canonical(locator)).hexdigest() == evidence["locator_sha256"] == locator_sha
    assert locator["primary_content_sha256"] == locator["locator_content_sha256"] == archive_ref["content_sha256"]


def _validate_s1(
    item: Row, source: dict[str, JsonValue], root: dict[str, JsonValue], grant: dict[str, JsonValue],
    archive_ref: dict[str, JsonValue], locator_sha: str,
) -> None:
    """以原捕获、归档、授权及签发时间重算单一实际 Q02 的完整 S1 内容和回执。"""
    raw, artifact_id, issued = item["inline_bytes"], item["artifact_id"], item["artifact_created_at"]
    tenant = str(item["tenant_id"])
    assert isinstance(raw, bytes) and isinstance(artifact_id, UUID) and isinstance(issued, datetime)
    assert (item["artifact_state"], item["artifact_row_version"], item["artifact_version"]) == ("SEALED", 2, 1)
    assert item["artifact_sealed_at"] == issued and item["resource_reference_bytes"] is None
    assert (item["schema_name"], item["schema_version"], item["media_type"], item["content_mode"]) == (
        _ARTIFACT_SCHEMA, 1, "application/octet-stream", "INLINE",
    )
    assert (item["producer_receipt_schema_name"], item["producer_receipt_schema_version"]) == (_RECEIPT_SCHEMA, 1)
    raw_sha = sha256(raw).hexdigest()
    assert len(raw) <= 16_777_216 and len(raw) == archive_ref["byte_length"] == source["total_bytes"]
    assert raw_sha == archive_ref["content_sha256"]
    assert archive_ref["slot"] == {"tenant_id": tenant, "capture_id": source["capture_id"], "ordinal": 0}
    for key in ("archive_id", "repository_instance_id"):
        identity = source[key]
        assert archive_ref[key] == root[key] == identity == grant[key]
        assert isinstance(identity, str) and UUID(identity).int != 0
    assert grant["tenant_id"] == tenant and grant["subscription_id"] == source["subscription_id"]
    assert grant["schema"] == "dayu.capture-grant-snapshot" and grant["version"] == 1 and grant["revoked_at"] is None
    assert grant["approved_binding"] == source["binding"]
    assert sha256(_canonical(grant["approved_binding"])).hexdigest() == grant["approved_binding_sha256"]
    checked, expires = grant["checked_at"], grant["expires_at"]
    evidence_at, bundle_at = item["evidence_at"], item["bundle_sealed_at"]
    assert isinstance(checked, str) and isinstance(expires, str)
    assert isinstance(evidence_at, datetime) and isinstance(bundle_at, datetime)
    assert evidence_at <= datetime.fromisoformat(checked) <= issued <= bundle_at < datetime.fromisoformat(expires)
    issued_text = _utc(issued)
    member_grant = {**grant, "checked_at": issued_text}

    object_id = archive_ref["object_id"]
    assert isinstance(object_id, str) and UUID(object_id).int != 0
    resource: dict[str, JsonValue] = {
        "store_id": root["archive_id"], "object_id": object_id, "object_version": 1,
        "byte_length": len(raw), "raw_sha256": raw_sha,
    }
    name = _canonical({
        "tenant_id": tenant, "producer_id": _PRODUCER, "producer_configuration_sha256": _CONFIGURATION, "object": resource,
    }).decode("ascii")
    assert artifact_id == uuid5(_RESOURCE_NAMESPACE, "DAYU_ARTIFACT_RESOURCE_BYTES_ID_V1\0" + name)
    content_sha = _domain_hash("DAYU_ARTIFACT_RESOURCE_BYTES_CONTENT_V1", raw)
    assert item["artifact_content_sha256"] == content_sha
    producer: dict[str, JsonValue] = {
        "producer_id": _PRODUCER, "producer_configuration_sha256": _CONFIGURATION, "profile_name": _PROFILE,
        "profile_version": 1, "profile_binding_sha256": _PROFILE_BINDING,
    }
    execution = _canonical({
        "schema": _EXECUTION_SCHEMA, "version": 1, "tenant_id": tenant,
        **{key: source[key] for key in (
            "capture_id", "capture_operation_id", "capture_manifest_sha256", "source_receipt_sha256",
            "snapshot_sha256", "subscription_id", "generation",
        )},
        **{key: root[key] for key in ("repository_instance_id", "archive_id", "host_identity", "binding_version")},
        "root_device": root["device"], "root_inode": root["inode"], "member_ordinal": 0,
        "object_id": object_id, "byte_length": len(raw), "raw_content_sha256": raw_sha, "locator_sha256": locator_sha,
        "resource_object": resource, "artifact_id": str(artifact_id), "artifact_version": 1,
        "artifact_content_sha256": content_sha, **producer, "issued_at": issued_text,
        "grant_snapshot_sha256": sha256(_canonical(member_grant)).hexdigest(),
        "issuer_login_oid": grant["login_oid"], "issuer_login_name": grant["login_name"],
    })
    receipt = _canonical({
        "tenant_id": tenant, "issued_at": issued_text,
        "artifact": {
            "artifact_id": str(artifact_id), "artifact_version": 1, "artifact_content_sha256": content_sha,
            "schema_name": _ARTIFACT_SCHEMA, "schema_version": 1, "media_type": "application/octet-stream",
            "content_mode": "INLINE",
        },
        "authentication": {
            "kind": "INTERNAL_PRODUCER", "authority_route": "dayu.capture-evidence-publisher.v1",
            "authority_binding_sha256": _domain_hash("DAYU_CAPTURE_EVIDENCE_AUTHORITY_V1", execution),
            "execution_schema_name": _EXECUTION_SCHEMA, "execution_schema_version": 1,
            "execution_bytes_base64": b64encode(execution).decode("ascii"),
        },
        "producer": producer, "receipt_schema": {"name": _RECEIPT_SCHEMA, "version": 1}, "source_refs": [],
    })
    assert len(execution) <= 8192 and len(receipt) <= 16384
    assert item["producer_receipt_bytes"] == receipt
    assert item["producer_receipt_sha256"] == sha256(receipt).hexdigest()


def _validate_s2(
    item: Row, source: dict[str, JsonValue], grant: dict[str, JsonValue],
    archive_ref: dict[str, JsonValue], locator_sha: str,
) -> None:
    """独立计算原 E、I、M 规范字节并核对实际同一胜出记录。"""
    assert (item["expected_item_count"], item["winner_item_count"], source["member_count"], item["item_ordinal"]) == (1, 1, 1, 0)
    assert (item["bundle_state"], item["bundle_row_version"], item["evidence_bundle_version"]) == ("SEALED", 1, 1)
    assert item["bundle_sealed_at"] == item["bundle_created_at"] == item["item_created_at"]
    assert item["item_bundle_sha256"] == item["evidence_bundle_sha256"]
    tenant, bundle_id = str(item["tenant_id"]), str(item["evidence_bundle_id"])
    capture_id, capture_sha = source["capture_id"], source["capture_manifest_sha256"]
    assert (source["tenant_id"], capture_id) == (tenant, str(item["capture_id"]))
    evidence_at, issued, bundle_at = item["evidence_at"], item["artifact_created_at"], item["bundle_sealed_at"]
    assert isinstance(evidence_at, datetime) and isinstance(issued, datetime) and isinstance(bundle_at, datetime)
    assert _utc(evidence_at) == source["capture_sealed_at"]
    extraction = _canonical({
        "schema": "dayu.capture-document-identity", "version": 1, "kind": "WHOLE_DOCUMENT", "tenant_id": tenant,
        "capture_id": capture_id, "capture_manifest_sha256": capture_sha,
        "member_ordinal": 0, "archive_id": source["archive_id"], "repository_instance_id": source["repository_instance_id"],
        "object_id": archive_ref["object_id"], "byte_length": archive_ref["byte_length"],
        "raw_content_sha256": archive_ref["content_sha256"], "locator_sha256": locator_sha,
    })
    extraction_sha = _domain_hash("DAYU_CAPTURE_EVIDENCE_EXTRACTION_IDENTITY_V1", extraction)
    assert item["extraction_identity_bytes"] == extraction and item["extraction_identity_sha256"] == extraction_sha
    artifact_sha = item["artifact_content_sha256"]
    assert isinstance(artifact_sha, str)
    item_bytes = _canonical({
        "schema": "dayu.capture-evidence-item", "version": 1, "tenant_id": tenant,
        "evidence_bundle_id": bundle_id, "evidence_bundle_version": 1, "item_ordinal": 0,
        "artifact_id": str(item["artifact_id"]), "artifact_version": 1, "artifact_content_sha256": artifact_sha,
        "extraction_identity_sha256": extraction_sha, "evidence_at": _utc(evidence_at),
    })
    item_sha = _domain_hash("DAYU_CAPTURE_EVIDENCE_ITEM_V1", item_bytes)
    assert item["item_sha256"] == item_sha
    manifest = _canonical({
        "schema": _BUNDLE_SCHEMA, "version": 1, "tenant_id": tenant, "evidence_bundle_id": bundle_id,
        "evidence_bundle_version": 1, "capture_id": capture_id, "capture_manifest_sha256": capture_sha,
        "expected_item_count": 1, "items": [{"ordinal": 0, "item_sha256": item_sha}],
    })
    bundle_sha = _domain_hash("DAYU_CAPTURE_EVIDENCE_BUNDLE_V1", manifest)
    assert item["manifest_bytes"] == manifest and item["evidence_bundle_sha256"] == bundle_sha
    receipt_sha = item["producer_receipt_sha256"]
    assert isinstance(receipt_sha, str)
    population = _canonical({
        "bundle_sha256": bundle_sha, "bundle_sealed_at": _utc(bundle_at), "issuer_grant": grant,
        "items": [{"ordinal": 0, "item_sha256": item_sha, "issued_at": _utc(issued), "receipt_sha256": receipt_sha}],
    })
    assert item["population_sha256"] == _domain_hash("DAYU_STAGED_CAPTURE_LIFECYCLE_POPULATION_V1", population)


def read_native_buy_m1_assessment_context(conn: Connection, unit: Row) -> tuple[AssessmentExpectedContext, Row]:
    """读取 Q12 自始引用的 M1 封存证据并重算 S1、S2，任何父键或字节失配均拒绝。"""
    item: Row = dict(conn.execute(_READ, unit).mappings().one())
    source = _object(item["source_wire"])
    root = _object(item["root_wire"])
    grant = _object(item["grant_wire"])
    binding = _object(source["binding"])
    assert binding == grant["approved_binding"] and binding["security_id"] == str(item["security_id"])
    assert sha256(_canonical(binding)).hexdigest() == grant["approved_binding_sha256"]
    members = source["members"]
    assert isinstance(members, list) and len(members) == 1
    member = _object(members[0])
    locator_sha = member["locator_sha256"]
    assert member["ordinal"] == 0 and isinstance(locator_sha, str)
    archive_ref = _object(member["archive_ref"])
    archive_spec = _object(archive_ref["spec"])
    assert archive_ref["content_sha256"] == archive_spec["primary_content_sha256"] == archive_spec["locator_content_sha256"]
    _validate_capture(item, source, archive_ref, locator_sha)
    _validate_s1(item, source, root, grant, archive_ref, locator_sha)
    _validate_s2(item, source, grant, archive_ref, locator_sha)

    experiment, unit_id, candidate, security = (item[key] for key in ("experiment_id", "unit_id", "candidate_id", "security_id"))
    bundle, bundle_sha, horizon = (item[key] for key in ("evidence_bundle_id", "evidence_bundle_sha256", "horizon_id"))
    artifact, artifact_sha = item["artifact_id"], item["artifact_content_sha256"]
    assert isinstance(experiment, UUID) and isinstance(unit_id, UUID) and isinstance(candidate, UUID)
    assert isinstance(security, UUID) and isinstance(bundle, UUID) and isinstance(artifact, UUID)
    assert isinstance(bundle_sha, str) and isinstance(horizon, str) and isinstance(artifact_sha, str)
    return AssessmentExpectedContext(
        experiment, unit_id, candidate, str(security), bundle, 1, bundle_sha, horizon,
        (ExpectedBundleItemV1(0, artifact, 1, artifact_sha),),
    ), item


def validate_retained_m1_bundle(conn: Connection, keys: Row, security: UUID, unit_clock: datetime) -> None:
    """以首次 Q12 的证券和时钟验证持久 M1 胜出，来源或证券失配时抛断言。"""
    assert conn.execute(_ADMIT_BUNDLE, {
        **keys, "security_text": str(security), "unit_clock": unit_clock,
    }).scalar_one(), "M1 evidence was not committed for the exact unit security and time"
