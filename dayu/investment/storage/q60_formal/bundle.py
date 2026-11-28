"""Q60 原文包的离线发布候选契约；覆盖映射不授予安装或目录验收权威。"""

from dataclasses import asdict, dataclass
from enum import Enum
from hashlib import sha256
import json

from dayu.investment.domain.evidence import JsonValue


class Disposition(str, Enum):
    """来源成员的互斥处置；execute 也仅表示候选字节归属。"""

    EXECUTE = "execute"
    EXTERNAL = "external_verified"
    BASELINE = "baseline_provided"
    UNSELECTED = "unselected_implementation"
    EXCLUDED = "diagnostic_excluded"
    BLOCKED = "blocking_unresolved"
    ASSERTION = "assertion"


@dataclass(frozen=True, slots=True)
class AssetPin:
    """完整来源的路径、字节长度和摘要；路径属于来源命名空间。"""

    path: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class ByteRange:
    """UTF-8 半开字节区间及其原文摘要，不能用字符下标替代。"""

    source: str
    start: int
    end: int
    sha256: str

    def __post_init__(self) -> None:
        """参数为构造字段；返回无；空路径、坏区间或非规范摘要抛 ValueError。"""
        if (not self.source or type(self.start) is not int or type(self.end) is not int
                or not 0 <= self.start < self.end or len(self.sha256) != sha256().digest_size * 2
                or any(char not in "0123456789abcdef" for char in self.sha256)):
            raise ValueError("Q60_BUNDLE_RANGE_INVALID")


@dataclass(frozen=True, slots=True)
class Blocker:
    """逐项未决事实；scope 为旧成员、块或发布契约的精确身份。"""

    scope: str
    code: str
    detail: str


@dataclass(frozen=True, slots=True)
class ObjectCandidate:
    """来源声明的对象候选及 owner/ACL 原动作；不是封存的目录期望。"""

    kind: str
    identity: str
    declaration_members: tuple[str, ...]
    owner_sources: tuple[str, ...]
    acl_sources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MemberMapping:
    """旧来源成员到唯一候选块及动作的逐 ID 映射。"""

    member_id: str
    block_id: str
    disposition: Disposition
    selector: ByteRange | None
    action_ordinals: tuple[int, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class UnitMapping:
    """旧执行单元的全部成员；递归单元保留同一块。"""

    unit_id: str
    members: tuple[MemberMapping, ...]


@dataclass(frozen=True, slots=True)
class CoverageRange:
    """原文件全区间覆盖账；未选字节也必须有理由和审批状态。"""

    selector: ByteRange
    members: tuple[str, ...]
    disposition: Disposition
    reason: str


@dataclass(frozen=True, slots=True)
class OriginalBlock:
    """固定 selector 组的原文候选块；多段按原次序连接，绝不改写正文。"""

    block_id: str
    selector_groups: tuple[str, ...]
    selectors: tuple[ByteRange, ...]
    sql: str
    sql_sha256: str
    candidates: tuple[ObjectCandidate, ...]
    excluded_members: tuple[str, ...]
    blockers: tuple[Blocker, ...]


@dataclass(frozen=True, slots=True)
class EdgeMapping:
    """逐条历史 requires 在块商图中的位置；不证明正文语义或新发布顺序。"""

    consumer: str
    provider: str
    consumer_block: str
    provider_block: str
    internal: bool


@dataclass(frozen=True, slots=True)
class BoundaryEvidence:
    """E、选版、控制差集及生成核验的分离证据账。"""

    external: tuple[dict[str, JsonValue], ...]
    selections: tuple[dict[str, JsonValue], ...]
    controls: tuple[dict[str, JsonValue], ...]
    generated: dict[str, JsonValue]
    inactive_assets: tuple[dict[str, JsonValue], ...]


@dataclass(frozen=True, slots=True)
class BundleManifest:
    """新策略唯一离线发布候选；许可常量固定为 false，不消费旧执行门禁。"""

    format: str
    inputs: tuple[AssetPin, ...]
    assets: tuple[AssetPin, ...]
    blocks: tuple[OriginalBlock, ...]
    unit_map: tuple[UnitMapping, ...]
    coverage: tuple[CoverageRange, ...]
    edges: tuple[EdgeMapping, ...]
    boundaries: BoundaryEvidence
    blockers: tuple[Blocker, ...]
    trust_assumptions: tuple[str, ...] = (
        "固定原文字节与 SHA 是真实来源；同 PG 版本原迁移测试覆盖依据尚须独立封存。",
        "原迁移锁与单根事务提供原子性；后置全目录差量覆盖装错、装漏与篡改。",
        "原文路径信任弱于逐函数语义证明；目录依赖不证明 PL 延迟绑定和动态调用的全部语义。",
    )
    installable: bool = False
    live_acl_verified: bool = False

    def to_bytes(self) -> bytes:
        """参数无；返回固定编码且带换行的发布 JSON；许可越界或非法 JSON 值抛 ValueError。"""
        if self.installable is not False or self.live_acl_verified is not False:
            raise ValueError("Q60_BUNDLE_OFFLINE_PERMISSION_INVALID")
        block_ids = {block.block_id for block in self.blocks}
        unit_ids = {unit.unit_id for unit in self.unit_map}
        members = [member for unit in self.unit_map for member in unit.members]
        if (len(block_ids) != len(self.blocks) or len(unit_ids) != len(self.unit_map)
                or len({member.member_id for member in members}) != len(members)
                or any(member.block_id not in block_ids for member in members)):
            raise ValueError("Q60_BUNDLE_MANIFEST_MAPPING_INVALID")
        assignments = {member.member_id: member.block_id for member in members}
        for block in self.blocks:
            if sha256(block.sql.encode("utf-8")).hexdigest() != block.sql_sha256:
                raise ValueError("Q60_BUNDLE_MANIFEST_SQL_DRIFT")
            if (not block.selector_groups or len(set(block.selector_groups)) != len(block.selector_groups)
                    or any(assignments.get(name) != block.block_id for name in block.selector_groups)
                    or {member.member_id for member in members if member.block_id == block.block_id}
                    != set(block.selector_groups)):
                raise ValueError("Q60_BUNDLE_MANIFEST_MAPPING_INVALID")
        return (json.dumps(asdict(self), ensure_ascii=True, sort_keys=True,
                           indent=2, allow_nan=False) + "\n").encode("utf-8")
