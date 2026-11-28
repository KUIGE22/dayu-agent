"""在原 P1 物理外键下验证 O44 的 CASH 与 QUANTITY 预约回执。"""

from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.test_b0_o44_replay import economic_replay_pg as economic_replay_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_Row = dict[str, SqlScalar]
_SCHEMA = "dayu_platform"
_EFFECTS = "execution_effect_bundles"
_RESERVATIONS = "shadow_reservations"
_BASELINE_BATCHES = "baseline_allocation_batches"
_BASELINE_LINES = "baseline_allocation_lines"
_TREATMENT_LINES = "treatment_lines"
_PROPOSALS = "trade_proposals"
_PROPOSAL_LINES = "trade_proposal_lines"
_VERDICTS = "risk_verdicts"
_RISK_TABLES = frozenset((
    _BASELINE_BATCHES, _BASELINE_LINES, _TREATMENT_LINES, _PROPOSALS,
    _PROPOSAL_LINES, _VERDICTS, _EFFECTS, _RESERVATIONS,
))
_BASELINE_SCHEMA = "investment.baseline-input-snapshot"
_STAMP = phase._STAMP
_DIGEST = phase._named_digest
_POLICY_KEY = ("policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_SNAPSHOT_KEY_PREFIXES = ("input_snapshot_", "valuation_snapshot_", "market_event_snapshot_")
_RESERVATION_SCOPE = (*genesis._IDENTITY, *phase._UNIT_KEY[4:], "execution_window_id")
_EFFECT_LINEAGE = (
    *phase._UNIT_KEY[4:], "execution_window_id", "effect_kind", "effect_ordinal",
    "effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256",
)
_ECONOMIC_TRIPLE = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_Q74_RESERVATION_FIELDS = (
    *phase._UNIT_KEY[4:], "execution_window_id", "effect_key_sha256", "resource_kind",
    "cash_account_id", "cash_currency", "position_lot_id", "position_security_id",
    "position_lot_creation_sha256", "resource_identity_sha256",
)
_CASH = "CASH"
_QUANTITY = "QUANTITY"
_ADMISSION = runtime._Operation("ADMISSION", 2)
_FOLLOWUP = runtime._Operation("CANCEL", 3)
_PROJECTION_CONFLICT = "PROJECTION_IDEMPOTENCY_CONFLICT"
_ACK_LOSS = "synthetic O44 reservation COMMIT acknowledgement loss"
_READ_RESERVATION = text(f"""
    SELECT * FROM {_SCHEMA}.{_RESERVATIONS} WHERE tenant_id=:tenant_id AND reservation_id=:reservation_id
""")


def _insert(conn: Connection, table: str, row: _Row) -> None:
    """参数为连接、固定关系与合成行。写入单行，数据库拒绝时传播异常。"""
    assert table in _RISK_TABLES
    columns = ", ".join(row)
    binds = ", ".join(f":{column}" for column in row)
    conn.execute(text(f"INSERT INTO {_SCHEMA}.{table} ({columns}) VALUES ({binds})"), row)


def _unit_scope(conn: Connection, portfolio: _Row, lot: _Row) -> tuple[_Row, _Row]:
    """参数为连接、组合与持仓。写入同租户快照、批次、单元和槽，返回范围和策略，失败时传播异常。"""
    experiment = {name: portfolio[name] for name in phase._EXPERIMENT_KEY}
    tenant = experiment["tenant_id"]
    artifact_id = portfolio["funding_artifact_id"]
    assert isinstance(tenant, UUID) and isinstance(artifact_id, UUID)
    policy = dict(conn.execute(text(f"""
        SELECT {", ".join(_POLICY_KEY)} FROM {_SCHEMA}.{phase._EXPERIMENTS}
        WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id AND experiment_version=:experiment_version
    """), experiment).mappings().one())

    # 复用 Q03–Q06 夹具的原父键和封存投影。已有同租户工件提供两张快照所需的完整外键。
    snapshot_rows = phase.snapshots._rows(tenant, artifact_id)
    snapshot_scope: _Row = {}
    for table, draft in zip(phase.snapshots._TABLES, snapshot_rows, strict=True):
        sealed = phase.snapshots._sealed(table, draft)
        if "artifact_content_sha256" in sealed:
            sealed["artifact_content_sha256"] = portfolio["funding_artifact_content_sha256"]
        phase.snapshots._insert(conn, table.name, sealed)
        snapshot_scope.update(
            (key, value) for key, value in sealed.items() if key.startswith(_SNAPSHOT_KEY_PREFIXES)
        )

    phase._set_experiment_phase(conn, tenant, "RUNNING")
    batch = phase._insert_batch(conn, experiment)
    evidence = phase._insert_evidence(conn, tenant)
    unit: _Row = {
        **batch, **phase.snapshots._ids("unit"), **snapshot_scope, **evidence, **policy,
        "candidate_id": uuid4(),
        "security_id": lot["security_id"],
        "unit_ordinal": 0,
        "horizon_id": "fixture-horizon",
        "unit_state": "MATERIALIZED",
        "last_transition_source_kind": "INITIAL_MATERIALIZATION",
        "transition_source_manifest_sha256": _DIGEST("o44-reservation-unit"),
        "row_version": 0,
        "created_at": _STAMP,
    }
    phase._insert(conn, phase._UNITS, unit)
    phase._seed_unit_eligibility(conn, unit, "ELIGIBLE")

    unit_key = {name: unit[name] for name in phase._UNIT_KEY}
    window = uuid4()
    arm_key = {name: portfolio[name] for name in ("arm_id", "arm_code")}
    phase._insert(conn, phase._SLOTS, {
        **unit_key, **arm_key,
        "decision_slot_id": uuid4(),
        "execution_window_id": window,
        "slot_policy_sha256": _DIGEST("o44-reservation-slot-policy"),
        "slot_sha256": _DIGEST("o44-reservation-slot"),
        "created_at": _STAMP,
    })
    return {**unit_key, "execution_window_id": window}, policy


def _baseline_artifact(conn: Connection, tenant: SqlScalar) -> _Row:
    """参数为连接及合成租户。写入原 Q22 要求的 typed 工件并返回键，失败时传播异常。"""
    artifact_id = uuid4()
    content = b'{"fixture":"reservation baseline"}'
    digest = sha256(content).hexdigest()
    receipt = b'{"fixture":"reservation producer"}'
    genesis._insert(conn, f"{_SCHEMA}.quant_artifacts", {
        "tenant_id": tenant,
        "artifact_id": artifact_id,
        "artifact_version": 1,
        "artifact_content_sha256": digest,
        "schema_name": _BASELINE_SCHEMA,
        "schema_version": 1,
        "media_type": "application/json",
        "content_mode": "INLINE",
        "inline_bytes": content,
        "producer_receipt_schema_name": "fixture.baseline",
        "producer_receipt_schema_version": 1,
        "producer_receipt_bytes": receipt,
        "producer_receipt_sha256": sha256(receipt).hexdigest(),
        "state": "SEALED",
        "row_version": 2,
        "created_at": _STAMP,
        "sealed_at": _STAMP,
    })
    return {
        "baseline_input_artifact_id": artifact_id,
        "baseline_input_artifact_version": 1,
        "baseline_input_artifact_content_sha256": digest,
        "baseline_input_schema_name": _BASELINE_SCHEMA,
        "baseline_input_schema_version": 1,
        "baseline_input_artifact_state": "SEALED",
    }


def _seed_baseline_and_treatment(
    conn: Connection, scope: _Row, policy: _Row, *, side: str,
) -> tuple[_Row, _Row, _Row]:
    """参数为连接、完整范围、策略与方向。写入 Q22/Q23/Q38 并返回行键和数量，失败时传播异常。"""
    baseline: _Row = {
        "baseline_allocation_batch_id": uuid4(),
        "baseline_version": 1,
        "baseline_sha256": _DIGEST("o44-reservation-baseline"),
    }
    batch_scope = {name: scope[name] for name in (*genesis._IDENTITY, *phase._BATCH_KEY[4:])}
    _insert(conn, _BASELINE_BATCHES, {
        **batch_scope, **baseline, **policy, **_baseline_artifact(conn, scope["tenant_id"]),
        "expected_line_count": 1,
        "input_fingerprint": _DIGEST("o44-reservation-baseline-input"),
        "state": "SEALED",
        "row_version": 1,
        "created_at": _STAMP,
        "sealed_at": _STAMP,
    })
    eligibility = dict(conn.execute(text(f"""
        SELECT eligibility_result AS eligibility_disposition, eligibility_policy_version,
               eligibility_policy_sha256, eligibility_input_sha256, eligibility_receipt_id,
               eligibility_receipt_version, eligibility_receipt_sha256
        FROM {_SCHEMA}.{phase._UNITS} WHERE tenant_id=:tenant_id AND unit_id=:unit_id
    """), scope).mappings().one())
    line_scope = {name: scope[name] for name in (*genesis._IDENTITY, *phase._UNIT_KEY[4:])}
    assert side in {"BUY", "SELL"}
    current = 10
    delta = 2 if side == "BUY" else -2
    target = current + delta
    quantities: _Row = {"current_quantity": current, "baseline_target_quantity": target}
    baseline_line: _Row = {
        **baseline,
        "baseline_line_ordinal": 0,
        "baseline_line_sha256": _DIGEST("o44-reservation-baseline-line"),
    }
    _insert(conn, _BASELINE_LINES, {
        **line_scope, **baseline, **eligibility, **quantities,
        "line_ordinal": baseline_line["baseline_line_ordinal"],
        "line_sha256": baseline_line["baseline_line_sha256"],
        "delta_quantity": delta,
        "side": side,
        "risk_direction": "INCREASING" if side == "BUY" else "REDUCING",
        "lot_size": 1,
        "reference_price_minor": 137,
        "required_cash_minor": 274 if side == "BUY" else 0,
        "created_at": _STAMP,
    })
    treatment: _Row = {
        "treatment_line_id": uuid4(),
        "treatment_line_version": 1,
        "treatment_line_sha256": _DIGEST("o44-reservation-treatment"),
    }
    _insert(conn, _TREATMENT_LINES, {
        **line_scope, **baseline_line, **treatment, **eligibility, **quantities,
        "treated_target_quantity": target,
        "treatment_reason": "BASELINE",
        "created_at": _STAMP,
    })
    return baseline_line, treatment, quantities


def seed_risk_chain(conn: Connection, portfolio: _Row, lot: _Row, *, side: str) -> _Row:
    """参数为连接、组合、同证券持仓与 BUY/SELL。写入合成 Q12–Q42 父链并返回效果范围，失败时传播异常。"""
    unit, policy = _unit_scope(conn, portfolio, lot)
    scope = {**{name: portfolio[name] for name in genesis._IDENTITY}, **unit}
    baseline, treatment, quantities = _seed_baseline_and_treatment(conn, scope, policy, side=side)
    proposal = phase.snapshots._ids("proposal")
    proposal_scope = {
        name: scope[name] for name in (*genesis._IDENTITY, *phase._BATCH_KEY[4:])
    }
    _insert(conn, _PROPOSALS, {
        **proposal_scope, **proposal,
        **{name: baseline[name] for name in ("baseline_allocation_batch_id", "baseline_version", "baseline_sha256")},
        "input_fingerprint": _DIGEST("o44-reservation-proposal-input"),
        "unit_manifest_root_sha256": _DIGEST("o44-reservation-proposal-unit"),
        "security_manifest_root_sha256": _DIGEST("o44-reservation-proposal-security"),
        "proposal_policy_sha256": _DIGEST("o44-reservation-proposal-policy"),
        "baseline_treatment_root_sha256": _DIGEST("o44-reservation-proposal-treatment"),
        "proposal_line_root_sha256": _DIGEST("o44-reservation-proposal-line-root"),
        "reducer_version": 1,
        "expected_line_count": 1,
        "fallback_count": 0,
        "cancelled_count": 0,
        "failed_closed_count": 0,
        "ineligible_count": 0,
        "state": "SEALED",
        "row_version": 1,
        "created_at": _STAMP,
        "sealed_at": _STAMP,
    })
    line_scope = {
        **{name: scope[name] for name in (*genesis._IDENTITY, *phase._UNIT_KEY[4:])},
        **proposal, **baseline, **treatment,
    }
    proposal_line: _Row = {
        "proposal_line_ordinal": 0,
        "proposal_line_sha256": _DIGEST("o44-reservation-proposal-line"),
    }
    target = quantities["baseline_target_quantity"]
    current = quantities["current_quantity"]
    assert isinstance(current, int) and isinstance(target, int)
    _insert(conn, _PROPOSAL_LINES, {
        **line_scope, **quantities,
        "line_ordinal": proposal_line["proposal_line_ordinal"],
        "line_sha256": proposal_line["proposal_line_sha256"],
        "proposed_target_quantity": target,
        "line_disposition": "ACTIONABLE",
        "treatment_reason": "BASELINE",
        "created_at": _STAMP,
    })
    verdict: _Row = {
        "risk_verdict_id": uuid4(),
        "verdict_sha256": _DIGEST("o44-reservation-verdict"),
    }
    _insert(conn, _VERDICTS, {
        **line_scope, **proposal_line, **verdict,
        "verdict": "ACCEPT",
        "current_quantity": current,
        "accepted_target_quantity": target,
        "accepted_delta_quantity": target - current,
        "lot_size": 1,
        "reason_code": "ACCEPTED",
        "portfolio_snapshot_sha256": _DIGEST("o44-reservation-risk-portfolio"),
        "market_snapshot_sha256": _DIGEST("o44-reservation-risk-market"),
        "risk_policy_sha256": _DIGEST("o44-reservation-risk-policy"),
        "created_at": _STAMP,
    })
    return {**scope, **proposal, **verdict}


def seed_effect(
    conn: Connection, risk: _Row, authority: _Row, *, effect_kind: str = "ADMISSION", effect_ordinal: int = 0,
) -> _Row:
    """参数为连接、风险范围、Q74 回执与效果语义。写入并返回合成 Q66 行，失败时传播异常。"""
    effect: _Row = {
        **risk,
        **{name: authority[name] for name in _ECONOMIC_TRIPLE},
        "effect_kind": effect_kind,
        "effect_ordinal": effect_ordinal,
        "execution_effect_bundle_id": uuid4(),
        "effect_bundle_version": 1,
        "effect_bundle_sha256": _DIGEST(f"o44-reservation-{effect_kind}-{effect_ordinal}-bundle"),
        "effect_key_sha256": _DIGEST(f"o44-reservation-{effect_kind}-{effect_ordinal}-effect"),
        "expected_order_event_count": 0,
        "expected_fill_count": 0,
        "expected_fee_accrual_count": 0,
        "expected_admission_reservation_membership_count": 1,
        "expected_reservation_delta_count": 0,
        "expected_ledger_transaction_count": 0,
        "expected_ledger_posting_count": 0,
        "expected_settlement_obligation_count": 0,
        "expected_checkpoint_count": 0,
        "expected_reversal_manifest_count": 0,
        "expected_cash_created_count": 0,
        "expected_cash_updated_count": 0,
        "expected_lot_created_count": 0,
        "expected_lot_updated_count": 0,
        "cash_projection_before_root_sha256": _DIGEST("o44-reservation-cash-before"),
        "cash_projection_after_root_sha256": _DIGEST("o44-reservation-cash-after"),
        "lot_projection_before_root_sha256": _DIGEST("o44-reservation-lot-before"),
        "lot_projection_after_root_sha256": _DIGEST("o44-reservation-lot-after"),
        "expected_child_count": 1,
        "child_manifest_bytes": b'{"fixture":"reservation effect"}',
        "child_manifest_root_sha256": _DIGEST("o44-reservation-child-manifest"),
        "created_at": authority["created_at"],
    }
    _insert(conn, _EFFECTS, effect)
    return effect


def seed_reservation(
    conn: Connection, portfolio: _Row, risk: _Row, effect: _Row, lot: _Row, *, resource_kind: str,
) -> _Row:
    """参数为连接、组合、风险范围、Q66 效果、持仓与资源类型。写入原 Q18，返回完整分支，失败时传播异常。"""
    resource: _Row = {
        "cash_account_id": None,
        "cash_currency": None,
        "position_lot_id": None,
        "position_security_id": None,
        "position_lot_creation_sha256": None,
    }
    if resource_kind == _CASH:
        cash_account = uuid4()
        opening._insert_resource(conn, opening._CASH, {
            **{name: portfolio[name] for name in genesis._IDENTITY},
            "cash_account_id": cash_account,
            "balance_minor": 1000,
            "reserved_minor": 274,
            "ledger_cursor": 0,
            "creation_origin": "OPENING",
            "currency": "USD",
            "projection_sha256": _DIGEST("o44-reservation-cash-projection"),
            "row_version": 0,
            "created_at": _STAMP,
        })
        resource.update(cash_account_id=cash_account, cash_currency="USD")
        purpose = "BUY_CASH_CEILING"
        amount = 274
    else:
        assert resource_kind == _QUANTITY
        resource.update(
            position_lot_id=lot["lot_id"], position_security_id=lot["security_id"],
            position_lot_creation_sha256=lot["lot_creation_sha256"],
        )
        purpose = "SELL_QUANTITY"
        amount = 2
    lineage = {**effect, "effect_bundle_id": effect["execution_effect_bundle_id"]}
    row: _Row = {
        **{name: risk[name] for name in _RESERVATION_SCOPE},
        **{f"{prefix}_{name}": lineage[name] for prefix in ("created", "last") for name in _EFFECT_LINEAGE},
        **resource,
        "reservation_id": uuid4(),
        "effect_key_sha256": effect["effect_key_sha256"],
        "resource_kind": resource_kind,
        "reservation_purpose": purpose,
        "resource_identity_sha256": _DIGEST(f"o44-reservation-{resource_kind}-resource"),
        "initial_amount": amount,
        "filled_amount": 0,
        "released_amount": 0,
        "remaining_amount": amount,
        "state": "HELD",
        "reservation_creation_sha256": _DIGEST(f"o44-reservation-{resource_kind}-creation"),
        "projection_sha256": _DIGEST(f"o44-reservation-{resource_kind}-projection"),
        "row_version": 0,
        "created_at": effect["created_at"],
    }
    _insert(conn, _RESERVATIONS, row)
    return row


def _assert_changed_anchor(conn: Connection, portfolio: _Row, reservation: _Row) -> None:
    """参数为连接、组合与预约。逐项验证操作种类、规范字节和时间失配，失配未拒绝时抛断言。"""
    mismatches: _Row = {
        "operation_kind": _FOLLOWUP.kind,
        "manifest": b'{"changed":true}',
        "operation_time": _FOLLOWUP.params()["operation_time"],
    }
    for field, value in mismatches.items():
        with pytest.raises(DBAPIError) as caught, conn.begin_nested():
            runtime._append(
                conn, portfolio, _ADMISSION, subject_kind="RESERVATION", subject_id=reservation["reservation_id"],
                overrides={field: value},
            )
        runtime._assert_rejection(caught.value, "23505", _PROJECTION_CONFLICT)


def _assert_retained_lineage(conn: Connection, reservation: _Row, authority: _Row, receipt: _Row) -> None:
    """参数为连接、合成 Q18、原 Q74 经济权威与预约回执。核对已提交父链，缺行或失配时抛异常。"""
    receipt_fields = {
        **{f"reservation_{name}": reservation[name] for name in _Q74_RESERVATION_FIELDS},
        **{name: reservation[name] for name in ("reservation_id", "reservation_purpose", "reservation_creation_sha256")},
        "observed_row_version": reservation["row_version"],
        "observed_projection_sha256": reservation["projection_sha256"],
        "created_at": authority["created_at"],
        "observed_at": authority["created_at"],
    }
    assert {name: receipt[name] for name in receipt_fields} == receipt_fields
    assert {name: receipt[name] for name in _ECONOMIC_TRIPLE} == {
        name: authority[name] for name in _ECONOMIC_TRIPLE
    }
    row = conn.execute(text(f"""
        SELECT s.reservation_creation_sha256, s.resource_kind, s.projection_sha256,
               created.execution_effect_bundle_id, latest.execution_effect_bundle_id,
               latest.economic_commit_sha256, risk.verdict_sha256, q.projection_receipt_sha256
        FROM {_SCHEMA}.{_RESERVATIONS} s
        JOIN {_SCHEMA}.{_EFFECTS} created
          ON created.tenant_id=s.tenant_id
         AND ROW(created.execution_effect_bundle_id, created.effect_bundle_version, created.effect_bundle_sha256)
             = ROW(s.created_effect_bundle_id, s.created_effect_bundle_version, s.created_effect_bundle_sha256)
        JOIN {_SCHEMA}.{_EFFECTS} latest
          ON latest.tenant_id=s.tenant_id
         AND ROW(latest.execution_effect_bundle_id, latest.effect_bundle_version, latest.effect_bundle_sha256)
             = ROW(s.last_effect_bundle_id, s.last_effect_bundle_version, s.last_effect_bundle_sha256)
        JOIN {_SCHEMA}.{_VERDICTS} risk
          ON risk.tenant_id=latest.tenant_id AND risk.risk_verdict_id=latest.risk_verdict_id
         AND risk.verdict_sha256=latest.verdict_sha256
        JOIN {genesis._RECEIPT} q
          ON q.tenant_id=s.tenant_id AND q.reservation_id=s.reservation_id
         AND q.reservation_creation_sha256=s.reservation_creation_sha256
        WHERE s.tenant_id=:tenant_id AND s.reservation_id=:reservation_id
    """), reservation).one()
    assert tuple(row) == (
        reservation["reservation_creation_sha256"], reservation["resource_kind"],
        reservation["projection_sha256"], reservation["created_effect_bundle_id"],
        reservation["last_effect_bundle_id"], authority["economic_commit_sha256"],
        _DIGEST("o44-reservation-verdict"), receipt["projection_receipt_sha256"],
    )


def _write_reservation_before_cas(
    writer: Connection, opened: _Row, lot: _Row, risk: _Row, resource_kind: str,
) -> tuple[_Row, _Row, _Row, _Row]:
    """参数为写连接、开仓头、持仓、风险范围及资源分支。提交前写回执并推进 CAS，失配时抛断言。"""
    authority = runtime._append(writer, opened, _ADMISSION)
    effect = seed_effect(writer, risk, authority)
    reservation = seed_reservation(writer, opened, risk, effect, lot, resource_kind=resource_kind)

    with pytest.raises(DBAPIError) as missing_parent, writer.begin_nested():
        writer.execute(text(f"""
            UPDATE {_SCHEMA}.{_RESERVATIONS}
            SET last_effect_bundle_sha256=:wrong_sha
            WHERE tenant_id=:tenant_id AND reservation_id=:reservation_id
        """), {**reservation, "wrong_sha": _DIGEST("o44-wrong-last-effect")})
    cause = missing_parent.value.orig
    assert isinstance(cause, ForeignKeyViolation)
    assert cause.diag.constraint_name == "fk_reservation_last_effect"

    before = runtime._snapshot(writer, opened)
    _assert_changed_anchor(writer, opened, reservation)
    assert runtime._snapshot(writer, opened) == before
    assert before[0] == opened
    winner = runtime._append(
        writer, opened, _ADMISSION, subject_kind="RESERVATION", subject_id=reservation["reservation_id"],
    )
    admitted = genesis._cas_head(writer, opened, authority)
    assert admitted is not None
    return admitted, reservation, authority, winner


def _release_reservation(conn: Connection, reservation: _Row, effect: _Row) -> None:
    """参数为写连接、已有 Q18 和后续 Q66。转为已释放并推进最新父指针，失败时抛异常。"""
    updated = conn.execute(text(f"""
        UPDATE {_SCHEMA}.{_RESERVATIONS} SET
            row_version=row_version+1, projection_sha256=:new_sha,
            released_amount=remaining_amount, remaining_amount=0, state='RELEASED', closed_at=:created_at,
            last_effect_kind=:effect_kind, last_effect_ordinal=:effect_ordinal,
            last_effect_bundle_id=:execution_effect_bundle_id,
            last_effect_bundle_version=:effect_bundle_version, last_effect_bundle_sha256=:effect_bundle_sha256
        WHERE tenant_id=:tenant_id AND reservation_id=:reservation_id
    """), {**effect, "reservation_id": reservation["reservation_id"],
           "new_sha": _DIGEST("o44-later-reservation-projection")})
    assert updated.rowcount == 1


@pytest.mark.parametrize("resource_kind", (_CASH, _QUANTITY))
def test_o44_reservation_anchor_first_call_and_later_replay(
    economic_replay_pg: Engine, monkeypatch: pytest.MonkeyPatch, resource_kind: str,
) -> None:
    """参数为独占 PG16、确认故障注入及资源分支。验证 CAS 前写入和提交后重放，失配时抛断言。"""
    engine = economic_replay_pg
    original, _ = runtime._genesis(engine)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, original["tenant_id"])
        opened, _ = runtime._advance(writer, original, runtime._OPENING)
        lot = runtime._lot(writer, opened)
        risk = seed_risk_chain(writer, opened, lot, side="BUY" if resource_kind == _CASH else "SELL")

    commit = engine.dialect.do_commit
    with engine.connect() as operator, engine.connect() as observer:
        operator_driver = operator.connection.driver_connection
        assert observer.connection.driver_connection is not operator_driver

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """参数为连接代理。先真实提交，仅对初始写者抛出合成连接异常。"""
            commit(connection)
            if connection.driver_connection is operator_driver:
                raise OSError(_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", commit_then_lose_ack)
            transaction = operator.begin()
            phase.snapshots._set_tenant(operator, original["tenant_id"])
            admitted, reservation, authority, winner = _write_reservation_before_cas(
                operator, opened, lot, risk, resource_kind,
            )
            with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                transaction.commit()
        operator.invalidate()

        with observer.begin():
            phase.snapshots._set_tenant(observer, original["tenant_id"])
            committed = runtime._snapshot(observer, original)
            assert committed[0] == admitted
            _assert_retained_lineage(observer, reservation, authority, winner)
            assert runtime._append(
                observer, admitted, _ADMISSION, subject_kind="RESERVATION", subject_id=reservation["reservation_id"],
            ) == winner
            assert runtime._snapshot(observer, original) == committed

        with engine.begin() as successor:
            phase.snapshots._set_tenant(successor, original["tenant_id"])
            advanced, cancelled = runtime._advance(successor, admitted, _FOLLOWUP)
            cancel_effect = seed_effect(successor, risk, cancelled, effect_kind="CANCEL")
            _release_reservation(successor, reservation, cancel_effect)

        with observer.begin():
            phase.snapshots._set_tenant(observer, original["tenant_id"])
            before = runtime._snapshot(observer, original)
            assert before[0] == advanced
            assert [row["economic_commit_ordinal"] for row in before[1]] == [0, 1, 2, 2, 3]
            current = observer.execute(_READ_RESERVATION, reservation).mappings().one()
            assert current["last_effect_bundle_id"] == cancel_effect["execution_effect_bundle_id"]
            assert current["state"] == "RELEASED"
            _assert_changed_anchor(observer, advanced, reservation)
            assert runtime._append(
                observer, advanced, _ADMISSION, subject_kind="RESERVATION", subject_id=reservation["reservation_id"],
            ) == winner
            assert runtime._snapshot(observer, original) == before
            assert observer.execute(_READ_RESERVATION, reservation).mappings().one() == current
