# Code Review — S3b-M/P independent B

## Scope

- Mode: current changes，冻结的完整 S3b-M/P 增量。
- Repository: `/Users/wsk/workspace/dayu-agent`；branch `codex/fact-promotion-auth`。
- 审核时间: `2026-10-21T15:10:44.647026+08:00`。
- HEAD: `d6f3c00a0fe9cfa4f3672d58177e07382046ff11`（开始与结束相同）；index 开始/结束均为空。
- Base: `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-ikp4jm2d/before-working`；52 个原有 Python 与该工作盘比较，6 个 required absence 按新增处理。原 50 dirty 与 44 untracked 不从 HEAD diff 归入本片。
- Scope: `/Users/wsk/workspace/dayu-agent/docs/reviews/fins-native-file-history-S3b-MP-code-review-scope-v1-20261021.json`，21015 bytes，SHA256 `53323e48ba393e7e5c894eefd7ca13a2cb7f10370146c23f34a2c67928a85ce4`。
- 已读 deepreview、AGENTS、accepted MP plan v3、source freeze、父计划相关条款、作者 manifest 的非 findings 字段、Root fresh validation、before-working 源码。未读 peer 或 Root 旧 code finding/裁决，作者 root_preflight_findings 已跳过。
- 完整 58 Python / 30 production / README3 增量均已审核；逐项清单见下，完整身份见同名 JSON。格式化变更以 AST 与原始 diff 对照，真实入口及失败链继续追踪。
- Parallel review coverage: B 独立完成全部请求范围；未联系 A、未派代码写者、未使用下级 reviewer。
- 按明确写入边界将 deepreview 报告保存在指定 review-b，未写默认 docs/reviews。

## Findings

### B1-未修复-[中]-等价 key 拼写绕过注入 LocalFileStore 的 control 与别名预检

- **入口/函数**: `LocalFileStore.get_object/put_object/delete_object/_resolve_key`；注入真实 store 的 `FsDocumentBlobRepository.store_file` 也可抵达。
- **文件(行号)**: `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/local_file_store.py:216-220`。
- **输入场景**: `AAPL/processed/doc//tool_snapshot_meta.json` 或 `AAPL/processed/doc/./tool_snapshot_meta.json`。实际 blob 路径另以 `ProcessedHandle("AAPL", "doc/.")` 写 `body.json`；注入 store 根的 `body.json` 是 control symlink。
- **实际分支**: `split("/")` 保留冗余段使 `len(parts)!=4`；`Path(*parts)` 先折叠空/dot 段，随后 `resolve()` 跟随末组件 alias，整个路径避开 `_guard_processed_body_path`。
- **预期行为**: owned processed key 在 resolve/效果前按真实规范位置拒绝 control 名字域与静态 alias；冗余 lexical 拼写不能改变 role。
- **实际行为**: 规范 control key 固定 ValueError；双 slash、dot control key 成功 GET，PUT 实际覆盖 control。真实 blob 注入探针中 `doc` 拒绝，`doc/.` 返回成功，control 内容从 `CONTROL` 变为 `BODY`，symlink 保留。
- **直接证据**: `probe_boundaries.py` / `probe-boundaries-results.json`；`probe_injected_store.py` / `probe-injected-store-results.json`。生产调用链 `_fs_blob_core.py:350-376` -> `_fs_storage_infra.py:2272` -> `LocalFileStore._resolve_key:216-220`。
- **影响**: ordinary body PUT 可以改写 processed authoritative control，破坏单一 owner 与静态别名效果前拒绝。其它共用 `_resolve_key` 的 read/delete 同样绕过。
- **建议改法和验证点**: 在 resolve 前拒绝非规范 logical components，或以规范逻辑 components 判 owned role 并检查未 resolve candidate。补 direct FileStore 与实际 injected store 的等价 key/alias 回归，拒绝时 control bytes/inode、body 计数均不变。不要先 resolve 再 lstat。
- **修复风险**: 低至中，需保留 source 角色规则。
- **严重程度**: 中，M。

### B2-未修复-[中]-严格 control 的 INVALID_RECORD 中断两套 scorer 整批评分

- **入口/函数**: 两套 `score_batch -> score_document -> _load_snapshot_meta_required -> get_processed_meta`。
- **文件(行号)**: `/Users/wsk/workspace/dayu-agent/dayu/fins/score_docling_ci.py:822-825`；`/Users/wsk/workspace/dayu-agent/dayu/fins/score_sec_ci.py:934-937`。后续 batch 边界分别在 2583、3140 只捕 ValueError。
- **输入场景**: 文档已有正常 active source 与 processed manifest，但 `tool_snapshot_meta.json` 是非法 JSON，或 files/file_history 键不匹配等 `INVALID_RECORD`。
- **实际分支**: 严格仓储抛 `NativeHistoryError`（OSError 子类）；loader 仅转换真正 FileNotFoundError，现有 batch ValueError handler 接不到。
- **预期行为**: `INVALID_RECORD` 在仓储/reader 处明确失败并传至 scoring 文档边界，由该边界记录 completeness failure、批次判 failed，保留其它文档及报告输出。不得回退 blob/current-key、不得变成 cache miss。
- **实际行为**: 两个真实 score_batch 均直接抛 NativeHistoryError，未返回 BatchScore；CLI 后续 JSON/Markdown 报告写入不可达。
- **直接证据**: `probe-boundaries-results.json` 的四个 `*-invalid-json` / `*-mismatched-map` 结果；before-working loader 最小坏 JSON 探针在 `probe-baseline-loaders-results.json` 中分别产生既有 batch 可识别的 ValueError。原行为的直接源码是 before-working Docling 566-603 与 SEC 832-867。当前 `dayu/fins/README.md:591-592` 明确要求坏 control 计 completeness hard gate。`tests/fins/test_score_docling_ci.py:791-823` 仅验证结构合法的 files/map 加业务 header 反例。
- **错误分类**: `MIGRATION_REQUIRED` 是缺新字段的升级前状态，accepted MP 要求原异常传播并要求 init；本 finding **不要求捕获该错误**。`INVALID_RECORD` 是损坏 JSON/清单，可在最终 scoring 文档边界记录 failure。MP §5 的 SEC `_detect_form_type` 仍须让 schema 错误从 reader 原样传播、零 list_documents fallback；若 discovery 汇总 INVALID_RECORD，也应仅在文档结果边界记失败，不把它转 None 或再猜 form。原对象穿透与计失败门禁可同时成立。
- **影响**: 单一损坏快照阻断整批 CI 评分和逐文档失败明细，改变既有用户可见失败聚合行为。
- **建议改法和验证点**: 对明确来自 snapshot control 的 INVALID_RECORD 在 scoring 文档边界加入 CompletenessFailure，或转换为现有安全前缀 ValueError 并保留 cause；MIGRATION_REQUIRED/非格式 I/O 继续原对象传播。两 scorer 增加非法 JSON、非法 inventory、正常业务 header、真缺文件、MIGRATION_REQUIRED 与健康/损坏多文档用例；保持 SEC form detector 零 fallback。
- **修复风险**: 中，不能广捕所有 OSError，也不能放宽 schema 或 fallback。
- **严重程度**: 中，M。

## 审核覆盖与验证

| 范围 | 完成的检查 |
| --- | --- |
| codec / models / migration | strict JSON/Unicode/finite、missing 与 malformed、null/non-null ref、canonical name、files/map、四布局、EX 与 preflight、原子替换/模式/异常优先级、marker 与重试 |
| storage / infra | source/processed/rejected 严格读取、保留与收缩、owner header、manifest-only reuse、S3 explicit admission、local auto/join、SH/token 终结、committed+staging guard、injected store |
| producers / exporter | SEC/CN/HK/Docling/active-rejected-rescue 的真实结果 ref、skip 保留、typed publication 单次 control、header/manifest has_xbrl 投影、真实 SEC/CN begin->cleanup 路径 |
| readers / consumers | safe meta helper 原错误穿透、match 精确 inventory、reprocess、baseline 在目标删除前验证、两个 scorer 两个 SEC control reader 路由与错误汇总 |
| tests / adapters / README | 全 28 个修改 test/helper 文件的新旧语义、普通 read adapter 与专用 snapshot adapter 边界、反例断言迁移、README3 的实际文档变更 |

Root validation 的冻结摘要和原始 JUnit/coverage artifact 已复核：54 模块、1560 tests、failure/error/skip 均 0；Black/Ruff/Pyright 命令均 exact 58，exit 0；重新从原 coverage JSON 计算 30 production 完整模块语句+分支比率，最低 **80.91537132987911%**。B 没有重跑54，执行了上述三项 bounded owned probes。Root 测试通过不替代这两个新反例。

开始与结束 code81/README3/受保护其它48/HEAD/空index 均一致；before-working 的52已有 Python pin和6 required absences也已独立核对。详见 identity-before.json、identity-after.json、evidence-verification.json。原有44 untracked未读其未知内容，未将其归本片。

探针用显式 env -i 与 scope safe_env，COVERAGE_FILE 改为 review-b 自有路径；未继承环境、未覆写 HOME/CODEX_HOME、未访问真实 home/credential/.env/shell profile，未运行真实 CLI init/reset、provider/DB/Docker/业务网络。写入仅位于 review-b。

### 完整 production 清单（30）

- `dayu/fins/domain/document_models.py`
- `dayu/fins/storage/_fs_storage_utils.py`
- `dayu/fins/storage/_fs_source_document_core.py`
- `dayu/fins/storage/_fs_processed_core.py`
- `dayu/fins/storage/_fs_maintenance_core.py`
- `dayu/fins/storage/_fs_blob_core.py`
- `dayu/fins/storage/_fs_storage_infra.py`
- `dayu/fins/storage/repository_protocols.py`
- `dayu/fins/storage/fs_processed_document_repository.py`
- `dayu/fins/pipelines/sec_download_persistence.py`
- `dayu/fins/pipelines/sec_download_state.py`
- `dayu/fins/pipelines/cn_download_source_upsert.py`
- `dayu/fins/pipelines/docling_upload_service.py`
- `dayu/fins/active_6k_retriage.py`
- `dayu/fins/rejected_6k_rescue.py`
- `dayu/fins/pipelines/tool_snapshot_export.py`
- `dayu/fins/pipelines/processing_helpers.py`
- `dayu/fins/pipelines/processed_snapshot_helpers.py`
- `dayu/fins/pipelines/sec_process_workflow.py`
- `dayu/fins/pipelines/sec_pipeline.py`
- `dayu/fins/pipelines/cn_pipeline.py`
- `dayu/fins/ground_truth_baseline.py`
- `dayu/fins/score_docling_ci.py`
- `dayu/cli/workspace_migrations/runner.py`
- `dayu/fins/domain/file_metadata.py`
- `dayu/fins/domain/processed_snapshot.py`
- `dayu/cli/workspace_migrations/fins_native_file_history.py`
- `dayu/fins/score_sec_ci.py`
- `dayu/fins/pipelines/sec_safe_meta_access.py`
- `dayu/fins/storage/local_file_store.py`

### 完整测试与 helper 清单（28）

- `tests/fins/test_storage_cross_process_recovery.py`
- `tests/fins/test_storage_split_repositories.py`
- `tests/fins/test_storage_spec_gaps.py`
- `tests/fins/test_rebuild_staged_store.py`
- `tests/fins/test_delete_entry_staged_delete.py`
- `tests/fins/test_destructive_inventory_contraction.py`
- `tests/fins/test_batch_admission_classification.py`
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

### README 清单（3）

- `README.md`
- `dayu/fins/README.md`
- `tests/README.md`

## Open Questions

无。两个 finding 的机制与影响均有直接源码和 owned probe 证据。

## Residual Risk

- B 未重新执行完整54，已经核验 Root 对应冻结 raw evidence 并运行必要有界探针。
- 仅审静态 alias；不宣称消除恶意 TOCTOU。
- S4 原生发行、历史读取/水合、startup、MinIO 集成及业务 shadow loop 仍属已明确延期范围，不作为 MP defect。

## 结论与交付

**FAIL；open H/M/L = 0/2/0。** B1、B2 尚待 Root 独立裁决与修复回审；不能标本片 PASS。

JSON: `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-b/code-review-20261021-151044.json`。全部审核 scope、精确 before/after identity、baseline verification、validation evidence 与 probe pins 已存 JSON。
