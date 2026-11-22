"""M02直接runner.run入口反例；输入carrier为显式合成模型，不重跑closed M01或旧8。"""
from __future__ import annotations
from dataclasses import dataclass, field
import errno
import os
from pathlib import Path
import subprocess
from typing import Callable, Iterator
import xml.etree.ElementTree as ET
import pytest
from pytest import MonkeyPatch
import lifecycle_controller_r2 as ctl
import focused_runner_r4 as runner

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
    base=Path(os.environ['S0B_RUNNER_R4_CASE_ROOT']);case_sequence+=1;root=base/('entry-'+str(case_sequence));root.mkdir(mode=0o700)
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
    def paths(path: Path) -> runner.AuditEnumeration:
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


@dataclass
class Tree:
    """本次直接入口真实树；仅在受控工具阶段创建于自有synthetic。"""
    root: Path|None=None
    denied: Path|None=None
    mid: Path|None=None
    good: Path|None=None
    broken: Path|None=None


def tree_setup(state: Entry, monkeypatch: MonkeyPatch) -> Tree:
    """参数：现有run-entry场景；返回真实nestedtree路径，不替换整个枚举函数。"""
    tree=Tree();execute=ctl.execute
    def create(command: ctl.ToolCommand, out: Path, env: dict[str,str]) -> ctl.CommandRecord:
        """参数：实际入口拟命令；先创建真实本root审计分支再委托原模型工具。"""
        if tree.root is None:
            base=out/'synthetic';tree.root=base;tree.denied=base/'b-denied';tree.mid=base/'m-mid';tree.good=base/'z-good'/'nested';tree.broken=base/'broken'
            for directory in (tree.denied,tree.mid/'first',tree.mid/'second',tree.good):
                directory.mkdir(mode=0o700,parents=True);ctl.seal_bytes(directory/'scenario-audit.json',b'{"new_owned_tree":true}\n')
            ctl.seal_bytes(tree.broken,b'ordinary owned file\n')
        return execute(command,out,env)
    monkeypatch.setattr(ctl,'execute',create)
    return tree


class ScanProxy:
    """围住真实scandir iterator的定点底层故障；不替代遍历或whole audit_paths。"""
    def __init__(self, iterator: Iterator[os.DirEntry[str]], closer: Callable[[],None], error: BaseException|None=None, after: int|None=None, close_error: BaseException|None=None) -> None:
        """参数：实际iterator/close；原next及close照常调用，有限点抛指定原对象。"""
        self.iterator=iterator;self.closer=closer;self.error=error;self.after=after;self.close_error=close_error;self.count=0
    def __iter__(self) -> Iterator[os.DirEntry[str]]:
        """参数：无；返回同一iterator代理。"""
        return self
    def __next__(self) -> os.DirEntry[str]:
        """参数：无；先定点错误否则真实next，不悄悄EOF。"""
        if self.after is not None and self.count==self.after and self.error is not None:raise self.error
        item=next(self.iterator);self.count+=1;return item
    def close(self) -> None:
        """参数：无；真实close且可追加真实次错模型，调用方不得重试。"""
        self.closer()
        if self.close_error is not None:raise self.close_error

@pytest.mark.parametrize('unknown',[False,True])
def test_bottom_scandir_eacces_is_not_silent_complete(monkeypatch: MonkeyPatch, unknown: bool) -> None:
    """参数：真实目录scandir EACCES有/无原UNKNOWN；返回partial sibling及terminal保首错。"""
    state=setup(monkeypatch,carrier_kind='UNKNOWN' if unknown else 'none');tree=tree_setup(state,monkeypatch);original_scan=os.scandir;failure=PermissionError(errno.EACCES,'bottom scandir denied')
    def scan(fd: int) -> ScanProxy:
        """参数：实际owned fd；仅已知denied目录的底层scandir抛原权限错。"""
        if tree.denied is not None and os.fstat(fd).st_ino==tree.denied.stat().st_ino:raise failure
        iterator=original_scan(fd);return ScanProxy(iterator,iterator.close)
    monkeypatch.setattr(runner.os,'scandir',scan)
    error=enter(state);assert error.report_available and state.reports[-1]['audit_enumeration_complete'] is False
    assert tree.good is not None and str(tree.good/'scenario-audit.json') in state.reports[-1]['audit_partial_paths']
    note=next(row for row in state.reports[-1]['audit_enumeration_issues'] if row['stage']=='scandir-open');assert note['path']==str(tree.denied) and note['error']['errno']==errno.EACCES
    if unknown:
        assert state.carrier is not None and error.primary.error is state.carrier.primary.error and error.child_lifecycle is state.carrier.child_lifecycle
        assert error.secondary[-1].error is failure
    else:assert error.primary.error is failure and error.context is None
    assert_later_attempts(state)


def test_mid_iterator_error_keeps_partial_children_and_accessible_sibling(monkeypatch: MonkeyPatch) -> None:
    """参数：真实scandir next中断；返回已见分支和其他siblings，缺观察必须false。"""
    state=setup(monkeypatch,carrier_kind='none');tree=tree_setup(state,monkeypatch);original_scan=os.scandir;failure=OSError(errno.EIO,'mid iteration')
    def scan(fd: int) -> ScanProxy:
        """参数：实际fd；mid真实iterator在一条entry之后故障，不把错误改StopIteration。"""
        iterator=original_scan(fd);target=tree.mid is not None and os.fstat(fd).st_ino==tree.mid.stat().st_ino
        return ScanProxy(iterator,iterator.close,failure if target else None,1 if target else None)
    monkeypatch.setattr(runner.os,'scandir',scan);error=enter(state);report=state.reports[-1]
    assert error.primary.error is failure and report['audit_enumeration_complete'] is False and tree.mid is not None and tree.good is not None
    assert sum(Path(path).is_relative_to(tree.mid) for path in report['audit_partial_paths'])==1
    assert str(tree.good/'scenario-audit.json') in report['audit_partial_paths'] and report['audit_enumeration_issues'][0]['stage']=='scandir-next';assert_later_attempts(state)


def test_per_entry_stat_failure_does_not_skip_other_entries(monkeypatch: MonkeyPatch) -> None:
    """参数：真实entry nofollow stat故障；返回原错及可访问audit，终态仍尝试。"""
    state=setup(monkeypatch,carrier_kind='none');tree=tree_setup(state,monkeypatch);original_stat=os.stat;failure=OSError(errno.EIO,'entry stat')
    def entry_stat(path: str|Path, *, dir_fd: int|None=None, follow_symlinks: bool=True) -> os.stat_result:
        """参数：实际stat边界；仅本synthetic/broken的相对stat抛原错。"""
        if path=='broken' and dir_fd is not None and tree.root is not None and os.fstat(dir_fd).st_ino==original_stat(tree.root).st_ino:raise failure
        return original_stat(path,dir_fd=dir_fd,follow_symlinks=follow_symlinks)
    monkeypatch.setattr(runner.os,'stat',entry_stat);error=enter(state)
    assert error.primary.error is failure and state.reports[-1]['audit_enumeration_complete'] is False and tree.good is not None
    assert str(tree.good/'scenario-audit.json') in state.reports[-1]['audit_partial_paths'] and state.reports[-1]['audit_enumeration_issues'][0]['path']==str(tree.broken);assert_later_attempts(state)


def test_valid_real_nested_tree_is_fully_observed(monkeypatch: MonkeyPatch) -> None:
    """参数：合法nested真实树；返回完整五个audit，不能仅以空集宣称complete。"""
    state=setup(monkeypatch,carrier_kind='none');tree_setup(state,monkeypatch)
    assert runner.run('working','working-validation-1')==0
    report=state.reports[-1];assert report['audit_enumeration_complete'] is True and report['audit_enumeration_issues']==[] and len(report['scenario_audits'])==5;assert_later_attempts(state)


def test_symlink_boundary_is_not_followed_or_reported_complete(monkeypatch: MonkeyPatch) -> None:
    """参数：同newroot外于synthetic的目标与link；返回拒绝并继续good，不扫描目标。"""
    state=setup(monkeypatch,carrier_kind='none');tree=tree_setup(state,monkeypatch);execute=ctl.execute;external=state.root/'outside-synthetic';external.mkdir(mode=0o700);ctl.seal_bytes(external/'scenario-audit.json',b'outside must not be read\n');visited:list[int]=[];original_scan=os.scandir
    def create_link(command: ctl.ToolCommand, out: Path, env: dict[str,str]) -> ctl.CommandRecord:
        """参数：实际入口拟命令；首次创建仅测试所有的symlink边界。"""
        result=execute(command,out,env)
        if command.name=='strict':(out/'synthetic'/'link-out').symlink_to(external,target_is_directory=True)
        return result
    def scan(fd: int) -> ScanProxy:
        """参数：实际owned fd；记录真正访问inode，不扫外部。"""
        visited.append(os.fstat(fd).st_ino);iterator=original_scan(fd);return ScanProxy(iterator,iterator.close)
    monkeypatch.setattr(ctl,'execute',create_link);monkeypatch.setattr(runner.os,'scandir',scan);error=enter(state)
    assert error.report_available and state.reports[-1]['audit_enumeration_complete'] is False
    assert external.stat().st_ino not in visited and not any(Path(path).is_relative_to(external) for path in state.reports[-1]['audit_partial_paths'])
    assert any(note['stage']=='symlink-boundary' for note in state.reports[-1]['audit_enumeration_issues']) and tree.good is not None and str(tree.good/'scenario-audit.json') in state.reports[-1]['audit_partial_paths'];assert_later_attempts(state)


def test_iterator_and_owned_fd_close_errors_are_both_secondary(monkeypatch: MonkeyPatch) -> None:
    """参数：真实iterator close后错及父ownedFD close后错；原UNKNOWN保留且两个各试一次。"""
    state=setup(monkeypatch);tree=tree_setup(state,monkeypatch);original_scan=os.scandir;original_close=os.close;iterator_error=OSError(errno.EIO,'iterator close');fd_error=OSError(errno.ENOSPC,'owned fd close');closed:list[str]=[]
    def scan(fd: int) -> ScanProxy:
        """参数：实际iterator；仅synthetic根close注错，其他访问照常。"""
        iterator=original_scan(fd);target=tree.root is not None and os.fstat(fd).st_ino==tree.root.stat().st_ino
        return ScanProxy(iterator,iterator.close,close_error=iterator_error if target else None)
    def close(fd: int) -> None:
        """参数：本ownedFD；真实close后故障，不让调用方盲重试整数。"""
        target=state.collecting and tree.root is not None and os.fstat(fd).st_ino==tree.root.stat().st_ino;original_close(fd)
        if target:closed.append('directory-close');raise fd_error
    monkeypatch.setattr(runner.os,'scandir',scan);monkeypatch.setattr(runner.os,'close',close);error=enter(state)
    assert state.carrier is not None and error.primary.error is state.carrier.primary.error
    assert [event.error for event in error.secondary[-2:]]==[iterator_error,fd_error] and closed==['directory-close']
    assert [note['stage'] for note in state.reports[-1]['audit_enumeration_issues']]==['iterator-close','directory-close'] and state.reports[-1]['audit_enumeration_complete'] is False;assert_later_attempts(state)


def test_actual_synthetic_root_open_error_is_explicit_unknown(monkeypatch: MonkeyPatch) -> None:
    """参数：真实synthetic目录open EACCES；返回不完整而非健康空集，report照常尝试。"""
    state=setup(monkeypatch,carrier_kind='none');tree_setup(state,monkeypatch);original_open=os.open;failure=PermissionError(errno.EACCES,'synthetic root open')
    def opened(path: str|Path, flags: int, mode: int=0o777, *, dir_fd: int|None=None) -> int:
        """参数：真实相对open；仅synthetic目录open失败，无权限改动。"""
        if path=='synthetic' and dir_fd is not None:raise failure
        return original_open(path,flags,mode,dir_fd=dir_fd)
    monkeypatch.setattr(runner.os,'open',opened);error=enter(state)
    assert error.primary.error is failure and error.report_available and state.reports[-1]['audit_enumeration_complete'] is False and state.reports[-1]['audit_partial_paths']==[]
    assert state.reports[-1]['audit_enumeration_issues'][0]['stage']=='directory-open';assert_later_attempts(state)
