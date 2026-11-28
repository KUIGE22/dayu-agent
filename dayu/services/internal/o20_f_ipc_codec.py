"""O20 F 专用纯候选分帧与 origin 元数据；不执行存储、认证或业务调用。

本模块只解释固定候选数据。完整字节、类型、摘要和声明覆盖均不证明
G1 可信交付、G2 实际历史闭包或 G3 部署资格；只读观察永远不声称耐久。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum
from hashlib import sha256
import json
import re
from typing import Literal, NoReturn, TypeAlias
from uuid import UUID

JsonValue: TypeAlias = None | bool | int | str | list['JsonValue'] | dict[str, 'JsonValue']
JsonMap: TypeAlias = dict[str, JsonValue]
_MAGIC = b'DO20FIPC'
_VERSION = 1
_HEADER = 30
_PARENT = 88
# 候选 F 与原定义 wrapper 的字节上限：F 编码、解码与存储共享的唯一真源。
F_MAX_BYTES = 271796
WRAPPER_MAX_BYTES = 131072
_MANIFEST_MAX = 65536
_ITEM_MAX = 256
_ITEM_BYTES_MAX = 16777216
_TOTAL_BYTES_MAX = 67108864
_I64_MAX = (1 << 63) - 1
_U32_MAX = (1 << 32) - 1
_I32_MIN, _I32_MAX = -(1 << 31), (1 << 31) - 1
_REQUEST_MAX = _PARENT + 4 + F_MAX_BYTES
_PUT_RESPONSE_MAX = 1 + _PARENT + 4 + F_MAX_BYTES + 64
_LOAD_RESPONSE_MAX = _PARENT + 4 + F_MAX_BYTES + 4 + _MANIFEST_MAX + 64
_HEX = re.compile(r'[0-9a-f]{64}')
_SCHEMA = 'DAYU_O20_F_ORIGIN_ARCHIVE_V1'


class CandidateCodecError(ValueError):
    """固定候选语法或数据不符；不携带原始 F、路径或凭据。"""


class FrameKind(IntEnum):
    """封闭的请求、观察回复及错误帧种类。"""
    PUT = 1
    LOAD = 2
    PUT_RESULT = 0x81
    LOAD_OBSERVATION = 0x82
    ERROR = 0xFF


class PublicationDisposition(IntEnum):
    """本次 put 的候选字段；codec 不执行也不证明其屏障。"""
    CREATED_CANDIDATE_DURABLE = 1
    EQUAL_CANDIDATE_DURABLE = 2


class ErrorReason(IntEnum):
    """有限错误码；UNKNOWN 不升级成成功。"""
    INPUT_INVALID = 1
    SCOPE_DENIED = 2
    MISSING = 3
    CONFLICT = 4
    ORIGIN_MISSING = 5
    ORIGIN_INVALID = 6
    SOURCE_INTEGRITY = 7
    PUBLICATION_UNKNOWN = 8
    RESOURCE = 9
    TRANSPORT = 10
    INCOMPLETE = 11


class ErrorPhase(IntEnum):
    """失败的有限已观察阶段，不补造底层瞬时事实。"""
    FRAME = 1
    AUTH = 2
    ORIGIN = 3
    TEMP = 4
    CLAIM = 5
    FILE = 6
    PARENT = 7
    READBACK = 8
    REPLY = 9


class NamedFinalObservation(IntEnum):
    """只有明确观察才能报告存在或缺失。"""
    UNKNOWN = 0
    ABSENT = 1
    PRESENT = 2


class OriginRole(str, Enum):
    """origin 声明的八种材料角色，角色名本身不认证来源。"""
    INSTALL_LEDGER = 'INSTALL_LEDGER'
    ADMISSION = 'ADMISSION'
    JOB_GRANT = 'JOB_GRANT'
    ADMISSION_BOOTSTRAP = 'ADMISSION_BOOTSTRAP'
    HOST_INSTALL = 'HOST_INSTALL'
    AUTHENTICATED_DELIVERY = 'AUTHENTICATED_DELIVERY'
    HISTORY_CLOSURE = 'HISTORY_CLOSURE'
    DEFINER_WRAPPER = 'DEFINER_WRAPPER'


class DefinitionOperation(str, Enum):
    """沿用原三种定义操作名称，不改变原 transform 顺序。"""
    INITIALIZE = 'ADMIN_INITIALIZE_OR_VERIFY_V3'
    REWRITE = 'ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1'
    STRIP = 'ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1'


class HistorySource(str, Enum):
    """原选中 A0 的物理类别，非当前重新观察。"""
    LIVE = 'LIVE'
    SEALED = 'SEALED'


def _require(condition: bool, reason: str) -> None:
    """参数为谓词/固定诊断；返回空；不符抛 CandidateCodecError。"""
    if not condition:
        raise CandidateCodecError(reason)


def _integer(value: int, lower: int, upper: int) -> int:
    """参数为精确整数及闭界；返回原整数；bool/越界抛候选错误。"""
    _require(type(value) is int and lower <= value <= upper, 'integer range/type')
    return value


def _bytes(value: bytes, lower: int, upper: int) -> bytes:
    """参数为原 bytes 及长度闭界；返回原文；错类型/长度抛候选错误。"""
    _require(type(value) is bytes and lower <= len(value) <= upper, 'bytes range/type')
    return value


def _uuid_value(value: UUID) -> UUID:
    """参数为非零 UUID；返回原值；错类型/零值抛候选错误。"""
    _require(type(value) is UUID and value.int != 0, 'nonzero UUID required')
    return value


@dataclass(frozen=True, slots=True)
class BusinessParentV1:
    """原五字段业务父键；intent 始终为原 32B，不是授权凭据。"""
    tenant_id: UUID
    job_run_id: UUID
    invocation_id: UUID
    invocation_version: int
    intent_sha256: bytes

    def __post_init__(self) -> None:
        """参数来自构造字段；返回空；错误 UUID/整数/摘要抛候选错误。"""
        for value in (self.tenant_id, self.job_run_id, self.invocation_id):
            _uuid_value(value)
        _integer(self.invocation_version, 1, _I64_MAX)
        _bytes(self.intent_sha256, 32, 32)


@dataclass(frozen=True, slots=True)
class PutCandidateRequestV1:
    """未认证的 PUT 候选请求；不以 DTO 或调用 UID 鉴定 Host。"""
    request_id: UUID
    parent: BusinessParentV1
    f_bytes: bytes


@dataclass(frozen=True, slots=True)
class LoadHistoryRequestV1:
    """按原五字段定位的候选读取请求，无 path/hash/retained 参数。"""
    request_id: UUID
    parent: BusinessParentV1


@dataclass(frozen=True, slots=True)
class PutCandidateResponseV1:
    """PUT 回复候选字段；实际 owner 必须先完成本次所有屏障。"""
    request_id: UUID
    parent: BusinessParentV1
    disposition: PublicationDisposition
    f_bytes: bytes
    f_transport_sha256: bytes
    origin_manifest_sha256: bytes


@dataclass(frozen=True, slots=True)
class LoadCandidateResponseV1:
    """只读完整字节观察候选；过去完成状态恒 UNKNOWN，无耐久状态。"""
    request_id: UUID
    parent: BusinessParentV1
    f_bytes: bytes
    origin_manifest: bytes
    f_transport_sha256: bytes
    origin_manifest_sha256: bytes

    @property
    def bytes_observation(self) -> Literal['COMPLETE_BYTES_OBSERVED']:
        """无参数；返回固定字节观察标签；不抛异常或认证来源。"""
        return 'COMPLETE_BYTES_OBSERVED'

    @property
    def historical_completion(self) -> Literal['UNKNOWN']:
        """无参数；只返回 UNKNOWN；不推断任何过去屏障。"""
        return 'UNKNOWN'


@dataclass(frozen=True, slots=True)
class ErrorResponseV1:
    """固定八字节错误载荷；没有任意消息/路径/来源成功字段。"""
    request_id: UUID
    reason: ErrorReason
    phase: ErrorPhase
    named_final: NamedFinalObservation
    errno: int | None


Request: TypeAlias = PutCandidateRequestV1 | LoadHistoryRequestV1
Response: TypeAlias = PutCandidateResponseV1 | LoadCandidateResponseV1 | ErrorResponseV1


@dataclass(frozen=True, slots=True)
class Stat9V1:
    """九个无损 Python 整数；不以 float/JS Number 传纳秒。"""
    dev: int
    ino: int
    uid: int
    gid: int
    mode: int
    nlink: int
    size: int
    mtime_ns: int
    ctime_ns: int

    def __post_init__(self) -> None:
        """参数来自九字段；返回空；任一非精确 int 抛候选错误。"""
        _require(all(type(v) is int for v in (self.dev, self.ino, self.uid, self.gid,
                     self.mode, self.nlink, self.size, self.mtime_ns, self.ctime_ns)), 'stat9 exact integers')


@dataclass(frozen=True, slots=True)
class StableReadFactsV1:
    """调用方提供的候选稳定读事实；codec 自身不执行 open。"""
    named_before: Stat9V1
    fd_before: Stat9V1
    fd_after: Stat9V1
    named_after: Stat9V1
    byte_count: int
    raw_sha256: bytes

    def __post_init__(self) -> None:
        """参数来自读事实；返回空；身份/长度/hash形状不符抛候选错误。"""
        _require(type(self.named_before) is Stat9V1 and self.named_before == self.fd_before
                 == self.fd_after == self.named_after, 'read stat9 mismatch')
        _integer(self.byte_count, 0, _I64_MAX)
        _require(self.byte_count == self.named_before.size, 'read size mismatch')
        _bytes(self.raw_sha256, 32, 32)


@dataclass(frozen=True, slots=True)
class ItemRefV1:
    """精确 role/index 定位，不含文件路径。"""
    role: OriginRole
    index: int

    def __post_init__(self) -> None:
        """参数为枚举/索引；返回空；未知role或非精确有界整数抛候选错误。"""
        _require(type(self.role) is OriginRole, 'origin role type')
        _integer(self.index, 0, _ITEM_MAX - 1)


@dataclass(frozen=True, slots=True)
class CandidateFileReadFactsV1:
    """包内一个文件的两次独立读候选描述；不证明实际执行。"""
    file_kind: Literal['ORIGIN', 'ITEM', 'PROOF']
    item_ref: ItemRefV1 | None
    open1: StableReadFactsV1
    open2: StableReadFactsV1

    def __post_init__(self) -> None:
        """参数为文件类别/引用/读事实；返回空；组合失配抛候选错误。"""
        _require(self.file_kind in ('ORIGIN', 'ITEM', 'PROOF'), 'file kind')
        _require((self.file_kind == 'ITEM' and type(self.item_ref) is ItemRefV1)
                 or (self.file_kind != 'ITEM' and self.item_ref is None), 'file reference mismatch')
        _require(type(self.open1) is StableReadFactsV1 and self.open1 == self.open2, 'independent read facts differ')


@dataclass(frozen=True, slots=True)
class OpaqueStoredCandidateV1:
    """仅给未来 put owner 的候选载体；构造校验不证明任何屏障已执行。"""
    parent: BusinessParentV1
    f_bytes: bytes
    f_transport_sha256: bytes
    origin_sha256: bytes
    disposition: PublicationDisposition

    def __post_init__(self) -> None:
        """参数为候选字段；返回空；形状/摘要不符抛错，无IO或来源授予。"""
        _require(type(self.parent) is BusinessParentV1 and type(self.disposition) is PublicationDisposition,
                 'stored candidate types')
        _bytes(self.f_bytes, 1, F_MAX_BYTES)
        _bytes(self.origin_sha256, 32, 32)
        _bytes(self.f_transport_sha256, 32, 32)
        _require(sha256(self.f_bytes).digest() == self.f_transport_sha256, 'stored candidate F digest')


@dataclass(frozen=True, slots=True)
class OpaqueObservedCandidateV1:
    """M1 只读候选结果；恒未知过去完成，不提供 fsync/seal 入口。"""
    parent: BusinessParentV1
    f_bytes: bytes
    f_transport_sha256: bytes
    origin_sha256: bytes
    origin_manifest_bytes: bytes
    read_facts: tuple[CandidateFileReadFactsV1, ...]

    def __post_init__(self) -> None:
        """参数来自观察候选；返回空；缺件/错序/摘要或读事实失配抛候选错误。"""
        _require(type(self.parent) is BusinessParentV1, 'observed parent type')
        _bytes(self.f_bytes, 1, F_MAX_BYTES)
        _bytes(self.f_transport_sha256, 32, 32)
        _bytes(self.origin_sha256, 32, 32)
        _require(sha256(self.f_bytes).digest() == self.f_transport_sha256, 'observed F digest')
        _require(type(self.read_facts) is tuple and 2 <= len(self.read_facts) <= _ITEM_MAX + 2,
                 'observed read facts count')
        _require(all(type(v) is CandidateFileReadFactsV1 for v in self.read_facts), 'observed read fact type')
        _require(self.read_facts[0].file_kind == 'ORIGIN' and self.read_facts[-1].file_kind == 'PROOF',
                 'observed endpoint facts')
        # 同包纯值关联：声明完整不等于真实来源/IO资格，但漏声明项不能称完整观察。
        manifest = decode_origin_manifest_v1(self.origin_manifest_bytes)
        _require(sha256(self.origin_manifest_bytes).digest() == self.origin_sha256,
                 'observed origin digest')
        _require(manifest.parent == self.parent, 'observed manifest parent')
        _require(manifest.f_byte_count == len(self.f_bytes)
                 and manifest.f_transport_sha256 == self.f_transport_sha256, 'observed manifest F identity')
        _require(len(self.read_facts) == len(manifest.items) + 2, 'observed declared item count')
        for value, declared in zip(self.read_facts[1:-1], manifest.items, strict=True):
            _require(value.file_kind == 'ITEM' and value.item_ref == declared.ref,
                     'observed declared item reference/order')
            for opened in (value.open1, value.open2):
                _require(opened.byte_count == declared.byte_count and opened.raw_sha256 == declared.raw_sha256,
                         'observed declared item bytes')
        for opened in (self.read_facts[0].open1, self.read_facts[0].open2):
            _require(opened.raw_sha256 == self.origin_sha256
                     and opened.byte_count == len(self.origin_manifest_bytes), 'observed origin byte facts')
        for opened in (self.read_facts[-1].open1, self.read_facts[-1].open2):
            _require(opened.raw_sha256 == self.f_transport_sha256
                     and opened.byte_count == len(self.f_bytes), 'observed proof byte facts')

    @property
    def bytes_observation(self) -> Literal['COMPLETE_BYTES_OBSERVED']:
        """无参数；返回固定观察标签；无异常或来源授予。"""
        return 'COMPLETE_BYTES_OBSERVED'

    @property
    def historical_completion(self) -> Literal['UNKNOWN']:
        """无参数；返回 UNKNOWN；不追认过去屏障或 ACK。"""
        return 'UNKNOWN'


@dataclass(frozen=True, slots=True)
class B1RegistrationSnapshotV1:
    """B1 原十二列候选值；不是完整 origin 或消费结论。"""
    installation_id: UUID
    ledger_id: UUID
    source_admission_id: UUID
    generation: int
    admission_ended: bool
    tenant_id: UUID
    job_run_id: UUID
    invocation_id: UUID
    invocation_version: int
    intent_sha: bytes
    observed_q29_state: str
    observed_q29_row_version: int

    def __post_init__(self) -> None:
        """参数为原十二列候选；返回空；错误类型/整数/UUID抛候选错误，不查询PG。"""
        for value in (self.installation_id, self.ledger_id, self.source_admission_id,
                      self.tenant_id, self.job_run_id, self.invocation_id):
            _uuid_value(value)
        for number in (self.generation, self.invocation_version, self.observed_q29_row_version):
            _integer(number, 1, _I64_MAX)
        _require(type(self.admission_ended) is bool and type(self.observed_q29_state) is str,
                 'B1 snapshot scalar types')
        _bytes(self.intent_sha, 32, 32)


@dataclass(frozen=True, slots=True)
class OriginItemV1:
    """声明材料的有限字节长度及裸摘要。"""
    ref: ItemRefV1
    byte_count: int
    raw_sha256: bytes


@dataclass(frozen=True, slots=True)
class OriginRegistrationV1:
    """登记的原标识及精确单件/多件引用，非授权能力。"""
    installation_id: UUID
    ledger_id: UUID
    admission_id: UUID
    generation: int
    previous_id: UUID | None
    bootstrap_sha256: bytes
    install_item: ItemRefV1
    admission_item: ItemRefV1
    grant_item: ItemRefV1
    bootstrap_item: ItemRefV1
    delivery_item: ItemRefV1
    host_install_items: tuple[ItemRefV1, ...]
    history_items: tuple[ItemRefV1, ...]


@dataclass(frozen=True, slots=True)
class ScopeObservationV1:
    """原本地 scope 的十二字段元数据，不重查当下物理后像。"""
    scope_sha256: bytes
    slot_sha256: bytes
    database_observation_sha256: bytes
    fence_device: int
    fence_inode: int
    schema_user_version: int
    catalog_sha256: bytes
    activation_manifest_sha256: bytes
    transform_bitmap: int
    defining_segment_id: int
    defining_ordinal: int
    defining_sha256: bytes


@dataclass(frozen=True, slots=True)
class OriginDefinitionV1:
    """原定义短定位与 wrapper 引用；不重造 wrapper。"""
    segment_id: int
    ordinal: int
    receipt_sha256: bytes
    operation_id: DefinitionOperation
    post_M: bytes
    wrapper_item: ItemRefV1


@dataclass(frozen=True, slots=True)
class CaptureHeadsV1:
    """原 capture heads，与 SEND 发生时的 post-root 分开。"""
    observed_writer_epoch: int
    observed_chain_head_sha256: bytes
    observed_archive_root_sha256: bytes


@dataclass(frozen=True, slots=True)
class A0LocatorV1:
    """原 A0 物理短定位，不以选中两件冒充完整祖先闭包。"""
    source: HistorySource
    segment_id: int
    segment_receipt_ordinal: int
    ordinal: int
    receipt_sha256: bytes


@dataclass(frozen=True, slots=True)
class OriginManifestCandidateV1:
    """完整声明形状候选；G1/G2/G3 和实际所需材料仍未证明。"""
    parent: BusinessParentV1
    f_byte_count: int
    f_transport_sha256: bytes
    registration: OriginRegistrationV1
    scope_observation: ScopeObservationV1
    definition: tuple[OriginDefinitionV1, OriginDefinitionV1, OriginDefinitionV1]
    capture_heads: CaptureHeadsV1
    no_io: A0LocatorV1
    send: A0LocatorV1
    items: tuple[OriginItemV1, ...]
    canonical_bytes: bytes


def _mapping(value: JsonValue, keys: set[str]) -> JsonMap:
    """参数为JSON值/精确键；返回字典；形状/未知键抛候选错误。"""
    if not isinstance(value, dict) or set(value) != keys:
        raise CandidateCodecError('exact JSON keys required')
    return value


def _array(value: JsonValue) -> list[JsonValue]:
    """参数为JSON值；返回列表；非数组抛候选错误。"""
    if not isinstance(value, list):
        raise CandidateCodecError('JSON array required')
    return value


def _text(value: JsonValue) -> str:
    """参数为JSON值；返回字符串；其它类型抛候选错误。"""
    if not isinstance(value, str):
        raise CandidateCodecError('JSON string required')
    return value


def _number(value: JsonValue, lower: int = 1, upper: int = _I64_MAX) -> int:
    """参数为JSON整数及闭界；返回无损int；非精确整数/越界抛候选错误。"""
    if type(value) is not int:
        raise CandidateCodecError('JSON exact integer required')
    return _integer(value, lower, upper)


def _hex(value: JsonValue) -> bytes:
    """参数为lowerhex64 JSON串；返回32B；非规范/错长抛候选错误。"""
    text = _text(value)
    _require(_HEX.fullmatch(text) is not None, 'lowerhex64 required')
    return bytes.fromhex(text)


def _json_uuid(value: JsonValue) -> UUID:
    """参数为JSON UUID标准文本；返回非零UUID；不规范或类型不符抛候选错误。"""
    text = _text(value)
    try:
        parsed = UUID(text)
    except ValueError as error:
        raise CandidateCodecError('UUID spelling') from error
    _require(str(parsed) == text, 'canonical UUID spelling')
    return _uuid_value(parsed)


def _unique(pairs: list[tuple[str, JsonValue]]) -> JsonMap:
    """参数为JSON原键对；返回无重复字典；重复键抛候选错误。"""
    answer: JsonMap = {}
    for key, value in pairs:
        _require(key not in answer, 'duplicate JSON key')
        answer[key] = value
    return answer


def _bad_number(_value: str) -> NoReturn:
    """参数为JSON浮点/常量token；无返回；固定拒绝浮点和NaN。"""
    raise CandidateCodecError('JSON floats/constants forbidden')


def _parent_json(value: JsonValue) -> BusinessParentV1:
    """参数为五字段JSON父键；返回候选父键；形状/字段错误抛候选错误。"""
    row = _mapping(value, {'tenant_id', 'job_run_id', 'invocation_id', 'invocation_version', 'intent_sha256'})
    return BusinessParentV1(_json_uuid(row['tenant_id']), _json_uuid(row['job_run_id']),
                            _json_uuid(row['invocation_id']), _number(row['invocation_version']), _hex(row['intent_sha256']))


def _ref(value: JsonValue) -> ItemRefV1:
    """参数为恰role/index的JSON对象；返回引用；坏role/索引/形状抛候选错误。"""
    row = _mapping(value, {'role', 'index'})
    try:
        role = OriginRole(_text(row['role']))
    except ValueError as error:
        raise CandidateCodecError('unknown origin role') from error
    return ItemRefV1(role, _number(row['index'], 0, _ITEM_MAX - 1))


def _singleton(value: JsonValue, role: OriginRole, index: int = 0) -> ItemRefV1:
    """参数为引用与固定role/index；返回引用；错对应抛候选错误。"""
    result = _ref(value)
    _require(result == ItemRefV1(role, index), 'fixed item reference mismatch')
    return result


def _plural(value: JsonValue, role: OriginRole) -> tuple[ItemRefV1, ...]:
    """参数为多件引用JSON数组及role；返回连续引用；空/乱序/错role抛候选错误。"""
    values = _array(value)
    _require(1 <= len(values) <= _ITEM_MAX, 'nonempty bounded references required')
    return tuple(_singleton(v, role, index) for index, v in enumerate(values))


def _registration(value: JsonValue) -> OriginRegistrationV1:
    """参数为登记JSON；返回typed候选；未知键/身份/引用失配抛候选错误。"""
    row = _mapping(value, {'installation_id', 'ledger_id', 'admission_id', 'generation', 'previous_id',
                          'bootstrap_sha256', 'install_item', 'admission_item', 'grant_item', 'bootstrap_item',
                          'delivery_item', 'host_install_items', 'history_items'})
    generation = _number(row['generation'])
    previous = None if row['previous_id'] is None else _json_uuid(row['previous_id'])
    admission = _json_uuid(row['admission_id'])
    _require((generation == 1) == (previous is None) and previous != admission, 'admission predecessor shape')
    return OriginRegistrationV1(_json_uuid(row['installation_id']), _json_uuid(row['ledger_id']), admission,
        generation, previous, _hex(row['bootstrap_sha256']),
        _singleton(row['install_item'], OriginRole.INSTALL_LEDGER),
        _singleton(row['admission_item'], OriginRole.ADMISSION), _singleton(row['grant_item'], OriginRole.JOB_GRANT),
        _singleton(row['bootstrap_item'], OriginRole.ADMISSION_BOOTSTRAP),
        _singleton(row['delivery_item'], OriginRole.AUTHENTICATED_DELIVERY),
        _plural(row['host_install_items'], OriginRole.HOST_INSTALL), _plural(row['history_items'], OriginRole.HISTORY_CLOSURE))


def _scope(value: JsonValue) -> ScopeObservationV1:
    """参数为原十二字段scope JSON；返回候选；类型/界限不符抛候选错误。"""
    row = _mapping(value, {'scope_sha256', 'slot_sha256', 'database_observation_sha256', 'fence_device',
        'fence_inode', 'schema_user_version', 'catalog_sha256', 'activation_manifest_sha256', 'transform_bitmap',
        'defining_segment_id', 'defining_ordinal', 'defining_sha256'})
    return ScopeObservationV1(_hex(row['scope_sha256']), _hex(row['slot_sha256']),
        _hex(row['database_observation_sha256']), _number(row['fence_device'], 0), _number(row['fence_inode']),
        _number(row['schema_user_version'], 1, _U32_MAX), _hex(row['catalog_sha256']),
        _hex(row['activation_manifest_sha256']), _number(row['transform_bitmap'], 3, 3),
        _number(row['defining_segment_id']), _number(row['defining_ordinal'], 1, 3), _hex(row['defining_sha256']))


def _definition(value: JsonValue, index: int) -> OriginDefinitionV1:
    """参数为一条定义JSON及固定wrapper索引；返回候选；未知操作/引用抛候选错误。"""
    row = _mapping(value, {'segment_id', 'ordinal', 'receipt_sha256', 'operation_id', 'post_M', 'wrapper_item'})
    try:
        operation = DefinitionOperation(_text(row['operation_id']))
    except ValueError as error:
        raise CandidateCodecError('unknown definition operation') from error
    return OriginDefinitionV1(_number(row['segment_id']), _number(row['ordinal']), _hex(row['receipt_sha256']),
        operation, _hex(row['post_M']), _singleton(row['wrapper_item'], OriginRole.DEFINER_WRAPPER, index))


def _heads(value: JsonValue) -> CaptureHeadsV1:
    """参数为原capture三字段JSON；返回候选；形状/界限不符抛候选错误。"""
    row = _mapping(value, {'observed_writer_epoch', 'observed_chain_head_sha256', 'observed_archive_root_sha256'})
    return CaptureHeadsV1(_number(row['observed_writer_epoch']), _hex(row['observed_chain_head_sha256']),
                          _hex(row['observed_archive_root_sha256']))


def _locator(value: JsonValue) -> A0LocatorV1:
    """参数为A0短定位JSON；返回候选；未知物理类/界限抛候选错误。"""
    row = _mapping(value, {'source', 'segment_id', 'segment_receipt_ordinal', 'ordinal', 'receipt_sha256'})
    try:
        source = HistorySource(_text(row['source']))
    except ValueError as error:
        raise CandidateCodecError('unknown history source') from error
    return A0LocatorV1(source, _number(row['segment_id']), _number(row['segment_receipt_ordinal'], 1, 65536),
                       _number(row['ordinal']), _hex(row['receipt_sha256']))


def _items(value: JsonValue) -> tuple[OriginItemV1, ...]:
    """参数为声明item数组；返回有序有界候选；重复/错索引/总预算抛候选错误。"""
    values = _array(value)
    _require(1 <= len(values) <= _ITEM_MAX, 'item count')
    result: list[OriginItemV1] = []
    for value in values:
        row = _mapping(value, {'role', 'index', 'byte_count', 'raw_sha256'})
        reference: JsonMap = {'role': row['role'], 'index': row['index']}
        result.append(OriginItemV1(_ref(reference), _number(row['byte_count'], 0, _ITEM_BYTES_MAX), _hex(row['raw_sha256'])))
    order = [(item.ref.role.value, item.ref.index) for item in result]
    _require(order == sorted(set(order)), 'item duplicate/order')
    _require(sum(item.byte_count for item in result) <= _TOTAL_BYTES_MAX, 'total item byte budget')
    return tuple(result)


def decode_origin_manifest_v1(raw: bytes) -> OriginManifestCandidateV1:
    """参数为有界canonical origin原文；返回声明候选；坏JSON/引用/预算抛候选错误。

    本函数不读取items或鉴定来源；完整声明覆盖不证明实际G2闭包齐全。
    """
    _bytes(raw, 1, _MANIFEST_MAX)
    try:
        value: JsonValue = json.loads(raw, object_pairs_hook=_unique, parse_float=_bad_number, parse_constant=_bad_number)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise CandidateCodecError('origin JSON invalid') from error
    row = _mapping(value, {'schema_name', 'schema_version', 'parent', 'f_identity', 'registration',
                          'scope_observation', 'definition', 'capture_heads', 'a0_locators', 'items'})
    canonical = json.dumps(row, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    _require(canonical == raw, 'origin noncanonical bytes')
    _require(row['schema_name'] == _SCHEMA, 'origin schema name')
    _number(row['schema_version'], 1, 1)
    parent = _parent_json(row['parent'])
    f = _mapping(row['f_identity'], {'byte_count', 'transport_sha256'})
    count, digest = _number(f['byte_count'], 1, F_MAX_BYTES), _hex(f['transport_sha256'])
    registration = _registration(row['registration'])
    definitions = _array(row['definition'])
    _require(len(definitions) == 3, 'three definitions required')
    definition = (_definition(definitions[0], 1), _definition(definitions[1], 2), _definition(definitions[2], 3))
    _require(definition[0].ordinal < definition[1].ordinal < definition[2].ordinal, 'definition ordinal order')
    _require({v.operation_id for v in definition} == set(DefinitionOperation), 'definition operation set')
    locators = _mapping(row['a0_locators'], {'no_io', 'send'})
    items = _items(row['items'])
    references = (registration.install_item, registration.admission_item, registration.grant_item,
                  registration.bootstrap_item, registration.delivery_item,
                  *registration.host_install_items, *registration.history_items,
                  *(v.wrapper_item for v in definition))
    declared = tuple(item.ref for item in items)
    _require(len(set(references)) == len(references) and len(references) == len(declared)
             and set(references) == set(declared), 'references must exactly cover declared items')
    bootstrap = next(item for item in items if item.ref == registration.bootstrap_item)
    _require(bootstrap.raw_sha256 == registration.bootstrap_sha256, 'bootstrap declared digest mismatch')
    return OriginManifestCandidateV1(parent, count, digest, registration, _scope(row['scope_observation']),
        definition, _heads(row['capture_heads']), _locator(locators['no_io']), _locator(locators['send']), items, raw)


def _encode_parent(parent: BusinessParentV1) -> bytes:
    """参数为精确父键；返回88B；错类型/字段抛候选错误。"""
    _require(type(parent) is BusinessParentV1, 'parent type')
    parent.__post_init__()
    return (parent.tenant_id.bytes + parent.job_run_id.bytes + parent.invocation_id.bytes
            + parent.invocation_version.to_bytes(8, 'big') + parent.intent_sha256)


def _decode_parent(raw: bytes) -> BusinessParentV1:
    """参数为88B父键；返回typed候选；截尾/字段错误抛候选错误。"""
    _bytes(raw, _PARENT, _PARENT)
    return BusinessParentV1(UUID(bytes=raw[:16]), UUID(bytes=raw[16:32]), UUID(bytes=raw[32:48]),
                            int.from_bytes(raw[48:56], 'big'), raw[56:88])


def _frame(kind: FrameKind, request_id: UUID, payload: bytes) -> bytes:
    """参数为封闭kind/UUID/载荷；返回完整frame；错类型/长度抛候选错误。"""
    _uuid_value(request_id)
    _bytes(payload, 0, _LOAD_RESPONSE_MAX)
    return _MAGIC + bytes((_VERSION, kind)) + request_id.bytes + len(payload).to_bytes(4, 'big') + payload


def _unframe(raw: bytes, allowed: tuple[FrameKind, ...], maximum: int) -> tuple[FrameKind, UUID, bytes]:
    """参数为完整frame/允许kind/cap；返回header及payload；截尾/尾字节/未知值抛候选错误。"""
    _bytes(raw, _HEADER, _HEADER + maximum)
    _require(raw[:8] == _MAGIC and raw[8] == _VERSION, 'frame magic/version')
    try:
        kind = FrameKind(raw[9])
    except ValueError as error:
        raise CandidateCodecError('unknown frame kind') from error
    _require(kind in allowed, 'frame direction/kind')
    request_id = _uuid_value(UUID(bytes=raw[10:26]))
    length = int.from_bytes(raw[26:30], 'big')
    _require(length <= maximum and len(raw) == _HEADER + length, 'frame length/extra/truncated')
    return kind, request_id, raw[_HEADER:]


def encode_request_frame_v1(request: Request) -> bytes:
    """参数为请求候选；返回唯一分帧原文；类型/长度不符抛候选错误。"""
    if isinstance(request, PutCandidateRequestV1):
        _require(type(request) is PutCandidateRequestV1, 'exact PUT request type')
        payload = _encode_parent(request.parent) + len(_bytes(request.f_bytes, 1, F_MAX_BYTES)).to_bytes(4, 'big') + request.f_bytes
        return _frame(FrameKind.PUT, request.request_id, payload)
    _require(type(request) is LoadHistoryRequestV1, 'exact LOAD request type')
    return _frame(FrameKind.LOAD, request.request_id, _encode_parent(request.parent))


def decode_request_frame_v1(raw: bytes) -> Request:
    """参数为一个完整请求frame；返回未认证请求；截断/超长/字段不符抛候选错误。"""
    kind, request_id, payload = _unframe(raw, (FrameKind.PUT, FrameKind.LOAD), _REQUEST_MAX)
    if kind is FrameKind.LOAD:
        return LoadHistoryRequestV1(request_id, _decode_parent(payload))
    _require(len(payload) >= _PARENT + 4, 'PUT missing length')
    size = int.from_bytes(payload[_PARENT:_PARENT + 4], 'big')
    _integer(size, 1, F_MAX_BYTES)
    _require(len(payload) == _PARENT + 4 + size, 'PUT exact segment length')
    return PutCandidateRequestV1(request_id, _decode_parent(payload[:_PARENT]), payload[_PARENT + 4:])


def _validate_put(value: PutCandidateResponseV1) -> None:
    """参数为put回复候选；返回空；字段/摘要错误抛候选错误，不证明barrier。"""
    _require(type(value.disposition) is PublicationDisposition, 'put disposition')
    _bytes(value.f_bytes, 1, F_MAX_BYTES)
    _bytes(value.f_transport_sha256, 32, 32)
    _bytes(value.origin_manifest_sha256, 32, 32)
    _require(sha256(value.f_bytes).digest() == value.f_transport_sha256, 'F transport digest')


def _validate_load(value: LoadCandidateResponseV1) -> None:
    """参数为只读回复候选；返回空；字节/manifest/父键失配抛候选错误。"""
    _bytes(value.f_bytes, 1, F_MAX_BYTES)
    _bytes(value.f_transport_sha256, 32, 32)
    _bytes(value.origin_manifest_sha256, 32, 32)
    origin = decode_origin_manifest_v1(value.origin_manifest)
    _require(origin.parent == value.parent and origin.f_byte_count == len(value.f_bytes)
             and origin.f_transport_sha256 == value.f_transport_sha256 == sha256(value.f_bytes).digest()
             and sha256(value.origin_manifest).digest() == value.origin_manifest_sha256, 'load bytes/parent/manifest chain')


def encode_response_frame_v1(response: Response) -> bytes:
    """参数为候选回复；返回frame；封闭枚举/字段/hash不符抛候选错误。"""
    if isinstance(response, ErrorResponseV1):
        _require(type(response) is ErrorResponseV1, 'exact error response type')
        _require(type(response.reason) is ErrorReason and type(response.phase) is ErrorPhase
                 and type(response.named_final) is NamedFinalObservation, 'closed error enums')
        number = 0 if response.errno is None else _integer(response.errno, _I32_MIN, _I32_MAX)
        _require(response.errno is None or number != 0, 'errno zero means unknown')
        payload = (int(response.reason).to_bytes(2, 'big') + bytes((response.phase, response.named_final))
                   + number.to_bytes(4, 'big', signed=True))
        return _frame(FrameKind.ERROR, response.request_id, payload)
    if isinstance(response, PutCandidateResponseV1):
        _require(type(response) is PutCandidateResponseV1, 'exact PUT response type')
        _validate_put(response)
        parent = _encode_parent(response.parent)
        payload = (bytes((response.disposition,)) + parent + len(response.f_bytes).to_bytes(4, 'big')
                   + response.f_bytes + response.f_transport_sha256 + response.origin_manifest_sha256)
        return _frame(FrameKind.PUT_RESULT, response.request_id, payload)
    _require(type(response) is LoadCandidateResponseV1, 'exact LOAD response type')
    _validate_load(response)
    parent = _encode_parent(response.parent)
    payload = (parent + len(response.f_bytes).to_bytes(4, 'big') + response.f_bytes
               + len(response.origin_manifest).to_bytes(4, 'big') + response.origin_manifest
               + response.f_transport_sha256 + response.origin_manifest_sha256)
    return _frame(FrameKind.LOAD_OBSERVATION, response.request_id, payload)


def decode_response_frame_v1(raw: bytes, expected_request_id: UUID) -> Response:
    """参数为一个frame及原request ID；返回候选回复；关联/分段/枚举错误抛候选错误。"""
    _uuid_value(expected_request_id)
    kind, request_id, payload = _unframe(raw, (FrameKind.PUT_RESULT, FrameKind.LOAD_OBSERVATION, FrameKind.ERROR), _LOAD_RESPONSE_MAX)
    _require(request_id == expected_request_id, 'response request ID mismatch')
    if kind is FrameKind.ERROR:
        _bytes(payload, 8, 8)
        try:
            reason, phase, named = ErrorReason(int.from_bytes(payload[:2], 'big')), ErrorPhase(payload[2]), NamedFinalObservation(payload[3])
        except ValueError as error:
            raise CandidateCodecError('unknown error enum') from error
        number = int.from_bytes(payload[4:], 'big', signed=True)
        return ErrorResponseV1(request_id, reason, phase, named, number or None)
    offset = 1 if kind is FrameKind.PUT_RESULT else 0
    _require(len(payload) >= offset + _PARENT + 4 + 64, 'response segment missing')
    parent = _decode_parent(payload[offset:offset + _PARENT])
    size = int.from_bytes(payload[offset + _PARENT:offset + _PARENT + 4], 'big')
    _integer(size, 1, F_MAX_BYTES)
    start = offset + _PARENT + 4
    _require(start + size + 64 <= len(payload), 'response F truncated')
    f_bytes = payload[start:start + size]
    if kind is FrameKind.PUT_RESULT:
        _require(len(payload) == start + size + 64 and len(payload) <= _PUT_RESPONSE_MAX, 'PUT response exact length')
        try:
            disposition = PublicationDisposition(payload[0])
        except ValueError as error:
            raise CandidateCodecError('unknown put disposition') from error
        result = PutCandidateResponseV1(request_id, parent, disposition, f_bytes, payload[-64:-32], payload[-32:])
        _validate_put(result)
        return result
    origin_start = start + size + 4
    _require(origin_start + 64 <= len(payload), 'origin length missing')
    origin_size = int.from_bytes(payload[start + size:origin_start], 'big')
    _integer(origin_size, 1, _MANIFEST_MAX)
    _require(len(payload) == origin_start + origin_size + 64, 'LOAD response exact length')
    observed = LoadCandidateResponseV1(request_id, parent, f_bytes, payload[origin_start:origin_start + origin_size],
                                       payload[-64:-32], payload[-32:])
    _validate_load(observed)
    return observed
