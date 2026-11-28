"""在固定 PostgreSQL 目标上安装并复验 O16 D.2 混合运行层。"""

from argparse import ArgumentParser
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from json import JSONDecodeError, loads
from os import environ
from pathlib import Path, PurePosixPath
from re import fullmatch
from sys import stderr
from typing import TypeGuard, cast
from uuid import UUID

from sqlalchemy import Connection, Engine, TextClause, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness,
    _probe,
    _require_driver,
    acquire_migration_lock,
    assert_migration_lock,
)
from utils import install_shadow_o16_cohort as r21
from utils import install_shadow_o16_prerequisites as prerequisites
from utils import install_shadow_o16_q0_owner as q0
from utils import install_shadow_o16_runtime as original_runtime
from utils import shadow_o16_catalog as catalogue
from utils import shadow_o16_mixed_historical as historical
from utils import shadow_o16_mixed_match as match
from utils import shadow_o16_mixed_phase as phase
from utils import shadow_o16_overlay_evidence as overlay_evidence
from utils.install_shadow_research_staging import (
    _NATIVE,
    _NATIVE_PIN,
    _NO_PARAMETERS,
    _ROOT,
    ShadowResearchInstallError,
    _read_sql,
)
from utils.shadow_o16_mixed_historical_delta import HistoricalInstallContext, build_live_delta, build_overlay_delta
from utils.shadow_o16_mixed_match_rows import MatchError
from utils.shadow_o16_mixed_roster import AppLogin
from utils.shadow_o16_native_fields import read_catalogue_snapshot

_SOURCE_MANIFEST_SHA256 = "4f89951be4f2b4cc159e19133fdc4684608d9b85c760a49cfa5222f038a42103"
_EXECUTABLE_MANIFEST_SHA256 = "5d5e09837317252e9cf3ed979e5dd552309df39ff48ff338b961ed1515949854"
_INSTALL_MANIFEST_SHA256 = "90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673"
_INSTALL_MANIFEST = _ROOT / "dayu/investment/storage/sql/shadow_o16/d2/install-assets-a2-v2.json"
_INSTALL_DSN = "DAYU_SHADOW_O16_MIXED_RUNTIME_INSTALL_DSN"
_SUCCESS = "SHADOW_O16_MIXED_RUNTIME_INSTALLED"
_LOCK_RELS = (*original_runtime._STAGED_RELS, q0._REQUESTS)
_BINDINGS = "dayu_fill_control.request_config_binding_v1"
_MEMBERS = "dayu_shadow_execution.request_members_v1"
_FRESH_ONLY = text("""
    SELECT NOT EXISTS (SELECT FROM dayu_shadow_execution.shadow_execution_requests)
       AND NOT EXISTS (SELECT FROM dayu_fill_control.request_config_binding_v1)
       AND NOT EXISTS (
           SELECT FROM dayu_fill_control.producer_config_v1
           WHERE (producer_rule_version,config_version,producer_body_sha256)
                 IS DISTINCT FROM (1,1,:combined_body)
       )
       AND NOT EXISTS (
           SELECT FROM dayu_fill_source.release_approvals_v1
           WHERE (producer_rule_version,config_version,config_body_sha256,issuer_profile_sha256)
                 IS DISTINCT FROM (1,1,:combined_body,:combined_profile)
       )
       AND EXISTS (
           SELECT FROM dayu_fill_control.producer_config_v1
           WHERE tenant_id=:tenant AND is_current AND retired_at IS NULL
             AND (producer_rule_version,config_version,row_version)=(1,1,1)
       )
""")
_PRELOCK_TENANT = text("""
    SELECT status='active' FROM dayu_platform.organizations WHERE id=:tenant FOR SHARE
""")
_APP_LOGIN = text("""
    SELECT oid,rolname::text FROM pg_catalog.pg_roles
    WHERE rolname=:login AND rolcanlogin
      AND NOT (rolinherit OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
""")
_ADMIN_LOGIN = text("""
    SELECT oid,rolname::text FROM pg_catalog.pg_roles
    WHERE rolname=SESSION_USER AND SESSION_USER=CURRENT_USER AND rolcanlogin AND rolsuper
      AND pg_catalog.current_setting('role',true)='none'
""")
_APPROVAL_READS = frozenset(("acl", "catalogue", "opening-policies", "hooks", "owner", "prior-q0", "q0-tables"))
_ARCHIVE_VERIFY_STEP = "archive-original-protection"
_TRANSITION_ORDINALS = (
    (45, "g02-restore-r5-quote"),
    (46, "buy-combined-deployment-pin"),
    (86, "g02-native-opening-bridge"),
    (87, "buy-mixed-execution"),
    (89, "staged-o15-buy-t1-fill-proposal"),
    (90, "staged-o15-mixed-buy-t1-fill-proposal"),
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
    """读取并预验候选 90 项资产。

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
            or not isinstance(manifest["steps"], list) or len(manifest["steps"]) != 90):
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
                (_AssetRoot.REPO, _StepMode.APPLY): 75,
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
    "mixed_buy": "8af1d32e73c1feef371aa8e49339bdcef4b71ad6949debc71d5cdfb85476bd16",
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


@dataclass(frozen=True, slots=True)
class _ParentReadback:
    """原 P1、D.1、Q0 安装证据及首装时实际启用的前驱配置。"""

    p1_marker: str
    d1_marker: str
    q0_marker: str
    publisher: phase.LoginBinding
    active_config_hash: str | None


def _login(connection: Connection, statement: TextClause, parameters: dict[str, str]) -> phase.LoginBinding:
    """依据 statement 读取唯一实际登录，身份缺失或 OID 非法时拒绝。"""
    row = connection.execute(statement, parameters).one_or_none()
    if (row is None or type(row[0]) is not int or not 0 < row[0] < 2**32 or not isinstance(row[1], str)
            or fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", row[1]) is None):
        raise ShadowResearchInstallError("O16 D.2 实际登录身份失配")
    return phase.LoginBinding(row[1], row[0])


def _authorities(connection: Connection, tenant: UUID, app: phase.LoginBinding) -> phase.PhaseAuthorities:
    """以同根实际登录和原标记复算 tenant 的安装绑定，缺失或成员名称失配时拒绝。"""
    real_app = _login(connection, _APP_LOGIN, {"login": app.name})
    admin = _login(connection, _ADMIN_LOGIN, {})
    publisher, publisher_oid, q0_marker = q0._read_marker(connection, tenant)
    p1_marker = connection.execute(r21._P1_MARKER).scalar_one()
    d1_marker = catalogue.read_runtime_marker(connection)
    if real_app != app or not isinstance(p1_marker, str) or not isinstance(d1_marker, str):
        raise ShadowResearchInstallError("O16 D.2 原安装绑定缺失或漂移")
    return phase.PhaseAuthorities(
        phase.LoginBinding(publisher, publisher_oid), real_app, admin,
        sha256(p1_marker.encode()).hexdigest(), sha256(d1_marker.encode()).hexdigest(),
        sha256(q0_marker.encode()).hexdigest(),
    )


def _context(connection: Connection, tenant: UUID, witness: MigrationLockWitness) -> HistoricalInstallContext:
    """绑定当前 connection 的数据库、锁和原编码例程，失配时拒绝。"""
    assert_migration_lock(connection, witness)
    name, oid, backend, xid, version, same_admin, quote_oid = connection.execute(
        historical._IDENTITY, {"quote_signature": catalogue._QUOTE_SIGNATURE},
    ).one()
    if ((oid, backend, xid, version, same_admin) !=
        (witness.database_oid, witness.backend_pid, witness.top_xid8, "160014", True)
        or not isinstance(name, str) or not name or type(quote_oid) is not int or not 0 < quote_oid < 2**32):
        raise ShadowResearchInstallError("O16 D.2 原编码器或锁定物理根漂移")
    return HistoricalInstallContext(tenant, name, quote_oid, witness)


def _parent(
    connection: Connection, tenant: UUID, archive: Path, *, require_active: bool,
) -> _ParentReadback:
    """调用原 D.1、R21 和 Q0 前驱读栈，返回已实证的原标记和实际发行身份。"""
    runtime = catalogue.verify_installed_runtime(connection, r21._ASSETS, r21._ORDERED_SHA)
    if runtime is None or not prerequisites._read_protected(connection) or not r21._f0_predecessor(connection):
        raise ShadowResearchInstallError("O16 D.2 原 D.1 保护或标记缺失")
    p1_marker = connection.execute(r21._P1_MARKER).scalar_one()
    d1_marker = catalogue.read_runtime_marker(connection)
    if not isinstance(p1_marker, str) or not isinstance(d1_marker, str):
        raise ShadowResearchInstallError("O16 D.2 原父标记缺失")
    login, oid, q0_marker = original_runtime._verify_q0(connection, tenant, archive, runtime)
    active = None
    if require_active:
        rule, version, active = original_runtime._active_q0(connection, tenant, login, oid)
        scope = {"tenant": tenant, "rule": rule, "version": version}
        config = connection.execute(q0._CFG, scope).one()
        release = connection.execute(q0._RELEASE, scope).one()
        if (config._mapping["producer_body_sha256"], release[6]) != (q0._BODY_SHA, q0._PROFILE_SHA):
            raise ShadowResearchInstallError("O16 D.2 首装只接受原 combined 启用前驱")
    return _ParentReadback(p1_marker, d1_marker, q0_marker, phase.LoginBinding(login, oid), active)


def _replay_parent(
    connection: Connection, installed: historical.OverlayDelta, archive: Path, *, require_active: bool,
) -> _ParentReadback:
    """在相同物理根按已证 installed 调用原读栈，返回前驱实际标记。"""
    def read(reader: historical.HistoricalReaderAdapter, tenant: UUID) -> _ParentReadback:
        # 原函数共享 execute/exec_driver_sql，adapter 会逐条验证允许的调用。
        return _parent(cast(Connection, reader), tenant, archive, require_active=require_active)

    result, _ = historical.replay_historical(connection, installed.base, read, overlay=installed)
    return result


def _read_descriptor(name: str, expected_sha256: str) -> bytes:
    """读取指定仓内描述符字节，文件来源或 SHA-256 漂移时拒绝。"""
    path = _INSTALL_MANIFEST.parent / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ShadowResearchInstallError("O16 D.2 描述符来源不符")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected_sha256:
        raise ShadowResearchInstallError("O16 D.2 描述符指纹漂移")
    return raw


def _require_fresh_install(connection: Connection, tenant: UUID) -> None:
    """在原写根和关系锁内排除会被全库例程变更影响的既有请求或配置。

    Args:
        connection: 已取得原迁移锁和 staged 关系锁的管理员连接。
        tenant: 目标启用租户。

    Returns:
        检查通过时返回 None。

    Raises:
        ShadowResearchInstallError: 全库已有请求或非原 combined 配置时抛出。
        SQLAlchemyError: 无法取得关系锁或完成实际读回时抛出。
    """
    connection.exec_driver_sql(f"LOCK TABLE {_BINDINGS} IN SHARE ROW EXCLUSIVE MODE")
    # 原前驱在步骤 83 才创建成员表，由同一迁移根持锁至提交。
    if connection.exec_driver_sql(f"SELECT pg_catalog.to_regclass('{_MEMBERS}') IS NOT NULL").scalar_one() is True:
        connection.exec_driver_sql(f"LOCK TABLE {_MEMBERS} IN SHARE ROW EXCLUSIVE MODE")
        if connection.exec_driver_sql(f"SELECT EXISTS (SELECT FROM {_MEMBERS})").scalar_one() is not False:
            raise ShadowResearchInstallError("O16 D.2 首装需要全库请求成员为空")
    if connection.execute(_FRESH_ONLY, {
        "tenant": tenant, "combined_body": q0._BODY_SHA, "combined_profile": q0._PROFILE_SHA,
    }).scalar_one() is not True:
        raise ShadowResearchInstallError("O16 D.2 首装需要全库请求为空及原 combined 配置")


def _first_install(
    connection: Connection, archive: Path, context: HistoricalInstallContext, authorities: phase.PhaseAuthorities,
) -> phase.InstalledPhase:
    """从原 D.1 原子装配，完成原读回和 native 验证后写入本库安装记录。"""
    tenant, lock = context.tenant_id, context.lock
    if connection.execute(_PRELOCK_TENANT, {"tenant": tenant}).scalar_one_or_none() is not True:
        raise ShadowResearchInstallError("O16 D.2 首装需要锁定已启用租户")
    _require_fresh_install(connection, tenant)
    original = _parent(connection, tenant, archive, require_active=True)
    app = AppLogin(authorities.app.name, authorities.app.oid)
    descriptor = _read_descriptor("catalogue-descriptor-a2-v2.json", match.CATALOGUE_DESCRIPTOR_SHA256)
    overlay_descriptor = _read_descriptor("overlay-catalogue-descriptor-a2-v2.json", overlay_evidence.OVERLAY_DESCRIPTOR_SHA256)
    prior = read_catalogue_snapshot(connection, "before")
    profiles = _apply_original_steps(connection, archive, lock)
    v2 = read_catalogue_snapshot(connection, "after-uncommitted")
    verified = match.validate_current_delta(descriptor, prior, v2, app=app)
    base = build_live_delta(prior, v2, verified, context)
    del prior, v2
    before_overlay = read_catalogue_snapshot(connection, "before")
    for name, expected in overlay_evidence._OVERLAY_ASSET_SHA256.items():
        body = _read_sql(_INSTALL_MANIFEST.parent / name, expected)
        assert_migration_lock(connection, lock)
        connection.exec_driver_sql(body, execution_options=_NO_PARAMETERS)
    assert_migration_lock(connection, lock)
    live = read_catalogue_snapshot(connection, "after-uncommitted")
    matched = overlay_evidence.validate_overlay_delta(overlay_descriptor, before_overlay, live, app=app)
    overlay = build_overlay_delta(before_overlay, live, matched, context, base)
    del before_overlay
    if _replay_parent(connection, overlay, archive, require_active=True) != original:
        raise ShadowResearchInstallError("O16 D.2 装配改变原前驱或原启用配置")
    if _verify_original_profiles(connection) != profiles:
        raise ShadowResearchInstallError("O16 D.2 叠加改变原部署验证器")
    terminal = overlay_evidence.installed_catalogue_sha256(live)
    assert_migration_lock(connection, lock)
    return phase.write_phase(connection, context, authorities, overlay, terminal)


def _verified_installed(
    connection: Connection, context: HistoricalInstallContext, authorities: phase.PhaseAuthorities,
) -> phase.InstalledPhase:
    """从实际安装记录读出前像，核对当前目录、原验证器和实际根锁。"""
    installed = phase.read_phase(connection, context, authorities)
    live = read_catalogue_snapshot(connection, "after-uncommitted")
    try:
        terminal = overlay_evidence.installed_catalogue_sha256(live)
    except MatchError:
        raise ShadowResearchInstallError("O16 D.2 已装目录证据形状漂移") from None
    if terminal != installed.terminal_scope_sha256:
        raise ShadowResearchInstallError("O16 D.2 已装本库目录或授权发生漂移")
    _verify_original_profiles(connection)
    assert_migration_lock(connection, context.lock)
    return installed


@contextmanager
def _installation_root(
    engine: Engine, database: str, *, reentry: bool,
) -> Iterator[tuple[Connection, MigrationLockWitness]]:
    """按 engine 的实际阶段取得根事务，重入在原会话锁后的只读 RR 快照进行。"""
    if not reentry:
        with engine.begin() as connection:
            prerequisites._configure_transaction(connection, database, reentry=False)
            yield connection, acquire_migration_lock(connection)
        return
    if not isinstance(engine.pool, NullPool):
        raise ShadowResearchInstallError("O16 D.2 重入需要独立物理连接")
    with engine.connect() as connection:
        driver = _require_driver(connection, root_transaction=False)
        with connection.begin():
            prerequisites._configure_transaction(connection, database, reentry=True)
            initial, count, exclusive = _probe(connection, driver)
            if (count, exclusive) != (0, 0) or connection.exec_driver_sql(q0._APPROVAL_FENCE).scalar_one() is not True:
                raise ShadowResearchInstallError("O16 D.2 重入无法获取原会话迁移锁")
            assert_migration_lock(connection, initial)
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            connection.exec_driver_sql("SET LOCAL search_path=pg_catalog")
            connection.exec_driver_sql("SET LOCAL row_security=on")
            connection.exec_driver_sql("SET LOCAL timezone='UTC'")
            if connection.execute(prerequisites._TARGET).one() != (
                database, "160014", "postgres", "postgres", "origin", "repeatable read", "on", "none", 0, True, True,
            ):
                raise ShadowResearchInstallError("O16 D.2 重入物理库或只读 RR 根漂移")
            lock, count, exclusive = _probe(connection, driver)
            if ((lock.backend_pid, lock.database_oid) != (initial.backend_pid, initial.database_oid)
                    or lock.top_xid8 == initial.top_xid8 or (count, exclusive) != (1, 1)):
                raise ShadowResearchInstallError("O16 D.2 重入事务或原迁移锁漂移")
            yield connection, lock


def install_shadow_o16_mixed_runtime(
    engine: Engine, database: str, archive_root: Path, tenant: UUID, app_login: str,
) -> str:
    """在专用 database 返回实际 O16 D.2 安装摘要。同版重入只读核验，异常整体回滚。"""
    q0._verify_engine(engine, database)
    if type(tenant) is not UUID or tenant.int == 0 or fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", app_login) is None:
        raise ShadowResearchInstallError("O16 D.2 显式租户或 APP 登录不符")
    with engine.connect() as observer:
        reentry = observer.execute(q0._HAS_MIXED_STAGE).scalar_one() is True
    with _installation_root(engine, database, reentry=reentry) as (connection, lock):
        if (connection.execute(q0._HAS_MIXED_STAGE).scalar_one() is True) != reentry:
            raise ShadowResearchInstallError("O16 D.2 进入原锁后安装状态变化")
        connection.exec_driver_sql(prerequisites._F0_PARENT_LOCK)
        lock_mode = "ACCESS SHARE" if reentry else "SHARE ROW EXCLUSIVE"
        connection.exec_driver_sql("LOCK TABLE " + ",".join(_LOCK_RELS) + " IN " + lock_mode + " MODE")
        context = _context(connection, tenant, lock)
        authorities = _authorities(connection, tenant, _login(connection, _APP_LOGIN, {"login": app_login}))
        if reentry:
            installed = _verified_installed(connection, context, authorities)
            if _replay_parent(connection, installed.overlay, archive_root, require_active=False).publisher != authorities.publisher:
                raise ShadowResearchInstallError("O16 D.2 重入的原发行身份漂移")
        else:
            installed = _first_install(connection, archive_root, context, authorities)
        assert_migration_lock(connection, lock)
    return installed.phase_sha256


def verify_q0_approval_phase(
    connection: Connection, tenant: UUID, *, legacy_check: Callable[[Connection, UUID], tuple[str, int]],
) -> tuple[str, int, str]:
    """在原 Q0 审批物理根复验安装，返回真实发布者和阶段摘要，失配时拒绝。"""
    driver = _require_driver(connection, root_transaction=True)
    lock, count, exclusive = _probe(connection, driver)
    if ((count, exclusive) != (1, 1)
            or connection.exec_driver_sql("SHOW transaction_isolation").scalar_one() != "repeatable read"):
        raise ShadowResearchInstallError("O16 D.2 原 Q0 审批需要已锁定 RR 根")
    context = _context(connection, tenant, lock)
    authorities = _authorities(connection, tenant, phase.read_bound_app(connection, tenant))
    installed = _verified_installed(connection, context, authorities)
    adapter = historical.HistoricalReaderAdapter(connection, installed.overlay.base, overlay=installed.overlay)
    adapter.verify_live_delta()
    login, oid = legacy_check(cast(Connection, adapter), tenant)
    if (phase.LoginBinding(login, oid) != authorities.publisher
            or adapter.dispatch_counts != dict.fromkeys(_APPROVAL_READS, 1)):
        raise ShadowResearchInstallError("O16 D.2 原 Q0 审批读栈或发行身份漂移")
    adapter.verify_live_delta()
    assert_migration_lock(connection, lock)
    return login, oid, installed.phase_sha256


def main() -> int:
    """解析显式隔离目标和 APP 登录，提交后输出安装摘要，拒绝时返回 2。"""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--tenant-id", required=True, type=UUID)
    parser.add_argument("--app-login", required=True)
    args = parser.parse_args()
    try:
        if not (dsn := environ.get(_INSTALL_DSN)):
            raise ShadowResearchInstallError("缺少 O16 D.2 专用安装连接")
        engine = create_engine(make_url(dsn), hide_parameters=True, poolclass=NullPool, connect_args={"connect_timeout": 10})
        try:
            digest = install_shadow_o16_mixed_runtime(engine, args.database, args.archive_root, args.tenant_id, args.app_login)
        finally:
            engine.dispose()
    except (OSError, ValueError, SQLAlchemyError, PlatformMigrationAdmissionError, ShadowResearchInstallError, MatchError):
        print("O16 D.2 混合运行层未确认", file=stderr)
        return 2
    print(_SUCCESS, digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
