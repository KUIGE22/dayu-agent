# P2 实施方案 R3 补充

保留 P2 R1 SHA-256 `e581a8666ddafcbfc529ae7cb14a48599a90e1606234f9ad2a4f5e8407a0d0d4`、R2 SHA-256 `7f21e695b038eefa44d0ed4354e3fde80d70d5888d761537a49fcc78373a5555` 与 R2 已接受的 P1 基线。此处仅覆盖 R2 M3 提到的旧 LOT 选择函数用法。P2a 保持原写集和验收。

`o16-baseline-capture-market-context.sql:24` 原 `_select_staged_o16_opening_sell_lot_v1` 是 STABLE，内部直接查询物理 Q74。它只作为隔离原生 oracle，不进入新冷读或写根共享历史验证器。P2b 保持直接复用原纯 IMMUTABLE `_allocate_staged_o16_opening_v1` 和原费用 helpers。

历史 LOT 选择应从第二份原 `investment.own-economic-capture` 的开仓权威行、原 Q17、开仓 Q19/Q20 及 `projection_receipts` Q74 封套取值。使用原物理 rowset schema、序号、类型、行根及已封存 context 验这些数据。按实际原函数同证券且 `settled_quantity-reserved_quantity>=lot_size`，市场日期升序、同日 UUID 升序取首条；无符合即 ABSENT。存在时，用只来自封套内的合格 LOT Q74 核原实验/臂/组合、LOT 身份和开仓 `economic_operation_key_sha256`，须唯一；按原调用比对开仓 ordinal/manifest/commit、LOT security/creation/观察 row 与投影摘要、观察与创建时点、receipt version，复算原 receipt ID 域和 `DAYU_SHADOW_PROJECTION_RECEIPT_V1` native hash。再在同一已验证的历史 Q19/Q20 取唯一原 OPENING posting 0 关联、核该 transaction 连同顺序 postings 正好原三件 lineage；与第一份 Q02 的 `selected_sell_lot` 封套逐项比较。在 P2b 私有历史投影中实现这段受限选择及验证，保留原函数字节。任何缺失、重复、错 lineage、错中间身份返回 CONFLICT。新冷读不得改查当前 Q74、LOT、K41 或当前 Q15 状态补齐缺件。

原生验收在真实开仓 snapshots 用同一受信 scope 比较原 STABLE oracle 与新历史算法结果。Q15 后推进的 R2 native barrier 仍需要用同一已保留 Q02 验证旧输出。缺历史 LOT Q74 而当前表有相同旧键的合成故障向量必须拒绝，证明当前表没有充当回退。
