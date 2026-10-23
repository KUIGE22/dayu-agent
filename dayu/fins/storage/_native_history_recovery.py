"""原生读取恢复的强 owner、扁平累计组和直接完成关联。

本模块只管理同 core 的实际执行身份；磁盘 RESERVED 本身不会生成恢复许可。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING
from uuid import UUID

from dayu.fins.domain.document_models import BatchToken
from dayu.fins.domain.file_history import (
    NativeHistoryConflict,
    NativeHistoryOperationV1,
    NativeReadAttempt,
    NativeReadBudget,
    NativeReadOutcome,
    NativeReadReservation,
    NativeVersionReadSpec,
)
from .s3_native_versions import _NativeReadExecution
from .writer_lease import WriterLease, _NativeOuterFrame

if TYPE_CHECKING:
    from ._fs_storage_infra import _FsStorageInfra
    from .native_history_journal import NativeHistoryJournalStore, _ReadIssuance
    from .s3_file_store import S3FileStore


class _PendingPhase(Enum):
    """单次恢复发行许可的不可逆阶段。"""

    WAITING = "WAITING_RETIREMENT"
    READY = "READY"
    RESERVING = "RESERVING"
    REPLACED = "REPLACED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class _NativeRetiredReadMember:
    """同进程真实 execution 与 outer frame 的强引用；不是可序列化证明。"""

    attempt: NativeReadAttempt
    issuance: _ReadIssuance
    execution: _NativeReadExecution
    frame: _NativeOuterFrame


@dataclass(frozen=True, slots=True)
class _OSRetiredReadMember:
    """新 OS acquisition 下的持久旧项，不伪造旧 budget、execution 或 frame。"""

    attempt: NativeReadAttempt
    spec: NativeVersionReadSpec
    acquisition: WriterLease
    recovery_owner: _NativeReadRecoveryState


_RetiredMember = _NativeRetiredReadMember | _OSRetiredReadMember


@dataclass(frozen=True, slots=True)
class _NativeRetiredLink:
    """一个旧 RESERVED 直接关联实际耐久 COMPLETE 的全部来源。"""

    member: _RetiredMember
    completed_read_id: UUID
    spec: NativeVersionReadSpec


@dataclass(slots=True)
class _NativeReadRecoveryGroup:
    """同一 selector/spec 的有界扁平累计组。"""

    members: tuple[_RetiredMember, ...]
    spec: NativeVersionReadSpec
    phase: _PendingPhase = _PendingPhase.WAITING


@dataclass(slots=True)
class _NativeActiveRead:
    """一次 durable issuance 的实际调用槽；同 core 至多一个。"""

    expected: NativeHistoryOperationV1
    read_id: UUID
    budget: NativeReadBudget
    reservation: NativeReadReservation
    execution: _NativeReadExecution
    issuance: _ReadIssuance
    frame: _NativeOuterFrame
    entered: bool = False


@dataclass(slots=True)
class _NativeRecoveryTransfer:
    """转交完成前保留 source、candidate 和当前执行的强锚。"""

    source: _NativeReadRecoveryGroup | None
    current: _NativeActiveRead
    previous: dict[UUID, _NativeRetiredLink]
    candidate_group: _NativeReadRecoveryGroup | None = None
    candidate_links: dict[UUID, _NativeRetiredLink] | None = None


@dataclass(slots=True)
class _NativeReadRecoveryState:
    """实际 batch 或统一 scheduler 的唯一恢复 owner。"""

    core: _FsStorageInfra
    token: BatchToken | None
    operation_id: str
    journal: NativeHistoryJournalStore
    lease: WriterLease
    store: S3FileStore
    active: _NativeActiveRead | None = None
    group: _NativeReadRecoveryGroup | None = None
    continuation: dict[UUID, _NativeRetiredLink] = field(default_factory=dict)
    os_retired_backlog: list[_NativeReadRecoveryGroup] = field(default_factory=list)
    transfer: _NativeRecoveryTransfer | None = None
    blocked: bool = False
    recovery_state_lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    expected: NativeHistoryOperationV1 | None = None

    def _require_binding(self, expected: NativeHistoryOperationV1) -> None:
        """每次准入重新核真实 core/lease/journal 和当前 outer guard。

        Args:
            expected: 本次完整 durable operation。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 身份、owner 状态或 active token 不符。
        """
        if self.blocked or expected.operation_id != self.operation_id:
            raise NativeHistoryConflict()
        if self.lease is not self.core._native_lease or self.store is not self.core._native_store():
            raise NativeHistoryConflict()
        self.lease._current_native_outer_frame()
        self.core._require_native_journal_owner(self.journal)
        if self.token is not None and self.core._active_batches.get(self.token.ticker) is not self.token:
            raise NativeHistoryConflict()

    def _member_retired(self, member: _RetiredMember) -> bool:
        """只读取实际 owner 的退出终点，绝不根据 PID 或 JSON 推断。

        Args:
            member: 组中原项。
        Returns:
            该具体来源已真实退役时为真。
        Raises:
            NativeHistoryConflict: OS 来源不属于本次恢复 acquisition。
        """
        if isinstance(member, _OSRetiredReadMember):
            if member.acquisition is not self.lease or member.recovery_owner is not self or self.token is not None:
                raise NativeHistoryConflict()
            return True
        return (
            member.execution.recoverable_no_response
            and member.frame.exited
            and self.lease._current_native_outer_frame() is not member.frame
        )

    def begin_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        budget: NativeReadBudget,
        reservation: NativeReadReservation,
        execution: _NativeReadExecution,
        issuance: _ReadIssuance,
    ) -> None:
        """在唯一 GET 前强持原 issuance、execution 与真实 frame。

        Args:
            expected: reserve 已耐久返回的完整值。
            read_id: 本次读取 UUID。
            budget: 原预算对象。
            reservation: 原预留对象。
            execution: 本次唯一执行 owner。
            issuance: 同 journal 原私有发行。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 有在途调用或任何实际绑定不同。
        """
        self._require_binding(expected)
        with self.recovery_state_lock:
            if (
                self.active is not None
                or execution.store is not self.store
                or issuance.budget is not budget
                or issuance.reservation is not reservation
                or execution.budget is not budget
                or execution.reservation is not reservation
                or execution.spec != issuance.spec
            ):
                raise NativeHistoryConflict()
            self.active = _NativeActiveRead(
                expected, read_id, budget, reservation, execution, issuance, self.lease._current_native_outer_frame()
            )
            self.expected = expected

    def park(self, expected: NativeHistoryOperationV1, read_id: UUID, execution: _NativeReadExecution) -> None:
        """以强锚原子追加本次真实窄无响应，旧累计组一直可达。

        Args:
            expected: 原 reserve 全快照。
            read_id: 实际当前读取。
            execution: 已退出的真实 owner。
        Returns:
            无。
        Raises:
            BaseException: 任一校验或转交失败；全部强引用保持 BLOCKED。
        """
        self._require_binding(expected)
        with self.recovery_state_lock:
            active = self.active
            if (
                active is None
                or active.read_id != read_id
                or active.execution is not execution
                or active.expected != expected
                or not execution.recoverable_no_response
            ):
                raise NativeHistoryConflict()
            self.transfer = _NativeRecoveryTransfer(self.group, active, self.continuation)
            try:
                previous = self.group
                if previous is not None and (
                    previous.phase is not _PendingPhase.REPLACED or previous.spec != execution.spec
                ):
                    raise NativeHistoryConflict()
                members = () if previous is None else previous.members
                if any(item.attempt.ordinal == active.issuance.attempt.ordinal for item in members):
                    raise NativeHistoryConflict()
                member = _NativeRetiredReadMember(active.issuance.attempt, active.issuance, execution, active.frame)
                candidate = _NativeReadRecoveryGroup(members + (member,), execution.spec)
                self.transfer.candidate_group = candidate
                self.group = candidate
                self.active = None
                self.expected = expected
                self.transfer = None
            except BaseException:
                self.blocked = True
                if self.group is not None:
                    self.group.phase = _PendingPhase.BLOCKED
                raise

    def prepare_resume(self, expected: NativeHistoryOperationV1) -> NativeVersionReadSpec:
        """整组真退役后消耗一次新发行许可；无成功项的累计组也合法。

        Args:
            expected: 与 park 保存的全值一致的 fresh 快照。
        Returns:
            固定组的精确版本 spec。
        Raises:
            NativeHistoryConflict: 未退役、重入、被修改或有在途调用。
        """
        self._require_binding(expected)
        with self.recovery_state_lock:
            group = self.group
            if (
                group is None
                or self.active is not None
                or self.expected != expected
                or group.phase not in {_PendingPhase.WAITING, _PendingPhase.READY}
                or not all(self._member_retired(item) for item in group.members)
            ):
                raise NativeHistoryConflict()
            group.phase = _PendingPhase.RESERVING
            return group.spec

    def validate_reserved(self, expected: NativeHistoryOperationV1, *, resuming: bool) -> None:
        """逐项检查所有旧 RESERVED 的直接完成或本次实际恢复来源。

        Args:
            expected: 完整持久列表。
            resuming: 私有恢复入口当前是否正消费组许可。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 任一陌生或未完成退出的旧项。
        """
        self._require_binding(expected)
        grouped = {} if self.group is None else {m.attempt.read_id: m for m in self.group.members}
        backlog = {m.attempt.read_id: m for g in self.os_retired_backlog for m in g.members}
        for attempt in expected.read_attempts:
            if attempt.outcome is NativeReadOutcome.FAILED:
                raise NativeHistoryConflict()
            if attempt.outcome is not NativeReadOutcome.RESERVED:
                continue
            spec = self.journal._native_spec_for_attempt(expected, attempt)
            link = self.continuation.get(attempt.read_id)
            if link is not None:
                completed = next((v for v in expected.read_attempts if v.read_id == link.completed_read_id), None)
                if (
                    link.member.attempt != attempt
                    or link.spec != spec
                    or (
                        link.member.spec if isinstance(link.member, _OSRetiredReadMember) else link.member.issuance.spec
                    )
                    != spec
                    or not self._member_retired(link.member)
                    or completed is None
                    or completed.outcome is not NativeReadOutcome.COMPLETE
                    or completed.ordinal <= attempt.ordinal
                    or completed.actual_received_bytes != spec.byte_length
                    or (completed.target_id, completed.file_reference) != (attempt.target_id, attempt.file_reference)
                ):
                    raise NativeHistoryConflict()
                continue
            member = grouped.get(attempt.read_id)
            if (
                resuming
                and member is not None
                and self.group is not None
                and self.group.phase is _PendingPhase.RESERVING
            ):
                if (
                    member.attempt != attempt
                    or not self._member_retired(member)
                    or self.group.spec != spec
                    or (member.spec if isinstance(member, _OSRetiredReadMember) else member.issuance.spec) != spec
                ):
                    raise NativeHistoryConflict()
                continue
            member = backlog.get(attempt.read_id)
            if (
                resuming
                and isinstance(member, _OSRetiredReadMember)
                and member.spec == spec
                and self._member_retired(member)
            ):
                continue
            raise NativeHistoryConflict()
        if not resuming and self.os_retired_backlog:
            raise NativeHistoryConflict()

    def reserved(self, expected: NativeHistoryOperationV1) -> None:
        """新 ordinal 耐久后永久撤销旧 pending 发行许可。

        Args:
            expected: 新 reserve 已耐久快照。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 本次不在真实 RESERVING。
        """
        with self.recovery_state_lock:
            if self.group is None or self.group.phase is not _PendingPhase.RESERVING:
                raise NativeHistoryConflict()
            self.group.phase = _PendingPhase.REPLACED
            self.expected = expected

    def complete(self, expected: NativeHistoryOperationV1, read_id: UUID, execution: _NativeReadExecution) -> None:
        """实际成功耐久后把整组直接关联该次 COMPLETE，并保全其它组。

        Args:
            expected: 成功终结已耐久后的全快照。
            read_id: 本次实际成功读取 UUID。
            execution: 原 active 实际 owner。
        Returns:
            无。
        Raises:
            BaseException: 验证或 merge 失败则 BLOCKED 强持全部来源。
        """
        self._require_binding(expected)
        with self.recovery_state_lock:
            active = self.active
            if (
                active is None
                or active.read_id != read_id
                or active.execution is not execution
                or not execution.exited
                or execution.failed
                or not execution.resources_closed
            ):
                raise NativeHistoryConflict()
            group = self.group
            if group is None:
                self.active = None
                self.expected = expected
                return
            self.transfer = _NativeRecoveryTransfer(group, active, self.continuation)
            try:
                completed = next((item for item in expected.read_attempts if item.read_id == read_id), None)
                if (
                    group.phase is not _PendingPhase.REPLACED
                    or group.spec != execution.spec
                    or completed is None
                    or completed.outcome is not NativeReadOutcome.COMPLETE
                    or completed.actual_received_bytes != execution.spec.byte_length
                ):
                    raise NativeHistoryConflict()
                candidate = dict(self.continuation)
                for member in group.members:
                    if (
                        not self._member_retired(member)
                        or member.attempt.read_id in candidate
                        or member.attempt.ordinal >= completed.ordinal
                        or (member.attempt.target_id, member.attempt.file_reference)
                        != (completed.target_id, completed.file_reference)
                        or member.attempt not in expected.read_attempts
                    ):
                        raise NativeHistoryConflict()
                    candidate[member.attempt.read_id] = _NativeRetiredLink(member, read_id, execution.spec)
                self.transfer.candidate_links = candidate
                self.continuation = candidate
                self.group = None
                self.active = None
                self.expected = expected
                self.transfer = None
            except BaseException:
                self.blocked = True
                raise
