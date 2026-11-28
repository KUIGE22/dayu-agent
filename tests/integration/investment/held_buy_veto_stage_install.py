"""安装隔离 BUY/VETO 结果链并在模拟执行前绑定合成策略。"""

from base64 import b64decode
from collections.abc import Callable
from datetime import datetime
from functools import partial
from hashlib import sha256
from json import loads
from pathlib import Path

import pytest
from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_forward_present as present
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_held_valuation as held_value
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided
from tests.integration.investment import test_b0_no_effect_observation as peer
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_portfolio_outcome_held as held_outcome
from tests.integration.investment import test_b0_unit_outcome_realized as realized
from tests.integration.investment.held_buy_veto_market_fixture import (
    held_buy_veto_return_window_seconds,
    install_held_buy_veto_market_fixture,
)
from tests.integration.investment.o28_research_parent import Row

_STAGE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/held-buy-veto-stage.sql"
_STAGE_SHA = "53f4316e3960ed9511dedd9aafbf2c0ae93a2f5b257ef65ad3e89b61d8438e31"
_POLICY = text("""
    SELECT p.* FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiment_units u
      USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
""")


def _seed_policy(
    conn: Connection, proposal: Row, captures: dict[str, JsonValue | bytes], *, due: datetime,
    prepare_brief_policy: Callable[[Connection, Row], None] | None = None,
) -> None:
    """在受保护执行发布前准备当前策略、前向观察窗口及可选的简报策略。

    Args:
        conn: 同一合成策略的管理事务。
        proposal: 首次模拟执行的完整提案身份。
        captures: 原生受保护配置的输入证据。
        due: 真实隔离时钟上的市场开盘。
        prepare_brief_policy: 在合成配置首次发布前准备简报规则的回调。
    Returns:
        无。
    Raises:
        AssertionError: 原策略身份、时间窗或唯一写入不符。
    """
    assert due > buy._OPENING_AT
    buy.settlement._seed_source(conn, proposal, captures)
    parent = dict(conn.execute(_POLICY, proposal).mappings().one())
    old: JsonValue = loads(parent["policy_bytes"])
    vectors = loads(archive._archived_sql(f"{confidence.full34._VECTORS}/vectors.json", confidence.full34._VECTOR_SHA))
    document: JsonValue = loads(b64decode(vectors["policy_bytes_base64"], validate=True))
    assert isinstance(old, dict) and isinstance(document, dict) and isinstance(document["header"], dict)
    threshold = document["threshold_policy_sha256"]
    assert isinstance(threshold, str) and document["threshold_policy_version"] == parent["threshold_policy_version"]
    document["header"]["tenant_id"] = str(proposal["tenant_id"])
    for field, value in old.items():
        if field in document and field != "header" and value is not None:
            document[field] = value
    window = held_buy_veto_return_window_seconds(conn)
    document.update({name: parent[name] for name in forward._POLICY_NAMES})
    document.update(threshold_policy_sha256=threshold, return_window_seconds=window)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots
        SET policy_bytes=:wire,threshold_policy_sha256=:threshold,return_window_seconds=:window
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), {**parent, "wire": codec._canonical(document), "threshold": threshold, "window": window}).rowcount == 1
    if prepare_brief_policy is not None:
        prepare_brief_policy(conn, proposal)


def prepare_held_buy_veto_policy_fixture(
    monkeypatch: pytest.MonkeyPatch, *, prepare_brief_policy: Callable[[Connection, Row], None] | None = None,
) -> None:
    """为隔离测试配置同批首次源编排。

    Args:
        monkeypatch: 对当前合成场景生效的补丁。
        prepare_brief_policy: 可在首次发布前补齐简报规则的回调。
    Returns:
        无。
    Raises:
        AttributeError: 原受保护配置的装配入口已变化。
    """
    monkeypatch.setattr(buy, "_seed_cut_source", partial(_seed_policy, prepare_brief_policy=prepare_brief_policy))


def install_held_buy_veto_stage_fixture(conn: Connection, scope: Row) -> None:
    """安装原生结果入口，并为同一精确策略保存截点前审批。"""
    final._install_final(conn)
    install_held_buy_veto_market_fixture(conn)
    held_value.install_held_valuation_fixture(conn)
    held_outcome.install_held_portfolio_outcome_fixture(conn)
    pairs.install_pair_delta_fixture(conn)
    conn.exec_driver_sql(codec._pinned(peer._SOURCE, peer._SHA).decode(), execution_options=archive._NO_PARAMETERS)
    avoided.install_outcome_reject_avoided_loss_fixture(conn)
    realized.install_unit_realized_outcome_fixture(conn)
    final._install_label(conn)
    present.install_common_forward_present_fixture(conn)
    final._install_coverage(conn)
    confidence.install_outcome_confidence_fixture(conn)
    empirical.install_outcome_empirical_fixture(conn)
    policy = dict(conn.execute(_POLICY, scope).mappings().one())
    policy["policy_bytes_sha256"] = sha256(policy["policy_bytes"]).hexdigest()
    confidence.approve_confidence_fixture(conn, policy)
    empirical.approve_empirical_intervals_fixture(conn, policy)
    conn.exec_driver_sql(codec._pinned(_STAGE, _STAGE_SHA).decode(), execution_options=archive._NO_PARAMETERS)
