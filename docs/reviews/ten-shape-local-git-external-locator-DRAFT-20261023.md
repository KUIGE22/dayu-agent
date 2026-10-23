# 原始十种业务 shape 来源：本机、Git 与外部盘定位记录（DRAFT，2026-10-23）

## 判定边界

本记录只判断本次检查范围内是否取得可核验的原始来源。目标来源须同时给出十种 shape 的原始定义、构造器、直接消费者、递归边和完整递归校验依据，并能绑定精确路径、版本与 SHA-256。名称相近、规则草案、有限计数或另一系统的 shape 实现均不能替代它。

**结果：PRESERVED_UNBOUND / OPEN。** 本次未找到可认证的原始完整递归闭包。这是限定范围内的阴性结果，不证明其他备份中不存在。不得将下列草案、测试或迁移候选升级为原始定义或业务实现许可。

## Git 历史核查

- 源库：`/Users/wsk/workspace/dayu-agent`。当前主工作区已有大量预存未提交改动；本次未改工作树。独立干净研究工作树为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/research-assessment-v1-20261023`，HEAD `10534ec0f1d361d8f287f33eda235263ae46e9cb`。
- `git fetch --no-write-fetch-head --refetch --no-tags origin` 退出码为 `0`。可见远端分支为 `origin/main` (`7c97c1f4e28af17d1a6d5c1b92706d793d9c7180`) 与 `origin/codex/dual-model-research-mvp` (`4586e04782eb5f4ed28146774f7bed8abc6d7ffc`)；其可读投资域历史没有给出目标原件。
- 本地提交 `4d2535dbff21531b267b6054826520c9d0664393` 的 root tree 是 `bc75156ff98c522d84b09b87f731fdad45e97f35`；该 tree 在拉取后仍缺失，`git cat-file -t` 返回 `Not a valid object name`。另有历史缺失对象，故不能把可达分支的阴性检索表述为“全部历史无原件”。
- 本次未读取明确排除的 `root_supervisor_source_shapes.py`。当前未跟踪的 root-supervisor 形状文件属于另一条 WIP 线，不能据名称判作十种投资业务 shape。

## 已挂载本地外部盘核查

只读、限定文件名及文本检索覆盖：`/Volumes/1T/workbuddym4/projects/投资agent`、`/Volumes/1T/workbuddym4/projects/dayu-agent`、`/Volumes/1T/workbuddym4/Claw`、`/Volumes/1T/workbuddy`、`/Volumes/外部硬盘/wsk-data`，以及 `/Volumes/1T`、`/Volumes/TOSHIBA`、`/Volumes/外部硬盘` 的顶层目录清单。未深查 TOSHIBA 回收站/系统目录，也未遍历缓存、虚拟环境或无关大文件；因此该阴性结论只覆盖上述边界。

最接近的文件仍只是来源线索：

| 文件 | SHA-256 | 分类 |
| --- | --- | --- |
| `/Volumes/1T/workbuddym4/projects/投资agent/docs/reviews/root-business-original-ten-shape-D-C-bounded-source-locator-DRAFT-v7482a-20261020.md` | `4e586809251f5706467196fafd88bdb9588cf502041f2bbf74a9bfa58149fcf9` | D/C 限定阴性定位记录，不含原始闭包 |
| `/Volumes/1T/workbuddym4/projects/投资agent/docs/reviews/ten-shape-source-availability-user-answer-20261021.json` | `a57b435417a374ad8037df754d542f5ef8fe441f2763a8e9951bea288e6e5958` | 记录用户当时回答“没有”，不是源码 |
| `/Users/wsk/Documents/ChatGPT/投资agent/docs/reviews/ten-shape-new-rules-draft-20261021.md` | `a4284044426da88f8d8a05ab6d91e964af411e4d356ab0f9e502604a1b6339f8` | 新交付规则草案，不是十种原始定义 |

## 尚待来源与下一次检查

极空间 Z4Pro 今日处于用户说明的关机状态；本次未访问 NAS、时间机器或本地快照。设备恢复可访问后，下一次只读检查应先核实挂载，再定位备份日期、候选完整路径与文件 SHA-256，逐一核对十种定义、构造器、消费者和递归 oracle。找到近似材料时仍单独标记，不替代原始来源。未取得完整原件前，十种 shape 的递归闭包保持 `OPEN`。
