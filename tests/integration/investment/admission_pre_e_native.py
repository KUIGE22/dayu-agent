"""从冻结 v5 矩阵在隔离数据库安装固定的原生 PRE_E 编码器。"""

from dataclasses import dataclass
from json import loads
from re import fullmatch

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_replay as archive

_MATRIX = "full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
_MATRIX_SHA = "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce"
_SCHEMA = "dayu_shadow_execution"
_FUNCTION = "_admission_pre_e_native_v5"
_OWNER = "dayu_platform_function_owner"
_RELATIONS = frozenset(
    {
        "quant_policy_snapshots",
        "shadow_portfolios",
        "baseline_allocation_lines",
        "trade_proposals",
        "trade_proposal_lines",
        "risk_verdicts",
        "treatment_lines",
        "shadow_cash_accounts",
        "shadow_position_lots",
        "shadow_reservations",
        "shadow_projection_receipts",
    }
)
_ENCODERS = {
    "uuid": "dayu_platform.knowledge_text_json_v1({field}::pg_catalog.text)",
    "text": "dayu_platform.knowledge_text_json_v1({field})",
    "bigint": "dayu_platform.knowledge_int8_json_v1({field})",
    "integer": "dayu_platform.knowledge_int4_json_v1({field})",
    "char(3)": "dayu_platform.knowledge_bpchar_json_v1({field})",
    "char(64)": "dayu_platform.knowledge_bpchar_json_v1({field})",
    "numeric(38,0)": "dayu_platform.knowledge_numeric_json_v1({field})",
    "timestamptz": "dayu_platform.knowledge_timestamp_json_v1({field})",
    "bytea": "dayu_platform.knowledge_bytea_json_v1({field})",
    "date": "dayu_platform.c9_native_date_json_v1({field})",
    "boolean": "COALESCE(pg_catalog.to_json({field})::pg_catalog.text,'null')",
    **{
        f"varchar({width})": "dayu_platform.knowledge_text_json_v1({field}::pg_catalog.text)"
        for width in (2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96)
    },
}
_TYPE_ALIASES = {
    "timestamp with time zone": "timestamptz",
    **{f"character({width})": f"char({width})" for width in (3, 64)},
    **{f"character varying({width})": f"varchar({width})" for width in (2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96)},
}
_CATALOG = text("""
    SELECT c.relname::text,a.attname::text,pg_catalog.format_type(a.atttypid,a.atttypmod),NOT a.attnotnull
    FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
    WHERE n.nspname='dayu_platform' AND c.relkind='r' AND c.relname::text=ANY(:relations)
      AND a.attnum>0 AND NOT a.attisdropped
""")
_FUNCTION_CATALOG = text("""
    SELECT t.typname::text,
           p.proowner=CAST(:owner AS pg_catalog.regrole) AND p.provolatile='i' AND NOT p.prosecdef
           AND p.prorettype='pg_catalog.json'::regtype AND NOT EXISTS (
               SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) acl
               WHERE acl.grantee<>p.proowner
           )
    FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    JOIN pg_catalog.pg_type t ON t.oid=p.proargtypes[0]
    JOIN pg_catalog.pg_namespace type_n ON type_n.oid=t.typnamespace
    WHERE n.nspname=:schema AND p.proname=:function AND p.pronargs=1 AND type_n.nspname='dayu_platform'
""")


@dataclass(frozen=True, slots=True)
class _Field:
    """冻结字段的顺序、精确原生类型和可空性。"""

    name: str
    sql_type: str
    nullable: bool


def _read_matrix() -> dict[str, tuple[_Field, ...]]:
    """读取已固定的安装输入，验证生成范围和闭合类型。

    Args:
        无。
    Returns:
        关系名及对应的有序字段。
    Raises:
        AssertionError: 固定文件的结构、字段、类型或关系范围不符。
        FileNotFoundError: 冻结矩阵不可读。
    """
    document: JsonValue = loads(archive._archived_sql(_MATRIX, _MATRIX_SHA))
    assert isinstance(document, dict)
    rows = document["ordered_full_native_rows"]
    assert isinstance(rows, dict) and rows.keys() == _RELATIONS
    matrix: dict[str, tuple[_Field, ...]] = {}
    for relation, entries in rows.items():
        assert isinstance(entries, list) and entries
        fields: list[_Field] = []
        for entry in entries:
            assert isinstance(entry, dict) and entry.keys() == {"name", "sql_type", "nullable"}
            name, sql_type, nullable = entry["name"], entry["sql_type"], entry["nullable"]
            assert isinstance(name, str) and fullmatch(r"[a-z][a-z0-9_]*", name)
            assert isinstance(sql_type, str) and sql_type in _ENCODERS
            assert type(nullable) is bool
            fields.append(_Field(name, sql_type, nullable))
        assert len({field.name for field in fields}) == len(fields)
        matrix[relation] = tuple(fields)
    return matrix


def _assert_catalog(conn: Connection, matrix: dict[str, tuple[_Field, ...]]) -> None:
    """核对真实列名、typmod 与可空性，编码顺序以矩阵为准。

    Args:
        conn: 隔离 PostgreSQL 安装事务。
        matrix: 冻结关系及其有序字段。
    Returns:
        无。
    Raises:
        AssertionError: 原生关系形状与矩阵不完全一致。
        DBAPIError: 无法读取 PostgreSQL 系统目录。
    """
    expected = {
        (relation, field.name): (field.sql_type, field.nullable)
        for relation, fields in matrix.items()
        for field in fields
    }
    actual = {
        (relation, name): (_TYPE_ALIASES.get(sql_type, sql_type), nullable)
        for relation, name, sql_type, nullable in conn.execute(_CATALOG, {"relations": sorted(_RELATIONS)})
    }
    assert actual == expected, {
        "missing": sorted(expected.keys() - actual.keys()),
        "unexpected": sorted(actual.keys() - expected.keys()),
        "different": {
            key: (expected[key], actual[key])
            for key in sorted(expected.keys() & actual.keys())
            if expected[key] != actual[key]
        },
    }


def _definition(
    relation: str,
    fields: tuple[_Field, ...],
    *,
    relation_schema: str = "dayu_platform",
    function: str = _FUNCTION,
) -> str:
    """生成只读取复合实参的固定 SQL 字节。

    Args:
        relation: 已核验的冻结关系名。
        fields: 已核验的固定字段顺序、类型和标量编码。
        relation_schema: 固定复合行所在 schema。
        function: 固定的私有编码器名称。
    Returns:
        安装定义及最小执行权限。
    Raises:
        KeyError: 缺少原生标量编码器。
    """
    entries = ",\n    ".join(
        f'\'{{"name":"{field.name}","sql_type":"{field.sql_type}","value":\' || '
        f"{_ENCODERS[field.sql_type].format(field=f'(p_row).{field.name}')} || '}}'"
        for field in fields
    )
    # 原生 primitive 已输出 JSON token，保留原始转义、固定键序且无空白。
    name = f"{_SCHEMA}.{function}"
    signature = f"{name}({relation_schema}.{relation})"
    return f"""
CREATE FUNCTION {name}(p_row {relation_schema}.{relation}) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    {entries}
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION {signature} OWNER TO {_OWNER};
REVOKE ALL ON FUNCTION {signature} FROM PUBLIC;
"""


def install_admission_pre_e_native(conn: Connection) -> None:
    """在隔离安装阶段生成 11 个 owner-only 原生行编码器。

    Args:
        conn: 当前测试库的管理安装事务。
    Returns:
        无。
    Raises:
        AssertionError: 冻结字节或实际 PostgreSQL 列定义发生漂移。
        DBAPIError: 目录查询、安装或权限变更失败。
    """
    matrix = _read_matrix()
    _assert_catalog(conn, matrix)
    for relation, fields in matrix.items():
        conn.exec_driver_sql(_definition(relation, fields), execution_options=archive._NO_PARAMETERS)
    installed = {
        relation: valid
        for relation, valid in conn.execute(
            _FUNCTION_CATALOG, {"owner": _OWNER, "schema": _SCHEMA, "function": _FUNCTION}
        )
    }
    assert installed == dict.fromkeys(_RELATIONS, True), installed
