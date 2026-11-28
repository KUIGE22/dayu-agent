# O16 R3 运行权限补充独立计划审查

**结论 PASS，开放 H/M/L 为 0/0/0。** 此结论适用于下列精确计划和 ACL 清单，放行这个范围的实现。安装后的实物目录、原生锁和无写约束、O16 完整交易及重放仍须执行验收。

| 核验对象 | 身份 |
|---|---|
| R1/R2 验收文档所在基线 | Git HEAD `5216dc403dc615a70302bacf7e7711e4be26922c`，tree `cfc1b38480b6e2c3c2527a735b85d8b579fc2170` |
| R3 计划 | SHA-256 `9a0eb6e0015a974859d49508bd76ffcc8611eed75c162ed2c209b0adcaa5d289` |
| R3 精确 ACL 清单 | SHA-256 `eb6fefa40aebde1a3f960aa67b2a95aa1824847670ed4454526b81251f9dca71` |
| PostgreSQL 16.14 权限前像 | SHA-256 `2743886307a29ec45ccc66863e2b11ea5d053fac4ab9b35f3cfcc10f6eff1b86` |

## 实际依赖与权限范围

- 首轮隔离用例在开仓合成数据准备期间经原 `_ledger_original_relations_v2` 和 typed posting 校验触发 Q16 读权限错误。冻结原 O16 开仓读链继而实际执行 Q15/Q16/Q17 的 `SELECT ... FOR UPDATE`，并由原 C13 人口读取对 Q13 执行 `SELECT b.* ... FOR UPDATE`。这两条路径决定本次所需列和锁权限。探针在隔离库完成 12 项原 SQL 与两份新增 SQL 的编译并回滚，给出原有效授权前像。 [缺权现场](attempt.Rwzp4q/pytest.log) · [隔离目录探针日志](privilege-probe/pytest.log)
- 对照 `pg_attribute` 和 effective privileges 逐列重算，Q13 缺 24/32 个 SELECT，Q15 缺 29/29 个，Q16 缺 46/46 个，Q17 已有 56/56 个并仅补上锁列。总计 100 条物理列 ACL 行变化。变化集合中只有 Q13 的 `input_row_version` 和 Q17 的 `row_version` 原 ACL 非 NULL，原项分别为 `w/postgres`、`r/postgres`。Q13 原锁列权限足够。Q15/Q16/Q17 原 function owner 没有任何 UPDATE 列，三表均为 ENABLE/FORCE RLS 且前像仅有原 `tenant_isolation` 策略。Q10/Q12 现有锁权限及 Q19/Q20、Q74、effect 原读权限足够。 [精确 ACL 清单](o16-runtime-plan-r3-acl.md) · [目录实物前像](privilege-probe/physical-privileges.json)
- 三条只锁策略采用 PostgreSQL restrictive UPDATE 策略，与原租户谓词求交集。只为 Q15/Q16/Q17 原当前行锁各补一个 `UPDATE(row_version)`，`WITH CHECK (false)` 拒绝包括等值赋值的实际 UPDATE。新增 SELECT 逐列固定；其他关系、函数、原业务写角色、原权限及已有策略均按冻结身份查验。 [R3 装配与权限设计](o16-runtime-plan-r3.md#精确增量及装配)

## 实施验收

1. 在真实隔离 RR 物理连接上，以原 function owner 和确有数据的合成租户执行三表实际全行锁，并以隔离控制连接确认排他性。等值及改变 `row_version` 分别用 savepoint 捕获拒绝，须证实 SQL 已通过列授权并由 RLS 拒写，比较原业务全行与 `xmin`。分别验证异租户或缺会话上下文无法锁到受保护行、未授权角色与运行登录无法直连读锁或调用原 materializer。使用同一持久安装权限执行真实 O16 原入口，验证 O44 祖先、经济头和 Q15/Q16/Q17 行状态。准备合成数据若用临时权限，须在正式入口运行前验证原 ACL 已恢复。
2. 对实际部署后的全部变更比对精确允许清单，实证三条策略的表、命令 `w`、restrictive 标志、角色、`USING`、`WITH CHECK`。旧目录反投影按精确前后像恢复 NULL、ACL 元素及数组顺序，除 runtime 预期增量外逐项使用原 serializer 重算。只读重入验证当前实物，同时验证拒绝缺失列 grant 或错误策略的状态，以及 R21/Q0 相容和实际发布下代 Q0。
3. 首次原生三臂 Q22/Q23 与双 Q02、跨连接历史重建、人口分支、受限重放和真实 COMMIT 后 ACK 丢失仍按 R1/R2 验收。后续混合案例保持实际同 cohort O15/O44 后推及原业务权威。 [R3 原生放行条件](o16-runtime-plan-r3.md#原生放行)

本次依据冻结源码、实物探针输出和已发生的原生缺权日志完成独立计划审查。没有运行或修改 VM、业务数据库及跟踪文件。
