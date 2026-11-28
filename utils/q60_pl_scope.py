"""P0 词法身份与 SQL 值位置映射；不推断 SQL 重载、控制流或 RECORD 数据流。

作用域显式由原文块区间与声明位置构建。原生离线 datum 表丢失块归属，不能据
同名 datum 猜测遮蔽；调用者必须提供经过程解析确认的块与声明，不自动猜测。
"""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from dayu.investment.domain.evidence import JsonValue
from utils.q60_body_contract import FunctionABI, SourceSpan, TypeIdentity
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_pl_ast import ProcedureAST, source_tokens


class ConflictPolicy(str, Enum):
    """冻结的 PL 编译冲突策略，与源码指令合并后使用。"""

    ERROR = "error"
    VARIABLE = "use_variable"
    COLUMN = "use_column"


@dataclass(frozen=True)
class BlockIdentity:
    """原字节块身份；路径区分嵌套与同名标签，不按变量名字建立状态键。"""

    source_sha256: str
    path: tuple[int, ...]
    span: SourceSpan
    label: str | None


@dataclass(frozen=True)
class DeclarationIdentity:
    """声明身份含所属块、原声明位置与参数位置；别名另指向原身份。"""

    block: BlockIdentity
    name: str
    span: SourceSpan
    parameter_number: int | None = None


@dataclass(frozen=True)
class Symbol:
    """标量/整行符号静态身份；字段描述与可写性证明由后续层消费。"""

    identity: DeclarationIdentity
    type: TypeIdentity
    constant: bool = False
    alias_of: DeclarationIdentity | None = None

    @property
    def target(self) -> DeclarationIdentity:
        """参数无；返回参数别名的真实声明身份；无预期异常。"""
        return self.alias_of or self.identity


@dataclass(frozen=True)
class Scope:
    """单个不可变词法帧；参数以函数名作外层隐含标签。"""

    block: BlockIdentity
    symbols: tuple[Symbol, ...]
    parent: 'Scope | None' = None

    def validate(self, ast: ProcedureAST) -> None:
        """参数为原文 AST；返回无；跨源、越界、重复声明或父块不包含抛 ValueError。"""
        self.block.span.extract(ast.source)
        if (self.block.source_sha256 != ast.source_sha256
                or self.block.span.start < ast.body_span.start
                or self.block.span.end > ast.body_span.end):
            raise ValueError("Q60_PL_SCOPE_SOURCE_MISMATCH")
        names = tuple(s.identity.name for s in self.symbols)
        if len(set(names)) != len(names):
            raise ValueError("Q60_PL_SCOPE_DUPLICATE_DECLARATION")
        for symbol in self.symbols:
            identity = symbol.identity
            if (identity.block != self.block or identity.span.start < self.block.span.start
                    or identity.span.end > self.block.span.end or not identity.name):
                raise ValueError("Q60_PL_SCOPE_DECLARATION_MISMATCH")
            identity.span.extract(ast.source)
            if symbol.type.oid <= 0 or (identity.parameter_number is not None and identity.parameter_number <= 0):
                raise ValueError("Q60_PL_SCOPE_TYPE_OR_PARAMETER_INVALID")
            if symbol.alias_of is not None:
                if self.parent is None or not any(
                        visible.target == symbol.alias_of for visible in self.parent.visible_symbols()):
                    raise ValueError("Q60_PL_SCOPE_ALIAS_TARGET_UNKNOWN")
        if self.parent is not None:
            self.parent.validate(ast)
            if (self.block.span.start < self.parent.block.span.start
                    or self.block.span.end > self.parent.block.span.end
                    or self.block.path[:-1] != self.parent.block.path):
                raise ValueError("Q60_PL_SCOPE_PARENT_MISMATCH")

    def visible_symbols(self) -> tuple[Symbol, ...]:
        """参数无；返回所有帧的声明身份，保留遮蔽项供别名身份核验；无预期异常。"""
        return self.symbols + (() if self.parent is None else self.parent.visible_symbols())

    def resolve(self, names: tuple[str, ...]) -> Symbol | None:
        """参数为一段名字或标签限定名字；返回最近可见符号；超出标量域抛 ValueError。"""
        if len(names) not in (1, 2):
            raise ValueError("Q60_PL_SCOPE_FIELD_MAPPING_REQUIRED")
        current: Scope | None = self
        while current is not None:
            if len(names) == 1 or current.block.label == names[0]:
                for symbol in current.symbols:
                    position = symbol.identity.parameter_number
                    if (symbol.identity.name == names[-1]
                            or (position is not None and names[-1] == "$" + str(position))):
                        return symbol
                if len(names) == 2 and current.block.label == names[0]:
                    return None
            current = current.parent
        return None


class ColumnVisibility(Protocol):
    """SQL 目录/查询作用域分析器按原 AST 路径回答列可见性；未知必须抛异常。"""

    def visible(self, names: tuple[str, ...], path: tuple[str, ...]) -> bool:
        """参数为 ColumnRef 名字与路径；返回此位置是否绑定 SQL 列；未知/歧义抛 ValueError。"""
        ...


@dataclass(frozen=True)
class ValueMapping:
    """仅 SQL ColumnRef 数据值位置可映射；源位置相对于独立 SQL 原字节。"""

    path: tuple[str, ...]
    span: SourceSpan
    symbol: Symbol


# 小域支持必须显式列举；范围外交后续 SQL 语句模块，不能默默漏检。
_SQL_NODES = frozenset({"SelectStmt", "ResTarget", "ColumnRef", "String", "Integer",
    "Float", "Boolean", "A_Const", "A_Expr", "BoolExpr", "TypeCast", "TypeName",
    "FuncCall", "NamedArgExpr", "ParamRef", "RangeVar", "Alias", "SortBy", "NullTest",
    "BooleanTest", "CaseExpr", "CaseWhen", "CoalesceExpr", "MinMaxExpr", "A_ArrayExpr",
    "RowExpr", "SQLValueFunction"})


def effective_policy(ast: ProcedureAST, configured: ConflictPolicy) -> ConflictPolicy:
    """参数为 AST 与宿主编译策略；返回源码指令覆盖后的策略；未知或重复指令抛 ValueError。"""
    tokens = ast.tokens
    directives: list[ConflictPolicy] = []
    for index, token in enumerate(tokens):
        if token.text == "#":
            if index + 2 >= len(tokens) or tokens[index + 1].text.lower() != "variable_conflict":
                raise ValueError("Q60_PL_COMPILE_DIRECTIVE_UNSUPPORTED")
            directives.append(ConflictPolicy(tokens[index + 2].text.lower()))
    if len(directives) > 1:
        raise ValueError("Q60_PL_COMPILE_DIRECTIVE_DUPLICATE")
    return directives[0] if directives else configured


def parameter_scope(ast: ProcedureAST, abi: FunctionABI) -> Scope:
    """参数为原 AST 与已核 ABI；返回隐含函数标签参数帧；ABI 名字/数量不完整抛 ValueError。

    参数源声明不在正文内，身份采用正文入口锚并显式带 parameter_number，不冒充局部声明 span。
    """
    if len(abi.parameter_names) != len(abi.parameter_types) or not abi.name:
        raise ValueError("Q60_PL_PARAMETER_ABI_INVALID")
    block = BlockIdentity(ast.source_sha256, (), ast.body_span, abi.name)
    anchor = SourceSpan(ast.body_span.start, ast.body_span.start + 1)
    symbols = tuple(Symbol(DeclarationIdentity(block, name or "$" + str(index), anchor, index), type_id)
                    for index, (name, type_id) in enumerate(
                        zip(abi.parameter_names, abi.parameter_types, strict=True), 1))
    scope = Scope(block, symbols)
    scope.validate(ast)
    return scope


def _references(value: JsonValue, path: tuple[str, ...]) -> tuple[tuple[tuple[str, ...], dict[str, JsonValue]], ...]:
    """参数为 SQL raw AST 与路径；返回全部 ColumnRef；未知节点抛 ValueError。"""
    result: list[tuple[tuple[str, ...], dict[str, JsonValue]]] = []
    if isinstance(value, list):
        for index, child in enumerate(value):
            result.extend(_references(child, (*path, str(index))))
    elif isinstance(value, dict):
        for key, child in value.items():
            if key[:1].isupper() and key not in _SQL_NODES:
                raise ValueError("Q60_PL_SQL_NODE_UNSUPPORTED:" + key)
            child_path = (*path, key)
            if key == "ParamRef":
                raise ValueError("Q60_PL_SQL_POSITIONAL_MAPPING_REQUIRED")
            if key == "ColumnRef":
                result.append((child_path, record(child)))
            else:
                result.extend(_references(child, child_path))
    return tuple(result)


def map_sql_values(sql: bytes, scope: Scope, policy: ConflictPolicy,
                   columns: ColumnVisibility) -> tuple[ValueMapping, ...]:
    """参数为独立 SQL 原字节、作用域、冻结策略与列可见性；返回 PL 数据值映射；歧义/未知抛 ValueError。

    不替换关系名、目标列、函数名或类型名；不生成 SQL，不分配新参数编号，不执行 SQL。
    此接口只接受标量名/标签限定名，RECORD 字段及星号留待描述证明，不能猜成 SQL 列。
    """
    tree = parse_statement(sql)
    mappings: list[ValueMapping] = []
    for path, reference in _references(tree, ()):
        names: list[str] = []
        for field in array(reference["fields"]):
            item = record(field)
            if "String" not in item:
                raise ValueError("Q60_PL_SQL_STAR_MAPPING_REQUIRED")
            name = record(item["String"])["sval"]
            if not isinstance(name, str):
                raise ValueError("Q60_PL_SQL_NAME_REQUIRED")
            names.append(name)
        if len(names) == 2 and scope.resolve((names[0],)) is not None:
            raise ValueError("Q60_PL_SCOPE_FIELD_MAPPING_REQUIRED")
        symbol = scope.resolve(tuple(names))
        column = columns.visible(tuple(names), path)
        if symbol is not None and column and policy == ConflictPolicy.ERROR:
            raise ValueError("Q60_PL_VARIABLE_COLUMN_AMBIGUOUS")
        if symbol is None:
            if not column:
                raise ValueError("Q60_PL_SQL_REFERENCE_UNBOUND")
            continue
        if column and policy == ConflictPolicy.COLUMN:
            continue
        location = reference["location"]
        if not isinstance(location, int) or location < 0:
            raise ValueError("Q60_PL_SQL_LOCATION_REQUIRED")
        tokens = source_tokens(sql, SourceSpan(location, len(sql)))
        count = len(names) * 2 - 1
        if len(tokens) < count:
            raise ValueError("Q60_PL_SQL_LOCATION_TRUNCATED")
        mappings.append(ValueMapping(path, SourceSpan(location, tokens[count - 1].span.end), symbol))
    return tuple(mappings)
