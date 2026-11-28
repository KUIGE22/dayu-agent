"""只读重算 Q60/Q68/Q69 的冻结结构闭包；不是 SQL 安装器或 F0 准入替代品。"""

import argparse
from collections.abc import Iterable
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue

_ROOT = Path(__file__).resolve().parents[1]
_ARCHIVE = "full88-native-original-schema-bootstrap-v2-parent-source-20261025"
_P1 = f"{_ARCHIVE}/p1.sql"
_SOURCE_PINS = (
    (_P1, "e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac"),
    (f"{_ARCHIVE}/parent-delta.sql", "b019f7ec747cc80a72be4459c47e83ce924ad35489aec5d42963a084c1f6d173"),
    (f"{_ARCHIVE}/bootstrap.sql", "9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6"),
)
_ROOT_TABLES = (
    "dayu_platform.human_decision_briefs",
    "dayu_platform.human_decision_brief_inputs",
    "dayu_platform.human_decision_brief_precedence_traces",
)
_MARKER = re.compile(rb"(?m)^-- P1:(\d+) ([^\n]+)\n")
_FK = re.compile(rb'ALTER TABLE "([a-z0-9_]+)"\."([a-z0-9_]+)" ADD CONSTRAINT "([a-z0-9_]+)" '
                 rb'FOREIGN KEY \((.*?)\) REFERENCES "([a-z0-9_]+)"\."([a-z0-9_]+)" \((.*?)\)', re.DOTALL)
_COLUMN_LIST = re.compile(rb'"[a-z0-9_]+"(?:,\s*"[a-z0-9_]+")*')
_P1_TABLE_COUNT = 88
_P1_FK_COUNT = 401
_MANIFEST = _ROOT / "docs/plans/m3-f3-predecessor-20261125/structure-manifest.json"


@dataclass(frozen=True, slots=True)
class P1Statement:
    """冻结文件中一个编号块的原字节区间，不执行或重写 SQL。"""

    ordinal: int
    kind: str
    subject: str
    start: int
    end: int
    body_start: int
    raw: bytes
    body: bytes


@dataclass(frozen=True, slots=True)
class ForeignKey:
    """原 P1 外键的双端完整列序列与来源编号。"""

    ordinal: int
    child: str
    name: str
    child_columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...]


def split_statements(raw: bytes) -> tuple[P1Statement, ...]:
    """参数为固定格式 P1 原字节；返回连续编号原块；缺标记、编号漂移或编码错误抛 ValueError。"""
    markers = tuple(_MARKER.finditer(raw))
    if not markers:
        raise ValueError("M3_P1_MARKERS_REQUIRED")
    result: list[P1Statement] = []
    for index, marker in enumerate(markers):
        ordinal = int(marker[1])
        if ordinal != index + 1:
            raise ValueError("M3_P1_ORDINAL_MISMATCH")
        kind, subject = marker[2].decode("ascii").split(" ", maxsplit=1)
        end = markers[index + 1].start() if index + 1 < len(markers) else len(raw)
        result.append(P1Statement(ordinal, kind, subject, marker.start(), end, marker.end(),
                                  raw[marker.start():end], raw[marker.end():end]))
    return tuple(result)


def _columns(raw: bytes) -> tuple[str, ...]:
    """参数为原外键列列表；返回精确有序标识符；表达式或空列表抛 ValueError。"""
    if _COLUMN_LIST.fullmatch(raw) is None:
        raise ValueError("M3_P1_COLUMN_LIST_INVALID")
    return tuple(value.decode("ascii") for value in re.findall(rb'"([a-z0-9_]+)"', raw))


def foreign_keys(statements: tuple[P1Statement, ...]) -> tuple[ForeignKey, ...]:
    """参数为原编号块；返回全部真实 FK；未识别 FK、错型块或双端列数不等抛 ValueError。"""
    result: list[ForeignKey] = []
    for statement in statements:
        if b" FOREIGN KEY (" not in statement.body:
            continue
        matches = tuple(_FK.finditer(statement.body))
        if statement.kind != "constraint" or len(matches) != 1:
            raise ValueError("M3_P1_FOREIGN_KEY_INVALID")
        matched = matches[0]
        child = f"{matched[1].decode()}.{matched[2].decode()}"
        parent = f"{matched[5].decode()}.{matched[6].decode()}"
        child_columns, parent_columns = _columns(matched[4]), _columns(matched[7])
        if len(child_columns) != len(parent_columns):
            raise ValueError("M3_P1_FOREIGN_KEY_ARITY_MISMATCH")
        result.append(ForeignKey(statement.ordinal, child, matched[3].decode(), child_columns, parent, parent_columns))
    return tuple(result)


def dependency_paths(roots: tuple[str, ...], keys: tuple[ForeignKey, ...]) -> dict[str, tuple[int, ...]]:
    """参数为根表与全部 FK；返回每个可达父表的最短原编号路径；无预期异常，不遗漏环中节点。"""
    by_child: dict[str, list[ForeignKey]] = {}
    for key in sorted(keys, key=lambda item: item.ordinal):
        by_child.setdefault(key.child, []).append(key)
    paths: dict[str, tuple[int, ...]] = {root: () for root in roots}
    pending = deque(roots)
    while pending:
        child = pending.popleft()
        for key in by_child.get(child, ()):
            if key.parent not in paths:
                paths[key.parent] = (*paths[child], key.ordinal)
                pending.append(key.parent)
    return paths


def _read_sources(archive_root: Path) -> tuple[bytes, list[JsonValue]]:
    """参数为独立归档父目录；返回固定 P1 与全部输入摘要；读取或摘要漂移抛 OSError/ValueError。"""
    sources: list[JsonValue] = []
    selected = b""
    for name, expected in _SOURCE_PINS:
        raw = (archive_root / name).read_bytes()
        observed = sha256(raw).hexdigest()
        if observed != expected:
            raise ValueError(f"M3_FROZEN_SOURCE_MISMATCH:{name}")
        sources.append({"path": name, "bytes": len(raw), "sha256": observed,
                        "executable": False, "classification": "diagnostic_reference_only"})
        if name == _P1:
            selected = raw
    return selected, sources


def _json_strings(values: Iterable[str]) -> list[JsonValue]:
    """参数为已排序文本序列；返回严格 JSON 标量列表；无预期异常，不转换类型。"""
    return [value for value in values]


def build_manifest(archive_root: Path) -> dict[str, JsonValue]:
    """参数为归档父目录；返回可重现非可执行结构清单；来源、数量或闭包不完整抛读取/校验异常。"""
    raw, sources = _read_sources(archive_root)
    statements = split_statements(raw)
    keys = foreign_keys(statements)
    tables = {statement.subject: statement for statement in statements if statement.kind == "table"}
    if len(tables) != _P1_TABLE_COUNT or len(keys) != _P1_FK_COUNT or not set(_ROOT_TABLES) <= tables.keys():
        raise ValueError("M3_P1_SOURCE_COUNTS_MISMATCH")
    paths = dependency_paths(_ROOT_TABLES, keys)
    selected = tuple(statement for statement in statements if statement.kind not in ("role", "extension") and any(
        statement.subject == table or statement.subject.startswith((f"{table}.", f"{table}:"))
        for table in paths if table in tables
    ))
    ordinals: list[JsonValue] = [statement.ordinal for statement in selected]
    table_rows: list[JsonValue] = []
    for name in sorted(paths.keys() & tables.keys()):
        required_path: list[JsonValue] = [ordinal for ordinal in paths[name]]
        table_rows.append({
            "name": name, "create_id": tables[name].ordinal,
            "create_line": raw.count(b"\n", 0, tables[name].body_start) + 1,
            "create_sha256": sha256(tables[name].raw).hexdigest(), "required_path": required_path,
            "parents": _json_strings(sorted({key.parent for key in keys if key.child == name})),
        })
    selected_keys: list[JsonValue] = [
        {"id": key.ordinal, "child": key.child, "constraint": key.name,
         "parent": key.parent, "sha256": sha256(statements[key.ordinal - 1].raw).hexdigest()}
        for key in keys if key.child in paths
    ]
    return {
        "format": "DAYU_M3_F3_STRUCTURE_AUDIT_V1", "status": "BLOCKED_F0_AUTHORITY_EXTENSION_REQUIRED",
        "installable": False, "roots": _json_strings(_ROOT_TABLES), "source_assets": sources,
        "p1_total_tables": len(tables), "p1_total_foreign_keys": len(keys),
        "required_p1_tables": table_rows, "external_parents": _json_strings(sorted(paths.keys() - tables.keys())),
        "required_foreign_keys": selected_keys, "source_projection_in_original_order": ordinals,
        "source_projection_sha256": sha256(b"".join(statement.raw for statement in selected)).hexdigest(),
        "execution_plan": None,
        "unresolved": [
            "F0_B_and_I_catalogs_are_closed_over_the_complete_platform_relation_and_routine_sets",
            "Q01_and_exact_ARC_authority_keys_must_come_from_real_F0_not_diagnostic_parent_delta",
            "public_alembic_0009_is_not_an_admitted_F0_head_and_two_extension_DAG_is_not_admitted",
            "P1_structure_projection_is_not_the_original_guard_writer_role_and_codec_closure",
        ],
    }


def render_manifest(manifest: dict[str, JsonValue]) -> str:
    """参数为完整清单；返回确定性 UTF-8 JSON 文本；不支持的值抛 JSON 编码异常。"""
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    """参数来自命令行；只打印清单或核对结果，不写文件；错源、清单漂移或参数错误退出失败。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", type=Path, default=_ROOT.parent)
    parser.add_argument("--print-manifest", action="store_true")
    arguments = parser.parse_args()
    generated = render_manifest(build_manifest(arguments.archive_root))
    if arguments.print_manifest:
        print(generated, end="")
        return
    if _MANIFEST.read_bytes() != generated.encode("utf-8"):
        raise SystemExit("M3_STRUCTURE_MANIFEST_MISMATCH")
    print("M3_STRUCTURE_MANIFEST: PASS; frozen closure matches; installable=false")


if __name__ == "__main__":
    main()
