# 剩余 S4a 一体化 completion plan v2：独立初审 B

- 审查时间：2026-10-22T16:13:53+0800（本机时钟）。
- 结论：**PASS（仅计划初审）**；open H/M/L = **0/0/0**。这不是计划采纳、代码授权、full S4a、S4b 接线或业务闭环验收。
- 目标：`/Users/wsk/Documents/ChatGPT/投资agent/docs/reviews/fins-native-file-history-S4a-remaining-completion-plan-DRAFT-20261022-v2.md`，44901 bytes，SHA256 `dcdf2134c10eed8ef37a16f84cd91aaa6844b77c15a110ff7020f0556971144d`。Root 候选裁定为同一待审规范的一部分；未读 A 或其他 review 的结论。
- 冻结：`/Users/wsk/Documents/ChatGPT/投资agent/docs/reviews/fins-native-file-history-S4a-remaining-completion-plan-review-freeze-20261022-v1.json`，7211 bytes，SHA256 `614f5197c149374b6acf2e6dc6f8d5a566f14b5d6cd238555607fd89a7e3d9f1`。先核冻结，再核其 11 个直接对象及 author input manifest 的 37 条 pin（33 个唯一文件），再核 source-spans.json 的 22 个原文 span 与原文件字节一致；无 drift。没有运行产品测试或读取可变 isolated code。

## 范围与假设检验

本次按一个完整剩余 S4a work unit 评审，而非逐 helper 计划。审查了 record publish/advance、metadata candidate 文件与树、delete/prepared/after/assignments、按状态恢复以及 MC/CP/DONE 窄 CAS；父 v8 的已有 codec/body/预算契约和 S4b/S4c/S5 后继边界同时对照。父要求见 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/s4a-codegen-strong-20261021/docs/reviews/fins-native-file-history-S4a-plan-v8-20261021.md:39-65`；原设计的三树与恢复边界见 `/Users/wsk/workspace/dayu-agent/docs/reviews/fins-native-file-history-plan-v3.md:165-169`、`:217-233`。

1. **G1 时间分层及来源闭包。** 计划在首次 prepared/after 冻结时核所有 before/prepared/after 非空 ref 的每次位置，并在终态只复核 journal 能枚举的 candidate、assignment、delete prior 与 read attempt，不声称从已清理 raw 重建旧位置（目标计划 :87-103、:150-171）。原设计明确允许 candidate 清理，终态不比后来 current（v3 :223、:227-233）。`NativeHistoryOperationV1` 持久字段只有 manifest 的 path/L/H 与上述引用集合，没有旧 metadata raw（`/Users/wsk/workspace/dayu-agent/dayu/fins/domain/file_history.py:1293-1312`）；故终态不能证明未持久化的旧出现，但计划明说了这个限制，没有把历史读验伪装成重新运行首次三树 oracle。
2. **G2 精确值 token 规则。** 这是新增待审规范，未伪称父 v8/v3 已提供。`encode_native_file_reference` 的精确三键定义在 `/Users/wsk/workspace/dayu-agent/dayu/fins/domain/file_metadata.py:108-126`；strict codec 的 duplicate-key、finite-number、UTF-8 和 schema 验证在同文件 :157-291。计划 :105-116 用同一 raw 的结构路径和 byte offsets 定位已有 slot，按原 offsets 一次拼接，仅替换值 token，并在输出 strict decode、全位置 readback、candidate 原字节比较。它明确覆盖 JSON 字符串转义、escaped key、surrogate pair、四种空白、数值词法、深嵌套和多 span；不另设比 codec 更窄的深度或词法门。容量以原 L 减所有 removed spans 后再加 replacement 长度计算，避免因中间增长拒绝最终合法输出。T6b (:183) 给出对应正反例；这是一项需要实测的独立算法，不可用语义相等或现有 codec 存在来替代证明。
3. **G3 固定根与持久 MC 前提。** 实际 FS 根定义及 token 构造见 `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_storage_infra.py:68-75`、`:264-272`、`:773-801`、`:1937-1951`。三根 `operations/<op>`、`.dayu/repo_batches/<op>`、`.dayu/repo_backups/<ticker>.bak.<op>` 与这些固定构造相符；`transaction.json` 包在第二根。计划 :122-142 把三根的完整 absence（包括空根与未知后代）作为 MC/CP→DONE 的必要门，不用 caller 布尔或 journal 中的任意路径，不做 S4a FS 删除，也不访问后续 current。它要求逐级 nofollow 祖先、缺父分类、fsync 缺失名字的父目录、二遍身份/absence 检查、成功 close、最终 journal CAS，以及同一外层真实 guard 连续持有。现有 `begin_batch` 使用独立 uuid4 token，`BatchToken` 类型本身不证 native operation 绑定（infra :773-799；`/Users/wsk/workspace/dayu-agent/dayu/fins/domain/document_models.py:133-158`）；计划 :130、:195 明确把同 token、非复用和真实 MC producer/guard 作为尚未实现的 S4b 前提。generic 恢复的 JSON backup path 推断和 orphan backup 行为在 infra :1990-2099，计划 :128、:140、:199 正确隔离，不能当 native DONE 证据。
4. **record 与状态机。** S1 的真实 publish/read 接口在 `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/native_history_records.py:108-267`，create-once 的 existing 分支仍做目录 fsync（同文件 :355-407）。计划 :63-71 在 S1 前/后双 deadline、完整 COMPLETE 配对、原 P1 owner、exact readback、journal 最终 CAS；先 record 后 journal 失败的 fresh 分流也明确。普通 CAS 不接受物理成功或 OPEN→MC；当前 `_cas_action` 只准 stage/marker/stop（`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/s4a-resume-20261022/accepted-read-budget-subset-v1/dayu/fins/storage/native_history_journal.py:1870-1951`），计划 :53-55、:120 保留这条边。MC/CP/DONE 是已提交事实上的局部窄边，不能由 synthetic MC 推断物理 swap。
5. **实现与验收门。** 文件/树 owner、空树实根、未知文件、读取同 raw 后二遍签名、资源出生与 close 优先级在计划 :73-83、:144-148 有明确责任；恢复矩阵 :150-171 避免查后续 B current；故障与容量反例在 :173-187。计划 :187 要求 whole journal statement+branch 合计至少 80%、excluded 0、umask 022/077、精确两 Python 路径静态检查和完整测试，A/B/Root open H/M/L 均为 0/0/0。当前 review freeze 已将预算 accepted 879 作为后来基底：未来 coder 必须 fresh freeze `172037B/aa314537...` journal 与 `301927B/f63a6baf...` tests，保留 879 项；计划作者写作时的 151484B 基底是旧时间点，不应被当作当前代码 pin（review freeze 的 `chronology_clarification`）。

## 五项审查镜头与 findings

- 架构边界：S4a 只实施本地 journal/S1/metadata 验真与窄 CAS，真实 S2/FS producer 和跨进程 guard 归 S4b，普通 generic recovery 排除 native id 归后继接线；没有把 Path、可伪造证明位或新 wire 推到 public API（目标计划 :30-49、:193-199）。
- 最佳实践：create-once、readback、明确未知结果、可观察故障窗和全模块覆盖门与当前项目证据一致（目标计划 :63-83、:173-187）。
- 最优方案：G1 不增加无来源 archive；G2 用值 span 保留外侧原字节；G3 用固定根 absence 处理已提交终态，均直接满足已冻结约束而没有为 S4b 引入新公共协议。
- 过度设计：G2 scanner 有实施成本，但原字节不变及合法 strict JSON 全词法覆盖使它是当前规范的必要复杂度；测试须证明，而不能降成整个 metadata 重序列化。
- 过度耦合：S4a helper 不接受任意 caller Path/cleanup_ok；S4b producer 必须复用同一确定性 patch 规则和真实 token/guard，这些跨层前提被显式保留，未冒充当前已实现能力。

**未发现有直接证据支持的 material finding。** 本报告不以一般性并发/JSON/FS 风险制造 blocker；未读取 A 或其他 review 的意见。open H/M/L = **0/0/0**。

## Open questions 与 residual risks

本地计划没有待裁决 open question。以下是后续实现验收条件，而非本次 local plan finding：

- S4a coder 必须在当前 accepted 879 基底 fresh freeze 后，实际实现并证明 G2 全词法、多 span、byte cap 与精确 candidate bytes；若双文件边界内做不到，按计划 :175 重新冻结与评审，不临时退回 semantic-only。
- S4b/S4c 仍须证明真实 native MC 只由受 guard 的 FS 成功入口产生、`operation_id==BatchToken.token_id` 且 nonreuse、guard 持续到 terminal journal 耐久，以及 generic recovery 对 native id 的排除。现有 uuid4、synthetic MC 和三根 absence 只证明局部逻辑，不能证明真实物理提交。追踪位置：父 v8 S4b/S4c 后继，目标计划 :130、:195-199。
- 879 项旧测试及新增测试、完整覆盖率、静态检查和独立 code review 是未来实现门；本次 docs 初审未运行它们，也不宣称全 source closure 或业务闭环。

**最终结论：PASS，open H/M/L = 0/0/0；仅供 Root 汇总裁决。**
