"""验收 COMPLETE 原生回执、配置估算舍入和成本前驱重放。"""

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from hashlib import sha256
from json import loads
from typing import Literal
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.contracts import agent_execution as contracts
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import p09_native_billing_conflict as observed
from tests.integration.investment import test_b0_nonempty_cost_knowledge as native_cost
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_late_no_send as late
from tests.integration.investment import test_b0_staged_no_send_cost as no_send
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import Row, commit_generic_fixture, seed_invocation_result
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_ESTIMATE_ENTRY = "settle_staged_invocation_cost_v2"
_ESTIMATE = text(f"""
    SELECT c.* FROM dayu_platform.{_ESTIMATE_ENTRY}(
        {writers._INVOCATION},CAST(:bill_match_generation AS bigint),CAST(:match_sha256 AS char(64))) c
""")
_PLANNER_FILE = "staged-o32-complete-estimate.sql"
_PLANNER_PIN = "68cb70108930d6c03b04176022e2990e3fe8414a979f8c2bf1ef6cfe9860b74b"
_WRITER_FILE = "staged-o32-estimated-settlement.sql"
_WRITER_PIN = "27ba9134f930f5b0e9b4e50a93b4cc7b891d661c355a284d1fb7e1cf28b0739d"
_SEALED_ARCHIVE = "full88-P2a-sealed-profile-authoring-20261024"
_SEALED_FUNCTIONS_PIN = "cd3c56fa52a1289d20b26a055b662d4d85f02ea509a8fa0b417dcf8f317dddf5"
_SEALED_INSTALL_PIN = "b673500e05640bd29f6cd82adece612097fcc375c69cff5a8ef9348547402ded"
_Q25 = "model_pricing_snapshots"
_Q33 = "configured_cost_estimates"
_P09_COMPLETE_COUNTS = (200, 100, 20, 25, 15)
_TOKEN_FIELDS = (
    "uncached_input_tokens", "cached_read_input_tokens", "cache_creation_input_tokens",
    "ordinary_output_tokens", "reasoning_tokens", "input_tokens", "output_tokens", "total_tokens",
)
_RATE_FIELDS = (
    "uncached_input_rate_per_million", "cached_read_input_rate_per_million", "cache_creation_input_rate_per_million",
    "ordinary_output_rate_per_million", "reasoning_rate_per_million",
)
_PRICING = text("""
    SELECT p.* FROM dayu_platform.model_pricing_snapshots p
    JOIN dayu_platform.agent_research_invocations i
      ON (p.tenant_id,p.pricing_snapshot_id,p.pricing_snapshot_version,p.pricing_snapshot_sha256,
          p.provider_billing_account_id,p.provider_account_version,p.provider_account_digest,p.route_digest,
          p.logical_model,p.physical_model,p.currency)
        =(i.tenant_id,i.pricing_snapshot_id,i.pricing_snapshot_version,i.pricing_snapshot_sha256,
          i.provider_billing_account_id,i.provider_account_version,i.provider_account_digest,i.route_digest,
          i.logical_model,i.physical_model,i.currency)
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
""")
_RETAINED_ESTIMATES = text("""
    SELECT q.* FROM dayu_platform.configured_cost_estimates q
    WHERE (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,
           q.invocation_id,q.invocation_version,q.intent_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :invocation_id,:invocation_version,:intent_sha256)
""")


def _original_fragment(source: bytes, start: bytes, last: bytes) -> str:
    """从固定归档取出一组声明的逐字节片段。"""
    first = source.index(start)
    return source[first:source.index(last, first) + len(last)].decode()


def _install_guards(conn: Connection) -> None:
    """保留原配置价格、结果和估算的冻结物理守卫。"""
    functions = archive._archived_sql(f"{_SEALED_ARCHIVE}/sealed-profile-functions.sql", _SEALED_FUNCTIONS_PIN)
    install = archive._archived_sql(f"{_SEALED_ARCHIVE}/sealed-profile-install-descriptors.sql", _SEALED_INSTALL_PIN)
    for statement in (
        _original_fragment(functions, b"CREATE FUNCTION dayu_platform.guard_q025_storage_v1()", b"$q025_storage_v1$;"),
        _original_fragment(install, b"ALTER FUNCTION dayu_platform.guard_q025_storage_v1()",
                           b"EXECUTE FUNCTION dayu_platform.guard_q025_storage_v1();"),
    ):
        conn.exec_driver_sql(statement, execution_options=archive._NO_PARAMETERS)
    for ordinal, table in (("031", late._Q31), ("032", writers._Q32), ("033", _Q33)):
        late._install_original_storage_guard(conn, ordinal)
        conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{table} ENABLE ALWAYS TRIGGER tr_q{ordinal}_storage_v1")
    conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{_Q25} ENABLE ALWAYS TRIGGER tr_q025_storage_v1")


def _install_estimate_lane(conn: Connection) -> None:
    """按已固定顺序装入物理守卫、估算计划和结算入口。"""
    _install_guards(conn)
    late._install_candidate(conn, _PLANNER_FILE, _PLANNER_PIN)
    late._install_candidate(conn, _WRITER_FILE, _WRITER_PIN)


def _complete_usage(counts: tuple[int, ...]) -> contracts.UsageObservationV1:
    """按原累计口径构造 COMPLETE 用量观测。

    Args:
        counts: 未缓存、缓存读、缓存写、普通输出、推理输出五项计数。
    Returns:
        与原始写入器一致的用量观测。
    Raises:
        ValueError: 计数个数不是五项。
    """
    uncached, cached_read, cache_create, ordinary, reasoning = counts
    input_tokens, output_tokens = uncached + cached_read + cache_create, ordinary + reasoning
    return contracts.UsageObservationV1(
        1, contracts.UsageKindV1.COMPLETE, uncached, cached_read, cache_create, ordinary, reasoning,
        input_tokens, output_tokens, input_tokens + output_tokens,
    )


def _complete_outcome(
    keys: Row, arc: Row, counts: tuple[int, ...], *, raw: bytes | None = None,
) -> tuple[contracts.RunOutcomeEnvelopeV1, str]:
    """生成携带同一 COMPLETE 累计用量的原 C1 RESPONSE 与 DONE。"""
    use = _complete_usage(counts)
    usage_hash = contracts.hash_usage_observation_v1(use)
    usage_bytes = contracts.encode_usage_observation_v1(use)
    if raw is None:
        raw = canonical_json_bytes({"fixture": "synthetic complete estimate"})
    original, _ = writers._provider_outcome(arc, keys, raw, usage_kind=contracts.UsageKindV1.COMPLETE)
    history = contracts.parse_receipt_set_v1(original.lifecycle_receipt_set_canonical_bytes)
    receipts = []
    terminal = (contracts.ProviderLifecycleStateV1.RESPONSE, contracts.ProviderLifecycleStateV1.DONE)
    for entry in history.entries:
        if entry.receipt.lifecycle_state in terminal:
            receipt = replace(entry.receipt, usage_observation_bytes=usage_bytes, usage_observation_sha256=usage_hash)
            entry = replace(entry, receipt=receipt, receipt_sha256=contracts.hash_run_provider_receipt_v1(receipt))
        receipts.append(entry)
    envelope = contracts.build_result_envelope_v1(
        contracts._envelope_identity_v1(original), original.terminal_ordinal, replace(history, entries=tuple(receipts)),
        contracts.NativeDocumentV1("AgentAssessmentV1", 1, raw, sha256(raw).hexdigest()),
    )
    return envelope, usage_hash


def _prepare_p09_complete(conn: Connection, unit: Row) -> Row:
    """为同一事务内的 Q31 评估装入原生账单、估算和结算前驱。"""
    invocation = writers._prepare_before_cost_writers(conn, unit)
    _install_estimate_lane(conn)
    return invocation


def _settle_p09_complete(conn: Connection, unit: Row) -> Row:
    """提交两代实际估算结算并在冲突之后精确读回原首代。"""
    invocation, receipt = observed._sent_source(conn, unit)
    keys = {**unit, **invocation, "tenant": invocation["tenant_id"]}
    with (
        system_login.staged_system_engine(conn.engine) as bill_writer,
        system_login.staged_system_engine(conn.engine) as cost_writer,
    ):
        assert bill_writer.url.username != cost_writer.url.username
        pending = writers._call(bill_writer, writers._O31, writers._bill_request(bill_writer, keys, receipt))
        first_request = {
            **keys, "bill_match_generation": pending["bill_match_generation"], "match_sha256": pending["match_sha256"],
        }
        first = writers._call(cost_writer, _ESTIMATE, first_request)
        assert (first["cost_resolution_version"], first["effective_cost_basis"], first["billing_status"],
                first["effective_charge_minor"], first["adjustment_minor"]) == (1, "ESTIMATE", "PENDING", 4, 0)
        conflict = writers._call(bill_writer, writers._O31, writers._bill_request(bill_writer, keys, receipt, pending=pending))
        successor_request = {
            **keys, "bill_match_generation": conflict["bill_match_generation"], "match_sha256": conflict["match_sha256"],
        }
        successor = writers._call(cost_writer, _ESTIMATE, successor_request)
        assert (successor["cost_resolution_version"], successor["effective_cost_basis"], successor["billing_status"],
                successor["effective_charge_minor"], successor["adjustment_minor"]) == (2, "ESTIMATE", "CONFLICT", 4, 0)
        assert all(successor[f"prior_{name}"] == first[name] for name in native_cost._RESOLUTION)
        assert writers._call(cost_writer, _ESTIMATE, first_request) == first
    return successor


def _prepare_complete(
    admin: Engine, app: Engine, counts: tuple[int, ...], *, budget_period_end_after: timedelta | None = None,
) -> tuple[Row, Row, Row]:
    """按用量和可选账期在隔离引擎返回原调用、I/O 回执和 Q31，写入失败时传播异常。"""
    keys, _ = no_send._prepare(admin, app, o01_outcome=None, budget_period_end_after=budget_period_end_after)
    arc = {**keys, "id": keys["correlation_id"]}
    envelope, usage_hash = _complete_outcome(keys, arc, counts)
    outcome = commit_generic_fixture(app, arc, envelope=envelope)
    assert (outcome["host_outcome"], outcome["envelope_sha256"]) == ("RESULT_COMMITTED", envelope.envelope_sha256)
    receipt = billing._q32_from_envelope(keys, envelope.canonical_envelope_bytes)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        result = seed_invocation_result(conn, keys, usage_observation_sha256=usage_hash)
        assert (result["generic_envelope_sha256"], result["result_bytes"], result["usage_observation_sha256"]) == (
            outcome["envelope_sha256"], outcome["result_document_bytes"], usage_hash,
        )
        assert conn.execute(billing._INSERT_Q32, receipt).rowcount == 1
        _install_estimate_lane(conn)
    return keys, receipt, result


def _decimal_estimate(admin: Engine, keys: Row, counts: tuple[int, ...]) -> Decimal:
    """从已绑定的封存价格独立计算，只在总额上做一次半偶数舍入。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        pricing = conn.execute(_PRICING, keys).mappings().one()
    assert (pricing["state"], pricing["row_version"], pricing["formula_version"]) == ("SEALED", 1, 2)
    rates = tuple(pricing[key] for key in _RATE_FIELDS)
    assert all(isinstance(rate, Decimal) for rate in rates)
    assert rates == (100, 50, 100, 200, 200)
    with localcontext() as context:
        context.prec = 90
        raw = sum((Decimal(count) * rate for count, rate in zip(counts, rates, strict=True)), Decimal(0))
        minor = raw * Decimal(10) ** pricing["currency_minor_exponent"] / Decimal(1_000_000)
        return minor.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)


def _check_estimate(
    admin: Engine, keys: Row, result: Row, cost: Row, counts: tuple[int, ...], amount: Decimal | None,
) -> Row:
    """从 Q33 和原父键独立核对持久化用量、状态与成本链接。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        estimate = dict(conn.execute(_RETAINED_ESTIMATES, keys).mappings().one())
    input_tokens, output_tokens = sum(counts[:3]), sum(counts[3:])
    assert tuple(estimate[key] for key in _TOKEN_FIELDS) == (*counts, input_tokens, output_tokens, input_tokens + output_tokens)
    assert (estimate["usage_kind"], estimate["request_count"], estimate["usage_report_count"]) == ("COMPLETE", 1, 1)
    assert (estimate["estimate_version"], estimate["formula_version"], estimate["estimate_minor"], estimate["estimate_kind"]) == (
        1, 2, amount, "ESTIMATE_UNAVAILABLE" if amount is None else "POST_USAGE_ESTIMATE",
    )
    assert all(estimate[key] == result[key] for key in (
        "result_id", "result_version", "result_sha256", "usage_observation_sha256",
    ))
    assert all(estimate[key] == keys[key] for key in (
        *native_cost._EXPERIMENT, "invocation_id", "invocation_version", "intent_sha256",
        "pricing_snapshot_id", "pricing_snapshot_version", "pricing_snapshot_sha256", "currency",
    ))
    if amount is not None:
        assert all(estimate[key] == cost[key] for key in ("estimate_id", "estimate_version", "estimate_sha256"))
    else:
        assert all(cost[key] is None for key in ("estimate_id", "estimate_version", "estimate_sha256"))
    assert isinstance(raw := cost["resolution_bytes"], bytes)
    payload: JsonValue = loads(raw)
    assert isinstance(payload, dict) and payload["configured_estimate_sha256"] == estimate["estimate_sha256"]
    assert isinstance(stamp := estimate["created_at"], datetime) and stamp == cost["created_at"]
    fields = (
        *native_cost._EXPERIMENT, "invocation_id", "invocation_version", "intent_sha256",
        "result_id", "result_version", "result_sha256", "usage_observation_sha256",
        "pricing_snapshot_id", "pricing_snapshot_version", "pricing_snapshot_sha256", "estimate_id", "estimate_version",
        "request_count", "usage_report_count", *_TOKEN_FIELDS, "usage_kind", "estimate_kind",
    )
    preimage = [
        *(late._json_scalar(estimate[key]) for key in fields), str(amount) if amount is not None else None,
        late._json_scalar(estimate["currency"]), late._json_scalar(estimate["formula_version"]), codec._epoch_microseconds(stamp),
    ]
    assert codec._domain_hash("DAYU_STAGED_Q33_COMPLETE_ESTIMATE_V1", canonical_json_bytes(preimage)) == estimate["estimate_sha256"]
    return estimate


@pytest.mark.parametrize(("uncached", "expected", "conflict_order"), [
    pytest.param(100, 2, "after", id="half-even-down"),
    pytest.param(200, 4, "before", id="half-even-up"),
    pytest.param(10_200, None, None, id="over-hold-max"),
])
def test_staged_complete_usage_estimate_and_cost_are_atomic(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    uncached: int, expected: int | None, conflict_order: Literal["before", "after"] | None,
) -> None:
    """用原 O31 成对结算，验证实际预算、知识、提交确认和旧版本重放。"""
    admin, app = shadow_v6_candidate_pg
    counts = (uncached, 100, 20, 25, 15)
    keys, receipt, result = _prepare_complete(admin, app, counts)
    rounded = _decimal_estimate(admin, keys, counts)
    assert rounded == (104 if expected is None else expected)
    initial = writers._snapshot(admin, keys)
    genesis = writers._only_row(initial, writers._Q86)
    amount = Decimal(expected) if expected is not None else None
    charge = rounded if amount is not None else Decimal(100)
    cost_basis, terminal = ("ESTIMATE", "ESTIMATE_CHARGED") if amount is not None else ("MAX", "MAX_CHARGED")
    with system_login.staged_system_engine(admin) as bill_writer, system_login.staged_system_engine(admin) as cost_writer:
        pending = writers._call(bill_writer, writers._O31, writers._bill_request(bill_writer, keys, receipt))
        request = {**keys, "bill_match_generation": pending["bill_match_generation"], "match_sha256": pending["match_sha256"]}
        v6._assert_rejected(app, _ESTIMATE, request, "42501", f"permission denied for function {_ESTIMATE_ENTRY}")
        v6._assert_rejected(
            cost_writer, _ESTIMATE, {**request, "tenant_id": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
        )
        conflict: Row | None = None
        if conflict_order == "before":
            conflict = writers._call(bill_writer, writers._O31, writers._bill_request(bill_writer, keys, receipt, pending=pending))
            advanced = writers._snapshot(admin, keys)
            v6._assert_rejected(cost_writer, _ESTIMATE, {
                **keys, "bill_match_generation": conflict["bill_match_generation"], "match_sha256": conflict["match_sha256"],
            }, "23514", "STAGED_COMPLETE_COST_SOURCE_INVALID")
            assert writers._snapshot(admin, keys) == advanced
        if conflict_order == "after":
            prior_to_settle = writers._snapshot(admin, keys)
            with cost_writer.connect() as conn:
                transaction = conn.begin()
                v6._tenant(conn, keys)
                assert conn.execute(_ESTIMATE, request).mappings().one()["effective_charge_minor"] == charge
                transaction.rollback()
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                assert conn.execute(_RETAINED_ESTIMATES, keys).one_or_none() is None
            assert writers._snapshot(admin, keys) == prior_to_settle
        cost = writers._commit_and_replay(cost_writer, _ESTIMATE, request, monkeypatch)
        estimate = _check_estimate(admin, keys, result, cost, counts, amount)
        assert (cost["cost_resolution_version"], cost["cost_knowledge_commit_ordinal"], cost["source_kind"]) == (
            1, 1, "CONFIGURED_ESTIMATE" if amount is not None else "RESERVATION_TERMINAL",
        )
        assert (cost["effective_cost_basis"], cost["billing_status"], cost["effective_charge_minor"],
                cost["terminal_reservation_charged_minor"], cost["adjustment_minor"]) == (cost_basis, "PENDING", charge, charge, 0)
        assert (cost["billing_source_id"], cost["billing_source_version"], cost["billing_source_sha256"]) == (
            pending["match_id"], pending["match_version"], pending["match_sha256"],
        )
        settled = writers._snapshot(admin, keys)
        writers._verify_cost_authority(admin, keys, cost, genesis, cost)
        old_account = writers._only_row(initial, writers._Q26)
        assert writers._only_row(settled, writers._Q26) == {
            **old_account, "open_hold_minor": 0, "row_version": 1,
            "terminal_charged_minor": int(charge), "effective_committed_minor": int(charge),
        }
        old_hold = writers._only_row(initial, writers._Q27)
        hold = writers._only_row(settled, writers._Q27)
        assert hold == {**old_hold, "state": terminal, "charged_minor": int(charge),
                        "released_minor": 100 - int(charge), "row_version": 1, "settled_at": hold["settled_at"]}
        assert isinstance(stamp := hold["settled_at"], str) and datetime.fromisoformat(stamp) == cost["created_at"]
        assert len(settled[writers._Q28]) == 2 and set(initial[writers._Q28]) < set(settled[writers._Q28])
        effect_raw, = set(settled[writers._Q28]) - set(initial[writers._Q28])
        effect: JsonValue = loads(effect_raw)
        assert isinstance(effect, dict)
        assert (effect["effect_ordinal"], effect["effect_kind"], effect["amount_minor"]) == (1, terminal, int(charge))

        if conflict_order is not None:
            if conflict is None:
                conflict = writers._call(
                    bill_writer, writers._O31, writers._bill_request(bill_writer, keys, receipt, pending=pending),
                )
            successor_request = {**keys, "bill_match_generation": conflict["bill_match_generation"], "match_sha256": conflict["match_sha256"]}
            successor = writers._commit_and_replay(cost_writer, _ESTIMATE, successor_request, monkeypatch)
            assert (successor["cost_resolution_version"], successor["cost_knowledge_commit_ordinal"], successor["source_kind"],
                    successor["billing_status"],
                    successor["effective_cost_basis"], successor["effective_charge_minor"], successor["adjustment_minor"]) == (
                2, 2, "BILLING_SOURCE", "CONFLICT", cost_basis, charge, 0,
            )
            assert all(successor[f"prior_{name}"] == cost[name] for name in native_cost._RESOLUTION)
            writers._verify_cost_authority(admin, keys, successor, cost, successor)
            final = writers._snapshot(admin, keys)
            assert all(final[table] == settled[table] for table in (writers._Q26, writers._Q27, writers._Q28, writers._Q32))
            assert writers._call(cost_writer, _ESTIMATE, request) == cost
            assert _check_estimate(admin, keys, result, cost, counts, amount) == estimate
            assert writers._snapshot(admin, keys) == final

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            with pytest.raises(DBAPIError) as sealed, conn.begin_nested():
                conn.execute(text(f"UPDATE dayu_platform.{_Q25} SET reasoning_rate_per_million=0 WHERE tenant_id=:tenant_id"), keys)
            runtime._assert_rejection(sealed.value, "23514", "QUANT_STORAGE_PROFILE_VIOLATION")
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(text(f"UPDATE dayu_platform.{_Q33} SET estimate_minor=0 WHERE tenant_id=:tenant_id"), keys)
            runtime._assert_rejection(immutable.value, "23514", "QUANT_STORAGE_PROFILE_VIOLATION")


def test_staged_cost_v2_unavailable_uses_the_frozen_v1_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """保留原 UNAVAILABLE 结算和精确重放，估算分支保持为空。"""
    admin, app = shadow_v6_candidate_pg
    keys, receipt = writers._seed_observed_parent(admin, app, usage_kind=contracts.UsageKindV1.UNAVAILABLE)
    with admin.begin() as conn:
        _install_estimate_lane(conn)
        v6._tenant(conn, keys)
        assert conn.execute(_RETAINED_ESTIMATES, keys).one_or_none() is None
    before = writers._snapshot(admin, keys)
    genesis = writers._only_row(before, writers._Q86)
    with system_login.staged_system_engine(admin) as bill_writer, system_login.staged_system_engine(admin) as cost_writer:
        pending = writers._call(bill_writer, writers._O31, writers._bill_request(bill_writer, keys, receipt))
        params = {**keys, "bill_match_generation": pending["bill_match_generation"], "match_sha256": pending["match_sha256"]}
        cost = writers._commit_and_replay(cost_writer, _ESTIMATE, params, monkeypatch)
        assert (cost["effective_cost_basis"], cost["billing_status"], cost["effective_charge_minor"],
                cost["adjustment_minor"], cost["source_kind"]) == ("MAX", "PENDING", 100, 0, "RESERVATION_TERMINAL")
        assert all(cost[key] is None for key in ("estimate_id", "estimate_version", "estimate_sha256"))
        assert isinstance(raw := cost["resolution_bytes"], bytes)
        payload: JsonValue = loads(raw)
        assert isinstance(payload, dict) and payload["schema"] == "investment.staged-o32-cost-resolution"
        assert "configured_estimate_sha256" not in payload
        final = writers._snapshot(admin, keys)
        assert len(final[writers._Q52]) == len(final[writers._Q87]) == 1
        assert len(final[writers._Q86]) == len(final[writers._Q28]) == 2
        assert final[writers._Q32] == before[writers._Q32]
        assert writers._call(cost_writer, writers._O32, params) == cost
        assert writers._snapshot(admin, keys) == final
        writers._verify_cost_authority(admin, keys, cost, genesis, cost)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(_RETAINED_ESTIMATES, keys).one_or_none() is None
