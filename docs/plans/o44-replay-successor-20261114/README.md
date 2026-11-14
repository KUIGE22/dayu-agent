# O44 重放候选修订

本目录保留原 O44 私有写入口的候选修订。输入为 2026-10-25 封存的 `06-O44-complete-proposed.sql`，SHA-256 为 `e90d7bd393fc6d1f7ae2e4ed4aec0ef4ca77b881738123729d8f1e7ce79745a9`。验收依据为原设计 §13.1 和 HX-270，设计文件 SHA-256 为 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。

- 规范 JSON 编码器返回 `bytea`。哈希使用原字节，拼接标记显式使用 UTF-8。纯规划测试覆盖创世与开仓，分别在 PostgreSQL 的 `hex` 和 `escape` 输出模式下对照独立计算。
- 新经济提交和重放均从锁定的 Q15 头沿完整前驱三元组回溯，核对 Q74 回执总数、确定性 UUID、各序号允许的操作类型及摘要。重放用原回执的前驱重建请求。已有请求字节冲突报 `23505 / ECONOMIC_IDEMPOTENCY_CONFLICT`。头部、前驱链或祖先回执失配报 `23514 / ECONOMIC_COMMIT_CHAIN_INVALID`。
- LOT 和 RESERVATION 在首次写入与重放时都核对同一 ECONOMIC_COMMIT 回执的操作类型、清单摘要和时间，失配报 `23505 / PROJECTION_IDEMPOTENCY_CONFLICT`。首次写入可引用同事务先插入的经济回执，之后才推进 Q15。重放保留原投影回执和原观察值。

隔离测试用封存 P1 表、物理外键、RLS 和补齐的夹具 owner 权限验证候选。候选 SQL 位于设计目录，尚未接入迁移。

LOT 和 RESERVATION 仍依赖封闭调用链保证所引用的经济提交是当前链成员，或是同事务等待 Q15 CAS 的合法后继。独立的历史投影重放尚未重验锚点对当前 Q15 头的祖先关系。目标部署还需核对原 owner 的执行及行锁权限。
