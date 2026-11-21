# Host 首 SEND_INTENT 提交事实采集

待独立计划复核。隔离工作树 codex/o16-host-send-intent-commit-capture-20261122，base 482956a47c9ff94bcacf1531fcc95c9c26398c02，tree accb9364c24b96c4b9884dc84347b88662100899。主设计 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a，五件源封存 501a，controller-preflight.json 7e9cd4219ff0bbb2b8ade82f674b2740cfadf08fecf28600b88a3c90fadc69cd，原 90 清单 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673。来源为 B2 字段审计 703aa7d0af87971fa5bb15fb749335e0b7e521a1fda5b4f9b7bd72d9880a6c43 与 R3 L14–27。R3 的 89c 是历史源。完整 4cff 仍未获实施通过，已验 native Q30 codec 未解决 B1/B2/B3。

## 1. 成果和允许范围

原 H:4872–4896 的冷读返回 result bytes、ordinal、receipt SHA，不能把它包装成已认证完整 commit proof。本工作单在实际 SQLite 根 COMMIT 后，增加私有物理入口，一次获取同一选中事件的原 A0、完整 NO_IO→SEND 谱系、实际首叶及本地数据库观测。实际 same-workspace/generation 依旧需要已知原 writer 位置和新物理核验。下文 H 为 dayu/packaging/host_store_v3/runtime_broker_handlers.py，基线 SHA c0669facb431ede91fd3d92034db0fd56b4f409771a462df95543d25d8bae5ee。现 S1 物理 owner、S2 全历史、原 A0/schema/leaf codecs 与现有写者仍是唯一真源。

实施只允许 H、一个新 tests/application/test_host_store_v3_send_intent_commit_capture.py、tests/README.md 当实际验证说明需更新、当次 implementation/独立审查记录。旧 tests（包括原提交/历史测试）、现 schema/fence/inspector/proxy/archive/operation contracts/A0 静态规则、旧 P0 stub、原发行和 SQL/90 均不改。O44→Q15 CAS 保持原顺序。没有新增 operation ID、编译登记、公共入口、物理文件协议、授权或可传 proofs 的 DTO 接收缝。原 11 compiled reads / 33 missing 不变。

## 2. 私有输入、绑定和读取顺序

候选签名，均为 H 内部，不进入 dispatcher：

    _observe_host_store_first_send_origin_v1(
        held: _FirstSendIntentFilesV1, connection: sqlite3.Connection,
    ) -> _FirstSendCommitScopeObservationV1
    _capture_host_store_first_send_commit_v1(
        workspace_root: str, origin: _FirstSendCommitScopeObservationV1,
        request: _HostStoreFirstSendIntentRequestV1, *, deadline_monotonic_ns: int,
    ) -> _FirstSendCommitCaptureV1

第一条仅在旧实际 rw owner 已核验的连接/事务内，从 held.verify_connection(...,"rw")→实际 W19→维持原目录/FD/fence 重核取本地期待。原 catalog/version 用与 H:7421–7444 相同的原校验和已关闭的直接游标。取 scope、slot、database observation SHA（皆 bytes32），原永久 fence 文件 (st_dev,st_ino)（由已复核实际 FD 固定字段读取），schema version 3/catalog SHA、W19 M/bitmap/definer（segment,ordinal,hash）。代际观察取自实物，不由客户端填入许可值，origin 只用于新旧物理等值拒绝。它可以在首次写之前从同一原 rw 根保留，和原 exact request 一起交给该 owner 后续只读流程。它没有提交语义、不加 storage/签名/全局 generation 序列。持久或认证来源的 origin 在真实跨进程服务重启由未来 B1 提供。若当前边界拿不到原根事实，拒绝而不是用新读根重新创建自己的期待。

原 owner 用原 NO_IO 与 SEND 写入口，保留根 COMMIT 语义。常规由提交后关闭 rw/cursor 与旧 held/raw FD 再进入新读取；已成功提交但未收到返回时，新独立 RO owner 按同一现存 origin 与请求读，不需上次 Applied 结果。测试未提交场景保持原作业写连接在不同进程，读 owner 只在独立连接核证；不在同进程把旧 raw SQLite FD holder 跨到历史 RO。产物观察当前同一物理库和定义链，不能宣称在两次持有之间原锁始终连续或接管了旧 writer 所有权。

第二条先对 typed 原请求重编码验形，再且仅一次调用 H:8213–8254 的 _hold_host_store_receipt_history_v1。workspace_root 是私有顶层原 workspace，不接受库路径/SQL/连接/callback。该 owner 自己建立新 mode=ro、query_only/BEGIN、catalog/W19，持真实 SH generation、原独立 inspector 和已存在 WAL/SHM。沿原 H:7950/8042/8158 核物理 P15、SEALED 原 files、OPEN 106 列、W19/boot 与 INIT 最新 ADMIN definer。进入核验后的 body 时，从 owner._snapshot actual scope、fence 和 owner.writer 重算观察，与原 origin 逐项相等后才读选择的业务行。scope SHA 本身只认槽位，明确另比 observation SHA、锁 inode 与 definer，拒同槽换主 inode、替换永久锁或相同 M 但不同定义定位。已持 FD 重新查实际名字路径，W19 当前 epoch/head/事务 SHA 不参加原 scope 同代比较。

选择固定两条，双路径均为同一 history owner。NO_IO 用 read_ordinal(request.no_io_receipt_ordinal, expected_sha256=request.no_io_receipt_sha256)，核 operation/version/类/分支和其原 semantic，同 find_operation 的唯一位置一致。SEND 用原 _first_send_request_wire_v1 得 semantic 选 find_operation(OUTCOME_PROVIDER_RECEIPT_APPEND_V1, 1, semantic)，不得预先按预期 request hash 过滤其他同语义行，严格核原 bytes/hash、phase0、版本/APPLIED。完整通用索引验证了跨段唯一性和全链顺序，另核 NO_IO.ordinal < SEND.ordinal 及原 locator。LIVE 取同快照物理 106 列重建原 wrapper，SEALED 由原 file/P15 核验后读原 span（H:7755–7824）。允许两条已归同一或不同 SEALED 段、SEALED→OPEN 或同 OPEN，绝不接受外部 prior 段或重排重封真实 A0。 通用 LIVE 初扫沿 H:7552,8229–8236 的原 SQLite native 长度限制，允许已采用的无关 RUN_CANCEL 大记录，始终有界。H:7702/8042 逐物理行按分支解析原 106 列、实际 request/result 和 wrapper 尺寸；选中 SEND/NO_IO 后同一快照重读的请求/结果已知分别 ≤32768/65536，原 wrapper ≤131072。SEALED 先经真实 P15/原容量及 canonical span 检验，才从 verified span 取原 wrapper。通用扫描的原资源上限与两条已验证选中数据的普通 A0 上限分别报告，不能把后者误称初扫整个 SQLite 输入的硬上限。

在同一 owner._snapshot 下只用 _history_cursor_v1 查询 runs、run_outcome_escrows、run_provider_receipts，固定原列/键。抽出 H:4508–4554 的纯 NO_IO 比对供新旧路径共享，旧 scoped SQL/OPEN 限制不变，将 scope/segment 验证留在各自 IO 路径。纯比对读 NO_IO A0 中 CBOR 而非优先相信 caller，核全 neutral authority、service、scene、window、原 request/result 各域及物理前像。按同一实物 runs 的有限原 owner PID/REAL/boot 与 NO_IO UTC 用原 H:3710–3747 重建创建时前像，逐列对回实际仍处于该形状的 runs；用原 _first_send_verify_applied_v1 (H:4574–4615) 对实际 escrow v1、唯一实际 0/0 首叶、SEND 两业务根及两原 digest 作完整比较。A0 locator/order/全部前后业务根真实验证后才形成结果。若 SEND 正好是当前 W19 末项，保留 H:4652–4657 的 SEND 域 last_transaction_sha256 核验；旧 SEND 只能通过同链查证，绝不把当前 W19 的 monotonic/T 冒充旧值。

有界物理读取候选采用此用途固定列的窄 metadata 与单列读取，保留原 H:8347–8396 已验原生限制策略。先按主键以 LIMIT 2 取实际 signed i64 rowid 和固定列 typeof，leaf 按 run_id 取至多两条并只认一条 0/0，检查其余列类型。已知必须 NULL 的列其 typeof 不是 null 即停止，不加载 envelope、sink、recovery 或其它异常大对象。先取原 owner 所需的 int/REAL 和已有 _OBSERVATION_ID_CAP 限定的 boot，按已验 A0 和真实 owner 值派生精确预期物理行。取实际原 TEXT/BLOB 时，固定 table/column/rowid 单列语句，复用原 native UTF8/UTF16 bounds，单列 SQLITE_LIMIT_LENGTH 在读取前设 min(原值,该值的已知上界)，保留/复核还原，无 sibling type 或其它投影。其余文字/二进制以原派生预期实际 bytes 长度作有界读取（TEXT 用本库编码）。可取 max(32,该值的预期字节数) 作为窄 SQLite 语句的长度上限，32 为先前已原生验证的最小投影挡位，逐值等同判断仍按实际预期，不能用这 32 放宽数据合同，实际 leaf 经原 decode/hash 并与实物等值，不读出任意长原值再测。固定 SQL 只能由原 20/24/21 列 whitelist 构造；整数/REAL 保留实际 SQLite storage type，最后逐列和值编码均一致。不得引入 Blob 或任意 SQL 构造框架，不把旧 Outbox 的独立 SQL 路径重写。若新场景中同一原生窄查询对合法边界结果失配，则在独立复核前停，不放宽至先读超限原值。

拒绝缺证/错请求/拼接/坏原编码/部分状态及同 run 后继演进。历史 A0 存的是根承诺，未持久保存每个旧 runs20/escrow24 值，不能从演进后的物理数据重造旧根。此调用确认「首次 PG consume 前的已提交物理首叶窗口」，允许无关后续 A0、W19 进位、原收据归档，或历史 authority 已过期仍读同一稳定事实（按原 committed UTC 校窗，不按当前 UTC 重授权）。同 run 后续 leaf、escrow/runs 改形或缺失不给新结果。PG 消费 ACK 未知必须先、并独立走原锁束同事务持久 binding 的只读 exact recovery；从来不靠晚期重采新 proof 解锁。没有已提交 PG binding 的 unknown 需原状态处置，不能假设可发新 permit。该后续 owner 和真实生命周期恢复仍属完整 R3。

## 3. 私有返回及健康交付

返回均为 private frozen slots/repr=False，仅脱离快照的确切 bytes/标量，不携带 cursor、held、连接、archive 整段或 authority token，无新的 wire 或摘要公式。

| 字段 | 取值与边界 |
| --- | --- |
| scope_observation: _FirstSendCommitScopeObservationV1 | 以本次 actual read 核实的全部上述字段；不返回路径、FD 或进程凭证。目录哈希和锁 inode 只是本地观测，不是证书或 claimed verifier identity。 |
| definition: tuple[_FirstSendCaptureDefinerV1, ...] | 从已经核实的 history.read_ordinal 取得实际 INIT 起至 definer ordinal，1–3 项。每项 (segment_id:int, ordinal:int, receipt_sha256:bytes32, operation_id:str, post_M:bytes32)。保留原 ADMIN lineage locator，勿按 bitmap 臆造回执或复制 ADMIN capability 请求。 |
| no_io, send: _FirstSendCaptureA0V1 | 每项含 source: Literal[LIVE,SEALED]、segment_id:int、segment_receipt_ordinal:int、ordinal:int、receipt_sha256:bytes32、operation_id:str、version:int、raw_wrapper:bytes、request_bytes:bytes、request_sha256:bytes32、result_bytes:bytes、result_sha256:bytes32、post_writer_epoch:int、post_business_root_sha256:bytes32、post_activation_manifest_sha256:bytes32。来自实际 scoped receipt 的原 wrapper 和 Body keys 0–7/10/12/14–16；状态固定原 APPLIED。每 wrapper ≤131072，request ≤32768，result ≤65536，ordinal/epoch 正 i64 且相等、段内 1..65536。A0 hash 是 DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1 NUL + u64be canonical Body length + canonical Body；不是裸 wrapper SHA。key14 是原 DAYU_HOST_STORE_CANONICAL_RESULT_V1 NUL + u32be(oplen)+op+u32be(1)+u32be(resultlen)+result，不取历史诊断 JSON 的裸 result SHA。两操作分别用原 request/semantic 域，不新增 hash。 |
| authority: ProviderObservationAuthorityV1、provider_request_fingerprint: bytes32 | 由实际 SEND A0 key7 规范解码后取得 full 13 和 inner3，核原 NO_IO 的 13 一样并核原 ReceiptEntry request fingerprint；原 issued/key7 不在 leaf/escrow，不能用 happened-at 补。provider fingerprint 与 PG issuer 的 request fingerprint 不混用。 |
| first_leaf_bytes: bytes、first_leaf_sha256: str | 从真实 SQL 物理行而不是用 Entry 重新编码交付；1..8192 bytes，lower hex64。原 dayu.agent.provider-receipt/v1 ASCII + NUL + raw JSON SHA，原 0/0、SEND_INTENT、NOT_OBSERVED、NULL provider ID、物理 12 FK 与实际父行一致。 |
| observed_writer_epoch: int、observed_chain_head_sha256: bytes32、observed_archive_root_sha256: bytes32 | 同快照 W19 观察，用来确认谱系及诊断。选中 SEND 的业务后根永远取其 A0 key12；该事件当次链头为其 own receipt SHA，两者均非最新 W19/archive root。后续 W19/来源 LIVE→SEALED 可变化，选中的 A0 raw/leaf/ordinal/digest/post epoch/post root 应保持。 |

业务拒绝以既有 _HostStoreOpenAppendError 类型固定失配，必要只记布尔拒绝并在正常退出后向上报；不得在 body 捕获 owner 的 BUSY/Integrity/Resource/clock/外部 IO 失败。需要在验证器内狭义捕获其业务形状 ValueError 来归类；资源错误、原物理错误保持高优先。成功结果和业务拒绝只在全历史 context 正常退出后可见；后置失败不发布。原顺序是游标/迭代 finalization→SQLite rollback/close→实际 inspector FINISH/EOF/exit→fence release→最后 deadline；若原 teardown 不能证明 close，保留原 quarantine/poison。真实 ROTATING 按原父 API 给 BUSY；无副本回退、pending promotion、DDL/DML 或写尝试。

## 4. 单片安装验收

- 新 native test 复用原 first SEND/NO_IO 真实 COMMIT fixture 和 test_host_store_v3_receipt_history_owner.py::_s2_native_admin、_s2_seal_fixture、_keeper 等原底层实物方式。真实 INIT/ADMIN + 两原写组件先后 COMMIT，另一 ro owner 读取根；未提交由独立真实进程保持，不可见时拒绝，真提交后丢弃 original Applied 模拟 ACK 丢失，新 RO 以原 request/观测读取完全相同选中事实。复查已存在原叶、A0 physical、W19 变化一次、原物理 FK/重放与 SQLite authorizer / 临时锁观察没有 DML。至少一实际独立进程冷读保留相同 inode、fence 和固定数据。独立 keeper 在 writer 关闭前后保持实际 WAL/SHM，读者不得创建丢失侧文件。可允许 SQLite 原生 SHM 状态随读锁更新，不声称 SHM 或所有文件字节静止。
- 打包归档正例先取得两条实际 writer 已 COMMIT 的原 A0，再按原 P15 与 _s2_seal_fixture 把两条未改字节封入现物理 archive，SEGMENT 新 OPEN 必有结构 FINALIZE 记录和实际 W19。原代码没有已验生产 FINALIZE writer，此例的 seal/finalize 标结构夹具，首两条 receipt/物理业务行仍是真写。另做结构 SEALED NO_IO→OPEN SEND（原私有 SEND writer 本身拒 archived NO_IO）；独立按已采用原格式在同一 V3 物理库构造该拓扑、持原 scope、真实 archive/P15/106/21 和一致 root，由真实 owner 查 exact source。不能仅传 caller archive/造 Capture 对象作阳性，不把此拓扑 fixture 提升为已安装的跨段写。对 actual sealed bytes 损坏、掉 P15、W19 重绑和排序/拼接负例记录拒绝。
- 矩阵还含 NO_IO 已提交/SEND 未提交、匹配原 SHA 的另一库/诊断 clone、同槽换主 inode、同旧主库换 fence、不同 workspace 或 ADMIN 定义，真两代/两请求指纹/issued-only splice、错原 hash/原 A0/leaf bytes/父顺序，真实 later W19 和事件锚区别、合法 UTC 重放不续期、同 run 多 leaf 或 escrow 转态不可采。跨原库 UTF8/UTF16 双字节验证，超大 TEXT/BLOB/null witness/限额恢复，物理错误覆盖正常完成的业务拒绝，cleanup/late/deadline failure no publication。新代码 coverage≥80%（新/变更行与旧巨文件总数分列）。实际对照原 H:4872/4899 的原生正反及原历史 owner、A0 归档、operation register、static inventory 和 Outbox 物理读重点节点；显式项目 Python 3.11.15 的 Ruff/Pyright、git diff --check，记录 native 实际收集/模块来源和 exit。主要命令为 /Users/wsk/workspace/dayu-agent/.venv/bin/python -m pytest -q tests/application/test_host_store_v3_send_intent_commit_capture.py tests/application/test_host_store_v3_first_send_intent_owner.py tests/application/test_host_store_v3_runtime_slot_owner.py tests/application/test_host_store_v3_receipt_history_owner.py，保留实际 junit 和合成快照证据，不误计 skip。
- 冻结候选后，在两独立实际 source copy、同一个冻结 SOURCE_DATE_EPOCH、原 venv 用 python -I -B -c 'from setuptools.build_meta import build_wheel; import sys; build_wheel(sys.argv[1])' <wheel-root>，并各用 python -I -B -m pip install --no-index --no-deps --no-compile --disable-pip-version-check --target <installed-root> <actual-wheel>。核两个 wheel bytes/RECORD、原十叶 exact bytes/已装 D10，预期只有 leaf5 改变；worker/proxy/archive/fence 不变。两安装根各从真实独立进程、模块实际 origin 执行正向 OPEN/实际归档、未提交或跨根拒、no DML 与健康退出结果。沿当前已支持本地实际核验，不启动被停止的 Linux peer 安装资格、FD/strace，也不作替代资格实验。该证据只把新本地 data owner 作为已安装组件，S/H/M 写权限和 relay 认证仍待原真源。
- 每次验收绑定 preflight、磁盘 source5/90、实际 RAW/摘要、所有修改路径及新不破坏原保护字节。身份漂移停止并报控制者。单片 review→GO→候选及实际静态/原生证据冻结→独立代码审查 H/M/L 0/0/0；本计划不发实施授权、不跑任何验收命令。

## 5. 剩余真实接线

后续必须把本地事实挂到真实 admitted Host writer/同 workspace SESSION 和 relay，并决定独立可验的 writer generation/budget/跨库认证 wire。此片只观测同源数据，不替代 B1/B2/B3，不改 NOT_ACTIVATED，也不声明得到 PG 准入。真实 PG 同锁四写和 cold recovery、合成首 C1、原 O01/Q31/Q32 锁内核以及完整成本、P09/V9 人工闭环仍需按原计划验收。沿独立审查冻结新的 proof ABI 时区分 event root 类型，不把“相同数据”认证为“同一写员真实提交”。
