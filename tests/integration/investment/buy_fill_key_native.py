"""从冻结 F2 矩阵安装两个私有的完整原生操作键编码器。"""

from json import loads
from re import fullmatch

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import admission_pre_e_native as native
from tests.integration.investment import test_b0_o44_replay as archive

_MATRIX = (
    "full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json"
)
_SHA = "f07e92a7798f137e953ec340f89b4f69d23703f2e8b6654a742f352c7362a5cb"
_FUNCTION = "_buy_fill_key_native_v1"
_RELATIONS = (
    ("request_native_fields", "dayu_shadow_execution", "shadow_execution_requests", 23),
    ("order_before_native_fields", "dayu_platform", "shadow_orders", 64),
)
_CATALOG = text("""
    SELECT a.attname::text,pg_catalog.format_type(a.atttypid,a.atttypmod),NOT a.attnotnull
    FROM pg_catalog.pg_attribute a
    WHERE a.attrelid=pg_catalog.to_regclass(:relation) AND a.attnum>0 AND NOT a.attisdropped
    ORDER BY a.attnum
""")


def install_buy_fill_key_native(conn: Connection) -> None:
    """检查精确实际目录并安装固定复合行编码器。

    Args:
        conn: 隔离 PostgreSQL 管理连接。
    Returns:
        无。
    Raises:
        AssertionError: 冻结矩阵、目录字段或顺序漂移。
        DBAPIError: 目录读取或安装失败。
    """
    matrix: JsonValue = loads(archive._archived_sql(_MATRIX, _SHA))
    assert isinstance(matrix, dict)
    source_rows = matrix["source_rows"]
    assert isinstance(source_rows, dict)
    for key, schema, relation, width in _RELATIONS:
        entries = source_rows[key]
        assert isinstance(entries, list) and len(entries) == width
        fields: list[native._Field] = []
        for entry in entries:
            assert isinstance(entry, dict)
            name, kind, nullable = entry["name"], entry["sql_type"], entry.get("nullable", False)
            assert isinstance(name, str) and fullmatch(r"[a-z][a-z0-9_]*", name)
            assert isinstance(kind, str) and kind in native._ENCODERS
            assert type(nullable) is bool
            fields.append(native._Field(name, kind, nullable))
        live: list[native._Field] = []
        for name, kind, nullable in conn.execute(_CATALOG, {"relation": f"{schema}.{relation}"}):
            assert isinstance(name, str) and isinstance(kind, str) and type(nullable) is bool
            live.append(native._Field(name, native._TYPE_ALIASES.get(kind, kind), nullable))
        assert live == fields
        conn.exec_driver_sql(
            native._definition(relation, tuple(fields), relation_schema=schema, function=_FUNCTION),
            execution_options=archive._NO_PARAMETERS,
        )
