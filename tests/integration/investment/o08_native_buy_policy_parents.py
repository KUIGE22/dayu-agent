"""在隔离库以已封存 Q09 构造 BUY 的首份 Q10/Q12 父链。"""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_snapshot_storage_guards as snapshots
from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment.o08_native_buy_evidence_fixture import seal_native_buy_evidence_fixture
from tests.integration.investment.o08_native_buy_m1_assessment_fixture import validate_retained_m1_bundle
from tests.integration.investment.o16_native_unit_source_fixture import seal_o16_prior_close_evidence, seal_o16_unit_snapshot
from tests.integration.investment.o28_research_parent import Row

_POLICY_KEY = ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_ARTIFACT_KEY = ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256")
_SNAPSHOT_PREFIXES = ("input_snapshot_", "valuation_snapshot_", "market_event_snapshot_")
_HORIZON = "fixture-horizon"
_POLICY_READ = text(f"""
    SELECT p.*,p.xmin::text::bigint AS witness_xmin FROM dayu_platform.quant_policy_snapshots p
    WHERE ({','.join(_POLICY_KEY)})=({','.join(f':{key}' for key in _POLICY_KEY)})
""")
_ARTIFACT_READ = text(f"""
    SELECT a.* FROM dayu_platform.quant_artifacts a
    WHERE ({','.join(_ARTIFACT_KEY)})=({','.join(f':{key}' for key in _ARTIFACT_KEY)})
""")
_EXPERIMENT_READ = text(f"""
    SELECT e.* FROM dayu_platform.quant_experiments e
    WHERE ({','.join(phase._EXPERIMENT_KEY)})=({','.join(f':{key}' for key in phase._EXPERIMENT_KEY)})
""")
_UNIT_READ = text(f"""
    SELECT u.* FROM dayu_platform.quant_experiment_units u
    WHERE ({','.join(phase._UNIT_KEY)})=({','.join(f':{key}' for key in phase._UNIT_KEY)})
""")
_BATCH_MANIFESTS = text(f"""
    SELECT expected_unit_count,expected_slot_count,unit_manifest_root_sha256,slot_manifest_root_sha256
    FROM dayu_platform.quant_decision_batches
    WHERE ({','.join(phase._BATCH_KEY)})=({','.join(f':{key}' for key in phase._BATCH_KEY)})
""")
_ADVANCE = text("""
    UPDATE dayu_platform.quant_experiments SET state=:new_state,row_version=row_version+1
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,state,row_version)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:old_state,:old_version)
    RETURNING *
""")
_SEAL_VALUATION = text("""
    UPDATE dayu_platform.quant_valuation_snapshots v
    SET state='SEALED',row_version=1,sealed_at=:sealed_at,valuation_snapshot_sha256=:new_sha256
    WHERE (v.tenant_id,v.valuation_snapshot_id,v.valuation_snapshot_version,v.valuation_snapshot_sha256)
        =(:tenant_id,:valuation_snapshot_id,:valuation_snapshot_version,:valuation_snapshot_sha256)
      AND v.state='DRAFT' AND v.row_version=0
    RETURNING *
""")
_SEAL_DATA = text("""
    UPDATE dayu_platform.quant_data_snapshots d
    SET state='SEALED',row_version=1,sealed_at=:sealed_at
    WHERE (d.tenant_id,d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256)
        =(:tenant_id,:data_snapshot_id,:data_snapshot_version,:data_snapshot_sha256)
      AND d.state='DRAFT' AND d.row_version=0
    RETURNING *
""")
_POLICY_FKS = text("""
    SELECT c.conname::text,c.confmatchtype::text,c.convalidated,c.condeferrable,
           ARRAY(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY k(attnum,ordinal)
                 JOIN pg_attribute a ON (a.attrelid,a.attnum)=(c.conrelid,k.attnum) ORDER BY k.ordinal),
           ARRAY(SELECT a.attname::text FROM unnest(c.confkey) WITH ORDINALITY k(attnum,ordinal)
                 JOIN pg_attribute a ON (a.attrelid,a.attnum)=(c.confrelid,k.attnum) ORDER BY k.ordinal)
    FROM pg_constraint c
    WHERE c.contype='f' AND c.confrelid='dayu_platform.quant_policy_snapshots'::regclass
      AND ((c.conrelid='dayu_platform.quant_experiments'::regclass AND c.conname IN (
               'fk_experiment_policy','fk_experiment_cost_currency'))
            OR (c.conrelid='dayu_platform.quant_experiment_units'::regclass AND c.conname='fk_unit_policy'))
""")


@dataclass(frozen=True, slots=True)
class NativeBuyPopulationPlan:
    """保存 Q13 首写前承诺的单一 Q12 和 Q0/A1/A2 三个槽摘要。"""

    unit_sha256: str
    slot_digests: tuple[str, str, str]

    @property
    def slot_sha256(self) -> dict[str, str]:
        """按原 O11 槽顺序返回独立映射，避免调用方改动预声明值。"""
        return dict(zip(o11._ARMS, self.slot_digests, strict=True))

    def manifest_roots(self) -> tuple[str, str]:
        """用原 O11 顺序和域计算单元、槽两个清单根。"""
        units: list[JsonValue] = [[0, self.unit_sha256]]
        slots: list[JsonValue] = [[arm, digest] for arm, digest in self.slot_sha256.items()]
        return (codec._domain_hash(o11._UNIT_DOMAIN, codec._canonical(units)),
                codec._domain_hash(o11._SLOT_DOMAIN, codec._canonical(slots)))


def plan_native_buy_population() -> NativeBuyPopulationPlan:
    """在任何父行写入前分配一个合成单元和原三臂槽的摘要。"""
    slots = [phase._named_digest(f"o08-native-buy-slot:{arm}:{uuid4()}") for arm in o11._ARMS]
    q0, a1, a2 = slots
    return NativeBuyPopulationPlan(phase._named_digest(f"o08-native-buy-unit:{uuid4()}"), (q0, a1, a2))


def _read_policy(conn: Connection, policy: Row) -> tuple[Row, int]:
    """按完整键回读原 Q09。

    Args:
        conn: 本次读回事务。
        policy: 已提交 Q09 整行。
    Returns:
        策略整行及其物理版本。
    Raises:
        AssertionError: 已封存状态、整行或物理版本失配。
    """
    before = dict(conn.execute(_POLICY_READ, policy).mappings().one())
    xmin = before.pop("witness_xmin")
    assert type(xmin) is int
    assert before == policy and (before["state"], before["row_version"]) == ("SEALED", 1)
    return before, xmin


def _read_artifact(conn: Connection, policy: Row, artifact: Row | None) -> Row:
    """读取真实已封存 Q02。

    Args:
        conn: 本次读回事务。
        policy: 决定默认单位策略工件的 Q09。
        artifact: 可选已发布 Q02 整行。
    Returns:
        持久 Q02 整行。
    Raises:
        AssertionError: 完整工件键、整行或封存状态失配。
    """
    if artifact is None:
        assert isinstance(raw := policy["policy_bytes"], bytes)
        document: JsonValue = loads(raw)
        assert isinstance(document, dict) and isinstance(identity := document["unit_policy_manifest"], dict)
        tenant, artifact_id, version, digest = (identity[key] for key in _ARTIFACT_KEY)
        assert isinstance(tenant, str) and isinstance(artifact_id, str)
        assert type(version) is int and isinstance(digest, str)
        locator: Row = dict(zip(_ARTIFACT_KEY, (UUID(tenant), UUID(artifact_id), version, digest), strict=True))
    else:
        locator = artifact
    stored = dict(conn.execute(_ARTIFACT_READ, locator).mappings().one())
    assert (stored["tenant_id"], stored["state"], stored["row_version"]) == (policy["tenant_id"], "SEALED", 2)
    if artifact is not None:
        assert stored == artifact
    return stored


def _seed_security(conn: Connection, security_id: UUID, currency: str) -> None:
    """复用或创建匹配币种的合成证券。

    Args:
        conn: 首次父链写入事务。
        security_id: 合成单位使用的证券标识。
        currency: 已封存策略的交易币种。
    Returns:
        无。
    Raises:
        AssertionError: 已有证券的币种失配。
    """
    known = conn.execute(text("SELECT currency FROM dayu_platform.securities WHERE id=:security"),
                         {"security": security_id}).scalar_one_or_none()
    if known is not None:
        assert known == currency
        return
    company = uuid4()
    conn.execute(text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:id,'Synthetic O08 BUY company')"),
                 {"id": company})
    conn.execute(text("""
        INSERT INTO dayu_platform.securities (id,company_id,ticker,exchange_mic,security_type,currency)
        VALUES (:security,:company,:ticker,'XNYS','equity',:currency)
    """), {"security": security_id, "company": company, "ticker": f"O08-{security_id.hex}", "currency": currency})


def _expect_policy_fk(conn: Connection, table: str, row: Row, expected: set[str]) -> None:
    """在保存点验证原具名立即外键拒绝。

    Args:
        conn: 首次父链写入事务。
        table: 原父链的物理目标表。
        row: 已注入独立错误的实际候选行。
        expected: 可预期首先触发的原约束名。
    Returns:
        无。
    Raises:
        AssertionError: 写入未被拒绝或拒绝来自其它原因。
    """
    with pytest.raises(DBAPIError) as denied, conn.begin_nested():
        phase._insert(conn, table, row)
    cause = denied.value.orig
    assert isinstance(cause, ForeignKeyViolation)
    assert cause.sqlstate == "23503" and cause.diag.constraint_name in expected


def _seed_experiment(
    conn: Connection, policy: Row, currency: str, stamp: datetime, *, planned_arms: tuple[Row, ...],
) -> Row:
    """使用真实 Q09 和合成其余参数构造首行 Q10。

    Args:
        conn: 首次父链写入事务。
        policy: 已提交的精确 Q09。
        currency: 策略确定的费用币种。
        stamp: 已封存策略之后的数据库时钟。
        planned_arms: 需要由原 Q11 DRAFT 守卫登记的预分配实验臂。
    Returns:
        供 Q12 写入使用的 Q10 RUNNING 整行。
    Raises:
        AssertionError: 原物理外键或阶段推进结果失配。
    """
    draft: Row = {
        **{name: policy[name] for name in _POLICY_KEY},
        "experiment_id": uuid4(), "experiment_version": 1,
        "experiment_config_sha256": phase._named_digest("o08-linked-config"),
        "cost_base_currency": currency, "eligibility_sha256": phase._named_digest("eligibility"),
        "assignment_mode": "PAIRED_WITHIN_UNIT", "horizon_id": _HORIZON, "minimum_window_seconds": 60,
        "stop_policy_sha256": phase._named_digest("stop"), "cost_allocation_policy_version": 1,
        "cost_allocation_policy_sha256": phase._named_digest("allocation-policy"),
        "cost_recipient_manifest_sha256": phase._named_digest("recipient-manifest"),
        "shared_pool_recipient_id": uuid4(), "shared_pool_recipient_sha256": phase._named_digest("shared-recipient"),
        "shared_pool_weight_ppm": 0, "positive_cost_weight_recipient_count": 1,
        "state": "DRAFT", "row_version": 0, "created_at": stamp,
    }
    identity_fks = {"fk_experiment_policy", "fk_experiment_cost_currency"}
    _expect_policy_fk(conn, phase._EXPERIMENTS, {**draft, "policy_snapshot_id": uuid4()}, identity_fks)
    _expect_policy_fk(conn, phase._EXPERIMENTS,
                      {**draft, "policy_snapshot_sha256": phase._named_digest("wrong-o08-policy")}, identity_fks)
    other_currency = "EUR" if currency != "EUR" else "USD"
    _expect_policy_fk(conn, phase._EXPERIMENTS, {**draft, "cost_base_currency": other_currency},
                      {"fk_experiment_cost_currency"})
    phase._insert(conn, phase._EXPERIMENTS, draft)
    for arm in planned_arms:
        phase._insert(conn, phase._ARMS, {
            **arm, **{key: draft[key] for key in phase._EXPERIMENT_KEY}, "created_at": stamp,
        })
    admitted = dict(conn.execute(_ADVANCE, {**draft, "old_state": "DRAFT", "old_version": 0,
                                           "new_state": "ADMITTED"}).mappings().one())
    running = dict(conn.execute(_ADVANCE, {**draft, "old_state": "ADMITTED", "old_version": 1,
                                          "new_state": "RUNNING"}).mappings().one())
    assert (admitted["state"], admitted["row_version"], running["state"], running["row_version"]) == (
        "ADMITTED", 1, "RUNNING", 2,
    )
    return running


def _seed_unit_evidence_parents(
    conn: Connection, artifact: Row, tenant: UUID, security_id: UUID, currency: str, stamp: datetime,
    *, quote_knowledge: Row | None, assessment_funding: Row | None, retained_evidence: Row | None,
    valuation_selection: bytes | None, reference_selection: tuple[Row, bytes] | None,
) -> Row:
    """按合成证券和原工件键物化 Q03–Q08，返回完整父键。原守卫拒绝时传播异常。"""
    assert isinstance(artifact_id := artifact["artifact_id"], UUID)
    snapshot_keys: Row = {}
    source_keys: dict[str, list[JsonValue]] = {}
    physical_keys: Row = {}
    for table, draft in zip(snapshots._TABLES, snapshots._rows(tenant, artifact_id), strict=True):
        sealed = {**snapshots._sealed(table, draft), "created_at": stamp, "sealed_at": stamp}
        if "artifact_content_sha256" in sealed:
            sealed.update({key: artifact[key] for key in _ARTIFACT_KEY[1:]})
            sealed.update(as_of_at=stamp, cutoff_at=stamp)
            if quote_knowledge is not None:
                sealed.update(quote_knowledge)
        if "currency" in sealed:
            sealed["currency"] = currency
        if reference_selection is not None:
            sealed.update({key: value for key, value in physical_keys.items() if key in sealed})
        if table.key_prefix == "valuation_snapshot" and valuation_selection is not None:
            sealed = _seal_valuation_selection(conn, sealed, valuation_selection, stamp)
        elif table.key_prefix == "data_snapshot" and reference_selection is not None:
            reference, manifest = reference_selection
            sealed.update({key: reference[key] for key in _ARTIFACT_KEY[1:]}, manifest_bytes=manifest)
            snapshots._insert(conn, table.name, {**sealed, "state": "DRAFT", "row_version": 0, "sealed_at": None})
            sealed = dict(conn.execute(_SEAL_DATA, sealed).mappings().one())
        elif reference_selection is not None and table.key_prefix == "market_event_snapshot":
            sealed = seal_o16_unit_snapshot(conn, table.name, table.key_prefix, sealed, {
                "schema_name": "investment.staged-o16-market-event-selection", "schema_version": 1,
                "tenant_id": str(tenant), "snapshot_id": str(sealed["market_event_snapshot_id"]),
                "artifact": [str(artifact["artifact_id"]), 1, str(artifact["artifact_content_sha256"])],
                "event_policy_sha256": str(sealed["event_policy_sha256"]),
            })
        elif reference_selection is not None and table.key_prefix == "input_snapshot":
            sealed.update(input_schema_name="investment.staged-o16-input-parent-selection", input_schema_version=1)
            sealed = seal_o16_unit_snapshot(conn, table.name, table.key_prefix, sealed, {
                "schema_name": "investment.staged-o16-input-parent-selection", "schema_version": 1,
                "tenant_id": str(tenant), "snapshot_id": str(sealed["input_snapshot_id"]),
                "security_id": str(security_id), "data_snapshot": source_keys["data_snapshot"],
                "market_event_snapshot": source_keys["market_event_snapshot"],
            })
        else:
            snapshots._insert(conn, table.name, sealed)
        if reference_selection is not None and table.key_prefix != "valuation_snapshot":
            prefix = table.key_prefix
            version = sealed[f"{prefix}_version"]
            assert isinstance(version, int)
            source_keys[prefix] = [str(sealed[f"{prefix}_id"]), version, str(sealed[f"{prefix}_sha256"])]
            physical_keys.update({f"{prefix}_{tail}": sealed[f"{prefix}_{tail}"] for tail in ("id", "version", "sha256")})
        snapshot_keys.update((key, value) for key, value in sealed.items() if key.startswith(_SNAPSHOT_PREFIXES))
    if retained_evidence is not None:
        assert assessment_funding is None and retained_evidence["tenant_id"] == tenant
        assert set(retained_evidence) == {
            "tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256",
        }
        evidence = retained_evidence
    elif reference_selection is not None and assessment_funding is None:
        evidence = seal_o16_prior_close_evidence(conn, tenant, security_id, reference_selection[0], stamp)
    elif assessment_funding is None:
        evidence = {"tenant_id": tenant, **snapshots._ids("evidence_bundle")}
        phase._insert(conn, phase._EVIDENCE, {
            **evidence, "expected_item_count": 0, "manifest_bytes": b'{"fixture":"phase evidence"}',
            "state": "SEALED", "row_version": 1, "created_at": stamp, "sealed_at": stamp,
        })
    else:
        evidence = seal_native_buy_evidence_fixture(conn, tenant, assessment_funding, stamp)
    return {**snapshot_keys, **evidence}


def _seed_unit(
    conn: Connection, experiment: Row, artifact: Row, tenant: UUID, security_id: UUID, currency: str, stamp: datetime,
    *, quote_knowledge: Row | None = None, population: NativeBuyPopulationPlan | None = None,
    assessment_funding: Row | None = None, retained_evidence: Row | None = None,
    valuation_selection: bytes | None = None, reference_selection: tuple[Row, bytes] | None = None, persist_unit: bool = True,
) -> Row:
    """经原物理父键插入合成 Q12 首行。

    Args:
        conn: 首次父链写入事务。
        experiment: 已进入 RUNNING 的 Q10。
        artifact: 已封存的真实 Q02。
        tenant: 对应的合成租户。
        security_id: 合成单位使用的证券标识。
        currency: 策略确定的估值币种。
        stamp: 已封存策略之后的数据库时钟。
        quote_knowledge: 首次写入 Q03/Q04 的实际报价和日历截点。
        population: 可选的单一 Q12 和三个执行槽的预声明摘要。
        assessment_funding: 首次物化时应封存进 Q07 的期初资金工件。
        retained_evidence: 已提交的原生证据包完整键。
        valuation_selection: 如有，使用原 Q06 守卫封存的合成估值选择字节。
        reference_selection: 如有，使用 Q03 原守卫封存独立收盘工件和选择字节。
        persist_unit: 混合批次传入 false，在保留原证据父链后只返回 Q12 字段。
    Returns:
        原生 Q12 MATERIALIZED 字段。
    Raises:
        AssertionError: 快照父链或原物理外键失配。
    """
    source_keys = _seed_unit_evidence_parents(
        conn, artifact, tenant, security_id, currency, stamp, quote_knowledge=quote_knowledge,
        assessment_funding=assessment_funding, retained_evidence=retained_evidence,
        valuation_selection=valuation_selection, reference_selection=reference_selection,
    )
    batch = {**{key: experiment[key] for key in phase._EXPERIMENT_KEY}, **snapshots._ids("decision_batch")}
    unit_ids = snapshots._ids("unit")
    unit_root = phase._named_digest("unit-manifest")
    slot_root = phase._named_digest("slot-manifest")
    if population is not None:
        unit_ids["unit_sha256"] = population.unit_sha256
        unit_root, slot_root = population.manifest_roots()
    unit: Row = {
        **batch, **unit_ids, **source_keys,
        **{key: experiment[key] for key in _POLICY_KEY},
        "candidate_id": uuid4(), "security_id": security_id, "unit_ordinal": 0, "horizon_id": _HORIZON,
        "unit_state": "MATERIALIZED", "last_transition_source_kind": "INITIAL_MATERIALIZATION",
        "transition_source_manifest_sha256": phase._named_digest("o08-linked-unit"),
        "row_version": 0, "created_at": stamp,
    }
    if not persist_unit:
        return unit
    phase._insert(conn, phase._BATCHES, {
        **batch, "expected_unit_count": 1, "eligible_unit_count": 1, "ineligible_unit_count": 0,
        "expected_slot_count": 3, "unit_manifest_root_sha256": unit_root,
        "slot_manifest_root_sha256": slot_root, "batch_cutoff_at": stamp,
        "input_state": "MATERIALIZING", "execution_state": "OPEN", "ineligible_finalization_state": "DRAFT",
        "ineligible_expected_treatment_count": 0, "ineligible_expected_proposal_line_count": 0,
        "input_row_version": 0, "execution_row_version": 0, "ineligible_finalization_row_version": 0,
        "created_at": stamp,
    })
    _expect_policy_fk(conn, phase._UNITS, {**unit, "policy_snapshot_id": uuid4()}, {"fk_unit_policy"})
    _expect_policy_fk(conn, phase._UNITS, {**unit, "policy_snapshot_sha256": phase._named_digest("wrong-o08-policy")},
                      {"fk_unit_policy"})
    phase._insert(conn, phase._UNITS, unit)
    return dict(conn.execute(_UNIT_READ, unit).mappings().one())


def _seal_valuation_selection(conn: Connection, snapshot: Row, values: bytes, stamp: datetime) -> Row:
    """参数为连接、Q06、合成选择字节和时点。经原守卫封存并返回整行，失配时抛异常。"""
    method = "REVIEWED_R21_MARK_V1"
    draft = {**snapshot, "valuation_method": method, "values_bytes": values,
             "state": "DRAFT", "row_version": 0, "sealed_at": None}
    scope = []
    for key in (
        "tenant_id", "valuation_snapshot_id", "valuation_snapshot_version",
        "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256",
        "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256",
    ):
        item = draft[key]
        assert isinstance(item, (UUID, str, int))
        scope.append(str(item) if isinstance(item, UUID) else item)
    assert isinstance(currency := draft["currency"], str)
    digest = codec._domain_hash("DAYU_STAGED_Q06_R21_MARK_V1", codec._canonical([
        *scope, method, currency, sha256(values).hexdigest(),
    ]))
    snapshots._insert(conn, "quant_valuation_snapshots", draft)
    return dict(conn.execute(_SEAL_VALUATION, {**draft, "new_sha256": digest, "sealed_at": stamp}).mappings().one())


def _quote_knowledge(policy: Row, quote: Row) -> Row:
    """参数为已封存策略与实际报价。返回首批快照截点，报价与策略知识窗失配时抛断言。"""
    assert quote["schema_name"] == "investment.market-price-input"
    assert isinstance(policy_bytes := policy["policy_bytes"], bytes)
    assert isinstance(quote_bytes := quote["inline_bytes"], bytes)
    document: JsonValue = loads(policy_bytes)
    market: JsonValue = loads(quote_bytes)
    assert isinstance(document, dict) and isinstance(market, dict)
    assert isinstance(knowledge := document["knowledge"], dict) and knowledge == market["knowledge"]
    assert isinstance(calendar := knowledge["calendar"], dict)
    assert isinstance(as_of := knowledge["as_of_at"], str) and isinstance(cutoff := knowledge["cutoff_at"], str)
    assert isinstance(calendar_sha := calendar["artifact_content_sha256"], str)
    return {"as_of_at": datetime.fromisoformat(as_of), "cutoff_at": datetime.fromisoformat(cutoff),
            "calendar_snapshot_sha256": calendar_sha}


def attach_native_buy_policy_parents(
    admin: Engine, policy: Row, security_id: UUID, *, market_quote: Row | None = None,
    population: NativeBuyPopulationPlan | None = None, assessment_funding: Row | None = None,
    retained_evidence: Row | None = None, planned_arms: tuple[Row, ...] = (), valuation_selection: bytes | None = None,
    reference_selection: tuple[Row, bytes] | None = None, persist_unit: bool = True,
) -> tuple[Row, Row]:
    """提交已封存 Q09 所属的首份合成 Q10/Q12 并由独立连接回读。

    Args:
        admin: 已装载原表和真实 O08 的隔离管理引擎。
        policy: 独立事务已封存的 Q09 整行。
        security_id: 合成单位使用的证券标识。
        market_quote: 可选已发布市场报价整行。省略时仅核对首批物理外键。
        population: 可选的 O11 同批次清单计划，在 Q13 和 Q12 首次插入时承诺。
        assessment_funding: 可选已提交 Q02 资金工件，在 Q12 首次绑定前封存同一证据包。
        retained_evidence: 可选实际 Q07 完整键，用于 Q12 首次物化。
        planned_arms: 可选原 Q11 草稿期登记成员，先于 Q10 准入。
        valuation_selection: 可选合成 Q06 原生封存字节。
        reference_selection: 可选 Q03 独立参考工件和已封存选择字节。
        persist_unit: 混合批次传入 false，由调用方直接创建完整人口。
    Returns:
        持久 Q10 RUNNING 和 Q12 MATERIALIZED 字段。
    Raises:
        AssertionError: 源行、外键约束、物理版本或时间顺序失配。
        SQLAlchemyError: SQL 操作或原物理约束拒绝。
    """
    assert isinstance(tenant := policy["tenant_id"], UUID)
    assert isinstance(currency := policy["currency"], str)
    assert isinstance(policy_sealed_at := policy["sealed_at"], datetime)
    with admin.connect() as writer, admin.connect() as observer:
        with writer.begin():
            snapshots._set_tenant(writer, tenant)
            writer_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            before = _read_policy(writer, policy)
            unit_policy = _read_artifact(writer, policy, None)
            assert isinstance(raw_unit_policy := unit_policy["inline_bytes"], bytes)
            manifest: JsonValue = loads(raw_unit_policy)
            assert isinstance(manifest, dict) and isinstance(members := manifest["unit_policies"], list)
            matches = [member for member in members if isinstance(member, dict) and member["security_id"] == str(security_id)]
            assert len(matches) == 1
            assert isinstance(unit_sealed_at := unit_policy["sealed_at"], datetime)
            assert unit_sealed_at <= policy_sealed_at
            source = unit_policy if market_quote is None else _read_artifact(writer, policy, market_quote)
            knowledge = None if market_quote is None else _quote_knowledge(policy, source)
            _seed_security(writer, security_id, currency)
            stamp = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime) and stamp >= policy_sealed_at
            if retained_evidence is not None:
                assert retained_evidence["tenant_id"] == tenant
                validate_retained_m1_bundle(writer, retained_evidence, security_id, stamp)
            experiment = _seed_experiment(writer, policy, currency, stamp, planned_arms=planned_arms)
            assert isinstance(source_sealed_at := source["sealed_at"], datetime) and source_sealed_at <= stamp
            unit = _seed_unit(writer, experiment, source, tenant, security_id, currency, stamp,
                              quote_knowledge=knowledge, population=population, assessment_funding=assessment_funding,
                              retained_evidence=retained_evidence, valuation_selection=valuation_selection,
                              reference_selection=reference_selection, persist_unit=persist_unit)
        with observer.begin():
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != writer_pid
            snapshots._set_tenant(observer, tenant)
            actual_experiment = dict(observer.execute(_EXPERIMENT_READ, experiment).mappings().one())
            actual_unit = dict(observer.execute(_UNIT_READ, unit).mappings().one()) if persist_unit else unit
            assert (actual_experiment, actual_unit) == (experiment, unit)
            assert _read_policy(observer, policy) == before
            assert _read_artifact(observer, policy, source) == source
            if market_quote is not None:
                assert _read_artifact(observer, policy, unit_policy) == unit_policy
            assert all(actual_experiment[key] == actual_unit[key] == policy[key] for key in _POLICY_KEY)
            assert (actual_experiment["cost_base_currency"], actual_unit["security_id"], actual_unit["unit_state"]) == (
                currency, security_id, "MATERIALIZED",
            )
            if population is not None and persist_unit:
                assert actual_unit["unit_sha256"] == population.unit_sha256
                assert observer.execute(_BATCH_MANIFESTS, actual_unit).one() == (1, 3, *population.manifest_roots())
            columns = list(_POLICY_KEY)
            assert {name: (match, valid, deferred, local, parent)
                    for name, match, valid, deferred, local, parent in observer.execute(_POLICY_FKS)} == {
                "fk_experiment_policy": ("f", True, False, columns, columns),
                "fk_experiment_cost_currency": ("f", True, False, [*columns, "cost_base_currency"], [*columns, "currency"]),
                "fk_unit_policy": ("f", True, False, columns, columns),
            }
    return actual_experiment, actual_unit
