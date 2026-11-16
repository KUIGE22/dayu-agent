"""在隔离 PostgreSQL 共装原受保护 SELL 成交发行。"""

from sqlalchemy import Engine

from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment import test_b0_staged_sell_fill_t0_write as writer

_LEGACY = ("sell-fill-t0-legacy-compat.sql", "05cc5baf8e55d948b71322b3aeff74dc74a8800ab2ee6f7d3957f3b3d0064872")
_COMBINED = ("sell-admission-fill-t0-combined.sql", "9ec808282163b63a13263bb7f0dfa446cbc3bf0d704e92d2bb6e7a6acf54637b")
_DEPLOYMENT = ("sell-protected-fill-t0-deployment.sql", "1d4c4f0d15a15f0214a5f170f12d3054dab3952a3b8e5402444257c106f474e8")
_LEGACY_PROFILE = "SELECT dayu_shadow_execution._verify_sell_admission_deployment_v1()"
_PROTECTED_PROFILE = "SELECT dayu_shadow_execution._verify_sell_t0_deployment_v1()"


def install_sell_fill_t0_protected(admin: Engine) -> str:
    """使用隔离管理引擎在同一事务安装发行。返回新配置目录摘要，目录漂移时抛异常。"""
    with admin.begin() as conn:
        before = conn.exec_driver_sql(_LEGACY_PROFILE).scalar_one()
        conn.exec_driver_sql(f"DROP FUNCTION IF EXISTS {prior._BRIDGE}{prior._SIGNATURE}")
        staged._install_candidate(conn, *_LEGACY)
        writer._install_q18(conn)
        for filename, pin in writer._PINS:
            staged._install_candidate(conn, filename, pin)
        staged._install_candidate(conn, *_COMBINED)
        staged._install_candidate(conn, *_DEPLOYMENT)
        assert conn.exec_driver_sql(_LEGACY_PROFILE).scalar_one() == before
        profile = conn.exec_driver_sql(_PROTECTED_PROFILE).scalar_one()
        assert isinstance(profile, str) and len(profile) == 64 and profile != before
        return profile
