# HostCancel 主设计勘误候选与原子发布机制审查

未发现实质性问题。**Phase A PASS，开放高／中／低 0／0／0。** 本结论绑定落盘候选、精确物理封存和机制源码。主路径仍为原 89c 字节，实际主路径 replace 次数为 0。

## 冻结对象

接受计划为 commit `3e05a4826f41c831eb043823e444a2ce0a170a0c`，tree `b290a7d7cd71e1cff830cd82566c93ade6e74f79`，R1 SHA-256 `2e7482ec752e738016ca276fdc8ae42db4b0965bef3ea3ca3cbca9560a36d96b`。在外置 `workspace/tmp/host-source-erratum-native.4yrsechz/` 核对实际文件与回执。

| 对象 | SHA-256 |
| --- | --- |
| 外部主设计和独立旧备份各自的全部原字节 | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` |
| `candidate-authority-6feb.md`，1975350 字节、7182 行 | `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a` |
| 仓库 `host-cancel-source-erratum-20261121.patch`，11030 字节、12 行 | `0cbdb5ab4861fc123dff630154bc0aa5ff38c71429e54291d71d4e0e9d50d853` |
| 仓库 `implementation-20261121-host-cancel-source-erratum.json` 的 Phase A 记录 | `74c2386979d8f61eaa04f43afe812379f7587730e9d67db9af1802816531cde6` |
| `source-erratum-promotion.py`，0444 | `784804f922884b7fac41ab07a59970a6aeb446a93670638fa5f6d6c2fc324ae9` |
| `generate_erratum_candidate.py` | `546bed91e198af48edf011b2c9feafc04ed0dd2acc2ce5acfe393eeb968c9795` |
| `phase-a-atomic-validation.json` | `c0b32c36bf190950c05df6cdb39adb84c4fab6874151a56ff3621402ba9f3b83` |
| `phase-a-candidate-validation.json` 初始候选记录 | `bf806f2046a34b379e94b706ac572254bf66f3411be37f32c5a6e0f42fe9435e` |
| `candidate-refreeze.json` 最终物理封存，0444 | `06a6cb7a188d53c91bbdf1149462e8a556457a8ab1185061d6e28a026538f829` |
| 独立最终候选物理复验 QA | `a9b9e3b3b6f89cc728f01e050b11f973b829e955f0f4e5a7dcf4d99d84b03bcf` |
| 独立机制与实际系统调用 QA | `ee0cbb7cb59f6701f992972eb9ff752d201626c7387a0062908c3eec2b81753e` |

## Findings

E-C1 已关闭。初步脚本的 `os.listxattr` 在实际 Darwin CPython 3.11.15 不存在。最终脚本 209–241 行从独立的新目录和文件 FD 完成物理及字节分类。属性名观测标注明确的 pinned FD 平台限制，已从分类判断中移除。实际合成正常路径和发布后 RuntimeError 的路径均返回精确新 inode、读到正确字节及需要的 fsync 证据。无属性值读取，分类无第二次替换或回写。

## 验证

- 独立从实际主源和实际候选逐字重算补丁，用第二种方法直接解析补丁并在内存正式反向还原原文。完整字节只差 1248、1250、1272 三行。四摘要仍以已核四个实际 CBOR 为来源。版本／kind、member_count 以外的原外层 uint 最大值、156 上限及第 157 项拒绝、原根 framing 和所有权限条件均与接受计划相符。
- 旧主源 dev 16777232／ino 61963961，旧备份 inode 105266868，原 SHA 和完整物理 pin 均匹配现读，备份 0444。初建候选 inode 105270954、0444、nlink1，后续只观察到候选 `ctime_ns` 从 1795264834050734880 变为 1795264834344365119，原因未确定。原预检停止发布。控制者另行批准对这一个候选重开物理封存，备份和主源没有新增 pin。候选保持同一 inode、mode、uid/gid、mtime 及全文。新只读 no-follow FD 的实际候选、证据根和 `workspace/tmp` 的 fsync 全返回 0，独立新 FD 及当前现场完整 stat 与新封存一致。脚本硬绑最终 seal SHA 与完整 stat。此后任一物理漂移应停止。补丁是审查证据，已直接重核全部字节。
- 冻结脚本的独立旧备份实际 fsync 收据 SHA-256 `dce6e55e83817d705c3ca7e4acded3bea8d0866694c76cc6105af97af2e5c97b`。机制从实际与 no-follow 目录 entry 对应的持有 FD 读取原源／候选／备份，排他生成同目录兄弟文件，核 inode、权限、链接和全字节后同步它。发布前完成备份链同步和独立回读，再核原源及临时文件的最后身份，只调用一次同目录 replace。主父目录 fsync 后落盘独立同步记录，关联原阶段证据的 SHA 和 staged inode。实际可确认的新目录同步状态从这个阶段明确得出。
- 精确当前机制收据通过 **10 个实际隔离 POSIX 案例**。覆盖正常原子替换，旧备份或两级目录 fsync 失败时零替换，同 inode 时间漂移和父目录被置换时零替换，真实替换及同步后回复丢失，真实替换后主父同步失败，实际替换后 RuntimeError，以及相同候选字节但外来 inode。替换后只独立读回和分类。主父同步失败仅能确认可读的新字节，故障发生后的旧／新状态未拿来作为第二次写入的输入。独立 QA 收据明确绑定表中的当前机制和十案回执，实际系统调用仅指向合成目录。

## Open Questions

当前候选阶段无。

## Residual Risk

实际发布仍待控制者通过唯一写入窗口，在重新核对这组实物 pin 后单次执行。候选或主文件等任一已冻结物理对象发生后续变动应停止。切换成功仍需实际主父目录 fsync、独立新 FD 验收及唯一当前源身份记录。R46/R52/P0/F0/S1a 与其他旧 gate 继续引用各自原冻结。完整生产 HostCancel 容量样本读回、签名和实际运行资格留后续验收。

审查落盘时间 2026-11-21 20:52:29 +0800。
