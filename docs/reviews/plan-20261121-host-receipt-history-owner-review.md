# Host Store V3 共享回执历史 owner 独立计划审查

**待修订。开放高／中／低 1／6／0。** 计划 SHA-256 `352c42d8eaafb19be6a8741d5ab031ad711a2fb474637a2cc4ed1cc4a0650856`，隔离基线 `f0da483ae04403cc44204aa1df2d8207e80ac8e6`，tree `9e6933fe42f3355781243bd2e5cd613b7bcfe43c`，原规范内容复验为 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。本轮验收目标是实际只读物理来源与完整历史证据。现有九个 compiled read 的入口继续按原资格。

## H1 开放，高，同进程关闭辅助 FD 会解除原 SQLite 连接的锁

计划第 18–22、40 行在 broker owner 连接持续活着时另行打开 main、WAL、SHM FD，独立 SQLite 读完后再释放所有物理 FD。POSIX SQLite 记录锁属于进程与 inode。任意同进程同 inode 的外部普通 FD 关闭即可解除该进程实际 SQLite 锁，即使受管连接仍处于事务。本机 SQLite 3.50.4 的独立合成 WAL 实验证实，另一个进程在初始和辅助 no-follow FD 打开时都观察到原锁持有。只关闭辅助 FD 后，另一个进程已能取得 main 和 SHM 各自原先受限的记录锁，原 SQLite 连接仍报告事务存活。父子进程分开的冷读正例会避开此反例。旧 SEND 的辅助 FD 模式无法证明同进程安全。 [原辅助打开及关闭](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:4708)

选定实际物理所有权，并冻结调用和清理次序。一种可行模式由不同进程持有实际维持 WAL 的连接与独立读事务。读进程在同一库中只有本次 SQLite 连接，必要辅助 FD 全部先开并在该连接实际关闭后才关闭。另一种可行模式由同进程真正的长寿命库 owner 持有这些 inode 的所有辅助 FD，在最后 SQLite 连接关闭前由请求复用原 held 物理对象。应在真实跨进程检查中证实 scope 退出后仍活着的 owner 保留了实际 SQLite 锁。失败路径和重复进入也须遵守同一生命周期。若当前交付独立进程组件，未来进入同进程 broker 须另有实际生命周期证据。

## M1 开放，中，非 seed 空 OPEN 与原 W19 不可共存

计划第 33–34、40 行预计 SEALED 后的空 OPEN 正例。规范 W19 第 1166 行、实际 schema 第 678–681 行及 WriterRecordV1 第 240–248 行均规定 epoch>0 时 active count、canonical bytes 及 index bytes 必须为正。规范第 1469 行给出合法的 `count65535→PREPARE65536→new1`。正常 catalog 和 typed writer 会共同拒绝目前的计划正例。 [原 W19 DDL](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/host/host_store_schema.py:678)

仅 epoch0 原始 seed 可空。post-SEALED 正例应有已落地新段第一回执和符合原约束的实际 W19，非 genesis 空 OPEN 应成为失败反例。原 A0 的 internal-rotate-finalize 结构向量可作为合成测试参考。实际 FINALIZE 写入另需 writer owner 证据，当前正例只证明 read owner 读取真实、已提交、合法 SQLite 与归档结构。 [既有 FINALIZE 结构向量](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/tests/fixtures/host_store_v3/operation_receipt_schema_v1.json:4493)

## M2 开放，中，仅凭合法 W19 形状会把伪 ROTATING 当作正常重试

计划第 34、40 行在合法 ROTATING 时无归档 I/O 返回 BUSY。原 catalog 仅验证 user_version 与 schema hash，writer DTO 只将 OPEN/ROTATING 当作合法枚举。保留合法普通事务及末条 A0，仅翻转 W19 的状态值，便符合原 DDL 和 writer 形状。当前分支会给出 BUSY，退避无法修复该损坏。原首段冷读会实际核对 PREPARE。 [原 PREPARE 字节验证](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:3381)

在同一 SQLite 快照、进入归档文件前使用原 PREPARE decoder 和 Body 校验。冻结受证末条 physical A0 和真实本段前驱与 W19 的实际匹配条件，至少涉及段／首 ordinal、head／prior／boot、UTC、activation／archive roots 和原计数关系。只须足以认定 ROTATING 的本地证据。OPEN 读取路径仍须全 SEALED 历史和可能跨段的 BEGIN。加入普通末条加孤立 ROTATING 标志的坏例。

## M3 开放，中，mode=ro 在非协作的打开途中侧文件漂移时可创建文件

计划第 20–22、40 行的前后身份重核及 owner 存活前提有用。已持 FD 钉住旧 inode，外部 actor 仍可在预检之后移除目录项。实际隔离 SQLite 3.50.4 保持父 owner WAL 连接活着，预检之后在真实 RO child 打开前移除一个 sidecar。移除 SHM 时 child 以 mode=ro、query_only、BEGIN、SELECT 成功并创建新 SHM。移除 WAL 时 child 抛磁盘 I/O 错误但也创建新 WAL。后验 FD 检查能拦结果，无法阻止已经发生的文件创建。

采用控制者裁定的协作边界。稳定生命周期和前置检查覆盖正常只读，调用前缺一或两项在实际 SQLite connect 前拒绝并观察零创建。打开途中外部非协作改名、unlink 或替换令 scope 失效。保留原及新增证据，返回受控错误且业务行无变化。该负例记录实际 SQLite 文件现象以及后验拒绝。读路径不得主动修复、删除或者重开确认新身份。已存在 WAL 侧文件的 volatile 锁状态由 SQLite 管理。

## M4 开放，中，普通同 M 回执可替换 defining receipt

第 34 行只要求 defining segment/ordinal/SHA 存在、post M 与适用 transform。普通 mutation 也携带相同 post M，且其 transform 字段全空。保留整个真实历史与根，只把 W19 三项 locator 改成 ordinary receipt，原 DDL 与 typed writer 均可接受。设计第 1346 行定义真实的 INIT/admin 来源，HX-261 要求 exact defining receipt。 [原 ADMIN 定义](/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1346)

要求同一 verified lineage 内最近真实已提交的定义 ADMIN。逐项核原 INIT／变换2／变换3 的 operation、版本、class/outcome、现有本体解码及变换后 bitmap/M。加入同 M ordinary 指针重绑反例。全部输入来自物理 W19 和实际回执链。

## M5 开放，中，大小写折叠绕过 canonical 目录项身份

第 24–28 行已冻结 lowercase hash 路径和实际段锁拼写。现有 _child_binding 和 _Binding.verify 比对 named stat 与 FD 的核心实体信息。本机 casefold 文件系统上，创建符合 uid/gid/mode/nlink 的 Segment.1.LOCK-V1 后，按规范小写 segment.1.lock-v1 调用现有 helper，成功打开且通过 verify。实际磁盘只有异拼写目录项。归档 final 和目录亦需规范名字的证据。 [原物理绑定](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/host/host_store_v3_cutover_protocol.py:1836) · [既有精确拼写语义](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/host/host_store_schema_fence.py:258)

在初始绑定和重核都要求实际目录项 ASCII basename 精确。使用可限期检查的目录遍历或可核验的本机等价物，避免逐段重复复制大型名字列表。Casefold 负例按本机实际特性触发，精确名字正例适用于两类文件系统。规范 pending 位置命中异拼写同一对象时保留并按 pending 证据拒绝。

## M6 开放，中，S1 私有物理交付类型和可运行验收未定义

第 18 行将 S1 上下文声明为最终 _OwnedHostStoreReceiptHistoryV1，第 32–36 行 S2 才构造其完整性前置、查找和遍历。第 40 行把所有原生验收集中到 S3。仅分派 S1 时，物理 snapshot 已可证明源与连接身份，尚无法返回代表完整历史校验的类型。第 18 行还在实际构造器保留 filesystem_limits=...，原代码已定义 HOST_STORE_FILESYSTEM_LIMITS_V1。 [原实际用法](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:5081)

S1 应明确只代表实际物理只读 snapshot 的私有 helper 和窄 held 类型，落实 H1 所选连接／FD 所有权以及原文件系统约束。S1 独立运行正例、失效／期限、同一实际连接、漂移退出／异常清理、零业务写等物理反例。S2 完成 genesis 到 OPEN、全部 index 与原 BEGIN 跨段接合后才返回最终 owner 和真实查询 API，并验实际 two SEALED+OPEN 的命中／未命中及破坏反例。每个 slice 有完整可运行的受证职责。

## 可沿用的事实及后续边界

原 _verify_archive 已经严格核 A0、四数组根、三索引和 checkpoint。原 key8 span、完整历史、精确 BEGIN identity 与 OPEN 同一 SQLite snapshot 可作为当前实际来源。原 1 GiB 是逐段界限。全历史扫描保留经验证的原字节和定位数据，任何 deadline/resource 失败终止 scope 且无部分响应。两条清理 reader 仍各需 code79、token H 前像、状态和实际死亡高水位。结构索引按原 raw32 ID 精确定位已核 BEGIN。 [原 status 规则](/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1278) · [归档与计数](/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1473)

原 schema fence 已区分真实超期 BUSY 与身份错误。段锁与 SQLite WAL 读取可以遵循共同次序，未来 writer 仍须根于该顺序和实际生命周期。D10 handler 第 5 叶须重新测量，D10 外实物单独冻结。原资产、schema 和 O44→Q15 顺序继续按原冻结验证。读注册及 S/H/M 需要各自实际验收。

独立复核落盘 2026-11-21 22:07:39 +0800。
