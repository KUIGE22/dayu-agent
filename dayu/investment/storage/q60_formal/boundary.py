"""Q60 S4 边界证据契约：逐项缺证拒绝、guard 邻接与 DCL 时点全集验收。

这里只验收显式提交的证据，不执行 SQL 资产、不授予安装许可。
"""

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import re

from sqlalchemy import Connection

from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock


class Category(str, Enum):
    """六类原始义务；类别之间允许原 ID 重叠。"""

    GENERATED = "生成物"
    CONTROL = "控制"
    CONFLICT = "冲突选版"
    EXTENSION = "扩展"
    DCL = "原DCL"
    DEPENDENCY = "依赖"


class Status(str, Enum):
    """可解除仅指本条证据闭合，不代表整个安装已获许可。"""

    RELEASE = "可解除"
    EXTERNAL = "需外部交付"
    SIGNOFF = "待签发"


COMMON_CHECKS = frozenset((
    "source", "admission", "positive", "adversarial", "root_rollback",
    "writer_unchanged", "protected_zero_write", "owner_acl",
))
CATEGORY_CHECKS: dict[Category, frozenset[str]] = {
    Category.GENERATED: frozenset(("independent_sql_review", "spec_bundle_actions", "encoding")),
    Category.CONTROL: frozenset(("exact_catalog_delta", "callee_closure")),
    Category.CONFLICT: frozenset(("version_selection", "consumer_closure", "guard_chain")),
    Category.EXTENSION: frozenset(("deployment_receipt", "extension_binding", "p1_closure")),
    Category.DCL: frozenset(("creation_order", "execution_population", "final_population", "effective_acl")),
    Category.DEPENDENCY: frozenset(("provider_identity", "consumer_binding", "finite_scope")),
}
GUARD_CHAIN = (
    "a083:s0012", "a086:s0032", "a086:s0033", "a097:s0030",
    "a097:s0031", "a113:s0030", "a113:s0031",
)
GUARD_PAIRS = tuple(zip(GUARD_CHAIN[1::2], GUARD_CHAIN[2::2]))
_SHA = re.compile(r"[0-9a-f]{64}")
_ROUTINE_QUERY = """
SELECT p.oid::bigint,
       pg_catalog.format('%%I.%%I(%%s)', n.nspname, p.proname,
                         pg_catalog.pg_get_function_identity_arguments(p.oid)),
       pg_catalog.pg_get_userbyid(p.proowner), p.prokind::text,
       pg_catalog.pg_get_function_result(p.oid), p.prosecdef,
       COALESCE(p.proconfig::text, ''), COALESCE(p.proacl::text, ''),
       CASE WHEN p.prokind='a' THEN
           ((pg_catalog.to_jsonb(p)-'proacl'-'proowner') ||
             pg_catalog.jsonb_build_object('aggregate', pg_catalog.to_jsonb(a)))::text
           ELSE pg_catalog.pg_get_functiondef(p.oid) END
FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
LEFT JOIN pg_catalog.pg_aggregate a ON a.aggfnoid=p.oid
WHERE n.nspname=%s AND p.prokind IN ('f','a','w')
ORDER BY p.oid
"""


def _digest(value: str) -> None:
    """参数为摘要；返回无；非小写 SHA-256 抛 ValueError。"""
    if not _SHA.fullmatch(value):
        raise ValueError("Q60_BOUNDARY_DIGEST")


@dataclass(frozen=True, slots=True)
class Obligation:
    """固定来源的一条义务及未解除处置，不以静态可读代替验收。"""

    identity: str
    category: Category
    source_sha256: str
    ruling: str
    target: str
    required: frozenset[str]
    pending: Status
    blocker: str

    def __post_init__(self) -> None:
        """参数无；返回无；缺身份/依据/必要检查或预置放行抛 ValueError。"""
        _digest(self.source_sha256)
        if (not all((self.identity, self.ruling, self.target, self.blocker))
                or self.pending == Status.RELEASE
                or not COMMON_CHECKS | CATEGORY_CHECKS[self.category] <= self.required):
            raise ValueError("Q60_BOUNDARY_OBLIGATION")


@dataclass(frozen=True, slots=True)
class Evidence:
    """签发证据索引；摘要引用须由调用方保存并独立核实的原始取证内容。"""

    identity: str
    category: Category
    source_sha256: str
    environment_sha256: str
    manifest_sha256: str
    checks: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        """参数无；返回无；非法摘要、重复检查名或空检查抛 ValueError。"""
        for digest in (self.source_sha256, self.environment_sha256, self.manifest_sha256):
            _digest(digest)
        if not self.identity or not self.checks or len(dict(self.checks)) != len(self.checks):
            raise ValueError("Q60_BOUNDARY_EVIDENCE")
        for name, digest in self.checks:
            if not name:
                raise ValueError("Q60_BOUNDARY_CHECK")
            _digest(digest)


def assess(obligation: Obligation, evidence: Evidence | None, *,
           environment_sha256: str, manifest_sha256: str) -> Status:
    """参数为义务、可选签发索引及当前环境/包；返回条目状态；错绑定或多余检查抛 ValueError。

    本函数验证证据索引的完整性；不凭索引真实性签发整包许可。
    """
    _digest(environment_sha256)
    _digest(manifest_sha256)
    if evidence is None:
        return obligation.pending
    if ((evidence.identity, evidence.category, evidence.source_sha256,
         evidence.environment_sha256, evidence.manifest_sha256)
            != (obligation.identity, obligation.category, obligation.source_sha256,
                environment_sha256, manifest_sha256)):
        raise ValueError("Q60_BOUNDARY_BINDING")
    checks = frozenset(dict(evidence.checks))
    if checks - obligation.required:
        raise ValueError("Q60_BOUNDARY_UNKNOWN_CHECK")
    return Status.RELEASE if checks == obligation.required else obligation.pending


@dataclass(frozen=True, slots=True)
class Routine:
    """真实时点完整例程身份、定义、owner/config/raw ACL；OID 不跨实例归一。"""

    oid: int
    signature: str
    owner: str
    kind: str
    result: str
    security_definer: bool
    config: str
    acl: str
    definition_sha256: str


def capture_routines(connection: Connection, witness: MigrationLockWitness, schema: str) -> tuple[Routine, ...]:
    """参数为持原迁移锁连接与 schema；返回实际当时全集；锁失效、空 schema 或异常目录抛异常。"""
    assert_migration_lock(connection, witness)
    if not schema:
        raise ValueError("Q60_BOUNDARY_SCHEMA")
    result: list[Routine] = []
    for row in connection.exec_driver_sql(_ROUTINE_QUERY, (schema,)):
        oid, signature, owner, kind, returns, security, config, acl, definition = tuple(row)
        if (type(oid) is not int or type(security) is not bool
                or not all(isinstance(value, str) for value in (signature, owner, kind, returns, config, acl, definition))):
            raise ValueError("Q60_BOUNDARY_CATALOG_TYPE")
        # 上面验证全部列；分列断言保留静态类型收窄，不吞异常目录。
        assert isinstance(signature, str) and isinstance(owner, str) and isinstance(kind, str)
        assert isinstance(returns, str) and isinstance(config, str) and isinstance(acl, str) and isinstance(definition, str)
        result.append(Routine(oid, signature, owner, kind, returns, security, config, acl,
                              sha256(definition.encode()).hexdigest()))
    return tuple(result)


def verify_population(actual: tuple[Routine, ...], expected: tuple[Routine, ...]) -> None:
    """参数为真实及独立签发时点全集；返回无；空、重复、额外/缺失/重载/owner/ACL 漂移抛 ValueError。"""
    for population in (actual, expected):
        if not population or len({row.oid for row in population}) != len(population) or len(
                {row.signature for row in population}) != len(population):
            raise ValueError("Q60_BOUNDARY_POPULATION_INVALID")
    if sorted(actual, key=lambda row: row.oid) != sorted(expected, key=lambda row: row.oid):
        raise ValueError("Q60_BOUNDARY_POPULATION_DRIFT")


def verify_wildcard_closure(before: tuple[Routine, ...], after: tuple[Routine, ...],
                            final: tuple[Routine, ...], later_revoked: frozenset[str]) -> None:
    """参数为原 DCL 前后及最终全集、后建函数明确 revoke 签名；返回无；丢失/替换/未覆盖抛 ValueError。

    本检查只证明全集覆盖关系；三份完整目录及有效权限仍须各自与签发期望精确比较。
    """
    for population in (before, after, final):
        verify_population(population, population)
    pre = {row.signature: row for row in before}
    post = {row.signature: row for row in after}
    end = {row.signature: row for row in final}
    if pre.keys() != post.keys() or not pre.keys() <= end.keys():
        raise ValueError("Q60_BOUNDARY_WILDCARD_POPULATION")
    for signature, row in pre.items():
        if row.oid != post[signature].oid or row.oid != end[signature].oid:
            raise ValueError("Q60_BOUNDARY_WILDCARD_REPLACEMENT")
    if later_revoked != end.keys() - pre.keys():
        raise ValueError("Q60_BOUNDARY_LATER_REVOKE")


def verify_guard_trace(trace: tuple[str, ...], before_images: tuple[str, ...],
                       after_images: tuple[str, ...]) -> None:
    """参数为完整动作顺序和四版目录指纹；返回无；链缺失/倒序/DO 不紧邻或前后像断链抛 ValueError。

    指纹应涵盖 ABI、正文、owner/config/ACL、触发器及 pairing；内容真实性由目录验收提供。
    """
    if any(trace.count(identity) != 1 for identity in GUARD_CHAIN):
        raise ValueError("Q60_BOUNDARY_GUARD_MEMBERS")
    positions = tuple(trace.index(identity) for identity in GUARD_CHAIN)
    if positions != tuple(sorted(positions)) or any(trace.index(right) != trace.index(left) + 1
                                                   for left, right in GUARD_PAIRS):
        raise ValueError("Q60_BOUNDARY_GUARD_ADJACENCY")
    if len(before_images) != len(GUARD_PAIRS) or len(after_images) != len(GUARD_PAIRS) + 1:
        raise ValueError("Q60_BOUNDARY_GUARD_IMAGES")
    for digest in before_images + after_images:
        _digest(digest)
    if before_images != after_images[:-1]:
        raise ValueError("Q60_BOUNDARY_GUARD_PREIMAGE")


@dataclass(frozen=True, slots=True)
class ExtensionDelivery:
    """部署方签发的扩展完整交付；成员定义及权限摘要对应保存的全量原始目录。"""

    name: str
    version: str
    schema: str
    owner: str
    package_sha256: str
    members: tuple[tuple[str, str], ...]
    acl_sha256: str
    receipt_sha256: str

    def __post_init__(self) -> None:
        """参数无；返回无；字段缺失、空/重复成员或非法摘要抛 ValueError。"""
        if (not all((self.name, self.version, self.schema, self.owner)) or not self.members
                or len(dict(self.members)) != len(self.members)):
            raise ValueError("Q60_BOUNDARY_EXTENSION_DELIVERY")
        for digest in (self.package_sha256, self.acl_sha256, self.receipt_sha256):
            _digest(digest)
        for identity, digest in self.members:
            if not identity:
                raise ValueError("Q60_BOUNDARY_EXTENSION_MEMBER")
            _digest(digest)


def verify_extension_delivery(actual: ExtensionDelivery, expected: ExtensionDelivery) -> None:
    """参数为现场交付与独立签发合同；返回无；名称/版本/schema/owner/成员/ACL/包或回执漂移抛 ValueError。

    现场交付摘要的内容真实性由部署侧取证提供；Q60 不执行 CREATE EXTENSION。
    """
    if actual != expected:
        raise ValueError("Q60_BOUNDARY_EXTENSION_DRIFT")
