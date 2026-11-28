"""离线比较两个 Q60 完整快照；仅诊断，不从目标目录签发期望、不运行安装。

用法：python -m utils.q60_catalog_diff before.json after.json --view logical
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dayu.investment.storage.q60_formal.identity import (
    CatalogEntry, CatalogError, array, canonical, compare_entries, record, text,
)


def _read(path: Path, view: str) -> tuple[CatalogEntry, ...]:
    """参数为快照路径及视图名；返回完整条目；文件、JSON 或目录形状错误传播。"""
    document = record(json.loads(path.read_text(encoding="utf-8")))
    key = "Clogical" if view == "logical" else "Craw"
    entries: list[CatalogEntry] = []
    for value in array(document[key]):
        row = record(value)
        entries.append(CatalogEntry(text(row["catalog"]), text(row["identity"]), canonical(row["value"])))
    if not entries:
        raise CatalogError("Q60_CATALOG_EMPTY_SNAPSHOT")
    return tuple(entries)


def main() -> None:
    """参数来自命令行；输出 N/U/删除及依赖增删全文后返回无；IO/校验错误传播，差量非空退出 1。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--view", choices=("raw", "logical"), default="logical")
    arguments = parser.parse_args()
    delta = compare_entries(_read(arguments.before, arguments.view), _read(arguments.after, arguments.view))
    print(canonical(delta.document()))
    if any((delta.added, delta.removed, delta.changed, delta.dependencies_added, delta.dependencies_removed)):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
