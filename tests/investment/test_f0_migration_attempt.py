"""核对首次 B5 attempt 文件的规范字节、独占写入和故障边界。"""

from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from uuid import UUID

import pytest

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations import _f0_migration_attempt as attempt_store
from dayu.investment.storage.migrations._f0_arc_slots import _ORIGINAL
from dayu.investment.storage.migrations._f0_baseline_relations import _EXPECTED
from dayu.investment.storage.migrations._f0_empty_start import _EMPTY, _EMPTY_PREIMAGE
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _EMPTY_ALEMBIC_SOURCES,
    _PRE_EMPTY_ALEMBIC_SOURCES,
    F0MigrationAttempt,
    F0MigrationAttemptSources,
    read_f0_migration_attempt,
    write_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_migration_preimage import validate_f0_migration_preimage
from dayu.investment.storage.migrations._migration_authority_carrier import (
    _DDL_SHA256,
    _F0_REVISION,
    CarrierIdentity,
)

_OPERATION = UUID("2417c6d2-a423-483e-85a3-2598fa6bd671")
_OTHER_OPERATION = UUID("86571da3-f163-479e-be0a-9ac4f21e86f2")
_SOURCES = F0MigrationAttemptSources("a" * 64, "b" * 64, "c" * 64, "d" * 64)
_CARRIER = CarrierIdentity(UUID(int=10), UUID(int=11), "123456789", 42, "合成库", 10, "postgres",
                           16500, 16501, 42, "981", _DDL_SHA256, "e" * 64)
_REQUIRED = "^MIGRATION_AUTHORITY_ANCHOR_REQUIRED$"
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"


def _baseline() -> bytes:
    """构造闭合形状的合成 B，用于独立文件测试。"""
    acl: dict[str, JsonValue] = {"raw_acl": None, "grants": [], "columns": [], "attribute_acls": []}
    attrs: list[JsonValue] = [
        [
            n, name, False, 2950, formatted, not_null, default,
            {"attnum": n, "attname": name, "attisdropped": False, "attrelid": "16600", "atttypid": "2950"},
        ]
        for n, (name, formatted, not_null, default) in enumerate(_ORIGINAL, 1)
    ]
    relations: list[JsonValue] = []
    for n, (name, private) in enumerate(_EXPECTED, 1):
        relation_oid = 16600 if name == "agent_run_correlations" else 16700 + n
        relations.append({
            "name": name, "relation_oid": relation_oid, "rowtype_oid": relation_oid + 1000, "owner_oid": 10,
            "rls_enabled": private, "rls_forced": private, "columns": [], "constraints": [], "indexes": [],
            "policies": [], "triggers": [], "acl": acl,
        })
    return canonical_json_bytes({
        "database_oid": 42,
        "sources": _SOURCES.receipt_fields()["historical"],
        "relations": relations,
        "routines": [],
        "schema_acl": {
            "oid": 16400, "owner_oid": 10, "app_oid": 16401, "audit_oid": 16402,
            "grants": [], "raw_acl": None, "default_acls_absent": True,
        },
        "version": {
            "head": "0008_candidate_intake", "schema_oid": 2200, "schema_owner_oid": 6171,
            "schema_raw_acl": None, "relation_oid": 16550, "rowtype_oid": 16551, "owner_oid": 10,
            "column": {
                "number": 1, "name": "version_num", "type_oid": 1043, "type_modifier": 36,
                "collation_oid": 100, "formatted_type": "character varying(32)",
                "not_null": True, "default_sql": None,
            },
            "primary_key": {
                "name": "alembic_version_pkc", "kind": "p", "definition": "PRIMARY KEY (version_num)",
                "oid": 16552, "referenced_relation_oid": 0, "index_oid": 16553, "ri_trigger_oids": [],
            },
            "primary_index": {"name": "alembic_version_pkc", "definition": "synthetic", "oid": 16553},
            "acl": acl,
        },
        "arc_slots": {"relation_oid": 16600, "rowtype_oid": 17600, "max_attnum": len(attrs), "attributes": attrs},
    })


@pytest.fixture
def attempt() -> F0MigrationAttempt:
    """提供不含真实业务数据的已校验文件样本。"""
    preimage = validate_f0_migration_preimage({
        "job_runs": [], "job_attempts": [], "job_leases": [], "agent_run_correlations": [],
    })
    return F0MigrationAttempt(_OPERATION, _CARRIER, _CARRIER.receipt_id, _SOURCES, _baseline(), preimage, os.geteuid())


@pytest.fixture
def anchor(tmp_path: Path) -> Path:
    """提供绝对、直属目录权限为 0700 的固定锚路径。"""
    parent = tmp_path.resolve() / "authority"
    parent.mkdir(mode=0o700)
    return parent / "anchor.json"


def _target(anchor: Path, operation: UUID = _OPERATION) -> Path:
    """返回测试操作的 attempt 文件。"""
    return anchor.parent / "attempts" / f"{operation}.json"


def _read(
    anchor: Path, operation: UUID = _OPERATION, *, target: str = _F0_REVISION,
    carrier: CarrierIdentity = _CARRIER, sources: F0MigrationAttemptSources = _SOURCES,
) -> F0MigrationAttempt:
    """以测试配置调用显式 UUID 读回。"""
    return read_f0_migration_attempt(anchor, operation, resolved_target=target, carrier=carrier, source_hashes=sources)


@pytest.mark.parametrize(
    ("old_sources", "supported"),
    (*(pytest.param(sources, False) for sources in _PRE_EMPTY_ALEMBIC_SOURCES),
     pytest.param(_EMPTY_ALEMBIC_SOURCES, True, id="previous-empty-release")),
)
def test_empty_attempt_accepts_only_source_releases_with_empty_support(
    anchor: Path, attempt: F0MigrationAttempt, old_sources: F0MigrationAttemptSources, supported: bool,
) -> None:
    """兼容支持空库的上一版来源，拒绝更旧来源生成的 EMPTY 尝试。"""
    empty = replace(
        attempt,
        upgrade_start_head=_EMPTY,
        authority_preimage=_EMPTY_PREIMAGE,
        start_catalog_bytes=canonical_json_bytes({
            "database_oid": _CARRIER.database_oid, "head": _EMPTY, "version_table_present": False,
            "platform_schema_present": False, "platform_roles": [],
            "public_schema": {"oid": 2200, "owner_oid": 6171, "raw_acl": None},
        }),
    )
    write_f0_migration_attempt(anchor, empty)
    target = _target(anchor)
    assert _read(anchor) == empty
    forged = json.loads(target.read_bytes())
    forged["sources"] = old_sources.receipt_fields()
    target.write_bytes(attempt_store._canonical(forged))
    if supported:
        assert read_f0_migration_attempt(
            anchor, _OPERATION, resolved_target=_F0_REVISION, carrier=_CARRIER,
            source_hashes=_SOURCES, allow_previous_alembic=True,
        ) == replace(empty, source_hashes=old_sources)
    else:
        with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
            read_f0_migration_attempt(
                anchor, _OPERATION, resolved_target=_F0_REVISION, carrier=_CARRIER,
                source_hashes=_SOURCES, allow_previous_alembic=True,
            )


def test_attempt_round_trip_exact_bytes_and_sync_order(
    anchor: Path, attempt: F0MigrationAttempt, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """短写正确续写，返回前按文件、attempts、直属目录顺序同步。"""
    original_write = os.write
    original_sync = os.fsync
    sizes: list[int] = []
    synced_inodes: list[int] = []

    def short_write(descriptor: int, payload: bytes | memoryview) -> int:
        sizes.append(len(payload))
        return original_write(descriptor, payload[:257])

    def trace_sync(descriptor: int) -> None:
        synced_inodes.append(os.fstat(descriptor).st_ino)
        original_sync(descriptor)

    with monkeypatch.context() as patch:
        patch.setattr(os, "write", short_write)
        patch.setattr(os, "fsync", trace_sync)
        write_f0_migration_attempt(anchor, attempt)
    target = _target(anchor)
    raw = target.read_bytes()
    assert len(sizes) > 1 and sizes[0] == len(raw)
    assert synced_inodes == [target.stat().st_ino, target.parent.stat().st_ino, anchor.parent.stat().st_ino]
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert raw == json.dumps(json.loads(raw), ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()
    assert "合成库".encode() in raw
    assert _read(anchor) == attempt
    assert "status" not in json.loads(raw)


@pytest.mark.parametrize("failed_sync", [1, 2, 3])
def test_attempt_sync_failure_preserves_exclusive_uuid(
    anchor: Path, attempt: F0MigrationAttempt, monkeypatch: pytest.MonkeyPatch, failed_sync: int,
) -> None:
    """在三处同步失败时中止写入调用并保留原文件，禁止同 UUID 再写。"""
    count = 0
    original_sync = os.fsync

    def fail(descriptor: int) -> None:
        nonlocal count
        count += 1
        if count == failed_sync:
            raise OSError("synthetic fsync failure")
        original_sync(descriptor)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail)
        with pytest.raises(PlatformMigrationAdmissionError, match=_REQUIRED):
            write_f0_migration_attempt(anchor, attempt)
    target = _target(anchor)
    before = sha256(target.read_bytes()).digest()
    with pytest.raises(PlatformMigrationAdmissionError, match=_REQUIRED):
        write_f0_migration_attempt(anchor, attempt)
    assert sha256(target.read_bytes()).digest() == before


def test_attempt_write_failure_preserves_partial_evidence(
    anchor: Path, attempt: F0MigrationAttempt, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实部分写入后故障，随后指定 UUID 读回拒绝该不完整文件。"""
    original_write = os.write
    calls = 0

    def partial_then_fail(descriptor: int, payload: bytes | memoryview) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            return original_write(descriptor, payload[:31])
        raise OSError("synthetic write failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "write", partial_then_fail)
        with pytest.raises(PlatformMigrationAdmissionError, match=_REQUIRED):
            write_f0_migration_attempt(anchor, attempt)
    assert len(_target(anchor).read_bytes()) == 31
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read(anchor)


@pytest.mark.parametrize("unsafe", ["mode", "link", "symlink", "directory"])
def test_attempt_unsafe_paths_rejected(anchor: Path, attempt: F0MigrationAttempt, unsafe: str) -> None:
    """拒绝越权权限、硬链接、软链接或伪造目录。"""
    write_f0_migration_attempt(anchor, attempt)
    target = _target(anchor)
    other = anchor.parent / "untrusted"
    if unsafe == "mode":
        target.chmod(0o644)
    elif unsafe == "link":
        os.link(target, other)
    elif unsafe == "symlink":
        target.rename(other)
        target.symlink_to(other)
    else:
        target.parent.rename(other)
        target.parent.symlink_to(other, target_is_directory=True)
    with pytest.raises(PlatformMigrationAdmissionError, match=_REQUIRED):
        _read(anchor)


def test_attempt_uses_exact_uuid_target_identity_and_source(anchor: Path, attempt: F0MigrationAttempt) -> None:
    """读回指定 UUID，拒绝复制文件和不同目标、锚身份或源码。"""
    write_f0_migration_attempt(anchor, attempt)
    with pytest.raises(PlatformMigrationAdmissionError, match=_REQUIRED):
        _read(anchor, _OTHER_OPERATION)
    duplicate = _target(anchor, _OTHER_OPERATION)
    duplicate.write_bytes(_target(anchor).read_bytes())
    duplicate.chmod(0o600)
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read(anchor, _OTHER_OPERATION)
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read(anchor, target="head")
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read(anchor, carrier=replace(_CARRIER, database_name="different"))
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read(anchor, sources=replace(_SOURCES, env_sha256="f" * 64))


@pytest.mark.parametrize("field,value", [
    ("format_version", True),
    ("direction", "DOWN"),
    ("trusted_prior_receipt_id", str(_OTHER_OPERATION)),
    ("authority_preimage", {"job_runs": [], "unexpected": []}),
    ("status", "COMMITTED"),
])
def test_attempt_rejects_canonical_but_invalid_record(
    anchor: Path, attempt: F0MigrationAttempt, field: str, value: JsonValue,
) -> None:
    """规范 JSON 仍须符合闭合字段、允许的阶段和 P 前驱。"""
    write_f0_migration_attempt(anchor, attempt)
    target = _target(anchor)
    data = json.loads(target.read_bytes())
    data[field] = value
    target.write_bytes(attempt_store._canonical(data))
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read(anchor)
