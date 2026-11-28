"""执行器私有同根来源账本；只从真实验后产出登记，不从 JSON 恢复权威。

子事务回滚保守撤销所有登记，包含回滚前曾被替换又恢复的旧对象。
端点目录比较只是额外漂移门禁；历史权威来自独占执行器与显式生命周期。
"""

from dataclasses import replace
from hashlib import sha256
from hmac import digest, compare_digest
import json
from secrets import token_bytes

from psycopg import Connection as DriverConnection
from psycopg.pq import TransactionStatus
from sqlalchemy import Connection, event

from dayu.investment.domain.evidence import JsonValue
from utils.q60_body_contract import TrustedObject
from utils.q60_body_pg_analysis import PGConnection, _identity, _row
from utils.q60_pg16_ast import array, record

_PROC = 1255
_RELATION = 1259
_CATALOGS = ((_PROC, "routines"), (_RELATION, "relations"))
_CATALOG_NAMES = {_PROC: "pg_proc", _RELATION: "pg_class"}
_OWNER_FIELDS = {_PROC: "proowner", _RELATION: "relowner"}
_ACL_FIELDS = {_PROC: "proacl", _RELATION: "relacl"}
_DENIED = "Q60_PROVENANCE_REJECTED:"
_SEAL_KEY_BYTES = 32


def _require(condition: bool, reason: str) -> None:
    """参数为条件和原因；返回无；条件不满足抛 ValueError。"""
    if not condition:
        raise ValueError(_DENIED + reason)


def _raw_connection(connection: Connection) -> PGConnection:
    """参数为独占 SQLAlchemy 原根连接；返回同一 psycopg 驱动；其它驱动抛 ValueError。"""
    driver = connection.connection.driver_connection
    _require(isinstance(driver, DriverConnection), "psycopg 原连接缺失")
    assert isinstance(driver, DriverConnection)
    return driver


def _image(connection: PGConnection, address: tuple[int, int, int]) -> tuple[str, str, int, str, str]:
    """参数为原连接与地址；返回完整行、签名、owner、ACL和双向依赖；未知类/子地址/缺对象抛 ValueError。"""
    classid, oid, subid = address
    _require(classid in _CATALOG_NAMES and oid > 0 and subid == 0, "未证对象地址")
    catalog = _CATALOG_NAMES[classid]
    query = f"SELECT to_jsonb(c)::text FROM pg_catalog.{catalog} c WHERE oid={oid}"
    row = _row(connection, query)[0]
    fields = record(json.loads(row))
    signature = _row(connection, f"SELECT identity FROM pg_catalog.pg_identify_object({classid},{oid},0)")[0]
    owner = int(str(fields[_OWNER_FIELDS[classid]]))
    acl = json.dumps(fields[_ACL_FIELDS[classid]], sort_keys=True)
    # 本地及共享、出入双向依赖均保留原行；目录摘要不代替历史治理。
    dependencies = _row(connection, f"""SELECT jsonb_build_array(
        (SELECT coalesce(jsonb_agg(to_jsonb(d) ORDER BY to_jsonb(d)::text),'[]') FROM pg_catalog.pg_depend d
         WHERE (classid={classid} AND objid={oid}) OR (refclassid={classid} AND refobjid={oid})),
        (SELECT coalesce(jsonb_agg(to_jsonb(d) ORDER BY to_jsonb(d)::text),'[]') FROM pg_catalog.pg_shdepend d
         WHERE dbid=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
         AND ((classid={classid} AND objid={oid}) OR (refclassid={classid} AND refobjid={oid}))))::text""")[0]
    if classid == _RELATION:
        related = _row(connection, f"""SELECT jsonb_build_array(
            (SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY attnum),'[]') FROM pg_attribute a WHERE attrelid={oid}),
            (SELECT coalesce(jsonb_agg(to_jsonb(c) ORDER BY c.oid),'[]') FROM pg_constraint c WHERE conrelid={oid}),
            (SELECT coalesce(jsonb_agg(to_jsonb(p) ORDER BY p.oid),'[]') FROM pg_policy p WHERE polrelid={oid}),
            (SELECT coalesce(jsonb_agg(to_jsonb(r) ORDER BY r.oid),'[]') FROM pg_rewrite r WHERE ev_class={oid}),
            (SELECT coalesce(jsonb_agg(to_jsonb(i) ORDER BY indexrelid),'[]') FROM pg_index i WHERE indrelid={oid}))::text""")[0]
        dependencies += "\n" + related
    return row, signature, owner, acl, dependencies


class ProvenanceRegistry:
    """每个真实根唯一的执行器写能力和正文读能力；根结束不可复活。

    这是受信宿主中的能力边界，不是对任意 Python 代码持有原连接的安全沙箱。
    外部报告没有导入接口，正文只拿只读协议；写方法仅由两个执行器调用。
    """

    def __init__(self, connection: Connection, graph: dict[str, JsonValue]) -> None:
        """参数为独占原根及已验证图；建立空账本和事务监听；无根/坏图抛 ValueError。"""
        self._connection = connection
        self._driver = _raw_connection(connection)
        self._root = _identity(self._driver)
        self._transaction = connection.get_transaction()
        _require(self._transaction is not None, "必须持有顶层事务")
        self._graph_bytes = json.dumps(graph, sort_keys=True).encode()
        self._graph = record(json.loads(self._graph_bytes))
        self._records: dict[tuple[int, int, int], TrustedObject] = {}
        self._seals: dict[tuple[int, int, int], bytes] = {}
        self._seal_key = token_bytes(_SEAL_KEY_BYTES)
        self._completed: set[str] = set()
        self._sequence = 0
        self._active = True
        self._step: str | None = None
        self._source = b""
        self._pending: list[tuple[int, int, int]] = []
        self._verified = False
        event.listen(connection, "rollback", self._end)
        event.listen(connection, "commit", self._end)
        event.listen(connection, "rollback_savepoint", self._rollback_savepoint)

    def _check_root(self) -> None:
        """参数无；返回无；物理连接、顶层事务或后端漂移即永久失效并抛 ValueError。"""
        valid = (self._active and not self._connection.closed
                 and self._connection.get_transaction() is self._transaction
                 and self._driver.info.transaction_status is TransactionStatus.INTRANS)
        if not valid:
            self.invalidate_root()
            raise ValueError(_DENIED + "根事务已结束")
        if _identity(self._driver) != self._root:
            self.invalidate_root()
            raise ValueError(_DENIED + "后端/根身份漂移")

    def assert_connection(self, connection: PGConnection) -> None:
        """参数为消费者物理连接；返回无；跨连接消费或非原根抛 ValueError。"""
        self._check_root()
        _require(connection is self._driver, "消费者不是登记的物理连接")

    def _seal(self, registered: TrustedObject) -> bytes:
        """参数为执行器签发的完整版本；返回运行私有认证码；无异常，不对外导出密钥。"""
        return digest(self._seal_key, repr(registered).encode(), "sha256")

    def _end(self, connection: Connection) -> None:
        """参数为结束事务的连接；返回无并永久撤销；无预期异常。"""
        self.invalidate_root()

    def _rollback_savepoint(self, connection: Connection, name: str, context: None) -> None:
        """参数为 SQLAlchemy 回滚事件；返回无；保守撤销全部登记，不按恢复目录复活。"""
        self.invalidate_subtransaction()

    def invalidate_root(self) -> None:
        """参数无；返回无并永久撤销本根全部登记和完成标记；无预期异常。"""
        self._active = False
        self._sequence += 1
        self._records.clear()
        self._seals.clear()
        self._completed.clear()
        self._pending.clear()
        self._verified = False

    def invalidate_subtransaction(self) -> None:
        """参数无；返回无；任意子事务回滚撤销全部旧/新登记，根仍可执行后续已准入步骤。"""
        self._sequence += 1
        self._records.clear()
        self._seals.clear()
        self._pending.clear()
        self._verified = False

    def begin_step(self, step: dict[str, JsonValue], source: bytes) -> None:
        """参数为真实执行步骤及原文；返回无并开始受控转移；未完成转移/源漂移抛 ValueError。"""
        self._check_root()
        _require(self._step is None, "存在未完成步骤")
        identity = step["id"]
        _require(isinstance(identity, str), "步骤身份")
        assert isinstance(identity, str)
        _require(record(step["source_reference"])["sha256"] == sha256(source).hexdigest(), "原文漂移")
        self._sequence += 1
        # 下一步开始前旧版本先重核，漂移即失效，不静默刷新 owner/ACL。
        for address, registered in tuple(self._records.items()):
            _require(address in self._seals and compare_digest(self._seal(registered), self._seals[address]), "登记内容污染")
            current = _image(self._driver, address)
            if current != (registered.image, registered.signature, registered.owner, registered.acl, registered.dependencies):
                del self._records[address]
            else:
                self._records[address] = replace(registered, sequence=self._sequence)
                self._seals[address] = self._seal(self._records[address])
        self._step = identity
        self._source = source
        self._verified = False

    def verified_after(self, before: dict[str, JsonValue], after: dict[str, JsonValue]) -> None:
        """参数仅来自真实类型验后完整前后像；暂存新增地址；无活动步骤/坏目录抛 ValueError。"""
        self._check_root()
        _require(self._step is not None, "没有执行器活动步骤")
        self._pending.clear()
        for classid, key in _CATALOGS:
            old = {str(record(row)["oid"]) for row in array(before[key] or [])}
            for value in array(after[key] or []):
                oid = int(str(record(value)["oid"]))
                if str(oid) not in old:
                    self._pending.append((classid, oid, 0))
        self._verified = True

    def complete_step(self, identity: str) -> None:
        """参数为同一完成控制点的步骤身份；返回无并签发来源版本；无验后/身份漂移抛 ValueError。"""
        self._check_root()
        _require(identity == self._step, "创建步骤未完成或错配")
        _require(self._verified, "缺少真实类型验后产出")
        self._sequence += 1
        self._completed.add(identity)
        # 每次转移后重新核验；合法后续 OWNER/ACL 也只能使旧登记失效。
        for address, registered in tuple(self._records.items()):
            _require(address in self._seals and compare_digest(self._seal(registered), self._seals[address]), "登记内容污染")
            if _image(self._driver, address) != (registered.image, registered.signature, registered.owner, registered.acl, registered.dependencies):
                del self._records[address]
            else:
                self._records[address] = replace(registered, sequence=self._sequence)
        for address in self._pending:
            image, signature, owner, acl, dependencies = _image(self._driver, address)
            self._records[address] = TrustedObject(address, signature, owner, acl, dependencies, image,
                sha256(self._source).hexdigest(), identity, self._sequence)
        self._seals = {address: self._seal(registered) for address, registered in self._records.items()}
        self._pending.clear()
        self._step = None
        self._source = b""

    def authenticate(self, consumer: str, address: tuple[int, int, int]) -> TrustedObject:
        """参数为消费者及地址；返回有效来源版本；无图引用边、未完成/失效/漂移一律拒绝。"""
        self._check_root()
        registered = self._records.get(address)
        _require(registered is not None, "地址未登记或已失效")
        assert registered is not None
        _require(address in self._seals and compare_digest(self._seal(registered), self._seals[address]), "登记内容污染")
        _require(registered.creation_step in self._completed and registered.creation_step != consumer, "未来/未完成创建步骤")
        # 图的对象引用证据必须匹配已登记对象，而非普通 requires 顺序边。
        rows = array(record(self._graph.get("object_reference_evidence", {})).get("provenance", []))
        rows = rows + [dict(record(value), requires=record(value).get("provider"),
                            reference=record(value).get("name"), kind="function_name")
                       for value in array(self._graph.get("body_edges", []))]
        found = False
        for value in rows:
            edge = record(value)
            name = str(edge.get("reference", ""))
            kind = edge.get("kind")
            routine_name = registered.signature.split("(", 1)[0]
            match = (kind in ("function", "function_name") and address[0] == _PROC
                     and (name == registered.signature or name == routine_name
                          or ("." not in name and name == routine_name.rsplit(".", 1)[-1])))
            match = match or (kind == "relation" and address[0] == _RELATION and name == registered.signature)
            if edge.get("consumer") == consumer and edge.get("requires") == registered.creation_step and match:
                found = True
        _require(found, "消费者缺对象引用图边")
        _require(registered.sequence == self._sequence, "受控状态序号过期")
        try:
            current = _image(self._driver, address)
        except ValueError:
            del self._records[address]
            raise
        if current != (registered.image, registered.signature, registered.owner, registered.acl, registered.dependencies):
            del self._records[address]
            raise ValueError(_DENIED + "签名/owner/ACL/依赖漂移")
        return registered
