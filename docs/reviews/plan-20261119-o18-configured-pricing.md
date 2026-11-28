# O18 配置价格封存与精确回读实施草案

范围为合成隔离 PG16.14 内真实 `seal_model_pricing_snapshot_v1`，封存一份现有 Q25 DRAFT，按原价格全键读回。原 Q24 只提供授权账号和路由父事实。O17、Q25 草案生产、普通应用装配、O19/HOLD、B1/O20、Host、网络 provider 和真实配置均不纳入本关。控制者的物理与改名资格已落盘，专用角色锁定资格另行验收。以下新的 ABI、授权及内容编码是供独立审查的候选。

## 冻结输入

工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O18-Pricing-worktree-20261119` 干净，HEAD `4dfee46e32ab5222811d136fa75b0b3850309164`，tree `7293a009129a48a80c962dd0833072354d7a4a14`。相对路径以该工作树为基准。

| 输入 | SHA-256 |
| --- | --- |
| `/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md` L2319–2321、L2406–2407 与 HX-154 | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` |
| `dayu/investment/domain/jobs.py` | `bbd49ae86cdd115e20604af9df07b79cc329981aee1d274f14facdafc0045638` |
| `dayu/contracts/agent_canonical_json.py` | `e9c03a8fb6a14ea42587cc25f7d5456014cb815334b093d1799c386158a80f1f` |
| `dayu/investment/domain/agent_jobs.py` | `03bd07342889238dc8ea326d72e326c776bb335a18e587c73e58483121af5377` |
| `tests/integration/investment/o28_research_parent.py` | `85c63d9187dd15eeb04dddc3030a7075a910f13c17acb99c588b106f274c0a88` |
| `tests/integration/investment/test_b0_staged_complete_estimate.py` | `623de8987574c09e498283365f4bb90c5e529b201e0500f24c2a87d70a2df27e` |
| `docs/plans/shadow-execution-owner-20261114/staged-o32-complete-estimate.sql` | `68cb70108930d6c03b04176022e2990e3fe8414a979f8c2bf1ef6cfe9860b74b` |
| `../full88-native-original-schema-bootstrap-v2-parent-source-20261025/bootstrap.sql` | `9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6` |
| `../full88-P2a-sealed-profile-authoring-20261024/sealed-profile-functions.sql` | `cd3c56fa52a1289d20b26a055b662d4d85f02ea509a8fa0b417dcf8f317dddf5` |
| `../full88-P2a-sealed-profile-authoring-20261024/sealed-profile-install-descriptors.sql` | `b673500e05640bd29f6cd82adece612097fcc375c69cff5a8ef9348547402ded` |
| `../full88-P2a-C9-transition-authoring-20261024/q024-storage.sql` | `371ae50ba767365961a88bdb6826742632d044894e6431aa116812d4e9600108` |
| `tests/README.md` | `f117b288b2cfe5b304ea52f9b1dc905429466bfdfbed0db018abb3e6c90b011b` |

既有 B5 夹具直接插合成 ACTIVE Q24/SEALED Q25，并以 `_hash("pricing")` 作本地占位。O32 已有按租户、价格、PA、route、model 全键读取并校验 sealed 价格的查询。本关只复用其原生读回逻辑。Q25 原 `guard_q025_storage_v1`、`tr_q025_storage_v1` 由既有安装片段装入，按原 O32 oracle 验证 body SHA-256 `fd57655ebc6807c2b8fc240de1eee396f05dbdb5310b7ce0eb0acb1dde4675e7`、owner、`ENABLE ALWAYS`、type27 与受限 ACL。其允许 DRAFT/v0/null → SEALED/v1/非空封存的原边，只容许 state、row_version、sealed_at、pricing_snapshot_sha256 的封存字段发生变化。

物理资格探针 `../primary-o18-native-probe-r2.iunhKp/test_o18_physical.py` SHA-256 `bcb0e533f6d71e1b98726b49530318350368a38ae90859da216c5394e895e4f4`，结果 `../primary-o18-native-runner.1SWUZ3/probe-r2.log` `53425531b4758ccd0140dc5b2da4d51a22f53883da4ad123089f510236e99910`，真 PG16.14 1/1。证明原守卫合法 CAS、封存后不可改 23514、错 route FK 23503、原名 overlap 23P01 和邻接 [)、app raw DML 42501。改名回滚探针 `../primary-o18-native-rename-probe.u1H1Gu/test_o18_rename_rollback.py` `a3b586853e58f03c9e7d852c12447e954799d56db99c5e2568a3be246be53fbf`，结果 `../primary-o18-native-runner.1SWUZ3/rename-probe.log` `9abf6515909ec97c8596024c1970c2cef9e7684fde63adc0f91923f4e97d4e74`，1/1，确认同约束/索引 OID 和 filenode，回滚原状。两项只证明结构前提，业务 writer、预览授信和实际角色锁资格另验。

## 规范 `ConfiguredPricingSnapshotV1`

采用已有 C2 `CanonicalJobDocument`，schema_name 固定 `investment.configured-pricing-snapshot`，schema_version 固定 exact int 1。复用 `build_canonical_document`、严格 UTF-8 parse/re-encode 和现有 JSON 语法校验。文档为单一平面对象，正好以下 24 个键，按 ASCII 键字典序编码，紧凑分隔符，UTF-8、无 BOM/LF/额外空白。文档总长 1–4096 bytes。闭合 shape/类型必须在构造和读回时检查。

| 键 | 精确值 |
| --- | --- |
| `schema_name,schema_version` | 上述固定值，同时匹配 CanonicalJobDocument 外层元数据 |
| `tenant_id,pricing_snapshot_id,provider_billing_account_id` | 非零 exact UUID，wire 为 32 位小写 hex |
| `pricing_snapshot_version,provider_account_version` | exact int，1–2^63−1，JSON integer |
| `provider_account_digest,route_digest,config_source_sha256` | 小写 64-hex |
| `provider_code` | 与 Q24 精确相等，候选只接受 ASCII `[A-Z0-9][A-Z0-9_.-]{0,31}` |
| `logical_model,physical_model` | 原样区分大小写，与 Q25 精确相等。此合成范围使用 NFC/ASCII `[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}`，禁止空白、转义字符，禁止自动 normalize。通用现有模型合同继续独立 |
| `currency,currency_minor_exponent` | 大写 ASCII 3 字母，exact int 0–6 |
| `uncached_input_rate_per_million,cached_read_input_rate_per_million,cache_creation_input_rate_per_million,ordinary_output_rate_per_million,reasoning_rate_per_million` | exact 有限非负 Decimal 可无损放入 numeric(38,18)。wire 字符串形式 `(0\|[1-9][0-9]{0,19})\.[0-9]{18}`。拒绝指数、符号/负零、舍入和浮点 |
| `cache_creation_rate_mode,formula_version` | `INDEPENDENT` 或 `SAME_AS_UNCACHED`，后者 cache creation 值等于 uncached。formula 固定 exact int 2 |
| `effective_from_utc_us,effective_until_utc_us` | exact int 0–253402300799999999，严格 from<until，含前端点不含后端点。从有限 PostgreSQL timestamptz 作精确整数微秒换算，无 float/timezone 格式混用 |

`config_source_sha256` 是已批准的非空合成配置原始字节（≤16384 bytes）的 bare SHA-256，保留原始换行等字节，独立于价格文档编码。该哈希必须等于锁定 Q25 DRAFT 已保存的 config source 哈希。价格文档包含该独立 source 哈希，不含 `pricing_snapshot_sha256`、状态/row_version、created_at/sealed_at、凭证或原始配置 blob。Q25 `pricing_snapshot_sha256` 是整个价格文档编码的 bare SHA-256，直接供现有 `PricingKeyV1` 和 C2 `accepted_pricing_snapshot.sha256` 使用。测试 DRAFT 的 NOT NULL 该列在构造时已持真实规范 SHA，O18 独立重算确认并保留同值。不存在输入摘要覆盖旧内容或 digest 自引用。

独立纯 CPU golden 取原配置 14 bytes `synthetic=o18\n`，source SHA `162f3d7a763be9ca6d7517f4fa75090a0c8be2855144ea4e3279adad97e566c9`。租户、价格、Q24 UUID hex 依次以 01/02/03 结尾（其余为零），两 version 为 1、PA/route 摘要分别为 64 个 1 和 2，provider/模型为 `CONTROLLED`、`RESEARCH`、`NO_PROVIDER`，USD/2，5 费率按上表顺序为 1.25/0.25/1.25/2/3，模式 SAME_AS_UNCACHED、公式2、窗口 `1700000000000000..1700000060000000`。已有 Python canonical codec 输出 1138 bytes，文档 SHA `2e7f369ac22d74154b457b1ff1b25b4960df0b6074f909c618fa0cd06f1d239c`。独立写出完整期望序列，原 PG 逐字节重建后与此向量比较。拒绝任一支持字段变更、双 key、错误类型/小数精度和错误 source bytes。

## 入口、角色、锁与原子回读

- 唯一写入口精确为 `dayu_platform.seal_model_pricing_snapshot_v1(p_tenant_id uuid,p_pricing_snapshot_id uuid,p_pricing_snapshot_version bigint,p_pricing_bytes bytea,p_config_source_bytes bytea)`，`RETURNS TABLE(pricing_snapshot dayu_platform.model_pricing_snapshots,provider_code text,result_kind text)`，判别值只有 `SEALED` 与 `EXACT_REPLAY`。Adapter 用固定一次 SELECT 展开原 27 列并追加锁定 Q24 `provider_code` 和判别列，严格 29 列。从实际返回资料复建 24 键文档并核对原请求字节、持久 digest 和 seal time，再映射 `PricingKeyV1` 与 aware UTC seal time 后 COMMIT。未提交的 return 不传播。Python 内部 `PostgresConfiguredPricingStore.seal(scope: TenantScope, request: SealConfiguredPricingRequestV1) -> ConfiguredPricingSealResultV1`。request 为 exact frozen slots 值，仅含 snapshot UUID、正版本、已核 `CanonicalJobDocument` 和 owner 原配置 bytes。result 为 `pricing_key: PricingKeyV1, document: CanonicalJobDocument, sealed_at: datetime, result_kind: Literal["SEALED","EXACT_REPLAY"]`。scope 只提供受信租户，SQL 不接收哈希、seal time、role、account locator 或 mutation 最大量。
- 采用独占隔离的 `dayu_staged_o18_owner` 和 `dayu_staged_o18_executor`，均 NOLOGIN/NOINHERIT/NOSUPERUSER/NOBYPASSRLS。owner 无成员，executor 唯一成员是下述独占测试 LOGIN。owner 持有 `SECURITY DEFINER` 入口与一个 owner 私有的确定性价格编码器。两者固定 `search_path=pg_catalog,dayu_platform`、`row_security=on`，禁止 caller temp schema/非 origin；执行者只获主入口 EXECUTE 和 schema USAGE，不获基表 DML。测试使用专属受限 LOGIN，以 `INHERIT FALSE, SET TRUE, ADMIN FALSE` 仅加入 executor，从同 owning Connection `SET LOCAL ROLE`、核对角色/tenant 再执行。应用/AUDIT/SYSTEM/PUBLIC 沿用原 ACL，尤其无内部入口 EXECUTE 或新写权。普通 app 可通过原 SELECT 读自己 tenant 的实际结果。
- 独立 O18 owner 在 Q24 只取精确 tenant SELECT 及 `UPDATE(provider_billing_account_id)` 供物理行锁，给该角色单独的 `FOR ALL USING (tenant 匹配 GUC) WITH CHECK(false)`，实际 Q24 UPDATE/INSERT/DELETE 均拒绝。原角色的 ACL/RLS 和 Q24 guard 不动。Q25 同一 tenant policy 下只有 SELECT 和上述四列 UPDATE。验证 owner/app/executor/audit 等字段、锁能力、跨租户、直接 Q24/Q25 mutation 拒绝，不用 superuser 执行实测封存。专用角色未外部发布。
- 用无锁 locator 读取 Q25 的 exact PK 及其 PA 全键，锁定实际 Q24 parent `FOR SHARE`（与非键 state UPDATE 冲突），再锁 Q25 目标行 `FOR UPDATE` 后精确重查 locator。锁后用 Q24 provider_code、不可变 PA/route 和 Q25 物理字段按规范逐字段重新构造，固定 ASCII key 顺序、紧凑 JSON，数字十进制，PG 严禁 `jsonb::text` 作为 canonical 文档。对 immutable 数据、version 和 DB 数值/UTC 语义验证完成才作 candidate bytes 逐字节相等及 bare SHA 对比。用私有 SQL 编码器的 ASCII 测试向量比对原 Python codec。核对 exact source bytes digest 与 locked Q25，读取失败、缺父或任何 splice 不得探测另一键。Q24 只读锁不作实际 DML。
- exact 既有 SEALED/v1/有效 seal 时间、完整文档、哈希和 source 相同，返回原 27 列、精确父 provider_code 和 `EXACT_REPLAY`。先于 fresh ACTIVE/clock 判断，故未来 Q24 FROZEN/RETIRED 或价格时间窗口已过仍可确认原提交；仍要求同一存量 Q24 不可变身份，无追加写入、无时钟重采样。原键存在但请求内容不同为 `O18_PRICING_IDENTITY_CONFLICT`。fresh 只允许 Q24 ACTIVE、Q25 DRAFT/v0/sealed_at NULL，全部锁后取一次 `clock_timestamp`，要求有限且不早于 created_at，以及尚未达到 effective_until。允许提前封存 future 价格。随后 CAS tenant/id/version/draft0 + exact predecessor identity，更新 Q25 SEALED/v1/sealed_at，pricing_snapshot_sha256 最多赋回同一已重算值。要求 RETURNING 的所有其他列精确不变。函数基表 NULL 或形状异常统一收敛已核错误，禁止使用原 DRAFT/LOCKED metadata 伪造成功。
- 错误族固定净化后的 P0001 `O18_PRICING_INVALID`（新输入形状/证据）、`O18_PRICING_IDENTITY_CONFLICT`（同键全身份失配）、`O18_PRICING_PREDECESSOR_INVALID`（不可用父/状态/clock），以及原 exclusion `23P01` 且确切 `diag.constraint_name='ex_model_pricing_snapshots_effective'`。Adapter 分别映射为 `ConfiguredPricingInputError`、`ConfiguredPricingIdentityConflictError`、`ConfiguredPricingPredecessorError` 和 `ConfiguredPricingWindowConflictError`，其余净化为 `ConfiguredPricingRepositoryError`，无自动 retry、同键可使用持有的原 request 重试。COMMIT 未知时先独立读已持久全键再决定重调，原请求或 scope 漂移不得返回旧结果。

## HX-154 目录准入及真实测试

归档物理名称是 `ex_model_pricing_effective_window`，正式 HX-154 名称是 `ex_model_pricing_snapshots_effective`。在候选隔离库同安装事务内确认仅有原名、无候选名/同义兄弟。按从冻结原 DDL 独立取得的 PG16.14 预期值，比对 `pg_get_constraintdef(oid,false)` 原 UTF-8 SHA-256 `f30f4ce7abd094bcf4b167fa29c8775b1b684fba896ea1cf75547ff993cc81db`（保持原探针 search_path）、原不可延迟 GiST、确切 tenant/PA id/version/account digest/route/双 model、[) range、opclass/collation/operator 与 SEALED predicate。只有整个形状逐字相符才执行 metadata-only `ALTER TABLE dayu_platform.model_pricing_snapshots RENAME CONSTRAINT ex_model_pricing_effective_window TO ex_model_pricing_snapshots_effective`。事务内复核约束/索引 OID 不变、所有实质 catalog 字段不变，仅允许随约束发生的 backing index 对应命名变化。失败整批回滚，禁止 Drop/Recreate、放宽约束/guard/RLS 或修改归档。当前物理资格若无法证实期望形状，候选停在安装前。规范必需的有限费率、cache mode equality、有限且严格窗口、seal 一致性由真写入检查；不把归档现有 CHECK 的范围提升为已验证的正式目录。

使用新合成 isolated PG16.14 fixture，按原 bootstrap/guard pin 安装，先 seed Q24 ACTIVE 与 Q25 DRAFT，所有 SEALED 结果只能由真实 O18。围绕独立 REPEATABLE READ READ ONLY 全行快照验证下列门槛。

1. 真实受限 executor adapter 一次 root COMMIT，耗用同一物理 driver。故障定位为原 driver 完成 COMMIT 后关闭 backend、抛客户端异常。独立实际 app 用全键读出同一 Q25，复算既有 `PricingKeyV1` 和 canonical bytes。新 backend 同请求只复用原 seal 时间与全行，后继变动 Q24 状态或时间界限后仍保同证据。配套 O32 的既有 `_PRICING` 查询应在装配确切 Q29 键时读到同一 seal。Q24、其余 tenant 和其他所有关系均无 O18 写入。
2. 用合法但不同 source、route、PA version/id/digest、模型、currency 或任一费率做同键拼接，结果精确冲突、快照零变。另验租户/GUC 跨界、空/反向窗口、允许非空 future 区间提前封存、fresh 非 ACTIVE/已过期，原属性/guard drift、物理 privilege 拒绝。通过独立连接保持原 Q24 非键状态写锁，验证实际 O18 等待该行，在对手提交 FROZEN 后拒绝首次封存。没有用原 O17 的业务接口宣称已上线。
3. 同一 exact 覆盖维度的两个独立合法 DRAFT 允许存在；两个实际后端争抢封存时保留首事务到真实阻塞被观测。一次提交后输家按已钉 `23P01` 名称拒绝，完整留 DRAFT，紧邻 [) 可分别封存。不同 route/模型正例验证隔离维度确实参与排斥。同键竞争还须证明唯一 seal 和等值 readback。使用只在测试中装配的可辨认中止或 commit fault 核对写前后无残留及原业务、ACL/触发器完整性。

允许范围仅 `dayu/investment/domain/configured_pricing.py`、`dayu/investment/storage/postgres_configured_pricing.py`、`docs/plans/shadow-execution-owner-20261114/staged-o18-model-pricing-seal.sql`、`tests/investment/test_configured_pricing.py`、`tests/integration/investment/test_b0_staged_o18_configured_pricing.py` 和通过后同步的 `tests/README.md`。既有 C2 codec、原迁移、原 guard/source、B5 consumer 与其它工作树不改。独立复审先核原生前驱回执、元数据改名、精确 ABI、golden、两 role 的锁/ACL 与无 B1/O19/生产接缝，开放 H/M/L 为 0/0/0 后才授权合成实现。

# O18 封存返回、DRAFT 摘要与角色权限补充

本补充以原冻结 [O18 计划](plan-20261119.md) SHA-256 `423c002bae4c528c9050c64bf36f6fcce4d3d487d35e4e2e4073aaf3f83f81f9` 为前驱。下文替代原计划中 27/29 列、预存价格摘要相等、Q24 UPDATE 列和直接角色写入断言。候选基线仍为干净的 `4dfee46e32ab5222811d136fa75b0b3850309164`、tree `7293a009129a48a80c962dd0833072354d7a4a14`。

## 返回合同

入口、参数和 PG 复合类型 ABI 保持原计划所列 `dayu_platform.seal_model_pricing_snapshot_v1(uuid,uuid,bigint,bytea,bytea) RETURNS TABLE(pricing_snapshot dayu_platform.model_pricing_snapshots,provider_code text,result_kind text)`。适配器用单条固定 SELECT，按下表显式展开、投影并检查 exact 28 列。前 26 列是 Q25 原表物理顺序，来源为 [原 bootstrap.sql](../../full88-native-original-schema-bootstrap-v2-parent-source-20261025/bootstrap.sql#L3798) SHA-256 `9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6`。列 27 来自已锁且全键匹配的 Q24。列 28 是本调用的返回判别值。成功时 28 列全部非空。

| 序号 | 精确返回列名 | PostgreSQL 类型 |
| --- | --- | --- |
| 1 | `tenant_id` | `uuid` |
| 2 | `pricing_snapshot_id` | `uuid` |
| 3 | `pricing_snapshot_version` | `bigint` |
| 4 | `pricing_snapshot_sha256` | `char(64)` |
| 5 | `provider_billing_account_id` | `uuid` |
| 6 | `provider_account_version` | `bigint` |
| 7 | `provider_account_digest` | `char(64)` |
| 8 | `route_digest` | `char(64)` |
| 9 | `logical_model` | `varchar(96)` |
| 10 | `physical_model` | `varchar(96)` |
| 11 | `currency` | `char(3)` |
| 12 | `currency_minor_exponent` | `smallint` |
| 13 | `uncached_input_rate_per_million` | `numeric(38,18)` |
| 14 | `cached_read_input_rate_per_million` | `numeric(38,18)` |
| 15 | `cache_creation_input_rate_per_million` | `numeric(38,18)` |
| 16 | `cache_creation_rate_mode` | `varchar(24)` |
| 17 | `ordinary_output_rate_per_million` | `numeric(38,18)` |
| 18 | `reasoning_rate_per_million` | `numeric(38,18)` |
| 19 | `formula_version` | `integer` |
| 20 | `effective_from` | `timestamptz` |
| 21 | `effective_until` | `timestamptz` |
| 22 | `config_source_sha256` | `char(64)` |
| 23 | `state` | `varchar(8)` |
| 24 | `row_version` | `bigint` |
| 25 | `created_at` | `timestamptz` |
| 26 | `sealed_at` | `timestamptz` |
| 27 | `provider_code` | `text` |
| 28 | `result_kind` | `text` |

Q25 物理列 26 可空。两个成功分支均要求 `state='SEALED'`、`row_version=1`、有限且带时区的 `sealed_at`，并转换为 UTC。`SEALED` 来自本次真实 UPDATE RETURNING。`EXACT_REPLAY` 返回已持久原行和原封存时间，零写入。保持原计划的 24 键内容文档，按返回行及父 provider_code 重建并逐字节核对，不从物理列名推导规范键。

## DRAFT 摘要与封存 CAS

首次封存验证锁后全身份、Q25 原配置摘要与所提供的原始配置字节、从 Q24/Q25 重建的规范字节及请求逐字节相等。DRAFT 原 `pricing_snapshot_sha256` 只要求是原护栏认可的小写 64-hex，并作为锁后精确前镜像参与 CAS。CAS 将 `pricing_snapshot_sha256` 写为已验证规范价格字节的独立 bare SHA-256，同时写入 `state`、`row_version`、`sealed_at`。其余 22 列逐列等于锁定前镜像。接受原摘要与最终摘要相同或不同的合法 DRAFT。native 正例必须从不同的合法 DRAFT 摘要出发，核对提交/ACK 回读得到最终 SHA，并保留独立 `config_source_sha256`。SEALED 重放仍要求存量摘要等于重新计算的最终 SHA，保留同键不同内容拒绝。

## 实际权限与 Q24 锁

- `dayu_staged_o18_owner` 的 NOLOGIN、NOINHERIT、NOSUPERUSER、NOBYPASSRLS、NOCREATEROLE、NOCREATEDB、NOREPLICATION 均逐项验证。验证 `pg_auth_members` 无该角色的 member 或 roleid 记录。owner 可在实际租户策略和原 Q25 ALWAYS guard 约束下完成合法封存。Q25 只授适配所需 SELECT 及上述四列 UPDATE。原 guard 仍禁止其它列改动、非法跃迁和已封存改写。原生正例通过受限 LOGIN → executor → 私有 SECURITY DEFINER 执行。管理员在隔离角色资格探针中显式假设 owner 后，合法 Q25 四列 CAS 属于该角色的预期权限。
- Q24 owner 列级 SELECT 精确覆盖 `tenant_id,provider_billing_account_id,provider_account_version,provider_account_digest,route_digest,provider_code,state,row_version`。只授 `UPDATE(row_version)` 以满足 `FOR SHARE` 的列 ACL。独立 SELECT policy 使用 exact tenant predicate，独立 UPDATE policy 的 USING 相同且 `WITH CHECK(false)`，保证 owner 在 Q24 取得真实行锁，实际 UPDATE 被 RLS 拒绝。INSERT/DELETE/TRUNCATE 没有授权。精确检查凭证和其它列未获读取权限。保留原 Q24 状态写者及 ACL/RLS。
- 真 PG16.14 的 Q24 隔离探针已通过 1/1。探针的 SELECT 集是上述八列去掉 provider_code，证明 exact PA tuple 的 `FOR SHARE`、`UPDATE(row_version)` 的 RLS 拒绝、其它原始写/未授权读取拒绝，以及真非键状态更新等待同一个 tuple。实现验收还需检查新增的单列 provider_code 投影，实际 O18 入口的阻塞及关闭后的状态拒绝。探针 [源码](../primary-o18-parent-lock-probe.bPgzb0/test_q24_lock_only.py) SHA-256 `da0c47a827198c54110f46d215aadf336eeea44669302b86b2c22b213dac1212`， [结果](../primary-o18-native-runner.1SWUZ3/q24-lock-probe.log) SHA-256 `e441dc22ae1aa035fbcd279e227ec6c13d6a29a9923fb2606b2c90e2ce7b221c`。
- 独立验证 executor、原 app、AUDIT、SYSTEM 及代表 PUBLIC 的无额外授权角色直接写 Q25 被拒，按原各角色权限验证 Q24，保留原 Q24 授权角色的合法操作。executor 仅有受限 schema USAGE 和主函数 EXECUTE。app/AUDIT/SYSTEM/PUBLIC 没有主函数或编码器 EXECUTE 或 owner 角色成员关系。专用 LOGIN 只有原计划所列 executor membership，直接写 Q24/Q25 及 `SET ROLE dayu_staged_o18_owner` 均拒绝。逐项复核既有角色的目录 ACL 与原读回能力。

# O18 租户授权、原护栏与规范字节补充

本补充接续冻结的 [主计划](plan-20261119.md) SHA-256 423c002bae4c528c9050c64bf36f6fcce4d3d487d35e4e2e4073aaf3f83f81f9 和 [封存 ABI/owner 补充](seal-abi-and-owner-supplement-20261119.md) SHA-256 339e59b3ada8f52a7da70fa4980c26bace51f5c4de73c0f3e8d263f3dcd902b9。替代其中的单一测试 LOGIN、标识符 slug、字节错误分类、封存时间检查和未知 COMMIT 回读步骤。候选仍是干净隔离 HEAD `4dfee46e32ab5222811d136fa75b0b3850309164`、tree `7293a009129a48a80c962dd0833072354d7a4a14`，沿用原允许写入范围。26+2 返回 ABI、24 键规范结构及独立配置摘要保持前述合同。

## Q24 原护栏准入

封存安装前，在合成 PG16.14 夹具按冻结原归档装入 Q24 guard，并验证其真实目录。使用 [q024-storage.sql](../../full88-P2a-C9-transition-authoring-20261024/q024-storage.sql) SHA-256 `371ae50ba767365961a88bdb6826742632d044894e6431aa116812d4e9600108` 原 SQL，以及 [C9 ordinal 24 安装描述](../../full88-P2a-C9-transition-authoring-20261024/c9_fragments_internal.py) SHA-256 `b0fa3a5bb6ed6855c85454e518a639b0f4a497f33de896f6295d1e2ef2293bb1` 的 owner/ACL/trigger 配置。直接执行归档 SQL 时 `pg_proc.prosrc` 必须是包含两端换行的 5110 字节 UTF-8，SHA-256 `d5edc0728c41cbe9cb173b3b5aecd1e34a39f16098701f431df7ae23e24a4347`。归档 descriptor 的 canonical body 只去单个前导 LF，其 SHA-256 为 `13442a18ac96ef82434401fffd070d8c572676254e05bae33f01fa19a10b03e0`。验收固定前述原 SQL 安装路径和对应 raw `prosrc`，以 descriptor 独立校验语义目录。

`guard_q024_storage_v1() RETURNS trigger` 由 `dayu_platform_function_owner` 持有，PL/pgSQL、SECURITY DEFINER、VOLATILE、PARALLEL UNSAFE、CALLED ON NULL INPUT、非 LEAKPROOF，固定 `search_path=pg_catalog, dayu_platform` 和 `row_security=on`，有效 EXECUTE 仅原函数 owner。唯一指定 guard trigger `tr_q024_storage_v1` 绑定原 `dayu_platform.provider_billing_accounts`、同函数 OID、非内部、BEFORE ROW UPDATE OR DELETE、type 27、原 enabled `O`、无 WHEN/更新列过滤/transition tables/延迟。保持原 owner/schema/ACL 和 Q24 约束及 ACTIVE 索引，O18 入口要求 `session_replication_role='origin'`，以使此原护栏实际生效。缺失或漂移在安装时整批拒绝，随后验证 O18 未变动这组目录。原生验收用受保护的合成夹具维护连接，验证即使一并提出合法跃迁，改 provider_code 仍由原 guard 拒绝。再用独立后端实际持有 O18 行锁，验证同一个 Q24 tuple 的合法 ACTIVE→FROZEN 非键 CAS 等待，原锁事务提交后 CAS 完成。分别断言原 guard 的 23514 和 O18 owner 实际改 Q24 被 RLS 拒绝的 42501。

## 认证租户

只有隔离合成 provisioner 为指定非零租户创建 `dayu_staged_o18_exec_<tenant UUID 32-lowerhex>` 实际 PostgreSQL LOGIN。每个该 LOGIN 为 NOINHERIT、NOSUPERUSER、NOBYPASSRLS、NOCREATEDB、NOCREATEROLE、NOREPLICATION，唯一成员关系指向 `dayu_staged_o18_executor`，`INHERIT FALSE, SET TRUE, ADMIN FALSE`，无 O18 owner 或其它角色成员关系、无直接 Q24/Q25 读写或函数权限。只有受保护的合成 provisioner 能创建或更改这些角色及其 membership。夹具建立两个独立非零租户、固定 LOGIN 和实际对侧 DRAFT 才能证明交叉拒绝。专用 executor 仍为 NOLOGIN，只有受限 USAGE 与主入口 EXECUTE。O18 owner 无角色成员关系，新角色仅存在于隔离夹具。

适配器拥有一次根事务，在相同 Connection 上验证已认证 LOGIN，`SET LOCAL ROLE dayu_staged_o18_executor` 后验证有效角色，再使用同一事务的 tenant GUC。SECURITY DEFINER 内部在触碰 Q24/Q25 前，用 `session_user` 的真实登录角色和精确 membership 检查认证身份。LOGIN 名的 UUID 必须与非零 `p_tenant_id` 对应，当前 `app.tenant_id` 必须逐字节等于该 UUID 的标准小写连字符表示。大小写、改名、前缀碰撞、缺 GUC、角色目录 OID 关联或 membership 失配均拒绝。角色/GUC/参数不同租户拒绝净化为 `42501 / O18_PRICING_NOT_AUTHORIZED`，无行探测。受限真实 LOGIN A 即便在同一事务把 GUC 和参数同时设成真实租户 B，也必须被拒。受保护管理员用于装夹具、查快照或注入故障。管理员假设角色的探针标为目录/权限或故障证据，实际业务成功、跨租户拒绝和 ACK 重放均经过真实受限 LOGIN。

## 规范文本、错误与时间

- Q24 `provider_code` 允许 1–32 个 Unicode 字符，Q25 `logical_model`、`physical_model` 各允许 1–96 个。要求非空、严格 UTF-8、已是 NFC、无 NUL，按原 PostgreSQL varchar 字符数限制和文档总字节限制分别验证。保留精确大小写和可表示字节，比较时按 UTF-8 字节相等。不会修正 NFC、大小写或转义形式。保留已有 `openai` 小写及 Unicode 模型标识。整个价格文档为原合同 1–4096 字节。受批准配置输入仍是独立的 1–16384 字节不透明 bytea。
- PG 确定性重建沿用主计划精确 24 键的显式、固定字典序和紧凑分隔。每个已验证的 typed text 值单独以 `pg_catalog.to_json(text)::text` 产生 JSON 字符串词元，原 numeric 与时间类型先转换为原合同的精确费率串或整数。整份文档按 UTF-8 得到 bytea，逐字节等于 C2 canonical codec 的 `ensure_ascii=False` 规范结果。禁止 `jsonb::text`、调用者 JSON 规范化和对未知键的任意重序。实际 lower native golden 在真实 Q24/Q25 和受限 LOGIN 上覆盖 `openai`、原样 NFC 非 ASCII、字面双引号及反斜杠，并独立比较完整 C2 bytes/SHA。原纯 CPU golden 为 1138 字节。独立 CPU 变体的 provider 为 `openai`，logical 为 `组合"基准`，physical 为 `影子\路由`，后两值分别包含一个字面双引号和反斜杠。三种 Python 编码得同一 1143 字节和 SHA-256 `e0f2b0cc5c030b7f5232d2a89570a1af196f6d131308b1064118562fb2a396d9`。见 [CPU oracle](../primary-o18-canonical-oracle.SzuKgI/canonical-oracle.log) SHA-256 `c6d853f91d8b3e9c53c0dafb06a3373824a69591fb9d1fa1ba6587c11e86bd75`。Unicode 转义替代、分解 Unicode、额外/重复键或者非规范空白不接受。
- Python 入口在打开会话前校验 exact request/scope/规范文档类型、闭合 24 键、值语义、C2 parse/re-encode、两段字节大小和 locator 一致性。SQL lower 无论调用方均先验证非空、locator 类型/取值（含非零 tenant）和两段大小，价格段必须可按严格 UTF-8 解码，输入无效用 `P0001 / O18_PRICING_INVALID`。SQL 无需解析调用者 JSON。对既有 key，任意已通过这些基本检查但与实际锁行重建不一致的价格字节或不同 config source 摘要，使用 `P0001 / O18_PRICING_IDENTITY_CONFLICT`。因此 bounded UTF-8 非 JSON、JSON 非对象、重复键和任何非规范序列亦无法由 lower 接受。普通业务入口会更早按 Python 预检拒绝非规范文档。锁行缺失、状态/时间无效、已封存行存量最终摘要不等于重建摘要属于 `O18_PRICING_PREDECESSOR_INVALID`，无成功投影。DRAFT 合法 provisional SHA 的前镜像 CAS 保持上一补充。
- SQL 在首次和重放返回前检查 `effective_from/effective_until/created_at/sealed_at` 均为有限时间且 UTC 年 0001–9999 可由 Python datetime 精确表示。窗口仍按主计划非负 Unix 微秒规则及 `effective_from < effective_until`。fresh 在两行锁和身份校验后采样一次，验证 `created_at <= sealed_at < effective_until` 后 CAS。SEALED exact replay 对存量封存时间执行同样关系检查，并且仅验证历史时点，不读取当前时钟或要求当前父 ACTIVE。允许合法 future 窗口提前封存以及窗口已过、父已 FROZEN/RETIRED 的 exact 历史回读。适配器以 UTC 时区解码原投影并复核上述时间关系。原生增加无限和超出 Python 年界、封存早于创建或等于 until 的固定拒绝点，验证无半写。
- owning root COMMIT 确认后才返回成功。若 driver 导致提交结果不可确定，抛净化 `ConfiguredPricingCommitUnknownError`（现有计划 `ConfiguredPricingRepositoryError` 的子类），保留同租户、同 key、同请求的安全重试语义。库内零自动重试。调用者之后可在新连接用原请求直达 exact replay 或在原事务已经回滚时完成唯一首次写入。独立 app 全键读回是 ACK 测试中的持久化证据，无额外调用者步骤。

合成 PG16.14 [物理资格回执](../primary-o18-native-runner.1SWUZ3/physical-qualification-receipt-20261119.json) SHA-256 `0d7b2b450ff1bffb0a99b583099c6dad98fdd5f33e77d87d2deb7a99bdd93bbd` 记录三项通过和资源清理，包括原 Q25 护栏/ACL、回滚的约束元数据改名及 Q24 lock-only 角色探针。该锁探针验证行锁、对手等待和直接写入拒绝。Q24 原护栏的归档证据为上述静态 pin，完整 coinstall、认证 LOGIN、PG/Python Unicode 字节一致性、提交故障及实际封存仍待候选原生验收。
