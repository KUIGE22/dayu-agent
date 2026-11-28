# 首 SEND_INTENT 采集计划修订｜物理首叶组合主键

范围仅为原计划 L33 的首叶行定位和单列原生长度限制。保留已采纳计划 SHA f8546bdf77576073c3603993430e77aba6056c65f37a14ce2db0192ccfbb8373、独立审查 65c2f371140580d3e2458b66ea953b3fa8e1f3f4c5388dce42993fde4dd66f45 及 accepted commit 0a7d19f23af38d4415b2c009ac517b3bc4772377 的原字节。此修订待独立复核，无产品修复或验收声明。

## M1 ｜原实物主键与参数长度

原 host_store_schema.py L295–368，SHA 78de2d9505231c1e49e0329c1c51172c9342d2b8c510538369692f221fd45be2，固定 main.run_provider_receipts 为 WITHOUT ROWID，主键为 (run_id, request_ordinal, lifecycle_ordinal)。首个真实 capture fixture 在读取该表 metadata 时命中 SQLite no such column: rowid，未抵达选择。保留 runs/escrow 的原 signed int64 rowid 实物定位。只对叶表执行以下替换：

1. 同一已持实际 history RO snapshot，使用登记 cursor，原限额下基于 WHERE run_id=? LIMIT 2 读取实际 request_ordinal、lifecycle_ordinal 与固定 21 列的 typeof 见证。要求恰一行、两个实列都是 SQLite INTEGER 且原值为 0/0、全部预期类型一致。先做这个检查，再读取有界正文。同 run 的第二行、非零 ordinal、缺行或预期 NULL 存在实值均拒绝，不通过仅筛 0/0 隐藏后继行。
2. 每个正文读取保持一个固定白名单字段和一个静态完整组合键，形如 SELECT CAST(固定TEXT列 AS BLOB) FROM main.run_provider_receipts WHERE run_id=? AND request_ordinal=0 AND lifecycle_ordinal=0。BLOB 字段直接 SELECT 原列；不额外选 sibling 值/类型，不借 rowid、虚拟列或 Blob API。用原 storage class/编码和派生精确行比对，不能以索引命中代替原 A0/neutral/物理父键/leaf hash 检查。
3. 原首叶 codec 校验 run_ 加 32 个小写十六进制字符（host_store_v3_operation_contracts.py L3290、3445–3455），即 36 个 ASCII 字符。以 snapshot 已验的实际 SQLite 编码计算绑定 run_id 的 native bytes，UTF-8 为 36，UTF-16LE/BE 为 72。每个低限额单列语句的必要长度为 max(32,绑定 run_id 原生宽度,已派生预期列原生字节宽度)。实际临时 SQLITE_LIMIT_LENGTH 为 min(既有值,必要长度)。连接已有限额不足时按既有读取失败分支拒绝，不提高原限。读取完毕或失败都复核原限额恢复。
4. 该长度用于 SQLite 绑定/物化预算。返回数据仍必须精确匹配实际 native 类型和值、原 canonical 关系与 leaf raw 1..8192，较宽键不会放宽业务数据。预期 NULL 只读 typeof 见证，超宽值不得先加载到 Python 再判断。新私有入口、原 A0/全历史/冻结资源和公开接口保持原合同。

## 实物验证与状态映射

- 初次候选失败的源、命令和原生收据固定在同一 QA 根的 initial-rowid-failure/manifest.json，SHA c9a2c9cfee6b1a20e2c77b68ab0cd6006f65fd410977eaf53efb796df5565560。该次失败保留在复核记录。
- Darwin SQLite 3.50.4 的原 DDL 原语对照已观察 UTF-8 键 36/UTF-16 键 72，键更小限额拒绝、等于时小值可读，128-byte BLOB 在 127 拒绝/128 接受。原始证据在 workspace/tmp/host-send-intent-commit-capture-native.078xl65o/qa/without-rowid-width-darwin.json SHA 16ddbfc8b24535feb4188bcc8e515fc5a48acffe8655cd51d189b2ae2fb52aab，原 probe without-rowid-width-probe.py SHA a0f0902337175be5cec6d551169c21e9bbd6ab3fb87ce0c05e4754cc706b743e。这是独立引擎原语观察，候选产品通过需复验。
- 候选原生矩阵以 runs/escrow 检查 full signed64 rowid；用真实 leaf 表与原组合主键，在 UTF-8、UTF-16LE、UTF-16BE 各验有效键宽 N−1/N/N+1、小字段落在键宽之下仍能正常读、BLOB/原正文主导的边界与超限、后续同 run 第二行拒绝。正反均核单列原 SQL、同一 RO snapshot、无 DML、原 limits 恢复和健康退出。实际旧 CPython 3.11.2 / SQLite 3.40.1 是必要验收，不以现代 Darwin 或模拟 SQL 异常替代。
- M1 对应原计划 L33 的 leaf rowid 与最小宽度假设，拟由本修订替换。代码实现与独立复核尚未完成。原四写、NO_IO/SEND 全谱系、原授权/IPC、已演进处理、退出优先、冻结源和双安装验收依原计划。无新增 schema、legacy API、归档、fence、外部授予或验收范围。
