# M1 封存证据经研究 Worker 驱动双臂 VETO、实付与签名恢复

2026-11-19。实施计划草案，待前置兼容修复正式接受、重新绑定并独立审查。

## 当前证据与范围

调查基线为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/B5-Signed-Settled-Actual-Research-CLI-worktree-20261119` 的干净 HEAD `bbac139192980286e77a81ec08a87d4d675c02ce`，tree `6a634c350046da11fa64c8f8a4d2cd31b66f1615`。另一个工作单元在 `M1-B5-Protected-Buy-Fix-worktree-20261119` 验证两处测试兼容修复，候选补丁 SHA-256 `8cfe8ac9ea758fdff4fd5d04c6dd05875753ed130d066588cb545231688eb5ec`。一处使历史 M1/O08 夹具替身接受 B5 已添加的 `research_installed=False`，继续检查同一引擎和已装配边界。另一处把已批准签名会话 owner 在 `_authorize_human_action_v1` 上的既有 EXECUTE 授权列入旧测试目录比较的固定增量。两处均为测试代码，兼容候选正在独立 PostgreSQL 重验。原失败日志 `m1-b5-current-parent-and-worker-native.cctApr/original-m1-protected-buy.log` SHA-256 `687cf99b43975da25b45d4b8821a9837afdc2433c36eb852e8142a400e0ef254`，实际已通过 M1 导入、捕获和 Q0 成交装配，到同行夹具因关键字不匹配失败。此计划不重复修复。接受前置提交后须记录实际 HEAD、tree、相对 `bbac139` 完整 diff 和兼容测试回执。只接受这两处测试源码变更和已审复审文档。前置运行验收完成后复核下表全部固定字节，由独立 reviewer 重新绑定新工作树才能修改。

已验收的 B5 O10 同库节点使用真实研究安装 CLI、实际 O15 SETTLED、ACTUAL 与签名 Q60。它的 SYNTHETIC 研究回执仍经旧测试辅助直接投影 Q31/Q34/Q37/Q39。现有 M1 节点通过固定 M1 迁移、原 S3 捕获和原始不可变证据束，首条 Q12 已索引实际 Q07。该路径的研究端也是上述直接投影。新增节点把这一个确定的研究前驱切换到真实公开 Worker。保留旧 M1 与原 O08 用例默认路径。

现有混排 `citation-rejected-buy-outcome` 已有真实工作进程的 VALIDATED REJECT → O29 RISK_REDUCING → C0/O27 → A1/A2 SELL → 原结算、同窗口 MAX/PENDING → P09 V7 签名 Q60。该路径的 BUY 使用另一条真实 OUTPUT_REJECTED 后退输入。O16 的 `_read_staged_o16_unit_sources_v1` 固定要求唯一 R21 close 工件以及 O16 专属的 Q07/Q08 前像，不能把 M1 S3 束当作该字段的直接替换。V9 的政策判定能覆盖所有账单 ACTUAL/MATCHED。其 `REQUIRE_ACTUAL_ALWAYS` 路径需要预先确定、独立审查的非空阈值规则，不能借直接显示 V7 的账单暂停。混排 all-ACTUAL 和 M1 → 实际研究影响的 BUY/SELL 成交保留为后续独立工作。本单元在同一单元证明 Q0 原生独立交易，A1/A2 决定真实后果为 VETO 后无委托。

## 变更边界

仅四个允许路径。全程使用合成文件、行情、C1 模型返回和账单，实际使用现有 M1、公开研究续接进程、受限应用与 SYSTEM 入口。不调用模型网络或生产数据。

| 文件 | 预期基线 SHA-256 |
| --- | --- |
| `tests/integration/investment/o08_native_buy_assessed_peers.py` | `408a969c83b157971842b460b926e5c89cf59afc3b5f4a0d3c37d5691aa74bce` |
| `tests/integration/investment/test_b0_native_o08_assessed_buy_veto.py` | `218d4f64492a7de3462fc5d7521db403f83d17741c1d19ad0b551b3d196dfd44` |
| `tests/integration/investment/test_b0_staged_assessment_rejection.py` | `f99fc6993e57313fd63e543f3c4f5d085ec87b0070701e7ea3f51a4d32a8abb9` |
| `tests/README.md` | `7c92311d8487406a3af6ca985d867e3c76729518f0a3d14d5b0ab509921e109c` |

## 实施

1. 增加精确节点 `test_native_m1_research_worker_drives_peer_veto_and_signed_actual`。复用 `contextmanager(v6._shadow_v6_database)(codec._pinned(v6._CANDIDATE, v6._CANDIDATE_SHA), install_platform=bootstrap_m1_protected_buy_database)` 和现有 `_run_assessed_buy`，后者加关键字 `research_worker_workspace: Path | None = None`。新节点传同一 `tmp_path` 下两个独立子目录用于 M1 捕获和 Worker。要求 Worker 参数只有 M1 模式才能使用，其余调用原默认行为。顺序沿先真实 M1 0008 和 B0 父链、原 BUY 装配、独立 M1 Alembic 0009–0018 和冻结捕获桥，再由原 M1 捕获子进程提交后读回 Q07。保留错证券 Q07 不能进入本 Q12 的原有负例，与 Q12 和经济初态为零的已存断言。首次 Q12 固定真实捕获的同租户、同证券、完整 Q07 键，保留 Q02/Q07/Q08/M1 winner JSON、xmin、ctid 的前像。
2. `install_native_buy_assessed_peers(conn, *, research_worker: bool = False)` 在新模式按现有 C13 → 原研究 Job 例程 → 受限研究 owner 共装 → 计费与 O28 装配，仅一次调用现有 `test_b0_staged_assessment_rejection.install_assessment_rejection(conn)`，用其固定 SQL 加 Q31、O34 读和接受/拒绝函数。现有原结算装配已安装 O15 确认、dispatch、claim。此库是 M1 迁移桥接库，沿用已有受限 app 和 `staged_system_engine(admin)`，无需再次调用研究安装 CLI；公开研究 Worker CLI 仍应启动。保留兼容修复后的 `installed(existing, research_installed=False)` 替身及原三项 fixture monkeypatch。遇到重复 SQL 或 catalog 不符时留存固定例程名、源及 ACL，回到计划审查，禁止临时扩大角色或降级到直接投影。
3. `test_b0_staged_assessment_rejection.commit_research_source` 添加可空的 keyword-only `read_assessment_context: Callable[[Connection, Row], tuple[AssessmentExpectedContext, Row]] | None = None`。默认仍调用 `research._read_assessment_context(conn, scope, expected_market)`。自定义读必须与 `expected_market is None` 成对，通过 `read_native_buy_m1_assessment_context` 从已存 Q12/Q07 和真实 M1 S1/S2 重新核验原物理字节和 locator。原生产 O34 source SQL 读取 SEALED Q02 的完整 Q07/Q08 成员键，对 M1 S3 工件不要求 INLINE。原 accepted SQL 绑定两个已经注册的实验臂，后续适配的槽仍可在现有位置首次写入。Q12 须仍 `ELIGIBLE`、row version 1，且首次评估写入发生在原 Job deadline 前。
4. 在 `prepare_native_buy_assessed_peers(..., research_worker_workspace: Path | None = None)` 中复用现有 `veto.prepare_peer_no_effect` 的 `prepare_assessment` 接口，新增一个测试辅助返回 `RetainedPeerAssessment(binding, result, resolution, raw)`。Q0 的原实际 ADMISSION/FILL 必须先已提交，保留原 scope 读回；在完整同单元范围证明 Q31/Q34/Q37/Q39 初始为零。用受限 app 和原角色调用 `commit_research_source(..., payload_case=AssessmentDecisionV1.REJECT, read_assessment_context=read_native_buy_m1_assessment_context, build_outcome=o10_buy_veto_assessed_cost_fixture._complete_reject_outcome)`。原辅助用既有 `_P09_COMPLETE_COUNTS` 生成 C1 COMPLETE，沿真实 Job、ARC、Q29 和 O01 提交唯一合成结果。原辅助已核验 O01 前受限读拒绝。再次由只读连接确认 Q31/Q39 与该源 Job 的续接回执仍为零，且首次 Q13 为 MATERIALIZING/0。保持该 Job 的异常、读回与原 deadline 约束。
5. 仅经 `run_research_cli_continuation_job(admin, app, executor, keys, workspace)` 启动 `python -m dayu platform worker --queue shadow-research` 并轮询、正常退出。其应用与 SYSTEM 登录来自同一 admin URL，只传入现有受限子进程环境。保留真实源 Job/C1 result/correlation 身份和业务时间。Worker 续接回执必须恰好一条且成功，`rejection_code is None`。把回执的 `source_job_id`、`result_id`、`binding_id` 和 `assessment_execution_evidence_id` 作为 UUID 文本解析，核对 `source_job_id` 为原 Job。Q31 三元组 `(result_id,result_version,result_sha256)` 必须与受限 `read_assessment(executor, keys)`、按原 Q29 全键读出的唯一原生 Q31 全行相同。Q39 的 `(binding_id,binding_sha256)` 和 Q34 的 `(assessment_execution_evidence_id,evidence_sha256)` 分别与同一回执各自字段相同，并经完整 Q29/Q31、Q39/Q34/Q37 和原 M1 Q07 父键联接。独立计算 `sha256(raw)`，须同时匹配受限读取结果的 `raw_result_sha256`、持久 Q34 的同列及用原 C1/O01 读回字节计算的 SHA-256。回执的 `result_sha256` 对应 Q31 持久结果摘要，`raw_result_sha256` 由上述独立来源核验。断言 `VALIDATED / USABLE / assessment_present=true`，原解析结果为 `ParsedAgentAssessmentV1` 且决策是 `REJECT`。以完整评估父键读取全部 Q38，要求实际行数等于解析引用数及 Q37 `expected_citation_count`，且大于零。以 citation ordinal、bundle item ordinal、artifact ID/version/SHA 和目标构成完整键集合，与解析引用逐条映射后的集合完全相等。每条再按完整 Q07/Q08 键和 `item_sha256` 匹配原 M1 封存成员。引用负例从真实上下文对同载荷替换单个 citation 摘要，原 parser 应报 `CITATION_INVALID`；经受限 SYSTEM 对实际 Q31/Q29 和虚假 replay SHA 运行已有 `_ACCEPTED` 负探针应返回原 `23514`，普通 app 对该入口为 `42501`。负例后通过只读事务核对原 Q39 未改变且仅一条成功续接。既有原跨臂键替换拒绝继续使用。
6. 沿同一成功 Q31 调用原 `test_b0_staged_complete_estimate._prepare_p09_complete`，复用实际 O01 的 OBSERVED C1 I/O、合成预算前驱、原 Q32 编解码及既有冻结安装；Q31 已由 Worker 提交，此测试前驱在独立随后事务准备。核对原 Q31 的 `generic_envelope_sha256`、`usage_observation_sha256` 和原字节均来自同一早先 O01。提交后调用 `test_b0_staged_cost_cuts._commit_p09_initial_estimate`，沿原两个独立 SYSTEM 角色写 O31 PENDING 及 O32 ESTIMATE v1，断言 4 minor、调整 0；用 `_decimal_estimate` 独立复算。将该 Q52 而非前驱调用行装入现有 peer 结果。后续 `outcomes._seal_assessed_common_cut` 复用 `seal_o10_buy_veto_assessed_cost` 和 `_advance_actual`，沿原 O31/O32 生成第二代 MATCHED 账单、Q52 v2 ACTUAL 3 minor、调整 -1，再由原 Q35/Q36 分摊、O43 封存 Q70/Q71/Q88。同一 PRIMARY 与实际账单匹配哈希延续至 Q53/Q68，不使用新计费辅助写入 Q52。
7. 保留同项目原确定性 allocation/treatment 与 C0 预测/摘要构造器，复用现有测试投影 Q40/Q41/Q42 和物理父键断言。A1/A2 必须从步骤 5 回读的同一个 Q39 入 reducer，计算目标仍为各臂当前持仓 10、原因 VETO，原风险接受 delta 0。复用原回读从完整 Q39/Q34/Q37 重算并复核每臂输出摘要，以及原 O28 无经济效果终态和原资金、LOT、账本前像不变。额外显示同一基线的活动目标与 VETO 目标不同，且 Q0 已早于 Worker 完成模型独立的原 BUY 并经真实 O15 SETTLED。保持 O44 在原 Q15 CAS 前的现有顺序。旧夹具用现有测试载体持久化确定性 Q40/Q41/Q42，新增用例不声明已由一条真实 O26 service 调用写这些行。
8. 按原 O11 / O10 / O09 和市场窗继续 REALIZED/同窗成本、Q53、Q68 和含同一真实原事故见证的 V4 Q69。保留原普通应用 ACK 和 HMAC 签发＋应用真实 COMMIT 回执丢失恢复、三个签名决策。使用 `_seal_assessed_common_cut` 已返回的 `keys,written`，新节点完成后关闭 app/admin 池，从全新 PostgreSQL 物理后端开启 RR READ ONLY。比对初始和最终库名、OID、server version 160014及后端变化，运行原 `outcomes._assert_coinstalled_business_chain(conn, keys, written)`，并独立复核 M1 实体前像完整未变，唯一 Q07→Q29/Q31→Worker Q39→A1/A2 Q40/Q41/Q42→原两条 O28 终态，Q0 独立 SETTLED。Q68/Q69/原 Q60 回读沿原全键和 actor。保留 M1 既有全行/目录断言以及原结算装配的原例程定义检查。

## 冻结来源

M1 归档工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/M1-O07-Sealed-Readback-worktree-20261114` 只读使用，HEAD `539d23859a21ce81830e10dec0e37e8c5ce8dd43`，tree `16d480a79d44d0adf27cc2b3f64aaf7104cd7450`，Git 状态为空。M1 的 `m1_protected_buy_coinstall` 继续验证内部 SQL 源和共装后摘录摘要。Python 依赖使用本地隔离目录。核对 `m1-b5-current-parent-and-worker-native.cctApr/m1-deps.sha256` 自身的 SHA-256 `7ca8ca6ad94f7bbcfa422397c0e1b749deae11490e6283e5ac7d47eb7374201e` 及其中所有依赖文件实际字节，再通过 `DAYU_M1_TEST_DEPENDENCIES` 传入原 M1 子进程。

| 只读源码 | SHA-256 |
| --- | --- |
| `tests/integration/investment/m1_protected_buy_source_fixture.py` | `d7a2ca2cb09fd469cc316e06db1973866d4a40a60dbfd5f6daf2e201ce269dfb` |
| `tests/integration/investment/m1_protected_buy_coinstall.py` | `8a5a6470c3b60483c788bd67d3ab58aac42e943cc98e1186c429e440276ac3ad` |
| `tests/integration/investment/fixtures/m1_source_capture_child.py` | `7b19fe706852a37fcd27d0375fd8c531bc8da704f0ab32bb164516279898d1d6` |
| `tests/integration/investment/o08_native_buy_m1_assessment_fixture.py` | `13a82f7e5c42f83eae8923c2bfcba918b99c5cbfb10e180e29d015400a45b76e` |
| `tests/integration/investment/o08_native_buy_settlement_fixture.py` | `e92a458548bfa2ecd136d7667fad82c42e0ed85bbe513de874359b7098c4d96c` |
| `tests/integration/investment/o28_research_parent.py` | `85c63d9187dd15eeb04dddc3030a7075a910f13c17acb99c588b106f274c0a88` |
| `tests/integration/investment/test_b0_shadow_research_continuation_worker.py` | `078dfd07864b40376df08e670f696b2e10640eba945e313a40c6108870e0972b` |
| `tests/integration/investment/test_b0_staged_o15_research_owner_coinstall.py` | `a586258ef15a5e2aeacc6b674a1d9ceca9b0563a65dd41d86a807a04cc6bd5d3` |
| `tests/integration/investment/test_b0_staged_complete_estimate.py` | `623de8987574c09e498283365f4bb90c5e529b201e0500f24c2a87d70a2df27e` |
| `tests/integration/investment/test_b0_staged_billing_cost_writers.py` | `4ce24ff9fd554a47367a20a27502aa87c59b292e17b78b69d5af50841d6221e8` |
| `tests/integration/investment/test_b0_staged_billing_actual.py` | `aa8d760c87d1cc7102d45ddc587e1c121bc93b0b84c18b1207964b07bb117f0b` |
| `tests/integration/investment/test_b0_staged_cost_cuts.py` | `289a0831f9b437b607fb4b1946511a34c9d5c7287ec1842693772558440f99f5` |
| `tests/integration/investment/test_b0_native_treatment_lineage.py` | `0338be6c449d2755acfdd1f7175542092f00897dd315da71cd550d4993bcb45c` |
| `tests/integration/investment/test_b0_same_unit_peer_veto.py` | `1e822bb9fdcb0cc818220a44d0f8e3bc92af56471d67b0bd5b069f3f8fb28d31` |
| `tests/integration/investment/test_b0_buy_fill_review_same_cut.py` | `1e35fb4b14f2f6da4a7c7c950f30510560fe3d44dfe38bba33285f0e397e28dc` |
| `tests/integration/investment/o10_buy_veto_assessed_cost_fixture.py` | `b895a74f105c90a88ad4442cc7adec04091871399d2bbd125191659bb8ddbbda` |
| `tests/integration/investment/test_b0_o10_buy_veto_population.py` | `7b6e8a0641ac55bd16f764cb425acdceb56dad63013907ec2f4dd863f7528ea0` |
| `tests/integration/investment/held_buy_veto_human_ack_fixture.py` | `c038723e6cccff0902e27790768237dc720bb2f527a7c0ed729aa76458fae488` |
| `tests/integration/investment/test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5.py` | `67847ae8b1b1562fb2c62f56232a63253cb25e98f3a5b400d71029b1f3bbbbb8` |
| `dayu/services/shadow_research_continuation.py` | `6cb73ecdd47599986f6713b2649832832393b24f3b6e966ae3be118d19454a5f` |
| `dayu/investment/storage/postgres_research_assessments.py` | `41a1ab1bb30600cceb76475dbf1d933aadd7e8331e482a9b27e1fac1f8145bb9` |
| `docs/plans/shadow-execution-owner-20261114/staged-o15-research-owner-coinstall.sql` | `6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa` |
| `docs/plans/shadow-execution-owner-20261114/staged-o30-committed-research-result.sql` | `89875e7773953f833927211edf03fb1bc4496103c8c79230da0ecf3b87671189` |
| `docs/plans/shadow-execution-owner-20261114/staged-o34-assessment-source.sql` | `bd35df6636ee864b52c3864dd2c8716cddde2e86ca9aaee34439582322054fd7` |
| `docs/plans/shadow-execution-owner-20261114/staged-o34-o25-empty-assessment-rejection.sql` | `2f5ec444ce4c9a79ba829fe3123b5631283abe82492433c919f213a7e0f7a53e` |
| `docs/plans/shadow-execution-owner-20261114/staged-o34-accepted-assessment.sql` | `f7fb2ac184be230e5c4d677d1bcc59904e35ad6984c6d5282f4ca83274bf6bcc` |
| `docs/plans/shadow-execution-owner-20261114/o16-baseline-unit-sources.sql` | `545818fb6490448535b32f8bb4c4e1c5fc9f38df1693ec490cc7a786020aa22a` |
| `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-publication.sql` | `018001d3bff1ed323be23f9258ee5db9276b9304361b499fdaedddf0728e3ea3` |
| `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-evidence.sql` | `a5efd70c9af25494dabff1dea07cc683306dcea602164c3660275ad897644ddf` |

## 运行与回执

1. 新的独占分支绑定已接受基线、计划 SHA、M1 root 和完整固定清单。只修改上述四路径。先跑 `git diff --check`、三个 Python 路径 Ruff、`.venv/bin/pyright --pythonpath "$PWD/.venv/bin/python"`，以及下列四个精确节点 collect-only。
2. 总控沿已核 M1 兼容运行器配置，原运行器 `m1-b5-current-parent-and-worker-native.cctApr/run-native.sh` SHA-256 `f67c026ced6edaf763784043a28db07e3aae1a2355fe2a7a3a751106906c2955`。新的专用 Colima/Docker profile 使用固定缓存 base.raw.gz SHA-512 `32242674b046b5057e60c4aba334b51e3665f05412cda89ed081cc2de153ae5c41f6b105b5c442cbe48d78e2cc21e9ba1950e406b6fb4fc2fd1dd2259240abbd`，`--runtime docker --arch aarch64 --vm-type vz --activate=false --template=false --binfmt=false --mount none --disk-image "$image_base" --cpus 2 --memory 6 --disk 20`。载入固定 PostgreSQL OCI tar SHA-256 `2ef55953b5604dcd9864784a7a15449a7f4be07d52c3405f7554f47775add4bd`，精确 Linux ARM64 image `postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`，16.14。使用确认的 Docker context 和本次自己的网络、容器、卷与主机 owner-only case 目录。清除继承数据库 DSN，绑定 `DAYU_O44_ARCHIVE_ROOT` 项目固定归档，验证无宿主共享挂载。沿兼容运行保留 M1 依赖目录与固定归档 SHA。每组前后检查工作树、M1 root、运行归档及资源基线。清理专属资源。
3. `.venv/bin/python -B -m pytest --no-cov -p no:cacheprovider -vv --basetemp "$case_root"` 先跑新节点再运行其余原节点，每个使用其独立空合成 PostgreSQL 库。要求四通过、零 skip。保留 `_SETTLEMENT_LEAD` 与到期检查。Worker timeout 沿现有 helper，若遇实际到期竞争，先保留相位与 PostgreSQL 时间证据再审是否仅需新测试调整其合成 lead，禁止改变生产和既有回归时钟。
4. 新节点跨相位固定布尔收据来自精确断言通过，包括 `m1_winner_first_q12_and_unchanged`、`one_public_worker_validated_q39`、`wrong_evidence_rejected`、`both_peer_veto_original_o28`、`independent_q0_original_settled`、`same_q31_actual_cut`、`same_signed_q69_q60_cold_read`、`same_database_identity_and_cleanup`。初始与最终库身份、限制性凭证、原 O15/O44 顺序以及每一关联键在断言内部比较。公开交付只含冻结摘要、精确节点、结果、固定布尔和耗时。独立代码审查清零后才接受。整个结果仍限合成影子路径和既有测试投影范围。

```text
tests/integration/investment/test_b0_native_o08_assessed_buy_veto.py::test_native_m1_research_worker_drives_peer_veto_and_signed_actual
tests/integration/investment/test_b0_native_o08_assessed_buy_veto.py::test_native_m1_capture_is_first_q12_source_for_protected_buy_and_human_ack
tests/integration/investment/test_b0_native_o08_assessed_buy_veto.py::test_native_o08_buy_t1_assesses_three_arms_and_retains_human_ack
tests/integration/investment/test_b0_shadow_research_continuation_worker.py::test_cli_shadow_research_worker_starts_on_fresh_isolated_database[valid-assessment]
```
