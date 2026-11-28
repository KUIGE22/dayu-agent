"""只读统计固定 Q60 CHECK 的语法缺口与特征频次；不连接数据库，不修改解析判据或固定产物。"""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import q60_creation_policy_baseline as policy
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source
from utils.q60_constraint_post_create import compile_constraint_source
from utils.q60_sql_expression import probe_expression_syntax, sql_tokens

_ROOT = Path(__file__).resolve().parents[1]
_EXAMPLES_PER_CATEGORY = 5


def _category(expression: str, message: str) -> str:
    """参数为原式与严格解析诊断；返回可复现的语法/绑定缺口类别；词法失败时保留原诊断类别。"""
    try:
        tokens = sql_tokens(expression)
    except ValueError:
        return "lexical_form_unsupported"
    if "case" in tokens:
        return "CASE_expression"
    if "FUNCTION_BINDING_UNSUPPORTED" in message:
        return "CAST_function_form" if "cast" in tokens else "function_binding_not_supported"
    if "collate" in message:
        return "COLLATE"
    if "::" in tokens and ("(" in message or "varying" in message or "precision" in message):
        return "cast_type_modifier_or_multiname"
    if "[" in message:
        return "array_subscript_or_multidimensional_form"
    if "distinct" in tokens or "IS_FORM" in message:
        return "IS_predicate_variant"
    if "like" in tokens or "ilike" in tokens:
        return "LIKE_or_ILIKE"
    return message.partition(":")[0]


def build_audit(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回逐源摘要、特征/首个缺口排序及所有明细；源/选择器漂移抛 ValueError/OSError。

    每个 CHECK 只计第一个失败点，可能遮蔽后续缺口；语法成功不证明列/函数/OID 绑定或反解等价。
    """
    document = policy._pinned_document(root, policy._BASE, policy._BASE_SHA)
    assets = {order.text_value(asset["path"]): asset for asset in order.rows(document, "assets")}
    sources: dict[str, bytes] = {}
    failures: list[JsonValue] = []
    counts: Counter[str] = Counter()
    features: Counter[str] = Counter()
    examples: dict[str, list[JsonValue]] = {}
    total = 0
    for ordinal, step in enumerate(order.rows(document, "steps"), 1):
        if step["object_type"] != "constraint" or "selector" not in step:
            continue
        path = order.text_value(step["source"])
        if path not in sources:
            raw = read_source(root, root.parent, path)
            asset = assets[path]
            if len(raw) != asset["bytes"] or sha256(raw).hexdigest() != asset["sha256"]:
                raise ValueError("Q60_CHECK_AUDIT_SOURCE_DRIFT:" + path)
            sources[path] = raw
        selector = step["selector"]
        assert isinstance(selector, list) and len(selector) == 2
        start, end = selector
        assert type(start) is int and type(end) is int and 0 <= start < end <= len(sources[path])
        source = sources[path][start:end]
        if sha256(source).hexdigest() != step["sha256"]:
            raise ValueError("Q60_CHECK_AUDIT_SELECTOR_DRIFT:" + order.text_value(step["id"]))
        try:
            declaration = compile_constraint_source(source)
        except (ValueError, KeyError, IndexError) as error:
            category, diagnostic, expression = "constraint_declaration_unparsed", str(error), source.decode()
        else:
            if declaration.kind != "c":
                continue
            total += 1
            assert declaration.check is not None
            expression = declaration.check
            try:
                tokens = sql_tokens(expression)
                features.update(name for name, present in (
                    ("COLLATE", "collate" in tokens), ("postfix_cast", "::" in tokens),
                    ("ARRAY", "array" in tokens), ("parenthesized_arithmetic", "(" in tokens and any(operator in tokens for operator in ("+", "-", "*", "/", "%"))),
                    ("BETWEEN", "between" in tokens), ("CASE", "case" in tokens)) if present)
                probe_expression_syntax(expression)
            except ValueError as error:
                diagnostic = str(error)
                category = _category(expression, diagnostic)
            else:
                continue
        counts[category] += 1
        item: dict[str, JsonValue] = {"ordinal": ordinal, "id": step["id"], "object": step["object"],
            "source": path, "selector": selector, "sha256": step["sha256"],
            "category": category, "diagnostic": diagnostic, "expression": expression}
        failures.append(item)
        if len(examples.setdefault(category, [])) < _EXAMPLES_PER_CATEGORY:
            examples[category].append(item)
    return {"format": "DAYU_Q60_CHECK_SYNTAX_AUDIT_V1", "base_sha256": policy._BASE_SHA,
        "scope": "all pinned explicit constraint steps; first syntax failure per CHECK, not full binding/deparse proof",
        "sql_executed": False, "database_access": False, "unresolved_changed": False,
        "source_pins": [assets[path] for path in sorted(sources)], "check_count": total,
        "unsupported_first_failure_count": sum(counts.values()),
        "unsupported_ranked": [{"category": name, "count": count, "examples": examples[name]}
            for name, count in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))],
        "feature_frequency": [{"feature": name, "check_steps": count}
            for name, count in sorted(features.items(), key=lambda entry: (-entry[1], entry[0]))],
        "failures": failures}


def main() -> None:
    """参数无；向标准输出写可复算 JSON；漂移或解析流程错误非零退出，不写文件或访问数据库。"""
    print(json.dumps(build_audit(_ROOT), ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
