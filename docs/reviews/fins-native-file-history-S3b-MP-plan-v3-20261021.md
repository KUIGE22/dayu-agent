# S3b-M/P：文件 metadata 格式与 snapshot 单一写入方联合实施合同 v3

状态：Root 提交双独立 plan review 的候选；未授权实现，未接受 S3b，未启用 native history。

## 1. 真源、动机与 gate

- repo `/Users/wsk/workspace/dayu-agent`；branch `codex/fact-promotion-auth`；起点 `800689822c917186d44e2ff17a0d0dcfe919623e`（S3b-R 已接受）。
- 父真源 `docs/reviews/fins-native-file-history-plan-v3.md` §7、§9、§10 S3b；保留 S1/S3a/R 的锁、异常、source/processed/rejected 三类完整范围。
- 本合同与 `docs/reviews/fins-native-file-history-S3b-MP-freeze-v3-20261021.json` 组成一个 review target。freeze 固定源码、测试、指令、已有 dirty 内容和 required absences；旧 M preparation 仅作证据，不是实施授权。
- Root 负责合同与裁决（用户已指定）；单一 code author 采用可用快速 coding model；两个未参与作者工作的 capable 独立 reviewer 分别初审。MiMo/DeepSeek 既有认证/路由失败不重试；替补不减 gate。实现前必须双审、Root open H/M/L 均 `0/0/0`，建立本地 accepted plan commit。
- 真实根因：source 条目转换丢 ref；processed authoritative inventory 是 `list[str]`；当前 exporter 先将 header 作为 blob PUT，再调用普通 update，该 update 合并 header、可能写 dummy financials 或收缩真实 financials。若 M 单独改严格读取，P 尚未切换时旧 exporter 会先产生不合法 header 再失败。因此 M/P 在一个交付单元切换；内部可顺序实现，不单独接受一个会打断现有 pipeline 的中间状态。
- 本单元只交付格式、普通读写保真、显式 init 迁移与 snapshot ownership。native policy/record 的发行、VersionId 读取、跨业务来源准入、量化 wire、真实资金和完整业务闭环不在本单元。
- 用户明确无原始十种 shape 来源；完整递归闭包草案保持 DRAFT，不以本格式工作替代其来源或审查。

## 2. 领域格式：严格读取，明确创建

新增纯模块 `dayu/fins/domain/file_metadata.py`，只依赖 stdlib、现有闭合 `JsonValue`、S1 ref/error/location enum；禁止依赖 storage/CLI/service。公开函数闭合签名：

1. `encode_native_file_reference(reference: NativeFileVersionReference | None) -> JsonValue`。
2. `decode_native_file_reference(value: JsonValue) -> NativeFileVersionReference | None`。
3. `decode_file_metadata(raw: bytes, *, location_kind: NativeFileLocationKind) -> dict[str, JsonValue]`：严格 UTF-8 JSON object，拒重复键（任意深度）、NaN/Infinity、非法 JSON、trailing data，随后验证本节 inventory。
4. `upgrade_file_metadata(raw: bytes, *, location_kind: NativeFileLocationKind) -> tuple[bytes, bool]`：仅 migration 使用的旧→新变换；无变化返回原 bytes 与 False，变化按确定 UTF-8 JSON 序列化；保留其他 JSON 值。
5. `validate_file_metadata(payload: dict[str, JsonValue], *, location_kind: NativeFileLocationKind) -> None`：供已构造的新格式写入前验证。

ref 非 null 时键集合精确为 `repository_id/file_version_id/record_sha256`，值全为字符串，两个 UUID 为非 nil 的 canonical lowercase hyphenated 字符串，digest 为 lowercase 64 hex；不 coercion，不接受 UUID 对象、额外键或部分 ref。encoder 明确转三个字符串，不能用 `asdict(ref)` 留 UUID。

`FileObjectMeta` 与 `SourceFileEntry` 增加 `native_history: NativeFileVersionReference | None = None`。`SourceFileEntry.to_dict/from_dict` 和全部 FileObjectMeta↔entry 转换明确处理 ref；现存 Any 边界不扩散，不增加 Any/object/cast/type-ignore。新函数参数用闭合 JSON 类型；现有宽字典签名只在原入口保留，并立即完成结构收窄。

SOURCE/REJECTED：`files` 必须存在且为 list，所有项必须为 object，所有 entry 必须有非空直系 `name`、非空 `uri` 和显式 `native_history`；文件名必须是已规范化字符串：`name == name.strip()` 且为 Unicode NFC，不含 NUL/ASCII control、slash/backslash，不为 `.` 或 `..`；同一 inventory 的名字必须按 casefold 唯一。原有可选字段及未知业务字段保留，非 dict 项不得过滤。缺 `native_history` 为 `MIGRATION_REQUIRED`；非法 entry/ref 为 `INVALID_RECORD`。不得靠 URI 推测缺失的 name。

PROCESSED：`files` 必须存在且为 list[str]，每个满足同一 canonical name 规则并按 casefold 唯一；保留 control 名的所有 casefold 等价写法，均不得属于 body inventory。`file_history` 必须为 object，键集合与 files 精确相同，每个值为上述 ref 或 null。缺 map 为 `MIGRATION_REQUIRED`；非法 files、不同键集合、非法 ref 为 `INVALID_RECORD`。创建空 inventory 明确写 `files:[], file_history:{}`。不能把 strings 改为 SourceFileEntry 字典。严格读取、migration 和 typed from_dict 只验证已持久名称，不能 trim、NFC 转换、合并或重新命名。新输入的明确创建 builder 可在生成新名称前做规范化，再校验唯一性；不得用此规则改旧 ref 的位置身份。

缺整个 files 或基础文件字段属于损坏数据 `INVALID_RECORD`，不是迁移补空的理由。迁移只补每个 missing native_history/null 与 missing file_history/逐原 filename→null，已有 map 不修补；已存在非 null ref 必须严格验证并逐值保留。结构合法不等于 record/policy/handle 来源认证；后者保留到 S4。

本模块不借用 S1 的 64KiB record 限额给任意业务 metadata 新增不匹配的 cap；本单元不宣称恶意超大 metadata 的资源保证，S4 manifest limits 保持其既定读写同域约束。

## 3. 所有普通持久化路径接入

`file_metadata.py` 还拥有唯一 `PROCESSED_META_FILENAME = "tool_snapshot_meta.json"`；替换 utils 中旧私有常量及其 storage callers，直接 import 真源，不保留 constant re-export。

`_fs_storage_utils` 增加显式 `_read_file_metadata(path: Path, location_kind: NativeFileLocationKind) -> dict[str, JsonValue]`（文件 I/O 后调用 pure codec）。通用 `_read_json_object` 不变，不按 basename 猜测 schema；company、manifest、journal 和财报 body JSON 不受本格式校验。

- source core 的 get/upsert/replace/primary-file/entry 回读、maintenance rejected artifact/清理 inventory、processed core 所有 get/upsert/delete/mark/clear inventory 回读、infra `_get_handle_meta` 全部显式指定 role。infra 只改此 metadata 入口及必要 import，不能把全局 JSON reader 变成格式分发器。
- 新创建请求的明确 typed builder 生成 null；读到旧持久数据缺字段绝不补 null。写入前完整校验将持久化的 files/map，不能写后再报错。
- `_extract_file_payloads/_normalize_file_entries/_file_object_meta_from_dict` 不再过滤 malformed entries 或丢 ref。source 请求显式 entries 也必须新格式；`FileObjectMeta` builder 可由 typed None 明确编码 null。
- processed 普通 create/update 保持原 sections/tables/financials 内容行为：新增/替换 body 的 ref 取本次存储结果（当前普通模式为 null），未替换的项保留旧 ref，移除项同步移除 map；financials=None 的既有显式收缩继续受 inventory delete intent 约束。req.meta 不得覆盖 owner 的 files/map 或伪造 snapshot header；该入口若改变 body 或普通 metadata，移除旧 snapshot 专属 header 字段并设 `reprocess_required=True`，避免旧 snapshot 命中；单独 mark-reprocess 操作保留 header，只修改该标记。
- `NativeHistoryError` 是 OSError。已有清理/遍历中的 broad OSError/ValueError catch 必须在 file metadata 路径显式优先 re-raise NativeHistoryError；禁止把需要迁移/损坏错误当 absent 然后继续删除。不要改与 file metadata 无关的 rejection registry 错误语义。
- 所有 SOURCE/REJECTED typed FileObjectMeta、primary file 与 list_files 返回同一 ref。processed map 的 metadata get 往返保留完整 ref；**processed list_files 的 native ref→历史 FileObjectMeta hydration 暂归 S4 owner**：本单元若遇任一非 null processed ref，必须在任何 stat/GET 前 `NOT_PUBLISHED`，绝不返回 [] 或把 current stat 拼到历史 ref。普通全 null processed inventory 按现有 FileStore 的实际 stat 返回，禁止编造 URI；local 若没有 injected FileStore，使用 `self._ticker_dir_for_read(ticker).parent` 已存在的 read root 构建 LocalFileStore；禁止调用会 `_ensure_ticker_structure` 的 `_build_file_store/_file_store_root_for_ticker`，读前后目录清单必须不变。此项是父 §7 完整 native list_files 义务的显式阶段归属调整，S4 必须补齐，不能据 S3b 宣称 historical-read 已完成。

在 S4 接通之前，`get_source(handle,file_meta)` 收到非 null ref 必须于创建 LocalFileSource/StoreFileSource 前 `NOT_PUBLISHED`。`read_file_bytes` 若对应已有 metadata 的该 filename ref 非 null，同样在 path.read_bytes/FileStore.get_object 前失败；null 项保持 ordinary 行为。尚未登记 metadata/filename 的普通 staging/body API 维持现有语义，本单元不将其声明为历史来源认证。新错误不转换成 cache miss。

SEC `sec_safe_meta_access.safe_get_filing_source_meta` 的 broad OSError catch 必须在前面显式 re-raise NativeHistoryError，保持同一异常对象，普通 staging OSError 的原业务处理保留。真实下载入口因此必须在 downloader 调用前终止该文档；最外层原有失败结果封装可保留，不得把格式错误化为 None 后继续。

生产者逐个保真：

| 入口 | 新写入/保留项规则 |
| --- | --- |
| SEC download persistence + typed rebuild | 新下载取返回 FileObjectMeta.native_history，skip/304 原条目保留原 ref |
| SEC download state rebuild | 不丢 native_history，不根据旧 uri 生成 ref |
| CN/HK 共用 cn_download_source_upsert | 唯一真实 builder 同样取新结果或完整保留旧项 |
| Docling `_persist_assets` | 新 stored result 带入 entry；内容 fingerprint 仍仅按原 name/sha/size/source 算，不加入 ref |
| active 6-K→rejected | 从本次 stored rejected result 取 ref，禁止复制 active ref |
| rejected→active rescue | 从本次 restored active result 取 ref，禁止复制 rejected ref |

## 4. Snapshot header、body 与 manifest 的具体 owner

新增纯模块 `dayu/fins/domain/processed_snapshot.py`。不用一个 29 字段 god bag 或新的 generic metadata request；定义四个 frozen/slots 值对象，表达已有 header 的稳定语义：

- `SnapshotSourceIdentity(ticker:str, document_id:str, source_kind:SourceKind, market:str, source_document_version:str, source_fingerprint:str, form_type:str|None, document_type:str|None)`。
- `SnapshotParserIdentity(mode:Literal['offline','ci'], parser_signature:str, expected_parser_signature:str, generated_at:str)`。
- `SnapshotFinancialFacts(has_financial_statement:bool, has_xbrl:bool, financial_statement_availability:str|None, has_structured_financial_statements:bool, has_financial_statement_sections:bool, has_financial_data:bool)`。
- `SnapshotQueryPlan(search_query_pack_name:str, search_query_pack_version:str, search_queries:tuple[str,...], xbrl_concepts:tuple[str,...], statement_types:tuple[str,...], tools:tuple[str,...])`。
- `SnapshotStoredFile(name:str, metadata:FileObjectMeta)` 是 body PUT 的具体结果；它不能用于任意业务 payload。
- `ProcessedSnapshotPublication(source:SnapshotSourceIdentity, parser:SnapshotParserIdentity, financial:SnapshotFinancialFacts, queries:SnapshotQueryPlan, files:tuple[SnapshotStoredFile,...], manifest_item:ProcessedManifestItem)` 为本次 publication 请求。manifest_item 重用现有显式 DTO；owner 校验 ticker/doc/source_kind/form/source version/has_financials 等重复语义一致，counts 非负且 bool 不作 int。本次 snapshot 不保留旧 structured bodies，manifest section/table counts 明确为 0；唯一映射固定 `manifest_item.has_financials == financial.has_xbrl`，保留当前登记路径的业务语义，不以 has_financial_statement/has_financial_data 代替。publication 与 reuse 都从 metadata.has_xbrl 投影同一规则，不创建 dummy financials。

编码产生原有 29 个平铺 header 字段，snapshot_type 固定 `snapshot_meta`，schema_version/snapshot_schema_version 固定 `tool_snapshot_v1.0.0`；queries count 从 tuple 计算，不接受独立错误计数。现有源 fingerprint/version 允许空字符串，其他身份/签名/pack 必填保持现有规则；字段类型严格，无 bool-as-int。`written_files` 为本次 body 名单，不含 control；tools 与 body 名单一一对应 `tool_snapshot_{tool}.json`，按 offline 7 / CI 9 工具现有顺序，不造第二工具清单。将 exporter 中 `TOOL_SNAPSHOT_SCHEMA_VERSION/TOOL_SNAPSHOT_FILE_PREFIX/TOOL_SNAPSHOT_OFFLINE_TOOLS/TOOL_SNAPSHOT_CI_EXTRA_TOOLS` 与 `build_snapshot_tool_names/build_snapshot_file_names/is_snapshot_file_name` 的真源迁到本纯模块；所有现有直接 import/caller（SEC/CN/helpers/tests）改从该真源导入，不为旧路径保留 wrapper/re-export。control 名直接取 file_metadata.PROCESSED_META_FILENAME，避免 file_metadata→processed_snapshot→document_models→file_metadata 循环。query pack/财务推断规则仍在 exporter，不提升为 domain 规则。公共 pure encoder/validator 返回闭合 JSON，不新增 Any。

`ProcessedDocumentRepositoryProtocol` 和真实 Fs 实现增加两个明确方法：

1. `publish_processed_snapshot(request: ProcessedSnapshotPublication) -> DocumentHandle`。
2. `ensure_processed_snapshot_manifest(ticker: str, document_id: str) -> None`。

真实语义归 `_FsProcessedMixin`，Fs wrapper 维持仓储既有装配职责。publication 先取得 workspace SH，再按现有 batch admission（S3 `EXPLICIT_REQUIRED`，pipeline 复用 same-core per-document batch；local 保持既有 auto/join 规则），验证请求与旧 metadata，然后一次写本地 authoritative `tool_snapshot_meta.json`，包含完整 header+owner inventory/map+manifest 业务字段。它不经 FileStore PUT header，不 HEAD 任何未发布 body，不第二次 register/update，不写 financials.json。provided files 是精确新 body inventory，各值 native_history 来自本次实际 PUT 结果；旧 body inventory 与新 inventory 差异按已有 local 删除/S3 journal delete intent 处理，旧 refs 随移除收缩，未提及的 structured bodies 不冒称仍存在。

新 publication 的 metadata 和 manifest 在既有 batch 中发布/恢复；EX/SH 生命周期不变。local 直接调用 exporter、未建立外层 batch 时，已写 body 不具有 retroactive 事务保证；本单元不能宣称补齐此保证，正式 SEC/CN/HK producer 仍必须经现有 per-document batch。故故障测试要区别 pipeline batch rollback 与 standalone local body residue，不伪造两者相同。

manifest-only reuse：SH+现有 auto/join batch，严格读已合法 snapshot metadata；仅从该 metadata 更新 processed manifest。原 metadata bytes、generated_at、files/map、所有 refs、financials/sections/tables body 完全不写、不删、不 PUT。不存在/不是完整合法 snapshot 不登记；missing metadata 为 FileNotFoundError，schema/ref 错误按前述 NativeHistoryError；不得 catch 后降级普通 update。manifest 写失败照常 rollback/传播。

移除 `processing_helpers.register_processed_snapshot_document` 和其 import/call，不保留兼容 wrapper。SEC 已命中 skip 与 CN/HK 已命中 skip 都改用新 manifest-only 方法；新 export 收集每次 `_write_tool_snapshot_file` 返回的 FileObjectMeta，再调用 publication 一次。export 原返回 dict 的 `written_files` 保持“实际完成的 body + control”语义：仅 publication 成功后追加 control。原 `_build_tool_snapshot_meta` 的 header 构建职责迁入 pure encoder，禁止保留第二份宽字典 header owner。

## 5. Control metadata 的全部读写路由

`tool_snapshot_meta.json` 是 processed repository 的 control metadata，始终不进入 files/map、ordinary blob PUT、ordinary delete target 或 native body journal。

- blob 对 ProcessedHandle 先按现有请求名称规则规范化，再拒绝 control 的全部 casefold 等价名（包括 S3，统一保留该名字域），稳定 ValueError 常量，不含用户 payload，在任何 body RPC、intent 或 put 前失败；SourceHandle 同名普通文件不受此 role rule 影响。
- local guard 不能只查字面名称：public store/read/delete 在现有 workspace SH 内、任何 auto-batch/路径解析/FileStore 构造前，对未 resolve 的直系 entry 做 lstat；processed body 最末组件是 symlink（含 dangling）或 regular file nlink>1 一律拒绝。再比较既有 candidate 与真实 control 的 dev/ino，同一文件也拒绝。目录 entry 可按原 cleanup 规则删除，但不得为 symlink 目录。存在 active explicit batch 时，guard 必须先检查该 token.target_ticker_dir 对应 committed processed/{document_id}/{name} 原始未 resolve entry，再检查实际 staging entry；不得仅查 active read view。list/cleanup 必须在任何 body 读取/删除前完成 committed 和 staging 两个视图下该 document 全部直系 entries 的预检（原始 alias 即使在 staging 被替换也拒绝，需先显式修复源状态）。实际 helper 内再查实际 staging entry；不能以复制后变成普通文件的 lstat/nlink/inode 作为原状态无 alias 的证明。此范围防静态别名，不宣称消除恶意 TOCTOU。
- injected 真实 LocalFileStore 也可能有不同 root，因此 `local_file_store.py` 的 `_resolve_key` 在 resolve 前对形如 `{ticker}/processed/{doc}/{name}` 的 owned processed key 做同一 canonical/casefold control 保留与末组件 symlink/nlink>1 检查；此处不加新公共 callback/参数或业务 schema reader。source key 不套 processed role。FileStore 自定义实现仍须履行 key→object 协议，无法防御恶意注入实现。
- list_entries 无论 local/S3 都过滤 control 的 casefold 域；local 对任何其它 processed symlink/hardlink entry 显式 ValueError 拒绝整个列表，不过滤后假装完全匹配。cleanup 同样优先完成整份 entries 的 alias 验证再删除第一项。inventory validator 按 canonical/casefold 名称拒绝保留域。
- `safe_read_snapshot_meta` 参数改为 ProcessedDocumentRepositoryProtocol，调用 get_processed_meta；只对真正 FileNotFoundError 返回 None，migration/invalid schema 错误传播。保留现有 Any 返回边界不再扩散；新参数/方法不引入 Any。
- `match_snapshot_files` 显式接收 processed 与 blob 两仓储：先拿合法 metadata，检查 mode/header 和精确 body files inventory，物理 entries 与 inventory/当前 mode 相同且无目录。control 不列入物理 body 比较；missing 返回 False；invalid schema 不吞。`reprocess_required` 不能命中 skip。
- cleanup 保留 control；只清理 body entries，不能通过传入 allowed_files 的遗漏将 control 删除。删除仍沿原显式 batch/锁与收缩规则。
- SEC/CN pipeline wrappers 的 match/read/cleanup 参数同步变更，避免底层知道 host。不要修改无关 provider/scheduler。
- `ground_truth_baseline`：在任何目标 baseline 删除/创建前从 processed repo 获取并验证源 header；required body 验证和复制走 blob；control 在 baseline 输出目录从该 authoritative metadata 序列化写出（此输出非 Fins body）。不经 blob read control，也不把它当 input body required entry。
- `score_docling_ci._load_snapshot_meta_required` 通过 processed repo 获取；`score_document` 增加明确 processed_repository 参数；score_batch 保留 discovery 所用 repo 并传递；两个直接测试调用同步。其余 tool snapshot body 仍走 blob。
- `score_sec_ci` 有自己的两个真实 control reader，不能因其未调用 Docling scorer 而漏掉：`_load_snapshot_meta_required` 与 `_detect_form_type` 均新增明确 processed_repository 参数，经 get_processed_meta 获取；score_document/score_batch 与 discovery 的参数链显式传同一 processed repo。`score_batch` 创建该 repo 后传给 discovery 和 scorer；discovery 不再另建同种 repo。`_detect_form_type` 真正缺 metadata 时可以保留既有 list_documents body 的 form_type 检测；migration/invalid schema 错误必须传播，不能 fallback。CLI main 不需要新参数，直接 helper 测试同步新注入。
- 全树搜索 control filename + blob store/read/delete 调用，逐个核对 source/processed role，归档未修改理由。不得遗漏合法 reader 后靠 blob compatibility fallback 保旧行为。

## 6. init 一次迁移：精确范围与失败语义

新 `dayu/cli/workspace_migrations/fins_native_file_history.py`，公开 `migrate_fins_native_file_history(base_dir: Path) -> int`，返回变更业务 metadata 文件数（不含 marker）。runner 在 apply 函数中按固定调度注册，仅当迁移执行才 import Fins 路径；有明确 CLI cold-import 原因，模块级不得提前 import Fins。本插件失败原样向 init 传播，不扩大 EX 到其他迁移，不实例化 repository/factory/recovery/WriterLease/SH/provider。

顺序固定：

1. 取得同 workspace 非阻塞 EX fence，之后才读业务 metadata、marker/recovery。EX 失败允许既有稳定锁文件首次建立，业务文件零读取/修改。
2. 三 recovery roots `.dayu/repo_batches`, `.dayu/repo_backups`, `.dayu/remote_ops` 必须 absent 或 empty real directory。非空、symlink、非目录一律拒绝，绝不先 recovery 再假设干净。
3. 全部 owned namespace 先 lstat 预检：base/.dayu/fins_history/portfolio、ticker、filings/materials/processed、filings/.rejections、每个 document、精确 metadata 文件不得是 symlink/dangling；metadata 为 regular file且 nlink==1，拒 alias/casefold 碰撞到同一 dev/ino 的 owned角色路径。遇 owned路径非目录不得跳过。只枚举直系布局，**不 rglob body、company、manifest 或用户目录**；忽略根目录其他非 owned 文件。document dir 缺 metadata 可跳过 orphan body，不生成 inventory。
4. 精确目标只有 `portfolio/{ticker}/filings/{doc}/meta.json`、`materials/{doc}/meta.json`、`filings/.rejections/{doc}/meta.json`、`processed/{doc}/tool_snapshot_meta.json`。format.json 自身也先 lstat，symlink/dangling、非 regular、nlink>1 或 inode 别名一律在业务写前拒绝。先检查 format marker 若存在必须 exact object `{"schema":"dayu.fins.native-history-format","version":1}`，整数精确拒 bool/未知键/未知版本/损坏，不覆盖；已存在 v1 marker 不跳过 metadata 扫描。
5. 按稳定路径顺序逐文件 upgrade/validate。source/rejected 每个 missing ref 补 null；processed missing map 按原 files 填 null；不添加 files、不改其他 JSON 值、不合成版本/record、不 GET/HEAD/copy，不改 source hash、EvidenceLocator/PG。
6. 每个变化文件同目录唯一 owned temp，flush/fsync→replace→dir fsync；不动无变化文件。原文件现有 mode bits 在 replace 前明确保留，不以 temp 的默认0600改变原文件可读性；marker 新建使用私有权限。只清理自己的 temp。异常/取消/close 优先级沿已接受 fence 规则，原控制流对象传播，避免原始 JSON/payload 进入异常字符串。
7. 全部 metadata 完成后才用同样原子写+fsync 建立 format marker。marker 已合法则不重写。空新库可建 marker，返回 0，runner 不报虚假的业务改写数量。

这不是全 workspace rollback 事务：namespace/marker/recovery/EX 预检失败时目标零写；后续某文件损坏/I/O 失败可留下前面已转换文件，当前坏文件不替换，不新发布 marker，下一次 init 接受新旧混合并继续，只改剩余缺项。已有 marker 的场景失败不销毁 marker；不许把 marker 当全库已迁移证明。复制/迁移业务必须在停机 init 下执行，无法防御不遵守 fence 的旧进程或恶意路径置换，残余同 S3a/R。

## 7. 实施步骤、精确写入名单与 stop

先按 freeze 的 exact path allowlist：

1. pure codec/models + 全 source/rejected builders +严格普通读取与 SEC 错误传播；
2. processed inventory/map、typed snapshot publication/reuse 与所有 producer/reader 同步切换；
3. init plugin/runner 和 migration tests；
4. fixed fixtures 与 owned tests，完整验证后再 Root 更新相关 README。

具体 allowlist 在 freeze `implementation_allowlist`：仅列出的 production/tests/new模块允许作者修改，README/控制状态/索引由 Root 独占。如发现必要文件未列、existing dirty source 需要改、native policy hydration 假设不成立、测试要真实凭据或外部服务、文件 identity 漂移，停止并报告具体缺口，禁止自行新增 generic seam/fallback 或把未来 S4 提前实现。不能删减完整三类 schema 范围来消除测试失败。

`tests/fins/legacy_repository_adapters.py` 既有 generic Any/getattr/cast 机制不得扩展给新方法。普通 read adapter 的两个新增 producer 方法明确 NotImplementedError；snapshot adapter 以显式 `LegacySnapshotRepositoryProtocol`（新增这两个明确方法，不扩 LegacyRead 协议）类型持有专用 snapshot fake，并实现 publication/reuse 转发，只有此 adapter 用于 export。它在测试中实际把 old fake拆分到新仓储语义，不增加生产兼容层。唯一 legacy snapshot 调用方 `test_tool_snapshot_export.py` 的 fake 实现新 owner 语义；普通 service fake 不机械扩方法。涉及 fixture/fake 更新需在 freeze 精列所有文件；不做自动补 null 的全局 fixture、autouse upgrader 或兼容持久 reader。preexisting dirty tests/writer/S3 source 只读，必要增量先由 Root 分离，不任意 stage。

## 8. 验证、审查与接受信号

只在 owned temp/fake/已有 loopback 运行，无 production workspace init/reset、无 Docker/DB/provider/网络业务。使用 repo .venv、干净显式环境：PATH 包含 .venv 与已验证 node；LC_ALL=C，PYTHONUTF8=1，PYTHONDONTWRITEBYTECODE=1，DEVELOPER_DIR 固定；DAYU_PLATFORM_PROFILE=development；ENABLED/USE_IN_MEMORY/DSN/auth/proxy/provider 缺席。不读真实 home；CLI R 已有 Path.home owned fixture 保留；任何会触真实配置的新增测试先隔离。

必须测试：

- 三类 null/non-null ref encode/decode/保留、UUID canonical、partial/extra ref拒绝、missing vs malformed区分、JSON duplicate/nonfinite/UTF8/trailing、invalid entries不可过滤、canonical whitespace/NFC/casefold 碰撞不可静默改名；所有实际 producer 正确取新位置 ref，内容 fingerprint不受 ref影响。
- processed files/map exact set，新增/保留/删除/替换，ordinary financials 收缩、native错误不能吞；普通 processed list_files 全null返回实际结果，非null在 stat/GET前固定失败。
- snapshot offline/CI 全29 header+业务manifest完整，7/9 body且control不入map；owner单次控制文件写、无blob控制PUT/GET/delete intent、无dummy financials；has_financials固定等于has_xbrl，覆盖 extracted无XBRL/有XBRL/标记有但无有效rows或periods/无能力四种输入，publication与reuse投影一致；source fingerprint/actual vs expected parser/财务能力/查询包完整保留。
- SEC与CN/HK缓存复用后 metadata bytes、refs、真实financials不变，manifest缺失可修复，invalid/missing map不能误skip；普通body更新不会命中旧header。pipeline batch成功、取消、body失败、header/manifest失败的rollback与原异常；local standalone残留的真实边界单列。
- ground truth/score控制读改路由后行为、body缺失/非法header错误；control 大小写别名、symlink/dangling/hardlink alias 的 read/store/delete/list/cleanup（含 injected LocalFileStore）均固定拒绝且控制 bytes/inode不变、拒绝时零 body GET/PUT/DELETE 与 intent（S3 inventory 的 LIST 不等同 body RPC），所有预检在第一次删除前；Source同名普通文件保留语义；全树控制路径审计。
- migration四布局、null-only、原files顺序/其他JSON值保持、已有nonnull保留、empty/fresh、第二次byte-identical、unknown marker/坏metadata/坏ref、symlink/dangling/hardlink/alias/casefold、三pendingrecovery拒绝、orphanbody、后文件失败部分已迁移后重试、write/fsync/replace/close失败；真实子进程持SH时EX失败且业务metadata零读写，EX必须先于首次metadata读取，实际provider RPC计数0。
- SEC safe helper 两种 NativeHistoryError 原对象穿透与真实入口零downloader；runner真实调度与打印数；R三模块回归、CLI cold import不加载Fins；不mock掉原来真实CLI迁移/配置行为。

Root 验证完整lane至少 S3a 已接受的37个 Fins 模块 + freeze 精列新增/direct模块 + CLI migration/runner/R3。非 pure lane 不用 --noconftest 欺骗收集；exact所有修改production/test/helper文件 pyright0、对应 Black/Ruff、docstring参数/Returns/Raises与annotations检查；**每个修改production完整模块 branch-combined coverage>=80%**，包括 infra/exporter/SEC/CN/score大模块，不切子函数、不加exclusions、不以stub/happy-path覆盖替代失败证据。扩展测试只因明确剩余覆盖/行为风险，既有dirty不随便改。

作者交付 full manifest（exactmodified paths/hashes、命令、executed vs collection、JUnit、coverage JSON）、freeze；Root fresh required lane与type/coverage自己核验，再双独立 code review，所有accepted findings修复回审 H/M/L=0/0/0 后提交 exact owned index projection。README只有实际green实现；原50 tracked/44 untracked baseline及其他本单元外 artifacts保持不入commit。S3b-M/P接受仍不得宣称S4历史body读取、父aggregate审查或shadow业务闭环已完成。

## 9. 残余与下一责任

- S4：真实policy/record/handlebinding、native processed FileObjectMeta hydration、发布/恢复/native body reader，目标在 native启用前完成父§7所有义务。
- S3b parent aggregate：R+M/P accepted后单独汇总review，未执行不得标parentaccepted。
- 旧进程不守fence、恶意TOCTOU、超大metadata资源隔离、非Finsruntime全局停机归原部署/运维边界，不因unit测试宣称解决。
- 业务研究→提案→模拟账本→收益风险成本、source ownership与十种shape草案保留各自pending状态。


## 10. v1 独立初审裁决与 v2 修复范围

- A1（高）accepted：Root owned macOS probe 实证大小写名同 inode、body symlink resolve 到 control、hardlink同 inode。修复为 canonical保留域 + repo实际目标 guard + injected LocalFileStore 保护 + list/cleanup整体预检；验证不依赖恶意竞态。
- A2（中）accepted：`a.json` 与 ` a.json ` 在现有 strip/index 中合一；增加持久 canonical name、NFC、casefold唯一性，不迁移改名。
- B1（中）accepted：SEC safe filing helper 吞 NativeHistoryError(OSError)，补 exact scope 与原对象穿透/零downloader。
- B2（中）accepted：has_financials 唯一等式固定为 has_xbrl；不会引入“所有财务数据”语义变化。
- Root R1（中）accepted：SEC scorer 自有两个 blob control reader 未列；新增其完整metadata参数链与测试。静态AST证据已存 owned baseline。
- Root R2（中）accepted：旧 `_build_file_store` 会 ensure ticker families，不能用于纯 getter 的“无写”声明；明确只在既有 read root构造 LocalFileStore，测试目录不变。
- 两个 review open question 收敛：工具/格式真源迁到纯领域模块且无反向依赖；marker自身明确纳入 alias/symlink/hardlink预检。额外明确非null body在S4前 fail-closed、已有文件 mode保留。
- v1 两 reviewer fail（A 1/1/0，B 0/2/0）保留历史，不当作 v2 pass；v2 实现仍未授权，必须原两 reviewer 修复回审与 Root 最终 `0/0/0`。


## 11. v2 回审与 v3 定点修订

v2 B corrective PASS 0/0/0；A关闭五项，但A1-C1剩余中风险：真实SEC/CN先begin_batch再cleanup，copytree默认symlinks=False会消除symlink/hardlink证据，随后active read view只见staging普通文件。Root owned copytree probe复现此事实，接受finding。v3在§5明确active batch必须先检查token.target_ticker_dir原始entry，再查staging；list/cleanup在两个视图整体预检，不能只验复制结果。

新增强制oracle：local显式begin_batch→read/store/delete/list/cleanup全部覆盖原始control symlink/hardlink；真实SEC/CN begin→cleanup顺序覆盖；固定拒绝、controlbytes/inode不变、无bodyRPC/intent，token正常rollback/终结。现有auto-batch用例不替代显式batch证明。改动仅合同与freeze，source98/dirty50/六项requiredabsence不变。v2历史结果保留，v3必须原A/B定点回审与Root 0/0/0。
