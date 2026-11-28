"""只读重放冻结基础义务并记录v4候选源码后继；历史快照、源码证据均不是运行证明。"""

import argparse
import ast
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_function_bodies as body_audit
from utils import check_q60_creation_policy as policy
from utils import check_q60_cross_migration as cross
from utils import check_q60_install_order as order
from utils import q60_generated_selectors as generated
from utils import q60_pg16_ast as pgast
from utils import q60_obligations_v4_pins as v4_pins
from utils import q60_obligations_v5_pins as v5_pins
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = "docs/plans/q60-formal-20261125/"
_POLICY = _DIRECTORY + "creation-policy-v2.json"
_BASE = _DIRECTORY + "install-order-v1.json"
_CROSS = _DIRECTORY + "cross-migration-preconditions-v1.json"
_GENERATED = _DIRECTORY + "generated-selectors-v1.json"
_REPORT = _DIRECTORY + "runtime-obligations-v3.json"
_REPORT_SHA = "596fe83c1031351e2fb0646ad59eb2ded5e5a93ffb258e2a8301a16957cd40cb"
_HISTORICAL_REPORT = _DIRECTORY + "runtime-obligations-v1.json"
_PREVIOUS_REPORT = _DIRECTORY + "runtime-obligations-v2.json"
_HISTORICAL_REPORTS = {1: _HISTORICAL_REPORT, 2: _PREVIOUS_REPORT}
_HISTORICAL_ARTIFACTS: dict[str, tuple[int, str]] = {
    _HISTORICAL_REPORT: (4191825, "5bd4f3354bcd8b342a6d0e6933d74b03ca2dabe56c999c21145d1321ad245357"),
    _DIRECTORY + "runtime-obligations-README.md": (9687, "8aa4a55679a8bc94ef3f466442c54b0af01800058075db5a4971ae886cc5cde1"),
    _PREVIOUS_REPORT: (4196857, "d54d08605e5058b56b33e65bd0e4142cc192a0f3369bb0cf5cb323760361e9df"),
    _DIRECTORY + "runtime-obligations-v2-README.md": (4835, "1b48ef14ec84ed0106261f2dcfd15211971823d0d8e1b9c73477e3c8ca8fd9bd"),
}
_NOT_RUN = "not_run"
_HISTORICAL_INPUT_PINS: dict[str, tuple[int, str]] = {
    "docs/plans/q60-formal-20261125/creation-policy-v2.json": (12115748, "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"),
    "docs/plans/q60-formal-20261125/creation-policy-v1.json": (9541866, "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"),
    "docs/plans/q60-formal-20261125/install-order-v1.json": (7135814, "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"),
    "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json": (5184378, "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"),
    "docs/plans/q60-formal-20261125/formal-input-manifest.json": (2097665, "2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f"),
    "docs/plans/q60-formal-20261125/cross-migration-preconditions-v1.json": (32516, "64667d1ece84e37bbeeb865f25e868ad748bc192eafe566f7cd31b06f58b80a4"),
    "docs/plans/q60-formal-20261125/generated-selectors-v1.json": (30728, "c12f3a5d971e0ff3ff29eb2c0b6dfdf37b8d71996d4782b415f341feff22714c"),
    "utils/check_q60_creation_policy.py": (7726, "34f3ce1c901449d1952dc14c0fc73ffc56d3fa5c737791475e0967c78cf4a4ef"),
    "utils/q60_creation_policy_baseline.py": (16128, "b98d9274396e981a62a3a3c62503143abd5b91f948e54c1c255a47b7f59d0ae8"),
    "utils/check_q60_install_order.py": (35808, "33c640234e36044840c59a1a72a3e62da29682fa1ea977b01dc7ea05e9826887"),
    "utils/check_q60_acl_resolution.py": (25895, "2cd528a7cc2587e8458bbcd68610692ec20998507210a539988924819a3d7788"),
    "utils/build_q60_formal_inputs.py": (34264, "436d8179746001f43621128a4bc88b31cd5239aee0b5d787d8da66fbe2558560"),
    "utils/check_q60_cross_migration.py": (7514, "250982cf04934211d063aaa8de3219cb81766b72b586dd9b94a685b6f3aede1f"),
    "utils/q60_generated_selectors.py": (14983, "6d1214c6868b4d58336515d14dd84d5f256d9050706614381e38b6bac637cec8"),
    "utils/audit_q60_function_bodies.py": (31300, "4bc362e03fb3a6a39f9ede5174cbaeb04c62dbb4d83a623076f3eee4ba9137f1"),
    "utils/q60_pg16_ast.py": (2223, "9a600bde9509ede871e2e75d880a38571fa6188fc12deba18ab1e28446b630e5"),
    "utils/q60_order_runtime.py": (7011, "39c498966de65c7dc42c0874a24347cce104a1586ccee4540edc8f8f58454f59"),
    "utils/run_q60_ordered_prefix.py": (10670, "46e47ab9ed7ab22636365d6cb8056b8fc42daad523bd45ccb2ce327481c8fa65"),
    "utils/run_q60_creation_slice.py": (16386, "92f60b8a3fc043a4ba9283b3ff88c886dcd252b674ea8b63c49bda237be299aa"),
    "utils/q60_post_create.py": (27847, "b3d68cfa7970df5879868df5cac743ab6edbb9d0fd1052dbca1b123571eb0b66"),
    "utils/q60_function_post_create.py": (2384, "b3d848d3aa5f1c66446b2ee41847aeb4bacb590dac6708d3b54a56fa29c0bb54"),
    "utils/q60_table_post_create.py": (12804, "c62213809229b796ced69cbc799beab0bc64686662ff7a4547e80679f6341e96"),
    "utils/q60_type_view.py": (34147, "d5cc80db250a225aa356cd3e6e43a251f241922df601aa815648eed3806e5793"),
    "utils/q60_alter_post_create.py": (26752, "b9aea68d77982f19bb7a99f291ead4bd255ca2f56378d14689e9ef46ea91b487"),
    "utils/q60_acl_post_create.py": (21882, "c4df9df8b0172286ed162c2306d73564b9734768d7cc14320ddc89e712d2ef18"),
    "utils/q60_cross_migration_preconditions.py": (2851, "0e4bdc16974ff28028b6e38cd5a8f7bae73ef8fe7f3b43bec5dc52bebc366e17"),
    "dayu/investment/storage/migrations/_migration_lock.py": (6907, "5ad4ce4590f277d77f57c073a585e6526fb870a2b370f35e1a0070bc24776dd9"),
    "dayu/investment/storage/human_session_migrations/catalog.py": (8029, "ced2dfcd3c4eaa53f14e62d6c39d528e730130011240f9a432a8c1d4662de745"),
}
_V2_SOURCE_UPDATES: dict[str, tuple[int, str]] = {
    "utils/q60_order_runtime.py": (7370, "9be484d63dc50903d2822ec5a92d76fd51bc053f196d5d4b7df28347d702000c"),
    "utils/run_q60_ordered_prefix.py": (17880, "aec15316a972b8caa6b9cf1201269db7551fe45581305f94057de5c924d0ae63"),
}
_PREVIOUS_INPUT_PINS = {**_HISTORICAL_INPUT_PINS, **_V2_SOURCE_UPDATES}
_CURRENT_SOURCE_UPDATES: dict[str, tuple[int, str]] = {
    "utils/run_q60_ordered_prefix.py": (18377, "f12c289982d035d9d11c13938cc1a58b800d42320705a88b94fc14683b6d3e6f"),
    "utils/run_q60_creation_slice.py": (16666, "3aee80a6c973f87311f8c636366cf14236e08d9670dc6e4e9147c3497bcc1856"),
    "utils/q60_post_create.py": (33924, "f26efa1251b4d376d364c30b4f20c959d713a8016b43d4142e793ef7b1da8fdb"),
    "utils/q60_function_post_create.py": (2472, "06d113851c08f8fca2b3f92c131f9d20d450b9591d3688dd732e86703e093a37"),
    "utils/q60_table_post_create.py": (30395, "ff4d6dbdce8fa696c0e99ffc642a24483fc74949d5e7fddbffcd6cc4704bb6ec"),
    "utils/q60_type_view.py": (40703, "a0644660bf10f909b77db0732266b22ee56a38bdf736a8ac78326fb8711d4b2a"),
    "utils/q60_alter_post_create.py": (27881, "83361bc3233d6715e8e61a68916e03a045a31789856e46fcf71f8055ec4a502d"),
}
_SUPPLEMENTAL_SOURCE_PINS: dict[str, tuple[int, str]] = {
    "utils/q60_constraint_post_create.py": (15873, "ba982cfc423ebb052c22af811be621d36e3f41d726fc0a73aec8893b41038808"),
    "utils/q60_native_check.py": (12201, "4dc02a5705fc0d66016b648aafdba35ab469bc88aec8998fa95e45621e16ff9c"),
    "utils/q60_check_binding_catalog.py": (24835, "c75f9d9b314f70868d49be80e60786631383f12ed88972652a9d35a649a49d1e"),
    "utils/q60_pg_node_tree.py": (15034, "444cc007bd8f96a091c95c8ed74c8c7399fe107b2c10d37cce2c14f3643621b2"),
    "utils/q60_sql_expression.py": (12281, "2badbeee86e2250ccebb5ebc678ad84e57c2710cb08ca7391847d745621a585d"),
    "utils/q60_expression_columns.py": (1750, "9b5a18b6afc46b53c252e96b0d0325dd58701be554ec0872787c17ed75521d8b"),
}
_V3_INPUT_PINS = {**_PREVIOUS_INPUT_PINS, **_CURRENT_SOURCE_UPDATES, **_SUPPLEMENTAL_SOURCE_PINS}
_V3_REPORT = _REPORT
_V4_REPORT = _DIRECTORY + "runtime-obligations-v4.json"
_V4_REPORT_SHA = v4_pins.REPORT_SHA256
_HISTORICAL_REPORTS[3] = _V3_REPORT
_HISTORICAL_ARTIFACTS[_V3_REPORT] = (4214368, _REPORT_SHA)
_HISTORICAL_ARTIFACTS[_DIRECTORY + "runtime-obligations-v3-README.md"] = (9537, "c71a0383effaf6fdecc8a2eb75c6f45099f3e972466dd235bd7fa242b30cb540")
_V4_SOURCE_UPDATES: dict[str, tuple[int, str]] = {
    "utils/q60_post_create.py": (39766, "3cb9a0855b11649c90ecd92d9b5304222dad5dec2aa181c45f17c619f4910d80"),
    "utils/run_q60_creation_slice.py": (17284, "e29872ef716b861c02c023cf6a1a6d8ed16e8bcd2e8862c22b0cb8698115af1c"),
    "utils/run_q60_ordered_prefix.py": (18556, "0712a7dffa1ea78423f14f6e65e40c7ee3b5eefedfc50743d830d0a8681fb864"),
    "utils/q60_schema_post_create.py": (9053, "072c5f1dda005c865ea495e5cf98a13aeb73978b82f5fe722c64543c781077c0"),
}
_V4_SOURCE_UPDATES["utils/audit_q60_pending_obligations.py"] = v4_pins.GENERATOR_PIN
_V4_INPUT_PINS = {**_V3_INPUT_PINS, **_V4_SOURCE_UPDATES}
_V5_REPORT = _DIRECTORY + "runtime-obligations-v5.json"
_V5_INPUT_PINS = {**_V4_INPUT_PINS, **v5_pins.SOURCE_UPDATES}
_HISTORICAL_REPORTS[4] = _V4_REPORT
_HISTORICAL_ARTIFACTS[_V4_REPORT] = (4204101, _V4_REPORT_SHA)
_HISTORICAL_ARTIFACTS[_DIRECTORY + "runtime-obligations-v4-README.md"] = (12593, "e97a8f56406fbe6a9b61da27aa89501b1034fd7cd4875c2afb4001b46424c2a7")
_V4_REASONS = {
    "utils/audit_q60_pending_obligations.py": "v3历史快照验证与v4独立当前源码重算；生成器自身首次纳入固定输入，独立常量文件作为信任根。",
    "utils/q60_post_create.py": "PG16 AST区分SQL正文真实调用/类型/关系；未完成调用点绑定仍明确拒绝。",
    "utils/run_q60_creation_slice.py": "CREATE SCHEMA原文前检与有效属主、ACL、本地/共享依赖和完整目录差集验后。",
    "utils/run_q60_ordered_prefix.py": "CREATE SCHEMA原文前检与有效属主、ACL、本地/共享依赖和完整目录差集验后。",
    "utils/q60_schema_post_create.py": "CREATE SCHEMA原文前检与有效属主、ACL、本地/共享依赖和完整目录差集验后。",
}
_UPDATE_REASONS = {
    "utils/run_q60_ordered_prefix.py": "CREATE CHECK进入native原文预检及有界验后；所有步骤验后仍比独立protected核心摘要；非CHECK保留原类型守卫，原根search_path固定pg_catalog,pg_temp。保留原文单次执行、逐步已完成前驱及失败整根回滚，不据源码宣布已运行。",
    "utils/run_q60_creation_slice.py": "历史创建探针接native CHECK分派与protected/preflight保护，根search_path固定pg_catalog,pg_temp；不把有界handler接线当完整图闭包或逐步PG验收。",
    "utils/q60_post_create.py": "扩展有界函数ABI及依赖验后，并保留目录快照标量指纹；未改旧SQL或授予安装许可。",
    "utils/q60_function_post_create.py": "目录验后区分派生标量指纹与基础行集，仍精确核对全部依赖。",
    "utils/q60_table_post_create.py": "用同根独立见证表核对复合CREATE TABLE及子对象闭包，并拒绝旧目录漂移。",
    "utils/q60_type_view.py": "增加受限双关系security-barrier view的投影、谓词与列依赖核验。",
    "utils/q60_alter_post_create.py": "增加ALTER VIEW OWNER的关系、行/数组类型、ACL与shared dependency精确差量核验。",
}
_SUPPLEMENTAL_REASONS = {
    "utils/q60_constraint_post_create.py": "native CHECK原文编译、protected/preflight及验后分派候选来源。",
    "utils/q60_native_check.py": "独立原文native CHECK见证、实际目录绑定与有界验后候选来源。",
    "utils/q60_check_binding_catalog.py": "实际目录核心绑定摘要、解析环境、源表达式预检与绑定核对候选来源。",
    "utils/q60_pg_node_tree.py": "PG node tree纯解析及绑定身份提取候选来源。",
    "utils/q60_sql_expression.py": "保留字面量和运算语义的有界SQL表达式词法候选来源。",
    "utils/q60_expression_columns.py": "表达式列目录身份读取候选来源。",
}
_HANDLERS: dict[str, tuple[str, str]] = {
    "lock": ("dayu/investment/storage/migrations/_migration_lock.py", "assert_migration_lock"),
    "real_frontier": ("dayu/investment/storage/human_session_migrations/catalog.py", "require_human_session_schema"),
    "ordered_step": ("utils/q60_order_runtime.py", "execute_ordered_step"),
    "completed_requires": ("utils/q60_order_runtime.py", "assert_completed_predecessors"),
    "prefix": ("utils/run_q60_ordered_prefix.py", "run_ordered_prefix"),
    "dispatch": ("utils/run_q60_ordered_prefix.py", "execute_prefix_statement"),
    "source_selector": ("utils/run_q60_creation_slice.py", "_source"),
    "create_dispatch": ("utils/run_q60_creation_slice.py", "_verify_create"),
    "catalog_capture": ("utils/q60_table_post_create.py", "capture_table_catalog"),
    "function_compile": ("utils/q60_post_create.py", "compile_function_source"),
    "function_catalog": ("utils/q60_post_create.py", "_assert_function_semantics"),
    "function_delta": ("utils/q60_post_create.py", "_assert_catalog_delta"),
    "function_body": ("utils/q60_post_create.py", "verify_body_dependencies"),
    "closed_scalar_body": ("utils/q60_post_create.py", "_verify_closed_scalar_body"),
    "function_post": ("utils/q60_function_post_create.py", "verify_created_function"),
    "type_compile": ("utils/q60_type_view.py", "_compile_type"),
    "type_post": ("utils/q60_type_view.py", "verify_created_type"),
    "view_compile": ("utils/q60_type_view.py", "_compile_view"),
    "view_post": ("utils/q60_type_view.py", "verify_created_view"),
    "view_bind": ("utils/q60_type_view.py", "_view_fields"),
    "type_view_dependencies": ("utils/q60_type_view.py", "_dependencies"),
    "alter_compile": ("utils/q60_alter_post_create.py", "compile_alter_source"),
    "alter_post": ("utils/q60_alter_post_create.py", "execute_verified_alter"),
    "acl_post": ("utils/q60_acl_post_create.py", "execute_verified_acl"),
    "cross_presence": ("utils/q60_cross_migration_preconditions.py", "assert_acl_cross_preconditions"),
}
_COMMON_CHECKS: dict[str, tuple[str, ...]] = {
    "original_migration_lock": ("lock",),
    "single_root_transaction": ("ordered_step", "prefix"),
    "pinned_source_semantics": ("source_selector", "ordered_step"),
    "exact_predecessors": ("real_frontier", "completed_requires"),
    "required_runtime_handlers": ("dispatch", "create_dispatch"),
    "catalog_before_image": ("catalog_capture",),
    "completed_requires_before_each_step": ("completed_requires",),
}
_TYPE_HANDLERS = {
    "function": ("function_compile", "function_post"),
    "type": ("type_compile", "type_post"),
    "view": ("view_compile", "view_post"),
}
_RELEASE = (
    "先补全正文调用/关系/类型等缺失requires边，重新验证闭包、cycle与真实拓扑；旧图通过不代表正文依赖闭合。",
    "在真实0010/M3前沿核对anchor/history及原迁移锁，只允许同一个根事务。",
    "在该步前重新核对全源/selector/SHA和全部requires已经同根执行并验后，不以对象存在代替完成证据。",
    "为本步建立独立规范目录/owner/ACL/依赖前像及预期；不能从observed目录反写expected。",
    "对本步全部语法/类型/调用点提供支持且经负例验证的handler；源码里存在函数不证明本步已支持。",
    "真正执行本步原SQL一次并立即完成全部after checks，成功后才可加入completed。",
    "保存本步classid/OID、源语义、目录及依赖/ACL证据；失败整根回滚并核对原头/目录/history/ACL不变。",
)
_REPLACEMENT_RELEASE = (
    "先明确独立受控后继契约：旧/新签名、旧前像及新prosrc/owner/ACL/proconfig与允许差集均固定。",
    "保持原ledger核心和获批写块保护，不扩大现有ACL；不得自动把plain CREATE改写成OR REPLACE。",
    "补完整前后像替换handler及真实PG成功、漂移拒绝、精确重放和中段失败整根回滚证据。",
)
_EXTENSION_RELEASE = (
    "固定真实PG16扩展版本、schema/owner、完整成员对象/opclass/依赖及独立目录摘要，不能仅凭扩展存在。",
    "声明正式受控安装来源和权限，保留原ACL/lease/ARC守卫；不得由IF NOT EXISTS收养未知扩展。",
    "真实核对两条exclusion约束所需opclass/运算符/类型与依赖；所有前驱实际通过后才能满足P1 barrier。",
    "重新审requires闭包/cycle/拓扑，并在原单根事务验证安装、重放与失败完整回滚。",
)


def _pin(raw: bytes) -> dict[str, JsonValue]:
    """参数为原字节；返回大小与SHA256，不规范化换行；无预期异常。"""
    return {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def _read_inputs(root: Path) -> dict[str, bytes]:
    """参数为工作树；返回独立硬pin输入原字节；任何文件/大小/摘要漂移抛ValueError或OSError。"""
    result: dict[str, bytes] = {}
    for path, (size, digest) in _V5_INPUT_PINS.items():
        raw = (root / path).read_bytes()
        if _pin(raw) != {"bytes": size, "sha256": digest}:
            raise ValueError("Q60_OBLIGATION_INPUT_DRIFT:" + path)
        result[path] = raw
    return result


def _document(raw: bytes) -> dict[str, JsonValue]:
    """参数为固定JSON；返回无重复键对象；重复/类型错误抛ValueError。"""
    return pgast.record(json.loads(raw, object_pairs_hook=order._unique))


def _handler_evidence(inputs: dict[str, bytes]) -> dict[str, JsonValue]:
    """参数为已固定Python原字节；返回逐handler AST区间及独立片段摘要，不导入DB实现；缺函数或歧义抛ValueError。"""
    trees = {path: ast.parse(raw, filename=path) for path, raw in inputs.items() if path.endswith(".py")}
    result: dict[str, JsonValue] = {}
    for identity, (path, symbol) in _HANDLERS.items():
        nodes = [node for node in trees[path].body if isinstance(node, ast.FunctionDef) and node.name == symbol]
        if len(nodes) != 1 or nodes[0].end_lineno is None:
            raise ValueError("Q60_OBLIGATION_HANDLER_SOURCE_MISSING:" + identity)
        node = nodes[0]
        lines = inputs[path].splitlines(keepends=True)
        first = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
        end_line = node.end_lineno
        assert end_line is not None
        start, end = sum(map(len, lines[:first - 1])), sum(map(len, lines[:end_line]))
        result[identity] = {"path": path, "symbol": symbol, "first_line": first, "last_line": end_line,
            "source_byte_selector": [start, end], **_pin(inputs[path][start:end]),
            "scope": "candidate_source_evidence_only_not_step_support_or_runtime_attestation",
            "validation_status": _NOT_RUN, "step_support_attested": False}
    return result


def _handler_refs(kind: str, check: str) -> list[JsonValue]:
    """参数为本步种类和实际检查名；返回精确候选源码引用；未知种类或检查抛ValueError。"""
    if check in _COMMON_CHECKS:
        return [identity for identity in _COMMON_CHECKS[check]]
    if kind not in _TYPE_HANDLERS:
        raise ValueError("Q60_OBLIGATION_PENDING_KIND_UNEXPECTED:" + kind)
    compile_handler, post = _TYPE_HANDLERS[kind]
    if check == "exact_catalog_expectation":
        return [compile_handler]
    if check in ("complete_body_dependency_contract", "resolve_all_body_dependencies"):
        return ["function_body", "closed_scalar_body"] if kind == "function" else ["view_bind", "type_view_dependencies"]
    if check in ("immediate_step_post_check", "exact_catalog_attributes", "oid_pair_identity", "exact_object_delta"):
        return [post, "function_catalog", "function_delta"] if kind == "function" else [post, "type_view_dependencies"]
    if check == "roles_targets_and_acl":
        return [post, "acl_post"]
    raise ValueError("Q60_OBLIGATION_CHECK_UNEXPECTED:" + check)


def _source(step: dict[str, JsonValue], root: Path, sources: dict[str, bytes]) -> bytes | None:
    """参数为原v2步骤、根及读缓存；返回精确原SQL或无SQL的barrier空值；全源/selector/摘要漂移抛ValueError/OSError。"""
    reference = pgast.record(step["source_reference"])
    path = reference["source"]
    if path is None:
        if step["object_type"] != "barrier":
            raise ValueError("Q60_OBLIGATION_SOURCE_MISSING")
        return None
    name = order.text_value(path)
    if name not in sources:
        sources[name] = read_source(root, root.parent, name)
    raw = sources[name]
    if _pin(raw) != {"bytes": reference["asset_bytes"], "sha256": reference["asset_sha256"]}:
        raise ValueError("Q60_OBLIGATION_SOURCE_DRIFT:" + name)
    selector = pgast.array(reference["selector"])
    if len(selector) != 2 or any(type(value) is not int for value in selector):
        raise ValueError("Q60_OBLIGATION_SELECTOR_INVALID")
    start, end = selector
    assert type(start) is int and type(end) is int
    if not 0 <= start < end <= len(raw):
        raise ValueError("Q60_OBLIGATION_SELECTOR_INVALID")
    selected = raw[start:end]
    if sha256(selected).hexdigest() != reference["sha256"]:
        raise ValueError("Q60_OBLIGATION_SELECTOR_DRIFT")
    return selected


def _step_record(step: dict[str, JsonValue], index: int, selected: bytes | None) -> dict[str, JsonValue]:
    """参数为真实v2步/索引及原SQL；返回保持原状态的可定位记录；非法原生语句抛解析异常。"""
    result: dict[str, JsonValue] = {key: step[key] for key in ("id", "object", "object_type", "status",
        "static_unresolved", "transferred_issues", "requires", "requires_real_0010_I", "source_reference",
        "before_execution", "after_execution")}
    result.update(policy_step_ref="#/steps/" + str(index), validation_status=_NOT_RUN,
                  runtime_execution_authorized=False, runtime_checks_passed=False)
    if selected is not None:
        tree = pgast.parse_statement(selected)
        result["native_node"] = next(iter(tree))
        result["source_sql_pin"] = _pin(selected)
        result["selected_sql_is_not_runtime_evidence"] = True
    else:
        result["native_node"] = None
        result["source_note"] = "graph_barrier_has_no_standalone_SQL_do_not_invent_source_selector"
    return result


def _pending(step: dict[str, JsonValue], index: int, selected: bytes) -> dict[str, JsonValue]:
    """参数为一个实际pending步及固定原SQL；返回精确检查/原因/解除动作和handler引用；检查或种类未知抛ValueError。"""
    result = _step_record(step, index, selected)
    kind = order.text_value(step["object_type"])
    checks = [*policy.previous._strings(step["before_execution"]), *policy.previous._strings(step["after_execution"])]
    result["handler_evidence_by_check"] = {check: {"candidate_refs": _handler_refs(kind, check),
        "validation_status": _NOT_RUN, "step_support_attested": False} for check in checks}
    result["why_pending"] = [{"issue": issue,
        "reason": "v2只把问题转移成逐步强制运行期义务；无此步前像/实际绑定/立即验后成功证据",
        "validation_status": _NOT_RUN} for issue in policy.previous._strings(step["transferred_issues"])]
    result["release_conditions"] = [condition for condition in _RELEASE]
    result["handler_scope_limit"] = (
        "现有函数body handler只接纳严格PL/pgSQL单参数标量text语法；调用点类型/动态/其它完整语义未支持即拒绝，不能推定752个函数均已支持。"
        if kind == "function" else
        "现有type/view handler有界支持复合类型或单关系视图；仍须逐步实际绑定类型/列/依赖/owner/ACL，不把15项当函数正文义务。")
    return result


def _blocker(step: dict[str, JsonValue], index: int, selected: bytes | None,
             operation_evidence: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为原步及同对象实际声明/拓扑位置证据；返回真实阻断和解除条件；错误类别抛ValueError，不把ALTER当创建。"""
    result = _step_record(step, index, selected)
    issues = policy.previous._strings(step["static_unresolved"])
    result["selected_sql"] = selected.decode() if selected is not None else None
    if "extension" in issues:
        reasons = {
            "a015:p0002": "唯一真实CREATE EXTENSION btree_gist；原IF NOT EXISTS未固定版本/成员全集/owner/opclass authority。",
            "a015:p0564": "model_pricing_snapshots.ex_model_pricing_effective_window是依赖扩展的exclusion约束，不是第二个扩展。",
            "a015:p0584": "model_budget_accounts.ex_model_budget_accounts_period是依赖扩展的exclusion约束，不是第三个扩展。",
            "barrier:p1-complete": "P1汇合barrier继承未闭合extension前驱；自身无SQL，不是第四个扩展。",
        }
        identity = order.text_value(step["id"])
        result["blocking_reason"] = reasons[identity]
        result["release_conditions"] = [condition for condition in _EXTENSION_RELEASE]
        result["candidate_handler_refs"] = ["ordered_step", "completed_requires"]
        result["extension_authority_verified"] = False
    elif "replacement" in issues:
        assert selected is not None
        tree = pgast.parse_statement(selected)
        tag = next(iter(tree))
        replace = pgast.record(tree[tag]).get("replace", False)
        result["explicit_or_replace"] = replace
        result["same_object_operation_evidence"] = operation_evidence
        result["blocking_reason"] = (
            "原SQL显式OR REPLACE；缺独立获批旧前像/新后像及允许差集，普通CREATE验后不能当安全替换证明。"
            if replace else
            "原SQL是plain CREATE；同身份其它creator在冻结拓扑更晚，不能把原件枚举序当已有物理前像，也不能自动改写OR REPLACE。"
            if operation_evidence["later_creators"] else
            "原SQL是plain CREATE VIEW，前面只有ALTER而没有CREATE；replacement标签源于collector的已有operation规则，不证明正在替换既有视图。")
        result["release_conditions"] = ["先证明固定replacement标签是真替换、重复声明还是creator顺序缺边；另版图/裁定解除，不擅改当前13项统计。",
                                         *[condition for condition in _REPLACEMENT_RELEASE]]
        result["candidate_handler_refs"] = ["alter_compile", "alter_post",
            "view_post" if tag == "ViewStmt" else "function_post"]
        result["replacement_handler_attested"] = False
    else:
        raise ValueError("Q60_OBLIGATION_BLOCKER_KIND_INVALID")
    return result


def _creators(steps: list[dict[str, JsonValue]], base: dict[str, JsonValue], replacement_ids: set[str], root: Path,
              sources: dict[str, bytes]) -> dict[str, dict[str, JsonValue]]:
    """参数为原步/base操作记录及源缓存；返回真实CREATE与非CREATE的前后位置；原件枚举序不当拓扑，坏源抛异常。"""
    by_id = {order.text_value(step["id"]): (index, step) for index, step in enumerate(steps)}
    objects = {order.text_value(row["id"]): row for row in order.rows(base, "objects")}
    result: dict[str, dict[str, JsonValue]] = {}
    for identity in sorted(replacement_ids):
        position, current = by_id[identity]
        rows: list[JsonValue] = []
        earlier: list[JsonValue] = []
        later: list[JsonValue] = []
        other: list[JsonValue] = []
        for ordinal, operation in enumerate(pgast.array(objects[order.text_value(current["object"])]["operations"])):
            index, step = by_id[order.text_value(operation)]
            selected = _source(step, root, sources)
            if selected is None:
                raise ValueError("Q60_OBLIGATION_CREATOR_SOURCE_REQUIRED")
            tag = next(iter(pgast.parse_statement(selected)))
            row: dict[str, JsonValue] = {"id": step["id"], "policy_step_ref": "#/steps/" + str(index),
                "policy_ordinal": index + 1, "source_enumeration_operation_index": ordinal,
                "native_node": tag, "source_reference": step["source_reference"]}
            rows.append(row)
            if tag in ("CreateFunctionStmt", "ViewStmt"):
                if index < position:
                    earlier.append(row)
                elif index > position:
                    later.append(row)
            elif index < position:
                other.append(row)
        result[identity] = {"all_declared_operations": rows, "earlier_creators": earlier,
            "later_creators": later, "earlier_noncreate_operations": other,
            "physical_old_object_verified": False,
            "static_label_rule": "collector: creates and any prior enumerated operation; not necessarily prior CREATE or actual old object"}
    return result


def _replay_source_obligations(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回767义务/17指定阻断/25ACL/13生成规格的独立静态报告；任何源/策略/handler漂移抛异常，不连接数据库。"""
    inputs = _read_inputs(root)
    frozen = _document(inputs[_POLICY])
    expected = policy.build_policy(root, root.parent)
    policy.validate_policy(inputs[_POLICY], expected)
    if frozen["after"] != expected["after"]:
        raise ValueError("Q60_OBLIGATION_POLICY_REPLAY_DRIFT")
    checks = pgast.record(frozen["checks"])
    steps = order.rows(frozen, "steps")
    cross_document = cross.validate_manifest(inputs[_CROSS], root)
    generated_document = _document(inputs[_GENERATED])
    generated_units = generated.load_generated_units(root, generated_document)
    generated_specs = {order.text_value(unit["id"]): unit for unit in order.rows(generated_document, "units")}
    sources: dict[str, bytes] = {}
    replacement_ids = {order.text_value(step["id"]) for step in steps if "replacement" in policy.previous._strings(step["static_unresolved"])}
    creators = _creators(steps, _document(inputs[_BASE]), replacement_ids, root, sources)
    pending: list[JsonValue] = []
    extensions: list[JsonValue] = []
    replacements: list[JsonValue] = []
    acl: list[JsonValue] = []
    generated_rows: list[JsonValue] = []
    cross_by_id = {order.text_value(entry["id"]): entry for entry in order.rows(cross_document, "entries")}
    for index, step in enumerate(steps):
        issues = policy.previous._strings(step["static_unresolved"])
        identity = order.text_value(step["id"])
        if step["status"] == "runtime_obligations_pending":
            selected = _source(step, root, sources)
            if selected is None:
                raise ValueError("Q60_OBLIGATION_PENDING_SOURCE_REQUIRED")
            pending.append(_pending(step, index, selected))
        if any(issue in issues for issue in ("extension", "replacement")):
            selected = _source(step, root, sources)
            record = _blocker(step, index, selected, creators.get(identity, {}))
            (extensions if "extension" in issues else replacements).append(record)
        if "acl" in issues:
            acl.append({"id": identity, "policy_step_ref": "#/steps/" + str(index),
                "source_reference": step["source_reference"], "status": "blocked",
                "cross_manifest": {"path": _CROSS, **_pin(inputs[_CROSS])},
                "original_cross_entry": cross_by_id[identity], "unresolved_retained": True,
                "authority_verified": False, "validation_status": _NOT_RUN})
        if "generated" in issues:
            unit = generated_specs[identity]
            first = generated_units[identity][0]
            scanned = body_audit.audit_statement(first)
            body = pgast.record(scanned["body"])
            fragments = order.rows(body, "sql_fragments")
            generated_rows.append({"id": identity, "policy_step_ref": "#/steps/" + str(index),
                "status": "blocked", "static_unresolved": step["static_unresolved"],
                "source_specification_not_sql": unit["specification"], "source": unit["source"],
                "generation": unit["generation"], "actions": unit["actions"],
                "static_body_scan": {"tool": "utils.audit_q60_function_bodies.audit_statement",
                    "language": scanned["language"], "sql_fragment_count": len(fragments),
                    "parse_statuses": [fragment["parse_status"] for fragment in fragments],
                    "binding_status": "runtime_binding_not_verified", "runtime_validation_status": _NOT_RUN},
                "runtime_validation_status": _NOT_RUN, "unresolved_retained": True,
                "release_conditions": ["固定规格与SQL bundle/action重放不等于安装，保留generated阻断。",
                    "先把真实调用点依赖补入图并审cycle/拓扑，明确三动作同根顺序及阶段目录/ACL约束。",
                    "正式执行入口接入三动作、真实列/类型/可空性核验及完整正文绑定后，再凭逐步实测证据裁定是否解除。"]})
    pending_kinds = Counter(order.text_value(pgast.record(row)["object_type"]) for row in pending)
    if (len(pending), len(extensions), len(replacements), len(acl), len(generated_rows)) != (767, 4, 13, 25, 13) or pending_kinds != Counter({"function": 752, "type": 9, "view": 6}):
        raise ValueError("Q60_OBLIGATION_COVERAGE_DRIFT")
    evidence = _handler_evidence(inputs)
    if _read_inputs(root) != inputs or any(read_source(root, root.parent, path) != source for path, source in sources.items()):
        raise ValueError("Q60_OBLIGATION_INPUT_CHANGED_DURING_SCAN")
    return {"format": "DAYU_Q60_RUNTIME_OBLIGATIONS_V1",
        "policy": {"path": _POLICY, **_pin(inputs[_POLICY])}, "policy_counts_unchanged": frozen["after"],
        "counts": {"runtime_obligations_pending": 767, "pending_types": {name: count for name, count in sorted(pending_kinds.items())},
            "extension_blocked": 4, "replacement_blocked": 13, "acl_blocked": 25, "generated_blocked": 13,
            "other_unparsed_retained": 45, "unresolved_total_retained": 100, "runtime_verified_steps": 0},
        "database_access": False, "sql_executed": False, "installable": False,
        "runtime_execution_authorized": False, "runtime_validation_status": _NOT_RUN,
        "body_requires_graph_complete": False,
        "graph_limit": "仅复算冻结v2中已声明requires的拓扑；旧图缺正文边，必须先补body calls/requires并审cycle/拓扑，不能以现图静态通过授权执行。",
        "input_pins": [{"path": path, **_pin(raw)} for path, raw in sorted(inputs.items())],
        "selected_asset_pins": [{"path": path, **_pin(raw)} for path, raw in sorted(sources.items())],
        "check_contracts": checks, "handler_source_evidence": evidence,
        "pending_steps": pending, "extension_blockers": extensions, "replacement_blockers": replacements,
        "acl_blockers": acl, "generated_blockers": generated_rows,
        "limits": ["handler源码函数存在不等于该步支持，更不是已执行/已验。",
            "767是752函数与15类型/视图，不是767个函数正文问题。",
            "本报告不导入实库handler、不调用业务函数、不连接DB；任何运行期结论仍为not_run。",
            "不把既有孤立PG回归推广成这767个特定步骤的实际完整验收。",
            "新body-order结果须另行固定并明确纳入后继图；此报告不默采纳并行未封存产物。"]}


def validate_historical_snapshot(root: Path = _ROOT, *, version: int = 1) -> dict[str, JsonValue]:
    """参数为根和历史版本1、2或3；只核该版JSON/README固定字节并返回快照；坏版本或漂移抛ValueError。

    不读当前handler；历史源码摘要不要求当前文件仍是旧版本，不能据snapshot宣称当前handler已验证。
    """
    if type(version) is not int or version not in _HISTORICAL_REPORTS:
        raise ValueError("Q60_OBLIGATION_HISTORICAL_VERSION_INVALID")
    report_path = _HISTORICAL_REPORTS[version]
    readme_path = _DIRECTORY + ("runtime-obligations-README.md" if version == 1 else "runtime-obligations-v" + str(version) + "-README.md")
    report: dict[str, JsonValue] = {}
    for path in (report_path, readme_path):
        size, digest = _HISTORICAL_ARTIFACTS[path]
        raw = (root / path).read_bytes()
        if len(raw) != size or sha256(raw).hexdigest() != digest:
            raise ValueError("Q60_OBLIGATION_HISTORICAL_PIN_DRIFT:" + path)
        if path == report_path:
            report = _document(raw)
    if version == 3:
        _assert_snapshot_pins(report, _V3_INPUT_PINS)
        declaration = (root / readme_path).read_bytes().decode()
        if ("完整性声明" not in declaration or "4214368" not in declaration or _REPORT_SHA not in declaration):
            raise ValueError("Q60_OBLIGATION_HISTORICAL_DECLARATION_MISSING")
        if (report["format"] != "DAYU_Q60_RUNTIME_OBLIGATIONS_V3"
                or len(order.rows(report, "pending_steps")) != 767
                or pgast.record(report["counts"])["runtime_verified_steps"] != 0
                or report["runtime_validation_status"] != _NOT_RUN or report["installable"] is not False):
            raise ValueError("Q60_OBLIGATION_HISTORICAL_FACT_DRIFT")
    return report


def _snapshot_reference(path: str) -> dict[str, JsonValue]:
    """参数为已固定历史报告路径；返回只证明历史字节的引用；未知路径抛KeyError，不读当前源码。"""
    size, digest = _HISTORICAL_ARTIFACTS[path]
    return {"path": path, "bytes": size, "sha256": digest,
        "old_handler_pins_required_to_match_current_files": False,
        "validation_scope": "historical_pinned_snapshot_only_not_current_source_replay"}


def _assert_snapshot_pins(snapshot: dict[str, JsonValue], expected: dict[str, tuple[int, str]]) -> None:
    """参数为历史快照及独立输入pins；核逐项身份且不读旧源码，返回无；重复、缺项或漂移抛ValueError。"""
    rows = order.rows(snapshot, "input_pins")
    actual = {order.text_value(row["path"]): (row["bytes"], row["sha256"]) for row in rows}
    if len(actual) != len(rows) or actual != expected:
        raise ValueError("Q60_OBLIGATION_HISTORICAL_INPUT_PIN_DRIFT")


def build_report(root: Path = _ROOT) -> dict[str, JsonValue]:
    """参数为根；按 v5 独立 pins 重放全部检查，保留 v1-v4 字节和义务；漂移抛异常，不连接 DB。"""
    historical = validate_historical_snapshot(root)
    previous = validate_historical_snapshot(root, version=4)
    _assert_snapshot_pins(historical, _HISTORICAL_INPUT_PINS)
    _assert_snapshot_pins(validate_historical_snapshot(root, version=2), _PREVIOUS_INPUT_PINS)
    expected_changes = set(_V4_SOURCE_UPDATES)
    actual_changes = {path for path in _V4_INPUT_PINS
                      if _V4_INPUT_PINS[path] != _V3_INPUT_PINS.get(path)}
    if (actual_changes != expected_changes or set(_V4_REASONS) != expected_changes
            or set(_V4_INPUT_PINS) != set(_V3_INPUT_PINS) | expected_changes
            or any(_V4_INPUT_PINS[path] != pin for path, pin in _V4_SOURCE_UPDATES.items())):
        raise ValueError("Q60_OBLIGATION_UNAUTHORIZED_PIN_UPDATE")
    expected_changes = set(v5_pins.SOURCE_UPDATES)
    actual_changes = {path for path in _V5_INPUT_PINS if _V5_INPUT_PINS[path] != _V4_INPUT_PINS.get(path)}
    allowed = {"utils/q60_order_runtime.py", "utils/run_q60_ordered_prefix.py",
        "utils/run_q60_dependency_closed.py", "utils/q60_body_contract.py", "utils/q60_provenance_registry.py",
        "utils/q60_body_trusted.py", "utils/audit_q60_pending_obligations.py"}
    if (expected_changes != allowed or actual_changes != allowed
            or _V5_INPUT_PINS != {**_V4_INPUT_PINS, **v5_pins.SOURCE_UPDATES}):
        raise ValueError("Q60_OBLIGATION_UNAUTHORIZED_PIN_UPDATE")
    report = _replay_source_obligations(root)
    excluded = {"input_pins", "handler_source_evidence"}
    if {key: value for key, value in historical.items() if key not in excluded} != {key: value for key, value in report.items() if key not in excluded}:
        raise ValueError("Q60_OBLIGATION_HISTORICAL_FACT_DRIFT")
    changes: list[JsonValue] = []
    for path in sorted(expected_changes):
        old_pin = _V4_INPUT_PINS.get(path)
        size, digest = _V5_INPUT_PINS[path]
        identities = [identity for identity, (handler_path, _) in _HANDLERS.items() if handler_path == path]
        changes.append({"path": path,
            "old": None if old_pin is None else {"bytes": old_pin[0], "sha256": old_pin[1]},
            "new": {"bytes": size, "sha256": digest}, "reason": "I1 真实验后来源、根/子事务失效与严格正文消费；旧门禁不放宽。",
            "handler_evidence_before": {identity: pgast.record(previous["handler_source_evidence"])[identity] for identity in identities},
            "handler_evidence_after": {identity: pgast.record(report["handler_source_evidence"])[identity] for identity in identities}})
    report.update({"format": "DAYU_Q60_RUNTIME_OBLIGATIONS_V5", "source_pin_changes": changes,
        "source_pin_additions": [row for row in changes if pgast.record(row)["old"] is None],
        "historical_snapshot": _snapshot_reference(_V4_REPORT),
        "historical_snapshots": [_snapshot_reference(path) for path in _HISTORICAL_REPORTS.values()],
        "current_source_replay_verified": True, "runtime_handler_execution_verified": False,
        "graph_limit": previous["graph_limit"], "counts_scope": previous["counts_scope"],
        "new_runtime_dependency_closure_verified": False,
        "source_update_scope": "task27 I1 运行内来源通道；保留全部旧义务与运行未验状态，不授予安装权威"})
    return report


def validate_report(raw: bytes, root: Path = _ROOT) -> dict[str, JsonValue]:
    """参数为候选报告原字节和根；返回独立复算报告；报告pin或规范字段/顺序漂移抛ValueError，不自我改签。"""
    if sha256(raw).hexdigest() != v5_pins.REPORT_SHA256:
        raise ValueError("Q60_OBLIGATION_REPORT_PIN_DRIFT")
    expected = build_report(root)
    if raw != order.render_order(expected).encode():
        raise ValueError("Q60_OBLIGATION_REPORT_DRIFT")
    return expected


def main(argv: list[str] | None = None) -> int:
    """参数为可选CLI实参；向stdout打印新报告或核对封存报告后打印计数并返回零；来源/报告漂移传播异常，不改文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    parser.add_argument("--print-report", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.print_report:
        print(order.render_order(build_report(arguments.root)), end="")
    else:
        report = validate_report((arguments.root / _V5_REPORT).read_bytes(), arguments.root)
        print(json.dumps(report["counts"], ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
