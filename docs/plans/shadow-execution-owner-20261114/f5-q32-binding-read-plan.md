# F5 Q32 消费绑定受限读取计划

## 1. 状态、目标与结论

- **状态**：`PHASE 1 IMPLEMENTED / AWAITING OWNER REVIEW / DAYU-CLI INIT INTEGRATION BLOCKED`。阶段一仅含本计划列出的 SQL、安装器、调用方、清单、lint、文档与集成测试；production init 插件未获批准。
- **目标**：`dayu_platform_app` 不再直接读取
  `dayu_platform.staged_o20_consumed_send_intent_bindings_v1`；O20 profile 提供唯一、同租户、精确键的
  `SECURITY DEFINER` 只读函数，同时满足 Q32 的 17 列证据读取和“是否已有消费绑定”的检查。
- **方案成立**：问题不是 RLS 条件写错，而是 Q32 安装 SQL 反向修改 O20 表 ACL，且安装顺序决定授权是否出现。
- **实施原则**：新增 B1/PREAL 后继 SQL 资产；不改已固定的原 binding SQL 字节，不改绑定表 ACL，不建立兼容视图或宽表读取。

## 2. 直接源码证据

1. `dayu/investment/storage/_provider_lifecycle_receipts.py:209-223` 的
   `_CONSUMED_BINDING_SOURCE` 直接联结事件表与消费绑定表，读取 17 列：
   `event_bytes`、`event_sha256`、`occurred_at`，以及 14 个 binding 字段。
2. 同文件 `:301-310` 的 `_O20_BINDING_PRESENT` 再次直接读取绑定表；`:334-337` 在普通 Q32 导入写候选后调用该检查并以异常回滚。
3. `dayu/investment/storage/migrations/import_provider_lifecycle_receipts_v1.sql:311-329` 仅在安装当时发现绑定表时，才创建 app RLS policy 并授予 20 列 `SELECT`。因此：
   - O20 先、Q32 后：app 得到直接表读权限；
   - Q32 先、O20 后：条件块不执行，app 没有该权限；
   两种次序的最终 ACL 不一致。
4. `staged-o20-consumed-send-intent-binding.sql:42-64` 已把表设为 FORCE RLS，并把表级
   `SELECT, INSERT` 限于 `dayu_platform_function_owner`；Q32 的反向授权破坏了这一所有权边界。
5. 同文件 `:66-151` 的 `snapshot_recovery_binding_v1` 已给出可复用的安全形状：
   `STABLE SECURITY DEFINER`、owner 为 `dayu_platform_function_owner`、
   `SET search_path=pg_catalog`、`SET row_security=on`、先撤销后精确授予 `EXECUTE`。

## 3. 目标设计

### 3.1 唯一读取入口

B1 与 P-REAL 都在新的专用 API schema 中新增同一签名：

```text
dayu_o20_api.read_consumed_send_intent_binding_v1(
    uuid, uuid, bigint, text
)
```

不把函数放入 `staged_o20_b1`/`o20_f_runtime`：现有安装只向 function owner 与 recovery role 授予这些
schema 的 USAGE；为 app 加 USAGE 会扩大既有 profile schema ACL。后继资产创建
`dayu_o20_api`，owner 为 `dayu_platform_function_owner`，先对 PUBLIC 和全部运行角色撤销，再只向 app
授予该**新 schema**的 USAGE。表仍在 `dayu_platform`，其 ACL 不变。

四个参数依次为 tenant、invocation、version、intent SHA-256。函数返回零或一行，列顺序固定为：

1. `event_bytes`
2. `event_sha256`
3. `occurred_at`
4. `f_transport_sha256`
5. `origin_sha256`
6. `writer_binding_sha256`
7. `operation_receipt_ordinal`
8. `operation_receipt_sha256`
9. `request_sha256`
10. `result_sha256`
11. `writer_epoch`
12. `post_root_sha256`
13. `request_ordinal`
14. `lifecycle_ordinal`
15. `provider_request_fingerprint`
16. `send_intent_receipt_bytes`
17. `send_intent_receipt_sha256`

函数内部要求：

- 参数非空、version 为正、intent 为小写 64 hex；
- `app.tenant_id` 必须存在且精确等于 `p_tenant`；
- 用六字段精确联结事件与 binding，事件必须为 ordinal 2 / `DISPATCHED`；
- 只返回精确四元组的一行，不接受范围、列表或可选谓词；
- `LANGUAGE plpgsql STABLE SECURITY DEFINER PARALLEL UNSAFE`；
- owner 为 `dayu_platform_function_owner`；
- `SET search_path=pg_catalog`、`SET row_security=on`；
- `REVOKE ALL` 后只向 `dayu_platform_app` 授予 `EXECUTE`，无 grant option；
- 不向 app、audit、system executor、Host relay 或 recovery role 授予表权限。

`_CONSUMED_BINDING_SOURCE` 改为从该函数读取，并在函数结果外继续执行既有
`octet_length(event_bytes) BETWEEN 1 AND :budget`，不改变调用方的字节预算语义。
`_O20_BINDING_PRESENT` 用同一函数的 `EXISTS`，不再读表。安装探测同时检查 table 与对应 profile
函数：二者都不存在表示 O20 未装；二者都存在才允许继续；只存在一个属于安装残缺并 fail closed。

### 3.2 ACL 与安装顺序不变量

- 删除 `import_provider_lifecycle_receipts_v1.sql` 末尾 `DO $binding_acl$` 全块；Q32 迁移不再创建 O20 policy，也不再授予 O20 表列权限。
- O20 后继资产创建函数并独立完成函数 ACL；Q32 迁移只调用该公开边界，不拥有其表。
- 两种顺序均收敛到同一目录状态：
  1. O20 profile → Q32 import migration；
  2. Q32 import migration → O20 profile。
- 最终必须满足：app 对 binding 表 `has_table_privilege(...,'SELECT') = false` 且
  `has_any_column_privilege(...,'SELECT') = false`；仅对 profile 读函数有 `EXECUTE`。

## 4. B1 与 P-REAL 文件清单

### 4.1 新增文件

| Profile | 新文件 | 理由 |
| --- | --- | --- |
| B1 | `docs/plans/shadow-execution-owner-20261114/staged-o20-q32-binding-reader.sql` | 在原 binding 资产之后创建专用 API schema 与受限读取函数，不改旧固定 SQL |
| P-REAL | `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/preal-o20-q32-binding-reader.sql` | B1 后继资产的声明式 P-REAL 转换 |

### 4.2 阶段一已批准修改的已有文件

| 文件 | 修改理由 |
| --- | --- |
| `dayu/investment/storage/_provider_lifecycle_receipts.py` | 两处直接表读取改为 profile 读函数；残缺安装状态 fail closed |
| `dayu/investment/storage/migrations/import_provider_lifecycle_receipts_v1.sql` | 删除条件式 policy/列级 `SELECT` 反向授权 |
| `utils/install_shadow_o20_recovery_staging.py` | 将两份新后继资产加入 B1/PREAL 有序 pin，并核验 API schema、读函数 owner/config/ACL 与表无 app SELECT；若 production installer 抽入产品模块，本文件改为开发命令而非透传 facade |
| `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/manifest.json` | 新增源/输出、行数、转换命中和 SHA-256；显式记录安装顺序 |
| `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/preal_lint.py` | 独立重放新文件转换，核对 manifest 的 `install_order` 与 installer pin 次序 |
| `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/BUNDLE-r1.md` | 包从 7 项扩展，更新真实依赖顺序与 ACL 说明 |
| `docs/reviews/g3-profile-mutual-recognition-20261123/DECISION-CHECKLIST.md` | 更新 P-REAL 文件集合与输出摘要；旧摘要不覆盖，保留审计前像 |
| `tests/integration/investment/test_b0_provider_lifecycle_receipt_import.py` | 删除测试内对 binding 的 app 直接读取假设；覆盖两安装顺序和函数边界 |
| `tests/integration/investment/test_b0_staged_o20_b1_recovery_registration.py` | B1 安装数量、pin、ACL 和 Q32 联读回归 |
| `tests/integration/investment/test_b0_preal_install_draft.py` | P-REAL `_ORDER`、manifest、ACL 和两安装顺序回归 |
| `tests/README.md` | 测试边界变化后删除“app 直读 binding”的旧描述，记录函数边界 |

**不修改** `staged-o20-consumed-send-intent-binding.sql`、
`preal-o20-consumed-send-intent-binding.sql` 及其既有摘要；新能力只由新后继资产承载。

## 5. `dayu-cli init` 插件链

`dayu/cli/workspace_migrations/runner.py:91-92` 目前只在 production 调用通用 Alembic `upgrade head`；
`platform_jobs.py:83-111` 只识别 enabled/production 与 bootstrap DSN。当前源码没有：

- B1 与 P-REAL 的显式 profile 选择；
- P-REAL 所需 database name、system identifier、database OID 的批准来源；
- B1 synthetic profile 是否允许由普通 init 安装的 deployment contract。

因此阶段一不修改 `dayu/cli/workspace_migrations/runner.py`，不新增
`dayu/cli/workspace_migrations/o20_profile_schema.py` 或其测试，也不能安全把现有 `utils` 安装器直接挂进 init。获批后的正确形状是：产品内新建幂等
`o20_profile_schema` 插件，复用同一 pin/目录校验核心，持既有 migration lock，在一个 PostgreSQL 根事务内安装；
runner 只调度和汇报，任何失败上抛使 init fail closed。禁止 subprocess 调 `utils`、禁止在 runner 拼 SQL、禁止猜 profile。

### 已裁定（2026-11-25，仅部署输入）

1. 已裁定：`DAYU_O20_PROFILE_SCHEMA=DISABLED|B1|PREAL`，默认 `DISABLED`。
2. 已裁定：`DAYU_O20_PREAL_IDENTITY_FILE` 指向已签发 JSON，精确读取 `database_name/system_identifier/database_oid`，缺失即拒绝。
3. 已裁定：B1 仅限隔离测试 fixture，不进入普通 production init；普通 init 显式选择 B1 时拒绝。

三项采纳日期均为 2026-11-25，依据均为“owner 为唯一操作者且已授权”。独立 relay 配置名为
`DAYU_O20_HOST_RELAY_DSN`，credential lifecycle 由 deployment owner 管理。

`runner.py`、`o20_profile_schema.py` 及其测试已获后续实施授权；不得以读取当前实例身份替代已签发预期身份。

## 6. 测试清单

1. B1 与 P-REAL 各跑“先 O20 后 Q32”和“先 Q32 后 O20”；逐项比较 schema/table/function/policy/ACL 快照完全一致。
2. 两种顺序下，app 对 binding 表无表级或列级 `SELECT`，直接查询均为 `42501`；PUBLIC/audit/system/relay/recovery 亦无意外权限。
3. app 仅在正确 `app.tenant_id` 下用精确键取得 17 列；错误/空/跨 tenant 必须显式拒绝，坏 intent/version 必须拒绝，只有同租户合法但不存在的精确键返回零行，不泄漏别租户存在性。
4. 17 列的顺序、类型、原 bytes、摘要与既有 `_CONSUMED_BINDING_SOURCE` 比较逻辑完全等价；事件超预算仍由调用查询拒绝。
5. `_O20_BINDING_PRESENT` 在已有 binding 时使普通 Q32 导入整事务回滚，且无 provider receipt 残留；表/函数只装其一时 fail closed。
6. 函数 owner、`prosecdef`、`provolatile='s'`、`proconfig`、EXECUTE ACL、grant option、RLS/FORCE RLS 均做目录断言。
7. 安装后段故障、manifest/pin 漂移、lint install order 漂移均回滚且无新增函数/policy/授权残留。
8. `dayu-cli init`：disabled no-op；profile/身份缺失 fail closed；重复 init 只读验证或精确重放；不得连接非测试数据库。

## 7. 禁止事项与完成门槛

- 不放宽 binding 表任何现有 ACL，不创建 app SELECT policy，不授予 audit/system/relay/recovery 读表权限。
- 不改既有固定 staged/P-REAL SQL 字节，不覆盖旧 manifest 摘要，不改 F0 或 Alembic 历史。
- 不以 view、app-owned function、`SET ROLE`、PUBLIC EXECUTE 或调用方可控 `search_path` 替代边界。
- 不连接或写非隔离测试数据库，不 stage/commit/push。
- 实施完成须通过目标 pytest、两 profile 的真实 PG16 ACL/顺序矩阵、preal lint、pyright、单文件覆盖率及 `git diff --check`；README 只按代码现状同步。
