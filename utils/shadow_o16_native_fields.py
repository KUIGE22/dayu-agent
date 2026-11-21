"""补采 O16 装配目录字段的原生类型和直接引用。"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from json import dumps, loads
from typing import Literal, TypeAlias, TypedDict, cast

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from utils import shadow_o16_mixed_catalog as native

_SCOPE = "POSTGRESQL_NATIVE_READ_ONLY_DIRECT_CATALOG_FIELDS"
_MANAGED = native._BY_KIND | {"column": "pg_attribute", "index": "pg_index"}
_AUXILIARY = frozenset(("pg_amproc", "pg_extension", "pg_language", "pg_opclass", "pg_operator", "pg_opfamily"))
_ADDRESS_CLASS = {"pg_attribute": "pg_class", "pg_index": "pg_class"}
_ARRAY = frozenset(("oidvector", "_oid", "int2vector", "_int2"))
_RI_ROUTINES = {1644, 1645, 1648, 1649, 1654, 1655}
Row: TypeAlias = dict[str, JsonValue]
Address: TypeAlias = native.Address


class _DirectItem(TypedDict):
    """单个已核对地址的原生直接引用。"""

    ordinal: int
    subscript: int | None
    value: int
    disposition: str
    target: Address | None


class _DirectField(TypedDict):
    """原生目录字段的值、数组形状和目标。"""

    source_scope: str
    raw_key: str | None
    source_catalog: str
    classid: int
    objid: int
    objsubid: int
    field: str
    raw_value: JsonValue
    shape: str
    lower_bound: JsonValue
    upper_bound: JsonValue
    items: list[_DirectItem]


class _TypedWitness(TypedDict):
    """通过目录类型和实际目标复核的单阶段证据。"""

    schema_version: int
    scope: str
    stage: str
    database_oid: int
    backend_pid: int
    server_version: str
    raw_catalog_sha256: str
    r3_witness_sha256: str
    field_declarations: list[Row]
    source_fields: list[_DirectField]
    targets: list[Row]
    extension_facts: list[Row]
    toast_attributes: list[Row]
    database_collation: Row


@dataclass(frozen=True)
class Reference:
    field: str
    target: str
    type_name: str = "oid"
    parent: str | None = None
    zero: str | None = None


def _refs(target: str, *fields: str, type_name: str = "oid", zero: str | None = None) -> tuple[Reference, ...]:
    return tuple(Reference(field, target, type_name, zero=zero) for field in fields)


def _cols(parent: str, type_name: str, *fields: str, zero: str | None = None) -> tuple[Reference, ...]:
    return tuple(Reference(field, "pg_class", type_name, parent, zero) for field in fields)


_FIELDS = {
    "pg_namespace": _refs("pg_authid", "nspowner"),
    "pg_class": (
        *_refs("pg_namespace", "relnamespace"),
        *_refs("pg_type", "reltype", "reloftype", zero="NO_TARGET"),
        *_refs("pg_authid", "relowner"),
        *_refs("pg_am", "relam", zero="NO_TARGET"),
        *_refs("pg_tablespace", "reltablespace", zero="NO_TARGET"),
        *_refs("pg_class", "reltoastrelid", "relrewrite", zero="NO_TARGET"),
    ),
    "pg_attribute": (
        *_refs("pg_class", "attrelid"),
        *_refs("pg_type", "atttypid", zero="DROPPED_COLUMN"),
        *_refs("pg_collation", "attcollation", zero="NO_TARGET"),
    ),
    "pg_attrdef": (*_refs("pg_class", "adrelid"), *_cols("adrelid", "int2", "adnum")),
    "pg_type": (
        *_refs("pg_namespace", "typnamespace"),
        *_refs("pg_authid", "typowner"),
        *_refs("pg_class", "typrelid", zero="NO_TARGET"),
        *_refs("pg_type", "typelem", "typarray", "typbasetype", zero="NO_TARGET"),
        *_refs("pg_collation", "typcollation", zero="NO_TARGET"),
        *_refs("pg_proc", "typinput", "typoutput", type_name="regproc"),
        *_refs("pg_proc", "typsubscript", "typreceive", "typsend", "typmodin", "typmodout", "typanalyze",
               type_name="regproc", zero="NO_TARGET"),
    ),
    "pg_enum": _refs("pg_type", "enumtypid"),
    "pg_proc": (
        *_refs("pg_namespace", "pronamespace"),
        *_refs("pg_authid", "proowner"),
        *_refs("pg_language", "prolang"),
        *_refs("pg_type", "provariadic", zero="NO_TARGET"),
        *_refs("pg_type", "prorettype"),
        *_refs("pg_proc", "prosupport", type_name="regproc", zero="NO_TARGET"),
        *_refs("pg_type", "proargtypes", type_name="oidvector"),
        *_refs("pg_type", "proallargtypes", "protrftypes", type_name="_oid"),
    ),
    "pg_index": (
        *_refs("pg_class", "indexrelid", "indrelid"),
        *_refs("pg_opclass", "indclass", type_name="oidvector"),
        *_refs("pg_collation", "indcollation", type_name="oidvector", zero="NO_TARGET"),
        *_cols("indrelid", "int2vector", "indkey", zero="EXPRESSION"),
    ),
    "pg_constraint": (
        *_refs("pg_namespace", "connamespace"),
        *_refs("pg_class", "conrelid", "conindid", "confrelid", zero="NO_TARGET"),
        *_refs("pg_type", "contypid", zero="NO_TARGET"),
        *_refs("pg_constraint", "conparentid", zero="NO_TARGET"),
        *_refs("pg_operator", "conpfeqop", "conppeqop", "conffeqop", "conexclop", type_name="_oid"),
        *_cols("conrelid", "_int2", "conkey", zero="EXPRESSION"),
        *_cols("conrelid", "_int2", "confdelsetcols"),
        *_cols("confrelid", "_int2", "confkey"),
    ),
    "pg_trigger": (
        *_refs("pg_class", "tgrelid"),
        *_refs("pg_class", "tgconstrrelid", "tgconstrindid", zero="NO_TARGET"),
        *_refs("pg_trigger", "tgparentid", zero="NO_TARGET"),
        *_refs("pg_proc", "tgfoid"),
        *_refs("pg_constraint", "tgconstraint", zero="NO_TARGET"),
        *_cols("tgrelid", "int2vector", "tgattr"),
    ),
    "pg_policy": (*_refs("pg_class", "polrelid"), *_refs("pg_authid", "polroles", type_name="_oid", zero="PUBLIC")),
    "pg_auth_members": _refs("pg_authid", "roleid", "member", "grantor"),
    "pg_default_acl": (
        *_refs("pg_authid", "defaclrole"),
        *_refs("pg_namespace", "defaclnamespace", zero="NO_TARGET"),
    ),
    "pg_amproc": (
        *_refs("pg_opfamily", "amprocfamily"),
        *_refs("pg_type", "amproclefttype", "amprocrighttype"),
        *_refs("pg_proc", "amproc", type_name="regproc"),
    ),
    "pg_extension": (
        *_refs("pg_authid", "extowner"),
        *_refs("pg_namespace", "extnamespace"),
        *_refs("pg_class", "extconfig", type_name="_oid"),
    ),
    "pg_language": (
        *_refs("pg_authid", "lanowner"),
        *_refs("pg_proc", "lanplcallfoid", "laninline", "lanvalidator", zero="NO_TARGET"),
    ),
    "pg_opclass": (
        *_refs("pg_am", "opcmethod"),
        *_refs("pg_namespace", "opcnamespace"),
        *_refs("pg_authid", "opcowner"),
        *_refs("pg_opfamily", "opcfamily"),
        *_refs("pg_type", "opcintype"),
        *_refs("pg_type", "opckeytype", zero="NO_TARGET"),
    ),
    "pg_operator": (
        *_refs("pg_namespace", "oprnamespace"),
        *_refs("pg_authid", "oprowner"),
        *_refs("pg_type", "oprleft", "oprright", zero="NO_TARGET"),
        *_refs("pg_type", "oprresult"),
        *_refs("pg_operator", "oprcom", "oprnegate", zero="NO_TARGET"),
        *_refs("pg_proc", "oprcode", type_name="regproc"),
        *_refs("pg_proc", "oprrest", "oprjoin", type_name="regproc", zero="NO_TARGET"),
    ),
    "pg_opfamily": (
        *_refs("pg_am", "opfmethod"),
        *_refs("pg_namespace", "opfnamespace"),
        *_refs("pg_authid", "opfowner"),
    ),
}

_TOAST_COLUMNS = """
    WITH selected AS (
        SELECT a.owner_oid,a.toast_oid,a.index_oid
        FROM pg_catalog.jsonb_to_recordset(CAST(:pairs AS jsonb))
          AS a(owner_oid oid,toast_oid oid,index_oid oid)
    )
    SELECT c.oid AS owner_oid,t.oid AS toast_oid,i.oid AS index_oid,
           a.attrelid,a.attnum,a.attname::text,a.attisdropped,a.atttypid,a.attcollation,
           CASE WHEN a.attrelid=t.oid THEN t.relnatts ELSE i.relnatts END AS expected_relnatts
    FROM selected s
    JOIN pg_catalog.pg_class c ON c.oid=s.owner_oid
    JOIN pg_catalog.pg_class t ON t.oid=s.toast_oid AND c.reltoastrelid=t.oid AND t.relkind='t'
    JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace AND n.nspname='pg_toast'
    JOIN pg_catalog.pg_index x ON x.indrelid=t.oid AND x.indexrelid=s.index_oid
    JOIN pg_catalog.pg_class i ON i.oid=x.indexrelid AND i.relkind='i' AND i.relnamespace=t.relnamespace
    JOIN pg_catalog.pg_attribute a ON a.attrelid IN (t.oid,i.oid) AND a.attnum>0
    ORDER BY c.oid,a.attrelid,a.attnum
"""
_EXTENSION = f"""
    WITH selected AS ({native._INPUT})
    SELECT e.oid,e.extname::text,e.extversion,e.extrelocatable,e.extcondition
    FROM selected a JOIN pg_catalog.pg_extension e ON e.oid=a.objid AND a.objsubid=0
    ORDER BY e.oid
"""
_DATABASE_COLLATION = """
    SELECT d.oid AS database_oid,d.encoding,d.datlocprovider,d.datcollate,d.datctype,
           d.daticulocale,d.daticurules,d.datcollversion
    FROM pg_catalog.pg_database d WHERE d.datname=pg_catalog.current_database()
"""
_R3_CAPTURE = native._witness


def _address(row: Row) -> Address:
    return cast(int, row["classid"]), cast(int, row["objid"]), cast(int, row["objsubid"])


def _sha(body: str) -> str:
    return sha256(body.encode()).hexdigest()


def _declarations(conn: Connection) -> tuple[dict[str, int], list[Row]]:
    """用实时 PostgreSQL 声明核对固定目录和源字段类型。"""
    catalogs = set(_FIELDS) | {"pg_authid"} | {ref.target for refs in _FIELDS.values() for ref in refs}
    actual = [dict(row) for row in conn.execute(native._CLASS_INFO, {"classes": sorted(catalogs)}).mappings()]
    class_ids = {cast(str, row["catalog_class"]): cast(int, row["catalog_class_oid"]) for row in actual}
    native._require(class_ids.keys() == catalogs, "DIRECT_FIELD_DECLARATION_CLASS_MISSING")
    declarations: list[Row] = []
    by_catalog: dict[str, dict[str, Row]] = defaultdict(dict)
    for row in actual:
        by_catalog[cast(str, row["catalog_class"])][cast(str, row["attname"])] = row
    for catalog in sorted((*_FIELDS, "pg_authid")):
        refs = _FIELDS.get(catalog, ())
        declared = by_catalog[catalog]
        expected = {ref.field for ref in refs}
        excluded = {"oid", "relfilenode"} if catalog == "pg_class" else {"oid"}
        for field, row in declared.items():
            type_name = cast(str, row["type_name"])
            if type_name in {"oid", "oidvector", "_oid"} or type_name.removeprefix("_").startswith("reg"):
                native._require(field in expected | excluded, f"UNREVIEWED_DIRECT_FIELD:{catalog}:{field}")
        for ref in refs:
            row = declared.get(ref.field)
            native._require(
                row is not None and row["type_schema"] == "pg_catalog" and row["type_name"] == ref.type_name,
                f"DIRECT_FIELD_DECLARATION_TYPE:{catalog}:{ref.field}",
            )
            assert row is not None
            declarations.append({
                "source_catalog": catalog,
                "field": ref.field,
                "attnum": row["attnum"],
                "atttypid": row["atttypid"],
                "type_schema": row["type_schema"],
                "type_name": ref.type_name,
                "target_catalog": ref.target,
                "target_classid": class_ids[ref.target],
                "cardinality": "ARRAY" if ref.type_name in _ARRAY else "SCALAR",
            })
    return class_ids, sorted(declarations, key=lambda row: (str(row["source_catalog"]), str(row["field"])))


def _sources(
    conn: Connection, packet: native.CatalogueWitness, class_ids: dict[str, int],
) -> tuple[dict[str, dict[Address, tuple[str, str | None]]], list[Row]]:
    """绑定 R3 原始、辅助端点和由实物检查限定的 TOAST 源。"""
    sources: dict[str, dict[Address, tuple[str, str | None]]] = defaultdict(dict)
    raw_keys = packet["raw_catalog_keys"]
    for key, address in raw_keys.items():
        catalog = _MANAGED[key.split(":", 1)[0]]
        native._require(address[0] == class_ids[_ADDRESS_CLASS.get(catalog, catalog)],
                          f"DIRECT_FIELD_RAW_SCOPE_CLASS:{catalog}")
        if catalog in _FIELDS:
            native._require(address not in sources[catalog], f"DIRECT_FIELD_DUPLICATE_SOURCE:{catalog}")
            sources[catalog][address] = ("RAW", key)
    for row in packet["native_identities"]:
        catalog = row.get("catalog_class")
        if isinstance(catalog, str) and catalog in _AUXILIARY:
            address = _address(row)
            native._require(address[0] == class_ids[catalog] and address[2] == 0,
                              f"DIRECT_FIELD_AUX_ADDRESS:{catalog}")
            native._require(address not in sources[catalog], f"DIRECT_FIELD_DUPLICATE_SOURCE:{catalog}")
            sources[catalog][address] = ("R3_ENDPOINT", None)
    pairs = [{
        "owner_oid": row["owning_relation_oid"],
        "toast_oid": row["toast_oid"],
        "index_oid": row["index_oid"],
    } for row in packet["bounded_toast_and_index"]]
    toast_rows = native._rows(conn, _TOAST_COLUMNS, {"pairs": dumps(pairs)})
    expected_parents: dict[int, int] = {}
    for pair in pairs:
        owner_oid, toast_oid, index_oid = (cast(int, pair[name]) for name in ("owner_oid", "toast_oid", "index_oid"))
        native._require(f"relation:{owner_oid}" in raw_keys and toast_oid not in expected_parents and
                          index_oid not in expected_parents, "DIRECT_FIELD_TOAST_PARENT_OR_DUPLICATE")
        expected_parents[toast_oid] = owner_oid
        expected_parents[index_oid] = owner_oid
        for catalog, oid in (("pg_class", toast_oid), ("pg_class", index_oid), ("pg_index", index_oid)):
            sources[catalog][(class_ids["pg_class"], oid, 0)] = ("BOUNDED_TOAST", None)
    counts = Counter(cast(int, row["attrelid"]) for row in toast_rows)
    native._require(counts.keys() == expected_parents.keys(), "DIRECT_FIELD_TOAST_RELATION_COVERAGE")
    for row in toast_rows:
        relid, attnum = cast(int, row["attrelid"]), cast(int, row["attnum"])
        native._require(row["owner_oid"] == expected_parents[relid] and row["expected_relnatts"] == counts[relid],
                          "DIRECT_FIELD_TOAST_COLUMN_COVERAGE")
        address = class_ids["pg_class"], relid, attnum
        native._require(address not in sources["pg_attribute"], "DIRECT_FIELD_DUPLICATE_TOAST_COLUMN")
        sources["pg_attribute"][address] = ("BOUNDED_TOAST", None)
    return sources, toast_rows


def _value_select(ref: Reference) -> str:
    """返回固定 field 映射的原始 JSON 和数值 SQL 表达式。"""
    column = f"s.{ref.field}"
    oid_array = f"{column}::oid[]" if ref.type_name in {"oidvector", "_oid"} else "NULL::oid[]"
    col_array = f"{column}::int2[]" if ref.type_name in {"int2vector", "_int2"} else "NULL::int2[]"
    scalar = f"{column}::oid::bigint" if ref.type_name in {"oid", "regproc"} else "NULL::bigint"
    if ref.type_name == "int2":
        scalar = f"{column}::bigint"
    parent = f"s.{ref.parent}" if ref.parent is not None else "NULL::oid"
    dropped = "s.attisdropped" if ref.zero == "DROPPED_COLUMN" else "false"
    return (f"('{ref.field}',pg_catalog.to_jsonb({column}),{scalar},{oid_array},{col_array},"
            f"{parent},{dropped})")


def _field_sql(catalog: str, refs: tuple[Reference, ...]) -> str:
    """用受审物理范围和固定映射选择每个字段的原生值。"""
    join = {
        "pg_attribute": "(s.attrelid,s.attnum)=(a.objid,a.objsubid)",
        "pg_index": "s.indexrelid=a.objid AND a.objsubid=0",
    }.get(catalog, "s.oid=a.objid AND a.objsubid=0")
    records = ",\n".join(_value_select(ref) for ref in refs)
    return f"""
        WITH selected AS ({native._INPUT})
        SELECT a.classid,a.objid,a.objsubid,f.field,f.raw_value,f.scalar_value,f.parent_oid,f.dropped,
               coalesce(pg_catalog.array_ndims(f.oid_array),pg_catalog.array_ndims(f.col_array)) AS dimensions,
               coalesce(pg_catalog.array_lower(f.oid_array,1),pg_catalog.array_lower(f.col_array,1)) AS lower_bound,
               coalesce(pg_catalog.array_upper(f.oid_array,1),pg_catalog.array_upper(f.col_array,1)) AS upper_bound,
               coalesce(
                   (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(x.ord,x.val::bigint) ORDER BY x.ord)
                     FROM pg_catalog.unnest(f.oid_array) WITH ORDINALITY x(val,ord)),
                   (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(x.ord,x.val::bigint) ORDER BY x.ord)
                     FROM pg_catalog.unnest(f.col_array) WITH ORDINALITY x(val,ord))
               ) AS array_items
        FROM selected a JOIN pg_catalog.{catalog} s ON {join}
        CROSS JOIN LATERAL (VALUES {records})
            AS f(field,raw_value,scalar_value,oid_array,col_array,parent_oid,dropped)
        ORDER BY a.classid,a.objid,a.objsubid,f.field COLLATE "C"
    """


def _items(
    ref: Reference, row: Row, class_ids: dict[str, int], diagnostic: str,
) -> tuple[str, list[_DirectItem]]:
    """保留 NULL、空数组及合法零的准确位置，形成实际目标地址。"""
    raw = row["raw_value"]
    lower = row["lower_bound"]
    upper = row["upper_bound"]
    pairs: list[tuple[int, int]]
    if raw is None:
        native._require(row["scalar_value"] is None and lower is None and upper is None
                          and row["array_items"] is None, f"DIRECT_FIELD_NULL_DRIFT:{diagnostic}")
        return "NULL", []
    if ref.type_name in _ARRAY:
        actual = row["array_items"]
        if actual is None:
            normalized_empty = lower is None and upper is None and row["dimensions"] is None
            empty_vector = (
                ref.type_name in {"oidvector", "int2vector"} and row["dimensions"] == 1
                and lower == 0 and upper == -1
            )
            native._require(normalized_empty or empty_vector, f"DIRECT_FIELD_EMPTY_ARRAY_BOUNDS:{diagnostic}")
            return "EMPTY", []
        native._require(
            isinstance(actual, list) and isinstance(lower, int) and isinstance(upper, int)
            and row["dimensions"] == 1 and len(actual) == upper - lower + 1,
            f"DIRECT_FIELD_ARRAY_SHAPE:{diagnostic}",
        )
        pairs = cast(list[tuple[int, int]], actual)
        shape = "ARRAY"
    else:
        native._require(isinstance(row["scalar_value"], int), f"DIRECT_FIELD_SCALAR_TYPE:{diagnostic}")
        pairs = [(0, cast(int, row["scalar_value"]))]
        shape = "SCALAR"
    items: list[_DirectItem] = []
    for ordinal, (observed, value) in enumerate(pairs, start=1 if shape == "ARRAY" else 0):
        native._require(observed == ordinal and isinstance(value, int), f"DIRECT_FIELD_ITEM_INVALID:{diagnostic}")
        subscript = cast(int, lower) + ordinal - 1 if shape == "ARRAY" else None
        target = None
        disposition = "TARGET"
        if value == 0:
            native._require(ref.zero is not None and (ref.zero != "DROPPED_COLUMN" or row["dropped"] is True),
                              f"DIRECT_FIELD_ZERO_DISALLOWED:{diagnostic}")
            disposition = f"ZERO_{ref.zero}"
        elif ref.parent is not None:
            parent = row["parent_oid"]
            native._require(isinstance(parent, int) and parent > 0, f"DIRECT_FIELD_PARENT_MISSING:{diagnostic}")
            target = class_ids[ref.target], cast(int, parent), value
        else:
            native._require(value > 0, f"DIRECT_FIELD_OID_INVALID:{diagnostic}")
            target = class_ids[ref.target], value, 0
        items.append({
            "ordinal": ordinal, "subscript": subscript, "value": value, "disposition": disposition, "target": target,
        })
    return shape, items


def _read_source_fields(
    conn: Connection, raw: dict[str, str], sources: dict[str, dict[Address, tuple[str, str | None]]],
    class_ids: dict[str, int],
) -> tuple[list[_DirectField], dict[Address, str]]:
    """验证每个已登记源字段完整出现，并与原 raw JSON 的重合值对账。"""
    fields: list[_DirectField] = []
    targets: dict[Address, str] = {}
    raw_rows = {key: loads(value) for key, value in raw.items()}
    for catalog, refs in sorted(_FIELDS.items()):
        scope = sources[catalog]
        if not scope:
            continue
        by_field = {ref.field: ref for ref in refs}
        expected = {(address, field) for address in scope for field in by_field}
        with native._stage(f"DIRECT_READ_{catalog.upper()}"):
            rows = native._rows(conn, _field_sql(catalog, refs), {"addresses_json": native._address_json(set(scope))})
        for row in rows:
            address = _address(row)
            field = cast(str, row["field"])
            diagnostic = f"{catalog}:{address[1]}:{address[2]}:{field}"
            native._require((address, field) in expected, f"DIRECT_FIELD_UNEXPECTED_SOURCE:{diagnostic}")
            expected.remove((address, field))
            source_kind, raw_key = scope[address]
            if raw_key is not None:
                prior = raw_rows[raw_key]
                native._require(field in prior and prior[field] == row["raw_value"],
                                  f"DIRECT_FIELD_RAW_DIFFERENT:{diagnostic}")
            shape, items = _items(by_field[field], row, class_ids, diagnostic)
            for item in items:
                target = item["target"]
                if target is not None:
                    targets.setdefault(target, diagnostic)
            fields.append({
                "source_scope": source_kind, "raw_key": raw_key, "source_catalog": catalog,
                "classid": address[0], "objid": address[1], "objsubid": address[2],
                "field": field, "raw_value": row["raw_value"], "shape": shape,
                "lower_bound": row["lower_bound"], "upper_bound": row["upper_bound"], "items": items,
            })
        native._require(not expected, f"DIRECT_FIELD_SOURCE_COVERAGE:{catalog}")
    return fields, targets


def _target_sql(catalog: str) -> str:
    """每类只按物理键验证引用目标存在，例程及子列另带最小实物字段。"""
    relation = "pg_roles" if catalog == "pg_authid" else catalog
    join = ""
    condition = "a.objsubid=0"
    facts = "NULL::jsonb"
    if catalog == "pg_class":
        join = "LEFT JOIN pg_catalog.pg_attribute c ON (c.attrelid,c.attnum)=(a.objid,a.objsubid)"
        condition = "a.objsubid=0 OR c.attnum IS NOT NULL"
        facts = """CASE WHEN a.objsubid<>0 THEN
            pg_catalog.jsonb_build_object('attrelid',c.attrelid::bigint,'attnum',c.attnum,'attname',c.attname,
                'atttypid',c.atttypid::bigint,'attisdropped',c.attisdropped) END"""
    if catalog == "pg_proc":
        facts = """pg_catalog.jsonb_build_object('proname',s.proname,'pronamespace',s.pronamespace::bigint,
                        'proargtypes',s.proargtypes::oid[]::bigint[],'prokind',s.prokind)"""
    if catalog == "pg_collation":
        facts = """pg_catalog.jsonb_build_object(
                        'collnamespace',s.collnamespace::bigint,'collname',s.collname,'collencoding',s.collencoding,
                        'collprovider',s.collprovider,'collisdeterministic',s.collisdeterministic,
                        'collcollate',s.collcollate,'collctype',s.collctype,'colliculocale',s.colliculocale,
                        'collicurules',s.collicurules,'collversion',s.collversion)"""
    return f"""
        WITH selected AS ({native._INPUT})
        SELECT a.classid,a.objid,a.objsubid,{facts} AS facts
        FROM selected a JOIN pg_catalog.{relation} s ON s.oid=a.objid
        {join}
        WHERE {condition}
        ORDER BY a.classid,a.objid,a.objsubid
    """


def _resolve_targets(
    conn: Connection, paths: dict[Address, str], packet: native.CatalogueWitness, class_ids: dict[str, int],
) -> list[Row]:
    """为全部直接引用取实际目标和原生身份，不追逐目标字段。"""
    addresses: dict[int, set[Address]] = defaultdict(set)
    for target in paths:
        addresses[target[0]].add(target)
    by_id = {oid: name for name, oid in class_ids.items()}
    prior = {_address(row): row for row in packet["native_identities"]}
    verified: list[Row] = []
    for classid, selected in sorted(addresses.items()):
        catalog = by_id[classid]
        parameters: Row = {"addresses_json": native._address_json(selected)}
        with native._stage(f"DIRECT_TARGET_{catalog.upper()}"):
            rows = native._rows(conn, _target_sql(catalog), parameters)
            identities = [dict(row) for row in conn.execute(native._NATIVE_IDENTITIES, parameters).mappings()]
        physical = {_address(row): row["facts"] for row in rows}
        indexed = {_address(row): row for row in identities}
        native._require(len(rows) == len(physical) and len(identities) == len(indexed),
                          f"DIRECT_TARGET_DUPLICATE:{catalog}")
        for address in sorted(selected):
            diagnostic = f"{paths[address]}:{catalog}:{address[1]}:{address[2]}"
            row = indexed.get(address)
            native._require(
                address in physical and row is not None
                and all(row[name] is not None for name in ("address_type", "object_names", "object_args")),
                f"DIRECT_TARGET_UNRESOLVED:{diagnostic}",
            )
            assert row is not None
            recorded = prior.get(address)
            if recorded is not None:
                native._require(recorded["status"] == "NATIVE_IDENTIFIED"
                                  and all(recorded.get(k) == v for k, v in row.items()),
                                  f"DIRECT_TARGET_R3_IDENTITY_MISMATCH:{diagnostic}")
            verified.append(row | {"facts": physical[address]})
    return verified


def _capture(conn: Connection, raw: dict[str, str], packet: native.CatalogueWitness, label: str) -> _TypedWitness:
    """读取单阶段补采证据并绑定原快照原字节摘要。"""
    class_ids, declarations = _declarations(conn)
    sources, toast = _sources(conn, packet, class_ids)
    fields, paths = _read_source_fields(conn, raw, sources, class_ids)
    targets = _resolve_targets(conn, paths, packet, class_ids)
    extension_scope = set(sources["pg_extension"])
    extensions = native._rows(conn, _EXTENSION, {"addresses_json": native._address_json(extension_scope)})
    native._require(len(extensions) == len(extension_scope) and
                      {cast(int, row["oid"]) for row in extensions} == {key[1] for key in extension_scope},
                      "DIRECT_EXTENSION_COVERAGE")
    ri_targets = {cast(Address, item["target"])[1]
                  for row in fields if row["source_catalog"] == "pg_trigger" and row["field"] == "tgfoid"
                  for item in row["items"] if item["target"] is not None}
    native._require(_RI_ROUTINES <= ri_targets and bool(ri_targets - _RI_ROUTINES), "DIRECT_RI_ROUTINE_COVERAGE")
    with native._stage("DIRECT_DATABASE_COLLATION"):
        collations = native._rows(conn, _DATABASE_COLLATION, {})
        native._require(len(collations) == 1 and collations[0]["database_oid"] == packet["database_oid"],
                          "DIRECT_DATABASE_COLLATION_IDENTITY")
    raw_sha = _sha(dumps(raw, indent=2, sort_keys=True) + "\n")
    r3_body = {"snapshot": label, "raw_catalog_sha256": raw_sha, "witness": packet}
    return {
        "schema_version": 1, "scope": _SCOPE, "stage": label,
        "database_oid": packet["database_oid"], "backend_pid": packet["backend_pid"],
        "server_version": packet["server_version"], "raw_catalog_sha256": raw_sha,
        "r3_witness_sha256": _sha(dumps(r3_body, indent=2, sort_keys=True, ensure_ascii=False) + "\n"),
        "field_declarations": declarations, "source_fields": fields, "targets": targets,
        "extension_facts": extensions, "toast_attributes": toast, "database_collation": collations[0],
    }


CatalogueStage: TypeAlias = Literal["before", "after-uncommitted", "after-rollback"]


@dataclass(frozen=True, slots=True)
class CatalogueSnapshot:
    """一份来自当前物理根的原目录、依赖以及类型字段证据。"""

    raw_catalog_json: bytes
    r3_witness_json: bytes
    typed_fields_json: bytes


def read_catalogue_snapshot(connection: Connection, stage: CatalogueStage) -> CatalogueSnapshot:
    """使用同一物理连接采集装配目录证据。

    Args:
        connection: 已经打开所需事务的 PostgreSQL 连接。
        stage: 该连接在装配中的阶段。

    Returns:
        与原装配验证同格式的原目录、依赖以及类型字段字节。

    Raises:
        ShadowResearchInstallError: 原生查询、目录形状或证据身份不符时抛出。
    """
    native._require(connection.in_transaction(), "NATIVE_CATALOGUE_REQUIRES_TRANSACTION")
    raw = native._physical_catalog(connection)
    body = (dumps(raw, indent=2, sort_keys=True) + "\n").encode("utf-8")
    witness = native._witness(connection, raw)
    witness_body = {
        "snapshot": stage, "raw_catalog_sha256": sha256(body).hexdigest(), "witness": witness,
    }
    witness_bytes = (dumps(witness_body, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    typed = _capture(connection, raw, witness, stage)
    typed_bytes = (dumps(typed, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    native._require(typed["r3_witness_sha256"] == sha256(witness_bytes).hexdigest(), "NATIVE_WITNESS_SHA_DRIFT")
    return CatalogueSnapshot(body, witness_bytes, typed_bytes)
