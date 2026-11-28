"""验证 O33 的共享来源事务栅栏兼容原 Q10 与 Q12。"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_ineligible_treatment_lines as treatment
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_FENCE = text("""
    SELECT dayu_platform._touch_outcome_final_source_fence_v1(
       :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)))
""")
_EXPERIMENT = text("""
    SELECT row_version,state FROM dayu_platform.quant_experiments
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")


def test_outcome_source_fence_keeps_original_q10_version_and_rejects_a_stale_source_snapshot(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """原 Q12 可在早装 O33 后写入，同时同事务版本与 RR 新鲜度可持久复核。"""
    admin, _ = shadow_v6_candidate_pg
    final.ingress.deployment._install(admin)
    with admin.begin() as conn:
        final._install_final(conn)
    unit, _ = treatment._seed(admin)
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        persisted = cas._read(conn, cas._UNIT, unit)
        assert (persisted["unit_state"], persisted["row_version"]) == ("INELIGIBLE", 1)
        parent_before = conn.execute(_EXPERIMENT, unit).one()
        assert tuple(parent_before) == (2, "RUNNING")

    def touch_committed_source() -> None:
        """在另一后端提交真实栅栏冲突，数据库失败向上传递。"""
        with admin.begin() as conn:
            v6._tenant(conn, unit)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            conn.execute(_FENCE, unit).one()

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as stale:
        v6._tenant(stale, unit)
        stale.exec_driver_sql("SELECT pg_current_snapshot()").scalar_one()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(touch_committed_source).result(timeout=10)
        stale.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as conflict, stale.begin_nested():
            stale.execute(_FENCE, unit).one()
        o44._assert_rejection(conflict.value, "40001", "could not serialize access due to concurrent update")
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        assert conn.execute(_EXPERIMENT, unit).one() == parent_before
