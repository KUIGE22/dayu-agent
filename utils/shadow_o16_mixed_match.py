"""将当前库的原 V2 目录、类型和依赖增量绑定到已验收描述符。"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol, TypeAlias

from utils.shadow_o16_mixed_roster import AppLogin, normalize_app_login_pair
from utils.shadow_o16_mixed_match_rows import (
    Address,
    Json,
    MatchError,
    RawCatalog,
    Row,
    Symbol,
    Symbols,
    acl_field,
    address,
    as_array,
    as_int,
    as_row,
    as_text,
    catalog_oid,
    class_ids,
    digest,
    index_row_witness,
    json_bytes,
    kind_of,
    native_address,
    native_symbols,
    project_row,
    read_json,
    relation_physical_fields_changed,
    require,
    shared_historical_name,
)

CATALOGUE_DESCRIPTOR_SHA256 = "bbc03a5071ac693fdc592d664f5485b4f92125067de6552397cafe1ed1585408"
_FORMAT = "dayu-o16-d2-original-catalog-delta-v1"
_SERVER_VERSION = "160014"
_ASSETS_SHA = "5d5e09837317252e9cf3ed979e5dd552309df39ff48ff338b961ed1515949854"
_TYPED_SCOPE = "POSTGRESQL_NATIVE_READ_ONLY_DIRECT_CATALOG_FIELDS"
_STAGES = ("before", "after-uncommitted")
_ROW_COUNT = 926
_FIELD_COUNT = 101
_PG_TABLESPACE_CLASS = 1213
_PG_CATALOG_NAMESPACE = 11
_PG_ANYARRAY_TYPE = 2277
_ADDED_COUNTS = {
    "role": 2, "routine": 229, "column": 167, "trigger": 107, "constraint": 49, "relation": 30,
    "index": 15, "type": 30, "policy": 21, "schema": 2,
}
_CHANGED_COUNTS = {"column": 228, "trigger": 6, "relation": 24, "routine": 12, "schema": 2, "constraint": 2}
_EDGE_REQUIRED = frozenset(("classid", "objid", "objsubid", "refclassid", "refobjid", "refobjsubid", "deptype"))
_WITNESS_KEYS = frozenset((
    "backend_pid", "bounded_toast_and_index", "catalog_class_declarations", "database_oid", "native_expressions",
    "native_identities", "ordered_acl", "pg_depend", "pg_shdepend", "raw_catalog_keys", "role_slots", "server_version",
))
_TYPED_KEYS = frozenset((
    "schema_version", "scope", "stage", "database_oid", "backend_pid", "server_version", "raw_catalog_sha256",
    "r3_witness_sha256", "field_declarations", "source_fields", "targets", "extension_facts", "toast_attributes",
    "database_collation",
))
_RAW_DECLARATION = ("catalog_class", "attnum", "attname", "atttypmod", "attnotnull", "attisdropped",
                    "type_schema", "type_name", "rendered_type")
_DIRECT_DECLARATION = ("source_catalog", "field", "attnum", "type_schema", "type_name", "target_catalog", "cardinality")
_DISPOSITIONS = frozenset(("TARGET", "ZERO_NO_TARGET", "ZERO_DROPPED_COLUMN", "ZERO_EXPRESSION", "ZERO_PUBLIC"))
_PRESERVED_MEMBERSHIP_FIELDS = frozenset(("oid", "roleid", "member", "grantor", "admin_option",
                                          "set_option", "inherit_option"))


class SnapshotInput(Protocol):
    """当前安装连接采集的三份原始证据。"""

    @property
    def raw_catalog_json(self) -> bytes:
        """返回原物理目录字节。"""
        ...

    @property
    def r3_witness_json(self) -> bytes:
        """返回原生地址和依赖证据字节。"""
        ...

    @property
    def typed_fields_json(self) -> bytes:
        """返回目录直接引用证据字节。"""
        ...


@dataclass(frozen=True, slots=True)
class SnapshotHashes:
    """同一次目录采集的三份源字节摘要。"""

    raw_catalog_sha256: str
    r3_witness_sha256: str
    typed_fields_sha256: str


@dataclass(frozen=True, slots=True)
class ValidatedRowChange:
    """绑定当前根的实际物理键、前后行摘要和修改字段。"""

    raw_key: str
    before_row_sha256: str | None
    after_row_sha256: str
    physical_address: Address
    changed_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ValidatedLocalRowDelta:
    """完整通过原 V2 描述符核对的本库差量。"""

    compiled_descriptor_sha256: str
    before: SnapshotHashes
    after: SnapshotHashes
    changes: tuple[ValidatedRowChange, ...]


@dataclass(frozen=True, slots=True)
class ParsedCataloguePacket:
    """解析后仍与源字节摘要绑定的单阶段证据。"""

    raw: RawCatalog
    witness: Row
    typed: Row
    hashes: SnapshotHashes


_PhysicalEdge: TypeAlias = tuple[int | None, Address, Address, str]
_SymbolicEdge: TypeAlias = tuple[str, Symbol, int, Symbol, int, str]
_PhysicalGraph: TypeAlias = dict[str, Counter[_PhysicalEdge]]

# 原实物比对冻结的签名、正文摘要与历史 ACL 键。
_BODIES = {'dayu_platform._append_shadow_projection_receipt_v1_internal(uuid,uuid,bigint,text,uuid,character,text,bytea,timestamp with time zone)': ('916f99b0149faf6a178919a1cff576cf7d448ccb9914181d3aaccd87d3846154',
                                                                                                                                           'cc9f340f1ee8dbedc932256da28d822961276cc9d5925850f8e2a231808e89d7',
                                                                                                                                           '30760b631eeca336321a3eaf1184d3bccdb1e7cf768216eb9fab3077625e57fc',
                                                                                                                                           '45555428ae2b446a1baca154bce892d7091bfcd575d0de8672fe1ff8507c63a1'),
 'dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,character,text,bytea,timestamp with time zone)': ('23e06cf518bc38f545a2e8b7c7f621525a946e790e09e1685e21134b017d3a47',
                                                                                                                                       'ea0a57a737dd5a8640f6f430a4bb07c4c6d5f53eae42f58776e99c4bc86355c0',
                                                                                                                                       'fa442833ee745927899e776c9159e105689c122bd01a14e5b0afb43eb0469c4c',
                                                                                                                                       'db792633f15e410408c982e83a14ee445ed2cc1a328265d5d6152bd7a668fc85'),
 'dayu_platform._ledger_effect_operation_v2(uuid,uuid,bigint)': ('34ed77142e6c84480366e2ede4e9be6b4aa986e59d8ff1f93fb6b9baf5a11f87',
                                                                 '4b6acd020b1ff1c61c546dea0266f37d555215abe938ae827e63b2bc00b84bfa',
                                                                 '58a4e5bbf7352765a970f1a191c8a7b2c7b28ede17163385061dc988c66ce775',
                                                                 '4925031f3e8e1083cb6d05806bf2405437dde879a288135455f85031faf06235'),
 'dayu_platform._ledger_native_effect_operation_v1_internal(uuid,uuid,bigint,dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])': ('7cc6c8c37878878cbe1baea25a5aa8134c0bec2ad8c4b5121ca0c7f27b9bd5a8',
                                                                                                                                                                   '24db84ac076d48e55182872af1b5aea5fea2e010932cae53ae4eec55bef5466b',
                                                                                                                                                                   'eb382a048f749e27bbf642eb039835ebd46a2f29c7fc7f27afee1b6fb6a932aa',
                                                                                                                                                                   '39ef81562b161c46bd6a8046c89a42460069a95dea3ea6e24b35a3febc2880a1'),
 'dayu_platform._ledger_opening_plan_v2(uuid,uuid,bigint)': ('58b2a131d88e29d7a767463edf2b2f9464894b222ca75c992af4f856c93d1e63',
                                                             'edc66c2577e8f1778b87a2ea77c15270c64560a165d994af1459b9dc3a1f130a',
                                                             '97b54e42f14187be1b76852f2e1df8f0cdcdc10c8da74a260253e5f910b4a9b9',
                                                             '4f0bd33c5d19e90b27b7e524d433acef09fb318ec11b34feb637af3d5ab72d64'),
 'dayu_platform._normal_settlement_effect_plan_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamp with time zone,integer)': ('eddf6bb57cd8d187343da1c4b424979174257a0cb1ec2c022dfadcf4369b9425',
                                                                                                                                                                                                                                                                                                                 'a417c5b96ec35d059b1497918c6e0373cd02b700d65c306a23be95bf9cca89d6',
                                                                                                                                                                                                                                                                                                                 'ce999be5477bfb552faaf95c6a7f2096fb7893177e92840364fbde22fd6bb633',
                                                                                                                                                                                                                                                                                                                 'd2f87fe095ec4127818be5457e08ea7cdf8109619c6183a46ff2ff72d5e0df1f'),
 'dayu_platform.fee_positive_population_exact_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots)': ('4ed23411f23000f0e68d9fe536d15ecebb9be24e84b7e924cbc6008fe11b8606',
                                                                                                                                                                                   'e5fe5a4ab0fdeb69037d4c27693496528edac6218b535b15917b0f5e6e2db464',
                                                                                                                                                                                   'e3a6bea8c4ac065829c6f8aedb8dc8a8fac320382d0e87418eae559af897152b',
                                                                                                                                                                                   'd788ea533e42ff5d69182c0d00a3b72e3d1cb205a4cb205e8cf96ed338e996e1'),
 'dayu_platform.parse_pg_retained_canonical_document_v1(bytea)': ('2ce01dd78cc79dc75f71bf8e9c43c2e33a16524ebaf3d78ea762c8cf1aaf42e9',
                                                                  '53150fbbf338be6e2711373b29d5a464fa4c7e647ff9e9b4dc65a467631d0f81',
                                                                  '589348935f25ee94b734a17f6d471cdc1acd3b3f15c1141b507c5e5ad1c4b077',
                                                                  'e417a1a3b80ca9e11dfdc74593c2d2f882f443e0b076419c0ca209ee5f9aa455'),
 'dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)': ('ddc0a6baf2200aa64351c18659a4361492ef9cc772af50c69c75ec3732fd6b5a',
                                                                                      'c3bd8da5de042a03efd18d1d2039ed6acbe29831cca70ac799d9fc2e241c3b84',
                                                                                      '3864ec2ee7777dfbd1cfc6f66fafa9907124feec6bf0c6c66548115026dd742a',
                                                                                      '736f08e838250eecc0dfc7f2ce92ab7a7677537826bdc53fe9f81f767ffe55db'),
 'dayu_shadow_execution._check_buy_market_reference_v1(uuid,uuid)': ('c647d5e0b16b28910a7250f901fdfc43226ce965ac21bf031d2604936e183564',
                                                                     '00c0c8c191ee6c7c16848f24755ea8920680fafdbc76f28c9464fe040624f453',
                                                                     '07ba763a9d5aa5a36ee1cb41f23b23bce3646aa4b6a0287d6b27404d5483c13d',
                                                                     '07b6271cbea339955ed4c09716a305a0a70a512102c136721397b6776315bf09'),
 'dayu_shadow_execution._read_single_buy_population_v1(uuid,uuid)': ('6c88c58ddae3a16392865c73de4988e990be1849d9fac1cdcb4d2c9a3e2fe0db',
                                                                     'f952fe6ab054baf7f2bd126dde5588b948b08a5e37bb3bb9c36002a3b77d6f82',
                                                                     'be02b90decd9ba09cfba6cdfd2c1efb5c93165fc559973f9641cd4466f8eb5b9',
                                                                     'af6cfcb3777fffc1ea235ead1fd6f11f38855e0e8b43c31227c476e43550edf9'),
 'dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)': ('7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921',
                                                                               '0e0f5dbf13a47581a23d42059b49569f02d030f8b4113537f76dd2f9b7e3599a',
                                                                               '8149f94be239022335409ec71ca72a5eed29f38d67da51add3399c025344fb22',
                                                                               '95c225b76bed3f6ffe463acf62b7115da784e098db2fd96bc4ddf07c6b9bb9d8')}
_PROTECTED = {'dayu_platform._normal_settlement_append_event_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_heads,dayu_platform.execution_effect_bundles,text,timestamp with time zone)': ('af7a62c5b9ce00963055ad426e48be3ab696acd762c412fee5ce400f22bda0ac',
                                                                                                                                                                                                                                                                                                                        'd1d0123fcd2210bdf3361a7fb8265c6df931c0ad0fb90dfc228bc152fbf279cf'),
 'dayu_platform._normal_settlement_economic_v1_internal(uuid,uuid)': ('75588cb499ba59e468e39df690d1fb583e0b27e219a7aa36bbdb8531cf550d71',
                                                                      '8fbccf7b5887aceca5dbd85913c491f9d16d11964e2989ff4e314277619e4532'),
 'dayu_platform._normal_settlement_effect_v1_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamp with time zone,integer,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],dayu_platform.shadow_projection_receipts,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,bytea)': ('db81d87578cc1ec089c072cb11525badd6f134c8a942ec9f31eff94a233db1a3',
                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     '777f6a4dfaa919681971b503d74587d40742a843372dc4b1edf45bb82ef1f770'),
 'dayu_platform._post_ledger_transaction_v1_internal(dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])': ('d5a02b72279c4a8fc13bf2cb89b2d9f8143d14246f118253b55d285920e635ee',
                                                                                                                                           '8b22691c474bafbc55370a5d5998b448520763be6b9fed6949b0528174a7109c'),
 'dayu_platform._stage_o15_assert_system_v1(uuid)': ('b62dda1586c256ad544c31b431e1853cb993a9ccb4e0bcbf78013660ec6a8c14',
                                                     '19e7ccc473d5a849ecb7ee18946bd2c33b993ef889293f0e78272a11d4790a4b')}
_ACL_NAMES = frozenset(('column:dayu_platform.baseline_allocation_batches.row_version',
 'column:dayu_platform.baseline_allocation_batches.sealed_at',
 'column:dayu_platform.quant_artifacts.row_version',
 'column:dayu_platform.quant_artifacts.sealed_at',
 'column:dayu_platform.quant_artifacts.state',
 'column:dayu_platform.quant_decision_batches.created_at',
 'column:dayu_platform.quant_decision_batches.ineligible_finalization_receipt_id',
 'column:dayu_platform.quant_decision_batches.ineligible_finalization_receipt_sha256',
 'column:dayu_platform.quant_decision_batches.ineligible_finalization_receipt_version',
 'column:dayu_platform.quant_decision_batches.ineligible_finalization_row_version',
 'column:dayu_platform.quant_decision_batches.ineligible_finalization_state',
 'column:dayu_platform.quant_decision_batches.ineligible_finalized_at',
 'column:dayu_platform.quant_decision_batches.ineligible_proposal_line_root_sha256',
 'column:dayu_platform.quant_decision_batches.ineligible_treatment_root_sha256',
 'column:dayu_platform.shadow_cash_accounts.balance_minor',
 'column:dayu_platform.shadow_cash_accounts.last_candidate_id',
 'column:dayu_platform.shadow_cash_accounts.last_decision_batch_id',
 'column:dayu_platform.shadow_cash_accounts.last_decision_batch_sha256',
 'column:dayu_platform.shadow_cash_accounts.last_decision_batch_version',
 'column:dayu_platform.shadow_cash_accounts.last_effect_bundle_id',
 'column:dayu_platform.shadow_cash_accounts.last_effect_bundle_sha256',
 'column:dayu_platform.shadow_cash_accounts.last_effect_bundle_version',
 'column:dayu_platform.shadow_cash_accounts.last_effect_kind',
 'column:dayu_platform.shadow_cash_accounts.last_effect_ordinal',
 'column:dayu_platform.shadow_cash_accounts.last_execution_window_id',
 'column:dayu_platform.shadow_cash_accounts.last_security_id',
 'column:dayu_platform.shadow_cash_accounts.last_unit_id',
 'column:dayu_platform.shadow_cash_accounts.last_unit_sha256',
 'column:dayu_platform.shadow_cash_accounts.last_unit_version',
 'column:dayu_platform.shadow_cash_accounts.ledger_cursor',
 'column:dayu_platform.shadow_cash_accounts.projection_sha256',
 'column:dayu_platform.shadow_cash_accounts.reserved_minor',
 'column:dayu_platform.shadow_portfolios.created_at',
 'column:dayu_platform.shadow_portfolios.head_economic_commit_ordinal',
 'column:dayu_platform.shadow_portfolios.head_economic_commit_sha256',
 'column:dayu_platform.shadow_portfolios.head_economic_manifest_root_sha256',
 'schema:dayu_platform'))


def _ordered(values: Iterable[Json]) -> list[Json]:
    """按协议的 UTF-8 字节顺序排列 values，返回稳定列表。"""
    return sorted(values, key=json_bytes)


def _role_slots(witness: Row) -> None:
    """确认 witness 的三个实际登录槽一致且权限形状正确，否则抛 MatchError。"""
    slots = list(map(as_row, as_array(witness["role_slots"])))
    require({as_text(row["slot"]) for row in slots} == {"Q0_PUBLISHER", "R21_REVIEW", "O16_RUN"}
            and len(slots) == len({as_int(row["login_oid"]) for row in slots}) == 3
            and len({as_text(row["tenant_id"]) for row in slots}) == 1, "MATCH_BOUND_ROLE_SLOTS")
    for row in slots:
        require(row["rolcanlogin"] is True and type(row["rolinherit"]) is bool
                and row["rolinherit"] == (row["slot"] != "Q0_PUBLISHER")
                and all(row[name] is False for name in ("rolsuper", "rolcreaterole", "rolcreatedb",
                                                       "rolreplication", "rolbypassrls")), "MATCH_BOUND_ROLE_FLAGS")


def _packet(source: SnapshotInput, stage: str) -> ParsedCataloguePacket:
    """核对 source 的 stage、库/后端与原始字节绑定，失配抛 MatchError。"""
    hashes = SnapshotHashes(digest(source.raw_catalog_json), digest(source.r3_witness_json),
                            digest(source.typed_fields_json))
    raw = {key: as_text(value) for key, value in as_row(read_json(source.raw_catalog_json)).items()}
    envelope = as_row(read_json(source.r3_witness_json))
    typed = as_row(read_json(source.typed_fields_json))
    require(set(envelope) == {"snapshot", "raw_catalog_sha256", "witness"}
            and envelope["snapshot"] == stage and envelope["raw_catalog_sha256"] == hashes.raw_catalog_sha256,
            "MATCH_RAW_R3_PROVENANCE")
    witness = as_row(envelope["witness"])
    require(frozenset(witness) == _WITNESS_KEYS and frozenset(typed) == _TYPED_KEYS, "MATCH_WITNESS_SHAPE")
    require(tuple(typed[key] for key in ("schema_version", "scope", "stage", "raw_catalog_sha256", "r3_witness_sha256"))
            == (1, _TYPED_SCOPE, stage, hashes.raw_catalog_sha256, hashes.r3_witness_sha256),
            "MATCH_TYPED_PROVENANCE")
    require(typed["server_version"] == witness["server_version"] == _SERVER_VERSION
            and all(as_int(typed[key]) == as_int(witness[key]) > 0 for key in ("database_oid", "backend_pid")),
            "MATCH_PACKET_ROOT")
    require(as_row(typed["database_collation"])["database_oid"] == witness["database_oid"], "MATCH_COLLATION_DATABASE")
    require(raw.keys() == as_row(witness["raw_catalog_keys"]).keys(), "MATCH_RAW_SCOPE")
    _role_slots(witness)
    return ParsedCataloguePacket(raw, witness, typed, hashes)


def _native_scope(witness: Row, typed: Row) -> tuple[dict[Address, Row], dict[tuple[str, str], Row],
                                                    dict[tuple[str, str], Row], dict[str, int]]:
    """对 witness 和 typed 的类、列和具体地址建索引，重复或漂移抛 MatchError。"""
    originals: dict[Address, Row] = {}
    for row in map(as_row, as_array(witness["native_identities"])):
        physical = native_address(row)
        require(physical not in originals, "MATCH_NATIVE_DUPLICATE_IDENTITY")
        originals[physical] = row
    raw_columns = list(map(as_row, as_array(witness["catalog_class_declarations"])))
    declarations = {(as_text(row["catalog_class"]), as_text(row["attname"])): row for row in raw_columns}
    require(len(declarations) == len(raw_columns), "MATCH_NATIVE_DUPLICATE_COLUMN")
    classes = class_ids(witness)
    require(classes.setdefault("pg_tablespace", _PG_TABLESPACE_CLASS) == _PG_TABLESPACE_CLASS,
            "MATCH_TABLESPACE_CLASS")
    return originals, declarations, _direct_declarations(typed, declarations, classes), classes


def _direct_declarations(
    typed: Row, declarations: dict[tuple[str, str], Row], classes: dict[str, int],
) -> dict[tuple[str, str], Row]:
    """交叉核对 typed 的直接引用声明与原声明，失配或重复抛 MatchError。"""
    for row in map(as_row, as_array(typed["targets"])):
        name, oid = as_text(row["catalog_class"]), as_int(row["classid"])
        require(classes.setdefault(name, oid) == oid, "MATCH_DIRECT_TARGET_CLASS_ID")
    direct: dict[tuple[str, str], Row] = {}
    for row in map(as_row, as_array(typed["field_declarations"])):
        key = as_text(row["source_catalog"]), as_text(row["field"])
        require(key not in direct, "MATCH_DIRECT_DUPLICATE_DECLARATION")
        prior = declarations[key]
        require(all(row[field] == prior[field] for field in ("attnum", "atttypid", "type_schema", "type_name"))
                and as_int(row["target_classid"]) == classes[as_text(row["target_catalog"])],
                "MATCH_DIRECT_COLUMN_DECLARATION")
        direct[key] = row
    require(len(direct) == _FIELD_COUNT, "MATCH_NATIVE_DECLARATION_SCOPE")
    return direct


def _direct_targets(typed: Row, originals: dict[Address, Row], symbols: Symbols) -> dict[Address, Row]:
    """将 typed 目标与 originals 交叉验证，重复或不一致抛 MatchError。"""
    targets: dict[Address, Row] = {}
    for row in map(as_row, as_array(typed["targets"])):
        physical = native_address(row)
        require(physical in symbols and physical not in targets, "MATCH_DIRECT_TARGET_ADDRESS")
        prior = originals.get(physical)
        if prior is not None:
            require({k: v for k, v in prior.items() if k != "status"} ==
                    {k: v for k, v in row.items() if k != "facts"}, "MATCH_DIRECT_R3_IDENTITY")
        targets[physical] = row
    return targets


def _direct_items(
    row: Row, declaration: Row, targets: dict[Address, Row], symbols: Symbols, seen: set[Address],
) -> list[Json]:
    """验证 row 引用的形状与类型，按序返回符号；失配抛 MatchError。"""
    shape = as_text(row["shape"])
    low, high = row["lower_bound"], row["upper_bound"]
    parts: list[Json] = []
    for ordinal, item in enumerate(map(as_row, as_array(row["items"])), 0 if shape == "SCALAR" else 1):
        disp, value = as_text(item["disposition"]), as_int(item["value"])
        require(as_int(item["ordinal"]) == ordinal and disp in _DISPOSITIONS, "MATCH_DIRECT_ITEM")
        if shape == "ARRAY":
            require(as_int(item["subscript"]) == as_int(low) + ordinal - 1, "MATCH_DIRECT_ARRAY_ORDINAL")
        else:
            require(item["subscript"] is None and low is None and high is None, "MATCH_DIRECT_SCALAR_POSITION")
        resolved: Json = value
        if disp == "TARGET":
            ref = address(as_array(item["target"]))
            require(ref[0] == declaration["target_classid"] and
                    targets[ref]["catalog_class"] == declaration["target_catalog"], "MATCH_DIRECT_TARGET_TYPE")
            require(value == (ref[2] if ref[2] else ref[1]), "MATCH_DIRECT_VALUE_REF")
            seen.add(ref)
            resolved = symbols[ref]
        else:
            require(item["target"] is None and value == 0, "MATCH_DIRECT_SENTINEL")
        parts.append((ordinal, item["subscript"], disp, resolved))
    cardinality = declaration["cardinality"]
    if cardinality == "SCALAR":
        require((shape == "SCALAR" and len(parts) == 1) or (shape == "NULL" and not parts), "MATCH_DIRECT_SCALAR_SHAPE")
    elif shape == "ARRAY":
        require(cardinality == "ARRAY" and len(parts) == as_int(high) - as_int(low) + 1, "MATCH_DIRECT_ARRAY_SHAPE")
    else:
        require(cardinality == "ARRAY" and shape in {"NULL", "EMPTY"} and not parts, "MATCH_DIRECT_NULL_EMPTY_SHAPE")
    return parts


def _direct_scope(
    packet: ParsedCataloguePacket, raw_rows: dict[str, Row], declarations: dict[tuple[str, str], Row],
    targets: dict[Address, Row], symbols: Symbols,
) -> str:
    """计算 packet 的全部直接字段口径摘要，缺字段或引用失配抛 MatchError。"""
    physical_by_key = as_row(packet.witness["raw_catalog_keys"])
    seen: set[Address] = set()
    values: dict[tuple[str, Symbol, str], Json] = {}
    for row in map(as_row, as_array(packet.typed["source_fields"])):
        physical = native_address(row)
        field, catalog = as_text(row["field"]), as_text(row["source_catalog"])
        key = catalog, symbols[physical], field
        require(key not in values, "MATCH_DIRECT_DUPLICATE_SOURCE")
        raw_key = row["raw_key"]
        if raw_key is not None:
            name = as_text(raw_key)
            require(address(as_array(physical_by_key[name])) == physical and row["source_scope"] == "RAW"
                    and raw_rows[name][field] == row["raw_value"], "MATCH_DIRECT_RAW_CROSSCHECK")
        else:
            require(row["source_scope"] in {"BOUNDED_TOAST", "R3_ENDPOINT"}, "MATCH_DIRECT_AUX_SCOPE")
        values[key] = (row["source_scope"], row["shape"], row["lower_bound"], row["upper_bound"],
                       _direct_items(row, declarations[catalog, field], targets, symbols, seen))
    require(seen == targets.keys(), "MATCH_DIRECT_TARGET_CLOSURE")
    return digest(json_bytes(_ordered(values.items())))


def _qualified_namespace(row: Row, catalog_name: str, namespace_class: int, symbols: Symbols) -> str:
    """读取 row 的实际 catalog_name 指向的命名空间，证据缺失抛 MatchError。"""
    oid = as_int(as_row(row["facts"])[catalog_name])
    names = as_array(row["object_names"])
    require(oid > 0 and len(names) == 2, "MATCH_QUALIFIED_NATIVE_NAMESPACE")
    schema = as_text(names[0])
    explicit = symbols.get((namespace_class, oid, 0))
    if explicit is None:
        require(oid == _PG_CATALOG_NAMESPACE and schema == "pg_catalog", "MATCH_UNWITNESSED_NATIVE_NAMESPACE")
    else:
        require(explicit[0] == "pg_namespace" and explicit[2] == (schema,), "MATCH_NATIVE_NAMESPACE_DISAGREES")
    return schema


def _routine_target(row: Row, classes: dict[str, int], symbols: Symbols) -> Row:
    """核对 row 的实际例程参数类型并返回可比较属性，未知 OID 拒绝。"""
    facts = dict(as_row(row["facts"]))
    facts["pronamespace"] = _qualified_namespace(row, "pronamespace", classes["pg_namespace"], symbols)
    require(facts["proname"] == as_array(row["object_names"])[1], "MATCH_PROC_NATIVE_NAME")
    args = as_array(row["object_args"])
    for oid, arg in zip(map(as_int, as_array(facts.pop("proargtypes"))), args, strict=True):
        require(oid > 0, "MATCH_PROC_ARGUMENT_OID")
        candidate = symbols.get((classes["pg_type"], oid, 0))
        if candidate is None:
            require((oid, arg) == (_PG_ANYARRAY_TYPE, "pg_catalog.anyarray"), "MATCH_UNWITNESSED_NATIVE_ARGUMENT")
        else:
            require(candidate[0] == "pg_type" and candidate[2] == (arg,), "MATCH_NATIVE_ARGUMENT_DISAGREES")
    facts["native_arguments"] = args
    return facts


def _target_facts(
    typed: Row, targets: dict[Address, Row], classes: dict[str, int], symbols: Symbols,
) -> Row:
    """从 typed 和 targets 形成当前基线事实，类型目标漂移抛 MatchError。"""
    db = {key: value for key, value in as_row(typed["database_collation"]).items() if key != "database_oid"}
    collations: list[Json] = []
    routines: list[Json] = []
    for physical, row in targets.items():
        if row["catalog_class"] == "pg_collation":
            facts = dict(as_row(row["facts"]))
            facts["collnamespace"] = _qualified_namespace(row, "collnamespace", classes["pg_namespace"], symbols)
            require(facts["collname"] == as_array(row["object_names"])[1], "MATCH_COLLATION_NATIVE_NAME")
            collations.append((symbols[physical], facts))
        elif row["catalog_class"] == "pg_proc":
            routines.append((symbols[physical], _routine_target(row, classes, symbols)))
    extensions = [(symbols[classes["pg_extension"], as_int(row["oid"]), 0], {k: v for k, v in row.items() if k != "oid"})
                  for row in map(as_row, as_array(typed["extension_facts"]))]
    relation_class = classes["pg_class"]
    toast: list[Json] = []
    for row in map(as_row, as_array(typed["toast_attributes"])):
        attr = address((relation_class, row["attrelid"], row["attnum"]))
        owner = address((relation_class, row["owner_oid"], 0))
        toast.append((symbols[attr], symbols[owner], row["attname"], row["attisdropped"], row["expected_relnatts"]))
    return {"database_collation": db, "collations": _ordered(collations), "routine_targets": _ordered(routines),
            "extensions": _ordered(extensions), "toast_attributes": _ordered(toast)}


def _membership_scope(
    raw_rows: dict[str, Row], witness: Row, symbols: Symbols, originals: dict[Address, Row],
    classes: dict[str, int],
) -> list[Json]:
    """读取各真实成员关系和布尔授权，raw 与 witness 失配抛 MatchError。"""
    raw_keys = as_row(witness["raw_catalog_keys"])
    membership_class, role_class = classes["pg_auth_members"], classes["pg_authid"]
    covered: set[Address] = set()
    portable: list[tuple[tuple[Symbol, ...], tuple[Json, ...]]] = []
    for key, row in raw_rows.items():
        if kind_of(key) != "membership":
            continue
        require(frozenset(row) == _PRESERVED_MEMBERSHIP_FIELDS, "MATCH_MEMBERSHIP_ROW_SHAPE")
        oid = catalog_oid(row["oid"])
        physical = address((membership_class, oid, 0))
        require(key == f"membership:{oid}" and address(as_array(raw_keys[key])) == physical and physical not in covered,
                "MATCH_MEMBERSHIP_RAW_ADDRESS")
        covered.add(physical)
        roles = tuple(symbols[role_class, catalog_oid(row[field]), 0] for field in ("roleid", "member", "grantor"))
        require(symbols[physical] == ("membership", roles), "MATCH_MEMBERSHIP_NATIVE_IDENTITY")
        options = tuple(row[field] for field in ("admin_option", "set_option", "inherit_option"))
        require(all(type(value) is bool for value in options), "MATCH_MEMBERSHIP_OPTION_TYPE")
        portable.append((roles, options))
    require(covered == {key for key, row in originals.items() if row["catalog_class"] == "pg_auth_members"}
            and len(portable) == len({row[0] for row in portable}), "MATCH_MEMBERSHIP_COVERAGE")
    return _ordered(portable)


def _scope_digest(packet: ParsedCataloguePacket, symbols: Symbols) -> str:
    """根据 packet 和 symbols 重制原 V2 字段口径摘要，失配抛 MatchError。"""
    originals, declarations, direct_decl, classes = _native_scope(packet.witness, packet.typed)
    targets = _direct_targets(packet.typed, originals, symbols)
    raw_rows = {key: as_row(read_json(value)) for key, value in packet.raw.items()}
    facts = _target_facts(packet.typed, targets, classes, symbols)
    return digest(json_bytes({
        "raw_declarations": _ordered(tuple(row[key] for key in _RAW_DECLARATION) for row in declarations.values()),
        "direct_declarations": _ordered(tuple(row[key] for key in _DIRECT_DECLARATION) for row in direct_decl.values()),
        "direct_values_sha256": _direct_scope(packet, raw_rows, direct_decl, targets, symbols),
        **facts,
        "membership_scope": _membership_scope(raw_rows, packet.witness, symbols, originals, classes),
    }))


def _physical_graphs(witness: Row) -> _PhysicalGraph:
    """读取完整 witness 物理依赖多重集，非法锚点或依赖字段抛 MatchError。"""
    raw_keys = as_row(witness["raw_catalog_keys"])
    anchors = {address(as_array(value)) for value in raw_keys.values()}
    relation_class = class_ids(witness)["pg_class"]
    for pair in map(as_row, as_array(witness["bounded_toast_and_index"])):
        anchors.update(address((relation_class, pair[key], 0)) for key in ("toast_oid", "index_oid"))
    graphs: _PhysicalGraph = {}
    for name, known in (("pg_depend", frozenset("aein")), ("pg_shdepend", frozenset("aor"))):
        edges: Counter[_PhysicalEdge] = Counter()
        fields = _EDGE_REQUIRED if name == "pg_depend" else _EDGE_REQUIRED | {"dbid"}
        values = as_array(witness[name])
        for row in map(as_row, values):
            deptype = as_text(row["deptype"])
            require(frozenset(row) == fields and deptype in known, "MATCH_EDGE_SHAPE")
            src, dst = native_address(row), native_address(row, "ref")
            require(any(point in anchors or (point[0], point[1], 0) in anchors for point in (src, dst)),
                    "MATCH_EDGE_ANCHOR")
            dbid = None
            if name == "pg_shdepend":
                dbid = as_int(row["dbid"])
                require(dbid in (0, witness["database_oid"]) and dst[2] == 0, "MATCH_SHARED_EDGE_ROOT")
            edges[dbid, src, dst, deptype] += 1
        require(edges.total() == len(values), "MATCH_PHYSICAL_EDGE_MULTIPLICITY")
        graphs[name] = edges
    return graphs


def _translate_edges(edges: Counter[_PhysicalEdge], symbols: Symbols) -> Counter[_SymbolicEdge]:
    """按 symbols 转换已计数 edges，缺失端点或数量变化时拒绝。"""
    translated: Counter[_SymbolicEdge] = Counter()
    for (dbid, src, dst, deptype), count in edges.items():
        scope = "local" if dbid is None else "shared" if dbid == 0 else "current"
        translated[scope, symbols[src], src[2], symbols[dst], dst[2], deptype] += count
    require(translated.total() == edges.total(), "MATCH_PROJECTED_EDGE_MULTIPLICITY")
    return translated


def _verify_persistence(before: Symbols, after: Symbols) -> None:
    """确认 before/after 共存对象和地址都保持原身份，错配抛 MatchError。"""
    old = {symbol: physical for physical, symbol in before.items()}
    new = {symbol: physical for physical, symbol in after.items()}
    require(len(old) == len(before) and len(new) == len(after), "MATCH_SYMBOL_ADDRESS_BIJECTION")
    for symbol in old.keys() & new.keys():
        require(old[symbol] == new[symbol], f"MATCH_SYMBOL_REIDENTIFIED:{symbol[0]}")
    for physical in before.keys() & after.keys():
        require(before[physical] == after[physical], f"MATCH_ADDRESS_REBOUND:{before[physical][0]}")


def _graph_delta(
    old: _PhysicalGraph, new: _PhysicalGraph, old_symbols: Symbols, new_symbols: Symbols,
) -> dict[str, Json]:
    """计算 old/new 的原始差量，再核符号多重集相等，失配抛 MatchError。"""
    result: dict[str, Json] = {}
    for name, prior in old.items():
        current = new[name]
        added = _translate_edges(current - prior, new_symbols)
        removed = _translate_edges(prior - current, old_symbols)
        before, after = _translate_edges(prior, old_symbols), _translate_edges(current, new_symbols)
        require(added == after - before and removed == before - after, "MATCH_PHYSICAL_SYMBOLIC_EDGE_DELTA")
        result[name] = {
            "before": (digest(json_bytes(_ordered(before.items()))), before.total()),
            "after": (digest(json_bytes(_ordered(after.items()))), after.total()),
            "added": _ordered(added.items()),
            "removed": _ordered(removed.items()),
        }
    return result


def _protected_originals(before: RawCatalog, after: RawCatalog) -> None:
    """验证 before/after 的五个未变化保护例程，身份或正文变化抛 MatchError。"""
    found: set[str] = set()
    for key, raw in before.items():
        if kind_of(key) != "routine":
            continue
        row = as_row(read_json(raw))
        signature = as_text(row["signature"])
        if signature not in _PROTECTED:
            continue
        require(signature not in found and raw == after[key], "MATCH_PROTECTED_ROUTINE_IDENTITY")
        require((digest(as_text(row["prosrc"])), digest(as_text(row["definition"]))) == _PROTECTED[signature],
                "MATCH_PROTECTED_ROUTINE_BODY")
        found.add(signature)
    require(found == _PROTECTED.keys(), "MATCH_PROTECTED_ROUTINE_SCOPE")


def _body_transition(before: Row, after: Row, target: Address, fields: tuple[str, ...]) -> str:
    """核对 before/after 的原正文对和 target OID，失配抛 MatchError。"""
    signature = as_text(before["signature"])
    require(after["signature"] == signature and fields == ("definition", "prosrc")
            and catalog_oid(before["oid"]) == catalog_oid(after["oid"]) == target[1],
            "MATCH_ROUTINE_BODY_ONLY")
    digests = tuple(digest(as_text(row[field])) for row in (before, after) for field in ("prosrc", "definition"))
    require(digests == _BODIES[signature], "MATCH_ROUTINE_BODY_TRANSITION")
    return signature


@dataclass(frozen=True, slots=True)
class _ProjectedDelta:
    """独立匹配的 portable 差量与准确本库记录。"""

    added: list[Json]
    changed: list[Json]
    local: tuple[ValidatedRowChange, ...]


def _project_delta(
    before: ParsedCataloguePacket, after: ParsedCataloguePacket, added: set[str], changed: set[str],
    prior_symbols: Symbols, live_symbols: Symbols,
) -> _ProjectedDelta:
    """构建给定 added/changed 的完整单库差量，超出原批准范围抛 MatchError。"""
    older = index_row_witness(before.raw, before.witness, before.typed, changed, prior_symbols)
    newer = index_row_witness(after.raw, after.witness, after.typed, added | changed, live_symbols)
    _protected_originals(before.raw, after.raw)
    added_rows: list[Json] = []
    changed_rows: list[Json] = []
    local: list[tuple[str, Symbol, ValidatedRowChange]] = []
    bodies: set[str] = set()
    acl: set[str] = set()
    for key in sorted(added | changed):
        kind = kind_of(key)
        post = as_row(read_json(after.raw[key]))
        identity, live_fields = project_row(key, post, newer)
        target = newer.raw_keys[key]
        old_hash = None
        fields: tuple[str, ...] = ()
        if key in changed:
            prev = as_row(read_json(before.raw[key]))
            old_id, old_fields = project_row(key, prev, older)
            require(old_id == identity and older.raw_keys[key] == target, "MATCH_PHYSICAL_REIDENTIFICATION")
            fields = tuple(sorted(name for name in post if post[name] != prev[name]))
            require(not relation_physical_fields_changed(kind, fields), "MATCH_LOCAL_RELATION_METADATA_CHANGED")
            if kind == "routine":
                bodies.add(_body_transition(prev, post, target, fields))
            historical = shared_historical_name(kind, identity)
            if historical is not None and historical in _ACL_NAMES:
                require(acl_field(kind) in fields, "MATCH_ORIGINAL_ACL_KEY_UNCHANGED")
                acl.add(historical)
            changed_rows.append((kind, identity, fields, old_fields, live_fields))
            old_hash = digest(before.raw[key])
        else:
            added_rows.append((kind, identity, live_fields))
        local.append((kind, identity, ValidatedRowChange(key, old_hash, digest(after.raw[key]), target, fields)))
    require(bodies == _BODIES.keys() and acl == set(_ACL_NAMES) and len(local) == _ROW_COUNT,
            "MATCH_LEGACY_BODY_ACL_SCOPE")
    ordered = tuple(value for _, _, value in sorted(local, key=lambda item: json_bytes((item[0], item[1]))))
    return _ProjectedDelta(added_rows, changed_rows, ordered)


def _compile(before: ParsedCataloguePacket, after: ParsedCataloguePacket) -> tuple[bytes, tuple[ValidatedRowChange, ...]]:
    """重制 before/after 的完整原 V2 描述符及本库行绑定，漂移抛 MatchError。"""
    require(all(before.witness[field] == after.witness[field] for field in ("database_oid", "backend_pid", "role_slots")),
            "MATCH_CURRENT_ROOT_MIXED")
    old_keys, new_keys = before.raw.keys(), after.raw.keys()
    added = new_keys - old_keys
    changed = {key for key in old_keys & new_keys if before.raw[key] != after.raw[key]}
    require(not old_keys - new_keys and Counter(map(kind_of, added)) == _ADDED_COUNTS
            and Counter(map(kind_of, changed)) == _CHANGED_COUNTS, "MATCH_DELTA_KEY_CLASSES")
    old_symbols = native_symbols(before.witness, before.raw, before.typed)
    new_symbols = native_symbols(after.witness, after.raw, after.typed)
    old_graph, new_graph = _physical_graphs(before.witness), _physical_graphs(after.witness)
    _verify_persistence(old_symbols, new_symbols)
    edges = _graph_delta(old_graph, new_graph, old_symbols, new_symbols)
    scope = {_STAGES[0]: _scope_digest(before, old_symbols), _STAGES[1]: _scope_digest(after, new_symbols)}
    projection = _project_delta(before, after, added, changed, old_symbols, new_symbols)
    old_ids, new_ids = set(old_symbols.values()), set(new_symbols.values())
    descriptor = json_bytes({
        "format": _FORMAT,
        "server_version_num": int(_SERVER_VERSION),
        "ordered_assets_sha256": _ASSETS_SHA,
        "input_scope_schema_sha256": digest(json_bytes(scope)),
        "identities": _ordered((symbol, symbol in old_ids, symbol in new_ids) for symbol in old_ids | new_ids),
        "added": _ordered(projection.added),
        "changed": _ordered(projection.changed),
        "dependency_edges": edges,
    })
    return descriptor, projection.local


def validate_current_delta(
    descriptor_bytes: bytes, before: SnapshotInput, after: SnapshotInput,
    *, app: AppLogin | None = None,
) -> ValidatedLocalRowDelta:
    """核对当前 before/after，返回本根行绑定。已明确的 app 单独验明实际授权，失配时拒绝。"""
    descriptor_sha = digest(descriptor_bytes)
    require(descriptor_sha == CATALOGUE_DESCRIPTOR_SHA256, "MATCH_PINNED_ACCEPTED_DESCRIPTOR")
    try:
        prior, current = _packet(before, _STAGES[0]), _packet(after, _STAGES[1])
        if app is not None:
            prior, current = normalize_app_login_pair(prior, current, app)
        candidate, local = _compile(prior, current)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MatchError(f"MATCH_CURRENT_EVIDENCE:{type(exc).__name__}") from None
    require(candidate == descriptor_bytes, "MATCH_PORTABLE_DESCRIPTOR_DIFFERS")
    return ValidatedLocalRowDelta(descriptor_sha, prior.hashes, current.hashes, local)
