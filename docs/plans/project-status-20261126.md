# Dayu 影子投资工程进度盘点｜2026-11-26

六项业务能力都已有源码和隔离验证，均处于**部分完成**。正式发布有两条需要汇合的路径：Q60 从真实 F0 I 态闭合目录、依赖和权限，到正式安装及真人决策验证。O20 从指定生产消费 owner，到真实 Host 提交后接线及故障验证。首次 P-REAL 影子基础设施的部署记录显示账本、Job 与回执表当时为空，首租户登记和 G1/G2/G3 待签收，当前实际运行状态无法由该记录判断。[首次 P-REAL 部署记录](../reviews/g3-profile-mutual-recognition-20261123/FIRST-SHADOW-DEPLOYMENT-RECORD.md)

**估计剩余 29–48 轮 Codex 任务，每轮约 1–3 小时。** 按下文十个工作包去重，覆盖限定范围内的工程收口与验证，含测试、修复和复核。依赖闭包出现新类别、owner 等待、PG 排队及完整集长跑可增加日历时间。全工程已完成百分比无法判断，当前没有覆盖全部能力及验收的统一分母。该估计以复用原 ledger writers、保留保护边界、只运行隔离影子链为前提，真实资金、券商和真实下单均在范围之外。

盘点依据是本工作树可读源码和历史实测记录，基准提交为 `270a30e5d5ca18383bc8f188e49c31c1f9169376`，工作树含未提交后继，状态按各项证据的范围认定。未运行 PostgreSQL、Docker 或 pytest。设计入口为 [规格](../../spec.md)、[架构](../architect.md)、[平台恢复计划](2026-08-10-investment-platform-restoration.md)。执行及验证约束见 [AGENTS.md](../../AGENTS.md)、[CLAUDE.md](../../CLAUDE.md)、[用户手册](../../README.md)、[投资开发手册](../../dayu/investment/README.md)、[测试手册](../../tests/README.md)。编号以影子执行计划、其冻结 SQL 和正式安装计划为准，历史裁定使用后续源码与验证记录校正。

## 总表

行内轮数为各项尚需投入的粗估，有共享工作，**不可纵向相加**。括号内字母对应下文去重工作包。实测数字按原记录列出，保留各自的环境、测试范围和统计口径。无全量通过计数的业务行列出测试手册中可核对的样本或断言规模。

| 条目 | 状态与证据 | 剩余工作 | 依赖 | 待 owner 裁定 | 剩余轮数（估计） |
| --- | --- | --- | --- | --- | --- |
| 1. 不可变数据 | **部分**。证据仓储和受限来源守卫已存在。真实 0008 共装 M1 0018，合成来源经归档、提交 ACK 恢复、首次 Q12 绑定及人工 ACK 后物理版本复验。共装验证 4 个 B0 ALWAYS 守卫。`test_b0_source_guard_chain.py::test_original_source_guards_compose_and_rollback_cross_tenant_artifact` 覆盖跨租户回滚，O16 的 `test_b0_shadow_o16_mixed_runtime_chain.py` 在 PG16.14 物化 6 件 Q02、3 个 Q22 批次、9 条 Q23 分配。[证据仓储](../../dayu/investment/storage/postgres_evidence.py) · [测试手册第 1 节](../../tests/README.md#1-目录分层) | 锁定影子首租户数据域和来源清单，在正式安装栈通过来源审批、封存、历史读回、摘要漂移和跨租户负例。首租户的实际来源覆盖无法判断。 | 正式 init、首租户登记、O16 和来源 owner | 签发首租户、来源及审核身份，确认首批覆盖范围 | 2–4（E、J） |
| 2. 研究评估 | **部分**。O01/ARC、O30–O34 的仓储和 worker 已有隔离证据。`test_b0_shadow_research_continuation_worker.py` 覆盖 2 类持久终态与丢 ACK 恢复。`test_b0_staged_assessment_rejection.py` 所在用例组覆盖 4 种合法评估结论和受限原子写入。`test_b0_native_o08_assessed_buy_veto.py::test_native_m1_research_worker_drives_peer_veto_and_signed_actual` 用真实 M1 封存及合成模型回包，A1/A2 VETO 后续仍含测试投影。[研究仓储](../../dayu/investment/storage/postgres_research_assessments.py) · [M1/B5 审查](../reviews/code-review-20261119-m1-worker-peer-veto-signed-actual.md) · [测试手册第 1 节](../../tests/README.md#1-目录分层) | 从正式影子入口用同一持久研究父链验证成功、拒绝、无发送、取消、丢 ACK、费用/绑定；用真实生产 caller 承接 O20，核对原评估 writer。 | 1、O20 生产调用方、F4-b、正式安装 | 明确获准影子来源和模型配置，以及研究调用治理 owner | 3–6（C、D、E、J） |
| 3. 确定性交易提案 | **部分**。纯构造器、O08/Q09 与 O26/Q65/Q40–Q42 已有证据。`test_b0_o26_eligible_preproposal_sources.py[fallback-proposal]` 独立重算 C0 及跨连接重放，取消分支验证两臂固定当前持仓并拒绝拼接风险身份。`test_b0_ineligible_proposal_finalization.py` 验证三臂原生提案与 Q13 双根。M1→VETO 的同库用例仍含测试投影。[提案构造器](../../dayu/investment/domain/native_proposal_constructor.py) · [Q10/Q13 来源绑定](full88-q10-q13-manifest-source-binding-20261114.md) · [测试手册第 1 节](../../tests/README.md#1-目录分层) | 用正式实例从获批价格、估值、开仓和评估生成同键提案，独立重核 C0、全人口、确定性，以及回退、缺失、取消与不可执行分支。核清仍需替换的测试投影。 | 1、2、正式资产与影子登记 | 确认正式三臂策略、窗口、阈值和批准来源 | 2–4（E、J） |
| 4. 模拟成交与独立账本 | **部分**。已有影子执行 worker、原 O14/O15/O44。依据 `test_b0_buy_combined_public_deployment.py` 的实际入口断言，新配置有 2 项效果及 4 笔账本事务。`test_b0_staged_sell_admission_commit.py` 覆盖正/零费用预留及 O44→Q15 顺序。混合买卖测试覆盖 2 笔 O15 结算、3 笔 SELL T0 与 A2 CAP。首次 P-REAL 部署时经济表为空。[投资手册第 2.8 节](../../dayu/investment/README.md#28-durable-job-queue-与-governance) · [O44 后继](o44-replay-successor-20261114/README.md) · [O15 截止后继](shadow-execution-owner-20261114/o15-deadline-visibility-successor-plan.md) · [测试手册第 1 节](../../tests/README.md#1-目录分层) | 在正式隔离库用原 writers 验收 BUY、SELL、预留、无经济效果、T+1 和截止失败，独立核对平衡分录、经济头、ACK 恢复及跨租户隔离。 | 1、3、正式 init、原 writers 和受控角色 | 签发影子账本命名空间、G02 初始资金及执行角色，确认 G1/G2/G3 签收 | 2–5（E、J） |
| 5. 统一收益、风险、成本口径 | **部分**。`test_b0_o26_eligible_preproposal_sources.py[costed-buy-sell]` 在同一截点独立复算三臂 Q85/Q54/Q55、6 份 Q76、16 项 Q59、Q53 的 7 个封存根以及两笔各 100 的合成最大成本；O42/P09 结算时钟与账单状态进 Q68/Q72。`test_b0_same_cut_portfolio_metrics.py` 独立复算非零模型分摊及历史截点稳定性，估值仍用合成来源。[投资指标核](../../dayu/investment/domain/portfolio_performance.py) · [P09/O42 观察时钟](shadow-execution-owner-20261114/p09-o42-observation-clock-coinstall.md) · [测试手册第 1 节](../../tests/README.md#1-目录分层) | 用正式安装实例和原 O33/O43/O42 对同一输入与经济、费用、观察头独立复算，覆盖实际、估算、不可得、取消和截点后事件。核对发布输出与原账本。 | 1–4、Q60 父链与正式安装 | 确认估值和基准来源、缺账单处置阈值及评估人口口径 | 2–4（E、I、J） |
| 6. 可持久核验的人工决策闭环 | **部分**。E02 `test_b0_brief_precedence_evidence.py` 对照 64 组输入。独立 M3/0009 已在真实 0008 验证，真正 0010/I 准入与重放已有后续实证。43 项诊断父链业务 E2E 覆盖三动作、TLS/RSA、持久事实、撤销、精确重放和跨进程强制只读检查。生产 IdP、真人在场与运营签收无法判断。[M3 计划](shadow-execution-owner-20261114/m3-trusted-human-session-owner-plan.md) · [测试手册 M3 章节](../../tests/README.md#m3-service-装配与整体不变量验收) · [M3 实测](../reviews/m3-f3-decoupled-install-20261125.md) · [0010 后续记录](../reviews/q60-boundary-lock-witness-fix-20261125.md) | 经正式 writers 生成 Q53/Q68/Q69/Q60，在 M3 上验收三动作、原证据字节和只读回执，落实签发、主体绑定与撤销。 | 5、Q60 三项验收、43 项迁移、正式 init | 确认 IdP/撤销状态端点适用性、受信签发与首租户操作者；沿用 shadow-only 动作权限 | 4–7（I、J） |
| Q60 正式安装 | **部分**。真实 PBFEI/0010 已建立，显式 B/I 并集机制实测 16 项，默认原 B/F0/角色定向 32 项。正式清单仍 `installable=false`。v5 实库回滚探针 2527 通过、1 失败、118 阻断、559 受牵连、3693 首错后未运行，保留对象 0。测试手册记 PG 索引/触发器/策略文件 59 项通过。v6 前复扫的 133 个静态拒绝已有 128 个接受，5 个 CREATE SCHEMA 待裁定。完整集历史为 1377 通过、54 失败、21 错误，修复后定向 181 通过、3 失败，后续完整集及 v6 封存结果无法判断。[F0 后继实测](../reviews/f0-explicit-extension-source-freeze-20261125.md) · [正式清单](q60-formal-20261125/manifest.json) · [v5 封存说明](q60-formal-20261125/f0-provided-README.md) · [v6 前复扫](q60-formal-20261125/prescan-v6-README.md) · [测试手册](../../tests/README.md#m3-真人会话与-init-迁移) | 收口实际前驱、动态生成、DO、实现冲突及 ACL 前提；在真实 I 上逐步验证并冻结完整对象、依赖、权限、writer/body；完成受限 Job 读取/O15 后继实库及覆盖率验收；由 owner 签发目录与执行清单并实现单根安装器及回执。 | 真实 I、F0 显式并集、原锁 witness、独立 M3、B 产出的权威依赖 | schema verifier 的 namespace/ACL 语义，外部扩展、剩余实现冲突及最窄读取/角色依赖，最终签发信任来源与资产；显式扩展方向已有授权 | 12–19（A、B、F） |
| `dayu-cli init` 端到端 | **部分**。调度源码现有平台、M3、P-REAL 插件，Q60 尚无正式入口。`test_actual_cli_init_dispatches_both_original_and_m3_migrations` 验证现有两插件，独立 M3 8 项真实 0008 集成另有 0010/I 1 项。测试手册记 P-REAL 9 资产隔离装配及身份校验。[runner](../../dayu/cli/workspace_migrations/runner.py) · [M3 CLI 测试](../../tests/integration/investment/test_b0_m3_decoupled_install.py) · [验证记录](../reviews/q60-boundary-lock-witness-fix-20261125.md) · [测试手册](../../tests/README.md#m3-真人会话与-init-迁移) | 接入正式 Q60 插件，验证实际 CLI 首次、精确重复、错误目标、权限错误和前置失败传播；选定 P-REAL 与 Q60 同库装配顺序及目标身份，保持 M3 原版本和目录核验。 | 安装器与三项验收，正式 O20 资产也需可调度时依赖 C/D | 批准显式入口、目标身份和插件顺序；保留普通 init 拒绝 B1 的已定口径 | 2–3（H） |
| F4-b 生产接线 | **部分**。Host 提交后 capture、独立 relay 仓储及顺序编排已有实现。实跑 304 项由 17 仓储、11 编排替身、276 架构组成，另有 23 项原生 SQLite capture。`test_b0_staged_o20_b1_recovery_registration.py` 与 `test_b0_preal_install_draft.py` 验证 B1/P-REAL 的 12 个投影字段写前拒绝，投影材料用合成原件。真实生产装配尚缺。[F4 计划](shadow-execution-owner-20261114/f4-host-projection-consume-plan.md) · [F4-b 源码与实测](f4b-production-wiring-20261125.md) · [测试手册 O20 章节](../../tests/README.md#o20-提交后跨存储编排) | 在生产 Service 路径接公共冷读、独立 relay 与具体消费 owner，核验投影写失败、投影 commit 未知、投影已提交但消费失败、消费 commit 未知的只读恢复。 | O20 生产 caller、原生 Host/SQLite 首叶、F4-a、F5 受限读 | 确认 relay 与消费身份的职责、装配 owner 及四类故障的签收 | 2–4（D） |
| O20 消费者的生产调用方 | **未开始（具体生产实现）**。当前只有 `O20ConsumptionRepositoryProtocol.consume/recover_exact` 和测试替身，`ProviderRequestLifecycleProtocol.consume_logical_ponr` 为声明。原 issue/outcome 有实际受限边界。F5 的 Q32 绑定受限读及 ACL 矩阵已覆盖，原 F4-b 核查的 28 项仓储/编排测试未穿过实际调用方。[消费协议](../../dayu/investment/storage/host_send_projection.py) · [启动装配](../../dayu/services/startup_preparation.py) · [F4-b 源码核查](f4b-production-wiring-20261125.md) · [F5 计划](shadow-execution-owner-20261114/f5-q32-binding-read-plan.md) | 指定唯一生命周期 owner，绑定真实 lease/attempt/fence/token/budget、registration/route 与 Host capture；交付受限原事务消费与读回；验证取消、截止、角色、租户、同键漂移。 | 原 O20 issue/guard、F5、P-REAL 身份与可接受的角色依赖 | 裁定实际 caller、可执行的最窄授权契约及安装纳管位置。现有 guard 维持 owner-only，relay 身份只执行投影。 | 3–5（C） |
| 正式安装验收① 干净安装 | **未开始（正式验收）**。清单标志 false。M3 的干净安装有实证。Q60 旧闭集验证 3 个真实根表拒绝，66 项定向结果含 57 项纯声明、9 项边界用例；实库 v5 全根回滚。`test_b0_q60_formal_predecessor_contract.py` 到达真实 I/M3 前沿。[清单](q60-formal-20261125/manifest.json) · [实测与口径](../reviews/q60-boundary-lock-witness-fix-20261125.md) | 由独占空 PG 起原 0008/M3、真实 0010/I，从正式入口安装，独立核对完整目录、owner、ACL/RLS/FORCE/ALWAYS、原 writer、历史和回执。 | A、B、F、已签发资产 | 批准目标拓扑、验收快照范围和签收人 | 1–2（G） |
| 正式安装验收② 精确重放 | **未开始（正式验收）**。清单标志 false。M3 `test_repeated_init_is_exact_and_does_not_reinstall_objects` 与真实 I 续验只覆盖各自前沿和原协议。[M3 迁移测试](../../tests/integration/investment/test_b0_m3_decoupled_install.py) · [正式清单](q60-formal-20261125/manifest.json) · [测试手册](../../tests/README.md#m3-真人会话与-init-迁移) | 在新连接经同一安装入口重放同键/同摘要，独立查回原回执、头、OID、目录和物理写入；键、摘要、目录漂移拒绝，精确重放无对象重建。 | ①、正式回执和锁契约 | 确认操作键发行来源、精确重放与允许修复的权限边界 | 1（G） |
| 正式安装验收③ 中段失败 | **未开始（正式验收）**。清单标志 false。Q60 历史旧闭集反例和 `test_b0_q60_real_i_frontier.py` 的 Q01 `P0001` 验证根回滚；v5 在首错后目录摘要恢复、保留对象 0。M3 中段失败已有真实测试。[测试手册](../../tests/README.md#m3-真人会话与-init-迁移) · [v5 验证](q60-formal-20261125/f0-provided-README.md) · [正式清单](q60-formal-20261125/manifest.json) | 在正式安装器确有写入后的中段注错，验证完整根回滚、双版本头、原 ACL/目录/history 和 anchor 原样，连接可用且无成功回执，再清洁重试。 | F、① 确定实装基线 | 确认代表性故障注入点和回滚证据范围 | 1–2（G） |
| 43 项原生 E2E 切换正式安装 | **未开始（切换）**。已有诊断业务 E2E 43 项，历史 81 项集成由 5 迁移＋33 权限/撤销＋43 E2E 构成。实测比对 144 张原表、3 张影子资金/订单表、992 个原函数定义/owner/ACL、43 张收益风险成本证据表，禁止写尝试为 0。现有测试手册仍明确依赖诊断父链。[集成测试](../../tests/integration/investment/test_b0_m3_human_decision_end_to_end.py) · [43 项逐项映射](shadow-loop-verification-20261126/m3-e2e-43-item-mapping.md) · [实测记录](../reviews/m3-f3-decoupled-install-20261125.md) · [测试手册](../../tests/README.md#m3-service-装配与整体不变量验收) · [正式收口计划](q60-formal-20261125/closure-install-plan.md) | 把诊断起库替换为已验收正式安装与原生发布链，保持原 43 个用例和所有表/writer/sequence、证据及禁止写尝试断言；独立进程只读复核，保存带实际安装身份的结果。 | ①②③、原 Q53/Q68/Q69/Q60 writers、M3；正式 init 同批验证 | 确认 43 项的固定集合和签收证据；需真实部署时另核 IdP 与影子目标身份 | 3–5（I） |

### 影响估算的证据差异

- `q60-formal-20261125/README.md` 与受控扩展计划记录了旧闭集反例和最初的 0010/M3 头冲突。后续 F0 显式扩展已接入 B/I 并有独立实库证据，M3 也已实证接纳真正 I。旧 `job-owner-access.sql` 实际仍被 `SHADOW_JOB_OWNER_BASELINE_DRIFT` 拒绝。新 parent-read/O15 后继的证据页只记纯单元＋架构 293 项通过、单元覆盖 69%，实库复跑当时受源码 pin 拒绝。正式读权限验收结果无法判断。[F0 扩展](../reviews/f0-explicit-extension-source-freeze-20261125.md) · [后续真实前驱](../reviews/q60-boundary-lock-witness-fix-20261125.md) · [parent-read 实测](q60-formal-20261125/parent-read-evidence.md)
- 68 张表、316 条 FK、2610 个源块是 Q60 结构闭包。v5 的 2527 是强准入根事务内活动子图验后数，闭包探针随后回滚。当前正式安装、全量实际 ACL、生产消费调用及正式 E2E 通过数量无法判断。v5 后续修复的实库定向用例仍与完整集结果分别引用。[结构说明](m3-f3-predecessor-20261125/README.md) · [正式边界](q60-formal-20261125/README.md) · [v5 封存](q60-formal-20261125/f0-provided-README.md) · [v6 前复扫](q60-formal-20261125/prescan-v6-README.md)

## 能力级隔离验证（2026-11-27）

六项能力各取端到端走通闭环的集成测试文件，在隔离 PostgreSQL 上逐组顺序实跑：通 144、失败 3、错误 0，总耗时 16884.4 秒。3 个失败节点已逐节点单独复核通过（混合批引证拒绝 735.1 秒、开仓现金键不一致拒绝 48.1 秒、受保护 Q0 原始 O20 消费恢复 304.2 秒），另补跑此前未纳入分组的「结算提交成功但确认丢失恢复」4 项通过。明细见 [能力证据矩阵](shadow-loop-verification-20261126/capability-evidence-matrix.md)。

两个失败的真实原因是本机 Docker Desktop 虚拟机时钟非单调：原生守卫要求后写行的 `recorded_at` 不早于已封存父行的 `sealed_at`，两次 `clock_timestamp()` 采样之间若发生约 0.2 秒回跳即被拒绝。`tests/integration/investment/db_clock_fixture.py` 提供有界追平等待，受保护 Q0 恢复用例已改为在 O11 封存后按终态行的 `closed_at` 等待再调 O10，连续三次通过。混合批引证拒绝与开仓现金键不一致拒绝的失败是夹具桩函数漏转发 `shared_funding` 参数与时钟等待缺失，均已修复并有通过日志。

## 依赖图

```text
业务证据
不可变数据 → 研究评估 → 确定性提案 → 模拟成交和原独立账本
     └────────────── 同一来源与批准截点 ──────────────┘
账本、估值及费用 → 同口径结算指标 / Q53 → Q68 / Q69 / Q60 → M3 人工动作与只读核验

正式交付
真实 F0 I + 独立 M3 → A 运行闭包 ─┐
        └────────→ B 权威与目录 ─┴→ F 正式安装器 → G 三项安装验收 ─┬→ H 正式 init
E 业务证据和夹具盘点 ────────────────────────────────────────────┴→ I 43 项迁移
C O20 生产 caller → D F4-b 实际装配 ────────────────────────────────────┐
H、I 及 E 的分项缺口 ───────────────────────────────────────────────────┴→ J 影子同库签收
```

**关键路径**为真实 I＋M3 上闭合 Q60 资产与权限 → 正式安装器与三项实库验收 → 正式 init 和 43 项原生 E2E → 与 O20 生产 caller/F4-b 汇合，完成同一隔离影子库签收。A、B 各自可先推进，若消费 owner 及受限入口裁定延后，C→D 也可能成为签收的最长前置。现有资料未把 F4-b 指定为 Q60 安装三项验收的前置。[Q60 收口计划](q60-formal-20261125/closure-install-plan.md) · [F4-b 源码核查](f4b-production-wiring-20261125.md)

## 可并行工作包

**首批 4 包可并行**（A、B、C、E），前提是按下列写集划分且各自使用独立测试环境。写集是规划建议，实际派工需取得相应 owner 授权并核对其他会话的文件所有权。PG 独占指各包自己的实例、authority anchor、卷/网络及输出路径，共用测试集群时串行。公用 README、运行入口及固定清单的更新由接手集成的单一写者归并。

| 包 | 产出及轮数（估计） | 写集与并行边界 | 独占 PG |
| --- | --- | --- | --- |
| A | **6–10**，Q60 步骤图、源码、验后器与完整运行闭包 | 负责 `utils/q60_*`、Q60 活动图/pin、相关探针的新产物。B 只读引用 A 输入，有共同 pin 时交接后串行。已有 v6 执行者持有的产物由该执行者收口 | 静态分类无需。连续/闭包探针需要真实 I 独占实例 |
| B | **3–5**，正式目录发行契约、最窄 Job/O15 读取及 ACL/角色前置 | 负责 `storage/q60_formal/parent_read.py`、独立权限清单与对应测试，F0 扩展后继如需改动由该包单写。与 A、C 源码写集可分，F0/运行图公共 pin 由 F 整合 | 真实 B/I、目录及双库回滚需要分别独占 |
| C | **3–5**，O20 生产生命周期调用方和受限消费 | 负责消费契约、受限后继入口、仓储与专项测试。A/B 的 SQL、F0 和正式目录 pin 只作为输入；需纳管的新资产移交 F/D，不并发写 `host_send_projection.py` 公共契约或启动装配 | 契约阶段无需。角色、取消、重放验收需要 |
| D | **2–4**，实际 F4-b 生产装配及四种故障 | C 冻结消费接口后接手 `startup_preparation.py`、O20 投影 Service、Host capture 装配及测试。如果涉及 C 的消费协议或 P-REAL installer，由同一写者顺序集成。可与 G 并行 | 需要独立 Host SQLite 和影子 PG |
| E | **2–3**，六项链路证据矩阵、43 项固定用例映射及生产装配差距 | 新盘点资产，读取原证据及测试夹具。测试重接由 I/J 写，和 A/B/C 的首批写集不相交 | 无需 |
| F | **3–4**，固定资产、原锁单根正式安装器及独立回执 | 负责正式 Q60 安装模块与签发后的清单。是 A/B 共同目录、依赖和摘要的汇合点，待两包冻结后串行接手。CLI runner 交 H | 需要真实 I 独占 |
| G | **3–5**，正式干净、重放、中段失败三项验证 | 负责正式安装专项测试与只读证据，对 F 的发现由 F 单独修复。三项如共用同库/anchor 依序执行，有完全隔离的实例和写路径时可独立执行 | 三项均需要 |
| H | **2–3**，真实 `dayu-cli init` 全路径 | 负责 `dayu/cli/workspace_migrations/runner.py`、插件调度和 CLI 专项测试。G 后可与 I 并行，若共用底层 fixture 以冻结版本引用，确需改动时顺序移交 | 需要从空库开始验证 |
| I | **3–5**，43 项 E2E 正式路径迁移及独立核验 | G 后接手 `test_b0_m3_human_decision_end_to_end.py` 及其 fixture/跨进程读回，不与 H 并写 runner 或共享 fixture；保持原断言集合 | 需要，另有隔离 HTTPS 测试 IdP |
| J | **2–4**，合并六能力、O20、正式 init 与 M3 的同一影子实例验收 | 负责最终验收证据、首租户装配及经批准的部署记录。D、H、I 汇合后进行，功能回修归原包，公用 README 最终由单一写者核对 | 需要最终隔离影子实例及独立只读观察连接 |

各包轮数合计 29–48。若同库闭包增加新类别或出现需独立裁定的资产，按首错、阻断与未尝试计数重新估算。
