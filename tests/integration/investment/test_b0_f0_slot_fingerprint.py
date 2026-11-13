"""在独占 PostgreSQL 上逐字比较 F0 slot 指纹的冻结向量。"""

import json
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from typing import TypedDict

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._f0_backfill import (
    _SLOT_CANONICAL_UTF8,
    _SLOT_FINGERPRINT,
    _SLOT_PREIMAGE,
)
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster

pytestmark = pytest.mark.integration

_VECTORS_PATH = Path(__file__).with_name("fixtures") / "b0_f0_slot_fingerprint_vectors.json"
_VECTORS_SHA256 = "dff4f1cd60487c935e25fc4edee90dd46c0964c077376d8e380ca2b81815c12e"
_SLOT = text(f"""
    WITH canonical AS (
        SELECT {_SLOT_CANONICAL_UTF8} AS canonical_utf8
        FROM (
            SELECT CAST(:tenant_id AS uuid) AS tenant_id,
                   CAST(:job_run_id AS uuid) AS job_run_id,
                   CAST(:correlation_id AS uuid) AS id,
                   CAST(:reserved_host_run_id AS text) AS reserved_host_run_id
        ) AS c
        CROSS JOIN (
            SELECT CAST(:original_invocation_attempt_id AS uuid) AS id,
                   CAST(:original_invocation_attempt_fence AS bigint) AS fence,
                   CAST(:original_invocation_attempt_token_sha256 AS character(64)) AS lease_token_sha256
        ) AS a
    ), framed AS (
        SELECT canonical_utf8, {_SLOT_PREIMAGE} AS preimage FROM canonical
    )
    SELECT pg_catalog.encode(canonical_utf8, 'hex'),
           pg_catalog.encode(preimage, 'hex'),
           {_SLOT_FINGERPRINT}
    FROM framed
""")


class _SlotVector(TypedDict):
    """冻结向量中用于数据库对照的字段。"""

    name: str
    input: dict[str, str | int]
    canonical_utf8_hex: str
    full_preimage_hex: str
    sha256: str


def _decode_vectors(raw: bytes) -> list[_SlotVector]:
    """从冻结文件解码实际参与数据库对照的字段。

    Args:
        raw: 已核对摘要的完整 JSON 字节。

    Returns:
        字段类型已核对的 slot 指纹向量。

    Raises:
        AssertionError: JSON 向量结构或字段类型不符。
        KeyError: 必填字段缺失。
        ValueError: JSON 无法解码。
    """
    payload: JsonValue = json.loads(raw)
    assert isinstance(payload, list)
    vectors: list[_SlotVector] = []
    for value in payload:
        assert isinstance(value, dict)
        input_fields = value["input"]
        assert isinstance(input_fields, dict)
        inputs: dict[str, str | int] = {}
        for key, field in input_fields.items():
            assert isinstance(field, str) or type(field) is int
            inputs[key] = field
        name, canonical, preimage, digest = (
            value["name"], value["canonical_utf8_hex"], value["full_preimage_hex"], value["sha256"],
        )
        assert isinstance(name, str) and isinstance(canonical, str)
        assert isinstance(preimage, str) and isinstance(digest, str)
        vectors.append({
            "name": name, "input": inputs, "canonical_utf8_hex": canonical,
            "full_preimage_hex": preimage, "sha256": digest,
        })
    return vectors


@pytest.fixture
def slot_pg() -> Iterator[Engine]:
    """提供固定版本的独占原 0008 数据库，启动或清理失败时传播异常。"""

    yield from _original_cluster()


def test_f0_slot_fingerprint_matches_frozen_vectors(slot_pg: Engine) -> None:
    """参数为隔离数据库，逐字核对全部 12 个向量，漂移时抛断言异常。"""

    raw = _VECTORS_PATH.read_bytes()
    assert sha256(raw).hexdigest() == _VECTORS_SHA256
    vectors = _decode_vectors(raw)
    assert len(vectors) == 12
    with slot_pg.connect() as conn, conn.begin():
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert conn.exec_driver_sql("SHOW server_encoding").scalar_one() == "UTF8"
        for vector in vectors:
            values = {key: value for key, value in vector["input"].items() if key != "schema_version"}
            assert vector["input"]["schema_version"] == 1
            row = conn.execute(_SLOT, values).one()
            assert tuple(row) == (
                vector["canonical_utf8_hex"], vector["full_preimage_hex"], vector["sha256"],
            ), vector["name"]
