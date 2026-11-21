# Host Store V3 清理阶段 Body 实施与验证

实施依据为 [S1a R1](plan-20261121-host-v3-remaining-reads-r1.md)，SHA-256 `5e63badb24a7db36fe15dd4b525332d8eee8debf84aa04f768a46dd8f4f86bfa`。固定计划提交为 `506eef2d535cd16aeb5d7886823ca0a808e49091`，tree 为 `90e5b147e03f5cd59343a38eb5f0ae96ea0f39bc`。本轮数据为隔离合成向量。

## 实现与检查

- 纯 `HostStoreSessionClearStageBodyCodecV1` 编解码原 14 键 Body、8 种操作、14 种阶段及闭合 payload。业务根按真实单列 PK 及 63/15/13 列存储类型形成，阶段根和结果摘要各自复算。组装五项结果前，重新比较原 103 键 A0 投影、原规范字节、摘要及确切业务前后像。
- C1 完成状态限定为 active、closed 或合法墓碑。完成前像必须为 ACTIVE，所有用途必需阶段早已 APPLIED，其它阶段为 NOT_REQUIRED，五份先行根与完成后像和 payload 逐一相等。仅把原前像 REPLAY 改为 PENDING、保留正确后像并重封 A0 的样本仍被拒绝。
- C2 实际旧租约全字段参与验证。续期与接管均要求原到期时刻小于等于同一已核 A0 提交时间，且新 fence 必须等于 prior+1。续期匹配旧 owner build，该条件不足以证明同一实际 holder。接管可以使用相同 build。真实 holder 身份和动作授权留给 S2 owner。
- C3 `assemble_result(evidence, proof, *, archive_evidence=...)` 对 ARCHIVE 要求独立原 BEGIN 原字节、历史归档原字节及其来源摘要、基础八字段和历史 authority 六字段。当前 A0 键 50–63 与独立历史来源逐项匹配。当前推进 authority 继续使用键 64–69。缺失来源、历史字节或摘要拼接，以及同时修改 Body、实际后像和 A0 后重新封存的修订拼接均被拒绝。
- C4 REPLAY 的两个用途要求各自的实际先行阶段与根已经完成并原样保留。历史清理正例包含已完成 ARCHIVE 的原归档字段和已完成 SWEEP 的根。分别把前像 ARCHIVE 或 SWEEP 改为 PENDING，保留正确后像并重封 A0 的两个样本均被拒绝。
- ARCHIVE 合成向量的历史数据按原设计 L1256 以 16 键 canonical inner JSON、15 键自排除 hash base、真实空归档 payload 投影和最终 LF 文件字节构造。隔离进程独立核对旧/新语义根、归档 envelope、文件摘要和独立原 BEGIN SHA。历史 authority 的内层字段拼写与示例 BEGIN wire 属于合成资料。S1a 不从这些字段推断已实现正式 BEGIN 或归档文件、签名和 DAG 验真。

## 冻结文件

| 路径 | SHA-256 |
|---|---|
| `dayu/contracts/host_cancel_serialization.py` | `cca3938a9a35f4a2e56d811b667d2c2a9e4fffd25a428826c4968916f6e2471a` |
| `tests/application/test_host_store_v3_clear_stage_codec.py` | `8ad42cc8a9e9f37d2a765432e1ec5f8ad51653beed9ae257b5f4f566a581bc91` |
| `tests/fixtures/host_store_v3/session_clear_stage_bodies_v1.json` | `a050212879b6ec525dc781bdf99d1509a8964a201d725e3e24a7d577bb16315e` |
| `tests/fixtures/host_store_v3/session_clear_stage_bodies_v1.cbor` | `68074b649c7de59a4698223ce0d4a2ce25a84f4504ec8b3cace4631708223078` |
| `tests/README.md` | `c033dbf94bcbce6af1c1cc6722e2187d1819e31ab5322c5bbd80e75c081efec9` |

## 验证结果

- 最新冻结的新模块 54 项测试通过，包含 15 个独立正例和真实原 A0 序列化器的 106 列投影。用 `python -I` 独立复算完整 fixture、归档 DAG 和 CBOR 拼接。负例验证最短 CBOR、重复与错序、原阶段状态、真实墓碑 absence、租约动作和 A0 重封。SWEEP 的同键载荷互换仅改变前根，替换真实 PK 改变两根。
- 新测试、A0/归档、原读取目录与两个观察读取模块、代际围栏共六文件回归退出码 0，353 项通过，耗时 73.62 秒。按 branch 模式统计，新模块合计覆盖率 96%。[执行记录](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-remaining-reads-native.sjklooly/s1a-implementation-regression-r1.log) SHA-256 `3440f45fb131777b5bde2512f929ce5bcfaa639239d589ef9f72a04ec113f28f`。[JUnit XML](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-remaining-reads-native.sjklooly/s1a-implementation-regression-r1.xml) SHA-256 `b481bcc5f00111c8d6d26d1842a1243e5aabc870df7c717f2f056551b89f831e`。
- Ruff、使用 `--venvpath /Users/wsk/workspace/dayu-agent` 的 Pyright 和 `git diff --check` 通过。Pyright 报告 0 错误、0 警告、0 信息。

## 剩余依赖

实际读取仍为 9 项。S2 负责查证真实同源物理前后像、live/SEALED A0 链、归档历史来源、真实 worker/lease 授权及读操作接线。S1b 仍需恢复原 HostCancel 28/31 字段的四个锁定 SHA 样本和真实验签来源。此切片的 member/terminal 私有 shape 只覆盖原有有限编码。原十个静态叶的资格与清单仍由后续真实 owner 接线验收。 [原样本恢复调查](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-remaining-reads-native.sjklooly/host-cancel-original-source-investigation.md)
