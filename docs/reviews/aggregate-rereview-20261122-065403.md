# 首 SEND_INTENT 提交事实采集聚合复审

## Findings

**L1 已修复并关闭（closed-fixed）。本工作单元聚合开放 H/M/L 为 0/0/0，建议总控接受。** 未发现新的实质性问题。单片 M1 维持已关闭状态。

| 原条目 | 修复者交付 | 本次独立裁决 |
| --- | --- | --- |
| `deepreview-20261122-host-send-intent-commit-capture-064801.md` 的 L1，原状态 0/0/1，SHA-256 `18d373524ad19adacbcae3e7adcdb71386e6d040f526d59ea1fcccdcf1dd02a5` | 仓库勘误 `fix-20261122-host-send-intent-commit-capture-aggregate-l1.md`，SHA-256 `cc8b8c1af80b84f1575632e03f1e014091fcd1d106ceb2e0f62000438d211ffb`。QA 追加勘误 `erratum-static-leaf-20261122.md`，SHA-256 `396c971cdfe73f83f6bc7b10f56eff899fee44d06dc3fb4b4797bbe949711894`。 | 关闭范围为历史异常的对象分类、字段范围和交接路径。历史异常的根因仍未知。 |

## 勘误核证

1. 直接读回两份旧 XML。初测第 376 行与下游写后复测第 384 行，各自 504/505，均在 registry 第 610 行进入第 475 行拒绝。原件 SHA-256 分别为 `dd340784de4ded19cfb9024c59650b3427b91bde7182dc442d24865ac1ded86a`、`27099b725a75804ca78fc0458abcf6beadfc76e888127a203c81eb4a74517e76`。工作树、旧 candidate 与 baseline 的 registry SHA-256 均为 `aded033f198761cc81703898becfd607102db0fd31847960679274a313bce323`。
2. 第 499–503、602–604 行将初始单链接普通文件加入十个静态叶的集合。第 609–610 行复核该集合，第 611–612 行才复核相对目录。第 431、446–454、468–475 行给出三份原始状态和普通文件比较条件。两份勘误均覆盖 dev、ino、uid、gid、mode、nlink、size、mtime_ns、ctime_ns，并区分初测 observed、当时 FD 的 after 与原父 FD 下按名核验的 named。
3. 仓库勘误逐项替代原实施第 38 行、原审第 21 行、M1 修复第 57 行、M1 复审第 19/23 行和旧 QA 诊断的错误解释。以上四份仓库原件、原聚合报告及 QA 原诊断均与原冻结哈希相符。QA 勘误同时指回原诊断与固定哈希的仓库勘误。
4. `pytest_static_failure_snapshot.py` 的冻结 SHA-256 为 `510a555173d3bbfa851989c4e79be27bd4c429355c819e9bce0dd3d8e7408919`。第 16、75–85 行覆盖上述九字段、叶名和三份原始 stat，保留两组差异，无按目录过滤。异常展开后查询的 FD 路径仅可作为提示。两次具体叶名、哪一组比较失配、差异字段、变化原因及同因性仍无现场证据。
5. **现行 QA 移交入口** 为 [静态叶追加勘误](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-send-intent-commit-capture-native.078xl65o/qa/static-stat-diagnosis/erratum-static-leaf-20261122.md)。`controller-m1-native-validation-complete.json` 的历史 destination 仍指向原 `diagnosis.md`；本复审及新增勘误明确后续读取和裁决使用追加入口。`controller-aggregate-L1-go.json`（SHA-256 `3f3b77f7fb548426ad53a5affe2fdb42c705adbfb6f8b6c41a09a3053ad8d4d8`）已采纳普通文件叶的分类。总控与 static registry QA 负责复发时停止当次资格验收并保存原栈、测试阶段/循环位置、叶名/父项关联及三份九字段现场状态。

## Scope

指定 base `482956a47c9ff94bcacf1531fcc95c9c26398c02`（树 `accb9364c24b96c4b9884dc84347b88662100899`）至分支 `codex/o16-host-send-intent-commit-capture-20261122` 的 HEAD `0c703d534af2f8e048dcaab9ad4736132a5fd37a`（树 `868709844b99ea151dbe4754aeae9080dbe3e0bc`）。原聚合已审十一项变动。本轮复核唯一聚合 finding 及新增仓库/QA 勘误。入场时已跟踪内容与 HEAD 相同，仓库仅有原聚合报告和仓库勘误两个新增文件。未启动原生、数据库或网络实验。

| 冻结代码与测试 | 本次读回的 SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `fd602c3113c53d3bee326647c9e8d5978cd52a926f5cc90567de4974f78514d7` |
| `tests/application/test_host_store_v3_send_intent_commit_capture.py` | `811cb76d8d00fa65864e674a35680bd8ffe693d80e239b2755e54c4777175dc6` |
| `tests/README.md` | `dd030cd993622b95f7cf5ca30d2937d9c0e332adcc72af691c3c549017041959` |

本次读回原普通 coverage 与 profile 两组 XML，均为 517/517；最低 Linux 数据用例 XML 20/20，双安装根 XML 各 3/3，均无失败、错误或跳过。原变更覆盖 234/258（90.70%），整个 H 为 2715/3490（77.79%），未计子进程覆盖。原聚合直接核过两 wheel 相同 SHA-256 `807122426fca66d6ae7c075acc8e551aedf8f330f10c138354fc1458af865f81`、737 条 RECORD、730 个 Dayu 文件、每根 143 个模块来源及五件源/九十项资产；文档更正保留该次验收范围。

## Open Questions

本次聚合无待解决条目。两份历史原失败的具体成因仍归上述 QA 跟进。

## Residual Risk

私有入口证明同源首次物理窗口中的 NO_IO、SEND 和实际首叶，P0 仍为 NOT_ACTIVATED。admitted Host、relay、B1/B2/B3、PG 同事务四写与 unknown COMMIT、首 C1、Q32、同 cohort 成本和 P09 人工闭环仍待各自业务验收。聚合通过建议限于本工作单元，最终接受及提交由总控处理。
