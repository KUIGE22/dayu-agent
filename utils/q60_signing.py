"""任务40逐项封存离线双生成与独占PG探针；缺真实前沿证据一律拒绝签发。"""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import time
import uuid

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.q60_formal.boundary import Category, GUARD_CHAIN, Status
from utils.build_q60_formal_inputs import read_source
from utils.check_q60_install_order import rows, text_value
from utils.q60_boundary_audit import BASE, ROOT, audit
from utils.q60_generated_selectors import load_generated_units, select_json_value
from utils.q60_pg16_ast import array, record

OUTPUT = Path('docs/plans/q60-original-bytes-install-20261126')
IMAGE = 'postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8'
LABEL = 'dayu.q60.task40'
READY_ATTEMPTS = 45
CATEGORIES = (Category.GENERATED, Category.CONTROL, Category.DCL, Category.DEPENDENCY)
EDGES = ('external_preconditions', 'reference_scope_unresolved', 'deferred_presence_blockers', 'deferred_presence_requirements')
# 每表全像SHA256加用户目录行，避免逐项重复封存数百MB系统目录。
CATALOGS = {
    'pg_roles': ('rolname', "rolname !~ '^pg_'"),
    'pg_auth_members': ('roleid,member', 'true'),
    'pg_namespace': ('oid', 'oid >= 16384'),
    'pg_class': ('oid', 'oid >= 16384'),
    'pg_proc': ('oid', 'oid >= 16384'),
    'pg_type': ('oid', 'oid >= 16384'),
    'pg_attribute': ('attrelid,attnum', 'attrelid >= 16384'),
    'pg_constraint': ('oid', 'oid >= 16384'),
    'pg_trigger': ('oid', 'oid >= 16384'),
    'pg_policy': ('oid', 'oid >= 16384'),
    'pg_index': ('indexrelid', 'indexrelid >= 16384'),
    'pg_extension': ('oid', 'true'),
    'pg_default_acl': ('oid', 'true'),
    'pg_depend': ('classid,objid,objsubid,refclassid,refobjid,refobjsubid,deptype', 'objid >= 16384 OR refobjid >= 16384'),
    'pg_shdepend': ('dbid,classid,objid,objsubid,refclassid,refobjid,deptype', 'true'),
}
SNAPSHOT = "SELECT jsonb_build_object(" + ','.join(
    "'" + table + "',(SELECT jsonb_build_object('full_sha256',encode(sha256(convert_to(COALESCE(jsonb_agg(to_jsonb(t) ORDER BY "
    + order + ")::text,'null'),'UTF8')),'hex'),'rows',jsonb_agg(to_jsonb(t) ORDER BY "
    + order + ") FILTER (WHERE " + predicate + ")) FROM pg_catalog." + table + " t)"
    for table, (order, predicate) in CATALOGS.items()) + ")::text;"



def encode(value: JsonValue) -> str:
    """参数为JSON值；返回稳定UTF8文本；非JSON值抛ValueError。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n'


def document(path: Path) -> dict[str, JsonValue]:
    """参数为JSON路径；返回严格对象；读取、解析与形状错误传播。"""
    return record(json.loads(path.read_bytes()))


def independent_sql(unit: dict[str, JsonValue], root: Path = ROOT) -> bytes:
    """参数为已pin生成规格和根；返回独立构造SQL；非法字段/类型抛ValueError。

    不调用原生成器或其字段/编码辅助函数。逐字段按类型选择编码，保留规格顺序。
    """
    generation = record(unit['generation'])
    spec = record(unit['specification'])
    source = read_source(root, root.parent, text_value(unit['source']))
    selected = select_json_value(source, text_value(spec['json_pointer']))
    fragments: list[str] = []
    names: set[str] = set()
    codecs = {'text': 'knowledge_text', 'bigint': 'knowledge_int8', 'integer': 'knowledge_int4',
              'numeric(38,0)': 'knowledge_numeric', 'timestamptz': 'knowledge_timestamp',
              'bytea': 'knowledge_bytea', 'date': 'c9_native_date'}
    for value in array(selected.value):
        field = record(value)
        name, kind = text_value(field['name']), text_value(field['sql_type'])
        nullable = field.get('nullable', False) if generation['missing_nullable_allowed'] else field.get('nullable')
        if re.fullmatch('[a-z][a-z0-9_]*', name) is None or name in names or type(nullable) is not bool:
            raise ValueError('Q60_SIGNING_FIELD')
        names.add(name)
        access = '(p_row).' + name
        if kind == 'boolean':
            expression = "COALESCE(pg_catalog.to_json(" + access + ")::pg_catalog.text,'null')"
        else:
            if kind == 'uuid' or re.fullmatch(r'varchar\((2|4|8|12|16|20|24|32|40|48|64|96)\)', kind):
                codec, access = 'knowledge_text', access + '::pg_catalog.text'
            elif kind in ('char(3)', 'char(64)'):
                codec = 'knowledge_bpchar'
            elif kind in codecs:
                codec = codecs[kind]
            else:
                raise ValueError('Q60_SIGNING_TYPE')
            expression = 'dayu_platform.' + codec + '_json_v1(' + access + ')'
        fragments.append("'{\"name\":\"" + name + "\",\"sql_type\":\"" + kind + "\",\"value\":' || " + expression + " || '}'")
    schema, relation, function = (text_value(generation[key]) for key in ('schema', 'relation', 'function'))
    signature = 'dayu_shadow_execution.' + function + '(' + schema + '.' + relation + ')'
    prefix = '\nCREATE FUNCTION dayu_shadow_execution.' + function + '(p_row ' + schema + '.' + relation + ') RETURNS pg_catalog.json\n'
    body = "LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE\nSET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'\nAS $pre_e$\nSELECT ('[' || pg_catalog.array_to_string(ARRAY[\n    "
    suffix = "\n], ',') || ']')::pg_catalog.json\n$pre_e$;\nALTER FUNCTION " + signature + ' OWNER TO dayu_platform_function_owner;\nREVOKE ALL ON FUNCTION ' + signature + ' FROM PUBLIC;\n'
    return (prefix + body + ',\n    '.join(fragments) + suffix).encode()


def command(arguments: list[str], sql: str | None = None) -> str:
    """参数为argv及可选stdin；返回stdout；非零退出或超时抛异常，禁止shell拼接。"""
    return subprocess.run(arguments, input=sql, text=True, capture_output=True, check=True, timeout=60).stdout


def probe_sql(container: str, sql: str, setup: str = '') -> dict[str, JsonValue]:
    """参数为自有容器、原SQL及合成前像；返回SQLSTATE与前后/恢复像；执行器超时传播。

    合成前像仅测原生语义；不证明真实F0/0010/I/M3消费时点。失败后整根回滚。
    """
    script = '\\set VERBOSITY verbose\n' + setup + '\nBEGIN;\n' + SNAPSHOT + '\n' + sql + '\n' + SNAPSHOT + '\nROLLBACK;\n' + SNAPSHOT
    result = subprocess.run(['docker', 'exec', '-i', container, 'psql', '-X', '-qAt', '-U', 'postgres'],
                            input=script, text=True, capture_output=True, check=True, timeout=60)
    images = [record(json.loads(line)) for line in result.stdout.splitlines() if line.startswith('{')]
    states = re.findall(r'ERROR:\s+([0-9A-Z]{5}):', result.stderr)
    if len(images) < 2 or images[0] != images[-1]:
        raise ValueError('Q60_SIGNING_ROOT_ROLLBACK')
    before, after = images[0], images[1] if len(images) == 3 else None
    delta: dict[str, JsonValue] = {}
    if after is not None:
        for key in before:
            old, new = array(record(before[key])['rows'] or []), array(record(after[key])['rows'] or [])
            delta[key] = {'removed': [row for row in old if row not in new], 'added': [row for row in new if row not in old]}
    return {'sql_sha256': sha256(sql.encode()).hexdigest(), 'sqlstates': list(states) or ['00000'], 'before': before, 'after': after,
            'restored': images[-1], 'root_rollback_exact': True, 'catalog_delta': delta,
            'scope': 'synthetic_isolated_not_original_frontier', 'stderr': result.stderr}


def collect_probes(root: Path = ROOT) -> dict[str, JsonValue]:
    """参数为根；返回45原控制探针及原DCL/角色成员语义；容器失败传播且finally只清理自有资源。"""
    container = 'q60-task40-' + uuid.uuid4().hex
    command(['docker', 'run', '-d', '--network', 'none', '--name', container, '--label', LABEL + '=' + container,
             '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', IMAGE])
    try:
        for _ in range(READY_ATTEMPTS):
            ready = subprocess.run(['docker', 'exec', container, 'pg_isready', '-U', 'postgres'], capture_output=True, timeout=10)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Q60_SIGNING_PG_NOT_READY')
        version = command(['docker', 'exec', container, 'psql', '-XAt', '-U', 'postgres', '-c', 'SHOW server_version_num']).strip()
        if version != '160014':
            raise ValueError('Q60_SIGNING_PG_VERSION')
        policy = {text_value(row['id']): row for row in rows(document(root / BASE / 'install-order-f0-provided-v1.json'), 'steps')}
        probes: dict[str, JsonValue] = {'image': IMAGE, 'server_version_num': version, 'network': 'none'}
        for item in audit(root):
            identity = item.obligation.identity
            if item.obligation.category != Category.CONTROL or item.obligation.pending == Status.EXTERNAL:
                continue
            reference = record(policy[identity]['source_reference'])
            start, end = array(reference['selector'])
            assert type(start) is int and type(end) is int
            sql = read_source(root, root.parent, item.source)[start:end].decode()
            probes[identity] = probe_sql(container, sql)
        # 所有原DCL在无前驱目录均应拒绝；通配语义另以完整合成全集验证。
        for item in audit(root):
            if item.obligation.category == Category.DCL:
                identity = item.obligation.identity
                schema = {'a023:s0031': 'dayu_shadow_execution', 'a122:s0044': 'dayu_fill_control'}.get(identity)
                if schema is None:
                    probes[identity] = probe_sql(container, item.details)
                else:
                    prefix = ''.join('CREATE ROLE ' + role + ' NOLOGIN NOINHERIT;\n' for role in
                        ('dayu_platform_app', 'dayu_platform_audit', 'dayu_platform_system_executor'))
                    prefix += 'CREATE SCHEMA ' + schema + ';\n'
                    prefix += 'CREATE FUNCTION ' + schema + ".f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';\n"
                    prefix += 'CREATE FUNCTION ' + schema + ".f(text) RETURNS text LANGUAGE sql AS 'SELECT $1';\n"
                    probes[identity] = probe_sql(container, prefix + item.details)
        probes['wildcard_membership'] = probe_sql(container, """
CREATE SCHEMA q60_signing;
CREATE ROLE q60_parent NOLOGIN;
CREATE ROLE q60_child NOLOGIN INHERIT;
GRANT q60_parent TO q60_child;
CREATE FUNCTION q60_signing.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';
CREATE FUNCTION q60_signing.f(text) RETURNS text LANGUAGE sql AS 'SELECT $1';
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA q60_signing FROM PUBLIC;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA q60_signing TO q60_parent;
DO $$ BEGIN
IF NOT has_function_privilege('q60_child','q60_signing.f(integer)','EXECUTE') THEN RAISE EXCEPTION 'inheritance'; END IF;
END $$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA q60_signing FROM q60_child;
DO $$ BEGIN
IF NOT has_function_privilege('q60_child','q60_signing.f(text)','EXECUTE') THEN RAISE EXCEPTION 'membership survives direct revoke'; END IF;
END $$;
CREATE FUNCTION q60_signing.later() RETURNS integer LANGUAGE sql AS 'SELECT 1';
DO $$ BEGIN
IF NOT has_function_privilege('q60_child','q60_signing.later()','EXECUTE') THEN RAISE EXCEPTION 'later PUBLIC default'; END IF;
END $$;
""")
        return probes
    finally:
        owner = command(['docker', 'inspect', '--format', '{{index .Config.Labels "' + LABEL + '"}}', container]).strip()
        if owner != container:
            raise RuntimeError('Q60_SIGNING_CONTAINER_OWNERSHIP')
        command(['docker', 'rm', '-f', container])


def build(root: Path, probes: dict[str, JsonValue]) -> list[dict[str, JsonValue]]:
    """参数为根及真实探针；返回逐项证据账；源pin或独立生成不一致抛ValueError。"""
    audited = audit(root)
    graph = document(root / BASE / 'body-order-f0-provided-v1.json')
    policy = {text_value(row['id']): row for row in rows(document(root / BASE / 'install-order-f0-provided-v1.json'), 'steps')}
    manifest = document(root / BASE / 'generated-selectors-v1.json')
    generated = {text_value(row['id']): row for row in rows(manifest, 'units')}
    runtime = load_generated_units(root, manifest)
    result: list[dict[str, JsonValue]] = []
    for item in audited:
        obligation = item.obligation
        identity = obligation.identity
        external = obligation.pending == Status.EXTERNAL
        entry: dict[str, JsonValue] = {'id': identity, 'category': obligation.category.value,
            'status': '待交付' if external else '仍拒绝', 'source_sha256': obligation.source_sha256,
            'source': policy[identity]['source_reference'], 'target': obligation.target,
            'requires': policy[identity]['requires'], 'reason': obligation.blocker,
            'missing_checks': [str(check) for check in sorted(obligation.required - {'source'})], 'installable': False, 'live_acl_verified': False}
        if obligation.category == Category.GENERATED:
            unit = generated[identity]
            independent = independent_sql(unit, root)
            original = b''.join(runtime[identity])
            if independent != original:
                raise ValueError('Q60_SIGNING_INDEPENDENT_MISMATCH:' + identity)
            entry['generation'] = {'manifest': unit, 'generator': manifest['generator'], 'inputs': manifest['sources'],
                'independent_generator': {'path': 'utils/q60_signing.py', 'sha256': sha256(Path(__file__).read_bytes()).hexdigest()},
                'independent_byte_equal': True, 'sql': independent.decode(), 'sql_sha256': sha256(independent).hexdigest(),
                'runtime_equivalence': '逐字段同序选择相同类型编码器；固定输入、输出及三个动作逐字节等于运行期native_definition；nullable不参与SQL渲染，真实列ABI与编码callee语义尚未验证。',
                'expected_catalog_candidates': [unit['object'], 'owner:dayu_platform_function_owner', 'acl:PUBLIC EXECUTE revoked']}
            entry['reason'] = '双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。'
        elif obligation.category == Category.CONTROL:
            entry['probe'] = probes.get(identity)
            entry['allowed_catalog_delta'] = None
            entry['allowed_catalog_delta_status'] = '尚未独立签发；观察差集不自动成为允许差集'
            entry['guard_chain'] = list(GUARD_CHAIN) if identity in GUARD_CHAIN else []
            entry['guard_adjacency_verified'] = False
            entry['reason'] = '缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。' if not external else obligation.blocker
        elif obligation.category == Category.DCL:
            entry['original_sql'] = item.details
            entry['probe'] = probes.get(identity)
            entry['evidence_template'] = {'execution_population': None, 'final_population': None, 'oid_signature_owner': None,
                'raw_acl_grantor_option': None, 'effective_acl_membership': None, 'later_created_explicit_revokes': None,
                'original_source_and_creation_order': policy[identity]['requires']}
            entry['reason'] = '原DCL签名/来源已封存；真实执行时全集、owner及有效权限未取得；合成通配/成员语义不能替代原前沿。'
        elif obligation.category == Category.DEPENDENCY:
            entry['graph_edges'] = {key: [row for row in rows(graph, key) if row.get('consumer') == identity] for key in EDGES}
            entry['provider_evidence_template'] = {'full_signature_oid': None, 'source_package_sha256': None,
                'owner': None, 'raw_effective_acl': None, 'consumer_binding': None, 'finite_dynamic_scope': None}
        result.append(entry)
    return result


def render(entries: list[dict[str, JsonValue]]) -> str:
    """参数为逐项账；返回中文签发报告；非法状态形状抛ValueError。"""
    lines = ['# Q60 任务40签发证据', '', 'installable=false；live_acl_verified=false。未启动完整安装，未更改S1–S5、固定SQL或分派。', '',
        '四类13+45+5+16=79项；其中控制a100:s0003归外部uuid-ossp交付。93口径为118减23依赖外部项、1个btree_gist交付项和1个控制类uuid-ossp交付项；即四类本侧78项加12冲突选版和3个扩展关联义务。其余12冲突选版和3个扩展关联义务也逐项列明仍拒绝及S4缺证，合计本侧93；不涉及用户侧扩展交付签发。', '',
        '两个独立实现从pin规格生成13份SQL并逐字节相等；JSON内封存完整SQL、39动作摘要、对象候选与等价性边界。双生成不是原前沿验收。', '',
        '独占PG16.14按digest、--network none运行；44条本侧控制、3条原DCL空目录拒绝与2条原通配DCL合成全集定向探针及通配/成员探针，逐条记录SQLSTATE、目录前后/恢复像与差分。外部uuid-ossp语句未执行。失败SQL没有成功后像，after=null。', '',
        '模板null表示缺证，禁止用观察差集自动签发允许差集。受限角色即使原生成功，也缺原锁/准入、成员/owner与有效ACL前沿。所有本侧93项保守仍拒绝。', '',
        '复算：`source .venv/bin/activate && python -m utils.q60_signing --check`；重新探针和生成：`python -m utils.q60_signing --write --probe`。', '',
        '| 类别 | 已签发 | 待交付 | 仍拒绝 |', '| --- | ---: | ---: | ---: |']
    for category in CATEGORIES:
        counts = Counter(text_value(e['status']) for e in entries if e['category'] == category.value and not (category == Category.DEPENDENCY and e['status'] == '待交付'))
        lines.append(f"| {category.value} | {counts['已签发']} | {counts['待交付']} | {counts['仍拒绝']} |")
    lines += ['', '## 逐项证据和具体拒绝原因', '', '| ID | 类别 | 状态 | 原因 | 证据 |', '| --- | --- | --- | --- | --- |']
    for entry in entries:
        if entry['category'] == Category.DEPENDENCY.value and entry['status'] == '待交付':
            continue
        identity = text_value(entry['id'])
        lines.append(f"| {identity} | {entry['category']} | {entry['status']} | {entry['reason']} | [JSON](signing-{identity.replace(':', '-')}.json) |")
    lines += ['', '## 用户侧23项外部前置交付清单', '', '每项JSON保留原图全部边、kind/name/creator_candidates/AST位置。提供方须补完整签名、源/包摘要、owner/raw及有效ACL与消费绑定；未声称本地生产者已穷尽。', '']
    for entry in entries:
        if entry['category'] == Category.DEPENDENCY.value and entry['status'] == '待交付':
            identity = text_value(entry['id'])
            lines.append(f"- [{identity}](signing-{identity.replace(':', '-')}.json)：{entry['target']}")
    lines += ['', '## 验证与限制', '', '本次测试：新签发测试16通过；连同S4/S5共51通过、1失败。失败为冻结的S4全文相等断言，与本任务更新boundary-evidence.md的要求冲突；未修改该断言。新增文件定向pyright为0错误；全仓pyright分析1723文件，305错误、0警告，仓库全量检查未通过。', '', 'README检查：本次未改变测试分层、运行入口或维护规则，且写集不含README，未作机械更新。']
    return '\n'.join(lines) + '\n'


def boundary_overlay(entries: list[dict[str, JsonValue]], original: str) -> str:
    """参数为逐项证据与S4文档；返回仅本侧状态覆盖层；不改原外部交付行，无预期异常。"""
    marker = '\n## 任务40本侧状态覆盖\n'
    baseline = original.split(marker)[0]
    lines = [baseline.rstrip(), marker, '以上S4表为原审计基准；当前本侧状态以下表及signing-evidence.md为准。未修改S4模块、断言和外部交付条目。', '',
             '本侧93项全部仍拒绝；四类78项，另12冲突选版、3扩展关联义务。未将合成PG成功冒称真实前沿签发。两个许可字段保持false。', '',
             '| ID | 类别 | 当前状态 | 证据 |', '| --- | --- | --- | --- |']
    for entry in entries:
        if entry['status'] == '待交付':
            continue
        identity = text_value(entry['id'])
        lines.append(f"| {identity} | {entry['category']} | {entry['status']} | [逐项JSON](signing-{identity.replace(':', '-')}.json) |")
    return '\n'.join(lines) + '\n'


def main() -> int:
    """参数来自CLI；返回零；任一源/封存/目录漂移抛异常，写操作限任务40允许路径。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    destination = ROOT / OUTPUT
    probe_path = destination / 'signing-probes.json'
    probes = collect_probes() if args.probe else document(probe_path)
    entries = build(ROOT, probes)
    files = {destination / ('signing-' + text_value(entry['id']).replace(':', '-') + '.json'): encode(entry) for entry in entries}
    files[destination / 'signing-evidence.md'] = render(entries)
    files[probe_path] = encode(probes)
    boundary_path = destination / 'boundary-evidence.md'
    files[boundary_path] = boundary_overlay(entries, boundary_path.read_text())
    for path, content in files.items():
        if args.write:
            path.write_text(content)
        elif path.read_text() != content:
            raise ValueError('Q60_SIGNING_ARTIFACT_DRIFT:' + path.name)
    print(encode({'items': len(entries), 'installable': False, 'live_acl_verified': False}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
