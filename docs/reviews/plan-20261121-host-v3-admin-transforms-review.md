# Host Store V3 三段 ADMIN 计划审查

审查时间为 2026-11-21 18:11:47 +0800。冻结计划 SHA-256 为 `49690ced96c5dde574090758b6c6f4edc060a0bc36ba5a1fa00aec5c8bc1ca2b`。基线为 `eeb9bac57eb6ea384d61c3211752f0072988454b`，树为 `17892476c87a360452bf4aacc4e25bfe0f0d36c8`。审查范围限于原 CURRENT_FIVE 库的三段私有执行、两次原生变换和独立冷恢复。[冻结计划](plan-20261121-host-v3-admin-transforms.md)

结论为 **fail，未解决 H/M/L 0/2/0**。两项都涉及可执行合同，修订计划后重审。当前生产源码未改。

## 已验证的前提

- 当前已接受的首办前驱只支持 CURRENT_FIVE，`pending_conversation_turns` 是必要表。两个变换都使用原 `pending_turn_id` 和 `resume_source_json`，并可覆盖全部 15 列的根。原 V3 目录仍含该表，因此 mask=0 可从实物前驱得到。空表和无匹配行属于 present，仍须 COMMIT 一条 NOOP 回执和一个 writer epoch。[历史前驱](../../dayu/host/host_store_legacy_rebuild.py#L249) [当前物理列](../../dayu/host/host_store_schema.py#L144)
- 旧 `concurrency_lane` 会递归重命名。新键存在时保留新值并删除旧键。剥离递归删 `max_output_tokens` 键，字符串内容和数组顺序保留。当前 preflight 对重复对象键、坏 Unicode 和非有限数已有真实校验。新 owner 须解析所有非空快照，再保留未改行原文本或规范化改动行。预期的独立结构核对应用精确标量类型和原字符串值，以免 Python 的等值规则混淆布尔与整数。[原重命名](../../dayu/cli/workspace_migrations/host_store_rename_concurrency_lane.py#L98) [原剥离](../../dayu/cli/workspace_migrations/host_store_strip_max_output_tokens.py#L96) [旧库 JSON 预检](../../dayu/host/host_store_legacy_preflight.py#L160)
- A0 原 103 键与现有 ADMIN transform 槽支持 0→1→3。静态三身份和 bitmap 先导出 M，M 入 key16 后才 seal，最后按 receipt hash 写定义元组与全列 CAS。原 INIT 的 130/320 字节和初次写入公式可保留。容量预检查须使用实际 OPEN 前缀与 PREPARE，现有首办 seed 输入只适用于首段初始条件。[原首办投影](../../dayu/packaging/host_store_v3/runtime_broker_handlers.py#L5120) [原静态变换计划](plan-20261119-host-v3-activation.md#L100)
- `_load_verified_preimage` 能在现有受持 source 上验证 C 文件、规范清单及完整原逻辑快照。它不提供全部 C 原行。另一次 C 物理读须沿用原 immutable readback，在持锁范围重核同一文件 FD 和 SHA，并保持对当前 source/fence 的锚。变换后须从 C 分别重建两个物理根并核对当前目标，不再调用旧 epoch1 目标仍等于 C 的观察器。[C 验证原实现](../../dayu/host/host_store_legacy_backup.py#L411) [旧首办冷读](../../dayu/packaging/host_store_v3/runtime_broker_handlers.py#L5354)

## M1-未修复-[中]-首办历史返回缺少供后续绑定的冻结字节

- **位置** 第 10、11、18、19 行。
- **问题类型** 恢复契约缺失。
- **当前写法** 阶段 2/3 请求 key14 承载同连接上一阶段的完整结果字节。首办历史结果包装留给新 coordinator。
- **反例** 旧父已提交阶段 1 或阶段 2 后退出。新父在阶段 1 返回历史确认，下一阶段须对其逐字绑定。旧私有 VERIFY 接口返回历史 320 字节业务结果，在内存中保存另一份 typed VERIFY settlement。两份事实都存在，但上一阶段的规范结果字节未定义。若在新连接将当前 VERIFY bytes 用于核对已持久化的下一阶段请求，会误拒绝旧连接留下的原始好记录。
- **直接证据** `_read_cutover_admin_ordinal1_committed_v1` 在 VERIFY 后返回原 `raw`，`_CutoverAdminOrdinal1AlreadyAppliedReadbackV2` 内有不同的 current capability/request、当前 defining 和原 INIT 摘要。旧入口另将 VERIFY 限为 epoch1/bitmap0。冻结计划尚未说明新 coordinator 的可重建历史输出。[首办只读返回](../../dayu/packaging/host_store_v3/runtime_broker_handlers.py#L5435) [冻结请求和结果](plan-20261121-host-v3-admin-transforms.md#L10)
- **影响** 新父可能使用互不相容的 stage hash，已成功提交的序列因此无法恢复，或只能信任请求自报摘要。
- **建议改法和验证点** 冻结 ordinal1 VERIFY 的准确返回 bytes。可显式继续使用原 320 字节并用已验证的 current typed settlement 独立绑定当前能力，或定义明确的新只读封套而保留原 130/320 字节合同。为每个历史 apply 的嵌入 prior report 与当前连接的新 prior report 分别给出来源、验证条件和冲突处理。测试由完全独立的新私有连接验证阶段 1 或阶段 2 的已提交前缀，保留旧请求字节，并验证同连接精确缓存无写。
- **修复风险** 低。
- **严重程度** 中。

## M2-未修复-[中]-现有验收不能证明已提交且确认不明的路径

- **位置** 第 18、24 行。
- **问题类型** 状态机和原生故障点。
- **当前写法** 测试 native COMMIT authorizer 拒绝和已提交后丢弃 ACK。
- **反例** 两条现有描述均可在代码从未遇到“SQLite 实际 COMMIT 已完成，但父端在结算前收不到确定结果”时通过。前者测试失败前像，后者可能从已 SETTLED 的本地缓存直接返回。真实不明态仍可能错误发下一阶段能力或重复执行。
- **直接证据** 原状态在 `COMMIT_ASSOCIATED` 后才能调用 `mark_commit_unknown`，执行器在独立观察成功后才调用 `complete_committed`。设计要求未知态仅通过新父、新私有连接和持久事实解决。[原能力结算](../../dayu/packaging/host_store_v3/runtime_broker_handlers.py#L2110) [冻结恢复测试](plan-20261121-host-v3-admin-transforms.md#L24)
- **影响** 两笔真实变换可发生重复推进，或新父无法越过已提交历史。
- **建议改法和验证点** 除真实 COMMIT 被拒外，加入真实 SQLite COMMIT 成功后、owner 完成结算前注入确认异常，使返回明确进入 UNKNOWN。由第三条原生只读连接建立确实提交的事实。旧父尝试重派发和铸造下一能力均须拒绝。新父以新连接逐段冷核，已提交步骤只返回历史，未提交步骤恰好推进一次。另外将已知成功但响应丢失的同连接精确缓存作为独立用例。
- **修复风险** 低。
- **严重程度** 中。

## 未完成的正式语义

完整 owner 仍应追踪对真实 frozen absence proof 的 `ABSENT_NO_TRANSACTION` 和 `ALREADY_APPLIED_READBACK` 分支。当前没有受支持的缺表前驱，因此此组件只验证源丢失时拒绝。正式 A1/A2 安装、完整 44 项 handler 注册、认证、对外发布与归档续接沿原计划的前置关系。本轮允许的写范围仅为此审查文件。

## R1 回写

2026-11-21 18:12:40 +0800 已在 R1 关闭 M1、M2。上方 0/2/0 保留为原计划初审记录。R1 的当前结论为 **pass，未解决 H/M/L 0/0/0**。[R1 复审](plan-20261121-host-v3-admin-transforms-r1-review.md)
