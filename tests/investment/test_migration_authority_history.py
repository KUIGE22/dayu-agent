"""在 CPU 上核对 0010 迁移来源回执的封闭历史。"""

from collections.abc import Sequence
from dataclasses import replace
from hashlib import sha256
import json
from typing import TypeAlias
from uuid import UUID

import pytest

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_carrier import _DDL_SHA256, CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import _read_receipt_graph

_Json: TypeAlias = str | int | float | bool | None | list["_Json"] | dict[str, "_Json"]
_Catalog: TypeAlias = dict[str, _Json]
_Cell: TypeAlias = _Json | UUID
_Row: TypeAlias = dict[str, _Cell]

_CARRIER = "public.dayu_migration_authority_receipts_v1"
_BOOTSTRAP = "BOOTSTRAP_AUTHORITY_V1"
_P_MARKER = "dayu.schema-authority/bootstrap-carrier/v1"
_REVISION = "0010_agent_run_outcomes"
_BASELINE = "0008_candidate_intake"
_FEATURE_MARKER = "dayu.schema-authority/0010-created/v1"
_FUNCTION_OWNER = "dayu_platform_function_owner"
_SYSTEM_EXECUTOR = "dayu_platform_system_executor"
_CONFLICT = "^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"
_BRANCHES = {
    "P": ("BOOTSTRAP_PROVISION", "CARRIER", _BOOTSTRAP, _CARRIER, _P_MARKER),
    "B": ("BASELINE_CAPTURE", "BASELINE_0008", _REVISION, _BASELINE, _FEATURE_MARKER),
    "F": ("OBJECT_CREATE", "FUNCTION_OWNER", _REVISION, _FUNCTION_OWNER, _FEATURE_MARKER),
    "E": ("OBJECT_CREATE", "SYSTEM_EXECUTOR", _REVISION, _SYSTEM_EXECUTOR, _FEATURE_MARKER),
    "I": ("REVISION_INSTALL", "REVISION_0010", _REVISION, _REVISION, _FEATURE_MARKER),
    "R": ("REVISION_RETIRE", "REVISION_0010", _REVISION, _REVISION, _FEATURE_MARKER),
}


def _provision_catalog() -> _Catalog:
    """构造与外部锚独立绑定的合成技术目录。"""
    return {
        "relation_oid": 30400,
        "rowtype_oid": 30401,
        "owner_oid": 10,
        "columns": [],
        "constraints": [],
        "indexes": [],
        "triggers": [],
        "policies": [],
        "table_acl_raw": None,
        "effective_table_acl": [],
        "effective_column_acl": [],
        "rls_enabled": False,
        "rls_forced": False,
    }


def _catalog_bytes(catalog: _Catalog) -> bytes:
    """返回合成目录的规范字节。"""
    return json.dumps(catalog, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def _anchor() -> CarrierIdentity:
    """生成仅用于 CPU 测试的外部锚身份。"""
    return CarrierIdentity(
        receipt_id=UUID(int=101), operation_id=UUID(int=1001), cluster_system_identifier="17000000000000000000",
        database_oid=16388, database_name="authority_fixture", creator_role_oid=10, creator_role_name="postgres",
        relation_oid=30400, rowtype_oid=30401, creator_backend_pid=201, creator_top_xid8="301",
        technical_ddl_sha256=_DDL_SHA256,
        provision_catalog_sha256=sha256(_catalog_bytes(_provision_catalog())).hexdigest(),
    )


def _role_catalog(name: str, role_oid: int) -> _Catalog:
    """构造无额外成员或依赖的合成角色目录。"""
    return {
        "role_oid": role_oid,
        "role_name": name,
        "can_login": False,
        "inherits": False,
        "superuser": False,
        "can_create_database": False,
        "can_create_role": False,
        "replication": False,
        "bypass_rls": False,
        "connection_limit": -1,
        "valid_until_is_null": True,
        "role_config_is_null": True,
        "marker": _FEATURE_MARKER,
        "memberships": [],
        "shared_dependencies": [],
    }


def _row(
    anchor: CarrierIdentity, branch: str, number: int, prior: UUID | None, *,
    operation: int, object_oid: int, before: _Catalog | None, after: _Catalog,
) -> _Row:
    """生成包含 PostgreSQL 原生标量的合成持久行。"""
    receipt_kind, object_kind, revision, name, marker = _BRANCHES[branch]
    return {
        "receipt_id": UUID(int=number),
        "operation_id": UUID(int=operation),
        "prior_receipt_id": prior,
        "receipt_kind": receipt_kind,
        "cluster_system_identifier": anchor.cluster_system_identifier,
        "database_oid": anchor.database_oid,
        "creator_role_oid": anchor.creator_role_oid,
        "database_name": anchor.database_name,
        "creator_role_name": anchor.creator_role_name,
        "creator_backend_pid": operation - 800,
        "creator_top_xid8": str(operation - 700),
        "creator_revision": revision,
        "marker": marker,
        "object_kind": object_kind,
        "object_oid": object_oid,
        "object_name": name,
        "before_catalog": before,
        "after_catalog": after,
    }


def _p(anchor: CarrierIdentity) -> _Row:
    """生成与锚完全一致的 P 根记录。"""
    return _row(
        anchor, "P", anchor.receipt_id.int, None,
        operation=anchor.operation_id.int, object_oid=anchor.relation_oid, before=None, after=_provision_catalog(),
    )


def _as_id(row: _Row) -> UUID:
    """取得合成行中真实 UUID 类型的记录标识。"""
    receipt_id = row["receipt_id"]
    assert isinstance(receipt_id, UUID)
    return receipt_id


def _install(anchor: CarrierIdentity, prior: UUID, *, operation: int, role_start: int) -> tuple[_Row, ...]:
    """生成同一操作、同一事务的合成 B/F/E/I。"""
    baseline: _Catalog = {"head": _BASELINE, "parent_catalog": {"frozen": True}}
    installed: _Catalog = {"head": _REVISION, "owner_oids": [role_start, role_start + 1]}
    first = operation * 10
    return (
        _row(anchor, "B", first, prior, operation=operation,
             object_oid=anchor.database_oid, before=baseline.copy(), after=baseline),
        _row(anchor, "F", first + 1, UUID(int=first), operation=operation,
             object_oid=role_start, before=None, after=_role_catalog(_FUNCTION_OWNER, role_start)),
        _row(anchor, "E", first + 2, UUID(int=first + 1), operation=operation,
             object_oid=role_start + 1, before=None, after=_role_catalog(_SYSTEM_EXECUTOR, role_start + 1)),
        _row(anchor, "I", first + 3, UUID(int=first + 2), operation=operation,
             object_oid=anchor.database_oid, before=baseline.copy(), after=installed),
    )


def _history(anchor: CarrierIdentity) -> tuple[_Row, ...]:
    """生成合成 P、安装、退休和重新安装各阶段。"""
    root = _p(anchor)
    first = _install(anchor, _as_id(root), operation=1002, role_start=30500)
    installed_catalog = first[-1]["after_catalog"]
    assert isinstance(installed_catalog, dict)
    retired = _row(
        anchor, "R", 500, _as_id(first[-1]), operation=1003, object_oid=anchor.database_oid,
        before=installed_catalog.copy(), after={"resolved_target": "base", "boundary": _BASELINE},
    )
    second = _install(anchor, _as_id(retired), operation=1004, role_start=30600)
    return (root, *first, retired, *second)


@pytest.mark.parametrize("length", (1, 5, 6, 10), ids=("provision", "installed", "retired", "reinstalled"))
def test_structural_history_orders_only_by_prior_id(length: int) -> None:
    """已提交前沿按显式 prior 排序，与输入顺序及 UUID 顺序无关。"""
    anchor = _anchor()
    rows = _history(anchor)[:length]
    graph = _read_receipt_graph(rows[::-1], anchor)
    assert tuple(receipt.receipt_id for receipt in graph) == tuple(_as_id(row) for row in rows)
    assert tuple(receipt.receipt_kind for receipt in graph) == tuple(row["receipt_kind"] for row in rows)
    assert tuple(receipt.object_kind for receipt in graph) == tuple(row["object_kind"] for row in rows)
    assert graph[0].before_catalog is None
    assert graph[0].after_catalog == _catalog_bytes(_provision_catalog())
    if length >= 5:
        assert graph[1].before_catalog == graph[1].after_catalog == graph[4].before_catalog
        baseline = rows[1]["after_catalog"]
        assert isinstance(baseline, dict)
        baseline["head"] = "changed after decode"
        assert graph[1].after_catalog == graph[4].before_catalog
        assert graph[1].after_catalog != _catalog_bytes(baseline)


def _assert_rejected(rows: Sequence[_Row], anchor: CarrierIdentity) -> None:
    """确认结构冲突走固定诊断。"""
    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
        _read_receipt_graph(rows, anchor)


@pytest.mark.parametrize("length", (0, 2, 3, 4, 7, 8, 9))
def test_structural_history_rejects_incomplete_frontier(length: int) -> None:
    """已提交历史不得在 B/F/E 阶段结束。"""
    anchor = _anchor()
    _assert_rejected(_history(anchor)[:length], anchor)


def test_structural_history_rejects_forks_unreachable_rows_and_duplicates() -> None:
    """拒绝在同一前驱上分叉、缺失前驱、循环和重复回执标识。"""
    anchor = _anchor()
    root, baseline, function, executor, installed, *_ = _history(anchor)
    install = (root, baseline, function, executor, installed)
    fork: _Row = {**baseline, "receipt_id": UUID(int=501), "operation_id": UUID(int=1200)}
    unreachable: _Row = {**baseline, "receipt_id": UUID(int=502), "prior_receipt_id": UUID(int=99999)}
    second_root: _Row = {**root, "receipt_id": UUID(int=503), "operation_id": UUID(int=1201)}
    cyclic_executor: _Row = {**executor, "prior_receipt_id": _as_id(installed)}
    skipped_function: _Row = {**executor, "prior_receipt_id": _as_id(baseline)}
    for rows in (
        (*install, fork), (*install, unreachable), (*install, second_root), (*install, installed),
        (root, baseline, function, cyclic_executor, installed), (root, baseline, skipped_function, installed),
    ):
        _assert_rejected(rows, anchor)


@pytest.mark.parametrize(("index", "key", "value"), (
    pytest.param(0, "receipt_id", "00000000-0000-0000-0000-000000000065", id="uuid-as-text"),
    pytest.param(0, "object_oid", 30401, id="p-carrier-oid"),
    pytest.param(0, "after_catalog", {"relation_oid": 30400}, id="p-catalog-sha"),
    pytest.param(0, "creator_top_xid8", "0301", id="noncanonical-xid"),
    pytest.param(0, "before_catalog", {}, id="p-before-not-null"),
    pytest.param(1, "database_oid", 16389, id="database-drift"),
    pytest.param(1, "creator_role_oid", True, id="boolean-oid"),
    pytest.param(1, "cluster_system_identifier", "17000000000000000001", id="cluster-drift"),
    pytest.param(1, "object_oid", 30400, id="b-not-database-oid"),
    pytest.param(1, "creator_revision", "0009_agent_run_outcomes", id="obsolete-revision"),
    pytest.param(2, "marker", _P_MARKER, id="mixed-tuple-marker"),
    pytest.param(2, "operation_id", UUID(int=2202), id="install-split-operation"),
    pytest.param(2, "creator_backend_pid", 999, id="install-split-backend"),
    pytest.param(2, "creator_top_xid8", "888", id="install-split-transaction"),
    pytest.param(2, "after_catalog", [], id="non-object-catalog"),
    pytest.param(4, "before_catalog", {"head": _BASELINE, "parent_catalog": {"frozen": 1}}, id="bool-int"),
    pytest.param(5, "before_catalog", {"head": _REVISION}, id="retire-before-does-not-match-install"),
))
def test_structural_history_rejects_mismatched_fields(index: int, key: str, value: _Cell) -> None:
    """原生标量、锚身份、联合值、事务和目录链必须完全一致。"""
    anchor = _anchor()
    rows = _history(anchor)
    rows[index][key] = value
    _assert_rejected(rows, anchor)


def test_structural_history_rejects_row_shape_and_wrong_anchor() -> None:
    """拒绝未知字段、缺少字段以及与技术 DDL 不一致的外部锚。"""
    anchor = _anchor()
    root = _p(anchor)
    extra = {**root, "extra": None}
    missing = root.copy()
    del missing["before_catalog"]
    _assert_rejected((extra,), anchor)
    _assert_rejected((missing,), anchor)
    _assert_rejected((root,), replace(anchor, technical_ddl_sha256="0" * 64))


@pytest.mark.parametrize("case", ("retire-reuses-install-op", "reinstall-reuses-earlier-op", "same-xid"))
def test_structural_history_rejects_reused_operation_or_transaction(case: str) -> None:
    """跨操作边禁止复用先前操作和顶层事务。"""
    anchor = _anchor()
    rows = _history(anchor)
    if case == "retire-reuses-install-op":
        rows[5]["operation_id"] = rows[4]["operation_id"]
    elif case == "reinstall-reuses-earlier-op":
        for row in rows[6:]:
            row["operation_id"] = rows[1]["operation_id"]
    else:
        for row in rows[6:]:
            row["creator_top_xid8"] = rows[1]["creator_top_xid8"]
    _assert_rejected(rows, anchor)


@pytest.mark.parametrize("reused_oid", (10, 30500, 30601), ids=("bootstrap", "retired-role", "peer-role"))
def test_structural_history_rejects_reused_role_oid(reused_oid: int) -> None:
    """以结构正确的角色目录验证来源 OID 不得复用。"""
    anchor = _anchor()
    rows = _history(anchor)
    rows[7]["object_oid"] = reused_oid
    rows[7]["after_catalog"] = _role_catalog(_FUNCTION_OWNER, reused_oid)
    _assert_rejected(rows, anchor)


@pytest.mark.parametrize("change", ("referenced-class", "local-class", "parent", "foreign-database", "duplicate"))
def test_structural_history_rejects_impossible_retired_role_dependency(change: str) -> None:
    """历史角色已经退休时仍要求共享依赖的类及对象槽位一致。"""
    anchor = _anchor()
    rows = _history(anchor)[:6]
    column: _Catalog = {
        "kind": "column", "schema_name": "dayu_platform", "object_name": "job_id",
        "parent_relation_oid": 40401, "parent_relation_name": "jobs", "argument_type_oids": None,
    }
    dependency: _Catalog = {
        "database_oid": anchor.database_oid, "class_oid": 1259, "object_oid": 40401,
        "object_subid": 1, "referenced_class_oid": 1260, "referenced_object_oid": 30500,
        "dependency_type": "a", "local_identity": column,
    }
    dependencies: list[_Json] = [dependency]
    catalog = _role_catalog(_FUNCTION_OWNER, 30500)
    catalog["shared_dependencies"] = dependencies
    rows[2]["after_catalog"] = catalog
    assert _read_receipt_graph(rows, anchor)[-1].node == "R"
    if change == "referenced-class":
        dependency["referenced_class_oid"] = 1259
    elif change == "local-class":
        dependency["class_oid"] = 1255
    elif change == "parent":
        column["parent_relation_oid"] = 40402
    elif change == "foreign-database":
        dependency["database_oid"] = anchor.database_oid + 1
        dependency["local_identity"] = None
    else:
        dependencies.append(dependency.copy())
    _assert_rejected(rows, anchor)


def test_structural_history_rejects_retirement_to_unregistered_revision() -> None:
    """退休目标只允许原八个历史 revision 或 base。"""
    anchor = _anchor()
    rows = _history(anchor)[:6]
    rows[-1]["after_catalog"] = {"resolved_target": "0009_source_byte_capture"}
    _assert_rejected(rows, anchor)
