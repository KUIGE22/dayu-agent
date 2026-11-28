# S3b 父级跨片复核 Lane A：R 与 M/P seam

日期：2026-10-21（Asia/Shanghai）

仓库：`/Users/wsk/workspace/dayu-agent`
复核类型：独立只读；未运行测试或产品代码，未读密钥、`.env`、profile、未知 untracked 内容；未运行真实 CLI init/reset/provider/DB/Docker。

## 身份与冻结边界

当前 branch 为 `codex/fact-promotion-auth`，审前/审后 HEAD 均为 `090a01d669ed073d798260a31535d12cb2d484c5`，本次无工作树写入。S3b-R 代码提交 `800689822c917186d44e2ff17a0d0dcfe919623e` 和 S3b-M/P 代码提交 `0354eeb519a2eecc2a47832f000a275390f9b9ea` 都是当前 HEAD 的祖先。R 切片的审查基线/结果为 `419b59ffc66d4e83767f16c9fbd76ea54761a5b1` → `800689822c917186d44e2ff17a0d0dcfe919623e`；M/P 切片为 `d6f3c00a0fe9cfa4f3672d58177e07382046ff11` → `0354eeb519a2eecc2a47832f000a275390f9b9ea`。当前 HEAD 随后有 `090a01d` 文档记录提交。

当前工作树含大量既有 tracked 修改及 untracked 文件；本复核未读其内容。R/M/P seam 中直接检查的 CLI/reset/migration/metadata source 与 test 路径当前均无本地差异。既有父片代码报告记录其自身冻结的文件 pin 与验证结果；本报告只作限定 seam 的现态复核，不声称重放全部历史验证，也不将当前全仓 dirty 状态归属两片。

先读 `AGENTS.md`、accepted plan v3 第9–10节、S3b-R final review、S3b-M/P Root final adjudication、A/B final v2 与 controller。历史裁决分别记 R 和 M/P 为本片 PASS、`0/0/0`，明确 parent S3b 未接受；以下是源码/test层独立交叉核对。

## 结论

就本次限定的父级 seam，未发现 H/M/L 实质问题；open H/M/L = **0/0/0**。源码与测试支持：

- R reset 与 migration 的 schema EX 均先于 `.dayu` resettable 状态预检/删除及 Fins 业务 metadata 读取；EX 失败会在迁移业务文件读取前 fail-fast。
- init reset 安全检查先于 config/assets 删除；安全/fence 错误返回失败，后续复制、迁移及 provider 步骤不会继续。普通 init 不走 reset helper。
- M/P 迁移只为旧 source/rejected entry 加 `native_history: null`，为 processed 保留 `files: list[str]` 并补 `file_history[name]=null`；已有非 null ref 由 strict validator 校验，不覆盖。
- 普通 metadata reader 不做兼容升级。字段缺失明确 `MIGRATION_REQUIRED`；只有显式 workspace migration 调用 `upgrade_file_metadata`。
- 迁移部分失败可重试：先成功的文件保持已迁移且字节可读，marker 未落地；修复后重跑不会覆盖先前内容并能完成 marker。
- 普通模式仍接受 null/未登记 body 的既有普通读取语义；non-null native ref 在 S4 reader 尚未落地时不能被静默当 current GET。M/P final adjudication 也明确 non-null ref 暂为 `NOT_PUBLISHED`，native feature 未启用。

## 源码调用链与证据

### R：init/reset/EX fence

`dayu/cli/commands/init.py:1890-1903,1911-1929,1942-1953,1955-1956`：init 在 reset 确认后获取 workspace init advisory；reset 在该锁内先调用 `_reset_workspace_init_targets`；成功后才复制 config/assets、跑 migration；整个临界区 finally 释放 advisory；provider 交互位于其后。`dayu/cli/commands/init.py:713-738` 显示 reset helper 局部导入并调用 `clear_resettable_dayu_state`，之后才逐项移除 config/assets 目标。

`dayu/cli/fins_state_reset.py:129-155`：先 resolve workspace 并进入 `acquire_workspace_exclusive_fence`，之后才 lstat `.dayu`、检查 recovery roots、完整预检子项和身份，最后才删除普通子项。保留 `fins_history` 与 writer lock 文件；recovery roots 有内容、链接/别名或状态根不安全时拒绝删除。

`dayu/cli/workspace_migrations/runner.py:55-65`：Fins migration 在其它 workspace migration 前调用。插件 `dayu/cli/workspace_migrations/fins_native_file_history.py:218-270` 首条业务路径操作在 `with acquire_workspace_exclusive_fence(base_dir)` 内；先检 recovery roots、marker和 namespace/身份，收集完整 targets 后才 `read_bytes()` 业务 metadata。EX 拿不到时上下文进入失败，不触达业务文件。init 对 `FinsStateResetError` / `WorkspaceFenceError` fail closed 并 return 1；任一 migration I/O/schema 异常原样上传，init 的 finally 释放 advisory，provider 不会运行。

### M/P：迁移、strict schema 与读取入口

`dayu/fins/domain/file_metadata.py:228-291`：strict validator 要求 source/rejected 每 entry 有 `native_history` 且能 decode；processed 要求 `file_history` 并要求其 key 集合精确匹配 `files`。`decode_file_metadata` 只 parse + validate，无旧格式自动升级。

同文件 `:294-329`：唯一补空入口 `upgrade_file_metadata`。source/rejected 只给缺失键补 null；processed 不改 `files`，逐 filename 构造 null map；随后仍调用完整 validator。现存 malformed 或非空引用不会被当作缺字段覆盖。

插件迁移 `dayu/cli/workspace_migrations/fins_native_file_history.py:245-270` 对 source/materials、processed、rejected 目录分别使用对应 location kind，目标排序后逐文件升级，并在全部完成后才创建 marker。`_atomic_write` 使用临时文件 fsync、replace、目录 fsync（`:130-215`）。部分失败时 marker 缺席，后续 init 重跑；`tests/cli/workspace_migrations/test_fins_native_file_history.py:102-123` 明确验证首文件已转后第二文件失败，修正后返回 `0` 完成且 marker 可正常前进。首轮/二轮 idempotency 在 `:48-53`。

`tests/fins/test_file_metadata.py:105-123` 验证普通 decode 对缺字段给 `MIGRATION_REQUIRED`，显式 upgrade 才补 null，第二次 upgrade 不变。processed map/inventory语义见 `tests/fins/test_processed_snapshot_publication.py:84,162-179,465-489`；当前 non-null ref 在 S4 前固定拒绝，null/未登记普通 body 仍走普通 key。

EX 竞争的实测设计证据：`tests/cli/workspace_migrations/test_fins_native_file_history.py:412-444` 用真实子进程持 SH，调用 migration 预期 busy，并 monkeypatch `Path.read_bytes` 禁止 metadata 读取；test 释放子进程后比较原文件并检查 marker 缺席。reset EX 首读竞争 oracle 在 `tests/cli/test_fins_state_reset.py:704-736`，公开 reset 清理顺序和 process-shared 拒绝在 `:589-643`。本次不执行这些测试。

## 复核判断与残余边界

迁移采用逐文件原子写，整个目录级迁移不是 all-or-nothing；故障可留部分文件已补 null，但不写完成 marker，retry idempotent。测试直接覆盖此语义，符合计划定义，不视为缺陷。

EX/advisory 是遵守协议的本地 writer 间协调。计划明确指出升级前旧进程、外部直接写目录的程序不受 advisory fence 约束，部署时须先停止旧 Fins writer；这属于部署边界，不是本片证明的 OS 强制保证。S4 历史记录、精确 VersionId reader、processed 非空水合、native startup 和 MinIO仍是后续义务。本报告不表示这些层完成，也不宣布父级 S3b accepted。
