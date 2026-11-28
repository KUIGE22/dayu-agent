# M3 人工决策 43 项固定用例映射

本文件把 `tests/integration/investment/test_b0_m3_human_decision_end_to_end.py` 的 43 项用例逐项列出并分组，说明每组覆盖的不变量，以及切到正式安装时仍缺的装配。

采集口径：

```text
python -m pytest tests/integration/investment/test_b0_m3_human_decision_end_to_end.py --collect-only -q -m integration
========================= 43 tests collected =========================
```

## 分组

| 组 | 用例 | 项数 | 覆盖的不变量 |
| --- | --- | ---: | --- |
| 三动作精确重放与原始字节 | `test_three_actions_exact_replay_cross_process_and_original_bytes[ACCEPT_SHADOW_RECOMMENDATION / REJECT / DEFER]` | 3 | 三类动作均落为持久事实，跨进程按原字节精确重放 |
| 目标缺失与摘要漂移写前拒绝 | `test_exact_target_missing_or_digest_drift_rejected_before_all_writes[brief / brief_version / brief_hash / input / input_version / input_hash × register / record]` | 12 | 六类目标定位任一缺失或摘要漂移时，在全部写入前拒绝 |
| Q60 后装不重装 M3 | `test_q60_installed_later_allows_real_decision_without_m3_reinstall` | 1 | 先装 M3 后装 Q60 后仍可做真决定，无需重装 M3 |
| 重验对话 | `test_reverify_pending_operation_remains_recordable[same-assertion / new-challenge / expired-session]` | 3 | 待重验操作在三种重验输入下都保持可记录 |
| 持久事实恢复 | `test_new_process_recovers_and_records_persisted_fact_without_reverification`、`test_same_assertion_reverse_verification_completion_returns_original_fact`、`test_old_challenge_cannot_replace_newer_opposite_decision` | 3 | 新进程无需重验即可记录已持久事实；反向完成返回原事实；旧挑战不能覆盖更新的相反决定 |
| 漂移与跨租户零写 | `test_drift_and_cross_tenant_are_rejected_with_zero_original_writes[tenant / operation / action / brief_hash / subject / authority / policy / evidence / authenticated / verified / expires]` | 11 | 任一身份或证据字段漂移、跨租户时拒绝，且原表零写入 |
| 提交未知恢复 | `test_actual_commit_unknown_recovers_original_without_reissuing_session` | 1 | 提交结果未知时恢复原事实，不重发会话 |
| 撤销 | `test_revocation_before_action_denies_after_action_retains_history[session / mapping × True / False]` | 4 | 动作前撤销即拒绝；动作后撤销保留历史 |
| 冲突与越权签名 | `test_old_ordinary_acknowledgement_conflicts_with_new_human_action`、`test_idp_revoked_assertion_cannot_become_a_registered_session`、`test_valid_signed_foreign_tenant_challenge_cannot_cross_owner_mapping` | 3 | 旧普通 ACK 与新人工动作冲突；IdP 已撤销断言不能登记会话；外租户签名挑战不能越 owner 映射 |
| 受限写拒绝 | `test_agent_app_and_system_cannot_directly_write_human_evidence[dayu_platform_app / dayu_platform_system_executor]` | 2 | 应用与系统执行角色都不能直接写人工证据表 |

合计 43 项。

## 当前装配依赖

- 这 43 项复用诊断父链起库，安装链路与不变量说明见 `tests/README.md` 的「M3 service 装配与整体不变量验收」一节。
- 数据库为隔离 PostgreSQL 16.14 容器，清理只按 owner label `dayu-slice11.owner`。
- 全程 shadow-only：不接真实资金、不接券商下单。

## 切到正式安装还缺什么

- 把诊断起库替换为已验收的正式安装与原生发布链，同时保持这 43 项用例、全部表/writer/sequence、证据断言及禁止写尝试断言不变。
- 独立进程只读复核，保存带实际安装身份的结果。
- 依赖：Q60 三项正式验收（干净、重放、中段失败）、原 Q53/Q68/Q69/Q60 writers、M3 同批验证、正式 init；需要真实部署时另核 IdP 与影子目标身份。
- 三项正式验收目前均未开始，`manifest.json` 标志为 false；Q60 预检持续以 `Q60_EXECUTOR_UNRESOLVED_BUNDLE` 拒绝，`installable` 不可能置真。

对应工作计划见 `docs/plans/project-status-20261126.md` 的「43 项原生 E2E 切换正式安装」行与工作包 I。
