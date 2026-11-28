"""验收已审合成账单、原生 MATCHED 和签名成本结算。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import dumps, loads
from queue import Queue
from secrets import token_hex
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy_cut
from tests.integration.investment import test_b0_nonempty_cost_knowledge as native_cost
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_staged_late_no_send as late
from tests.integration.investment import test_b0_staged_no_send_cost as no_send
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_IMPORT_ENTRY = "import_staged_provider_bill_batch_v1"
_MATCH_ENTRY = "append_staged_provider_billing_actual_v1"
_ACTUAL_ENTRY = "settle_staged_invocation_actual_cost_v1"
_IMPORT_FILE = "staged-o30-provider-bill-import.sql"
_MATCH_FILE = "staged-o31-provider-billing-actual.sql"
_ACTUAL_FILE = "staged-o32-billing-actual.sql"
_IMPORT_PIN = "899d8a6abaf1f7c6385b133fca98a341df81064cce2dcdb3a349427328608403"
_MATCH_PIN = "f3a8bad68a5215d1956ab0b77e64d99caad4042d791d0d67e98b5175ac1f27e8"
_ACTUAL_PIN = "13a767a820c1fe83e7f2748b1f44e8be655bb07096132bc8a12e9ffc772e9832"
_EXPORT_POLICY = "1be4d86fc171d3fc12d99b1a99ea88eb294cb14fc93d4280c0ef8feb3579ca60"
_REVIEW_ROLE = "dayu_staged_bill_export_reviewer"
_Q49 = "provider_bill_import_batches"
_Q50 = "provider_bill_lines"
_IMPORT_UNAPPROVED = "STAGED_O30_EXPORT_NOT_APPROVED"
_MATCH_INVALID = "STAGED_O31_ACTUAL_SOURCE_INVALID"
_COST_INVALID = "STAGED_ACTUAL_COST_SOURCE_INVALID"
_IMPORT = text(f"""
    SELECT (i.batch).bill_batch_id,(i.batch).bill_batch_version,(i.batch).batch_sha256,
           (i.line).provider_bill_line_id,(i.line).line_sha256,
           row_to_json(i.batch)::text AS batch_json,row_to_json(i.line)::text AS line_json
    FROM dayu_platform.{_IMPORT_ENTRY}(
        :tenant_id,:provider_billing_account_id,CAST(:provider_account_version AS bigint),
        CAST(:authenticated_export_receipt_sha256 AS char(64))) i
""")
_MATCH = text(f"""
    SELECT m.* FROM dayu_platform.{_MATCH_ENTRY}(
        {writers._INVOCATION},CAST(:prior_match_sha256 AS char(64)),:bill_batch_id,CAST(:bill_batch_version AS bigint),
        CAST(:provider_bill_line_id AS text),CAST(:line_sha256 AS char(64))) m
""")
_ACTUAL = text(f"""
    SELECT c.* FROM dayu_platform.{_ACTUAL_ENTRY}(
        {writers._INVOCATION},CAST(:bill_match_generation AS bigint),CAST(:match_sha256 AS char(64))) c
""")
_APPROVE = text("""
    INSERT INTO dayu_platform.staged_o30_reviewed_bill_exports_v1
      (tenant_id,provider_billing_account_id,provider_account_version,export_bytes)
    VALUES (:tenant_id,:provider_billing_account_id,:provider_account_version,:export_bytes)
""")
_IMPORT_READ = text("""
    SELECT row_to_json(b)::text,row_to_json(l)::text
    FROM dayu_platform.provider_bill_import_batches b
    JOIN dayu_platform.provider_bill_lines l
      USING (tenant_id,bill_batch_id,bill_batch_version,batch_sha256,provider_billing_account_id,
             provider_account_version,provider_account_digest,route_digest)
    WHERE (b.tenant_id,b.authenticated_export_receipt_sha256,l.provider_bill_line_id)
        =(:tenant_id,:authenticated_export_receipt_sha256,:provider_bill_line_id)
""")
_PENDING_ESTIMATE = text("""
    SELECT r.*
    FROM dayu_platform.model_invocation_cost_resolutions r
    JOIN dayu_platform.provider_bill_matches b
      ON (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
          r.invocation_id,r.invocation_version,r.intent_sha256,r.billing_source_generation,
          r.billing_source_id,r.billing_source_version,r.billing_source_sha256,r.billing_source_status,r.billing_status)
       = (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
          b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
          b.match_id,b.match_version,b.match_sha256,b.billing_status,b.billing_status)
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.invocation_id,r.invocation_version,r.intent_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :invocation_id,:invocation_version,:intent_sha256)
      AND (r.cost_resolution_version,r.source_kind,r.effective_cost_basis,r.billing_status,b.bill_match_generation,b.source_kind)
         =(1,'CONFIGURED_ESTIMATE','ESTIMATE','PENDING',1,'PENDING_RECEIPT')
""")


@contextmanager
def _reviewer_engine(admin: Engine) -> Iterator[Engine]:
    """创建独立继承审批权限的合成登录，结束时释放。"""
    login = f"dayu_staged_bill_review_{token_hex(8)}"
    password = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE ROLE "{login}" LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS '
            f"PASSWORD '{password}'",
        )
        conn.exec_driver_sql(f'GRANT {_REVIEW_ROLE} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    engine = create_engine(admin.url.set(username=login, password=password), hide_parameters=True)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')


def _install_actual_lane(conn: Connection) -> None:
    """装入原账单物理守卫和固定导入、匹配、结算例程。"""
    for ordinal, table in (("049", _Q49), ("050", _Q50)):
        late._install_original_storage_guard(conn, ordinal)
        conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{table} ENABLE ALWAYS TRIGGER tr_q{ordinal}_storage_v1")
    for name, pin in ((_IMPORT_FILE, _IMPORT_PIN), (_MATCH_FILE, _MATCH_PIN), (_ACTUAL_FILE, _ACTUAL_PIN)):
        late._install_candidate(conn, name, pin)


def _export_request(keys: Row, receipt: Row, net: int, suffix: str) -> Row:
    """从精确先前 I/O 构造独立待审的合成单行导出。"""
    assert isinstance(when := receipt["occurred_at"], datetime)
    assert isinstance(operation := receipt["operation"], str) and operation.startswith("synthetic:")
    epoch_us = (when - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
    wire: dict[str, JsonValue] = {
        "schema_name": "investment.staged-provider-bill-export", "schema_version": 1, "policy_sha256": _EXPORT_POLICY,
        **{key: late._json_scalar(keys[key]) for key in (
            "tenant_id", "provider_billing_account_id", "provider_account_version", "provider_account_digest",
            "route_digest", "currency",
        )},
        "provider_code": "CONTROLLED_NO_NETWORK", "export_ref": f"synthetic:export:{suffix}:{keys['invocation_id']}",
        "period_start_utc_us": str(epoch_us - 1), "period_end_utc_us": str(epoch_us + 1),
        "line": {
            "provider_bill_line_id": f"synthetic:line:{suffix}:{keys['invocation_id']}", "operation_id": operation,
            "logical_model": late._json_scalar(keys["logical_model"]), "physical_model": late._json_scalar(keys["physical_model"]),
            "gross_minor": str(net + 2), "tax_minor": "1", "discount_minor": "2", "credit_minor": "1", "net_minor": str(net),
        },
    }
    raw = canonical_json_bytes(wire)
    return {
        **keys, "export_bytes": raw,
        "authenticated_export_receipt_sha256": codec._domain_hash("DAYU_STAGED_O30_BILL_EXPORT_V1", raw),
    }


def _approve_export(reviewer: Engine, params: Row) -> None:
    """由有真实独立权限的登录在自己的事务批准原导出字节。"""
    with reviewer.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(_APPROVE, params).rowcount == 1


def _check_import(admin: Engine, keys: Row, params: Row, bill: Row, observed: Row, net: int) -> None:
    """核对 Q49/Q50 持久化原行、账号和独立净额算式。"""
    assert isinstance(batch_raw := bill["batch_json"], str) and isinstance(line_raw := bill["line_json"], str)
    batch: dict[str, JsonValue] = loads(batch_raw)
    line: dict[str, JsonValue] = loads(line_raw)
    assert all(batch[key] == late._json_scalar(keys[key]) and line[key] == batch[key] for key in (
        "tenant_id", "provider_billing_account_id", "provider_account_version", "provider_account_digest", "route_digest",
    ))
    assert (batch["authenticated_export_receipt_sha256"], batch["currency"], batch["state"]) == (
        params["authenticated_export_receipt_sha256"], keys["currency"], "IMPORTED",
    )
    assert (line["operation_id"], line["logical_model"], line["physical_model"], line["currency"]) == (
        observed["operation"], keys["logical_model"], keys["physical_model"], keys["currency"],
    )
    assert (line["gross_minor"], line["tax_minor"], line["discount_minor"], line["credit_minor"], line["net_minor"]) == (
        net + 2, 1, 2, 1, net,
    )
    assert isinstance(pio := observed["occurred_at"], datetime)
    for field, expected in (("period_start", pio - timedelta(microseconds=1)), ("period_end", pio + timedelta(microseconds=1))):
        assert isinstance(stamp := batch[field], str) and datetime.fromisoformat(stamp) == expected
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(_IMPORT_READ, {**params, **bill}).one() == (batch_raw, line_raw)


def _check_match(admin: Engine, keys: Row, pending: Row, imported: Row, actual: Row, observed: Row) -> None:
    """用原 Q51 编解码器独立验证匹配、来源和唯一前驱。"""
    assert (actual["bill_match_generation"], actual["source_kind"], actual["billing_status"], actual["prior_billing_status"]) == (
        2, "BILL_LINE", "MATCHED", "PENDING",
    )
    assert all(actual[f"prior_match_{key}"] == pending[f"match_{key}"] for key in ("id", "version", "sha256"))
    assert tuple(actual[key] for key in ("bill_batch_id", "bill_batch_version", "provider_bill_line_id", "bill_line_sha256")) == (
        imported["bill_batch_id"], imported["bill_batch_version"], imported["provider_bill_line_id"], imported["line_sha256"],
    )
    assert (actual["provider_operation_id"], actual["bill_operation_id"], actual["request_receipt_sha256"]) == (
        observed["operation"], observed["operation"], observed["receipt_sha256"],
    )
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        preimage = conn.execute(billing._MATCH_PREIMAGE, {"row": dumps(actual, default=str)}).scalar_one()
    assert isinstance(preimage, bytes) and sha256(preimage).hexdigest() == actual["match_sha256"]


def _check_adjustment(before: writers._SourceSnapshot, after: writers._SourceSnapshot, cost: Row, net: int) -> None:
    """核对 Q26 前后像、原 Q27 保持和 Q28 的完整签名后缀。"""
    delta = net - 4
    prior_account = writers._only_row(before, writers._Q26)
    assert prior_account["terminal_charged_minor"] == prior_account["effective_committed_minor"] == 4
    assert prior_account["applied_adjustment_minor"] == prior_account["open_hold_minor"] == 0
    assert isinstance(prior_version := prior_account["row_version"], int)
    expected = {**prior_account, "applied_adjustment_minor": delta, "effective_committed_minor": net,
                "row_version": prior_version + int(delta != 0)}
    if net > 1_000_000:
        expected.update(state="FROZEN", freeze_reason="BUDGET_LIMIT_EXCEEDED")
    assert writers._only_row(after, writers._Q26) == expected
    assert after[writers._Q27] == before[writers._Q27]
    hold = writers._only_row(after, writers._Q27)
    assert (hold["state"], hold["charged_minor"], hold["released_minor"], hold["row_version"]) == ("ESTIMATE_CHARGED", 4, 96, 1)
    if delta == 0:
        assert after[writers._Q28] == before[writers._Q28]
        return
    assert len(after[writers._Q28]) == 3 and set(before[writers._Q28]) < set(after[writers._Q28])
    added, = set(after[writers._Q28]) - set(before[writers._Q28])
    effect: JsonValue = loads(added)
    assert isinstance(effect, dict)
    assert (effect["effect_ordinal"], effect["effect_kind"], effect["amount_minor"]) == (2, "ACTUAL_SIGNED_ADJUSTMENT", delta)
    assert all(effect[key] == late._json_scalar(cost[key]) for key in (
        "tenant_id", *native_cost._RESOLUTION, *(key for key in native_cost._BUDGET if key not in ("period_start", "period_end")),
    ))
    for key in ("period_start", "period_end", "created_at"):
        assert isinstance(stamp := effect[key], str) and datetime.fromisoformat(stamp) == cost[key]
    suffix = (
        ("experiment_id", "experiment_id"), ("experiment_version", "experiment_version"),
        ("experiment_config_sha256", "experiment_config_sha256"), ("invocation_id", "invocation_id"),
        ("invocation_version", "invocation_version"), ("intent_sha256", "intent_sha256"),
    )
    assert all(effect[f"resolution_{column}"] == late._json_scalar(cost[source]) for column, source in suffix)
    identity = [
        *(late._json_scalar(cost[field]) for field in (
            "tenant_id", "budget_account_id", "budget_account_version", "reservation_id", "reservation_fingerprint",
            "budget_subject_id", "budget_subject_version", "budget_subject_sha256", *native_cost._RESOLUTION,
        )),
        str(delta),
    ]
    assert effect["effect_fingerprint"] == codec._domain_hash("DAYU_STAGED_O32_ACTUAL_EFFECT_V1", canonical_json_bytes(identity))


def _partition_budget_snapshot(
    snapshot: writers._SourceSnapshot, resolution: Row,
) -> tuple[writers._SourceSnapshot, writers._SourceSnapshot]:
    """按结算身份分割完整租户预算快照，返回命中和余集。遇到不完整行或无时区时间时失败。"""
    account_identity = ("tenant_id", "budget_account_id", "budget_account_version", "currency", "budget_policy_sha256")
    reservation_identity = (
        *account_identity, "reservation_id", "reservation_fingerprint",
        "budget_subject_id", "budget_subject_version", "budget_subject_sha256",
    )
    period = (resolution["period_start"], resolution["period_end"])
    assert all(isinstance(stamp, datetime) and stamp.utcoffset() is not None for stamp in period)
    selected: writers._SourceSnapshot = {}
    complement: writers._SourceSnapshot = {}
    for table, identity in (
        (writers._Q26, account_identity), (writers._Q27, reservation_identity), (writers._Q28, reservation_identity),
    ):
        expected = tuple(late._json_scalar(resolution[field]) for field in identity)
        matching: list[str] = []
        remaining: list[str] = []
        for raw in snapshot[table]:
            row: JsonValue = loads(raw)
            assert isinstance(row, dict)
            start, end = row["period_start"], row["period_end"]
            assert isinstance(start, str) and isinstance(end, str)
            row_period = (datetime.fromisoformat(start), datetime.fromisoformat(end))
            assert all(stamp.utcoffset() is not None for stamp in row_period)
            destination = matching if row_period == period and tuple(row[field] for field in identity) == expected else remaining
            destination.append(raw)
        selected[table] = tuple(matching)
        complement[table] = tuple(remaining)
    return selected, complement


def _check_scoped_adjustment(
    before: writers._SourceSnapshot, after: writers._SourceSnapshot, prior: Row, cost: Row, net: int,
) -> None:
    """用原估算与签名实付核对目标预算分区和原始余集。身份、旧后缀或余集变动时失败。"""
    assert all(cost[field] == prior[field] for field in ("tenant_id", *native_cost._BUDGET))
    before_scoped, before_complement = _partition_budget_snapshot(before, prior)
    after_scoped, after_complement = _partition_budget_snapshot(after, prior)
    assert len(before_complement[writers._Q26]) == len(before_complement[writers._Q27]) == 1
    assert before_complement[writers._Q28]
    assert after_complement == before_complement
    effects = before_scoped[writers._Q28]
    assert len(effects) == 2
    history: set[tuple[int, str, int]] = set()
    for raw in effects:
        row: JsonValue = loads(raw)
        assert isinstance(row, dict)
        ordinal, kind, amount = row["effect_ordinal"], row["effect_kind"], row["amount_minor"]
        assert isinstance(ordinal, int) and isinstance(kind, str) and isinstance(amount, int)
        history.add((ordinal, kind, amount))
    assert history == {(0, "HOLD_COMMITTED", 100), (1, "ESTIMATE_CHARGED", 4)}
    _check_adjustment(before_scoped, after_scoped, cost, net)


def _advance_actual(
    admin: Engine, keys: Row, receipt: Row, net: int = 3, *, monkeypatch: pytest.MonkeyPatch | None = None,
    scope_budget_snapshot: bool = False,
) -> tuple[Row, Row]:
    """用隔离库、调用键、回执、实付金额及可选分区核验结算，返回匹配和实付行，回读或重放失配时失败。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        prior = dict(conn.execute(_PENDING_ESTIMATE, keys).mappings().one())
    assert (prior["terminal_reservation_charged_minor"], prior["effective_charge_minor"], prior["adjustment_minor"]) == (4, 4, 0)
    pending = {f"match_{field}": prior[f"billing_source_{field}"] for field in ("id", "version", "sha256")}
    persist = writers._call if monkeypatch is None else partial(writers._commit_and_replay, monkeypatch=monkeypatch)
    with (
        _reviewer_engine(admin) as reviewer,
        system_login.staged_system_engine(admin) as bill_writer,
        system_login.staged_system_engine(admin) as cost_writer,
    ):
        source = _export_request(keys, receipt, net, "actual")
        _approve_export(reviewer, source)
        imported = persist(bill_writer, _IMPORT, source)
        _check_import(admin, keys, source, imported, receipt, net)
        match_params = {**keys, **imported, "prior_match_sha256": pending["match_sha256"]}
        matched = persist(bill_writer, _MATCH, match_params)
        _check_match(admin, keys, pending, imported, matched, receipt)
        before = writers._snapshot(admin, keys)
        actual_params = {**keys, "bill_match_generation": 2, "match_sha256": matched["match_sha256"]}
        actual = persist(cost_writer, _ACTUAL, actual_params)
        after = writers._snapshot(admin, keys)
        assert (actual["cost_resolution_version"], actual["effective_cost_basis"], actual["billing_status"],
                actual["effective_charge_minor"], actual["adjustment_minor"]) == (2, "ACTUAL", "MATCHED", net, net - 4)
        if scope_budget_snapshot:
            _check_scoped_adjustment(before, after, prior, actual, net)
        else:
            _check_adjustment(before, after, actual, net)
        writers._verify_cost_authority(admin, keys, actual, prior, actual)
        prior_params = {
            **keys, "bill_match_generation": 1, "match_sha256": pending["match_sha256"],
        }
        for engine, entry, params, committed in (
            (cost_writer, _ACTUAL, prior_params, prior),
            (bill_writer, _IMPORT, source, imported),
            (bill_writer, _MATCH, match_params, matched),
            (cost_writer, _ACTUAL, actual_params, actual),
        ):
            assert writers._call(engine, entry, params) == committed
            if scope_budget_snapshot:
                assert writers._snapshot(admin, keys) == after
        if not scope_budget_snapshot:
            assert writers._snapshot(admin, keys) == after
    return matched, actual


@pytest.mark.parametrize("net", [
    pytest.param(3, id="signed-decrease"), pytest.param(4, id="no-adjustment"), pytest.param(1_000_001, id="over-limit-freeze"),
])
def test_staged_provider_actual_keeps_estimate_and_applies_only_signed_difference(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, net: int,
) -> None:
    """经原生导入、匹配和结算提交实际账单，并验证旧估算与回执可重放。"""
    admin, app = shadow_v6_candidate_pg
    counts = complete._P09_COMPLETE_COUNTS
    keys, observed, result = complete._prepare_complete(admin, app, counts)
    assert complete._decimal_estimate(admin, keys, counts) == Decimal(4)
    with admin.begin() as conn:
        _install_actual_lane(conn)
    genesis = writers._only_row(writers._snapshot(admin, keys), writers._Q86)
    with (
        _reviewer_engine(admin) as reviewer,
        system_login.staged_system_engine(admin) as bill_writer,
        system_login.staged_system_engine(admin) as cost_writer,
    ):
        assert len({reviewer.url.username, bill_writer.url.username, cost_writer.url.username}) == 3
        pending_params = writers._bill_request(bill_writer, keys, observed)
        pending = writers._commit_and_replay(bill_writer, writers._O31, pending_params, monkeypatch)
        writers._check_bill(admin, pending, pending_params, observed)
        initial_params = {**keys, "bill_match_generation": 1, "match_sha256": pending["match_sha256"]}
        estimate_cost = writers._commit_and_replay(cost_writer, complete._ESTIMATE, initial_params, monkeypatch)
        estimate = complete._check_estimate(admin, keys, result, estimate_cost, counts, Decimal(4))
        writers._verify_cost_authority(admin, keys, estimate_cost, genesis, estimate_cost)
        assert (estimate_cost["effective_cost_basis"], estimate_cost["billing_status"], estimate_cost["effective_charge_minor"]) == (
            "ESTIMATE", "PENDING", 4,
        )
        assert writers._call(cost_writer, _ACTUAL, initial_params) == estimate_cost

        source = _export_request(keys, observed, net, "initial")
        v6._assert_rejected(app, _IMPORT, source, "42501", f"permission denied for function {_IMPORT_ENTRY}")
        v6._assert_rejected(reviewer, _IMPORT, source, "42501", f"permission denied for function {_IMPORT_ENTRY}")
        v6._assert_rejected(bill_writer, _APPROVE, source, "42501", "permission denied for table staged_o30_reviewed_bill_exports_v1")
        v6._assert_rejected(bill_writer, _IMPORT, source, "23514", _IMPORT_UNAPPROVED)
        assert isinstance(raw_export := source["export_bytes"], bytes)
        bad_export: dict[str, JsonValue] = loads(raw_export)
        assert isinstance(bad_line := bad_export["line"], dict)
        bad_line["net_minor"] = str(net + 1)
        v6._assert_rejected(
            reviewer, _APPROVE, {**source, "export_bytes": canonical_json_bytes(bad_export)},
            "23514", "STAGED_O30_EXPORT_SOURCE_INVALID",
        )
        _approve_export(reviewer, source)
        imported = writers._commit_and_replay(bill_writer, _IMPORT, source, monkeypatch)
        _check_import(admin, keys, source, imported, observed, net)
        match_params = {**source, **imported, "prior_match_sha256": pending["match_sha256"]}
        v6._assert_rejected(app, _MATCH, match_params, "42501", f"permission denied for function {_MATCH_ENTRY}")
        v6._assert_rejected(bill_writer, _MATCH, {**match_params, "prior_match_sha256": "f" * 64}, "23514", _MATCH_INVALID)
        v6._assert_rejected(bill_writer, _MATCH, {**match_params, "line_sha256": "f" * 64}, "23514", _MATCH_INVALID)
        matched = writers._commit_and_replay(bill_writer, _MATCH, match_params, monkeypatch)
        _check_match(admin, keys, pending, imported, matched, observed)
        before_actual = writers._snapshot(admin, keys)

        actual_params = {**keys, "bill_match_generation": 2, "match_sha256": matched["match_sha256"]}
        v6._assert_rejected(app, _ACTUAL, actual_params, "42501", f"permission denied for function {_ACTUAL_ENTRY}")
        v6._assert_rejected(
            cost_writer, _ACTUAL, {**actual_params, "tenant_id": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
        )
        v6._assert_rejected(cost_writer, _ACTUAL, {**actual_params, "match_sha256": pending["match_sha256"]}, "23514", _COST_INVALID)
        assert writers._snapshot(admin, keys) == before_actual
        actual_cost = writers._commit_and_replay(cost_writer, _ACTUAL, actual_params, monkeypatch)
        assert (actual_cost["cost_resolution_version"], actual_cost["cost_knowledge_commit_ordinal"], actual_cost["source_kind"],
                actual_cost["effective_cost_basis"], actual_cost["billing_status"]) == (2, 2, "BILLING_SOURCE", "ACTUAL", "MATCHED")
        assert (actual_cost["terminal_reservation_charged_minor"], actual_cost["prior_effective_charge_minor"],
                actual_cost["effective_charge_minor"], actual_cost["adjustment_minor"]) == (4, 4, net, net - 4)
        assert all(actual_cost[f"prior_{key}"] == estimate_cost[key] for key in native_cost._RESOLUTION)
        assert all(actual_cost[f"billing_source_{key}"] == matched[f"match_{key}"] for key in ("id", "version", "sha256"))
        assert all(actual_cost[key] is None for key in ("estimate_id", "estimate_version", "estimate_sha256"))
        payload = canonical_json_bytes({
            "schema": "investment.staged-o32-actual-cost-resolution", "version": 1,
            "prior_cost_resolution_sha256": late._json_scalar(estimate_cost["cost_resolution_sha256"]),
            "billing_source_sha256": late._json_scalar(matched["match_sha256"]),
            "bill_line_sha256": late._json_scalar(imported["line_sha256"]), "currency": late._json_scalar(keys["currency"]),
            "effective_cost_basis": "ACTUAL", "effective_charge_minor": str(net), "adjustment_minor": str(net - 4),
        })
        assert actual_cost["resolution_bytes"] == payload
        after_actual = writers._snapshot(admin, keys)
        _check_adjustment(before_actual, after_actual, actual_cost, net)
        writers._verify_cost_authority(admin, keys, actual_cost, estimate_cost, actual_cost)
        assert writers._call(cost_writer, _ACTUAL, initial_params) == estimate_cost
        assert writers._call(bill_writer, writers._O31, pending_params) == pending
        assert writers._call(bill_writer, _MATCH, match_params) == matched
        assert writers._call(bill_writer, _IMPORT, source) == imported
        assert complete._check_estimate(admin, keys, result, estimate_cost, counts, Decimal(4)) == estimate
        assert writers._snapshot(admin, keys) == after_actual

        if net == 3:
            correction = _export_request(keys, observed, 4, "correction")
            _approve_export(reviewer, correction)
            retained_correction = writers._commit_and_replay(bill_writer, _IMPORT, correction, monkeypatch)
            _check_import(admin, keys, correction, retained_correction, observed, 4)
            v6._assert_rejected(bill_writer, _MATCH, {
                **correction, **retained_correction, "prior_match_sha256": pending["match_sha256"],
            }, "23514", "BILLING_MATCHED_TERMINAL_CORRECTION_INVALID")
            assert writers._call(bill_writer, _MATCH, match_params) == matched
            assert writers._call(cost_writer, _ACTUAL, actual_params) == actual_cost
            assert writers._snapshot(admin, keys) == after_actual


def test_staged_actual_match_rechecks_bill_lines_after_concurrent_import(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """匹配等待独立导入提交后，以实际数据库中的两条来源拒绝归属。"""
    admin, app = shadow_v6_candidate_pg
    keys, observed, _ = complete._prepare_complete(admin, app, complete._P09_COMPLETE_COUNTS)
    with admin.begin() as conn:
        _install_actual_lane(conn)
    with (
        _reviewer_engine(admin) as reviewer,
        system_login.staged_system_engine(admin) as importer,
        system_login.staged_system_engine(admin) as matcher,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        pending = writers._call(matcher, writers._O31, writers._bill_request(matcher, keys, observed))
        source = _export_request(keys, observed, 3, "first")
        correction = _export_request(keys, observed, 4, "concurrent")
        _approve_export(reviewer, source)
        _approve_export(reviewer, correction)
        imported = writers._call(importer, _IMPORT, source)
        params = {**source, **imported, "prior_match_sha256": pending["match_sha256"]}
        before = writers._snapshot(admin, keys)
        pids: Queue[int] = Queue()
        with importer.begin() as active, admin.connect() as observer:
            v6._tenant(active, correction)
            second = dict(active.execute(_IMPORT, correction).mappings().one())
            owner_pid = active.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(owner_pid, int)
            competing = pool.submit(no_send._call_waiting, matcher, _MATCH, params, pids)
            waiting_pid = pids.get(timeout=no_send._LOCK_WAIT_SECONDS)
            no_send._assert_waiting_on(observer, competing, locker=owner_pid, waiting=waiting_pid)
        with pytest.raises(DBAPIError) as ambiguous:
            competing.result(timeout=no_send._LOCK_WAIT_SECONDS)
        runtime._assert_rejection(ambiguous.value, "23514", _MATCH_INVALID)
        _check_import(admin, keys, source, imported, observed, 3)
        _check_import(admin, keys, correction, second, observed, 4)
        assert writers._snapshot(admin, keys) == before
        conflict_request = writers._bill_request(matcher, keys, observed, pending=pending)
        conflict = writers._call(matcher, writers._O31, conflict_request)
        assert (conflict["bill_match_generation"], conflict["billing_status"]) == (2, "CONFLICT")
        terminal = writers._snapshot(admin, keys)
        v6._assert_rejected(matcher, _MATCH, params, "23514", "BILLING_STATUS_TERMINAL_REOPEN")
        assert writers._snapshot(admin, keys) == terminal


_ACTUAL_MUTATION_XIDS = text("""
    SELECT xmin::text FROM dayu_platform.model_budget_accounts WHERE tenant_id=:tenant_id
    UNION ALL
    SELECT xmin::text FROM dayu_platform.model_budget_effects WHERE tenant_id=:tenant_id AND effect_ordinal=2
    UNION ALL
    SELECT xmin::text FROM dayu_platform.model_invocation_cost_resolutions
    WHERE tenant_id=:tenant_id AND cost_resolution_version=2
    UNION ALL
    SELECT xmin::text FROM dayu_platform.cost_resolution_knowledge_commits
    WHERE tenant_id=:tenant_id AND cost_knowledge_commit_ordinal=2
    UNION ALL
    SELECT xmin::text FROM dayu_platform.cost_resolution_knowledge_heads WHERE tenant_id=:tenant_id
""")



def _read_actual_write_xid(admin: Engine, keys: Row) -> str:
    """按合成租户从独立只读连接返回五类行共同的 xmin，身份分裂或缺行时抛断言。"""
    admin.dispose()
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(reader, keys)
        xids = reader.execute(_ACTUAL_MUTATION_XIDS, keys).scalars().all()
    assert len(xids) == 5
    xid, = set(xids)
    assert isinstance(xid, str)
    return xid


@pytest.mark.parametrize("first_commits", [
    pytest.param(True, id="first-commits"),
    pytest.param(False, id="first-rolls-back"),
])
def test_staged_actual_settlement_has_one_writer_under_contention(
    shadow_v6_candidate_pg: tuple[Engine, Engine], first_commits: bool,
) -> None:
    """两条独立 O32 登录竞争同一实际费用，回读原生行及物理写事务。

    Args:
        shadow_v6_candidate_pg: 全新隔离库的管理和原应用引擎。
        first_commits: 首次尝试保留提交或在并发连接等待时回滚。
    Returns:
        无。
    Raises:
        AssertionError: 物理锁等待、持久写入、重放或费用历史不一致。
    """
    admin, app = shadow_v6_candidate_pg
    keys, observed, _ = complete._prepare_complete(admin, app, complete._P09_COMPLETE_COUNTS)
    with admin.begin() as conn:
        _install_actual_lane(conn)
    with (
        _reviewer_engine(admin) as reviewer,
        system_login.staged_system_engine(admin) as first,
        system_login.staged_system_engine(admin) as second,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        assert len({reviewer.url.username, first.url.username, second.url.username}) == 3
        pending = writers._call(first, writers._O31, writers._bill_request(first, keys, observed))
        initial = {**keys, "bill_match_generation": 1, "match_sha256": pending["match_sha256"]}
        estimate = writers._call(first, complete._ESTIMATE, initial)
        assert (estimate["effective_cost_basis"], estimate["effective_charge_minor"]) == ("ESTIMATE", 4)
        source = _export_request(keys, observed, 3, "o32-contested")
        _approve_export(reviewer, source)
        imported = writers._call(first, _IMPORT, source)
        _check_import(admin, keys, source, imported, observed, 3)
        matched = writers._call(first, _MATCH, {**source, **imported, "prior_match_sha256": pending["match_sha256"]})
        _check_match(admin, keys, pending, imported, matched, observed)
        params = {**keys, "bill_match_generation": 2, "match_sha256": matched["match_sha256"]}
        before = writers._snapshot(admin, keys)
        pids: Queue[int] = Queue()
        with first.connect() as active, active.begin() as transaction, admin.connect() as observer:
            v6._tenant(active, params)
            provisional = dict(active.execute(_ACTUAL, params).mappings().one())
            locker = active.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(locker, int)
            waiting = pool.submit(no_send._call_waiting, second, _ACTUAL, params, pids)
            waiting_pid = pids.get(timeout=no_send._LOCK_WAIT_SECONDS)
            assert waiting_pid != locker
            no_send._assert_waiting_on(observer, waiting, locker=locker, waiting=waiting_pid)
            assert writers._snapshot(admin, keys) == before
            if first_commits:
                transaction.commit()
            else:
                transaction.rollback()

        settled = waiting.result(timeout=no_send._LOCK_WAIT_SECONDS)
        assert (settled["cost_resolution_version"], settled["cost_knowledge_commit_ordinal"], settled["effective_cost_basis"],
                settled["effective_charge_minor"], settled["adjustment_minor"]) == (2, 2, "ACTUAL", 3, -1)
        if first_commits:
            assert settled == provisional
        else:
            assert settled["cost_resolution_sha256"] != provisional["cost_resolution_sha256"]
        # 行 xmin 可来自 PL/pgSQL 写子事务，按同一批持久行核对。
        writer_xid = _read_actual_write_xid(admin, keys)

        after = writers._snapshot(admin, keys)
        _check_adjustment(before, after, settled, 3)
        writers._verify_cost_authority(admin, keys, settled, estimate, settled)
        assert len(after[writers._Q52]) == 2 and len(after[writers._Q86]) == 3
        assert all(after[table] == before[table] for table in (writers._Q27, writers._Q32, writers._Q51))
        first.dispose()
        assert writers._call(first, _ACTUAL, initial) == estimate
        assert writers._call(first, _ACTUAL, params) == settled
        assert writers._snapshot(admin, keys) == after
        assert _read_actual_write_xid(admin, keys) == writer_xid


def _open_next_budget_period(
    admin: Engine, keys: Row, original_account: dict[str, JsonValue], period_end: datetime,
) -> tuple[str, datetime]:
    """在隔离库跨过原期末，按原账户系列写入空的新期，返回新行和期末，写入失败时传播异常。"""
    next_end = period_end + timedelta(days=1)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql("SET LOCAL statement_timeout = '25s'")
        conn.execute(text("""
            SELECT pg_catalog.pg_sleep(GREATEST(0,
                EXTRACT(EPOCH FROM CAST(:period_end AS timestamptz) - pg_catalog.clock_timestamp())))
        """), {"period_end": period_end})
        opened_at = writers._clock(conn)
        assert period_end <= opened_at < next_end
        new_account = {
            **original_account, "budget_account_version": 2, "period_start": period_end, "period_end": next_end,
            "terminal_charged_minor": 0, "applied_adjustment_minor": 0, "effective_committed_minor": 0,
            "open_hold_minor": 0, "row_version": 0, "created_at": opened_at,
        }
        retained = conn.execute(text("""
            INSERT INTO dayu_platform.model_budget_accounts AS b
            SELECT r.* FROM pg_catalog.json_populate_record(
                NULL::dayu_platform.model_budget_accounts, CAST(:row AS json)) AS r
            RETURNING row_to_json(b)::text
        """), {"row": dumps(new_account, default=str)}).scalar_one()
    assert isinstance(retained, str)
    return retained, next_end


@pytest.mark.parametrize(
    ("close_original_period", "net"),
    [
        pytest.param(False, 3, id="elapsed-active"),
        pytest.param(True, 3, id="closed-signed-decrease"),
        pytest.param(True, 4, id="closed-no-adjustment"),
        pytest.param(True, 1_000_001, id="closed-over-limit-freeze"),
    ],
)
def test_late_actual_settlement_keeps_the_original_budget_period(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    close_original_period: bool, net: int,
) -> None:
    """按给定账户状态及净额验收跨期归属，持久结算或重放不一致时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    counts = complete._P09_COMPLETE_COUNTS
    keys, observed, result = complete._prepare_complete(admin, app, counts, budget_period_end_after=timedelta(seconds=20))
    assert isinstance(period_start := keys["period_start"], datetime)
    assert isinstance(period_end := keys["period_end"], datetime)
    assert isinstance(observed_at := observed["occurred_at"], datetime)
    assert period_start <= observed_at < period_end
    with admin.begin() as conn:
        _install_actual_lane(conn)

    with (
        _reviewer_engine(admin) as reviewer,
        system_login.staged_system_engine(admin) as bill_writer,
        system_login.staged_system_engine(admin) as cost_writer,
    ):
        pending = writers._call(bill_writer, writers._O31, writers._bill_request(bill_writer, keys, observed))
        initial = {**keys, "bill_match_generation": 1, "match_sha256": pending["match_sha256"]}
        estimate = writers._call(cost_writer, complete._ESTIMATE, initial)
        complete._check_estimate(admin, keys, result, estimate, counts, Decimal(4))
        assert isinstance(estimated_at := estimate["created_at"], datetime)
        assert observed_at <= estimated_at < period_end
        assert all(estimate[key] == keys[key] for key in native_cost._BUDGET)

        original = writers._snapshot(admin, keys)
        original_account = writers._only_row(original, writers._Q26)
        assert (original_account["budget_account_version"], original_account["state"]) == (1, "ACTIVE")
        next_account, next_end = _open_next_budget_period(admin, keys, original_account, period_end)
        if close_original_period:
            # 由合成期末夹具改变旧账户状态，仍通过真实 Q26 双守卫和 O32 的物理权限。
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                assert conn.execute(text("""
                    UPDATE dayu_platform.model_budget_accounts
                    SET state='CLOSED', row_version=row_version+1
                    WHERE (tenant_id,budget_account_id,budget_account_version,period_start,period_end,currency,budget_policy_sha256)
                        =(:tenant_id,:budget_account_id,:budget_account_version,:period_start,:period_end,:currency,:budget_policy_sha256)
                      AND state='ACTIVE' AND open_hold_minor=0 AND pg_catalog.clock_timestamp()>=period_end
                """), keys).rowcount == 1

        source = _export_request(keys, observed, net, "cross-budget-period")
        _approve_export(reviewer, source)
        imported = writers._commit_and_replay(bill_writer, _IMPORT, source, monkeypatch)
        _check_import(admin, keys, source, imported, observed, net)
        assert isinstance(batch_json := imported["batch_json"], str)
        batch: dict[str, JsonValue] = loads(batch_json)
        assert isinstance(imported_stamp := batch["created_at"], str)
        imported_at = datetime.fromisoformat(imported_stamp)
        assert period_end <= imported_at < next_end

        match_params = {**keys, **imported, "prior_match_sha256": pending["match_sha256"]}
        matched = writers._commit_and_replay(bill_writer, _MATCH, match_params, monkeypatch)
        _check_match(admin, keys, pending, imported, matched, observed)
        assert all(matched[key] == keys[key] for key in (
            *native_cost._EXPERIMENT, "invocation_id", "invocation_version", "intent_sha256",
            "pricing_snapshot_id", "pricing_snapshot_version", "pricing_snapshot_sha256",
        ))
        before_actual = writers._snapshot(admin, keys)
        assert len(before_actual[writers._Q26]) == 2 and next_account in before_actual[writers._Q26]
        original_before = tuple(raw for raw in before_actual[writers._Q26] if raw != next_account)
        previous_account = writers._only_row({writers._Q26: original_before}, writers._Q26)
        expected_account = {**original_account, "state": "CLOSED", "row_version": 2} if close_original_period else original_account
        assert previous_account == expected_account

        actual_params = {**keys, "bill_match_generation": 2, "match_sha256": matched["match_sha256"]}
        actual = writers._commit_and_replay(cost_writer, _ACTUAL, actual_params, monkeypatch)
        assert (actual["cost_resolution_version"], actual["effective_cost_basis"], actual["billing_status"],
                actual["effective_charge_minor"], actual["adjustment_minor"]) == (2, "ACTUAL", "MATCHED", net, net - 4)
        assert all(actual[key] == estimate[key] for key in native_cost._BUDGET)
        assert isinstance(settled_at := actual["created_at"], datetime)
        assert imported_at <= settled_at < next_end
        after_actual = writers._snapshot(admin, keys)
        # 单独比较新期完整行，再复用原预约及有符号预算流水的核对。
        assert len(after_actual[writers._Q26]) == 2 and next_account in after_actual[writers._Q26]
        original_after = tuple(raw for raw in after_actual[writers._Q26] if raw != next_account)
        _check_adjustment(
            {**before_actual, writers._Q26: original_before},
            {**after_actual, writers._Q26: original_after},
            actual, net,
        )
        writers._verify_cost_authority(admin, keys, actual, estimate, actual)
        assert writers._call(cost_writer, _ACTUAL, initial) == estimate
        assert writers._call(cost_writer, _ACTUAL, actual_params) == actual
        assert writers._snapshot(admin, keys) == after_actual


def test_late_invoice_does_not_reopen_initial_unavailable_billing(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从真实 C1 不可用父链留存晚到发票，匹配入口须保留原终态。

    Args:
        shadow_v6_candidate_pg: 合成 PostgreSQL 的管理与受限应用引擎。
        monkeypatch: 隔离模拟成交配置及提交响应故障。
    Returns:
        无。
    Raises:
        AssertionError: 终态、外部证据、拒绝原因或成本历史失配。
    """
    admin, app = shadow_v6_candidate_pg
    buy_cut._install_lanes(admin)
    unit, _ = buy_cut._fill_buy(admin, app, monkeypatch)
    unit = {**unit, "tenant": unit["tenant_id"]}
    terminal_cost = buy_cut._prepare_sent_cost(admin, app, unit)
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        invocation: Row = dict(conn.execute(billing._DURABLE_SOURCE, unit).mappings().one())
        raw = invocation.pop("envelope_bytes")
        assert isinstance(raw, bytes)
        unavailable = billing._q32_from_envelope(invocation, raw)
        assert (unavailable["state"], unavailable["operation"]) == ("UNAVAILABLE", None)
        late._install_original_storage_guard(conn, "051")
        conn.exec_driver_sql("ALTER TABLE dayu_platform.provider_bill_matches ENABLE ALWAYS TRIGGER tr_q051_storage_v1")
        late._install_candidate(conn, "staged-o31-provider-billing-conflict.sql", writers._O31_PIN)
        _install_actual_lane(conn)
    assert (terminal_cost["cost_resolution_version"], terminal_cost["billing_status"],
            terminal_cost["effective_charge_minor"], terminal_cost["adjustment_minor"]) == (1, "UNAVAILABLE", 100, 0)
    keys = {**unit, **invocation}
    # 发票提供自己的操作 ID，Q32 从 C1 持久保留为空。
    export_operation = {**unavailable, "operation": f"synthetic:late-unattributed:{invocation['invocation_id']}"}
    source = _export_request(keys, export_operation, 3, "unavailable-terminal")
    before = writers._snapshot(admin, keys)
    assert len(before[writers._Q51]) == len(before[writers._Q52]) == 1
    with _reviewer_engine(admin) as reviewer, system_login.staged_system_engine(admin) as system:
        _approve_export(reviewer, source)
        imported = writers._commit_and_replay(system, _IMPORT, source, monkeypatch)
        _check_import(admin, keys, source, imported, export_operation, 3)
        params = {**source, **imported, "prior_match_sha256": terminal_cost["billing_source_sha256"]}
        with pytest.raises(DBAPIError) as denied:
            writers._call(system, _MATCH, params)
        assert writers._call(system, _IMPORT, source) == imported
    assert writers._snapshot(admin, keys) == before
    runtime._assert_rejection(denied.value, "23514", "BILLING_STATUS_TERMINAL_REOPEN")
