"""PG16.14 无扩展取证桥：同步 NoticeResponse、R1 辅助树与 R4 返回赋值树。

本模块只产生可复核证据，不替代完整节点/目录验后。未知环境、源形态和节点拒绝；
不调用函数正文、不 EXECUTE PREPARE、不使用优化计划。所有探针在调用方原根事务的
SAVEPOINT 内撤销；PREPARE 非事务资源另行 DEALLOCATE。
"""

from dataclasses import dataclass, replace
from hashlib import sha256
import re
from typing import TypeAlias
from uuid import uuid4

from psycopg import Connection, sql
from psycopg.errors import Diagnostic
from psycopg.pq import TransactionStatus

from utils.q60_body_contract import (
    BodyAnalysisResult, BodyInput, EvidenceStage, NodeCoverage, RejectionCode,
    ReturnConversionEvidence, TreeEvidence,
)
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_pg_node_tree import parse_node_tree

PGConnection: TypeAlias = Connection[tuple[str, ...]]
_SERVER_VERSION = "160014"
_INT4_OID = 23
_INT8_OID = 20
_INT4_TO_INT8_FUNCTION_OID = 481
_COERCE_IMPLICIT_CAST = 2
_ASSIGNMENT_SOURCE_RTE = 2
_FIRST_RESULT_COLUMN = 1
_MAX_TREE_BYTES = 1_048_576
_MAX_DEPTH = 128
_MESSAGES = ("parse tree:", "rewritten parse tree:")
_LOG_GUCS = ("debug_print_parse", "debug_print_rewritten", "client_min_messages")
# 仅支持此封闭节点集的传输检查；不据此宣布其语义已验收。
_TAGS = frozenset(("QUERY", "CREATEFUNCTIONSTMT", "DEFELEM", "TYPENAME", "FUNCTIONPARAMETER",
    "VARIABLESETSTMT", "A_CONST", "A_ARRAYEXPR", "PREPARESTMT", "PARAMREF", "SELECTSTMT", "RESTARGET",
    "TYPECAST", "COLUMNREF", "INSERTSTMT", "RANGEVAR", "TARGETENTRY", "FROMEXPR",
    "CONST", "PARAM", "VAR", "FUNCEXPR", "RELABELTYPE", "COERCETODOMAIN", "ARRAYEXPR",
    "ARRAYCOERCEEXPR", "CASETESTEXPR", "RANGETBLENTRY", "RANGETBLREF", "ALIAS",
    "RTEPERMISSIONINFO", "ROWEXPR", "COERCEVIAIO"))
_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|\\.|[{}()\[\]]|[^\s{}()\[\]"]+')
_SIMPLE_TYPES = frozenset((16, 20, 21, 23, 25, 1007, 1016, 1043))
_RAW_NODES = frozenset(("SelectStmt", "ResTarget", "ParamRef", "A_Const", "TypeCast", "TypeName", "String", "Integer"))


@dataclass(frozen=True)
class NoticeRecord:
    """同步驱动诊断副本；Diagnostic 生命周期外不保存其 libpq 指针。"""

    message: str
    detail: str
    state: str


@dataclass(frozen=True)
class StatementCapture:
    """一次同步命令的完整回执；两个身份读回包围命令，不跨连接拼日志。"""

    backend_pid: int
    transaction_id: str
    statement_sha256: str
    notices: tuple[NoticeRecord, ...]


class _NoticeSink:
    """独占命令期间积累诊断；回调不抛异常，避免 psycopg 吞掉回调错误。"""

    def __init__(self) -> None:
        """参数无；初始化有界取证容器；无预期异常。"""
        self.records: list[NoticeRecord] = []
        self.overflow = False
        self.bytes_seen = 0

    def receive(self, diagnostic: Diagnostic) -> None:
        """参数为同步 PG 诊断；返回无；超限置拒绝标志，不在驱动回调抛异常。"""
        detail = diagnostic.message_detail or ""
        self.bytes_seen += len(detail.encode())
        if self.bytes_seen > _MAX_TREE_BYTES:
            self.overflow = True
            return
        self.records.append(NoticeRecord(diagnostic.message_primary or "", detail, diagnostic.sqlstate or ""))


def _row(connection: PGConnection, query: str) -> tuple[str, ...]:
    """参数为连接及受控只读 SQL；返回唯一文本行；空读回抛 ValueError，PG 错误原样传播。"""
    row = connection.execute(query.encode()).fetchone()
    if row is None or any(not isinstance(value, str) for value in row):
        raise ValueError(RejectionCode.COMPLETE.value)
    return row


def _identity(connection: PGConnection) -> tuple[int, str]:
    """参数为已在根事务中的连接；返回后端和顶层事务 ID；非事务状态或版本不符拒绝。"""
    if connection.info.transaction_status is not TransactionStatus.INTRANS:
        raise ValueError(RejectionCode.COMPLETE.value)
    row = _row(connection, "SELECT pg_backend_pid()::text, pg_current_xact_id()::text, current_setting('server_version_num')")
    if row[2] != _SERVER_VERSION:
        raise ValueError(RejectionCode.COMPLETE.value)
    return int(row[0]), row[1]


def validate_tree(raw: str) -> tuple[str, ...]:
    """参数为完整 nodeToString 树；返回有序节点标签；截断、未知节点、超深或尾随垃圾拒绝。

    这里只验证封闭传输信封；字段语义不完整时上层仍拒绝，绝不凭此签发验收。
    """
    if not raw or len(raw.encode()) > _MAX_TREE_BYTES or "\x00" in raw:
        raise ValueError(RejectionCode.COMPLETE.value)
    tokens: list[str] = []
    position = 0
    for match in _TOKEN.finditer(raw):
        if raw[position:match.start()].strip():
            raise ValueError(RejectionCode.COMPLETE.value)
        tokens.append(match.group())
        position = match.end()
    if raw[position:].strip() or not tokens:
        raise ValueError(RejectionCode.COMPLETE.value)
    stack: list[str] = []
    tags: list[str] = []
    pairs = {"}": "{", ")": "(", "]": "["}
    for index, token in enumerate(tokens):
        if token in ("{", "(", "["):
            if not stack and index != 0:
                raise ValueError(RejectionCode.COMPLETE.value)
            stack.append(token)
            if len(stack) > _MAX_DEPTH:
                raise ValueError(RejectionCode.COMPLETE.value)
            if token == "{":
                if index + 1 >= len(tokens) or tokens[index + 1] not in _TAGS:
                    raise ValueError(RejectionCode.COMPLETE.value)
                tags.append(tokens[index + 1])
        elif token in pairs:
            if not stack or stack.pop() != pairs[token]:
                raise ValueError(RejectionCode.COMPLETE.value)
        elif not stack:
            raise ValueError(RejectionCode.COMPLETE.value)
    if stack or not tags or tags[0] != "QUERY":
        raise ValueError(RejectionCode.COMPLETE.value)
    return tuple(tags)


def capture_statement(connection: PGConnection, statement: str) -> StatementCapture:
    """参数为独占连接及可信分析命令；返回同会话同步诊断；PG 错误原样传播。

    调用方保证语句是 CREATE/PREPARE 等不执行正文的命令，禁止并发复用连接。
    GUC 使用 SET LOCAL；正常、PG 错误及取消均由内层 savepoint 自动恢复。
    """
    identity = _identity(connection)
    if connection.prepare_threshold is not None:
        raise ValueError(RejectionCode.COMPLETE.value)
    sink = _NoticeSink()
    saved = tuple(_row(connection, "SELECT current_setting('" + name + "')")[0] for name in _LOG_GUCS)
    with connection.transaction():
        for name in _LOG_GUCS:
            value = "log" if name == "client_min_messages" else "on"
            connection.execute(sql.SQL("SET LOCAL {} = {}").format(sql.Identifier(name), sql.Literal(value)))
        connection.add_notice_handler(sink.receive)
        try:
            connection.execute(statement.encode())
        finally:
            connection.remove_notice_handler(sink.receive)
        if sink.overflow:
            raise ValueError(RejectionCode.COMPLETE.value)
        for name, value in zip(_LOG_GUCS, saved, strict=True):
            connection.execute(sql.SQL("SET LOCAL {} = {}").format(sql.Identifier(name), sql.Literal(value)))
    if _identity(connection) != identity:
        raise ValueError(RejectionCode.COMPLETE.value)
    return StatementCapture(*identity, sha256(statement.encode()).hexdigest(), tuple(sink.records))


def checked_trees(capture: StatementCapture, expected_pid: int, expected_xid: str,
                  statement: str, parse_count: int, rewrite_count: int) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """参数为命令回执、预期身份/命令及精确消息数；返回原/重写树；少树、多树或诊断错误拒绝。"""
    if (capture.backend_pid, capture.transaction_id, capture.statement_sha256) != (
            expected_pid, expected_xid, sha256(statement.encode()).hexdigest()):
        raise ValueError(RejectionCode.COMPLETE.value)
    if tuple(n.message for n in capture.notices) != _MESSAGES * parse_count:
        raise ValueError(RejectionCode.COMPLETE.value)
    parsed: list[str] = []
    rewritten: list[str] = []
    for notice in capture.notices:
        if notice.state != "00000" or notice.message not in _MESSAGES:
            raise ValueError(RejectionCode.COMPLETE.value)
        validate_tree(notice.detail)
        (parsed if notice.message == _MESSAGES[0] else rewritten).append(notice.detail)
    if len(parsed) != parse_count or len(rewritten) != rewrite_count:
        raise ValueError(RejectionCode.COMPLETE.value)
    return tuple(parsed), tuple(rewritten)


def _validate_create(request: BodyInput) -> None:
    """参数为冻结原文；返回无；非唯一 SQL 字符串体 CREATE、改名或正文位置伪造拒绝。"""
    statement = record(parse_statement(request.source).get("CreateFunctionStmt"))
    if statement.get("replace") or statement.get("is_procedure"):
        raise ValueError(RejectionCode.COMPLETE.value)
    names = tuple(record(record(part)["String"])["sval"] for part in array(statement["funcname"]))
    if names != (request.abi.schema, request.abi.name):
        raise ValueError(RejectionCode.COMPLETE.value)
    options = tuple(record(record(part)["DefElem"]) for part in array(statement["options"]))
    language = tuple(option["arg"] for option in options if option["defname"] == "language")
    if language != ({"String": {"sval": "sql"}},):
        raise ValueError(RejectionCode.COMPLETE.value)
    bodies = tuple(option["arg"] for option in options if option["defname"] == "as")
    body = request.body_span.extract(request.source).decode()
    if bodies != ({"List": {"items": [{"String": {"sval": body}}]}},):
        raise ValueError(RejectionCode.COMPLETE.value)
    if any(option["defname"] not in ("language", "as", "set", "security") for option in options):
        raise ValueError(RejectionCode.COMPLETE.value)


def _target_expression(tree: str) -> str:
    """参数为完整单目标 Query；返回目标表达式原序列；缺失、截断或多目标由受限源门禁拒绝。"""
    tokens = tuple(_TOKEN.finditer(tree))
    depth = 0
    for index, match in enumerate(tokens):
        token = match.group()
        depth += (token == "{") - (token == "}")
        if token == ":targetList" and depth == 1:
            expected = tuple(m.group() for m in tokens[index + 1:index + 6])
            if expected != ("(", "{", "TARGETENTRY", ":expr", "{"):
                raise ValueError(RejectionCode.COMPLETE.value)
            start = tokens[index + 5].start()
            expression_depth = 0
            for end in tokens[index + 5:]:
                expression_depth += (end.group() == "{") - (end.group() == "}")
                if expression_depth == 0:
                    return tree[start:end.end()]
    raise ValueError(RejectionCode.COMPLETE.value)


def _scalar_return_proof(request: BodyInput, evidence: tuple[TreeEvidence, ...]) -> bool:
    """参数为请求及四阶段证据；返回 int4 常量到 int8 的窄域赋值是否同源；不泛化其它类别。"""
    if request.abi.result.oid != _INT8_OID or request.abi.result.collation_oid != 0:
        return False
    original = parse_node_tree(_target_expression(evidence[0].trees[-1]))
    rewritten = parse_node_tree(_target_expression(evidence[1].trees[-1]))
    shadow = parse_node_tree(_target_expression(evidence[2].trees[0]))
    assigned = parse_node_tree(_target_expression(evidence[3].trees[1]))
    assigned_rewrite = parse_node_tree(_target_expression(evidence[3].trees[-1]))
    if original != rewritten or original != shadow or assigned != assigned_rewrite:
        return False
    fields = record(original["fields"])
    converted = record(assigned["fields"])
    arguments = array(converted.get("args"))
    if len(arguments) != 1:
        return False
    argument = record(arguments[0])
    argument_fields = record(argument.get("fields"))
    bridge_tree = evidence[3].trees[1]
    inner = bridge_tree.find("{QUERY", bridge_tree.find("{QUERY") + len("{QUERY"))
    if inner < 0 or parse_node_tree(_target_expression(bridge_tree[inner:])) != original:
        return False
    return (original["tag"] == "CONST" and fields["consttype"] == _INT4_OID
            and assigned["tag"] == "FUNCEXPR" and converted["funcid"] == _INT4_TO_INT8_FUNCTION_OID
            and converted["funcresulttype"] == _INT8_OID and converted["funcformat"] == _COERCE_IMPLICIT_CAST
            and argument["tag"] == "VAR" and argument_fields["vartype"] == _INT4_OID
            and argument_fields["varattno"] == _FIRST_RESULT_COLUMN and argument_fields["varno"] == _ASSIGNMENT_SOURCE_RTE
            and argument_fields["varlevelsup"] == 0)


def _source_is_closed(request: BodyInput) -> bool:
    """参数为请求；返回是否处于本桥封闭标量语法域；未知 raw 节点不执行、不静默跳过。"""
    body = request.body_span.extract(request.source)
    pending = [parse_statement(body)]
    while pending:
        value = pending.pop()
        for name, child in value.items():
            if name[:1].isupper() and name not in _RAW_NODES:
                return False
            if name == "typeName":
                type_node = record(child)
                names = tuple(record(record(part)["String"])["sval"] for part in array(type_node["names"]))
                if (len(names) != 2 or names[0] != "pg_catalog"
                        or names[1] not in ("int2", "int4", "int8", "text", "bool", "varchar")
                        or type_node.get("typmods") or type_node.get("arrayBounds")):
                    return False
            if isinstance(child, dict):
                pending.append(child)
            elif isinstance(child, list):
                pending.extend(part for part in child if isinstance(part, dict))
    statement = record(parse_statement(body).get("SelectStmt"))
    return not set(statement) - {"targetList", "limitOption", "op"} and len(array(statement["targetList"])) == 1


def _type_sql(name: str) -> sql.Composed:
    """参数为限定内置类型名；返回安全引用；非 pg_catalog 类型或非法标识符拒绝。"""
    match = re.fullmatch(r"pg_catalog\.([a-z_][a-z_0-9]*)(\[\])?", name)
    if match is None:
        raise ValueError(RejectionCode.COMPLETE.value)
    return sql.Composed((sql.Identifier("pg_catalog", match[1]), sql.SQL("[]" if match[2] else "")))


def _refused(request: BodyInput, reason: str, evidence: tuple[TreeEvidence, ...] = (),
             conversion_oids: tuple[int, ...] = ()) -> BodyAnalysisResult:
    """参数为请求、原因和辅助证据；返回完整性拒绝；无预期异常。"""
    coverage = tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes)
    returns = ReturnConversionEvidence("sql-return", False, reason, conversion_oids, evidence)
    return BodyAnalysisResult(False, "0A000", RejectionCode.COMPLETE, reason, coverage, evidence, returns)


def analyze_sql_body(connection: PGConnection, request: BodyInput) -> BodyAnalysisResult:
    """参数为持原根事务的独占连接与冻结请求；返回辅助取证及默认拒绝；PG 错误原样传播。

    仅无关系的单目标标量 SELECT 可进入取证；其余类别返回未证，防止分析期用户代码副作用。
    即使获得 481 也不签发通过：完整字段、源节点覆盖及依赖差量留待专属语义层证明。
    """
    request.validate()
    _validate_create(request)
    abi, environment = request.abi, request.environment
    identity = _identity(connection)
    if identity != (environment.backend_pid, environment.transaction_id):
        raise ValueError(RejectionCode.COMPLETE.value)
    if (abi.polymorphic or abi.returns_set or abi.table_columns or abi.result.oid not in _SIMPLE_TYPES
            or abi.result.typmod != -1 or any(t.oid not in _SIMPLE_TYPES for t in abi.parameter_types)):
        return _refused(request, "返回类别或参数类型的等价性尚未证明")
    if not _source_is_closed(request):
        return _refused(request, "作用域、关系、调用或复杂表达式的完整覆盖尚未证明")
    # 未证明带参数 PREPARE 与 sql_fn_parser_setup 的全部名称空间一致，不擅自替换名字。
    if abi.parameter_types:
        return _refused(request, "参数名称空间等价性尚未证明")
    current = _row(connection, "SELECT (current_user::regrole::oid)::text, current_setting('search_path'), current_setting('row_security'), current_schemas(true)::text")
    visible = _row(connection, "SELECT array_to_string(ARRAY(SELECT oid FROM pg_namespace WHERE nspname=ANY(current_schemas(true)) ORDER BY array_position(current_schemas(true),nspname)), ',')")[0]
    if (int(current[0]), current[1], current[2], tuple(int(x) for x in visible.split(","))) != (
            environment.owner_oid, environment.search_path, environment.row_security, environment.visible_schema_oids):
        raise ValueError(RejectionCode.COMPLETE.value)
    if environment.config != (("search_path", environment.search_path),):
        return _refused(request, "额外函数配置的等价性尚未证明")
    token = "q60_i0_" + uuid4().hex
    shadow = token + "_s"
    table = token + "_r"
    body = request.body_span.extract(request.source).decode()
    evidence: list[TreeEvidence] = []
    # savepoint 必须始终撤销，包括成功路径；顶层事务及调用方迁移锁保持不动。
    connection.execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(token)))
    try:
        original = request.source.decode()
        original_capture = capture_statement(connection, original)
        parsed, rewritten = checked_trees(original_capture, *identity, original, 2, 2)
        function = _row(connection, sql.SQL("SELECT oid::text, prorettype::text, prosecdef::text, prosrc, array_to_string(proconfig, chr(10)) FROM pg_proc WHERE oid={}::regprocedure").format(sql.Literal(abi.schema + "." + abi.name + "()")).as_string(connection))
        if function[1:4] != (str(abi.result.oid), str(environment.security_definer).lower(), body):
            raise ValueError(RejectionCode.COMPLETE.value)
        if function[4] != "search_path=" + environment.search_path:
            raise ValueError(RejectionCode.COMPLETE.value)
        function_oid = int(function[0])
        for stage, trees in ((EvidenceStage.PARSE, parsed), (EvidenceStage.REWRITE, rewritten)):
            evidence.append(TreeEvidence(stage, *identity, original_capture.statement_sha256, function_oid, request.source_sha256, trees))
        result_name = _type_sql(abi.result.sql_name).as_string(connection)
        path = ", ".join(sql.Identifier(part.strip()).as_string(connection) for part in environment.search_path.split(","))
        shadow_name = sql.Identifier(abi.schema, shadow).as_string(connection)
        security = "SECURITY DEFINER" if environment.security_definer else "SECURITY INVOKER"
        selection = body.rstrip().removesuffix(";")
        shadow_sql = f"CREATE FUNCTION {shadow_name}() RETURNS {result_name} LANGUAGE sql {security} SET search_path TO {path} BEGIN ATOMIC {selection}; END"
        shadow_capture = capture_statement(connection, shadow_sql)
        # 标准体 validator 仍有正文日志；另读持久 prosqlbody，保持辅助证据身份。
        checked_trees(shadow_capture, *identity, shadow_sql, 2, 2)
        shadow_row = _row(connection, sql.SQL("SELECT oid::text, prosqlbody::text FROM pg_proc WHERE oid={}::regprocedure").format(sql.Literal(abi.schema + "." + shadow + "()")).as_string(connection))
        shadow_oid, tree = int(shadow_row[0]), shadow_row[1]
        validate_tree(tree)
        evidence.append(TreeEvidence(EvidenceStage.SHADOW, *identity, shadow_capture.statement_sha256, shadow_oid, request.source_sha256, (tree,)))
        connection.execute(sql.SQL("CREATE TEMP TABLE {} (v {})").format(sql.Identifier(table), _type_sql(abi.result.sql_name)))
        prepared_name = sql.Identifier(token).as_string(connection)
        target_name = sql.Identifier("pg_temp", table).as_string(connection)
        bridge_sql = f"PREPARE {prepared_name} AS INSERT INTO {target_name}(v) {selection}"
        bridge_capture = capture_statement(connection, bridge_sql)
        bridge_parse, bridge_rewrite = checked_trees(bridge_capture, *identity, bridge_sql, 2, 2)
        evidence.append(TreeEvidence(EvidenceStage.ASSIGNMENT, *identity, bridge_capture.statement_sha256, function_oid, request.source_sha256, bridge_parse + bridge_rewrite))
        if _row(connection, sql.SQL("SELECT count(*)::text FROM pg_temp.{}").format(sql.Identifier(table)).as_string(connection))[0] != "0":
            raise ValueError(RejectionCode.COMPLETE.value)
        conversions = tuple(sorted({int(value) for tree in bridge_parse for value in re.findall(r":funcid (\d+)", tree)}))
        result = _refused(request, "R1/R4 辅助证据已取；尚缺完整源节点覆盖和可信目录差量", tuple(evidence), conversions)
        if _scalar_return_proof(request, tuple(evidence)):
            result = replace(result, returns=replace(result.returns, category="int4-constant-to-int8",
                proved=True, reason="封闭单目标常量：PG16.14 两入口均使用 assignment/implicit/-1，四阶段表达式对拍相等"))
        return result
    finally:
        # 先回滚，使失败事务恢复可用；PREPARE 不随 savepoint 回滚，必须显式释放。
        connection.execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(token)))
        connection.execute(sql.SQL("RELEASE SAVEPOINT {}").format(sql.Identifier(token)))
        count = connection.execute("SELECT count(*)::text FROM pg_prepared_statements WHERE name=%s", (token,)).fetchone()
        if count is not None and count[0] != "0":
            connection.execute(sql.SQL("DEALLOCATE {}").format(sql.Identifier(token)))
