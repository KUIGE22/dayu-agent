"""从实际 SELL 准入核对正费用草案及持久人口校验。"""

from decimal import Decimal
from hashlib import sha256
from json import dumps
from re import fullmatch

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_SQL = "sell-fill-fee-population.sql"
_PIN = "e34c32e2badb81a9d82f6d6fb29af4eae10299f4d941eaca5c81b44e2cd698c5"
_Q48_SQL = "sell-fill-t0-checkpoint.sql"
_Q48_PIN = "4ce32e5cd42f471b29b74a1061e552e11b38d3ac8e5acc65969ae865d3fe4f93"
_Q18_SQL = "sell-fill-reservation-close.sql"
_Q18_PIN = "8f10d014b43e39e63a5b8a5a5d190866edda19ae77f8ac6a1b49648dbf997ce5"
_INVALID = "SHADOW_SELL_FILL_FEE_PLAN_INVALID"
_ABSENT = "SHADOW_SELL_FILL_FEE_PERSISTED_INVALID"
_PROJECT_COMPONENT = prior._PROJECT_CALL.replace("s.price", "COALESCE(CAST(:component_price AS numeric),s.price)")
_PLAN = f"""
WITH admitted AS MATERIALIZED (
    {prior._COMPONENT_SOURCE}
), planned AS MATERIALIZED (
    SELECT s.*, {_PROJECT_COMPONENT} AS candidate FROM admitted s
), children AS MATERIALIZED (
    SELECT p.*, dayu_shadow_execution._sell_fill_fee_ledger_children_v1(
        (p.candidate).effect_shell,(p.candidate).transaction_rows,
        (p.candidate).posting_rows,(p.candidate).transaction_plan) AS ledger_children
    FROM planned p
), manifest AS MATERIALIZED (
    SELECT p.*, dayu_platform.encode_pg_retained_json_value_v1((pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object('schema_name',CASE WHEN :fault='manifest-header'
              THEN 'investment.unknown-child-manifest' ELSE 'investment.effect-child-manifest-ledger-v2' END,
              'schema_version',1),
        'operation',dayu_shadow_execution._buy_fill_effect_identity_v1((p.candidate).effect_shell),
        'transaction_plan',CASE WHEN :fault='manifest-plan' THEN 'null'::json ELSE (p.candidate).transaction_plan END,
        'families',CASE WHEN :fault='ledger-child' THEN
            pg_catalog.jsonb_set(p.ledger_children,'{{ledger_postings,0,child_ordinal}}','99'::jsonb)
            ELSE p.ledger_children END)::jsonb
        ||CASE WHEN :fault='manifest-extra' THEN pg_catalog.jsonb_build_object('extra',true)
               ELSE '{{}}'::jsonb END)::json,1) AS child_bytes
    FROM children p
), complete AS MATERIALIZED (
    SELECT m.*, pg_catalog.jsonb_populate_record((m.candidate).effect_shell,pg_catalog.jsonb_build_object(
        'expected_checkpoint_count',1,
        'child_manifest_bytes',m.child_bytes,
        'child_manifest_root_sha256',dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_CHILD_MANIFEST_V2',m.child_bytes)
    )) AS draft FROM manifest m
), hashed AS MATERIALIZED (
    SELECT c.*, pg_catalog.jsonb_populate_record(c.draft,pg_catalog.jsonb_build_object('effect_bundle_sha256',
        CASE WHEN :fault='effect-sha' THEN repeat('0',64) ELSE
            dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
                  pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(c.draft),'UTF8')) END
    )) AS effect FROM complete c
), collected AS MATERIALIZED (
    SELECT h.*, dayu_shadow_execution._prepare_sell_fill_fee_population_v1(h.effect,
        CASE :fault
        WHEN 'fee-amount' THEN pg_catalog.jsonb_populate_record(h.candidate,
            pg_catalog.jsonb_build_object('fee_row',pg_catalog.to_jsonb((h.candidate).fee_row)
                  ||pg_catalog.jsonb_build_object('incremental_fee_minor',10)))
        WHEN 'fee-fingerprint' THEN pg_catalog.jsonb_populate_record(h.candidate,
            pg_catalog.jsonb_set(pg_catalog.to_jsonb(h.candidate),
                '{{transaction_rows,2,transaction_fingerprint}}',pg_catalog.to_jsonb(repeat('f',64))))
        WHEN 'operation-bytes' THEN pg_catalog.jsonb_populate_record(h.candidate,
            pg_catalog.jsonb_build_object('operation_bytes',pg_catalog.convert_to('different-operation','UTF8')))
        ELSE h.candidate END,
        h.order_before,h.policy,h.members,h.reservations,h.cash,h.lot) AS population
    FROM hashed h
)
"""
_READ = text(_PLAN + """
    SELECT to_jsonb(p.population),to_jsonb(p.candidate),
           dayu_platform.fee_leaf_sha256_v1((p.population).fee_row,(p.population).fill_row,p.policy),
           (SELECT pg_catalog.bool_and(
               h.transaction_row IS NOT DISTINCT FROM ((p.population).transaction_rows)[i.idx]
               AND h.posting_rows IS NOT DISTINCT FROM ((p.population).posting_rows)[2*i.idx-1:2*i.idx])
            FROM pg_catalog.generate_subscripts((p.population).transaction_rows,1) i(idx)
            CROSS JOIN LATERAL dayu_platform._ledger_build_native_hashes_v1_internal(
                ((p.population).transaction_rows)[i.idx],
                ((p.population).posting_rows)[2*i.idx-1:2*i.idx],'FILL',
                (ARRAY['FILL_CASH_SELL','FILL_POSITION_SELL','FEE_ACCRUAL','FEE_SETTLEMENT'])[i.idx]) h)
    FROM collected p
""")
_TYPED_POPULATION = """pg_catalog.jsonb_populate_record(
    NULL::dayu_shadow_execution.sell_fill_fee_population_v1,CAST(:population AS jsonb))"""
_ASSERT_PERSISTED = text(f"SELECT dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1({_TYPED_POPULATION})")
_READ_POPULATION_HASH = text(f"SELECT dayu_shadow_execution._sell_fill_fee_population_sha_v1({_TYPED_POPULATION})")
_READ_CHECKPOINT = text(f"""
    WITH collected AS MATERIALIZED (
        SELECT s.admission_effect,s.order_before,{_TYPED_POPULATION} AS population
        FROM ({prior._COMPONENT_SOURCE}) s
    )
    SELECT to_jsonb(q),to_jsonb(t.checkpoint_after),t.checkpoint_child,
           dayu_platform._normal_settlement_q048_hash_v1_internal(t.checkpoint_after)
    FROM collected p JOIN dayu_platform.unit_arm_continuation_checkpoints q
      ON (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,
          q.arm_id,q.arm_code,q.portfolio_id,q.portfolio_version,q.portfolio_sha256,
          q.decision_batch_id,q.decision_batch_version,q.decision_batch_sha256,
          q.unit_id,q.unit_version,q.unit_sha256,q.candidate_id,q.security_id,q.execution_window_id)
        =((p.admission_effect).tenant_id,(p.admission_effect).experiment_id,(p.admission_effect).experiment_version,
          (p.admission_effect).experiment_config_sha256,(p.admission_effect).arm_id,(p.admission_effect).arm_code,
          (p.admission_effect).portfolio_id,(p.admission_effect).portfolio_version,(p.admission_effect).portfolio_sha256,
          (p.admission_effect).decision_batch_id,(p.admission_effect).decision_batch_version,(p.admission_effect).decision_batch_sha256,
          (p.admission_effect).unit_id,(p.admission_effect).unit_version,(p.admission_effect).unit_sha256,
          (p.admission_effect).candidate_id,(p.admission_effect).security_id,(p.admission_effect).execution_window_id)
    CROSS JOIN LATERAL dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(
        q,p.admission_effect,(p.population).effect,p.order_before,(p.population).fill_row) t
""")
_READ_SURPLUS = text(_PLAN + """
    SELECT to_jsonb((p.reservations)[2]),to_jsonb(r),to_jsonb((p.population).fee_row),
           dayu_platform._economic_hash_v1_internal('DAYU_FILL_RESERVATION_FULL_PROJECTION_V1',
               pg_catalog.convert_to(dayu_platform._economic_q018_hash_json_v1_internal(r),'UTF8')),
           to_jsonb((p.population).effect)->>'created_at',
           to_jsonb(((p.population).transaction_rows)[5])
    FROM collected p
    CROSS JOIN LATERAL dayu_shadow_execution._project_sell_fee_fill_reservation_close_v1(
        (p.population).effect,(p.reservations)[2],(p.population).fee_row) r
""")


def _verify_rows(
    population: dict[str, JsonValue], candidate: dict[str, JsonValue], fee_hash: str, expected_fee: int,
    cash_account_id: str,
) -> None:
    """核对原生费用引用、最终摘要、分录方向及纯计划的行差异。"""
    effect, order, event, fill, fee = (
        population[key] for key in ("effect", "order_row", "order_event", "fill_row", "fee_row")
    )
    assert isinstance(effect, dict) and isinstance(order, dict) and isinstance(event, dict)
    assert isinstance(fill, dict) and isinstance(fee, dict)
    prospective = candidate["effect_shell"]
    assert isinstance(prospective, dict) and prospective["effect_bundle_sha256"] is None
    effect_sha = effect["effect_bundle_sha256"]
    assert isinstance(effect_sha, str) and fullmatch(r"[0-9a-f]{64}", effect_sha)
    assert effect_sha != "0" * 64
    assert effect["execution_effect_bundle_id"] == prospective["execution_effect_bundle_id"]
    assert effect["economic_commit_sha256"] == prospective["economic_commit_sha256"]
    assert (effect["effect_kind"], effect["economic_commit_ordinal"], effect["expected_settlement_obligation_count"]) == ("FILL", 6, 0)
    assert prospective["expected_ledger_transaction_count"] == effect["expected_ledger_transaction_count"] == 4
    assert prospective["expected_ledger_posting_count"] == effect["expected_ledger_posting_count"] == 8
    assert (order["state"], order["row_version"], order["filled_quantity"]) == ("FILLED", 3, 2)
    assert (event["event_kind"], event["event_ordinal"], fill["fill_side"], fill["notional_minor"]) == ("FILLED", 2, "SELL", 274)
    assert all(row["effect_bundle_sha256"] == effect_sha for row in (event, fill, fee))
    assert order["last_effect_bundle_sha256"] == effect_sha
    assert (fee["fee_ordinal"], fee["fee_currency"], fee["incremental_fee_minor"], fee["fee_sha256"]) == (
        0, "USD", expected_fee, fee_hash,
    )
    draft_fee = candidate["fee_row"]
    assert isinstance(draft_fee, dict)
    assert draft_fee["fee_accrual_transaction_id"] is None and draft_fee["fee_settlement_transaction_id"] is None

    transactions, postings = population["transaction_rows"], population["posting_rows"]
    assert isinstance(transactions, list) and len(transactions) == 4
    assert isinstance(postings, list) and len(postings) == 8
    draft_transactions = candidate["transaction_rows"]
    assert isinstance(draft_transactions, list) and len(draft_transactions) == len(transactions)
    assert all(isinstance(tx, dict) and tx["effect_effect_bundle_sha256"] is None for tx in draft_transactions)
    assert postings == candidate["posting_rows"]
    assert [row["transaction_kind"] for row in transactions if isinstance(row, dict)] == [
        "FILL_CASH", "FILL_POSITION", "FEE_ACCRUAL", "FEE_SETTLEMENT",
    ]
    for ordinal, tx in enumerate(transactions):
        assert isinstance(tx, dict)
        draft_tx = draft_transactions[ordinal]
        assert isinstance(draft_tx, dict) and tx == {**draft_tx, "effect_effect_bundle_sha256": effect_sha}
        debit, credit = postings[2 * ordinal:2 * ordinal + 2]
        assert isinstance(debit, dict) and isinstance(credit, dict)
        assert tx["effect_effect_bundle_sha256"] == effect_sha
        assert tx["economic_transaction_ordinal"] == ordinal
        assert debit["posting_ordinal"] == 0 and credit["posting_ordinal"] == 1
        for post in (debit, credit):
            for key in ("ledger_transaction_id", "transaction_version", "transaction_fingerprint"):
                assert post[key] == tx[key]
            post_sha = post["posting_sha256"]
            assert isinstance(post_sha, str) and fullmatch(r"[0-9a-f]{64}", post_sha)
        assert debit["debit"] == credit["credit"] == tx["transaction_amount_minor"]
        assert debit["credit"] == credit["debit"] == 0
        if ordinal in (2, 3):
            prefix = "fee_accrual" if ordinal == 2 else "fee_settlement"
            assert tx["security_id"] == fill["security_id"]
            assert debit["security_id"] == credit["security_id"] == fill["security_id"]
            assert (tx["currency"], tx["transaction_amount_minor"]) == ("USD", expected_fee)
            for suffix, key in (("transaction_id", "ledger_transaction_id"), ("version", "transaction_version"),
                                ("fingerprint", "transaction_fingerprint"), ("kind", "transaction_kind"),
                                ("amount_minor", "transaction_amount_minor")):
                assert fee[f"{prefix}_{suffix}"] == tx[key]
            assert fee[f"{prefix}_effect_effect_bundle_sha256"] == effect_sha
            if ordinal == 2:
                assert (debit["account_kind"], debit["system_account_code"]) == ("SYSTEM_FEE", "FEE_EXPENSE")
                assert (credit["account_kind"], credit["system_account_code"]) == ("SYSTEM_EQUITY", "FEE_PAYABLE")
            else:
                assert (debit["account_kind"], debit["system_account_code"]) == ("SYSTEM_EQUITY", "FEE_PAYABLE")
                assert (credit["account_kind"], credit["cash_account_id"], credit["cash_currency"]) == (
                    "CASH_RESERVED", cash_account_id, "USD",
                )
    population_sha = population["population_sha256"]
    assert isinstance(population_sha, str) and fullmatch(r"[0-9a-f]{64}", population_sha)
    digest_rows: list[JsonValue] = []
    for post in postings:
        assert isinstance(post, dict)
        debit, credit = (Decimal(str(post[key])) for key in ("debit", "credit"))
        assert debit == int(debit) and credit == int(credit)
        digest_rows.append({**post, "debit": str(int(debit)), "credit": str(int(credit))})
    digest_body = {key: value for key, value in population.items() if key != "population_sha256"}
    digest_body["posting_rows"] = digest_rows
    manifest = effect["child_manifest_bytes"]
    assert isinstance(manifest, str) and manifest.startswith("\\x")
    effect_digest = {key: value for key, value in effect.items() if key != "child_manifest_bytes"}
    effect_digest["child_manifest_bytes_sha256"] = sha256(bytes.fromhex(manifest[2:])).hexdigest()
    digest_body["effect"] = effect_digest
    assert population_sha == codec._domain_hash(
        "DAYU_SELL_FILL_POSITIVE_FEE_POPULATION_V2", codec._canonical(digest_body),
    )


def test_staged_positive_sell_fill_binds_fee_population_and_refuses_absent_rows(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """记录正费用草案绑定，验证缺行和篡改在实际隔离 owner 下失败。"""
    admin, app = shadow_v6_candidate_pg
    with prior._retained_sell_fill_component(
        admin, app, monkeypatch, 3, additional_sql=((_SQL, _PIN), (_Q48_SQL, _Q48_PIN), (_Q18_SQL, _Q18_PIN)),
        replay_before_component=True,
    ) as source:
        params = {**source.params, "fault": "none", "component_price": None}
        population, candidate, fee_hash, rehashed = source.conn.execute(_READ, params).one()
        assert isinstance(population, dict) and isinstance(candidate, dict) and isinstance(fee_hash, str)
        assert rehashed is True
        _verify_rows(population, candidate, fee_hash, source.expected_fee, str(source.cash["cash_account_id"]))
        for fault in ("effect-sha", "fee-amount", "fee-fingerprint", "ledger-child",
                      "operation-bytes", "manifest-header", "manifest-extra", "manifest-plan"):
            with pytest.raises(DBAPIError) as denied, source.conn.begin_nested():
                source.conn.execute(_READ, {**params, "fault": fault}).one()
            economic._assert_rejection(denied.value, "23514", _INVALID)
        exact_population = {"population": dumps(population)}
        with pytest.raises(DBAPIError) as denied, source.conn.begin_nested():
            source.conn.execute(_ASSERT_PERSISTED, exact_population).one()
        economic._assert_rejection(denied.value, "23514", _ABSENT)
        before, after, child, checkpoint_sha = source.conn.execute(_READ_CHECKPOINT, {**params, **exact_population}).one()
        assert (before["state"], before["row_version"], before["closed_at"]) == ("PROPOSAL_INCLUDED", 2, None)
        assert (after["state"], after["row_version"], after["checkpoint_sha256"]) == ("SETTLED", 3, checkpoint_sha)
        assert after["checkpoint_id"] == before["checkpoint_id"] and after["closed_at"] is not None
        assert child["detail"] == {"checkpoint_id": before["checkpoint_id"], "prior_row_version": 2,
                                   "new_row_version": 3, "edge": "C_SELL_FILL_T0_SETTLED"}
        # 独立金额组件使用合成价格。保留原准入 Q18，不发布这条报价或成交。
        surplus_bytes = codec._canonical([
            "DAYU_STAGED_SELL_FILL_SURPLUS_COMPONENT_V1", source.config_sha, str(source.params["operation"]),
            "2", "100", "200", "8", "1",
        ])
        before, after, fee, reservation_sha, occurred_at, release = source.conn.execute(
            _READ_SURPLUS, {**params, "component_price": 100, "pre_e": surplus_bytes},
        ).one()
        assert (before["state"], before["initial_amount"], before["remaining_amount"]) == ("HELD", 9, 9)
        assert (after["state"], after["filled_amount"], after["released_amount"], after["remaining_amount"]) == (
            "RELEASED", 8, 1, 0,
        )
        assert (fee["incremental_fee_minor"], after["projection_sha256"], after["reservation_id"]) == (
            8, reservation_sha, before["reservation_id"],
        )
        assert after["closed_at"] == fee["occurred_at"] == occurred_at
        assert (release["transaction_kind"], release["transaction_amount_minor"]) == ("RELEASE", 1)
        source.conn.exec_driver_sql("SET LOCAL bytea_output='escape'")
        assert source.conn.execute(_READ_POPULATION_HASH, exact_population).scalar_one() == population["population_sha256"]
        effect = population["effect"]
        assert isinstance(effect, dict)
        manifest = effect["child_manifest_bytes"]
        assert isinstance(manifest, str)
        changed_effect = {**effect, "child_manifest_bytes": manifest + "20"}
        changed_population = dumps({**population, "effect": changed_effect})
        assert source.conn.execute(_READ_POPULATION_HASH, {"population": changed_population}).scalar_one() != (
            population["population_sha256"]
        )
