"""P0 目录行描述契约：只消费已验图内前驱，不查询数据库或传播控制流状态。"""

from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Protocol

from utils.q60_body_contract import ObjectPredecessor, TypeIdentity


@dataclass(frozen=True)
class ColumnDescription:
    """保留物理列次序、删除槽与完整类型身份；删除槽仍参与描述摘要。"""

    attnum: int
    name: str
    type: TypeIdentity
    dropped: bool = False
    not_null: bool = False


@dataclass(frozen=True)
class TupleDescription:
    """固定行的真实目录地址、类型和列；目录指纹由外部同根适配器提供。"""

    predecessor: ObjectPredecessor
    row_type: TypeIdentity
    columns: tuple[ColumnDescription, ...]
    frontier_sha256: str

    def validate(self, predecessors: tuple[ObjectPredecessor, ...], frontier: str) -> None:
        """参数为当前已验前驱与目录前沿；返回无；缺失、未来或漂移描述抛 ValueError。"""
        if (not self.predecessor.installed or not self.predecessor.receipt_sha256
                or self.predecessor not in predecessors or not frontier
                or self.frontier_sha256 != frontier or self.row_type.oid <= 0):
            raise ValueError("Q60_PL_TUPLEDESC_PREDECESSOR_REQUIRED")
        numbers = tuple(column.attnum for column in self.columns)
        names = tuple(column.name for column in self.columns if not column.dropped)
        if (numbers != tuple(sorted(set(numbers))) or any(n <= 0 for n in numbers)
                or len(set(names)) != len(names)
                or any(not c.dropped and (not c.name or c.type.oid <= 0) for c in self.columns)):
            raise ValueError("Q60_PL_TUPLEDESC_COLUMNS_INVALID")

    @property
    def identity(self) -> str:
        """参数无；返回包含来源、物理槽和类型修饰的稳定摘要；无预期异常。"""
        payload = (self.predecessor.class_oid, self.predecessor.object_oid,
            self.predecessor.sub_id, self.predecessor.identity, self.predecessor.receipt_sha256,
            self.frontier_sha256, self.row_type.oid, self.row_type.sql_name,
            self.row_type.typmod, self.row_type.collation_oid,
            tuple((c.attnum, c.name, c.type.oid, c.type.sql_name, c.type.typmod,
                   c.type.collation_oid, c.dropped, c.not_null) for c in self.columns))
        return sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()

    def field(self, name: str) -> ColumnDescription:
        """参数为精确列名；返回非删除列；不存在或删除列抛 ValueError。"""
        for column in self.columns:
            if column.name == name and not column.dropped:
                return column
        raise ValueError("Q60_PL_TUPLEDESC_FIELD_UNKNOWN:" + name)


@dataclass(frozen=True)
class CatalogType:
    """标量/域/数组等声明类型同样需要已验前驱与目录前沿，系统类型由基线 receipt 背书。"""

    type: TypeIdentity
    predecessor: ObjectPredecessor
    frontier_sha256: str

    def validate(self, predecessors: tuple[ObjectPredecessor, ...], frontier: str) -> None:
        """参数为已验前驱与前沿；返回无；未知、图外或漂移类型抛 ValueError。"""
        if (self.type.oid <= 0 or not self.predecessor.installed
                or not self.predecessor.receipt_sha256 or self.predecessor not in predecessors
                or not frontier or self.frontier_sha256 != frontier):
            raise ValueError("Q60_PL_TYPE_PREDECESSOR_REQUIRED")


class DeclarationCatalog(Protocol):
    """同根目录适配器拥有实际访问与前沿核验；P0 不执行 SQL。"""

    def resolve_row(self, type_source: str) -> TupleDescription:
        """参数为原声明类型文本；返回真实行描述；未知类型或前沿漂移抛 ValueError。"""
        ...

    def resolve_type(self, type_source: str) -> CatalogType:
        """参数为原声明类型文本；返回已核验类型；未知或未验前驱抛 ValueError。"""
        ...


@dataclass(frozen=True)
class RecordDescription:
    """RECORD 描述身份；None 是未赋形，typed_null 只允许已知描述。"""

    descriptor: TupleDescription | None
    typed_null: bool = False

    def field(self, name: str) -> ColumnDescription:
        """参数为字段名；返回当前描述的字段；未赋形或描述缺失抛 ValueError。"""
        if self.descriptor is None:
            raise ValueError("Q60_PL_RECORD_UNSHAPED")
        return self.descriptor.field(name)

    def __post_init__(self) -> None:
        """参数由构造器提供；返回无；未知描述冒充有类型 NULL 抛 ValueError。"""
        if self.typed_null and self.descriptor is None:
            raise ValueError("Q60_PL_RECORD_NULL_REQUIRES_DESCRIPTION")


def checked_row(catalog: DeclarationCatalog, type_source: str,
                predecessors: tuple[ObjectPredecessor, ...], frontier: str) -> TupleDescription:
    """参数为目录、原类型、已验前驱与前沿；返回核验行描述；身份不符抛 ValueError。"""
    result = catalog.resolve_row(type_source)
    result.validate(predecessors, frontier)
    return result
