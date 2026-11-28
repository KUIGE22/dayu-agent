"""F0 合同共用的严格 JSON 语法边界，不解释业务 schema 或授予运行权限。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import TypeAlias

_INVALID_JSON = "输入不是规范 F0 JSON"
_INVALID_NODE = "值不是闭合的 F0 JSON 语法节点"
_INVALID_BOUND = "JSON 字节或整数边界无效"
_INTEGER_PATTERN = re.compile(r"(?:0|-?[1-9][0-9]*)\Z", re.ASCII)
_SHORT_ESCAPES: dict[str, str] = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}
_DECODE_ESCAPES: dict[str, str] = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}
_CONTROL_LIMIT = 0x20
_SURROGATE_FIRST = 0xD800
_SURROGATE_LAST = 0xDFFF
_UNICODE_ESCAPE_DIGITS = 4
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
# 每次仅转换九位十进制，独立于进程级 int/str 位数策略。
_DECIMAL_CHUNK_DIGITS = 9
_DECIMAL_CHUNK_BASE = 10**_DECIMAL_CHUNK_DIGITS


@dataclass(frozen=True, slots=True)
class CanonicalInteger:
    """保留最短整数词元，避免 opaque 整数受 Python 转换位数限制。"""

    lexeme: str

    def __post_init__(self) -> None:
        """校验整数词元。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 类型或整数表示不规范。
        """
        _require_integer_lexeme(self.lexeme)


@dataclass(frozen=True, slots=True)
class CanonicalArray:
    """只保存有序不可变子节点的 JSON 数组。"""

    items: tuple[CanonicalValue, ...]

    def __post_init__(self) -> None:
        """校验数组自身的闭合类型，不递归遍历整棵树。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 容器或直接子节点类型不合法。
        """
        if type(self.items) is not tuple:
            raise ValueError(_INVALID_NODE)
        for item in self.items:
            _require_value_kind(item)


@dataclass(frozen=True, slots=True)
class CanonicalRecord:
    """保存按 UTF-8 排序、无重复键的不可变 JSON 对象。"""

    entries: tuple[tuple[str, CanonicalValue], ...]

    def __post_init__(self) -> None:
        """校验对象自身的键和直接子节点。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 键重复、未排序或类型不合法。
        """
        _require_record_entries(self.entries)


CanonicalValue: TypeAlias = str | bool | None | CanonicalInteger | CanonicalArray | CanonicalRecord


class _ArrayPhase(Enum):
    """数组扫描器的有限状态。"""

    FIRST_VALUE = auto()
    VALUE = auto()
    DELIMITER = auto()


class _RecordPhase(Enum):
    """对象扫描器的有限状态。"""

    FIRST_KEY = auto()
    KEY = auto()
    COLON = auto()
    VALUE = auto()
    DELIMITER = auto()


@dataclass(slots=True)
class _ArrayFrame:
    """保存单层数组扫描状态。"""

    items: list[CanonicalValue] = field(default_factory=list[CanonicalValue])
    phase: _ArrayPhase = _ArrayPhase.FIRST_VALUE


@dataclass(slots=True)
class _RecordFrame:
    """保存单层对象扫描状态。"""

    entries: list[tuple[str, CanonicalValue]] = field(default_factory=list[tuple[str, CanonicalValue]])
    phase: _RecordPhase = _RecordPhase.FIRST_KEY
    pending_key: str | None = None


_DecodeFrame: TypeAlias = _ArrayFrame | _RecordFrame


@dataclass(frozen=True, slots=True)
class _EncodedToken:
    """区分编码栈中的 JSON 标点与待编码字符串。"""

    raw: bytes


class _CanonicalParser:
    """使用显式栈读取语法，避免隐含的 Python 递归深度上限。"""

    def __init__(
        self,
        text: str,
        *,
        max_nodes: int | None,
        max_depth: int | None,
        max_array_items: int | None,
    ) -> None:
        """初始化一次解析的本地状态。

        Args:
            text: 已严格解码的文本。
            max_nodes: 解析时允许的完整值节点数。
            max_depth: 解析时允许的完整值深度。
            max_array_items: 任一数组允许的最大子项数。
        Returns:
            无。
        Raises:
            无。
        """
        self._text = text
        self._cursor = 0
        self._frames: list[_DecodeFrame] = []
        self._root: CanonicalValue = None
        self._root_done = False
        self._node_count = 0
        self._max_nodes = max_nodes
        self._max_depth = max_depth
        self._max_array_items = max_array_items

    def parse(self) -> CanonicalValue:
        """读取唯一根节点并拒绝截断或尾随数据。

        Args:
            无。
        Returns:
            完整闭合语法节点。
        Raises:
            ValueError: 文本不是允许的 JSON 语法。
        """
        while self._frames or not self._root_done:
            if not self._frames:
                self._read_value()
            else:
                frame = self._frames[-1]
                if isinstance(frame, _ArrayFrame):
                    self._step_array(frame)
                else:
                    self._step_record(frame)
        if self._cursor != len(self._text):
            raise ValueError(_INVALID_JSON)
        return self._root

    def _peek(self) -> str:
        """读取当前位置字符。

        Args:
            无。
        Returns:
            当前字符。
        Raises:
            ValueError: 输入已截断。
        """
        if self._cursor >= len(self._text):
            raise ValueError(_INVALID_JSON)
        return self._text[self._cursor]

    def _read_value(self) -> None:
        """读取标量，或压入一个尚未完成的容器。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 值的语法不合法。
        """
        char = self._peek()
        if self._max_depth is not None and len(self._frames) + 1 > self._max_depth:
            raise ValueError(_INVALID_BOUND)
        if self._max_nodes is not None and self._node_count >= self._max_nodes:
            raise ValueError(_INVALID_BOUND)
        if self._frames and isinstance(self._frames[-1], _ArrayFrame):
            frame = self._frames[-1]
            if self._max_array_items is not None and len(frame.items) >= self._max_array_items:
                raise ValueError(_INVALID_BOUND)
        self._node_count += 1
        if char == "[":
            self._cursor += 1
            self._frames.append(_ArrayFrame())
        elif char == "{":
            self._cursor += 1
            self._frames.append(_RecordFrame())
        elif char == '"':
            self._accept_value(self._read_string())
        elif char == "-" or "0" <= char <= "9":
            start = self._cursor
            self._cursor += 1
            while self._cursor < len(self._text) and "0" <= self._text[self._cursor] <= "9":
                self._cursor += 1
            self._accept_value(CanonicalInteger(self._text[start : self._cursor]))
        elif self._text.startswith("true", self._cursor):
            self._cursor += len("true")
            self._accept_value(True)
        elif self._text.startswith("false", self._cursor):
            self._cursor += len("false")
            self._accept_value(False)
        elif self._text.startswith("null", self._cursor):
            self._cursor += len("null")
            self._accept_value(None)
        else:
            raise ValueError(_INVALID_JSON)

    def _accept_value(self, value: CanonicalValue) -> None:
        """将完整子节点交给父层，不重建其他层的值。

        Args:
            value: 已完整读取的节点。
        Returns:
            无。
        Raises:
            ValueError: 父层状态不接受值。
        """
        if not self._frames:
            if self._root_done:
                raise ValueError(_INVALID_JSON)
            self._root = value
            self._root_done = True
            return
        frame = self._frames[-1]
        if isinstance(frame, _ArrayFrame):
            if frame.phase not in (_ArrayPhase.FIRST_VALUE, _ArrayPhase.VALUE):
                raise ValueError(_INVALID_JSON)
            frame.items.append(value)
            frame.phase = _ArrayPhase.DELIMITER
        else:
            if frame.phase is not _RecordPhase.VALUE or frame.pending_key is None:
                raise ValueError(_INVALID_JSON)
            frame.entries.append((frame.pending_key, value))
            frame.pending_key = None
            frame.phase = _RecordPhase.DELIMITER

    def _step_array(self, frame: _ArrayFrame) -> None:
        """推进数组一小步，严格区分空数组和尾逗号。

        Args:
            frame: 当前数组层。
        Returns:
            无。
        Raises:
            ValueError: 分隔符或子值不合法。
        """
        char = self._peek()
        if frame.phase is _ArrayPhase.FIRST_VALUE and char == "]":
            self._close_frame()
        elif frame.phase in (_ArrayPhase.FIRST_VALUE, _ArrayPhase.VALUE):
            self._read_value()
        elif char == ",":
            self._cursor += 1
            frame.phase = _ArrayPhase.VALUE
        elif char == "]":
            self._close_frame()
        else:
            raise ValueError(_INVALID_JSON)

    def _step_record(self, frame: _RecordFrame) -> None:
        """推进对象一小步，并在记录值之前拒绝重复或乱序键。

        Args:
            frame: 当前对象层。
        Returns:
            无。
        Raises:
            ValueError: 键、分隔符或子值不合法。
        """
        char = self._peek()
        if frame.phase is _RecordPhase.FIRST_KEY and char == "}":
            self._close_frame()
        elif frame.phase in (_RecordPhase.FIRST_KEY, _RecordPhase.KEY):
            key = self._read_string()
            if frame.entries and frame.entries[-1][0].encode("utf-8") >= key.encode("utf-8"):
                raise ValueError(_INVALID_JSON)
            frame.pending_key = key
            frame.phase = _RecordPhase.COLON
        elif frame.phase is _RecordPhase.COLON:
            if char != ":":
                raise ValueError(_INVALID_JSON)
            self._cursor += 1
            frame.phase = _RecordPhase.VALUE
        elif frame.phase is _RecordPhase.VALUE:
            self._read_value()
        elif char == ",":
            self._cursor += 1
            frame.phase = _RecordPhase.KEY
        elif char == "}":
            self._close_frame()
        else:
            raise ValueError(_INVALID_JSON)

    def _close_frame(self) -> None:
        """完成当前容器，再将不可变节点交给父层。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 节点自身或父层状态不合法。
        """
        frame = self._frames.pop()
        self._cursor += 1
        if isinstance(frame, _ArrayFrame):
            self._accept_value(CanonicalArray(tuple(frame.items)))
        else:
            self._accept_value(CanonicalRecord(tuple(frame.entries)))

    def _read_string(self) -> str:
        """读取字符串；最短转义由最终字节重编码比较确认。

        Args:
            无。
        Returns:
            已验证 NFC 且无 surrogate 的字符串。
        Raises:
            ValueError: 字符串、转义或 Unicode 不合法。
        """
        if self._peek() != '"':
            raise ValueError(_INVALID_JSON)
        self._cursor += 1
        parts: list[str] = []
        while self._cursor < len(self._text):
            char = self._text[self._cursor]
            self._cursor += 1
            if char == '"':
                value = "".join(parts)
                _require_string(value)
                return value
            if ord(char) < _CONTROL_LIMIT:
                raise ValueError(_INVALID_JSON)
            if char == "\\":
                char = self._read_escape()
            parts.append(char)
        raise ValueError(_INVALID_JSON)

    def _read_escape(self) -> str:
        """读取一个 JSON 转义，拒绝任何 surrogate 单元。

        Args:
            无。
        Returns:
            单个解码字符。
        Raises:
            ValueError: 转义不完整或不合法。
        """
        char = self._peek()
        self._cursor += 1
        decoded = _DECODE_ESCAPES.get(char)
        if decoded is not None:
            return decoded
        if char != "u":
            raise ValueError(_INVALID_JSON)
        digits = self._text[self._cursor : self._cursor + _UNICODE_ESCAPE_DIGITS]
        if len(digits) != _UNICODE_ESCAPE_DIGITS or any(digit not in _HEX_DIGITS for digit in digits):
            raise ValueError(_INVALID_JSON)
        self._cursor += _UNICODE_ESCAPE_DIGITS
        codepoint = int(digits, 16)
        if _SURROGATE_FIRST <= codepoint <= _SURROGATE_LAST:
            raise ValueError(_INVALID_JSON)
        return chr(codepoint)


def _require_integer_lexeme(lexeme: str) -> None:
    """校验最短 ASCII 整数表示，不将其转换为 int。

    Args:
        lexeme: 待验证整数词元。
    Returns:
        无。
    Raises:
        ValueError: 词元类型或表示不合法。
    """
    if type(lexeme) is not str or _INTEGER_PATTERN.fullmatch(lexeme) is None:
        raise ValueError(_INVALID_JSON)


def _require_string(value: str) -> None:
    """验证字符串已是严格 UTF-8 与 NFC。

    Args:
        value: 待验证文本。
    Returns:
        无。
    Raises:
        ValueError: 类型、Unicode 或 NFC 不合规范。
    """
    if type(value) is not str:
        raise ValueError(_INVALID_NODE)
    value.encode("utf-8", errors="strict")
    if unicodedata.normalize("NFC", value) != value:
        raise ValueError(_INVALID_JSON)


def _require_value_kind(value: CanonicalValue) -> None:
    """检查节点的直接类型，递归遍历留给显式栈。

    Args:
        value: 待验证节点。
    Returns:
        无。
    Raises:
        ValueError: 节点不是精确闭合类型。
    """
    if value is not None and type(value) not in (str, bool, CanonicalInteger, CanonicalArray, CanonicalRecord):
        raise ValueError(_INVALID_NODE)


def _require_record_entries(entries: tuple[tuple[str, CanonicalValue], ...]) -> None:
    """验证对象条目的精确容器、键顺序和直接值类型。

    Args:
        entries: 不可变键值条目。
    Returns:
        无。
    Raises:
        ValueError: 容器、键顺序、Unicode 或值类型无效。
    """
    if type(entries) is not tuple:
        raise ValueError(_INVALID_NODE)
    previous: bytes | None = None
    for entry in entries:
        if type(entry) is not tuple or len(entry) != 2:
            raise ValueError(_INVALID_NODE)
        key, value = entry
        _require_string(key)
        encoded_key = key.encode("utf-8")
        if previous is not None and previous >= encoded_key:
            raise ValueError(_INVALID_JSON)
        previous = encoded_key
        _require_value_kind(value)


def _require_byte_bound(max_bytes: int) -> None:
    """验证正整数的字节上限。

    Args:
        max_bytes: 最大允许字节数。
    Returns:
        无。
    Raises:
        ValueError: 上限不是 exact positive int。
    """
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError(_INVALID_BOUND)


def _encode_string(value: str) -> bytes:
    """使用唯一最短转义编码字符串。

    Args:
        value: 待编码文本。
    Returns:
        包含两侧引号的 UTF-8 字节。
    Raises:
        ValueError: 文本类型或 Unicode 无效。
    """
    _require_string(value)
    parts = ['"']
    for char in value:
        escaped = _SHORT_ESCAPES.get(char)
        if escaped is not None:
            parts.append(escaped)
        elif ord(char) < _CONTROL_LIMIT:
            parts.append(f"\\u{ord(char):04x}")
        else:
            parts.append(char)
    parts.append('"')
    return "".join(parts).encode("utf-8")


def parse_canonical_json(
    raw: bytes,
    *,
    max_bytes: int,
    max_nodes: int | None = None,
    max_depth: int | None = None,
    max_array_items: int | None = None,
) -> CanonicalValue:
    """从有界原始字节读取严格规范 JSON。

    Args:
        raw: 必须逐字规范的原始 bytes。
        max_bytes: 原始字节上限。
        max_nodes: 可选的解析时完整值节点上限。
        max_depth: 可选的解析时完整值深度上限。
        max_array_items: 可选的单数组子项上限。
    Returns:
        不可变闭合语法节点。
    Raises:
        ValueError: 类型、字节上限、语法或规范表示无效。
    """
    _require_byte_bound(max_bytes)
    for structural_bound in (max_nodes, max_depth, max_array_items):
        if structural_bound is not None:
            _require_byte_bound(structural_bound)
    if type(raw) is not bytes or not raw or len(raw) > max_bytes:
        raise ValueError(_INVALID_JSON)
    value = _CanonicalParser(
        raw.decode("utf-8", errors="strict"),
        max_nodes=max_nodes,
        max_depth=max_depth,
        max_array_items=max_array_items,
    ).parse()
    if encode_canonical_json(value, max_bytes=max_bytes) != raw:
        raise ValueError(_INVALID_JSON)
    return value


def encode_canonical_json(value: CanonicalValue, *, max_bytes: int) -> bytes:
    """用显式栈编码，不引入递归深度协议上限。

    Args:
        value: 闭合语法节点。
        max_bytes: 最终编码的实际字节上限。
    Returns:
        唯一规范 UTF-8 字节。
    Raises:
        ValueError: 节点无效或编码超过上限。
    """
    _require_byte_bound(max_bytes)
    _require_value_kind(value)
    pending: list[CanonicalValue | _EncodedToken] = [value]
    output = bytearray()
    while pending:
        current = pending.pop()
        if isinstance(current, _EncodedToken):
            chunk = current.raw
        else:
            _require_value_kind(current)
            if current is None:
                chunk = b"null"
            elif isinstance(current, bool):
                chunk = b"true" if current else b"false"
            elif isinstance(current, str):
                chunk = _encode_string(current)
            elif isinstance(current, CanonicalInteger):
                _require_integer_lexeme(current.lexeme)
                chunk = current.lexeme.encode("ascii")
            elif isinstance(current, CanonicalArray):
                if type(current.items) is not tuple:
                    raise ValueError(_INVALID_NODE)
                chunk = b"["
                pending.append(_EncodedToken(b"]"))
                for index in range(len(current.items) - 1, -1, -1):
                    _require_value_kind(current.items[index])
                    pending.append(current.items[index])
                    if index:
                        pending.append(_EncodedToken(b","))
            else:
                _require_record_entries(current.entries)
                chunk = b"{"
                pending.append(_EncodedToken(b"}"))
                for index in range(len(current.entries) - 1, -1, -1):
                    key, child = current.entries[index]
                    pending.extend((child, _EncodedToken(b":"), key))
                    if index:
                        pending.append(_EncodedToken(b","))
        if len(output) + len(chunk) > max_bytes:
            raise ValueError(_INVALID_BOUND)
        output.extend(chunk)
    return bytes(output)


def require_record_keys(value: CanonicalValue, keys: tuple[str, ...]) -> CanonicalRecord:
    """收窄闭合对象，并要求完整且唯一的预期键集合。

    Args:
        value: 待收窄语法节点。
        keys: 按 UTF-8 排序、无重复的完整预期键。
    Returns:
        原对象自身，不复制或补缺字段。
    Raises:
        ValueError: 节点或预期键无效，或发生 missing/extra。
    """
    if type(value) is not CanonicalRecord or type(keys) is not tuple:
        raise ValueError(_INVALID_NODE)
    _require_record_entries(value.entries)
    previous: bytes | None = None
    for key in keys:
        _require_string(key)
        encoded_key = key.encode("utf-8")
        if previous is not None and previous >= encoded_key:
            raise ValueError(_INVALID_NODE)
        previous = encoded_key
    if tuple(key for key, _ in value.entries) != keys:
        raise ValueError(_INVALID_JSON)
    return value


def _compare_integer_lexemes(left: str, right: str) -> int:
    """按符号、长度和字典序比较已验证整数，不转换大整数。

    Args:
        left: 左整数词元。
        right: 右整数词元。
    Returns:
        小于、等于、大于时分别返回 -1、0、1。
    Raises:
        无。
    """
    left_negative = left.startswith("-")
    right_negative = right.startswith("-")
    if left_negative != right_negative:
        return -1 if left_negative else 1
    left_digits = left[1:] if left_negative else left
    right_digits = right[1:] if right_negative else right
    if len(left_digits) != len(right_digits):
        comparison = -1 if len(left_digits) < len(right_digits) else 1
    else:
        comparison = (left_digits > right_digits) - (left_digits < right_digits)
    return -comparison if left_negative else comparison


def _integer_to_lexeme(value: int) -> str:
    """分块产生边界词元，不调用巨大整数的 str 转换。

    Args:
        value: 已验证的 exact int 边界。
    Returns:
        最短 ASCII 十进制词元。
    Raises:
        无。
    """
    magnitude = abs(value)
    chunks: list[str] = []
    while magnitude >= _DECIMAL_CHUNK_BASE:
        magnitude, remainder = divmod(magnitude, _DECIMAL_CHUNK_BASE)
        chunks.append(f"{remainder:0{_DECIMAL_CHUNK_DIGITS}d}")
    digits = str(magnitude) + "".join(reversed(chunks))
    return "-" + digits if value < 0 else digits


def _integer_from_lexeme(lexeme: str) -> int:
    """只在判界后分块构造整数，不修改进程的位数限制。

    Args:
        lexeme: 已验证且处于要求区间内的整数词元。
    Returns:
        与词元严格相等的 built-in int。
    Raises:
        无。
    """
    negative = lexeme.startswith("-")
    start = 1 if negative else 0
    result = 0
    for offset in range(start, len(lexeme), _DECIMAL_CHUNK_DIGITS):
        chunk = lexeme[offset : offset + _DECIMAL_CHUNK_DIGITS]
        result = result * 10 ** len(chunk) + int(chunk)
    return -result if negative else result


def require_bounded_integer(value: CanonicalValue, *, minimum: int, maximum: int) -> int:
    """将整数词元收窄到闭区间，拒绝 bool 和超长越界整数。

    Args:
        value: 必须是 exact CanonicalInteger 的节点。
        minimum: exact int 下界。
        maximum: exact int 上界。
    Returns:
        已通过区间检查的 built-in int。
    Raises:
        ValueError: 类型、边界或值不合法。
    """
    if type(minimum) is not int or type(maximum) is not int or minimum > maximum:
        raise ValueError(_INVALID_BOUND)
    if type(value) is not CanonicalInteger:
        raise ValueError(_INVALID_NODE)
    _require_integer_lexeme(value.lexeme)
    if _compare_integer_lexemes(value.lexeme, _integer_to_lexeme(minimum)) < 0:
        raise ValueError(_INVALID_BOUND)
    if _compare_integer_lexemes(value.lexeme, _integer_to_lexeme(maximum)) > 0:
        raise ValueError(_INVALID_BOUND)
    return _integer_from_lexeme(value.lexeme)
