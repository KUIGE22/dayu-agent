# HostCancel 主设计勘误实际发布审查

未发现实质性问题。**Phase B PASS，开放高／中／低 0／0／0。** 完成资格绑定当前只读物理封存和一次实际发布收据。

## 冻结对象

- 基线 `68aa86eb9a4107557f44bc6937ffaa4665c7b31b`，接受计划 `3e05a4826f41c831eb043823e444a2ce0a170a0c`，接受候选 `332321c1054b5cb0932bab9703ffccab9bae834e`，tree `d0aa91b1af7cc2bdcf16018d43d0445cb6e56b68`。实际发布继续使用 [Phase A 审查](code-review-20261121-host-cancel-source-erratum-phase-a.md) 已审机制 SHA-256 `784804f922884b7fac41ab07a59970a6aeb446a93670638fa5f6d6c2fc324ae9`。单次执行控制封存 SHA-256 `e94290ce37e4af3a1fc9db3d18fdce704a4aceefe75b08b8cc1d478b65302157`。
- 主文档是实际项目路径 `/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md`。前一版 1,975,092 字节，SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。当前版 1,975,350 字节、7182 行、末尾 LF，SHA-256 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。前版保存于实际独立 0444 旧备份。

| 原生证据 | SHA-256 |
| --- | --- |
| 实际 `promotion-stage.json` | `d09e61e1a00946f363ff3c71e8441189e7bc27301ec503913436182e063a9fe0` |
| 实际 `promotion-stage.directory-sync.json` | `183857e9da815679cbca66b099009ec600c7018c946fb03939ae50c1f2403bab` |
| 实际 `promotion-readback.json` | `b712a5ab573e68450a2cb98dd39c20668574beef3eb714dd807856fdef34234c` |
| `promotion-readonly-stop.json` | `de7d961c5506926ddec092c1f3b4cb009616d7dc6fa96d608760d81d4cbae178` |
| 独立 `qa/phase-b-independent-stop.json` | `1c30fb8506d456c6a5c44165984f942773022fbded3bffc817ccfd5bc7eb260a` |
| `final-source-refreeze.json`，0444 | `501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13` |
| 受审仓库 patch | `0cbdb5ab4861fc123dff630154bc0aa5ff38c71429e54291d71d4e0e9d50d853` |

## 审查证据

- 主路径发布仅一次。实际 stage 收据的 staged dev／ino 16777232／105275493、完整候选和原写入前冻结，与主目录同步收据逐项关联。五个实际文件／目录 fsync 返回 0，唯一一次 `replace` 返回 0。发布前父目录 dev／ino 16777232／51687804 与当前持有路径相等。已发布 inode 来自刚才的兄弟暂存对象，旧主文件 inode 为 61963961。当前 0644、uid501/gid20、nlink1。
- 发布后首次独立只读复验发现物理身份漂移，资格确认暂停。原收据及两份 stop 记录分别保留。主文件 `ctime_ns` 自 1795265748442768635 变为 1795265801781416023，阶段日志自 1795265748441630426 变为 1795265748681906663，目录同步日志自 1795265748442929010 变为 1795265748687525250。实际文件其余 stat 和完整 SHA 持续一致。原因保持未证实。
- 控制者仅对这三个原内容相同的对象批准一次新只读封存。新证据记录了三个 no-follow 只读文件 FD 及三个真实目录 FD 的实际同步成功，并将其与发布时的主父目录同步日志明确区分。独立用持有父目录 FD 逐个开同名不跟随链接的只读 FD，对实际主文件、两日志、旧备份及候选各两次核 pathname/fstat、父目录、原始字节、文件模式、inode 和完整 SHA。与最终封存逐项相等。累计实际主路径 replace 仍为 1，只读恢复的主路径替换、主字节写入及两原日志写入均为 0。可选系统 xattr 观测没有参加任何权限或文件身份结论。
- 独立以现有主文件、只读候选与旧备份核精确全文。六次替换只触及 1248、1250、1272 三行。实际 patch 在内存正向逐字得当前版，反向逐字得旧 89c。生产样本唯一字节／摘要门槛、原阈值与 157 拒绝规则以及原 SWEEP 根 framing 持续有效。旧文可用于经独立批准的历史恢复和原 gate 复核。
- 单元仅改外部主设计的上述字节及仓库文档证据。原 R46/R52/P0/F0、S1a 和其他已接受 gate 继续原标签和授权状态。以后对象须按自身独立 gate 新鲜绑定实际 6feb 当前主路径和权限。

## Open Questions

当前源勘误单元无。

## Residual Risk

实际 root 已批准的完整最终物理 pin 仅适用此次源修订。后续任何再次漂移应停并保全证据。未来继续落实 S1b 生产容量和真实验签，以及六项读取和实际运行权限。新版本身份由各未来单元重新验证。

审查落盘时间 2026-11-21 21:03:43 +0800。
