"""固定行声明与同型操作检查；目录权威来自同根可信前驱，不执行 SQL。

这里的同型操作只检查类型形状，不能替代 RHS 表达式绑定、源覆盖或完整 PL 返回证明。
一般 PL 赋值转换、独立 CREATE TYPE 来源尚无完整公共证据，保持拒绝。
"""

from dataclasses import dataclass
import json

from utils.q60_body_contract import BodyInput, TrustedObject, TrustedPredecessors, TypeIdentity
from utils.q60_pg16_ast import array, record
from utils.q60_body_pg_analysis import PGConnection, _identity
from utils.q60_pl_ast import DeclarationType, bind_declaration
from utils.q60_pl_tupledesc import DeclarationCatalog, RecordDescription, TupleDescription
from utils.q60_provenance_registry import ProvenanceRegistry

_RELATION = 1259
_CONVERSION = "Q60_PL_ROW_CONVERSION_EVIDENCE_REQUIRED"


@dataclass(frozen=True)
class RowBindingContext:
    """原函数、图消费者和只读可信能力；冻结请求本身不能充当前驱权威。"""

    body: BodyInput
    consumer: str
    trusted: TrustedPredecessors
    connection: PGConnection | None = None


def _relation_image(descriptor: TupleDescription, registered: TrustedObject) -> None:
    """参数为行描述和可信目录影像；返回无；地址/行型/完整列描述不等抛 ValueError。"""
    parent = descriptor.predecessor
    image = record(json.loads(registered.image))
    if (registered.address != (parent.class_oid, parent.object_oid, parent.sub_id)
            or registered.signature != parent.identity or parent.class_oid != _RELATION
            or parent.sub_id != 0 or descriptor.row_type.sql_name != registered.signature
            or int(str(image["reltype"])) != descriptor.row_type.oid
            or descriptor.row_type.typmod != -1 or descriptor.row_type.collation_oid != 0):
        raise ValueError("Q60_PL_ROW_CATALOG_IDENTITY_MISMATCH")
    # I1 登记将关系完整属性放在依赖后像的末行；逐物理槽比对，不接受调用者自签 TupleDesc。
    related = array(json.loads(registered.dependencies.rsplit("\n", 1)[-1]))
    attributes = tuple(record(value) for value in array(related[0])
                       if int(str(record(value)["attnum"])) > 0)
    actual = tuple((int(str(a["attnum"])), str(a["attname"]), int(str(a["atttypid"])),
                    int(str(a["atttypmod"])), int(str(a["attcollation"])),
                    a["attisdropped"] is True, a["attnotnull"] is True) for a in attributes)
    expected = tuple((c.attnum, c.name, c.type.oid, c.type.typmod, c.type.collation_oid,
                      c.dropped, c.not_null) for c in descriptor.columns)
    if actual != expected:
        raise ValueError("Q60_PL_ROW_CATALOG_COLUMNS_MISMATCH")


def authenticate_row(context: RowBindingContext, descriptor: TupleDescription) -> None:
    """参数为冻结上下文和目录描述；返回无；自签能力、未完成前驱或任何目录漂移抛 ValueError。"""
    context.body.validate()
    descriptor.validate(context.body.predecessors, context.body.environment.predecessor_sha256)
    if type(context.trusted) is not ProvenanceRegistry or not context.consumer:
        raise ValueError("Q60_PL_ROW_EXECUTOR_CAPABILITY_REQUIRED")
    if context.connection is None:
        raise ValueError("Q60_PL_ROW_PHYSICAL_CONNECTION_REQUIRED")
    context.trusted.assert_connection(context.connection)
    environment = context.body.environment
    if _identity(context.connection) != (environment.backend_pid, environment.transaction_id):
        raise ValueError("Q60_PL_ROW_BODY_ROOT_MISMATCH")
    parent = descriptor.predecessor
    registered = context.trusted.authenticate(context.consumer, (parent.class_oid, parent.object_oid, parent.sub_id))
    _relation_image(descriptor, registered)


def bind_fixed_declaration(context: RowBindingContext, catalog: DeclarationCatalog,
                           type_source: str, *, row: bool,
                           type_parent: TupleDescription | None = None,
                           type_field: str | None = None) -> DeclarationType:
    """参数为上下文、目录、原类型、行标志及%TYPE原列；返回绑定；缺可信来源或列型不符抛 ValueError。

    %TYPE 只继承类型，不带列默认值和 NOT NULL。标量声明当前仅支持已认证关系列来源。
    """
    context.body.validate()
    if row:
        binding = bind_declaration(type_source, catalog, context.body.predecessors,
                                   context.body.environment.predecessor_sha256, row=True)
        if binding.row is None:
            raise ValueError("Q60_PL_ROW_FIXED_DECLARATION_SOURCE_REQUIRED")
        authenticate_row(context, binding.row)
        canonical = binding.row.row_type.sql_name.casefold()
        if type_source.strip().casefold() not in (canonical, canonical + "%rowtype"):
            raise ValueError("Q60_PL_ROW_DECLARATION_SOURCE_MISMATCH")
        return binding
    if (type_parent is None or type_field is None
            or not type_source.strip().casefold().endswith("%type")):
        raise ValueError("Q60_PL_ROW_FIXED_DECLARATION_SOURCE_REQUIRED")
    scalar = catalog.resolve_type(type_source)
    scalar.validate(context.body.predecessors, context.body.environment.predecessor_sha256)
    authenticate_row(context, type_parent)
    column = type_parent.field(type_field)
    if (scalar.type != column.type or scalar.predecessor != type_parent.predecessor
            or type_source.strip().casefold() !=
            (type_parent.row_type.sql_name + "." + type_field + "%TYPE").casefold()):
        raise ValueError("Q60_PL_ROW_PERCENT_TYPE_SOURCE_MISMATCH")
    return DeclarationType(scalar.type, None, False)


def check_field_assignment(target: RecordDescription, field: str,
                           source_type: TypeIdentity) -> TypeIdentity:
    """参数为已有行描述、精确字段和已分析源类型；返回同型目标；未知字段或需转换抛 ValueError。

    返回只说明同型形状，域约束、typmod、I/O fallback 和运行值仍由表达式能力层证明。
    """
    column = target.field(field)
    if column.type != source_type:
        raise ValueError(_CONVERSION)
    return column.type


def check_whole_assignment(target: TupleDescription, source: RecordDescription) -> RecordDescription:
    """参数为固定目标及来源行状态；返回保留typed-null的同型状态；未赋形或异型需转换抛 ValueError。"""
    if source.descriptor is None:
        raise ValueError("Q60_PL_RECORD_UNSHAPED")
    if target.identity != source.descriptor.identity:
        raise ValueError(_CONVERSION)
    return RecordDescription(target, source.typed_null)


def check_row_return(result_type: TypeIdentity, value: RecordDescription,
                     expected: TupleDescription) -> tuple[TypeIdentity, ...]:
    """参数为ABI结果、行状态和已认证目标；返回物理顺序非删除列型；集合/异型转换由上层拒绝。"""
    if result_type != expected.row_type:
        raise ValueError("Q60_PL_ROW_RETURN_ABI_MISMATCH")
    check_whole_assignment(expected, value)
    return tuple(column.type for column in expected.columns if not column.dropped)
