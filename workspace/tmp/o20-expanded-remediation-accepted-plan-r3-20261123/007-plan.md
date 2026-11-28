# O20 expanded strict remediation PLAN FIX R2

本R2是唯一active补救计划修订，只修Root接受的M-O20-EXP-PLAN-01、M-O20-EXP-PLAN-02、L-O20-EXP-PLAN-03；当前plan-only，待独立rereview，不自accept。GO 3123b1b6f14d9f34cd28f8ee10c9f273b9d4581b39d65a83286c6aea99bbaa97 / 2996B；review 678246955aab7c6370395ac51c43d699964b3ce120d3f695bf223260532c4519，其原open H/M/L=0/2/1原件保持。

唯一旧规范基础为已钉R1 plan.md SHA 0cdc7628cef59e9b75de78af46c976f1797438d39d9009d4986e527e14429e96 与其map/type/inputs；所有未涉及三finding的逐项决定、593/220/49/604/141/C1exact8、18KEEP、五body（旧四+EB26）、worker真实digest同cohort、原26、运行guard/ports/authority/ABI披露、pure/strict/coverage/首失败STOP/无B与Host资格均保留。R2下面三处明确supersede原R1的错误alias表示、未闭合导入边界及旧body摘要优先级；不得并用旧错误表面输入。R1不热改、不重封、不重演其出生动作。

已关闭本代symbol-map SHA edcae4ea80235494f75e572a26ef4eefca896cce2d97083500af6ab0a316bfa7 / 2113307B；type-decisions SHA 4f4ba24dbe19829d5046d44267e3ece4b87c02853b6ad152f904076ae9c269ba / 227117B；inputs SHA 4aa5e00eb589f1c5a7903c774827223bf1b98bc0de15b5acf69ee7e8a31d6f34 / 14239B。map/type → inputs → plan → fix严格无环，只有后继引用前件；自身和未来SHA不内填。

## 1. M01：Python3.11精确递归类型

唯一精确声明如下，两个generic递归参数必须使用字符串前向引用，不是取未绑定自名值：

    HostStoreJsonValueV1: TypeAlias = None | bool | int | float | str | list['HostStoreJsonValueV1'] | dict[str, 'HostStoreJsonValueV1']

from __future__ import annotations只推迟注解，不推迟这条TypeAlias赋值右侧求值；本写法使初始赋值不读取未绑定自名。完整None/bool/int/float/str/list/dict[str,递归]域不变，包括stdlib loads可产生的非有限float仍交原字段检查/allow_nan=False按原时序处理。

五loads的原调用/try/keys/错误顺序、C1八字段新annotation的名字及对应八个expected字符串、所有enum/可信scope/authority、encoder body摘要与canonical bytes全部保持。当前只用ast.parse读语法/字符串节点，未compile/evaluate/import该alias或目标模块。未来合法pure阶段在本普通来源门通过后，真实普通import其模块并正常get_type_hints，结合原JSON完整正负矩阵验证；不能在本计划执行。

## 2. M02：实际执行来源必须在首次普通导入前闭合

具体有限合同唯一为本type-decisions.json/finite_ordinary_import_boundary。它只涉及固定N5、Root新普通候选包以及本代V/VT/P，不是通用loader、任意root参数或新捕获器。49是strict/sourceguard，不是导入许可；原49中的test/fixture模块始终禁止执行/导入，只有newVT/P可执行测试模块。候选生产模块及必要未改Python依赖/资源由未来Root完整manifest绑定，当前不复制包、不访问附带业务数据、不把767候选或47MB资源整体加入。

仅借R8 R4首次普通导入的标准route/cache/preloaded原则，参考SHA 975888928cba1551de2e039c1d2f5376d881aeb5a7e3562a91e2929c7ecb6e0f；不搬其-I/-S、FD0、produce/cold/window/testroster或执行架构。沿本O20已许可managedPython/实际argv/cwd/HOME，相关环境只白名单。-B仅禁止写cache，不能证明未读；__file__/codefilename/hash元数据也不能单独证明执行了该.py。

### 启动及固定路线

1. Actual V entry script and config saved/closed/pinned before any tool. Parent supervisor binds its exact real script argv/source-before. Standard direct script __main__ is the sole current-entry exception, not an imported helper or arbitrary preloaded module.
2. New V must remove the old top-level h import ordering from its new source only: standard-library bootstrap and finite route/full-source/cache/preloaded checks run before the first ordinary import s0b_validation_controller. Original E/A/e9 files remain unchanged.
3. Use managed Python3.11 and existing -B, truthful HOME/cwd. No claim -B blocks cache reads; no borrowed R8 -I/-S requirements or generic new launch profile. PYTHONPATH is exact ordered new tool root, candidate ordinary package root, fixed N5, followed by only fixed runtime/declared dependency directories from Root manifest. No empty entry, ambient user route, old W/source tree, unapproved namespace fallback or searchroot wildcard.
4. Root future preparation pins interpreter/runtime importlib and finite allowed dependency sources. sys.meta_path/finders/path hooks and sys.path_importer_cache for these routes must be standard approved runtime/bootstrap or the explicitly pinned pytest framework paths; unexpected/custom finder/loader/subclass/sitecustomize/usercustomize/routing override rejects before target import. Do not delete or replace them.
5. pytest child collection is fixed exact VT/P paths, plugin autoload disabled and --assert=plain so assertion-rewritten cached test code/custom assertion loader is not accepted; no conftest from original application tree. Necessary options are narrowly for plain standard source loading, not R8 flag inheritance.

### 首次e9普通导入

1. Before adding/using N5 route: name absent from sys.modules entirely, including None/initializing/valid-looking preloaded. All current helper source aliases/preloaded modules originating fixed helper path but different names reject; no alias or sys.modules edits.
2. Validate physical pinned N5 source/parents without symlinks, full9/flags/length/SHA by dual held independent NOFOLLOW. PathFinder.find_spec(name,[exact N5 parent]) must be ordinary exact SourceFileLoader, exact name/origin/loader.path, has_location true, no namespace/subclass/sourceless/extension.
3. With exact declared normal sys.path already in place and target absent, importlib.util.find_spec(name) must return the same standard SourceFileLoader/name/source/origin/search-location semantics as private fixed PathFinder result. A correct private PathFinder alone is insufficient.
4. Compute active cache via importlib.util.cache_from_source(exact source,optimization=None), using actual sys.pycache_prefix, sys.implementation.cache_tag and sys.flags.optimize; record all actual values and resulting absolute path. Do not assume default __pycache__, and do not read/validate/deserialise bytecode.
5. NOFOLLOW lstat active cache path: only FileNotFoundError is absence; every present regular file/symlink/dangling link/directory rejects. Permission/IO/API errors reject. Also reject same-stem legacy .pyc/sourceless or extension competition and unapproved package source selection; no delete/chmod/fix/fallback. Existing nonactive cache is not read or removed and provides no authority.
6. Held source/parent and cache-parent identity/security plus actual names before/after are bound. Immediately before ordinary import repeat source identity, actual normal spec, target-absent, active cache absence and route snapshot. Root cooperative no-other-writer window covers this interval; no inode-CAS or hostile interpreter/concurrent writer proof.
7. Perform only ordinary import s0b_validation_controller; no spec.loader.exec_module, loader.get_code, custom loader, copied e9, importlib.reload, fakefile/sys.modules alias or bytecode path.
8. Immediately after import before use: same module from this first ordinary import, exact full source pins, actual spec/loader/__file__/execute.__code__.co_filename and computed active cache path still expected/absent, unchanged approved routes; close actual import observation then h may be used. Metadata is necessary only after the pre-import source-only gate; it alone never qualifies executed code.

### 候选/VVT/P有限边界

1. Apply the same source-only standard-route/cache gate to every finite Python source module in the Root closed candidate/tool/dependency manifest BEFORE its first app/tool import chain. Resolve package parents iteratively by standard PathFinder with explicit expected parent directories without importing parents just to discover names. Each __init__.py and child module has exact expected physical source and active cache absence; no implicit namespace package merging with old tree.
2. Before first candidate chain, any dayu package/module or selected candidate module already loaded is rejected, including an apparently correct file/hash. Likewise fresh VT import of validation_controller requires that name absent, then new V initialization qualifies h. No stale preloaded helper/candidate is upgraded by metadata.
3. For pytest loading of the currently executing VT/P file, actual parent V source-before/command has already gated that exact fresh file, its standard source route/cache absence and fixed plain collection path before launching child. At module start before its target imports recheck current self spec SourceFileLoader, source pins, actual cache absence and declared routing. Only this exact designated in-progress current test module may already be in sys.modules; this exception never extends to h or an app module.
4. VT ordinary imports new validation_controller once, whose first initialization gates absent h; repeated ordinary import of that same already initialized V only returns the same ModuleType and does not re-run or re-qualify h. If h exists without this current PID completed first-import observation, reject; never accept it by file metadata. P does not bootstrap a second h.
5. After a first permitted candidate chain, inspect all newly loaded finite candidate dependencies for expected standard loader/source/full pins/active absence and unchanged route before using app values. No unlisted candidate/import dependency permitted; Root must decide missing material. Subsequent ordinary reuse only of exact same module instances from that actual current-PID completed source-only import observation, not a generic preloaded exception.
6. No metadata-only acceptance for code used by V, VT or P; no module/cache deletion, reload, changed e9, compatibility shim or arbitrary import API. Audit/import/file read traps run before app chain and still prohibit Host/SQLite/Popen/socket/secret/application writes. Root complete package context, dependency pins/cache-route observations and cooperative window are future hard prerequisites, not current success.

实际必须在先封输入/command与同一PID中记录完整actual route、预加载absence或严格current-entry来源、PathFinder固定spec与真实normal spec、全部source pin/held-parent、prefix/tag/optimize和真实计算cache路径、NOFOLLOW absence/errno、普通import是否实际发生及post identity。其后普通重复import只复用实际本PID已闭合的同一module实例，不另赋资格。不得仅根据module metadata让此前已有合法-looking模块通过，也不能用owner消息的当时cache absent代未来观察。

保持Root协作单写边界，cache/source前后及紧邻导入复核可检测漂移，不宣称对恶意并发或已遭篡改解释器的inode-CAS。任何unknown route/custom loader/权限错误/activecache存在/预载/候选混旧/额外依赖都STOP原首错，不删除cache/sys.modules、不reload或更换e9/loader，不fallback猜修。

有限未来pure回归（目前仅计划、未执行）：

- IMPORT01：owned fresh source, standard correct route/cache absent/preloaded absent -> ordinary import once, actual body marker once; post pins/route/cache exact
- IMPORT02：ordinary import owned real module first, then request first-import gate -> reject even valid-looking file/codefilename/hash, marker not run again; no sys.modules deletion or fake attributes
- IMPORT03：fixed private PathFinder correct but normal route selects another real owned source -> reject before its target body, preserve both route facts
- IMPORT04：computed active cache any present regular bytes -> reject BEFORE bytecode read/target import; cache bytes untouched, no need to create executable valid pyc
- IMPORT05：active cache symlink/dangling-link/directory or lstat EACCES/EIO -> exact refusal/primary/errno, no body/fallback/repair
- IMPORT06：fresh child actual nondefault pycache_prefix, with declared ordinary optimize0 route -> gate computes true active path, refuses a sentinel there; do not test only hardcoded __pycache__
- IMPORT07：candidate package __init__ or tool parent resolves old/unlisted source, or app namespace is preloaded by normal real owned import -> reject before new body; no old target import
- IMPORT08：post-gate source/cache/normal-route drift or custom/nonstandard loader -> reject before use, all independent observations/closers attempted and original primary preserved
- IMPORT09：plain exact VT/P current-entry exception is confined to that file with parent-before facts; arbitrary preloaded candidate/h cannot claim current entry or current-PID reuse
- IMPORT10：successful ordinary V initialization followed by normal repeat import returns same V/h instances without second bootstrap; stale preloaded h without actual first-import observation rejects

以上仅在另授owned合成普通源/真实解释器框架验证，并留真实file/argv/PID/body-marker/当前loader/实际cache路径与primary-secondary/closers。错误用例要命中对应pre-import拒绝且body marker未运行，不能用wrong-path冒目标覆盖；owned预载由此前真实普通import形成，不伪造模块属性或删项。合法e9实际导入仍用原固定e9，ownedfixture不变成e9/Host来源资格。不得为了造cache读取有效或执行不受信pyc：任意present字节就必须在读取前拒绝。

## 3. L03：四body当前occurrence是唯一改写权威

唯一token改写输入：four_body_qualified_overlay各body的all_identifier_occurrences_MAP_or_KEEP中，当前action + binding_map_id + exact旧新token/qualifiedowner/内层及物理坐标。qualified MAP查既定593表；HISTORY_POISONED使用明确保留的T26:HISTORY_POISONED，不是第594个名称映射；KEEP binding_map_id为null，严禁写。

原counts/exact_changes已经改名historical_R2_counts_NOT_IMPLEMENTATION_INPUT、historical_R2_exact_changes_NOT_IMPLEMENTATION_INPUT；每行原rule移到historical_R2_rule_NOT_AUTHORITY。它们只解释旧R2，不参与当前代码生成或校验。新current_rule与action一致；current_counts仅从当前occurrence派生，exact_changes如需展示也只能filter action != KEEP_EXACT，不维护第二份可独立演变的改写表。all_calls等是owner/call证明，不是另一个token改写入口。

| body | qualified MAP | original26 global | 总实际改变 |
|---|---:|---:|---:|
| EH100 | 5 | 1 | 6 |
| EH1642 | 3 | 0 | 3 |
| ES61 | 3 | 0 | 3 |
| ES469 | 7 | 0 | 7 |

恰18+1，共19；四body仍6/3/3/7，原301occurrence/body/tokenSHA/physical坐标/正反AST证明/非目标literal bytes/ES469 commit转义全部原样。额外EB26一处保持原R1exact发生点且不混进18+1。没有新增owner、inner body或改动业务行为。

## 4. 继承的实施/验证门与当前边界

R1 source49、futureE=49+存盘newVVT=51、final=51+P=52都只派生未来count，不是已运行。完整普通Python包种子/未变依赖与资源manifest、source-parent/cache route及协作窗口必须先由Root在实施GO中闭合，当前不预物化、不运行新VVT/P。旧A457/E40/1643与原0/2/1报告永存；E51表外诊断STOP Root，不自动N/T/新代。

Root独立plan接受与另GO后才可实施；newV必须先做本pre-import门再普通import固定e9，不能保留旧E顶层先import后核身份的顺序。原h raw/result耐久readback-beforeparse、真实CommandRecord全等/argv/PID/wait、known非零/UNKNOWN、首错/全部closer/secondary、sourcebefore/after、单次formal失败停门全部不退化；无第二executor、无e9改动。

未来strict全部诊断0、实际51/52 count，Node官方入口/精确extraPaths/relativeinclude、selectedRuff0，newV/VT/P各完整line AND branch>=80/excluded0继续原合同，不能减denominator/省旧向量或以新增fixture数量作实测成功。材料不合/不能合法pure构造SourceAuth、import副作用、缺依赖或表外行为需要均具体STOP Root。

当前仅5新文书与只读stdlib AST/JSON/文本/metadata；没有compiler/test/targetimport/implementation/包copy/新executionroot/Host/Clock/peer/PG/VM/network/Git/index操作。无额外typing/publicowner/产品/B改动。独立rereview前不接下一门；作者仅提交三finding的修订与证据，不判其已关闭。


## 本件实际首次出生事实

{
  "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r2/plan.md",
  "initial": {
    "dev": 16777232,
    "ino": 106490521,
    "mode": 33152,
    "uid": 501,
    "gid": 20,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795386510771447354,
    "ctime_ns": 1795386510771466937,
    "flags": 0
  },
  "native_before": {
    "dev": 16777232,
    "ino": 106490521,
    "mode": 33152,
    "uid": 501,
    "gid": 20,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795386510771447354,
    "ctime_ns": 1795386510771466937,
    "flags": 0
  },
  "before_ANYbody": {
    "dev": 16777232,
    "ino": 106490521,
    "mode": 33152,
    "uid": 501,
    "gid": 20,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795386510771447354,
    "ctime_ns": 1795386510771501146,
    "flags": 64
  },
  "native_fchflags64_calls": 1,
  "native_returncode": 0,
  "native_argument_types": [
    "ctypes.c_int held regularFD",
    "ctypes.c_uint32 64"
  ],
  "native_failure_contract": "return -1 -> original errno, STOP before body; no retry/cleanup metadata repair",
  "prior_durable_intent": false,
  "retrospective_actual_observation": true,
  "raw_observation": "BIRTH_INITIAL and BIRTH_BEFORE_ANYBODY printed to actual tool stdout before this first body; not retrofitted R1 facts"
}
