"""pre-ID纯声明入口的独立literal与边界测试；不证明native来源、winner、UOW或业务接受。"""
from __future__ import annotations

from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from typing import Literal, TypeAlias

_UNIT_ROOT = Path(__file__).resolve().parents[2]
if Path.cwd().resolve() != _UNIT_ROOT:
    raise RuntimeError("C1_TEST_CWD")
for _loaded_name in tuple(sys.modules):
    if _loaded_name == "dayu" or _loaded_name.startswith("dayu."):
        _loaded_module = sys.modules.get(_loaded_name)
        if _loaded_module is None or _loaded_module.__spec__ is None or _loaded_module.__spec__.origin is None:
            raise RuntimeError("C1_TEST_PRELOADED_ORIGIN")
        if not Path(_loaded_module.__spec__.origin).resolve().is_relative_to(_UNIT_ROOT):
            raise RuntimeError("C1_TEST_FOREIGN_ORIGIN")
sys.path.insert(0, str(_UNIT_ROOT))
_dayu_spec = importlib.util.find_spec("dayu")
if _dayu_spec is None or _dayu_spec.origin is None or Path(_dayu_spec.origin).resolve() != _UNIT_ROOT / "dayu/__init__.py":
    raise RuntimeError("C1_TEST_SPEC_ORIGIN")

import pytest
import dayu.contracts.agent_canonical_json as canonical
from dayu.contracts.agent_canonical_json import (
    CanonicalArray, CanonicalInteger, CanonicalRecord, CanonicalValue,
)
import dayu.investment.domain.native_proposal_constructor as constructor

if Path(canonical.__file__).resolve() != _UNIT_ROOT / "dayu/contracts/agent_canonical_json.py":
    raise RuntimeError("C1_TEST_CODEC_ORIGIN")
if Path(constructor.__file__).resolve() != _UNIT_ROOT / "dayu/investment/domain/native_proposal_constructor.py":
    raise RuntimeError("C1_TEST_SUBJECT_ORIGIN")
_codec_spec = importlib.util.find_spec("dayu.contracts.agent_canonical_json")
_subject_spec = importlib.util.find_spec("dayu.investment.domain.native_proposal_constructor")
if _codec_spec is None or _codec_spec.origin is None or Path(_codec_spec.origin).resolve() != Path(canonical.__file__).resolve():
    raise RuntimeError("C1_TEST_CODEC_SPEC")
if _subject_spec is None or _subject_spec.origin is None or Path(_subject_spec.origin).resolve() != Path(constructor.__file__).resolve():
    raise RuntimeError("C1_TEST_SUBJECT_SPEC")
if sha256(Path(canonical.__file__).read_bytes()).hexdigest() != "e9c03a8fb6a14ea42587cc25f7d5456014cb815334b093d1799c386158a80f1f":
    raise RuntimeError("C1_TEST_CODEC_SHA")
print(json.dumps({"C1_IMPORT_ORIGINS": {
    "sys_path": tuple(sys.path), "dayu_spec": _dayu_spec.origin,
    "codec_spec": _codec_spec.origin, "subject_spec": _subject_spec.origin,
    "test": str(Path(__file__).resolve()), "codec": str(Path(canonical.__file__).resolve()),
    "subject": str(Path(constructor.__file__).resolve()),
    "test_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    "codec_sha256": sha256(Path(canonical.__file__).read_bytes()).hexdigest(),
    "subject_sha256": sha256(Path(constructor.__file__).read_bytes()).hexdigest(),
}}, sort_keys=True))

# 独立冻结的NEW schema键；不读取subject的field-list，也不从builder输出推导。
ANCHOR_KEYS: tuple[str, ...] = (
    "arm_code", "arm_id", "baseline_allocation_batch_id", "baseline_sha256", "baseline_version",
    "decision_batch_id", "decision_batch_sha256", "decision_batch_version", "experiment_config_sha256",
    "experiment_id", "experiment_version", "policy_snapshot_id", "policy_snapshot_sha256",
    "policy_snapshot_version", "portfolio_id", "portfolio_sha256", "portfolio_version",
    "proposal_policy_sha256", "reducer_version", "tenant_id",
)
MEMBER_KEYS: tuple[str, ...] = (
    "baseline_allocation_batch_id", "baseline_line_ordinal", "baseline_line_sha256", "baseline_sha256",
    "baseline_version", "candidate_id", "security_id", "unit_id", "unit_sha256", "unit_version",
)
SOURCE_KEYS: tuple[str, ...] = (
    "a1_binding_id", "a1_binding_sha256", "a2_binding_id", "a2_binding_sha256", "arm_code", "arm_id",
    "assessment_execution_evidence_id", "assessment_present", "assessment_ref_sha256", "assessment_state",
    "baseline_allocation_batch_id", "baseline_line_ordinal", "baseline_line_sha256", "baseline_sha256",
    "baseline_target_quantity", "baseline_version", "candidate_id", "consumption_disposition", "current_quantity",
    "decision_batch_id", "decision_batch_sha256", "decision_batch_version", "eligibility_disposition",
    "eligibility_input_sha256", "eligibility_policy_sha256", "eligibility_policy_version", "eligibility_receipt_id",
    "eligibility_receipt_sha256", "eligibility_receipt_version", "evidence_sha256", "evidence_state", "evidence_version",
    "experiment_config_sha256", "experiment_id", "experiment_version", "ineligible_reason", "portfolio_id",
    "portfolio_sha256", "portfolio_version", "primary_intent_sha256", "primary_invocation_id",
    "primary_invocation_version", "security_id", "tenant_id", "unit_id", "unit_sha256", "unit_version",
)
RISK_KEYS: tuple[str, ...] = (
    "lot_size", "market_snapshot_sha256", "portfolio_snapshot_sha256", "risk_policy_sha256",
)
SEED_KEYS: tuple[str, ...] = (
    "arm_code", "arm_id", "baseline_allocation_batch_id", "baseline_sha256", "baseline_version", "cancelled_count",
    "decision_batch_id", "decision_batch_sha256", "decision_batch_version", "experiment_config_sha256", "experiment_id",
    "experiment_version", "failed_closed_count", "fallback_count", "ineligible_count", "portfolio_id",
    "portfolio_sha256", "portfolio_version", "proposal_id", "proposal_policy_sha256", "proposal_version", "reducer_version", "tenant_id",
)
SCOPE_KEYS: tuple[str, ...] = (
    "arm_code", "arm_id", "baseline_allocation_batch_id", "baseline_sha256", "baseline_version",
    "decision_batch_id", "decision_batch_sha256", "decision_batch_version", "experiment_config_sha256",
    "experiment_id", "experiment_version", "portfolio_id", "portfolio_sha256", "portfolio_version", "tenant_id",
)

# 完整expected只转录已封synthetic literal及明确手工第二行编辑；不由待测代码/F0重编码。
INPUT_GOLDEN: bytes = (
    b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_bat'
    b'ch_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision'
    b'_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"'
    b'experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"'
    b'00000000-0000-0000-0000-000000000002","experiment_version":1,"policy_snapshot_id":"00000000-0000-0000-0000-000'
    b'00000000d","policy_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","policy'
    b'_snapshot_version":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_policy_sha256":"aaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reducer_version":1,"tenant_id":"00000000-0000-0000-000'
    b'0-000000000001"},"items":[{"risk_input":{"lot_size":1,"market_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaa","risk_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},'
    b'"treatment_source":{"a1_binding_id":null,"a1_binding_sha256":null,"a2_binding_id":null,"a2_binding_sha256":nul'
    b'l,"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","assessment_execution_evidence_id":null,"ass'
    b'essment_present":null,"assessment_ref_sha256":null,"assessment_state":null,"baseline_allocation_batch_id":"000'
    b'00000-0000-0000-0000-000000000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaa","baseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-0000'
    b'00000007","consumption_disposition":null,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-000'
    b'000000003","decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decisio'
    b'n_batch_version":1,"eligibility_disposition":"TEST","eligibility_input_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaa","eligibility_policy_version":1,"eligibility_receipt_id":"00000000-0000-0000-0000-00000000'
    b'000b","eligibility_receipt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibi'
    b'lity_receipt_version":1,"evidence_sha256":null,"evidence_state":null,"evidence_version":null,"experiment_confi'
    b'g_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0000-00'
    b'00-0000-000000000002","experiment_version":1,"ineligible_reason":null,"portfolio_id":"00000000-0000-0000-0000-'
    b'000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio'
    b'_version":1,"primary_intent_sha256":null,"primary_invocation_id":null,"primary_invocation_version":null,"secur'
    b'ity_id":"00000000-0000-0000-0000-000000000008","tenant_id":"00000000-0000-0000-0000-000000000001","unit_id":"0'
    b'0000000-0000-0000-0000-000000000006","unit_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaa","unit_version":1}}]},"domain":"dayu.u21.proposal-input","version":1}'
)
INPUT_GOLDEN_SHA256 = '9384a16a79da56235e41926602de1a76016b65b44a4570e06c18ba13c5d5e95a'

TREATMENT_GOLDEN: bytes = (
    b'{"content":{"a1_binding_id":null,"a1_binding_sha256":null,"a2_binding_id":null,"a2_binding_sha256":null,"arm_c'
    b'ode":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","assessment_execution_evidence_id":null,"assessment_'
    b'present":null,"assessment_ref_sha256":null,"assessment_state":null,"baseline_allocation_batch_id":"00000000-00'
    b'00-0000-0000-000000000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaa","baseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-000000000007'
    b'","closed_reason":null,"consumption_disposition":null,"current_quantity":1,"decision_batch_id":"00000000-0000-'
    b'0000-0000-000000000003","decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaa","decision_batch_version":1,"eligibility_disposition":"TEST","eligibility_input_sha256":"aaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_version":1,"eligibility_receipt_id":"00000000-0000-0000-'
    b'0000-00000000000b","eligibility_receipt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaa","eligibility_receipt_version":1,"evidence_sha256":null,"evidence_state":null,"evidence_version":null,"exp'
    b'eriment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"000'
    b'00000-0000-0000-0000-000000000002","experiment_version":1,"fallback_marker":null,"ineligible_reason":null,"por'
    b'tfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"primary_intent_sha256":null,"primary_invocation_id":null,"pri'
    b'mary_invocation_version":null,"security_id":"00000000-0000-0000-0000-000000000008","tenant_id":"00000000-0000-'
    b'0000-0000-000000000001","treated_target_quantity":3,"treatment_line_id":"00000000-0000-0000-0000-00000000000a"'
    b',"treatment_line_version":1,"treatment_reason":"TEST","unit_id":"00000000-0000-0000-0000-000000000006","unit_s'
    b'ha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1},"domain":"dayu.u21'
    b'.treatment-content","version":1}'
)
TREATMENT_GOLDEN_SHA256 = '0a963f5e0fb525d14e02718f6f63376a89fcfdd5694f8f5edc06287dd7a2415b'

LINE_GOLDEN: bytes = (
    b'{"content":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch_id":"00'
    b'000000-0000-0000-0000-000000000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaa","baseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-000'
    b'000000007","closed_reason":null,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003'
    b'","decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_v'
    b'ersion":1,"experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","exper'
    b'iment_id":"00000000-0000-0000-0000-000000000002","experiment_version":1,"fallback_marker":null,"line_dispositi'
    b'on":"TEST","line_ordinal":7,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_id":"00000000-0000-0'
    b'000-0000-00000000000c","proposal_version":1,"proposed_target_quantity":3,"security_id":"00000000-0000-0000-000'
    b'0-000000000008","tenant_id":"00000000-0000-0000-0000-000000000001","treatment_line_id":"00000000-0000-0000-000'
    b'0-00000000000a","treatment_line_sha256":"0a963f5e0fb525d14e02718f6f63376a89fcfdd5694f8f5edc06287dd7a2415b","tr'
    b'eatment_line_version":1,"treatment_reason":"TEST","unit_id":"00000000-0000-0000-0000-000000000006","unit_sha25'
    b'6":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","unit_version":1},"domain":"dayu.u21.lin'
    b'e-content","version":1}'
)
LINE_GOLDEN_SHA256 = '2afea0dea5bb4e37127eccb10749ff93da7b6e43c5208a8b6128cb2fb7e9709e'

PROPOSAL_GOLDEN: bytes = (
    b'{"content":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_batch_id":"00'
    b'000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaa","baseline_treatment_root_sha256":"55357983a5cefaafd9c2db60c1271ae7f4bc024208e714c0d46e737c88ac0704"'
    b',"baseline_version":1,"cancelled_count":0,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision'
    b'_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"'
    b'expected_line_count":1,"experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaa","experiment_id":"00000000-0000-0000-0000-000000000002","experiment_version":1,"failed_closed_count":0,"'
    b'fallback_count":0,"ineligible_count":0,"input_fingerprint":"9384a16a79da56235e41926602de1a76016b65b44a4570e06c'
    b'18ba13c5d5e95a","portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_id":"00000000-0000-0000-0000-000'
    b'00000000c","proposal_line_root_sha256":"ad4581bece9ec889e8c89457664c8ab8b3f8eb6b5b1320863f6226053e39f316","pro'
    b'posal_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","proposal_version":1,"'
    b'reducer_version":1,"security_manifest_root_sha256":"84538e2c065c0ff964927becb66a025ca50d292a23313bd1f2557a8e24'
    b'06e8f6","tenant_id":"00000000-0000-0000-0000-000000000001","unit_manifest_root_sha256":"4b8df9341b0ff2fac3555b'
    b'0d2553d2812730742f059ea7f9ffe290ff58b03a03"},"domain":"dayu.u21.proposal-content","version":1}'
)
PROPOSAL_GOLDEN_SHA256 = 'd9e1edf99398e181574070c581b9904c968bf088ecfc438ff94dbfd2e8d27892'

TWO_INPUT_GOLDEN: bytes = (
    b'{"content":{"anchor":{"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","baseline_allocation_bat'
    b'ch_id":"00000000-0000-0000-0000-000000000009","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaa","baseline_version":1,"decision_batch_id":"00000000-0000-0000-0000-000000000003","decision'
    b'_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_batch_version":1,"'
    b'experiment_config_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"'
    b'00000000-0000-0000-0000-000000000002","experiment_version":1,"policy_snapshot_id":"00000000-0000-0000-0000-000'
    b'00000000d","policy_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","policy'
    b'_snapshot_version":1,"portfolio_id":"00000000-0000-0000-0000-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_version":1,"proposal_policy_sha256":"aaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reducer_version":1,"tenant_id":"00000000-0000-0000-000'
    b'0-000000000001"},"items":[{"risk_input":{"lot_size":1,"market_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio_snapshot_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaa","risk_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},'
    b'"treatment_source":{"a1_binding_id":null,"a1_binding_sha256":null,"a2_binding_id":null,"a2_binding_sha256":nul'
    b'l,"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","assessment_execution_evidence_id":null,"ass'
    b'essment_present":null,"assessment_ref_sha256":null,"assessment_state":null,"baseline_allocation_batch_id":"000'
    b'00000-0000-0000-0000-000000000009","baseline_line_ordinal":7,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaa","baseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-0000'
    b'00000007","consumption_disposition":null,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-000'
    b'000000003","decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decisio'
    b'n_batch_version":1,"eligibility_disposition":"TEST","eligibility_input_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaa","eligibility_policy_version":1,"eligibility_receipt_id":"00000000-0000-0000-0000-00000000'
    b'000b","eligibility_receipt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibi'
    b'lity_receipt_version":1,"evidence_sha256":null,"evidence_state":null,"evidence_version":null,"experiment_confi'
    b'g_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0000-00'
    b'00-0000-000000000002","experiment_version":1,"ineligible_reason":null,"portfolio_id":"00000000-0000-0000-0000-'
    b'000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfolio'
    b'_version":1,"primary_intent_sha256":null,"primary_invocation_id":null,"primary_invocation_version":null,"secur'
    b'ity_id":"00000000-0000-0000-0000-000000000008","tenant_id":"00000000-0000-0000-0000-000000000001","unit_id":"0'
    b'0000000-0000-0000-0000-000000000006","unit_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaa","unit_version":1}},{"risk_input":{"lot_size":2,"market_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
    b'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","portfolio_snapshot_sha256":"cccccccccccccccccccccccccccccccccccccccccccc'
    b'cccccccccccccccccccc","risk_policy_sha256":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"}'
    b',"treatment_source":{"a1_binding_id":null,"a1_binding_sha256":null,"a2_binding_id":null,"a2_binding_sha256":nu'
    b'll,"arm_code":"Q0","arm_id":"00000000-0000-0000-0000-000000000004","assessment_execution_evidence_id":null,"as'
    b'sessment_present":null,"assessment_ref_sha256":null,"assessment_state":null,"baseline_allocation_batch_id":"00'
    b'000000-0000-0000-0000-000000000009","baseline_line_ordinal":21,"baseline_line_sha256":"aaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","baseline_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaa","baseline_target_quantity":2,"baseline_version":1,"candidate_id":"00000000-0000-0000-0000-00'
    b'0000000107","consumption_disposition":null,"current_quantity":1,"decision_batch_id":"00000000-0000-0000-0000-0'
    b'00000000003","decision_batch_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decis'
    b'ion_batch_version":1,"eligibility_disposition":"TEST","eligibility_input_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligibility_policy_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaaaaaaaaaaaaaaa","eligibility_policy_version":1,"eligibility_receipt_id":"00000000-0000-0000-0000-000000'
    b'00000b","eligibility_receipt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","eligi'
    b'bility_receipt_version":1,"evidence_sha256":null,"evidence_state":null,"evidence_version":null,"experiment_con'
    b'fig_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","experiment_id":"00000000-0000-'
    b'0000-0000-000000000002","experiment_version":1,"ineligible_reason":null,"portfolio_id":"00000000-0000-0000-000'
    b'0-000000000005","portfolio_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","portfol'
    b'io_version":1,"primary_intent_sha256":null,"primary_invocation_id":null,"primary_invocation_version":null,"sec'
    b'urity_id":"00000000-0000-0000-0000-000000000108","tenant_id":"00000000-0000-0000-0000-000000000001","unit_id":'
    b'"00000000-0000-0000-0000-000000000106","unit_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    b'aaaaaaaa","unit_version":1}}]},"domain":"dayu.u21.proposal-input","version":1}'
)
TWO_INPUT_GOLDEN_SHA256 = '730d1abf2c1d23fe343979ed9cec376db962eb06c0ef2e5b81bf8bcddd8c63ed'

_Inputs: TypeAlias = tuple[CanonicalRecord, tuple[CanonicalRecord, ...], tuple[CanonicalRecord, ...]]
_BudgetDimension: TypeAlias = Literal["bytes", "nodes", "depth", "array"]
_ORIGINAL_PARSE = canonical.parse_canonical_json
_parse_observations: list[tuple[int, int | None, int | None, int | None]] = []
_forced_budget: tuple[_BudgetDimension, int] | None = None


class _RecordSubclass(CanonicalRecord):
    """仅用于exact record拒绝的synthetic子类，不是可信声明。"""


class _IntegerSubclass(CanonicalInteger):
    """仅用于F0前置子类拒绝的synthetic值，不冒public入口执行。"""


class _RecordTupleSubclass(tuple[CanonicalRecord, ...]):
    """仅用于exact tuple边界的synthetic子类。"""


def _entry_key(entry: tuple[str, CanonicalValue]) -> bytes:
    """参数：fixture条目；返回：UTF8排序键；异常：非法Unicode直接使fixture失败。"""
    return entry[0].encode("utf-8")


def _record(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """参数：输入fixture条目；返回：F0输入record；异常：坏fixture失败，不生成expected输出。"""
    return CanonicalRecord(tuple(sorted(entries, key=_entry_key)))


def _as_record(value: CanonicalValue) -> CanonicalRecord:
    """参数：fixture节点；返回：exact record；异常：错误fixture形状断言失败。"""
    assert isinstance(value, CanonicalRecord) and type(value) is CanonicalRecord
    return value


def _get(record: CanonicalRecord, key: str) -> CanonicalValue:
    """参数：fixture与键；返回：原输入值；异常：仅固定fixture缺键错误。"""
    for name, value in record.entries:
        if name == key:
            return value
    raise AssertionError("FIXTURE_KEY")


def _content(raw: bytes) -> CanonicalRecord:
    """参数：独立synthetic literal；返回：仅用作输入的content；异常：F0或fixture错误测试失败。"""
    root = _as_record(_ORIGINAL_PARSE(raw, max_bytes=8388608, max_nodes=65536, max_depth=7, max_array_items=1024))
    return _as_record(_get(root, "content"))


def _pick(record: CanonicalRecord, keys: tuple[str, ...]) -> CanonicalRecord:
    """参数：fixture及独立固定投影键；返回：输入record；异常：缺键使fixture失败。"""
    return _record(tuple((key, _get(record, key)) for key in keys))


def _change(record: CanonicalRecord, key: str, value: CanonicalValue) -> CanonicalRecord:
    """参数：fixture/已有键/新值；返回：仅单侧突变的输入；异常：原键缺失或F0闭合失败。"""
    assert any(name == key for name, _ in record.entries)
    return CanonicalRecord(tuple((name, value if name == key else previous) for name, previous in record.entries))


def _drop(record: CanonicalRecord, key: str) -> CanonicalRecord:
    """参数：fixture及待删键；返回：缺键输入；异常：F0错误作为测试失败。"""
    return CanonicalRecord(tuple((name, value) for name, value in record.entries if name != key))


def _source(entry: CanonicalRecord) -> CanonicalRecord:
    """参数：输入entry；返回：source47 fixture；异常：形状错误断言失败。"""
    return _as_record(_get(entry, "treatment_source"))


def _risk(entry: CanonicalRecord) -> CanonicalRecord:
    """参数：输入entry；返回：risk4 fixture；异常：形状错误断言失败。"""
    return _as_record(_get(entry, "risk_input"))


def _entry(source: CanonicalRecord, risk: CanonicalRecord) -> CanonicalRecord:
    """参数：显式配对的两个fixture；返回：输入entry；异常：F0闭合错误测试失败。"""
    return _record((("risk_input", risk), ("treatment_source", source)))


def _expected(entries: tuple[CanonicalRecord, ...]) -> tuple[CanonicalRecord, ...]:
    """参数：synthetic人口；返回：其独立固定member键投影；异常：fixture缺键失败，不生成摘要oracle。"""
    return tuple(_pick(_source(item), MEMBER_KEYS) for item in entries)


def _inputs(*, two: bool = False) -> _Inputs:
    """参数：明确选择单/双人口literal；返回：仅输入树；异常：fixture错误失败，expected bytes不重编码。"""
    content = _content(TWO_INPUT_GOLDEN if two else INPUT_GOLDEN)
    array = _get(content, "items")
    assert isinstance(array, CanonicalArray) and type(array) is CanonicalArray
    entries = tuple(_as_record(item) for item in array.items)
    return _as_record(_get(content, "anchor")), _expected(entries), entries


def _different(value: CanonicalValue) -> CanonicalValue:
    """参数：scope/member合法标量；返回：不同但同种类的fixture；异常：不支持的fixture种类失败。"""
    if isinstance(value, CanonicalInteger):
        return CanonicalInteger(str(int(value.lexeme) + 1))
    if isinstance(value, str):
        if len(value) == 64:
            return "b" * 64 if value != "b" * 64 else "c" * 64
        if len(value) == 36:
            return "00000000-0000-0000-0000-000000099999"
        return "A1" if value != "A1" else "A2"
    raise AssertionError("FIXTURE_SCALAR")


def _forbidden_encode(value: CanonicalValue, *, max_bytes: int) -> bytes:
    """参数：不应到达的encoder输入；返回：不返回；异常：固定哨兵，证明拒绝发生于编码前。"""
    raise AssertionError("ENCODE_BEFORE_COMPLETE_GUARDS")


def _forbidden_treatment(content: CanonicalValue) -> constructor.CanonicalDigestV1:
    """参数：不应调用的T输入；返回：不返回；异常：固定哨兵，禁止pre-ID借full入口。"""
    raise AssertionError("PREID_CALLED_TREATMENT")


def _forbidden_line(content: CanonicalValue, *, treatment: constructor.CanonicalDigestV1) -> constructor.CanonicalDigestV1:
    """参数：不应调用的L输入；返回：不返回；异常：固定哨兵，禁止pre-ID借full入口。"""
    raise AssertionError("PREID_CALLED_LINE")


def _forbidden_proposal(
    source_anchor: CanonicalRecord, proposal_seed: CanonicalRecord,
    expected_members: tuple[CanonicalRecord, ...], entries: tuple[constructor.PopulationLineInputV1, ...],
) -> constructor.ProposalConstructionV1:
    """参数：不应调用的full P输入；返回：不返回；异常：固定哨兵，禁止pre-ID借full入口。"""
    raise AssertionError("PREID_CALLED_PROPOSAL")


def _full_proposal(proposal_id: str, treatment_id: str) -> constructor.ProposalConstructionV1:
    """参数：两套明确给定的合法新身份；返回：实际full构造结果；异常：真实guard失败，不生成expected oracle。"""
    anchor, expected, entries = _inputs()
    treatment = _change(_content(TREATMENT_GOLDEN), "treatment_line_id", treatment_id)
    treatment_value = constructor.construct_treatment_content_v1(treatment)
    line = _change(_content(LINE_GOLDEN), "treatment_line_id", treatment_id)
    line = _change(line, "treatment_line_sha256", treatment_value.sha256)
    line = _change(line, "proposal_id", proposal_id)
    seed = _change(_pick(_content(PROPOSAL_GOLDEN), SEED_KEYS), "proposal_id", proposal_id)
    return constructor.construct_proposal_v1(
        anchor, seed, expected, (constructor.PopulationLineInputV1(treatment, line, _risk(entries[0])),),
    )


def _parse_spy(
    raw: bytes, *, max_bytes: int, max_nodes: int | None = None,
    max_depth: int | None = None, max_array_items: int | None = None,
) -> CanonicalValue:
    """参数：实际parser四界；返回：原F0解析；异常：受控降低单维上限，不改变production profile。"""
    _parse_observations.append((max_bytes, max_nodes, max_depth, max_array_items))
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
    return _ORIGINAL_PARSE(raw, max_bytes=max_bytes, max_nodes=max_nodes, max_depth=max_depth, max_array_items=max_array_items)


def _wide_population() -> _Inputs:
    """参数：无；返回：1024完整最大物理宽度synthetic声明；异常：fixture失败，不证明native policy允许。"""
    anchor, _, base = _inputs()
    anchor = _change(anchor, "arm_code", "\x01" * 2)
    for key in ANCHOR_KEYS:
        if key.endswith("_version"):
            anchor = _change(anchor, key, CanonicalInteger(str(2**31 - 1 if key == "reducer_version" else 2**63 - 1)))
    text_widths = {
        "arm_code": 2, "assessment_state": 8, "consumption_disposition": 32,
        "eligibility_disposition": 12, "evidence_state": 24, "ineligible_reason": 48,
    }
    entries: list[CanonicalRecord] = []
    for index in range(1024):
        source = _source(base[0])
        for key in SOURCE_KEYS:
            value = _get(source, key)
            if key in text_widths:
                source = _change(source, key, "\x01" * text_widths[key])
            elif key.endswith("_version"):
                source = _change(source, key, CanonicalInteger(str(2**63 - 1)))
            elif key in ("current_quantity", "baseline_target_quantity"):
                source = _change(source, key, CanonicalInteger(str(10**38 - 1)))
            elif value is None and key.endswith("_id"):
                source = _change(source, key, f"00000000-0000-0000-0000-{60000 + index:012x}")
            elif value is None and key.endswith("_sha256"):
                source = _change(source, key, "a" * 64)
            elif key == "assessment_present":
                source = _change(source, key, False)
        for key, offset in (("unit_id", 10000), ("candidate_id", 20000), ("security_id", 30000)):
            source = _change(source, key, f"00000000-0000-0000-0000-{offset + index:012x}")
        source = _change(source, "baseline_line_ordinal", CanonicalInteger(str(-(2**31) + 2 * index)))
        risk = _change(_risk(base[0]), "lot_size", CanonicalInteger(str(10**38 - 1)))
        entries.append(_entry(source, risk))
    population = tuple(entries)
    return anchor, _expected(population), population


def test_single_independent_complete_literal_and_schema_oracles() -> None:
    """参数无；核全部字节/SHA与独立20/10/47/4键全集；异常：算法或闭合字段漂移断言失败。"""
    anchor, expected, entries = _inputs()
    assert tuple(key for key, _ in anchor.entries) == ANCHOR_KEYS
    assert tuple(key for key, _ in expected[0].entries) == MEMBER_KEYS
    assert tuple(key for key, _ in _source(entries[0]).entries) == SOURCE_KEYS
    assert tuple(key for key, _ in _risk(entries[0]).entries) == RISK_KEYS
    for raw, digest in (
        (TREATMENT_GOLDEN, TREATMENT_GOLDEN_SHA256), (LINE_GOLDEN, LINE_GOLDEN_SHA256),
        (PROPOSAL_GOLDEN, PROPOSAL_GOLDEN_SHA256),
    ):
        assert sha256(raw).hexdigest() == digest
    assert len(INPUT_GOLDEN) == 3596 and sha256(INPUT_GOLDEN).hexdigest() == INPUT_GOLDEN_SHA256
    result = constructor.construct_proposal_input_fingerprint_v1(anchor, expected, entries)
    assert result.domain == "proposal-input"
    assert result.canonical_bytes == INPUT_GOLDEN and result.sha256 == INPUT_GOLDEN_SHA256


@pytest.mark.parametrize("reverse_expected,reverse_entries", [(False, False), (False, True), (True, False), (True, True)])
def test_two_member_literal_preserves_pairing_and_business_order(reverse_expected: bool, reverse_entries: bool) -> None:
    """参数为两独立乱序；双成员risk各异/ordinal7与21仍逐字同独立literal；异常：错配/排序错失败。"""
    anchor, expected, entries = _inputs(two=True)
    result = constructor.construct_proposal_input_fingerprint_v1(
        anchor, tuple(reversed(expected)) if reverse_expected else expected,
        tuple(reversed(entries)) if reverse_entries else entries,
    )
    assert sha256(TWO_INPUT_GOLDEN).hexdigest() == TWO_INPUT_GOLDEN_SHA256
    assert result.canonical_bytes == TWO_INPUT_GOLDEN and result.sha256 == TWO_INPUT_GOLDEN_SHA256


def test_legal_risk_swap_changes_fingerprint_without_claiming_authority() -> None:
    """参数无；调用者合法交换risk时改变摘要，pure入口不自称识别真实配对；异常：risk未入前像失败。"""
    anchor, expected, entries = _inputs(two=True)
    swapped = (_entry(_source(entries[0]), _risk(entries[1])), _entry(_source(entries[1]), _risk(entries[0])))
    result = constructor.construct_proposal_input_fingerprint_v1(anchor, expected, swapped)
    assert result.sha256 != TWO_INPUT_GOLDEN_SHA256 and result.canonical_bytes != TWO_INPUT_GOLDEN


def test_preid_matches_two_distinct_given_new_identity_sets() -> None:
    """参数无；两套给定T/P新身份共享源前像、T/L/P摘要不同；异常：误含新ID或full路径漂移失败。"""
    before = constructor.construct_proposal_input_fingerprint_v1(*_inputs())
    first = _full_proposal("00000000-0000-0000-0000-000000080001", "00000000-0000-0000-0000-000000080002")
    second = _full_proposal("00000000-0000-0000-0000-000000090001", "00000000-0000-0000-0000-000000090002")
    assert before.canonical_bytes == first.input_fingerprint.canonical_bytes == second.input_fingerprint.canonical_bytes == INPUT_GOLDEN
    assert before.sha256 == first.input_fingerprint.sha256 == second.input_fingerprint.sha256 == INPUT_GOLDEN_SHA256
    assert first.ordered_treatments != second.ordered_treatments
    assert first.ordered_lines != second.ordered_lines and first.proposal != second.proposal


def test_public_entry_never_calls_identity_requiring_constructors(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为full入口哨兵；无T/P/R新身份仍可求pre-ID；异常：绕回full构造则固定哨兵失败。"""
    arguments = _inputs()
    monkeypatch.setattr(constructor, "construct_treatment_content_v1", _forbidden_treatment)
    monkeypatch.setattr(constructor, "construct_line_content_v1", _forbidden_line)
    monkeypatch.setattr(constructor, "construct_proposal_v1", _forbidden_proposal)
    result = constructor.construct_proposal_input_fingerprint_v1(*arguments)
    assert result.canonical_bytes == INPUT_GOLDEN and result.sha256 == INPUT_GOLDEN_SHA256


def test_every_closed_schema_key_is_required_and_extra_rejected_before_encode(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为encode哨兵；逐20/10/47/4/2缺键和extra均提前拒；异常：漏字段或静默丢弃失败。"""
    anchor, expected, entries = _inputs()
    source, risk = _source(entries[0]), _risk(entries[0])
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    for key in ANCHOR_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_input_fingerprint_v1(_drop(anchor, key), expected, entries)
    for key in MEMBER_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_input_fingerprint_v1(anchor, (_drop(expected[0], key),), entries)
    for key in SOURCE_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(_drop(source, key), risk),))
    for key in RISK_KEYS:
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(source, _drop(risk, key)),))
    for key in ("risk_input", "treatment_source"):
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_drop(entries[0], key),))
    for target in ("anchor", "member", "source", "risk", "entry"):
        extra = (("zz_extra", None),)
        with pytest.raises(ValueError, match="^C0_SCHEMA$"):
            constructor.construct_proposal_input_fingerprint_v1(
                _record(anchor.entries + extra) if target == "anchor" else anchor,
                (_record(expected[0].entries + extra),) if target == "member" else expected,
                (_record(entries[0].entries + extra),) if target == "entry" else (
                    _entry(_record(source.entries + extra) if target == "source" else source,
                           _record(risk.entries + extra) if target == "risk" else risk),
                ),
            )


@pytest.mark.parametrize("key", ["proposal_id", "treatment_line_id", "treatment_line_version", "treated_target_quantity", "treatment_reason", "fallback_marker", "closed_reason", "input_fingerprint"])
def test_source_rejects_allocated_output_fields_and_roots(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为本次新身份/输出/root列；全部extra提前拒；异常：静默剔列会使测试失败。"""
    anchor, expected, entries = _inputs()
    extra_source = _record(_source(entries[0]).entries + ((key, None),))
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_SCHEMA$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(extra_source, _risk(entries[0])),))


@pytest.mark.parametrize("key", SCOPE_KEYS)
def test_each_scope_or_baseline_anchor_mismatch_precedes_encode(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为C12+B3单侧漂移；编码前逐值拒绝；异常：scope链接漏核失败。"""
    anchor, expected, entries = _inputs()
    bad_anchor = _change(anchor, key, _different(_get(anchor, key)))
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_input_fingerprint_v1(bad_anchor, expected, entries)


@pytest.mark.parametrize("key", MEMBER_KEYS)
def test_each_expected_member_mismatch_precedes_encode(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为U5+B5单侧版本/身份/hash/ordinal漂移；提前拒；异常：只比部分身份失败。"""
    anchor, expected, entries = _inputs()
    bad = _change(expected[0], key, _different(_get(expected[0], key)))
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, (bad,), entries)


@pytest.mark.parametrize("kind", ["missing_expected", "extra_expected", "missing_entry", "extra_entry", "zero", "over", "duplicate", "unit_version", "security", "ordinal"])
def test_complete_population_and_uniqueness_precede_encode(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为缺多/空/超限/重复/异版本复用等；不修复或去重；异常：提前人口拒绝漏检失败。"""
    anchor, expected, entries = _inputs(two=True)
    if kind == "missing_expected":
        expected = expected[:1]
    elif kind == "extra_expected":
        expected = expected + expected[:1]
    elif kind == "missing_entry":
        entries = entries[:1]
    elif kind == "extra_entry":
        entries = entries + entries[:1]
    elif kind == "zero":
        expected, entries = (), ()
    elif kind == "over":
        expected, entries = expected[:1] * 1025, entries[:1] * 1025
    else:
        second = _source(entries[1])
        if kind == "duplicate":
            second = _source(entries[0])
        elif kind == "unit_version":
            second = _change(second, "unit_id", _get(_source(entries[0]), "unit_id"))
            second = _change(second, "unit_version", CanonicalInteger("2"))
        elif kind == "security":
            second = _change(second, "security_id", _get(_source(entries[0]), "security_id"))
        else:
            second = _change(second, "baseline_line_ordinal", CanonicalInteger("7"))
        entries = (entries[0], _entry(second, _risk(entries[1])))
        expected = _expected(entries)
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_POPULATION$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, entries)


def test_source_side_population_is_independently_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为encode哨兵；expected正常但source重复仍人口拒绝；异常：只校验expected会失败。"""
    anchor, expected, entries = _inputs(two=True)
    bad = (entries[0], _entry(_source(entries[0]), _risk(entries[1])))
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_POPULATION$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, bad)


def test_expected_and_source_cannot_be_independently_misbound(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为encode哨兵；全人口合法但source成员字段错配提前拒；异常：仅比数量会失败。"""
    anchor, expected, entries = _inputs(two=True)
    first = _change(_source(entries[0]), "candidate_id", _get(_source(entries[1]), "candidate_id"))
    bad = (_entry(first, _risk(entries[0])), entries[1])
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_LINK$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, bad)


def test_exact_tuple_and_record_subclasses_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为encode哨兵；公开签名内的tuple/record子类仍拒；异常：以isinstance放行会失败。"""
    anchor, expected, entries = _inputs()
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    for args in (
        (_RecordSubclass(anchor.entries), expected, entries),
        (anchor, _RecordTupleSubclass(expected), entries),
        (anchor, expected, _RecordTupleSubclass(entries)),
        (anchor, (_RecordSubclass(expected[0].entries),), entries),
        (anchor, expected, (_RecordSubclass(entries[0].entries),)),
    ):
        with pytest.raises(ValueError, match="^C0_TYPE$"):
            constructor.construct_proposal_input_fingerprint_v1(*args)


@pytest.mark.parametrize("bad", [None, True, "not_a_record", CanonicalInteger("1"), CanonicalArray(())])
def test_child_closed_kinds_rejected_before_encode(bad: CanonicalValue, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为错误闭合child节点；source与risk均exact record；异常：类型漏核失败。"""
    anchor, expected, entries = _inputs()
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    for key in ("risk_input", "treatment_source"):
        with pytest.raises(ValueError, match="^C0_TYPE$"):
            constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_change(entries[0], key, bad),))


@pytest.mark.parametrize("key,bad", [
    ("current_quantity", True), ("current_quantity", "1"), ("current_quantity", None),
    ("current_quantity", CanonicalInteger("-1")), ("current_quantity", CanonicalInteger(str(10**38))),
    ("baseline_line_ordinal", CanonicalInteger(str(-(2**31) - 1))),
    ("baseline_line_ordinal", CanonicalInteger(str(2**31))), ("unit_version", CanonicalInteger("0")),
    ("unit_version", CanonicalInteger(str(2**63))), ("assessment_present", CanonicalInteger("1")),
    ("unit_id", "00000000-0000-0000-0000-00000000000A"), ("unit_id", "not-a-uuid"),
    ("unit_sha256", "A" * 64), ("unit_sha256", "a" * 63), ("eligibility_disposition", "x" * 13),
    ("eligibility_disposition", "e\u0301"), ("eligibility_disposition", " leading"),
    ("eligibility_disposition", "nul\x00value"), ("eligibility_disposition", "\ud800"),
])
def test_source_exact_types_ranges_and_text(key: str, bad: CanonicalValue, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为坏物理类型/词元/边界；均在编码前固定拒；异常：转换/default/normalize弱化失败。"""
    anchor, expected, entries = _inputs()
    source = _change(_source(entries[0]), key, bad)
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_(TYPE|RANGE)$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(source, _risk(entries[0])),))


@pytest.mark.parametrize("key,bad", [
    ("lot_size", CanonicalInteger("0")), ("lot_size", True), ("lot_size", CanonicalInteger(str(10**38))),
    ("market_snapshot_sha256", None), ("portfolio_snapshot_sha256", "A" * 64), ("risk_policy_sha256", "a" * 63),
])
def test_risk4_exact_types_and_bounds(key: str, bad: CanonicalValue, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为risk4非法声明；不default任何快照或policy；异常：guard漏检失败。"""
    anchor, expected, entries = _inputs()
    risk = _change(_risk(entries[0]), key, bad)
    monkeypatch.setattr(canonical, "encode_canonical_json", _forbidden_encode)
    with pytest.raises(ValueError, match="^C0_(TYPE|RANGE)$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(_source(entries[0]), risk),))


def test_f0_integer_subclass_fixture_rejection_is_not_public_execution() -> None:
    """参数无；保exact子类拒绝并明确停在F0输入构造；异常：F0放行则失败，不冒C1覆盖。"""
    _, _, entries = _inputs()
    with pytest.raises(ValueError, match="^值不是闭合的 F0 JSON 语法节点$"):
        _change(_source(entries[0]), "current_quantity", _IntegerSubclass("1"))


def test_legal_null_false_numeric_and_negative_noncontinuous_ordinal() -> None:
    """参数无；nullable保留/False/numeric38与原int4非连续负序可声明；异常：误default/重新编号失败。"""
    anchor, _, entries = _inputs(two=True)
    changed: list[CanonicalRecord] = []
    for entry, ordinal in zip(entries, (-(2**31), 21), strict=True):
        source = _change(_source(entry), "baseline_line_ordinal", CanonicalInteger(str(ordinal)))
        source = _change(source, "current_quantity", CanonicalInteger(str(10**38 - 1)))
        source = _change(source, "assessment_present", False)
        source = _change(source, "assessment_state", "é" * 8)
        changed.append(_entry(source, _risk(entry)))
    population = tuple(changed)
    result = constructor.construct_proposal_input_fingerprint_v1(anchor, _expected(population), tuple(reversed(population)))
    assert b'"baseline_line_ordinal":-2147483648' in result.canonical_bytes
    assert b'"assessment_present":false' in result.canonical_bytes and b'"a1_binding_id":null' in result.canonical_bytes
    assert result.sha256 != TWO_INPUT_GOLDEN_SHA256


@pytest.mark.parametrize("key", RISK_KEYS)
def test_each_legal_risk_input_change_affects_fingerprint(key: str) -> None:
    """参数为每一risk输入；合法声明变化确实进入fingerprint；异常：漏字段失败，不认证其业务合法。"""
    anchor, expected, entries = _inputs()
    risk = _change(_risk(entries[0]), key, _different(_get(_risk(entries[0]), key)))
    result = constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(_source(entries[0]), risk),))
    assert result.sha256 != INPUT_GOLDEN_SHA256


def test_coherent_scope_member_and_source_changes_affect_fingerprint() -> None:
    """参数无；双侧一致source/anchor与expected变化入前像；异常：只返回旧cache/漏source字段失败。"""
    anchor, expected, entries = _inputs()
    new_hash = "b" * 64
    anchor = _change(anchor, "baseline_sha256", new_hash)
    source = _change(_source(entries[0]), "baseline_sha256", new_hash)
    expected = (_change(expected[0], "baseline_sha256", new_hash),)
    result = constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(source, _risk(entries[0])),))
    assert result.sha256 != INPUT_GOLDEN_SHA256
    source = _change(source, "current_quantity", CanonicalInteger("3"))
    second = constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(source, _risk(entries[0])),))
    assert second.sha256 != result.sha256


def test_explicit_profile_limits_and_one_complete_fingerprint_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为真实parser spy；新入口只用原四界完整解析一次；异常：漏界/换profile/逐行全批解析失败。"""
    arguments = _inputs(two=True)
    _parse_observations.clear()
    monkeypatch.setattr(canonical, "parse_canonical_json", _parse_spy)
    result = constructor.construct_proposal_input_fingerprint_v1(*arguments)
    assert result.canonical_bytes == TWO_INPUT_GOLDEN
    assert _parse_observations == [(8388608, 65536, 7, 1024)]


@pytest.mark.parametrize("dimension,exact,below", [("bytes", 3596, 3595), ("nodes", 80, 79), ("depth", 6, 5), ("array", 2, 1)])
def test_lowered_parser_seam_exact_and_one_below(
    dimension: _BudgetDimension, exact: int, below: int, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为独立literal节点/深度及降低预算；仅证四界传播，非声称生产profile穷尽精确容量。"""
    global _forced_budget
    arguments = _inputs(two=dimension == "array")
    monkeypatch.setattr(canonical, "parse_canonical_json", _parse_spy)
    try:
        _forced_budget = (dimension, exact)
        constructor.construct_proposal_input_fingerprint_v1(*arguments)
        _forced_budget = (dimension, below)
        with pytest.raises(ValueError, match="^C0_BOUNDS$"):
            constructor.construct_proposal_input_fingerprint_v1(*arguments)
    finally:
        _forced_budget = None


def test_maximum_1024_complete_physical_width_population() -> None:
    """参数无；原budget接收完整1024最大宽度synthetic声明；异常：截断/不完整/错误限界失败。"""
    arguments = _wide_population()
    result = constructor.construct_proposal_input_fingerprint_v1(*arguments)
    content = _content(result.canonical_bytes)
    array = _get(content, "items")
    assert isinstance(array, CanonicalArray) and len(array.items) == 1024
    assert len(result.canonical_bytes) < 8388608


def test_fixed_error_hides_rejected_scalar_and_preserves_null_distinction() -> None:
    """参数无；错误只含固定码且NULL不等缺键；异常：泄露输入或自动补键失败。"""
    anchor, expected, entries = _inputs()
    sentinel = "DO_NOT_ECHO_REJECTED_SOURCE_SENTINEL"
    source = _change(_source(entries[0]), "eligibility_disposition", sentinel)
    with pytest.raises(ValueError, match="^C0_RANGE$") as caught:
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(source, _risk(entries[0])),))
    assert str(caught.value) == "C0_RANGE" and sentinel not in repr(caught.value)
    with pytest.raises(ValueError, match="^C0_SCHEMA$"):
        constructor.construct_proposal_input_fingerprint_v1(anchor, expected, (_entry(_drop(_source(entries[0]), "a1_binding_id"), _risk(entries[0])),))
    assert constructor.construct_proposal_input_fingerprint_v1(anchor, expected, entries).canonical_bytes == INPUT_GOLDEN
