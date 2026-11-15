"""验收原费用来源在两个原生知识截点分别封存并精确重放。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from json import dumps, loads
from queue import Queue
from time import monotonic, sleep
from uuid import UUID, uuid4, uuid5

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import native_model_cost_set as native_io
from tests.integration.investment import p09_native_billing_conflict as observed
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_native_cost_population as population
from tests.integration.investment import test_b0_nonempty_cost_knowledge as native_cost
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_actual as actual
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_staged_late_no_send as late
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_O23_ENTRY = "seal_staged_cost_allocation_set_v1"
_O43_ENTRY = "seal_model_cost_set_v1"
_PHASE_ARCHIVE = "full88-P2a-phase-guard-authoring-20261024"
_CANDIDATES = (
    ("staged-o23-cost-allocation.sql", "2cc9c21178e3fb490de4de81b3cc0d3ced18914141d7887f452da085570707a7"),
    ("staged-o43-cost-manifests.sql", "aa608bff33480f51c842b1c21fca971f082948793d9e6ae0ae726683da9ef35c"),
    ("staged-o43-cost-set.sql", "7194985a20134e2871e3308809d26d63d914e5a4d39beeefd0ff1164b4926133"),
)
_COST_CUT_NS = UUID("7c625fde-5a1c-52ca-a5e5-91e33fa64e31")
_LOCK_WAIT_SECONDS = 4
_BLOCKING = text("SELECT :locker = ANY(pg_catalog.pg_blocking_pids(:waiting))")
_COST_TABLES = (
    "experiment_cost_allocation_sets", "experiment_cost_allocation_entries",
    "model_cost_knowledge_cuts", "model_cost_sets", "model_cost_set_entries",
)
_Q35, _Q36, _Q88, _Q70, _Q71 = _COST_TABLES
_O23 = text(f"""
    SELECT a.* FROM dayu_platform.{_O23_ENTRY}(
        {writers._INVOCATION},CAST(:cost_resolution_version AS bigint),CAST(:cost_resolution_sha256 AS char(64))) a
""")
_O43 = text(f"""
    SELECT s.* FROM dayu_platform.{_O43_ENTRY}(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:horizon_id AS varchar),
        CAST(:evaluation_version AS bigint),:idempotency_request_id) s
""")
_CUT_WIRE = text(f"""
    SELECT row_to_json(c)::text AS wire
    FROM dayu_platform.{_Q88} c WHERE {population._filter("c", (*population._EXPERIMENT, *population._CUT))}
""")
_Q36_ROWS = text(f"""
    SELECT a.* FROM dayu_platform.{_Q36} a
    WHERE (a.tenant_id,a.allocation_set_id,a.allocation_set_version,a.allocation_sha256)
        =(:tenant_id,:allocation_set_id,:allocation_set_version,:allocation_sha256)
    ORDER BY a.entry_ordinal
""")
_Q71_ROWS = text(f"""
    SELECT e.* FROM dayu_platform.{_Q71} e
    WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version,e.cost_set_sha256)
        =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256)
    ORDER BY e.entry_ordinal
""")
_RECIPIENTS = text(f"""
    SELECT 'ARM' AS kind, a.arm_id, a.arm_code, a.arm_id AS recipient_id, a.cost_recipient_sha256 AS recipient_sha256,
           a.cost_allocation_weight_ppm AS weight_ppm
    FROM dayu_platform.quant_experiment_arms a WHERE {population._filter("a", population._EXPERIMENT)}
    UNION ALL
    SELECT 'SHARED_POOL', NULL, NULL, e.shared_pool_recipient_id, e.shared_pool_recipient_sha256, e.shared_pool_weight_ppm
    FROM dayu_platform.quant_experiments e WHERE {population._filter("e", population._EXPERIMENT)}
""")
_RECIPIENT_IDENTITY = ("kind", "arm_id", "arm_code", "recipient_id", "recipient_sha256", "weight_ppm")
_ALLOCATION_MEMBER = (
    "recipient_kind", "arm_recipient_arm_id", "arm_recipient_arm_code", "arm_recipient_id", "arm_recipient_sha256",
    "arm_weight_ppm", "arm_allocated_minor", "shared_recipient_id", "shared_recipient_sha256", "shared_weight_ppm",
    "shared_allocated_minor",
)


def _install_cost_cut_owners(conn: Connection) -> None:
    """组装原生物理守卫、UUID 扩展和审定的合成写入入口。"""
    functions = archive._archived_sql(f"{complete._SEALED_ARCHIVE}/sealed-profile-functions.sql", complete._SEALED_FUNCTIONS_PIN)
    descriptors = archive._archived_sql(
        f"{complete._SEALED_ARCHIVE}/sealed-profile-install-descriptors.sql", complete._SEALED_INSTALL_PIN,
    )
    for ordinal in ("035", "070"):
        signature = f"dayu_platform.guard_q{ordinal}_storage_v1()".encode()
        conn.exec_driver_sql(complete._original_fragment(
            functions, b"CREATE FUNCTION " + signature, f"$q{ordinal}_storage_v1$;".encode(),
        ), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(complete._original_fragment(
            descriptors, b"ALTER FUNCTION " + signature, b"EXECUTE FUNCTION " + signature + b";",
        ), execution_options=archive._NO_PARAMETERS)
    for ordinal in ("011", "036", "071", "088"):
        late._install_original_storage_guard(conn, ordinal)
    phase_functions = archive._archived_sql(
        f"{_PHASE_ARCHIVE}/phase-functions.sql", "09a82452be5edf47f3da957107633f2e41c9b9e0fcb091ee67af4dd577c898bd",
    )
    phase_descriptors = archive._archived_sql(
        f"{_PHASE_ARCHIVE}/phase-install-descriptors.sql", "0e31acc36ada97d665cc3c82c6081191712b18d11658b35968492981636233b0",
    )
    for ordinal in ("036", "071"):
        signature = f'"dayu_platform"."guard_q{ordinal}_parent_phase_v1"()'.encode()
        conn.exec_driver_sql(complete._original_fragment(
            phase_functions, b"CREATE FUNCTION " + signature, f"$q{ordinal}_phase$;".encode(),
        ), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(complete._original_fragment(
            phase_descriptors, b"ALTER FUNCTION " + signature, b"EXECUTE FUNCTION " + signature + b";",
        ), execution_options=archive._NO_PARAMETERS)
    for table, trigger in (
        ("quant_experiment_arms", "tr_q011_storage_v1"), (_Q35, "tr_q035_storage_v1"), (_Q36, "tr_q036_storage_v1"),
        (_Q36, "tr_q036_parent_phase_v1"),
        (_Q88, "tr_q088_storage_v1"), (_Q70, "tr_q070_storage_v1"), (_Q71, "tr_q071_parent_phase_v1"),
        (_Q71, "tr_q071_storage_v1"), (_Q70, "ct_model_cost_set_manifest_exact_q070_v1"),
        (_Q71, "ct_model_cost_set_manifest_exact_q071_v1"),
    ):
        conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{table} ENABLE ALWAYS TRIGGER {trigger}")
    if not conn.exec_driver_sql("SELECT EXISTS (SELECT FROM pg_extension WHERE extname='uuid-ossp')").scalar_one():
        conn.exec_driver_sql("""
            CREATE SCHEMA IF NOT EXISTS dayu_ineligible_identity;
            REVOKE ALL ON SCHEMA dayu_ineligible_identity FROM PUBLIC;
            CREATE EXTENSION "uuid-ossp" WITH SCHEMA dayu_ineligible_identity;
        """, execution_options=archive._NO_PARAMETERS)
    assert conn.exec_driver_sql("""
        SELECT EXISTS (
            SELECT 1 FROM pg_extension e JOIN pg_depend d ON (d.refclassid,d.refobjid,d.classid,d.deptype)
                =('pg_extension'::regclass,e.oid,'pg_proc'::regclass,'e')
            JOIN pg_proc p ON p.oid=d.objid AND p.pronamespace=e.extnamespace
            WHERE e.extname='uuid-ossp' AND p.oid=to_regprocedure('dayu_ineligible_identity.uuid_generate_v5(uuid,text)')
              AND p.prorettype='uuid'::regtype AND p.prokind='f'
        )
    """).scalar_one()
    for name, pin in _CANDIDATES:
        late._install_candidate(conn, name, pin)


def _commit_p09_initial_estimate(conn: Connection, unit: Row) -> Row:
    """在独立 SYSTEM 事务提交首代 PENDING 账单和估算，供旧截点先行封存。"""
    invocation, receipt = observed._sent_source(conn, unit)
    keys = {**unit, **invocation, "tenant": invocation["tenant_id"]}
    with (
        system_login.staged_system_engine(conn.engine) as bill_writer,
        system_login.staged_system_engine(conn.engine) as cost_writer,
    ):
        assert bill_writer.url.username != cost_writer.url.username
        request = writers._bill_request(bill_writer, keys, receipt)
        pending = writers._call(bill_writer, writers._O31, request)
        writers._check_bill(conn.engine, pending, request, receipt)
        initial = writers._call(cost_writer, complete._ESTIMATE, {
            **keys, "bill_match_generation": pending["bill_match_generation"], "match_sha256": pending["match_sha256"],
        })
    assert (initial["cost_resolution_version"], initial["effective_cost_basis"], initial["billing_status"],
            initial["effective_charge_minor"], initial["adjustment_minor"]) == (1, "ESTIMATE", "PENDING", 4, 0)
    return initial


def _snapshot(admin: Engine, keys: Row) -> dict[str, tuple[str, ...]]:
    """在真实只读事务取出费用源关系的完整快照。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        return {
            table: tuple(conn.execute(text(f"""
                SELECT row_to_json(r)::text FROM dayu_platform.{table} r WHERE r.tenant_id=:tenant_id ORDER BY 1
            """), keys).scalars())
            for table in _COST_TABLES
        }


def _seal_with_ack(api: Engine, request: Row, monkeypatch: pytest.MonkeyPatch) -> tuple[Row, int]:
    """复用真实提交回执恢复，同时从原物理连接采集顶层事务号。"""
    commit = api.dialect.do_commit
    captured: list[int | None] = []

    def observe_commit(connection: PoolProxiedConnection) -> None:
        """在驱动提交前读取本物理事务的顶层标识。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        with driver.cursor() as cursor:
            cursor.execute("SELECT pg_catalog.pg_current_xact_id_if_assigned()::text::bigint")
            row = cursor.fetchone()
            assert row is not None and (row[0] is None or isinstance(row[0], int))
            captured.append(row[0])
        commit(connection)

    def start_immediate(conn: Connection) -> None:
        """将入口的父子外键延迟设为显式的待验前置条件。"""
        conn.exec_driver_sql("SET CONSTRAINTS dayu_platform.fk_cost_set_entry_policy_cut IMMEDIATE")

    event.listen(api, "begin", start_immediate)
    try:
        with monkeypatch.context() as observer:
            observer.setattr(api.dialect, "do_commit", observe_commit)
            sealed = writers._commit_and_replay(api, _O43, request, monkeypatch)
    finally:
        event.remove(api, "begin", start_immediate)
    assert len(captured) == 2
    first, replay = captured
    assert first is not None and first > 0 and replay is None
    return sealed, first


def _reject_busy_cut(admin: Engine, api: Engine, request: Row, ordinal: int) -> None:
    """阻塞 Q87 并确认失败事务即时释放已持的 Q10 锁且未创建截点。"""
    before = _snapshot(admin, request)
    with ThreadPoolExecutor(max_workers=1) as pool, admin.begin() as holder:
        v6._tenant(holder, request)
        assert holder.execute(text(f"""
            SELECT h.head_cost_knowledge_commit_ordinal FROM dayu_platform.cost_resolution_knowledge_heads h
            WHERE {population._filter("h", population._EXPERIMENT)} FOR UPDATE OF h
        """), request).scalar_one() == ordinal
        future = pool.submit(writers._call, api, _O43, request)
        with pytest.raises(DBAPIError) as busy:
            future.result(timeout=_LOCK_WAIT_SECONDS)
        runtime._assert_rejection(busy.value, "40001", "STAGED_O43_RETRY")
        with admin.begin() as observer:
            v6._tenant(observer, request)
            assert observer.execute(text(f"""
                SELECT e.experiment_id FROM dayu_platform.quant_experiments e
                WHERE {population._filter("e", population._EXPERIMENT)} FOR KEY SHARE OF e NOWAIT
            """), request).scalar_one() == request["experiment_id"]
        assert _snapshot(admin, request) == before


def _call_waiting(api: Engine, request: Row, backends: Queue[int]) -> Row:
    """在独立后端提交相同请求，并发布此合成连接的进程号。"""
    with api.begin() as conn:
        v6._tenant(conn, request)
        conn.exec_driver_sql("SET LOCAL statement_timeout='10s'")
        backends.put(conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one())
        return dict(conn.execute(_O43, request).mappings().one())


def _seal_with_same_request_waiter(admin: Engine, api: Engine, request: Row) -> tuple[Row, int]:
    """使同请求后端等待首个 Q10 行锁，并在提交后只接受相同封存结果。"""
    backends: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with api.begin() as winner, admin.connect() as observer:
            v6._tenant(winner, request)
            sealed = dict(winner.execute(_O43, request).mappings().one())
            locker, writer_xid = winner.exec_driver_sql("""
                SELECT pg_backend_pid(), pg_current_xact_id_if_assigned()::text::bigint
            """).one()
            assert isinstance(writer_xid, int) and writer_xid > 0
            result = pool.submit(_call_waiting, api, request, backends)
            waiting = backends.get(timeout=_LOCK_WAIT_SECONDS)
            assert waiting != locker
            deadline = monotonic() + _LOCK_WAIT_SECONDS
            while observer.execute(_BLOCKING, {"locker": locker, "waiting": waiting}).scalar_one() is not True:
                assert not result.done() and monotonic() < deadline
                sleep(0.02)
        assert result.result(timeout=_LOCK_WAIT_SECONDS) == sealed
    return sealed, writer_xid


def _read_verified_native_cost_cut(conn: Connection, request: Row, cost: Row) -> Row:
    """在已选租户同一只读事务内回读 Q88，通过独立 UUIDv5 与原像摘要校验精确 Q70 父键。"""
    conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    cut = dict(conn.execute(population._PERSISTED_CUT, cost).mappings().one())
    key = (*population._EXPERIMENT, "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id",
           "cost_set_version", *population._COMMIT)
    assert all(cut[name] == cost[name] for name in key)
    assert all(cut[name] == request[name] for name in ("tenant_id", "experiment_id", "experiment_version", "horizon_id", "evaluation_version"))
    assert cut["idempotency_request_id"] == request["idempotency_request_id"]
    assert cut["request_identity_sha256"] == cost["request_identity_sha256"] == cut.pop("expected_request")
    assert isinstance(stamp := cut["cost_cutoff_at"], datetime)
    assert stamp == cut["cut_observed_at"] == cut["created_at"] == cost["sealed_at"]
    wire = conn.execute(_CUT_WIRE, cost).scalar_one()
    document: dict[str, JsonValue] = loads(wire)
    cut_digest = document.pop("cost_knowledge_cut_sha256")
    assert cut_digest == codec._domain_hash("DAYU_STAGED_O43_KNOWLEDGE_CUT_V1", canonical_json_bytes(document))
    identity = [
        "COST_KNOWLEDGE_CUT_V1",
        *(late._json_scalar(cut[name]) for name in (
            *population._EXPERIMENT, "horizon_id", "evaluation_version", "idempotency_request_id", "request_identity_sha256",
        )),
        codec._epoch_microseconds(stamp),
        *(late._json_scalar(cut[name]) for name in ("cost_set_id", "cost_set_version", *population._COMMIT)),
    ]
    assert uuid5(_COST_CUT_NS, canonical_json_bytes(identity).decode()) == cut["cost_knowledge_cut_id"]
    content = conn.execute(native_io._SET_CONTENT, cost).scalar_one()
    assert isinstance(content, bytes) and sha256(content).hexdigest() == cost["cost_set_sha256"]
    return cut


def _seal_native_cost_cut(
    admin: Engine, resolution: Row, *, horizon_id: str, evaluation_version: int, request_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Row, Row, Row]:
    """分别提交 O23/Q35 和 O43/Q70，独立回读 Q88 并匹配实际提交的事务号。"""
    request = {**resolution, "tenant": resolution["tenant_id"], "horizon_id": horizon_id,
               "evaluation_version": evaluation_version, "idempotency_request_id": request_id}
    with system_login.staged_system_engine(admin) as system:
        allocation = writers._commit_and_replay(system, _O23, request, monkeypatch)
        cost, writer_xid = _seal_with_ack(system, request, monkeypatch)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, request)
        cut = _read_verified_native_cost_cut(conn, request, cost)
        assert cut["cut_transaction_snapshot_xid"] == writer_xid
        assert all(cut[name] == resolution[name] for name in population._COMMIT)
    return allocation, cost, cut


def _verify_cut(
    admin: Engine, request: Row, cost: Row, allocation: Row, resolution: Row, amount: int, writer_xid: int,
) -> None:
    """独立核验截点、费用原像及逐条分摊没有重复计入签名差额。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, request)
        assert (cost["state"], cost["row_version"], cost["expected_invocation_count"], cost["total_effective_cost_minor"]) == (
            "SEALED", 1, 1, amount,
        )
        assert all(cost[field] == request[field] for field in (
            "tenant_id", "experiment_id", "experiment_version", "horizon_id", "evaluation_version",
        ))
        assert (allocation["state"], allocation["row_version"], allocation["source_effective_charge_minor"],
                allocation["source_adjustment_minor"]) == ("SEALED", 1, amount, resolution["adjustment_minor"])
        assert all(allocation[key] == resolution[key] for key in population._RESOLUTION)
        assert (allocation["source_effective_cost_basis"], allocation["source_billing_status"]) == (
            resolution["effective_cost_basis"], resolution["billing_status"],
        )
        cut = _read_verified_native_cost_cut(conn, request, cost)
        assert all(cut[key] == resolution[key] for key in population._COMMIT)
        assert isinstance(stamp := cut["cost_cutoff_at"], datetime)
        assert isinstance(resolved_at := resolution["created_at"], datetime) and resolved_at <= stamp
        assert cut["cut_transaction_snapshot_xid"] == writer_xid

        preimage, numbers = population._read_cost_population_at_cut(conn, cost)
        assert numbers == ((resolution["invocation_id"], Decimal(amount)),)
        assert sha256(preimage).hexdigest() == cost["invocation_population_manifest_root_sha256"]
        _, scope, _ = preimage.split(b"\0", maxsplit=2)
        entries = [dict(row) for row in conn.execute(_Q71_ROWS, cost).mappings()]
        origins = [dict(row) for row in conn.execute(_Q36_ROWS, allocation).mappings()]
        recipients = [dict(row) for row in conn.execute(_RECIPIENTS, request).mappings()]
        weights = {(item["kind"], item["arm_code"]): item["weight_ppm"] for item in recipients}
        assert weights == {("ARM", "Q0"): 333_333, ("ARM", "A1"): 333_333, ("ARM", "A2"): 0, ("SHARED_POOL", None): 333_334}
        ordered = sorted(
            (item for item in recipients if item["weight_ppm"]),
            key=lambda item: canonical_json_bytes([late._json_scalar(item[key]) for key in _RECIPIENT_IDENTITY]),
        )
        assert len(entries) == len(origins) == cost["expected_entry_count"] == allocation["expected_entry_count"] == len(ordered) == 3
        shares = (2, 1, 1) if amount == 4 else (1, 1, 1)
        assert sum(shares) == amount
        fields = []
        for ordinal, (entry, parent, recipient, share) in enumerate(zip(entries, origins, ordered, shares, strict=True)):
            assert all(entry[name] == resolution[name] for name in (*population._RESOLUTION, *population._COMMIT))
            assert all(entry[f"cut_{name}"] == cut[name] for name in population._COMMIT)
            assert entry["entry_ordinal"] == parent["entry_ordinal"] == ordinal
            values = tuple(entry[name] for name in _ALLOCATION_MEMBER)
            assert values == tuple(parent[name] for name in _ALLOCATION_MEMBER)
            kind, arm_id, arm_code, recipient_id, digest, weight = (recipient[key] for key in _RECIPIENT_IDENTITY)
            if kind == "ARM":
                assert values == (kind, arm_id, arm_code, recipient_id, digest, weight, share, None, None, None, None)
            else:
                assert values == ("SHARED_POOL", None, None, None, None, None, None, recipient_id, digest, weight, share)
            assert (entry["effective_minor"], entry["effective_cost_basis"], entry["billing_status"],
                    entry["resolution_delta_minor"]) == (
                amount, resolution["effective_cost_basis"], resolution["billing_status"], resolution["adjustment_minor"],
            )
            encoded = conn.execute(native_cost._ENTRY_CONTENT, {"row": dumps(entry, default=str)}).scalar_one()
            fields.append('{"entry_ordinal":' + str(entry["entry_ordinal"]) + ',"fields":' + encoded + "}")
        body = '{"declared_count":' + str(len(fields)) + ',"members":[' + ",".join(fields) + "]}"
        manifest = b"\0".join((b"DAYU_MODEL_COST_ENTRY_MANIFEST_V1", scope, body.encode()))
        assert sha256(manifest).hexdigest() == cost["entry_manifest_root_sha256"]


def _reject_late_children(admin: Engine, allocation: Row, cost: Row) -> None:
    """让实际所有者在已 SEALED 的父行下尝试追加原本有效的子行。"""
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": cost["tenant_id"]})
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        for table, source, parent_keys in (
            (_Q36, allocation, ("tenant_id", "allocation_set_id", "allocation_set_version", "allocation_sha256")),
            (_Q71, cost, ("tenant_id", "cost_set_id", "cost_set_version", "cost_set_sha256")),
        ):
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                conn.execute(text(f"""
                    INSERT INTO dayu_platform.{table}
                    SELECT child.* FROM dayu_platform.{table} child
                    WHERE {population._filter("child", parent_keys)} AND child.entry_ordinal=0
                """), source)
            runtime._assert_rejection(invalid.value, "23514", "QUANT_PARENT_PHASE_INVALID")


def test_staged_native_allocations_and_cost_cuts_retain_old_estimate_after_actual(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """两个真实封存分别保留估算和实付，重新读取旧请求不替换来源。"""
    admin, app = shadow_v6_candidate_pg
    keys, observed, result = complete._prepare_complete(admin, app, complete._P09_COMPLETE_COUNTS)
    metrics._seed_arms(admin, keys)
    actual_scope = {**keys, "horizon_id": "fixture-horizon"}
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(text(f"""
            UPDATE dayu_platform.quant_experiments e
            SET shared_pool_weight_ppm=333334, positive_cost_weight_recipient_count=3
            WHERE {population._filter("e", population._EXPERIMENT)}
        """), keys).rowcount == 1
        assert conn.execute(text(f"""
            UPDATE dayu_platform.quant_experiment_arms a
            SET cost_allocation_weight_ppm=CASE WHEN arm_code IN ('Q0','A1') THEN 333333 ELSE 0 END
            WHERE {population._filter("a", population._EXPERIMENT)}
        """), keys).rowcount == 3
        eligible._freeze_population(conn, keys)
        actual._install_actual_lane(conn)
        _install_cost_cut_owners(conn)

    old_request = {**actual_scope, "evaluation_version": 2, "idempotency_request_id": uuid4()}
    with system_login.staged_system_engine(admin) as system:
        pending = writers._call(system, writers._O31, writers._bill_request(system, keys, observed))
        old_resolution = writers._call(system, complete._ESTIMATE, {
            **keys, "bill_match_generation": 1, "match_sha256": pending["match_sha256"],
        })
        estimate = complete._check_estimate(admin, keys, result, old_resolution, complete._P09_COMPLETE_COUNTS, Decimal(4))
        before_allocation = _snapshot(admin, keys)
        v6._assert_rejected(app, _O23, old_resolution | keys, "42501", f"permission denied for function {_O23_ENTRY}")
        v6._assert_rejected(app, _O43, old_request, "42501", f"permission denied for function {_O43_ENTRY}")
        v6._assert_rejected(system, _O43, {**old_request, "horizon_id": "synthetic-wrong-horizon"}, "23514", "STAGED_O43_COST_CUT_INVALID")
        v6._assert_rejected(system, _O43, old_request, "23514", "COST_SET_MANIFEST_CONSTRAINT_VIOLATION")
        assert _snapshot(admin, keys) == before_allocation
        assert isinstance(old_request_id := old_request["idempotency_request_id"], UUID)
        old_allocation, old_cut, old_boundary = _seal_native_cost_cut(
            admin, old_resolution, horizon_id="fixture-horizon", evaluation_version=2, request_id=old_request_id,
            monkeypatch=monkeypatch,
        )
        assert isinstance(old_writer_xid := old_boundary["cut_transaction_snapshot_xid"], int)
        _verify_cut(admin, old_request, old_cut, old_allocation, old_resolution, 4, old_writer_xid)

        matched, applied = actual._advance_actual(admin, keys, observed, monkeypatch=monkeypatch)
        assert (matched["billing_status"], applied["billing_source_sha256"], applied["adjustment_minor"]) == (
            "MATCHED", matched["match_sha256"], -1,
        )
        assert writers._call(system, _O43, old_request) == old_cut
        new_request = {**actual_scope, "evaluation_version": 3, "idempotency_request_id": uuid4()}
        before_new_allocation = _snapshot(admin, keys)
        v6._assert_rejected(system, _O43, new_request, "23514", "COST_SET_MANIFEST_CONSTRAINT_VIOLATION")
        assert _snapshot(admin, keys) == before_new_allocation
        new_allocation = writers._commit_and_replay(system, _O23, {**keys, **applied}, monkeypatch)
        assert isinstance(ordinal := applied["cost_knowledge_commit_ordinal"], int)
        _reject_busy_cut(admin, system, new_request, ordinal)
        new_cut, new_writer_xid = _seal_with_same_request_waiter(admin, system, new_request)
        assert all(new_cut[key] != old_cut[key] for key in (
            "cost_set_id", "cost_set_sha256", "cost_knowledge_cut_id", "cost_knowledge_cut_sha256",
        ))
        assert new_writer_xid != old_writer_xid
        _verify_cut(admin, new_request, new_cut, new_allocation, applied, 3, new_writer_xid)
        _verify_cut(admin, old_request, old_cut, old_allocation, old_resolution, 4, old_writer_xid)
        retained = _snapshot(admin, keys)
        assert len(retained[_Q70]) == len(retained[_Q35]) == 2
        assert len(retained[_Q71]) == len(retained[_Q36]) == 6
        assert len(retained[_Q88]) == 3
        _reject_late_children(admin, new_allocation, new_cut)
        v6._assert_rejected(
            system, _O43, {**old_request, "idempotency_request_id": uuid4()},
            "23514", "COST_SET_REQUEST_IDENTITY_CONFLICT",
        )
        assert writers._call(system, _O23, {**keys, **old_resolution}) == old_allocation
        assert writers._call(system, _O43, old_request) == old_cut
        assert complete._check_estimate(admin, keys, result, old_resolution, complete._P09_COMPLETE_COUNTS, Decimal(4)) == estimate
        assert _snapshot(admin, keys) == retained
