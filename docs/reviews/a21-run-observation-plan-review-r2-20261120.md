# A2.1 RUN 两项观察计划独立复审 R2

结论 PASS，开放 H/M/L 为 0/0/0。复审绑定计划 SHA-256 `41c5caff68d112b54e7009fb4b2484d0108d3b17e27508ee78f694647349f821`。主隔离树干净 HEAD `6cde564ee5caa7446fc8b8e58f1031e2788ff945`，tree `16d058ee630af03efbe558fade948ee3ff5bc0de`。原 c07 DDL、两个生产文件、两组相邻测试和计划引用的旧语义文件均与 R2 清单匹配。R1 报告 SHA-256 `2d0ed579b04288d74920302777333dff8ffc39c4607ccde9d85dc26a01fb0774`。

- **M1 关闭。** 同快照按完整已选谓词先做有界 count，再用 SQLite 原生 BINARY 顺序只排已保护的 run_id 和 created_at，最后按 c07 PK 索引逐行补全 20 列。原 SQLite 3.50.4 独立 EXPLAIN 证据 SHA-256 `b27bb37420440785260f8ac1dba79b132cbc7622de7f09f00383dfedee904991`，三种编码四字段 sorter，两个有界输出，原表列 cid0/5/19；PK 查询没有排序。超界排序键仍在 count 并以 sentinel 或严格解码拒绝。
- **M2 关闭。** R2 绑定已合并接受的 7-read 基线、c07 catalog、静态依赖的精确文件和独立接受记录。新两项按原 44 项顺序核验余 35 项，全部运行准入另验。
- **M3 关闭。** 唯一 bounded JSON 验证器迁到原 canonical contracts，五读保留同一行为，RUN 纯编码/解码均实际校验原 JSON 拼写并保持其字节。RUN 专用 exact bstr8/32，原请求不扩大。
- **L1 关闭。** first_cancel_request_id 分别验证物理库编码的 native128 和 wire UTF-8 128。原 c07 独立证实 UTF-16 的 native128/UTF8192 可由 DDL 接受但应在 RUN 投影拒绝；相反 native256/UTF8128 由 DDL 拒绝。迁移 first ID 可空保持。
- **L2 关闭。** R2 区分原十九列 writer shape 与未来完整读取资格，锁定同一事务和 WAL 旧/新正 epoch 交叉夹具。独立实际 c07 WAL 验证原 writer helper 钉住只读快照，可在另一连接完成合成原子提交以后依然读到原 writer+run，刷新 reader 才看到新 writer+run。

独立试跑 UTF-8、UTF-16le、UTF-16be 各 40×40 owner 请求/原生行组合，SQL 精确候选集等于原 `OwnerIdentity.matches`，覆盖 nullable 双通配、正负零、次正规 REAL、Unicode boot 区分。独立重算空数组公共根、125B row、204B 单行响应及 ORDINARY/PREPARATION 两个物理根均与 R2 同字节。R2 计划审查使用隔离原 DDL 和合成数据。RUN 实现验收、生产 peer/transport 与活跃链保持后续。
