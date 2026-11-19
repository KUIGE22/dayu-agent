# Host V3 RUN_CANCEL 回执容量计划 R2 独立复审

结论 PASS，开放 H/M/L 为 0/0/0，限结构容量实施计划。绑定 R2 SHA-256 `c48c2293a5ad1fc65d029dc6acf70f0c978f064f9463c3884831de42c5c00dc8` 与保留 R1 `84260431667f959bb3763650fd865fe7240815fd797edbd356b21556aba2e568`。独立容量树干净 HEAD `deac261a639b99472a4dcda42b87c771edd572de` / tree `48394dfc8cf10bdd2b8def80b555645194f20616`。原 HOLD 审查 SHA-256 `4589ce4344e7820267f62062b49f1797d6798fe47326cc8ebd40e2ae05ced590`。

- **M1 关闭。** 以 R1 精确两 CHECK 实际运行 SQLite，再按 R2 双重逆变精确恢复旧定义，独立复算 da0047 57 项、c07 59 项与 successor b7f5 59 项。c07 至 successor 只改变 `host_store_operation_receipts` 的 SQL。用实际两个旧 V3 文件和原有七个拒绝入口另验，只在测试进程替换目标目录期望。原 c07 与 da0047 的文件字节完全相同，均无新备份。R2 要求未来代码测试分别保持两个具体历史原 digest、拒绝和文件身份。
- **M2 关闭。** 独立 `project_verified_open_capacity` 的 prior 和真实同快照回执 iterable 是必经参数，返回独立可识别的已核算术 DTO；原 `project_capacity` 类型不会在后续真 owner 中被消费。旧诊断在有体验证时拒 expanded candidates/OPEN，包括 65,537 result 的 wrapper 仍小于 131,072；仅给汇总时只输出旧诊断。严格方法按全部实际前缀核链、明确空 genesis、R/I/计数、索引唯一、确切 head 及各具体 PREPARE。实际旧 `_projection_scan` 和 `_advance_head` 可复用，严格路径明确查完并耗尽一次性迭代器，避免持有整段 OPEN 大成员。
- **L1 关闭。** 容量和 R3 有分开的工作树及批准写集。此计划仅写五路径，原已接受 A0 金样、P0 和应用入口保持，容量实现复用单一 typed encoder。组合以真实合并树重验共享源，直接由接受的 R3 codec/matcher 覆盖新 wrapper、旧 fixture 和合法大结果。
- 精确扩展 tuple 为 RUN_CANCEL_REQUEST_V1/1/MUTATION/APPLIED。只放宽 >65,536 的完整 V2 payload，key9 的 UTC-Z 固定27字节，精确 result 33,688,579、Body 33,722,507、wrapper 33,722,544。继承 R1 在读取 bstr 前按已校验操作和前缀确定上界；其它 operation、短结构及私有 CUTOVER 保留原边界。
- 已核合成 projected DDL 的真实 COMMIT/no ACK `9158be16f7f9e87fb90822ca602e190e5c8ea88c78b033694474956ebe12e52a`、mixed archive framing `81770144f7832f15aa470f6df1ee27b44b2a2607b2cc561b610cb8abf5c38999` 及默认 Linux 精确上限单包拒绝 `0e2d74bad366ed98d723614fc119507ee8911e2d96e64e8ac49b1c1715a8b8fd`。前两项为物理和归档形状的原型证据，exact b7f5、修订 decoder 和实际混合 SEALED 仍须在候选上复验。实际 central owner、M/fixture/registry、近满 mixed FINALIZE 资源和普通 authenticated transport 是明确发布门。

全程仅使用合成数据，未修改隔离树。
