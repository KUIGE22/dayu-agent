# Q60 裁定 D：表内 ALWAYS 触发器与 a013 触发器的身份核对

## 1. 问题陈述

**任务书与仓库存在实质差异：不存在所称的同名同表重复。** `delta-knowledge-guards-and-tables.md:178` 的“重复创建同名触发器”判断不受 SQL 支持；任务 D 沿用了该错误前提。两张表文件创建的是不可变性触发器，a013 创建的是四张其他表上的 knowledge 成对一致性约束触发器。不能据此前提删除或标记 a013 为 `baseline_provided`。

此外，“CREATE TRIGGER ... ALWAYS”只是任务书简写：实际为 `CREATE TRIGGER` 后接独立的 `ALTER TABLE ... ENABLE ALWAYS TRIGGER`。a013 原文没有该 ALWAYS 语句。

当前真源为 `docs/plans/q60-formal-20261125/creation-policy-v3.json`：静态读取计数为 **6,896 steps、254 source_pins、138 source_byte_order 键**。其 `v3_injection.excluded`（文件第 7186 行）明确排除两张表文件，理由分别为 `missing_schema`、`schema_step_inversion`。因此当前策略连这两份内联触发器也尚未装配，不存在当前安装序列中的这组冲突。本文不据此声称整体可安装。

### 1.1 四个 a013 步骤的完整 SQL 定义与来源

以下来源路径均相对仓库根目录解析：

`../full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-triggers.sql`

共同整文件 pin：**1,728 bytes**，SHA-256 **`ecc74874428b0a49ebcc84532579d6ef6f210157175be08ae17396735a622f10`**。以下区间均为 `[start,end)`；本次只读重算四个切片及整文件 SHA，全部匹配策略登记值。

| 原 base step / 稳定 id | v3 steps 数组下标（零起） | 来源行 | selector | 切片 SHA-256 |
| --- | ---: | --- | --- | --- |
| 150 / `a013:s0001` | 151 | 1–6（含头部注释） | `[0,399)` | `a563fb7d28f2bf0ac415c65eb1349f44ef411038c047fae6c3b3b8fd8f73c460` |
| 154 / `a013:s0002` | 155 | 7–11 | `[399,656)` | `e446129d6c823b784ecf440da7755a9466f075aae37cb7e3d49eb7d263f2d018` |
| 160 / `a013:s0005` | 162 | 22–26 | `[1183,1455)` | `f2802e91e8a23c46b952982ded25fb4ebf78ea2d39a211ca2fefca3a43554d45` |
| 167 / `a013:s0006` | 169 | 27–31 | `[1455,1727)` | `cb8dfc854b92a0a94421e9865a87769a22b655850692fdb1488a719ec238a720` |

150/154/160/167 是策略保留的 `base_step_ref`，不能当作注入后 v3 的当前位置。v3 定义见该 JSON 第 439、443、450、457 行；均为 `object_type=trigger`、`status=static_order_proven`、`validation_status=not_run`、`runtime_execution_authorized=false`。

```sql
-- a013:s0001；来源原注释要求全部原 FK/CHECK/immutable/CAS 与函数 coinstall，先于业务 INSERT。
CREATE CONSTRAINT TRIGGER ct_settlement_knowledge_exact_one
AFTER INSERT OR UPDATE OR DELETE ON dayu_platform.shadow_settlement_obligation_events
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_settlement_knowledge_exact_one_v1();

-- a013:s0002
CREATE CONSTRAINT TRIGGER ct_settlement_knowledge_exact_one
AFTER INSERT OR UPDATE OR DELETE ON dayu_platform.settlement_knowledge_commits
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_settlement_knowledge_exact_one_v1();

-- a013:s0005
CREATE CONSTRAINT TRIGGER ct_cost_resolution_knowledge_exact_one
AFTER INSERT OR UPDATE OR DELETE ON dayu_platform.model_invocation_cost_resolutions
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_cost_resolution_knowledge_exact_one_v1();

-- a013:s0006
CREATE CONSTRAINT TRIGGER ct_cost_resolution_knowledge_exact_one
AFTER INSERT OR UPDATE OR DELETE ON dayu_platform.cost_resolution_knowledge_commits
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_cost_resolution_knowledge_exact_one_v1();
```

四者完整 `requires` 如下；`E` 代表策略原字符串 `external:original-0010-real-I-and-M3-0009`：

| id | requires |
| --- | --- |
| `a013:s0001` | `a014:s0001`, `a015:p0077`, E |
| `a013:s0002` | `a013:s0001`, `a014:s0001`, `a015:p0080`, E |
| `a013:s0005` | `a013:s0004`, `a015:p0054`, `a016:s0001`, E |
| `a013:s0006` | `a013:s0005`, `a015:p0088`, `a016:s0001`, E |

### 1.2 内联触发器逐项比对

本节缩写仅用于表格：O08 为 `docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql`，O15 为同目录 `staged-o15-settlement-delegation.sql`。

| 来源行 | 触发器名 | 所属表 | 调用函数 | 时序 / 粒度 / 启用方式 | 与四个 a013 同名同表？ |
| --- | --- | --- | --- | --- | --- |
| O08:39–40、43 | `staged_o08_seal_no_change_v1` | `dayu_o08_policy_source.seal_receipts_v1` | `dayu_platform._staged_o08_seal_immutable_v1()` | BEFORE UPDATE OR DELETE / ROW / ALWAYS | 否，四者均不同名、不同表、不同函数 |
| O08:41–42、44 | `staged_o08_seal_no_truncate_v1` | 同上 | 同上 | BEFORE TRUNCATE / STATEMENT / ALWAYS | 否，四者均不同名、不同表、不同函数 |
| O15:29–31、35 | `settlement_delegation_no_change_v1` | `dayu_shadow_execution.settlement_delegation_receipts_v1` | `dayu_shadow_execution._immutable_request_v1()` | BEFORE UPDATE OR DELETE / ROW / ALWAYS | 否，四者均不同名、不同表、不同函数 |
| O15:32–34、36 | `settlement_delegation_no_truncate_v1` | 同上 | 同上 | BEFORE TRUNCATE / STATEMENT / ALWAYS | 否，四者均不同名、不同表、不同函数 |

这是内联四项与 a013 四项的全交叉比较：名称集合、表集合、函数集合各自不相交。a013 内部两对同名触发器也各属不同表，不能按裸名称去重。

O08 整文件：11,320 bytes，SHA-256 `0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60`；O15：12,842 bytes，SHA-256 `51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4`。本次重算与增量规格一致；**两者均不在 v3 source_pins**。

### 1.3 权威定义与重复记账判断

不存在同名同表候选，故没有“二选一权威版本”问题。knowledge 触发器以 a013 的已 pin 切片为该对象定义；新 receipt 表的不可变性触发器以 O08/O15 原字节为各自定义。后两份尚未进入策略，不能把本地来源认定为已安装证明。触发器语句字节不同，调用函数身份和函数体也不同，不存在函数体一致或逐字节一致的替代关系。

可共存，且**这些定义之间不存在因重复触发而重复记账的直接机制**，依据如下：

- O08:30–35 的函数体只有 `RAISE EXCEPTION`（23514 / `STAGED_O08_SEAL_IMMUTABLE`）。O15 调用的函数来自策略 `a017:s0016`，来源 `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql:66–73`，函数体只有 `RAISE EXCEPTION`（55000 / `SHADOW_REQUEST_IMMUTABLE`）。两者不写账、不调用写账函数；内联触发器也不覆盖 INSERT。
- 两个 knowledge 守卫的独立原文件位于前述 `SQL-performance-and-install-fix` 目录。settlement 文件:29–31、cost 文件:28–30 强制 `TG_LEVEL=ROW`、`TG_WHEN=AFTER`，并限定各自两个 relation；它们不能替代 receipt 表的 BEFORE 守卫。两份完整函数体:1–184 为读取、锁定、校验、异常和 `RETURN NULL`，没有 INSERT/UPDATE/DELETE 写账语句；`FOR UPDATE` 是行锁，不能误记为 UPDATE 写入。
- O08:148–159 的写入位于显式 seal 函数；O15:157–166 的写入位于显式 delegate 函数，不在上述触发器函数中。业务操作可能分别触发不同表上的守卫，这不等于同一个账本写入函数被重复调用。

此结论限于所审原文关系，不能扩大为“整条资金链已验收”：目标库若有其他触发器、不同函数体或间接调用，仍需实测。尤其 settlement 函数存在归档版本分叉，见增量规格 §2.2；不得用静态一致性代替实际前沿证据。

### 1.4 已有校验的实际边界

已检查 `utils/check_q60_*.py`，相关原规则如下；没有发现自动删除触发器或证明两个不同对象语义等价的去重规则。

1. `utils/check_q60_install_order.py:261–269` 按 `target = relation + "." + parts[name_start]`、`key = kind + ":" + target` 识别触发器。对象身份含表名，不按裸触发器名判重。
2. 同文件:498–508 的原规则为 `if description.creates and operations:` 后附加 `"replacement"`，再执行 `operations.append(unit.identity)`。**保留操作并标记问题，不是自动去重，也不是一律拒绝所有同身份操作**；前面的 ALTER 等操作也可能使这一条件成立。其 :40 原文为：“存在替换或重复定义；必须固定受控前后像、签名与写入块，不能覆盖已有函数。”该通用问题标签也由触发器路径使用。
3. 同文件:338–349 的 `Q60_ORDER_DUPLICATE_STEP` 与 `Q60_ORDER_UNKNOWN_OR_DUPLICATE_PREDECESSOR` 检查的是步骤 id / 依赖，不是触发器语义唯一性。
4. `utils/check_q60_acl_resolution.py:288–301` 的 `previous_end <= _offset(step)` 以及执行位置升序检查，证明同一来源切片不重叠且顺序一致；不能发现不同文件的等价对象。若把多语句整块只登记成一个表对象，也不能假设此扫描会枚举其中所有触发器。
5. `utils/check_q60_creation_policy_v3.py:177–184` 检查整文件与切片摘要；:578–580 的原规则为 `document != expected or order.render_order(document).encode() != raw` 时抛 `Q60_CREATION_POLICY_V3_DRIFT`。这防止策略漂移，不提供自动去重或数据库目录唯一性证明。

## 2. 可选方案

为避免把未知安装设计伪装成确定计数，以下统一给出**条件明确的局部计数模型**：两份 DDL 各以一个整文件块加入，新增 2 steps、2 source_pins、2 source_byte_order 键；不计缺 schema 新资产、其他 ACL 裁定与整体拓扑调整。此模型用于比较，未签发整块可执行性。若运行器要求逐语句建模，必须改用实际拆分后的步数重新统计。

### (a) 保留内联原字节，删除“对应”a013 步骤

真实对应步骤数为 **0**，所以这一方案的删除动作没有对象。若强行删除 `a013:s0001/s0002/s0005/s0006`，删去的是四个独立 knowledge 守卫，而内联触发器完全不能承接它们的职责。还必须修复指向被删步骤的 requires、原来源 ordered_steps 与 source_order_sha256，重算 order_proof；不能仅减四个计数。无需移动其余 a013 来处理本题，其他 schema 顺序问题另裁。

### (b) 剥离内联原字节，全部交给 a013 承载

既有 a013 六步只含 knowledge 约束触发器，没有四个 receipt 不可变性触发器。真正保全语义的版本必须**新增四个触发器 CREATE step 和四个 ALWAYS ALTER step**（共 8），保留原 a013；新 step 必须引用 O08:39–44 / O15:29–36 的原切片，不能冒充来自 knowledge-triggers.sql。

若仅用 selector 绕过这些语句，各文件在触发器段前后各留一个块，合计新增 4 个余段 step 加 8 个触发器动作，即 12 steps。按同源字节序把前块、CREATE、ALWAYS、后块排回原顺序；这只是载体拆分，没有消除任何真实重复。若只剥离却不新增 8 步，则失去两张 receipt 表的不可变性保护。

### (c) 保留两处，但将 a013 改为 OR REPLACE / IF NOT EXISTS

需要改变四个 a013 的执行字节或增加转换处理，触及已有 knowledge-triggers.sql pin / 四个 selector SHA；它们原文均为 `CREATE CONSTRAINT TRIGGER`，不能把字符串替换当作已证明可执行的语法。仓库当前识别 `create or replace` 的词法前缀，不是目标 PostgreSQL 对约束触发器替换语法的支持证据；`IF NOT EXISTS` 同样无本题可用的实测或实现证明。

两个集合身份不同，即便有可用的幂等封装也不解决本题。若把内联四项复制进 a013 资产再用幂等封装，则还引入第二来源、额外步骤及新摘要，已经超出原方案，不能沿用原 6,896/254 计数。

### (d) 仅剥离一张表

O08 或 O15 任取其一，按 (b) 把该文件拆成前后 2 块，另加 2 CREATE 与 2 ALWAYS step（4），另一文件仍为 1 块：共新增 7 steps。既有 a013 全保留。若不补 4 个动作，只削弱被剥离表的防修改保护；不存在只剥离某张表就能解除的 a013 冲突。

### (e) 两组定义均保留原字节，不做本题所称去重（推荐）

当前仅纠正裁定，不改步序、pin、source_byte_order。以后两张表获准纳入时，保留其完整不可变性动作，原 a013 四步保持原字节和职责。整文件块或逐语句切片的选择应由资产写集、执行器能力和完整依赖图决定。O15 不仅需要 schema，还依赖 `a017:s0016` 的 `_immutable_request_v1()` 及其 owner/ACL，不能只前移 schema 就宣称可装。

## 3. 影响面

下表“pins”指 source_pins 条目，不把四个切片摘要误算为四个整资产 pin。所有未来增量均相对当前 **6,896 / 254 / 138**，且受 §2 的局部模型限制。

| 方案 | 动到既有步骤 | 局部步骤总数 | source_pins 总数 / 动作 | source_byte_order 键数 / 动作 | 原字节与漂移后果 |
| --- | --- | ---: | --- | --- | --- |
| (a) 强删四个 a013 的反事实版本 | 删除 150/154/160/167 共 4 步，另改 `a013:s0003` 依赖，共 5 个既有步骤 | `6896+2−4=6894` | 256；新增 O08/O15 两个，原 a013 pin 仍由 s0003/s0004 使用 | 140；新增 2 键，修改既有 knowledge-triggers 的 ordered_steps/摘要 | 原文件可不变、剩余切片可匹配，但安装语义缺守卫；改 JSON 必触发 v3 drift |
| (b) 按原切片拆出全部 8 动作 | 既有 0；新增 12 | 6908 | 256；新增 2，既有 pin 不变 | 140；新增 2，分段仍按原偏移 | selector 逐片重算可保真；若物理删改 SQL 而沿用整文件 pin 则失配；改策略必 drift |
| (c) 改四个 a013 执行语句，另加两整块 | 修改 150/154/160/167 共 4 步 | 6898（仅条件算术，语法/执行方案未成立） | 256；新增 2，另须替换原 a013 资产 pin 1 个，或登记独立新载体 | 140（原地改源模型）；修改原 a013 的切片/顺序摘要；新载体则另增键 | 原 pin 与四个原切片 SHA 不再证明改写后执行字节；沿用必失配，语义重写也破坏原字节保真；必 drift |
| (d) 一表拆分并补齐 4 动作 | 既有 0；新增 7 | 6903 | 256；新增 2，既有不变 | 140；新增 2，一键多切片 | 正确 selector 可保真，但无去重收益；物理删改仍会失配；必 drift |
| (e) 本次仅裁定 | **既有 0，新增 0** | **6896** | **254；动到 0** | **138；动到 0** | 只写本文，不触发策略漂移 |
| (e) 以后两表各整块纳入的局部模型 | 既有 a013 0；新增 2 | 6898 | 256；新增 2 | 140；新增 2 | 两份原 SHA 保留；策略新派生物必不同于现行 v3 |

补充边界：

- (a) 若严格按真实“对应数 0”执行，则不能删任何 a013，退化为 (e) 的后续纳入模型。若把删步改为 `baseline_provided`，计数可不减，但必须有这些**同一 knowledge 对象**的前沿证据，receipt 触发器不是证据。
- (b)/(d) 的“原字节剥离”只应理解为选择原文件的不同区间，不是编辑冻结 SQL。切片数量变化不会自动增加 source_pins 或 source_byte_order **键**数量，后者按来源路径计。
- (a) 本次按 v3 的全部 `steps[].requires` 静态枚举，四个被删节点之外直接引用它们的存活步骤只有 `a013:s0003`（引用 `a013:s0002`），故直接步骤影响为 5；正式派生仍须重算全图与证明，不能把“删除 4 步”说成总影响只有 4 步。(c) 若改用新载体而保留旧 pin，总 pin/键数量需另算，不能声称仍是原地替换模型。
- 上表没有把外部 schema/ACL 裁定偷算成零：未来最终总数未定。当前 v3 排除两张表，生成器 `build_policy():505–563` 只注入两个守卫及五个 content 切片。任何表纳入、删步、改 requires、换 selector、换 pin 或字节序记录，都不能原地修改冻结 JSON 后声称通过现有 `validate_policy`；应在新派生载体中登记并重算完整证明。本文不改该生成器或产物。

## 4. 推荐项与不推荐理由

**推荐 (e)：撤销“同名同表重复”的静态判断，保留 a013 knowledge 守卫与两表不可变性触发器各自原字节，当前不作去重变更。**

- 不选 (a)：删除的是不同表上的资金知识链一致性守卫，内联触发器无法补位；标作 baseline 也缺同对象证据。
- 不选 (b)：需要搬运额外 8 个动作，单纯为了不存在的重复增加装配复杂度；若以后执行器需要语句级切片，可以因该真实需求另行选用，不能以去重为理由。
- 不选 (c)：没有同身份冲突；改写违反原字节承诺，还未证明目标约束触发器语法和执行器支持，可能隐藏错误前沿。
- 不选 (d)：没有证据支持只对一张表特殊处理；不补守卫会削弱一侧保护，补齐则只是额外拆分。

本裁定只关闭“内联触发器与 a013 重复”这一个静态命题，不关闭增量规格 §3.2 的 schema、顺序、旧表授权阻断，也不授予安装许可。

## 5. 所需新证据

本任务不连接数据库、不执行安装、不跑 pytest；以下全部留作后续授权实施时实测，未填猜测值：

1. **完整目录身份**：目标环境八个触发器的 `pg_trigger` 行、OID、`tgrelid/tgfoid`、函数签名、`pg_get_triggerdef`、事件/粒度、`tgenabled`（两表四项应核实 ALWAYS）、约束可延迟属性；同时列出相关表全部触发器，排除环境中其他重复写入链。
2. **函数实像**：各 `pg_proc` OID、prosrc 摘要、owner、SECURITY DEFINER/search_path/row_security 配置，特别关闭 settlement 归档分叉；与策略选定字节绑定。静态 pin 不证明实际库函数体。
3. **权限与前置**：两张表及相关函数的 owner、raw/effective ACL、RLS/FORCE RLS 和策略目录行；真实 schema/函数前沿；O15 `_immutable_request_v1()` 的创建、owner/ACL 先于 CREATE TRIGGER，O08 旧表授权逐字段进入允许转移。不得用预期角色名代替目录实测。
4. **安全行为**：合法 INSERT/业务链路、同请求重放、错误配对/错语义负例；UPDATE/DELETE/TRUNCATE 拒绝行为及相应角色/复制模式下 ALWAYS 行为；观测 ledger/receipt 的实际行数与经济提交身份，证明一次经济动作没有重复写入。错误路径应证明整根回滚，不留下半安装或部分记账。
5. **新派生图**：确定执行器认可的完整块或逐句切片后，计算所有 selector SHA、来源完整性、source_byte_order、requires 与 order_proof，复核八个触发器按“schema＋表＋名称”唯一登记、所有依赖先于使用。新增/移动步骤与最终 pin 数以实际派生物复算，不使用本报告的条件算术替代签发证据。

本次完成的验证限于文件读取、SQL/规则核对及 SHA 重算；未修改代码、JSON、SQL，未连接数据库，未运行 pytest，未执行 git 写操作。
