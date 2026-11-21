# Host Store V3 S2 持久令牌 ID 附录独立审查

**PASS。开放高／中／低 0／0／0。** 精确附录 SHA-256 `5cc138c43ed2d0d97825d3398d846f6b95b4a31d9f7f7e849157e159438a9310`，接受 S1 提交 `d13ebb4a3e299fbf228c12448c2ad26eff5a783d`，tree `42320faaef9a4564b4c82c4b25df25fa69d0b064`。原 R2 计划 SHA-256 `c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299`，当前规范 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。本次审查仅涉及 S2 私有令牌索引命名及真实存储语义。

- 实际 BEGIN 部分唯一索引定位 `cleanup_status_token_id` 的原 BLOB，A0 独立保留 ID 和 digest。归档规范第 1465 行同样由 token 索引 key2 表示 ID，key3 携带独立摘要。原 serializer 的 _status_member 和 _SegmentScan.begins 也使用该持久 ID，同一续接需要原六项 token identity 与完整原 BEGIN。附录的 `find_begin_by_token_id(token_id: bytes)` 与这三个实际来源一致。长度、持久 ID、摘要及 scoped 收据定位可分别证伪。 [实际 BEGIN 索引](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/host/host_store_schema.py:583) · [实际 archive BEGIN 扫描](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/receipt_archive.py:1862)
- 主规范第 1278 行给出 raw32 和调用者 token 编码，以及真实作用域、BEGIN ordinal 等参与 H 的字段。当前明确采用已持久 ID 的内部查找，保留原摘要的线语义。正式 issuer、raw 到 ID 的规则与唯一 H framing 必须由将来的真实 CLEAR owner 共同冻结。不能凭 SHA-256(raw) 或常见 ID 形式补足。S2 提供的 scoped wrapper 只说明实际历史定位，当前没有面向外部的 bearer 验证或披露接口。 [真实 status token 规则](/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1278)
- 附录继承完整 LIVE/SEALED、原 W19、ADMIN、全域唯一性、真实 scope 及合法 ROTATING 证据要求。只有覆盖全链后可给 None。合成正例必须来自实际落地的原 SQLite 及已证 SEALED BEGIN，选用不会与任何被测持久 ID 混同的独立摘要值。负例覆盖摘要作为键、错长、索引重复和退出后失效。其余四类查找继续按 R2 先证源后定位，无新增 wire、权限或读注册。

附录的实现条件充分。可依已批准 S2 范围进入实现。现有实际九个读取体、其余六个 consumer、正式 CLEAR 入口及运行准入保留各自既有验收。

独立审查落盘 2026-11-21 23:16:35 +0800。
