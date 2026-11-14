"""验收新版 O42 的锁后观察、原子封存、原始版本共装及提交恢复。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from queue import Queue
from uuid import UUID, uuid4

import pytest
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_f0_predecessor_lineage as locks
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as legacy
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_history_capacity as capacity
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_ENTRY = "seal_human_decision_brief_inputs_v2"
_SEAL = text(f"SELECT b.* FROM dayu_platform.{_ENTRY}({ingress._CUT_ARGS}) b")
_SOURCE = legacy._SOURCE.parent
_PINS = (
    ("brief-settlement-recovery-prefix.sql", "39a3424237993725d3a98db57d42ef315ab617d0d586a7d420cc06e2e2830c82"),
    (capacity._SOURCE.name, capacity._PIN),
    ("p09-o42-observation-clock.sql", "ffb85a23dda080856c66bcab96f6baf0676f15ff38050a52903e6e058ccf02d4"),
    ("human-brief-observation-items.sql", "10c3911eb67c737f6b4185f669195ad16c68c3e3f070a33b4ad53e7de05af245"),
    ("p09-o42-brief-input-seal.sql", "956cd2378a1b921d3ebc6ad532c23fa19ecfe10426a75bd0a5e448b6e7f614b2"),
)
_AWAIT_Q82 = text(f"""
    SELECT updated_at FROM dayu_platform.human_decision_safety_incident_heads
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)=({incident._SCOPE})
    FOR UPDATE
""")
_ACK_LOSS = "synthetic versioned O42 observation commit ACK loss"
_Row = final._Row


def install_p09_brief_input_fixture(conn: Connection) -> None:
    """在原 V1 封存器之后安装独立版本的观察和封存例程。"""
    for path, digest in _PINS:
        conn.exec_driver_sql(codec._pinned(_SOURCE / path, digest).decode(), execution_options=archive._NO_PARAMETERS)


def _approve_capacity(admin: Engine, keys: _Row, *, settlement_events: int = 4) -> None:
    """让隔离审核登录绑定已提交 Q09 的合成容量上限。"""
    capacity.approve_p09_capacity_fixture(admin, keys, limits=(settlement_events + 1, settlement_events, 1, 0))


def _seal_after_releasing_q82(admin: Engine, rr: Engine, keys: _Row, monkeypatch: pytest.MonkeyPatch) -> tuple[_Row, datetime]:
    """先用真实 Q82 行锁阻塞封存，再从新连接精确恢复丢失的提交确认。"""
    readers: Queue[int] = Queue()
    current_commit = rr.dialect.do_commit

    def first() -> _Row:
        """同一后端发起新版封存，真实提交后向调用方模拟确认丢失。"""
        receipt: _Row = {}
        with rr.connect() as conn:
            backend = conn.connection.driver_connection

            def lose_target_ack(connection: PoolProxiedConnection) -> None:
                """只在目标写入连接真实提交后丢弃响应。"""
                current_commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK_LOSS)

            with monkeypatch.context() as fault:
                fault.setattr(rr.dialect, "do_commit", lose_target_ack)
                with pytest.raises(OSError, match=_ACK_LOSS), conn.begin():
                    v6._tenant(conn, keys)
                    pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    assert isinstance(pid, int)
                    readers.put(pid)
                    receipt.update(conn.execute(_SEAL, keys).mappings().one())
            conn.invalidate()
        with rr.begin() as recovery:
            assert recovery.connection.driver_connection is not backend
            v6._tenant(recovery, keys)
            assert dict(recovery.execute(_SEAL, keys).mappings().one()) == receipt
        return receipt

    with ThreadPoolExecutor(max_workers=1) as workers, admin.connect() as blocker, admin.connect() as observer:
        with blocker.begin():
            v6._tenant(blocker, keys)
            blocker.execute(_AWAIT_Q82, keys).one()
            parent_pid = blocker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(parent_pid, int)
            writer = workers.submit(first)
            locks._await_f0_lock_wait(observer, readers.get(timeout=5), parent_pid)
            before_release = blocker.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(before_release, datetime)
        return writer.result(timeout=15), before_release


def _verify_staged_hashes(conn: Connection, retained: _Row) -> None:
    """独立复算 V2 的观察前像、最新事件集合和父子清单。"""
    conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    frame: list[JsonValue] = []
    for name in (
        "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
        "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256",
        "horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
    ):
        value = retained[name]
        if isinstance(value, UUID):
            value = str(value)
        if isinstance(value, datetime):
            value = codec._epoch_microseconds(value)
        assert isinstance(value, (int, str))
        frame.append(value)
    stamp = retained["settlement_observation_cutoff_at"]
    assert isinstance(stamp, datetime)
    cuts: list[JsonValue] = [codec._epoch_microseconds(stamp)]
    for stem in ("knowledge", "incident"):
        for suffix in ("commit_ordinal", "manifest_root_sha256", "commit_sha256"):
            value = retained[f"{stem}_{suffix}"]
            assert isinstance(value, (int, str))
            cuts.append(value)

    events: list[JsonValue] = list(conn.execute(text("""
        SELECT jsonb_build_object('obligation_id',l.obligation_id,'event_ordinal',l.event_ordinal,
            'event_sha256',l.event_sha256,'commit',jsonb_build_object(
                'knowledge_commit_ordinal',l.knowledge_commit_ordinal,
                'knowledge_manifest_root_sha256',l.knowledge_manifest_root_sha256,
                'knowledge_commit_sha256',l.knowledge_commit_sha256))
        FROM (
            SELECT DISTINCT ON (e.obligation_id) e.*
            FROM dayu_platform.shadow_settlement_obligation_events e
            WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
              AND e.knowledge_commit_ordinal<=:knowledge_commit_ordinal
            ORDER BY e.obligation_id,e.event_ordinal DESC
        ) l ORDER BY l.obligation_id
    """), retained).scalars())
    latest: list[JsonValue] = [*frame, cuts[1:4], cuts[0], len(events), events]
    assert retained["last_observed_event_manifest_root_sha256"] == codec._domain_hash(
        "DAYU_STAGED_BRIEF_SETTLEMENT_LATEST_SET_V2", codec._canonical(latest),
    )
    body, wire = conn.execute(text("""
        SELECT dayu_platform._outcome_projection_json_v1(
            to_jsonb(b)-ARRAY['brief_input_sha256','state','row_version','sealed_at']),p.policy_bytes
        FROM dayu_platform.human_decision_brief_inputs b
        JOIN dayu_platform.quant_policy_snapshots p
            USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
    """), retained).one()
    policy_hash = sha256(wire).hexdigest()
    manifest: list[JsonValue] = []
    for ordinal, kind, source, item_hash, row in conn.execute(text("""
        SELECT i.input_item_ordinal,i.source_kind,i.source_sha256,i.input_item_sha256,
               dayu_platform._outcome_projection_json_v1(to_jsonb(i)-ARRAY['brief_input_sha256','input_item_sha256'])
        FROM dayu_platform.human_decision_brief_input_items i
        WHERE (tenant_id,brief_input_id,brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
        ORDER BY input_item_ordinal
    """), retained):
        assert item_hash == codec._domain_hash("DAYU_BRIEF_INPUT_ITEM_V2", codec._canonical([*frame, cuts, row]))
        manifest.append([ordinal, kind, source, item_hash])
    assert retained["item_manifest_root_sha256"] == codec._domain_hash(
        "DAYU_BRIEF_INPUT_MANIFEST_V2", codec._canonical([*frame, cuts, policy_hash, manifest]),
    )
    assert retained["brief_input_sha256"] == codec._domain_hash(
        "DAYU_BRIEF_INPUT_V2", codec._canonical([*frame, policy_hash, body]),
    )


@pytest.mark.parametrize("first_version", [1, 2], ids=["existing-v1", "p09-v2"])
def test_versioned_o42_freezes_post_lock_observation_and_preserves_legacy(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, first_version: int,
) -> None:
    """核验真实知识头锁、原子封存和两版在同一评价键上的精确身份。"""
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=policy.prepare_brief_policy_fixture)
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        legacy.install_human_brief_input_seal_fixture(conn)
        install_p09_brief_input_fixture(conn)
        genesis, knowledge_cut = legacy.settlement.seed_settlement_knowledge_genesis(conn, unit)
        legacy.settlement._insert(conn, "settlement_knowledge_heads", genesis)

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        v6._assert_rejected(app, _SEAL, keys, "42501", f"permission denied for function {_ENTRY}")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            common = dict(conn.execute(final._FINAL, keys).mappings().one())
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            incident_cut = incident.seed_brief_incident_genesis_fixture(conn, keys)
        if first_version == 1:
            with rr.begin() as conn:
                v6._tenant(conn, keys)
                retained = dict(conn.execute(legacy._SEAL, keys).mappings().one())
            assert retained["settlement_observation_cutoff_at"] == common["as_of_at"]
            v6._assert_rejected(rr, _SEAL, keys, "23514", "BRIEF_EVALUATION_POLICY_CONFLICT")
            with rr.begin() as conn:
                v6._tenant(conn, keys)
                assert dict(conn.execute(legacy._SEAL, keys).mappings().one()) == retained
        else:
            v6._assert_rejected(rr, _SEAL, keys, "55000", "BRIEF_P09_HISTORY_CAPACITY_UNAVAILABLE")
            _approve_capacity(admin, keys)
            retained, boundary = _seal_after_releasing_q82(admin, rr, keys, monkeypatch)
            stamp = retained["settlement_observation_cutoff_at"]
            assert isinstance(stamp, datetime) and stamp > boundary
            assert stamp == retained["created_at"] == retained["sealed_at"]
            assert stamp != common["as_of_at"]
            with pytest.raises(DBAPIError) as legacy_refused, rr.begin() as conn:
                v6._tenant(conn, keys)
                conn.execute(legacy._SEAL, keys).one()
            assert isinstance(error := legacy_refused.value.orig, PsycopgError) and error.sqlstate == "23514"
            with pytest.raises(DBAPIError) as wrong_locator, rr.begin() as conn:
                v6._tenant(conn, keys)
                conn.execute(_SEAL, {**keys, "outcome_snapshot_id": uuid4()}).one()
            assert isinstance(error := wrong_locator.value.orig, PsycopgError) and error.sqlstate == "23514"

    assert (retained["state"], retained["row_version"], retained["brief_input_version"], retained["expected_item_count"]) == (
        "SEALED", 1, first_version, 27,
    )
    assert retained["knowledge_commit_sha256"] == knowledge_cut["knowledge_commit_sha256"]
    assert retained["incident_commit_sha256"] == incident_cut["incident_commit_sha256"]
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(legacy._COUNT).one() == (1, 27)
        rows = conn.execute(legacy._READ, retained).mappings().all()
        assert [row["input_item_ordinal"] for row in rows] == list(range(27))
        assert all(row["brief_input_sha256"] == retained["brief_input_sha256"] for row in rows)
        assert len({row["input_item_sha256"] for row in rows}) == 27
        if first_version == 1:
            legacy._verify_brief_hashes(conn, retained)
        else:
            _verify_staged_hashes(conn, retained)
            for assignment, state in (("brief_input_version=1", "42501"), ("state='DRAFT'", "23514")):
                with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                    conn.exec_driver_sql(f"UPDATE dayu_platform.human_decision_brief_inputs SET {assignment}")
                assert isinstance(error := immutable.value.orig, PsycopgError) and error.sqlstate == state
