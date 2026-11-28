"""Fins 原生文件历史策略与版本记录的安全持久化 owner。

本模块只管理固定 workspace 下的 policy/record create-once 文件，不接触
任意调用方路径、SDK、凭证或 metadata schema。
"""

from __future__ import annotations

import asyncio
import errno
import os
import stat
import tempfile
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from dayu.fins.domain.file_history import (
    NativeFileVersionRecordV1,
    NativeFileVersionReference,
    NativeHistoryConflict,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryPolicy,
    decode_native_policy,
    decode_native_record,
    encode_native_policy,
    encode_native_record,
    native_policy_sha256,
    native_record_sha256,
)

_DAYU_DIRECTORY = ".dayu"
_HISTORY_DIRECTORY = "fins_history"
_HISTORY_VERSION = "v1"
_POLICIES_DIRECTORY = "policies"
_RECORDS_DIRECTORY = "records"
_OPERATIONS_DIRECTORY = "operations"
_POLICY_FILENAME_SUFFIX = ".json"
_RECORD_FILENAME_SUFFIX = ".json"
_MAX_HISTORY_FILE_BYTES = 65_536
_HISTORY_DIRECTORY_MODE = 0o700
_HISTORY_FILE_MODE = 0o600


def _is_control_flow_error(error: BaseException) -> bool:
    """判断异常是否代表取消或进程控制流。

    Args:
        error: 主操作或资源清理产生的异常。

    Returns:
        异常为取消、退出或中断控制流时为真。

    Raises:
        无。
    """

    return isinstance(
        error,
        (asyncio.CancelledError, GeneratorExit, KeyboardInterrupt, SystemExit),
    )


def _resolve_cleanup_error(
    primary_error: BaseException | None,
    cleanup_error: BaseException | None,
) -> None:
    """保留主异常优先级，仅在普通主错遇控制流清理错时传播清理错。

    Args:
        primary_error: 资源操作错误或原始控制流。
        cleanup_error: close阶段错误。

    Returns:
        无。

    Raises:
        BaseException: 无主错时传播清理错；普通主错遇控制流清理错时传播清理错。
    """

    if cleanup_error is None:
        return
    if primary_error is None:
        raise cleanup_error
    if not _is_control_flow_error(primary_error) and _is_control_flow_error(cleanup_error):
        cleanup_error.add_note("native history operation failed before cleanup control flow")
        raise cleanup_error
    primary_error.add_note("native history cleanup also failed")


class NativeHistoryRecordStore:
    """绑定单个 workspace/repository 的原生历史记录目录。

    Args:
        workspace_root: Fins workspace 根目录。
        policy: 当前部署冻结的策略与 repository/store 身份。
        create_directories: 为真时安全建立固定目录；为假时禁止创建且拒绝发布。

    Returns:
        无。

    Raises:
        NativeHistoryError: 固定目录不安全或创建失败时抛出。
        OSError: 底层文件系统操作失败时原样抛出。
    """

    def __init__(
        self,
        workspace_root: Path,
        policy: NativeHistoryPolicy,
        *,
        create_directories: bool,
    ) -> None:
        """绑定固定history root，并按模式安全建立目录。

        Args:
            workspace_root: Fins workspace 根目录。
            policy: 当前部署冻结的策略与repository/store身份。
            create_directories: 是否允许建立固定history目录。

        Returns:
            无。

        Raises:
            NativeHistoryError: history路径存在身份或权限问题时抛出。
            OSError: 目录创建或检查失败时抛出。
        """

        self._workspace_root = workspace_root.resolve()
        self._policy = policy
        self._create_directories = create_directories
        self._root = (
            self._workspace_root / _DAYU_DIRECTORY / _HISTORY_DIRECTORY / _HISTORY_VERSION / str(policy.repository_id)
        )
        if create_directories:
            self._ensure_directory_chain(self._root / _POLICIES_DIRECTORY)
            self._ensure_directory_chain(self._root / _RECORDS_DIRECTORY)
            self._ensure_directory_chain(self._root / _OPERATIONS_DIRECTORY)
        else:
            self._validate_existing_directory_chain(self._root)

    def publish_policy_once(self, policy: NativeHistoryPolicy) -> str:
        """以 create-once 语义发布当前 owner 的 canonical policy。

        Args:
            policy: 必须与构造时冻结的完整策略相同。

        Returns:
            canonical policy 的域分离 SHA-256。

        Raises:
            NativeHistoryError: 发布被禁止、策略不匹配或首次绑定冲突时抛出。
            OSError: durable 文件操作失败时抛出。
        """

        self._require_publish_enabled()
        if policy != self._policy:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        payload = encode_native_policy(policy)
        target = self._policy_path(policy.policy_id)
        self._publish_once(target, payload)
        return native_policy_sha256(policy)

    def publish_record_once(
        self,
        record: NativeFileVersionRecordV1,
    ) -> NativeFileVersionReference:
        """以 create-once 语义发布与当前部署策略绑定的版本记录。

        Args:
            record: 原生文件版本记录。

        Returns:
            指向首次绑定记录的无路径引用。

        Raises:
            NativeHistoryError: 发布被禁止或记录身份不匹配时抛出。
            NativeHistoryConflict: 同一文件版本 UUID 已绑定不同字节时抛出。
            OSError: durable 文件操作失败时抛出。
        """

        self._require_publish_enabled()
        if not self._record_matches_current_policy(record):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        # 必须以磁盘上的完整canonical policy决定是否接受record，不能只验证当前owner内存值。
        durable_policy = self.read_policy(record.policy_id)
        if (
            durable_policy != self._policy
            or encode_native_policy(durable_policy) != encode_native_policy(self._policy)
            or native_policy_sha256(durable_policy) != record.policy_sha256
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        payload = encode_native_record(record)
        record_hash = native_record_sha256(record)
        self._publish_once(self._record_path(record.file_version_id), payload)
        return NativeFileVersionReference(
            repository_id=record.repository_id,
            file_version_id=record.file_version_id,
            record_sha256=record_hash,
        )

    def read_policy(self, policy_id: UUID) -> NativeHistoryPolicy:
        """读取并验证固定目录中的历史 policy。

        Args:
            policy_id: 目标 policy 的 UUID。

        Returns:
            与当前 repository/store/endpoint/region/bucket binding 相同的策略。

        Raises:
            NativeHistoryError: 文件缺失、身份冲突或内容非法时抛出。
            OSError: 文件系统读取失败时抛出。
        """

        if not isinstance(policy_id, UUID) or policy_id.int == 0:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        payload = self._read_bounded_file(self._policy_path(policy_id))
        policy = decode_native_policy(payload)
        if policy.policy_id != policy_id or not self._policy_binding_matches(policy):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        if encode_native_policy(policy) != payload:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        return policy

    def read_record(
        self,
        reference: NativeFileVersionReference,
    ) -> NativeFileVersionRecordV1:
        """按无路径引用读取并交叉验证 record、policy 与内容身份。

        Args:
            reference: 已发布的 repository/file-version/hash 引用。

        Returns:
            与引用和历史 policy 完全绑定的版本记录。

        Raises:
            NativeHistoryError: 引用身份错误、文件缺失或持久内容不匹配时抛出。
            OSError: 文件系统读取失败时抛出。
        """

        if (
            not isinstance(reference, NativeFileVersionReference)
            or reference.repository_id != self._policy.repository_id
            or reference.file_version_id.int == 0
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        payload = self._read_bounded_file(self._record_path(reference.file_version_id))
        record = decode_native_record(payload)
        if (
            encode_native_record(record) != payload
            or record.file_version_id != reference.file_version_id
            or record.repository_id != reference.repository_id
            or native_record_sha256(record) != reference.record_sha256
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        policy = self.read_policy(record.policy_id)
        if (
            record.repository_id != policy.repository_id
            or record.store_id != policy.store_id
            or record.policy_sha256 != native_policy_sha256(policy)
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        return record

    def _require_publish_enabled(self) -> None:
        """拒绝在no-create/read-only owner上执行任何发布。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 当前owner禁止发布时抛出。
        """

        if not self._create_directories:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)

    def _record_matches_current_policy(self, record: NativeFileVersionRecordV1) -> bool:
        """检查记录是否绑定当前冻结策略，而不改写记录字段。

        Args:
            record: 待验证记录。

        Returns:
            所有部署身份字段匹配时为真。

        Raises:
            无。
        """

        return (
            record.repository_id == self._policy.repository_id
            and record.store_id == self._policy.store_id
            and record.policy_id == self._policy.policy_id
            and record.policy_sha256 == native_policy_sha256(self._policy)
        )

    def _policy_binding_matches(self, policy: NativeHistoryPolicy) -> bool:
        """验证历史策略和当前owner拥有相同的持久endpoint binding。

        Args:
            policy: 已解码历史策略。

        Returns:
            repository/store/endpoint/region/bucket均匹配时为真。

        Raises:
            无。
        """

        return (
            policy.repository_id == self._policy.repository_id
            and policy.store_id == self._policy.store_id
            and policy.endpoint_url == self._policy.endpoint_url
            and policy.region == self._policy.region
            and policy.bucket == self._policy.bucket
        )

    def _policy_path(self, policy_id: UUID) -> Path:
        """生成固定policies目录中的UUID文件路径。

        Args:
            policy_id: 已校验策略UUID。

        Returns:
            由固定root和policy UUID构成的路径。

        Raises:
            无。
        """

        return self._root / _POLICIES_DIRECTORY / f"{policy_id}{_POLICY_FILENAME_SUFFIX}"

    def _record_path(self, file_version_id: UUID) -> Path:
        """生成固定records目录中的UUID文件路径。

        Args:
            file_version_id: 已校验文件版本UUID。

        Returns:
            由固定root和文件版本UUID构成的路径。

        Raises:
            无。
        """

        return self._root / _RECORDS_DIRECTORY / f"{file_version_id}{_RECORD_FILENAME_SUFFIX}"

    def _publish_once(self, target: Path, payload: bytes) -> None:
        """以同目录临时文件与硬链接原子建立首次绑定。

        Args:
            target: 固定owner目录内的最终文件路径。
            payload: 已canonical编码的完整policy或record字节。

        Returns:
            无。

        Raises:
            NativeHistoryConflict: 已存在的首次绑定字节不同时抛出。
            NativeHistoryError: 已存在文件不安全或内容无效时抛出。
            OSError: 写入、fsync、link、unlink或close失败时抛出。
        """

        self._validate_existing_directory_chain(target.parent)
        temp_path: Path | None = None
        stream: BinaryIO | None = None
        primary_error: BaseException | None = None
        try:
            # 先建立owner槽与finally，再出生stream；赋值后到helper前也受外层保护。
            temp_path, stream = self._open_private_temp(target.parent, target.name)
            if temp_path is None or stream is None:
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            self._write_and_close_temp(stream, payload)
            try:
                os.link(temp_path, target, follow_symlinks=False)
            except FileExistsError:
                existing = self._read_bounded_file(target)
                if existing != payload:
                    raise NativeHistoryConflict()
                self._fsync_directory(target.parent)
                self._unlink_temp_and_sync(temp_path, target.parent)
                return
            self._fsync_directory(target.parent)
            self._unlink_temp_and_sync(temp_path, target.parent)
        except BaseException as exc:
            primary_error = exc
        finally:
            cleanup_error: BaseException | None = None
            if stream is not None:
                try:
                    # 外层再次确认流已关闭，覆盖打开返回后到内部写入helper之间的异常窗口。
                    stream.close()
                except BaseException as exc:
                    cleanup_error = exc
            _resolve_cleanup_error(primary_error, cleanup_error)
        if primary_error is not None:
            # 留下temp/final作为可重查证据；不因清理失败覆盖首发异常。
            raise primary_error

    @staticmethod
    def _open_private_temp(directory: Path, target_name: str) -> tuple[Path, BinaryIO]:
        """在目标目录内创建0600临时文件并返回已打开流。

        Args:
            directory: 已验证固定owner目录。
            target_name: 最终文件名，用作临时前缀。

        Returns:
            临时路径及其二进制写入流。

        Raises:
            OSError: 临时文件创建或fd包装失败时抛出。
        """

        descriptor: int | None = None
        temp_path: Path | None = None
        stream: BinaryIO | None = None
        primary_error: BaseException | None = None
        try:
            descriptor, raw_path = tempfile.mkstemp(
                prefix=f".{target_name}.",
                suffix=".tmp",
                dir=directory,
            )
            temp_path = Path(raw_path)
            stream = os.fdopen(descriptor, "wb", closefd=True)
            descriptor = None
        except BaseException as exc:
            primary_error = exc
        finally:
            cleanup_error: BaseException | None = None
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except BaseException as exc:
                    cleanup_error = exc
            _resolve_cleanup_error(primary_error, cleanup_error)
        if primary_error is not None:
            raise primary_error
        if temp_path is None or stream is None:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        return temp_path, stream

    @staticmethod
    def _write_and_close_temp(stream: BinaryIO, payload: bytes) -> None:
        """完整写入候选字节、fsync并确认文件流成功关闭。

        Args:
            stream: 同目录临时文件流。
            payload: 已canonical编码的完整文件字节。

        Returns:
            无。

        Raises:
            OSError: 写入、fsync或关闭失败时抛出。
            BaseException: 主操作或清理产生取消/控制流时按固定优先级传播。
        """

        primary_error: BaseException | None = None
        try:
            try:
                written = stream.write(payload)
                if written != len(payload):
                    raise OSError("native history temporary write was incomplete")
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException as exc:
                primary_error = exc
        finally:
            cleanup_error: BaseException | None = None
            try:
                stream.close()
            except BaseException as exc:
                cleanup_error = exc
            _resolve_cleanup_error(primary_error, cleanup_error)
        if primary_error is not None:
            raise primary_error

    def _read_bounded_file(self, path: Path) -> bytes:
        """安全打开owner文件，检查UID/regular-file并读到有界EOF及成功关闭。

        Args:
            path: 由本owner固定root生成的policy/record路径。

        Returns:
            完整EOF前读到的最多65,536字节。

        Raises:
            NativeHistoryError: 文件缺失、类型/owner/权限错误或超限时抛出。
            OSError: 打开、读取或成功路径关闭失败时抛出。
        """

        self._validate_existing_directory_chain(path.parent)
        descriptor: int | None = None
        primary_error: BaseException | None = None
        payload: bytes | None = None
        try:
            try:
                descriptor = os.open(
                    path,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                )
            except FileNotFoundError as exc:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD) from exc
                raise
            file_stat = os.fstat(descriptor)
            if (
                not stat.S_ISREG(file_stat.st_mode)
                or file_stat.st_uid != os.getuid()
                or stat.S_IMODE(file_stat.st_mode) != _HISTORY_FILE_MODE
            ):
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            chunks: list[bytes] = []
            total = 0
            while total <= _MAX_HISTORY_FILE_BYTES:
                chunk = os.read(
                    descriptor,
                    min(8192, _MAX_HISTORY_FILE_BYTES + 1 - total),
                )
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            if total > _MAX_HISTORY_FILE_BYTES:
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            payload = b"".join(chunks)
        except BaseException as exc:
            primary_error = exc
        finally:
            cleanup_error: BaseException | None = None
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except BaseException as exc:
                    cleanup_error = exc
            _resolve_cleanup_error(primary_error, cleanup_error)
        if primary_error is not None:
            raise primary_error
        if payload is None:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        return payload

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        """fsync并成功关闭目录句柄。

        Args:
            directory: 已验证父目录。

        Returns:
            无。

        Raises:
            OSError: 目录打开、fsync或关闭失败时抛出。
        """

        descriptor: int | None = None
        primary_error: BaseException | None = None
        try:
            descriptor = os.open(
                directory,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            )
            os.fsync(descriptor)
        except BaseException as exc:
            primary_error = exc
        finally:
            cleanup_error: BaseException | None = None
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except BaseException as exc:
                    cleanup_error = exc
            _resolve_cleanup_error(primary_error, cleanup_error)
        if primary_error is not None:
            raise primary_error

    def _unlink_temp_and_sync(self, temp_path: Path, directory: Path) -> None:
        """移除成功链接后的临时名，再持久化目录变化。

        Args:
            temp_path: 已成功硬链接到final的临时名。
            directory: 临时名和final所在父目录。

        Returns:
            无。

        Raises:
            OSError: unlink或目录fsync/close失败时抛出。
        """

        temp_path.unlink()
        self._fsync_directory(directory)

    def _ensure_directory_chain(self, target: Path) -> None:
        """逐段安全创建固定owner目录，并校验owner、类型和权限。

        Args:
            target: 固定root下的目标目录。

        Returns:
            无。

        Raises:
            NativeHistoryError: 既有路径不是当前owner私有目录时抛出。
            OSError: mkdir或lstat失败时抛出。
        """

        relative = target.relative_to(self._workspace_root)
        current = self._workspace_root
        self._validate_directory(current, require_private=False)
        for part in relative.parts:
            current = current / part
            try:
                directory_mode = 0o777 if part == _DAYU_DIRECTORY else _HISTORY_DIRECTORY_MODE
                current.mkdir(mode=directory_mode)
            except FileExistsError:
                pass
            self._validate_directory(
                current,
                require_private=part != _DAYU_DIRECTORY,
            )
            # 同时持久化新建项和并发方可能刚创建但尚未sync的目录项。
            self._fsync_directory(current.parent)

    def _validate_existing_directory_chain(self, target: Path) -> None:
        """验证固定路径的已有目录均为安全目录，遇首个缺失层停止。

        Args:
            target: 固定root下的目标目录。

        Returns:
            无。

        Raises:
            NativeHistoryError: 既有目录身份、类型或权限不合法时抛出。
            OSError: workspace根目录检查失败时抛出。
        """

        relative = target.relative_to(self._workspace_root)
        current = self._workspace_root
        self._validate_directory(current, require_private=False)
        for part in relative.parts:
            current = current / part
            try:
                self._validate_directory(
                    current,
                    require_private=part != _DAYU_DIRECTORY,
                )
            except FileNotFoundError:
                return

    @staticmethod
    def _validate_directory(path: Path, *, require_private: bool) -> None:
        """检查目录为当前UID拥有的真实目录，history目录权限为0700。

        Args:
            path: 单级目录路径。
            require_private: 是否要求0700权限。

        Returns:
            无。

        Raises:
            FileNotFoundError: 目录不存在时抛出。
            NativeHistoryError: 路径不是当前用户拥有的合规目录时抛出。
            OSError: lstat失败时抛出。
        """

        try:
            directory_stat = path.lstat()
        except FileNotFoundError:
            raise
        if (
            not stat.S_ISDIR(directory_stat.st_mode)
            or directory_stat.st_uid != os.getuid()
            or (require_private and stat.S_IMODE(directory_stat.st_mode) != _HISTORY_DIRECTORY_MODE)
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
