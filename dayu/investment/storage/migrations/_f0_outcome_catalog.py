"""按原生目录核对 U5 的 Q01/O01 及其限定角色依赖。"""

import json
from dataclasses import dataclass
from typing import TypeAlias

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError

_CONFLICT = "F0_OUTCOME_CATALOG_CONFLICT"
F0OutcomeRoleDependency: TypeAlias = tuple[int, int, int, str]


@dataclass(frozen=True, slots=True)
class F0OutcomeForeignKeyParent:
    """Q01 外键已核实的父关系、父键和四个 RI 触发器身份。"""

    relation_oid: int
    rowtype_oid: int
    constraint_oid: int
    index_oid: int
    attribute_numbers: tuple[int, ...]
    ri_trigger_oids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class F0OutcomeConstraint:
    """Q01 约束和物理列身份；非键约束没有支撑索引。"""

    name: str
    kind: str
    oid: int
    attribute_numbers: tuple[int, ...]
    index_oid: int | None
    parent: F0OutcomeForeignKeyParent | None


@dataclass(frozen=True, slots=True)
class F0OutcomeIndex:
    """Q01 本地索引身份和物理列顺序。"""

    name: str
    oid: int
    attribute_numbers: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class F0OutcomeRoutine:
    """已与冻结正文和 ABI 比对的 Q01 guard 或 O01 例程。"""

    name: str
    oid: int
    body_sha256: str
    argument_type_oids: tuple[int, ...]
    return_type_oid: int


@dataclass(frozen=True, slots=True)
class F0OutcomeCatalog:
    """一个目录截面内的 Q01/O01 对象身份与原生角色依赖。"""

    namespace_oid: int
    relation_oid: int
    rowtype_oid: int
    bootstrap_oid: int
    function_owner_oid: int
    policy_oid: int
    guard_trigger_oid: int
    constraints: tuple[F0OutcomeConstraint, ...]
    indexes: tuple[F0OutcomeIndex, ...]
    routines: tuple[F0OutcomeRoutine, ...]
    role_dependencies: frozenset[F0OutcomeRoleDependency]
    runtime_grants_applied: bool

    def receipt_fields(self) -> dict[str, JsonValue]:
        """编码经核验的 Q01/O01 身份与授权阶段，供安装后像使用。"""
        constraints: list[JsonValue] = []
        for constraint in self.constraints:
            parent = constraint.parent
            constraints.append({
                "name": constraint.name,
                "kind": constraint.kind,
                "oid": constraint.oid,
                "attribute_numbers": list(constraint.attribute_numbers),
                "index_oid": constraint.index_oid,
                "parent": None if parent is None else {
                    "relation_oid": parent.relation_oid,
                    "rowtype_oid": parent.rowtype_oid,
                    "constraint_oid": parent.constraint_oid,
                    "index_oid": parent.index_oid,
                    "attribute_numbers": list(parent.attribute_numbers),
                    "ri_trigger_oids": list(parent.ri_trigger_oids),
                },
            })
        return {"outcome_catalog": {
            "namespace_oid": self.namespace_oid,
            "relation_oid": self.relation_oid,
            "rowtype_oid": self.rowtype_oid,
            "bootstrap_oid": self.bootstrap_oid,
            "function_owner_oid": self.function_owner_oid,
            "policy_oid": self.policy_oid,
            "guard_trigger_oid": self.guard_trigger_oid,
            "constraints": constraints,
            "indexes": [
                {"name": i.name, "oid": i.oid, "attribute_numbers": list(i.attribute_numbers)} for i in self.indexes
            ],
            "routines": [
                {
                    "name": r.name,
                    "oid": r.oid,
                    "body_sha256": r.body_sha256,
                    "argument_type_oids": list(r.argument_type_oids),
                    "return_type_oid": r.return_type_oid,
                }
                for r in self.routines
            ],
            "role_dependencies": [
                {"class_oid": cls, "object_oid": obj, "object_subid": subid, "kind": kind}
                for cls, obj, subid, kind in sorted(self.role_dependencies)
            ],
            "runtime_grants_applied": self.runtime_grants_applied,
        }}


# 原 P1 Q01 的列顺序与 PostgreSQL 16 内建类型/typmod。此清单独立于建表 DDL。
_COLUMNS = (
    ("tenant_id", 2950, -1),
    ("sink_key_sha256", 1042, 68),
    ("job_run_id", 2950, -1),
    ("correlation_id", 2950, -1),
    ("reserved_host_run_id", 25, -1),
    ("original_invocation_attempt_id", 2950, -1),
    ("original_invocation_attempt_fence", 20, -1),
    ("original_invocation_attempt_token_sha256", 1042, 68),
    ("completing_attempt_id", 2950, -1),
    ("completing_attempt_fence", 20, -1),
    ("completing_attempt_token_sha256", 1042, 68),
    ("host_outcome", 1043, 36),
    ("envelope_bytes", 17, -1),
    ("envelope_sha256", 1042, 68),
    ("result_schema_name", 1043, 100),
    ("result_schema_version", 23, -1),
    ("result_document_bytes", 17, -1),
    ("result_document_sha256", 1042, 68),
    ("committed_at", 1184, -1),
)
# 原 Q01 guard 与已核验内建类型限定的 O01 正文及 ABI。
_ROUTINES = (
    (
        "guard_q001_storage_v1",
        "647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152",
        (), (),
    ),
    (
        "commit_agent_run_outcome_v1",
        "746652be0bd50ab4346b0fb4699ea97acc0d30d0c2c2d572c7fc5576ee0defb0",
        (2950, 25, 2950, 2950, 25, 2950, 20, 25, 2950, 20, 25, 25, 17, 25, 25, 23, 17, 25, 2950, 20, 25),
        (
            "p_tenant_id", "p_sink_key_sha256", "p_job_run_id", "p_correlation_id", "p_reserved_host_run_id",
            "p_original_invocation_attempt_id", "p_original_invocation_attempt_fence",
            "p_original_invocation_attempt_token_sha256", "p_completing_attempt_id", "p_completing_attempt_fence",
            "p_completing_attempt_token_sha256", "p_host_outcome", "p_envelope_bytes", "p_envelope_sha256",
            "p_result_schema_name", "p_result_schema_version", "p_result_document_bytes", "p_result_document_sha256",
            "p_authorizing_attempt_id", "p_authorizing_fence", "p_authorizing_token_sha256",
        ),
    ),
    (
        "read_agent_run_outcome_v1",
        "7d3ca192e792f303d850c6b2a0f6510ef9d818b8661869311885e523f7fe68d6",
        (2950, 25), ("p_tenant_id", "p_sink_key_sha256"),
    ),
)
_COLUMN_SQL = ",\n    ".join(
    f"({number}, '{name}', {type_oid}::pg_catalog.oid, {typmod})"
    for number, (name, type_oid, typmod) in enumerate(_COLUMNS, 1)
)
_ROUTINE_SQL = ",\n    ".join(
    f"('{name}', '{digest}', ARRAY[{', '.join(map(str, argument_types))}]::pg_catalog.oid[], "
    f"ARRAY[{', '.join(repr(argument_name) for argument_name in argument_names)}]::pg_catalog.text[])"
    for name, digest, argument_types, argument_names in _ROUTINES
)
_POLICY_EXPRESSION = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = tenant_id)"
# 冻结 P1:91–101、2042–2046、2443 的 PostgreSQL 16 规范目录投影。
_HASH_CHECK_COLUMNS = (
    (2, "sink_key_sha256"),
    (8, "original_invocation_attempt_token_sha256"),
    (11, "completing_attempt_token_sha256"),
    (14, "envelope_sha256"),
    (18, "result_document_sha256"),
)
_CHECKS = (
    *((f"ck_q1_{name}", key, f"CHECK (({name} ~ '^[0-9a-f]{{64}}$'::text))")
      for key, name in _HASH_CHECK_COLUMNS),
    ("ck_q1_inline_01", 16, "CHECK ((result_schema_version > 0))"),
    (
        "ck_q1_inline_02", 12,
        "CHECK (((host_outcome)::text = ANY ((ARRAY['NO_SEND_PROVEN'::character varying, "
        "'RESULT_COMMITTED'::character varying, 'HOST_FAILED'::character varying, "
        "'HOST_CANCELLED'::character varying, 'HOST_UNSETTLED'::character varying, "
        "'SINK_COMMIT_UNKNOWN'::character varying, 'INTEGRITY_QUARANTINED'::character varying])::text[])))",
    ),
    (
        "ck_q1_inline_03", 5,
        "CHECK ((((char_length(reserved_host_run_id) >= 1) AND (char_length(reserved_host_run_id) <= 256)) "
        "AND ((octet_length(convert_to(reserved_host_run_id, 'UTF8'::name)) >= 1) "
        "AND (octet_length(convert_to(reserved_host_run_id, 'UTF8'::name)) <= 256))))",
    ),
)
_CHECK_DEFINITIONS = json.dumps([{"name": name, "key": key, "definition": sql} for name, key, sql in _CHECKS])
_SEARCH_PATH = "SELECT pg_catalog.current_setting('search_path')"
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")
_CATALOG = text(f"""
WITH expected_columns(number, name, type_oid, typmod) AS (
    VALUES {_COLUMN_SQL}
), expected_routines(name, body_sha256, argument_types, argument_names) AS (
    VALUES {_ROUTINE_SQL}
), expected_checks AS (
    SELECT name, ARRAY[key] AS keys, definition
    FROM pg_catalog.jsonb_to_recordset(CAST(:checks AS pg_catalog.jsonb))
        AS d(name pg_catalog.text, key pg_catalog.int2, definition pg_catalog.text)
), expected_indexes(name, kind, keys) AS (
    VALUES ('pk_agent_run_outcome_commits', 'p', ARRAY[1,2]::pg_catalog.int2[]),
           ('uq_aro_one_generic_outcome', 'u', ARRAY[1,3,4,5]::pg_catalog.int2[]),
           ('uq_aro_sink_result', 'u', ARRAY[1,2,14,18]::pg_catalog.int2[]),
           ('ix_q1_outcome_readback', 'i', ARRAY[1,3,4,5]::pg_catalog.int2[])
), expected_foreign_keys(name, keys, parent, parent_index, parent_kind, parent_columns) AS (
    VALUES ('fk_agent_run_outcome_commits_tenant_organizations', ARRAY[1]::pg_catalog.int2[],
            'organizations', 'pk_organizations', 'p', ARRAY['id']),
           ('fk_generic_outcome_job', ARRAY[1,3]::pg_catalog.int2[],
            'job_runs', 'uq_job_runs_tenant_id_id', 'u', ARRAY['tenant_id', 'id']),
           ('fk_generic_outcome_correlation', ARRAY[1,3,4,5,6,7,8]::pg_catalog.int2[],
            'agent_run_correlations', 'uq_arc_full_authority', 'u',
            ARRAY['tenant_id', 'job_run_id', 'id', 'reserved_host_run_id', 'original_invocation_attempt_id',
                  'original_invocation_attempt_fence', 'original_invocation_attempt_token_sha256']),
           ('fk_generic_outcome_original_attempt', ARRAY[1,3,6,7,8]::pg_catalog.int2[],
            'job_attempts', 'uq_job_attempt_exact_authority', 'u',
            ARRAY['tenant_id', 'job_run_id', 'id', 'fence', 'lease_token_sha256']),
           ('fk_generic_outcome_completing_attempt', ARRAY[1,3,9,10,11]::pg_catalog.int2[],
            'job_attempts', 'uq_job_attempt_exact_authority', 'u',
            ARRAY['tenant_id', 'job_run_id', 'id', 'fence', 'lease_token_sha256'])
), subject AS (
    SELECT c.oid AS table_oid, c.reltype AS rowtype_oid, c.relnamespace AS namespace_oid,
           c.relowner AS bootstrap_oid, owner.oid AS owner_oid, app.oid AS app_oid, audit.oid AS audit_oid,
           db.oid AS database_oid, c.relacl
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    JOIN pg_catalog.pg_type AS t ON t.oid = c.reltype
    JOIN pg_catalog.pg_am AS am ON am.oid = c.relam
    JOIN pg_catalog.pg_roles AS bootstrap ON bootstrap.rolname = current_user
    JOIN pg_catalog.pg_roles AS owner ON owner.oid = :owner_oid
    JOIN pg_catalog.pg_roles AS app ON app.rolname = 'dayu_platform_app'
    JOIN pg_catalog.pg_roles AS audit ON audit.rolname = 'dayu_platform_audit'
    JOIN pg_catalog.pg_database AS db ON db.datname = pg_catalog.current_database()
    WHERE n.nspname = 'dayu_platform' AND c.relname = 'agent_run_outcome_commits'
      AND bootstrap.rolsuper AND current_user = session_user AND c.relowner = bootstrap.oid
      AND n.nspowner = bootstrap.oid AND owner.rolname = 'dayu_platform_function_owner'
      AND NOT (owner.rolcanlogin OR owner.rolinherit OR owner.rolsuper OR owner.rolcreatedb
               OR owner.rolcreaterole OR owner.rolreplication OR owner.rolbypassrls)
      AND c.relkind = 'r' AND c.relpersistence = 'p' AND am.amname = 'heap'
      AND NOT c.relispartition AND c.reltablespace = 0::pg_catalog.oid AND c.reloptions IS NULL
      AND c.relrowsecurity AND c.relforcerowsecurity AND c.relacl IS NOT NULL
      AND t.typtype = 'c' AND t.typisdefined AND t.typrelid = c.oid AND t.typnamespace = n.oid
      AND t.typowner = c.relowner AND t.typname = c.relname
      AND NOT EXISTS (SELECT FROM pg_catalog.pg_inherits AS i WHERE c.oid IN (i.inhrelid, i.inhparent))
      AND NOT EXISTS (SELECT FROM pg_catalog.pg_rewrite AS r WHERE r.ev_class = c.oid)
), policies AS (
    SELECT p.oid, p.polname = 'tenant_isolation' AND p.polpermissive AND p.polcmd = '*'
       AND pg_catalog.cardinality(p.polroles) = 2 AND p.polroles @> ARRAY[s.app_oid, s.owner_oid]
       AND pg_catalog.pg_get_expr(p.polqual, p.polrelid) = :policy_expression
       AND pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid) = :policy_expression AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_policy AS p ON p.polrelid = s.table_oid
), columns AS (
    SELECT a.attnum, e.number IS NOT NULL AND a.attname::pg_catalog.text = e.name
       AND a.atttypid = e.type_oid AND a.atttypmod = e.typmod
       AND a.attnotnull AND NOT (a.attisdropped OR a.atthasdef OR a.atthasmissing)
       AND a.attislocal AND a.attinhcount = 0 AND a.attidentity = '' AND a.attgenerated = ''
       AND a.attcollation = t.typcollation AND a.attstorage = t.typstorage
       AND a.attcompression = ''
       AND CASE WHEN :runtime_grants_applied THEN a.attacl IS NOT NULL AND ARRAY(
           SELECT CASE WHEN g.grantor = s.bootstrap_oid AND g.grantee = s.owner_oid AND NOT g.is_grantable
                  THEN g.privilege_type END
           FROM pg_catalog.aclexplode(a.attacl) AS g ORDER BY g.privilege_type COLLATE pg_catalog."C"
       ) = ARRAY['INSERT', 'SELECT'] ELSE a.attacl IS NULL END AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_attribute AS a ON a.attrelid = s.table_oid AND (a.attnum > 0 OR a.attacl IS NOT NULL)
    LEFT JOIN expected_columns AS e ON e.number = a.attnum
    LEFT JOIN pg_catalog.pg_type AS t ON t.oid = a.atttypid
), local_indexes AS (
    SELECT i.indexrelid AS oid, e.name, e.kind, e.keys,
       e.name IS NOT NULL AND cls.relnamespace = s.namespace_oid AND cls.relowner = s.bootstrap_oid
       AND cls.relkind = 'i' AND cls.relpersistence = 'p' AND am.amname = 'btree'
       AND cls.reloptions IS NULL AND cls.reltablespace = 0 AND NOT cls.relispartition
       AND i.indisvalid AND i.indisready AND i.indislive AND i.indimmediate
       AND NOT (i.indisexclusion OR i.indisclustered OR i.indisreplident OR i.indnullsnotdistinct)
       AND i.indisprimary = (e.kind = 'p') AND i.indisunique = (e.kind <> 'i')
       AND i.indexprs IS NULL AND i.indpred IS NULL
       AND i.indnatts = pg_catalog.cardinality(e.keys) AND i.indnkeyatts = i.indnatts
       AND ARRAY(SELECT pg_catalog.unnest(i.indkey)) = e.keys
       AND ARRAY(SELECT pg_catalog.unnest(i.indoption)) =
           pg_catalog.array_fill(0::pg_catalog.int2, ARRAY[i.indnatts::pg_catalog.int4])
       AND ARRAY(SELECT pg_catalog.unnest(i.indcollation)) = ARRAY(
           SELECT a.attcollation
           FROM pg_catalog.unnest(e.keys) WITH ORDINALITY AS k(number, ord)
           JOIN pg_catalog.pg_attribute AS a ON a.attrelid = s.table_oid AND a.attnum = k.number
           ORDER BY k.ord
       )
       AND ARRAY(SELECT pg_catalog.unnest(i.indclass)) = ARRAY(
           SELECT oc.oid
           FROM pg_catalog.unnest(e.keys) WITH ORDINALITY AS k(number, ord)
           JOIN expected_columns AS a ON a.number = k.number
           JOIN pg_catalog.pg_opclass AS oc ON oc.opcmethod = am.oid
               AND oc.opcnamespace = 'pg_catalog'::pg_catalog.regnamespace
               AND oc.opcname = CASE a.type_oid
                   WHEN 2950 THEN 'uuid_ops' WHEN 1042 THEN 'bpchar_ops' WHEN 25 THEN 'text_ops' END
           ORDER BY k.ord
       ) AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_index AS i ON i.indrelid = s.table_oid
    JOIN pg_catalog.pg_class AS cls ON cls.oid = i.indexrelid
    LEFT JOIN pg_catalog.pg_am AS am ON am.oid = cls.relam
    LEFT JOIN expected_indexes AS e ON e.name = cls.relname::pg_catalog.text
), foreign_keys AS (
    SELECT con.oid, parent.oid AS parent_oid, parent.reltype AS parent_rowtype_oid,
       parent_key.oid AS parent_constraint_oid, con.confkey AS parent_keys, ri.trigger_oids,
       con.conkey = e.keys
       AND parent.relname::pg_catalog.text = e.parent AND parent.relnamespace = s.namespace_oid
       AND parent.relowner = s.bootstrap_oid AND parent.relkind = 'r'
       AND backing.relname::pg_catalog.text = e.parent_index AND backing.relnamespace = s.namespace_oid
       AND backing.relowner = s.bootstrap_oid AND backing.relkind = 'i'
       AND parent_key.conindid = con.conindid AND parent_key.conkey = con.confkey
       AND parent_key.convalidated AND NOT (parent_key.condeferrable OR parent_key.condeferred)
       AND idx.indrelid = con.confrelid AND idx.indisunique AND idx.indimmediate
       AND idx.indisvalid AND idx.indisready AND idx.indislive AND idx.indpred IS NULL AND idx.indexprs IS NULL
       AND idx.indnkeyatts = pg_catalog.cardinality(con.confkey) AND idx.indnatts = idx.indnkeyatts
       AND ARRAY(SELECT pg_catalog.unnest(idx.indkey)) = con.confkey
       AND ARRAY(
           SELECT a.attname::pg_catalog.text
           FROM pg_catalog.unnest(con.confkey) WITH ORDINALITY AS k(number, ord)
           JOIN pg_catalog.pg_attribute AS a ON a.attrelid = con.confrelid AND a.attnum = k.number AND NOT a.attisdropped
           ORDER BY k.ord
       ) = e.parent_columns
       AND con.confmatchtype = 'f' AND con.confupdtype = 'a' AND con.confdeltype = 'r'
       AND con.confdelsetcols IS NULL
       AND ri.trigger_definitions =
           ARRAY['RI_FKey_check_ins:5', 'RI_FKey_check_upd:17', 'RI_FKey_noaction_upd:17', 'RI_FKey_restrict_del:9']
       AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_constraint AS con ON con.conrelid = s.table_oid AND con.contype = 'f'
    JOIN expected_foreign_keys AS e ON e.name = con.conname::pg_catalog.text
    JOIN pg_catalog.pg_class AS parent ON parent.oid = con.confrelid
    JOIN pg_catalog.pg_class AS backing ON backing.oid = con.conindid
    JOIN pg_catalog.pg_index AS idx ON idx.indexrelid = backing.oid
    JOIN pg_catalog.pg_constraint AS parent_key ON parent_key.conrelid = parent.oid
        AND parent_key.connamespace = s.namespace_oid AND parent_key.conname = backing.relname
        AND parent_key.contype::pg_catalog.text = e.parent_kind
    CROSS JOIN LATERAL (
        SELECT pg_catalog.array_agg(t.oid ORDER BY proc.proname COLLATE pg_catalog."C") AS trigger_oids,
               pg_catalog.array_agg(
                   CASE WHEN t.tgisinternal AND t.tgenabled = 'O' AND t.tgparentid = 0
                        AND t.tgconstrindid = con.conindid AND NOT (t.tgdeferrable OR t.tginitdeferred)
                        AND t.tgnargs = 0 AND t.tgargs = pg_catalog.decode('', 'hex') AND t.tgattr::pg_catalog.text = ''
                        AND t.tgqual IS NULL AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
                        AND proc.pronamespace = 'pg_catalog'::pg_catalog.regnamespace
                        AND CASE WHEN proc.proname IN ('RI_FKey_check_ins', 'RI_FKey_check_upd')
                                 THEN t.tgrelid = s.table_oid AND t.tgconstrrelid = parent.oid
                                 ELSE t.tgrelid = parent.oid AND t.tgconstrrelid = s.table_oid END
                        THEN proc.proname::pg_catalog.text || ':' || t.tgtype::pg_catalog.text END
                   ORDER BY proc.proname COLLATE pg_catalog."C"
               ) AS trigger_definitions
        FROM pg_catalog.pg_trigger AS t
        JOIN pg_catalog.pg_proc AS proc ON proc.oid = t.tgfoid
        WHERE t.tgconstraint = con.oid
    ) AS ri
), constraints AS (
    SELECT con.conname::pg_catalog.text AS name, con.contype::pg_catalog.text AS kind,
       con.oid, con.conkey AS keys, NULLIF(con.conindid, 0::pg_catalog.oid) AS index_oid,
       CASE WHEN f.oid IS NOT NULL THEN pg_catalog.jsonb_build_array(
           f.parent_oid::pg_catalog.int8, f.parent_rowtype_oid::pg_catalog.int8,
           f.parent_constraint_oid::pg_catalog.int8, con.conindid::pg_catalog.int8,
           f.parent_keys, f.trigger_oids::pg_catalog.int8[]
       ) END AS parent,
       con.connamespace = s.namespace_oid AND con.convalidated
       AND NOT (con.condeferrable OR con.condeferred)
       AND con.connoinherit = (con.contype <> 'c') AND con.conislocal
       AND con.coninhcount = 0 AND con.conparentid = 0 AND con.contypid = 0 AND con.conexclop IS NULL
       AND CASE con.contype
           WHEN 'c' THEN con.conkey = c.keys AND pg_catalog.pg_get_constraintdef(con.oid) = c.definition
                         AND con.confrelid = 0 AND con.conindid = 0 AND con.confkey IS NULL
           WHEN 'p' THEN i.kind = 'p' AND con.conkey = i.keys AND con.confrelid = 0 AND con.confkey IS NULL
           WHEN 'u' THEN i.kind = 'u' AND con.conkey = i.keys AND con.confrelid = 0 AND con.confkey IS NULL
           WHEN 'f' THEN f.exact
           ELSE false END AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_constraint AS con ON con.conrelid = s.table_oid
    LEFT JOIN expected_checks AS c ON c.name = con.conname::pg_catalog.text
    LEFT JOIN local_indexes AS i ON i.oid = con.conindid AND i.name = con.conname::pg_catalog.text
    LEFT JOIN foreign_keys AS f ON f.oid = con.oid
), routines AS (
    SELECT p.oid, e.name, e.body_sha256, e.argument_types, p.prorettype,
       p.proowner = s.owner_oid AND p.prokind = 'f' AND lang.lanname = 'plpgsql'
       AND p.provolatile = 'v' AND p.proparallel = 'u' AND p.prosecdef
       AND NOT (p.proisstrict OR p.proleakproof)
       AND p.procost = 100 AND p.pronargdefaults = 0 AND p.proargdefaults IS NULL
       AND p.provariadic = 0::pg_catalog.oid AND p.prosupport = 0::pg_catalog.oid
       AND p.probin IS NULL AND p.prosqlbody IS NULL AND p.protrftypes IS NULL
       AND p.proallargtypes IS NULL AND p.proargmodes IS NULL
       AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform', 'row_security=on']
       AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex') = e.body_sha256
       AND ARRAY(SELECT pg_catalog.unnest(p.proargtypes)) = e.argument_types
       AND COALESCE(p.proargnames, ARRAY[]::pg_catalog.text[]) = e.argument_names
       AND CASE WHEN e.name = 'guard_q001_storage_v1' THEN
            p.prorettype = 'pg_catalog.trigger'::pg_catalog.regtype AND NOT p.proretset AND p.prorows = 0
           ELSE p.prorettype = s.rowtype_oid AND p.proretset AND p.prorows = 1000 END
       AND p.proacl IS NOT NULL AND ARRAY(
           SELECT CASE WHEN g.grantor = s.owner_oid AND g.privilege_type = 'EXECUTE' AND NOT g.is_grantable
                  THEN CASE WHEN g.grantee = s.owner_oid THEN 'owner' WHEN g.grantee = s.app_oid THEN 'app' END END
                  AS role_kind
           FROM pg_catalog.aclexplode(p.proacl) AS g ORDER BY role_kind
       ) = CASE WHEN e.name = 'guard_q001_storage_v1' OR NOT :runtime_grants_applied
                THEN ARRAY['owner'] ELSE ARRAY['app', 'owner'] END AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_proc AS p ON p.pronamespace = s.namespace_oid
    JOIN expected_routines AS e ON p.proname::pg_catalog.text = e.name
    JOIN pg_catalog.pg_language AS lang ON lang.oid = p.prolang
), triggers AS (
    SELECT t.oid, t.tgname = 'tr_q001_storage_v1' AND p.name = 'guard_q001_storage_v1'
       AND t.tgtype = 27 AND t.tgenabled = 'O' AND t.tgqual IS NULL AND t.tgnargs = 0
       AND t.tgargs = pg_catalog.decode('', 'hex') AND t.tgattr::pg_catalog.text = ''
       AND NOT (t.tgdeferrable OR t.tginitdeferred)
       AND t.tgparentid = 0::pg_catalog.oid AND t.tgconstraint = 0::pg_catalog.oid
       AND t.tgconstrrelid = 0::pg_catalog.oid AND t.tgconstrindid = 0::pg_catalog.oid
       AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_trigger AS t ON t.tgrelid = s.table_oid AND NOT t.tgisinternal
    LEFT JOIN routines AS p ON p.oid = t.tgfoid
), expected_dependencies(class_oid, object_oid, object_subid, kind) AS (
    SELECT 'pg_catalog.pg_class'::pg_catalog.regclass::pg_catalog.oid, s.table_oid, c.attnum::pg_catalog.int4, 'a'
    FROM subject AS s CROSS JOIN columns AS c WHERE :runtime_grants_applied
    UNION ALL
    SELECT 'pg_catalog.pg_policy'::pg_catalog.regclass::pg_catalog.oid, p.oid, 0, 'r' FROM policies AS p
    UNION ALL
    SELECT 'pg_catalog.pg_proc'::pg_catalog.regclass::pg_catalog.oid, p.oid, 0, 'o' FROM routines AS p
), actual_dependencies AS (
    SELECT d.classid, d.objid, d.objsubid, d.deptype::pg_catalog.text
    FROM subject AS s
    JOIN pg_catalog.pg_shdepend AS d ON d.dbid = s.database_oid
      AND d.refclassid = 'pg_catalog.pg_authid'::pg_catalog.regclass AND d.refobjid = s.owner_oid
    WHERE (d.classid = 'pg_catalog.pg_class'::pg_catalog.regclass AND d.objid = s.table_oid)
       OR (d.classid = 'pg_catalog.pg_policy'::pg_catalog.regclass AND d.objid IN (SELECT oid FROM policies))
       OR (d.classid = 'pg_catalog.pg_proc'::pg_catalog.regclass AND d.objid IN (SELECT oid FROM routines))
)
SELECT s.namespace_oid, s.table_oid, s.rowtype_oid, s.bootstrap_oid, s.owner_oid,
       (SELECT p.oid FROM policies AS p WHERE p.exact IS TRUE),
       (SELECT t.oid FROM triggers AS t WHERE t.exact IS TRUE),
       (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
           c.name, c.kind, c.oid::pg_catalog.int8, c.keys, c.index_oid::pg_catalog.int8, c.parent
       ) ORDER BY c.name COLLATE pg_catalog."C") FROM constraints AS c),
       (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
           i.name, i.oid::pg_catalog.int8, i.keys
       ) ORDER BY i.name COLLATE pg_catalog."C") FROM local_indexes AS i),
       (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
           p.name, p.oid::pg_catalog.int8, p.body_sha256, p.argument_types::pg_catalog.int8[],
           p.prorettype::pg_catalog.int8
       ) ORDER BY p.name COLLATE pg_catalog."C") FROM routines AS p),
       (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
           d.class_oid::pg_catalog.int8, d.object_oid::pg_catalog.int8, d.object_subid, d.kind
       )) FROM expected_dependencies AS d)
FROM subject AS s
WHERE ARRAY(
    SELECT CASE WHEN g.grantor = s.bootstrap_oid AND NOT g.is_grantable THEN
           CASE WHEN g.grantee = s.bootstrap_oid THEN 'owner:' || g.privilege_type
                WHEN g.grantee = s.audit_oid THEN 'audit:' || g.privilege_type END END AS acl
    FROM pg_catalog.aclexplode(s.relacl) AS g ORDER BY acl
) = ARRAY['audit:SELECT', 'owner:DELETE', 'owner:INSERT', 'owner:REFERENCES', 'owner:SELECT',
          'owner:TRIGGER', 'owner:TRUNCATE', 'owner:UPDATE']
  AND (SELECT count(*) = {len(_COLUMNS)} AND bool_and(exact IS TRUE) FROM columns)
  AND (SELECT count(*) = 16 AND bool_and(exact IS TRUE) FROM constraints)
  AND (SELECT count(*) = 4 AND bool_and(exact IS TRUE) FROM local_indexes)
  AND (SELECT count(*) = {len(_ROUTINES)} AND bool_and(exact IS TRUE) FROM routines)
  AND (SELECT count(*) = 1 AND bool_and(exact IS TRUE) FROM policies)
  AND (SELECT count(*) = 1 AND bool_and(exact IS TRUE) FROM triggers)
  AND NOT EXISTS (SELECT * FROM expected_dependencies EXCEPT ALL SELECT * FROM actual_dependencies)
  AND NOT EXISTS (SELECT * FROM actual_dependencies EXCEPT ALL SELECT * FROM expected_dependencies)
""")


def read_f0_outcome_catalog(
    connection: Connection, owner_oid: int, *, runtime_grants_applied: bool,
) -> F0OutcomeCatalog:
    """在同一目录截面核对并读取 Q01/O01 对象身份及角色依赖。

    Args:
        connection: 持有 B5 根迁移锁、已完成 U5 的引导连接。
        owner_oid: 该事务实际创建的 function owner OID。
        runtime_grants_applied: 是否核对 U7 的最终运行权限。

    Returns:
        已核实的不可变对象身份及 U5 的 4 条或 U7 后的 23 条目录依赖。

    Raises:
        PlatformMigrationAdmissionError: 目录、定义、ACL 或依赖集漂移。
        DBAPIError: PostgreSQL 读取失败，由调用方回滚根事务。
    """
    if not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError(_CONFLICT)
    # 约束表达式反解析固定于 PostgreSQL 内建命名空间，随后恢复调用方事务的路径。
    search_path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    row = connection.execute(
        _CATALOG, {
            "owner_oid": owner_oid, "policy_expression": _POLICY_EXPRESSION,
            "runtime_grants_applied": runtime_grants_applied, "checks": _CHECK_DEFINITIONS,
        },
    ).one_or_none()
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    if row is None:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    (
        namespace_oid, relation_oid, rowtype_oid, bootstrap_oid, function_owner_oid, policy_oid, guard_trigger_oid,
        constraints, indexes, routines, raw_dependencies,
    ) = row
    dependencies = frozenset(
        (class_oid, object_oid, subid, kind) for class_oid, object_oid, subid, kind in raw_dependencies
    )
    expected_count = len(_ROUTINES) + 1 + (len(_COLUMNS) if runtime_grants_applied else 0)
    if len(dependencies) != expected_count:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return F0OutcomeCatalog(
        namespace_oid, relation_oid, rowtype_oid, bootstrap_oid, function_owner_oid, policy_oid, guard_trigger_oid,
        tuple(
            F0OutcomeConstraint(name, kind, oid, tuple(keys), index_oid, _foreign_key_parent(parent))
            for name, kind, oid, keys, index_oid, parent in constraints
        ),
        tuple(F0OutcomeIndex(name, oid, tuple(keys)) for name, oid, keys in indexes),
        tuple(
            F0OutcomeRoutine(name, oid, body_sha256, tuple(argument_types), return_type_oid)
            for name, oid, body_sha256, argument_types, return_type_oid in routines
        ),
        dependencies,
        runtime_grants_applied,
    )


def _foreign_key_parent(
    value: tuple[int, int, int, int, list[int], list[int]] | None,
) -> F0OutcomeForeignKeyParent | None:
    """把原生查询的父键投影转成不可变身份；非外键传入并返回空。"""
    if value is None:
        return None
    relation_oid, rowtype_oid, constraint_oid, index_oid, keys, trigger_oids = value
    return F0OutcomeForeignKeyParent(relation_oid, rowtype_oid, constraint_oid, index_oid, tuple(keys), tuple(trigger_oids))


def read_f0_outcome_role_dependencies(
    connection: Connection, owner_oid: int, *, runtime_grants_applied: bool,
) -> set[F0OutcomeRoleDependency]:
    """沿用已核实目录的可变角色依赖集合；漂移时拒绝。"""
    return set(read_f0_outcome_catalog(
        connection, owner_oid, runtime_grants_applied=runtime_grants_applied,
    ).role_dependencies)
