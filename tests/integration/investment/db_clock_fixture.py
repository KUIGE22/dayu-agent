"""隔离 PostgreSQL 容器时钟的单调性补偿。

容器宿主机（Colima `default` 配置，Lima + Apple Virtualization.framework，`vmType: vz`）
的 `CLOCK_REALTIME` 非单调。实测 `systemd-timesyncd` 运行期间约每 9 秒向后步进一次，
幅度 123–192 毫秒；停掉后降到约每 110 秒一次，幅度 47–167 毫秒。同一进程内
`CLOCK_MONOTONIC` 连续推进，因此这是软件步进校正，不是虚拟机暂停。`clock_timestamp()`
与 `statement_timestamp()` 按定义都不保证单调，于是同一测试内先后两次读数可能倒退。

原生守卫要求"后写行的时间戳不早于已写入的父行"，这类倒退会让合法写入被拒绝，
表现为与业务无关的间歇失败。

本模块只做一件事：有界等待数据库时钟追平给定下限。它不改变任何守卫，也不放宽
时间顺序语义；若在等待上限内仍未追平，则以断言暴露真实数据。上限 2 秒覆盖实测
最大步进幅度（约 0.2 秒）一个数量级以上，但远小于 NTP 两次步进之间的间隔，
因此它只在真正需要追平时付出等待，不会掩盖持续性时钟异常。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Connection, text

_CATCHUP_CAP_SECONDS = 2

_CATCHUP = text("""
    SELECT pg_catalog.pg_sleep(greatest(0, least(:cap, extract(epoch FROM
        (CAST(:floor AS timestamptz) - pg_catalog.clock_timestamp())))))
""")


def wait_clock_after(conn: Connection, floor: datetime) -> datetime:
    """有界等待数据库时钟追平下限后返回该时钟读数。

    Args:
        conn: 已设置租户的事务连接。
        floor: 必须达到的最早时点，取自已封存行的 sealed_at。
    Returns:
        不小于 floor 的数据库 clock_timestamp() 读数。
    Raises:
        AssertionError: 有界等待内数据库时钟仍未追平 floor。
    """
    conn.execute(_CATCHUP, {"floor": floor, "cap": _CATCHUP_CAP_SECONDS})
    stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime) and stamp >= floor, (
        f"隔离库时钟未追上已封存时点：floor={floor!s} clock={stamp!s}"
    )
    return stamp
