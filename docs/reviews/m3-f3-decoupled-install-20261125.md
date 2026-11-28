# F3：M3 独立迁移验收与正式端到端缺口

## 结论与边界

- **F3 解耦迁移本地验收通过，等待 owner 独立复跑。**0009 可在真实原0008上安装，不需要 Q60/Q68/Q69。
- 原平台 `public.alembic_version` 保持0008；M3 独立根0009与版本表均在 `dayu_human_session_v1`。
- **正式端到端尚未通过。**现有43项端到端仍使用隔离原生诊断父链；其成功不等于正式 Q60 提供方已安装。
- 没有重跑被中断的567项后台命令，也没有根据其 coverage 文件推断整批成功数。下面仅记录实际已收到输出的批次。
- 不修改 F0 revision/摘要、不修改固定 staged/PREAL 17份字节、不放宽原 ACL、不 stage/commit/push。

## 1. 安装期解耦

`human_session_migrations/versions/0009_human_sessions.py` 已移除安装期 Q60 表、函数和指纹前提。
该 revision 为 M3 独立组件根，不把原平台的版本头伪造为0009，不使用 stamp。

`human_session_migrations/env.py` 在原迁移锁和调用方根事务内：

1. 要求真实 PostgreSQL、无保存点的根事务、原 session bootstrap superuser、READ COMMITTED/可写。
2. 核对原八份迁移源码及原0008头；存在 authority carrier/anchor 时仍读取原 authority/history，缺失/冲突拒绝。
3. 仅在 M3 命名空间创建必要角色、私有版本表和业务对象；未知半成品 schema 不自动接管。
4. 成功后重新核对原头/authority、恢复原 search_path；异常由入口显式回滚整个根事务，不能捕获异常后提交半成品。

未支持的真实0010头仍明确拒绝，不假装成0008，也不宣称 F0 0010 迁移通过。
工作树预存 `_migration_lock.py` 的 source-freeze 差异不在本轮修改范围，不以它冒充本次修复结果。

M3 没有跨 schema FK，包括原 actor FK也移除，以免给原 users 表增加内部触发器、破坏 F0 基线字节。
actor存在性改由 bootstrap-only 的 invoker provisioning 函数显式查询并锁定原 user；决策仍使用原 IAM/RBAC。
五张业务表仍有 FORCE RLS 与 ALWAYS 不可变触发器；迁移元数据只允许 bootstrap，应用/verifier 无表或列权限。

## 2. 决策期显式校验

`require_q60` 用 `to_regclass` / `to_regprocedure` 探测原对象，核对原 AUTH/ACK owner、源码体摘要、
security-definer、search_path/row_security/时区及原封闭 EXEC ACL。缺少原 schema 权限也拒绝，不临时补权限。
AUTH 允许的第二种原 ACL 包含合法 `dayu_published_brief_read_owner`，来源为原 `published-brief-read.sql`；不是新增授权。

`require_target` 在登记、提交的任何业务写入之前，比较同租户：

- `(brief_input_id, brief_input_version, brief_input_sha256)`；
- `(brief_id, brief_version, brief_sha256)`；
- 原简报为 `REVIEW_REQUIRED` 且不可执行、不可 live activation、不可 broker 写入。

原 ACK 写员调用后再次核对返回的完整目标/主体/时间；精确重放也检查原 ACK 行确实存在且匹配。
SQL 稳定拒绝码分别为 `M3_Q60_NOT_INSTALLED`、`M3_Q60_AUTHORITY_MISMATCH`、`M3_BRIEF_TARGET_MISMATCH`。
Python 仓储保留既有脱敏错误分类；测试同时检查底层固定 SQL 错误码与零写入。

安装期不再声明缺失的原 ACK 复合类型，运行期通过 record 读取并逐字段核验。没有简化 Q60 表、函数桩、
普通 bearer 或 synthetic 会话回退。

## 3. 晚装 Q60 的角色处理与原字节

M3 可先建立最小 `dayu_published_brief_ack_owner`：无 LOGIN、继承、成员边、超级权限或 bypass RLS。
原 ACK SQL 的角色创建前缀改为“缺则创建，已有则严格验证，非法即拒绝”；不 ALTER ROLE 修补。
因此后安装原 Q60 不会因同名角色而失败。

ACK 文件从第一条 `GRANT USAGE` 到 EOF 与 HEAD **逐字节相同**，原函数体和原 ACL 未改。
整文件新摘要为 `c7b510e5a48e8efb9ad4b727ba78de7df68d621f2e8508f9f21c255b47d300fe`；
对应唯一 `_ACK_PIN` 已更新。原 ACK 函数体仍为 `55d19b75…568c10`，原 AUTH 仍为 `62d19ee5…f86c82`。

新增清单：`docs/plans/m3-decoupled-install-20261125/manifest.json`。
它固定10个实现/资产文件、两段安装 DDL 和10个 M3 函数体摘要，明确不宣称正式 Q60 提供方或正式端到端已通过。

```bash
source .venv/bin/activate
python -m utils.lint_m3_decoupled_assets
python -m pytest tests/cli/workspace_migrations/test_m3_decoupled_manifest.py -q
```

实际输出：

```text
M3_ASSETS: 10 files / 10 function bodies PASS; read-only; no database
4 passed in 0.18s
```

## 4. 真实0008的三项正向证据

`tests/integration/investment/test_b0_m3_decoupled_install.py` 只经 `_original_cluster` 执行原八份 Alembic revision，
没有 stamp、诊断 bootstrap 或诊断 parent-delta。每项比较完整 F0 基线规范目录字节，含原 lease/ARC 守卫、约束与 ACL。

```text
M3_CLEAN_INSTALL: PASS; platform=0008; M3=0009; original baseline/guards/ACL bytes unchanged
M3_REPEAT_INIT: PASS; object identity/definition/ACL and original baseline unchanged
M3_MIDDLE_ROLLBACK: PASS; new roles/schema/tables absent; original head/catalog bytes unchanged
```

中段失败实际创建前两张业务表后抛错，验证新角色、schema、私有版本表及部分业务表一并回滚。
真实 `run_init_command` 在独占工作区锁下执行原平台迁移和 M3 两个插件，只在后续模型/凭据交互前退出；没有 mock 两个迁移。
原平台迁移不再被 `elif` 跳过。无 Q60 时实际独立 verifier 与原 app 两入口均拒绝，五张 M3 业务表仍为零行。

先前已见实际输出：独立安装文件 `5 passed in 7.46s`；三个集成文件合计 `81 passed in 150.77s`，
分解为正式迁移5项、原生权限/撤销33项、诊断业务端到端43项；这些批次互相重叠，不能累加。

随后仅新增离线、嵌套事务、错误隔离级别、未知半成品命名空间的拒绝测试，未改变部署实现：

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_human_session_schema.py \
  tests/integration/investment/test_b0_m3_decoupled_install.py -q
```

实际输出 `25 passed in 11.50s`：17项纯单元、8项真实0008集成。
新增正式迁移证据不需要重跑诊断端到端、旧后台命令或非测试数据库。

## 5. S4/S5 当前实际状态

短批次回归：

```bash
source .venv/bin/activate
python -m pytest tests/application/test_human_decision_startup.py \
  tests/application/test_service_startup_preparation.py tests/investment/test_platform_config.py \
  tests/cli/workspace_migrations/test_platform_jobs.py tests/investment/test_architecture_boundaries.py -q
```

实际输出 `457 passed in 7.63s`：startup20+66、config89、platform插件6、架构276。无白名单修改。
改动文件 pyright 输出 `0 errors, 0 warnings, 0 informations`；`git diff --check` 通过。
读取磁盘 coverage 并追加上述25项小批次后，Python 总行覆盖率86%；env精确57/71、startup精确471/588，均≥80%。
这不是 PL/pgSQL 分支覆盖率，也不用于推断中断批次的 pytest 退出状态。

诊断业务回归的最新已验不变量文件为
`workspace/tmp/m3-s5-invariants-ffd53ddf6b6c484491eb8b543433e8d4.json`：
144张原表、3张 shadow 资金/订单表、992个原函数定义/owner/ACL、43张收益风险成本证据，禁止写尝试为0。
双入口六种目标字段错绑额外比较五张 M3 业务表和两张原动作表的完整行字节。
晚装前后 M3 函数 OID/xmin 不变，未靠重装 M3 获得成功；这仍是诊断原生数据上的业务证明。

## 6. 正式端到端如何迁移

必须先有可单独验收的**正式 Q60 提供方安装路径**，固定完整父键、guards/roles/codecs/writers、权限与来源，
且与选定的 F0 部署边界相容。旧结构清单与诊断 parent-delta 不承担这个职责。

该提供方具备后，新建不引用诊断起库 helper 的夹具：真实0008 → 独立M3 → 正式Q60安装 →
由正式写员封存 Q53/Q68/Q69/Q60 → 同一真人 Service/跨进程只读核验及全量不变量。
如果正式提供方仍需要改变 F0 共存治理，应另立获批工作单元或重新划分部署边界，不在本次用过滤目录、删 FK、
简化表或替代函数冒充成功。

**因此：F3 独立迁移与决策期拒绝已本地完成；S4 组合回归通过，S5 正式链仍开放。**
本次未推进 F4/F5 分层清理，F4-b 生产 Host 消费调用者接线仍未完成。所有状态等待 owner 独立复跑确认。
