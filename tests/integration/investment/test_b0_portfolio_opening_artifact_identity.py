"""在原 P1 隔离 PG16 核验 Q15 的 Funding/Opening 工件引用。

内容和收据均为合成字节。完整 FK 和摘要读回不验证 G02 递归格式、独立资金授权、
O02 发布、O12 开户 owner 或真实资金。测试仅使用固定开户摘要域区分两种哈希。
"""

from hashlib import sha256
from json import dumps
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_b0_portfolio_genesis_foreign_keys import (
    portfolio_genesis_pg as portfolio_genesis_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_ARTIFACT = "dayu_platform.quant_artifacts"
_OPENING_DOMAIN = b"DAYU_SHADOW_OPENING_MANIFEST_V1\0"
_COLUMNS = ("artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version", "state")
_OPENING_FIELDS = (
    "tenant_id",
    "experiment_id",
    "experiment_version",
    "experiment_config_sha256",
    "arm_id",
    "arm_code",
    "portfolio_id",
    "portfolio_version",
)
_SELECT_ARTIFACT = text(f"""
    SELECT * FROM {_ARTIFACT}
    WHERE tenant_id=:tenant_id AND artifact_id=:artifact_id AND artifact_version=:artifact_version
""")


def _artifact_values(row: dict[str, SqlScalar], label: str) -> dict[str, SqlScalar]:
    """从固定 Q15 列提取完整 typed Q02 身份。"""
    return {
        "tenant_id": row["tenant_id"],
        **{column: row[f"{label}_artifact_state" if column == "state" else f"{label}_{column}"] for column in _COLUMNS},
    }


def _artifact_row(connection: Connection, row: dict[str, SqlScalar], label: str) -> dict[str, SqlScalar]:
    """读取固定工件键并核对完整身份，行缺失或身份失配时抛异常。"""
    expected = _artifact_values(row, label)
    actual = dict(connection.execute(_SELECT_ARTIFACT, expected).mappings().one())
    assert all(actual[key] == value for key, value in expected.items())
    return actual


def _opening_for_portfolio(
    connection: Connection, portfolio: dict[str, SqlScalar], template: dict[str, SqlScalar]
) -> dict[str, SqlScalar]:
    """为本合成组合生成独立工件及其两种摘要，使用的 JSON 不构成 G02 payload。"""
    bytes_for_fixture = dumps(
        {
            "synthetic_opening_scope": {key: str(portfolio[key]) for key in _OPENING_FIELDS},
            "synthetic_funding_sha256": portfolio["funding_artifact_content_sha256"],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    artifact_id = uuid4()
    content_hash = sha256(bytes_for_fixture).hexdigest()
    manifest_hash = sha256(_OPENING_DOMAIN + bytes_for_fixture).hexdigest()
    genesis._insert(
        connection,
        _ARTIFACT,
        {
            **template,
            "artifact_id": artifact_id,
            "artifact_content_sha256": content_hash,
            "inline_bytes": bytes_for_fixture,
        },
    )
    return {
        **portfolio,
        "opening_artifact_id": artifact_id,
        "opening_artifact_content_sha256": content_hash,
        "opening_manifest_sha256": manifest_hash,
    }


@pytest.mark.parametrize(
    ("label", "mismatch"),
    [
        (label, mismatch)
        for label in ("funding", "opening")
        for mismatch in ("digest", "schema", "schema-version", "state")
    ],
)
def test_q15_original_typed_artifact_fks_require_exact_identity(
    portfolio_genesis_pg: Engine,
    label: str,
    mismatch: str,
) -> None:
    """保持 Q15 本地类型合法，逐项断开被引用的 Q02 摘要、模式、版本或阶段。"""
    engine = portfolio_genesis_pg
    portfolio, receipt = genesis._parents_and_genesis(engine)
    source = _artifact_values(portfolio, label)
    updates: dict[str, dict[str, SqlScalar]] = {
        "digest": {"artifact_content_sha256": phase._named_digest(f"fixture-wrong-{label}")},
        "schema": {"schema_name": "fixture.different"},
        "schema-version": {"schema_version": 2},
        "state": {"state": "VERIFIED", "row_version": 1, "sealed_at": None},
    }
    changes = updates[mismatch]
    constraint = "fk_portfolio_funding_typed" if label == "funding" else "fk_portfolio_opening_manifest_typed"
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, portfolio["tenant_id"])
        original = _artifact_row(connection, portfolio, label)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            assignments = ", ".join(f"{column}=:new_{column}" for column in changes)
            observed = (
                connection.execute(
                    text(f"""
                    UPDATE {_ARTIFACT} SET {assignments}
                    WHERE tenant_id=:tenant_id AND artifact_id=:artifact_id AND artifact_version=:artifact_version
                    RETURNING *
                """),
                    {**source, **{f"new_{column}": value for column, value in changes.items()}},
                )
                .mappings()
                .one()
            )
            assert dict(observed) == {**original, **changes}
            genesis._insert(connection, genesis._PORTFOLIO, portfolio)
        genesis._assert_fk(error.value, constraint)
        assert genesis._count_pair(connection, portfolio) == (0, 0)
        assert _artifact_row(connection, portfolio, label) == original
        genesis._insert(connection, genesis._PORTFOLIO, portfolio)
        genesis._insert(connection, genesis._RECEIPT, receipt)
    with engine.connect() as reader:
        phase.snapshots._set_tenant(reader, portfolio["tenant_id"])
        assert genesis._count_pair(reader, portfolio) == (1, 1)
        assert dict(reader.execute(genesis._READ_PORTFOLIO, portfolio).mappings().one()) == portfolio
        assert _artifact_row(reader, portfolio, label) == original


def test_q15_shared_funding_and_separate_opening_identities_for_three_arms(
    portfolio_genesis_pg: Engine,
) -> None:
    """独立读回同一资金引用、三个臂各自的开户工件以及域分离的合成摘要。"""
    engine = portfolio_genesis_pg
    portfolio, receipt = genesis._parents_and_genesis(engine)
    experiment = {key: portfolio[key] for key in phase._EXPERIMENT_KEY}
    persisted = []
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, portfolio["tenant_id"])
        opening_template = _artifact_row(connection, portfolio, "opening")
        for code in ("Q0", "A1", "A2"):
            if code == "Q0":
                scoped = portfolio
            else:
                arm = {**phase._arm(experiment), "arm_code": code, "cost_allocation_weight_ppm": 0}
                phase._insert(connection, phase._ARMS, arm)
                scoped = {
                    **portfolio,
                    "arm_id": arm["arm_id"],
                    "arm_code": code,
                    "portfolio_id": uuid4(),
                    "portfolio_sha256": phase._named_digest(f"opening-identity-{code}"),
                }
            opening = _opening_for_portfolio(connection, scoped, opening_template)
            genesis._insert(connection, genesis._PORTFOLIO, opening)
            genesis._insert(
                connection,
                genesis._RECEIPT,
                {**receipt, **{key: opening[key] for key in genesis._IDENTITY}, "projection_receipt_id": uuid4()},
            )
            persisted.append(opening)
        assert genesis._count_pair(connection, portfolio) == (3, 3)
        genesis._assert_absent(engine, portfolio)

    with engine.connect() as reader:
        phase.snapshots._set_tenant(reader, portfolio["tenant_id"])
        assert genesis._count_pair(reader, portfolio) == (3, 3)
        funding_ids = set()
        opening_ids = set()
        manifest_hashes = set()
        portfolio_ids = set()
        for expected in persisted:
            actual = dict(reader.execute(genesis._READ_PORTFOLIO, expected).mappings().one())
            assert actual == expected
            funding = _artifact_row(reader, actual, "funding")
            opening = _artifact_row(reader, actual, "opening")
            for artifact in (funding, opening):
                inline = artifact["inline_bytes"]
                proof = artifact["producer_receipt_bytes"]
                assert type(inline) is bytes and type(proof) is bytes
                assert sha256(inline).hexdigest() == artifact["artifact_content_sha256"]
                assert sha256(proof).hexdigest() == artifact["producer_receipt_sha256"]
                assert proof == b"fixture-only genesis parent"
            opening_bytes = opening["inline_bytes"]
            assert type(opening_bytes) is bytes
            assert sha256(_OPENING_DOMAIN + opening_bytes).hexdigest() == actual["opening_manifest_sha256"]
            assert actual["opening_manifest_sha256"] != opening["artifact_content_sha256"]
            reader.execute(genesis._READ_PAIR, actual).one()
            funding_ids.add(funding["artifact_id"])
            opening_ids.add(opening["artifact_id"])
            manifest_hashes.add(actual["opening_manifest_sha256"])
            portfolio_ids.add(actual["portfolio_id"])
        assert len(funding_ids) == 1
        assert len(opening_ids) == len(manifest_hashes) == len(portfolio_ids) == 3
        assert {row["arm_code"] for row in persisted} == {"Q0", "A1", "A2"}
