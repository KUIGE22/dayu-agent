# S3b 父级跨片复核 — 独立 Lane B

## 结论与身份

- **当前 S3b-R + M/P 跨片范围未发现新增实质性问题；open H/M/L = 0/0/0。** 这是只读审查结论，不是父级 accepted 决定。
- 时间：2026-10-21T09:17:36Z；repo：`/Users/wsk/workspace/dayu-agent`；branch：`codex/fact-promotion-auth`；HEAD：`090a01d669ed073d798260a31535d12cb2d484c5`。
- R 本地接受提交：`800689822c917186d44e2ff17a0d0dcfe919623e`；M/P 代码提交：`0354eeb519a2eecc2a47832f000a275390f9b9ea`；当前 HEAD 是后续接受记录提交。审查清单内 S3b 源码 Git porcelain 为空，index 路径数 `0`。其它既存 dirty/untracked WIP 未归入本片。
- 输入：`AGENTS.md`、父计划 v3 §7–10、R v4 计划与最终审查、M/P v3 合同与最终 A/B/Root 审查、当前 controller；按真实源码链路复核。指定文档和源码 SHA-256 在 `report.json`。未读 Lane A 父级报告。

## Findings

未发现当前 S3b 合同内的实质性 open finding（H/M/L **0/0/0**）。

## 跨片调用链证据

| 约束 | 本 Lane 观察 |
| --- | --- |
| R reset 与迁移 | `dayu/cli/fins_state_reset.py:129-156` 在读 `.dayu` 前取得 workspace EX，先核 recovery roots 和全部子项，再只删普通子项；`fins_history/fins_writer.lock/fins_writer.json` 原位保留。`dayu/cli/commands/init.py:729-738,1922-1949` 只在 reset 分支调用 helper，后续 config/assets 与 migration 按原序执行。`dayu/cli/workspace_migrations/fins_native_file_history.py:230-270` 独立取得 EX、预检四类 owned 路径/recovery/marker，再逐文件 null-only 升级，最后写格式 marker。|
| 严格格式与保留 ref | `dayu/fins/domain/file_metadata.py:129-154,204-329` 拒绝重复键、非法 JSON/ref、缺历史字段及 processed map/inventory 不一致，迁移只补 missing null；`document_models.py:68-117` 对 typed source/rejected ref 明确编码/解码。结构验证不等于 S4 record/policy 认证。|
| source/processed 生产者与普通读 | SEC 新下载取实际 `file_meta.native_history`、skip 沿用旧条目（`sec_download_persistence.py:100-129,313-335`）；rebuild 严格验证后复制旧 entries（`sec_download_state.py:323-356`）；CN/HK 共用 `cn_download_source_upsert.py:42-87`；Docling、active→rejected、rejected→active 分别取新存储结果（`docling_upload_service.py:375-400`、`active_6k_retriage.py:433-459`、`rejected_6k_rescue.py:579-602,634-664`）。`_fs_blob_core.py:201-227` 对 source/processed 已登记 nonnull ref 在 path/GET 前 `NOT_PUBLISHED`；`:442-468` 对 processed nonnull list_files 在 stat 前阻断；`_fs_source_document_core.py:839-869` 对 nonnull get_source 在构造 Source 前阻断。当前普通 local/S3 存储结果无 native ref（`_fs_storage_infra.py:581-600`、`local_file_store.py:81-88`、`s3_file_store.py:518-525`）。|
| processed 单 owner | exporter `tool_snapshot_export.py:753-834` 只 PUT 7/9 个 body，收集真实 FileObjectMeta 后调用一次 `publish_processed_snapshot`。`_fs_processed_core.py:92-129` 一次写 control header、files/file_history 与 manifest；`:131-170` reuse 只从合法 control 投影 manifest；`:475-583` 普通更新维护 map、去 snapshot header、标 reprocess。`processed_snapshot_helpers.py:26-61,93-116` 将 control 经 processed 仓储读、body inventory/物理列表经 blob 比对。|
| 两 scorer 逐文档错误 | Docling `score_docling_ci.py:804-851,2357-2401,2560-2611` 与 SEC `score_sec_ci.py:917-955,1065-1127,1147-1256,2888-2940,3129-3173` 均由 processed 仓储读 control、blob 读 body；只把 control `INVALID_RECORD` 归属当前文档 completeness failure，`MIGRATION_REQUIRED`/其它 NativeHistoryError 与普通 I/O 继续传播。SEC 仅在 control 真缺失时使用既有 body form_type fallback。|

## S4 残余门槛，不计 S3b finding

父计划 §7.3、§10 将 rejected 精确历史 reader 与 rescue 接入交给 S4；M/P v3 §3 当前 nonnull 阻断范围仅列 source/processed 的 `get_source`、`read_file_bytes`、`list_files`。目前 `_fs_maintenance_core.py:312-375` 的 rejected bytes API 仍按 current key 读。本 Lane 在**隔离临时 local workspace** 人工传入结构合法的 nonnull rejected ref 后覆盖同名 current body，观察到持久 ref 未变而读取结果从 `old` 变成 `new`。当前 ordinary producer 只返回 null；因此此反例是 S4 接入门槛，不是现阶段 S3b open finding。`sec_6k_rule_diagnostics.py:652-660` 会把 OSError 类错误吞成空文本，S4 引入 NativeHistoryError 后需一并核对传播。

S4a/S4b/S4c/S5 的 journal、真实发行/版本读取、processed hydration、startup 与隔离 MinIO，以及投资业务闭环均未由本 Lane 验收。R/M/P 最终报告记载的 1637 tests/54 modules 是先前冻结验证，本 Lane 未重跑；本次只执行上述隔离 local 反例。未运行真实 CLI init/reset、provider、DB、Docker、网络，也未读凭据、`.env`、profile或未知 untracked 内容。

## Open Questions

无阻碍当前 S3b 跨片复核判断的问题。父级接受与 S4 义务裁决仍归 Root。
