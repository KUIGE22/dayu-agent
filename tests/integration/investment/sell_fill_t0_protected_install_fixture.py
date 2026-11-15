"""在隔离 PostgreSQL 共装原受保护 SELL 成交发行。"""

from sqlalchemy import Engine

from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment import test_b0_staged_sell_fill_t0_write as writer

_LEGACY = ("sell-fill-t0-legacy-compat.sql", "0b877b0bd0115b8e4d53a2b9cac48eb20b8b46aa891a3c00c7d961a8eb213ef8")
_COMBINED = ("sell-admission-fill-t0-combined.sql", "9ec808282163b63a13263bb7f0dfa446cbc3bf0d704e92d2bb6e7a6acf54637b")
_DEPLOYMENT = ("sell-protected-fill-t0-deployment.sql", "bc34acfb59aeb6fa67c73072e02e6acf55e06d5029dcce6479e528dcabeda620")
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
