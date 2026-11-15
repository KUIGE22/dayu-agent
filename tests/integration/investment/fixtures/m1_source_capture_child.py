"""在独立 M1 Python 环境向已迁移的合成数据库发布并恢复单文档证据。"""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import re
import sys
from traceback import extract_tb
from typing import TypedDict
from uuid import UUID, uuid4

import pytest
from psycopg import Error, sql
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.fins.storage._fs_repository_factory import build_bound_source_archive_repository
from dayu.investment.domain.jobs import JsonValue
from dayu.investment.domain.source_byte_capture import capture_json_object
from dayu.investment.storage.db import create_platform_engine, create_platform_session_factory
from dayu.investment.storage.postgres_capture_evidence_materializer import decode_locked_capture_input_v1
from dayu.investment.storage.postgres_identity import PostgresIdentityRepository
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.postgres_sources import PostgresSourceSyncRepository
from dayu.services.capture_evidence_materializer import _read_locked_archive_population
from tests.integration.investment.conftest import PlatformCluster, create_temporary_login, drop_temporary_login
from tests.integration.investment.test_capture_evidence_materialization_postgres import (
    _LOCK,
    _REGISTER,
    _reauthorization_engine,
    _root_parameters,
)
from tests.integration.investment.test_capture_evidence_reader_postgres import _parameters
from tests.integration.investment.test_capture_evidence_s3_lifecycle_postgres import (
    _MATERIALIZE,
    _PID,
    _RECOVER,
    _with_s3_access,
)
from tests.integration.investment.test_postgres_sources import (
    _SCOPE,
    _CaptureHarness,
    _Harness,
    _capture_request,
    _owned_capture_harness,
    _seed_identity,
)

_REVISION = "0018_candidate_timed_witness"
_DOCUMENTS = (("native-buy-m1-source", b"<html>Synthetic BUY assessment source.</html>"),)
_MATERIALIZATION_KEY = "synthetic-native-buy-m1-source"


class _SourceIdentity(TypedDict):
    """传给父夹具的同库证券及已持久化证据包身份。"""

    tenant_id: str
    security_id: str
    evidence_bundle_id: str
    evidence_bundle_version: int
    evidence_bundle_sha256: str


class _CommitAckLost(OSError):
    """仅在目标物理连接完成 COMMIT 后模拟丢失确认。"""


def _read_request() -> tuple[str, Path]:
    """参数为经标准输入传入的测试库地址和目录。返回解析结果，形态失配时抛异常。"""
    request: JsonValue = json.load(sys.stdin)
    assert isinstance(request, dict) and set(request) == {"bootstrap_dsn", "temp_path"}
    dsn, root = request["bootstrap_dsn"], request["temp_path"]
    assert isinstance(dsn, str) and isinstance(root, str) and Path(root).is_absolute()
    return dsn, Path(root)


@contextmanager
def _existing_source_harness(dsn: str) -> Iterator[_Harness]:
    """参数为父夹具创建并迁移的库地址。交付真实 M1 仓储，连接和权限失配时抛异常。"""
    url = make_url(dsn)
    database, port, password = url.database, url.port, url.password
    assert url.drivername == "postgresql+psycopg" and url.host == "127.0.0.1" and url.username == "postgres"
    assert database and database not in {"postgres", "template0", "template1"} and port
    assert password and re.fullmatch(r"[A-Za-z0-9_-]+", password)
    assert not url.query
    cluster = PlatformCluster(
        suffix="m1-source", network_name="", container_name="", owner_label="",
        host_port=port, bootstrap_dsn=dsn, admin_password=password,
    )
    with ExitStack() as owned:
        bootstrap = create_platform_engine(dsn)
        owned.callback(bootstrap.dispose)
        with bootstrap.begin() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == _REVISION
        primary_login = create_temporary_login(cluster, database, member_of="dayu_platform_app")
        owned.callback(drop_temporary_login, cluster, primary_login)
        secondary_login = create_temporary_login(cluster, database, member_of="dayu_platform_app")
        owned.callback(drop_temporary_login, cluster, secondary_login)
        primary = create_platform_engine(primary_login.dsn)
        owned.callback(primary.dispose)
        secondary = create_platform_engine(secondary_login.dsn)
        owned.callback(secondary.dispose)
        primary_factory = create_platform_session_factory(primary)
        secondary_factory = create_platform_session_factory(secondary)
        identity = PostgresIdentityRepository(primary_factory)
        definition, subscription, company, security = _seed_identity(identity)
        yield _Harness(
            cluster=cluster, database=database, bootstrap_engine=bootstrap,
            primary_engine=primary, secondary_engine=secondary,
            primary_factory=primary_factory, secondary_factory=secondary_factory,
            repository=PostgresSourceSyncRepository(primary_factory),
            second_repository=PostgresSourceSyncRepository(secondary_factory),
            jobs=PostgresJobStore(primary_factory), second_jobs=PostgresJobStore(secondary_factory),
            identity=identity, scope=_SCOPE, source_definition_id=definition, subscription_id=subscription,
            company_id=company, security_id=security,
        )


@contextmanager
def _source_lock_schema(harness: _CaptureHarness) -> Iterator[None]:
    """参数为本次捕获登录。临时开放原锁所在 schema，无返回，授权或清理失败时抛异常。"""
    role = sql.Identifier(harness.publisher.role)
    admin = harness.parent.bootstrap_engine
    with admin.begin() as connection:
        connection.exec_driver_sql(
            sql.SQL("GRANT USAGE ON SCHEMA dayu_capture_evidence TO {}").format(role).as_string()
        )
    try:
        yield
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(
                sql.SQL("REVOKE USAGE ON SCHEMA dayu_capture_evidence FROM {}").format(role).as_string()
            )


def _capture_and_recover(harness: _CaptureHarness) -> _SourceIdentity:
    """参数为合成捕获夹具。实际归档并恢复已提交 S3，任一物理身份失配时抛异常。"""
    request = _capture_request(harness)
    capture = harness.service.capture(request)
    assert capture.member_count == len(_DOCUMENTS)
    tenant = UUID(harness.parent.scope.tenant_id.value)
    bound = build_bound_source_archive_repository(
        source_repository=harness.source,
        tenant_id=tenant,
        repository_instance_id=harness.repository_id,
        archive_root=harness.archive_root.resolve(),
        archive_id=harness.archive_id,
        host_identity=uuid4(),
    )
    root = bound.root_binding
    with harness.parent.bootstrap_engine.begin() as connection:
        connection.execute(_REGISTER, _root_parameters(root))
    operation = uuid4()
    keys: dict[str, JsonValue] = {
        **_parameters(harness), "materialization_op": str(operation), "materialization_key": _MATERIALIZATION_KEY,
    }
    with ExitStack() as owned:
        owned.enter_context(_source_lock_schema(harness))
        owned.enter_context(_with_s3_access(harness))
        publisher = _reauthorization_engine(harness)
        owned.callback(publisher.dispose)
        with publisher.connect() as writer:
            transaction = writer.begin()
            writer_pid = writer.execute(_PID).scalar_one()
            wire = capture_json_object(writer.execute(_LOCK, keys).scalar_one())
            locked = decode_locked_capture_input_v1(wire, tenant_id=tenant, request=request, root=root)
            assert locked.source.capture_id == capture.capture_id
            security = locked.source.binding.security_id
            assert security == harness.parent.security_id
            originals, members = _read_locked_archive_population(bound, locked, deployment_tenant_id=tenant)
            assert originals == tuple(raw for _, raw in _DOCUMENTS) and len(members) == len(_DOCUMENTS)
            first = tuple(writer.execute(_MATERIALIZE, {**keys, "members": list(originals)}).one())
            assert first[:3] == ("COMMITTED", operation, _MATERIALIZATION_KEY)
            actual_commit = publisher.dialect.do_commit
            target = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """参数为实际驱动连接。先提交，无返回，且仅在目标提交后抛丢失确认。"""
                actual_commit(connection)
                if connection.driver_connection is target:
                    raise _CommitAckLost()

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(publisher.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(_CommitAckLost):
                    transaction.commit()
            writer.invalidate()
        with publisher.begin() as recovery:
            assert recovery.execute(_PID).scalar_one() != writer_pid
            recovered = tuple(recovery.execute(_RECOVER, keys).one())
            assert recovered == first
    bundle_id, version, digest, count = recovered[3:]
    assert isinstance(bundle_id, UUID) and type(version) is int and isinstance(digest, str)
    assert version == 1 and len(digest) == 64 and count == len(_DOCUMENTS)
    return {
        "tenant_id": str(tenant), "security_id": security.value,
        "evidence_bundle_id": str(bundle_id), "evidence_bundle_version": version, "evidence_bundle_sha256": digest,
    }


def main() -> int:
    """参数由标准输入提供。返回进程退出码，失败仅报告类型、SQLSTATE 和位点。"""
    try:
        dsn, root = _read_request()
        with _existing_source_harness(dsn) as parent, _owned_capture_harness(parent, root, bodies=_DOCUMENTS) as capture:
            response = _capture_and_recover(capture)
    except Exception as failure:
        state = failure.orig.sqlstate if isinstance(failure, DBAPIError) and isinstance(failure.orig, Error) else None
        frame = extract_tb(failure.__traceback__)[-1]
        print(f"{type(failure).__name__} {state or '-'} {Path(frame.filename).name}:{frame.lineno}", file=sys.stderr)
        return 1
    print(json.dumps(response, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
