"""为原生 O08 的同批次 BUY 封存和 V4 发布装配精确策略校验。"""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

_BRIEF_SOURCES = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_ADMITTED = {
    _BRIEF_SOURCES / "human-brief-external-gate.sql": (
        "70238832260554c74042bfa93181ced7b46f7e1c8987d6db3a4b71b927580d31", b"policy_document",
    ),
    _BRIEF_SOURCES / "p09-human-brief-incident-pause.sql": (
        "505f93b0abda992501fdfbe2282fdc57939e5c4e8d9402fe34013357c5a3577b", b"document",
    ),
}
_SYSTEM_ASSERT = b"dayu_platform._stage_o15_assert_system_v1"
_TAIL_SYSTEM_ASSERT = b"dayu_platform._fixture_o08_brief_assert_system_v1"
_SYSTEM_ASSERT_WRAPPER = b"""CREATE FUNCTION dayu_platform._fixture_o08_brief_assert_system_v1(p_tenant uuid) RETURNS void
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
END;
$body$;
ALTER FUNCTION dayu_platform._fixture_o08_brief_assert_system_v1(uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._fixture_o08_brief_assert_system_v1(uuid)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
"""
_INCIDENT_NAME = b"""CREATE FUNCTION dayu_platform._fixture_o08_incident_name_v1(
    r dayu_platform.human_decision_safety_incident_receipts
) RETURNS text
LANGUAGE sql IMMUTABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT convert_from(dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_STAGED_INCIDENT_V1',
        r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
        r.incident_kind,r.incident_subject_sha256),1),'UTF8');
$body$;
ALTER FUNCTION dayu_platform._fixture_o08_incident_name_v1(dayu_platform.human_decision_safety_incident_receipts)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._fixture_o08_incident_name_v1(dayu_platform.human_decision_safety_incident_receipts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
"""
_INCIDENT_HEAD = b"dayu_platform.human_decision_safety_incident_heads"
_INCIDENT_COMMIT = b"dayu_platform.human_decision_safety_incident_commits"
_INCIDENT_RECEIPT = b"dayu_platform.human_decision_safety_incident_receipts"
_INCIDENT_PREIMAGES = (
    (b"genesis_root", (_INCIDENT_HEAD,), 4),
    (b"genesis_commit", (_INCIDENT_HEAD,), 4),
    (b"subject", (_INCIDENT_RECEIPT,), 3),
    (b"content", (_INCIDENT_RECEIPT,), 3),
    (b"manifest", (_INCIDENT_HEAD, _INCIDENT_COMMIT, _INCIDENT_RECEIPT), 3),
    (b"commit", (_INCIDENT_HEAD, _INCIDENT_COMMIT, _INCIDENT_RECEIPT), 3),
)
_PRIVATE_PREIMAGE = b"""CREATE FUNCTION %s(%s) RETURNS bytea
LANGUAGE sql IMMUTABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT %s(%s);
$body$;
ALTER FUNCTION %s(%s) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION %s(%s)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
"""


def _replace(source: bytes, before: bytes, after: bytes) -> bytes:
    """精确替换一个固定锚点，数量有偏差时拒绝安装。"""
    assert source.count(before) == 1
    return source.replace(before, after, 1)


def _private_system_check(source: bytes) -> bytes:
    """把原 ACL 和原调用同时绑定到只向专用角色授权的入口。"""
    for arguments in (b"(uuid)", b"(p_tenant);"):
        source = _replace(source, _SYSTEM_ASSERT + arguments, _TAIL_SYSTEM_ASSERT + arguments)
    return source


def _o42(source: bytes) -> bytes:
    """由最早装入的 O42 创建私有委托入口，原始 SYSTEM 检查保留。"""
    grant = b"GRANT EXECUTE ON FUNCTION " + _TAIL_SYSTEM_ASSERT + b"(uuid) TO dayu_p09_brief_input_owner;"
    return _replace(_private_system_check(source), grant, _SYSTEM_ASSERT_WRAPPER + grant)


def _q84(source: bytes) -> bytes:
    """保持 Q84 ID 和摘要字节，回收向专用发布角色授出的原编解码器权限。"""
    source = _private_system_check(source)
    for result in (b"uuid", b"character(64)"):
        signature_end = b"RETURNS " + result + b"\nLANGUAGE sql IMMUTABLE SECURITY "
        source = _replace(source, signature_end + b"INVOKER", signature_end + b"DEFINER")
    return _replace(source, b""",
    dayu_platform._economic_uuid_v1_internal(bytea),dayu_platform._economic_hash_v1_internal(text,bytea),
    dayu_platform.encode_pg_retained_json_value_v1(json,integer),dayu_platform.knowledge_timestamp_json_v1(timestamptz)
TO dayu_staged_q84_publisher;""", b"\nTO dayu_staged_q84_publisher;")


def _o45(source: bytes) -> bytes:
    """用完整 Q80 类型重算既有 UUIDv5 名称，保留事件和验证读取器。"""
    source = _private_system_check(source)
    grant = b"GRANT EXECUTE ON FUNCTION\n    " + _TAIL_SYSTEM_ASSERT
    adapters: list[bytes] = []
    for kind, types, expected_references in _INCIDENT_PREIMAGES:
        original = b"dayu_platform.knowledge_incident_" + kind + b"_preimage_v1"
        adapter = b"dayu_platform._fixture_o08_incident_" + kind + b"_preimage_v1"
        assert source.count(original + b"(") == expected_references
        source = source.replace(original + b"(", adapter + b"(")
        arguments = b",".join(types)
        positional = b",".join(b"$%d" % index for index in range(1, len(types) + 1))
        adapters.append(_PRIVATE_PREIMAGE % (adapter, arguments, original, positional, adapter, arguments,
                                             adapter, arguments))
    source = _replace(source, grant, _INCIDENT_NAME + b"".join(adapters) + grant)
    source = _replace(source, b"    dayu_platform.encode_pg_retained_json_value_v1(json,integer),\n",
                      b"    dayu_platform._fixture_o08_incident_name_v1(dayu_platform.human_decision_safety_incident_receipts),\n")
    return _replace(source, b"""convert_from(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_STAGED_INCIDENT_V1',
            candidate.tenant_id,candidate.experiment_id,candidate.experiment_version,candidate.experiment_config_sha256,
            candidate.incident_kind,candidate.incident_subject_sha256),1),'UTF8'))""",
                    b"dayu_platform._fixture_o08_incident_name_v1(candidate))")


_PRIVATE_ACL: dict[Path, tuple[str, Callable[[bytes], bytes]]] = {
    _BRIEF_SOURCES / "p09-o42-brief-input-seal.sql": (
        "956cd2378a1b921d3ebc6ad532c23fa19ecfe10426a75bd0a5e448b6e7f614b2", _o42,
    ),
    _BRIEF_SOURCES / "ledger-integrity-t1-publication.sql": (
        "2946b84aea9a5f7fdb2e77062ba71f63b84805992f9cf218f2671f92354153f7", _q84,
    ),
    _BRIEF_SOURCES / "staged-ledger-safety-incident.sql": (
        "32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5", _o45,
    ),
}


def native_brief_source(original: Callable[[Path, str], bytes], path: Path, digest: str) -> bytes:
    """在已验证原 O08 编解码器的隔离用例使用其阈值校验分派。

    Args:
        original: 原始固定摘要加载器，应在临时替换前取得。
        path: 现有简报夹具请求的绝对 SQL 路径。
        digest: 现有夹具要求的归档 SHA-256。
    Returns:
        精确白名单内使用原策略验证和私有尾段授权的 SQL，其他来源保持原字节。
    Raises:
        AssertionError: 已准入 SQL 的归档字节、摘要或校验调用漂移。
        OSError: 固定来源不可读取。
    """
    source = original(path, digest)
    private_acl = _PRIVATE_ACL.get(path)
    if private_acl is not None:
        archived_sha, adapt = private_acl
        assert digest == archived_sha == sha256(source).hexdigest()
        return adapt(source)
    admitted = _ADMITTED.get(path)
    if admitted is None:
        return source
    archived_sha, argument = admitted
    assert digest == archived_sha == sha256(source).hexdigest()
    before = b"PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(" + argument + b");"
    after = b"PERFORM dayu_platform._check_staged_o08_full34_v1(" + argument + b");"
    assert after not in source
    return _replace(source, before, after)
