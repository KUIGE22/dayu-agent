# O20 expanded remediation · R3有限cache缺祖先补充

仅plan addendum，当前无实施/导入/测试/seed复制/运行资格。GO 3a667fe972db13373887f7af1b1362235eb1f50f06f977951f1ad601046d81e5 / 3023B；Root材料决定 27689f884e0b4644525d042bd2d8d4781cb2adf4ce801c6b0ceb67eb599649c3 / 1961B；独立R2复审 c605956f9b7237fa408b9d3c56809bfc20a15daacf5e606253bc55b896fb1df2。该复审结论open H/M/L=0/1/0，M01/L03已修，M02只余本缺祖先分支；旧报告原件不动。本作者仅提交分支修订，是否闭合待独立复审。

## 1. 唯一生效组合与优先级

R3是唯一active bounded addendum，只覆盖R2 plan.md:35–42中“缓存父目录无条件持FD”的合法缺祖先分支，以及原R2 type-decisions.json:/finite_ordinary_import_boundary/first_h_import_order、/actual_observation_fields（candidate_tool_and_P_boundary引用相同规则时亦仅此分支）。源文件父目录仍必须真实持有/核验；本补充不免除它。缓存父目录存在的原分支不改；所有其它R2路线、首次预载拒绝、实际normal spec/标准SourceFileLoader、真实cache_from_source路径、缓存对象拒绝、post身份、重复导入与current-entry例外原样生效。

优先级固定：
1. 本R3 plan的缺祖先分支，且仅该分支，覆盖前述R2无条件条款。
2. 下列原物理R2 plan/map/type保持active，未覆盖内容逐字生效。不得另复制map/type、搬路径或生成新解释副本。原593/49/604/141/C1exact8/原26及所有owner决定不变。
3. 原R2 inputs是闭合输入/历史引用；原R2 fix是修订说明，不能追加token或runtime许可。更早R1仅按R2明确继承的范围为基础，已经被R2修掉的alias/导入/四body摘要条款不能复活。
4. R3 inputs绑定当前plan与固定原件，R3 fix只作finding对照；各旧review的结论是各自历史事实，均非运行GO。

| 原R2角色 | 唯一物理路径 | 不变SHA256 |
|---|---|---|
| symbol-map.json | /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r2/symbol-map.json | edcae4ea80235494f75e572a26ef4eefca896cce2d97083500af6ab0a316bfa7 |
| type-decisions.json | /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r2/type-decisions.json | 4f4ba24dbe19829d5046d44267e3ece4b87c02853b6ad152f904076ae9c269ba |
| inputs.json | /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r2/inputs.json | 4aa5e00eb589f1c5a7903c774827223bf1b98bc0de15b5acf69ee7e8a31d6f34 |
| plan.md | /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r2/plan.md | e5369c3afc29fa7ae33d50457b94fca41c9a9086308579616bf73b1a191140fe |
| fix.md | /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r2/fix.md | 8c64ed7a2753f8ee9b4091a263cca4dbe6f5f5d8fad4c79622fc74d3b88cd800 |

本R3 plan路径为/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r3/plan.md；其自身SHA由关闭后inputs及外部Root实际绑定，不自填未来hash。发布严格plan → inputs → fix；不会创建任何新map/type、执行根或seed。所有51/52仍是未来actual count门，不称已运行。

## 2. 缺祖先证据的精确有限分支

输入仍是原R2已经选定source及同一实际cache_from_source(source,optimization=None)得出的绝对活动路径，以及当次真实sys.pycache_prefix/cache_tag/optimize/dont_write_bytecode。不得按默认字符串猜路径，不向任意root开放接口。Root未来source/依赖/route manifest先绑定该路径可用的真实安全既存起点；若非默认prefix落在未批准路线上，STOP材料缺失，不能临场扩权限。

沿该实际路径，使用Root已pin的真实安全既存目录FD开始，逐个“单组件”执行相对heldFD的NOFOLLOW named观察。存在的中间组件必须是安全目录，非symlink；随后O_DIRECTORY|O_NOFOLLOW相对open，返回即登记本地owned槽，并核named/held完整full9/flags/security/names一致。保留已验祖先链与FD，不能用带多段未验路径的一次open穿过symlink。原source、route与parent安全要求不降低。

遇**第一个真实ENOENT**时停止下行；只有ENOENT是缺席，EACCES/EIO/其它错误均保首错STOP。此时最后一个已经成功核实的目录就是最近真实安全存在祖先，它的FD继续持有。记录：
- actual source/full cache path、真实prefix/tag/optimize/dont_write_bytecode；
- Root起点及所有已遍历既存目录的实际path/父子组件/full9整数/flags/security/exact names，named与held绑定及真实FD所有权槽；
- 最近存在祖先是上述链的哪一个实际entry；FD整数只是当时观察，不能当持久化可复用权限；
- 首缺组件的精确basename、路径组件index、对同heldFD的单组件NOFOLLOW调用及实际errno ENOENT；
- 从首缺组件直到最终cache leaf的**完整有序未解析后缀**，包括任何缺失的中间层。祖先路径+全后缀必须精确还原actualcachepath，不能只记末尾.pyc，也不能把未下行的层冒称已逐件lstat。

不得为缺席层造目录、假FD或fullstat、借后见状态补出生/身份，也不追认新祖先。该分支是原有限source preflight中的必要判断，不新增通用walk/loader/framework/publicroot API或第四工具源。

## 3. 紧邻导入复核及停止

在同一Root协作源窗口、紧邻原ordinary import前：
1. actual computed cache route/prefix/tag/optimize和源pins仍同原记录；
2. 对**同一批原持有FD/同一named链/同一最近祖先**重核full9/flags/security/exact names，不换起点；
3. 仍在同一最近祖先FD，对同一首缺组件做同一个单组件NOFOLLOW观察，必须再次ENOENT；完整后缀原样，不能重新下行挑更近祖先；
4. 首缺组件若新出现，即使最终cache leaf仍缺席，也STOP；不能rebase、接受它或解释为本工具/rename。已有祖先被替换/移除、ctime/flags/权限/names或未知变化、symlink/非目录、EACCES/IO均按原首错STOP；
5. 通过后只走原R2 ordinary import；post source/spec/route/cacheabsence身份门不变。用同一祖先/首缺证据再次检查，不创造缓存或“修复”原路径。逐一关闭每个已取得FD，独立保primary及有序cleanup secondary，不重试不确定close的同一整数。

缓存leaf存在时，任何regular/symlink/坏链接/目录仍立即拒绝且不读pyc；本分支不是允许缓存的新例外。现有parent而leaf缺席时父FD照原要求真实held；仅确实缺parent才改用最近安全存在祖先。协作检测不冒称OS独占、inode-CAS或对恶意并发解释器的防御。没有观测到的cause保持unknown，不猜创建者。

## 4. 三个具体形状

**已有父，叶缺席。** 实际cacheparent已存在、安全，持它的FD，NOFOLLOW查leaf返回ENOENT。nearest=cacheparent，suffix=[实际leaf]；重核同parent和同leaf。没有理由退回更高目录，也不能因查leaf失败就忽略parent安全。

**默认N5父缺席。** 固定真实N5源父为/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122。当实际prefix=None、tag=cpython-311且optimize=0并经cache_from_source确证时，活动路径形如该父/__pycache__/s0b_validation_controller.cpython-311.pyc；这里是条件化路径示例，非本轮运行观察。若__pycache__为首ENOENT，持有的nearest是原N5源父FD，missing=__pycache__，suffix恰[__pycache__,实际计算的cacheleaf]。不能要求不存在的__pycache__ FD；也不能把当前或复审的历史absence代当未来fresh检查。

**深prefix后缀缺席。** 实际非默认prefix完整路径在Root批准路由内，从其已pin的真实安全存在起点走过全部存在层。若相对组件a首先ENOENT，则记录[a,b,...,actual-source-encoded-components,...,cacheleaf]全部未解析后缀，nearest是a的实际已有父。不给a/b造FD，不只记录cacheleaf。紧邻复核a仍ENOENT；a若新出现而b/leaf缺席也拒绝，不下行重新绑定。所有具体组件数组/祖先身份/errno都待未来真实运行取得，当前无未来fact。

## 5. 有限计划回归与精确计数

原R2 type的IMPORT01–IMPORT10完整case记录逐字保留，由本inputs引用/保存；本R3只再加IMPORT11–IMPORT13三个具名向量。计划named row计数严格len(original10)+len(added3)=13，ID唯一。原有多条件或子断言不充作更多独立pytest；未来实际参数化/collected/executed/skipped数及target-fired逐项如实报，不把13称已执行数。

| 具名计划向量 | 情形 | 固定期望 |
|---|---|---|
| IMPORT01 | owned fresh source, standard correct route/cache absent/preloaded absent -> ordinary import once, actual body marker once; post pins/route/cache exact | 原R2完整expected/限定不变；见其原type表 |
| IMPORT02 | ordinary import owned real module first, then request first-import gate -> reject even valid-looking file/codefilename/hash, marker not run again; no sys.modules deletion or fake attributes | 原R2完整expected/限定不变；见其原type表 |
| IMPORT03 | fixed private PathFinder correct but normal route selects another real owned source -> reject before its target body, preserve both route facts | 原R2完整expected/限定不变；见其原type表 |
| IMPORT04 | computed active cache any present regular bytes -> reject BEFORE bytecode read/target import; cache bytes untouched, no need to create executable valid pyc | 原R2完整expected/限定不变；见其原type表 |
| IMPORT05 | active cache symlink/dangling-link/directory or lstat EACCES/EIO -> exact refusal/primary/errno, no body/fallback/repair | 原R2完整expected/限定不变；见其原type表 |
| IMPORT06 | fresh child actual nondefault pycache_prefix, with declared ordinary optimize0 route -> gate computes true active path, refuses a sentinel there; do not test only hardcoded __pycache__ | 原R2完整expected/限定不变；见其原type表 |
| IMPORT07 | candidate package __init__ or tool parent resolves old/unlisted source, or app namespace is preloaded by normal real owned import -> reject before new body; no old target import | 原R2完整expected/限定不变；见其原type表 |
| IMPORT08 | post-gate source/cache/normal-route drift or custom/nonstandard loader -> reject before use, all independent observations/closers attempted and original primary preserved | 原R2完整expected/限定不变；见其原type表 |
| IMPORT09 | plain exact VT/P current-entry exception is confined to that file with parent-before facts; arbitrary preloaded candidate/h cannot claim current entry or current-PID reuse | 原R2完整expected/限定不变；见其原type表 |
| IMPORT10 | successful ordinary V initialization followed by normal repeat import returns same V/h instances without second bootstrap; stale preloaded h without actual first-import observation rejects | 原R2完整expected/限定不变；见其原type表 |
| IMPORT11 | active cache leaf missing while actual parent exists and is safe | existing parent is nearest held ancestor; first missing component=leaf, suffix has one component; same parent/full9/security/names and leaf ENOENT immediately before import; legal source body once |
| IMPORT12 | actual default N5 route with missing __pycache__ parent | hold exact existing N5 source parent; NOFOLLOW stat __pycache__ at sameFD gives ENOENT; suffix=[__pycache__,actual tag/opt cache leaf] from actual cache_from_source; same ancestor/missing fact rechecked; legal body once |
| IMPORT13 | actual permitted nondefault prefix has deeper first missing ancestor and multi-component suffix | traverse only existing safe components from Root-pinned safe anchor; first ENOENT + all remaining intermediate components/final leaf retained; same held/named ancestor/missing/fullsuffix immediately rechecked; legal body once; no creation |

IMPORT05的原symlink/permission/IO拒绝合同同样适用于本walk的祖先组件，不能仅测leaf；IMPORT08原source/cache/route漂移明确涵盖首次记录后首缺目录出现、祖先names/full9/security漂移，必须原预导入gate拒绝、body marker不运行且没有重绑。它们是原两个case在本补充分支的适用条件，不删原反例、不借“另找缺leaf”通过。三新增合法向量各核真实单组件ENOENT、完整suffix、same-held-ancestor复核、ordinary body一次和实际post/closers，均仅未来owned普通合成fixture，不触真实N5缺席路径，也不赋owned替代e9资格。

## 6. 不变门、风险与交付

M01字符串forwardreference与C1exact8、L03唯一occurrence action+binding_map_id/18+1/EB26已由R2独审判已修，本补充不再改。593/49/604/141、原scope/ports/authority/runtime/error顺序、sourcecache/preloaded边界、真实e9/stdio/raw-beforeparse/PIDwait/UNKNOWN/primsec/allclosers、strict51/final52 futurecounts、newVVT/P完整lineANDbranch80/excluded0、表外diagnostic STOP、Rootseed前置及未来独立fullreview/aggregate全部原样。

本轮只读GO/决定/复审/R2五文书，新增三文书；未调用cache_from_source/目标walk，未导入/编译/运行目标或test，未复制包、建executionroot、改cache/modules/旧源/Git/Host/Clock/peer/VM/PG/network。无当前目标cacheabsence新观察，无未来成功/身份/hash。Root实际seed/目录安全/路线/资源与协作窗口仍待后续GO，当前材料决定已足够写此唯一分支，无另留开放设计选择。未知材料或运行漂移仍具体STOP Root。

三件均空OEXCLNOFOLLOW regularFD先安全64再ANYbody，原tool先打印完整initial/beforebody整数事实，同保本件；写尽0444/file+actualheldparentfsync/逐close、两个同时独立NOFOLLOW完整readback。R2物理map/type不重生成、不复制、不修metadata；本R3后停写交独立复审，不自accept。


## 本件首正文前的实际出生事实

{
  "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-expanded40-remediation-plan-r3/plan.md",
  "initial": {
    "dev": 16777232,
    "ino": 106491491,
    "mode": 33152,
    "uid": 501,
    "gid": 20,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795387256255551885,
    "ctime_ns": 1795387256255574177,
    "flags": 0
  },
  "native_before": {
    "dev": 16777232,
    "ino": 106491491,
    "mode": 33152,
    "uid": 501,
    "gid": 20,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795387256255551885,
    "ctime_ns": 1795387256255574177,
    "flags": 0
  },
  "before_ANYbody": {
    "dev": 16777232,
    "ino": 106491491,
    "mode": 33152,
    "uid": 501,
    "gid": 20,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795387256255551885,
    "ctime_ns": 1795387256255631802,
    "flags": 64
  },
  "native_fchflags64_calls": 1,
  "native_returncode": 0,
  "native_argument_types": [
    "ctypes.c_int held regularFD",
    "ctypes.c_uint32 64"
  ],
  "prior_durable_intent": false,
  "retrospective_actual_observations": true,
  "raw_observation": "BIRTH_INITIAL/BIRTH_BEFORE_ANYBODY actual tool stdout immediately before body; no old facts reconstructed"
}
