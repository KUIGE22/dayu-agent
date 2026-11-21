"""在独占 PostgreSQL 验收原 O16 三臂实际发布、只读和提交丢确认恢复。"""

from base64 import b64decode
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from json import loads
from os import defpath, environ
from pathlib import Path
from subprocess import DEVNULL, CompletedProcess, run
from sys import executable
from time import monotonic
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg.errors import ConnectionFailure, Error
from psycopg.sql import Identifier
from sqlalchemy import Connection, Engine, PoolProxiedConnection, create_engine, event, text
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage import postgres_shadow_o16 as runtime
from tests.integration.investment import o08_native_buy_execution_fixture as buy
from tests.integration.investment import o08_native_buy_policy_parents as parents
from tests.integration.investment import o08_policy_artifact_fixture as artifacts
from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_o08_protected_buy_execution as policy_fixture
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_o16_prerequisite_install as p1
from tests.integration.investment import test_b0_shadow_o16_q0_owner as q0
from tests.integration.investment import test_b0_shadow_r21_cohort_approval as r21
from tests.integration.investment import test_b0_shadow_research_continuation_worker as research
from tests.integration.investment.o16_opening_map_fixture import (
    OpeningLot,
    OpeningResourceIds,
    read_typed_funding_identity,
    read_typed_opening_manifests,
)
from tests.integration.investment.o16_r21_mark_fixture import (
    R21MarkFixture,
    R21ReferenceFixture,
    stage_r21_market_mark,
    stage_r21_prior_close,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_buy_claim_economic_inputs import seed_opening_for_portfolio
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters, SqlScalar
from utils import install_shadow_o16_runtime as install_runtime

pytestmark = pytest.mark.integration

_RUN_MODULE = "dayu.investment.storage.postgres_shadow_o16"
_RUN_DSN = "DAYU_SHADOW_O16_RUNTIME_DSN"
_NATIVE_COHORT_CLI_TIMEOUT_SECONDS = 360
_INSTALL_MODULE = "utils.install_shadow_o16_runtime"
_INSTALL_DSN = "DAYU_SHADOW_O16_RUNTIME_INSTALL_DSN"
_INSTALL_PREFIX = "SHADOW_O16_RUNTIME_INSTALLED"
_QUOTE_SIGNATURE = "dayu_platform.quote_pg_retained_canonical_string_v1(text)"
_QUOTE = text("""
    SELECT p.oid,p.prosrc,(pg_catalog.to_jsonb(p)-'prosrc')::text,pg_catalog.pg_get_functiondef(p.oid)
    FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
""")
_QUOTE_OLD_SHA = "6bc7fa610565948c489f0c37139fef2151396cfb7e91e80cac39323ccfc0d86b"
_QUOTE_NEW_SHA = "6cd84d32f63f15f9f1961e415b74990a35c27b31fd3a6a1f44cd4d36be06b4f3"
_QUOTE_PREFIX_MARKERS = text("""
    SELECT pg_catalog.obj_description(pg_catalog.to_regnamespace('dayu_o08_stage'),'pg_namespace'),
           pg_catalog.obj_description(pg_catalog.to_regnamespace('dayu_shadow_o16'),'pg_namespace'),
           pg_catalog.obj_description(pg_catalog.to_regnamespace('dayu_fill_control'),'pg_namespace'),
           pg_catalog.to_regprocedure('dayu_shadow_o16.read_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)'),
           pg_catalog.to_regprocedure(
               'dayu_shadow_o16.materialize_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)')
""")
_RUNTIME_READ_SIGNATURE = "dayu_shadow_o16.read_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)"
_QUOTE_COHORT_ROWS = ("dayu_platform.quant_artifacts", "dayu_platform.baseline_allocation_batches",
                      "dayu_platform.baseline_allocation_lines")
_QUOTE_NATIVE = "dayu_platform.quote_pg_retained_canonical_string_v1"
_QUOTE_ORACLE = "pg_temp.o16_original_quote"
_RO = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
_ARMS = o11._ARMS
_KEYS = phase._BATCH_KEY
_UNIT_JOIN = " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY)
_SCOPE_JOIN = " AND ".join(f"{key}=:{key}" for key in _KEYS)
_Q22 = text(f"SELECT b.*,xmin::text AS physical_version FROM dayu_platform.baseline_allocation_batches b WHERE {_SCOPE_JOIN}")
_Q23 = text(f"SELECT l.*,xmin::text AS physical_version FROM dayu_platform.baseline_allocation_lines l WHERE {_SCOPE_JOIN}")
_Q02 = text("""
    SELECT q.*,xmin::text AS physical_version FROM dayu_platform.quant_artifacts q
    WHERE tenant_id=:tenant_id AND artifact_id=CAST(:artifact AS uuid)
""")
_Q15 = text("""
    SELECT head_economic_commit_ordinal,head_economic_manifest_root_sha256,head_economic_commit_sha256,
           row_version,xmin::text FROM dayu_platform.shadow_portfolios
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)=
          (:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
""")
_Q22_KEY = "(:tenant_id,:baseline_allocation_batch_id,:baseline_version)"
_Q22_SCOPE = f"(tenant_id,baseline_allocation_batch_id,baseline_version)={_Q22_KEY}"
_Q22_RELATION, _Q23_RELATION = _QUOTE_COHORT_ROWS[1:]
_V2_DIGESTS = text(f"""
    SELECT d.baseline_sha256,d.line_sha256s
    FROM {_Q22_RELATION} b
    CROSS JOIN LATERAL dayu_platform._derive_o16_baseline_digests_v2(b,ARRAY(
        SELECT l FROM {_Q23_RELATION} l WHERE {_Q22_SCOPE} ORDER BY l.line_ordinal
    )) d
    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version)={_Q22_KEY}
""")
_HISTORICAL_LOT = text("""
    WITH capture AS (
        SELECT convert_from(q.inline_bytes,'UTF8')::json AS body
        FROM dayu_platform.quant_artifacts q
        WHERE (q.tenant_id,q.artifact_id,q.artifact_version)=(:tenant_id,:capture_id,1)
    ), retained AS (
        SELECT CASE WHEN NOT :omit_lot THEN c.body ELSE jsonb_set(c.body::jsonb,ARRAY['projection_receipts'],
            dayu_platform._o16_opening_rowset_v1(74,ARRAY(
                SELECT dayu_platform._encode_o16_opening_physical_row_v1(74,decoded.row_value)
                FROM dayu_shadow_o16._decode_history_rowset_v1(74,c.body->'projection_receipts')
                    WITH ORDINALITY decoded(row_value,ordinal)
                WHERE (decoded.row_value->>'projection_receipt_id')::uuid<>:lot_receipt
                ORDER BY decoded.ordinal
            ))::jsonb,false)::json END AS body
        FROM capture c
    ), opening AS (
        SELECT o.*, c.body FROM retained c
        CROSS JOIN dayu_platform.quant_policy_snapshots p
        CROSS JOIN LATERAL dayu_shadow_o16._read_history_opening_v1(
            :tenant_id,:experiment_id,:experiment_version,CAST(:experiment_config_sha256 AS char(64)),
            :arm_id,CAST(:arm_code AS varchar),:portfolio_id,:portfolio_version,CAST(:portfolio_sha256 AS char(64)),
            p,c.body
        ) o
        WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    )
    SELECT (dayu_shadow_o16._select_history_lot_v1(
        o.opening_commit,o.position_lots,o.transactions,o.postings,:security_id,:lot_size,
        ARRAY(
            SELECT native
            FROM dayu_shadow_o16._decode_history_rowset_v1(74,o.body->'projection_receipts') decoded(row_value)
            CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_projection_receipts,decoded.row_value) native
        )
    ))->>'kind' FROM opening o
""")
_OPENING_RELATIONS = ("shadow_portfolios", "shadow_cash_accounts", "shadow_position_lots")
_PORTFOLIO_SCOPE = """
    (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        = (:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
"""
_OPENING_LOCKS = text("""
    SELECT n.nspname || '.' || c.relname
    FROM pg_catalog.pg_locks lock JOIN pg_catalog.pg_class c ON c.oid=lock.relation
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    WHERE lock.pid=:pid AND lock.locktype='relation' AND lock.mode='RowShareLock' AND lock.granted
      AND n.nspname='dayu_platform' AND c.relname::text=ANY(:relations)
    ORDER BY 1
""")
_OPENING_PRIVILEGES = (
    ("shadow_portfolios", None, "SELECT"),
    ("shadow_portfolios", "row_version", "UPDATE"),
    ("shadow_cash_accounts", None, "SELECT"),
    ("shadow_position_lots", None, "SELECT"),
    ("shadow_position_lots", "row_version", "UPDATE"),
    ("shadow_ledger_transactions", None, "SELECT"),
    ("shadow_ledger_postings", None, "SELECT"),
    ("shadow_projection_receipts", None, "SELECT"),
    ("shadow_projection_receipts", None, "INSERT"),
    ("shadow_projection_receipts", "projection_receipt_sha256", "UPDATE"),
)
_OPENING_ACL = text("""
    SELECT c.relname,c.relacl::text,
           ARRAY(SELECT a.attacl::text FROM pg_catalog.pg_attribute a
                 WHERE a.attrelid=c.oid AND a.attnum>0 ORDER BY a.attnum)
    FROM pg_catalog.pg_class c
    WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:relations)
    ORDER BY c.relname
""")
_OPENING_MISSING_COLUMNS = text("""
    SELECT pg_catalog.quote_ident(a.attname)
    FROM pg_catalog.pg_attribute a
    WHERE a.attrelid=CAST(:relation AS regclass) AND a.attnum>0 AND NOT a.attisdropped
      AND (CAST(:column AS name) IS NULL OR a.attname=CAST(:column AS name))
      AND NOT pg_catalog.has_column_privilege(:owner,a.attrelid,a.attnum,:privilege)
    ORDER BY a.attnum
""")
_FEE: tuple[JsonValue, ...] = ({
    "component_key": "commission", "notional_rate": {"numerator": 0, "denominator": 1},
    "quantity_rate": {"numerator": 0, "denominator": 1}, "fixed_minor": 207,
    "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
},)


@dataclass(frozen=True, slots=True)
class _Inputs:
    """原生同证券行情、审核摘要和实际正价或缺价。"""

    market: buy.NativeBuyMarket
    mark: R21MarkFixture
    reference: R21ReferenceFixture
    price: int | None


@dataclass(frozen=True, slots=True)
class _Cohort:
    """实际 O16 入口 scope、准备就绪的原生成员和三臂开仓锚点。"""

    scope: Row
    members: tuple[r21._Member, ...]
    portfolios: tuple[Row, ...]
    market: buy.NativeBuyMarket


@dataclass(frozen=True, slots=True)
class _Committed:
    """三类原生输出的完整物理前后像，用于跨连接重放比较。"""

    batches: tuple[Row, ...]
    lines: tuple[Row, ...]
    artifacts: tuple[Row, ...]


@dataclass(frozen=True, slots=True)
class _Quote:
    """实际 PostgreSQL quote 例程的 OID、完整元数据与原定义。"""

    oid: int
    body: str
    metadata: str
    definition: str


class _RuntimeInstallCut(RuntimeError):
    """合成隔离装配在实际 quote 切换后发生的预期故障。"""


def _run(engine: Engine, module: str, dsn: str, args: list[str]) -> CompletedProcess[str]:
    """以真正独立子进程调用正式入口，返回进程状态及受限输出；超时和启动错误向上传播。"""
    url = engine.url.render_as_string(hide_password=False)
    if module != _RUN_MODULE:
        return r21._run(module, dsn, url, args)
    # 三臂首次发布含原编码写入与独立物理读回，原生隔离运行可能超过通用 CLI 的 120 秒。
    return run(
        [executable, "-B", "-m", module, *args],
        stdin=DEVNULL, capture_output=True, text=True, timeout=_NATIVE_COHORT_CLI_TIMEOUT_SECONDS,
        env={"PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1", dsn: url},
    )


def _run_install(admin: Engine, database: str, archive: Path, tenant: UUID) -> CompletedProcess[str]:
    """用实际隔离库、归档和租户调用独立安装 CLI，返回进程退出状态和输出。"""
    return _run(admin, _INSTALL_MODULE, _INSTALL_DSN, [
        "--database", database, "--archive-root", str(archive), "--tenant-id", str(tenant),
    ])


def _install(admin: Engine, database: str, archive: Path, tenant: UUID) -> str:
    """执行原 O16 runtime 安装并验证唯一摘要行，失败时抛断言。"""
    result = _run_install(admin, database, archive, tenant)
    assert result.returncode == 0, "O16 runtime installer refused reviewed synthetic predecessors"
    label, sep, digest = result.stdout.removesuffix("\n").partition(" ")
    assert (label, sep, len(digest)) == (_INSTALL_PREFIX, " ", 64) and set(digest) <= set("0123456789abcdef")
    return digest


def _command(engine: Engine, database: str, verb: str, scope: Row) -> CompletedProcess[str]:
    """把原七项 cohort 键交给受限独立 CLI，返回进程结果；缺字段或执行异常时失败。"""
    args = [verb, "--database", database]
    for key in _KEYS:
        args.extend(("--" + key.replace("_", "-"), str(scope[key])))
    return _run(engine, _RUN_MODULE, _RUN_DSN, args)


def _published_response(result: CompletedProcess[str], disposition: str) -> dict[str, JsonValue]:
    """只解析正式回执对象。进程失败、回执或结果不同则拒绝。"""
    assert result.returncode == 0, "O16 runtime command did not produce a committed readback"
    receipt: JsonValue = loads(result.stdout)
    assert isinstance(receipt, dict) and receipt["disposition"] == disposition
    return receipt


def _stage_sources(
    admin: Engine, tenant: UUID, monkeypatch: pytest.MonkeyPatch, reference_prices: tuple[int | None, ...],
) -> tuple[Row, tuple[_Inputs, ...]]:
    """从原 Genesis8、O02/O08 制作真实 W01/QP 与定序行情，不在此写 R21 审批。"""
    with admin.begin() as conn:
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    next_open = now.astimezone(timezone.utc) + timedelta(minutes=15)
    if (next_open + timedelta(seconds=3)).date() != next_open.date():
        next_open = next_open.replace(hour=0, minute=0, second=10, microsecond=0) + timedelta(days=1)
    cutoff = next_open.replace(hour=16, minute=0, second=1, microsecond=0) - timedelta(days=1)
    securities = tuple(uuid4() for _ in reference_prices)
    buy_weight = 600_000 if len(securities) == 1 else 300_000
    weights = tuple(sorted(zip(securities, (buy_weight, *([0] * (len(securities) - 1))), strict=True)))
    policy, _, _ = policy_fixture._commit_policy(
        admin, tenant, cutoff, next_open, monkeypatch, forward_reference=True,
        sell_fees=_FEE, lot_size=2, security_weights=weights,
    )
    inputs: list[_Inputs] = []
    for security, price in zip(securities, reference_prices, strict=True):
        market = buy.prepare_native_buy_market(admin, policy, security_id=security)
        inputs.append(_Inputs(
            market, stage_r21_market_mark(admin, market),
            stage_r21_prior_close(admin, market, price_minor=200 if price is None else price, absent=price is None),
            price,
        ))
    return policy, tuple(inputs)


def _stage_population(
    admin: Engine, tenant: UUID, policy: Row, inputs: tuple[_Inputs, ...],
) -> tuple[Row, tuple[r21._Member, ...], tuple[Row, ...]]:
    """以原 Q10 草稿和原生守卫写完整 C13 人口与槽，仅在真实 eligibility 写入后关批。"""
    first = inputs[0]
    population = parents.plan_native_buy_population()
    arms: tuple[Row, ...] = tuple({
        **phase._arm({}), "arm_code": arm, "cost_allocation_weight_ppm": 1_000_000 if arm == "Q0" else 0,
    } for arm in _ARMS)
    experiment, template = parents.attach_native_buy_policy_parents(
        admin, policy, first.market.security_id, market_quote=first.market.quote, population=population,
        planned_arms=arms, valuation_selection=first.mark.values,
        reference_selection=(first.reference.artifact, first.reference.manifest), persist_unit=False,
    )
    assert isinstance(window := first.market.window["execution_window_id"], str)
    units: list[Row] = []
    slots: list[Row] = []
    unit_root: list[JsonValue] = []
    slot_root: list[JsonValue] = []
    eligibility: list[str] = []
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        for ordinal, source in enumerate(inputs):
            security = source.market.security_id
            unit: Row = {**template, "unit_ordinal": ordinal, "security_id": security}
            if ordinal != 0:
                parents._seed_security(conn, security, "USD")
                stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                assert isinstance(stamp, datetime)
                evidence = parents._seed_unit_evidence_parents(
                    conn, source.market.quote, tenant, security, "USD", stamp,
                    quote_knowledge=parents._quote_knowledge(policy, source.market.quote),
                    assessment_funding=None, retained_evidence=None, valuation_selection=source.mark.values,
                    reference_selection=(source.reference.artifact, source.reference.manifest),
                )
                unit.update(evidence, **phase.snapshots._ids("unit"), candidate_id=uuid4(), created_at=stamp)
            assert isinstance(unit_digest := unit["unit_sha256"], str)
            units.append(unit)
            unit_root.append([ordinal, unit_digest])
            eligibility.append("INELIGIBLE" if source.price is None else "ELIGIBLE")
            if source.price is not None:
                for arm, key in zip(_ARMS, arms, strict=True):
                    digest = phase._named_digest(f"runtime-o16:{unit_digest}:{arm}")
                    slots.append({
                        **{field: unit[field] for field in phase._UNIT_KEY}, "arm_code": arm, "arm_id": key["arm_id"],
                        "execution_window_id": UUID(window), "decision_slot_id": uuid4(), "slot_sha256": digest,
                        "slot_policy_sha256": phase._named_digest(f"runtime-o16-slot:{arm}"), "created_at": unit["created_at"],
                    })
                    slot_root.append([arm, digest])
        ineligible = eligibility.count("INELIGIBLE")
        scope = {key: template[key] for key in _KEYS}
        batch: Row = {
            **scope, "expected_unit_count": len(units), "eligible_unit_count": len(units) - ineligible,
            "ineligible_unit_count": ineligible, "expected_slot_count": len(slots), "input_state": "MATERIALIZING",
            "batch_cutoff_at": template["created_at"], "execution_state": "OPEN",
            "ineligible_finalization_state": "DRAFT", "input_row_version": 0, "execution_row_version": 0,
            "ineligible_finalization_row_version": 0, "ineligible_expected_treatment_count": ineligible * len(_ARMS),
            "ineligible_expected_proposal_line_count": ineligible * len(_ARMS),
            "unit_manifest_root_sha256": codec._domain_hash(o11._UNIT_DOMAIN, codec._canonical(unit_root)),
            "slot_manifest_root_sha256": codec._domain_hash(o11._SLOT_DOMAIN, codec._canonical(slot_root)),
            "created_at": template["created_at"],
        }
        phase._insert(conn, phase._BATCHES, batch)
        for unit, status in zip(units, eligibility, strict=True):
            phase._insert(conn, phase._UNITS, unit)
            phase._seed_unit_eligibility(conn, unit, status, ineligible_reason="REFERENCE_QUOTE_MISSING")
        for slot in slots:
            phase._insert(conn, phase._SLOTS, slot)
        before = batch_guard.population._read_batch_projection(conn, batch)
        assert batch_guard._write_projection(conn, before, batch_guard._COMPLETE) == {**before, **batch_guard._COMPLETE}
        members: list[r21._Member] = []
        for unit, source in zip(units, inputs, strict=True):
            physical = dict(conn.execute(text(f"SELECT * FROM dayu_platform.quant_experiment_units WHERE {_UNIT_JOIN}"),
                                         unit).mappings().one())
            slot = conn.execute(r21._SLOT, unit).scalar_one_or_none()
            members.append(r21._Member(physical, slot, source.mark, source.reference))
    assert all(experiment[key] == scope[key] for key in phase._EXPERIMENT_KEY)
    return scope, tuple(members), arms


@contextmanager
def _temporary_opening_permissions(conn: Connection) -> Iterator[None]:
    """在合成开仓根事务重现既审 O44 的缺失权限，并在提交前精确恢复原 ACL。"""
    params = {"relations": sorted({relation for relation, _, _ in _OPENING_PRIVILEGES})}
    inherited = tuple(tuple(row) for row in conn.execute(_OPENING_ACL, params))
    granted: list[tuple[str, str]] = []
    for relation, column, privilege in _OPENING_PRIVILEGES:
        table = f"dayu_platform.{relation}"
        missing = conn.execute(_OPENING_MISSING_COLUMNS, {
            "owner": v6._OWNER, "relation": table, "column": column, "privilege": privilege,
        }).scalars().all()
        if missing:
            # 表级 REVOKE 也会移除原列授权。仅授予并撤回进入本事务时确实缺失的列。
            action = f"{privilege} ({','.join(missing)})"
            conn.exec_driver_sql(f"GRANT {action} ON TABLE {table} TO {v6._OWNER}")
            granted.append((action, table))
    yield
    # 开仓替换了 Q15 的合成占位引用。仍在同一事务内先执行全部待核约束，再恢复 ACL。
    conn.exec_driver_sql("SET CONSTRAINTS ALL IMMEDIATE")
    for action, table in reversed(granted):
        conn.exec_driver_sql(f"REVOKE {action} ON TABLE {table} FROM {v6._OWNER}")
    assert tuple(tuple(row) for row in conn.execute(_OPENING_ACL, params)) == inherited


def _stage_opening(
    admin: Engine, tenant: UUID, scope: Row, inputs: tuple[_Inputs, ...], arms: tuple[Row, ...],
    *, shared_opening_funding: bool = False,
) -> tuple[Row, ...]:
    """为 scope 的三臂生成 G02 和原开仓事实，共用资金时保留三套独立资源。"""
    market = inputs[0].market
    eligible = tuple(item for item in inputs if item.price is not None)
    missing = tuple(item for item in inputs if item.price is None)
    portfolios: list[Row] = []
    funding: dict[str, JsonValue] | None = None
    with admin.begin() as conn, _temporary_opening_permissions(conn):
        v6._tenant(conn, {"tenant": tenant})
        common_clock = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one() if shared_opening_funding else None
        for arm, member, sale_quantity in zip(_ARMS, arms, (10, 4, 8), strict=True):
            assert isinstance(arm_id := member["arm_id"], UUID)
            lots: list[OpeningLot] = []
            if len(eligible) == 2:
                quantity = 10 if shared_opening_funding else sale_quantity
                lots.append(OpeningLot(uuid4(), uuid4(), quantity, security_id=eligible[1].market.security_id))
            if missing and (shared_opening_funding or len(eligible) != 2 or arm == "Q0"):
                lots.append(OpeningLot(uuid4(), uuid4(), 5, security_id=missing[0].market.security_id))
            ids = OpeningResourceIds(uuid4(), uuid4(), tuple(lots))
            stamp = common_clock if shared_opening_funding else conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime) and stamp < market.next_open_at
            portfolio = buy._seed_portfolio(
                conn, scope, tenant, stamp, market, registered_arm_id=arm_id, registered_arm_code=arm, opening_ids=ids,
                shared_funding=funding,
            )
            buy._seed_opening_lots(conn, portfolio, ids.lots, market.security_id, market.cutoff_at.date().isoformat(), stamp)
            manifests = read_typed_opening_manifests(conn, portfolio)
            seed_opening_for_portfolio(
                conn, portfolio, balance=1000, opening_time=stamp, cash_account_id=ids.cash,
                cash_transaction_id=ids.cash_transaction, opening_manifests=manifests,
                lot_transactions=tuple((lot.lot, lot.transaction) for lot in ids.lots),
            )
            for lot in ids.lots:
                economic._append(conn, portfolio, economic._OPENING, subject_kind="LOT", subject_id=lot.lot,
                                 overrides={"manifest": manifests[1], "operation_time": stamp})
            if shared_opening_funding:
                actual_funding = read_typed_funding_identity(conn, portfolio)
                assert funding is None or funding == actual_funding
                funding = actual_funding
            portfolios.append(portfolio)
    return tuple(portfolios)


def _stage_cohort(
    admin: Engine, cold: Engine, reviewer: Engine, tenant: UUID, monkeypatch: pytest.MonkeyPatch,
    prices: tuple[int | None, ...], *, shared_opening_funding: bool = False,
) -> _Cohort:
    """构造并用真实受限审批 CLI 提交完整原始 cohort，返回实际合法的七键。"""
    policy, inputs = _stage_sources(admin, tenant, monkeypatch, prices)
    scope, members, arms = _stage_population(admin, tenant, policy, inputs)
    portfolios = _stage_opening(admin, tenant, scope, inputs, arms, shared_opening_funding=shared_opening_funding)
    for member in members:
        for reference in (False, True):
            approved = r21._approval_cli(reviewer, member.approval(reference=reference), reference=reference)
            r21._assert_committed(approved, cold, member, reference=reference)
    return _Cohort(scope, members, portfolios, inputs[0].market)


def _activate_q0(
    admin: Engine, cold: Engine, publisher: Engine, login: str, database: str,
    tenant: UUID, market: buy.NativeBuyMarket, temp: Path, *, version: int = 1,
) -> str:
    """经实际 owner 和真实 LOGIN 发布、逐来源审批并激活。返回原验证的配置哈希。"""
    candidate = q0._make_candidate(temp, tenant, market, version)
    config = q0._config_args(candidate)
    q0._receipt(q0._command(admin, database, tenant, "approve-release", config))
    q0._receipt(q0._command(publisher, database, tenant, "publish", config, publisher=True))
    for identity, raw in q0._canonical_closure(cold, tenant, market):
        q0._receipt(q0._command(admin, database, tenant, "approve-source", q0._source_args(temp, candidate, identity, raw)))
    expected = None if version == 1 else (1, version - 1, 1)
    q0._receipt(q0._command(publisher, database, tenant, "activate", q0._activate_args(candidate, expected), publisher=True))
    q0._assert_origin(cold, tenant, login, candidate, (True, 1))
    return candidate.digest


def _json_scalar(value: SqlScalar) -> JsonValue:
    """把物理标识映射到 JSON 原标量，遇到不适用于身份的字段时失败。"""
    if isinstance(value, UUID):
        return str(value)
    assert value is None or isinstance(value, (str, int, bool))
    return value


def _identity(row: Row, keys: tuple[str, ...]) -> dict[str, JsonValue]:
    """提取物理输出的指定标识字段，缺少列或原类型不符时失败。"""
    return {key: _json_scalar(row[key]) for key in keys}


def _artifact_receipt(row: Row) -> dict[str, JsonValue]:
    """从原物理 Q02 记录重新构造 API 身份和原始字节 SHA。"""
    assert isinstance(raw := row["inline_bytes"], bytes) and isinstance(receipt := row["producer_receipt_bytes"], bytes)
    assert (row["state"], row["row_version"], row["created_at"]) == ("SEALED", 2, row["sealed_at"])
    assert sha256(receipt).hexdigest() == row["producer_receipt_sha256"]
    return {
        **_identity(row, (
            "tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version",
            "state", "producer_receipt_schema_name", "producer_receipt_schema_version", "producer_receipt_sha256",
        )),
        "inline_bytes_sha256": sha256(raw).hexdigest(),
    }


def _issuance(row: Row) -> tuple[bytes, str]:
    """从原 Q02 读取规范 producer 回执，返回实际发行前像和原声明摘要。"""
    assert isinstance(raw := row["producer_receipt_bytes"], bytes)
    receipt: JsonValue = loads(raw)
    assert isinstance(receipt, dict) and codec._canonical(receipt) == raw
    assert isinstance(auth := receipt["authentication"], dict)
    assert isinstance(encoded := auth["execution_bytes_base64"], str)
    assert isinstance(digest := auth["authority_binding_sha256"], str)
    return b64decode(encoded, validate=True), digest


def _observe(cold: Engine, cohort: _Cohort) -> _Committed:
    """从新物理 RR READ ONLY 读取该 scope 的原 Q22、Q23 及其两个确切 Q02 全像。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        bodies = {row["arm_code"]: dict(row) for row in conn.execute(_Q22, cohort.scope).mappings()}
        assert len(bodies) in (0, 3)
        batches = tuple(bodies[arm] for arm in _ARMS if arm in bodies)
        raw_lines: list[Row] = [dict(row) for row in conn.execute(_Q23, cohort.scope).mappings()]
        lines = tuple(sorted(raw_lines, key=lambda entry: (_ARMS.index(str(entry["arm_code"])), int(str(entry["line_ordinal"])))))
        artifacts: list[Row] = []
        for batch in batches:
            baseline = dict(conn.execute(_Q02, {
                **cohort.scope, "artifact": batch["baseline_input_artifact_id"],
            }).mappings().one())
            assert isinstance(baseline_raw := baseline["inline_bytes"], bytes)
            document: JsonValue = loads(baseline_raw)
            assert isinstance(document, dict) and isinstance(own := document["own_economic_capture"], dict)
            assert isinstance(capture_id := own["artifact_id"], str)
            capture = dict(conn.execute(_Q02, {**cohort.scope, "artifact": capture_id}).mappings().one())
            artifacts.extend((baseline, capture))
        return _Committed(batches, lines, tuple(artifacts))


def _verify_published(
    cold: Engine, cohort: _Cohort, committed: _Committed, response: dict[str, JsonValue],
    *, shared_opening_funding: bool = False,
) -> None:
    """对照 SQL 实物逐项比对产品回执、原数值支路和两份发行前像。"""
    assert len(committed.batches) == 3 and len(committed.artifacts) == 6
    count = len(cohort.members)
    assert len(committed.lines) == 3 * count
    unit_fields = ("unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id")
    arm_fields = ("arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256",
                  "baseline_allocation_batch_id", "baseline_version", "baseline_sha256")
    expected_arms: list[JsonValue] = []
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        for offset, (batch, portfolio) in enumerate(zip(committed.batches, cohort.portfolios, strict=True)):
            assert (batch["state"], batch["row_version"], batch["expected_line_count"]) == ("SEALED", 1, count)
            assert batch["portfolio_id"] == portfolio["portfolio_id"]
            rows = committed.lines[offset * count : (offset + 1) * count]
            assert [(line["line_ordinal"], line["baseline_sha256"]) for line in rows] == [
                (ordinal, batch["baseline_sha256"]) for ordinal in range(count)
            ]
            for line, member in zip(rows, cohort.members, strict=True):
                assert _identity(line, unit_fields) == _identity(member.unit, unit_fields)

            baseline, capture = committed.artifacts[offset * 2 : (offset + 1) * 2]
            assert baseline["schema_name"] == "investment.baseline-input-snapshot"
            assert capture["schema_name"] == "investment.own-economic-capture"
            assert isinstance(raw := baseline["inline_bytes"], bytes)
            document: JsonValue = loads(raw)
            assert isinstance(document, dict) and isinstance(unit_documents := document["units"], list)
            assert len(unit_documents) == count
            if count == 3:
                sales = 10 if shared_opening_funding else (10, 4, 8)[offset]
                nav = 4000 if shared_opening_funding else (4000, 1800, 2600)[offset]
                assert document["derived_nav_minor"] == nav
                assert [(line["side"], line["delta_quantity"], line["required_cash_minor"]) for line in rows] == [
                    ("BUY", 2, 400), ("SELL", -sales, 207), ("HOLD", 0, 0),
                ]
            else:
                assert rows[0]["side"] == "BUY" and rows[0]["delta_quantity"] == 2
            if count > 1:
                assert rows[-1]["no_trade_reason"] == "UNIT_INELIGIBLE" and rows[-1]["reference_price_minor"] is None

            scope_doc = _identity(batch, (*_KEYS, *arm_fields[:-1]))
            units = [_json_scalar(cohort.members[0].unit[field]) for field in unit_fields]
            if count == 1:
                baseline_issuance: list[JsonValue] = [scope_doc, *units, _json_scalar(batch["input_fingerprint"])]
                capture_issuance: list[JsonValue] = [
                    *(_json_scalar(batch[field]) for field in _KEYS), *units,
                    *(_json_scalar(batch[field]) for field in ("portfolio_id", "portfolio_version", "portfolio_sha256")),
                ]
            else:
                baseline_issuance = [scope_doc, "C13", _json_scalar(batch["input_fingerprint"])]
                capture_issuance = ["C13", scope_doc]
            baseline_bytes = codec._canonical(baseline_issuance)
            capture_bytes = codec._canonical(capture_issuance)
            assert _issuance(baseline) == (
                baseline_bytes, codec._domain_hash("DAYU_STAGED_O16_BASELINE_ISSUANCE_V1", baseline_bytes),
            )
            capture_digest = codec._domain_hash("DAYU_STAGED_O16_CAPTURE_ISSUANCE_V1", capture_bytes)
            assert _issuance(capture) == (capture_bytes, capture_digest)
            assert conn.execute(text("""
                SELECT dayu_platform._economic_uuid_v1_internal(convert_to(:identity,'UTF8'))
            """), {"identity": f"O16_OWN_ECONOMIC_CAPTURE_V1:{capture_digest}"}).scalar_one() == capture["artifact_id"]
            api_lines: list[JsonValue] = [
                _identity(row, ("line_ordinal", "line_sha256", *unit_fields, "side")) for row in rows
            ]
            expected_arms.append({
                **_identity(batch, arm_fields), "lines": api_lines,
                "baseline_input": _artifact_receipt(baseline), "own_capture": _artifact_receipt(capture),
            })
    assert response == {"disposition": "FOUND", "receipt": {"arms": expected_arms}}


def _economic(cold: Engine, cohort: _Cohort) -> tuple[tuple[SqlScalar, ...], ...]:
    """独立读取三臂旧 Q15 头和物理版本，禁止基线本身偷偷改变经济。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        return tuple(tuple(conn.execute(_Q15, portfolio).one()) for portfolio in cohort.portfolios)


def _native_request(scope: Row) -> runtime.CohortRequest:
    """从实际 PostgreSQL 七键构建 API 请求，物理类型漂移时失败。"""
    tenant, experiment, experiment_v, experiment_sha, batch, batch_v, batch_sha = (scope[key] for key in _KEYS)
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID) and isinstance(batch, UUID)
    assert type(experiment_v) is int and type(batch_v) is int
    assert isinstance(experiment_sha, str) and isinstance(batch_sha, str)
    return runtime.CohortRequest(tenant, experiment, experiment_v, experiment_sha, batch, batch_v, batch_sha)


def _ack_lost(
    monkeypatch: pytest.MonkeyPatch, runner: Engine, cold: Engine, database: str, cohort: _Cohort,
) -> runtime.CohortReadback:
    """真实 COMMIT 完成后失去连接，由产品入口重新读取实际版本。仅在本用例执行写入时注入。"""
    committed_pids: list[int] = []
    observer_pids: list[int] = []
    original_commit = runner.dialect.do_commit

    def commit_then_disconnect(connection: PoolProxiedConnection) -> None:
        """保留已完成的原 COMMIT，从不同后端见证实体后报告连接丢失。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        original_commit(connection)
        committed_pids.append(pid)
        with cold.begin() as observer:
            observer.exec_driver_sql(_RO)
            new_pid = observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(new_pid, int) and new_pid != pid
            observer_pids.append(new_pid)
            assert len(observer.execute(_Q22, cohort.scope).all()) == 3
        driver.close()
        raise ConnectionFailure("synthetic O16 post-commit ACK loss")

    with monkeypatch.context() as patch:
        patch.setattr(runner.dialect, "do_commit", commit_then_disconnect)
        confirmed = runtime.materialize_cohort(runner, _native_request(cohort.scope), database=database)
    assert len(committed_pids) == len(observer_pids) == 1
    assert confirmed.disposition == "FOUND"
    return confirmed


def _assert_db_refusal(error: DBAPIError, state: str, primary: str) -> None:
    """要求真实下层 SQLSTATE 和预期原生诊断同时匹配。"""
    cause = error.orig
    assert isinstance(cause, Error) and (cause.sqlstate, cause.diag.message_primary) == (state, primary)


def _verify_opening_locking(cold: Engine, runner: Engine, database: str, cohort: _Cohort) -> None:
    """用真实 O16 写根事务持锁，由独立后端在原开仓实体上逐行见证后回滚。

    Args:
        cold: 隔离管理后端连接工厂。
        runner: 真实受限 O16 登录的独立连接工厂。
        database: 预期隔离数据库。
        cohort: 同键全部已持久合成开仓。
    Returns:
        无。函数退出关闭写连接并回滚探针发布。
    Raises:
        AssertionError: 真实端点或任一行锁证据不符。
    """
    roots = tuple(f"dayu_platform.{relation}" for relation in _OPENING_RELATIONS)
    with runner.connect() as writer, cold.connect() as probe:
        result = runtime._cohort_operation(writer, _native_request(cohort.scope), database=database, write=True)
        assert result.disposition == "FOUND" and writer.in_transaction()
        pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert probe.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != pid
        locks = probe.execute(_OPENING_LOCKS, {"pid": pid, "relations": list(_OPENING_RELATIONS)}).scalars()
        assert tuple(locks) == tuple(sorted(roots))
        for relation, root in zip(_OPENING_RELATIONS, roots, strict=True):
            select = f"SELECT ctid::text FROM {root} WHERE {_PORTFOLIO_SCOPE}"
            nowait = text(select + " AND ctid=CAST(:observed_tid AS tid) FOR UPDATE NOWAIT")
            for keys in cohort.portfolios:
                tids = probe.execute(text(select), keys).scalars().all()
                assert tids
                if relation != "shadow_position_lots":
                    assert len(tids) == 1
                for tid in tids:
                    with pytest.raises(DBAPIError) as refused, probe.begin_nested():
                        probe.execute(nowait, {**keys, "observed_tid": tid}).one()
                    _assert_db_refusal(refused.value, "55P03", f'could not obtain lock on row in relation "{relation}"')


def _verify_opening_write_refusal(
    admin: Engine, cold: Engine, runner: Engine, tenant: UUID, cohort: _Cohort,
) -> None:
    """用两种真实性登录经同一合成 definer 验证三表的仅锁拒写，并撤除探针。

    Args:
        admin: 创建和撤除一次性探针的隔离管理引擎。
        cold: 独立验证物理全行及 xmin 的引擎。
        runner: 原 O16 真实受限登录。
        tenant: 原 cohort 的隔离合成租户。
        cohort: 探针精确匹配的开仓组合。
    Returns:
        无。探针及其独立登录均在退出时清理。
    Raises:
        AssertionError: ACL、RLS 诊断或撤除后持久数据不符。
    """
    roots = tuple(f"dayu_platform.{relation}" for relation in _OPENING_RELATIONS)
    before = q0._rows(cold, tenant, roots)
    assert all(before.values())
    assert (runner_login := runner.url.username) is not None
    suffix = uuid4().hex
    schema, unrelated_login = f"test_o16_{suffix}", f"dayu_o16_probe_{suffix}"
    name = f"{schema}.update_opening_sentinel"
    signature = f"{name}(integer,uuid,uuid,bigint,character,name)"
    branches = "\n".join(
        f"""WHEN {target} THEN
            IF NOT pg_catalog.row_security_active('{root}'::regclass)
               OR NOT pg_catalog.has_column_privilege(current_user,'{root}','row_version','UPDATE')
               OR NOT pg_catalog.has_column_privilege(current_user,'{root}','row_version','SELECT')
               OR pg_catalog.has_table_privilege(current_user,'{root}','UPDATE') THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_TEST_SENTINEL_PRECONDITION';
            END IF;
            UPDATE {root} SET row_version=row_version
            WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
                = (p_tenant,p_portfolio,p_version,p_sha);
        """
        for target, root in enumerate(roots)
    )
    unrelated = r21._login(admin, unrelated_login)
    try:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"""
                CREATE SCHEMA {schema};
                REVOKE ALL ON SCHEMA {schema} FROM PUBLIC;
                CREATE FUNCTION {name}(p_target integer,p_tenant uuid,p_portfolio uuid,p_version bigint,
                                      p_sha character,p_expected_login name)
                RETURNS void LANGUAGE plpgsql SECURITY DEFINER
                SET search_path=pg_catalog,pg_temp SET row_security=on AS $probe$
                BEGIN
                    IF current_user<>'{v6._OWNER}' OR session_user<>p_expected_login THEN
                        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_TEST_SENTINEL_IDENTITY';
                    END IF;
                    PERFORM pg_catalog.set_config('app.tenant_id',p_tenant::text,true);
                    CASE p_target
                        {branches}
                        ELSE RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_TEST_SENTINEL_TARGET';
                    END CASE;
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_TEST_SENTINEL_UPDATE_DID_NOT_RAISE';
                END;
                $probe$;
                ALTER FUNCTION {signature} OWNER TO {v6._OWNER};
                REVOKE ALL ON FUNCTION {signature} FROM PUBLIC;
                GRANT USAGE ON SCHEMA {schema} TO "{runner_login}","{unrelated_login}";
                GRANT EXECUTE ON FUNCTION {signature} TO "{runner_login}","{unrelated_login}";
            """, execution_options={"no_parameters": True})
        invoke = text(f"""
            SELECT {name}(:target,:tenant_id,:portfolio_id,:portfolio_version,
                          CAST(:portfolio_sha256 AS character(64)),CAST(:login AS name))
        """)
        for actor, login in ((runner, runner_login), (unrelated, unrelated_login)):
            with actor.begin() as conn:
                assert tuple(conn.exec_driver_sql("SELECT session_user,current_user").one()) == (login, login)
                for target, relation in enumerate(_OPENING_RELATIONS):
                    with pytest.raises(DBAPIError) as refused, conn.begin_nested():
                        conn.execute(invoke, {**cohort.portfolios[0], "target": target, "login": login}).one()
                    _assert_db_refusal(
                        refused.value, "42501",
                        f'new row violates row-level security policy "o16_opening_owner_lock_only_v1" for table "{relation}"',
                    )
    finally:
        unrelated.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION IF EXISTS {signature}")
            conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema}")
            conn.exec_driver_sql(f'DROP ROLE "{unrelated_login}"')
    assert q0._rows(cold, tenant, roots) == before


def _a2_write_cut(admin: Engine, cold: Engine, runner: Engine, database: str, tenant: UUID, cohort: _Cohort) -> None:
    """在实际 A2 第三行前拒绝原插入，独立连接验证三个臂和六件工件整体回滚。"""
    relations = ("dayu_platform.quant_artifacts", "dayu_platform.baseline_allocation_batches",
                 "dayu_platform.baseline_allocation_lines")
    before = q0._rows(cold, tenant, relations)
    with admin.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._test_o16_native_a2_cut_v1() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
              IF NEW.arm_code='A2' AND NEW.line_ordinal=2 THEN
                IF (SELECT count(*) FROM dayu_platform.baseline_allocation_batches b
                    WHERE (b.tenant_id,b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)=
                          (NEW.tenant_id,NEW.decision_batch_id,NEW.decision_batch_version,NEW.decision_batch_sha256)
                    AND b.state='SEALED' AND b.arm_code IN ('Q0','A1'))<>2
                   OR (SELECT count(*) FROM dayu_platform.baseline_allocation_lines l
                       WHERE (l.tenant_id,l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256)=
                             (NEW.tenant_id,NEW.decision_batch_id,NEW.decision_batch_version,NEW.decision_batch_sha256)
                       AND l.arm_code='A2')<>2 THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_A2_PREDECESSOR_NOT_REACHED';
                END IF;
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_ACTUAL_A2_LAST_LINE_CUT';
              END IF;
              RETURN NEW;
            END;
            $probe$;
            CREATE TRIGGER test_o16_native_a2_cut_v1 BEFORE INSERT ON dayu_platform.baseline_allocation_lines
            FOR EACH ROW EXECUTE FUNCTION dayu_platform._test_o16_native_a2_cut_v1()
        """, execution_options={"no_parameters": True})
    try:
        with pytest.raises(DBAPIError) as failed:
            runtime.materialize_cohort(runner, _native_request(cohort.scope), database=database)
        _assert_db_refusal(failed.value, "23514", "O16_ACTUAL_A2_LAST_LINE_CUT")
        assert q0._rows(cold, tenant, relations) == before
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql("DROP TRIGGER test_o16_native_a2_cut_v1 ON dayu_platform.baseline_allocation_lines")
            conn.exec_driver_sql("DROP FUNCTION dayu_platform._test_o16_native_a2_cut_v1()")


def _disabled_and_zero_reference(
    admin: Engine, cold: Engine, runner: Engine, database: str, tenant: UUID,
    settled: _Cohort, unmaterialized: _Cohort, zero_price: _Cohort, receipt: dict[str, JsonValue],
) -> None:
    """核实 disabled 允许完整历史而拒绝新写，恢复 active 后使零价抵达原分配拒绝。"""
    unchanged = _observe(cold, settled)
    with admin.begin() as conn:
        assert conn.execute(r21._SET_STATUS, {"tenant": tenant, "status": "disabled"}).rowcount == 1
    try:
        for operation in ("read", "materialize"):
            assert _published_response(_command(runner, database, operation, settled.scope), "FOUND") == receipt
            r21._assert_cli_refused(_command(runner, database, operation, unmaterialized.scope))
        assert _observe(cold, settled) == unchanged
        assert _observe(cold, unmaterialized) == _Committed((), (), ())
    finally:
        with admin.begin() as conn:
            assert conn.execute(r21._SET_STATUS, {"tenant": tenant, "status": "active"}).rowcount == 1
    before = q0._rows(cold, tenant, ("dayu_platform.quant_artifacts", "dayu_platform.baseline_allocation_batches",
                                    "dayu_platform.baseline_allocation_lines"))
    with pytest.raises(DBAPIError) as failed:
        runtime.materialize_cohort(runner, _native_request(zero_price.scope), database=database)
    _assert_db_refusal(failed.value, "23514", "O16_BASELINE_REFERENCE_UNAVAILABLE")
    assert q0._rows(cold, tenant, tuple(before)) == before


def _verify_wrong_physical_database(
    cluster: research.PlatformCluster, runner: Engine, database: str, cohort: _Cohort,
) -> None:
    """在同一独占集群用真实 URI dbname 覆盖路径库，验证端点违规在例程前失败。

    Args:
        cluster: 仅包含该合成测试资源的物理实例。
        runner: 真实 O16 登录的 Engine。
        database: URL 路径声明、产品验证预期的原数据库名。
        cohort: 实际已建立的原七键。
    Returns:
        无。创建的第二个空库在退出时清理。
    Raises:
        AssertionError: 物理转向、拒绝类型或实际 SQL 边界不符。
    """
    other = f"dayu_o16_discarded_{uuid4().hex}"
    research._create_database(cluster.bootstrap_dsn, other)
    statements: list[tuple[str, str]] = []
    mistaken = create_engine(runner.url.update_query_dict({"dbname": other}), poolclass=NullPool, hide_parameters=True)

    def observe(
        connection: Connection, _cursor: DBAPICursor, statement: str, _parameters: SqlParameters,
        _context: ExecutionContext | None, _executemany: bool,
    ) -> None:
        """仅记在实际 psycopg 后端发出的 SQL 和物理库名。"""
        driver = connection.connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        statements.append((driver.info.dbname, statement.lower()))

    try:
        assert mistaken.url.database == database
        with mistaken.connect() as conn:
            assert conn.exec_driver_sql("SELECT current_database()").scalar_one() == other
        event.listen(mistaken, "before_cursor_execute", observe)
        try:
            request = _native_request(cohort.scope)
            for operation in (runtime.read_cohort, runtime.materialize_cohort):
                statements.clear()
                with pytest.raises(ValueError):
                    operation(mistaken, request, database=database)
                assert any("current_database(" in statement for _, statement in statements)
                assert all(name == other and "dayu_shadow_o16." not in statement for name, statement in statements)
        finally:
            event.remove(mistaken, "before_cursor_execute", observe)
    finally:
        mistaken.dispose()
        research._drop_database(cluster.bootstrap_dsn, other)


def _verify_same_scope_orphan(
    admin: Engine, cold: Engine, runner: Engine, database: str,
    cohort: _Cohort, confirmed: _Committed, other_cohort: _Cohort,
) -> None:
    """加入原 inline bytes 加坏发行的精确七键孤儿，比较同域和异域实际读写。

    Args:
        admin: 在独占库注入单个原生 Q02 的管理引擎。
        cold: 从独立 RR 只读后端核物理行的引擎。
        runner: 原 O16 登录。
        database: 原数据库名。
        cohort: 被注入孤儿的原七键。
        confirmed: 插入前完整且经验证的同键六工件、三臂回执。
        other_cohort: 同租户的另一完整合法 cohort。
    Returns:
        无。故障行与独占测试库一同清理。
    Raises:
        AssertionError: 原字节、物理故障或同/异域验证的实物结果不符。
    """
    source = confirmed.artifacts[0]
    assert source["schema_name"] == "investment.baseline-input-snapshot"
    assert isinstance(inline := source["inline_bytes"], bytes) and isinstance(raw := source["producer_receipt_bytes"], bytes)
    scoping: JsonValue = loads(_issuance(source)[0])
    assert isinstance(scoping, list) and isinstance(keys := scoping[0], dict)
    assert {key: keys[key] for key in _KEYS} == _identity(cohort.scope, _KEYS)
    receipt: JsonValue = loads(raw)
    assert isinstance(receipt, dict) and isinstance(auth := receipt["authentication"], dict)
    auth["execution_bytes_base64"] = "#"
    malformed = codec._canonical(receipt)
    orphan_id = uuid4()
    orphan: Row = {**source, "artifact_id": orphan_id, "producer_receipt_bytes": malformed,
                   "producer_receipt_sha256": sha256(malformed).hexdigest()}
    request, other_request = (_native_request(target.scope) for target in (cohort, other_cohort))
    other = runtime.read_cohort(runner, other_request, database=database)
    assert other.disposition == "FOUND"
    with admin.begin() as txn:
        txn.execute(artifacts._INSERT, orphan)
    with cold.begin() as txn:
        txn.exec_driver_sql(_RO)
        stored = dict(txn.execute(_Q02, {**cohort.scope, "artifact": orphan_id}).mappings().one())
        assert (stored["inline_bytes"], stored["producer_receipt_bytes"]) == (inline, malformed)
        assert stored["artifact_content_sha256"] == source["artifact_content_sha256"]
    assert runtime.read_cohort(runner, request, database=database) == runtime.CohortReadback("CONFLICT")
    with pytest.raises(runtime.CohortConflictError):
        runtime.materialize_cohort(runner, request, database=database)
    assert runtime.read_cohort(runner, other_request, database=database) == other
    assert _observe(cold, cohort) == confirmed
    with cold.begin() as txn:
        txn.exec_driver_sql(_RO)
        assert dict(txn.execute(_Q02, {**cohort.scope, "artifact": orphan_id}).mappings().one()) == stored


def _verify_runtime_sql_fence(admin: Engine, runner: Engine, reviewer: Engine, cohort: _Cohort) -> None:
    """从真实两个登录直接调用两道 SQL 门并核对事务、角色与租户的拒绝诊断。"""
    login = runner.url.username
    assert isinstance(login, str)
    foreign_tenant = uuid4()
    with admin.begin() as conn:
        conn.execute(r21._ACTIVE_ORG, {"tenant": foreign_tenant, "slug": f"o16-foreign-{foreign_tenant.hex}"})
    for statement, mode, verb in (
        (runtime._COHORT_READ, "READ ONLY", "read"),
        (runtime._COHORT_WRITE, "READ WRITE", "materialize"),
    ):
        for isolation, access in (
            ("READ COMMITTED", mode),
            ("REPEATABLE READ", "READ WRITE" if mode == "READ ONLY" else "READ ONLY"),
        ):
            with pytest.raises(DBAPIError) as error, runner.begin() as conn:
                conn.exec_driver_sql(f"SET TRANSACTION ISOLATION LEVEL {isolation}, {access}")
                conn.execute(statement, cohort.scope).one()
            _assert_db_refusal(error.value, "25001", "SHADOW_O16_RUNTIME_TRANSACTION_INVALID")
        with pytest.raises(DBAPIError) as error, reviewer.begin() as conn:
            conn.exec_driver_sql(f"SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, {mode}")
            conn.execute(statement, cohort.scope).one()
        _assert_db_refusal(error.value, "42501", f"permission denied for function {verb}_cohort_v1")
        with pytest.raises(DBAPIError) as error, runner.begin() as conn:
            conn.exec_driver_sql(f"SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, {mode}")
            v6._tenant(conn, {"tenant": foreign_tenant})
            conn.execute(statement, {**cohort.scope, "tenant_id": foreign_tenant}).one()
        _assert_db_refusal(error.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
        with pytest.raises(DBAPIError) as error, runner.begin() as conn:
            conn.exec_driver_sql(f"SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, {mode}")
            conn.exec_driver_sql(f"SET LOCAL ROLE {Identifier(login).as_string()}")
            conn.execute(statement, cohort.scope).one()
        _assert_db_refusal(error.value, "42501", "SHADOW_AUTHORIZATION_DENIED")


def _forge_baseline_hold(conn: Connection, original: Row, key: Row) -> None:
    """在可撤回的合成前像中改 BUY 为 HOLD，从原 V2 计算并复验全部父子摘要。"""
    assert original["side"] == "BUY"
    changed = conn.execute(text(f"""
        UPDATE {_Q23_RELATION}
        SET baseline_target_quantity=current_quantity,delta_quantity=0,side='HOLD',risk_direction='NEUTRAL',
            required_cash_minor=0,no_trade_reason='UNCHANGED'
        WHERE {_Q22_SCOPE} AND line_ordinal=:line_ordinal AND side='BUY'
        RETURNING line_ordinal
    """), {**key, "line_ordinal": original["line_ordinal"]}).scalar_one()
    assert changed == original["line_ordinal"]
    digest, lines = conn.execute(_V2_DIGESTS, key).one()
    assert isinstance(digest, str) and digest != original["baseline_sha256"]
    assert isinstance(lines, list) and all(isinstance(line, str) for line in lines)
    assert conn.execute(text(f"""
        UPDATE {_Q22_RELATION} SET baseline_sha256=:digest WHERE {_Q22_SCOPE}
        RETURNING baseline_sha256
    """), {**key, "digest": digest}).scalar_one() == digest
    for ordinal, line_digest in enumerate(lines):
        assert conn.execute(text(f"""
            UPDATE {_Q23_RELATION} SET baseline_sha256=:digest,line_sha256=:line_digest
            WHERE {_Q22_SCOPE} AND line_ordinal=:ordinal RETURNING line_sha256
        """), {**key, "digest": digest, "line_digest": line_digest, "ordinal": ordinal}).scalar_one() == line_digest
    assert tuple(conn.execute(_V2_DIGESTS, key).one()) == (digest, lines)


def _verify_history_faults(admin: Engine, cold: Engine, runner: Engine, cohort: _Cohort, retained: _Committed) -> None:
    """每项损坏只在回滚根内可见，用真实写门的历史检查拒绝并从新连接复验全像。"""
    login = runner.url.username
    assert isinstance(login, str)
    key = {field: retained.batches[0][field] for field in ("tenant_id", "baseline_allocation_batch_id", "baseline_version")}
    alternate = retained.artifacts[2]
    assert alternate["schema_name"] == retained.artifacts[0]["schema_name"] == "investment.baseline-input-snapshot"
    q02_key = {**cohort.scope, "artifact": retained.artifacts[0]["artifact_id"]}
    mark = cohort.members[0].unit
    for fault in ("half-set", "wrong-artifact", "rehashed-hold", "missing-review"):
        with admin.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ WRITE")
            if fault == "half-set":
                conn.exec_driver_sql(f"ALTER TABLE {_Q23_RELATION} DISABLE TRIGGER USER")
                assert conn.execute(text(f"""
                    DELETE FROM {_Q23_RELATION} WHERE {_Q22_SCOPE} AND line_ordinal=0 RETURNING line_ordinal
                """), key).scalar_one() == 0
            elif fault == "wrong-artifact":
                conn.exec_driver_sql(f"ALTER TABLE {_Q22_RELATION} DISABLE TRIGGER USER")
                replacement = {**key, "wrong_id": alternate["artifact_id"], "wrong_sha": alternate["artifact_content_sha256"]}
                assert conn.execute(text(f"""
                    UPDATE {_Q22_RELATION}
                    SET baseline_input_artifact_id=:wrong_id,baseline_input_artifact_content_sha256=:wrong_sha
                    WHERE {_Q22_SCOPE} RETURNING baseline_input_artifact_id
                """), replacement).scalar_one() == alternate["artifact_id"]
            elif fault == "rehashed-hold":
                # Q23 外键把旧父摘要纳入键。保留普通 CHECK，单个回滚根内暂置触发器以构造已重哈希反例。
                for relation in (_Q22_RELATION, _Q23_RELATION):
                    conn.exec_driver_sql(f"ALTER TABLE {relation} DISABLE TRIGGER ALL")
                _forge_baseline_hold(conn, retained.lines[0], key)
            else:
                conn.exec_driver_sql("""
                    ALTER TABLE dayu_platform.staged_r21_mark_approvals_v1
                    DISABLE TRIGGER staged_r21_mark_no_change_v1
                """)
                assert conn.execute(text("""
                    DELETE FROM dayu_platform.staged_r21_mark_approvals_v1
                    WHERE (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256)
                        =(:tenant_id,:valuation_snapshot_id,:valuation_snapshot_version,:valuation_snapshot_sha256)
                    RETURNING valuation_snapshot_id
                """), mark).scalar_one() == mark["valuation_snapshot_id"]

            assert dict(conn.execute(_Q02, q02_key).mappings().one()) == retained.artifacts[0]
            # 切换当前根的认证身份可以让真实 O16 写门看到未提交的损坏，同时不向独立租户连接公开。
            conn.exec_driver_sql(f"SET LOCAL SESSION AUTHORIZATION {Identifier(login).as_string()}")
            assert tuple(conn.exec_driver_sql("SELECT session_user,current_user,current_setting('role')").one()) == (
                login, login, "none",
            )
            assert tuple(conn.execute(runtime._COHORT_WRITE, cohort.scope).one()) == ("CONFLICT", None), fault
            conn.rollback()
        assert _observe(cold, cohort) == retained, fault


def _verify_missing_historical_lot(cold: Engine, cohort: _Cohort, retained: _Committed) -> None:
    """让原历史开仓和选仓函数拒绝已重算行集摘要的缺失 LOT 观察，实物 Q74 保持原样。"""
    params = dict(retained.batches[0])
    sold = next(line for line in retained.lines if line["arm_code"] == "Q0" and line["side"] == "SELL")
    lot_size = sold["lot_size"]
    assert isinstance(lot_size, (int, Decimal)) and lot_size > 0 and lot_size == int(lot_size)
    params.update(capture_id=retained.artifacts[1]["artifact_id"], security_id=sold["security_id"], lot_size=int(lot_size))
    live = text("""
        SELECT r.*,xmin::text AS physical_version
        FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version,r.lot_security_id,r.subject_kind)
            =(:tenant_id,:portfolio_id,:portfolio_version,:security_id,'LOT')
    """)
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        lot = dict(conn.execute(live, params).mappings().one())
        params["lot_receipt"] = lot["projection_receipt_id"]
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        v6._tenant(conn, {"tenant": cohort.scope["tenant_id"]})
        assert conn.execute(_HISTORICAL_LOT, {**params, "omit_lot": False}).scalar_one() == "SELECTED"
        with pytest.raises(DBAPIError) as missing, conn.begin_nested():
            conn.execute(_HISTORICAL_LOT, {**params, "omit_lot": True}).all()
        _assert_db_refusal(missing.value, "23514", "O16_BASELINE_SELL_LOT_LINEAGE_REQUIRED")
    with cold.begin() as conn:
        conn.exec_driver_sql(_RO)
        assert dict(conn.execute(live, params).mappings().one()) == lot
    assert _observe(cold, cohort) == retained


def _read_quote(conn: Connection, expected: str) -> _Quote:
    """在实际 conn 读完整 quote 目录并核给定的原生正文摘要；漂移时抛断言。"""
    oid, body, metadata, definition = conn.execute(_QUOTE, {"signature": _QUOTE_SIGNATURE}).one()
    assert type(oid) is int and oid > 0
    assert isinstance(body, str) and isinstance(metadata, str) and isinstance(definition, str)
    assert sha256(body.encode("utf-8")).hexdigest() == expected and definition.count(body) == 1
    return _Quote(oid, body, metadata, definition)


def _verify_quote_install_cut(
    admin: Engine, cold: Engine, database: str, archive: Path, tenant: UUID, monkeypatch: pytest.MonkeyPatch,
) -> _Quote:
    """在原 installer 已写 quote 和例程、尚未写阶段标记时注入故障并验证实物回滚。

    Args:
        admin: 实际装配引擎。
        cold: 独立 PostgreSQL 只读观察引擎。
        database: 指定隔离数据库。
        archive: 冻结的原归档目录。
        tenant: 仅该合成租户。
        monkeypatch: 只在本次故障调用中拦截标记写入。
    Returns:
        冷读恢复的完整旧 quote。
    Raises:
        AssertionError: 故障没有到达真实装配位置，或持久原前像发生变动。
    """
    with cold.begin() as probe:
        probe.exec_driver_sql(_RO)
        original = _read_quote(probe, _QUOTE_OLD_SHA)
        markers = tuple(probe.execute(_QUOTE_PREFIX_MARKERS).one())
        assert all(markers[:3]) and markers[3:] == (None, None)
    unchanged = q0._rows(cold, tenant, _QUOTE_COHORT_ROWS)

    def cut(conn: Connection, _runtime: install_runtime.catalog.RuntimeCatalog) -> None:
        """在真实安装根确认切换与新例程已发生，随后中断安装以测试回滚。"""
        changed = _read_quote(conn, _QUOTE_NEW_SHA)
        assert (changed.oid, changed.metadata) == (original.oid, original.metadata)
        now = tuple(conn.execute(_QUOTE_PREFIX_MARKERS).one())
        assert now[:3] == markers[:3] and all(item is not None for item in now[3:])
        assert install_runtime.catalog.read_runtime_marker(conn) is None
        raise _RuntimeInstallCut("synthetic O16 runtime marker cut")

    with monkeypatch.context() as patch:
        patch.setattr(install_runtime.catalog, "seal_runtime_catalog", cut)
        with pytest.raises(_RuntimeInstallCut, match="synthetic O16 runtime marker cut"):
            install_runtime.install_shadow_o16_runtime(admin, database, archive, tenant)
    with cold.begin() as probe:
        probe.exec_driver_sql(_RO)
        assert _read_quote(probe, _QUOTE_OLD_SHA) == original
        assert tuple(probe.execute(_QUOTE_PREFIX_MARKERS).one()) == markers
        assert install_runtime.catalog.read_runtime_marker(probe) is None
    assert q0._rows(cold, tenant, _QUOTE_COHORT_ROWS) == unchanged
    return original


def _verify_quote_bytes(
    cold: Engine, original: _Quote, record_property: Callable[[str, str | float], None],
) -> None:
    """用实际读出的原正文作 PostgreSQL 字节 oracle，并保持临时函数不可持久化。

    Args:
        cold: 独立连接引擎，临时函数和比较仅在单个回滚根事务内。
        original: 先前冷读的 exact 旧正文和元数据。
        record_property: 只记安全摘要与测量耗时。
    Returns:
        无。
    Raises:
        AssertionError: 允许输入字节或预期拒绝诊断不匹配。
    """
    assert "$o16_old_quote$" not in original.body
    with cold.connect() as probe:
        installed = _read_quote(probe, _QUOTE_NEW_SHA)
        assert (installed.oid, installed.metadata) == (original.oid, original.metadata)
        assert install_runtime.catalog.read_runtime_marker(probe) is not None
        probe.exec_driver_sql(f"""
            CREATE FUNCTION {_QUOTE_ORACLE}(p_value text) RETURNS text LANGUAGE plpgsql
            SET search_path=pg_catalog,dayu_platform AS $o16_old_quote${original.body}$o16_old_quote$;
        """, execution_options={"no_parameters": True})
        samples = probe.exec_driver_sql(f"""
            WITH sample(value) AS (
                SELECT chr(n) FROM generate_series(1,127) n
                UNION ALL VALUES (''),('ASCII 中文'),('café'),('emoji 🙂'),(repeat('a',4096))
            )
            SELECT count(*),bool_and(convert_to({_QUOTE_NATIVE}(value),'UTF8')=
                                     convert_to({_QUOTE_ORACLE}(value),'UTF8'))
            FROM sample
        """).one()
        assert tuple(samples) == (132, True)
        for function in (_QUOTE_ORACLE, _QUOTE_NATIVE):
            for invalid in (None, "e\u0301"):
                with pytest.raises(DBAPIError) as blocked, probe.begin_nested():
                    probe.execute(text(f"SELECT {function}(CAST(:value AS text))"), {"value": invalid}).one()
                _assert_db_refusal(blocked.value, "23514", "PG_RETAINED_RESOURCE_CLOSURE_INVALID")
            start = monotonic()
            raw = probe.exec_driver_sql(f"SELECT convert_to({function}(repeat('A',65536)),'UTF8')").scalar_one()
            elapsed = monotonic() - start
            assert raw == b'"' + b"A" * 65536 + b'"'
            name = "original" if function == _QUOTE_ORACLE else "fast"
            record_property(f"o16_quote_64k_{name}_seconds", elapsed)
            if function == _QUOTE_NATIVE:
                record_property("o16_quote_64k_bytes_sha256", sha256(raw).hexdigest())
        larger = probe.exec_driver_sql(f"SELECT convert_to({_QUOTE_NATIVE}(repeat('A',262144)),'UTF8')").scalar_one()
        assert larger == b'"' + b"A" * 262144 + b'"'
        assert _read_quote(probe, _QUOTE_NEW_SHA) == installed
        probe.rollback()


def _verify_quote_install_refusals(admin: Engine, cold: Engine, database: str, archive: Path, tenant: UUID) -> None:
    """让真实安装 CLI 拒绝已装 quote 正文漂移或运行标记缺失，最后恢复精确原目录。

    Args:
        admin: 仅供该合成库故障注入与 CLI 使用的管理引擎。
        cold: 观察物理目录和业务状态的独立引擎。
        database: 实际隔离数据库名。
        archive: 原冻结归档目录。
        tenant: 本次物理合成租户。
    Returns:
        无。两种错误前像各自独立撤回。
    Raises:
        AssertionError: 错误前像、CLI 拒绝或实际数据和目录恢复不符。
    """
    with cold.begin() as probe:
        probe.exec_driver_sql(_RO)
        installed = _read_quote(probe, _QUOTE_NEW_SHA)
        marker = install_runtime.catalog.read_runtime_marker(probe)
        assert isinstance(marker, str)
        marker_literal = probe.execute(text("SELECT pg_catalog.quote_literal(:marker)"), {"marker": marker}).scalar_one()
        assert isinstance(marker_literal, str)
    baseline = q0._rows(cold, tenant, _QUOTE_COHORT_ROWS)
    changed_body = installed.body + "\n-- synthetic installed quote drift\n"
    changed_definition = installed.definition.replace(installed.body, changed_body, 1)
    comment = f"COMMENT ON FUNCTION {_RUNTIME_READ_SIGNATURE} IS "
    faults = (
        (changed_definition, installed.definition, sha256(changed_body.encode()).hexdigest(), marker),
        (comment + "NULL", comment + marker_literal, _QUOTE_NEW_SHA, None),
    )
    for mutate, restore, expected_body, expected_marker in faults:
        with admin.begin() as txn:
            txn.exec_driver_sql(mutate, execution_options={"no_parameters": True})
        try:
            with cold.begin() as probe:
                probe.exec_driver_sql(_RO)
                drifted = _read_quote(probe, expected_body)
                assert (drifted.oid, drifted.metadata) == (installed.oid, installed.metadata)
                assert install_runtime.catalog.read_runtime_marker(probe) == expected_marker
            result = _run_install(admin, database, archive, tenant)
            assert (result.returncode, result.stdout, result.stderr) == (2, "", "O16 运行层安装未确认\n")
            assert q0._rows(cold, tenant, _QUOTE_COHORT_ROWS) == baseline
            with cold.begin() as probe:
                probe.exec_driver_sql(_RO)
                assert _read_quote(probe, expected_body) == drifted
                assert install_runtime.catalog.read_runtime_marker(probe) == expected_marker
        finally:
            with admin.begin() as txn:
                txn.exec_driver_sql(restore, execution_options={"no_parameters": True})
            with cold.begin() as probe:
                probe.exec_driver_sql(_RO)
                assert _read_quote(probe, _QUOTE_NEW_SHA) == installed
                assert install_runtime.catalog.read_runtime_marker(probe) == marker


def _verify_predecessor_catalog_refusals(admin: Engine, cold: Engine, database: str, archive: Path, tenant: UUID) -> None:
    """分别改动 R21 与 Q0 已装实体的原生属性，确认安装拒绝、实物不动，并恢复原目录。"""
    fn = text("""
        SELECT p.oid,p.procost::int,to_jsonb(p)::text
        FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
    """)
    baseline = q0._rows(cold, tenant, _QUOTE_COHORT_ROWS)
    for signature in (
        "dayu_shadow_o16.approve_r21_mark_v1(uuid,uuid,bigint,character,character,character,character)",
        "dayu_shadow_execution.activate_shadow_fill_config_v1(uuid,bigint,bigint,bigint,bigint,bigint)",
    ):
        params = {"signature": signature}
        with cold.begin() as probe:
            probe.exec_driver_sql(_RO)
            original = tuple(probe.execute(fn, params).one())
            marker = install_runtime.catalog.read_runtime_marker(probe)
            assert isinstance(marker, str)
        cost = original[1]
        assert type(cost) is int and cost > 0
        with admin.begin() as conn:
            conn.exec_driver_sql(f"ALTER FUNCTION {signature} COST {cost + 1}")
        try:
            with cold.begin() as probe:
                probe.exec_driver_sql(_RO)
                changed = tuple(probe.execute(fn, params).one())
                assert changed[0] == original[0] and changed[1] == cost + 1 and changed != original
                assert install_runtime.catalog.read_runtime_marker(probe) == marker
            refusal = _run_install(admin, database, archive, tenant)
            assert (refusal.returncode, refusal.stdout, refusal.stderr) == (2, "", "O16 运行层安装未确认\n")
            assert q0._rows(cold, tenant, _QUOTE_COHORT_ROWS) == baseline
            with cold.begin() as probe:
                probe.exec_driver_sql(_RO)
                assert tuple(probe.execute(fn, params).one()) == changed
                assert install_runtime.catalog.read_runtime_marker(probe) == marker
        finally:
            with admin.begin() as conn:
                conn.exec_driver_sql(f"ALTER FUNCTION {signature} COST {cost}")
            with cold.begin() as probe:
                probe.exec_driver_sql(_RO)
                assert tuple(probe.execute(fn, params).one()) == original
                assert install_runtime.catalog.read_runtime_marker(probe) == marker


def test_shadow_o16_runtime_cli_materializes_cohorts_and_recovers_real_commit(
    empty_research_pg: tuple[research.PlatformCluster, Engine, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    record_property: Callable[[str, str | float], None],
) -> None:
    """走实际三层安装和 O16 运行门，核原生混合、边界支路及提交后恢复。"""
    cluster, admin, database = empty_research_pg
    archive = research._archive_root()
    tenant = uuid4()
    with ExitStack() as cleanup:
        cold = create_engine(admin.url, poolclass=NullPool, hide_parameters=True)
        cleanup.callback(cold.dispose)
        original = research._run_installer(admin, database, archive)
        assert original.returncode == 0 and original.stdout == p1._RESEARCH_INSTALL_OUTPUT
        p1._checked_install_stdout(p1._launch(admin, database, archive))
        with admin.begin() as conn:
            conn.execute(r21._ACTIVE_ORG, {"tenant": tenant, "slug": f"o16-runtime-{tenant.hex}"})
        reviewer_name, runner_name = (f"dayu_o16_{purpose}_{uuid4().hex}" for purpose in ("review", "run"))
        reviewer, runner = r21._login(admin, reviewer_name), r21._login(admin, runner_name)
        cleanup.callback(reviewer.dispose)
        cleanup.callback(runner.dispose)
        r21._install_output(r21._install(admin, database, archive, tenant, reviewer_name, runner_name))
        mixed = _stage_cohort(admin, cold, reviewer, tenant, monkeypatch, (200, 100, None))
        publisher, publisher_name = cleanup.enter_context(q0._login(admin, "publisher"))
        q0._installed(q0._command(admin, database, tenant, "install", [
            "--archive-root", str(archive), "--publisher", publisher_name,
        ]))
        _activate_q0(admin, cold, publisher, publisher_name, database, tenant, mixed.market, tmp_path)
        heads = _economic(cold, mixed)
        assert all(row[0] == 1 for row in heads)
        assert _observe(cold, mixed) == _Committed((), (), ())
        original_quote = _verify_quote_install_cut(admin, cold, database, archive, tenant, monkeypatch)
        first_install = _install(admin, database, archive, tenant)
        _verify_quote_install_refusals(admin, cold, database, archive, tenant)
        _verify_predecessor_catalog_refusals(admin, cold, database, archive, tenant)
        assert _install(admin, database, archive, tenant) == first_install
        _verify_quote_bytes(cold, original_quote, record_property)
        _verify_wrong_physical_database(cluster, runner, database, mixed)
        _verify_runtime_sql_fence(admin, runner, reviewer, mixed)
        assert _observe(cold, mixed) == _Committed((), (), ())
        assert _published_response(_command(runner, database, "read", mixed.scope), "ABSENT") == {
            "disposition": "ABSENT", "receipt": None,
        }
        _verify_opening_locking(cold, runner, database, mixed)
        assert _observe(cold, mixed) == _Committed((), (), ())
        _verify_opening_write_refusal(admin, cold, runner, tenant, mixed)
        _a2_write_cut(admin, cold, runner, database, tenant, mixed)
        first = _published_response(_command(runner, database, "materialize", mixed.scope), "FOUND")
        stored = _observe(cold, mixed)
        _verify_published(cold, mixed, stored, first)
        _verify_history_faults(admin, cold, runner, mixed, stored)
        _verify_missing_historical_lot(cold, mixed, stored)
        for entry in ("read", "materialize"):
            assert _published_response(_command(runner, database, entry, mixed.scope), "FOUND") == first
        assert _observe(cold, mixed) == stored and _economic(cold, mixed) == heads

        _activate_q0(admin, cold, publisher, publisher_name, database, tenant, mixed.market, tmp_path, version=2)
        fast = _stage_cohort(admin, cold, reviewer, tenant, monkeypatch, (200,))
        zero_price = _stage_cohort(admin, cold, reviewer, tenant, monkeypatch, (0,))
        _disabled_and_zero_reference(admin, cold, runner, database, tenant, mixed, fast, zero_price, first)
        confirmed = _ack_lost(monkeypatch, runner, cold, database, fast)
        assert runtime.read_cohort(runner, _native_request(fast.scope), database=database) == confirmed
        fast_response = _published_response(_command(runner, database, "read", fast.scope), "FOUND")
        _verify_published(cold, fast, _observe(cold, fast), fast_response)

        one_plus_one = _stage_cohort(admin, cold, reviewer, tenant, monkeypatch, (200, None))
        boundary = _published_response(_command(runner, database, "materialize", one_plus_one.scope), "FOUND")
        boundary_rows = _observe(cold, one_plus_one)
        _verify_published(cold, one_plus_one, boundary_rows, boundary)
        assert _published_response(_command(runner, database, "read", one_plus_one.scope), "FOUND") == boundary
        assert _observe(cold, one_plus_one) == boundary_rows
        assert _observe(cold, mixed) == stored
        _verify_same_scope_orphan(admin, cold, runner, database, mixed, stored, one_plus_one)
