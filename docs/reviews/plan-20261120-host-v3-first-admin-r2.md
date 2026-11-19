# HostStore V3 首个 ADMIN 前像和冷读回 R2

R2 与 R1 合读，只修订 b1a 的 C 前像筛选、目标完整性和 restart scope 来源。R1 SHA-256 e8466b69ff0686cde8c400a5949f6d70bec4bd9089af7eddb77a7b0c95c02176 保持。基线主隔离树 clean HEAD 9719b5bc5e45e22215a4ed97549b72cdc856f743、tree 65e5a79e9068960816335b433ca7d90826dd10ca。后继目录 b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626，原设计 SHA-256 89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81。保留 R1 带真实 installed/registry/ADMIN/M、实际 PREPARE、单事务 receipt+epoch、冷 ACK 的全部前置。 [R1](plan-20261120-host-v3-first-admin.md) [L1524 原入口](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1524>)

## M1 原 C 的确切目录不能从投影形状推断

现有 `_load_verified_preimage` 在同一调用里用原 bounded no-follow normalization receipt 读取，验证实际 C 独立 SQLite、实际旧 preflight/补列证明、A/B/C roles、scope、文件摘要和完整 exact manifest。返回的 `_LegacySnapshot.catalog_sha256` 是 verified C 的实际目录摘要。原始 CURRENT_FIVE 分支一定从 `_snapshot(connection, normalization=None)` 的真实 legacy semantic preflight 得到 `05a61872ef3d388d6a769807460587d504ada1b5062cab5e8326b56b5da4b652`。若实际存在补列证明，原 `verify_normalized_legacy_run_cancel` 同该证明绑定不同的实际规范 after_catalog `0f55daa20290dbd280e24fe3e75053e85d704d8d23ea85ce5dac366584a1be7c`，即使五表旧业务投影相似也不会变成 CURRENT_FIVE。原 C loader 接受两类是既有正确行为。

新 b1a 仅在已有 loader 完成原全部验证之后、构造本阶段 CURRENT_FIVE facts 或调用 `_verify_legacy_projection` 之前，要求其返回的 `legacy.catalog_sha256` 严格等于原冻结 CURRENT_FIVE exact SHA。复用现有 schema 的 canonical CURRENT_FIVE 投影/源 oracle 核验值，保留 exact 05a61872… 测试向量。不同则固定内部 `HOST_STORE_FIRST_ADMIN_PREDECESSOR_INVALID`，不产生投影或恢复授权。不得改 `_load_verified_preimage` 签名、manifest parser、备份/normalizer 或任何已有 mount、no-follow 和 C 校验，也不加第二次目录枚举、路径 `exists` 探针或 trust hint。不存在合法的“receipt 缺席但 C 已是规范补列目录”的兜底，因为原无 normalization 分支的真实 preflight 已拒未知 raw catalog。 [原 C loader](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_backup.py:411>) [原无补列 snapshot](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_backup.py:71>) [原补列后二选目录](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_normalization.py:27>)

独立原生合成 C 已确认带合法 normalization receipt 的 PRE_RUN_CANCEL 被旧 loader 接受、五项 roots 完整、verified 目录确为 0f55daa2…，修改原 fence nonce 则拒。结果 SHA-256 `0555516b423a8891bf33a2ac2c0b7dcc0f4049538c2841df48c1d94831393318`，该探针只在 exact 旧重建 seed 上隔离 loader 行为，没有触碰新 b1a epoch1。实施负例须用同样**实际**原 PRE_RUN_CANCEL、实际补列+备份+重建产合法 C 和 manifest，再加合成合法型 epoch1 几何，同时验证现有 loader 单独成功、载入的 catalog 不是 05a618…、新 cold helper 拒绝的是具体 scope 条件而非更早的 schema/epoch/backup 破坏。旧 restore/not-restorable 分支与旧读取类型不变。CURRENT_FIVE 正例须由相同旧 loader 从真实 C 返回冻结摘要。 [独立原生证据](first-admin-current-five-projection-independent.json)

## M2 目标实际 SQLite 完整性

b1a cold 要已有 exact query_only=1 读事务。当前目标通过 exact successor catalog 之后、执行 epoch1 geometry/业务投影之前，原 tuple cursor 对 **目标主库** 逐句执行 `PRAGMA main.foreign_key_check` 和 `PRAGMA main.integrity_check`。前者 `fetchone() is None`，后者完整 `fetchall() == [("ok",)]`。直接两条固定语句放到既有 rebuild 模块的 cold helper，按原 seed integrity 物理错误 `HOST_STORE_MIGRATION_CONFLICT` 收敛，避免加 schema 路径或放宽 seed。既有 C loader 仍对 C 自己做同样的物理核验，一次不能代替另一边。目标物理错误没有成功返回，也不泄露错误行或原文件路径。通过才验证 exact writer/receipt geometry、三个空关系、ORDINARY/new seed fields 和原五表完整投影。 [原目标 seed+完整性顺序](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:917>)

合成实际库的两类负例针对不同 PRAGMA。以测试专有连接在原 exact catalog 注入引用缺失 runs 的 escrow FK 错误，恢复正常设置后新 ro txn 查到实际 FK 检查失败，顺序保证不被 escrow 空关系断言掩盖。另一个库 FK 全净，以测试专有 `ignore_check_constraints` 写入现有 CHECK 违例并恢复设置，以真实 integrity_check 检出，在旧五表内容根比较前拒。trace 观测具体查询到达与零写。合法 positive 同时通过目标和 C 两端；不拿初始 transcript 或部分 `ok` 行代替完整结果。任何底层读故障仍 fail closed。

## L1 原迁移 scope 必须来自独立真实旧起源

`LegacyMigrationReceiptScope` 的原 migration UUID、原 lock dev/ino 和 fence nonce 经原 `_receipt_prefix` 与同一主库 inode 及确切 C manifest 绑定。b1a cold helper 只接调用方**已经独立验证且期望**的 typed 原始 scope，再按原 loader 逐项查证。它不读 manifest 反造期望，不构造 nonce，不从当前 marker、临时 capability 或现任 owner 每次获取的值推断历史。仍需当前真实 exclusive fence 和实际文件身份才能让未来 owner 用这份原 scope 作冷回执证据。原外层 PREPARED bytes 尚不能当作已经含这项 contract 的 authority。

正式 b1b 合同必须有实际 durable origin producer，在原持有 fence 且受核私有 AUTH 的一刻保存 exact original migration UUID+原源 inode+原 lock dev/ino+旧 fence nonce，绑定真实 execution 和被接受的 PREPARED 证据。restart 以完全核过的那份原记录重建期待，不能修改它。现任新 nonce 只用于本次 connection challenge/one-shot；若原起源记录缺失、未核或当前 scope 不可证，保留 READBACK_AS_REQUIRED／COMMIT_UNKNOWN，不能依据 C 自称身份读回成功或去执行旧 migration。权限不由 typed scope 容器提供。 [原 scope](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_normalization_receipt.py:42>)

Native 测试从 fixture holder 的独立 expected origin 保存值，并保留两个真实新旧 attempt 的不同 nonce。对同 migration UUID/lock inode 只换当前 nonce 的负例，不接受原 C 补齐缺失 scope 的捷径。再分别改 migration UUID、lock dev/ino、源 inode 或 C 身份，均拒。positive 必须实际经原 scope+同一件已核证 C 通过。此证明与真正的 readback lookup、writer permission、旧 restore 区分。

## 已出具的原生原子可行性

总控 exact 9719b5b SQLite 3.50.4 探针在独占合成库上运行实际 CURRENT_FIVE、原 C/重建、A0 codec 和测试 owner 的固定 INSERT/seed CAS。DDL 之后、INSERT 之后、writer CAS 之后三处未提交 cut 各从 cold connection 读到原 version0、原五表内容/备份，0 operation receipt。实际 child COMMIT 后离场未发 ACK，fresh cold connection 看到当前 V3、epoch1、确切一条原定义回执、C 及原五表等价；旧 seed-only 验证仍准确拒绝。探针 SHA dd7c68e74d775b706a9d3ef3ad040ddc3f8c9c3bbb2dde3c33d4ce1b283489e5，结果 SHA fbe3a347722b841a5379c0abf49435f2ec17fb0f2d45fadd2e36a341f755eb10。其 fixture A0 caps/request/M 和 SQLite raw writer 不代表真实 ADMIN 私有连接、installed authority、新 b1a helper 或正式 broker。测试中 query_only ON/OFF 仅为在合成写连接上使用已存在的只读 validator，b1b 需适当原唯一 tx owner 从同一 physical cursor 验完整 writer DTO，不能给普通接口可写 connection。 [原生可行性证据](admin1-native-atomic-r3.jk8we5/result.json)

## 冻结 API 与写集

R1 五路径不扩：dayu/host/host_store_legacy_rebuild.py、dayu/host/host_store_v3_operation_contracts.py、新 tests/application/test_host_store_v3_first_admin_preimage.py、dayu/host/README.md、tests/README.md。backup、normalizer、schema、旧 epoch0 seed-only/migration/restore、runtime、installer、registry、A0 bytes、R1 的 130B request 和 320B result 合同均保留。现有原备份代码 SHA-256 73dabf06556ea3ef29a107bb2d4a4cfbb957695a5f9e5523a213e3d1e41c3c99。先实证实际 legacy+CURRENT_FIVE cold+两个真实独立目标物理拒绝、源 scope 及旧前驱兼容，再过独立 H/M/L 0/0/0、原 legacy/restore/clock/history/R3/容量/FD 回归、P0 exact wheel、Ruff/Pyright 和覆盖率。b1a 无首次真实提交和执行权限。实际 owner 的 b1b 和普通 CANCEL/NO_IO 均按 R1 后续顺序。
