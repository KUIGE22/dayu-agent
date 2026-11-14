"""核对原 0008 平台函数及显式触发器的目录身份。"""

from dataclasses import dataclass

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import (
    F0BaselineGrant,
    F0BaselineSchemaACL,
    _raw_acl,
)
from dayu.investment.storage.migrations._f0_baseline_routine_expected import (
    _EXPECTED_ROUTINES,
    _EXPECTED_TRIGGERS,
)

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_OID_MAX = 2**32 - 1
_ROUTINES = {(name, args): (language, body, result, strict, volatility, parallel)
             for name, args, language, body, result, strict, volatility, parallel in _EXPECTED_ROUTINES}
_TRIGGERS: dict[str, dict[str, tuple[str, int]]] = {}
for _table, _name, _routine, _event in _EXPECTED_TRIGGERS:
    _TRIGGERS.setdefault(_table, {})[_name] = (_routine, _event)

ROUTINES_SQL = """
COALESCE((
    SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
        p.oid::bigint, p.proname::text, pg_catalog.oidvectortypes(p.proargtypes), l.lanname::text,
        pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
        pg_catalog.format_type(p.prorettype, NULL), p.proisstrict,
        p.provolatile::text, p.proparallel::text,
        p.proowner = n.nspowner AND p.proowner = bootstrap.oid
        AND p.prokind = 'f' AND NOT (p.prosecdef OR p.proleakproof OR p.proretset)
        AND p.proconfig IS NULL AND p.probin IS NULL AND p.prosqlbody IS NULL
        AND p.pronargdefaults = 0 AND p.proargdefaults IS NULL
        AND p.provariadic = 0::oid AND p.prosupport = 0::oid
        AND p.proallargtypes IS NULL AND p.proargmodes IS NULL AND p.protrftypes IS NULL
        AND p.procost = 100 AND p.prorows = 0
        AND CASE WHEN p.pronargs = 0 THEN p.proargnames IS NULL
                 ELSE p.pronargs = 1 AND p.proargnames = ARRAY['v'] END,
        p.proowner::bigint, p.proacl::pg_catalog.text,
        COALESCE((
            SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                g.grantor::bigint, g.grantee::bigint, g.privilege_type, g.is_grantable
            ) ORDER BY g.grantee)
            FROM pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) AS g
        ), '[]'::jsonb)
    ) ORDER BY p.proname COLLATE pg_catalog."C", p.proargtypes)
    FROM pg_catalog.pg_proc AS p
    JOIN pg_catalog.pg_language AS l ON l.oid = p.prolang
    WHERE p.pronamespace = n.oid
), '[]'::jsonb)
"""

TRIGGERS_SQL = """
COALESCE((
    SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
        t.oid::bigint, t.tgname::text, t.tgfoid::bigint, p.proname::text, t.tgtype,
        p.pronamespace = c.relnamespace AND p.pronargs = 0
        AND t.tgenabled = 'O' AND NOT (t.tgdeferrable OR t.tginitdeferred)
        AND t.tgconstraint = 0::oid AND t.tgconstrrelid = 0::oid
        AND t.tgconstrindid = 0::oid AND t.tgparentid = 0::oid
        AND t.tgnargs = 0 AND t.tgargs = pg_catalog.decode('', 'hex')
        AND t.tgattr::text = '' AND t.tgqual IS NULL
        AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
    ) ORDER BY t.tgname COLLATE pg_catalog."C")
    FROM pg_catalog.pg_trigger AS t
    JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
    WHERE t.tgrelid = c.oid AND NOT t.tgisinternal
), '[]'::jsonb)
"""


@dataclass(frozen=True, slots=True)
class F0BaselineRoutine:
    """已核函数身份及同一快照中的原 ACL 与有效执行授权。"""

    oid: int
    name: str
    arguments: str
    body_sha256: str
    default_acl: bool
    execute_grantees: tuple[str, ...]
    owner_oid: int
    raw_acl: str | None
    effective_grants: tuple[F0BaselineGrant, ...]


@dataclass(frozen=True, slots=True)
class F0BaselineTrigger:
    """已核显式触发器的 OID 及其实际执行函数。"""

    oid: int
    name: str
    routine_oid: int
    routine_name: str
    event_mask: int


def _execute_grants(
    raw: JsonValue, owner: int, expected: tuple[int, ...],
) -> tuple[F0BaselineGrant, ...]:
    """核对同一快照观察的执行授权。仅在预期包含 PUBLIC 时接受 OID 0。"""
    if not isinstance(raw, list) or len(raw) != len(expected):
        raise PlatformMigrationAdmissionError(_DRIFT)
    grants: list[F0BaselineGrant] = []
    for row, expected_grantee in zip(raw, sorted(expected), strict=True):
        if not isinstance(row, list) or len(row) != 4:
            raise PlatformMigrationAdmissionError(_DRIFT)
        grantor, grantee, privilege, grantable = row
        if (
            type(grantor) is not int or grantor != owner
            or type(grantee) is not int or grantee != expected_grantee
            or privilege != "EXECUTE" or grantable is not False
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        grants.append(F0BaselineGrant(grantor, grantee, "EXECUTE", grantable))
    return tuple(grants)


def read_f0_baseline_routines(raw: JsonValue, schema_acl: F0BaselineSchemaACL) -> tuple[F0BaselineRoutine, ...]:
    """核对当前目录投影的平台函数及同快照角色身份。定义或授权漂移时拒绝。"""
    if not isinstance(raw, list) or len(raw) != len(_ROUTINES):
        raise PlatformMigrationAdmissionError(_DRIFT)
    actual: dict[tuple[str, str], F0BaselineRoutine] = {}
    for row in raw:
        if not isinstance(row, list) or len(row) != 13:
            raise PlatformMigrationAdmissionError(_DRIFT)
        oid, name, args, language, digest, result, strict, volatility, parallel, exact, owner, raw_acl, grants = row
        if (
            type(oid) is not int or not 0 < oid <= _OID_MAX
            or type(owner) is not int or owner != schema_acl.owner_oid
            or type(name) is not str or type(args) is not str or type(digest) is not str
            or type(strict) is not bool or exact is not True or (name, args) in actual
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if _ROUTINES.get((name, args)) != (language, digest, result, strict, volatility, parallel):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if args:
            expected_grants = ("app", "owner")
            expected_grantees = (schema_acl.app_oid, owner)
        elif name in {"guard_evidence_append_only", "evidence_link_digest_insert",
                      "guard_job_runs_request_identity_immutable"}:
            expected_grants = ("owner",)
            expected_grantees = (owner,)
        else:
            expected_grants = ("owner", "public")
            expected_grantees = (owner, 0)
        uses_default = expected_grants == ("owner", "public")
        if (raw_acl is None) is not uses_default:
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual[name, args] = F0BaselineRoutine(
            oid, name, args, digest, uses_default, expected_grants, owner,
            None if raw_acl is None else _raw_acl(raw_acl), _execute_grants(grants, owner, expected_grantees),
        )
    return tuple(actual[key] for key in sorted(actual))


def read_f0_baseline_triggers(table: str, raw: JsonValue) -> tuple[F0BaselineTrigger, ...]:
    """核对 table 的显式触发器投影 raw。返回实际身份，定义或集合漂移时拒绝。"""
    expected = _TRIGGERS.get(table, {})
    if not isinstance(raw, list) or len(raw) != len(expected):
        raise PlatformMigrationAdmissionError(_DRIFT)
    triggers: list[F0BaselineTrigger] = []
    for name, row in zip(sorted(expected), raw, strict=True):
        if not isinstance(row, list) or len(row) != 6:
            raise PlatformMigrationAdmissionError(_DRIFT)
        oid, actual_name, routine_oid, routine_name, mask, exact = row
        if (
            type(oid) is not int or not 0 < oid <= _OID_MAX or actual_name != name
            or type(routine_oid) is not int or not 0 < routine_oid <= _OID_MAX
            or type(routine_name) is not str or type(mask) is not int
            or (routine_name, mask) != expected[name] or exact is not True
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        triggers.append(F0BaselineTrigger(oid, name, routine_oid, routine_name, mask))
    return tuple(triggers)
