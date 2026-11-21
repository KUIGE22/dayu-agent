# HostCancel 主设计勘误实施计划 R1

R1 只补充独立旧备份和候选证据的持久化证明，对应原审查 M1。主设计候选、六个 byte 替换及固定 patch 身份沿用原计划。

## 冻结基线

- 隔离 Git HEAD `68aa86eb9a4107557f44bc6937ffaa4665c7b31b`，tree `e31786743b479ed088b986c2c160ff9a5c8a4c48`。主设计在 Git 外，唯一主路径为 `/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md`。
- 原字节为 SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`，1,975,092 字节、7,182 行、末尾 LF。外置证据目录 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-source-erratum-native.4yrsechz` 已保留同字节只读 `original-authority-89c.md`。预检 `preflight.json` SHA-256 `afcebd7501844f272c6400ac29f057b9760bab7aef685363db4146c979046f7c`。
- 相邻 `host-remaining-reads-native.sjklooly` 下的控制决定 SHA-256 `60c5490def87fb28f27003ec2088b3ac0c8e2a95663a66d90307c2714c6af723`、补充 `eb4fff39b5c14eba63ae150d44807468bd74a313419c5e03ab35bfbe427d511d`，独立提案审查 `479513bb2dbcf342fd5b20d81045a8bd00c7397420294fb0c46557b6d791b487`。控制者选用 Option B，原四摘要的生成来历仍待证实。四摘要替换的中间讨论候选 `8dc0ff82b8d6e48645d2be623b4700a98de8b262a34c1318588fcff9ddbe0976` 对应单行修改。

## 确切候选

使用原始 UTF-8 字节做以下六个单次替换。每个旧片段在原全文出现恰一次，每个新片段在原全文出现零次。生成后反查旧片段零次、新片段各一次。以二进制读写保持 LF、末行、段序及全部其它字节。

第 1248 行的同名样本及其字节数保持原位，只替换下表四个 64 字符摘要。

| 样本 | 字节 | 原摘要 | 候选摘要 |
| --- | ---: | --- | --- |
| Snapshot | 10434 | `bcf3065e386939c9608e44c2ae6f91f90c6fde6ffd8f1b6b7f57cca6709bb488` | `bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd` |
| n154 | 64731 | `180bb0b2f480985ed610755d4e35616646357b42025e5fe2c7b0a9fbea1e1693` | `389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b` |
| n155 | 65075 | `5c75b256a2ea17d13d1734ffcffab2a9c8771eb0d731c47d563f8b8e1f4ec217` | `a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d` |
| n156 | 65419 | `9e918e348d0329371a348e217f74fe9dcc5b93dc753a92dbe97bf6a0331391e1` | `cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8` |

第 1250 行恰一次替换，下面依次列出旧片段和新片段。版本和 kind 继续为 1，数组及位图的成员基数固定为 n，其它列出的外层最大整数保持原值。

```text
all uint authority/receipt/count/epoch fields `2^64-1`
```

```text
`member_count=n`, uint maxima `2^64-1` for session incarnation, clear generation, receipt ordinals, pending/outbox deleted counts and post writer epoch
```

第 1272 行恰一次替换，下面依次列出旧片段和新片段。原 root 域、framing、PK CBOR 顺序、物理列、过滤和 null 后像仍以该行前文为准。

```text
and changes both roots when two physical ids are exchanged while all session filters remain equal.
```

```text
and verifies two controls while all session filters remain equal. Swapping distinct row payloads across the same physical PK set changes the pre root and preserves the post root. Replacing one actual physical PK with a previously unused PK changes both roots.
```

完整候选 SHA-256 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`，1,975,350 字节、7,182 行、末尾 LF。仅 1248、1250、1272 三行有差异，行字节数含 LF 分别为 1420→1420、1718→1815、2175→2336。以 `difflib.diff_bytes(difflib.unified_diff, old.splitlines(keepends=True), candidate.splitlines(keepends=True), fromfile=b"a/docs/quant-agent-shadow-trading-design.md", tofile=b"b/docs/quant-agent-shadow-trading-design.md", n=0)` 拼出固定 patch，11,030 字节、12 行、SHA-256 `0cbdb5ab4861fc123dff630154bc0aa5ff38c71429e54291d71d4e0e9d50d853`。生成前后用反向六替换和独立 patch 应用均可重建原字节。除这三个行的精确片段，原文中其它状态、门禁和引用全部逐字比对。

## 写入范围与实施次序

1. 当前只写本计划。后续 repo 交付仅 `docs/reviews/host-cancel-source-erratum-20261121.patch` 和 `docs/reviews/implementation-20261121-host-cancel-source-erratum.json`，另有控制者与审查者的该单元记录。上述 JSON 固定旧／新文档 SHA、字节及行数，patch SHA、三行差异，控制决定、独立验收及外置原／候选字节的地址和摘要，并记录原验证适用范围。用 patch 和两份外置不可写快照携带证据。仓库内无 2MB 文档副本。
2. 在外置证据目录用一次性 Python 3.11 标准库段落生成 `candidate-authority-6feb.md`。以排他创建写出，核字节及 SHA，设 0444 后在同一写 FD 上核对文件 fsync 成功，再新开只读 FD 复核。原 0444 备份只读复核并保持，按切前持久化检查确认其耐久性。校验完整差异、负例与补丁双向重建。候选、patch、验收记录和原备份交独立审查，控制者在准确的候选文件和 patch 摘要上完成冻结后，才进入下一步。临时验证脚本和输出只在外置证据目录，格式可复用标准库。生产代码、依赖、容器、部署目录和 Git 历史不承担实施。
3. 控制者持唯一源写入窗口。从已核无符号链接的实际父目录打开并保持 `O_DIRECTORY|O_NOFOLLOW` 目录 FD，使用相对 basename `O_RDONLY|O_NOFOLLOW` 打开原文并持有 FD。记录 `lstat` 与 `fstat` 的同一 inode，核常规文件、nlink1、uid501/gid20/mode0644、大小、mtime_ns、ctime_ns、源全文 SHA 及当前路径。父目录须匹配原 dev16777232/ino51687804/uid501/gid20/mode0755，旧文件须匹配 dev16777232/ino61963961 及预检其余精确 stat。比较前后 stat 时忽略 atime。原件与备份从各自新打开的只读 FD 复核。旧目标、父目录、候选或备份漂移即停止。
4. 在同一个持有目录 FD 下，用 `O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW` 排他创建一个兄弟临时文件。完整写入冻结候选的原始字节，设置并验证 0644，核 uid501/gid20、nlink1、同一设备和常规文件。通过相对目录 FD 新开只读 nofollow 临时 entry，核其 fstat 等于写 FD 后验证全文和 SHA，文件 `fsync` 必须成功。保存包含临时 inode、候选 SHA 和冻结对象的阶段证据。源与备份已观察到系统 `com.apple.provenance`，记录最终系统属性观测，操作范围按预检的 POSIX 身份与字节定义。最终切换前在同一持有窗口立即复核原 FD/目录 entry/path、全文、父目录身份与临时 entry/FD。若发现并发写者、路径元数据变化或失去单一写入窗口，停在切换前。同目录 replace 是原子发布，单一写入窗口负责防止其他获授权写者抢占。
   - 切换硬前置是原 89c 备份在独立证据路径上持久可恢复。在实际证据根和实际 `workspace/tmp` 父目录各保持 nofollow 目录 FD，核父根条目与打开的证据根是同一个目录。相对证据根新开实际 `original-authority-89c.md` 的 nofollow 只读 FD，核备份为常规文件、0444、nlink1、固定长度、原 89c SHA，且 pathname/stat 与 held FD 一致。主路径 replace 前，实际检查 `fsync(backup_fd)`、`fsync(evidence_dir_fd)`、`fsync(tmp_parent_fd)` 返回成功。后两项把备份／候选目录项以及本次新建的证据根本身同步到各自父目录。候选文件必须已完成步骤 2 的写 FD fsync。同步后分别用新只读 FD 重验旧备份和候选路径、dev/ino、mode、nlink、长度与原／新全文 SHA，实际完成结果写入阶段证据。主路径所在目录的同步另按步骤 5 进行。
   - 此主机若确证不支持在旧 0444 备份的只读文件 FD 上 fsync，允许在同一证据根排他创建最少一个 `original-authority-89c-durable.md`。取已核旧备份的同一原字节写入，持原写 FD 完成 chmod 0444 与文件 fsync，然后把该文件代入同样的证据根／tmp 父目录同步与独立 fd 读回。现有 0444 原备份和主路径保持原样。记录原调用的实际错误及不支持的证据，只有这个已确认能力差异可用此备选。其它 OSError、缺失 sync 凭证、补写或读回错误一律在主路径 replace 前退出。同步链终止、失败及备选选择均须出现在证明中。
5. 对相同目录 FD 只调用一次 `os.replace(staged_name, basename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)`，随即对目录 FD 调用 `os.fsync` 并检查成功。独立新开路径的 nofollow 只读 FD，与新 directory entry、刚才排他建出的 staged dev/ino、父目录、nlink、权限、全文件 SHA/字节/LF 和三行精确差异交叉核对。记录新文件及父目录物理身份、文件 sync 和目录 sync 结果、最终时间和只读快照路径，形成外置 `promotion-readback.json`。本次阶段证据不授予后续工作单运行权限。
6. 切换前失败可移除本次持有 inode 对应的临时文件，保留原备份。尝试 replace 后异常、fsync 结果不明或回复丢失时，使用只读新 FD 和阶段证据分类。旧原文须匹配旧 inode/物理冻结与旧 SHA，新候选须匹配 staged inode、owner/mode/link、实读字节和新 SHA。任何其它身份、消失、变化或读取不确定判定漂移并保全证据。当新候选可读但目录 fsync 无确证，记录可读的物理状态和未证实的持久性，保持无完成资格。恢复检查不重复 replace、不写回、不以旧备份覆盖现场。维护原只读备份足以在独立合规恢复任务中逐字恢复。

## 验收

- 独立使用原 28 键、31 字段和固定向量字面值重建四个实际 CBOR，逐字对照 `host-remaining-reads-native.sjklooly/host-cancel-literal-conformance-candidate` 候选，核上表新摘要及成员／证明累进、MSB 位图和空余位、内嵌 snapshot SHA。n154/155/156 分别 64731/65075/65419。n157 为 65763，仅用于原 65,536 字节拒绝边界。单独试行把 member_count 设为最大 u64，显示超出每项 7 字节且与实际成员数不符。边界内所有原字段、编码约束与演算法均由 patch 逐字比对。
- 重算根证明覆盖实际 SQLite 全列、非原生行序及同一 session 下三条 pending 和三条 outbox。以同一 PK 集合交换不同载荷，确认前根改变、后根相同。以未使用的实际 PK 替换一项，确认两根改变。沿用原域和原成员长度 framing。复用 S1a 独立证据核对和原 63/15/13 物理形状。两个控制案例和反向全文件重建均必须在候选审查前得到结果。
- 在隔离合成目录核对旧备份、正常替换与父目录 fsync，旧备份文件／证据根／tmp 父目录任一同步失败且零主路径替换，先于切换的旧文件／父目录身份漂移、一次切换后的 ACK 丢失只读辨认、以及其它身份／未证实 durability 的分类。生产替换仅针对这一主文档。现场读回原备份 SHA，核新 inode 和最终完整 SHA，验证所有源代码、SQL 和其它非清单 repo 文件均与原 tree 相等。安置资产清单 `dayu/investment/storage/sql/shadow_o16/d2/install-assets-a2-v2.json` 的 SHA-256 仍为 `90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673`，原 90 单元及来源与可执行清单的绑定仍逐字相同。检查实际 Git diff 仅该单元文档清单且 `git diff --check` 成功。
- 新勘误只确定后续工作单的一个候选设计身份。原 R46/R52/P0/F0、既有门禁记录、S1a/89c 历史验证保持原引用与结论。未来工作单经原 gate 独立绑定当时真实的 source/cwd、资产和实际运行证据。容量的正式资格仍由唯一生产 serializer 与真信任验收给出。此次新增 compiled read 为 0，现有 9 个，尚有 6 个目标读取体。此次验收范围是主设计勘误与字节保全。
