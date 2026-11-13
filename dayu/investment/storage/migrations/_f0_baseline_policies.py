"""核对原 Main 0008 的逐表租户策略并绑定实际策略与角色 OID。"""

from dataclasses import dataclass

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_OID_MAX = 2**32 - 1
_PUBLIC_TABLES = frozenset({"companies", "securities", "source_definitions"})
_POLICY_NAME = "tenant_isolation"
_POLICY_COMMAND = "*"
_POLICY_EXPRESSION = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = {})"

# 原 0001–0008 的私有表仅向原 app 角色授予一条宽容 ALL 策略，三张公共表无策略。
# 与关系、列等目录共用语句快照。没有匹配真实 app OID 的单元素角色数组时返回 SQL NULL。
POLICIES_SQL = """
COALESCE((
    SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
        p.oid::bigint, p.polname::text, p.polcmd::text, p.polpermissive,
        pg_catalog.pg_get_expr(p.polqual, p.polrelid),
        pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid), app.oid::bigint
    ) ORDER BY p.polname COLLATE pg_catalog."C")
    FROM pg_catalog.pg_policy AS p
    LEFT JOIN pg_catalog.pg_roles AS app
      ON app.rolname = 'dayu_platform_app' AND p.polroles = ARRAY[app.oid]
    WHERE p.polrelid = c.oid
), '[]'::jsonb)
"""


@dataclass(frozen=True, slots=True)
class F0BaselinePolicy:
    """原策略及当前数据库中对应的策略与角色 OID。"""

    name: str
    oid: int
    role_oid: int
    command: str
    permissive: bool
    using_sql: str
    check_sql: str


def read_f0_baseline_policies(
    table: str, rls_enabled: bool, raw: JsonValue,
) -> tuple[F0BaselinePolicy, ...]:
    """核对已绑定平台表的策略集合、精确定义及实际 OID。

    Args:
        table: 已绑定的原始平台表名。
        rls_enabled: 与策略来自同一目录快照的 RLS 开启状态。
        raw: 固定目录语句读取的策略数组。

    Returns:
        公共表的空元组，或私有表唯一的租户策略。

    Raises:
        PlatformMigrationAdmissionError: 关系与 RLS、策略、角色或 OID 不符。
    """

    private = table not in _PUBLIC_TABLES
    if rls_enabled is not private or not isinstance(raw, list) or len(raw) != int(private):
        raise PlatformMigrationAdmissionError(_DRIFT)
    if not private:
        return ()

    row = raw[0]
    if not isinstance(row, list) or len(row) != 7:
        raise PlatformMigrationAdmissionError(_DRIFT)
    oid, name, command, permissive, using_sql, check_sql, role_oid = row
    expression = _POLICY_EXPRESSION.format("id" if table == "organizations" else "tenant_id")
    if (
        type(oid) is not int or not 0 < oid <= _OID_MAX
        or type(role_oid) is not int or not 0 < role_oid <= _OID_MAX
        or name != _POLICY_NAME or command != _POLICY_COMMAND or permissive is not True
        or using_sql != expression or check_sql != expression
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return (F0BaselinePolicy(_POLICY_NAME, oid, role_oid, _POLICY_COMMAND, True, expression, expression),)
