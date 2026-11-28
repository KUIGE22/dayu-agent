# Code Review — S3b-M/P independent corrective B

## Scope

- Mode: current changes，最终完整 S3b-M/P 增量与纠错复审。
- Repository: `/Users/wsk/workspace/dayu-agent`；branch `codex/fact-promotion-auth`。
- 审核时间: `2026-10-21T16:55:18.536507+08:00`。
- 唯一冻结目标: `/Users/wsk/workspace/dayu-agent/docs/reviews/fins-native-file-history-S3b-MP-code-review-scope-v2-20261021.json`，39879 bytes，SHA256 `ff60964da1542086b36686cdafe7ec5b41e2b4d269a7e9a920e60d2f95b2c057`。
- HEAD 开始/结束均为 `d6f3c00a0fe9cfa4f3672d58177e07382046ff11`；index 开始/结束均为空。
- Base: `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-ikp4jm2d/before-working`。59 Python 中 53 项原有文件按该工作盘比对，6 required absence 按新增处理；原50 dirty/44 untracked不从HEAD diff归本片。
- 最终完整 59 Python、30 production、README3 全部属于本次复审。本人完整初审的阅读与证据延续有效；已重建 final59 累计diff，并确认仅8路径有纠错差异，其余51个已修改Python和README3与本人初审字节一致。8路径纠错已逐行审查，同时重走 codec→producer→snapshot owner→仓储→consumer 的真实调用链；本报告不是只核四个探针。
- 已核 accepted plan v3/source freeze、自己的初审、Root C1–C4裁决/纠错合同、命令addendum、作者v2及Root fresh v2。未读或联系A的本次纠错报告；未派代码写者。B独立覆盖全部请求范围。
- 排除范围: 无请求内文件遗漏；无关原dirty/untracked内容、S4原生发行/历史读水合/startup、MinIO与shadow业务闭环不属于本片实现义务。
- 完整逐路径scope和before/after身份在同名JSON；完整列表也列于下文。写入仅在指定review-b-corrective，未写仓库源码/测试/README/controller/docs/index。

## Findings

**未发现新增或残余实质性问题。open H/M/L = 0/0/0。**

### C1（原中级）— closed

`dayu/fins/storage/_fs_blob_core.py:201-225` 在读取metadata后，用请求名的 NFC + casefold 与已严格验证为NFC/casefold唯一的持久名关联known ref。source和processed的任一匹配非空ref都先抛NOT_PUBLISHED，随后才可能进入body guard、路径或GET。null及真正未登记staging仍将原请求名传给普通读取，不改持久name、ref或S3 key，也不使用当前inode认定ref身份。

B独立探针 `probe_native_alias_v2.py` 用filings/materials/processed、case/NFD、standalone/真实explicit batch共12例，均在body guard/path/GET零调用时NOT_PUBLISHED，metadata不变且token终结。bounded77另含local/S3模式以及null/未登记请求保持原key的反例。

### C2（原中级，含B1）— closed

`dayu/fins/storage/local_file_store.py:185-223` 先拒绝 `..`，再以同一 `Path.parts` 词法视图确定owned role和未resolve目标；processed family采用casefold，末组件先执行既有symlink/hardlink/control guard，之后才resolve和root confinement。list的control过滤也采用family/control casefold。

B初审的 `//`、`/./` control GET/PUT反例重放后均为固定ValueError。实际注入LocalFileStore的blob PUT在`doc`和`doc/.`两种句柄都被拒绝，control仍为CONTROL。bounded77包含31个LocalFileStore用例和4个真实注入symlink/hardlink用例，覆盖read/stat/put/delete/list、control bytes/inode不变、输入流未读、无.part副作用；正常processed body和source同名body仍可往返。

### C3（原中级，含B2）— closed

两套 `score_document` 仅在权威control loader边界将INVALID_RECORD转换为现有安全前缀ValueError，以进入既有completeness失败聚合。SEC发现阶段需要真实form detector时，在当前document边界记录INVALID_RECORD；detector与仓储本身仍保持原异常传播、零body fallback。MIGRATION_REQUIRED、其它native错误及普通I/O继续原对象抛出。Docling发现缺control时现在也归属该文档failure。

B原始真实scorer探针的非法JSON/不匹配inventory现均返回一条completeness failure，MIGRATION_REQUIRED仍抛出。bounded77包含两scorer的健康+损坏混合批、非法JSON、非法inventory、真缺文件、待迁移、SEC空manifest form发现、非INVALID_RECORD同对象以及detector零fallback；健康文档继续评分，JSON和Markdown报告均含健康与坏文档身份。修复没有把格式损坏变成成功fallback或cache miss。

### C4（原低级）— closed

两个 `_load_snapshot_meta_required` 的陈旧 `blob_repository` Args已删除；新增行为的ValueError/NativeHistoryError/OSError说明已同步。B独立以before-working作AST语义比较并递归计入nested函数，核对238个变更函数（114 production、124 tests）的实参/文档双向集合、Args/Returns/Raises和注解，问题数0。`independent-function-audit-v2.json`保存逐函数结果。

## 完整范围的审核结果

| 真实链路 | 最终核查 |
| --- | --- |
| file_metadata / domain models | 严格UTF-8/JSON/重复键/finite域、规范名称与casefold唯一、missing与malformed、typed ref往返、未知业务JSON保真 |
| source / rejected producers | source ordinary读写、SEC skip/304/rebuild、CN/HK、Docling、active→rejected与rescue采用真实stored result ref；普通metadata严格验证与NativeHistoryError穿透 |
| processed owner / exporter | typed header唯一owner、7/9 body实际结果、control不入blob/inventory/map、has_financials==has_xbrl、manifest-only reuse不改body/ref/generated_at、普通更新使header失效 |
| storage / batch / alias | ordinary files/map增删替换同步、nonnull在S4前固定失败、local读取不ensure目录、S3 explicit/journal语义、SH/auto/join、committed+staging静态预检与取消/回滚路径 |
| consumers / CLI migration | match精确header/inventory/物理entries与reprocess、baseline先验证再动目标、两scorer控制读路由/失败归属、EX先于业务读、四布局preflight、null-only/mode保留/原子写/marker/retry |
| tests / adapters / README | 29个修改test/helper与真实反例、普通与专用snapshot adapter职责、fixture显式新格式、README3实际文档边界和当前限制 |

## 验证证据

Root fresh和作者v2的raw JUnit分别解析得到 **1637 tests、54模块、failure/error/skip均0**。逐个测试类归属其精确模块，未把class名误当额外模块。Root exact59 Black/Ruff/Pyright的命令集合与scope完全相同、exit均0；作者all81/README3/exact59也与scope一致。19个Root产物与120个作者产物pin已核验。

分别从Root与作者raw coverage JSON重新计算全部30个生产完整模块的 `(covered_lines + covered_branches)/(num_statements + num_branches)`，全部>=80%；Root最低是 `_fs_storage_infra.py` 的 **1203/1473 = 81.67006109979633%**。未用目录平均、函数切片或显示舍入替代该门槛。

作者full54使用自己的cache_dir；Root fresh full54使用正常conftest与`-p no:cacheprovider`，符合冻结addendum。两命令未宣称相同。B未重跑full54；在自己的目录独立执行77个新增纠错用例，**77 passed / 206 deselected / 0 failure/error/skip**，2.38秒；再执行原B反例和12个独立native-name/batch探针。命令、raw stdout/stderr/JUnit及结果均有固定pin。

开始与结束HEAD/code81/README3/其它48/空index、作者v1/v2与Root v1/v2均一致；59项before-working/required-absence身份已核对。原始dirty50/untracked44没有被stage或归本片。probe采用新建明确safe_env、repo .venv、自有COVERAGE_FILE和pytest临时目录；未读真实home/credential/.env/shellprofile/unknown untracked，没有真实CLI init/reset、provider/DB/Docker/业务网络。

## 完整 production 清单（30）

- `dayu/cli/workspace_migrations/fins_native_file_history.py`
- `dayu/cli/workspace_migrations/runner.py`
- `dayu/fins/active_6k_retriage.py`
- `dayu/fins/domain/document_models.py`
- `dayu/fins/domain/file_metadata.py`
- `dayu/fins/domain/processed_snapshot.py`
- `dayu/fins/ground_truth_baseline.py`
- `dayu/fins/pipelines/cn_download_source_upsert.py`
- `dayu/fins/pipelines/cn_pipeline.py`
- `dayu/fins/pipelines/docling_upload_service.py`
- `dayu/fins/pipelines/processed_snapshot_helpers.py`
- `dayu/fins/pipelines/processing_helpers.py`
- `dayu/fins/pipelines/sec_download_persistence.py`
- `dayu/fins/pipelines/sec_download_state.py`
- `dayu/fins/pipelines/sec_pipeline.py`
- `dayu/fins/pipelines/sec_process_workflow.py`
- `dayu/fins/pipelines/sec_safe_meta_access.py`
- `dayu/fins/pipelines/tool_snapshot_export.py`
- `dayu/fins/rejected_6k_rescue.py`
- `dayu/fins/score_docling_ci.py`
- `dayu/fins/score_sec_ci.py`
- `dayu/fins/storage/_fs_blob_core.py`
- `dayu/fins/storage/_fs_maintenance_core.py`
- `dayu/fins/storage/_fs_processed_core.py`
- `dayu/fins/storage/_fs_source_document_core.py`
- `dayu/fins/storage/_fs_storage_infra.py`
- `dayu/fins/storage/_fs_storage_utils.py`
- `dayu/fins/storage/fs_processed_document_repository.py`
- `dayu/fins/storage/local_file_store.py`
- `dayu/fins/storage/repository_protocols.py`

## 完整测试与 helper 清单（29）

- `tests/fins/test_storage_cross_process_recovery.py`
- `tests/fins/test_storage_split_repositories.py`
- `tests/fins/test_storage_spec_gaps.py`
- `tests/fins/test_rebuild_staged_store.py`
- `tests/fins/test_delete_entry_staged_delete.py`
- `tests/fins/test_destructive_inventory_contraction.py`
- `tests/fins/test_batch_admission_classification.py`
- `tests/fins/test_local_file_store.py`
- `tests/fins/test_ground_truth_baseline.py`
- `tests/fins/test_sec_rebuild_workflow.py`
- `tests/fins/test_active_6k_retriage.py`
- `tests/fins/test_sec_download_source_upsert.py`
- `tests/fins/test_sec_pipeline_download.py`
- `tests/fins/test_sec_pipeline_download_stream.py`
- `tests/fins/test_score_docling_ci.py`
- `tests/fins/test_score_sec_ci.py`
- `tests/fins/test_sec_pipeline_helpers.py`
- `tests/fins/test_tool_snapshot_export.py`
- `tests/fins/test_tool_snapshot_export_helpers.py`
- `tests/fins/test_sec_pipeline_rejection_registry.py`
- `tests/fins/test_helper_modules_extra.py`
- `tests/fins/test_cn_download_workflow.py`
- `tests/fins/storage_testkit.py`
- `tests/fins/legacy_repository_adapters.py`
- `tests/fins/test_file_metadata.py`
- `tests/fins/test_processed_snapshot_publication.py`
- `tests/cli/workspace_migrations/test_fins_native_file_history.py`
- `tests/fins/test_sec_safe_meta_access.py`
- `tests/fins/test_cn_pipeline_coverage_extra.py`

## README 清单（3）

- `README.md`
- `dayu/fins/README.md`
- `tests/README.md`

## 纠错差异清单（8）

- `dayu/fins/storage/_fs_blob_core.py`
- `dayu/fins/score_docling_ci.py`
- `tests/fins/test_local_file_store.py`
- `tests/fins/test_score_docling_ci.py`
- `tests/fins/test_score_sec_ci.py`
- `tests/fins/test_processed_snapshot_publication.py`
- `dayu/fins/score_sec_ci.py`
- `dayu/fins/storage/local_file_store.py`

## Open Questions

无阻碍本片代码复审判断的问题。

## Residual Risk

- 静态alias预检不消除恶意TOCTOU。
- S4原生发行/历史读水合/startup、MinIO与S3b parent aggregate、shadow业务闭环仍未完成；本B PASS不代表这些状态已接受。
- B验证了Root与作者冻结full54 raw evidence，自己的执行限于bounded77和本地探针。

## 结论与交付

**PASS（仅独立B代码复审）；open H/M/L = 0/0/0。** C1–C4闭合；新增material finding 0，残余material finding 0。

JSON: `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-corrective-k05w_4_r/review-b-corrective/code-review-20261021-165518.json`。JSON包含完整59/30/README3 scope、before/after身份、逐项闭合证据、raw validation/probe/函数审计产物pin。Root独立最终裁决与精确暂存/本地提交仍由Root完成。
