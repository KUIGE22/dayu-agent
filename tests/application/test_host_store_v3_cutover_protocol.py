"""L0纯wire及真实owned metadata/fsync/WAL/子进程恢复；绝不读取业务数据。"""

from __future__ import annotations

import hashlib
import fcntl
import base64
import ast
import inspect
import json
import os
import select
import signal
import sqlite3
import struct
import subprocess
import sys
from dataclasses import fields, replace
from pathlib import Path
from typing import Literal, TypeAlias

import pytest

from dayu.contracts.official_launcher_evidence import build_official_launcher_registry_snapshot_v1
from dayu.host import host_store_v3_cutover_protocol as p
from dayu.host import host_store_v3_quiescence as q
from dayu.host import host_store_v3_quiescence_evidence as e
from dayu.contracts.official_launcher_evidence import OfficialLauncherRegistrySnapshotV1
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenanceScopeV1,
    HostStoreMaintenanceMarkerV1,
    build_host_store_maintenance_marker_v1,
    establish_host_store_private_creation_umask_authority_v1,
    publish_host_store_maintenance_marker_v1,
    resolve_host_store_maintenance_scope,
)

pytestmark = pytest.mark.unit
_JSON: TypeAlias = None | bool | int | str | list["_JSON"] | dict[str, "_JSON"]
_ERRORS = {
    "OUTER_CODEC_INVALID": (
        "SCHEMA_INVALID",
        "CANONICAL_INVALID",
        "FIELD_INVALID",
        "HASH_MISMATCH",
        "CONTEXT_MISMATCH",
    ),
    "OUTER_BINDING_INVALID": (
        "ROOT_INVALID",
        "SCOPE_INVALID",
        "TARGET_IDENTITY_INVALID",
        "HANDLE_INVALID",
        "PID_INVALID",
        "LEASE_BUSY",
        "FORMAT_INVALID",
        "PREPARATION_REQUIRED",
        "CLOSED_ATTEMPT",
        "MONOTONIC_EPOCH_MISMATCH",
    ),
    "OUTER_CREATE_CONFLICT": (
        "REQUEST_BYTES_CONFLICT",
        "PREPARATION_BYTES_CONFLICT",
        "ABORT_BYTES_CONFLICT",
        "UNFINISHED_SCOPE_ATTEMPT",
        "EXPECTED_PREDECESSOR_MISMATCH",
    ),
    "OUTER_DURABILITY_UNPROVEN": ("COMMIT_UNKNOWN", "NAMESPACE_SYNC_FAILED", "EXACT_READBACK_FAILED", "CLOSE_FAILED"),
}


def test_exact_public_surface_fixed_ddl_and_no_activation_at_import() -> None:
    """独立AST核L0公开面/固定DDL/依赖方向，import不打开文件或SQLite。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: API、字面DDL或静态副作用边界不符。
    """
    expected = (
        "open_host_store_cutover_control_v2",
        "HostStoreCutoverControlV2",
        "HostStoreCutoverControlLeaseV2",
        "HostStoreCutoverTargetV2",
        "HostStoreCutoverAcceptedInputsV2",
        "HostStoreCutoverOuterRequestV2",
        "HostStoreCutoverOuterPreparationV2",
        "HostStoreCutoverOuterAbortV2",
        "HostStoreCutoverOuterReadyV2",
        "HostStoreCutoverOuterReadbackV2",
        "HostStoreCutoverOuterErrorV2",
        "build_host_store_cutover_outer_request_v2",
        "build_host_store_cutover_outer_preparation_v2",
        "build_host_store_cutover_outer_abort_v2",
        "HostStoreCutoverOuterRecordV2",
        "encode_host_store_cutover_outer_record_v2",
        "decode_host_store_cutover_outer_record_v2",
    )
    assert tuple(p.__all__) == expected
    source = Path(p.__file__).read_text()
    tree = ast.parse(source)
    ddl = next(
        n.value.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "_DDL" for t in n.targets)
        and isinstance(n.value, ast.Constant)
    )
    assert type(ddl) is str
    assert (
        hashlib.sha256(ddl.encode()).hexdigest() == "a18c34d7b50b37bef349f8f21f23ab4400d3e5e6bfbf55972a371e0753e9225c"
    )
    assert ddl.count("CREATE TABLE ") == 5 and ddl.count("CREATE TRIGGER ") == 11
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module is not None and not node.module.startswith(("dayu.service", "dayu.cli", "dayu.runtime"))
            assert all(not x.name.startswith("_") for x in node.names)
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            assert name not in ("os.umask", "uuid.uuid4", "secrets.token_bytes", "eval", "exec", "getattr", "hasattr")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assert node.returns is not None
            assert all(
                a.annotation is not None
                for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                if a.arg != "self"
            )
    for public in tree.body:
        if isinstance(public, (ast.FunctionDef, ast.ClassDef)):
            continue
        assert not any(
            isinstance(n, ast.Call) and ast.unparse(n.func) in ("os.open", "sqlite3.connect", "_connect")
            for n in ast.walk(public)
        )
    for builder in (
        p.build_host_store_cutover_outer_request_v2,
        p.build_host_store_cutover_outer_preparation_v2,
        p.build_host_store_cutover_outer_abort_v2,
    ):
        assert all(
            v.kind is inspect.Parameter.KEYWORD_ONLY and v.default is inspect.Parameter.empty
            for v in inspect.signature(builder).parameters.values()
        )


def test_factory_bad_authority_is_rejected_before_filesystem() -> None:
    """真正错nominal权限先拒绝，路径不存在不产生创建副作用。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错authority未在第一次资源访问前拒绝。
    """
    args = inspect.signature(p.open_host_store_cutover_control_v2).bind(
        workspace_root=Path("/synthetic-never-open"), maintenance_scope=None, private_creation_umask_authority=None
    )
    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
        p.open_host_store_cutover_control_v2(*args.args, **args.kwargs)


def _accepted() -> p.HostStoreCutoverAcceptedInputsV2:
    """创建明确合成的七个pin；返回DTO，无外部资源或信任声明。

    Args:
        无。
    Returns:
        本函数概览所述的 p.HostStoreCutoverAcceptedInputsV2 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    return p.HostStoreCutoverAcceptedInputsV2(
        p0_accepted_implementation_sha256="1" * 64,
        f0_core_accepted_implementation_sha256="2" * 64,
        f0_deployment_accepted_implementation_sha256="3" * 64,
        f0_deployment_install_receipt_sha256="4" * 64,
        static_schema_identity_sha256="5" * 64,
        static_handler_identity_sha256="6" * 64,
        static_deployment_identity_sha256="7" * 64,
    )


def _workspace_sha(workspace: Path) -> str:
    """独立stdlib V9 framing，仅观察测试拥有的目录metadata。

    Args:
        workspace: 本次已绑定的workspace目录。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    info = workspace.stat()
    values = (
        str(workspace).encode(),
        str(os.geteuid()).encode(),
        str(os.getegid()).encode(),
        str(info.st_dev).encode(),
        str(info.st_ino).encode(),
        b"DIRECTORY",
        f"{info.st_mode & 0o7777:04o}".encode(),
    )
    return hashlib.sha256(
        b"DAYU_HOST_STORE_PARENT_IDENTITY_V1\0" + b"".join(struct.pack(">I", len(v)) + v for v in values)
    ).hexdigest()


def _request(
    workspace: Path = Path("/synthetic"), scope: HostStoreMaintenanceScopeV1 | None = None, outer: bytes = b"A" * 16
) -> p.HostStoreCutoverOuterRequestV2:
    """产生合成完整intent；无真实scope时只是pure wire向量。

    Args:
        workspace: 本次已绑定的workspace目录。
        scope: 已验证的维护范围或其精确摘要。
        outer: 签名明确列出的outer字段；语义见本函数概览。
    Returns:
        本函数概览所述的 p.HostStoreCutoverOuterRequestV2 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    target = p.HostStoreCutoverTargetV2(
        os_family="MACOS" if sys.platform == "darwin" else "LINUX",
        workspace_root=workspace,
        workspace_identity_sha256=_workspace_sha(workspace) if scope is not None else "8" * 64,
        db_path=workspace / ".dayu/host/dayu_host.db",
        database_identity_sha256=scope.database_observation_identity_sha256 if scope else "9" * 64,
        parent_path=workspace / ".dayu/host",
        parent_identity_sha256=scope.parent_identity_sha256 if scope else "a" * 64,
        scope_sha256=scope.scope_sha256 if scope else "b" * 64,
    )
    return p.build_host_store_cutover_outer_request_v2(
        outer_attempt_id=outer,
        target=target,
        accepted=_accepted(),
        nonce=b"N" * 32,
        marker_created_at_utc_us=1,
        marker_expires_at_utc_us=1_000_001,
    )


def _marker(request: p.HostStoreCutoverOuterRequestV2) -> HostStoreMaintenanceMarkerV1:
    """用P0 public builder产生合成marker，不依赖L0私有hashhelper。

    Args:
        request: 完整外层意图或其纯P0投影。
    Returns:
        本函数概览所述的 HostStoreMaintenanceMarkerV1 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    a = request.accepted
    return build_host_store_maintenance_marker_v1(
        scope_sha256=request.target.scope_sha256,
        cutover_execution_id=request.outer_attempt_id,
        request_nonce_sha256=hashlib.sha256(request.nonce).hexdigest(),
        p0_accepted_implementation_sha256=a.p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=a.f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=a.f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=a.f0_deployment_install_receipt_sha256,
        created_at_utc_us=request.marker_created_at_utc_us,
        expires_at_utc_us=request.marker_expires_at_utc_us,
    )


def _preparation(request: p.HostStoreCutoverOuterRequestV2) -> p.HostStoreCutoverOuterPreparationV2:
    """构造纯合成typed R0和固定issue/epoch，未声称真实launcher观察。

    Args:
        request: 完整外层意图或其纯P0投影。
    Returns:
        本函数概览所述的 p.HostStoreCutoverOuterPreparationV2 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    snapshot = build_official_launcher_registry_snapshot_v1(
        os_family=request.target.os_family,
        generation=0,
        discovery_source_count=6,
        discovery_source_root_sha256="c" * 64,
        members=(),
    )
    return p.build_host_store_cutover_outer_preparation_v2(
        outer_attempt_id=request.outer_attempt_id,
        outer_request_sha256=request.outer_request_sha256,
        marker_sha256=_marker(request).marker_sha256,
        official_launcher_registry=snapshot,
        issued_at_utc_us=2,
        expires_at_utc_us=request.marker_expires_at_utc_us,
        issued_monotonic_ns=10,
        expires_monotonic_ns=10 + (request.marker_expires_at_utc_us - 2) * 1000,
        monotonic_epoch_identity_sha256="d" * 64,
    )


def _abort(
    request: p.HostStoreCutoverOuterRequestV2, preparation: p.HostStoreCutoverOuterPreparationV2 | None = None
) -> p.HostStoreCutoverOuterAbortV2:
    """构造真实current-head audit引用，默认明确operator abort。

    Args:
        request: 完整外层意图或其纯P0投影。
        preparation: 已固定的准备记录。
    Returns:
        本函数概览所述的 p.HostStoreCutoverOuterAbortV2 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    return p.build_host_store_cutover_outer_abort_v2(
        outer_attempt_id=request.outer_attempt_id,
        outer_request_sha256=request.outer_request_sha256,
        scope_sha256=request.target.scope_sha256,
        expected_state="PREPARED" if preparation else "OUTER_CREATED",
        expected_state_sha256=preparation.preparation_sha256 if preparation else request.outer_request_sha256,
        reason="OPERATOR_ABORT",
    )


def _wire(record: p.HostStoreCutoverOuterRecordV2) -> bytes:
    """仅调用public encoder；返回canonical bytes或原错误。

    Args:
        record: 待核验的完整不可变记录。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    return p.encode_host_store_cutover_outer_record_v2(record)


def _oracle_hash(body: dict[str, _JSON], domain: str) -> str:
    """独立stdlib canonical/framing oracle，不调用生产AST或hashhelper。

    Args:
        body: 不包含自身摘要的完整typed字段。
        domain: 固定ASCII域分离标签。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(domain.encode() + b"\0" + struct.pack(">I", len(raw)) + raw).hexdigest()


def _goldens() -> tuple[bytes, bytes, bytes]:
    """独立literal字段、neutral冻结向量与stdlib framing构造三个完整黄金字节。

    Args:
        无。
    Returns:
        本函数概览所述的 tuple[bytes, bytes, bytes] 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    request: dict[str, _JSON] = {
        "schema_name": "HOST_STORE_CUTOVER_OUTER_REQUEST_V2",
        "schema_version": 2,
        "outer_attempt_id": "41" * 16,
        "nonce": "4e" * 32,
        "marker_created_at_utc_us": 1,
        "marker_expires_at_utc_us": 1000001,
        "accepted": dict(
            zip(
                (
                    "p0_accepted_implementation_sha256",
                    "f0_core_accepted_implementation_sha256",
                    "f0_deployment_accepted_implementation_sha256",
                    "f0_deployment_install_receipt_sha256",
                    "static_schema_identity_sha256",
                    "static_handler_identity_sha256",
                    "static_deployment_identity_sha256",
                ),
                (str(i) * 64 for i in range(1, 8)),
            )
        ),
        "target": {
            "os_family": "MACOS",
            "workspace_root": "/synthetic",
            "workspace_identity_sha256": "8" * 64,
            "db_path": "/synthetic/.dayu/host/dayu_host.db",
            "database_identity_sha256": "9" * 64,
            "parent_path": "/synthetic/.dayu/host",
            "parent_identity_sha256": "a" * 64,
            "scope_sha256": "b" * 64,
        },
    }
    request_sha = _oracle_hash(request, "DAYU_HOST_STORE_CUTOVER_OUTER_REQUEST_V2")
    assert request_sha == "f5afa26f1a829bcb6a1d95296d1f191eb83afaf5be38034e28e8f6b6cd096561"
    request["outer_request_sha256"] = request_sha
    # 以下empty snapshot是已冻结neutral contract的独立literal，不调用其encoder。
    preparation: dict[str, _JSON] = {
        "schema_name": "HOST_STORE_CUTOVER_OUTER_PREPARATION_V2",
        "schema_version": 2,
        "outer_attempt_id": "41" * 16,
        "outer_request_sha256": request_sha,
        "marker_sha256": "45e0d5839596064e42438b0f727f3f913ca62723492c730450ac34de1439ed7c",
        "issued_at_utc_us": 2,
        "expires_at_utc_us": 1000001,
        "issued_monotonic_ns": 10,
        "expires_monotonic_ns": 999999010,
        "monotonic_epoch_identity_sha256": "d" * 64,
        "official_launcher_registry": {
            "schema_name": "OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1",
            "schema_version": 1,
            "os_family": "MACOS",
            "generation": 0,
            "discovery_source_count": 6,
            "discovery_source_root_sha256": "c" * 64,
            "members": [],
            "member_count": 0,
            "member_root_sha256": "9ffec096dd926faef203d2b4b78ff0f721f19301461cf512f9c2c3892389f901",
            "canonical_snapshot_sha256": "d4f1fb460e6143837791dd9bf799e1dc92c0dcfb97927773f5cfd3d5bf7b5517",
        },
    }
    preparation["preparation_sha256"] = _oracle_hash(preparation, "DAYU_HOST_STORE_CUTOVER_OUTER_PREPARATION_V2")
    assert preparation["preparation_sha256"] == "dcb64b1356a59c14256eb7fa7e662e742bd537337566ca24256d327c92ecaff1"
    abort: dict[str, _JSON] = {
        "schema_name": "HOST_STORE_CUTOVER_OUTER_ABORT_V2",
        "schema_version": 2,
        "outer_attempt_id": "41" * 16,
        "outer_request_sha256": request_sha,
        "scope_sha256": "b" * 64,
        "expected_state": "OUTER_CREATED",
        "expected_state_sha256": request_sha,
        "reason": "OPERATOR_ABORT",
    }
    abort["abort_sha256"] = _oracle_hash(abort, "DAYU_HOST_STORE_CUTOVER_OUTER_ABORT_V2")
    assert abort["abort_sha256"] == "d136cb4bfd4ece706ff351f905f97fa42cae0237dba8e6a22be1c2ce3054fefa"
    raw = [
        json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        for v in (request, preparation, abort)
    ]
    return raw[0], raw[1], raw[2]


def test_literal_goldens_complete_bytes_and_no_mutable_second_identity() -> None:
    """stdlib独立golden逐字节核public encoder/decoder，保存完整filehash与selfhash区别。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    request = p.build_host_store_cutover_outer_request_v2(
        outer_attempt_id=b"A" * 16,
        target=replace(_request().target, os_family="MACOS"),
        accepted=_accepted(),
        nonce=b"N" * 32,
        marker_created_at_utc_us=1,
        marker_expires_at_utc_us=1000001,
    )
    for actual, golden in zip((request, _preparation(request), _abort(request)), _goldens(), strict=True):
        assert _wire(actual) == golden
        assert p.decode_host_store_cutover_outer_record_v2(golden) == actual
        assert hashlib.sha256(golden).digest() != bytes.fromhex(
            json.loads(golden)[
                "outer_request_sha256"
                if type(actual) is p.HostStoreCutoverOuterRequestV2
                else "preparation_sha256"
                if type(actual) is p.HostStoreCutoverOuterPreparationV2
                else "abort_sha256"
            ]
        )


@pytest.mark.parametrize(("code", "detail"), [(c, d) for c, ds in _ERRORS.items() for d in ds])
def test_closed_error_pairs_and_readonly_public_fields(code: str, detail: str) -> None:
    """每个合法pair保持闭集且无raw context；只读public属性不能替换。

    Args:
        code: 有限错误组。
        detail: 该错误组允许的诊断。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    args = inspect.signature(p.HostStoreCutoverOuterErrorV2).bind(code, detail_code=detail)
    error = p.HostStoreCutoverOuterErrorV2(*args.args, **args.kwargs)
    assert error.code == code and error.detail_code == detail
    assert str(error) == code + ":" + detail
    with pytest.raises(AttributeError):
        setattr(error, "code", "UNKNOWN")
    with pytest.raises(AttributeError):
        setattr(error, "detail_code", "UNKNOWN")


@pytest.mark.parametrize(
    ("code", "detail"), [("UNKNOWN", "FIELD_INVALID"), ("OUTER_CODEC_INVALID", "CLOSE_FAILED"), (None, None)]
)
def test_invalid_error_pair_constructor(code: str | None, detail: str | None) -> None:
    """真正错pair/type由构造器ValueError拒绝，不扩展生产Literal。

    Args:
        code: 有限错误组。
        detail: 该错误组允许的诊断。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    args = inspect.signature(p.HostStoreCutoverOuterErrorV2).bind(code, detail_code=detail)
    with pytest.raises(ValueError):
        p.HostStoreCutoverOuterErrorV2(*args.args, **args.kwargs)


@pytest.mark.parametrize(
    "case",
    [
        "relative",
        "double-root",
        "backslash",
        "control",
        "nfd",
        "not-path",
        "wrong-parent",
        "wrong-os",
        "hash-type",
        "hash-upper",
        "equal-time",
        "overflow",
        "bool-time",
        "bad-snapshot",
        "duration",
        "bad-state",
        "bad-reason",
        "schema-bool",
        "schema-name",
        "wire-type",
        "wire-scalar",
        "float",
        "aggregate-splice",
        "bad-prep-hash",
        "bad-abort-hash",
    ],
)
def test_full_constructor_encoder_decoder_hostile_boundaries(case: str) -> None:
    """合法范围以外的nested/path/time/enum/schema或重hash拼接均从正常public入口拒绝。

    Args:
        case: 固定合成边界用例名。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    req = _request()
    prep = _preparation(req)
    abort = _abort(req)
    with pytest.raises(p.HostStoreCutoverOuterErrorV2):
        if case in (
            "relative",
            "double-root",
            "backslash",
            "control",
            "nfd",
            "not-path",
            "wrong-parent",
            "wrong-os",
            "hash-type",
            "hash-upper",
        ):
            names = {
                "relative": ("workspace_root", Path("relative")),
                "double-root": ("workspace_root", Path("//other")),
                "backslash": ("workspace_root", Path("/bad\\path")),
                "control": ("workspace_root", Path("/bad\npath")),
                "nfd": ("workspace_root", Path("/e\u0301")),
                "not-path": ("workspace_root", "/synthetic"),
                "wrong-parent": ("parent_path", Path("/elsewhere")),
                "wrong-os": ("os_family", "WINDOWS"),
                "hash-type": ("scope_sha256", None),
                "hash-upper": ("scope_sha256", "F" * 64),
            }
            key, value = names[case]
            replace(req.target, **{key: value})
        elif case in ("equal-time", "overflow", "bool-time"):
            replace(req, marker_expires_at_utc_us={"equal-time": 1, "overflow": 1 << 63, "bool-time": True}[case])
        elif case == "bad-snapshot":
            args = inspect.signature(p.build_host_store_cutover_outer_preparation_v2).bind(
                **{
                    f.name: None if f.name == "official_launcher_registry" else getattr(prep, f.name)
                    for f in fields(prep)
                    if f.name not in ("schema_name", "schema_version", "preparation_sha256")
                }
            )
            p.build_host_store_cutover_outer_preparation_v2(*args.args, **args.kwargs)
        elif case == "duration":
            replace(prep, expires_monotonic_ns=prep.expires_monotonic_ns + 1)
        elif case == "bad-state":
            replace(abort, expected_state="UNKNOWN")
        elif case == "bad-reason":
            replace(abort, reason="UNKNOWN")
        elif case == "schema-bool":
            replace(prep, schema_version=True)
        elif case == "schema-name":
            replace(abort, schema_name="UNKNOWN")
        elif case == "wire-type":
            args = inspect.signature(p.decode_host_store_cutover_outer_record_v2).bind("bad")
            p.decode_host_store_cutover_outer_record_v2(*args.args, **args.kwargs)
        elif case == "wire-scalar":
            p.decode_host_store_cutover_outer_record_v2(b"[]")
        elif case == "float":
            p.decode_host_store_cutover_outer_record_v2(b'{"schema_name":0.5}')
        elif case == "aggregate-splice":
            p.HostStoreCutoverOuterReadbackV2(request=req, preparation=None, abort=_abort(_request(outer=b"B" * 16)))
        elif case == "bad-prep-hash":
            replace(prep, preparation_sha256="e" * 64)
        else:
            replace(abort, abort_sha256="e" * 64)


def test_valid_maximum_int64_long_unicode_path_and_all_abort_enums() -> None:
    """不加任意path/payload cap；合法NFC长路径/int64极限与closed枚举可往返。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    root = Path("/" + "中" * 5000)
    target = replace(
        _request().target,
        workspace_root=root,
        parent_path=root / ".dayu/host",
        db_path=root / ".dayu/host/dayu_host.db",
    )
    request = p.build_host_store_cutover_outer_request_v2(
        outer_attempt_id=b"A" * 16,
        target=target,
        accepted=_accepted(),
        nonce=b"N" * 32,
        marker_created_at_utc_us=(1 << 63) - 2,
        marker_expires_at_utc_us=(1 << 63) - 1,
    )
    assert p.decode_host_store_cutover_outer_record_v2(_wire(request)) == request
    for state in ("OUTER_CREATED", "PREPARED", "EPOCH_ALLOCATED", "TERMINAL"):
        for reason in ("OPERATOR_ABORT", "REQUEST_EXPIRED", "MONOTONIC_EPOCH_DRIFT"):
            args = inspect.signature(p.build_host_store_cutover_outer_abort_v2).bind(
                outer_attempt_id=request.outer_attempt_id,
                outer_request_sha256=request.outer_request_sha256,
                scope_sha256=target.scope_sha256,
                expected_state=state,
                expected_state_sha256="e" * 64,
                reason=reason,
            )
            record = p.build_host_store_cutover_outer_abort_v2(*args.args, **args.kwargs)
            assert p.decode_host_store_cutover_outer_record_v2(_wire(record)) == record


@pytest.mark.parametrize("kind", ["request", "preparation", "abort"])
@pytest.mark.parametrize("field", ["schema_name", "schema_version"])
def test_all_direct_record_constructors_enforce_schema_nominal_matrix(kind: str, field: str) -> None:
    """每个直接constructor分别核schema与bool版本，不能靠encoder稍后补救。

    Args:
        kind: 三个local wire DTO之一。
        field: 被破坏的schema或version字段。
    Returns:
        无。
    Raises:
        AssertionError: 直接constructor未拒绝不合法schema。
    """
    request = _request()
    record = {"request": request, "preparation": _preparation(request), "abort": _abort(request)}[kind]
    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="SCHEMA_INVALID"):
        replace(record, **{field: "UNKNOWN" if field == "schema_name" else True})


class _RequestSubclass(p.HostStoreCutoverOuterRequestV2):
    """合成名义子类攻击，不添加字段或绕过constructor。"""


class _PreparationSubclass(p.HostStoreCutoverOuterPreparationV2):
    """合成名义子类攻击，不添加字段或绕过constructor。"""


class _AbortSubclass(p.HostStoreCutoverOuterAbortV2):
    """合成名义子类攻击，不添加字段或绕过constructor。"""


@pytest.mark.parametrize("kind", ["request", "preparation", "abort"])
def test_direct_subclass_cannot_mint_nominal_wire_record(kind: str) -> None:
    """真正直接子类constructor在本地边界拒绝，不能靠相同字段伪装record。

    Args:
        kind: 三个local wire DTO之一。
    Returns:
        无。
    Raises:
        AssertionError: 子类被接受为精确名义DTO。
    """
    request = _request()
    record = {"request": request, "preparation": _preparation(request), "abort": _abort(request)}[kind]
    cls = {"request": _RequestSubclass, "preparation": _PreparationSubclass, "abort": _AbortSubclass}[kind]
    args = inspect.signature(cls).bind(**{f.name: getattr(record, f.name) for f in fields(record)})
    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="FIELD_INVALID"):
        cls(*args.args, **args.kwargs)


@pytest.mark.parametrize("kind", ["request", "preparation", "abort"])
def test_independent_complete_wire_hash_and_constructor_symmetry(kind: str) -> None:
    """三个local golden完整bytes/selfhash由独立JSON/framing复算，聚合不是wire。

    Args:
        kind: 签名明确列出的kind字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    req = _request()
    record = {"request": req, "preparation": _preparation(req), "abort": _abort(req)}[kind]
    raw = _wire(record)
    document = json.loads(raw)
    field = {"request": "outer_request_sha256", "preparation": "preparation_sha256", "abort": "abort_sha256"}[kind]
    expected = document.pop(field)
    assert _oracle_hash(document, "DAYU_" + document["schema_name"]) == expected
    assert p.decode_host_store_cutover_outer_record_v2(raw) == record
    assert _wire(p.decode_host_store_cutover_outer_record_v2(raw)) == raw
    assert raw == json.dumps(json.loads(raw), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert all(f.default is __import__("dataclasses").MISSING for f in fields(record))
    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HASH_MISMATCH"):
        replace(record, **{field: "0" * 64})
    ready = p.HostStoreCutoverOuterReadyV2(request=req, preparation=_preparation(req))
    bound = inspect.signature(p.encode_host_store_cutover_outer_record_v2).bind(ready)
    with pytest.raises(p.HostStoreCutoverOuterErrorV2):
        p.encode_host_store_cutover_outer_record_v2(*bound.args, **bound.kwargs)


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "extra",
        "reorder",
        "LF",
        "BOM",
        "duplicate",
        "bool",
        "uppercase",
        "hash",
        "schema",
        "version",
        "splice",
    ],
)
def test_strict_wire_rehashed_hostile(mutation: str) -> None:
    """原hash坏例与重算hash后真字段攻击都不能绕过closed schema/lineage。

    Args:
        mutation: 签名明确列出的mutation字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    raw = _wire(_request())
    value = json.loads(raw)
    if mutation == "missing":
        del value["nonce"]
    elif mutation == "extra":
        value["extra"] = None
    elif mutation == "bool":
        value["marker_created_at_utc_us"] = True
    elif mutation == "uppercase":
        value["nonce"] = value["nonce"].upper()
    elif mutation == "hash":
        value["outer_request_sha256"] = "0" * 64
    elif mutation == "schema":
        value["schema_name"] = "UNKNOWN"
    elif mutation == "version":
        value["schema_version"] = 3
    elif mutation == "splice":
        value["target"]["db_path"] = "/different/dayu_host.db"
    if mutation in ("bool", "uppercase", "splice", "extra", "missing"):
        body = dict(value)
        body.pop("outer_request_sha256")
        value["outer_request_sha256"] = _oracle_hash(body, "DAYU_HOST_STORE_CUTOVER_OUTER_REQUEST_V2")
    bad = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    if mutation == "reorder":
        bad = json.dumps(value, sort_keys=False, indent=1).encode()
    if mutation == "LF":
        bad += b"\n"
    if mutation == "BOM":
        bad = b"\xef\xbb\xbf" + bad
    if mutation == "duplicate":
        bad = bad[:-1] + b',"nonce":"' + (b"4e" * 32) + b'"}'
    with pytest.raises(p.HostStoreCutoverOuterErrorV2):
        p.decode_host_store_cutover_outer_record_v2(bad)


@pytest.mark.parametrize(
    "field", ["outer_attempt_id", "nonce", "target", "accepted", "marker_created_at_utc_us", "marker_expires_at_utc_us"]
)
def test_builder_real_invalid_runtime_inputs(field: str) -> None:
    """通过明确runtime binding保留真正错type，不放宽production签名。

    Args:
        field: 签名明确列出的field字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    req = _request()
    arguments = dict(
        outer_attempt_id=req.outer_attempt_id,
        target=req.target,
        accepted=req.accepted,
        nonce=req.nonce,
        marker_created_at_utc_us=1,
        marker_expires_at_utc_us=1_000_001,
    )
    arguments[field] = {
        "outer_attempt_id": b"x",
        "nonce": b"x",
        "target": None,
        "accepted": None,
        "marker_created_at_utc_us": True,
        "marker_expires_at_utc_us": -1,
    }[field]
    bound = inspect.signature(p.build_host_store_cutover_outer_request_v2).bind(**arguments)
    with pytest.raises(p.HostStoreCutoverOuterErrorV2):
        p.build_host_store_cutover_outer_request_v2(*bound.args, **bound.kwargs)


@pytest.mark.parametrize("field", ["outer_attempt_id", "outer_request_sha256", "marker_sha256", "expires_at_utc_us"])
def test_ready_cross_record_context_and_hash_are_independent(field: str) -> None:
    """字段重hash后仍不能拼接不同outer、marker或deadline。

    Args:
        field: 签名明确列出的field字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    req, prep = _request(), _preparation(_request())
    args = {
        f.name: getattr(prep, f.name)
        for f in fields(prep)
        if f.name not in ("schema_name", "schema_version", "preparation_sha256")
    }
    args[field] = {
        "outer_attempt_id": b"B" * 16,
        "outer_request_sha256": "e" * 64,
        "marker_sha256": "f" * 64,
        "expires_at_utc_us": prep.expires_at_utc_us + 1,
    }[field]
    if field == "expires_at_utc_us":
        args["expires_monotonic_ns"] = prep.expires_monotonic_ns + 1000
    bound = inspect.signature(p.build_host_store_cutover_outer_preparation_v2).bind(**args)
    different = p.build_host_store_cutover_outer_preparation_v2(*bound.args, **bound.kwargs)
    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CONTEXT_MISMATCH"):
        p.HostStoreCutoverOuterReadyV2(request=req, preparation=different)


def _metadata_hashes(root: Path) -> dict[str, str]:
    """只hash本case拥有的三件metadata原文件，不读取任何业务路径。

    Args:
        root: 签名明确列出的root字段；语义见本函数概览。
    Returns:
        本函数概览所述的 dict[str, str] 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    return {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ("evidence.sqlite3", "evidence.sqlite3-wal", "evidence.sqlite3-shm")
        if (root / name).exists()
    }


def _p0_request(
    request: p.HostStoreCutoverOuterRequestV2, prep: p.HostStoreCutoverOuterPreparationV2
) -> q.HostStoreLegacyWriterQuiescenceRequestV1:
    """明确逐字段从accepted outer/prep纯投影P0 public request，零provider/clock。

    Args:
        request: 完整外层意图或其纯P0投影。
        prep: 签名明确列出的prep字段；语义见本函数概览。
    Returns:
        本函数概览所述的 q.HostStoreLegacyWriterQuiescenceRequestV1 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    t, a = request.target, request.accepted
    return q.build_host_store_legacy_writer_quiescence_request_v1(
        outer_attempt_id=request.outer_attempt_id,
        os_family=t.os_family,
        workspace_root=t.workspace_root,
        workspace_identity_sha256=t.workspace_identity_sha256,
        db_path=t.db_path,
        database_identity_sha256=t.database_identity_sha256,
        parent_path=t.parent_path,
        parent_identity_sha256=t.parent_identity_sha256,
        p0_accepted_implementation_sha256=a.p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=a.f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=a.f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=a.f0_deployment_install_receipt_sha256,
        admission_block_epoch=0,
        official_launcher_registry=prep.official_launcher_registry,
        nonce=request.nonce,
        issued_at_utc_us=prep.issued_at_utc_us,
        expires_at_utc_us=prep.expires_at_utc_us,
        issued_monotonic_ns=prep.issued_monotonic_ns,
        expires_monotonic_ns=prep.expires_monotonic_ns,
    )


class _Clock:
    """纯合成五checkpoint时钟；不是系统boot/liveness证明。"""

    def __init__(self) -> None:
        """固定合法时序并记录外部调用；不访问真实clock。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        self.times = iter((10, 11, 500000010, 500000010, 500000011))
        self.epochs = self.nows = self.waits = 0

    def monotonic_epoch_identity_sha256(self) -> str:
        """返回固定合成代；记录调用数，无异常。

        Args:
            无。
        Returns:
            本函数概览所述的 str 结果。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        self.epochs += 1
        return "d" * 64

    def now_monotonic_ns(self) -> int:
        """返回明确五个值；调用超额时StopIteration使测试失败。

        Args:
            无。
        Returns:
            本函数概览所述的 int 结果。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        self.nows += 1
        return next(self.times)

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: q.HostStoreQuiescenceCancellationV1
    ) -> None:
        """核既定目标和令牌；只记录合成wait，无实际sleep。

        Args:
            target_monotonic_ns: 签名明确列出的target_monotonic_ns字段；语义见本函数概览。
            cancellation: 签名明确列出的cancellation字段；语义见本函数概览。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        assert target_monotonic_ns == 500000010
        assert type(cancellation) is _Cancellation
        self.waits += 1


class _Cancellation:
    """只计数的显式合成取消令牌。"""

    def __init__(self) -> None:
        """初始检查数为零，无资源或异常。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        self.calls = 0

    def raise_if_cancelled(self) -> None:
        """记录一次公开检查，不调用外部系统，无异常。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        self.calls += 1


class _Provider:
    """只在不存在target真实FD的owned workspace中返回明确empty synthetic R0。"""

    def __init__(self, request: q.HostStoreLegacyWriterQuiescenceRequestV1) -> None:
        """保存合成模板；不声称发现真实官方launcher。

        Args:
            request: 完整外层意图或其纯P0投影。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        self.request, self.calls = request, 0

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: q.HostStoreQuiescenceCancellationV1
    ) -> OfficialLauncherRegistrySnapshotV1:
        """每次核测试target及aux仍不存在，再返回typed synthetic snapshot；异常为断言。

        Args:
            deadline_monotonic_ns: 签名明确列出的deadline_monotonic_ns字段；语义见本函数概览。
            cancellation: 签名明确列出的cancellation字段；语义见本函数概览。
        Returns:
            本函数概览所述的 OfficialLauncherRegistrySnapshotV1 结果。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        assert type(cancellation) is _Cancellation
        assert deadline_monotonic_ns == self.request.expires_monotonic_ns
        assert all(not Path(str(self.request.db_path) + suffix).exists() for suffix in ("", "-wal", "-shm"))
        self.calls += 1
        return self.request.official_launcher_registry


def _evidence_wire(body: dict[str, _JSON], self_field: str) -> bytes:
    """独立stdlib构建synthetic E1 fixture；公开decoder复核，不调用私有hash实现。

    Args:
        body: 不包含自身摘要的完整typed字段。
        self_field: 签名明确列出的self_field字段；语义见本函数概览。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    schema = body["schema_name"]
    assert type(schema) is str
    body[self_field] = _oracle_hash(body, "DAYU_" + schema)
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert (
        e.encode_host_store_quiescence_evidence_record_v2(e.decode_host_store_quiescence_evidence_record_v2(raw)) == raw
    )
    return raw


def _seed_later_projection(
    db: sqlite3.Connection,
    request: p.HostStoreCutoverOuterRequestV2,
    prep: p.HostStoreCutoverOuterPreparationV2,
    stage: str,
) -> tuple[str, str]:
    """仅test native INSERT模拟E2已有durable输入，L0生产不新增allocator/statewriter。

    Args:
        db: lease内唯一actual SQLite连接。
        request: 完整外层意图或其纯P0投影。
        prep: 签名明确列出的prep字段；语义见本函数概览。
        stage: 明确合成的已存在后继状态fixture阶段。
    Returns:
        本函数概览所述的 tuple[str, str] 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    key = e.build_quiescence_attempt_key_v2(
        scope_sha256=request.target.scope_sha256, outer_attempt_id=request.outer_attempt_id
    )
    allocation = _evidence_wire(
        {
            "schema_name": "HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2",
            "schema_version": 2,
            "attempt_key_sha256": key.attempt_key_sha256,
            "scope_sha256": key.scope_sha256,
            "outer_attempt_id": key.outer_attempt_id.hex(),
            "admission_block_epoch": 0,
            "predecessor_state_sha256": None,
            "state": "EPOCH_ALLOCATED",
        },
        "allocation_sha256",
    )
    allocation_sha = json.loads(allocation)["allocation_sha256"]
    db.execute("INSERT INTO quiescence_scope_counter_v2 VALUES (?,0)", (key.scope_sha256,))
    db.execute(
        "INSERT INTO quiescence_attempt_v2 VALUES (?,?,?,?,?,?,?)",
        (
            key.attempt_key_sha256,
            key.scope_sha256,
            key.outer_attempt_id,
            0,
            e.encode_host_store_quiescence_evidence_record_v2(key),
            allocation,
            allocation_sha,
        ),
    )
    if stage == "projection-allocated":
        return "EPOCH_ALLOCATED", allocation_sha
    p0_request = _p0_request(request, prep)
    binding = _evidence_wire(
        {
            "schema_name": "HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2",
            "schema_version": 2,
            "allocation_sha256": allocation_sha,
            "outer_attempt_id": request.outer_attempt_id.hex(),
            "canonical_request_bytes": base64.urlsafe_b64encode(
                q.encode_host_store_legacy_writer_quiescence_request_v1(p0_request)
            )
            .rstrip(b"=")
            .decode(),
            "canonical_request_sha256": p0_request.canonical_request_sha256,
            "admission_block_epoch": 0,
            "predecessor_state_sha256": allocation_sha,
            "state": "REQUEST_BOUND",
        },
        "binding_sha256",
    )
    binding_sha = json.loads(binding)["binding_sha256"]
    db.execute(
        "INSERT INTO quiescence_state_v2 VALUES (?,?,?,?,?,?,?)",
        (key.attempt_key_sha256, "BINDING", "REQUEST_BOUND", binding_sha, binding_sha, allocation_sha, binding),
    )
    if stage == "projection-binding":
        return "REQUEST_BOUND", binding_sha
    clock, cancellation, provider = _Clock(), _Cancellation(), _Provider(p0_request)
    begin = q.begin_host_store_legacy_writer_quiescence_v1(
        request=p0_request, monotonic_clock=clock, cancellation=cancellation
    )
    assert begin.monotonic_epoch_identity_sha256 == prep.monotonic_epoch_identity_sha256
    sample1 = q.capture_host_store_legacy_writer_quiescence_sample1_v1(
        request=p0_request, begin=begin, registry_provider=provider, monotonic_clock=clock, cancellation=cancellation
    )
    sample2 = q.resume_host_store_legacy_writer_quiescence_sample2_v1(
        request=p0_request,
        sample1=sample1,
        registry_provider=provider,
        monotonic_clock=clock,
        cancellation=cancellation,
    )
    final = q.finalize_host_store_legacy_writer_quiescence_v1(request=p0_request, sample1=sample1, sample2=sample2)
    assert (clock.epochs, clock.nows, clock.waits, cancellation.calls, provider.calls) == (5, 5, 1, 5, 2)
    if stage in ("projection-splice-begin", "projection-splice-epoch"):
        body = json.loads(q.encode_host_store_legacy_writer_quiescence_begin_v1(begin))
        now0, target = body["now0_monotonic_ns"], body["wait_target_monotonic_ns"]
        assert type(now0) is int and type(target) is int
        if stage == "projection-splice-begin":
            body["now0_monotonic_ns"] = now0 + 1
            body["wait_target_monotonic_ns"] = target + 1
        else:
            body["monotonic_epoch_identity_sha256"] = "e" * 64
        body.pop("begin_sha256")
        body["begin_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        begin = q.decode_host_store_legacy_writer_quiescence_begin_v1(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        )
        assert sample1.begin_sha256 != begin.begin_sha256
    if stage == "projection-splice-sample2":
        first = json.loads(q.encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(sample1))
        first["sample1_monotonic_ns"] += 1
        first.pop("continuation_sha256")
        first["continuation_sha256"] = hashlib.sha256(
            json.dumps(first, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        alternate_first = q.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
            json.dumps(first, sort_keys=True, separators=(",", ":")).encode()
        )
        second = json.loads(q.encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(sample2))
        second["sample1_continuation_sha256"] = alternate_first.continuation_sha256
        second.pop("continuation_sha256")
        second["continuation_sha256"] = hashlib.sha256(
            json.dumps(second, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        sample2 = q.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(
            json.dumps(second, sort_keys=True, separators=(",", ":")).encode()
        )
        # 两个候选各自是合法public载荷，且alternate pair确实能pure finalize。
        q.finalize_host_store_legacy_writer_quiescence_v1(request=p0_request, sample1=alternate_first, sample2=sample2)
        assert sample2.sample1_continuation_sha256 != sample1.continuation_sha256
    if stage == "projection-splice-final":
        second = json.loads(q.encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(sample2))
        second["sample2_monotonic_ns"] += 1
        second.pop("continuation_sha256")
        second["continuation_sha256"] = hashlib.sha256(
            json.dumps(second, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        alternate_second = q.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(
            json.dumps(second, sort_keys=True, separators=(",", ":")).encode()
        )
        final = q.finalize_host_store_legacy_writer_quiescence_v1(
            request=p0_request, sample1=sample1, sample2=alternate_second
        )
    head, state = binding_sha, "REQUEST_BOUND"
    for slot, value, raw, semantic, schema, extra in (
        (
            "BEGIN",
            "BEGIN_PUBLISHED",
            q.encode_host_store_legacy_writer_quiescence_begin_v1(begin),
            begin.begin_sha256,
            "HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2",
            {"begin_bytes": "", "begin_semantic_sha256": ""},
        ),
        (
            "SAMPLE1",
            "SAMPLE1_PUBLISHED",
            q.encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(sample1),
            sample1.continuation_sha256,
            "HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2",
            {
                "sample_ordinal": 1,
                "continuation_schema_name": sample1.schema_name,
                "continuation_bytes": "",
                "continuation_semantic_sha256": "",
            },
        ),
        (
            "SAMPLE2",
            "SAMPLE2_PUBLISHED",
            q.encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(sample2),
            sample2.continuation_sha256,
            "HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2",
            {
                "sample_ordinal": 2,
                "continuation_schema_name": sample2.schema_name,
                "continuation_bytes": "",
                "continuation_semantic_sha256": "",
            },
        ),
        (
            "CLOSE",
            "ATTESTATION_PUBLISHED",
            q.encode_host_store_legacy_writer_quiescence_v1(final),
            final.record_sha256,
            "HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2",
            {"readback_bytes": "", "readback_semantic_sha256": ""},
        ),
    ):
        if stage == "projection-terminal" and slot == "SAMPLE2":
            break
        body: dict[str, _JSON] = {
            "schema_name": schema,
            "schema_version": 2,
            "binding_sha256": binding_sha,
            "outer_attempt_id": request.outer_attempt_id.hex(),
            "canonical_request_sha256": p0_request.canonical_request_sha256,
            "admission_block_epoch": 0,
            "predecessor_state_sha256": head,
            "state": value,
        }
        for name, item in extra.items():
            body[name] = (
                base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
                if name.endswith("_bytes")
                else semantic
                if name.endswith("_sha256")
                else item
            )
        wire = _evidence_wire(body, "publication_sha256")
        head = json.loads(wire)["publication_sha256"]
        state = value
        db.execute(
            "INSERT INTO quiescence_state_v2 VALUES (?,?,?,?,?,?,?)",
            (key.attempt_key_sha256, slot, state, binding_sha, head, body["predecessor_state_sha256"], wire),
        )
    if stage == "projection-terminal":
        terminal = _evidence_wire(
            {
                "schema_name": "HOST_STORE_QUIESCENCE_TERMINAL_V2",
                "schema_version": 2,
                "binding_sha256": binding_sha,
                "outer_attempt_id": request.outer_attempt_id.hex(),
                "canonical_request_sha256": p0_request.canonical_request_sha256,
                "admission_block_epoch": 0,
                "expected_state": state,
                "expected_state_sha256": head,
                "predecessor_state_sha256": head,
                "state": "TERMINAL",
                "reason": "OPERATOR_ABORT",
            },
            "terminal_sha256",
        )
        terminal_sha = json.loads(terminal)["terminal_sha256"]
        db.execute(
            "INSERT INTO quiescence_state_v2 VALUES (?,?,?,?,?,?,?)",
            (key.attempt_key_sha256, "CLOSE", "TERMINAL", binding_sha, terminal_sha, head, terminal),
        )
        return "TERMINAL", terminal_sha
    return state, head


def _run_child_case(workspace: Path, case: str) -> None:
    """fresh进程真实umask/固定metadata/OS或SQLite边界故障；结果只含合成事实。

    Args:
        workspace: 本次已绑定的workspace目录。
        case: 固定合成边界用例名。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    authority = establish_host_store_private_creation_umask_authority_v1()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    (workspace / ".dayu/host").mkdir(mode=0o700, parents=True, exist_ok=True)
    scope = resolve_host_store_maintenance_scope(
        str(workspace / ".dayu/host/dayu_host.db"), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1
    )
    request = _request(workspace, scope, b"B" * 16 if case == "contender-other" else b"A" * 16)
    root = workspace / ".dayu/host-store-v3/quiescence-evidence-v2"
    original_connect = sqlite3.connect
    original_pread, original_write, original_fsync, original_flock = os.pread, os.write, os.fsync, fcntl.flock
    original_open, original_mkdir = os.open, os.mkdir
    diagnostics: dict[str, str | bool | int] = {"case": case}
    clone_faults = (
        "short-pread",
        "extra-eof",
        "copy-zero",
        "scratch-extra",
        "source-drift",
        "clone-close",
        "scratch-unlink",
        "scratch-rmdir",
        "scratch-fsync",
    )
    if case in clone_faults:
        seed = p.open_host_store_cutover_control_v2(
            workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
        )
        seeded = seed.acquire_lease()
        seeded.create_outer_request(request=request)
        seeded.close()
        seed.close()
    if case in ("orphan-wal", "orphan-shm"):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        (root / ("evidence.sqlite3-" + case.split("-")[1])).write_bytes(b"owned isolated artifact")
    if case in ("foreign-view", "foreign-table", "empty-preexisting", "foreign-v2", "foreign-virtual"):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if case == "empty-preexisting":
            (root / "evidence.sqlite3").touch(mode=0o600)
        else:
            fixture = original_connect(root / "evidence.sqlite3")
            if case == "foreign-table":
                fixture.execute("CREATE TABLE unknown_table(x)")
            elif case == "foreign-virtual":
                fixture.execute("CREATE VIRTUAL TABLE unknown_virtual USING fts5(x)")
                assert (
                    fixture.execute(
                        "SELECT count(*) FROM sqlite_schema WHERE name LIKE 'unknown_virtual_%'"
                    ).fetchone()[0]
                    >= 3
                )
            else:
                fixture.execute("CREATE VIEW unknown_view AS SELECT 1")
            if case == "foreign-v2":
                fixture.execute("PRAGMA user_version=2")
            fixture.commit()
            fixture.close()
    if case in ("bad-mode", "symlink-main", "hardlink-main", "journal"):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if case == "symlink-main":
            outside = workspace / "synthetic-other"
            outside.write_bytes(b"not sqlite")
            (root / "evidence.sqlite3").symlink_to(outside)
        elif case == "hardlink-main":
            outside = workspace / "synthetic-other"
            outside.write_bytes(b"not sqlite")
            os.link(outside, root / "evidence.sqlite3")
        elif case == "bad-mode":
            (root / "evidence.sqlite3").touch(mode=0o644)
            (root / "evidence.sqlite3").chmod(0o644)
        else:
            (root / "evidence.sqlite3").touch(mode=0o600)
            (root / "evidence.sqlite3-journal").write_bytes(b"synthetic unsupported")
    before = _metadata_hashes(root) if root.exists() else {}
    for name, digest in before.items():
        diagnostics["original_" + name + "_sha256"] = digest
        diagnostics["original_" + name + "_bytes"] = (root / name).stat().st_size
    if case.startswith("recover") and case != "recover-creation":
        assert "evidence.sqlite3-wal" in before and (root / "evidence.sqlite3-wal").stat().st_size > 0
        assert "evidence.sqlite3-shm" in before
        diagnostics["actual_committed_wal_preimage"] = True
    events: list[str] = []
    state = {"armed": case.startswith("pause-format"), "fired": False, "visible": False, "transaction": False}

    def open_leaf(path: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """在实际O_EXCL创建owner.lock/main前后挂起；只触本case固定metadata名。

        Args:
            path: production固定目录项。
            flags: 原始OS flags。
            mode: 原始权限。
            dir_fd: production held父目录。
        Returns:
            原native open的真实FD。
        Raises:
            OSError: 原native open失败。
        """
        cut = "lock" if str(path) == "owner.lock" else "main" if str(path) == "evidence.sqlite3" else ""
        creating = flags & os.O_EXCL and flags & os.O_CREAT
        if creating and cut and case == "pause-" + cut + "-before":
            print("READY", flush=True)
            os.read(0, 1)
        fd = original_open(path, flags, mode, dir_fd=dir_fd)
        if creating and cut and case == "pause-" + cut + "-after":
            print("READY", flush=True)
            os.read(0, 1)
        return fd

    def mkdir(path: str | Path, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        """仅在固定metadata根native mkdir前后挂起，不改mkdir结果。

        Args:
            path: production固定目录项。
            mode: 原始0700权限。
            dir_fd: production held父目录。
        Returns:
            无。
        Raises:
            OSError: 原native mkdir失败。
        """
        matched = str(path) == "quiescence-evidence-v2"
        if matched and case == "pause-root-before":
            print("READY", flush=True)
            os.read(0, 1)
        original_mkdir(path, mode, dir_fd=dir_fd)
        if matched and case == "pause-root-after":
            print("READY", flush=True)
            os.read(0, 1)

    def pread(fd: int, size: int, offset: int) -> bytes:
        """只在本case合成metadata非空pread/EOF返回边界制造一次偏差。

        Args:
            fd: 本函数已取得所有权的描述符。
            size: 签名明确列出的size字段；语义见本函数概览。
            offset: 签名明确列出的offset字段；语义见本函数概览。
        Returns:
            本函数概览所述的 bytes 结果。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        raw = original_pread(fd, size, offset)
        if not state["fired"] and case == "short-pread" and raw:
            state["fired"] = True
            return raw[:-1]
        if not state["fired"] and case == "extra-eof" and not raw:
            state["fired"] = True
            return b"x"
        return raw

    def write(fd: int, data: bytes) -> int:
        """仅截断Python层clone复制write；不冒称控制SQLite C层WAL同步。

        Args:
            fd: 本函数已取得所有权的描述符。
            data: 签名明确列出的data字段；语义见本函数概览。
        Returns:
            本函数概览所述的 int 结果。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        if case == "copy-zero" and not state["fired"]:
            state["fired"] = True
            return 0
        return original_write(fd, data)

    def sync(fd: int) -> None:
        """固定namespace barrier故障，与SQLite自身FULL commit严格分记。

        Args:
            fd: 本函数已取得所有权的描述符。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        if case == "namespace-sync" and not state["fired"]:
            state["fired"] = True
            raise OSError("SYNTHETIC_NAMESPACE")
        if case == "scratch-fsync" and state["armed"] and not state["fired"]:
            state["fired"] = True
            raise OSError("SYNTHETIC_SCRATCH_NAMESPACE")
        original_fsync(fd)

    def flock(fd: int, operation: int) -> None:
        """仅在已知owned lease退出时模拟解锁结果未知。

        Args:
            fd: 本函数已取得所有权的描述符。
            operation: 签名明确列出的operation字段；语义见本函数概览。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        if case == "unlock-unknown" and operation == fcntl.LOCK_UN and state["armed"]:
            state["fired"] = True
            raise OSError("SYNTHETIC_UNLOCK")
        original_flock(fd, operation)

    class CloseFault(sqlite3.Connection):
        """真实native连接已关闭后模拟响应未知，owner不得重试或同parent重开。"""

        def close(self) -> None:
            super().close()
            if state["armed"]:
                state["fired"] = True
                raise sqlite3.OperationalError("SYNTHETIC_CLOSE_UNKNOWN")

    class CommitFault(sqlite3.Connection):
        """仅测试最底层nativeCOMMIT返回前/后，owner实际事务和读回保持真实。"""

        def commit(self) -> None:
            if state["armed"] and not state["fired"]:
                state["fired"] = True
                if case in ("commit-before", "pause-before-commit", "pause-format-before"):
                    state["transaction"] = self.in_transaction
                    state["visible"] = (
                        self.execute("SELECT count(*) FROM f0_core_outer_cutover_requests_v2").fetchone()[0] == 1
                    )
                    if case in ("pause-before-commit", "pause-format-before"):
                        print("READY", flush=True)
                        os.read(0, 1)
                    raise sqlite3.OperationalError("SYNTHETIC_BEFORE_COMMIT")
                super().commit()
                if case in ("pause-after-commit", "pause-format-after"):
                    print("READY", flush=True)
                    os.read(0, 1)
                raise sqlite3.OperationalError("SYNTHETIC_AFTER_COMMIT")
            super().commit()

    def connection(
        database: str | Path,
        *,
        timeout: float = 5.0,
        isolation_level: Literal["DEFERRED", "EXCLUSIVE", "IMMEDIATE"] | None = None,
    ) -> sqlite3.Connection:
        """记录clone先于actual且原SHA不变；只在actual选受控真实SQLite子类。

        Args:
            database: 签名明确列出的database字段；语义见本函数概览。
            timeout: 签名明确列出的timeout字段；语义见本函数概览。
            isolation_level: 签名明确列出的isolation_level字段；语义见本函数概览。
        Returns:
            本函数概览所述的 sqlite3.Connection 结果。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        path = str(database)
        if path != ":memory:":
            if ".catalog-preflight-" in path:
                events.append("CLONE")
                if case == "scratch-extra":
                    (Path(path).parent / "unknown-created-by-fixture").write_bytes(b"owned synthetic")
                if case == "source-drift":
                    (root / "evidence.sqlite3-shm").touch(mode=0o600)
                if case in ("scratch-unlink", "scratch-rmdir", "scratch-fsync"):
                    state["armed"] = True
                if case == "clone-close":
                    state["armed"] = True
                    return original_connect(
                        database, timeout=timeout, isolation_level=isolation_level, factory=CloseFault
                    )
            else:
                events.append("ACTUAL")
                if (case.startswith("recover") or case == "empty-preexisting") and events.count("ACTUAL") == 1:
                    if "evidence.sqlite3" in before:
                        assert _metadata_hashes(root) == before
                        assert events[0] == "CLONE"
                        diagnostics["originals_exact_before_first_actual_open"] = True
                    else:
                        assert case == "recover-creation" and events == ["ACTUAL"]
                        diagnostics["known_create_first_actual_open"] = True
        if Path(path) == root / "evidence.sqlite3" and case in (
            "commit-before",
            "commit-after",
            "pause-before-commit",
            "pause-after-commit",
            "pause-format-before",
            "pause-format-after",
        ):
            return original_connect(database, timeout=timeout, isolation_level=isolation_level, factory=CommitFault)
        if Path(path) == root / "evidence.sqlite3" and case == "close-unknown":
            return original_connect(database, timeout=timeout, isolation_level=isolation_level, factory=CloseFault)
        return original_connect(database, timeout=timeout, isolation_level=isolation_level)

    # 这是SQLite底层边界，不替换owner、clone分类器或publication方法。
    p.sqlite3.connect = connection
    p.os.open, p.os.mkdir = open_leaf, mkdir
    control = p.open_host_store_cutover_control_v2(
        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
    )
    p.os.pread, p.os.write, p.os.fsync, p.fcntl.flock = pread, write, sync, flock
    original_unlink, original_rmdir = os.unlink, os.rmdir

    def unlink(path: str, *, dir_fd: int | None = None) -> None:
        """仅拒绝owned scratch清理，保留真实文件供审计。

        Args:
            path: 由owner固定派生的路径。
            dir_fd: 签名明确列出的dir_fd字段；语义见本函数概览。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        if case == "scratch-unlink" and state["armed"]:
            state["fired"] = True
            raise OSError("SYNTHETIC_UNLINK")
        original_unlink(path, dir_fd=dir_fd)

    def rmdir(path: str, *, dir_fd: int | None = None) -> None:
        """仅拒绝owned scratch目录删除，绝不递归清理。

        Args:
            path: 由owner固定派生的路径。
            dir_fd: 签名明确列出的dir_fd字段；语义见本函数概览。
        Returns:
            无。
        Raises:
            AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
        """
        if case == "scratch-rmdir" and state["armed"]:
            state["fired"] = True
            raise OSError("SYNTHETIC_RMDIR")
        original_rmdir(path, dir_fd=dir_fd)

    p.os.unlink, p.os.rmdir = unlink, rmdir
    try:
        if case.startswith("foreign") or case in (
            "bad-mode",
            "symlink-main",
            "hardlink-main",
            "journal",
            "namespace-sync",
            "orphan-wal",
            "orphan-shm",
            *clone_faults,
        ):
            with pytest.raises(p.HostStoreCutoverOuterErrorV2):
                control.acquire_lease()
            if case == "source-drift":
                assert (root / "evidence.sqlite3-shm").exists()
                assert (root / "evidence.sqlite3").read_bytes() and _metadata_hashes(root)[
                    "evidence.sqlite3"
                ] == before["evidence.sqlite3"]
            elif case != "namespace-sync":
                assert _metadata_hashes(root) == before
            assert "ACTUAL" not in events
            diagnostics["protected"] = True
            if case == "scratch-extra":
                assert any(root.glob(".catalog-preflight-*/unknown-created-by-fixture"))
            if case in ("clone-close", "scratch-extra", "scratch-unlink", "scratch-rmdir"):
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                    p.open_host_store_cutover_control_v2(
                        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
                    )
        else:
            lease = control.acquire_lease()
            if case.startswith("recover"):
                restored = lease.read_outer_request(
                    scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                )
                if case in ("recover-absent", "recover-creation"):
                    assert restored is None
                else:
                    assert restored is not None and restored.request == request
                    if case == "recover-prep":
                        assert restored.preparation == _preparation(request)
                    if case == "recover-abort":
                        assert restored.abort == _abort(request)
                diagnostics["actual_rebound"] = events[-1] == "ACTUAL" and (
                    events[0] == "CLONE" or case == "recover-creation"
                )
            elif case == "busy":
                second = p.open_host_store_cutover_control_v2(
                    workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
                )
                try:
                    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="LEASE_BUSY"):
                        second.acquire_lease()
                finally:
                    second.close()
            elif case.startswith("contender"):
                raise AssertionError("contender unexpectedly acquired held lease")
            elif case.startswith("row-"):
                fixture = original_connect(root / "evidence.sqlite3", timeout=0, isolation_level=None)
                try:
                    if case == "row-orphan":
                        prep = _preparation(request)
                        fixture.execute(
                            "INSERT INTO f0_core_outer_cutover_events_v2 VALUES (?,?,?,?,?,?)",
                            (
                                request.outer_attempt_id,
                                scope.scope_sha256,
                                "PREPARED",
                                "PREPARED",
                                prep.preparation_sha256,
                                _wire(prep),
                            ),
                        )
                    elif case == "row-counter":
                        fixture.execute("INSERT INTO quiescence_scope_counter_v2 VALUES (?,0)", (scope.scope_sha256,))
                    else:
                        raw = _wire(request)
                        fixture.execute(
                            "INSERT INTO f0_core_outer_cutover_requests_v2 VALUES (?,?,?,?)",
                            (
                                request.outer_attempt_id,
                                "f" * 64 if case == "row-scope" else scope.scope_sha256,
                                raw,
                                "f" * 64 if case == "row-filehash" else hashlib.sha256(raw).hexdigest(),
                            ),
                        )
                        if case == "row-context":
                            bad = _preparation(_request(workspace, scope, b"B" * 16))
                            fixture.execute(
                                "INSERT INTO f0_core_outer_cutover_events_v2 VALUES (?,?,?,?,?,?)",
                                (
                                    request.outer_attempt_id,
                                    scope.scope_sha256,
                                    "PREPARED",
                                    "PREPARED",
                                    bad.preparation_sha256,
                                    _wire(bad),
                                ),
                            )
                finally:
                    fixture.close()
                with pytest.raises(p.HostStoreCutoverOuterErrorV2):
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                diagnostics["not_absent"] = True
                lease.close()
            elif case in (
                "marker-missing",
                "marker-mismatch",
                "prepared-conflict",
                "abort-conflict",
                "prep-after-closed",
                "missing-intent-prep",
                "expected-predecessor",
                "wrong-os",
                "closed-conn",
                "forged-lease",
            ):
                prep = _preparation(request)
                if case == "missing-intent-prep":
                    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="PREPARATION_REQUIRED"):
                        lease.publish_outer_preparation(preparation=prep)
                elif case == "wrong-os":
                    other = p.build_host_store_cutover_outer_request_v2(
                        outer_attempt_id=request.outer_attempt_id,
                        target=replace(request.target, os_family="LINUX" if sys.platform == "darwin" else "MACOS"),
                        accepted=request.accepted,
                        nonce=request.nonce,
                        marker_created_at_utc_us=1,
                        marker_expires_at_utc_us=1000001,
                    )
                    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="SCOPE_INVALID"):
                        lease.create_outer_request(request=other)
                elif case == "closed-conn":
                    assert control._db is not None
                    control._db.close()
                    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                        lease.read_outer_request(
                            scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                        )
                elif case == "forged-lease":
                    forged = p.HostStoreCutoverControlLeaseV2(control)
                    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                        forged.read_outer_request(
                            scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                        )
                    with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="LEASE_BUSY"):
                        control.acquire_lease()
                else:
                    lease.create_outer_request(request=request)
                    if case in ("abort-conflict", "prep-after-closed"):
                        closed = _abort(request)
                        lease.close_outer_attempt(abort=closed)
                        if case == "prep-after-closed":
                            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSED_ATTEMPT"):
                                lease.publish_outer_preparation(preparation=prep)
                        else:
                            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="ABORT_BYTES_CONFLICT"):
                                lease.close_outer_attempt(
                                    abort=p.build_host_store_cutover_outer_abort_v2(
                                        outer_attempt_id=request.outer_attempt_id,
                                        outer_request_sha256=request.outer_request_sha256,
                                        scope_sha256=scope.scope_sha256,
                                        expected_state="OUTER_CREATED",
                                        expected_state_sha256=request.outer_request_sha256,
                                        reason="REQUEST_EXPIRED",
                                    )
                                )
                    elif case == "expected-predecessor":
                        with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="EXPECTED_PREDECESSOR_MISMATCH"):
                            lease.close_outer_attempt(
                                abort=p.build_host_store_cutover_outer_abort_v2(
                                    outer_attempt_id=request.outer_attempt_id,
                                    outer_request_sha256=request.outer_request_sha256,
                                    scope_sha256=scope.scope_sha256,
                                    expected_state="OUTER_CREATED",
                                    expected_state_sha256="e" * 64,
                                    reason="OPERATOR_ABORT",
                                )
                            )
                    elif case == "marker-missing":
                        with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="ROOT_INVALID"):
                            lease.publish_outer_preparation(preparation=prep)
                    else:
                        marker = _marker(request)
                        if case == "marker-mismatch":
                            marker = replace(marker, request_nonce_sha256="e" * 64)
                        if case == "marker-mismatch":
                            marker = q.build_host_store_maintenance_marker_v1(
                                **{
                                    f.name: getattr(marker, f.name)
                                    for f in fields(marker)
                                    if f.name not in ("marker_sha256", "schema_name", "schema_version", "state")
                                }
                            )
                        publish_host_store_maintenance_marker_v1(
                            scope=scope, marker=marker, private_creation_umask_authority=authority
                        )
                        if case == "marker-mismatch":
                            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CONTEXT_MISMATCH"):
                                lease.publish_outer_preparation(preparation=prep)
                        else:
                            lease.publish_outer_preparation(preparation=prep)
                            different = p.build_host_store_cutover_outer_preparation_v2(
                                outer_attempt_id=request.outer_attempt_id,
                                outer_request_sha256=request.outer_request_sha256,
                                marker_sha256=prep.marker_sha256,
                                official_launcher_registry=prep.official_launcher_registry,
                                issued_at_utc_us=3,
                                expires_at_utc_us=1000001,
                                issued_monotonic_ns=10,
                                expires_monotonic_ns=999998010,
                                monotonic_epoch_identity_sha256="d" * 64,
                            )
                            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="PREPARATION_BYTES_CONFLICT"):
                                lease.publish_outer_preparation(preparation=different)
                if not control._closed:
                    lease.close()
            elif case.startswith("projection-") or case == "sql-constraints":
                lease.create_outer_request(request=request)
                publish_host_store_maintenance_marker_v1(
                    scope=scope, marker=_marker(request), private_creation_umask_authority=authority
                )
                prep = _preparation(request)
                lease.publish_outer_preparation(preparation=prep)
                db = control._db
                assert db is not None
                assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
                assert tuple(
                    db.execute("PRAGMA " + name).fetchone()[0]
                    for name in ("synchronous", "foreign_keys", "recursive_triggers", "busy_timeout")
                ) == (2, 1, 1, 0)
                assert db.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 27
                state_name, head = _seed_later_projection(
                    db, request, prep, "projection-binding" if case == "sql-constraints" else case
                )
                if case.startswith("projection-splice"):
                    with pytest.raises((p.HostStoreCutoverOuterErrorV2, q.HostStoreQuiescenceError)):
                        lease.read_outer_request(
                            scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                        )
                    diagnostics["fully_rehashed_splice_rejected"] = True
                elif case == "sql-constraints":
                    for table in (
                        "f0_core_outer_cutover_requests_v2",
                        "f0_core_outer_cutover_events_v2",
                        "quiescence_attempt_v2",
                        "quiescence_state_v2",
                    ):
                        for sql in (
                            "DELETE FROM " + table,
                            "UPDATE " + table + " SET rowid=rowid",
                            "INSERT OR REPLACE INTO " + table + " SELECT * FROM " + table,
                        ):
                            with pytest.raises(sqlite3.IntegrityError, match="IMMUTABLE"):
                                db.execute(sql)
                    for sql, parameters in (
                        ("INSERT INTO quiescence_scope_counter_v2 VALUES (?,1)", ("f" * 64,)),
                        ("UPDATE quiescence_scope_counter_v2 SET last_epoch=2", ()),
                        ("DELETE FROM quiescence_scope_counter_v2", ()),
                    ):
                        with pytest.raises(sqlite3.IntegrityError):
                            db.execute(sql, parameters)
                else:
                    assert (
                        lease.read_outer_request(
                            scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                        )
                        is not None
                    )
                    args = inspect.signature(p.build_host_store_cutover_outer_abort_v2).bind(
                        outer_attempt_id=request.outer_attempt_id,
                        outer_request_sha256=request.outer_request_sha256,
                        scope_sha256=scope.scope_sha256,
                        expected_state=state_name if state_name in ("EPOCH_ALLOCATED", "TERMINAL") else "PREPARED",
                        expected_state_sha256=head,
                        reason="OPERATOR_ABORT",
                    )
                    abort = p.build_host_store_cutover_outer_abort_v2(*args.args, **args.kwargs)
                    if state_name in ("EPOCH_ALLOCATED", "TERMINAL"):
                        assert lease.close_outer_attempt(abort=abort).abort == abort
                        assert lease.close_outer_attempt(abort=abort).abort == abort
                    else:
                        with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="EXPECTED_PREDECESSOR_MISMATCH"):
                            lease.close_outer_attempt(abort=abort)
                lease.close()
            elif case in ("close-unknown", "unlock-unknown"):
                lease.create_outer_request(request=request)
                state["armed"] = True
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                    lease.close()
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                    p.open_host_store_cutover_control_v2(
                        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
                    )
                diagnostics["parent_must_exit"] = True
            elif case == "fd-path-replace":
                lease.create_outer_request(request=request)
                main = root / "evidence.sqlite3"
                replacement = root / "owned-replacement"
                replacement.write_bytes(main.read_bytes())
                replacement.chmod(0o600)
                replacement.replace(main)
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="ROOT_INVALID"):
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                lease.close()
            elif case == "fork":
                pid = os.fork()
                if pid == 0:
                    try:
                        lease.read_outer_request(
                            scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                        )
                    except p.HostStoreCutoverOuterErrorV2 as error:
                        os._exit(0 if error.detail_code == "PID_INVALID" else 3)
                    os._exit(4)
                assert os.waitpid(pid, 0)[1] == 0
                assert (
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                    is None
                )
                lease.close()
            elif case in ("commit-before", "commit-after"):
                state["armed"] = True
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="COMMIT_UNKNOWN"):
                    lease.create_outer_request(request=request)
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                assert control._poisoned and not lease._live_flag
                fresh = p.open_host_store_cutover_control_v2(
                    workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
                )
                try:
                    fresh_lease = fresh.acquire_lease()
                    restored = fresh_lease.read_outer_request(
                        scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                    )
                    assert (restored is None) == (case == "commit-before")
                    if case == "commit-before":
                        assert state["visible"] and state["transaction"]
                    else:
                        assert restored is not None and restored.request == request
                    fresh_lease.close()
                finally:
                    fresh.close()
                diagnostics["old_invalid"] = True
            else:
                assert (
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                    is None
                )
                state["armed"] = case.startswith("pause-") and case.endswith("commit")
                created = lease.create_outer_request(request=request)
                assert created.request == request
                if case == "hold-lease":
                    print("READY", flush=True)
                    os.read(0, 1)
                if case in ("pause-before-commit", "pause-after-commit"):
                    raise AssertionError("barrier not reached")
                if case == "pause-intent":
                    print("READY", flush=True)
                    os.read(0, 1)
                assert lease.create_outer_request(request=request) == created
                other = p.build_host_store_cutover_outer_request_v2(
                    outer_attempt_id=request.outer_attempt_id,
                    target=request.target,
                    accepted=request.accepted,
                    nonce=b"Z" * 32,
                    marker_created_at_utc_us=request.marker_created_at_utc_us,
                    marker_expires_at_utc_us=request.marker_expires_at_utc_us,
                )
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="REQUEST_BYTES_CONFLICT"):
                    lease.create_outer_request(request=other)
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="UNFINISHED_SCOPE_ATTEMPT"):
                    lease.create_outer_request(request=_request(workspace, scope, b"B" * 16))
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="SCOPE_INVALID"):
                    lease.read_outer_request(scope_sha256="f" * 64, outer_attempt_id=request.outer_attempt_id)
                if case in ("normal", "pause-prep"):
                    publish_host_store_maintenance_marker_v1(
                        scope=scope, marker=_marker(request), private_creation_umask_authority=authority
                    )
                    prep = _preparation(request)
                    ready = lease.publish_outer_preparation(preparation=prep)
                    assert ready.request == request and ready.preparation == prep
                    assert lease.publish_outer_preparation(preparation=prep) == ready
                    if case == "pause-prep":
                        print("READY", flush=True)
                        os.read(0, 1)
                    closed = lease.close_outer_attempt(abort=_abort(request, prep))
                    assert closed.abort == _abort(request, prep)
                else:
                    closed = lease.close_outer_attempt(abort=_abort(request))
                    if case == "pause-abort":
                        print("READY", flush=True)
                        os.read(0, 1)
                    assert lease.close_outer_attempt(abort=_abort(request)) == closed
                assert (
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                    == closed
                )
                assert (
                    lease.create_outer_request(request=_request(workspace, scope, b"B" * 16)).request.outer_attempt_id
                    == b"B" * 16
                )
                lease.close()
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                    lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
                # exact historicalread从全新实际连接，不重新采R0/issue/nonce。
                reopened = control.acquire_lease()
                assert (
                    reopened.read_outer_request(
                        scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
                    )
                    == closed
                )
                reopened.close()
            if not control._closed and not control._close_uncertain:
                lease.close()
    except p.HostStoreCutoverOuterErrorV2 as error:
        if case.startswith("contender") and error.detail_code == "LEASE_BUSY":
            diagnostics["busy"] = True
        else:
            raise
    finally:
        if not control._close_uncertain:
            control.close()
    assert not (workspace / ".dayu/host/dayu_host.db").exists()
    diagnostics["clone_count"] = events.count("CLONE")
    diagnostics["actual_open_count"] = events.count("ACTUAL")
    diagnostics["metadata_root_dev"] = root.stat().st_dev
    diagnostics["metadata_root_ino"] = root.stat().st_ino
    diagnostics["synthetic_target_absent"] = True
    diagnostics["fault_fired"] = state["fired"]
    print("RESULT " + json.dumps(diagnostics, sort_keys=True), flush=True)


def _run_commit_exit_case(workspace: Path, case: str) -> None:
    """真实native COMMIT/cleanup前后抛非SQLite异常，检验先失效再清理。

    Args:
        workspace: 本case独占的合成workspace。
        case: 固定M1故障或fresh恢复场景。
    Returns:
        无；输出有界合成事实。
    Raises:
        AssertionError: 原生效应、能力失效顺序或fresh读回不符合合同。
    """
    authority = establish_host_store_private_creation_umask_authority_v1()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    (workspace / ".dayu/host").mkdir(mode=0o700, parents=True, exist_ok=True)
    scope = resolve_host_store_maintenance_scope(
        str(workspace / ".dayu/host/dayu_host.db"), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1
    )
    request = _request(workspace, scope)
    root = workspace / ".dayu/host-store-v3/quiescence-evidence-v2"
    original_connect, original_flock, original_close = sqlite3.connect, fcntl.flock, os.close
    actual_connections: list[sqlite3.Connection] = []
    cleanup: list[str] = []
    state = {
        "armed": False,
        "fired": False,
        "native_committed": False,
        "sigint_sent": False,
        "cleanup_sigint_sent": False,
        "enforce_cleanup": True,
    }
    diagnostics: dict[str, str | bool | int] = {
        "case": case,
        "request_file_sha256": hashlib.sha256(_wire(request)).hexdigest(),
    }
    fields = case.split("-")
    before = len(fields) > 1 and fields[1] == "before"

    def invalid_before_cleanup(kind: str) -> None:
        """在首个可能cleanup I/O之前核所有旧能力已不可用。

        Args:
            kind: 真实SQL close、FD close或unlock边界。
        Returns:
            无。
        Raises:
            AssertionError: production在失效能力前已开始清理。
        """
        if state["enforce_cleanup"]:
            assert control._poisoned and not lease._live_flag
            cleanup.append(kind)

    class ActualCommitExit(sqlite3.Connection):
        """只在真实native操作返回边界制造异常，不替换COMMIT或close效应。"""

        def commit(self) -> None:
            """执行真实COMMIT前/后发SIGINT或抛明确非SQLite异常。

            Args:
                无。
            Returns:
                无。
            Raises:
                KeyboardInterrupt, RuntimeError, SystemExit: 指定返回边界故障。
            """
            if state["armed"] and not state["fired"]:
                state["fired"] = True
                assert self.in_transaction
                assert self.execute("SELECT count(*) FROM f0_core_outer_cutover_requests_v2").fetchone()[0] == 1
                if not before:
                    super().commit()
                    state["native_committed"] = True
                    assert not self.in_transaction
                if fields[2] == "sigint":
                    state["sigint_sent"] = True
                    signal.raise_signal(signal.SIGINT)
                elif fields[2] == "runtime":
                    raise RuntimeError("OWNED_SYNTHETIC_COMMIT_RETURN")
                else:
                    raise SystemExit(23)
                raise AssertionError("real SIGINT did not interrupt")
            super().commit()

        def close(self) -> None:
            """原连接清理前先观察失效，真实close后可再制造未知返回。

            Args:
                无。
            Returns:
                无。
            Raises:
                KeyboardInterrupt, RuntimeError: 指定cleanup返回未知。
            """
            selected = state["fired"] and actual_connections and self is actual_connections[0]
            if selected:
                invalid_before_cleanup("sqlite_close")
            super().close()
            if selected and case.endswith("-close-runtime"):
                raise RuntimeError("OWNED_SYNTHETIC_CLOSE_RETURN")
            if selected and case.endswith("close-sigint"):
                state["cleanup_sigint_sent"] = True
                signal.raise_signal(signal.SIGINT)

    def connection(
        database: str | Path,
        *,
        timeout: float = 5.0,
        isolation_level: Literal["DEFERRED", "EXCLUSIVE", "IMMEDIATE"] | None = None,
    ) -> sqlite3.Connection:
        """仅actual metadata选真实Connection子类，clone/reference仍原native连接。

        Args:
            database: owner固定派生路径。
            timeout: 原native超时。
            isolation_level: 原native事务设置。
        Returns:
            真实native连接。
        Raises:
            sqlite3.Error: 原连接失败。
        """
        if Path(str(database)) == root / "evidence.sqlite3":
            result = original_connect(
                database, timeout=timeout, isolation_level=isolation_level, factory=ActualCommitExit
            )
            actual_connections.append(result)
            return result
        return original_connect(database, timeout=timeout, isolation_level=isolation_level)

    p.sqlite3.connect = connection
    control = p.open_host_store_cutover_control_v2(
        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
    )
    lease = control.acquire_lease()
    if case.startswith("m1-recover"):
        restored = lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
        assert (restored is None) == case.endswith("before")
        if restored is not None:
            assert restored.request == request and _wire(restored.request) == _wire(request)
        diagnostics["fresh_actual_exact_or_absent"] = True
        lease.close()
        control.close()
        print("RESULT " + json.dumps(diagnostics, sort_keys=True), flush=True)
        return
    identity_fd = control._tree.main_fd

    def close_fd(fd: int) -> None:
        """真实held main FD关闭后可抛返回异常；不伪造实际关闭。

        Args:
            fd: 原production FD。
        Returns:
            无。
        Raises:
            RuntimeError: 指定返回未知。
        """
        selected = fd == identity_fd and state["fired"]
        if selected:
            invalid_before_cleanup("main_fd_close")
        original_close(fd)
        if selected and case.endswith("fdclose-runtime"):
            raise RuntimeError("OWNED_SYNTHETIC_FD_CLOSE_RETURN")

    def unlock(fd: int, operation: int) -> None:
        """真实永久锁解除后发SIGINT，保留unknown优先级。

        Args:
            fd: 原永久lock FD。
            operation: 原flock operation。
        Returns:
            无。
        Raises:
            KeyboardInterrupt: 指定返回未知。
        """
        selected = operation == fcntl.LOCK_UN and state["fired"]
        if selected:
            invalid_before_cleanup("unlock")
        original_flock(fd, operation)
        if selected and case.endswith("unlock-sigint"):
            state["cleanup_sigint_sent"] = True
            signal.raise_signal(signal.SIGINT)

    p.os.close, p.fcntl.flock = close_fd, unlock
    try:
        state["armed"] = True
        caught: BaseException | None = None
        try:
            lease.create_outer_request(request=request)
        except BaseException as error:
            caught = error
        diagnostics.update(
            caught=type(caught).__name__,
            poisoned_immediately=control._poisoned,
            lease_live_immediately=lease._live_flag,
            native_committed=state["native_committed"],
            real_sigint=state["sigint_sent"],
            cleanup_real_sigint=state["cleanup_sigint_sent"],
        )
        print("OBSERVED " + json.dumps(diagnostics, sort_keys=True), flush=True)
        assert type(caught) is p.HostStoreCutoverOuterErrorV2
        fatal = any(case.endswith(x) for x in ("close-runtime", "close-sigint", "unlock-sigint", "fdclose-runtime"))
        assert caught.detail_code == ("CLOSE_FAILED" if fatal else "COMMIT_UNKNOWN")
        assert control._poisoned and not lease._live_flag and cleanup[0] == "sqlite_close"
        # 真正old native连接已由production关闭，不能据它的self-visible行ACK。
        if not fatal:
            with pytest.raises(sqlite3.ProgrammingError):
                actual_connections[0].execute("SELECT 1")
        accesses: list[str] = []
        original_stat, original_fstat = os.stat, os.fstat

        def forbidden_stat(fd: int) -> os.stat_result:
            """旧能力探测期间任何FD访问均使测试失败。

            Args:
                fd: 不允许访问的FD。
            Returns:
                不返回。
            Raises:
                AssertionError: 失效后仍进行FD I/O。
            """
            accesses.append("fstat")
            raise AssertionError("OLD_CAPABILITY_FD_IO")

        def forbidden_path_stat(
            path: str | Path, *, dir_fd: int | None = None, follow_symlinks: bool = True
        ) -> os.stat_result:
            """旧能力探测期间任何path stat均失败，不让路径访问漏出I/O0断言。

            Args:
                path: 不允许访问的路径。
                dir_fd: 不允许访问的父FD。
                follow_symlinks: 原stat flags。
            Returns:
                不返回。
            Raises:
                AssertionError: 失效后仍尝试路径I/O。
            """
            accesses.append("stat")
            raise AssertionError("OLD_CAPABILITY_PATH_IO")

        p.os.fstat = forbidden_stat
        p.os.stat = forbidden_path_stat
        try:
            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                control.acquire_lease()
            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                lease.read_outer_request(scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id)
            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                lease.create_outer_request(request=request)
            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                lease.publish_outer_preparation(preparation=_preparation(request))
            with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="HANDLE_INVALID"):
                lease.close_outer_attempt(abort=_abort(request))
            if fatal:
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                    control.close()
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                    lease.close()
                with pytest.raises(p.HostStoreCutoverOuterErrorV2, match="CLOSE_FAILED"):
                    p.open_host_store_cutover_control_v2(
                        workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
                    )
            else:
                control.close()
                lease.close()
            assert not accesses
        finally:
            p.os.stat, p.os.fstat = original_stat, original_fstat
        if not fatal:
            fresh = p.open_host_store_cutover_control_v2(
                workspace_root=workspace, maintenance_scope=scope, private_creation_umask_authority=authority
            )
            fresh_lease = fresh.acquire_lease()
            assert actual_connections[-1] is not actual_connections[0]
            restored = fresh_lease.read_outer_request(
                scope_sha256=scope.scope_sha256, outer_attempt_id=request.outer_attempt_id
            )
            assert (restored is None) == before
            if restored is not None:
                assert restored.request == request and _wire(restored.request) == _wire(request)
            fresh_lease.close()
            fresh.close()
            diagnostics["fresh_distinct_actual_exact_or_absent"] = True
        diagnostics.update(old_capabilities_io_zero=True, cleanup_before_invalid=False, cleanup_unknown=fatal)
        print("RESULT " + json.dumps(diagnostics, sort_keys=True), flush=True)
    finally:
        state["enforce_cleanup"] = False
        p.os.close, p.fcntl.flock = original_close, original_flock
        if not control._closed and not control._close_uncertain:
            control.close()
        assert not (workspace / ".dayu/host/dayu_host.db").exists()


_DRIVER = """import sys
import sqlite3
import os
import fcntl
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tests.application.test_host_store_v3_cutover_protocol import _run_child_case, _run_commit_exit_case
original_connect = sqlite3.connect
original_ops = (os.pread, os.write, os.fsync, os.unlink, os.rmdir, fcntl.flock, os.open, os.mkdir, os.close, os.fstat)
try:
    if sys.argv[3].startswith('e2-'):
        from tests.application.test_host_store_v3_quiescence_evidence_recovery import _run_e2_child_case
        _run_e2_child_case(Path(sys.argv[2]), sys.argv[3])
    elif sys.argv[3].startswith('m1-'):
        _run_commit_exit_case(Path(sys.argv[2]), sys.argv[3])
    else:
        _run_child_case(Path(sys.argv[2]), sys.argv[3])
finally:
    sqlite3.connect = original_connect
    os.pread, os.write, os.fsync, os.unlink, os.rmdir, fcntl.flock, os.open, os.mkdir, os.close, os.fstat = original_ops
"""


def _child_command(tmp_path: Path, case: str) -> tuple[list[str], dict[str, str]]:
    """为固定synthetic driver绑定解释器/owned cwd/env；不允许业务argv。

    Args:
        tmp_path: pytest创建的本case私有临时目录。
        case: 固定合成边界用例名。
    Returns:
        本函数概览所述的 tuple[list[str], dict[str, str]] 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    repo = Path(__file__).resolve().parents[2]
    driver = tmp_path / ("driver-" + case + ".py")
    driver.write_text(_DRIVER)
    command = [sys.executable, "-I", "-B"]
    coverage_dir = os.environ.get("L0_COVERAGE_DIR")
    if coverage_dir:
        data = Path(coverage_dir) / (".coverage.child-" + tmp_path.name + "-" + case)
        command += [
            "-m",
            "coverage",
            "run",
            "--branch",
            "--include=*/dayu/host/host_store_v3_cutover_protocol.py,*/dayu/host/host_store_v3_quiescence_evidence.py",
            "--data-file=" + str(data),
        ]
    command += [str(driver), str(repo), str(tmp_path / "workspace"), case]
    env = {"HOME": str(tmp_path), "TMPDIR": str(tmp_path), "PATH": "", "PYTHONDONTWRITEBYTECODE": "1"}
    return command, env


def _child(tmp_path: Path, case: str) -> subprocess.CompletedProcess[str]:
    """实跑一个owned新session child，异常/timeout整组清理；仅返回bounded合成输出。

    Args:
        tmp_path: pytest创建的本case私有临时目录。
        case: 固定合成边界用例名。
    Returns:
        本函数概览所述的 subprocess.CompletedProcess[str] 结果。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    command, env = _child_command(tmp_path, case)
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp_path,
        env=env,
        text=True,
        close_fds=True,
        start_new_session=True,
    )
    try:
        out, err = process.communicate(timeout=40)
        assert len(out.encode()) + len(err.encode()) < 131072
        exit_code = process.wait(timeout=5)
        _receipt(tmp_path, case, command, exit_code, out, err)
        assert process.returncode == 0, out + err
        return subprocess.CompletedProcess(command, process.returncode, out, err)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def _receipt(tmp_path: Path, case: str, command: list[str], exit_code: int, stdout: str, stderr: str) -> None:
    """仅正式验证时将bounded合成child ledger写入显式owned coverage目录。

    Args:
        tmp_path: 此case的pytest私有cwd。
        case: 固定合成用例名。
        command: 绑定解释器与固定driver的真实argv。
        exit_code: 已wait的真实进程退出码。
        stdout: 有界合成结果，不含业务数据。
        stderr: 有界工具诊断。
    Returns:
        无。
    Raises:
        OSError: 显式审计目录不可写，不能冒称已保存证据。
    """
    configured = os.environ.get("L0_COVERAGE_DIR")
    if configured is not None:
        directory = Path(configured) / "receipts"
        directory.mkdir(mode=0o700, exist_ok=True)
        (directory / (tmp_path.name + "-" + case + ".json")).write_text(
            json.dumps(
                {
                    "case": case,
                    "cwd": str(tmp_path),
                    "argv": command,
                    "exit_code": exit_code,
                    "stdout": stdout,
                    "stderr": stderr,
                },
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
            )
            + "\n"
        )


@pytest.mark.parametrize(
    "case",
    [
        "normal",
        "intent-only",
        "busy",
        "commit-before",
        "commit-after",
        "empty-preexisting",
        "foreign-view",
        "foreign-virtual",
        "foreign-table",
        "foreign-v2",
        "bad-mode",
        "symlink-main",
        "hardlink-main",
        "journal",
        "short-pread",
        "extra-eof",
        "copy-zero",
        "scratch-extra",
        "source-drift",
        "clone-close",
        "scratch-unlink",
        "scratch-rmdir",
        "scratch-fsync",
        "namespace-sync",
        "close-unknown",
        "unlock-unknown",
        "fd-path-replace",
        "fork",
        "projection-allocated",
        "projection-binding",
        "projection-terminal",
        "projection-final",
        "projection-splice-begin",
        "projection-splice-sample2",
        "projection-splice-epoch",
        "projection-splice-final",
        "sql-constraints",
        "orphan-wal",
        "orphan-shm",
        "row-orphan",
        "row-counter",
        "row-scope",
        "row-filehash",
        "row-context",
        "marker-missing",
        "marker-mismatch",
        "prepared-conflict",
        "abort-conflict",
        "prep-after-closed",
        "missing-intent-prep",
        "expected-predecessor",
        "wrong-os",
        "closed-conn",
        "forged-lease",
    ],
)
def test_actual_metadata_owner_and_failure_preimages(tmp_path: Path, case: str) -> None:
    """真实SQLite/WAL/FULL/marker和fresh绑定，foreign文件保留无写；不接触业务DB。

    Args:
        tmp_path: pytest创建的本case私有临时目录。
        case: 固定合成边界用例名。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    result = _child(tmp_path, case)
    assert "RESULT " in result.stdout


@pytest.mark.parametrize(
    ("cut", "recovery"),
    [
        ("pause-before-commit", "recover-absent"),
        ("pause-root-before", "recover-creation"),
        ("pause-root-after", "recover-creation"),
        ("pause-lock-before", "recover-creation"),
        ("pause-lock-after", "recover-creation"),
        ("pause-main-before", "recover-creation"),
        ("pause-main-after", "recover-creation"),
        ("pause-format-before", "recover-creation"),
        ("pause-format-after", "recover-absent"),
        ("pause-after-commit", "recover"),
        ("pause-intent", "recover"),
        ("pause-prep", "recover-prep"),
        ("pause-abort", "recover-abort"),
    ],
)
def test_real_sigkill_cut_and_fresh_process_exact_recovery(tmp_path: Path, cut: str, recovery: str) -> None:
    """杀掉到真实cut的owned child；fresh owner不得用旧connection/内存当durable ACK。

    Args:
        tmp_path: pytest创建的本case私有临时目录。
        cut: 签名明确列出的cut字段；语义见本函数概览。
        recovery: 签名明确列出的recovery字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    command, env = _child_command(tmp_path, cut)
    child = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp_path,
        env=env,
        text=True,
        close_fds=True,
        start_new_session=True,
    )
    try:
        assert child.stdout is not None
        assert select.select([child.stdout], [], [], 20)[0], "synthetic cut barrier timeout"
        assert child.stdout.readline().strip() == "READY"
        # 不poll/reap后再按旧PGID发信号：这个尚未reap的child保留PID锚点。
        os.killpg(child.pid, signal.SIGKILL)
        exit_code = child.wait(timeout=5)
        _receipt(tmp_path, cut, command, exit_code, "READY\nSIGKILL_AFTER_ACTUAL_BOUNDARY\n", "")
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=5)
        for stream in (child.stdin, child.stdout, child.stderr):
            if stream is not None:
                stream.close()
    assert "RESULT " in _child(tmp_path, recovery).stdout


@pytest.mark.parametrize("contender", ["contender", "contender-other"])
def test_permanent_lease_real_two_process_serialization(tmp_path: Path, contender: str) -> None:
    """same/different raw16均受同一永久lease串行，holder死亡后fresh精确读原intent。

    Args:
        tmp_path: pytest创建的本case私有临时目录。
        contender: 签名明确列出的contender字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        AssertionError: 合成输入、公开结果或独立边界证据不满足本用例合同。
    """
    command, env = _child_command(tmp_path, "hold-lease")
    holder = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp_path,
        env=env,
        text=True,
        close_fds=True,
        start_new_session=True,
    )
    try:
        assert holder.stdout is not None
        assert select.select([holder.stdout], [], [], 20)[0]
        assert holder.stdout.readline().strip() == "READY"
        assert '"busy": true' in _child(tmp_path, contender).stdout
        os.killpg(holder.pid, signal.SIGKILL)
        exit_code = holder.wait(timeout=5)
        _receipt(tmp_path, "hold-lease", command, exit_code, "READY\nSIGKILL_HELD_LEASE\n", "")
    finally:
        if holder.poll() is None:
            os.killpg(holder.pid, signal.SIGKILL)
            holder.wait(timeout=5)
        for stream in (holder.stdin, holder.stdout, holder.stderr):
            if stream is not None:
                stream.close()
    assert '"actual_rebound": true' in _child(tmp_path, "recover").stdout


@pytest.mark.parametrize(
    "case",
    [
        "m1-before-sigint",
        "m1-after-sigint",
        "m1-before-runtime",
        "m1-after-runtime",
        "m1-before-exit",
        "m1-after-exit",
        "m1-before-sigint-close-runtime",
        "m1-after-sigint-close-sigint",
        "m1-after-runtime-unlock-sigint",
        "m1-before-exit-fdclose-runtime",
    ],
)
def test_m1_native_commit_non_sqlite_exits_invalidate_before_cleanup(tmp_path: Path, case: str) -> None:
    """独占child真实COMMIT前后中断，旧能力I/O0；关闭未知必须等parent退出。

    Args:
        tmp_path: pytest私有合成cwd。
        case: 固定native返回边界故障。
    Returns:
        无。
    Raises:
        AssertionError: 失效/优先级或同key fresh actual恢复违约。
    """
    assert '"old_capabilities_io_zero": true' in _child(tmp_path, case).stdout
    if any(case.endswith(x) for x in ("close-runtime", "close-sigint", "unlock-sigint", "fdclose-runtime")):
        recovery = "m1-recover-before" if case.startswith("m1-before") else "m1-recover-after"
        assert '"fresh_actual_exact_or_absent": true' in _child(tmp_path, recovery).stdout


def test_e2_private_lease_abi_exact_same_owner() -> None:
    """四项Host私有ABI精确，不扩大L0公开面或接入第二store。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: ABI或实际同源落点漂移。
    """
    tree = ast.parse(Path(p.__file__).read_text())
    lease = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HostStoreCutoverControlLeaseV2")
    methods = {n.name: n for n in lease.body if isinstance(n, ast.FunctionDef)}
    signatures = {
        "_evidence_transaction_v2": "def f(self) -> AbstractContextManager[sqlite3.Connection]: pass",
        "_evidence_outer_readback_v2": "def f(self, *, maintenance_scope: HostStoreMaintenanceScopeV1, outer: HostStoreCutoverOuterReadyV2, private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1) -> HostStoreCutoverOuterReadbackV2: pass",
        "_evidence_current_outer_readback_v2": "def f(self, *, maintenance_scope: HostStoreMaintenanceScopeV1, outer: HostStoreCutoverOuterReadyV2, private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1) -> HostStoreCutoverOuterReadbackV2: pass",
        "_invalidate_evidence_control_v2": "def f(self) -> None: pass",
    }
    for name, signature in signatures.items():
        expected = ast.parse(signature).body[0]
        assert isinstance(expected, ast.FunctionDef) and expected.returns is not None
        actual = methods[name]
        assert actual.returns is not None
        assert ast.dump(actual.args) == ast.dump(expected.args)
        assert ast.dump(actual.returns) == ast.dump(expected.returns)
    assert all(name not in p.__all__ for name in signatures)
    selected = ast.unparse(methods["_evidence_outer_readback_v2"])
    current = ast.unparse(methods["_evidence_current_outer_readback_v2"])
    assert "_selected_readback" in selected and "foreign_key_check" not in selected
    assert "_history_head" in current and "LEFT JOIN" in current
    transaction = ast.unparse(methods["_evidence_transaction_body_v2"])
    assert "_connection" in transaction and "_commit" in transaction and "db.in_transaction" in transaction
