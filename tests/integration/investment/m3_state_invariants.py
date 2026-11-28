"""M3 端到端整体不变量：原表全量 wire 前后像、原 writers 字节与非事务写尝试守卫。"""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from re import fullmatch
from types import MappingProxyType

from sqlalchemy import Connection, Engine, text

_EXCLUDED_SCHEMAS = ("dayu_human_session_v1", "m3_test_guard", "information_schema")
_ALLOWED_WRITES = frozenset(("dayu_shadow_execution.human_review_actions", "dayu_shadow_execution.published_brief_acknowledgements_v1"))
_REQUIRED_EVIDENCE = frozenset((
    "dayu_platform.common_outcome_snapshots", "dayu_platform.human_decision_briefs",
    "dayu_platform.human_decision_brief_inputs", "dayu_platform.human_decision_brief_input_items",
    "dayu_platform.human_decision_brief_precedence_traces",
))
_REQUIRED_TRADING_TABLES = frozenset(("dayu_platform.shadow_cash_accounts", "dayu_platform.shadow_orders", "dayu_platform.shadow_order_events"))
_WRITERS = text("""SELECT p.oid::regprocedure::text,
    convert_to(pg_get_functiondef(p.oid)||E'\n'||pg_get_userbyid(p.proowner)||E'\n'||coalesce(p.proacl::text,''),'UTF8')
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname !~ '^pg_' AND n.nspname NOT IN('dayu_human_session_v1','m3_test_guard','information_schema')
      AND p.prokind IN('f','p') ORDER BY 1""")


@dataclass(frozen=True)
class OriginalStateSnapshot:
    """全量原始行 wire 字节及 writer 定义/owner/ACL，不是只读行数摘要。"""

    tables: Mapping[str, tuple[bytes, ...]]
    writers: Mapping[str, bytes]
    sequences: Mapping[str, tuple[int, bool]]
    evidence_sha256: Mapping[str, str]
    evidence_groups: Mapping[str, tuple[str, ...]]
    trading_tables: tuple[str, ...]
    forbidden_write_attempts: int


def _qualified(schema: str, relation: str) -> str:
    """参数为可信目录名；返回严格白名单限定表名；非法标识符抛断言。"""
    assert (schema not in _EXCLUDED_SCHEMAS and not schema.startswith("pg_")
            and fullmatch(r"[a-z_][a-z_0-9]*", schema) and fullmatch(r"[a-z_][a-z_0-9]*", relation))
    return f"{schema}.{relation}"


def _relations(connection: Connection) -> tuple[str, ...]:
    """参数为隔离 admin 连接；返回全部原用户 schema 的表，不漏 broker/资金/下单别名；查询失败抛异常。"""
    return tuple(_qualified(schema, name) for schema, name in connection.exec_driver_sql("""
        SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname NOT IN('dayu_human_session_v1','m3_test_guard','information_schema')
          AND c.relkind IN('r','p') ORDER BY 1,2
    """).all())


def install_original_write_guard(admin: Engine) -> None:
    """为独占测试库原表加 ALWAYS 禁写守卫；违规尝试即使事务回滚也留下 sequence 计数。

    Args:
        admin: 本模块隔离容器的 bootstrap 引擎，不允许传生产连接。
    Returns:
        无；不修改原函数、原 ACL 或任何原证据行。
    Raises:
        DBAPIError: 测试守卫不能完整安装。
        AssertionError: 原证据表缺失。
    """
    with admin.begin() as connection:
        relations = _relations(connection)
        assert _REQUIRED_EVIDENCE <= set(relations)
        connection.exec_driver_sql("""CREATE SCHEMA m3_test_guard;
            REVOKE ALL ON SCHEMA m3_test_guard FROM PUBLIC;
            CREATE SEQUENCE m3_test_guard.forbidden_writes;
            CREATE FUNCTION m3_test_guard.reject_original_write() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $body$
            BEGIN
              PERFORM nextval('m3_test_guard.forbidden_writes'::regclass);
              RAISE EXCEPTION 'M3_ORIGINAL_WRITE_FORBIDDEN';
            END; $body$;
            REVOKE ALL ON FUNCTION m3_test_guard.reject_original_write() FROM PUBLIC;
        """, execution_options={"no_parameters": True})
        for relation in relations:
            if relation in _ALLOWED_WRITES:
                continue
            connection.exec_driver_sql(f"""CREATE TRIGGER m3_original_write_guard BEFORE INSERT OR UPDATE OR DELETE
                ON {relation} FOR EACH STATEMENT EXECUTE FUNCTION m3_test_guard.reject_original_write();
                ALTER TABLE {relation} ENABLE ALWAYS TRIGGER m3_original_write_guard;
                CREATE TRIGGER m3_original_truncate_guard BEFORE TRUNCATE
                ON {relation} FOR EACH STATEMENT EXECUTE FUNCTION m3_test_guard.reject_original_write();
                ALTER TABLE {relation} ENABLE ALWAYS TRIGGER m3_original_truncate_guard;
            """, execution_options={"no_parameters": True})


def snapshot_original_state(admin: Engine) -> OriginalStateSnapshot:
    """完整读取原 shadow 表、收益风险成本证据和原 writers 的实际字节。

    Args:
        admin: 隔离库独立核对者，只读事务。
    Returns:
        完整原行 wire 前后像、逐表证据摘要及非事务违规尝试计数。
    Raises:
        AssertionError: 原证据非空性、表类型或 wire 类型不合法。
        DBAPIError: 当前状态不可完整核验。
    """
    with admin.begin() as connection:
        connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tables: dict[str, tuple[bytes, ...]] = {}
        for relation in _relations(connection):
            if relation in _ALLOWED_WRITES:
                continue
            values = connection.exec_driver_sql(f"SELECT pg_catalog.record_send(t) FROM {relation} t").scalars().all()
            assert all(type(value) is bytes for value in values)
            tables[relation] = tuple(sorted(values))
        writers: dict[str, bytes] = {}
        for name, definition in connection.execute(_WRITERS).all():
            assert type(name) is str and type(definition) is bytes
            writers[name] = definition
        sequences: dict[str, tuple[int, bool]] = {}
        for schema, relation in connection.exec_driver_sql("""SELECT n.nspname,c.relname FROM pg_class c
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='S' AND n.nspname !~ '^pg_'
              AND n.nspname NOT IN('dayu_human_session_v1','m3_test_guard','information_schema') ORDER BY 1,2""").all():
            name = _qualified(schema, relation)
            last, called = connection.exec_driver_sql(f"SELECT last_value,is_called FROM {name}").one()
            assert type(last) is int and type(called) is bool
            sequences[name] = last, called
        assert writers and _REQUIRED_EVIDENCE <= set(tables)
        assert _REQUIRED_TRADING_TABLES <= set(tables), "Declared broker/funds/order dependencies are missing from protection"
        for relation in _REQUIRED_TRADING_TABLES:
            assert connection.execute(text("SELECT to_regclass(:relation) IS NOT NULL"), {"relation": relation}).scalar_one() is True
        assert all(tables[name] for name in _REQUIRED_EVIDENCE)
        protected = set(tables)
        coverage = connection.exec_driver_sql("""SELECT n.nspname||'.'||c.relname,
            count(*) FILTER(WHERE t.tgenabled='A' AND t.tgfoid='m3_test_guard.reject_original_write()'::regprocedure
              AND t.tgqual IS NULL AND t.tgnargs=0 AND
                ((t.tgname='m3_original_write_guard' AND t.tgtype=30)
                  OR(t.tgname='m3_original_truncate_guard' AND t.tgtype=34)))
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_trigger t ON t.tgrelid=c.oid
            WHERE t.tgname IN('m3_original_write_guard','m3_original_truncate_guard')
            GROUP BY n.nspname,c.relname""").all()
        assert {name for name, count in coverage if count == 2} == protected, "ALWAYS write-guard coverage drift"
        columns: dict[str, list[str]] = {name: [] for name in tables}
        for schema, relation, column in connection.exec_driver_sql("""
            SELECT n.nspname,c.relname,a.attname FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE a.attnum>0 AND NOT a.attisdropped
              AND n.nspname !~ '^pg_' AND n.nspname NOT IN('dayu_human_session_v1','m3_test_guard','information_schema')
              AND c.relkind IN('r','p')
        """).all():
            name = _qualified(schema, relation)
            if name in columns:
                columns[name].append(column)
        groups = {category: tuple(name for name in tables if any(token in name or any(token in column for column in columns[name])
                                                                for token in tokens))
                  for category, tokens in (("return", ("return",)), ("risk", ("risk", "drawdown")), ("cost", ("cost",)))}
        assert all(names and any(tables[name] for name in names) for names in groups.values()), "Return/risk/cost evidence must be populated"
        grouped_names = {name for names in groups.values() for name in names}
        evidence = {name: sha256(b"".join(len(row).to_bytes(8, 'big') + row for row in rows)).hexdigest()
                    for name, rows in tables.items() if name in grouped_names or any(token in name for token in (
                        "outcome", "return", "risk", "cost", "ledger", "human_decision_brief",
                    ))}
        trading = tuple(name for name in tables if any(token in name for token in ("broker", "cash", "order", "fund")))
        assert trading, "Original trading/funding table inventory must not be vacuous"
        assert _REQUIRED_TRADING_TABLES <= set(trading)
        value, called = connection.exec_driver_sql("SELECT last_value,is_called FROM m3_test_guard.forbidden_writes").one()
        assert type(value) is int and type(called) is bool
        return OriginalStateSnapshot(MappingProxyType(tables), MappingProxyType(writers), MappingProxyType(sequences), MappingProxyType(evidence), MappingProxyType(groups),
                                     trading, value if called else 0)


def assert_original_state_unchanged(before: OriginalStateSnapshot, after: OriginalStateSnapshot) -> None:
    """参数为前后完整快照；逐项断言账本/交易/证据/writer 字节及零写尝试；任何变化抛断言。"""
    assert before.tables == after.tables, "Original Q53/Q60/Q68/Q69 and shadow ledger row bytes changed"
    assert before.trading_tables == after.trading_tables
    assert all(before.tables[name] == after.tables[name] for name in before.trading_tables), "Broker/funds/orders changed"
    assert before.writers == after.writers, "Original ledger writer definition/owner/ACL bytes changed"
    assert before.sequences == after.sequences, "Original sequence state changed"
    assert before.evidence_sha256 == after.evidence_sha256, "Original return/risk/cost evidence bytes changed"
    assert before.evidence_groups == after.evidence_groups, "Original return/risk/cost dependency inventory changed"
    assert before.forbidden_write_attempts == after.forbidden_write_attempts == 0, "Forbidden original write attempted"
