"""固定隔离 O11 候选及其原生 BUY 时钟和 VETO 证据依赖。"""

from pathlib import Path

from sqlalchemy import Connection

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_BUY_PROOF = "settled-checkpoint-buy-evidence.sql"
_COMPAT_PROOF = "o15-terminal-clock-proof-compat.sql"
_COMPAT_SHA = "33e97788fd33b61ea9f0fc3840a11414d1e914e83e0e9f1e64fa03d42104acfe"
_SOURCES = (
    ("brief-o15-terminal-clock-proof.sql", "7f8433650725e6df62cd49cb3bf2cb7c192d5385f33d899e2290510142ea7c50"),
    (_BUY_PROOF, "fa2482e9c9d52b86323ba372c7bbd50ef6b2f50c240a002a4607ac33cc61ce3c"),
    ("staged-o11-buy-veto-evidence.sql", "169cc2d89a695f970b79847021f22d6953d14a9a4650faaeb3247f6733f15661"),
    ("staged-o11-buy-veto-batch.sql", "2db20bacc92bfdb4b730f907c97a5a42840451d073ec8506caa2d8b0903549cf"),
)


def _p09_settled_buy_proof(source: str) -> str:
    """把固定 BUY 证据中使用结算时钟的三处字面量绑定到已验证的原生时钟。

    Args:
        source: 已校验文件摘要的原生上层 BUY 证明。
    Returns:
        固定同一验证边界且能读取 P09 原生见证的安装 SQL。
    Raises:
        AssertionError: 原函数引用、摘要或预期时钟条件与已审查片段不符。
    """
    old_reader = "_read_o15_settled_producer_clock_v1"
    old_sha = "188645ec69fdebbf8997b0ac2b8c15364ca4148a20acb34e504e81d8f7904b7f"
    old_clock = "p_effect.created_at,obligation.original_available_at,'SETTLED'"
    assert (source.count(old_reader), source.count(old_sha), source.count(old_clock)) == (2, 1, 1)
    return (
        source.replace(old_reader, "_read_o15_compatible_settled_producer_clock_v2")
        .replace(old_sha, "f12baa0ab80489e1dcf539e9813971dc80eb12405230ec6bf8249c453a405cfa")
        .replace(old_clock, """p_effect.created_at,CASE WHEN event_clock.p09_terminal_clock_equal
           THEN p_effect.created_at ELSE obligation.original_available_at END,'SETTLED'""")
    )


def install_o11_buy_veto_fixture(conn: Connection, *, use_p09_terminal_clock: bool = False) -> None:
    """装配 O11 批次证据及本用例批准的结算时钟读取器。

    Args:
        conn: 已安装原 C13 和受保护 BUY/peer 的管理事务。
        use_p09_terminal_clock: 在已安装 P09 原生见证后绑定其终态时钟。
    Returns:
        无。
    Raises:
        AssertionError: 固定源摘要或组合片段有差异。
        DBAPIError: 数据库拒绝原生证明或安装权限。
    """
    for name, sha in _SOURCES:
        source = codec._pinned(_SQL / name, sha).decode()
        if use_p09_terminal_clock and name == _BUY_PROOF:
            conn.exec_driver_sql(codec._pinned(_SQL / _COMPAT_PROOF, _COMPAT_SHA).decode(),
                                 execution_options=archive._NO_PARAMETERS)
            source = _p09_settled_buy_proof(source)
        conn.exec_driver_sql(source, execution_options=archive._NO_PARAMETERS)
