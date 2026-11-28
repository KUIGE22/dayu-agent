# O19/O20 R2 原领取凭据的传输补充

父计划为同一证据目录的 `plan-20261119.md`，SHA-256 `ac089ba9e051402cd080cf8392e83b8203120bc2839b07558e0265aea0c6c8e1`。工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O19-O20-Hold-Bind-worktree-20261119`，干净 HEAD `3a6eed0eba35498a7cc682a9df5270335c6a546b`、tree `dd0cae914573683665a6e72b8f7e5033486395a5`。本补充只约束 R2 的原 token 参数。O19/O20 锁序、身份前像、返回和重放合同沿用父计划。

## 唯一允许的参数传输

1. 由受保护的隔离 provisioner 创建并持有真实 tenant LOGIN 的专用 Engine。采用 `postgresql+psycopg`、`hide_parameters=True`、`echo=False`，关闭 SQLAlchemy/psycopg SQL 参数、协议 trace 和应用 bind/异常原文记录。沿用已验收 `dayu/investment/storage/postgres_published_briefs.py:334–347` 的边界，原文件 SHA-256 `cff3c40b15874665651b01a2b384c2ab0ad6199386c8e841541c32fcac6b2c59`。
2. 每次调用在 checkout 后、原 token 转换和 lower SQL 之前核对同一个物理 `PsycopgConnection`，`autocommit=False`，`driver.cursor_factory is PsycopgCursor`，无既存事务。这里的 `PsycopgCursor` 是 `psycopg.Cursor` 的原类。精确身份检查拒绝 `ClientCursor` 和其它 cursor factory，即使 Engine 已设置 `hide_parameters=True`。禁止以客户端插值、`mogrify`、`literal_binds`、SQL 注释或 GUC 传递 token。
3. 启用隔离 LOGIN 前由同一受信 provisioner 从实际 PostgreSQL 核对 `log_parameter_max_length=0` 与 `log_parameter_max_length_on_error=0`。每次拥有根事务的受限 adapter 使用**不带 token 的检查 SQL**，在同一物理连接、同一根事务下，在调用 lower 之前检查 `pg_catalog.current_setting('log_parameter_max_length', true)` 和 `pg_catalog.current_setting('log_parameter_max_length_on_error', true)` 的 exact text 值均为 `"0"`。未知、不可见、不同形状或任一非零值即稳定仓储拒绝并 rollback/close。生产或未获准环境的设置不满足时拒绝进入链路，适配器不自动改变数据库日志配置。隔离 provisioner 保持从该检查至写事务完成的日志配置受控。
4. 只有以上检查和原 R2 的 scope/actor/GUC 核验全部通过，才在固定 SQL 中向同一 PostgreSQL 后端以 extended protocol 的服务端 `bytea` bound parameter 发送 exact UTF-8 原 token。仓储不从 DBAPI 异常、游标/请求 repr、SQLAlchemy 事件、trace 或结构化字段发出 statement 参数。lower 对原 64 ASCII 小写 hex 以 PG core SHA-256 独立计算并比较原行，仅摘要进入私有 lower 和持久化。失败只返回原 R2 有限错误，原异常链、SQL 参数与 PostgreSQL detail 不进入外层报告。

## 原生与主机验收

- 主机精确验证非 psycopg、autocommit、`ClientCursor`、任一日志值非零或缺失时 0 次原 token bind、0 次写入口调用，且 rollback/close；正例检查前置顺序和同一 driver。即使开启 `hide_parameters`，ClientCursor 仍须有独立拒绝断言。
- 在专属合成 PostgreSQL 以一次真实领取保留的原 token 作 canary，使用获准 driver 与另一独立观察连接，让本次真实下层调用在已知目标行锁等待。记录 `pg_blocking_pids` 和目标关系，断言等待 backend 的 `pg_stat_activity.query` 为固定 SQL 和服务端 bind 标记，并在进程内检查无 token 原文、SQL literal 或 bytea 十六进制表示。检查脚本只输出定位、标记结果和通过/失败布尔值。
- 同一 guest 托管日志分别观测实际成功和实际到达 lower 的错误路径。检查两项设置有效，比较 PostgreSQL 服务端日志、适配器可见错误和捕捉的应用日志，证实无 token 原文、其 bytea 文本表示及参数错误回显。测试应有实际正向 statement/错误可见性而非空日志。canary 检查与原日志读取只在授权隔离测试进程，回执只保留安全摘要、退出和结果，禁止打印 canary 或含可疑参数的行。

## 历史分流优先于首次准入

本节替换父计划中 Q12/Q24/Q25 锁定谓词、首次检查时点与已提交历史的准入细节。

1. 按 R2 原顺序拿根、Job、当前及历史 attempt/lease 与 ARC 锁。parent helper 用 Q12 的已批准 T/E/D/U、input/evidence 全不可变键 `FOR UPDATE`，再按原不可变 PA、MP 键分别对 Q24/Q25 做 `FOR SHARE`。这三次锁定只按原不可变身份，不以当前 Q12 ELIGIBLE、当前 Q24 ACTIVE、时窗或期末为 locator 条件。关系缺失或原全键漂移即拒绝，不能换候选行。按原 Q26→Q27→Q28→Q29→Q30 次序读取既有事实。
2. 先在锁下分类是否已提交 Q29。历史须证明真实 retained 原 ARC 与原领取 token/fence/attempt、Q29 exact PRIMARY 和 Q30 原 BOUND/ordinal0、Q27 原 HOLD 全键及 Q28 原 HOLD/ordinal0，以及原批准 Delivery 和原 static 比对。历史不检查当前领取或当前 Job 状态、不要求取消位为空，不要求当前 Q12 ELIGIBLE、Q24 ACTIVE、当前在预算和价格期间，也不重新采样 PG clock。使用历史 Q30 原 bytes 复算可审计的原授权与绑定，零新 ID、事件、DML 或发行。后继 attempt 即使存在，只有持有原凭据可回读；后继 attempt 自己的凭据不获得原绑定。
3. 本轮历史投影限于 Q27 仍为 `HOLD_COMMITTED/v0`，Q29 处于 `BOUND_HOLD_COMMITTED/v0` 或具有原 R3 双真源与匹配 ordinal1 的 `SEND_AUTHORITY_ISSUED/v1`。Q27 经 O32 进入终态或 Q29 再进其它后继态，返回 `P0001/PRIMARY_HOLD_BIND_HISTORY_UNAVAILABLE`，不切到首次分支。无确切 Q29 却已见 Q27/Q28，或已有 Q29 但基础关系不完整，属于 lineage 不完整，零补写。仅历史确切未命中且没有孤儿时进入 fresh，再核验当前 Q12 ELIGIBLE、Q24 ACTIVE、Q25 SEALED、Q26 ACTIVE、匹配当前 lease、取消位及一次锁后 clock 的价格/预算半开窗和 deadline 边界。
4. 原生观察用真实合法 Q24 ACTIVE→FROZEN、独立 PG clock 跨过原 lease 或 Job deadline，独立连接与新 backend 保留原 P/Q29/Q30 投影，重放返回同一 `BoundAgentInvocationV1` 且无新的 clock、ID 和 DML。另用兼容原 owner 的实际 Q12 后续状态推进时验证历史仍可读。若已批准夹具在此 slice 内没有该后续入口，原生规划回执明确记录该个别场景，代码与闭合谓词测试仍须证明历史绕过 eligibility gate。首次在同一冻结/过期条件下以没有 Q29 的目标失败。另测真实 R3 issue 后历史回读只确认原绑定，在 O32 终态和非本轮 Q29 后继分支获得固定 history-unavailable。保持完整关系与原权限复核。

## O19 私有 ABI 补入调用所需的 invocation 全键

父计划 O19 私有签名替换为
`dayu_platform.admit_model_budget_v1(p_account dayu_platform.model_budget_accounts,p_expected_hold dayu_platform.model_budget_reservations,p_expected_effect dayu_platform.model_budget_effects,p_invocation_id uuid,p_invocation_version bigint)`，原 3 个 composite 返回顺序保持。调用仅从拥有原全部锁的主桥进入。检验 `p_invocation_id` exact 非零 UUID、`p_invocation_version` exact bigint 且 staged v1 为 1；从锁定 Q26 全键、已核 subject、两项 invocation 和确切金额按 R2 定义重算 reservation UUID、`reservation_fingerprint` 与 Q28 `effect_fingerprint`，逐字段比对预期 Q27/Q28 后才写。无损接受原私有零额资格，下层自身仍做相同重算。变造 ID/version 的私有测试须到达实际 O19 身份校验且完整回滚。外部 `bind_staged_primary_with_hold_v1` 的 7 参数不变，也不新增任何 EXECUTE、角色成员或 DML 权限。
