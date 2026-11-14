"""公共 canonical parser 的显式预算、旧默认与三个真实调用族回归。"""

from __future__ import annotations

from uuid import UUID
import pytest
import dayu.contracts.agent_canonical_json as canonical
import dayu.contracts.agent_execution as execution
import dayu.investment.domain.agent_jobs as agent_jobs
import dayu.investment.domain.invocation_authority_slot as slot
from dayu.contracts.agent_canonical_json import CanonicalValue
from tests.investment.test_agent_execution_outcome_contract import (
    test_c1_all_final_subrecords_and_public_codecs_preserve_exact_values as _verify_final,
    test_c1_provider_public_codecs_preserve_original_input_without_time as _verify_provider,
    test_c1_native_document_v1_independent_goldens as _verify_native,
    test_c2_six_independent_domain_goldens_preserve_complete_preimages as _verify_jobs,
)


_CAP = 100_000
_DEFAULT_CALLS: list[tuple[bytes, int]] = []


class _IntegerSubclass(int):
    """不可作为精确预算整数接受的子类。"""


def _forbidden_encode(value: CanonicalValue, *, max_bytes: int) -> bytes:
    """禁止超限后到达最终整树重编码。

    Args:
        value: 不应到达此处的节点。
        max_bytes: 字节预算。
    Returns:
        无。
    Raises:
        AssertionError: 超限后仍编码。
    """
    raise AssertionError("超限后不应整树重编码")


def _parse_defaults(
    raw: bytes,
    *,
    max_bytes: int,
    max_nodes: int | None = None,
    max_depth: int | None = None,
    max_array_items: int | None = None,
) -> CanonicalValue:
    """记录真实 caller 默认参数，并核对完整规范往返。

    Args:
        raw: synthetic 原始字节。
        max_bytes: caller 原字节上限。
        max_nodes: 应未启用的节点预算。
        max_depth: 应未启用的深度预算。
        max_array_items: 应未启用的数组预算。
    Returns:
        原公共 parser 的完整节点。
    Raises:
        AssertionError: 默认参数或往返字节变化。
        ValueError: 输入不规范。
    """
    assert (max_nodes, max_depth, max_array_items) == (None, None, None)
    value = canonical.parse_canonical_json(raw, max_bytes=max_bytes)
    assert canonical.encode_canonical_json(value, max_bytes=max_bytes) == raw
    _DEFAULT_CALLS.append((raw, max_bytes))
    return value


@pytest.mark.parametrize(
    "raw",
    [
        b"null",
        b"[]",
        b"{}",
        b'[0,true,{"x":[null]}]',
        '"中文𝄞"'.encode(),
        b"[" * 1200 + b"0" + b"]" * 1200,
        b"1" * 5000,
    ],
)
def test_none_defaults_preserve_unbounded_structural_path(raw: bytes) -> None:
    """省略预算和 None 完整接受旧字节，超递归深度与整数位数亦不缩小。

    Args:
        raw: 独立字面量字节。
    Returns:
        无。
    Raises:
        AssertionError: 接受范围或往返字节变化。
    """
    for value in (
        canonical.parse_canonical_json(raw, max_bytes=_CAP),
        canonical.parse_canonical_json(
            raw, max_bytes=_CAP, max_nodes=None, max_depth=None, max_array_items=None
        ),
    ):
        assert canonical.encode_canonical_json(value, max_bytes=_CAP) == raw


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b" 0",
        b"0 ",
        b"01",
        b"-0",
        b'{"b":1,"a":0}',
        b'"\\u0061"',
        b'"\xff"',
        b"[0,]",
        b"[",
        b"0true",
    ],
)
def test_none_defaults_preserve_invalid_input_errors(raw: bytes) -> None:
    """非法输入在省略参数与 None 下保留同类同消息异常。

    Args:
        raw: 语法、UTF-8、截断与非规范输入。
    Returns:
        无。
    Raises:
        AssertionError: 异常不同或非法输入被接受。
    """
    with pytest.raises(ValueError) as implicit:
        canonical.parse_canonical_json(raw, max_bytes=_CAP)
    with pytest.raises(ValueError) as explicit:
        canonical.parse_canonical_json(
            raw, max_bytes=_CAP, max_nodes=None, max_depth=None, max_array_items=None
        )
    assert type(implicit.value) is type(explicit.value)
    assert str(implicit.value) == str(explicit.value)


@pytest.mark.parametrize(
    "raw,nodes",
    [(b"0", 1), (b"[]", 1), (b"{}", 1), (b"[0,1]", 3), (b'{"a":0,"b":[true]}', 4)],
)
def test_node_budget_boundary(raw: bytes, nodes: int) -> None:
    """完整值及容器计节点，object key 不另计；精确上限成功、少一拒绝。

    Args:
        raw: 独立规范输入。
        nodes: 手工节点数。
    Returns:
        无。
    Raises:
        AssertionError: 计数或边界错误。
    """
    value = canonical.parse_canonical_json(raw, max_bytes=_CAP, max_nodes=nodes)
    assert canonical.encode_canonical_json(value, max_bytes=_CAP) == raw
    if nodes > 1:
        with pytest.raises(ValueError, match="JSON 字节或整数边界无效"):
            canonical.parse_canonical_json(raw, max_bytes=_CAP, max_nodes=nodes - 1)


@pytest.mark.parametrize(
    "raw,depth", [(b"0", 1), (b"[]", 1), (b"[0]", 2), (b'{"a":[{}]}', 3)]
)
def test_depth_budget_boundary(raw: bytes, depth: int) -> None:
    """根与各层完整值计深度，空容器仍在本层计数。

    Args:
        raw: 手工层次输入。
        depth: 最深完整值层数。
    Returns:
        无。
    Raises:
        AssertionError: 深度边界错误。
    """
    value = canonical.parse_canonical_json(raw, max_bytes=_CAP, max_depth=depth)
    assert canonical.encode_canonical_json(value, max_bytes=_CAP) == raw
    if depth > 1:
        with pytest.raises(ValueError, match="JSON 字节或整数边界无效"):
            canonical.parse_canonical_json(raw, max_bytes=_CAP, max_depth=depth - 1)


def test_array_budget_is_local_and_other_dimensions_remain_disabled() -> None:
    """数组预算不汇总跨数组元素、不限制对象成员或未启用的深度。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 空数组、局部上限或独立预算语义变化。
    """
    for raw in (
        b"[]",
        b"[[0,1],[2,3]]",
        b'{"a":0,"b":1,"c":2}',
        b"[" * 1200 + b"0" + b"]" * 1200,
    ):
        value = canonical.parse_canonical_json(raw, max_bytes=_CAP, max_array_items=2)
        assert canonical.encode_canonical_json(value, max_bytes=_CAP) == raw
    with pytest.raises(ValueError, match="JSON 字节或整数边界无效"):
        canonical.parse_canonical_json(b"[0,1,2]", max_bytes=_CAP, max_array_items=2)
    assert canonical.parse_canonical_json(
        b"0", max_bytes=1, max_nodes=1, max_depth=1, max_array_items=1
    ) == canonical.CanonicalInteger("0")


@pytest.mark.parametrize("dimension", ["nodes", "depth", "array"])
@pytest.mark.parametrize("bad", [0, -1, True, False, "1", 1.0, _IntegerSubclass(1)])
def test_budget_requires_positive_exact_integer(dimension: str, bad: int) -> None:
    """各预算分别拒绝零、负数、bool、其它类型与 int 子类。

    Args:
        dimension: 独立预算维度。
        bad: pytest 注入的非法运行时预算。
    Returns:
        无。
    Raises:
        AssertionError: 非法预算被接受。
    """
    with pytest.raises(ValueError, match="JSON 字节或整数边界无效"):
        if dimension == "nodes":
            canonical.parse_canonical_json(b"0", max_bytes=1, max_nodes=bad)
        elif dimension == "depth":
            canonical.parse_canonical_json(b"0", max_bytes=1, max_depth=bad)
        else:
            canonical.parse_canonical_json(b"0", max_bytes=1, max_array_items=bad)


@pytest.mark.parametrize("dimension", ["nodes", "depth", "array"])
def test_overflow_precedes_malformed_next_value_and_reencoding(
    dimension: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """超限在下一值解析及最终整树重编码前拒绝。

    Args:
        dimension: 应最早拒绝的预算维度。
        monkeypatch: pytest 编码哨兵。
    Returns:
        无。
    Raises:
        AssertionError: 先读取 malformed 值或进入编码哨兵。
    """
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="JSON 字节或整数边界无效"):
        if dimension == "nodes":
            canonical.parse_canonical_json(
                b'[0,"unterminated', max_bytes=_CAP, max_nodes=2
            )
        elif dimension == "depth":
            canonical.parse_canonical_json(
                b'["unterminated', max_bytes=_CAP, max_depth=1
            )
        else:
            canonical.parse_canonical_json(
                b'[0,"unterminated', max_bytes=_CAP, max_array_items=1
            )


def test_existing_execution_and_agent_jobs_default_call_families(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """七种 final、五种 provider 与固定 job golden 经真实 caller 保留默认预算。

    Args:
        monkeypatch: 测试期默认调用记录器。
    Returns:
        无。
    Raises:
        AssertionError: caller 未调用公共 helper、参数或值发生改变。
    """
    _DEFAULT_CALLS.clear()
    monkeypatch.setattr(execution, "parse_canonical_json", _parse_defaults)
    for golden_id in (
        "G07_RESULT_COMMITTED",
        "G07_NO_SEND_PROVEN",
        "G07_HOST_FAILED",
        "G07_HOST_CANCELLED",
        "G07_HOST_UNSETTLED",
        "G07_SINK_COMMIT_UNKNOWN",
        "G07_INTEGRITY_QUARANTINED",
    ):
        _verify_final(golden_id)
    for index in range(5):
        _verify_provider(index)
    _verify_native("G06_PAYLOAD_TRANSPORT")
    bound = execution.BoundAgentSendAuthorityRequestV1(
        schema_version=1,
        correlation_id=UUID(int=3),
        reserved_host_run_id="run_" + "0" * 31 + "6",
        invocation_id=UUID(int=5),
        invocation_version=1,
        sink_key_sha256="a" * 64,
        binding_fingerprint="b" * 64,
        host_timeout_ms=1000,
    )
    bound_raw = execution.encode_bound_agent_send_authority_request_v1(bound)
    assert execution.parse_bound_agent_send_authority_request_v1(bound_raw) == bound
    # 规范空对象先通过真实公共 parser 默认路径，再由 receipt entry 的闭合 schema 拒绝。
    with pytest.raises(ValueError):
        execution.parse_receipt_entry_v1(b"{}")
    assert any(raw == b"{}" for raw, _ in _DEFAULT_CALLS)
    assert len(_DEFAULT_CALLS) >= 20
    _DEFAULT_CALLS.clear()
    monkeypatch.setattr(
        execution, "parse_canonical_json", canonical.parse_canonical_json
    )
    monkeypatch.setattr(agent_jobs, "parse_canonical_json", _parse_defaults)
    _verify_jobs()
    assert _DEFAULT_CALLS


def test_existing_slot_default_call_and_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """slot 八字段 synthetic 值经原入口默认解析和逐字节往返。

    Args:
        monkeypatch: 测试期原 caller 默认记录器。
    Returns:
        无。
    Raises:
        AssertionError: 字段、字节、默认参数或 caller 原字节上限变化。
    """
    value = slot.InvocationAuthoritySlotV1(
        schema_version=1,
        tenant_id=UUID(int=1),
        job_run_id=UUID(int=2),
        correlation_id=UUID(int=3),
        reserved_host_run_id="synthetic-中文",
        original_invocation_attempt_id=UUID(int=4),
        original_invocation_attempt_fence=1,
        original_invocation_attempt_token_sha256="a" * 64,
    )
    raw = slot.encode_invocation_authority_slot_v1(value)
    _DEFAULT_CALLS.clear()
    monkeypatch.setattr(slot, "parse_canonical_json", _parse_defaults)
    assert slot.parse_invocation_authority_slot_v1(raw) == value
    assert _DEFAULT_CALLS == [(raw, len(raw))]
