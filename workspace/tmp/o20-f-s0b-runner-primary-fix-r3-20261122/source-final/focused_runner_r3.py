"""S0b M02：runner有限独立收尾；保留原carrier/primary/context/UNKNOWN，不重跑旧8/47。"""
from __future__ import annotations
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from typing import TypedDict
import xml.etree.ElementTree as ET
import lifecycle_controller_r2 as ctl

ROOT=Path('/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-runner-primary-fix-r3-20261122')
SOURCE=Path(__file__).parent
GO=Path('/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/controller-S0b-M02-accepted-runner-r3-fix-go.json')
GO_SHA='6000c99122d41ae1528a356177b54fa4d63866dc25d77d6e620be4811d1435a2'
NAMES=('lifecycle_controller_r2.py','synthetic_child_r2.py','focused_runner_r3.py','test_runner_r3.py')
EXPECTED_TESTS=13

class Observation(TypedDict):
    """一次独立fact的已知或未知；缺少record不能当健康默认。"""
    path: str
    stage: str
    record: ctl.FileRecord|None
    error: ctl.FailureNote|None

class Report(TypedDict):
    """封存前可知的观察；自身seal完成只由成功run返回及外部FileRecord证明。"""
    kind: str
    mode: str
    failed: bool
    focused_passed: int|None
    commands: list[ctl.CommandRecord]
    errors: list[ctl.FailureNote]
    failed_context: ctl.ContextRecord|None
    available_raw: list[ctl.FileRecord]
    child_lifecycle: ctl.ChildLifecycle|None
    source_before: list[Observation]
    source_after: list[Observation]
    protected_before: list[Observation]
    protected_after: list[Observation]
    scenario_audits: list[Observation]
    control_snapshots: list[Observation]
    source_before_after_equal: bool|None
    protected_before_after_equal: bool|None
    audit_enumeration_complete: bool
    missing_observations_are_unknown: bool
    report_seal_not_self_certified: bool
    healthy_terminal_claimed_by_marker_alone: bool
    GO_sha256: str
    old_M01_closed: bool
    old_product47_or_lifecycle8_rerun: bool
    independent_review: str

class RunnerFailures(ctl.Failures):
    """本runner有限收尾账本，保首个原EvidenceFailure对象引用。"""
    def __init__(self) -> None:
        """无参数；沿用closed主次账本，增加原载体引用。"""
        super().__init__();self.original_carrier:ctl.EvidenceFailure|None=None


class RunnerFailure(ctl.EvidenceFailure):
    """仍是显式EvidenceFailure，额外保原载体对象与真实报告可用性。"""
    def __init__(self, failures: RunnerFailures, report: ctl.FileRecord|None, report_path: Path) -> None:
        """参数：有序实际失败/原carrier/成功seal或未知；不覆盖原exception对象。"""
        super().__init__(failures.events,failures.context,failures.raw,failures.history,failures.child_lifecycle)
        self.original_carrier=failures.original_carrier
        self.report_record=report
        self.report_available=report is not None
        self.attempted_report_path=str(report_path)


def add_error(failures: RunnerFailures, stage: str, error: BaseException) -> None:
    """参数：实际阶段/错误；返回首个原carrier引用，主次按真实发生顺序追加。"""
    if isinstance(error,ctl.EvidenceFailure):
        if not failures.events:
            failures.original_carrier=error;failures.context=error.context;failures.child_lifecycle=error.child_lifecycle
        failures.events.extend([ctl.FailureEvent(stage+'/'+event.stage,event.error) for event in (error.primary,*error.secondary)])
        failures.raw.extend(error.raw)
    else:failures.add(stage,error)


def observe(path: Path, stage: str, failures: RunnerFailures) -> Observation:
    """参数：一个已知路径；返回独立成功或明确未知，IO错不跳后继。"""
    try:return {'path':str(path),'stage':stage,'record':ctl.fact(path),'error':None}
    except BaseException as error:
        start=len(failures.events);add_error(failures,stage,error)
        return {'path':str(path),'stage':stage,'record':None,'error':ctl.failure_note(failures.events[start])}


def protected_specs() -> list[tuple[Path,str]]:
    """参数：无；返回只读旧产品及closed controller/child pin，不启动旧测试。"""
    old=ctl.W/'workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122/source-final'
    return [(ctl.W/'dayu/services/internal/o20_f_record_store.py','45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d'),(ctl.W/'tests/services/test_o20_f_record_store.py','d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19'),(old/'lifecycle_controller_r2.py','e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc'),(old/'synthetic_child_r2.py','b33c1a8de4a3f5f1bc1692770352f3c8762563a1df31a8e3dffaeb915127a892')]


def protect(stage: str, failures: RunnerFailures) -> list[Observation]:
    """参数：当前before/after；返回每个独立保护项，不因一个失败略过其余。"""
    result:list[Observation]=[]
    for path,pin in protected_specs():
        row:Observation=observe(path,stage+'/'+path.name,failures);record=row['record']
        if record is not None and record['sha256']!=pin:
            error=RuntimeError('protected pin drift');failures.add(stage+'/'+path.name,error);row={'path':str(path),'stage':stage,'record':None,'error':ctl.failure_note(failures.events[-1])}
        result.append(row)
    return result


def equality(before: list[Observation], after: list[Observation]) -> bool|None:
    """参数：两批明确观察；返回完整时相等/不同，任何缺失则UNKNOWN。"""
    if len(before)!=len(after) or any(row['record'] is None for row in (*before,*after)):return None
    return [row['record'] for row in before]==[row['record'] for row in after]


def snapshot(path: Path, rows: list[Observation], failures: RunnerFailures, stage: str) -> Observation:
    """参数：独立control快照；返回真实封定或未知，绝不吞掉先前primary。"""
    try:
        record=ctl.seal_bytes(path,(json.dumps(rows,ensure_ascii=True,indent=2)+'\n').encode())
        return {'path':str(path),'stage':stage,'record':record,'error':None}
    except BaseException as error:
        start=len(failures.events);add_error(failures,stage,error)
        return {'path':str(path),'stage':stage,'record':None,'error':ctl.failure_note(failures.events[start])}


def audit_paths(root: Path) -> list[Path]:
    """参数：本次自有synthetic根；返回实际已枚举路径；枚举错误由入口记未知。"""
    return sorted(root.rglob('scenario-audit.json'))


def write_report(path: Path, report: Report) -> ctl.FileRecord:
    """参数：当下有限观察；返回实际seal成功记录；失败不伪造durable terminal。"""
    return ctl.seal_bytes(path,(json.dumps(report,ensure_ascii=True,indent=2)+'\n').encode())


def run(mode: str, label: str) -> int:
    """参数：新run有限名；返回成功0；任何失败完整尽力收尾后抛原primary载体。"""
    if mode not in ('working','final') or not label.startswith(mode+'-validation-') or not label.removeprefix(mode+'-validation-').isdigit():raise ValueError('finite run label')
    if mode=='final' and label!='final-validation-1':raise ValueError('one formal attempt')
    if sha256(GO.read_bytes()).hexdigest()!=GO_SHA:raise RuntimeError('M02 GO drift')
    out=ROOT/label;out.mkdir(mode=0o700);synthetic=out/'synthetic';synthetic.mkdir(mode=0o700)
    failures=RunnerFailures();commands:list[ctl.CommandRecord]=[];passed:int|None=None;controls:list[Observation]=[]
    sources=[SOURCE/name for name in NAMES]
    before=[observe(path,'source-before/'+path.name,failures) for path in sources];protected=protect('protected-before',failures)
    controls.append(snapshot(out/'sources-before.json',before,failures,'source-before-control'));controls.append(snapshot(out/'protected-before.json',protected,failures,'protected-before-control'))
    if not failures.events:
        try:
            config:ctl.ConfigRecord={'include':[os.path.relpath(path,out) for path in sources],'extraPaths':[str(SOURCE),'/Users/wsk/workspace/dayu-agent/.venv/lib/python3.11/site-packages'],'typeCheckingMode':'strict','pythonVersion':'3.11','pythonPlatform':'Darwin'}
            ctl.seal_record(out/'pyrightconfig.json',config);ctl.seal_bytes(out/'pytest.ini',b'[pytest]\n')
            env={'PATH':os.defpath,'LANG':'C','PYTHONDONTWRITEBYTECODE':'1','PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1','PYTHONPATH':str(SOURCE),'S0B_RUNNER_R3_CASE_ROOT':str(synthetic)}
            if 'HOME' in os.environ:env['HOME']=os.environ['HOME']
            jobs=[ctl.ToolCommand('strict',[ctl.NODE,ctl.PYRIGHT,'--project',str(out/'pyrightconfig.json'),'--pythonpath',ctl.PYTHON,'--outputjson']),ctl.ToolCommand('ruff',[ctl.RUFF,'check','--no-cache','--select','E9,F63,F7,F82',*[str(path) for path in sources]]),ctl.ToolCommand('focused',[ctl.PYTHON,'-B','-m','pytest','--noconftest','-c',str(out/'pytest.ini'),'-o','addopts=','-o','pythonpath=','--rootdir',str(SOURCE),'--basetemp',str(out/'pytest-owned'),'-v','-s',str(SOURCE/'test_runner_r3.py'),'--junitxml',str(out/'generated-pytest.xml')])]
            for job in jobs:
                failures.context=ctl.CommandContext(job.name,tuple(job.argv),str(ctl.W),None,None,'prepare-raw')
                command_record=ctl.execute(job,out,env);commands.append(command_record);failures.context=ctl.CommandContext(job.name,tuple(job.argv),command_record['cwd'],command_record['actual_PID'],command_record['wait_rc'],'wait')
                if command_record['wait_rc']!=0:raise RuntimeError(job.name+' nonzero')
                failures.phase('parse')
                if job.name=='strict':
                    summary=ctl.json_map(ctl.parse_map(out/'strict.stdout')['summary'])
                    if summary['filesAnalyzed']!=4 or summary['errorCount']!=0 or summary['warningCount']!=0:raise RuntimeError('actual strict4 required')
                elif job.name=='focused':
                    _,xml=ctl.stable_raw(out/'generated-pytest.xml');element=ET.fromstring(xml);suites=[element] if element.tag=='testsuite' else list(element);passed=sum(int(item.attrib['tests']) for item in suites)
                    if passed!=EXPECTED_TESTS or any(int(item.attrib[key])!=0 for item in suites for key in ('failures','errors','skipped')):raise RuntimeError('focused exact count required')
                    ctl.seal_bytes(out/'pytest-snapshot.xml',xml)
                failures.history.append(command_record);failures.context=None
        except BaseException as error:add_error(failures,'run-body',error)
    after=[observe(path,'source-after/'+path.name,failures) for path in sources];protected_after=protect('protected-after',failures)
    source_equal=equality(before,after);protected_equal=equality(protected,protected_after)
    if source_equal is False:failures.add('source-drift',RuntimeError('source actual facts drift'))
    if protected_equal is False:failures.add('protected-drift',RuntimeError('protected actual facts drift'))
    audit_complete=True;audits:list[Observation]=[]
    try:paths=audit_paths(synthetic)
    except BaseException as error:
        add_error(failures,'audit-enumerate',error);paths=[];audit_complete=False
    for path in paths:audits.append(observe(path,'audit-fact/'+path.name,failures))
    report:Report={'kind':'S0b-M02-runner-r3-observation','mode':mode,'failed':bool(failures.events),'focused_passed':passed,'commands':commands,'errors':[ctl.failure_note(x) for x in failures.events],'failed_context':failures.context.record() if failures.context is not None else None,'available_raw':failures.raw,'child_lifecycle':failures.child_lifecycle,'source_before':before,'source_after':after,'protected_before':protected,'protected_after':protected_after,'scenario_audits':audits,'control_snapshots':controls,'source_before_after_equal':source_equal,'protected_before_after_equal':protected_equal,'audit_enumeration_complete':audit_complete,'missing_observations_are_unknown':True,'report_seal_not_self_certified':True,'healthy_terminal_claimed_by_marker_alone':False,'GO_sha256':GO_SHA,'old_M01_closed':True,'old_product47_or_lifecycle8_rerun':False,'independent_review':'pending'}
    record:ctl.FileRecord|None=None;path=out/'terminal.json'
    try:record=write_report(path,report)
    except BaseException as error:add_error(failures,'terminal-write',error)
    if failures.events:
        error=RunnerFailure(failures,record,path)
        raise error from (failures.original_carrier if failures.original_carrier is not None else failures.events[0].error)
    assert record is not None
    print('TERMINAL',mode,'passed',passed,'sha',record['sha256'],flush=True)
    return 0

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('mode label required')
    raise SystemExit(run(sys.argv[1],sys.argv[2]))
