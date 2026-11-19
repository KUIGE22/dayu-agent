# A2.2a RUN_CANCEL 纯合同 R3 独立复审

结论 PASS，开放 H/M/L 为 0/0/0，仅覆盖纯组件实施计划。绑定 R3 SHA-256 `a593522f931d77f71bf76b9408176d7dc2669f3ab25082e633fd9f4e65631e24`，干净主隔离树 `deac261a639b99472a4dcda42b87c771edd572de` / `48394dfc8cf10bdd2b8def80b555645194f20616`，前轮审查 SHA-256 `3d9e998e6ffb4a8c1f1c1097e9146133173e786f808c637b7d88b96c4532fb30`。

- R2 M1 由缩窄实施范围关闭。纯层从 typed request、原 observation 和显式 UTC µs 值生成判定、前后像及计划材料。生产实现入口不接收或打开 SQLite 连接、不执行 SQL、无时钟 callback 或活 writer 状态。原生五字段 CAS 与现 c07 容量证据依然是合成前驱。真实唯一 owner/admission/围栏/BEGIN IMMEDIATE/receipt-writer-run 原子提交仍在后继。
- 原 L1217/L1238 precedence 闭合。相同 V1 first ID 先要求历史匹配，其他 terminal 为观察，active V1 的 later ID 才按首个原因判断，active NONE 只在 exact state/version 后出计划。独立比对 request 原 byte/peer build、semantic、原 19 公共列及两 20 列物理根，不以版本变化重做已保存的结果；LEGACY_TERMINAL 无假 first。当前 active、terminal、scope deny 分支不会添加 receipt。
- R2 L1 关闭。历史匹配总比 exact run/session/ORDINARY 和不可变 first ID/reason/time/lineage，版本相等额外核完整原后像字节，后续版本允许当前字段改变但仍返回原结果材料。直接复用原 A0 strict decode 和 kind3 派生 API可行。派生 member 与 wrapper 源相同，纯匹配只提供 expected member，实际 live/SEALED inclusion、唯一性、已提交事实及权限由后继 owner 独立验证。
- 纯 result 自有上限 33,688,579 bytes，先验 exact BYTES 和总长、再区分 ≤65,536 为 schema1 / ≥65,537 为 schema2、严格校验所有 row 字段与尾部。op version 保持1。唯一新增 cancel time 为27B 六位 UTC Z，不重写旧日期。独立以 stdlib 最短 CBOR 对照真实 A2.1 row encoder，68/149/115B 请求/身份向量、70K native 前后像与新版结果、16MiB metadata 双行、33,688,063/33,688,579 bytes 两组全部最大字段，以及两物理根均与 R3 SHA 逐字匹配。
- 已核后继容量计划文件候选 SHA-256 `84260431667f959bb3763650fd865fe7240815fd797edbd356b21556aba2e568` 的接口共用精确 result cap 33,688,579／结构 wrapper cap 33,722,544 和27B UTC-Z。最大 native projected DDL 证据 `9158be16f7f9e87fb90822ca602e190e5c8ea88c78b033694474956ebe12e52a` 只说明合成承载；Linux `963ef6ad89d024f6b41e5aecbd419666040d8e146dee9181f8ee59bbaad80966` 在相邻 33,688,584B 的实际单包拒绝诊断单独成立。R2 M2 继续阻塞发布，专门 durability、registry/admission、archive 和普通 authenticated transport 需要各自验收。R3 允许保真算大结果，不扩大现有 A0 的解码或持久权限。旧 P0、registry、SQLite 与真实调用链仍以当前基线为准。

全程仅用本地合成数据和只读源码。未修改隔离树。
