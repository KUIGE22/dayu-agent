# 混排原生提案、双调用实付和 V9 签名恢复

2026-11-19。实施草案，待独立审查和接受。全程合成研究结果、行情、成交、账单及签名，使用独占 PostgreSQL 和既有原写入入口。

## 精确基线与接受边界

`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/M1-Worker-Peer-Veto-Signed-Actual-worktree-20261119` 的干净 HEAD `7f79895abdb52ed4d3e65a416b668204682de5e2`，tree `3dea209a997f9fc3a6fe3b82fc050bd9346fbf5d`。直接父提交 `69a796267d464bbca256f03ff02154bb160b2944`（tree `0c9d2b2ef0402b1c39942dff5e259a4c43bfece8`）已接受 M1 Worker/VETO 桥。该子提交仅加入其独立复审文件。旧 M1 原生回执 SHA-256 `c12843ee9515f55ca9d2408f3837cc61f37fe55048ca763f268564093efb10d3`。[接受回执](m1-worker-peer-veto-signed-actual-native.EYGLwE/validation-receipt-20261119.json)

原 `citation-rejected-buy-outcome` 在独立 PostgreSQL 通过，已含原 R21 → 两条真实 Worker 续接 → O29/C0/O27 → 原生 BUY/SELL → 同截点 MAX/PENDING → V7 原应用及签名恢复。既往原始回执 SHA-256 `79504dc28a6d105d950c14af7bf035f1f74b5bb0c92485ebb40679d0f3e117fd`，日志 SHA-256 `94d748833d5b438a1d4df9c559de7f49ae3c77ed2f52459b1ed0b37aaddadb3c`，762.69s。[旧混排回执](shadow-three-cli-cold-start-x2tdbm6s/receipt.json)

在确切 `7f79895a` 上，原单调用 ACTUAL `[signed-decrease]` 与原 V9 `[stop-before-sample]` 分别在独占库通过，13.48s、36.73s，零 skip。基线运行回执 SHA-256 `acdaf7ff68bc17a5356c6adc71f13010c575cb5f81fe84ae7d33891b8d3b5bfe`。[基线回执](native-mixed-actual-v9-baseline.pFHJQX/validation-receipt-20261119.json)

新增同库用例将冻结 R21 的真实 Worker 两条结果、原生提案、实际模拟成交、两条原生账单、V9 和签名恢复串起来。续接仍消费已提交的合成 C1，PRIMARY Host 生产者需另过 G2/G4 和启动准入。R21 Q07 与已完成的 M1 S3 Q07 保持各自原合约。后者不能直替 O16 因其单成员市场工件与规范指纹校验。详见 SHA-256 `d595c7ce187c6e5363fa87b9c4edb60eea3ce328e26bb3730c638a0dc1da3921` 的只读核对。[路径核对](next-native-mixed-actual-v9-audit-20261119.md)

## 允许修改

只改下表八个已有路径。保持既有入口与调用的默认行为。验证末尾重查只读清单。保留原 SQL/迁移、权限授予、原生产写入入口、旧合成配置版本和现有 M1 路径。允许有参数的独立只读 SQL 断言，业务写入仍由原角色和原入口执行。没有授权新增生产入口、DDL、SQL 候选文件或 fixture 写入者。

## 工作步骤

1. 在 `test_b0_o26_eligible_preproposal_sources.py` 原参数化列表增加 `citation-rejected-buy-outcome-actual-v9`。fixture 与现有 citation 分支一样为 `installed_research_pg`。两者继续同样使用 R21、原输入和两个公开 research CLI 续接。新 mode 归一到旧 `rejected-buy-outcome` 档，在调用层传明确 `actual_v9: bool = False`，仅新 mode 为 true，复用模式名称、时间、经济和失败探针。两个 PRIMARY 分别在各自实际 Q12 上提交原 O01。一笔 BUY 引用错误得到 `assessment_citation_invalid` 和原 O29 fallback，另一笔 SELL 经验证通过返回 `VALIDATED/USABLE/REJECT`，其原 Q39 是 A1/A2 O29 `RISK_REDUCING` 输入。沿 `_MATERIALIZE_O29`、`_BUILD_MIXED_PROPOSAL`、`_SEAL_MIXED_PROPOSAL`、`_MATERIALIZE_O27` 和既有实际受限 execution/settlement CLI 原路径。Q0 原独立 baseline，保留两侧实际成交、Q74 前驱、O44 先于 Q15 CAS 及 H/M/L 原保护。新路径把二者的合成 C1 usage 通过已审 `o10_buy_veto_assessed_cost_fixture._complete_reject_outcome` 固定为 COMPLETE，复用 `_P09_COMPLETE_COUNTS=(200,100,20,25,15)`，评估载荷与引用语义不变。保留 each source Job/receipt、Q29/Q31/Q34/Q39、O29 三臂等值/哈希结果，供后续只读联合核验。旧 mode 保持 UNAVAILABLE C1 usage 与 MAX/PENDING。
2. 独立策略在首次 Q02 出版前固定。新 mode 通过 `_stage_preproposal`、`usd._commit_policy` 与 `publish_buy_genesis_profile` 传 keyword-only `brief_threshold_rules`，缺省为 `None` 并保持原字节。新模式在 `_configuration` 中将同一份未经改动的 `(test_b0_human_brief_policy._RULES[0],)` 作为序列投影，同时写入 THRESHOLD `threshold_policy_body.rules` 及 BRIEF `brief_policy_body.threshold_rules`。两个组件在首次 Q02 注册和发布前形成相同规范规则数组。完整原规则为 ordinal 0、`ABOVE_MIN_COST`、`STOP/COST`、`COST_SET_TOTAL_MINOR` / `ALL_ARM_AND_SHARED_POOL`、`AT_LEAST`、`I38_MINOR=1`、缺失 `PAUSE`。两个组件原有规则数组均为空。原 Genesis8 v5b `install.sql:553` 与语义 v4 `install.sql:209` 都逐字比对两处数组的规范字节。除该规则数组外，两个组件保留全部既有字段。沿 Genesis8 真实注册和发布、O02 真实授权接入、O08 原生 seal/回读，不调用旧直接改策略行的 `_prepare_policy`。保持原 `REQUIRE_ACTUAL_ALWAYS`、独立账本门槛 `LEDGER_CUT_REPLAY_EXACT`、既有最小样本/epoch/recovery 政策和 `security_audit_receipt_required=false`。按两条固定 Q02 工件 locator 独立核验完整封存的 THRESHOLD 和 BRIEF 组件规范字节及各自嵌套规范文档。逐字比较规则数组并确认与固定原规则相等。分别计算 THRESHOLD 文档的 `DAYU_SHADOW_THRESHOLD_POLICY_SEMANTIC_V1` 域 SHA-256 与 BRIEF 文档的原始 SHA-256，另外核对各 envelope 原始摘要。确认保留的 O08 原封存收据及 Q09 行、首批和最终 Q53/Q68 使用相同完整策略键与摘要。V9 结果由冻结事实计算，两笔 charge 沿已有 signed-decrease 独立实例固定为 3 minor，调整 -1，规则和账单不随预想 verdict 修改。
3. `_verify_mixed_research_cost` 延用原 `guarded_hold=True` 实际调用，确认恰好两个合格 Q12、两个 PRIMARY 和两条原 OBSERVED C1 Q32。每入参完整绑真实 Q29/Q31/O01 的 usage 以及独立 provider account、budget account、hold 和 provider operation。每库仅装一次已存在的 `billing.install_sent_cost_fixture`、`_install_original_budget_guards`、`_install_writers`、`complete._install_estimate_lane`、`actual._install_actual_lane`、`_install_cost_cut_owners`，复用原已绑定预算上的 `_record_initial_hold`、原 OBSERVED Q32 读源和同实验 `knowledge._ensure`。不要重复调用为单次研究准备并安装 DDL 的 `_prepare_p09_complete`。使用原受限 SYSTEM O31 PENDING gen1、原 O32 ESTIMATE v1、独立实际账单 reviewer、原 IMPORT/MATCH gen2 和原 ACTUAL O32 v2。按原 unit ordinal 依次对每调用完整执行 ESTIMATE 4 → ACTUAL 3/−1，随后处理下一调用。原 ESTIMATE 的计量证明复用 `_decimal_estimate` 和 `writers._check_bill`。同一次独立读库验证原 Q86 从 genesis 0 连续到 1 ESTIMATE(BUY)、2 ACTUAL(BUY)、3 ESTIMATE(SELL)、4 ACTUAL(SELL)，每一条保存实际 Q52 版本、内容、commit 及 prior 三元键；原 Q87 终态指向 4。分清 Q52 同调用版本前驱与 Q86 实验全局提交前驱。保持原受限 app 对 O31/O32/O23/O43 挂钩权限拒绝，原实际提交确认丢失注入及完全等值重放。快照验证收费未改写经济账本。
4. 在 `test_b0_staged_billing_actual._advance_actual` 仅增加可选关键字作用域 `scope_budget_snapshot: bool = False`。保留原 O31 和 O32 入口、角色和原完整租户 `_snapshot`，以及旧默认检查。新模式对完整的 before/after 快照分区，Q26 以 tenant/account/version/period_start/period_end/currency/budget policy hash 为键，Q27/Q28 再以 reservation ID/fingerprint 和 subject ID/version/hash 为键。UUID 和已有 SQL 行 JSON 使用原表示比较，时钟解析为实际有时区 datetime 再比，不按字符串样式或前缀截断。Q26/Q27 命中各一行，Q28 精确为暂存的 HOLD、ESTIMATE 及已验证 ACTUAL 后缀。用现有 `_check_adjustment` 核对该分区，比较另一调用的账户、hold、effects 完整余集无变化。每次原操作 ACK 重放后仍检查完整租户快照与已提交 after 精确相等。现有 `_verify_cost_authority` 可在每调用 ACTUAL 后以本调用 ESTIMATE 为上一全局提交独立复算。两调用全部完成后再核对完整全局 Q86/Q87 链，避免只核对最新 head。
5. 从两条最新 Q52 v2 走原 O23 分摊，原试验的 Q0 权重逻辑和经济保持。只对新 mode 令 `_seal_mixed_cost_cut` 断言原 O43 原子发布的 Q70 两 invocation/entry、总 6 minor，Q88 读原 Q86 ordinal 4，Q71 集合逐键匹配两份生成 2 的 `BILL_LINE/ACTUAL/MATCHED`，保留原 allocation、Q52/Q86/Q87、cutoff 先后和 recompute。负证据包括没有将首代估算选进新截点，原两个估算保留可精确重放。让 `mixed_common_outcome_fixture` 的原 Q55 独立计算按新分支固定 6，旧 MAX 200/取消 100 保持。原 Q53、Q85/Q54/Q55/Q76、Q56/Q58/Q59、Q12/Q10 结果和作业恢复继续复用原入口。由 `mixed_brief_inputs_fixture` 的原 O42 对新路径验收两条 BILLING_STATUS 为真实 Q52 v2 及 Q51 gen2 行，不改变其人口和其他度量，保留 Q68/Q72 的实际 ACK 和物理版本断言。经济冻结、Q70 cut 与最终简报保持同一 experiment 完整身份、horizon、evaluation_version 和成本截点。

6. 复用 `install_mixed_billing_brief` 中现成的 V9 SQL。新分支在首条 Q53 前沿 `approve_held_buy_veto_ledger_gate_fixture` 的独立账本批准，再由已有 V9 registry reviewer 独立批准原 `test_b0_brief_precedence_publication._APPROVE`，以 `_p09_precedence_registry_manifest_v9()` 原哈希、完整同一策略和 gate review ID 为键。新 mode 只执行 V9 registry 审批与发布。V7 审批原本要求空规则数组，由原 mode 继续执行其既有审批与发布。两套 DDL 仍由同一已存在的安装器共装。普通 app 直授/直发布被原权限拒绝，错误 registry hash 和错误 Q68 target 使用原拒绝语义。沿 SYSTEM 的原 `persist_p09_brief_precedence_v9` 发布 Q69、保留真实 COMMIT ACK 丢失重放。原 V9 `[promotion-met]` 的源码已经调用同一个签名恢复 helper，固定基线 `[stop-before-sample]` 走普通确认。持久 brief 的 `algorithm_version=9`、`REVIEW_REQUIRED`、`executable/live_activation_allowed/writes_broker=false` 始终成立。
7. 在允许锁定的独立 owner 事务读取原 V9 facts、trace prefix 和 witness，查阅实际 P09 recovery。以冻结规则、原 Q70/Q72、实际终态及样本/最短观察窗独立导出 E02 输入。原标量见证为 kind `I38_MINOR`、观察 `6`、门槛 `1`，`requirement_met=true`、`pause_required=false`；原 STOP 在条件不满足才暂停。两项实际账单都无未实付限制。以现有纯 `evaluate_brief_precedence(BriefPrecedenceFacts(...))` 比对每个原 trace ordinal、condition、matched 及实际最终 verdict，保留正常 first-match 序列。无论结论是哪一种，都校验其与实测事实相符与 shadow-only。V9 `precedence_witnesses.recovery_evidence_sha256` 必须是已有三条 Q21 的真实 P09 恢复摘要。原公开应用 ACK 后，同一个 Q69 键调用原 `verify_synthetic_session_ack`，验证独立验签、签发及应用分别实际 COMMIT 丢失响应并通过独立后端恢复，三个签名决策使用各自唯一原 Q60 operation。
8. 入口捕获 CLI 库名/OID/版本与受限 app 角色独立后端，终结处分派后关闭 app/admin 已使用连接池，创建新物理后端上 PostgreSQL RR READ ONLY。保留安装四条 parent-lock policies、原经济例程和已接受 O44 的见证。最终用本评估的完整 tenant/experiment/evaluation 范围分别证明 Q53、Q68、Q69 唯一，先核 cardinality 再按完整 identity、cost cutoff、policy SHA 联接。只读比较前一项已经核实的原 V9 canonical witnesses、prefix、trace rows 与实际 Q69，不在只读事务调用会获取 row lock 的原 V9 evidence builder。沿 Q29/Q31/Q34/Q39 和首次 Worker 收据核完全留存两对 invocation，按 Q65 与两条封存 proposal-line/risk 双三元链匹配 A1/A2 原计划及实际 SELL 效果，Q0 独立；冷读已签 Q69 的完整 Q68/Q53 以及两条实际 BILL_LINE Q51/Q52、Q71/Q88、原 Q86/Q87。以完整 Q60 operation+actor、session、approval、issuer join 验收恰好一个普通确认、一个 direct session 确认、一个独立 HMAC 确认和三个不同的签名决策，匹配同一 Q53/Q68/Q69。借用 B5 已核查询形状，不导入会形成环的整个 O10 测试，也不复用单账单/单结算的 B5 复合断言。最终报告固定布尔、SHA 与 exit/count，库名及登录标识只用于断言内部。

## 代码与资料固定

### 八个改动路径

| 路径 | 基线 SHA-256 |
| --- | --- |
| `tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py` | `4fd4e24f2bde034f17b699c380610420b581223140ff937d84b5e60b3810aaa0` |
| `tests/integration/investment/o08_native_buy_genesis_profile.py` | `7d2e3cf5879056287710ee7c783fadae65c5192181b88cc64bab61ce6870f68d` |
| `tests/integration/investment/test_b0_native_o08_protected_buy_execution.py` | `57c1d4c635229a7a1f4d003b196f97d4068cdb8c8e31cacc603fb9fb85c55ced` |
| `tests/integration/investment/test_b0_staged_billing_actual.py` | `aa8d760c87d1cc7102d45ddc587e1c121bc93b0b84c18b1207964b07bb117f0b` |
| `tests/integration/investment/mixed_common_outcome_fixture.py` | `de1d8d10eddc899f69a8bed9d0c3557b094e44d6cb665e1d103be75fc8422067` |
| `tests/integration/investment/mixed_brief_inputs_fixture.py` | `012958ecb08313acd6664d5c2f5522df134a835d8750e4c97e7a34bbe05d17d5` |
| `tests/integration/investment/mixed_billing_brief_fixture.py` | `f1c3fd8861a3e4594e04048b57073b5c6abe2c2edfbbb2bf3b035b2ae1282ba0` |
| `tests/README.md` | `00ca43807910796581919a8712660f6fde7a8d1918fd2b2a57c07514764ea53b` |

### 只读权威来源

| 路径 | SHA-256 |
| --- | --- |
| `tests/integration/investment/test_b0_staged_billing_cost_writers.py` | `4ce24ff9fd554a47367a20a27502aa87c59b292e17b78b69d5af50841d6221e8` |
| `tests/integration/investment/test_b0_staged_complete_estimate.py` | `623de8987574c09e498283365f4bb90c5e529b201e0500f24c2a87d70a2df27e` |
| `tests/integration/investment/test_b0_staged_cost_cuts.py` | `289a0831f9b437b607fb4b1946511a34c9d5c7287ec1842693772558440f99f5` |
| `tests/integration/investment/test_b0_native_cost_population.py` | `eb81a68d44fc3115fb27cba24d57c952e5349a799e6f9dc4fc5ce86c08caeebb` |
| `tests/integration/investment/test_b0_nonempty_cost_knowledge.py` | `464f115ebf0b6cdba6408df42aeb74d828f19bb39f5a0410d6388016f1444445` |
| `tests/integration/investment/test_b0_human_brief_policy.py` | `38f2891193c0bf77705c0efc8311c09e92d4210a428257f5d1b437c9be25043b` |
| `tests/integration/investment/test_b0_brief_precedence_publication.py` | `36ee303869abce66ac22aaf013d517c3bde643ba5107205ed34d9d7957f38519` |
| `tests/integration/investment/test_b0_brief_precedence_evidence.py` | `0ae29601264e0a0a8eeedb7d9b9fa6c0babec3d45fd26be0bca0422b8b183132` |
| `tests/integration/investment/synthetic_brief_session_fixture.py` | `a8a1ec452a250ff2376bf17cf496fce84a4b23b077e61179d4044cd5633cc928` |
| `tests/integration/investment/o10_buy_veto_assessed_cost_fixture.py` | `b895a74f105c90a88ad4442cc7adec04091871399d2bbd125191659bb8ddbbda` |
| `tests/integration/investment/mixed_outcome_publication_fixture.py` | `8991c1e08409c2d4a3cd8be6b74a355d5575a04a89b593e20e1c5be47c6da6b9` |
| `tests/integration/investment/test_b0_shadow_research_continuation_worker.py` | `078dfd07864b40376df08e670f696b2e10640eba945e313a40c6108870e0972b` |
| `tests/integration/investment/test_b0_staged_assessment_rejection.py` | `3f5895300c48844dbd920170848418ebccadfac4c123546247e8aecc8efed4cd` |
| `tests/integration/investment/o28_research_parent.py` | `85c63d9187dd15eeb04dddc3030a7075a910f13c17acb99c588b106f274c0a88` |
| `tests/integration/investment/test_b0_p09_brief_recovery_metrics.py` | `24a6420f479edf972826f13d40b914c8350e9cb45cc5a37cdce7a41211e99892` |
| `tests/integration/investment/test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5.py` | `67847ae8b1b1562fb2c62f56232a63253cb25e98f3a5b400d71029b1f3bbbbb8` |
| `tests/integration/investment/test_b0_o10_buy_veto_population.py` | `7b6e8a0641ac55bd16f764cb425acdceb56dad63013907ec2f4dd863f7528ea0` |
| `tests/integration/investment/o08_policy_artifact_fixture.py` | `95e7792e3b741a2605aaabe222f9763b1f2e395368139cb6920f59b24ef76bf1` |
| `docs/plans/shadow-execution-owner-20261114/o16-baseline-unit-sources.sql` | `545818fb6490448535b32f8bb4c4e1c5fc9f38df1693ec490cc7a786020aa22a` |
| `docs/plans/shadow-execution-owner-20261114/o29-eligible-treatment.sql` | `aa67343d5b6b95d07051d4fa939e35d3c8606bb007e47d0af1710e884510dc0b` |
| `docs/plans/shadow-execution-owner-20261114/o26-mixed-proposal.sql` | `51f7c9a016b38d9261d14b3d65d719016bbe3806e1aa3d5055cc53ebfad28a9d` |
| `docs/plans/shadow-execution-owner-20261114/buy-mixed-execution.sql` | `0a996e51618e5911722fe607cd5d0737e0662fe9f464b56809077dd87c2c2018` |
| `docs/plans/shadow-execution-owner-20261114/sell-mixed-execution.sql` | `84dbaac985fc106d5688583c456a2b349cf8a8047e843d3cd2ae75ca18a25560` |
| `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-publication.sql` | `018001d3bff1ed323be23f9258ee5db9276b9304361b499fdaedddf0728e3ea3` |
| `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-evidence.sql` | `a5efd70c9af25494dabff1dea07cc683306dcea602164c3660275ad897644ddf` |
| `docs/plans/shadow-execution-owner-20261114/p09-mixed-billing-brief.sql` | `867eb58cb834e15b9fd3fbed1aa95cf9527ae48b42001e773abd0f6e8641c4a4` |
| `docs/plans/shadow-execution-owner-20261114/human-brief-thresholds.sql` | `f0c76831ee862c39fb68b8b92248becdc83c3473ac2b6898b74357cf4caf2e3d` |
| `docs/plans/shadow-execution-owner-20261114/staged-o08-policy-source.sql` | `110ef7b04d7ed22bdd9fea12fca559a6e7c90e6e3f1d867ce54e59cdf3f83465` |
| `docs/plans/shadow-execution-owner-20261114/staged-o31-provider-billing-conflict.sql` | `a69bf6561765528b48ffab509b2e615cdacd73838256dd95d0ee03bc32cb8844` |
| `docs/plans/shadow-execution-owner-20261114/staged-o32-cost-guards.sql` | `12aea2ee3a3888527316db67441e660a5f94b7c1ab6eb5a22a75c5a534c7e95a` |
| `docs/plans/shadow-execution-owner-20261114/staged-o32-invocation-cost.sql` | `590a0ebd56c4887a916b10a54964b72003249b1f7117ac34b95c1393493e13d6` |
| `docs/plans/shadow-execution-owner-20261114/staged-o32-billing-actual.sql` | `13a767a820c1fe83e7f2748b1f44e8be655bb07096132bc8a12e9ffc772e9832` |
| `dayu/investment/domain/human_decision_precedence.py` | `b9ea265c03e64f4103b1e69cc37bb107819c3143eeee54b1a52add52786abda8` |
| `utils/install_shadow_research_staging.py` | `6af89ed6a7a2e146e6f3fc82d72fb379184ce51f3afa85fa72ede8b9647622ba` |
| `docs/reviews/code-review-20261119-m1-worker-peer-veto-signed-actual.md` | `59a4a528e8a6c1a45ff06cfb9d4ee9b6c376f938f7feb8aff01e1fdf6b93d7b3` |
| `tests/integration/investment/o08_genesis8_coinstall.py` | `ab7840e435a78c23ae900b3a9afa4ce01fd35de8c849070b7c7d91e05b7fbaf1` |
| `tests/integration/investment/test_b0_genesis8_q09.py` | `27790ae14cbab6435b94dfd0ce8328f1f524a83b7d28f63b11d8c0b0fbbb0f58` |
| `tests/integration/investment/test_b0_shadow_policy_full34.py` | `7249626fcdd6aaf13166f87b37e8f1fabc3bbd2f1630bc427a761df5c2446088` |
| `../full88-genesis8-native-initial-positive-fixture-v7b-stage-20261028/positive-config.json` | `507cdac368f8e20dc92d57980a5c398e76d274154236c4973fe18dde55bf6162` |
| `../full88-M1-genesis-eight-policy-components-SQL-v5b-stage-20261028/install.sql` | `26acb3d1d74e8519251795a36884c56d42e1a137ee150b9e69d8a058e8211529` |
| `../full88-M1-NEW-policy-semantic-digests-SQL-v4-stage-20261027/install.sql` | `026d84a0715830c1d8a59e06ad0ca3b52645852489d58e9f28adaf61c1e36ab9` |
| `../full88-M1-NEW-threshold-policy-closed-context-SQL-v3-stage-20261027/install.sql` | `4df6a36642489401f19cb50841a4422c3e8c060e867d2660ea9f48062a84dd92` |
| `../full88-M1-bootstrap-genesis-registry-SQL-v4-stage-20261027/install.sql` | `dfb3e2c4032599bb4bf455b4e6216796e032586c476e901ca4ce2ad9072afaf9` |

## 验收与回执

1. 独立计划审查通过后建立新隔离工作树，绑定确切 HEAD/tree、审查过的计划 SHA、唯一八路径修改及其候选 SHA。先运行 `git diff --check`、七个 Python 路径 Ruff、Pyright 以 `--pythonpath "$PWD/.venv/bin/python"` 指定解释器，以及下面恰好四个 pytest collect-only 节点。旧路径默认启用原作用域和原 V7，逐条确认固定的源/安装顺序未变。记录所有 read-only pins 前后相同。
2. Native runner 遵循已现场验证的 `native-mixed-actual-v9-baseline.pFHJQX/run-native.sh` SHA-256 `42ddef9be0c5c047833452b36e23efd082a9e9f6babc3c0746e8593031f6011b`。新的独占 Colima/VZ Docker 连接用固定本地 base.raw.gz SHA-512 `32242674b046b5057e60c4aba334b51e3665f05412cda89ed081cc2de153ae5c41f6b105b5c442cbe48d78e2cc21e9ba1950e406b6fb4fc2fd1dd2259240abbd`，启动 `--arch aarch64 --vm-type vz --runtime docker --activate=false --template=false --binfmt=false --mount none --disk-image "$base_image" --cpus 2 --memory 6 --disk 20`。复用固定 OCI tar SHA-256 `2ef55953b5604dcd9864784a7a15449a7f4be07d52c3405f7554f47775add4bd`、`postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`、Linux ARM64 PostgreSQL 16.14。验证显式 context/socket、无宿主共享挂载、无继承项目数据库/安装 DSN。设置固定 archive root，保留已审基础归档、bootstrap、original395、CLI 安装包与内嵌 SQL SHA 算法。用 owner-only host case root。每组前后核对候选字节和专属网络、容器、卷基线。只清理本次自有资源。
3. 使用 `.venv/bin/python -B -m pytest --no-cov -p no:cacheprovider -vv --basetemp "$case_root"` 先运行新 mixed node，再运行原 mixed、单调用 ACTUAL 和原 V9 各一条。四节点各用独立空集群，四通过零 skip。保留现有七分钟下一开盘约束，若实盘模拟时序竞争要先保留确切时间证据并定向复审，不放宽旧用例、deadline 或引擎边界。stdout 和证据不打印凭据、签名原文或动态动作主键。
4. 通过后固定收据包含候选/计划/运行归档的摘要、精确节点、退出状态和运行时长。每个证据位由对应确切断言支持。关键位为 `same_cli_database`、`worker_reject_sell_and_independent_fallback_buy`、`native_o29_c0_o27_effects`、`two_actual_budget_deltas_and_full_q86_chain`、`same_cut_q53_q68_two_actual_bills`、`v9_rule_unchanged_and_e02_concordant`、`same_q69_signed_q60_cold_read`、`owned_cleanup`。独立代码及原生证据审核 H/M/L 关闭后才接受。

```text
tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py::test_o16_assembles_market_evidence_for_complete_mixed_cohort[citation-rejected-buy-outcome-actual-v9]
tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py::test_o16_assembles_market_evidence_for_complete_mixed_cohort[citation-rejected-buy-outcome]
tests/integration/investment/test_b0_staged_billing_actual.py::test_staged_provider_actual_keeps_estimate_and_applies_only_signed_difference[signed-decrease]
tests/integration/investment/test_b0_brief_precedence_publication.py::test_native_precedence_publication_and_application_ack[stop-before-sample]
```
