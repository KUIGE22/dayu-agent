# Q60 R3：O15 委托回执表装配裁定

## 1. 问题陈述

本裁定只读源码、策略与原字节，写入本文，不实施安装。漏装动机成立：v4 未收录 O15 资产的 step、source_pin 或 source_byte_order；但“a029:s0001 必在 CREATE FUNCTION 时失败”证据不足。消费者在 `brief-pending-checkpoint-observation.sql:108–109` 先用 `to_regclass` 判存在再查询表；应区分函数创建、分支运行与完整业务验收，首次失败必须实测。

本文路径缩写均指仓库内真实文件：

- `P`：`docs/plans/q60-formal-20261125/creation-policy-v4.json`。
- `S`：`docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql`。
- `B`：`../full88-native-original-schema-bootstrap-v2-parent-source-20261025/p1.sql`。
- `H`：`../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql`。
- `C`：`docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql`。

静态实读 P 为 **6916 steps / 256 source_pins / 140 source_byte_order 键**；全文件 SHA-256 为 `bfb97b2c46dbf8e1c46a1465e74426fa8343f3cd97bb90f13e0855cff2625f63`。所有位置均一基；JSON 行号与步骤位置是两种口径。v4 生成器 `utils/check_q60_creation_policy_v4.py:218–235` 明确保留 O15 的 `ddl_not_in_scope` 排除项。因此本裁定是下一派生层的范围扩展，不修改 v4。

S 全文件 12842 字节，SHA-256 为 `51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4`。任务书的 **2–179 并非完整文件块**：S:179 的 GRANT 到 **:180** 才结束。严格截至 :179 的 `[85,12807)` 留下未完成语句，不能执行；完整业务块应为 S:2–180 `[85,12841)`，SHA-256 `17e9e90ddfacead5510ea86b579ac37302403e8ea9ea0d8898823e0591a3a488`。

### 表块逐语句原字节

以下区间全部为从文件起点计数的 UTF-8 字节，左闭右开，不含末尾换行；前缀为切片 SHA-256 的前 16 位。只选原文，不拼接、不改 SQL。

| 序号 | S 行号 | 类别及对象动作 | 字节区间 | SHA-256 前缀 |
| --- | --- | --- | --- | --- |
| T1 | 2–20 | CREATE TABLE，含两个复合列、PK、两个 FK | `[85,1152)` | `3a47be4719f3df53` |
| T2 | 21 | ALTER TABLE ENABLE RLS | `[1153,1247)` | `25a80732187f74a2` |
| T3 | 22 | ALTER TABLE FORCE RLS | `[1248,1341)` | `c153c9614ae49198` |
| T4 | 23–25 | CREATE POLICY，function_owner 的租户 USING/WITH CHECK | `[1342,1616)` | `38aff7d2a20cfbb8` |
| T5 | 26–27 | REVOKE ALL，PUBLIC 与四个命名角色 | `[1617,1796)` | `c184261bfa7a5bc8` |
| T6 | 28 | GRANT SELECT,INSERT TO function_owner | `[1797,1908)` | `454dd7e07e366be3` |
| T7 | 29–31 | CREATE ROW trigger，UPDATE/DELETE 不可变保护 | `[1909,2118)` | `60dd635e3f1a8f3a` |
| T8 | 32–34 | CREATE STATEMENT trigger，TRUNCATE 不可变保护 | `[2119,2328)` | `1a2f92645c0d989b` |
| T9 | 35 | ALTER TABLE ENABLE ALWAYS，no_change | `[2329,2454)` | `14483521b4809d70` |
| T10 | 36 | ALTER TABLE ENABLE ALWAYS，no_truncate | `[2455,2582)` | `a216ce70c94115b3` |

完整表块 S:2–36 是 `[85,2582)`，SHA-256 `aec221f01483046d0298143b86e262c85185bdaf6cfa2f05cf63168b6807f9a4`。**可以作为一个原字节来源资产登记，但不等于可以作为一个现成可执行 step**：它含十条语句、多种对象和中间权限状态。现行模板逐切片调用 describe 并组装对象契约（`utils/check_q60_creation_policy_v4.py:76–116`；`utils/check_q60_creation_policy_v3.py:227–279`）。若坚持单 step，须另证多语句执行、逐语句目录检查和首次失败定位能力，当前不能认定已支持。推荐一个来源 pin、十条语句 step。

### 表层依赖与实际承载者

| 依赖 | v4 承载 step / 一基位置 | P 行号 | 原字节依据 | 是否早于旧消费者 6160 |
| --- | --- | ---: | --- | --- |
| schema dayu_shadow_execution | a017:s0001 / 6157 | 6446 | H `[0,281)`，含 AUTHORIZATION function_owner | 是 |
| schema PUBLIC REVOKE 完成 | a017:s0002 / 6158 | 6447 | H `[281,337)` | 是 |
| unit_arm_continuation_checkpoints 的复合行类型 | a015:p0050 / 120 | 409 | B `[68048,71220)` CREATE TABLE，行类型由表创建提供，并非另一个独立 CREATE TYPE | 是 |
| shadow_settlement_obligations 父表 | a015:p0023 / 91 | 380 | B `[26158,30330)` | 是 |
| 上述 FK 所需唯一性 | a015:p0454 / 561 | 850 | B `[242560,242828)`，pk_shadow_settlement_obligations，PRIMARY KEY (tenant_id,obligation_id) NOT DEFERRABLE | 是 |
| settlement_job_request_receipts 父表及被引用列 | a015:p0079 / 154 | 443 | B `[130359,131449)`，包含请求身份与 receipt 三列 | 是 |
| 六列 FK 所需精确唯一键 | a015:p1883 / 1990 | 2279 | B `[758988,759361)`，uq_settlement_job_request_authority，六列顺序与 S:16–19 相同，NOT DEFERRABLE | 是 |
| _immutable_request_v1() 创建 | a017:s0016 / 6492 | 6781 | H `[5160,5508)` CREATE FUNCTION RETURNS trigger | **否** |
| 上述函数 OWNER 转移完成 | a017:s0017 / 6493 | 6782 | H `[5508,5608)` ALTER FUNCTION OWNER TO function_owner | **否** |
| dayu_platform_function_owner | 策略内无已定位的创建 step / 无位置 | P:6–8 为相关 authority source pins，非执行步骤 | `dayu/investment/storage/migrations/_migration_authority_roles.py:16` 定义角色名；`dayu/investment/storage/migrations/_f0_upgrade_ddl.py:70–95` 的 apply_f0_upgrade_ddl 在 :88–92 检查缺席、动态 CREATE ROLE、COMMENT 并读取目录 | 外部前置，需实测 completed 及身份 |

不能拿别的唯一键替代六列 authority 键：P:2273 的 a015:p1877（位置1984）只有三列 receipt PK，P:2278 的 a015:p1882（位置1989）只有三列 request identity UNIQUE。它们均不足以证明 S:16–19 的完整引用目标，须显式依赖 p1883。

角色核查同时检查了步骤对象字段与全部 original_byte_selector 中的字面量 CREATE ROLE，未定位 function_owner 的创建；动态创建来源是上述 F0 代码，而非可凭名字推导的 a015 或 a017 step。Q60 以 `external:original-0010-real-I-and-M3-0009` 接受该真实前沿。app/audit 的原始角色定义见 `dayu/investment/storage/migrations/versions/0001_platform_foundation.py:103–109`；system_executor 与 function_owner 同由 F0 动态创建。S:26–28 的四角色均须由真实前沿供给，不能仅以 authority_source_pins 的存在声称执行完成。

### delegate 函数是否纳入

**本轮不纳入 S:38–180 的 delegate_settlement_continuation_v1。** P 无其创建 step，v4 生成器 :223、235 也明确未闭合 writer。其 CREATE 为 S:38–175 `[2584,12410)`，OWNER 为 :176 `[12411,12535)`，REVOKE 为 :177–178 `[12536,12710)`，完整 GRANT 为 :179–180 `[12711,12841)`；是另四条语句，不是一个表附属语句。

理由来自直接正文：S:57、61、81 调用 assert_system、lock_confirmation、gen0_readback；:95、138、148 调用 normal_settlement hash；:74、109 读取 job_runs/shadow_fills；:157–168 更新 checkpoint 并写入新表。这扩张到业务锁、权限、状态转移和重放契约。仅表装配不能证明这些依赖和写权限闭合。

已定位函数生产者可作为另案起点：a134:s0001（4171，confirmation SQL `[0,1657)`）、a134:s0007（4177，`[11113,16068)`）、a134:s0008（6453，`[16068,18326)`）；其 owner 步分别 a134:s0011（6456，`[28053,28156)`）、s0017（6462，`[29015,29207)`）、s0018（6463，`[29207,29318)`），来源均为 `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-confirmation.sql`。hash 创建为 a000:s1869（6124），来源 `../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql` `[2755169,2802675)`，owner 为 s1870（6125，`[2802675,2802834)`）。这些是局部生产者定位，job_runs 的正式供给、完整传递依赖与写权限仍需复核，不能冒称整文件方案已可安装。

## 2. 可选方案

“资产”须区分原文件 pin、逻辑分组、可执行 step。下面所有可接受原文方案只新增 S 一个 source_pin、一个 source_byte_order 路径键；切片数量不改变路径键数（`utils/check_q60_creation_policy_v3.py:475–489`）。不制作新 SQL 文件。

### (a) 整文件业务块作为单资产、单 step

按任务书字面取 S:2–179 不成立，未完成最后 GRANT，不能接受。修正为 S:2–180 后，条件计数为 **+1 step / +1 pin / +1 byte_order 键**，总计6917 / 257 / 141；若按现行逐语句方式，则为 **+14 steps**，总计6930 / 257 / 141。

拟以旧 a029:s0001 前为排序优先级锚点，整块必须等待本节(b)所列八个前驱，再额外依赖 delegate 的全部类型、表、函数创建/owner 与权限完成者；至少须覆盖 a015:p0077（obligation_events）、a015:p0048（shadow_fills）、a134:s0001/s0007/s0008、a134:s0011/s0017/s0018、a000:s1869/s1870 和 job_runs 的正式生产者或真实外部前沿。消费者 requires 新块完成；若拆14步，后四步依序等待 T10 及上述业务依赖，OWNER/ACL 顺次完成后才能释放消费者。不能只补 schema 一条边。

由于 job_runs 及完整业务闭包和单块 handler 尚未证明，本方案**没有已确认的可执行插入位置及位置变动数，需复核**；也不能直接沿用(b)的757。它扩张 writer 范围，不推荐。

### (b) 仅表块一个来源资产，十条语句 step，函数另案（推荐）

新增十步分别对应 T1…T10；以下 T 编号只是本文提案别名，不占用正式 ID。实施时须检查新 ID 无碰撞，不重编号既有 ID。

为固定可复算模型，T1 显式 requires 以下八个前驱：

1. `external:original-0010-real-I-and-M3-0009`，涵盖原角色、语言及真实安装前沿。
2. `a017:s0002`，传递包含 schema 创建及 PUBLIC REVOKE。
3. `a015:p0050`，复合行类型。
4. `a015:p0023`，obligations 父表。
5. `a015:p0454`，obligations 精确 PK。
6. `a015:p0079`，request_receipts 父表及列。
7. `a015:p1883`，request_receipts 精确六列 UNIQUE。
8. `a017:s0017`，传递包含 immutable 函数创建及 owner 完成。

T2…T10 各 requires 紧邻前一新步；a029:s0001 **保留全部原 requires，再加 T10**。这共新增 **18条 requires 边**（8+9+1），修改一个旧 step 的 requires。该模型保守地让建表也等待触发器函数 owner 完成，换取连续原字节链及无保护窗口；不是声称 CREATE TABLE 自身立即绑定触发函数。涉及角色的策略/ACL 经 T1 的外部前沿传递约束；两个 CREATE TRIGGER 经 T1/T6 传递等待 s0016/s0017。所有旧边原样保留。

计数 **+10 steps / +1 pin / +1 byte_order 键**，总计 **6926 / 257 / 141**。新字节序 ordered_steps 为 T1…T10，按上表偏移递增、非重叠，重新计算 source_order_sha256；全文 pin 包含未选用的函数字节，不代表后四条已纳入执行。

若将(b)理解为表块单 step，条件计数为+1/+1/+1，requires 为上述八项，消费者加该块完成边；同样存在多语句 handler 未证明问题，不能借“资产”二字当成已可执行方案。

### (c) 建表 / RLS+策略 / ACL / 触发器四层资产

四个连续原文层分别是：L1 S:2–20 `[85,1152)`；L2 :21–25 `[1153,1616)`；L3 :26–28 `[1617,1908)`；L4 :29–36 `[1909,2582)`。后三区间 SHA-256 前缀分别为 `7c8c226a717bdda2`、`d22c729adb43a07a`、`b93480d15346828c`。保持同一 S 来源，不把四层复制成四文件。

若每层单 step，条件计数 **+4 steps / +1 pin / +1 byte_order 键**，总计6920 / 257 / 141；L1 requires (b)的八个前驱，L2→L1、L3→L2、L4→L3，消费者→L4，共新增12边。以同样的旧消费者前锚点及稳定拓扑策略，条件推演为 L1…L4 在6487…6490，消费者6491，旧步骤757条绝对位置变化、334条旧序号变化。L2/L3/L4仍是多语句 step，须证明其 handler 支持。

若四层只是逻辑分组、每条语句仍各一步，则 **+10/+1/+1**，边和插入结果采用(b)，没有额外 pin 或额外路径键。可用四层帮助审阅，但不为它新造执行抽象。若把建表/RLS/ACL留在旧6160前、触发器拖到6493后，则不满足消费者等待完整表保护链的要求，不采用。

## 3. 影响面

### 推荐方案的具体拓扑推演

原 v4 的 a028:s0002 在6159，a029:s0001在6160，而 immutable 创建/owner 在6492/6493；这些值可直接在 P:6448–6449、6781–6782核对。**不改变既有顺序、仅在固定位置6159与6160之间塞入完整表块，不可能同时满足触发器前驱。**“早于 a029:s0001（6160）”必须指早于该消费者 ID，6160只是它的旧位置，不能要求新结果仍占6160。

本文采用可复算的确定模型：读取 P.steps；把 T1…T10 暂列旧 a029:s0001 前；仅补(b)的18边；保留其余全部边；使用候选列表位置为优先级的稳定 Kahn 拓扑排序（与 v4 生成器 `utils/check_q60_creation_policy_v4.py:134–159` 同类算法）。外部前沿是图内现有节点，不能静默删除原边。仅内存计算，不写 JSON、不导入安装器。

结果为完整6926节点、无环：

| 对象 | v4 位置 | 提议排序后位置 |
| --- | ---: | ---: |
| a017:s0001 / s0002 | 6157 / 6158 | 6157 / 6158 |
| a028:s0002 | 6159 | 6159 |
| a017:s0016 / s0017 | 6492 / 6493 | 6485 / 6486 |
| T1…T10 | 不存在 | 6487…6496 |
| a029:s0001 | 6160 | 6497 |

因此插入点晚于 schema、其 REVOKE、复合行类型、两个父表及精确 PK/UNIQUE、immutable 创建及 owner 完成；早于新位置6497的消费者。没有前移或重造 schema，也没有删除 s0016 的 s0015 前驱，a017:s0003…s0017 的既有链完整保留（P:6768–6782）。

相对原 v4，**757条旧步骤绝对位置改变**（原6160…6916）；把十个新步剔除再比较旧步骤的顺序序号，**334条旧步骤序号改变**。这不是18边、1条旧定义修改，也不是上一轮的2949条；三种口径必须分开。对 P 的140个既有 source_byte_order.ordered_steps 逐路径检查，新序未造成同源倒序；仍须由正式派生检查器重算全部证明，本文静态推演不是签发结果。

### 元数据与现有裁定关系

- 只能另建以当前 v4 实际摘要为前层的新派生层；v4的逐字段及规范字节比较会拒绝原地漂移（生成器 :240–244）。本批不创建该层、不改任何策略。
- 新来源需独立 pin 及切片摘要，重新计算 order_proof、计数、source_byte_order；P 中旧数组引用须保留其冻结基线语义，不能把历史 base_step_ref 数字机械改成新位置。
- 后续派生产物应把 excluded 从“表及writer未纳入”收窄为“writer及完整权限/业务链未闭合”，不能改历史 v4 注入记录来冒称 v4已含表（生成器 :218–235）。
- 与 `ruling-table-schema-ownership.md` 的 O08 schema/表装配和 `ruling-o08-quant-policy-snapshots-grant.md` 的两条授权无语义冲突，不动 a153 或其 pin；新增 S 与既有两份 O08文件不同，是真正+1 pin。
- 与 `ruling-step-inversion-a017-a029.md:396–404` 所倡导保留前驱、消费者后移的方向一致；本轮新增 immutable 完成约束，会再次重排，不能声称既有 v4 拓扑保持不变。旧裁定的6137/6140不能作本轮位置。
- 与 `ruling-always-triggers-vs-a013.md:150–167` 的不去重结论一致：T7…T10全部保留，a013一条不删。该文条件性的“两表各一整块”不是当前逐语句方案的step计数，不能直接相加。
- `ruling-index.md` 的“本批不关闭完整O15写链”保持成立；本轮只扩展表装配范围。其消费者描述涉及分支与运行期，应以 C:108–109 为直接证据，不能把表缺失推成必然CREATE失败。以上是范围/旧位置/计数口径修正，并非推翻四份裁定推荐项。

## 4. 推荐项与不推荐理由

**推荐(b)：S:2–36一个来源资产、十个逐语句步骤，保持原RLS、ACL、两个ALWAYS触发器，delegate另案；保留现有前驱后稳定拓扑后移消费者。** 新增10步/1 pin/1字节序键，晚于 a017:s0017 及全部表层前驱、早于 a029:s0001；在本文明确模型中为6487…6496，消费者6497，757条旧绝对位置变化。

不推荐(a)：任务书字面2–179语法不完整；即使修至180，也同时引入状态转移writer及未闭合业务/权限链，单块执行契约也未证明。不优先采用(c)四层单步：RLS/ACL/触发器层依然多语句，增加handler证明负担；四层仅作审阅分组则与(b)同样十步，可保留这种文档组织而无需新架构。表块作为一个来源资产成立，作为一个现成可执行step的动机被高估。

仅装裸表、提前释放消费者、把immutable假定为外部对象、复制函数或删除a013均不接受：直接违反S:21–36的保护原义或P的现有来源/前驱。表没有 ALTER TABLE OWNER；不能把 schema 的 AUTHORIZATION 或 trigger function 的 OWNER 推成新表 owner。新表实际owner为执行CREATE的有效角色，具体身份和ACL一律需实测。

## 5. 所需新证据

以下没有任何本批实测值；不得用静态顺序、资产SHA或本报告代替运行回执。

1. **前沿与owner（需实测）**：原0010/I/M3前沿、同根completed及原锁见证；安装current_user/session_user、角色切换/继承；F0供给的四角色目录身份、marker与成员关系；schema owner、表owner、函数owner及实际授权链。S无表OWNER转移，不预填角色名。
2. **ACL（需实测）**：每条CREATE/REVOKE/GRANT前后的raw/effective ACL、默认权限及event trigger影响；schema USAGE/CREATE、表SELECT/INSERT及不可写权限、函数EXECUTE，按租户和角色核对RLS/FORCE与policy。null ACL不能写成“无人可用”；单凭GRANT文本不证明继承后的有效权限。
3. **OID与目录行（需实测）**：以(classid,objid)记录pg_namespace、pg_class、pg_type、pg_attribute、pg_constraint、pg_policy、pg_trigger、pg_proc及角色身份；两个复合列绑定同一预期行类型；两个FK精确目标及父键列序、非延迟唯一性；触发器tgrelid/tgfoid、行/语句粒度、事件及ALWAYS状态；函数prosrc/proconfig/owner。记录每一步完整目录差量，排除额外对象。
4. **执行与首次失败（需实测）**：逐语句selector、摘要、SQLSTATE、失败的第一条原SQL/字节区间、当时角色/前驱和完整根回滚。分别验证CREATE FUNCTION阶段与C:108–109实际分支，不能预填首次失败为a029。若采用多语句方案，还需证明失败子语句精确定位及逐句post-check，不以整块成功回执替代。
5. **安全与业务边界（需实测）**：合法/跨租户SELECT与INSERT、UPDATE/DELETE/TRUNCATE拒绝、复制模式下ALWAYS、保护对象零意外写入及全根恢复。委托writer的合法/重放/竞争锁/经济动作测试另案；表装配完成不等于delegate已提供或业务写链可用。
6. **新派生证据（需复核）**：正式ID、当前v4摘要、十片SHA与非重叠性、257 pins/141键、18新增边、全部既有边保留、正式排序/计数/同源字节序证明与handler支持。本文内存模型的6926节点和757/334变动数须由正式生成物复算；若改变补边、优先级或等待边界，必须重算，不能沿用本文数字。

本批仅写本文；未改代码、测试、JSON、SQL，未运行pytest或安装，未连接数据库或启动PostgreSQL，未进行commit/add/push/stash。所有运行验收状态保持未执行。
