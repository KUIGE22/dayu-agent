# HostCancel 生产序列化器计划独立复核

**PASS。开放高／中／低 0／0／0。** 计划、控制者交付范围及所引用的原规范共同限定本轮为纯编解码、正式容量夹具与合成密钥验签。受审计划 SHA-256 `8077a92206b2421e1dd38ea4c7aab4997af7852ac6fc542588e2bbbae7a8d715`，Git 基线 `cd84e1a2497d60032442281adf2c0c4850d4ba85`，tree `047887ceae7690f780a06d6708983c4a6f536b4f`。独立读取的当前主规范 SHA-256 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。

## 线格式与职责

- 对照主规范第 1244–1250 行和计划第 15–78 行。两侧完整保留 28 键顺序、27 键签名前像、31 项有序成功结果、UTF-8 字节长度、一般 uint 与非零 u64 的区分，以及条件可空字段。测试时应验证两条数值边界的实际线字节，特别是 `2^64-1`、中间空值、非最短长度和 EOF。新结果同时核完整 signed snapshot 的 SHA 与重复的 session、incarnation、generation、barrier。既有 S1a 的成员和终态证据已经具备精确结构读取能力，同文件共享当前 CBOR 游标即可承接，原入口和固定错误继续服务原阶段。 [主规范](/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1244)
- 对照实际 `RunState` 和原数值集合。控制者为当前计划明确采用 active 1／2／3、terminal 7／8／9／10 的映射，计划保留规范夹具中的 QUEUED=2 与 CANCELLED=9。校验单一成员槽同时绑定一基 proof ordinal、终态和 disposition、两图互斥并集以及容器外 padding。保持终态为 SUCCEEDED，同时把 bitmap 与对应 disposition 一并改为 CANCELLED，仍须被独立状态规则拒绝。原结构最大值中的相等物理 run version 和收据 ordinal、独立占位 root 和签名均可往返。实际来源验证仍由真实 owner 提供先决输入。 [RunState](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/run.py:23)
- 针对 locator、当前 FINALIZE、trust generation 错塞进 signed map 的反例，计划只允许 28 固定键并关闭未知／重复／错序和尾随。签名前像重建 map27 头，保留同一字节序及包含 key id 的剩余值。开启信任需要真实历史授权和受控签名能力，纯结果能提供的是其结构与内嵌快照的一致性。

## 容量与验签实证

| 只读实际夹具 | 字节数 | SHA-256 |
| --- | ---: | --- |
| snapshot | 10434 | `bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd` |
| n154 | 64731 | `389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b` |
| n155 | 65075 | `a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d` |
| n156 | 65419 | `cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8` |

- 从原接受的外置候选四文件独立全字节重新哈希。三个结果输入的固定 SHA 也绑定相同完整内嵌快照，单独 snapshot 文件由正式测试直接核对原 SHA 与生产重建。独立复算规范的 n157 边界 `65419 + 295 + 49 = 65763`。另以合法结构 n156 分离字节门槛。固定结果增量来自两条时间的 64 字节幅宽、peer=255、多一字节的 source 长度头和 source 负载。从 source 宽57／58 得到 65536／65537；全宽64 时快照10558、嵌套结果65543。计划以 157 的合法小字段专门触发数量界限，同时在 65536／65537 独立触发字节；检查须覆盖生产编解码边界的准确诊断。 [已接受夹具出处](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/docs/reviews/plan-20261121-host-cancel-source-erratum-r1.md:59)
- 当前冻结外置覆盖层实际加载 PyNaCl 1.6.2。独立读回 RFC 8032 公知固定 key 和签名，验签通过；对已接受原快照字节，只替换固定 signer key id，移除唯一 signature 键和值并按原长度标头构造前像，无第二序列化器。以该真实固定密钥签名并验证成功，翻转实际消息字节时拒绝。独立前像 10392 字节 SHA-256 `9a00d8eccd05ebf641e3dbdc7ff63a3a3c4744d18a00914fb550a520a7825aeb`，实际 signed snapshot 10434 字节 SHA-256 `7c50e27174dbd30a03577864c15ca1d05df7128d552ba55afac0e95c73e49035`。生产实现验收需比较生产前像与精确签名字节，并覆盖错域、错键、错签名和错公钥；本只读预检记录独立预期。 [RFC 8032 TEST 1](https://datatracker.ietf.org/doc/html/rfc8032#section-7.1) · [PyNaCl 签名文档](https://pynacl.readthedocs.io/en/latest/signing/)
- 直接按发布元数据确认矩阵 10 个唯一 wheel SHA。PyNaCl universal2 覆盖两种 macOS 架构，cffi 2.1.1 提供对应 CPython 3.11 wheel，Linux glibc 两种架构及 Windows x64 具有所列原 wheel，pycparser 3.12 有通用纯 Python wheel。现有 CI 的 test extra 安装路径支持项目 test extra 加两组锁约束的最小更新。验收使用冻结官方 wheel 放到外置 overlay，实查真实 import origin 再运行 pytest。实现完成后要对原 lock 的包版本和哈希逐项比较，并实际检查新的锁。 [PyNaCl 发布元数据](https://pypi.org/pypi/PyNaCl/1.6.2/json) · [cffi 发布元数据](https://pypi.org/pypi/cffi/2.1.1/json) · [pycparser 发布元数据](https://pypi.org/pypi/pycparser/3.12/json)

## 开放问题

本次计划范围内无开放问题。

## 后续权限与工作单

主规范第 1290–1294 行对实际 sampling、持久快照和信任设置各自权威来源。未来实际 signer 需要 supervisor 注入能力，历史核验需要 root-owned 已签名信任文件、一个 ACTIVE 和零到四个 RETIRED、单调 generation、授权轮换和与原 sampling receipt 的历史关联。真实 store、startup／BEGIN 容量接线和 post-COMPLETE 聚合各需独立交付证据。目前已编译读取计数 9，六条剩余登记由现有 S2–S4 跟踪。原 O44→Q15 生效顺序和 90 项原资产由实现验收再次核对。 [原持久化与签名信任边界](/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1290)
