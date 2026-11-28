# Q60 安装顺序 v1：只读偏序与明确缺口

## 边界

`install-order-v1.json` 从原 `formal-input-manifest.json` 的252份来源重算。
输入清单独立 SHA-256 仍为 `2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f`，没有重新封存来源。
本顺序文件 SHA-256 为 `3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c`，测试独立固定。
**这不是已完整可执行的安装器：`installable=false`、`complete_execution_order=false`。**
没有执行 SQL、连接数据库、改变 ACL、签发扩展清单，也没有安装成功或真实 I 已核验的声明。

## 阅读方式

- `assets`：252份来源各出现一次，保留路径、大小和摘要。非 SQL 输入不伪装成安装步骤；Python 内嵌生成/seed 仍明确 unresolved。
- `objects`：5737个词法对象身份各登记一次，`operations` 记录其创建、修改和收紧权限的原件操作。
  不能把 CREATE、ALTER OWNER、REVOKE 当作三个新函数；参数名、已支持的内建别名与 typmod 归一。
  函数最终 PG 身份、动态对象全集和目录前后像仍未证明，必须审查所有 `catalog`/`unparsed` 缺口；这不是声称完整实库目录。
  内联具名约束单独登记，和表创建共享同一原子操作；ACL 是操作身份，不是独立 PG 关系。
- `steps`：6889步，含一项外部前沿准入、一项 P1 屏障、13个生成函数。
  每项有对象类型、来源与半开字节区间/摘要、`requires`、`requires_real_0010_I`、语句幂等性、整体重放策略和失败处置。
  对象登记一次不等于只能修改一次；顺序对象表和操作表分开，防止折叠掉 ALTER/REVOKE。
- `excluded_units`：诊断整件之外的原 Q01/旧父表权限块及固定片段外语句均保留排除理由，不执行原包事务、临时分支和角色创建。
  P1 的 `btree_gist` 不当作普通排除掉后忘记：它保留为 unresolved extension 前置。
- `f0_platform_conflicts`：精确指向本片识别的 `dayu_platform` 新对象及子对象；各对象的 `f0_extension` 说明声明方式和缺少的证据。
  未解析 DO/动态对象仍属未完成全集，不会因它未进入冲突表就自动被准入。

## 已证明的边与未证明的边

顺序由 Kahn 拓扑排序生成，稳定 ID 只打破无依赖节点的并列；**ID/文件名字典序不是依赖证据**。
当前直接证据支持：

1. 所有候选步骤都必须在真实0010的原 authority/anchor/history P/B/F/E/I 核验及私有 M3 0009之后。
   Q01/invocation 的外键要求真正 ARC 权威列与精确键；不创建诊断父表或伪造 I。
2. P1 表先于引用它的约束、索引、策略及 DCL；FK 还明确依赖被引用有序列组的 PK/UNIQUE，含 `UNIQUE NULLS NOT DISTINCT`。
   旧 F0 父表与 Q01 由外部真实前沿提供，不重新执行其26块。P1 安全元数据操作在同一表上保留原顺序，避免先 GRANT 后 REVOKE 的错误重排。
3. 全部保留 P1 操作汇入屏障后才到原395主体；395只取固定片段，不含 BEGIN、角色/schema grant与 COMMIT。
   各 SQL 来源内保留原顶层语句次序；v6 001→002→003→004→005→006→007由原固定偏序与来源顺序约束。
4. schema/table 静态引用建立创建前驱；13个编码器绑定已知行类型，但生成器生产化、标量 codec 与运行时完整调用图仍 unresolved，不宣称可执行。

不能确定的跨文件次序标为 `asset_order`。正文/动态 SQL 为 `body_dependencies`，重复/替换定义为 `replacement`，
权限、extension、生产生成器、规范目录分别为 `acl`、`extension`、`generated`、`catalog`。
每个代码在 `issues` 中写明缺什么证据；原输入九类未闭合项也完整保留。
未解析 DO、组合后继、测试桥、视图及嵌入 seed 不会被静态扫描器猜成生产实现。

## F0 声明映射与事务要求

- 新 table/function：逐项列候选 kind/schema/name/词法签名；owner、规范 DDL/ACL/prosrc 摘要为 `null`，明确等待独立声明与核验，不以源码 SHA 冒充目录摘要。
- constraint/policy/trigger：折入其精确父表的完整规范 DDL；index 从原 ON 目标列出父表候选，仍需最终目录核验。
- 新 view/type 等无法按当前扩展格式独立声明的项显式 unresolved；不能冒充 table 或自动放入允许集合。
- 原 `dayu_platform` schema、原 Q01/父表/lease/ARC 不声明为可替换对象；旧表权限语句排除，不以新目录扩展放宽旧 ACL。
- 未来消费本计划仍须先拒绝任何 unresolved，再由原迁移锁 witness、单根事务执行；任一中段失败整体回滚，保留原头、目录和 ACL。
  `statement_idempotent` 仅描述语句本身，未知为 null；即使 GRANT/ALTER 可重复，也不得用其“修复”漂移。
  重复安装须先核对整个安装单元的精确头、目录、权限与回执，禁止 `IF NOT EXISTS` 收养未知对象或逐步提交。

## 只读复现

在工作树根目录：

```sh
source .venv/bin/activate
python -m utils.check_q60_install_order
python -m pytest tests/cli/workspace_migrations/test_q60_install_order.py tests/cli/workspace_migrations/test_q60_formal_inputs.py tests/investment/test_architecture_boundaries.py -q
pyright utils/check_q60_install_order.py tests/cli/workspace_migrations/test_q60_install_order.py
git diff --check
```

CLI 无写出/安装参数；`--print-plan` 只打印从固定来源重算的候选，默认命令核验落盘文件。
每次先验证输入清单独立 pin，再核252来源和选择器，抽取时再校源身份；不把两次读取间的漂移收养为新源。
校验器拒绝环、重复/缺失步骤、未知/重复依赖、前驱未先出现、对象重复、任何清单字段/前驱改变。
测试逐个改变每一步的每一个前驱；另有实际临时文件一字节变化的拒绝测试，不改原件。
本片止于顺序与缺口清单；正式安装单元及真实 PG 安装/重放/失败回滚留在下一轮。

## 本片实际输出

上述只读 CLI：`Q60_INSTALL_ORDER: 252 assets; 5737 unique objects; 6889 steps PASS; installable=false; no SQL/database`。
上述三文件 pytest：`327 passed in 58.86s`，分别为顺序21、输入30、原架构276项。
目标两文件 pyright：`0 errors, 0 warnings, 0 informations`；`git diff --check` 退出0；暂存路径0。
这些输出只证明固定输入、已知图和拒绝篡改，不证明 unresolved 已消失、扩展已签发或安装已执行。
