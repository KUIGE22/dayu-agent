# P2 实装 R21 审批、O16 三臂发布和历史回读

## 起点与交付

隔离工作树 /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119，分支 codex/primary-host-v3-runtime-slot-20261119。规划时 HEAD 是 P1 计划提交 9fa5e879a3d2a626fe44f1e663c3a07af223eb75。实际 P1 冻结树 69c36b89d25cef30a7d68ef1601191bfbe8014c9 的隔离 PostgreSQL 验收通过，installer SHA-256 66801c9bcb8253d31b65cb354fdaa033ff3b75c274a1fd1a9101ccda83412af6，Genesis8 helper SHA-256 f200e35f788b4706b8012bc961f2465c60ffb0f0e9fc6de0e2aa0b70e7d0014b，验收 dcc122c245e85e14a277d1c9381639555f01f5b44e4074475c2cc37cbb549119。P1 正在补原 Q02–Q14 关系策略与 ACL 验证。以上是规划依据，实施前 controller 另绑已接受的 P1 commit、tree 和 exact manifest，确认经验证的源与接口无语义偏离。P1 原实际安装输出有序 SHA 886968348931bada7ac1bb7ed1cbcf052c15086198fc9690f74a0b619e9078cd。承接已审 `docs/reviews/shadow-o16-prerequisite-20261120/runtime-prerequisite-plan.md` 第二节。

交付一条已有真 W01、QP、C13 和开仓状态的专用合成 cohort 路径。原 P1 安装后，真实安装原 O16 源，实际独立租户审核登录写原 R21 审批，独立租户运行登录发起三臂原发布并取得可恢复的持久回执。实际授权 BUY/结算续办及 O44 将同一 Q15 推进后，重启 O16 读端仍能得到原回执。第一写入单元 **P2a** 同时交付原十四项、R21 授权与实际审批命令；**P2b** 交付受限 O16 运行门、冷读与同 cohort 真实 O15 推进联合验收。保留原 53 项、P1 输入、O15/O44 和十四项原 SQL 字节。

## P2a 原十四项及持久审批

`utils/install_shadow_o16_cohort.py` 复用原可信源读取、有序哈希、专用库检查和迁移锁。入口 `python -B -m utils.install_shadow_o16_cohort --database NAME --archive-root PATH --tenant-id UUID --r21-reviewer LOGIN --o16-runner LOGIN`。DSN 来自 `DAYU_SHADOW_O16_COHORT_INSTALL_DSN`，成功只返回版本和有序安装 SHA。两个 LOGIN 是独立预配凭据的实际数据库登录，必须不同。使用同一明确目标库的实际 install 登录，沿 P1 的 RC/origin/UTC/零 temp/无 SET ROLE 检查。拿原迁移锁后、首个 DDL 前核实原 P1 安装标记和目录，保留原 F0 锁及 O15/O44 保护例程物理前像。检测已存在不完整 P2 新对象则拒绝。工作树源码验 SHA 后在同一事务执行以下十四项，使用原 `_NO_PARAMETERS`，再执行 `dayu/investment/storage/sql/shadow_o16/cohort_authorization_v1.sql`。生产不 import tests；原十四项沿用 `test_b0_o26_eligible_preproposal_sources.py::_PINS`，路径前缀 `docs/plans/shadow-execution-owner-20261114/`。

| 文件 | SHA-256 |
|---|---|
| o26-eligible-population-source.sql | c53680a18588df80f2c04f69887a835e6b759ddfcdc5b00e25e39ed4dce3b5e3 |
| o26-eligible-opening-source.sql | b43dfefe7b507f34dabfa77dd7814b600d88efe2b6aeaa928139fe2462cb1ad2 |
| o26-eligible-market-source.sql | 2a3fb3173b3d17be1f4fbce7fbda937697a217d8a8ec501f2c6d0728c70903a1 |
| o16-first-opening-sources.sql | 2e25d5659695d30010cc85066721eb538eb683a438b6a46541b18400bedcd997 |
| o16-r21-valuation-source.sql | 784bf90226fe771c7148bb3e7bdfec24a787afb79c600bc59e946923c7721877 |
| o16-r21-reference-source.sql | 6d09c1b09a386e0f4a9a551847507539ca5c4890f8cdc203e69ad00e08068d96 |
| o16-r21-opening-settlement-source.sql | 8b7203cdd01b64ed633f1ce7a52267669730e86b748ead91c2ee5553d93f2d59 |
| o16-baseline-v2-content.sql | ba1095184bfa719e6202362c08d3a1351fc4635ab9a7cbc99d6cebc08b1b913b |
| o16-opening-physical-capture.sql | 893d6bd64430eeefe6a86e845024d84f4a3785c0153af6b00a0b1e3d1b581fa9 |
| o16-economic-capture-publication.sql | 70a08c081db27af84dad9a3ef4ce5e670284ffcfd03c5dda5293c9c04cf39d7d |
| o16-baseline-capture-market-context.sql | fe46949e3fe155891cfd907b9341461145047aa092caa9f33a1f43e17a7abd03 |
| o16-baseline-unit-sources.sql | 545818fb6490448535b32f8bb4c4e1c5fc9f38df1693ec490cc7a786020aa22a |
| o16-baseline-input-document.sql | d5c0531decc8622d726423f9331ab5d6a071ac22db5919f2b7eff1b4d9b79a03 |
| o16-baseline-materialization.sql | 2aec8c92efe914f278dd581fc305edee903cc9d02e1728700cab568a7746c712 |

P2 首次核对事务内 P1-only marker 并验证前驱实体。十四项会合法改变 P1 扫描范围内对象或 ACL，P2 保留原 P1 标记及原工具含义。新 `dayu_shadow_o16` schema 的版本化安装标记绑定 P1 标记、P2 实际有序源与限定目录摘要；P2 已装重入经显式只读事务验证 P1 持续保护项和 P2 精确差量。不得只信注释。核 P2 例程签名/body/执行属性/owner/ACL，两个原审批表主键/全 FK/FORCE、有原 SELECT 和新 INSERT policy、四个已装 ALWAYS immutable triggers，核原 Q02/Q22/Q23 权限与 P2 writer 及 P1 直接触及的关系；每项新增权限须对应十四项的实际 grantor/role/column/policy。读取 P1 原保护例程和 F0 关系前后应完全等于，P1 Q02–Q14 继承同一物理语义验证而只允许已验 P2 差量。为重新使用 P1 目录提取，可作窄共享，原入口仍只认 P1 默认约束。P2b 扩展时同一 installer 可原子升级经完整验证的 P2a 目录，也可在新库顺序安装两段；标记必须记录 exact revision，部分安装拒绝。

`dayu_shadow_o16` 为安装 admin 所有。P2a 只安装权限和关系。真实持久租户绑定表由安装器建/写，`(access_kind, login_oid)` 主键，记录精确 `login_name, tenant_id`，外键 `organizations.id`、要求已有活跃租户。两种 access_kind 为 `R21_REVIEW` 与 `O16_RUN`，本次各一行。FORCE RLS，原 function owner 只有窄 SELECT，业务组无表权限。创建固定 `dayu_r21_approval_executor`、`dayu_o16_cohort_executor`，NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS。仅事先配置了凭据的普通真实 LOGIN 直接入对应组，`INHERIT TRUE, SET FALSE, ADMIN FALSE`，使用驱动安全标识符引用。验证登录无其它直接组和特权，绑定真实 OID/name/tenant。外层门检查 `session_user` 和实际本数据库角色关系、无 SET ROLE、origin、zero temp。验证权限后设置原 transaction-local `app.tenant_id`。外层门为原 function owner 所有、SECURITY DEFINER、`search_path=pg_catalog,pg_temp`、row_security=on/UTC、全限定引用。两业务组仅获得各自 schema USAGE 和门 EXECUTE，P2a O16 组只有已登记身份。

新增私有 `dayu_r21_approval_writer`，只有原 `staged_r21_mark_approvals_v1` 和 `staged_r21_reference_approvals_v1` 所需列 INSERT 加同租户 INSERT policy，无 LOGIN/成员/SELECT/UPDATE/DELETE/TRUNCATE。其固定 definer DML 只授原 function owner EXECUTE，不给 REVIEW、APP、AUDIT、SYSTEM。固定插入原物理列；以数据库 `clock_timestamp()` 决定审批时刻，`GET DIAGNOSTICS ROW_COUNT` 拒绝非一行。外层 SQL API 为 `approve_r21_mark_v1(uuid,uuid,bigint,character,character,character,character)` 和 `approve_r21_prior_close_v1(uuid,uuid,bigint,character,uuid,character,character,character)`。参数依次租户、Q12 ID/version/SHA、仅 reference exact slot/NULL、审核期望三 SHA。输出批准父键四元组、approved_at 与三个实际 SHA。生产仓储 `dayu/investment/storage/postgres_shadow_o16.py` 接明确审批请求，原 DBAPI status 保留给合同测试；命令从 `DAYU_SHADOW_R21_REVIEW_DSN` 使用明确审核角色运行 `approve-mark/approve-reference`，实际 COMMIT 确认后返回。禁止将密码、原行情和原审批正文放入结果。

外层在 RR READ WRITE 从实际 tenant-scoped Q12 推导完整 SEALED Q06 或 Q05→Q03 父键，复算原 values/manifest bytes SHA；解 canonical manifest 中 market_artifact，按原完整 Q02 原 bytes、typed receipt、canonical roster 顺序复算 market SHA 和 `DAYU_STAGED_Q06_R21_SOURCE_ROSTER_V1`，与三个独立审核期待全等。原审批表中同父不存在才调用窄 INSERT，随后同事务调用原 `_read_o16_r21_valuation_marks_v1` 或 `_read_o16_r21_prior_close_v1`，完整复验一行；reader 拒绝的父、市场、覆盖、时间、币种或来源导致本次新增审批一起回滚。已存在的记录只接受同父同实际三个摘要及 reader 验证成功，原 approved_at 完全保留，零写。并行请求依赖原完整 PK/FK，无覆盖。同键重复由调用者新 RR 连接读取。

Reference 原 reader 给合格单元要求完整 scope 的真实 Q14 slot，实际候选严格一条且结果 VALUE。原 `REFERENCE_QUOTE_MISSING` 不合格单元必须传 NULL slot，原完整 coverage、资格 receipt、截点与每个记录对应验证后返回 MISSING。合格 zero-candidate 即使 coverage 完整也拒绝。价格数值 0 可以是原合法已审批市场事实；有正权重的 O16 原材料化再报 `O16_BASELINE_REFERENCE_UNAVAILABLE`。禁止推断审批、以管理员 INSERT 代替 REVIEW 或提供自选 approved_at。


## P2b 原发布和恢复

`dayu/investment/storage/sql/shadow_o16/cohort_runtime_v1.sql` 为 `dayu_o16_cohort_executor` 提供 `materialize_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)` 和相同签名 `read_cohort_v1`。固定参数为 (`tenant_id, experiment_id, experiment_version, experiment_config_sha256, decision_batch_id, decision_batch_version, decision_batch_sha256`)。使用 P2a 完全相同的 scope/角色核验；业务组不直接访问私有表或原 writer。提供单一生产仓储和同模块 `materialize/read` 命令，使用 `DAYU_SHADOW_O16_RUNTIME_DSN`。真实 RR READ WRITE 入口调用原 `_materialize_staged_o16_cohort_baselines_v1` 恰一次；保留其原 C13 和按 Q0,A1,A2 锁定 OPEN portfolio/head=1、再发布原 Q02/Q22/Q23；无新业务 DML。提交前能用同事务共享纯投影核实完整行。对外结果为从独立物理 RR READ ONLY 读到的三臂真实回执，含 Q22 全键/SHA、连续 Q23 全键/SHA 与两类 Q02 全身份和 bytes SHA；可以按应用 API 保留原 bytes 供严格复核，CLI 默认输出标识、动作和摘要。每次独立冷读新物理连接（专用 NullPool 或等价）。

冷读使用 exact 七键按原 Q10、Q13 及 C13 input state/两个保存 manifest roots 确认范围，直接读原确切三臂/组合的不可变标识和 Q22/Q23。禁用 SELECT FOR UPDATE/SHARE，不调用原 `_read_o16_baseline_cohort_v1` 等锁定 reader，不走当前经济头或重新规划。核原 Q22 对应 Q23 全家族，任何超集/半集、原 count、0..N-1 连续原顺序、原 unit/slot/eligibility shape 不符即冲突。用原 `_derive_o16_baseline_ids_v2` 和 `_derive_o16_baseline_digests_v2` 重算三臂基线 ID、Q02 输入 ID、每条和父 SHA。新查询按实际 immutable portfolio ID/version/SHA 与 RLS 过滤；持久化比较不依赖当前价格、现金或 Q15 版本。

用 Q22 exact `baseline_input_artifact_id/version/content_sha256/schema/state` 读 `investment.baseline-input-snapshot/1`。原物理 version/row_version、SEALED/INLINE/application/json、scope/tenant、profile/receipt seal time 全匹配，验证保留 canonical bytes。复用 `check_pg_retained_original_receipt_v1`、`hash_pg_retained_candidate_business_content_v1`、原 content/receipt/保留 bytes、发行 route/execution domain、source roster 和原 V2 input fingerprint 公式。原 receipt 中 OWN_CAPTURE 来源和 input document 中 `own_economic_capture` 必须同一 exact identity。用携入 producer receipt SHA 的完整身份读第二份 `investment.own-economic-capture/1` 的原回执、canonical、发行、scope、内容和 metadata。保留态开仓头序号 1 及原 Q74/资金/开仓身份要与历史行、第一份 Q02 capture_authority 相符，当前 Q15 允许大于 1。不要从当前 economic state 重构任一历史 bytes。封装私有验证器时复用原 canonical/SHA helpers，证明发行执行前像绑定了对应原请求 scope 与捕获，不因摘要局部自洽而接受错臂/错 head。

有且只有 ABSENT、FOUND、CONFLICT。按原 V2 ID 从本 cohort 三臂静态 scope 派生 expected 输入工件键；零 Q22/Q23 及零关联输入 Q02 才 ABSENT，孤儿/重复/半集/损坏皆 CONFLICT。原 own capture 可通过合法前驱独立 seal，自己不表示 baseline commit；保留并由原 writer 校验复用。有权但 scope 不存在与租户不匹配由固定拒绝返回，均不伪装 ABSENT。

生产要在第一次 materialize 前先独立 cold read。FOUND 原样返回、CONFLICT 停止、ABSENT 进原写门。明确 COMMIT 后独立冷读确认。只有 commit 边界连接状态不能确定、原写门的 scoped 40001、或该 scope 真实受保护键的 23505 是可能持久/竞争。使用 PG diagnostics 的 schema/table/constraint 证据，白名单包括原 `pk_quant_artifacts`、`pk_baseline_allocation_batches`、`uq_one_baseline_per_batch_arm_portfolio`、`pk_baseline_allocation_lines`；语句/上下文需明确属于该 cohort，否则普通拒绝。未知使原连接失效并关闭，已知失败回滚关闭。随后新物理读 FOUND 才确认。该读仍 ABSENT 时允许同 scope 严格一次重新写，随后仅再用新物理 RR READ ONLY 决定，仍空/损坏返回固定未确认或冲突。不会把普通校验失败当成该竞争路径。经 O15 推进 Q15 后重入 cold FOUND，跨进程不重走 head=1 原材料化。

## 原生验收

- P2a 从独占 PostgreSQL 16.14 运行原 53 CLI、P1 CLI、P2 CLI。通过真原 Genesis8/O02/O08 授权生产 W01/QP，以原 C13 guard 准备同租户完整 batch。合成输入使用现有 market/canonical source，抽取 `_stage_preproposal` 中已装后的 preparation，跳过其会重装 P1 的旧安装块并保持旧默认；可在隔离 fixture 中造独立合成父输入，由实际原守卫与 producer 接受。严禁旧 `approve_r21_*` 管理员 INSERT 用在新版正例。独立受限 reviewer 通过生产命令真实审批 Q06 mark/Q03 reference；不同原生连接核实际父键、批准时间及三摘要。样例用两个 eligible 报价和一个完整覆盖的原 REFERENCE_QUOTE_MISSING，核取真实 MISSING 与 eligibility receipt。
- P2a 负例覆盖 source/partial/cross-tenant 与拒绝后零写，完整同版重入与同审批重复零写，不同期望摘要拒绝，不同实际登录/OID、成员撤销、APP/AUDIT/SYSTEM、伪租户 GUC、非 RR、wrong exact slot、合格 NULL slot/完整覆盖零候选、不合格错误 coverage、真实 market bytes/roster/receipt 来源漂移。每例独立冷读保留原行与实际时间，可在合成 DB 中明确构造错父或负例事实。
- P2b 真实受限连接写同一混合 cohort，核 Q0/A1/A2 严格顺序及 W01 原顺序，三件 Q22、九条 Q23、每臂两类 Q02 和 BUY/SELL/HOLD 原 oracle。第三臂 Q23 写入前故障，无任一臂或 Q02 孤儿；合格经批准价格 0 且正权重，真实 O16 返回 O16_BASELINE_REFERENCE_UNAVAILABLE，Q02/Q22/Q23 均未发布；不合格 HOLD 是 UNIT_INELIGIBLE/reference NONE。首提真实 COMMIT 后只在目标 DBAPI 连接丢 ACK，生产仓储关旧连接并从另一物理读取得同一结果。补 scope 竞争和第一次不见 → 至多重试一次、再次不见 → 未确认。半集或篡改用本地合成测试事务独立注入，正常业务入口保持封闭。
- 同一成功 cohort 已发的 Q23 接现有真实 O26 mixed proposal/risk/成员请求 → 受保护 BUY → Q21 obligation → 原确认、due Job claim 和 `dayu-cli platform worker --queue shadow-settlement` 真 O15。复用 `test_b0_o26_eligible_preproposal_sources.py` 的 mixed lane 及 `_settle_mixed_buys` 和 `o08_native_buy_settlement_fixture.py` 的原 receipt/worker 断言，给其已经由 P2 发布的结果，不重复私有 fixture materializer。下游现有受保护合成 lane 使用已批的 exact SQL/owner/body/ACL，分清 adaptation 与原研究/P1/P2 安装；若用既有 O15 mixed effect planner，其 fixture 确切资产 SHA d3c9925cc0c309484e5aec358201216f7f053b32f0ae1a1f6799e4e1829d10ec。其余 reached 下游源与 O44 successor 由验收清单引用原 fixture pins 并在开跑前复核，不将这些部署变更藏在 P2 入口。要求物理 Q74 原经济前驱、O44 观察回执、真实 Q15 head 已推进，执行顺序是 O44 先于 CAS。拒绝用旧 O15 ACK 测试末尾手工 REVERSAL/head CAS 代替这条路。保存 O15 worker receipt，随后重启以新连接分别调用 read 和 materialize，对照结算前原三 Q22、九 Q23、两类 Q02 bytes/receipt/hash 完全一致。任何只见旧数据而未观察实际 head 推进的运行不足以验收。

写集为上述两个 SQL、installer、仓储、两个新增集成验收、README 和 tests/README；既有测试可窄抽取 preparation 和验收复用，保留旧默认并列入冻结写集。P1 若为仅共享只读目录提取而改，须维持原入口行为并单列。P2a 先形成确实能写的批准，再形成 P2b 联合回执。验收范围为已有真实父输入的本地合成 cohort；自动 cohort 输入发布、日常调度和其它 F0/B5 路径由后续证据建立。
