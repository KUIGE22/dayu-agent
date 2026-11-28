"""从随包固定模板渲染 Host Store V3 请求绑定的 supervisor 描述符。"""

import os
import stat
from hashlib import sha256
from pathlib import Path
from re import compile as compile_pattern
from typing import Literal
from unicodedata import category, normalize
from xml.sax.saxutils import escape

_Platform = Literal["MACOS", "LINUX"]
_BINDING_INVALID = "HOST_STORE_SUPERVISOR_REQUEST_BINDING_INVALID"
_DOLLAR_INVALID = "HOST_STORE_SYSTEMD_DOLLAR_EXPANSION_INVALID"
_SYSTEMD_INVALID = "HOST_STORE_SYSTEMD_EXECSTART_CODEC_INVALID"
_REQUEST_ID_SIZE = 16
_DIGEST_SIZE = 32
_MARKERS = (
    b"@REQUEST_ID@", b"@REQUEST_SHA256@", b"@DEPLOYMENT_AUTHORITY_SHA256@",
    b"@PYTHON_EXECUTABLE@", b"@WORKSPACE_ROOT@",
)
_MARKER = compile_pattern(rb"@[A-Z_0-9]+@")
_TEMPLATES: dict[_Platform, tuple[tuple[str, ...], int, str]] = {
    "MACOS": (
        ("assets", "macos", "com.dayu.host-store-v3-runtime-broker.plist"), 909,
        "673ae9f5b2e0712999bf4390a7aa58f486b812cc11d5e1c2210b383d6904587b",
    ),
    "LINUX": (
        ("assets", "linux", "dayu-host-store-v3-runtime-broker.service"), 410,
        "d5ddd19258c83fdbb296157986f1e955e4302934880b16322776cb198b3776cb",
    ),
}


class _SupervisorUnitRenderError(ValueError):
    """请求字段或随包模板不符合固定渲染合同。"""


def _read_unit_template(platform: _Platform) -> bytes:
    """读取被选平台的闭合随包模板。

    Args:
        platform: 目标平台枚举值。
    Returns:
        通过固定字节、长度及五个有序标记核对的原资源。
    Raises:
        _SupervisorUnitRenderError: 路径、资源或固定标记失配。
    """
    parts, size, digest = _TEMPLATES[platform]
    path = Path(__file__).parent
    try:
        for part in parts:
            # 按磁盘拼写核对，避免不区分大小写的文件系统接受路径别名。
            if part not in os.listdir(path):
                raise _SupervisorUnitRenderError(_BINDING_INVALID)
            path /= part
            if path.is_symlink():
                raise _SupervisorUnitRenderError(_BINDING_INVALID)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != size:
                raise _SupervisorUnitRenderError(_BINDING_INVALID)
            raw = stream.read(size + 1)
    except OSError:
        raise _SupervisorUnitRenderError(_BINDING_INVALID) from None
    if len(raw) != size or sha256(raw).hexdigest() != digest or tuple(_MARKER.findall(raw)) != _MARKERS:
        raise _SupervisorUnitRenderError(_BINDING_INVALID)
    return raw


def _render_path(platform: _Platform, value: str) -> bytes:
    """校验绝对路径文本并按目标语法编码一个路径值。

    Args:
        platform: 目标平台枚举值。
        value: 保留路径原字符的规范 POSIX 绝对路径。
    Returns:
        可放入对应模板的 UTF-8 XML 文本或 systemd 引号 token。
    Raises:
        _SupervisorUnitRenderError: 路径、字符或 systemd 环境替换约束失配。
    """
    invalid = _SYSTEMD_INVALID if platform == "LINUX" else _BINDING_INVALID
    if (
        type(value) is not str or not value.startswith("/") or normalize("NFC", value) != value
        or (value != "/" and any(part in ("", ".", "..") for part in value[1:].split("/")))
        or any(category(character) == "Cc" for character in value)
    ):
        raise _SupervisorUnitRenderError(invalid)
    if platform == "LINUX":
        if "$" in value:
            raise _SupervisorUnitRenderError(_DOLLAR_INVALID)
        token = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        rendered = '"' + token + '"'
    else:
        if "\ufffe" in value or "\uffff" in value:
            raise _SupervisorUnitRenderError(invalid)
        rendered = escape(value, {'"': "&quot;"})
    try:
        return rendered.encode("utf-8")
    except UnicodeEncodeError:
        raise _SupervisorUnitRenderError(invalid) from None


def _render_host_store_v3_supervisor_unit_v1(
    platform: _Platform,
    *,
    request_id: bytes,
    canonical_request_sha256: bytes,
    deployment_authority_sha256: bytes,
    python_executable: str,
    workspace_root: str,
) -> bytes:
    """使用给定请求投影渲染固定的七参数 supervisor 描述符。

    Args:
        platform: MACOS 或 LINUX。
        request_id: 原请求的 16 字节标识。
        canonical_request_sha256: 原完整规范请求摘要。
        deployment_authority_sha256: 原部署证明摘要。
        python_executable: 规范 Python 解释器绝对路径。
        workspace_root: 规范工作区绝对路径。
    Returns:
        含原请求绑定注释及单个最终 LF 的描述符字节。
    Raises:
        _SupervisorUnitRenderError: 请求字段或原模板失配。
    """
    if (
        type(platform) is not str or platform not in _TEMPLATES
        or type(request_id) is not bytes or len(request_id) != _REQUEST_ID_SIZE
        or type(canonical_request_sha256) is not bytes or len(canonical_request_sha256) != _DIGEST_SIZE
        or type(deployment_authority_sha256) is not bytes or len(deployment_authority_sha256) != _DIGEST_SIZE
    ):
        raise _SupervisorUnitRenderError(_BINDING_INVALID)
    values = (
        request_id.hex().encode("ascii"),
        canonical_request_sha256.hex().encode("ascii"),
        deployment_authority_sha256.hex().encode("ascii"),
        _render_path(platform, python_executable),
        _render_path(platform, workspace_root),
    )
    substitutions: dict[bytes, bytes] = dict(zip(_MARKERS, values, strict=True))
    # 单遍处理固定模板，输入路径即便含标记字样也只作为数据保留。
    return _MARKER.sub(lambda match: substitutions[match[0]], _read_unit_template(platform))
