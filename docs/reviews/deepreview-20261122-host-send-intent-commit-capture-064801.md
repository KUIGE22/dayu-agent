# Host 首 SEND_INTENT 提交事实采集工作单元聚合审查

## Findings

### L1-未修复-[低]-历史失败记录把已证实的普通文件叶复核误记为相对目录复核

- **入口与输入** 两次旧候选的完整回归均在 `test_installed_registry_ignores_downstream_bytes_and_detects_static_change` 失败。原 XML 指向初测第 376 行及创建下游文件后复测第 384 行，两者调用方均在 `static_activation_registry.py:610`，均从该文件第 475 行抛出。
- **文件与实际分支** 已验相同 SHA-256 `aded033f198761cc81703898becfd607102db0fd31847960679274a313bce323` 的工作树、Git 对象与旧候选冻结源。第 602–604 行以 `directory=False, pin_generation=True` 打开每个静态叶并加入 `leaf_entries`；第 499–503 行要求初始对象为单链接普通文件。第 609–610 行复核该叶集合。相对目录复核在第 611–612 行。第 468–475 行比较随 entry 保留的初测 stat 与当时的 FD、按名 stat。第 446–454 行的普通文件分支涉及 dev、ino、uid、gid、mode、nlink、size、mtime_ns、ctime_ns。
- **预期与实际记录** 实施记录第 38 行、原审第 21 行、修复记录第 57 行、复审第 19、23 行以及外置 `qa/static-stat-diagnosis/diagnosis.md` 将原调用点描述或延伸解释为目录。旧 XML 足以确定被复核的对象类别，仍缺叶名、哪组比较失败、当时的三份 stat、变化字段及根因。
- **影响** 审计和复发交接可能缩小到目录的六字段，遗漏普通文件 nlink、size、mtime_ns。两次 504/505 与修后两组 517/517 的计数真实。未发现该错误影响产品读回或当时拒绝的行为。修后 failure-only 插件已覆盖普通文件，`pytest_static_failure_snapshot.py` 第 16、75–85 行无目录过滤，保存叶名、pin_generation、observed、fd-after、named-after 及九字段差异，收尾后的 FD 路径只能作提示。
- **裁决与验证** 低，修复风险低。由总控及 static registry QA 保留全部已冻结原件并新增可追溯勘误，列明上述文档、两份原 XML 哈希及冻结源调用点，交接范围改为十个静态普通文件叶中的未知一项和全九字段。再次复现即停止当次资格验收，保全失败栈、测试阶段、三组现场 stat 及叶名。此前两个异常可能涉及不同叶、字段或原因。对新增勘误作独立复核即可结案，现有产品、测试、诊断插件及原始证据无需因这项文字更正重跑。

**聚合开放 H/M/L 为 0/0/1，等待勘误与独立复核。产品行为未发现新增实质性问题。** 单片复审关闭的中项 M1 保持 closed-fixed。

## Open Questions

两份旧 XML 无现场 stat。单独 static 模块在旧候选与基线分别 35/35，旧候选带 trace 完整回归 505/505；这些观测无法确定原叶、字段或同因性。修后普通 coverage 含同一静态模块的 35 项，另有 profile 完整回归。维持 QA 风险单独归属有依据，须按 L1 修正其对象和取证范围。

## Scope

- Current Changes Mode，单人独立聚合审查，无分派。工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Send-Intent-Commit-Capture-worktree-20261122`，分支 `codex/o16-host-send-intent-commit-capture-20261122`。
- 指定单元父提交兼 merge-base `482956a47c9ff94bcacf1531fcc95c9c26398c02`，树 `accb9364c24b96c4b9884dc84347b88662100899`。目标 `0c703d534af2f8e048dcaab9ad4736132a5fd37a`，树 `868709844b99ea151dbe4754aeae9080dbe3e0bc`。入场工作树干净。采用该父提交使范围覆盖本单元全部三个已接受提交及十一项文件变动。已检查根 AGENTS、全差异、相关原 owner、配套八份计划/审查/实施材料及测试手册。产出为本报告。
- 计划/原审 SHA-256 分别为 `f8546bdf77576073c3603993430e77aba6056c65f37a14ce2db0192ccfbb8373` / `65c2f371140580d3e2458b66ea953b3fa8e1f3f4c5388dce42993fde4dd66f45`，接受于 0a7d19f。主键修订/原审分别为 `f6bf5460156508cbdb19aa1f8de6cde5b98e9bf20f88d035dcdb05f024dfd789` / `c3192cd6e750c9ca6d613bec9e96429ffc06e60137f8d9433e3f38d106bd470b`，接受于 4b6a734。
- H 为 `dayu/packaging/host_store_v3/runtime_broker_handlers.py`，SHA-256 `fd602c3113c53d3bee326647c9e8d5978cd52a926f5cc90567de4974f78514d7`。新测试 `811cb76d8d00fa65864e674a35680bd8ffe693d80e239b2755e54c4777175dc6`，测试手册 `dd030cd993622b95f7cf5ca30d2937d9c0e332adcc72af691c3c549017041959`。原实施/原审/修复/复审哈希前缀依次为 5c327bd4、c587f852、7ec361b8、7e271b23。双独立 no-follow 只读 FD 与最后按名 stat 复核 preflight 五件源、九十项资产的固定字段与 SHA-256，全部匹配。聚合 `git diff --check` 通过。

## 执行链核对

1. 原 RW 文件 owner 验登记连接、写事务、catalog 与 W19，H:8350–8388 读取永久 fence 的设备/inode 并重核。新私有入口 H:8652 在规范请求、单个原 history owner、实际 scope 对齐后取证。当前产品代码内两个入口仅有私有定义。它们保留本地 origin、精确请求与同一现物的关系，实际服务恢复仍需要可信的 origin 持有者。
2. H:7683 起将物理 SEALED/P15 和 LIVE 106 列折入统一唯一索引及 W19；H:8180 起核原 ADMIN 定义链。H:8593 起通过前驱 ordinal/SHA 与其规范 semantic 双向定位 NO_IO，通过 SEND semantic 和原请求 SHA/bytes 定位 SEND，检查完整 authority 及严格次序。H:4553、4587 起复用物理前后像与原 A0 业务根比较，叶字节取自实际 POS 18，核原域摘要、实际父项、状态与原 UTC 窗口。后续无关头可以推进，原事件根和当前 W19/档案根各有来源。SEND 仍在头位时另核事务摘要。旧写路径保留原 OPEN 与 suffix 校验、原 Applied 三字段。
3. H:8394–8520 只在固定表列上操作。初筛按 run 限两条，对两个叶键用 SQL CASE 产生 integer/NULL，形状有效后才使用完整 0/0 组合键取值；runs/escrow 用已核 signed64 rowid。所有列核类型，NULL 由对应见证确认，非空字段按实际编码、绑定键及预期宽度限读并还原更严原限额。确认 M1 原错型大键无法经元数据投影带回 Python。12 个合成原语覆盖两键、两种错型、三种编码；同 run 后继仍可见并被拒绝。
4. 同一事务读取三个当前表及两条原 A0。H:8676–8689 在业务失配时延后报错，使原 owner 正常完成 recheck、回滚/关闭 SQLite、inspector finish、围栏退出与末次截止。结果只以脱离 owner 的标量和字节交付。既有忙/物理异常、未证关闭的隔离机制、P0 NOT_ACTIVATED、已编译 11 读与缺 33 项边界均保持。未增加公开接口、schema 或操作注册。

## 物证回读与剩余风险

独立复核现存材料，QA 根为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-send-intent-commit-capture-native.078xl65o`。未再运行产品、数据库或网络实验。

| 范围 | 实际核对 |
| --- | --- |
| Darwin 普通 coverage | XML `cb32f442ae1f8cb187b77a76bbf92f0ea1ebd7d9ce2a789021bedbe722d8520a`，517/517，无跳过。模块计数 23/19/28/83/79/86/35/164。失败采样收据 `5171e91dff80f8cdb9dd213ff1a9c586aa1de7d81fbefca9c1c3cff834f7ae95`，收尾为 CTracer、无 profile、目标失败回调 0。 |
| 独立 profile 对照、覆盖与静态检查 | XML `d4c98bf3644335aec6af19bc31ecfe4ae76bd0d971dafa20d3ce830f9ca206bb`，517/517，无跳过。两组 H 的全文件计数 2715/3490（77.79%），低于仓库单文件 80% 目标；本单元计划的变更语句门槛为 80%，实测 234/258（90.70%），无子进程覆盖计入。Ruff 与 Pyright 日志显示通过。 |
| 最低 Linux | 原 XML `7a2025eef015bff5c604799d6c9afb3f281992aec0e65bb43b2f0ca6e168bd0d` 为 20/20，含 12 个错型原语。CPython 3.11.2、SQLite 3.40.1、UID1000，既有隔离收据 network none、无挂载，加载源 143 项、H 哈希吻合。 |
| 两次实际安装 | 总收据 `62e2bf7299fae925cfb85d7baae164ec5aebb81d0b6696b0eb04c46a3ec1283f`。校验每个安装根收录的八个附件，原 XML 各 3/3，分别覆盖后来 W19、封档和同槽换库。直接核两 wheel 字节 SHA-256 `807122426fca66d6ae7c075acc8e551aedf8f330f10c138354fc1458af865f81`、各 737 条 RECORD、逐项比对包内 730 个 Dayu 文件与真实安装文件，两份 METADATA 同 SHA；各 143 个加载模块来自对应独立安装根。外置驱动旧 HOME 断言的预收集失败留存，修正收据明确限定 TMPDIR，未把那次尝试计为业务用例。 |
| 原失败与真实边界 | 旧 XML `dd340784de4ded19cfb9024c59650b3427b91bde7182dc442d24865ac1ded86a`、`27099b725a75804ca78fc0458abcf6beadfc76e888127a203c81eb4a74517e76` 各为 504/505。处理见 L1。独立进程测试覆盖本地未提交不可见及丢弃返回后的冷读；生产归档 FINALIZE 与混合拓扑的写入资格仍未验证。 |

## Residual Risk

总控与 static registry QA 负责 L1 和旧失败的复发取证。当前读回仅在原 run 的首次物理窗口有效，同 run 已演进时拒绝，后续消费重试须由持久业务绑定恢复。实际 admitted Host、relay、B1/B2/B3、PostgreSQL 同事务四写及 unknown COMMIT、首 C1、Q32、同 cohort 成本与 P09 人工验收均由原业务所有者继续负责。整目标仍未完成。此次停在聚合审查交件，待总控裁决。
