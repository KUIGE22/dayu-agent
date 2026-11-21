# HostCancel 序列化器修复后独立复核

**PASS。开放高／中／低 0／0／0。** 当前接受候选生产文件 SHA-256 `650440663b3506b2ea92050cda82d8506b6f0948607935c346b043c7ece9524c`，测试 `f40ab02d8e52c7788d0d56f32c0d8497207529e83fc02023dc9df341afb621e6`，修复记录 `cca9c43483eb185516f81b1e71d0d3c739ff8e43ddfc69e74241c11ecd1e687c`。基线 `55382b24dca6f0513678e3694ee252438a8a07af`。主设计 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a` 的封存完整 stat 和字节在独立探针开始及结束各用新持有 no-follow FD 双读。原实施记录 `6b952b8937bedd31f7a56b3c8b7c87d459f65f5d99289f5ba49e562cc46da923` 继续记录首轮候选。初审及修复两份记录合并校验最终 12 个资产路径的实际内容。

## 关闭问题

- **M1 已关闭。** `_bounded_utf8` 在 UTF-8 转换前先限制字符数，再精确核 UTF-8 字节边界。`_wire_bytes` 在字段编码头及复制前核确切 bytes 类型和上限，uint 拒绝 bool 与越界。成员编码按 156 项上限、各项类型及 256 字节 run id 幅宽执行，按原二进制顺序拒绝重复后才拼接成员。快照、终态 proof、聚合结果均使用有界字段，合法结构继续由相同严格读路径复核。在本审查的相同 64 项共享 65,536 字符的控制中，独立测得额外分配峰值由 8,406,028 降至 **6,837** 字节，故障码保持 `SESSION_CANCEL_MEMBER_UNIVERSE_INVALID`。实现者独立测量为 6,805 字节。新生产测试验证实际 CBOR 头调用，能区分字段编码前和编码后的拒绝。 [有界字段](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:114) · [成员编码](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:759)
- **L1 已关闭。** 两个内嵌快照字段各经原宽度预检查及局部诊断翻译。用真实 n154 DTO，独立替换 `snapshot_sha256` 和 `snapshot_cbor` 为 bool 或 None，四项都得到 `HOST_CANCEL_CBOR_SNAPSHOT_SCHEMA_DRIFT`。新生产测试对每项的原线字节 bool 和 DTO bool 分别重测，外层、成员及总容量诊断继续按原规则。 [局部诊断](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:2316) · [两方向反例](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/tests/application/test_host_cancel_serialization.py:574)

## 独立验证

- 对精确源码运行外置只读探针 `379b8f73018bacd8ac6143dfdb0104d5184695606c66c07d15eaa5a3c205a310`，结果通过。四条原容量 CBOR、真实测试验签、所有字段往返、实物 n157 的 65763／65263 字节拒绝、n156 的 65536 接受及 65537／65543 拒绝均再次核验。修复维持正式五个 fixture SHA。独立检查上一个和当前 `uv.lock` 的原外部节点内容逐项相等，仍恰添加三个 test 工具链节点。`uv lock --check --offline` 通过。
- 独立在隔离 Python 3.11.15 和冻结 overlay 重跑 serializer、原 StageBody、原 RUN_CANCEL Body，110 通过，6.04s。实施者最终记录 414 通过、0 跳过、语句 1126/1152、Pyright 与 Ruff 通过。Git 空白检查通过。
- 本次接受范围为纯生产字节所有者、正式容量资产和合成密钥验签。实际生产 signer、历史信任、持久快照 store、startup／BEGIN 接线、完整业务成功及额外六个读取体保留各自验收。现有准入证据与实际编译九个读取体继续按原证据适用。实际安装包将由独立部署边界验收。

[首轮审查](code-review-20261121-host-cancel-serializer.md) · [修复记录](fix-20261121-host-cancel-serializer.md)
