# HostCancel 生产序列化器和容量验收计划

## 本次交付

隔离基线为 `cd84e1a2497d60032442281adf2c0c4850d4ba85`，tree `047887ceae7690f780a06d6708983c4a6f536b4f`。唯一当前主设计为 [源文](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1244>)，SHA-256 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。已接受的源文物理冻结收据为 `501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13`。本轮外置原生证据目录 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-cancel-serializer-native.zhdlo1_x`，控制预检 `b19147a255d92f22282e50912e38d474e4a5ae8ca3d5d08fba610a61b7cd5752`。S1a 原 89c 与历史读回沿用原身份。

交付唯一生产字节 owner `dayu.contracts.host_cancel_serialization.HostCancelCborSerializerV1`，完整双向编解码原成员、原终态证据、28 键签名快照及 31 项成功结果，提供精确签名前像和纯容量夹具校验。正式提交 n154/155/156 及快照原 CBOR，并用生产类从原文字面值重建逐字匹配。独立固定测试密钥用真实 Ed25519 核签名。应用层采样、信任安装、真实签发、文件写入、startup/BEGIN 接线仍由对应实际 owner 在后续验收。

## 文件范围与实施顺序

1. 只扩原 `dayu/contracts/host_cancel_serialization.py`。复用 `_Reader` 的最短 definite 参数、`expect`、`value_uint`、严格 UTF-8、`finish` 与 `_head/_atom`。把原 active 成员和 terminal proof 单条语法收敛为可在当前游标读取／编码的私有实现，两处共用，保持原 StageBody 的函数、异常、全部 15 份向量和回执字节。新 HostCancel 方法在边界将私有语法异常归入指定稳定诊断。无通用 codec 引擎、运行 crypto import、底层文件 I/O 或运行身份新增。
2. 新增 `tests/fixtures/host_cancel_cbor/{snapshot.cbor,result_n154.cbor,result_n155.cbor,result_n156.cbor,signature_v1.json}`、`tests/application/test_host_cancel_serialization.py`，对实际新用法同步 `tests/README.md`。原数量超界用例在测试中构造，不新增正式 n157 容量资产。原 StageBody、A0、旧容量和运行夹具可在回归中读取。
3. 真实验签只修改 `pyproject.toml` 的 test extra、`uv.lock`、`constraints/lock-common-py311.txt`、`constraints/min-py311.txt` 的必要约束。计划及该工作单审查文档照既有记录位置。代码、SQL、DDL、注册矩阵、P0/F0、O44 在 Q15 CAS 前的原调用、安装清单 90 步及其原 SHA `90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673` 均逐字核验。

## 唯一线格式

定义不可变有类型的 `HostCancelActiveMemberV1`、`HostCancelTerminalProofV1`、`HostCancelClosedSessionSnapshotV1`、`HostCancelSessionResultV1`。DTO 字段依下表命名，数组字段用精确 tuple，签名和摘要用 bytes。公开静态方法采用 `encode_members/decode_members`、`encode_terminal_proof/decode_terminal_proof`、`encode_snapshot/decode_snapshot`、`snapshot_signature_preimage`、`encode_result/decode_result`、`verify_capacity_fixtures`，以相应 DTO 和 `bytes` 为精确输入输出，无文件路径、通用 map 或授权入参。所有整数明确区分 Python bool、负数、SQLite i64 与线格式 u64。格式只准 shortest encoding、definite container、UTF-8、准确实际字节边界和 EOF。文本界限按 UTF-8 字节数，原值无归一化。键必须按原固定顺序读，hash 或重编码后的相等不能掩盖错误输入。

签名 DTO 由细化的 `HostCancelClosedSessionSnapshotBodyV1`（表中去掉 signature 的 27 个有类型字段）及 `HostCancelClosedSessionSnapshotV1(body, signature: bytes)` 组成。wire 中仍是唯一平铺的 map28。签名前像接收真实 unsigned body，验签时从已经严格 decode 的 signed snapshot 提取 body。签发前无需伪造 signature 值。结果包含原 snapshot_cbor，不另存可独立漂移的 snapshot DTO。

| 方法 | 精确输入 → 输出 |
| --- | --- |
| `encode_members / decode_members` | `tuple[HostCancelActiveMemberV1, ...]` ↔ `bytes` |
| `encode_terminal_proof / decode_terminal_proof` | `HostCancelTerminalProofV1` ↔ `bytes` |
| `encode_snapshot / decode_snapshot` | `HostCancelClosedSessionSnapshotV1` ↔ `bytes` |
| `snapshot_signature_preimage` | `HostCancelClosedSessionSnapshotBodyV1` → `bytes` |
| `encode_result / decode_result` | `HostCancelSessionResultV1` ↔ `bytes` |
| `verify_capacity_fixtures` | `tuple[bytes, bytes, bytes]`，按升序 n → `None` 或稳定错误 |

实际 `dayu/contracts/run.py` 将 CREATED/QUEUED/RUNNING 定义为 active，SUCCEEDED/FAILED/CANCELLED/UNSETTLED 定义为 terminal。此前 S1a 接受数值集合及两种 disposition，未绑定全枚举。控制者为本轮明确选定数值映射 `CREATED=1, QUEUED=2, RUNNING=3, SUCCEEDED=7, FAILED=8, CANCELLED=9, UNSETTLED=10`，新映射待本计划独立审查。保留两个闭集与字面 state2/terminal9，拒未分配值。私有映射显式绑定实际 `RunState`，不由枚举位置推导。独立持久的 `outcome_pending_commit` 不进入两个集合。快照 sampling peer 的 1..255 是另一命名空间，fixture 的 3 只证明数值形状。

- 成员数组 0..156，每项恰 `{state:uint,run_id:tstr1..256,run_version:u64}`，编码键序 `state,run_id,run_version`。按原 UTF-8 二进制严格升序且唯一。数组上限 46022 字节，空数组为 `0x80`。terminal proof 每项恰五元素 `[member_ordinal_be16:bstr2,terminal_state:uint,terminal_run_version:u64,terminal_receipt_sha256:bstr32,disposition:uint]`，一基 ordinal，固定 CBOR 49 字节的最大宽形状。集合聚合要求 proof 个数等于 n、槽 i 的 ordinal 等于 i+1。 `ALREADY_TERMINAL=1` 可指已有 CANCELLED。 `CANCELLED=2` 必须 terminal9。宽度夹具的原／终 run version 可相等，两者逐字段保留。真实终态持久证明在调用 owner 单独比对。
- 两个位图均为 bstr21。首 octet 等于 `n % 8 or 8`，之后 20 字节 MSB-first。位 i 指成员 i，两个图对每一合法槽恰一置位，与对应 proof disposition 一致。未使用位及剩余 octets 全零。n=0 两图均为 prefix8 加 20 个零。规范关闭 bitmap 重叠、漏槽、位序和 padding。
- 快照是下表按行号排列的单一 canonical map(28)。每个物理文本键保持原拼写；固定 1、closed 与 null 组合由 codec 两端检查。

| 顺序 | 键 | 线类型 |
| ---: | --- | --- |
| 1 | state | literal `closed` |
| 2 | source | tstr1..64 |
| 3 | signature | bstr64 |
| 4 | created_at | tstr1..64 |
| 5 | scene_name | null 或 tstr1..256 |
| 6 | session_id | tstr1..256 |
| 7 | turn_count | uint0..1000000 |
| 8 | signer_key_id | tstr 恰64字节 |
| 9 | clear_generation | 非零 u64 |
| 10 | close_barrier_id | bstr16 |
| 11 | last_activity_at | tstr1..64 |
| 12 | signer_algorithm | uint1，ED25519_RFC8032_SHA512 |
| 13 | archive_generation | u64 |
| 14 | sampling_peer_class | uint1..255 |
| 15 | sampling_receipt_id | tstr1..128 |
| 16 | session_incarnation | 非零 u64 |
| 17 | last_question_preview | null 或 tstr1..192 |
| 18 | sampling_build_sha256 | bstr32 |
| 19 | first_question_preview | null 或 tstr1..192 |
| 20 | sampling_receipt_sha256 | bstr32 |
| 21 | sampling_recovery_fence | null 或非零 u64 |
| 22 | snapshot_schema_version | uint1 |
| 23 | sampling_receipt_version | 非零 u64 |
| 24 | sampling_recovery_lease_id | null 或 bstr16 |
| 25 | archive_manifest_root_sha256 | bstr32 |
| 26 | archive_readback_receipt_cbor | bstr1..212 |
| 27 | execution_delivery_context_cbor | bstr1..8192 |
| 28 | execution_delivery_context_sha256 | bstr32 |

两个采样租约字段同空或同非空，场景及两个预览独立可空。前像恰为 `b"HostCancelClosedSessionSnapshotV1\x00" + canonical_CBOR(map27)`。map27 在原键序移除唯一 `signature` 键和值并重建头，保留 key id 等全部其余原值；前像直接进入纯 Ed25519，应用层无额外哈希。完整 snapshot 所在的结果字段保存含签名 canonical map28 原字节，以普通 `sha256(snapshot_cbor)` 校验。locator、当前 FINALIZE authority、trust generation 均无快照键。结构最大快照体从表逐字段计算为 10558 字节，原固定快照为 10434 字节。规范的 `k*64/g*64/e*32/q*32`、内嵌 context/archive 字节和 root 均须能结构往返；密钥 ID 从公钥派生、真实子对象摘要和采样资格由真信任 owner 校验。

| 位置 | 31 项结果按原始顺序 | 线类型 |
| ---: | --- | --- |
| 1–5 | schema_name, schema_version, result_kind, session_id, session_incarnation | literal `HostCancelSessionResultV1`、uint1、SUCCESS uint1、tstr1..256、非零u64 |
| 6–10 | clear_generation, authority_sha256, close_barrier_id, member_count, members | 非零 u64、bstr32、bstr16、uint0..156、原成员 array |
| 11–15 | member_root, terminal_proofs, cancelled_bitmap, already_terminal_bitmap, terminal_root | bstr32、原 proof array、bstr21、bstr21、bstr32 |
| 16–20 | close_prepare_receipt_ordinal, close_prepare_receipt_sha256, snapshot_locator, snapshot_sha256, snapshot_cbor | 非零 u64、bstr32、tstr1..512、bstr32、完整原快照 bstr |
| 21–25 | close_finalize_receipt_ordinal, close_finalize_receipt_sha256, pending_deleted_count, pending_root, outbox_deleted_count | 非零 u64、bstr32、u64、bstr32、u64 |
| 26–31 | outbox_root, replay_root, complete_receipt_ordinal, complete_receipt_sha256, post_writer_epoch, post_root | bstr32、bstr32、非零 u64、bstr32、非零 u64、bstr32 |

版本和成功 discriminant 都固定 1，其余 outcome 不进入 31 项成功结果。结果必须重新解析完整 snapshot、比对其 hash 和重复的 session_id/incarnation/generation/barrier。按原最大结果 fixture 把 locator 的结构上限固定为 512 字节，真实存储 owner 独立校验其派生路径；原 `p*512` 必须结构可读。结果完整字节上限 65,536，先检查原字节的总量和容器数量再数组遍历。夹具重复的最大收据 ordinal 不由 codec 施加业务单调规则。生产调用以锁下已核 PREPARE/FINALIZE/COMPLETE 和 A0 合法链建立真实顺序、成员宇宙、post roots 以及租约。生成的 31 项结果适合可信业务组装者使用，编解码结果不提供权限和成功 receipt 证明。

## 容量与诊断

`verify_capacity_fixtures` 接受恰 n154/155/156 三个固定 `bytes` 的 tuple，无文件 I/O。用内置 6feb 固定长度和 SHA 对每个纳入本文的原字节必核，实际调用生产 decode 与 encode 和完整位图、member_count、snapshot 身份校验，三项全部匹配才返回。后续 startup/BEGIN 由原实际 owner 按部署冻结链取得同一受管资产并在任何写入前调用，不能从任意 caller 请求带入；发现缺件或失败零写。当前 pure owner 和锁定资产可直接接受验收，实际 startup/BEGIN handler 接线另行证明。

| 固定文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| snapshot.cbor | 10434 | `bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd` |
| result_n154.cbor | 64731 | `389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b` |
| result_n155.cbor | 65075 | `a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d` |
| result_n156.cbor | 65419 | `cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8` |

从经勘误收据接受的外置实际文件复制进新路径，逐字读回。测试从原 L1250 文字值重新构造 DTO，强制运行生产编码，读回并逐字 reencode。独立 QA 重现所有精确长度／SHA、member 295/proof 49、bitmap 44、固定封套 11707。n157 为 65763 字节并由生产入口稳定拒绝。独立最大 probe 加小 n157 测试隔离 count 与字节门槛，单项只能构造受限不合格输入，正常 serializer 从不产出超限 payload。另用合法结构 n156 测试 65536 接受与 65537 拒绝。对原快照改两条时间为恰64字节、sampling peer=255、source 为57或58字节，并重算完整嵌入快照 SHA，原固定 n156 仍为 65419。主设计 HX314、322、332 已由 HX338 明确取代，其历史 154/155 正口径不参与当前判断。 [原容量约束](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1248>)

异常使用无输入材料的固定诊断。快照形状、非规范、前像分支或内外快照身份／hash 错误为 `HOST_CANCEL_CBOR_SNAPSHOT_SCHEMA_DRIFT`；31 项外层闭合／期望 discriminant／位图或 proof 对应失败为 `HOST_CANCEL_OUTCOME_CONTRACT_DRIFT`；成员单独宇宙的次序、重复或状态错误为 `SESSION_CANCEL_MEMBER_UNIVERSE_INVALID`。总 65,536 或 count156 超限优先为 `SESSION_CANCEL_CBOR_CAPACITY_ORACLE_INVALID`。容量预检的任一固定 fixture 缺失、顺序、摘要或重编码错误对其 owner 归一为 `HOST_CANCEL_CBOR_FIXTURE_DRIFT`。维护现有 S1a 独立错误 `HOST_STORE_SESSION_CLEAR_STAGE_BODY_SCHEMA_DRIFT`。测试覆盖 28/31 多余或缺失、坏 UTF-8、非最短型、负值／bool／float／tag／indefinite／尾随、数值上界、内嵌身份与 SHA splice、locator/FINALIZE/trust generation 多键、wrong bitmap index/count/fence/format、digest 重封仍拒绝。

## 真实测试签名及依赖

控制者接受唯一 test extra `PyNaCl==1.6.2`。PyPI 发布元数据为 Python>=3.8，CPython>=3.9 使用 `cffi>=2.0.0`，当前锁定 `cffi==2.1.1`、`pycparser==3.12`，可满足项目 CPython 3.11。用 `uv lock` 复用现有锁，限新增这三条及项目 test extra、其直接 marker/hash 关系，审查其他包原版本/哈希均等。已有受控平台 CI 从 common 约束装 test extra，故 lock-common 三个精确 pins；min-py311 原文固定 test 工具链版本，加入同一组三条。平台 constraints 继续引用 common，requirements.txt 公共运行段保持原样。 [PyNaCl 发布元数据](https://pypi.org/pypi/PyNaCl/1.6.2/json) [cffi 发布元数据](https://pypi.org/pypi/cffi/2.1.1/json) [pycparser 发布元数据](https://pypi.org/pypi/pycparser/3.12/json)

| CPython 3.11 平台 | PyNaCl 1.6.2 wheel SHA-256 | cffi 2.1.1 wheel SHA-256 |
| --- | --- | --- |
| macOS arm64 | universal2 `c949ea47e4206af7c8f604b8278093b674f7c79ed0d4719cc836902bf4517465` | `398aff33cee2767e3e781d2554c54bd0dff386bb437581e0d8011fde1a942ec1` |
| macOS x86_64 | 同 universal2 | `c8d2c9fd1f2d16f780d15127abb050d13d1a76c03a4bd87d7e4980e45e511e12` |
| Linux glibc x86_64 2.17+ | `22de65bb9010a725b0dac248f353bb072969c94fa8d6b1f34b87d7953cf7bbe4` | `34e261f78cb6ceaaa36f42f2613f4380d94d9c759a9c73c769ee6e0247364632` |
| Linux glibc aarch64 2.17+ | `8845c0631c0be43abdd865511c41eab235e0be69c81dc66a50911594198679b0` | `3311ed60d36f83378794e1009ac6258bafbf81f7888b4caa7b35a521e3f95813` |
| Windows x64 | `62985f233210dee6548c223301b6c25440852e13d59a8b81490203c3227c5ba0` | `42f6930c31dc7f50732c9ae793c2786c7b6b044195967bbdde40bb9be81c4cc0` |

通用 pycparser wheel `a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e`。安装以选定平台的官方 wheel 与冻结 lock 核 hash；macOS Intel 也有 upstream wheel。固定测试数据只用 [RFC 8032 §7.1 TEST 1](https://datatracker.ietf.org/doc/html/rfc8032#section-7.1) 公知 32B 测试 seed `9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60`，固定公钥 `d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a`。先实际 verify RFC 向量以证 provider 的算法，再按已冻结 snapshot 的 28 键值只换 `signer_key_id` 为小写 hex SHA-256(raw public key)，原型其他字段保留。固定 golden JSON 写 exact 27键前像 base64、带实际 signature 的 snapshot CBOR base64、raw32 public key hex、raw64 signature hex 与两者相应 SHA，独立方法 byte-match 前像后才冻结。测试从生产方法重建前像，用 `SigningKey(seed).sign(message).signature` 对照原签名字节，并用 `VerifyKey(raw_pk).verify(message, signature)` 正向核验。翻转 message/签名、错误公钥、错域/移除错误键必须 `BadSignatureError` 或先遇确切结构错误，缺 provider/不支持一律失败，禁止 mock/skip。 [官方签名 API](https://pynacl.readthedocs.io/en/latest/signing/) [官方实现](https://pynacl.readthedocs.io/en/latest/_modules/nacl/signing/)

在已绑定的 worktree 中验证 `uv lock --check`。将选定平台上述三条版本和 wheel SHA 写入外置 QA `ed25519-test-wheels.requirements.txt`，测试依赖只装到外置 `ed25519-test-overlay`。命令给 `uv pip install --target "$ED25519_TEST_OVERLAY" --python /Users/wsk/workspace/dayu-agent/.venv/bin/python --require-hashes --only-binary :all: -r "$ED25519_TEST_WHEELS"`。以 `PYTHONPATH="$PWD:$ED25519_TEST_OVERLAY" /Users/wsk/workspace/dayu-agent/.venv/bin/python -m pytest -q tests/application/test_host_cancel_serialization.py tests/application/test_host_store_v3_clear_stage_codec.py tests/application/test_host_store_v3_run_cancel_body.py` 实际验证 import origin/version。再跑所影响 A0/归档/原 9 read、显式 Pyright、Ruff，核 Git diff。系统 CLI、共享 .venv 和真实密钥均不参与。锁定分辨时发现其他包变化先恢复原 pin 后重新针对三项解析，不运行全量升级。

## 实际 owner 后续入口

- 生产 signer 必须由 launch supervisor 注入受控单一 signing capability。当前 repo 无该能力、已安装签名 trust manifest 的验证入口、签发根及授权轮换读回。下一单元由实际 supervisor 与 Host-cancel security/deployment readback registry owner冻结 signed root-owned `host_cancel_snapshot_trust_v1.json` exact wire／根验签／权限、单调 trust generation、一个 ACTIVE 和 0..4 RETIRED、授权 rotation receipt。核实历史 sampling receipt 的 id/version/hash、peer/build、PREPARE 与 lease/fence 到受信签发时 generation 的独立关联。此 generation 不在 28 键里，不能由清理 generation、sampling receipt version、当前 signer 或当前 FINALIZE fence 推断。测试依赖提供原语证据；实际运行 provider/包注册绑定按后续 owner 独立冻结并接受。该工作单由 controller 规划到实际 signer + signer generation + verifier 的全链，不建权限占位入口。 [原签名信任边界](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1294>)
- Host 真正从已核 CLOSE_PREPARE、SessionRecord、ConversationSessionDigest、真实 execution context 和 archive readback 采样一次。按原锁、0600/nofollow/pending 持久化和 ACK 读回落地 `FileHostCancelSnapshotStore` 的 exact-key API，可信 signer/历史校验在 store 和 broker 的实际边界核。Broker 使用纯 decoder、locator/hash/历史快照签名与当前 advance 权限各自查证，不访问 archive filesystem。恢复先查原 key，轮换、租约转移与 retention 仍要真实负例。真正成功只能在 14-key StageBody 原链及 COMPLETE 读回后聚合 31 项。
- 已有 9 个 compiled read，目标仍剩 6。两条 clear read 的真实 live/SEALED 链依赖 S1a codec、原 owner 注入范围以及需要时的本轮 HostCancel exact value 引用。S2 还需持久 token 跨代、截断／运行状态和确切 death 高水位，不能从快照签名推出。Reply outbox 与 outcome escrow 的四条读取继续其各自 S3/S4 源证明。本轮不改任何登记项、D10 静态叶、SQL 或生产准入，也不顺带延迟独立可验的 S3/S4。
