# A2.1 RUN 两项私有观察代码独立复核

结论 PASS，开放 H/M/L 为 0/0/0。范围为已接受 R2 的两项私有 SQLite 处理、编解码、原读合同和 P0 临时分发回归。只使用合成输入。

- R2 SHA-256 `41c5caff68d112b54e7009fb4b2484d0108d3b17e27508ee78f694647349f821`，基线 `92b462878284afcd2051b7401618653a4c0e6032` / `e3774219f312ab2819f97a4c6c7d57fc0d07b0c0`，候选 tree `3b01a8776e2c7f1857740bb3a9313e6d6f26c070`。现场六文件、状态、基线到候选的 full-index binary diff 均逐字匹配。清单 SHA-256 `6e2b9c3d33454706f78eb50eff3ba596d786794ae317800eb2cbefc5199a83fd`，patch SHA-256 `7ef93a6c8edefdaf6baaaa81bf4fb235d12983c68cea7791b3389d87f5422565`。
- Contracts SHA-256 `45c98ef0a95a560464f872223f4ac8f26395e1383f82a06a630f3b15db454375`，handlers `8cb5cd0087b8ca53f5509afdc1fa4bc7b3f256d5a11e68f90607d30588ed7e3b`；新增 RUN 测试 `170b7c2402cd44cd942ae76d46840004020d91ea42350e5a12b157b68ead1632`。c07 DDL、legacy registry/migration、fence、原 RunState 和 P0 入口与基线逐字一致。
- 独立检查两项 wire 的四种请求、204B 公开单行锚点、空数组根及逐字回编。公开 19 字段与 SQLite 私有可见性分开，JSON 原始拼写及 REAL 实际位型保持，旧取消谱系及缺失形状保持。最终生产源的独立 c07 原生/stdlib CBOR 金样 24/24，覆盖三种库编码、真实 COLLECTING/OUTCOME_VISIBLE、普通和 OWNER 筛选、literal hidden/absent，证据 SHA-256 `f7496ce1c134fc87f1061bec7f161bab6d470e0a8637b7dadc9b540e7e54d774`。
- 独立 trace 证明两操作在任何 runs 查询前只读同一 writer。实际 c07 WAL 合成 commit 插在旧 writer 读取后，原只读连接依然得到 epoch1/旧头/旧 run，换连接得到 epoch2/新头/新 run。精确选择前置 count，4097 个 PID 粗候选在 OWNER 谓词下保留 1 条，ACTIVE 同 4097 条在排序和大字段读取前以 INTERNAL_INTEGRITY 拒绝。独立实际总响应 67,108,863 和 67,108,864 字节可用，多 1 字节稳定拒绝。
- 实际 SQLite 3.50.4 自三库编码的 SQL 排序器 `MakeRecord` 各宽四项，只有短的原生 ID/时间键，无 metadata/error payload。物理投影按原 PK 索引补全单行，UTF-16le 同时间 PK 的不同顺序保留。坏字段、坏类型、未知选中 visibility 在新测试实际到达读侧拒绝，原有效 PREPARATION 与缺失逐字同结果。
- 独立 focused 222 passed。作者 broad 与终端证据对同一候选 618 passed、1 skipped、1 deselected，branch coverage contracts 98%、handlers 97%，Ruff 与 Pyright 通过。broad 日志 SHA-256 `6505bcffaacacbaa1e1bacd738999dc00f3a3107d61720d51ee2d9d0b7a2d463`。独立检查 actual wheel 回执 SHA-256 `85a22cbbae23281fbea6f6cd26e0155f7bb5f7e2b4b4f59691ce2b3a76dcedeb`，wheel `605b48c6cc2609e991d4896933762d7f9daa9258f63c4f1f777a9a3d1fca3c03`，安装 console 返回 NOT_ACTIVATED，临时根已清理。
- 只编译 RUN_READ_V1/RUN_LIST_V1 两项，固定 44 项顺序仍缺 35。实际 peer/transport、完整注册 M、启动和写入授权仍需后继验收。复核期间未写主工作树。
