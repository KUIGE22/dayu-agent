"""只读核验真实 I 已提供的唯一固定 Q01 索引；不创建对象、不收养其它类别或吞重复错误。"""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._f0_outcome_catalog import read_f0_outcome_catalog
from dayu.investment.storage.migrations._f0_outcome_schema import _Q01_DDL
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_index_trigger_policy as index_guard
from utils import q60_pg16_ast as ast
from utils import q60_table_post_create as tables
from utils.build_q60_formal_inputs import read_source
from utils.q60_check_binding_catalog import assert_safe_check_path
from utils.q60_f0_provided_objects import read_f0_index_provenance

_ROOT = Path(__file__).resolve().parents[1]
_IDENTITY = "a015:p2443"
_NAME = "dayu_platform.ix_q1_outcome_readback"
_PARENT = "dayu_platform.agent_run_outcome_commits"
_FUNCTION_OWNER = "dayu_platform_function_owner"
_P1_SOURCE: dict[str, JsonValue] = {
    "asset_bytes": 1412633,
    "asset_sha256": "e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac",
    "kind": "original_byte_selector", "selector": [1112516, 1112937],
    "sha256": "df3d2e5cec6991ba4636b61cf4a307c619dacc4f3df93f04af0c798d8970d131",
    "source": "../full88-native-original-schema-bootstrap-v2-parent-source-20261025/p1.sql",
}
_F0_SQL_SHA = "577ff5cb80b213941615b2cfb1b069b5f55e05938df3bdc499b68816e44d966f"
_REQUIRED = frozenset({"id", "object", "kind", "name", "p1_source", "p1_statement", "f0_provenance", "baseline"})
_CATALOG_CLASS = "1259"
_BINDINGS_SQL = """SELECT pg_catalog.jsonb_build_object(
 'core_namespace',(SELECT pg_catalog.to_jsonb(n) FROM pg_catalog.pg_namespace n WHERE n.nspname='pg_catalog'),
 'method',pg_catalog.to_jsonb(am) OPERATOR(pg_catalog.||) pg_catalog.jsonb_build_object('amhandler',am.amhandler::pg_catalog.oid::pg_catalog.text),
 'handler',pg_catalog.jsonb_build_object('oid',handler.oid::pg_catalog.text,'schema',hn.nspname,'name',handler.proname),
 'opclasses',(SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_object(
    'row',pg_catalog.to_jsonb(oc),'schema',ns.nspname,'family',pg_catalog.to_jsonb(f),'family_schema',fn.nspname)
    ORDER BY oc.oid) FROM pg_catalog.pg_opclass oc JOIN pg_catalog.pg_namespace ns ON ns.oid=oc.opcnamespace
    JOIN pg_catalog.pg_opfamily f ON f.oid=oc.opcfamily JOIN pg_catalog.pg_namespace fn ON fn.oid=f.opfnamespace
    WHERE oc.oid=ANY(i.indclass)),
 'collations',(SELECT COALESCE(pg_catalog.jsonb_agg(pg_catalog.jsonb_build_object('row',pg_catalog.to_jsonb(c),'schema',n.nspname)
    ORDER BY c.oid),'[]'::pg_catalog.jsonb) FROM pg_catalog.pg_collation c
    JOIN pg_catalog.pg_namespace n ON n.oid=c.collnamespace WHERE c.oid=ANY(i.indcollation))
 )::pg_catalog.text FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class r ON r.oid=i.indexrelid
 JOIN pg_catalog.pg_am am ON am.oid=r.relam JOIN pg_catalog.pg_proc handler ON handler.oid=am.amhandler
 JOIN pg_catalog.pg_namespace hn ON hn.oid=handler.pronamespace WHERE i.indexrelid=%(oid)s::pg_catalog.oid"""


def _rows(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为严格目录及字段；返回目录行，null 表示空集合；缺字段或非法形状抛 ValueError。"""
    if key not in document:
        raise ValueError("F0_PROVIDED_FIELD_REQUIRED:" + key)
    value = document[key]
    return [] if value is None else [ast.record(item) for item in ast.array(value)]


def _one(rows: list[dict[str, JsonValue]], key: str, expected: JsonValue) -> dict[str, JsonValue]:
    """参数为目录行、身份字段及期望；返回唯一匹配行；缺失或重复抛 ValueError。"""
    matches = [row for row in rows if row[key] == expected]
    if len(matches) != 1:
        raise ValueError("F0_PROVIDED_UNIQUE_CATALOG_ROW_REQUIRED:" + key)
    return matches[0]


def _oid(value: JsonValue) -> str:
    """参数为真实目录 OID；返回规范十进制字符串；零、布尔或非法表示抛 ValueError。"""
    if type(value) is int and value > 0:
        return str(value)
    if isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0:
        return str(int(value))
    raise ValueError("F0_PROVIDED_OID_REQUIRED")


def _semantic(value: JsonValue) -> JsonValue:
    """参数为原生 AST；返回仅去位置的完整语义树；不折叠字面量、不省略未知字段。"""
    if isinstance(value, dict):
        return {key: _semantic(child) for key, child in value.items() if key != "location"}
    if isinstance(value, list):
        return [_semantic(child) for child in value]
    return value


def _catalog_digest(value: dict[str, JsonValue]) -> str:
    """参数为完整目录；返回规范 JSON SHA256；不可编码值传播异常。"""
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _source_definition(source: bytes) -> index_guard.IndexSource:
    """参数为完整固定 P1 字节；返回成熟编译器的独立索引语义；源漂移或未知语法抛 ValueError。"""
    if sha256(source).hexdigest() != _P1_SOURCE["sha256"]:
        raise ValueError("F0_PROVIDED_P1_SOURCE_DRIFT")
    originals = [sql for sql in _Q01_DDL if sha256(sql.encode()).hexdigest() == _F0_SQL_SHA]
    if len(originals) != 1:
        raise ValueError("F0_PROVIDED_ORIGINAL_F0_SQL_DRIFT")
    original = originals[0].encode()
    if _semantic(ast.parse_statement(source)) != _semantic(ast.parse_statement(original)):
        raise ValueError("F0_PROVIDED_SOURCE_DEFINITION_CONFLICT")
    definition = index_guard._index_source(source)
    if definition.table != _PARENT or definition.table.split(".")[0] + "." + definition.name != _NAME:
        raise ValueError("F0_PROVIDED_SOURCE_IDENTITY_CONFLICT")
    if index_guard._index_source(original) != definition:
        raise ValueError("F0_PROVIDED_MATURE_SOURCE_CONFLICT")
    return definition


def _index_catalog(snapshot: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为可信根或实读全目录；返回目标索引及父对象完整行；不完整或歧义抛 ValueError。"""
    namespace = _one(_rows(snapshot, "namespaces"), "nspname", "dayu_platform")
    relations = [row for row in _rows(snapshot, "relations") if row["relnamespace"] == namespace["oid"]]
    parent = _one(relations, "relname", _PARENT.split(".")[1])
    relation = _one(relations, "relname", _NAME.split(".")[1])
    index = _one(_rows(snapshot, "indexes"), "indexrelid", relation["oid"])
    owner = _one(_rows(snapshot, "roles"), "oid", parent["relowner"])
    attributes = _rows(snapshot, "columns")
    parent_column_rows = sorted(
        [row for row in attributes if row["attrelid"] == parent["oid"]], key=lambda row: int(str(row["attnum"])))
    index_column_rows = sorted(
        [row for row in attributes if row["attrelid"] == relation["oid"]], key=lambda row: int(str(row["attnum"])))
    parent_columns: list[JsonValue] = list(parent_column_rows)
    index_columns: list[JsonValue] = list(index_column_rows)
    dependencies: list[JsonValue] = [row for row in _rows(snapshot, "all_dependencies")
        if (row["classid"] == _CATALOG_CLASS and row["objid"] == relation["oid"])
        or (row["refclassid"] == _CATALOG_CLASS and row["refobjid"] == relation["oid"])]
    shared: list[JsonValue] = [row for row in _rows(snapshot, "shared_dependencies")
        if row["classid"] == _CATALOG_CLASS and row["objid"] == relation["oid"]]
    return {"namespace": namespace, "parent": parent, "relation": relation, "index": index,
            "owner_role": owner, "parent_columns": parent_columns, "index_columns": index_columns,
            "dependencies": dependencies, "shared_dependencies": shared}


def _expected_definition(specification: index_guard.IndexSource, catalog: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为独立源语义和原强准入父列；返回完整源期望；缺列或源能力越界抛 ValueError。"""
    parent = ast.record(catalog["parent"])
    keys: list[JsonValue] = []
    columns = _rows(catalog, "parent_columns")
    for key in specification.keys:
        column = _one(columns, "attname", key.column)
        if column["attisdropped"] is not False or type(column["attnum"]) is not int or column["attnum"] <= 0 or key.opclass is None:
            raise ValueError("F0_PROVIDED_SOURCE_KEY_NOT_SUPPORTED")
        keys.append({"column": key.column, "attnum": column["attnum"], "type_oid": column["atttypid"],
                     "type_modifier": column["atttypmod"], "collation_oid": column["attcollation"],
                     "collation": key.collation, "opclass": key.opclass, "option": key.option})
    return {"name": _NAME, "parent": _PARENT, "parent_oid": parent["oid"], "owner": parent["relowner"],
            "acl": None, "method": "btree", "handler": "pg_catalog.bthandler", "unique": specification.unique,
            "nulls_not_distinct": False, "primary": False, "exclusion": False, "immediate": True,
            "valid": True, "ready": True, "live": True, "clustered": False, "replica_identity": False,
            "check_xmin": False, "predicate": None, "expressions": None, "keys": keys}


def _read_bindings(connection: Connection, oid: str) -> dict[str, JsonValue]:
    """参数为连接及已保护索引 OID；返回命名绑定完整实读行；PG 错误传播，缺行/坏形状抛 ValueError。"""
    raw = connection.exec_driver_sql(_BINDINGS_SQL, {"oid": oid}).scalar_one_or_none()
    if not isinstance(raw, str):
        raise ValueError("F0_PROVIDED_BINDING_CATALOG_REQUIRED")
    value: JsonValue = json.loads(raw)
    return ast.record(value)


def _observed_definition(catalog: dict[str, JsonValue], bindings: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为完整当前行与命名绑定目录；返回实读索引语义；核心绑定、属性或隐式对象越界抛 ValueError。"""
    relation, parent, index = (ast.record(catalog[key]) for key in ("relation", "parent", "index"))
    method, handler, core = (ast.record(bindings[key]) for key in ("method", "handler", "core_namespace"))
    if (relation["relkind"] != "i" or relation["relpersistence"] != "p" or relation["relispartition"] is not False
            or parent["relkind"] != "r" or parent["relpersistence"] != "p" or parent["relispartition"] is not False
            or relation["relowner"] != parent["relowner"] or relation["relnamespace"] != parent["relnamespace"]
            or relation["reltype"] != "0" or relation["reltoastrelid"] != "0" or relation["reloptions"] is not None
            or relation["reltablespace"] != "0" or relation["relrowsecurity"] is not False or relation["relforcerowsecurity"] is not False
            or index["indrelid"] != parent["oid"] or index["indexrelid"] != relation["oid"]
            or method["oid"] != relation["relam"] or method["amtype"] != "i"
            or method["amhandler"] != handler["oid"] or handler["schema"] != "pg_catalog"):
        raise ValueError("F0_PROVIDED_INDEX_OR_METHOD_IDENTITY_CONFLICT")
    opclasses = _rows(bindings, "opclasses")
    collations = _rows(bindings, "collations")
    numbers, classes, collation_ids, options = (ast.array(index[key]) for key in ("indkey", "indclass", "indcollation", "indoption"))
    attributes = _rows(catalog, "index_columns")
    if any(len(values) != index["indnkeyatts"] for values in (numbers, classes, collation_ids, options, attributes)) or index["indnatts"] != index["indnkeyatts"] or relation["relnatts"] != index["indnatts"]:
        raise ValueError("F0_PROVIDED_INDEX_KEY_COUNT_CONFLICT")
    keys: list[JsonValue] = []
    parent_columns = _rows(catalog, "parent_columns")
    for ordinal, (number, class_oid, collation_oid, option, attribute) in enumerate(zip(numbers, classes, collation_ids, options, attributes, strict=True), 1):
        column = _one(parent_columns, "attnum", number)
        matches = [entry for entry in opclasses if ast.record(entry["row"])["oid"] == class_oid]
        if len(matches) != 1:
            raise ValueError("F0_PROVIDED_OPCLASS_BINDING_REQUIRED")
        binding = matches[0]
        opclass, family = ast.record(binding["row"]), ast.record(binding["family"])
        if (binding["schema"] != "pg_catalog" or binding["family_schema"] != "pg_catalog"
                or opclass["opcnamespace"] != core["oid"] or family["opfnamespace"] != core["oid"]
                or opclass["opcowner"] != core["nspowner"] or family["opfowner"] != core["nspowner"]
                or opclass["opcmethod"] != method["oid"] or family["opfmethod"] != method["oid"]
                or opclass["opcfamily"] != family["oid"] or opclass["opcname"] != family["opfname"]
                or opclass["opcdefault"] is not True or opclass["opcintype"] != column["atttypid"] or opclass["opckeytype"] != "0"):
            raise ValueError("F0_PROVIDED_OPCLASS_METADATA_CONFLICT")
        collation: JsonValue = None
        if collation_oid != "0":
            matches_collation = [entry for entry in collations if ast.record(entry["row"])["oid"] == collation_oid]
            if len(matches_collation) != 1 or matches_collation[0]["schema"] != "pg_catalog":
                raise ValueError("F0_PROVIDED_COLLATION_METADATA_CONFLICT")
            row = ast.record(matches_collation[0]["row"])
            if row["collnamespace"] != core["oid"]:
                raise ValueError("F0_PROVIDED_COLLATION_METADATA_CONFLICT")
            collation = "pg_catalog." + str(row["collname"])
        if (attribute["attnum"] != ordinal or attribute["attname"] != column["attname"]
                or attribute["atttypid"] != column["atttypid"] or attribute["atttypmod"] != column["atttypmod"]
                or attribute["attcollation"] != collation_oid or attribute["attisdropped"] is not False
                or attribute["attacl"] is not None or attribute["atthasdef"] is not False
                or attribute["attidentity"] != "" or attribute["attgenerated"] != ""):
            raise ValueError("F0_PROVIDED_INDEX_ATTRIBUTE_CONFLICT")
        keys.append({"column": column["attname"], "attnum": number, "type_oid": column["atttypid"],
                     "type_modifier": column["atttypmod"], "collation_oid": collation_oid,
                     "collation": collation, "opclass": "pg_catalog." + str(opclass["opcname"]), "option": option})
    return {"name": _NAME, "parent": _PARENT, "parent_oid": index["indrelid"], "owner": relation["relowner"],
            "acl": relation["relacl"], "method": method["amname"], "handler": str(handler["schema"]) + "." + str(handler["name"]),
            "unique": index["indisunique"], "nulls_not_distinct": index["indnullsnotdistinct"],
            "primary": index["indisprimary"], "exclusion": index["indisexclusion"], "immediate": index["indimmediate"],
            "valid": index["indisvalid"], "ready": index["indisready"], "live": index["indislive"],
            "clustered": index["indisclustered"], "replica_identity": index["indisreplident"],
            "check_xmin": index["indcheckxmin"], "predicate": index["indpred"], "expressions": index["indexprs"], "keys": keys}


def _verify_source_provenance(source: bytes, provenance: dict[str, JsonValue]) -> index_guard.IndexSource:
    """参数为 P1 原字节及 Parfit 整行；返回独立成熟语义；任何身份、执行链或原字节漂移抛 ValueError。"""
    if (provenance["id"] != _IDENTITY or provenance["object"] != "index:" + _NAME
            or provenance["kind"] != "index" or provenance["name"] != _NAME
            or provenance["p1_source"] != _P1_SOURCE):
        raise ValueError("F0_PROVIDED_IDENTITY_OR_SOURCE_REFERENCE_CONFLICT")
    definition = _source_definition(source)
    statement = ast.record(provenance["p1_statement"])
    if (statement["id"] != _IDENTITY or statement["sql"] != source.decode("utf-8")
            or statement["sha256"] != sha256(source).hexdigest()
            or statement["native_ast"] != ast.parse_statement(source)):
        raise ValueError("F0_PROVIDED_P1_STATEMENT_CONFLICT")
    asset = read_source(_ROOT, _ROOT.parent, str(_P1_SOURCE["source"]))
    if len(asset) != _P1_SOURCE["asset_bytes"] or sha256(asset).hexdigest() != _P1_SOURCE["asset_sha256"]:
        raise ValueError("F0_PROVIDED_P1_ASSET_DRIFT")
    start, end = ast.array(_P1_SOURCE["selector"])
    assert type(start) is int and type(end) is int
    if asset[start:end] != source:
        raise ValueError("F0_PROVIDED_P1_SELECTOR_DRIFT")
    original = read_f0_index_provenance(_ROOT)
    if provenance["f0_provenance"] != original or original["sha256"] != _F0_SQL_SHA:
        raise ValueError("F0_PROVIDED_F0_PROVENANCE_DRIFT")
    if _semantic(statement["native_ast"]) != _semantic(original["native_ast"]):
        raise ValueError("F0_PROVIDED_NATIVE_SOURCE_CONFLICT")
    return definition


def _verify_baseline_identity(provenance: dict[str, JsonValue], catalog: dict[str, JsonValue]) -> None:
    """参数为原真实 I 引用行及完整受保护目录；返回空；来源基线 OID/属主/类别不一致抛 ValueError。"""
    baseline = ast.record(provenance["baseline"])
    relation = ast.record(catalog["relation"])
    if (baseline["kind"] != "index" or baseline["name"] != _NAME or baseline["classid"] != 1259
            or _oid(baseline["oid"]) != _oid(relation["oid"]) or _oid(baseline["owner"]) != _oid(relation["relowner"])):
        raise ValueError("F0_PROVIDED_REAL_I_BASELINE_IDENTITY_CONFLICT")
    row = ast.record(baseline["catalog"])
    if (_oid(row["oid"]) != _oid(relation["oid"]) or _oid(row["owner"]) != _oid(relation["relowner"])
            or row["name"] != _NAME or row["relkind"] != "i" or row["reltype"] != 0
            or row["relispartition"] is not False or row["relrowsecurity"] is not False or row["relforcerowsecurity"] is not False):
        raise ValueError("F0_PROVIDED_REAL_I_BASELINE_FACTS_CONFLICT")


def _verify_mature_descriptor(connection: Connection, protected: dict[str, JsonValue], catalog: dict[str, JsonValue], expected: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为原连接、保护面、目标目录和独立期望；返回原 F0 强描述符证据；不匹配抛原准入异常或 ValueError。"""
    owner = _one(_rows(protected, "roles"), "rolname", _FUNCTION_OWNER)
    descriptor = read_f0_outcome_catalog(connection, int(_oid(owner["oid"])), runtime_grants_applied=True)
    parent = ast.record(catalog["parent"])
    relation = ast.record(catalog["relation"])
    indexes = [index for index in descriptor.indexes if index.name == _NAME.split(".")[1]]
    numbers = tuple(ast.record(key)["attnum"] for key in ast.array(expected["keys"]))
    if (len(indexes) != 1 or indexes[0].oid != int(_oid(relation["oid"]))
            or indexes[0].attribute_numbers != numbers or descriptor.relation_oid != int(_oid(parent["oid"]))
            or descriptor.namespace_oid != int(_oid(parent["relnamespace"]))
            or descriptor.bootstrap_oid != int(_oid(relation["relowner"]))
            or descriptor.function_owner_oid != int(_oid(owner["oid"]))):
        raise ValueError("F0_PROVIDED_MATURE_DESCRIPTOR_CONFLICT")
    return descriptor.receipt_fields()


def verify_f0_provided_index(conn: Connection, witness: MigrationLockWitness, protected: dict[str, JsonValue], source: bytes, provenance: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为安装前原强准入根、独立保护面、固定 P1 字节及完整来源行；返回原样身份和两态只读验收记录。

    仅支持实际命中的 Q01 索引。三项 verified 必须由源、原强准入和完整实读目录共同成立；
    失败返回 f0_definition_conflict，不执行 CREATE/probe/ALTER 或吞重复异常。形状错误及 PG 错误传播；
    正常语义/目录拒绝保留诊断，调用方仍须整根回滚并独立核对全目录。
    """
    if not _REQUIRED <= provenance.keys():
        raise ValueError("F0_PROVIDED_COMPLETE_PROVENANCE_ROW_REQUIRED")
    receipt = deepcopy(provenance)
    receipt.update({"status": "f0_definition_conflict", "definition_verified": False,
                    "catalog_verified": False, "source_provenance_verified": False,
                    "expected": {}, "observed": {}, "strict_I_verified": False,
                    "descriptor_verified": False, "runtime_removed": False,
                    "counts_as_installation_step": False, "installable": False, "live_acl_verified": False})
    try:
        specification = _verify_source_provenance(source, provenance)
        receipt["source_provenance_verified"] = True
        receipt["definition_verified"] = True
        assert_migration_lock(conn, witness)
        assert_safe_check_path(conn)
        require_human_session_schema(conn, witness)
        if protected["head"] != [{"version_num": "0010_agent_run_outcomes"}] or protected["m3_head"] != [{"version_num": "0009_human_sessions"}]:
            raise ValueError("F0_PROVIDED_STRICT_I_HEADS_REQUIRED")
        current = tables.capture_table_catalog(conn, witness)
        if current != protected:
            raise ValueError("F0_PROVIDED_PROTECTED_ROOT_CATALOG_DRIFT")
        receipt["strict_I_verified"] = True
        expected_catalog = _index_catalog(protected)
        _verify_baseline_identity(provenance, expected_catalog)
        expected_definition = _expected_definition(specification, expected_catalog)
        expected: dict[str, JsonValue] = {"definition": expected_definition, "protected_catalog": expected_catalog}
        receipt["expected"] = expected
        observed_catalog = _index_catalog(current)
        bindings = _read_bindings(conn, _oid(ast.record(expected_catalog["relation"])["oid"]))
        receipt["binding_catalog"] = bindings
        observed: dict[str, JsonValue] = {"definition": _observed_definition(observed_catalog, bindings),
                                         "protected_catalog": observed_catalog}
        receipt["observed"] = observed
        if expected != observed:
            raise ValueError("F0_PROVIDED_SOURCE_CATALOG_DEFINITION_CONFLICT")
        receipt["mature_descriptor"] = _verify_mature_descriptor(conn, protected, observed_catalog, expected_definition)
        receipt["descriptor_verified"] = True
        if tables.capture_table_catalog(conn, witness) != protected:
            raise ValueError("F0_PROVIDED_READ_ONLY_CATALOG_CHANGED")
        assert_migration_lock(conn, witness)
    except (ValueError, KeyError, IndexError, PlatformMigrationAdmissionError) as error:
        receipt["reason"] = type(error).__name__ + ":" + str(error)
        receipt["blocked_reasons"] = ["f0_definition_conflict"]
        return receipt
    receipt.update({"status": "f0_provided_verified", "catalog_verified": True, "blocked_reasons": [],
                    "catalog_unchanged": True, "read_only": True, "database_access": True,
                    "only_select_in_module": True, "only_select_transitively": False,
                    "original_authority_lock_required": True,
                    "baseline_catalog_sha256": _catalog_digest(protected)})
    return receipt
