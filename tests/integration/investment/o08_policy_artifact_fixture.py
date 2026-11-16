"""在隔离库装配 O08 的合成聚合及直接工件，不写 Q09 或 Genesis8。"""

from base64 import b64encode
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import loads
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_AGGREGATE = "investment.execution-policy-input"
_WEIGHTS = "investment.strategy-weight-source"
_UNIT = "investment.execution-unit-policy-manifest"
_CALENDAR = "investment.shadow-market-calendar"
_TIMEZONE = "investment.shadow-timezone-material"
_INSTRUMENT = "investment.shadow-instrument-map"
_DECLARATION = "investment.nav-weight-programme-declaration"
_NATIVE_RECEIPT = "investment.artifact-producer-receipt"
_DIRECT_RECEIPT = "investment.staged-o08-direct-source-receipt"
_POLICY_PROFILE = "SEALED_EXECUTION_POLICY_V1"
_DIRECT_ROLES = ("STRATEGY_WEIGHTS", "UNIT_POLICY_MANIFEST", "CALENDAR", "TIMEZONE_MATERIAL")
_KINDS = ("EXECUTION", "FEE", "RISK", "THRESHOLD", "RETURN", "BRIEF", "BILLING", "LIMITS")
_FEE_KEYS = ("buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method", "unit_policy_manifest")
_IDENTITY = (
    "tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version",
    "state", "producer_receipt_schema_name", "producer_receipt_schema_version", "producer_receipt_sha256",
)
_SQL_IDENTITY = ", ".join(_IDENTITY)
_Q02_COLUMNS = (*_IDENTITY, "media_type", "content_mode", "inline_bytes", "resource_reference_bytes",
                "producer_receipt_bytes", "row_version", "created_at", "sealed_at")
_ARTIFACT_BYTES = ("inline_bytes", "producer_receipt_bytes")
_APPROVAL_JSON = frozenset(("aggregate_identity", "direct_sources", "policy_sources", "unit_instrument_sources"))
_INSERT = text(f"""
    INSERT INTO dayu_platform.quant_artifacts ({", ".join(_Q02_COLUMNS)})
    VALUES ({", ".join(f":{key}" for key in _Q02_COLUMNS)})
""")
_READ_COMPONENT = text(f"""
    SELECT inline_bytes,producer_receipt_bytes FROM dayu_platform.quant_artifacts
    WHERE ({_SQL_IDENTITY})=({", ".join(f":{key}" for key in _IDENTITY)})
      AND media_type='application/json' AND content_mode='INLINE' AND resource_reference_bytes IS NULL
      AND state='SEALED' AND row_version=2 AND isfinite(created_at) AND sealed_at=created_at
""")


@dataclass(frozen=True, slots=True)
class O08PolicyArtifacts:
    """聚合 Q02、完整策略字节以及独立审核者使用的实际父工件参数。"""

    aggregate: dict[str, JsonValue]
    policy_bytes: bytes
    approval: Row
    direct_sources: tuple[dict[str, JsonValue], ...]
    unit_instrument_sources: tuple[dict[str, JsonValue], ...]
    security_id: UUID
    planned_rows: tuple[Row, ...]


@dataclass(frozen=True, slots=True)
class _Artifact:
    """工件的本征键和内容。"""

    identity: dict[str, JsonValue]
    raw: bytes

    def review_entry(self) -> dict[str, JsonValue]:
        """返回只包含完整身份和实际原字节摘要的独立审查项。"""
        return {"source": self.identity, "inline_bytes_sha256": sha256(self.raw).hexdigest()}


@dataclass(frozen=True, slots=True)
class _PlannedArtifact(_Artifact):
    """完整工件计划，用同样的原生列供直接测试写入或独立发布。"""

    row: Row


@dataclass(frozen=True, slots=True)
class _Scope:
    """约束合成发行人到本次完整 Q09 版本。"""

    tenant_id: UUID
    policy_snapshot_id: UUID
    policy_snapshot_version: int
    producer_id: UUID
    producer_profile_binding_sha256: str
    producer_configuration_sha256: str
    stamp: datetime

    @property
    def execution(self) -> bytes:
        """返回含三项原生范围字段的规范字节。"""
        return codec._canonical([str(self.tenant_id), str(self.policy_snapshot_id), self.policy_snapshot_version])

    @property
    def scope_sha(self) -> str:
        """返回 O08 独立批准登记使用的范围摘要。"""
        return codec._domain_hash("DAYU_STAGED_O08_POLICY_SCOPE_V1", self.execution)


def _schema(name: str) -> dict[str, JsonValue]:
    """返回原本征的完整工件 schema。"""
    return {"schema_name": name, "schema_version": 1}


def _header(scope: _Scope, schema: str, profile: str) -> dict[str, JsonValue]:
    """把工件类型与同一个独立审核的发行人配置绑定。"""
    return {"schema": _schema(schema), "tenant_id": str(scope.tenant_id), "profile": {
        "profile_name": profile, "profile_version": 1,
        "profile_binding_sha256": scope.producer_profile_binding_sha256,
        "producer_configuration_sha256": scope.producer_configuration_sha256,
    }}


def _source_set(
    tenant: UUID, schema: str, roster: list[JsonValue], *, path: tuple[str, ...] = ("sources",),
) -> dict[str, JsonValue]:
    """按字段路径编码完整且有序的原生来源集合。"""
    preimage = {"tenant_id": str(tenant), "enclosing_schema": _schema(schema),
                "field_path": [{"kind": "FIELD", "name": name} for name in path],
                "declared_count": len(roster), "sources": roster}
    return {"declared_count": len(roster), "sources": roster, "sources_root_sha256": codec._domain_hash(
        "DAYU_WHOLE_SOURCE_SET_V1", codec._canonical(preimage),
    )}


def _plan_artifact(
    scope: _Scope, schema: str, artifact_id: UUID, content_sha: str, raw: bytes,
    receipt_schema: str, receipt: bytes,
) -> _PlannedArtifact:
    """构造含原生二进制和时钟类型的完整 Q02 后像。"""
    row: Row = {
        "tenant_id": scope.tenant_id, "artifact_id": artifact_id, "artifact_version": 1,
        "artifact_content_sha256": content_sha, "schema_name": schema, "schema_version": 1, "state": "SEALED",
        "producer_receipt_schema_name": receipt_schema, "producer_receipt_schema_version": 1,
        "producer_receipt_sha256": sha256(receipt).hexdigest(),
        "media_type": "application/json", "content_mode": "INLINE", "inline_bytes": raw, "resource_reference_bytes": None,
        "producer_receipt_bytes": receipt, "row_version": 2, "created_at": scope.stamp, "sealed_at": scope.stamp,
    }
    assert tuple(row) == _Q02_COLUMNS
    identity: dict[str, JsonValue] = {
        **_schema(schema), "tenant_id": str(scope.tenant_id), "artifact_id": str(artifact_id), "artifact_version": 1,
        "artifact_content_sha256": content_sha, "state": "SEALED", "producer_receipt_schema_name": receipt_schema,
        "producer_receipt_schema_version": 1, "producer_receipt_sha256": sha256(receipt).hexdigest(),
    }
    return _PlannedArtifact(identity, raw, row)


def _plan_direct_leaf(scope: _Scope, schema: str, document: JsonValue) -> _PlannedArtifact:
    """构造合成日历、时区或证券映射及同范围的发行回执。"""
    artifact_id, raw = uuid4(), codec._canonical(document)
    content_sha = sha256(raw).hexdigest()
    receipt = codec._canonical({
        **_schema(_DIRECT_RECEIPT), "tenant_id": str(scope.tenant_id), "artifact_id": str(artifact_id),
        "artifact_version": 1, "artifact_content_sha256": content_sha, "producer_id": str(scope.producer_id),
        "policy_scope_sha256": scope.scope_sha, "authentication": "INTERNAL_PRODUCER",
    })
    return _plan_artifact(scope, schema, artifact_id, content_sha, raw, _DIRECT_RECEIPT, receipt)


def _plan_native_artifact(
    scope: _Scope, schema: str, document: dict[str, JsonValue], roster: list[JsonValue],
) -> _PlannedArtifact:
    """使用原本征、内容域和回执结构构造合成业务工件。"""
    header = document["header"]
    assert isinstance(header, dict) and isinstance(profile := header["profile"], dict)
    artifact_id = uuid4()
    content_sha = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\0".join((
        codec._canonical({**_schema(schema), "profile_name": profile["profile_name"], "profile_version": 1}),
        codec._canonical({"logical_document": document, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    receipt = codec._canonical({
        "receipt_schema": {"name": _NATIVE_RECEIPT, "version": 1}, "tenant_id": str(scope.tenant_id),
        "artifact": {**_schema(schema), "artifact_id": str(artifact_id), "artifact_version": 1,
                     "artifact_content_sha256": content_sha, "media_type": "application/json", "content_mode": "INLINE"},
        "producer": {"producer_id": str(scope.producer_id), **profile},
        "issued_at": scope.stamp.isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "source_refs": roster,
        "authentication": {"kind": "INTERNAL_PRODUCER", "authority_route": "investment.staged-o08-policy-source",
                           "authority_binding_sha256": scope.scope_sha,
                           "execution_schema_name": "investment.staged-o08-policy-source-execution",
                           "execution_schema_version": 1, "execution_bytes_base64": b64encode(scope.execution).decode()},
    })
    return _plan_artifact(scope, schema, artifact_id, content_sha, codec._canonical(document), _NATIVE_RECEIPT, receipt)


def _read_genesis(
    conn: Connection, tenant: UUID, refs: Sequence[Mapping[str, JsonValue]],
) -> tuple[_Artifact, ...]:
    """读取所给原生发布结果中八个已提交的完整 Q02，失配或重复时拒绝。"""
    assert len(refs) == len(_KINDS)
    artifacts: list[_Artifact] = []
    artifact_ids: set[UUID] = set()
    for ordinal, (kind, ref) in enumerate(zip(_KINDS, refs, strict=True)):
        assert (ref["ordinal"], ref["kind"], str(ref["tenant_id"])) == (ordinal, kind, str(tenant))
        artifact_id = UUID(str(ref["artifact_id"]))
        assert artifact_id not in artifact_ids
        artifact_ids.add(artifact_id)
        identity: dict[str, JsonValue] = {}
        for key in _IDENTITY:
            value = ref[key]
            assert isinstance(value, (UUID, str, int))
            identity[key] = str(value) if isinstance(value, UUID) else value
        assert identity["schema_name"] == "investment.shadow-policy-component"
        raw, receipt = conn.execute(_READ_COMPONENT, {**identity, "tenant_id": tenant, "artifact_id": artifact_id}).one()
        assert isinstance(raw, bytes) and isinstance(receipt, bytes)
        assert sha256(receipt).hexdigest() == identity["producer_receipt_sha256"] and loads(raw)["kind"] == kind
        artifacts.append(_Artifact(identity, raw))
    return tuple(artifacts)


def _plan_weight_source(
    scope: _Scope, security_weights: tuple[tuple[UUID, int], ...], strategy: JsonValue, declared_at: str,
    *, strategy_fault: Literal["root", "security"] | None,
) -> tuple[_PlannedArtifact, str]:
    """构造一项具体 W01 权重及原六字段声明，空独立证据集合也以原字段路径编码。"""
    assert strategy == "NAV_DECLARED_WEIGHT_PENDING_AWARE_V1"
    weights: list[JsonValue] = [{
        "security_id": (uuid4() if strategy_fault == "security" else security).hex, "target_weight_ppm": ppm,
    } for security, ppm in security_weights]
    weight_bytes = codec._canonical(weights)
    weight_root = sha256(weight_bytes + b"\0" if strategy_fault == "root" else weight_bytes).hexdigest()
    declaration_schema = _schema(_DECLARATION)
    binding_hash = sha256(codec._canonical(declaration_schema)).hexdigest()
    declaration = codec._canonical({
        **declaration_schema, "strategy_profile": strategy, "algorithm": "R21_V3_SOURCE_DERIVED_OWN_NAV_PENDING_AWARE",
        "weight_input": "ENCLOSING_COMPLETE_STRATEGY_WEIGHT_PLAN", "programme_evidence": "COMPLETE_DECLARED_EVIDENCE_SOURCES",
    })
    payload: dict[str, JsonValue] = {
        "header": _header(scope, _WEIGHTS, "STRATEGY_WEIGHT_SOURCE_V1"), "declared_at": declared_at,
        "programme": {"programme_name": _DECLARATION, "programme_version": 1,
                      "programme_schema_binding_sha256": binding_hash,
                      "declaration": {"schema": declaration_schema, "semantic_schema_binding_sha256": binding_hash,
                                      "canonical_bytes_base64": b64encode(declaration).decode(),
                                      "byte_length": len(declaration), "raw_sha256": sha256(declaration).hexdigest()},
                      "evidence_sources": _source_set(scope.tenant_id, _WEIGHTS, [], path=("programme", "evidence_sources"))},
        "strategy_weight_plan": weights, "target_weight_plan_root_sha256": weight_root,
        "sources": _source_set(scope.tenant_id, _WEIGHTS, []),
    }
    return _plan_native_artifact(scope, _WEIGHTS, payload, []), weight_root


def _plan_unit(
    scope: _Scope, mappings: tuple[tuple[UUID, UUID, _PlannedArtifact], ...], knowledge: dict[str, JsonValue],
    currency: JsonValue, weights: _Artifact, calendar: _Artifact, timezone_material: _Artifact,
    *, lot_size: int,
) -> _PlannedArtifact:
    """构造与聚合同一知识窗、币种和具体证券映射的一项原生单位政策。"""
    roster: list[JsonValue] = [
        {**parent.identity, "ordinal": i, "role": role}
        for i, (role, parent) in enumerate((
            ("STRATEGY_WEIGHTS", weights), *(("INSTRUMENT", instrument) for _, _, instrument in mappings),
            ("CALENDAR", calendar), ("TIMEZONE_MATERIAL", timezone_material),
        ))
    ]
    units: list[JsonValue] = []
    for ordinal, (security, mapping_id, instrument) in enumerate(mappings):
        ref = {"source": instrument.identity, "mapping_id": str(mapping_id), "mapping_version": 1, "record_ordinal": 0}
        units.append({
            "ordinal": ordinal, "security_id": str(security), "historical_instrument": ref, "execution_instrument": ref,
            "currency_unit": currency, "quantity_unit": {"security_id": str(security), "unit_name": "fixture.share",
                                                        "integer_unit_multiplier": 1},
            "lot_size": lot_size, "execution_limits": {
                "maximum_target_quantity": 100, "maximum_incremental_buy_quantity": 100,
                "maximum_incremental_buy_cash_minor": 10000, "maximum_fill_quantity_per_event": 100,
            },
        })
    payload: dict[str, JsonValue] = {
        "header": _header(scope, _UNIT, _POLICY_PROFILE), "knowledge": knowledge,
        "currency_unit": currency, "strategy_weights_source": weights.identity, "unit_policies": units,
        "sources": _source_set(scope.tenant_id, _UNIT, roster),
    }
    return _plan_native_artifact(scope, _UNIT, payload, roster)


def plan_o08_policy_artifacts(
    conn: Connection, policy_bytes: bytes, genesis_refs: Sequence[Mapping[str, JsonValue]], *,
    tenant_id: UUID, policy_snapshot_id: UUID, policy_snapshot_version: int = 1, security_id: UUID | None = None,
    strategy_fault: Literal["root", "security"] | None = None,
    market_opens: tuple[datetime, datetime] | None = None, lot_size: int = 1,
    security_weights: tuple[tuple[UUID, int], ...] | None = None,
) -> O08PolicyArtifacts:
    """只读核对真实 Genesis8 Q02，并用原 full34 策略构造六项完整待发布后像。

    Args:
        conn: 独占合成数据库事务，独立 Genesis8 已发布并提交。
        policy_bytes: 词法与业务组件匹配的原 full34 规范字节。
        genesis_refs: 原发布入口返回的有序八项完整引用。
        tenant_id: 已创建且与原八件来源同租户的组织。
        policy_snapshot_id: 将交给原生 O08 的策略身份。
        policy_snapshot_version: 将交给原生 O08 的策略版本。
        security_id: 可选的实际证券标识，默认生成一个合成标识。
        strategy_fault: 可选负例，改变两处共同声明的权重根或让实际权重指向另一证券。
        market_opens: 可选的当前和下一市场开盘，用于实际合成 FILL 的日历。
        lot_size: 封存于证券单位策略的整手大小。
        security_weights: 按 UUID 原序供 W01 与 QP 使用的合成证券权重。
    Returns:
        六项待发布完整 Q02、有序来源，以及独立审核所需的参数。
    Raises:
        AssertionError: 策略、原发布引用或完整知识窗不符合夹具边界。
        SQLAlchemyError: 原生来源不可读取。
    """
    phase.snapshots._set_tenant(conn, tenant_id)
    genesis = _read_genesis(conn, tenant_id, genesis_refs)
    document: JsonValue = loads(policy_bytes)
    assert isinstance(document, dict) and isinstance(knowledge := document["knowledge"], dict)
    assert isinstance(as_of := knowledge["as_of_at"], str)
    calendar_date = datetime.fromisoformat(as_of).astimezone(timezone.utc)
    stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime) and stamp >= calendar_date
    scope = _Scope(
        tenant_id, policy_snapshot_id, policy_snapshot_version, uuid4(),
        sha256(b"synthetic reviewed O08 producer profile").hexdigest(),
        sha256(b"synthetic reviewed O08 producer configuration").hexdigest(), stamp.astimezone(timezone.utc),
    )
    if market_opens is None:
        midnight = calendar_date.replace(hour=0, minute=0, second=0, microsecond=0)
        opens = (midnight, midnight + timedelta(days=1))
    else:
        first, following = market_opens
        assert first.utcoffset() == following.utcoffset() == timedelta(0)
        assert first.date() == calendar_date.date() < following.date()
        assert first <= calendar_date < following
        opens = market_opens
    calendar = _plan_direct_leaf(scope, _CALENDAR, {
        "schema": "investment.shadow-market-calendar.v1", "timezone": "UTC", "days": [
            {"market_date": day.date().isoformat(),
             "open_pg_us": codec._epoch_microseconds(day)}
            for day in opens
        ],
    })
    timezone_material = _plan_direct_leaf(scope, _TIMEZONE, {"timezone_name": "UTC"})
    security = uuid4() if security_id is None else security_id
    if security_weights is None:
        security_weights = ((security, 1_000_000),)
    else:
        assert security_id is None and strategy_fault is None
        security = security_weights[0][0]
    mappings: list[tuple[UUID, UUID, _PlannedArtifact]] = []
    for member, _ in security_weights:
        mapping_id = uuid4()
        instrument = _plan_direct_leaf(scope, _INSTRUMENT, {
            **_schema(_INSTRUMENT), "mapping_id": str(mapping_id), "mapping_version": 1,
            "records": [{"ordinal": 0, "security_id": str(member)}],
        })
        mappings.append((member, mapping_id, instrument))
    instruments = tuple(instrument for _, _, instrument in mappings)
    knowledge.update(calendar=calendar.identity, timezone_name="UTC", timezone_material=timezone_material.identity)
    weights, weight_root = _plan_weight_source(
        scope, security_weights, document["strategy_profile"], as_of, strategy_fault=strategy_fault,
    )
    unit = _plan_unit(scope, tuple(mappings), knowledge, document["currency_unit"],
                      weights, calendar, timezone_material, lot_size=lot_size)
    direct = (weights, unit, calendar, timezone_material)
    roles = (*_DIRECT_ROLES, *("POLICY_SOURCE",) * len(genesis))
    roster: list[JsonValue] = [
        {**artifact.identity, "ordinal": ordinal, "role": role}
        for ordinal, (role, artifact) in enumerate(zip(roles, (*direct, *genesis), strict=True))
    ]
    document.update(
        header=_header(scope, _AGGREGATE, _POLICY_PROFILE), strategy_weight_source=weights.identity,
        target_weight_plan_root_sha256=weight_root, unit_policy_manifest=unit.identity, unit_policy_count=len(mappings),
        unit_policy_manifest_root_sha256=unit.identity["artifact_content_sha256"],
        sources=_source_set(tenant_id, _AGGREGATE, roster),
    )
    document["fee_tax_slippage_sha256"] = codec._domain_hash(
        "DAYU_FEE_TAX_SLIPPAGE_POLICY_V1", codec._canonical({key: document[key] for key in _FEE_KEYS}),
    )
    for key in ("risk_t1_fallback", "brief_policy"):
        envelope = document[key]
        assert isinstance(envelope, dict) and isinstance(raw_sha := envelope["raw_sha256"], str)
        document[f"{key}_sha256"] = raw_sha

    aggregate = _plan_native_artifact(scope, _AGGREGATE, document, roster)
    approval: Row = {
        "tenant_id": tenant_id, "policy_snapshot_id": policy_snapshot_id, "policy_snapshot_version": policy_snapshot_version,
        "aggregate_identity": codec._canonical(aggregate.identity).decode(), "aggregate_raw_sha256": sha256(aggregate.raw).hexdigest(),
        "producer_id": scope.producer_id, "producer_profile_binding_sha256": scope.producer_profile_binding_sha256,
        "producer_configuration_sha256": scope.producer_configuration_sha256,
        "direct_sources": codec._canonical([item.review_entry() for item in direct]).decode(),
        "policy_sources": codec._canonical([item.review_entry() for item in genesis]).decode(),
        "unit_instrument_sources": codec._canonical([instrument.review_entry() for instrument in instruments]).decode(),
        "review_id": uuid4(), "review_sha256": sha256(b"synthetic independent O08 source review").hexdigest(),
    }
    planned_rows = tuple(item.row for item in (calendar, timezone_material, *instruments, weights, unit, aggregate))
    return O08PolicyArtifacts(aggregate.identity, aggregate.raw, approval, tuple(item.identity for item in direct),
                              tuple(instrument.identity for instrument in instruments), security, planned_rows)


def seed_o08_policy_artifacts(
    conn: Connection, policy_bytes: bytes, genesis_refs: Sequence[Mapping[str, JsonValue]], *,
    tenant_id: UUID, policy_snapshot_id: UUID, policy_snapshot_version: int = 1, security_id: UUID | None = None,
    strategy_fault: Literal["root", "security"] | None = None,
) -> O08PolicyArtifacts:
    """按依赖顺序直接写入原合成 Q02 夹具，原生数据库拒绝时传播异常。"""
    artifacts = plan_o08_policy_artifacts(
        conn, policy_bytes, genesis_refs, tenant_id=tenant_id, policy_snapshot_id=policy_snapshot_id,
        policy_snapshot_version=policy_snapshot_version, security_id=security_id, strategy_fault=strategy_fault,
    )
    for row in artifacts.planned_rows:
        assert conn.execute(_INSERT, row).rowcount == 1
    return artifacts


def _intake_json_value(value: SqlScalar) -> JsonValue:
    """将本夹具使用的原生标量编码成可由 PG 结构读取的 JSON 值。"""
    if isinstance(value, bytes):
        return "\\x" + value.hex()
    if isinstance(value, datetime):
        return value.isoformat(timespec="microseconds")
    if isinstance(value, UUID):
        return str(value)
    assert value is None or isinstance(value, (str, int))
    return value


def o02_intake_parameters(artifacts: O08PolicyArtifacts, intake_id: UUID) -> Row:
    """编码独立审批和六项原生计划，并在 Python 重算缩略委托摘要。"""
    approval: dict[str, JsonValue] = {}
    for name, value in artifacts.approval.items():
        if name in _APPROVAL_JSON:
            assert isinstance(value, str)
            approval[name] = loads(value)
        else:
            approval[name] = _intake_json_value(value)
    tenant = artifacts.approval["tenant_id"]
    assert isinstance(tenant, UUID)
    rows: list[JsonValue] = []
    compact: list[JsonValue] = []
    for row in artifacts.planned_rows:
        encoded = {name: _intake_json_value(value) for name, value in row.items()}
        rows.append(encoded)
        member = {name: value for name, value in encoded.items() if name not in _ARTIFACT_BYTES}
        for name in _ARTIFACT_BYTES:
            raw = row[name]
            assert isinstance(raw, bytes)
            member[f"{name}_sha256"] = sha256(raw).hexdigest()
        compact.append(member)
    digest = codec._domain_hash(
        "DAYU_STAGED_O02_O08_INTAKE_V1",
        codec._canonical([str(tenant), str(intake_id), approval, compact]),
    )
    return {"tenant_id": tenant, "intake_id": intake_id, "approval": codec._canonical(approval).decode(),
            "artifacts": codec._canonical(rows).decode(), "intake_sha256": digest}
