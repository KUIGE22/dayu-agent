"""从已核原 0007 边界证明原 0006 的保留目录。"""

import re
from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import _original, _receipt_slots, read_f0_arc_slots
from dayu.investment.storage.migrations._f0_baseline_acl import (
    F0BaselineSchemaACL,
    read_f0_baseline_schema_acl,
    read_f0_baseline_table_acl,
    read_f0_baseline_version_acl,
)
from dayu.investment.storage.migrations._f0_baseline_keys import read_f0_baseline_keys
from dayu.investment.storage.migrations._f0_baseline_policies import read_f0_baseline_policies
from dayu.investment.storage.migrations._f0_baseline_receipt import (
    _column,
    _constraint,
    _grants,
    _index,
    _relation,
    _table_acl,
)
from dayu.investment.storage.migrations._f0_baseline_relations import (
    _ADMISSION,
    _EXPECTED,
    _RELATIONS,
    _SEARCH_PATH,
    _SET_SEARCH_PATH,
    _VERSION_TABLE,
    F0BaselineRelation,
    _read_columns,
)
from dayu.investment.storage.migrations._f0_baseline_routines import _ROUTINES, read_f0_baseline_triggers
from dayu.investment.storage.migrations._f0_installed_receipt import _integer, _record, _records
from dayu.investment.storage.migrations._f0_retained_0007 import (
    _BOUNDARY_FIELDS,
    _REMOVED as _INTAKE,
    _TARGET as _EVIDENCE,
    _assert_original_sources,
)
from dayu.investment.storage.migrations._migration_authority_roles import assert_migration_authority_roles_absent
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_TARGET = "0006_job_request_identity"
_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_REMOVED_TABLES = frozenset(
    ("facts", "claims", "claim_versions", "evidence_links", "claim_conflicts", "research_candidates")
)
_REMOVED_ROUTINES = frozenset(
    ("evidence_decimal_valid", "evidence_locator_valid", "evidence_link_digest_insert", "guard_evidence_append_only")
)
_SECURITIES_KEY = "uq_securities_company_id_id_ticker"
_KEY_FIELDS = ("name", "kind", "definition", "oid", "referenced_relation_oid", "index_oid", "ri_trigger_oids")
_INDEX_FIELDS = ("name", "definition", "oid")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _project_relations(rows: list[dict[str, JsonValue]]) -> dict[str, dict[str, JsonValue]]:
    """按冻结 0007 的逆迁移集合投影唯一可接受的保留关系。"""
    if tuple((row.get("name"), row.get("rls_enabled"), row.get("rls_forced")) for row in rows) != tuple(
        (name, private, private) for name, private in _EXPECTED if name != _INTAKE
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    retained = {str(row["name"]): row for row in rows if str(row["name"]) not in _REMOVED_TABLES}
    securities = retained["securities"]
    constraints = _records(securities.get("constraints"))
    indexes = _records(securities.get("indexes"))
    removed_keys = [key for key in constraints if key.get("name") == _SECURITIES_KEY]
    removed_indexes = [index for index in indexes if index.get("name") == _SECURITIES_KEY]
    if (
        len(removed_keys) != 1
        or len(removed_indexes) != 1
        or _integer(removed_keys[0].get("index_oid")) != _integer(removed_indexes[0].get("oid"))
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    retained["securities"] = {
        **securities,
        "constraints": [key for key in constraints if key.get("name") != _SECURITIES_KEY],
        "indexes": [index for index in indexes if index.get("name") != _SECURITIES_KEY],
    }
    return retained


def _project_routines(rows: list[dict[str, JsonValue]]) -> tuple[list[JsonValue], list[dict[str, JsonValue]]]:
    """同时投影回执例程及其固定元数据的原目录表示。"""
    if tuple((row.get("name"), row.get("arguments")) for row in rows) != tuple(sorted(_ROUTINES)):
        raise PlatformMigrationAdmissionError(_DRIFT)
    retained = [row for row in rows if str(row["name"]) not in _REMOVED_ROUTINES]
    raw: list[JsonValue] = []
    for row in retained:
        signature = (str(row["name"]), str(row["arguments"]))
        language, digest, result, strict, volatility, parallel = _ROUTINES[signature]
        grants: list[JsonValue] = [
            [g["grantor_oid"], g["grantee_oid"], g["privilege"], g["grantable"]]
            for g in _records(row["effective_grants"])
        ]
        if row["body_sha256"] != digest:
            raise PlatformMigrationAdmissionError(_DRIFT)
        raw.append(
            [
                row["oid"],
                *signature,
                language,
                digest,
                result,
                strict,
                volatility,
                parallel,
                True,
                row["owner_oid"],
                row["raw_acl"],
                grants,
            ]
        )
    return raw, retained


def _key_projection(rows: JsonValue, fields: tuple[str, ...]) -> list[JsonValue]:
    """保留原键、索引、RI 身份并要求实库对象通过既有目录约束。"""
    projected: list[JsonValue] = []
    for row in _records(rows):
        if row.keys() != set(fields):
            raise PlatformMigrationAdmissionError(_DRIFT)
        projected.append([*(row[field] for field in fields), True])
    return projected


def read_f0_retained_0006(
    connection: Connection,
    lock: MigrationLockWitness,
    boundary_0007: bytes,
) -> bytes:
    """按调用方已验证的 0007 边界读回同库 0006，保持所有保留对象和 ARC 物理槽位。"""
    assert_migration_lock(connection, lock)
    assert_migration_authority_roles_absent(connection)
    try:
        boundary = _record(loads(boundary_0007))
        version = _record(boundary["version"])
        schema_before = _record(boundary["schema_acl"])
        expected_arc = _receipt_slots(boundary_0007)
        relations = _project_relations(_records(boundary["relations"]))
        routines, retained_routines = _project_routines(_records(boundary["routines"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise PlatformMigrationAdmissionError(_DRIFT) from exc
    _original(expected_arc)
    upstream = boundary.get("boundary_0008_sha256")
    if (
        boundary.keys() != _BOUNDARY_FIELDS | {"resolved_target", "boundary_0008_sha256"}
        or boundary["resolved_target"] != _EVIDENCE
        or boundary["database_oid"] != lock.database_oid
        or version.get("head") != _EVIDENCE
        or type(upstream) is not str
        or _SHA256.fullmatch(upstream) is None
        or canonical_json_bytes(boundary) != boundary_0007
        or connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    _assert_original_sources(boundary)
    connection.exec_driver_sql("LOCK TABLE dayu_platform.agent_run_correlations IN ACCESS SHARE MODE")
    connection.exec_driver_sql("LOCK TABLE ONLY public.alembic_version IN SHARE MODE")
    path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    try:
        actual_arc = read_f0_arc_slots(connection, lock)
        rows = connection.execute(_RELATIONS, {"retired_arc": True}).all()
    finally:
        connection.execute(_SET_SEARCH_PATH, {"path": path})
    if actual_arc != expected_arc:
        raise PlatformMigrationAdmissionError(_DRIFT)

    next_version: dict[str, JsonValue] = {**version, "head": _TARGET}
    expected_indexes = {
        _integer(index.get("oid")) for row in relations.values() for index in _records(row.get("indexes"))
    }
    schema: F0BaselineSchemaACL | None = None
    indexes_seen: set[int] = set()
    tables_seen: set[str] = set()
    version_seen = False
    for row in rows:
        (
            namespace,
            namespace_oid,
            namespace_owner,
            namespace_acl,
            name,
            kind,
            relation_oid,
            rowtype_oid,
            owner_oid,
            enabled,
            forced,
            heads,
            admissible,
            columns,
            constraints,
            indexes,
            policies,
            triggers,
            raw_routines,
            acl,
            schema_acl,
            internal_triggers_bound,
        ) = row
        if admissible is not True or internal_triggers_bound is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if namespace == "public":
            (column,) = _read_columns(_VERSION_TABLE, columns)
            (key,), (index,) = read_f0_baseline_keys(_VERSION_TABLE, constraints, indexes)
            actual_version = {
                "head": _TARGET,
                "schema_oid": namespace_oid,
                "schema_owner_oid": namespace_owner,
                "schema_raw_acl": namespace_acl,
                "relation_oid": relation_oid,
                "rowtype_oid": rowtype_oid,
                "owner_oid": owner_oid,
                "column": _column(column),
                "primary_key": _constraint(key),
                "primary_index": _index(index),
                "acl": _table_acl(read_f0_baseline_version_acl(acl, owner_oid, column.name)),
            }
            if version_seen or (name, kind, heads, policies, triggers) != (_VERSION_TABLE, "r", [_TARGET], [], []):
                raise PlatformMigrationAdmissionError(_DRIFT)
            if actual_version != next_version:
                raise PlatformMigrationAdmissionError(_DRIFT)
            version_seen = True
            continue
        if (namespace, namespace_oid) != ("dayu_platform", schema_before.get("oid")):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if kind == "i":
            if type(relation_oid) is not int or relation_oid not in expected_indexes or relation_oid in indexes_seen:
                raise PlatformMigrationAdmissionError(_DRIFT)
            indexes_seen.add(relation_oid)
            continue
        if kind != "r" or type(name) is not str or name in tables_seen or name not in relations:
            raise PlatformMigrationAdmissionError(_DRIFT)
        tables_seen.add(name)
        if name == "organizations":
            schema = read_f0_baseline_schema_acl(schema_acl, owner_oid)
            if (
                raw_routines != routines
                or {
                    "oid": schema.oid,
                    "owner_oid": schema.owner_oid,
                    "app_oid": schema.app_oid,
                    "audit_oid": schema.audit_oid,
                    "grants": _grants(schema.grants),
                    "raw_acl": schema.raw_acl,
                    "default_acls_absent": schema.default_acls_absent,
                }
                != schema_before
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
        if schema is None:
            raise PlatformMigrationAdmissionError(_DRIFT)
        expected = relations[name]
        native_columns = _read_columns(name, columns)
        if constraints != _key_projection(expected.get("constraints"), _KEY_FIELDS) or indexes != _key_projection(
            expected.get("indexes"), _INDEX_FIELDS
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        native = F0BaselineRelation(
            name,
            relation_oid,
            rowtype_oid,
            owner_oid,
            enabled,
            forced,
            native_columns,
            (),
            (),
            read_f0_baseline_policies(name, enabled, policies),
            read_f0_baseline_triggers(name, triggers),
            read_f0_baseline_table_acl(name, acl, schema, tuple(column.name for column in native_columns)),
        )
        if _relation(native) != {**expected, "constraints": [], "indexes": []}:
            raise PlatformMigrationAdmissionError(_DRIFT)
    if not version_seen or tables_seen != relations.keys() or indexes_seen != expected_indexes:
        raise PlatformMigrationAdmissionError(_DRIFT)
    _assert_original_sources(boundary)
    assert_migration_authority_roles_absent(connection)
    assert_migration_lock(connection, lock)
    retained_tables: list[JsonValue] = [*relations.values()]
    retained_functions: list[JsonValue] = [*retained_routines]
    return canonical_json_bytes(
        {
            **boundary,
            "relations": retained_tables,
            "routines": retained_functions,
            "version": next_version,
            "boundary_0007_sha256": sha256(boundary_0007).hexdigest(),
            "resolved_target": _TARGET,
        }
    )
