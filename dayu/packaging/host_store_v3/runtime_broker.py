"""HostStore v3 P0 分发入口的固定未激活回执。"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Literal

__all__ = [
    "HostStoreV3P0RuntimeBrokerDispositionV1",
    "HostStoreV3P0RuntimeBrokerReadbackV1",
    "run_host_store_v3_p0_runtime_stub_v1",
    "main",
]

_READBACK_SCHEMA: Literal["HOST_STORE_V3_P0_RUNTIME_BROKER_READBACK_V1"] = (
    "HOST_STORE_V3_P0_RUNTIME_BROKER_READBACK_V1"
)
_READBACK_VERSION: Literal[1] = 1
_SUCCESS_EXIT_CODE = 0
_ARGV_EXIT_CODE = 64
_ARGV_ERROR = "HOST_STORE_V3_P0_RUNTIME_NOT_ACTIVATED:ARGV\n"


class HostStoreV3P0RuntimeBrokerDispositionV1(str, Enum):
    """P0 入口唯一可报告的未激活状态。"""

    NOT_ACTIVATED = "NOT_ACTIVATED"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreV3P0RuntimeBrokerReadbackV1:
    """固定版本、schema 和处置组成的三字段回执。"""

    schema_name: Literal["HOST_STORE_V3_P0_RUNTIME_BROKER_READBACK_V1"]
    schema_version: Literal[1]
    disposition: HostStoreV3P0RuntimeBrokerDispositionV1


def run_host_store_v3_p0_runtime_stub_v1(argv: Sequence[str]) -> int:
    """校验空参数并输出固定 P0 回执。

    Args:
        argv: 已去除命令名称的应用参数序列。

    Returns:
        空参数输出回执并返回 0，非空参数输出固定错误并返回 64。

    Raises:
        OSError: 标准输出或标准错误写入失败。
    """
    if argv:
        sys.stderr.write(_ARGV_ERROR)
        return _ARGV_EXIT_CODE
    readback = HostStoreV3P0RuntimeBrokerReadbackV1(
        schema_name=_READBACK_SCHEMA,
        schema_version=_READBACK_VERSION,
        disposition=HostStoreV3P0RuntimeBrokerDispositionV1.NOT_ACTIVATED,
    )
    payload = {
        "disposition": readback.disposition.value,
        "schema_name": readback.schema_name,
        "schema_version": readback.schema_version,
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    return _SUCCESS_EXIT_CODE


def main(argv: Sequence[str] | None = None) -> int:
    """将显式参数或进程参数交给唯一 P0 stub。

    Args:
        argv: 显式应用参数，None 使用当前进程的命令行参数。

    Returns:
        唯一 stub 返回的退出码。

    Raises:
        OSError: 标准输出或标准错误写入失败。
    """
    runtime_argv = tuple(sys.argv[1:] if argv is None else argv)
    return run_host_store_v3_p0_runtime_stub_v1(runtime_argv)
