"""验证 F0 原迁移的固定源码集合与文件身份。"""

from importlib import import_module
from pathlib import Path
import shutil
from types import CodeType, FunctionType

import pytest
from alembic.script import ScriptDirectory

from dayu.investment.storage import db as storage_db
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import (
    _VERSIONS,
    _check_historical_sources,
    assert_historical_migration_scripts,
)

_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_FIRST = "0001_platform_foundation.py"
_JOB_IDENTITY = "0006_job_request_identity"
_STRICT_EVIDENCE = "0007_strict_evidence"
_CANDIDATE_INTAKE = "0008_candidate_intake"
_QUALIFIED_0005 = "dayu.investment.storage.migrations.versions.0005_source_connectors_health"


@pytest.mark.parametrize(
    "change", ("same-length", "missing", "extra", "bytecode", "symlink", "directory-symlink", "package-init")
)
def test_historical_sources_reject_drift(tmp_path: Path, change: str) -> None:
    """拒绝源码字节、集合和路径类型漂移。

    Args:
        tmp_path: 测试独占目录。
        change: 在冻结副本上施加的单项偏离。

    Returns:
        无。

    Raises:
        AssertionError: 固定源码集合无法读回，或偏离未被拒绝。
    """
    versions = tmp_path / "versions"
    versions.mkdir()
    for path in _VERSIONS.glob("000*.py"):
        shutil.copyfile(path, versions / path.name)
    initializer = versions / "__init__.py"
    shutil.copyfile(_VERSIONS / initializer.name, initializer)
    _check_historical_sources(versions)
    first = versions / _FIRST
    if change == "same-length":
        original = first.read_bytes()
        first.write_bytes(original[:-1] + b"#")
    elif change == "missing":
        first.unlink()
    elif change == "extra":
        (versions / "0009_unregistered.py").touch()
    elif change == "bytecode":
        (versions / "0009_unregistered.pyc").touch()
    elif change == "symlink":
        first.unlink()
        first.symlink_to(_VERSIONS / _FIRST)
    elif change == "package-init":
        initializer.write_bytes(initializer.read_bytes()[:-1] + b"#")
    else:
        alias = tmp_path / "alias"
        alias.symlink_to(versions, target_is_directory=True)
        versions = alias
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        _check_historical_sources(versions)


@pytest.mark.parametrize("change", ("entry", "helper", "code-path", "stack-size", "foreign-globals"))
def test_historical_scripts_reject_loaded_function_drift(change: str) -> None:
    """核对冻结磁盘源码不变时，已加载函数的各类偏差仍被拒绝。

    Args:
        change: 独占 Alembic 模块的函数偏离方式。

    Returns:
        无。

    Raises:
        AssertionError: 图头正常时原函数未被接受，或载入偏离未被拒绝。
    """
    script = ScriptDirectory(str(_VERSIONS.parent))
    assert_historical_migration_scripts(script)
    node = script.get_revision(_CANDIDATE_INTAKE)
    namespace = vars(node.module)
    if change in {"entry", "helper"}:
        name = "upgrade" if change == "entry" else "_baseline"
        raw = compile(f"def {name}():\n    return None\n", node.path, "exec", dont_inherit=True)
        code = next(code for code in raw.co_consts if isinstance(code, CodeType))
        namespace[name] = FunctionType(code, namespace)
    else:
        original = namespace["upgrade"]
        assert isinstance(original, FunctionType)
        if change == "code-path":
            original.__code__ = original.__code__.replace(co_filename="different_revision.py")
        elif change == "stack-size":
            original.__code__ = original.__code__.replace(co_stacksize=original.__code__.co_stacksize + 1)
        else:
            namespace["upgrade"] = FunctionType(original.__code__, dict(namespace))
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        assert_historical_migration_scripts(script)


@pytest.mark.parametrize(
    ("revision", "name", "replacement"),
    (
        ("0001_platform_foundation", "PLATFORM_APP_ROLE", "wrong_app_role"),
        (_STRICT_EVIDENCE, "PlatformMigrationAdmissionError", RuntimeError),
        (_CANDIDATE_INTAKE, "_SCHEMA", "wrong_schema"),
        (_JOB_IDENTITY, "importlib", None),
    ),
)
def test_historical_scripts_reject_local_binding_drift(
    revision: str, name: str, replacement: str | type[RuntimeError] | None,
) -> None:
    """参数为冻结 revision 与待替换绑定。保持函数代码，核对本地绑定偏离被拒绝。"""
    script = ScriptDirectory(str(_VERSIONS.parent))
    assert_historical_migration_scripts(script)
    vars(script.get_revision(revision).module)[name] = replacement
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        assert_historical_migration_scripts(script)


@pytest.mark.parametrize(("revision", "name"), (
    *[(_JOB_IDENTITY, name) for name in (
        "_JOB_TABLE", "_DEFINITION_TABLE", "_FUNCTION_NAME", "_TRIGGER_NAME", "_FUNCTION_BODY",
        "_HEX64", "_IDENTITY_COLUMNS", "_CHECK_NAMES", "_OBJECT_NAMES", "_EXPECTED_0005_TABLES",
        "_APP_JOB_RUN_UPDATE_COLUMNS", "_SENSITIVE_KEYS",
    )],
    *[(_STRICT_EVIDENCE, name) for name in (
        "_TABLES", "_DROP_TABLES", "_BASELINE_TABLES", "_BASELINE_PUBLIC_TABLES", "_FUNCTIONS", "_TRIGGERS",
        "_TABLE_DDL", "_INDEX_DDL", "_NEW_CONSTRAINTS", "_NEW_INDEXES", "_DECIMAL_FUNCTION",
        "_PYTHON_STRIP_CHARS_SQL", "_LOCATOR_FUNCTION", "_DIGEST_FUNCTION", "_APPEND_GUARD_FUNCTION",
    )],
    *[(_CANDIDATE_INTAKE, name) for name in (
        "_TABLE", "_TRIGGER", "_GUARD_BODY", "_OWN_NAMES", "_BASELINE_TABLES", "_PUBLIC_TABLES",
        "_TABLE_DDL", "_EXPECTED_CATALOG_SHA256", "_CATALOG_QUERIES",
    )],
))
def test_historical_scripts_reject_changed_runtime_value(revision: str, name: str) -> None:
    """参数为原版本及保留类型与长度的单项运行时偏离。未拒绝或触及冻结源码时抛断言。"""
    script = ScriptDirectory(str(_VERSIONS.parent))
    assert_historical_migration_scripts(script)
    node = script.get_revision(revision)
    namespace = vars(node.module)
    source_path = Path(node.path)
    source = source_path.read_bytes()
    original = namespace[name]
    if type(original) is str:
        replacement = "?" if original[-1] != "?" else "!"
        namespace[name] = original[:-1] + replacement
    elif type(original) is tuple:
        namespace[name] = (original[1], original[0], *original[2:])
    else:
        assert type(original) is frozenset
        member = min(original)
        namespace[name] = (original - {member}) | {member[:-1] + "?"}
    assert type(namespace[name]) is type(original) and len(namespace[name]) == len(original)
    assert source_path.read_bytes() == source
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        assert_historical_migration_scripts(script)


@pytest.mark.parametrize(("revision", "name", "fault"), (
    (_JOB_IDENTITY, "_FUNCTION_BODY", "non-text"),
    (_JOB_IDENTITY, "_OBJECT_NAMES", "list"),
    (_JOB_IDENTITY, "_CHECK_NAMES", "member-too-long"),
    (_JOB_IDENTITY, "_HEX64", "mutable-set"),
    (_STRICT_EVIDENCE, "_LOCATOR_FUNCTION", "non-text"),
    (_STRICT_EVIDENCE, "_TABLE_DDL", "member-too-long"),
    (_STRICT_EVIDENCE, "_TRIGGERS", "list"),
    (_STRICT_EVIDENCE, "_BASELINE_TABLES", "mutable-set"),
    (_CANDIDATE_INTAKE, "_TABLE_DDL", "non-text"),
    (_CANDIDATE_INTAKE, "_CATALOG_QUERIES", "list"),
    (_CANDIDATE_INTAKE, "_CATALOG_QUERIES", "member"),
    (_CANDIDATE_INTAKE, "_PUBLIC_TABLES", "mutable-set"),
    (_CANDIDATE_INTAKE, "_CATALOG_QUERIES", "missing"),
))
def test_historical_scripts_reject_invalid_runtime_shape(revision: str, name: str, fault: str) -> None:
    """参数为原版本、运行时绑定名及形状偏离。绑定偏离未拒绝时抛断言。"""
    script = ScriptDirectory(str(_VERSIONS.parent))
    assert_historical_migration_scripts(script)
    namespace = vars(script.get_revision(revision).module)
    original = namespace[name]
    if fault == "non-text":
        assert type(original) is str
        namespace[name] = original.encode("utf-8")
    elif fault == "mutable-set":
        assert type(original) is frozenset
        namespace[name] = set(original)
    elif fault == "missing":
        del namespace[name]
    elif fault == "member-too-long":
        assert type(original) is tuple
        namespace[name] = (max(original, key=len) + "?", *original[1:])
    else:
        assert type(original) is tuple
        namespace[name] = list(original) if fault == "list" else (original[0].encode("utf-8"), *original[1:])
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        assert_historical_migration_scripts(script)


def test_historical_scripts_reject_changed_db_constant(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为测试替换器。原加载函数保持不变时仍拒绝 db.py 常量漂移。"""
    script = ScriptDirectory(str(_VERSIONS.parent))
    assert_historical_migration_scripts(script)
    monkeypatch.setattr(storage_db, "PLATFORM_AUDIT_ROLE", "wrong_audit_role")
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        assert_historical_migration_scripts(script)


@pytest.mark.parametrize("change", ("helper", "origin"))
def test_historical_scripts_reject_qualified_source_health_drift(
    monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    """参数为测试替换器和偏离类别。保持 Alembic 的 0005 副本，拒绝包名副本偏离。"""
    script = ScriptDirectory(str(_VERSIONS.parent))
    assert_historical_migration_scripts(script)
    qualified = import_module(_QUALIFIED_0005)
    assert script.get_revision("0005_source_connectors_health").module is not qualified
    if change == "helper":
        monkeypatch.setattr(qualified, "_assert_0005_catalog", None)
    else:
        assert qualified.__spec__ is not None
        monkeypatch.setattr(qualified.__spec__, "origin", str(_VERSIONS / _FIRST))
    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
        assert_historical_migration_scripts(script)
