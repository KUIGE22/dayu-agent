# O16 R3 · 补足原生开仓读取与仅锁行能力

R1 `739aa72c1536fbe37267e7d171bc7b40fab5136e69c03e6ed98a87c0006f4077`、R2 `558960484ebc28f960493876ead2f35b144affb070e4d742c02a32da6212986f` 保持冻结。本文只补装配 ACL 和 PostgreSQL 验收，实施基线 `5216dc403dc615a70302bacf7e7711e4be26922c` tree `cfc1b38480b6e2c3c2527a735b85d8b579fc2170`。使用 PostgreSQL 16.14 的专用合成 cohort，无业务授权或源数据范围变化。先独审本补充及实物 ACL 证据，再进对应产品改动。

## 原生证据和实际依赖

首轮产品用例 `attempt.Rwzp4q/pytest.log` 在写入开仓夹具时、运行安装器之前，固定合成 Q19/Q20 的原 `_ledger_original_relations_v2` → `assert_ledger_posting_typed_shape_v1` 通过原 owner 查询 Q16 时真实报 42501。该 SQL 是产品正常路径的一部分。`o16-baseline-materialization.sql:621` → `o16-r21-opening-settlement-source.sql:57–89` → `o26-eligible-opening-source.sql:49–83,174–245` 在函数 owner 身份通过原 Q15、Q16、Q17 `SELECT ... FOR UPDATE` 取得 full row，随后固定原经济权威/交易和 typed posting。此前 `catalogue-delta/catalogue-delta.json` SHA `fabbb2507c0ad304bb6efbaafe95b0f5fd879997b83a037ac319c80bfa7f4b39` 的 12 DDL native 定义可安装证据不执行这些首次业务读或证明执行权限。证明问题不可用合成准备事务额外发牌后保留到正常产品阶段掩盖。

之前锁定的 `install_shadow_research_staging.py::_load_bundle` 实际 53 项（含原 C9、v6、O15）、P1 和 R21、Q0 固定源均须复核。已在选定原源看到 Q16 与 Q15 缺可达例程所需读/锁权限、Q17 已有原全行级的逐列读取而缺锁所需的 UPDATE；最终增量以实际原角色的物理 `pg_class`/`pg_attribute`、`pg_policy`、`has_column_privilege` 和 statement native 读探针判定。原 `_read_staged_c13_population_v1` 对 Q10/Q13 full row FOR UPDATE、Q12 full row FOR SHARE、Q11/Q14 精确人口已有或可能只需补当前缺列。原 `_o16_opening_empty_rowsets_v1` 只用 `tenant_id,portfolio_id,portfolio_version` 检查 Q18、Q21、Q75、Q44、Q43、Q73、Q45、Q46、Q47；同时核原 `_ledger_original_relations_v2` 的 OPENING cash/lot route、Q19/Q20 全行和被读取 Q74/效果表权限。凡已存在真正 effective 权限均保持原样。该表名单用于审计 reachable 读路径，不能直接对全名单授予新表级权。

## 精确增量及装配

在原同一安装 root、固定受影响关系锁及 exact O15/O44/原 F0 前像内，扩展已审 `cohort_runtime_v1.sql`，只给已验的 NOLOGIN/NOINHERIT/NOBYPASSRLS `dayu_platform_function_owner` 添原读取和锁所缺的 ACL。各关系先核确切 schema/表 owner、普通持久表、ENABLE/FORCE RLS、原 `tenant_isolation` 的原 expr/角色/策略对象及原 ACL，无 grant option、无新角色成员。原 Q02/Q22/Q23 写授权仍只归现有锁定原角色及函数。

- Q15、Q16、Q17 的 whole-row 原查询需要该版本的完整物理列读取。在 confirmed 缺 SELECT 的 Q15/Q16 优先精确列清单（用原 native table shapes 和 `_o16_opening_row_layout_v1` 整表物理列核对，不给未来新增列继承读取）；Q17 已有全列读取便保留。补 `UPDATE(row_version)` 仅供 PostgreSQL 原 FOR UPDATE，前提 scope 该列确实无既有 UPDATE 能力。按已验 F0 原模式，在对应原表添加 `AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false)` 的单条仅锁策略。它与原租户策略取交集，允许同租户锁，owner 不能实际写任何经济列。若某表本有原 owner 更新入口或实际 UPDATE grant，则既有授权/策略原样保留，不能安装会阻断既有原路径的通用拒写策略，也不能借机扩其他列。另需扩后续 mixed producer 的写能力时，按 R2 单独审查，保持当前 phase 可验证。
- Q10/Q12/Q13 有原 row-lock 列能力则只核原授权。若物理 full-row 探针证明具体补列（重点 Q13），仅补原 `SELECT b.*` 所缺的当前 exact 列；保留 C13 原写守卫和同一行验证顺序。对于上述其他真实读依赖仅补 exact 缺失的必要列。原无持久写需求的合成 fixture 以原权限测试入口准备数据，可在隔离开仓事务短暂重现原测试权限并在提交前精确恢复以产生故障证据；通过产品验收时任何所需运行 ACL 一定来自该安装、并已证明长期的无越权效果。
- 安装前产出源路径、实际 SELECT/锁探针、缺失 effective 列名单和每项旧物理 ACL/策略前像的闭合清单。静态脚本逐名逐列执行；禁止运行期遍历后把发现的缺失权限自适应授予。本补充允许按物理证据扩展清单精确覆盖原 reachability，但任何新业务 DML 权、测试假守卫、Q18/其它表 UPDATE、原 SQL 字节改变或新增 role 都不在此范围。确认权限不足的新 reachability 要单列详细实物证据再审。
- 延续 R1 原目录 projection。仅在本 exact 新 ACL/策略、原表 owner/RLS、原运行代码/marker 全复验后，逆转本补充每个清单条目，裁去新增 lock-only policy（只按表名/策略名并匹配真实 normalized expr、命令、role 及 no-grant 属性），保留此前 ACL 数组顺序及 NULL，不重签旧 marker。拟新增 ACL 逐列证明矩阵：native actual original/no new、exact after、reverse 完整等同旧原 catalogue。安装异常、部分授权和任一前驱权限漂移须在新 DDL 前拒绝或整笔回滚。允许写集沿用 R1 新运行 SQL、封闭 catalog helper、极窄 installer 与针对原生验收；原 12、F0、O15、O44 和 C9 writer 字节保持。

## 原生放行

1. 隔离库真实连走原 53、P1、R21、Q0 和本安装；对 least-priv role 在真实 RR 物理连接上验证 native 锁的成功。添加负例，以隔离管理连接模拟已授权租户的原 function owner 会话，仅为验证尝试 `UPDATE row_version`（包括等值）而被 RLS 拒绝并保持原 Q15/Q16/Q17 全像及 xmin；试不同租户、错误会话和未授权角色，原专用运行登录无底层读、锁、UPDATE、INSERT 或直接原 materializer 执行。同一正例运行真实 O16 原写事务，确认开仓实际受 O44 祖先约束，经济头和行无变化。
2. 验收首次真实三臂 Q22/Q23 及各双 Q02、跨连接历史重建、完整单元与 1+1 分支、受限回放、真实 COMMIT 后丢 ACK；两账本序列，不凭进程模拟。证明物理 ACL 健康只读重入、反投影后仍与原 R21/Q0 一致、实际发布下一代 Q0 仍可用；破坏策略属性或移除一条新 grant，只读重入应失败。R2 混合授权与实际同 cohort O15/O44 后推维持原后续工作边界。
