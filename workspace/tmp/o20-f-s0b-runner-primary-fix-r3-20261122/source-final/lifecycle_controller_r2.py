"""S0b限定证据工具：四源严格检查、先同步raw再解释、首次final失败即停。

仅本机synthetic pytest及覆盖率工具；不装配Dayu，不认证来源/IO或运行服务。
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Literal, TypeAlias, TypedDict
import xml.etree.ElementTree as ET

JsonValue: TypeAlias = None | bool | int | float | str | list['JsonValue'] | dict[str, 'JsonValue']
JsonMap: TypeAlias = dict[str, JsonValue]
WORK = Path(__file__).parent
W = Path('/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122')
HARVEST_SECONDS = 1.0
PYTHON = '/Users/wsk/workspace/dayu-agent/.venv/bin/python'
NODE = '/Users/wsk/.hermes/node/bin/node'
PYRIGHT = '/Users/wsk/workspace/dayu-agent/.venv/lib/python3.11/site-packages/pyright/dist/index.js'
RUFF = '/Users/wsk/workspace/dayu-agent/.venv/bin/ruff'
FLAGS = 64
CHUNK_SIZE = 131072
EXPECTED_STRICT_FILES = 4
MIN_COVERAGE = 80
DOCS = W / 'docs/reviews/o20-independent-f-20261122'
Q = W.parent / 'host-outcome-recovery-reads-native.lbdz1f9t'


class StatRecord(TypedDict):
    """无损整数物理身份；九字段加平台flags，不经float转换。"""
    dev: int
    ino: int
    uid: int
    gid: int
    mode: int
    nlink: int
    size: int
    mtime_ns: int
    ctime_ns: int
    flags: int


class FileRecord(TypedDict):
    """一个稳定FD原件的完整长度、裸摘要与物理身份。"""
    path: str
    byte_count: int
    sha256: str
    stat: StatRecord


class ConfigRecord(TypedDict):
    """严格检查的精确四源与解析配置，无诊断弱化。"""
    include: list[str]
    extraPaths: list[str]
    typeCheckingMode: str
    pythonVersion: str
    pythonPlatform: str


class CommandRecord(TypedDict):
    """实际启动命令及两个已经同步关闭的原始输出引用。"""
    name: str
    actual_argv: list[str]
    cwd: str
    actual_PID: int
    wait_rc: int | None
    env_whitelist: dict[str, str]
    stdout: FileRecord
    stderr: FileRecord
    raw_fsync_closed_before_parse: bool


class FailureNote(TypedDict):
    """持久化诊断仅有限阶段/异常类/errno/消息，原对象仍由异常载体保留。"""
    stage: str
    error_type: str
    errno: int | None
    message: str


class ChildLifecycle(TypedDict):
    """原Popen的实际后继事实；UNKNOWN流不封定，不由后收割清除原错。"""
    successful_Popen_returned: bool
    actual_PID: int | None
    terminal_state: Literal['KNOWN', 'UNKNOWN', 'NO_SUCCESSFUL_POPEN']
    actual_wait_rc: int | None
    bounded_harvest_attempted: bool
    raw_paths: list[str]
    unsealed_raw_paths: list[str]
    parent_owned_close_attempted_independently: bool


class TerminalRecord(TypedDict):
    """终态有限字段：不冒称未执行门或工具自产原件从出生已封印。"""
    failed: bool
    child_lifecycle: ChildLifecycle | None
    errors_in_order: list[FailureNote]
    failed_command: ContextRecord | None
    failure_phase: str | None
    successful_history: list[CommandRecord]
    available_raw: list[FileRecord]
    source_before_after_equal: bool
    generated_XML_coverage_unqualified_until_snapshot: bool


Evidence: TypeAlias = list[FileRecord] | ConfigRecord | CommandRecord | list[CommandRecord] | TerminalRecord


@dataclass(frozen=True)
class ToolCommand:
    """有限工具名和实际OS argv，不恢复或虚构逻辑命令。"""
    name: str
    argv: list[str]


def stat_record(value: os.stat_result) -> StatRecord:
    """参数为真实stat；返回精确整数记录；字段不可用时异常透传并停。"""
    return {'dev': value.st_dev, 'ino': value.st_ino, 'uid': value.st_uid, 'gid': value.st_gid,
            'mode': value.st_mode, 'nlink': value.st_nlink, 'size': value.st_size,
            'mtime_ns': value.st_mtime_ns, 'ctime_ns': value.st_ctime_ns, 'flags': value.st_flags}


Phase: TypeAlias = Literal['prepare-raw', 'launch', 'wait', 'raw-sync', 'raw-close', 'raw-parent', 'raw-fact', 'result-seal', 'parse']


class ContextRecord(TypedDict):
    """失败命令可耐久的固定上下文，不拿前一成功PID替代。"""
    name: str
    argv: list[str]
    cwd: str
    actual_PID: int | None
    wait_rc: int | None
    phase: Phase


@dataclass(frozen=True, slots=True)
class CommandContext:
    """当前命令的不可变快照；每个真实事件只产生新值，不回写旧快照。"""
    name: str
    argv: tuple[str, ...]
    cwd: str
    pid: int | None
    rc: int | None
    phase: Phase

    def record(self) -> ContextRecord:
        """无参数；返回有限JSON记录；不改变不可变argv/原上下文。"""
        return {'name': self.name, 'argv': list(self.argv), 'cwd': self.cwd,
                'actual_PID': self.pid, 'wait_rc': self.rc, 'phase': self.phase}


@dataclass(frozen=True)
class FailureEvent:
    """有序阶段及原始异常对象；不以隐式context替代主次关系。"""
    stage: str
    error: BaseException


class EvidenceFailure(Exception):
    """显式保留首错、全部secondary以及已知进程/原件事实。"""
    def __init__(self, events: list[FailureEvent], context: CommandContext | None = None,
                 raw: list[FileRecord] | None = None, history: list[CommandRecord] | None = None,
                 child_lifecycle: ChildLifecycle | None = None) -> None:
        """参数为非空事件/进程事实；返回异常载体；空事件抛ValueError。"""
        if not events:
            raise ValueError('缺少首错')
        super().__init__(events[0].stage)
        self.child_lifecycle = child_lifecycle
        self.primary = events[0]
        self.secondary = events[1:]
        self.context = context
        self.history = [] if history is None else list(history)
        self.raw = [] if raw is None else raw


class Failures:
    """本步有限错误账本；只积累错误，不执行用户回调或恢复操作。"""
    def __init__(self) -> None:
        """无参数；建立空事件/unknown进程事实；不抛业务异常。"""
        self.child_lifecycle: ChildLifecycle | None = None
        self.events: list[FailureEvent] = []
        self.context: CommandContext | None = None
        self.history: list[CommandRecord] = []
        self.raw: list[FileRecord] = []

    def add(self, stage: str, error: BaseException) -> None:
        """参数为阶段/异常；按发生顺序展开已知证据异常；无返回或原异常替换。"""
        if isinstance(error, EvidenceFailure):
            if not self.events:
                if error.context is not None:self.context = error.context
                self.child_lifecycle = error.child_lifecycle
            self.events.extend([error.primary, *error.secondary])
            self.raw.extend(error.raw)
        else:
            self.events.append(FailureEvent(stage, error))

    def phase(self, value: Phase) -> None:
        """参数为当前有限阶段；仅首错前推进快照；已有首错时保持其命令上下文。"""
        if not self.events and self.context is not None:
            self.context = replace(self.context, phase=value)

    def finish(self) -> None:
        """无参数；成功返回空，失败抛显式主次载体并以原primary作cause。"""
        if self.events:
            raise EvidenceFailure(self.events, self.context, self.raw, self.history, self.child_lifecycle) from self.events[0].error


def failure_note(event: FailureEvent) -> FailureNote:
    """参数为真实错误事件；返回有限无损诊断；不以消息替换原异常对象。"""
    return {'stage': event.stage, 'error_type': type(event.error).__name__,
            'errno': event.error.errno if isinstance(event.error, OSError) else None, 'message': str(event.error)}


def close_fd(fd: int, stage: str, failures: Failures) -> None:
    """参数为本步FD/阶段/账本；独立尝试close并记错；不覆盖既有首错。"""
    try:
        os.close(fd)
    except BaseException as error:
        failures.add(stage, error)


def sync_parent(path: Path) -> None:
    """参数为文件路径；同步父目录并独立close；失败显式保留主次。"""
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    failures = Failures()
    try:
        os.fsync(fd)
    except BaseException as error:
        failures.add('parent-fsync', error)
    close_fd(fd, 'parent-close', failures)
    failures.finish()


def stable_raw(path: Path) -> tuple[FileRecord, bytes]:
    """参数为原件；返回稳定FD记录/完整bytes；读/身份错为primary，close独立secondary。"""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    failures = Failures()
    record: FileRecord | None = None
    raw = b''
    try:
        before = stat_record(os.fstat(fd))
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, CHUNK_SIZE)
            if not chunk:
                break
            chunks.append(chunk)
        raw = b''.join(chunks)
        after = stat_record(os.fstat(fd))
        if before != after or len(raw) != after['size']:
            raise RuntimeError('原件FD读取期间身份/长度漂移')
        record = {'path': str(path), 'byte_count': len(raw), 'sha256': sha256(raw).hexdigest(), 'stat': after}
    except BaseException as error:
        failures.add('stable-read', error)
    close_fd(fd, 'stable-close', failures)
    failures.finish()
    assert record is not None
    return record, raw


def fact(path: Path) -> FileRecord:
    """参数为原件；返回两次独立相同记录；读错及清理错保持显式，不修改原件。"""
    first, raw1 = stable_raw(path)
    second, raw2 = stable_raw(path)
    if first != second or raw1 != raw2:
        raise RuntimeError('独立FD读不一致')
    return first


def exclusive(path: Path) -> int:
    """参数为新路径；返回正文前64持续FD；准备失败仍独立close且保留首错。"""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    failures = Failures()
    try:
        before = os.fstat(fd)
        if before.st_size != 0 or before.st_nlink != 1 or before.st_flags not in (0, FLAGS):
            raise RuntimeError('新件初始身份不符')
        if before.st_flags == 0:
            call = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_uint32, use_errno=True)(
                ('fchflags', ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)))
            ctypes.set_errno(0)
            returned: int = call(fd, FLAGS)
            if returned != 0:
                raise OSError(ctypes.get_errno(), '本新FD设置flags失败')
        after = os.fstat(fd)
        if after.st_flags != FLAGS or after.st_size != 0 or after.st_ino != before.st_ino:
            raise RuntimeError('正文前flags/身份核验失败')
    except BaseException as error:
        failures.add('exclusive-prepare', error)
    if failures.events:
        close_fd(fd, 'exclusive-close', failures)
        failures.finish()
    return fd


def seal_bytes(path: Path, raw: bytes) -> FileRecord:
    """参数为新路径/bytes；返回实际耐久双读记录；各清理失败独立记录不掩盖正文首错。"""
    fd = exclusive(path)
    failures = Failures()
    try:
        offset = 0
        while offset < len(raw):
            count = os.write(fd, raw[offset:])
            if count <= 0:
                raise OSError('新件短写')
            offset += count
        os.fchmod(fd, 0o444)
        os.fsync(fd)
    except BaseException as error:
        failures.add('seal-body', error)
    close_fd(fd, 'seal-close', failures)
    try:
        sync_parent(path)
    except BaseException as error:
        failures.add('seal-parent', error)
    observed: FileRecord | None = None
    try:
        observed, data = stable_raw(path)
        if data != raw or fact(path) != observed:
            raise RuntimeError('新件独立读不符')
    except BaseException as error:
        failures.add('seal-readback', error)
    failures.finish()
    assert observed is not None
    return observed


def seal_record(path: Path, value: Evidence) -> None:
    """参数为新路径/有限记录；返回空；持久化错误按显式首错/secondary抛出。"""
    seal_bytes(path, (json.dumps(value, ensure_ascii=True, indent=2) + '\n').encode('ascii'))


def json_map(value: JsonValue) -> JsonMap:
    """参数为已解码JSON候选；返回明确字典；错误形状抛错，不宽容接受。"""
    if not isinstance(value, dict):
        raise ValueError('需要JSON对象')
    return value


def parse_map(path: Path) -> JsonMap:
    """参数为已终态原件；返回稳定原bytes解码字典；解析错误原样抛出，raw已保留。"""
    _, raw = stable_raw(path)
    value: JsonValue = json.loads(raw)
    return json_map(value)


def validate_semantics(name: str, out: Path) -> None:
    """参数为工具名/输出目录；返回空；strict3、JUnit零坏或覆盖率门不符抛错。"""
    if name == 'pyright':
        summary = json_map(parse_map(out / 'pyright.stdout')['summary'])
        if summary['filesAnalyzed'] != EXPECTED_STRICT_FILES or summary['errorCount'] != 0 or summary['warningCount'] != 0:
            raise ValueError('strict四源未通过')
    elif name == 'pytest':
        _, raw = stable_raw(out / 'pytest.xml')
        root = ET.fromstring(raw)
        suites = [root] if root.tag == 'testsuite' else list(root)
        tests = sum(int(s.attrib['tests']) for s in suites)
        if tests <= 0 or any(int(s.attrib[k]) != 0 for s in suites for k in ('failures', 'errors', 'skipped')):
            raise ValueError('JUnit非全通过')
    elif name == 'coverage':
        files = json_map(parse_map(out / 'coverage.json')['files'])
        if len(files) != 1:
            raise ValueError('覆盖率源集合不精确')
        summary = json_map(json_map(next(iter(files.values())))['summary'])
        for key in ('percent_statements_covered', 'percent_branches_covered'):
            percentage = summary[key]
            if type(percentage) not in (int, float) or not isinstance(percentage, (int, float)) or percentage < MIN_COVERAGE:
                raise ValueError('完整文件覆盖率不足')
        if summary['excluded_lines'] != 0:
            raise ValueError('不得排除覆盖率行')


def execute(command: ToolCommand, out: Path, env: dict[str, str]) -> CommandRecord:
    """参数为工具/私有输出/env；返回已知终态；所有postspawn错保留原对象并有界收割，不重启。"""
    failures = Failures()
    failures.context = CommandContext(command.name, tuple(command.argv), str(W), None, None, 'prepare-raw')
    owned: list[tuple[int, str]] = []
    process: subprocess.Popen[bytes] | None = None
    terminal_rc: int | None = None
    harvest_attempted = False
    try:
        for suffix in ('stdout', 'stderr'):
            owned.append((exclusive(out / (command.name + '.' + suffix)), suffix))
        failures.phase('launch')
        assert failures.context is not None
        process = subprocess.Popen(list(failures.context.argv), cwd=Path(failures.context.cwd), env=env, stdout=owned[0][0], stderr=owned[1][0], close_fds=True)
        failures.context = replace(failures.context, pid=process.pid, phase='wait')
        terminal_rc = process.wait()
        failures.context = replace(failures.context, rc=terminal_rc, phase='raw-sync')
    except BaseException as error:
        failures.add('launch/wait', error)
        if process is not None:
            harvest_attempted = True
            try:
                terminal_rc = process.wait(timeout=HARVEST_SECONDS)
            except BaseException as secondary:
                failures.add('harvest-wait', secondary)
    # 首错context保持发生时快照；真实后继终态单列，不倒写首错或靠stable raw推断退出。
    state: Literal['KNOWN', 'UNKNOWN', 'NO_SUCCESSFUL_POPEN'] = 'KNOWN' if terminal_rc is not None else ('UNKNOWN' if process is not None else 'NO_SUCCESSFUL_POPEN')
    paths = [str(out / (command.name + '.' + suffix)) for _, suffix in owned]
    if terminal_rc is not None:
        failures.phase('raw-sync')
        for fd, suffix in owned:
            try:
                os.fchmod(fd, 0o444)
                os.fsync(fd)
            except BaseException as error:
                failures.add(suffix + '-sync', error)
    # UNKNOWN仅释放父ownedFD；两条close独立尝试，不碰仍可能被child写入的流metadata或正文。
    failures.phase('raw-close')
    for fd, suffix in owned:
        close_fd(fd, suffix + '-close', failures)
    failures.child_lifecycle = {'successful_Popen_returned': process is not None, 'actual_PID': process.pid if process is not None else None,
        'terminal_state': state, 'actual_wait_rc': terminal_rc, 'bounded_harvest_attempted': harvest_attempted,
        'raw_paths': paths, 'unsealed_raw_paths': paths if terminal_rc is None else [], 'parent_owned_close_attempted_independently': True}
    if terminal_rc is not None:
        failures.phase('raw-parent')
        try:
            sync_parent(out / command.name)
        except BaseException as error:
            failures.add('raw-parent', error)
        failures.phase('raw-fact')
        for _, suffix in owned:
            try:
                failures.raw.append(fact(out / (command.name + '.' + suffix)))
            except BaseException as error:
                failures.add(suffix + '-fact', error)
    failures.finish()
    assert failures.context is not None and failures.context.pid is not None and terminal_rc is not None and len(failures.raw) == 2
    record: CommandRecord = {'name': failures.context.name, 'actual_argv': list(failures.context.argv), 'cwd': failures.context.cwd,
        'actual_PID': failures.context.pid, 'wait_rc': terminal_rc, 'env_whitelist': env,
        'stdout': failures.raw[0], 'stderr': failures.raw[1], 'raw_fsync_closed_before_parse': True}
    failures.phase('result-seal')
    try:
        seal_record(out / (command.name + '-result.json'), record)
    except BaseException as error:
        failures.add('result-seal', error)
    failures.finish()
    return record


def run(mode: str, label: str) -> int:
    """参数为working/final及新输出名；返回0或失败1；任何异常首错保留，final不重试。"""
    if mode not in ('working', 'final') or re.fullmatch(mode + r'-validation-[1-9][0-9]*', label) is None:
        raise ValueError('限定模式/输出名不符')
    if mode == 'final' and label != 'final-validation-1':
        raise ValueError('final只有首次运行命名')
    out = WORK / label
    out.mkdir(mode=0o700)
    source = W / 'dayu/services/internal/o20_f_record_store.py'
    test = W / 'tests/services/test_o20_f_record_store.py'
    harness_test = W / 'dayu/services/internal/o20_f_ipc_codec.py'
    sources = [source, test, Path(__file__), harness_test]
    if mode == 'final':
        sources.append(W / 'tests/README.md')
    before = [fact(path) for path in sources]
    seal_record(out / 'source-before.json', before)
    config: ConfigRecord = {'include': [os.path.relpath(p, out) for p in sources[:4]],
        'extraPaths': [os.path.relpath(source.parent.parent, out), os.path.relpath(WORK, out)], 'typeCheckingMode': 'strict',
        'pythonVersion': '3.11', 'pythonPlatform': 'Darwin'}
    seal_record(out / 'pyrightconfig.json', config)
    env = {'HOME': os.environ['HOME'], 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LANG': 'en_US.UTF-8',
        'PYTHONPATH': str(source.parent.parent) + os.pathsep + str(WORK), 'PYTHONDONTWRITEBYTECODE': '1', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1',
        'COVERAGE_FILE': str(out / '.coverage')}
    commands = [ToolCommand('pyright', [NODE, PYRIGHT, '--project', str(out / 'pyrightconfig.json'), '--pythonpath', PYTHON, '--outputjson']),
        ToolCommand('ruff', [RUFF, 'check', '--no-cache', '--select', 'E9,F63,F7,F82', *(str(p) for p in sources[:4])]),
        ToolCommand('pytest', [PYTHON, '-B', '-m', 'coverage', 'run', '--branch', '--source=internal.o20_f_record_store', '-m', 'pytest',
            '--noconftest', '-o', 'addopts=', '-o', 'pythonpath=', '--rootdir', str(W), '-q', str(test), '--junitxml', str(out / 'pytest.xml')]),
        ToolCommand('coverage', [PYTHON, '-B', '-m', 'coverage', 'json', '--pretty-print', '-o', str(out / 'coverage.json')])]
    records: list[CommandRecord] = []
    failures = Failures()
    failed_rc = False
    try:
        for command in commands:
            failures.context = CommandContext(command.name, tuple(command.argv), str(W), None, None, 'prepare-raw')
            record = execute(command, out, env)
            records.append(record)
            failures.context = CommandContext(command.name, tuple(command.argv), str(W), record['actual_PID'], record['wait_rc'], 'wait')
            if record['wait_rc'] != 0:
                failed_rc = True
                break
            failures.phase('parse')
            validate_semantics(command.name, out)
            failures.history.append(record)
            failures.context = None
    except BaseException as error:
        failures.add('run-body', error)
    try:
        seal_record(out / 'commands.json', records)
    except BaseException as error:
        failures.add('terminal-commands', error)
    after: list[FileRecord] = []
    for path in sources:
        try:
            after.append(fact(path))
        except BaseException as error:
            failures.add('terminal-fact', error)
    equal = before == after
    try:
        seal_record(out / 'source-after.json', after)
    except BaseException as error:
        failures.add('terminal-source', error)
    try:
        seal_record(out / 'terminal.json', {'child_lifecycle': failures.child_lifecycle, 'failed': bool(failures.events) or failed_rc or not equal,
                    'source_before_after_equal': equal, 'generated_XML_coverage_unqualified_until_snapshot': True,
                    'errors_in_order': [failure_note(event) for event in failures.events],
                    'failed_command': failures.context.record() if failures.context is not None else None,
                    'failure_phase': failures.events[0].stage if failures.events else ('command-nonzero' if failed_rc else None),
                    'successful_history': failures.history, 'available_raw': failures.raw})
    except BaseException as error:
        failures.add('terminal-seal', error)
    if not equal and not failures.events:
        failures.add('source-drift', RuntimeError('源前后身份漂移'))
    failures.finish()
    return 1 if failed_rc else 0


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('参数必须为mode与新label')
    raise SystemExit(run(sys.argv[1], sys.argv[2]))
