"""在原 0008 的独占 PG16 核验 Q15/Q74 创世外键和经济提交链。

夹具保留 Q74 经济提交自身及前序外键。Q74 的 LOT/RESERVATION 外键
P1:2392–2395 需要 Q17/Q18，超出创世分支。直接 SQL 使用合成父行及摘要，
覆盖物理完整性与事务原子性。O12/O44 和首次模拟成交仍需独立验收。
"""

from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).with_name("fixtures") / "q15_q74_genesis" / "p1.sql"
_SOURCE_SHA256 = "e2ba3dc7120b79f207d81a3425751cf10b99beaa05c11f4995a00b1c6ea1d677"
_PORTFOLIO = "dayu_platform.shadow_portfolios"
_RECEIPT = "dayu_platform.shadow_projection_receipts"
_HEAD_FK = "fk_portfolio_economic_head"
_PORTFOLIO_FK = "fk_projection_portfolio"
_AUTHORITY = ("authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256")
_HEAD = ("head_economic_commit_ordinal", "head_economic_manifest_root_sha256", "head_economic_commit_sha256")
_PRIOR = ("prior_commit_ordinal", "prior_manifest_root_sha256", "prior_commit_sha256")
_IDENTITY = (
    "tenant_id",
    "experiment_id",
    "experiment_version",
    "experiment_config_sha256",
    "arm_id",
    "arm_code",
    "portfolio_id",
    "portfolio_version",
    "portfolio_sha256",
)
_READ_PAIR = text(f"""
    SELECT ARRAY[p.experiment_config_sha256::text, p.portfolio_sha256::text,
                 p.head_economic_manifest_root_sha256::text, p.head_economic_commit_sha256::text],
           p.head_economic_commit_ordinal, p.row_version, r.projection_receipt_id,
           r.authority_commit_ordinal, r.economic_commit_ordinal, r.observed_row_version,
           r.prior_commit_ordinal, r.prior_manifest_root_sha256, r.prior_commit_sha256
    FROM {_PORTFOLIO} AS p
    JOIN {_RECEIPT} AS r USING ({", ".join(_IDENTITY)})
    WHERE p.tenant_id=:tenant_id AND p.portfolio_id=:portfolio_id AND p.portfolio_version=:portfolio_version
      AND (p.head_economic_commit_ordinal, p.head_economic_manifest_root_sha256, p.head_economic_commit_sha256)
        = (r.authority_commit_ordinal, r.authority_manifest_root_sha256, r.authority_commit_sha256)
""")
_SCOPE = " AND ".join(f"{column}=:{column}" for column in _IDENTITY)
_READ_PORTFOLIO = text(f"SELECT * FROM {_PORTFOLIO} WHERE {_SCOPE}")
_READ_OPERATION = text(f"""
    SELECT * FROM {_RECEIPT}
    WHERE {_SCOPE} AND subject_kind='ECONOMIC_COMMIT'
      AND economic_operation_key_sha256=:economic_operation_key_sha256
""")
_ANCESTRY = text(f"""
    WITH RECURSIVE chain AS (
        SELECT r.projection_receipt_id, {", ".join(f"r.{column}" for column in (*_AUTHORITY, *_PRIOR))}
        FROM {_PORTFOLIO} AS p JOIN {_RECEIPT} AS r USING ({", ".join(_IDENTITY)})
        WHERE {" AND ".join(f"p.{column}=:{column}" for column in _IDENTITY)}
          AND ROW({", ".join(f"p.{column}" for column in _HEAD)})
            = ROW({", ".join(f"r.{column}" for column in _AUTHORITY)})
          AND r.subject_kind='ECONOMIC_COMMIT'
        UNION ALL
        SELECT r.projection_receipt_id, {", ".join(f"r.{column}" for column in (*_AUTHORITY, *_PRIOR))}
        FROM chain AS c JOIN {_RECEIPT} AS r
          ON ROW({", ".join(f"c.{column}" for column in _PRIOR)})
           = ROW({", ".join(f"r.{column}" for column in _AUTHORITY)})
        WHERE {" AND ".join(f"r.{column}=:{column}" for column in _IDENTITY)}
          AND r.subject_kind='ECONOMIC_COMMIT'
          AND r.authority_commit_ordinal = c.authority_commit_ordinal - 1
    )
    SELECT * FROM chain ORDER BY authority_commit_ordinal DESC
""")
_CAS_HEAD = text(f"""
    UPDATE {_PORTFOLIO}
    SET head_economic_commit_ordinal=:next_ordinal,
        head_economic_manifest_root_sha256=:next_root,
        head_economic_commit_sha256=:next_commit,
        row_version=row_version+1
    WHERE {_SCOPE} AND state='OPEN' AND row_version=:row_version
      AND ROW({", ".join(_HEAD)}) = ROW(:prior_ordinal, :prior_root, :prior_commit)
    RETURNING *
""")


@pytest.fixture(scope="module")
def portfolio_genesis_pg(experiment_phase_pg: tuple[PlatformCluster, Engine]) -> Engine:
    """安装逐记录核对的 P1 片段，哈希失配或 SQL 拒绝时失败。"""
    _, engine = experiment_phase_pg
    content = _SOURCE.read_bytes()
    assert sha256(content).hexdigest() == _SOURCE_SHA256
    with engine.begin() as connection:
        connection.exec_driver_sql(content.decode("utf-8"), execution_options={"no_parameters": True})
    return engine


def _insert(connection: Connection, table: str, row: dict[str, SqlScalar]) -> None:
    """向本夹具的固定表写入一个合成行，数据库失败时传播异常。"""
    assert table in {_PORTFOLIO, _RECEIPT, "dayu_platform.quant_artifacts"}
    columns = ", ".join(row)
    values = ", ".join(f":{name}" for name in row)
    connection.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({values})"), row)


def _typed_artifact(connection: Connection, tenant: UUID, label: str) -> dict[str, SqlScalar]:
    """写入单一合成 SEALED 工件，返回带类型的身份供 Q15 完整外键引用。"""
    artifact_id = uuid4()
    schema_name = {
        "funding": "investment.shadow-funding-snapshot",
        "opening": "investment.shadow-opening-manifest",
    }[label]
    content = f"fixture-only {label}".encode("ascii")
    digest = sha256(content).hexdigest()
    receipt = b"fixture-only genesis parent"
    _insert(
        connection,
        "dayu_platform.quant_artifacts",
        {
            "tenant_id": tenant,
            "artifact_id": artifact_id,
            "artifact_version": 1,
            "artifact_content_sha256": digest,
            "schema_name": schema_name,
            "schema_version": 1,
            "media_type": "application/octet-stream",
            "content_mode": "INLINE",
            "inline_bytes": content,
            "resource_reference_bytes": None,
            "producer_receipt_schema_name": "fixture.genesis",
            "producer_receipt_schema_version": 1,
            "producer_receipt_bytes": receipt,
            "producer_receipt_sha256": sha256(receipt).hexdigest(),
            "state": "SEALED",
            "row_version": 2,
            "created_at": phase._STAMP,
            "sealed_at": phase._STAMP,
        },
    )
    return {
        f"{label}_artifact_id": artifact_id,
        f"{label}_artifact_version": 1,
        f"{label}_artifact_content_sha256": digest,
        f"{label}_schema_name": schema_name,
        f"{label}_schema_version": 1,
        f"{label}_artifact_state": "SEALED",
    }


def _parents_and_genesis(
    engine: Engine, *, existing_tenant: UUID | None = None,
) -> tuple[dict[str, SqlScalar], dict[str, SqlScalar]]:
    """提交合成原 P1 父行与 typed 工件，返回未写入的创世行。"""
    tenant = existing_tenant if existing_tenant is not None else uuid4()
    with engine.begin() as connection:
        if existing_tenant is None:
            connection.execute(
                text("""
                    INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
                    VALUES (:id, :slug, 'Portfolio genesis fixture', 'active')
                """),
                {"id": tenant, "slug": f"portfolio-genesis-{tenant.hex}"},
            )
        phase.snapshots._set_tenant(connection, tenant)
        policy = phase._insert_policy(connection, tenant)
        experiment = phase._insert_experiment(connection, tenant, policy)
        arm = phase._arm(experiment)
        phase._insert(connection, phase._ARMS, arm)
        funding = _typed_artifact(connection, tenant, "funding")
        opening = _typed_artifact(connection, tenant, "opening")
    identity: dict[str, SqlScalar] = {
        **experiment,
        "arm_id": arm["arm_id"],
        "arm_code": arm["arm_code"],
        "portfolio_id": uuid4(),
        "portfolio_version": 1,
        "portfolio_sha256": phase._named_digest("genesis-portfolio"),
    }
    root = phase._named_digest("genesis-manifest")
    commit = phase._named_digest("genesis-commit")
    portfolio = {
        **identity,
        **funding,
        **opening,
        "base_currency": "USD",
        "opening_manifest_sha256": phase._named_digest("genesis-opening"),
        "head_economic_commit_ordinal": 0,
        "head_economic_manifest_root_sha256": root,
        "head_economic_commit_sha256": commit,
        "state": "OPEN",
        "row_version": 0,
        "created_at": phase._STAMP,
    }
    projection = {
        **identity,
        "projection_receipt_id": uuid4(),
        "projection_receipt_version": 1,
        "subject_kind": "ECONOMIC_COMMIT",
        "economic_operation_key_sha256": phase._named_digest("genesis-operation"),
        "economic_commit_ordinal": 0,
        "economic_manifest_root_sha256": root,
        "economic_commit_sha256": commit,
        "authority_commit_ordinal": 0,
        "authority_manifest_root_sha256": root,
        "authority_commit_sha256": commit,
        "economic_operation_kind": "OPENING",
        "economic_business_manifest_sha256": phase._named_digest("genesis-business"),
        "observed_row_version": 0,
        "observed_projection_sha256": phase._named_digest("genesis-projection"),
        "projection_receipt_sha256": phase._named_digest("genesis-receipt"),
        "observed_at": phase._STAMP,
        "created_at": phase._STAMP,
    }
    return portfolio, projection


def _count_pair(connection: Connection, row: dict[str, SqlScalar]) -> tuple[int, int]:
    """按合成租户读回两表行数，数据库失败时传播异常。"""
    counts = connection.execute(
        text(f"""
            SELECT (SELECT count(*) FROM {_PORTFOLIO} WHERE tenant_id=:tenant_id),
                   (SELECT count(*) FROM {_RECEIPT} WHERE tenant_id=:tenant_id)
        """),
        row,
    ).one()
    return counts[0], counts[1]


def _assert_absent(engine: Engine, row: dict[str, SqlScalar]) -> None:
    """从独立连接核验失败提交无任一创世行，残留时抛断言。"""
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, row["tenant_id"])
        assert _count_pair(connection, row) == (0, 0)


def _assert_fk(error: DBAPIError, name: str) -> None:
    """核验提交失败来自精确原 FK，失配时抛断言。"""
    cause = error.orig
    assert isinstance(cause, ForeignKeyViolation)
    assert (cause.sqlstate, cause.diag.constraint_name) == ("23503", name)


def _successor(prior: dict[str, SqlScalar], label: str) -> dict[str, SqlScalar]:
    """从固定前序创建合成后继字段，保持原完整范围。"""
    prior_ordinal = prior["authority_commit_ordinal"]
    assert type(prior_ordinal) is int
    ordinal = prior_ordinal + 1
    root = phase._named_digest(f"{label}-root")
    commit = phase._named_digest(f"{label}-commit")
    return {
        **prior,
        "projection_receipt_id": uuid4(),
        "economic_operation_key_sha256": phase._named_digest(f"{label}-operation"),
        "economic_commit_ordinal": ordinal,
        "economic_manifest_root_sha256": root,
        "economic_commit_sha256": commit,
        "authority_commit_ordinal": ordinal,
        "authority_manifest_root_sha256": root,
        "authority_commit_sha256": commit,
        **{column: prior[source] for column, source in zip(_PRIOR, _AUTHORITY, strict=True)},
        "economic_operation_kind": "FIXTURE_APPEND",
        "economic_business_manifest_sha256": phase._named_digest(f"{label}-business"),
        "observed_row_version": ordinal,
        "observed_projection_sha256": phase._named_digest(f"{label}-projection"),
        "projection_receipt_sha256": phase._named_digest(f"{label}-receipt"),
    }


def _cas_head(
    connection: Connection, portfolio: dict[str, SqlScalar], successor: dict[str, SqlScalar]
) -> dict[str, SqlScalar] | None:
    """核对完整旧头和行版本后推进测试头，失配时返回空，数据库拒绝时传播。"""
    result = (
        connection.execute(
            _CAS_HEAD,
            {
                **portfolio,
                "prior_ordinal": successor["prior_commit_ordinal"],
                "prior_root": successor["prior_manifest_root_sha256"],
                "prior_commit": successor["prior_commit_sha256"],
                "next_ordinal": successor["authority_commit_ordinal"],
                "next_root": successor["authority_manifest_root_sha256"],
                "next_commit": successor["authority_commit_sha256"],
            },
        )
        .mappings()
        .one_or_none()
    )
    return None if result is None else dict(result)


def _advanced_portfolio(portfolio: dict[str, SqlScalar], successor: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """返回测试推进后应保留的完整组合行，初始版本类型错误时抛断言。"""
    version = portfolio["row_version"]
    assert type(version) is int
    return {
        **portfolio,
        **{column: successor[source] for column, source in zip(_HEAD, _AUTHORITY, strict=True)},
        "row_version": version + 1,
    }


def _assert_economic_readback(
    engine: Engine,
    portfolio: dict[str, SqlScalar],
    chain: tuple[dict[str, SqlScalar], ...],
    *,
    operation: dict[str, SqlScalar],
    extra: tuple[dict[str, SqlScalar], ...] = (),
    absent: tuple[dict[str, SqlScalar], ...] = (),
) -> None:
    """从独立事务核验持久头、操作键和逐前序链，任一漂移时抛断言。"""
    with engine.connect() as connection:
        phase.snapshots._set_tenant(connection, portfolio["tenant_id"])
        assert _count_pair(connection, portfolio) == (1, len(chain) + len(extra))
        assert dict(connection.execute(_READ_PORTFOLIO, portfolio).mappings().one()) == portfolio
        expected = [
            tuple(receipt.get(column) for column in ("projection_receipt_id", *_AUTHORITY, *_PRIOR))
            for receipt in chain
        ]
        assert connection.execute(_ANCESTRY, portfolio).all() == expected
        for receipt in (operation, *extra):
            actual = connection.execute(_READ_OPERATION, receipt).mappings().one()
            assert all(actual[column] == value for column, value in receipt.items())
        for receipt in absent:
            assert connection.execute(_READ_OPERATION, receipt).one_or_none() is None


def test_q15_q74_economic_head_cas_and_operation_ancestry(portfolio_genesis_pg: Engine) -> None:
    """证明操作存在与当前头祖先是两个独立事实，并核验错误和回滚。"""
    engine = portfolio_genesis_pg
    genesis_head, genesis = _parents_and_genesis(engine)
    first = _successor(genesis, "first")
    second = _successor(first, "second")
    sibling = _successor(genesis, "sibling")
    first_head = _advanced_portfolio(genesis_head, first)
    second_head = _advanced_portfolio(first_head, second)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, genesis_head["tenant_id"])
        _insert(writer, _PORTFOLIO, genesis_head)
        _insert(writer, _RECEIPT, genesis)
    _assert_economic_readback(engine, genesis_head, (genesis,), operation=genesis, absent=(first,))

    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, genesis_head["tenant_id"])
        _insert(writer, _RECEIPT, first)
        assert _cas_head(writer, genesis_head, first) == first_head
        _assert_economic_readback(engine, genesis_head, (genesis,), operation=genesis, absent=(first,))
    _assert_economic_readback(engine, first_head, (first, genesis), operation=first)

    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, genesis_head["tenant_id"])
        _insert(writer, _RECEIPT, second)
        assert _cas_head(writer, first_head, second) == second_head
        writer.rollback()
    _assert_economic_readback(engine, first_head, (first, genesis), operation=first, absent=(second,))

    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, genesis_head["tenant_id"])
        _insert(writer, _RECEIPT, second)
        assert _cas_head(writer, first_head, second) == second_head
    _assert_economic_readback(engine, second_head, (second, first, genesis), operation=first)

    # 原 P1 允许同一 ordinal 的不同提交。旧操作键仍可定位该行，完整前序链排除它。
    assert sibling["authority_commit_ordinal"] == first["authority_commit_ordinal"]
    assert sibling["authority_commit_sha256"] != first["authority_commit_sha256"]
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, genesis_head["tenant_id"])
        _insert(writer, _RECEIPT, sibling)
        assert _cas_head(writer, genesis_head, sibling) is None
        assert _cas_head(writer, second_head, sibling) is None
    _assert_economic_readback(engine, second_head, (second, first, genesis), operation=first, extra=(sibling,))

    third = _successor(second, "third")
    bad_commit = phase._named_digest("bad-prior-child")
    bad_prior = {
        **third,
        "prior_commit_sha256": phase._named_digest("wrong-prior-commit"),
        "projection_receipt_id": uuid4(),
        "economic_operation_key_sha256": phase._named_digest("bad-prior-operation"),
        "authority_commit_sha256": bad_commit,
        "economic_commit_sha256": bad_commit,
    }
    with pytest.raises(DBAPIError) as error, engine.begin() as writer:
        phase.snapshots._set_tenant(writer, genesis_head["tenant_id"])
        _insert(writer, _RECEIPT, third)
        assert _cas_head(writer, {**second_head, "row_version": 1}, third) is None
        assert _cas_head(writer, second_head, third) == _advanced_portfolio(second_head, third)
        _insert(writer, _RECEIPT, bad_prior)
    _assert_fk(error.value, "fk_economic_commit_prior")
    _assert_economic_readback(
        engine, second_head, (second, first, genesis), operation=first, extra=(sibling,), absent=(third, bad_prior)
    )


@pytest.mark.parametrize("portfolio_first", [True, False], ids=["portfolio-first", "receipt-first"])
def test_q15_q74_genesis_commits_in_both_insert_orders(portfolio_genesis_pg: Engine, portfolio_first: bool) -> None:
    """验证两个写入顺序的事务内暂存及提交后的完整创世配对。"""
    engine = portfolio_genesis_pg
    portfolio, receipt = _parents_and_genesis(engine)
    inserts = [(_PORTFOLIO, portfolio), (_RECEIPT, receipt)]
    if not portfolio_first:
        inserts.reverse()
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, portfolio["tenant_id"])
        _insert(writer, *inserts[0])
        assert _count_pair(writer, portfolio) == ((1, 0) if portfolio_first else (0, 1))
        _insert(writer, *inserts[1])
        assert _count_pair(writer, portfolio) == (1, 1)
        _assert_absent(engine, portfolio)
    with engine.connect() as reader:
        phase.snapshots._set_tenant(reader, portfolio["tenant_id"])
        assert _count_pair(reader, portfolio) == (1, 1)
        assert reader.execute(_READ_PAIR, portfolio).one() == (
            [
                portfolio["experiment_config_sha256"],
                portfolio["portfolio_sha256"],
                portfolio["head_economic_manifest_root_sha256"],
                portfolio["head_economic_commit_sha256"],
            ],
            0,
            0,
            receipt["projection_receipt_id"],
            0,
            0,
            0,
            None,
            None,
            None,
        )


@pytest.mark.parametrize(
    ("table", "index", "fk"),
    [(_PORTFOLIO, 0, _HEAD_FK), (_RECEIPT, 1, _PORTFOLIO_FK)],
    ids=["missing-receipt", "missing-portfolio"],
)
def test_q15_q74_single_half_fails_at_commit(portfolio_genesis_pg: Engine, table: str, index: int, fk: str) -> None:
    """只写一半时验证 INSERT 已成功，COMMIT 由相应延迟 FK 拒绝且未持久化。"""
    engine = portfolio_genesis_pg
    portfolio, receipt = _parents_and_genesis(engine)
    with engine.connect() as connection, connection.begin() as transaction:
        phase.snapshots._set_tenant(connection, portfolio["tenant_id"])
        _insert(connection, table, (portfolio, receipt)[index])
        assert _count_pair(connection, portfolio) == ((1, 0) if index == 0 else (0, 1))
        with pytest.raises(DBAPIError) as error:
            transaction.commit()
        _assert_fk(error.value, fk)
    _assert_absent(engine, portfolio)


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        ("head_economic_manifest_root_sha256", _HEAD_FK),
        ("head_economic_commit_sha256", _HEAD_FK),
        ("portfolio_sha256", _PORTFOLIO_FK),
    ],
)
def test_q15_q74_matching_ids_do_not_mask_wrong_digests(
    portfolio_genesis_pg: Engine, column: str, expected: str
) -> None:
    """两半都存在时，证明端点按全键匹配，提交错误后两行同时回滚。"""
    engine = portfolio_genesis_pg
    portfolio, receipt = _parents_and_genesis(engine)
    wrong = phase._named_digest(f"wrong-{column}")
    if column == "portfolio_sha256":
        receipt[column] = wrong
    else:
        portfolio[column] = wrong
    with engine.connect() as connection, connection.begin() as transaction:
        phase.snapshots._set_tenant(connection, portfolio["tenant_id"])
        # 先登记预期失败侧，保证两个约束都失败时仍可断定首个失败约束。
        inserts = (
            [(_RECEIPT, receipt), (_PORTFOLIO, portfolio)]
            if expected == _PORTFOLIO_FK
            else [(_PORTFOLIO, portfolio), (_RECEIPT, receipt)]
        )
        for table, row in inserts:
            _insert(connection, table, row)
        assert _count_pair(connection, portfolio) == (1, 1)
        with pytest.raises(DBAPIError) as error:
            transaction.commit()
        _assert_fk(error.value, expected)
    _assert_absent(engine, portfolio)


def test_q15_q74_fk_catalog_binds_exact_unique_indexes(portfolio_genesis_pg: Engine) -> None:
    """核验完整源/目标键顺序、约束动作、延迟标志与实际唯一目标索引。"""
    with portfolio_genesis_pg.connect() as connection:
        catalog = connection.execute(
            text("""
                SELECT f.conname::text, f.conrelid::regclass::text, f.confrelid::regclass::text,
                       f.confmatchtype::text, f.confupdtype::text, f.confdeltype::text,
                       f.condeferrable, f.condeferred, f.convalidated,
                       target.conname::text, index_class.relname::text, idx.indisunique, idx.indisvalid,
                       idx.indpred IS NULL, target.condeferrable,
                       ARRAY(SELECT a.attname::text FROM unnest(f.conkey) WITH ORDINALITY AS k(num, ord)
                             JOIN pg_catalog.pg_attribute AS a ON a.attrelid=f.conrelid AND a.attnum=k.num
                             ORDER BY k.ord),
                       ARRAY(SELECT a.attname::text FROM unnest(f.confkey) WITH ORDINALITY AS k(num, ord)
                             JOIN pg_catalog.pg_attribute AS a ON a.attrelid=f.confrelid AND a.attnum=k.num
                             ORDER BY k.ord),
                       ARRAY(SELECT a.attname::text FROM unnest(idx.indkey) WITH ORDINALITY AS k(num, ord)
                             JOIN pg_catalog.pg_attribute AS a ON a.attrelid=f.confrelid AND a.attnum=k.num
                             ORDER BY k.ord)
                FROM pg_catalog.pg_constraint AS f
                JOIN pg_catalog.pg_index AS idx ON idx.indexrelid=f.conindid AND idx.indrelid=f.confrelid
                JOIN pg_catalog.pg_class AS index_class ON index_class.oid=idx.indexrelid
                JOIN pg_catalog.pg_constraint AS target ON target.conrelid=f.confrelid
                                                       AND target.conindid=f.conindid AND target.contype='u'
                WHERE f.contype='f' AND f.conname IN (:head_fk, :portfolio_fk)
                ORDER BY f.conname
            """),
            {"head_fk": _HEAD_FK, "portfolio_fk": _PORTFOLIO_FK},
        ).all()
        head_uq, portfolio_uq = "uq_economic_commit_authority", "uq_portfolio_exact"
        assert catalog == [
            (
                _HEAD_FK,
                _PORTFOLIO,
                _RECEIPT,
                "f",
                "a",
                "r",
                True,
                True,
                True,
                head_uq,
                head_uq,
                True,
                True,
                True,
                False,
                [*_IDENTITY, *_HEAD],
                [*_IDENTITY, *_AUTHORITY],
                [*_IDENTITY, *_AUTHORITY],
            ),
            (
                _PORTFOLIO_FK,
                _RECEIPT,
                _PORTFOLIO,
                "f",
                "a",
                "r",
                True,
                True,
                True,
                portfolio_uq,
                portfolio_uq,
                True,
                True,
                True,
                False,
                list(_IDENTITY),
                list(_IDENTITY),
                list(_IDENTITY),
            ),
        ]
        index = connection.execute(text("""
                SELECT i.indisunique, i.indisvalid, pg_catalog.pg_get_expr(i.indpred, i.indrelid),
                       ARRAY(SELECT a.attname::text FROM unnest(i.indkey) WITH ORDINALITY AS k(num, ord)
                             JOIN pg_catalog.pg_attribute AS a ON a.attrelid=i.indrelid AND a.attnum=k.num
                             ORDER BY k.ord)
                FROM pg_catalog.pg_index AS i
                WHERE i.indexrelid='dayu_platform.uq_economic_operation_commit'::regclass
                  AND i.indrelid='dayu_platform.shadow_projection_receipts'::regclass
            """)).one()
        assert index == (
            True,
            True,
            "((subject_kind)::text = 'ECONOMIC_COMMIT'::text)",
            [*_IDENTITY, "economic_operation_key_sha256"],
        )


def test_q74_economic_operation_index_rejects_duplicate_key(portfolio_genesis_pg: Engine) -> None:
    """换收据 ID 和合法后继提交身份仍不得重用同一经济操作键。"""
    engine = portfolio_genesis_pg
    portfolio, receipt = _parents_and_genesis(engine)
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, portfolio["tenant_id"])
        _insert(connection, _PORTFOLIO, portfolio)
        _insert(connection, _RECEIPT, receipt)
        next_root = phase._named_digest("successor-root")
        next_commit = phase._named_digest("successor-commit")
        duplicate = {
            **receipt,
            "projection_receipt_id": uuid4(),
            "economic_commit_ordinal": 1,
            "authority_commit_ordinal": 1,
            "economic_manifest_root_sha256": next_root,
            "authority_manifest_root_sha256": next_root,
            "economic_commit_sha256": next_commit,
            "authority_commit_sha256": next_commit,
            "prior_commit_ordinal": 0,
            "prior_manifest_root_sha256": receipt["authority_manifest_root_sha256"],
            "prior_commit_sha256": receipt["authority_commit_sha256"],
        }
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            _insert(connection, _RECEIPT, duplicate)
        cause = error.value.orig
        assert isinstance(cause, UniqueViolation)
        assert (cause.sqlstate, cause.diag.constraint_name) == ("23505", "uq_economic_operation_commit")
        assert _count_pair(connection, portfolio) == (1, 1)
