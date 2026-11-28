"""有界 CHECK 规范化分析矩阵：只记录现有比较器结果和反例，不添加 fold，不签发安装或接受回执。"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import getcontext
import re

from dayu.investment.domain.evidence import JsonValue
from utils.q60_expression_columns import ExpressionColumn
from utils.q60_pg_expression import canonical_expression


@dataclass(frozen=True)
class NormalizationRule:
    """一类候选规范化的必要条件及反例边界；描述不等于已证明或新增实现。"""

    identity: str
    condition: str
    counterexample: str


@dataclass(frozen=True)
class CheckRoundtrip:
    """测试端实际执行 CHECK 后的表达式、PG反解、原 conbin 和真实 operator/实现函数目录读数。"""

    source: str
    deparsed: str
    conbin: str
    operators: tuple[dict[str, JsonValue], ...]
    functions: tuple[dict[str, JsonValue], ...]
    variables: tuple[dict[str, JsonValue], ...]


@dataclass(frozen=True)
class CheckObservation:
    """同一原表上的一对实际 CHECK 与类型证据；来源和精确常量反例单列，不暗含 handler 接受。"""

    rule_id: str
    original: CheckRoundtrip
    negative: CheckRoundtrip
    columns: Mapping[str, ExpressionColumn]
    source_reference: dict[str, JsonValue]
    postgres_constant_values_distinct: bool | None = None


_RULES = (
    NormalizationRule("direct_column_exact_typmod", "只有直接、无歧义列引用且实际TypeName/typmod/类型命名空间逐段精确一致才可候选恒等化。", "numeric(38,0)原列转换为numeric(38,2)不得按typname删除。"),
    NormalizationRule("direct_column_different_typmod", "不同typmod必须保留转换及原值结构，不从列类型名推断可删。", "将实际38,0列的38,2转换替换为38,0。"),
    NormalizationRule("noncolumn_cast_with_typmod", "算术/函数/嵌套表达式不是直接列；带typmod转换必须保留。", "(weighted+0)::numeric(38,0)与无转换实建。"),
    NormalizationRule("noncolumn_cast_without_typmod", "无typmod也不得把非列仅凭推测自然类型认作恒等转换；PG省略时记差异。", "(weighted+0)::numeric与无转换实建。"),
    NormalizationRule("implicit_text_cast", "只记录varchar到text的PG原生隐式转换，须保留文字内容及真实绑定。", "CALIBRATION_ERROR_PPM替换成其它文字。"),
    NormalizationRule("numeric_constant_completion", "上下文数值类型补全必须精确保留数值，不能依赖有损Decimal上下文。", "1000000与1000001；另以38位常量专门反证精度。"),
    NormalizationRule("negative_integer_operator_width", "负常量反解的int4/int8差异必须结合conbin真实opno及实现参数，不能剥cast混同。", "原p1607的int8列>=-1反解>= '-1'::integer；负例-2。"),
    NormalizationRule("large_positive_bigint_literal", "超过int32但仍在int64内的正整数需要实际常量及operator类型证据。", "2147483648与2147483649，不得按浮点近似。"),
    NormalizationRule("in_not_in_and_singleton", "IN/NOT IN数组糖及singleton展开须保持列表元素、顺序和ANY/ALL/比较方向。", "多元素/单元素列表中的B改为C。"),
    NormalizationRule("between_not_between_symmetric", "BETWEEN/NOT BETWEEN含SYMMETRIC展开须保持端点、三值布尔结构与次序。", "上界1000000改为999999。"),
    NormalizationRule("same_boolean_parentheses", "只允许同一AND或OR结合结构的括号展开，不跨混合操作符边界。", "将相同括号位置的一处AND换为OR。"),
    NormalizationRule("arithmetic_parentheses", "算术优先级和原树必须保留，不能以冗余布尔括号规则处理。", "(numerator+denominator)*2与numerator+denominator*2。"),
    NormalizationRule("case_typed_null", "CASE各分支/默认值及typed NULL必须保留真实结果类型，不能把NULL当常量0。", "THEN NULL::integer替换为THEN 0::integer。"),
    NormalizationRule("is_distinct", "IS DISTINCT FROM与IS NOT DISTINCT FROM的NULL语义及否定方向不可合并。", "DISTINCT与NOT DISTINCT互换。"),
    NormalizationRule("collate_c_posix", "显式collation名称、实际OID及catalog绑定都需保留，不假定C/POSIX同名或同实现。", "COLLATE C替换为COLLATE POSIX。"),
    NormalizationRule("pg_catalog_and_native_alias", "合法unquoted alias由PG16原生TypeName归一；不二次猜测quoted自定义标识符或拼接命名空间段。", "合法decimal/bigint原生别名表达式中的0换为1。"),
    NormalizationRule("numeric_38_digit_collision", "38位常量必须精确；若PG值不同而当前canonical相等，必须标unsafe_constant_collision。", "38位尾98与99在Decimal.normalize默认28位精度下可能碰撞。"),
)
_EVIDENCE_TAGS = frozenset(("VAR", "CONST", "OPEXPR", "BOOLEXPR", "FUNCEXPR", "RELABELTYPE", "COERCEVIAIO",
    "SCALARARRAYOPEXPR", "ARRAYEXPR", "CASEEXPR", "CASEWHEN", "NULLTEST", "DISTINCTEXPR", "COLLATEEXPR"))


def conbin_node_evidence(conbin: str) -> dict[str, JsonValue]:
    """参数为实际PG16 conbin；返回全部tag、原字段前缀及typed literal样本；只做取证，非完整node解析器或接受判据。

    原文本完整保留；遇未知tag显式列出并要求未来验证器fail closed，即使tag已知也不能据此证明独立期望。
    """
    nodes: list[JsonValue] = []
    tags: Counter[str] = Counter()
    for match in re.finditer(r"\{([A-Z][A-Z0-9_]*)\b", conbin):
        tag = match[1]
        tags[tag] += 1
        ends = [position for brace in ("{", "}") if (position := conbin.find(brace, match.end())) >= 0]
        prefix = conbin[match.end():min(ends)] if ends else conbin[match.end():]
        fields: dict[str, JsonValue] = {field[1]: field[2].strip() for field in re.finditer(r":([A-Za-z][A-Za-z0-9_]*)\s+([^:{}]+)", prefix)}
        nodes.append({"tag": tag, "fields": fields, "raw_field_prefix": prefix})
    unknown = sorted(set(tags) - _EVIDENCE_TAGS)
    return {"raw_conbin": conbin, "node_tags": dict(sorted(tags.items())), "node_field_samples": nodes,
        "typed_literal_samples": [node for node in nodes if isinstance(node, dict) and node["tag"] == "CONST"],
        "unknown_node_tags": [tag for tag in unknown], "unknown_node_policy": "fail_closed", "complete_node_parser": False,
        "independent_expected_tree_proven": False, "production_validation_allowed": False}


def normalization_rules() -> tuple[NormalizationRule, ...]:
    """参数无；返回固定17类必要条件及反例边界；无预期异常，不改变比较器或执行SQL。"""
    return _RULES


def _canonical(source: str, columns: Mapping[str, ExpressionColumn]) -> dict[str, JsonValue]:
    """参数为表达式及实际类型；返回现有canonical结构或真实错误；ValueError/算术错误只登记，不伪装规范化成功。"""
    try:
        return {"structure": canonical_expression(source, columns), "error": None}
    except (ValueError, ArithmeticError) as error:
        return {"structure": None, "error": str(error)}


def _equal(first: dict[str, JsonValue], second: dict[str, JsonValue]) -> bool | None:
    """参数为两份分析结果；返回精确结构相等或错误时未知；无预期异常，不剥转换或忽略类型。"""
    return None if first["error"] is not None or second["error"] is not None else first["structure"] == second["structure"]


def _row(item: CheckObservation, rule: NormalizationRule) -> dict[str, JsonValue]:
    """参数为真实roundtrip观测及候选规则；返回完整比较/绑定证据和诚实状态；无预期异常，不签发handler拒绝证明。"""
    source = _canonical(item.original.source, item.columns)
    actual = _canonical(item.original.deparsed, item.columns)
    negative = _canonical(item.negative.source, item.columns)
    negative_actual = _canonical(item.negative.deparsed, item.columns)
    equal, negative_equal = _equal(source, actual), _equal(source, negative)
    if negative_equal is True and item.postgres_constant_values_distinct is True:
        status = "unsafe_constant_collision"
    elif negative_equal is True:
        status = "unproven_negative_collision"
    elif equal is None:
        status = "canonicalization_unavailable"
    elif not equal:
        status = "unsupported_deparse_shape"
    else:
        status = "observed_roundtrip_match_not_language_guarantee"
    columns: list[JsonValue] = [{"column": name, "atttypid": column.type_oid, "atttypmod": column.type_modifier,
        "type_schema": column.type_schema, "type_name": column.type_name, "formatted_type": column.formatted_type}
        for name, column in item.columns.items()]
    return {"id": rule.identity, "status": status, "rule_condition": rule.condition, "counterexample_boundary": rule.counterexample,
        "source": item.original.source, "deparsed": item.original.deparsed, "negative_source": item.negative.source,
        "negative_deparsed": item.negative.deparsed, "source_reference": item.source_reference,
        "current_canonical": {"source": source, "deparsed": actual, "negative_source": negative, "negative_deparsed": negative_actual},
        "source_deparsed_equal": equal, "source_negative_equal": negative_equal,
        "negative_source_deparsed_equal": _equal(negative, negative_actual), "negative_matches_original_actual": _equal(negative, actual),
        "original_conbin": item.original.conbin, "negative_conbin": item.negative.conbin,
        "operator_catalog": [value for value in item.original.operators],
        "negative_operator_catalog": [value for value in item.negative.operators], "column_types": columns,
        "native_node_evidence": conbin_node_evidence(item.original.conbin),
        "negative_native_node_evidence": conbin_node_evidence(item.negative.conbin),
        "function_catalog": [value for value in item.original.functions], "negative_function_catalog": [value for value in item.negative.functions],
        "var_attribute_catalog": [value for value in item.original.variables], "negative_var_attribute_catalog": [value for value in item.negative.variables],
        "postgres_constant_values_distinct": item.postgres_constant_values_distinct,
        "positive_and_negative_pg_roundtrips": "ran", "negative_evidence_kind": "actual_pg_roundtrip_plus_current_pure_comparison",
        "handler_validation_status": "not_run", "handler_rejection_claimed": False}


def build_matrix(observations: Sequence[CheckObservation], corpus_summary: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为17类真实观测及固定语料静态摘要；返回分析矩阵；覆盖重复/缺失抛ValueError，不执行SQL、不改折叠规则或接受状态。"""
    rules = {rule.identity: rule for rule in _RULES}
    if len(observations) != len(rules) or {item.rule_id for item in observations} != set(rules):
        raise ValueError("Q60_CHECK_MATRIX_RULE_COVERAGE_INCOMPLETE")
    rows = [_row(item, rules[item.rule_id]) for item in observations]
    counts = Counter(str(row["status"]) for row in rows)
    return {"format": "Q60_CHECK_NORMALIZATION_ANALYSIS_V1", "analysis_only": True,
        "installable": False, "acceptance_receipt": False, "comparator_safety_proven": False,
        "full_language_guarantee": False, "new_fold_rules": 0, "decimal_context_precision": getcontext().prec,
        "scope": "固定原1628 CHECK/全部1922表达式的静态形态边界；17类实际PG16样例不是全语料绑定或运行验收。",
        "corpus": corpus_summary, "counts": {"rows": len(rows), "statuses": dict(sorted(counts.items()))},
        "known_unsafe_detected": any(row["status"] == "unsafe_constant_collision" for row in rows),
        "representation_tradeoff": {"source_ast": "保留独立原文字义但缺隐式转换/实际overload；手写规范化会漏负常量宽度或损失38位值。",
            "deparsed_ast": "可读且可重解析，但不是conbin全部绑定证据，也不保证与原源码canonical一致。",
            "actual_conbin": "可读consttype/value、opno、funcid、Varattnum/type；仅实际树自证不够，错误常量但相同绑定也会漏。",
            "required_future_comparison": "独立PG期望解析+原生节点/绑定白名单逐字段比较；未知node fail closed，不能只去cast或只比operator/function集合。",
            "production_validator_implemented_here": False},
        "rows": [row for row in rows]}
