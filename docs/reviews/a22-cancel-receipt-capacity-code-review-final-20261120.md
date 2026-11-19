# A2.2 RUN_CANCEL 回执结构容量代码独立复核

结论 PASS，开放 H/M/L 为 0/0/0。范围为批准的容量 R2 和 P0 静态断言补充。只使用隔离源码和合成 SQLite、CBOR 及测试资源。

- R2 SHA-256 `c48c2293a5ad1fc65d029dc6acf70f0c978f064f9463c3884831de42c5c00dc8`，独立基线 `2b08cb5c569fbf09d9219fc7bc6b9ee63c517ffd` / tree `250d18344a955da8f7db90a6857a5087a50307ad`，候选 tree `c8cd8a4ad468d7bed40a36fd64d9409d34466e12`。实际状态及六文件 SHA 逐字匹配 frozen manifest `02978ae739ef7a19e806e290c890aef438b24169d0900d4bcd2806f119553868`，基线至 candidate full-index binary patch 匹配 `e664364cb0df29edc7330865ce411d33ab1fe5ca05690baf76a646871e340ce7`。
- DDL SHA-256 `78de2d9505231c1e49e0329c1c51172c9342d2b8c510538369692f221fd45be2`，archive `7e1de30d22e0265abf1b164868ba37a8ae8a98eb2163ed3e99a91f89a88c8e59`。只在 exact RUN_CANCEL_REQUEST_V1/1/MUTATION/APPLIED 和正确大 V2 头开放 result 33,688,579 与 wrapper 33,722,544。独立在真实 Reader 中探测 wrong operation/prefix/declared cap+1，三者均在大 BLOB 复制前拒绝，实际最大切片为原56B前置请求。旧 A0/归档样本及普通字段精确边界保持，schema C07 和 da0047 分别按原目录和原文件字节拒绝，预激活后继 catalog 为 b7f5。
- 开发初版的 M1 已关闭。严格 OPEN 改为 plain 一次性迭代和显式计数，释放当前宽 member 再请求下一条，避免 CPython enumerate 的前一个元组缓存；独立用实际宽结构 receipt 测得下一轮约1.6KB仍分配。实际近1GiB的 −1/equal/+1 测试通过，并核前项 release。旧诊断在明确给出扩展 OPEN/member/candidate 时拒绝；严格型 prior 和完整 witness 必填，返回独立 DTO，符合 R2。
- 独立运行原 schema/registry/receipt 回归155、最终新容量16以及补充 P0 静态检查1，全部通过。源验收矩阵覆盖真实最大 synthetic WAL COMMIT 无 ACK、独立原字节读回、mixed SEALED 到下一段 strict OPEN、三个故障切点原生回滚。纯/结构两边的真实应用授权另验。
- 额外第六路径只修改原 P0 静态测试的 archive 两个预期 stdlib import 字符串；原 forbidden I/O、P0 stub AST、包成员、分发 oracle 和 recipe 全部保持。作者同候选 440 passed、3 skipped、1 wheel deselected，Pyright 零错误；目标 branch 22/24、189/198。老 typed RUN 合同、固定 fixture、runtime 和 packaging 配置与基线一致。

组合后的实际 wheel、R3 typed 联合回归由主隔离树重验。真实 owner/M/registry、普通响应和运行发行保持后继。复核未改工作树。
