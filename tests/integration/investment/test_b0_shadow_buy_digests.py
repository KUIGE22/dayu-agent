"""用真实 P1 父键和持久请求核对首笔 BUY 的 C0 摘要。"""

from collections.abc import Mapping
from decimal import Decimal
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.contracts.agent_canonical_json import CanonicalInteger, CanonicalRecord, CanonicalValue
from dayu.investment.domain.native_proposal_constructor import (
    PopulationLineInputV1,
    construct_proposal_v1,
    construct_risk_content_v1,
    construct_treatment_content_v1,
)
from dayu.investment.storage._shadow_buy_digests import read_and_verify_single_buy_digests
from tests.integration.investment import test_b0_shadow_buy_population as population
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_PROPOSAL = "trade_proposals"
_LINE = "trade_proposal_lines"
_RISK = "risk_verdicts"
_TREATMENT = "treatment_lines"
_BATCH = "baseline_allocation_batches"
_MEMBER = "baseline_allocation_lines"
_SEAL_ORDER = (_RISK, _LINE, _PROPOSAL)
_DIGEST_ERROR = "SHADOW_BUY_DIGEST_MISMATCH"
_PROPOSAL_SCOPE = "tenant_id=:tenant_id AND proposal_id=:proposal_id AND proposal_version=:proposal_version"
_BASELINE_SCOPE = """
    tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
    AND baseline_version=:baseline_version
"""
_ROOTS = (
    "input_fingerprint", "unit_manifest_root_sha256", "security_manifest_root_sha256",
    "baseline_treatment_root_sha256", "proposal_line_root_sha256",
)
_POLICY = ("policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_COUNTS = ("fallback_count", "cancelled_count", "failed_closed_count", "ineligible_count")
_RISK_INPUT = ("lot_size", "portfolio_snapshot_sha256", "market_snapshot_sha256", "risk_policy_sha256")
_EXPECTED_KEYS = (
    "baseline_allocation_batch_id", "baseline_version", "baseline_sha256",
    "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id",
)
_FIXTURE_TABLES = frozenset((*_SEAL_ORDER, _TREATMENT, _BATCH, _MEMBER))
FixtureValue = SqlScalar | Decimal
FixtureRow = dict[str, FixtureValue]


def _record(row: Mapping[str, FixtureValue], *omit: str) -> CanonicalRecord:
    """编码合成写入端的 C0 声明，夹具类型失配时抛断言。"""
    entries: list[tuple[str, CanonicalValue]] = []
    for key in sorted(set(row) - set(omit), key=str.encode):
        value = row[key]
        if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
            assert value == int(value)
            entries.append((key, CanonicalInteger(str(int(value)))))
        elif isinstance(value, UUID):
            entries.append((key, str(value)))
        else:
            assert value is None or isinstance(value, (str, bool))
            entries.append((key, value))
    return CanonicalRecord(tuple(entries))


def _native_row(conn: Connection, table: str, predicate: str, args: Mapping[str, FixtureValue]) -> FixtureRow:
    """读取恰好一条固定关系的原生行，空或多行时抛 SQLAlchemy 结果异常。"""
    assert table in _FIXTURE_TABLES and predicate in {_PROPOSAL_SCOPE, _BASELINE_SCOPE}
    return dict(conn.execute(text(f"SELECT * FROM dayu_platform.{table} WHERE {predicate}"), args).mappings().one())


def _insert(conn: Connection, table: str, row: FixtureRow) -> None:
    """用实际物理列向固定夹具关系插入一行，约束错误由数据库返回。"""
    assert table in _SEAL_ORDER
    columns = ", ".join(row)
    binds = ", ".join(f":{name}" for name in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{table} ({columns}) VALUES ({binds})"), row)


def _seal_fixture(conn: Connection, source: dict[str, SqlScalar]) -> str:
    """从合成原生父行生成真实 C0 摘要，按原外键顺序封存一条提案和裁决。"""
    proposal = _native_row(conn, _PROPOSAL, _PROPOSAL_SCOPE, source)
    line = _native_row(conn, _LINE, _PROPOSAL_SCOPE, source)
    risk = _native_row(conn, _RISK, _PROPOSAL_SCOPE, source)
    treatment = _native_row(conn, _TREATMENT, _BASELINE_SCOPE, proposal)
    batch = _native_row(conn, _BATCH, _BASELINE_SCOPE, proposal)
    member = _native_row(conn, _MEMBER, _BASELINE_SCOPE, proposal)
    for table in _SEAL_ORDER:
        assert conn.execute(text(f"DELETE FROM dayu_platform.{table} WHERE {_PROPOSAL_SCOPE}"), source).rowcount == 1

    treatment_content = _record(treatment, "created_at", "treatment_line_sha256")
    treatment_sha = construct_treatment_content_v1(treatment_content).sha256
    conn.execute(text(f"""
        UPDATE dayu_platform.treatment_lines SET treatment_line_sha256=:digest WHERE {_BASELINE_SCOPE}
    """), {**proposal, "digest": treatment_sha})
    line["treatment_line_sha256"] = risk["treatment_line_sha256"] = treatment_sha
    seed = _record(proposal, *_ROOTS, "proposal_sha256", "state", "row_version", "created_at",
                   "sealed_at", "expected_line_count")
    anchor = _record(
        {**{key: value for key, value in proposal.items() if key in dict(seed.entries)},
         **{key: batch[key] for key in _POLICY}},
        *_COUNTS, "proposal_id", "proposal_version",
    )
    expected = _record({
        **{key: member[key] for key in _EXPECTED_KEYS},
        "baseline_line_ordinal": member["line_ordinal"], "baseline_line_sha256": member["line_sha256"],
    })
    construction = construct_proposal_v1(anchor, seed, (expected,), (PopulationLineInputV1(
        treatment_content,
        _record(line, "line_sha256", "proposal_sha256", "created_at"),
        _record({key: risk[key] for key in _RISK_INPUT}),
    ),))
    digest = construction.proposal.sha256
    proposal["proposal_sha256"] = line["proposal_sha256"] = risk["proposal_sha256"] = digest
    line["line_sha256"] = risk["proposal_line_sha256"] = construction.ordered_lines[0].sha256
    proposal.update(zip(_ROOTS, (
        construction.input_fingerprint.sha256, construction.manifests.units.sha256,
        construction.manifests.securities.sha256, construction.manifests.baseline_treatment.sha256,
        construction.manifests.lines.sha256,
    ), strict=True))
    risk["verdict_sha256"] = construct_risk_content_v1(
        _record(risk, "verdict_sha256", "created_at"), proposal=construction,
    ).sha256
    for table, row in ((_PROPOSAL, proposal), (_LINE, line), (_RISK, risk)):
        _insert(conn, table, row)
    return digest


@pytest.mark.parametrize("sealed", (True, False), ids=("c0-bytes", "synthetic-placeholder"))
def test_buy_recomputes_digests_from_committed_native_rows(
    shadow_v6_candidate_pg: tuple[Engine, Engine], sealed: bool,
) -> None:
    """从真实签发请求读取完整 C0 输入，验证独立持久行和摘要差异。"""
    admin, app = shadow_v6_candidate_pg
    with admin.begin() as conn:
        population._install(conn)
    params, _ = v6._seed_request(admin, seal_fixture=_seal_fixture if sealed else None)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    tenant, request = params["tenant"], params["request"]
    assert isinstance(tenant, UUID) and isinstance(request, UUID)
    admin.dispose()
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        if sealed:
            rows = read_and_verify_single_buy_digests(conn, tenant, request)
            assert loads(rows.proposal)["proposal_sha256"] == params["proposal_sha"]
            assert tuple(conn.exec_driver_sql(population._WRITE_COUNTS).one()) == (0, 0, 0)
        else:
            with pytest.raises(ValueError, match=_DIGEST_ERROR):
                read_and_verify_single_buy_digests(conn, tenant, request)
    if not sealed:
        return

    with admin.connect() as conn, conn.begin() as transaction:
        # 改变实际 Q42 仍合法的 lot size。原 SQL 人口约束仍成立，C0 摘要必须拒绝。
        assert conn.execute(text("""
            UPDATE dayu_platform.risk_verdicts SET lot_size=2
            WHERE tenant_id=:tenant AND proposal_id=:proposal AND proposal_version=:proposal_version
        """), params).rowcount == 1
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(population._READ, params).one()
        with pytest.raises(ValueError, match=_DIGEST_ERROR):
            read_and_verify_single_buy_digests(conn, tenant, request)
        transaction.rollback()
