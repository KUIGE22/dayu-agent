"""表达式比较专用的实际列类型证据；只读取目录，不执行 DDL 或签发类型绑定证明。"""

from dataclasses import dataclass

from sqlalchemy import Connection


@dataclass(frozen=True)
class ExpressionColumn:
    """保存实际 atttypid/atttypmod、类型命名空间及二者的 format_type 精确反解，不从源表达式推测。"""

    type_oid: int
    type_modifier: int
    type_schema: str
    type_name: str
    formatted_type: str


def read_expression_columns(connection: Connection, relation_oid: int) -> dict[str, ExpressionColumn]:
    """参数为同根连接和已验父关系 OID；返回实际列的精确类型证据；形状异常抛 ValueError，查询错误原样传播。"""
    result: dict[str, ExpressionColumn] = {}
    rows = connection.exec_driver_sql(
        "SELECT a.attname::text,a.atttypid::bigint,a.atttypmod,n.nspname::text,t.typname::text,"
        "pg_catalog.format_type(a.atttypid,a.atttypmod) FROM pg_catalog.pg_attribute a "
        "JOIN pg_catalog.pg_type t ON t.oid=a.atttypid "
        "JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace "
        "WHERE a.attrelid=%s::oid AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
        (relation_oid,),
    )
    for name, type_oid, modifier, schema, type_name, formatted in rows:
        if (not isinstance(name, str) or type(type_oid) is not int or type_oid <= 0 or
            type(modifier) is not int or not isinstance(schema, str) or not isinstance(type_name, str) or
            not isinstance(formatted, str) or name in result):
            raise ValueError("Q60_EXPRESSION_COLUMN_CATALOG_SHAPE")
        result[name] = ExpressionColumn(type_oid, modifier, schema, type_name, formatted)
    return result
