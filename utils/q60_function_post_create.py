"""将已验证的函数原件守卫接入完整目录快照，不把支持范围外的正文默认判为依赖完整。"""

from collections.abc import Mapping
from hashlib import sha256

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_post_create as functions
from utils import q60_table_post_create as tables

_EXTENDED = frozenset(("all_dependencies", "toast_relations", "toast_columns", "toast_indexes"))
_DERIVED = frozenset(("pg_core_bindings_sha256", "check_parse_environment"))


def verify_created_function(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
        source: bytes, bindings: Mapping[str, tuple[str, ...]]) -> dict[str, JsonValue]:
    """参数为原锁、完整前像、固定函数原文和原重载图；返回实际验后结果；任何漂移或不支持即 PG 拒绝。

    正文依赖继承原有 fail-closed 子集，不以 CREATE/pg_depend 成功代替动态或完整调用点绑定。
    """
    basic_before = {key: value for key, value in before.items() if key not in _EXTENDED | _DERIVED}
    checked = functions.verify_created_function(connection, witness, basic_before, source, bindings)
    after = tables.capture_table_catalog(connection, witness)
    for key in _EXTENDED:
        if key == "all_dependencies":
            remaining = [row for row in functions._entries(after, key) if not (
                row["classid"] == "1255" and row["objid"] == str(checked.oid))]
            if remaining != functions._entries(before, key):
                functions._deny(connection, "55000", "Q60_FUNCTION_UNEXPECTED_FULL_DEPENDENCY_MUTATION")
        elif after[key] != before[key]:
            functions._deny(connection, "55000", "Q60_FUNCTION_UNEXPECTED_TOAST_MUTATION")
    row = next(row for row in functions._entries(after, "routines") if row["oid"] == str(checked.oid))
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "classid": checked.class_name, "oid": checked.oid,
        "owner": row["proowner"], "catalog_row": row, "source_sha256": sha256(source).hexdigest(),
        "source_semantics_match": True, "exact_object_delta": True, "catalog": after,
        "body": {"validation_status": "ran", "result": "pass", "dependency_count": checked.dependency_count}}
