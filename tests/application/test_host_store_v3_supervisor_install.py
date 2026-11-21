"""独立解码并核对 Host Store V3 两份请求绑定描述符。"""

import os
import plistlib
import re
import shlex
from hashlib import sha256
from pathlib import Path
from typing import Literal, cast

import pytest

from dayu.packaging.host_store_v3 import install_supervisor as supervisor

_BindingPlatform = Literal["MACOS", "LINUX"]
_REQUEST = bytes.fromhex("11" * 16)
_REQUEST_SHA = bytes.fromhex("22" * 32)
_AUTHORITY_SHA = bytes.fromhex("33" * 32)
_META = ("Request-Id", "Request-SHA256", "Deployment-Authority-SHA256")
_MAC_PYTHON = '/Users/用户/Python & "3"/bin/python'
_MAC_WORKSPACE = '/Users/用户/工作 区 & "蓝"'
_LINUX_PYTHON = '/home/用户/Python "3"\\bin/python%v'
_LINUX_WORKSPACE = '/home/用户/工作 区\\100%"蓝"'
_MAC_SHA = "553085c9da7c37cde1d53f569244b1d8debb966fa6a8064286714d656849b5c7"
_LINUX_SHA = "70b730ae06976faa67f39df5b89b34aaa22a2861466601fe599930836c0df3a8"
_BINDING_INVALID = "HOST_STORE_SUPERVISOR_REQUEST_BINDING_INVALID"
_DOLLAR_INVALID = "HOST_STORE_SYSTEMD_DOLLAR_EXPANSION_INVALID"
_SYSTEMD_INVALID = "HOST_STORE_SYSTEMD_EXECSTART_CODEC_INVALID"
_MAC_RESOURCE = Path("assets/macos/com.dayu.host-store-v3-runtime-broker.plist")
_FIXED_ARGV = ("-I", "-m", "dayu.packaging.host_store_v3.runtime_broker", "--cutover-bootstrap", "--workspace-root")
_SYSTEMD_VARIABLE = r'"(?:[^"\\\r\n$]|\\["\\])*"'
_SYSTEMD_ARGV = re.compile(_SYSTEMD_VARIABLE + " " + re.escape(" ".join(_FIXED_ARGV)) + " " + _SYSTEMD_VARIABLE)
_MANAGER_ENVIRONMENTS = ({"VAR": "changed work"}, {"VAR": ""}, {})


def _render(platform: _BindingPlatform, python: str, workspace: str) -> bytes:
    """将固定黄金身份和两个路径交给被测描述符渲染器。

    Args:
        platform: 被测目标平台。
        python: 解释器候选路径。
        workspace: 工作区候选路径。
    Returns:
        对应的完整描述符字节。
    Raises:
        ValueError: 被测渲染器拒绝请求。
    """
    return supervisor._render_host_store_v3_supervisor_unit_v1(
        platform, request_id=_REQUEST, canonical_request_sha256=_REQUEST_SHA, deployment_authority_sha256=_AUTHORITY_SHA,
        python_executable=python, workspace_root=workspace,
    )


def _metadata(raw: bytes, platform: _BindingPlatform) -> tuple[str, str, str]:
    """按平台固定位置独立解读纯注释中的原三字段。

    Args:
        raw: 要检查的描述符内容。
        platform: 原描述符平台。
    Returns:
        请求 ID、请求摘要和部署证明摘要的小写文本。
    Raises:
        AssertionError: 注释位置、顺序、唯一性或字节形状不符。
    """
    lines = raw.decode("utf-8").split("\n")
    start = 2 if platform == "MACOS" else 0
    if platform == "MACOS":
        assert raw.count(b"<!--") == raw.count(b"-->") == 3
    else:
        assert sum(line.lstrip().startswith("#") for line in lines) == 3
    values: list[str] = []
    for line, key, width in zip(lines[start:start + 3], _META, (32, 64, 64), strict=True):
        prefix, suffix = ("<!-- ", " -->") if platform == "MACOS" else ("# ", "")
        match = re.fullmatch(rf"{prefix}X-Dayu-HostStore-V3-{key}: ([0-9a-f]{{{width}}}){suffix}", line)
        assert match is not None
        values.append(match[1])
    return values[0], values[1], values[2]


def _decode_systemd(raw: bytes) -> tuple[str, ...]:
    """独立核对固定 systemd fixture 的字段、引号和可译百分号。

    Args:
        raw: 要解码的实际渲染字节。
    Returns:
        独立解码出的七个 exec argv 值。
    Raises:
        AssertionError: 描述符多出字段或 token 不符合所支持的固定语法。
    """
    metadata = _metadata(raw, "LINUX")
    assert len(metadata) == 3
    lines = raw.decode("utf-8").split("\n")
    assert lines[3:7] == ["[Unit]", "Description=Dayu HostStore V3 runtime broker", "[Service]", "Type=simple"]
    assert lines[8:] == ["Restart=on-failure", ""]
    key, sep, command = lines[7].partition("=")
    assert (key, sep) == ("ExecStart", "=") and _SYSTEMD_ARGV.fullmatch(command) is not None
    tokens = shlex.split(command, comments=False, posix=True)
    assert len(tokens) == 7 and tuple(tokens[1:6]) == _FIXED_ARGV
    assert all(re.fullmatch(r"(?:[^%]|%%)*", tokens[index]) for index in (0, 6))
    return (tokens[0].replace("%%", "%"), *tokens[1:6], tokens[6].replace("%%", "%"))


def _expand_unsafe_variables(token: str, environment: dict[str, str]) -> str:
    """用宽松变量替换对照验证有美元标记的路径无法保持同值。

    Args:
        token: 测试 argv 中的一个值。
        environment: 测试环境的变量设定。
    Returns:
        宽松替换后用于比对的路径。
    Raises:
        无。
    """
    return re.sub(r"\$\{([A-Z_]+)\}|\$([A-Z_]+)", lambda match: environment.get(match[1] or match[2], ""), token)


def test_request_bound_plist_matches_design_and_decodes_exactly() -> None:
    """比对真实 plist 字节锚点、注释和独立的 plist 语义。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一规范字节或 argv 漂移。
    """
    raw = _render("MACOS", _MAC_PYTHON, _MAC_WORKSPACE)
    assert (len(raw), raw.count(b"\n"), sha256(raw).hexdigest()) == (1074, 28, _MAC_SHA)
    assert _metadata(raw, "MACOS") == (_REQUEST.hex(), _REQUEST_SHA.hex(), _AUTHORITY_SHA.hex())
    assert plistlib.loads(raw) == {
        "Label": "com.dayu.host-store-v3-runtime-broker",
        "ProgramArguments": [_MAC_PYTHON, *_FIXED_ARGV, _MAC_WORKSPACE],
        "RunAtLoad": False,
        "KeepAlive": {"SuccessfulExit": False},
    }


def test_request_bound_systemd_matches_design_and_decodes_exactly() -> None:
    """比对实际 unit 字节锚点并独立验证 hostile argv。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 规范字节、注释或任一解释值漂移。
    """
    raw = _render("LINUX", _LINUX_PYTHON, _LINUX_WORKSPACE)
    assert (len(raw), raw.count(b"\n"), sha256(raw).hexdigest()) == (559, 9, _LINUX_SHA)
    assert _metadata(raw, "LINUX") == (_REQUEST.hex(), _REQUEST_SHA.hex(), _AUTHORITY_SHA.hex())
    argv = _decode_systemd(raw)
    assert argv == (_LINUX_PYTHON, *_FIXED_ARGV, _LINUX_WORKSPACE)
    for environment in _MANAGER_ENVIRONMENTS:
        assert tuple(_expand_unsafe_variables(value, environment) for value in argv) == argv


@pytest.mark.parametrize("token", ("/home/u/$VAR", "/home/u/${VAR}"))
@pytest.mark.parametrize("environment", _MANAGER_ENVIRONMENTS)
def test_systemd_rejects_dollar_for_each_variable_path(token: str, environment: dict[str, str]) -> None:
    """验证两种美元形式在三种环境均不得进入任一可变 token。

    Args:
        token: 原带美元标记的绝对路径。
        environment: 对照环境的输入。
    Returns:
        无。
    Raises:
        AssertionError: 不安全值还能进入被测描述符。
    """
    assert _expand_unsafe_variables(token, environment) != token
    for python, workspace in ((token, _LINUX_WORKSPACE), (_LINUX_PYTHON, token)):
        with pytest.raises(ValueError, match=_DOLLAR_INVALID):
            _render("LINUX", python, workspace)


@pytest.mark.parametrize("token", (
    "relative/python", "/../python", "/home//python", "/home/./python", "/home/python/",
    "/home/\x00python", "/home/\npython", "/home/\x85python", "/home/cafe\u0301/python", "/home/\ud800",
))
def test_systemd_rejects_invalid_posix_path_text(token: str) -> None:
    """在输入边界拒绝非规范路径、Unicode 控制字符和非法 UTF-8。

    Args:
        token: 单项错误路径文本。
    Returns:
        无。
    Raises:
        AssertionError: 错误路径被当成可渲染 token。
    """
    with pytest.raises(ValueError, match=_SYSTEMD_INVALID):
        _render("LINUX", token, _LINUX_WORKSPACE)
    with pytest.raises(ValueError, match=_BINDING_INVALID):
        _render("MACOS", _MAC_PYTHON, token)


def test_render_uses_one_pass_for_paths_and_binds_each_identity() -> None:
    """确认输入路径中的标记字样只属数据，并独立对回三个请求字段。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 可变值被二次替换或请求身份被复用。
    """
    python = "/home/@WORKSPACE_ROOT@/python"
    workspace = "/home/@REQUEST_ID@"
    first = _render("LINUX", python, workspace)
    assert _decode_systemd(first) == (python, *_FIXED_ARGV, workspace)
    second = supervisor._render_host_store_v3_supervisor_unit_v1(
        "LINUX", request_id=b"R" * 16, canonical_request_sha256=b"Q" * 32, deployment_authority_sha256=b"A" * 32,
        python_executable=python, workspace_root=workspace,
    )
    assert _metadata(second, "LINUX") == (("52" * 16), ("51" * 32), ("41" * 32))
    assert _decode_systemd(second) == _decode_systemd(first)
    assert second != first


def test_render_rejects_unknown_platform_or_invalid_metadata() -> None:
    """核对平台闭集、三个身份的精确类型和字节宽度。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误字段组合被接受。
    """
    cases: tuple[tuple[_BindingPlatform, bytes, bytes, bytes], ...] = (
        (cast(_BindingPlatform, "DARWIN"), _REQUEST, _REQUEST_SHA, _AUTHORITY_SHA),
        ("MACOS", _REQUEST[:-1], _REQUEST_SHA, _AUTHORITY_SHA),
        ("MACOS", _REQUEST, cast(bytes, bytearray(_REQUEST_SHA)), _AUTHORITY_SHA),
        ("LINUX", _REQUEST, _REQUEST_SHA, _AUTHORITY_SHA + b"A"),
    )
    for platform, request, digest, authority in cases:
        with pytest.raises(ValueError, match=_BINDING_INVALID):
            supervisor._render_host_store_v3_supervisor_unit_v1(
                platform, request_id=request, canonical_request_sha256=digest, deployment_authority_sha256=authority,
                python_executable=_MAC_PYTHON, workspace_root=_MAC_WORKSPACE,
            )


@pytest.mark.parametrize("fault", ("missing", "changed", "symlink", "hardlink", "directory_alias", "case_alias"))
def test_render_rejects_changed_or_aliased_resource(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """从独立临时包路径验证模板的实际读取与字节锚点。

    Args:
        tmp_path: 临时包根。
        monkeypatch: 将被测模块文件位置绑定到该根。
        fault: 当前原生资源故障。
    Returns:
        无。
    Raises:
        AssertionError: 缺失、别名或非原字节可被渲染。
    """
    raw = (Path(supervisor.__file__).parent / _MAC_RESOURCE).read_bytes()
    target = tmp_path / _MAC_RESOURCE
    target.parent.mkdir(parents=True)
    outside = tmp_path / "separate-template"
    outside.write_bytes(raw)
    if fault == "changed":
        target.write_bytes(raw.replace(b"Request-Id:", b"Request-ID:", 1))
    elif fault == "symlink":
        target.symlink_to(outside)
    elif fault == "hardlink":
        os.link(outside, target)
    elif fault == "directory_alias":
        moved = target.parent.with_name("moved")
        target.parent.rename(moved)
        (moved / target.name).write_bytes(raw)
        target.parent.symlink_to(moved, target_is_directory=True)
    elif fault == "case_alias":
        target.with_name(target.name.upper()).write_bytes(raw)
    monkeypatch.setattr(supervisor, "__file__", str(tmp_path / "install_supervisor.py"))
    with pytest.raises(ValueError, match=_BINDING_INVALID):
        _render("MACOS", _MAC_PYTHON, _MAC_WORKSPACE)
