# HostCancel 主设计勘误汇总深度审查

未发现实质性问题。**PASS，开放高／中／低 0／0／0。** 审查验收实际主设计的一次精确发布、旧字节保全和经控制者批准的最终只读物理封存。

## 全部差异与收据

- 原工作单基线 `68aa86eb9a4107557f44bc6937ffaa4665c7b31b`，tree `e31786743b479ed088b986c2c160ff9a5c8a4c48`。计划提交 `3e05a4826f41c831eb043823e444a2ce0a170a0c`，接受候选提交 `332321c1054b5cb0932bab9703ffccab9bae834e`，tree `d0aa91b1af7cc2bdcf16018d43d0445cb6e56b68`。实际主设计位于隔离仓库之外。
- 从原基线读取当前 `git diff --binary`，再拼接新 Phase B 审查文件的 no-index binary diff，77,431 字节，SHA-256 `87d088eee5107b5d009737be91eb98ce4544e9e0d7a5cb3106c50767cae0c69a`。含五个计划／审查原文件、Phase A 审查、冻结补丁、最终实施记录和 Phase B 审查。本文件是后来写入的汇总证据。已审全部路径均为文档元数据，生产源码、测试、SQL、原验收 gate 及发布输入逐字保持，diff whitespace 检查通过。
- 从实际现主文件回读全部 1,975,350 字节、7182 行和末尾 LF，SHA-256 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。只有 1248、1250、1272 行的六次精确替换。实际 patch 的反向还原和六次反向替换都恢复完整旧 89c 字节。原 0444 备份及同一 0444 候选均逐字核对。
- 独立按实际文件重新哈希原清单的 90 个源，77 个仓库文件、12 个包内资产、1 个归档资产均一致。清单 SHA-256 `2d98b56179fdbf8aeb66a7b8bfdcd81c83b0f6a724ed014339d02a702d450ab1`，正式 A2 安装清单 SHA-256 `90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673`。O44→Q15 CAS 的原保护顺序及 Git 内容保持原冻结。

| 对象 | SHA-256 |
| --- | --- |
| 旧主设计及其独立保留的逐字旧备份 | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` |
| 实际当前主设计及相同字节的审查候选 | `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a` |
| 实际仓库补丁 | `0cbdb5ab4861fc123dff630154bc0aa5ff38c71429e54291d71d4e0e9d50d853` |
| Phase A 审查 | `0a88d2a64d4b6852936b8cda7525c133c10fec12b19a39516bd3a4d73369abac` |
| Phase B 审查 | `7e9ef137fcee4bba93539e9275bbd06b3ddd75c0319e0ce9636c15877753d62b` |
| 最终仓库实施记录，20699 字节 | `f5dde0d3979217b3c2f64026ac85d076a0d0055ae40a60f6af3be3a1ae694e9c` |
| 最终主文件物理封存 | `501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13` |
| 该封存的额外独立 QA | `cf100c0f3d57b90b71a538fb477be0845440391a722ebd6d56b60fb42510a742` |

## 发布和后续只读复核

接受的 Phase A 包含 10 次实际隔离正常和故障路径，主路径替换数为 0。Phase B 在同一目录内只调用一次真实 `replace`，返回 0。旧主 inode 61963961 变为原暂存 inode 105275493，主父目录 inode 51687804。阶段收据 `d09e61e1a00946f363ff3c71e8441189e7bc27301ec503913436182e063a9fe0` 关联目录同步收据 `183857e9da815679cbca66b099009ec600c7018c946fb03939ae50c1f2403bab`。主父目录实际 fsync 为 0，并在发布读回 `b712a5ab573e68450a2cb98dd39c20668574beef3eb714dd807856fdef34234c` 保留。完整切换有五个实际 file/dir fsync 结果。

随后对同一实际主文件及两份实际原日志观察到仅 ctime 漂移，已停止首次物理最终封存，旧发布证据和两个独立 STOP 记录原样保留。漂移原因未确认。控制者单独批准对这三个确定 inode 按新精确完整 stat 只读封存。三文件和三父目录的六个 fsync 全为 0，独立读取的原始字节与先前相同；新的同步收据与原发布过程的父目录同步分别留存。再次用新 no-follow FD 重复核实体 pathname 和完整 stat 两次，实际主文件、两原日志、旧备份及候选均匹配当前封存。累计真实替换仍为 1；后续只读路径没有追加主文件或原日志的字节变化。系统 xattr 记录属于辅助观察。

## Open Questions

本源勘误单元无。

## Residual Risk

主路径的唯一当前设计内容使用完整 6feb SHA，旧备份继续承载旧历史验证。当前最终物理证据适用这次单元。后续再有任一漂移需停并记录真实状态。原 R46、R52、P0、F0、S1a 和其他全局 gate 保持其旧证据与 `NOT_ADVANCED` 状态；未来单元需各自重新绑定当前真实路径、source id 和权限。正式 HostCancel serializer、原容量验收、签名信任和六项尚未落地的读取均保留在各后续单元。当前实际编译读取为 9。

[候选与发布机制审查](code-review-20261121-host-cancel-source-erratum-phase-a.md) · [实际发布审查](code-review-20261121-host-cancel-source-erratum-phase-b.md)

汇总落盘时间 2026-11-21 21:08:37 +0800。


## 提交后复核

复核 Phase B 提交 `21a3dddcfb9bd98e2633974f319b6a1f339a083f`、tree `5207a4cb1935245f2a4a27c1ba9e93abc7b881b6` 和直接父提交 `332321c1054b5cb0932bab9703ffccab9bae834e`。该提交仅新增 Phase B 审查与更新实施记录。直接读取两份提交对象得到相同的 `7e9ef137…` 和 `f5dde0d3…`，并与工作树字节逐一比对。基线至已提交候选的九个路径全部属于审查和实施文档。常规 Git binary diff SHA-256 为 `c85946b0685bc39dfd2152638a1665b1c9634d85051b98bf1aee3ac0e525bdab`。按提交前审查时的拼接顺序重建得到同一 77,431 字节与 `87d088eee5107b5d009737be91eb98ce4544e9e0d7a5cb3106c50767cae0c69a`。Git 空白检查通过。待提交的唯一文件为本汇总。开放高／中／低维持 **0／0／0**。
