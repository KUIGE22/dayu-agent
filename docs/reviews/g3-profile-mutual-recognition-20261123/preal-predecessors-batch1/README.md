# 批次一固定资产

这九份 SQL 是原文件的逐字节副本，安装时仍逐份核对模块内的 SHA-256。不依赖 `tests` 导入、外部归档目录或环境路径覆盖。

- `001_schema.sql` 至 `007_grants.sql`：来自交接书指定的仓库外 `full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/`，七份摘要与交接书相同。
- `p1.sql`：来自 `tests/integration/investment/fixtures/q11_q12_q14/p1.sql`，摘要 `1d20303a7261be1eb4ca7178864311b117b562b1fe68ddcd9bb6bdfb88d843d1`。这是实际 phase 调用链所用的子集，纠正交接书将多个同名资产当成一个的假设；不是 q71 或 q15_q74_genesis 的替代版本。
- `phase.sql`：来自 `tests/integration/investment/fixtures/q11_q12_q14/phase.sql`，摘要 `867bef14f122d5f0b4a64c3ae5c164c4012e31c53a7f0ec70709a1b0695e7975`。

接口为 `utils.install_preal_predecessors.install_preal_predecessors(conn, *, expected_database, expected_system_identifier, expected_database_oid)`。调用方传入非自动提交的 psycopg SQLAlchemy 根事务和独立取得的目标身份，成功后自行提交；失败会回滚整个根事务，包括调用方之前在该事务内的写入。禁止在保存点中调用。

模块按上述顺序预验全部摘要，再逐份执行并读取对应阶段的函数 ACL、表 ACL 和 RLS。V6 前六步的函数 PUBLIC EXECUTE 是原 SQL 的中间状态，直到 007 才收紧；模块不更改原 SQL，也不提交中间步骤。

**这九份不是独立安装闭包。** 空库实测在 `001_schema.sql` 因缺失 owner 失败。不能将本模块视为完整 P-REAL 安装器。X2 和 X3 的验收尚未完成，成功路径的后续 ACL 检查也尚未得到数据库验证。完整结果见上级目录 [BATCH1-CODEX-RESULTS.md](../BATCH1-CODEX-RESULTS.md)。
