"""R5有限静态/普通import验证驱动；保存实际命令与双流，不执行产品测试或h.execute/run。"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import TypedDict
import s0b_validation_controller as h

ROOT=h.W/'workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122'
SOURCE=Path(__file__).parent
NAMES=('s0b_validation_controller.py','binding_probe_r5.py','binding_driver_r5.py')

class Report(TypedDict):
    """真实终态与已知记录，缺失不默认为健康。"""
    mode: str
    failed: bool
    driver_PID: int
    commands: list[h.CommandRecord]
    errors: list[h.FailureNote]
    failed_context: h.ContextRecord|None
    child_lifecycle: h.ChildLifecycle|None
    available_raw: list[h.FileRecord]
    source_before: list[h.FileRecord]
    source_after: list[h.FileRecord]
    source_equal: bool|None
    protected_before: list[h.FileRecord]
    protected_after: list[h.FileRecord]
    protected_equal: bool|None
    actual_strict_include_count: int
    probe: h.JsonMap|None
    body_sha256: str
    no_product_tests_or_coverage: bool
    independent_review: str


def tool(command: h.ToolCommand, out: Path, env: dict[str,str]) -> h.CommandRecord:
    """参数：有限工具argv/新输出；同一child有界收割，UNKNOWN不seal流，首错保留。"""
    errors=h.Failures();errors.context=h.CommandContext(command.name,tuple(command.argv),str(h.W),None,None,'prepare-raw')
    paths=[out/(command.name+'.stdout'),out/(command.name+'.stderr')];fds:list[int]=[];child:subprocess.Popen[bytes]|None=None;rc:int|None=None;harvest=False
    try:
        for path in paths:fds.append(h.exclusive(path))
        child=subprocess.Popen(command.argv,cwd=h.W,env=env,stdin=subprocess.DEVNULL,stdout=fds[0],stderr=fds[1])
        errors.context=h.CommandContext(command.name,tuple(command.argv),str(h.W),child.pid,None,'wait')
        try:rc=child.wait()
        except BaseException as error:
            errors.add('wait',error);harvest=True
            try:rc=child.wait(timeout=1.0)
            except BaseException as secondary:errors.add('harvest-wait',secondary)
        errors.context=h.CommandContext(command.name,tuple(command.argv),str(h.W),child.pid,rc,'wait')
    except BaseException as error:
        errors.add('prepare-or-spawn',error)
        if child is not None and rc is None and not harvest:
            harvest=True
            try:rc=child.wait(timeout=1.0)
            except BaseException as secondary:errors.add('harvest-after-context',secondary)
    if child is not None:
        errors.child_lifecycle={'successful_Popen_returned':True,'actual_PID':child.pid,'terminal_state':'KNOWN' if rc is not None else 'UNKNOWN','actual_wait_rc':rc,'bounded_harvest_attempted':harvest,'raw_paths':[str(p) for p in paths],'unsealed_raw_paths':[str(p) for p in paths] if rc is None else [],'parent_owned_close_attempted_independently':True}
    if rc is not None:
        for fd in fds:
            try:os.fchmod(fd,0o444);os.fsync(fd)
            except BaseException as error:errors.add('raw-seal',error)
    for fd in fds:h.close_fd(fd,'raw-close',errors)
    raw:list[h.FileRecord]=[]
    if rc is not None:
        for path in paths:
            try:h.sync_parent(path);raw.append(h.fact(path))
            except BaseException as error:errors.add('raw-readback',error)
    errors.raw=raw;errors.finish()
    if child is None or rc is None or len(raw)!=2:raise RuntimeError('missing actual command terminal')
    return {'name':command.name,'actual_argv':command.argv,'cwd':str(h.W),'actual_PID':child.pid,'wait_rc':rc,'env_whitelist':env,'stdout':raw[0],'stderr':raw[1],'raw_fsync_closed_before_parse':True}


def facts(paths: list[Path], errors: h.Failures, stage: str) -> list[h.FileRecord]:
    """参数：固定独立文件；每件尝试，不因一件读错取消后继。"""
    result:list[h.FileRecord]=[]
    for path in paths:
        try:result.append(h.fact(path))
        except BaseException as error:errors.add(stage+'/'+str(path),error)
    return result


def main(mode: str, label: str) -> int:
    """参数：working-N或唯一final；所有执行源先已保存，raw封定后才parse。"""
    if mode not in ('working','final') or not label.startswith(mode+'-validation-') or not label.removeprefix(mode+'-validation-').isdigit():raise ValueError('finite label')
    if mode=='final' and label!='final-validation-1':raise ValueError('one final')
    out=ROOT/label;out.mkdir(mode=0o700);errors=h.Failures();commands:list[h.CommandRecord]=[];probe:h.JsonMap|None=None
    sources=[SOURCE/name for name in NAMES]
    protected=[h.W/'tests/services/test_o20_f_record_store.py',h.W/'dayu/services/internal/o20_f_record_store.py',h.W/'dayu/services/internal/o20_f_ipc_codec.py',h.W/'workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py',h.W/'workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122/source-final/lifecycle_controller_r2.py',h.W/'tests/README.md']
    before=facts(sources,errors,'source-before');protected_before=facts(protected,errors,'protected-before')
    if not errors.events:
        try:
            includes=sources+protected[:3]
            config:h.ConfigRecord={'include':[os.path.relpath(p,out) for p in includes],'extraPaths':[str(SOURCE),str(h.W/'dayu/services'),str(h.W/'tests/services'),'/Users/wsk/workspace/dayu-agent/.venv/lib/python3.11/site-packages'],'typeCheckingMode':'strict','pythonVersion':'3.11','pythonPlatform':'Darwin'}
            h.seal_record(out/'pyrightconfig.json',config)
            env={'PATH':os.defpath,'LANG':'C','PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(h.W/'dayu/services')+os.pathsep+str(SOURCE)}
            jobs=[h.ToolCommand('strict',[h.NODE,h.PYRIGHT,'--project',str(out/'pyrightconfig.json'),'--pythonpath',h.PYTHON,'--outputjson']),h.ToolCommand('ruff',[h.RUFF,'check','--no-cache','--select','E9,F63,F7,F82',*[str(p) for p in includes]]),h.ToolCommand('probe',[h.PYTHON,'-P','-B',str(SOURCE/'binding_probe_r5.py')])]
            for job in jobs:
                errors.context=h.CommandContext(job.name,tuple(job.argv),str(h.W),None,None,'prepare-raw')
                command=tool(job,out,env);commands.append(command)
                errors.context=h.CommandContext(job.name,tuple(job.argv),command['cwd'],command['actual_PID'],command['wait_rc'],'parse')
                if command['wait_rc']!=0:
                    errors.context=h.CommandContext(job.name,tuple(job.argv),command['cwd'],command['actual_PID'],command['wait_rc'],'wait');raise RuntimeError(job.name+' nonzero')
                if job.name=='strict':
                    summary=h.json_map(h.parse_map(out/'strict.stdout')['summary'])
                    if summary['filesAnalyzed']!=6 or summary['errorCount']!=0 or summary['warningCount']!=0:raise RuntimeError('strict exact6 zero required')
                elif job.name=='probe':
                    probe=h.parse_map(out/'probe.stdout')
                    if probe['body_sha256']!='e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc' or probe['actual_test_globals_h_file']!=str(SOURCE/'s0b_validation_controller.py'):raise RuntimeError('actual caller provenance mismatch')
                errors.context=None
        except BaseException as error:
            if isinstance(error,h.EvidenceFailure):
                errors.events.extend((error.primary,*error.secondary));errors.context=error.context;errors.child_lifecycle=error.child_lifecycle;errors.raw.extend(error.raw)
            else:errors.add('validation',error)
    after=facts(sources,errors,'source-after');protected_after=facts(protected,errors,'protected-after')
    source_equal=before==after if len(before)==len(after)==len(sources) else None
    protected_equal=protected_before==protected_after if len(protected_before)==len(protected_after)==len(protected) else None
    if source_equal is False:errors.add('source-drift',RuntimeError('source changed'))
    if protected_equal is False:errors.add('protected-drift',RuntimeError('protected changed'))
    report:Report={'mode':mode,'failed':bool(errors.events),'driver_PID':os.getpid(),'commands':commands,'errors':[h.failure_note(e) for e in errors.events],'failed_context':errors.context.record() if errors.context else None,'child_lifecycle':errors.child_lifecycle,'available_raw':errors.raw,'source_before':before,'source_after':after,'source_equal':source_equal,'protected_before':protected_before,'protected_after':protected_after,'protected_equal':protected_equal,'actual_strict_include_count':6,'probe':probe,'body_sha256':'e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc','no_product_tests_or_coverage':True,'independent_review':'pending'}
    try:terminal=h.seal_bytes(out/'terminal.json',(json.dumps(report,ensure_ascii=True,indent=2)+'\n').encode())
    except BaseException as error:errors.add('terminal-write',error);errors.finish();raise
    errors.finish();print('TERMINAL',mode,terminal['sha256'],flush=True);return 0

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('mode label required')
    raise SystemExit(main(sys.argv[1],sys.argv[2]))
