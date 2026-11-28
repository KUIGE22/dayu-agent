"""任务40独立生成反例、拒绝账完整性与真实探针回读测试。"""

from copy import deepcopy
from hashlib import sha256

import pytest

from utils.q60_boundary_audit import BASE, ROOT
from utils.q60_pg16_ast import record
from utils.q60_signing import OUTPUT, build, document, independent_sql, render
from utils.check_q60_install_order import rows, text_value
from utils.q60_generated_selectors import load_generated_units


@pytest.mark.parametrize('ordinal', range(13))
def test_independent_generation_matches_pinned_runtime(ordinal: int) -> None:
    """参数为生成物序号；返回无；规格/完整SQL/动作摘要不相等抛断言。"""
    manifest = document(ROOT / BASE / 'generated-selectors-v1.json')
    unit = rows(manifest, 'units')[ordinal]
    independent = independent_sql(unit)
    runtime = b''.join(load_generated_units(ROOT, manifest)[text_value(unit['id'])])
    assert independent == runtime
    assert sha256(independent).hexdigest() == record(record(unit['generation'])['bundle_pin'])['sha256']


def test_wrong_signature_and_missing_action_cannot_match() -> None:
    """参数无；返回无；错关系或缺REVOKE仍匹配原bundle抛断言。"""
    manifest = document(ROOT / BASE / 'generated-selectors-v1.json')
    unit = rows(manifest, 'units')[0]
    original = independent_sql(unit)
    corrupted = deepcopy(unit)
    record(corrupted['generation'])['relation'] = 'wrong_relation'
    assert independent_sql(corrupted) != original
    assert original.split(b'REVOKE')[0] != original


def test_evidence_coverage_and_missing_evidence_never_signs() -> None:
    """参数无；返回无；漏ID、重复ID、缺证却签发或两许可放开抛断言。"""
    probes = document(ROOT / OUTPUT / 'signing-probes.json')
    entries = build(ROOT, probes)
    assert len(entries) == 118
    assert len({(entry['id'], entry['category']) for entry in entries}) == 118
    assert sum(entry['status'] == '待交付' for entry in entries) == 25
    assert sum(entry['status'] == '仍拒绝' for entry in entries) == 93
    assert not any(entry['installable'] or entry['live_acl_verified'] for entry in entries)
    assert all(entry['status'] != '已签发' for entry in build(ROOT, {}))
    assert (ROOT / OUTPUT / 'signing-evidence.md').read_text() == render(entries)


def test_real_pg_probe_rollback_and_membership_semantics() -> None:
    """参数无；返回无；PG版本、网络、整根回滚或成员语义错抛断言。"""
    probes = document(ROOT / OUTPUT / 'signing-probes.json')
    assert probes['server_version_num'] == '160014'
    assert probes['network'] == 'none'
    for key, value in probes.items():
        if key in ('image', 'server_version_num', 'network'):
            continue
        probe = record(value)
        assert probe['root_rollback_exact'] is True
        assert probe['before'] == probe['restored']
    assert record(probes['wildcard_membership'])['sqlstates'] == ['00000']
