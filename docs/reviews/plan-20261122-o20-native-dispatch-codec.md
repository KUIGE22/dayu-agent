# O20 原生 Q30 DISPATCHED 编码前驱

待独立计划复核。实施基线 a2453cb72d1bd207b454a43f50b158d8593b79e0，tree 20a3445607e58846b9bc3aea83cc68a85722baa4。项目外置主源 docs/quant-agent-shadow-trading-design.md SHA-256 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a，L2415 附近固定分支及原 ordinal1 FRAME。R3 的 89c 属历史引用。沿用五件源物理封存 501a 与 controller-preflight.json ffbda167985fb7979da5c55bfd04c0782527686ed26e895182e00fbcc0eedb2c。原 D2 90 资产逐项和清单 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673 保持原字节。

已采纳有限 C9 记录 a7b6d669688e937b71cf48dfb577ec8cc8fa73bddf98488412533b3d0d2bafe9，有序语法 7a0fcb773457d25c877af7dad1cddf458a9d0d1809bc84114e445efe9d924b72。仓内基准 dayu/investment/storage/_q30_dispatch_codec.py，SHA 5712dc9e28c3bf149239bfac736189f457acb7260f3f270ef62d0946b550f19a，以 _COMMON、_RECORDS、_scalar_matches、encode_q30_dispatch_v1 为准。黄金 tests/fixtures/investment_agent/q30_dispatch_v1.bin 为 8399 字节，SHA 5748ce5df9f9be905216bf9c817aa4e2c7015b5204e4388fe58f13d40e96df81。QA 目录 o20-pg-owner-plan-native.zk7gika1/qa 的 o20-pg-owner-source-audit.md e8ac193b2bee566827304faa848ef7c0d895c3e879b6e7bf9ba419e9e5811575 和 o20-pg-consume-plan-blocking-source-notes-r1.md 5c686b5d14744343d7bc39d6fca8fa5213be575bfd348e81a04f475bdbc9e39e 包含 guard、档案和预算证据。

全消费候选 4cffdba43564fe0abd8828a0f9402c62444ffcbcbb8e0e0e50235e0bd392417d 审查未通过，字节保留。该审查 M1、M2 仍须后继全计划解决。本独立前驱依原 storage/ARC guards，不要求历史 proposed ct_q029_transition_evidence_exact。原 staged issuer L96–102 明确拒绝其存在。原 tr_q029_storage_v1、tr_q030_storage_v1 继续 ENABLE ALWAYS，原 ARC 守卫照常安装。纯编码只要求 Python 合同的正调用方预算，B1 认证身份、B2 证明 ABI、B3 实际消费政策/Host 唯一性均由真实 PG owner 工作单负责。

## 单片范围与 ABI

允许新增 docs/plans/shadow-execution-owner-20261114/staged-o20-consume-dispatch-codec.sql、tests/integration/investment/test_b0_staged_o20_consume_dispatch_codec.py，最小更新 tests/README.md，增补本单实施及独立审查记录。现有产品、原 SQL 资产、schema、依赖和旧测试保持。新 SQL 在独立测试通过原 profile 装入，归属与真实消费 installer 接线另行审查。该片无新迁移、服务路由或业务表权限变更。

    dayu_platform._encode_staged_q30_dispatch_v1(
        p_inv dayu_platform.agent_research_invocations,
        p_occurred_at pg_catalog.timestamptz,
        p_issued dayu_platform.agent_research_invocation_events,
        p_job dayu_platform.job_runs,
        p_attempt dayu_platform.job_attempts,
        p_historical_lease dayu_platform.job_leases,
        p_arc dayu_platform.agent_run_correlations,
        p_max_bytes pg_catalog.int8
    ) RETURNS pg_catalog.bytea

唯一新增 SQL 函数，LANGUAGE plpgsql、IMMUTABLE、SECURITY INVOKER、CALLED ON NULL INPUT、PARALLEL UNSAFE、非 LEAKPROOF。search_path=pg_catalog,pg_temp，row_security=on，TimeZone=UTC，限定项目类型与函数 schema。一次 DDL 事务中建函数、ALTER FUNCTION OWNER TO dayu_platform_function_owner，再按 exact 签名 REVOKE ALL FROM PUBLIC、dayu_platform_app、dayu_platform_audit、dayu_platform_system_executor。提交前在同一 DDL 事务核实际 ACL 仅此 NOLOGIN owner，提交后独立连接冷读复核。额外默认 ACL 或有效路径授予使测试失败，隔离装配不增加成员或授权绕过。

六个既有 relation composite 按值传入。函数仅访问固定字段，没有对表或目录的隐式行读取。三张 Job 表来自 0003_durable_jobs.py L180、260、332，ARC 来自 L573 并含已装原扩展，Q29/Q30 来自原 staged profile。测试前记录 actual attname / atttypid / atttypmod，明确不取未列字段。所有顶层参数必须非 SQL NULL，composite 与 typed NULL 作 IS NOT DISTINCT FROM 比较，避免将成员可空误当整行 NULL。Q29 外层大多数列同名取 p_inv，event_ordinal 固定 2，event_kind 固定 DISPATCHED，occurred_at 为 p_occurred_at，p_inv.start_dispatch_version 必须为 0 并如实输出。五个附录 record 对应 p_issued、p_job、p_attempt、p_historical_lease、p_arc。

Q030_FULL 的 event_ordinal 恰为 1。逐值保留历史 event_bytes、event_sha256、kind 和时间。嵌入原发行 FRAME 原始字节，不重建或使用当前事件替代。该编码只验固定数据形状，不核发行或状态授权、真实父链、原摘要一致性或 lease。原已采纳结构向量包含占位合成值。真实 owner 必须从锁内真实来源取原 FRAME，复核同源身份、摘要和时钟，再传入本函数。

## 字节与预算

- 完整原像为 ASCII DAYU_C9_INVOCATION_TRANSITION_EVENT_V1 + 单 NUL + 紧凑 UTF-8 JSON。无额外空白、BOM 或末尾 LF。外层字典依次 fields、schema_name、schema_version，后两值为 investment.invocation-transition-event、整数 1。固定 21 外层项之后加入 source 字段，sql_type 为 record:investment.invocation-transition-source:v1。每 field 字典依次 name、sql_type、value。source value 依次 records、tag，tag 固定 DISPATCH_CONSUMED_V1。每 record 字典依次 fields、record。数组严格依附录，不按名字另排序。返回完整 bytea，摘要由需要它的调用方计算。
- 直接复用现有 dayu_platform.knowledge_{text,bpchar,int4,int8,timestamp,bytea}_json_v1。staged-o20-no-send-close.sql L71–81 钉原六个签名、owner、prosrc SHA、IMMUTABLE 与原 SECURITY DEFINER，测试安装前逐一核对。数据库必须 UTF8。复用这六条叶子标量即可，不调用原 NO_SEND writer/捕获 helper，也不使用 jsonb::text 或全部 row 的文本/JSON 序列化。
- UUID 从 native uuid::text 获取 36 字符小写形式后交原 text 标量，零 UUID 可编码。INTEGER/BIGINT 保留 signed32/64 边界，用原标量产生 JSON number。boolean 原生 true/false，nullable SQL NULL 产生 JSON null。VARCHAR 线宽 ≤32 字符，BPCHAR 使用原 shared 标量并保留恰 64 字符含尾空格，不用 bpchar::text 替代规范输出或加 digest 十六进制限制。原生 typmod 可能比线宽宽时在编码前按字符核宽度并拒绝，不能通过先 cast 到更窄列悄悄截断。测试比对真实源 typmod。
- TEXT 不 trim、不规范化 Unicode、原样逃逸可表示控制字符，PG TEXT 本身排除 NUL。TIMESTAMPTZ 采用原整数 PG epoch 微秒十进制字符串，有限值与 ±infinity 两哨兵均保持 Python 已采纳形状，不加消费 owner 的 finite 限制，不用 float 计算微秒。BYTEA 以原 knowledge_bytea_json_v1 生成 RFC4648 标准 Base64、padding、无折行。若共享标量与已采用 Python 线格式有实际差异，保留原 primitives 和 Golden，先出 native 最小反例供复核，仅该函数内可审的标量适配是候选修正，不可放宽原格式。
- 参数 NULL、必要字段 NULL、错误 ordinal1 / start_dispatch_version、非正预算或超预算，一律用 SQLSTATE 22023 / STAGED_Q30_DISPATCH_INPUT_INVALID，无输入详情。原生 cast 拒绝和引擎表示/资源错误保留自身 SQLSTATE。函数输入只接受 native typed values，未另开 bytes/JSON decode 或 auth 接口。p_max_bytes 是正 int8 调用预算，含整个域和 JSON 的实际字节，等于预算通过。8399、8192、16384 都不作为业务或通用编码 cap。
- 两遍固定字段处理。首先收集已列动态字段的源字节长度。UTF-8 text/varchar 下界为原 octet_length，bpchar 用实际字符宽与物理内容字节保守下界，bytea 精确下界为 4×ceil(n/3)，计算用 numeric / 差值避免溢出。加固定标点、键名、前缀、必有引号、NULL 和固定值后，已能证明超过预算则在任何 expanding codec 前拒绝。第二遍逐个 scalar 取得实际 UTF-8 octet_length，累计精确片段长度，超过剩余立即停止，最终组装和再次核 bytea 长度。使用固定数量有序片段，一次拼接 JSON，避免在持续增长的整包上循环复制。单 text 逃逸最多每源字节 6 倍，超界 payload 在源长度可证明超限时从未转 JSON 或 Base64。调用前 PostgreSQL 已具有原 native datum，其传输由上游负责。该片不声称转义标量的临时内存精确等于剩余预算。

## 原生工序与验收

- 复用 tests/integration/investment/test_b0_shadow_execution_v6_boundary.py 的 shadow_v6_candidate_pg 及 test_b0_staged_o20_issue_send_authority.py 的 _install_predecessors、_install_issuer。前驱是既有同装函数和原 guards，测试不调用 _seed_case/issuer/consumer 写业务行。实际 profile PG16.14，conftest 固定已在本机镜像 postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8，隔离合成临时库，不 pull，不改系统、网络/TLS、角色系统配置。SQL 安装用实际 DDL 事务。调用走 READ ONLY 事务，前后 O20 对应表计数、原触发器目录和函数体、原 ACL 精确对照。
- 从既有 8399 字节 golden 的字段依序构造匿名 typed composite，做时间、UUID、bytea 等物理类型转换，expected 保留原 literal。真实 PG 完整返回与冻结 bin 及原 Python encode 三方逐字节相等；SHA、现有 decode 和 re-encode 冷核。同一 profile 用原 test_o20_issue_frame_bytes_and_native_acl 所用 C1 H4 固定 FRAME literal 与 _frame_as_owner 原私有 provider_send_authority_encoder_v1 原生结果逐字节相等，把这段 literal 作为嵌套 event_bytes 传给新函数，解码原样取回、哈希核对。该用法无需真实发行，证据仅证明原格式与嵌套保真。独立 golden 预期不调用待测 SQL，也不复用新 builder。
- 形状矩阵含所有 nullable、错误 required NULL、顶层 NULL、ordinal0/2、非零 start_dispatch_version、预算 NULL/0/负。原生值正向覆盖 signed32/64 两端、零 UUID、两 boolean、组合字符、Unicode 非 BMP、引号/反斜线、所有 PostgreSQL 可表示 ASCII controls、BPCHAR 尾空及 Unicode、VARCHAR 界内、Base64 padding 与 >57 bytes 无折行。任何实际 typmod 能表达超 ABI 的值放负向；原生宽度在输参阶段处理的值不冒充函数已拒绝。UUID/NUL/数值溢出由 PostgreSQL 原生类型拒绝；Python 原 decoder 测试继续覆盖非 canonical JSON/Base64、域、缺失/错误顺序/重复。
- PG epoch 为 0/±1 μs、有限远日期正负、双 Infinity、同 instant 不同时区。至少全黄金与逃逸/Base64 大输入各验 N−1/N/N+1 的完整 raw 预算边界，N−1 遇逃逸放大触发第二遍，小 cap 大合成 job payload 验第一遍拒绝，核源码与 native 固定诊断，不归因给引擎偶然错误。始终保留原 Python 对这些实际 wire 值的比较，没有静默缩小其 native representable 值域。
- pg_proc 冷核实际签名、返回、proowner、provolatile、prosecdef、proisstrict、proparallel、proleakproof、proconfig、proacl、prosrc SHA，保留前驱目录证据。用原已支持 _probe_login 模式在独立测试中核 app、audit、system、无关 login 无 EXECUTE。切换为 NOLOGIN owner 的测试管理员只验证私有纯函数，不算新租户权限。产物记录原 guards unchanged，目录业务变化仅新增本函数；不关任何触发器，不安装历史 deferred 或给予新增 role grants。
- 实施验收命令为 /Users/wsk/workspace/dayu-agent/.venv/bin/python -m pytest -q tests/investment/test_q30_dispatch_codec.py tests/investment/test_o20_consumed_send_intent_binding.py 及 /Users/wsk/workspace/dayu-agent/.venv/bin/python -m pytest -q -m integration tests/integration/investment/test_b0_staged_o20_consume_dispatch_codec.py --junitxml=<隔离QA根>/o20-native-dispatch-codec.xml。记录真实收集、退出码、PG server_version_num=160014、digest、source 模块/SQL 原位 SHA、raw/hash、拒绝和 ACL；native skip 不通过。用 repo Ruff 和 pyright 核新测试，明确 --pythonpath /Users/wsk/workspace/dayu-agent/.venv/bin/python。此片无新生产 Python，≥80% Python 生产覆盖不套到 SQL，列 SQL 功能/分支与原生验收映射。重新核五件原封存和 90 资产，漂移提交控制者并停止。
- 单片实施只在计划独立通过并由控制者放行后开始；封存候选和原生证据后做独立代码审查，H/M/L 0/0/0 才接受组件。当前计划期没有运行测试、PostgreSQL、网络操作或任何产品/SQL 修改。

## 全闭环接续

后继真实 owner 必须冻结 B1/B2 和 B3，按 Job→attempt→lease→ARC→Q29 锁束运行，真实 live lease 和有限时间后再消费，保留 Q29 原 guard 独立第二 clock。ARC、Q29、Q30 ordinal2 与 Host 绑定为同一原子四写，绑定用原六键 MATCH FULL 外键。未知提交恢复读保留身份、不重新获得执行 permit。同 workspace 的真实 Host A2 SQLite COMMIT 与受控合成首 C1 之后，由原 O01/Q31、Q32 锁内组合核验两条原事件及 Host/C1。现入口未调用已有 ordinal1 helper，不能借既有 importer 声称真实跨库证明。本片保持 P0 NOT_ACTIVATED、原账本及 O44→Q15 CAS 顺序。正式消费、恢复、首 C1、成本、同 C13 P09/V9 和实际人工闭环仍按原目标独立实证。

## 附录｜固定字段

顺序和 SQL type 直接取已采用 Python _COMMON/_RECORDS。问号标出唯一 nullable 字段。

- COMMON (21) | tenant_id:uuid, invocation_id:uuid, invocation_version:bigint, intent_sha256:char(64), event_ordinal:bigint, event_kind:varchar(32), occurred_at:timestamptz, job_run_id:uuid, correlation_id:uuid, reserved_host_run_id:text, original_invocation_attempt_id:uuid, original_invocation_attempt_fence:bigint, original_invocation_attempt_token_sha256:char(64), send_authority_id:uuid, send_authority_fence:bigint, send_authority_issued_at:timestamptz, send_authority_expires_at:timestamptz, send_authority_request_fingerprint:char(64), send_authority_fingerprint:char(64), authority_sink_key_sha256:char(64), start_dispatch_version:bigint.

- Q030_FULL (9) | tenant_id:uuid, invocation_id:uuid, invocation_version:bigint, intent_sha256:char(64), event_ordinal:bigint, event_kind:varchar(32), event_bytes:bytea, event_sha256:char(64), occurred_at:timestamptz.

- JOB_RUN_FULL_CAPTURE (19) | id:uuid, tenant_id:uuid, definition_id:uuid, idempotency_key:text, request_fingerprint:char(64), payload_bytes:bytea, payload_sha256:char(64), state:text, available_at:timestamptz, deadline_at:timestamptz, current_attempt_number:integer, next_event_sequence:bigint, cancel_requested_at:timestamptz?, cancel_reason:text?, completed_at:timestamptz?, safe_failure_code:text?, created_at:timestamptz, updated_at:timestamptz, version:integer.

- JOB_ATTEMPT_FULL_CAPTURE (16) | id:uuid, tenant_id:uuid, job_run_id:uuid, attempt_number:integer, worker_id:text, state:text, fence:bigint, lease_token_sha256:char(64), claimed_at:timestamptz, lease_expires_at:timestamptz, last_heartbeat_at:timestamptz?, finished_at:timestamptz?, safe_failure_code:text?, created_at:timestamptz, updated_at:timestamptz, version:integer.

- JOB_LEASE_FULL_CAPTURE (13) | id:uuid, tenant_id:uuid, job_run_id:uuid, attempt_id:uuid, fence:bigint, token_sha256:char(64), acquired_at:timestamptz, expires_at:timestamptz, released_at:timestamptz?, release_reason:text?, created_at:timestamptz, updated_at:timestamptz, version:integer.

- CORRELATION_CAPTURE (26) | id:uuid, tenant_id:uuid, job_run_id:uuid, attempt_id:uuid, idempotency_key:text, reserved_host_run_id:text, state:text, observed_at:timestamptz?, created_at:timestamptz, updated_at:timestamptz, version:integer, original_invocation_attempt_id:uuid, original_invocation_attempt_fence:bigint, original_invocation_attempt_token_sha256:char(64), send_authority_id:uuid?, send_authority_fence:bigint?, send_authority_issued_at:timestamptz?, send_authority_expires_at:timestamptz?, send_authority_request_fingerprint:char(64)?, send_authority_state:text, send_authority_fingerprint:char(64)?, sink_key_sha256:char(64)?, start_dispatch_version:bigint, invocation_authority_slot_active:boolean, invocation_authority_slot_fingerprint:char(64)?, last_observation_sha256:char(64)?.
