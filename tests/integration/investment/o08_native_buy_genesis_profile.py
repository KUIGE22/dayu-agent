"""为受保护合成 BUY 发布原生八源，并生成与该来源匹配的完整策略骨架。"""

from base64 import b64decode, b64encode
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

from sqlalchemy import Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_genesis8_q09 as genesis
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment.o08_policy_artifact_fixture import _source_set
from tests.integration.investment.o28_research_parent import Row

_CONFIG_PIN = "507cdac368f8e20dc92d57980a5c398e76d274154236c4973fe18dde55bf6162"
_GENESIS_SCHEMA = "investment.shadow-policy-component"
_PROFILE = "SHADOW_SOURCE_BOOTSTRAP_V1"
_MIRRORED_POLICY_RULES = (
    ("THRESHOLD", "threshold_policy", "rules"),
    ("BRIEF", "brief_policy", "threshold_rules"),
)
_REGISTER = text("""
    SELECT to_jsonb(r)
    FROM dayu_shadow_bootstrap.register_shadow_source_bootstrap_v1(
        dayu_platform.encode_pg_retained_json_value_v1(CAST(:manifest AS json),1)) AS r
""")
_PUBLISH = text("""
    SELECT to_jsonb(r) FROM unnest(dayu_shadow_bootstrap_publish.publish_genesis_policy_components_v1(
        :tenant_id,:deployment_id,:manifest_version,:genesis_producer_id,:profile_name,:profile_version
    )) AS r ORDER BY r.ordinal
""")
_REGISTRATION = text("""
    SELECT r.registration_id,r.manifest_bytes,r.producer_configuration_bytes,r.registered_by
    FROM dayu_shadow_bootstrap.registrations_v1 r
    WHERE (r.tenant_id,r.deployment_id,r.manifest_version,r.producer_id,r.profile_name,r.profile_version)
         =(:tenant_id,:deployment_id,:manifest_version,:genesis_producer_id,:profile_name,:profile_version)
""")
_Q02_ACTIVITY = text("""
    SELECT n_tup_ins,n_tup_upd,n_tup_del FROM pg_catalog.pg_stat_xact_user_tables
    WHERE relid='dayu_platform.quant_artifacts'::regclass
""")
_Q02_SOURCE = text("""
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.artifact_content_sha256,a.producer_receipt_sha256,
           a.state,a.row_version,a.created_at,a.sealed_at
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.schema_name,a.schema_version,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version)
        =(:tenant_id,:artifact_id,:artifact_version,:schema_name,:schema_version,
          :producer_receipt_schema_name,:producer_receipt_schema_version)
""")


@dataclass(frozen=True, slots=True)
class BuyGenesisProfile:
    """绑定原生注册范围、已提交八源和后续 O02/O08 策略骨架。"""

    scope: Row
    policy_bytes: bytes
    refs: tuple[dict[str, JsonValue], ...]
    registration_manifest_sha256: str


def _configuration(tenant: UUID, currency: str, return_window_seconds: int,
                   reference_max_age_microseconds: int, mark_max_age_microseconds: int,
                   settlement_deadline_after_due_us: int, external_gate_codes: tuple[str, ...],
                   sell_fees: tuple[JsonValue, ...], *,
                   brief_threshold_rules: tuple[JsonValue, ...] | None = None) -> dict[str, JsonValue]:
    """绑定合成租户、币种、时钟限制、费用和可选镜像规则。返回八源配置，输入或原形状不合约时失败。"""
    assert len(currency) == 3 and currency.isascii() and currency.isalpha() and currency.isupper()
    assert 0 < return_window_seconds <= 2**63 - 1
    assert 0 < settlement_deadline_after_due_us <= 2**63 - 1
    assert all(0 <= age <= 2**63 - 1 for age in (reference_max_age_microseconds, mark_max_age_microseconds))
    assert len(external_gate_codes) == len(set(external_gate_codes))
    document: JsonValue = loads(archive._archived_sql(f"{genesis._FIXTURE}/positive-config.json", _CONFIG_PIN))
    assert isinstance(document, dict) and isinstance(components := document["components"], list)
    document["tenant_id"] = str(tenant)
    values = _component_values(document)
    for component in components:
        assert isinstance(component, dict)
        component["tenant_id"] = str(tenant)
    values["EXECUTION"]["currency_unit"] = {"currency": currency, "minor_unit_exponent": 2}
    values["RETURN"].update(return_window_seconds=return_window_seconds, return_anchor_timezone="UTC")
    values["LIMITS"].update(
        reference_max_age_microseconds=reference_max_age_microseconds, mark_max_age_microseconds=mark_max_age_microseconds,
    )
    risk = values["RISK"]["risk_t1_fallback_body"]
    brief = values["BRIEF"]["brief_policy_body"]
    assert isinstance(risk, dict) and isinstance(settlement := risk["settlement"], dict)
    assert isinstance(brief, dict)
    settlement["deadline_after_due_us"] = settlement_deadline_after_due_us
    brief["required_external_gate_codes"] = list(external_gate_codes)
    assert (values["FEE"]["buy_fees"], values["FEE"]["sell_fees"], values["FEE"]["slippage_ppm"]) == ([], [], 0)
    values["FEE"]["sell_fees"] = list(sell_fees)
    if brief_threshold_rules is not None:
        for kind, key, rules_key in _MIRRORED_POLICY_RULES:
            body = values[kind][f"{key}_body"]
            assert isinstance(body, dict) and body[rules_key] == []
            body[rules_key] = list(brief_threshold_rules)
    return document


def _component_values(configuration: dict[str, JsonValue]) -> dict[str, dict[str, JsonValue]]:
    """读取原八类配置的有序值，缺少或重复的组件使夹具报错。"""
    components = configuration["components"]
    assert isinstance(components, list) and len(components) == len(genesis._KINDS)
    values: dict[str, dict[str, JsonValue]] = {}
    for kind, component in zip(genesis._KINDS, components, strict=True):
        assert isinstance(component, dict)
        assert (component["kind"], component["schema_name"], component["schema_version"]) == (kind, _GENESIS_SCHEMA, 1)
        assert isinstance(body := component["values"], dict)
        values[kind] = body
    return values


def _manifest(tenant: UUID, deployment: UUID, producer: UUID, configuration: bytes) -> dict[str, JsonValue]:
    """构造冻结注册正例用的完整原生登记字段及精确配置字节。"""
    return {
        "schema_name": "investment.shadow-source-bootstrap-registration", "schema_version": 1,
        "deployment_id": str(deployment), "tenant_id": str(tenant), "manifest_version": 1,
        "producer_id": str(producer), "producer_profile": {"name": _PROFILE, "version": 1},
        "producer_configuration": {
            "schema_name": "investment.shadow-genesis-policy-components-config", "schema_version": 1,
            "canonical_bytes_hex": configuration.hex(),
        },
        "allowed_targets": [{"schema_name": _GENESIS_SCHEMA, "schema_version": 1, "content_mode": "INLINE"}],
        "approved_source_refs": [], "bootstrap_route": _PROFILE,
        "target_id_algorithm": "ECONOMIC_UUID8_DOMAIN_SEPARATED_V1",
        "content_rule": "ADMIN_APPROVED_EXACT_CANONICAL_BYTES_V1", "receipt_rule": "ORIGINAL_PRODUCER_RECEIPT_V1",
        "source_policy": "COMPLETE_NATIVE_TEN_SHAPE_CLOSURE_REQUIRED_V1", "registration_policy": "POSTGRES_SESSION_GENESIS_V1",
    }


def _clock_text(value: datetime) -> str:
    """以原 PG 保留时钟格式输出 UTC；拒绝无时区的输入。"""
    assert value.tzinfo is not None and value.utcoffset() is not None
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def buy_policy_bytes(
    configuration: dict[str, JsonValue], *, as_of_at: datetime, execution_window_id: UUID,
    window_start: datetime, window_end: datetime, cutoff_at: datetime | None = None,
) -> bytes:
    """把同一八源类型投射为完整 34 键骨架；实际工件引用留给 O02 计划绑定。"""
    cutoff = as_of_at if cutoff_at is None else cutoff_at
    assert window_start < window_end
    assert window_start <= as_of_at <= cutoff < window_end or cutoff == as_of_at <= window_start
    vectors = loads(archive._archived_sql(f"{full34._VECTORS}/vectors.json", full34._VECTOR_SHA))
    document: JsonValue = loads(b64decode(vectors["policy_bytes_base64"], validate=True))
    assert isinstance(document, dict) and len(document) == 34
    assert isinstance(tenant := configuration["tenant_id"], str)
    assert isinstance(header := document["header"], dict) and isinstance(knowledge := document["knowledge"], dict)
    header["tenant_id"] = tenant
    knowledge.update(as_of_at=_clock_text(as_of_at), cutoff_at=_clock_text(cutoff), timezone_name="UTC", window={
        "execution_window_id": str(execution_window_id), "window_start": _clock_text(window_start),
        "window_end": _clock_text(window_end),
    })
    for parent in (knowledge["calendar"], knowledge["timezone_material"],
                   document["strategy_weight_source"], document["unit_policy_manifest"]):
        assert isinstance(parent, dict)
        parent["tenant_id"] = tenant

    values = _component_values(configuration)
    for kind in ("EXECUTION", "FEE", "RETURN", "BILLING", "LIMITS"):
        document.update(values[kind])
    document["brief_policy_version"] = values["BRIEF"]["brief_policy_version"]
    for kind, key in (("RISK", "risk_t1_fallback"), ("THRESHOLD", "threshold_policy"), ("BRIEF", "brief_policy")):
        envelope, body = document[key], values[kind][f"{key}_body"]
        assert isinstance(envelope, dict) and isinstance(body, dict)
        raw = codec._canonical(body)
        envelope.update(canonical_bytes_base64=b64encode(raw).decode(), byte_length=len(raw),
                        raw_sha256=sha256(raw).hexdigest())
        if kind == "THRESHOLD":
            document["threshold_policy_version"] = body["threshold_policy_version"]
            document["threshold_policy_sha256"] = codec._domain_hash("DAYU_SHADOW_THRESHOLD_POLICY_SEMANTIC_V1", raw)
        else:
            document[f"{key}_sha256"] = envelope["raw_sha256"]

    document["sources"] = _source_set(UUID(tenant), "investment.execution-policy-input", [])
    document["fee_tax_slippage_sha256"] = codec._domain_hash(
        "DAYU_FEE_TAX_SLIPPAGE_POLICY_V1",
        codec._canonical({key: document[key] for key in full34._FEE_KEYS}),
    )
    assert len(document) == 34
    return codec._canonical(document)


def _check_mirrored_threshold_policy(
    retained_components: dict[str, bytes], policy_bytes: bytes, rules: tuple[JsonValue, ...],
) -> None:
    """以独立读取的 Q02 组件、策略骨架和预期规则复算两种摘要，任何字节或绑定不一致时失败。"""
    policy: JsonValue = loads(policy_bytes)
    assert isinstance(policy, dict)
    expected_rules = codec._canonical(list(rules))
    for kind, key, rules_key in _MIRRORED_POLICY_RULES:
        stored = retained_components[kind]
        component: JsonValue = loads(stored)
        assert isinstance(component, dict) and component["kind"] == kind and codec._canonical(component) == stored
        assert isinstance(values := component["values"], dict) and isinstance(body := values[f"{key}_body"], dict)
        assert codec._canonical(body[rules_key]) == expected_rules
        raw = codec._canonical(body)
        raw_sha = sha256(raw).hexdigest()
        envelope = policy[key]
        assert isinstance(envelope, dict) and isinstance(encoded := envelope["canonical_bytes_base64"], str)
        assert (b64decode(encoded, validate=True), envelope["byte_length"], envelope["raw_sha256"]) == (raw, len(raw), raw_sha)
        expected_sha = sha256(b"DAYU_SHADOW_THRESHOLD_POLICY_SEMANTIC_V1\x00" + raw).hexdigest() if kind == "THRESHOLD" else raw_sha
        assert policy[f"{key}_sha256"] == expected_sha


def publish_buy_genesis_profile(
    admin: Engine, tenant: UUID, *, as_of_at: datetime, execution_window_id: UUID,
    window_start: datetime, window_end: datetime, return_window_seconds: int = 1,
    cutoff_at: datetime | None = None, reference_max_age_microseconds: int = 0,
    mark_max_age_microseconds: int = 0, currency: str = "USD", settlement_deadline_after_due_us: int = 120_000_000,
    required_external_gate_codes: tuple[str, ...] = (), sell_fees: tuple[JsonValue, ...] = (),
    brief_threshold_rules: tuple[JsonValue, ...] | None = None,
) -> BuyGenesisProfile:
    """将管理员、租户、时钟及策略参数发布为八项 Q02。返回来源及策略骨架，独立回读或重放不一致时失败。"""
    config = _configuration(tenant, currency, return_window_seconds, reference_max_age_microseconds,
                            mark_max_age_microseconds, settlement_deadline_after_due_us, required_external_gate_codes,
                            sell_fees, brief_threshold_rules=brief_threshold_rules)
    policy_bytes = buy_policy_bytes(config, as_of_at=as_of_at, execution_window_id=execution_window_id,
                                   window_start=window_start, window_end=window_end, cutoff_at=cutoff_at)
    config_bytes = codec._canonical(config)
    deployment, producer = uuid4(), uuid4()
    scope: Row = {
        "tenant_id": tenant, "tenant": tenant, "deployment_id": deployment, "manifest_version": 1,
        "genesis_producer_id": producer, "profile_name": _PROFILE, "profile_version": 1,
    }
    manifest_bytes = codec._canonical(_manifest(tenant, deployment, producer, config_bytes))
    manifest_sha = sha256(manifest_bytes).hexdigest()
    with admin.connect() as writer:
        with writer.begin():
            assert writer.exec_driver_sql("SELECT (session_user,current_user)=('postgres','postgres')").scalar_one()
            assert writer.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "read committed"
            writer_pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            v6._tenant(writer, scope)
            before = tuple(writer.execute(_Q02_ACTIVITY).one())
            registration = writer.execute(_REGISTER, {"manifest": manifest_bytes.decode()}).scalar_one()
            assert registration["manifest_sha256"] == manifest_sha
            assert tuple(writer.execute(_Q02_ACTIVITY).one()) == before
            refs: tuple[dict[str, JsonValue], ...] = tuple(writer.execute(_PUBLISH, scope).scalars())
            after = tuple(writer.execute(_Q02_ACTIVITY).one())
            assert tuple(end - start for start, end in zip(before, after, strict=True)) == (8, 16, 0)
        with admin.begin() as reader:
            assert reader.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
            v6._tenant(reader, scope)
            actual = reader.execute(_REGISTRATION, scope).one()
            assert tuple(actual) == (UUID(registration["registration_id"]), manifest_bytes, config_bytes, "postgres")
            before = tuple(reader.execute(_Q02_ACTIVITY).one())
            assert tuple(reader.execute(_PUBLISH, scope).scalars()) == refs
            assert tuple(reader.execute(_Q02_ACTIVITY).one()) == before
            components = config["components"]
            assert isinstance(components, list) and len(refs) == len(components) == 8
            assert len({str(ref["artifact_id"]) for ref in refs}) == len(refs)
            retained: dict[str, bytes] = {}
            for ordinal, (kind, ref, component) in enumerate(zip(genesis._KINDS, refs, components, strict=True)):
                assert (ref["ordinal"], ref["kind"], ref["tenant_id"]) == (ordinal, kind, str(tenant))
                row = reader.execute(_Q02_SOURCE, {
                    **ref, "tenant_id": tenant, "artifact_id": UUID(str(ref["artifact_id"])),
                }).one()
                assert (row.state, row.row_version, row.created_at) == ("SEALED", 2, row.sealed_at)
                assert (row.inline_bytes, row.artifact_content_sha256, sha256(row.producer_receipt_bytes).hexdigest()) == (
                    codec._canonical(component), ref["artifact_content_sha256"], ref["producer_receipt_sha256"],
                )
                if brief_threshold_rules is not None and kind in ("THRESHOLD", "BRIEF"):
                    assert isinstance(row.inline_bytes, bytes)
                    retained[kind] = row.inline_bytes
            if brief_threshold_rules is not None:
                _check_mirrored_threshold_policy(retained, policy_bytes, brief_threshold_rules)
    return BuyGenesisProfile(scope, policy_bytes, refs, manifest_sha)
