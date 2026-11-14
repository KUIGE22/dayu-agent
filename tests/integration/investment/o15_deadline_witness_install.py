"""在隔离 PostgreSQL 安装冻结的失败见证编解码闭包及预览候选。"""

from hashlib import sha256
from pathlib import Path
from re import DOTALL, MULTILINE
from re import compile as re_compile

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o15_deadline_proof as deadline

_CODEC_ARCHIVE = "full88-C9-three-profile-native-codec-two-fix-20261024/native-codecs.sql"
_CODEC_PIN = "03257c49f634a789145615e4f83945ca27da55e76dcda9fb7f7d0c1130f8b9db"
_BLOCK = re_compile(
    r"^CREATE FUNCTION dayu_platform\.([a-z0-9_]+)\(([^\n]*)\)\n.*?^AS \$c9\$(.*?)\$c9\$;",
    MULTILINE | DOTALL,
)
_CALL = re_compile(r"dayu_platform\.([a-z0-9_]+)\(")
_FOUNDATIONS = {
    "knowledge_bytea_json_v1", "knowledge_numeric_json_v1", "knowledge_text_json_v1",
    "knowledge_timestamp_json_v1",
}
_ROOTS = (
    "c9_q021_full_native_fields_v1", "c9_q075_planned_ordinary_native_fields_v1",
    "c9_q077_full_native_fields_v1", "c9_job_run_full_capture_native_fields_v1",
    "c9_job_definition_full_capture_native_fields_v1", "c9_failure_deadline_confirmed_native_source_v1",
    "c9_failure_native_payload_v1", "c9_failure_content_preimage_v1", "c9_failure_content_sha256_v1",
    "c9_failure_uuid_name_preimage_v1", "c9_failure_artifact_id_v1",
)
_STAGED = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_CANDIDATES = (
    ("staged-o15-deadline-planned-values.sql", "abd47dfa28e77029eb9b45b97de5971021bfa63878c847ee4e69396f38b1fcef"),
    ("staged-o15-deadline-witness.sql", "e14bd0126deeca9a8dae826438850f7b20a8bc351e103f42075639e9ecd38a43"),
)
_IDENTITY = text("""
    SELECT encode(sha256(convert_to(p.prosrc,'UTF8')),'hex'),
           r.rolname,p.provolatile::text,p.prosecdef,p.proisstrict,p.proparallel::text,p.proconfig,
           ARRAY(SELECT a.grantee FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                 WHERE a.grantee<>p.proowner AND a.privilege_type='EXECUTE') AS additional_executors
    FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner
    WHERE p.oid=to_regprocedure(:signature)
""")
_OWNER = "dayu_platform_function_owner"
_ROUTINE_CONFIG = ["search_path=pg_catalog, dayu_platform", "row_security=on", "TimeZone=UTC"]


def _codec_statements(payload: bytes, roots: tuple[str, ...] = _ROOTS) -> tuple[tuple[str, str, str], ...]:
    """从已核验的归档提取预览所需的确切函数和签名，归档缺失或变动时抛异常。"""
    matches = _BLOCK.finditer(payload.decode())
    definitions = {m[1]: (m[2], m[3], m[0]) for m in matches}
    pending = list(roots)
    reached: set[str] = set()
    while pending:
        name = pending.pop()
        if name in reached:
            continue
        reached.add(name)
        if name in definitions:
            pending.extend(_CALL.findall(definitions[name][1]))
    assert reached - definitions.keys() == _FOUNDATIONS
    statements: list[tuple[str, str, str]] = []
    for name, (arguments, body, statement) in definitions.items():
        if name in reached:
            types = ",".join(argument.split(maxsplit=1)[1] for argument in arguments.split(", ") if argument)
            statements.append((f"dayu_platform.{name}({types})", body, statement))
    return tuple(statements)


def _install_codecs(conn: Connection, roots: tuple[str, ...] = _ROOTS) -> None:
    """仅装配冻结的传递闭包。既有例程按原函数身份复核，漂移时拒绝安装。"""
    source = archive._archived_sql(_CODEC_ARCHIVE, _CODEC_PIN)
    for signature, body, statement in _codec_statements(source, roots):
        locator = {"signature": signature}
        current = conn.execute(_IDENTITY, locator).one_or_none()
        if current is None:
            conn.exec_driver_sql(statement, execution_options=archive._NO_PARAMETERS)
            conn.exec_driver_sql(f"ALTER FUNCTION {signature} OWNER TO {_OWNER}")
            conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
            current = conn.execute(_IDENTITY, locator).one()
        assert tuple(current) == (sha256(body.encode()).hexdigest(), _OWNER, "i", True, False, "u", _ROUTINE_CONFIG, [])


def install_settlement_deadline_witness_fixture(conn: Connection) -> None:
    """在原结算链装好后安装隔离观测、纯值构造器与 C-profile 预览，失配时传播异常。"""
    deadline.install_settlement_deadline_fixture(conn)
    _install_codecs(conn)
    for file, digest in _CANDIDATES:
        conn.exec_driver_sql(codec._pinned(_STAGED / file, digest).decode(), execution_options=archive._NO_PARAMETERS)
