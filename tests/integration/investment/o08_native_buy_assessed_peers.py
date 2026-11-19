"""在原生 O08 首笔 BUY 的同一批次建立评估、A1/A2 VETO 与原 O28 终态。"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

import pytest
from sqlalchemy import Connection, Engine

from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as veto
from tests.integration.investment.o10_buy_veto_assessed_cost_fixture import prepare_o10_buy_veto_assessed_source
from tests.integration.investment.o08_native_buy_evidence_fixture import read_native_buy_evidence_fixture
from tests.integration.investment.o08_native_buy_m1_assessment_fixture import read_native_buy_m1_assessment_context
from tests.integration.investment.o28_no_effect import read_financial_rows
from tests.integration.investment.o28_research_parent import Row, install_fixture_research_routines
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import (
    install_research_owner_coinstall_fixture,
)

_PEERS = ("A1", "A2")
_PRE_SETTLEMENT_EFFECTS = [("Q0", "ADMISSION", 2), ("Q0", "FILL", 3)]
_PEER_TERMINALS = [(arm, "ADMISSION", 2) for arm in _PEERS]


@dataclass(frozen=True, slots=True)
class NativeBuyAssessedPeers:
    """保留同一原生 USD 义务、已完成输入的 Q13、评估和两臂 VETO 提案。"""

    obligation: Row
    batch: Row
    assessment: veto.RetainedPeerAssessment
    peers: tuple[veto.RetainedPeerProposal, ...]


def install_native_buy_assessed_peers(conn: Connection) -> None:
    """参数为独立管理事务。装入已固定的 C13、研究、计费和同行结算入口，目录冲突时传播异常。"""
    conn.exec_driver_sql(
        codec._pinned(batch_guard._SOURCE, batch_guard._SOURCE_SHA256).decode(),
        execution_options=archive._NO_PARAMETERS,
    )
    install_fixture_research_routines(conn)
    install_research_owner_coinstall_fixture(conn)
    billing.install_sent_cost_fixture(conn)
    effect.install_peer_no_effect_fixture(conn)


def prepare_native_buy_assessed_peers(
    admin: Engine, app: Engine, claim: Row, obligation: Row, monkeypatch: pytest.MonkeyPatch, *,
    slot_sha256: Mapping[str, str], use_m1_evidence: bool = False,
) -> NativeBuyAssessedPeers:
    """从刚提交的原生 Q0 FILL 建立同单元评估和两臂零增量。

    Args:
        admin: 已安装研究、同行和原生 USD BUY 的隔离管理引擎。
        app: 原受限应用引擎，用于真实 Job、ARC 和 O01。
        claim: 已提交原生 BUY 的真实领取与请求键。
        obligation: 该 FILL 留下的真实初代 Q21 整行。
        monkeypatch: 仅用于将旧夹具复用到现有 BUY 和预声明槽。
        slot_sha256: Q13 首次写入时承诺的三个槽摘要。
        use_m1_evidence: 从首次 Q12 直接读取已核验的 M1 证据。
    Returns:
        原 Q21、现有 Q13 的 INPUT_COMPLETE 后像、原生评估及已完成 O28 的两个提案。
    Raises:
        AssertionError: 持久义务、相位、槽、评估费用或同行终态失配。
        SQLAlchemyError: PostgreSQL 拒绝实际研究、C13 推进或原生 O28。
    """
    assert set(slot_sha256) == {"Q0", *_PEERS}
    assert (obligation["arm_code"], obligation["economic_state"], obligation["enqueue_state"]) == (
        "Q0", "PENDING_T1", "PENDING",
    )
    assert obligation["tenant_id"] == claim["tenant"]
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, obligation["tenant_id"])
        assert dict(reader.execute(settlement._OBLIGATION, claim).mappings().one()) == obligation
    insert = phase._insert

    def installed(existing: Engine, *, research_installed: bool = False) -> None:
        """复用已装配的数据库。引擎失配或请求 CLI 装配时抛断言。"""
        assert existing is admin and not research_installed

    def read_committed_buy(existing: Engine, restricted: Engine, patch: pytest.MonkeyPatch) -> tuple[Row, Row]:
        """参数为旧夹具引擎及替换范围。返回已提交的同一 BUY 键；重复接线或引擎失配时抛断言。"""
        assert existing is admin and restricted is app and patch is scoped_patch
        return obligation, claim

    def insert_declared_peer_slot(conn: Connection, table: str, row: Row) -> None:
        """参数为写事务、关系和值。按首次声明写同行槽，其它行沿原插入器写入；数据库错误向上传播。"""
        if table == phase._SLOTS:
            assert all(row[key] == obligation[key] for key in phase._UNIT_KEY)
            arm = row["arm_code"]
            assert isinstance(arm, str) and arm in _PEERS
            row = {**row, "slot_sha256": slot_sha256[arm]}
        insert(conn, table, row)

    with monkeypatch.context() as scoped_patch:
        scoped_patch.setattr(same_cut, "_install_lanes", installed)
        scoped_patch.setattr(same_cut, "_fill_buy", read_committed_buy)
        scoped_patch.setattr(phase, "_insert", insert_declared_peer_slot)
        if use_m1_evidence:
            prepare_assessment = partial(prepare_o10_buy_veto_assessed_source, prepare_source_item=None,
                                         read_assessment_context=read_native_buy_m1_assessment_context)
        else:
            prepare_assessment = partial(prepare_o10_buy_veto_assessed_source,
                                         prepare_source_item=read_native_buy_evidence_fixture)
        retained, observed_claim, assessment, peers = veto.prepare_peer_no_effect(
            admin, app, scoped_patch, prepare_assessment=prepare_assessment,
        )
    assert retained == obligation and observed_claim == claim
    assert tuple(peer.scope["arm_code"] for peer in peers) == _PEERS
    assert assessment.resolution["effective_charge_minor"] == Decimal(4)
    with admin.begin() as conn:
        batch = o11._complete_inputs(conn, obligation)
        for peer in peers:
            assert all(peer.scope[key] == obligation[key] for key in phase._UNIT_KEY)
            effect.commit_peer_no_effect(conn, peer.proposal)
            assert read_financial_rows(conn, peer.scope) == peer.before

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, obligation["tenant_id"])
        assert population._read_batch_projection(reader, obligation) == batch
        assert dict(reader.execute(settlement._OBLIGATION, claim).mappings().one()) == obligation
        assert [(row["arm_code"], row["state"]) for row in reader.execute(o11._CHECKPOINTS, obligation).mappings()] == [
            ("Q0", "FILLED_SETTLEMENT_PENDING"), *[(arm, "NO_EFFECT_CLOSED") for arm in _PEERS],
        ]
        assert [
            (row["arm_code"], row["effect_kind"], row["economic_commit_ordinal"])
            for row in reader.execute(o11._EFFECTS, obligation).mappings()
        ] == [*_PRE_SETTLEMENT_EFFECTS, *_PEER_TERMINALS]
    return NativeBuyAssessedPeers(obligation, batch, assessment, peers)


def read_native_buy_assessed_cohort(admin: Engine, prepared: NativeBuyAssessedPeers) -> o11.O11BuyVetoFixture:
    """参数为隔离管理引擎及到期前已完成输入的同一群体。返回 O11 原生三臂终态，缺少同一 T1 结算时抛异常。"""
    obligation = prepared.obligation
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(conn, obligation["tenant_id"])
        assert population._read_batch_projection(conn, obligation) == prepared.batch
        unit = cas._read(conn, cas._UNIT, obligation)
        assert (unit["unit_state"], unit["row_version"], unit["eligibility_result"]) == ("ELIGIBLE", 1, "ELIGIBLE")
        checkpoints = tuple(dict(row) for row in conn.execute(o11._CHECKPOINTS, obligation).mappings())
        effects = tuple(dict(row) for row in conn.execute(o11._EFFECTS, obligation).mappings())
        assert [(row["arm_code"], row["state"]) for row in checkpoints] == [
            ("Q0", "SETTLED"), *[(arm, "NO_EFFECT_CLOSED") for arm in _PEERS],
        ]
        assert [(row["arm_code"], row["effect_kind"], row["economic_commit_ordinal"]) for row in effects] == [
            *_PRE_SETTLEMENT_EFFECTS, ("Q0", "SETTLEMENT", 4), *_PEER_TERMINALS,
        ]
        terminals = effects[2:]
        for checkpoint, terminal in zip(checkpoints, terminals, strict=True):
            assert all(checkpoint[key] == terminal[key] == obligation[key] for key in phase._UNIT_KEY)
            assert checkpoint["execution_window_id"] == terminal["execution_window_id"]
            last_effect = tuple(checkpoint[key] for key in (
                "last_effect_kind", "last_effect_ordinal", "last_effect_bundle_id",
                "last_effect_bundle_version", "last_effect_bundle_sha256",
            ))
            if checkpoint["arm_code"] == "Q0":
                assert last_effect == tuple(terminal[key] for key in (
                    "effect_kind", "effect_ordinal", "execution_effect_bundle_id",
                    "effect_bundle_version", "effect_bundle_sha256",
                ))
            else:
                # 原 Q48 零增量路径不承诺 last_effect。O11 依原窗口读唯一 ADMISSION。
                assert last_effect == (None, None, None, None, None)
                assert (terminal["effect_kind"], checkpoint["closed_at"]) == ("ADMISSION", terminal["created_at"])
        for peer in prepared.peers:
            assert read_financial_rows(conn, peer.scope) == peer.before
    return o11.O11BuyVetoFixture(unit, prepared.batch, checkpoints, terminals, obligation, prepared.peers)
