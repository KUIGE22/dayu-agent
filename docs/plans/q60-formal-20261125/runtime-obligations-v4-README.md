# Q60 v4：SQL 正文 AST 与 CREATE SCHEMA 的来源后继

v4 JSON 为 4204101 bytes，SHA256 `19b86d725d994bb02e8234c4f73d9cf529f13d69e6140ae8f66240e816f7338a`。
保留 v3 原件 4214368 bytes、SHA256 `596fe83c1031351e2fb0646ad59eb2ded5e5a93ffb258e2a8301a16957cd40cb`，
v3 README（包括完整性声明及其中保留的过时历史叙述）没有修改。
v1/v2/v3 都是独立固定字节的历史快照，不要求历史 handler pin 匹配当前源码。

## 当前入口与独立版本信任根

```bash
source .venv/bin/activate
python -m utils.audit_q60_pending_obligations
python -m utils.audit_q60_pending_obligations --print-report
```

默认入口验证 v4 独立摘要并重新读取全部 36 个输入，重算策略、原 SQL selector、handler AST 和完整报告字节。
`--print-report` 只输出，不写文件。v4 使用 `_V4_REPORT`、`_V4_REPORT_SHA`、`_V4_SOURCE_UPDATES` 和
`_V4_INPUT_PINS`，不覆盖 v3 常量身份。v3 的历史验证核 JSON/README 原字节、完整性声明和内部 pin/计数/状态。

`source_pin_changes` 保存三个旧来源的精确旧/新 pin：正文守卫和两个执行分派；另登记 schema handler、
报告生成器两个首次纳入来源（`old=null`，不伪造旧来源曾被固定）。v3 的全部 34 项输入均保留，31 项字节不变。
生成器实际字节也纳入 v4 输入：41600 bytes、SHA256 `6b5355207b5cb1beb0763c2ce49e37415d9bcdf1ad7058608d2b8c2c2ae458d1`。
`utils/q60_obligations_v4_pins.py` 是独立版本信任根，保存生成器和报告摘要；其身份为
309 bytes、SHA256 `6ed95ad7285759bc3515e1705b4c1c6840033111f0bba7da512c2dc3e3058416`。
该常量文件不被其自身授权的 JSON 递归 pin，否则会形成摘要循环；其外部身份由本 README 明示。
这些摘要保证字节一致性，不能冒称独立审查或运行权威。

## 正文语义边界

SQL 正文由 PG16 原生 AST 分类：真实 FuncCall、TypeCast/TypeName、RangeVar 才触发相应目录诊断。
WHERE 是字段，RowExpr 是行构造，CTE/JoinExpr/USING 不会被猜成类型名；EXTRACT 由 PG16 规范为真实 FuncCall。
类型缺失诊断同时读取 pg_type/namespace/可见性，不能只凭 to_regtype 返回 NULL 宣称缺依赖。
未捕获并忽略 42601，没有往结构词白名单补词；旧的裸词调用候选循环已删除。

可验后通过的范围仍为无外部绑定的闭合 SQL 标量（参数、数值、NULL/布尔/字符串常量及既有有界算术）和
原先严格限定的单参数标量转 text PL/pgSQL 语法。生产入口仍先核完整函数 ABI、原文、owner/ACL、
真实 OID 和目录/依赖差量，完整目录调用者另核 pg_depend/TOAST 等，没有因 CREATE 成功跳过验后。
纯函数 `assert_closed_scalar_body` 与实库守卫共用同一静态语义边界，预扫不复制另一份宽松判据。

SQL 的调用点重载/隐式转换、复杂关系列绑定、CTE 作用域、复杂表达式、多语句及动态对象名仍无完整语义证明，
因此目录对象存在也不能通过；保持 0A000。过程体保留原先的有界语法守卫及显式缺依赖诊断，
动态 EXECUTE、DDL/事务及其它 PL/pgSQL 正文继续拒绝。未扩展这些子集的安装许可。

`a068:s0031` 从原固定 selector 读取相同 1049 字节原文；真实 PG16.14 在最小空前驱表上 CREATE 成功，
完整验后以 `0A000 / Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED` 拒绝，整根回滚恢复原目录。
它没有再产生 `to_regtype('where')` 的 42601，也没有因语法分类修复而被宣布完整绑定通过。
这里的前驱表是独占测试库中的隔离布置，不是整条正式安装路径验收。

## CREATE SCHEMA

按 `/tmp/q60_schema_patch/NOTES.md` 应用候选补丁。仅接受单一普通 CREATE SCHEMA，
允许引用及 UTF8 标识符；AUTHORIZATION、IF NOT EXISTS、内嵌对象、额外语句、系统 namespace、
自定义 schema 默认 ACL 和活动事件触发器均在前检拒绝。
验后精确核 pg_namespace 新行、有效 owner、NULL 默认 ACL、全部 namespace/注释/安全标签、
本地 pg_depend 零差量及唯一允许的 pg_shdepend owner 边，其余基线目录精确相等。
两个执行分派同根执行原文一次，验后才登记完成；失败整根回滚。

真实 PG16.14 覆盖默认/非固定 owner、quoted/UTF8、错名/owner/ACL、额外 namespace/对象、
既有 namespace 漂移、注释、额外本地依赖、缺失共享 owner 边、越界子句、默认 ACL 和活动事件触发器。
五条固定 schema 原文仍为 2 条语法接受、3 条 AUTHORIZATION 拒绝；未改变固定源或 ACL。

## v6 未运行 2770 单元静态预扫

严格读取封存 v6 的 `not_run_after_stop_units`，对每步通过现有 `_unit_source`/`_source` 重新验证资产
大小/SHA、selector 和片段 SHA；按生产编译边界分类。2770 单元恰好 2770 步，未连接数据库。

| 静态结果 | 步数 |
| --- | ---: |
| 静态候选接受，运行未验证 | 2159 |
| 完整正文语义未支持 | 563 |
| 调用点/类型/关系绑定未支持 | 45 |
| CREATE SCHEMA AUTHORIZATION 未支持 | 3 |
| 拒绝合计 | 611 |

610 个函数中 PL/pgSQL 561、SQL 49；608 拒绝、2 个闭合标量静态接受。
其它类别有 2157 步静态接受、3 步 schema 拒绝。没有把 blocked/tainted 混入，未运行 v7。
逐步结果及读取到的源摘要在 `workspace/tmp/q60-task13/prescan.json`；扫描代码仅在同目录临时脚本中。
静态接受不证明前驱可达、目录绑定、权限或真实安装成功。

## 修改的原测试：改前 → 改后 → 为什么不更宽

下表均指 `tests/cli/workspace_migrations/test_q60_pending_obligations.py`；没有删除任何原断言。

| 测试/辅助函数 | 改前断言 → 改后断言 | 不更宽的理由 |
| --- | --- | --- |
| `report` fixture（调用语义迁移） | build_report 重算 v3 → 重算 v4 | 保留禁止网络/DB 导入断言，当前输入完整检查迁入独立版本 |
| `test_frozen_manifest_reproduces_without_altering_independent_pins` | v3 SHA/重算字节/逐输入 pin/运行否定 → v4 同项 | 每条原断言保留，v3 字节/声明另有历史专测 |
| `test_input_or_handler_single_byte_drift_is_rejected_before_recomputation` | 34 个当前输入翻一字节拒绝 → 36 个拒绝 | 原 34 项逐项保留，新增 schema 和生成器 |
| `_snapshot_only_read` | 禁读 34 个当前输入 → 禁读 36 个 | 历史验证的禁止读边界更严格 |
| `test_v3_refreshes_explicit_task4_pins_and_no_obligation_or_runtime_result` | 当前重算 v3 的七项 v2→v3 更新 → 固定历史 v3 的同七项 | 原旧/新 pin、理由、handler 前后证据、21 项未改来源及全部义务断言保留；当前后继另有 v4 专测 |
| `test_historical_snapshot_and_readme_single_byte_drift_still_rejected` | v1/v2 四件漂移拒绝 → v1/v2/v3 六件拒绝 | 只增加历史产物覆盖 |
| `test_native_check_sources_are_first_pins_not_fabricated_historical_updates` | 当前重算 v3 的六个首次 pin → 历史 v3 的同六项 | 六项身份、old=null、未运行、34 项计数及逐份当前原字节断言全保留；v4 另要求原输入不变 |
| `test_historical_source_update_chain_is_retained_separately` | 当前重算 v3 引 v2/v1-v2 → 历史 v3 的同链 | 原 v2 两项记录、历史引用/作用域断言保留；新增 v4→v3 及 v1-v3 全链断言 |
| `test_unknown_historical_version_is_rejected` | 拒绝 0/3/True → 拒绝 0/4/True | 3 现在按用户裁定成为已固定历史版本；新增 v3 完整历史验证，没有接受隐式未知版本 |
| `test_unlisted_pin_update_is_not_silently_adopted` | 修改旧 `_PINS` 两条未授权来源时拒绝 → 修改 `_V4_INPUT_PINS` 同两条拒绝 | 仍精确要求 UNAUTHORIZED_PIN_UPDATE，未放宽异常或删除场景 |
| `test_default_cli_really_validates_v3_without_mocked_report`（改名 v4） | 独立进程真实默认 CLI 核 v3 → 核 v4 | 原返回码、禁网络、767/100/0 断言逐项保留 |

新增两个测试：v3 字节数/SHA/声明/禁止读当前源；v4 全输入保留、精确五项来源后继、旧/新 pin、
handler 前后证据键集、首次来源和 v1-v3 历史链。schema 和 AST 实库/静态文件是本任务新增测试，
未改动原过程体动态 SQL/缺依赖/不支持正文的断言。

## v4 对照保留的全部当前检查

| 原 v3 检查 | v4 对应 |
| --- | --- |
| 767 步身份/类型、policy_step_ref、来源、requires、前后检查、not_run/未授权 | 原 `test_pending_is_exactly_seven_hundred_sixty_seven_specific_steps` 全部保留，report fixture 指向 v4 |
| 25 个 handler 当前原字节区间/SHA/符号、未运行否定和 fail-closed 诊断存在 | 原 handler 专测全部保留；整文件 pin 另覆盖新增辅助函数 |
| 4 个 extension 标签、barrier 无 SQL、3372 前驱、authority 否定 | 原 extension 专测全部保留 |
| 13 个 replacement、5 显式替换、前后 creator/ALTER 顺序、旧对象未验否定 | 原 replacement 专测全部保留 |
| 25 ACL 对原 cross 条目、13 generated 来源分布/正文解析/运行未验 | 原 ACL/generated 专测全部保留 |
| 报告独立摘要、规范重算字节、逐来源 size/SHA、固定 policy SHA 和运行否定 | 原 manifest 专测迁到 v4，36 项逐条实读 |
| 11 种删项或虚假验收报告拒绝 | 原 report 变异矩阵全部保留并对 v4 执行 |
| 每份输入单字节漂移重算前拒绝 | 原 34 项保留并增加 2 项 |
| CLI 验证/print 的计数、未运行状态和真实默认独立进程 | 原两项 CLI 专测完整保留，默认改为 v4 |
| 旧来源升级链/首次 pin 无伪造、未知历史版拒绝、非法硬 pin 更新拒绝 | 历史 v3 原断言保留；v4 新增后继/输入并集/未变来源/全部义务相等检查 |
| 历史 JSON/README 固定身份、验证不读当前源 | v1/v2 保留并增加 v3 JSON、README、声明及内部自洽 |

完整保留原 v1/v2 独立历史输入 pin 检查；所有来源检查仍 fail-closed。基础 767/100、
`runtime_verified_steps=0`、`installable=false`、`body_requires_graph_complete=false` 均未改变。

## 文件与执行限制

修改/新增源码：`utils/q60_post_create.py`、`q60_schema_post_create.py`、`run_q60_creation_slice.py`、
`run_q60_ordered_prefix.py`、`audit_q60_pending_obligations.py`、`q60_obligations_v4_pins.py`。
测试为 pending-obligations 原文件和新增 schema-source、schema-post-create、sql-body-ast 三文件；
同步 `tests/README.md`，交付本 README 和 v4 JSON。临时脚本、预扫与日志在 `workspace/tmp/q60-task13/`。

未暂存/提交/推送；未改固定 SQL、F0、ACL、原 writers、历史 v1-v6、v3 JSON/README，
未写 `docs/plans/q60-owner-decisions-20261126/` 或另一会话的 o20_profile_schema/human_session 写集。
只运行受影响测试文件，真实 PG 使用各文件独占夹具，未运行完整集或 v7。

## 最终冻结源码的验证实数

- 纯测试：pending-obligations 73 项、schema-source 21 项，合计 **94 passed in 34.79s**。
- 真实 PG16.14：schema 18 项、SQL AST 10 项、原 post-create-policy 12 项、function-handler 2 项，
  合计 **42 passed in 78.85s**；每文件独占夹具启动/清理自己的容器。总计 **136 passed，0 failed，0 errors**。
- 本次六份 utils 源码及四份测试定向 pyright：**0 errors, 0 warnings, 0 informations**。
- 全仓 `pyright`：**305 errors, 0 warnings, 0 informations**；诊断位置均在本次写集之外，
  不能声称全仓达到零错误。没有修改其它会话文件或用忽略配置绕过这些错误。
- 最终真实默认 CLI 已在无 mock 的独立子进程由测试验证；逐项 36 输入漂移、六份历史产物漂移均被拒绝。
- v3 字节/SHA、v3 README 的独立固定摘要及完整性声明均在专测中验证；v6 原件另以已知摘要复核。

命令与完整日志：`workspace/tmp/q60-task13/pure-sealed.log`、`pg-sealed.log`、
`pyright-sealed.log`、`pyright-full-final.log`、`prescan-summary.json`。
开发期首轮日志保留，包括曾因候选源码尚在修改、pin 未最终固定而失败的 pending 重算，
以及 TypeName 分类尚未补齐时的缺类型用例；最终结果均基于固定后的源码重新运行，不覆盖旧日志冒称首次即通过。
剩余限制是复杂正文完整绑定尚不支持、全仓类型检查未通过；没有新增需要 owner 裁定的业务语义分支。
