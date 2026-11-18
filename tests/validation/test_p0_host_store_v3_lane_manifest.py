"""P0 独立生命周期 owner：只读 pre/post 与便携冻结配置的合成自测。"""

from __future__ import annotations

import base64
import hashlib
import importlib
import os
from pathlib import Path
import re
import stat
import sys
import tomllib

import pytest

from dayu.contracts.agent_canonical_json import CanonicalArray, CanonicalInteger, CanonicalRecord, CanonicalValue, parse_canonical_json


_ROOT = Path(__file__).resolve().parents[2]
_MANIFEST = _ROOT / "tests/validation/p0_host_store_v3_lane_manifest.json"
_DESIGN_SHA = "89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81"
_PRODUCER = ".coverage.sa98.p0"
_OWNER = "tests/validation/test_p0_host_store_v3_lane_manifest.py"
_COVERAGE_OWNER = "tests/validation/test_p0_host_store_v3_coverage_inputs.py"
_AUTHORITY = {
    "V9": (b"~~~host-public-contract id=P0_HOST_PUBLIC_CONTRACT_V9\n", "a7314909d95171d7ff7552424fbfea027f556d0a685254c3ce2b238c7bd615e1", "db93461f3d363facd9b4cca4fa04be0258a198b2c6369e061800073c04bbe04b", 385, 144656),
    "P0_PATHS": (b"~~~repo-paths id=P0\n", "0edfe3e90e0c14bb20bbb31734cd6c81374aff773d32b9d7dfad221d7dbc958b", "d559e7b2e1943eff54200b0ae7e2becb627217fdfd21035871abfc7e7c801822", 25, 1276),
    "P0_LANE": (b"~~~text\n", "89a7d711b6d5a3bfd99f3bf63aeef1484b3a0414bf1177b91029d1fc53dd7757", "ac25001937382f4278cb772c1752022e68e652960fb542607c04580bbb57b8e8", 50, 2797),
}
_SOURCE_HASHES = {
    "dayu/host/host_store.py": "ec1a7e9739c59b2a62c5b74360f8a3ed26946f5391995313eee27bcc83533607",
    "dayu/host/host_store_v3_quiescence.py": "b766eb3535c4425dba8d9827111b29a0e4106361f4d452185959bbf985dd4cf0",
    "dayu/contracts/official_launcher_evidence.py": "dc2a64f0abf33b8634edde914faeb9b31e3dd96ba85954f33221f810095b4b43",
    "dayu/packaging/host_store_v3/runtime_broker.py": "c57c5b3e5eb4181bfe5e80006ac111b5170c450c8d137702a00e9f8c9de8c880",
}
_BASE_DEPS_SHA = "e4dc7f28daf7f57d742a3e7d2cd29f2e749055698b05dfe627c34a83326d5b20"
_OPTIONAL_DEPS_SHA = "f880e008e909e9dab8867cb94658f62fe4846bd7387d26ecf396164b8079492c"


def _record(value: CanonicalValue) -> dict[str, CanonicalValue]:
    """读取严格 JSON 对象。

    Args:
        value: 已解析节点。
    Returns:
        不含重复键的映射。
    Raises:
        AssertionError: 类型错误。
    """
    assert isinstance(value, CanonicalRecord)
    return dict(value.entries)


def _text(value: CanonicalValue) -> str:
    """读取 exact 字符串。

    Args:
        value: 已解析节点。
    Returns:
        字符串。
    Raises:
        AssertionError: 类型错误。
    """
    assert type(value) is str
    return value


def _strings(value: CanonicalValue) -> tuple[str, ...]:
    """读取保留顺序及重复的字符串数组。

    Args:
        value: 已解析数组。
    Returns:
        完整有序字符串。
    Raises:
        AssertionError: 类型错误。
    """
    assert isinstance(value, CanonicalArray)
    return tuple(_text(item) for item in value.items)


def _number(value: CanonicalValue) -> int:
    """读取小整数，bool 不视为整数。

    Args:
        value: 严格整数词元。
    Returns:
        对应整数。
    Raises:
        AssertionError: 非整数或不必要的大数。
    """
    assert isinstance(value, CanonicalInteger) and len(value.lexeme) <= 9
    return int(value.lexeme)


def _decode(text: str) -> bytes:
    """核最短 base64url 后解码便携 preimage。

    Args:
        text: 无padding编码。
    Returns:
        精确原字节。
    Raises:
        AssertionError: 非规范编码。
        ValueError: 编码损坏。
    """
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    assert base64.urlsafe_b64encode(raw).decode().rstrip("=") == text
    return raw


def _manifest() -> dict[str, CanonicalValue]:
    """通过已有 typed JSON owner 读取本仓库配置，不依赖外部设计路径。

    Args:
        无。
    Returns:
        严格对象。
    Raises:
        OSError: 文件不可读。
        ValueError: JSON 非法。
    """
    raw = _MANIFEST.read_bytes()
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    # 本配置文件约定一个文本LF；原runtime wire与frozen preimage不作剥离。
    payload = raw[:-1]
    return _record(parse_canonical_json(payload, max_bytes=len(payload)))


def _values(rows: tuple[tuple[str, str], ...], key: str) -> tuple[str, ...]:
    """按 ordered rows 提取可重复 key，不用 dict 吞重复。

    Args:
        rows: 冻结逐行字段。
        key: 固定字段名。
    Returns:
        文档顺序的全部值。
    Raises:
        无。
    """
    return tuple(value for name, value in rows if name == key)


def _one(rows: tuple[tuple[str, str], ...], key: str) -> str:
    """读取恰好一次出现的冻结标量。

    Args:
        rows: 冻结逐行字段。
        key: 固定字段。
    Returns:
        唯一值。
    Raises:
        AssertionError: 缺失或重复。
    """
    values = _values(rows, key)
    assert len(values) == 1
    return values[0]


def _authority(metadata: dict[str, CanonicalValue]) -> dict[str, bytes]:
    """只核本 P0 测试拥有的三段固定字节，不实现外部控制台账 parser。

    Args:
        metadata: 便携外层元数据。
    Returns:
        三块的精确内文字节。
    Raises:
        AssertionError: tag、唯一性、最终LF、字节或摘要不符。
    """
    assert _text(metadata["source_design_sha256"]) == _DESIGN_SHA
    blocks = _record(metadata["authority_blocks"])
    assert set(blocks) == set(_AUTHORITY)
    result: dict[str, bytes] = {}
    for key, (opener, tagged_hash, interior_hash, lines, size) in _AUTHORITY.items():
        block = _record(blocks[key])
        assert set(block) == {"tagged_preimage_b64u", "tagged_sha256", "interior_sha256", "interior_line_count", "interior_byte_count"}
        raw = _decode(_text(block["tagged_preimage_b64u"]))
        assert raw.startswith(opener) and raw.endswith(b"~~~\n") and raw.count(opener) == 1
        assert raw.count(b"\n~~~\n") == 1
        interior = raw[len(opener):-4]
        assert hashlib.sha256(raw).hexdigest() == _text(block["tagged_sha256"]) == tagged_hash
        assert hashlib.sha256(interior).hexdigest() == _text(block["interior_sha256"]) == interior_hash
        assert len(interior) == _number(block["interior_byte_count"]) == size
        assert len(interior.splitlines()) == _number(block["interior_line_count"]) == lines
        result[key] = interior
    return result


def _lane(manifest: dict[str, CanonicalValue]) -> dict[str, CanonicalValue]:
    """核单 lane 全部 ordered configuration 对冻结50行逐项相等。

    Args:
        manifest: 当前或合成配置。
    Returns:
        通过完整身份核验的单 lane。
    Raises:
        AssertionError: 任意数量、顺序、字段或身份漂移。
    """
    assert set(manifest) == {"schema", "lanes", "metadata"}
    metadata = _record(manifest["metadata"])
    assert set(metadata) == {"source_design_sha256", "authority_blocks", "dependency_baseline", "execution_binding", "production_source_sha256"}
    blocks = _authority(metadata)
    split_rows = tuple(tuple(line.split("=", 1)) for line in blocks["P0_LANE"].decode().splitlines())
    assert all(len(row) == 2 for row in split_rows)
    rows = tuple((row[0], row[1]) for row in split_rows)
    assert _text(manifest["schema"]) == _one(rows, "schema") == "P0_HOST_STORE_V3_LANE_MANIFEST_V11"
    lanes = manifest["lanes"]
    assert isinstance(lanes, CanonicalArray) and len(lanes.items) == 1
    lane = _record(lanes.items[0])
    assert set(lane) == {"producer", "test_paths", "producer_operands", "producer_argv", "standalone_invocations", "production_includes", "readme_facts", "fixtures", "lifecycle_owner", "coverage_inputs_owner", "ephemeral_smoke_test", "console_entrypoint"}
    assert _text(lane["producer"]) == _one(rows, "producer") == _PRODUCER
    for field, row, count_key, count in (
        ("test_paths", "test_path", "test_path_count", 9),
        ("producer_operands", "producer_test", "producer_operand_count", 8),
        ("production_includes", "include", "include_count", 4),
        ("fixtures", "fixture", "fixture_count", 4),
    ):
        actual = _strings(lane[field])
        assert actual == _values(rows, row) and len(actual) == len(set(actual)) == count
        assert _one(rows, count_key) == str(count)
    assert _strings(lane["producer_argv"]) == (".venv/bin/python", "-m", "coverage", "run", "--branch", "-m", "pytest", "-q", *_values(rows, "producer_test"))
    standalone = lane["standalone_invocations"]
    assert isinstance(standalone, CanonicalArray)
    assert tuple(" ".join(_strings(item)) for item in standalone.items) == _values(rows, "standalone")
    assert len(standalone.items) == int(_one(rows, "standalone_invocation_count")) == 2
    facts = lane["readme_facts"]
    assert isinstance(facts, CanonicalArray)
    assert tuple(":".join(_strings(item)) for item in facts.items) == _values(rows, "readme_fact")
    assert len(facts.items) == int(_one(rows, "readme_fact_count")) == 12
    assert _text(lane["lifecycle_owner"]) == _OWNER and _OWNER not in _strings(lane["producer_operands"])
    assert _text(lane["coverage_inputs_owner"]) == _COVERAGE_OWNER
    assert _text(lane["ephemeral_smoke_test"]) == _one(rows, "ephemeral_smoke_test")
    assert _text(lane["console_entrypoint"]) == _one(rows, "console_entrypoint")
    paths = blocks["P0_PATHS"].decode().splitlines()
    assert len(paths) == 25 and len(set(paths)) == 25
    assert all(re.fullmatch(r"(CREATE|MODIFY) [A-Za-z0-9_./-]+", line) for line in paths)
    assert sum(line.startswith("CREATE ") for line in paths) == 19
    assert sum(line.startswith("MODIFY ") for line in paths) == 6
    owned = {line.split(" ", 1)[1] for line in paths}
    assert len(owned) == 25
    assert all(path in owned for path in (*_strings(lane["test_paths"]), *_strings(lane["fixtures"]), *_strings(lane["production_includes"])))
    hashes = _record(_record(manifest["metadata"])["production_source_sha256"])
    assert {name: _text(value) for name, value in hashes.items()} == _SOURCE_HASHES
    return lane


def _assert_dependencies(root: Path, metadata: dict[str, CanonicalValue]) -> None:
    """比对原依赖 raw arrays 与 uv.lock 缺席，不安装或加载环境配置。

    Args:
        root: 合成或真实仓库根。
        metadata: baseline元数据。
    Returns:
        无。
    Raises:
        AssertionError: raw声明或lock身份改变。
    """
    baseline = _record(metadata["dependency_baseline"])
    assert set(baseline) == {"project_name", "project_version", "base_dependencies", "optional_dependencies", "raw_base_toml_b64u", "raw_optional_toml_b64u", "uv_lock"}
    current = (root / "pyproject.toml").read_bytes()
    for field, pattern, expected in (
        ("raw_base_toml_b64u", rb"(?ms)^dependencies = \[\n.*?^\]\n", _BASE_DEPS_SHA),
        ("raw_optional_toml_b64u", rb"(?ms)^\[project.optional-dependencies\]\n.*?(?=^\[)", _OPTIONAL_DEPS_SHA),
    ):
        raw = _decode(_text(baseline[field]))
        assert hashlib.sha256(raw).hexdigest() == expected
        match = re.search(pattern, current)
        assert match is not None and match.group() == raw
    assert _text(baseline["project_name"]) == "dayu-agent" and b'name = "dayu-agent"\n' in current
    assert _text(baseline["project_version"]) == "0.1.4" and b'version = "0.1.4"\n' in current
    assert _text(baseline["uv_lock"]) == "ABSENT" and not os.path.lexists(root / "uv.lock")
    assert len(_strings(baseline["base_dependencies"])) == 24
    optional = _record(baseline["optional_dependencies"])
    assert tuple(optional) == ("browser", "dev", "test", "web")
    assert {name: len(_strings(value)) for name, value in optional.items()} == {"browser": 2, "web": 1, "test": 6, "dev": 8}
    # TOML仅解释已逐字节冻结的项目元数据，不实现C5的PEP508投影。
    project = tomllib.loads(current.decode())["project"]
    assert project["name"] == _text(baseline["project_name"])
    assert project["version"] == _text(baseline["project_version"])
    assert tuple(project["dependencies"]) == _strings(baseline["base_dependencies"])
    assert {name: tuple(values) for name, values in project["optional-dependencies"].items()} == {name: _strings(value) for name, value in optional.items()}


def _assert_readme(text: str, lane: dict[str, CanonicalValue]) -> None:
    """核12个 exact独立行及4fixture和三owner路径。

    Args:
        text: README全文。
        lane: 已验证配置。
    Returns:
        无。
    Raises:
        AssertionError: 行重复、空格、值或owner漂移。
    """
    facts = lane["readme_facts"]
    assert isinstance(facts, CanonicalArray)
    lines = text.splitlines()
    for item in facts.items:
        key, value = _strings(item)
        assert lines.count(key + "=" + value) == 1
        assert sum(line.split("=", 1)[0].strip() == key for line in lines) == 1
    for path in (*_strings(lane["fixtures"]), _text(lane["lifecycle_owner"]), _text(lane["coverage_inputs_owner"]), _text(lane["ephemeral_smoke_test"])):
        assert path in text


def _assert_binding(metadata: dict[str, CanonicalValue]) -> None:
    """绑定隔离cwd与已核3.11工具，不使用Main源码origin。

    Args:
        metadata: 执行绑定元数据。
    Returns:
        无。
    Raises:
        AssertionError: cwd/tool版本、路径或二进制身份不符。
    """
    binding = _record(metadata["execution_binding"])
    assert set(binding) == {"source_root", "tool_python", "tool_python_resolved", "tool_python_sha256", "python_major_minor"}
    assert _text(binding["source_root"]) == "TEST_OWNER_ROOT"
    assert Path.cwd().resolve() == _ROOT
    assert sys.version_info[:2] == (3, 11)
    versions = binding["python_major_minor"]
    assert isinstance(versions, CanonicalArray) and tuple(_number(value) for value in versions.items) == (3, 11)
    tool = Path(_text(binding["tool_python"]))
    resolved = Path(_text(binding["tool_python_resolved"]))
    assert Path(sys.executable).absolute() == tool and tool.resolve() == resolved
    assert hashlib.sha256(resolved.read_bytes()).hexdigest() == _text(binding["tool_python_sha256"])


def _assert_sources(root: Path) -> None:
    """核四个实际测量module来自隔离accepted文件。

    Args:
        root: 仓库根。
    Returns:
        无。
    Raises:
        AssertionError: 来源或字节不符。
    """
    for path, expected in _SOURCE_HASHES.items():
        source = root / path
        assert hashlib.sha256(source.read_bytes()).hexdigest() == expected
        module = importlib.import_module(path[:-3].replace("/", "."))
        assert module.__file__ is not None and Path(module.__file__).resolve() == source.resolve()


def _assert_repository(manifest: dict[str, CanonicalValue]) -> dict[str, CanonicalValue]:
    """正式稳定窗口检查全路径/README/deps/tool/source，不作任何修复。

    Args:
        manifest: 当前配置。
    Returns:
        已验证lane。
    Raises:
        AssertionError: 缺少任何完整验收输入。
    """
    lane = _lane(manifest)
    metadata = _record(manifest["metadata"])
    _assert_binding(metadata)
    _assert_dependencies(_ROOT, metadata)
    _assert_sources(_ROOT)
    _assert_readme((_ROOT / "tests/README.md").read_text(), lane)
    blocks = _authority(metadata)
    for row in blocks["P0_PATHS"].decode().splitlines():
        path = _ROOT / row.split(" ", 1)[1]
        info = path.lstat()
        assert stat.S_ISREG(info.st_mode) and not path.is_symlink()
    return lane


def _assert_data_absent(root: Path) -> None:
    """拒绝旧lane/parallel残留，不删除或创建任何coverage文件。

    Args:
        root: 合成或真实目录。
    Returns:
        无。
    Raises:
        AssertionError: 有任何sa98残留。
    """
    assert not os.path.lexists(root / _PRODUCER)
    assert tuple(root.glob(".coverage.sa98.*")) == ()


def _assert_data_readable(root: Path) -> None:
    """只读打开正常终态datafile并核regular/非空/同FD身份。

    Args:
        root: 合成或真实目录。
    Returns:
        无。
    Raises:
        AssertionError: 文件缺席、symlink、空或并发改变。
        OSError: 无法只读打开。
    """
    path = root / _PRODUCER
    before = path.lstat()
    assert stat.S_ISREG(before.st_mode) and before.st_size > 0 and not path.is_symlink()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        held = os.fstat(fd)
        assert (held.st_dev, held.st_ino, held.st_size) == (before.st_dev, before.st_ino, before.st_size)
        assert os.read(fd, 1) != b""
        after = os.fstat(fd)
        assert (held.st_size, held.st_mtime_ns, held.st_ctime_ns) == (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
    finally:
        os.close(fd)
    final_path = path.lstat()
    assert (final_path.st_dev, final_path.st_ino, final_path.st_size, final_path.st_mtime_ns, final_path.st_ctime_ns) == (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
    assert tuple(root.glob(".coverage.sa98.*")) == (path,)


def _standalone_errors(arguments: tuple[str, ...], phase: str, under_coverage: bool) -> list[str]:
    """独立生命周期不得被producer或多余operand伪装。

    Args:
        arguments: 真实pytest进程argv，不含程序名。
        phase: 精确preflight/postflight。
        under_coverage: 当前进程是否有活动coverage collector。
    Returns:
        生命周期执行shape错误。
    Raises:
        无。
    """
    errors: list[str] = []
    if phase not in ("preflight", "postflight") or arguments != ("-q", _OWNER, "-k", phase):
        errors.append("STANDALONE_ARGV_INVALID")
    if under_coverage:
        errors.append("LIFECYCLE_INSIDE_PRODUCER")
    return errors


def test_preflight() -> None:
    """producer前独立进程检查；必须由controller在稳定窗口调用。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 输入或生命周期不符。
    """
    # 执行绑定为Python3.11；coverage的trace collector不得包住独立step。
    assert _standalone_errors(tuple(sys.argv[1:]), "preflight", sys.gettrace() is not None) == []
    _assert_repository(_manifest())
    _assert_data_absent(_ROOT)


def test_postflight() -> None:
    """producer正常终止后独立进程只读验证，不save凑证据。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 输入或终态文件不符。
    """
    assert _standalone_errors(tuple(sys.argv[1:]), "postflight", sys.gettrace() is not None) == []
    _assert_repository(_manifest())
    _assert_data_readable(_ROOT)


def test_selfcheck_portable_configuration_and_current_sources() -> None:
    """独立自测不要求C5及完整九文件存在，不运行生命周期。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 已稳定配置/source/deps不符。
    """
    manifest = _manifest()
    _lane(manifest)
    metadata = _record(manifest["metadata"])
    _assert_dependencies(_ROOT, metadata)
    _assert_binding(metadata)
    _assert_sources(_ROOT)


@pytest.mark.parametrize("field", ("test_paths", "producer_operands", "production_includes", "fixtures", "producer_argv"))
def test_selfcheck_rejects_order_count_duplicate_or_foreign_operand(field: str) -> None:
    """冻结列表任何增删/乱序/重复/foreign都不能进入producer。

    Args:
        field: 合成受损配置字段。
    Returns:
        无。
    Raises:
        AssertionError: 变异被接受。
    """
    for mutation in ("missing", "duplicate", "reorder", "foreign"):
        manifest = _manifest()
        lane = _lane(manifest)
        original = _strings(lane[field])
        values = original[:-1] if mutation == "missing" else (*original, original[0]) if mutation == "duplicate" else tuple(reversed(original)) if mutation == "reorder" else (*original[:-1], "tests/F0/foreign.py")
        lane[field] = CanonicalArray(values)
        manifest["lanes"] = CanonicalArray((CanonicalRecord(tuple(lane.items())),))
        with pytest.raises(AssertionError):
            _lane(manifest)


def test_selfcheck_readme_exact_lines_and_owners() -> None:
    """用合成README验证12行精确唯一及路径，不读活动终稿。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误README被接受。
    """
    lane = _lane(_manifest())
    facts = lane["readme_facts"]
    assert isinstance(facts, CanonicalArray)
    lines = ["=".join(_strings(item)) for item in facts.items]
    text = "\n".join((*lines, *_strings(lane["fixtures"]), _OWNER, _COVERAGE_OWNER, _text(lane["ephemeral_smoke_test"])))
    _assert_readme(text, lane)
    for poison in (text + "\n" + lines[0], text.replace(lines[0], " " + lines[0]), text.replace(_COVERAGE_OWNER, "missing_owner")):
        with pytest.raises(AssertionError):
            _assert_readme(poison, lane)


@pytest.mark.parametrize("name", ("V9", "P0_PATHS", "P0_LANE"))
def test_selfcheck_rejects_changed_or_duplicated_portable_authority(name: str) -> None:
    """改变或重复携带原块时，即使重算携带摘要也不能改冻结真源。

    Args:
        name: 三个精确authority块。
    Returns:
        无。
    Raises:
        AssertionError: 变异被接受。
    """
    for duplicate in (False, True):
        manifest = _manifest()
        metadata = _record(manifest["metadata"])
        blocks = _record(metadata["authority_blocks"])
        block = _record(blocks[name])
        original = _decode(_text(block["tagged_preimage_b64u"]))
        raw = original + original if duplicate else original.replace(b"=", b"=!", 1)
        block["tagged_preimage_b64u"] = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        block["tagged_sha256"] = hashlib.sha256(raw).hexdigest()
        blocks[name] = CanonicalRecord(tuple(block.items()))
        metadata["authority_blocks"] = CanonicalRecord(tuple(blocks.items()))
        manifest["metadata"] = CanonicalRecord(tuple(metadata.items()))
        with pytest.raises(AssertionError):
            _lane(manifest)


def test_selfcheck_dependency_and_lock_immutability(tmp_path: Path) -> None:
    """用合成项目元数据证明依赖值、顺序及lock缺席不可漂移。

    Args:
        tmp_path: 合成仓库根。
    Returns:
        无。
    Raises:
        AssertionError: 依赖或lock变异被接受。
    """
    metadata = _record(_manifest()["metadata"])
    original = (_ROOT / "pyproject.toml").read_bytes()
    path = tmp_path / "pyproject.toml"
    path.write_bytes(original)
    _assert_dependencies(tmp_path, metadata)
    path.write_bytes(original.replace(b"requests>=2.32.2", b"requests>=9.99.9", 1))
    with pytest.raises(AssertionError):
        _assert_dependencies(tmp_path, metadata)
    path.write_bytes(original)
    (tmp_path / "uv.lock").write_bytes(b"SYNTHETIC_LOCK")
    with pytest.raises(AssertionError):
        _assert_dependencies(tmp_path, metadata)


@pytest.mark.parametrize("phase", ("preflight", "postflight"), ids=("before", "after"))
def test_selfcheck_standalone_execution_shape(phase: str) -> None:
    """合成argv/collector状态证明生命周期不能并入producer或hook。

    Args:
        phase: 独立步骤。
    Returns:
        无。
    Raises:
        AssertionError: 错误执行shape被接受。
    """
    arguments = ("-q", _OWNER, "-k", phase)
    assert _standalone_errors(arguments, phase, False) == []
    assert _standalone_errors(arguments, phase, True) == ["LIFECYCLE_INSIDE_PRODUCER"]
    assert _standalone_errors((*arguments, "tests/F0/extra.py"), phase, False)


def test_selfcheck_data_lifecycle_in_synthetic_directory(tmp_path: Path) -> None:
    """只用合成非数据库字节验证absent/regular/nonempty/symlink/stale。

    Args:
        tmp_path: 测试目录。
    Returns:
        无。
    Raises:
        AssertionError: 非法数据文件被接受。
    """
    _assert_data_absent(tmp_path)
    path = tmp_path / _PRODUCER
    path.write_bytes(b"synthetic coverage sentinel bytes")
    _assert_data_readable(tmp_path)
    with pytest.raises(AssertionError):
        _assert_data_absent(tmp_path)
    path.write_bytes(b"")
    with pytest.raises(AssertionError):
        _assert_data_readable(tmp_path)
    path.unlink()
    target = tmp_path / "synthetic_target"
    target.write_bytes(b"x")
    path.symlink_to(target)
    with pytest.raises(AssertionError):
        _assert_data_readable(tmp_path)
    path.unlink()
    (tmp_path / ".coverage.sa98.foreign").write_bytes(b"x")
    with pytest.raises(AssertionError):
        _assert_data_absent(tmp_path)
