"""为合成原保护 BUY 测试调用正式的 Genesis8 共装配方。"""

from os import environ
from pathlib import Path

from sqlalchemy import Connection

from utils.shadow_o16_genesis8 import GENESIS_VERIFY_SHA256 as GENESIS_VERIFY_SHA256
from utils.shadow_o16_genesis8 import _replace_once as _replace_once
from utils.shadow_o16_genesis8 import install_genesis8, load_genesis8_plan

_ARCHIVE_ROOT_ENV = "DAYU_O44_ARCHIVE_ROOT"


def install_genesis8_for_protected_buy(conn: Connection) -> None:
    """用原固定归档装配测试库；源或物理目录漂移时拒绝。"""
    configured = environ.get(_ARCHIVE_ROOT_ENV)
    root = Path(configured).expanduser() if configured else Path(__file__).resolve().parents[4]
    install_genesis8(conn, load_genesis8_plan(root))
