"""在原生隔离 PostgreSQL 中核对 O20 纯编码、物理入参和原授权边界。"""

from base64 import b64decode, b64encode
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from pathlib import Path
from typing import TypeAlias
from uuid import UUID

import pytest
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.jobs import JsonScalar
from dayu.investment.storage._q30_dispatch_codec import (
    Q30DispatchProjection,
    decode_q30_dispatch_v1,
    encode_q30_dispatch_v1,
)
from tests.integration.investment import test_b0_staged_o20_issue_send_authority as issue
from tests.integration.investment.test_b0_o44_replay import _NO_PARAMETERS
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar
from tests.investment.test_agent_execution_outcome_contract import _C1_H4_EXTERNAL
from tests.investment.test_q30_dispatch_codec import _GOLDEN, _GOLDEN_SHA256, _document, _golden_projection

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o20-consume-dispatch-codec.sql"
_NAME = "_encode_staged_q30_dispatch_v1"
_OWNER = "dayu_platform_function_owner"
_RELATIONS = (
    "agent_research_invocations", "agent_research_invocation_events", "job_runs", "job_attempts",
    "job_leases", "agent_run_correlations",
)
_SIGNATURE = (
    f"dayu_platform.{_NAME}(dayu_platform.agent_research_invocations,timestamptz,"
    + ",".join(f"dayu_platform.{name}" for name in _RELATIONS[1:]) + ",bigint)"
)
_ARGUMENTS = tuple(f"source_{index}" for index in range(len(_RELATIONS)))
_COMPOSITES = tuple(
    f"pg_catalog.jsonb_populate_record(NULL::dayu_platform.{name}, CAST(:{argument} AS jsonb))"
    for name, argument in zip(_RELATIONS, _ARGUMENTS, strict=True)
)
_CALL = text(
    f"SELECT dayu_platform.{_NAME}({_COMPOSITES[0]},CAST(:occurred AS timestamptz),"
    + ",".join(_COMPOSITES[1:]) + ",CAST(:budget AS bigint))"
)
_PRIMITIVES = {
    "text": "7240967c1127fa5cf8a11eef8274a70ac7a79230947a75ca15089d2e36e68a30",
    "character": "0f9eed1723a4b57ff48de2d2bdc92ef132e1c8a16112ca30a9d5c56d192163fa",
    "integer": "feb40b61defa07340d7b9e15a510c2a25f2e9022b7dc50d2ccb4aa9a61c09fc8",
    "bigint": "feb40b61defa07340d7b9e15a510c2a25f2e9022b7dc50d2ccb4aa9a61c09fc8",
    "timestamptz": "95ea0c23f8acbddd906f2f09527a3a2dbd8627c8ae417c73bf488ec48a119b93",
    "bytea": "3811fd67e4f5418cc71b1ffaf4920b4614cfebc07ee3d26af9f5a3d5aebfe567",
}
_PRIMITIVE_NAMES = {"character": "bpchar", "integer": "int4", "bigint": "int8", "timestamptz": "timestamp"}
_PRIVATE_ACTORS = ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor")
_PREDECESSOR_QUERIES = {
    **issue._CATALOG_CHECKS,
    "schemas": "SELECT oid,nspowner,nspacl::text FROM pg_namespace WHERE nspname='dayu_platform'",
    "default_acl": "SELECT defaclrole,defaclnamespace,defaclobjtype,defaclacl::text FROM pg_default_acl",
}
_INVALID = "STAGED_Q30_DISPATCH_INPUT_INVALID"
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
_FAR_FUTURE_US = "252455616000000000"  # 10000-01-01T00:00:00Z，跨 Python datetime 表示上界。
_FAR_PAST_US = "-63082281600000000"  # 0001-01-01T00:00:00Z。
_Q30_BYTES = frozenset(("event_bytes", "payload_bytes"))
_Catalogue: TypeAlias = dict[str, set[tuple[SqlScalar, ...]]]
_WireRow: TypeAlias = Mapping[str, JsonScalar]


@contextmanager
def _read_only(engine: Engine, *, owner: bool = False) -> Iterator[Connection]:
    """通过引擎开启只读事务并可切换真实私有 owner，数据库拒绝时传播 DBAPIError。"""
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        if owner:
            conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        assert conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
        yield conn


def _catalogue(conn: Connection) -> _Catalogue:
    """从当前连接读取原关系、触发器、例程、约束和 ACL；数据库失败则抛 DBAPIError。"""
    return {key: {tuple(row) for row in conn.exec_driver_sql(query)} for key, query in _PREDECESSOR_QUERIES.items()}


def _catalogue_digest(value: _Catalogue) -> str:
    """为指定目录快照生成可记录的有序审计摘要，值须可表示为文本。"""
    rows = [(key, sorted(repr(row) for row in records)) for key, records in sorted(value.items())]
    return sha256(dumps(rows, ensure_ascii=False).encode()).hexdigest()


def _protected_counts(conn: Connection) -> dict[str, int]:
    """返回固定 O20/账本保护关系的实际行计数，缺表或查询失败时抛 DBAPIError。"""
    return {
        name: int(conn.exec_driver_sql(f"SELECT pg_catalog.count(*) FROM dayu_platform.{name}").scalar_one())
        for name in issue._PROTECTED_TABLES
    }


def _assert_original_primitives(conn: Connection) -> None:
    """核原六标量及独立真实守卫目录，失配抛 AssertionError。"""
    for sql_type, body_sha in _PRIMITIVES.items():
        name = _PRIMITIVE_NAMES.get(sql_type, sql_type)
        assert conn.execute(text("""
            SELECT p.proowner::regrole::text, p.provolatile::text, p.prosecdef,
                   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')), 'hex')
            FROM pg_proc p WHERE p.oid=CAST(:signature AS regprocedure)
        """), {"signature": f"dayu_platform.knowledge_{name}_json_v1({sql_type})"}).one() == (
            _OWNER, "i", True, body_sha,
        )
    with conn.begin_nested():
        conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        conn.exec_driver_sql("SELECT dayu_platform._assert_staged_o20_no_send_guards_v1()")
        conn.exec_driver_sql("RESET ROLE")


def _assert_new_proc(conn: Connection, source: bytes) -> str:
    """核指定 SQL 的唯一私有例程及真实 ACL，返回实际正文摘要；目录漂移时抛断言。"""
    body = source.split(b"$dispatch$")[1]
    expected_sha = sha256(body).hexdigest()
    row = conn.execute(text("""
        SELECT p.proowner::regrole::text, r.rolcanlogin, l.lanname,
               p.prorettype='bytea'::regtype, p.provolatile::text, p.prosecdef, p.proisstrict,
               p.proparallel::text, p.proleakproof, p.proretset, p.proargnames, p.proconfig,
               pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')), 'hex')
        FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner JOIN pg_language l ON l.oid=p.prolang
        WHERE p.oid=CAST(:signature AS regprocedure)
    """), {"signature": _SIGNATURE}).one()
    assert tuple(row) == (
        _OWNER, False, "plpgsql", True, "i", False, False, "u", False, False,
        ["p_inv", "p_occurred_at", "p_issued", "p_job", "p_attempt", "p_historical_lease", "p_arc", "p_max_bytes"],
        ["search_path=pg_catalog, pg_temp", "row_security=on", "TimeZone=UTC"], expected_sha,
    )
    acl = conn.execute(text("""
        SELECT x.grantee::regrole::text, x.grantor::regrole::text, x.privilege_type, x.is_grantable
        FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) x
        WHERE p.oid=CAST(:signature AS regprocedure)
    """), {"signature": _SIGNATURE}).all()
    assert [tuple(item) for item in acl] == [(_OWNER, _OWNER, "EXECUTE", False)]
    for role in _PRIVATE_ACTORS:
        assert conn.execute(text("""
            SELECT pg_catalog.has_function_privilege(:role,CAST(:signature AS regprocedure),'EXECUTE')
        """), {"role": role, "signature": _SIGNATURE}).scalar_one() is False
    return expected_sha


def _native_columns(conn: Connection) -> list[tuple[str, str, int, int, str]]:
    """读取六种 composite 的实际 attname/atttypid/atttypmod，目录形状异常抛断言。"""
    rows = conn.execute(text("""
        SELECT c.relname::text,a.attname::text,a.atttypid::integer,a.atttypmod,
               pg_catalog.format_type(a.atttypid,a.atttypmod)
        FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
        WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:relations)
            AND a.attnum>0 AND NOT a.attisdropped
        ORDER BY c.relname,a.attnum
    """), {"relations": list(_RELATIONS)})
    columns: list[tuple[str, str, int, int, str]] = []
    for table, field, oid, typmod, formatted in rows:
        assert isinstance(table, str) and isinstance(field, str) and isinstance(formatted, str)
        assert type(oid) is int and type(typmod) is int
        columns.append((table, field, oid, typmod, formatted))
    return columns


def _assert_physical_widths(columns: list[tuple[str, str, int, int, str]]) -> None:
    """用冻结文档的字段清单核真实物理类型及宽度，报告每个漏项或变化。"""
    doc = _document()
    outer = doc["fields"]
    assert isinstance(outer, list) and isinstance(source_field := outer[-1], dict)
    assert isinstance(source := source_field["value"], dict) and isinstance(records := source["records"], list)
    sources = [outer[:-1], *(record["fields"] for record in records if isinstance(record, dict))]
    native = {(table, name): (typmod, formatted) for table, name, _, typmod, formatted in columns}
    for table, fields in zip(_RELATIONS, sources, strict=True):
        assert isinstance(fields, list)
        for entry in fields:
            assert isinstance(entry, dict)
            name, kind = entry["name"], entry["sql_type"]
            assert isinstance(name, str) and isinstance(kind, str)
            if table == _RELATIONS[0] and name in ("event_kind", "event_ordinal", "occurred_at"):
                continue
            expected = {
                "char(64)": (68, "character(64)"),
                "varchar(32)": (36, "character varying(32)"),
                "timestamptz": (-1, "timestamp with time zone"),
            }.get(kind, (-1, kind))
            assert native[table, name] == expected, (table, name, native[table, name], expected)


def _native_time(value: str) -> str:
    """将冻结 PG epoch 微秒转成精确测试入参；不合法数字由 int 或 datetime 拒绝。"""
    if value in ("infinity", "-infinity"):
        return value
    if value == _FAR_FUTURE_US:
        return "10000-01-01T00:00:00+00"
    return (_EPOCH + timedelta(microseconds=int(value))).isoformat()


def _native_row(row: _WireRow) -> dict[str, JsonScalar]:
    """为指定匿名 composite 准备合成 SQL 值；坏的 Base64/epoch 输入传播解析错误。"""
    values = dict(row)
    for name, value in values.items():
        if not isinstance(value, str):
            continue
        if name in _Q30_BYTES:
            values[name] = "\\x" + b64decode(value, validate=True).hex()
        if name.endswith("_at"):
            values[name] = _native_time(value)
    return values


def _arguments(projection: Q30DispatchProjection, budget: int) -> dict[str, SqlScalar]:
    """将六行向量与预算封为 native SQL 输入，非法格式抛原转换错误。"""
    rows = (
        projection.event, projection.issued_event, projection.job, projection.original_attempt,
        projection.historical_lease, projection.correlation,
    )
    params: dict[str, SqlScalar] = {
        key: dumps(_native_row(row), ensure_ascii=False) for key, row in zip(_ARGUMENTS, rows, strict=True)
    }
    occurred = projection.event["occurred_at"]
    assert isinstance(occurred, str)
    params.update(occurred=_native_time(occurred), budget=budget)
    return params


def _call(engine: Engine, args: dict[str, SqlScalar], *, owner: bool = True) -> bytes:
    """在新只读连接执行指定匿名行，返回原 bytea；失败时由事务退出回滚。"""
    with _read_only(engine, owner=owner) as conn:
        raw = conn.execute(_CALL, args).scalar_one()
        assert type(raw) is bytes
    return raw


def _reject(engine: Engine, args: dict[str, SqlScalar], state: str = "22023", *, owner: bool = True) -> None:
    """执行指定坏入参并核固定 SQLSTATE；若发生预期外成功或诊断漂移则抛断言。"""
    with pytest.raises(DBAPIError) as denied:
        _call(engine, args, owner=owner)
    cause = denied.value.orig
    assert isinstance(cause, PsycopgError) and cause.sqlstate == state
    if state == "22023":
        assert cause.diag.message_primary == _INVALID


def _assert_exact_budget(engine: Engine, projection: Q30DispatchProjection, expected: bytes) -> bytes:
    """对给定投影及独立预期核 N−1/N/N+1，返回实际原生字节；失配抛断言。"""
    size = len(expected)
    assert encode_q30_dispatch_v1(projection, max_bytes=size) == expected
    args = _arguments(projection, size)
    raw = _call(engine, args)
    assert raw == expected
    assert _call(engine, {**args, "budget": size + 1}) == raw
    _reject(engine, {**args, "budget": size - 1})
    assert decode_q30_dispatch_v1(raw, sha256(raw).hexdigest(), max_bytes=size) == projection
    return raw


def _original_frame(engine: Engine) -> bytes:
    """在真实原 encoder 核既有合成 C1 H4 FRAME 与 SHA，失配抛断言。"""
    name, _, _, req_hash, auth, wire, digest = next(item for item in _C1_H4_EXTERNAL if item[0] != "legacy")
    args: dict[str, SqlScalar] = {
        "request_fingerprint": req_hash, "schema_version": int(auth[2]), "correlation_id": UUID(hex=auth[3]),
        "reserved_host_run_id": auth[4], "send_authority_id": UUID(hex=auth[5]), "send_authority_fence": int(auth[6]),
        "expires_us": int(auth[7]), "start_dispatch_version": int(auth[8]), "sink_key_sha256": auth[9],
        "binding_fingerprint": auth[10], "issued_us": int(auth[11]),
    }
    with _read_only(engine, owner=True) as conn:
        native = conn.execute(issue._AUTHORITY_FRAME, args).scalar_one()
    assert type(native) is bytes and native == wire and sha256(native).hexdigest() == digest, name
    return wire


def _assert_scalar_vectors(
    engine: Engine, baseline: Q30DispatchProjection, frame: bytes,
) -> tuple[bytes, bytes]:
    """核原 FRAME、物理标量端点、NULL 以及大输入，返回两个通过的合成前像；失配抛断言。"""
    nullable_job = ("cancel_requested_at", "cancel_reason", "completed_at", "safe_failure_code")
    nullable_attempt = ("last_heartbeat_at", "finished_at", "safe_failure_code")
    nullable_arc = (
        "observed_at", "send_authority_id", "send_authority_fence", "send_authority_issued_at",
        "send_authority_expires_at", "send_authority_request_fingerprint", "send_authority_fingerprint",
        "sink_key_sha256", "invocation_authority_slot_fingerprint", "last_observation_sha256",
    )
    i32_min, i32_max = -(1 << 31), (1 << 31) - 1
    i64_min, i64_max = -(1 << 63), (1 << 63) - 1
    original_text = '中e\u0301🚀"\\/' + "".join(chr(code) for code in range(1, 32)) + "\x7f"
    raw_bpchar = "中e\u0301🚀".ljust(64)
    projection = replace(
        baseline,
        event={**baseline.event, "reserved_host_run_id": "", "occurred_at": "-1", "tenant_id": str(UUID(int=0))},
        issued_event={
            **baseline.issued_event, "event_bytes": b64encode(frame).decode(), "event_sha256": sha256(frame).hexdigest(),
            "event_kind": "界" * 32, "occurred_at": "1",
        },
        job={
            **baseline.job, "idempotency_key": original_text, "request_fingerprint": raw_bpchar,
            "payload_bytes": "", "payload_sha256": " " * 64, "available_at": "0", "deadline_at": _FAR_FUTURE_US,
            "current_attempt_number": i32_min, "version": i32_max, "next_event_sequence": i64_min,
            **dict.fromkeys(nullable_job),
        },
        original_attempt={
            **baseline.original_attempt, "claimed_at": _FAR_PAST_US, "lease_expires_at": "infinity",
            "fence": i64_max, **dict.fromkeys(nullable_attempt),
        },
        historical_lease={
            **baseline.historical_lease, "expires_at": "-infinity", "released_at": None, "release_reason": None,
        },
        correlation={**baseline.correlation, **dict.fromkeys(nullable_arc), "invocation_authority_slot_active": True},
    )
    expected = encode_q30_dispatch_v1(projection, max_bytes=32_768)
    raw = _call(engine, _arguments(projection, len(expected)))
    assert raw == expected
    assert len(frame) > 57
    decoded = decode_q30_dispatch_v1(raw, sha256(raw).hexdigest(), max_bytes=len(raw))
    assert decoded == projection and decoded.issued_event["event_bytes"] == b64encode(frame).decode()
    assert decoded.issued_event["event_sha256"] == sha256(frame).hexdigest()
    assert raw_bpchar.encode() in raw and "中e\u0301🚀".encode() in raw
    assert _call(engine, {**_arguments(projection, len(expected)), "occurred": "2000-01-01T07:59:59.999999+08"}) == raw

    # 单段控制字符的原长度无法证明超限，第二遍转义才使 N−1 不够。
    large = replace(
        projection, job={
            **projection.job, "idempotency_key": "\x01" * 2048,
            "payload_bytes": b64encode(bytes(range(256)) * 32 + b"\x00").decode(),
        },
    )
    large_raw = encode_q30_dispatch_v1(large, max_bytes=65_536)
    large_native = _assert_exact_budget(engine, large, large_raw)
    # 1 MiB 原 payload 的 Base64 下界已超限，调用应在任何扩展编码前固定拒绝。
    huge = replace(projection, job={**projection.job, "payload_bytes": b64encode(bytes(1 << 20)).decode()})
    _reject(engine, _arguments(huge, 16_384))
    return raw, large_native


def _assert_rejections(engine: Engine, projection: Q30DispatchProjection) -> list[str]:
    """对顶层、必要列、序号和 PG 自身类型边界逐项核拒绝，返回已执行的命名控制。"""
    good = _arguments(projection, len(_GOLDEN))
    cases = []
    for key in (*_ARGUMENTS, "occurred", "budget"):
        _reject(engine, {**good, key: None})
        cases.append(f"top-null:{key}")
    for budget in (0, -1, -(1 << 63), 1):
        _reject(engine, {**good, "budget": budget})
        cases.append(f"budget:{budget}")
    variants = (
        ("required-outer", {"event": {**projection.event, "send_authority_id": None}}),
        ("required-issued", {"issued_event": {**projection.issued_event, "event_bytes": None}}),
        ("required-job", {"job": {**projection.job, "payload_bytes": None}}),
        ("required-attempt", {"original_attempt": {**projection.original_attempt, "worker_id": None}}),
        ("required-lease", {"historical_lease": {**projection.historical_lease, "expires_at": None}}),
        ("required-arc", {"correlation": {**projection.correlation, "invocation_authority_slot_active": None}}),
        ("issued-ordinal-0", {"issued_event": {**projection.issued_event, "event_ordinal": 0}}),
        ("issued-ordinal-2", {"issued_event": {**projection.issued_event, "event_ordinal": 2}}),
        ("start-version-1", {"event": {**projection.event, "start_dispatch_version": 1}}),
    )
    for name, fields in variants:
        _reject(engine, _arguments(replace(projection, **fields), len(_GOLDEN)))
        cases.append(name)
    for name, state, index, row, key, bad in (
        ("uuid", "22P02", 0, projection.event, "tenant_id", "invalid-uuid"),
        ("int8-overflow", "22003", 0, projection.event, "invocation_version", 1 << 63),
        ("int4-overflow", "22003", 2, projection.job, "version", 1 << 31),
        ("nul-text", "22P05", 2, projection.job, "idempotency_key", "\x00"),
        ("varchar-typmod", "22001", 1, projection.issued_event, "event_kind", "界" * 33),
        ("bpchar-typmod", "22001", 0, projection.event, "intent_sha256", "甲" * 65),
    ):
        changed = {**_native_row(row), key: bad}
        _reject(engine, {**good, _ARGUMENTS[index]: dumps(changed, ensure_ascii=False)}, state)
        cases.append(f"pg-type:{name}")
    return cases


def test_staged_o20_native_dispatch_codec(
    shadow_v6_candidate_pg: tuple[Engine, Engine], tmp_path: Path,
    record_testsuite_property: Callable[[str, str | int], None],
) -> None:
    """在隔离库装入唯一私有编码器，核原生字节、错误、实际登录和无业务写；失配抛断言。"""
    admin, _ = shadow_v6_candidate_pg
    issue._install_predecessors(admin)
    issue._install_issuer(admin)
    source = _SQL.read_bytes()
    fresh = create_engine(admin.url, poolclass=NullPool, hide_parameters=True)
    try:
        with _read_only(fresh) as conn:
            assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            assert conn.exec_driver_sql("SHOW server_encoding").scalar_one() == "UTF8"
            before, counts = _catalogue(conn), _protected_counts(conn)
            columns = _native_columns(conn)
            _assert_original_primitives(conn)
        _assert_physical_widths(columns)
        with admin.begin() as conn:
            conn.exec_driver_sql(source.decode(), execution_options=_NO_PARAMETERS)
            proc_sha = _assert_new_proc(conn, source)
        with _read_only(fresh) as conn:
            assert _assert_new_proc(conn, source) == proc_sha

        baseline = _golden_projection()
        assert len(_GOLDEN) == 8399 and sha256(_GOLDEN).hexdigest() == _GOLDEN_SHA256
        golden_native = _assert_exact_budget(fresh, baseline, _GOLDEN)
        assert _call(fresh, _arguments(baseline, (1 << 63) - 1)) == golden_native
        frame = _original_frame(fresh)
        scalar_raw, large_raw = _assert_scalar_vectors(fresh, baseline, frame)
        cases = _assert_rejections(fresh, baseline)
        denials: dict[str, bool] = {}
        for memberships in ((), *((role,) for role in _PRIVATE_ACTORS)):
            with issue._probe_login(admin, memberships) as login:
                with _read_only(login) as conn:
                    execute_allowed, schema_usage = conn.execute(text("""
                        SELECT pg_catalog.has_function_privilege(current_user,p.oid,'EXECUTE'),
                               pg_catalog.has_schema_privilege(current_user,n.oid,'USAGE')
                        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                        WHERE n.nspname='dayu_platform' AND p.proname=:name
                    """), {"name": _NAME}).one()
                    assert execute_allowed is False and type(schema_usage) is bool
                _reject(login, _arguments(baseline, len(_GOLDEN)), "42501", owner=False)
                denials[memberships[0] if memberships else "unrelated-login"] = schema_usage

        with _read_only(fresh) as conn:
            after, final_counts = _catalogue(conn), _protected_counts(conn)
            _assert_original_primitives(conn)
            assert _assert_new_proc(conn, source) == proc_sha
        added = after["functions"] - before["functions"]
        assert len(added) == 1 and next(iter(added))[0] == _NAME
        after["functions"] -= added
        assert before == after and counts == final_counts
        assert columns == _get_cold_columns(fresh)
    finally:
        fresh.dispose()

    for name, raw in (
        ("q30-golden", golden_native), ("issuer-frame", frame), ("q30-scalar-frame", scalar_raw), ("q30-large", large_raw),
    ):
        (tmp_path / f"{name}.bin").write_bytes(raw)
    receipt = {
        "server_version_num": "160014", "server_encoding": "UTF8", "owner": _OWNER, "owner_can_login": False,
        "raw_exec_denials_and_schema_usage": denials, "acl": [[_OWNER, "EXECUTE"]],
        "source_sha256": sha256(source).hexdigest(), "native_prosrc_sha256": proc_sha,
        "protected_catalogue_sha256": _catalogue_digest(before), "before_after_protected_counts": counts,
        "native_selected_columns": columns, "rejections": cases,
        "golden_sha256": _GOLDEN_SHA256, "embedded_issuer_frame_sha256": sha256(frame).hexdigest(),
        "scalar_frame_sha256": sha256(scalar_raw).hexdigest(), "large_sha256": sha256(large_raw).hexdigest(),
        "large_size": len(large_raw), "protected_catalogue_unchanged": True, "added_functions": [_NAME],
    }
    (tmp_path / "native-readback.json").write_text(dumps(receipt, indent=2, ensure_ascii=False) + "\n")
    record_testsuite_property("native_server_version_num", "160014")
    record_testsuite_property("native_staged_q30_prosrc_sha256", proc_sha)
    record_testsuite_property("native_staged_q30_golden_sha256", _GOLDEN_SHA256)


def _get_cold_columns(engine: Engine) -> list[tuple[str, str, int, int, str]]:
    """从新只读连接获取实际原生列取证；数据库错误由连接传播。"""
    with _read_only(engine) as conn:
        return _native_columns(conn)
