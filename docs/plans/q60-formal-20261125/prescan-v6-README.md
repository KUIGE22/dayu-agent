# Q60 v6 前离线静态预扫

本预扫不连接数据库，不执行 v5/v6，不修改已封存 v4/v5、固定 SQL、F0、ACL 或原 writers。
它只证明当前生产执行分派会在“创建前静态阶段”接受或拒绝固定源，不证明 SQL 可安装、
目录验后可通过或依赖完备；`installable=false`、`live_acl_verified=false` 保持不变。

## 范围与方法

输入是 `dependency-closed-run-v5.json` 的 3693 个 `not_run_after_stop_units`，并以 v5 已通过的
2527 个单元作正对照；另将 v5 失败的 `a015:p2533` 作 task2 部分索引修复回归对照。
步骤、单元和原 selector 分别从封存 `body-order-f0-provided-v1.json`、
`install-order-f0-provided-v1.json` 及 `_unit_source` 重放，资产长度、整文摘要、selector 和片段摘要仍由现有入口验证。

分派与真实执行器一致：

- `ALTER` 使用 `compile_alter_source`；`ALTER TABLE ... ADD CONSTRAINT` 仍按 constraint 分支。
- table / CHECK constraint / key constraint 分别使用 `compile_table_source`、`compile_constraint_source`、
  `compile_key_constraint_source`。
- index / trigger / policy 分别使用 `_index_source`、`_trigger_source`、`_policy_source`。
- function / type / view / ACL 分别使用 `compile_function_source`、`_compile_type`、`_compile_view`、
  `validate_acl_source`。

正对照 2527/2527 全部静态接受，v5 失败对照 1/1 在 task2 修复后静态接受。
after-stop 为 3560/3693 接受、133/3693 拒绝。接受集合包含 grant 1765、function 1116、
table/ALTER TABLE 359、policy 117、index 115、trigger 79、type/ALTER TYPE 9；“静态接受”不等于实际通过。

## after-stop 拒绝分组

| 类别 | 命中特性 / 当前诊断 | 步骤数 | 代表 step | 原 SQL 片段 | 判定 |
| --- | --- | ---: | --- | --- | --- |
| function | `RETURNS TABLE(...)`，`Q60_POST_CREATE_SOURCE_UNSUPPORTED` | 58 | `a090:s0003` | `RETURNS TABLE(last_ordinal bigint,event_manifest jsonb) LANGUAGE sql ...` | (a) 需完整输出参数/返回行类型目录验后 |
| function | 返回 typmod `character(64)` / `char(64)`，`Q60_POST_CREATE_SOURCE_UNSUPPORTED` | 23 | `a101:s0001` | `RETURNS character(64) LANGUAGE sql IMMUTABLE ...` | (a) 需证明 PG 对函数返回 typmod 的保留/折叠语义 |
| table | 内联 PK/FK 及 CHECK/DEFAULT/UNIQUE/GENERATED 的复合 CREATE TABLE，`Q60_TABLE_COLUMN_UNSUPPORTED` | 23 | `a066:s0002` | `threshold_policy_version bigint NOT NULL CHECK (...), ... PRIMARY KEY (...), FOREIGN KEY ...` | (a) 需同时验列、隐式索引、约束、依赖和 default/generated |
| schema | 尚无 schema CREATE 静态/验后 handler | 5 | `a076:s0002` | `CREATE SCHEMA dayu_outcome_held;` | (a) 需 namespace/owner/ACL/依赖精确差集 |
| trigger | constraint trigger + `DEFERRABLE INITIALLY DEFERRED`，`Q60_TRIGGER_SOURCE_UNSUPPORTED` | 8 | `a083:s0035` | `CREATE CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY DEFERRED ...` | (a) 需 tgconstraint/延迟性/依赖全量验后 |
| trigger | `WHEN (...)`，当前到达 `Q60_TRIGGER_FUNCTION_REQUIRED` | 3 | `a100:s0012` | `FOR EACH ROW WHEN (OLD.state='INELIGIBLE_NO_EFFECT_CLOSED') EXECUTE FUNCTION ...` | (a) 需源谓词与实际 `tgqual` 原生结构比较 |
| trigger | `UPDATE OF column`，`Q60_TRIGGER_EVENT_UNSUPPORTED` | 1 | `a103:s0011` | `BEFORE UPDATE OF checkpoint_id ON ...` | (a) 需 `tgattr` 列号/名称绑定验后 |
| view | security-barrier 多表 JOIN + 行构造等值连接，`Q60_VIEW_COMPLEX_FROM_UNSUPPORTED` | 6 | `a152:s0001` | `FROM ... AS c JOIN common_outcome_snapshots AS p ON (c....)=(p....)` | (a) 需完整 query tree、列绑定、security barrier 及依赖验后 |
| view | `ALTER VIEW ... OWNER`，当前 ALTER AST 只接受 table | 6 | `a151:s0001` | `ALTER VIEW ... OWNER TO dayu_platform_function_owner;` | (a) 需 view relowner、row type owner、ACL/shared dependency 传播验后 |

上表 9 组互斥，合计 133 步。本轮没有发现新的 (b) owner 裁定项：这些原 SQL
已在活动图中且对象类别明确，问题是本地 parser/verifier 支持不完整，不是是否允许替换 guard、
改 ACL 或改固定 SQL 的业务裁定。但不得因此直接放行；每组都必须在真实 PG 上建立独立源语义、
完整目录差集、错语义负例和整根回滚证据后才能消除拒绝。

## 已 blocked 的 (c) 组

以 v5 `blocked` 单元反查 active policy 的 `static_unresolved`，五组彼此无重叠：

| 已知组 | blocked 步骤数 | 处置 |
| --- | ---: | --- |
| unparsed | 45 | 已 blocked；不用本轮 parser 预扫解锁 |
| implementation conflict | 12 | 已 blocked；保留原实现冲突边界 |
| generated | 13 | 已 blocked；不把生成物静态可读当执行授权 |
| extension | 4 | 已 blocked；不安装/假定外部扩展 |
| 跨迁移 ACL | 5 | 已 blocked；需原 ACL 前置与 owner 边界，不改授权 |

(c) 并集为 79 步。v5 总 blocked 为 118；余下 39 个是其它已记录的外部前置、
reference scope、replacement 或 barrier 边界，不冒充上述五个指定数字。

## task4 实施后复扫（2026-11-26）

本轮未运行 v6。以封存 v5 `not_run_after_stop_units` 反查当前 creation policy，并对每份可读原件重验
asset 长度/SHA、selector 和语句 SHA 后，原 133 个静态拒绝中 128 个已被严格 parser/verifier 接受，
剩余 **5** 个均为 `CREATE SCHEMA`。该复扫只计静态可达性；真实 PostgreSQL 语义证据由各组独立测试承担。

| 组 | 原拒绝 | 实施后剩余 | 状态 |
| --- | ---: | ---: | --- |
| function `RETURNS TABLE` | 58 | 0 | 已完成；真实 PG 核对 `record`/`proretset`/`proallargtypes`/`proargmodes`/`proargnames` |
| function `char(64)` / `character(64)` | 23 | 0 | 已完成；PG 16.14 实证 typmod 不保存在 `pg_proc`，仅核对 `bpchar` 基类型 |
| 复合 `CREATE TABLE` | 23 | 0 | 已完成；列、default/generated、约束、隐式索引、依赖及对象闭包均验后 |
| constraint/WHEN/UPDATE OF trigger | 12 | 0 | 已完成；`pg_trigger`/`pg_constraint`/`pg_depend` 精确核对 |
| security-barrier JOIN view | 6 | 0 | 已完成；6 份固定原文在真实 PG 逐份执行、验后并整根回滚 |
| `ALTER VIEW OWNER` | 6 | 0 | 已完成；6 份固定原文核对 relation/row-array type/ACL/shared dependency 差量 |
| `CREATE SCHEMA` | 5 | 5 | **待 owner 裁定**；未实施、未放宽 |

### 待 owner 裁定

`CREATE SCHEMA` 的精确验收必然覆盖 `nspacl`、owner 及 shared dependency，属于 ACL/permission 语义扩展；
task4 规定命中该边界即停止该组。请 owner 决定是否显式授权在既有严格 ACL verifier 边界内新增
schema create verifier。未获授权前，上述 5 步保持 fail-closed；(c) 五组 79 步 blocked 状态不变。

## task5 完整集回归与定向复测（2026-11-26）

从 `/tmp/q60_freeze_task5.txt` 的新冻结点运行 Q60 CLI＋integration 完整集，实测为
`1377 passed / 54 failed / 21 errors`。其中 task4 回归为 51 failed＋21 errors：保护快照比较器
未处理新增标量指纹、runtime-obligations v3 仍固定旧 handler 字节，以及旧 view 用例仍要求
受限 JOIN 必须拒绝。修复未跳过任何目录字段：标量指纹改为精确相等，行集仍逐行保护；
v3 报告重算 task4 七份明确来源 pin；已有固定原文真实 PG 正/负例覆盖的 JOIN 不再放在 unsupported 矩阵。

修复后受影响文件定向复测实数为 `181 passed / 3 failed / 0 errors`：pending-obligations
`67/0/0`；guard/surgery/type-view 合跑 `78/1/0`；resolved-creation `7/1/0`；parent-read
`29/1/0`。余下三项均非 task4 handler 放宽：type-view 为 catalog 后台时序的单字节漂移；
parent-read 为其他会话的 migration authority identity conflict；resolved-creation 到达既有
`ix_q1_outcome_readback` 后按 `42P07` fail-closed，旧测试允许列表未包含该真实 SQLSTATE。
因单份 resolved-creation 复现耗时 `2782.94s`，未再启动预计两小时以上的第二轮完整集；
因此不把定向结果推算成新的完整集通过数。`installable=false`、`live_acl_verified=false`
及 v5 封存状态均不变，本轮未运行 v6。
