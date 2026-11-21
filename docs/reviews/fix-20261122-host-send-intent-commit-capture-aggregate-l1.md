# 首 SEND_INTENT 提交采集｜聚合 L1 勘误

## Gate 与原件保护

当前为聚合审查 accepted finding 的文档修复，不是新的实现或资格验收。工作树 `O16-Host-Send-Intent-Commit-Capture-worktree-20261122`，分支 `codex/o16-host-send-intent-commit-capture-20261122`，HEAD `0c703d534af2f8e048dcaab9ad4736132a5fd37a`。来源为 `deepreview-20261122-host-send-intent-commit-capture-064801.md`，SHA-256 `18d373524ad19adacbcae3e7adcdb71386e6d040f526d59ea1fcccdcf1dd02a5`，聚合开放 H/M/L 0/0/1。总控已接受 L1，授权仅新增本件及外置追加勘误。

## L1-已修复-[低]-历史失败对象改正为静态普通文件叶

这是修复者的状态自报，等待原聚合审查者独立 re-review。本件提供 `L1 未修复 → 已修复（待独立确认）` 的映射，不编辑原聚合报告的历史标题，不宣称 gate 通过。M1 的已修复关闭状态不变。

先前记录把 `static_activation_registry.py:610` 误记为相对目录复核，并据此将现场范围缩为目录及六字段。该解释有误。以相同冻结源码直接核对：

1. 第 499–503 行在 `directory=False` 分支要求初始对象为单链接普通文件；第 602 行以 `directory=False, pin_generation=True` 打开十个静态叶之一。
2. 第 603 行将该 entry 放入 `leaf_entries`。第 609–610 行复核的正是这个集合。相对目录的循环位于第 611–612 行，不能用它解释原栈的第 610 行。
3. 第 468 行取得 `after = os.fstat(entry.fd)`；第 471 行取得同一原父 FD 下、无跟随的 `named = os.stat(...)`；第 472–475 行分别将 `entry.observed` 与这两份状态比较并在失配时拒绝。
4. 第 431、446–454 行决定普通文件叶的完整九字段：`st_dev`、`st_ino`、`st_uid`、`st_gid`、`st_mode`、`st_nlink`、`st_size`、`st_mtime_ns`、`st_ctime_ns`。不应遗漏普通文件分支的链接数、大小或修改时间。

因此，两次失败已能定位到**初始按单链接普通文件打开的十个静态叶中的未知一项的身份复验**。这不表示已知道具体叶名，也不表示失败当时 FD 或按名对象仍保持初始类型。哪一组比较失败、九字段中的哪一项变化、是否有替换以及具体原因均未知。两次异常也可能涉及不同叶、不同字段或不同原因。

## 被本件明确替代的错误解释

以下原件保持字节及历史状态不变。本件仅替代所列对象类别、字段范围和复发交接解释，不更改其中原始计数、运行阶段或摘要。

| 冻结原件及位置 | 原件 SHA-256 | 应采用的解释 |
| --- | --- | --- |
| `docs/reviews/implementation-20261122-host-send-intent-commit-capture.md:38` | `5c327bd4720ba2b6b9dfdb69c0c0df8b3bb10e6bd32d9da1da45f4cfe3c2872e` | 第 610 行为静态普通文件叶复验，不是相对目录；首轮缺少该叶当时的三份 stat，事后状态不能还原现场。 |
| `docs/reviews/code-review-20261122-062546.md:21` | `c587f8522e6fd38e08d4de73c5bea62c0f64f53c69cd3094dbd46c9b8236ed74` | `relative_entries` 与“对应目录”的指称改为未知静态叶；应区分 observed、FD-after、named-after 三份原始状态。 |
| `docs/reviews/fix-20261122-host-send-intent-commit-capture-m1.md:57` | `7ec361b8d3fb290f34516967299e518c4182ccd0cd2ecddf5b36f2f2052c595b` | 原异常是静态叶身份复验；M1 SQLite 修复没有提供该历史异常的根因证据。 |
| `docs/reviews/code-rereview-20261122-064357.md:19`、`:23` | `7e271b234f7b16054cc2632afeefc642c9614182f72984969b60e85baaa71e9f` | “静态目录”“具体目录”“间歇目录变动”的解释由未知静态叶及全九字段替代；不能据通过结果断言发生过何种目录或文件变动。 |
| 外置 `qa/static-stat-diagnosis/diagnosis.md` 的“代码路径观察”“下一步与边界”及题名中的目录指称 | `8d5aa00626254837474618bf8a6cc215408c309bab1984c0ec0c87fe3891473d` | 保留一般目录/文件校验说明，但其对原第 610 行及复发对象的解释应使用本件静态叶范围；未复现的结果仍不能还原旧现场。 |

外置诊断相对于 QA 根 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-send-intent-commit-capture-native.078xl65o`。新增 `qa/static-stat-diagnosis/erratum-static-leaf-20261122.md` 作为原 `diagnosis.md` 的追加入口，原诊断与原 observer 文件不覆盖、不编辑。

## 原始失败证据的准确范围

| QA 原件 | 完整 SHA-256 | 已证实的阶段与调用点 |
| --- | --- | --- |
| `darwin-final.xml` | `dd340784de4ded19cfb9024c59650b3427b91bde7182dc442d24865ac1ded86a` | 504/505；目标测试第 376 行初次 measure，尚未执行该节点的后续故意下游写入；`registry:610 → :475`。 |
| `darwin-exact-final-rerun.xml` | `27099b725a75804ca78fc0458abcf6beadfc76e888127a203c81eb4a74517e76` | 504/505；目标测试第 384 行在某次下游文件创建之后复测；`registry:610 → :475`。XML 未给出是哪次循环或哪一个静态叶。 |

两份原 XML 都缺少失败叶名、原 `entry.observed`、当时的 `after`、`named` 及其字段差异。原目录或文件的事后 stat、后续测试通过、同一代码摘要或同一拒绝行均不能补出这些缺失值，也不能证明两次异常同因、证明 M1 修复了它们，或归因于操作系统、后台进程、测试顺序。修后两组完整 517/517、最低 Linux 20/20、两安装根各 3/3 的既有结果保留其原验证范围，本次不重跑，不把它们提升为历史根因结论。

## 本次验证与复发取证

本次仅只读验证既有文件、Git 对象和 AST，没有加载或执行诊断插件，没有产品/数据库/网络测试。

- 当前工作树、accepted HEAD、外置旧 candidate snapshot 和 baseline snapshot 的 `static_activation_registry.py` 均为 SHA-256 `aded033f198761cc81703898becfd607102db0fd31847960679274a313bce323`。直接源码及 AST 均确认第 602 行的两个标志、第 609 行 `leaf_entries` 循环和第 611 行 `reversed(relative_entries)` 循环。
- 原目标测试第 376/384 行与两 XML 的失败栈已逐项读回，未将第二次描述成初测。
- 外置 `qa/static-stat-diagnosis/pytest_static_failure_snapshot.py` SHA-256 `510a555173d3bbfa851989c4e79be27bd4c429355c819e9bce0dd3d8e7408919` 的 AST 确认 `_FIELDS` 为上述九字段。`pytest_exception_interact` 无目录类型过滤，既有失败分支读取 entry 名、pin_generation、`original_observed`、`original_fd_after`、`original_named_after`，并分别记录 observed→FD、observed→name 差异。因此本项文字勘误无需改变插件或重跑资格实验。
- 该插件在异常栈展开后取得的 FD 路径只能作为提示；原 FD 可能已关闭或 FD 号已复用，不能把它当作原路径或原身份的主证据。原 traceback 中保留的三份 stat、entry 和调用阶段优先。

总控与 static registry QA 继续持有未归因历史异常的风险事项。若目标再次失败，停止当次资格验收，保全原失败栈、初测/下游写后复测的阶段与循环位置、原叶名及其原父项关联、上述三份原始 stat 和全部九字段差异；不得以重跑至通过替代诊断，也不得缩回只查目录六字段。随后由该所有者基于现场证据决定下一步。

## 边界与冻结状态

仅新增本件和外置追加勘误。产品、测试、README、schema、静态身份守卫、旧冻结报告及所有原始诊断证据均保持不变；失配继续拒绝，没有增加 operation、权限或准入。P0 仍为 NOT_ACTIVATED，原已编译 11 读/缺 33 项不变。真实 Host/relay、PG 四写及 unknown COMMIT、首 C1/Q32 和完整投资闭环继续归原业务所有者，本件不授予后继操作资格。

交付后停止写入，等待原聚合审查者确认 L1 状态；没有 commit、push 或聚合通过裁决。
