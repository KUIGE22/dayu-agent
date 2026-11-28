# Q60 同签名实现冲突与 sealed 误标证据

## 边界与使用

这是纯静态来源报告，不是安装器、有效实现裁定、真实库目录观测或执行回执。
没有连接数据库、执行 SQL、导入诊断夹具、修改固定 SQL/JSON 或原 pending 报告。

```bash
source .venv/bin/activate
python -m utils.audit_q60_implementation_conflicts
python -m utils.audit_q60_implementation_conflicts --print-report
```

默认命令重新核对独立输入 pin、所有源文件和 byte selector，再重放比对本目录
`implementation-conflicts-v1.json`；第二条只向 stdout 输出完整候选，不写文件。
Python API 为 `build_report(root)`、`validate_report(root, raw)`、`inspect_function(raw)`。

冻结输入：

| 输入 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `creation-policy-v2.json` | 12115748 | `8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174` |
| `install-order-v1.json` | 7135814 | `3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c` |
| 新报告 `implementation-conflicts-v1.json` | 663072 | `3c4097a7d814029e1661f92c52fe8056f4ad5633cd3dba57d5ff8d72a2efaf63` |

工具还独立固定原 collector、来源读取器和 PG16 native AST 入口的整文件 size/SHA。
原 SQL 全文件 pin 和 selector/hash 从上述独立固定 v2 读取，并逐份重核；每条记录有原件行号。
没有将正文文本搜索结果当 CREATE 证据：目标定义均实际解析为 `CreateFunctionStmt`/`ViewStmt`。

## 五组，十二个 CREATE 全部阻断

| 组 | 全部成员 |
| --- | --- |
| bounded brief guard | `a083:s0012`、`a086:s0033`、`a097:s0031`、`a113:s0031` |
| O44 economic planner | `a000:s1860`、`a025:s0001` |
| O44 projection append | `a000:s1863`、`a025:s0004` |
| retained nested checker | `a000:s1436`、`a006:s0007` |
| execute request | `a021:s0001`、`a119:s0006` |

每个成员保留完整 native 声明 ABI：名字分段、参数名/类型/模式/默认值、返回类型、全部非 AS 选项。
只移除位置元数据；`replace` 单独记录，AS 解码正文精确保留并计算 UTF-8 SHA。
差异包含逐组 ABI 声明差异及相邻列示版本的正文 unified diff；列示顺序不表示获批安装顺序。
未补猜目录默认值，未声称未限定的类型名已完成运行期 OID/overload 绑定；owner/ACL 也没有实库证明。

十二条均为 `blocked/Q60_FUNCTION_IMPLEMENTATION_CONFLICT/not_run`，包括五条来源锚点，不只七条后继。
`effective_implementation=null`：原件早、源码叫 successor、旧测试使用某版，均不能代替 owner 的逐组裁定。
本工具只产生 barrier 契约证据，不声称已给主 graph 安装 barrier。

### 四个 guard 的实质区别

- bounded：四元 tenant/input/version/hash 直接锁 input，调用 bounded v1；builder 要求安全事件非零、knowledge 零，且 continuation/open/billing/assessment 零。
- eligible：knowledge 非零新增 eligible v2；先锁 policy/experiment/outcome/input，再调用 builder；否则仍直接锁 input 走 bounded。
- threshold：优先 `(knowledge,safety)=(0,0)` 走 threshold v3；其后才是 knowledge 非零且 eligible builder 可见的分支，再回退 bounded。threshold builder 另要求 incident/open/continuation/billing/assessment 也全零。
- P09：新增最高优先 input version=2，复用 eligible locker，改调用 P09 v4；保留其余三路。P09 另要求 knowledge/safety 非零、open/continuation 零，outcome cost 集 SEALED 且 forward 人口非零。

eligible/threshold locker 均严格核相同租户、policy/experiment/outcome 版本与摘要；要求 input SEALED/row_version=1、policy SEALED、experiment FROZEN/EVALUATED、outcome SEALED/row_version=2，再按实际范围上锁。
各 builder 的 profile/registry/policy/gate/时间/codec 检查也必须满足；路由条件不是充分接受条件。
报告附七个委托 helper 的完整 native ABI、精确正文及原件 selector，包含 P09 新 schema 声明来源。

四个 guard 的 trigger 信封未变：只准 INSERT、当前 F-owner，两个表名分支分别要求 NEW 全行 JSON 等于重建 trace/brief。
它们本体都没有显式检查 `TG_TABLE_SCHEMA/TG_WHEN/TG_LEVEL`，本报告不推断真实 trigger 绑定已验证。
支持 schema 与更多状态/范围检查来自委托 builder/codec，而不是 guard 放行任意 schema；四元 input 身份始终保留。

### 其余四组的读取、写入与授权

- O44 planner：text/UTF8 往返 seed 改为 bytea seed，新增 NULL kind 拒绝；主体按传入复合行计算，无直接业务表查询/DML，也无 Job lease 参数。不能由 IMMUTABLE/SECURITY DEFINER 声明推出依赖已绑定。
- O44 append：均真实锁 Q15 并读取 receipts/lot/reservation/effect bundle。原版重放重建后直接返回，新版保留当前锁定头、统计完整经济人口、倒查至 genesis 并确认重放成员；LOT/RESERVATION 新增 operation/time/manifest 锚点一致性。两版 INSERT 至函数末尾的 **3430 字节尾段**相同，SHA 为 `61aecf17f58aebfc25729795ca0340b3f7b37633c442b2e18227ec990e635a9b`；**整函数正文已变**。它们没有 raw lease ABI，不能把账本辅助函数当独立 lease 授权入口。
- retained checker：四个原 schema 外新增 shadow-threshold-policy 与新 checker，保留未知 schema 拒绝；无主体业务表 DML/lease。`json`/`pg_catalog.json`、显式 COST/NOT LEAKPROOF、options 顺序均如实保留，不把源码声明差异解释为已验证目录差异或等价。
- execute：旧版内联的 application、Job→attempt→lease 行锁、token SHA/current attempt/lease/released、request 与 definition profile、actor 鲜活授权，后继完整委托给新增 `_admit_execution_claim_v1`。均以 attempt 当前到期与授权检查时刻验证，不读历史 lease 到期作为当前有效期。之后仍检查 producer owner/属性/proconfig、拒绝 app/PUBLIC EXECUTE，再委托 producer 并验证返回 commit；无直接主体 DML。不是删掉 lease 校验，也不是 producer 已有合法生产调用者的证明。

## sealed 六条为什么是 false positive

`a152:s0001` 至 `s0006` 每个目标只有一条原生 `ViewStmt`，没有 `OR REPLACE`。
对应原 collector 操作列表均为 `a151` 的 `ALTER VIEW OWNER`，随后才是首次 `a152` CREATE。
工具逐项核 native target、ALTER 类型/子命令、CREATE 数量，记录两份原 selector 和完整 native AST。

原 `build_order` 的判定现固定在 `utils/check_q60_install_order.py:504`：

```python
if description.creates and operations:
```

它把“先前任意 operation，包括 ALTER”误当“先前已有 CREATE”。不能用 sourceprevious 邻接边证明 creator。
正确修法需要检查同对象真实先前 native CREATE；并为 ALTER/ACL 加向真实 creator 的语义对象边，再核 cycle/拓扑。
本侧片只固定误标证据，不修改原 collector/graph，不消除旧 v2 的 replacement 标签。

原 v2 仍有 100 个静态阻断：45 unparsed、25 ACL、13 replacement、13 generated、4 extension；767 项运行义务也未被本工具验收。
新的十二成员冲突 barrier 与旧 static 分类分开记录。正式解除仍缺逐组 effective 裁定、依赖绑定、权限前后像和真实 PG/整根回滚证明。

## 实际验证

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_q60_implementation_conflicts.py tests/investment/test_architecture_boundaries.py -q
# 312 passed in 6.26s（36 纯来源测试 + 276 架构测试）
pyright utils/audit_q60_implementation_conflicts.py tests/cli/workspace_migrations/test_q60_implementation_conflicts.py
# 0 errors, 0 warnings, 0 informations
git diff --check
# 无输出，exit 0
```

纯测试禁 socket/连接，独立固定十二份 prosrc SHA；覆盖五组全员阻断、guard 逐版路由/信封、委托真实 lease、写尾摘要、完整参数/默认/多态声明/选项、正文单字节、各输入 pin、selector、全源及报告篡改拒绝。
未运行 PG、业务函数或安装链；没有正式库 effective 观测。
