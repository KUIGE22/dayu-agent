# Host Store V3 五项观察代码独立复核

结论 PASS，开放 H/M/L 为 0/0/0。复核范围为五项私有 SQLite 观察、两项既有读合同回归和 P0 临时 wheel。所有业务验证使用合成数据。

## 候选绑定

- Accepted R2 SHA-256 `b506814b9bc75b51638c06f3adc8f5371a44e38e3cafb178f693e94406153ec9`。
- 基线 `a5f37202330a5e9d1ef62ce0c10b0ad91b6f98aa` / `79b99ba9234716e39363a22de53626b2a7940d32`，候选 tree `0a12005411cb2627394edab766dae4ce5bb0ee91`。
- 完整 patch SHA-256 `7f617ef4fc96e9fa84d26a03f4a81786138aebef365bcb75d04833afc1c76029`，六文件清单 SHA-256 `8e3435cd1f1c905aacf03a6081365fc7262e68f6c7a7847182fc698788982a2a`。现场文件 SHA 全部匹配，tree 与基线的 full-index binary diff 逐字匹配该 patch。
- Contracts SHA-256 `427ab2bee7aaabb2b92dd768ea7d14103f0eb996a9faf1587a52484d76cf9c46`，handlers SHA-256 `653e45fd8703e8289ec6a872cc684560c587abe4fbe95f42480aa5c1aa837cfc`。原 SQLite DDL、fence、P0 runtime 源文件逐字保持基线。

## 复核结果

- M1 关闭。原 DDL 实际执行的两个列表 SQL 先按原生 BINARY 产生有界主键。独立 trace 和 SQLite 3.50.4 EXPLAIN 在三种库编码中证明 sorter 的 `MakeRecord` 宽 6，`ResultRow` 宽 3，无查询正文或 metadata。随后同连接、同事务通过原 PK 索引按顺序提取一个物理 payload，原字节在生成观察 DTO 后释放。超宽时间与 malformed 主键的实际合成读返回 SCHEMA_DRIFT。4096/4097 和 64MiB−1/64MiB/64MiB+1 回归通过。
- L1 关闭。单层预扫以引号外逗号限制真实成员，在第九项之前停止分配。独立检查通过包含引号内逗号和 false 的合法八成员记录，并确认九成员在标准 JSON 解码器入口前即返回 SCHEMA_DRIFT。逃逸等价重键、未知字段、非标量、显式 null 保留严格拒绝。
- 五项逐字 native 控制器金样 27/27。最终金样证据 SHA-256 `8511f09f7febfbb2e58cf1995b9b234a0986a55635387ea2eef3d217863917bf` 绑定上述生产源。独立执行原始 ORDER BY 验证 UTF-8、UTF-16le、UTF-16be 的真实结果。严格原生解码、按 UTF-8 重测、请求先于 SQLite 校验、精确墓碑和任一半形态、原正文及交付元数据、真实 owner lane 配置及 permit 数量均符合 R2。
- 独立运行 registry、observation 和原 P0 runtime 文件，共 177 passed。四个 Python 文件 Ruff 与 git diff --check 通过。原 44 项顺序保留，编译 7 项，仍缺 37 项；完整 M 和启动准入待验。
- Terminal P0 临时 wheel 1 passed，日志 SHA-256 `6de939e4503bb39c10e694a3b0e68619daa012eda44cbeefaf97273d184e49d7`。wheel SHA-256 `261cd6f76566c26c9279b1774a51717d106392ecb9fdbdff6541ab2c4a052e2b`。实际安装后 console 返回 NOT_ACTIVATED，receipt 为 EPHEMERAL_NON_AUTHORITATIVE。
