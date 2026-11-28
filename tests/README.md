# 测试手册

本文档只说明测试分层、运行方式和维护规则。具体业务背景与代码架构请看各包 README。

## 1. 目录分层

当前测试按五组组织：

- `tests/application/`
  - 当前目录名保留，但内容实际覆盖 `Service` 与 `Host` 的稳定边界
  - 重点覆盖 `ExecutionContract`、contract preparation、Host Session、Host run、HostExecutor、scene preparation
- `tests/engine/`
  - Engine、prompt 资产、写作流水线、多轮记忆测试
  - 重点覆盖 `AsyncAgent`、Runner、ToolRegistry、PromptComposer、write pipeline
  - `tests/engine/test_log.py` 负责守住全局日志双流路由边界：`ERROR` 以下只写 stdout，`ERROR` 及以上只写 stderr，不能再把同一条失败日志同时打到两个流里造成 CLI 重复显示
  - `tests/engine/test_prompt_assets.py` 与 `tests/engine/test_prompt_composer.py` 共同守住 scene manifest 的当前默认模型边界：推理/交互类 scene 默认应对齐 `mimo-v2.5-pro-thinking`，写作类 scene 默认应对齐 `deepseek-v4-pro`；若测试仍断言旧默认，会把真实 prompt 配置漂移误报成回归
  - `tests/engine/test_write_pipeline.py` 还要守住 `scene_executor.py` 的共享重试边界：write/overview/infer/decision/fix/regenerate/raw prompt、confirm 和 repair 都必须复用同一套 LLM 执行失败重试语义；取消不得重试，解析失败只在 confirm/repair 这类声明了解析契约的路径重试，且最终错误消息必须保留各 scene 自身语义
  - `tests/engine/test_context_budget.py` 负责守住 `dayu.engine.context_budget` 的真源边界，包括 `ContextBudgetState`、工具结果预测性预算裁剪和相关 warning 语义
  - `tests/engine/test_web_tools.py` 负责守住 web search provider 回退、web tools 的请求头、内容编码、自刷新壳页跟随、challenge 检测、storage state 解析与浏览器回退边界
  - `tests/engine/test_web_playwright_backend.py` 负责守住 `dayu.engine.tools.web_playwright_backend` 的真源边界，包括浏览器单例、子进程 worker、资源路由与关闭/终止收口
- `tests/fins/`
  - Fins direct operation、窄仓储、processor、tool service 测试
  - `tests/integration/fins/test_fins_tools_ground_truth.py` 依赖仓库内 `workspace/` 的真实 source 文档样本与 `tests/fixtures/fins/ground_truth/` 基线；当 CI 或干净环境里缺少这批本地样本时，应显式 `skip`，不能把“样本未准备”误报成产品回归
  - `tests/fins/test_sec_pipeline_helpers.py` 与 `tests/fins/test_sec_rebuild_workflow.py` 共同守住 source fiscal 真源边界：download/source 层禁止从 `report_date`/`filing_date` 硬猜 fiscal 字段，尤其是 6-K / 6-K/A 不得猜 `fiscal_year/fiscal_period`，rebuild 在新推断为空时也不得继续沿用 previous_meta 中的旧猜测值
  - `tests/fins/test_cninfo_downloader.py` 负责守住巨潮 discovery 的网络隔离与候选去重边界：测试必须通过 `httpx.MockTransport` 注入全市场 `szse_stock.json` 与 `hisAnnouncement/query` fixture，不访问真实巨潮；公司解析 fixture 必须覆盖深市、沪市与全文搜索噪声不影响精确 ticker 解析；候选 fixture 必须覆盖 `secCode` 与 `adjunctType=PDF` 过滤，并守住摘要、英文版/`（英文）`/英文简版、港股公告、关于财报正本的公告类材料不会进入正本候选；报告去重键必须是 `(fiscal_year, fiscal_period)`，同一年同 period 才按更正版优先、披露日期最新选择，不能把不同 fiscal_year 的年报互相吞掉
  - `tests/fins/test_hkexnews_downloader.py` 负责守住披露易 discovery 的网络隔离与 HK 解析边界：测试必须通过 `httpx.MockTransport` 注入 fixture，不访问真实披露易；`0700/00700/700.HK` 要收敛到 5 位 `STOCK_CODE`，英文入口或英文标题候选不得进入 active，Q1/Q2/Q3/Q4 空结果不得抛异常
  - `tests/fins/test_cn_download_workflow.py` 负责守住 CN/HK 下载 workflow 的仓储顺序与恢复语义：fake downloader 不写 workspace，PDF / Docling JSON 必须经 blob 仓储写入，source meta 必须经 source 仓储 create/update 提交；fast skip、PDF SHA skip、staged PDF/Docling 恢复、按财期区分的默认下载窗口、`download --rebuild` 本地重建、overwrite ticker 级清理，以及 PDF 下载 gate 不覆盖 Docling 转换，都要用文件系统仓储 fixture 验证
  - `tests/fins/test_cn_download_runtime.py` 负责守住 `DefaultFinsRuntime -> CnPipeline -> CN download workflow` 的 direct operation 装配边界：必须注入 fake discovery 与 fake Docling，不能让 runtime 级单测访问真实巨潮接口
  - `tests/fins/test_cn_pipeline.py` 负责守住 `CnPipeline` 的 CN/HK download wrapper 装配边界：CN/HK workflow 测试必须注入 fake discovery 与 fake Docling，默认 HK client 类型只做无网络装配断言，不能在 pipeline 单测里访问真实披露易
  - `tests/fins/test_fins_tools_service.py` 与 `tests/fins/test_fins_tools_service_helpers_coverage.py` 共同守住消费侧 fiscal 边界：`list_documents()` 不得再仅凭 `report_date` 为 10-Q 回填季度，也不得为其他 source 文档回填空的 `fiscal_year`；当前只允许保留表单内生且不依赖日期猜测的低风险回退（如 `10-K/20-F -> FY`）
  - `tests/fins/test_fins_runtime_tool_service.py` 还要守住 `FinsToolService` 的构造期实例不变量：runtime 返回的真实 service 必须在 `__init__` 中声明实例级缓存（如 `_meta_cache`），不能把属性存在性延后到读路径里的 `hasattr` 懒初始化
  - `tests/fins/test_virtual_section_table_assignment.py` 负责守住 `_VirtualSectionProcessorMixin` 的稳定边界：虚拟章节表格映射要保持同源重分配，未启用虚拟章节时 `list_sections/read_section/list_tables/get_section_title/search` 也必须原样透传到底层 processor，而不是靠 `type: ignore[misc]` 放任下一跳协议漂移
  - 其中 `tests/fins/test_storage_batch_recovery.py` 负责守住 storage batch 真源边界：隐藏工作目录统一位于 `workspace/.dayu/`，并且 orphan staging / backup 必须由 storage recovery 自动收口，不能把清理逻辑散落到上层入口；batch 锁必须按 ticker 粒度保持跨进程互斥，同一 ticker 不能双写，不同 ticker 仍可并发，recovery 看到活跃锁时只能跳过；这套文件锁语义在 POSIX 必须继续走 `fcntl.flock()`，在 Windows 必须改用 `msvcrt.locking()`，不能再退化成无锁，而且 blocking recovery 锁在 Windows 上也必须保持“持续等待直到拿到锁”的语义，不能偷换成有限次重试；一旦 ticker 锁已经释放，即使原 owner 进程仍然存活，也必须允许 recovery 清理遗留 token，缺少 journal 且无法判定 ticker 的 token 目录同样必须保守跳过，不能误删 live staging；如果 recovery 在枚举 token 后目录被 owner 正常删除，也必须把它视为已消失 token 并跳过，不能因 `FileNotFoundError` 中断整批恢复；rollback 即使 journal 写失败也必须继续清理并释放锁，不能把同 ticker 后续 batch 永久卡死
  - 其中 `tests/fins/test_llm_ci_scripts.py` 负责守住 `utils/llm_ci_process.py`、`utils/llm_ci_score.py` 与 `utils/llm_docling_ci_score.py` 的最小增量调度、同一 ticker 子批次串行化、failed filings 识别、SEC form 归一化、CN/HK Docling source/report kind 组合、summary/overall_summary 聚合与输入解析边界，避免 CI 优化辅助脚本在执行层漂移
  - 其中 `tests/fins/test_score_docling_ci.py` 负责守住 CN/HK Docling scorer 的最小闭环：样本发现必须通过 source/processed 仓储对齐 active filing/material，snapshot 读取必须通过 blob 仓储，坏 `tool_snapshot_meta.json` 进入 completeness hard gate，正文表格占位符必须能解引用到现有 `list_tables/get_table`，annual profile 必须识别中文与繁中文财报标题同义词及三大表表述，financial profile 不能仅凭财报行项目判定三大表存在，并且 JSON/MD 报告保持可供后续 CI runner 复用的结构
  - 其中 `tests/fins/test_financial_enhancer_coverage.py` 与 `tests/fins/test_fins_enhanced_processors.py` 共同守住 fins 表格金融语义增强边界：`FinsDoclingProcessor` 可以从 Docling 表体同源证据推断三大报表语义 caption，但 CN/HK 财报语义必须留在 fins 层，不能下沉到 engine `DoclingProcessor`
  - 其中 `tests/fins/test_sec_6k_primary_document_repair.py` 与 `tests/fins/test_sec_pipeline_download.py` 共同守住 6-K active source 主文件 reconcile 边界：下载/历史修正都必须以当前 `BsSixKFormProcessor` 对同 filing HTML 候选的核心报表可提取性为真源，把最能稳定提取 `income + balance_sheet` 的文件写回 `primary_document`，不能退回 cover-only 保护或 filename 启发式主导
  - 其中 `tests/fins/test_tool_snapshot_export.py` 负责守住 legacy snapshot 导出入口与当前窄仓储契约的一致性，尤其是快照导出完成后必须能同步回写 processed manifest，避免“文件已落盘但文档不可发现”的测试漂移
- `tests/integration/`
  - 端到端集成测试
- `tests/application/test_host_store_v3_schema.py` 使用合成 SQLite 文件核对两种旧库目录、v3 事务回滚和独立只读连接。覆盖三态物理约束、原 escrow FK 与单向转移，核验早期暂存 V3 仍以原字节拒绝，以及 escrow 摘要和恢复租约的成组约束。
- `tests/application/test_host_store_v3_schema_fence.py` 使用合成目录和独立 POSIX 进程验证代际锁的首次创建、共享与独占竞争、inode 漂移、进程终止后重新获取、FD 复用及 close-on-exec。
- `tests/application/test_host_store_legacy_content.py` 用三条独立 SQLite 连接验证源、只读快照和实际备份的内容根，以固定向量校验二进制帧，并覆盖存储类、非规范 UTF-8、非有限 REAL 和中间目录的拒绝路径。
- `tests/application/test_host_store_legacy_preflight.py` 通过原 writer 生成五表参考行，并用合成坏行覆盖时间、枚举、交付 JSON、恢复快照、租约、旧取消谱系和父链。拒绝前后核对源连接写入计数。
- `tests/application/test_host_store_legacy_normalization.py` 覆盖补列前后内容证明、SQLite 在线备份独立读回、第二条 DDL 失败回滚和提交前子进程退出的读回。
- `tests/application/test_host_store_legacy_normalization_receipt.py` 和 `tests/application/test_host_store_legacy_backup.py` 覆盖补列回执先于 SQLite 提交持久化、真实子进程退出后的精确读回、备份清单丢失时停止、A/B/C 快照一致、暂存清理和清单变更拒绝。
- `tests/application/test_host_store_legacy_rebuild.py` 对照两种旧库升级、新建目录和原五表逐列值及存储类，验证普通行默认可见、首次换表前拒绝复制及可见性种子漂移、交换后故障回滚，以及实际提交前后子进程退出的独立读回。
- `tests/application/test_host_store_v3_first_admin_preimage.py` 用独立 CBOR 字节验证首个 ADMIN 请求、结果、原五表的前后根与两条 PREPARE 预报。在真实合成 WAL 库上验证私有协调器的原 init 锁和独占代际锁、SQLite 附件及 PREPARED 目标校验、整笔提交、CAS 或 COMMIT 拒绝后的独立重开，以及已知提交的只读恢复。首办和首段 PREPARE 物理入口另覆盖保存点前的精确容量检查、十九列 CAS 和实际进程中断。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_first_admin_preimage.py`。
- `tests/application/test_host_store_v3_admin_transforms.py` 从合成旧库覆盖原首办及两个真实 pending JSON 转换，用独立 SQLite 连接回读原 A0、业务根和 0→1→3 位图。原生故障覆盖 DML 撤销、COMMIT 被拒、已提交但结算未知、换连接续接及精确重放。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_admin_transforms.py`。
- `tests/application/test_host_store_v3_legacy_admission.py` 用真实 SQLite 验证旧入口拒绝 v3、拒绝仍持有的旧写句柄，并读取尚未 checkpoint 的 WAL 版本。共享启动和工作区 init 的入口测试核对拒绝发生在旧 Host 构造、恢复或配置改写前。
- `tests/application/test_host_store_v3_maintenance_scope.py` 用冻结向量验证槽位帧和 889 字节维护标记，以真实 POSIX 目录覆盖多字节限额、别名和权限拒绝、跨槽位标记及父目录替换。
- `tests/application/test_host_store_v3_clear_stage_codec.py` 用 15 个独立向量校验会话清理 StageBody、前后业务根、实际 A0 序列化与物理列，并覆盖归档历史输入、到期租约、完成阶段和不规范 CBOR 拒绝。隔离 Python 进程独立复算 fixture 字节。运行 `python -m pytest tests/application/test_host_store_v3_clear_stage_codec.py`。
- `tests/application/test_host_cancel_serialization.py` 用生产序列化器逐字重建 28 键快照和三份 31 项容量夹具，覆盖成员及终态位图、65,536/65,537 字节边界和内嵌快照错配。安装项目 `test` extra 后运行 `python -m pytest tests/application/test_host_cancel_serialization.py`，固定合成签名由锁定 PyNaCl 实际验证。
- `tests/application/test_host_store_v3_receipt_archive.py` 用独立 JSON/CBOR 向量核对操作回执的 103 个 Body 键、wrapper 与三类索引，并在临时 SQLite 文件验证原 V3 DDL 的 106 列正向投影和原读回。扩容回执的投影保留原 BLOB 并独立复算 wrapper 大小。归档段测试逐字核验四种数组根、索引顺序、完整 SEALED 投影及同段和跨段的 BEGIN 来源，覆盖实际候选与 PREPARE 的 1 GiB 容量边界和计数接缝。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_receipt_archive.py`。
- `tests/application/test_host_store_v3_receipt_history_owner.py` 验证 Host V3 私有物理历史快照。使用真实合成 WAL 和独立原生文件检查进程，核对 SQLite 锁在检查进程退出后仍由实际 owner 持有，以及遗留游标与扫描先于 generation 解围关闭。覆盖实际 FD ACL、缺失与漂移的侧文件、归档段锁及固定匿名管道故障。归档物理绑定在稳定目录只执行初次和退出两次扫描，测试原生目录访问计数、实际高编号管道及退出截止。全历史用例在实际 SQLite 中组合原生 ADMIN 提交、两段合成 SEALED 和非空活段，由独立进程核对五类查找、跨段 BEGIN 和原写入状态。首段 ROTATING 使用真实 PREPARE 持久提交，后续段用合成 A0 验证只读边界。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_receipt_history_owner.py`。
- `tests/application/test_host_store_v3_send_intent_commit_capture.py` 在真实 SQLite WAL 上提交原 NO_IO 与首 SEND，再经一次只读全历史快照核对两条 A0 和物理首叶。覆盖独立进程未提交拒绝及提交后丢返回冷读、封档和活段、UTF-8/UTF-16 原生列限、数据库和围栏身份漂移，以及健康退出前不交付。封档拓扑使用明确标注的结构夹具；错型超宽 ordinal 使用独占内存数据原语，核元数据投影不返回原正文，该负例不代表完整 V3 验收。运行 `python -m pytest tests/application/test_host_store_v3_send_intent_commit_capture.py`。
- `tests/application/test_host_store_v3_receipt_history_owner_oracle.py` 从真实合成封档独立复算四数组摘要、三个规范索引和 P15；用单独进程采样原 SQLite 主库、非空 WAL 和封档文件在读取前后及持有期间的完整摘要，单列 SHM。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_receipt_history_owner_oracle.py`。
- `tests/application/test_host_store_v3_static_activation_registry.py` 用独立向量逐字核对十个静态叶、部署摘要与四种转换位图，并在合成安装目录验证固定摘要、路径拼写、文件属性和最后一次整组复核。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_static_activation_registry.py`。
- `tests/application/test_host_store_v3_operation_registry_reads.py` 用独立 CBOR 对照两种三字节请求、V3 目录摘要、十九列 writer 和固定 44 项目录，逐项核对 11 项已编译读取与有序的 33 项差集。合成空暂存库在共享代际围栏和同一 SQLite 只读事务下验证两个实际读集，并比较持久行与数据库原字节。各列漂移、重复或缺失 singleton 及 legacy 入口拒绝均有原生回归。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_operation_registry_reads.py`。
- `tests/application/test_host_store_v3_reply_outbox_reads.py` 核对回复发件箱 READ/LIST 的独立 CBOR、原始 ID、三种 SQLite 编码顺序和响应容量。使用真实合成 WAL、独立物理检查进程与实际固定入口检查同快照、只读收尾及租约值隔离，并验证新目录成员可实际读取。单独运行 `python -m pytest --no-cov tests/application/test_host_store_v3_reply_outbox_reads.py`，使原生夹具在 Web 集成模块加载前建立早期文件创建边界。
- `tests/application/test_host_store_v3_observation_reads.py` 在原 V3 合成库、真实共享围栏和 SQLite 只读事务下验证 Session、并发 lane 和待办摘要。覆盖 UTF-8、UTF-16le、UTF-16be 的独立规范字节、原库排序与临时表窄键、精确清理墓碑、真实配置优先级、物理坏 TEXT、读列权限，以及 4096 条和 64 MiB 边界。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_observation_reads.py`。
- `tests/application/test_host_store_v3_run_observation.py` 用独立 CBOR 和真实 c07 暂存 SQLite 验证四种 RUN 读取、隐藏父行、原生窄排序及主键补全。覆盖三种编码、实际 REAL 位型、双 128 字节取消 ID 限额、整包容量和同一 WAL 快照的 writer 与业务行。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_run_observation.py`。
- `tests/application/test_host_store_v3_run_cancel_body.py` 验证普通 RUN 取消请求、分支顺序、完整前后像和原回执比对。使用 A2.1 原字节向量和合成 SQLite 只读观察，覆盖 65,536/65,537 字节的结果版本边界、最大行、保护可见性以及重新散列的伪回执。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_run_cancel_body.py`。
- `tests/application/test_host_store_v3_writer_clock.py` 验证 writer 时钟的精确微秒范围、同 boot 与跨 boot 连续性、元数据拒绝以及挂载或命名空间漂移和失败时的 FD 清理。原生采样用隔离的非 root Linux ARM64 环境对照实际内核 boot UUID。运行 `python -m pytest --no-cov tests/application/test_host_store_v3_writer_clock.py`。
- `tests/packaging/test_host_store_v3_cutover_bootstrap.py` 与 `tests/cli/workspace_migrations/test_host_store_v3_cutover_client.py` 验证私有 SEQPACKET 原语。Linux 用真实直系合成子进程验证唯一继承端和 CLOEXEC，Darwin 校验真实平台拒绝、原生 FD 枚举及关闭归责。子进程保持存活以证明所选 FD 已关闭，额外 FD 未被修改。离线 wheel 测试核对 CLI 与中立 codec 的源、wheel、安装和 RECORD 字节，并验证安装后 codec 的资源审计和原 P0 console。Linux 首帧验证直接执行已安装 #7，通过单个真实匿名通道核对前后两次 F0、逐包身份和最终真实关闭。运行 `python -m pytest --no-cov tests/packaging/test_host_store_v3_cutover_bootstrap.py tests/cli/workspace_migrations/test_host_store_v3_cutover_client.py`。父端期限和真实 rights 清理测试位于 `tests/packaging/test_host_store_v3_runtime_broker_handlers.py`，观察器的预算、父子和四槽测试位于 `tests/test_process_liveness.py`。
- `tests/application/test_host_store_v3_connection_admission.py` 覆盖准入请求、回执交叉字段、时钟及核验器的调用边界，并确认标记拒绝时实际连接工厂未调用 SQLite。Linux 上的默认 pytest 临时根位于用户私有目录。显式设置 `--basetemp` 时，包含 HostStore 的测试需要受信任的祖先目录。
- 同一准入测试文件的纯内存 POSIX owner 直接调用 public resolver、umask factory、publish/remove，核对全部 proper prefix、同 inode、能力和元数据、完整读回、移除前后证据及解锁先于 ACK。新增矩阵使用合成 syscall/state，真实进程 umask、线程、子进程和持久 marker 均由受测 owner 的内存替身隔离。双样本测试文件同时以独立 AST oracle 核对全部 Host DTO、三个 Protocol、名义 token、唯一 publisher owner 和 factory 首动作，负向源只解析。
- `tests/application/test_host_store_v3_marker_publication_recovery.py` 用独立 POSIX 进程验证同一发布锁、暂存前缀和已链接状态恢复、移除意图及完成回执的读回，并覆盖旧标记代迟到发布被拒绝，以及 private 和目标短读、EOF 缺失时原 inode 与字节的保留。
- `tests/contracts/test_official_launcher_evidence.py` 以独立冻结空/非空快照验证中立启动器证据的公开编解码、完整 PROCESS/FD 身份关联、内容根和严格排序，并覆盖重算摘要后的语义变异、全层键集与类型边界。
- `tests/application/test_host_store_v3_quiescence.py` 用唯一命名的确定 provider、显式合成时钟及取消令牌核对四步 attestor 的完整冻结载荷、五个检查点的优先级和短路、原目标等待及 continuation 重开。它独立重算请求和续接摘要，验证跨请求、前驱、UTC、snapshot 与 inventory 的语义拼接仍被拒绝。
- `tests/packaging/test_host_store_v3_p0_contract_goldens.py` 核对冻结 V9 的公共接口、25 份完整载荷及 1944 行准入矩阵的原字节和严格投影。准入测试逐行调用公开编解码、决策和准入入口，并覆盖 10 个时钟边界、12 个路径输入和 11 个路径长度边界。合成启动器清单覆盖空状态、PROCESS 和三种文件描述符角色。
- `tests/packaging/test_host_store_v3_runtime_broker.py` 验证 P0 固定 NOT_ACTIVATED 回执、四个公开符号、参数拒绝、静态调用图和零运行时资源访问。
- `tests/packaging/test_host_store_v3_admission_matrix.py` 通过 13 个真实启动与迁移入口检验合成维护标记。共享运行时先在 PDF gate 初始化 HostStore 时拒绝。测试核对实际准入范围、零 SQLite 调用和入口检查顺序，并拒绝新增独立 SQLite 打开入口的合成源码。
- `tests/packaging/test_host_store_v3_package_distribution.py` 保留 P0 五阶段临时分发及历史 41 项 Recipe；P3a successor 核对当前 25+17=42 项完整依赖元数据、隔离导入、命令行回执与异常清理。临时 wheel 的 no-deps 安装不代表完整依赖安装、持久安装或部署接受。
- `tests/architecture/`
  - 依赖边界与架构守护测试
- `tests/investment/`
  - 投资域架构守护、值对象严格测试与迁移单元契约
  - `test_q30_dispatch_codec.py` 离线核对已采纳的 Q30 DISPATCHED 黄金字节，覆盖固定完整来源投影、摘要、UTF-8 和非规范输入拒绝。
  - `test_o20_consumed_send_intent_binding.py` 离线比较同次 Q30、独立 Q29 发行、Host 投影和原 C1 首 SEND_INTENT，覆盖原叶字节与摘要相同但客户端请求指纹不同的串接。
  - `test_baseline_programme.py` 核对 R21 规范权重承诺、全部持仓的独立估值、待成交和未结算数量，以及原 R20 的现金和单批次卖出约束。覆盖计划外持仓缺估值、合格行缺参考价、零权重零参考价和整数溢出。
  - `tests/investment/test_architecture_boundaries.py` 同时守住三类边界：`dayu.investment` 按**相对路径分组**——pure 集合（根 `__init__.py` / `domain/**` / `config.py` / `composition.py`）不得导入任何上层包或 ORM/Web 框架（含 SQLAlchemy/psycopg/Alembic），infra 集合（`storage/**`）只允许 SQLAlchemy/psycopg/Alembic 与 pure domain，仍禁止 Web / Service / Host / Agent / CLI / Broker SDK，未知新增路径默认按 pure 规则拒绝；不得出现 `Any` / `object` / `cast` / `type: ignore` / `getattr` / `hasattr` 逃逸；所有模块/类/函数必须携带中文 docstring（测试文件自身同样遵守同类约束）
  - 值对象反例覆盖标识、主体/租户范围、金额、数量与 UTC 时间工具：空/空白/首尾空白标识在直接构造与 `make_*` 工厂下同样拒绝、`TenantScope` 禁止公开直接构造、`NaN` / `Infinity` / 负数、`float` / `bool` / `int` 输入、跨货币运算与 naive（含 `tzinfo` 非空但 `utcoffset` 为空）时间一律 fail closed
  - `tests/investment/test_platform_migrations.py` 是**无需数据库的 unit lane**：覆盖既有 ORM metadata、确定性 naming convention、列类型/nullable、`version > 0`、append-only 契约、FK `RESTRICT`、禁止生产代码 `metadata.create_all()`，并冻结 0006 migration-local canonical admission/fingerprint reproducer 与 domain 真源等值；同时负责 Item 8 extended workflow audit，锁定 exact-three pinned pulls、nine independent lanes / nine aggregate ignores 及 non-lane manifest
  - `tests/investment/test_identity_repositories.py` 是**无需数据库的 unit lane**：domain/source 的 frozen DTO/closed enums/canonical UUID、repository 协议签名与五类稳定错误、`InvestmentIdentityService` 窄服务契约（注册名/协议满足/close 幂等/深冻结 JSON，含 nested mutation/tuple mapping/NaN/cycle 反例）
  - `tests/investment/test_evidence_review_auth.py` 验证私有 S31-Auth 的 canonical bearer、租户提示、两条授权 SQL 和脱敏见证，不依赖数据库
  - `tests/investment/test_candidate_promotion_auth.py` 验证固定 Fact 动作入口、闭合双目的 private guard、旧 SQL 原字节/signature 与 sibling witness 的标准 serializer 边界；unit 不作为真实权限证明
  - `test_agent_execution_outcome_contract.py` 和 `test_agent_run_outcome_storage_contract.py` 核对 C0–C2 原字节、F0 类型契约、同 Session 的 O01 参数与十九列解码，以及提交确认、独立读回和错误映射。此组使用 CPU 夹具。
  - `test_invocation_authority_slot.py` 用冻结向量核对槽位编码、摘要原文和指纹，覆盖精确类型、非 NFC 原字节和超 64 KiB 文本。架构测试只允许该精确模块绝对导入中立的 C0 编解码器。
  - `tests/contracts/test_agent_canonical_json_budget.py` 核对规范 JSON 的节点、深度和数组长度边界。`test_native_proposal_constructor.py` 与 `test_native_proposal_input_fingerprint.py` 核对 C0 的确定性提案、输入指纹、全人口清单、数量回显和重复裁决拒绝。
  - `test_execution_math.py` 和 `test_native_fill_cost.py` 核对原执行算术的整手、价格带、累计费、增量费、现金上限与 BUY 成本拆分。
  - `test_portfolio_performance.py` 核对已冻结指标算术的收益、回撤、换手、暴露、净费用及分臂模型成本，包含同一费用确认与清偿的净值等价、预留资金重复扣减防护与整型边界。
  - `test_migration_authority_history.py` 验证 0010 回执的联合字段、唯一前驱、同事务安装、跨事务前沿及角色 OID 不复用。
  - `test_f0_baseline_sources.py` 核对原八份迁移及版本包初始化文件的字节、已加载本地函数、固定 schema／角色绑定，以及 0006 实际使用的包内 0005 函数。另核对 Alembic 实际加载的 0006 十八项、0007 十五项和 0008 九项全局值，包括 DDL、嵌套目录清单、已展开表达式、守卫文本和有序目录查询。其他初始化值和外部依赖仍需验证。
  - `tests/investment/test_evidence_domain.py` 与 `test_evidence_storage_contract.py` 验证 S31-A 五类 locator 结构镜像、Decimal/PIT、Claim 状态与链接指纹、六表 ORM/0007 静态 metadata 契约，以及 S31-B 证据仓储协议十三个签名（含必填公司 ID 的 Fact series 列表）、依赖边界与固定错误码；不把结构镜像当成 Fins 实时 owner 验证
- `tests/integration/investment/`
  - 投资平台 PostgreSQL 16 真实 **integration lane**：`tests/integration/investment/test_platform_migrations_postgres.py` 仍是 0005 plain owner，只更新 full-chain/head/cycle；`tests/integration/investment/test_job_request_identity_migration_postgres.py` 是 0006 唯一 instrumented owner，验证 exact 三列/五对象、proof-only backfill、NOWAIT、empty-only downgrade 与 0005 catalog 恢复
  - `tests/integration/investment/test_b0_f0_predecessor_catalog.py` 在独占 PG16.14 集群安装原 Main 0001–0008 后，用只读事务核对 F0 五张前驱表的角色、策略、权限及原有主键／唯一键，并验证 F0 待创建的三组权限键和两张待安装表缺席。
  - `tests/integration/investment/test_b0_f0_predecessor_lineage.py` 在原 0008 的独占 PG16.14 上执行 F0 行谱系检查，覆盖历史 lease、跨 Job、fence/token、非终态歧义、四表锁寿命及等待旧写者后的快照。
  - `test_b0_sealed_outcome_views.py` 在独占 PG16.14 核对六个结果视图的完整边界、原列顺序、所有者权限和 SEALED 可见性。Q55 修订在原第十九列恢复 `cost_set_state`。测试夹具复用原表列、RLS 和授权，合成行用于覆盖连接键漂移。
  - `test_b0_native_sealed_outcome_views.py` 在原 P1 和实际 O33 截面复用六个视图及原权限。覆盖 `CUT_SEALED` 暂存行不可见、应用无底表读取权限、审计可读取底表，以及测试专用 `SEALED` 状态下的租户隔离。
  - `test_b0_snapshot_storage_guards.py` 在独占 PG16.14 验证 Q03–Q06 的四个封存守卫、完整 11 条夹具外键、一次封存、坏摘要、写后回读和并发提交／回滚。Q02 作为合成父行。
  - `test_b0_source_guard_chain.py` 在同一隔离事务串联 Q02 生命周期、Q03–Q06 快照和 Q07／Q08 证据包。检查完整 15 条原外键和独立提交后读回。跨租户工件引用失败后，核对本次写入的七张表全部回滚。
  - `test_b0_policy_snapshot_storage_guard.py` 在隔离 PG16.14 验证 Q09 一次封存、完整行回滚、原列保护和应用／审计权限。Q10／Q12 的外键核验策略身份，Q10 另核验币种。O08 负责规范解码、摘要重算和 SEALED 准入。
  - `test_b0_experiment_phase_guards.py` 在隔离 PG16.14 验证 Q11 实验臂、Q12 实验单元和 Q14 决策槽的父键、相位和锁。Q12／Q14 要求实验为 ADMITTED 或 RUNNING，批次为 MATERIALIZING。Q14 在锁定完整单元键后核对 ELIGIBLE 状态和持久化资格字段。资格签发、成员清单和业务写入入口仍需验证。
  - `test_b0_experiment_population_guards.py` 在同一隔离目录加载 Q10／Q12／Q13 群体冻结守卫。核对 37 字段根、空群体、成员顺序、合法后续评价、冻结与插入的锁竞争及延迟约束提交回滚。Q13 批次单元根、槽根和业务 owner 单独验收。
    两连接验证 Q13 先写时延迟约束等待 Q10 行锁，以及 Q10 先锁时提交、竞争事务读回和旧版本 CAS 拒绝。逐字段比较 Q10／Q12／Q13，并核对人口根。
  - `test_b0_decision_batch_storage_guard.py` 联合验证 C13 原行守卫和 Q-POP。核对输入、执行、收尾三个独立的版本推进，验证失败回滚、已封存字段保护和应用／审计写入权限。
  - `test_b0_experiment_cas_storage_guards.py` 在同一隔离目录组合 C10、C12、C13 和 Q-POP，覆盖两条资格分支、实验冻结时的实际批次行锁，以及评价后人口根稳定。
  - `test_b0_unit_source_identity_coherence.py` 验证 Q12 的五条来源外键及同租户封存快照间的交叉引用。只读断言逐项比较快照关联，并单列拟议的实验策略一致性。
  - `test_b0_portfolio_genesis_foreign_keys.py` 核对 Q15／Q74 原双向延迟外键及目标索引。两种创世插入顺序均可提交，单边写入或完整键失配在提交时回滚。四条引用 Q17／Q18 的后续经济外键留待完整目录验证。
    经济提交链用例以完整旧头和版本推进 Q15，沿 Q74 精确前驱回读旧操作，覆盖同序号分支、过期 CAS、前驱摘要错误和回滚。
  - `test_b0_portfolio_opening_artifact_identity.py` 核对 Q15 的资金与开户工件外键。隔离测试使用同一资金工件和三条独立开户工件，分别验证摘要、模式、版本和状态失配。
  - `test_b0_opening_cash_lot_identity.py` 在独占 PG16 使用 71 条逐记录核验的原 P1 SQL。两个合成实验臂在同一事务中写入 Q15／Q74 创世、Q16 现金、Q17 开仓持仓及 Q74 LOT 回执。独立连接在提交后按完整键读回。原外键拒绝跨臂组合摘要和批次身份替换，第二臂零数量触发 Q17 检查，回滚后四表均无本次写入。
    夹具包含 Q74 对 Q17 的 LOT 外键。后续执行与预约外键、资金来源、摘要重算、业务 owner 入口和首次模拟成交需独立验收。
  - `test_b0_q71_physical_guard.py` 在原 0008 的独占 PG16.14 上安装 94 条逐字节核验的 P1 记录和封存 Q71 守卫，覆盖子行先插后封、原 23 列延迟外键的真实提交失败与回滚、两种持锁顺序及应用和审计登录。
    夹具保留两个组织外键、Q70 父键和 Q71 对应外键，其余九条指向未安装表的外键留在完整目录验证范围。合成写入由测试 bootstrap 会话执行。
  - `test_b0_f0_baseline_relations.py` 在同一已持锁的独占 PG16.14 事务内核对原迁移源码及原始目录，包括 34 张表、475 列、395 条约束和 137 个物理索引。
    同一语句快照还核对 `public.alembic_version` 的唯一原 0008 head，保留 namespace、表、行类型、列、主键、支撑索引及 owner 的实际标识，以及原始 ACL 和有效表权限。漂移用例覆盖版本行、物理定义和表／列授权。
    同一目录快照保留 schema、表和物理列的 PostgreSQL ACL 数组文本及 NULL。独立查询核对原值，撤销后重新授权用例区分数组顺序和有效权限。
    同一快照保留原例程 owner OID、原始 `proacl` 及有效执行授权的 grantor/grantee OID。独立查询核对原值并覆盖 owner 漂移拒绝。
    目录核验还覆盖 352 个外键内部触发器、25 个显式触发器、24 个平台函数及 31 条租户策略。
    原始授权检查覆盖 app/audit 角色、未配置外部成员的初始状态，以及 schema、表、列和默认授权。
  - `test_b0_f0_lease_release_guard.py` 在原 0008 的独占 PG16.14 上验证租约只释放一次、释放字段成对、守卫替换前后函数和触发器 OID 及 ACL 一致，并核对事务回滚。
  - `test_b0_f0_outcome_owner.py` 在独占 PG16.14 的原 0008、B1 和 Q01 上安装 O01 封存稿及类型限定候选，核对例程 owner、ABI、原 ACL 和真实 app/audit 登录。覆盖原生合成提交、独立连接精确读回、同键重放，以及会话存在同名临时类型时的读取。候选 SQL 位于设计目录。
  - `test_b0_o44_planner_bytes.py` 用封存 codec 和原 Q15/Q74 夹具核对 O44 纯规划器。创世与开仓的规范字节在 `bytea_output=hex` 和 `escape` 下均与独立计算一致，NULL 操作类型须拒绝。
  - `test_b0_o44_replay.py` 和 `test_b0_o44_replay_runtime.py` 在独占 PG16.14 安装封存 P1 物理结构和 O44 候选，核对私有 owner、Q74 外键及强制 RLS。合成新提交和重放拒绝确定性 UUID 或操作类型有误的自洽前驱。LOT 首次写入在 Q15 CAS 前执行，首次和重放均逐项拒绝与锚点不一致的操作类型、清单和时间。真实 COMMIT 后注入客户端异常，独立连接在当前或后继头读回原 ECONOMIC_COMMIT 和 LOT 回执。归档目录缺失时可设置 `DAYU_O44_ARCHIVE_ROOT`，测试仍核对文件 SHA-256。
  - `test_b0_o44_reservation_runtime.py` 在同一套 P1 物理结构上构造 CASH 和 QUANTITY 两条合成父链，核对 Q18、原资源、Q42 风险裁决、Q66 效果和 Q74 回执。首次写入在 Q15 CAS 前执行，失配逐项拒绝。真实 COMMIT 后丢弃客户端确认，独立连接在当前头和 Q18 指向后续效果后都能读回同一原回执。
  - `test_b0_o15_replay_runtime.py` 在独占 PG16.14 安装封存的原 395 函数、O44 候选和冻结 009 投影函数。合成历史包含期初现金、原 O14 的 ADMISSION 预约账本、Q44 从 CREATED 到 ACCEPTED 的 CAS、两个实际 Q45 事件及一笔零费用 BUY FILL。ADMISSION 的四个 Q66 投影根、效果摘要和 Q16 后像由 009 及原生行前像计算，在 Q15 CAS 前对照实际行。Q45 载荷采用夹具格式。FILL 前史由夹具写入并使用原生账本摘要，Q66 的 FILL 效果身份由夹具预置。原 O15 首次调用通过全历史校验并提交，丢失 ACK 后独立连接在当前或后继头读回同一结果。Q15 CAS 观察器核对两条 Q74 回执已写入，历史缺口、ADMISSION 事件清单偏离和 FILL 摘要失配均使整笔事务回滚。
  - `test_b0_admission_projection_recipe.py` 在同一物理结构上核对冻结 009 的 owner 权限、四个规范根、独立计算的现金摘要、原 O14 预约账本及实际 Q16/Q17 后像。提交后在独立只读事务核对展开与回读一致，篡改预约金额后即使重算有效行摘要仍拒绝。 `test_b0_admission_projection_overflow.py` 运行封存前三个溢出探针，并直接验证原字符串编码器的 384 MiB 边界，四个预期 SQLSTATE 均实际返回。归档的原第四个探针在递归 JSON 包装过程中发生容器 OOM。
  - `test_b0_shadow_execution_v6_boundary.py` 在独占 PG16.14 原样安装 P1、395 例程和七份 v6 SQL。原权限配置拒绝请求签发。候选配置下由真实应用角色签发、原 Store 领取，核对有效 claim 到达缺失 producer 拒绝、错误 fence/token 拒绝、等待锁期间撤权后拒绝及请求和经济表快照。owner 只能锁定同租户专用 Job，直接改写失败。存在宽泛 owner 策略时安装预检拒绝并保留原目录。
  - `test_b0_shadow_buy_population.py` 在隔离候选配置上以原签发入口绑定 Q40/Q41/Q42，在独立只读事务比对三张完整原生行。验证私有权限、请求摘要与实际提案不一致、草稿、声明人口不符、缺失裁决及数量偏离。测试使用合成行。
  - `test_b0_shadow_buy_digests.py` 从独立已提交事务读取 Q40/Q41/Q42、Q65、Q22 和 Q23，沿 Q22 精确父键检查 Q09，重算 C0 内容摘要、输入指纹和四个清单根。核对真实 C0 合成封存与拒绝预置摘要，并覆盖原生约束允许的裁决 lot size 偏离。
  - `test_b0_shadow_buy_fee_math.py` 在隔离 PG16.14 用原 Q09 费用投影与累计费例程核对非零合成费率、现金上限和费用单列成本。篡改费用域摘要时，原例程拒绝。
  - `test_b0_shadow_buy_market_reference.py` 在同一只读重复读快照中重算 C0 摘要，沿 Q12/Q05/Q03 读取 Q02，并对齐 Q04 截点和 Q14 窗口。调用原市场格式、回执和来源清单函数，核对唯一官方收盘报价、币种、Q23 价格及 Q09 累计费。来源父工件和签名为合成测试数据。
  - `test_b0_o26_eligible_preproposal_sources.py` 在 Q22/Q23/Q65 均为空时，从同一 Q0 捕获原 Q74 开仓、Q19/Q20、Q09 权重与费用。独立 R21 组合从原 G02 形状的资金与开仓工件按 Q09 序号解析 Q16 现金账户，核对原现金、持仓及两笔账本分录。再用已审核 Q03 收盘和 Q06 估值运行 R21/R20，覆盖较晚干扰报价、缺审核、来源错配和摘要自洽但现金 UUID 错接。BUY/FILL 用例继续核对获批执行行情、O26 基线回显、相位锁及受保护部署摘要。 O16 V2 摘要用例以该 R21 分配及合成不合格行对照固定列清单和独立 Python 编码，核对 Q22 与输入工件 UUID、Q22/Q23 摘要、原生列结构、资格回执承诺及成员拒绝。 O16 开仓捕获用例在同一持锁事务按原 P08 行形状封装 Q15/Q16/Q17/Q19/Q20/Q74，与原生读回逐列核对空值、UTC 微秒和定点分录，并比对两个 Q74 权威收据、原 G02 工件字节及行集摘要。 创世和开仓通过原 O44 分别承诺完整资金和开仓工件字节，捕获按 P08 固定绑定重建清单封套，并拒绝原 O44 已提交但串接到另一段 G02 字节的回执。 同一真源捕获 `OWN_ECONOMIC_CAPTURE_V1` 规范字节，包含两个逐提交的原生账本行集、明确查空的九类后续经济事件或资源，以及原资金与开仓父工件清单。 Q02 封存用例走原生 CREATED／VERIFIED／SEALED 守卫，验证应用拒绝、事务回滚和真实 COMMIT 后丢失响应的读回重试，核对原字节、回执及行版本。 基线上下文用例只读验明已封存捕获，绑定 Q13/Q12、Q03/Q06 报价、历史与执行证券映射、资金序号和 W01 程序，再独立重算市场与程序来源根及开仓 NAV 和目标数量。 单元来源用例在 Q12 首写前走原 Q04/Q05/Q07/Q08 守卫，按同一 Q12 的完整键复核 Q03/Q04/Q05/Q06 及非空 Q07/Q08，独立重算两个字段路径的来源根，并拒绝已经封存但证券串接的证据。 首次开仓基线文档用例独立核对完整 P08 字段、捕获授权及 V2 指纹，并拒绝重算局部摘要后的授权篡改或 NAV 篡改。 基线发布用例在合成 Q0 首次开仓中分别运行 BUY 和 SELL，原子封存 Q02、写入 Q22/Q23 并封存 Q22。SELL 逐行核对选中 Q17、原 O44 LOT 收据和 Q19/Q20 创建血缘，并验证缺少收据时拒绝发布。 多批次 SELL 用例从原 G02、Q17 及 O44 首写四个同证券批次，核对按日期和 UUID 选批、跳过不足整手的批次、单批次容量及原 R19 正费用。再对照三档可用现金验证整手缩量和 HOLD。Q23 插入前注入失败验证整笔回滚，实际 COMMIT 后丢失回执则由独立连接核对摘要、业务行和物理版本，再重试读回。 三臂开仓用例先锁定 Q0、A1、A2 的原生 Q15，再原子发布各自捕获和基线。单独占用 A2 头验证任何 Q02 写入前即超时，第三臂插入失败验证整批回滚，整批 ACK 丢失由独立连接验证三份完整基线和零写入重放。 C13 人口用例经原 O02/O08 封存三项 W01/QP 策略，再核对混合及全不合格批次，不合格成员保留资格且无执行槽。另验证 C13 原序与 W01 原序独立、同数量的证券串接和错误槽根拒绝。 混合批次证据用例独立封存三套原 Q03–Q08，把两项现价和一项已证明缺价按原 C13 顺序归并，并独立核对三臂执行槽、公共来源根及零写入重放。末尾成员缺审核或串接其他证券时拒绝整批读出。 整批首开仓计划用原 G02/O44 和不同证券的真实合成 Q17 验证 NAV、先扣卖出费用再共享现金、无资格持仓的 HOLD，以及逐行与原 R21/R20 模型一致。 整批封存用例在隔离 PostgreSQL 为 Q0、A1、A2 写入各自的开仓捕获、基线输入和 3 行分配，核对同一 C13 顺序、各臂持仓估值、卖出费用和不合格 HOLD。A2 最后一行注入失败后由独立连接验证整批回滚。实际提交后丢失回执时重新连接，核对 6 个 Q02 工件、3 个 Q22 封存批次、9 行 Q23，并验证重放前后的原生行完全相同。 混合批处理用例将实际封存的 O16 基线交给原 O49，由独立 SYSTEM 登录写入三条同臂 Q65，逐项核对原 Q12 资格、Q23 序号和摘要，并拒绝串接其他批次。实际提交后丢失确认时，新连接重放的 Q65 内容和物理行版本一致。用例还核对未产生模型调用、Job 或经济事件。 合格处理用例将同一混合批的两条真实 O01/Q39 合成评估和原生 Q23 接入 O29。核对 A2 谨慎限量、风险降低卖出和 O49 无资格 HOLD，得到三臂共 9 行 Q65。首次实际提交回执丢失及原 Q13 关闭冻结后，重放均保留相同 Q65 物理行版本。另以 81 个投影对照原 Python 处理算法。 混合批提案用例使用同批 9 行 Q65，通过 O26 构造三臂 DRAFT 和有序 Q41，并用独立 C0 重算提案摘要。注入范围末行丢失验证 DRAFT 与该批行回滚。前两臂封存时 Q13 回执为 PENDING。第三臂的 Q13 回执失败回滚及实际提交后确认丢失均用独立连接检查。重放保持 Q40、Q41、Q13 的物理行版本，原 O49 随后写入三条无效果 Q48。 O27 风险用例从同批三臂已封存提案生成 6 条原生 Q42，独立重算 C0 摘要，验证 A2 零量、合格卖出、快照漂移拒绝、末行回滚及真实提交确认丢失后的精确重放。边界用例另核对原 Q09 与 R19 约束下的整手缩量、拒绝和可行卖出。 执行成员读取用例在只读事务中从同一封存 Q40 取得两条对应原生执行槽的 BUY 和 SELL，核对完整 Q41/Q42 键，并拒绝应用直调、跨租户、兄弟行串接、方向错误、零量和风险人口缺行。 参考报价缺失用例核对同证券、前一已收盘时点、知识窗口、完整原始记录的覆盖证明与实际 Q12 资格回执。已证实的缺失保留 Q06 估值及 Q03–Q08 证据，价格为 SQL NULL。独立覆盖用例拒绝缺审核、窄覆盖、隐藏在原始记录中的前收盘与错槽，并保留真实零价。
  - `test_b0_shadow_buy_market_fee.py` 在同一只读重复读事务从已提交请求读取合成官方报价和 Q42 数量，再沿 Q12 父键调用原 Q09 的 R19 费用核。比较价格上限、累计费和现金上限，检查经济写入计数。
  - `test_b0_shadow_buy_claim_economic_inputs.py` 以真实 app 签发和原 JobStore 领取，核对私有 BUY 价格、原 R19 和资金预检。验证原 O44 创世及开仓链、合成现金和持仓的原生开仓分录、资金不足、费用摘要漂移及锁等待期间撤权。
  - `test_b0_shadow_buy_admission_intent.py` 以合成数据和真实 app 领取跨两个事务核对首笔 BUY 的预留意图、五个确定性 ID 和 15 项现金资源身份。用原 O44 规划器核对开仓前驱和意图摘要，用原 O14 重算交易与分录摘要。原 C0 构造器在各领取事务中重算六条来源的摘要，并拒绝预留金额相同但裁决身份漂移的合成行。
  - `test_b0_shadow_buy_reservation_hashes.py` 从合成 Q66/Q18/Q74 父链读取原生现金行，独立复算冻结 v5 的 44 项创建字段和原 Q18 的 65 项投影字段，校验首笔创建形状和候选投影摘要。
  - `test_b0_shadow_buy_checkpoint_before.py` 在原物理约束下写入合成 Q48 前态，验证私有捕获的完整原生字节、独立连接上的行锁冲突、错窗口及提案裁决漂移和错误状态或摘要。
  - `test_b0_shadow_buy_checkpoint_progression.py` 用真实领取和合成 Q0 原生父链，从空 Q48 写入初始状态并推进到提案纳入。观察实际 DML 的状态和摘要，覆盖提交后 ACK 丢失、同键重放、行锁竞争和错误提案来源导致的事务回滚。
  - `test_b0_shadow_fill_config_source.py` 用合成 Q02 行验证封存配置的规范字节、配置域摘要、回执及三个有序父键。覆盖原始字节、回执、根摘要、租户或父键漂移的拒绝。
  - `test_b0_shadow_fill_config_binding.py` 在隔离 PG16.14 用独立审批、受限发布登录和原 v6 应用角色验证实际 Q02 发行、激活 CAS、同事务签发绑定和历史版本重放。覆盖无配置、未绑定旧请求、激活锁冲突、权限拒绝及失败回滚。
  - `test_b0_shadow_fill_source_selection.py` 用真实应用领取核对合成 Q04 行情、可交易性来源和 T+1 日历。通过独立配置审批固定 Q02 与原始字节，在不同配置下检查候选、无成交和来源拒绝。
  - `test_b0_shadow_execution_late_claim.py` 用原六参数入口验证令牌，再由私有五参数入口复核持锁领取。独立连接在真实 Q15 锁等待期间撤权或推进时钟，检查执行拒绝与私有入口权限。
  - `test_b0_shadow_buy_locked_capture.py` 以合成 Q0 从空 Q48 推进到提案纳入，持锁读取开仓前态并封存 Q02 模拟意图。覆盖真实 COMMIT 后 ACK 丢失、独立连接重放、行锁竞争与封存工件的写入守卫。
  - `test_b0_buy_admission_pre_e.py` 从真实合成 BUY 领取生成 v5 的 18 组前像，在独立连接核对完整原生行、封存来源和派生身份。用同一字节实际调用 O44，推进测试 Q15 后验证同键重放及改字节拒绝，最后回滚该事务。
  - `test_b0_admission_projection_recipe_coinstall.py` 先安装 FILL 配置，再按归档摘要共装冻结 009。验证原函数体、既有目录权限、owner 调用以及应用角色直调拒绝。
  - `test_b0_buy_admission_effect_carrier.py` 将实际 v5 候选字节接到 O44 经济锚点、原 O14 分录摘要和冻结 009，核对 Q66 草稿、Q16 现金后像及错锚拒绝。未落库子项由测试桥提供。
  - `test_b0_buy_admission_order.py` 在原生预约父链上核对候选 Q44 的 v6 规范摘要、Q45 两条事件和原 O14 的前置关系。覆盖缺订单时拒绝、订单落库后的实际过账及事件漂移拒绝。
  - `test_b0_buy_admission_write.py` 经原 v6 execute 用真实合成领取提交完整首笔 BUY ADMISSION，在独立连接按冻结矩阵核对预约父链及原 G04 的 14 类清单。覆盖末段错误回滚、实际 COMMIT 后 ACK 丢失、后继经济头、错误令牌和候选事件字节漂移。
  - `test_b0_buy_admission_deployment_pin.py` 在原 execute 验证配置摘要和实际函数目录，覆盖未登记配置、生产者与依赖漂移、实际 ADMISSION 和同键重放。
  - `test_b0_buy_fill_economic_source.py` 从真实 ADMISSION 和封存单元策略规划首笔全量 BUY，覆盖原 R19 零费及非零费、应释放余额、单位上限和过期日历拒绝。
  - `test_b0_buy_fill_pre_e.py` 从已登记执行入口写入真实合成 ADMISSION，再核对后续 FILL 的原生身份、Q46/Q47、Q17 前像、现金和预约变化、O44 锚点及冻结状态根向量。
  - `test_b0_buy_fill_t1_detached.py` 验证 Q66 写入前规划的 T+1 父项与实际 O14 交易和分录相符，并覆盖经济序号和子项计数偏离。
  - `test_b0_buy_fill_write.py` 从同一合成领取和实际 ADMISSION 进入私有 FILL 候选。检查原 G04/O14、Q21 创建知识链、Q15 CAS 后注入异常的整体回滚、真实提交后 ACK 丢失的独立连接重放，以及订单事件和 T+1 创建回执偏离拒绝。
  - `test_b0_buy_admission_fill_combined.py` 经原领取校验进入私有组合候选，覆盖 ADMISSION 与 FILL 在同一事务整体回滚、组合结果按原 v6 格式恢复，以及无效领取拒绝。
  - `test_b0_buy_combined_public_deployment.py` 经原 v6 应用入口执行已登记的合成 BUY 配置。验证旧配置重放、新配置两项效果和四笔账本事务、真实提交确认丢失后恢复及原 JobStore 终态，并在写入前拒绝分发函数、依赖、ACL、RLS 和配置身份偏离。
  - `test_b0_shadow_execution_runtime.py` 以实际领取经 Python 执行能力调用原 v6，分别覆盖经济提交和原 JobStore 完成 ACK 丢失、新后端恢复、成功及取消回执和释放领取拒绝。
  - `test_b0_shadow_execution_platform_worker.py` 使用原 PlatformWorker 和专用网关领取合成 v6 Job，覆盖实际经济与完成提交后断线、取消回执、普通队列隔离及伪造请求拒绝。
  - `test_b0_ineligible_treatment_lines.py` 用真实 Q12 物理资格守卫与三臂封存基线运行 O49 第一阶段，检查恰好三条 Q65、无 provider 入口，以及提交 ACK 丢失后的新后端重放。
  - `test_b0_ineligible_proposal_finalization.py` 经 O49 的 Q65 生成并封存三臂原生 Q40/Q41，再封存 Q13 双根。覆盖独立 C0 摘要、末端 CAS 失败整批回滚和 ACK 重放。
  - `test_b0_ineligible_checkpoints.py` 在同库执行 O49、O26 和 O49 第二阶段，验证三臂 Q48 的 Q13 双根、Q41 外键、第三笔写入后回滚及提交 ACK 重放。
  - `test_b0_ineligible_unit_transitions.py` 用原始 Q12 和 O26/O49 回执推进到 `OUTCOME_PENDING`，核对两次真实提交的 ACK 恢复和原生状态约束。
  - `test_b0_ineligible_opening_outcomes.py` 在三臂原生 O44 开仓与原 Q85 上生成零持仓 Q54/Q55。
  - `test_b0_unit_outcome_realized.py` 用同截面批准的估值方法、原 BUY/O15 和两臂原生否决生成三条有符号单元指标，独立复算输入、配对和提交重放。
  - `test_b0_unit_outcome_ineligible.py` 从真实待输出 Q12、O26 双根与 O49 三臂检查点生成 Q56，验证零副作用、Q58 三组不可比较及断线重放。
  - `test_b0_same_unit_peer_veto.py` 基于公开 Q0 BUY 的同一 Q12 和唯一 PRIMARY 保留 REJECT，重算 A1/A2 处理、提案和风险零增量。对照臂父行由合成夹具在原表约束下写入。
  - `test_b0_f0_alembic_reup_0006.py` 从可核对的旧版 0006 退休回执经原 0007、0008 和候选 0010 再升级，验证提交 ACK 恢复和中途失败整体回滚。
  - `test_b0_buy_fill_settlement_chain.py` 将实际 Q0 BUY FILL 父链接入应用入队、SYSTEM 确认和原 O15。覆盖原计划缺失提案父键时的整体回滚、候选计划的同领取成功、真实经济提交 ACK 丢失后新连接恢复、持久 Job 回执，以及旧 Q48 形状的原样结算。
  - `test_b0_staged_sell_admission_resources.py` 从实际 O15 释放后的合成持仓生成 SELL 数量和独立费用现金计划，核对零费成员、正费成员、现金不足拒绝、旧经济头和旧持仓回执拒绝，以及规划前后的原账本整行一致性。
  - `test_b0_staged_sell_admission_commit.py` 通过私有 owner 在同一事务写入 SELL 挂单、双成员、实际预留及原生账本。核对零费现金行、正费独立现金预留、O44 与 Q15 的顺序、末尾失败全量回滚，以及真实提交丢失 ACK 后的精确恢复。
  - `test_b0_staged_sell_admission_job.py` 通过原 v6 签发、专用领取和受保护执行入口验证 SELL 准入。覆盖混合配置共装后的原 BUY 与 O15、SELL 封存行情与原生 Q48、两种费用、租约拒绝，以及经济提交和 Job 完成回执的 ACK 恢复。
  - `test_b0_staged_sell_fill_plan.py` 验证 SELL 成交草案的原生类型、O44 预像、费用与借贷分录。草案测试读取已经提交的原受保护准入和批准行情。开仓资金测试经真实 Job 触发原 G04 来源拒绝并核对整组回滚。
  - `test_b0_staged_sell_fill_fee_population.py` 从真实 SELL 准入重算正费用分录和 Q47 绑定。覆盖清单及摘要篡改、字节输出格式变更、实际行缺失拒绝，以及 Q18 费用余款释放和 Q48 当日结清的候选后像。
  - `test_b0_staged_sell_fill_t0_write.py` 共装原生 Q48、G04 和原 O14，验证零费用 SELL 在同一事务写入成交、账本和 T0 终态。覆盖 O44 回执先于 Q15、CAS 前失败全量回滚，以及独立连接在提交断线后精确重放。
  - `test_b0_staged_sell_fill_fresh_source.py` 用最终 Q09 策略和新批准窗口签发真实 SELL 请求，走私有锁后来源读取及原生 T0 写入。较早的合成 BUY 前史沿原 O44、O14 和 O15 构建。
  - `test_b0_staged_sell_fill_positive_source.py` 用封存 Q09 分别验证 SELL 正费用耗尽现金预留和释放余款的原 O14 过账。测试核对 Q47、Q48、Q18 及其 Q74 回执，覆盖无见证时拒绝释放、Q15 CAS 前整笔回滚及真实 COMMIT 确认丢失后的重放。
  - `test_b0_staged_sell_admission_fill_t0_protected.py` 用原六参入口在同一事务执行 SELL 准入和 T0 成交，核对零费用和费用余款、原执行时限、整笔回滚、提交确认丢失和 Job 完成回执。
  - `test_g02_funding_approval_binds_exact_native_bytes_and_experiment` 用独立数据库登录对合成 G02 资金绑定实验、策略、完整来源身份、生产者凭据和原始字节。验证应用及跨租户拒绝、错误摘要、真实提交确认丢失后的新连接读回，以及同内容的另一工件拒绝。
  - `test_b0_o26_eligible_preproposal_sources.py[fallback-proposal]` 从合成 O01 弃权结果和原生 Q23 基线生成 A1/A2 的 `FALLBACK` 处理与提案行。核对基准目标数量、封存计数和独立 C0 摘要，并验证 O29 与 O26 实际提交响应丢失后的跨连接重放。
  - `test_b0_o26_eligible_preproposal_sources.py[cancelled-buy-proposal]` 与 `[cancelled-sell-proposal]` 将同批原 Q31/Q34/Q39 无发送取消交给 O29、O26、O27。核对两臂 Q65/Q41 继续引用原取消证据并将目标保持在当前数量，包括取消原定减仓时保留的持仓。独立重算提案与风险摘要，验证真实提交确认丢失后的跨连接重放，检查 Q0 和同批未取消成员仍进入风险人口，并拒绝用 Q0 的合法风险身份拼接两臂取消行。该验证对比所有原账本、订单、预留和效果包的前后行。 两个用例继续调用 SYSTEM 取消收口，从同一 Q41/Q65 在原 Q48 物理守卫下推进至第 3 版 `NO_EFFECT_CLOSED`，独立复核前驱摘要、无创建及末次经济效果引用、第二臂故障下整组回滚，以及实际提交确认丢失后的跨连接精确重放。
  - `test_b0_o26_eligible_preproposal_sources.py[cancelled-buy-batch]` 在同一合成批执行 Q0 的 BUY 和 O15 结算、三臂 SELL，以及 A1/A2 的 BUY 取消收口。C13 用封存 Q41/Q65 和 Q48 复核取消槽，核对 Q61 首条决策为 `CANCELLED/CANCEL_REQUESTED`、两条取消槽无经济效果引用、六个合格槽终态及 O49 清单。实际提交确认丢失后，在独立连接重放原 C13 并由 O10/Q09 冻结完整三单元人口。 随后复用原 O31/O32 将同批待定账单和 `NO_SEND / MATCHED / 0` 费用一起分摊、封存。Q76 复核取消槽对应的 Q48、冻结批次与 Q85，核对实际提交确认丢失时的跨连接恢复。Q56 将两臂记为 `CANCELLED / 0 ppm`，Q58 仍生成同单元配对，Q59 将取消纳入覆盖分母并核对实际标签人口。Q72 复核同一取消凭据和原费用集，Q60 保留取消结果、待定账单与人工审阅状态，应用端确认可在实际提交确认丢失后重放。
  - `test_b0_o26_eligible_preproposal_sources.py[cancelled-sell-batch]` 验证 A1/A2 取消原定 SELL 后各保留 10 股，无该槽的准入、预留、成交或交易费用分录。Q0 原生 BUY 和 SELL、A1 原生 BUY 继续执行，A2 BUY 的 CAP 回执留在当前经济头，C13 按原 O44 读回并冻结完整人口。Q85 分别绑定各臂账本，Q56/Q58 保留两条零收益取消及同单元比较。Q60 复核同一取消凭据、零费用和待定账单，应用与签发会话确认覆盖实际提交确认丢失后的跨连接重放。
  - `test_b0_o26_eligible_preproposal_sources.py[settled-buy]` 接续同一笔混合 Q0 BUY 的原 Q21。核对 Q77 确认、开盘前拒绝领取、原 O15 在 Q15 CAS 前写 O44 回执，以及实际结算提交确认丢失后恢复原 Job。终态由 Q21、Q74、Q78 和 T1_RELEASE 账本独立读回。
  - `test_b0_o26_eligible_preproposal_sources.py[fallback-buy]` 将合成弃权形成的 A1 `FALLBACK` 提案交给受保护的原 BUY 和 O15 入口。核对风险判定、原准入与成交账本、真实提交响应丢失后的执行和结算恢复，以及结算后 Q48 仍引用同一份 `ABSTAINED/USABLE` 证据。
  - `test_b0_o26_eligible_preproposal_sources.py[fallback-a2-buy]` 以同一合成弃权来源生成 A2 `FALLBACK`。用 A2 自己的提案、风险判定和 Q65 绑定执行原 BUY 与 O15，并验证实际提交响应丢失后能恢复账本、原 Job 与结算后检查点。
  - `test_b0_o26_eligible_preproposal_sources.py[assessed-buy]` 选择混合提案中已评估的 A1 BUY，经原公开入口提交准入和成交，并用原 Q21 接续 O15。分别丢弃两次实际提交确认，通过独立连接恢复原结果和完成回执。结算后验证 Q48 的 `USABLE`、证据身份及行摘要与封存 Q65 和原编码一致。
  - `test_b0_o26_eligible_preproposal_sources.py[costed-buy]` 用同一混合批两份 O01/Q31 研究输入和合成 Q52/Q86 最大扣费证据，验证两次原 O23 分摊提交在确认丢失后恢复，Q87 头为 2，随后原 Q0 BUY 经 O15 完成结算和原 Job 恢复。
  - `test_b0_o26_eligible_preproposal_sources.py[costed-buy-sell]` 在同一合成批验证 Q0、A1 BUY、三臂同窗 SELL、A2 零增量 CAP 和两笔 O23 分摊。两笔原 Q21 在同一开盘前经独立应用和 SYSTEM 事务确认，到期后由原 O15 分别结算并恢复实际提交确认丢失。两条结算回执在共同知识头推进后仍可读回，O44 保持在 Q15 CAS 之前。SELL 核对开仓 Q74 前驱和所选 LOT 字节，A2 CAP 覆盖整笔回滚与确认丢失后的跨连接重放。 同一批次由 SYSTEM 使用原 O15、SELL、CAP 和 O49 验证器冻结 C13，独立读回 18 条事件、六个终态投影和一份不合格单元清单，再模拟提交确认丢失并核对原回执和经济行。 随后以该 C13 和原 O49 证据推进三个 Q12，用原 QPOP 封存 Q10。整笔回滚与 ACK 丢失恢复覆盖原生人口根和回执。原 O43 从同批两笔 O23 分摊封存 Q70/Q71 和 Q88，独立回读两笔各 100 的合成最大成本。 使用同一人口根和 O43 截点原子写入三臂 Q85、Q54/Q55 及六份 Q76。独立核对账本、期末估值、收益、回撤、换手、敞口、费用和提交确认恢复。A2 CAP 的 ADMISSION 位于第 2 笔经济提交，Q76 绑定包含后续 SELL 的第 4 笔 Q85；独立复算回执 UUID 和摘要。缺参考价的单元沿同一 Q85 写入三臂 Q56 和三个不可比较 Q58，复核原 Q48、Q13 两个清单根及 ACK 丢失重放。 合格单元经原 O36 从终态 Q76 生成六条 Q56，独立计算 BUY、SELL 与零增量 CAP，并核对原 O38 的六组同单位差值。原 O41 从同一批准网格生成两个前瞻收益，原 O37 复核标签与共享基准。独立连接验证提交前不可见、确认丢失后的精确重放，以及不合格单元无前瞻收益和评估标签。 原 O39 写出十六项 Q59，并以原生 Q76 和减仓谱系核对 REJECT 避损分母为零。原 O33 发布同一 Q53，独立连接重算七个封存根并验证真实提交后的确认丢失恢复。应用角色仅在封存后看到本租户六个结果视图。 评估入口在原 Q53 封存前拒绝执行，并在 Q12 锁冲突时返回可重试错误。同一事务推进三个 Q12 和 Q10 至 EVALUATED。独立连接复算三个迁移摘要及总根，核对实际提交确认丢失后的物理版本和零写入重放。 同批 O42 V2 以原 P09 时钟复核两笔 O15、三笔 SELL T0、A2 CAP 和 O49 终态，从原 Q53 封存 Q68/Q72。独立连接核对八条结算知识事件、Q55/Q56/Q58/Q59 和两笔 MAX/UNAVAILABLE 账单来源，复算全部封存摘要与 P09 恢复指标，并验证真实提交确认丢失后的跨连接精确回执、物理版本和原经济行。 在 Q53 创建前，两类受限登录分别批准原账本门槛和发布范围，并核对原生 O08 的完整 Q09 封存回执。Q60/Q69 以首条不可得账单匹配 REQUIRE_ACTUAL_ALWAYS，验证原子回滚、外键和真实提交确认丢失。原应用读取简报后，按操作者、操作键和 Q60/Q68 精确键验证持久确认及跨租户拒绝。 封存 Q68 的原生 E02 证据读取还与已发布 Q69 的完整前缀和 Q60 结论逐项核对。
  - `test_b0_o26_eligible_preproposal_sources.py[peer-cap]` 覆盖同一混合提案的 A2 零增量 CAP 和 A1/A2 的实际减仓成员。先用原 lease 验证 Q48 证据、O28 准入及数量和费用预留，独立读回确认探针整笔回滚。再由原公开入口实际提交两笔 SELL，验证原 Q65 证据在 Q48 终态保留、正费用及分录正确、ACK 丢失后跨连接重放并完成原 Job。
  - `test_b0_o26_eligible_preproposal_sources.py[authorized-buy]` 用实际混合 Q0 BUY 成员和独立批准的 G02 开仓资金执行原组合 BUY。按封存的 R21 参考价锁定准入上限，核对真实准入、成交和 T+1 义务。实际提交后丢失确认，由原运行时恢复相同效果和未改写的经济行，再完成原 Job。
  - `test_b0_o26_eligible_preproposal_sources.py[member-buy]` 用实际混合提案的 BUY 成员通过原应用角色签发并领取，再用原组合 BUY 配置调用公开入口。核对单行人口读取拒绝，及独立连接读回的原经济行、订单、检查点和结算义务仍与调用前相同。
  - `test_b0_o26_eligible_preproposal_sources.py[member-sell]` 使用同一混合提案的 SELL 成员、原 v6 领取、同一 G02 资金工件和开仓时钟。经原公开入口锁定组合、选中原开仓批次并进入 O28。在原资金来源授权守卫失败后，通过独立连接核对订单、预留、账本和检查点的整笔回滚。
  - `test_b0_o26_eligible_preproposal_sources.py[fallback-outcome]` 在原混合买卖链中保留 A1/A2 SELL 的弃权回退。验证 Q61 回退原因、Q56 的真实费后收益、Q58 精确配对与 O33 同截点的封存，并从 Q60 读回同一回退身份和费后收益。弃权在 Q57 为不适用，Q59 分别核对覆盖、弃权和实际收益统计。
  - `test_b0_o26_eligible_preproposal_sources.py[fallback-buy-outcome]` 对同一合成批执行三臂 BUY 和 SELL。A1/A2 BUY 经原 O15 完成结算，并保留 Q61 的弃权回退原因。共同截点独立复核六份 Q76、Q56 中两条 100,000 ppm 的回退收益、三组同单位 BUY 的 Q58 及 Q59 弃权统计。Q68/Q72 核对三笔原义务的十二条知识事件，Q60 披露同一回退结果，并验证应用确认在实际提交响应丢失后可重放。
  - `test_b0_o26_eligible_preproposal_sources.py[rejected-buy-outcome]` 从真实提交的合成 C1 空对象得到原模式拒绝，持久化原生 Q34/Q39。A1/A2 按 `OUTPUT_REJECTED` 回退到基准 BUY，使用原成交、O15 和费用写入。Q56/Q58 保留真实回退收益及比较，Q59 核对覆盖、标签及弃权人口，Q60 保留回退结果、两条待定账单及可重放的应用与会话确认。
  - `test_b0_o26_eligible_preproposal_sources.py[citation-rejected-buy-outcome]` 从空隔离 PostgreSQL 运行独立研究安装命令，复用其 O15 SYSTEM 授权和研究例程。真实 `platform worker --queue shadow-research` 子进程自动入队并完成两个已提交 O01 的研究续接，再依两条原生终态回执驱动后续提案。有效 REJECT 结论经原生封存进入 SELL，单条引用摘要错误 `assessment_citation_invalid` 进入 BUY 回退链。 三笔 BUY 和三笔 SELL 都由真实 `shadow-execution` 子进程领取和完成。逐笔核对 Job 字节、Q74、原效果及流水，复核 SELL 费用、现金与检查点。同一个真实 `platform worker --queue shadow-settlement` 进程从三笔未入队的 Q21 自动入队，使用独立 SYSTEM 在合成开盘前完成确认，到期后领取并结算。独立连接逐笔核对确认时间、Q77 唯一性以及 Job 回执与原账本字节。随后核对同一截点的收益比较、待定费用，以及丢失提交响应后的应用与会话确认重放。
  - `test_b0_o26_eligible_preproposal_sources.py[citation-rejected-buy-outcome-actual-v9]` 在同一合成 CLI 已装库复用真实 Worker、原 SELL 和独立 BUY 回退。逐调用核对估算 4 到实付 3 的原生账单与预算变化，沿 Q86/Q87、同截点收益和两条实付证据发布原 V9。关闭已用连接池后，以独立只读事务核对同一 Q53/Q68/Q69 和普通确认、签名确认及三种签名决策。
  - `test_b0_o26_eligible_preproposal_sources.py[fallback-sell]` 在 A1/A2 分别通过各自的封存弃权提案执行原 SELL。先回滚准入探针，核对数量与费用预留及原 LOT 前驱，再实际提交成交，验证正费用、原账本、原 Job 和提交响应丢失恢复。终态 Q48 保留各臂原有的 `ABSTAINED/USABLE` 证据。
  - `test_b0_o26_eligible_preproposal_sources.py[authorized-sell]` 共装新版混合 BUY 后使用原 SELL 配置，由独立审核角色批准同一合成资金，核对原三臂开仓计划，再用原公开入口完成混合 Q0 SELL 准入和 T0 成交。验证原生费用、过账、Q48、Q74 前驱，以及真实 COMMIT 确认丢失后由新连接重放并完成原 Job。应用角色直接改写 Q48 和 LOT 仍被拒绝。
  - `test_b0_staged_sell_admission_legacy_after_t0.py` 共装新旧 SELL 配置后，用原入口验证旧配置的准入回执、预留和重放字节。
  - `test_b0_shadow_execution_issue.py` 核对同事务入队、签发与配置绑定。独立 Worker 在提交前两次领取不到目标 Job，提交后领取一次。回归覆盖签发拒绝回滚、同请求并发和真实提交 ACK 丢失恢复。 同一混合提案的成员签发用例由真实应用身份分别签发 BUY 和 SELL。Job 请求 UUID 承诺明确的 Q41/Q42 和方向，原 Job、事件、签发、配置和成员绑定共用同一提交。拒绝旧入口签发的无成员请求、方向错误及同 nonce 串接兄弟行。实际提交确认丢失后由新连接恢复，并使用各自原生 Job lease 核对准确执行槽。
  - `test_b0_staged_buy_combined_legacy_after_sell_t0.py` 核对共装前签发的旧组合 BUY 经专用 Worker 完成原 ADMISSION、FILL、账本和待结算 Q21，普通作业仍由普通队列领取。
  - `test_b0_buy_fill_review_same_cut.py` 在同一库预装模拟、研究和结算权限，以公开 v6 的同一笔 Q0 合成 BUY 和原 O15 结算为输入。原生 O33 与合成成本父链在同一 RR 事务记录截点。按实际账本时间和封存报价计算收益、回撤、换手、敞口及费用。真实提交后丢失人工确认 ACK，独立只读事务核对原账本、指标、账单和人工确认。对照臂、前向结果和最终派生封存使用显式夹具。
  - `test_b0_common_outcome_cut.py` 验证 SYSTEM 在原 P1 上写入不可变三臂截点，覆盖 O15 并发提交导致 RR 重试、ACK 丢失后按历史前缀恢复、Q74 前像及缺分录拒绝，以及零交易经济头保留上次账本尾项。
  - `test_b0_o10_buy_veto_population.py` 以同批受保护 BUY、P09 时钟见证下的原 O15、原 O11 和两条 VETO 驱动 O10 与 O09。将同一 REJECT 调用的合成实付经原 O43 绑定到三臂 Q85、Q54/Q55 和 Q76，再核对原生 Q53 的七个封存根。SYSTEM 以封存 Q53 和三臂 Q56 的清单在同一事务推进 Q12/Q10 至 `EVALUATED`，覆盖未封存拒绝、Q48 锁竞争、提交确认丢失及封存 Q53 的完整键只读恢复。原应用封存视图仍可读取已发布结果。隔离夹具短暂注入并恢复一条合成分录差额，经 O47/O45 留存事故。随后从同批 Q53 封存 O42 Q68/Q72，发布 Q69/Q60 并经受限应用写入持久人工确认。验证真实提交后丢失 ACK、独立回读及精确重放。在同一份包含原 O15 成功结算和实付证据的简报上，再验证合成签名的独立签发与应用动作各自在真实提交丢失 ACK 后恢复。
  - `test_b0_o10_buy_veto_population.py::test_o10_o09_signed_settled_actual_after_research_cli` 用公开研究 CLI 安装的同一隔离 PostgreSQL 库执行受限应用 O15 结算、实际账单和原生简报发布。通过新建只读连接核对数据库 OID、五个原例程定义、同一评估的唯一 Q53/Q68/Q69，以及原 Q60 的签名 ACK 和三种决策。原隔离装配节点 `test_o10_o09_buy_veto_population_replays_one_actual_commit` 继续覆盖同一业务流程。
  - `test_b0_held_inception_mark.py` 验证同期收盘保留原行为、缺同期收盘时使用期初前已发布的最近批准收盘，以及迟发报价触发整个共同截点事务回滚。
  - `test_b0_o11_buy_veto_batch.py` 以受保护 BUY、原 O15 和两条 VETO 的实际终态调用 SYSTEM O11。缺槽拒绝并全笔回滚，齐全时追加九条 Q61、三个 Q62，再分两步关闭和冻结 Q13。检查终态时钟、旧 C9 共装拒绝、提交确认丢失后独立重放。
  - `test_b0_protected_shared_outcome_cut.py` 用合成 BUY 前史、原 O15 结算和受保护 SELL Job 冻结两个 Q12，对照臂仅开仓。两条 NO_SEND 经原 O43 封存成本。零交易费和费用余款两组从真实 SYSTEM 入口同事务写入三臂 Q85/Q54/Q55 及 BUY 头 4、SELL T0 头 6 的 Q76。独立连接复算账本、批准收盘点、指标和回执摘要，核对 Q48 锁冲突回滚、历史重放及拒绝跨事务补写。
  - `test_b0_common_outcome_cash_valuation.py` 验证 O34 在原 O33 截点事务内从开仓账本及现金投影写入 Q54，以及丢失提交确认后按历史账本恢复并拒绝跨事务首次补写。
  - `test_b0_common_outcome_mark_grid.py` 校验同一 Q53 的独立审批、原 Q04/Q02 收盘价和同币种无公司行动范围，覆盖错摘要、缺失或重复报价及迟发拒绝。
  - `test_b0_common_outcome_calendar_grid.py` 将独立审核的逐日收盘或休市日历与原开盘工件、附带日历序号的报价和同一 Q53 网格比对，验证漏日、漏报价、错时和未经审批的账本序号选择规则均被拒绝。
  - `test_b0_common_outcome_held_valuation.py` 从公开 BUY 及原 O15 账本写入持仓 Q54，确认待结算数量仅计一次，并在结算后按原截点重放。
  - `test_b0_portfolio_outcome_cash.py` 验证从原生开仓到 Q53 实际估值时点的现金 Q55、同一 Q70/Q71 的逐臂费用、晚起点拒绝及首次写入 ACK 丢失后由 O33 的只重验入口恢复。
  - `test_b0_portfolio_outcome_held.py` 从获批的同截面日历、原 BUY/O15 开仓与逐笔成交父链及 Q70/Q71 推导持仓 Q55。逐点按 Q74 选择完整账本前缀，期末覆盖无交易的 Q85 头，独立对照六项整数结果与峰值回撤。O33 只重验入口对照留存 Q54/Q55，并验证缺行时不会补写。
  - `test_b0_outcome_source_fence.py` 在 Q12 物化前安装 O33 来源守卫，验证原 Q10 版本不变，并确认并发来源提交触发陈旧 RR 重试。
  - `test_b0_eligible_outcome_publication.py` 将公开 BUY/O15、两臂原生否决、完整估值日历、正向 Q67 与原生 Q56–Q59 接入最终封存。资格推进沿原 C12 守卫使用合成 CAS 夹具，QPOP 原样复算。
  - `test_b0_common_outcome_publication.py` 用原三臂现金开仓、O26/O49/O10 和 O36/O39 实际封存七个根。覆盖独立根复算、ACK 丢失恢复、封存前后应用视图及禁止修改。
  - `test_b0_common_outcome_final.py` 在原 P1 上核验共同截面的完整集合。公开 Q0 BUY/O15 和 A1/A2 零增量写入同一原生三臂截点；原生 Q76 和 Q67 驱动三臂 Q56 以及 Q58 固定配对，Q67 和 Q34/Q37 驱动 Q57，最终检查逐条复算 Q67。验证标签 ACK 丢失恢复、陈旧 RR 重试、共享分母、置信度输入摘要偏离以及完整遗漏经验成功率指标族的拒绝。旧夹具缺少原生组合复验器，最终仍为 `CUT_SEALED`。
  - `test_b0_common_outcome_coverage.py` 检查同一 Q39 分母产生的原生覆盖率、弃权率，涵盖独立摘要复算、提交 ACK 丢失恢复及缺少分母拒绝。
  - `test_b0_common_outcome_pairs.py` 验证三个固定方向的 Q58、显式缺失状态、有符号差值、第三笔写入触发整体回滚和提交 ACK 丢失恢复。
  - `test_b0_common_outcome_confidence.py` 从原生 Q57 验证截面前审批的两桶分区、逐决策空桶、加权误差、整数边界和独立连接重放。
  - `test_b0_common_outcome_empirical.py` 以同一审批区间核对逐决策 Q56 经验成功率、空分母、迟到绑定和精确提交重放。
  - `test_b0_common_outcome_reject_avoided_loss.py` 核验 Q58 的 REJECT 避损只使用本单元的原生 VETO 父链，覆盖空分母、并列胜出、来源漂移和 ACK 恢复。
  - `test_b0_calibration_confidence_policy.py` 在实际冻结 Q09 验证器下核对独立审批、连续完整分区、审批时间和语义摘要。
  - `test_b0_calibration_interval_policy.py` 验证截面前审批的有符号 PPM 正确性区间和各决策经验成功区间，复用冻结 Q09 验证器。
  - `test_b0_brief_settlement_knowledge_cut.py` 从真实 BUY/T+1 读取 Q78/Q75 历史，校验结算前开放、结算后关闭及原截点的精确重放。
  - `test_b0_brief_settlement_recovery_prefix.py` 从真实 O15 与原生编解码器回滚向量保留首终态和两种原始时间，校验旧截点、首次失败、反转与时间或时限漂移拒绝。
  - `test_b0_o15_terminal_clock_proof.py` 通过实际原 O15 的 Q75/Q78 与独立账本核对终态生产时钟，保留不同的经济生效时间并识别 P09 时间等式不成立。
  - `test_b0_human_brief_billing_items.py` 按封存 Q70/Q71 重建费用来源，核对原 Q52/Q51 的 `UNAVAILABLE` 类型回显和只读重放。
  - `test_b0_human_brief_incident_genesis.py` 通过冻结编解码器校验 Q82/Q81 创世父链和 Q80 空集，拒绝缺失和伪造的头。
  - `test_b0_human_brief_outcome_items.py` 从原生 Q53 类型与对应来源投影六类 Q72 项，验证封存前不可用、缺源拒绝和只读行为。
  - `test_b0_human_brief_input_seal.py` 从原生封存 Q53 写入 Q68/Q72，复算父行、条目、清单和结算事件根。全不合格覆盖提交 ACK 丢失、陈旧事务重试、未完备封存拒绝及租户隔离。真实合成 BUY/O15 路径包含研究主张、不可用账单及可追溯的人工确认。
  - `test_b0_p09_o42_observation_clock.py` 校验新观察函数的精确封存父链、未来事故时刻拒绝和原 O15 终态来源拒绝。
  - `test_b0_p09_brief_input_seal.py` 验证原版与新 O42 共装、真实 Q82 锁后单时点取样、Q68/Q72 原子封存、摘要复算及实际提交 ACK 恢复。
  - `test_b0_p09_history_capacity.py` 验证独立审批、知识前缀枚举前容量、最大序号算术以及原截点读回。
  - `test_b0_p09_brief_recovery_metrics.py` 用封存 V2 截点、完整人口和冻结策略验证空历史、首次终态、微秒边界和向下取整成功率。
  - `test_human_decision_precedence.py` 核对原 E02 内核的输入类型、完整顺序及所有首匹配分支。
  - `test_b0_brief_precedence_evidence.py` 在 PostgreSQL 逐个对照 64 组 E02 输入，核对缺项和应用角色拒绝。原生 Q68 的组合收益阈值分别验证第 2、3 级选择及精确 Q72 来源，缺少读取器的选择器触发拒绝。
  - `test_b0_brief_precedence_publication.py` 使用原生 Q68 验证 Q60/Q69 四级首匹配、孤立追踪和不完整前缀回滚，以及发布和应用确认在真实提交响应丢失后的精确恢复。组合门槛分别覆盖校准缺失触发暂停和晋级条件不满足，并核对匹配追踪引用的 Q72 项目。混合批回归在同一隔离库装配 V9 与原账单暂停发布路径。
  - `test_b0_brief_precedence_publication.py -k promotion-met` 还使用独立合成登录签发绑定 Q60 的会话，验证应用确认与会话关联同事务、提交响应丢失后的重放、跨租户及错目标拒绝、已提交动作拒绝补挂，以及等待会话锁时的撤销。 同一用例也经合成签名验证服务和应用适配器复验签发与确认的 ACK 丢失，并核对精确声明摘要及变更声明的冲突拒绝。 同一用例验证撤销后通过应用只读核验原回执，并检查跨用户和普通应用确认隔离。默认混合买卖路径也使用同一验收入口。 签名动作覆盖接受影子建议、拒绝、暂缓、动作错配拒绝，以及普通确认试图占用已签发动作键时的提交回滚。
  - `test_b0_unit_outcome_deadline_failure.py` 用原 O15 到期事件及 C9 证据生成截点内的 Q76/Q56，核对失败臂保留在三组 Q58 配对内，并验证 Q56、Q53 的真实提交响应丢失恢复。Q68/Q72 绑定截点内的失败 Q76 与原 Q75/Q77，复算恢复指标，并通过 V5 验证 Q69/Q60 发布、应用确认恢复及三种合成人工签名决定。研究 CLI 变体从该命令安装的同一隔离库走完整链。
  - `test_b0_brief_aggregate_thresholds.py` 从封存的 Q09 与同一 Q68/Q72 读取 cohort、配对和校准门槛，验证完整总体、确定性来源摘要、显式缺失、停止或继续的原规则判定，以及应用角色权限。
  - `test_b0_p09_o15_terminal_integration.py` 验证同库旧终态重放、新 BUY 与终态时钟、实际提交 ACK 恢复、原账本和结算后的原生恢复指标。
  - `test_b0_o15_deadline_proof.py` 用真实模拟 BUY 和原 Q77 验证初代未领取结算。数据库行锁跨过原截止时间后才取样，并核对原队列到期记录、分派策略漂移拒绝和观测前后持久行一致。
  - `test_b0_o15_deadline_witness.py` 从同一持锁事务的原生到期源生成 Q21 后像、Q75 普通字段与 O02 失败见证预览。独立复算规范字节、摘要和 UUID，覆盖队列记录到期前后及 Q02、账本、知识链和 Job 未写入。
  - `test_b0_o15_deadline_commit.py` 经独立发布审核提交初代 Q0 到期失败，核对 Q02 FAILURE/TRACE、Q75/Q78、Q21/Q79 CAS 和 Q48 原生状态。验证提交 ACK 丢失后的同键读回、队列后续到期及孤立见证回滚。
  - `test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5.py` 从真实研究安装 CLI 启动独占 PG16.14，核对四项 F0 策略和原 O44/O15 正文。同库组合用例走原研究、模拟执行和结算 worker 的混排路径，使用原 SELL 留存字节从后继头重放经济、LOT、CASH 和 QUANTITY 四类回执，并装配截止入口、核对混排守卫继续生效。另一起库的短用例以两个合成租户验证旧目录签发拒绝和新签发首次提交。用新的物理连接恢复到期写入 ACK，复算 Q02 见证及 Q75/Q78 前后像，并核对原 Job 行原样。
  - 同文件的有费混排用例在真实研究 CLI 创建的独占库走原模拟执行和结算 worker，对同批六个槽使用共同账本截面核对收益、风险和成本。账单缺失时保留原成本口径并发布暂停决策，应用人工确认丢失后通过独立连接读回。原 SELL 留存字节需能从后继头重放四类 O44 回执。
  - `test_b0_staged_billing_cost_writers.py` 从合成 C1 的已提交用量调用 O31/O32，覆盖四次提交 ACK 丢失后的同键读回、单次 MAX 预算扣费、账单冲突零调整、早于 I/O 或上一代账单及晚于数据库写入时的拒绝，以及 `COMPLETE` 用量进入 MAX 路径时的拒绝和状态不变。
  - `test_b0_staged_o18_configured_pricing.py` 在隔离 PG16.14 共装原 Q24/Q25 护栏，以真实受限租户 LOGIN 封存合成 DRAFT。核对 C2 与 PostgreSQL 的规范价格字节、提交确认丢失后换连同键恢复、原 O32 查询的同价回读、过期且父已冻结的历史回读、跨租户和价格拼接拒绝及原 ACL。独立后端覆盖 Q24 状态冻结、Q25 同键与交叠行的实际锁等待，并验证原目录漂移时安装整体回滚。
  - `test_b0_staged_complete_estimate.py` 从已提交的合成 C1 和封存 Q25 核验五类费率，用独立 Decimal 计算检验 HALF_EVEN 的两个半值及超 HOLD 回退。覆盖 Q33 与 O32 预算、费用知识链同事务提交和回滚、ACK 丢失恢复、先到的 Q51 冲突按代补齐，以及 `UNAVAILABLE` 沿原 MAX 路径重放。
  - `test_b0_staged_billing_actual.py` 使用独立审核的合成账单和原生账本守卫，覆盖 O30 导入、O31 精确匹配 OBSERVED 操作、O32 有符号差额及三步 ACK 丢失恢复。核对原估算和预约终态、零差额、超预算冻结、并发导入的歧义拒绝及晚到更正账单留存。遇到首代 UNAVAILABLE 或后继 CONFLICT 时，O31 返回 BILLING_STATUS_TERMINAL_REOPEN。独立导入的迟到发票可重放读回，原账单匹配、成本知识和预算历史不新增。 两条独立 O32 登录争用同一笔实付调整时，观察真实数据库锁等待，并分别验证首个事务提交与回滚。最终只保留一笔有符号差额，五类写入共享同一行级事务身份，随后同键重放不改行。 跨账期用例按 PostgreSQL 时钟在原期确认估算，在新期导入晚到发票，核对实付差额只记入调用绑定的原期，原预约、新期预算和估算历史保持原值。 原期关账后的减额保持 CLOSED，零差额不新增预算流水，超限实付使原期转 FROZEN。三种情况均覆盖 ACK 丢失恢复。
  - `test_b0_staged_cost_cuts.py` 以原生守卫验收 O23 分摊和 O43 两代封存。验证原估算与晚到实付各自的 Q88、Q70/Q71、正权重分摊和签名差额，覆盖提交 ACK 丢失、旧截点重放、Q87 锁占用重试和封存后子行拒绝。
  - `test_b0_p09_successive_cost_evaluations.py` 在原隔离夹具和真实研究 CLI 起库两条路径中，将独立提交的估算和实际费用截点接入同一市场窗口和三臂经济账本，核对 Q53/Q55 收益风险、Q72 费用来源和两份审核简报。覆盖合成到期失败、发布与应用 ACK 丢失恢复，以及同一主体在两个成本截面的独立签名动作、跨截面拒绝和旧动作冷读。 后继简报分别在签发和决定的原生 COMMIT 后强制退出测试进程，并用新进程按同一操作键重放。独立应用进程以只读入口核对原决定、时间、声明摘要和简报字节，确认每类持久记录只生成一次。
  - `test_b0_staged_primary_hold_bind.py` 在独占 PG16.14 通过真实 O18、typed B1 和受限租户 binder 写入 Q26–Q30。 安装时核对生产加载器生成的审批例程正文与 PostgreSQL 实际正文摘要。覆盖真实提交 ACK 丢失后换连恢复、原 R3 发行和发行后原绑定回读，以及两个独立领取争同一 Q12 的实际行锁和唯一提交，以及不同 Q12 单元竞争同一 Q26 剩余额度。另用普通 heartbeat 核对同 fence 的原领取与可续 attempt 时窗，等待真实 Job 截止及原 Q24 冻结提交，验证新绑定拒绝和存量绑定原样回读。单独运行 `python -m pytest --no-cov tests/integration/investment/test_b0_staged_primary_hold_bind.py`。
  - `test_b0_staged_primary_hold_bind_faults.py` 在同类隔离库逐一触发 Q27、Q28、Q26、Q29、Q30 的真实写后故障，核对完整回滚及提交前断连。用合成凭据核对服务端绑定参数及成功、拒绝日志的脱敏边界，并检查原 Q29 表授权、列授权和租户 RLS 策略及原外键触发器漂移时安装拒绝，以及同一预算主体的孤儿预约无法用改动后的摘要绕过，并验证私有 O19 的调用身份拒绝及零额写入。运行原生测试可执行 `python -m pytest --no-cov tests/integration/investment/test_b0_staged_primary_hold_bind.py tests/integration/investment/test_b0_staged_primary_hold_bind_faults.py tests/integration/investment/test_b0_staged_primary_hold_bind_terminal.py`。
  - `test_b0_staged_primary_hold_bind_terminal.py` 通过原 O20 关闭和原 O32 结算，将真实绑定的预约推进到零额释放终态，核对原领取回读的闭合拒绝与全量快照不变。
  - `test_b0_staged_o20_issue_send_authority.py` 在独占 PostgreSQL 内经受限 PostgresJobStore 签发一次合成 authority。独立核对原 FRAME 和角色权限、真实提交 ACK 丢失后的同键恢复、原父锁与额度时限、并发唯一性及事务内故障整体回滚。验收止于 ISSUED。
  - `test_b0_staged_o20_consume_dispatch_codec.py` 在独占 PostgreSQL 16.14 合成库加载私有 Q30 编码器，以冻结向量、原 Python 编码及数据库返回的 bytea 逐字节对照。只读用例覆盖原发行 FRAME 嵌套、空值、物理类型、完整预算边界、原目录与表计数不变及非 owner 登录拒绝。
  - `test_b0_staged_no_send_cost.py` 通过应用角色取消已领取的合成 Job，再由两个独立 SYSTEM 登录执行 O20 未签发关闭和 O32 零费用释放。验证同一事务提前释放回滚、两次提交 ACK 丢失恢复、O01 单独不能证明关闭及已提交发送结果的拒绝。持锁测试观察 O32 等待 Q87 时 O01 仍被同一 Job 阻塞。旧 Q88 截点和后续 Q70/Q71 零费用人口均可独立核对。
  - `test_b0_staged_late_no_send.py` 在隔离库并装 O01 迟到入库保护，按已提交的 Q30 重建 C1 无发送证据及空收据集。原 O01 拒绝矛盾结果和证明偏离，接受正确回调。SYSTEM 写入 Q31 审计并独立复算零计数摘要，O01、Q31 与原 O32 回执均可重放。安装前已有迟到结果时，候选 DDL 整体回滚。
  - `test_b0_staged_late_no_send.py[native-o01-and-cancel-binding]` 从原 O01 无发送回执、O32 零费用和 Q31 取消记录生成 Q34、Q39。重验真实 Q29 绑定的合成调用意图原字节与各父键，独立复算摘要，确认 A1/A2 共享 `NO_USABLE_RESULT/AUDIT_ONLY_CANCELLED` 且 Q37 为空。覆盖缺少 Q31、意图摘要错误、跨租户和应用角色拒绝、整笔回滚、实际提交确认丢失、新连接重放及原 O29 父链读取。
  - `test_b0_p09_deadline_observation.py` 从合成 BUY、原 Q77 确认和真实委托生成早期 Q76/Q56。提交到期失败后恢复委托 ACK，并由另一 SYSTEM 登录封存 Q68/Q72。测试覆盖 V5 继续影子评估，以及实际账单缺失或合成账单冲突时 V6 的序号 0 暂停。O31/O32 分别在 MAX 和 COMPLETE 估算用例写入 `PENDING → CONFLICT`。估算用例复核 Q33、Q88 选中的 Q52、Q71 分摊和同一 Q53 的三臂费用。发布、人工确认及共装后的既有 V5 简报均可重放。
  - `test_b0_p09_human_brief_publication.py` 用合成 BUY、O15 和 Q84/O45 验证事故暂停简报。账本恢复精确回放后，Q69/Q60 原子发布同一封存截点的收益、风险、费用和 P09 恢复证据，覆盖独立审核、应用读回及两次提交 ACK 丢失恢复。
  - `test_b0_human_brief_assessment_claim_items.py` 验证仅引用完整证据链的评估主张、无 eligible 的可证明空集及合法评估状态推进后的同截点重读。
  - `test_b0_human_brief_incident_items.py` 从合成 Q80/Q81 追加验证历史截点、原始摘要链、并发冲突和拒绝异常来源。
  - `test_b0_human_brief_pause_trace.py` 从已封存 Q68/Q72 导出可证实的暂停首因，覆盖事故优先级、条目偏离和旧截点重放。
  - `test_b0_human_brief_threshold_pause.py` 验证独立审核后按实际 STOP 阈值原子写入 Q69/Q60，绑定全部观察结果并精确确认简报，覆盖缺审、事故优先、孤立 trace 回滚及应用适配器跨连接恢复提交 ACK，拒绝自动提交和客户端参数插值。
  - `test_b0_human_brief_threshold_pause_witness.py` 在独立审核的账本截面上派生原生阈值暂停证据，保留全部观察结果，验证事故优先、未审核拒绝及只读重放。
  - `test_b0_human_brief_policy.py` 绑定全量 Q09 规范策略和简报正文，验证两类已支持的阈值来源及拒绝越界选择器。
  - `test_b0_human_brief_continuation_items.py` 从原 BUY/O15 终态与 Q76 回执核对经证明的续办空集，保留 Q79 与原 Q48 的锁顺序。
  - `test_b0_brief_pending_checkpoint_observation.py` 验证隔离待结算回执及内部开放续办投影，原 O15 结算后从旧 Q78 精确回读。
  - `test_b0_settlement_delegation.py` 在隔离 PostgreSQL 复核原 Q77 确认、持久委托与直接 A2 结算。启用冻结 P2a 物理守卫和延迟证据校验，共装 P09 后验证 Q48 首次委托时间与 Q75/Q78 结算取样，以及真实经济提交丢失 ACK 后恢复同一回执。
  - `test_b0_human_brief_open_settlement.py` 将真实合成 BUY、委托 Q48/Q76、Q56 显式缺失、三臂比较及开放结算条目接入 Q68；覆盖 P2a 物理守卫启用时原 O15 在首次 Q68 前后结算、从封存 Q68 复算恢复证据、旧截点只读重放和拒绝条目摘要漂移。新版观察使用新时点计算账龄，复用同一 Q76，结算后的重放保留首次封存时点。
  - `test_b0_ledger_integrity_t1_source.py` 用原结算效果及分录合同复算 T1 账本来源，在回滚夹具中识别失衡和缺行。
  - `test_b0_ledger_integrity_t1_publication.py` 经专用 owner 写入已证实的分录失衡 Q84，恢复原分录后仍可按原字节重放回执。
  - `test_b0_staged_ledger_safety_incident.py` 使用原生 Q84 写入 Q80/Q81 并更新 Q82，核验原延迟守卫、跨租户拒绝和 Q68/Q72 消费。
  - `test_b0_human_brief_bounded_pause.py` 用独立审核绑定 Q69/Q60 原子发布。应用经原授权链确认完整 Q60 身份，验证丢失提交确认后的恢复。
  - `test_b0_human_brief_eligible_pause.py` 以独立门槛审核和发布审核验证原生结算失衡触发暂停，绑定 Q84/Q80/Q69/Q60 与同截点规范证据，从封存 Q68 读取原始简报并验收精确确认。覆盖发布及确认的提交 ACK 恢复、只读重复读取、跨租户和等待期间撤权。
  - `test_b0_human_session_provenance.py` 核验已有应用令牌的确认边界与私有真人会话入口，验证可信签发源缺失时拒绝且无副作用。
  - `test_b0_human_brief_eligible_evidence.py` 以封存 Q68 复算三臂结果、同口径账单和有引用主张，消费原生事故证据并拒绝声明正文漂移。该入口只生成规范化证据字节。
  - `test_b0_human_brief_external_gate.py` 以独立审批绑定三臂账本截面回读的单个门槛候选，拒绝未授权或偏离的来源。
  - `test_b0_common_forward_present.py` 从同一 Q53 的四个获批收盘报价生成原生 Q67，核对标的、基准及超额收益和提交 ACK 丢失后的精确读回。
  - `test_b0_assessment_positive_outcome.py` 经 SYSTEM 的 O41 入口将原生 Q67 接入同截面 Q57 与 O39。用实际合成 BUY/O15 和 PRIMARY REJECT 核对预备案区间、单个非空置信度桶、加权误差及整笔提交 ACK 丢失后在新连接重放。
  - `test_b0_common_forward_endpoint_proof.py` 在保留的市场工件和共同截面上核对标的及基准的四个原始报价端点，包括原始字节、时间、重复和权限拒绝。
  - `test_b0_staged_o15_research_owner_coinstall.py` 验证原研究 ARC 和原 O15 在同一共享 owner 策略下工作，保留模拟 Job 行锁，并拒绝 owner Job 更新、跨租户、错误领取和缺少确认回执的结算。
  - `test_b0_f0_retained_0006.py` 对照同库原生 0006 的物理目录。验证原 0007 逆迁移在有研究记录时整体回滚，在空证据表条件下精确恢复 0006 目录并保留已有公司数据。核对由可信 0007 边界派生的 0006 回执逐字节可重建，并覆盖版本、列、例程、RLS 和索引偏离。
  - `test_b0_f0_alembic_retire_0006.py` 验证受保护的 0010→0006 回退在同一事务切换三次版本，持久回执绑定两份原历史边界。覆盖独立连接恢复提交 ACK、错误目标拒绝以及原 0007 证据检查触发的全量回滚。
  - `test_b0_buy_fill_t1_plan.py` 在真实合成 ADMISSION 后构造原生 Q46/Q17 和实际 LOT 回执，独立核对 T+1 Job 指纹。用同一保存点调用未改的 O14 首段和 O15 建立 Q21/Q75/Q78，核对原摘要后回滚。
  - `test_b0_shadow_policy_full34.py` 核对阈值 v3、语义摘要 v4 和矩阵归档的 SHA-256，在原 395 上安装所选例程并核对目录摘要。重跑冻结的一个正例及 26 个拒绝用例，再从独立事务读取非零费率的合成 Q09，同步核对策略、阈值摘要和原 R19。原 368 对缺少有序策略父来源的行仍返回预期拒绝。
  - `test_b0_genesis8_q09.py` 在独占 PG16.14 上按 SHA-256 固定的原 575 和发布器归档安装管理员入口。独立后端验证实际发布的八份 Q02 及零写入重放，沿完整父键按序读回，对持久化 Q09 执行语义匹配。另一个经原入口实际发布的 1 ppm 滑点偏移组被拒绝。原 368 仍返回未绑定的来源拒绝。Q09 使用合成夹具落库。
  - `test_b0_staged_o08_policy_seal.py` 留存原生 Genesis8 的八份 Q02，独立审批合成聚合及直接父工件后由 SYSTEM 在原守卫下封存 Q09。覆盖权重根和证券错配、权限、旧快照重试、回滚，以及真实提交后丢失 ACK 的逐行恢复。聚合和直接父工件由合成夹具构造。
  - `test_b0_shadow_o16_prerequisite_install.py` 在独占 PG16.14 先运行原研究安装命令，再运行 O16 前置安装 CLI。覆盖空库、部分目录、原 O15/O44 执行配置漂移、Q09 RLS 关闭、迁移锁争用和私有 writer 成员越权拒绝，以及同版安装重入与原目录保持。原 Genesis8、独立 O02/O08 审批登录和 SYSTEM 分别发布与封存八件合成来源及 Q09，由新连接核对 W01/QP、持久回执和重放。用实际 Q11–Q14 相位守卫核验合成 C13 父键、版本转换和双根。
  - `test_b0_shadow_r21_cohort_approval.py` 在独占 PG16.14 依次运行原研究、P1 和独立 R21 审批安装 CLI，确认填充配置、v6 请求绑定触发器与 O16 发布权限未启用。以原 Genesis8、O02/O08 和 C13 物化三件合成成员，受限审核登录分别提交估值与前收盘审核。独立只读回读验证两个参考价格（包括合法零值）、完整缺价、原批准时间和零写重放。用例覆盖租户、角色、实际行情和回执字节漂移、错槽、错误覆盖、错误事务隔离及安装权限漂移拒绝。
  - `test_b0_shadow_o16_q0_owner.py` 在独占 PG16.14 从实际 R21 审批安装原 Q0 owner。原发布者发行和激活两代配置，逐个批准实际来源闭包，由独立连接核对原 Q02 回执和 v6 请求绑定。覆盖未审核 R21、旧请求、部分目录、篡改安装摘要、错误档案、越权和旧激活版本拒绝。原执行在缺 producer 时拒绝，经济行保持原值。
  - `test_b0_shadow_o16_cohort_runtime.py` 在独占 PG16.14 从真实 R21 审批和 Q0 已激活配置进入 O16 产品入口，核对三臂 Q02/Q22/Q23 与原发行字节。覆盖单合格、单合格加缺价和三成员 BUY/SELL/HOLD，实际 A2 末行拒绝时的原子回滚，以及 COMMIT 确认丢失后的跨连接恢复。
  - `test_b0_shadow_o16_mixed_overlay.py` 用独占 PG16.14 的真实 APP 登录验证经济写入门。独立管理事务和应用事务分别先取锁，以实际阻塞 PID 核对顺序，并验证绑定 APP 无法把同一租户恢复为活跃。
  - `test_b0_shadow_o16_mixed_runtime_chain.py` 在同一隔离 PG16.14 安装 D.2，通过原 Q0 CLI 发行并激活合成配置，再由真实审核登录批准三臂共同的 G02 资金。用 O16 CLI 物化六件 Q02 工件、三个 Q22 批次和九条 Q23 分配，核对独立读回与原经济头。
  - `test_b0_staged_o02_o08_publication.py` 由独立审核人审批六件合成工件的原始字节，在专用事务中经原 Q02 守卫逐件推进 `CREATED → VERIFIED → SEALED`。验证整组回滚、同键竞争、提交 ACK 丢失后的零写入重放，以及后续独立审批后由原 O08 封存同一批物理来源上的 Q09。
  - `test_b0_native_o08_buy_initial_parents.py` 在同一隔离 PG16.14 装入受保护 BUY 和 Genesis8 私有读取器。共装前签发的合成 BUY 经真实 Job Store 领取，原公开 ADMISSION 成功执行并重放。新 Q10 与 Q12 通过三个原物理外键绑定 O08 已封存的同一条 Q09。第二连接核对整行及物理版本，并验证错误策略身份、币种、组件费率和原普通来源路径的拒绝。
  - `test_b0_native_o08_protected_buy_execution.py` 用新合成 USD Genesis8 注册、原生 O02/O08 和同一批准报价首次写入 Q03/Q04/Q10/Q12/Q22。原公开组合 BUY 与专用到期 O15 对同一 Q21 分别覆盖真实提交丢失 ACK、独立连接精确恢复和原账本读回。核对原公开部署摘要、Q09 整行和物理版本，以及 O44 在 Q15 CAS 前的顺序。 `real-cli` 用例从独立安装的空库运行真实 `shadow-execution`，核对单次领取、完成回执与 Q74、效果和流水引用，再由真实 `shadow-settlement` 自动入队、确认并结算同一 Q21。
  - `test_b0_native_o08_assessed_buy_veto.py` 在 Q12 首次写入前用原 Q07/Q08 守卫锁定草稿、写入精确合成资金工件成员并封存，验证封存后拒绝改写和追加。再将同一封存 Q09、实际组合 BUY 和到期 O15 结算接入三臂总体，核对 O43 实际费用、原 O33 共同评价、V4 简报及应用 ACK 恢复。评估和终态均沿实际 Q12 回读相同证据，另核对原 BUY 部署摘要和 Q07/Q08、Q09 的物理版本。
  - 同文件的 M1 用例在真实 `0008` 上安装冻结的 B0 父链和 BUY，再以原 Alembic 升级至 M1 `0018`。真实合成 V1 捕获经归档复验、S3 提交 ACK 恢复，成为同证券的 Q12 首次证据。评估从实际行重算 S1/S2，人工 ACK 后对照证据全行和物理版本。共装核对 B0 的四个 `ALWAYS` 守卫、原编解码器权限和 BUY 部署摘要。测试通过独立 M1 子进程使用冻结来源。该子进程脚本在 M1 项目环境中单独运行 Pyright。若当前虚拟环境缺少 M1 已声明依赖，可用 `DAYU_M1_TEST_DEPENDENCIES` 指向隔离依赖目录。
  - `test_b0_native_o08_assessed_buy_veto.py::test_native_m1_research_worker_drives_peer_veto_and_signed_actual` 以同库真实 M1 封存证据和合成模型返回启动公开研究续接 Worker。持久 VALIDATED REJECT 驱动 A1/A2 的确定性 VETO，Q40/Q41/Q42 仍经原测试投影，原 O28 关闭零增量。Q0 独立成交并走原 O15。新只读连接核对同库 OID、同一研究调用的实际账单及原 Q60 签名恢复。
  - `test_b0_shadow_human_review_action.py` 以真实应用角色和合成 IAM 记录固定确认动作，绑定 Q68 全键。覆盖提交后确认丢失、独立读回、幂等冲突、直接写拒绝及锁等待期间撤权。用例覆盖应用主体认证。
  - `test_b0_human_review_same_cut.py` 在原 O15 提交结算后，将三臂指标和冻结守卫核验的零调用成本接到同一 Q68/Q72，再通过应用角色提交确认。独立连接在 ACK 丢失后读回同一身份、时间、Q55 指标和 Q85 账本截面。Q53/Q68 封存及 A1/A2 缺失状态由合成夹具构造。
  - `test_b0_same_cut_portfolio_metrics.py` 通过原 Q74 历史截面读取成交、账本与费用，再用合成估值调用原组合指标计算核。从 Q10/Q11 实库读取三臂和共享池权重，用独立 SQL 核对非零模型费用分摊。仅本臂份额计入 Q0 指标，后续原 O15 结算后历史截面的结果一致。费用金额和收件方身份字节由夹具提供。
  - `test_b0_cut_sealed_metrics_persistence.py` 以原 O15 的结算前 Q74 和原 Q70 零成本人口，在合成单臂 `CUT_SEALED` 夹具下持久化 Q85、Q54 和 Q55。冻结 Q70/Q71 守卫拒绝错误人口根。独立连接沿 Q53→Q70→Q88→Q86 重算请求、人口和成本摘要，在原 O15 后续结算后复验。Q88 身份由夹具提供。
  - `test_b0_nonempty_cost_knowledge.py` 验证原费用编解码器和 Q70/Q71 守卫接受单个 NO_SEND PRIMARY 的零金额分摊。两个持久 Q88 截点分别排除和纳入后续 Q52，篡改费用摘要使提交回滚。该用例用同一合成 `UNAVAILABLE` 操作复现 C1 和冻结计费 SQL 的摘要差异。部分费用行和身份由夹具提供。
  - `test_b0_three_arm_outcome_persistence.py` 在原 P1 上为 Q0/A1/A2 共用同一合成观察窗口和零调用成本集。原生账本尾项绑定三份 Q85，夹具将 Q53 从 `DRAFT` 切到 `CUT_SEALED`，再写入 Q54/Q55。独立连接复核跨臂父键拒绝及原 O15 后续结算后的历史读回。
  - `test_b0_three_arm_terminal_outcome.py` 在原 O15 结算后创建新的三臂 Q85。以原 Q66 核对 Q0 的 Q48 终态和同截面经济身份，拒绝更早序号，再持久化 Q76、Q56 和显式零来源 Q67，验证原生外键及独立读回。
  - `test_b0_o28_no_effect_runtime.py` 在原 P1 用 Q0 合成零增量 ADMISSION 写入 Q43、Q48、Q66。复用 O44 和原账本计划校验器，验证空计划、提交前后 11 组经济表行一致，并覆盖重算外层摘要后的 checkpoint 清单错接拒绝。行写入由夹具完成。
  - `test_b0_o28_research_parent.py` 在原 P1 上通过实际 JobStore 入队与领取，调用 B1 绑定 ARC，再验证合成 PRIMARY Q29 的 Q12、ARC、价格和预算保留父键。实际 O01 按同一 ARC sink 提交并独立读回。
    合成 Q31 使用已持久化的 Q29 和实际 O01 父键。独立连接核对结果字节；分别换用另一实际 Job 的 sink、信封摘要和错误结果摘要时，原生外键拒绝。Q31 由测试夹具写入，Q29 仍处于 `BOUND_HOLD_COMMITTED`。
  - `test_b0_native_assessment_lineage.py` 通过实际 JobStore、ARC 和 O01 提交并读回合成 C1 结果，再以原 `AgentAssessmentV1` 解析器核对独立读出的 Q07/Q08 来源。Q34/Q39 等研究行由夹具写入，实库验证评估与来源、风险引文、A1/A2 键、草稿拒绝，以及应用角色的 RLS 和直接写拒绝。
  - `test_b0_staged_assessment_rejection.py` 用受限 SYSTEM 入口从原 O01 物化 Q31，独立核对 C1 原结果字节和终态回执用量摘要。覆盖原 Job 取消、截止、锁重试和不同字节显示设置下的确认丢失重放。运行时仓储用原 O01/Q31 和同一快照的封存 Q07/Q08 调用原评估解析器，核对合法输出、正确引用、空对象、错误引用摘要和身份回显错误。应用角色、跨租户和错误调用摘要均无法读取源。隔离数据库另核对已支持的拒绝原因可驱动 Q34/Q39 原子写入和跨连接重放。
  - 同一用例组覆盖四种合法评估结论。受限写入重验解析重放摘要、引用及证据覆盖，从原父链派生并原子封存 Q34/Q37/Q38/Q39/Q63/Q64。独立连接核对所有引用、风险项、论点、回滚和实际提交确认丢失后的重放。缺少风险引用的评估无法凭正确摘要通过写入。
  - 原 Job 的结果续接从 Job 身份定位唯一 PRIMARY，依次调用原生 Q31、评估解析和受保护的 Q39 写入。用例分别在 Q31 和 Q39 实际提交后丢失确认并重跑同一入口。原 Job 在 Q31 与 Q39 之间取消时，保留已提交的 Q31，且不新增任一分支的评估证据与绑定。
  - `test_b0_shadow_research_continuation_worker.py` 通过原 JobService 和 PlatformWorker 从持久 O01 自动发现、入队并完成隔离研究续接，独立复核两类评估的终态回执。经 `AgentRunOutcomeSink` 验证 O01 真实提交响应丢失后，由新的物理连接读回同一信封和原提交时间，拒绝同键异内容。续接入队也覆盖提交确认丢失，重建服务后复用唯一 Job ID 和原入队时间。用原生领取核对错误来源和续接取消，对已持久化 Q31 保留读回，阻止后续 Q39。启动测试覆盖显式注入 SYSTEM 引擎时的 integration 注册。
  - 同一测试文件在空 PostgreSQL 容器运行 `python -m utils.install_shadow_research_staging`，再启动真实 `platform worker --queue shadow-research` 子进程。验证两种终态、SIGTERM 退出，以及数据库目标不一致或应用登录冒作 SYSTEM 时的启动拒绝。安装测试覆盖错库、共享实例拒绝、SQL 摘要失配、重复安装拒绝，以及末段 SQL 失败后从独立连接确认 schema 和角色均已回滚，再复用同一个空库安装。
  - `test_b0_native_treatment_lineage.py` 从留存 CAUTION、三臂基线和 Q09 调用原分配及处理算法。独立事务复算 Q65 摘要，按已提交的 A2 CAP 组装并复核 C0 提案和风险父键。Q65/Q40/Q41/Q42 由合成夹具写入，原生外键拒绝错接处理摘要。
    留存 A2 提案通过原 v6 请求入口签发、重放和领取。执行入口在 producer 缺失时拒绝，经济表快照一致。另一个合成 ADMISSION 事务按该裁决调用原 O44 和私有 O14，验证 40 个最小货币单位的现金预留、平衡分录、重放及应用角色直调拒绝。
    A2 的合成成交沿同一裁决写入数量 2、单价 20。原 O14 写入两笔新成交事务和六条分录，其中 T1_CREATE 父行由夹具按原摘要预置。原 O15 写入 T1_RELEASE 并推进经济头，独立重放返回同一结果。
  - `test_b0_shadow_post_lock_buy_preflight.py` 在真实 v6 请求与领取上复用原 claim 锁和授权检查，随后读取留存提案并重算 C0。验证错误令牌、等待期间撤权、应用角色直调私有入口拒绝，以及经济表保持一致。
  - `test_b0_shadow_settlement_readback.py` 从独立只读事务按完整原生键核对原 O15 的检查点、经济回执、知识提交和账本分录。Q0 覆盖未结算、错租户和分录摘要漂移，A2 覆盖真实释放前后的尾项及 Q76 读回。Q76 由夹具写入。
  - `test_b0_staged_o14_t1_parent.py` 验证私有 O14 候选首次写入 BUY FILL 的 T1_CREATE 父行。原 Q21 即时外键保留，未完成的 O14 分录会触发回滚；完整调用由原 O14 写分录，原 O15 完成结算。
  - `test_b0_staged_o15_t1_obligation.py` 从已写的 T1_CREATE 父项创建 PENDING_T1，按原生摘要写入 CREATED 和知识提交并推进知识头。隔离测试覆盖不完整或坏来源回滚、原样重放和未确认入队时的结算拒绝。
  - `test_b0_settlement_job_enqueue.py` 由实际 app JobStore 在同一事务按 Q21 入队并读取原 Job 请求。覆盖实际提交后 ACK 丢失、单一 Job 与事件、错身份拒绝和可变 available_at 漂移。
  - `test_b0_q77_request_codecs.py` 比较 PostgreSQL 与原 Python Job 指纹，独立重算初代候选 Q77 的确定性标识和完整行摘要。
  - `test_b0_settlement_job_confirmed_o15.py` 使用分离的 app 与 SYSTEM 登录处理真实入队和初代确认，验证失败回滚、两次真实提交后 ACK 丢失，以及原 O15 结算后仍可恢复同一 Q77。
  - `test_b0_settlement_job_claim_admission.py` 验证普通与专用队列分流，以及专用领取在 SYSTEM 确认提交前、Q77 冲突、Q78 历史漂移或未到可用时间时不消耗 attempt。超过 deadline 的待领取结算 Job 仅由专用队列收敛。
  - `test_b0_staged_o15_t1_dispatch.py` 验证受保护 O15 入口的 app 权限及实际 Job 领取要求。
  - `test_b0_settlement_job_worker.py` 从真实领取进入原 O15，验证先写 O44 再执行 Q15 CAS，拒绝错令牌和已释放 lease，按同一 claim 重试知识头锁竞争，分别恢复经济提交与 Job 完成丢失的 ACK。结算结果逐字段与留存经济、知识和账本凭证核对。
  - `test_b0_settlement_platform_worker.py` 运行原 `PlatformWorker`，覆盖知识头锁竞争时同一 claim 重试、经济和 Job 两次真实提交后的 ACK 丢失、拒绝伪造完成文档，以及普通 Job 保持待领取。 同一用例组从独立安装的隔离库启动真实 `platform worker --queue shadow-settlement` 子进程，核对原 O15 结果字节、普通与未确认 Job 的零领取、SIGTERM 退出，并验证缺例程、角色错误和 SYSTEM 目标库不一致时拒绝启动。配置独立 SYSTEM 登录的进程从未入队的 Q21 自动完成入队、确认和结算。双 ACK 丢失用例分别从已提交的应用 Job 和新连接读取的 Q77 恢复，验证只产生一次领取。
  - `test_b0_settlement_job_terminal_readback.py` 以应用身份读回原完成或取消回执，覆盖未提交不可见、真实提交后丢失 ACK、错 fence、错结果和跨租户。
  - `test_b0_settlement_job_recovery.py` 在实际 O15 提交后终止原 lease，验证过期、取消和成功三种原 Job 回执均可与同一经济身份一并读回。覆盖无经济提交、错误请求或 attempt、跨租户、Q48 指向错误 Q66 及重复读回不写行。
  - `test_b0_provider_operation_c1_compat.py` 在 Q32/Q51 空库验证 C1 摘要兼容候选，保留旧编解码器和 Q51 守卫身份，核对同一已发送回执与 UNAVAILABLE 分支。
  - `test_b0_provider_lifecycle_receipt_import.py` 在夹具临时 PostgreSQL 中以 app 事务解码原 O01 成功结果，经 `import_provider_lifecycle_receipts_v1` 取锁、验证 Q29/Q31 与已消费 ARC，逐字段比对 O01 已提交的完整 C1 生命周期后导入。测试覆盖缺回执、投影字段漂移和摘要漂移的拒绝。P1–P19 覆盖列级读写 ACL、RLS、非 USABLE/非成功/未消费源拒绝、四条或五条回执、O20 绑定受限函数入口、函数唯一冲突与回读漂移的子事务回滚。O20→Q32 与 Q32→O20 两种安装顺序都断言 app 对绑定表没有表级或列级 SELECT，且已有绑定使候选导入整笔回滚。P9 真实提交并丢弃 ACK 后跨连接精确重放，其余合成写入在外层事务回滚；这些测试不向已登记 shadow 应用迁移。
  - `test_b0_staged_o20_b1_recovery_registration.py` 在真实恢复登录下验证，已消费却缺少消费事件与绑定的调用被拒绝，尚未消费的已发行调用返回空结果。消费成功路径先通过独立 relay LOGIN 提交合成 Host 投影；逐一参数化篡改 12 个 Host 字段，使用第一条 ARC UPDATE 哨兵与 core 非法输入的错误优先级，证明守卫先拒绝且 ARC、invocation、event、binding 的完整逻辑和物理前后像不变，已提交投影仍保留。另覆盖缺投影、定位/GUC 错误、relay 提交丢 ACK 后换连重放及漂移冲突、登录/租户/profile 拒绝、精确 ACL、FORCE RLS、replica 下 ALWAYS 不可变触发器、后段 O30 安装失败的全对象回滚与连接可用性。Q32/O20 两种安装顺序均验证 binding/projection 零 app 直接读取及私有 core 无非 owner EXECUTE；含 a-f 的大写租户 GUC 可读原消费字节，不同租户仍拒绝。
  - `test_b0_preal_install_draft.py` 在隔离 PostgreSQL 中按 manifest 固定的九资产顺序安装，并从已提交的 O20 回执与原 C1 导入 Q32。执行与 B1 同等的 12 字段写前拒绝、relay/定位/ACL/RLS/ALWAYS、大写租户 GUC、安装顺序与失败回滚矩阵。恢复用例还拒绝与同一数据库快照中的准入标识或发行时间失配的合成候选。覆盖恢复证据的原尝试 fence 失配、跨租户拒绝、应用角色只经受限函数首次提交、绑定表零 app SELECT，以及提交确认丢失后通过新连接逐字节重放。这两个 profile 的 SQL 测试投影均为合成材料，不代表 F4-b 的生产 Host 提交后接线已完成。单独运行 `python -m pytest --no-cov tests/integration/investment/test_b0_staged_o20_b1_recovery_registration.py tests/integration/investment/test_b0_preal_install_draft.py`。
  - `test_b0_retained_a2_review_same_cut.py` 以真实 A2 结算和同一持久 O01 的 C1 回执固定三臂共同截面。私有 Q76 候选从锁定的同截面 Q48 和 Q66/Q74 写入可重放观察。合成 MAX 费用只分给正权重 Q0，Q72 留存该费用的确切计费来源。应用角色实际确认后丢失 ACK，独立连接读回同一动作、指标、观察和费用。共同封存、预算和单位缺失由夹具提供。
  - `test_b0_f0_retained_0007.py` 通过原 Alembic 验证 0008→0007→0008→0007 的目录和保留物理 OID，拒绝错版本及目录漂移。
  - `test_b0_f0_alembic_retire_0007.py` 运行候选 0010→0007 的实际 Alembic 回退，在同一根事务核对 0008 边界和最终 0007 目录。覆盖进入历史逆迁移前失败后的整笔回滚、提交确认丢失和目标身份拒绝。
  - `test_b0_f0_alembic_reup_0007.py` 从持久 R0007 实际升级至 0010，核对首条原 0008 DDL 前的尝试、真实 0008 边界、新增表 OID、同根 B/F/E/I、确认恢复和跨边界回滚。
  - `test_b0_f0_alembic_empty.py` 从可信空库在同一根事务执行原 0001 至 0008 和候选 0010，核对首次 DDL 前持久化的 EMPTY 原像、真实提交确认恢复、跨边界回滚及预存或由独立连接抢先创建的零行版本表拒绝。
  - `test_b0_native_cost_population.py` 从独立 PostgreSQL 事务读取原 Q29 费用总体。已绑定 Job、ARC 和 O01 的 PRIMARY 即使尚未发送也计入总体；缺少 PRIMARY、原生 Q86 创世序号无 Q52、缺少 Q88 均拒绝，Q70 保持空集。非空总体的规范原像与冻结归档逐字节一致。
  - `test_b0_model_cost_knowledge.py` 通过原生创世编解码器写入 Q86/Q87，覆盖实际 ACK 丢失、并发提交或回滚后复用、孤立创世提交拒绝，以及应用权限和自动提交拒绝。
  - `test_b0_outcome_ledger_cut_readback.py` 在独立只读重复读事务核对原收益截面的经济账本尾项和五条物理外键。原 O15 实际提交后，历史截面排除后续结算及其他组合。测试覆盖尾项读取和边界键。
  - `test_b0_shadow_prepare_authorization.py` 在原 v6 上运行冻结的私有 prepare 认证候选。真实应用登录验证准备权限与执行权限分别准入、九个原生认证字段、跨租户和撤权后的拒绝，以及相关持久行保持一致。
  - `test_b0_f0_predecessor_backfill.py` 在原 0008 的独占 PG16.14 上核对原记录与触发器、初始授权投影、写后回读及失败原子性。`test_b0_f0_slot_fingerprint.py` 逐字核对 12 个冻结向量的规范字节、前像和摘要。
  - `test_b0_f0_correlation_schema.py` 在独占 PG16.14 上核对 F0 的父键、原记录回填、14 个新增列、21 条约束、活动槽索引和迟发故障回滚。
  - `test_b0_f0_correlation_guard.py` 验证原守卫就地替换、首次完整签发、签发字段冻结、已消费或已关闭状态无法重新打开、独立观察更新及回滚。
  - `test_b0_b1_typed_reserve_pilot.py` 在独占 PG16.14 中用合成数据和真实受限 app 验证 `JobService → PostgresJobStore → reserve v2`。覆盖真实提交 ACK 丢失、历史零时钟回读、父锁时限和并发、物理错接及原数据目录重启。签发前核对完整策略、表/列权限和 ARC 物理定义，并验证作用域放宽或列授权漂移被拒。实际回调覆盖错误角色、观察标记、后端身份和名称恢复失配。后继领取保持原活动 slot。试点只准入 enqueue、claim 和 reserve，未启用正式 F0。独立运行 `python -m pytest --no-cov tests/integration/investment/test_b0_b1_typed_reserve_pilot.py`。
  - `test_b0_f0_correlation_v2.py` 在原 0008 的独占 PG16.14 上安装封存 B1 四函数和 ARC 权限切换，通过独立 app/audit 登录验证完整 26 列、租户隔离、原始写入拒绝及安装前目录漂移拒绝。
  - `test_b0_f0_outcome_schema.py` 在原 0008 的独占 PG16.14 上核对 Q01 的列、约束、五条外键的父索引、RLS、审计读取和不可变守卫，并验证安装事务回滚。
  - `test_b0_f0_parent_security.py` 在独占 PG16.14 验证 F0 五表租户策略和四表列级授权、实际租户过滤、目录偏离拒绝及回滚。
  - `test_b0_f0_migration_lock.py` 在独占 PG16.14 核对全局迁移锁的真实争用、同物理连接和事务身份、失败后的释放及 Alembic 调用方连接的所有权。
    同一入口核对原八份迁移的磁盘字节、线性图头和 `public.alembic_version`，拒绝其他版本目录、未准入端点、stamp、临时同名表及多版本状态。
  - `test_b0_f0_inverse_preflight.py` 在原 0008 和隔离 F0 物理表上验证 B5 回退前的空表检查。持同一 P10A 事务锁并锁定五表后，拒绝任何关联或结果行，包括非活动旧关联。真实等待用例分别观察并发 writer 提交和回滚，核对新语句快照、锁释放及原数据保留。此检查目前为独立迁移组件。
  - `test_b0_f0_inverse_ddl.py` 在隔离 PG16.14 上验证候选 F0 的物理逆迁移，恢复原 guard、ACL 和策略，核对 14 个 ARC 墓碑。外来视图依赖、实际 B1/O01 非空数据及独立连接的组织表锁均在首条 DDL 前拒绝。预检之后出现新的触发器依赖时，原生 RESTRICT 拒绝，整笔事务回滚。
  - `test_b0_f0_retirement.py` 在同一根事务持久化 DOWN 尝试、执行逆迁移、切换版本行并追加 R，覆盖提交前后丢失确认。独立连接按原 UUID 核对原 I 和数据前像，或同一 R 和完整原 0008 目录。覆盖旧尝试、权限漂移及数据前像漂移。版本行切换由隔离夹具执行。
  - `test_b0_f0_alembic.py` 使用显式 `shadow_f0` 调用真实 Alembic 版本更新和同根回执回调。在独立连接验证升降级提交前后丢失确认及正常查询，覆盖非法目标、恢复结果清理和已加载源码漂移拒绝。`test_b0_f0_upgrade_ddl.py` 另验收独立升级组件、冻结 O01 SQL 和真实 B1/O01 提交重放。
  - `test_b0_f0_alembic_reup.py` 在退休库上通过真实 Alembic 再升级。覆盖连续回退和升级、稀疏 ARC 外键列号、新角色 OID、提交确认丢失和旧 UUID 拒绝。单独进程从固定前代源码生成已提交退休回执，当前源码核对后再次升级，来源不明的额外墓碑使准入失败。
  - `test_b0_f0_baseline_receipt.py` 在原 0008 的独占 PG16.14 中跨后端核对 B 基线规范字节，绑定八份原迁移源码、目录和 ARC 原始列槽。验证默认值、列授权及墓碑偏离导致拒绝，回滚后可重读原字节。此用例使用首次安装的基线，回执留在内存。
  - `test_b0_f0_migration_attempt.py` 在独占 PG16.14 验证首次 0008→候选 0010 的尝试文件。绑定已提交 P、B 基线和四表有序权限前像，在首条 DDL 前同步文件。覆盖 DDL 回滚后的独立读回、同 UUID 冲突、原像漂移及拒绝非法行形状。
    `tests/investment/test_f0_migration_attempt.py` 覆盖规范字节、独占文件、短写及三处 fsync 故障，复核路径、权限和请求身份。
  - `test_b0_f0_single_transaction.py` 在原 0008 的独占 PG16.14 中捕获 B、安装 Q01/O01 和 B1 私有对象、应用 U7 授权，并生成绑定 B 摘要的安装后目录证据。核对 34 张原表、原例程与版本表、ARC 新增列槽和 21 条约束、Q01 物理身份及最终角色。测试覆盖真实应用登录提交及重放、目录隔离、约束和索引漂移、同定义对象换 OID、授权漂移及末步异常的完整回滚。安装后证据在原 0008 根事务内核验。
    专用候选用例在同一根事务切换版本行并原子追加 B/F/E/I，分别在提交前后注入异常。独立连接按原操作 UUID 重新核对持久回执和实库目录，覆盖已提交、允许新尝试、旧 UUID 和目录漂移。同一持锁 B5 前置检查在空表时通过，在实际 B1/O01 写入后拒绝。版本行切换由隔离夹具执行。
  - `test_b0_f0_arc_slots.py` 在隔离 PG16.14 用受保护的 B/I/R 回执校验 ARC 列槽。两轮实际增删列核对原列物理身份、已撤销授权后的墓碑和重升后的稠密活列，按实际物理列号核对约束及索引键。覆盖无可信来源的墓碑、错误回退目标和原迁移头漂移。
  - `test_b0_f0_authority_carrier.py` 在独占 PG16.14 验证技术回执表的物理目录、默认授权拒绝、真实提交后的独立回读及身份漂移拒绝。
  - `test_b0_f0_authority_anchor.py` 验证隔离数据库提交后的外部信任锚发布、独立连接回读、路径和内容准入、提交确认丢失及发布冲突。
  - `test_b0_f0_authority_roles.py` 与 `test_b0_f0_authority_history.py` 在独占 PG16 验证角色属性和共享依赖、已提交历史读回、现行角色漂移拒绝以及退休后新角色 OID。端点目录使用测试数据。
    历史 Alembic 入口核可信 P/R 前沿，允许退休后查询和历史升降级，拒绝以现行 I 前沿运行原迁移链。
  - `tests/integration/investment/test_postgres_jobs.py` 覆盖 `PostgresJobStore` 的 PG16 fault matrix，并证明新 enqueue 在 session/fingerprint/SQL/publish 前 strict canonical admission、持久化三列原请求 identity，以及 retry 只改 current `available_at`
  - `tests/investment/test_job_store_root_session.py` 用真实 SQLAlchemy Session 验证建立事务时的失败与清理。`TestRootSessionPrefix` 在独占 PG16 验证同连接上的租户设置、组织根锁与 job 锁顺序，以及锁冲突、释放和缺失组织。
  - `tests/integration/investment/test_postgres_sources.py` 是 Source repository owner；新增 manual/scheduled hostile retry 覆盖，证明跨 UTC 日界、首次 acquire 前 retry 与 generation takeover 均以 `original_available_at` 构造 provenance
  - `tests/integration/investment/test_identity_repositories_postgres.py` 验证 identity/source repository 真实行为与 production startup black-box，其 production provider mapping 精确为 `investment_identity` / `investment_sources` / `durable_jobs` / `durable_schedules` 四个 Service，并守住 exact-one Source Sync handler 与共享 PostgreSQL session factory
  - `tests/integration/investment/test_postgres_schedules.py` 覆盖 schedule/occurrence outbox、activation PG clock、disable/materialize 竞态、崩溃窗口重放、双 scheduler 并发与 cursor/page fairness
  - `tests/integration/investment/test_postgres_evidence_auth.py` 在当前 head（0008）上验证 active actor 与 reviewer grant 两条 SELECT、RLS/ACL、READ COMMITTED 撤销时点、INFO 参数日志隐藏、非隐藏 Engine 拒绝、异常脱敏和失败事务回滚；授权见证时间用同一 PG session 的前后语句时间界限校验，避免宿主与 PG 的时钟差；使用合成 bearer，不读取实际凭据，不属于既有九个独立 owner lane
  - `tests/integration/investment/test_postgres_candidate_promotion_auth.py` 复用同一 PG16 owner harness，以各用例独立随机库验证固定 `investment.fact.promote` 与 Claim 权限的四种组合、两租户/RLS/复合 FK、整链确定选择、五类第二连接 bounded 撤销及同事务 fresh snapshot、严格 expiry/active status、原 ACL、auth 七表所有实际列及业务 counts 零写、SQL/projection/context 故障脱敏与 caller 取消。`checked_at` 是 PG statement start；async 取消仅证明同步 helper 外的 caller task/事务传播，不代表异步 SQL I/O
  - `tests/integration/investment/test_postgres_evidence.py` 验证显式 S31-A 0007 schema 与当前 head S31-B 仓储：随机 PG16 库 0007→0006→0007、0007 的33 表/24 mapped、FORCE RLS/ACL、原始参数化 SQL 的 ticker/FK/NULL/Decimal 负例、双 MIC 和五类 locator 正例、外部依赖/业务行回退拒绝，以及跨公司同 series 修订、head 前进后历史 copy 重试、reviewer terminal 转换与重开、普通 append 状态门、版本 CAS、审查/冲突、到期、digest 分类和并发回滚；conflict resolution 重试以完整历史 JSONB 快照证明异主体/请求为稳定冲突、witness/持久指纹配对损坏为存储失败、同主体新 token 零新增行，append/begin/review 的同 operation changed expected 也精确拒绝且 head/Version/Link 不变
  - `tests/integration/investment/test_redis_queue_wakeup.py` 使用真实 PG 与 pinned Redis 8.4 server，验证 redis-py 8.1 RESP2 wire、重复/乱序 hint 不产生重复 job/attempt，以及断线/丢 hint/重启后仍从 PG claim；该 fixture 不隐式 pull
  - **不得用 SQLite / fake 替代**：真实 PostgreSQL 语义（`FORCE RLS`、`SET LOCAL app.tenant_id`、`pg_auth_members` / `pg_stat_activity` / `pg_shdepend` downgrade admission、`DROP SCHEMA RESTRICT`）只能在真实 PG16 上验证
  - extended CI 的 final ledger 精确为九个独立 pytest 进程，顺序为 0005 migration、0006 migration、identity、jobs、schedules、sources、source-sync job、MinIO、Redis；两份 workflow 显式 pull 同源 pinned PostgreSQL 16、Redis 与 MinIO digest，remaining `integration and not e2e` aggregate 以同序九个 `--ignore` 防止重复 collect。fixture 不自动设置 tenant，每个 application transaction 必须显式 `SET LOCAL app.tenant_id`
  - 局部就绪的真实 PG 回归覆盖 Claim head 前进后左右两侧历史版本端点、同公司无关与 nonmaterial 冲突不阻断、resolved 后恢复状态筛选，以及资格读取不改写历史快照；expiry 保持优先于冲突的原有边界。
  - Docker fixture（`tests/integration/investment/conftest.py`）启动随机 container/network/database/users 并绑定 `127.0.0.1` 随机端口；cleanup **只能按 owner label**（`dayu-slice11.owner`）删除本 slice 创建的容器及其匿名数据卷和网络，绝不连接/停止/修改既有 PostgreSQL/pgvector 容器，也不用 broad glob / prune / compose down；测试结束后必须零残留
  - `tests/integration/investment/db_clock_fixture.py` 提供 `wait_clock_after`：容器宿主机（Colima `default`，Lima + Apple Virtualization.framework，`vmType: vz`）的 `CLOCK_REALTIME` 非单调，`systemd-timesyncd` 开着时约每 9 秒向后步进 123–192 毫秒，关掉后约每 110 秒步进一次，使同一用例内先后两次 `clock_timestamp()` 读数倒退。凡原生守卫要求"后写行 `recorded_at` 不早于已封存父行 `sealed_at`"的夹具，都必须先经该助手有界等待时钟追平下限，再执行写入；等待上限 2 秒内仍未追平时抛断言并带出两个时点

另外：
- `tests/fixtures/` 放测试数据
  - `tests/fixtures/investment_agent/aapl_acceptance/` 是 AAPL 投资 Agent 验收的脱敏回归语料：固定 contract、源清单、报告、write manifest、run summary、price snapshot 与完整人工 quality review。其中的 accession 与价格只用于 contract 回归，**不是 freshness 真源**，不得当作“今天最新”的证据；对应 live lane 的 freshness 只能由本次 download command evidence 证明。该目录由 `tests/test_investment_agent_acceptance.py` 与 `utils.investment_agent_acceptance*.py` 消费
- `tests/` 根目录下的少量 `test_*.py` 用于承接项目级工具脚本与通用辅助模块的轻量回归；这类测试应优先守住稳定输入输出边界，不把临时脚本细节固化进测试
  - `tests/test_build_offline_bundle.py` 与 `tests/test_smoke_test_offline_bundle.py` 负责守住发布离线包的项目级边界：wheelhouse 与安装脚本必须纳入 `[browser,web]` extras；`dayu-web --help` 当前尚未完成，暂不作为离线包 README 或 smoke 验证项
  - `tests/test_validate_handoff_docs.py`、`tests/test_prepare_deepseek_task.py`、`tests/test_codex_review_gate.py`、`tests/test_dual_model_pipeline_check.py` 与 `tests/test_dual_model_gates_workflow.py` 共同守住双模型交接边界；路径章节必须通过严格条目解析器消费，完整反引号路径后的说明文本不能被误当成路径本体，也不能导致 scan、scope 或 forbidden 检查结论漂移
  - task generator 还必须在 dry-run/write 前拒绝所有 spec 字段与 Git worktree baseline 中的 secret-shaped 值；API validation issue 只能报告字段名和位置，CLI 的 validation、spec-file exception、write/rollback detail 与成功路径提示都必须在 stdout/stderr 边界复用共享脱敏规则
  - handoff validator、Codex review 与 aggregate pipeline 的 JSON serializer 和 plain-text formatter 都必须防御性净化调用方直接构造的 report/issue；不能只依赖正常 runner 已经脱敏
  - 四个双模型 CLI 必须使用共享的 redacting argument parser；未知参数等解析错误不能在业务入口执行前回显 secret-shaped 参数值，同时必须保留 argparse usage 与 `SystemExit(2)` 语义
  - 上述双模型路径测试还必须守住真实目标 containment：task spec、必需 handoff 文件、required-reading、allowed/forbidden scope 与 changed-file 可以使用仓库内符号链接，但解析后的目标不得逃出仓库根目录；必需 handoff reader 与后续 whitespace、blocked-term、secret、Codex scoped scan 遇到非 UTF-8、读取错误或真实目标越界时必须返回 fail-closed 诊断，禁止崩溃、跟随外链读取正文或静默视为 clean；所有 scan preview 只要同一命中行含 secret-shaped 值就必须整体脱敏，不能被 blocked-term 的上下文预览旁路；handoff validation issue、Codex review metadata/path/hit 与 aggregate check detail 在 API 返回前都必须复用同一脱敏规则，JSON serializer 还要防御性净化调用方构造的 report object；CLI 预览不得发布外链 scope；canonical inbox/outbox 写入必须在任何快照或写入前拒绝符号链接目标，通过原子替换隔离外部硬链接别名，并在多文件写入或后置验证失败后原子恢复完整快照或如实报告逐路径回滚失败
- `tests/engine/test_docling_processor_integration.py`、`tests/fins/test_docling_upload_service_integration.py`、`tests/engine/test_web_fetch_docling_integration.py` 是问题 2 第一批真实集成测试，必须直接走真实 Docling 执行链，不允许通过 monkeypatch `DocumentConverter` 或 fake `DoclingDocument` 伪造通过
- `tests/test_ci_pr_pyright.py`（pytest 收集 51 cases）守住 CI PR pyright 诊断 ratchet 的非回归边界：双点 diff 解析、difflib 行映射（equal/insert/replace/delete）、pyright JSON 0→1 索引转换、行位移不误报、同位置同 rule 不同 message 不漏报、replace 块一律报新、rename、delete、Counter 多重集消耗（一条 BASE 诊断不可消耗两次）、未变更文件 identity 匹配、changed-producer→unchanged-consumer 新增诊断、--head 不一致 fail-closed；新增字段级 JSON 结构校验 fail-closed（根/`generalDiagnostics`/item/file/range/start/line/character/rule 逐层非法均 exit 3）、bool≠int 与负数位置拒绝、pyright 进程异常退出与无效 JSON 输出 fail-closed；Copy 状态（parts[2] 为新文件）与 C/R/普通行 malformed fail-closed；真实 file:// bare origin + `--depth=1` clone + fetch base 后断言 merge-base 仍不可用的浅克隆回归。测试使用 TypedDict 与 `JsonValue` TypeAlias 构造诊断，零 Any/object/ignore/untyped。本地运行 ``source .venv/bin/activate && python -m pytest tests/test_ci_pr_pyright.py -q``；CI 运行 ``python -m utils.ci_pr_pyright --base origin/main --head "$(git rev-parse HEAD)"``。ratchet 策略始终执行全仓 pyright 比较，即使没有 .py 文件变更也不跳过
- 仓库根 `tests/` 明确作为本地测试包维护，避免干净虚拟环境里第三方同名 `tests` 包抢占导入解析，导致 `pyright` 或测试辅助模块引用漂移到 `site-packages`

## 2. 运行方式

运行测试前，先安装项目依赖：

```bash
pip install -r requirements.txt
```

其中 `requirements.txt` 已包含异步测试所需的 `pytest-asyncio`，以及覆盖率报告所需的 `pytest-cov`。

本仓库默认在项目自带的 `.venv` 中运行测试和类型检查。

常用命令：

```bash
.venv/bin/pytest tests/application -q
.venv/bin/pytest tests/engine -q
.venv/bin/pytest tests/fins -q
.venv/bin/pytest tests/investment -q
.venv/bin/pytest tests/integration -q
.venv/bin/pytest tests/integration/investment -q   # 仅用于普通调试；durable 真实 lane 按下文独立进程运行
.venv/bin/pytest tests/architecture -q
.venv/bin/pytest tests -q
```

旧 workspace 显式导入（Slice 1.5）相关：

```bash
.venv/bin/pytest tests/cli/test_workspace_migrations.py tests/investment -q        # domain/staging/CLI unit
.venv/bin/pytest tests/integration/investment/test_platform_migrations_postgres.py -q  # 0005 plain owner/full-chain head cycle
.venv/bin/pytest tests/integration/investment/test_job_request_identity_migration_postgres.py -q  # 0006 dedicated owner
.venv/bin/pytest tests/integration/investment/test_identity_repositories_postgres.py -q  # identity/source 行为与 production startup black-box
.venv/bin/pytest tests/integration/investment/test_postgres_jobs.py -q            # durable job fault matrix（PG16）
```

Slice 3.1 S31-Auth 私有辅助模块验证：

```bash
.venv/bin/pytest tests/investment/test_evidence_review_auth.py -q
.venv/bin/pytest tests/integration/investment/test_postgres_evidence_auth.py -q -m integration --timeout=120
.venv/bin/pytest tests/investment/test_evidence_domain.py tests/investment/test_evidence_storage_contract.py -q
.venv/bin/pytest tests/integration/investment/test_postgres_evidence.py -q -m integration --timeout=120
```

Slice 2.1 durable job queue 相关（unit/application/CLI）：

```bash
.venv/bin/pytest tests/application/test_job_service.py -q         # job execution/governance/receipt/canonical/registry/Service orchestration
.venv/bin/pytest tests/application/test_run_registry.py tests/application/test_reserved_agent_run.py -q  # reserved Host identity
.venv/bin/pytest tests/application/test_service_startup_preparation.py -q  # production provider 两阶段装配
.venv/bin/pytest tests/cli/workspace_migrations/test_platform_jobs.py -q  # init hook admission/幂等
```

历史 0006 corrective prerequisite 的增量账本由其 accepted artifact 保留；当前
可运行入口以 Item 8 final ledger 为准。下列三个 pinned image 必须由 operator
显式准备，fixture 不会隐式 pull：

```bash
docker pull postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8
docker pull redis:8.4.0-bookworm@sha256:c22af04bb576503bf16b3e34a1fd2fd82de0f765afd866d2e380145e0af30d78
docker pull minio/minio:RELEASE.2025-09-07T16-13-09Z@sha256:14cea493d9a34af32f524e538b8346cf79f3321eff8e708c1e2960462bd8936e
```

九个有状态 integration owner 必须按以下顺序作为九个**互相独立的 pytest
进程**运行，不得合并 invocation：

```bash
pytest tests/integration/investment/test_platform_migrations_postgres.py -q -m integration --timeout=120
pytest tests/integration/investment/test_job_request_identity_migration_postgres.py -q -m integration --timeout=120
pytest tests/integration/investment/test_identity_repositories_postgres.py -q -m integration --timeout=120
pytest tests/integration/investment/test_postgres_jobs.py -q -m integration --timeout=120
pytest tests/integration/investment/test_postgres_schedules.py -q -m integration --timeout=120
pytest tests/integration/investment/test_postgres_sources.py -q -m integration --timeout=120
pytest tests/integration/investment/test_source_sync_job.py -q -m integration --timeout=120
pytest tests/integration/investment/test_fins_s3_blob_repository_minio.py -q -m integration --timeout=120
pytest tests/integration/investment/test_redis_queue_wakeup.py -q -m integration --timeout=120
```

运行 remaining integration aggregate 时，必须以相同顺序排除上述九个 owner，
避免同一 workflow 重复 collect：

```bash
pytest -q --timeout=120 -m "integration and not e2e" \
  --ignore=tests/integration/investment/test_platform_migrations_postgres.py \
  --ignore=tests/integration/investment/test_job_request_identity_migration_postgres.py \
  --ignore=tests/integration/investment/test_identity_repositories_postgres.py \
  --ignore=tests/integration/investment/test_postgres_jobs.py \
  --ignore=tests/integration/investment/test_postgres_schedules.py \
  --ignore=tests/integration/investment/test_postgres_sources.py \
  --ignore=tests/integration/investment/test_source_sync_job.py \
  --ignore=tests/integration/investment/test_fins_s3_blob_repository_minio.py \
  --ignore=tests/integration/investment/test_redis_queue_wakeup.py
```

任一 pinned image 缺失时，对应 owner 尚未执行，不能把镜像缺失、skip 或 fake
测试记为 lane PASS；禁止使用 `-k`/skip 缩小门禁或让 pipeline 掩盖退出码。

覆盖测量注意事项：本环境 `numpy` 在 coverage C-tracer 下导入失败，逐模块测量需用
`COVERAGE_CORE=pytrace` 与 filesystem source 目录（`--cov=dayu/services` 而非
`--cov=dayu.services.workspace_import`），并配独立 `COVERAGE_FILE`；普通
`pytest`（无 coverage）运行不受影响。

查看覆盖率：

```bash
.venv/bin/pytest tests --cov=dayu --cov-report=term --cov-branch
```

类型检查：

```bash
.venv/bin/pyright --pythonpath .venv/bin/python
```

AAPL 投资 Agent 验收相关测试与确定性 verify：

```bash
.venv/bin/pytest tests/test_investment_agent_acceptance.py tests/fins/test_cli_formatters_coverage.py -q
.venv/bin/pytest tests/cli/test_research_template_command.py -k "materialize or research_workbook or workbook_report or source_map or monitoring" -q
python -m utils.investment_agent_acceptance verify \
  --fixture tests/fixtures/investment_agent/aapl_acceptance \
  --json
```

确定性验收（`verify --fixture`）只读取仓库 fixture 并在仓库内临时目录物化产物，不联网、不调用模型；同一输入与显式时间注入必须生成字节一致的 receipt。它**不是 freshness 真源**：fixture 中的 accession 与价格只用于 contract 回归，不得当作“今天最新”。Live lane（`prepare`/`run`/live `verify`）涉及 SEC 下载与付费模型调用，**禁止进入 CI**，执行前必须取得本次费用/模型/数据来源授权，且三个子命令都必须显式传 `--json`。

## 3. 维护规则

### 3.1 测试跟着边界迁移

当实现边界变化时，优先迁移测试，不要用生产代码兼容旧测试。

例如这次主链收口后，已经删除的旧装配层、旧 runtime facade、旧能力注入链，都不应继续保留对应测试。

真实 Docling/PDF 集成测试也遵守同一规则：

- 必须使用固定 fixture
- 必须走真实第三方执行链
- 表格退化不可接受，不能只断言“返回非空字符串”
- 当前 Dayu 已将 upload / web tool 等 Docling PDF 转换入口统一收口到 `dayu.docling_runtime`；默认设备为 `auto`，转换走二维（backend × device）有序回退尝试链：非 Windows、Windows 显式加速器设备（`cuda/mps/xpu`），以及 Windows `auto` 且 `torch.cuda.is_available()` 为真时，先 `(docling-parse, resolved)`，再 `(pypdfium2, resolved)`；Windows 的 `cpu` 设备或 `auto` 但 CUDA 不可用时，先 `(pypdfium2, resolved)`，再 `(docling-parse, resolved)`，用于规避 `docling-parse` 在 Windows CPU/auto 路径上的 C++ 层崩溃刷屏风险；仅当 `resolved == auto` 时追加 `(docling-parse, cpu)`；任意一档成功即返回，全链失败时以首次失败作为 `__cause__`。若需要显式覆盖加速器设备，可通过环境变量 `DAYU_DOCLING_DEVICE=auto|cpu|cuda|mps|xpu` 调整。Docling 输入统一走 `DocumentStream(BytesIO(bytes))`（封装在 `convert_pdf_bytes_with_docling()`），以规避 Windows 上 `Path` 被 mbcs 编码导致的 `not valid` 误判
- 与此对应，unit test 若只想隔离 Docling 转换结果，应优先 patch `convert_pdf_bytes_with_docling()` 或 `run_docling_pdf_conversion()` 这类项目内真源 seam；若只测装配参数，再 patch `build_docling_pdf_converter()`，不要继续直接 patch 第三方 `DocumentConverter` 类

### 3.2 Service / Host / Agent 路径守护

涉及 Agent 路径改动时，优先补这些测试：
- `tests/application/test_prompt_service.py`
- `tests/application/test_chat_service.py`
- `tests/application/test_write_service.py`
- `tests/application/test_write_cli_dispatch.py`（CLI dispatch 契约：通过 Protocol/AST、14+2 phase-table identity 与 16-selector monkeypatch 矩阵守住 `run_write_command` 的分派顺序、惰性/共享 execution options 及 Phase E/F/H 错误边界；并通过 exact39 mapping identity 矩阵守住 `run_research_template_command` action→runner 真源，同时覆盖真实 `DayuCliArguments` parser 身份、selector 防御性语义、未知 action 静默退出、三类入口异常、summary/default execution 与 print_report 副作用顺序）
- `tests/application/test_write_artifact_utils.py`（`dayu.services._write_artifact_utils` 的 17 个共享 helper 测试入口；覆盖 canonical JSON、SHA-256 指纹、映射/文本校验、UTC 精度、词法子路径、绝对路径、稳定序列化与两族标准 Base64，并以迁移后固定 corpus 锁定 shared 输出和 deferred 私有族的行为差异）
- `tests/application/test_host_executor.py`
- `tests/application/test_host_reply_outbox.py`
- `tests/application/test_reply_delivery_service.py`
- `tests/application/test_reply_outbox_web_integration.py`
- `tests/application/test_reply_outbox_store.py`
- `tests/application/test_web_routes.py`
- `tests/application/test_wechat_outbox_integration.py`
- `tests/application/test_host_commands.py`
- `tests/application/test_process_lifecycle_coordinator.py`
- `tests/application/test_process_lifecycle_sync_signals.py`
- `tests/application/test_process_lifecycle_async_signals.py`
- `tests/engine/test_prompt_composer.py`
- `tests/engine/test_conversation_memory.py`
- `tests/engine/test_async_agent.py`
- `tests/engine/test_web_tools.py`

其中：
- `test_web_routes.py` 负责守住 Web 依赖装配已经收口到 `fastapi_app` 的显式窄依赖注入，router 工厂不再回退到全局 service locator 或旧 `Application` API。
- `test_chat_service.py`、`test_fins_service.py` 与 `test_web_routes.py` 还要共同守住请求受理时机：`Service.submit_*()` 必须在返回 submission 前完成同步校验，校验失败时不得创建新的 Host session，Web 入口也不得返回 `202 Accepted` 或启动后台消费任务。
- `tests/application/test_console_output.py` 负责守住 CLI / WeChat / render 入口的标准流容错边界：在非 UTF-8 终端里打印中文 help 或错误文案时不得因 `UnicodeEncodeError` 崩溃。
- `tests/cli/test_init_command.py` 还要守住 `dayu-cli init` 的交互输入边界：测试不得隐式依赖开发机已有的 `SEC_USER_AGENT` 等环境变量短路交互流程，凡是验证完整 `run_init_command()` 路径的用例，都应显式 `delenv/setenv` 相关变量并提供完整输入序列；`--reset` 这类破坏性开关还必须验证二次确认语义，且直接回车默认按 `N` 取消。
- `tests/cli/test_init_command.py` 还要守住已有 workspace 的增量补齐语义：未传 `--overwrite` 时，`init` 只能补齐缺失的 `config/prompts/**` 资产，不能覆盖用户本地已经改过的 manifest、scene 或其他配置文件。
- `tests/cli/workspace_migrations/` 负责守住 `dayu-cli init` 启动期的一次性 schema 迁移：`run.json` lane 新 key 只能补缺省值，必须保留用户已有取值；Host SQLite 与 transcript 类迁移必须幂等、fail-fast，不能在请求期补救。
- `tests/cli/workspace_migrations/test_q60_bundle.py` 是无需数据库的原文包覆盖测试：逐 ID 对账 6,898 个单元、6,900 个来源成员及 39 个生成动作，逐字节核对全部活动来源区间、F0 排除、保守选版、外部扩展和 DO 候选差集，并验证独立双核、商图无环及漂移拒绝。运行 `source .venv/bin/activate` 后执行 `pytest -q tests/cli/workspace_migrations/test_q60_bundle.py`；`python -m utils.q60_bundle_build --summary` 输出两次独立构建的计数及摘要，不带 `--summary` 时向 stdout 输出完整候选清单。清单逐项保留未决阻断，不代表安装许可或实库验收。
- `tests/services/test_fins_download_lane_gate.py` 负责守住 Service 装配出的 CN/HK PDF 下载段 gate：必须使用可轮询取消的 `try_acquire`，等待 permit 时要响应取消并按节流周期回收 dead-PID stale permit，不能把 Docling 转换包进下载 lane。
- `tests/services/test_o20_f_ipc_codec.py` 只验证 O20 F 内部候选分帧、origin 单/多件引用全覆盖、封闭错误码和只读 `UNKNOWN` 语义；材料形状与摘要不认证 Host 来源，也不执行存储、socket 或数据库。为避免 Service 包的启动装配，使用 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=dayu/services/internal python -B -m pytest --noconftest -o addopts= -o pythonpath= tests/services/test_o20_f_ipc_codec.py` 直接加载该纯模块。
- `tests/services/test_o20_canonical_f_decoder.py` 用合成 F 整包和原归档 codec 核对恢复投影。校验最后定义与 NO_IO 的分段方向及相邻前驱摘要、同段 NO_IO/SEND 的局部和全局序号间距，以及中间存在其他回执时的正常读入。测试保持候选语义，历史完整性由独立来源证据验收。
- `tests/services/test_o20_f_candidate_loader.py` 重封合成定义回执并独立冷读 F 包。覆盖定义阶段的段内序号、变换 ID 及前后位图失配。
- `tests/services/test_o20_f_record_store.py` 验证 O20 F 内部候选文件算法：origin-first/F-last、no-overwrite、当前 put 屏障与只读完整包 `UNKNOWN`；真实FS只用 `/Users/wsk/workspace` 下 `dayu-o20-f-s0b-lbdz1f9t-` 新0700夹具，先记录实际身份和无扩展ACL再使用，保留全部夹具。专属证据工具通过下列 PYTHONPATH 普通导入新实体 `s0b_validation_controller.py`，其正文与已审 e9 helper 逐字相同，避免 Service 启动装配。以下是未来获准手工复现时从此工作树根目录执行的隔离命令，本轮接线验证不执行它：

  ```sh
  S0B_CANONICAL_ROOT="$PWD/workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122"
  S0B_MANUAL_RUN="$(mktemp -d "$S0B_CANONICAL_ROOT/manual-run.XXXXXX")"
  COVERAGE_FILE="$S0B_MANUAL_RUN/.coverage" \
    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="dayu/services:$S0B_CANONICAL_ROOT" \
    /Users/wsk/workspace/dayu-agent/.venv/bin/python -B -m coverage run --branch \
      --source=internal.o20_f_record_store -m pytest --noconftest \
      -o addopts= -o pythonpath= --rootdir "$PWD" -q \
      tests/services/test_o20_f_record_store.py --junitxml "$S0B_MANUAL_RUN/pytest.xml"
  ```

  每次先排他创建新的 `manual-run.XXXXXX`，coverage 数据库和 JUnit 输出落在该新目录；这是工具 scratch，不能冒称原47测试或已冻结历史证据的新资格。必须显式设置 `COVERAGE_FILE`，该值同时供 fixture 记录使用；命令确由 coverage 启动 pytest，裸 pytest 本身不产生 coverage 数据。helper 的 `WORK=Path(__file__).parent` 自然指向上述新 canonical 父目录，这是已批准的私有证据 namespace；future fixture 的 ACL 双流与 `fixture-before-use.json` 落在 `$S0B_CANONICAL_ROOT/<新夹具basename>/`，不写旧 e9 source-final 父目录，真实合成FS夹具路径仍为前述 workspace 下新名。本轮仅验证 import 接线，不调用 fixture/ACL/产品测试/coverage；完整未来执行仍遵守原门控。该测试不认证ACL/部署、来源或Host/peer资格，不运行正式F服务。
- `tests/application/test_cancellation_bridge.py` 与 `tests/engine/test_async_openai_runner_utils.py` 这类并发/超时测试，不得把 0.08s、0.2s 这类固定 sleep 当成必然成立的完成信号；应使用带超时的轮询等待来守住语义，避免 CI runner 时序抖动造成伪失败。
- `tests/fins/test_storage_batch_recovery.py` 这类跨进程锁测试同样不得把 5 秒级硬编码收口时间当成必然成立的环境保证；应使用具名超时常量和轮询等待，让较慢的 Windows runner 仍能验证同一套锁语义，而不是把时序抖动误报成存储回归。
- `test_web_routes.py` 还要守住 Web 的客户端错误语义：像 `PromptService.submit()`、`ChatService.resume_pending_turn()` 这类已经在 Service 边界同步抛出的 `ValueError/KeyError`，router 必须映射成对应 `4xx`，且 `/api/chat/resume` 只能在 resume 成功后才创建后台消费任务，不能漏成 `500` 或先受理后失败。
- `test_web_routes.py` 还要守住 `/api/write` 的未支持语义：当 Web 当前不支持在线写作时，route 必须显式返回 `501`，不能再用 `202` / `accepted=true` 伪装成已受理。
- `test_streamlit_watchlist.py` 负责守住 Streamlit 自选股组件的本地持久化与表格合并边界：`workspace/.dayu/streamlit/watchlist.json` 读写、删除/编辑/新增合并、必填校验与 ticker 去重语义不能漂移。
- `test_streamlit_chat_utils.py` 负责守住 `chat/utils.py` 的 session/trace 标识生成、流式文本提取与 Markdown 归一、事件折叠与副作用判定等纯函数语义。
- `test_streamlit_chat_stream_runtime.py` 负责守住 `chat/stream_runtime.py` 的首 chunk 超时、chunk 间超时、取消传播、worker 退出后 trailing event 消费与 error 事件收口语义。
- `test_streamlit_chat_tab.py` 负责守住 `chat_tab.py` 中 `ChatMessage` 稳定语义、`load_history_for_ticker` 的历史轮次映射与 fail-soft（空结果/异常）语义，以及 `perform_clear_session_history` 对 `KeyError / Rejected / Stale(含静默重试) / PartiallyApplied / 重试失败` 的 UI 分支语义。
- `test_fins_service.py`、`test_sec_process_workflow.py`、`test_sec_pipeline_process_filing_source.py`、`test_cn_pipeline_process.py` 与 `test_tool_snapshot_export.py` 还要共同守住 Fins 取消传播链路：`Host` 的取消状态只能以窄 `cancel_checker` 形式从 `FinsService -> FinsRuntime -> Pipeline` 下传；同步 `process_filing/process_material` 与已支持取消协作的流式 `download/process` 都必须在阶段边界及时抛出 `CancelledError` 或收口为 cancelled，不能等 direct operation 整体结束后才统一收口。
- `test_sec_pipeline_process_filing_source.py` 还要继续守住 snapshot 导出后的仓储可发现性：当 `tool_snapshot_*.json` 已成功写入 `processed/{document_id}` 时，`FsProcessedDocumentRepository.list_processed_documents()` 必须能同步发现该文档，不能再出现“目录里有 snapshot、manifest 里没有登记”的漂移。
- `test_host_admin_service.py` 负责守住宿主管理面已经收口到 `HostAdminService`，避免 Web / CLI 管理面重新直接触碰 Host。
- `test_event_bus.py`、`test_host_admin_service.py` 与 `test_web_routes.py` 还要共同守住 Host 事件订阅边界：event bus / 管理订阅 / SSE 只依赖稳定事件包络，不再把运行事件硬编码成 `AppEvent`；direct operation 的 `FinsEvent` 也必须能被原样转发，Web SSE 除了规范化 dataclass payload 外，还必须保留 `command` 判别字段，避免不同 direct operation 在 `type=progress/result` 下失去反序列化依据。
- `test_ui_host_boundary.py` 负责守住 UI 请求期不再直接访问 `dependencies.host`、WeChat daemon 不再自持 `ensure_chat_session`、CLI interactive 不再自己创建 Host session。
- `test_cli_interactive_coverage.py` 与 `test_interactive_resume.py` 还要共同守住 interactive UI 的服务消费边界：chat 只走 `submit_turn()/resume_pending_turn()/list_resumable_pending_turns()`，prompt 只走 `submit()`，不能再回退到 `stream_turn()` / `stream()` 或 `hasattr` 兼容分支；interactive 请求执行阶段仍只消费统一 Host 启动恢复后的 runtime，但 CLI 入口可以注入 `HostAdminService` 用于打印恢复摘录与清理漂移 label record，不能回退成直接读取 transcript 或直接操作 Host。
- `test_host_commands.py` 负责守住 startup 链路是否继续吃到 `run.json` 里的 `host_config`，例如 `host_config.store.path`、`host_config.lane` 与 `host_config.pending_turn_resume.max_attempts`；同时 CLI 宿主管理命令在请求期只能消费 `HostAdminService`，不能再保留 `runtime.host` 兜底或直接调用 Host 方法。
- `test_cli_interactive_coverage.py` 负责守住 interactive 的两条恢复路径：无 label 时继续使用 `interactive_key -> session_id` 的本地状态绑定并支持 `--new-session`，带 `--label` 时改走 CLI label registry；恢复时仍要展示上一轮对话提示，且 interactive 请求继续走 `ENSURE_DETERMINISTIC`。另外同一个 label 在 REPL 生命周期内必须保持独占，直到双 `Ctrl+D` 完整退出后才允许其它 prompt / interactive 复用。
- `test_cli_running_config.py` 与 `test_cli_interactive_coverage.py` 还要守住 `sessions close` 与 labeled conversation 的衔接语义：如果 label 命中的底层 Host session 已是 `closed`，CLI 必须先提示“旧对话已关闭”，再按同名 label 新建一条全新 conversation；若 label 之前是通过 `conv remove --label` 主动释放，则不应再额外提示“旧对话已关闭”。
- `test_host_commands.py` 与 `test_host_admin_service.py` 负责守住会话管理面边界：CLI 只能消费 `HostAdminService.list_sessions()` / `list_session_recent_turns()` 这组通用 digest 接口，并通过 `--source/--scene` 过滤；Service 只能通过 Host 公开协议读取 conversation digest / turn excerpt，不能让 UI 直接读取 transcript 文件。
- `test_conv_commands.py` 负责守住 CLI label registry 的管理面：`conv list/status/remove` 只管理 label 到 Host session 的映射，不直接替代 Host session 列表，也不把普通 one-shot `scene=prompt` 会话纳入可恢复 conversation。`conv list` 默认只输出 active 的 label 视角摘要，`conv list --all` 才补充已关闭对话，并且不再暴露 `SESSION_ID`；若命中 registry 漂移到不存在 Host session 的脏 record，CLI 必须先清理而不是展示伪 `missing` 状态。`conv remove --label` 必须在 label 未被占用时关闭底层 session 并删除 registry record，使同名 label 下次重新从新会话开始。若需要诊断底层 `session_id`，应通过 `conv status --label <label>` 或 `sessions` 查看。
- `test_cli_running_config.py` 还要守住 interactive 的 `state_dir` 单实例锁：同一 workspace 下第二个 interactive 进程必须显式失败，不能并发共享 `.dayu/interactive`。
- Host 默认 SQLite、conversation transcript、interactive 绑定、SEC cache/throttle 与 WeChat 默认状态目录都属于 workspace 内部运行时状态，默认路径应统一落在 `workspace/.dayu/` 下；涉及这些默认值的测试不要再把 `.host`、`.session`、`.interactive`、`.sec_cache`、`.sec_throttle`、`.wechat` 当成真源。
- `test_dependency_boundaries.py` 还要守住 `startup` 只能依赖 `services/host` 暴露的 public preparation API，不能再直接 import `SceneDefinitionReader`、`ConversationPolicyReader`、`SceneExecutionAcceptancePreparer` 或 `DEFAULT_LANE_CONFIG`。
- `test_dependency_boundaries.py` 也要守住 `Service` 只能依赖 `dayu.host.protocols` 与 `dayu.host.host_execution` 暴露的稳定边界，不能再 import `dayu.host.host.Host`，也不能直接访问 `host.executor`、`host.session_registry`、`host.run_registry`、`host.concurrency_governor`、`host.event_bus`，以及加下划线后的 `host._executor`、`host._session_registry`、`host._run_registry`、`host._concurrency_governor`、`host._event_bus`、`host._pending_turn_store`。
- `test_dependency_boundaries.py` 还要守住 `Service` 不得直接 import `dayu.host.pending_turn_store`，pending turn 的上层公开边界只能来自 `dayu.host.protocols` 中的稳定 DTO 与协议。
- `test_dependency_boundaries.py` 还要守住 `contracts/` 与 `execution/` 作为跨层稳定契约层，不得反向 import `dayu.engine`；运行时配置、取消原语与跨层协议必须定义在 contracts/execution 自己的真源模块里。
- `test_dependency_boundaries.py` 还要守住 UI 请求入口不得直接 import `DocToolLimits`、`FinsToolLimits`、`WebToolsConfig` 这类具体 limits/config 类型；CLI / WeChat 只能传原始 override，由 execution 真源在 merge/snapshot 阶段完成规范化。
- prompt 渲染相关测试现在以 `dayu.prompting.prompt_renderer` 为真源，不应再从 `dayu.engine.prompts` 导入。
- `test_contract_preparation.py` 负责守住 Service 侧 contract preparation 的机械装配边界，尤其是 `accepted_execution_spec` 与 `execution_permissions` 的同步关系。
- `test_contract_preparation.py`、`test_prompt_composer.py`、`test_scene_execution.py` 与 `test_write_pipeline.py` 还要共同守住 Prompt Contributions 边界：Service 必须先按 scene manifest 的 `context_slots` 收口为 exact set，Host 若收到未声明 slot 只能 warning + ignore，不能再把冗余 slot 升级成 scene 执行失败。
- 涉及 `AcceptedExecutionSpec` 的新测试，优先按 `model/runtime/tools/infrastructure` 四个分组构造与断言；不要再新增新的平铺 bag 夹具。
- `test_chat_service.py`、`test_prompt_service.py` 与 `test_scene_execution.py` 需要守住 `conversation.enabled=true` 的 scene 默认写入 `host_policy.resumable=True`，而非 conversation scene 继续保持 `False`。
- `test_prompt_service.py` 这类 Service contract 测试里，若只验证 `PromptService -> ExecutionContract` 的装配，不要再用 `SimpleNamespace` 伪造 `AcceptedSceneExecution` 内部字段；应直接构造真实 `SceneDefinition`、`ModelConfig` 与 `ResolvedExecutionOptions`，并通过测试 helper 把 `host` 收窄回 `StubHostExecutor` / `StubSessionRegistry` 后再断言内部记录。
- `test_scene_execution.py` 还需要守住 scene allowlist / max_iterations / max_consecutive_failed_tool_batches / temperature profile 的共享真源在 `dayu.execution.options`，避免 Service 与 Host 再各自维护一份规则。
- `test_scene_execution.py` 与配置加载相关测试还需要守住 CLI runner 已彻底禁用：`runner_type=cli` 应在模型加载或 Host 装配阶段显式失败，而不是继续被当成可用路径。
- 直接构造 `ResolvedExecutionOptions`、`AcceptedToolConfigSpec` 或 `PreparedAgentTurnSnapshot` 的测试，工具配置应通过 `toolset_configs` 进入契约；不要再把 `doc_tool_limits` / `fins_tool_limits` / `web_tools_config` 当成跨层字段夹带到 Host 或 contract snapshot。
- `test_scene_execution.py` 还要守住内部 `RunnerType` / `FallbackMode` 可提升为枚举承接，但配置快照和 JSON 边界仍保持原字符串值，不要把外部输入边界改造成枚举字面量协议。
- execution 运行配置的测试真源现在拆成三层：`dayu.contracts.runtime_config_snapshot` 负责跨层快照 TypedDict（`RunnerRunningConfigSnapshot` / `AgentRunningConfigSnapshot`）；`dayu.execution.options` 负责合并规则；`dayu.execution.runtime_config` 负责纯运行配置模型与快照转换函数。凡是直接构造 `ResolvedExecutionOptions` 的测试，应优先使用 `AgentRuntimeConfig`、`OpenAIRunnerRuntimeConfig`、`CliRunnerRuntimeConfig` 这组 execution 侧纯模型，不要再把 engine 实现类直接塞回 execution 层对象。
- `test_host_executor.py`、`test_run_registry.py`、`test_host_admin_service.py` 与 `test_web_routes.py` 需要共同守住 Host timeout 取消链路。`request_cancel()` 只记录 `cancel_requested_at` / `cancel_requested_reason`，终态 `cancel_reason` 必须等 Host 在 run 生命周期边界统一收敛后才写入；管理视图与 API 需要同时透出这两层信息。
- `test_host_executor.py` 与 `test_run_registry.py` 还要继续守住 orphan run 修复语义：startup cleanup 只能清理超过 grace period 的 dead-pid 活跃 run，不能误伤刚启动或仍在收尾的前台 direct operation；若同一 owner 的 run 被外部误判成 `orphan: owner process terminated`，后续成功收口必须允许修复回 `SUCCEEDED`，而异常路径也不能再被重复 `fail_run()` 掩盖成状态机错误。
- `test_host_executor.py` 还要守住 transcript 落库闸门：即使 Agent 本轮已经产出 `final_answer`，只要 run 在 transcript 持久化前被取消，`persist_turn()` 也必须跳过，不能把“已取消”run 的回答写进会话真源。
- `test_host_executor.py` 还要守住 `run_agent_and_wait()` 的同步聚合路径直接比较 `AppEventType`，不能退回依赖 `final_answer` / `warning` / `error` 这类字符串 value，否则应用层事件枚举改值时会出现静默失配。
- `test_host_executor.py`、`test_cli_running_config.py`、`test_reply_outbox_web_integration.py`、`test_wechat_daemon.py` 与 `test_write_pipeline.py` 还要共同守住取消消费语义：`Host.run_agent_and_wait()` 遇到 `AppEventType.CANCELLED` 必须抛出 `CancelledError`，不能伪装成空 `AppResult`；CLI 写作模式应返回显式取消退出码，Web reply outbox 不得提交取消前的 partial reply，WeChat 不得发送空兜底或残留 partial 内容，write pipeline 也不得对取消做重试或降级继续。
- `test_host_reply_outbox.py` 与 `test_reply_outbox_store.py` 需要共同守住三条边界：reply outbox 是独立于 pending turn 的第三套真源、Host internal success 不会自动入队 outbox、reply outbox 的状态流转必须只由显式提交与显式 delivery 回执驱动；其中 SQLite `submit_reply` 必须对同一 `delivery_key` 提供数据库级原子幂等提交，不能因为唯一键竞争把补投递/重试路径打成异常流程，`claim` 也必须是数据库级原子迁移，不能因为陈旧读取把同一条记录重复领取。
- 上述 reply outbox 状态机测试还要继续守住 `ack` 边界：`mark_delivered` 只能接受已 `claim` 的 `delivery_in_progress` 记录，不能绕过 `claim` 直接确认 `pending_delivery` / failed 状态；`delivery_attempt_count` 只能在 `claim` 时增长，不能被 `ack` 污染。
- `test_reply_delivery_service.py` 负责守住渠道层只能通过 `ReplyDeliveryService` 使用 reply outbox，不能重新把 Web / WeChat 之类的 UI 适配层直接耦合回 `Host` 门面或底层 store。
- `test_reply_outbox_web_integration.py` 与 `test_web_routes.py` 需要共同守住 Web 路径的边界：chat 最终答案先回到 Service 语义，再显式写入 reply outbox；FastAPI 只注入窄 Service，不回退到全局应用对象或直接管理 Host；对外 reply outbox API 必须暴露 `claim`，让 worker 按 `list -> claim -> ack/nack` 的顺序独占发送权。
- `test_web_routes.py` 还要守住 Web 路由的 Service 返回值契约：`create_chat_router()` / `create_fins_router()` 只能接受稳定的 `ChatTurnSubmission` / `FinsSubmission` DTO，且异步端点必须在创建后台任务前先拒绝空 submission、空 session_id 或非流式 execution/event_stream，并把这种内部契约破坏映射成 500。
- `test_web_routes.py` 这类 FastAPI 组合根测试，若通过 `sys.modules` 注入假的 `fastapi` / `pydantic` 模块，应在 `ModuleType` 边界集中 `cast(Any, module)` 后再挂 `FastAPI`、`APIRouter`、`BaseModel`；若依赖对象只用于验证 router 工厂接收的是哪一组窄 Service，可在 `create_fastapi_app()` 调用边界做一次协议收窄，不要散落 `SimpleNamespace` 假协议。
- `test_wechat_outbox_integration.py` 与 `test_wechat_daemon.py` 需要共同守住 WeChat 路径的边界：daemon 通过 `ReplyDeliveryService` 提交/claim/ack/nack 交付状态，reply 补投递不再复用 pending turn，也不能绕开 Service 直接写 Host reply outbox；同一个 `state_dir` 还必须保持 daemon 单实例锁，避免并发实例错误回收 `delivery_in_progress` 并造成重复交付；`.daemon.lock` 记录的 owner PID 也必须始终覆盖为当前实例，不能因为 append 模式把旧 PID 或锁区填充字节残留在文件里。
- `test_wechat_daemon.py` 还要继续守住 delivery worker 级策略：WeChat 只对网络/服务暂时性错误做有限次重试，`iLink ret != 0` 这类显式业务失败必须首轮收口为 `failed_terminal`，不能被误判成可无限补发。
- `test_wechat_main.py` 与 `test_wechat_service_manager.py` 需要共同守住 WeChat 用户级托管命令面的稳定语义，尤其是实例标签 `--label -> workspace/.dayu/wechat-<label>` 的映射、`service list` 仅枚举当前 workspace 下已安装实例，以及 `service start/restart/stop/status/uninstall` 与 launchd/systemd 后端的启动/重启边界不能混淆。
- `test_wechat_main.py` 还通过实际 CLI builder、service renderer 和两个 runtime lookup/list 调用点验证 strict installed-runtime parser：完整 long-option arity 与现有 CLI AST 对齐，身份词法错误明确拒绝，4097 字节和 NFD prompt 原 token 保留，installed legacy label/path 优先复用；测试只替换 manager 等现有外部边界。
- `test_workspace_paths.py` 的严格 state-root inventory 使用 pytest-owned 真实目录、FIFO/文件/链接和 held FD；取消、同代期限、不可读、身份变化和关闭故障均不能成为空成功。大小写双 slot 先核本机实际 inode 前置，另用明确合成底层名字/stat 事实分别验证不同 inode 保留、同 inode 冲突，未运行的平台不冒称实际通过；该测试不证明真实 launcher/process/manager 无 writer。
- `test_wechat_daemon.py` 还要守住 WeChat daemon 的状态文件 I/O 已通过 daemon 自持的串行适配器搬离 event loop，并且 shutdown 会等待已提交持久化请求收口完成。
- `test_wechat_daemon.py` 还要守住 iLink 载荷里的 `message_type` / `item.type` 解析边界：非数字字符串只能被安全视为非文本或跳过坏 item，不能因为裸 `int()` 崩溃打断 daemon 主循环。
- `test_wechat_daemon.py` 与 `test_wechat_outbox_integration.py` 还要共同守住 WeChat 的 ChatService 消费边界：daemon 只允许走 `submit_turn()`、`list_resumable_pending_turns()`、`resume_pending_turn()` 这组稳定 public contract，不能再回退到 `stream_turn()` 或 `hasattr`/`type: ignore` 兼容分支。
- `test_async_openai_runner.py`、`test_async_agent.py`、`test_host_executor.py`、`test_reply_outbox_web_integration.py`、`test_wechat_daemon.py` 与 `test_interactive_resume.py` 还要共同守住 `finish_reason=content_filter` 的稳定语义：Runner done summary 必须显式标记 `content_filtered` 与 `finish_reason`，Agent 不得继续续写但要保留 partial content，并通过 `final_answer.filtered` 把“受过滤完成态”透传到 Host、reply metadata 与 CLI/WeChat 可见提示。
- `test_async_openai_runner_call_paths.py`、`test_sse_parser.py` 与 `test_async_agent.py` 还要共同守住 Engine 取消传播链路：显式注入 `CancellationToken` 后，`AsyncOpenAIRunner` 必须在建连等待、响应体读取、重试 sleep 与 SSE 分块等待期间及时抛出 `CancelledError`；`AsyncAgent` 收到 runner 侧取消后不得再补发 `final_answer`。
- 上述取消传播测试还要继续守住两条资源清理边界：外层 asyncio task 被 `cancel()` / `wait_for()` 中止时，Runner / Parser 内部创建的等待子任务必须同步取消并收口；同一 `CancellationToken` 被多轮复用时，成功路径和异常路径都不能残留历史 `on_cancel` 回调。
- `test_async_openai_runner.py`、`test_async_openai_runner_call_paths.py`、`test_async_agent.py` 与相关集成测试还要共同守住 Runner 生命周期边界：`AsyncRunner` 测试桩必须实现异步 `close()`；`AsyncOpenAIRunner` 在同一 Agent run 的多轮 `call()` 中应复用实例级 `aiohttp.ClientSession`，只有 `runner.close()` 后才关闭并允许后续按需重建。
- `test_pending_turn_store.py`、`test_host_executor.py`、`test_chat_service.py`、`test_interactive_resume.py` 与 `test_wechat_daemon.py` 需要共同守住 pending `conversation turn` 才是 V1 恢复真源，而且真源必须是 Host-owned accepted/prepared snapshot；interactive / wechat 的恢复只能通过 Service 暴露的 `resume/list` 入口完成，不能回退到 transcript 或 UI 直连 Host 内部仓储。
- `test_pending_turn_store.py` 还需要守住 SQLite 同一 `session_id + scene_name` 槽位的并发 upsert 原子性；重复首写必须收敛为单条记录，不能因为唯一键竞争把恢复真源打成异常路径。
- `test_pending_turn_store.py` 还要守住 `record_resume_attempt` 达上限时必须在 `write_transaction` 契约下原子 `DELETE` 超限记录并抛 `ValueError`，不能让超限 pending turn 卡死 session/scene 槽位；并发多方调用只能有一方 UPDATE 成功、其他方抛 `ValueError` 且读不到残留。
- pending `conversation turn` 的测试还必须覆盖六条语义：resumable turn 被 Host 接受后就必须生成 `accepted_by_host` 真源；scene preparation 成功后要升级为 `prepared_by_host`，只有 transcript 成功持久化后才可推进 `sent_to_llm`；恢复 gate 只能放行 `FAILED` 或 `CANCELLED(timeout)` 的 source run；成功完成的 run 不得继续残留 pending turn；恢复请求必须显式匹配 pending turn 自身 `session_id`；WeChat daemon 的自动恢复只能处理当前 `state_dir` 对应 runtime identity 的记录。runtime 装配阶段还必须统一执行 Host-owned 启动恢复，然后才允许 interactive / wechat 继续做 pending turn 恢复；如果某个微信会话的 pending turn 仍无法恢复，daemon 必须显式拒绝该会话的新消息，而不能静默吞错后让同一槽位永久卡死；但若恢复失败后 Host 已经原子清理掉该 pending turn，interactive / wechat 必须放行当前会话继续前进，不能再用过期的 blocked 状态卡死 UI。daemon 侧还要把同实例遗留的 `delivery_in_progress` reply outbox 回收到可重试态，避免单条坏记录把整个微信服务启动打死。恢复 attempt 自增也必须由 Host 仓储原子守住 `max_attempts`，不能依赖 UI/Service 先读后判。
- 上述 pending `conversation turn` 原子性测试还要守住一条额外边界：只要取消发生在 transcript 持久化前，或 `persist_turn()` 自身失败，pending turn 都必须保持 `PREPARED_BY_HOST`，不能谎称 `SENT_TO_LLM`。
- 上述 pending `conversation turn` 收口测试还要守住成功提交边界：一旦 transcript 已成功持久化，source run 必须先 durable 地收口为 `SUCCEEDED`，后续 `sent_to_llm` / `delete_pending_turn` 清理失败最多留下不可恢复的脏 pending 记录，不能再把 run 打回 `FAILED` 并允许重复 resume。
- 上述 pending `conversation turn` 关键状态迁移与恢复分支还应保持 Host 侧 verbose 可观测性，至少覆盖 accepted/prepared/sent_to_llm 三阶段，以及 accepted/prepared 两条恢复入口。
- Host SQLite schema 发生非兼容变更时，测试要守住“启动期直接失败并提示删库重建”，不要把旧库残留留到运行中第一次读写某张表时才以 SQL 异常形式延迟爆炸。
- Host 与多轮会话的关键生命周期日志也属于稳定可观测性契约，至少要守住 session create/ensure/close、run register/start/cancel、transcript load/save，以及 conversation compaction 的调度与写回日志。
- 涉及 `AsyncAgent` 轮次命名时，Engine 测试要区分 `agent iteration` 与 `conversation turn`：`AsyncAgent` 事件、Tool Trace 与 `utils/analyze_tool_trace.py` 都应以 `iteration_id` / `iteration_*` 字段作为真源，禁止再把 Engine 内部轮次写成 `turn_id`。
- `test_sse_parser.py`、`test_async_openai_runner.py`、`test_async_agent.py` 与 `test_tool_trace.py` 还要共同守住 SSE 协议错误观测链路：流式 tool call 在 `arguments` 未闭合就失败时，解析器必须保留失败点前的部分 `tool_calls` 片段，Runner 必须把 `partial_tool_name / partial_tool_calls / request_id / attempt` 挂到错误 metadata，Agent 必须调用 trace recorder 产出 `sse_protocol_error` 记录，并让 `partial_arguments_ref` 指回 `raw_payloads/.../sse_error_*.json`。
- `test_cli_running_config.py` 负责守住 CLI 显式参数、`run.json`、`llm_models.json`、scene manifest、`toolset_registrars.json` 与 prompt assets 能否真正贯通到 `Service -> Host -> scene preparation -> Agent`，包括 `accepted_execution_spec`、最终 `AgentCreateArgs`、system prompt、`execution_permissions` 以及 toolset registrar adapter 到叶子 `register_*_tools` 参数的落地；这类测试应优先在 `build_async_agent` 边界替换 `MockAgent`，并在 registrar adapter 边界观察 `context.toolset_config` 与真实工具注册，而不是重新 mock 掉整条 runtime。
- `test_write_pipeline.py` 还要守住 write pipeline 的 scene 级环境变量闸门：模型环境变量校验必须收口在 `SceneContractPreparer` 这类 Service 内部真源，并按实际创建的 scene 惰性执行；未使用的 scene 不得提前阻断轻量模式。
- `test_cli_running_config.py` 还要守住 CLI 参数校验的退出契约：`setup_write_config()` 在缺失模板文件或 `--write-max-retries < 0` 时必须显式 `raise SystemExit(2)`，不能回退到站点级 `exit()`，以免嵌入环境与测试捕获语义漂移。
- `test_cli_running_config.py` 还要守住 CLI 写作薄入口的参数边界：`dayu.cli.main.run_write_pipeline()` 只接受真实执行所需的 `write_config` 与 `write_service`，不能继续保留 `workspace_config`、`running_config`、`model_config` 这类未消费的兼容关键字误导调用方。
- `test_toolset_registrar_coverage.py` 负责守住 toolset registrar 的数值反序列化边界：`ToolsetConfigSnapshot.payload` 中的字符串数字必须先通过统一 coercion helper 收口，再进入 doc/web/fins 专用 limits/config 对象。
- `test_cli_running_config.py`、`tests/fins/test_storage_split_repositories.py` 与 `tests/fins/test_sec_pipeline_download_stream.py` 还要共同守住财报存储边界：CLI 对“是否已有本地 filings”的判断，以及 SEC pipeline 对“是否已有 instance XBRL”的判断，都必须通过 `SourceDocumentRepositoryProtocol` 的仓储事实接口完成，不能回退到上层拼 `portfolio/...` 路径或自行扫目录。
- `tests/fins/test_storage_batch_recovery.py`、`tests/fins/test_storage_split_repositories.py`、`tests/engine/test_cli_running_config.py` 与 `tests/fins/test_sec_pipeline_helpers.py` 还要共同守住 batch/recovery 边界：隐藏工作目录只认 `workspace/.dayu/`，活动 batch 的 staging 读视图必须继续可见，而异常退出后的 `repo_batches` / `repo_backups` 残留只能由 storage 层按 journal 和文件状态自动恢复；恢复器的活跃性真源是 ticker 锁本身，不能把“owner 进程还活着”误提升成 batch 仍活跃的证据，也不能回退到 UI startup 的 `try/finally` 清理；ticker 锁与 recovery 锁的跨平台实现必须收敛到同一套文件锁真源，POSIX/Windows 都要保持真实互斥；`create_directories=False` 的只读探测不得触发 recovery 或写入 `.dayu`。
- `tests/application/test_host_admin_service.py` 与 `tests/application/test_web_routes.py` 还要守住 session source 受理边界：`HostAdminService.create_session()` 遇到非法 `source` 必须抛出 `ValueError`，`/api/sessions` 必须把它映射成 `400`；不能再把错误来源静默降级成 `web` 并污染 session 来源统计。
- `tests/fins/test_ground_truth_baseline.py`、`tests/fins/test_score_sec_ci.py` 与 `tests/fins/test_score_docling_ci.py` 还要继续守住 processed snapshot 边界：离线基线/评分工具只能通过 `ProcessedDocumentRepositoryProtocol` 发现样本、通过 `DocumentBlobRepositoryProtocol` 读取 `tool_snapshot_*.json`，不能在生产代码里回退到直接拼 `workspace/portfolio/{ticker}/processed/...` 或 `glob` 扫描目录。
- `tests/fins/test_score_sec_ci.py` 还要守住新的可喂性评分口径：active filing 缺少 processed，或 processed 文档缺少/破坏 `tool_snapshot_meta.json` 时，必须落到 completeness hard gate；其它 truth 快照缺失只能让对应维度记 0 分，不能再把整批评分直接打成异常退出。
- `test_conversation_memory.py` 还需要守住 Host conversation compaction runtime contract 的公开边界：conversation memory 只能调用显式公开的 compaction scene / agent 准备接口，不能再通过 `object` 请求或跨模块受保护方法拼装 Agent。
- `test_conversation_store.py` 还要守住 `dayu.host._coercion` 是 Host 内部共享字符串元组规范化真源，避免 `conversation_memory.py` 与 `conversation_store.py` 再各自复制 `_coerce_string_tuple()` 逻辑。
- `test_write_pipeline.py` 与相关 prompt/runtime 装配测试里的 fake 不应再用宽 `SimpleNamespace` 冒充 `WorkspaceResourcesProtocol`、`ResolvedExecutionOptions`、`SceneExecutionAcceptancePreparer` 或 `HostExecutorProtocol`；优先复用强类型 helper，并在测试边界显式 `cast` 到稳定协议视图。
- `test_write_pipeline.py` 还要继续守住 `confirm -> repair contract -> repair executor` 这条处置链：`confirmed_missing` 必须被代码侧收口成 `delete_claim`，repair 不得再把这类 claim 弱化后保留；对应 patch 也不得使用 `substring` 只删半句，至少要命中完整 line / bullet / paragraph。删除整段或整行后若只留下缩进空白行、空 bullet 或多余空行，也必须由 executor 侧 cleanup 统一收口，不能把结构残片留给模型善后。
- `test_write_pipeline.py` 还要继续守住 `E3` 的收口边界：当 evidence line 自己指向不存在、不可定位或明显不属于当前 ticker 的来源时，这不是可 confirm 的 `E1/E2` 缺证，也不是可局部补锚的 `S7`；代码侧必须强制把它收口成 `regenerate_chapter` / `chapter_regenerate`，不能让自定义 `repair_contract` 再把它降回局部 patch。
- `test_write_pipeline.py` 还要守住证据锚点轻量修复的可观测性边界：`maybe_rewrite_evidence_anchors()` 即使在后验校验失败回退原文时，也必须把 `attempted/applied/failure_reason` 显式写入 `process_state.latest_anchor_rewrite` 与历史记录，不能再让调用方只能靠正文是否变化去猜测“未尝试”和“尝试失败”。
- `test_write_pipeline.py` 还要守住 manifest 文件锁的跨平台边界：`artifact_store._manifest_file_lock()` 在 POSIX 必须继续走 `fcntl.flock()`，在 Windows 必须改用 `msvcrt.locking()` 提供真实互斥；其中 blocking 语义必须显式轮询直到拿到锁，不能退回 `LK_LOCK` 那种有限次重试；如果当前平台两种实现都不可用，也必须显式失败，不能静默跳过锁操作。
- `test_write_pipeline.py` 还要守住审计模块拆分边界：`audit_formatting.py` 只放 Markdown 文本操作（标题/证据行/内容提取/patch 匹配），`audit_rules.py` 只放审计决策真源（解析/规则/修复合同/复核合并），`audit_evidence_rewriter.py` 只放证据锚点重写。三个模块之间的依赖方向是 `formatting ← rules` 和 `formatting ← evidence_rewriter → rules`，不允许反向。
- `test_write_pipeline.py`、`test_write_service.py`、`test_host_executor.py` 与 `test_contract_preparation.py` 还要共同守住新的并发等待契约：`write_pipeline` 顶层 hosted run 不得再占用 `write_chapter`；写作 scene 只能通过 contracts 层的 `concurrency_acquire_policy=unbounded` 向 Host 声明“无限等待”意图，不能反向依赖 Host 私有 governor 或 `llm_api` 细节；非写作路径继续走 `host_default`。
- `test_concurrency.py`、`test_host_executor.py` 与 `test_host_executor_lane_stacking.py` 还要共同守住 Host 并发治理真源：permit 等待必须同时具备“可取消”和“运行中自回收 dead-PID stale permit”两条能力，避免再把 Service 侧的一次性启动清理当成根修复。
- `test_cli_running_config.py` 和 `test_cli_interactive_coverage.py` 还要守住 CLI 模块拆分边界：`arg_parsing.py` 只放 argparse 参数定义和解析器构建，`dependency_setup.py` 只放数据类型定义、配置解析和 Service 构建，`commands/` 承担各子命令执行，`main.py` 只做命令分发。monkeypatch 路径必须指向被调用函数所在的实际模块命名空间（例如 `_build_fins_ops_service` 在 `dayu.cli.commands.fins` 被调用，patch 应指向 `dayu.cli.commands.fins._build_fins_ops_service`），不允许通过包级 re-export 或旧 `main.py` seam 绕行。
- `test_wechat_main.py` 还要守住 WeChat 模块拆分边界：`arg_parsing.py` 只负责参数解析与上下文收口，`runtime.py` 只负责 WeChat 运行时装配与 service/runtime helper，`commands/` 承担 `login / run / service` 子命令执行，`main.py` 只做命令分发。monkeypatch 必须 patch 到真实被调用模块（例如 `_has_persisted_wechat_login` 在 `dayu.wechat.commands.service` 被调用时，应 patch `dayu.wechat.commands.service._has_persisted_wechat_login`，不能回退去 patch 旧 `main.py` seam 或其他转发层）。
- `test_entrypoints.py` 还要守住 CLI / WeChat 的冷启动边界：导入 `dayu.cli.main` 时不得抢先导入 `dayu.cli.commands.*`、`dependency_setup` 这类重运行时模块，导入 `dayu.wechat.main` 时也不得提前拉起 `dayu.wechat.daemon`；`--help` 与 `dayu-cli init` 这类薄入口必须继续保持“主入口只分发、命令模块按需导入”的结构。
- `test_chat_service.py` 这类 Service/Host 边界测试里，如果断言必须观察 Host 内部 stub（如 `_executor`、`_run_registry`、`_pending_turn_store`），应先通过测试 helper 把 `ConversationalExecutionGatewayProtocol` 显式收窄到测试用具体 `Host` / stub 类型；不要把私有属性访问直接散落在测试正文里。
- `tests/application/conftest.py` 这类共享夹具文件必须直接跟随 `HostExecutorProtocol` / `SessionRegistryProtocol` 演进；像 `StubHostExecutor.run_operation_stream/run_operation_sync` 这类泛型返回签名、以及 `StubSessionRegistry.close_idle_sessions()` 这类新协议方法，应优先在共享夹具真源补齐，而不是在每个下游测试里重复 `cast` 或 `type: ignore`。
- 项目级 `tests/conftest.py` 这类 import 兼容夹具若需要预加载模块，也要先显式断言 `ModuleSpec/loader` 非空，再在 `ModuleType` 边界集中 `cast(Any, module)` 后补动态别名；不要把 `spec.loader` 的可空分支或动态属性赋值散落到正文。
- `test_cli_interactive_coverage.py` 这类 CLI UI 测试里的 fake session 应直接实现 `ChatServiceProtocol` / `PromptServiceProtocol` 公开方法（如 `submit_turn`、`resume_pending_turn`、`list_resumable_pending_turns`、`cleanup_stale_pending_turns`、`submit`），不要继续只靠旧的 `stream/stream_turn` 形态再由测试把对象硬塞进 `interactive_ui`。
- `test_sse_parser.py` 与 `test_sec_pipeline_download.py` 这类 Engine/Fins 装配测试，遇到 `ClientResponse`、`AsyncOpenAIRunnerRunningConfig`、`SecDownloader` 等生产签名时，优先在测试装配边界用 helper 做一次显式类型收窄；不要为了消除 pyright 报错去让测试 stub 继承不匹配的生产实现类，尤其不要把同步 stub 硬继承到异步 downloader 真源上。ticker 市场识别一律对齐 `dayu.fins.ticker_normalization.normalize_ticker` 真源，需要 stub 时在消费者模块路径上 `monkeypatch.setattr(module, "normalize_ticker", ...)` 返回自造 `NormalizedTicker`，不要重造识别类。
- Engine 内部测试如果必须直接构造 `AgentRunningConfig` 或 `AsyncOpenAIRunnerRunningConfig`，应从各自定义模块导入，不要再依赖 `dayu.engine` 的聚合导出面；跨层 runtime config 快照真源在 `dayu.contracts.runtime_config_snapshot`，纯运行配置值对象与转换函数在 `dayu.execution.runtime_config`。
- `tests/fins/test_bs_report_form_common.py` 这类 processor 单测里，`Source` dummy 应保持普通类做结构兼容；`XBRL`、`_TableBlock` 等实现类型应在测试装配边界集中 `cast` / helper 收窄，不要把 `SimpleNamespace` 直接写进处理器字段或方法签名。
- `tests/engine/test_bs_processor.py` 这类基础 processor 搜索测试里，`SearchHit.section_ref/snippet` 等非必填字段也应通过 helper 安全读取；不要在基础回归里裸下标访问，否则很容易和 `search_utils` 一类文件重复产生同源 TypedDict 错误。
- `tests/engine/test_bs_processor_coverage.py` 这类覆盖补丁测试里，不要复用同名测试函数；传给 `_safe_table_text()` 的 `table_tag` 也要先断言非空，再把 BeautifulSoup 的可选返回值传进内部 helper。
- `tests/engine/test_html_processing_pipeline.py` 这类 HTML 管线测试若通过 `ModuleType` 注入假的 `trafilatura/readability/html2text` 模块，应像 FastAPI 组合根测试一样在模块边界集中 `cast(Any, module)` 后再挂 `extract/Document/HTML2Text`，不要直接对 `ModuleType` 动态赋属性。
- `tests/engine/test_docling_processor_helpers.py` 这类 Docling helper 测试里的 source 桩，应直接补齐 `Source` 协议要求的 `uri/media_type/content_length/etag/open/materialize` 最小集合；不要为了只测 `_sniff_docling_json()` 就继续传半截 source 对象。
- `tests/engine/test_markdown_processor_coverage_supplement.py` 这类 Markdown 搜索覆盖测试里，`SearchHit.section_title` 等可选字段也应通过 helper / `.get()` 安全读取，不要把搜索结果里的可选键当成必填键直接下标访问。
- `tests/fins/test_sec_pipeline_process_filing_source.py` 这类 pipeline + processor registry 测试里的 fake processor 应直接对齐 `DocumentProcessor` 稳定协议；只有故意验证“缺失 parser version”这类负例时，才允许在 `registry.register(...)` 边界做一次显式 `cast(type[DocumentProcessor], ...)`。市场识别一律通过 `normalize_ticker` 真源，在消费者模块路径上 monkeypatch 返回自造 `NormalizedTicker`，不要再引入 fake resolver 类。
- `tests/engine/test_processor_registry.py` 这类 registry 单测里的 dummy processor，也要补齐 `DocumentProcessor` 公共基元（`get_parser_version`、`list_sections`、`list_tables`、`read_section`、`read_table`、`get_section_title`、`search`、全文接口）；不要再用只实现 `supports/__init__` 的半截 fake 去注册。
- `tests/engine/test_processor_registry_builder.py` 这类 registry builder 测试里，若 `list_processors()` 返回的是 `dict[str, object]` 视图，就在断言边界单次 `cast` 后再做 `int(...)` 之类窄化；不要把 `object` 直接传给数值转换函数。
- `tests/engine/test_tools_base.py` 这类 tools/base 负例测试里，若故意给 `build_tool_schema()` 或 `@tool(..., truncate=...)` 传错误类型，只在该负例调用边界单次 `cast(Any, ...)`；不要让非法参数的弱类型输入污染其它测试分支。
- `tests/engine/test_truncation_manager.py` 这类 TruncationManager 负例测试里，若故意构造包含非字符串 key 的嵌套字典以覆盖失败分支，只在该单个调用边界做一次 `cast(Any, ...)`；不要把非契约输入扩散到其它正常路径测试。
- `tests/engine/test_argument_validator.py` 这类参数校验负例测试也应沿用同一原则：故意传非法 schema/object 形状时，只在该负例调用边界单次 `cast(Any, ...)`，不要让错误类型输入扩散到正常路径断言。
- `tests/engine/test_conversation_memory.py` 这类 Host conversation 测试里，`PreparedSceneState` 装配应优先使用真实 `ModelConfig` / `AgentCreateArgs` / `ToolRegistry`，并通过单次 helper 收窄 `PromptAssetStoreProtocol`；`AgentMessage` 断言则应通过 helper 读取 `role/content`，不要继续裸下标访问联合 TypedDict。
- `tests/engine/test_conversation_memory.py` 与 `tests/application/test_scene_execution.py` 这类 Host compaction / scene 装配测试，如果需要观察 `PreparedSceneState.tool_registry` 或 `ConversationCompactionAgentHandle.agent`，应在测试边界收窄到 Host 自有协议，而不是把 `AsyncAgent`、`ToolRegistry` 具体实现类型继续塞进 Host 共享协议位置。
- `tests/fins/legacy_repository_adapters.py` 这类测试兼容层模块也要跟随窄仓储协议演进：`Protocol` 方法体要显式 `...`，适配器签名要对齐 `SourceDocumentRepositoryProtocol` / `ProcessedDocumentRepositoryProtocol`，不能继续留 `object -> object` 的旧壳子。
- `tests/engine/test_search_utils_coverage.py` 这类搜索工具测试里，`SearchHit` 输入和断言都应通过 helper 在测试边界统一收窄 / 读取；不要直接把 `list[dict[str, object]]` 传进 `enrich_hits_by_section()`，也不要裸下标访问 `section_ref` / `snippet` / `page_no` 这类非必填字段。
- `tests/engine/test_search_utils_evidence.py` 这类 evidence/token-fallback 测试同样应把 `hits_raw` 先统一收窄为 `list[SearchHit]`，然后用 helper 读取 `section_ref` 等非必填字段，避免同一类 TypedDict 漂移在相邻测试文件重复出现。
- `tests/engine/test_search_utils.py` 也应沿用同一套 `SearchHit` helper 规则；不要在基础行为测试里重新退回 `list[dict[str, object]]` 或裸访问非必填字段，否则同一错误簇会在 coverage / evidence / base 三个文件来回出现。
- `tests/fins/test_upload_company_meta.py` 这类 company meta 写入测试里的仓储桩，应直接实现 `CompanyMetaRepositoryProtocol` 需要的 `scan_company_meta_inventory` / `resolve_existing_ticker` / `get_company_meta` / `upsert_company_meta`，并让 `captured` 保持 `CompanyMeta | None`，不要再退回 `object`。
- `tests/application/test_fins_service.py` 这类 Service runtime 测试里的 fake fins runtime，应直接补齐 `FinsRuntimeProtocol` 的公开方法；如果断言需要观察 `Host` 内部 executor，也要先通过 helper 收窄到测试 stub，再读 `last_spec` 这类测试字段。
- `tests/fins/test_docling_upload_service.py` 这类上传服务测试里，`build_fs_storage_test_context()` 的返回值应保持强类型 `FsStorageTestContext`，初始化负例参数与动态注入模块属性则在测试边界单次 `cast` 收窄，不要把 helper 返回值退回 `object`。
- `tests/fins/test_fins_tools_registry.py` 这类 legacy adapter + registry 装配测试里的 fake processor registry，应直接对齐 `LegacyProcessorRegistryProtocol` 的稳定签名，尤其是 `create()` / `create_with_fallback()` 的 `source: Source` 参数与 fallback 回调；不要再把私有 `DummySource` 写进公开协议位置。
- `tests/fins/test_sec_downloader.py` 这类 downloader 回调测试里的 `store_file` 测试桩，应按生产真源声明 `BinaryIO` 输入；只想覆盖 `_safe_header()` 这类 helper 时，也优先传真实 `httpx.Response`，不要手写不满足库类型的伪响应对象。
- `tests/engine/test_async_openai_runner_utils.py` 这类 Runner 辅助测试里，`ClientResponse` 输入、`AgentMessage` 列表与 `ToolExecutor` 测试桩都应在测试边界统一收窄；不要继续把 `SimpleNamespace` / `list[dict[str, str]]` / 缺半截协议方法的 executor 直接传给 `_calculate_backoff()`、`call()` 或 `set_tools()`。
- `tests/engine/test_async_agent_utils.py` 这类 `AsyncAgent` 辅助方法测试里的 runner 桩，也要补齐 `AsyncRunner.call()` 最小签名；即使测试本身不消费事件流，也不要传缺半截协议方法的 runner。
- `tests/engine/test_async_openai_runner_call_paths.py` 这类 Runner 调用路径测试里的 executor 桩，也应直接补齐 `ToolExecutor` 的稳定公开方法，尤其是 `execute(..., context=...)`、`clear_cursors()`、`get_dup_call_spec()`、`get_execution_context_param_name()` 与 `register_response_middleware()`；不要再把只够当前断言路径的半截 executor 传进 `set_tools()`。
- `tests/engine/test_async_openai_runner.py` 这类 Runner 主路径测试也应沿用同一边界：dummy executor 直接补齐 `ToolExecutor` 稳定方法，SSE 假响应通过 helper 在测试边界收窄为 `ClientResponse`，而传给 `runner.call()` 的消息列表则先统一收窄为 `list[AgentMessage]`；不要把半截 executor、裸 `FakeSSEResponse` 或 `list[dict[str, str]]` 直接送进公开入口。
- `tests/engine/test_async_cli_runner_utils.py` 这类 CLI Runner 辅助测试里，`_parse_json_event()` 的结果要先通过 helper 断言非空再传入 `_annotate_event()`；`_format_messages()` 输入应显式收窄为 `list[AgentMessage]`，而 `set_tools()` 若只验证 warning 语义，也应传满足 `ToolExecutor` 协议的最小桩，不要直接塞 `object()`。
- `tests/engine/test_async_cli_runner.py` 这类 CLI Runner 主路径测试也应沿用同一条边界：`set_tools()` 传最小 `ToolExecutor` 桩，`call()` / `_format_messages()` 的输入先统一收窄为 `list[AgentMessage]`，不要在基础行为测试里重新退回 `object()` 或 `list[dict[str, str]]`。
- `tests/engine/test_async_cli_runner_streaming.py` 这类 CLI Runner 流处理测试里，传给 `runner.call()` 的消息列表也应统一通过 helper 收窄为 `list[AgentMessage]`，不要继续直接传 `list[dict[str, str]]`。
- `tests/engine/test_tool_registry_prompt.py` 这类 prompt/tool snapshot 测试里，给函数挂 `__tool_tags__` 之类动态属性时，应在测试边界集中 `cast(Any, func)` 后再赋值，不要直接在 `FunctionType` 上裸写未知属性。
- `tests/engine/test_cancellation.py` 这类并发/取消原语测试里，不要依赖 `threading.atomic` 这类不存在或不可移植的 API；计数或同步需求统一用 `Lock + list/int` 这类标准库可移植原语表达。
- `tests/engine/test_docling_processor.py` 这类 processor 返回值测试里，`SectionSummary` / `TableContent` / `SearchHit` 的可选字段应通过 `.get()` 或 helper 读取；只有故意制造非法 `page_range` 之类负例时，才允许在测试边界对内部 block 做一次显式 `cast(Any, ...)` 注入异常值。
- `tests/engine/test_tool_registry_v2.py` 这类 ToolRegistry 边界测试里，给工具函数挂 `__tool_extra__` 这类动态属性时，应集中通过 helper 在测试边界做一次 `cast(Any, func)`；若故意验证 `execute()` 的非法 arguments 分支，也只在该负例调用点做单次收窄，不要把错误类型输入扩散到其它测试夹具。
- `tests/fins/test_sec_pipeline_process.py` 这类 pipeline 离线导出测试应通过 `monkeypatch.setattr(workflow_module, "normalize_ticker", ...)` 在消费者模块路径上替换市场识别真源；测试仓储 core 上的 `portfolio_root` / `create_filing()` 访问则通过 helper 在边界集中收窄，不要在 helper 签名里继续裸用 `object` 后直接点属性。
- `tests/fins/test_cn_pipeline_helpers.py` 这类 CN pipeline helper 测试同样应把 `build_storage_core()` 返回值先收窄到最小仓储协议，再访问 `portfolio_root/create_filing/create_material`；不要在 helper 签名里继续保留 `object` 后直接点属性。
- `tests/fins/test_sec_pipeline_process_material.py` 这类 material 处理测试也应复用同一原则：市场识别统一对齐 `normalize_ticker` 真源（在 workflow 模块路径上 monkeypatch），fake processor 直接补齐 `DocumentProcessor` 的全文/章节/表格稳定接口，测试仓储则通过最小协议 helper 收窄 `portfolio_root` / `create_material()`，不要把 `build_storage_core()` 返回值继续当成 `object` 使用。
- `tests/fins/test_cn_pipeline_process.py` 这类 CN pipeline 离线处理测试里的 fake processor，也应像 SEC 对应测试一样直接补齐 `DocumentProcessor` 的章节/表格/搜索/全文稳定接口；源文档仓储访问则继续通过最小协议 helper 收窄，避免 `processor_cls` 和 `repository` 两头同时漂移。
- `tests/fins/test_bs_def14a_processor.py` 这类专项 processor 单测里，marker 列表应显式按 `list[tuple[int, str | None]]` 构造；`Source` dummy 也要补齐 `content_length/etag` 等稳定字段，避免为了偷懒用半截 source 桩反复触发协议不匹配。
- `tests/fins/test_tool_snapshot_export_helpers.py` 这类 tool snapshot helper 测试里，company/blob 仓储桩应直接补齐 `CompanyMetaRepositoryProtocol` / `DocumentBlobRepositoryProtocol` 的稳定方法与签名；只有故意喂非法 `financial_statement_calls` 或 concrete service 参数时，才在单个负例调用边界做一次 `cast`，不要把半截仓储桩散落到多个 helper 断言里。
- `tests/fins/test_tool_snapshot_export.py` 这类 legacy snapshot 导出测试里的 fake repository，`store_file()` 句柄签名也要对齐 `SourceHandle | ProcessedHandle` 的联合稳定边界；不要只按 `ProcessedHandle` 写死，否则 legacy adapter 测试会反复与主仓储协议脱节。
- `tests/fins/test_fins_tools_service_helpers_coverage.py` 与 `tests/fins/test_search_mode_and_scale.py` 这类通过 legacy adapter 初始化 `FinsToolService` 的测试里，fake repository / fake processor registry 也要直接补齐 `LegacyReadRepositoryProtocol` / `LegacyProcessorRegistryProtocol` 所需的最小方法，不要只实现当前断言路径碰巧会走到的半截仓储或半截 registry。
- `tests/fins/test_search_mode_and_scale.py` 这类搜索测试中的命中列表，应显式收窄为 `list[SearchHit]`，而不是 `list[dict[str, ...]]`；若处理器桩记录查询词，也应让 `search_calls` 直接保持非空 `list[str]`，避免 `Optional[list[str]]` 在断言里反复触发无意义的 `len(...)` 报错。
- `tests/fins/test_ingestion_service.py` 这类流水线事件测试里，`DownloadEvent` / `ProcessEvent` 的 `event_type` 应统一使用 `DownloadEventType` / `ProcessEventType` 枚举成员，不要再传裸字符串常量。
- `tests/fins/test_cn_pipeline_coverage_extra.py` 这类 `CnPipeline` 覆盖测试里，即使当前断言不关心 registry 行为，也应传真实 `ProcessorRegistry` 或最小兼容桩，不要再把 `object()` 直接塞进构造器。
- `tests/fins/test_processing_helpers.py` 这类处理辅助函数测试里，若 helper 参数要求具体 `ProcessorRegistry` 或 `ProcessedDocumentRepositoryProtocol`，优先让测试桩直接继承真注册表或补齐仓储稳定方法与返回类型，而不是继续把 `create_processed/update_processed` 写成半截 `None` 返回。
- `tests/fins/test_html_financial_statement_common.py` 这类 HTML 财务报表共享层测试里，`FinancialStatementResult.statement_locator` 及其 `row_labels` 这类可选/宽类型字段，应通过 helper 安全读取并收窄，不要在断言里直接把可选键和 `object` 视图当成强类型结构使用。
- `tests/fins/test_financial_enhancer_coverage.py` 这类财务增强负例测试里，若故意验证 `headers` 含 `None` 的兼容分支，只在该调用边界单次 `cast(Any, ...)`；不要把 `list[str | None]` 直接扩散到正常签名路径。
- `tests/fins/test_bs_ten_q_processor_constructor.py` 这类专项处理器构造测试里的 source 桩，也要补齐 `content_length/etag` 等 `Source` 稳定字段，不要因为只验证构造代理逻辑就传半截 source。
- `tests/fins/test_six_k_section_processor_coverage.py` 这类 6-K 覆盖测试里，`FinancialStatementResult.reason`、`table.section_ref` 等非必填字段应通过 helper / `.get()` 安全读取；不要在断言里直接用裸下标把 TypedDict 可选键当必填键访问。
- `tests/fins/test_local_file_store.py` 这类本地文件存储测试里，自定义 `BytesIO` 子类应保持与基类一致的 `read(size: int | None = ...)` 签名，不要把标准库 IO 基类方法缩窄成更强约束。
- `tests/fins/test_sec_report_form_processors_coverage.py` 这类专项处理器覆盖测试里，`processor_cls` 参数应显式收窄到真实报告处理器类联合，而不是 `Type[object]`；传给 `_has_minimum_twenty_f_item_quality()` 的标题列表也应按 `list[str | None]` 构造，避免在 20-F 质量门禁测试里反复触发 list 不变性报错。
- `tests/fins/test_processor_registry_builder.py` 这类 fins registry builder 测试，也应沿用 engine 对应文件的同一规则：`list_processors()` 返回的 `priority` 若仍是 `object` 视图，就在断言边界单次 `cast` 后再做数值比较。
- `tests/fins/test_sec_6k_rule_diagnostics.py` 这类诊断脚本测试里，若 `kwargs` 被故意声明成宽 `object` 以覆盖入口边界，真正消费 `tickers/document_ids` 这类字段时应在该读取点单次收窄，不要直接把 `object` 传给 `list(...)` 或其它 iterable API。
- `tests/fins/test_sec_pipeline_http_cache.py` 与 `tests/fins/test_sec_pipeline_rejection_registry.py` 这类 `SecPipeline` 测试里的市场识别，应通过 monkeypatch 在消费者 workflow 模块路径上替换 `normalize_ticker`，不要再引入 fake resolver 类，也不要向 `SecPipeline(...)` 构造器传入任何识别器注入参数。
- `tests/fins/test_sec_pipeline_download_stream.py` 这类下载流测试同样要沿用真实构造边界：市场识别对齐 `normalize_ticker` 真源（在 workflow 模块路径上 monkeypatch），fake downloader 直接继承 `SecDownloader` 并对齐 `download_files_stream()` 的 `store_file` 签名；不要把“长得像下载器”的普通类直接塞进 `SecPipeline(...)`。
- `tests/fins/test_section_semantic.py` 这类 section semantic 测试里，`resolve_section_semantic()` 返回的标题是 `str | None`，在做子串断言前要先显式断言非空，不要直接对可空字符串做 `in` 判断。
- `tests/application/test_execution_runtime_config.py` 这类运行配置快照测试里，`build_runner_running_config_from_snapshot()` 的返回值在断言 OpenAI 字段前要先显式收窄到 `OpenAIRunnerRuntimeConfig`；构造 `AgentRuntimeConfig` 时也应直接使用 `FallbackMode` 枚举，而不是再传裸字符串。
- `tests/application/test_cancellation_bridge.py` 这类 Host polling 测试里的 mock run registry，如果只实现了 `get_run()` 这一条被测路径，可在 `CancellationBridge` 构造边界单次 `cast(RunRegistryProtocol, ...)`；不要为消除 pyright 报错把整套 `RunRegistryProtocol` 在测试里机械复刻一遍。
- `tests/engine/test_tool_registry_extra.py` 这类 ToolRegistry 附加分支测试里，动态 `__tool_extra__` 元数据与故意无效的 truncate spec 都应在 helper / 负例边界集中收窄；response middleware 的 `context` 参数也要直接按 `ToolExecutionContext | None` 声明，避免再次退回宽 `dict | None`。
- `tests/engine/test_markdown_processor.py` 这类 MarkdownProcessor 基础行为测试，也应沿用同一套 `SearchHit` helper 规则：对 `section_ref`、`snippet` 这类非必填字段统一通过 helper / `.get()` 安全读取，不要在基础断言里退回裸下标访问可选键。
- `tests/application/test_reply_outbox_web_integration.py` 这类 Web reply outbox 集成测试里，若用假 `fastapi` / `pydantic` 模块装配 router，应像 `test_web_routes.py` 一样在 `ModuleType` 边界集中 `cast(Any, module)` 后挂属性；Host 注入与 route handler 返回值也要分别在构造点、`asyncio.run(...)` 调用点收窄到真实协议 / `ReplyDeliveryView`，不要把 `object` / 宽 `Coroutine` 类型一直带到断言阶段。
- `tests/application/test_wechat_daemon.py` 与 `tests/application/test_wechat_outbox_integration.py` 这类 WeChat 路径测试里的 fake chat service，也应直接补齐 `ChatServiceProtocol` 的 `submit_turn` / `resume_pending_turn` / `list_resumable_pending_turns` / `cleanup_stale_pending_turns`；对 `ExecutionDeliveryContext.filtered`、`wechat_runtime_identity` 这类非必填字段则通过 helper / `.get()` 安全读取，不要在断言里裸下标访问。
- `tests/integration/test_config_loader_e2e.py` 这类 ConfigLoader 端到端测试里，联合模型配置上的 `runner_type`、`headers` 等非必填键应通过 `.get()` 与 helper 收敛后再断言；不要把 `CliModelConfig | OpenAICompatibleModelConfig` 的联合直接当成所有键都存在的字典来裸下标访问。
- `tests/application/test_write_service.py` 这类写作服务测试不应再用 `SimpleNamespace` 伪造 `WorkspaceResourcesProtocol` 或 `SceneExecutionAcceptancePreparer`；优先复用真实 `WorkspaceResources`，并用最小强类型 fake 实现 config loader / prompt asset store / scene acceptance preparer。
- `tests/application/test_scene_execution.py` 这类 Host scene 装配测试里，`workspace` 应直接使用真实 `WorkspaceResources`；如果要覆盖 `config_loader` 行为，就提供最小 `ConfigLoaderProtocol` 桩，不要在协议属性位上回填 `SimpleNamespace` 或 `object`。
- `tests/engine/test_write_pipeline_contracts.py` 这类写作流水线 contract 测试里的 helper，应优先接真实 `TemplateChapter` 之类稳定模型，而不是用 `object` 再直接点属性访问 `chapter_contract`。
- `tests/application/test_host_commands.py` 这类宿主管理测试若需要断言默认 `Host` 内部组件，应通过 helper 在测试边界把 `_executor` / `_session_registry` 收窄到 `DefaultHostExecutor` / `SQLiteSessionRegistry` / `HostStore`，不要把协议视图上的私有属性访问直接散落在正文。
- `tests/application/test_event_bus.py` 这类 EventBus 测试里，若要覆盖内部慢消费者/队列溢出分支，应先把 `subscribe()` 返回值通过 helper 收窄到内部 subscription 实现，再操作 `_queue/try_put()`；`run_registry` 若只为 session 过滤提供 `get_run()`，也应在 `AsyncQueueEventBus(...)` 构造边界单次收窄为 `RunRegistryProtocol`。
- `tests/engine/test_async_openai_runner_tools.py` 这类 Runner 工具批次测试里的 dummy executor，应直接补齐 `ToolExecutor` 协议缺失的方法；若需要故意返回非法工具结果，也应在 `execute()` 返回点做单次 `cast`，而不是保留与协议冲突的返回签名。
- `tests/engine/test_async_agent_coverage_extra.py` 这类 `AsyncAgent` 补充覆盖测试也应沿用同一原则：runner 桩的 `call()` 入参显式写成 `list[AgentMessage]`，tool executor 桩补齐 `execute/get_dup_call_spec/get_execution_context_param_name/register_response_middleware` 等稳定方法；`run_messages()` 输入统一通过 helper 构造强类型消息。
- `tests/engine/test_sec_processor.py` 这类 SEC processor 测试里，`TableSummary` / `SearchHit` / `FinancialStatementResult` / `XbrlFactsResult` 的可选字段访问都应通过 helper 收口；fake XBRL query provider 若只想覆盖 `_infer_units_from_xbrl_query()` / `_query_facts_rows()`，应在测试边界单次收窄为 `XBRL`，不要散落 `type: ignore[arg-type]`。
- `tests/engine/test_sec_processor.py` 在 `SecProcessor` 拆分或装配链调整时，还要继续守住全文回退语义：单全文章节预加载与运行时 `get_full_text()` 两条路径都必须在 `document.text()` 为空时统一回退到原始 HTML 抽文，避免 `20-F/iXBRL` 文档重新产出空全文。
- `test_web_tools.py` 需要守住 web fetch 的机械恢复规则：requests 侧 `Accept-Encoding` 只能声明当前运行时真的支持的编码；立即 `meta refresh` 要在抓取层继续跟随，且每一跳都要按剩余 budget 重算 timeout；不支持的内容编码、timeout、部分 SSL/TLS 握手失败、一小组浏览器更容易恢复的 `412/521` 类状态，以及带前端壳页特征的 challenge/抽取失败，都要优先导向既有浏览器回退，而不是把脏 HTML 继续送进正文抽取。
- `test_web_tools.py` 还要守住取消语义：requests 主路径要在 warmup、probe、下载、meta refresh 跟随与正文转换的阶段边界观察 linked `CancellationToken`；走到浏览器回退时，同一执行令牌也必须继续透传。
- `test_web_tools.py` 还需要守住第二阶段下沉后的 HTTP 真源：timeout/session 相关 helper 的真源在 `dayu.engine.tools.web_http_session`，内容编码与字符集解析真源在 `dayu.engine.tools.web_http_encoding`；新增 monkeypatch 或直接导入时不要再默认绑回 `web_tools.py` 本地实现。
- `test_web_tools.py` 还需要守住第二阶段继续下沉后的 fetch 编排真源：warmup、content-type probe、HTML/Docling 路由、meta refresh 跟随与 requests->browser 升级判定的真源在 `dayu.engine.tools.web_fetch_orchestrator`；`web_tools.py` 里的同名函数现在只是兼容测试锚点的薄包装。
- `test_web_tools.py` 与 `test_web_playwright_backend.py` 还需要共同守住第三阶段下沉后的 Playwright 真源：浏览器单例、子进程 worker、storage state 解析、deadline 预算与浏览器回退执行的真源在 `dayu.engine.tools.web_playwright_backend`；`web_tools.py` 中对应函数现在主要承担兼容包装职责，而 backend 真源分支应优先在专门测试文件中直接覆盖。
- `test_web_tools.py` 还需要守住 Playwright 的硬收口：默认回退执行应优先在子进程边界内完成，timeout 或取消后父进程必须终止 worker，而不是继续接受“后台线程可能仍在运行”的软超时语义。
- `test_web_tools.py` 还要守住 Playwright 结果回传时序：父进程必须先消费 result queue，再等待 worker 完全退出；同时要允许“进程已退出但队列结果稍后才可见”的短暂 drain 窗口，避免把成功抓取误报成 timeout 或 worker exited without result。
- `test_web_tools.py` 还需要守住 `search_web` 的内部边界：provider 选择、API key 缺失回退、DuckDuckGo URL 解析与结果摘要组装的真源在 `dayu.engine.tools.web_search_providers`，而不是重新塞回 `web_tools.py`。
- `test_web_tools.py` 还需要守住 challenge 误判边界：DataDome 这类 vendor header 仍是强挑战信号，但单独的清理型 vendor cookie 不能直接把 200 正常正文页判成 blocked。
- `test_web_tools.py` 还需要守住 storage state 的双路径收敛：按 host 命中的 Playwright storage state 不仅要传给浏览器回退，也要能把其中 cookie 注入 requests 主路径，避免像 Bloomberg 这类站点仍然卡在 403 robot page。
- `test_web_tools.py` 还需要守住浏览器回退画像：Playwright context 要继续带现代导航头、支持按 host 及 `www` 变体命中 storage state，并在受控范围内做首页预热与页面稳定化等待。
- `test_web_tools.py` 还需要守住旧站点字符集纠偏：当响应头缺失 charset、但 HTML meta 或 `apparent_encoding` 已暴露 `gb2312/gbk/gb18030` 等编码时，正文抽取前必须先修正解码，不能直接信任 `response.text` 的默认拉丁编码结果。
- `test_web_tools.py` 的测试桩也要跟随真源边界：requests 会话桩应直接继承 `requests.Session` 并保持 `get/head` 与基类兼容的签名；故意喂非法 `domains`、`MaxRetryError(pool=None)`、函数 `__tool_extra__` 或 `ModuleType` 动态属性时，只在该负例/注入边界单次 `cast(Any, ...)`，不要把宽类型和动态属性写入散落到正文断言里。
- `test_log.py` 需要守住两条日志边界：全局默认日志分流语义仍是 stdout 保留全量日志、`ERROR` 及以上同时走 stderr；日志真源仍是 `dayu.log`，不要把 `Log` / `LogLevel` 再包装回 `dayu.engine`。
- 这类 `build_async_agent` 边界测试里的 mock 需要跟随公共契约升级：当前 `trace_identity` 是 `AgentTraceIdentity`，如果测试要断言字段值，应显式转成 `to_metadata()` 后再比较，而不是继续把它当成可迭代字典输入。
- 对 CLI 装配测试，优先 patch `_prepare_cli_host_dependencies` 与按需 `Service builder` 这类稳定边界；不要重新引入“一次性创建所有 Service”的 bundle runtime 测试夹具。
- 当前这类贯通测试至少要覆盖三段：
  - `run.json` 到 `accepted_execution_spec` 的真实传递
  - `accepted_execution_spec` 到 `AgentCreateArgs` 的真实传递
  - scene manifest / `toolset_registrars.json` / `execution_permissions` / `toolset_configs` 到 registrar adapter，再到 `register_doc_tools / register_fins_read_tools / register_web_tools` 的真实传递
  - `ExecutionOptions.toolset_config_overrides` 对上述运行参数的真实覆盖；如果入口来自 CLI/WeChat，就要验证这些入口已先把显式参数收敛成 `toolset_config_overrides`
  - scene manifest / prompt assets / `context_slots` / `llm_models.json.temperature_profiles` 到最终 `system prompt` 与 `AgentCreateArgs.temperature` 的真实传递
- Host session/run 的 Web/CLI 展示只允许使用 Host 自己的通用字段，不应重新依赖 `ticker` 这类领域字段。
- `test_session_registry.py` 与 `test_run_registry.py` 需要守住 SQLite schema 不再回退到 `ticker` 这类领域列。

### 3.3 Prompt 资产变更

当 scene manifest、scene prompt、task prompt 或 `context_slots` 变化时，至少同步更新：
- `tests/engine/test_prompt_assets.py`
- `tests/engine/test_prompt_composer.py`
- `tests/engine/test_prompts_tags.py`
- 必要时的 `tests/engine/test_write_pipeline.py`

重点守护：
- scene `model.default_name`
- `model.allowed_names`
- `model.temperature_profile`
- `runtime.agent.max_iterations`
- `runtime.agent.max_consecutive_failed_tool_batches`
- `runtime.runner.tool_timeout_seconds`
- `conversation.enabled`
- `context_slots`
- `tool_filters`
- 测试替身里的 `load_task_prompt()` 必须继续返回模板字符串；不要把 task prompt 文本和 task contract schema 混成同一返回类型。
- prompt asset store 的测试替身应继续返回稳定 prompt asset schema；scene 优先对齐 `SceneManifestAsset`，task contract 优先对齐 `TaskPromptContractAsset`，不要再退回宽泛的 `dict[str, Any]` 或 `object`。
- prompt asset 断言优先依赖 `load_scene_definition()`、`parse_task_prompt_contract()` 等解析后稳定对象；只有在验证文件边界本身时才直接深层索引 raw manifest / contract。
- `tests/engine/test_prompt_assets.py` 这类文件边界测试需要继续守住 repair task prompt 的低熵执行口径：`resolution_mode`（至少 `delete_claim`）和 `target_kind`（`substring|line|bullet|paragraph`）必须在 prompt 文本里被显式解释成下一步动作，同时 `patches` 不允许再回到空数组口径。

另外，若实现涉及 `resume`，测试必须守住 `conversation.enabled=true` 是 V1 恢复的硬门槛；`conversation.enabled=false` 的 scene 不得静默进入恢复路径。

### 3.4 写作链路变更

写作链路调整时，至少同步更新：
- `tests/application/test_write_service.py`
- `tests/engine/test_write_pipeline.py`
- `tests/engine/test_report_assembler.py`
- `tests/engine/test_execution_summary_builder.py`
- `tests/engine/test_write_pipeline_contracts.py`

另外：
- 写作流水线的 regenerate / repair 路径必须有非空 `audit_decision` invariant；若状态机调整，这个 guard 需要在 `tests/engine/test_write_pipeline.py` 继续守住，不能退回“靠流程顺序默认成立”。
- write pipeline 现在已把单章状态机与审计协调下沉到内部协调器，并把最终报告组装、运行摘要聚合拆到独立协作者；`tests/engine/test_write_pipeline.py` 需要继续守住 `WritePipelineRunner` 只做 orchestration/delegation，不要把审计、rewrite、报告组装或摘要聚合重新塞回 Runner。
- write pipeline 的审计规则码现在统一收口到 `dayu/services/internal/write_pipeline/enums.py`；`tests/engine/test_write_pipeline.py` 在构造 `Violation`、`EvidenceConfirmationEntry`、`RemediationAction` 等内部模型时，应直接使用 `AuditRuleCode` 真源，而不是继续散落规则字符串；只有 prompt / JSON payload 这类外部协议表面才保留字符串形态。
- `tests/engine/test_write_pipeline.py` 对 audit / rewrite 的细粒度断言要直接命中 `ChapterAuditCoordinator` 与 `ChapterExecutionCoordinator` 真源，不能再通过 `WritePipelineRunner` 保留纯透传 facade 测试入口。
- `tests/engine/test_write_pipeline.py` 还要守住章节状态机的 rewrite 计数边界：`retry_count` 只表示已成功提交的重写次数，`PREPARE_REWRITE` 只能生成待执行序号；若 regenerate / repair 在本轮执行中抛错，`retry_count` 与 `rewrite_history` 都不能提前加一。
- `tests/application/test_execution_runtime_config.py` 负责守住运行配置快照恢复语义，包括字符串数字快照仍按当前规则恢复成数值；不要把这类恢复逻辑散落到调用方测试里。

### 3.5 Fins 相关变更

Fins 相关改动时，至少同步更新：
- `tests/fins/test_fins_tools_service.py`
- `tests/fins/test_fins_tools_registry.py`
- `tests/fins/test_ingestion_tools.py`
- `tests/fins/test_storage_split_repositories.py`
- 受影响的 pipeline / processor 测试
- `tests/fins/test_cli_formatters_coverage.py` 需要继续守住 Fins pipeline 事件即使内部收口为枚举，也保持原有小写字符串值兼容 CLI 输出与 fixture 构造。
- `tests/fins/test_search_mode_and_scale.py`、`tests/fins/test_fins_tools_service.py` 与 `tests/fins/test_fins_tools_service_helpers_coverage.py` 还要守住 Fins tools 拆分边界：搜索模型、搜索引擎和通用 helper 的测试必须分别直接绑定 `search_models.py`、`search_engine.py`、`service_helpers.py` 真源，不能再经由 `service.py` 兼容出口导入私有符号。
- `tests/engine/test_cli_running_config.py` 与 `tests/fins/test_fins_runtime_tool_service.py` 还要继续守住 direct operation 的 CLI 规范化真源：`_build_fins_command()` 必须先经过 `prepare_cli_args`，runtime 在进入 pipeline 前也必须消费规范化后的 ticker、alias、公司名与上传进度事件名，不能把原始 CLI god-bag 重新透传下去；同时 `upload_filing/upload_material --action delete` 必须允许 `files=None` 进入 runtime，而不是在命令构建阶段提前报错。
- `tests/fins/test_sec_pipeline_download_stream.py`、`tests/fins/test_sec_pipeline_upload_*_stream.py`、`tests/fins/test_cn_pipeline.py` 与 `tests/fins/test_upload_progress_helpers.py` 需要共同守住 Fins pipeline 事件类型边界：pipeline 对外事件应断言对应 `StrEnum` 成员，upload 内部 `UploadFileEventPayload` 若仍使用窄字面量类型，必须通过显式映射 helper 转成 `UploadFilingEventType` / `UploadMaterialEventType` 后再向外发射；`process` 相关桥接测试同时要守住 `document_ids` 不会在 ingestion backend/service 协议层丢失。
- `tests/fins/test_cli_helpers_coverage.py` 这类 CLI 辅助测试里的 pipeline 桩，应直接补齐 `PipelineProtocol` 的稳定同步/流式方法签名；构造 download/process/upload 事件时优先使用 `DownloadEventType` / `ProcessEventType` / `Upload*EventType` 枚举真源，不要一边用半截 pipeline stub、一边把字符串字面量直接塞进事件 dataclass。
- `tests/fins/test_sec_6k_rule_diagnostics.py` 需要守住 SEC 6-K 诊断遍历 active filings 的容错边界：active source 目录若缺失 `meta.json`，诊断应跳过坏目录继续收集样本，而不是让单个残缺 filing 中断整批规则分析。
- `tests/fins/test_sec_6k_primary_document_diagnostics.py` 需要守住另一类同源 root cause：当同一 6-K filing 里 `primary_document` 指向的是治理/持股/会议类 exhibit，但目录中另一个 exhibit 才是当前真源 `_classify_6k_text()` 会保留的季度正文时，诊断必须把它识别成“选文错位”而不是继续误归因为规则缺陷；若当前 `primary_document` 自身已经是季度结果，则不能误报。
- `tests/fins/test_sec_downloader.py` 与 `tests/fins/test_sec_pipeline_helpers.py` 还要共同守住 6-K 候选收集与提升边界：下载器必须把 `TYPE=6-K` 的 HTML cover 与 `EX-99.x` exhibit 一起带进预筛选，避免季度正文挂在非 exhibit cover 时被候选集漏掉；同时预筛选不能让旧 `primary_document` 的 `EXCLUDE_NON_QUARTERLY` 结果短路压过同 filing 里已命中季度结果的其它 candidate。`tests/fins/test_sec_downloader.py` 还要额外守住主 `6-K` cover 的补链行为：若 cover 内存在同 filing、同目录、相对路径的 HTML 附件链接，下载器必须把这些链接补进远端文件集合，避免像 `d940644dex1.htm` / `d11619606_ex1.htm` 这类真实财务附件因为 index 列表缺项而根本没被下载。
- `tests/fins/test_sec_download_source_upsert.py` 负责守住下载成功后的 source meta upsert 真源边界：`first_ingested_at/created_at` 的稳定性、create/update 分支选择、以及 `processed` 的 `reprocess_required` 只在“首次重建已有 processed”或“历史 source_fingerprint 发生变化”两类场景下被标记。
- `tests/fins/test_sec_company_meta.py` 负责守住 SEC company meta 真源边界：主 ticker 置顶、alias 大写去重、SEC submissions alias 提取降噪、以及公司级 meta 写入时的 `company_name` 回退规则。
- `tests/fins/test_sec_safe_meta_access.py` 负责守住 source/company/processed meta 的安全读取收口与 document version 计算边界：不存在时返回 `None`、filing staging 读取失败时不向上冒泡、版本号只在历史 `source_fingerprint` 变化时递增。
- `tests/fins/test_sec_sc13_filtering.py` 负责守住 SC13 专项真源边界：方向判定只保留“别人持股我”，同一 filer 只保留最新一份，且缺失 warning 只在显式请求 SC13 且结果为空时触发。
- `tests/fins/test_sec_rebuild_workflow.py` 负责守住 rebuild 真源边界：本地过滤条件的 form/date 收敛、以及单 filing 重建时 `document_version/source_fingerprint` 保持稳定并通过 replace-source-meta 清理历史脏字段。
- `tests/fins/test_rejected_6k_rescue.py` 还要守住 `.rejections/` 枚举容错边界：若个别 rejected artifact 目录缺失 `meta.json` 或元数据损坏，rescue 必须跳过坏目录继续处理其它候选，不能让单个脏目录中断整批误拒救回。
- `tests/fins/test_active_6k_retriage.py` 还要守住 active filing 枚举容错边界：若个别 active `6-K` 目录缺失 `meta.json` 或元数据损坏，retriage 必须跳过坏目录继续处理其它 active 样本，不能让单个脏目录中断整批误收剔除。
- `tests/fins/test_pipeline_cli.py` 与 `tests/fins/test_ingestion_job_manager.py` 还要继续共同守住 `document_ids` 透传链路：CLI `process` 子命令、job manager 和 ingestion backend 必须把显式文档过滤以等价语义传到 `process_stream(...)`；允许做去空、去重和稳定排序，但不能改变过滤结果，也不能让等价请求绕过去重复用。上传类 CLI 测试还要守住 `--company-id` 不再作为用户参数出现，公司 ID 由 ticker 归一化真源自动生成。
- `tests/fins/test_fins_runtime_tool_service.py` 与 `tests/fins/test_cli_formatters_coverage.py` 现在还要继续守住 direct operation 的强类型消费边界：`runtime.execute()` 的测试必须先显式收窄 `FinsResult | AsyncIterator[FinsEvent]`，formatter 测试构造 pipeline 事件时优先使用 `DownloadEventType` / `ProcessEventType` / `Upload*EventType` 枚举真源，未知事件分支才允许显式 cast 到窄类型做兜底覆盖。

另外，processor/source 相关测试现在要守住两条契约：
- `Source` 是只读结构化协议，测试里的 dummy source 应写成普通类做结构兼容，不要显式继承 `Source`。
- 处理器版本契约以 `get_parser_version()` 为准；若需要断言 parser version，优先校验方法返回值，而不是要求协议声明类变量。
- Engine 与 Fins 的 processor 测试要继续守住 HTML 规则边界：`tests/engine/` 只验证通用 HTML/Text 基元和扩展钩子，EDGAR SGML 剥离、SEC 封面页 layout 识别、section heading 横线表识别等领域规则必须放在 `tests/fins/`，不能再由 Engine 测试钉死。
- direct operation 公共契约测试还要守住 `dayu.contracts.fins` 已按命令拆成强类型 payload/result/progress dataclass；`tests/application/test_fins_service.py`、`tests/fins/test_fins_runtime_tool_service.py`、`tests/engine/test_cli_running_config.py` 与 `tests/fins/test_cli_formatters_coverage.py` 不应再回退到构造跨层 `Dict[str, Any]` god-bag。
- 共享 processor helper 的测试要绑定公共真源而不是具体处理器私有实现；例如 HTML 表格 DataFrame 解析应锚定 `dayu.engine.processors.table_utils.parse_html_table_dataframe()`，不要再 monkeypatch `bs_processor.py` 内部下划线函数。
- source storage 相关测试还要继续守住共享真源分工：`tests/fins/test_storage_split_repositories.py` 负责仓储事实接口，`tests/fins/test_sec_pipeline_download_stream.py` / `tests/fins/test_sec_pipeline_download.py` 负责 pipeline 只能消费仓储结论，`tests/engine/test_cli_running_config.py` 负责 CLI startup 只能消费 `has_local_filings` 这类上层事实，而不是直接读取 `portfolio/` 目录布局。
- Engine / processor 测试若覆盖页面摘要或搜索 evidence，断言应对齐稳定 TypedDict 契约，不要继续验证 helper 时代遗留的私有字段，例如页面 `start_on_page/end_on_page` 或 evidence `match_position`。
- SEC processor / virtual section 测试还要守住两个稳定输出：`SectionContent.children` 只承载直接子章节导航摘要，`FinancialStatementResult` 在失败分支也必须保持完整必填字段形状。
- `tests/fins/test_sec_form_section_common_coverage.py` 这类 virtual section 测试若直接构造 marker，应显式对齐 `list[tuple[int, str | None]]` 真源；不要继续把 `list[tuple[int, str]]` 直接传给 `_build_virtual_sections()` 或作为 `_build_markers()` override 返回值。
- `tests/fins/test_virtual_section_table_assignment.py` 这类 virtual section 表格映射测试，构造底层表格与章节桩时应优先使用 `build_table_summary()` / `build_section_summary()` / `build_section_content()` 等 TypedDict helper，并让 `_build_markers()` override 显式返回 `list[tuple[int, str | None]]`；不要再用半截 `TableSummary(...)` 或宽 `dict[str, object]` 返回值碰运气过类型检查。
- processor/search 测试若断言 `SectionContent.children`、`SearchHit.section_ref`、`SearchHit.snippet` 这类非必填 TypedDict 字段，应优先通过测试 helper 做一次安全读取，不要在断言里散落裸下标访问。
- `tests/fins/test_sec_report_form_common.py` 这类 report form fallback 单测里，写入处理器 `_tables` 时应优先构造真实 `_TableBlock`，不要把 `SimpleNamespace` 直接塞进处理器内部字段；对 `FinancialStatementResult.reason` 这类非必填字段则继续通过 helper / `.get()` 安全读取。
- 20-F 相关测试还需要继续守住三类专项回归：年报样式 `Item 18` 页码 locator/front matter 污染替换、句中引号包裹的 `Item 5` 交叉引用过滤，以及无 XBRL 报告类表单通过宽松 row-signal 进入 HTML 财报 fallback；对应优先更新 `tests/fins/test_bs_twenty_f_processor.py`、`tests/fins/test_sec_form_section_common_coverage.py`、`tests/fins/test_report_form_financial_statement_common.py`。
- 20-F 相关测试还要继续守住 `Item 18` 的 ToC 误判边界：真实标题后紧跟 `page F-1` 等正文 locator 时，key-heading re-search 不能把它误杀成目录行；但 `Item 18. Financial Statements 180 Item 19. Exhibits 185` 这类单行 ToC stub 仍必须被过滤。
- 20-F 相关测试还要守住一条性能短路约束：`Item 18` 正文白名单与 locator guide 判定前，必须先用局部 probe / standalone heading 过滤非相关候选；新增 regression case 时，优先补 `tests/fins/test_bs_twenty_f_processor.py` 中“非 Item 18 不进入逐行邻域扫描”“正文句内命中不进入 guide 判定”这两类断言。
- 20-F BS 路径测试还要继续守住初始化阶段的性能契约：当默认 DOM 抽文与正式 virtual-section 切分使用的是同一份全文时，`BsTwentyFFormProcessor` 不能重复重建同一份 marker；同时，front matter 命中的 `标题 + 页码` 行也不能再进入 annual-report page-heading 的重判定。
- 20-F key-item 回归还要额外守住一类顺序修复缺陷：当 `tests/fins/test_bs_twenty_f_processor.py` 中已经能从正文 heading 拼出完整且单调的 `Item 3 < 5 < 18` fallback 主链时，晚期 `Not applicable` / guide / 交叉引用 marker 不能再把这条主链顶掉，否则 `Item 5` 会在最终 monotonicity 修正里被错误删除。
- 20-F key-item 回归还要继续守住另一类 annual-report-style 缺陷：如果只先恢复出干净 `Item 5`，而前面保留下来的 `Item 1-4A` 全是 guide/front-matter 污染位，最终 monotonicity 修正也不能把这个 `Item 5` 再删掉；否则会把 `UL/SNN/BP` 一类文档重新打回 `缺失关键 Item（Item 5）`。
- 20-F key-item 回归还要继续覆盖两类新缺陷：partial guide reconstructed 若只能补出 `Item 3/4`，测试必须断言处理器会把它与现有 `Item 5/18` 主链合并，而不是在 merge 前提前短路；同时，当文末 `Item 1/2/3` 全部聚成尾部目录簇时，测试也必须断言 synthetic `Item 3` 不会再被这些污染尾标当作顺序下界顶回文末。
- 20-F key-heading repair 的回归还要继续守住“末尾 monotonicity 不得重新删 key item”：若 `repaired` 阶段已经恢复出完整 `Item 3/5/18`，但后续 `Item 6/7/9/10/...` 非关键链与之冲突，测试必须断言处理器优先保留 `Item 5/18`，而不是在最终单调化后重新退回 `缺失关键 Item（Item 5）` 或 `缺失关键 Item（Item 18）`。
- 20-F BS 路径回归还要守住 DOM 抽文边界：当 `tests/fins/test_bs_twenty_f_processor.py` 中 HTML 的 Item 标题由多个相邻节点组成时，`BsTwentyFFormProcessor` 不能再依赖 `strip=True` 的基类抽文结果；否则 `CYBR` 一类文档会在主路径就丢掉 `Item 5` 并错误回退到旧处理器。
- 20-F key-item 回归还要覆盖 `BAP` 这类 repair 顺序缺陷：若重搜得到的 `Item 5` fallback 早于现有 `Item 4A`，测试必须断言处理器保留当前顺序内的 `Item 5`，而不是接受这个更早伪命中后再在 monotonicity 阶段把 `Item 5` 删除。
- 20-F guide repair 的回归还要单独守住 `report-suite cover` 误命中：当 locator phrase 命中真实 `Form 20-F` 之前的 `Integrated Annual Report` / `Annual Financial Report` 封面或封面目录页时，测试必须断言处理器把它识别成无效锚点，而不是把 `Item 8/9/10` 边界提前到册子封面。
- 20-F guide/snippet 回归还要继续守住真实锚点白名单：`Form 20-F references` 与 `SEC Form 20-F cross reference guide` 都必须能进入 locator repair；同时 `Item 5` 的 key-heading 回归也要覆盖 `Financial performance` 这类年报样式标题，避免 `UL/NWG` 一类文档再次退回 `缺失关键 Item`。
- 20-F 大文档回归还要继续守住性能边界：对 `Item 18` 白名单、guide 过滤和 inline cross-reference 过滤，测试至少要覆盖“明显不可能命中时不会再触发昂贵判定”的场景，避免 `BILI/GFI` 这类超大 annual-report-style 文档再次在 BS 主路径初始化阶段超时。
- 20-F / 10-K 标题恢复的性能回归测试还要继续守住“先保真、后短路”的顺序：annual-report-style `20-F` 中，真实 page heading 即使前面紧邻 `Form 20-F caption` / `location in this document` 也不能被 front matter 过滤抢先丢掉；`10-K` 的 ToC 局部 probe 也不能因为窗口太短而放过带长导点或长空白的目录 stub。
- 10-K fallback 回归也要覆盖性能护栏：当命中附近没有 `Table of Contents`、页码引用或其它 `Item` 编号时，测试必须断言不会进入完整的 ToC 正文探测；对应优先更新 `tests/fins/test_bs_ten_k_processor.py`。
- 6-K 相关测试还需要继续守住 image+OCR exhibit 回归：即使原始 HTML 完全没有 `<table>`，只要白色 1px / 1pt 隐藏文本页中存在 statement title、期间表头和成组数值，`BsSixKFormProcessor.get_financial_statement()` 也必须能回退提取 `income` / `balance_sheet`，避免 `core_available=[]` 的系统性 GateFail 重新出现。
- 同一组 6-K 覆盖测试还要继续守住 OCR 回退的两类扩展 source 形态：`Page1/Page2` 这类 fixed-layout HTML 容器，以及 PDF/演示稿转 HTML 后形成的“伪表格页文本”。只要页文本里存在 statement title、`1Q25/4Q24/FY24` 这类期间 token 和成组数值，测试就要断言处理器能通过统一 OCR 回退链抽出核心报表，而不是把这类样本重新误判成普通 `low_confidence_extraction`。
- 同一组覆盖测试还要额外守住 Workiva / slide 版式：若隐藏 OCR 文本挂在图片页容器内的 `<font style="font-size:1pt;color:white">`，测试也必须断言处理器能按图片页重新聚合文本，而不是只认 `<p style="font-size:1px;color:white">`。
- 同一组覆盖测试还要继续守住 hidden OCR 的样式简写边界：若页内只留下 `font: 0.01px/115% ...; color: White` 这类 `font:` shorthand 或更小字号变体，测试也必须断言处理器能通过统一样式归一化识别它，而不是因为不是字面 `font-size:1px` 就把真实财报页重新漏掉。
- 同一组覆盖测试还要继续守住 `page-break` 分页文本回退：若 6-K 正文没有标准 `<table>`，而是靠 `page-break-before/after: always` 把 statement 文本切成多页段落，测试也必须断言处理器能按分页边界重建页级文本，并继续从中提取 `income` / `balance_sheet` / `cash_flow`，而不是把这类 results release 重新误判成 `statement_not_found`。
- 同一组覆盖测试还要继续守住 `Profit & Loss` OCR 摘要页：若 6-K / earnings deck 只提供 `Profit & Loss` 标题下的当前期间金额摘要，而不再具备标准多期间表头，测试也必须断言处理器仍能回退提取单期间 `income`，避免 `BBVA` 这类真实 results summary 重新掉回 `core_available=[]`。
- `tests/fins/test_html_financial_statement_common.py` 这类共享 HTML 财报解析测试还要继续守住期间表头回归：真实期间行即使被空行、标题行和币种/`Unaudited` 行压到更深位置，也必须继续向后探测；`31-Dec-24 / 31-Mar-25`、`Fourth Quarter 2024`、`Quarter endedSep 2025` 这类表头 token 也必须被解析成稳定的 `period_end / fiscal_period`，不能让共享层因为表头更深或日期写法变化把 `mean_row_count` 又打回 `0`。
- `tests/fins/test_html_financial_statement_common.py` 还要继续守住单期间摘要表回归：若 caption/header 不再显式重复日期，但表前 context 已写明 `for the three-month period ended ...`，而表内只剩一个数值列，共享层也必须能补出单期间 `period_end / fiscal_period`，不能把 `YPF/EDN` 这类本地交易所结果摘要重新打回 `None`。
- `tests/fins/test_six_k_section_processor_coverage.py` 还要继续守住本地交易所单期间摘要表：当 `6-K` 主文件只给出 `Net profit for the period` 这类单期间 income summary 时，处理器至少要稳定返回 `core_available=['income']`，避免真实季度结果重新掉回 `core_available=[]` 的 HGF。
- `tests/fins/test_six_k_section_processor_coverage.py` 还要继续守住“标题 table + 数据 table”拆分版式：若 statement title 独立放在一个 3 行标题 table 中，而期间列和数值行落在紧邻的未命名 table，测试也必须断言 `BsSixKFormProcessor` 会把后继数据 table 拼回同一 statement 候选，避免 `WB` 这类真实季度结果因为只命中标题 table 而重新掉回 `core_available=[]`。
- SEC 6-K 规则改动还要同时更新三类测试：
  - `tests/fins/test_sec_pipeline_download.py` 与 `tests/fins/test_sec_pipeline_rejection_registry.py`
    这里负责守住 policy reject 会同时写 skip index 和 `.rejections/` artifact，且 rejected artifact 不污染 active filings
  - `tests/fins/test_sec_pipeline_helpers.py`
    这里负责守住 `_classify_6k_text()` 的文本同源回归，优先用最小化 false positive / false negative 样本覆盖“强排除 / 强保留 / 中性信号”和封面页与 exhibit 的优先级；同时还要守住 6-K 预筛选的主文件提升边界：若 `EX-99.1` 只是董事会结果或治理附件，而 `EX-99.2/99.3`、6-K cover，或根本没有 `EX-99/XBRL` 但 `primary_document` 自身才是季度正文时，测试必须断言预筛选会把真正命中的 candidate 保留/提升为 `preferred_primary`，而不是继续按文件名顺序固化错选，也不能让旧 `primary_document` 的 `EXCLUDE_NON_QUARTERLY` 结果或 `NO_EX99_OR_XBRL` 早退提前短路整个 filing；新增样本时要优先补齐 `Date of Board / Audit Committee Meeting`、`Financial Results Announcement Date`、被动语态 `results will be released`、`profit warning`、`operating update ... financial results are only provided on a six-monthly basis`、资本市场条款调整公告（如 `adjustment to exercise price ... call spread`）、`trading statement and production update`、战略展示 deck（如 `Our strategy / Agenda / Q&A`）、`Reports Third/Fourth-Quarter [and Full-Year] Financial Results` 这类真实季报标题，以及“真实中报里引用 `annual report` / `annual financial statements` / `annual general meeting`”这类容易误杀的上下文样本
    还要继续守住一组最新的 hard-boundary 误收回归：`Results for Announcement to the Market ... filed the following documents with the ASX` 这类 ASX 转发壳、`Response to ASX Aware Letter`、`operating results for June/September/March 20xx` 这类月度经营数据、`Announcement Regarding ... Financial Results Calendar`、`Results for Production and Volume Sold per Metal`、`Quarterly Activities Report`、`Quarterly Update of Resumption Progress`、`Bitcoin Production, Mining Operation Updates, and Preliminary ... Financial Results` 这类经营更新公告、`Shell ... update note ... scheduled to be published on <date>` 这类结果预告说明、`Minutes of the Board of Directors / Fiscal Council` 或 `Opinion of the Fiscal Council` 且只是在审议 `quarterly financial report / interim financial statements / annual financial statements` 的治理材料、纯治理通知型 `Dear Sirs ... approved the condensed interim financial statements ...` 本地交易所函、`Request for clarification / Official Letter / news published in the media` 这类监管问询回复函、`annual report and form 20-F / AGM statements / voting results / financial calendar / corporate calendar` 这类 AGM 与日历公告、`will present at ... conference / host investor meeting / ahead of scheduled Investor Day` 且只承诺提供 `slides / transcript / outlook / strategic update` 的会议预告，以及带 `closing procedures not yet complete / financial statements not yet available / ranges have been provided` 限制语的 `preliminary / estimated results`；同时还要补齐几类更晚出现的预估快讯写法，比如 `preliminary expected financial results`、`preliminary unaudited ... results`、`subject to the Company’s detailed quarter-end closing procedures`、`subject to revision`、`subject to change upon the completion of the audit process`、`estimated to be in the range of`、`tentative consolidated revenue`、`final result ... will be provided by our annual report`、`preliminary internal data available as of the date of this announcement`、`independent registered accounting firm has not reviewed or audited`；这些样本都应该稳定落到 `EXCLUDE_NON_QUARTERLY`，而不能再留在 active 里制造假 HGF
    同时还要守住八条新增边界：排除词如 `Convertible Senior Notes` 只能在标题/前缀语境里生效，不能因为正文后段的资本结构说明误杀季度结果；季度标题还要覆盖 `4Q24 Results`、`1Q 2025 Results`、`Q3 Results`、`first-quarter results` 这类紧凑写法，以及 `reported its financial results for the three and twelve month periods ending ...` 这类 `4Q + FY` 新闻稿句式；若 primary document 是压缩的季度 XBRL instance 头部，测试也要守住“fiscal quarter code + taxonomy token + 季度/半年日期区间”应保留，而 `FY` / 年报型 XBRL 附件不能被同一规则误抬；同时还要覆盖 `Financial Management Review 4Q24 / Quarterly YTD Report`、`Exhibit 99.1 ... interim report for the quarter ended ...`、`Full Year Financial Results + Fourth Quarter Business Update` 这些在放大样本里确认过的季度财报变体；以及 `UNAUDITED CONDENSED CONSOLIDATED FINANCIAL STATEMENTS ... FOR THE THREE AND SIX/NINE MONTHS ENDED ...`、`Half Year Financial Results + Second Quarter Business Update` 这类在更大样本中确认过的半年报/季度封面变体；还要新增覆盖三类 future-notice 误收回归：`board meeting / trading window closure` 预告将审议结果、`will report ... results on <date>` / `conference call to discuss results` / `results release scheduled` / `will hold ... earnings conference` / `earnings release date` / `Q1-Q4 results call` / `financial results and corporate update webcast` / `earnings release zoom meeting` / `earnings release conference and blackout period` / `financial results calendar` / `notice of announcement of ... interim results` 这类发布时间通知，以及 `group reporting changes / data pack / in advance of earnings release` 这类口径重列说明；对这类显式 schedule notice，测试还要守住“尾部 About 段里的历史 `revenues / net income` 弱指标不能抵消前缀 notice 语义”，只有 `financial highlights / statements of income / balance sheets / unaudited condensed consolidated financial statements / reported its financial results for ...` 这类强结构信号才允许保留；还要继续覆盖 `trading statement / update note / operating statistics / trading update / quarterly activities report / production and volume sold / resumption progress / preliminary vehicle deliveries`、`audio recording of the earnings call`、`results conference call transcript`、`investor presentation referred during the earnings call`、`presentation materials related to ... financial results`、`materials and a webcast replay are available`、`analyst Q&A session transcript`、`financial statements already available on the Investor Relations website`、`newspaper advertisement regarding ... financial results`、`minutes of the board of directors / audit and control committee`、`ER Investor Presentation` / `earnings release investor presentation` 这些显式误收材料；资本回报误收也要显式覆盖 `Transaction in Own Shares`、`Announcement of Share Repurchase Programme`、`Shell announces commencement of a share buyback programme`、`Adjustment to Cash Dividend Per Share`、`Stockholder Remuneration Policy (Dividends and Interest on Capital)`、`Public Announcement Post-Buyback`、`Renews Its ... Share Buyback Program` 这些标题家族，确保这类材料不会再因为提到 `results announcement`、历史季度现金分红或股东回报政策而误留在 active；分红日期通知也要显式覆盖 `Appendix 3A.1 - Notification of dividend / distribution`、`Key Dates ... Ex-dividend date / results announcement` 这类澳交所/港交所日期表，确保它们不会再被误判成季度结果披露；最后还要覆盖 `NOTICE AND INFORMATION CIRCULAR`、年度审计财务报表附件、`Investor Conference` 业务更新、`Mining Forum ... Presentation` 这些显然应当明确排除而不是停留在 `NO_MATCH` 的非季报材料，同时要保留 `OMA Announces ... Operating and Financial Results` 这类“标题里同时出现 operating 和 financial”的真实 results release，防止规则把强披露正文误扫出 active
  - `tests/fins/test_sec_6k_rule_diagnostics.py`
    这里负责守住诊断闭环口径：20-F 公司必须从 active filings 识别，`process --ci --overwrite` 必须显式透传 `--base {workspace_root}` 且只重跑 active `6-K` document_ids`；HGF 只排除单个 filing，不排除整家公司，其它 hard-gate fail 不得误计为 HGF；false negative 必须关联 `.rejections/`，但如果同一个 `document_id` 已经恢复到 active filings，即使 stale rejected artifact 还在，也绝不能再重复计入 false negative；并发上限固定为 `26`；若支持 `--tickers` 子集运行，测试也要断言 `process` 与 `score_batch` 只看到目标 ticker，且 `score_batch` 不会把已脱离 active source 的陈旧 `processed/fil_*` 再算回去
  - `tests/fins/test_sec_6k_primary_document_diagnostics.py`
    这里负责守住主文件选文诊断口径：只能通过 source/blob 仓储读取 active filing 的 `meta/files` 与候选正文，逐个候选重新走 `_classify_6k_text()`，并且只在“当前 `primary_document` 非季度、同 filing 存在季度 exhibit”时报告样本；不能因为普通多文件 6-K 或候选里存在额外非季度材料就误报
  - `tests/fins/test_rejected_6k_rescue.py`
    这里负责守住“规则修复后不重下载、直接本地救回 `.rejections/` artifact”的边界：`dry-run` 只能识别候选不能写回 active filings；`apply` 必须通过仓储把 rejected 文件复制回 active source、保留 `selected_primary_document` 作为主文件，并同步清理 `_download_rejections.json` 对应 skip 记录；若 active 侧只残留 deleted meta、实体文件已缺失，rescue 也必须回退到 create 重建 active source；非季报 reject 不得被误救回
  - `tests/fins/test_active_6k_retriage.py`
    这里负责守住与 rescue 对称的“误收 active 6-K 退出 active”边界：`dry-run` 只能标出当前规则下的误收候选，不能修改 active source；`apply` 必须先把 active filing 通过仓储写回 `.rejections/` 并写入 `_download_rejections.json`，再把 active source 逻辑删除；真实季度结果不得被误移出 active

## 4. 当前重点测试文件

### 4.1 Service / Host

- `test_host_executor.py`
- `test_prompt_service.py`
- `test_chat_service.py`
- `test_write_service.py`
- `test_fins_service.py`
- `test_host_commands.py`
- `test_host_admin_service.py`
- `test_ui_host_boundary.py`
- `test_web_routes.py`
- `test_host_reply_outbox.py`
- `test_reply_outbox_store.py`

### 4.2 Engine

- `test_async_agent.py`
- `test_async_openai_runner.py`
- `test_async_openai_runner_call_paths.py`
- `test_async_cli_runner.py`
- `test_context_budget.py`
- `test_prompt_assets.py`
- `test_prompt_composer.py`
- `test_tool_registry_prompt.py`
- `test_conversation_store.py`
- `test_conversation_memory.py`
- `test_write_pipeline.py`
- `test_write_pipeline_cancellation.py`
- `test_write_pipeline_drain_settle.py`
- `test_await_or_cancel_shutdown.py`
- `test_report_assembler.py`
- `test_execution_summary_builder.py`

### 4.3 Architecture

- `tests/architecture/test_dependency_boundaries.py`

它负责守护：
- 层间依赖不反向穿透
- `Service` 不得反向 import `Engine`
- 主链不再出现 `application/runtime/capabilities`
- `startup preparation` 不得创建 `Host`
- `startup preparation` 只能调用 `services/host` 的公开 preparation API，不能触碰下层内部实现
- `prompting` 不得反向依赖已删除的 `dayu.engine.prompts`
- `Engine` 不得重新出现 `load_prompt`、`parse_when_*`、`PromptParseError` 这类 prompt 渲染实现
- `ExecutionContract` 的业务装配只能在 `contract_preparation` 中收口构造；`contracts` 层的 snapshot restore 属于机械恢复例外
- `Service` 不得直接构造 `AgentCreateArgs`
- `services/host/fins` 等内部实现层不得再通过 `dayu.prompting`、`dayu.fins` 这类 package root 获取实现符号；若需要实现对象，必须直接导入具体子模块
- `Host` 只消费 `ExecutionContract`
- `Agent` 不理解上层聚合对象
- `fins/tools` 与 `fins/pipelines` 不得重新 import 旧 `DocumentRepository / FsDocumentRepository`
- 旧总仓储 public 模块必须保持已删除状态，测试若需要共享底层文件系统 core，应通过 `tests/fins/storage_testkit.py` 装配

## 5. 新增测试时的约束

新增测试时，遵循这些原则：
- 优先写单元测试，只有边界跨层时再写集成测试
- 测试名直接表达行为，不写历史实现细节
- fixture 只做最小装配，不偷偷复刻生产链路
- 20-F / 报告类表单的 regression case，若依赖 source text 恢复 marker，至少要区分三类输入形态：显式 `Item` 标题、`cross-reference guide`、以及无 guide 的 `annual-report-style` 页标题（含页码且后续紧跟正文）；不要只覆盖其中一种文本形态。另需单独守住 `Item 3` narrative 中“重复 `Annual Report` + `Not applicable` 但无 locator/note”的误判回归，避免 child split 被过宽的 guide 判定提前吞掉。
- 若 20-F regression case 同时包含“早期真实 heading fallback”和“晚期伪 marker”，断言必须覆盖最终修复结果优先采用完整单调 fallback 主链，而不是只验证 helper 能不能找到 fallback 候选。
- 对 Fins 读工具 / runtime 的旧 fake repository，优先通过 `tests/fins/legacy_repository_adapters.py` 适配到 `company/source/processed/blob` 窄仓储；不要为了测试回加生产代码里的 `repository=` 兼容参数
- 涉及创建文件 symlink 的边界用例，必须从 `tests/conftest.py` 复用 `requires_symlink` 装饰器，由其在导入期实际探测能力（成功则跑、失败则带原因 skip）；不要在每个用例里各写一份 `try: os.symlink ... except OSError: pytest.skip`，也不要按 `sys.platform == "win32"` 一刀切跳过——Windows 启用开发者模式或以管理员运行时仍应正常覆盖该边界。
- 若某层已删除，对应旧测试也应删除，不做“保留纪念”

候选接入单元边界由 `tests/investment/test_candidate_parsing.py`、
`test_candidate_intake_contract.py` 和 `test_candidate_intake_service.py` 验证：
严格九键/四 value arm/五 locator arm、Decimal 精度与 raw/canonical 大小、
完整 request fingerprint、成功/拒绝 receipt 分支、公共 Fins 错误码分类和 citation
回读差异、依赖故障零写入、历史重试先于 Fins。运行方式：

```bash
pytest tests/investment/test_candidate_parsing.py tests/investment/test_candidate_intake_contract.py tests/investment/test_candidate_intake_service.py
```

`tests/integration/investment/test_postgres_candidate_intake.py` 用真实 PG16 验证
Service/identity/intake repository 组合、首结果耐久恢复、并发/跨tenant全球candidate
ID冲突、五个 named 23505 分类与 receipt 故障的完整回滚；0008 精确34/31/3、
19列和最小权限，空表0008→0007→0008，有行/外部ACL/view/FK/NOWAIT拒绝后
revision和完整快照不变。首次同步只阻挡实际 SELECT；named fault 使用owned PG
trigger产生真实psycopg错误，不声称每个键在自然竞争时首先命中。head fixture在
独占随机库将receipt与原六表同批清理，显式0007 fixture只清原六表。

## Fins 文件历史记录基础组件测试

`tests/fins/test_native_file_history_models.py` 验证严格编码、JSON 深度、状态与身份闭合，以及读取 reservation 的所属对象和容量边界。`tests/fins/test_native_file_history_records.py` 用隔离临时 workspace 验证 create-once 冲突、完整策略绑定、目录持久化、读取实例、安全路径、真实 FIFO 有界拒绝与清理控制流异常优先级；symlink 用例复用 `tests.conftest.requires_symlink`。

```bash
source .venv/bin/activate
python -m pytest tests/fins/test_native_file_history_models.py tests/fins/test_native_file_history_records.py --noconftest -q -o addopts='' -p no:cacheprovider
pyright --pythonpath .venv/bin/python dayu/fins/domain/file_history.py dayu/fins/storage/native_history_settings.py dayu/fins/storage/native_history_records.py tests/fins/test_native_file_history_models.py tests/fins/test_native_file_history_records.py
```

覆盖率使用 `--cov=dayu/fins/domain --cov=dayu/fins/storage --cov-branch`，把 `COVERAGE_FILE` 和 JSON report 显式指向本次独占的 `workspace/tmp/` 子目录。逐生产文件保留语句、分支及综合覆盖率原始计数，门槛采用完整模块的语句与分支综合值 >=80%。这里的单元验证覆盖基础组件，原生 S3 全链验证由独立 integration lane 执行。


## Fins S3 原生版本能力测试

`tests/fins/test_native_file_history_s3.py` 使用 typed fake、本地实际文件和 loopback HTTP server 验证 native client 准入、原始 body 身份、PUT checksum/COMPLIANCE、COPY 精确源版本、GET 的单 reservation 与紧预算、EOF/hash/关闭，以及资源出生和成功移交阶段的控制流。`tests/fins/test_s3_file_store.py` 保留普通 S3 路径回归。

真实 boto loopback 按全部 HTTP 方法计数，覆盖带/不带 region 的重定向、授权区域错误、COPY HTTP 200 内嵌错误、503 和读取 timeout；同时检查无隐式 HEAD、无区域重签名。生命周期用例覆盖 KeyboardInterrupt、SystemExit 和取消，并检查原异常对象与实际流关闭状态。

```bash
source .venv/bin/activate
PYTHONDONTWRITEBYTECODE=1 python -m pytest tests/fins/test_s3_file_store.py tests/fins/test_native_file_history_s3.py --noconftest -q -o addopts='' -p no:cacheprovider
pyright --pythonpath .venv/bin/python dayu/fins/storage/s3_file_store.py dayu/fins/storage/s3_native_versions.py tests/fins/test_s3_file_store.py tests/fins/test_native_file_history_s3.py
```

覆盖率按完整生产模块记录语句、分支与综合值，`COVERAGE_FILE` 和 JSON report 使用本次独占的 `workspace/tmp/` 路径。源码审查还核新增函数的完整类型签名及中文参数/返回/异常说明；默认 pyright 零诊断不能代替该检查。Loopback 证明当前 SDK 的传输行为；真实 MinIO 的版本保留与完整仓储发布另由 integration lane 验证。


## Fins 工作区 fence 与生命周期测试

`tests/fins/test_native_file_history_lifecycle.py` 以真实本地 fd、共享句柄、线程交错、owned fork 与独立 exec 进程验证 schema fence。覆盖首读前 SH、已有共享引用的失败准入撤销、generation 切换、捕获/分类/交接中断、最早控制流异常实例保持，以及 local/ticker/schema 清理顺序。独立进程在活动写者期间 EX 必须忙，在确认释放之后 EX 必须可取得；未知清理结果保留 poisoned owner，并验证本进程不重试 OS 操作。

原有 batch、cross-process recovery、writer lease、普通 S3 与 pipeline 回归共同构成本片的 37 模块验证范围。2026-10-21 的最终 fresh nonappend run 为 **1090 passed**，精确 12 文件 pyright 为 **0 errors, 0 warnings, 0 informations**。八个完整生产模块的语句与分支综合覆盖率如下：

| 模块 | 综合覆盖率 |
| --- | ---: |
| `dayu/file_lock.py` | 83.96% |
| `_fs_storage_infra.py` | 81.63% |
| `_fs_company_meta_core.py` | 82.97% |
| `_fs_source_document_core.py` | 83.58% |
| `_fs_processed_core.py` | 82.56% |
| `_fs_blob_core.py` | 83.75% |
| `_fs_maintenance_core.py` | 85.29% |
| `workspace_migration_fence.py` | 85.75% |

精确 pytest/pyright argv、当前源码摘要、原始报告及两次运行的区分见 [Root 验证记录](../docs/reviews/fins-native-file-history-S3a-Root-validation-fix-v6-final-20261021.json)。首次 full run 的 1080 项虽全绿，infra 综合覆盖率 77.14% 未达门槛；保留该失败证据，仅追加 10 个具有实际行为断言的测试后重新完整运行。最终覆盖率使用独占 `COVERAGE_FILE`、`--cov=dayu.file_lock --cov=dayu/fins/storage/ --cov-config=/dev/null --cov-branch`，没有追加或复用旧 coverage 数据，默认 `.coverage` 保持原样。

上述结果对应当前冻结工作区的本片增量。原有未提交改动保留；native schema、迁移、真实 MinIO 保留证明与业务闭环继续由各自阶段验证。


## CLI reset 与文件身份测试

`tests/cli/test_fins_state_reset.py` 验证真实进程的 schema 锁竞争、闲置 writer lease 的 inode 保留、大小写与 Unicode 物理别名、保护符号链接和 hardlink 的删除前拒绝，以及恢复目录、失败传播和局部 EX 范围。普通符号链接只删除链接，保护路径的符号链接会拒绝整次 reset。`test_init_command.py` 使用每例独立的 owned home，只替换 `Path.home`，使真实 shell profile 持久化留在临时目录；原本地迁移与 provider 测试继续执行。

完整回归从新建的非敏感环境启动，不继承 provider、平台库或代理配置，不覆盖 `HOME` / `CODEX_HOME`。例如在仓库根目录运行：

```bash
reset_test_dir=$(mktemp -d "$PWD/workspace/tmp/cli-reset-XXXXXX")
env -i PATH="$PWD/.venv/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  LC_ALL=C PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
  DEVELOPER_DIR=/Library/Developer/CommandLineTools DAYU_PLATFORM_PROFILE=development \
  COVERAGE_FILE="$reset_test_dir/.coverage" \
  .venv/bin/python -m pytest tests/cli/test_fins_state_reset.py \
  tests/cli/test_init_command.py tests/cli/test_init_workspace_lock.py \
  --noconftest -q -o addopts='' -p no:cacheprovider \
  --cov=dayu/cli/ --cov-config=/dev/null --cov-branch \
  --cov-report="json:$reset_test_dir/coverage.json" \
  --junitxml="$reset_test_dir/pytest.xml"
```

类型门覆盖 helper、init 和上述三个测试文件；运行 Pyright 时还需将已安装 Node 的目录加入这个明确的工具 PATH。两个完整生产模块分别按语句与分支综合覆盖率核对至少 80%，不使用目录平均或新增排除规则。[Root 验证记录](../docs/reviews/fins-native-file-history-S3b-R-Root-validation-v1-20261021.json) 保存精确命令、环境、文件摘要和原始报告。这组测试不代表 Windows 实机支持，也不验证 native schema 或业务闭环。


## Fins 文件清单迁移与 snapshot 所有权测试

`test_file_metadata.py` 覆盖显式空值与非空引用、缺失和损坏字段的错误区分、规范文件名、重复键、非有限数字及完整 JSON UTF-8 值域。`test_processed_snapshot_publication.py` 覆盖 header/manifest 发布与复用、实际 body inventory、控制文件不进入 blob 效果，以及 local、注入 LocalFileStore 和显式 batch 的控制别名拒绝。真实 SEC/CN 流程另验证 begin 后 cleanup 仍会检查 committed 原始别名。

`tests/cli/workspace_migrations/test_fins_native_file_history.py` 使用独占临时工作区验证四类目录、普通噪声文件、旧格式与合法非空引用、marker 后新增旧文件、真实进程 SH/EX 互斥，以及写入/fsync/replace/close 和取消失败的原异常传播。fixture 明确创建新格式数据；测试不会通过业务读取或 autouse 补字段兼容旧格式。

可先运行聚焦验证：

```bash
metadata_test_dir=$(mktemp -d "$PWD/workspace/tmp/fins-metadata-XXXXXX")
env -i PATH="$PWD/.venv/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  LC_ALL=C PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
  DEVELOPER_DIR=/Library/Developer/CommandLineTools DAYU_PLATFORM_PROFILE=development \
  COVERAGE_FILE="$metadata_test_dir/.coverage" \
  .venv/bin/python -m pytest tests/fins/test_file_metadata.py \
  tests/fins/test_processed_snapshot_publication.py \
  tests/cli/workspace_migrations/test_fins_native_file_history.py \
  tests/cli/workspace_migrations/test_runner.py tests/fins/test_sec_safe_meta_access.py \
  -q -o addopts='' -p no:cacheprovider --junitxml="$metadata_test_dir/pytest.xml"
```

完整验收还包含既有 batch、跨进程 lifecycle、source/processed、SEC/CN、评分、基线与 CLI 初始化的 54 模块回归；逐个修改 production 完整模块按语句与分支综合计数核对至少 80%，并对所有修改 Python 文件运行 Black、Ruff、Pyright 与函数说明/注解审计。聚焦测试不替代完整门槛，格式迁移验证不代表原生历史发布或模拟交易业务闭环已完成。

### P0 HostStore v3 专属验证

使用冻结清单中的独立 preflight、覆盖率生产者和独立 postflight 验证 P0。覆盖率生产者只执行八个清单入口，四个源文件分别检查覆盖率。

```text
test_path_count=9
producer_operand_count=8
standalone_invocation_count=2
production_include_count=4
host_public_contract_version=9
admission_temporal_partition_row_count=10
resumable_transition_stage_count=4
launcher_id_grammar=lowerhex64
maintenance_scope_constructor_version=2
marker_publication_primitive=HOST_STORE_LOCKED_SAME_DIR_HARDLINK_CREATE_ONCE_V2
marker_removal_receipts=intent_then_completion
fixture_count=4
```

- `tests/validation/test_p0_host_store_v3_lane_manifest.py` 核对执行前后的覆盖率文件状态、测试入口与实际执行命令。
- `tests/validation/test_p0_host_store_v3_coverage_inputs.py` 用合成输入覆盖准入、维护协议和固定入口。
- `tests/packaging/test_host_store_v3_package_distribution.py` 用临时工具环境验证 wheel 构建、安装、导入与命令行回执。
- 固定样本位于 `tests/fixtures/host_store_v3/p0_admission_quiescence_v1.json`、`tests/fixtures/host_store_v3/p0_admission_readback_cartesian_v1.jsonl`、`tests/fixtures/host_store_v3/official_launcher_registry_v1.json` 和 `tests/fixtures/host_store_v3/p0_runtime_stub_v1.json`。


### F0_CORE V2 字节与持久恢复验证

`tests/application/test_host_store_v3_quiescence_evidence_recovery.py` 验证 V2 DTO、codec 和同源持久 owner：独立提取的八个原始 golden、域分离自摘要、嵌套 P0 原字节、字段闭集、重新计算摘要后的语义 hostile，以及公开面和类型 AST 的定向 poison。运行：

```bash
PYTHONPATH=. python -m pytest tests/application/test_host_store_v3_quiescence_evidence_recovery.py --no-cov
```

`f0_core_cutover_protocol_v1.json` 保存唯一冻结 V2 block 的原字节载体和八向量元数据；同名 `.bin` 按 attempt/allocation/binding/begin/sample1/sample2/final/terminal 顺序保存 `u32be(length)||record`，仅为本地测试容器。它们没有定义 outer cutover 生产请求或旧 R6 framing。golden 部分只证明字节合同。持久用例另在独占合成 workspace 中调用真实 L0 和 E2 owner、原 P0 四步骤及显式合成 provider/clock/cancel，验证首次 epoch 0、同事务分配、完整前驱读取、历史 exact 与新写 fence、真实 marker 和物理身份漂移。原十四重启切点保留，wait 前后分为两例：父进程只收事件，kill/reap 后才 fresh lease 读取实际控制库。首样本恢复只 resume，第二样本只纯 finalize，final/terminal 重放外部调用为零。测试还覆盖实际 COMMIT 前后异常、原连接 poison、fresh exact ACK、关闭未知、重新摘要的 S2 hostile、完整 scope census、双进程唯一租约，以及新绑定的 scope/database identity 诊断；它们不代表真实 launcher 停写或现场 provider 验收。

### F0_CORE L0 外层控制存储验证

`tests/application/test_host_store_v3_cutover_protocol.py` 用独立 stdlib 字段和 framing 构造三个完整 local golden，验证 constructor/codec 对称、严格 keys、重新摘要的语义 hostile、有限错误对，以及固定 DDL 和公开面。物理用例只使用 pytest 私有合成 workspace：每个 driver 以绑定解释器、新 session、受限环境和 `close_fds=True` 启动，先取得一次真实 public umask 权限，再调用真实控制 owner。它们验证 native SQLite/WAL/FULL、原 main/WAL/SHM 的只读预检、scratch 归责清理、真实 marker、双进程永久 lease，以及 COMMIT 前后返回故障、SIGKILL 和全新进程的同 key 精确恢复。

需要收集独立单文件分支覆盖率时，给本次运行分配新目录；该目录还接收各合成 child 的真实 argv、终态及有界原文件 hash/identity ledger。child 覆盖率只和同轮父进程数据合并，不能并入旧轮数据：

```bash
l0_log_dir="$(mktemp -d /tmp/dayu-L0-XXXXXX)"
L0_COVERAGE_DIR="$l0_log_dir" python -B -m coverage run --branch --parallel-mode --data-file="$l0_log_dir/.coverage" -m pytest tests/application/test_host_store_v3_cutover_protocol.py --no-cov
python -B -m coverage combine --data-file="$l0_log_dir/.coverage" "$l0_log_dir"
python -B -m coverage report --data-file="$l0_log_dir/.coverage" --include=dayu/host/host_store_v3_cutover_protocol.py
```

E2 与 L0 一起验证时，将上述 pytest 选择器同时包含 `tests/application/test_host_store_v3_quiescence_evidence_recovery.py`，coverage report 的 include 同时包含两个完整生产文件。各 child 的覆盖率只采集这两份 owner，两个文件分别达到单文件目标；不是通过截取新增行或排除失败分支达标。完整受影响回归还包含原 E1 的十一文件范围及 L0 的八文件范围。

OS 返回边界故障不代替 SQLite C 层 FULL 同步，SIGKILL 恢复不等于掉电证明。L0 的既有投影 hostile 使用明确 native SQL 合成损坏，E2 正常成功链由真实 public owner 发布；坏历史注入不能被描述为 public API 可达状态。int64 MAX 只验证纯 checked arithmetic，不伪造约九百亿亿条合法历史。首样本的三种 writer FD 角色由原 P0 拒绝；第二样本新增 FD 先由 exact snapshot guard 拒绝，不伪造非法首样本来命中被支配的 writer 诊断。合成 empty provider 与时钟不代表真实 launcher、进程或停写现场验收。


### F0_CORE P2 manager 只读观察

`tests/application/test_wechat_service_manager.py` 的 P2 用例经真实完整 observer，
使用 owned synthetic 根目录、明确的 OS 元数据映射和 fake manager 输出验证分类、
非默认来源根、disabled/unloaded、前后漂移、预算/取消、closed grammar 与错误候选保留。
source hash 另由独立标准库 JSON/长度帧 oracle 复算，不用生产 hash helper。
P2 修复回归另经公开入口核 NON_DAYU 的 origin/alias/drop-in/PID/catalog、loaded 的完整
ExecStart/双目录共识、逐序工具身份漂移、第二次 lstat 到 held FD 的 UID/GID 授权、
双根首选和 launchd 字面自由词/结构前缀歧义；masked 空执行层与合法无关状态仍有正例。

`tests/test_process_liveness.py` 验证八个固定 probe 的 argv/env 与账户 home 身份；
真实测试仅启动 fixed tiny owned Python child/同组后代，核输出、超时、setup 失败后的
清理、wait 及两次空组检查。Linux 分支的 pure 替身与受控平台实跑分别记录。
这些测试不查询本机 manager、账号进程清单或业务文件，不代表 macOS/Linux manager
格式和完整可见域已完成现场验收；原生格式未知会失败。

```bash
python -B -m pytest tests/test_process_liveness.py tests/application/test_wechat_service_manager.py --no-cov -p no:cacheprovider
```

### F0_CORE P3 Linux 逐线程源

`tests/packaging/test_host_store_v3_quiescence_process_inventory.py` 与工程模块
`dayu.process_liveness` 共用逐线程及 FD 读取逻辑。纯控件覆盖目录记录 ABI、到达 EOF、
同一操作中的控制错误优先级、叶节点读取前拒绝、文件表漂移、统计限额和 FD 回收。

```bash
python -B -m pytest -q --no-cov -p no:cacheprovider tests/packaging/test_host_store_v3_quiescence_process_inventory.py tests/test_process_liveness.py
```

原生用例需要 Linux `6.8.0-117-generic`、AArch64、glibc 2.39 和 Python 3.11
或更新版本。用无主机挂载的隔离客体，按摘要复制候选的 `dayu` 模块、契约依赖和测试
文件。将 `candidate` 设为客体源码根的绝对路径，另准备字节相同、目录为 0555、文件
为 0444 的 `unprivileged_candidate`。以三种执行方式核对自有合成进程。

```bash
bootstrap='import runpy,sys; sys.path.insert(0,sys.argv[1]); del sys.argv[:2]; runpy.run_path(sys.argv[0],run_name="__main__")'
fixture=tests/packaging/test_host_store_v3_quiescence_process_inventory.py
sudo /usr/bin/python3 -I -B -c "$bootstrap" "$candidate" "$candidate/$fixture" --native
sudo /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups /usr/bin/python3 -I -B -c "$bootstrap" "$unprivileged_candidate" "$unprivileged_candidate/$fixture" --native-unprivileged
sudo /usr/bin/unshare --mount --propagation private -- /usr/bin/python3 -I -B -c "$bootstrap" "$candidate" "$candidate/$fixture" --native-mount-boundary
```

第一个命令以客体 root 保留 `CAP_SETUID` 和 `CAP_SETGID`，连续运行三次。五个场景
覆盖同构线程、同号 FD 指向不同对象、文件系统凭据分叉、主线程退出，以及从已持目录对
夹具自身的 FD 分批读取。第二个命令验证无特权观察者的自有子进程。第三个命令的夹具会自行创建私有挂载命名空间并
切断传播，核对常规 procfs 叶路径成功及 procfs 文件和 FIFO 的跨挂载拒绝。完整自身观测请求返回
`SELF_UNPROVEN`，对应的已持目录原语由第一组独立覆盖。

### F0_CORE P3 Linux 单目标元数据

同一包装文件的主机用例覆盖有界读取与 EOF、观察者 PID 视图在目标查找前拒绝、时间代
优先级、UTF-8 原字节逐段核对、共享 FD 访问预算、一次路径留存计费及关闭后的拒绝。
运行文件用例覆盖 ELF64 双架构识别、精确累计读取、取消后的实际字节计费、数字 FD 链接
与读取对象身份漂移，以及各级持有句柄的关闭优先级。
启动身份用例核对 canonical BOOT/START 帧和金样、实际父与目标的类型化四元凭据，
以及构造前节点、保留文本与 canonical body 字节的精确预扣。

沿用上节的隔离客体和候选复制方式，在客体中确认 `/opt` 与根目录属于同一挂载。
本命令内含通过 `setpriv` 启动的无特权迁父和只授执行权限用例。`candidate` 的目录须为
0555，文件须为 0444，测量数据写入独立目录。

```bash
sudo /usr/bin/python3 -I -B -c "$bootstrap" "$candidate" "$candidate/$fixture" --native-metadata
```

连续运行三次。这个入口通过同一生产双轮采样核对父子进程、时间视图、实际运行对象与 FD。
合成夹具覆盖 NFC 路径和字面删除后缀、cwd 删除后路径复用、运行 exe 的同名替换、独立
time namespace 的时钟投影和 PID 命名空间的 procfs 挂载视图。同名替换后核对旧 inode、
完整 SHA-256、架构和两轮字节计费。cwd、迁父和同 PID exec 反例在 A 轮元数据、FD、
roster、时间视图全部通过后触发，B 轮须拒绝。额外核对私有挂载命名空间内的观察线程
FD 目录绑挂及无特权运行对象的读取权限拒绝，两例均须在读入文件字节前终止。标准输出
仅记录固定结果、合成范围和资源回收，进程身份、路径和摘要留在测试内部。

夹具从原生进程行独立复算目标和实际父的启动身份与凭据。分别稳定的两个 time
namespace 对同一合成进程得到一致的启动摘要，各自保留本视图的原生 ticks token。
这项验收覆盖同一次 Linux 内部单目标元数据。

### F0_CORE P3 Linux self 任务与 FD

隔离客体沿用上节启动方式和只读副本，以无特权身份运行三次。

```bash
sudo /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups /usr/bin/python3 -I -B -c "$bootstrap" "$candidate" "$candidate/$fixture" --native-self-task
```

真实非 leader 调用核对当前 TID 的 fdinfo、仍存活的 leader 和完整原始表。合成父进程
独立核对两线程每一轮的所有数字槽和九字段，包括已 unlink 的合成目标和观察 FD。分叉
反例在预持后切换 worker 的既有槽，保留相同数字槽全集，并由真实比较拒绝。轮间替换
反例在 A 的真实采样和 roster 复验完成后触发。每次槽读按三次计费，试验核对真实 FD
峰值、关闭以及 worker 复制表随有界退出释放。宿主便携回归也核对预算边界、末次来源
复验和关闭错误。回执只记录固定结果，验收范围为 Linux 内部 self task/FD 证据。

### F0_CORE P3 Linux 同次 self 元数据

沿用同一隔离客体、只读候选和无特权身份，连续运行三次。

```bash
sudo /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups /usr/bin/python3 -I -B -c "$bootstrap" "$candidate" "$candidate/$fixture" --native-self-metadata
```

从真实非 leader 调用的两轮内核观测核对实际父的两个持续持有句柄、原始 FD 表、目标和
父的 BOOT/START 与四元凭据、NFC cwd，以及运行文件的完整 SHA-256 和 ARM64 架构。
元数据临时句柄均在原始 FD 窗口外回收，窗口中的独立父对照只走预先打开的匿名 socket。
末次只执行一组 fresh 对照，运行文件仅核 O_PATH。真实 A 完成后切换工作目录的反例要求
B 仍读取完整运行文件、在访问 B 的原始 FD 槽前拒绝。便携回归核对父准备、两轮和末次
失证、原费用保留与关闭优先级。验收范围为同一次 Linux 内部 self 元数据。

### F0_CORE P3 参数缓冲交接

`tests/test_process_liveness.py` 的 S3a 用例向生产接管函数交付固定合成缓冲。
覆盖 UTF-8 与空词、容量竞争、取消和回调错误、清零、原始异常隔离及一次同步借用。

```bash
python -B -m pytest -q --no-cov -p no:cacheprovider tests/test_process_liveness.py -k s3a
```

测试由有界事件驱动重入和显式关闭竞争。合成缓冲交接与上节原生任务及 FD 采样分别验收。

## O20 提交后跨存储编排

`tests/investment/test_host_send_projection.py` 和 `tests/services/test_o20_host_projection.py` 使用合成原件与
无网络引擎替身验证独立 relay 配置、投影执行失败、提交 ACK 未知换连接精确重放、投影成功但消费失败、
消费 ACK 未知只读恢复，以及身份/原件摘要失配拒绝。它们不授予原消费写员权限，也不证明生产部署。
运行 `python -m pytest tests/investment/test_host_send_projection.py tests/services/test_o20_host_projection.py -q`。

真实 SQLite 的公共 capture 与私有原件逐字段相等、未提交拒绝和健康退出行为，由
`python -m pytest tests/application/test_host_store_v3_send_intent_commit_capture.py -q` 单独验证。
该原生文件必须独立进程运行，不能在其它仓储模块已触发文件创建后才建立私有创建 umask authority。

## M3 真人会话与 init 迁移

Q60 正式顺序的无数据库验证使用
`python -m pytest tests/cli/workspace_migrations/test_q60_install_order.py tests/cli/workspace_migrations/test_q60_formal_inputs.py -q`。
只读校验命令为 `python -m utils.check_q60_install_order`；它重核252份冻结来源、对象/操作全集、拓扑及每项前驱。
测试覆盖源文件单字节漂移、逐边篡改、环、重复/缺项和真实0010/I前提删除；不运行 SQL 或导入集成夹具。
`docs/plans/q60-formal-20261125/install-order-README.md` 解释 unresolved 与 F0 声明映射；
顺序验证通过不代表已安装，任何 unresolved 仍禁止执行。

ACL 的纯静态复核运行 `python -m utils.check_q60_acl_resolution` 与
`python -m pytest tests/cli/workspace_migrations/test_q60_acl_resolution.py -q`。
它不改固定 v1：独立解析2062条原 DCL，逐项核角色/对象创建前驱、权限/列/grant option及原字节顺序，
将有证据的状态写在独立分析产物；反例必须保留 unresolved，不能用“能解析”代替“顺序成立”。
详见 `docs/plans/q60-formal-20261125/acl-resolution-README.md`；本组不启动数据库或执行 SQL。

`tests/investment/test_human_session*.py` 验证纯值和完整挑战摘要；
`tests/investment/test_postgres_human_sessions.py` 以无数据库替身验证提交未知仅精确重试/读回及脱敏。
`tests/cli/workspace_migrations/test_human_session_schema.py` 验证默认禁用、独立 verifier 配置、
P-REAL 已签发身份文件、M3 独立版本图及离线迁移拒绝，不读取开发机部署凭据。 身份文件用例允许访问时间更新，同时拒绝 inode、纳秒修改时间和变更时间漂移。独占 PostgreSQL 安装回归将租户读取与插入策略分别改成恒真、恒假，再经原重复初始化入口确认漂移被拒绝。

`tests/integration/investment/test_b0_m3_decoupled_install.py` 从真实八份 Alembic revision 起库，
无 stamp、无诊断 bootstrap，验证 M3 新装、重复安装、中段 DDL 失败全根事务回滚，以及真实 CLI init 两插件调度。
前后比较完整 F0 基线规范目录字节（包含原 lease/ARC 守卫与 ACL），原平台 head 保持0008，M3 私有 head 为0009。
无 Q60 时独立 verifier/原 app 都拒绝且业务表零写入；这不是 Q60 正式部署或正式端到端通过的证明。

`tests/integration/investment/test_b0_q60_formal_boundary.py` 在同一真实0008＋独立0009基线上，
逐个执行冻结 P1 的 Q60/Q68/Q69 建表原字节，再调用未修改的 F0 目录校验，证明旧闭集拒绝新增根表。
断言根回滚后原 F0 完整回执、M3 原始目录行和两个版本头逐字节不变，并能精确重放 M3 安装。
独立阻断清单位于 `docs/plans/q60-formal-20261125/manifest.json`；这不是 Q60 正式安装/重放/中段失败验收，
不得以其替换下述业务夹具或把诊断端到端声明为正式端到端。

`tests/investment/test_f0_extension_manifest.py` 验证显式扩展清单的独立摘要、规范编码、完整身份签名、
属主/ACL/DDL/正文摘要以及精确全集比较；这是纯值测试，尚不代表实库采集、B/I 接入或 owner 生产签发已完成。
`tests/integration/investment/test_b0_q60_formal_predecessor_contract.py` 从真实0008＋独立0009出发，
经原 provision/anchor/attempt/Alembic 协议生成真正的 P/B/F/E/I 与0010，验证 M3 严格接纳与精确重放、
缺 anchor 或同头目录漂移仍拒绝、旧 Job 权限补丁仍拒绝；回滚后原 I 准入及完整 history 不变。
它不改旧 F0 测试断言、不使用诊断父链，也不证明 Q60 安装完成。M3 读回传递原根锁 witness，不重复 acquire。

`tests/integration/investment/test_b0_q60_real_i_frontier.py` 独立验证真实0010的 PBFEI、原操作键精确重放、
M3 对缺失/错库 authority 与同头目录漂移的严格拒绝，以及 Q01 建表后注入 `P0001` 的全根事务回滚。
运行 `python -m pytest tests/integration/investment/test_b0_q60_real_i_frontier.py -q -s --timeout=90`；
目录快照的无绑定原始 SQL 使用 `exec_driver_sql(..., execution_options={"no_parameters": True})`，
避免 psycopg 将 `LIKE 'dayu_%'` 的百分号解析为占位符。测试不执行旧 Job 权限补丁；
Q60 只续验第1步真实 I 准入，下一 unresolved 步骤不执行，不等于 Q60 已安装。

`tests/cli/workspace_migrations/test_q60_creation_policy.py` 复算独立固定的创建阶段策略，
只把 catalog/body_dependencies 转为强制运行期义务，不改原 ACL、asset_order 或安装许可。
`tests/integration/investment/test_b0_q60_post_create_policy.py` 在原协议真实 0010/I 与 M3 上，
完整文件验证函数 CREATE 后的真实 OID/owner/目录差集及源属性，并证明缺依赖、额外/缺少对象、
属性漂移与不支持的正文语义均全根回滚，原头/目录/I 字节不变。
它保留 v1 历史策略入口拒绝 step2 的 asset_order，以及独立验后 handler 对原 step2 缺依赖的拒绝；
不把隔离正控制当作跳过顺序安装，不把函数有界 handler 当作全种类 CREATE 已支持。

`test_q60_creation_policy_v2.py` 验证新裁定只移除静态 asset_order，不清除其它问题，也不改变原固定 v1。
`test_q60_creation_policy_v3.py` 验证原文增量层只接入 7 条原字节步骤（2 个守卫函数独立资产 + `knowledge-functions.sql`
5 条语句切片）、新增 5 条 requires 边与 2 个 `source_pins`，同时核对切片摘要、selector 边界、插入位置、
字节序重算与规范编码，并断言两张被阻断的表未进入步序、冻结的 v2 与两个许可字段未被改写。
`test_q60_creation_policy_v4.py` 离线复算四份裁定派生层：固定 v3 原件，新增 O08 schema/表保护链十八步及两条 quant 授权，
同一来源路径归并 pin，并验证 selector、切片摘要、字节序、重复键及完整派生漂移拒绝。
B 单独以 v3 原列表为稳定优先级，为 65 条保守候选补 PUBLIC REVOKE 完成依赖，核对 2,949 条位置变化；
合并 A+C 后为 6,916 步、256 个 pin、140 个字节序键。D 保留不同表上的全部触发器，不去重。
运行 `source .venv/bin/activate && python -m pytest tests/cli/workspace_migrations/test_q60_creation_policy_v4.py -q`；
类型检查运行 `pyright utils/check_q60_creation_policy_v4.py tests/cli/workspace_migrations/test_q60_creation_policy_v4.py`。
`test_q60_creation_policy_v5.py` 离线复算 R3 O15 表块十条原文步骤，验证固定 v4、18 条新边、稳定拓扑、pin/字节序增量及完整漂移拒绝；运行 pytest 和 pyright 时使用上述 v4 命令对应的 v5 路径。
测试禁止网络，不连接数据库；静态顺序证明不构成完整业务依赖、运行期 ACL 或安装验收。
`test_b0_q60_order_runtime.py` 验证同根 completed 前驱断言、真实缺表缺函数的缺边诊断，
并在内存删除核心断言后重跑原负例，要求变异子进程失败，禁止磁盘替换或弱化原断言。
`test_b0_q60_ordered_prefix.py` 在真实 I 上从头连续执行；首个缺边即全根回滚，不能跳过前步转跑后续独立创建子图。
原生 `42704/42P01/42883` 保留原码和消息，同时登记 `Q60_ORDER_EDGE_MISSING:<identity>`。

`test_q60_schema_source.py` 对照固定 selector 复核五份原始 CREATE SCHEMA，覆盖普通语句及 AUTHORIZATION 的语法拒绝。
`test_b0_q60_schema_post_create.py` 在独占真实 I 上核对单一 namespace、有效属主、ACL 和精确依赖差量，
并对错语义负例核对 SQLSTATE 和整根回滚。
分别运行 `python -m pytest --no-cov tests/cli/workspace_migrations/test_q60_schema_source.py -q`
和 `python -m pytest --no-cov tests/integration/investment/test_b0_q60_schema_post_create.py -q`。

实现冲突的只读契约复核使用 `python -m utils.audit_q60_implementation_conflicts`，
对应 `tests/cli/workspace_migrations/test_q60_implementation_conflicts.py`。
独立 v2 保留历史 v1 字节，只条件授权 bounded guard 的四版哈希前驱升级链；
三份原 verify DO 与四份原 CREATE 必须按契约顺序执行，threshold 原 DO 的宽前驱集合不代替严格邻接要求。
其余四组仍未选择后继实现；源 catalog 规格相等不等于实库目录已经验证，
契约重放通过也不代表连续前缀、整链运行或正式安装通过。
`tests/integration/investment/test_b0_q60_guard_upgrade.py` 在独占真实 I 库上检查输入源单字节漂移、
实际前驱正文/ABI/owner/ACL/config 漂移及跳链的 `55000 / Q60_FUNCTION_IMPLEMENTATION_CONFLICT` 拒绝，
并逐例比对全根回滚后的原目录与 authority anchor。
缺 profile 时必须拒绝且不发送升级 CREATE；原 verify DO 自身拒绝也不得被吞掉。
测试中为负控制直接布置原中间版本不算成功升级链，不能据这些反例宣布整链或正式安装通过。
`python -m utils.audit_q60_pending_obligations` 与 `test_q60_pending_obligations.py` 默认验证独立 v4：
当前所有输入逐项固定并重算来源 selector、handler AST 和报告字节；单字节漂移必须拒绝。
v1/v2/v3 JSON/README 按独立摘要验证历史快照，v3 完整性声明保留，历史 pin 不要求匹配当前源码。
v4 将 SQL 正文 AST、schema handler、两个执行分派和生成器作为显式后继来源，
`q60_obligations_v4_pins.py` 提供独立版本信任根，避免生成器自含自身摘要的循环。
767/100 是原创建策略的基础快照，不是当前正文图计数，所有运行期义务仍未据此视作通过。

`test_b0_q60_sql_body_ast.py` 在独占 PG16.14 验证 WHERE/RowExpr/CTE/EXTRACT/JOIN/USING
不会被误作类型名，原 a068:s0031 CREATE 成功后仍以明确 0A000 拒绝未支持的绑定，
并覆盖真实缺函数/缺类型和闭合 SQL 标量的目录差量；动态 SQL/过程体负例由
`test_b0_q60_post_create_policy.py` 保留。运行：
`python -m pytest --no-cov tests/integration/investment/test_b0_q60_sql_body_ast.py -q`。
仅无外部绑定的闭合 SQL 标量与既有单参数转 text 的有界 PL/pgSQL 语法可通过；
复杂查询的调用点重载、隐式类型转换、关系列及 CTE 作用域尚不构成完整绑定证明，必须拒绝。
每份真实 PG 测试通过自己的 module fixture 启动并清理独占容器；不能把静态接受数当作实库通过数。

依赖封闭子图使用 `test_q60_dependency_closed.py`、`test_q60_dependency_closed_runtime.py`
与 `tests/integration/investment/test_b0_q60_dependency_closed.py`；它与连续前缀入口分开，
不得把结果标成 contiguous prefix。固定图的 6887 单元分为 6304 可运行、99 直接阻断、484 受牵连，
583 包含后两类，不得重复加计。报告为每个未运行单元保存阻断根，首错之后未尝试的可运行单元另行列账。
真实 PG 探针预算为 3600 秒，必须走原类型执行/验后器和全根回滚；pytest 探针通过不等于安装通过。
运行示例为 `PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_dependency_closed.py -q -s --timeout=3700`。
历史 v1 观察见 `docs/plans/q60-formal-20261125/dependency-closed-README.md`；
原 SQLSTATE/缺边诊断、I/目录/anchor 恢复及实际到达的词法兜底数量必须分开断言。

原字节 provider 补集与全量引用图使用 `test_q60_provider_inputs_v2.py`、`test_q60_reference_inventory.py`、
`test_q60_provider_order_v2.py`，真实 I 目录捕获另见 `test_b0_q60_reference_baseline.py`。
新探针运行 `PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_provider_input_v2.py -q -s --timeout=3700`，
显式传入 `prepare_f0_provided_inputs`，在原强准入根内构建 provider 图、全量盘点与逐对象验真后投影，
返回值的 `.graph/.policy/.report` 分别保存实际输入与观察。
该探针现同时断言原 `a015:p1363` 与 `a015:p1607` 通过及实际列 `numeric(38,0)` 类型证据；图/顺序使用独立
`body-order-f0-provided-v1.json`、`install-order-f0-provided-v1.json` 观察路径，追加实际 verifier 源码摘要，
不覆盖历史 provider v2 或 identity-cast 封存文件。CHECK 改用独立原表达式 PG 解析见证，不以实际 conbin 自身自证：
仅对原 I 保护面之外的新普通永久表，先核核心目录摘要、解析环境、类型及函数闭包，再以 `ALTER TABLE ONLY`
增加唯一 `NOT VALID` CHECK，核中间目录唯一对象、完整依赖、relchecks 精确 +1，严格 DROP RESTRICT 后比对全像恢复。
比较两个独立 conbin 的封闭原生树，只去 location；CONST 完整 Datum、转换、绑定 OID 与列表顺序均保留。
未知节点/字段、不安全路径、event trigger、非核心或 domain 类型等均 fail closed；NOT VALID 不被当成无副作用保证。
`test_b0_q60_native_check.py` 验证原 p1607、38 位错常量、未知 ROWCOMPAREEXPR、同 OID 核心目录漂移、
路径/domain/event canary、额外见证对象及 DROP 原 SQLSTATE，全部比对整根恢复。
`test_b0_q60_identity_cast.py` 保留原 p0061/p1363、错 typmod 两方向、有 typmod 非列拒绝；
无 typmod 非列转换若被 PG 完全消去，则以原生树相同作为等价正例，不用手写折叠推断。
内存 AST 删除原生比较核心后，原错误实际 typmod 与 38 位错常量负例必须失败，且生产文件字节不变。
纯测试 `test_q60_pg_node_tree.py`、`test_q60_check_binding_catalog.py` 验证封闭语法与独立目录绑定，不能代替实库验证。
矩阵原件见 `check-normalization-matrix-v1.json`；历史 identity 观察与旧策略测试残留见 `identity-cast-README.md`。
键表达式与 policy 仍使用 `ExpressionColumn` 和共享 canonical，不因 CHECK 原生后继而视为整体风险已关闭。
F0 已提供对象使用 `test_q60_f0_provided_objects.py`、`test_q60_f0_provided_catalog.py`、
`test_q60_f0_provided_order.py` 与真实 PG 的 `test_b0_q60_f0_provided.py`。
全部结构 CREATE/ADD CONSTRAINT 与同根真实 I 基线逐项匹配；存在性不免除 P1/F0 来源、原生语义与实际目录定义核验。
仅 `f0_provided_verified` 且无旧问题的单元移出活动图，完整原件仍保留；所有下游 requires 显式改指 F0 frontier。
不等价/未知类别保持 `f0_definition_conflict`，不使用 IF NOT EXISTS 或吞重复错误；原重复 CREATE 的 42P07 负例仍须通过。
探针单列 `source_steps_before_f0_projection` 和 `f0_provided_verified_excluded`，不得将原件数、活动步数和实际 SQL 通过数混记。
同名索引额外键变异必须冲突而非 verified，并比对原根目录/authority 恢复；完整范围见 `f0-provided-README.md`。
普通 btree 的部分索引谓词由 `test_b0_q60_index_trigger_policy.py` 核源表达式、实际
`pg_get_expr(indpred,indrelid,false)`、父表列类型和完整目录差集；错谓词、缺失/额外谓词必须拒绝。
PG16 将 `WHERE TRUE` 规约为空 `indpred` 的形状有单独正例，`INCLUDE` 仍是 fail-closed 负例；
当前真实 PG 文件为 `59 passed in 89.31s`。
旧输入需显式传入 `prepare_frozen_v1_inputs`，不提供隐式兼容入口。两者都在同一真实 I 准入根准备输入，
核准备前后目录一致，再在执行根逐步验后、首错停止及完整回滚；预算均为 3600 秒。
引用盘点区分立即执行的 DO 与存储函数正文：DO 的目录探针是硬前驱，存储正文的延后探针仍受可用性门禁约束；
INSERT 目标列括号不得伪装成函数调用，FROM/JOIN 真函数不得被抹除。
缺 selected creator 且缺真实 I 对象的 dayu 引用登记外部前置，动态不可绑定范围单独阻断并传播牵连；
名字/目录存在不等于版本、overload、权限或正式提供方证明。当前新图与实测边界见
`docs/plans/q60-formal-20261125/provider-order-v2-README.md`。

I0 SQL 函数体证据桥使用 `test_q60_body_contract.py` 与 `test_b0_q60_body_pg_analysis.py`。
前者纯单元核验原文字节/span、ABI、前驱与诊断信封；后者自行创建独占 `postgres:16.14-bookworm`
容器，仅向宿主 loopback 发布随机端口，关闭驱动自动 PREPARE，结束后删除容器及匿名数据卷。
真实矩阵覆盖同步 NoticeResponse 原/重写树、R1 影子树、R4 有类型 PREPARE 赋值、原生错误传播、
GUC 恢复、辅助对象/准备语句清理及主要目录精确回滚。域、数组、复合、SETOF/TABLE、typmod、unknown
与多态分别保留已观察行为和未证边界；目前仅 int4 常量到 int8 返回转换有窄域对拍证明。
桥的 `accepted` 仍为 false，未接入现有验后分派，测试通过不能解释为 49 项 SQL 安装通过。

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_q60_body_contract.py tests/integration/investment/test_b0_q60_body_pg_analysis.py -q
pyright utils/q60_body_contract.py utils/q60_body_pg_analysis.py tests/cli/workspace_migrations/test_q60_body_contract.py tests/integration/investment/test_b0_q60_body_pg_analysis.py
```

I0-2 的闭域语义复核使用 `test_q60_body_pg_analysis_2.py` 与
`test_b0_q60_body_pg_analysis_2.py`，仅针对 `utils/q60_body_pg_analysis_2.py`。
实库夹具创建 `--network none` 的 PG16.14 容器，不发布数据库端口，经独占 `docker exec`
字节中继取证；结束清理容器及匿名卷。覆盖完整 Query/utility 字段、位置参数与多维数组、
显式 JSONB 字面量、bootstrap 输入/validator/转换身份、普通 owner 权限、原生错误、GUC
恢复、十六目录差量及 PREPARE 清理。五个固定 JSONB 原文逐个取证，49 项原文分区仅只读重放，
不执行其余44项和前驱安装。域、一般复合/集合/多态/typmod/unknown/重写与用户依赖继续拒绝。
该模块的 `accepted=True` 仅表示闭域正文证据通过，尚未接入现有安装分派。

```bash
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task22/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_pg_analysis_2.py tests/integration/investment/test_b0_q60_body_pg_analysis_2.py -q --override-ini addopts='' --cov=utils.q60_body_pg_analysis_2 --cov-report=term-missing
pyright utils/q60_body_pg_analysis_2.py tests/cli/workspace_migrations/test_q60_body_pg_analysis_2.py tests/integration/investment/test_b0_q60_body_pg_analysis_2.py
```

Q60 关系正文闭域使用 `test_q60_body_relational.py` 与
`test_b0_q60_body_relational.py`，只验证独立的 `utils/q60_body_relational.py`。
矩阵包含 CTE 同名遮蔽、VALUES 多列、子查询、内连接/CROSS JOIN、LATERAL、相关查询、
EXISTS/标量 SubLink，以及缺列、别名冲突、图外关系、伪前驱、schema/owner/ACL、RLS 和 view 重写反例。
物理关系因冻结契约缺少来源认证接口而在 CREATE 前拒绝；正例限无物理关系的同型标量返回，
多列只在内部查询支持，TABLE/复合返回、调用、一般转换、外连接/NATURAL/USING 继续拒绝。
真实 RLS 使用非 superuser 角色取证；辅助 PREPARE 不执行，属于 shadow，不能冒称赋值转换树。
测试独占创建 `postgres:16.14-bookworm --network none`，用后删除容器及匿名卷，不运行完整安装集。

```bash
source .venv/bin/activate
mkdir -p workspace/tmp/q60-task24
COVERAGE_FILE=workspace/tmp/q60-task24/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_relational.py tests/integration/investment/test_b0_q60_body_relational.py -q --override-ini addopts='' --cov=utils.q60_body_relational --cov-report=term-missing
pyright utils/q60_body_relational.py tests/cli/workspace_migrations/test_q60_body_relational.py tests/integration/investment/test_b0_q60_body_relational.py
```

Q60 语法/验后工具使用测试依赖 `pglast==6.17`，启动时核对其原生 parser 为 PG16；不用于业务运行依赖。
`tests/cli/workspace_migrations/test_q60_cross_migration.py` 校验独立前置清单，保留全部 25 项 ACL 缺口，
区分真正缺少正式提供方的对象与清单中已有、但晚于 GRANT 的创建步；存在性不等于来源或权限证明。
`test_b0_q60_cross_migration.py` 从原协议真实 I 出发，直接经过 ACL 执行入口，验证缺失前置时
以 `55000 / Q60_CROSS_MIGRATION_PRECONDITION_MISSING:<step>:<identity>` 拒绝，原 DCL 零执行且整根回滚。
上述跨迁移测试重放历史缺口：`sealed_*` 六视图在旧顺序中晚于 ACL，新正文图另以创建前置修正，不放宽判据。
provider 输入 v2 另从同份固定完整成本来源补入原先遗漏的六个 CREATE 与六个 OWNER；O31 只作为原 prosrc 哈希对照，
不是创建提供方。新图仍有其它外部前置与实现冲突，`installable=false`、`live_acl_verified=false`；
不得把静态创建链解除或探测成功登记成真实 ACL/正式安装通过。

`tests/cli/workspace_migrations/test_q60_generated_selectors.py` 只读核对 13 个生成单元的原规格选择器，
其中 11 个来自 matrix、2 个来自 F2，JSON 规格区间与派生 SQL 区间分别固定。
`generated-selectors-v1.json` 记录生成器整文件摘要、13 个原 bundle 摘要及 39 个子动作选择器；
重放一致与 PG16 语法扫描不代表真实对象绑定已通过，运行期状态保持未核验。
函数正文盘点可显式传入固定生成清单：
`python -m utils.audit_q60_function_bodies --summary --generated-manifest docs/plans/q60-formal-20261125/generated-selectors-v1.json`。
不指定参数时保留只盘点原 selector 的边界；指定后逐个重放 13 个 CREATE 正文并扫描 SQL，
不再把这些正文挂在缺少 selector 的名下，原 82 项离线 PL 绑定缺口仍保留，不宣称函数只读。

`test_b0_q60_unparsed_control.py` 验证固定原文角色与断言控制块：角色七项危险属性全假、无成员关系，
原有角色不收养；断言必须有真实不变量与前驱正文证明，未知闭包、扩展和目录手术不泛化为任意 DO 执行。
`test_q60_unparsed_surgery.py` 仅验证 25 个 DO 的静态原生模型和期望配方，
不是目录手术运行期处理器或正式安装通过；不能把标签、语法分类或模型数量当作实际验后数量。

`utils.audit_q60_expression_inventory` 只读遍历固定清单的 constraint/index/trigger/policy，
逐表达式保留原 selector、源/语句/表达式摘要、原生 AST 形态、次数与例子。
源码 ARRAY/SubLink 与 IN 反解产生的 ARRAY 分开计数；语法通过不代表目录绑定或运行期验收。
`test_b0_q60_native_expression.py` 对固定 CASE、双 BETWEEN、EXTRACT、numeric typmod 与 DISTINCT 原件分别实建，
再用确实不同的错源验证稳定 55000 拒绝；正确源正控制不能省略。
`test_b0_q60_key_constraint.py` 实建普通/NULLS NOT DISTINCT/外键及排他约束，核对隐式索引、触发器和源表达式。
`test_b0_q60_resolved_creation_run.py` 在同一强准入根先验真 F0 已提供索引，再消费投影后的活动图，
按原 ordinal 执行前驱实际满足的已解析创建子图并记录真实 OID/owner/目录行；定义不同的同名索引保持
`f0_definition_conflict`，未经投影的原重复 CREATE 仍保留真实 42P07。不等同全部步骤的连续安装，既有 ACL 不扩张。
这些跨时段的全字段目录快照先在各自独占、最终销毁的测试集群暂停 autovacuum 并等待零 worker，
仍比较系统 TOAST 的统计/冻结字段，不删除目录字段来消除后台维护差异。
`test_b0_q60_parent_read_rollback.py` 将双集群失败回滚用例与模块级 parent-read 集群分离，避免 authority anchor
和容器生命周期重叠。待办：生产冲突诊断应分别报告五元迁移身份漂移与 DDL SHA 漂移；在生产边界获准修改前，
测试继续只要求现有 fail-closed 身份校验，不以放宽验证或改写诊断实现消除冲突。

Q60 创建验后还覆盖函数 `RETURNS TABLE` 与返回 `char` typmod 的原生 `pg_proc` ABI、
复合 `CREATE TABLE` 的列/default/generated/约束/隐式索引/依赖闭包、constraint/WHEN/UPDATE OF trigger，
以及 security-barrier 多表 JOIN view 和 `ALTER VIEW OWNER`。这些测试均使用真实 PostgreSQL 16.14，
错语义负例在内存中变更实际 DDL，并要求整根回滚后完整目录等于基线。固定 view 组另逐份重验
asset/selector/SHA，执行 7 份真实前驱、6 份 `CREATE VIEW` 和 6 份 `ALTER VIEW OWNER`；
`CREATE SCHEMA` 因涉及 ACL/permission 裁定仍保持 fail-closed。

```bash
python -m utils.audit_q60_expression_inventory
python -m pytest tests/integration/investment/test_b0_q60_native_expression.py tests/integration/investment/test_b0_q60_key_constraint.py -q
python -m pytest tests/integration/investment/test_b0_q60_resolved_creation_run.py -q -s
```

```bash
python -m utils.check_q60_creation_policy
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_post_create_policy.py -q -s --timeout=90
python -m pytest tests/cli/workspace_migrations/test_q60_creation_policy.py tests/investment/test_architecture_boundaries.py -q
```

`tests/integration/investment/test_b0_m3_trusted_human_session.py` 创建独占 PostgreSQL 16，
走原生 Q60 发布、owner provisioning、独立 verifier 登录及原 app 授权，不直插 M3 映射。
测试实际新迁移失败全回滚、重复准入与目录漂移、闭集三动作、错绑零业务写、撤销先行竞态、
原确认真实提交丢 ACK 后换连接只读恢复，以及 replica 下 ALWAYS 不可变触发器。
它不使用真实 IdP、真实用户断言或非测试数据库。schema 安装不等同 production composition 验收。
该业务夹具现在先真实运行八份迁移、安装 M3 并断言 Q60 不可用，再装隔离原生诊断父链/原 Q60 发布代码。
已移除 stamp；晚装前后核对 M3 函数 OID/xmin 不变，不能靠重装 M3 获得成功。
但诊断父链仍不是正式 Q60 提供方，业务行为验证不得代替独立文件中的正式 M3 迁移验收。

```bash
python -m pytest tests/integration/investment/test_b0_m3_trusted_human_session.py -q
python -m pytest tests/integration/investment/test_b0_m3_decoupled_install.py -q -s
python -m pytest tests/integration/investment/test_b0_q60_formal_boundary.py -q -s
python -m pytest tests/investment/test_architecture_boundaries.py -q
```

`tests/services/test_oidc_human_session_authority.py` 使用真实合成 RSA 签名和 `httpx.MockTransport`，
验证固定 RS256、issuer/audience/时间/完整 challenge、唯一公开 JWK、轮换、撤销/未知状态、端点失败、
超限及 malformed 拒绝和脱敏。每次调用重新请求当前 JWKS/状态，没有缓存兜底，不访问网络或存储。
断言状态端点必须由部署方确认支持该断言类型；普通 OAuth introspection 不自动等于 ID token 撤销查询。
adapter 没有通用 provider 注册、发现或 UI 配置入口；同断言会话键稳定，持久化精确重试返回原验证事实。
真实 claim 形状包含一小时 `exp-iat` 与数小时前 `auth_time`；新鲜度仅检查 `iat`，未来/过旧签发拒绝，截止取 token/challenge 较早值。

```bash
python -m pytest tests/services/test_oidc_human_session_authority.py tests/services/test_human_session_authority.py -q
```

## M3 Service 装配与整体不变量验收

`tests/services/test_human_decision_service.py` 验证纯协议的 `challenge/verify/record/read`、持久事实边界、
逐字段漂移失败传播、原事实精确重试、重建实例和关闭后不可用；不再把内存缓存当作授权真源。
`tests/application/test_human_decision_startup.py` 验证完整配置先行准入、默认 unavailable、独立 verifier、
唯一资源 owner、失败逆序关闭及第五项有条件注册；已有 `test_service_startup_preparation.py` 仍验证默认四项及 Host/Fins 生命周期。
`tests/investment/test_human_session_runtime.py` 验证当前角色、物理数据库、原函数体、RLS/ACL 与 owner 漂移拒绝。

`tests/integration/investment/test_b0_m3_human_decision_end_to_end.py` 创建隔离 PG16 和 loopback HTTPS 测试 IdP，
经真实 TLS、RSA/JWKS、当前撤销查询、owner provisioning、独立 verifier 与原 app 执行，不构造 synthetic Verified DTO。
它显式串接同一已封存 Q53/Q68、Q69 匹配 trace 和不可执行 Q60，并由另一 Python 进程在数据库强制只读连接上比对全部原回执字段。
矩阵包含三动作、同键重放、逐字段/跨租户漂移、真实 commit 后丢 ACK、撤销前后、旧普通确认冲突和独立 Agent/app、SYSTEM LOGIN 直写拒绝。
新增登记/提交两入口各六种完整输入/简报 ID、version、sha256 错绑：稳定错误且五张 M3 业务表、两张原动作表逐行字节不变。
Q60 晚装后的成功决策也以真实 HTTPS/RSA 与独立进程核验；该端到端仍依赖上述原生诊断父链，不宣称正式端到端已关闭。
还覆盖同断言二次 verify、新 challenge 不可变替代及旧会话拒绝、未决会话过期后重验；
同断言按核验完成时间逆序登记仍返回 canonical 事实，较旧接受挑战迟到不能替代较新拒绝挑战；时间字段漂移同样写前拒绝。
`m3_restart_process.py` 通过正式装配在新 Python 进程持原事实提交，不重验或重签，再由另一个强制只读进程核验原回执。

整体不变量不以“无相关代码”或行数代替：

- 每个用例前后，对全部原用户 schema 的表逐行读取 `record_send` 原 wire 字节并完整比较；仅排除本次合法动作写入的
  原确认/人工动作两表及独立 M3 新表。Q53/Q60/Q68/Q69 原表必须存在且有原数据。
- 同时覆盖实际 broker/资金/订单表目录；为每个禁止写的原表安装测试专用 ALWAYS statement 触发器。
  违规尝试先增加不随事务回滚的独立 sequence 再拒绝，整个验收必须保持零；每次快照都核对守卫完整覆盖和实际启用状态。
- 比对全部原 writers 的完整定义/owner/ACL 字节、全部原 sequence 状态，并按实际列依赖对收益/风险/成本证据逐表计算前后 SHA-256。
  三类证据都必须有实际数据，不允许空集合验收。
- 只有整套用例无失败且整体不变量通过才输出 `M3-S5 INVARIANTS PASS`，生成唯一的
  `workspace/tmp/m3-s5-invariants-<id>.json`（逐表/逐 writer/证据分组前后摘要，无凭据）。测试 IdP 不是生产真人在场证明。

```bash
python -m pytest tests/services/test_human_decision_service.py tests/application/test_human_decision_startup.py -q
python -m pytest tests/integration/investment/test_b0_m3_human_decision_end_to_end.py -q -s
python -m pytest tests/investment/test_architecture_boundaries.py -q
```

Q60 P0 基础模块使用 `test_q60_pl_ast.py`、`test_q60_pl_scope.py`、`test_q60_pl_tupledesc.py`
做纯单元验证；任务19的外部样本存在时，额外逐字节复跑 `/tmp/q60_task19/functions.json`
中的561份原文与46项原错误。缺样本时显式 skip 这两项外部回归，不能报告561项已复跑。
语法可解析不代表调用/字段/返回语义通过；行号锚不代表完整源节点覆盖。
作用域测试使用显式原文块/声明身份，SQL 值映射仅支持已声明的标量名/标签限定小域；
字段、星号、位置参数和未支持查询节点必须拒绝，不以 token 全局替换冒充 PL 绑定。
`test_b0_q60_pl_tupledesc.py` 自行创建并清理无网络、无宿主挂载/端口的
`postgres:16.14-bookworm` 容器，验证真实列物理槽、删除列、类型修饰、排序规则、域数组 OID
及 receipt/前沿漂移；合成表 receipt 不代表原561函数前驱已安装或验后通过。

```bash
source .venv/bin/activate
python -m pytest --no-cov tests/cli/workspace_migrations/test_q60_pl_ast.py tests/cli/workspace_migrations/test_q60_pl_scope.py tests/cli/workspace_migrations/test_q60_pl_tupledesc.py tests/integration/investment/test_b0_q60_pl_tupledesc.py -q
pyright utils/q60_pl_ast.py utils/q60_pl_scope.py utils/q60_pl_tupledesc.py tests/cli/workspace_migrations/test_q60_pl_ast.py tests/cli/workspace_migrations/test_q60_pl_scope.py tests/cli/workspace_migrations/test_q60_pl_tupledesc.py tests/integration/investment/test_b0_q60_pl_tupledesc.py
```


Q60 S1 使用 `test_q60_pl_expression.py`、`test_q60_pl_cfg.py`、`test_q60_pl_routine.py`
验证逐状态请求、三种冲突策略及源码指令身份、SQL辅助回执漂移、IF/ELSIF/过程CASE全部控制边、
合成RETURN落空路径、RAISE格式参数数量与延迟RETURN转换的默认拒绝。
表达式消费者只接收 `q60_body_contract.BodyAnalysisResult`；测试替身声称SQL成功仍不能证明PL转换链。
当前没有生产PL等价证据桥，缺完整源区间和局部作用域归属时明确返回0A000，不获得安装许可。
存在 `/tmp/q60_task19/revised-batches.json` 时逐id核验精确S1的57份原文摘要及静态拒绝；
缺失时该外部样本回归显式skip，不能报告57份已核验。这些测试不启动数据库，也不执行业务函数。

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_q60_pl_expression.py tests/cli/workspace_migrations/test_q60_pl_cfg.py tests/cli/workspace_migrations/test_q60_pl_routine.py --cov=utils.q60_pl_expression --cov=utils.q60_pl_cfg --cov=utils.q60_pl_routine --cov-branch --cov-report=term-missing
pyright utils/q60_pl_expression.py utils/q60_pl_cfg.py utils/q60_pl_routine.py tests/cli/workspace_migrations/test_q60_pl_expression.py tests/cli/workspace_migrations/test_q60_pl_cfg.py tests/cli/workspace_migrations/test_q60_pl_routine.py
```

### Q60 SQL 调用绑定的独立闭域测试

`test_q60_body_calls.py` 与 `test_b0_q60_body_calls.py` 验证
`utils/q60_body_calls.py` 的限定/非限定重载、隐式/显式整数转换、原生歧义42725、
默认/VARIADIC/多态/unknown拒绝、真实目标及转换图前驱、owner/ACL/path与诊断完整性。
系统前驱必须由调用方显式纳入冻结图，并通过固定PG16.14基线和当前目录双重认证；
用户receipt不成为可信来源。普通角色的INVOKER/DEFINER与temp函数可见性也在真实矩阵内。
23份冻结FuncCall原文只静态核对摘要与拒绝，不运行其CREATE。

集成测试默认只创建自己的 `postgres:16.14-bookworm --network none` 容器，
不发布数据库端口、不挂宿主目录，并在finally清理容器及匿名卷。
`Q60_TASK23_CONTAINER` 仅用于复用本次开发者自建、带 `q60.task=23` 标签的隔离容器，
使用此参数时清理由该开发者承担。测试不连接项目数据库，不运行完整安装集。

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task23/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_calls.py tests/integration/investment/test_b0_q60_body_calls.py -q --override-ini addopts='' --cov=utils.q60_body_calls --cov-branch --cov-report=term-missing
pyright utils/q60_body_calls.py tests/cli/workspace_migrations/test_q60_body_calls.py tests/integration/investment/test_b0_q60_body_calls.py
```

该模块只证明固定系统调用、非collatable整数/布尔输入及同型返回；其它类型、一般函数、
关系/复合/集合/用户前驱或返回赋值转换继续拒绝。未接分派或更改pin，测试通过不构成正式安装验收。

### Q60 I1 运行内来源与 v5 来源门禁

`test_q60_provenance_registry.py`、`test_b0_q60_provenance_registry.py` 验证真实
runtime/prefix 类型验后产出来源登记、对象引用图边、已完成创建步骤、当前对象和同根消费。
登记污染、伪地址、失效、缺边、未来步骤及 owner/ACL 漂移逐类拒绝。
任何子事务回滚保守撤销全部登记，包含曾替换后恢复原 OID 的对象；根回滚、提交及原驱动根结束均不可复用。
正文只读协议不接受外部 JSON/字典，自有正文探针回滚也显式撤销来源。

调用新增闭域是限定普通 SQL 整数/布尔单标量用户函数；关系新增闭域是 ONLY 单普通表列投影。
calls/relational 入口可显式消费真实来源协议；未提供能力时沿用原拒绝，原类型验后守卫不变。
复杂类型、集合、返回转换、RLS/一般重写仍拒绝。
`test_q60_pending_obligations.py` 当前重放 v5 并独立保留 v1–v4 历史字节门禁，
新增来源逐份验证单字节漂移拒绝；静态义务与局部正文证明不构成正式安装验收。

集成测试只使用自行建立的 `postgres:16.14-bookworm --network none` 容器及本机独占中继，
无数据库端口发布或宿主挂载，finally 删除自有容器与匿名卷；不连接项目库或运行完整安装集。

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task27/coverage python -m pytest tests/cli/workspace_migrations/test_q60_provenance_registry.py tests/cli/workspace_migrations/test_q60_pending_obligations.py tests/integration/investment/test_b0_q60_provenance_registry.py -q --override-ini addopts='' --cov=utils.q60_provenance_registry --cov=utils.q60_body_trusted --cov-report=term-missing
pyright utils/q60_provenance_registry.py utils/q60_body_trusted.py utils/q60_body_contract.py utils/q60_obligations_v5_pins.py utils/q60_order_runtime.py utils/run_q60_ordered_prefix.py utils/run_q60_dependency_closed.py utils/audit_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_provenance_registry.py tests/cli/workspace_migrations/test_q60_pending_obligations.py tests/integration/investment/test_b0_q60_provenance_registry.py
```


### Q60 I2 正文入口与 v6 静态结算

`test_q60_body_provenance_i2.py`、`test_b0_q60_body_provenance_i2.py` 覆盖正文公共入口的来源消费：
用户函数与 ONLY 单普通表都必须有同物理连接/根、图内边、已完成创建步骤和有效登记。
正例核完整证据及回滚撤销；负例逐类覆盖登记失效、子事务回滚、无图边、未来步骤、
OID/地址/owner/ACL 漂移、字典、自签协议、直接构造前驱和不提供登记表。
ONLY 的 utility 模型精确保留 `inh=false`；普通继承读取保持拒绝。

v6 使用独立命令 `python -m utils.q60_runtime_obligations_v6` 重算；原 v5 命令和历史字节继续可验证。
该版本空间与 `dependency-closed-run-v6.json` 分离。49份原文按 SHA 逐项核对，静态支持域与运行验收分别记录；
运行已验步骤仍为0，正式分派未新增放行。实库测试复跑原五份 JSONB 正文，不执行其余44份或其前驱。

```sh
source .venv/bin/activate
python -m utils.q60_runtime_obligations_v6
COVERAGE_FILE=workspace/tmp/q60-task28/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_calls.py tests/cli/workspace_migrations/test_q60_body_relational.py tests/cli/workspace_migrations/test_q60_body_pg_analysis_2.py tests/cli/workspace_migrations/test_q60_body_contract.py tests/cli/workspace_migrations/test_q60_body_provenance_i2.py tests/integration/investment/test_b0_q60_body_provenance_i2.py -q --override-ini addopts='' --cov=utils.q60_body_calls --cov=utils.q60_body_relational --cov=utils.q60_body_pg_analysis_2 --cov=utils.q60_runtime_obligations_v6 --cov-report=term-missing
python -m pyright
```

PG 测试只自建无网络、无端口发布、无宿主挂载的 PG16.14 容器，结束删除容器及匿名卷；不使用项目数据库。

### Q60 S3 静态 SQL 与独立过程状态

`test_q60_pl_sql_statement.py` 检查标量 INTO 目标映射、STRICT 行数、DML RETURNING 与可信前驱消费的拒绝边界；`test_q60_pl_status.py` 单独检查 FOUND、ROW_COUNT、普通 GET DIAGNOSTICS 和 NEXT/QUERY 的状态差异；`test_q60_pl_routine_sql.py` 复用 S1 门禁，核验原过程节点以及 250 项 S3 原文字节。原文样本依赖 `/tmp/q60_task19/revised-batches.json`，缺失时该样本回归明确 skip。

```bash
source .venv/bin/activate
pytest -q tests/cli/workspace_migrations/test_q60_pl_sql_statement.py tests/cli/workspace_migrations/test_q60_pl_status.py tests/cli/workspace_migrations/test_q60_pl_routine_sql.py
pytest -q tests/integration/investment/test_b0_q60_pl_sql.py
```

集成测试仅启动自身 `q60-task30-*` 的 `postgres:16.14-bookworm` 一次性容器，使用 `--network none`，无端口发布或宿主挂载，结束删除容器及匿名卷。合成函数证明运行期语义差异，不运行原业务 writer，不替代生产 PL 参数映射、权限/重写证据桥或完整安装验收。STRICT 不等于 `plpgsql.extra_errors='strict_multi_assignment'`，两项分别对拍；RETURN NEXT 和 RETURN QUERY 分别验证。

### Q60 S2 异常标量

`test_q60_pl_exception.py` 验证 SQLSTATE/类别码、有序 handler、OTHERS 排除项、
未匹配传播、异常栈、USING 与 STACKED 诊断边界，并逐项核对任务19的30份 S2 原文摘要。
两项 existing 使用相同拒绝强度，不计新增解锁。外部 `/tmp/q60_task19/revised-batches.json`
缺失时仅原文样本测试显式 skip。状态测试保留出错点类型环境；具体变量值由真实PG测试核对。

`test_b0_q60_pl_exception.py` 只运行自建 schema 中的合成函数，核对变量变为2后保留、
数据库行回滚为1、SQLSTATE/类别匹配、诊断与重抛，以及handler不匹配/拼错/非法上下文等反例。
夹具独占 `postgres:16.14-bookworm --network none`，无端口发布或宿主挂载，finally删除容器和匿名卷。
合成运行见证不是原函数逐节点绑定证据；S2 当前完整语义仍默认拒绝。

```sh
source .venv/bin/activate
pytest -q tests/cli/workspace_migrations/test_q60_pl_exception.py tests/integration/investment/test_b0_q60_pl_exception.py --cov=utils.q60_pl_exception --cov=utils.q60_pl_routine_exception --cov-report=term-missing
pyright utils/q60_pl_exception.py utils/q60_pl_routine_exception.py tests/cli/workspace_migrations/test_q60_pl_exception.py tests/integration/investment/test_b0_q60_pl_exception.py
```

### Q60 S4 固定行描述与有限数据流

`test_q60_pl_dataflow.py` 检查完整环境集合合流、零轮路径、回边不动点和有限域外拒绝；
`test_q60_pl_row.py` 检查整行/逐列赋值及返回形状、typed-null、删除列和可信影像边界；
`test_q60_pl_routine_row.py` 检查 S1/S3/S4 默认拒绝，并把40项原文字节与当前图选择器逐项核对。
工作量样本依赖 `/tmp/q60_task19/revised-batches.json`，缺失时只对相应外部样本测试显式 skip。

`test_b0_q60_pl_row.py` 对16项原离线失败安装原始前驱 DDL，经现有类型验后与运行内登记认证后，
验证真实字段、%TYPE、%ROWTYPE、显式复合类型、整行与返回形状，以及独立合成 PG 赋值/返回探针。
样本还依赖 `/tmp/q60_task16/failures.json` 和冻结 formal 图/原DDL；外部调查样本缺失时显式 skip。
测试图来源能力只证明接口，不冒充原生产图完整前驱闭包；原函数目录感知 AST、源到数据流映射及 PL 转换证明仍未闭合。
不执行原业务函数，不以描述或语法成功宣称40项完整语义通过。

```sh
source .venv/bin/activate
pytest -q tests/cli/workspace_migrations/test_q60_pl_dataflow.py tests/cli/workspace_migrations/test_q60_pl_row.py tests/cli/workspace_migrations/test_q60_pl_routine_row.py tests/integration/investment/test_b0_q60_pl_row.py --cov=utils.q60_pl_dataflow --cov=utils.q60_pl_row --cov=utils.q60_pl_routine_row --cov-report=term-missing
pyright utils/q60_pl_dataflow.py utils/q60_pl_row.py utils/q60_pl_routine_row.py tests/cli/workspace_migrations/test_q60_pl_dataflow.py tests/cli/workspace_migrations/test_q60_pl_row.py tests/cli/workspace_migrations/test_q60_pl_routine_row.py tests/integration/investment/test_b0_q60_pl_row.py
```

PG 夹具仅自建 `q60-task31-*` 的 `postgres:16.14-bookworm --network none` 容器，无端口发布或宿主挂载，
结束删除容器和匿名卷；每例回滚并检查原样本 schema 无残留。分派、pin 和默认拒绝保持。

### Q60 SQL 返回 ABI 的独立证据复核

`test_q60_body_returns.py` 检查未实现返回类别拒绝、三阶段关联和缺失返回转换；
`test_b0_q60_body_returns.py` 检查 PG16.14 目录中全部内置具体类型与伪类型的返回规则，
以及 unknown 时机、长度/精度、collation、域约束、数组元素、复合删除列、OUT 列序、
SETOF 基数和 PL `RETURN NEXT` 的正反例。
`q60_body_returns.verify_return_abi` 消费同次活跃分析器的完整结果，返回公共契约
`ReturnConversionEvidence`；纯结果对象不构成来源能力，不能从报告恢复安装权威。
未实现类别保持拒绝，目录穷举和合成运行不代表原正文或正式安装通过。

```sh
source .venv/bin/activate
pytest -q tests/cli/workspace_migrations/test_q60_body_returns.py tests/integration/investment/test_b0_q60_body_returns.py --override-ini addopts='' --cov=utils.q60_body_returns --cov-report=term-missing
pyright utils/q60_body_returns.py tests/cli/workspace_migrations/test_q60_body_returns.py tests/integration/investment/test_b0_q60_body_returns.py
```

实库夹具只自建 `q60-task32-*` 的 `postgres:16.14-bookworm --network none` 容器，
无端口发布或宿主挂载，仅经 `docker exec` 转发独占连接；finally 删除容器和匿名卷。
每例整根回滚并核 schema、准备语句无残留；合成函数的少量执行只验证返回协议与错误时机。
测试原始诊断、目录枚举、覆盖率和清理回执位于 `workspace/tmp/q60-task32/`。

### Q60 原文安装的目录双视图与精确差量

`tests/cli/workspace_migrations/test_q60_catalog.py` 验证目录身份、N/U/删除与 D 边增删、E 前置、
独立候选摘要、排他封存及错误来源拒绝。`tests/integration/investment/test_b0_q60_catalog.py`
顺序启动两个独占参考 PG16.14，再用第三个独占目标验证原行回滚、隐式对象、重载、视图、策略、
角色成员及默认 ACL、owner/ACL、扩展成员和纯依赖变异。实例经既有夹具按 owner 清理。

采集器覆盖全库十六组声明目录，Craw 保留原 OID 和字段，Clogical 仅按声明引用投影；
TOAST、数组、行类型和内部约束触发器按实际父链接标识，重复依赖按多重集保留。
旧对象原行及核心绑定仍需精确不变，U 仅接受逐对象、逐字段的固定转移。
未知表达式节点/字段、未解析地址、未支持的 Datum 和非空敏感对象类别均拒绝。
独占检查会刷新 PG 统计快照；部署方仍须排除不合作 DDL/DML，进程检查不替代部署窗口治理。

```sh
source .venv/bin/activate
COVERAGE_FILE=/tmp/q60-catalog-coverage coverage run --branch --source=dayu/investment/storage/q60_formal -m pytest tests/cli/workspace_migrations/test_q60_catalog.py tests/integration/investment/test_b0_q60_catalog.py -p no:cov -q
COVERAGE_FILE=/tmp/q60-catalog-coverage coverage report --include='*/q60_formal/catalog.py,*/q60_formal/identity.py'
pyright dayu/investment/storage/q60_formal/catalog.py dayu/investment/storage/q60_formal/identity.py utils/q60_catalog_diff.py tests/cli/workspace_migrations/test_q60_catalog.py tests/integration/investment/test_b0_q60_catalog.py
python -m utils.q60_catalog_diff before.json after.json --view logical
```

测试临时目录 `q60-catalog-seal0/` 保存固定摘要的 `candidate.json` 及四份参考完整双视图/OID 表。
候选带有完整期望投影、N/U/删除/D/E、环境、原来源摘要和两个独立集群身份；装载须传入带外固定摘要，
目标实例不能用自身目录生成其验收期望。离线诊断同像退出 0，有差量退出 1，不签发安装许可。
这里封存的是合成原安装样本，正式全量 Q60 候选仍须结合 S1 固定包及发布复核生成；
样本通过不代表完整 Q60 安装、动态 SQL 语义或正式发布验收通过。

### Q60 原文单根执行器（S3）

`tests/cli/workspace_migrations/test_q60_executor.py` 验证原文字节/SHA、UTF-8 长度、未决包拒绝、
事务控制与非事务 DDL 拒绝，以及取消和预算。
`tests/integration/investment/test_b0_q60_executor.py` 为每例创建独占 pinned PG16.14 并清理，
顺序创建两个独立参考实例生成小型期望，验证提交回执、同包零块重放、目录/回执漂移拒绝、
无回执已有对象拒绝、原生 SQLSTATE、Python/取消/最终验收失败整根恢复，以及 COMMIT 结果未知。
回执基础设施的 DDL 也纳入参考 N/D，不从目录比较中隐藏。

机制测试只替换前沿准入夹具，保留真实原迁移锁、同根身份与完整 S2 目录采集；
另用未替换准入的空库验证真实 M3/F0 前沿拒绝。它们不证明真实0010/I+M3组合安装成功，
不替代 S4 边界/保护数据/零写尝试证据或 S5 全量安装验收。执行器必须显式接收边界及保护检查器，
没有宽松默认值；辅助 CLI 只开放离线预检，不接入 init 分派。

```bash
source .venv/bin/activate
pytest -q tests/cli/workspace_migrations/test_q60_executor.py tests/integration/investment/test_b0_q60_executor.py
COVERAGE_FILE=workspace/tmp/q60-executor-coverage coverage run --branch --source=dayu/investment/storage/q60_formal -m pytest tests/cli/workspace_migrations/test_q60_executor.py tests/integration/investment/test_b0_q60_executor.py -p no:cov -q
COVERAGE_FILE=workspace/tmp/q60-executor-coverage coverage report --include='*/q60_formal/executor.py,*/q60_formal/receipt.py'
pyright dayu/investment/storage/q60_formal/executor.py dayu/investment/storage/q60_formal/receipt.py utils/q60_formal_cli.py tests/cli/workspace_migrations/test_q60_executor.py tests/integration/investment/test_b0_q60_executor.py
python -m utils.q60_formal_cli --help
```

### Q60 裁定边界证据（S4）

`tests/cli/workspace_migrations/test_q60_boundary.py` 离线复算六类118项固定来源、
缺证与错包/环境拒绝、扩展交付字段、guard DO紧邻及前像链、DCL全集覆盖。
`tests/integration/investment/test_b0_q60_boundary.py` 使用自有独占PG16.14并按所有权清理，
在合成目录执行两条原通配DCL，覆盖函数重载与聚合函数、后建函数漏revoke、
owner/ACL漂移、Python后验失败及整根恢复、过期迁移锁拒绝。

这些测试验证边界检查器，不证明六类条目在真实F0/0010/I/M3前沿已验收。
`Evidence` 只核对签发索引的完整性与包/环境绑定，原始取证内容仍须独立保存、核实。
离线审计不执行生成器或SQL；默认输出清单，`--write` 仅更新指定的S4证据表。
39依赖的25外部/11动态/3延期按原始逐ID保留，任务所写30外部的口径差异继续显式阻断。
两个安装许可字段保持false。

```bash
source .venv/bin/activate
pytest -q tests/cli/workspace_migrations/test_q60_boundary.py tests/integration/investment/test_b0_q60_boundary.py
COVERAGE_FILE=/tmp/q60-boundary-coverage coverage run --branch --source=dayu/investment/storage/q60_formal -m pytest tests/cli/workspace_migrations/test_q60_boundary.py tests/integration/investment/test_b0_q60_boundary.py -p no:cov -q
COVERAGE_FILE=/tmp/q60-boundary-coverage coverage report --include='*/q60_formal/boundary.py'
pyright dayu/investment/storage/q60_formal/boundary.py utils/q60_boundary_audit.py tests/cli/workspace_migrations/test_q60_boundary.py tests/integration/investment/test_b0_q60_boundary.py
python -m utils.q60_boundary_audit --write
```

### Q60 三项正式验收阻断取证（S5）

`tests/integration/investment/test_b0_q60_formal_acceptance.py` 消费未改写的 S1 包和 S4 审计，
每项使用自有 PG16.14 容器、随机 loopback 端口和无宿主挂载，完成后删除并记录回执。
发布级未决项存在时可执行子集为零，测试验证正式来源预检拒绝、目录零差量，
不能据此宣称安装、已提交实例精确重放或实质 DDL 后中段失败通过。
证据写入 `docs/plans/q60-original-bytes-install-20261126/s5-acceptance.md`，含完整快照的 gzip/base64。

```bash
source .venv/bin/activate
python -m utils.q60_formal_acceptance
python -m pytest -q -s tests/integration/investment/test_b0_q60_formal_acceptance.py
pyright utils/q60_formal_acceptance.py tests/integration/investment/test_b0_q60_formal_acceptance.py
```
