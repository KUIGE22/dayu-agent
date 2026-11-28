"""仅验证新证据工具的首错/清理/原始字节；不运行codec的444或任何真实服务。"""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import sys

import pytest
import validation_harness_r4 as h


def test_real_tiny_child_exact_binary_and_identity(tmp_path: Path) -> None:
    """参数为私有夹具；返回空；真实tiny child终态及二进制raw必须完整且闭盘后再取事实。"""
    raw = b'\x00\xffhello\n'
    command = h.ToolCommand('tiny', [sys.executable, '-I', '-S', '-B', '-c',
        "import os;os.write(1,b'\\x00\\xffhello\\n');os.write(2,b'\\xfeerr')"])
    record = h.execute(command, tmp_path, {'PATH': '/usr/bin:/bin'})
    assert record['actual_PID'] > 0 and record['wait_rc'] == 0
    assert (tmp_path/'tiny.stdout').read_bytes() == raw
    assert (tmp_path/'tiny.stderr').read_bytes() == b'\xfeerr'
    assert record['stdout'] == h.fact(tmp_path/'tiny.stdout')
    assert record['raw_fsync_closed_before_parse']
    assert h.stable_raw(tmp_path/'tiny.stdout')[1] == raw


@pytest.mark.parametrize('wait_error', [False, True])
def test_sync_and_all_close_errors_preserve_primary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wait_error: bool) -> None:
    """参数为私有夹具/替身/未知wait标记；返回空；EIO主错与ENOSPC/EBADF清理有序且两FD都尝试。"""
    original_close = os.close; original_sync = os.fsync; original_exclusive = h.exclusive
    owned: dict[int, str] = {}; closed: list[str] = []
    primary = OSError(errno.EIO, 'wait' if wait_error else 'sync')
    first = OSError(errno.ENOSPC, 'stdout close'); second = OSError(errno.EBADF, 'stderr close')
    class Child:
        """固定合成进程；不调用外部命令。"""
        pid = 7123
        def wait(self) -> int:
            """无参数；返回已知0或抛原wait异常；不伪造未知终态。"""
            if wait_error: raise primary
            return 0
    def launch(argv: list[str], cwd: Path, env: dict[str, str], stdout: int, stderr: int, close_fds: bool) -> Child:
        """参数为真实启动形状；写合成raw返回替身；写错误透传。"""
        assert argv and cwd and env and close_fds
        os.write(stdout, b'\x00\xffraw');os.write(stderr,b'\xfeerr')
        return Child()
    def create(path: Path) -> int:
        """参数为新raw路径；返回真实FD并登记suffix；创建错透传。"""
        fd = original_exclusive(path);owned[fd] = path.suffix;return fd
    def sync(fd: int) -> None:
        """参数为FD；只注入stdout同步错；其余真实同步异常透传。"""
        if owned.get(fd) == '.stdout' and not wait_error: raise primary
        original_sync(fd)
    def close(fd: int) -> None:
        """参数为FD；真实关闭后分别抛错；确保测试不泄漏FD。"""
        suffix = owned.pop(fd, None);original_close(fd)
        if suffix:
            closed.append(suffix)
            raise first if suffix == '.stdout' else second
    monkeypatch.setattr(h, 'exclusive', create);monkeypatch.setattr(h.subprocess, 'Popen', launch)
    monkeypatch.setattr(h.os, 'fsync', sync);monkeypatch.setattr(h.os, 'close', close)
    with pytest.raises(h.EvidenceFailure) as caught:
        h.execute(h.ToolCommand('fake',['synthetic']),tmp_path,{'PATH':'/usr/bin'})
    error = caught.value
    assert error.primary.error is primary
    assert error.context is not None and error.context.argv == ('synthetic',)
    assert error.context.phase == ('wait' if wait_error else 'raw-sync')
    assert [e.error for e in error.secondary] == [first, second]
    assert closed == ['.stdout','.stderr'] and not owned
    assert error.context is not None and error.context.pid == 7123 and error.context.rc == (None if wait_error else 0)
    assert (tmp_path/'fake.stdout').read_bytes() == b'\x00\xffraw'
    assert len(error.raw) == 2


@pytest.mark.parametrize('helper', ['exclusive','seal','read','parent'])
def test_helper_primary_and_close_secondary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, helper: str) -> None:
    """参数为辅助路径；返回空；准备/正文/读取/父屏障首错不被close覆盖。"""
    path = tmp_path/'raw';path.write_bytes(b'x')
    original_close = os.close
    primary = OSError(errno.EIO,'first');secondary = OSError(errno.EBADF,'close')
    closed: list[int] = []
    def close(fd: int) -> None:
        """参数为FD；真实关闭后记错；不泄漏测试FD。"""
        original_close(fd);closed.append(fd);raise secondary
    def fail_sync(fd: int) -> None:
        """参数为FD；抛确切首错；无成功返回。"""
        assert fd >= 0;raise primary
    def fail_stat(fd: int) -> os.stat_result:
        """参数为FD；抛准备首错；无stat成功值。"""
        assert fd >= 0;raise primary
    def fail_read(fd: int, size: int) -> bytes:
        """参数为FD/长度；抛读取首错；无bytes成功值。"""
        assert fd >= 0 and size > 0;raise primary
    monkeypatch.setattr(h.os,'close',close)
    with pytest.raises(h.EvidenceFailure) as caught:
        if helper == 'exclusive':
            monkeypatch.setattr(h.os,'fstat',fail_stat);h.exclusive(tmp_path/'new')
        elif helper == 'seal':
            monkeypatch.setattr(h.os,'fsync',fail_sync);h.seal_bytes(tmp_path/'new',b'\x00\xff')
        elif helper == 'read':
            monkeypatch.setattr(h.os,'read',fail_read);h.stable_raw(path)
        else:
            monkeypatch.setattr(h.os,'fsync',fail_sync);h.sync_parent(path)
    assert caught.value.primary.error is primary
    assert secondary in [e.error for e in caught.value.secondary] and closed


def test_close_only_primary_and_empty_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为私有夹具；返回空；无较早错误时close即primary，空错误载体拒绝。"""
    original = os.close;primary = OSError(errno.ENOSPC,'only')
    def close(fd: int) -> None:
        """参数为FD；真实关闭后抛错；不留FD。"""
        original(fd);raise primary
    monkeypatch.setattr(h.os,'close',close)
    with pytest.raises(h.EvidenceFailure) as caught: h.sync_parent(tmp_path/'x')
    assert caught.value.primary.error is primary and not caught.value.secondary
    with pytest.raises(ValueError): h.EvidenceFailure([])


def sample(path: Path) -> h.FileRecord:
    """参数为合成路径；返回有限精确元数据，不充当真实来源/IO事实。"""
    return {'path':str(path),'byte_count':1,'sha256':'00'*32,'stat':{'dev':1,'ino':1,'uid':501,'gid':20,
        'mode':0o100444,'nlink':1,'size':1,'mtime_ns':1<<63,'ctime_ns':1<<63,'flags':64}}


@pytest.mark.parametrize('case',['ok','rc','body-cleanup','unknown'])
def test_run_terminal_failures_do_not_mask_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """参数为运行反例；返回空；只mock命令，不跑444，所有终态步骤仍独立尝试。"""
    monkeypatch.setattr(h,'WORK',tmp_path);monkeypatch.setattr(h,'W',tmp_path)
    primary = OSError(errno.EIO,'body');seal_error = OSError(errno.ENOSPC,'terminal');fact_error = OSError(errno.EBADF,'fact')
    calls: list[str] = [];step = 0
    def fact(path: Path) -> h.FileRecord:
        """参数为路径；返回有限替身，body后注入fact错误；不触真实源。"""
        if step and case == 'body-cleanup': raise fact_error
        return sample(path)
    def seal(path: Path, value: h.Evidence) -> None:
        """参数为有限证据；记录所有终态尝试，指定commands失败；无旧件写入。"""
        assert value is not None;calls.append(path.name)
        if path.name in ('commands.json','source-after.json','terminal.json') and case == 'body-cleanup': raise seal_error
    def execute(command: h.ToolCommand, out: Path, env: dict[str,str]) -> h.CommandRecord:
        """参数为工具命令；返回替身或原body错误；绝不启动444。"""
        nonlocal step
        step += 1
        if case == 'body-cleanup': raise primary
        if case == 'unknown': raise h.EvidenceFailure([h.FailureEvent('wait',primary)], h.CommandContext(command.name,tuple(command.argv),str(out),91,None,'wait'))
        return {'name':command.name,'actual_argv':command.argv,'cwd':str(out),'actual_PID':91,
            'wait_rc':1 if case=='rc' else 0,'env_whitelist':env,'stdout':sample(out/'o'),
            'stderr':sample(out/'e'),'raw_fsync_closed_before_parse':True}
    def semantics(name: str, out: Path) -> None:
        """参数为工具名/输出；仅合成调度测试跳过工具解析；无产品资格。"""
        assert name and out
    monkeypatch.setattr(h,'fact',fact);monkeypatch.setattr(h,'seal_record',seal)
    monkeypatch.setattr(h,'execute',execute);monkeypatch.setattr(h,'validate_semantics',semantics)
    if case in ('body-cleanup','unknown'):
        with pytest.raises(h.EvidenceFailure) as caught: h.run('working','working-validation-1')
        assert caught.value.primary.error is primary
        if case == 'body-cleanup':
            assert [e.error for e in caught.value.secondary] == [seal_error,fact_error,fact_error,fact_error,fact_error,seal_error,seal_error]
        else: assert caught.value.context is not None and caught.value.context.pid == 91 and caught.value.context.rc is None
        assert step == 1
    else:
        assert h.run('working','working-validation-1') == (1 if case == 'rc' else 0)
        assert step == (1 if case == 'rc' else 4)
    assert calls[-3:] == ['commands.json','source-after.json','terminal.json']


@pytest.mark.parametrize('args',[('bad','x'),('final','final-validation-2')])
def test_bad_run_names(args: tuple[str,str]) -> None:
    """参数为坏模式/名字；返回空；创建任何目录前拒绝。"""
    with pytest.raises(ValueError): h.run(*args)


def test_json_and_semantic_guards(tmp_path: Path) -> None:
    """参数为合成原件；返回空；实际解析/strict/JUnit/coverage形状门独立覆盖。"""
    with pytest.raises(ValueError): h.json_map([])
    (tmp_path/'pyright.stdout').write_text('{"summary":{"filesAnalyzed":4,"errorCount":0,"warningCount":0}}')
    h.validate_semantics('pyright',tmp_path)
    (tmp_path/'pyright.stdout').write_text('{"summary":{"filesAnalyzed":2,"errorCount":0,"warningCount":0}}')
    with pytest.raises(ValueError): h.validate_semantics('pyright',tmp_path)
    for xml in ['<testsuite tests="1" failures="0" errors="0" skipped="0"/>','<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"/></testsuites>']:
        (tmp_path/'pytest.xml').write_text(xml);h.validate_semantics('pytest',tmp_path)
    (tmp_path/'pytest.xml').write_text('<testsuite tests="0" failures="0" errors="0" skipped="0"/>')
    with pytest.raises(ValueError): h.validate_semantics('pytest',tmp_path)
    for count,percent,excluded in [(1,99,0),(0,99,0),(1,79,0),(1,99,1)]:
        summary={'percent_statements_covered':percent,'percent_branches_covered':percent,'excluded_lines':excluded}
        (tmp_path/'coverage.json').write_text(json.dumps({'files':{str(i):{'summary':summary} for i in range(count)}}))
        if count==1 and percent==99 and excluded==0: h.validate_semantics('coverage',tmp_path)
        else:
            with pytest.raises(ValueError): h.validate_semantics('coverage',tmp_path)


@pytest.mark.parametrize('case',['launch','result-seal','second-raw'])
def test_execute_failure_keeps_known_or_unknown_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """参数为命令生命周期反例；返回空；失败后不虚构PID/rc，已知tinychild事实保留。"""
    primary = OSError(errno.EIO,case)
    original = h.exclusive;opened: list[int] = [];closed: list[int] = [];real_close = os.close
    def create(path: Path) -> int:
        """参数为raw新路径；第二次创建可抛错；其余返回真实FD。"""
        if case == 'second-raw' and opened: raise primary
        fd=original(path);opened.append(fd);return fd
    def close(fd: int) -> None:
        """参数为FD；记下owned close尝试；真实错误透传。"""
        if fd in opened and fd not in closed: closed.append(fd)
        real_close(fd)
    def launch(argv: list[str], cwd: Path, env: dict[str,str], stdout: int, stderr: int, close_fds: bool) -> None:
        """参数为启动形状；仅用于启动失败；无进程成功值。"""
        assert argv and cwd and env and stdout >= 0 and stderr >= 0 and close_fds;raise primary
    def seal(path: Path, value: h.Evidence) -> None:
        """参数为结果路径/有限记录；注入结果落盘首错；无成功资格。"""
        assert path and value;raise primary
    monkeypatch.setattr(h,'exclusive',create);monkeypatch.setattr(h.os,'close',close)
    if case == 'launch': monkeypatch.setattr(h.subprocess,'Popen',launch)
    if case == 'result-seal': monkeypatch.setattr(h,'seal_record',seal)
    with pytest.raises(h.EvidenceFailure) as caught:
        h.execute(h.ToolCommand('tiny',[sys.executable,'-I','-S','-B','-c',"import os;os.write(1,b'\\x00\\xff')"]),tmp_path,{'PATH':'/usr/bin'})
    assert caught.value.primary.error is primary
    assert caught.value.context is not None and caught.value.context.name=='tiny'
    assert caught.value.context.argv[0]==sys.executable
    assert caught.value.context.phase=={'launch':'launch','second-raw':'prepare-raw','result-seal':'result-seal'}[case]
    assert len(closed)==len(opened)
    if case=='result-seal':
        assert caught.value.context is not None and caught.value.context.pid is not None and caught.value.context.rc == 0 and len(caught.value.raw)==2
        assert (tmp_path/'tiny.stdout').read_bytes()==b'\x00\xff'
    else: assert caught.value.context is not None and caught.value.context.pid is None and caught.value.context.rc is None


@pytest.mark.parametrize('case', ['known-failure','launch','wait','cleanup','terminal'])
def test_second_failure_context_is_not_previous_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """参数为第二命令生命周期；返回空；准确保留不可变当前argv/PIDrc，终态错不假指成功命令。"""
    monkeypatch.setattr(h,'WORK',tmp_path);monkeypatch.setattr(h,'W',tmp_path)
    primary=OSError(errno.EIO,'current');secondary=OSError(errno.ENOSPC,'cleanup')
    history: list[h.CommandRecord]=[];executed: list[h.ToolCommand]=[];terminals: list[h.TerminalRecord]=[]
    failed_context: h.CommandContext | None = None
    def fact(path: Path) -> h.FileRecord:
        """参数为路径；返回固定合成身份；不读取真实产品。"""
        return sample(path)
    def semantics(name: str, out: Path) -> None:
        """参数为命令/目录；只测试有限调度；不启动真实产品测试。"""
        assert name and out
    def seal(path: Path, value: h.Evidence) -> None:
        """参数为有限记录；保存终态bytes等价字段；必要cleanup注错。"""
        if path.name=='commands.json' and case=='cleanup': raise secondary
        if path.name=='commands.json' and case=='terminal': raise primary
        if path.name=='terminal.json':
            assert isinstance(value,dict) and 'failed_command' in value
            # 用实际有限TerminalRecord字段重建，避免Any/cast或测试形状自认证。
            terminals.append({'failed':value['failed'], 'errors_in_order':value['errors_in_order'],
                'failed_command':value['failed_command'],'failure_phase':value['failure_phase'],
                'successful_history':value['successful_history'],'available_raw':value['available_raw'],
                'source_before_after_equal':value['source_before_after_equal'],
                'generated_XML_coverage_unqualified_until_snapshot':value['generated_XML_coverage_unqualified_until_snapshot']})
    def execute(command: h.ToolCommand, out: Path, env: dict[str,str]) -> h.CommandRecord:
        """参数为实际候选命令；只合成A成功/B故障；抛原异常及其精确上下文。"""
        nonlocal failed_context
        executed.append(command)
        if len(executed)==2 and case!='terminal':
            pid=None if case=='launch' else 902
            rc=None if case in ('launch','wait') else 7
            phase: h.Phase='launch' if case=='launch' else ('wait' if case=='wait' else 'raw-sync')
            failed_context=h.CommandContext(command.name,tuple(command.argv),str(out),pid,rc,phase)
            inner=h.Failures();inner.context=failed_context;inner.add('second',primary)
            inner.phase('raw-close');inner.add('close',secondary)
            inner.finish()
        result: h.CommandRecord={'name':command.name,'actual_argv':list(command.argv),'cwd':str(out),
            'actual_PID':901+len(history),'wait_rc':0,'env_whitelist':env,'stdout':sample(out/'o'),
            'stderr':sample(out/'e'),'raw_fsync_closed_before_parse':True}
        history.append(result);return result
    monkeypatch.setattr(h,'fact',fact);monkeypatch.setattr(h,'seal_record',seal)
    monkeypatch.setattr(h,'execute',execute);monkeypatch.setattr(h,'validate_semantics',semantics)
    with pytest.raises(h.EvidenceFailure) as caught: h.run('working','working-validation-1')
    error=caught.value
    assert error.primary.error is primary
    assert error.history==history and len(history)==(4 if case=='terminal' else 1)
    assert len(terminals)==1 and terminals[0]['successful_history']==history
    if case=='terminal':
        assert error.context is None and terminals[0]['failed_command'] is None
        assert terminals[0]['failure_phase']=='terminal-commands' and not error.secondary
    else:
        assert error.context is failed_context and failed_context is not None
        assert error.context.name=='ruff' and error.context.argv==tuple(executed[1].argv)
        assert error.context.pid==(None if case=='launch' else 902)
        assert error.context.rc==(None if case in ('launch','wait') else 7)
        assert terminals[0]['failed_command']==error.context.record()
        assert [x.error for x in error.secondary]==([secondary,secondary] if case=='cleanup' else [secondary])
        assert len(executed)==2
        with pytest.raises(AttributeError): setattr(failed_context,'pid',999)
