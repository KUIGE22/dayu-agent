"""C0独立synthetic literal oracle及guard测试；不是native/来源/DB或真实human证明。"""
from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from typing import Literal, TypeAlias
from uuid import UUID

_UNIT_ROOT = Path(__file__).resolve().parents[2]
if Path.cwd().resolve() != _UNIT_ROOT:
    raise RuntimeError("C0_TEST_CWD")
for _loaded_name in tuple(sys.modules):
    if _loaded_name == "dayu" or _loaded_name.startswith("dayu."):
        _loaded_module = sys.modules.get(_loaded_name)
        if _loaded_module is None or _loaded_module.__spec__ is None or _loaded_module.__spec__.origin is None:
            raise RuntimeError("C0_TEST_PRELOADED_ORIGIN")
        if not Path(_loaded_module.__spec__.origin).resolve().is_relative_to(_UNIT_ROOT):
            raise RuntimeError("C0_TEST_FOREIGN_ORIGIN")
sys.path.insert(0, str(_UNIT_ROOT))
_dayu_spec = importlib.util.find_spec("dayu")
if _dayu_spec is None or _dayu_spec.origin is None or Path(_dayu_spec.origin).resolve() != _UNIT_ROOT / "dayu/__init__.py":
    raise RuntimeError("C0_TEST_SPEC_ORIGIN")

import pytest
import dayu.contracts.agent_canonical_json as canonical
from dayu.contracts.agent_canonical_json import (
    CanonicalArray, CanonicalInteger, CanonicalRecord, CanonicalValue,
)
import dayu.investment.domain.native_proposal_constructor as constructor

if Path(canonical.__file__).resolve() != _UNIT_ROOT / "dayu/contracts/agent_canonical_json.py":
    raise RuntimeError("C0_TEST_CODEC_ORIGIN")
if Path(constructor.__file__).resolve() != _UNIT_ROOT / "dayu/investment/domain/native_proposal_constructor.py":
    raise RuntimeError("C0_TEST_SUBJECT_ORIGIN")
_codec_spec = importlib.util.find_spec("dayu.contracts.agent_canonical_json")
_subject_spec = importlib.util.find_spec("dayu.investment.domain.native_proposal_constructor")
if _codec_spec is None or _codec_spec.origin is None or Path(_codec_spec.origin).resolve() != Path(canonical.__file__).resolve():
    raise RuntimeError("C0_TEST_CODEC_SPEC")
if _subject_spec is None or _subject_spec.origin is None or Path(_subject_spec.origin).resolve() != Path(constructor.__file__).resolve():
    raise RuntimeError("C0_TEST_SUBJECT_SPEC")
print(json.dumps({"C0_IMPORT_ORIGINS": {
    "sys_path": tuple(sys.path), "dayu_spec": _dayu_spec.origin,
    "codec_spec": _codec_spec.origin, "subject_spec": _subject_spec.origin,
    "test": str(Path(__file__).resolve()), "codec": str(Path(canonical.__file__).resolve()),
    "subject": str(Path(constructor.__file__).resolve()),
    "test_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    "codec_sha256": sha256(Path(canonical.__file__).read_bytes()).hexdigest(),
    "subject_sha256": sha256(Path(constructor.__file__).read_bytes()).hexdigest(),
}}, sort_keys=True))

T53_KEYS: tuple[str, ...] = ('a1_binding_id', 'a1_binding_sha256', 'a2_binding_id', 'a2_binding_sha256', 'arm_code', 'arm_id', 'assessment_execution_evidence_id', 'assessment_present', 'assessment_ref_sha256', 'assessment_state', 'baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_target_quantity', 'baseline_version', 'candidate_id', 'closed_reason', 'consumption_disposition', 'current_quantity', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'eligibility_disposition', 'eligibility_input_sha256', 'eligibility_policy_sha256', 'eligibility_policy_version', 'eligibility_receipt_id', 'eligibility_receipt_sha256', 'eligibility_receipt_version', 'evidence_sha256', 'evidence_state', 'evidence_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'fallback_marker', 'ineligible_reason', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'primary_intent_sha256', 'primary_invocation_id', 'primary_invocation_version', 'security_id', 'tenant_id', 'treated_target_quantity', 'treatment_line_id', 'treatment_line_version', 'treatment_reason', 'unit_id', 'unit_sha256', 'unit_version')

L35_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_target_quantity', 'baseline_version', 'candidate_id', 'closed_reason', 'current_quantity', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'fallback_marker', 'line_disposition', 'line_ordinal', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'proposal_id', 'proposal_version', 'proposed_target_quantity', 'security_id', 'tenant_id', 'treatment_line_id', 'treatment_line_sha256', 'treatment_line_version', 'treatment_reason', 'unit_id', 'unit_sha256', 'unit_version')

P29_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_sha256', 'baseline_treatment_root_sha256', 'baseline_version', 'cancelled_count', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'expected_line_count', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'failed_closed_count', 'fallback_count', 'ineligible_count', 'input_fingerprint', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'proposal_id', 'proposal_line_root_sha256', 'proposal_policy_sha256', 'proposal_version', 'reducer_version', 'security_manifest_root_sha256', 'tenant_id', 'unit_manifest_root_sha256')

R40_KEYS: tuple[str, ...] = ('accepted_delta_quantity', 'accepted_target_quantity', 'arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_version', 'candidate_id', 'current_quantity', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'lot_size', 'market_snapshot_sha256', 'portfolio_id', 'portfolio_sha256', 'portfolio_snapshot_sha256', 'portfolio_version', 'proposal_id', 'proposal_line_ordinal', 'proposal_line_sha256', 'proposal_sha256', 'proposal_version', 'reason_code', 'risk_policy_sha256', 'risk_verdict_id', 'security_id', 'tenant_id', 'treatment_line_id', 'treatment_line_sha256', 'treatment_line_version', 'unit_id', 'unit_sha256', 'unit_version', 'verdict')

GOLDENS: dict[str, tuple[bytes, str]] = {
    'treatment-content': (
        b'{"content":{"a1_binding_id":null,"a1_binding_sha256":null,"a2_binding_id":null,"a2_binding_sha256":null,"arm_cod'
        b'e":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","assessment_execution_evidence_id":null,"assessment_pres'
        b'ent":null,"assessment_ref_sha256":null,"assessment_state":null,"baseline_allocation_batch_id":"00000000-0000-000'
        b'0-0000-000000000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","b'
        b'aseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-000000000007","closed_re'
        b'ason":null,"consumption_disposition":null,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-0000'
        b'00000003","decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_b'
        b'atch_version":1,"eligibility_disposition":"TEST","eligibility_input_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaa","eligibility_policy_version":1,"eligibility_receipt_id":"00000000-0000-0000-0000-00000000000b","el'
        b'igibility_receipt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_receip'
        b't_version":1,"evidence_sha256":null,"evidence_state":null,"evidence_version":null,"experiment_config_sha256":"aa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0000-0000-0000-0000000'
        b'00002","experiment_version":1,"fallback_marker":null,"ineligible_reason":null,"portfolio_id":"00000000-0000-0000'
        b'-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portf'
        b'olio_version":1,"primary_intent_sha256":null,"primary_invocation_id":null,"primary_invocation_version":null,"sec'
        b'urity_id":"00000000-0000-0000-0000-000000000008","tenant_id":"00000000-0000-0000-0000-000000000001","treated_tar'
        b'get_quantity":3,"treatment_line_id":"00000000-0000-0000-0000-00000000000a","treatment_line_version":1,"treatment'
        b'_reason":"TEST","unit_id":"00000000-0000-0000-0000-000000000006","unit_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1},"domain":"dayu.u21.treatment-content","version":1}'
        , '0a963f5e0fb525d14e02718f6f63376a89fcfdd5694f8f5edc06287dd7a2415b'),
    'line-content': (
        b'{"content":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch_id":"0000'
        b'0000-0000-0000-0000-000000000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaa","baseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-00000000000'
        b'7","closed_reason":null,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decisio'
        b'n_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"e'
        b'xperiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"000'
        b'00000-0000-0000-0000-000000000002","experiment_version":1,"fallback_marker":null,"line_disposition":"TEST","line'
        b'_ordinal":7,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_id":"00000000-0000-0000-0000-00000000000'
        b'c","proposal_version":1,"proposed_target_quantity":3,"security_id":"00000000-0000-0000-0000-000000000008","tenan'
        b't_id":"00000000-0000-0000-0000-000000000001","treatment_line_id":"00000000-0000-0000-0000-00000000000a","treatme'
        b'nt_line_sha256":"0a963f5e0fb525d14e02718f6f63376a89fcfdd5694f8f5edc06287dd7a2415b","treatment_line_version":1,"t'
        b'reatment_reason":"TEST","unit_id":"00000000-0000-0000-0000-000000000006","unit_sha256":"aaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1},"domain":"dayu.u21.line-content","version":1}'
        , '2afea0dea5bb4e37127eccb10749ff93da7b6e43c5208a8b6128cb2fb7e9709e'),
    'units': (
        b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch'
        b'_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch'
        b'_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"experime'
        b'nt_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0'
        b'000-0000-0000-000000000002","experiment_version":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfo'
        b'lio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"tenant_id"'
        b':"00000000-0000-0000-0000-000000000001"},"items":[{"candidate_id":"00000000-0000-0000-0000-000000000007","securi'
        b'ty_id":"00000000-0000-0000-0000-000000000008","unit_id":"00000000-0000-0000-0000-000000000006","unit_sha256":"aa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1}]},"domain":"dayu.u21.units","v'
        b'ersion":1}'
        , '4b8df9341b0ff2fac3555b0d2553d2812730742f059ea7f9ffe290ff58b03a03'),
    'securities': (
        b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch'
        b'_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch'
        b'_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"experime'
        b'nt_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0'
        b'000-0000-0000-000000000002","experiment_version":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfo'
        b'lio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"tenant_id"'
        b':"00000000-0000-0000-0000-000000000001"},"items":["00000000-0000-0000-0000-000000000008"]},"domain":"dayu.u21.se'
        b'curities","version":1}'
        , '84538e2c065c0ff964927becb66a025ca50d292a23313bd1f2557a8e2406e8f6'),
    'baseline-treatment': (
        b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch'
        b'_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch'
        b'_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"experime'
        b'nt_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0'
        b'000-0000-0000-000000000002","experiment_version":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfo'
        b'lio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"tenant_id"'
        b':"00000000-0000-0000-0000-000000000001"},"items":[{"baseline_allocation_batch_id":"00000000-0000-0000-0000-00000'
        b'0000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_vers'
        b'ion":1,"candidate_id":"00000000-0000-0000-0000-000000000007","security_id":"00000000-0000-0000-0000-000000000008'
        b'","treatment_line_id":"00000000-0000-0000-0000-00000000000a","treatment_line_sha256":"0a963f5e0fb525d14e02718f6f'
        b'63376a89fcfdd5694f8f5edc06287dd7a2415b","treatment_line_version":1,"unit_id":"00000000-0000-0000-0000-0000000000'
        b'06","unit_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1}]},"domain'
        b'":"dayu.u21.baseline-treatment","version":1}'
        , '55357983a5cefaafd9c2db60c1271ae7f4bc024208e714c0d46e737c88ac0704'),
    'lines': (
        b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch'
        b'_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch'
        b'_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"experime'
        b'nt_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0'
        b'000-0000-0000-000000000002","experiment_version":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfo'
        b'lio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"tenant_id"'
        b':"00000000-0000-0000-0000-000000000001"},"items":[{"line_ordinal":7,"line_sha256":"2afea0dea5bb4e37127eccb10749f'
        b'f93da7b6e43c5208a8b6128cb2fb7e9709e"}]},"domain":"dayu.u21.lines","version":1}'
        , 'ad4581bece9ec889e8c89457664c8ab8b3f8eb6b5b1320863f6226053e39f316'),
    'proposal-input': (
        b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch'
        b'_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch'
        b'_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"experime'
        b'nt_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0'
        b'000-0000-0000-000000000002","experiment_version":1,"policy_snapshot_id":"00000000-0000-0000-0000-00000000000d","'
        b'policy_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","policy_snapshot_vers'
        b'ion":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reducer_version":1,"tenant_id":"00000000-0000-0000-0000-000000000001"},"it'
        b'ems":[{"risk_input":{"lot_size":1,"market_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaa","portfolio_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","ri'
        b'sk_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"treatment_source":{"a1_bi'
        b'nding_id":null,"a1_binding_sha256":null,"a2_binding_id":null,"a2_binding_sha256":null,"arm_code":"Q0","arm_id":"'
        b'00000000-0000-0000-0000-000000000004","assessment_execution_evidence_id":null,"assessment_present":null,"assessm'
        b'ent_ref_sha256":null,"assessment_state":null,"baseline_allocation_batch_id":"00000000-0000-0000-0000-00000000000'
        b'9","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_target_qua'
        b'ntity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-000000000007","consumption_disposition":nu'
        b'll,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch_sha256":"aaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"eligibility_dispositio'
        b'n":"TEST","eligibility_input_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibi'
        b'lity_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_versi'
        b'on":1,"eligibility_receipt_id":"00000000-0000-0000-0000-00000000000b","eligibility_receipt_sha256":"aaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_receipt_version":1,"evidence_sha256":null,"ev'
        b'idence_state":null,"evidence_version":null,"experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0000-0000-0000-000000000002","experiment_version":1,"ineligib'
        b'le_reason":null,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"primary_intent_sha256":null,"primary_invocati'
        b'on_id":null,"primary_invocation_version":null,"security_id":"00000000-0000-0000-0000-000000000008","tenant_id":"'
        b'00000000-0000-0000-0000-000000000001","unit_id":"00000000-0000-0000-0000-000000000006","unit_sha256":"aaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1}}]},"domain":"dayu.u21.proposal-input",'
        b'"version":1}'
        , '9384a16a79da56235e41926602de1a76016b65b44a4570e06c18ba13c5d5e95a'),
    'proposal-content': (
        b'{"content":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch_id":"0000'
        b'0000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaa","baseline_treatment_root_sha256":"55357983a5cefaafd9c2db60c1271ae7f4bc024208e714c0d46e737c88ac0704","base'
        b'line_version":1,"cancelled_count":0,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision_batch_s'
        b'ha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"expected_l'
        b'ine_count":1,"experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expe'
        b'riment_id":"00000000-0000-0000-0000-000000000002","experiment_version":1,"failed_closed_count":0,"fallback_count'
        b'":0,"ineligible_count":0,"input_fingerprint":"9384a16a79da56235e41926602de1a76016b65b44a4570e06c18ba13c5d5e95a",'
        b'"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_id":"00000000-0000-0000-0000-00000000000c","proposal'
        b'_line_root_sha256":"ad4581bece9ec889e8c89457664c8ab8b3f8eb6b5b1320863f6226053e39f316","proposal_policy_sha256":"'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","proposal_version":1,"reducer_version":1,"secu'
        b'rity_manifest_root_sha256":"84538e2c065c0ff964927becb66a025ca50d292a23313bd1f2557a8e2406e8f6","tenant_id":"00000'
        b'000-0000-0000-0000-000000000001","unit_manifest_root_sha256":"4b8df9341b0ff2fac3555b0d2553d2812730742f059ea7f9ff'
        b'e290ff58b03a03"},"domain":"dayu.u21.proposal-content","version":1}'
        , 'd9e1edf99398e181574070c581b9904c968bf088ecfc438ff94dbfd2e8d27892'),
    'risk-content': (
        b'{"content":{"accepted_delta_quantity":2,"accepted_target_quantity":3,"arm_code":"Q0","arm_id":"00000000-0000-000'
        b'0-0000-000000000004","baseline_allocation_batch_id":"00000000-0000-0000-0000-000000000009","baseline_line_ordina'
        b'l":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256"'
        b':"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_version":1,"candidate_id":"0000000'
        b'0-0000-0000-0000-000000000007","current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","'
        b'decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_versio'
        b'n":1,"experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_i'
        b'd":"00000000-0000-0000-0000-000000000002","experiment_version":1,"lot_size":1,"market_snapshot_sha256":"aaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_id":"00000000-0000-0000-0000-000000000005",'
        b'"portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_snapshot_sha256'
        b'":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_id":"000000'
        b'00-0000-0000-0000-00000000000c","proposal_line_ordinal":7,"proposal_line_sha256":"2afea0dea5bb4e37127eccb10749ff'
        b'93da7b6e43c5208a8b6128cb2fb7e9709e","proposal_sha256":"d9e1edf99398e181574070c581b9904c968bf088ecfc438ff94dbfd2e'
        b'8d27892","proposal_version":1,"reason_code":"TEST","risk_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaa","risk_verdict_id":"00000000-0000-0000-0000-00000000000e","security_id":"00000000-0000'
        b'-0000-0000-000000000008","tenant_id":"00000000-0000-0000-0000-000000000001","treatment_line_id":"00000000-0000-0'
        b'000-0000-00000000000a","treatment_line_sha256":"0a963f5e0fb525d14e02718f6f63376a89fcfdd5694f8f5edc06287dd7a2415b'
        b'","treatment_line_version":1,"unit_id":"00000000-0000-0000-0000-000000000006","unit_sha256":"aaaaaaaaaaaaaaaaaaa'
        b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1,"verdict":"TEST"},"domain":"dayu.u21.risk-conten'
        b't","version":1}'
        , 'd090ffd739e7a972d4476e2352361fb6e14f3069f16f4d03aa91eccf684b1f2c'),
}


_MEMBER_KEYS: tuple[str, ...] = (
    "baseline_allocation_batch_id", "baseline_line_ordinal", "baseline_line_sha256", "baseline_sha256",
    "baseline_version", "candidate_id", "security_id", "unit_id", "unit_sha256", "unit_version",
)
_COMPUTED_HEADER_KEYS = frozenset((
    "input_fingerprint", "unit_manifest_root_sha256", "security_manifest_root_sha256",
    "baseline_treatment_root_sha256", "proposal_line_root_sha256", "expected_line_count",
))
_SEED_KEYS = tuple(name for name in P29_KEYS if name not in _COMPUTED_HEADER_KEYS)
_RISK_SHARED_KEYS = tuple(name for name in R40_KEYS if name in L35_KEYS)
_RISK_INPUT_KEYS = ("lot_size", "market_snapshot_sha256", "portfolio_snapshot_sha256", "risk_policy_sha256")
_COMMON17: tuple[str, ...] = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id",
    "decision_batch_version", "decision_batch_sha256", "arm_id", "arm_code", "portfolio_id",
    "portfolio_version", "portfolio_sha256", "baseline_allocation_batch_id", "baseline_version",
    "baseline_sha256", "proposal_policy_sha256", "reducer_version",
)
_Arguments: TypeAlias = tuple[
    CanonicalRecord, CanonicalRecord, tuple[CanonicalRecord, ...], tuple[constructor.PopulationLineInputV1, ...],
]
_ORIGINAL_PARSE = canonical.parse_canonical_json
_PARSE_OBSERVATIONS: list[tuple[int, int | None, int | None, int | None]] = []
_forced_budget: tuple[Literal["bytes", "nodes", "depth", "array"], int] | None = None


class _IntegerSubclass(CanonicalInteger):
    """仅synthetic类型拒绝反例，不是生产数据。"""


def _entry_key(entry: tuple[str, CanonicalValue]) -> bytes:
    """参数：synthetic输入条目；返回：键序；异常：Unicode错误暴露为测试失败。"""
    return entry[0].encode("utf-8")


def _record(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """参数：仅输入fixture条目；返回：F0输入树；异常：非法fixture测试失败，不生成expected oracle。"""
    return CanonicalRecord(tuple(sorted(entries, key=_entry_key)))


def _as_record(value: CanonicalValue) -> CanonicalRecord:
    """参数：fixture语法值；返回：record；异常：fixture形状不符断言失败。"""
    assert isinstance(value, CanonicalRecord) and type(value) is CanonicalRecord
    return value


def _get(record: CanonicalRecord, key: str) -> CanonicalValue:
    """参数：fixture及键；返回：输入值；异常：仅固定fixture缺键错误。"""
    for name, value in record.entries:
        if name == key:
            return value
    raise AssertionError("FIXTURE_KEY")


def _content(domain: str) -> CanonicalRecord:
    """参数：独立literal名称；返回：仅用作输入的解码content；异常：fixture或F0错误测试失败。

    expected bytes与SHA始终直接取上方literal，不从此解码结果重新编码生成。
    """
    root = _as_record(_ORIGINAL_PARSE(
        GOLDENS[domain][0], max_bytes=8388608, max_nodes=65536, max_depth=7, max_array_items=1024,
    ))
    return _as_record(_get(root, "content"))


def _pick(record: CanonicalRecord, keys: tuple[str, ...]) -> CanonicalRecord:
    """参数：输入record及独立fixture键；返回：输入投影；异常：fixture缺键断言失败。"""
    return _record(tuple((key, _get(record, key)) for key in keys))


def _change(record: CanonicalRecord, key: str, value: CanonicalValue) -> CanonicalRecord:
    """参数：输入record/已有键/新值；返回：单侧突变输入；异常：原键不存在断言失败。"""
    assert any(name == key for name, _ in record.entries)
    return CanonicalRecord(tuple((name, value if name == key else old) for name, old in record.entries))


def _drop(record: CanonicalRecord, key: str) -> CanonicalRecord:
    """参数：输入record与键；返回：缺键输入；异常：F0错误测试失败。"""
    return CanonicalRecord(tuple((name, value) for name, value in record.entries if name != key))


def _risk_input() -> CanonicalRecord:
    """参数：无；返回：明确给定的synthetic四字段；异常：fixture错误测试失败。"""
    fp = _content("proposal-input")
    items = _get(fp, "items")
    assert isinstance(items, CanonicalArray)
    return _as_record(_get(_as_record(items.items[0]), "risk_input"))


def _args() -> _Arguments:
    """参数：无；返回：独立literal给定的四个必需输入；异常：fixture错误测试失败。"""
    fp = _content("proposal-input")
    line = _content("line-content")
    return (
        _as_record(_get(fp, "anchor")), _pick(_content("proposal-content"), _SEED_KEYS),
        (_pick(line, _MEMBER_KEYS),),
        (constructor.PopulationLineInputV1(_content("treatment-content"), line, _risk_input()),),
    )


def _proposal() -> constructor.ProposalConstructionV1:
    """参数：无；返回：待测实际构造结果，不用于生成expected oracle；异常：待测错误自然失败。"""
    return constructor.construct_proposal_v1(*_args())


def _case(index: int, ordinal: int, *, wide: bool = False) -> constructor.PopulationLineInputV1:
    """参数：synthetic给定身份索引与非连续ordinal；返回：一致输入，不证明独立生成ID确定性。"""
    treatment = _content("treatment-content")
    line = _content("line-content")
    replacements: tuple[tuple[str, CanonicalValue], ...] = (
        ("unit_id", str(UUID(int=100 + index))), ("candidate_id", str(UUID(int=10000 + index))),
        ("security_id", str(UUID(int=20000 + index))), ("treatment_line_id", str(UUID(int=30000 + index))),
        ("baseline_line_ordinal", CanonicalInteger(str(ordinal))),
    )
    for key, value in replacements:
        treatment = _change(treatment, key, value)
        line = _change(line, key, value)
    line = _change(line, "line_ordinal", CanonicalInteger(str(ordinal)))
    risk_input = _risk_input()
    if wide:
        # 仅NEW语法/物理类型最大宽度；不声称这些synthetic code/null组合是native policy允许的。
        treatment_text = {
            "arm_code": 2, "assessment_state": 8, "consumption_disposition": 32,
            "eligibility_disposition": 12, "evidence_state": 24, "ineligible_reason": 48,
            "treatment_reason": 24, "fallback_marker": 64, "closed_reason": 64,
        }
        line_text = {"arm_code": 2, "line_disposition": 16, "treatment_reason": 24, "fallback_marker": 48, "closed_reason": 64}
        for key in T53_KEYS:
            value = _get(treatment, key)
            if key in treatment_text:
                treatment = _change(treatment, key, "\x01" * treatment_text[key])
            elif key.endswith("_version"):
                treatment = _change(treatment, key, CanonicalInteger(str(2**63 - 1)))
            elif key in ("current_quantity", "baseline_target_quantity", "treated_target_quantity"):
                treatment = _change(treatment, key, CanonicalInteger(str(10**38 - 1)))
            elif value is None and key.endswith("_id"):
                treatment = _change(treatment, key, str(UUID(int=60000 + index)))
            elif value is None and key.endswith("_sha256"):
                treatment = _change(treatment, key, "a" * 64)
            elif key == "assessment_present":
                treatment = _change(treatment, key, False)
        for key in L35_KEYS:
            if key in line_text:
                line = _change(line, key, "\x01" * line_text[key])
            elif key.endswith("_version"):
                line = _change(line, key, CanonicalInteger(str(2**63 - 1)))
            elif key in ("current_quantity", "baseline_target_quantity", "proposed_target_quantity"):
                line = _change(line, key, CanonicalInteger(str(10**38 - 1)))
        risk_input = _change(risk_input, "lot_size", CanonicalInteger(str(10**38 - 1)))
    # 仅把实际T摘要作为后续输入link；golden expected从不依赖此helper或builder。
    treatment_value = constructor.construct_treatment_content_v1(treatment)
    line = _change(line, "treatment_line_sha256", treatment_value.sha256)
    return constructor.PopulationLineInputV1(treatment, line, risk_input)


def _args_for(entries: tuple[constructor.PopulationLineInputV1, ...]) -> _Arguments:
    """参数：显式synthetic人口；返回：声明expected同人口；异常：fixture或schema错误失败。"""
    anchor, seed, _, _ = _args()
    if entries:
        for key in _COMMON17:
            if key in L35_KEYS:
                anchor = _change(anchor, key, _get(entries[0].line_content, key))
                seed = _change(seed, key, _get(entries[0].line_content, key))
        for key in ("proposal_id", "proposal_version"):
            seed = _change(seed, key, _get(entries[0].line_content, key))
    return anchor, seed, tuple(_pick(entry.line_content, _MEMBER_KEYS) for entry in entries), entries


def _risk_for(
    entry: constructor.PopulationLineInputV1, proposal: constructor.ProposalConstructionV1, index: int,
) -> CanonicalRecord:
    """参数：输入entry/实际proposal/显式身份索引；返回：一致risk输入，不生成expected输出。"""
    record = _content("risk-content")
    for key in _RISK_SHARED_KEYS:
        record = _change(record, key, _get(entry.line_content, key))
    for key in _RISK_INPUT_KEYS:
        record = _change(record, key, _get(entry.risk_input, key))
    record = _change(record, "risk_verdict_id", str(UUID(int=50000 + index)))
    record = _change(record, "proposal_line_ordinal", _get(entry.line_content, "line_ordinal"))
    record = _change(record, "proposal_line_sha256", proposal.ordered_lines[index].sha256)
    return _change(record, "proposal_sha256", proposal.proposal.sha256)


def _bad_same_type(value: CanonicalValue) -> CanonicalValue:
    """参数：合法synthetic标量；返回：不同但同类型/范围值；异常：不支持类型断言失败。"""
    if isinstance(value, CanonicalInteger):
        return CanonicalInteger(str(int(value.lexeme) + 1))
    if isinstance(value, str):
        if len(value) == 64:
            return "b" * 64 if value != "b" * 64 else "c" * 64
        if len(value) == 36:
            return str(UUID(int=99999))
        return "A1" if value != "A1" else "A2"
    raise AssertionError("FIXTURE_SCALAR")


def _rehash(value: constructor.CanonicalDigestV1, before: bytes, after: bytes) -> constructor.CanonicalDigestV1:
    """参数：外来值及等长或不同长synthetic字节突变；返回：自身SHA正确的伪造声明，非expected oracle。"""
    assert before in value.canonical_bytes
    raw = value.canonical_bytes.replace(before, after)
    return replace(value, canonical_bytes=raw, sha256=sha256(raw).hexdigest())


def _parse_spy(
    raw: bytes, *, max_bytes: int, max_nodes: int | None = None,
    max_depth: int | None = None, max_array_items: int | None = None,
) -> CanonicalValue:
    """参数：实际F0 seam参数；返回：原parser结果；异常：受控降低预算仅验证传播，不改生产profile。"""
    _PARSE_OBSERVATIONS.append((max_bytes, max_nodes, max_depth, max_array_items))
    forced = _forced_budget
    if forced is not None:
        dimension, limit = forced
        if dimension == "bytes":
            max_bytes = min(max_bytes, limit)
        elif dimension == "nodes":
            max_nodes = limit if max_nodes is None else min(max_nodes, limit)
        elif dimension == "depth":
            max_depth = limit if max_depth is None else min(max_depth, limit)
        else:
            max_array_items = limit if max_array_items is None else min(max_array_items, limit)
    return _ORIGINAL_PARSE(
        raw, max_bytes=max_bytes, max_nodes=max_nodes, max_depth=max_depth, max_array_items=max_array_items,
    )


def _forbidden_encode(value: CanonicalValue, *, max_bytes: int) -> bytes:
    """参数：本不应抵达的codec调用；返回：不返回；异常：早期guard未挡住时固定断言失败。"""
    raise AssertionError("ENCODE_REACHED")


def test_nine_complete_independent_literal_goldens() -> None:
    """参数无；比较九domain完整人工bytes与冻结SHA；异常：任何字段/域/顺序错误断言失败。"""
    proposal = _proposal()
    actual = {
        "treatment-content": proposal.ordered_treatments[0], "line-content": proposal.ordered_lines[0],
        "units": proposal.manifests.units, "securities": proposal.manifests.securities,
        "baseline-treatment": proposal.manifests.baseline_treatment, "lines": proposal.manifests.lines,
        "proposal-input": proposal.input_fingerprint, "proposal-content": proposal.proposal,
        "risk-content": constructor.construct_risk_content_v1(_content("risk-content"), proposal=proposal),
    }
    for domain, (expected_bytes, expected_sha) in GOLDENS.items():
        assert actual[domain].domain == domain
        assert actual[domain].canonical_bytes == expected_bytes
        assert actual[domain].sha256 == expected_sha == sha256(expected_bytes).hexdigest()


def test_independent_complete_field_oracles() -> None:
    """参数无；T53/L35/P29/R40逐键独立对照，不只比长度；异常：键缺多/次序错断言失败。"""
    for domain, expected_keys in (
        ("treatment-content", T53_KEYS), ("line-content", L35_KEYS),
        ("proposal-content", P29_KEYS), ("risk-content", R40_KEYS),
    ):
        assert tuple(key for key, _ in _content(domain).entries) == expected_keys
    assert [len(T53_KEYS), len(L35_KEYS), len(P29_KEYS), len(R40_KEYS)] == [53, 35, 29, 40]


def test_every_treatment_and_risk_field_required_and_extra_rejected() -> None:
    """参数无；逐字段缺失或extra均拒绝；异常：闭合schema被弱化则断言失败。"""
    treatment = _content("treatment-content")
    risk = _content("risk-content")
    proposal = _proposal()
    for key in T53_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_treatment_content_v1(_drop(treatment, key))
    for key in R40_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_risk_content_v1(_drop(risk, key), proposal=proposal)
    with pytest.raises(ValueError, match="^C0_SCHEMA$"):
        constructor.construct_treatment_content_v1(_record(treatment.entries + (("zz_extra", None),)))
    with pytest.raises(ValueError, match="^C0_SCHEMA$"):
        constructor.construct_risk_content_v1(_record(risk.entries + (("zz_extra", None),)), proposal=proposal)


@pytest.mark.parametrize("bad", [None, True, "not_a_record", CanonicalInteger("1"), CanonicalArray(())])
def test_public_record_boundary_rejects_other_closed_kinds(bad: CanonicalValue) -> None:
    """参数为错误闭合F0种类；拒绝其冒充record；异常：错误被接受则断言失败。"""
    with pytest.raises(ValueError, match="^C0_TYPE$"):
        constructor.construct_treatment_content_v1(bad)


@pytest.mark.parametrize("bad", [True, None, "1", CanonicalInteger("-1"), _IntegerSubclass("1"), CanonicalInteger("9" * 5000)])
def test_quantity_exact_type_and_range(bad: CanonicalValue) -> None:
    """参数为坏数量；bad4断言F0前置拒绝（不执行C0），其余断言C0拒绝；异常：非法被接受失败。"""
    if type(bad) is _IntegerSubclass:
        # 保留bad4及exact子类拒绝语义，明确不是C0入口执行证据。
        with pytest.raises(ValueError, match="^值不是闭合的 F0 JSON 语法节点$"):
            _change(_content("treatment-content"), "current_quantity", bad)
        return
    record = _change(_content("treatment-content"), "current_quantity", bad)
    with pytest.raises(ValueError, match="^C0_(TYPE|RANGE)$"):
        constructor.construct_treatment_content_v1(record)


def test_numeric38_signed_delta_null_and_text_boundaries() -> None:
    """参数无；显式numeric边界/可空与文本NFC边界；异常：边界合同错断言失败。"""
    treatment = _content("treatment-content")
    constructor.construct_treatment_content_v1(_change(treatment, "current_quantity", CanonicalInteger(str(10**38 - 1))))
    with pytest.raises(ValueError, match="^C0_RANGE$"):
        constructor.construct_treatment_content_v1(_change(treatment, "current_quantity", CanonicalInteger(str(10**38))))
    constructor.construct_treatment_content_v1(_change(treatment, "treatment_reason", "é" * 24))
    constructor.construct_treatment_content_v1(_change(treatment, "assessment_present", False))
    for key, value in (("treatment_reason", "x" * 25), ("treatment_reason", "e\u0301"), ("treatment_reason", " leading"), ("treatment_reason", "nul\x00value"), ("treatment_reason", "\ud800"), ("treatment_line_id", "not-a-uuid"), ("treatment_line_id", "00000000-0000-0000-0000-00000000000A"), ("experiment_config_sha256", "A" * 64), ("experiment_config_sha256", "a" * 63), ("experiment_version", CanonicalInteger("0"))):
        with pytest.raises(ValueError, match="^C0_(RANGE|TYPE)$"):
            constructor.construct_treatment_content_v1(_change(treatment, key, value))
    proposal = _proposal()
    risk = _change(_content("risk-content"), "accepted_delta_quantity", CanonicalInteger(str(-(10**38 - 1))))
    constructor.construct_risk_content_v1(risk, proposal=proposal)
    with pytest.raises(ValueError, match="^C0_RANGE$"):
        constructor.construct_risk_content_v1(_change(risk, "accepted_delta_quantity", CanonicalInteger(str(-10**38))), proposal=proposal)
    with pytest.raises(ValueError, match="^C0_TYPE$"):
        constructor.construct_treatment_content_v1(_change(treatment, "current_quantity", None))
    constructor.construct_treatment_content_v1(_change(treatment, "closed_reason", None))


def test_given_identity_and_noncontinuous_population_are_deterministic() -> None:
    """参数无；同给定ID与7/21乱序人口同结果，不承诺随机新ID相同；异常：排序/绑定错断言失败。"""
    entries = (_case(0, 7), _case(1, 21))
    anchor, seed, expected, _ = _args_for(entries)
    left = constructor.construct_proposal_v1(anchor, seed, expected, entries)
    right = constructor.construct_proposal_v1(anchor, seed, tuple(reversed(expected)), tuple(reversed(entries)))
    assert left == right
    changed_seed = _change(seed, "proposal_id", str(UUID(int=88888)))
    changed_entries = tuple(replace(entry, line_content=_change(entry.line_content, "proposal_id", str(UUID(int=88888)))) for entry in entries)
    changed = constructor.construct_proposal_v1(anchor, changed_seed, expected, changed_entries)
    assert changed.ordered_lines != left.ordered_lines and changed.proposal != left.proposal
    version = CanonicalInteger("2")
    version_entries = tuple(replace(entry, line_content=_change(entry.line_content, "proposal_version", version)) for entry in entries)
    changed_version = constructor.construct_proposal_v1(anchor, _change(seed, "proposal_version", version), expected, version_entries)
    assert changed_version.ordered_lines != left.ordered_lines and changed_version.proposal != left.proposal


def test_declared_population_missing_extra_duplicate_and_mismatch_rejected() -> None:
    """参数无；固定expected后缺多重复/身份漂移整批拒；异常：静默漏行或去重断言失败。"""
    entries = (_case(0, 7), _case(1, 21))
    anchor, seed, expected, _ = _args_for(entries)
    bad_batches = ((), entries[:1], entries + (entries[0],), (entries[0], entries[0]), (_case(0, 7), _case(1, 7)))
    for batch in bad_batches:
        with pytest.raises(ValueError, match="^C0_(POPULATION|LINK)$"):
            constructor.construct_proposal_v1(anchor, seed, expected, batch)
    changed = replace(entries[1], line_content=_change(entries[1].line_content, "unit_version", CanonicalInteger("2")))
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_v1(anchor, seed, expected, (entries[0], changed))
    changed = replace(entries[1], line_content=_change(entries[1].line_content, "security_id", _get(entries[0].line_content, "security_id")))
    with pytest.raises(ValueError, match="^C0_(LINK|POPULATION)$"):
        constructor.construct_proposal_v1(anchor, seed, expected, (entries[0], changed))
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_v1(anchor, seed, (_change(expected[0], "baseline_line_sha256", "b" * 64), expected[1]), entries)
    for key in ("unit_id", "treatment_line_id"):
        second = entries[1]
        treatment = _change(second.treatment_content, key, _get(entries[0].treatment_content, key))
        line = _change(second.line_content, key, _get(entries[0].line_content, key))
        if key == "unit_id":
            treatment = _change(treatment, "unit_version", CanonicalInteger("2"))
            line = _change(line, "unit_version", CanonicalInteger("2"))
        treatment_value = constructor.construct_treatment_content_v1(treatment)
        line = _change(line, "treatment_line_sha256", treatment_value.sha256)
        batch = (entries[0], constructor.PopulationLineInputV1(treatment, line, second.risk_input))
        with pytest.raises(ValueError, match="^C0_POPULATION$"):
            constructor.construct_proposal_v1(*_args_for(batch))


@pytest.mark.parametrize("key", ["current_quantity", "baseline_target_quantity"])
def test_line_quantity_echo_matches_treatment(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为数量字段和编码哨兵，无返回。单侧数量漂移进入编码或被接收时断言。"""

    anchor, seed, expected, (entry,) = _args()
    treatment = constructor.construct_treatment_content_v1(entry.treatment_content)
    line = _change(entry.line_content, key, CanonicalInteger("7"))
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_line_content_v1(line, treatment=treatment)
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_v1(anchor, seed, expected, (replace(entry, line_content=line),))


@pytest.mark.parametrize("key", _COMMON17)
def test_common17_one_sided_seed_mutation_rejected_before_hash(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为17交集键/encode哨兵；单侧合法突变hash前拒；异常：guard遗漏断言失败。"""
    anchor, seed, expected, entries = _args()
    bad = _change(seed, key, _bad_same_type(_get(seed, key)))
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_v1(anchor, bad, expected, entries)


@pytest.mark.parametrize("key", ["proposal_policy_sha256", "reducer_version"])
def test_common17_same_values_and_coherent_changes_pass(key: str) -> None:
    """参数为policy/reducer；两侧同值或同步新值通过纯声明校验；异常：一致值被拒断言失败。"""
    anchor, seed, expected, entries = _args()
    original = constructor.construct_proposal_v1(anchor, seed, expected, entries)
    value = _bad_same_type(_get(seed, key))
    changed = constructor.construct_proposal_v1(_change(anchor, key, value), _change(seed, key, value), expected, entries)
    assert changed.proposal != original.proposal and changed.ordered_lines == original.ordered_lines


@pytest.mark.parametrize("key", _RISK_INPUT_KEYS)
def test_risk4_one_sided_mutation_rejected_single_and_population(key: str) -> None:
    """参数为risk四键；只改R40且P/fingerprint不动必须拒，非policy判断；异常：link漏检断言失败。"""
    proposal = _proposal()
    risk = _content("risk-content")
    bad = _change(risk, key, _bad_same_type(_get(risk, key)))
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_risk_content_v1(bad, proposal=proposal)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_risk_population_v1((bad,), proposal=proposal)


@pytest.mark.parametrize("batch", [False, True])
def test_risk_current_quantity_must_match_bound_proposal_line(batch: bool) -> None:
    """参数为是否走批量入口；无返回值；风险记录改动当前数量时须抛出 ValueError。"""
    proposal = _proposal()
    risk = _content("risk-content")
    wrong_quantity = _bad_same_type(_get(risk, "current_quantity"))
    divergent = _change(risk, "current_quantity", wrong_quantity)

    with pytest.raises(ValueError, match="^C0_LINK$"):
        if batch:
            constructor.construct_risk_population_v1((divergent,), proposal=proposal)
        else:
            constructor.construct_risk_content_v1(divergent, proposal=proposal)


@pytest.mark.parametrize("key", _RISK_INPUT_KEYS)
def test_risk4_coherent_rebuild_changes_fingerprint_and_final_parent(key: str) -> None:
    """参数为risk四键；同步输入→重建P→更新全部risk父引用通过；异常：DAG或link错断言失败。"""
    entries = (_case(0, 7), _case(1, 21))
    anchor, seed, expected, _ = _args_for(entries)
    old = constructor.construct_proposal_v1(anchor, seed, expected, entries)
    value = _bad_same_type(_get(entries[0].risk_input, key))
    changed_entries = (replace(entries[0], risk_input=_change(entries[0].risk_input, key, value)), entries[1])
    new = constructor.construct_proposal_v1(anchor, seed, expected, changed_entries)
    assert new.input_fingerprint != old.input_fingerprint and new.proposal != old.proposal
    assert new.ordered_lines == old.ordered_lines
    risks = tuple(_risk_for(entry, new, index) for index, entry in enumerate(changed_entries))
    assert len(constructor.construct_risk_population_v1(tuple(reversed(risks)), proposal=new)) == 2
    for risk in risks:
        constructor.construct_risk_content_v1(risk, proposal=new)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_risk_content_v1(_change(risks[0], "proposal_sha256", old.proposal.sha256), proposal=new)


def test_risk_does_not_bind_back_header_and_final_parent_not_line_content() -> None:
    """参数无；verdict内容只影响R，L拒final parent extra键；异常：回边或忽略extra断言失败。"""
    proposal = _proposal()
    risk = _content("risk-content")
    original = constructor.construct_risk_content_v1(risk, proposal=proposal)
    changed = constructor.construct_risk_content_v1(_change(risk, "reason_code", "OTHER"), proposal=proposal)
    assert changed != original and proposal == _proposal()
    with pytest.raises(ValueError, match="^C0_SCHEMA$"):
        constructor.construct_line_content_v1(_record(_content("line-content").entries + (("proposal_sha256", proposal.proposal.sha256),)), treatment=proposal.ordered_treatments[0])


def test_risk_population_requires_exact_units_links_and_order() -> None:
    """参数无；batch缺多重复/错line或B/T拒，并按同S顺序恢复；异常：人口或FK声明闭合错断言失败。"""
    entries = (_case(0, 7), _case(1, 21))
    proposal = constructor.construct_proposal_v1(*_args_for(entries))
    risks = tuple(_risk_for(entry, proposal, index) for index, entry in enumerate(entries))
    values = constructor.construct_risk_population_v1(tuple(reversed(risks)), proposal=proposal)
    assert values == tuple(constructor.construct_risk_content_v1(risk, proposal=proposal) for risk in risks)
    for batch in ((), risks[:1], risks + risks[:1], (risks[0], risks[0])):
        with pytest.raises(ValueError, match="^C0_(POPULATION|LINK)$"):
            constructor.construct_risk_population_v1(batch, proposal=proposal)
    reused_id = _change(risks[1], "risk_verdict_id", _get(risks[0], "risk_verdict_id"))
    assert constructor.construct_risk_content_v1(reused_id, proposal=proposal) != values[0]
    for batch in ((risks[0], reused_id), (reused_id, risks[0])):
        with pytest.raises(ValueError, match="^C0_POPULATION$"):
            constructor.construct_risk_population_v1(batch, proposal=proposal)
    bad_link = _change(reused_id, "proposal_line_sha256", "b" * 64)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_risk_population_v1((risks[0], bad_link), proposal=proposal)

    for key in ("proposal_line_sha256", "treatment_line_sha256", "baseline_line_sha256", "unit_sha256"):
        with pytest.raises(ValueError, match="^C0_LINK$"):
            constructor.construct_risk_content_v1(_change(risks[0], key, "b" * 64), proposal=proposal)


def test_foreign_cached_result_revalidation_and_common17_return_guard() -> None:
    """参数无；同类型/自身SHA正确不作见证，改交集/域/根/子内容均拒；异常：cache bypass断言失败。"""
    proposal = _proposal()
    risk = _content("risk-content")
    bad_header = _rehash(proposal.proposal, b'"reducer_version":1', b'"reducer_version":2')
    for bad in (
        replace(proposal, proposal=bad_header),
        replace(proposal, proposal=replace(proposal.proposal, sha256="b" * 64)),
        replace(proposal, proposal=_rehash(proposal.proposal, b'"version":1}', b'"version":2}')),
        replace(proposal, manifests=replace(proposal.manifests, lines=proposal.manifests.units)),
        replace(proposal, ordered_treatments=()),
        replace(proposal, ordered_lines=(replace(proposal.ordered_lines[0], canonical_bytes=b"x" * 16385),)),
    ):
        with pytest.raises(ValueError, match="^C0_(TYPE|LINK|DIGEST|POPULATION|BOUNDS)$"):
            constructor.construct_risk_content_v1(risk, proposal=bad)
        with pytest.raises(ValueError, match="^C0_(TYPE|LINK|DIGEST|POPULATION|BOUNDS)$"):
            constructor.construct_risk_population_v1((risk,), proposal=bad)
    raw_header = proposal.proposal.canonical_bytes
    old_policy = b'"proposal_policy_sha256":"' + b"a" * 64 + b'"'
    new_policy = b'"proposal_policy_sha256":"' + b"b" * 64 + b'"'
    bad_policy = _rehash(proposal.proposal, old_policy, new_policy)
    assert raw_header != bad_policy.canonical_bytes
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_risk_content_v1(risk, proposal=replace(proposal, proposal=bad_policy))


def test_given_ids_frozen_values_and_fixed_errors_hide_input() -> None:
    """参数无；frozen不等见证且repr不泄漏body，非法输入仅固定码；异常：约束弱化断言失败。"""
    proposal = _proposal()
    with pytest.raises(FrozenInstanceError):
        proposal.__setattr__("proposal", proposal.proposal)
    assert "canonical_bytes=" not in repr(proposal.proposal)
    assert "treatment_content=" not in repr(_args()[3][0])
    sentinel = "DO_NOT_ECHO_INPUT_SENTINEL"
    try:
        constructor.construct_treatment_content_v1(_change(_content("treatment-content"), "treatment_reason", sentinel))
        raise AssertionError("ERROR_NOT_RAISED")
    except ValueError as error:
        assert str(error) == "C0_RANGE" and sentinel not in repr(error)


def test_profile_budgets_are_explicit_and_batch_fingerprint_reparse_is_constant(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为parser spy；检查固定四界与batch不做N次全批解析；异常：漏界或O(N²)断言失败。"""
    global _forced_budget
    _forced_budget = None
    monkeypatch.setattr(canonical, "parse_canonical_json", _parse_spy)
    entries = (_case(0, 7), _case(1, 21))
    proposal = constructor.construct_proposal_v1(*_args_for(entries))
    risks = tuple(_risk_for(entry, proposal, index) for index, entry in enumerate(entries))
    _PARSE_OBSERVATIONS.clear()
    constructor.construct_risk_population_v1(risks, proposal=proposal)
    short_count = sum(bound[0] == 8388608 for bound in _PARSE_OBSERVATIONS)
    assert short_count > 0
    allowed = {(16384, 128, 3, 1), (65536, 128, 3, 1), (1048576, 32768, 5, 1024), (8388608, 65536, 7, 1024)}
    assert set(_PARSE_OBSERVATIONS) <= allowed
    many_entries = tuple(_case(index, 7 + 3 * index) for index in range(16))
    many = constructor.construct_proposal_v1(*_args_for(many_entries))
    many_risks = tuple(_risk_for(entry, many, index) for index, entry in enumerate(many_entries))
    _PARSE_OBSERVATIONS.clear()
    constructor.construct_risk_population_v1(many_risks, proposal=many)
    assert sum(bound[0] == 8388608 for bound in _PARSE_OBSERVATIONS) == short_count


@pytest.mark.parametrize("dimension,exact,below", [("bytes", len(GOLDENS["treatment-content"][0]), len(GOLDENS["treatment-content"][0]) - 1), ("nodes", 57, 56), ("depth", 3, 2)])
def test_controlled_codec_budget_seam_not_claimed_production_exact_fit(
    dimension: Literal["bytes", "nodes", "depth"], exact: int, below: int, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为独立人工容量及spy；仅降低F0 seam验证exact/少一传播，非生产schema穷尽上限证明。"""
    global _forced_budget
    content = _content("treatment-content")
    monkeypatch.setattr(canonical, "parse_canonical_json", _parse_spy)
    try:
        _forced_budget = (dimension, exact)
        constructor.construct_treatment_content_v1(content)
        _forced_budget = (dimension, below)
        with pytest.raises(ValueError, match="^C0_BOUNDS$"):
            constructor.construct_treatment_content_v1(content)
    finally:
        _forced_budget = None


def test_actual_population_bound_1024_complete_and_1025_precedes_encode(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为哨兵；NEW语法最大宽度完整1024、1025提前拒；异常：cap错失败，不证明native政策。"""
    entries = tuple(_case(index, -(2**31) + 2 * index, wide=True) for index in range(1024))
    anchor, seed, expected, _ = _args_for(entries)
    anchor = _change(anchor, "policy_snapshot_version", CanonicalInteger(str(2**63 - 1)))
    anchor = _change(anchor, "reducer_version", CanonicalInteger(str(2**31 - 1)))
    seed = _change(seed, "reducer_version", CanonicalInteger(str(2**31 - 1)))
    for key in ("fallback_count", "cancelled_count", "failed_closed_count", "ineligible_count"):
        seed = _change(seed, key, CanonicalInteger("1024"))
    proposal = constructor.construct_proposal_v1(anchor, seed, expected, entries)
    assert len(proposal.ordered_lines) == 1024 and len(proposal.ordered_treatments) == 1024
    risks = tuple(
        _change(_change(_change(_risk_for(entry, proposal, index), "verdict", "\x01" * 8), "reason_code", "\x01" * 48), "accepted_delta_quantity", CanonicalInteger(str(-(10**38 - 1))))
        for index, entry in enumerate(entries)
    )
    assert len(constructor.construct_risk_population_v1(risks, proposal=proposal)) == 1024
    extra = _case(1024, -(2**31) + 2 * 1024, wide=True)
    arguments = _args_for(entries + (extra,))
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_POPULATION$"):
        constructor.construct_proposal_v1(*arguments)



def test_line_anchor_seed_and_member_closed_records_reject_missing_or_extra() -> None:
    """参数无；L35/anchor20/seed23/member10完整键，不只检查两种row；异常：漏schema guard失败。"""
    anchor, seed, expected, entries = _args()
    treatment = constructor.construct_treatment_content_v1(entries[0].treatment_content)
    for key in L35_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_line_content_v1(_drop(entries[0].line_content, key), treatment=treatment)
    for key, _ in anchor.entries:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_v1(_drop(anchor, key), seed, expected, entries)
    for key in _SEED_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_v1(anchor, _drop(seed, key), expected, entries)
    for key in _MEMBER_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_v1(anchor, seed, (_drop(expected[0], key),), entries)
    with pytest.raises(ValueError, match="^C0_SCHEMA$"):
        constructor.construct_proposal_v1(anchor, _record(seed.entries + (("state", "TEST"),)), expected, entries)
    with pytest.raises(ValueError, match="^C0_RANGE$"):
        constructor.construct_proposal_v1(anchor, _change(seed, "fallback_count", CanonicalInteger("2")), expected, entries)
    for key in _RISK_INPUT_KEYS:
        bad_entry = replace(entries[0], risk_input=_drop(entries[0].risk_input, key))
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_v1(anchor, seed, expected, (bad_entry,))
    for invalid_risk_input in (
        _record(entries[0].risk_input.entries + (("zz_extra", None),)),
        _change(entries[0].risk_input, "lot_size", CanonicalInteger("0")),
        _change(entries[0].risk_input, "risk_policy_sha256", None),
    ):
        with pytest.raises(ValueError, match="^C0_(SCHEMA|RANGE|TYPE)$"):
            constructor.construct_proposal_v1(anchor, seed, expected, (replace(entries[0], risk_input=invalid_risk_input),))


def test_controlled_array_budget_seam_and_malformed_external_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为parser spy；array seam降低与malformed外来值闭合；异常：传播或有界重验漏检失败。"""
    global _forced_budget
    arguments = _args_for((_case(0, 7), _case(1, 21)))
    monkeypatch.setattr(canonical, "parse_canonical_json", _parse_spy)
    try:
        _forced_budget = ("array", 2)
        proposal = constructor.construct_proposal_v1(*arguments)
        _forced_budget = ("array", 1)
        with pytest.raises(ValueError, match="^C0_BOUNDS$"):
            constructor.construct_proposal_v1(*arguments)
    finally:
        _forced_budget = None
    malformed = replace(proposal, proposal=replace(proposal.proposal, canonical_bytes=b"{", sha256=sha256(b"{").hexdigest()))
    with pytest.raises(ValueError, match="^C0_BOUNDS$"):
        constructor.construct_risk_content_v1(_content("risk-content"), proposal=malformed)
