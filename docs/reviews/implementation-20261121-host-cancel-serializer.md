# HostCancel 序列化器与容量验收实施记录

## 已实现和冻结

接受的计划 commit 为 55382b24dca6f0513678e3694ee252438a8a07af，tree 97735a13f11d21adb9b5b7572481d36e0531f012。计划 SHA-256 为 8077a92206b2421e1dd38ea4c7aab4997af7852ac6fc542588e2bbbae7a8d715。唯一当前源文 SHA-256 为 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a，独立只读物理封存 SHA-256 为 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13。

HostCancelCborSerializerV1 实现活动成员和终态证明、28 键签名快照、27 键签名前像及 31 项 SUCCESS 的双向规范编解码。成员及终态单项语法由现有 StageBody 和新结果共用。状态值、精确文本键、UTF-8 二进制次序、原 u64、有限输入、完整尾部、两个互斥且覆盖所有有效槽的 MSB-first 位图均有校验。输出内嵌签名快照按原字节核摘要和外层 session/incarnation/generation/barrier。结构夹具原有的根、上下文和签名占位仍按原宽度往返。

新增容量预检逐项核三份固定结果的完整长度、SHA-256、实际成员数量、内嵌快照和生产 decode/encode。三个最大结构夹具从批准字节复制，再从冻结字面 DTO 用生产类生成逐字比对。实际测得成员数组 45432/45727/46022B、终态证明数组 7548/7597/7646B、两图 44B、固定封套 11707B。合成 n157 小输入验证声明和嵌套数组的数量拒绝，独立宽度反例为 65763B。n156 另核合法 65536B 和同形状 65537B 的字节上限。

签名用 PyNaCl 真实核 RFC 8032 TEST 1 以及固定项目向量。项目签名前像 10392B，SHA-256 9a00d8eccd05ebf641e3dbdc7ff63a3a3c4744d18a00914fb550a520a7825aeb。带真实签名的快照 10434B，SHA-256 7c50e27174dbd30a03577864c15ca1d05df7128d552ba55afac0e95c73e49035。提交前与从已封存原快照字节独立匹配的这两个摘要及完整原 64 字节签名核对。测试实际拒绝域、字段缺失、消息、签名和公钥篡改。生产模块不依赖 PyNaCl。

## 变更文件与 SHA-256

| 路径 | SHA-256 |
| --- | --- |
| dayu/contracts/host_cancel_serialization.py | 6d0657110afc97b2be692ee80211ff77053c21629e0114e7d075ba09ef3393ae |
| tests/application/test_host_cancel_serialization.py | eb44b4b6cbe86b934c1fa342fceef4637e9e7c5e796d05ccdc4dee9a9fe9bc5c |
| tests/fixtures/host_cancel_cbor/snapshot.cbor | bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd |
| tests/fixtures/host_cancel_cbor/result_n154.cbor | 389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b |
| tests/fixtures/host_cancel_cbor/result_n155.cbor | a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d |
| tests/fixtures/host_cancel_cbor/result_n156.cbor | cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8 |
| tests/fixtures/host_cancel_cbor/signature_v1.json | f7ec7a14795b03c1d0c330eee725c508111ecbb7cbbfd8f650c48a0990847036 |
| tests/README.md | 60c67117d7889b346059982e796c6646d9ae2b39ab0c43b28a6c1d4471bcb13e |
| pyproject.toml | e8a2fa8ac552b46e22a6f61de1f0f8e5d830e3e6e6a6a1275a12c7acf8c288d1 |
| uv.lock | 47f7b698a363ed5f28f9ebf7b88c5c7015b62872640d223a61ccfc831f7e8b67 |
| constraints/lock-common-py311.txt | 7aea9165391342e17dcee3a47d48efa7066d6be38caa8b0630b9719c95bb34bc |
| constraints/min-py311.txt | bd8a43d210ebf4b2633700b4b712293782cb77c653b4aa312a82c0fefdf413af |

## 实际验证

- Darwin CPython 3.11.15，合成数据。隔离 ed25519-test-overlay 的已核运行依赖为 PyNaCl 1.6.2、cffi 2.1.1、pycparser 3.12，实际 import origin 全在该外置 overlay。供应者读回收据 SHA-256 为 d4c185a25d08a971c6f5e7999da28b0189ddaafbd56c8d4768e98c3e3b1aa87d。
- 使用原 Python 和隔离 overlay 运行新 serializer、原 StageBody 与原 RUN_CANCEL Body 三组，107 通过，5.89s。包含 19 个新用例、54 个原 StageBody 用例和 34 个原 RUN_CANCEL 用例。
- 再加 A0/receipt archive、operation registry、Session/待办观察、RUN 观察与静态发布注册共八组，411 通过，0 跳过，91.27s。报告此模块语句覆盖 1090/1112，98%。
- Ruff 两个 Python 文件通过。Pyright 以明确 CPython 3.11.15 路径和同一 overlay 检查两文件，0 errors、0 warnings、0 informations。git diff --check 通过。
- uv lock --check 通过。实际 uv resolve 只有三个新包节点，原 216 外部节点完整内容相同，包括版本、source、原 URI、hash、关系和标记。根 editable 节点只增加精确 PyNaCl test extra 及 metadata。旧 P3a 42 项历史依赖证明保持原提交，新提交 43 项源元数据所增加的唯一 Requires-Dist 归 test extra。
- 原 15 份 StageBody CBOR 与 JSON 原字节依次为 68074b649c7de59a4698223ce0d4a2ce25a84f4504ec8b3cace4631708223078、a050212879b6ec525dc781bdf99d1509a8964a201d725e3e24a7d577bb16315e。原 A0/DDL/receipt/registry、原 O44/O15 顺序实现和原 Host 证据路径均未改动。原 90 项安装清单 SHA-256 仍为 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673。

## 剩余验收

当前完成的是纯生产序列化器、固定容量资产与真实合成签名向量。实际启动和 BEGIN 的无写容量前置、launch supervisor 生产 signer、历史信任 manifest 和采样回执的 generation 关联、持久快照 store、当前 FINALIZE 鉴权及完整业务成功回执链由实际 owner 独立验收。已编译读取体仍为 9 个，本次新增 0 个，尚余 6 个目标读取体。
