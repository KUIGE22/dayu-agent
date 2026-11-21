# HostCancel 序列化器复核修复记录

本次只处理独立审查的 M1 和 L1。原审查 SHA-256 为 5fa285d22b542cce6616e3294543ac7752dbb4ee4cb2d19d48f84402a854dc68。原实施记录 SHA-256 6b952b8937bedd31f7a56b3c8b7c87d459f65f5d99289f5ba49e562cc46da923 保留首轮候选和测试事实。以下两项是已实施修复，关闭状态以独立复核为准。

## 修复与验证

- **M1，超宽输入先校验后复制。** 成员编码在 UTF-8 转换前以实际类型及字符数排除必然超限文本，再核严格 UTF-8 字节宽度。成员数、原状态、run version 和原二进制顺序在拼接前验证。快照、结果和单项终态证明按各自字段校验原类型、长度和 uint 范围，再构造有界线字段。合法结果继续由严格读取器复核完整字节和 65,536 上限，共用 StageBody 的原错误类型及全部有效原字节保持。独立审查的 64 个成员重复引用同一 65,536 字符文本，改前额外峰值 8,406,028B，修复后本底已分配同条件复测峰值 6,805B，固定成员错误一致。新增测试还观察实际原 CBOR 头，确认超宽文字、超宽 BLOB 或落在整数槽的超宽文本从未进入该编码步骤。
- **L1，快照字段诊断一致。** 结果中的 snapshot_sha256 和 snapshot_cbor 各按实际 bytes 类型和原宽度校验，无效字段报告 HOST_CANCEL_CBOR_SNAPSHOT_SCHEMA_DRIFT。单独把任一字段换成 True，分别验证 DTO 编码与原线字节解码。外层错误诊断保留，符合其余合法结构的 65,537B 结果继续产生容量错误。

| 本轮文件 | SHA-256 |
| --- | --- |
| dayu/contracts/host_cancel_serialization.py | 650440663b3506b2ea92050cda82d8506b6f0948607935c346b043c7ece9524c |
| tests/application/test_host_cancel_serialization.py | f40ab02d8e52c7788d0d56f32c0d8497207529e83fc02023dc9df341afb621e6 |

修复后的隔离 CPython 3.11.15 + 原 PyNaCl 1.6.2 测试 overlay，在三组定向测试中 110 通过，5.84s。八组受影响回归 **414 通过，0 跳过，90.78s，语句覆盖率 1126/1152（98%）**。显式 Pyright 0 errors / 0 warnings / 0 informations，Ruff 与 git diff --check 均通过。

## 源文与夹具身份

唯一主设计通过新 O_RDONLY|O_NOFOLLOW 文件描述符复核。完整 SHA-256 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a，dev16777232、ino105275493、uid501/gid20、0644/nlink1、1975350B、mtime_ns1795265748438934091、ctime_ns1795265801781416023，与原最终物理封存 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13 一致。

| 正式资产 | 字节 | SHA-256 |
| --- | ---: | --- |
| snapshot.cbor | 10434 | bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd |
| result_n154.cbor | 64731 | 389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b |
| result_n155.cbor | 65075 | a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d |
| result_n156.cbor | 65419 | cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8 |
| signature_v1.json | 28252 | f7ec7a14795b03c1d0c330eee725c508111ecbb7cbbfd8f650c48a0990847036 |

原 15 份 StageBody CBOR 与 JSON 仍为 68074b649c7de59a4698223ce0d4a2ce25a84f4504ec8b3cace4631708223078 和 a050212879b6ec525dc781bdf99d1509a8964a201d725e3e24a7d577bb16315e。原 90 项安装清单仍为 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673。本轮未修改锁文件、README、正式夹具、旧测试、A0、SQL 或原业务调用。实际 signer、信任历史、持久快照、startup/BEGIN 接线和 6 个待完成读取体仍需其各自的实际验收。
