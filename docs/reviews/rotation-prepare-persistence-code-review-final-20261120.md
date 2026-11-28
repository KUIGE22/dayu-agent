# Host Store V3 首段 PREPARE 物理写入与冷读独立代码复核

**PASS，开放 H/M/L 为 0/0/0。**

| 冻结对象 | 值 |
|---|---|
| 已接受计划 HEAD、Tree | `858e832b2332bde8885f650d1e1fca5c6c57fc3b`、`e67eaefc46a0b30b489be22aa3898b6f0bc42086` |
| 候选 Tree | `7a209448b6887b00ddb36e17b4dbd1a62b28ecc3` |
| 实际 full-index binary patch SHA-256 | `007eb4eb6e4ada0b64daad7205896bb7202ec1636e0bcbca4a3553768d3d5332` |
| 四路径 source.sha256 | `bf6963c31379f8191c668706fce6881b65dbc35dd7db6d4bc8af1d99ee42332c` |
| 生产与测试文件 SHA-256 | `fad16dd63454886260328c15acb29cd5643f7ee701dcf333de62af0c9a6db450`、`455aa48bf8fd6ae491044707a1ede8ac172d551749771654bbbfa32ad020f8ac` |
| R1/R2/R3 独立计划复核 | `e063f1ee8ac0d2d37dfbc09a511a59f926d39b3001ee9fa59f88e6fce509bd34` |

工作树 HEAD、四路径与 SHA-256、候选树路径、实际 patch 哈希均与冻结相符。git diff --check 通过。独立复核未改 Git。

- M1 已关闭。确切 b7f5 合成库提交真实原 C/B1a INIT 后，临时关闭 CHECK 克隆 id=2 的 writer，再恢复原设置，目录仍精确。初始实现只选 id=1，冷读返回 OPEN，真 PREPARE 能提交，冷读仍接收该回执。修复在同一 root 先用仅含主键的 LIMIT 2 核对实际整个 writer 表，再读取原 19 列。同一独立探针拒绝了冷读和写入。专项实测拒绝先于 SAVEPOINT、INSERT、CAS，原 INIT 和两条异常 writer 测试数据保持原样。
- 两次流读取使用同一根写事务及完整实际 106 列。独立 INIT、M、定义 tuple、空 SEALED 和原 writer 19 列均受核对。中间条目以原封闭 mutation 区间、version 1、MUTATION、裸 request/result SHA 和 identity-only 拒绝早先或伪装 PREPARE。原 boot/UTC lineage 验后接受一次 owner 样本。实际 k0 容量计算先于原保存点，原 106 INSERT/旧 19 列 IS ? CAS/两项 typed 读回共用固定尾段。
- 冷读从实际前缀导出 R/I、前驱 boot/epoch/head 和 M，复核末条 request/body/result，再从持久 post mono 和原 A0 重算 T。健康 OPEN 返回 None，健康 ROTATING 返回原 A0。冷读无时钟与 DML。实际子进程覆盖 INSERT、CAS 和 COMMIT 后无 ACK，另覆盖实际 T 篡改和可重封却不合真实前缀的拒绝。
- SQLite 3.50.4 独立核原 106 列实物查询无需 temp sorter。预设 native 低限值 122880 后，两个实际扫描及 SAVEPOINT 均保持原值。只读 native `interrupt()` 触发固定错误并恢复原 1,000,000,000 限值，同一独立只读快照随后回读 exact PREPARE。1 MiB 损坏值在 Python decoder 前拒绝。退出先关闭游标再恢复并核对限值，无法确认则走专用 unusable。

独立专项 **83 passed**（4.45 秒，禁用 pytest cache）。总控综合 **981 passed、8 skipped**（62.17 秒），五阶段真实 wheel 构建和安装通过，P0 `NOT_ACTIVATED`。综合日志 SHA-256 `2bff33f74f95ef34bf6f3a99a4b61e1ef4834c9642fb09ef717ac33032d59d02`。[综合日志](combined.log)

总控以同一冻结生产代码在物理 SQLite 文件布置一条原 INIT 和 65,534 条合成 identity-only 前驱，实际提交第 65,536 条 PREPARE。全新只读连接回读精确原 A0，SEALED checkpoint 行数为 0。22.261 秒，证明 SHA-256 `06af7bf4e54efa2f172de4461771384db0c06d9d7fe02c4f3f0c2fd840e3f372`。[满段证明](../prepare-persist-full-segment.Jkh9sA/result.json)

全部验证使用合成数据。本次覆盖原生首段恢复组件，正式唯一 owner 路由、44 条注册及归档文件处理仍需集成。
