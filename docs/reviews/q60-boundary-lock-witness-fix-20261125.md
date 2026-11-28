# Q60 三根表边界用例：迁移锁重复获取修复

## 根因与责任

这不是用例未开启根事务，也不是原锁检查或 `allow_savepoint` 过严；是新增 M3 实库读回的调用错误。
本机原样复现 owner 的组合，得到 `63 passed, 3 errors in 3.87s`。
具体堆栈是 `formal_m3_pg → _migrate → upgrade_human_session_schema → require_human_session_schema → acquire_migration_lock`。
此时 M3 Alembic env 已在同一个 PostgreSQL 根事务获取原迁移锁；读回再次 acquire，违反原函数要求“获取前锁行数为0”的约束。
本机实际拒绝点为锁文件133行的已有锁检查；不将转述的102行/INTRANS判断推断为另外一个已证实根因。

fixture 原本使用 `engine.begin()`，并未绕开真实 PG 迁移路径。
`allow_savepoint` 只影响 `_require_driver` 是否允许 SQLAlchemy 保存点；它不改变 `_probe` 的事务身份、
顶层xid、后端、物理连接或唯一排他锁检查，也不使 acquire 成为可重入接口。

## 修复

- M3 env 将**真实获取的** `MigrationLockWitness`通过既定 `M3_MIGRATION_LOCK_KEY`移交给调用方。
- `upgrade_human_session_schema`严格检查该值类型，再将原 witness 传给目录读回；缺失时拒绝，不重取锁兜底。
- `require_human_session_schema`必须显式接收 witness，前后调用原 `assert_migration_lock`；不自行 acquire。
- 边界快照和三个根表用例在自己的根事务只 acquire 一次，M3/原 F0 目录校验共享同一 witness。
- 其它直接目录读回的测试也按所属根事务传入真实锁；未 mock锁、未调整锁行数、未放宽 INTRANS 或保存点条件。

没有修改 `_migration_lock.py` 的实现或冻结钉来修这个错误。
先前单独的 source-freeze 重新定钉见 `f0-migration-lock-rebaseline-20261125.md`，不是本错误的解决手段。

## 实际输出

```text
$ source .venv/bin/activate
$ python -m pytest tests/investment/test_f0_extension_manifest.py tests/integration/investment/test_b0_q60_formal_boundary.py -q --tb=short
66 passed in 6.25s
```

66项为声明纯单元57、边界文件9（含五条标志篡改和三个真实 PG 根表反例）。
三条根表仍实际执行原始 CREATE、原迁移锁、原 F0 目录拒绝、根事务回滚和双头/目录逐字节比较；没有删掉负例或改期望绕过。

```text
$ python -m pytest tests/integration/investment/test_b0_q60_formal_predecessor_contract.py tests/integration/investment/test_b0_m3_decoupled_install.py tests/investment/test_architecture_boundaries.py -q --tb=short
285 passed in 21.26s
```

285项明确是原0008正式 M3 迁移8、真正0010前驱1、架构硬约束276；不与66项累加。
真正0010前驱已按 owner 后续裁定改为 M3 正向接纳与精确重放，仍通过原 P/B/F/E/I 和当前目录校验。
新增缺 anchor、同头目录漂移拒绝后，独立前驱测试实际 `1 passed in 6.86s`。

owner 中止的整套 F0 回归没有完成，不声称452项全过；没有重跑那个被中止的旧后台命令。
