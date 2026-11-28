"""按已验证执行图计算依赖封闭子图；保留每个阻断根，不把静态可运行性冒称安装或权限通过。"""

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils.q60_pg16_ast import array, record


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为 JSON 数组；返回无重复身份的有序文本；形状或重复身份非法抛 ValueError。"""
    names = tuple(order.text_value(item) for item in array(value))
    if len(names) != len(set(names)):
        raise ValueError("Q60_CLOSURE_DUPLICATE_IDENTITY")
    return names


def build_dependency_closed_plan(graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为已核原字节的正文图与基础策略；返回互斥分区、完整阻断根及原拓扑序；不一致抛 ValueError。

    这里只证明相对于声明 requires 的闭包；正文词法候选不等于类型绑定，运行期缺边仍须拒绝。
    输入不被修改；递归执行单元的任一成员阻断都会阻断整个单元，不删成员或前驱。
    """
    steps: dict[str, dict[str, JsonValue]] = {}
    for source in order.rows(policy, "steps"):
        identity = order.text_value(source["id"])
        if identity in steps:
            raise ValueError("Q60_CLOSURE_DUPLICATE_STEP")
        steps[identity] = dict(source)
    overrides: set[str] = set()
    for override in order.rows(graph, "effective_step_overrides"):
        identity = order.text_value(override["id"])
        if identity not in steps or identity in overrides:
            raise ValueError("Q60_CLOSURE_OVERRIDE_IDENTITY_INVALID")
        overrides.add(identity)
        steps[identity].update(static_unresolved=override["static_unresolved"], status=override["status"])
    units: dict[str, dict[str, JsonValue]] = {}
    members: set[str] = set()
    for unit in order.rows(graph, "execution_units"):
        identity = order.text_value(unit["id"])
        names = _strings(unit["members"])
        if identity in units or not names or any(name not in steps or name in members for name in names):
            raise ValueError("Q60_CLOSURE_UNIT_MEMBER_SET_INVALID")
        units[identity] = unit
        members.update(names)
    if members != set(steps):
        raise ValueError("Q60_CLOSURE_MEMBER_COVERAGE_MISMATCH")
    execution_order = _strings(graph["execution_order"])
    if set(execution_order) != set(units) or graph["execution_topological_order_possible"] is not True:
        raise ValueError("Q60_CLOSURE_COMPLETE_TOPOLOGICAL_ORDER_REQUIRED")
    ranks = {identity: ordinal for ordinal, identity in enumerate(execution_order, 1)}
    roots: dict[str, set[str]] = {}
    blocked: list[JsonValue] = []
    tainted: list[JsonValue] = []
    eligible: list[JsonValue] = []
    for identity in execution_order:
        unit = units[identity]
        required = _strings(unit["requires"])
        if any(predecessor not in roots for predecessor in required):
            raise ValueError("Q60_CLOSURE_PREDECESSOR_NOT_EARLIER:" + identity)
        issues: list[JsonValue] = [{"member": name, "issues": [item for item in _strings(steps[name]["static_unresolved"])]}
                  for name in _strings(unit["members"]) if _strings(steps[name]["static_unresolved"])]
        inherited = set().union(*(roots[name] for name in required)) if required else set()
        roots[identity] = inherited | ({identity} if issues else set())
        entry: dict[str, JsonValue] = {"id": identity, "execution_ordinal": ranks[identity],
            "members": unit["members"], "requires": unit["requires"],
            "blocked_by": [name for name in sorted(roots[identity], key=ranks.__getitem__)], "validation_status": "not_run"}
        if issues:
            entry.update(reason="static_unresolved", static_issues=issues)
            blocked.append(entry)
        elif inherited:
            entry["reason"] = "transitive_dependency_on_blocked_unit"
            tainted.append(entry)
        else:
            eligible.append(identity)
    eligible_ids = {order.text_value(identity) for identity in eligible}
    if any(set(_strings(units[identity]["requires"])) - eligible_ids for identity in eligible_ids):
        raise ValueError("Q60_CLOSURE_ELIGIBLE_DEPENDENCY_ESCAPES")
    return {"format": "DAYU_Q60_DEPENDENCY_CLOSED_PLAN_V1", "execution_kind": "dependency_closed_subgraph",
        "execution_order": [name for name in execution_order], "eligible_order": eligible,
        "blocked": blocked, "tainted": tainted,
        "counts": {"execution_units": len(units), "eligible": len(eligible), "blocked": len(blocked), "tainted": len(tainted)},
        "closure_scope": "declared_requires_not_overload_or_dispatch_proof",
        "installable": False, "live_acl_verified": False}
