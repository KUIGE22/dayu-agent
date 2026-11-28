# F4-b 生产消费接线：直接源码核查

## 状态与实施范围

2026-11-25：**BLOCKED，生产接线未完成**。本工作单元仅核查 Host → relay → consume 的真实装配前提，不负责 Q60、F0、M3，不启动 controller 或 Gateflow。未修改运行时代码、SQL、固定清单、installer 或迁移文件；未借用 bootstrap 凭据、执行 SET ROLE 或访问非测试数据库。

动机成立：投影先确认、消费后提交才能阻止不可撤销的错误绑定。但“把既有真实消费调用者接通”这一前提在当前源码中不成立；增加构造工厂或测试替身不会补出治理权威，不能作为生产接线交付。

## 精确调用链与断点

1. Host 公共提交后冷读：`dayu/packaging/host_store_v3/runtime_broker_handlers.py:8675` 的 `HostStoreFirstSendCommitCaptureReaderV1.capture` 调用原 `_capture_host_store_first_send_commit_v1`（`:8695`），返回 `dayu/host/host_send_projection.py` 的公共 DTO。仓库内该 reader 的实例化仅见原生 SQLite 测试；尚无生产装配。
2. 顺序编排：`dayu/services/o20_host_projection.py:122-129` 先 `projections.record`，再调用注入的 `consumption.consume`，只有提交未知才 `recover_exact`。全仓 Python 搜索 `O20HostProjectionService(`，实例化仅在 `tests/services/test_o20_host_projection.py`。
3. relay 仓储：`dayu/investment/storage/host_send_projection.py:182` 已有独立 PostgreSQL 实现；`:247` 读取既定 `DAYU_O20_HOST_RELAY_DSN`，但该工厂也未在生产装配中调用。它只有投影入口权限，不是消费治理写员。
4. **消费缺实现**：同文件 `:108-146` 的 `O20ConsumptionRepositoryProtocol` 只有 `consume/recover_exact` 声明。搜索生产目录未发现其具体消费实现。测试中的 `_Consumption`（`tests/services/test_o20_host_projection.py:95`）是内存替身，不能作为原治理写员。
5. **消费缺权限入口**：固定 B1 guard `docs/plans/shadow-execution-owner-20261114/staged-o20-host-projection-consume-guard.sql:151-158,192-195` 为 SECURITY INVOKER，检查 `current_user = dayu_platform_function_owner`，且撤销 app、SYSTEM、relay、recovery 与 PUBLIC 的 EXECUTE。P-REAL guard 同样限制。独立 relay DSN 的裁定只授权投影，不能赋予消费权限。
6. 固定原 core 还必须取得 job/attempt/fence/token/budget（`staged-o20-consume-send-authority.sql:3-6,44-52`）。目前消费协议不携带这些治理凭据，亦未绑定持有它们的生产生命周期 owner；不能从 F 自报字段重建权威。
7. 真正调用消费 SQL 的 Python 执行语句在测试 helper `tests/integration/investment/test_b0_staged_o20_b1_recovery_registration.py:1501-1512`；守卫测试显式 `SET LOCAL ROLE dayu_platform_function_owner`（`:1640`）。不能复制为运行时授权路径。
8. 生产装配 `dayu/services/startup_preparation.py:780-789` 注册 source sync 与可选 shadow research continuation；未注册 O20 消费。`ProviderRequestLifecycleProtocol.commit_send_intent/consume_logical_ponr`（`dayu/contracts/agent_execution.py:5396,5414`）也只有声明，无生产实现或调用点。

## 不实施越权接线的理由

- 不能使用 app/relay 直接调用 owner-only guard；原 ACL 会拒绝。
- 不能引入 bootstrap/superuser/owner DSN 或 SET ROLE，否则把迁移权限变为运行权限，绕过现有治理边界。
- 不能改固定 guard 的 ACL；新增受限 SECURITY DEFINER 入口本身不自动等于放宽既有 ACL，但必须先明确其治理契约，不能用“能调用”替代“有权调用”。
- 不能在 Host/broker 中直接构造 PostgreSQL 消费者；这既缺少治理凭据，也反向依赖 Service/investment。
- Service 仍存在对私有 storage DTO 的跨层导入（`o20_host_projection.py:10-13`）；这不构成可用消费权威。本片不做与阻断无关的接口搬迁，也不增加兼容 facade。

## 最小后续前提

先由生产消费治理契约指定并实现唯一 lifecycle owner：明确原租约/attempt/fence/token/budget、独立 registration/route 的取得与锁定、取消与截止处理、提交未知的只读恢复，以及在现有 ACL 下执行 owner-only 原语的合法边界。该前提不是再配置一个 relay DSN。

范围纠正：最新用户禁止改 F0、固定产物字节和放宽现有 ACL，**没有禁止新增 SQL**。本 implementation handoff 的“不改 SQL”是当前子任务的风险分离范围，不是用户层面的根本阻断。新增受限入口可以作为候选最小实现，但不能未经设计自行发明调用者与授权契约。

### 既有 F-owner 边界的直接复核

- `dayu/investment/storage/postgres_jobs.py:3704-3755` 已实现 issue 仓储：验证 `TenantScope/JobLeaseHandle` 与请求指纹，取同一 owning Session，传真实 attempt/fence/raw-token 摘要给固定 SQL，随后确认提交。`:1066` 在 owning-transaction 分支显式降到 `dayu_platform_app`，不是以 F-owner 运行应用代码。
- `docs/plans/shadow-execution-owner-20261114/staged-o20-issue-send-authority.sql:171-185,604-615` 的 issuer 是 F-owner 所有的 SECURITY DEFINER，给 app EXECUTE，锁定并检查原 job/attempt/lease 与 ARC；这确实是合法的 app → 受限函数 → F-owner 模式，并非仓库完全没有生产治理写员。它只负责发行，不调用 guarded consume，也不接受任意 SQL、回调或函数标识。返回后 PostgreSQL 恢复调用方身份，不能由 Python 延续其提权。
- `dayu/investment/storage/postgres_jobs.py:3827-3879` 及 `postgres_agent_outcomes.py:314-366` 也已有真实 outcome 提交边界，传独立取得的 authorizing attempt/fence/token 摘要并核对持久返回值。`dayu/services/run_outcome_sink.py:116-119` 有实际 Service 调用与原键只读恢复。
- `dayu/investment/storage/migrations/_f0_outcome_v1_sql.py:10-35,705-712` 的 commit 同为 F-owner SECURITY DEFINER，对 app 有精确 EXECUTE；其完整函数体只执行原 outcome 写入/校验，没有任意派发或 O20 consume 扩展点。不能将 terminal outcome 当作首 SEND 消费，亦不能修改冻结 F0 函数体塞入后继调用。

结论限定为：**已有可借鉴的合法 F-owner 受限执行模式，但尚无服务于 O20 guarded consume 的生产治理入口及真实调用链**；不是单凭类名搜索推断“系统没有 F-owner 边界”。issue 的仓储租约处理及 outcome 的提交/只读恢复语义可以复用设计，不可借用其权限上下文。

### 最小额外工作与 ACL 判断

1. 为 O20 消费制定窄入口契约，绑定既有 scope、原领取 lease、request/registration/route 与 Host capture；把具体生产生命周期、取消与截止位置明确下来，不增加任意调用接口。
2. 新增单独固定摘要的受限 definer，在自身函数体内按精确租户和原租约检查后调用既有 guarded consume；保留原 core/guard owner-only、表权限、lease/ARC 守卫和全部既有 ACL 不动。新入口仅授必要调用身份 EXECUTE，不给 owner role membership、直接表写或 PUBLIC 权限。
3. **这不自动违反“不得放宽现有 ACL”**：新对象上的最小 EXECUTE 与扩大旧对象权限有区别；但新增 F-owner 函数会增加角色依赖，新 schema/routine 也可能触及原闭集目录准入（`migrations/_migration_authority_roles.py:106` 起核对角色共享依赖），必须由正式治理契约处理并实测，不可过滤原校验伪装通过。此处未验证任何新增入口可被当前正式安装路径接纳。
4. 增加具体仓储与生命周期装配，Service 仅持协议；将跨层 DTO 迁至适当公共契约，消除私有 storage 导入；沿真正的 caller 测四故障路径。这是有实质权限/时序语义的新切片，不是补一行工厂注册。

此后才能在真实 Service/composition 路径装配公共 capture reader、独立 relay 与具体消费 owner，并用同一生产路径测试四条跨存储故障。本次不添加假 caller，不把已有替身测试冒称这四项生产验收。

## 验证范围

运行既有投影/编排纯单元、独立原生 SQLite capture、架构硬约束与定向 pyright；它们仅证明现有局部组件未回归，不证明生产装配完成。`dayu/README.md:1379`、`tests/README.md:1271` 已明确局部验证与生产未接通状态，职责内容一致，无需重复改写或覆盖其他写者的 README 更新。

所有命令均先 `source .venv/bin/activate`。实际输出：

```text
$ python -m pytest tests/investment/test_host_send_projection.py tests/services/test_o20_host_projection.py tests/investment/test_architecture_boundaries.py -q
collected 304 items
304 passed in 7.97s

$ python -m pytest tests/application/test_host_store_v3_send_intent_commit_capture.py -q
collected 23 items
23 passed in 6.12s

$ pyright dayu/host/host_send_projection.py dayu/services/o20_host_projection.py dayu/investment/storage/host_send_projection.py tests/services/test_o20_host_projection.py tests/investment/test_host_send_projection.py
0 errors, 0 warnings, 0 informations

$ git diff --check
exit 0; no output
```

304 项分解：relay 仓储 17、Service 编排 11、架构硬约束 276。SQLite 用例单独进程运行；本片没有启动 PostgreSQL 容器或连接 PostgreSQL。pytest 有既存的 asyncio fixture scope 弃用警告与 pytest.ini/pyproject.toml 配置优先级提示，未修改全局配置掩盖它们。

本片唯一新增文件为本核查 artifact。**未提供**真实生产装配四路径测试；已有 28 项投影/编排测试使用替身，23 项只证明 Host SQLite capture。F4-b 维持未完成，不与主线程的 Q60-FORMAL 状态混合计算。
