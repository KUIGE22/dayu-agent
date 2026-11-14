"""隔离 PG16 上验证 O44 纯规划函数与原 Q74 规范字节。"""

import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID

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

_ROOT = Path(__file__).resolve().parents[3]
_DEPENDENCIES = Path(__file__).with_name("fixtures") / "q15_q74_genesis/o44-pure-dependencies.sql"
_DEPENDENCIES_SHA = "5c097babc1ca69ee10d021db93b7a07e74115fd161da3eed8d3fc7f269f5bc3a"
_SUCCESSOR = _ROOT / "docs/plans/o44-replay-successor-20261114/06-O44-complete-proposed.sql"
_SUCCESSOR_SHA = "1e03ca992ec2db4f431d9ab5941234fe034f7e8261cf6684d847c09a8abc574b"
_PLANNER = "_economic_plan_authority_v1_internal"
_Q74_HASH = "_economic_q074_hash_json_v1_internal"
_OWNER = "dayu_platform_function_owner"
# 每条定义和源文件的 SHA-256 都在夹具中，包括原 01/02/14。
_CALLEE_NAMES = (
    ("quote_pg_retained_canonical_string_v1", "text"),
    ("encode_pg_retained_json_value_v1", "json,integer"),
    ("knowledge_text_json_v1", "text"),
    ("knowledge_int8_json_v1", "bigint"),
    ("knowledge_bpchar_json_v1", "bpchar"),
    ("knowledge_timestamp_json_v1", "timestamptz"),
)
_OPERATION_KEY = "71" * 32
_MANIFEST = '{"purpose":"纯范围夹具","note":"backslash \\\\ and newline\\n"}'.encode("utf-8")
_TIME = datetime(2026, 10, 25, 12, 34, 56, 123456, tzinfo=UTC)
_PG_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
_RUN_PLANNER = text(f"""
    SELECT r.*, dayu_platform.{_Q74_HASH}(r) AS hash_wire
    FROM {genesis._PORTFOLIO} AS p
    CROSS JOIN LATERAL dayu_platform.{_PLANNER}(
        p, CAST(:operation_key AS char(64)), CAST(:operation_kind AS text),
        CAST(:manifest AS bytea), CAST(:operation_time AS timestamptz)
    ) AS r
    WHERE p.tenant_id=:tenant_id AND p.portfolio_id=:portfolio_id AND p.portfolio_version=:portfolio_version
""")
_Q74_COLUMNS = text("""
    SELECT attname::text, pg_catalog.format_type(atttypid, atttypmod)
    FROM pg_catalog.pg_attribute
    WHERE attrelid='dayu_platform.shadow_projection_receipts'::regclass
      AND attnum > 0 AND NOT attisdropped
    ORDER BY attnum
""")
_PLANNER_ACL = text("""
    SELECT r.rolname::text, p.provolatile::text, p.prosecdef, p.proisstrict,
           p.proparallel::text, p.proconfig,
           pg_catalog.has_function_privilege('dayu_platform_app',p.oid,'EXECUTE'),
           pg_catalog.has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE'),
           pg_catalog.has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE'),
           ARRAY(SELECT g.grantee FROM pg_catalog.aclexplode(p.proacl) AS g ORDER BY g.grantee)
    FROM pg_catalog.pg_proc AS p JOIN pg_catalog.pg_roles AS r ON r.oid=p.proowner
    WHERE p.oid=CAST(:function AS regprocedure)
""")


def _pinned(path: Path, digest: str) -> bytes:
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == digest
    return raw


def _statement(payload: bytes, name: str) -> str:
    target = f"dayu_platform.{name}".encode()
    start = b"CREATE FUNCTION " + target + b"("
    matches = tuple(re.finditer(rb"(?m)^" + re.escape(start), payload))
    assert len(matches) == 1
    begin = matches[0].start()
    tag = re.search(rb"\bAS (\$[A-Za-z0-9_]+\$)", payload[begin:])
    assert tag is not None
    end = payload.index(tag[1] + b";", begin + tag.end()) + len(tag[1]) + 1
    alter, revoke = payload[end:].splitlines()[1:3]
    assert alter.startswith(b"ALTER FUNCTION " + target + b"(") and alter.endswith(b";")
    assert revoke.startswith(b"REVOKE ALL ON FUNCTION " + target + b"(") and revoke.endswith(b";")
    end += 1 + len(alter) + 1 + len(revoke)
    return payload[begin:end].decode("utf-8")


@pytest.fixture(scope="module")
def economic_planner_pg(portfolio_genesis_pg: Engine) -> Engine:
    dependencies = _pinned(_DEPENDENCIES, _DEPENDENCIES_SHA)
    candidate = _pinned(_SUCCESSOR, _SUCCESSOR_SHA)
    with portfolio_genesis_pg.begin() as conn:
        conn.exec_driver_sql("CREATE ROLE dayu_platform_system_executor NOLOGIN NOINHERIT NOBYPASSRLS")
        conn.exec_driver_sql(dependencies.decode("utf-8"), execution_options={"no_parameters": True})
        for name, args in _CALLEE_NAMES:
            signature = f"dayu_platform.{name}({args})"
            conn.exec_driver_sql(f"ALTER FUNCTION {signature} OWNER TO {_OWNER}")
            conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        conn.exec_driver_sql(_statement(candidate, _PLANNER), execution_options={"no_parameters": True})
    return portfolio_genesis_pg


def _canonical(value: object, *, sorted_keys: bool = True) -> bytes:
    return json.dumps(value, sort_keys=sorted_keys, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _domain_hash(domain: str, value: bytes) -> str:
    return sha256(domain.encode("ascii") + b"\x00" + value).hexdigest()


def _epoch_microseconds(value: datetime) -> str:
    delta = value - _PG_EPOCH
    return str((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


def _wire_value(value: SqlScalar) -> str | int | None:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return _epoch_microseconds(value)
    assert value is None or type(value) is int or type(value) is str
    return value


def _expected_q74(
    portfolio: dict[str, SqlScalar],
    kind: str,
    columns: tuple[tuple[str, str], ...],
) -> tuple[dict[str, SqlScalar], bytes]:
    identity = {name: portfolio[name] for name in genesis._IDENTITY}
    scope = {name: _wire_value(value) for name, value in identity.items()}
    scope_wire = _canonical(scope)
    business = _domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", _MANIFEST)
    if kind == "ECONOMIC_GENESIS":
        seed = scope_wire + b":ECONOMIC_GENESIS"
        ordinal = 0
        prior: tuple[SqlScalar, ...] = (None, None, None)
        root = _domain_hash("DAYU_ECONOMIC_GENESIS_MANIFEST_V1", seed)
        commit = _domain_hash("DAYU_ECONOMIC_GENESIS_COMMIT_V1", seed)
    else:
        prior = tuple(portfolio[name] for name in genesis._HEAD)
        assert type(prior[0]) is int
        ordinal = prior[0] + 1
        root = _domain_hash(
            "DAYU_ECONOMIC_MANIFEST_ROOT_V1",
            _canonical(
                [scope, *prior, _OPERATION_KEY, kind, business, _epoch_microseconds(_TIME)],
            ),
        )
        commit = _domain_hash(
            "DAYU_ECONOMIC_COMMIT_V1",
            _canonical(
                [scope, ordinal, root, _OPERATION_KEY, kind, business],
            ),
        )
    uuid_seed = scope_wire + b":" + _OPERATION_KEY.encode("ascii") + b":ECONOMIC_COMMIT"
    id_bytes = bytearray.fromhex(_domain_hash("DAYU_ECONOMIC_UUID8_V1", uuid_seed)[:32])
    id_bytes[6] = (id_bytes[6] & 0x0F) | 0x80
    id_bytes[8] = (id_bytes[8] & 0x3F) | 0x80
    expected: dict[str, SqlScalar] = {
        **dict.fromkeys(name for name, _ in columns),
        **identity,
        **dict(zip(genesis._PRIOR, prior, strict=True)),
        "projection_receipt_id": UUID(bytes=bytes(id_bytes)),
        "projection_receipt_version": 1,
        "subject_kind": "ECONOMIC_COMMIT",
        "economic_operation_key_sha256": _OPERATION_KEY,
        "economic_commit_ordinal": ordinal,
        "economic_manifest_root_sha256": root,
        "economic_commit_sha256": commit,
        "authority_commit_ordinal": ordinal,
        "authority_manifest_root_sha256": root,
        "authority_commit_sha256": commit,
        "economic_operation_kind": kind,
        "economic_business_manifest_sha256": business,
        "observed_row_version": ordinal,
        "observed_projection_sha256": root,
        "observed_at": _TIME,
        "created_at": _TIME,
    }
    wire = _canonical(
        [
            {"name": name, "sql_type": sql_type, "value": _wire_value(expected[name])}
            for name, sql_type in columns
            if name != "projection_receipt_sha256"
        ],
        sorted_keys=False,
    )
    expected["projection_receipt_sha256"] = _domain_hash("DAYU_SHADOW_PROJECTION_RECEIPT_V1", wire)
    return expected, wire


def _planner_acl(conn: Connection) -> None:
    signature = f"dayu_platform.{_PLANNER}(dayu_platform.shadow_portfolios,character,text,bytea,timestamptz)"
    assert tuple(conn.execute(_PLANNER_ACL, {"function": signature}).one()) == (
        _OWNER,
        "i",
        True,
        False,
        "u",
        ["search_path=pg_catalog, dayu_platform", "row_security=on", "TimeZone=UTC"],
        False,
        False,
        False,
        [
            conn.exec_driver_sql(
                "SELECT oid FROM pg_catalog.pg_roles WHERE rolname='dayu_platform_function_owner'"
            ).scalar_one()
        ],
    )


def _retained_portfolio(engine: Engine) -> dict[str, SqlScalar]:
    portfolio, historical = genesis._parents_and_genesis(engine)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, portfolio["tenant_id"])
        genesis._insert(writer, genesis._PORTFOLIO, portfolio)
        genesis._insert(writer, genesis._RECEIPT, historical)
    return portfolio


@pytest.mark.parametrize("kind", ("ECONOMIC_GENESIS", "OPENING"))
def test_o44_pure_planner_preserves_canonical_bytes(economic_planner_pg: Engine, kind: str) -> None:
    portfolio = _retained_portfolio(economic_planner_pg)
    with economic_planner_pg.begin() as reader:
        phase.snapshots._set_tenant(reader, portfolio["tenant_id"])
        _planner_acl(reader)
        columns = tuple(
            (
                name,
                sql_type.replace("character varying", "varchar")
                .replace("character", "char")
                .replace("timestamp with time zone", "timestamptz"),
            )
            for name, sql_type in reader.execute(_Q74_COLUMNS)
        )
        assert len(columns) == 52
        expected, wire = _expected_q74(portfolio, kind, columns)
        for setting in ("SET LOCAL bytea_output='hex'", "SET LOCAL bytea_output='escape'"):
            reader.exec_driver_sql(setting)
            result = dict(
                reader.execute(
                    _RUN_PLANNER,
                    {
                        **portfolio,
                        "operation_key": _OPERATION_KEY,
                        "operation_kind": kind,
                        "manifest": _MANIFEST,
                        "operation_time": _TIME,
                    },
                )
                .mappings()
                .one()
            )
            assert result.pop("hash_wire").encode("utf-8") == wire
            assert result == expected
        assert genesis._count_pair(reader, portfolio) == (1, 1)


def test_o44_pure_planner_rejects_null_operation_kind(economic_planner_pg: Engine) -> None:
    """NULL discriminator must fail before a Q74 plan is returned."""
    portfolio = _retained_portfolio(economic_planner_pg)
    with economic_planner_pg.begin() as reader:
        phase.snapshots._set_tenant(reader, portfolio["tenant_id"])
        with pytest.raises(DBAPIError) as invalid, reader.begin_nested():
            reader.execute(
                _RUN_PLANNER,
                {
                    **portfolio,
                    "operation_key": _OPERATION_KEY,
                    "operation_kind": None,
                    "manifest": _MANIFEST,
                    "operation_time": _TIME,
                },
            ).one()
        phase._assert_check(invalid.value, "ECONOMIC_COMMIT_CHAIN_INVALID")
        assert genesis._count_pair(reader, portfolio) == (1, 1)
