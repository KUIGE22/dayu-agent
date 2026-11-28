# 交接给 Codex（r3）

- 交接时间：2026-11-24
- 交接方：Claude
- 接收方：Codex（planner / architect / reviewer / final acceptance）
- 取代：本文件 r2（2026-11-24 早）、r1（2026-11-23）
- 门定义依据：`plan-r2.md:25`、`:151–162`

---

## 1. 一句话

**owner 已授权部署与签发，六项部署前必答项已定案，安装镜像已构建验证，部署执行单已就绪。** 三个门仍为"首次定义"，但 G1/G2 的合同细节（D1–D8、X1–X3、Y1–Y3）与 Q32 五问仍未裁定——它们不阻塞部署，但阻塞门关闭。另有一个独立的 Git 对象损坏问题待处置。

**与 r2 的关键差别：本轮从"等授权"进入"可执行"，并且实际构建了此前缺失的安装镜像。**

---

## 2. 交付物

### 2.1 G3 / P-REAL

`docs/reviews/g3-profile-mutual-recognition-20261123/`

| 文件 | 状态 |
|---|---|
| `README.md` | 门状态总表 + 文件索引 + 待 owner 动作（已更新至三门重划） |
| `owner-ruling-draft-r2.md` | `DRAFT_PENDING_OWNER_ATTESTATION`；§0 记录 `170010` 误采撤销 |
| `preal-definition-r2.md` | `R2_FOR_OWNER_ACCEPTANCE`；D1–D7 已确认，P1–P21 断言，§9 六个残留 |
| `preal-definition-draft-r1.md` | `SUPERSEDED` |
| `preal-install-sql-requirements-r1.md` | `REQUIREMENTS_ONLY`；I1–I27 |
| `preal-install-sql-decisions-r1.md` | `RECOMMENDATIONS_PENDING`；I16–I27 推荐值 |
| `preal-install/` | 7 份 SQL + `BUNDLE-r1.md` + `manifest.json` + `preal_lint.py` |
| `HANDOFF-TO-CODEX.md` | 本文件 |

### 2.2 G1 / G2 / Q32

`docs/reviews/g1-g2-contract-drafts-20261123/`

| 文件 | 状态 |
|---|---|
| `g1-trusted-delivery-definition-r1.md` | `DRAFT_PENDING_OWNER_ACCEPTANCE` —— **G1 有效文件** |
| `g2-history-closure-definition-r1.md` | `DRAFT_PENDING_OWNER_ACCEPTANCE` —— **G2 有效文件** |
| `q32-first-write-authorization-contract-r1.md` | `DRAFT_PENDING_OWNER_ACCEPTANCE` —— **Q32 契约** |
| `g1-relay-delivery-contract-draft-r1.md` | `SUPERSEDED` |
| `g2-history-export-contract-draft-r1.md` | `SUPERSEDED` |
| `source-acceptance-evidence.md` | 已重写至重划后的状态 |

**两个 worktree 已同步**：`O16-O20-Strict-Admin-Transform-Spec-worktree-20261123` 下的副本已更新为同一内容，原件备份在 `.stale-backup-20261124/`。

---

## 3. 验证状态

| 项 | 结果 |
|---|---|
| `preal_lint.py` 静态校验 | **PASS**，7 文件 |
| 三方摘要一致（文件 / manifest / 安装器 pin） | **PASS**，7 份逐一比对 |
| B1 原 integration lane | **PASS** 20/20，160 秒 |
| P-REAL V1 正向安装 | **PASS** |
| P-REAL V2 前置拒绝 | **部分覆盖**：缺前驱、30 种会话/目录异常、8 个函数正文摘要漂移、Q29/Q30 分别缺失、`ct_q029` 负向断言、PG17.10 版本拒绝、错集群标识/OID 拒绝。三条不可构造断言已记录（见 `BUNDLE-r1.md` §6） |
| P-REAL V3 重复安装 | **PASS** |
| P-REAL V4 不可变性 | **PASS**，15 次写操作被拒 |
| P-REAL V5 多租户 | **PASS** |
| **安装镜像构建** | **PASS**：`dayu-preal-install:r1`，Python 3.12.13 + psycopg 3.3.9 + SQLAlchemy 2.0.58 + alembic 1.18.5，非 root(uid 10001) |

环境：`.venv`（Python 3.11.15、psycopg 3.3.9、SQLAlchemy 2.0.58）已建好，PG 16.14 容器由 `tests/integration/investment/conftest.py` 自起。

### 3.1 本轮修复的两个阻塞

| # | 问题 | 修复 |
|---|---|---|
| 1 | `registration.sql` 的安装器 pin 是 `fb512f5d…`，实际文件 `d2b19498…`，**装不上** | 采用 Codex 侧的安装器（含 `to_regclass` 修复与 Q32 入口），pin 对齐；测试 2 passed |
| 2 | `preal_lint.py` 硬编码本 worktree 路径，在别处运行会**假通过** | 采用 Codex 侧的 `Path(__file__).resolve().parents[4]` |

### 3.2 网络约束（影响任何后续镜像构建）

| 目标 | 可达性 |
|---|---|
| Docker Hub | **不可达**（TLS handshake timeout） |
| PyPI | **不可达** |
| 清华 PyPI | 403 |
| 阿里云 PyPI | 200 |
| 腾讯云 PyPI | 200 |

本机 `dayu-capture-floor311-env`（Python 3.11.2）的 Debian `ensurepip` 拒绝为系统 Python 装 pip，无法装配依赖；最终改用本机已有的 `python:3.12-slim`。

---

## 4. 判断更正（含 Codex 复核发现）

### 4.1 我已自行更正的三项

| # | 我原先的判断 | 更正后 |
|---|---|---|
| 1 | Q32 写入器不校验 `app.tenant_id`，可能是跨租户缺口 | **初版错，但更正也不彻底**——见 §4.2 第 4 条 |
| 2 | `BUNDLE-r1.md` §6 的"21 列"与四写统计的 34 列矛盾 | **分类错误**。21 是 `model_provider_request_receipts` 的 INSERT 列集；34 是 O20 四写的列数，两个不同对象 |
| 3 | 多租户改造"等于重写第 C 区块" | **夸大**，但改动数是 **6 处**不是 5 处——见 §4.2 第 7 条 |

### 4.2 Codex 只读复核（2026-11-24）发现的问题

复核结论：**H=2 / M=6 / L=1**。以下逐项处置。

| # | 级别 | 问题 | 处置 |
|---|---|---|---|
| 1 | **H** | 把 O20 四写函数 `consume_issued_send_authority_v1` 当成 Q32 入口；且"四个消费文件全 INVOKER"为假（binding:78 是 DEFINER） | **已重写**：Q32 契约升为 r2，对象改为 21 列回执导入；r1 标记 `SUPERSEDED` |
| 2 | **H** | 本文档 §1 原文"只差六个签字，不是技术"把重划描述成接近放行 | **已改**：§1 现明确合同内技术交付未完成 |
| 3 | M | G2 同时宣称"完整性可离线判定"与"遗漏不可检出" | **已改**：§2.2 收窄为"范围可判定"，明确不判定枚举数量 |
| 4 | M | 租户边界结论过强：锁函数只证明一致性，不证明 `app.tenant_id` 本身可信 | **已改**：Q32 r2 §4 Q3 要求显式回答注入来源 |
| 5 | M | 事件序号写反（"消费前不存在 ordinal 1"） | **已随 r2 重写消除** |
| 6 | M | 把"不能跨事务转移锁"写成"不能跨调用保留锁" | **已随 r2 重写消除** |
| 7 | M | 多租户改动清单漏 2 项（删 `UNIQUE (installation_id)`、替换 `PERFORM l.singleton`） | **已改**：`decisions-r1` §0 更正为 6 处 |
| 8 | M | G2 把集群标识的安装期检查写成运行时交叉校验 | **已改**：G2 §2.2 加核实注，P13 改为独立比对 |
| 9 | L | 已撤回结论未清理，形成互相否定 | **已改**：`requirements-r1` §2.1/§5 与 Q32 r1 均已处理 |

**必须记录的教训：** 第 1 项与 §4.1 第 2 项是**同一类错误**——把相邻但不同的环节混为一谈（21 列 vs 34 列；Q32 vs O20）。我两次都是先判错、后在外部复核下发现。凡涉及"这个函数/这张表属于哪一环"的判断，都应先查调用链再下结论。

---

## 5. Git 对象损坏（独立问题，需处置）

### 5.1 事实

```
git fsck: exit=2，34 条 broken link / 34 个缺失对象 / 15 个提交
```

| 检查 | 结果 |
|---|---|
| HEAD 树 | 完整 |
| HEAD 祖先链上的受损提交 | **0 / 15** |
| `origin/main` 树 | 完整 |
| `git show HEAD~50` | 成功 |
| 本地分支 / 远端 ref | 179 / 3 |
| `git fetch --all --prune` | 无效，仍是 34 |
| `git fetch --refetch --all` | 无效，仍是 34 |

**根因：缺失对象从未推送到 origin。** 179 个本地分支中绝大多数是本地独占历史，远端没有副本可补。

### 5.2 已排除的恢复源

| 源 | 结论 |
|---|---|
| 外置盘 `/Volumes/1T/dayu-spike` | 179 分支名称与 tip **完全一致**，但副本自身 68 处问题（比本地更糟），**34 个缺失对象中 0 个可恢复** |
| `/Volumes/王善奎的Mac mini的备份` | 本地磁盘 `/dev/disk9s1`，只有 `.previous` / `.interrupted` / `.inprogress`，无可浏览历史 |

### 5.3 尚未完成的恢复路径（2026-11-24 复核后更新）

| 路径 | 状态 |
|---|---|
| 网络 TM 备份 | 27 份，`2026-11-14-184434` 至 `2026-11-24-102229`。**已尝试自动读取，全部失败**，原因见下 |
| 本地 TM 快照 | 6 份，全部为 2026-11-24（01:57–06:59），挂载同样需要 `sudo` |
| 其他机器/克隆 | 未排查 |

**自动读取失败的具体原因：**

| 尝试 | 结果 |
|---|---|
| `ls /Volumes/.timemachine/095C75A6-.../` | `No such file or directory` |
| 实际挂载点 `.../67858570-F187-.../Time Machine` | **`Permission denied`** |
| `mount \| grep smb` | 挂载存在，但 UUID 每次备份后会变（`2FD2CE6D` → `67858570`），硬编码路径不可用 |
| `ls -ld /Volumes/.timemachine` | `drwxr-xr-x root wheel` —— 普通用户无法进入 |
| `sudo -n true` | **需要密码**，非交互环境无法提供 |
| `tmutil listbackups` | 能列出路径，但指向的目录不可访问 |
| `/Volumes/王善奎的Mac mini的备份` | 本地磁盘 `/dev/disk9s1`，只有 `.previous` / `.interrupted` / `.inprogress`，无可浏览历史 |

**结论：自动化恢复到此为止，后续必须由人工在具备 sudo 的会话中执行。**

### 5.4 需要人工执行的命令

先挂载本地快照（最快，若命中即无需网络）：

```
sudo mkdir -p /tmp/tmsnap
sudo mount_apfs -s com.apple.TimeMachine.2026-11-24-065934.local /System/Volumes/Data /tmp/tmsnap
ls /tmp/tmsnap/Users/wsk/workspace/dayu-agent/.git/objects/4d/2535dbff21531b267b6054826520c9d0664393
```

命中则说明对象在，可批量拷贝回本地 `.git/objects`。

未命中则挂载网络 TM 最老一份（`2026-11-14`），查同一路径。用 `tmutil listbackups` 取当时的实际挂载 UUID，不要硬编码。

**注意：** 缺失发生时间未知。若早于 11-14，所有 TM 备份都不含这些对象，需转向其他机器。

### 5.5 影响面

HEAD 与本工作树完好，所有门材料完好。受损的只是 179 个历史分支的**可读性**——在其上执行 `git log` / `git show` / `git diff` / `git checkout <旧提交>` 会失败。

---

## 6. owner 决定状态

### 6.0 已定的（2026-11-24）

| # | 事项 | 状态 |
|---|---|---|
| 1 | 责任方 | **owner 本人兼任 G1/G2/G3 三角色** |
| 2 | 部署授权 | **已授权**，范围含部署 |
| 3 | 签发授权 | **已授权** |
| 4 | 六项部署前必答项 | **已按推荐定案**，见 `DECISION-CHECKLIST.md`「部署前必须定值」 |

六项的具体取值：

| 项 | 值 |
|---|---|
| profile 字面量 | `DAYU_PRODUCTION_V1`，模式约束 `^DAYU_PRODUCTION_V[0-9]+$` |
| 租户模型 | 一库多 tenant（6 处 DDL 改动） |
| F 存储 | `/var/lib/dayu/o20-original-f/v1`；目录 `0700`，发布文件 `0400`，临时写入 `0600`；属主为实际写入进程 |
| 容器 | 镜像 digest 钉死；独立数据卷；非 root |
| 资产签发 | 七份 SHA-256 已固定，三方一致 |
| 命名 | 同 profile |

### 6.1 仍待裁定的（不阻塞部署）

| # | 事项 | 文件 |
|---|---|---|
| 1 | 接受 P-REAL 规范 r2 全文 | `preal-definition-r2.md` |
| 2 | G1 定义 + X1/X2/X3 | `g1-trusted-delivery-definition-r1.md` |
| 3 | G2 定义 + Y1/Y2/Y3 | `g2-history-closure-definition-r1.md` |
| 4 | Q32 五问（Q1 owner 身份、Q2 F 与投影来源、Q3 租户注入、Q4 授权时机与执行主体、Q5 提交责任） | `q32-first-write-authorization-contract-r2.md` |

**注意：部署授权不等于这些条款已定。** 授权打开的是"可以做"，条款内容仍需逐项裁定。

### 6.2 两个必须写进签署要素的强度上限

| 门 | 上限 |
|---|---|
| **G1** | 只能证明"实现符合合同"，不能证明"合同抓住了真实信任边界"。无外部参照，属自证闭环 |
| **G2** | 只能证明"范围与格式正确"，不能证明"闭包完整"。导出方少给中间项不可检出 |

---

## 7. 阻塞状态（未因重划而放松）

- S1：`BLOCKED`（`plan-r2.md:151`）
- S2：`BLOCKED`（`plan-r2.md:152`）
- `plan-r2.md:162`："没有材料时正确结果是 BLOCKED" 依然有效，等待对象从"不存在的原件"变为"未被接受的合同"

---

## 8. 环境侧改动（不在仓库内）

`~/.codex/config.toml`：

- 注释掉 3 个 0.166 已忽略的键：`disable_response_storage`、`network_access`、`windows_wsl_setup_acknowledged`
- 根级新增 `suppress_unstable_features_warning = true`（注意：放在 `[features]` 下会被忽略）
- 关闭三个声明付费数据源 MCP 的插件：`financial-analysis`、`investment-banking`、`private-equity`，消除启动时 10 条 401

备份：`~/.codex/config.toml.bak-*`

---

## 9. 建议 Codex 的下一步

**优先级 1 — 可直接执行的：**

1. **复核 `DEPLOYMENT-RUNBOOK-r1.md`**。这是本轮新增的核心交付物，需独立确认：
   - §2 的容器参数是否真满足 D6（独立实例）/ D7（端口不映射、scram）
   - §2.4 的镜像地址与实际构建结果是否一致
   - §4.2 的安装器调用签名是否与 `utils/install_shadow_o20_recovery_staging.py:159` 一致
   - §5 写账本的 SQL 是否与 `install_ledger` 表定义逐列匹配（尤其 `profile` 与三个 OID 互异约束）
   - §8 失败处置是否有遗漏或误导

2. **复核 `DECISION-CHECKLIST.md` 六项定值**是否与 SQL 实际一致。我已核对 `profile` 约束（sql:105）与 F 路径，但多租户 6 处改动、摘要三方一致应独立复验。

**优先级 2 — 需要外部条件：**

3. **推进 Git 恢复**：读取网络 TM 最老备份的 `.git/objects`，比对 34 个哈希（§5.3）。需人工 sudo。

**优先级 3 — 质量改进：**

4. **复核 Q32 r2 的五问**是否覆盖真实缺口。r1 曾把对象搞错（O20 四写 ≠ Q32 回执导入），r2 是重写版。

**红线：**

5. 不要代替 owner 签署 §6 的任何一项。§6.0 的授权是 owner 的决定记录，不是签收。
6. 不要把"授权已给"读成"条款已定"——§6.1 的四项仍是空白。

---

## 10. 本文件不做的事

- 不代替 owner 作任何裁定或签收
- 不声称任何 P-REAL 文件已通过正式部署验证
- 不声称部署已执行——执行单是计划，不是记录
- 不声称 Git 对象损坏已修复
- 不声称 Codex 复核已通过（复核只发现并订正了问题，未出具通过结论）
