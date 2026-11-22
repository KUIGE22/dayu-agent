"""M02直接runner.run入口反例；输入carrier为显式合成模型，不重跑closed M01或旧8。"""
from __future__ import annotations
from dataclasses import dataclass, field
import errno
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
import pytest
from pytest import MonkeyPatch
import lifecycle_controller_r2 as ctl
import focused_runner_r3 as runner

case_sequence=0

@dataclass
class Entry:
    """一个真实新root内的入口场景；工具阶段可控注入，不冒称实际child。"""
    root: Path
    carrier: ctl.EvidenceFailure|None
    source_paths: list[Path]
    protected_paths: list[Path]
    faults: set[str]=field(default_factory=set[str])
    attempts: list[str]=field(default_factory=list[str])
    reports: list[runner.Report]=field(default_factory=list[runner.Report])
    counts: dict[Path,int]=field(default_factory=dict[Path,int])
    collecting: bool=False
    audit: Path|None=None
    io: dict[str,OSError]=field(default_factory=dict[str,OSError])


def setup(monkeypatch: MonkeyPatch, *, carrier_kind: str='UNKNOWN') -> Entry:
    """参数：本case受控carrier类别；返回真实文件/spy，所有故障都穿过run入口。"""
    global case_sequence
    base=Path(os.environ['S0B_RUNNER_R3_CASE_ROOT']);case_sequence+=1;root=base/('entry-'+str(case_sequence));root.mkdir(mode=0o700)
    protected:list[Path]=[]
    for index in range(2):
        path=root/('protected-'+str(index));ctl.seal_bytes(path,b'protected synthetic\n');protected.append(path)
    primary=OSError(errno.EINTR,'original unit-controlled wait');context=ctl.CommandContext('original-unit',('unit-command','not-launched'),str(root),64001,None,'wait')
    raw_paths=[str(root/'unsealed.stdout'),str(root/'unsealed.stderr')]
    life:ctl.ChildLifecycle={'successful_Popen_returned':True,'actual_PID':64001,'terminal_state':'UNKNOWN' if carrier_kind!='KNOWN' else 'KNOWN','actual_wait_rc':None if carrier_kind!='KNOWN' else 0,'bounded_harvest_attempted':True,'raw_paths':raw_paths,'unsealed_raw_paths':raw_paths if carrier_kind!='KNOWN' else [],'parent_owned_close_attempted_independently':True}
    raw:list[ctl.FileRecord]=[]
    if carrier_kind=='KNOWN':
        for suffix in ('stdout','stderr'):raw.append(ctl.seal_bytes(root/('unit-sealed-'+suffix),b'unit value; not a process stream\n'))
    events=[ctl.FailureEvent('wait',primary)]
    if carrier_kind!='KNOWN':events.append(ctl.FailureEvent('harvest-wait',subprocess.TimeoutExpired(['unit-command'],1)))
    carrier=None if carrier_kind=='none' else ctl.EvidenceFailure(events,context,raw=raw,child_lifecycle=life)
    state=Entry(root,carrier,[runner.SOURCE/name for name in runner.NAMES],protected)
    state.io={key:OSError(errno.EIO if key!='terminal' else errno.ENOSPC,key+' IO failure') for key in ('source','protected','audit','terminal','enumerate','before')}
    real_fact,real_report,real_paths=ctl.fact,runner.write_report,runner.audit_paths
    pins=[(path,real_fact(path)['sha256']) for path in protected]
    def specs() -> list[tuple[Path,str]]:
        """参数：无；返回本case封定的合成保护项，旧产品源不写不跑。"""
        return pins
    def fact(path: Path) -> ctl.FileRecord:
        """参数：实际收集路径；真实其余IO，命中阶段抛精确原异常。"""
        if path in state.source_paths or path in state.protected_paths:
            state.counts[path]=state.counts.get(path,0)+1
            after=state.counts[path]>=2
            phase=('source' if path in state.source_paths else 'protected')+('-after' if after else '-before')
            state.attempts.append(phase+'/'+path.name)
            if after and path==state.source_paths[0]:state.collecting=True
            key='source' if path==state.source_paths[0] and after else ('protected' if path==state.protected_paths[0] and after else 'before' if path==state.source_paths[0] and not after else '')
            if key and key in state.faults:raise state.io[key]
        if state.collecting and path.name=='scenario-audit.json':
            state.attempts.append('audit-fact')
            if 'audit' in state.faults:raise state.io['audit']
        return real_fact(path)
    def paths(path: Path) -> list[Path]:
        """参数：本case synthetic；枚举故障不取消终态尝试。"""
        state.attempts.append('audit-enumerate')
        if 'enumerate' in state.faults:raise state.io['enumerate']
        return real_paths(path)
    def report(path: Path, value: runner.Report) -> ctl.FileRecord:
        """参数：完整入口最终观察；保提交快照并可抛terminal IO原错。"""
        state.attempts.append('terminal-write');state.reports.append(value)
        if 'terminal' in state.faults:raise state.io['terminal']
        return real_report(path,value)
    def execute(command: ctl.ToolCommand, out: Path, env: dict[str,str]) -> ctl.CommandRecord:
        """参数：真实入口拟工具；仅此单测受控模型，绝不运行嵌套Node/pytest。"""
        state.attempts.append('execute/'+command.name)
        if state.audit is None:
            case=out/'synthetic'/'audit-case';case.mkdir(mode=0o700);state.audit=case/'scenario-audit.json';ctl.seal_bytes(state.audit,b'{"unit_controlled_input":true}\n')
        if state.carrier is not None:raise state.carrier
        if command.name=='strict':payload=b'{"summary":{"filesAnalyzed":4,"errorCount":0,"warningCount":0}}\n'
        else:payload=b'unit controlled tool; no process launched\n'
        stdout=ctl.seal_bytes(out/(command.name+'.stdout'),payload);stderr=ctl.seal_bytes(out/(command.name+'.stderr'),b'')
        if command.name=='focused':
            element=ET.Element('testsuite',{'tests':str(runner.EXPECTED_TESTS),'failures':'0','errors':'0','skipped':'0'});ctl.seal_bytes(out/'generated-pytest.xml',ET.tostring(element))
        return {'name':command.name,'actual_argv':command.argv,'cwd':str(ctl.W),'actual_PID':65001,'wait_rc':0,'env_whitelist':env,'stdout':stdout,'stderr':stderr,'raw_fsync_closed_before_parse':True}
    monkeypatch.setattr(runner,'ROOT',root);monkeypatch.setattr(runner,'protected_specs',specs);monkeypatch.setattr(ctl,'fact',fact);monkeypatch.setattr(runner,'audit_paths',paths);monkeypatch.setattr(runner,'write_report',report);monkeypatch.setattr(ctl,'execute',execute)
    return state


def enter(state: Entry) -> runner.RunnerFailure:
    """参数：入口场景；返回原run实际抛出的载体，不直接调用Failures类代替。"""
    with pytest.raises(runner.RunnerFailure) as caught:runner.run('working','working-validation-1')
    return caught.value


def assert_later_attempts(state: Entry) -> None:
    """参数：实际spy；每个独立source/protected和terminal均须已经尝试。"""
    assert all('source-after/'+path.name in state.attempts for path in state.source_paths)
    assert all('protected-after/'+path.name in state.attempts for path in state.protected_paths)
    assert 'audit-enumerate' in state.attempts and state.attempts[-1]=='terminal-write'

@pytest.mark.parametrize('fault',['source','protected','audit','terminal'])
def test_unknown_carrier_survives_direct_entry_cleanup_fault(monkeypatch: MonkeyPatch, fault: str) -> None:
    """参数：原UNKNOWN及单个后继IO错；返回原对象/context/raw/lifecycle及剩余尝试都在。"""
    state=setup(monkeypatch);state.faults={fault};error=enter(state);original=state.carrier;assert original is not None
    assert error.original_carrier is original and error.primary.error is original.primary.error and error.__cause__ is original
    assert error.context is original.context and error.child_lifecycle is original.child_lifecycle and error.raw==original.raw
    assert error.secondary[0].error is original.secondary[0].error and error.secondary[-1].error is state.io[fault]
    assert error.child_lifecycle is not None and error.child_lifecycle['terminal_state']=='UNKNOWN'
    assert_later_attempts(state)
    if fault=='terminal':assert not error.report_available and error.report_record is None and not(state.root/'working-validation-1/terminal.json').exists()
    else:
        assert error.report_available and state.reports[-1]['failed'] is True
        if fault=='source':assert state.reports[-1]['source_before_after_equal'] is None
        if fault=='protected':assert state.reports[-1]['protected_before_after_equal'] is None
        if fault=='audit':assert state.reports[-1]['scenario_audits'][0]['record'] is None


def test_combined_faults_preserve_order_and_all_attempts(monkeypatch: MonkeyPatch) -> None:
    """参数：四种连续后继故障；返回EINTR/timeout/source/protected/audit/report原对象顺序。"""
    state=setup(monkeypatch);state.faults={'source','protected','audit','terminal'};error=enter(state);original=state.carrier;assert original is not None
    assert [item.error for item in error.secondary]==[original.secondary[0].error,state.io['source'],state.io['protected'],state.io['audit'],state.io['terminal']]
    assert error.primary.error is original.primary.error and error.original_carrier is original and not error.report_available;assert_later_attempts(state)

@pytest.mark.parametrize('fault',['source','protected','audit','terminal'])
def test_first_cleanup_io_is_primary_without_old_success_context(monkeypatch: MonkeyPatch, fault: str) -> None:
    """参数：工具全成功后首次收尾故障；返回实际IO primary、ctx空，不借上条成功PID。"""
    state=setup(monkeypatch,carrier_kind='none');state.faults={fault};error=enter(state)
    assert error.primary.error is state.io[fault] and error.context is None and error.child_lifecycle is None
    assert state.reports[-1]['healthy_terminal_claimed_by_marker_alone'] is False
    assert_later_attempts(state)
    if fault=='terminal':assert not error.report_available and state.reports[-1]['failed'] is False


def test_audit_enumeration_unknown_still_attempts_terminal(monkeypatch: MonkeyPatch) -> None:
    """参数：原UNKNOWN加audit枚举错；返回完整性未知，不能以空列表假装完整。"""
    state=setup(monkeypatch);state.faults={'enumerate'};error=enter(state)
    assert error.secondary[-1].error is state.io['enumerate'] and state.reports[-1]['audit_enumeration_complete'] is False and error.report_available;assert_later_attempts(state)


def test_direct_entry_success_retains_observed_report_contract(monkeypatch: MonkeyPatch) -> None:
    """参数：入口受控工具都成功；返回0只发生于实际write_report成功且观察完整。"""
    state=setup(monkeypatch,carrier_kind='none');assert runner.run('working','working-validation-1')==0
    report=state.reports[-1];assert report['failed'] is False and report['source_before_after_equal'] is True and report['protected_before_after_equal'] is True and report['focused_passed']==runner.EXPECTED_TESTS
    assert_later_attempts(state)


def test_initial_source_failure_still_observes_remaining_and_reports(monkeypatch: MonkeyPatch) -> None:
    """参数：启动工具前source读错；返回原IO primary，后继source/protected/report仍尝试。"""
    state=setup(monkeypatch,carrier_kind='none');state.faults={'before'};error=enter(state)
    assert error.primary.error is state.io['before'] and not any(value.startswith('execute/') for value in state.attempts)
    assert state.reports[-1]['source_before_after_equal'] is None and state.reports[-1]['focused_passed'] is None and error.report_available;assert_later_attempts(state)


def test_known_original_raw_is_not_lost_when_terminal_unavailable(monkeypatch: MonkeyPatch) -> None:
    """参数：原KNOWN carrier及两个已知raw引用；返回原raw对象与actualcontext保留，不能被report错替换。"""
    state=setup(monkeypatch,carrier_kind='KNOWN');state.faults={'terminal'};error=enter(state);original=state.carrier;assert original is not None
    assert error.raw==original.raw and all(a is b for a,b in zip(error.raw,original.raw,strict=True))
    assert error.context is original.context and error.child_lifecycle is original.child_lifecycle and error.original_carrier is original and not error.report_available
