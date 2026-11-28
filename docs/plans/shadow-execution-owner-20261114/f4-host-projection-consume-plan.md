# F4 Host 权威投影与消费前核对计划

## 1. 状态、目标与第一性原理判断

- **状态**：`F4-A OWNER VERIFIED / F4-B PARTIAL / PRODUCTION CONSUMPTION NOT WIRED`。2026-11-25 公共 Host DTO、原 runtime 冷读出口、独立 relay 仓储与 Service 顺序编排已局部验证；生产消费写员/调用者未装配，不能称整个 Host→relay→consume 接线完成。
- **目标**：`consume_issued_send_authority_v1` 在任何 ARC、invocation、event 或 binding 写入前，逐字段核对
  `p_binding` 中全部 12 个 Host 绑定字段与独立 Host 权威投影；任何不一致先拒绝，四写事务零残留。
- **问题成立且为高严重度完整性缺口**：当前函数只检查 `p_binding` 的输入形状和 O20/租约/预算前驱，随后直接把调用方提供的 Host 字段写入不可变 binding；叶摘要自洽不等于这些字段来自真实 Host 提交。
- **边界澄清**：“逐字段”指 `p_binding` 的 12 个 Host 稳定字段。locator、`event_ordinal/event_sha256`、
  `f_transport_sha256`、`origin_sha256` 分别属于 O20 锁/本次事件/F 来源边界，不能伪称为 Host 在 issue 时拥有的事实。

## 2. 当前缺口的源码证据

1. `staged-o20-consume-send-authority.sql:32-37` 只检查 budget、token、ordinal=2 和输入
   `event_sha256 IS NULL`；`:39-136` 校验 O20、租约、预算与时钟，但没有 Host 投影查询。
2. 同文件 `:146-176` 先更新 ARC 与 invocation，再写 DISPATCHED event，最后把
   `p_binding` 原样插入 binding 表；`:174` 仅补入本次 event hash。
3. 既有 Python 类型明确列出 12 个 Host 字段：
   `dayu/investment/storage/_o20_consumed_send_intent_binding.py:85-116`。
4. 恢复阶段才比较独立 Host 投影：同文件 `:274-277`、`:337-340`。这能发现错误，但不能撤销已经提交的四写，因此不能替代写前准入。

## 3. 字段何时成为权威

“issue 时写投影”不成立。源码时序如下：

| 字段 | 最早候选时点 | 成为可持久投影的权威时点 | 证据 |
| --- | --- | --- | --- |
| `provider_request_fingerprint` | 构造首 SEND 请求时已有 | SEND 提交后冷读请求、叶与 A0 相互核对成功 | `host_store_v3_operation_contracts.py:3425-3455,3458-3556`；`runtime_broker_handlers.py:8602-8627` |
| `send_intent_receipt_bytes/hash`、request/lifecycle ordinal | 写事务内生成首叶 | 外层 COMMIT 完成，冷读实际叶并通过 `_first_send_capture_source_v1` | `runtime_broker_handlers.py:4336-4381,4829-4890,8523-8566` |
| `request_sha256` | `first_send_request_wire_v1` 可预计算 | 已提交 SEND A0 的字段与原 wire 在冷读中相等 | `host_store_v3_operation_contracts.py:3542-3556`；`runtime_broker_handlers.py:8569-8615` |
| `result_sha256`、receipt ordinal/hash、`writer_epoch`、`post_root_sha256` | SQLite 保存点内构造 A0/W19 后像 | 外层 COMMIT 后，历史 owner 冷读同一 SEND A0、W19 head 并健康退出 | `runtime_broker_handlers.py:4855-4879,8569-8589,8633-8649,8652-8688` |
| `writer_binding_sha256` | 需要 ledger、admission 与 Host scope | 上述提交后 capture 与已验证 O20 registration/route 合并后确定 | `o20_canonical_f_decoder.py:512-521` |

`tests/application/test_host_store_v3_send_intent_commit_capture.py:506-528` 还直接证明：另一进程未提交时 capture 拒绝；提交后才返回，并且 observed epoch 增加。

**裁决**：Host 投影不得在 Q29 issue 时落库，也不得在 SQLite 保存点释放但外层 COMMIT 未确认时落库。唯一正确位置是：

1. Host 首 SEND 的 SQLite COMMIT 已返回，或提交结果未知后经冷读确认确已提交；
2. `_capture_host_store_first_send_commit_v1` 在同一物理历史根完成冷读、关系核对和健康退出；
3. 用已验证 registration/route 补齐 `writer_binding_sha256`；
4. Host relay 通过受限入口提交 PostgreSQL 投影；确认投影已插入或精确重放后，才允许 O20 consume。

## 4. 目标 schema 与权限

### 4.1 新只增表

新增 `dayu_platform.o20_host_send_projections_v1`，至少保存：

- 定位：tenant、job、invocation、version、intent SHA-256；
- 12 个 Host 字段：`writer_binding_sha256`、`operation_receipt_ordinal`、
  `operation_receipt_sha256`、`request_sha256`、`result_sha256`、`writer_epoch`、
  `post_root_sha256`、`request_ordinal`、`lifecycle_ordinal`、
  `provider_request_fingerprint`、`send_intent_receipt_bytes`、`send_intent_receipt_sha256`；
- 审计定位：profile code、recorded_at；不得保存 DSN、credential、F 路径或 secret。

不变量：

- 主键为精确 invocation 版本；`operation_receipt_ordinal = writer_epoch`；ordinal 固定 0/0；
- 摘要均为小写 64 hex，首叶 bytes 1..8192，leaf domain hash CHECK 与现有 binding 相同；
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`；
- `deny_change` 与 `deny_truncate` 触发器均 `ENABLE ALWAYS`；
- `REVOKE ALL` FROM PUBLIC、app、audit、system executor、recovery、Host relay 和 function owner，随后只给
  function owner 精确 `SELECT, INSERT`；Host relay 不直接拥有表权限。

### 4.2 Host relay 写入口

B1/P-REAL 共用 `dayu_o20_api.record_host_send_projection_v1(...)`。F5 后继资产创建的专用 API schema
保持 function owner 所有；本资产只在该**新 schema**上向当前 profile 的
`staged_o20_host_relay` / `o20_host_relay` 授予 USAGE，不放宽既有 `staged_o20_b1`、
`o20_f_runtime` 或 `dayu_platform` schema ACL：

- `SECURITY DEFINER VOLATILE`，owner 为 `dayu_platform_function_owner`，固定 `search_path=pg_catalog`、
  `row_security=on`；
- `REVOKE ALL` 后只向各 profile 的 `staged_o20_host_relay` / `o20_host_relay` 授予 EXECUTE；
- 强制直接 relay login、正确 profile、会话 tenant 与参数 tenant 一致；不接受 app 或 recovery 代理；
- 首次 INSERT；主键已存在时只允许除数据库生成 `recorded_at` 外的权威字段逐项相同并返回 `REPLAYED`，任一漂移冲突；不执行 UPDATE/DELETE；
- commit ACK 未知时在新连接以同一精确输入重放，未确认前禁止进入 consume。

### 4.3 消费前守卫

不改已固定的原消费 SQL。后继资产执行：

1. 将现有 `consume_issued_send_authority_v1` 原 OID 函数改名为私有
   `_consume_issued_send_authority_core_v1`；撤销所有非 owner EXECUTE。
2. 以原签名创建新的 `consume_issued_send_authority_v1` 守卫包装；保持
   `LANGUAGE plpgsql VOLATILE SECURITY INVOKER PARALLEL UNSAFE`、`search_path=pg_catalog`、
   `row_security=on`，owner/ACL 与原公开名字相同。它增加有效准入语义，不是透传兼容 facade。
3. 守卫在调用 core 前，以 tenant/job/invocation/version/intent 精确读取一条投影，核对会话 tenant，使用
   `ROW(...) IS NOT DISTINCT FROM ROW(...)` 比较 p_binding 的 12 个 Host 字段。
4. 缺投影、多行、tenant/job/intent 不符或任一 Host 字段不符，统一抛
   `55000/O20_HOST_PROJECTION_MISMATCH`，不得调用 core。
5. 全部相等后才调用原 core；原 core 继续拥有锁顺序、时钟、预算、四写和写后读回语义。

因此错误 Host 字段的异常发生在 `:146` 第一条现有 UPDATE 之前。投影本身是先前已确认的 Host 提交事实，
消费失败时应保留；“无残留”专指 ARC/invocation 状态、DISPATCHED event 和 consumed binding 均无新增或改变。

## 5. 跨存储时序与失败语义

SQLite Host commit 与 PostgreSQL projection 不可能处于同一原子事务，禁止伪造两阶段提交。采用可恢复顺序：

```text
Host SQLite SEND commit
  -> post-commit cold capture verifies committed A0/leaf/W19
  -> relay inserts or exact-replays immutable PG projection
  -> projection commit is confirmed (or recovered on a new connection)
  -> O20 consume transaction validates projection, then performs four writes
```

- SQLite 成功、投影失败：停止；保留 Host SEND，重试同一投影，不消费授权。
- 投影提交 ACK 丢失：新连接精确重放；相同返回 REPLAYED，漂移拒绝。
- 投影成功、consume 失败：投影保留，四写事务回滚；修复非 Host 前提后可重试同一 binding。
- consume 提交 ACK 丢失：沿现有 immutable binding/recovery 路径确认，不重写投影。

## 6. B1 与 P-REAL 文件清单

### 6.1 F4-a：SQL 半边（已独立验收）

| Profile | 新文件 | 理由 |
| --- | --- | --- |
| B1 | `docs/plans/shadow-execution-owner-20261114/staged-o20-host-projection-consume-guard.sql` | 新表、relay 写入口、原 core 改名和写前守卫后继资产 |
| P-REAL | `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/preal-o20-host-projection-consume-guard.sql` | B1 后继资产的声明式 profile 转换 |

F4-a 只实现上述两份 SQL，以及安装器、manifest、lint、BUNDLE、DECISION-CHECKLIST 和 SQL 集成测试。测试通过真实 relay 入口写入**合成投影**，不伪称已完成 Host production 接线。

### 6.2 F4-b：Host 捕获与 Service 编排（已批准实施）

| 层 | 新文件 | 理由 |
| --- | --- | --- |
| 共用 | `dayu/host/host_send_projection.py` | 公共、严格类型的提交后 capture DTO；Host 不反向依赖 investment storage |
| 共用 | `dayu/investment/storage/host_send_projection.py` | relay projection repository 与 ACK-unknown 精确恢复 |
| 共用 | `dayu/services/o20_host_projection.py` | 按固定时序编排 post-commit capture → projection → consume，不持私有 SQL |
| 共用 | `tests/application/test_host_store_v3_send_intent_commit_capture.py` | Host 公共 DTO 与实际提交后冷读边界 |
| 共用 | `tests/investment/test_host_send_projection.py` | repository 输入、错误和重放单测 |

### 6.3 F4-a 获批的已有文件（F5 已独立验收）

| 文件 | 修改理由 |
| --- | --- |
| `utils/install_shadow_o20_recovery_staging.py` | 在原 consume SQL 后加入 B1/PREAL guard 后继 pin，核验表、触发器、writer/guard/core ACL 与函数配置 |
| `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/manifest.json` | 新增源/输出摘要、转换命中及安装顺序 |
| `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/preal_lint.py` | 独立验证 guard 转换、禁止旧 profile token、核对 install order |
| `docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/BUNDLE-r1.md` | 更新包成员、依赖顺序、跨存储恢复和 ACL |
| `docs/reviews/g3-profile-mutual-recognition-20261123/DECISION-CHECKLIST.md` | 追加新资产摘要与签发检查，不覆盖旧摘要 |
| `tests/integration/investment/test_b0_staged_o20_b1_recovery_registration.py` | B1 集成矩阵；所有 `_write_synthetic_consumption` 成功路径须先经 relay 入口写合成投影 |
| `tests/integration/investment/test_b0_preal_install_draft.py` | P-REAL 同等矩阵；复用消费 helper 的路径同样须先写投影 |

### 6.4 F4-b 需要修改的已有文件（已批准实施）

| 文件 | 修改理由 |
| --- | --- |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | ownership 已释放；在原提交后冷读成功点构造并返回公共 Host capture，但仍须等 relay DSN 归属裁定 |
| `tests/application/test_host_store_v3_send_intent_commit_capture.py` | 证明公共 capture 仍只在真实 COMMIT 后可得，字段与私有原件完全相等 |
| `dayu/README.md`、`dayu/host/README.md`、`tests/README.md` | F4-b 落地后同步 Service/Host 边界、post-commit 时序与测试入口 |

**不修改**既有 `staged-o20-consume-send-authority.sql`、
`preal-o20-consume-send-authority.sql`、binding SQL 或其旧摘要；guard 由新后继资产安装。

## 7. `dayu-cli init` 插件链与待裁定

F4 与 F5 必须作为同一个 O20 profile schema 版本安装，顺序为：原 event → 原 binding → F5 reader →
原 locks/codec/consume → F4 projection/guard → O30。新插件持 migration lock，在同一 PG 根事务执行 profile 的完整固定 pin；失败整体回滚。

现有 init 只有 `platform_jobs.py` 的 production Alembic head，且没有 B1/PREAL profile、P-REAL 目标身份或 relay
credential 配置，故当前不能安全接入。与 F5 共用以下待 owner 裁定：

1. 已裁定：`DAYU_O20_PROFILE_SCHEMA=DISABLED|B1|PREAL`，默认 `DISABLED`；
2. 已裁定：从 `DAYU_O20_PREAL_IDENTITY_FILE` 指向的已签发 JSON 读取 `database_name/system_identifier/database_oid`，缺失即拒绝；
3. 已裁定：独立 `DAYU_O20_HOST_RELAY_DSN`，credential lifecycle 归 deployment owner，不复用 app/bootstrap/recovery/verifier DSN。

以上三项采纳日期均为 2026-11-25，依据均为“owner 为唯一操作者且已授权”。

`runner.py`、`o20_profile_schema.py` 及其测试已获后续 init 接线授权；保持 DISABLED 零副作用。
`runtime_broker_handlers.py` 的协作 ownership 与 F4-b DSN 决策门均已解除。

## 8. 测试清单

1. B1/PREAL 两 profile 均测试 projection 表 RLS/FORCE RLS、ALWAYS deny triggers、owner、所有 table/function ACL；PUBLIC/app/audit/system/recovery/relay 无直接表权限。
2. relay 正确 tenant 首写成功、完全相同重放成功；任一 key/Host 字段漂移冲突；错误 login、SET ROLE 代理、空/错误 tenant 拒绝。
3. 每个 12 Host 字段逐一参数化篡改：守卫在 core 前拒绝；整个 consume savepoint 后 ARC/invocation 前像、event 集、binding 集完全不变，连接可继续使用。
4. tenant GUC 与 projection/p_binding 不符、job/invocation/version/intent 不符、缺投影均拒绝；另一租户不可探测行存在性。
5. 合法投影 + 合法 binding 保持原四写结果和恢复字节不变；原 `event_sha256` 仍只由 core 生成。
6. SQLite 未提交时不可 capture；提交成功和 commit-unknown 冷读后可 capture；request/result/receipt/root/epoch/leaf 逐字段来自同一 SEND A0/实际叶。
7. 跨存储故障矩阵：Host commit 后 projection 失败、projection ACK 丢失、projection 成功后 consume 失败、consume ACK 丢失；均精确恢复，无重复 projection 或四写。
8. F4/F5 共装的两种 Q32/O20 安装顺序最终 ACL 完全一致；app 对 binding/projection 表无直接 SELECT。
9. installer 后段故障、pin/manifest/lint 顺序漂移全部回滚；新对象无半安装残留。
10. `dayu-cli init` 的 disabled no-op、身份缺失、错误 profile、重复安装和失败传播；仅使用隔离 PG16 fixture。
11. F4-a 落地时，仓库内所有直接或经 helper 调用 `consume_issued_send_authority_v1` 的既有成功路径都必须先经 relay 入口写入匹配投影；当前明确包括 `test_b0_staged_o20_b1_recovery_registration.py::_write_synthetic_consumption` 及 `test_b0_preal_install_draft.py` 对该 helper 的复用。负例必须区分“缺投影拒绝”和 core 原有拒绝。

## 9. 禁止事项与完成门槛

- 不在 issue 时写投影，不把保存点候选、F 自报字段或 decoder 成功当作 Host 提交事实。
- 不让 Host import Service/investment/storage，不从 Service 依赖 Host 私有符号，不新增 lazy import/glue seam。
- 不给 relay/app 直接表 DML/SELECT，不放宽任何既有 ACL，不使用 PUBLIC EXECUTE、BYPASSRLS、superuser runtime 或缓存兜底。
- 不修改已固定 staged/P-REAL SQL 字节、manifest 旧摘要、F0、既有 Alembic revision；不接真实资金、券商或下单。
- 不连接或写非隔离测试数据库，不 stage/commit/push。
- 实施前必须先批准上表每个已有文件并解决协作 ownership；实施后需目标 pytest、真实 PG16、pyright、单文件覆盖率、preal lint 与 `git diff --check` 全部通过。

## 10. F4-b 本地实施证据（2026-11-25）

- 公共 Host 提交范围迁移至 `dayu/host/host_send_projection.py`，原 runtime 的公共 reader 仍使用原物理历史
  owner、首 A0/首叶/W19 和健康退出核对；原生测试逐字段对照公共 DTO 与私有原件，未提交时拒绝。
- `dayu/investment/storage/host_send_projection.py` 只调用既有 relay 入口，commit ACK 未知时使用相同参数换连接
  重放；原消费写员只定义窄协议，由上层治理边界注入，不提供新登录或越权消费能力。
- `dayu/services/o20_host_projection.py` 不持 SQL/Engine/DSN；四路径均有纯单元测试：投影失败阻止消费、投影
  ACK 未知精确重放、投影成功后消费失败保留原事实、消费 ACK 未知只恢复原操作。
- 实际输出：跨存储/仓储 `28 passed`，独立原生 SQLite `23 passed`，架构硬约束 `276 passed`，定向 pyright `0 errors`；覆盖率 Host DTO
  100%、relay 仓储 99%、Service 100%。原生用例须独立进程运行，避免在建立 umask authority 前已创建其它文件。
- relay 写前的首叶 codec 核对调用 domain 的 `verify_send_intent_leaf_v1`；storage 不直接导入 contracts。
  `test_host_send_projection.py` 新增 malformed/digest 负例断言零连接；`test_host_store_v3_send_intent_commit_capture.py`
  使用公共 scope/capture DTO 并逐字段核对原件；`test_o20_host_projection.py` 证明四条跨存储故障路径。
- 外部 runner `gpt` 因缺 `/Users/wsk/.codex-agent/gpt` 配置而退出 1，未产生任何修改；本片由主执行器完成与自检，
  未冒称独立 review。生产消费写员装配、真实 DSN/credential 与部署签收不在本地单元结果证明范围内。
