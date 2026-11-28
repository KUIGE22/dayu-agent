"""只读核对 M3 独立迁移清单、原 SQL 字节与函数体摘要，不连接数据库。"""

from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.bootstrap import M3_BOOTSTRAP_DDL
from dayu.investment.storage.human_session_migrations.schema import M3_SCHEMA_DDL

_ROOT = Path(__file__).resolve().parents[1]
_MANIFEST = _ROOT / "docs/plans/m3-decoupled-install-20261125/manifest.json"
_BODY = re.compile(r"CREATE FUNCTION dayu_human_session_v1\.([a-z_][a-z_0-9]*)\(.*?\bAS\s+\$fn\$(.*?)\$fn\$;", re.DOTALL)
_ASSET_PATHS = frozenset((
    "dayu/investment/storage/human_session_migrations/__init__.py",
    "dayu/investment/storage/human_session_migrations/bootstrap.py",
    "dayu/investment/storage/human_session_migrations/schema.py",
    "dayu/investment/storage/human_session_migrations/env.py",
    "dayu/investment/storage/human_session_migrations/catalog.py",
    "dayu/investment/storage/human_session_migrations/platform_frontier.py",
    "dayu/investment/storage/human_session_migrations/versions/0009_human_sessions.py",
    "dayu/investment/storage/human_session_runtime.py",
    "dayu/cli/workspace_migrations/human_sessions.py",
    "dayu/cli/workspace_migrations/runner.py",
    "docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql",
))


def read_manifest() -> dict[str, JsonValue]:
    """参数无；返回固定路径 JSON 清单；读取、解析或顶层错型抛异常，不执行资产。"""
    document: JsonValue = json.loads(_MANIFEST.read_bytes())
    if not isinstance(document, dict):
        raise ValueError("M3_MANIFEST_INVALID")
    return document


def validate_manifest(document: dict[str, JsonValue]) -> tuple[int, int]:
    """参数为待核清单；返回已核文件数和函数数；路径、完整性或字节漂移抛 ValueError，不写文件。"""
    assets = document.get("assets")
    if not isinstance(assets, list) or not assets:
        raise ValueError("M3_MANIFEST_ASSETS_REQUIRED")
    observed: set[str] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError("M3_MANIFEST_ASSET_INVALID")
        name = asset.get("path")
        if type(name) is not str or name in observed or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("M3_MANIFEST_PATH_INVALID")
        path = (_ROOT / name).resolve(strict=True)
        if not path.is_relative_to(_ROOT):
            raise ValueError("M3_MANIFEST_PATH_INVALID")
        raw = path.read_bytes()
        if asset.get("bytes") != len(raw) or asset.get("sha256") != sha256(raw).hexdigest():
            raise ValueError(f"M3_ASSET_DRIFT:{name}")
        observed.add(name)
    if observed != _ASSET_PATHS:
        raise ValueError("M3_MANIFEST_ASSET_SET_MISMATCH")
    if document.get("bootstrap_ddl_sha256") != sha256(M3_BOOTSTRAP_DDL.encode()).hexdigest():
        raise ValueError("M3_BOOTSTRAP_DDL_DRIFT")
    if document.get("business_ddl_sha256") != sha256(M3_SCHEMA_DDL.encode()).hexdigest():
        raise ValueError("M3_BUSINESS_DDL_DRIFT")
    bodies = {matched[1]: sha256(matched[2].encode()).hexdigest() for matched in _BODY.finditer(M3_SCHEMA_DDL)}
    declarations = re.findall(r"CREATE FUNCTION dayu_human_session_v1\.([a-z_][a-z_0-9]*)\(", M3_SCHEMA_DDL)
    if len(bodies) != len(declarations) or document.get("function_bodies") != bodies:
        raise ValueError("M3_FUNCTION_BODY_DRIFT")
    if document.get("q60_required_at_install") is not False or document.get("cross_schema_foreign_keys") is not False:
        raise ValueError("M3_INSTALL_CONTRACT_DRIFT")
    if (document.get("accepted_platform_frontiers") != ["0008_candidate_intake", "0010_agent_run_outcomes"]
            or document.get("f0_i_requires_original_reconciliation") is not True):
        raise ValueError("M3_PLATFORM_FRONTIER_CONTRACT_DRIFT")
    acknowledgement = (_ROOT / "docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql").read_bytes()
    anchor = b"GRANT USAGE ON SCHEMA dayu_shadow_execution,dayu_platform"
    tail = acknowledgement[acknowledgement.index(anchor):]
    if document.get("original_ack_tail_from_first_grant_sha256") != sha256(tail).hexdigest():
        raise ValueError("M3_ORIGINAL_ACK_TAIL_DRIFT")
    return len(assets), len(bodies)


def main() -> None:
    """参数无；打印实际核对数量；任何漂移传播异常并非零退出，不安装或修补对象。"""
    files, functions = validate_manifest(read_manifest())
    print(f"M3_ASSETS: {files} files / {functions} function bodies PASS; read-only; no database")


if __name__ == "__main__":
    main()
