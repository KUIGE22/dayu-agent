# Host Store V3 S2 私有令牌索引附录

已验收 S1 基线 HEAD d13ebb4a3e299fbf228c12448c2ad26eff5a783d，tree 42320faaef9a4564b4c82c4b25df25fa69d0b064。继承 [R2 计划](plan-20261121-host-receipt-history-owner-r2.md)，SHA-256 c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299。主设计 SHA-256 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a。总控已选定按实际持久 ID 查找，本附录待独立计划复审后进入 S2 实施。

R2 L56 的此项私有接口只采用 find_begin_by_token_id(token_id: bytes) -> _ScopedHistoryReceiptV1 | None。参数必须是精确 32 字节，等值匹配真实 BEGIN A0 的 cleanup_status_token_id、SQLite 同名 BLOB 列及 STATUS_TOKEN_INDEX_V1 key2。key3 token_hash 是原独立 A0 摘要，继续核其原值及同一意图的其他身份字段。此接口无旧 raw-token 别名、无从 bearer 字节或 hash 派生 ID 的逻辑。

查找在同一个 S1 实际 SQLite 快照、围栏及实物归档上下文中运行。S2 完整核验 genesis、全部 SEALED、实际 LIVE、全域索引、最新 ADMIN 定义及 W19 后，才可返回有完整 scoped wrapper/locator/SHA 的真实 BEGIN，或确认键不在整条链中的 None。跨段续接保留原六项 token identity 与实际 BEGIN 绑定。错误长度、重复键、坏链或失效 scope 按 R2 拒绝。合法 ROTATING 继续走 R2 的原实物 PREPARE 核验及 BUSY，不能返回 lookup 结果。其余四类查找、读事务与 inspector 生命周期按 R2。

原设计 L1278 定义生成 32 字节 raw、retry_token 的编码和带 BEGIN 序号的 H 前像字段，但没有定义 raw 到存储 ID 的映射。L1376 和 L1465 区分 A0 ID 与索引 key2/key3。host_store_schema.py 的 BEGIN 部分唯一索引使用实际 ID BLOB，receipt_archive.py 的 _status_member 和 _SegmentScan.begins 使用原持久 ID，runtime_broker_handlers.py 的原跨段续接按同一实际 ID 读取。证据审计 SHA-256 cf8d3f1026dd5a763a637a26ea178dd06f3aae3073892be74b7b7719d11ec13f，提案原文 SHA-256 7217e6b1c7590e34adbb32a1947da7c2bb1e8dafbad999dc9bb1e9d44aa136e6。

原生合成用例从实际投影入 SQLite/live 或经原 serializer 验证并落盘的 SEALED BEGIN 复制持久 ID，token_hash 用与 ID 不同的独立字段值。验 LIVE/SEALED 命中及实际原 wrapper/定位/SHA，跨段真实 BEGIN 与适用 COMPLETE/FAIL/REPAIR，错长、完整链缺席、不同 digest 作为键不命中、重复及关闭后的失效。用例不设 raw→ID 映射。

正式 CLEAR BEGIN issuer 与 SESSION_CLEAR_INTENT_READ_V1 仍需共同冻结并验收 exact raw→ID、H 字节 framing、真实 caller/scope、BEGIN/代际、保留期及披露。完成这些并通过正式入口验收之后才计该 CLEAR 读取。共享历史接口本身不披露原令牌或授予权限，全部六个剩余 consumer 目标保持原范围。
