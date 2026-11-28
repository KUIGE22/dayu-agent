# HostCancel 序列化器独立代码审查

**首轮开放高／中／低 0／1／1。** M1 与 L1 均经后续复核关闭，最终开放高／中／低 0／0／0。 [修复后复核](code-rereview-20261121-host-cancel-serializer.md) 基线 `55382b24dca6f0513678e3694ee252438a8a07af`，生产候选 SHA-256 `6d0657110afc97b2be692ee80211ff77053c21629e0114e7d075ba09ef3393ae`，新增测试 `eb44b4b6cbe86b934c1fa342fceef4637e9e7c5e796d05ccdc4dee9a9fe9bc5c`，实施记录 `6b952b8937bedd31f7a56b3c8b7c87d459f65f5d99289f5ba49e562cc46da923`。计划 SHA-256 `8077a92206b2421e1dd38ea4c7aab4997af7852ac6fc542588e2bbbae7a8d715`。原源文以新 no-follow FD 双读完整 6feb 内容及物理身份。

## M1 已修复并验证，中，编码器在长度拒绝之前放大无效输入

原成员编码在总量检查后进入 156 项循环，但未在创建各 CBOR 值前核原 run id 幅宽。第 701 行先为每项执行 `_atom(item.run_id)`、连接所有字节，再调用读取器校验幅宽和唯一性。快照第 2120 行先编码所有字段，再以同形读取器校验。聚合第 2433 行亦在核外层文本、原字节串、内嵌快照及总容量前连接输入。已存在的大字符串或 bytes 可通过合法 DTO 类型反复引用。声明项数不抑制原编码工作量。

实际复现使用同一个 65,536 字节字符串构造 64 个活动成员引用。输入预先分配。调用生产 `encode_members` 时新分配峰值为 **8,406,028 字节**，最终抛出 `SESSION_CANCEL_MEMBER_UNIVERSE_INVALID`。成员合法 run id 上限 256 字节。扩大同一个输入会线性放大错误路径的内存，SDK 调用者会在收到固定错误前承担分配失败风险。现有正确夹具、读入的有界原始字节和容量测试均不触发此错误路径。 [成员编码](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:701) · [快照编码](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:2120) · [结果编码](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:2433)

修复限于原编码路径。先以字符个数挡下必然超宽的文本，再检查有界 UTF-8 字节长度。对各可变 bytes 在拼接前核实际长度，同时保持现有计数边界及合法形状的 65,536 字节实际编码上限。继续用严格读取器复核最终 canonical bytes，并保全共享 StageBody 原语法和异常。低资源回归可用适度超宽值和原编码追踪，证明提前拒绝发生在 payload 复制之前。避免将过量分配本身作为测试依赖。

## L1 已修复并验证，低，编码器与读取器对相同内嵌快照字段的错误诊断分歧

从真实 n154 结果解出合法 DTO。仅替换 `snapshot_cbor=True` 或 `snapshot_sha256=True` 时，生产 `encode_result` 经通用 `_atom` 报 `HOST_CANCEL_OUTCOME_CONTRACT_DRIFT`。同字段替换成 `None` 或把错误类型直接放入结果 wire 时，读取分支如计划第 93 行报 `HOST_CANCEL_CBOR_SNAPSHOT_SCHEMA_DRIFT`，因为第 2202 行已有相应局部翻译。两项都属于内嵌快照形状的失败，调用端目前收到两种固定归类。受影响候选都拒绝。 [结果编码](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:2412) · [内嵌校验](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Cancel-Serializer-worktree-20261121/dayu/contracts/host_cancel_serialization.py:2202)

内嵌两字段在编码入口中用原 bytes 类型及宽度局部校验，按其既定快照诊断映射错误。使用同一合法原 DTO 的两项独立 bool 控制验证。其他外层字段仍适用外层诊断，实际总容量继续用容量诊断。

## 独立通过的证据

- 生产候选、测试、五个资产和 README／锁约束等 12 个文件均与实施记录逐字相符。独立外置探针 SHA-256 `379b8f73018bacd8ac6143dfdb0104d5184695606c66c07d15eaa5a3c205a310`，在隔离 CPython 3.11.15 和固定 test overlay 对实际生产候选运行通过。它校验四个正式原字节、完整 31 项与 28 键往返和容量 oracle、65536／65537／65543、实际 n157 65763／65263、原始内层身份重封和摘要篡改、位图遮盖和 padding、非简式及错误 UTF-8、半租约、EOF 和原成员二进制次序。此通过结果仅覆盖已运行的探针。
- 固定 JSON 真实匹配独立前像 10392 字节 SHA `9a00d8eccd05ebf641e3dbdc7ff63a3a3c4744d18a00914fb550a520a7825aeb`、带真实签名快照 10434 字节 SHA `7c50e27174dbd30a03577864c15ca1d05df7128d552ba55afac0e95c73e49035` 和完整 RFC 固定 key 及签名。真实 PyNaCl 验证正例与消息、签名及公钥篡改拒绝。生产模块保持纯结构。
- 按 TOML 比对原锁及候选。全部原外部 package 节点字典相同，恰添加 PyNaCl 1.6.2、cffi 2.1.1、pycparser 3.12，原根 editable 节点仅 test extra 及相应声明发生变化。校验 lock header 和原 package 版本、来源、hash 一致。`uv lock --check --offline` 解析 220 节点通过。实施记录另提供受影响 411 个测试、0 跳过、Pyright 与 Ruff 的通过收据。
- 工作单交付边界为纯结构、容量和独立合成验签。真实生产 signer、历史信任文件、实际 store 及 startup／BEGIN 写前容量接线仍各需 owner 证据。已编译读取体为 9，剩余 6 个目标。
