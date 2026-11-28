# B1 原生验收所用的前驱

待独立复核。针对已接受计划（55c9d93db87bd773704ee602e96cc2b3dd219a2eeaf8de8e865096fc744905d2）第 9、64 行，B1 的实际安装入口沿用原 O20 独占发行夹具。下表是拟执行的事务顺序，实际提交、目录与登录证据须在单独 PostgreSQL GO 后采集。

|顺序|实际提交及可核来源|
|---|---|
|1|原 `shadow_v6_candidate_pg` 新建专属 PG16.14 cluster/数据库。按 `_shadow_v6_database` 的既有事务边界装原 bootstrap、original395、七份原 v6 SQL 与原 job-owner-access 候选。bootstrap 和 original395 经原 AUTOCOMMIT 调用执行各自事务，七份 v6 与候选在同一 admin.begin 中提交。真实 app 登录按原 fixture 配置。|
|2|原 `_install_predecessors(admin)` 顺序调用：确认（Q77 编码及 O15 确认，一事务）、dispatch（一事务）、claim（一事务），最后同一事务安装原 research routines/父行锁权限、research owner coinstall、sent cost fixture。以各函数真正引用的原字节及固定摘要为准。|
|3|沿原 `_seed_case` 取得真实合成 BOUND 父件。原 `_install_issuer(admin)` 在一笔事务先调 `install_no_send_writers` 安装原预算/调用/关闭守卫、writer、O20/O32，再安装原 issuer。以原真实受限 app 的发行成功并独立冷读 Q29/ARC/Q30 验证来源；用新连接核造册后才允许 B1 新 DDL 单独提交。|
|4|B1 前置冷读要核 actual cluster/DB/installer 身份与事务条件、原 NOLOGIN owner 与成员、原 app/audit/SYSTEM 关系、发行及 reconcile 的签名/owner/配置/函数体摘要/有效 ACL、原 ctx/锁所需权限、Q29/Q30 实际 ENABLE ALWAYS 和 guard 身份、ct_q029_transition_evidence_exact 缺席。新增 B1 后比较原关系、约束、policy、trigger、列级权限、函数 ACL 与 OID，并独立核新角色及新目录。|

**90 个历史源的保护。** R1 原 source-freeze.json（57dc538600773a14e7e5ce2fe33bc7f36131235387f199c9eb2ef9716a07b696）固定 90 个源路径、顺序与摘要。执行前后逐项复算，单列为历史源字节观测。独立完整 O16 D.2 的 `install-assets-a2-v2.json` 有 90 步，前三项为 verify（original395、O15 确认、已有 config binder），剩余 87 项为 apply。B1 可单列在本数据库独立采集、对象和字段匹配的 verify 项目录证据，标注所测签名、OID、定义或权限及来源，未逐项实测的标明未测。目录见证只归其实际覆盖项。禁止把 90 个文件摘要、局部冷读或已安装的特定函数称作“90 项原生共装通过”，禁止重放已有裸 CREATE 或用 IF NOT EXISTS 收养。

完整 O16/cohort 前驱与 D.2 的 90 步安装仍由后继独立门验收。原 `utils.install_shadow_o16_runtime.install_shadow_o16_runtime` 要求 Q0/cohort 等实际前驱，原 `utils.install_shadow_o16_mixed_runtime.install_shadow_o16_mixed_runtime` 依 D.1 及本库身份核验并按原 3 verify/87 apply 装配。B1 不调用上述完整装配。原计划的表、权限、两 reader、13 条安全诊断及锁/登录实测矩阵均沿用 R1。本澄清为计划补充，当前只具静态证据。

## 冻结来源

- `tests/integration/investment/test_b0_shadow_execution_v6_boundary.py` SHA-256 `8268fc168917965ca87735390c7837f805075eeaf25f05f4751e3b92766d9980`。
- `tests/integration/investment/test_b0_staged_o20_issue_send_authority.py` SHA-256 `d1d89eecda48fdc8c8e93eddfa3e81ad378164eaada231b138890d473f936b86`。
- `tests/integration/investment/test_b0_staged_o15_t1_confirmation.py` SHA-256 `2afaf70741d78d6263312158a0cfe74ac5e62c515748d9daeb7503200fce618f`。
- `tests/integration/investment/test_b0_staged_o15_t1_dispatch.py` SHA-256 `2a0400bc464966e976dd99c5b506a8ea5b9c33198c90e75f1eac77fc3bf89bd1`。
- `tests/integration/investment/test_b0_settlement_job_claim_admission.py` SHA-256 `0276f3b23a55b9b2b8d44df945b3d206b8a6f4e9d5c55fc21a42b4e064656a87`。
- `tests/integration/investment/o28_research_parent.py` SHA-256 `85c63d9187dd15eeb04dddc3030a7075a910f13c17acb99c588b106f274c0a88`。
- `tests/integration/investment/test_b0_staged_o15_research_owner_coinstall.py` SHA-256 `a586258ef15a5e2aeacc6b674a1d9ceca9b0563a65dd41d86a807a04cc6bd5d3`。
- `tests/integration/investment/test_b0_provider_operation_c1_compat.py` SHA-256 `a2524bec780dbae4dcf0613bd702b48054c0459c2941729a64bec97ddee23c3a`。
- `tests/integration/investment/test_b0_staged_no_send_cost.py` SHA-256 `ad9231cea59d0c0ffd98978853305cdb7b8c5aedfd1baddd4683c0168c5671a4`。
- `docs/plans/shadow-execution-owner-20261114/staged-o15-q77-request-codecs.sql` SHA-256 `73c19363ab22d8714298f2ef32031e1eee76b40c27233b67983a64fff5ae29dd`。
- `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-confirmation.sql` SHA-256 `4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6`。
- `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-dispatch.sql` SHA-256 `859c0d50fee4b71f9378c2a9d42c310f3fcd69ab3e528009e9d83d5ee57d4f33`。
- `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-claim.sql` SHA-256 `311c072fbf2e1265ffa6f2b71367414b684a5365be58390eb3927eff44f3d236`。
- `docs/plans/shadow-execution-owner-20261114/staged-o15-research-owner-coinstall.sql` SHA-256 `6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa`。
- `docs/plans/shadow-execution-owner-20261114/staged-o20-no-send-close.sql` SHA-256 `54f7c9d305da10429e1cef3241a65a056672ba59b515c38d7f33ecd8a1a37d9e`。
- `docs/plans/shadow-execution-owner-20261114/staged-o20-issue-send-authority.sql` SHA-256 `4c5a285a932e64377ac7520332f0d615439bfda86711a84c56052940e7f52d84`。
- `docs/plans/shadow-execution-owner-20261114/job-owner-access.sql` SHA-256 `bece54368c933f5a45e44006da18b03427466834a43ae845b8a5478e17809f65`。
- `dayu/investment/storage/sql/shadow_o16/d2/install-assets-a2-v2.json` SHA-256 `90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673`。
- `utils/install_shadow_o16_runtime.py` SHA-256 `324fdf18df34ae4ce4a074b7af7c4721dc2aeb2a0c1a368f24dbd1eef416c374`。
- `utils/install_shadow_o16_mixed_runtime.py` SHA-256 `4890c8e3fe7a0516f01aeefc2bc1a8737273526fe26caa765dcd562d0a9e61b0`。

原 bootstrap SHA-256 `9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6`，original395 SHA-256 `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`。原 v6 七文件的逐件摘要固定于上列 shadow_v6 源的 _V6_PINS。
