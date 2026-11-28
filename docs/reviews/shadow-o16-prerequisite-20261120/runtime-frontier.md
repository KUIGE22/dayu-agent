# 日常影子运行第一段：可安装的 O16 三臂发布

只读复核工作树 /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119，clean HEAD dfc768b1b6f4837f0715b714bef6b4d327883578，Tree 350cc9bc70cd5fcb12f613fc543f270024c92ec1。首段从已持久化且审批的同租户 W01、QP、R21、C13、原开仓父链开始。交付真实 O16 安装与受限调用，产生可独立回读的 Q0/A1/A2 三条 SEALED Q22、每臂完整 Q23，以及各臂 Q02 的开仓 capture 和 baseline input。只用合成验收。下游 O26/P09、日常采集审批及调度有各自后续接线。

## 原生产者和真缺口

当前 utils/install_shadow_research_staging.py:144 建立 F0/O01/O15/O30/O34/续接底座，53 个有序 SQL 的验收 SHA-256 是 951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac。真 V9 仍由 _stage_preproposal 和 _install_sources 装配。原 _materialize_staged_o16_cohort_baselines_v1 是 dayu_platform_function_owner 的 VOLATILE SECURITY INVOKER，已撤销 PUBLIC/app/audit/SYSTEM。V9 由 admin SET LOCAL ROLE 进入。原两个 O16 SECURITY DEFINER 写函数属于 dayu_o16_capture_writer，保护 Q02 原文、完整 Q23 和 Q22 DRAFT→SEALED。保留两者及 O15/O44 例程和 ACL 的原字节。正式设计 O16 对应 Q22/Q23 和原 draft-child/seal 边界。 [原 O16 入口](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/o16-baseline-materialization.sql:621>) [正式设计](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:2318>)

入口键精确为 tenant 和 experiment/C13 batch 两个 UUID、正 bigint version、lowerhex64 SHA 三元组。原 RR 同一快照持 Q10→Q13→Q12/Q14，保留 eligible/ineligible 全人口和三臂 slot。QP 要 exact SEALED O08、原 Q02 W01 及 unit-policy bytes/receipt/批准，证券顺序/lot size 与完整人口一致。R21 实取单独批准的 mark、前一完成 session 的 Q03/Q06 prior close 或规范 absence，绑定原 Q07/Q08 单市场工件，M1 S3 Q07 不可直替。G02 和 Q74 保持原 cash/lots/ledger manifests 与 owner。三臂均 OPEN/head ordinal1；原 O16 先锁齐三臂，再产生 capture。当前 R21 两个 approval 表有原不可变约束，V9 的测试 owner 填充合成审批；未发现产品 R21 审批写入。W01 则有已验 O02/O08 SQL intake/publish，但现有研究安装器未安装该段。只消费已有 approved 源。 [C13 原前置](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/o26-eligible-population-source.sql:32>) [W01/QP](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/o16-first-opening-sources.sql:21>) [现有 R21 审批](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/o16_r21_mark_fixture.py:20>)

## 安装

新增 utils/install_shadow_o16_cohort.py，对明确指定、专用未调度 PostgreSQL 16.14 目标使用独立安装登录、原迁移锁和同一安装事务。先验证 exact source prerequisite catalog，包括 F0/O15/O44、retained/G02/fee、Q02 原守卫和 O02/O08/Genesis8、Q07/Q08 原 guard 及 C13 父阶段。原 C13 本身检查 Q11/Q12/Q14 三个父阶段 trigger 的确切 ABI 和 body。实际 V9 前后区分 O44 原始安装与已验 successor；在已安装 successor 的目标，核对 06-O44-complete-proposed.sql SHA-256 1e03ca992ec2db4f431d9ab5941234fe034f7e8261cf6684d847c09a8abc574b 对应 routine body，验原 O15 append→Q15 UPDATE。干净 research-only baseline 缺 O08/C13 等，直接判前置不全，不运行 pytest fixture，不替换旧 writer。R21 表在审批前安装；对已完整预装、已有审批的目标仅按 exact manifest 做只读验证，不重跑 CREATE。部分/冲突部署拒绝。

铆定原十四项 _PINS 字节和顺序。前三项由 O16 直接调用，范围只纳入 O26 读取源。后三组保持既有写入限制。 [含完整 SHA-256 的原十四项清单](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py:156>)

1. o26-eligible-population-source.sql、o26-eligible-opening-source.sql、o26-eligible-market-source.sql。
2. o16-first-opening-sources.sql、o16-r21-valuation-source.sql、o16-r21-reference-source.sql、o16-r21-opening-settlement-source.sql。
3. o16-baseline-v2-content.sql、o16-opening-physical-capture.sql、o16-economic-capture-publication.sql、o16-baseline-capture-market-context.sql、o16-baseline-unit-sources.sql、o16-baseline-input-document.sql、o16-baseline-materialization.sql。

实际改动建议冻结为 companion、一个受限门 SQL、dayu/investment/storage/postgres_shadow_baselines.py、dayu/cli/commands/platform.py 和现有 parser、一个专用集成用例及相关 README。原十四项、O15/O44 原件按字节保持。安装提交前核同一管理锁，核已识别 O15/O44 body/Owner/ACL 和 F0 父锁未漂移，及新对象全部签名/权限、强制 RLS 和原 triggers。

## 调用和冷恢复

- 专用 SECURITY DEFINER 门由既有 function owner 拥有，固定 search_path、row_security、UTC。只将门 EXECUTE 给新 NOLOGIN 专用执行角色。部署绑定明确的（真实 PostgreSQL session_user OID/name、一个 tenant），映射只允许 deployment owner 批准，专用 LOGIN 不持原 owner membership、直接 DML 或广泛 SYSTEM 权力。门先核绑定、origin、零 temporary schema、RR/read-write，再设置事务本地 app.tenant_id。普通 app/audit/SYSTEM 及自设 GUC 都无法调用。
- 产品命令 dayu-cli platform shadow-baseline materialize 接专用 DSN 环境及七个 exact typed keys。存储层复用 SQLAlchemy psycopg；写门只调用原 O16 一次，真实 COMMIT 后再用独立 RR READ ONLY 参数键回读。只读门使用同一 tenant authority 和原 V2 digest、retained Q02 原 bytes/receipt，返回确切三条 SEALED Q22 身份、每臂连续 Q23 ordinal/SHA 和两件 Q02；零行才是没有持久结果，半集、重复、漂移皆冲突。禁止直接数据库篡改和把当前 portfolio 重新计算当历史证明。
- COMMIT_UNKNOWN 丢弃原连接，以新独立 RR READ ONLY 读取 exact durable 结果；没有提交、原 C13 和所有 OPEN/head1 仍成立时，才用相同 scope 进入原 materializer。原 materializer 重新提交会重算并匹配已有行；O26/O15 推进后不能用它代替历史只读。只读门不调用任何会加锁或写的旧材料化函数。

## 可验收的实际 PostgreSQL 一次

以原开仓、O02/O08、R21、C13 路径生成已审批的合成父项，真实产品安装、非 admin 专用 LOGIN 的产品 CLI 实跑。由新 backend RR READ ONLY 验三条 SEALED Q22、每臂三个连续 Q23（BUY、SELL、HOLD）、三件 Q02 capture 和三件 input，R21 absence 对应 HOLD，原经济关系和 O15/O44 原定义保持。实际最后一行触发器故障使三臂和所有 Q02 一起回滚；实际 COMMIT 后丢 ACK 从新连接回读相同 IDs、SHA、物理 bytes，重放零增行。另核伪租户/伪 GUC、直接 writer/缺 R21 审批拒绝、A2 锁前不写，以及已推进后的历史只读恢复。现有 mixed 验收函数可作独立 oracle，产品路径无 pytest。最终绑定原生 PostgreSQL 16.14、实际入口、装配 SHA 和 exact readback。 [现有原子及 ACK oracle](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py:3902>)
