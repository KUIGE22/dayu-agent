"""用冻结 PostgreSQL 守卫和规范字节建立零调用成本截面夹具。"""

from datetime import datetime
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from dayu.investment.storage._model_cost_knowledge import ensure_model_cost_knowledge_genesis
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_native_cost_population as native
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_Row = dict[str, SqlScalar]
_TRIGGERS_SHA = "697d73e69deea2b58233f94d95b17eaa0ccc9dec5a78af340ddac949ab44f1a5"
_COST_CONTENT_FIELDS = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "cost_set_id",
    "cost_set_version", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_commit_ordinal",
    "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256",
    "horizon_id", "evaluation_version", "idempotency_request_id", "request_identity_sha256", "cost_cutoff_at",
    "cost_base_currency", "cost_allocation_policy_version", "cost_allocation_policy_sha256",
    "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256",
    "expected_invocation_count", "invocation_population_manifest_root_sha256", "expected_entry_count",
    "total_effective_cost_minor", "entry_manifest_root_sha256",
)
_SET_CONTENT = text("SELECT dayu_platform.model_cost_set_preimage_v1(" + ", ".join(
    f":{field}" for field in _COST_CONTENT_FIELDS
) + ")")
_REQUEST = text("""
    SELECT dayu_platform.model_cost_request_preimage_v1(
        :tenant_id, :experiment_id, :experiment_version, :horizon_id, :evaluation_version, :idempotency_request_id
    )
""")
_GUARD_TABLES = tuple(name.encode() for name in (
    "agent_research_invocations", "cost_resolution_knowledge_heads", "experiment_cost_allocation_entries",
    "experiment_cost_allocation_sets", "model_cost_knowledge_cuts", "model_cost_set_entries", "model_cost_sets",
    "model_invocation_cost_resolutions", "quant_decision_batches", "quant_experiment_arms", "quant_experiment_units",
    "quant_experiments",
))
_READ_COST_SET = text(f"""
    SELECT s.*
    FROM dayu_platform.common_outcome_snapshots o
    JOIN dayu_platform.model_cost_sets s USING (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256, horizon_id,
        cost_cutoff_at, cost_set_id, cost_set_version, cost_set_sha256, evaluation_version
    )
    JOIN dayu_platform.model_cost_knowledge_cuts c USING (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256, horizon_id, cost_cutoff_at,
        cost_set_id, cost_set_version, evaluation_version, idempotency_request_id, request_identity_sha256,
        cost_knowledge_cut_id, cost_knowledge_cut_version, cost_knowledge_cut_sha256,
        cost_knowledge_commit_ordinal, cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256
    )
    JOIN dayu_platform.cost_resolution_knowledge_commits g USING (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256,
        cost_knowledge_commit_ordinal, cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256
    )
    WHERE {native._filter('o', (*native._EXPERIMENT, 'outcome_snapshot_id', 'outcome_snapshot_version',
                                    'outcome_snapshot_sha256'))}
      AND o.cost_set_state='SEALED' AND s.state='SEALED' AND c.cut_observed_at=c.cost_cutoff_at
      AND c.created_at=c.cost_cutoff_at AND g.cost_knowledge_commit_ordinal=0
""")


def install_cost_set_guard(conn: Connection, *, install_genesis_codecs: bool = True) -> None:
    """安装固定归档中的成本编解码器、守卫、两条触发器和最小列权限。"""
    functions = archive._archived_sql(f"{native._CODEC_DIR}/cost-provider-functions.sql", native._FUNCTIONS_SHA)
    end = functions.index(b"CREATE FUNCTION dayu_platform.provider_bill_pending_preimage_v1")
    guard = functions.index(b"CREATE FUNCTION dayu_platform.guard_model_cost_set_relations_v1")
    guard_end = functions.index(b"CREATE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1")
    conn.exec_driver_sql((functions[:end] + functions[guard:guard_end]).decode(), execution_options=archive._NO_PARAMETERS)
    acl = archive._archived_sql(f"{native._CODEC_DIR}/minimum-private-acl.sql", native._ACL_SHA)
    grants = b"\n".join(line for line in acl.splitlines() if (
        line.startswith(b"REVOKE ALL ON FUNCTION dayu_platform.cost_provider_")
        or line.startswith(b"REVOKE ALL ON FUNCTION dayu_platform.model_cost_")
        or line.startswith(b"REVOKE ALL ON FUNCTION dayu_platform.guard_model_cost_set_relations_v1")
        or any(b" ON dayu_platform." + table + b" TO " in line for table in _GUARD_TABLES)
    ))
    conn.exec_driver_sql(grants.decode(), execution_options=archive._NO_PARAMETERS)
    triggers = archive._archived_sql(f"{native._CODEC_DIR}/cost-provider-triggers.sql", _TRIGGERS_SHA)
    conn.exec_driver_sql(b"\n".join(triggers.splitlines()[:2]).decode(), execution_options=archive._NO_PARAMETERS)
    if not install_genesis_codecs:
        return
    knowledge = archive._archived_sql(native._KNOWLEDGE, native._KNOWLEDGE_SHA)
    start = knowledge.index(b"CREATE FUNCTION dayu_platform.knowledge_cost_genesis_root_preimage_v1")
    end = knowledge.index(b"CREATE FUNCTION dayu_platform.knowledge_cost_manifest_preimage_v1")
    conn.exec_driver_sql(knowledge[start:end].decode(), execution_options=archive._NO_PARAMETERS)


def empty_cost_set_rows(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> tuple[_Row, _Row]:
    """从真实 Q86/Q87 和原编码器生成 Q88/Q70 夹具行，Q88 标识与摘要由夹具提供。"""
    tenant, experiment_id, version, config = (experiment[key] for key in native._EXPERIMENT)
    assert isinstance(tenant, UUID) and isinstance(experiment_id, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    conn.execute(text("SELECT pg_catalog.set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant)})
    genesis = ensure_model_cost_knowledge_genesis(conn, tenant, experiment_id, version, config)
    authority: _Row = {
        **experiment, "cost_knowledge_commit_ordinal": 0,
        "cost_knowledge_manifest_root_sha256": genesis.manifest_root_sha256,
        "cost_knowledge_commit_sha256": genesis.commit_sha256,
    }
    cut, allocation = cost_cut_fixture_row(conn, authority, stamp, xid, evaluation=1)
    population = native._population_preimage(conn, cut, [])
    domain, scope, body = population.split(b"\0", maxsplit=2)
    assert domain == native._POPULATION_DOMAIN and body == b'{"declared_count":0,"members":[]}'
    entry = b"\0".join((b"DAYU_MODEL_COST_ENTRY_MANIFEST_V1", scope, body))
    cost: _Row = {
        **{key: value for key, value in cut.items() if key not in ("cut_observed_at", "cut_transaction_snapshot_xid")},
        **allocation, "expected_invocation_count": 0, "expected_entry_count": 0,
        "invocation_population_manifest_root_sha256": sha256(population).hexdigest(),
        "entry_manifest_root_sha256": sha256(entry).hexdigest(), "total_effective_cost_minor": 0,
        "state": "SEALED", "row_version": 1, "created_at": stamp, "sealed_at": stamp,
    }
    content = conn.execute(_SET_CONTENT, cost).scalar_one()
    assert isinstance(content, bytes)
    cost["cost_set_sha256"] = sha256(content).hexdigest()
    return cut, cost


def cost_cut_fixture_row(
    conn: Connection, authority: _Row, stamp: datetime, xid: int, *, evaluation: int,
) -> tuple[_Row, _Row]:
    """将夹具 Q88 绑定到指定真实 Q86，同时按原编解码器生成请求摘要。"""
    allocation = dict(conn.execute(text(f"""
        SELECT horizon_id, cost_base_currency, cost_allocation_policy_version, cost_allocation_policy_sha256,
               cost_recipient_manifest_sha256, shared_pool_recipient_id, shared_pool_recipient_sha256
        FROM dayu_platform.quant_experiments e WHERE {native._filter('e', native._EXPERIMENT)}
    """), authority).mappings().one())
    cut: _Row = {
        **{key: authority[key] for key in (*native._EXPERIMENT, *native._COMMIT)},
        "horizon_id": allocation["horizon_id"], "evaluation_version": evaluation, "idempotency_request_id": uuid4(),
        "cost_set_id": uuid4(), "cost_set_version": 1, "cost_cutoff_at": stamp,
        "cost_knowledge_cut_id": uuid4(), "cost_knowledge_cut_version": 1,
        "cost_knowledge_cut_sha256": sha256(b"fixture.Q88.cut.identity").hexdigest(),
    }
    request = conn.execute(_REQUEST, cut).scalar_one()
    assert isinstance(request, bytes)
    cut["request_identity_sha256"] = sha256(request).hexdigest()
    return {**cut, "cut_observed_at": stamp, "created_at": stamp, "cut_transaction_snapshot_xid": xid}, allocation


def read_empty_cost_set(conn: Connection, snapshot: _Row) -> tuple[UUID, str, str, str, str]:
    """沿完整截面父键读回成本集、知识截点和原提交，并重算规范摘要。"""
    cost = dict(conn.execute(_READ_COST_SET, snapshot).mappings().one())
    population, resolutions = native._read_cost_population_at_cut(conn, cost)
    assert population == native._population_preimage(conn, cost, []) and resolutions == ()
    cost_id = cost["cost_set_id"]
    request_hash, population_hash, entry_hash, set_hash = (cost[field] for field in (
        "request_identity_sha256", "invocation_population_manifest_root_sha256", "entry_manifest_root_sha256",
        "cost_set_sha256",
    ))
    request, content = (conn.execute(query, cost).scalar_one() for query in (_REQUEST, _SET_CONTENT))
    assert isinstance(request, bytes) and isinstance(content, bytes) and isinstance(cost_id, UUID)
    _, scope, body = population.split(b"\0", maxsplit=2)
    expected = (
        sha256(request).hexdigest(), sha256(population).hexdigest(),
        sha256(b"\0".join((b"DAYU_MODEL_COST_ENTRY_MANIFEST_V1", scope, body))).hexdigest(),
        sha256(content).hexdigest(),
    )
    assert (request_hash, population_hash, entry_hash, set_hash) == expected
    return cost_id, *expected
