"""正式 O16 D.2 混合运行层的固定安装资产预检。"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from json import JSONDecodeError, loads
from pathlib import Path, PurePosixPath
from re import fullmatch
from typing import TypeGuard, cast

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import install_shadow_o16_prerequisites as prerequisites
from utils import shadow_o16_catalog as catalogue
from utils.install_shadow_research_staging import (
    _NATIVE,
    _NATIVE_PIN,
    _NO_PARAMETERS,
    _ROOT,
    ShadowResearchInstallError,
    _read_sql,
)

_SOURCE_MANIFEST_SHA256 = "9e21abd42e5b152ebe113ff527652f515f8482d8b3a979db81df54b2ea6a8f46"
_EXECUTABLE_MANIFEST_SHA256 = "d9383af7a00c2ddf64be8527e0d4a0150bd852394ced5f1f21d3d1c99ad357ab"
_INSTALL_MANIFEST_SHA256 = "2c8954a67951128784f9a234b977e1ed40b12cb56b53c13c9f87c34a2da21b39"
_INSTALL_MANIFEST = _ROOT / "dayu/investment/storage/sql/shadow_o16/d2/install-assets-v1.json"
_ARCHIVE_VERIFY_STEP = "archive-original-protection"
_TRANSITION_ORDINALS = (
    (45, "g02-restore-r5-quote"),
    (46, "buy-combined-deployment-pin"),
    (86, "g02-native-opening-bridge"),
    (87, "buy-mixed-execution"),
    (89, "staged-o15-buy-t1-fill-proposal"),
)


class _AssetRoot(StrEnum):
    """安装资产的可信来源。"""

    REPO = "repo"
    ARCHIVE = "archive"
    PACKAGE = "package"


class _StepMode(StrEnum):
    """原安装步骤声明的操作模式。"""

    APPLY = "apply"
    VERIFY = "verify"


@dataclass(frozen=True, slots=True)
class _Verification:
    """原步骤声明的例程、关系和 ALWAYS 触发器，保留读回顺序。"""

    routine_sha256: tuple[tuple[str, str], ...]
    relations: tuple[str, ...]
    always_triggers: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True, slots=True)
class _Step:
    """一项已核对来源字节和固定校验条件的安装步骤。"""

    id: str
    mode: _StepMode
    root: _AssetRoot
    path: PurePosixPath
    sha256: str
    sql: str | None
    verify: _Verification


def _is_sha256(value: JsonValue) -> TypeGuard[str]:
    """校验 JSON 值是否为小写 SHA-256。参数是待验值，返回匹配结果，无额外异常。"""
    return isinstance(value, str) and fullmatch(r"[0-9a-f]{64}", value) is not None


def _verification(value: JsonValue, mode: _StepMode) -> _Verification:
    """解析指定模式的有序校验字段。

    Args:
        value: 清单中的校验映射。
        mode: 对应步骤的执行模式。

    Returns:
        例程、关系和 ALWAYS 触发器的有序约定。

    Raises:
        ShadowResearchInstallError: 校验字段形状不符合清单时抛出。
    """
    if not isinstance(value, dict) or value.keys() - {"routine_sha256", "relations", "always_triggers"}:
        raise ShadowResearchInstallError("O16 D.2 安装校验字段不符")
    routines = value.get("routine_sha256", {})
    relations = value.get("relations", [])
    triggers = value.get("always_triggers", {})
    if not isinstance(routines, dict) or not all(
        isinstance(signature, str) and signature and _is_sha256(digest) for signature, digest in routines.items()
    ):
        raise ShadowResearchInstallError("O16 D.2 安装例程校验不符")
    if not isinstance(relations, list) or not all(isinstance(name, str) and name for name in relations):
        raise ShadowResearchInstallError("O16 D.2 安装关系校验不符")
    if not isinstance(triggers, dict) or not all(
        isinstance(relation, str) and relation and isinstance(names, list)
        and names and all(isinstance(name, str) and name for name in names)
        for relation, names in triggers.items()
    ):
        raise ShadowResearchInstallError("O16 D.2 安装触发器校验不符")
    if mode is _StepMode.VERIFY and not (routines or relations or triggers):
        raise ShadowResearchInstallError("O16 D.2 只验步骤缺少校验条件")
    routine_hashes = cast(dict[str, str], routines)
    trigger_names = cast(dict[str, list[str]], triggers)
    return _Verification(
        tuple(routine_hashes.items()), tuple(cast(list[str], relations)),
        tuple((relation, tuple(names)) for relation, names in trigger_names.items()),
    )


def _read_step(value: JsonValue, roots: dict[_AssetRoot, Path]) -> _Step:
    """在固定来源目录读取一项安装资产。

    Args:
        value: 清单中的一项快照。
        roots: 安装各来源的绝对路径。

    Returns:
        已核对字节的步骤。

    Raises:
        ShadowResearchInstallError: 路径、字节或步骤约定不符时抛出。
    """
    if not isinstance(value, dict) or not {"id", "mode", "root", "path", "sha256"} <= value.keys() <= {
        "id", "mode", "root", "path", "sha256", "verify",
    }:
        raise ShadowResearchInstallError("O16 D.2 安装步骤字段不符")
    step_id, relative, digest = (value[name] for name in ("id", "path", "sha256"))
    if not isinstance(step_id, str) or fullmatch(r"[a-z0-9][a-z0-9._-]{0,119}", step_id) is None:
        raise ShadowResearchInstallError("O16 D.2 安装步骤标识不符")
    if not isinstance(relative, str) or not _is_sha256(digest):
        raise ShadowResearchInstallError("O16 D.2 安装路径或摘要不符")
    try:
        mode = _StepMode(value["mode"])
        root = _AssetRoot(value["root"])
    except (TypeError, ValueError):
        raise ShadowResearchInstallError("O16 D.2 安装模式或来源不符") from None
    path = PurePosixPath(relative)
    if (path.is_absolute() or ".." in path.parts or path.as_posix() != relative
            or "\\" in relative or path.suffix != ".sql"):
        raise ShadowResearchInstallError("O16 D.2 安装资产相对路径不符")
    if root is _AssetRoot.PACKAGE and (len(path.parts) != 2 or path.parts[0] != "assets"):
        raise ShadowResearchInstallError("O16 D.2 安装资产包路径不符")
    if root is _AssetRoot.ARCHIVE and (step_id, mode, relative, digest) != (
        _ARCHIVE_VERIFY_STEP, _StepMode.VERIFY, _NATIVE, _NATIVE_PIN,
    ):
        raise ShadowResearchInstallError("O16 D.2 安装归档与原 P1 资产不符")
    verify = _verification(value.get("verify", {}), mode)
    try:
        source = (roots[root] / path).resolve(strict=True)
    except (OSError, RuntimeError):
        raise ShadowResearchInstallError(f"O16 D.2 安装资产不在固定来源中 {step_id}") from None
    if not source.is_relative_to(roots[root]):
        raise ShadowResearchInstallError(f"O16 D.2 安装资产越出固定来源 {step_id}")
    try:
        sql = _read_sql(source, digest)
    except UnicodeDecodeError:
        raise ShadowResearchInstallError(f"O16 D.2 安装资产编码不符 {step_id}") from None
    return _Step(step_id, mode, root, path, digest, sql if mode is _StepMode.APPLY else None, verify)


def _load_steps(archive_root: Path) -> tuple[_Step, ...]:
    """读取并预验原 89 项资产。

    Args:
        archive_root: 原 P1 按显式入参选择的归档父目录。

    Returns:
        固定顺序的装配步骤。

    Raises:
        ShadowResearchInstallError: 清单、来源或资产摘要不符时抛出。
    """
    try:
        manifest = cast(JsonValue, loads(_read_sql(_INSTALL_MANIFEST, _INSTALL_MANIFEST_SHA256)))
    except (JSONDecodeError, UnicodeDecodeError):
        raise ShadowResearchInstallError("O16 D.2 安装清单编码不符") from None
    if (not isinstance(manifest, dict)
            or manifest.keys() != {"format", "source_manifest_sha256", "executable_manifest_sha256", "steps"}
            or (manifest["format"], manifest["source_manifest_sha256"], manifest["executable_manifest_sha256"]) != (
                "dayu-o16-d2-install-assets-v1", _SOURCE_MANIFEST_SHA256, _EXECUTABLE_MANIFEST_SHA256,
            )
            or not isinstance(manifest["steps"], list) or len(manifest["steps"]) != 89):
        raise ShadowResearchInstallError("O16 D.2 安装清单格式或原清单身份不符")
    try:
        roots = {
            _AssetRoot.REPO: _ROOT.resolve(strict=True),
            _AssetRoot.ARCHIVE: archive_root.resolve(strict=True),
            _AssetRoot.PACKAGE: _INSTALL_MANIFEST.parent.resolve(strict=True),
        }
    except (OSError, RuntimeError):
        raise ShadowResearchInstallError("O16 D.2 安装资产根不可读") from None
    steps = tuple(_read_step(entry, roots) for entry in manifest["steps"])
    if (len({step.id for step in steps}) != len(steps)
            or Counter((step.root, step.mode) for step in steps) != {
                (_AssetRoot.REPO, _StepMode.APPLY): 74,
                (_AssetRoot.REPO, _StepMode.VERIFY): 2,
                (_AssetRoot.PACKAGE, _StepMode.APPLY): 12,
                (_AssetRoot.ARCHIVE, _StepMode.VERIFY): 1,
            }
            or any(step.mode is not _StepMode.VERIFY for step in steps[:3])
            or steps[0].id != _ARCHIVE_VERIFY_STEP
            or any(steps[ordinal - 1].id != step_id for ordinal, step_id in _TRANSITION_ORDINALS)):
        raise ShadowResearchInstallError("O16 D.2 安装步骤范围或原阶段顺序不符")
    return steps


_PUBLIC_SIGNATURE = "dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)"
_PUBLIC_BEFORE_SHA256 = "7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921"
_QUOTE_STAGES = {
    "g02-restore-r5-quote": False,
    "buy-combined-deployment-pin": False,
    "g02-native-opening-bridge": True,
    "buy-mixed-execution": True,
}
_QUOTE_FORWARD = "g02-native-opening-bridge"
_PROTECTED_SUCCESSORS = {
    prerequisites._APPEND: "30760b631eeca336321a3eaf1184d3bccdb1e7cf768216eb9fab3077625e57fc",
    prerequisites._PLANNER: "fa442833ee745927899e776c9159e105689c122bd01a14e5b0afb43eb0469c4c",
}
_PROTECTED_SIGNATURES = {
    name: f"dayu_platform.{name}({prerequisites._PROTECTED_ARGUMENTS[name]})"
    for name in prerequisites._PROTECTED_BODIES
}
_PREVIOUSLY_ABSENT_GUARDS = (
    ("dayu_platform.shadow_cash_accounts", "q016"),
    ("dayu_platform.shadow_position_lots", "q017"),
    ("dayu_platform.shadow_reservations", "q018"),
    ("dayu_platform.unit_arm_continuation_checkpoints", "q048"),
)
_ORIGINAL_CAS_ORDER = (
    "lr:=dayu_platform._append_shadow_projection_receipt_v1_internal(",
    "UPDATE dayu_platform.shadow_portfolios",
)
_VERIFIER_PROFILES = {
    "buy_combined": "7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517",
    "sell_t0": "c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2",
    "mixed_buy": "38b2ca0f6c650cc95cd425258f4e4b026cd8ec467966a660c43ba371d133728d",
}
_ROUTINE = text("""
    SELECT p.oid,p.prosrc,(pg_catalog.to_jsonb(p)-'prosrc')::text
    FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
""")
_RELATION = text("SELECT pg_catalog.to_regclass(:name) IS NOT NULL")
_TRIGGERS = text("""
    SELECT t.tgname::text,t.tgenabled::text
    FROM pg_catalog.pg_trigger t
    WHERE t.tgrelid=pg_catalog.to_regclass(:relation) AND NOT t.tgisinternal
""")
_LEGACY_QUOTE = text("""
    SELECT source FROM dayu_shadow_execution.sell_t0_legacy_source_v1 WHERE signature=:signature
""")


@dataclass(frozen=True, slots=True)
class _Routine:
    """用于同库过渡核对的原始例程身份和正文。"""

    oid: int
    body: str
    metadata: str

    @property
    def body_sha256(self) -> str:
        """返回 UTF-8 正文摘要。无额外参数或异常。"""
        return sha256(self.body.encode("utf-8")).hexdigest()


def _routine(connection: Connection, signature: str) -> _Routine:
    """读取签名对应的原生例程行。

    Args:
        connection: 正持有迁移锁的连接。
        signature: 受审阶段的限定签名。

    Returns:
        当前 PostgreSQL 例程正文与身份。

    Raises:
        ShadowResearchInstallError: 原例程不存在或目录形状失配时抛出。
    """
    row = connection.execute(_ROUTINE, {"signature": signature}).one_or_none()
    if row is None:
        raise ShadowResearchInstallError(f"O16 D.2 缺少原例程 {signature}")
    oid, body, metadata = row._tuple()
    if not isinstance(oid, int) or not isinstance(body, str) or not isinstance(metadata, str):
        raise ShadowResearchInstallError(f"O16 D.2 原例程目录形状不符 {signature}")
    return _Routine(oid, body, metadata)


def _verify_step(connection: Connection, step: _Step) -> None:
    """按固定顺序读取装配步骤的原生核验项。

    Args:
        connection: 原装配事务的连接。
        step: 已经校验 SHA 的步骤。

    Returns:
        无。

    Raises:
        ShadowResearchInstallError: 声明的例程、关系或触发器与实际目录不符。
    """
    for signature, expected in step.verify.routine_sha256:
        if _routine(connection, signature).body_sha256 != expected:
            raise ShadowResearchInstallError(f"O16 D.2 例程正文失配 {step.id} {signature}")
    for name in step.verify.relations:
        if connection.execute(_RELATION, {"name": name}).scalar_one() is not True:
            raise ShadowResearchInstallError(f"O16 D.2 缺少关系 {step.id} {name}")
    for relation, names in step.verify.always_triggers:
        actual = dict(connection.execute(_TRIGGERS, {"relation": relation}).tuples().all())
        if any(actual.get(name) != "A" for name in names):
            raise ShadowResearchInstallError(f"O16 D.2 触发器未保持 ALWAYS {step.id} {relation}")


def _verify_original_profiles(connection: Connection) -> dict[str, str]:
    """运行属于同一物理根的三个原部署验证器。

    Args:
        connection: 正持有迁移锁的连接。

    Returns:
        原 combined BUY、SELL T0 与 mixed BUY 各自的真实摘要。

    Raises:
        ShadowResearchInstallError: 任何摘要与已接受的部署身份不符。
    """
    actual: dict[str, str] = {}
    for name, expected in _VERIFIER_PROFILES.items():
        digest = connection.exec_driver_sql(
            f"SELECT dayu_shadow_execution._verify_{name}_deployment_v1()"
        ).scalar_one()
        if not isinstance(digest, str) or digest != expected:
            raise ShadowResearchInstallError(f"O16 D.2 原验证器摘要失配 {name}")
        actual[name] = digest
    return actual


def _apply_original_steps(
    connection: Connection, archive_root: Path, witness: MigrationLockWitness,
) -> dict[str, str]:
    """在安装器已验证的原 D.1 物理事务上执行原 89 项资产。

    Args:
        connection: 由正式安装器完成 D.1 准入的实际连接。
        archive_root: 原 P1 归档父目录。
        witness: 当前事务已取得的原迁移锁。

    Returns:
        装配后实际读回的三个原验证器摘要。

    Raises:
        ShadowResearchInstallError: 源资产、保护边界、原目录或验证器出现漂移。
        SQLAlchemyError: PostgreSQL 拒绝任一步时传播数据库异常。
    """
    steps = _load_steps(archive_root)
    assert_migration_lock(connection, witness)
    execute = _routine(connection, _PUBLIC_SIGNATURE)
    if execute.body_sha256 != _PUBLIC_BEFORE_SHA256:
        raise ShadowResearchInstallError("O16 D.2 原公开执行例程前驱失配")
    for relation, guard in _PREVIOUSLY_ABSENT_GUARDS:
        signature = f"dayu_platform.guard_{guard}_storage_v1()"
        exists = connection.execute(_ROUTINE, {"signature": signature}).one_or_none() is not None
        triggers = dict(connection.execute(_TRIGGERS, {"relation": relation}).tuples().all())
        if exists or f"tr_{guard}_storage_v1" in triggers:
            raise ShadowResearchInstallError(f"O16 D.2 原目录已含待安装守卫 {guard}")
    quote = catalogue._quote_snapshot(connection, installed=True)
    originals = {name: _routine(connection, signature) for name, signature in _PROTECTED_SIGNATURES.items()}
    if any(routine.body_sha256 != prerequisites._PROTECTED_BODIES[name] for name, routine in originals.items()):
        raise ShadowResearchInstallError("O16 D.2 保护例程前驱失配")

    for step in steps:
        if step.mode is _StepMode.APPLY:
            assert step.sql is not None
            connection.exec_driver_sql(step.sql, execution_options=_NO_PARAMETERS)
        assert_migration_lock(connection, witness)
        _verify_step(connection, step)
        current_execute = _routine(connection, _PUBLIC_SIGNATURE)
        if (current_execute.oid, current_execute.metadata) != (execute.oid, execute.metadata):
            raise ShadowResearchInstallError(f"O16 D.2 公开执行例程身份漂移 {step.id}")
        if step.id in _QUOTE_STAGES:
            current = catalogue._quote_snapshot(connection, installed=_QUOTE_STAGES[step.id])
            if (current[0], current[3]) != (quote[0], quote[3]):
                raise ShadowResearchInstallError(f"O16 D.2 原编码例程身份漂移 {step.id}")
        if step.id == _QUOTE_FORWARD:
            retained = connection.execute(_LEGACY_QUOTE, {"signature": catalogue._QUOTE_SIGNATURE}).scalar_one()
            if not isinstance(retained, str) or sha256(retained.encode("utf-8")).hexdigest() != catalogue._QUOTE_BEFORE_SHA:
                raise ShadowResearchInstallError("O16 D.2 未保留原代编码正文")

    for name, signature in _PROTECTED_SIGNATURES.items():
        before, after = originals[name], _routine(connection, signature)
        expected = _PROTECTED_SUCCESSORS.get(name, prerequisites._PROTECTED_BODIES[name])
        if (after.oid, after.metadata) != (before.oid, before.metadata) or after.body_sha256 != expected:
            raise ShadowResearchInstallError(f"O16 D.2 保护例程后继失配 {signature}")
        if name == prerequisites._O15:
            append, compare_and_swap = (after.body.find(anchor) for anchor in _ORIGINAL_CAS_ORDER)
            if not 0 <= append < compare_and_swap:
                raise ShadowResearchInstallError("O16 D.2 原 O15 的 O44 与 Q15 CAS 顺序失配")
    return _verify_original_profiles(connection)
