"""验证冻结的 ADMISSION 投影函数与实际 FILL 配置共同安装。"""

from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import admission_projection_recipe as recipe
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment.admission_projection_recipe_coinstall import (
    install_admission_projection_recipe_after_fill_config,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PROJECTION = text("""
    SELECT dayu_fill_control._admission_q016_projection_v1(
        json_populate_record(NULL::dayu_platform.shadow_cash_accounts,'{}'::json)
    )
""")


def test_frozen_recipe_shares_fill_config_schema_without_new_access(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """核对同装权限和真实函数调用，并拒绝权限漂移。"""
    admin, app = shadow_v6_candidate_pg
    binding._install(admin)
    with admin.begin() as conn:
        with pytest.raises(ValueError, match="ADMISSION_RECIPE_COINSTALL_IDENTITY"), conn.begin_nested():
            conn.exec_driver_sql("GRANT CREATE ON SCHEMA dayu_fill_control TO dayu_platform_function_owner")
            install_admission_projection_recipe_after_fill_config(conn)
        install_admission_projection_recipe_after_fill_config(conn)
        assert conn.exec_driver_sql("""
            SELECT pg_catalog.has_schema_privilege('dayu_shadow_fill_publisher','dayu_fill_control','USAGE'),
                   pg_catalog.has_type_privilege('dayu_shadow_fill_publisher',
                       'dayu_fill_control.producer_config_v1','USAGE'),
                   pg_catalog.has_schema_privilege('dayu_platform_function_owner','dayu_fill_control','CREATE')
        """).one() == (True, True, False)
        conn.exec_driver_sql(f"SET LOCAL ROLE {recipe._OWNER}")
        with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
            conn.execute(_PROJECTION).scalar_one()
        runtime._assert_rejection(invalid.value, "22023", "ADMISSION_KNOWN_E_REQUIRED")

    v6._assert_rejected(
        app,
        _PROJECTION,
        {"tenant": uuid4()},
        "42501",
        "permission denied for schema dayu_fill_control",
    )
