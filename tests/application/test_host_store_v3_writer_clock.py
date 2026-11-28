"""验证 Host V3 原生时钟形态和纯 writer 时钟连续性。"""

import errno
import os
from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest

from dayu import process_liveness as p
from dayu.host import host_store_v3_operation_contracts as c
from dayu.packaging.host_store_v3 import runtime_broker_handlers as h


_BOOT_A, _BOOT_B, _BOOT_C = bytes([1]) * 16, bytes([2]) * 16, bytes([3]) * 16
_SAMPLE = h.HostStoreClockSampleV1(_BOOT_A, 100, 50)
_ZERO = p._LINUX_HOST_STORE_ZERO_OFFSETS
_UNPROVEN = "^HOST_STORE_WRITER_CLOCK_UNPROVEN$"
_CONTINUITY = "^HOST_STORE_WRITER_CLOCK_CONTINUITY_INVALID$"
_SEED = c.WriterRecordV1(*c._SEED)
_WRITER = replace(
    _SEED, writer_epoch=1, boot_id=_BOOT_A, last_committed_utc_us=100, last_clock_monotonic_us=50,
    activation_manifest_sha256=bytes([2]) * 32,
    defining_receipt_segment_id=1, defining_receipt_ordinal=1, defining_receipt_sha256=bytes([3]) * 32,
    active_segment_receipt_count=1, active_segment_canonical_byte_count=617, active_segment_archive_index_byte_count=129,
)


def test_exact_utc_microsecond_domain_and_once_conversion(monkeypatch: pytest.MonkeyPatch) -> None:
    """一次源采样、整数转换保留合法 UTC 0 和最大值。"""
    cases = [(_BOOT_A, 999, 1999), (_BOOT_A, 253_402_300_799_999_999_999, ((1 << 63) - 1) * 1000 + 999)]
    count = 0

    def sample() -> tuple[bytes, int, int]:
        """返回一次合成原 ns 值，超出 fixture 调用数抛 IndexError。"""
        nonlocal count
        count += 1
        return cases[count - 1]

    monkeypatch.setattr(p, "_sample_linux_host_store_clock_v1", sample)
    clock = h.HostStoreClockV1()
    assert clock.sample() == h.HostStoreClockSampleV1(_BOOT_A, 0, 1)
    assert clock.sample() == h.HostStoreClockSampleV1(_BOOT_A, 253_402_300_799_999_999, (1 << 63) - 1)
    assert count == 2


@pytest.mark.parametrize("raw", (
    (bytes(16), 1000, 1000), (b"short", 1000, 1000), (_BOOT_A, -1, 1000), (_BOOT_A, 1000, -1),
    (_BOOT_A, True, 1000), (_BOOT_A, 1000, False), (_BOOT_A, 253_402_300_800_000_000_000, 1000),
    (_BOOT_A, 1000, ((1 << 63) * 1000)),
))
def test_sample_rejects_invalid_raw_tuple_values(monkeypatch: pytest.MonkeyPatch, raw: tuple[bytes, int, int]) -> None:
    """原生 bool、负值、身份及整型范围错误统一拒绝。"""
    monkeypatch.setattr(p, "_sample_linux_host_store_clock_v1", lambda: raw)
    with pytest.raises(h.HostStoreWriterClockError, match=_UNPROVEN) as caught:
        h.HostStoreClockV1().sample()
    assert caught.value.__cause__ is None


def test_sample_rejects_types_subclasses_and_native_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """源错误或兼容 Python 子类都不能泄漏或变成合法样本。"""
    int_subclass = type("SyntheticInt", (int,), {})
    bytes_subclass = type("SyntheticBytes", (bytes,), {})
    for raw in ((_BOOT_A, int_subclass(1000), 1000), (bytes_subclass(_BOOT_A), 1000, 1000)):
        monkeypatch.setattr(p, "_sample_linux_host_store_clock_v1", lambda: raw)
        with pytest.raises(h.HostStoreWriterClockError, match=_UNPROVEN):
            h.HostStoreClockV1().sample()

    def fail() -> tuple[bytes, int, int]:
        """报出合成底层内容，只允许调用方收到固定错误。"""
        raise p._LinuxHostStoreClockSourceError("synthetic_raw_input_must_not_surface")

    monkeypatch.setattr(p, "_sample_linux_host_store_clock_v1", fail)
    with pytest.raises(h.HostStoreWriterClockError, match=_UNPROVEN) as caught:
        h.HostStoreClockV1().sample()
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_healthy_seed_same_boot_and_unseen_cross_boot() -> None:
    """seed、非递减和跨 boot 单调用分别按原范围接受。"""
    guard = h._check_host_store_writer_clock_v1
    assert guard(_SEED, _SAMPLE, chain_boot_ids=frozenset()) is None
    assert guard(_WRITER, _SAMPLE, chain_boot_ids=frozenset({_BOOT_A})) is None
    assert guard(_WRITER, replace(_SAMPLE, utc_us=101, monotonic_us=51), chain_boot_ids=frozenset({_BOOT_A})) is None
    assert guard(_WRITER, h.HostStoreClockSampleV1(_BOOT_B, 100, 0), chain_boot_ids=frozenset({_BOOT_A, _BOOT_C})) is None


@pytest.mark.parametrize(("previous", "sample", "boot_ids"), (
    (_SEED, _SAMPLE, frozenset({_BOOT_A})),
    (_SEED, replace(_SAMPLE, utc_us=0), frozenset()),
    (_WRITER, replace(_SAMPLE, utc_us=99), frozenset({_BOOT_A})),
    (_WRITER, replace(_SAMPLE, monotonic_us=49), frozenset({_BOOT_A})),
    (_WRITER, h.HostStoreClockSampleV1(_BOOT_B, 99, 99), frozenset({_BOOT_A})),
    (_WRITER, h.HostStoreClockSampleV1(_BOOT_B, 100, 0), frozenset({_BOOT_A, _BOOT_B})),
    (_WRITER, _SAMPLE, frozenset()),
    (_WRITER, _SAMPLE, frozenset({_BOOT_B})),
    (_WRITER, _SAMPLE, frozenset({_BOOT_A, bytes(16)})),
))
def test_ineligible_monotonic_or_boot_transition(
    previous: c.WriterRecordV1, sample: h.HostStoreClockSampleV1, boot_ids: frozenset[bytes],
) -> None:
    """持久时钟回退、历史 boot 重用或缺 exact 前驱全部拒绝。"""
    with pytest.raises(h.HostStoreWriterClockError, match=_CONTINUITY):
        h._check_host_store_writer_clock_v1(previous, sample, chain_boot_ids=boot_ids)


def test_guard_requires_exact_typed_value_and_validates_reconstructed_state() -> None:
    """不接收形似对象、可变集合或篡改后的 frozen 字段。"""
    broken = replace(_SEED)
    object.__setattr__(broken, "last_committed_utc_us", 1)
    cases = (
        (broken, _SAMPLE, frozenset()),
        (cast(c.WriterRecordV1, SimpleNamespace(writer_epoch=0)), _SAMPLE, frozenset()),
        (_SEED, cast(h.HostStoreClockSampleV1, SimpleNamespace(boot_id=_BOOT_A)), frozenset()),
        (_SEED, _SAMPLE, cast(frozenset[bytes], set())),
    )
    for writer, sample, ids in cases:
        with pytest.raises(h.HostStoreWriterClockError, match=_CONTINUITY):
            h._check_host_store_writer_clock_v1(writer, sample, chain_boot_ids=ids)


@pytest.fixture
def linux_fault_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """为原生调用边界的故障注入设定 synthetic Linux leader，真实 VM 另验。"""
    monkeypatch.setattr(p, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(p.os, "uname", lambda: SimpleNamespace(machine="aarch64"))
    monkeypatch.setattr(p.os, "geteuid", lambda: 501)
    monkeypatch.setattr(p.threading, "get_native_id", os.getpid)
    monkeypatch.setattr(p, "_linux_metadata_profile", lambda controls: controls.check())


@pytest.mark.parametrize("reason", ("other-kernel", "other-arch", "root", "sibling"))
def test_native_sampling_refuses_unsupported_owner_before_procfs(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None, reason: str,
) -> None:
    """仅核 caller leader，拒绝错误平台、执行身份或 sibling 本身。"""
    if reason == "other-kernel":
        monkeypatch.setattr(p, "sys", SimpleNamespace(platform="darwin"))
    elif reason == "other-arch":
        monkeypatch.setattr(p.os, "uname", lambda: SimpleNamespace(machine="x86_64"))
    elif reason == "root":
        monkeypatch.setattr(p.os, "geteuid", lambda: 0)
    else:
        monkeypatch.setattr(p.threading, "get_native_id", lambda: os.getpid() + 1)
    monkeypatch.setattr(p, "_linux_proc_root", lambda *_: pytest.fail("unexpected procfs access"))
    with pytest.raises(p._LinuxHostStoreClockSourceError, match=_UNPROVEN):
        p._sample_linux_host_store_clock_v1()


@pytest.mark.parametrize("offsets", (
    b"", _ZERO[:-1], _ZERO + b"\n", _ZERO.replace(b"monotonic", b"duplicate"),
    _ZERO.replace(b"           0", b"          +0"), _ZERO.replace(b"           0", b"           1"),
    _ZERO.replace(b"           0", b"          -0"), _ZERO[32:] + _ZERO[:32],
))
def test_narrow_native_observer_rejects_malformed_offsets(
    monkeypatch: pytest.MonkeyPatch, offsets: bytes,
) -> None:
    """原 64B 两行有序语法，故障偏移在采样之前被拒。"""
    monkeypatch.setattr(p, "_linux_observer_witness", lambda *_: 1)
    monkeypatch.setattr(p, "_linux_open_proc_slot", lambda *_args, **_kwargs: (1, None))
    monkeypatch.setattr(p, "_linux_open_proc_component", lambda *_args, **_kwargs: (1, None))
    monkeypatch.setattr(p, "_linux_proc_mount_id", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(p, "_linux_metadata_time_namespace", lambda *_args, **_kwargs: (1, 1))
    monkeypatch.setattr(p, "_linux_read_bounded", lambda *_: offsets)
    ck = p._LinuxHostStoreClockCheckpoint(os.getpid())
    with pytest.raises(p._LinuxTaskSourceError, match="^CLOCK_EPOCH_DRIFT$"):
        p._linux_host_store_clock_view([], 1, ck)


@pytest.mark.parametrize("fault", ("none", "held-dev", "held-namespace", "fresh-dev", "raw-clock"))
def test_native_rechecks_held_and_fresh_observation_after_clock_pair(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None, fault: str,
) -> None:
    """同 dev/ino 但不同 mount 或 ns 的错误在最终时钟返回前被发现。"""
    clocks: list[int] = []
    observed: list[int] = []
    opens: list[int] = []

    def root(_held: list[int], controls: p._LinuxCheckpoint) -> tuple[int, tuple[int, int]]:
        """返回当前 fixture 的连续根槽，偏移时使用另一 inode。"""
        controls.check()
        current = len(opens) + 1
        opens.append(current)
        return current, (5, 2 if current == 2 and fault == "fresh-dev" else 1)

    def view(_held: list[int], root_fd: int, controls: p._LinuxHostStoreClockCheckpoint) -> p._LinuxHostStoreClockView:
        """记录采样哪一实际入口，返回 synthetic mount/ns 观测。"""
        controls.check()
        observed.append(root_fd)
        ns = (9, 2) if len(observed) == 2 and fault == "held-namespace" else (9, 1)
        return p._LinuxHostStoreClockView(3, ns, _BOOT_A)

    def clock(clock_id: int) -> int:
        """记录实际时间调用并按 cut 使错误或 ns 整数返回。"""
        clocks.append(clock_id)
        if fault == "raw-clock":
            raise OSError(errno.EIO, "synthetic value must not escape")
        return 1700 if clock_id == p.time.CLOCK_REALTIME else 800

    monkeypatch.setattr(p, "_linux_proc_root", root)
    monkeypatch.setattr(p, "_linux_host_store_clock_view", view)
    monkeypatch.setattr(
        p, "_linux_require_procfs",
        lambda *_args, **_kwargs: SimpleNamespace(st_dev=5, st_ino=2 if fault == "held-dev" else 1),
    )
    monkeypatch.setattr(p.time, "clock_gettime_ns", clock)
    if fault == "none":
        assert p._sample_linux_host_store_clock_v1() == (_BOOT_A, 1700, 800)
        assert observed == [1, 1, 2]
    else:
        with pytest.raises(p._LinuxHostStoreClockSourceError, match=_UNPROVEN) as caught:
            p._sample_linux_host_store_clock_v1()
        assert caught.value.__cause__ is None
    assert clocks == ([p.time.CLOCK_REALTIME] if fault == "raw-clock" else [p.time.CLOCK_REALTIME, p.time.CLOCK_MONOTONIC])


def test_old_strict_open_rejects_cross_mount_before_either_clock(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None,
) -> None:
    """在原 fixed sys component 注入已原生观察的 EXDEV，保持 flags 和零时钟。"""
    names: list[str] = []

    def cross_mount(parent: int, name: str, flags: int) -> int:
        """只给原 sys 节点返回已经原生证实的跨挂载错误。"""
        assert parent == 9 and name == "sys"
        assert flags & os.O_NOFOLLOW and flags & os.O_CLOEXEC and flags & os.O_DIRECTORY
        names.append(name)
        raise OSError(errno.EXDEV, "synthetic cross-mount")

    monkeypatch.setattr(p, "_linux_proc_root", lambda *_: (9, (1, 1)))
    monkeypatch.setattr(p, "_linux_observer_witness", lambda *_: 1)
    monkeypatch.setattr(p, "_linux_open_proc_slot", lambda *_args, **_kwargs: (1, None))
    # 让原 boot reader 走严格 openat2，这里的 ns 与 offsets fixture 不需要 lookup。
    original_component = p._linux_open_proc_component

    def component(
        handles: list[int], parent: int, name: str, controls: p._LinuxCheckpoint, *, directory: bool, code: p._LinuxTaskCode,
    ) -> tuple[int, os.stat_result]:
        """前置 fixture 只替代 ns/offset 叶，固定 sys 仍走原 resolver。"""
        if name in ("ns", "timens_offsets"):
            return 1, os.stat_result((0,) * 10)
        return original_component(handles, parent, name, controls, directory=directory, code=code)

    monkeypatch.setattr(p, "_linux_open_proc_component", component)
    monkeypatch.setattr(p, "_linux_proc_mount_id", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(p, "_linux_metadata_time_namespace", lambda *_args, **_kwargs: (1, 1))
    monkeypatch.setattr(p, "_linux_read_bounded", lambda *_: _ZERO)
    monkeypatch.setattr(p, "_linux_openat2", cross_mount)
    monkeypatch.setattr(p.time, "clock_gettime_ns", lambda *_: pytest.fail("clock sampled on EXDEV"))
    with pytest.raises(p._LinuxHostStoreClockSourceError, match=_UNPROVEN):
        p._sample_linux_host_store_clock_v1()
    assert names == ["sys"]


def test_native_clock_overflow_closes_owned_fd_and_maps_upper_failure(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None,
) -> None:
    """原生 clock_gettime_ns 溢出时释放真实夹具 FD，不泄漏上层原值。"""
    opened: list[int] = []

    def root(held: list[int], controls: p._LinuxCheckpoint) -> tuple[int, tuple[int, int]]:
        """打开实际合成口并将 FD 登记在真实清理边界。"""
        controls.check()
        fd = os.open("/dev/null", os.O_RDONLY | os.O_CLOEXEC)
        opened.append(fd)
        held.append(fd)
        return fd, (1, 1)

    def overflow(clock_id: int) -> int:
        """记录第一个原生时钟调用触发代表性的 CPython 溢出。"""
        assert clock_id == p.time.CLOCK_REALTIME
        raise OverflowError("synthetic invalid native ns")

    monkeypatch.setattr(p, "_linux_proc_root", root)
    monkeypatch.setattr(p, "_linux_host_store_clock_view", lambda *_: p._LinuxHostStoreClockView(3, (4, 5), _BOOT_A))
    monkeypatch.setattr(p.time, "clock_gettime_ns", overflow)
    with pytest.raises(h.HostStoreWriterClockError, match=_UNPROVEN) as caught:
        h.HostStoreClockV1().sample()
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    assert len(opened) == 1
    with pytest.raises(OSError) as err:
        os.fstat(opened[0])
    assert err.value.errno == errno.EBADF


def test_same_vnode_different_mount_is_rejected_through_fdinfo_reader(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None,
) -> None:
    """保留原 view、实际 mnt_id 解析，替换唯一 fdinfo 夹具叶。"""
    roots: list[int] = []
    fdinfo_reads: list[tuple[int, str]] = []

    def root(_handles: list[int], controls: p._LinuxCheckpoint) -> tuple[int, tuple[int, int]]:
        """两次返回同 fs inode 的不同合成根 FD，模拟同 vnode 重挂。"""
        controls.check()
        opened = 90 + len(roots)
        roots.append(opened)
        return opened, (5, 7)

    def witness(_handles: list[int], root_fd: int, pid: int, tid: int, controls: p._LinuxCheckpoint) -> int:
        """证明观察夹具用当前 leader 的数字进程、线程再打开 fdinfo。"""
        controls.check()
        assert pid == tid == os.getpid()
        return root_fd + 10

    def slot(
        _handles: list[int], parent: int, name: str, controls: p._LinuxCheckpoint, *, directory: bool, code: p._LinuxTaskCode,
    ) -> tuple[int, os.stat_result]:
        """给每个根对应独立 fdinfo 槽，失败不放过 scope 参数。"""
        controls.check()
        assert directory and code == "PROCFS_DOMAIN_UNPROVEN"
        if name == "fdinfo":
            assert parent in (100, 101)
            return parent + 10, os.stat_result((0,) * 10)
        assert parent in (90, 91) and name == str(os.getpid())
        return parent + 50, os.stat_result((0,) * 10)

    def fdinfo(parent: int, name: str, controls: p._LinuxCheckpoint, *, code: p._LinuxTaskCode) -> bytes:
        """仅在对应当前 root 的 fdinfo 叶返回实际内核字段语法。"""
        controls.check()
        assert code == "PROCFS_DOMAIN_UNPROVEN"
        fdinfo_reads.append((parent, name))
        assert (parent, name) in ((110, "90"), (111, "91"))
        return b"pos:\t0\nflags:\t0100000\nmnt_id:\t" + (b"31\n" if parent == 110 else b"32\n")

    monkeypatch.setattr(p, "_linux_proc_root", root)
    monkeypatch.setattr(p, "_linux_require_procfs", lambda *_args, **_kwargs: SimpleNamespace(st_dev=5, st_ino=7))
    monkeypatch.setattr(p, "_linux_observer_witness", witness)
    monkeypatch.setattr(p, "_linux_open_proc_slot", slot)
    monkeypatch.setattr(p, "_linux_read_at", fdinfo)
    monkeypatch.setattr(p, "_linux_open_proc_component", lambda *_args, **_kwargs: (1, None))
    monkeypatch.setattr(p, "_linux_metadata_time_namespace", lambda *_args, **_kwargs: (1, 1))
    monkeypatch.setattr(p, "_linux_read_bounded", lambda *_: _ZERO)
    monkeypatch.setattr(p, "_linux_metadata_boot_id", lambda *_: "01234567-89ab-cdef-0123-456789abcdef")
    monkeypatch.setattr(p.time, "clock_gettime_ns", lambda *_: 1)
    with pytest.raises(p._LinuxHostStoreClockSourceError, match=_UNPROVEN):
        p._sample_linux_host_store_clock_v1()
    assert roots == [90, 91] and fdinfo_reads == [(110, "90"), (110, "90"), (111, "91")]


@pytest.mark.parametrize("boot_raw", (
    b"00000000-0000-0000-0000-000000000000\n",
    b"01234567-89ab-cdef-0123-456789abcdef",
    b"01234567-89ab-cdef-0123-456789abcde\xff\n",
    b"01234567-89ab-cdef-0123-456789abcdef\nextra",
))
def test_native_view_rejects_invalid_boot_using_shared_parser(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None, boot_raw: bytes,
) -> None:
    """真实共享 UUID parser 后仍拒绝语法合法的全零 boot。"""
    limits: list[int] = []

    def read(_fd: int, limit: int, controls: p._LinuxCheckpoint, _code: p._LinuxTaskCode) -> bytes:
        """前置零偏移之后，仅给 boot 原编码输入故障字节。"""
        controls.check()
        limits.append(limit)
        return _ZERO if limit == 64 else boot_raw

    monkeypatch.setattr(p, "_linux_proc_root", lambda *_: (9, (5, 7)))
    monkeypatch.setattr(p, "_linux_observer_witness", lambda *_: 1)
    monkeypatch.setattr(p, "_linux_open_proc_slot", lambda *_args, **_kwargs: (1, None))
    monkeypatch.setattr(p, "_linux_open_proc_component", lambda *_args, **_kwargs: (1, None))
    monkeypatch.setattr(p, "_linux_proc_mount_id", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(p, "_linux_metadata_time_namespace", lambda *_args, **_kwargs: (1, 1))
    monkeypatch.setattr(p, "_linux_read_bounded", read)
    monkeypatch.setattr(p.time, "clock_gettime_ns", lambda *_: pytest.fail("clock sampled with invalid boot"))
    with pytest.raises(p._LinuxHostStoreClockSourceError, match=_UNPROVEN):
        p._sample_linux_host_store_clock_v1()
    assert limits == [64, 128]


def test_scope_close_error_after_both_clocks_has_no_sample_or_leak(
    monkeypatch: pytest.MonkeyPatch, linux_fault_profile: None,
) -> None:
    """完成时钟和复验后实际关闭夹具 FD，再注入固定关闭失败。"""
    opened: list[int] = []
    clocks: list[int] = []
    real_close = p._linux_close_all

    def root(held: list[int], controls: p._LinuxCheckpoint) -> tuple[int, tuple[int, int]]:
        """两次打开各自真实合成 FD，登记在原 owner 清理范围。"""
        controls.check()
        fd = os.open("/dev/null", os.O_RDONLY | os.O_CLOEXEC)
        opened.append(fd)
        held.append(fd)
        return fd, (1, 1)

    def clock(clock_id: int) -> int:
        """两个原生样本边界都被调用，清理随后才报错。"""
        clocks.append(clock_id)
        return 1000

    def close(held: list[int], *, primary_failure: bool) -> None:
        """先走实际资源关闭，再准确注入原 close diagnostics。"""
        assert held == opened and len(held) == 2 and not primary_failure
        real_close(held, primary_failure=primary_failure)
        raise p._LinuxTaskSourceError("RESOURCE_CLOSE_FAILED")

    monkeypatch.setattr(p, "_linux_proc_root", root)
    monkeypatch.setattr(p, "_linux_require_procfs", lambda *_args, **_kwargs: SimpleNamespace(st_dev=1, st_ino=1))
    monkeypatch.setattr(p, "_linux_host_store_clock_view", lambda *_: p._LinuxHostStoreClockView(3, (4, 5), _BOOT_A))
    monkeypatch.setattr(p.time, "clock_gettime_ns", clock)
    monkeypatch.setattr(p, "_linux_close_all", close)
    with pytest.raises(h.HostStoreWriterClockError, match=_UNPROVEN) as caught:
        h.HostStoreClockV1().sample()
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    assert clocks == [p.time.CLOCK_REALTIME, p.time.CLOCK_MONOTONIC]
    for fd in opened:
        with pytest.raises(OSError) as err:
            os.fstat(fd)
        assert err.value.errno == errno.EBADF
