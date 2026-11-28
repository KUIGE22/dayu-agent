"""显式扩展清单的纯解析与精确全集负例；不冒充实库安装验收。"""

from dataclasses import replace
from hashlib import sha256

import pytest

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_extension_manifest import (
    F0ExtensionManifest, F0ExtensionObjectKind, F0ExtensionPhase,
    assert_f0_extension_catalog, read_f0_extension_manifest,
)

_DIGEST = sha256(b"fixed test definition").hexdigest()
_OTHER_DIGEST = sha256(b"drifted test definition").hexdigest()
_B_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_I_DRIFT = "^F0_INSTALLED_CATALOG_CONFLICT$"


def _payload() -> dict[str, JsonValue]:
    """构造明确属于纯单元测试的规范声明，不提供生产授权。

    Args:
        无。
    Returns:
        一个函数、schema 和表的有序测试声明。
    Raises:
        无。
    """
    members: list[JsonValue] = []
    for kind, name, signature in (
        ("function", "test_writer", "dayu_platform.test_writer(uuid, bytea)"),
        ("schema", "dayu_platform", ""), ("table", "test_receipts", ""),
    ):
        members.append({
            "kind": kind, "schema_name": "dayu_platform", "name": name, "signature": signature,
            "owner": "postgres", "ddl_sha256": _DIGEST, "acl_sha256": _DIGEST,
            "prosrc_sha256": _DIGEST if kind == "function" else None,
        })
    return {"format": "DAYU_F0_EXPLICIT_EXTENSION_V1", "extension_id": "unit_test_only", "issuer": "owner", "objects": members}


def _read(payload: dict[str, JsonValue]) -> F0ExtensionManifest:
    """把纯单元值编码后传入解析器，不读写文件或数据库。

    Args:
        payload: 本测试显式构造的 JSON 对象。
    Returns:
        已解析的单元声明；此处摘要仅用于解析测试，不是生产签发。
    Raises:
        PlatformMigrationAdmissionError: 清单无效。
        ValueError: JSON 值不可规范编码。
    """
    raw = canonical_json_bytes(payload)
    return read_f0_extension_manifest(raw, owner_issued_sha256=sha256(raw).hexdigest())


def test_manifest_preserves_full_definition_and_exact_catalog() -> None:
    """参数无；返回无；正确声明逐项相等才通过，字段或摘要失配抛断言。"""
    manifest = _read(_payload())
    assert manifest.extension_id == "unit_test_only"
    assert tuple(member.kind for member in manifest.objects) == (
        F0ExtensionObjectKind.FUNCTION, F0ExtensionObjectKind.SCHEMA, F0ExtensionObjectKind.TABLE,
    )
    function = manifest.objects[0]
    assert function.signature == "dayu_platform.test_writer(uuid, bytea)"
    assert function.owner == "postgres" and function.prosrc_sha256 == _DIGEST
    for phase in F0ExtensionPhase:
        assert_f0_extension_catalog(manifest, tuple(reversed(manifest.objects)), phase=phase)


def test_empty_declaration_only_accepts_empty_extension_set() -> None:
    """参数无；返回无；空声明只能接受空扩展全集，出现实库多余对象即拒绝；失配抛断言。"""
    payload = _payload()
    declared = _read(payload)
    payload["objects"] = []
    empty = _read(payload)
    assert_f0_extension_catalog(empty, (), phase=F0ExtensionPhase.BASELINE)
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_DRIFT):
        assert_f0_extension_catalog(empty, declared.objects, phase=F0ExtensionPhase.BASELINE)


@pytest.mark.parametrize("arguments", ("", "uuid[]", "timestamp with time zone, character varying", "dayu_platform.test_receipts, bytea[]"))
def test_manifest_accepts_canonical_identity_type_arguments(arguments: str) -> None:
    """参数为规范身份类型；返回无；无参、数组、内建多词与复合类型应保留原文，失配抛断言。"""
    payload = _payload()
    members = payload["objects"]
    assert isinstance(members, list) and isinstance(members[0], dict)
    signature = f"dayu_platform.test_writer({arguments})"
    members[0]["signature"] = signature
    assert _read(payload).objects[0].signature == signature


@pytest.mark.parametrize("signature", (
    "dayu_platform.test_writer(uuid); SELECT 1 --)", "dayu_platform.test_writer(uuid,bytea)",
    "dayu_platform.test_writer(uuid, , bytea)", "dayu_platform.test_writer( uuid)",
    "dayu_platform.test_writer(uuid)\n", "dayu_platform.test_writer(uuid\x00)",
))
def test_manifest_rejects_noncanonical_signature_or_sql_tail(signature: str) -> None:
    """参数为签名注入或非规范文本；返回无；即使单测重算摘要也必须拒绝，未拒绝抛断言。"""
    payload = _payload()
    members = payload["objects"]
    assert isinstance(members, list) and isinstance(members[0], dict)
    members[0]["signature"] = signature
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_DRIFT):
        _read(payload)


@pytest.mark.parametrize("fault", (
    "extra-root", "missing-root", "format", "issuer", "extension-id", "objects-shape", "duplicate", "order",
    "extra-field", "missing-field", "kind", "owner", "schema-name", "digest", "body-missing", "signature",
    "schema-identity", "table-signature", "table-body", "non-text",
))
def test_manifest_rejects_closed_shape_and_identity_drift(fault: str) -> None:
    """参数为形状或身份偏离；返回无；即使测试重新计算摘要仍必须拒绝，未拒绝抛断言。"""
    payload = _payload()
    members = payload["objects"]
    assert isinstance(members, list)
    function, schema, table = members
    assert isinstance(function, dict) and isinstance(schema, dict) and isinstance(table, dict)
    if fault == "extra-root":
        payload["unapproved"] = True
    elif fault == "missing-root":
        del payload["issuer"]
    elif fault in ("format", "issuer"):
        payload[fault] = "unapproved"
    elif fault == "extension-id":
        payload["extension_id"] = "../unapproved"
    elif fault == "objects-shape":
        payload["objects"] = {}
    elif fault == "duplicate":
        members.insert(0, dict(function))
    elif fault == "order":
        members.reverse()
    elif fault == "extra-field":
        function["unapproved"] = True
    elif fault == "missing-field":
        del function["owner"]
    elif fault == "kind":
        function["kind"] = "view"
    elif fault == "owner":
        function["owner"] = "postgres; SET ROLE unapproved"
    elif fault == "schema-name":
        function["schema_name"] = "public.unapproved"
    elif fault == "digest":
        function["ddl_sha256"] = "A" * 64
    elif fault == "body-missing":
        function["prosrc_sha256"] = None
    elif fault == "signature":
        function["signature"] = "dayu_platform.other_writer(uuid, bytea)"
    elif fault == "schema-identity":
        schema["name"] = "other_schema"
    elif fault == "table-signature":
        table["signature"] = "uuid"
    elif fault == "table-body":
        table["prosrc_sha256"] = _DIGEST
    else:
        function["name"] = 1
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_DRIFT):
        _read(payload)


@pytest.mark.parametrize("fault", ("digest", "invalid-json", "duplicate-json-field", "noncanonical", "nonfinite"))
def test_manifest_rejects_unissued_or_ambiguous_wire_bytes(fault: str) -> None:
    """参数为发行摘要或线格式偏离；返回无；不允许重复键/空白重编码/非有限值，未拒绝抛断言。"""
    raw = canonical_json_bytes(_payload())
    pin = sha256(raw).hexdigest()
    if fault == "digest":
        pin = _OTHER_DIGEST
    elif fault == "invalid-json":
        raw = b"\xff"
    elif fault == "duplicate-json-field":
        raw = raw.replace(b'{"extension_id":', b'{"issuer":"unapproved","extension_id":', 1)
    elif fault == "nonfinite":
        raw = b'{"objects":NaN}'
    else:
        raw += b"\n"
    if fault != "digest":
        pin = sha256(raw).hexdigest()
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_DRIFT):
        read_f0_extension_manifest(raw, owner_issued_sha256=pin)


@pytest.mark.parametrize("phase", tuple(F0ExtensionPhase))
@pytest.mark.parametrize("fault", ("missing", "extra", "duplicate", "owner", "ddl", "acl", "body", "signature", "schema", "name"))
def test_exact_extension_catalog_rejects_every_identity_or_definition_drift(
    phase: F0ExtensionPhase, fault: str,
) -> None:
    """参数为 B/I 和目录漂移；返回无；多/少/假同名对象必须沿用原错误码，未拒绝抛断言。"""
    manifest = _read(_payload())
    observed = list(manifest.objects)
    function = observed[0]
    if fault == "missing":
        observed.pop()
    elif fault in ("extra", "duplicate"):
        observed.append(function if fault == "duplicate" else replace(function, name="unapproved"))
    elif fault == "owner":
        observed[0] = replace(function, owner="unapproved")
    elif fault == "ddl":
        observed[0] = replace(function, ddl_sha256=_OTHER_DIGEST)
    elif fault == "acl":
        observed[0] = replace(function, acl_sha256=_OTHER_DIGEST)
    elif fault == "body":
        observed[0] = replace(function, prosrc_sha256=_OTHER_DIGEST)
    elif fault == "signature":
        observed[0] = replace(function, signature="dayu_platform.test_writer(text, bytea)")
    elif fault == "schema":
        observed[0] = replace(function, schema_name="unapproved")
    else:
        observed[0] = replace(function, name="unapproved")
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_DRIFT if phase is F0ExtensionPhase.BASELINE else _I_DRIFT):
        assert_f0_extension_catalog(manifest, tuple(observed), phase=phase)
