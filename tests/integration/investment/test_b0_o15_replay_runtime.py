"""在原 P1 物理结构验证 O15 调用顺序、回滚和提交确认丢失后的终态回读。

ACK 用例以原私有写入函数生成合成已提交结算，随后直接调用原 O15
终态分支。历史 ADMISSION/FILL 输入只构造了本用例所需的父链。
"""

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as reservation
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.conftest import _cleanup_cluster, _create_database, _start_cluster
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_Row = dict[str, SqlScalar]
_NATIVE = "c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql"
_NATIVE_SHA = "2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e"
_SCHEMA = "dayu_platform"
_OWNER = archive._OWNER
_O15 = "_normal_settlement_economic_v1_internal"
_ACK_LOSS = "synthetic O15 COMMIT acknowledgement loss"
_ADMISSION = runtime._Operation("ADMISSION", 2)
_FILL = runtime._Operation("FILL", 3)
_EXPERIMENT = phase._EXPERIMENT_KEY
_SCOPE = (*genesis._IDENTITY, *phase._UNIT_KEY[4:], "execution_window_id")
_ORDER_KEY = ("order_id", "order_version", "order_sha256")
_FILL_KEY = ("fill_id", "fill_ordinal", "fill_sha256")
_OBLIGATION_LOT = (
    "lot_id", "lot_creation_sha256", "lot_projection_receipt_id", "lot_projection_receipt_version",
    "lot_observed_row_version", "lot_observed_projection_sha256", "lot_projection_receipt_sha256",
)
_EFFECT_LOCATION = (*phase._UNIT_KEY[4:], "execution_window_id", "effect_kind", "effect_ordinal")
_KNOWLEDGE = ("knowledge_commit_ordinal", "knowledge_manifest_root_sha256", "knowledge_commit_sha256")
_QUANTITY = 2
_PRICE = 137
_TABLES = frozenset({
    "shadow_admission_receipts", "shadow_orders", "shadow_fills",
    "shadow_ledger_transactions", "shadow_ledger_postings", "shadow_settlement_obligations",
    "shadow_settlement_obligation_events", "settlement_knowledge_heads", "settlement_knowledge_commits",
    "settlement_job_request_receipts", "unit_arm_continuation_checkpoints", "job_definitions", "job_runs",
})
_EFFECT_ID = ("execution_effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256")
_JOB = {
    "job_type": "SHADOW_T1_SETTLEMENT",
    "payload_schema_name": "investment.shadow-settlement-continuation",
    "payload_schema_version": 1,
    "max_attempts": 1,
    "retry_base_seconds": 30,
    "retry_max_seconds": 30,
    "lease_duration_seconds": 900,
}
_DIGEST = phase._named_digest
_PROJECTION_AT_CAS = """
    CREATE FUNCTION dayu_platform._fixture_o15_receipts_before_head() RETURNS trigger
    LANGUAGE plpgsql SET search_path=pg_catalog,dayu_platform AS $$
    BEGIN
        IF (SELECT count(*) FROM dayu_platform.shadow_projection_receipts r
            WHERE ROW(r.tenant_id, r.experiment_id, r.experiment_version, r.experiment_config_sha256,
                      r.arm_id, r.arm_code, r.portfolio_id, r.portfolio_version, r.portfolio_sha256)
                  IS NOT DISTINCT FROM ROW(
                      NEW.tenant_id, NEW.experiment_id, NEW.experiment_version, NEW.experiment_config_sha256,
                      NEW.arm_id, NEW.arm_code, NEW.portfolio_id, NEW.portfolio_version, NEW.portfolio_sha256)
              AND ROW(r.economic_commit_ordinal, r.economic_manifest_root_sha256, r.economic_commit_sha256)
                  IS NOT DISTINCT FROM ROW(NEW.head_economic_commit_ordinal,
                                           NEW.head_economic_manifest_root_sha256, NEW.head_economic_commit_sha256)
              AND r.subject_kind IN ('ECONOMIC_COMMIT', 'LOT')
        ) <> 2 THEN
            RAISE EXCEPTION 'fixture expected O44 authority and LOT before O15 Q15 CAS';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER fixture_o15_receipts_before_head
    BEFORE UPDATE OF head_economic_commit_ordinal ON dayu_platform.shadow_portfolios
    FOR EACH ROW WHEN (OLD.head_economic_commit_ordinal IS DISTINCT FROM NEW.head_economic_commit_ordinal)
    EXECUTE FUNCTION dayu_platform._fixture_o15_receipts_before_head();
"""
_COMMIT_SETTLEMENT = Path(__file__).with_name("fixtures") / "q15_q74_genesis/o15-committed-winner.sql"
_SNAPSHOT_TABLES = (
    "shadow_portfolios", "shadow_position_lots", "shadow_projection_receipts",
    "shadow_settlement_obligations", "shadow_settlement_obligation_events",
    "settlement_knowledge_heads", "settlement_knowledge_commits", "unit_arm_continuation_checkpoints",
    "execution_effect_bundles", "shadow_ledger_transactions", "shadow_ledger_postings",
)
_CALL_O15 = text(f"""
    SELECT row_to_json(result)::jsonb::text FROM {_SCHEMA}.{_O15}(:tenant_id, :obligation_id) AS result
""")


def _fields(row: _Row, names: tuple[str, ...], prefix: str = "") -> _Row:
    """参数为源行、键和可选前缀。返回对应子集，缺键时抛 KeyError。"""
    return {f"{prefix}{name}": row[name] for name in names}


def _effect_fields(row: _Row, prefix: str) -> _Row:
    """参数为效果行和列前缀。返回物理外键字段，缺键时抛 KeyError。"""
    return {
        **_fields(row, _EFFECT_LOCATION, prefix),
        f"{prefix}effect_bundle_id": row["execution_effect_bundle_id"],
        f"{prefix}effect_bundle_version": row["effect_bundle_version"],
        f"{prefix}effect_bundle_sha256": row["effect_bundle_sha256"],
    }


def _insert(conn: Connection, table: str, row: _Row) -> None:
    """参数为连接、固定夹具关系和合成行。写入单行，数据库拒绝时传播异常。"""
    assert table in _TABLES
    columns = ", ".join(row)
    values = ", ".join("CAST(:due_market_date AS date)" if name == "due_market_date" else f":{name}" for name in row)
    conn.execute(text(f"INSERT INTO {_SCHEMA}.{table} ({columns}) VALUES ({values})"), row)


@pytest.fixture
def normal_settlement_pg() -> Iterator[Engine]:
    """安装固定原始 SQL 和 O44 候选，产出独占 PG16 引擎并清理本夹具资源。"""
    bootstrap = archive._archived_sql(archive._BOOTSTRAP, archive._BOOTSTRAP_SHA)
    native = archive._archived_sql(_NATIVE, _NATIVE_SHA)
    candidate = planner._pinned(planner._SUCCESSOR, planner._SUCCESSOR_SHA)
    for name in (planner._PLANNER, archive._APPEND):
        # 只替换两条 CREATE 定义，原归档的 OWNER / REVOKE 字节仍由其声明执行。
        pattern = rb"(?ms)^CREATE FUNCTION dayu_platform\." + name.encode() + rb"\(.*?AS (\$\w+\$).*?^\1;"
        original, = re.finditer(pattern, native)
        successor, = re.finditer(pattern, candidate)
        native = native[:original.start()] + successor[0] + native[original.end():]

    cluster = _start_cluster()
    try:
        database = f"dayu_o15_replay_{cluster.suffix}".replace("-", "")
        _create_database(cluster.bootstrap_dsn, database)
        engine = create_engine(cluster.dsn_for_database(database, "postgres"), hide_parameters=True)
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                conn.exec_driver_sql("SET dayu.bootstrap_profile = 'root-owned-fresh-empty-v1'")
                conn.exec_driver_sql(bootstrap.decode(), execution_options=archive._NO_PARAMETERS)
                conn.exec_driver_sql("RESET dayu.bootstrap_profile")
                conn.exec_driver_sql(native.decode(), execution_options=archive._NO_PARAMETERS)
            with engine.begin() as conn:
                # 为隔离运行补原 owner 的表权，保留原 FORCE RLS 和私有函数 ACL。
                writable = (
                    "shadow_portfolios", "shadow_position_lots", "shadow_settlement_obligations",
                    "unit_arm_continuation_checkpoints", "settlement_knowledge_heads",
                )
                insertable = (
                    "shadow_projection_receipts", "shadow_settlement_obligation_events", "execution_effect_bundles",
                    "shadow_ledger_transactions", "shadow_ledger_postings", "settlement_knowledge_commits",
                )
                lockable = ("shadow_cash_accounts", "shadow_reservations", "shadow_orders")
                for privilege, relations in (
                    ("SELECT, UPDATE", writable), ("SELECT, INSERT", insertable), ("SELECT, UPDATE (row_version)", lockable),
                ):
                    names = ", ".join(f"{_SCHEMA}.{table}" for table in relations)
                    conn.exec_driver_sql(f"GRANT {privilege} ON {names} TO {_OWNER}")
                conn.exec_driver_sql(f"""
                    GRANT UPDATE (projection_receipt_sha256) ON dayu_platform.shadow_projection_receipts TO {_OWNER}
                """)
                conn.exec_driver_sql(f"""
                    GRANT UPDATE (event_sha256) ON dayu_platform.shadow_settlement_obligation_events TO {_OWNER}
                """)
                conn.exec_driver_sql(f"""
                    GRANT SELECT ON dayu_platform.quant_artifacts, dayu_platform.shadow_fee_accruals,
                        dayu_platform.shadow_fills, dayu_platform.shadow_order_events,
                        dayu_platform.shadow_admission_reservation_memberships, dayu_platform.quant_policy_snapshots,
                        dayu_platform.shadow_admission_receipts
                    TO {_OWNER}
                """)
            yield engine
        finally:
            engine.dispose()
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _seed_execution_parents(conn: Connection, risk: _Row, admission: _Row, fill_effect: _Row) -> _Row:
    """参数为连接、风险与效果父行。写入合成 Q43/Q44/Q46 并返回成交身份，异常向上传播。"""
    scope = _fields(risk, _SCOPE)
    sizing: _Row = {
        "current_quantity": 10, "accepted_target_quantity": 12, "accepted_delta_quantity": _QUANTITY,
        "side": "BUY", "ordered_quantity": _QUANTITY, "lot_size": 1,
    }
    admission_identity: _Row = {
        "admission_id": uuid4(), "effect_key_sha256": admission["effect_key_sha256"],
        "reservation_manifest_root_sha256": _DIGEST("o15-admission-members"),
    }
    _insert(conn, "shadow_admission_receipts", {
        **scope, **sizing, **admission_identity,
        **_fields(admission, (*_EFFECT_ID, "effect_kind", "effect_ordinal", "proposal_id",
                              "proposal_version", "proposal_sha256", "risk_verdict_id", "verdict_sha256")),
        "expected_reservation_member_count": 0, "admission_fingerprint": _DIGEST("o15-admission"),
        "created_at": phase._STAMP,
    })
    order: _Row = {"order_id": uuid4(), "order_version": 1, "order_sha256": _DIGEST("o15-order")}
    _insert(conn, "shadow_orders", {
        **scope, **sizing, **order, **_fields(admission_identity, ("admission_id",)),
        "admission_effect_key_sha256": admission_identity["effect_key_sha256"],
        "admission_reservation_manifest_root_sha256": admission_identity["reservation_manifest_root_sha256"],
        **_effect_fields(admission, "created_"), **_effect_fields(fill_effect, "last_"),
        "filled_quantity": _QUANTITY, "state": "FILLED", "projection_sha256": _DIGEST("o15-order-projection"),
        "row_version": 1, "created_at": phase._STAMP, "closed_at": phase._STAMP,
    })
    fill: _Row = {
        **scope, **order, "fill_id": uuid4(), "fill_ordinal": 0,
        **_fields(fill_effect, _EFFECT_ID), "fill_side": "BUY",
        "bundle_effect_kind": "FILL", "bundle_effect_ordinal": fill_effect["effect_ordinal"],
        "quantity": _QUANTITY, "price_minor": _PRICE, "notional_minor": _QUANTITY * _PRICE,
        "market_snapshot_sha256": _DIGEST("o15-market"), "simulation_policy_sha256": _DIGEST("o15-simulation"),
        "occurred_at": phase._STAMP,
    }
    # 原 FILL 源摘要排除 effect_bundle_sha256 和自身摘要。三个 numeric 列以十进制字符串编码。
    preimage = {key: planner._wire_value(value) for key, value in fill.items()
                if key not in ("effect_bundle_sha256", "occurred_at")}
    for key in ("quantity", "price_minor", "notional_minor"):
        preimage[key] = str(fill[key])
    preimage["occurred_at"] = planner._epoch_microseconds(phase._STAMP)
    fill["fill_sha256"] = planner._domain_hash("DAYU_SHADOW_FILL_SOURCE_LEAF_V1", planner._canonical(preimage))
    _insert(conn, "shadow_fills", fill)
    return _fields(fill, (*_ORDER_KEY, *_FILL_KEY))


def _seed_calendar(conn: Connection, tenant: SqlScalar, due: datetime) -> str:
    """参数为连接、租户和到期时钟。封存原 O15 日历形状并返回摘要，异常向上传播。"""
    document = {
        "schema": "investment.shadow-market-calendar.v1",
        "timezone": "UTC",
        "days": [{"market_date": due.date().isoformat(), "open_pg_us": planner._epoch_microseconds(due)}],
    }
    content = planner._canonical(document)
    digest = sha256(content).hexdigest()
    receipt = b'{"fixture":"o15 calendar"}'
    genesis._insert(conn, f"{_SCHEMA}.quant_artifacts", {
        "tenant_id": tenant, "artifact_id": uuid4(), "artifact_version": 1, "artifact_content_sha256": digest,
        "schema_name": "investment.shadow-market-calendar", "schema_version": 1,
        "media_type": "application/json", "content_mode": "INLINE", "inline_bytes": content,
        "producer_receipt_schema_name": "fixture.calendar", "producer_receipt_schema_version": 1,
        "producer_receipt_bytes": receipt, "producer_receipt_sha256": sha256(receipt).hexdigest(),
        "state": "SEALED", "row_version": 1, "created_at": phase._STAMP, "sealed_at": phase._STAMP,
    })
    return digest


def _seed_job(conn: Connection, tenant: SqlScalar, due: datetime, deadline: datetime) -> _Row:
    """参数为连接、租户与时间窗。写入合成 Job 和 Q77，返回对应 Q21 字段，异常向上传播。"""
    definition_id, job_id, receipt_id = uuid4(), uuid4(), uuid4()
    _insert(conn, "job_definitions", {"id": definition_id, "tenant_id": tenant, **_JOB, "status": "active"})
    payload = b'{"fixture":"o15 settlement"}'
    job: _Row = {
        "idempotency_key": "fixture-o15-settlement",
        "request_fingerprint": _DIGEST("o15-job-request"),
        "payload_bytes": payload,
        "payload_sha256": sha256(payload).hexdigest(),
        "deadline_at": deadline,
    }
    identity = _DIGEST("o15-job-identity")
    _insert(conn, "job_runs", {
        **job, "id": job_id, "tenant_id": tenant, "definition_id": definition_id, "state": "ready", "available_at": due,
        "original_available_at": due, "request_payload_schema_name": _JOB["payload_schema_name"],
        "request_payload_schema_version": _JOB["payload_schema_version"],
    })
    receipt_sha = _DIGEST("o15-job-receipt")
    _insert(conn, "settlement_job_request_receipts", {
        "tenant_id": tenant, "job_run_id": job_id, "job_definition_id": definition_id,
        **_JOB, **job, "original_available_at": due,
        "canonical_job_document_schema_name": _JOB["payload_schema_name"],
        "canonical_job_document_schema_version": _JOB["payload_schema_version"],
        "request_identity_sha256": identity, "request_receipt_id": receipt_id, "request_receipt_version": 1,
        "request_receipt_sha256": receipt_sha, "created_at": phase._STAMP,
    })
    return {
        **{f"continuation_{name}": value for name, value in _JOB.items()},
        **_fields(job, ("request_fingerprint", "payload_bytes", "payload_sha256"), "continuation_"),
        "continuation_job_definition_id": definition_id, "continuation_job_idempotency_key": job["idempotency_key"],
        "continuation_request_identity_sha256": identity,
        "continuation_job_run_id": job_id, "job_request_receipt_id": receipt_id, "job_request_receipt_version": 1,
        "job_request_receipt_sha256": receipt_sha,
    }


def _seed_knowledge(conn: Connection, obligation: _Row) -> None:
    """参数为连接和初始 Q21。以原预像生成 Q75/Q78/Q79 前缀，数据库拒绝时传播异常。"""
    scope = _fields(obligation, _EXPERIMENT)
    head_params: _Row = {**scope, "updated_at": phase._STAMP, "row_version": 0, "head_knowledge_commit_ordinal": 0}
    prior: _Row = {**scope, "knowledge_commit_ordinal": 0, "created_at": phase._STAMP}
    prior.update(conn.execute(text("""
        SELECT encode(sha256(dayu_platform.knowledge_settlement_genesis_root_preimage_v1(h)), 'hex')
                   AS knowledge_manifest_root_sha256,
               encode(sha256(dayu_platform.knowledge_settlement_genesis_commit_preimage_v1(h)), 'hex')
                   AS knowledge_commit_sha256
        FROM json_populate_record(NULL::dayu_platform.settlement_knowledge_heads, CAST(:head AS json)) h
    """), {"head": _row_json(head_params)}).mappings().one())
    _insert(conn, "settlement_knowledge_commits", prior)
    base_event = {
        **_fields(obligation, (*_SCOPE, *_ORDER_KEY, *_FILL_KEY, *_OBLIGATION_LOT, "obligation_id",
                               "calendar_snapshot_sha256", "continuation_generation",
                               "continuation_request_identity_sha256", "generation_chain_root_sha256",
                               "original_available_at", "deadline_at")),
        "business_effective_at": phase._STAMP,
        "new_economic_state": "PENDING_T1", "created_at": phase._STAMP,
    }
    prior_event: _Row = {}
    for ordinal, kind in enumerate(("CREATED", "ENQUEUE_CONFIRMED")):
        event: _Row = {
            **base_event, "event_ordinal": ordinal, "event_kind": kind,
            "prior_event_ordinal": prior_event.get("event_ordinal"), "prior_event_sha256": prior_event.get("event_sha256"),
            "prior_row_version": prior_event.get("new_row_version"),
            "prior_continuation_sha256": prior_event.get("new_continuation_sha256"),
            "prior_enqueue_state": prior_event.get("new_enqueue_state"),
            "prior_economic_state": prior_event.get("new_economic_state"),
            "new_row_version": ordinal,
            "new_continuation_sha256": obligation["continuation_sha256"] if ordinal else _DIGEST("o15-created"),
            "new_enqueue_state": "CONFIRMED" if ordinal else "PENDING",
        }
        if ordinal:
            event.update(_fields(obligation, ("job_request_receipt_id", "job_request_receipt_version",
                                               "job_request_receipt_sha256")))
            event["job_run_id"] = obligation["continuation_job_run_id"]
        event["event_sha256"] = conn.execute(text("""
            SELECT encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)), 'hex')
            FROM json_populate_record(NULL::dayu_platform.shadow_settlement_obligation_events, CAST(:event AS json)) e
        """), {"event": _row_json(event)}).scalar_one()
        commit: _Row = {
            **scope, **_fields(prior, _KNOWLEDGE, "prior_"),
            "knowledge_commit_ordinal": ordinal + 1,
            "obligation_id": event["obligation_id"], "obligation_event_ordinal": ordinal,
            "obligation_event_sha256": event["event_sha256"], "created_at": event["created_at"],
        }
        commit.update(conn.execute(text("""
            SELECT encode(sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(h, p, e)), 'hex')
                       AS knowledge_manifest_root_sha256,
                   encode(sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(h, p, e)), 'hex')
                       AS knowledge_commit_sha256
            FROM json_populate_record(NULL::dayu_platform.settlement_knowledge_heads, CAST(:head AS json)) h,
                 json_populate_record(NULL::dayu_platform.settlement_knowledge_commits, CAST(:prior AS json)) p,
                 json_populate_record(NULL::dayu_platform.shadow_settlement_obligation_events, CAST(:event AS json)) e
        """), {"head": _row_json(head_params), "prior": _row_json(prior), "event": _row_json(event)}).mappings().one())
        _insert(conn, "settlement_knowledge_commits", commit)
        _insert(conn, "shadow_settlement_obligation_events", {**event, **_fields(commit, _KNOWLEDGE)})
        prior, prior_event = commit, event
    _insert(conn, "settlement_knowledge_heads", {**head_params, **_fields(prior, _KNOWLEDGE, "head_"), "row_version": 2})


def _row_json(row: _Row) -> str:
    """参数为原生行。将测试 UUID 和时间转为 PG JSON composite 输入，编码异常向上传播。"""
    return dumps({k: ("\\x" + v.hex() if isinstance(v, bytes) else v) for k, v in row.items()}, default=str)


def _seed_obligation(engine: Engine) -> _Row:
    """参数为隔离引擎。创建结算前的合成 Q15/Q17/Q21/Q48/Q66/Q75/Q77/Q78/Q79，异常向上传播。"""
    portfolio, _ = runtime._genesis(engine)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        opened, _ = runtime._advance(conn, portfolio, runtime._OPENING)
        opening_lot = runtime._lot(conn, opened)
        risk = reservation.seed_risk_chain(conn, opened, opening_lot, side="BUY")
        admitted, admission_auth = runtime._advance(conn, opened, _ADMISSION)
        admission = reservation.seed_effect(conn, risk, admission_auth)
        filled, fill_auth = runtime._advance(conn, admitted, _FILL)
        fill_effect = reservation.seed_effect(conn, risk, fill_auth, effect_kind="FILL", effect_ordinal=1)
        fill = _seed_execution_parents(conn, risk, admission, fill_effect)
        due = datetime.now(UTC) - timedelta(minutes=1)
        deadline = due + timedelta(hours=1)
        lot: _Row = {
            **opening_lot, "lot_id": uuid4(), "creation_origin": "EXECUTION", "settled_quantity": 0,
            "quantity": _QUANTITY, "lot_creation_sha256": _DIGEST("o15-execution-lot"),
            "projection_sha256": _DIGEST("o15-execution-lot-projection"),
            "acquired_market_date": (due.date() - timedelta(days=1)).isoformat(),
            **_fields(fill, (*_ORDER_KEY, *_FILL_KEY), "creating_"),
            **_effect_fields(fill_effect, "created_"), **_effect_fields(fill_effect, "last_"),
        }
        opening._insert_resource(conn, opening._LOT, lot)
        receipt = runtime._append(conn, filled, _FILL, subject_kind="LOT", subject_id=lot["lot_id"])
        initial_ledger: _Row = {
            **_fields(fill_auth, reservation._ECONOMIC_TRIPLE), **_fields(portfolio, genesis._IDENTITY),
            **_effect_fields(fill_effect, "effect_"), "ledger_transaction_id": uuid4(),
            "transaction_version": 1, "transaction_fingerprint": _DIGEST("o15-initial-t1-ledger"),
            "transaction_kind": "T1_CREATE", "economic_transaction_ordinal": 2, "transaction_amount_minor": _QUANTITY,
            "security_id": risk["security_id"], "currency": "USD", "created_at": phase._STAMP,
        }
        _insert(conn, "shadow_ledger_transactions", initial_ledger)
        scope = _fields(risk, _SCOPE)
        proposal_line = dict(conn.execute(text("""
            SELECT line_ordinal AS proposal_line_ordinal, line_sha256 AS proposal_line_sha256
            FROM dayu_platform.trade_proposal_lines WHERE tenant_id=:tenant_id AND proposal_id=:proposal_id
        """), risk).mappings().one())
        _insert(conn, "unit_arm_continuation_checkpoints", {
            **scope, **_fields(risk, ("proposal_id", "proposal_version", "proposal_sha256")), **proposal_line,
            "checkpoint_id": uuid4(), "checkpoint_version": 1, "supersession_version": 0, "row_version": 0,
            "state": "FILLED_SETTLEMENT_PENDING", "checkpoint_sha256": _DIGEST("o15-checkpoint"),
            **_effect_fields(fill_effect, "created_"), **_effect_fields(fill_effect, "last_"),
            "created_at": phase._STAMP,
        })
        obligation: _Row = {
            **scope, **fill, **_fields(lot, ("lot_id", "lot_creation_sha256")),
            **_fields(receipt, ("projection_receipt_id", "projection_receipt_version", "observed_row_version",
                                "observed_projection_sha256", "projection_receipt_sha256"), "lot_"),
            **_fields(initial_ledger, ("ledger_transaction_id", "transaction_version", "transaction_fingerprint")),
            **_effect_fields(fill_effect, "created_"), **_effect_fields(fill_effect, "last_"),
            **_seed_job(conn, portfolio["tenant_id"], due, deadline),
            "obligation_id": uuid4(), "quantity": _QUANTITY, "due_market_date": due.date().isoformat(),
            "calendar_snapshot_sha256": _seed_calendar(conn, portfolio["tenant_id"], due),
            "original_available_at": due, "deadline_at": deadline, "continuation_generation": 0,
            "continuation_template_bytes": b"fixture-o15-template",
            "continuation_template_sha256": sha256(b"fixture-o15-template").hexdigest(),
            "generation_chain_root_sha256": _DIGEST("o15-job-generation"),
            "enqueue_state": "CONFIRMED", "economic_state": "PENDING_T1",
            "continuation_sha256": _DIGEST("o15-confirmed-obligation"), "row_version": 1, "created_at": phase._STAMP,
        }
        _insert(conn, "shadow_settlement_obligations", obligation)
        _seed_knowledge(conn, obligation)
    return obligation


def _settle(conn: Connection, obligation: _Row) -> str:
    """参数为测试连接和义务身份。以原 owner 执行 O15 并读回全部结果，失败时传播异常。"""
    phase.snapshots._set_tenant(conn, obligation["tenant_id"])
    conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
    result = conn.execute(_CALL_O15, obligation).scalar_one()
    assert isinstance(result, str)
    conn.exec_driver_sql("RESET ROLE")
    return result


def _snapshot(conn: Connection, obligation: _Row) -> dict[str, tuple[str, ...]]:
    """参数为测试连接与合成租户范围。按表读回完整行，数据库失败时传播异常。"""
    return {
        table: tuple(conn.execute(text(f"""
            SELECT row_to_json(x)::text AS row FROM dayu_platform.{table} x
            WHERE tenant_id=:tenant_id ORDER BY 1
        """), obligation).scalars())
        for table in _SNAPSHOT_TABLES
    }


def _assert_order_at_cas(conn: Connection) -> None:
    """参数为隔离连接。验证原 O15 函数体顺序，并安装测试专用的 CAS 观察器。"""
    source = conn.exec_driver_sql(f"""
        SELECT prosrc FROM pg_catalog.pg_proc WHERE oid='dayu_platform.{_O15}(uuid,uuid)'::regprocedure
    """).scalar_one()
    assert isinstance(source, str)
    assert source.index("lr:=dayu_platform._append_shadow_projection_receipt_v1_internal(") < source.index(
        "UPDATE dayu_platform.shadow_portfolios"
    )
    conn.exec_driver_sql(_PROJECTION_AT_CAS, execution_options=archive._NO_PARAMETERS)


def test_o15_original_late_history_failure_rolls_back(normal_settlement_pg: Engine) -> None:
    """原 O15 通过同事务 O44/CAS 顺序后拒绝不完整历史，且回滚整笔结算。"""
    engine = normal_settlement_pg
    obligation = _seed_obligation(engine)
    with engine.begin() as conn:
        _assert_order_at_cas(conn)
        before = _snapshot(conn, obligation)
    with pytest.raises(DBAPIError) as caught, engine.begin() as operator:
        _settle(operator, obligation)
    error = caught.value.orig
    assert isinstance(error, CheckViolation)
    assert error.diag.message_primary == "LEDGER_POSTING_CONSTRAINT_VIOLATION"
    assert error.diag.context is not None
    assert "_ledger_effect_operation_v2(uuid,uuid,bigint) line 221" in error.diag.context
    assert "_normal_settlement_economic_v1_internal(uuid,uuid) line 76" in error.diag.context
    with engine.begin() as independent:
        assert _snapshot(independent, obligation) == before


@pytest.mark.parametrize("later_head", (False, True), ids=("current-head", "later-head"))
def test_o15_outer_replays_committed_winner_after_ack_loss(
    normal_settlement_pg: Engine, monkeypatch: pytest.MonkeyPatch, later_head: bool,
) -> None:
    """原写入函数组合真实提交后丢确认，原 O15 终态分支读回完整已提交结果。"""
    engine = normal_settlement_pg
    obligation = _seed_obligation(engine)
    with engine.begin() as conn:
        _assert_order_at_cas(conn)
        conn.exec_driver_sql(_COMMIT_SETTLEMENT.read_text(), execution_options=archive._NO_PARAMETERS)
        before = _snapshot(conn, obligation)

    original_commit = engine.dialect.do_commit
    with engine.connect() as operator, engine.connect() as observer:
        driver = operator.connection.driver_connection
        assert observer.connection.driver_connection is not driver

        def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
            """参数为驱动连接。提交成功后在初始连接模拟确认丢失，其余错误向上传播。"""
            original_commit(conn)
            if conn.driver_connection is driver:
                raise OSError(_ACK_LOSS)

        winner: str | None = None
        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"), operator.begin():
                phase.snapshots._set_tenant(operator, obligation["tenant_id"])
                operator.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
                winner = operator.execute(text("""
                    SELECT dayu_platform._fixture_o15_commit_winner(:tenant_id, :obligation_id)::jsonb::text
                """), obligation).scalar_one()
        assert winner is not None
        operator.invalidate()
        with observer.begin():
            committed = _snapshot(observer, obligation)
            assert _settle(observer, obligation) == winner
            assert _snapshot(observer, obligation) == committed

        advanced = committed
        if later_head:
            with observer.begin():
                observer.exec_driver_sql(
                    "DROP TRIGGER fixture_o15_receipts_before_head ON dayu_platform.shadow_portfolios"
                )
                phase.snapshots._set_tenant(observer, obligation["tenant_id"])
                portfolio = dict(observer.execute(genesis._READ_PORTFOLIO, obligation).mappings().one())
                runtime._advance(observer, portfolio, runtime._Operation("REVERSAL", 5))
            with observer.begin():
                advanced = _snapshot(observer, obligation)
                assert [row[1] for row in observer.execute(genesis._ANCESTRY, obligation)] == [5, 4, 3, 2, 1, 0]
                assert _settle(observer, obligation) == winner
                assert _snapshot(observer, obligation) == advanced

    expected_delta = {
        "shadow_projection_receipts": 2, "shadow_settlement_obligation_events": 2,
        "settlement_knowledge_commits": 2, "execution_effect_bundles": 1,
        "shadow_ledger_transactions": 1, "shadow_ledger_postings": 2,
    }
    assert {table: len(rows) - len(before[table]) for table, rows in committed.items()} == {
        table: expected_delta.get(table, 0) for table in committed
    }
    with engine.begin() as independent:
        assert _snapshot(independent, obligation) == (advanced if later_head else committed)
