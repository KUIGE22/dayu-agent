# Host V3 A1.4 独立代码复审

结论 **PASS，开放 H/M/L 0/0/0**。适用于下列精确五文件候选和纯归档编码、验证、计量范围。

- 基线 HEAD `3e2d9f94bb0ae318db07b780e721614cb523c08a`，tree `9d0c02dd184ac484c0bf0932af7f87f6d9b46e94`。
- 冻结计划 `e5ec099646923d58573d683ea69f67ace669152df33a42e2983fd12b5aa94c6f`。候选 tree `9724dc0c5bafbb6d417c14cbb060b0bd0149f1cd`，按基线 tree 和候选原始文件字节独立计算。
- 以基线为左、候选五路径为右的 full-index binary patch 长度 272171，SHA-256 `7620c74bb83285025143d222c2719db6e3aa4616145cd4637cd9f0de8abc88dc`。用已跟踪文件 diff 与新增文件 no-index diff 按路径序独立重组，反向 `git apply --check --reverse` 通过，工作树文件未改动。控制端冻结五文件清单 SHA-256 `f857d46c2656fd0e8f9abc371e2654e9153b1f8ca22e95c0a35786ea580f2af6`，tree 与补丁逐项匹配。

| 路径 | SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/receipt_archive.py` | `43cddee6ea2f3b181d86221362bcdc7cdaf7275557f436d65291996d389e949e` |
| `tests/README.md` | `697f4793b56609e58ea66b722cdef8a0d64747a7d81bc4297ae5227c35890510` |
| `tests/application/test_host_store_v3_receipt_archive.py` | `55207bcce6817ea97ca813ea17ea320f656c509c9d8b2f35249ab34df8162a53` |
| `tests/fixtures/host_store_v3/archive_arrays_and_roots_v3.cbor` | `0c6757f477a44fab9ed30831f77b0bf034f3c540c5eb764de1cbe6d28bc373b7` |
| `tests/fixtures/host_store_v3/archive_arrays_and_roots_v3.json` | `634bb9e5dd8841c49c023e0d8a2f5c699767a1a5a82a6ae4712f7d8f448b7849` |

已关闭两个源代码复核问题。M1 的五个物理检查点摘要字段先验精确字符串类型，再与实际归档摘要比较。M2 续接容量计量从已核的 SEALED 前段、同一快照的实际 OPEN 前缀，或本批较早候选选择原 BEGIN。调用者附加的 BEGIN 只作完全相等断言。OPEN 前缀重核链头、数组计数与两类字节总量。合成回归覆盖缺证据、不同 BEGIN、错误汇总和不同 SEALED 链。非空聚合输入的 wrapper 总量受每条 602..131072 字节的可行范围约束。

编码依固定键 0..11 和四组独立域计算数组根。段根前像排除自身，外层键 5、键 7 、物理检查点的五个摘要及其他锚点均回核。回执消费完整、有序的 ordinal 和 boot 链，三组索引先独立派生再按完整规范 member 字节排序，逐项比较原输入。单包装读取限制为 131072 字节，验证只保留一份原始归档及其跨度、索引和链锚。完整字节计量包含四个数组头，按每个前缀的实际 PREPARE 测量，保留非单调前缀的最大可容纳项。

独立运行归档与 A0、Host V3 schema、P0 runtime 测试共 93 项通过。控制端归档专项 56 项通过，分支覆盖模式下源码覆盖率 98%。Ruff、Pyright 和差异检查通过。重新生成的 JSON 和 CBOR 分别为 159160 和 38210 字节，与候选逐字节相同。另外用独立 CBOR framing 构建 23、24、255、256 条小段并核对四个根、段根、精确外层字节数 182、184、184、186。容量复核从同段 OPEN BEGIN 得到 2418、4040 字节，从跨段 SEALED BEGIN 得到 1002、2624 字节，均与实际构建归档逐项相同。

同一源码 SHA 的补充证据如下。临时 SQLite 行为合成元数据回读并回滚。65536 条结构回读和 1 GiB 投影只覆盖编解码与计量。

| 证据 | SHA-256 |
| --- | --- |
| [a14-native-archive-readback-final.json](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a14-native-archive-readback-final.json>) | `2f699c60a5e5f0eb8d50b86a1d602164a2381a62c9a613706628f7192d39bee4` |
| [a14-capacity-readback-final.json](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a14-capacity-readback-final.json>) | `85d84f10ef0ff934197e6e4df2a054057758c2e82199b4b574806a287afa68bd` |
| [a14-max-segment-readback-final.json](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a14-max-segment-readback-final.json>) | `40809b862e6d98d88bb93139720b1941691094819783cf33830d0670bc1c35e1` |

正式轮转写入、文件耐久性、启动和委托操作仍按后继阶段验收。
