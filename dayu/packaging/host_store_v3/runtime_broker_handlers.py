"""Host V3 中心 broker 当前已编译的两项私有读处理单元。"""

import sqlite3
from typing import cast

from dayu.host.host_store_schema import (
    HostStoreSchemaError,
    _tuple_cursor,
    _V3_CATALOG_SHA256,
    verify_host_store_v3_catalog,
)
from dayu.host.host_store_v3_operation_contracts import (
    HOST_STORE_WRITER_STATE_COLUMNS_V1,
    HostStoreOperationReadError,
    HostStoreReadScalarV1,
    HostStoreSchemaVerifyRequestV3,
    HostStoreSchemaVerifyResponseV3,
    HostStoreWriterStateReadRequestV1,
    HostStoreWriterStateReadResponseV1,
    _writer_record_from_sqlite,
)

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
