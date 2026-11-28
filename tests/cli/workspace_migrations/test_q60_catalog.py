"""Q60 双视图、精确 N/U/D/E 与独立封存的纯函数对抗测试。"""

from dataclasses import replace
from pathlib import Path
from hashlib import sha256
import json

import pytest

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.q60_formal.catalog import project_node_tree, _reference
from dayu.investment.storage.q60_formal.identity import (
    CatalogEntry, CatalogError, CatalogSnapshot, ExpectedCatalog, array, build_reference_candidate,
    canonical, compare_catalogs, compare_entries, integer, load_expected, record, text, verify_catalogs,
)

_SOURCE = "a" * 64


def _entry(catalog: str, name: str, number: int = 1) -> CatalogEntry:
    """参数为目录、身份与字段值；返回不可变完整条目；非 JSON 值会抛异常。"""
    return CatalogEntry(catalog, name, canonical({"field": number}))


def _snapshot(instance: str, *, target: bool = False,
              entries: tuple[CatalogEntry, ...] = ()) -> CatalogSnapshot:
    """参数为实例、来源及完整条目；返回双视图测试快照；重复身份抛 CatalogError。"""
    return CatalogSnapshot(instance, "target" if target else "reference", canonical({"pg": "160014"}),
                           entries, entries, "[]", '[1,1,"1"]')


def _candidate() -> tuple[CatalogSnapshot, CatalogSnapshot, ExpectedCatalog]:
    """参数无；返回独立双参考形成的候选和目标两端；无预期异常。"""
    old = (_entry("pg_proc", "external"),)
    new = (*old, _entry("pg_class", "new"), _entry("pg_depend", "edge"))
    candidate = build_reference_candidate(_snapshot("ref1", entries=old), _snapshot("ref1", entries=new),
                                          _snapshot("ref2", entries=old), _snapshot("ref2", entries=new),
                                          source_sha256=_SOURCE, external=(("pg_proc", "external"),))
    return _snapshot("target", target=True, entries=old), _snapshot("target", target=True, entries=new), candidate


def test_exact_four_sets_and_duplicate_identity() -> None:
    """参数无；返回无；N/U/删除/D 增删分类不精确或身份重复未拒绝抛断言。"""
    before = (_entry("pg_class", "gone"), _entry("pg_proc", "change"), _entry("pg_depend", "removed-edge"))
    after = (_entry("pg_type", "new"), _entry("pg_proc", "change", 2), _entry("pg_shdepend", "added-edge"))
    delta = compare_entries(before, after)
    assert [row.identity for row in delta.added] == ["new"]
    assert [row.identity for row in delta.removed] == ["gone"]
    assert delta.changed == ((before[1], after[1]),)
    assert delta.dependencies_removed == (before[2],)
    assert delta.dependencies_added == (after[2],)
    with pytest.raises(CatalogError, match="DUPLICATE"):
        compare_entries((before[0], before[0]), ())


def test_seal_roundtrip_is_exclusive_and_not_mutable(tmp_path: Path) -> None:
    """参数为临时路径；返回无；覆盖封存、错误摘要或序列化丢内容未拒绝抛断言。"""
    before, after, expected = _candidate()
    assert verify_catalogs(before, after, expected, source_sha256=_SOURCE).added
    path = tmp_path / "sealed.json"
    expected.seal(path)
    assert load_expected(path, expected.sha256) == expected
    with pytest.raises(FileExistsError):
        expected.seal(path)
    with pytest.raises(CatalogError, match="DIGEST"):
        load_expected(path, "0" * 64)
    document = after.document()
    assert document["Craw"] and document["Clogical"]
    assert document["Craw_sha256"] == after.raw_sha256
    assert document["Clogical_sha256"] == after.logical_sha256
    assert '"status":"candidate"' in expected.payload


@pytest.mark.parametrize("mutation", ("extra", "missing", "changed", "edge-extra", "edge-missing", "external", "raw", "baseline", "env", "source", "instance"))
def test_each_target_drift_is_rejected(mutation: str) -> None:
    """参数为单点变异；返回无；目标反推、原行或 N/U/D/E 变异被放行抛断言。"""
    before, after, expected = _candidate()
    entries = list(after.logical)
    if mutation == "extra":
        entries.append(_entry("pg_type", "extra"))
    elif mutation == "missing":
        entries = [row for row in entries if row.catalog != "pg_class"]
    elif mutation == "changed":
        entries[1] = _entry("pg_class", "new", 2)
    elif mutation == "edge-extra":
        entries.append(_entry("pg_depend", "extra-edge"))
    elif mutation == "edge-missing":
        entries = [row for row in entries if row.catalog != "pg_depend"]
    elif mutation == "external":
        entries[0] = _entry("pg_proc", "external", 2)
    elif mutation == "raw":
        after = replace(after, raw=(_entry("pg_proc", "external", 2), *after.raw[1:]))
    elif mutation == "baseline":
        before = replace(before, logical=())
    elif mutation == "env":
        before, after = replace(before, environment='{"pg":"17"}'), replace(after, environment='{"pg":"17"}')
    elif mutation == "source":
        before, after = replace(before, source="reference"), replace(after, source="reference")
    elif mutation == "instance":
        before, after = replace(before, instance="ref1"), replace(after, instance="ref1")
    after = replace(after, logical=tuple(entries))
    with pytest.raises(CatalogError):
        verify_catalogs(before, after, expected, source_sha256=_SOURCE)


@pytest.mark.parametrize("fault", ("target", "same-instance", "before", "after", "environment", "digest", "update", "removal", "external", "external-duplicate"))
def test_reference_cannot_self_approve_or_hide_mutations(fault: str) -> None:
    """参数为参考候选单点错误；返回无；不独立来源或未裁定转移未阻断抛断言。"""
    before = _snapshot("ref1", entries=(_entry("pg_proc", "external"),))
    after = replace(before, logical=(*before.logical, _entry("pg_class", "new")))
    replay_before, replay_after = replace(before, instance="ref2"), replace(after, instance="ref2")
    source = _SOURCE
    external = (("pg_proc", "external"),)
    if fault == "target":
        before, after = replace(before, source="target"), replace(after, source="target")
    elif fault == "same-instance":
        replay_before, replay_after = replace(replay_before, instance="ref1"), replace(replay_after, instance="ref1")
    elif fault == "before":
        replay_before = replace(replay_before, logical=())
    elif fault == "after":
        replay_after = replace(replay_after, logical=())
    elif fault == "environment":
        replay_before, replay_after = replace(replay_before, environment="{}"), replace(replay_after, environment="{}")
    elif fault == "digest":
        source = "invalid"
    elif fault == "update":
        after = replace(after, logical=(_entry("pg_proc", "external", 2), after.logical[1]))
        replay_after = replace(after, instance="ref2")
    elif fault == "removal":
        after, replay_after = replace(after, logical=()), replace(replay_after, logical=())
    elif fault == "external":
        external = (("pg_proc", "missing"),)
    elif fault == "external-duplicate":
        external = (*external, *external)
    with pytest.raises(CatalogError):
        build_reference_candidate(before, after, replay_before, replay_after, source_sha256=source, external=external)


def test_explicit_updates_removals_and_external_protection() -> None:
    """参数无；返回无；精确授权 U/删除不工作或 E 被许可转移抛断言。"""
    before = _snapshot("ref1", entries=(_entry("pg_proc", "change"), _entry("pg_class", "gone")))
    after = replace(before, logical=(_entry("pg_proc", "change", 2),))
    candidate = build_reference_candidate(before, after, replace(before, instance="ref2"), replace(after, instance="ref2"),
                                          source_sha256=_SOURCE, allowed_updates=(("pg_proc", "change"),),
                                          allowed_removals=(("pg_class", "gone"),))
    delta = verify_catalogs(replace(before, instance="target", source="target"),
                            replace(after, instance="target", source="target"), candidate, source_sha256=_SOURCE)
    assert delta.changed and delta.removed
    with pytest.raises(CatalogError, match="EXTERNAL_CHANGED"):
        build_reference_candidate(before, after, replace(before, instance="ref2"), replace(after, instance="ref2"),
                                  source_sha256=_SOURCE, allowed_updates=(("pg_proc", "change"),),
                                  allowed_removals=(("pg_class", "gone"),), external=(("pg_proc", "change"),))


@pytest.mark.parametrize("fault", ("root", "transaction", "version", "entry", "record", "text", "int", "array", "snapshot", "expected", "expected-version", "source-digest"))
def test_invalid_shapes_and_identities_fail_closed(fault: str) -> None:
    """参数为非法形状；返回无；任何不合法值被强制转换或悄悄接受抛断言。"""
    before, after, expected = _candidate()
    with pytest.raises(CatalogError):
        if fault == "root":
            compare_catalogs(before, replace(after, instance="other"))
        elif fault == "transaction":
            compare_catalogs(before, replace(after, root='[1,1,"2"]'))
        elif fault == "version":
            replace(before, version="unknown")
        elif fault == "entry":
            CatalogEntry("", "", "{}")
        elif fault == "record":
            record([])
        elif fault == "text":
            text(1)
        elif fault == "int":
            integer(True)
        elif fault == "array":
            array({})
        elif fault == "snapshot":
            replace(before, instance="")
        elif fault == "expected":
            ExpectedCatalog("{}", "0" * 64)
        elif fault == "expected-version":
            manifest = record(json.loads(expected.payload))
            manifest["version"] = "unknown"
            payload = canonical(manifest)
            verify_catalogs(before, after, ExpectedCatalog(payload, sha256(payload.encode()).hexdigest()), source_sha256=_SOURCE)
        else:
            verify_catalogs(before, after, expected, source_sha256="b" * 64)


def test_node_oid_mapping_does_not_replace_datum_typmod_or_attnum() -> None:
    """参数无；返回无；仅声明 OID 字段应映射，Datum/typmod/常量数字保留，否则抛断言。"""
    value = "{CONST :consttype 23 :consttypmod -1 :constcollid 0 :constlen 4 :constbyval true :constisnull false :location 99 :constvalue 4 [ 23 0 0 0 0 0 0 0 ]}"
    result = project_node_tree(value, {("pg_type", 23): "integer"})
    assert ':consttype "integer"' in result
    assert ":constvalue 4 [ 23 0 0 0 0 0 0 0 ]" in result
    assert ":consttypmod -1" in result and ":location 99" in result
    assert _reference({}, "pg_type", 0) == 0
    with pytest.raises(CatalogError, match="UNRESOLVED"):
        _reference({}, "pg_type", 100000)


@pytest.mark.parametrize("value", (
    "{UNKNOWN :type 23}", "{VAR :unknown 1}", "{CONST :consttype 26}", "{CONST :consttype 20000}",
    "{BOOLEXPR :boolop and :args <>}", "{BOOLEXPR :boolop and :boolop and}", "}", ":type 23", "{BOOLEXPR",
))
def test_unknown_nodes_fields_oid_datums_and_shapes_rejected(value: str) -> None:
    """参数为未知/非法 PG 树；返回无；未阻断抛断言。"""
    with pytest.raises(CatalogError):
        project_node_tree(value, {})


@pytest.mark.parametrize("datum", ("4 [ 23 0 0 0 0 0 0 0 ]", "<>"))
def test_typed_regclass_datum_is_mapped_without_touching_padding(datum: str) -> None:
    """参数为 PG16 的 regclass Datum 或 NULL；返回无；地址未按声明类型解析抛断言。"""
    tree = "{CONST :consttype 2205 :consttypmod -1 :constcollid 0 :constlen 4 :constbyval true :constisnull false :location -1 :constvalue " + datum + "}"
    result = project_node_tree(tree, {("pg_type", 2205): "regclass", ("pg_class", 23): "sequence"})
    assert ('"address":"sequence"' in result) if datum != "<>" else (":constvalue <>" in result)


@pytest.mark.parametrize("datum", ("8 [ 23 0 0 0 0 0 0 0 ]", "4 ( 23 )", "4 [ 23 ]", "4 [ 23 0 0 0 1 0 0 0 ]", "4 [ 256 0 0 0 0 0 0 0 ]"))
def test_regclass_unknown_storage_shape_is_rejected(datum: str) -> None:
    """参数为不属于固定 PG16 构建的 Datum；返回无；错误形状被接受抛断言。"""
    with pytest.raises(CatalogError, match="DATUM_SHAPE"):
        project_node_tree("{CONST :consttype 2205 :constvalue " + datum + "}", {("pg_type", 2205): "regclass"})


def test_raw_oid_and_physical_fields_cannot_hide_in_allowed_update() -> None:
    """参数无；返回无；即使 U 已裁定，OID/物理字段的未声明漂移仍必须拒绝。"""
    logical_old = CatalogEntry("pg_class", "table", '{"definition":1,"oid":"table"}')
    logical_new = replace(logical_old, value='{"definition":2,"oid":"table"}')
    raw_old = replace(logical_old, value='{"definition":1,"oid":17000,"physical":9}')
    raw_new = replace(logical_old, value='{"definition":2,"oid":17000,"physical":9}')
    before = replace(_snapshot("ref1", entries=(logical_old,)), raw=(raw_old,))
    after = replace(before, logical=(logical_new,), raw=(raw_new,))
    expected = build_reference_candidate(before, after, replace(before, instance="ref2"), replace(after, instance="ref2"),
                                         source_sha256=_SOURCE, allowed_updates=(("pg_class", "table"),))
    target_before = replace(before, instance="target", source="target")
    target_after = replace(after, instance="target", source="target")
    verify_catalogs(target_before, target_after, expected, source_sha256=_SOURCE)
    for raw in ('{"definition":2,"oid":17001,"physical":9}', '{"definition":2,"oid":17000,"physical":10}'):
        with pytest.raises(CatalogError, match="RAW_DRIFT"):
            verify_catalogs(target_before, replace(target_after, raw=(replace(raw_new, value=raw),)), expected, source_sha256=_SOURCE)
    with pytest.raises(CatalogError, match="RAW_ROW_MISSING"):
        verify_catalogs(target_before, replace(target_after, raw=()), expected, source_sha256=_SOURCE)


def test_acl_null_empty_and_grantor_are_distinct() -> None:
    """参数无；返回无；NULL、空 ACL、grantor 和 grant option 均不得被归一成相等。"""
    before = (CatalogEntry("pg_proc", "f", canonical({"acl": None})),)
    values: tuple[JsonValue, ...] = ([], ["r=X/owner"], ["r=X/other_grantor"], ["r=X*/owner"])
    for value in values:
        assert compare_entries(before, (CatalogEntry("pg_proc", "f", canonical({"acl": value})),)).changed
