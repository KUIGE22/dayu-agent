# F0 迁移锁 source-freeze 重新定钉审计

## 必要性与直接原因

本次重新定钉有必要，但不是零治理成本的格式更新。
`_migration_lock.py` 在本片之前的未提交改动增加了 `allow_savepoint=False` 参数，
F4/F5 已验收的 profile 安装器在根事务内的安装保存点调用 `assert_migration_lock(..., allow_savepoint=True)`。
恢复旧锁实现会回退该既有改动；只恢复旧钉则会让原 F0 校验拒绝当前实态。

实测在本片修改 F0 之前运行原 `test_b0_f0_alembic.py`，首项 `up-after-commit` 即在
`assert_f0_alembic_sources → _bundle → _frozen → _read_frozen_source`报
`MIGRATION_DAG_ORACLE_MISMATCH`，不是因 Q60 扩展目录或数据库漂移。

## 精确变更

只修改 `dayu/investment/storage/migrations/_f0_alembic_source.py` 的 `_ENVIRONMENT` 中锁文件条目：

| 身份 | 字节数 | SHA-256 |
| --- | --- | --- |
| 旧钉 | 6603 | `67b91943cfbd21445447d291593275f9150a49a2c51af12cfc0e8ea2e52bd461` |
| 新钉 | 6907 | `5ad4ce4590f277d77f57c073a585e6526fb870a2b370f35e1a0070bc24776dd9` |

本次未改锁实现、原 F0 revision、默认根事务拒绝、角色、ACL 或校验断言。
不能因此说整个 worktree 的锁实现相对 HEAD 没有差异；上述参数正是先前已有差异。

## 保护边界与代价

明确记录 owner 所指出的事实：**“这次改动使 `_migration_lock.py` 的冻结保护失效”——准确范围是旧钉对这次已发生的修改的阻断被重新基线化取消。**
旧钉本来会拒绝6907字节的新版本；替换它后，该版本被正式接纳，旧版本不再是当前源码基线。
这项代价不能被“让测试通过”或 owner 对目录扩展的授权悄悄掩盖，故单独保留旧新身份、必要性、变化来源和验证证据。

但不能进一步声称新钉对后续任意改动也失效：源文件大小和 SHA-256 的真实校验仍被原调用链执行。
新测试专门证明后一边界；没有关闭、mock或绕过校验，没有按实际文件动态生成生产钉。
今后冻结文件的任何修改同样必须独立记录理由、旧新摘要及反篡改测试，不以批量刷新钉取代审查。

## 反篡改测试

`tests/investment/test_f0_source_freeze.py`：

1. 从真实 `_ENVIRONMENT` 取得锁原件的钉，将原件复制至独占临时目录，先用原 `_frozen`验证原仓库和副本字节一致。
2. 只把读取目录指向副本，不改源包清单、期望长度、摘要或任何校验函数。
3. 将 `_migration_lock.py` 副本恰好一个字节异或，长度不变，直接再次调用真正的 F0 冻结原件校验。
4. 必须报原错误 `MIGRATION_DAG_ORACLE_MISMATCH`；同时断言仓库锁原件与生产钉完全未变。

它验证的是实际 F0 入口 `_bundle`内部调用的原件校验步骤；不是重新实现一个测试专用 hash 比较器，也不冒称在临时路径重跑了整条 Alembic 图。
原 Alembic 文件重新定钉后另有真实 PG `9 passed in 32.75s`；整套无扩展 F0 回归仍以独立实际完成输出为准。
