# O16 R5 · 复用原 G02 保留字符串快路径

只补 D.1 原生保留编码的性能缺口。保留 R1–R4 的 O16 业务写、历史严格重建、原角色/授权和 D.2 真实混合结算要求。当前基线 `81b0267c70624d9d6dd1476e7ad039b4777166cc` tree `535b997589529e0feffc03b2c723a2cd637a62c4`。只在专用隔离 PostgreSQL 16.14 与合成数据实施、验收。

## 实测与原字节

`attempt.ui7yKY/pytest.log` SHA-256 `7ceaacac674583ec49b1a30c00a6be80db6927be10f2b09ca2abd174cf35aedd` 证明实际装配、重入和 ABSENT 后开始原三臂写。执行业务超过 320 秒、无锁等待时，隔离后端在 post-write `_project_history_arm_v1` 重证过去的 `_encode_staged_o16_baseline_input_v1` 中被取消。精确调用栈在原 `quote_pg_retained_canonical_string_v1` 节点。原 _encode L101 对复建 canonical bytes 的 base64 逻辑输入再编码，逐字符 `substr` 和字符串追加拖慢原写和独立重证；原编码仍是业务摘要真源。不可因为长输入跳过 canonical 计算、把原始字节 SHA 取代经济域摘要或只凭已写摘要恢复。

原实际 quote 在 C9 `original395-native-order.sql` SHA-256 `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e` L9293 起定义，2208 字节原 `prosrc` SHA-256 `6bc7fa610565948c489f0c37139fef2151396cfb7e91e80cac39323ccfc0d86b`。采用已冻结原 `docs/plans/shadow-execution-owner-20261114/g02-native-opening-bridge.sql` SHA-256 `0435fc993b01d9adb95bb463241b17811dcd11503b7754b9574f8f0325c4a56c` L81–90 的一条现有迁移。该条从包含 quote 函数签名的单引号起、到唯一结束的 `$after$`（含）共 769 字节，SHA-256 `ba9cd134cbe362f6b4469f138d4161cf1be938a0c3a7cb4a066c35d2c520ffc1`。旧 anchor 是 46 字节，SHA-256 `802581b7ba5b245c68c25abedc48f36aa6f2076b2d53babd6836096eba93b9e4`；新 anchor 是 452 字节，SHA-256 `eb2148dce0e2699f7a27f6da5cbe6e267815644ae0d37c61c7f4bdda720a55d2`。从固定原文件本地严格替换，候选 2614 字节 `prosrc` SHA-256 `6cd84d32f63f15f9f1961e415b74990a35c27b31fd3a6a1f44cd4d36be06b4f3`，唯一 anchor 构造和逆向都精确。只有先通过原 NULL、输入大小和 NFC 检查的 C locale 0x20–0x7e 且不含双引号、反斜线的文本进入新分支；含外围引号仍受原 402653184 字节上限。所有其他输入继续走原逐字符路径。原 V9 中 `_verify_native_string_encoding` 已用临时原函数做原 byte/失败 SQLSTATE oracle。

隔离原生第一轮 `quote-benchmark.BHgrbj/probe.txt` 的 132 件等值样本包含 64 KiB ASCII，整组字节相等，旧函数在 256 KiB 输入超过设定 25 秒窗口。第二轮实际 UTF8 PostgreSQL 16.14 `quote-benchmark.4v7NqS/probe.txt` SHA-256 `867a41acde514fc50ef0bde42f115c311eea82ce683558351a656b46bfd5de49` 验得 64 KiB 输出 SHA 精确相同，原 5897.515 毫秒，快路径 1.233 毫秒。4 MiB 快路径 58.526 毫秒，与独立期待字节相等。NULL、非 NFC 拒绝 oracle 通过。此处为真实 quote 微基准，不代表整个运行耗时或产品已通过。最终候选仍须实际跑端到端验收并记录。

## D.1 实施与回滚

1. 只在现有 runtime installer 的全局迁移锁和同一安装事务里，在原 Q0 前驱完整核对后，校整份原 G02 source、唯一行签名和两段 anchor 的上述 SHA。装配只从其中提取 quote body 变换；不执行 G02 其它 SQL，不安装原资金审批、G02 opening bridge 或 SELL/BUY 路由。在同一 physical root 读取唯一 exact `to_regprocedure('dayu_platform.quote_pg_retained_canonical_string_v1(text)')`、原已批准 6bc7fa…、owner、EXECUTE ACL 与 ABI，验证保留完整原 metadata，包括 `SECURITY DEFINER`、IMMUTABLE、PARALLEL SAFE、原 search path、row security 设置、返回类型和 OID。按原受审 transition 从同一 `pg_get_functiondef` 唯一替换 `prosrc` 发出一条 `CREATE OR REPLACE`，复验 6cd84d… 和前后所有 `pg_proc` 其它字段完全相等。现有 runtime 的 12 个原 SQL 与新两个 SQL 字节不变。如期望未装状态却已出现新 quote/其他来源、部分安装、未知 metadata 或执行故障，整笔回滚。首装前旧 quote 或安装后新 quote 必须与相应 marker 相符。
2. 原 14 项执行摘要按原规则保留；D.1 completion marker 额外绑定准确桥源及唯一 transition（整体修订源摘要可由有序 14 项与本转移证据共同派生）。同版只读实物复验继承原锁和运行阶段。Q0/R21 旧目录 inverse 只在当前 quote 的 real proc OID、完整准确元数据和新 body 点验后，于原函数 definition 的 JSONB `prosrc` 路径恢复 6bc7fa…。原 body 由实际新 body 中唯一已冻结新 anchor 反换原 anchor取得，并验证精确原 hash，禁止持久新增可改的 shadow 原体表。匹配按实际 OID 和固定签名，其他同名重载或函数对象不得一起裁去。在仍保持原 ACL/role 的同根内重算旧目录摘要；Q0 已装后下一代原审批/发布/来源批准及激活继续正常。生产写范围限既有 runtime installer/catalog 与必要 native 故障测试，业务函数、ABI 固定 source、原 O15/O44 和所有 ACL 保持原字节。
3. 锁内测试在 quote 替换后注入故障，独立新物理根能见原 6bc7fa…、同 OID/ACL、原已验 marker、无部分 runtime/业务写。安装成功后对故意漂移 body、未知前驱、失踪 marker 与原 quote 旧目录重构逐项拒绝测试。独立验证允许样本 byte-identical；包括 127 单字符、边界可打印字符、双引号、反斜线、控制字符、Unicode NFC、NULL 与非 NFC 的相同拒绝码，再记录 64 KiB 原/快路径字节和时间，至少 256 KiB fast 与独立字节期待值，在实际 baseline base64 尺度验原生端到端。原表/回执结果继续按完整最新产品路径核验，实际首次三臂写/ACK loss/独立冷读、旧 Q0 重入、受限 ACL 与不兼容政策拒绝保持；只验快路径 helper 或只完成 DDL 不形成 O16 验收。

## D.2 与整份原 G02 的衔接

原整份 G02 bridge 有明确旧 quote 前驱校验，并将旧 `prosrc` 记到原 `dayu_shadow_execution.sell_t0_legacy_source_v1`。后续已审 D.2 计划在相同迁移锁和一次事务中，先核验当前 D.1 marker 和 exact 新 quote，按唯一逆变换仅为该事务恢复原 6bc7fa…，再执行原完整 G02 文件。原 G02 应按自己的旧体检查、原 retained source 写入和原 owner/ACL 路径完成，并重新产生相同 6cd84d…、不改原 OID。验证旧体私有表准确写回、完成原 SELL/BUY 定义/真实受限发布及阶段 marker 后才提交，外部连接不能看见中间恢复的旧 quote。故障回滚返回初始 D.1 quote/marker。保持 R4 真原结算授权和原 O44 先行再 Q15 CAS，最终同 cohort 后推冷读证明仍为 D.2 独立验收。
