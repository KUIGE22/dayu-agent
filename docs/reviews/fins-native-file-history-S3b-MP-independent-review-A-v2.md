# Code Review — S3b-M/P 最终独立复审 A

## Findings

**PASS，open H/M/L = 0/0/0。未发现新增或残余实质性问题。**

C1–C4 已以当前冻结源码、原始验证证据和独立有界执行闭合。初审历史 FAIL 报告保持原样；本结论仅绑定 v2 冻结身份。

## Scope

- 时间：`2026-10-21T16:51:26.264069+08:00`，来自本机时钟。
- Repo：`/Users/wsk/workspace/dayu-agent`；branch `codex/fact-promotion-auth`；HEAD `d6f3c00a0fe9cfa4f3672d58177e07382046ff11`。
- 唯一冻结 scope：`/Users/wsk/workspace/dayu-agent/docs/reviews/fins-native-file-history-S3b-MP-code-review-scope-v2-20261021.json`，39879 bytes，SHA256 `ff60964da1542086b36686cdafe7ec5b41e2b4d269a7e9a920e60d2f95b2c057`。
- 比较基线：`/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-ikp4jm2d/before-working`；最终59 Python（30 production、29 tests/helpers）及README3；6个原 required absence 按新增文件审核。未把原 dirty50 的HEAD diff 当作本单元增量。
- 完整范围复审方式：自身初审已完整走读的51个Python与README3均与最终字节相同，重新核验每个pin；全部8个纠错路径审完整最终增量与调用链，包括新增修改路径 test_local_file_store。结合全范围before/after身份与完整原始验证证据，不将复审缩成四个探针。
- 独立性：只读自身初审和获准Root裁决/证据；未读或联系B本次纠错报告，未派其他reviewer或源码writer。
- 输出仅在指定 review-a-corrective；deepreview默认docs/reviews输出由本次明确allowlist覆盖。无源码/测试/README/controller/其它docs/index写入。无真实home、credential/.env/profile/unknown untracked内容读取，无production CLI init/reset/provider/DB/Docker/network。

## C1–C4 关闭证据

### C1 — closed（原M）

- 代码：`dayu/fins/storage/_fs_blob_core.py:201-222`。
- 机制：请求仅在逻辑名称匹配时做 NFC＋casefold；持久 metadata 名称已通过 NFC 校验。processed map 与 source files 都在 body guard、本地路径解析及远端 body 读取前查询该身份，不改写持久名称、实际请求 key、ref 或 URI。
- 独立证据：原 A 大小写反例的四个请求现均返回 NOT_PUBLISHED；独立执行的12个角色/local/S3/大小写与NFD拒绝用例，以及8个 null/未登记请求保留原 key 用例全部通过。

### C2 — closed（原M）

- 代码：`dayu/fins/storage/local_file_store.py:168-225`。
- 机制：先拒绝原 key 中的 .. 组件，再使用同一 Path.parts 词法视图构造 guard 与实际未 resolve 路径；processed 家族与 control 保留名均按 casefold 识别，末组件别名检查先于 resolve，并保留根目录约束。列表也按规范相对路径及同一家族/名称规则过滤。
- 独立证据：原 A LocalFileStore 的12个 key/操作反例现均抛 ValueError；独立执行30个控制 key/API 用例、source同名普通文件与正常processed正向用例、4个真实注入store的symlink/hardlink及doc/doc-dot用例，内容/inode/流位置/.part副作用检查全部通过。

### C3 — closed（原M）

- 代码：`dayu/fins/score_docling_ci.py:1084`；`dayu/fins/score_docling_ci.py:2357`；`dayu/fins/score_docling_ci.py:2560`；`dayu/fins/score_sec_ci.py:1147`；`dayu/fins/score_sec_ci.py:2888`；`dayu/fins/score_sec_ci.py:3129`。
- 机制：只把权威 control loader 的 INVALID_RECORD 转成已有单文档 metadata 完整性 ValueError；SEC 发现阶段把 detector 的 INVALID_RECORD 归到当前文档。Docling 发现阶段记录缺失 control，健康文档继续处理。repository/loader/detector保持严格；MIGRATION_REQUIRED、CONFLICT及普通I/O错误原对象传播，body读取位于该窄catch之外。
- 独立证据：独立执行两个scorer的健康＋坏JSON/inventory/缺失/migration混合批、SEC已知manifest-form与detector发现分支、JSON/Markdown报告可达、非INVALID错误身份及4类SEC detector零fallback用例，全部通过。

### C4 — closed（原L）

- 代码：`dayu/fins/score_docling_ci.py:804`；`dayu/fins/score_sec_ci.py:917`。
- 机制：两处陈旧 blob_repository Args 已删除。独立按修改/新增函数AST签名与Args双向核对，并要求Returns/Raises段以及完整参数/返回注解。
- 独立证据：reviewer-function-audit.json：238个修改/新增函数，缺失/额外参数、必需说明段及注解均为零问题；其中114个production、124个tests/helpers。

## 全范围覆盖

已覆盖 strict JSON/ref闭包、typed source/rejected转换及真实producer新位置ref、processed普通新增/保留/替换/收缩、snapshot单一control/manifest owner与复用、SEC/CN缓存路径、control/body读路由、local/S3别名防护，以及init EX/namespace/recovery/marker/逐文件原子写/失败重试边界。所有未变字节的既有审查证据与最终差异在JSON逐路径绑定。

| Final path | 本次复审依据 |
| --- | --- |
| `dayu/fins/domain/document_models.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/_fs_storage_utils.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/_fs_source_document_core.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/_fs_processed_core.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/_fs_maintenance_core.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/_fs_blob_core.py` | 完整最终纠错增量与调用链 |
| `dayu/fins/storage/_fs_storage_infra.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/repository_protocols.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/fs_processed_document_repository.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/sec_download_persistence.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/sec_download_state.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/cn_download_source_upsert.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/docling_upload_service.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/active_6k_retriage.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/rejected_6k_rescue.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/tool_snapshot_export.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/processing_helpers.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/processed_snapshot_helpers.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/sec_process_workflow.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/sec_pipeline.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/pipelines/cn_pipeline.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/ground_truth_baseline.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/score_docling_ci.py` | 完整最终纠错增量与调用链 |
| `dayu/cli/workspace_migrations/runner.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_storage_cross_process_recovery.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_storage_split_repositories.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_storage_spec_gaps.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_rebuild_staged_store.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_delete_entry_staged_delete.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_destructive_inventory_contraction.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_batch_admission_classification.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_local_file_store.py` | 完整最终纠错增量与调用链 |
| `tests/fins/test_ground_truth_baseline.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_sec_rebuild_workflow.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_active_6k_retriage.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_sec_download_source_upsert.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_sec_pipeline_download.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_sec_pipeline_download_stream.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_score_docling_ci.py` | 完整最终纠错增量与调用链 |
| `tests/fins/test_score_sec_ci.py` | 完整最终纠错增量与调用链 |
| `tests/fins/test_sec_pipeline_helpers.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_tool_snapshot_export.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_tool_snapshot_export_helpers.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_sec_pipeline_rejection_registry.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_helper_modules_extra.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_cn_download_workflow.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/storage_testkit.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/legacy_repository_adapters.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/domain/file_metadata.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/domain/processed_snapshot.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/cli/workspace_migrations/fins_native_file_history.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_file_metadata.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_processed_snapshot_publication.py` | 完整最终纠错增量与调用链 |
| `tests/cli/workspace_migrations/test_fins_native_file_history.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/score_sec_ci.py` | 完整最终纠错增量与调用链 |
| `dayu/fins/pipelines/sec_safe_meta_access.py` | 自身完整初审＋最终字节同一性复核 |
| `dayu/fins/storage/local_file_store.py` | 完整最终纠错增量与调用链 |
| `tests/fins/test_sec_safe_meta_access.py` | 自身完整初审＋最终字节同一性复核 |
| `tests/fins/test_cn_pipeline_coverage_extra.py` | 自身完整初审＋最终字节同一性复核 |
| `README.md` | 完整README增量＋最终字节同一性复核 |
| `dayu/fins/README.md` | 完整README增量＋最终字节同一性复核 |
| `tests/README.md` | 完整README增量＋最终字节同一性复核 |

## 验证与身份

- 审前及审后：HEAD、81 code pins、README3、其它48保护pin、98份before-working基线、6份required absences与空index均通过。作者v1/v2、Root验证v1/v2及指定合同/冻结/裁决输入pin一致。未发生漂移。
- Root及作者共139份artifact pin逐项核验通过。双方final raw JUnit独立解析均1637 tests、0 failures、0 errors、0 skipped，命令精确54模块；Root使用正常conftest与no:cacheprovider。作者使用owned cache的已裁决差异明确保留，未宣称两条命令相同。
- Root exact59静态命令路径集合与最终modified列表相等，Pyright 0 errors/0 warnings，Black59文件无需改动，Ruff全部通过。Root/作者raw coverage JSON按完整模块语句＋分支整数分子/分母重算，30模块全部>=80%，最低81.67006109979633%；无新增coverage排除。
- reviewer独立AST审计238个语义修改/新增函数：114 production、124 tests/helpers，Args双向、Returns/Raises和完整参数/返回注解均零问题。
- reviewer在新owned目录重跑原A两份反例脚本：C1同inode大小写请求全部NOT_PUBLISHED；C2所有等价key的read/put/delete全部固定拒绝。另正常conftest有界执行77个纠错反例全部通过（206 deselected），涵盖role/local/S3/NFC、null/未登记key、控制别名全API/list/真实注入、两个scorer混合批/JSON及MD报告、非INVALID错误身份及SEC detector零fallback。没有重跑完整54模块。

本次owned证据：

- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/probe_casefold.py` — 1662 bytes；SHA256 `d614e811910a8bb70cc66bc22ffb32e8d89714384f6680b5a743d8806bfde77f`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/probe_casefold.py.stdout.txt` — 479 bytes；SHA256 `3cda7e4af85c40d11e9a70061aff657f738c381554589e611b27a57587b037fe`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/probe_casefold.py.stderr.txt` — 0 bytes；SHA256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/probe_local_keys.py` — 1276 bytes；SHA256 `56cb05f7a0bd88e7a4453b47cdbd0873f645d51aa3a87e43c74040162996736b`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/probe_local_keys.py.stdout.txt` — 2056 bytes；SHA256 `8b18fd2fe44b9722d7438e49c92d16f3a8bab55ff5e2d71563e74201a01c561f`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/probe_local_keys.py.stderr.txt` — 0 bytes；SHA256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/bounded-command.json` — 1514 bytes；SHA256 `76879a4c734a3fab2cfd50cada9fb143ba3ac4269c2ad1e21e12efe0704c0dfc`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/bounded-corrective.xml` — 13192 bytes；SHA256 `c713e88bfd9ed9a2aeb9da5040df861b01566d227108dea6eb59b7e8fe4ed290`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/bounded-corrective.stdout.txt` — 195 bytes；SHA256 `fae0d60cdd2ea86824fce4aca5a95d01df9bc059ea5040d061569e267ee0c531`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/bounded-corrective.stderr.txt` — 0 bytes；SHA256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/reviewer-function-audit.json` — 76034 bytes；SHA256 `3059a2406194be3b6eed00be5cfb8860cf3c50c9f4b5b89157892bc0fb4b9722`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/independent-validation-counts.json` — 16422 bytes；SHA256 `d65f7f32cc39640b2e878f29633ed76973b6b753a5ae6cb3b38403ddc330b5b9`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/validation-artifact-pin-checks.json` — 18454 bytes；SHA256 `41f1f9afef999d9b8745cf6a7a31bd5b5c9a19656a3b26fcf394bf83ad0f9837`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/identity-before.json` — 13204 bytes；SHA256 `c892965243dd510689e74f79ca629b8f6a7442675fdc445d514e9d0bb3a1feed`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/identity-after.json` — 13327 bytes；SHA256 `f54302d961b4a4de7a332d04e817d9d14673df18055f3a6f15cfe49e5ee96aa5`。

## Open Questions

无。

## Residual Risk

- 本次为完整当前增量审查，不宣称逐行重审全仓未修改代码。
- S4原生发布、policy/record认证、精确历史reader、processed水合、startup及MinIO仍延期；本结论不代表S3b父级汇总或业务闭环接受。
- advisory fence不能阻止不守约的旧进程或恶意TOCTOU；该限制保留在既定部署边界。

机器可读完整逐路径before/after、原始验证重算结果、closures与identity：`/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-a-corrective/code-review-20261021-165126.json`。
