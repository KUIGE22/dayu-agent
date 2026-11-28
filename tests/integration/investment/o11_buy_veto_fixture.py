"""用同一真实 BUY 单元的三臂终态装配 O11 批次夹具。"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect
from tests.integration.investment import test_b0_same_unit_peer_veto as veto
from tests.integration.investment.o28_no_effect import read_financial_rows
from tests.integration.investment.o28_research_parent import Row

_ARMS = ("Q0", "A1", "A2")
_PREPARE_ASSESSMENT = partial(veto.seed_retained_peer_reject, require_materializing_batch=True)
_UNIT_DOMAIN = "DAYU_STAGED_O11_UNIT_MANIFEST_V1"
_SLOT_DOMAIN = "DAYU_STAGED_O11_SLOT_MANIFEST_V1"
_ORDER = "array_position(ARRAY['Q0','A1','A2'],arm_code::text)"
_EXPERIMENT = text(f"""
    SELECT state FROM dayu_platform.quant_experiments
    WHERE {" AND ".join(f"{key}=:{key}" for key in phase._EXPERIMENT_KEY)} FOR UPDATE
""")
_BATCH = text(f"""
    SELECT * FROM dayu_platform.quant_decision_batches WHERE {population._BATCH_KEY} FOR UPDATE
""")
_UNITS = text(f"""
    SELECT unit_ordinal,unit_sha256 FROM dayu_platform.quant_experiment_units WHERE {population._BATCH_KEY}
    ORDER BY unit_ordinal
""")
_SLOTS = text(f"""
    SELECT arm_code,slot_sha256 FROM dayu_platform.quant_decision_slots WHERE {population._UNIT_KEY}
    ORDER BY {_ORDER}
""")
_CHECKPOINTS = text(f"""
    SELECT * FROM dayu_platform.unit_arm_continuation_checkpoints WHERE {population._UNIT_KEY}
    ORDER BY {_ORDER}
""")
_EFFECTS = text(f"""
    SELECT * FROM dayu_platform.execution_effect_bundles WHERE {population._UNIT_KEY}
    ORDER BY {_ORDER},economic_commit_ordinal
""")


@dataclass(frozen=True, slots=True)
class O11BuyVetoFixture:
    """O11 调用前的原生 Q12、已完整输入的 Q13 和三臂终态来源。"""

    unit: Row
    batch: Row
    checkpoints: tuple[Row, ...]
    terminal_effects: tuple[Row, ...]
    obligation: Row
    peers: tuple[veto.RetainedPeerProposal, ...]


def _prepare_inputs(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch,
    prepare_assessment: Callable[[Engine, Engine, Row, Row], veto.RetainedPeerAssessment],
    *, research_installed: bool,
) -> tuple[Row, Row, tuple[veto.RetainedPeerProposal, ...]]:
    """参数为隔离引擎和夹具替换器，在首次 Q13 插入绑定两个根，返回实际 BUY 义务、领取与同行提案。"""
    unit_sha = phase._named_digest(f"o11-synthetic-unit:{uuid4()}")
    slot_shas = {arm: phase._named_digest(f"o11-synthetic-slot:{arm}:{uuid4()}") for arm in _ARMS}
    unit_root = codec._domain_hash(_UNIT_DOMAIN, codec._canonical([[0, unit_sha]]))
    slot_root = codec._domain_hash(_SLOT_DOMAIN, codec._canonical([[arm, slot_shas[arm]] for arm in _ARMS]))
    batch: Row = {}
    insert = phase._insert

    def insert_with_declared_manifests(conn: Connection, table: str, row: Row) -> None:
        """只在对应物化行的首次写入交给原插入器 predeclared 摘要，重复或来源不符时抛断言。"""
        if table == phase._BATCHES:
            assert not batch and row["input_state"] == "MATERIALIZING"
            batch.update({key: row[key] for key in phase._BATCH_KEY})
            row.update(unit_manifest_root_sha256=unit_root, slot_manifest_root_sha256=slot_root)
        elif table in (phase._UNITS, phase._SLOTS):
            assert batch and all(row[key] == batch[key] for key in phase._BATCH_KEY)
            if table == phase._UNITS:
                assert row["unit_ordinal"] == 0
                row["unit_sha256"] = unit_sha
            else:
                arm = row["arm_code"]
                assert isinstance(arm, str) and arm in slot_shas and row["unit_sha256"] == unit_sha
                row["slot_sha256"] = slot_shas[arm]
        insert(conn, table, row)

    with monkeypatch.context() as patch:
        patch.setattr(phase, "_insert", insert_with_declared_manifests)
        patch.setattr(same_cut.settlement, "_DUE_LEAD", timedelta(seconds=15))
        obligation, claim, _, peers = veto.prepare_peer_no_effect(
            admin, app, patch, prepare_assessment=prepare_assessment, research_installed=research_installed,
        )
    assert all(obligation[key] == batch[key] for key in phase._BATCH_KEY)
    return obligation, claim, peers


def _complete_inputs(conn: Connection, obligation: Row) -> Row:
    """参数为管理事务与原生单元范围，核对真实人数和三个已存在的槽后进行 C13 CAS，漂移时拒绝。"""
    phase.snapshots._set_tenant(conn, obligation["tenant_id"])
    assert conn.execute(_EXPERIMENT, obligation).scalar_one() == "RUNNING"
    before: Row = dict(conn.execute(_BATCH, obligation).mappings().one())
    assert (before["input_state"], before["input_row_version"], before["sealed_at"], before["execution_state"],
            before["execution_row_version"]) == ("MATERIALIZING", 0, None, "OPEN", 0)
    assert (before["expected_unit_count"], before["eligible_unit_count"], before["ineligible_unit_count"],
            before["expected_slot_count"]) == (1, 1, 0, len(_ARMS))
    unit_rows = conn.execute(_UNITS, obligation).all()
    slot_rows = conn.execute(_SLOTS, obligation).all()
    assert unit_rows == [(0, obligation["unit_sha256"])] and tuple(row[0] for row in slot_rows) == _ARMS
    units: list[JsonValue] = [[int(ordinal), str(digest)] for ordinal, digest in unit_rows]
    slots: list[JsonValue] = [[str(arm), str(digest)] for arm, digest in slot_rows]
    assert before["unit_manifest_root_sha256"] == codec._domain_hash(_UNIT_DOMAIN, codec._canonical(units))
    assert before["slot_manifest_root_sha256"] == codec._domain_hash(_SLOT_DOMAIN, codec._canonical(slots))
    after = batch_guard._write_projection(conn, before, batch_guard._COMPLETE)
    assert after == {**before, **batch_guard._COMPLETE}
    return after


def prepare_o11_buy_veto_fixture(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *, defer_last_peer: bool = False,
    prepare_assessment: Callable[[Engine, Engine, Row, Row], veto.RetainedPeerAssessment] = _PREPARE_ASSESSMENT,
    before_settlement: Callable[[Connection], None] | None = None,
    research_installed: bool = False,
) -> O11BuyVetoFixture:
    """从真实受保护 BUY、应用 O15 和两个原生 VETO 装配 O11 当前正例。

    Args:
        admin: 独占合成 PostgreSQL 管理引擎。
        app: 正常受限执行、研究和结算的应用引擎。
        monkeypatch: 仅在输入种子分配时替换各行首次插入的精确摘要。
        defer_last_peer: 保留真正 A2 提案和槽，由调用者在缺失终态的拒绝后执行原生 O28。
        prepare_assessment: 在 Q13 物化期间提交同一单元的 REJECT 评估和首份解析。
        before_settlement: 在首次应用结算前装配本用例批准的终态时钟。
        research_installed: 已通过研究 CLI 安装共享例程。

    Returns:
        三槽已存在、执行仍为 OPEN 的 Q13 和当前已提交的各臂终态。

    Raises:
        AssertionError: 单元、槽、摘要或实际终态与预期不合时抛出。
        SQLAlchemyError: 临时夹具安装、应用经济写入或底层约束拒绝时传播。
    """
    with admin.begin() as conn:
        conn.exec_driver_sql(codec._pinned(batch_guard._SOURCE, batch_guard._SOURCE_SHA256).decode(),
                            execution_options=archive._NO_PARAMETERS)
    obligation, claim, peers = _prepare_inputs(
        admin, app, monkeypatch, prepare_assessment, research_installed=research_installed,
    )
    with admin.begin() as conn:
        batch = _complete_inputs(conn, obligation)
        effect.install_peer_no_effect_fixture(conn)
        if before_settlement is not None:
            before_settlement(conn)
    same_cut._settle_buy(admin, app, obligation, claim)
    committed_peers = peers[:-1] if defer_last_peer else peers
    for peer in committed_peers:
        with admin.begin() as conn:
            effect.commit_peer_no_effect(conn, peer.proposal)
            assert read_financial_rows(conn, peer.scope) == peer.before

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(conn, obligation["tenant_id"])
        assert population._read_batch_projection(conn, obligation) == batch
        unit = cas._read(conn, cas._UNIT, obligation)
        assert (unit["unit_state"], unit["row_version"], unit["eligibility_result"]) == ("ELIGIBLE", 1, "ELIGIBLE")
        checkpoints: tuple[Row, ...] = tuple(dict(row) for row in conn.execute(_CHECKPOINTS, obligation).mappings())
        effects: tuple[Row, ...] = tuple(dict(row) for row in conn.execute(_EFFECTS, obligation).mappings())
        expected_peer_arms = [peer.scope["arm_code"] for peer in committed_peers]
        assert [(row["arm_code"], row["state"]) for row in checkpoints] == [
            ("Q0", "SETTLED"), *((arm, "NO_EFFECT_CLOSED") for arm in expected_peer_arms),
        ]
        assert [(row["arm_code"], row["effect_kind"], row["economic_commit_ordinal"]) for row in effects] == [
            ("Q0", "ADMISSION", 2), ("Q0", "FILL", 3), ("Q0", "SETTLEMENT", 4),
            *((arm, "ADMISSION", 2) for arm in expected_peer_arms),
        ]
        terminals = effects[2:]
        assert tuple(row["execution_window_id"] for row in checkpoints) == tuple(
            row["execution_window_id"] for row in terminals
        )
    return O11BuyVetoFixture(unit, batch, checkpoints, terminals, obligation, peers)
