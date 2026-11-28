"""Q60 关系查询的独立闭域分析器；不接入安装分派，用户前驱仅由执行器登记认证。

支持无物理关系的 CTE/VALUES/子查询/内连接、LATERAL、相关标量及 EXISTS。
没有真实来源能力的物理关系在任何 CREATE 前明确拒绝，
不能用 installed 或自报 receipt 摘要冒充来源认证。集合/复合返回和一般重写保持拒绝。
"""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import NoReturn
from uuid import uuid4

from pglast.parser import parse_sql_json
from psycopg import sql

from dayu.investment.domain.evidence import JsonValue
from utils import q60_body_pg_analysis_2 as scalar
from utils.q60_body_contract import (
    TrustedObject, TrustedPredecessors,
    BodyAnalysisResult, BodyInput, EvidenceStage, NodeCoverage, RejectionCode,
    ReturnConversionEvidence, SourceSpan, TreeEvidence,
)
from utils.q60_body_pg_analysis import PGConnection, StatementCapture
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_pg_node_tree import parse_node_tree

_SOURCE_EMBEDDED = {'withClause': 'WithClause', 'alias': 'Alias', 'join_using_alias': 'Alias'}
_RELATION_CLASS = 1259
_BOOL = 16
_INT4 = 23
_SCALAR_TYPES = frozenset((_BOOL, _INT4, 20, 21))
_MAX_BYTES = 1_048_576
_MAX_TOKENS = 250_000
_MAX_DEPTH = 64
_TOKEN = re.compile(r'(?:\\.|[^\s{}()])+|[{}()]', re.DOTALL)
_INTEGER = re.compile(r'-?(?:0|[1-9][0-9]*)\Z')
_RAW_FIELDS: dict[str, frozenset[str]] = {
    'SelectStmt': frozenset('targetList fromClause whereClause valuesLists withClause limitOption op'.split()),
    'ResTarget': frozenset(('name', 'val', 'location')),
    'ColumnRef': frozenset(('fields', 'location')),
    'ParamRef': frozenset(('number', 'location')),
    'A_Const': frozenset(('ival', 'boolval', 'isnull', 'location')),
    'Integer': frozenset(('ival',)), 'Boolean': frozenset(('boolval',)),
    'String': frozenset(('sval',)), 'List': frozenset(('items',)),
    'RangeVar': frozenset('schemaname relname inh relpersistence alias location'.split()),
    'Alias': frozenset(('aliasname', 'colnames')),
    'RangeSubselect': frozenset(('lateral', 'subquery', 'alias')),
    'JoinExpr': frozenset('jointype isNatural larg rarg usingClause join_using_alias quals alias rtindex'.split()),
    'WithClause': frozenset(('ctes', 'recursive', 'location')),
    'CommonTableExpr': frozenset('ctename aliascolnames ctematerialized ctequery location'.split()),
    'SubLink': frozenset('subLinkType subLinkId testexpr operName subselect location'.split()),
}
_CTE_FIELDS = 'ctename aliascolnames ctematerialized ctequery search_clause cycle_clause location cterecursive cterefcount ctecolnames ctecoltypes ctecoltypmods ctecolcollations'
_NATIVE_FIELDS: dict[str, str] = {
    **scalar._SCHEMAS,
    'COMMONTABLEEXPR': _CTE_FIELDS,
    'SUBLINK': 'subLinkType subLinkId testexpr operName subselect location',
    'JOINEXPR': 'jointype isNatural larg rarg usingClause join_using_alias quals alias rtindex',
    'COLUMNREF': 'fields location', 'RANGESUBSELECT': 'lateral subquery alias',
    'WITHCLAUSE': 'ctes recursive location',
}
_RTE_COMMON = 'alias eref rtekind lateral inh inFromCl securityQuals'
_RTE_VARIANTS = {
    0: 'relid relkind rellockmode tablesample perminfoindex',
    1: 'subquery security_barrier relid relkind rellockmode perminfoindex',
    2: 'jointype joinmergedcols joinaliasvars joinleftcols joinrightcols join_using_alias',
    5: 'values_lists coltypes coltypmods colcollations',
    6: 'ctename ctelevelsup self_reference coltypes coltypmods colcollations',
}


def _require(condition: bool, reason: str) -> None:
    """参数为断言与具体原因；返回无；不满足时抛 ValueError。"""
    if not condition:
        _deny(reason)


def _deny(reason: str) -> NoReturn:
    """参数为拒绝原因；无返回值；始终抛 ValueError。"""
    raise ValueError('Q60_RELATIONAL: ' + reason)


def _raw(value: JsonValue, depth: int = 0) -> None:
    """参数为原始 AST 与深度；返回无；未知节点/字段、执行期调用或复杂语义抛 ValueError。"""
    _require(depth <= _MAX_DEPTH, '源树超深')
    if isinstance(value, list):
        for item in value:
            _raw(item, depth + 1)
    elif isinstance(value, dict):
        for name, child in value.items():
            if name[:1].isupper():
                _require(name in _RAW_FIELDS, '未证源节点 ' + name)
                fields = record(child)
                _require(set(fields) <= _RAW_FIELDS[name], '未证源字段 ' + name)
                if name == 'A_Const':
                    _require(not fields.get('isnull') and ('ival' in fields or 'boolval' in fields), 'NULL/unknown 常量未证')
                if name == 'SelectStmt':
                    _require(fields.get('op') == 'SETOP_NONE' and fields.get('limitOption') == 'LIMIT_OPTION_DEFAULT', '集合运算/limit 未证')
                if name == 'WithClause':
                    _require(not fields.get('recursive'), '递归 CTE 未证')
                if name == 'JoinExpr':
                    _require(fields.get('jointype') == 'JOIN_INNER' and not fields.get('isNatural') and not fields.get('usingClause'), '外连接/NATURAL/USING 未证')
                if name == 'SubLink':
                    _require(fields.get('subLinkType') in ('EXISTS_SUBLINK', 'EXPR_SUBLINK') and not fields.get('testexpr') and not fields.get('operName'), 'SubLink 仅存在性/标量')
            if name in _SOURCE_EMBEDDED and isinstance(child, dict):
                _raw({_SOURCE_EMBEDDED[name]: child}, depth + 1)
            else:
                _raw(child, depth + 1)


def base_relations(body: bytes) -> tuple[tuple[str | None, str], ...]:
    """参数为单 SELECT 原字节；返回按词法作用域解析的物理关系名；非法语法/递归抛 ValueError。

    同名 CTE 只在已定义的当前作用域可见；非递归 CTE 自身体内仍可引用外层同名对象。
    本函数只盘点来源，不给任何物理关系签发可信认证。
    """
    statement = parse_statement(body)
    _require(set(statement) == {'SelectStmt'}, '仅 SELECT')
    return _relations(statement, (), 0)


def _relations(value: JsonValue, visible: tuple[str, ...], depth: int) -> tuple[tuple[str | None, str], ...]:
    """参数为 AST、可见 CTE 与深度；返回物理关系名；超深/递归/非法字段抛 ValueError。"""
    _require(depth <= _MAX_DEPTH, 'CTE 作用域超深')
    result: list[tuple[str | None, str]] = []
    if isinstance(value, list):
        for child in value:
            result.extend(_relations(child, visible, depth + 1))
    elif isinstance(value, dict):
        if 'SelectStmt' in value:
            fields = record(value['SelectStmt'])
            local = visible
            if fields.get('withClause') is not None:
                clause = record(fields['withClause'])
                _require(not clause.get('recursive'), '递归 CTE 未证')
                for item in array(clause['ctes']):
                    cte = record(record(item)['CommonTableExpr'])
                    result.extend(_relations(cte['ctequery'], local, depth + 1))
                    local += (str(cte['ctename']),)
            for name, child in fields.items():
                if name != 'withClause':
                    result.extend(_relations(child, local, depth + 1))
        elif 'RangeVar' in value:
            fields = record(value['RangeVar'])
            schema = fields.get('schemaname')
            _require(schema is None or isinstance(schema, str), 'schema 形状')
            name = str(fields['relname'])
            if schema is not None or name not in visible:
                result.append((str(schema) if schema is not None else None, name))
        else:
            for child in value.values():
                result.extend(_relations(child, visible, depth + 1))
    return tuple(result)


def _source_entries(value: JsonValue, span: SourceSpan, offset: int, output: list[tuple[str, SourceSpan]]) -> None:
    """参数为 raw AST、父区间、正文偏移与输出表；追加全部节点的所属源区间；畸形位置抛 ValueError。

    无独立 location 的 Alias/String/List 等结构节点保留所属父语法区间；不伪造独立 token。
    """
    if isinstance(value, list):
        for child in value:
            _source_entries(child, span, offset, output)
    elif isinstance(value, dict):
        for name, child in value.items():
            current = span
            if name[:1].isupper():
                fields = record(child)
                location = fields.get('location')
                if type(location) is int and location >= 0:
                    _require(span.start <= offset + location < span.end, '源位置越界')
                    current = SourceSpan(offset + location, span.end)
                output.append((name, current))
            if name in _SOURCE_EMBEDDED and isinstance(child, dict):
                _source_entries({_SOURCE_EMBEDDED[name]: child}, current, offset, output)
            else:
                _source_entries(child, current, offset, output)


def source_nodes(source: bytes, span: SourceSpan) -> tuple[tuple[str, SourceSpan], ...]:
    """参数为完整 CREATE 和正文区间；返回全部 raw 节点的有序源覆盖清单；非法/超限源抛 ValueError。"""
    body = span.extract(source)
    _require(len(body) <= _MAX_BYTES, '正文超限')
    statement = parse_statement(body)
    _require(set(statement) == {'SelectStmt'}, '仅 SELECT')
    _raw(statement)
    base_relations(body)
    output: list[tuple[str, SourceSpan]] = []
    _source_entries(statement, span, span.start, output)
    return tuple(output)


@dataclass
class _Reader:
    """关系树的独立有界读取器；冻结解析器不支持的 RTE/CTE 标签在此按固定 schema 解析。"""

    tokens: tuple[str, ...]
    position: int = 0

    def take(self) -> str:
        """参数无；返回下一 token；截断抛 ValueError。"""
        _require(self.position < len(self.tokens), '树截断')
        token = self.tokens[self.position]
        self.position += 1
        return token

    def peek(self) -> str:
        """参数无；返回下一 token 而不消费；截断抛 ValueError。"""
        _require(self.position < len(self.tokens), '树截断')
        return self.tokens[self.position]

    def value(self, depth: int = 0) -> JsonValue:
        """参数为递归深度；返回完整字段树；未知标签/字段/类型及超深抛 ValueError。"""
        _require(depth <= _MAX_DEPTH, '分析树超深')
        token = self.take()
        if token == '{':
            tag = self.take()
            start = self.position - 2
            fields: dict[str, JsonValue] = {}
            while self.peek() != '}':
                label = self.take()
                _require(label.startswith(':') and label[1:] not in fields, '字段缺失/重复')
                name = label[1:]
                item = self.value(depth + 1)
                if tag == 'CONST' and name == 'constvalue' and type(item) is int:
                    item = {'length': item, 'bytes': self.value(depth + 1)}
                fields[name] = item
            self.take()
            if tag in ('CONST', 'VAR'):
                parse_node_tree(' '.join(self.tokens[start:self.position]))
            else:
                schema = _NATIVE_FIELDS.get(tag)
                if tag == 'RANGETBLENTRY':
                    kind = fields.get('rtekind')
                    _require(type(kind) is int and kind in _RTE_VARIANTS, '未知 RTE 类型')
                    schema = _RTE_COMMON + ' ' + _RTE_VARIANTS[int(str(kind))]
                _require(schema is not None and set(fields) == set(str(schema).split()), '未知/缺少节点字段 ' + tag)
                scalar._field_types(fields)
                for name in ('jointype', 'joinmergedcols', 'ctelevelsup', 'ctematerialized', 'cterefcount', 'subLinkType', 'subLinkId'):
                    if name in fields:
                        _number(fields[name])
                for name in ('self_reference', 'cterecursive', 'isNatural', 'recursive'):
                    if name in fields:
                        _require(type(fields[name]) is bool, '关系字段必须为 boolean: ' + name)
            return {'tag': tag, 'fields': fields}
        if token in ('(', '['):
            closer = ')' if token == '(' else ']'
            items: list[JsonValue] = []
            while self.peek() != closer:
                items.append(self.value(depth + 1))
            self.take()
            return items
        _require(token not in ('}', ')', ']') and not token.startswith(':'), '非法树值')
        if token == '<>':
            return None
        if token in ('true', 'false'):
            return token == 'true'
        if _INTEGER.fullmatch(token):
            number = int(token)
            _require(-(1 << 63) <= number < (1 << 64), '整数越界')
            return number
        if token.startswith('"'):
            _require(token.endswith('"'), '引号截断')
            token = token[1:-1]
        return re.sub(r'\\(.)', r'\1', token, flags=re.DOTALL)


def parse_relational_tree(raw: str) -> JsonValue:
    """参数为 PG16.14 非 pretty 完整诊断；返回保留字段的关系树；未知、截断、尾随、超限抛 ValueError。"""
    _require(bool(raw) and len(raw.encode()) <= _MAX_BYTES and '\x00' not in raw, '树大小/NUL')
    tokens = tuple(match.group() for match in _TOKEN.finditer(raw))
    _require(len(tokens) <= _MAX_TOKENS, 'token 超限')
    reader = _Reader(tokens)
    value = reader.value()
    _require(reader.position == len(tokens), '尾随树')
    return value


def _fields(value: JsonValue, tag: str) -> dict[str, JsonValue]:
    """参数为节点和预期标签；返回字段；形状不符抛 ValueError。"""
    node = record(value)
    _require(set(node) == {'tag', 'fields'} and node['tag'] == tag, '预期节点 ' + tag)
    return record(node['fields'])


def _items(value: JsonValue) -> list[JsonValue]:
    """参数为可空列表；返回显式列表；非列表抛 ValueError。"""
    return [] if value is None else array(value)


def _number(value: JsonValue) -> int:
    """参数为 JSON 整数；返回原整数；布尔或其它类型抛 ValueError。"""
    _require(type(value) is int, '需要整数')
    return int(str(value))


def _vector(value: JsonValue, prefix: str) -> tuple[int, ...]:
    """参数为带类型前缀的原生列表；返回全部整数；前缀或值不符抛 ValueError。"""
    items = array(value)
    _require(bool(items) and items[0] == prefix, '类型向量前缀')
    return tuple(_number(item) for item in items[1:])


def _columns(fields: dict[str, JsonValue]) -> tuple[int, ...]:
    """参数为 VALUES/CTE 列描述；返回闭域列 OID；typmod/collation/用户类型抛 ValueError。"""
    types = _vector(fields['coltypes'], 'o')
    _require(bool(types) and set(types) <= _SCALAR_TYPES, '列类型未证')
    _require(_vector(fields['coltypmods'], 'i') == (-1,) * len(types) and _vector(fields['colcollations'], 'o') == (0,) * len(types), '列 typmod/collation 未证')
    return types


def _expr(value: JsonValue, scopes: tuple[dict[str, JsonValue], ...], request: BodyInput) -> int:
    """参数为表达式、由内至外 Query 作用域和请求；返回类型；未证调用、列绑定或层级抛 ValueError。"""
    node = record(value)
    tag = node['tag']
    fields = record(node['fields'])
    if tag == 'CONST':
        oid = _number(fields['consttype'])
        _require(oid in (_BOOL, _INT4) and fields['consttypmod'] == -1 and fields['constcollid'] == 0 and fields['constbyval'] is True and fields['constisnull'] is False and fields['constlen'] == (1 if oid == _BOOL else 4), '常量类型未证')
        return oid
    if tag == 'PARAM':
        index = _number(fields['paramid'])
        _require(fields['paramkind'] == 0 and 1 <= index <= len(request.abi.parameter_types), '外部参数越界')
        identity = request.abi.parameter_types[index - 1]
        _require(fields['paramtype'] == identity.oid and fields['paramtypmod'] == -1 and fields['paramcollid'] == 0, '参数类型不符')
        return identity.oid
    if tag == 'VAR':
        level = _number(fields['varlevelsup'])
        _require(0 <= level < len(scopes), '相关层级越界')
        rte_index, column = _number(fields['varno']), _number(fields['varattno'])
        rtable = _items(scopes[level]['rtable'])
        _require(1 <= rte_index <= len(rtable) and column > 0, 'VAR 关系/列越界或整行')
        types = _rte_columns(_fields(rtable[rte_index - 1], 'RANGETBLENTRY'), scopes[level:], request)
        _require(column <= len(types) and fields['vartype'] == types[column - 1] and fields['vartypmod'] == -1 and fields['varcollid'] == 0 and fields['varnullingrels'] == ['b'], 'VAR 列类型/nullingrels 不符')
        _require(fields['varnosyn'] == rte_index and fields['varattnosyn'] == column, 'VAR 语法绑定不符')
        return types[column - 1]
    if tag == 'SUBLINK':
        _require(fields['subLinkType'] in (0, 4) and fields['subLinkId'] == 0 and fields['testexpr'] is None and fields['operName'] is None, '非存在性/标量 SubLink')
        columns = _query(fields['subselect'], scopes, request)
        _require(fields['subLinkType'] == 0 or len(columns) == 1, '标量子查询必须单列')
        # EXPR_SUBLINK 保留 PG 的零行 NULL/多行 21000 语义；此处不执行、不假设唯一行。
        return _BOOL if fields['subLinkType'] == 0 else columns[0]
    _deny('未证表达式 ' + str(tag))


def _rte_columns(fields: dict[str, JsonValue], scopes: tuple[dict[str, JsonValue], ...], request: BodyInput) -> tuple[int, ...]:
    """参数为 RTE、当前层级和请求；返回列描述；物理关系/重写/递归/未证类型抛 ValueError。"""
    kind = fields['rtekind']
    if kind == 1:
        _require(fields['security_barrier'] is False and fields['relid'] == 0 and fields['relkind'] is None and fields['rellockmode'] == 0 and fields['perminfoindex'] == 0, '子查询 RTE 安全属性')
        return _query(fields['subquery'], scopes, request)
    if kind == 5:
        columns = _columns(fields)
        for row in array(fields['values_lists']):
            _require(tuple(_expr(item, scopes, request) for item in array(row)) == columns, 'VALUES 列类型不符')
        return columns
    if kind == 6:
        _require(fields['self_reference'] is False, '递归 CTE 未证')
        level = _number(fields['ctelevelsup'])
        _require(0 <= level < len(scopes), 'CTE 层级越界')
        matches = [record(record(item)['fields']) for item in _items(scopes[level]['cteList']) if record(record(item)['fields'])['ctename'] == fields['ctename']]
        _require(len(matches) == 1, 'CTE 名称绑定不符')
        types = _query(matches[0]['ctequery'], scopes[level:], request)
        _require(types == _columns(fields), 'CTE 列描述不符')
        return types
    if kind == 2:
        _require(fields['jointype'] == 0 and fields['joinmergedcols'] == 0 and fields['join_using_alias'] is None, '合并/外连接未证')
        return tuple(_expr(item, scopes, request) for item in array(fields['joinaliasvars']))
    _deny('物理关系无可信图前驱认证接口；RLS/一般重写未证')


def _from(value: JsonValue, scopes: tuple[dict[str, JsonValue], ...], request: BodyInput) -> None:
    """参数为 FROM 树、作用域和请求；返回无；非内连接、错误 RTE 或非 bool 条件抛 ValueError。"""
    node = record(value)
    tag = node['tag']
    fields = record(node['fields'])
    if tag == 'RANGETBLREF':
        _require(1 <= _number(fields['rtindex']) <= len(_items(scopes[0]['rtable'])), 'FROM RTE 越界')
        return
    _require(tag == 'JOINEXPR' and fields['jointype'] == 0 and fields['isNatural'] is False and fields['usingClause'] is None and fields['join_using_alias'] is None, 'JOIN 类别未证')
    _from(fields['larg'], scopes, request)
    _from(fields['rarg'], scopes, request)
    if fields['quals'] is not None:
        _require(_expr(fields['quals'], scopes, request) == _BOOL, 'JOIN 条件非 bool')
    index = _number(fields['rtindex'])
    rtable = _items(scopes[0]['rtable'])
    _require(1 <= index <= len(rtable) and _fields(rtable[index - 1], 'RANGETBLENTRY')['rtekind'] == 2, 'JOIN RTE 映射')


def _query(value: JsonValue, parents: tuple[dict[str, JsonValue], ...], request: BodyInput) -> tuple[int, ...]:
    """参数为完整 Query、祖先层级与请求；返回全部目标列类型；未覆盖字段/关系/权限抛 ValueError。"""
    _require(len(parents) <= _MAX_DEPTH, 'Query 层级超限')
    fields = _fields(value, 'QUERY')
    for name in scalar._QUERY_FALSE:
        if name != 'hasSubLinks':
            _require(fields[name] is False, 'RLS/重写或 Query 标志未证: ' + name)
    for name in scalar._QUERY_NULL:
        if name != 'cteList':
            _require(fields[name] is None, 'Query 字段未证: ' + name)
    _require(all(fields[name] == 0 for name in scalar._QUERY_ZERO) and fields['commandType'] == 1 and fields['resultRelation'] == 0 and fields['utilityStmt'] is None and fields['rteperminfos'] is None, 'SELECT 权限/命令形状未证')
    scopes = (fields,) + parents
    for cte_value in _items(fields['cteList']):
        cte = _fields(cte_value, 'COMMONTABLEEXPR')
        _require(cte['cterecursive'] is False and cte['search_clause'] is None and cte['cycle_clause'] is None and cte['ctematerialized'] in (0, 1, 2), '递归/SEARCH/CYCLE 未证')
        columns = _query(cte['ctequery'], scopes, request)
        _require(_vector(cte['ctecoltypes'], 'o') == columns and _vector(cte['ctecoltypmods'], 'i') == (-1,) * len(columns) and _vector(cte['ctecolcollations'], 'o') == (0,) * len(columns), 'CTE 输出描述不符')
    for entry in _items(fields['rtable']):
        rte = _fields(entry, 'RANGETBLENTRY')
        _require(rte['securityQuals'] is None and rte['inh'] is False and type(rte['lateral']) is bool and type(rte['inFromCl']) is bool, 'RTE 权限/RLS/继承未证')
        columns = _rte_columns(rte, scopes, request)
        alias = _fields(rte['eref'], 'ALIAS')
        _require(len(array(alias['colnames'])) == len(columns), '别名列描述不符')
    jointree = _fields(fields['jointree'], 'FROMEXPR')
    for child in _items(jointree['fromlist']):
        _from(child, scopes, request)
    if jointree['quals'] is not None:
        _require(_expr(jointree['quals'], scopes, request) == _BOOL, 'WHERE 非 bool')
    columns_out: list[int] = []
    for index, entry in enumerate(array(fields['targetList']), 1):
        target = _fields(entry, 'TARGETENTRY')
        _require(target['resno'] == index and target['resjunk'] is False and target['ressortgroupref'] == 0 and target['resorigtbl'] == 0 and target['resorigcol'] == 0, '目标列序号/junk/来源未证')
        columns_out.append(_expr(target['expr'], scopes, request))
    _require(bool(columns_out), '空目标列表')
    return tuple(columns_out)


_RAW_TAGS = {**scalar._RAW_TAGS, **{name: name.upper() for name in _RAW_FIELDS}}
_RAW_DEFAULTS: dict[str, JsonValue] = {
    **scalar._RAW_DEFAULTS, 'jointype': 0, 'rtindex': 0, 'ctematerialized': 0,
    'cterefcount': 0, 'subLinkType': 0, 'subLinkId': 0,
}
_RAW_FALSE = scalar._RAW_FALSE | frozenset(('lateral', 'recursive', 'cterecursive', 'isNatural'))
_RAW_EMBEDDED = {**scalar._RAW_EMBEDDED, 'alias': 'Alias', 'withClause': 'WithClause', 'join_using_alias': 'Alias'}
_RAW_ENUMS = {**scalar._RAW_ENUMS, 'JOIN_INNER': 0, 'CTEMaterializeDefault': 0,
    'CTEMaterializeAlways': 1, 'CTEMaterializeNever': 2, 'EXISTS_SUBLINK': 0, 'EXPR_SUBLINK': 4}


def _raw_dump(value: JsonValue, quoted: bool = False) -> str:
    """参数为 raw AST 及字符串标志；返回 PG16 关系 utility 正向模型；未知字段/枚举抛 ValueError。"""
    if not isinstance(value, (dict, list)):
        return scalar._raw_dump(value, quoted)
    if isinstance(value, list):
        return '(' + ' '.join(_raw_dump(child) for child in value) + ')' if value else '<>'
    _require(len(value) == 1, 'raw 模型封装')
    kind = next(iter(value))
    fields = record(value[kind])
    if kind in ('String', 'Integer', 'Boolean'):
        return scalar._raw_dump(value)
    if kind == 'List':
        return _raw_dump(fields['items'])
    if kind == 'A_Const':
        keys = set(fields) - {'location'}
        _require(keys in ({'ival'}, {'sval'}, {'boolval'}), 'raw 常量模型')
        key = next(iter(keys))
        item = record(fields[key]).get(key, False if key == 'boolval' else 0)
        # nodeToString 的 Boolean Value 以 true/false 输出，保留原常量类型。
        return '{A_CONST :val ' + _raw_dump(item, key == 'sval') + ' :location ' + str(fields['location']) + '}'
    _require(kind in _RAW_TAGS, 'raw 模型标签 ' + kind)
    tag = _RAW_TAGS[kind]
    schema = _NATIVE_FIELDS[tag].split()
    _require(set(fields) <= set(schema), 'raw 模型字段 ' + kind)
    parts: list[str] = []
    for name in schema:
        child: JsonValue = fields.get(name, False if name in _RAW_FALSE else _RAW_DEFAULTS.get(name))
        # pglast 的 protobuf JSON 省略 false；ONLY 的 inh 不得套用旧的 true 默认值。
        if kind == 'RangeVar' and name == 'inh':
            child = fields.get(name, False)
        if name in _RAW_EMBEDDED and child is not None:
            child = {_RAW_EMBEDDED[name]: child}
        if isinstance(child, str) and name in ('mode', 'defaction', 'kind', 'limitOption', 'op', 'override', 'jointype', 'ctematerialized', 'subLinkType'):
            _require(child in _RAW_ENUMS, 'raw 模型枚举')
            child = _RAW_ENUMS[child]
        parts.append(':' + name + ' ' + _raw_dump(child))
    return '{' + tag + ' ' + ' '.join(parts) + '}'


def _utility_dump(statement: str) -> str:
    """参数为单条 CREATE/PREPARE；返回 utility Query 的完整原文模型；未知 AST 抛 ValueError。"""
    document = record(json.loads(parse_sql_json(statement)))
    raw = record(scalar._one(document['stmts']))
    fields: dict[str, JsonValue] = {name: None for name in scalar._QUERY_ORDER}
    fields.update({name: False for name in scalar._QUERY_FALSE})
    fields.update({name: 0 for name in scalar._QUERY_ZERO})
    fields.update({'commandType': 6, 'canSetTag': True, 'resultRelation': 0,
        'stmt_location': raw.get('stmt_location', 0), 'stmt_len': raw.get('stmt_len', 0)})
    return '{QUERY ' + ' '.join(':' + name + ' ' +
        (_raw_dump(raw['stmt']) if name == 'utilityStmt' else _raw_dump(fields[name]))
        for name in scalar._QUERY_ORDER) + '}'


def _checked(capture: StatementCapture, request: BodyInput, statement: str) -> tuple[tuple[str, ...], tuple[str, ...], JsonValue, JsonValue]:
    """参数为原桥回执、请求与命令；返回两阶段原字节与正文树；传输/utility 不符抛 ValueError。"""
    env = request.environment
    _require((capture.backend_pid, capture.transaction_id, capture.statement_sha256) == (env.backend_pid, env.transaction_id, sha256(statement.encode()).hexdigest()), '回执身份漂移')
    _require(tuple(n.message for n in capture.notices) == ('parse tree:', 'rewritten parse tree:') * 2 and all(n.state == '00000' for n in capture.notices), '诊断数量/顺序/状态')
    model = _utility_dump(statement)
    _require(capture.notices[0].detail == scalar._format_dump(model) and capture.notices[1].detail == scalar._format_dump('(' + model + ')'), 'utility 原文序列化不符')
    original = parse_relational_tree(capture.notices[2].detail)
    rewritten = scalar._one(parse_relational_tree(capture.notices[3].detail))
    _require(scalar._normalized(original) == scalar._normalized(rewritten), 'RLS/一般重写改变 Query，不可证')
    return (capture.notices[0].detail, capture.notices[2].detail), (capture.notices[1].detail, capture.notices[3].detail), original, rewritten


def _bound_paths(value: JsonValue, native: JsonValue, path: str,
                 query: dict[str, JsonValue]) -> tuple[str, ...]:
    """参数为 raw 子树、对应绑定子树、路径与 Query；返回逐 raw 节点路径；映射缺失抛 ValueError。

    ColumnRef 的 String 拼写被 PG 消去，映射到完整已验 VAR；不捏造不存在的名称字段。
    """
    result: list[str] = []
    if isinstance(value, list):
        children = array(native)
        _require(len(value) == len(children), '源/绑定列表长度不符')
        for index, child in enumerate(value):
            result.extend(_bound_paths(child, children[index], path + f'[{index}]', query))
    elif isinstance(value, dict):
        _require(len(value) == 1, '源映射节点封装')
        kind = next(iter(value))
        raw = record(value[kind])
        node = record(native) if isinstance(native, dict) else {}
        if kind in ('RangeVar', 'RangeSubselect') and node.get('tag') == 'RANGETBLREF':
            index = _number(record(node['fields'])['rtindex']) - 1
            native = array(query['rtable'])[index]
            # Query 路径从所属 FROM 路径恢复，不从全局同名集合猜测 CTE。
            query_path = path.split('.fields.jointree', 1)[0]
            path = query_path + f'.fields.rtable[{index}]'
            node = record(native)
        result.append(path)
        if kind in ('String', 'Integer', 'Boolean', 'A_Const', 'ParamRef'):
            return tuple(result)
        if kind == 'ColumnRef':
            _fields(native, 'VAR')
            for child in array(raw['fields']):
                result.extend(_bound_paths(child, native, path, query))
            return tuple(result)
        fields = record(node['fields']) if kind != 'List' else {}
        if kind == 'SelectStmt':
            query = _fields(native, 'QUERY')
        for name, child in raw.items():
            if not isinstance(child, (dict, list)):
                continue
            if kind == 'SelectStmt' and name == 'withClause':
                clause = record(child)
                result.append(path + '.fields.cteList')
                result.extend(_bound_paths(clause['ctes'], query['cteList'], path + '.fields.cteList', query))
                continue
            if kind == 'SelectStmt' and name == 'fromClause':
                result.extend(_bound_paths(child, _fields(query['jointree'], 'FROMEXPR')['fromlist'], path + '.fields.jointree.fields.fromlist', query))
                continue
            if kind == 'SelectStmt' and name == 'whereClause':
                result.extend(_bound_paths(child, _fields(query['jointree'], 'FROMEXPR')['quals'], path + '.fields.jointree.fields.quals', query))
                continue
            if kind == 'SelectStmt' and name == 'valuesLists':
                entries = array(query['rtable'])
                indexes = [i for i, entry in enumerate(entries) if _fields(entry, 'RANGETBLENTRY')['rtekind'] == 5]
                _require(len(indexes) == 1, 'VALUES 源映射')
                index = indexes[0]
                rows = _fields(entries[index], 'RANGETBLENTRY')['values_lists']
                # raw List 节点映射到真实 values_lists 的逐行列表。
                for row_index, row in enumerate(array(child)):
                    result.extend(_bound_paths(row, array(rows)[row_index], path + f'.fields.rtable[{index}].fields.values_lists[{row_index}]', query))
                continue
            if kind == 'List':
                _require(name == 'items', 'List 映射字段')
                result.extend(_bound_paths(child, native, path, query))
                continue
            if name in ('alias', 'join_using_alias'):
                # Alias 在 pglast 中是内嵌字段，没有额外 raw Alias 标签。
                alias = _fields(fields[name], 'ALIAS')
                result.append(path + '.fields.' + name)
                raw_alias = record(child)
                if 'colnames' in raw_alias:
                    result.extend(_bound_paths(raw_alias['colnames'], alias['colnames'], path + '.fields.' + name + '.fields.colnames', query))
                continue
            mapped = 'expr' if kind == 'ResTarget' and name == 'val' else name
            _require(mapped in fields, '源字段无绑定映射: ' + kind + '.' + name)
            result.extend(_bound_paths(child, fields[mapped], path + '.fields.' + mapped, query))
    return tuple(result)


def _coverage(request: BodyInput, tree: JsonValue) -> tuple[NodeCoverage, ...]:
    """参数为请求与已验证的原 Query；返回逐节点三阶段真实路径；长度/源映射不符抛 ValueError。"""
    raw = parse_statement(request.body_span.extract(request.source))
    paths = _bound_paths(raw, tree, '', _fields(tree, 'QUERY'))
    _require(len(paths) == len(request.expected_nodes), '逐节点绑定映射未穷尽')
    return tuple(NodeCoverage(kind, span,
        ('parse.trees[1]' + path, 'rewrite.trees[1][0]' + path, 'shadow.trees[1]' + path), None)
        for (kind, span), path in zip(request.expected_nodes, paths, strict=True))


def _refused(request: BodyInput, reason: str, evidence: tuple[TreeEvidence, ...] = ()) -> BodyAnalysisResult:
    """参数为请求、原因与已取得证据；返回冻结契约拒绝；无预期异常。"""
    return BodyAnalysisResult(False, '0A000', RejectionCode.COMPLETE, reason,
        tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes), evidence,
        ReturnConversionEvidence('relational-unproved', False, reason, (), ()))


def bind_relation(connection: PGConnection, predecessors: TrustedPredecessors, consumer: str,
                  oid: int) -> tuple[TrustedObject, tuple[int, ...]]:
    """参数为原连接、能力、消费者及实际 relid；返回来源及完整正列类型；RLS/view/继承/列或权限未证拒绝。"""
    registry = scalar.trusted_registry(connection, predecessors)
    registered = registry.authenticate(consumer, (_RELATION_CLASS, oid, 0))
    fields = record(json.loads(registered.image))
    scalar._require(fields["relkind"] == "r" and fields["relpersistence"] == "p"
        and fields["relrowsecurity"] is False and fields["relforcerowsecurity"] is False
        and fields["relhasrules"] is False and fields["relispartition"] is False, "关系 RLS/view/rule/分区未证")
    scalar._require(scalar._row(connection, f"SELECT (NOT EXISTS(SELECT FROM pg_inherits WHERE inhrelid={oid} OR inhparent={oid}))::text,has_table_privilege(current_user,{oid},'SELECT')::text") == ("true", "true"), "继承或 SELECT 权限未证")
    rows = array(json.loads(scalar._row(connection, f"SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY attnum),'[]')::text FROM pg_attribute a WHERE attrelid={oid} AND attnum>0")[0]))
    columns: list[int] = []
    for index, value in enumerate(rows, 1):
        column = record(value)
        oid_type = int(str(column["atttypid"]))
        scalar._require(column["attnum"] == index and column["attisdropped"] is False
            and column["atttypmod"] == -1 and column["attcollation"] == "0"
            and oid_type in _SCALAR_TYPES, "关系列描述未证")
        columns.append(oid_type)
    scalar._require(bool(columns), "空关系描述")
    return registered, tuple(columns)


def _physical_query(connection: PGConnection, tree: JsonValue, request: BodyInput,
                   predecessors: TrustedPredecessors, consumer: str) -> tuple[int, ...]:
    """参数为完整原关系树与可信上下文；返回单表列投影类型；任何未证字段/权限/重写抛 ValueError。"""
    query = _fields(tree, "QUERY")
    for name in scalar._QUERY_FALSE:
        scalar._require(query[name] is False, "物理关系 Query 标志未证: " + name)
    for name in scalar._QUERY_NULL:
        scalar._require(query[name] is None, "物理关系 Query 字段未证: " + name)
    scalar._require(all(query[name] == 0 for name in scalar._QUERY_ZERO) and query["commandType"] == 1
        and query["resultRelation"] == 0 and query["utilityStmt"] is None, "非 SELECT 或命令描述")
    rte = _fields(scalar._one(query["rtable"]), "RANGETBLENTRY")
    oid = _number(rte["relid"])
    _, columns = bind_relation(connection, predecessors, consumer, oid)
    scalar._require(rte["rtekind"] == 0 and rte["relkind"] == "r" and rte["rellockmode"] == 1
        and rte["tablesample"] is None and rte["perminfoindex"] == 1
        and rte["lateral"] is False and rte["inh"] is False and rte["inFromCl"] is True
        and rte["securityQuals"] is None, "单表 RTE 描述未证；必须 ONLY")
    aliases = _fields(rte["eref"], "ALIAS")
    scalar._require(len(array(aliases["colnames"])) == len(columns), "列别名数量")
    target = _fields(scalar._one(query["targetList"]), "TARGETENTRY")
    var = _fields(target["expr"], "VAR")
    column = _number(var["varattno"])
    scalar._require(1 <= column <= len(columns) and var["varno"] == var["varnosyn"] == 1
        and var["varattnosyn"] == column and var["varlevelsup"] == 0 and var["varnullingrels"] == ["b"]
        and var["vartype"] == columns[column - 1] == request.abi.result.oid
        and var["vartypmod"] == -1 and var["varcollid"] == 0, "列绑定/返回类型未证")
    scalar._require(target["resno"] == 1 and target["resjunk"] is False and target["ressortgroupref"] == 0
        and target["resorigtbl"] == oid and target["resorigcol"] == column, "目标列来源未证")
    permission = _fields(scalar._one(query["rteperminfos"]), "RTEPERMISSIONINFO")
    scalar._require(permission == {"relid": oid, "inh": False, "requiredPerms": 2, "checkAsUser": 0,
        "selectedCols": ["b", column + 7], "insertedCols": ["b"], "updatedCols": ["b"]}, "完整 SELECT 权限位图未证")
    jointree = _fields(query["jointree"], "FROMEXPR")
    scalar._require(jointree["quals"] is None and _fields(scalar._one(jointree["fromlist"]), "RANGETBLREF") == {"rtindex": 1}, "仅单表投影")
    return (columns[column - 1],)


def analyze_sql_body(connection: PGConnection, request: BodyInput, *,
                     predecessors: TrustedPredecessors | None = None, consumer: str = "") -> BodyAnalysisResult:
    """参数为原根独占连接、冻结请求、可选来源能力及消费者步骤；返回闭域关系证明或明确拒绝；原生 PG 错误原样传播。

    不执行正文。原 CREATE 与单独 PREPARE 同源比较；只接受单标量同型返回。
    有登记能力时仅增加 ONLY 单普通表整数列投影；catalog/temp、RLS 和一般重写仍拒绝。
    """
    request.validate()
    try:
        body = request.body_span.extract(request.source)
        references = base_relations(body)
        if predecessors is not None:
            scalar.trusted_registry(connection, predecessors)
            _require(bool(consumer), "可信前驱缺消费者步骤")
        if references and predecessors is None:
            addresses = {p.object_oid for p in request.predecessors if p.class_oid == _RELATION_CLASS}
            _deny('物理关系 ' + repr(references) + (' 无可信来源认证；receipt/installed 不能验真' if addresses else ' 缺图内已认证前驱；禁止目录存在即放行'))
        _require(not request.predecessors, '非空前驱来源未认证')
        _require(not request.abi.returns_set and not request.abi.table_columns and not request.abi.polymorphic, '集合/TABLE/复合/多态返回未证')
        _require(request.abi.result.oid in _SCALAR_TYPES and all(t.oid in _SCALAR_TYPES for t in request.abi.parameter_types), '用户/非闭域 ABI 类型未证')
        for identity in (request.abi.result,) + request.abi.parameter_types:
            scalar._sql_type(identity)
        nodes = source_nodes(request.source, request.body_span)
        _require(nodes == request.expected_nodes, '源节点覆盖清单不符')
        _require(request.environment.search_path == 'pg_catalog, pg_temp', 'search_path 必须为 pg_catalog,pg_temp')
        scalar._raw_header(request)
        if references:
            _require(predecessors is not None and len(references) == 1 and references[0][0] is not None,
                "可信关系仅支持一个限定物理关系")
            assert predecessors is not None
            name = ".".join(part for part in references[0] if part is not None)
            oid = int(scalar._row(connection, sql.SQL("SELECT {}::regclass::oid::text").format(sql.Literal(name)).as_string(connection))[0])
            bind_relation(connection, predecessors, consumer, oid)
    except ValueError as error:
        return _refused(request, str(error))
    registry = scalar.trusted_registry(connection, predecessors) if predecessors is not None else None
    scalar._environment(connection, request, predecessors)
    before = scalar._snapshot(connection)
    token = 'q60_rel_' + uuid4().hex
    evidence: list[TreeEvidence] = []
    connection.execute(sql.SQL('SAVEPOINT {}').format(sql.Identifier(token)))
    try:
        original = request.source.decode()
        capture = scalar._capture(connection, original)
        parsed, rewritten, tree, _ = _checked(capture, request, original)
        columns = (_physical_query(connection, tree, request, predecessors, consumer)
                   if references and predecessors is not None else _query(tree, (), request))
        _require(columns == (request.abi.result.oid,), '返回赋值仅支持单列同型，转换/多列 ABI 未证')
        oid = scalar._created(connection, request, before)
        for stage, trees in ((EvidenceStage.PARSE, parsed), (EvidenceStage.REWRITE, rewritten)):
            evidence.append(TreeEvidence(stage, request.environment.backend_pid, request.environment.transaction_id,
                capture.statement_sha256, oid, request.source_sha256, trees))
        # 独立 PREPARE 不提供返回上下文，排除 contextual typing；不执行准备语句。
        types = tuple(scalar._sql_type(t) for t in request.abi.parameter_types)
        parameters = sql.SQL('({})').format(sql.SQL(',').join(types)) if types else sql.SQL('')
        prepared = sql.SQL('PREPARE {}{} AS ').format(sql.Identifier(token), parameters).as_string(connection) + body.decode().rstrip().removesuffix(';')
        helper_before = scalar._snapshot(connection)
        auxiliary = scalar._capture(connection, prepared)
        a_parse, a_rewrite, a_tree, _ = _checked(auxiliary, request, prepared)
        auxiliary_columns = (_physical_query(connection, a_tree, request, predecessors, consumer)
                             if references and predecessors is not None else _query(a_tree, (), request))
        _require(auxiliary_columns == columns and scalar._normalized(tree) == scalar._normalized(a_tree), 'PREPARE 参数/列/绑定树与原函数不等价')
        _require(scalar._snapshot(connection) == helper_before, '辅助分析发生目录差量')
        evidence.append(TreeEvidence(EvidenceStage.SHADOW, request.environment.backend_pid,
            request.environment.transaction_id, auxiliary.statement_sha256, oid, request.source_sha256, a_parse + a_rewrite))
        result = BodyAnalysisResult(True, '00000', None, '关系闭域同型返回已证；未接入安装分派',
            _coverage(request, tree), tuple(evidence),
            ReturnConversionEvidence('relational-same-type', True,
                'PG16.14 scalar/base 同型返回无需赋值转换；PREPARE 完整源树同源；保留 EXISTS/标量子查询基数语义', (), tuple(evidence)))
    except ValueError as error:
        result = _refused(request, str(error), tuple(evidence))
    finally:
        if registry is not None:
            registry.invalidate_subtransaction()
        connection.execute(sql.SQL('ROLLBACK TO SAVEPOINT {}').format(sql.Identifier(token)))
        connection.execute(sql.SQL('RELEASE SAVEPOINT {}').format(sql.Identifier(token)))
        exists = scalar._row(connection, sql.SQL('SELECT count(*)::text FROM pg_prepared_statements WHERE name={}').format(sql.Literal(token)).as_string(connection))[0]
        if exists != '0':
            connection.execute(sql.SQL('DEALLOCATE {}').format(sql.Identifier(token)))
        _require(scalar._snapshot(connection) == before, '回滚目录差量非零')
    scalar._environment(connection, request, predecessors)
    return result
