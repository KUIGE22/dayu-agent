# Code Review — S3b-M/P 独立初审 A

## Findings

结论：**FAIL，open H/M/L = 0/2/0**。完整冻结 scope 已审查。

### A-M1-未修复-[中]-本地文件的大小写别名绕过非空历史引用的关闭读取

- **入口/函数**：`FsDocumentBlobRepository.read_file_bytes -> _FsBlobMixin.read_file_bytes`。
- **文件(行号)**：`dayu/fins/storage/_fs_blob_core.py:205-210`。
- **输入场景**：合法 source/processed metadata 将 a.json 关联非 null canonical ref；同目录已有当前 body；请求 A.JSON，macOS 当前卷将两者解析到同一 inode。
- **实际分支**：file_history.get 或 entry.name == filename 精确匹配失败，未触发 NOT_PUBLISHED，随后 _resolve_handle_child_path 和 path.read_bytes 读取当前内容。
- **预期行为**：同一已登记文件带非空 ref 时，在 S4 接通前固定 NOT_PUBLISHED，不能用不同文件名拼法回退到当前 body。
- **实际行为**：同名 a.json 请求为 NOT_PUBLISHED，大小写变体 A.JSON 返回 CURRENT-BODY；source 与 processed 均复现。
- **直接证据**：dayu/fins/storage/_fs_blob_core.py:205-210 只作精确字符串匹配；213-218 解析并读取实际文件；dayu/fins/storage/_fs_storage_utils.py:103 现有 request normalizer 只 strip，未统一或拒绝大小写别名；probe_casefold.py 与 probe-casefold.stdout.txt：两类请求 same_actual_inode=true；小写 NOT_PUBLISHED，大写返回 CURRENT-BODY。
- **影响**：当前字节可被错误当作受历史引用约束的文件返回，破坏本 slice 明确要求的 fail-closed 边界。此问题无需实现 S4 历史读取即可修复。
- **建议改法和验证点**：按实际文件身份或统一的 canonical/casefold 文件身份先找到已登记项，或在可到达同一文件的非精确拼法上拒绝。应覆盖 source/processed 的大小写与平台等价名称，保留真正未登记 staging 文件的既有行为。
- **修复风险**：中：需要保持未登记 body/staging 读取和 S3 的大小写敏感 key 语义。
- **严重程度**：中（M）。

### A-M2-未修复-[中]-LocalFileStore 以未经路径规范化的 key 形状决定控制文件保护

- **入口/函数**：`LocalFileStore.get_object / put_object / delete_object -> _resolve_key`。
- **文件(行号)**：`dayu/fins/storage/local_file_store.py:216-220`。
- **输入场景**：对同一 processed control 请求 AAPL//processed/doc/tool_snapshot_meta.json 或 AAPL/processed/doc/./tool_snapshot_meta.json；当前 macOS 卷另可用 AAPL/PROCESSED/doc/tool_snapshot_meta.json。
- **实际分支**：split 后段数不等于 4 或 parts[1] 字面大小写不等于 processed，跳过 _guard_processed_body_path；随后 Path/resolve 将请求折叠为真实 control 路径。
- **预期行为**：同一 owned processed control 名字域及其静态等价路径必须在读取、PUT、删除效果前固定拒绝，LocalFileStore 的额外保护不能被 key 的等价拼法绕过。
- **实际行为**：canonical key 三种操作均抛 processed_body_control_or_alias；双 slash、dot segment 与当前卷的家族大小写变体均可读 CONTROL、写成 OVERWRITTEN、或删除 control。
- **直接证据**：dayu/fins/storage/local_file_store.py:216-220 在 Path/resolve 之前用原字符串段数与大小写决定是否调用 guard；dayu/fins/storage/local_file_store.py:63-80 put 在 _resolve_key 后创建临时文件并 replace 实际目标；probe_local_keys.py 与 probe-local-keys.stdout.txt：canonical 拒绝，三类等价 key 的 READ/PUT/DELETE 全部成功。
- **影响**：公开 FileStore API 可读取、覆盖或删除 authoritative processed metadata，绕过本次新增的控制文件所有权保护；双 slash/dot 不依赖恶意 TOCTOU。
- **建议改法和验证点**：在任何 resolve/文件效果前拒绝非 canonical key 的空段/dot/dotdot 等别名，并用与实际平台一致的 owned role 身份应用保护；或对保留的路径表示进行同等检查。测试 canonical/等价 key 的 read/stat/put/delete 及 injected LocalFileStore，仍允许 source 同名普通文件。
- **修复风险**：中：不能扩大到 source 角色或破坏普通合法 FileStore key。
- **严重程度**：中（M）。

## Scope

- Mode：current changes，按指定冻结增量；repository `/Users/wsk/workspace/dayu-agent`。
- Branch：`codex/fact-promotion-auth`；HEAD：`d6f3c00a0fe9cfa4f3672d58177e07382046ff11`。
- 审查时间：`2026-10-21T15:06:49.935931+08:00`，来自本机时钟。
- scope：`/Users/wsk/workspace/dayu-agent/docs/reviews/fins-native-file-history-S3b-MP-code-review-scope-v1-20261021.json`，21015 bytes，SHA256 `53323e48ba393e7e5c894eefd7ca13a2cb7f10370146c23f34a2c67928a85ce4`。
- Base：`/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-ikp4jm2d/before-working`；比较52个既有Python文件的工作盘增量、6个原 required-absence 新文件与 README3；不把原 dirty50 的 HEAD diff 当作本单元增量。
- 独立性：未读 peer review、当前 Root preflight findings；作者 manifest 只校验 hash，未读其中 findings 键。accepted plan 中修订后的合同与历史说明按真源阅读。未委派其他 reviewer。
- 输出：`/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/code-review-20261021-150649.md`；机器可读报告 `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/code-review-20261021-150649.json`。本次明确 write allowlist 覆盖 deepreview 默认 docs/reviews 输出目录。
- 无源码/测试/README/controller/index 修改；只写本 review-a 的报告、diff 和 bounded owned probes。无真实 home/credential/.env/profile/unknown root_supervisor 内容读取，无 production init/reset、provider、DB、Docker 或业务网络。

## 审查覆盖

所有 30 个 production 增量已走读；关键链追踪包括 strict JSON→ref→typed entry、SEC/CN/HK/Docling/active↔rejected 新位置 ref、普通 processed 新增/保留/替换/收缩、snapshot body PUT→单 owner control+manifest、manifest-only reuse、SEC/CN cache gate、baseline/两 scorer control 读路由、local/S3 blob guard 和 init EX→namespace/recovery/marker→逐文件原子升级→失败重试。

| Production path | 覆盖 |
| --- | --- |
| `dayu/fins/domain/document_models.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/_fs_storage_utils.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/_fs_source_document_core.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/_fs_processed_core.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/_fs_maintenance_core.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/_fs_blob_core.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/_fs_storage_infra.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/repository_protocols.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/fs_processed_document_repository.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/sec_download_persistence.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/sec_download_state.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/cn_download_source_upsert.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/docling_upload_service.py` | 完整增量及相关调用链 |
| `dayu/fins/active_6k_retriage.py` | 完整增量及相关调用链 |
| `dayu/fins/rejected_6k_rescue.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/tool_snapshot_export.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/processing_helpers.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/processed_snapshot_helpers.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/sec_process_workflow.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/sec_pipeline.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/cn_pipeline.py` | 完整增量及相关调用链 |
| `dayu/fins/ground_truth_baseline.py` | 完整增量及相关调用链 |
| `dayu/fins/score_docling_ci.py` | 完整增量及相关调用链 |
| `dayu/cli/workspace_migrations/runner.py` | 完整增量及相关调用链 |
| `dayu/fins/domain/file_metadata.py` | 完整增量及相关调用链 |
| `dayu/fins/domain/processed_snapshot.py` | 完整增量及相关调用链 |
| `dayu/cli/workspace_migrations/fins_native_file_history.py` | 完整增量及相关调用链 |
| `dayu/fins/score_sec_ci.py` | 完整增量及相关调用链 |
| `dayu/fins/pipelines/sec_safe_meta_access.py` | 完整增量及相关调用链 |
| `dayu/fins/storage/local_file_store.py` | 完整增量及相关调用链 |

以下 28 个测试/测试 helper 的完整语义增量已检查；格式变化通过原 diff 与格式归一 diff 对照。未用全局 autouse 补字段或修改旧 persisted reader 来掩盖迁移要求。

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

README3 完整增量已核对当前实现、使用方式与延期表述：

- `README.md`
- `dayu/fins/README.md`
- `tests/README.md`

## 身份与验证

开始及结束均通过：HEAD 相同、81 code pins 相同、README3 pins 相同、原 dirty50 中其它48保护内容相同、98份 before-working baseline 原 pin 相同、6份新文件在 baseline 中确实 absent、index 为空。详细 before/after bytes/SHA256 对照逐路径保存在 JSON `path_identity`，审查前后核验分别保存于 `identity-before.json`、`identity-after.json`。

Root fresh 验证报告及其18份 artifact pin 已独立校验；JUnit 原文件解析为1560 tests、0 failures、0 errors、0 skipped。Pyright原日志为0 errors/0 warnings，Black为58文件无需改动，Ruff全部通过；coverage JSON重新计算30个完整 production 模块均>=80%，最低80.91537132987911%。未重复执行完整54模块。

两个 clean-env owned probe 均 exit 0：

- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/probe_casefold.py`：1662 bytes；SHA256 `d614e811910a8bb70cc66bc22ffb32e8d89714384f6680b5a743d8806bfde77f`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/probe-casefold.stdout.txt`：477 bytes；SHA256 `20418e43b6730ee9f0fd1f14af9237c3ac5ef9caa6ca90bebf84795902c226b8`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/probe-casefold.stderr.txt`：0 bytes；SHA256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/probe_local_keys.py`：1276 bytes；SHA256 `56cb05f7a0bd88e7a4453b47cdbd0873f645d51aa3a87e43c74040162996736b`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/probe-local-keys.stdout.txt`：1576 bytes；SHA256 `0541fc9fc3c239b2983d787e43fda7f1241b0d150ad7aeaa0a81f5106b8e7496`。
- `/Users/wsk/workspace/dayu-agent/workspace/tmp/native-history-S3b-MP-Root-full-fo4jdhh6/review-a/probe-local-keys.stderr.txt`：0 bytes；SHA256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。

Probe child 环境由 scope.safe_env 新建，COVERAGE_FILE 改为 review-a/.coverage-a，增加 repo PYTHONPATH；未继承当前环境，未覆盖 HOME/CODEX_HOME。探针只创建各自 owned workspace。

## Open Questions

无。

## Residual Risk

- 未重跑完整 54 模块；独立核验 Root artifact pins、JUnit 1560/0/0/0、exact58 Pyright/Black/Ruff 结果及 30 完整生产模块覆盖率（最低 80.91537132987911%）。
- 审查采用全部增量走读加风险调用链追踪；不等同于全仓所有未改代码逐行重审。
- S4 native 发布/record-policy 认证/历史 reader/processed hydration/startup/MinIO 与业务闭环仍延期；未作为本单元缺陷。
- 静态 alias/普通异常/重试边界已审；不宣称解决恶意 TOCTOU 或不守 fence 的旧进程。

本审查为完整当前冻结增量审查，未将 test green 当成代码通过。两项 material findings 关闭并在新冻结身份上回审前，不能标记 PASS。
