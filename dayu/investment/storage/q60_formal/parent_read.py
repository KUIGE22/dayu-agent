"""Q60 最窄父表读取资产及 O15 读段后继；不安装完整业务闭包、不伪造扩展 I。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from psycopg.pq import TransactionStatus
from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_provision import read_migration_authority_anchor_history
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_ROOT = Path(__file__).resolve().parents[4]
_ASSETS = _ROOT / "docs/plans/q60-formal-20261125"
_MANIFEST_SHA256 = "2e333e8463b609fd6216ca8d65efc218bd0f5ebf12bd11cf0998e42e90fa1bf9"
_SOURCE_SHA256 = "27489b14d093fcb3b4e5b7ee8bb487312927c8ecc560c2f5ba35b3d666f97482"
_WRITE_TAIL_SHA256 = "22eaf9c09342a2d7d369556c37ff47752a1f3036b0b0150363adb2487071cb04"
_WRITE_TAIL_BYTES = 12049
_FORMAT = "DAYU_Q60_PARENT_READ_V1"
_ASSET_ERROR = "Q60_PARENT_READ_ASSET_MISMATCH"
_COLUMN_ERROR = "Q60_PARENT_READ_COLUMN_SET_MISMATCH"
_WRITE_ERROR = "Q60_O15_WRITE_TAIL_DRIFT"
_CONTRACT_ERROR = "Q60_PARENT_READ_CONTRACT_DRIFT"
_PARENT_SCHEMA = "dayu_q60_parent_read_v1"
_O15 = "dayu_shadow_execution._create_o15_buy_t1_obligation_v1"
_BODY_MARKER = b"$body$"
_TAIL_START = b"    SELECT x.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions AS x\n"
_READ_START = b"    PERFORM 1 FROM dayu_platform.job_definitions AS x\n"
_DEFINITION_COLUMNS = frozenset((
    "id", "tenant_id", "job_type", "payload_schema_name", "payload_schema_version",
    "max_attempts", "retry_base_seconds", "retry_max_seconds", "lease_duration_seconds", "status",
))
_LEASE_COLUMNS = {
    "job_runs": frozenset(("id", "tenant_id", "definition_id", "state", "current_attempt_number", "cancel_requested_at", "deadline_at")),
    "job_attempts": frozenset(("id", "tenant_id", "job_run_id", "fence", "lease_token_sha256", "attempt_number", "state", "lease_expires_at")),
    "job_leases": frozenset(("tenant_id", "job_run_id", "attempt_id", "fence", "token_sha256", "released_at")),
    "job_definitions": _DEFINITION_COLUMNS,
}
_READ_COLUMNS = {"read_execution_lease_v1": _LEASE_COLUMNS,
                 "read_t1_definition_v1": {"job_definitions": _DEFINITION_COLUMNS}}
_SOURCE_READS = re.compile(
    r"(?:SELECT|PERFORM)\s+([^;]*?)\s+FROM\s+dayu_platform\.([a-z_]+)\s+([xd])\b([^;]*);",
    re.DOTALL,
)
_ROUTINE = text("""SELECT pg_catalog.pg_get_userbyid(p.proowner),p.proconfig,
 pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex'),
 pg_catalog.pg_get_function_result(p.oid),p.proretset,
 ARRAY(SELECT CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(a.grantee) END
       FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
       ORDER BY 1),
 p.prosecdef AND p.prokind='f' AND p.provolatile='v' AND p.proparallel='u'
 AND NOT(p.proisstrict OR p.proleakproof) AND l.lanname='plpgsql' AND p.procost=100
 AND p.prorows=CASE WHEN p.proretset THEN 1000 ELSE 0 END
 AND p.pronargdefaults=0 AND p.proargdefaults IS NULL AND p.provariadic=0 AND p.prosupport=0
 AND p.probin IS NULL AND p.prosqlbody IS NULL AND p.protrftypes IS NULL
 AND NOT EXISTS(SELECT FROM pg_catalog.aclexplode(p.proacl) a
                WHERE a.grantor<>p.proowner OR a.is_grantable)
 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_language l ON l.oid=p.prolang
 WHERE p.oid=pg_catalog.to_regprocedure(:signature)""")


@dataclass(frozen=True, slots=True)
class ParentReadRoutineContract:
    """由固定清单取得的函数身份与安全属性，不是从 observed 反向构造。"""

    signature: str
    owner: str
    execute_roles: tuple[str, ...]
    proconfig: tuple[str, ...]
    prosrc_sha256: str
    result: str
    returns_set: bool


@dataclass(frozen=True, slots=True)
class ParentReadAssets:
    """同一发行单元的两个不可变 SQL 与精确函数契约。"""

    reader_sql: bytes
    successor_sql: bytes
    routines: tuple[ParentReadRoutineContract, ...]


@dataclass(frozen=True, slots=True)
class ParentReadMigrationAdmission:
    """根事务入口通过真实I校验的绑定；只用于同一原连接/锁，不是新I回执。"""

    connection: Connection
    lock: MigrationLockWitness
    authority_anchor: Path


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """读取清单对象，不转换其他 JSON 类型。

    Args:
        value: 已解码的 JSON 值。
    Returns:
        原 JSON 对象。
    Raises:
        ValueError: 值不是对象。
    """
    if not isinstance(value, dict):
        raise ValueError
    return value


def _text(value: JsonValue) -> str:
    """读取精确文本，不把数字或空值隐式变成签名。

    Args:
        value: 原 JSON 值。
    Returns:
        原文本。
    Raises:
        ValueError: 不是文本。
    """
    if not isinstance(value, str):
        raise ValueError
    return value


def _texts(value: JsonValue) -> tuple[str, ...]:
    """读取显式有序文本数组。

    Args:
        value: 原清单字段。
    Returns:
        不可变文本序列。
    Raises:
        ValueError: 不是数组或含非文本值。
    """
    if not isinstance(value, list):
        raise ValueError
    return tuple(_text(item) for item in value)


def _body(raw: bytes, marker: bytes) -> bytes:
    """按固定且唯一的 dollar 边界提取实际 prosrc 字节，保留首尾换行。

    Args:
        raw: 一个固定例程或 SQL 原件。
        marker: 该例程专用 delimiter。
    Returns:
        两个边界间的原字节。
    Raises:
        ValueError: 边界缺少或歧义。
    """
    if raw.count(marker) != 2:
        raise ValueError
    return raw.split(marker)[1]


def _o15_function(raw: bytes) -> bytes:
    """从冻结原件定位原 O15 函数，不执行或重写它。

    Args:
        raw: 完整原 O15 文件。
    Returns:
        该函数从 CREATE 到 closing delimiter 的原始字节。
    Raises:
        ValueError: 函数或结束标记缺失。
    """
    start = raw.index(f"CREATE FUNCTION {_O15}(".encode())
    end = raw.index(b"$body$;", start) + len(b"$body$;")
    return raw[start:end]


def verify_write_tail(raw: bytes) -> None:
    """独立核验原经济校验/重放/写入整个后缀，任意单字节漂移均拒绝。

    Args:
        raw: 从原第86行到第231行的完整字节。
    Returns:
        无。
    Raises:
        PlatformMigrationAdmissionError: 长度或独立固定 SHA256 不符。
    """
    if len(raw) != _WRITE_TAIL_BYTES or sha256(raw).hexdigest() != _WRITE_TAIL_SHA256:
        raise PlatformMigrationAdmissionError(_WRITE_ERROR)


def verify_o15_successor_source(predecessor: bytes, successor: bytes) -> None:
    """核对只允许的读段改动，完整保护原写块但不声称整函字节未变。

    Args:
        predecessor: 冻结原文件。
        successor: 新独立 SQL 资产。
    Returns:
        无；只有精确获批的非写入段变更可以通过。
    Raises:
        PlatformMigrationAdmissionError: 原件、写块或允许的替换范围漂移。
    """
    try:
        if sha256(predecessor).hexdigest() != _SOURCE_SHA256:
            raise ValueError
        original = _body(_o15_function(predecessor), _BODY_MARKER)
        read_start, tail_start = original.index(_READ_START), original.index(_TAIL_START)
        verify_write_tail(original[tail_start:])
        expected = original[:read_start].replace(
            b"BEGIN\n    kh :=", b"BEGIN\n    PERFORM dayu_q60_parent_read_v1._assert_reader_contract_v1();\n    kh :=", 1,
        ) + b"    PERFORM dayu_q60_parent_read_v1.read_t1_definition_v1(ob.tenant_id,ob.continuation_job_definition_id);\n\n" + original[tail_start:]
        observed = _body(successor, _BODY_MARKER)
        verify_write_tail(observed[observed.index(_TAIL_START):])
        if observed != expected:
            raise ValueError
    except (ValueError, KeyError):
        raise PlatformMigrationAdmissionError(_ASSET_ERROR) from None


def verify_parent_read_columns(raw: bytes) -> None:
    """独立检查两接口对真实 Job 父表的精确列集合，禁止整行读取。

    Args:
        raw: 新 reader SQL 原字节。
    Returns:
        无；不将该封闭源码检查器当作通用 SQL parser。
    Raises:
        PlatformMigrationAdmissionError: 列、表或查询形状超出封闭规范。
    """
    try:
        for name, marker in (("read_execution_lease_v1", b"$lease_reader$"),
                             ("read_t1_definition_v1", b"$definition_reader$")):
            body = _body(raw, marker).decode("utf-8")
            observed: dict[str, frozenset[str]] = {}
            for projection, table, alias, predicates in _SOURCE_READS.findall(body):
                fragment = projection + predicates
                if "*" in projection or table in observed:
                    raise ValueError
                observed[table] = frozenset(re.findall(rf"\b{alias}\.([a-z_][a-z0-9_]*)\b", fragment))
            if observed != _READ_COLUMNS[name]:
                raise ValueError
    except (ValueError, UnicodeError):
        raise PlatformMigrationAdmissionError(_COLUMN_ERROR) from None


def load_parent_read_assets(asset_root: Path = _ASSETS) -> ParentReadAssets:
    """读取独立固定清单与原件；失败闭合，不使用实库 observed 作为 expected。

    Args:
        asset_root: 提供相同固定字节的发行资产目录。
    Returns:
        纯内存的 SQL 资产及其函数契约，不连接数据库。
    Raises:
        PlatformMigrationAdmissionError: 清单、列集合、原写块、源文件或任一资产漂移。
    """
    try:
        raw_manifest = (asset_root / "parent-read-manifest.json").read_bytes()
        if sha256(raw_manifest).hexdigest() != _MANIFEST_SHA256:
            raise ValueError
        decoded: JsonValue = json.loads(raw_manifest)
        manifest = _record(decoded)
        if manifest["format"] != _FORMAT or manifest["scope"] != "DECLARED_ASSETS_ONLY_NOT_FULL_Q60":
            raise ValueError
        scripts: dict[str, bytes] = {}
        for name, pin in _record(manifest["assets"]).items():
            data = (asset_root / name).read_bytes()
            record = _record(pin)
            if len(data) != record["bytes"] or sha256(data).hexdigest() != record["sha256"]:
                raise ValueError
            scripts[name] = data
        reader, successor = scripts["parent-read-v1.sql"], scripts["o15-obligation-read-successor-v1.sql"]
        source = _record(manifest["source"])
        predecessor = (_ROOT / _text(source["path"])).read_bytes()
        verify_parent_read_columns(reader)
        verify_o15_successor_source(predecessor, successor)
        items = manifest["routines"]
        if not isinstance(items, list):
            raise ValueError
        routines: list[ParentReadRoutineContract] = []
        for item in items:
            row = _record(item)
            returns_set = row["returns_set"]
            if type(returns_set) is not bool:
                raise ValueError
            routines.append(ParentReadRoutineContract(
                _text(row["signature"]), _text(row["owner"]), _texts(row["execute_roles"]), _texts(row["proconfig"]),
                _text(row["prosrc_sha256"]), _text(row["result"]), returns_set,
            ))
        return ParentReadAssets(reader, successor, tuple(routines))
    except (OSError, ValueError, TypeError, KeyError):
        raise PlatformMigrationAdmissionError(_ASSET_ERROR) from None


@contextmanager
def _catalog_path(connection: Connection) -> Iterator[None]:
    """固定元数据类型反解路径；中止事务的路径随 caller 回滚恢复。

    Args:
        connection: caller 已持锁的根连接。
    Yields:
        无；上下文内仅使用 pg_catalog 路径。
    Raises:
        DBAPIError: GUC 或元数据查询失败时传播。
    """
    original = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.exec_driver_sql("SET LOCAL search_path=pg_catalog")
    try:
        yield
    finally:
        driver = connection.connection.driver_connection
        if driver is not None and driver.info.transaction_status is TransactionStatus.INTRANS:
            connection.execute(text("SELECT pg_catalog.set_config('search_path',:path,true)"), {"path": original})


def _require_routines(connection: Connection, routines: tuple[ParentReadRoutineContract, ...]) -> None:
    """在调用任何新 definer 前直接核对其独立函数契约。

    Args:
        connection: 固定元数据路径的根连接。
        routines: 发行清单的精确 expected。
    Returns:
        无。
    Raises:
        PlatformMigrationAdmissionError: 缺失或任一属性、ACL、正文/结果漂移。
    """
    for routine in routines:
        row = connection.execute(_ROUTINE, {"signature": routine.signature}).one_or_none()
        if row is None or tuple(row) != (
            routine.owner, list(routine.proconfig), routine.prosrc_sha256, routine.result,
            routine.returns_set, list(routine.execute_roles), True,
        ):
            raise PlatformMigrationAdmissionError(_CONTRACT_ERROR)


def admit_parent_read_migration(
    connection: Connection, lock: MigrationLockWitness, *, authority_anchor: Path,
) -> ParentReadMigrationAdmission:
    """要求真实 bootstrap、原锁、anchor/PBFEI及0010；不签发新的扩展I或声称完成并集。

    Args:
        connection: caller 的真实根连接。
        lock: 原根迁移锁见证，不重复 acquire。
        authority_anchor: 原 provision 产出的 owner-controlled anchor。
    Returns:
        绑定当前原根的真实准入；完整B/I扩展后像仍由主安装链负责，不得手工构造。
    Raises:
        PlatformMigrationAdmissionError: 事务、身份、历史或公共头不符。
    """
    assert_migration_lock(connection, lock)
    if connection.exec_driver_sql("""SELECT current_user=session_user AND pg_catalog.current_setting('role')='none'
        AND pg_catalog.current_setting('transaction_isolation')='read committed'
        AND pg_catalog.current_setting('transaction_read_only')='off'
        AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)""").scalar_one() is not True:
        raise PlatformMigrationAdmissionError("Q60_PARENT_READ_BOOTSTRAP_REQUIRED")
    history = read_migration_authority_anchor_history(connection, lock, authority_anchor)
    if history[-1].node != "I" or connection.exec_driver_sql(
        "SELECT version_num FROM public.alembic_version"
    ).scalars().all() != ["0010_agent_run_outcomes"]:
        raise PlatformMigrationAdmissionError("Q60_PARENT_READ_REAL_F0_REQUIRED")
    return ParentReadMigrationAdmission(connection, lock, authority_anchor)


def _require_admission(
    connection: Connection, lock: MigrationLockWitness, admission: ParentReadMigrationAdmission,
) -> None:
    """只允许使用根入口真实I准入；新增资产后不把自身新依赖再次误作旧角色前像。

    Args:
        connection: 原准入连接。
        lock: 原同一锁见证。
        admission: 根入口实际校验所得值；不是可跨事务复用的部署凭据。
    Returns:
        无；caller须在根提交前用目标扩展声明核验完整后像。
    Raises:
        PlatformMigrationAdmissionError: 物理连接、根锁或bootstrap身份漂移。
    """
    assert_migration_lock(connection, lock)
    if admission.connection is not connection or admission.lock is not lock:
        raise PlatformMigrationAdmissionError("Q60_PARENT_READ_ADMISSION_MISMATCH")
    if connection.exec_driver_sql("""SELECT current_user=session_user AND pg_catalog.current_setting('role')='none'
        AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)""").scalar_one() is not True:
        raise PlatformMigrationAdmissionError("Q60_PARENT_READ_BOOTSTRAP_REQUIRED")


def install_parent_read_v1(
    connection: Connection, lock: MigrationLockWitness, *, admission: ParentReadMigrationAdmission,
) -> bool:
    """在 caller 根事务中安装最窄 reader，精确重放不重写原件。

    Args:
        connection: 真实已持锁 bootstrap 根连接。
        lock: 原锁见证。
        admission: 同一根入口真实I校验结果，不能在另一事务复用。
    Returns:
        首次安装返回True，实际目录精确相等的重放返回False；提交由caller负责。
    Raises:
        BaseException: 安装或校验失败整根回滚并传播，不修复属性漂移。
    """
    try:
        _require_admission(connection, lock, admission)
        assets = load_parent_read_assets()
        with _catalog_path(connection):
            exists = connection.execute(text("SELECT pg_catalog.to_regnamespace(:name)"), {"name": _PARENT_SCHEMA}).scalar_one()
            if exists is not None:
                _require_routines(connection, assets.routines[:-1])
                connection.exec_driver_sql("SELECT dayu_q60_parent_read_v1._assert_reader_contract_v1()")
                return False
            connection.exec_driver_sql(assets.reader_sql.decode("utf-8"), execution_options={"no_parameters": True})
            _require_routines(connection, assets.routines[:-1])
            assert_migration_lock(connection, lock)
            return True
    except BaseException:
        connection.rollback()
        raise


def install_o15_read_successor_v1(
    connection: Connection, lock: MigrationLockWitness, *, admission: ParentReadMigrationAdmission,
) -> bool:
    """只替换获批 O15 非写入读取段，原经济/写入后缀保持逐字节一致。

    Args:
        connection: 已安装真实前驱及reader的bootstrap根连接。
        lock: 原迁移根锁。
        admission: 原根入口的实际准入；最终扩展I校验由主链负责。
    Returns:
        首次后继返回True，精确重放返回False；不代表完整Q60发布已验收。
    Raises:
        BaseException: 前驱、reader或写块漂移，整根回滚且不自愈。
    """
    try:
        _require_admission(connection, lock, admission)
        assets = load_parent_read_assets()
        with _catalog_path(connection):
            _require_routines(connection, assets.routines[:-1])
            target = assets.routines[-1]
            row = connection.execute(_ROUTINE, {"signature": target.signature}).one_or_none()
            if row is not None and row[2] == target.prosrc_sha256:
                _require_routines(connection, (target,))
                return False
            connection.exec_driver_sql(assets.successor_sql.decode("utf-8"), execution_options={"no_parameters": True})
            _require_routines(connection, (target,))
            assert_migration_lock(connection, lock)
            return True
    except BaseException:
        connection.rollback()
        raise
