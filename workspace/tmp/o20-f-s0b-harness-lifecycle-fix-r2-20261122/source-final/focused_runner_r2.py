"""S0b M01独立focused实际runner；完整磁盘源，禁止原47/444/3491重跑。"""
from __future__ import annotations
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from typing import TypedDict
import xml.etree.ElementTree as ET
import lifecycle_controller_r2 as ctl

ROOT=Path('/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122')
GO=Path('/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/controller-S0b-M-S0b-01-accepted-harness-r2-fix-go.json')
GO_SHA='ecc10673dccd4fdd81200586a24c6dbc21fd25c47048d58da2d424cd9d12cf65'
NAMES=('lifecycle_controller_r2.py','test_lifecycle_r2.py','synthetic_child_r2.py','focused_runner_r2.py')

class Report(TypedDict):
    """精确新旧cohort、实际命令/终态与局部回归；不自称product通过。"""
    kind: str
    mode: str
    failed: bool
    focused_passed: int
    commands: list[ctl.CommandRecord]
    errors: list[ctl.FailureNote]
    failed_context: ctl.ContextRecord|None
    child_lifecycle: ctl.ChildLifecycle|None
    source_before: list[ctl.FileRecord]
    source_after: list[ctl.FileRecord]
    protected_before: list[ctl.FileRecord]
    protected_after: list[ctl.FileRecord]
    scenario_audits: list[ctl.FileRecord]
    GO_sha256: str
    old_product47_rerun: bool
    old_product47_reclassified: bool
    workspace_prefix_created: bool
    actual_service_VM_peer_Clock_PG_network: bool
    independent_review: str


def protect() -> list[ctl.FileRecord]:
    """参数：无；返回仅已给pin的旧产品/测试/controller原件，不写不运行。"""
    expected={ctl.W/'dayu/services/internal/o20_f_record_store.py':'45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d',ctl.W/'tests/services/test_o20_f_record_store.py':'d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19',ctl.W/'workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py':'2e63d55368260307e4aa3d0fcacb1283acd341e42b93be80a75d9ef710169740'}
    records:list[ctl.FileRecord]=[]
    for path,pin in expected.items():
        item=ctl.fact(path)
        if item['sha256']!=pin:raise RuntimeError('protected source pin drift')
        records.append(item)
    return records


def write_report(path: Path, value: Report) -> ctl.FileRecord:
    """参数：新本轮报告；返回0B→native64→body封定记录；不回写旧artifact。"""
    return ctl.seal_bytes(path,(json.dumps(value,ensure_ascii=True,indent=2)+'\n').encode())


def run(mode: str, label: str) -> int:
    """参数：有限mode及新label；返回实际新focused终态，final首错停、不生成下一版本。"""
    if mode not in ('working','final') or not label.startswith(mode+'-validation-') or not label.removeprefix(mode+'-validation-').isdigit():raise ValueError('finite validation label')
    if mode=='final' and label!='final-validation-1':raise ValueError('only first formal run')
    if sha256(GO.read_bytes()).hexdigest()!=GO_SHA:raise RuntimeError('fix GO drift')
    source=Path(__file__).parent;out=ROOT/label;out.mkdir(mode=0o700);synthetic=out/'synthetic';synthetic.mkdir(mode=0o700)
    before=[ctl.fact(source/name) for name in NAMES];protected=protect();commands:list[ctl.CommandRecord]=[];failures=ctl.Failures();passed=0
    ctl.seal_record(out/'sources-before.json',before);ctl.seal_record(out/'protected-before.json',protected)
    config:ctl.ConfigRecord={'include':[os.path.relpath(source/name,out) for name in NAMES],'extraPaths':[str(source),'/Users/wsk/workspace/dayu-agent/.venv/lib/python3.11/site-packages'],'typeCheckingMode':'strict','pythonVersion':'3.11','pythonPlatform':'Darwin'}
    ctl.seal_record(out/'pyrightconfig.json',config);ctl.seal_bytes(out/'pytest.ini',b'[pytest]\n')
    env={'PATH':os.defpath,'LANG':'C','PYTHONDONTWRITEBYTECODE':'1','PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1','PYTHONPATH':str(source),'S0B_FIX_SYNTHETIC_ROOT':str(synthetic)}
    if 'HOME' in os.environ:env['HOME']=os.environ['HOME']
    jobs=[ctl.ToolCommand('strict',[ctl.NODE,ctl.PYRIGHT,'--project',str(out/'pyrightconfig.json'),'--pythonpath',ctl.PYTHON,'--outputjson']),ctl.ToolCommand('ruff',[ctl.RUFF,'check','--no-cache','--select','E9,F63,F7,F82',*[str(source/name) for name in NAMES]]),ctl.ToolCommand('focused',[ctl.PYTHON,'-B','-m','pytest','--noconftest','-c',str(out/'pytest.ini'),'-o','addopts=','-o','pythonpath=','--rootdir',str(source),'--basetemp',str(out/'pytest-owned'),'-v','-s',str(source/'test_lifecycle_r2.py'),'--junitxml',str(out/'generated-pytest.xml')])]
    try:
        for job in jobs:
            failures.context=ctl.CommandContext(job.name,tuple(job.argv),str(ctl.W),None,None,'prepare-raw')
            record=ctl.execute(job,out,env);commands.append(record)
            failures.context=ctl.CommandContext(job.name,tuple(job.argv),record['cwd'],record['actual_PID'],record['wait_rc'],'wait')
            if record['wait_rc']!=0:raise RuntimeError(job.name+' nonzero')
            failures.phase('parse')
            if job.name=='strict':
                summary=ctl.json_map(ctl.parse_map(out/'strict.stdout')['summary'])
                if summary['filesAnalyzed']!=4 or summary['errorCount']!=0 or summary['warningCount']!=0:raise RuntimeError('strict actual4 required')
            elif job.name=='focused':
                _,xml=ctl.stable_raw(out/'generated-pytest.xml');element=ET.fromstring(xml);suites=[element] if element.tag=='testsuite' else list(element)
                passed=sum(int(item.attrib['tests']) for item in suites)
                if passed!=8 or any(int(item.attrib[key])!=0 for item in suites for key in ('failures','errors','skipped')):raise RuntimeError('focused exact8 required')
                ctl.seal_bytes(out/'pytest-snapshot.xml',xml)
            failures.context=None
    except BaseException as error:failures.add('focused-run',error)
    after=[ctl.fact(source/name) for name in NAMES];protected_after=protect()
    if before!=after or protected!=protected_after:failures.add('source-drift',RuntimeError('source/protected full facts drift'))
    audits=[ctl.fact(path) for path in sorted(synthetic.rglob('scenario-audit.json'))]
    report:Report={'kind':'S0b-M01-focused-r2-validation','mode':mode,'failed':bool(failures.events),'focused_passed':passed,'commands':commands,'errors':[ctl.failure_note(x) for x in failures.events],'failed_context':failures.context.record() if failures.context is not None else None,'child_lifecycle':failures.child_lifecycle,'source_before':before,'source_after':after,'protected_before':protected,'protected_after':protected_after,'scenario_audits':audits,'GO_sha256':GO_SHA,'old_product47_rerun':False,'old_product47_reclassified':False,'workspace_prefix_created':False,'actual_service_VM_peer_Clock_PG_network':False,'independent_review':'pending'}
    observed=write_report(out/'terminal.json',report)
    print('TERMINAL',mode,'failed',report['failed'],'passed',passed,'sha',observed['sha256'],flush=True)
    return 1 if failures.events else 0


if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('mode label required')
    raise SystemExit(run(sys.argv[1],sys.argv[2]))
