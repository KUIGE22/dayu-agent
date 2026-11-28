# Q60 F0 投影后的依赖闭包实测 v6

本次使用既有真实 PostgreSQL 16 独占夹具，从原 0008、M3 0009 经原协议进入 PBFEI/0010，
调用 `prepare_f0_provided_inputs` 后运行 `run_dependency_closed_subgraph`。
独占集群先停用 autovacuum 并等待 worker 退出，目录比较保留全部字段。
仅运行一次，预算显式为 3600 秒；执行阶段耗时 3496.635778083 秒。
首错后停止并整根回滚，没有修改失败源或补丁重跑。

## 结果

| 字段 | 实测值 |
| --- | --- |
| source_steps / execution_units / eligible_units | 6900 / 6898 / 6221 |
| executed / passed / failed | 3451 / 3450 / 1 |
| not_run_blocked / not_run_tainted / not_run_after_stop | 118 / 559 / 2770 |
| 首失败 execution_ordinal / id | 3460 / a068:s0031 |
| object | function:dayu_platform._common_forward_parent_is_sealed_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar) |
| sqlstate | 42601 |
| message | syntax error at or near "where" |
| root_rollback_exact / retained_objects | true / 0 |
| installable / live_acl_verified | false / false |

`executed` 包含真实 I 准入和首失败，不是成功 SQL 数。三类未运行互斥；
3450 + 1 + 118 + 559 + 2770 = 6898。F0 验真只排除 `a015:p2443`，不计作 P1 执行。
本轮只确认上述原生错误及失败位置，不在本轮推断修复或提高安装许可。

baseline_catalog_sha256 与 restored_catalog_sha256 均为
`f525197fab3b679b9201a490fd99338b32ca90025922ffd1490572317c23da57`。
authority anchor 字节不变，既存计划目录文件及本次记录的源码摘要前后不变。

## 输入身份及封存

磁盘 `body-order-f0-provided-v1.json`：65724138 字节，SHA-256
`c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680`。
磁盘 `install-order-f0-provided-v1.json`：33696952 字节，SHA-256
`21a2166bcc9c3b5166137431469ffdeb60553d9bb2c39055be31e0aaa9573bd8`。
本次实际准备图含运行期验真证据，运行图摘要为
`17dd19d71cc9a95f2ad447139f6a5bf919aed4c653994ce87fe8739c54a2c452`；
它与磁盘文件摘要是不同对象，不将两者混记。JSON 的 `seal_metadata` 分开保留两者、
F0 验真回执、排除项及源码身份。

新产物 `dependency-closed-run-v6.json`：96907251 字节，SHA-256
`ecceed31ebbac60547a525162006757117ae2006ebbeacef1f4b70e8110c4c16`。
已完整 `json.loads` 解析、读回比较且无 `IN_PROGRESS` 标记。
历史 v1–v5、runtime-obligations-v3 及其 pin 均未修改。

临时可复核入口：`workspace/tmp/test_q60_task9_v6_seal.py`。
命令：`source .venv/bin/activate && python -m pytest workspace/tmp/test_q60_task9_v6_seal.py -q -s --no-cov -p no:cacheprovider --tb=short`。
结果：`1 passed in 3555.31s`；目标 pyright 为 0 errors。
测试通过表示首错记录与保护边界核验通过；剩余未运行义务仍未验证。
