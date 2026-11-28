"""冻结结构审计器的纯解析测试；不导入安装器、不访问数据库。"""

import pytest

from utils.audit_m3_predecessor_closure import dependency_paths, foreign_keys, split_statements

_TABLES = b'-- P1:1 table dayu_platform.child\nCREATE TABLE "dayu_platform"."child" (id uuid);\n'
_FOREIGN = (b'-- P1:2 constraint dayu_platform.child.parent_fk\n'
            b'ALTER TABLE "dayu_platform"."child" ADD CONSTRAINT "parent_fk" '
            b'FOREIGN KEY ("tenant_id", "id") REFERENCES "dayu_platform"."parent" ("tenant_id", "id") '
            b'MATCH FULL ON DELETE RESTRICT;\n')


def test_original_byte_slices_and_full_key_column_order() -> None:
    """参数无；返回无，断言原字节区间、标识和双端列序列精确保留；失配抛断言。"""
    raw = _TABLES + _FOREIGN
    statements = split_statements(raw)
    assert b"".join(statement.raw for statement in statements) == raw
    for statement in statements:
        assert raw[statement.start:statement.end] == statement.raw
        assert raw[statement.body_start:statement.end] == statement.body
    key, = foreign_keys(statements)
    assert (key.ordinal, key.child, key.name, key.parent) == (2, "dayu_platform.child", "parent_fk", "dayu_platform.parent")
    assert key.child_columns == key.parent_columns == ("tenant_id", "id")


@pytest.mark.parametrize("raw", [b"", _TABLES.replace(b"P1:1", b"P1:2"), _TABLES + _FOREIGN.replace(b"P1:2", b"P1:1")])
def test_marker_gaps_missing_or_duplicate_ordinals_rejected(raw: bytes) -> None:
    """参数为坏标记原字节；返回无，断言缺失、缺号、重号均拒绝；未拒绝抛断言。"""
    with pytest.raises(ValueError, match="^M3_P1_(MARKERS_REQUIRED|ORDINAL_MISMATCH)$"):
        split_statements(raw)


@pytest.mark.parametrize(("old", "new", "message"), [
    (b"constraint ", b"table ", "M3_P1_FOREIGN_KEY_INVALID"),
    (b'("tenant_id", "id") REFERENCES', b'("id" + 1) REFERENCES', "M3_P1_COLUMN_LIST_INVALID"),
    (b'parent" ("tenant_id", "id")', b'parent" ("id")', "M3_P1_FOREIGN_KEY_ARITY_MISMATCH"),
])
def test_malformed_or_unrecognized_foreign_key_fails_closed(old: bytes, new: bytes, message: str) -> None:
    """参数为坏 FK 替换及错误码；返回无，断言不可识别语法不被静默漏算；未拒绝抛断言。"""
    with pytest.raises(ValueError, match=f"^{message}$"):
        foreign_keys(split_statements(_TABLES + _FOREIGN.replace(old, new)))


def test_closure_keeps_external_parent_and_stops_at_cycle() -> None:
    """参数无；返回无，断言外部父表不丢失且有环也能终止，不把自身依赖伪作新节点；失配抛断言。"""
    reverse = _FOREIGN.replace(b"P1:2", b"P1:3").replace(b'"child" ADD', b'"parent" ADD').replace(
        b'REFERENCES "dayu_platform"."parent"', b'REFERENCES "dayu_platform"."child"')
    keys = foreign_keys(split_statements(_TABLES + _FOREIGN + reverse))
    paths = dependency_paths(("dayu_platform.child",), keys)
    assert paths == {"dayu_platform.child": (), "dayu_platform.parent": (2,)}


def test_shortest_original_key_path_is_deterministic() -> None:
    """参数无；返回无，断言相同父表的多条 FK 仅选最早编号的最短路径；失配抛断言。"""
    duplicate = _FOREIGN.replace(b"P1:2", b"P1:3").replace(b'"parent_fk"', b'"later_fk"')
    keys = foreign_keys(split_statements(_TABLES + _FOREIGN + duplicate))
    assert dependency_paths(("dayu_platform.child",), tuple(reversed(keys)))["dayu_platform.parent"] == (2,)
