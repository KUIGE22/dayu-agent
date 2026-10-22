# 剩余 S4a 一体化计划：独立初审 A

审查时间：2026-10-22T16:13:39+0800（本机 `date` 实取）。审查者非作者；已读 planreview skill。按本次显式授权使用指定文件名，覆盖 skill 的默认 timestamp 文件名要求。没有读取另一条初审报告，没有实施或自采纳权限。

**结论：PASS / pass。open H/M/L = 0/0/0。没有 material findings。** 这是对冻结的一体化局部计划及 G1/G2/G3 候选规则的计划审查；不接受尚未写出的代码、不证明真实 SDK/FS 提交发生，也不关闭 S4b/S4c/S5 或业务闭环。

## reviewed target、身份和边界

- review freeze：`docs/reviews/fins-native-file-history-S4a-remaining-completion-plan-review-freeze-20261022-v1.json`，7211 B，SHA256 `614f5197c149374b6acf2e6dc6f8d5a566f14b5d6cd238555607fd89a7e3d9f1`。
- target：`docs/reviews/fins-native-file-history-S4a-remaining-completion-plan-DRAFT-20261022-v2.md`，44901 B，SHA256 `dcdf2134c10eed8ef37a16f84cd91aaa6844b77c15a110ff7020f0556971144d`；已完整读第 1–201 行。
- Root 候选裁定：`docs/reviews/fins-native-file-history-S4a-remaining-completion-root-decisions-DRAFT-20261022-v1.md` 第 1–23 行，4297 B / `aa5def39427f16fc9e2e2ca6f79c3eef3a0a56b7f67772e7fee06ba6892cb66e`。按候选规范审其内容，没有因标题或状态标签推断已接受。
- 范围：record publish+advance、metadata file/tree owner、delete/prepared/after+assignments、bounded local recovery、MC/CP/DONE 窄 CAS；保留已接受 CAS/oracle/read-budget 行为。
- 当前 code baseline 是 freeze 指定的 accepted-read-budget-subset-v1 稳定副本：journal 172037 B / `aa3145377940a19a602c74b8a73fafdb6bdb2f6f31e3101fab15905447e4caa9`。checkpoint 声明 879 tests（022/077）、整个 journal combined coverage 87.19280027691242%、excluded=0、exact2 静态全 0；本次没有重跑，不能把 checkpoint 数字写成本次执行结果。
- plan 第 3、9、11、61、197 行的旧 soleauthor / 151484 B 时态，依本次 freeze 的 chronology clarification 处理。未来 coder 必须 fresh-freeze 实际已接受的 879 基底；旧 681 候选不能用作 handoff。该澄清没有改动计划算法，故不是一个待修的算法 finding。

首次核验 50 条 pin 记录全部一致；其中包含重复路径的逐条核验及两条 stable budget snapshot pin。author 的 22 个 exact spans 全部从各自实际源文件重新切片并逐字节核对 raw、长度与 SHA。源跨度证据和前后 pin 清单保存在本审查 owned 目录。未读可变 isolated code，没有读凭据/config、HEAD/index，也没有执行测试、SDK、网络、FS cleanup 或 commit。

## 实际读源和坐标

下面 `SOURCE` 为 `/Users/wsk/workspace/dayu-agent`；`STABLE` 为本工作区 `workspace/tmp/s4a-resume-20261022/accepted-read-budget-subset-v1`。完整绝对路径及 22 跨度 SHA 另见 `source-spans-verified.json`。

| 实际源 | 已读坐标及用途 |
|---|---|
| 冻结 parent v8，`workspace/tmp/s4a-codegen-strong-20261021/docs/reviews/fins-native-file-history-S4a-plan-v8-20261021.md` | 全文 1–65；原 API、严格 CAS、publication 配对、三个 manifest、所有历史出现与恢复/验收约束 |
| SOURCE `docs/reviews/fins-native-file-history-plan-v3.md` | 24–107、139–169、217–233、255–326；record/policy owner、FS 方向、终态、S4a/S4b 边界 |
| SOURCE `dayu/fins/domain/file_history.py` | 987–1110、1135–1160、1258–1442；intent/result 绑定、delete、assignment、operation 原状态约束 |
| SOURCE `dayu/fins/domain/file_metadata.py` | 49–83、108–155、157–293；真实 ref encoder、严格 JSON/Unicode/重复键、source/processed/rejected 投影 |
| SOURCE `dayu/fins/storage/native_history_records.py` | 92–407、487–554；真实方法签名、P1 owner、create-once、existing 分支目录耐久、readback |
| SOURCE `dayu/fins/storage/_fs_storage_infra.py` | 68–85、264–272、358–424、773–814、967–1008、1010–1108、1799–1805、1923–1951、1990–2052、2055–2099、2513–2527；固定三根、BatchToken 生成、journal、普通 remote owner 与危险 generic 恢复分支 |
| SOURCE `dayu/fins/domain/document_models.py`；`storage/fs_batching_repository.py` | 133–158；1–63；token 是数据、wrapper 调同 core，不具有 native 物理证明 |
| STABLE `dayu/fins/storage/native_history_journal.py` | 938–1007、1360–1525、1848–1954、2148–2330、2475–2591、3410–3520、3675–3754、3884–4352；实际 codec/CAS/oracle/read-budget 和 body owner 事实 |
| 本工作区 budget contract v3 | 全文 1–136；双重重放、B2/B3、同对象 token、失败/poison/旧 oracle 不可削弱 |
| SOURCE `AGENTS.md` | 全文 1–109；类型、storage 分层及验证要求；本次授权明确 docs-only |

## assumptions tested 与具体反例

### 1. G1 时间分层没有偷删首次证明

尝试反例：A 的 after 中有保留旧 ref，仅存在于 raw metadata；A 已 DONE 且 candidate 被清理，B 后来更改或删除同 ticker current。此时若恢复再枚举 A 的全部旧出现，只能借 B current 或虚造旧 raw。

直接依据：v3:165 仅持久 manifest 的 L/H，不存 raw；v3:223、230–231 明确允许清 candidate 且终态不判 current。计划:89、93、97–103 要求首次 prepared/after 检查每个非空出现（包括被替换/删除的旧 ref），166–168 仅在终态核持久可枚举 targets/assignments/delete prior/attempt refs。171 又区分已冻 after 的 mixed staging，禁止重新要求已被合法替换的 prepared raw。

结论：该反例被状态分层处理；首次全出现证明没有变成终态无来源重建。终态集合能够从既有 wire 枚举，既不读取 B current，也不新增 archive/receipt。缺 record/policy 仍不能因终态忽略。这与 parent v8:45、51–53 及 v3 的可清理性相容。

### 2. record 提升没有把结构自洽当物理成功

尝试反例：伪 COPIED+孤立 COMPLETE、READ_VERIFIED 缺/多 COMPLETE、S1 record 已存在但目录 fsync 失败、发布成功后截止到期或 journal 替换失败。

直接依据：STABLE:938–1004 的双向配对真实存在；domain:1094–1108、1375–1384 绑定 candidate 与 intent/P1；S1:157–200 要求 owner 原 P1，355–402 existing/create 两路仍有耐久门。计划:65–71 要求两次 UTC deadline、真实 P1 policy+record create-once 与完整 readback，第二截止失败保留 record 和 READ_VERIFIED，只有该 target 改 RECORD_DURABLE。T3/T8 覆盖 record 先耐久、journal 响应未知、fresh 重入。

结论：没有发现可由公开 CAS 写物理成功或由旧 COMPLETE 重造 candidate 的计划漏洞。S4b 单次原 bytes/token 回调仍是实际 READ_VERIFIED 的前提。

### 3. 三树和 delete/assignment 差异保持独立来源

尝试反例：目标正确但树里另一个旧 ref 错 doc/URI；删除整 document 遗漏其中一文件；把 before 与 prepared 强制相同而排除合法业务变化；利用 after 的语义相同字节不同绕过确定性来源。

直接依据：STABLE:2227–2327 每个非空出现都真实 S1 lookup，canonical URI 与可选可见字段均核；query 命中不提前退出。计划:89–103 扩展无 query 的全树证明，固定 before/staging/candidate 三根不互相回退；delete 需 before inventory/prior 精确匹配，整 document 枚举完整；before→prepared 允许业务变化，prepared→after 只允许目标 ref token。target 一一 assignment 从 final_key 和 kind 导出，after+assignments 一次 CAS。

结论：没有发现漏项/错位可接受路径；未知 regular 文件仍完整计入，strict codec 只用于实际四布局，processed 不造不存在的 URI/L/H/MIME。原 oracle 的查询行为和预算依赖继续保留。

### 4. G2 确定性字节规范足够支撑实现

尝试反例：字符串里伪 `native_history`、转义 key、UTF8 多字节、surrogate pair、负零和指数数值、深嵌套业务值、一个文件多目标替换长度一增一减、重复/重叠 span、canonical dump 整文件造成未知字段词法变化。

直接依据：strict codec 实际 file_metadata:157–225 拒重复键/非法常量/非法 UTF8/trailing，49–83、228–275 补合法 Unicode/布局；108–126 是真实三字符串 ref encoder。计划:109–114 先同 raw strict decode，显式迭代结构栈、解码 key/数组 ordinal、byte offsets、完整值 token、原 offset 单次拼接；不对数值二次转 float，不给 metadata 增加 journal depth10；replacement 仅调用真实 encoder 后规范编码三键，所有 token 外原 bytes 保持。113 先扣全部旧 span 再累计 replacement，避免最终合法结果被临时峰值误拒。无 span 原样返回；输出再 strict decode/位置/record/cap 与 candidate 完整 bytes 对比。183 列出上述正反例。

结论：新增解析工作复杂但有现实边界：固定少量结构路径、有界单文件、无新公共 parser/schema、没有把词法兼容问题甩给 coder 另定。不能以已存在 codec 代替 scanner 的实际测试；计划:116/183 已明确该门。未发现必须扩生产 allowlist 或退回 semantic-only 的证据。

### 5. G3 三根闭合、durability 和 MC 信任边界

尝试反例：只删已知 body 但留未知后代；空残留根；备份残留；父 symlink 或 ENOTDIR 被吞成不存在；stat 后祖先消失；cleanup 成功但 DONE 响应未知；普通 batch 复用 id；拿伪 BatchToken 或 JSON backup_dir 当物理完成依据。

实际 FS:773–798 明确派生 repo_batches/id、其 ticker 子树和 repo_backups/ticker.bak.id；1937–1951 只是写数据 journal；document_models:133–157 没有 native token 检查。generic recovery:2007–2023 会推 ticker/读 backup path，不能复用于本门；391 的 ignore_errors 清理也不能证明 absence。

计划:126–140 选三个完整根而非文件白名单；根存在即阻 DONE，不遍历未知用户内容、不执行删除、不使用 transaction 内容当成功。逐级 nofollow/UID/类型/父名字与 inode 绑定，仅直接 ENOENT 合法；缺可选共享父需锚定最近存在的 `.dayu`，缺必须 native journal 链是 NOT_FOUND。观察删除后 fsync 承载名字的目录，重核三叶/祖先/expected、全 close 后窄 CAS。MC→CP 只记正常残留，MC/CP→DONE 要全部 absence。136 明确真实外层 guard 持续到 CAS fsync/close/return，局部 RLock 不冒充跨进程原子性。

结论：三根对当前冻结 owner 构造的本地临时树是闭合的。实际 native MC producer 尚不存在，计划:130、142、195 正确把同 core/token/ticker/派生路径、不复用、generic 排除和持续 guard 列为 S4b 未完成前提。它们没有变成 caller flag 或任意 Path。不能因这些 future runtime 前提尚未实施而要求本 S4a 顺便接完整 FS swap；也不能把 synthetic MC 的本地 CAS 测试称真实提交证据。

## 五个专项 lens

- **Architecture boundary**：固定 storage owner 产生路径，纯 helper 不接受 arbitrary Path，SDK/实际 guard/FS swap 留 S4b；没有向上层泄露 durable flag/DTO，没有反向依赖。record store 复用真实 P1 owner。
- **Best practice**：expected 全字节 CAS、同次 raw 投影、全树二遍稳定检查、create-once、fsync/close、BP2 控制异常身份和 poison 均有实际旧源码锚点；RLock/guard 能力边界清楚。
- **Optimal solution**：在不加 wire/旧 raw archive 的约束下，G1 按时间分层比从 current 重建可靠；G2 完整值 token 拼接能精确保真；G3 完整根 absence 比按已知文件猜 cleanup 完成更直接。没有发现更简单且同时满足父要求的替代方案被遗漏。
- **Overengineering**：G2 自带扫描器有实现成本，但精确字节保真需求使其必要；局限 typed private 单文件变换，不扩大成通用 JSON 框架。G3 不新造 receipt/registry/任意 FS parser。
- **Overcoupling**：一体化 unit 覆盖剩余同层的持久状态闭环；计划:175 给出内部顺序，不强绑 SDK/runtime 或业务闭环。允许共享低层 fd/投影，不改旧查询 API 语义。没有观察到必须把 future runtime 并入本单元才能验证的反向耦合。

## Findings

无 material findings；没有 accepted-candidate、needs-evidence 或 defer-candidate finding。未发现真实反例能够穿过冻结计划所有门，因此不以实现复杂度、尚未实现的 S4b 或旧时态制造 blocker。

## Open questions、residual risks 和后继跟踪

没有阻塞本计划的 open question。以下仍是明确未完成的责任，不能用本报告或局部 CPU fixture 关闭：

1. **实现精确性**：G2 词法/多 span/边界、metadata temp/alias 的成功与故障分类、全资源关闭、三树读稳定性都需未来代码和真实本地故障窗口证明；按计划 T4/T6b/T8 及 A/B/Root code review 跟踪。已接受 body owner 的 temp 成功 unlink/二次 fsync 与故障保留机制是实际可用参考，不能为排除临时文件而忽略未知 metadata 文件。
2. **S4b runtime 前提**：真实 continuous guard、same-core token/id 不复用、native 与普通 remote_ops/generic cleanup 分离、MC 只能来自完整 FS 证据、额外临时路径需重新冻结。按 7.1/10 后继 S4b handoff 跟踪；当前源码本身未证明这些条件已成立。
3. **read-budget 完整后继**：B3 当前拒 RESERVED/FAILED 的局部策略不能吞掉退出/fence 证明后新 ordinal 的父义务；publication 原 bytes/token 单次 COMPLETE+READ_VERIFIED、typed FAILED、普通显式历史 GET 仍属 S4b。STABLE:2475–2591、4113–4352 是实际新增预算基底；保留全部旧 879 tests。
4. **验收门**：未来 fresh final disk、精确两路径静态、022/077 全模块旧 879+新增、整个 journal statement+branch 合计≥80%、excluded=0、原始输出与 pins、独立 A/B/Root open H/M/L=0/0/0，均尚待新代码实现后执行。本次没有实现、测试结果或 runtime 结论。

## Final plan review conclusion

**PASS；open H/M/L = 0/0/0。** 上述 residual risks 均已有明确责任与验证目的，不构成本局部计划的未收敛设计缺口。是否接受新规范与发 fresh implementation freeze 仍由 Root 裁定；本审查只交付这份独立报告与 owned 证据，并停笔。
