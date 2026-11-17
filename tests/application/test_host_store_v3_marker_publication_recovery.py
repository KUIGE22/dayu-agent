"""维护标记、移除证据及进程崩溃恢复的真实 POSIX 验证。"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from dayu.host.host_store import create_host_store_connection
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreConnectionAdmissionDenied,
    HostStoreMaintenanceMarkerV1,
    HostStoreMaintenancePersistenceError,
    HostStoreMaintenanceScopeV1,
    build_host_store_maintenance_marker_v1,
    decode_host_store_maintenance_marker_removal_intent_v1,
    decode_host_store_maintenance_marker_removal_readback_v1,
    encode_host_store_maintenance_marker_removal_intent_v1,
    encode_host_store_maintenance_marker_removal_readback_v1,
    encode_host_store_maintenance_marker_v1,
    read_host_store_maintenance_marker,
    resolve_host_store_maintenance_scope,
)

pytestmark = [pytest.mark.unit, pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="需要 POSIX 发布锁")]
_CHILD = r"""
import json
import os
import sys
from pathlib import Path
from dayu.host.host_store_v3_quiescence import (
    HostStoreMaintenanceDatabaseStateV1,
    HostStoreMaintenancePersistenceError,
    HostStoreMaintenanceScopeV1,
    decode_host_store_maintenance_marker_v1,
    establish_host_store_private_creation_umask_authority_v1,
    publish_host_store_maintenance_marker_v1,
    remove_host_store_maintenance_marker_v1,
)

scope_raw, marker_hex, operation, fault, old_mask = sys.argv[1:6]
values = json.loads(scope_raw)
for field in ('canonical_db_path', 'canonical_parent_path', 'marker_path'):
    values[field] = Path(values[field])
values['database_state'] = HostStoreMaintenanceDatabaseStateV1(values['database_state'])
scope = HostStoreMaintenanceScopeV1(**values)
marker = decode_host_store_maintenance_marker_v1(bytes.fromhex(marker_hex))
os.umask(int(old_mask, 8))
authority = establish_host_store_private_creation_umask_authority_v1()
assert authority.old_umask_audit == int(old_mask, 8)

if fault == 'lock_miss':
    openat = os.open
    lock_miss = True
    def miss_first_lock(path, *args, **kwargs):
        global lock_miss
        if lock_miss and str(path).endswith('.publication-lock-v1'):
            lock_miss = False
            raise FileNotFoundError(path)
        return openat(path, *args, **kwargs)
    os.open = miss_first_lock
if fault == 'prefix':
    write = os.write
    def stop_after_prefix(fd, data):
        write(fd, data[:17])
        os.fsync(fd)
        os._exit(31)
    os.write = stop_after_prefix
if fault in ('private_short_pread', 'private_missing_eof', 'target_short_pread', 'target_missing_eof'):
    fault_path = scope.marker_path
    if fault.startswith('private_'):
        fault_path = fault_path.with_name(scope.marker_basename + f'.publish-{marker.marker_sha256}.pending-v1')
    fault_inode = fault_path.stat().st_ino
    pread = os.pread
    def interrupt_protocol_read(fd, count, offset):
        info = os.fstat(fd)
        if info.st_ino == fault_inode:
            if fault.endswith('short_pread'):
                return pread(fd, min(count, 17), offset)
            if offset == info.st_size:
                return b'x'
        return pread(fd, count, offset)
    os.pread = interrupt_protocol_read
if fault in ('pair', 'completion_pair'):
    link = os.link
    def stop_after_link(src, dst, **kwargs):
        link(src, dst, **kwargs)
        if (fault == 'pair' and dst == scope.marker_basename
                or fault == 'completion_pair' and dst.endswith('.completion-v1')):
            os.fsync(kwargs['dst_dir_fd'])
            os._exit(32)
    os.link = stop_after_link
if fault in ('before_unlink', 'after_unlink'):
    unlink = os.unlink
    def stop_near_unlink(path, **kwargs):
        if path == scope.marker_basename and fault == 'before_unlink':
            os._exit(33)
        unlink(path, **kwargs)
        if path == scope.marker_basename:
            os.fsync(kwargs['dir_fd'])
            os._exit(34)
    os.unlink = stop_near_unlink

try:
    if operation == 'publish':
        result = publish_host_store_maintenance_marker_v1(
            scope=scope, marker=marker, private_creation_umask_authority=authority,
        )
    else:
        result = remove_host_store_maintenance_marker_v1(
            scope=scope, expected_marker_sha256=marker.marker_sha256,
            private_creation_umask_authority=authority,
        )
    print(result.disposition.value)
except HostStoreMaintenancePersistenceError as exc:
    print(f'{exc.code}:{exc.detail_code}')
    sys.exit(11)
"""


@pytest.fixture
def scope() -> Iterator[HostStoreMaintenanceScopeV1]:
    """提供仅包含合成文件的受控目录。

    Returns:
        无数据库文件的已解析范围。

    Raises:
        OSError: 已验证 POSIX 合成目录不能建立。
    """
    with TemporaryDirectory(prefix=".dayu-marker-test-", dir=Path.home().resolve()) as dirname:
        yield resolve_host_store_maintenance_scope(
            str(Path(dirname) / "host.sqlite"), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
        )


def _marker(scope: HostStoreMaintenanceScopeV1, *, sequence: int = 1) -> HostStoreMaintenanceMarkerV1:
    """构造同一槽位上的确定合成标记。

    Args:
        scope: 当前合成范围。
        sequence: 区分标记代的字节。

    Returns:
        精确可发布的规范标记。

    Raises:
        ValueError: 固定合成数据不合规范。
    """
    return build_host_store_maintenance_marker_v1(
        scope_sha256=scope.scope_sha256, cutover_execution_id=bytes((sequence,)) * 16,
        request_nonce_sha256="2" * 64, p0_accepted_implementation_sha256="3" * 64,
        f0_core_accepted_implementation_sha256="4" * 64,
        f0_deployment_accepted_implementation_sha256="5" * 64,
        f0_deployment_install_receipt_sha256="6" * 64, created_at_utc_us=1, expires_at_utc_us=2,
    )


def _command(
    scope: HostStoreMaintenanceScopeV1, marker: HostStoreMaintenanceMarkerV1, *,
    operation: str, fault: str = "", old_mask: str = "0022",
) -> list[str]:
    """建立独立发布进程参数，不传递工作区凭据。

    Args:
        scope: 先前调用所有者捕获的同一范围。
        marker: 此次操作的合成标记。
        operation: 发布或移除。
        fault: 需要注入的进程退出点。
        old_mask: 设置前预置的创建掩码。

    Returns:
        本地合成子进程的参数列表。

    Raises:
        ValueError: 合成标记编码失败。
    """
    scope_value = {key: str(value) if isinstance(value, Path) else value for key, value in asdict(scope).items()}
    return [
        sys.executable, "-c", _CHILD, json.dumps(scope_value),
        encode_host_store_maintenance_marker_v1(marker).hex(), operation, fault, old_mask,
    ]


def _invoke(
    scope: HostStoreMaintenanceScopeV1, marker: HostStoreMaintenanceMarkerV1, *,
    operation: str, fault: str = "", old_mask: str = "0022",
) -> subprocess.CompletedProcess[str]:
    """执行并等待独立合成进程终止。

    Args:
        scope: 当前合成范围。
        marker: 合成当代标记。
        operation: 发布或移除。
        fault: 注入退出位置。
        old_mask: 设置私有权限前的合成掩码。

    Returns:
        退出码及固定诊断。

    Raises:
        subprocess.TimeoutExpired: 合成发布未按时终止。
    """
    return subprocess.run(
        _command(scope, marker, operation=operation, fault=fault, old_mask=old_mask),
        capture_output=True, text=True, check=False, timeout=15,
    )


@pytest.mark.parametrize(("fault", "exit_code", "replay"), (
    ("prefix", 31, "PUBLISHED"),
    ("pair", 32, "EXACT_ALREADY_PUBLISHED"),
))
def test_publish_replays_after_process_exit(
    scope: HostStoreMaintenanceScopeV1, fault: str, exit_code: int, replay: str,
) -> None:
    """重启从 private 前缀或已链接 inode 对精确恢复。

    Args:
        scope: 合成槽位。
        fault: 注入的退出点。
        exit_code: 预期真实进程退出码。
        replay: 重开后精确处置。

    Raises:
        AssertionError: 发布状态、inode 或工作区守门不符。
    """
    marker = _marker(scope)
    interrupted = _invoke(scope, marker, operation="publish", fault=fault)
    assert interrupted.returncode == exit_code, interrupted.stderr + interrupted.stdout
    private = scope.marker_path.with_name(scope.marker_basename + f".publish-{marker.marker_sha256}.pending-v1")
    assert private.is_file()
    ino = private.stat().st_ino
    if fault == "pair":
        assert scope.marker_path.stat().st_ino == ino
        assert scope.marker_path.stat().st_nlink == 2
        with pytest.raises(HostStoreMaintenancePersistenceError, match="MARKER_BASENAME_COLLISION"):
            create_host_store_connection(scope.canonical_db_path)
    completed = _invoke(scope, marker, operation="publish", old_mask="0777")
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert completed.stdout.strip() == replay
    assert not private.exists() and scope.marker_path.stat().st_nlink == 1
    assert read_host_store_maintenance_marker(scope) == marker
    if fault == "pair":
        assert scope.marker_path.stat().st_ino == ino
    with pytest.raises(HostStoreConnectionAdmissionDenied, match="LEGACY_MARKER_PRESENT"):
        create_host_store_connection(scope.canonical_db_path)


@pytest.mark.parametrize(("fault", "exit_code", "disposition"), (
    ("before_unlink", 33, "REMOVED"),
    ("after_unlink", 34, "REMOVED"),
    ("completion_pair", 32, "EXACT_ALREADY_REMOVED"),
))
def test_removal_recovers_without_allowing_old_marker_republication(
    scope: HostStoreMaintenanceScopeV1, fault: str, exit_code: int, disposition: str,
) -> None:
    """真实失联覆盖移除意图、目录项解除和完成链接三个阶段。

    Args:
        scope: 合成槽位。
        fault: 注入退出点。
        exit_code: 预期真实进程退出码。
        disposition: 重开后的精确处置。

    Raises:
        AssertionError: 已移除的标记可重新建立或证据缺失。
    """
    old = _marker(scope)
    assert _invoke(scope, old, operation="publish").returncode == 0
    interrupted = _invoke(scope, old, operation="remove", fault=fault)
    assert interrupted.returncode == exit_code, interrupted.stderr + interrupted.stdout
    intent = scope.marker_path.with_name(scope.marker_basename + f".remove-{old.marker_sha256}.intent-v1")
    completion = scope.marker_path.with_name(scope.marker_basename + f".remove-{old.marker_sha256}.completion-v1")
    assert intent.is_file()
    if fault != "completion_pair":
        proactive = _invoke(scope, _marker(scope, sequence=2), operation="publish")
        assert proactive.returncode == 11 and "REMOVE_INTENT_CONFLICT" in proactive.stdout
    recovered = _invoke(scope, old, operation="remove")
    assert recovered.returncode == 0, recovered.stderr + recovered.stdout
    assert recovered.stdout.strip() == disposition
    assert not scope.marker_path.exists()
    decoded_intent = decode_host_store_maintenance_marker_removal_intent_v1(intent.read_bytes())
    decoded_completion = decode_host_store_maintenance_marker_removal_readback_v1(completion.read_bytes())
    assert decoded_intent.intent_sha256 == decoded_completion.intent_sha256
    assert decoded_completion.expected_marker_sha256 == old.marker_sha256
    again = _invoke(scope, old, operation="remove")
    assert again.returncode == 0 and again.stdout.strip() == "EXACT_ALREADY_REMOVED"
    stale = _invoke(scope, old, operation="publish")
    assert stale.returncode == 11 and "MARKER_BYTES_CONFLICT" in stale.stdout
    new = _marker(scope, sequence=2)
    fresh = _invoke(scope, new, operation="publish")
    assert fresh.returncode == 0 and fresh.stdout.strip() == "PUBLISHED"
    assert read_host_store_maintenance_marker(scope) == new


def test_two_publishers_share_one_permanent_inode(scope: HostStoreMaintenanceScopeV1) -> None:
    """两个独立发布者竞争时得到一个新发布和一个相同证据读回。

    Args:
        scope: 合成共享槽位。

    Raises:
        AssertionError: 锁内并发状态或固定物理锁不符。
    """
    marker = _marker(scope)
    cmd = _command(scope, marker, operation="publish")
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as second:
            try:
                one, error1 = first.communicate(timeout=15)
                two, error2 = second.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                first.kill()
                second.kill()
                raise
            assert (first.returncode, second.returncode) == (0, 0), one + two + error1 + error2
    assert {one.strip(), two.strip()} == {"PUBLISHED", "EXACT_ALREADY_PUBLISHED"}
    lock = scope.marker_path.with_name(scope.marker_basename + ".publication-lock-v1")
    info = lock.stat()
    assert info.st_size == 0 and info.st_nlink == 1
    conflict = _invoke(scope, _marker(scope, sequence=2), operation="publish")
    assert conflict.returncode == 11 and "MARKER_BYTES_CONFLICT" in conflict.stdout
    assert lock.stat().st_ino == info.st_ino
    assert read_host_store_maintenance_marker(scope) == marker


def test_hostile_private_state_and_wrong_remove_hash_preserve_data(scope: HostStoreMaintenanceScopeV1) -> None:
    """不合法 private 字节和撤销错代均停止且保留文件。

    Args:
        scope: 合成槽位。

    Raises:
        AssertionError: 保护失败或自动修补敌手样本。
    """
    marker = _marker(scope)
    staging = scope.marker_path.with_name(scope.marker_basename + f".publish-{marker.marker_sha256}.pending-v1")
    staging.touch(mode=0o600)
    staging.write_bytes(b"unrelated bytes")
    denied = _invoke(scope, marker, operation="publish")
    assert denied.returncode == 11 and "PRIVATE_PREFIX_RECOVERY_INVALID" in denied.stdout
    assert staging.read_bytes() == b"unrelated bytes"
    assert not scope.marker_path.exists()
    staging.chmod(0o640)
    wrong_mode = _invoke(scope, marker, operation="publish")
    assert wrong_mode.returncode == 11 and "PRIVATE_STATE_INVALID" in wrong_mode.stdout
    assert staging.stat().st_mode & 0o777 == 0o640
    staging.unlink()
    assert _invoke(scope, marker, operation="publish").returncode == 0
    wrong = _invoke(scope, _marker(scope, sequence=2), operation="remove")
    assert wrong.returncode == 11 and "REMOVE_EXPECTED_MARKER_MISMATCH" in wrong.stdout
    assert read_host_store_maintenance_marker(scope) == marker


def test_transient_mac_lock_create_miss_retries_same_path(scope: HostStoreMaintenanceScopeV1) -> None:
    """复现 APFS 并发创建时的一次暂时性缺席。

    Args:
        scope: 合成槽位。

    Raises:
        AssertionError: 短暂缺席后未获取永久锁。
    """
    marker = _marker(scope)
    result = _invoke(scope, marker, operation="publish", fault="lock_miss")
    assert result.returncode == 0 and result.stdout.strip() == "PUBLISHED", result.stderr + result.stdout
    assert read_host_store_maintenance_marker(scope) == marker


@pytest.mark.parametrize("fault", (
    "private_short_pread", "private_missing_eof", "target_short_pread", "target_missing_eof",
))
def test_incomplete_protocol_reads_preserve_existing_inode_and_bytes(
    scope: HostStoreMaintenanceScopeV1, fault: str,
) -> None:
    """短读和缺失 EOF 均保留原对象，防止误删被截断观察的分歧尾部。

    Args:
        scope: 独立合成槽位。
        fault: 作用于 private 或目标同一 inode 的异常读取。

    Returns:
        无。

    Raises:
        AssertionError: 异常读取被接受、文件被解除或字节被改写。
    """
    marker = _marker(scope)
    if fault.startswith("private_"):
        path = scope.marker_path.with_name(scope.marker_basename + f".publish-{marker.marker_sha256}.pending-v1")
        path.touch(mode=0o600)
        content = encode_host_store_maintenance_marker_v1(marker)[:17] + b"not-the-requested-marker"
        if fault.endswith("missing_eof"):
            content = encode_host_store_maintenance_marker_v1(marker)[:17]
        path.write_bytes(content)
        detail = "PRIVATE_STATE_INVALID"
    else:
        assert _invoke(scope, marker, operation="publish").returncode == 0
        path = scope.marker_path
        content = path.read_bytes()
        detail = "TARGET_STATE_INVALID"
    inode = path.stat().st_ino
    result = _invoke(scope, marker, operation="publish", fault=fault)
    assert result.returncode == 11 and detail in result.stdout, result.stdout + result.stderr
    assert path.stat().st_ino == inode
    assert path.read_bytes() == content
    if fault.startswith("private_"):
        assert not scope.marker_path.exists()


def test_removal_codecs_match_frozen_semantic_vectors() -> None:
    """验证移除意图及完成回执的独立冻结摘要。

    Raises:
        AssertionError: 固定证据无法逐字节重编码。
    """
    intent = {
        "scope_sha256": "ffa89c7ea619c001639b876a261adc43d10e3719a7efc22f1812bb0c722eff04",
        "expected_marker_sha256": "a" * 64,
        "intent_sha256": "a3020cc4dc01ab2fd93960be4ee6ee68ff17b22990373ff75d3edf4f065d30be",
    }
    intent_wire = json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()
    assert encode_host_store_maintenance_marker_removal_intent_v1(
        decode_host_store_maintenance_marker_removal_intent_v1(intent_wire)
    ) == intent_wire
    complete_wire = json.dumps({
        **intent, "disposition": "REMOVED",
        "completion_sha256": "26b96b8c4f4a86f24050363bdd48e462c70cfce5759e7bff1f177095a4809c32",
    }, sort_keys=True, separators=(",", ":")).encode()
    assert encode_host_store_maintenance_marker_removal_readback_v1(
        decode_host_store_maintenance_marker_removal_readback_v1(complete_wire)
    ) == complete_wire
