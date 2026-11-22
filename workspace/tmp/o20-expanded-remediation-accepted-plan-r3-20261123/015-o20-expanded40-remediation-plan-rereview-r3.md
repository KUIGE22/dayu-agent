# O20 expanded strict 补救计划独立复审 R3

## 结论

**限定计划复审通过，open H/M/L = 0/0/0。** M-O20-EXP-PLAN-02 的缺缓存祖先取证分支已修复。M-O20-EXP-PLAN-01 与 L-O20-EXP-PLAN-03 保持已修复。R3 只消除原计划最后一项材料缺口，实际包准备、导入、实施和后续运行资格仍归各自 Root 门。旧报告维持原有历史状态。

## 原标题与最终状态

|原 finding|本轮最终标题与状态|
|---|---|
|M-O20-EXP-PLAN-01 · 递归 JSON alias 在 Python 3.11 普通导入时先读取未绑定自名|已修复 · 递归 JSON 类型别名使用 Python 3.11 字符串前向引用。沿 R2 独审及原 type 文书。|
|M-O20-EXP-PLAN-02 · 验证工具的 pin 没有覆盖其实际加载的代码|已修复 · 固定来源导入在活动缓存祖先缺席时使用同一已验目录取证。R2 其它导入 guard 沿用。|
|L-O20-EXP-PLAN-03 · 新内嵌体 MAP 和旧 KEEP 字段同时存在而未定义明确优先级|已修复 · 当前 occurrence 表是唯一改写输入。沿 R2 独审及原 map 文书。|

## M02 直接证据

R3 plan.md §2 与 inputs.json missing_ancestor_contract 都从实际 cache_from_source 的绝对路径及本次 prefix/tag/optimize 取得目标。起点为 Root 已固定、真实存在且安全的目录。沿每个单组件以相对 held FD 的 NOFOLLOW 观察，对存在目录再相对 NOFOLLOW 打开、立即登记拥有权并核对完整 named/held 身份、安全和 names。只有首个真实 ENOENT 才中止下行。最近已验祖先的真实 FD 留存，随首缺 basename/index、实际 errno 和直到 cache leaf 的完整未解析有序后缀入证。合成出来的路径须精确等于实际计算路径，剩余后缀里的目录没有被冒称已观察或持有。

R3 §3 规定紧邻普通导入时，沿同一批 held FD 与 named 链重验完整身份、安全、names，回到同祖先上的同一组件重复取实际 ENOENT。首缺目录若新出现，即使叶仍缺，仍按未知变化停止。原已验祖先替换、符号链接、中间非目录、权限或 IO 错也停止，保原首错和独立有序关闭。原受控协作窗口下还要复核真实路线，并将同一缺席证据用到导入后身份检查，保持普通加载的既有边界。规则不需要添加目录、伪造缺父 FD 或用后见祖先重绑。该修订与 Root 材料决定 27689f… 逐项一致。

R3 §1 的唯一优先级明确覆盖 R2 plan.md:35–42、type-decisions 的 first_h_import_order / actual_observation_fields 和引用同约束的 candidate_tool_and_P_boundary 中无条件持有缓存父目录的缺席形状。真实源文件父目录仍独立持有。已有缓存父的分支保持原要求。R2 的 PathFinder 和 normal spec 等值、实际活动缓存判断、预载与同 PID 重用限定、VT/P 当前入口、普通载入后事实及原 N5 唯一执行器等均继续生效。原物理 R2 map/type 的路径和整件 SHA-256 无更换。此有限规则可以进入后续实施计划，无需新增通用目录遍历工具、加载器或捕获器。

## 规划向量与范围

直接比对 R3 inputs 的 preserved_original10_exact 和原冻结 R2 type-decisions，原有十行逐字段相等。新增 IMPORT11–13 各覆盖一种已确定形状，分别为已有安全父且仅缺 leaf、默认 N5 形状缺少 __pycache__、允许的非默认 prefix 中更深的目录缺席并有多段后缀。原 IMPORT05 和 IMPORT08 的拒绝规则明确覆盖祖先的符号链接/I/O/权限及新目录出现或原状态漂移，拒绝在新祖先重绑。ID 去重且连续，合计 13 个具名规划向量。合成验证限未来 owned 路径，当前没有实际执行或收集计数。

保留 593 个目标、49 源、604/141 个实际诊断子集和 C1 exact8。R2 同一物理 map/type 已全读核值，既有映射和类型语义按原复审归属。历史 A457/E40/1643 保留，E51/final52 是后续实际目标数。没有为本缺席分支新增源码、放宽目录身份或扩展权限。

## 身份和发布链

|新件|实际 B|SHA-256|
|---|---:|---|
|plan.md|15,613|b76083b748da6d234021c3f951559783ca534b14c21287e7f6023a51eb5adf5b|
|inputs.json|16,055|6795bb15c1b8423c54ded76db6b7de5ce46cc1076f949733e4d828817fb770a6|
|fix.md|3,559|8104cbae63d26fe49d65ae401d85878c19de8dc0e2d8d9771277b1517ec70b33|

共核 11 个直接物理件，含 R3 三件、R2 五件、R2 独审 c605956f…、Root 材料决策 27689f… 和 GO 3a667fe972db13373887f7af1b1362235eb1f50f06f977951f1ad601046d81e5。两个同时独立 NOFOLLOW FD 读尽各件，独立核 bytes/SHA、fullstat9/flags、前后 named/held。R3 三件当前 0444/flags64，文书内的初始 empty/flags0、正文前 empty/64 以及一次 native rc0 与现盘文件的设备、inode、属主和 nlink 相符。文件封存事实根据冻结文书与现盘身份交叉核对，未直接读取其他 agent 的原工具转录、未重演出生。plan → inputs → fix 引用单向，R3 未生成另一个 map/type。

材料问题在有限 R3 复审范围内为无。Root 仍需实际封定种子、依赖和资源 manifest、目录与缓存真实观察、实施和工具命令。实际 strict/Ruff、逐新源 line 与 branch、完整数据审与 aggregate、B 和 Host/Clock/peer/G1/G2/G3 均依原后续门。此轮仅只读 stdlib JSON/文本/整数/元数据，未执行缓存路径解析、目标导入、编译、测试或现场调用，未改旧件、源码与 Git/index。

本件为唯一新增报告，自身 SHA 外报。以下为首次正文前实际空 FD 状态。

```json
{
  "before_ANYbody": {
    "ctime_ns": 1795387409644747570,
    "dev": 16777232,
    "flags": 64,
    "gid": 20,
    "ino": 106491696,
    "mode": 33152,
    "mtime_ns": 1795387409644640028,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "initial": {
    "ctime_ns": 1795387409644686528,
    "dev": 16777232,
    "flags": 0,
    "gid": 20,
    "ino": 106491696,
    "mode": 33152,
    "mtime_ns": 1795387409644640028,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_fchflags64_calls": 1,
  "native_fchflags64_rc": 0,
  "prior_durable_intent": false,
  "recorded_UTC": "2026-11-22T22:43:29.644760+00:00",
  "retrospective": true
}
```
