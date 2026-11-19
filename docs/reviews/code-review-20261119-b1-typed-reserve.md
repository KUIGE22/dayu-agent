# B1 typed reserve 试点 R4 独立复审

**结论 PASS。生产源码、回归源码和隔离验收证据的开放 H/M/L 均为 0/0/0。**

## 冻结身份

| 项目 | 冻结值 |
| --- | --- |
| Worktree | `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-B1-Typed-Reserve-worktree-20261119` |
| HEAD | `c1315004613c1080c5c6a5973c3a1c0bb780933b` |
| Base tree | `a19450a83fb4f25726288f3a250eab483f12f822` |
| Binary diff SHA-256 | `db80a1a9c09707c83560f9d0cd3958f4de3ee349e54df9c7681463fb2850da28` |
| Accepted plan SHA-256 | `2bc790dc3b3d6d60deb4363dab459e316cd34f08d116204baa41a2991caa3fdf` |
| `dayu/investment/storage/_b1_reserve_pilot.py` | `da424c1b734c051283cf598d487ceeb1cef812c0915722247e3db1da1259b712` |
| `dayu/investment/storage/postgres_jobs.py` | `f3f951f1a8025ff34d01c50bcc9b9be607099c49e0a6712a0706dd8da9fa076c` |
| `tests/integration/investment/test_b0_b1_typed_reserve_pilot.py` | `b08984a364ca5699352fb3eb06cb577caec79e259862e0c98e977138a4139edc` |
| `tests/README.md` | `f117b288b2cfe5b304ea52f9b1dc905429466bfdfbed0db018abb3e6c90b011b` |
| Validation receipt SHA-256 | `1327e7589c5f21f0175df347d0d491a131ce92e3ec6ddb2c662c0ea94c4e9dd2` |
| Backend qualification receipt SHA-256 | `19c20604a2c609fdc05ddbc828bd42eeabfbdd59cfefad04fd96286b768d193a` |

工作树只含上述四个源码与文档改动，`git diff --check HEAD` 通过。现场二进制 diff 与验收快照一致。独立复算回执的 53 个本轮工件和 12 个前驱诊断工件摘要，并核对前驱后端准入回执。原生运行前后校验同一 HEAD、tree、Git 状态、补丁及 19 项输入，前后校验输出字节一致。

## 审查结论

- 原 `JobService` 通过仓储公开入口完成三项准入操作。私有 V2 在缺少准入值时在 Session 前拒绝。其他仓储业务入口有零物理 checkout、零 SQL 回归。真实 app 在 F0 权限下走历史 raw 预留会收到 `42501`。
- 正向预留使用 owning Session，在同一物理连接通过后端核验，再设置租户、获取组织根锁并发起一次原生五参数 V2 调用。仓储完整校验 26 个持久字段和 3 个结果字段，提交关闭后返回原公开投影。历史 `EXACT_REPLAY` 两个时钟均为 NULL。SQLSTATE 和主消息映射关闭，输入原 token 在应用中只以摘要绑定给 lower。
- 独立原生目录基准核对 24 条策略、60 条表权限、152 条列权限、26 个 ARC 列、31 条约束和 8 个唯一索引。源码将这些完整投影与原始安装夹具独立生成的固定摘要比较。真实策略放宽和列更新授权变更都在签发前触发指定差异。
- 真实 COMMIT 后关闭原 psycopg 后端并注入确认丢失。独立观察读到唯一持久 ARC，新后端只用原完整句柄回读同一 ARC，存量比较覆盖 Job、attempt、lease、event、receipt 及其他租户。后续真实领取的活跃槽冲突命中 `P0001/AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY`，原尝试仍可精确回读。
- 租约与截止时间反例由独立 PostgreSQL 后端持有原 Job 锁直至跨过数据库时钟边界。竞争用例先观测真实等待，再验证同键只创建一次。取消及错误租户、Job、attempt、token 和 fence 均有拒绝与状态复核。
- 错接覆盖 app 连接错到其他实库、可信 app 持有原后端而观察端错接、以及独立 nonce 原语在异库无法匹配。同一数据目录重启保留系统标识并因 postmaster 世代变化拒绝旧准入。错 LOGIN、错有效角色、陈旧 nonce、错后端启动时间、错登录及数据库标识、名称恢复失败均有指定拒绝。R4 逐项观测失败事务的 checkout、真实 rollback 和 checkin，并在同一 psycopg driver 验证 PID、原 `application_name` 与会话及有效角色。无业务 SQL 和持久变更。

## 证据与边界

- 隔离 PostgreSQL 16.14 主回归 12/12，通过耗时 50.55 秒，零跳过。逐个匹配收集树、回执节点和原生成功行。原四原生函数 ACL 及两个 legacy reserve 场景另有 3/3。主机回归 2942/2942，Ruff 通过，Pyright 0 errors、0 warnings。各运行退出码为 0。
- 隔离 guest 前后均为零容器、零卷，三个默认网络的 ID 相同。原 Docker context 和 profiles 名单一致，临时 guest 与归属磁盘已删除，临时宿主测试目录已清理，清理退出码为 0。此结论来自固定执行证据。
- 证据范围为合成数据、受限 app、独占 PostgreSQL 和测试夹具签发的准入。后继 attempt 的场景用真实队列恢复和领取，在夹具中还原经原生结果校验的历史 ARC；该场景不代表生产历史导入接口或权限。正式 F0 启动准入、其余三个 B1 调用、G2 授权、绑定/HOLD、Host/broker 动作和生产部署均未在本轮验收。未接入真实市场数据、资金或券商。
- 本轮独立复审通过读取冻结源码与证据完成。未执行数据库、未改动工作树，只在外部证据目录保存本文件。
