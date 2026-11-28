"""在原生约束下核验费用知识创世的原子性和跨事务重放。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from queue import Queue
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.storage._model_cost_knowledge import (
    ModelCostKnowledgeGenesis,
    ModelCostKnowledgeGenesisError,
    ensure_model_cost_knowledge_genesis,
)
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.test_b0_f0_inverse_preflight import _await_f0_lock_wait
from tests.integration.investment.test_b0_native_cost_population import _KNOWLEDGE, _KNOWLEDGE_SHA
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration

_DIR = "full88-knowledge-SQL-performance-and-install-fix-20261024"
_GRANTS = "1ffe205cca1b03bf16a7fabd0d73fc35a85db5905c16992e761768df3420b91a"
_TRIGGERS = "ecc74874428b0a49ebcc84532579d6ef6f210157175be08ae17396735a622f10"
_Scope = tuple[UUID, UUID, int, str]
_COUNT = """
SELECT (SELECT count(*) FROM dayu_platform.cost_resolution_knowledge_commits WHERE tenant_id = :tenant),
       (SELECT count(*) FROM dayu_platform.cost_resolution_knowledge_heads WHERE tenant_id = :tenant),
       (SELECT count(*) FROM dayu_platform.model_invocation_cost_resolutions WHERE tenant_id = :tenant)
"""


def _install(conn: Connection) -> None:
    """按冻结摘要安装费用知识函数、原权限与延迟约束。"""
    functions = archive._archived_sql(_KNOWLEDGE, _KNOWLEDGE_SHA)
    grants = archive._archived_sql(f"{_DIR}/knowledge-required-column-privileges.sql", _GRANTS)
    triggers = archive._archived_sql(f"{_DIR}/knowledge-triggers.sql", _TRIGGERS)
    for start_name, end_name in (
        (b"knowledge_q052_content_json_v1", b"knowledge_incident_subject_json_v1"),
        (b"knowledge_cost_genesis_root_preimage_v1", b"guard_settlement_knowledge_exact_one_v1"),
        (b"guard_cost_resolution_knowledge_exact_one_v1", None),
    ):
        start = functions.index(b"CREATE FUNCTION dayu_platform." + start_name)
        end = functions.index(b"CREATE FUNCTION dayu_platform." + end_name) if end_name else len(functions)
        conn.exec_driver_sql(functions[start:end].decode(), execution_options=archive._NO_PARAMETERS)
    selected = b"\n".join(line for line in grants.splitlines() if any(
        token in line for token in (
            b"ON SCHEMA dayu_platform", b"ON TABLE dayu_platform.cost_resolution_knowledge_commits ",
            b"ON TABLE dayu_platform.cost_resolution_knowledge_heads ",
            b"ON TABLE dayu_platform.model_invocation_cost_resolutions ",
            b"ON TABLE dayu_platform.agent_research_invocations ", b"ON TABLE dayu_platform.configured_cost_estimates ",
            b"ON TABLE dayu_platform.model_budget_reservations ", b"ON TABLE dayu_platform.organizations ",
            b"ON TABLE dayu_platform.provider_bill_matches ", b"ON TABLE dayu_platform.quant_experiments ",
        )
    ))
    conn.exec_driver_sql(selected.decode(), execution_options=archive._NO_PARAMETERS)
    start = triggers.index(b"CREATE CONSTRAINT TRIGGER ct_cost_resolution_knowledge_exact_one")
    conn.exec_driver_sql(triggers[start:].decode(), execution_options=archive._NO_PARAMETERS)


def _scope(engine: Engine) -> _Scope:
    """用隔离引擎创建合成实验并返回完整父键。"""
    portfolio, _ = genesis._parents_and_genesis(engine)
    tenant, experiment, version, config = (portfolio[key] for key in phase._EXPERIMENT_KEY)
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    return tenant, experiment, version, config


def _ensure(conn: Connection, scope: _Scope) -> ModelCostKnowledgeGenesis:
    """设置合成租户并调用事务内创世组件。"""
    phase.snapshots._set_tenant(conn, scope[0])
    return ensure_model_cost_knowledge_genesis(conn, *scope)


def _admit_fixture(conn: Connection, tenant: UUID) -> None:
    """用夹具把合成实验切换到已准入状态。"""
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_experiments
        SET state = 'ADMITTED', row_version = 1
        WHERE tenant_id = :tenant AND state = 'DRAFT'
    """), {"tenant": tenant}).rowcount == 1


def _read_stored(conn: Connection, scope: _Scope) -> tuple[str, str, datetime, datetime, int, int]:
    """独立读取已提交创世与指向它的真实 Q87。"""
    root, commit, created, updated, version, ordinal = conn.execute(text("""
        SELECT g.cost_knowledge_manifest_root_sha256, g.cost_knowledge_commit_sha256,
               g.created_at, h.updated_at, h.row_version, h.head_cost_knowledge_commit_ordinal
        FROM dayu_platform.cost_resolution_knowledge_commits g
        JOIN dayu_platform.cost_resolution_knowledge_heads h
          ON (g.tenant_id, g.experiment_id, g.experiment_version, g.experiment_config_sha256,
              g.cost_knowledge_commit_ordinal, g.cost_knowledge_manifest_root_sha256, g.cost_knowledge_commit_sha256)
           = (h.tenant_id, h.experiment_id, h.experiment_version, h.experiment_config_sha256,
              h.head_cost_knowledge_commit_ordinal, h.head_cost_knowledge_manifest_root_sha256,
              h.head_cost_knowledge_commit_sha256)
        WHERE g.tenant_id=:tenant AND g.experiment_id=:experiment AND g.experiment_version=:version
          AND g.experiment_config_sha256=:config AND g.cost_knowledge_commit_ordinal=0
    """), dict(zip(("tenant", "experiment", "version", "config"), scope, strict=True))).one()
    assert isinstance(root, str) and isinstance(commit, str)
    assert isinstance(created, datetime) and isinstance(updated, datetime)
    assert isinstance(version, int) and isinstance(ordinal, int)
    return root, commit, created, updated, version, ordinal


def test_cost_knowledge_genesis_replays_after_commit_ack_loss(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """模拟实际提交之后丢失 ACK 并从另一个连接核对创世。"""
    admin, _ = shadow_v6_pg
    scope = _scope(admin)
    with admin.begin() as conn:
        _install(conn)
    with admin.connect() as writer, admin.connect() as observer:
        with writer.begin():
            with pytest.raises(ModelCostKnowledgeGenesisError, match="GENESIS_CONFLICT"):
                _ensure(writer, scope)
            _admit_fixture(writer, scope[0])
        with writer.begin():
            with pytest.raises(ModelCostKnowledgeGenesisError, match="GENESIS_CONFLICT"):
                _ensure(writer, (*scope[:3], "f" * 64))
            original = _ensure(writer, scope)
            assert writer.execute(text(_COUNT), {"tenant": scope[0]}).one() == (1, 1, 0)
            assert observer.execute(text(_COUNT), {"tenant": scope[0]}).one() == (0, 0, 0)
            observer.rollback()
            driver = writer.connection.driver_connection
            original_commit = admin.dialect.do_commit

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """在原 writer 真实 COMMIT 之后抛出合成故障。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError("synthetic model cost genesis ACK loss")

            with monkeypatch.context() as patch:
                patch.setattr(admin.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match="synthetic model cost genesis ACK loss"):
                    writer.commit()
            writer.invalidate()
        with observer.begin():
            assert _ensure(observer, scope) == original
            assert _read_stored(observer, scope) == (
                original.manifest_root_sha256, original.commit_sha256, original.created_at, original.created_at, 0, 0,
            )
            assert observer.execute(text(_COUNT), {"tenant": scope[0]}).one() == (1, 1, 0)


@pytest.mark.parametrize("winner_commits", (True, False), ids=("committed", "rolled-back"))
def test_cost_knowledge_genesis_serializes_on_experiment(
    shadow_v6_pg: tuple[Engine, Engine], winner_commits: bool,
) -> None:
    """观察真实锁等待并验证两种首事务终态。"""
    admin, _ = shadow_v6_pg
    scope = _scope(admin)
    with admin.begin() as conn:
        _install(conn)
        _admit_fixture(conn, scope[0])
    backends: Queue[int] = Queue()

    def contender() -> ModelCostKnowledgeGenesis:
        """在独立连接记录后端标识并尝试建立同一创世。"""
        with admin.begin() as conn:
            backends.put(conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one())
            return _ensure(conn, scope)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with admin.connect() as writer, writer.begin() as root, admin.connect() as observer:
            first = _ensure(writer, scope)
            writer_pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            future = pool.submit(contender)
            _await_f0_lock_wait(observer, backends.get(timeout=5), writer_pid)
            assert observer.execute(text(_COUNT), {"tenant": scope[0]}).one() == (0, 0, 0)
            if not winner_commits:
                root.rollback()
        observed = future.result(timeout=5)
    assert (observed == first) is winner_commits
    assert (observed.manifest_root_sha256, observed.commit_sha256) == (first.manifest_root_sha256, first.commit_sha256)
    with admin.begin() as conn:
        assert conn.execute(text(_COUNT), {"tenant": scope[0]}).one() == (1, 1, 0)
        assert _read_stored(conn, scope)[2] == observed.created_at


def test_cost_knowledge_guard_rejects_orphan_genesis_at_commit(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """验证应用权限拒绝，以及真实提交拒绝缺少 Q87 的创世。"""
    admin, app = shadow_v6_pg
    scope = _scope(admin)
    with admin.begin() as conn:
        _install(conn)
        _admit_fixture(conn, scope[0])
    with pytest.raises(DBAPIError, match="permission denied"), app.begin() as conn:
        _ensure(conn, scope)
    with pytest.raises(DBAPIError, match="COST_RESOLUTION_KNOWLEDGE_EXACT_ONE_INVALID"), admin.begin() as conn:
        _ensure(conn, scope)
        assert conn.execute(text("""
            DELETE FROM dayu_platform.cost_resolution_knowledge_heads WHERE tenant_id = :tenant
        """), {"tenant": scope[0]}).rowcount == 1
    with admin.begin() as conn:
        assert conn.execute(text(_COUNT), {"tenant": scope[0]}).one() == (0, 0, 0)


def test_cost_knowledge_genesis_rejects_autocommit(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """在自动提交连接上确认显式外观事务不能写入创世。"""
    admin, _ = shadow_v6_pg
    scope = _scope(admin)
    with admin.begin() as conn:
        _install(conn)
        _admit_fixture(conn, scope[0])
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn, conn.begin():
        with pytest.raises(ModelCostKnowledgeGenesisError, match="GENESIS_CONFLICT"):
            ensure_model_cost_knowledge_genesis(conn, *scope)
    with admin.begin() as conn:
        assert conn.execute(text(_COUNT), {"tenant": scope[0]}).one() == (0, 0, 0)
