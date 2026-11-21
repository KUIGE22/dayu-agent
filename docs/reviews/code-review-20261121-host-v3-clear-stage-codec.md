# Host Store V3 清理阶段编解码代码审查

未发现实质性问题。**PASS，开放高／中／低为 0／0／0。** 初审 S1a-C1 至 C4 在以下再次冻结的源码和目标向量中全部关闭。

## 审查对象

基线 `a06ed342b538a517b6d8406cbda92f2e4b09a6b6`。工作树 HEAD 是计划提交 `506eef2d535cd16aeb5d7886823ca0a808e49091`。R1 SHA-256 为 `5e63badb24a7db36fe15dd4b525332d8eee8debf84aa04f768a46dd8f4f86bfa`，原设计相应条款的文件 SHA-256 为 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。当前四个新增文件加测试手册的 binary diff 为 272074 字节，SHA-256 `b13103f7d8ea67934a858e928a5a0ce13eb62687f929ea25e0f6557edbf57ebb`。

| 文件 | SHA-256 |
| --- | --- |
| `dayu/contracts/host_cancel_serialization.py` | `cca3938a9a35f4a2e56d811b667d2c2a9e4fffd25a428826c4968916f6e2471a` |
| `tests/application/test_host_store_v3_clear_stage_codec.py` | `8ad42cc8a9e9f37d2a765432e1ec5f8ad51653beed9ae257b5f4f566a581bc91` |
| `tests/fixtures/host_store_v3/session_clear_stage_bodies_v1.json` | `a050212879b6ec525dc781bdf99d1509a8964a201d725e3e24a7d577bb16315e` |
| `tests/fixtures/host_store_v3/session_clear_stage_bodies_v1.cbor` | `68074b649c7de59a4698223ce0d4a2ce25a84f4504ec8b3cace4631708223078` |
| `tests/README.md` | `c033dbf94bcbce6af1c1cc6722e2187d1819e31ab5322c5bbd80e75c081efec9` |

## Findings

| 关闭项 | 核实证据 |
| --- | --- |
| S1a-C1 COMPLETE 后像和前置阶段 | 纯 Body 拒绝 0、2、3、6。结果绑定权限用途及实体后像，原前像必须仍 ACTIVE。按该用途核五个阶段和五个根在前后像均已完成且一致，再核 payload。前像 REPLAY 仍 PENDING、后像保持原有效值的反例，以及将 HISTORY_CLEAR 的 REPLAY 改为 NOT_REQUIRED 的一致重封反例均拒绝。源码 1385–1441 行及测试 582–606 行。 |
| S1a-C2 RECOVER 原围栏和到期 | 所有动作原 fence 加一，首次申请必须为全空旧租约。续租和接管要求具有完整旧租约，旧到期小于等于同一已核的 A0 提交时钟。独立重验了旧到期早 1、相等、晚 1 的两种动作及首次获取共七项，用同 build 覆盖接管。无额外 UUID 复用规则。源码 944–945、1467 起及测试 522–554 行。 |
| S1a-C3 ARCHIVE 原历史证据 | 装订时必须提供独立原 BEGIN 字节、历史 raw 和摘要、基础八列及历史 authority 六列。历史 A0 keys 50–63 与独立证据、当前 keys 64–69 与本次推进分别核对。拒绝缺失来源、原历史字节／摘要／BEGIN SHA 拼接、历史 build 漂移，以及保持历史 witness 不变但同时重封 Body、业务后像与 A0 修订号。测试 632–669 行及末尾隔离生成器。 |
| S1a-C4 REPLAY 必需前置阶段 | 两种适用目的的前四阶段和原根按各自矩阵在前后像保持，原 ACTIVE intent 的 REPLAY 才从 PENDING 到 APPLIED。历史清理正例在 REPLAY 前已有 ARCHIVE、SWEEP，并实际保留独立 ARCHIVE 正例的八列和 SWEEP 阶段根。分别重封旧 ARCHIVE 或 SWEEP 还 PENDING 的数据，装订均拒绝。源码 1444–1464 行及测试 609–629 行。 |

## 其他复核

- 逐项检查固定 14 键外层、8 个 operation、14 个 stage 和各 immutable typed payload。原语严格区分 exact 标量类型，检查最短 definite 头、固定键序、合法 UTF-8、字节上界和完整消费。重新散列后仍不可接受错误字节。Body、stage root、原域 result SHA 和五字段结果各自有独立字节地位。
- 业务根取 63／15／13 列的原存储类型，按原单列 PK-CBOR 及 table code 排序。SWEEP 核真实 session filter、前后同键集合、原后像 null 和各表 count。纯重排保根，同键换载荷只改前根，换未用的新主键使两根都改。源表、PK、空根、成员域和 FAIL ID 各与原原语及 R1 钉住的选项一致。
- BEGIN 的 0 仅是 purpose 3／4 已允许的缺席前像，以实际 null 和实体 tombstone 后像相配。线上模式及中间态错换拒绝。A0 保留原序列化器为唯一所有者，纯模块依赖同一已核的 103 槽和实际前后像，实际持久前像、A0 来源及链证据仍由外层验证。
- 独立重跑冻结目标 **54 项通过，0.12 秒**。另用隔离内存 SQLite 的原 DDL 检查了 15 个向量的 30 条非空物理前后行，均符合实际表约束。真实独立 A0 编解码回读 106 列，以及独立 Python 子进程的全部 15 项 canonical bytes/hash oracle 均含在目标测试。物理夹具符合表形状。生产写者的提交、真实跨阶段链和部署准入属于后续验证。

## Open Questions

当前 S1a 无。

## Residual Risk

- S1b 的 HostCancel 原 snapshot 和三份最大容量结果摘要差异仍开放。完整 28／31 字段序列化器、正式 Ed25519 provider 和 trust owner 的验收仍由后续切片承担。
- ARCHIVE 向量的 16 键 canonical JSON、15 键自排除 hash、历史 payload 根、envelope SHA 和最终文件字节均已独立复算。示例原 BEGIN 及嵌套 authority 的局部 wire 属于合成资料。实际 archive owner、FS 耐久性及可信原来源仍经 S2 接入。
- 原十静态叶和已编译九项读保持接受基线。完整 S/H/D 身份、两类 session clear 读取、两类发件箱和两类结果托管读取及已认证入口仍分别追踪。

审查落盘时间 2026-11-21 20:02:02 +0800。
