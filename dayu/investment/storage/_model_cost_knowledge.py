"""在实验所有者事务内核对并建立费用知识创世。"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, text


class ModelCostKnowledgeGenesisError(ValueError):
    """实验父键、费用知识创世或事务准入失配。"""


@dataclass(frozen=True, slots=True)
class ModelCostKnowledgeGenesis:
    """已核验的不可变 Q86 创世摘要和 PostgreSQL 时间。"""

    manifest_root_sha256: str
    commit_sha256: str
    created_at: datetime


_SCOPE = """
tenant_id = :tenant_id AND experiment_id = :experiment_id AND experiment_version = :experiment_version
AND experiment_config_sha256 = :experiment_config_sha256
"""
_PARENT = f"""
SELECT tenant_id, experiment_id, experiment_version, experiment_config_sha256
FROM dayu_platform.quant_experiments WHERE {_SCOPE} AND state <> 'DRAFT'
"""
_LOCK_PARENT = text(f"""
SELECT pg_catalog.pg_current_xact_id()::text FROM ({_PARENT}
    AND pg_catalog.current_setting('transaction_read_only') = 'off'
    AND pg_catalog.current_setting('session_replication_role') = 'origin'
    FOR UPDATE
) AS locked
""")
_READ_GENESIS = text(f"""
WITH scope AS (
    SELECT pg_catalog.jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_heads,
                                          pg_catalog.to_jsonb(e)) AS typed
    FROM ({_PARENT}) AS e
), expected AS (
    SELECT pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_genesis_root_preimage_v1(typed)), 'hex')
               AS root_sha256,
           pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_genesis_commit_preimage_v1(typed)), 'hex')
               AS commit_sha256
    FROM scope
)
SELECT g.created_at, x.root_sha256, x.commit_sha256,
       g.cost_knowledge_commit_ordinal IS NULL AND h.row_version IS NULL
           AND NOT EXISTS (SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits WHERE {_SCOPE})
           AND NOT EXISTS (SELECT 1 FROM dayu_platform.model_invocation_cost_resolutions WHERE {_SCOPE}) AS absent,
       g.cost_knowledge_manifest_root_sha256::text = x.root_sha256
           AND g.cost_knowledge_commit_sha256::text = x.commit_sha256
           AND g.prior_cost_knowledge_commit_ordinal IS NULL
           AND g.prior_cost_knowledge_manifest_root_sha256 IS NULL AND g.prior_cost_knowledge_commit_sha256 IS NULL
           AND g.invocation_id IS NULL AND g.invocation_version IS NULL AND g.invocation_intent_sha256 IS NULL
           AND g.cost_resolution_id IS NULL AND g.cost_resolution_version IS NULL AND g.cost_resolution_sha256 IS NULL
           AND h.row_version = h.head_cost_knowledge_commit_ordinal
           AND (h.row_version > 0 OR (h.updated_at = g.created_at
                AND h.head_cost_knowledge_manifest_root_sha256::text = x.root_sha256
                AND h.head_cost_knowledge_commit_sha256::text = x.commit_sha256)) AS valid
FROM expected x
LEFT JOIN dayu_platform.cost_resolution_knowledge_commits g
  ON g.tenant_id = :tenant_id AND g.experiment_id = :experiment_id AND g.experiment_version = :experiment_version
 AND g.experiment_config_sha256 = :experiment_config_sha256 AND g.cost_knowledge_commit_ordinal = 0
LEFT JOIN dayu_platform.cost_resolution_knowledge_heads h
  ON h.tenant_id = :tenant_id AND h.experiment_id = :experiment_id AND h.experiment_version = :experiment_version
 AND h.experiment_config_sha256 = :experiment_config_sha256
WHERE pg_catalog.pg_current_xact_id_if_assigned()::text = :transaction_id
""")
_CREATE_GENESIS = text("""
WITH genesis AS (
    INSERT INTO dayu_platform.cost_resolution_knowledge_commits (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256, cost_knowledge_commit_ordinal,
        cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256, created_at
    ) VALUES (
        :tenant_id, :experiment_id, :experiment_version, :experiment_config_sha256, 0,
        :root_sha256, :commit_sha256, pg_catalog.transaction_timestamp()
    ) RETURNING tenant_id, experiment_id, experiment_version, experiment_config_sha256,
                cost_knowledge_commit_ordinal, cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256,
                created_at
)
INSERT INTO dayu_platform.cost_resolution_knowledge_heads (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256, head_cost_knowledge_commit_ordinal,
    head_cost_knowledge_manifest_root_sha256, head_cost_knowledge_commit_sha256, row_version, updated_at
)
SELECT tenant_id, experiment_id, experiment_version, experiment_config_sha256, cost_knowledge_commit_ordinal,
       cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256, 0, created_at
FROM genesis RETURNING updated_at
""")
_CONFLICT = "COST_RESOLUTION_KNOWLEDGE_GENESIS_CONFLICT"


def ensure_model_cost_knowledge_genesis(
    connection: Connection, tenant_id: UUID, experiment_id: UUID, experiment_version: int,
    experiment_config_sha256: str,
) -> ModelCostKnowledgeGenesis:
    """在已有 READ COMMITTED 所有者事务中写入或读回同一实验的 Q86/Q87 创世。

    使用已安装的原生创世编解码器。锁定 Q10 后在新语句读取，故等待并发写者提交
    的调用者仍返回同一不可变结果。调用方持有事务并决定提交或回滚。
    """
    if not connection.in_transaction() or connection.get_isolation_level() != "READ COMMITTED":
        raise ModelCostKnowledgeGenesisError(_CONFLICT)
    scope = {
        "tenant_id": tenant_id, "experiment_id": experiment_id, "experiment_version": experiment_version,
        "experiment_config_sha256": experiment_config_sha256,
    }
    transaction_id = connection.execute(_LOCK_PARENT, scope).scalar_one_or_none()
    if transaction_id is None:
        raise ModelCostKnowledgeGenesisError(_CONFLICT)
    existing = connection.execute(_READ_GENESIS, {**scope, "transaction_id": transaction_id}).one_or_none()
    if existing is None:
        raise ModelCostKnowledgeGenesisError(_CONFLICT)
    if existing.valid is True:
        return ModelCostKnowledgeGenesis(existing.root_sha256, existing.commit_sha256, existing.created_at)
    if existing.absent is not True:
        raise ModelCostKnowledgeGenesisError(_CONFLICT)
    created_at = connection.execute(_CREATE_GENESIS, {
        **scope, "root_sha256": existing.root_sha256, "commit_sha256": existing.commit_sha256,
    }).scalar_one()
    return ModelCostKnowledgeGenesis(existing.root_sha256, existing.commit_sha256, created_at)
