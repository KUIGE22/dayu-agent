# O16 三臂产品运行边界独立计划复核

复核时间 2026-11-20 06:25:12 CST。计划 SHA-256 `428fdb1a29736acf6fc73d67aedec9fcc975b3e9ee5762fba811c9866eb8f666`。隔离树 clean HEAD `dfc768b1b6f4837f0715b714bef6b4d327883578`、tree `350cc9bc70cd5fcb12f613fc543f270024c92ec1`。结论 **FAIL**，开放 H/M/L **0/3/0**。仅复核磁盘源码、计划与已有原生测试，无 VM、数据库或源码写入。[被审计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/runtime-frontier.md>)

## M1 · 已审批源缺少可执行安装前驱

第 13、31 行同时要求拒绝 research-only 库、从原路径得到已审批数据、不运行 pytest 装配。实际产品研究安装器的 53 条 SQL 无 O02/O08/Genesis8、C13 守卫和 R21 审批写入。真实正例由 `_stage_preproposal` 调用测试 `install_genesis8_for_protected_buy`、`o02._install` 和 Q11/Q12/Q14 守卫安装。Genesis8 此处切片并改写历史函数/授权。R21 两张表只授予 function owner 查询，已找到的审批写入由测试 admin 直接 INSERT。无法从当前可执行产品入口建立第 31 行要求的全套前驱。[真实研究安装器](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/utils/install_shadow_research_staging.py:144>) [测试装配入口](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py:515>) [Genesis8 共装](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/o08_genesis8_coinstall.py:258>) [R21 审批写入](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/o16_r21_mark_fixture.py:183>)

先审定独立前驱安装与审批输入边界，冻结安装身份、顺序及物理验收，或先交付只读前驱判定。可用确切授权 reviewer 提交合成记录。原 fixture 的物理证据可作对照，不能把其装配写入转当已验收产品部署。

## M2 · R21 缺价与混合正例 HOLD 语义冲突

第 31 行要求 R21 absence 对应 HOLD。原 O16 对合格单元前收盘非 SELECTED 报 `23514/O16_BASELINE_REFERENCE_UNAVAILABLE`。原正例第三行 HOLD 由 `UNIT_INELIGIBLE` 产生，reference 为 NONE。正例应沿用不合格单元，另以覆盖完整且确实缺价的合格单元验证原拒绝和零变化。原 SQL 不需改动。[原 O16 分支](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/o16-baseline-materialization.sql:430>) [原正例](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py:3978>)

## M3 · 推进后回读必须冻结物理路径和真实推进证据

第 26–31 行要求推进后恢复。引用的 COMMIT-ACK oracle 在 fresh backend 验证 Q22/Q23/Q02，同时明确经济表保持原样。原 O16 会重验 C13 和当前 Q15 OPEN/head=1，原 C13 retained reader 也含 FOR UPDATE。应按受限 tenant 和完整 experiment/C13 键独立选出原三条 SEALED Q22，再用原 V2 函数验证完整连续 Q23。按 Q22 的原 baseline-input Q02 指针及 canonical document 内的 `own_economic_capture` 完整身份回读同次 capture，核原 bytes、producer receipt/hash 及 tenant、arm、portfolio 和 head。冷读不得碰会锁行的 C13 reader 或当前经济重算。[原 ACK 证据](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py:3948>) [C13 锁](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/o26-eligible-population-source.sql:69>) [原持久 capture 指针](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/o16-baseline-input-document.sql:93>)

验收须由产品入口形成 O16 后，经已接受的真实 O15 推进 Q15 并观察 O44/Q74，再由 fresh 受限 RR READ ONLY 客户端取得同一旧回执和原字节。禁止用测试直接改 head 代替真推进。若未知 COMMIT 仍在完成，fresh RR 可先观察零条，同键写随后可能遇到唯一或序列化冲突。计划应冻结该分支与普通业务拒绝的区别，以及下一次独立冷读的结果规则。

## 可保留边界

专用 SECURITY DEFINER 聚合门、审批 LOGIN OID/name/tenant、独立 EXECUTE、原 RLS 和两个窄 writer 的方向可保留。新门在转交旧 character 参数前独立核原文本 lowerhex64，避免先 cast 截断。部署复验原 O15 body、O44 successor 身份、append/planner owner/ACL，并保留 O44 append 在 Q15 UPDATE 前。当前 V9 catalog oracle 可作对应证据，产品 O16 安装和授权仍未通过原生验收。[原 O15/O44 比对](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py:1488>)
