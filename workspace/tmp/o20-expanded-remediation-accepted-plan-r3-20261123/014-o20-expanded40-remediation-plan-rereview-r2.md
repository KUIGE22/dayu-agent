# O20 expanded strict 补救计划独立复审 R2

## 结论

**计划复审未通过，open H/M/L = 0/1/0。** M-O20-EXP-PLAN-01 与 L-O20-EXP-PLAN-03 已修复。M-O20-EXP-PLAN-02 的正常导入解析、缓存对象拒绝、预载和重复导入策略已明确，仍需补全活动缓存的祖先目录合法缺席时如何取证。原 R1 报告与 0/2/1 结论永久保留。本件只评价修订计划。

## 原标题和最终状态

|原 finding|本轮标题与状态|
|---|---|
|M-O20-EXP-PLAN-01 · 递归 JSON alias 在 Python 3.11 普通导入时先读取未绑定自名|已修复 · 递归 JSON 类型别名使用 Python 3.11 字符串前向引用|
|M-O20-EXP-PLAN-02 · 验证工具的 pin 没有覆盖其实际加载的代码|部分修复 · 固定来源导入仍缺合法缓存祖先缺席时的证据分支|
|L-O20-EXP-PLAN-03 · 新内嵌体 MAP 和旧 KEEP 字段同时存在而未定义明确优先级|已修复 · 当前 occurrence 表是唯一改写输入|

### M-O20-EXP-PLAN-02 · 部分修复 · [中] · 固定来源导入仍缺合法缓存祖先缺席时的证据分支

R2 plan.md:35–42、46–55 及 type-decisions.json:1868 起的 finite_ordinary_import_boundary 已要求精确 N5 PathFinder 和真实 normal spec 一致、普通 SourceFileLoader、实际 cache_from_source 的 prefix/tag/optimize、缓存 leaf 的 NOFOLLOW absence、首次预载拒绝、紧邻重复检查及导入后取证。实际 V 脚本启动绑定父 before/argv。VT/P 的 --assert=plain 与每个当前入口例外分别受新文件/执行 PID/验过的路线限定。重复普通导入只复用当前 PID 已有来源记录的同一对象。固定候选正常包树先有 Root manifest，包解析不为查 dotted spec 提前导入未验父包。十个未来 owned 用例保持规划状态。这些修订构成原 M02 的主要修复。

剩余缺口在 plan.md:39–40 及同一精确数据表的 first_h_import_order/actual_observation_fields。规则接受 FileNotFoundError 的 active cache 缺席，同时要求缓存父目录自身有 held FD/identity/security/names。允许的无缓存树可以先缺整个缓存父目录，FD 取不到。独立只读 lstat 表明原固定 N5 来源目录的默认名 __pycache__ 当前缺席，邻接旧同名 .pyc 也缺席。这仅为当前命名事实。未来 path 仍以 actual cache_from_source 为准，默认分支若适用，确会遇到此材料情形。新包在 fresh/-B 下也可能从无 cache 父目录开始。拒绝该情况会把可允许的源导入变成错误 STOP。随意采用后见父身份或造目录又会越过既定只读来源边界。

Root 已封材料裁决 controller-O20-missing-cache-ancestor-plan-decision.json，1,961 B / SHA-256 27689f884e0b4644525d042bd2d8d4781cb2adf4ce801c6b0ceb67eb599649c3，本审另行完整双读核符。它给出下一受控补正文书的精确规则。沿实际完整缓存路径按组件 NOFOLLOW，从最近已存在且核实安全的目录持续持 FD，记录其 held/named 身份、安全、names，实际首个 ENOENT 组件与完整未解析后缀。在紧邻首次普通 import 时对同祖先和相同缺席事实重查。若默认 N5 的 __pycache__ 缺席，可由既存原 N5 目录证明。非默认 prefix 的缺席必须保真实全后缀。symlink、EACCES、未知变化仍立即停，旧缓存或祖先目录不创建、不修复，也不推认后续新祖先。冻结 R2 文书尚未纳该分支，因此本轮保持同一个 M02 开放。建议在下一有限 addendum 把该已裁决分支纳入唯一解释，并让未来测试分别核缺 leaf 且父存在、缺父及更深缺 suffix。修复风险低。

## 已闭合修订和不变边界

- **M01。** AST 独立核对 type-decisions JSON_exact_deltas/recursive_alias_Python311_contract 与 plan.md:13 同一声明。七个域分支保持 None/bool/int/float/str/list/dict[str,递归]，两个递归参数都是字符串，赋值 RHS 无对未绑定自名的 Name 求值。八个 C1 字段和对应字符串、其调用者、原 JSON 编码体摘要、原五个 loads 及其余精确 JSON delta 与 R1 一致。提前拒绝、非有限 float 及原 canonical 错误顺序依旧。此判断由 Python 3.11 赋值语义及只读 AST 得出，普通导入及 get_type_hints 的纯验证仍待未来。
- **L03。** plan.md:74–76 和 symbol-map 的 four_body_rewrite_input_precedence/current_occurrence_authority 唯一指定 action + binding_map_id 加 exact owner/token/coordinates。旧 counts/exact_changes 全改名 historical_R2，原 rule 移至 historical_R2_rule_NOT_AUTHORITY。四处曾在 `KEEP_NO_BOUND_MAPPING` 字段下的新 X121/X122 有效 action 均可直接指到组合表，旧规则仅属历史。独立重新按实际外层 token/内层坐标匹配原 bytes/SHA 和 19 个被选叶，复算新正向 AST 摘要。EH100/EH1642/ES61/ES469 改写数为 6/3/3/7。301 occurrence = 282 KEEP + 18 qualified + 1 既定 T26:HISTORY_POISONED。EB26 原单例及原 15 literal、511 reflection、18 旧 KEEP supersession、两个 writer owner 和 worker digest 规则保持。这里的 AST 是内存推导，未来物理源码仍需 actual 等价证据。
- R2 组合数据比对保 593 个目标/220 新 owner/49 源、604 与 141 唯一 raw indices、原 26 及 32 callback、C1 exact8，无新增名称或类型修复范围。51/52 是未来 include 的推导，旧 A457 与 E40/1643 仍 FAILED。原 byte-seal 及真实 N5 唯一执行器、Wb cwd/真实 HOME、raw 耐久先于解析、known 非零/UNKNOWN、首错及有序次错和所有 owned close 保持。本轮没有重做旧源或历史运行资格。

## 身份、世代和边界

|已核新件|实际 B|SHA-256|
|---|---:|---|
|symbol-map.json|2,113,307|edcae4ea80235494f75e572a26ef4eefca896cce2d97083500af6ab0a316bfa7|
|type-decisions.json|227,117|4f4ba24dbe19829d5046d44267e3ece4b87c02853b6ad152f904076ae9c269ba|
|inputs.json|14,239|4aa5e00eb589f1c5a7903c774827223bf1b98bc0de15b5acf69ee7e8a31d6f34|
|plan.md|17,981|e5369c3afc29fa7ae33d50457b94fca41c9a9086308579616bf73b1a191140fe|
|fix.md|4,204|8c64ed7a2753f8ee9b4091a263cca4dbe6f5f5d8fad4c79622fc74d3b88cd800|

修订 GO 3123b1b6f14d9f34cd28f8ee10c9f273b9d4581b39d65a83286c6aea99bbaa97 和旧独审 678246955aab7c6370395ac51c43d699964b3ce120d3f695bf223260532c4519 全符。目标加直接引用去重 17 件，含旧 R1 四件、四个已钉实际 stdlib 源、N5 e9 和仅作原理依据的 R8 R4 文书。加上从 R1 精确输入继承的清单共 235 件。双同时独立 NOFOLLOW FD 完整核对 bytes/SHA/flags/fullstat9，前后 named/held 完全一致。旧资料的实际 mode 按各自记录。

五个新件的初始 flags0/size0、正文前 flags64/size0 和一次 native 返回0 均有完整文书内出生记录，与各当前 inode 同一，最终均 0444/flags64。该层是对已封文书中的历史原始数值和现盘身份交叉核对。未直接读取其他 agent 的原工具 stdout 转录，也未重演历史出生。发布 DAG 为 map/type → inputs → plan → fix，未见后继、自身或未来摘要回指。

Open Questions。Root 已给 M02 的上述材料裁决，需落盘有限 addendum 并独立复核。其余两项无未定的实施选择。

Residual Risk。实际普通包 seed、精确依赖/资源 manifest、实际 loader/cache 来源、E51/final52/导入和十项合成用例、strict/Ruff、逐新源 line 与 branch≥80/excluded0、代码数据审和 aggregate 仍由后续 Root 门取得。P 纯构造若无法合法形成 SourceAuth 就停。B、Host、Clock、peer、G1/G2/G3 保持既有资格界限。此轮只做只读文本/JSON/AST/整数及元数据，无目标编译或导入、测试、SQL、现场或网络调用。旧件、源码与 Git/index 保持原状。

本件为唯一新复审报告，自身 SHA 外报。以下是首个正文字节写入前真实空 FD 的记录。

```json
{
  "before_ANYbody": {
    "ctime_ns": 1795386860596733991,
    "dev": 16777232,
    "flags": 64,
    "gid": 20,
    "ino": 106491022,
    "mode": 33152,
    "mtime_ns": 1795386860596649782,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "initial": {
    "ctime_ns": 1795386860596680283,
    "dev": 16777232,
    "flags": 0,
    "gid": 20,
    "ino": 106491022,
    "mode": 33152,
    "mtime_ns": 1795386860596649782,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_fchflags64_calls": 1,
  "native_fchflags64_rc": 0,
  "prior_durable_intent": false,
  "recorded_UTC": "2026-11-22T22:34:20.596861+00:00",
  "retrospective": true
}
```
