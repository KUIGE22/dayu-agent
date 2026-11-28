"""在已验证的 D.2 目录上执行原 Q0 表和 D.1 策略读回。"""

from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import Connection, TextClause, text

from utils import install_shadow_o16_q0_owner as q0
from utils import shadow_o16_catalog as d1
from utils.install_shadow_research_staging import ShadowResearchInstallError

_Q0_TABLES_SHA256 = "7972975ffa27c4d5969182878c1bfc7696dffab36bb41621f7950132c5f08084"
_D1_POLICIES_SHA256 = "442c27274c310bd2809e74ee3fe18518c1e7293d8f1b6e5367c8f1157aa6c99b"
_OID_MAX = 2**32 - 1

_CONFIG_MATCH = "c.oid=CAST(:config_relation AS oid) AND n.nspname='dayu_fill_control' AND c.relname='producer_config_v1'"
_CLOSURE_MATCH = (
    "c.oid=CAST(:closure_relation AS oid) AND n.nspname='dayu_fill_source' AND c.relname='mixed_closure_receipts_v1'"
)
_TRIGGER_MATCH = """
    (t.oid,t.tgname::text) IN (
        (CAST(:insert_trigger AS oid),'guard_producer_config_v1_d2_insert'),
        (CAST(:activate_trigger AS oid),'guard_producer_config_v1_d2_activate')
    )
"""
_POLICY_MATCH = """
    n.nspname='dayu_platform' AND p.polname='o16_opening_owner_lock_only_v1' AND
    (c.oid,p.oid,c.relname::text) IN (
        (CAST(:portfolio_relation AS oid),CAST(:portfolio_policy AS oid),'shadow_portfolios'),
        (CAST(:cash_relation AS oid),CAST(:cash_policy AS oid),'shadow_cash_accounts'),
        (CAST(:lots_relation AS oid),CAST(:lots_policy AS oid),'shadow_position_lots')
    )
"""


@dataclass(frozen=True, slots=True)
class Q0TableOids:
    """目标库已验证的原配置关系、新闭包关系和两条新配置守卫。"""

    config_relation: int
    closure_relation: int
    insert_trigger: int
    activate_trigger: int


@dataclass(frozen=True, slots=True)
class OpeningPolicyOids:
    """目标库原 Q15、Q16 和 Q17 关系与各自限制性 UPDATE 策略的 OID。"""

    portfolio_relation: int
    portfolio_policy: int
    cash_relation: int
    cash_policy: int
    lots_relation: int
    lots_policy: int


def _validate_oid_group(*oids: int) -> None:
    """验证同一 PostgreSQL 目录内的 OID 均为不同的有效整数，异常时拒绝。"""
    if any(type(oid) is not int or not 0 < oid <= _OID_MAX for oid in oids) or len(set(oids)) != len(oids):
        raise ShadowResearchInstallError("D.2 历史读回目标 OID 不符")


def _table_parameters(oids: Q0TableOids) -> dict[str, int]:
    """输出原配置和新闭包的本库绑定，OID 失配时拒绝。"""
    _validate_oid_group(oids.config_relation, oids.closure_relation)
    _validate_oid_group(oids.insert_trigger, oids.activate_trigger)
    return {
        "config_relation": oids.config_relation,
        "closure_relation": oids.closure_relation,
        "insert_trigger": oids.insert_trigger,
        "activate_trigger": oids.activate_trigger,
    }


def _policy_parameters(oids: OpeningPolicyOids) -> dict[str, int]:
    """输出三条原策略的本库绑定，OID 失配时拒绝。"""
    _validate_oid_group(oids.portfolio_relation, oids.cash_relation, oids.lots_relation)
    _validate_oid_group(oids.portfolio_policy, oids.cash_policy, oids.lots_policy)
    return {
        "portfolio_relation": oids.portfolio_relation,
        "portfolio_policy": oids.portfolio_policy,
        "cash_relation": oids.cash_relation,
        "cash_policy": oids.cash_policy,
        "lots_relation": oids.lots_relation,
        "lots_policy": oids.lots_policy,
    }


def _pinned_source(statement: TextClause, expected_sha256: str) -> str:
    """返回原读者 SQL 文本，源指纹漂移时拒绝。"""
    source = statement.text
    if sha256(source.encode("utf-8")).hexdigest() != expected_sha256:
        raise ShadowResearchInstallError("D.2 历史读回原查询指纹漂移")
    return source


def _replace_once(source: str, anchor: str, substitute: str) -> str:
    """只替换一次确切 SQL 锚点，缺失或重复时拒绝。"""
    if source.count(anchor) != 1:
        raise ShadowResearchInstallError("D.2 历史读回原查询锚点漂移")
    return source.replace(anchor, substitute, 1)


def q0_tables_query(schemas: Sequence[str], oids: Q0TableOids) -> tuple[TextClause, dict[str, int | list[str]]]:
    """为原 Q0 读者构造实际表查询与绑定，参数或原 SQL 漂移时拒绝。

    使用已在本库验证的 OID，按最小叠加逆转保留九个原生输出列及原有约束、策略与授权读法。
    """
    if tuple(schemas) != q0._SCHEMAS:
        raise ShadowResearchInstallError("D.2 历史读回原 Q0 表范围不符")
    parameters = _table_parameters(oids)
    source = _pinned_source(q0._TABLES, _Q0_TABLES_SHA256)
    trigger_anchor = "WHERE t.tgrelid=c.oid AND NOT t.tgisinternal AND t.tgenabled='A'"
    source = _replace_once(source, trigger_anchor, f"{trigger_anchor} AND NOT ({_CONFIG_MATCH} AND {_TRIGGER_MATCH})")
    table_anchor = "WHERE n.nspname::text=ANY(:schemas) AND c.relkind IN ('r','p')"
    source = _replace_once(source, table_anchor, f"{table_anchor} AND NOT ({_CLOSURE_MATCH})")
    return text(source), {**parameters, "schemas": list(schemas)}


def opening_policies_query(names: Sequence[str], oids: OpeningPolicyOids) -> tuple[TextClause, dict[str, int | list[str]]]:
    """构造原 D.1 策略读者的真实查询与绑定，范围或源形状漂移时拒绝。

    三条已验证同 OID 旧策略恢复原 with_check 文本，六个列及重复的 pg_get_expr 列名沿用实际原查询。
    """
    if tuple(names) != d1._POLICY_NAMES:
        raise ShadowResearchInstallError("D.2 历史读回原 D.1 策略范围不符")
    parameters = _policy_parameters(oids)
    source = _pinned_source(d1._ACTUAL_POLICIES, _D1_POLICIES_SHA256)
    anchor = "pg_get_expr(p.polwithcheck,p.polrelid)"
    source = _replace_once(
        source, anchor, f"CASE WHEN {_POLICY_MATCH} THEN CAST('false' AS text) ELSE {anchor} END AS pg_get_expr",
    )
    return text(source), {**parameters, "names": list(names)}


_Q0_LIVE_ANCHORS = text(f"""
    SELECT EXISTS (
        SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE {_CLOSURE_MATCH} AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
    ), (
        SELECT count(*)=2 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE {_CONFIG_MATCH} AND c.relkind='r' AND {_TRIGGER_MATCH}
          AND t.tgenabled='A' AND NOT t.tgisinternal AND t.tgnargs=0 AND t.tgconstraint=0
          AND t.tgfoid=to_regprocedure('dayu_shadow_o16._guard_d2_fill_config_v1()')
          AND (
              (t.oid=CAST(:insert_trigger AS oid) AND t.tgtype=7 AND t.tgattr::text='' AND t.tgqual IS NULL)
              OR
              (t.oid=CAST(:activate_trigger AS oid) AND t.tgtype=19 AND t.tgqual IS NOT NULL
               AND t.tgattr::text=(SELECT a.attnum::text FROM pg_attribute a
                                  WHERE a.attrelid=c.oid AND a.attname='is_current' AND NOT a.attisdropped))
          )
    )
""")
_POLICY_LIVE_ANCHORS = text(f"""
    SELECT count(*)=3 FROM pg_policy p
    JOIN pg_class c ON c.oid=p.polrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE {_POLICY_MATCH} AND c.relkind='r' AND p.polcmd='w' AND NOT p.polpermissive
      AND p.polroles=ARRAY[to_regrole('dayu_platform_function_owner')::oid]
      AND pg_get_expr(p.polqual,p.polrelid)='true'
      AND pg_get_expr(p.polwithcheck,p.polrelid)='dayu_shadow_o16._require_d2_economic_writer_v1(tenant_id)'
""")


def validate_readback_oids(conn: Connection, tables: Q0TableOids, policies: OpeningPolicyOids) -> None:
    """在调用者已固定的实际目录事务确认最小投影目标，任何 OID 或原生形状漂移均拒绝。"""
    if not conn.in_transaction():
        raise ShadowResearchInstallError("D.2 历史读回需要已验证的同库事务")
    if (
        conn.execute(_Q0_LIVE_ANCHORS, _table_parameters(tables)).one() != (True, True)
        or conn.execute(_POLICY_LIVE_ANCHORS, _policy_parameters(policies)).scalar_one() is not True
    ):
        raise ShadowResearchInstallError("D.2 历史读回目标关系、守卫或策略形状漂移")
