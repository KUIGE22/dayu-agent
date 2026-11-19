"""Host V3 中心 broker 的私有读取和切换传输原语。"""

import socket
import sqlite3
import sys
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from functools import partial
from struct import pack
from typing import Callable, Iterator, Literal, TypeVar, cast

from dayu import process_liveness
from dayu.host.host_store_schema import (
    HostStoreSchemaError,
    _tuple_cursor,
    _V3_CATALOG_SHA256,
    verify_host_store_v3_catalog,
)
from dayu.host.host_store_v3_operation_contracts import (
    HOST_STORE_WRITER_STATE_COLUMNS_V1,
    HostStoreConcurrencyReadRequestV1,
    HostStoreConcurrencyReadResponseV1,
    HostStoreOneLaneRequestV1,
    HostStorePendingSessionSceneRequestV1,
    HostStorePendingTurnIdRequestV1,
    HostStorePendingTurnListRequestV1,
    HostStorePendingTurnReadRequestV1,
    HostStorePendingTurnReadResponseV1,
    HostStoreRunListActiveForOwnerRequestV1,
    HostStoreRunListFilteredRequestV1,
    HostStoreRunListRequestV1,
    HostStoreRunReadRequestV1,
    HostStoreRunCancelFirstResultV1,
    HostStoreRunCancelIdentityError,
    HostStoreRunVisibilityV1,
    HostStoreSessionListRequestV1,
    HostStoreSessionReadRequestV1,
    HostStoreSessionReadResponseV1,
    LaneReadRowV1,
    PendingTurnReadRowV1,
    SessionReadRowV1,
    RunRecordV1,
    HostStoreOperationReadError,
    HostStoreReadScalarV1,
    HostStoreSchemaVerifyRequestV3,
    HostStoreSchemaVerifyResponseV3,
    HostStoreWriterStateReadRequestV1,
    HostStoreWriterStateReadResponseV1,
    WriterRecordV1,
    _I64_MAX,
    _MAX_UTC_US,
    _OBSERVATION_ID_CAP,
    _OBSERVATION_LIST_CAP,
    _OBSERVATION_LONG_TEXT_CAP,
    _OBSERVATION_SHORT_TEXT_CAP,
    _RUN_ACTIVE_STATES,
    _RUN_CANCEL_OPERATION,
    _RunCancelFirstCandidateV1,
    _RunCancelOriginalRequiredV1,
    _classify_sessionless_run_cancel_v1,
    _plan_run_cancel_first_v1,
    _RUN_CANCEL_ID_CAP,
    _RUN_ERROR_CAP,
    _RUN_PENDING,
    _bounded_text,
    _in_range,
    _pack_pending_turn_list_v1,
    _pack_run_observation_v1,
    _pack_session_list_v1,
    _read_delivery_metadata,
    _run_start_value,
    _schema_require,
    _validate_observation_time,
    _writer_record_from_sqlite,
    decode_host_store_run_cancel_first_result_v1,
    encode_host_store_concurrency_read_request_v1,
    encode_host_store_concurrency_read_response_v1,
    encode_host_store_pending_turn_list_request_v1,
    encode_host_store_pending_turn_read_request_v1,
    encode_host_store_pending_turn_read_response_v1,
    encode_host_store_run_list_request_v1,
    encode_host_store_run_read_request_v1,
    encode_host_store_session_list_request_v1,
    encode_host_store_session_read_request_v1,
    encode_host_store_session_read_response_v1,
)

from dayu.packaging.host_store_v3.receipt_archive import (
    HostStoreOperationReceiptSchemaError,
    HostStoreReceiptArchiveSerializerV1,
    _Key as _ReceiptKey,
)
from dayu.process_liveness import OwnerIdentity

_WRITER_SQL = (
    "SELECT " + ", ".join(HOST_STORE_WRITER_STATE_COLUMNS_V1)
    + " FROM main.host_store_writer_state WHERE singleton_id=1 LIMIT 2"
)


def _ensure_read_snapshot(connection: sqlite3.Connection) -> None:
    """验证 owner 已持有只读事务，不创建替代连接。

    Args:
        connection: 唯一中心 owner 的当前连接。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 当前连接未进入已持有的只读快照。
        sqlite3.Error: 原生读失败，留给中心 owner。
    """
    if not connection.in_transaction or _tuple_cursor(connection).execute("PRAGMA query_only").fetchone() != (1,):
        raise HostStoreOperationReadError("SCHEMA_DRIFT")


def _verify_schema_v3(
    connection: sqlite3.Connection, request: HostStoreSchemaVerifyRequestV3,
) -> HostStoreSchemaVerifyResponseV3:
    """在同一只读快照验证 V3 catalog，不由投影判定激活。

    Args:
        connection: 中心 owner 已取得围栏与数据库身份的同一连接。
        request: 入口已完成严格三字节解析的目录请求。
    Returns:
        经过原 catalog oracle 验证的版本和摘要。
    Raises:
        HostStoreOperationReadError: 请求、事务或 catalog 漂移。
        sqlite3.Error: 原生读取失败，由 owner 分类。
    """
    if type(request) is not HostStoreSchemaVerifyRequestV3:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    _ensure_read_snapshot(connection)
    try:
        verify_host_store_v3_catalog(connection)
    except HostStoreSchemaError:
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
    return HostStoreSchemaVerifyResponseV3(sqlite_user_version=3, catalog_sha256=bytes.fromhex(_V3_CATALOG_SHA256))


def _read_writer_state_v1(
    connection: sqlite3.Connection, request: HostStoreWriterStateReadRequestV1,
) -> HostStoreWriterStateReadResponseV1:
    """读取 exact singleton 投影，不修改 writer 或证明生产准入。

    Args:
        connection: 中心 owner 已取得围栏与数据库身份的同一连接。
        request: 入口已完成严格三字节解析的 writer 请求。
    Returns:
        原十九列状态，摘要值恢复为字节。
    Raises:
        HostStoreOperationReadError: 请求、事务、选中行或投影形态不成立。
        sqlite3.Error: 原生读取失败，由 owner 分类。
    """
    if type(request) is not HostStoreWriterStateReadRequestV1:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    _ensure_read_snapshot(connection)
    rows = cast(list[tuple[HostStoreReadScalarV1, ...]], _tuple_cursor(connection).execute(_WRITER_SQL).fetchall())
    if len(rows) != 1:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    return HostStoreWriterStateReadResponseV1(_writer_record_from_sqlite(rows[0]))


_ENCODING_NAMES = {"UTF-8": "utf-8", "UTF-16le": "utf-16-le", "UTF-16be": "utf-16-be"}
_NativeEncoding = Literal["utf-8", "utf-16-le", "utf-16-be"]
_Parameters = tuple[str | int | float | None, ...]
_PhysicalRow = tuple[HostStoreReadScalarV1 | float, ...]
_Projection = TypeVar("_Projection", SessionReadRowV1, PendingTurnReadRowV1)
_TextColumn = tuple[str, int]
_SESSION_TEXT_COLUMNS: tuple[_TextColumn, ...] = (
    ("session_id", _OBSERVATION_ID_CAP),
    ("source", _OBSERVATION_SHORT_TEXT_CAP),
    ("state", _OBSERVATION_SHORT_TEXT_CAP),
    ("scene_name", _OBSERVATION_ID_CAP),
    ("created_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("last_activity_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("metadata_json", _OBSERVATION_LONG_TEXT_CAP),
)
_PENDING_TEXT_COLUMNS: tuple[_TextColumn, ...] = (
    ("pending_turn_id", _OBSERVATION_ID_CAP),
    ("session_id", _OBSERVATION_ID_CAP),
    ("scene_name", _OBSERVATION_ID_CAP),
    ("user_text", _OBSERVATION_LONG_TEXT_CAP),
    ("source_run_id", _OBSERVATION_ID_CAP),
    ("state", _OBSERVATION_SHORT_TEXT_CAP),
    ("metadata_json", _OBSERVATION_LONG_TEXT_CAP),
)
_PENDING_ORDER_TEXT_COLUMN = ("updated_at", _OBSERVATION_SHORT_TEXT_CAP)
_SESSION_VISIBLE = (
    "NOT (state COLLATE BINARY='clear_intent_absent_tombstone' AND source COLLATE BINARY='__system_clear_intent__')"
)
_SESSION_LIST_WHERE = (
    " FROM main.sessions WHERE " + _SESSION_VISIBLE
    + " AND (?1 IS NULL OR state COLLATE BINARY=?1)"
    " AND (?2 IS NULL OR source COLLATE BINARY=?2)"
    " AND (?3 IS NULL OR scene_name COLLATE BINARY=?3)"
)
_PENDING_LIST_WHERE = (
    " FROM main.pending_conversation_turns"
    " WHERE (?1 IS NULL OR session_id COLLATE BINARY=?1)"
    " AND (?2 IS NULL OR scene_name COLLATE BINARY=?2)"
    " AND (?3 IS NULL OR state COLLATE BINARY=?3)"
    " AND (?4=0 OR resumable=1)"
)
_SESSION_SORT_COLUMN = ("created_at", _OBSERVATION_SHORT_TEXT_CAP)
_LANE_COUNT_SQL = "SELECT COUNT(*) FROM main.permits WHERE lane COLLATE BINARY=?"
_LIMIT_LIST = f" LIMIT {_OBSERVATION_LIST_CAP + 1}"



@dataclass(frozen=True, slots=True)
class HostStoreConcurrencyLaneInventoryV1:
    """独占 owner 已解析的生效配置，不接受请求端赋予 cap。"""

    lanes: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        """验证真实配置 inventory 的大小、唯一 lane 和 cap。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: owner 配置形状不可解释。
        """
        _schema_require(type(self.lanes) is tuple and 1 <= len(self.lanes) <= _OBSERVATION_LIST_CAP)
        seen: set[str] = set()
        for item in self.lanes:
            _schema_require(type(item) is tuple and len(item) == 2)
            lane, cap = item
            _bounded_text(lane, _OBSERVATION_ID_CAP, identifier=True)
            _schema_require(lane not in seen and _in_range(cap, 1, _I64_MAX))
            seen.add(lane)


def _snapshot_encoding(connection: sqlite3.Connection) -> _NativeEncoding:
    """在 owner 的同一只读事务采样原库的编码。

    Args:
        connection: 持有围栏和数据库身份的同一连接。
    Returns:
        已确认的原生 TEXT 编码，无 fallback。
    Raises:
        HostStoreOperationReadError: 快照前提或编码形状不合法。
        sqlite3.Error: 原生查询故障，留给 owner。
    """
    _ensure_read_snapshot(connection)
    row = cast(_PhysicalRow | None, _tuple_cursor(connection).execute("PRAGMA main.encoding").fetchone())
    if row is None or len(row) != 1 or type(row[0]) is not str or row[0] not in _ENCODING_NAMES:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    return cast(_NativeEncoding, _ENCODING_NAMES[row[0]])


def _observed_text_selection(
    columns: tuple[_TextColumn, ...], encoding: _NativeEncoding, *, native_caps: dict[str, int] | None = None,
) -> str:
    """只投影每个原 TEXT 的类型、字节宽度和有界 BLOB。

    Args:
        columns: 代码内冻结的观察列和 UTF-8 cap。
        encoding: 同一快照已取得的原生库编码。
        native_caps: 存在独立物理 CHECK 的列的上界。
    Returns:
        不含用户输入标识的固定 SQL 片段。
    Raises:
        无。
    """
    fields: list[str] = []
    for column, cap in columns:
        storage = f"typeof({column})"
        is_text = f"{storage}='text'"
        raw = f"CAST({column} AS BLOB)"
        width = f"length({raw})"
        fields.extend((
            storage,
            f"CASE WHEN {is_text} THEN {width} END",
            f"CASE WHEN {_is_bounded_text_sql(column, cap, encoding, native_caps)} THEN {raw} END",
        ))
    return ", ".join(fields)


def _native_text_cap(
    column: str, cap: int, encoding: _NativeEncoding, native_caps: dict[str, int] | None,
) -> int:
    """结合 wire 宽度和已存在的独立物理列宽度。

    Args:
        column: 固定列名。
        cap: canonical UTF-8 宽度。
        encoding: 已知主库 encoding。
        native_caps: 存在独立物理 CHECK 的列上界。
    Returns:
        可被 SQLite 读取接口输出的最大 native 字节数。
    Raises:
        无。
    """
    if native_caps is not None and column in native_caps:
        return native_caps[column]
    return cap if encoding == "utf-8" else 2 * cap


def _is_bounded_text_sql(
    column: str, cap: int, encoding: _NativeEncoding, native_caps: dict[str, int] | None = None,
) -> str:
    """生成固定观察字段的 SQLite 原生 TEXT 宽度检查。

    Args:
        column: 代码中固定的物理标识列。
        cap: 规范 UTF-8 的边界。
        encoding: 同一读快照中取得的原生编码。
        native_caps: 存在独立物理 CHECK 的列上界。
    Returns:
        仅含冻结列名与原生大小约束的 SQL 条件。
    Raises:
        无。
    """
    native_cap = _native_text_cap(column, cap, encoding, native_caps)
    return f"typeof({column})='text' AND length(CAST({column} AS BLOB))<={native_cap}"


def _read_physical_texts(
    row: _PhysicalRow,
    columns: tuple[_TextColumn, ...],
    encoding: _NativeEncoding,
    *,
    nullable_indexes: frozenset[int],
    native_caps: dict[str, int] | None = None,
) -> tuple[str | None, ...]:
    """按原库 encoding 解码已隔离的 TEXT，重测 wire UTF-8。

    Args:
        row: SQL 给出的三列一组原物理 witness。
        columns: 按观察合同排列的物理列和 wire cap。
        encoding: 同一快照采样的原生库编码。
        nullable_indexes: 真正接受 SQL NULL 的字段位置。
        native_caps: 存在独立物理 CHECK 的列上界。
    Returns:
        只含保真文本和合法 null 的类型投影。
    Raises:
        HostStoreOperationReadError: 物理类型、native 长度、严格解码或 wire 大小漂移。
    """
    _schema_require(type(row) is tuple and len(row) == 3 * len(columns))
    values: list[str | None] = []
    for index, (column, cap) in enumerate(columns):
        start = 3 * index
        storage, width, raw = row[start:start + 3]
        if index in nullable_indexes and type(storage) is str and storage == "null" and width is None and raw is None:
            values.append(None)
            continue
        native_cap = _native_text_cap(column, cap, encoding, native_caps)
        if (
            type(storage) is not str or storage != "text" or type(width) is not int
            or type(raw) is not bytes or not 0 <= width <= native_cap or width != len(raw)
        ):
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        try:
            value = raw.decode(encoding)
        except UnicodeDecodeError:
            raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
        values.append(_bounded_text(value, cap, allow_empty=True))
    return tuple(values)


def _session_row(row: _PhysicalRow, encoding: _NativeEncoding) -> SessionReadRowV1:
    """解释精确七列普通 Session 事实。

    Args:
        row: 仅包含按计划组织的物理列。
        encoding: 同一只读快照库编码。
    Returns:
        经过严格物理校验的 Session 观察记录。
    Raises:
        HostStoreOperationReadError: 物理行、列或交付 JSON 不成立。
    """
    session_id, source, state, scene, created, activity, metadata = cast(
        tuple[str, str, str, str | None, str, str, str],
        _read_physical_texts(row, _SESSION_TEXT_COLUMNS, encoding, nullable_indexes=frozenset({3})),
    )
    return SessionReadRowV1(session_id, source, state, scene, created, activity, _read_delivery_metadata(metadata))


def _pending_row(row: _PhysicalRow, encoding: _NativeEncoding, *, ordered: bool) -> PendingTurnReadRowV1:
    """解释待办普通观察，规范检查辅助排序日期并丢弃它。

    Args:
        row: 原摘要列，列表额外含辅助日期。
        encoding: 同一只读快照库编码。
        ordered: 本次是否为带 updated_at 校验的物理列表。
    Returns:
        原八字段普通待办摘要。
    Raises:
        HostStoreOperationReadError: 物理投影、resumable、时间或交付 JSON 错误。
    """
    columns = (*_PENDING_TEXT_COLUMNS, _PENDING_ORDER_TEXT_COLUMN) if ordered else _PENDING_TEXT_COLUMNS
    values = _read_physical_texts(row[:-1], columns, encoding, nullable_indexes=frozenset())
    resumable = row[-1]
    _schema_require(type(resumable) is int and resumable in (0, 1))
    pending_id, session_id, scene, text, source, state, metadata = cast(
        tuple[str, str, str, str, str, str, str], values[:len(_PENDING_TEXT_COLUMNS)],
    )
    if ordered:
        _validate_observation_time(values[-1])
    return PendingTurnReadRowV1(pending_id, session_id, scene, text, source, bool(resumable), state, _read_delivery_metadata(metadata))


def _selected_one(cursor: sqlite3.Cursor) -> _PhysicalRow | None:
    """读取 LIMIT 2 下的本应可唯一匹配的选中行。

    Args:
        cursor: 当前事务的固定精确查询游标。
    Returns:
        选中物理行，或真正未选中时的 null。
    Raises:
        HostStoreOperationReadError: 命中多条原行。
        sqlite3.Error: 原生读取失败，留给 owner。
    """
    rows = cast(list[_PhysicalRow], cursor.fetchall())
    _schema_require(len(rows) < 2)
    return rows[0] if rows else None


def _selected_list_count(connection: sqlite3.Connection, fixed_from: str, parameters: _Parameters) -> int:
    """在同一快照用仅计数的有界查询先测规范 array 头。

    Args:
        connection: 真实同一只读事务。
        fixed_from: 代码冻结的表及条件片段。
        parameters: 已验过滤条件。
    Returns:
        同下面单行消费查询的精确 count。
    Raises:
        HostStoreOperationReadError: 计数漂移或合法结果集合越界。
        sqlite3.Error: 原生查询失败传给 owner。
    """
    sql = "SELECT COUNT(*) FROM (SELECT 1" + fixed_from + _LIMIT_LIST + ")"
    return _observed_count(_tuple_cursor(connection).execute(sql, parameters), maximum=_OBSERVATION_LIST_CAP)


def _observed_count(cursor: sqlite3.Cursor, *, maximum: int) -> int:
    """取得唯一精确 SQLite count，检查相应资源限制。

    Args:
        cursor: 固定 COUNT 查询。
        maximum: 此读操作允许的最大 count。
    Returns:
        捕获到的原非负整数。
    Raises:
        HostStoreOperationReadError: count 物理形状漂移或资源边界溢出。
        sqlite3.Error: 原生读取失败传给 owner。
    """
    row = cast(_PhysicalRow | None, cursor.fetchone())
    if row is None or len(row) != 1 or type(row[0]) is not int or not 0 <= row[0] <= _I64_MAX:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    if row[0] > maximum:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    return row[0]


def _list_key_cursor(
    connection: sqlite3.Connection,
    fixed_from: str,
    parameters: _Parameters,
    primary: _TextColumn,
    order_by_time: _TextColumn,
    encoding: _NativeEncoding,
) -> sqlite3.Cursor:
    """以 SQLite 原生 BINARY 排序有界主键且只向 sorter 提供窄列。

    Args:
        connection: 同一 owner 的 SQLite 只读事务。
        fixed_from: 代码冻结的实体表和筛选条件。
        parameters: 经验证的绑定值。
        primary: 原实体真实主键的物理列及其字节边界。
        order_by_time: 已冻结的排序时间列及其字节边界。
        encoding: 当前库已验证的原生编码。
    Returns:
        只返回原主键 witness 的排序游标。
    Raises:
        sqlite3.Error: 原生筛选或排序失败，传给 owner。
    """
    key, key_cap = primary
    order_time, time_cap = order_by_time
    key_guard = _is_bounded_text_sql(key, key_cap, encoding)
    time_guard = _is_bounded_text_sql(order_time, time_cap, encoding)
    # 两个 CASE 保持 BINARY TEXT 比较。非法过宽值进入后续选中行校验且不会成为大排序键。
    order = (
        f" ORDER BY (CASE WHEN {time_guard} THEN {order_time} END) COLLATE BINARY DESC,"
        f" (CASE WHEN {key_guard} THEN {key} END) COLLATE BINARY ASC"
    )
    sql = "SELECT " + _observed_text_selection((primary,), encoding) + fixed_from + order + _LIMIT_LIST
    return _tuple_cursor(connection).execute(sql, parameters)


def _list_observation_rows(
    keys: sqlite3.Cursor,
    rows: sqlite3.Cursor,
    primary: _TextColumn,
    row_sql: str,
    encoding: _NativeEncoding,
    project: Callable[[_PhysicalRow, _NativeEncoding], _Projection],
) -> Iterator[_Projection]:
    """按先前锁定快照内的主键顺序读出每一个有界完整投影。

    Args:
        keys: 同一只读快照中只含主键有界 witness 的排序游标。
        rows: 同一快照内只运行固定原主键等值查找的游标。
        primary: 实体真实主键的物理列及其 byte cap。
        row_sql: 代码冻结的原表主键参数化查询。
        encoding: 同一快照已验证的原生编码。
        project: 实体固定的物理行校验与 DTO 构造。
    Yields:
        每次一个完整观察行，已释放该行的原物理字节。
    Raises:
        HostStoreOperationReadError: 选中主键或其精确行的形状不成立。
        sqlite3.Error: 原生读取失败由 owner 分类。
    """
    for witness in keys:
        (key,) = _read_physical_texts(
            cast(_PhysicalRow, witness), (primary,), encoding, nullable_indexes=frozenset(),
        )
        _bounded_text(key, primary[1], identifier=True)
        row = _selected_one(rows.execute(row_sql, (key,)))
        if row is None:
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        observation = project(row, encoding)
        del row
        yield observation
        del observation


def _read_session_v1(connection: sqlite3.Connection, request: HostStoreSessionReadRequestV1) -> bytes:
    """从原 sessions 读取可见普通记录并编码完整有界结果。

    Args:
        connection: 具备真实 owner 资格的同一只读事务连接。
        request: 精确原 session_id。
    Returns:
        已验证的规范 SESSION_RECORD 或 null。
    Raises:
        HostStoreOperationReadError: 请求、快照、行形状或资源约束失败。
        sqlite3.Error: 原生 SQLite 故障传给 owner。
    """
    encode_host_store_session_read_request_v1(request)
    encoding = _snapshot_encoding(connection)
    columns = _observed_text_selection(_SESSION_TEXT_COLUMNS, encoding)
    sql = f"SELECT {columns} FROM main.sessions WHERE session_id COLLATE BINARY=? AND {_SESSION_VISIBLE} LIMIT 2"
    row = _selected_one(_tuple_cursor(connection).execute(sql, (request.session_id,)))
    return encode_host_store_session_read_response_v1(
        HostStoreSessionReadResponseV1(None if row is None else _session_row(row, encoding)),
    )


def _list_sessions_v1(connection: sqlite3.Connection, request: HostStoreSessionListRequestV1) -> bytes:
    """读取原 Session 过滤列表并按 native BINARY 顺序单行编码。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 三个独立可为空筛选条件。
    Returns:
        全部已选的完整规范列表。
    Raises:
        HostStoreOperationReadError: 请求、快照、物理状态或资源限制不成立。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_session_list_request_v1(request)
    encoding = _snapshot_encoding(connection)
    parameters = (request.state, request.source, request.scene_name)
    count = _selected_list_count(connection, _SESSION_LIST_WHERE, parameters)
    primary = _SESSION_TEXT_COLUMNS[0]
    columns = _observed_text_selection(_SESSION_TEXT_COLUMNS, encoding)
    row_sql = f"SELECT {columns} FROM main.sessions WHERE session_id COLLATE BINARY=? LIMIT 2"
    with (
        closing(_list_key_cursor(connection, _SESSION_LIST_WHERE, parameters, primary, _SESSION_SORT_COLUMN, encoding)) as keys,
        closing(_tuple_cursor(connection)) as rows,
    ):
        selected = _list_observation_rows(keys, rows, primary, row_sql, encoding, _session_row)
        return _pack_session_list_v1(selected, count)


def _lane_row(connection: sqlite3.Connection, lane: str, cap: int) -> LaneReadRowV1:
    """查一个允许 lane 的真实 permit 数量，保留独立 cap。

    Args:
        connection: 已建立的同一快照。
        lane: 精确 lane。
        cap: 真实配置值或未知 lane 的 0。
    Returns:
        仅三项允许的普通观察标量。
    Raises:
        HostStoreOperationReadError: SQLite count 形态非法。
        sqlite3.Error: 原生故障传给 owner。
    """
    cursor = _tuple_cursor(connection).execute(_LANE_COUNT_SQL, (lane,))
    return LaneReadRowV1(lane, cap, _observed_count(cursor, maximum=_I64_MAX))


def _read_concurrency_v1(
    connection: sqlite3.Connection,
    request: HostStoreConcurrencyReadRequestV1,
    inventory: HostStoreConcurrencyLaneInventoryV1,
) -> bytes:
    """按真实生效配置读取指定或全部 lane，含零持有项。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 已验证的 ONE 或 ALL 选择。
        inventory: owner 的真实已解析配置投影。
    Returns:
        已验证规范 lane 列表。
    Raises:
        HostStoreOperationReadError: 请求、快照、inventory 或物理计数不成立。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_concurrency_read_request_v1(request)
    _schema_require(type(inventory) is HostStoreConcurrencyLaneInventoryV1)
    _ensure_read_snapshot(connection)
    configured = dict(inventory.lanes)
    if type(request) is HostStoreOneLaneRequestV1:
        cap = configured.get(request.lane, 0)
        result = HostStoreConcurrencyReadResponseV1("ONE_LANE", (_lane_row(connection, request.lane, cap),))
    else:
        ordered = sorted(configured, key=str.encode)
        result = HostStoreConcurrencyReadResponseV1(
            "ALL_LANES", tuple(_lane_row(connection, lane, configured[lane]) for lane in ordered),
        )
    return encode_host_store_concurrency_read_response_v1(result)


def _read_pending_turn_v1(connection: sqlite3.Connection, request: HostStorePendingTurnReadRequestV1) -> bytes:
    """读取原单行待办普通摘要。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 精确待办 ID 或 session-scene 唯一键。
    Returns:
        规范待办普通摘要或真实 null。
    Raises:
        HostStoreOperationReadError: 请求、快照、选中行或资源约束错误。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_pending_turn_read_request_v1(request)
    encoding = _snapshot_encoding(connection)
    columns = _observed_text_selection(_PENDING_TEXT_COLUMNS, encoding)
    parameters: _Parameters
    if type(request) is HostStorePendingTurnIdRequestV1:
        predicate = "pending_turn_id COLLATE BINARY=?"
        parameters = (request.pending_turn_id,)
    else:
        predicate = "session_id COLLATE BINARY=? AND scene_name COLLATE BINARY=?"
        matched = cast(HostStorePendingSessionSceneRequestV1, request)
        parameters = (matched.session_id, matched.scene_name)
    sql = f"SELECT {columns}, resumable FROM main.pending_conversation_turns WHERE {predicate} LIMIT 2"
    row = _selected_one(_tuple_cursor(connection).execute(sql, parameters))
    return encode_host_store_pending_turn_read_response_v1(
        HostStorePendingTurnReadResponseV1(None if row is None else _pending_row(row, encoding, ordered=False)),
    )


def _list_pending_turns_v1(connection: sqlite3.Connection, request: HostStorePendingTurnListRequestV1) -> bytes:
    """读取待办筛选摘要并保持 native BINARY 顺序。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 待办筛选值及精确 resumable 开关。
    Returns:
        未截断的完整规范待办列表。
    Raises:
        HostStoreOperationReadError: 请求、快照、选中行或包络错误。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_pending_turn_list_request_v1(request)
    encoding = _snapshot_encoding(connection)
    parameters = (request.session_id, request.scene_name, request.state, int(request.resumable_only))
    count = _selected_list_count(connection, _PENDING_LIST_WHERE, parameters)
    primary = _PENDING_TEXT_COLUMNS[0]
    columns = _observed_text_selection((*_PENDING_TEXT_COLUMNS, _PENDING_ORDER_TEXT_COLUMN), encoding)
    row_sql = (
        f"SELECT {columns}, resumable FROM main.pending_conversation_turns"
        " WHERE pending_turn_id COLLATE BINARY=? LIMIT 2"
    )
    with (
        closing(_list_key_cursor(connection, _PENDING_LIST_WHERE, parameters, primary, _PENDING_ORDER_TEXT_COLUMN, encoding)) as keys,
        closing(_tuple_cursor(connection)) as rows,
    ):
        selected = _list_observation_rows(keys, rows, primary, row_sql, encoding, partial(_pending_row, ordered=True))
        return _pack_pending_turn_list_v1(selected, count)


_RUN_KEY = ("r.run_id", _OBSERVATION_ID_CAP)
_RUN_TIME = ("r.created_at", _OBSERVATION_SHORT_TEXT_CAP)
_RUN_CANCEL_ID = "r.first_cancel_request_id"
_RUN_TEXT_COLUMNS: tuple[_TextColumn, ...] = (
    _RUN_KEY, ("r.session_id", _OBSERVATION_ID_CAP), ("r.service_type", _OBSERVATION_ID_CAP),
    ("r.scene_name", _OBSERVATION_ID_CAP), ("r.state", _OBSERVATION_SHORT_TEXT_CAP), _RUN_TIME,
    ("r.started_at", _OBSERVATION_SHORT_TEXT_CAP), ("r.completed_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("r.error_summary", _RUN_ERROR_CAP), ("r.cancel_requested_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("r.cancel_requested_reason", _OBSERVATION_SHORT_TEXT_CAP), (_RUN_CANCEL_ID, _RUN_CANCEL_ID_CAP),
    ("r.cancel_request_lineage", _OBSERVATION_SHORT_TEXT_CAP), ("r.cancel_reason", _OBSERVATION_SHORT_TEXT_CAP),
    ("r.owner_boot_id", _OBSERVATION_ID_CAP), ("r.metadata_json", _OBSERVATION_LONG_TEXT_CAP),
    ("r.run_visibility", _OBSERVATION_SHORT_TEXT_CAP),
)
_RUN_NULLABLE_TEXT = frozenset({1, 3, 6, 7, 8, 9, 10, 11, 13, 14})
_RUN_NATIVE_TEXT_CAPS = {_RUN_CANCEL_ID: _RUN_CANCEL_ID_CAP}
_RUN_VISIBLE = "r.run_visibility IS NOT 'PREPARATION' COLLATE BINARY"
_RUN_FROM = " FROM main.runs AS r WHERE "
_RUN_PRIMARY_KEY = "r.run_id COLLATE BINARY=?"
_RUN_ACTIVE_FILTER = "r.state COLLATE BINARY IN (" + ",".join(f"'{state}'" for state in _RUN_ACTIVE_STATES) + ")"
_RUN_OWNER_FILTER = (
    "r.owner_pid=? AND (r.owner_process_start_time IS NULL OR ? IS NULL OR r.owner_process_start_time=?)"
    " AND (r.owner_boot_id IS NULL OR ? IS NULL OR r.owner_boot_id COLLATE BINARY=?)"
)
_RUN_NUMBER_FIELDS = (
    ", typeof(r.owner_pid), r.owner_pid, typeof(r.owner_process_start_time), r.owner_process_start_time,"
    " typeof(r.row_version), r.row_version"
)


@dataclass(frozen=True, slots=True)
class _RunPhysicalRecordV1:
    """原主库的公开十九列及仅 broker 可见的原始分类。"""

    record: RunRecordV1
    visibility: HostStoreRunVisibilityV1


def _run_physical_record(row: _PhysicalRow, encoding: _NativeEncoding) -> _RunPhysicalRecordV1:
    """从有界 SQLite 原值验证私有三态并构造完整运行记录。

    Args:
        row: 按固定原始列顺序选中的有界物理投影。
        encoding: 同一 snapshot 已验主库 encoding。
    Returns:
        内含公开十九列和独立三态的物理记录。
    Raises:
        HostStoreOperationReadError: 原列数、存储类别或可见性前像漂移。
    """
    _schema_require(len(row) == len(_RUN_TEXT_COLUMNS) * 3 + 6)
    values = _read_physical_texts(
        row[:-6], _RUN_TEXT_COLUMNS, encoding, nullable_indexes=_RUN_NULLABLE_TEXT, native_caps=_RUN_NATIVE_TEXT_CAPS,
    )
    pid_type, pid, start_type, start, version_type, version = row[-6:]
    _schema_require(type(pid_type) is str and pid_type == "integer" and type(pid) is int)
    _schema_require(type(version_type) is str and version_type == "integer" and type(version) is int)
    _schema_require(
        type(start_type) is str and ((start_type == "null" and start is None) or (start_type == "real" and type(start) is float)),
    )
    start_bytes = pack(">d", cast(float, start)) if start is not None else None
    visibility = values[16]
    _schema_require(visibility in ("ORDINARY", "PREPARATION", "OUTCOME_VISIBLE"))
    record = RunRecordV1(
        cast(str, values[0]), values[1], cast(str, values[2]), values[3], cast(str, values[4]), cast(str, values[5]),
        values[6], values[7], values[8], values[9], values[10], values[11], cast(str, values[12]), values[13],
        cast(int, pid), start_bytes, values[14], cast(str, values[15]), cast(int, version),
    )
    if visibility == "PREPARATION":
        _schema_require(record.state == "created" and record.row_version == 0)
    if visibility == "OUTCOME_VISIBLE":
        _schema_require(record.state != "created" and record.row_version > 0)
    _schema_require(record.state != _RUN_PENDING or visibility == "OUTCOME_VISIBLE")
    return _RunPhysicalRecordV1(record, cast(HostStoreRunVisibilityV1, visibility))


def _run_sort_cursor(
    connection: sqlite3.Connection, predicates: str, parameters: _Parameters, encoding: _NativeEncoding,
) -> sqlite3.Cursor:
    """以数据库原生 BINARY 对两个受限字面键排序。

    Args:
        connection: 同一已钉住的只读快照。
        predicates: 代码内固定的候选筛选。
        parameters: 已验证的绑定值。
        encoding: 原主库 encoding。
    Returns:
        只输出 bounded key/time BLOB 的游标。
    Raises:
        sqlite3.Error: 原生读取失败交给 owner。
    """
    key_column, key_cap = _RUN_KEY
    time_column, time_cap = _RUN_TIME
    key_guard = _is_bounded_text_sql(key_column, key_cap, encoding)
    time_guard = _is_bounded_text_sql(time_column, time_cap, encoding)
    sql = (
        f"SELECT CASE WHEN {key_guard} THEN CAST({key_column} AS BLOB) END, "
        f"CASE WHEN {time_guard} THEN CAST({time_column} AS BLOB) END" + _RUN_FROM + predicates
        + f" ORDER BY CASE WHEN {time_guard} THEN {time_column} END COLLATE BINARY DESC, "
        f"CASE WHEN {key_guard} THEN {key_column} END COLLATE BINARY ASC"
    )
    return _tuple_cursor(connection).execute(sql, parameters)


def _decode_run_sort_keys(witness: _PhysicalRow, encoding: _NativeEncoding) -> tuple[str, str]:
    """解出窄排序脉络，损坏的键不被误判为缺失。

    Args:
        witness: 固定 SQLite 窄排序游标的两个 BLOB。
        encoding: 原主库 encoding。
    Returns:
        精确 run_id 和排序时间文本。
    Raises:
        HostStoreOperationReadError: SQL guard sentinel 或真实文本漂移。
    """
    _schema_require(type(witness) is tuple and len(witness) == 2)
    key, order_time = witness
    if type(key) is not bytes or type(order_time) is not bytes:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    try:
        key_text = key.decode(encoding)
        time_text = order_time.decode(encoding)
    except UnicodeDecodeError:
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
    _bounded_text(key_text, _OBSERVATION_ID_CAP, identifier=True)
    _validate_observation_time(time_text)
    return key_text, time_text


def _run_lookup_sql(predicates: str, encoding: _NativeEncoding) -> str:
    """生成无排序、定值且被原 PK 索引约束的物理投影。

    Args:
        predicates: 与 count 和 key sort 相同的固定列条件。
        encoding: 原主库 encoding。
    Returns:
        精确一主键的参数化 SQL。
    Raises:
        无。列名与 c07 catalog 固定。
    """
    selection = _observed_text_selection(_RUN_TEXT_COLUMNS, encoding, native_caps=_RUN_NATIVE_TEXT_CAPS)
    return (
        "SELECT " + selection + _RUN_NUMBER_FIELDS
        + " FROM main.runs AS r INDEXED BY sqlite_autoindex_runs_1 WHERE " + _RUN_PRIMARY_KEY
        + " AND " + predicates + " LIMIT 2"
    )


def _selected_run_rows(
    keys: sqlite3.Cursor, rows: sqlite3.Cursor, row_sql: str, parameters: _Parameters, encoding: _NativeEncoding,
    owner: OwnerIdentity | None,
) -> Iterator[RunRecordV1]:
    """在同一物理快照按真实排序键逐行补齐公开数据。

    Args:
        keys: 只持有顺序和两个短原生键的真实游标。
        rows: 同一连接专门的 PK 游标。
        row_sql: 子查询使用的固定 SQL。
        parameters: 固定选择谓词的绑定值。
        encoding: 同一连接读出的主库 encoding。
        owner: ACTIVE_FOR_OWNER 的真实条件，其余操作为 None。
    Yields:
        一条完整公开行，移除私有可见性。
    Raises:
        HostStoreOperationReadError: 主键、读取或 owner 形状漂移。
        sqlite3.Error: 原生失败交中央 owner。
    """
    for item in keys:
        key, order_time = _decode_run_sort_keys(cast(_PhysicalRow, item), encoding)
        physical = _selected_one(rows.execute(row_sql, (key, *parameters)))
        if physical is None:
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        observed = _run_physical_record(physical, encoding)
        row = observed.record
        _schema_require(observed.visibility != "PREPARATION" and (row.run_id, row.created_at) == (key, order_time))
        if owner is not None:
            actual = OwnerIdentity(
                pid=row.owner_pid, process_start_time=_run_start_value(row.owner_process_start_time, "SCHEMA_DRIFT"),
                boot_id=row.owner_boot_id,
            )
            _schema_require(actual.matches(owner))
        del physical, observed
        yield row
        del row


def _pack_run_read_snapshot(
    connection: sqlite3.Connection, predicates: str, parameters: _Parameters,
    *, maximum: int, owner: OwnerIdentity | None = None,
) -> bytes:
    """共同 owner 读取原 writer，随后在同快照观察 runs。

    Args:
        connection: 已由唯一 owner 持有的同一个只读事务。
        predicates: 仅由闭合 operation 选择的检索条件。
        parameters: 有界的已验绑定。
        maximum: 当前操作允许的最大条数。
        owner: 需要逐行原语义复核的 owner 条件。
    Returns:
        未截断的完整规范回复。
    Raises:
        HostStoreOperationReadError: 观测差异、物理值或数量/容量不符。
        sqlite3.Error: 原生查询失败。
    """
    writer = _read_writer_state_v1(connection, HostStoreWriterStateReadRequestV1()).writer
    encoding = _snapshot_encoding(connection)
    if maximum == 1:
        count_sql = "SELECT COUNT(*) FROM (SELECT 1" + _RUN_FROM + predicates + " LIMIT 2)"
        with closing(_tuple_cursor(connection).execute(count_sql, parameters)) as count_cursor:
            count = _observed_count(count_cursor, maximum=2)
        _schema_require(count <= maximum)
    else:
        count = _selected_list_count(connection, _RUN_FROM + predicates, parameters)
    row_sql = _run_lookup_sql(predicates, encoding)
    with closing(_run_sort_cursor(connection, predicates, parameters, encoding)) as keys:
        with closing(_tuple_cursor(connection)) as payload:
            rows = _selected_run_rows(keys, payload, row_sql, parameters, encoding, owner)
            return _pack_run_observation_v1(
                rows, count, writer.writer_epoch, writer.receipt_chain_head_sha256, maximum=maximum,
            )


def _read_run_v1(connection: sqlite3.Connection, request: HostStoreRunReadRequestV1) -> bytes:
    """在现有 SQLite 只读快照中查 exact 普通可见运行。

    Args:
        connection: 已由中央 owner 持有的代际和数据库范围。
        request: 唯一 EXACT_ID 请求。
    Returns:
        公共单行结果及真实观察。
    Raises:
        HostStoreOperationReadError: 请求、读取或响应合同失配。
        sqlite3.Error: 原生读失败交给 owner。
    """
    encode_host_store_run_read_request_v1(request)
    return _pack_run_read_snapshot(connection, _RUN_VISIBLE + " AND " + _RUN_PRIMARY_KEY, (request.run_id,), maximum=1)


def _list_runs_v1(connection: sqlite3.Connection, request: HostStoreRunListRequestV1) -> bytes:
    """在现有快照中完整读取闭合的三个普通 RUN 列表。

    Args:
        connection: 同一个受限 SQLite 只读事务。
        request: 已解析的 FILTERED、ACTIVE 或 ACTIVE_FOR_OWNER。
    Returns:
        原生顺序的公共记录、根和 writer 头。
    Raises:
        HostStoreOperationReadError: 请求、物理行、owner 或容量漂移。
        sqlite3.Error: 原生错误保留给中央 owner。
    """
    encode_host_store_run_list_request_v1(request)
    filters = [_RUN_VISIBLE]
    bindings: _Parameters = ()
    owner: OwnerIdentity | None = None
    if isinstance(request, HostStoreRunListFilteredRequestV1):
        filters_and_values = (
            ("r.session_id COLLATE BINARY=?", request.session_id),
            ("r.state COLLATE BINARY=?", request.state),
            ("r.service_type COLLATE BINARY=?", request.service_type),
        )
        for condition, value in filters_and_values:
            if value is not None:
                filters.append(condition)
                bindings = (*bindings, value)
    else:
        filters.append(_RUN_ACTIVE_FILTER)
        if isinstance(request, HostStoreRunListActiveForOwnerRequestV1):
            start = _run_start_value(request.owner_start, "INVALID_REQUEST")
            owner = OwnerIdentity(pid=request.owner_pid, process_start_time=start, boot_id=request.owner_boot)
            filters.append(_RUN_OWNER_FILTER)
            bindings = (request.owner_pid, start, start, request.owner_boot, request.owner_boot)
    return _pack_run_read_snapshot(connection, " AND ".join(filters), bindings, maximum=_OBSERVATION_LIST_CAP, owner=owner)


_CUTOVER_SOCKET_INVALID = "HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID"
_CUTOVER_SOCKET_MIN_FD = 3


class _CutoverPrivateSocketPlatformError(RuntimeError):
    """表示当前父端无法建立合规的唯一私有 socketpair。"""

    def __init__(self) -> None:
        """建立不包含底层路径或 FD 的固定错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(_CUTOVER_SOCKET_INVALID)


def _close_cutover_endpoint(endpoint: socket.socket) -> None:
    """关闭父端尚持有的描述符并使系统错误保持固定分类。

    Args:
        endpoint: 仅属于本次 pair 的端点。
    Returns:
        无。
    Raises:
        _CutoverPrivateSocketPlatformError: 底层关闭失败。
    """
    try:
        if endpoint.fileno() >= 0:
            endpoint.close()
    except OSError:
        raise _CutoverPrivateSocketPlatformError() from None


@contextmanager
def _open_cutover_private_socket_pair_v1() -> Iterator[tuple[socket.socket, socket.socket]]:
    """创建并核对父进程持有的私有顺序包通道。

    Args:
        无。
    Yields:
        依次为归属本次上下文的 server 和待子进程继承的端点。
    Raises:
        _CutoverPrivateSocketPlatformError: 平台、创建、核查或清理不成立。
    """
    platform_name = sys.platform
    if platform_name not in ("linux", "darwin"):
        raise _CutoverPrivateSocketPlatformError()
    with ExitStack() as owned:
        try:
            # 在实际选定 POSIX 平台后加载，缺少原生能力时直接拒绝。
            import fcntl

            kind = socket.SOCK_SEQPACKET
            create_kind: int = kind
            if platform_name == "linux":
                # 该原生常量在 Darwin 的 socket 模块中不存在。
                atomic_cloexec = getattr(socket, "SOCK_CLOEXEC", None)
                if not isinstance(atomic_cloexec, int) or atomic_cloexec <= 0:
                    raise _CutoverPrivateSocketPlatformError()
                create_kind |= atomic_cloexec
            server, child = socket.socketpair(socket.AF_UNIX, create_kind, 0)
            owned.callback(_close_cutover_endpoint, server)
            owned.callback(_close_cutover_endpoint, child)

            if server.fileno() == child.fileno():
                raise _CutoverPrivateSocketPlatformError()
            for endpoint in (server, child):
                fd = endpoint.fileno()
                if fd < _CUTOVER_SOCKET_MIN_FD:
                    raise _CutoverPrivateSocketPlatformError()
                if platform_name == "darwin":
                    original = fcntl.fcntl(fd, fcntl.F_GETFD)
                    fcntl.fcntl(fd, fcntl.F_SETFD, original | fcntl.FD_CLOEXEC)
                flags = fcntl.fcntl(fd, fcntl.F_GETFD)
                # getsockname 根据内核原 sockaddr family 生成 Python 值。
                name = endpoint.getsockname()
                if (
                    not ((type(name) is str and name == "") or (type(name) is bytes and name == b""))
                    or endpoint.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != kind
                    or not flags & fcntl.FD_CLOEXEC
                ):
                    raise _CutoverPrivateSocketPlatformError()
        except (AttributeError, ImportError, OSError):
            raise _CutoverPrivateSocketPlatformError() from None
        yield server, child


@dataclass(frozen=True, slots=True)
class _MatchedRunCancelReceiptV1:
    """只包含已比对的字节材料，实际 live/SEALED 来源须由 owner 验证。"""

    result: HostStoreRunCancelFirstResultV1
    expected_operation_member: bytes
    receipt_ordinal: int
    receipt_sha256: str


def _match_run_cancel_original_receipt_v1(
    original: _RunCancelOriginalRequiredV1, raw: bytes, build_sha256: bytes,
) -> _MatchedRunCancelReceiptV1:
    """比对原回执结构与完整首办语义，不接触实际 SQLite 或归档来源。

    Args:
        original: 同 key 的当前普通原行和原申请。
        raw: 从待独立验证来源取得的 exact 原 wrapper bytes。
        build_sha256: 原请求附录待比对的 build 字节，不授予权限。
    Returns:
        原前后像及预期 kind3 成员，供 owner 比对实际索引。
    Raises:
        HostStoreRunCancelIdentityError: 结构、原行、业务或请求身份不合。
    """
    failure = "RUN_CANCEL_FIRST_REQUEST_IDENTITY_INVALID"
    if type(original) is not _RunCancelOriginalRequiredV1:
        raise HostStoreRunCancelIdentityError(failure)
    request, current = original.request, original.current
    serializer = HostStoreReceiptArchiveSerializerV1
    try:
        if _classify_sessionless_run_cancel_v1(request, current, original.visibility) != original:
            raise HostStoreRunCancelIdentityError(failure)
        receipt = serializer.decode_receipt(raw)
        fields = receipt.body.fields
        result_bytes = fields[_ReceiptKey.CANONICAL_RESULT_BYTES]
        clock = fields[_ReceiptKey.COMMITTED_AT_UTC_US]
        ordinal = fields[_ReceiptKey.RECEIPT_ORDINAL]
        if type(result_bytes) is not bytes or type(clock) is not int or type(ordinal) is not int:
            raise HostStoreRunCancelIdentityError(failure)
        result = decode_host_store_run_cancel_first_result_v1(result_bytes)
        origin = _classify_sessionless_run_cancel_v1(request, result.before, "ORDINARY")
        if not isinstance(origin, _RunCancelFirstCandidateV1):
            raise HostStoreRunCancelIdentityError(failure)
        plan = _plan_run_cancel_first_v1(origin, clock, build_sha256)
        post = result.after
        expected = {
            _ReceiptKey.OPERATION_ID: _RUN_CANCEL_OPERATION,
            _ReceiptKey.OPERATION_VERSION: 1,
            _ReceiptKey.OPERATION_CLASS: "MUTATION",
            _ReceiptKey.RESULT_CODE: "APPLIED",
            _ReceiptKey.CANONICAL_REQUEST_BYTES: plan.canonical_request_bytes,
            _ReceiptKey.REQUEST_SHA256: plan.request_sha256,
            _ReceiptKey.SEMANTIC_KEY_SHA256: plan.semantic_key_sha256,
            _ReceiptKey.RESULT_SHA256: plan.result_sha256,
            _ReceiptKey.PRE_BUSINESS_ROOT_SHA256: plan.pre_business_root_sha256,
            _ReceiptKey.POST_BUSINESS_ROOT_SHA256: plan.post_business_root_sha256,
            _ReceiptKey.RUN_CANCEL_RUN_ID: request.run_id,
            _ReceiptKey.RUN_CANCEL_REQUEST_ID: request.request_id,
            _ReceiptKey.RUN_CANCEL_FIRST_REQUEST_ID: request.request_id,
            _ReceiptKey.RUN_CANCEL_ROW_VERSION_AFTER: post.row_version,
        }
        if (
            any(fields[key] != value for key, value in expected.items())
            or result_bytes != plan.canonical_result_bytes
            or current.first_cancel_request_id != post.first_cancel_request_id
            or current.cancel_requested_reason != post.cancel_requested_reason
            or current.cancel_requested_at != post.cancel_requested_at
            or current.row_version < post.row_version
            or (current.row_version == post.row_version and current != post)
        ):
            raise HostStoreRunCancelIdentityError(failure)
        member = serializer.index_members(receipt).operation
        if member is None:
            raise HostStoreRunCancelIdentityError(failure)
        return _MatchedRunCancelReceiptV1(result, member, ordinal, receipt.receipt_sha256)
    except (HostStoreOperationReadError, HostStoreOperationReceiptSchemaError, HostStoreRunCancelIdentityError):
        raise HostStoreRunCancelIdentityError(failure) from None


_ZERO_WRITER_BOOT = bytes(16)
_NS_PER_US = 1000
_CLOCK_UNPROVEN = "HOST_STORE_WRITER_CLOCK_UNPROVEN"
_CLOCK_CONTINUITY_INVALID = "HOST_STORE_WRITER_CLOCK_CONTINUITY_INVALID"
_WriterClockCode = Literal["HOST_STORE_WRITER_CLOCK_UNPROVEN", "HOST_STORE_WRITER_CLOCK_CONTINUITY_INVALID"]


class HostStoreWriterClockError(RuntimeError):
    """只公开时钟样本或连续性失效的固定分类。"""

    def __init__(self, code: _WriterClockCode) -> None:
        """保存无原值的固定诊断。

        Args:
            code: 当前时钟边界的闭合失败值。
        Returns:
            无。
        Raises:
            无。
        """
        self.code = code
        super().__init__(code)


def _valid_writer_boot_id(boot: bytes) -> bool:
    """校验非零内核启动 UUID 的原字节形状。

    Args:
        boot: 当前或历史启动 UUID。
    Returns:
        精确 bytes、16字节且非零时为真。
    Raises:
        无。
    """
    return type(boot) is bytes and len(boot) == len(_ZERO_WRITER_BOOT) and boot != _ZERO_WRITER_BOOT


@dataclass(frozen=True, slots=True)
class HostStoreClockSampleV1:
    """同一内核坐标中的只读时钟事实。"""

    boot_id: bytes
    utc_us: int
    monotonic_us: int

    def __post_init__(self) -> None:
        """确保有效的样本类型与原 UTC/单调范围。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreWriterClockError: boot、UTC 或单调值无法表示。
        """
        if (
            not _valid_writer_boot_id(self.boot_id) or not _in_range(self.utc_us, 0, _MAX_UTC_US)
            or not _in_range(self.monotonic_us, 0, _I64_MAX)
        ):
            raise HostStoreWriterClockError(_CLOCK_UNPROVEN)


class HostStoreClockV1:
    """使用固有 Linux 来源的中央 owner 内部时钟。"""

    def sample(self) -> HostStoreClockSampleV1:
        """读取一对 native 时间并按整数转换到微秒。

        Args:
            无。
        Returns:
            严格 UUID16 及两种时间。本样本不提供业务权限。
        Raises:
            HostStoreWriterClockError: 原生来源、类型或时间范围无法证明。
        """
        try:
            boot, utc_ns, mono_ns = process_liveness._sample_linux_host_store_clock_v1()
        except process_liveness._LinuxHostStoreClockSourceError:
            raise HostStoreWriterClockError(_CLOCK_UNPROVEN) from None
        if type(utc_ns) is not int or type(mono_ns) is not int or utc_ns < 0 or mono_ns < 0:
            raise HostStoreWriterClockError(_CLOCK_UNPROVEN)
        return HostStoreClockSampleV1(boot, utc_ns // _NS_PER_US, mono_ns // _NS_PER_US)


def _check_host_store_writer_clock_v1(
    previous: WriterRecordV1, sample: HostStoreClockSampleV1, *, chain_boot_ids: frozenset[bytes],
) -> None:
    """纯校验给定 writer、合法样本与完整已见 boot 的连续性。

    Args:
        previous: 已从同一事务观察的原 writer projection。
        sample: 此次首办的已核源样本。
        chain_boot_ids: 已证健康完整链中出现过的 boot；当前层只校验值。
    Returns:
        无。此判断不提供后续写权限或来源证明。
    Raises:
        HostStoreWriterClockError: 样本无提交资格、时间回退或历史 boot 重用。
    """
    if (
        type(previous) is not WriterRecordV1 or type(sample) is not HostStoreClockSampleV1
        or type(chain_boot_ids) is not frozenset or any(not _valid_writer_boot_id(boot) for boot in chain_boot_ids)
    ):
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    try:
        previous.__post_init__()
        sample.__post_init__()
    except (HostStoreOperationReadError, HostStoreWriterClockError):
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID) from None
    if sample.utc_us == 0 or sample.utc_us < previous.last_committed_utc_us:
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    if previous.writer_epoch == 0:
        if chain_boot_ids:
            raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
        return
    if previous.boot_id not in chain_boot_ids:
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    if sample.boot_id == previous.boot_id:
        if sample.monotonic_us < previous.last_clock_monotonic_us:
            raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    elif sample.boot_id in chain_boot_ids:
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
