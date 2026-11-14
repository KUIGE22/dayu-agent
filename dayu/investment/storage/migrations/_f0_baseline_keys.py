"""核对原 0008 的键、物理索引和 CHECK 目录。"""

from dataclasses import dataclass

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_early_keys import (
    _EARLY_CHECKS,
    _EARLY_INDEXES,
    _EARLY_KEYS,
)
from dayu.investment.storage.migrations._f0_baseline_later_checks import _LATER_CHECKS
from dayu.investment.storage.migrations._f0_baseline_later_keys import (
    _LATER_INDEXES,
    _LATER_KEY_CONSTRAINTS,
)

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_OID_MAX = 2**32 - 1


@dataclass(frozen=True, slots=True)
class F0BaselineConstraint:
    """已核约束的实际标识与目标关系和索引。"""

    name: str
    kind: str
    definition: str
    oid: int
    referenced_relation_oid: int
    index_oid: int
    ri_trigger_oids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class F0BaselineIndex:
    """已核物理索引的实际标识及规范定义。"""

    name: str
    definition: str
    oid: int


# Alembic 1.18 的默认版本表主键独立于 34 张平台表。
_CONSTRAINTS: dict[str, dict[str, tuple[str, str]]] = {
    "alembic_version": {"alembic_version_pkc": ("p", "PRIMARY KEY (version_num)")},
}
for _table, _name, _kind, _definition in (*_EARLY_KEYS, *_LATER_KEY_CONSTRAINTS):
    _CONSTRAINTS.setdefault(_table, {})[_name] = (_kind, _definition)
for _table, _name, _check in (*_EARLY_CHECKS, *_LATER_CHECKS):
    _CONSTRAINTS.setdefault(_table, {})[_name] = ("c", _check)

_INDEXES: dict[str, dict[str, str]] = {
    "alembic_version": {
        "alembic_version_pkc": "CREATE UNIQUE INDEX alembic_version_pkc ON public.alembic_version USING btree (version_num)",
    },
}
for _table, _name, _definition in (*_EARLY_INDEXES, *_LATER_INDEXES):
    _INDEXES.setdefault(_table, {})[_name] = _definition

# 约束与索引投影嵌入同一目录查询，随版本行、关系和列共用语句快照。
CONSTRAINTS_SQL = """
COALESCE((
    SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
        con.conname::text, con.contype::text, pg_catalog.pg_get_constraintdef(con.oid),
        con.oid::bigint, con.confrelid::bigint, con.conindid::bigint,
        CASE WHEN con.contype = 'f' THEN ARRAY(
            SELECT tr.oid::bigint
            FROM pg_catalog.pg_trigger AS tr
            WHERE tr.tgconstraint = con.oid
            ORDER BY tr.oid
        ) ELSE ARRAY[]::bigint[] END,
        con.connamespace = c.relnamespace AND con.convalidated
        AND NOT (con.condeferrable OR con.condeferred)
        AND con.connoinherit = (con.contype <> 'c')
        AND con.conislocal AND con.coninhcount = 0 AND con.conparentid = 0::oid
        AND CASE con.contype
            WHEN 'c' THEN con.confrelid = 0::oid AND con.conindid = 0::oid
            WHEN 'f' THEN idx.indrelid = con.confrelid AND idx.indisunique
                AND idx.indisvalid AND idx.indisready AND idx.indislive
                AND idx.indpred IS NULL AND idx.indexprs IS NULL AND idx.indimmediate
                AND idx.indnkeyatts = pg_catalog.cardinality(con.confkey)
                AND idx.indkey::smallint[] @> con.confkey
                AND con.confdeltype = 'r' AND con.confupdtype = 'a' AND con.confmatchtype = 's'
                AND ARRAY(
                    SELECT CASE WHEN ns.nspname = 'pg_catalog' AND tr.tgisinternal
                           AND tr.tgenabled = 'O' AND tr.tgparentid = 0::oid
                           AND tr.tgname::text COLLATE pg_catalog."C" =
                               (CASE WHEN proc.proname IN ('RI_FKey_check_ins', 'RI_FKey_check_upd')
                                     THEN 'RI_ConstraintTrigger_c_' ELSE 'RI_ConstraintTrigger_a_' END || tr.oid::text)
                           AND tr.tgconstrindid = con.conindid
                           AND NOT (tr.tgdeferrable OR tr.tginitdeferred)
                           AND tr.tgnargs = 0 AND tr.tgargs = pg_catalog.decode('', 'hex')
                           AND tr.tgattr::text = '' AND tr.tgqual IS NULL
                           AND tr.tgoldtable IS NULL AND tr.tgnewtable IS NULL
                           AND CASE WHEN proc.proname IN ('RI_FKey_check_ins', 'RI_FKey_check_upd')
                                    THEN tr.tgrelid = con.conrelid AND tr.tgconstrrelid = con.confrelid
                                    ELSE tr.tgrelid = con.confrelid AND tr.tgconstrrelid = con.conrelid END
                           AND EXISTS (
                               SELECT 1 FROM pg_catalog.pg_depend AS d
                               WHERE d.classid = 'pg_catalog.pg_trigger'::pg_catalog.regclass
                                 AND d.objid = tr.oid AND d.objsubid = 0
                                 AND d.refclassid = 'pg_catalog.pg_constraint'::pg_catalog.regclass
                                 AND d.refobjid = con.oid AND d.refobjsubid = 0 AND d.deptype = 'i'
                           )
                           THEN proc.proname::text || ':' || tr.tgtype::text END
                    FROM pg_catalog.pg_trigger AS tr
                    JOIN pg_catalog.pg_proc AS proc ON proc.oid = tr.tgfoid
                    JOIN pg_catalog.pg_namespace AS ns ON ns.oid = proc.pronamespace
                    WHERE tr.tgconstraint = con.oid
                    ORDER BY proc.proname COLLATE pg_catalog."C"
                ) = ARRAY['RI_FKey_check_ins:5', 'RI_FKey_check_upd:17',
                          'RI_FKey_noaction_upd:17', 'RI_FKey_restrict_del:9']
            WHEN 'p' THEN idx.indrelid = c.oid AND idx.indisprimary AND idx.indisunique
                AND backing.relname = con.conname
            WHEN 'u' THEN idx.indrelid = c.oid AND NOT idx.indisprimary AND idx.indisunique
                AND backing.relname = con.conname
            ELSE false END
    ) ORDER BY con.conname COLLATE pg_catalog."C")
    FROM pg_catalog.pg_constraint AS con
    LEFT JOIN pg_catalog.pg_index AS idx ON idx.indexrelid = con.conindid
    LEFT JOIN pg_catalog.pg_class AS backing ON backing.oid = con.conindid
    WHERE con.conrelid = c.oid
), '[]'::jsonb)
"""

INDEXES_SQL = """
COALESCE((
    SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
        idx_class.relname::text, pg_catalog.pg_get_indexdef(idx_class.oid), idx_class.oid::bigint,
        idx_class.relnamespace = c.relnamespace AND idx_class.relowner = c.relowner
        AND idx_class.relkind = 'i' AND idx_class.relpersistence = 'p'
        AND idx_class.reloptions IS NULL AND idx_class.reltablespace = 0::oid
        AND NOT idx_class.relispartition
        AND idx.indisvalid AND idx.indisready AND idx.indislive AND idx.indimmediate
        AND NOT (idx.indisexclusion OR idx.indisclustered OR idx.indisreplident OR idx.indnullsnotdistinct)
    ) ORDER BY idx_class.relname COLLATE pg_catalog."C")
    FROM pg_catalog.pg_index AS idx
    JOIN pg_catalog.pg_class AS idx_class ON idx_class.oid = idx.indexrelid
    WHERE idx.indrelid = c.oid
), '[]'::jsonb)
"""


def _valid_oid(value: JsonValue, *, zero_allowed: bool = False) -> bool:
    """检查 value 是否为有界目录 OID。按字段允许零哨兵，返回布尔值。"""
    return type(value) is int and (0 if zero_allowed else 1) <= value <= _OID_MAX


def read_f0_baseline_keys(
    table: str, constraints: JsonValue, indexes: JsonValue,
) -> tuple[tuple[F0BaselineConstraint, ...], tuple[F0BaselineIndex, ...]]:
    """核对 table 的约束与索引目录，并保留其实际 OID。

    Args:
        table: 已绑定的原始平台表名。
        constraints: 同一目录语句的约束投影。
        indexes: 同一目录语句的索引投影。

    Returns:
        各自按名称有序的约束和物理索引。

    Raises:
        PlatformMigrationAdmissionError: 目录对象身份、类型、集合或定义不符。
    """
    expected_constraints = _CONSTRAINTS.get(table, {})
    expected_indexes = _INDEXES.get(table, {})
    if (
        not isinstance(constraints, list) or not isinstance(indexes, list)
        or len(constraints) != len(expected_constraints) or len(indexes) != len(expected_indexes)
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    actual_constraints: list[F0BaselineConstraint] = []
    actual_indexes: list[F0BaselineIndex] = []
    for name, row in zip(sorted(expected_constraints), constraints, strict=True):
        if not isinstance(row, list) or len(row) != 8:
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual_name, kind, definition, oid, referenced, index_oid, trigger_oids, admissible = row
        expected_kind, expected_definition = expected_constraints[name]
        if (
            actual_name != name or type(kind) is not str or kind != expected_kind
            or type(definition) is not str or definition != expected_definition
            or type(oid) is not int or not _valid_oid(oid)
            or type(referenced) is not int or not _valid_oid(referenced, zero_allowed=kind != "f")
            or type(index_oid) is not int or not _valid_oid(index_oid, zero_allowed=kind == "c")
            or not isinstance(trigger_oids, list) or len(trigger_oids) != (4 if kind == "f" else 0)
            or admissible is not True
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        triggers: list[int] = []
        for trigger_oid in trigger_oids:
            if type(trigger_oid) is not int or not _valid_oid(trigger_oid):
                raise PlatformMigrationAdmissionError(_DRIFT)
            triggers.append(trigger_oid)
        actual_constraints.append(F0BaselineConstraint(name, kind, definition, oid, referenced, index_oid, tuple(triggers)))
    for name, row in zip(sorted(expected_indexes), indexes, strict=True):
        if not isinstance(row, list) or len(row) != 4:
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual_name, definition, oid, admissible = row
        if (
            actual_name != name or type(definition) is not str or definition != expected_indexes[name]
            or type(oid) is not int or not _valid_oid(oid) or admissible is not True
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual_indexes.append(F0BaselineIndex(name, definition, oid))
    return tuple(actual_constraints), tuple(actual_indexes)
