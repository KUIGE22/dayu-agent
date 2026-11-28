"""Q60 I0 冻结公共契约：源位置、ABI、前驱、环境及分阶段证据；不授予安装许可。"""

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from typing import Protocol


@dataclass(frozen=True)
class TrustedObject:
    """执行器在真实验后产生的不可变对象版本；不接受报告导入。"""

    address: tuple[int, int, int]
    signature: str
    owner: int
    acl: str
    dependencies: str
    image: str
    source_sha256: str
    creation_step: str
    sequence: int


class TrustedPredecessors(Protocol):
    """正文只读消费能力；实现必须绑定真实执行器的同根状态，字典不构成能力。"""

    def authenticate(self, consumer: str, address: tuple[int, int, int]) -> TrustedObject:
        """参数为消费者步骤和对象地址；返回仍有效的已完成图前驱；失效/缺边/漂移抛 ValueError。"""
        ...


class RejectionCode(str, Enum):
    """沿用现有验后拒绝消息；详细原因独立保留，不改变 SQLSTATE 语义。"""

    CALLSITE = "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED"
    COMPLETE = "Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED"


class EvidenceStage(str, Enum):
    """区分原分析、重写、辅助影子与赋值转换，禁止混称原函数检查后树。"""

    PARSE = "parse"
    REWRITE = "rewrite"
    SHADOW = "shadow"
    ASSIGNMENT = "assignment"


@dataclass(frozen=True)
class SourceSpan:
    """UTF-8 原字节的半开区间；嵌套位置可重叠，覆盖清单必须逐节点对应。"""

    start: int
    end: int

    def extract(self, source: bytes) -> bytes:
        """参数为完整原字节；返回区间字节；空区间或越界抛 ValueError。"""
        if not 0 <= self.start < self.end <= len(source):
            raise ValueError(RejectionCode.COMPLETE.value)
        return source[self.start:self.end]


@dataclass(frozen=True)
class TypeIdentity:
    """目录类型身份；sql_name 为目录限定类型名，typmod/collation 不得丢弃。"""

    oid: int
    sql_name: str
    typmod: int = -1
    collation_oid: int = 0


@dataclass(frozen=True)
class FunctionABI:
    """原函数身份及输入、输出描述；多态、集合和 TABLE 不降格成标量。"""

    schema: str
    name: str
    parameter_names: tuple[str, ...]
    parameter_types: tuple[TypeIdentity, ...]
    result: TypeIdentity
    returns_set: bool = False
    table_columns: tuple[tuple[str, TypeIdentity], ...] = ()
    polymorphic: bool = False


@dataclass(frozen=True)
class ObjectPredecessor:
    """精确对象地址及冻结来源、已完成前驱回执；存在不代表已验证。"""

    class_oid: int
    object_oid: int
    sub_id: int
    identity: str
    receipt_sha256: str
    installed: bool


@dataclass(frozen=True)
class AnalysisEnvironment:
    """原根事务环境；角色、schema 可见性和配置均由调用方冻结并由桥复核。"""

    backend_pid: int
    transaction_id: str
    owner_oid: int
    search_path: str
    row_security: str
    security_definer: bool
    config: tuple[tuple[str, str], ...]
    visible_schema_oids: tuple[int, ...]
    predecessor_sha256: str


@dataclass(frozen=True)
class BodyInput:
    """完整 CREATE 原字节及正文位置；节点清单来自上游 AST，不能以字符串扫描替代。"""

    source: bytes
    source_sha256: str
    body_span: SourceSpan
    abi: FunctionABI
    environment: AnalysisEnvironment
    predecessors: tuple[ObjectPredecessor, ...]
    expected_nodes: tuple[tuple[str, SourceSpan], ...]

    def validate(self) -> None:
        """参数无；返回无；摘要、位置、ABI 或前驱身份残缺抛 ValueError。"""
        if sha256(self.source).hexdigest() != self.source_sha256:
            raise ValueError(RejectionCode.COMPLETE.value)
        self.body_span.extract(self.source).decode("utf-8")
        if len(self.abi.parameter_names) != len(self.abi.parameter_types):
            raise ValueError(RejectionCode.COMPLETE.value)
        if not self.environment.predecessor_sha256 or not self.expected_nodes:
            raise ValueError(RejectionCode.COMPLETE.value)
        for _, span in self.expected_nodes:
            span.extract(self.source)
            if span.start < self.body_span.start or span.end > self.body_span.end:
                raise ValueError(RejectionCode.COMPLETE.value)
        addresses = tuple((p.class_oid, p.object_oid, p.sub_id) for p in self.predecessors)
        if len(set(addresses)) != len(addresses) or any(not p.installed or not p.receipt_sha256 for p in self.predecessors):
            raise ValueError(RejectionCode.CALLSITE.value)


@dataclass(frozen=True)
class NodeCoverage:
    """每个原语法节点的完整阶段位置映射；未覆盖节点保留拒绝原因。"""

    kind: str
    span: SourceSpan
    evidence_paths: tuple[str, ...]
    rejection_reason: str | None


@dataclass(frozen=True)
class TreeEvidence:
    """同后端同根同语句证据；原始完整树与摘要共同保存，assignment 明确为辅助树。"""

    stage: EvidenceStage
    backend_pid: int
    transaction_id: str
    statement_sha256: str
    function_oid: int
    source_sha256: str
    trees: tuple[str, ...]


@dataclass(frozen=True)
class ReturnConversionEvidence:
    """按列记录返回赋值转换；未证类别必须 proved=False 并说明原因。"""

    category: str
    proved: bool
    reason: str
    conversion_oids: tuple[int, ...]
    evidence: tuple[TreeEvidence, ...]


@dataclass(frozen=True)
class BodyAnalysisResult:
    """取证结果与安装验收分离；拒绝固定 0A000，只有完整覆盖才有资格交上层复核。"""

    accepted: bool
    sqlstate: str
    rejection: RejectionCode | None
    reason: str
    coverage: tuple[NodeCoverage, ...]
    evidence: tuple[TreeEvidence, ...]
    returns: ReturnConversionEvidence
