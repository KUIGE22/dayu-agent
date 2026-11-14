"""用生产 Python Job 请求构造器独立核对代 0 Q77 候选字节。"""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from pathlib import Path
from uuid import UUID

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.jobs import (
    JobEnqueueRequest,
    JobHandlerDescriptor,
    JsonValue,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg

pytestmark = pytest.mark.integration

_CANDIDATE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o15-q77-request-codecs.sql"
_SHA = "73c19363ab22d8714298f2ef32031e1eee76b40c27233b67983a64fff5ae29dd"
_DESCRIPTOR = JobHandlerDescriptor("SHADOW_T1_SETTLEMENT", "investment.shadow-settlement-continuation", 1, 1, 30, 30, 900)
_INPUT = "pg_catalog.jsonb_populate_record(NULL::dayu_platform.settlement_job_request_receipts,CAST(:row AS jsonb))"
_FINGERPRINT = text(f"SELECT dayu_platform._stage_o15_job_request_fingerprint_v1({_INPUT})")
_SEAL = text(f"SELECT r.* FROM dayu_platform._stage_o15_q77_seal_v1({_INPUT}) AS r")


def _params(row: Row) -> dict[str, str]:
    """将测试行按 PostgreSQL 复合类型的 JSON 输入编码。"""
    return {"row": dumps(row, default=str)}


def _wire(row: Row) -> dict[str, JsonValue]:
    """按候选公开字节合同独立生成 Q77 内容 JSON。"""
    wire: dict[str, JsonValue] = {}
    for key, value in row.items():
        if key == "request_receipt_sha256":
            continue
        if key == "payload_bytes":
            assert isinstance(value, str) and value.startswith("\\x")
            wire["payload_bytes_hex"] = value[2:]
        elif isinstance(value, datetime):
            wire[key] = value.isoformat()
        elif isinstance(value, UUID):
            wire[key] = str(value)
        else:
            assert value is None or isinstance(value, (str, int))
            wire[key] = value
    return wire


def _request(value: JsonValue, stamp: datetime) -> Row:
    """使用生产 Job DTO 构造带精确预期指纹的 Q77 候选。"""
    payload = build_canonical_document(value, schema_name=_DESCRIPTOR.payload_schema_name, schema_version=1)
    job = JobEnqueueRequest(_DESCRIPTOR, "fixture-t1:synthetic", payload, stamp, stamp + timedelta(days=1, microseconds=7))
    return {
        "tenant_id": UUID(int=10), "job_run_id": UUID(int=11), "job_definition_id": UUID(int=12),
        "job_type": _DESCRIPTOR.job_type, "payload_schema_name": _DESCRIPTOR.payload_schema_name,
        "payload_schema_version": _DESCRIPTOR.payload_schema_version, "max_attempts": _DESCRIPTOR.max_attempts,
        "retry_base_seconds": _DESCRIPTOR.retry_base_seconds, "retry_max_seconds": _DESCRIPTOR.retry_max_seconds,
        "lease_duration_seconds": _DESCRIPTOR.lease_duration_seconds, "idempotency_key": job.idempotency_key,
        "canonical_job_document_schema_name": payload.schema_name,
        "canonical_job_document_schema_version": payload.schema_version, "payload_bytes": "\\x" + payload.canonical_bytes.hex(),
        "payload_sha256": payload.sha256, "original_available_at": job.available_at, "deadline_at": job.deadline_at,
        "request_fingerprint": job_enqueue_request_fingerprint(job), "request_identity_sha256": "c" * 64,
        "request_receipt_version": 1, "created_at": stamp - timedelta(seconds=1),
    }


def _assert_sealed(conn: Connection, row: Row) -> None:
    """独立生成 UUIDv8 与完整行摘要，并验证相同输入重算不漂移。"""
    sealed = dict(conn.execute(_SEAL, _params(row)).mappings().one())
    tenant, job, identity = (row[key] for key in ("tenant_id", "job_run_id", "request_identity_sha256"))
    assert isinstance(tenant, UUID) and isinstance(job, UUID) and isinstance(identity, str)
    seed = b"DAYU_STAGED_O15_Q77_RECEIPT_ID_V1\0" + tenant.bytes + job.bytes + bytes.fromhex(identity) + (1).to_bytes(8)
    digest = bytearray(sha256(b"DAYU_ECONOMIC_UUID8_V1\0" + seed).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    receipt_id = UUID(bytes=bytes(digest))
    wire = dumps(_wire({**row, "request_receipt_id": receipt_id}), ensure_ascii=False,
                 sort_keys=True, separators=(",", ":")).encode()
    expected = sha256(b"DAYU_STAGED_O15_Q77_RECEIPT_CONTENT_V1\0" + wire).hexdigest()
    assert (sealed["request_receipt_id"], sealed["request_receipt_sha256"]) == (receipt_id, expected)
    assert dict(conn.execute(_SEAL, _params(row)).mappings().one()) == sealed


def test_q77_canonical_job_fingerprint_matches_production_python(normal_settlement_pg: Engine) -> None:
    """核对完整 Python 指纹、时区与微秒，拒绝重算摘要的非法 payload。"""
    with normal_settlement_pg.begin() as conn:
        raw = _CANDIDATE.read_bytes()
        assert sha256(raw).hexdigest() == _SHA
        conn.exec_driver_sql(raw.decode(), execution_options={"no_parameters": True})
        conn.exec_driver_sql("SET LOCAL TimeZone='Asia/Shanghai'")
        value: JsonValue = {"obligation_id": str(UUID(int=1)), "synthetic": ["操作-é\b\t\n\r\f\u001f ", 6]}
        stamp = datetime(2026, 11, 14, 1, 2, 3, tzinfo=UTC)
        row = _request(value, stamp)
        fraction = _request(value, stamp + timedelta(microseconds=4))
        chunks: list[JsonValue] = ["a" * 128 for _ in range(500)]
        overhead = len(dumps({"x": chunks + [""]}, separators=(",", ":")).encode())
        boundary = _request({"x": chunks + ["a" * (65536 - overhead)]}, stamp)
        for candidate in (row, fraction, boundary):
            assert conn.execute(_FINGERPRINT, _params(candidate)).scalar_one() == candidate["request_fingerprint"]
            _assert_sealed(conn, candidate)
        for invalid in (
            b'{"z": 1}', b'{"a":1,"a":2}', b'{"z":1,"a":2}', b'{"x":[{"ToKeN":null}]}', b'{"x":1.0}',
            b'{"x":"\\u000a"}', b'{"x":"\\u0000"}', b'[]', '{"x":"e\u0301"}'.encode(),
            *(('{' + dumps(key) + ':null}').encode() for key in ("PASSWORD", "SeCrEt", "AUTHORIZATION", "COOKIE", "API_KEY")),
            b'{"x":"' + b"a" * (65537 - len(b'{"x":""}')) + b'"}',
        ):
            hostile = {**row, "payload_bytes": "\\x" + invalid.hex(), "payload_sha256": sha256(invalid).hexdigest()}
            with pytest.raises(DBAPIError) as invalid_payload, conn.begin_nested():
                conn.execute(_FINGERPRINT, _params(hostile))
            assert isinstance(invalid_payload.value.orig, CheckViolation)
        for changes in ({"retry_max_seconds": 31}, {"canonical_job_document_schema_version": 2},
                        {"payload_sha256": "f" * 64}, {"request_fingerprint": "f" * 64},
                        {"idempotency_key": "\tfixture"}, {"idempotency_key": "fixture\u00a0"},
                        {"idempotency_key": "e\u0301"}):
            with pytest.raises(DBAPIError, match="SETTLEMENT_JOB_REQUEST_IDENTITY_MISMATCH") as invalid_identity, conn.begin_nested():
                conn.execute(_SEAL, _params({**row, **changes}))
            assert isinstance(invalid_identity.value.orig, CheckViolation)
