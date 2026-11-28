# O16 R5 保留编码快路径独立计划审查

**结论 PASS，开放 H/M/L 为 0/0/0。** 放行 SHA-256 `2f44a4d2287bf3a169f86c705f066b3d440f4723ac229e5828f1c2daed80878f` 的 D.1 实现。基线 HEAD `81b0267c70624d9d6dd1476e7ad039b4777166cc`，tree `535b997589529e0feffc03b2c723a2cd637a62c4`。完整原生 O16 验收和 D.2 部署仍待完成。

- **原生瓶颈具备直接证据。** 独立核过原运行日志及 PostgreSQL 16.14 quote 微基准的 SHA-256。原事务取消时的调用栈位于写后历史重证的原 quote。64 KiB 输入的原实现与 G02 快路径输出 SHA 相同，分别用时 5897.515 和 1.233 毫秒。4 MiB 快路径也与独立期待值相等。 [原运行失败证据](attempt.ui7yKY/pytest.log) · [原生编解码基准](quote-benchmark.4v7NqS/probe.txt)
- **唯一变换与逆变换按源字节重算。** 验证整个 C9 原 SQL 和整个受审 G02 bridge 的固定 SHA-256。由原 G02 提取的唯一迁移条目为 769 字节，旧/新 anchor 分别为 46/452 字节，实物原 `prosrc` 对应的原文 2208 字节变为 2614 字节，SHA-256 均与 R5 一致。原 anchor 与新 anchor 分别在各自函数体只出现一次，准确逆换得到原字节。新分支位于原 NULL、输入边界和 NFC 校验之后，只接受 C locale 可打印 ASCII，排除引号与反斜线，以原总字节上限扣掉外围两字符。其他输入依原路径编码。 [原函数](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql:9293>) · [已审原 G02 迁移条目](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/g02-native-opening-bridge.sql:81>)
- **原 OID、权限与目录受同根约束。** 审核后的设计在同一迁移锁和安装事务内用 exact signature 取得函数身份，复验原 body、owner、ACL、ABI 及完整 metadata，仅从原 `pg_get_functiondef` 发出一次替换。当前阶段按实物 OID、签名、新 body 和完整元数据验明后，旧目录只恢复该函数的 `prosrc`，保持其他目录实体并重算旧 marker。安装回滚、假前驱和污染 body 须用独立物理连接验真。 [R5 设计](o16-runtime-plan-r5.md)
- **D.2 按原 G02 事务恢复原前驱。** 在另经审查的 D.2 同根事务，正验 D.1 marker 和快路径后，再仅在锁内逆换回旧 body 供原整套 G02 读取。原 G02 自行记录准确旧体并生成同一新体，复验 OID/ACL、原 legacy 记录和最终新阶段 marker 后提交。中途的失败回滚至旧 D.1 实物。原 O15 先 O44 再 Q15 CAS 的顺序、写者权限及 D.2 真实经济前推证明继续按 R1–R4 验收。 [原 G02 复验与记录](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/g02-native-opening-bridge.sql:114>)

计划通过后的实物验收包括错误 SQLSTATE、逐字节编码 oracle、失败回滚、首次真实三臂发布、独立冷读、真实 COMMIT 后 ACK 丢失恢复和下一代原 Q0 复验。审查只使用冻结源与已有原生证据，仅落本报告。
