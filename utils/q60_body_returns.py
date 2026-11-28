"""Q60 返回 ABI 的独立证据复核；不扩大冻结分析器的正文支持域。

输入必须是同一次活跃分析调用产生的 BodyAnalysisResult，不能从报告恢复权威。
本模块检查返回阶段关联、源子查询与返回转换，返回公共契约中的逐项证据，
不签发安装许可。尚未实现的类别明确拒绝，绝不以 PG CREATE 成功替代证明。
"""

from dataclasses import replace
from hashlib import sha256

from dayu.investment.domain.evidence import JsonValue
from utils import q60_body_pg_analysis_2 as scalar
from utils.q60_body_contract import (
    BodyAnalysisResult, BodyInput, EvidenceStage, ReturnConversionEvidence,
    TreeEvidence,
)
from utils.q60_pg16_ast import array, record

_NAMES = {16: "bool", 20: "int8", 21: "int2", 23: "int4", 3802: "jsonb",
          1000: "bool[]", 1005: "int2[]", 1007: "int4[]", 1016: "int8[]"}
_ELEMENTS = {1000: 16, 1005: 21, 1007: 23, 1016: 20}
_INT4 = 23
_INT8 = 20
_INT4_ARRAY = 1007
_INT8_ARRAY = 1016
_INTEGER_CAST = 481
_IMPLICIT_CAST = 2
_NO_TYPMOD = -1
_NO_COLLATION = 0
_IMPLICIT_LOCATION = -1
_SOURCE_RTE = 2
_SUBQUERY_RTE_KIND = 1
_FIRST_COLUMN = 1
_SELECT = 1
_INSERT = 3
_STAGES = (EvidenceStage.PARSE, EvidenceStage.REWRITE, EvidenceStage.ASSIGNMENT)
_PREFIX = "Q60_RETURNS: "


def _require(condition: bool, reason: str) -> None:
    """参数为条件与原因；返回无；条件不成立抛 ValueError。"""
    if not condition:
        raise ValueError(_PREFIX + reason)


def _fields(value: JsonValue, tag: str) -> dict[str, JsonValue]:
    """参数为原生节点及标签；返回完整字段；形态不符抛 ValueError。"""
    node = record(value)
    _require(set(node) == {"tag", "fields"} and node["tag"] == tag, "节点 " + tag)
    return record(node["fields"])


def _one(value: JsonValue) -> JsonValue:
    """参数为原生列表；返回唯一项；零项或多项抛 ValueError。"""
    items = array(value)
    _require(len(items) == _FIRST_COLUMN, "必须单列/单查询")
    return items[0]


def _target(query: JsonValue, command: int) -> JsonValue:
    """参数为 Query 与预期命令；返回唯一非 junk 表达式；描述不符抛 ValueError。"""
    fields = _fields(query, "QUERY")
    _require(fields["commandType"] == command, "命令类别")
    target = _fields(_one(fields["targetList"]), "TARGETENTRY")
    _require(target["resno"] == _FIRST_COLUMN and target["resjunk"] is False, "返回列序/junk")
    return target["expr"]


def _identity_var(value: JsonValue, source: int) -> None:
    """参数为辅助 VAR 与源 OID；返回无；类型、collation、层级或列绑定不符抛 ValueError。"""
    fields = _fields(value, "VAR")
    expected: dict[str, JsonValue] = {
        "varno": _SOURCE_RTE, "varattno": _FIRST_COLUMN, "vartype": source,
        "vartypmod": _NO_TYPMOD, "varcollid": _NO_COLLATION,
        "varnullingrels": ["b"], "varlevelsup": 0,
        "varnosyn": _SOURCE_RTE, "varattnosyn": _FIRST_COLUMN,
    }
    _require(all(fields[key] == value for key, value in expected.items()), "返回 VAR 绑定")


def _conversion(value: JsonValue, source: int, target: int) -> tuple[int, ...]:
    """参数为返回表达式与源/目标 OID；返回已证转换 OID；缺转换或未知类别抛 ValueError。"""
    if source == target:
        _identity_var(value, source)
        return ()
    if (source, target) == (_INT4_ARRAY, _INT8_ARRAY):
        fields = _fields(value, "ARRAYCOERCEEXPR")
        _require(fields["resulttype"] == target and fields["resulttypmod"] == _NO_TYPMOD
                 and fields["resultcollid"] == _NO_COLLATION
                 and fields["coerceformat"] == _IMPLICIT_CAST
                 and fields["location"] == _IMPLICIT_LOCATION, "数组返回转换描述")
        _identity_var(fields["arg"], source)
        function = _fields(fields["elemexpr"], "FUNCEXPR")
        element = _fields(_one(function["args"]), "CASETESTEXPR")
        _require(element == {"typeId": _ELEMENTS[source], "typeMod": _NO_TYPMOD,
                             "collation": _NO_COLLATION}, "数组元素类型")
    else:
        _require((source, target) == (_INT4, _INT8), "本次未实现：该赋值转换")
        function = _fields(value, "FUNCEXPR")
        _identity_var(_one(function["args"]), source)
    expected: dict[str, JsonValue] = {
        "funcid": _INTEGER_CAST, "funcresulttype": _INT8, "funcretset": False,
        "funcvariadic": False, "funcformat": _IMPLICIT_CAST,
        "funccollid": _NO_COLLATION, "inputcollid": _NO_COLLATION,
        "location": _IMPLICIT_LOCATION,
    }
    _require(all(function[key] == value for key, value in expected.items()), "返回检查后转换缺失/属性不符")
    return (_INTEGER_CAST,)


def _supported(request: BodyInput) -> str:
    """参数为冻结请求；返回类别名；尚未实现的 ABI 或输入描述抛 ValueError。"""
    abi = request.abi
    _require(not abi.polymorphic, "本次未实现：多态具体化；必须拒绝")
    _require(not abi.table_columns, "本次未实现：TABLE/OUT 逐列描述与丢弃列")
    _require(not abi.returns_set, "本次未实现：SETOF 基数及执行协议；不等同 RETURN NEXT")
    for identity in (abi.result, *abi.parameter_types):
        _require(identity.typmod == _NO_TYPMOD, "本次未实现：typmod；不能用表列约束替代函数返回")
        _require(identity.collation_oid == _NO_COLLATION, "本次未实现：collation 传播")
        _require(identity.oid in _NAMES and identity.sql_name == "pg_catalog." + _NAMES[identity.oid],
                 "本次未实现：其它内置类型、域或复合身份及转换")
    return "integer-array" if abi.result.oid in _ELEMENTS else "scalar"


def _stages(request: BodyInput, analysis: BodyAnalysisResult) -> tuple[TreeEvidence, ...]:
    """参数为请求及活跃分析结果；返回精确三阶段；关联缺失、乱序或失败结果抛 ValueError。"""
    _require(analysis.accepted and analysis.sqlstate == "00000" and analysis.rejection is None,
             "正文未完成证明；不得只凭返回声明升级")
    _require(analysis.returns.proved and analysis.returns.evidence == analysis.evidence,
             "返回证据与正文证据分离")
    evidence = analysis.evidence
    _require(tuple(item.stage for item in evidence) == _STAGES, "阶段缺失/重复/乱序")
    oid = evidence[0].function_oid
    _require(oid > 0, "缺函数身份")
    for item in evidence:
        _require((item.backend_pid, item.transaction_id, item.function_oid, item.source_sha256) == (
            request.environment.backend_pid, request.environment.transaction_id, oid, request.source_sha256),
            "跨连接/根/函数/源证据")
        _require(len(item.statement_sha256) == len(sha256().hexdigest()), "命令摘要缺失")
    _require(evidence[0].statement_sha256 == request.source_sha256
             and evidence[1].statement_sha256 == request.source_sha256, "原 CREATE 摘要")
    _require(len(evidence[0].trees) == 2 and len(evidence[1].trees) == 2
             and len(evidence[2].trees) == 4, "树数量；返回后阶段缺失")
    return evidence


def verify_return_abi(request: BodyInput, analysis: BodyAnalysisResult) -> ReturnConversionEvidence:
    """参数为原请求与同次活跃分析结果；返回独立复核的返回证据；输入损坏抛 ValueError。

    本函数不把调用者构造的结果变成来源能力，不接收持久 receipt 为权威。
    语义未实现或证据不一致时 proved=False；不改变上游 accepted 或安装分派。
    """
    request.validate()
    category = "unsupported"
    try:
        category = _supported(request)
        evidence = _stages(request, analysis)
        # 完整解析两份原 Query 和两份赋值 Query；不凭局部 OID 或日志片段通过。
        parsed = scalar.parse_complete_tree(evidence[0].trees[1])
        rewritten = _one(scalar.parse_complete_tree(evidence[1].trees[1]))
        _require(parsed == rewritten, "原 Query 重写漂移")
        source = _target(parsed, _SELECT)
        source_oid = scalar._source_type(source, request)
        conversions: tuple[int, ...] | None = None
        for raw in (evidence[2].trees[1], evidence[2].trees[3]):
            native = scalar.parse_complete_tree(raw)
            query = native if isinstance(native, dict) else _one(native)
            fields = _fields(query, "QUERY")
            relations = array(fields["rtable"])
            _require(len(relations) == _SOURCE_RTE, "辅助 RTE 数量")
            subquery = _fields(relations[_SOURCE_RTE - 1], "RANGETBLENTRY")
            _require(subquery["rtekind"] == _SUBQUERY_RTE_KIND, "辅助源不是子查询")
            _require(scalar._normalized(_target(subquery["subquery"], _SELECT))
                     == scalar._normalized(source), "unknown 时机或源表达式漂移")
            current = _conversion(_target(query, _INSERT), source_oid, request.abi.result.oid)
            _require(conversions is None or current == conversions, "重写后转换漂移")
            conversions = current
        _require(conversions == analysis.returns.conversion_oids, "转换 OID 清单缺失/伪造")
        return ReturnConversionEvidence(category, True,
            "PG16.14 单列、typmod=-1、collation=0；assignment/implicit/location=-1；同型或481（含数组元素）",
            conversions if conversions is not None else (), evidence)
    except ValueError as error:
        return replace(analysis.returns, category=category, proved=False, reason=str(error), conversion_oids=())
