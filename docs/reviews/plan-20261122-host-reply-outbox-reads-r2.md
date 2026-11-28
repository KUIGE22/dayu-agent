# Host Store V3 出站回复观察读取 · R1

## 范围与冻结

工作树 codex/o16-host-reply-outbox-reads-20261122，HEAD c949e619e8ec7e86006048a97b6d8ae58edbf92f，tree c64e036415fb03980831000489611b02477cfb75。主设计 SHA-256 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a，物理五件封存 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13，新的基线/九个源码/原90资产现验 c12ee99987a5a690809699d8e373b9252446b5ae120e88c7f3fe8e3093d396d9。只用隔离合成数据。续验收据 SHA-256 a6cb1fae6d7c6249c8ef79993a7bae22b0a7857c66363a7c6dcc85ea2e338ff7。R1 对初版 294aca532d79b3bb4198a31ca44d7d57a6009226054abba4ad1b0f76048cd5c6 和独审 b153c348a04cbbb69f1052d4a144416cc2e89e279a18ffad0f75f943eb055b21 作两项修订。

交付 REPLY_OUTBOX_READ_V1、REPLY_OUTBOX_LIST_V1 的两套精确 typed codec、真实固定 SQL、同 S1 物理读作用域的两个可运行组件入口。通过本计划独审、原生组件与编译目录核对后，原 compiled 9→11 只表示实际组件代码可用，余33项按原44顺序仍报告。正式普通授权、dispatcher、S/H/M、实际安装激活仍后续，各自验收。原15个正常读取目标、CLEAR/ESCROW 尚缺四个组件，以及受控 provider→PG、研究成本、P09 和人工结算的业务目标保留。

- 原数据来源为 dayu/host/host_store_schema.py:162–175 的13列。旧 SQLiteReplyOutboxStore :681–766 的两个 GET 分别取实际 delivery_id 和唯一 delivery_key；LIST 按 optional session/scene/state，原 updated_at DESC、created_at DESC。dayu/host/host_store_legacy_preflight.py:39–51、208–258、424–451 提供 UTF-8、错误、计数和 state/lease/时间约束。旧入参与 submit :76–125 的已 trim 值、生产 claim 及终态 ACK/NACK 原真实凭据与行为全部保留。
- 只允许改 dayu/host/host_store_v3_operation_contracts.py（84b307e0fc03c42595a3a3cc1dd7e5a5181e2a2f9760e402a308e1c23a4441f5）、dayu/packaging/host_store_v3/runtime_broker_handlers.py（8edf4e8ef4cbda303f4a1ec05514740255aa0fc91747644b26430f59213e0902）、新 tests/application/test_host_store_v3_reply_outbox_reads.py、现 test_host_store_v3_operation_registry_reads.py 的成员核对和 tests/README.md／dayu/host/README.md 必要准确段落。新文件仅本操作测试。原 schema/fence/DDL/SQL90/O44→Q15CAS、S1 physical owner 及 worker/proxy（f059f4e2、b19ba3e5）、quiescence72ece94c、archive d82b2a67、F0/admin/NO_IO/SEND、P0 stub、Host/Service/Web 和依赖锁保持。

## 实施顺序与每片交接

按 S1 → S2 → S3 推进。总控在本计划独立复审通过后发 S1 GO。每片实施者只修改表中路径，提交该片验证日志、基线/候选 SHA 和产物索引；独立评审者交该片评审，总控在 H/M/L 0/0/0、验证通过后接收确切源码并提交、签发下一片 GO。没有已接受前片提交，不启动下一片。若实际 source 五件的完整物理元数据或内容、原90资产、当前批准基线或冻结补丁漂移，停在该片并记录观察事实。

| 切片、前置 | 精确允许写路径及验收 | 交接产物 |
| --- | --- | --- |
| S1 wire。R1 计划复审通过，基线 clean c949 | dayu/host/host_store_v3_operation_contracts.py 仅新增 Outbox 的 §1 类型、常量、编码/解码，不加入目录成员。新增 tests/application/test_host_store_v3_reply_outbox_reads.py，仅 test_wire_*、自含 fixture 与独立标准库 oracle。验所有六个字面量、ID 保真、类型/规范/计数/根拒绝、2048 B 请求语法与限长、4096/4097 和整包 64 MiB−1/等于/+1。跑下列 S1 命令验证旧目录保持 9。 | S1 冻结源码与 literal/oracle/target 结果，独立评审，S1 accepted commit。无新执行入口。 |
| S2 实体读取。S1 accepted commit | dayu/packaging/host_store_v3/runtime_broker_handlers.py 仅 §2 的两种固定组件入口、闭合请求选择和已登记游标读取体。原 S1 wire 文件不改。共享测试文件仅增加 test_native_* 和相应合成 fixture。跑下列 S2 命令，再按 §3.1–3.2 执行全部 native matrix，实际三种编码、两个工作区、LIST→READ 原值、lease 与零 DML、旧 CAS、原物理故障/错误优先均在本片完成。目录仍为 9。 | S2 冻结源码、原生有效/拒绝结果、zero-DML 与当前状态读回记录，独立评审，S2 accepted commit。未通过本片，禁止进入目录及安装验收。 |
| S3 编译目录及安装。S2 accepted commit | dayu/host/host_store_v3_operation_contracts.py 只增加两个目录成员及修正紧邻的过期 docstring。共享测试文件仅增加 test_registration_* 和安装探针，更新 tests/application/test_host_store_v3_operation_registry_reads.py；tests/README.md 和 dayu/host/README.md 仅必要事实。先在此隔离候选将成员实际置为 11，再冻全部源码/覆盖补丁与逐文件 SHA，再运行下列 S3 和 §3.3 最终集成、独立双 wheel 与 D10。安装后不另改注册源码；如需改动，重新冻结及重验两安装根。 | 11 候选的登记／原生／安装／D10 同档证据，独立评审，S3 accepted commit。仅此时报告 11 个编译组件。独立安装取证固定最终候选，禁止复用曾按 9 构建的结果。 |

各片在本工作树的最小命令如下。S1 跑本文件与原 registry 测试，S2 跑本文件与原 receipt history、Outbox 和 Host/Web 等回归，S3 跑固定安装候选的全部新旧读取及架构回归。

    PY=/Users/wsk/workspace/dayu-agent/.venv/bin/python
    TEST=tests/application/test_host_store_v3_reply_outbox_reads.py
    APP=tests/application
    VENV=/Users/wsk/workspace/dayu-agent/.venv/bin
    CONTRACT=dayu/host/host_store_v3_operation_contracts.py
    HANDLER=dayu/packaging/host_store_v3/runtime_broker_handlers.py

    # S1
    "$PY" -m pytest "$TEST" -k test_wire
    "$PY" -m pytest "$APP/test_host_store_v3_operation_registry_reads.py"
    "$VENV/ruff" check "$CONTRACT" "$TEST"
    "$VENV/pyright" --pythonpath "$PY" "$CONTRACT" "$TEST"

    # S2
    "$PY" -m pytest "$TEST" -k "test_wire or test_native"
    "$PY" -m pytest "$APP"/test_host_store_v3_{receipt_history_owner,operation_registry_reads}.py "$APP"/test_{reply_outbox_store,host_reply_outbox,reply_delivery_service,reply_outbox_web_integration}.py
    "$VENV/ruff" check "$HANDLER" "$TEST"
    "$VENV/pyright" --pythonpath "$PY" "$HANDLER" "$TEST"

    # S3
    "$PY" -m pytest "$TEST" "$APP"/test_host_store_v3_{operation_registry_reads,observation_reads,run_observation,receipt_history_owner,static_activation_registry}.py "$APP"/test_{reply_outbox_store,host_reply_outbox,reply_delivery_service,reply_outbox_web_integration}.py tests/{engine,investment}/test_architecture_boundaries.py
    "$VENV/ruff" check "$CONTRACT" "$HANDLER" "$TEST" "$APP/test_host_store_v3_operation_registry_reads.py"
    "$VENV/pyright" --pythonpath "$PY" "$CONTRACT" "$HANDLER" "$TEST" "$APP/test_host_store_v3_operation_registry_reads.py"

各片均执行 git diff --check，检查实际修改清单和源身份，保存命令退出码和实际结果。S3 从同一冻结候选的 Git 基线与批准覆盖清单准备两份实际独立源码副本，两份均使用总控冻结的同一个 SOURCE_DATE_EPOCH 和本节精确 PY。每份先在该源码副本根执行下列构建命令，再将本轮实际产出的 wheel 安装到各自独立目录。WHEEL_ROOT、INSTALLED_ROOT、ACTUAL_WHEEL 均为本轮对应的绝对路径，ACTUAL_WHEEL 来自该轮真实构建产物，FROZEN_SOURCE_DATE_EPOCH 取总控冻结值。

    SOURCE_DATE_EPOCH="$FROZEN_SOURCE_DATE_EPOCH" "$PY" -I -B -c 'from setuptools.build_meta import build_wheel; import sys; build_wheel(sys.argv[1])' "$WHEEL_ROOT"
    "$PY" -I -B -m pip install --no-index --no-deps --no-compile --disable-pip-version-check --target "$INSTALLED_ROOT" "$ACTUAL_WHEEL"

以 fresh 进程实际导入并读回实体结果。实际 frozen base/candidate 用原测量器和独立公式对比十叶与 D10，具体原生矩阵按 §3。正式安装组件证据不代替实际运行准入。

## 1. 精确只读 wire

CBOR definite、最短编码、严格整数键序、uint1；请求最多2048 B，未知字段/重复/错序/额外尾 bytes/错 discriminator 或 bool 冒充整数拒绝。冻结 HostStoreReplyOutboxReadByIdRequestV1、HostStoreReplyOutboxReadByKeyRequestV1、两者 closed union HostStoreReplyOutboxReadRequestV1、HostStoreReplyOutboxListRequestV1。添加 encode/decode_host_store_reply_outbox_read_request_v1／list_request_v1 和 read_response_v1／list_response_v1 四对。

| 请求 | 规范 map |
| --- | --- |
| READ by id | {0:1,1:"EXACT_DELIVERY_ID",2:delivery_id} |
| READ by key | {0:1,1:"EXACT_DELIVERY_KEY",2:delivery_key} |
| LIST | {0:1,1:"FILTERED_REPLY_OUTBOX",2:session_id 或 null,3:scene_name 或 null,4:state 或 null} |

READ-ID 的 delivery_id 与响应主键同域，要求原 UTF-8 1..256 B、非空、无 NUL。按原值编码、解码和绑定 SQL；允许首尾空白及非空的纯空白 ID。禁止 trim、规范化或转换，精确区分 id 和前后各一个 ASCII 空格的 id。READ-KEY 的 delivery_key 与 LIST 的 session_id、scene_name 仍需 UTF-8 1..256 B、无 NUL、已 trim 且原值不转换。state 取精确 ReplyOutboxState 五字符串。各 variant 无回退，List filter 缺席用明确 null。响应 HostStoreReplyOutboxReadResponseV1 或 HostStoreReplyOutboxListResponseV1 采用 {0:1,1:count,2:[ReplyOutboxReadRowV1],3:rows_root_sha256 bstr32,4:observed_writer_epoch uint[0,i64max],5:observed_writer_root_sha256 bstr32}。READ count0/1，LIST count0..4096，完整包≤67,108,864 B。row root 为 SHA256(ASCII DAYU_HOST_STORE_REPLY_OUTBOX_PUBLIC_ROWS_V1 || NUL || u64be(count) || u64be(array_byte_length) || key2 完整 canonical array 含头)。epoch/head 从同一次 S1 真实 W19，epoch0 用零 head。观察本地状态，无归档或权限承诺。

| 行 map 键 | 严格原生映射 |
| --- | --- |
| 0 delivery_id、1 delivery_key、2 session_id、3 scene_name、4 source_run_id | 原 TEXT，UTF-8 1..256 B、无 NUL。保留原合法 delivery_id，其他四项沿历史已 trim 的原约束。 |
| 5 reply_content | 原 TEXT 非空、已 trim、UTF-8≤16,777,216 B。 |
| 6 state、7 delivery_attempt_count、8 last_error_message | state 恰 pending_delivery/delivery_in_progress/delivered/failed_retryable/failed_terminal。原 INTEGER 0..i64max，只 pending_delivery 计数0。只且必在 failed_retryable/failed_terminal 有非空白 TEXT 错误，≤65536 UTF-8 B，保留原值。其余为 NULL。 |
| 9 created_at、10 updated_at | 原 ASCII 有区 ISO-8601 TEXT≤32 B、两者按真实时间 updated≥created，字面 offset 和格式保留，排序按旧 TEXT。 |
| 11 metadata | 原 metadata_json strict TEXT≤16,777,216 UTF-8 B，由现有 _read_delivery_metadata 和原 DeliveryContextV1 负责编解码。 |
| 原第13列 lease_id 隐藏 | SQL 只投影 typeof(lease_id)，不得选择、CAST、hash、日志或比较原 lease 内容。delivery_in_progress/delivered/failed_terminal 必须 text，pending_delivery/failed_retryable 必须 null，其余类拒。只检查存在／类型，不声称验证凭据值。 |

原 DeliveryContextV1 keys0..7 依次 delivery_channel、delivery_target、delivery_thread_id、delivery_group_id、interactive_key、chat_key、wechat_runtime_identity、filtered。前七键确切已 trim 词或缺失，filtered 精确 bool 或缺失。复用原单层、原 JSON pairs、重复/越权/类型/显式 null 拒绝规则，缺失在 wire 是 null，保留 filtered=false。根只承诺安全12字段。换不同的同类型 lease 不改公开行/根；合法独立业务字段原样保留。

decoder 严格核原容器、真实计数、唯一主键、两级 ASCII 时间字面降序和原顺序 array 根。它无法从该 wire 推断 SQLite 第三级 tie 的数据库编码，不验证或重排 tie。第三排序键只由同次原生查询证明。独立 SQLite 3.50.4 同时间 A/Ā/U+E000/U+10000 在 UTF8、UTF16le、UTF16be 实际三种顺序不同，证据 13f6e2ad668ffc9d8206476ba661a0de6d1edf03a59319cfe81a81de9a759569。不使用假 UTF-8 tie decoder，也不加编码字段。

以下由 stdlib 独立确定性编码、u64be 和 hashlib 推出，保存为固定测试字面量，不以生产 encoder 产物作预期。ONE 行按 delivery_1/K1/s1/scene/run1、答复、pending/0/null、时间各 2026-11-22T00:00:00Z、context web/channel-1/其余 null/filtered=false、epoch1 与 0x22×32 head。

    READ_ID = a30001017145584143545f44454c49564552595f4944026a64656c69766572795f31
    READ_RAW_ID = a30001017145584143545f44454c49564552595f4944026420696420
    READ_KEY = a30001017245584143545f44454c49564552595f4b455902624b31
    LIST = a50001017546494c54455245445f5245504c595f4f5554424f580262733103657363656e65047070656e64696e675f64656c6976657279
    EMPTY = a600010100028003582013bdf8b165eb3cafc162fecf2d51c9cbbf421813129fce4a7de208b5be6a833804000558200000000000000000000000000000000000000000000000000000000000000000
    ONE = a6000101010281ac006a64656c69766572795f3101624b310262733103657363656e65046472756e310566e7ad94e5a48d067070656e64696e675f64656c6976657279070008f60974323032362d31312d32325430303a30303a30305a0a74323032362d31312d32325430303a30303a30305a0ba8006377656201696368616e6e656c2d3102f603f604f605f606f607f40358203332215cba6db1579691334535cb903c5ab17bb6fd79901f8078ac71eb62a0c404010558202222222222222222222222222222222222222222222222222222222222222222

## 2. 正常组件入口和同一 S1 读取

新增私有 typed SQL body _read_reply_outbox_v1(held: _HeldHostStoreReceiptHistorySnapshotV1, request: HostStoreReplyOutboxReadRequestV1) -> bytes 与 _list_reply_outbox_v1(held, request: HostStoreReplyOutboxListRequestV1) -> bytes。同模块组件入口 _observe_host_store_reply_outbox_read_v1、_observe_host_store_reply_outbox_list_v1，各真参数 (workspace_root: str, request_bytes: bytes, *, deadline_monotonic_ns: int) -> bytes。源码固定选择 decoder/body，可抽私有 _observe_reply_outbox_snapshot_v1 接已验 closed request union，禁止 caller 路径进 wire、caller SQL/callback/鉴定字段。先 parse INVALID_REQUEST，后进原 _hold_host_store_receipt_history_snapshot_v1 真 SH、child FD、scope/query_only/W19，查原持有 WAL/SHM，再按原清理锁/FD。无需 full history 或 archive segment。必须完成原 scope 退出以后，组件才可发布 bytes。

现有 S1 :7518 会把逃出持有体的 HostStoreOperationReadError 映射物理 Integrity。组件只在 with 内捕获该域错误的固定 .code，丢弃其 traceback 和部分结果。仅原 S1 正常退出后才抛回该精确域错误，否则原物理 BUSY/IO/cleanup/poison/deadline 优先；都不在 finally 构造成功。实体数据／schema／错误响应根漂移为 SCHEMA_DRIFT，行数或完整 bytes 超限为 INTERNAL_INTEGRITY。原生 SQLite 异常沿原 S1 分类。该接线只消费已经接受的 S1，无改造其捕获语义、工作器或 cursor 工厂。

- 所有 SQL 经 _history_cursor_v1。在该 scope 用登记 cursor 读 PRAGMA main.encoding 与原 _ENCODING_NAMES。复用 _observed_text_selection、_read_physical_texts、_observed_count、_selected_one 等原有窄数据原语，不把 raw connection 交给会自行开 cursor 的旧 helper。每个 TEXT 用原 typeof／native bytes 长度／界内才 CAST(BLOB)；原 UTF8 cap、UTF16 native cap 两倍，最终严格 decode 及 UTF8 cap。CASE 只限制物化，不能把已符合实际 filter 的坏行藏掉。错误日期、上下文、非预期 INTEGER 均拒。
- READ 限已验证固定 column clause，exact BINARY equality 和绑定参数，LIMIT 2。ID 直接绑定原值，KEY 独立固定谓词。区分0/1/异常重复，实际结果的所选 key 必须等于原 request。旧 get_reply_outbox/get_reply 继续走原 normalize 入口。LIST 原三 filter AND，原固定语句 COUNT(*) FROM (SELECT 1 ... LIMIT 4097) 先做 count；再经窄排序游标按 updated_at COLLATE BINARY DESC、created_at COLLATE BINARY DESC、delivery_id COLLATE BINARY ASC 逐行取 key。对排序项先用固定 CASE 限制原生 TEXT 类型/byte cap，保证 sorter 只接有界键和时间。CASE 的合法分支保持原生 TEXT/BINARY；非法选中行单独投影 witness，命中后整次拒绝，不用 WHERE 掩盖它。不把 reply 或 context 放入排序。登记 row cursor 以原 BINARY PK 和同原 filter 回读唯一物理实体，按原 SQL 顺序交付。原 _HistoryIterationV1 持有/关闭 scanner 和 cursor，不全量 materialize DTO。逐行编码，预留完整 footer，单主 buffer、对 array view 散列，超界无部分结果。
- S1 wire 和 S2 固定 typed entrypoint 分别验收后，S3 才在隔离候选向 _COMPILED_READ_IDS 增加这两个成员，原 ordered missing 全量按表复核。先冻结包含登记改动的确切 S3 源码，再用该源码取得两根安装和独立验收证据。S3 验收后才报告 11 个已编译组件。missing_host_store_v3_operation_ids_v1 的 stale “37项” docstring 改不带固定数字。源 required44 不变。测试正式调用必须沿新固定组件入口，纯字面量/短直接 SQL 无法计为已编译 handler。

## 3. 真原生验收、安装与后续正常准入

1. S2 合成原生 SQLite/WAL keeper/真实 SH/独立 pinned inspector 跑两组件。两套不同实际 workspace 用相同 id/key 但不同 payload，实证只访问实际域；表无 tenant_id，不用 session/scene 模拟租户，真正共享 workspace 的逐租户能力仍由外层另证。覆盖 exact ID/key 同文本分别命中、未命中、所有 filters、五状态含收尾、三种 SQLite encoding 的两级时间与第三级 tie。实际合成行分别写入主键 id、前后各有一个 ASCII 空格的 id、一个 ASCII 空格，三条各自有唯一 delivery_key 和不同正文。原规范允许三条，LIST 返回其原始主键，逐个用原值构造 READ 得到对应正文；scope 健康退出后再核对。旧读仍验证原 trim 行为。原 run_observation native scope 与 history_owner fixtures 可复用，坏 SQL 行不借原旧接口规格降低检查。
2. S2 查原 LE/BE/UTF-8 坏物理、状态/error/count/lease witness、时间和 metadata、已选坏行和 0/1 多行、完整 wire 乱序/重复/错根/最短整数、真实 scope 文件替换或缺 sidecar、真实 BUSY、S1 退出迟到故障。请求非法断言零 sqlite connect。捕获域错误后再注入实际最终 S1 deadline/cleanup 故障，核原物理错误优先且无结果。独立合成另一连接更改一整套 W19/row 做 snapshot 交错，验证同一 epoch/head/安全根。原读 authorizer/trace 与异连接冷读核真实零 DML/DDL，实体、W19、receipt 及真实 main/WAL/SHM inode 不变（原合法 volatile SHM 不当成 DML），无新档案或创建。合成高区分度 lease sentinel 取自实际存储行，binder/SQL 投影/返回/根/日志均无直接 raw lease，两个不同同类型 lease 保持观察同值。原 Host/Service/Web 及实际旧 claim/ACK/NACK/stale lease CAS 回归继续通过。
3. S1 以独立字面量与 stdlib oracle 验 wire count 4096/4097 和整包 64MiB−1/等于/+1 含 footer。S2 用真实两入口验证自然计数、单行超过 native cap/编码后 UTF-8 cap、真实整包三界及两条大值同序预算，均无部分响应。S3 运行新增 target，test_host_store_v3_{operation_registry_reads,observation_reads,run_observation,receipt_history_owner,static_activation_registry}，test_reply_outbox_store、test_host_reply_outbox、test_reply_delivery_service、test_reply_outbox_web_integration 和实际架构 guard。显式 /Users/wsk/workspace/dayu-agent/.venv/bin/python 的 Pyright/Ruff、git diff --check；新/变更代码 coverage≥80%，全大模块实数分列。S2 保留至少一个计数可接受但完整封包超限的真实本地源拒绝，S3 沿冻结的实际候选重跑既有合成正反件。Darwin 与 Linux 有实际物理读取／原 native txt/cache 测试。在两个独立根从实际候选 build/install，验证两份 wheel 字节一致及每份安装模块匹配，两根 fresh 进程各用真实组件 READ/LIST/无 lease/错请求，核 actual D10 仅 leaf3+5 变，writer scope 原 worker/proxy/其它八叶及 source5/90 原证据。结果是实际组件/已装静态重量，非部署签发。

### 提议的 per-operation 普通边界

原 L1211 只列这两个 ID 并要求 exact schema/body、tables/fence、role/unit/build/purpose/cap/replay/errors。旧真实来源是 ReplyDeliveryService :103–126 → Host :1895–1935 → store；旧 Web :115–141 返回原 lease，旧 delivery_key 还用于 submit 冲突 :667–669。复用同一既有 Host runtime 职责，无新 observer unit，无现成正常 V3 peer 事实。原 P0 仍 NOT_ACTIVATED，F0 Linux native BOOT/START、direct-child 和已有模板都不证明该普通 peer。

| 描述项 | READ | LIST |
| --- | --- | --- |
| 唯一角色 | HOST_RUNTIME；真实原 Host unit/build 安装读回闭合后据实钉唯一 pair | 同一实际 Host unit/build |
| 拟议 purpose / capability | REPLY_OUTBOX_OBSERVE_ONE / REPLY_OUTBOX_READ | REPLY_OUTBOX_OBSERVE_LIST / REPLY_OUTBOX_LIST。独立 grant，不继承 READ。 |
| 作用域/fence/表 | 当期 authenticated Host 连接所绑定单一实际 workspace、SHARED，只读 main.reply_outbox ＋同 S1 的 W19/catalog，写集空 | 同上，合法 query filters 只缩小数据，不授权 |
| replay/persist | CURRENT_AUTHENTICATED_CONNECTION_FRESH_READ_V1。同 live broker boot/endpoint/connection 上的新请求序位及本操作资格重新观测；旧序位或跨连接 reuse 为 IDENTITY_CONFLICT。无 durable semantic key、原请求/结果保存均0字节、无缓存成功或 A0 | 同上 |
| 运行状态/错误 | 真实外层普通 ACTIVE 后读本地 typed W19 OPEN 或 ROTATING，无归档依赖/恢复权限；真正锁/超期为 BUSY。闭集合 INVALID_REQUEST、UNAUTHORIZED_PEER、UNKNOWN_OPERATION、SCHEMA_DRIFT、IDENTITY_CONFLICT、BUSY、INTERNAL_INTEGRITY | 同上，没有 COMMIT_UNKNOWN |

上表新权限字面值及 ROTATING 是窄提案待总控/独审采纳，非原权限证据。正常 joint admission unit 的实际 owner 接 Host 侧私有 safe typed observer client、当前真实 S/H/M 和 ordinary broker dispatcher。只有绑定真实 installed Host artifact 的 exact label/build、实际 peer 进程／单位、当前 endpoint/connection、workspace 与每项 grant，查询前通过真正认证，才可用于运行。直接实际许可证需有两项互拒、错误 build/工作区、旧 nonce 等 no-open 证据；采用当期真实平台证据，不把旧运行模板、CUTOVER_ADMIN 或 fixture permission 当 proof。当前组件验证 ROTATING 用原 first-segment PREPARE 的真实合成根，并完成原 S1 的物理收尾。实际 per-op registry/body SHA 与 M 的资格仍该后续 owner，当前两条已编译组件与旧读一样没有 runtime 权限宣称。
