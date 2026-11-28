"""R6：复用qualified e9 execute，核命令结果耐久后才解析stdout，不重跑产品。"""
from __future__ import annotations
import json
import os
from pathlib import Path
import stat
import sys
from typing import TypedDict
import s0b_validation_controller as h

N5=h.W/'workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122'
ROOT=h.W/'workspace/tmp/o20-f-s0b-binding-metadata-r6-20261122'
SCRIPT=Path(__file__)
INITIAL_SHA='3239731e6904e0d0974b7fe42fc805b8c11934ab3ef3ce159c378a678bc93e65'

class Receipt(TypedDict):
    """实际returned命令与先已耐久result逐字段相等的观察。"""
    command_name: str
    result: h.FileRecord
    equals_returned_command: bool
    verified_before_stdout_parse: bool

class Report(TypedDict):
    """本代真实命令/结果/源身份与错误，无健康默认或旧资格重归。"""
    mode: str
    driver_PID: int
    failed: bool
    source_before: list[h.FileRecord]
    source_after: list[h.FileRecord]
    source_equal: bool|None
    protected_before: list[h.FileRecord]
    protected_after: list[h.FileRecord]
    protected_equal: bool|None
    source_before_control: h.FileRecord|None
    protected_before_control: h.FileRecord|None
    commands: list[h.CommandRecord]
    command_result_receipts: list[Receipt]
    errors: list[h.FailureNote]
    failed_context: h.ContextRecord|None
    child_lifecycle: h.ChildLifecycle|None
    available_raw: list[h.FileRecord]
    probe: h.JsonMap|None
    actual_strict_count: int
    HOME_preserved: str
    no_old_tests_coverage_or_ACL: bool
    independent_review: str


def read_pair(path: Path) -> tuple[h.FileRecord,bytes]:
    """参数：固定权威文件；同时持有两个独立NOFOLLOW FD完整读回并核named绑定。"""
    fds:list[int]=[];errors=h.Failures();record:h.FileRecord|None=None;raw=b''
    try:
        for _ in range(2):fds.append(os.open(path,os.O_RDONLY|os.O_NOFOLLOW))
        before=[h.stat_record(os.fstat(fd)) for fd in fds]
        if before[0]!=before[1] or before[0]!=h.stat_record(os.lstat(path)) or not stat.S_ISREG(before[0]['mode']) or before[0]['nlink']!=1:raise RuntimeError('simultaneous read named/held identity mismatch')
        bodies:list[bytes]=[]
        for fd in fds:
            chunks:list[bytes]=[]
            while True:
                chunk=os.read(fd,h.CHUNK_SIZE)
                if not chunk:break
                chunks.append(chunk)
            bodies.append(b''.join(chunks))
        after=[h.stat_record(os.fstat(fd)) for fd in fds]
        if before!=after or after[0]!=h.stat_record(os.lstat(path)) or bodies[0]!=bodies[1] or len(bodies[0])!=after[0]['size']:raise RuntimeError('simultaneous full read drift')
        raw=bodies[0];record={'path':str(path),'byte_count':len(raw),'sha256':h.sha256(raw).hexdigest(),'stat':after[0]}
    except BaseException as error:errors.add('simultaneous-read',error)
    for fd in fds:h.close_fd(fd,'independent-read-close',errors)
    errors.finish();assert record is not None;return record,raw


def seal(path: Path, raw: bytes) -> h.FileRecord:
    """参数：本代新文件/正文；复用empty64/fsync协议并追加同时独立完整读。"""
    expected=h.seal_bytes(path,raw);actual,body=read_pair(path)
    if actual!=expected or body!=raw:raise RuntimeError('new artifact readback mismatch')
    return actual


def facts(paths: list[Path], errors: h.Failures, stage: str) -> list[h.FileRecord]:
    """参数：有限已知路径；所有独立读取尽力尝试，失败不抹首错或假健康。"""
    records:list[h.FileRecord]=[]
    for path in paths:
        try:records.append(read_pair(path)[0])
        except BaseException as error:errors.add(stage+'/'+str(path),error)
    return records


def main(mode: str, label: str) -> int:
    """参数：fresh working或唯一final；先耐久source/result，再parse，失败停且不重试。"""
    if mode not in ('working','final') or not label.startswith(mode+'-validation-') or not label.removeprefix(mode+'-validation-').isdigit():raise ValueError('finite run label')
    if mode=='final' and label!='final-validation-1':raise ValueError('one final attempt')
    out=ROOT/label;out.mkdir(mode=0o700);errors=h.Failures();commands:list[h.CommandRecord]=[];receipts:list[Receipt]=[];probe:h.JsonMap|None=None
    sources=[N5/'s0b_validation_controller.py',N5/'binding_probe_r5.py',SCRIPT]
    protected=[h.W/'tests/services/test_o20_f_record_store.py',h.W/'dayu/services/internal/o20_f_record_store.py',h.W/'tests/README.md',h.W/'dayu/services/internal/o20_f_ipc_codec.py',h.W/'workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py',h.W/'workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122/source-final/lifecycle_controller_r2.py',N5/'binding_driver_r5.py']
    before=facts(sources,errors,'source-before');protected_before=facts(protected,errors,'protected-before')
    source_control:h.FileRecord|None=None;protected_control:h.FileRecord|None=None
    try:
        initial_record,initial_bytes=read_pair(ROOT/'initial-inputs-r6.json')
        if initial_record['sha256']!=INITIAL_SHA:raise RuntimeError('initial accepted pin drift')
        initial_value:h.JsonValue=json.loads(initial_bytes);initial=h.json_map(initial_value);expected=initial['protected_pins']
        observed=before[:2]+protected_before
        if observed!=expected:raise RuntimeError('source/protected full facts differ from initial pins')
    except BaseException as error:errors.add('initial-pins',error)
    try:source_control=seal(out/'source-before.json',(json.dumps(before,ensure_ascii=True,indent=2)+'\n').encode())
    except BaseException as error:errors.add('source-before-durable',error)
    try:protected_control=seal(out/'protected-before.json',(json.dumps(protected_before,ensure_ascii=True,indent=2)+'\n').encode())
    except BaseException as error:errors.add('protected-before-durable',error)
    if not errors.events:
        try:
            includes=sources+[protected[0],protected[1],protected[3]]
            config:h.ConfigRecord={'include':[os.path.relpath(path,out) for path in includes],'extraPaths':[str(N5),str(h.W/'dayu/services'),str(h.W/'tests/services'),'/Users/wsk/workspace/dayu-agent/.venv/lib/python3.11/site-packages'],'typeCheckingMode':'strict','pythonVersion':'3.11','pythonPlatform':'Darwin'}
            seal(out/'pyrightconfig.json',(json.dumps(config,ensure_ascii=True,indent=2)+'\n').encode())
            env={'HOME':os.environ['HOME'],'PATH':os.defpath,'LANG':'C','PYTHONPATH':str(h.W/'dayu/services')+os.pathsep+str(N5),'PYTHONDONTWRITEBYTECODE':'1'}
            jobs=[h.ToolCommand('strict',[h.NODE,h.PYRIGHT,'--project',str(out/'pyrightconfig.json'),'--pythonpath',h.PYTHON,'--outputjson']),h.ToolCommand('ruff',[h.RUFF,'check','--no-cache','--select','E9,F63,F7,F82',*[str(path) for path in includes]]),h.ToolCommand('probe',[h.PYTHON,'-P','-B',str(N5/'binding_probe_r5.py')])]
            for job in jobs:
                errors.context=h.CommandContext(job.name,tuple(job.argv),str(h.W),None,None,'prepare-raw')
                command=h.execute(job,out,env);commands.append(command)
                errors.context=h.CommandContext(job.name,tuple(job.argv),command['cwd'],command['actual_PID'],command['wait_rc'],'result-seal')
                result_record,result_raw=read_pair(out/(job.name+'-result.json'));result_value:h.JsonValue=json.loads(result_raw)
                if h.json_map(result_value)!=command:raise RuntimeError('durable actual command result differs from returned record')
                receipts.append({'command_name':job.name,'result':result_record,'equals_returned_command':True,'verified_before_stdout_parse':True})
                errors.phase('wait')
                if command['wait_rc']!=0:raise RuntimeError(job.name+' known nonzero')
                errors.phase('parse')
                if job.name=='strict':
                    stdout_record,stdout_raw=read_pair(out/'strict.stdout')
                    if stdout_record!=command['stdout']:raise RuntimeError('strict raw reference drift')
                    strict_value:h.JsonValue=json.loads(stdout_raw);summary=h.json_map(h.json_map(strict_value)['summary'])
                    if summary['filesAnalyzed']!=6 or summary['errorCount']!=0 or summary['warningCount']!=0:raise RuntimeError('strict exact6 zero required')
                elif job.name=='probe':
                    stdout_record,stdout_raw=read_pair(out/'probe.stdout')
                    if stdout_record!=command['stdout']:raise RuntimeError('probe raw reference drift')
                    probe_value:h.JsonValue=json.loads(stdout_raw);probe=h.json_map(probe_value)
                    if probe['safe_path'] is not True or probe['actual_test_globals_h_file']!=str(N5/'s0b_validation_controller.py') or probe['body_sha256']!='e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc':raise RuntimeError('N5 actual caller provenance mismatch')
                errors.history.append(command);errors.context=None
        except BaseException as error:errors.add('validation',error)
    after=facts(sources,errors,'source-after');protected_after=facts(protected,errors,'protected-after')
    source_equal=before==after if len(before)==len(after)==len(sources) else None;protected_equal=protected_before==protected_after if len(protected_before)==len(protected_after)==len(protected) else None
    if source_equal is False:errors.add('source-drift',RuntimeError('source facts changed'))
    if protected_equal is False:errors.add('protected-drift',RuntimeError('protected facts changed'))
    report:Report={'mode':mode,'driver_PID':os.getpid(),'failed':bool(errors.events),'source_before':before,'source_after':after,'source_equal':source_equal,'protected_before':protected_before,'protected_after':protected_after,'protected_equal':protected_equal,'source_before_control':source_control,'protected_before_control':protected_control,'commands':commands,'command_result_receipts':receipts,'errors':[h.failure_note(e) for e in errors.events],'failed_context':errors.context.record() if errors.context else None,'child_lifecycle':errors.child_lifecycle,'available_raw':errors.raw,'probe':probe,'actual_strict_count':6,'HOME_preserved':os.environ['HOME'],'no_old_tests_coverage_or_ACL':True,'independent_review':'pending'}
    terminal:h.FileRecord|None=None
    try:terminal=seal(out/'terminal.json',(json.dumps(report,ensure_ascii=True,indent=2)+'\n').encode())
    except BaseException as error:errors.add('terminal-write',error)
    errors.finish();assert terminal is not None;print('TERMINAL',mode,terminal['sha256'],flush=True);return 0

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('mode label required')
    raise SystemExit(main(sys.argv[1],sys.argv[2]))
