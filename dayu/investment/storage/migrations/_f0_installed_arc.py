"""读取并核验 F0 U4 后新增的 ARC 及两张父表物理键。"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import (
    F0ArcSlots,
    _FOREIGN,
    _INDEXES,
    _ORIGINAL_ATTEMPT,
    _UNIQUE,
    _installed,
    read_f0_arc_slots,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_ARC = "agent_run_correlations"
_PARTIAL = "uq_arc_one_active_invocation_authority_per_job"
_PREDICATE = "invocation_authority_slot_active"
_PARENT_KEYS = {
    "uq_job_attempt_exact_authority": ("job_attempts", _FOREIGN["fk_arc_original_exact_attempt"][1]),
    "uq_job_lease_exact_authority": ("job_leases", _FOREIGN["fk_arc_original_exact_lease"][1]),
}
_FOREIGN_BACKING = {
    "fk_arc_original_exact_attempt": "uq_job_attempt_exact_authority",
    "fk_arc_original_exact_lease": "uq_job_lease_exact_authority",
}
_INDEX_KEYS = {name: (_ARC, columns) for name, columns in _INDEXES.items()} | _PARENT_KEYS
_UNIQUE_KEYS = {name: (_ARC, columns) for name, columns in _UNIQUE.items()} | _PARENT_KEYS

# PostgreSQL 16.14 在固定 search_path 下对冻结 U4 DDL 的反解析。
_CHECKS = {
    "ck_arc_authority_expiry": (
        "CHECK (((send_authority_expires_at IS NULL) OR (send_authority_expires_at > send_authority_issued_at)))",
        ("send_authority_expires_at", "send_authority_issued_at"),
    ),
    "ck_arc_authority_state_closed": (
        """CHECK (((send_authority_state COLLATE "C") = ANY (ARRAY['UNISSUED'::text, 'ISSUED'::text, 'CONSUMED'::text, 'NO_SEND_CLOSED_UNISSUED'::text, 'NO_SEND_CLOSED'::text, 'READBACK_ONLY'::text, 'REVOKED'::text, 'LEGACY_READBACK_ONLY'::text])))""",
        ("send_authority_state",),
    ),
    "ck_arc_issued_all_or_none": (
        """CHECK (((((send_authority_state COLLATE "C") = ANY (ARRAY['UNISSUED'::text, 'NO_SEND_CLOSED_UNISSUED'::text, 'LEGACY_READBACK_ONLY'::text])) AND (send_authority_id IS NULL) AND (send_authority_fence IS NULL) AND (send_authority_issued_at IS NULL) AND (send_authority_expires_at IS NULL) AND (send_authority_request_fingerprint IS NULL) AND (send_authority_fingerprint IS NULL) AND (sink_key_sha256 IS NULL)) OR (((send_authority_state COLLATE "C") = ANY (ARRAY['ISSUED'::text, 'CONSUMED'::text, 'NO_SEND_CLOSED'::text, 'READBACK_ONLY'::text, 'REVOKED'::text])) AND (send_authority_id IS NOT NULL) AND (send_authority_fence IS NOT NULL) AND (send_authority_issued_at IS NOT NULL) AND (send_authority_expires_at IS NOT NULL) AND (send_authority_request_fingerprint IS NOT NULL) AND (send_authority_fingerprint IS NOT NULL) AND (sink_key_sha256 IS NOT NULL))))""",
        ("send_authority_state", "send_authority_id", "send_authority_fence", "send_authority_issued_at",
         "send_authority_expires_at", "send_authority_request_fingerprint", "send_authority_fingerprint",
         "sink_key_sha256"),
    ),
    "ck_arc_legacy_inactive": (
        """CHECK ((((send_authority_state COLLATE "C") <> 'LEGACY_READBACK_ONLY'::text) OR (invocation_authority_slot_active IS FALSE)))""",
        ("send_authority_state", "invocation_authority_slot_active"),
    ),
    "ck_arc_original_fence_positive": (
        "CHECK ((original_invocation_attempt_fence > 0))", ("original_invocation_attempt_fence",),
    ),
    "ck_arc_original_matches_old_attempt": (
        "CHECK ((attempt_id = original_invocation_attempt_id))", ("attempt_id", "original_invocation_attempt_id"),
    ),
    "ck_arc_original_token_hex64": (
        """CHECK (((original_invocation_attempt_token_sha256 COLLATE "C") ~ '^[0-9a-f]{64}$'::text))""",
        ("original_invocation_attempt_token_sha256",),
    ),
    "ck_arc_send_fence_positive": (
        "CHECK (((send_authority_fence IS NULL) OR (send_authority_fence > 0)))", ("send_authority_fence",),
    ),
    "ck_arc_send_fingerprint_hex64": (
        """CHECK (((send_authority_fingerprint IS NULL) OR ((send_authority_fingerprint COLLATE "C") ~ '^[0-9a-f]{64}$'::text)))""",
        ("send_authority_fingerprint",),
    ),
    "ck_arc_send_request_hex64": (
        """CHECK (((send_authority_request_fingerprint IS NULL) OR ((send_authority_request_fingerprint COLLATE "C") ~ '^[0-9a-f]{64}$'::text)))""",
        ("send_authority_request_fingerprint",),
    ),
    "ck_arc_sink_hex64": (
        """CHECK (((sink_key_sha256 IS NULL) OR ((sink_key_sha256 COLLATE "C") ~ '^[0-9a-f]{64}$'::text)))""",
        ("sink_key_sha256",),
    ),
    "ck_arc_slot_fingerprint_hex64": (
        """CHECK (((invocation_authority_slot_fingerprint IS NULL) OR ((invocation_authority_slot_fingerprint COLLATE "C") ~ '^[0-9a-f]{64}$'::text)))""",
        ("invocation_authority_slot_fingerprint",),
    ),
    "ck_arc_slot_pair": (
        "CHECK ((invocation_authority_slot_active = (invocation_authority_slot_fingerprint IS NOT NULL)))",
        ("invocation_authority_slot_active", "invocation_authority_slot_fingerprint"),
    ),
    "ck_arc_start_permanent_zero": ("CHECK ((start_dispatch_version = 0))", ("start_dispatch_version",)),
}

_CONSTRAINT_NAMES = tuple(sorted(set(_UNIQUE_KEYS) | set(_FOREIGN) | set(_CHECKS)))
_INDEX_NAMES = tuple(sorted(_INDEX_KEYS))
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")
_CONSTRAINT_CATALOG = text("""
SELECT c.relname::text, c.oid, k.conname::text, k.oid, k.contype::text,
       pg_catalog.pg_get_constraintdef(k.oid), k.conkey, k.confrelid, k.conindid,
       COALESCE(k.confkey, ARRAY[]::pg_catalog.int2[]),
       ARRAY(SELECT a.attname::text
             FROM pg_catalog.unnest(k.conkey) WITH ORDINALITY AS slot(number, ordinal)
             JOIN pg_catalog.pg_attribute AS a ON a.attrelid = k.conrelid
               AND a.attnum = slot.number AND NOT a.attisdropped ORDER BY slot.ordinal),
       ARRAY(SELECT a.attname::text
             FROM pg_catalog.unnest(k.confkey) WITH ORDINALITY AS slot(number, ordinal)
             JOIN pg_catalog.pg_attribute AS a ON a.attrelid = k.confrelid
               AND a.attnum = slot.number AND NOT a.attisdropped ORDER BY slot.ordinal),
       ARRAY(SELECT t.oid FROM pg_catalog.pg_trigger AS t WHERE t.tgconstraint = k.oid ORDER BY t.oid),
       k.convalidated AND NOT (k.condeferrable OR k.condeferred)
       AND k.conislocal AND k.coninhcount = 0 AND k.conparentid = 0
       AND k.connoinherit = (k.contype <> 'c') AND k.connamespace = c.relnamespace
       AND c.relowner = n.nspowner AND c.relowner = (current_user::pg_catalog.regrole)::pg_catalog.oid
       AND CASE k.contype
           WHEN 'c' THEN k.confrelid = 0 AND k.conindid = 0 AND k.confkey IS NULL
           WHEN 'u' THEN k.confrelid = 0 AND k.conindid <> 0 AND k.confkey IS NULL
           WHEN 'f' THEN k.confmatchtype = 'f' AND k.confupdtype = 'a' AND k.confdeltype = 'r'
                AND ARRAY(
                    SELECT CASE WHEN p.pronamespace = 'pg_catalog'::pg_catalog.regnamespace
                         AND t.tgisinternal AND t.tgenabled = 'O' AND t.tgparentid = 0
                         AND t.tgname::text COLLATE pg_catalog."C" =
                             (CASE WHEN p.proname IN ('RI_FKey_check_ins', 'RI_FKey_check_upd')
                                   THEN 'RI_ConstraintTrigger_c_' ELSE 'RI_ConstraintTrigger_a_' END || t.oid::text)
                         AND t.tgrelid = CASE WHEN p.proname IN ('RI_FKey_check_ins', 'RI_FKey_check_upd')
                                             THEN k.conrelid ELSE k.confrelid END
                         AND t.tgconstrrelid = CASE WHEN p.proname IN ('RI_FKey_check_ins', 'RI_FKey_check_upd')
                                                   THEN k.confrelid ELSE k.conrelid END
                         AND t.tgconstrindid = k.conindid AND NOT (t.tgdeferrable OR t.tginitdeferred)
                         AND t.tgnargs = 0 AND t.tgargs = pg_catalog.decode('', 'hex')
                         AND t.tgattr::text = '' AND t.tgqual IS NULL
                         AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
                         AND EXISTS (
                             SELECT 1 FROM pg_catalog.pg_depend AS d
                             WHERE d.classid = 'pg_catalog.pg_trigger'::pg_catalog.regclass
                               AND d.objid = t.oid AND d.objsubid = 0
                               AND d.refclassid = 'pg_catalog.pg_constraint'::pg_catalog.regclass
                               AND d.refobjid = k.oid AND d.refobjsubid = 0 AND d.deptype = 'i'
                         )
                         THEN p.proname::text || ':' || t.tgtype::text END
                    FROM pg_catalog.pg_trigger AS t JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
                    WHERE t.tgconstraint = k.oid ORDER BY p.proname COLLATE pg_catalog."C"
                ) = ARRAY['RI_FKey_check_ins:5', 'RI_FKey_check_upd:17',
                          'RI_FKey_noaction_upd:17', 'RI_FKey_restrict_del:9']
           ELSE false END
FROM pg_catalog.pg_constraint AS k
JOIN pg_catalog.pg_class AS c ON c.oid = k.conrelid
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'dayu_platform' AND k.conname::text = ANY(:names)
ORDER BY k.conname COLLATE pg_catalog."C"
""")
_INDEX_CATALOG = text("""
SELECT c.relname::text, c.oid, x.relname::text, x.oid,
       pg_catalog.pg_get_indexdef(x.oid), i.indkey::pg_catalog.int2[],
       pg_catalog.pg_get_expr(i.indpred, i.indrelid),
       ARRAY(SELECT a.attname::text
             FROM pg_catalog.unnest(i.indkey) WITH ORDINALITY AS slot(number, ordinal)
             JOIN pg_catalog.pg_attribute AS a ON a.attrelid = i.indrelid
               AND a.attnum = slot.number AND NOT a.attisdropped ORDER BY slot.ordinal),
       x.relnamespace = c.relnamespace AND x.relowner = c.relowner
       AND x.relkind = 'i' AND x.relpersistence = 'p' AND x.reloptions IS NULL
       AND x.reltablespace = 0 AND NOT x.relispartition AND am.amname = 'btree'
       AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive AND i.indimmediate
       AND NOT (i.indisprimary OR i.indisexclusion OR i.indisclustered OR i.indisreplident OR i.indnullsnotdistinct)
       AND i.indexprs IS NULL AND i.indnkeyatts = i.indnatts
       AND ARRAY(SELECT pg_catalog.unnest(i.indoption)) = pg_catalog.array_fill(0::pg_catalog.int2, ARRAY[i.indnatts::integer])
       AND c.relowner = n.nspowner AND c.relowner = (current_user::pg_catalog.regrole)::pg_catalog.oid
FROM pg_catalog.pg_index AS i
JOIN pg_catalog.pg_class AS c ON c.oid = i.indrelid
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_class AS x ON x.oid = i.indexrelid
JOIN pg_catalog.pg_am AS am ON am.oid = x.relam
WHERE n.nspname = 'dayu_platform' AND x.relname::text = ANY(:names)
ORDER BY x.relname COLLATE pg_catalog."C"
""")


@dataclass(frozen=True, slots=True)
class F0InstalledArcConstraint:
    """已核实的新增约束，保留原生父子关系、键槽、索引和触发器标识。"""

    relation: str
    relation_oid: int
    name: str
    oid: int
    kind: str
    definition: str
    attribute_numbers: tuple[int, ...]
    referenced_relation_oid: int
    index_oid: int
    referenced_attribute_numbers: tuple[int, ...]
    ri_trigger_oids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class F0InstalledArcIndex:
    """已核实的新增索引，保留原生父表、物理键槽与部分索引谓词。"""

    relation: str
    relation_oid: int
    name: str
    oid: int
    definition: str
    attribute_numbers: tuple[int, ...]
    predicate: str | None


@dataclass(frozen=True, slots=True)
class F0InstalledArc:
    """U4 后的 ARC 列槽和按名称有序的新增对象。"""

    catalog: F0ArcSlots
    constraints: tuple[F0InstalledArcConstraint, ...]
    indexes: tuple[F0InstalledArcIndex, ...]

    def receipt_fields(self) -> dict[str, JsonValue]:
        """返回实际物理槽及新增对象的 JSON 投影，无额外异常。"""
        return {
            **self.catalog.receipt_fields(),
            "arc_added_catalog": {
                "constraints": [{
                    "relation": k.relation, "relation_oid": k.relation_oid, "name": k.name, "oid": k.oid,
                    "kind": k.kind, "definition": k.definition, "attribute_numbers": list(k.attribute_numbers),
                    "referenced_relation_oid": k.referenced_relation_oid, "index_oid": k.index_oid,
                    "referenced_attribute_numbers": list(k.referenced_attribute_numbers),
                    "ri_trigger_oids": list(k.ri_trigger_oids),
                } for k in self.constraints],
                "indexes": [{
                    "relation": i.relation, "relation_oid": i.relation_oid, "name": i.name, "oid": i.oid,
                    "definition": i.definition, "attribute_numbers": list(i.attribute_numbers),
                    "predicate": i.predicate,
                } for i in self.indexes],
            },
        }


def _read_indexes(connection: Connection) -> dict[str, F0InstalledArcIndex]:
    """参数为根事务连接。核对新增索引的定义、谓词及列槽，漂移时拒绝。"""
    indexes: dict[str, F0InstalledArcIndex] = {}
    for relation, relation_oid, name, oid, definition, numbers, predicate, columns, valid in connection.execute(
        _INDEX_CATALOG, {"names": list(_INDEX_NAMES)},
    ):
        if name not in _INDEX_KEYS or name in indexes:
            raise PlatformMigrationAdmissionError(_DRIFT)
        expected_relation, expected_columns = _INDEX_KEYS[name]
        expected_predicate = _PREDICATE if name == _PARTIAL else None
        expected_definition = (
            f"CREATE UNIQUE INDEX {name} ON dayu_platform.{expected_relation} USING btree "
            f"({', '.join(expected_columns)})"
        )
        if expected_predicate is not None:
            expected_definition += f" WHERE {expected_predicate}"
        if (
            valid is not True or relation != expected_relation or tuple(columns) != expected_columns
            or definition != expected_definition or predicate != expected_predicate
            or len(numbers) != len(expected_columns) or any(type(n) is not int or n <= 0 for n in numbers)
            or type(oid) is not int or oid <= 0 or type(relation_oid) is not int or relation_oid <= 0
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        indexes[name] = F0InstalledArcIndex(relation, relation_oid, name, oid, definition, tuple(numbers), predicate)
    if tuple(indexes) != _INDEX_NAMES:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return indexes


def _read_constraints(
    connection: Connection, arc: F0ArcSlots, indexes: dict[str, F0InstalledArcIndex],
) -> tuple[F0InstalledArcConstraint, ...]:
    """参数为根事务连接、实际 ARC 和已核索引。返回新增约束及原生键，漂移时拒绝。"""
    constraints: dict[str, F0InstalledArcConstraint] = {}
    for row in connection.execute(_CONSTRAINT_CATALOG, {"names": list(_CONSTRAINT_NAMES)}):
        (
            relation, relation_oid, name, oid, kind, definition, numbers, parent_oid, index_oid,
            parent_numbers, columns, parent_columns, trigger_oids, valid,
        ) = row
        if valid is not True or name in constraints or type(oid) is not int or oid <= 0:
            raise PlatformMigrationAdmissionError(_DRIFT)
        expected_parent_oid, expected_index_oid, expected_parent_numbers = 0, 0, ()
        expected_relation, expected_relation_oid = _ARC, arc.relation_oid
        if name in _CHECKS:
            expected_definition, expected_columns = _CHECKS[name]
            expected_kind = "c"
        elif name in _UNIQUE_KEYS:
            expected_relation, expected_columns = _UNIQUE_KEYS[name]
            index = indexes[name]
            expected_relation_oid, expected_index_oid = index.relation_oid, index.oid
            expected_kind = "u"
            expected_definition = f"UNIQUE ({', '.join(expected_columns)})"
            if tuple(numbers) != index.attribute_numbers:
                raise PlatformMigrationAdmissionError(_DRIFT)
        elif name in _FOREIGN:
            parent, expected_parent_columns = _FOREIGN[name]
            index = indexes[_FOREIGN_BACKING[name]]
            expected_parent_oid, expected_index_oid = index.relation_oid, index.oid
            expected_parent_numbers = index.attribute_numbers
            expected_columns = _ORIGINAL_ATTEMPT
            expected_kind = "f"
            expected_definition = (
                f"FOREIGN KEY ({', '.join(expected_columns)}) REFERENCES dayu_platform.{parent}"
                f"({', '.join(expected_parent_columns)}) MATCH FULL ON DELETE RESTRICT"
            )
            if tuple(parent_columns) != expected_parent_columns or len(set(trigger_oids)) != 4:
                raise PlatformMigrationAdmissionError(_DRIFT)
        else:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if (
            (relation, relation_oid, kind, definition, tuple(columns)) !=
            (expected_relation, expected_relation_oid, expected_kind, expected_definition, expected_columns)
            or (parent_oid, index_oid, tuple(parent_numbers)) !=
            (expected_parent_oid, expected_index_oid, expected_parent_numbers)
            or len(numbers) != len(expected_columns) or any(type(n) is not int or n <= 0 for n in numbers)
            or (kind != "f" and (parent_columns or trigger_oids))
            or any(type(n) is not int or n <= 0 for n in trigger_oids)
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        constraints[name] = F0InstalledArcConstraint(
            relation, relation_oid, name, oid, kind, definition, tuple(numbers), parent_oid, index_oid,
            tuple(parent_numbers), tuple(trigger_oids),
        )
    if tuple(constraints) != _CONSTRAINT_NAMES:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return tuple(constraints.values())


def read_f0_installed_arc(
    connection: Connection, lock: MigrationLockWitness, baseline: F0ArcSlots,
) -> F0InstalledArc:
    """按已核前像读取 U4 的实际 ARC 和新增键，供同一迁移事务的端点比对。

    Args:
        connection: 持有当前根迁移事务的引导连接。
        lock: 绑定同一物理连接、数据库和顶层事务的锁见证。
        baseline: 同事务已核的 ARC 前像。

    Returns:
        已核列槽、约束及索引，带可序列化的实际标识。

    Raises:
        PlatformMigrationAdmissionError: 锁、列槽、键、表达式或索引属性漂移。
        DBAPIError: PostgreSQL 读取失败，由调用方回滚根事务。
    """
    assert_migration_lock(connection, lock)
    search_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    catalog = read_f0_arc_slots(connection, lock)
    _installed(baseline, catalog)
    indexes = _read_indexes(connection)
    constraints = _read_constraints(connection, catalog, indexes)
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    assert_migration_lock(connection, lock)
    return F0InstalledArc(catalog, constraints, tuple(indexes.values()))
