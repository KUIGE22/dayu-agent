"""在原 P1 隔离库回读冻结 PRIMARY 调用总体及费用知识截点。"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration

_CODEC_DIR = "full88-cost-provider-two-family-literal-completion-20261024"
_FUNCTIONS_SHA = "7ea697e68bf0316097ea0bd81d6ae13f310878233cee766a03289a7091e3f427"
_ACL_SHA = "fbf5183323ead7108dd91e13eb6e8723149a6b07ed2e2a81081e0867a33ed23d"
_KNOWLEDGE = "full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql"
_KNOWLEDGE_SHA = "a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171"
_GOLDEN = "full88-P2b-model-cost-and-provider-bill-authoring-20261024/NEW-population-nonempty.preimage.bin"
_GOLDEN_SHA = "ea9eb9e3df2a96e6c68a7fdd9e679f9533ab4b37a9c21eb5da573bb15ea51926"
_PRIMARY_INVALID = "COST_SET_PRIMARY_ACCOUNTING_UNIVERSE_INVALID"
_CUT_INVALID = "COST_RESOLUTION_KNOWLEDGE_CUT_INVALID"
_REQUEST_INVALID = "COST_SET_REQUEST_IDENTITY_CONFLICT"
_CURRENCY_INVALID = "COST_SET_BASE_CURRENCY_MISMATCH"
_POPULATION_DOMAIN = b"DAYU_MODEL_COST_INVOCATION_POPULATION_V1"
_EXPERIMENT = phase._EXPERIMENT_KEY
_UNIT = phase._UNIT_KEY
_BATCH = phase._BATCH_KEY
_INVOCATION = ("invocation_id", "invocation_version", "intent_sha256")
_PRICING = (
    "model_policy_version", "pricing_snapshot_id", "pricing_snapshot_version", "pricing_snapshot_sha256",
    "provider_billing_account_id", "provider_account_version", "provider_account_digest", "route_digest",
    "logical_model", "physical_model",
)
_COMMIT = ("cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256")
_RESOLUTION = ("cost_resolution_id", "cost_resolution_version", "cost_resolution_sha256")
_CUT = ("cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_cut_sha256")
_SCOPE_FIELDS = (
    ("tenant_id", "uuid", "uuid"), ("experiment_id", "uuid", "uuid"),
    ("experiment_version", "bigint", "i64"), ("experiment_config_sha256", "char(64)", "bpchar"),
    ("cost_set_id", "uuid", "uuid"), ("cost_set_version", "bigint", "i64"),
    ("horizon_id", "varchar(48)", "text"), ("evaluation_version", "bigint", "i64"),
    ("cost_cutoff_at", "timestamptz", "timestamp"),
)


def _qualified(alias: str, keys: tuple[str, ...]) -> str:
    """参数为固定 SQL 别名和列名。返回限定列组，调用方提供固定标识符。"""
    return ", ".join(f"{alias}.{key}" for key in keys)


def _filter(alias: str, keys: tuple[str, ...]) -> str:
    """参数为固定 SQL 别名和列名。返回限定的参数谓词，调用方提供固定标识符。"""
    return " AND ".join(f"{alias}.{key}=:{key}" for key in keys)


_SCOPE = text("SELECT '[' || " + " || ',' || ".join(
    f"""'{{"column":"{key}","pg_type":"{pg_type}","value":' ||
       dayu_platform.cost_provider_{codec}_value_json_v1(CAST(:{key} AS {pg_type})) || '}}'"""
    for key, pg_type, codec in _SCOPE_FIELDS
) + " || ']'")
_BATCH_COUNTS = text(f"""
    SELECT b.eligible_unit_count, count(u.unit_id)
    FROM dayu_platform.quant_decision_batches b
    LEFT JOIN dayu_platform.quant_experiment_units u ON
      ROW({_qualified('u', _BATCH)})=ROW({_qualified('b', _BATCH)}) AND u.eligibility_result='ELIGIBLE'
    WHERE {_filter('b', _EXPERIMENT)} AND b.input_state='FROZEN'
    GROUP BY {_qualified('b', _BATCH)}, b.eligible_unit_count
""")
_FROZEN_PRIMARY = text(f"""
    WITH eligible AS (
        SELECT u.* FROM dayu_platform.quant_experiment_units u
        JOIN dayu_platform.quant_decision_batches b USING ({', '.join(_BATCH)})
        WHERE {_filter('u', _EXPERIMENT)} AND b.input_state='FROZEN' AND u.eligibility_result='ELIGIBLE'
    )
    SELECT {_qualified('i', _INVOCATION)}, i.state,
           dayu_platform.model_cost_population_unit_fields_v1({_qualified('u', _UNIT)}) AS unit_fields,
           CASE WHEN i.invocation_id IS NOT NULL THEN dayu_platform.model_cost_population_invocation_fields_v1(
               {_qualified('i', (*_INVOCATION, *_PRICING))}
           ) END AS invocation_fields
    FROM eligible u
    LEFT JOIN dayu_platform.agent_research_invocations i ON
      ROW({_qualified('u', _UNIT)})=ROW({_qualified('i', _UNIT)}) AND i.role='PRIMARY'
    ORDER BY pg_catalog.convert_to(
        dayu_platform.model_cost_population_unit_fields_v1({_qualified('u', _UNIT)}), 'UTF8'
    )
""")
_PERSISTED_CUT = text(f"""
    SELECT c.*, e.cost_base_currency, pg_catalog.encode(pg_catalog.sha256(
               dayu_platform.model_cost_request_preimage_v1(c.tenant_id, c.experiment_id, c.experiment_version,
                   c.horizon_id, c.evaluation_version, c.idempotency_request_id)
           ), 'hex') AS expected_request
    FROM dayu_platform.model_cost_knowledge_cuts c
    JOIN dayu_platform.cost_resolution_knowledge_commits k USING ({', '.join((*_EXPERIMENT, *_COMMIT))})
    JOIN dayu_platform.quant_experiments e USING ({', '.join(_EXPERIMENT)})
    JOIN dayu_platform.cost_resolution_knowledge_heads h USING ({', '.join(_EXPERIMENT)})
    WHERE {_filter('c', (*_EXPERIMENT, *_CUT))} AND e.state <> 'DRAFT' AND e.horizon_id=c.horizon_id
      AND c.cost_cutoff_at=c.cut_observed_at AND c.cut_observed_at=c.created_at
      AND c.cost_knowledge_commit_ordinal <= h.head_cost_knowledge_commit_ordinal
""")
_LATEST_RESOLUTION = text(f"""
    WITH bounded AS (
        SELECT r.*, max(r.cost_resolution_version) OVER () AS latest_version,
               max(r.cost_knowledge_commit_ordinal) OVER () AS latest_ordinal
        FROM dayu_platform.model_invocation_cost_resolutions r
        WHERE {_filter('r', (*_EXPERIMENT, *_INVOCATION))}
          AND r.cost_knowledge_commit_ordinal <= :cut_ordinal
    )
    SELECT {_qualified('r', (*_RESOLUTION, *_COMMIT))}, r.currency, r.effective_charge_minor,
           r.effective_cost_basis, r.billing_status, r.adjustment_minor
    FROM bounded r
    JOIN dayu_platform.cost_resolution_knowledge_commits k
      USING ({', '.join((*_EXPERIMENT, *_RESOLUTION, *_COMMIT))})
    WHERE r.invocation_id=k.invocation_id AND r.invocation_version=k.invocation_version
      AND r.intent_sha256=k.invocation_intent_sha256
      AND r.cost_resolution_version=r.latest_version AND r.cost_knowledge_commit_ordinal=r.latest_ordinal
""")


def _install_population_codecs(conn: Connection) -> None:
    """参数为隔离管理连接。安装固定的私有编解码器，摘要或原生定义失配时抛异常。"""
    functions = archive._archived_sql(f"{_CODEC_DIR}/cost-provider-functions.sql", _FUNCTIONS_SHA)
    acl = archive._archived_sql(f"{_CODEC_DIR}/minimum-private-acl.sql", _ACL_SHA)
    selected = functions[:functions.index(b"CREATE FUNCTION dayu_platform.model_cost_entry_fields_v1")]
    conn.exec_driver_sql(selected.decode(), execution_options=archive._NO_PARAMETERS)
    revokes = acl.splitlines()[1:12]
    assert all(line.startswith(b"REVOKE ALL ON FUNCTION") for line in revokes)
    conn.exec_driver_sql(b"\n".join(revokes).decode(), execution_options=archive._NO_PARAMETERS)
    knowledge = archive._archived_sql(_KNOWLEDGE, _KNOWLEDGE_SHA)
    start = knowledge.index(b"CREATE FUNCTION dayu_platform.knowledge_cost_genesis_root_preimage_v1")
    end = knowledge.index(b"CREATE FUNCTION dayu_platform.knowledge_cost_manifest_preimage_v1")
    conn.exec_driver_sql(knowledge[start:end].decode(), execution_options=archive._NO_PARAMETERS)


def _read_frozen_primary(conn: Connection, experiment: Row) -> list[Row]:
    """参数为一致快照连接和完整 Q10 键。返回逐单位 PRIMARY 及原字节，漏项或数量失配时拒绝。"""
    counts = conn.execute(_BATCH_COUNTS, experiment).all()
    rows = [dict(row) for row in conn.execute(_FROZEN_PRIMARY, experiment).mappings()]
    if (any(expected != seen for expected, seen in counts)
        or len(rows) != sum(seen for _, seen in counts)
        or any(row["invocation_id"] is None for row in rows)):
        raise ValueError(_PRIMARY_INVALID)
    return rows


def _population_preimage(conn: Connection, cut: Row, members: list[Row]) -> bytes:
    """参数为连接、截点范围及已排序调用。使用原生字段字节组装总体原像，异常字段时拒绝。"""
    scope = conn.execute(_SCOPE, cut).scalar_one()
    assert isinstance(scope, str)
    fragments: list[str] = []
    for ordinal, member in enumerate(members):
        invocation, unit = member["invocation_fields"], member["unit_fields"]
        assert isinstance(invocation, str) and isinstance(unit, str)
        fragments.append(f'{{"invocation_fields":{invocation},"ordinal":{ordinal},"unit_fields":{unit}}}')
    body = f'{{"declared_count":{len(members)},"members":[{",".join(fragments)}]}}'
    return b"\0".join((_POPULATION_DOMAIN, scope.encode("utf-8"), body.encode("utf-8")))


def _read_cost_population_at_cut(
    conn: Connection, identity: Row,
) -> tuple[bytes, tuple[tuple[UUID, Decimal], ...]]:
    """参数为一致快照及完整 Q88 键。返回总体原像与逐调用费用，缺失或交叉知识序时拒绝。"""
    cut = conn.execute(_PERSISTED_CUT, identity).mappings().one_or_none()
    if cut is None:
        raise ValueError(_CUT_INVALID)
    if cut["request_identity_sha256"] != cut["expected_request"]:
        raise ValueError(_REQUEST_INVALID)
    members = _read_frozen_primary(conn, identity)
    return _population_preimage(conn, dict(cut), members), tuple(
        _read_latest_cost(conn, dict(cut), member) for member in members
    )


def _read_latest_cost(conn: Connection, boundary: Row, member: Row) -> tuple[UUID, Decimal]:
    """参数为连接、知识边界及 PRIMARY。返回唯一最新 Q52 的费用，缺失、交叉或币种失配时拒绝。"""
    rows = conn.execute(_LATEST_RESOLUTION, {
        **boundary, **member, "cut_ordinal": boundary["cost_knowledge_commit_ordinal"],
    }).mappings().all()
    if len(rows) != 1:
        raise ValueError(_CUT_INVALID)
    resolution = rows[0]
    if resolution["currency"] != boundary["cost_base_currency"]:
        raise ValueError(_CURRENCY_INVALID)
    invocation_id, amount = member["invocation_id"], resolution["effective_charge_minor"]
    assert isinstance(invocation_id, UUID) and isinstance(amount, Decimal)
    return invocation_id, amount


def _seed_knowledge_genesis(conn: Connection, unit: Row) -> None:
    """参数为连接和实验单位键。写入按原生编解码器推导的合成 Q86/Q87 创世，失败时传播异常。"""
    columns = ", ".join(_EXPERIMENT)
    conn.execute(text(f"""
        WITH scope AS (
            SELECT {columns}, pg_catalog.transaction_timestamp() AS stamp,
                   pg_catalog.jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_heads,
                       pg_catalog.to_jsonb(e)) AS typed
            FROM dayu_platform.quant_experiments e WHERE {_filter('e', _EXPERIMENT)}
        ), genesis AS (
            INSERT INTO dayu_platform.cost_resolution_knowledge_commits ({columns}, {', '.join(_COMMIT)}, created_at)
            SELECT {columns}, 0,
                   pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_genesis_root_preimage_v1(typed)), 'hex'),
                   pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_cost_genesis_commit_preimage_v1(typed)), 'hex'),
                   stamp FROM scope
            RETURNING *
        )
        INSERT INTO dayu_platform.cost_resolution_knowledge_heads (
            {columns}, {', '.join(f'head_{key}' for key in _COMMIT)}, row_version, updated_at
        )
        SELECT {columns}, {', '.join(_COMMIT)}, 0, created_at FROM genesis
    """), unit)


def _assert_population_golden(conn: Connection) -> None:
    """参数为安装原生编解码器的连接。与独立归档向量比较非空总体全字节，漂移时抛断言。"""
    one = UUID(int=1)
    sha = "a" * 64
    fields: Row = {
        **dict.fromkeys(("tenant_id", "experiment_id", "cost_set_id", "decision_batch_id", "unit_id",
                         "candidate_id", "security_id", "invocation_id", "pricing_snapshot_id",
                         "provider_billing_account_id"), one),
        **dict.fromkeys(("experiment_version", "cost_set_version", "evaluation_version", "decision_batch_version",
                         "unit_version", "invocation_version", "model_policy_version", "pricing_snapshot_version",
                         "provider_account_version"), 1),
        **dict.fromkeys(("experiment_config_sha256", "decision_batch_sha256", "unit_sha256", "intent_sha256",
                         "pricing_snapshot_sha256", "provider_account_digest", "route_digest"), sha),
        "horizon_id": "H0", "logical_model": "SYNTHETIC", "physical_model": "SYNTHETIC",
        "cost_cutoff_at": datetime(2000, 1, 1, tzinfo=UTC) - timedelta(microseconds=1),
    }
    unit = ", ".join(f":{key}" for key in _UNIT)
    invocation = ", ".join(f":{key}" for key in (*_INVOCATION, *_PRICING))
    member = dict(conn.execute(text(f"""
        SELECT dayu_platform.model_cost_population_unit_fields_v1({unit}) AS unit_fields,
               dayu_platform.model_cost_population_invocation_fields_v1({invocation}) AS invocation_fields
    """), fields).mappings().one())
    expected = archive._archived_sql(_GOLDEN, _GOLDEN_SHA)
    actual = _population_preimage(conn, fields, [member])
    assert actual == expected and sha256(actual).hexdigest() == _GOLDEN_SHA


def test_frozen_cost_population_counts_real_primary_without_inventing_resolution(
    shadow_v6_pg: tuple[Engine, Engine],
) -> None:
    """参数为原 P1 隔离引擎。验证真实 PRIMARY 计数、无结算截点拒绝和原像字节，漂移时抛断言。"""
    admin, app = shadow_v6_pg
    with admin.begin() as conn:
        install_fixture_research_routines(conn)
        _install_population_codecs(conn)
    portfolio, opening = genesis._parents_and_genesis(admin)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
        phase._set_batch_phase(conn, unit, "FROZEN")
        _seed_knowledge_genesis(conn, unit)

    reader = admin.execution_options(isolation_level="REPEATABLE READ")
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        _assert_population_golden(conn)
        with pytest.raises(ValueError, match=_PRIMARY_INVALID):
            _read_frozen_primary(conn, unit)

    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    generic = commit_generic_fixture(app, arc)
    assert generic["sink_key_sha256"] == invocation["sink_key_sha256"]

    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        [member] = _read_frozen_primary(conn, unit)
        assert all(member[key] == invocation[key] for key in _INVOCATION)
        assert member["state"] == "BOUND_HOLD_COMMITTED"
        genesis_commit = dict(conn.execute(text(f"""
            SELECT {_qualified('k', (*_EXPERIMENT, *_COMMIT))}, e.cost_base_currency
            FROM dayu_platform.cost_resolution_knowledge_commits k
            JOIN dayu_platform.quant_experiments e USING ({', '.join(_EXPERIMENT)})
            WHERE {_filter('k', _EXPERIMENT)} AND k.cost_knowledge_commit_ordinal=0
        """), unit).mappings().one())
        with pytest.raises(ValueError, match=_CUT_INVALID):
            _read_latest_cost(conn, genesis_commit, member)
        assert conn.execute(text(f"""
            SELECT count(*) FROM dayu_platform.model_invocation_cost_resolutions r
            WHERE {_filter('r', (*_EXPERIMENT, *_INVOCATION))}
        """), invocation).scalar_one() == 0
        with pytest.raises(ValueError, match=_CUT_INVALID):
            _read_cost_population_at_cut(conn, {
                **unit, "cost_knowledge_cut_id": uuid4(), "cost_knowledge_cut_version": 1,
                "cost_knowledge_cut_sha256": "a" * 64,
            })
        assert conn.execute(text(f"""
            SELECT count(*) FROM dayu_platform.model_cost_sets s WHERE {_filter('s', _EXPERIMENT)}
        """), unit).scalar_one() == 0
