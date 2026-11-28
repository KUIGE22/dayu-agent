"""仅用于 Q60 验证工具的 PostgreSQL 16 原生语法树入口；保留全部语义节点，不执行任何 SQL。"""

import json

from pglast.parser import get_postgresql_version, parse_sql_json

from dayu.investment.domain.evidence import JsonValue

_POSTGRESQL_MAJOR = 16


def record(value: JsonValue) -> dict[str, JsonValue]:
    """参数为原生解析 JSON 节点；返回严格对象；错误形状抛 ValueError。"""
    if not isinstance(value, dict):
        raise ValueError("Q60_PG_AST_RECORD_REQUIRED")
    return value


def array(value: JsonValue) -> list[JsonValue]:
    """参数为原生解析 JSON 字段；返回严格列表；错误形状抛 ValueError。"""
    if not isinstance(value, list):
        raise ValueError("Q60_PG_AST_ARRAY_REQUIRED")
    return value


def parse_statement(source: bytes) -> dict[str, JsonValue]:
    """参数为唯一完整 SQL 原字节；返回 PG16 原生语法树；版本、语句数或语法错误抛异常。

    解析器不访问数据库，也不自动忽略未知节点；调用方必须另外证明语义/目录绑定及创建后实际结果。
    """
    if get_postgresql_version()[0] != _POSTGRESQL_MAJOR:
        raise ValueError("Q60_PG_AST_MAJOR_VERSION_MISMATCH")
    raw = parse_sql_json(source.decode())
    if not isinstance(raw, str):
        raise ValueError("Q60_PG_AST_JSON_TEXT_REQUIRED")
    document: JsonValue = json.loads(raw)
    statements = array(record(document)["stmts"])
    if len(statements) != 1:
        raise ValueError("Q60_PG_AST_SINGLE_STATEMENT_REQUIRED")
    return record(record(statements[0])["stmt"])


def expression_tree(source: str) -> JsonValue:
    """参数为单个表达式原文；返回原生表达式树；多语句或查询包裹越界抛 ValueError/原解析异常。"""
    statement = parse_statement(("SELECT " + source).encode())
    select = record(statement["SelectStmt"])
    if set(select) - {"targetList", "limitOption", "op"}:
        raise ValueError("Q60_PG_AST_EXPRESSION_WRAPPER_ESCAPE")
    targets = array(select["targetList"])
    if len(targets) != 1:
        raise ValueError("Q60_PG_AST_SINGLE_EXPRESSION_REQUIRED")
    return record(record(targets[0])["ResTarget"])["val"]
