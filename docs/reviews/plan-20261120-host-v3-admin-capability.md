# Host V3 ordinal‑1 ADMIN capability 字节与连接状态计划

## 基线与交付

主隔离树 clean HEAD 9719b5bc5e45e22215a4ed97549b72cdc856f743，tree 65e5a79e9068960816335b433ca7d90826dd10ca。设计 SHA‑256 89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81。leaf #3 operation contracts 025eebe0a872a335e2ba7f8e4e1568dac74b3bb23ae4b2606506f993c6174f15，leaf #5 runtime handler 77867509002de38712aa611310ffc55877e60b0d41b35ef3f5b4492e505f1b00，leaf #7 child ab30232732b272da3f3ffc767942f610ab75c37b862e2663d24c7cbf5f196c04，static registry aded033f198761cc81703898becfd607102db0fd31847960679274a313bce323，L0/E2 外层 cutover protocol 175f51ff85971b4f851d8f8195e1659329bddd023bde88acc93bf238c78e65e9。当前父端持真实 socketpair，子叶能核验唯一继承 FD 与 CLOEXEC；尚无身份首帧或已准入父子。已有外层 PREPARED 是持久控制事实，P0 codec 是独立前驱，二者均未提供 ADMIN 身份。 [设计 L1332–1346](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1332>) [已验私有传输](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/private-transport-code-review-final-20261120.md>) [静态与下游身份](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1195>)

交付 immutable ordinal‑1 record 的纯字节/散列校验，以及只在一次父进程连接中使用的状态守卫。当前没有合资格的首帧 owner，生产无 mint、CSPRNG、spawn、发包、SQLite、初始化和调用接线。后续唯一 installed runtime-broker 持精确 P0/F0_CORE/F0_DEPLOYMENT accepted implementation 与安装 readback、真 quiescence/source FD、真实同一 direct child 身份、完整 static M/registry、业务 handler 和真实 durable readback，才可绑定此 guard、分次产生 capability 和运行。纯测试可用明确的合成输入运行状态验证。禁止增加 fixture authorizer、伪安装、额外 endpoint 或独立权限入口。 [已接受 activation 工作分段](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-activation.md:93>)

## 精确 26 字段与拟议字节合同

L1338 冻结以下字段语义及顺序，L1340 冻结 semantic key 六个实参。CBOR 键、宽度、两个 capability digest 关系、自排除、哈希 framing、每段 nonce 来源与精确时窗端点为本计划 **新选择**，请独立评审。整数键有序、最短确定性 CBOR；所有 ID/SHA 为原始 bstr，所有固定字面值使用 ASCII tstr，精确 Python 内置类型，禁止子类、null、反射键和未知字段。 [L1338](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1338>) [L1340](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1340>) [原静态叶整数键实现](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/static_activation_registry.py:187>)

| 键 | 字段 | 精确限定 |
| --- | --- | --- |
| 0 | schema | uint 2 |
| 1 | cutover_execution_id | nonzero bstr16，原 maintenance marker 同 execution |
| 2 | broker_boot_id | nonzero bstr16，后续父进程实例 ID，和持久 writer OS boot及 child pid/start 分开 |
| 3 | endpoint_generation | uint 1..9223372036854775807，parent-local retained private endpoint 代数 |
| 4 | connection_id | nonzero bstr16，唯一 retained private connection ID |
| 5 | authenticated_peer_class | exact CUTOVER_ADMIN |
| 6 | unit_label | exact CUTOVER_ADMIN_CLIENT，原静态 leaf #7 logical kind，另核 service-manager unit |
| 7 | unit_build_sha256 | nonzero bstr32，未来真正验证的安装静态叶 #7 的 leaf_sha256 |
| 8 | admin_sequence_ordinal | uint 1 |
| 9 | operation_id | exact ADMIN_INITIALIZE_OR_VERIFY_V3 |
| 10 | purpose_code | exact HOST_STORE_INITIALIZE |
| 11 | capability_code | exact ADMIN_INITIALIZE |
| 12 | prior_stage_result_sha256 | bstr32，首次全零，重启从已核当前 defining receipt 的 Body14 取非零值 |
| 13 | prior_receipt_ordinal | uint 0..I64MAX，首次 0，重启正数 |
| 14 | prior_receipt_sha256 | bstr32，首次全零，重启取已核当前 defining wrapper 的非零 SHA |
| 15 | prior_transform_bitmap | uint 0..3，首次0，重启取已核 singleton |
| 16 | expected_post_transform_bitmap | uint 0..3，首次等核验 absent-satisfied mask，重启等 key15 |
| 17 | pre_static_activation_sha256 | nonzero bstr32，首次从已验三项静态身份算 M(0)，重启取已核当前 M(key15) |
| 18 | post_static_activation_sha256 | nonzero bstr32，同三项静态身份计算 M(key16)，重启必等 key17 |
| 19 | canonical_request_sha256 | nonzero bstr32，直接 SHA256(exact canonical ordinal‑1 business request) |
| 20 | capability_id | nonzero bstr16，后续唯一 parent 为每次已准入 stage 单独 CSPRNG 生成 |
| 21 | capability_sha256 | nonzero bstr32，按下述 self-excluding framing |
| 22 | nonce_sha256 | nonzero bstr32，SHA256(独立的 per-stage CSPRNG 32 bytes)。与外层 nonce、首帧 challenge 分离，原值仅在未来 parent 的散列步骤使用 |
| 23 | issued_monotonic_us | uint 0..I64MAX |
| 24 | expires_monotonic_us | 相同域，1≤expires−issued≤300000000 |
| 25 | consumed | exact literal false，单字节 f4。原记录永远不变，一次性消费体现在 parent 内存状态 |

first seed 的 key12/13/14/15 全零，key17 是计算所得的 M(0)，SQLite epoch0 的 persisted M 保持 zero sentinel。重启必须核验当前 defining 的真实 segment/ordinal/hash、bitmap、M 与 Body14，定义 segment 作为 owner-local 值参与状态匹配，不加到 record；其后沿真实 live/sealed history 另外读取原全局 ordinal1。ordinal2/3 完成后当前 defining 与原初始化 wrapper 不同。当前真实 L0-CURRENT-FIVE 的 pending 表存在，初次现场业务仅 mask0，空表不属于 absence。其它 2-bit mask 是纯形状输入，实际正例另需获准的原生 absence producer。 [L1346](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1346>) [writer 实际 DDL](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:629>)

~~~text
D(domain,p) = SHA256(ASCII(domain) || 0x00 || u64be(len(p)) || p)
unsigned = deterministic CBOR map with keys 0..25 except key 21
capability_sha256 = D("DAYU_HOST_STORE_ADMIN_CAPABILITY_BODY_V2", unsigned)
record = deterministic CBOR map with keys 0..25 including key 21
capability_record_sha256 = D("DAYU_HOST_STORE_ADMIN_CAPABILITY_RECORD_V2", record)
semantic_body = {0:1, 1:cutover_execution_id, 2:admin_sequence_ordinal,
                 3:capability_record_sha256, 4:nonce_sha256,
                 5:operation_id, 6:canonical_request_sha256}
semantic_key_sha256 = D("HOST_STORE_ADMIN_ONE_SHOT_V2", deterministic CBOR semantic_body)
~~~

Unsigned 的头 b819（25对），record 头 b81a，后续 key 不因移除21而重新编号。字节上限分别482和516，变宽键是3/13/23/24；semantic body 恰160字节。没有 capability bytes decoder 或客户端传 capability/nonce 的入口。完整内存编码重算并核对 key21，raw nonce、capability record digest、私有 socket/child 证据均不作 bearer/signed-build 机制。每次创建和使用窗口为 issued≤now<expires，单调读数值必须 exact int 和原身份；replay 也在原 private connection 活窗口内。

并行业务合同约定纯 ordinal1 CBOR 130B，字段 execution id、ordinal、INITIALIZE/VERIFY、scope、原 PREPARED 和 predecessor root，业务 request hash 是原字节直接 SHA。未来由 parent 从真正前驱先确定 expected bytes 后经认证私有连接让 child 回送；不能把 child 自报 hash 当 authority。状态只接受 exact bytes 且逐字节相同，形状/签名由同行业务 codec 唯一决定。本轮使用独立 130B 合成向量。A0 Body14 为 SHA256(exact persisted result bytes)，业务 INITIALIZED result 固定放原 capability_record_sha256 和 nonce_sha256，重启时结合原请求唯一重算旧 semantic key。新 current capability 供 VERIFY，不能用于重造旧 result。最终 wrapper SHA 只有 Body 被封后产生，只可出现在后置 stage readback 或接下来的连接状态，永不回填原 result。 [同行 ordinal1 业务计划 e8466b69 的请求与读回边界](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/a2-run-visibility.DLc73A/plan-20261120-host-v3-first-admin.md>)

## 可执行状态、关联与同连接读回

层 #3 只定义 exact frozen/slots/kw-only 的 HostStoreAdminOneShotCapabilityV2 及私有 _encode_host_store_admin_capability_body_v2(record)，_encode_host_store_admin_capability_record_v2(record)，_host_store_admin_capability_record_sha256_v2(record)，_host_store_admin_one_shot_semantic_key_v2(record)，均返回 bytes。unsigned encoder 核所有原字段、模式组和 key21 宽度，但 body 散列不含 key21。后三项在核 key21 后推进，单一编码来源，不新增 registry 条目。

层 #5 的私有 _CutoverAdminOrdinal1ConnectionStateV2 从 AWAITING 开始，一次只绑定一个 expected projection/record/connection，状态对象不写盘且不由普通模块/子进程构造或导出。未来唯一 admitted parent 拥有对象、原 socket 和临界区，串行以下事件并保持真实上下文。当前内部 API 与测例只比较上游输入，不把合成期望值视为发放资格；该实现没有直接取得、建立或验证 installed/admitted owner 的公开方法。

| 私有方法 | 状态 | 精确验证 |
| --- | --- | --- |
| admit_record(record, expected, connection, request_bytes, now_us) | AWAITING → ISSUED | expected 用 frozen private projection，按原 keys1..19 单独命名并全比对，附已核 defining segment id（first=0，restart>0）；connection 为同一 owner 私有身份，以实例 is 比对。future 仅从实际安装/首帧/物理状态取得 expected。record 自校验 key20..25，expected bytes exact 130、裸 SHA 对 key19、原窗口有效；存原实例、context、request bytes |
| reserve(record, connection, request_bytes, now_us) | ISSUED → IN_FLIGHT | 同一 retained connection 和同一 held record 实例，原 bytes 和窗口均精确。一次返回 DISPATCH_ONCE。IN_FLIGHT 或 COMMIT_ASSOCIATED 的 exact duplicate 返回 IN_FLIGHT，禁止重新派发 |
| associate_commit(association, connection, now_us) | IN_FLIGHT → COMMIT_ASSOCIATED | 仅 FIRST。必须在真实 owner COMMIT 前关联。exact frozen _CutoverAdminOrdinal1CommitAssociationV2 属性依次为 capability_record_sha256、semantic_key_sha256、canonical_request_sha256、canonical_result_sha256、post_transform_bitmap、post_static_activation_sha256、defining_receipt_segment_id、defining_receipt_ordinal、defining_receipt_sha256。hash 全非零 bstr32，post 匹配 record，segment/ordinal 必为1/1，期望 result/receipt 来自未来同事务实际固定 handler 与 A0 规范物理 insert 读回，重验活窗口。关联只能一次 |
| complete_committed(association, result_bytes, connection) | COMMIT_ASSOCIATED → REPLAY_ONLY | parent 得到 genuine COMMIT 确定结果并从真实 receipt/singleton exact 比对原关联后才能调用。纯 guard 比较关联 exact type、完整值相等和原 result SHA。冻结 exact bounded bytes，消费记录。守卫输入上的相等性不证明 COMMIT |
| complete_verified_readback(readback, original_result_bytes, connection) | IN_FLIGHT → REPLAY_ONLY | 仅 RESTART VERIFY。exact typed _CutoverAdminOrdinal1HistoricalReadbackV2 字段依次为当前 defining segment/ordinal/SHA、当前 prior_stage_result SHA、bitmap、M、原 INITIALIZED ordinal/receipt SHA/result SHA。前六从真实当前定义记录提供，与已 hold context 比对，原 ordinal必须1、hash非零和 exact original result SHA。原持久 receipt/full-chain 验证由未来业务 owner 先完成。此次只消费 current record，缓存原 result |
| replay(record, connection, request_bytes, now_us) | REPLAY_ONLY → REPLAY_ONLY | 同一实例、同一活 retained connection、完全相同字节和原窗口，仅返回同一冻结 bytes，便于确定已提交或只读 VERIFY 后的传输 ACK 重放。新连接、过期、错请求不能见旧 cache |
| mark_commit_unknown(connection) | COMMIT_ASSOCIATED → UNKNOWN | 原关联冻结，盲重跑、settle、replay、ordinal2 禁止。owner 必须停下此 attempt，只在 service manager 重启的下一 attempt 用真实持久 receipt/singleton 与原业务链 adjudicate |
| invalidate() | 任一 → INVALIDATED | 触发于关闭/EOF/错误鉴权/确定的提交前回滚，撤销活 handle，清理 cache。不能再签发或 dispatch。未来 owner 回收 child/private FD |

首次或重启模式从 key13 零/正及完整组识别。实现每次检查后才改变状态；exact 失效输入无部分推进。上下文的连接身份可以为模块私有 slots token 类，guard 保留实例，仅作局部比对。未来真实 owner 还要绑定实际 retained socket、同个 child 与本进程，类型和 token 均不提供身份资格。UNKNOWN 不会产生新的 stage；ordinal2/3 另行评审。结果类型 exact bytes，结构大小1..65536，业务 codec 独立锁实际格式；异常和传输日志禁止记录请求/result 原字节、nonce、IDs、digests、FD 或底层异常细节。固定错误为 HOST_STORE_ADMIN_CONNECTION_CAPABILITY_INVALID（形状、身份、过期、错请求、冒用）或 HOST_STORE_CUTOVER_EXECUTION_SEQUENCE_INVALID（状态、顺序、缺/换关联）。commit 已确定时可以结算原事实，旧连接超时后仍拒绝返回 cache。较晚的 restart VERIFY 按真实旧历史与新合法身份接收原结果。 [原 ACK 与三阶段顺序](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1340>) [HX‑395](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:3432>)

## 写集和验收

- 仅写 dayu/host/host_store_v3_operation_contracts.py 的纯记录段、dayu/packaging/host_store_v3/runtime_broker_handlers.py 的私有状态段、原 F0_TESTS_DOCS 指定的新 tests/application/test_host_store_v3_operation_contracts.py。README 由 Controller 合并。同行业务计划也写 #3 的独立末段，采用独立 sibling，分别通过后合并重冻。维持当前 P0 source/console、outer codec、schema/A0、原 socket/child、安装和部署。 [F0 测试路径](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:4934>)
- 独立正向字节向量。key1=11×16、key2=22×16、key3=7、key4=33×16、key7=44×32，first seed，key17=key18=55×32、key19=66×32（只作散列层 oracle）、key20=77×16、nonce=88×32、发放1000001/过期301000001。nonce SHA e8b72e0b71c772f8398f58104fb04c243c67ec46014cb06c22329c49b03d4c86，unsigned 长457裸 SHA 9fda3b9935047f3ba2ba6d1a4ab269372e0196740ed50e95d404380958b15894，record 长492裸 SHA 94548c391a750361397d3c8d40b742455aede4242bc8a4e36d86a8b104a3184c，key21 783c3ee2f49d29788b47774ef5ebe515c51013dca98fd83480dae7a8256497c5，record SHA 2d88718f8a128886cf402f78315af8d5c27226754ed7e6280f4df0602cc2c89c，semantic body 长160、digest d24252784718a689ceac14f4ad18dc55e1459cc5258e68cbbe8b686140bb1c21。再用独立最大宽度重启向量，验证516/482B、.f4、不同哈希域、key21 自排除保留键序。连接态另用实际 canonical 130B 合成请求和它的真实 key19。
- 逐字段有效变体/敌对变体、bool/子类、zero IDs、错宽及 2^63、合法窗口两边、正好过期、300000000和+1；跨 peer/build/unit/connection/cutover/boot/generation/request/nonce/M/prior、同值不同 record 实例、跳序/普通/INTERNAL、持有期重复 reserve、结果换包、缺/换关联、错误阶段、EOF、确定回滚、COMMIT_UNKNOWN 和原成功 ACK 的 fixed result。重启用不同真实合成上下文，当前 defining 与旧 ordinal1 分开比对；FIRST 与 VERIFY 各自只能走一条结算。所有负向验证零新 dispatch、零 SQLite、零 I/O、零发包，记录精确退回固定代码。
- Ruff、Pyright、分支覆盖和原 transport/operation/P0 壳回归。当前 Linux direct child 与 Darwin fixed STOP 已验机制保留；无可用真正首帧身份、已验安装、完整 registry、独占实际 writer 和业务 COMMIT，故本单元的测试结果仅表示纯字节/状态通过。未来联调须真验安装后 child、实际同一连接与 parent owner、原 receipt/ACK、ordinal2 gate，再宣称 runtime。
