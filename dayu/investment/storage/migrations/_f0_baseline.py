"""在同一迁移事务绑定原八份迁移源码与 0008 关系及列身份。"""

from dataclasses import dataclass
from hashlib import sha256
import importlib
from importlib import import_module, util as import_util
from importlib.machinery import SourceFileLoader
from inspect import CO_OPTIMIZED
import json
import os
from pathlib import Path
import stat
import sys
from types import CodeType, FunctionType, ModuleType

from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage import db as storage_db
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import F0BaselineSchemaACL
from dayu.investment.storage.migrations._f0_baseline_relations import (
    _PREDECESSOR,
    F0BaselineRelation,
    F0BaselineVersion,
    read_f0_baseline_relations,
)
from dayu.investment.storage.migrations._f0_baseline_routines import F0BaselineRoutine
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_VERSIONS = Path(__file__).resolve().with_name("versions")
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_SOURCE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_INIT = "__init__.py"
_VERSIONS_PACKAGE = "dayu.investment.storage.migrations.versions"
_VERSIONS_INIT_SIZE = 176
_VERSIONS_INIT_SHA256 = "746c54a73aee60a2dc34010c799f49f5b6913ecbb12709cd5cf0a16dd134e313"
_SOURCE_HEALTH_REVISION = "0005_source_connectors_health"
_JOB_IDENTITY_REVISION = "0006_job_request_identity"
_STRICT_EVIDENCE_REVISION = "0007_strict_evidence"
_CANDIDATE_INTAKE_REVISION = "0008_candidate_intake"
_DB_LITERAL_BINDINGS = (
    ("PLATFORM_SCHEMA_NAME", "dayu_platform"),
    ("PLATFORM_APP_ROLE", "dayu_platform_app"),
    ("PLATFORM_AUDIT_ROLE", "dayu_platform_audit"),
)
_SCHEMA_ALIAS_REVISIONS = frozenset((
    _SOURCE_HEALTH_REVISION, _JOB_IDENTITY_REVISION, _STRICT_EVIDENCE_REVISION, _CANDIDATE_INTAKE_REVISION,
))
_ADMISSION_ERROR_REVISIONS = frozenset((_STRICT_EVIDENCE_REVISION, _CANDIDATE_INTAKE_REVISION))
# 取自原 Main 2ef42916 的源码赋值。文本直接取 UTF-8 字节，集合排序，元组保持原序。
_0006_TEXT_BINDINGS = (
    ("_JOB_TABLE", "dayu_platform.job_runs"),
    ("_DEFINITION_TABLE", "dayu_platform.job_definitions"),
    ("_FUNCTION_NAME", "guard_job_runs_request_identity_immutable"),
    ("_TRIGGER_NAME", "guard_job_runs_request_identity_immutable_trigger"),
)
_0006_TEXT_DIGESTS = (
    ("_FUNCTION_BODY", 351, "86ca155130f02f237d8b684cd2814a79ae691b940e7b394d824e925264cf09a5"),
)
_0006_COLLECTION_DIGESTS = (
    ("_HEX64", 16, True, 1, "932c09e3a324310c0b87feb16d14f6ed225139bf154f8dcf675e7a535de1ef8b"),
    ("_IDENTITY_COLUMNS", 3, False, 30, "5e866ab2b433e5a46be9800c93512e472870f55e047c260105383cddf063f65a"),
    ("_CHECK_NAMES", 3, False, 51, "7bd04a745fd7dc02c8d9cfe0c0a4d6950c8553fbdf99fa4e80c40f0c14510863"),
    ("_OBJECT_NAMES", 5, False, 51, "e8f47a523eb2952a211bd94f1ad85267621fdae9863e0e161216bd75f2e2f0eb"),
    ("_EXPECTED_0005_TABLES", 27, True, 26, "5434cc2ecc8fe4b079072dbc7a48e2078448db219072dca0e66d5243fb8df661"),
    ("_APP_JOB_RUN_UPDATE_COLUMNS", 10, True, 22, "9c02dc1d72fe299a38bb8fff854f4b34b63364c5e709bf14d2385072d458dba3"),
    ("_SENSITIVE_KEYS", 6, True, 13, "2de8e52c4185fc1c24969f018fb1c06beab6b971521ca593a17b6e8c3e5b85e2"),
)
# 原 0006 源码的四组行集合，包括两个按原字面列展开的生成式。
_0006_ROW_SET_DIGESTS = (
    ("_CHECK_EXPRESSIONS", 3, 2, 123, None, "175578d2ebb4565d583cf0f1f54a9c53c2e456138784b4cce7e87472376e731f"),
    ("_BASELINE_COLUMNS", 32, 7, 24, 4, "845811f8ef2e848c74923fc3643e36fb3c1d80438d2fc1f67aeaf70401af40a3"),
    ("_BASELINE_CONSTRAINTS", 27, 4, 140, None, "3886d3c02f7fe923b9486139db82332556051294d686ae1486e0d46319f44b8e"),
    ("_BASELINE_INDEXES", 8, 3, 147, None, "4614288ef4b2b657c15efdf248d9927ba33a1f62c929f09de7712369bee04fe9"),
)
_0006_TABLE_BINDING_KEYS = ("job_definitions", "job_runs")
_0006_TABLE_BINDING_DIGESTS = (
    ("_BASELINE_GUARD_COLUMNS", False, ((10, 22), (9, 19)),
     "84c79ff16a82bfc7a78900b0a4753407afb47294f0fe0ddb5b3cae18096a747f"),
    ("_APP_UPDATE_COLUMNS_BY_TABLE", True, ((3, 10), (10, 22)),
     "7f524c4510b247022d445fe1c381e3a731f7c187689ee6203ab31bafec7438c0"),
)
# _LOCATOR_FUNCTION 固定的是源码执行 replace 后的值。集合上限取原最长成员的字符数。
_0007_TEXT_DIGESTS = (
    ("_DECIMAL_FUNCTION", 393, "5422f6be3a6f78c987dda31216dd1433abb693d14003a6c9282b27f2027fa36b"),
    ("_PYTHON_STRIP_CHARS_SQL", 149, "4314c9c335c1a646e1876f228f5cb2ce782d14ba071f67f33cde07204e7a0205"),
    ("_LOCATOR_FUNCTION", 5248, "6752746fd4ed6e845dd16a991178ba3a5365c9816a2032e0ee96e31b26105a94"),
    ("_DIGEST_FUNCTION", 312, "a33c48398618d212f548e380a49b61a5fd7468c7d51a996462c7c7f7f8b6b9ef"),
    ("_APPEND_GUARD_FUNCTION", 210, "0083540c34cced690985826301602659cf3537790d605e4ccda7afe0462f68aa"),
)
_0007_COLLECTION_DIGESTS = (
    ("_TABLES", 6, False, 19, "d1da119e73b8fe5832c4a42a20291a142074c16ba8e208c8f92b71dee5e68c36"),
    ("_DROP_TABLES", 6, False, 19, "70ca9f62c8bc7a7cb99566bd8b899a14dd20ecbd0895243bd995ab9587c27a15"),
    ("_BASELINE_TABLES", 27, True, 26, "5434cc2ecc8fe4b079072dbc7a48e2078448db219072dca0e66d5243fb8df661"),
    ("_BASELINE_PUBLIC_TABLES", 3, True, 18, "3fe779cac20f9d3568f4021a50119a220b0cde6fc835d54c4a2909196b06ff9a"),
    ("_FUNCTIONS", 4, False, 27, "08de352c6482693dd17ea8daa3f52e8024978084c9d81c96519b0ac2a9264fcd"),
    ("_TRIGGERS", 4, False, 36, "b850da7585af6e5def827ee1b32d31377395d11e2cbdd4e78e9f665ffada71b7"),
    ("_TABLE_DDL", 6, False, 6082, "a5cd0482319035d0434088073887c37be6cae6016628ca3ca3da025aca5aef9b"),
    ("_INDEX_DDL", 5, False, 180, "8a37dc3daa0765d03561d4f580d9fe1e941700bf30e638acb2ed96fd064e0d0d"),
    ("_NEW_CONSTRAINTS", 95, False, 46, "46ac9fd5c18225582ba60920f95d7af7a6ca7a2d063e7bb292d7c049331a5c64"),
    ("_NEW_INDEXES", 5, False, 39, "c1247339e7990fe68544c1b51446bbc0d7fea2b37a5adfff139fa33f0f7d94b9"),
)
_0008_TEXT_BINDINGS = (
    ("_TABLE", "candidate_intake_receipts"),
    ("_TRIGGER", "candidate_intake_receipts_append_only_trigger"),
    ("_EXPECTED_CATALOG_SHA256", "06a30f5fbef25ae3c438cbb897eeacb5a75c07723daa49e6358528ef939327bc"),
)
_0008_TEXT_DIGESTS = (
    ("_GUARD_BODY", 109, "154bd2f3896ec0c1fcc8962acc9bbf5bcece90beab55d2a226b26b3c4f29a8a5"),
    ("_TABLE_DDL", 3106, "20f7db4cfd02fd0da387fe4552b9108d82272665d2f8b24ba54fffa18dc1afc5"),
)
_0008_COLLECTION_DIGESTS = (
    ("_OWN_NAMES", 17, False, 52, "0eba4d26a60723c0948027169e4f9a76084564de95d9f63b5d5c940f124139d5"),
    ("_BASELINE_TABLES", 33, True, 26, "1a0f774aa6df654e8a2eba22867f3aee82856adba76cd8f4a8d7af31bd1cd142"),
    ("_PUBLIC_TABLES", 3, True, 18, "3fe779cac20f9d3568f4021a50119a220b0cde6fc835d54c4a2909196b06ff9a"),
    ("_CATALOG_QUERIES", 6, False, 465, "2c9ab2e861e0e443cc549077d9d61660569fd7fd4ac27a23dd55f220bd8723f8"),
)


@dataclass(frozen=True, slots=True)
class HistoricalRevisionSource:
    """冻结主仓迁移的字面路径与完整源码身份。"""

    revision: str
    down_revision: str | None
    size: int
    sha256: str


# 原 Main 2ef42916d3560ac69a4f4c28d3480e3dec407021 的 Git blob 字节。
# 摘要覆盖全部源码，包括 revision、down_revision、branch_labels 和 depends_on。
_SOURCES = (
    HistoricalRevisionSource(
        "0001_platform_foundation", None, 30839,
        "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518",
    ),
    HistoricalRevisionSource(
        "0002_workspace_import", "0001_platform_foundation", 12063,
        "ab727e038f0f9efccaccd0c55c3aa3fbe289e72dc21356e521cedf1b08a1cc87",
    ),
    HistoricalRevisionSource(
        "0003_durable_jobs", "0002_workspace_import", 36049,
        "08c46c705f3cfe019ee69c50685f1935301a1dd6a09c9f853b01ae667b4b32b0",
    ),
    HistoricalRevisionSource(
        "0004_durable_schedules", "0003_durable_jobs", 26810,
        "6e45bfcc1890dccf5b4b675fb54d531fb81e653387932ecb041b7bc81212536e",
    ),
    HistoricalRevisionSource(
        "0005_source_connectors_health", "0004_durable_schedules", 104809,
        "90b66245012ea33eb97fa7f222b8744b48b4d9cf12a2ff5a51c9d2ff04e23b09",
    ),
    HistoricalRevisionSource(
        "0006_job_request_identity", "0005_source_connectors_health", 65099,
        "33dd4f9ba71c4aed2e167a6887979324dad1b5651f60a56b2c3bb3f75c4bd01d",
    ),
    HistoricalRevisionSource(
        "0007_strict_evidence", "0006_job_request_identity", 44136,
        "1a4197b34b7d732b48bf6f30bb78ddfc2f52468f6e8e7cbedd1763b5c0a14ce6",
    ),
    HistoricalRevisionSource(
        "0008_candidate_intake", "0007_strict_evidence", 15163,
        "4f7630abd3aba54a38de6d7558e139ab0c8571f536bff4c166ecddb63f38ec55",
    ),
)
_SOURCE_NAMES = frozenset(f"{source.revision}.py" for source in _SOURCES)
_REVISION_SUFFIXES = {".py", ".pyc", ".pyo"}


@dataclass(frozen=True, slots=True)
class F0BaselineRelations:
    """原迁移源身份，以及同一快照中的 0008 平台关系和版本表。"""

    sources: tuple[HistoricalRevisionSource, ...]
    relations: tuple[F0BaselineRelation, ...]
    routines: tuple[F0BaselineRoutine, ...]
    schema_acl: F0BaselineSchemaACL
    version: F0BaselineVersion


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    """取得文件 info 的设备、inode、大小、时间戳及模式。返回身份元组，无异常。"""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode


def _read_frozen_source(directory: int, name: str, size: int, digest: str) -> bytes:
    """从已打开的目录读取源码，并核对文件名、身份、长度和完整摘要。

    Returns:
        已核对的完整源码字节。

    Raises:
        OSError: 文件打开或读取失败。
        PlatformMigrationAdmissionError: 源文件类型、长度、身份或摘要不符。
    """
    descriptor = os.open(name, _SOURCE_FLAGS, dir_fd=directory)
    with os.fdopen(descriptor, "rb") as stream:
        initial = os.fstat(stream.fileno())
        if not stat.S_ISREG(initial.st_mode) or initial.st_size != size:
            raise PlatformMigrationAdmissionError(_DRIFT)
        content = stream.read(size + 1)
        if (
            len(content) != size or sha256(content).hexdigest() != digest
            or _file_identity(initial) != _file_identity(os.fstat(stream.fileno()))
            or _file_identity(initial) != _file_identity(os.stat(name, dir_fd=directory, follow_symlinks=False))
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        return content


def _check_historical_sources(versions: Path) -> tuple[bytes, ...]:
    """核对 versions 平铺目录的八份冻结迁移源文件及包初始化源码。

    Returns:
        按历史图正序排列的已校验源码字节。

    Raises:
        PlatformMigrationAdmissionError: 版本文件集合或字节不符。
    """
    try:
        directory = os.open(versions, _DIRECTORY_FLAGS)
        try:
            initial = os.fstat(directory)
            names = frozenset(
                name for name in os.listdir(directory) if Path(name).suffix in _REVISION_SUFFIXES and name != _INIT
            )
            if names != _SOURCE_NAMES:
                raise PlatformMigrationAdmissionError(_DRIFT)
            _read_frozen_source(directory, _INIT, _VERSIONS_INIT_SIZE, _VERSIONS_INIT_SHA256)
            contents = tuple(
                _read_frozen_source(directory, f"{source.revision}.py", source.size, source.sha256)
                for source in _SOURCES
            )
            if (
                _file_identity(initial) != _file_identity(os.fstat(directory))
                or _file_identity(initial) != _file_identity(versions.stat(follow_symlinks=False))
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            return contents
        finally:
            os.close(directory)
    except OSError:
        raise PlatformMigrationAdmissionError(_DRIFT) from None


def _same_function_code(actual: CodeType, expected: CodeType) -> bool:
    """比较实际函数代码和同解释器编译结果，含内嵌函数、路径和异常处理表。"""
    if (
        actual != expected or actual.co_filename != expected.co_filename
        or actual.co_linetable != expected.co_linetable or actual.co_exceptiontable != expected.co_exceptiontable
        or actual.co_qualname != expected.co_qualname or actual.co_stacksize != expected.co_stacksize
        or actual.co_nlocals != expected.co_nlocals
    ):
        return False
    return all(
        isinstance(loaded, CodeType) and _same_function_code(loaded, frozen)
        for loaded, frozen in zip(actual.co_consts, expected.co_consts, strict=True)
        if isinstance(frozen, CodeType)
    )


def _assert_loaded_functions(module: ModuleType, source: bytes, path: Path) -> None:
    """校验实际 Alembic 模块的顶层本地函数及嵌套代码，失配时拒绝。

    Args:
        module: 当前迁移图实际使用的模块。
        source: 已按冻结摘要验证的完整源码。
        path: 同一冻结路径，用于编译时记录代码文件名。

    Returns:
        无。该比较只绑定函数代码，模块初始化值及外部依赖须独立核对。

    Raises:
        PlatformMigrationAdmissionError: 本地函数集合、模块归属或代码不符。
    """
    _assert_loaded_function_namespace(vars(module), source, path)


def _assert_loaded_function_namespace(
    namespace: dict[str, JsonValue | FunctionType], source: bytes, path: Path,
    *, context_managers: tuple[str, ...] = (),
) -> None:
    """校验源码与已加载函数命名空间；Alembic env 无需注册到 sys.modules。"""
    compiled = compile(source, str(path), "exec", dont_inherit=True, optimize=sys.flags.optimize)
    expected = {
        code.co_name: code for code in compiled.co_consts
        if isinstance(code, CodeType) and code.co_flags & CO_OPTIMIZED and code.co_name.isidentifier()
    }
    actual = {
        name: function for name, function in namespace.items()
        if isinstance(function, FunctionType) and function.__globals__ is namespace
    }
    for name in context_managers:
        wrapper = namespace.get(name)
        if not isinstance(wrapper, FunctionType) or wrapper.__module__ != namespace.get("__name__"):
            raise PlatformMigrationAdmissionError(_DRIFT)
        wrapped = vars(wrapper).get("__wrapped__")
        if not isinstance(wrapped, FunctionType) or wrapped.__globals__ is not namespace:
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual[name] = wrapped
    if actual.keys() != expected.keys() or any(
        not _same_function_code(actual[name].__code__, code) for name, code in expected.items()
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)


def _assert_db_bindings(module: ModuleType, revision: str | None) -> None:
    """核对实际模块中的冻结 schema/角色值及适用的本地异常类绑定。"""
    namespace = vars(module)
    for name, expected in _DB_LITERAL_BINDINGS:
        value = namespace.get(name)
        if type(value) is not str or value != expected:
            raise PlatformMigrationAdmissionError(_DRIFT)
    if revision in _SCHEMA_ALIAS_REVISIONS:
        schema = namespace.get("_SCHEMA")
        if type(schema) is not str or schema != "dayu_platform":
            raise PlatformMigrationAdmissionError(_DRIFT)
    if (revision is None or revision in _ADMISSION_ERROR_REVISIONS) and (
        namespace.get("PlatformMigrationAdmissionError") is not PlatformMigrationAdmissionError
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)


def _assert_revision_value_bindings(
    module: ModuleType, text_digests: tuple[tuple[str, int, str], ...],
    collection_digests: tuple[tuple[str, int, bool, int, str], ...],
    text_bindings: tuple[tuple[str, str], ...] = (),
) -> None:
    """按冻结字面值及摘要校验 Alembic 实际加载的模块全局值。

    Args:
        module: Alembic 当前持有的迁移模块。
        text_digests: 独立冻结的文本名称、字符数和 UTF-8 摘要。
        collection_digests: 集合名称、成员数、无序标记、最大成员字符数和摘要。
        text_bindings: 独立冻结的短文本名称和值。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 任何全局值、类型或边界与冻结值不符。
    """
    namespace = vars(module)
    try:
        for name, expected in text_bindings:
            value = namespace.get(name)
            if type(value) is not str or value != expected:
                raise PlatformMigrationAdmissionError(_DRIFT)
        for name, length, expected in text_digests:
            value = namespace.get(name)
            if type(value) is not str or len(value) != length or sha256(value.encode("utf-8")).hexdigest() != expected:
                raise PlatformMigrationAdmissionError(_DRIFT)
        for name, count, unordered, max_chars, expected in collection_digests:
            items = namespace.get(name)
            if not (type(items) is tuple or type(items) is frozenset):
                raise PlatformMigrationAdmissionError(_DRIFT)
            if (
                (type(items) is frozenset) != unordered or len(items) != count
                or any(type(item) is not str or len(item) > max_chars for item in items)
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            ordered = sorted(items) if type(items) is frozenset else items
            wire = json.dumps(ordered, separators=(",", ":")).encode("utf-8")
            if sha256(wire).hexdigest() != expected:
                raise PlatformMigrationAdmissionError(_DRIFT)
    except UnicodeError:
        raise PlatformMigrationAdmissionError(_DRIFT) from None


def _assert_0006_nested_bindings(module: ModuleType) -> None:
    """参数为实际加载的 0006 模块。核对六组嵌套值；类型、顺序或内容偏离抛准入错误。"""
    namespace = vars(module)
    try:
        for name, count, arity, max_chars, nullable_at, expected in _0006_ROW_SET_DIGESTS:
            rows = namespace.get(name)
            if type(rows) is not frozenset or len(rows) != count:
                raise PlatformMigrationAdmissionError(_DRIFT)
            encoded: list[str] = []
            for row in rows:
                if type(row) is not tuple or len(row) != arity or any(
                    not (type(item) is str and len(item) <= max_chars)
                    and not (item is None and index == nullable_at)
                    for index, item in enumerate(row)
                ):
                    raise PlatformMigrationAdmissionError(_DRIFT)
                encoded.append(json.dumps(row, separators=(",", ":")))
            # 原集合没有顺序。逐行编码后排序也能保留 SQL NULL 与文本的区别。
            wire = ("[" + ",".join(sorted(encoded)) + "]").encode("utf-8")
            if sha256(wire).hexdigest() != expected:
                raise PlatformMigrationAdmissionError(_DRIFT)
        for name, unordered, bounds, expected in _0006_TABLE_BINDING_DIGESTS:
            table_map = namespace.get(name)
            if (
                type(table_map) is not dict or len(table_map) != len(_0006_TABLE_BINDING_KEYS)
                or any(type(table) is not str for table in table_map)
                or tuple(table_map) != _0006_TABLE_BINDING_KEYS
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            projection: list[tuple[str, tuple[str, ...]]] = []
            for (table, columns), (count, max_chars) in zip(table_map.items(), bounds, strict=True):
                if not (type(columns) is tuple or type(columns) is frozenset):
                    raise PlatformMigrationAdmissionError(_DRIFT)
                if (
                    (type(columns) is frozenset) != unordered or len(columns) != count
                    or any(type(column) is not str or len(column) > max_chars for column in columns)
                ):
                    raise PlatformMigrationAdmissionError(_DRIFT)
                # 原迁移按同一映射顺序生成检查，列元组也必须保序。
                projection.append((table, tuple(sorted(columns) if unordered else columns)))
            if sha256(json.dumps(projection, separators=(",", ":")).encode("utf-8")).hexdigest() != expected:
                raise PlatformMigrationAdmissionError(_DRIFT)
    except UnicodeError:
        raise PlatformMigrationAdmissionError(_DRIFT) from None


def _import_historical_dependency(name: str, path: Path) -> ModuleType:
    """按通常的包名导入依赖，核对导入解析与实际模块的文件来源。"""
    try:
        spec = import_util.find_spec(name)
        if (
            spec is None or spec.name != name or spec.origin != str(path)
            or type(spec.loader) is not SourceFileLoader
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        module = import_module(name)
    except (ImportError, OSError, ValueError):
        raise PlatformMigrationAdmissionError(_DRIFT) from None
    loaded_spec = module.__spec__
    if (
        sys.modules.get(name) is not module or loaded_spec is None or loaded_spec.name != name
        or loaded_spec.origin != str(path) or type(loaded_spec.loader) is not SourceFileLoader
        or module.__name__ != name or vars(module).get("__file__") != str(path)
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return module


def _assert_source_health_dependency(source: bytes) -> None:
    """核对 0006 使用的包内 0005 副本及其顶层本地函数。"""
    _import_historical_dependency(_VERSIONS_PACKAGE, _VERSIONS / _INIT)
    path = _VERSIONS / f"{_SOURCE_HEALTH_REVISION}.py"
    module = _import_historical_dependency(f"{_VERSIONS_PACKAGE}.{_SOURCE_HEALTH_REVISION}", path)
    _assert_db_bindings(module, _SOURCE_HEALTH_REVISION)
    _assert_loaded_functions(module, source, path)


def assert_historical_migration_scripts(
    script: ScriptDirectory | None, *, extension_path: Path | None = None,
) -> None:
    """在允许 Alembic 处理请求前核对实际 script 目录、历史图头及本地函数代码。

    Args:
        script: 当前 Alembic 环境实际持有的脚本目录。
        extension_path: 已由调用方单独核验的唯一扩展脚本绝对路径。

    Returns:
        无。校验源码、图头、顶层函数代码、有限本地依赖及 0006–0008 的固定全局值。

    Raises:
        PlatformMigrationAdmissionError: 脚本配置、源码或迁移图偏离。
    """
    try:
        if script is None or script.sourceless or script.recursive_version_locations:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if extension_path is None:
            if Path(script.versions).absolute() != _VERSIONS:
                raise PlatformMigrationAdmissionError(_DRIFT)
        elif tuple(Path(path).absolute() for path in script.version_locations) != (_VERSIONS, extension_path.parent):
            raise PlatformMigrationAdmissionError(_DRIFT)
        sources = _check_historical_sources(_VERSIONS)
        nodes = tuple(script.walk_revisions())
        if extension_path is not None:
            if not nodes or Path(nodes[0].path).absolute() != extension_path:
                raise PlatformMigrationAdmissionError(_DRIFT)
            nodes = nodes[1:]
        actual = tuple(
            (node.revision, node.down_revision, node.branch_labels, node.dependencies, Path(node.path).absolute())
            for node in nodes
        )
    except (CommandError, OSError, ValueError):
        raise PlatformMigrationAdmissionError(_DRIFT) from None
    expected = tuple(
        (source.revision, source.down_revision, set(), None, _VERSIONS / f"{source.revision}.py")
        for source in reversed(_SOURCES)
    )
    if actual != expected:
        raise PlatformMigrationAdmissionError(_DRIFT)
    _assert_db_bindings(storage_db, None)
    for node, source in zip(nodes, reversed(sources), strict=True):
        _assert_db_bindings(node.module, node.revision)
        _assert_loaded_functions(node.module, source, Path(node.path))
        if node.revision == _JOB_IDENTITY_REVISION:
            if vars(node.module).get("importlib") is not importlib or importlib.import_module is not import_module:
                raise PlatformMigrationAdmissionError(_DRIFT)
            _assert_revision_value_bindings(
                node.module, _0006_TEXT_DIGESTS, _0006_COLLECTION_DIGESTS, _0006_TEXT_BINDINGS,
            )
            _assert_0006_nested_bindings(node.module)
        elif node.revision == _SOURCE_HEALTH_REVISION:
            _assert_source_health_dependency(source)
        elif node.revision == _STRICT_EVIDENCE_REVISION:
            _assert_revision_value_bindings(node.module, _0007_TEXT_DIGESTS, _0007_COLLECTION_DIGESTS)
        elif node.revision == _CANDIDATE_INTAKE_REVISION:
            _assert_revision_value_bindings(
                node.module, _0008_TEXT_DIGESTS, _0008_COLLECTION_DIGESTS, _0008_TEXT_BINDINGS,
            )
    _check_historical_sources(_VERSIONS)


def read_f0_baseline(
    connection: Connection, witness: MigrationLockWitness, *, retired_arc: bool = False,
    expected_head: str = _PREDECESSOR,
) -> F0BaselineRelations:
    """在已持全局迁移锁的根事务中核对原源码及 0008 平台关系。

    Args:
        connection: 当前 bootstrap 连接。
        witness: 绑定同一物理连接和顶层事务的锁见证。
        retired_arc: 只读取 ARC 活列，调用方须另外核对物理墓碑。

    Returns:
        原八份源码、平台表及 Alembic 版本表的实际目录身份。

    Raises:
        PlatformMigrationAdmissionError: 连接、源码、head 或平台关系目录不符。
        DBAPIError: PostgreSQL 读取失败。
    """
    assert_migration_lock(connection, witness)
    _check_historical_sources(_VERSIONS)
    catalog = read_f0_baseline_relations(connection, witness, retired_arc=retired_arc, expected_head=expected_head)
    _check_historical_sources(_VERSIONS)
    return F0BaselineRelations(_SOURCES, catalog.relations, catalog.routines, catalog.schema_acl, catalog.version)
