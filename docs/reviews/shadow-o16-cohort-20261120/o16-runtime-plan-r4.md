# O16 R4 · 仅锁策略的分阶段授权

保持 R3 `9a0eb6e0015a974859d49508bd76ffcc8611eed75c162ed2c209b0adcaa5d289` 和精确 100 列 ACL 清单 `eb6fefa40aebde1a3f960aa67b2a95aa1824847670ed4454526b81251f9dca71`。本文补充其安装判定、首阶段验收和 D.2 必需的原写者权限过渡。基线 HEAD `5216dc403dc615a70302bacf7e7711e4be26922c` tree `cfc1b38480b6e2c3c2527a735b85d8b579fc2170`。

原 C9 `original395-native-order.sql` SHA `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e` 中，`_normal_settlement_effect_v1_internal` 在约 12986–13006 行更新 Q17，`_normal_settlement_economic_v1_internal` 在约 13109 行以同一 `dayu_platform_function_owner` 作为原 SECURITY DEFINER 执行 Q15 CAS。原 O15 调用 O44 后才执行 CAS 的顺序保留。隔离 PostgreSQL 16.14 实物前像 `privilege-probe/physical-privileges.json` SHA `2743886307a29ec45ccc66863e2b11ea5d053fac4ab9b35f3cfcc10f6eff1b86` 则证明，当前已批准 D.1 profile 下该 owner 在 Q15、Q16、Q17 均无任何 UPDATE 列。原身未来可获准写入与当前实物可执行写入是两个阶段的事实。

## D.1 · 全部仅锁

首阶段落实 R3 精确 SELECT 和单列锁所需 UPDATE，三条 `o16_opening_owner_lock_only_v1` 保持 `AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false)`。与原 FORCE tenant RLS 求交集，允许原同租户 SELECT FOR UPDATE，所有实际 UPDATE 都拒绝。安装在同一受锁事务先核 Q15/Q16/Q17 approved legacy owner 无任何现有列或表 UPDATE、原 owner 权限与原 tenant policy、原 Q15/Q16/Q17 完整目录实体、D.2 写者阶段 marker 未出现；任何差异拒绝而非覆盖。现有 O15/O44 原定义并不改动。D.1 marker 和精确逆投影验证 current lock-only 实物，不能承认写者阶段，也不能只靠配置启用与函数存在推断拥有写权。

验收以原独立 O16 登录通过原 owner 路径锁住同租户三表真实行，另一物理连接证明锁确实存在。由一次性隔离备库的窄 SECURITY DEFINER sentinel，在相同原 owner、相同实际租户和物理行下，分别以真实 O16 登录和一个不同的非特权隔离登录执行授权列的等值 UPDATE，两者都必须表现为原生 RLS 拒写。先证实相应列 ACL 已足够，区分原生 RLS 42501 和普通无授权。该探针只为验证 PostgreSQL 在真实 `session_user` 上的差别，由验收撤除并复核完整行与 xmin；正常生产入口无探针或代理。继续完成 D.1 三臂原写、冷读、ACK 恢复和既有原入口隔离。

## D.2 · 与确切原写者一同升级

真正合成混合运行的独立后续计划，在部署新增原 writer ACL 前，沿 R2 正常 mixed producer 和真实 O15 lineage 独立审查每表哪些明确受保护的原操作需要写入。冻结实际原业务登录的名称+OID、授权角色直接成员图、每表 allowed operation/columns、原函数 owner/hash/ACL、有效前后策略与真实租户，保留 O16_RUN 身份隔离。先持有 D.1 同一迁移锁和受影响物理关系锁；核准 D.1 完整目录/marker、真实账户以及所有既有原约束；按原权限完成生产者部署、真正授权原 ACL 和同步替换需要写入的仅锁策略，并原子封存新区分阶段的 marker。需要写入的某表只给已审实际原主体正面许可且保持原 FORCE tenant 条件。尚无获批写者的表继续 `CHECK(false)`。回滚须恢复原 D.1 policy、ACL、marker 和原样业务行。

新的策略必须默认拒绝。可使用实际 `SESSION_USER` 与固定批准的 exact 名称及 `pg_catalog.pg_roles.oid` 同时绑定，并在同阶段已选真实受限原授权函数中校验所需入口来源。登录同名重建、改名、传入任意 GUC、SET ROLE、自报 body 及仅排除 O16 登录都不可获得该能力。具体谓词和原 role/authority 以 D.2 真实证据另审；名称常量用 `psycopg.sql.Literal`。用实际 PostgreSQL `pg_get_expr` 完整相等式或同等严格的原表达式结构绑定其真实解析及源；只允许精确有效新策略在阶段读回和逆投影被规范化。禁止保留任何旧 restrictive false 同时期待另一条 permissive 条款能覆盖，或给 O16、管理员模拟会话以外的任意登录开启 owner 写入。

D.2 验收从实际独立获批原 writer LOGIN，在相同原 owner 下走原业务正例。先用可回滚的 isolated sentinel 证实该 exact name+OID 原角色能更新，O16 与其他未批准会话仍被 RLS 拒绝，随后使用真实 protected BUY、Q21、到期 Job 和 O15 worker 执行原 Q17 更新以及 Q15 CAS，保留真实 O44 先行回执和经济头后推证据。若原生 trigger 拒绝等值更新，为验收选择符合原语义操作或专用可回滚探针，保持已装生产 trigger 原定义。对 phase 中途故障、误授权、失配目录和只读 O16 冷恢复分别执行原生验收。完整通过前不得把 D.2 算入 D.1 的已交付能力。
