"""LocalFileStore 测试。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest

from dayu.fins.storage.local_file_store import LocalFileStore


class FailingStream(BytesIO):
    """读取时抛异常的流。"""

    def read(self, n: int | None = -1) -> bytes:
        _ = n
        raise OSError("boom")


def test_put_get_stat_list_and_delete_roundtrip(tmp_path: Path) -> None:
    """验证本地存储读写、stat、list 与删除。

    Args:
        tmp_path: 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    store = LocalFileStore(root=tmp_path / "store")
    meta = store.put_object("AAPL/filings/a.htm", BytesIO(b"hello"))
    assert meta.uri == "local://AAPL/filings/a.htm"
    assert meta.size == 5
    assert meta.sha256

    with store.get_object("AAPL/filings/a.htm") as stream:
        assert stream.read() == b"hello"

    stat = store.stat_object("AAPL/filings/a.htm")
    assert stat.size == 5
    assert stat.etag == stat.sha256

    store.put_object("AAPL/filings/b.htm", BytesIO(b"world"))
    listed = store.list_objects("AAPL/filings")
    assert len(listed) == 2
    uris = sorted(item.uri for item in listed)
    assert uris == ["local://AAPL/filings/a.htm", "local://AAPL/filings/b.htm"]

    store.delete_object("AAPL/filings/a.htm")
    with pytest.raises(FileNotFoundError):
        store.get_object("AAPL/filings/a.htm")


def test_invalid_keys_and_scheme_raise(tmp_path: Path) -> None:
    """验证非法 key 与 scheme 的异常。

    Args:
        tmp_path: 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    with pytest.raises(ValueError):
        LocalFileStore(root=tmp_path / "store", scheme=" ")

    store = LocalFileStore(root=tmp_path / "store")
    with pytest.raises(ValueError):
        store.put_object("  ", BytesIO(b"x"))
    with pytest.raises(ValueError):
        store.put_object("../escape.txt", BytesIO(b"x"))
    with pytest.raises(ValueError):
        store._build_uri(" ")


def test_put_object_stream_failure(tmp_path: Path) -> None:
    """验证写入失败时抛出异常。

    Args:
        tmp_path: 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    store = LocalFileStore(root=tmp_path / "store")
    with pytest.raises(OSError):
        store.put_object("AAPL/filings/a.htm", FailingStream())


def test_stat_and_delete_missing_raise(tmp_path: Path) -> None:
    """验证 stat/delete 在缺失对象时抛错。

    Args:
        tmp_path: 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    store = LocalFileStore(root=tmp_path / "store")
    with pytest.raises(FileNotFoundError):
        store.stat_object("AAPL/filings/missing.htm")
    with pytest.raises(FileNotFoundError):
        store.delete_object("AAPL/filings/missing.htm")


def test_list_objects_missing_prefix_returns_empty(tmp_path: Path) -> None:
    """验证 list_objects 对不存在前缀返回空列表。

    Args:
        tmp_path: 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    store = LocalFileStore(root=tmp_path / "store")
    listed = store.list_objects("AAPL/filings/not-exist")
    assert listed == []


@pytest.mark.parametrize(
    "key",
    [
        "AAPL/processed/doc/tool_snapshot_meta.json",
        "AAPL//processed/doc/tool_snapshot_meta.json",
        "AAPL/processed/doc//tool_snapshot_meta.json",
        "AAPL/processed/doc/./tool_snapshot_meta.json",
        "AAPL/PROCESSED/doc/TOOL_SNAPSHOT_META.JSON",
        "AAPL/processed/doc/x/../tool_snapshot_meta.json",
    ],
)
@pytest.mark.parametrize("operation", ["read", "stat", "put", "delete", "list"])
def test_control_key_lexical_alias_has_no_side_effect(tmp_path: Path, key: str, operation: str) -> None:
    """所有本地API必须统一拒绝control路径别名且保留原文件。

    Args:
        tmp_path: 隔离存储目录。
        key: 非法或保留对象键。
        operation: 实际执行的公共操作。
    Returns:
        无。
    Raises:
        AssertionError: control内容、inode或目录清单改变。
    """
    store = LocalFileStore(tmp_path)
    control = tmp_path / "AAPL/processed/doc/tool_snapshot_meta.json"
    control.parent.mkdir(parents=True)
    control.write_bytes(b"CONTROL")
    identity = control.stat().st_ino
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    stream = BytesIO(b"OVERWRITTEN")
    with pytest.raises(ValueError):
        if operation == "read":
            store.get_object(key)
        elif operation == "stat":
            store.stat_object(key)
        elif operation == "put":
            store.put_object(key, stream)
        elif operation == "delete":
            store.delete_object(key)
        else:
            store.list_objects(key)
    assert stream.tell() == 0
    assert control.read_bytes() == b"CONTROL" and control.stat().st_ino == identity
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")) == before


def test_processed_case_family_listing_and_source_control_body(tmp_path: Path) -> None:
    """大小写processed家族列表过滤control而source同名body正常往返。

    Args:
        tmp_path: 隔离存储目录。
    Returns:
        无。
    Raises:
        AssertionError: 合法body语义或control过滤不满足契约。
    """
    store = LocalFileStore(tmp_path)
    control = tmp_path / "AAPL/PROCESSED/doc/tool_snapshot_meta.json"
    control.parent.mkdir(parents=True)
    control.write_bytes(b"CONTROL")
    body_key = "AAPL/PROCESSED/doc/body.json"
    source_key = "AAPL/filings/doc/tool_snapshot_meta.json"
    for key in (body_key, source_key):
        store.put_object(key, BytesIO(b"BODY"))
        with store.get_object(key) as stream:
            assert stream.read() == b"BODY"
        assert store.stat_object(key).size == 4
    assert len(store.list_objects("AAPL//PROCESSED/doc/./")) == 1
    assert len(store.list_objects("AAPL/filings/doc")) == 1
    for key in (body_key, source_key):
        store.delete_object(key)
    assert control.read_bytes() == b"CONTROL"
