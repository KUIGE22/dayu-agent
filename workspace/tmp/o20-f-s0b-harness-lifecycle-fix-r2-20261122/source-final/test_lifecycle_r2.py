"""独立有限生命周期反例；仅新root实际小child，不调用产品47。"""
from __future__ import annotations
import errno
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import TypedDict
import pytest
from pytest import MonkeyPatch
import lifecycle_controller_r2 as ctl

REAL_POPEN = subprocess.Popen
CHILD = Path(__file__).with_name("synthetic_child_r2.py")
ROOT = Path("/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122")

class Audit(TypedDict):
    """本controller返回时的原事实与测试后单独收割，不追认UNKNOWN为通过。"""
    scenario: str
    actual_pid: int|None
    actual_argv: list[str]
    cwd: str
    failed_context: ctl.ContextRecord|None
    primary: ctl.FailureNote | None
    secondary: list[ctl.FailureNote]
    lifecycle_at_controller_return: ctl.ChildLifecycle | None
    wait_calls_at_controller_return: list[float | None]
    seal_calls_while_unknown: list[str]
    parent_closer_attempts: list[str]
    later_test_cleanup_rc: int | None
    later_cleanup_does_not_reclassify_controller_unknown: bool

def case_dir(name: str) -> Path:
    """参数：当前测试名；返回仅新run下独有case目录；碰撞不清理/不接管。"""
    base = Path(os.environ['S0B_FIX_SYNTHETIC_ROOT']);assert base.is_relative_to(ROOT)
    path = base / re.sub('[^A-Za-z0-9_-]', '_', name);path.mkdir(mode=0o700)
    return path

def environment() -> dict[str, str]:
    """参数：无；返回最小实际child环境，不改HOME。"""
    env = {'PATH':os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANG':'C'}
    if 'HOME' in os.environ:env['HOME']=os.environ['HOME']
    return env

def command(case: Path, mode: str = 'short') -> ctl.ToolCommand:
    """参数：自有case/有限mode；返回真实argv，不替换cwd/PID为逻辑值。"""
    return ctl.ToolCommand('probe',[sys.executable,'-I','-B','-S',str(CHILD),mode,str(case/'release')])

def audit(case: Path, value: Audit) -> None:
    """参数：有限事实；返回首次0B→64后写的新authority；不补录历史。"""
    ctl.seal_bytes(case/'scenario-audit.json',(json.dumps(value,ensure_ascii=True,indent=2)+'\n').encode())

@pytest.mark.parametrize('first_kind',['oserror','interrupt'])
def test_wait_failure_then_same_child_harvest_stays_failed(monkeypatch: MonkeyPatch, first_kind: str) -> None:
    """参数：真实short child及首次wait异常；返回harvest0但原错不清除；无重启。"""
    case=case_dir("known_"+first_kind);primary: BaseException=OSError(errno.EINTR,'first wait') if first_kind=='oserror' else KeyboardInterrupt('first wait')
    calls:list[float|None]=[];children:list[subprocess.Popen[bytes]]=[]
    class FaultProcess(REAL_POPEN[bytes]):
        """仅测试侧覆盖wait；创建和后继收割都用真实原Popen。"""
        def wait(self, timeout: float|None=None) -> int:
            """参数：真实timeout；返回真实后继wait；第一次抛精确原对象。"""
            calls.append(timeout)
            if len(calls)==1:children.append(self);raise primary
            return super().wait(timeout=timeout)
    with monkeypatch.context() as patch:
        patch.setattr(ctl.subprocess,'Popen',FaultProcess)
        with pytest.raises(ctl.EvidenceFailure) as caught:ctl.execute(command(case),case,environment())
    error=caught.value;assert error.primary.error is primary and error.__cause__ is primary
    assert len(children)==1 and len(calls)==2 and calls[1]==ctl.HARVEST_SECONDS
    child=children[0];assert child.returncode==0 and error.context is not None and error.context.pid==child.pid and error.context.phase=='wait' and error.context.rc is None
    life=error.child_lifecycle;assert life is not None and life['terminal_state']=='KNOWN' and life['actual_wait_rc']==0 and life['actual_PID']==child.pid and life['unsealed_raw_paths']==[]
    assert len(error.raw)==2 and all(row['stat']['mode']&0o777==0o444 and row['stat']['flags']==64 for row in error.raw)
    assert (case/'probe.stdout').read_bytes()==b'synthetic-stdout-start\nsynthetic-stdout-end\n'
    assert not(case/'probe-result.json').exists()
    audit(case,{'scenario':first_kind,'actual_pid':child.pid,'actual_argv':command(case).argv,'cwd':str(ctl.W),'failed_context':error.context.record(),'primary':ctl.failure_note(error.primary),'secondary':[ctl.failure_note(x) for x in error.secondary],'lifecycle_at_controller_return':life,'wait_calls_at_controller_return':calls,'seal_calls_while_unknown':[],'parent_closer_attempts':[],'later_test_cleanup_rc':None,'later_cleanup_does_not_reclassify_controller_unknown':True})

@pytest.mark.parametrize('close_errors',[False,True])
def test_live_unknown_never_seals_and_closes_both_owned_fds(monkeypatch: MonkeyPatch, close_errors: bool) -> None:
    """参数：真实仍活child/close次错；返回UNKNOWN不封流、双close与首错身份；之后仅测试主动释放。"""
    case=case_dir("unknown_"+str(close_errors));primary=OSError(errno.EINTR,'first interrupted wait');children:list[subprocess.Popen[bytes]]=[];calls:list[float|None]=[]
    owned:dict[int,str]={};attempts:list[str]=[];seal_calls:list[str]=[];original_exclusive=ctl.exclusive;original_close=os.close
    class FaultProcess(REAL_POPEN[bytes]):
        """首wait异常而原child继续持有输出；不模拟OS退出。"""
        def wait(self, timeout: float|None=None) -> int:
            """参数：实际timeout；第一次抛原错，后继只委托原OS wait。"""
            calls.append(timeout)
            if len(calls)==1:children.append(self);raise primary
            return super().wait(timeout=timeout)
    def tracked_exclusive(path: Path) -> int:
        """参数：本case新raw；返回原真实FD，仅读记角色。"""
        fd=original_exclusive(path);owned[fd]=path.suffix;return fd
    def tracked_close(fd: int) -> None:
        """参数：owned FD；真实close后可注入次错，两个独立继续。"""
        original_close(fd)
        if fd in owned:
            attempts.append(owned[fd])
            if close_errors:raise OSError(errno.ENOSPC if owned[fd]=='.stdout' else errno.EBADF,'secondary close')
    def forbidden_chmod(fd: int, mode: int) -> None:
        """参数：任何封流请求；记录并拒绝，不允许用mode撤销child旧FD假设。"""
        seal_calls.append('fchmod');raise AssertionError('UNKNOWN fchmod')
    def forbidden_sync(fd: int) -> None:
        """参数：任何sync请求；UNKNOWN不得声称raw durable。"""
        seal_calls.append('fsync');raise AssertionError('UNKNOWN fsync')
    def forbidden_fact(path: Path) -> ctl.FileRecord:
        """参数：任何readback封流请求；UNKNOWN不得生成FileRecord。"""
        seal_calls.append('fact');raise AssertionError('UNKNOWN fact')
    cleanup_rc:int|None=None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(ctl.subprocess,'Popen',FaultProcess);patch.setattr(ctl,'exclusive',tracked_exclusive);patch.setattr(ctl.os,'close',tracked_close)
            patch.setattr(ctl.os,'fchmod',forbidden_chmod);patch.setattr(ctl.os,'fsync',forbidden_sync);patch.setattr(ctl,'fact',forbidden_fact)
            with pytest.raises(ctl.EvidenceFailure) as caught:ctl.execute(command(case,'hold'),case,environment())
        error=caught.value;assert error.primary.error is primary and children and children[0].poll() is None
        child=children[0];life=error.child_lifecycle
        assert life is not None and life['terminal_state']=='UNKNOWN' and life['actual_wait_rc'] is None and life['actual_PID']==child.pid
        assert len(calls)==2 and len(life['unsealed_raw_paths'])==2 and error.raw==[] and seal_calls==[]
        assert attempts==['.stdout','.stderr'] and all(stat.S_IMODE((case/('probe'+suffix)).stat().st_mode)==0o600 for suffix in attempts)
        assert isinstance(error.secondary[0].error,subprocess.TimeoutExpired)
        if close_errors:assert [row.stage for row in error.secondary]==['harvest-wait','stdout-close','stderr-close']
        for fd in owned:
            with pytest.raises(OSError) as closed:os.fstat(fd)
            assert closed.value.errno==errno.EBADF
        before_cleanup=list(calls)
    finally:
        if children:
            ctl.seal_bytes(case/'release',b'release\n');cleanup_rc=children[0].wait(timeout=6)
    assert cleanup_rc==0 and life['terminal_state']=='UNKNOWN'
    audit(case,{'scenario':'unknown-close-errors' if close_errors else 'unknown','actual_pid':child.pid,'actual_argv':command(case,'hold').argv,'cwd':str(ctl.W),'failed_context':error.context.record() if error.context is not None else None,'primary':ctl.failure_note(error.primary),'secondary':[ctl.failure_note(x) for x in error.secondary],'lifecycle_at_controller_return':life,'wait_calls_at_controller_return':before_cleanup,'seal_calls_while_unknown':seal_calls,'parent_closer_attempts':attempts,'later_test_cleanup_rc':cleanup_rc,'later_cleanup_does_not_reclassify_controller_unknown':True})


def test_success_is_real_terminal_with_actual_command_context() -> None:
    """参数：真实short child；返回旧success合同不变、raw先封再解释。"""
    case=case_dir("success");cmd=command(case);result=ctl.execute(cmd,case,environment())
    assert result['actual_PID']>0 and result['wait_rc']==0 and result['actual_argv']==cmd.argv and result['cwd']==str(ctl.W) and result['raw_fsync_closed_before_parse'] is True
    assert result['stdout']['stat']['flags']==result['stderr']['stat']['flags']==64 and result['stdout']['byte_count']>0
    audit(case,{'scenario':'success','actual_pid':result['actual_PID'],'actual_argv':result['actual_argv'],'cwd':result['cwd'],'failed_context':None,'primary':None,'secondary':[],'lifecycle_at_controller_return':None,'wait_calls_at_controller_return':[],'seal_calls_while_unknown':[],'parent_closer_attempts':[],'later_test_cleanup_rc':None,'later_cleanup_does_not_reclassify_controller_unknown':True})


def test_launch_failure_is_unconfirmed_and_unsealed(monkeypatch: MonkeyPatch) -> None:
    """参数：未成功返回Popen；返回无猜测PID/终态，raw均未封。"""
    case=case_dir('launch_failure');primary=OSError(errno.EAGAIN,'spawn failed')
    def launch_failure(argv: list[str], *, cwd: Path, env: dict[str,str], stdout: int, stderr: int, close_fds: bool) -> subprocess.Popen[bytes]:
        """参数：固定真实边界；抛已知launch原错，不造PID。"""
        raise primary
    monkeypatch.setattr(ctl.subprocess,'Popen',launch_failure)
    with pytest.raises(ctl.EvidenceFailure) as caught:ctl.execute(command(case),case,environment())
    error=caught.value;assert error.primary.error is primary and error.child_lifecycle is not None
    assert error.child_lifecycle['terminal_state']=='NO_SUCCESSFUL_POPEN' and error.child_lifecycle['actual_PID'] is None and error.raw==[]


def test_outer_failure_accumulator_keeps_lifecycle_and_first_context() -> None:
    """参数：显式已知primary/secondary载体；返回外层收据不丢actual命令/PID/unknown。"""
    first=OSError(errno.EIO,'primary');second=OSError(errno.ENOSPC,'secondary');context=ctl.CommandContext('current',('actual','argv'),str(ROOT),123,None,'wait')
    life:ctl.ChildLifecycle={'successful_Popen_returned':True,'actual_PID':123,'terminal_state':'UNKNOWN','actual_wait_rc':None,'bounded_harvest_attempted':True,'raw_paths':['one','two'],'unsealed_raw_paths':['one','two'],'parent_owned_close_attempted_independently':True}
    inner=ctl.EvidenceFailure([ctl.FailureEvent('wait',first),ctl.FailureEvent('harvest-wait',second)],context,child_lifecycle=life)
    outer=ctl.Failures();outer.add('wrapper',inner)
    with pytest.raises(ctl.EvidenceFailure) as caught:outer.finish()
    assert caught.value.primary.error is first and caught.value.secondary[0].error is second and caught.value.context==context and caught.value.child_lifecycle==life



def test_result_record_failure_after_real_wait_retains_current_context(monkeypatch: MonkeyPatch) -> None:
    """参数：真实已收割child后result-seal故障；返回原IO错、当前PIDrc/raw不被前一成功代替。"""
    case=case_dir('result_failure');primary=OSError(errno.EIO,'result record')
    def fail_record(path: Path, value: ctl.Evidence) -> None:
        """参数：结果原件；抛精确IO原错，旧raw不变。"""
        raise primary
    monkeypatch.setattr(ctl,'seal_record',fail_record)
    with pytest.raises(ctl.EvidenceFailure) as caught:ctl.execute(command(case),case,environment())
    error=caught.value;assert error.primary.error is primary and error.primary.stage=='result-seal' and error.context is not None
    assert error.context.phase=='result-seal' and error.context.pid is not None and error.context.rc==0 and error.child_lifecycle is not None
    assert error.child_lifecycle['terminal_state']=='KNOWN' and error.child_lifecycle['actual_PID']==error.context.pid and len(error.raw)==2
    audit(case,{'scenario':'result-seal-failure','actual_pid':error.context.pid,'actual_argv':list(error.context.argv),'cwd':error.context.cwd,'failed_context':error.context.record(),'primary':ctl.failure_note(error.primary),'secondary':[ctl.failure_note(x) for x in error.secondary],'lifecycle_at_controller_return':error.child_lifecycle,'wait_calls_at_controller_return':[],'seal_calls_while_unknown':[],'parent_closer_attempts':[],'later_test_cleanup_rc':None,'later_cleanup_does_not_reclassify_controller_unknown':True})

