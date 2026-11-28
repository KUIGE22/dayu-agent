"""S5 真实候选包阻断取证：每轮独占 PG，绝不把预检通过数冒充安装通过数。"""

from base64 import b64encode
from contextlib import contextmanager
from collections.abc import Iterator
import gzip
import json
from pathlib import Path
import socket
import subprocess
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import OperationalError

from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.q60_formal.catalog import capture_catalog
from dayu.investment.storage.q60_formal.identity import canonical
from tests.integration.investment.conftest import POSTGRES_16_14_IMAGE
from utils.q60_bundle_build import build_bundle
from utils.q60_formal_acceptance import executable_subset, preflight

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_REPORT = _ROOT / 'docs/plans/q60-original-bytes-install-20261126/s5-acceptance.md'
_STARTUP_SECONDS = 60


def _docker(args: list[str]) -> str:
    """参数为无秘密 docker 参数；返回标准输出；非零退出或超时传播异常。"""
    return subprocess.run(['docker', *args], check=True, capture_output=True, text=True, timeout=60).stdout.strip()


@contextmanager
def _isolated(receipts: list[str]) -> Iterator[Engine]:
    """参数为删除回执列表；产出自有随机 loopback PG16.14；启动/删除失败传播异常。"""
    name = 'q60-s5-' + uuid4().hex
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    _docker(['run', '-d', '--name', name, '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
             '-p', f'127.0.0.1:{port}:5432', POSTGRES_16_14_IMAGE,
             '-c', 'autovacuum=off'])
    engine = create_engine(f'postgresql+psycopg://postgres@127.0.0.1:{port}/postgres')
    try:
        deadline = monotonic() + _STARTUP_SECONDS
        while True:
            try:
                with engine.connect() as connection:
                    assert connection.exec_driver_sql('SHOW server_version_num').scalar_one() == '160014'
                break
            except OperationalError:
                if monotonic() >= deadline:
                    raise
                sleep(0.2)
        inspect = json.loads(_docker(['inspect', name]))[0]
        assert all(mount['Type'] != 'bind' for mount in inspect['Mounts'])
        receipts.append(f"container={name}; image={inspect['Image']}; loopback_port={port}; host_mounts=0")
        yield engine
    finally:
        engine.dispose()
        removed = _docker(['rm', '-f', '-v', name])
        assert name not in _docker(['ps', '-a', '--format', '{{.Names}}']).splitlines()
        receipts.append(f'docker rm -f -v {name}: {removed}; absent=true')


def test_unsigned_package_three_acceptances_blocked() -> None:
    """参数无；记录三项正式验收阻断和零写目录证据；目录漂移/误放行/清理失败抛异常。"""
    bundle = build_bundle()
    assert not executable_subset(bundle)
    report = preflight(bundle)
    assert report['rejection'] == 'Q60_EXECUTOR_UNRESOLVED_BUNDLE'
    assert report['subset_size'] == 0
    sections = ['# S5 三项正式验收：阻断', '',
                '命令：`source .venv/bin/activate && python -m pytest -q -s tests/integration/investment/test_b0_q60_formal_acceptance.py`',
                '', '未改 S1–S4、原 SQL、分派或许可。全部块的发布路径及目录期望未封存，S4 六类义务未解除；不能删除阻断生成可安装子包。',
                '严格可执行子集为 0；执行 0、成功 0。首失败 ordinal/id/object/sqlstate 均为 null（未发送 SQL）；message 为 Q60_EXECUTOR_UNRESOLVED_BUNDLE。',
                '三项均阻断；以下仅为真实 PG 上的预检零写证据，不是干净安装、精确重放或中段失败通过。',
                '未形成真实 0010/I/M3 前沿：来源预检先于连接和前沿准入拒绝；不创建替代前沿、不注入无实质 DDL 的伪中段失败。',
                'N/U/D/E、完整 owner/ACL、原 writer/144/3/43 保护与独立封存目录期望、提交读回、同已提交包重放和实质中段注错仍缺证。',
                '`installable=false`；`live_acl_verified=false`。', '', '```json',
                json.dumps(report, ensure_ascii=False, indent=2), '```']
    for case in ('干净安装', '精确重放', '中段失败'):
        receipts: list[str] = []
        with _isolated(receipts) as engine:
            with engine.begin() as connection:
                witness = acquire_migration_lock(connection)
                before = capture_catalog(connection, witness, source='target', binary_identity=POSTGRES_16_14_IMAGE)
                observed = preflight(bundle)
                assert observed == report
                connection.rollback()
            with engine.begin() as connection:
                after = capture_catalog(connection, acquire_migration_lock(connection), source='target', binary_identity=POSTGRES_16_14_IMAGE)
                assert before.raw == after.raw
                assert before.logical == after.logical
        sections.extend(['', f'## {case}：阻断', '',
                         f'预检拒绝；Q60 SQL=0；保留对象=0（未开始安装）；Craw 前={before.raw_sha256}；后={after.raw_sha256}。',
                         f'Clogical 前={before.logical_sha256}；后={after.logical_sha256}。',
                         *receipts, '', '完整 B0/B恢复快照相同，以下为 canonical JSON 的 gzip+base64（含 raw/logical/OID 映射；可独立解码）：',
                         '```text', b64encode(gzip.compress(canonical(before.document()).encode(), mtime=0)).decode(), '```'])
        print(case, 'BLOCKED', before.raw_sha256, after.raw_sha256, receipts[-1])
    _REPORT.write_text('\n'.join(sections) + '\n')
