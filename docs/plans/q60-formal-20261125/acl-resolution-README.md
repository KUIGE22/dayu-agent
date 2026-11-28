# ACL 原文解析与创建前驱证明

## 本轮结果与边界

只做纯静态分析，没有连接数据库、执行 SQL、修改 ACL 或安装资产。
原 `install-order-v1.json` 保持原 SHA-256：
`3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c`。
新分析产物为 `install-order-acl-resolution-v1.json`，独立 SHA-256：
`1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a`。
这是固定 v1 上的可复算证明/状态投影，**不是改写 v1，更不是 owner 已签发的安装许可**。

| 指标 | 原 v1 | 本轮派生 |
| --- | ---: | ---: |
| 总步骤 | 6889 | 6889 |
| unresolved 步骤 | 3578 | 1541 |
| static_order_proven 步骤 | 3310 | 5347 |
| 含 acl | 2062 | 25 |
| 含 asset_order | 1553 | 1084 |
| 本轮解析 | — | 2062/2062，未支持样本0 |

2037条 ACL 同时满足原文解析、角色创建前驱、对象创建前驱与当前具体序列中的先后条件。
469条 grant 自带的 `asset_order` 用原资产字节偏移证明并消除；其它1084条不在本轮范围，未清除。
`catalog=794`、`body_dependencies=772`、`unparsed=45`、`replacement=13`、`generated=13`、`extension=4` 全部保持原计数。
`installable=false`、`live_acl_verified=false`，不宣称已证明真实最终权限或完整跨资产执行闭包。

**不能按现有 v1 把 ACL 合法归零。** 解析成功不等于前驱已经创建；剩余25条均已解析，失败的是创建/顺序证明，
并非解析器漏掉它们。没有把这些条目改成其它类别、跳过或排除来凑零。

## 判定依据

1. 独立校验固定 v1 和252份输入，再按原 `source + selector` 抽取，不规范化 SQL 原文；
   每条保留完整 SQL、原文 SHA-256、来源路径和区间；来源全文大小/摘要单列在 `source_pins`。
2. 解析器消费整条 GRANT/REVOKE，包括列级权限、多对象/多角色、函数重载、ALL PRIVILEGES、
   ON TABLE/SCHEMA/TYPE、ON ALL FUNCTIONS IN SCHEMA、WITH GRANT OPTION、REVOKE GRANT OPTION FOR、RESTRICT/CASCADE。
   权限原写法与展开集合、grant option 分别记录，不能仅凭关键词判成功。
3. P1 的 `base_acl_reset/base_acl_grant/accepted_proof_column_acl` 注释只作分类；
   操作必须与实际 GRANT/REVOKE 一致。非 P1 的前导空白、行/嵌套块注释也由词法器跳过。
4. 角色创建链既包括 v1 的明确 CREATE ROLE 步骤，也包括真实前沿内的原0001、0010 F/E 和 M3 owner 创建/严格接纳。
   五份原协议源文件各有独立固定大小/摘要；来源变化即失败，不从漂移后的字节自动刷新钉。
   PUBLIC 是 PostgreSQL 内建全体主体，不伪造一个 CREATE ROLE PUBLIC；证明里显式区分 `builtin_public_principal`。
5. 对象须能追到位于当前授权之前的 CREATE TABLE/FUNCTION/SCHEMA/TYPE/VIEW；
   ON TABLE 允许真实 view，表复合行类型追到其表创建。未来创建者、只有字符串或尚未形式化的 DO/extension 产出不能冒充前驱。
6. `source_byte_order` 严格按半开字节偏移排序，检查不重叠及当前安装序列一致；不是按 P1 编号或 step ID 排序。
   它证明保留了原资产内顺序，不证明所有跨资产次序，独立对象之间也不一定只有一个合法排列。
7. 每条解析结果、创建链及来源有摘要。只有证据通过才移除派生状态的 acl；原 v1 的问题标记完全不变。

解析覆盖的14组完整计数见产物 `parser_coverage.variants`。
其中包括1319条 direct REVOKE FUNCTION、261条 P1 reset、157条 P1 grant、154条直接 dayu_platform GRANT、
59条 accepted-proof 列权限、40条 GRANT FUNCTION、22条 GRANT SCHEMA；其余语法变体同样逐条保留，不漏计为成功。

## 剩余25条及提供方

完整签名、角色、具体 SQL、每个对象的创建者/未来候选，均保留在产物对应 `entries[id]`，不截断签名。

### 创建晚于当前授权：14条

`a028:s0002`、`a105:s0021`、`a110:s0009`、`a110:s0014`、`a110:s0025`、
`a114:s0008`、`a120:s0002`、`a120:s0003`、`a123:s0003`、`a127:s0003`、
`a132:s0005`、`a151:s0008`、`a151:s0012`、`a028:s0006`。

例如 `a028:s0002` 要向 ack owner 授予 `dayu_shadow_execution` 的 USAGE，
但该 schema 的创建步骤 `a017:s0001` 在当前 v1 第6450步，晚于授权。
另有 P09 reviewer 角色、原 scalar codecs、O15 helper、视图及 human-action 函数的晚创建。
需要**安装顺序维护者**在新的顺序版本中补真实依赖并重排；不是由角色操作者补凭据，也不能用同名对象顶替。

### 无可证明的已选择创建步骤：9条

- `a010:s0015/s0016/s0017/s0018/s0020/s0021`：provider-bill 六个函数。
  原成本函数资产里虽有原件，但 v1 只选择 cost-set 两段；相应创建步骤不在当前执行闭包。
  原 `native_model_cost_set.install_cost_set_guard` 对 minimum-private-acl 还做了前缀筛选，不能把完整44条 ACL 搬入后假称所有对象已安装。
  需要**成本资产/安装闭包维护者**明确匹配的函数与 ACL 投影并固定新版本，不改原 writer 字节。
- `a108:s0003`、`a042:s0003`：动态 DO 派生函数。
  需要**相应原 SQL 维护者**给出有界派生的身份、原前驱与后像摘要证明；当前 DO 仍为 unparsed，不能把看到名称当作 CREATE 已成立。
- `a132:s0004`：`dayu_ineligible_identity.uuid_generate_v5(uuid,text)`。
  需要**extension/部署 owner**提供精确版本、成员函数清单与来源摘要；仅见 CREATE EXTENSION 语句不等于成员身份已固定。

### 通配对象集合未封闭：2条

`a023:s0031`、`a122:s0044` 的 ON ALL FUNCTIONS IN SCHEMA 均已完整解析。
需要**对应 schema 资产维护者**提供该点的函数全集与摘要，不能以“知道 schema 名”替代集合证明。

## 复跑

```sh
source .venv/bin/activate
python -m utils.check_q60_install_order
python -m utils.check_q60_acl_resolution
python -m pytest tests/cli/workspace_migrations/test_q60_acl_resolution.py tests/cli/workspace_migrations/test_q60_install_order.py tests/investment/test_architecture_boundaries.py -q --tb=short
pyright utils/check_q60_acl_resolution.py tests/cli/workspace_migrations/test_q60_acl_resolution.py
git diff --check
```

实际输出：

```text
Q60_INSTALL_ORDER: 252 assets; 5737 unique objects; 6889 steps PASS; installable=false; no SQL/database
Q60_ACL_RESOLUTION: parsed=2062; unresolved 3578->1541; acl 2062->25; asset_order 1553->1084; graph PASS; no SQL/database
321 passed in 18.78s
0 errors, 0 warnings, 0 informations
```

测试包含真实2062条覆盖、独立 pin、逐条语义/证明摘要、角色和对象缺失/晚于授权反例、
假 P1 注释、多语句注入、grant-option 语法、按偏移而非编号排序、源文件单字节漂移，以及原架构276项。
这份证据不能用作 ACL 已归零或 Q60 可安装的签收。
