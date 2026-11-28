# S2 异常标量：状态转移与独立编排

2026-11-26；任务29。**新增基础模块与验证已完成；S2 完整语义验后尚未闭合。静态通过0、拒绝30，新增解锁0。**
两项existing仅作同强度回归，原分派与默认拒绝不变。没有执行原函数、启动v7或完整安装集。

## 直接证据与边界判断

已读 pl-semantics-spec.md（§3、§6）、p0-report.md、s1-report.md、i1-report.md；
i2-report.md初读不存在，收尾时已生成并补读。只读八个指定基础模块。
异常语义必须区分过程变量与数据库状态，动机成立；PG实测返回 `2:1` 验证变量保留2、行回滚为1。
不能用CREATE成功、原生AST成功或合成函数运行替代原函数的完整绑定证明。
冻结的 `build_cfg` 直接遇到异常块即报 `Q60_PL_EXCEPTION_REQUIRES_S2`；
本任务禁止修改该模块，也明确不另建CFG，因此保留这一前置缺口，不删除异常节点后伪称完整图。

## 文件清单与实际能力

- `utils/q60_pl_exception.py`：条件表驱动的条件名/五位SQLSTATE解析；顺序handler匹配，OR条件、类别码、
  OTHERS排除57014/P0004；先校验所有handler，首项匹配不掩盖后项拼错。
  `transfer_exception` 消费出错点ScalarState并保留其原身份，仅数据库版本恢复块入口；未匹配继续传播。
  handler异常栈支持嵌套及退出恢复；STACKED诊断返回已知SQLSTATE，其余值显式None（待取证，不是PG空字符串）。
  USING验证重复/未知项、原生枚举和消息/ERRCODE重复定义；所有值表达式仍依赖S1证据。
  ConditionCatalog由调用方提供已冻结PG条件表，未内置不完整的条件名硬编码，也未声称已连接生产目录适配器。
- `utils/q60_pl_routine_exception.py`：`inspect_s2` 读取完整原字节，提取全部handler路径和条件，
  验RAISE格式/USING/STACKED词法上下文；当前GET DIAGNOSTICS留S3。
  `analyze_s2` 消费 `TrustedPredecessors.authenticate` 协议逐地址认证，复用S1编排、作用域和表达式消费；
  保留原CFG拒绝、完整源覆盖/表达式/返回/异常前缀状态缺口，accepted始终False。
  测试替身只验消费协议，未冒充真实ProvenanceRegistry签发的原图登记。
- `tests/cli/workspace_migrations/test_q60_pl_exception.py`：22项单元测试，含30份原文的一项逐id回归。
- `tests/integration/investment/test_b0_q60_pl_exception.py`：16项真实PG合成对拍（5正例、11反例）。
- `tests/README.md`：追加测试职责、命令、样本缺失skip与容器隔离说明，保留已有内容。
- 本报告 `docs/plans/q60-body-verifier-20261126/s2-report.md`。

无额外依赖；未修改分派、audit/pins/runtime-obligations、固定SQL/F0/ACL/原writers、v1–v6或其他窗口写集。
日志与临时回执放 `workspace/tmp/q60-task29/`；未暂存、提交或推送。

## 30项逐id静态结算

直接读取任务19 revised-batches.json，SHA256 `c84d71092bbb96c9130dd1228ec6ab5c6c0857a0752ddb139776eef84b2fafcb`；只筛选S2-exception。
30个唯一id均原文SHA相等、projected=False，原生解析与S2结构盘点30/30成功。
**完整静态通过0、拒绝30**；28项B1与2项existing分别0/28、0/2，新增解锁0。
所有行共有的拒绝依据：SQL_BRIDGE（缺PL等价表达式桥）、SOURCE_COVERAGE（缺完整原节点span）、
RETURN（缺PL完整返回转换）、EXCEPTION_PREFIX（未从完整CFG得到全部出错前缀状态）、
CFG（冻结S1拒绝异常块）。主因互斥计数SQL_BRIDGE=30，其余为可交叠缺口各30。
这不是30份真实BodyInput/前驱目录验后，不伪造实库环境或receipt。

| id | 原批 | 完整静态结论（上述五项共同缺口） | 原文 SHA256 |
|---|---|---|---|
| `a000:s1506` | B1 | 拒绝 | 5e20e0ed2ba5da89772eecdb42ca6e9f8d568db1526fa4bd996fe95a500c639d |
| `a000:s1511` | B1 | 拒绝 | 1fa99e1e15c418912b816829409d607124f813a09594aca50619a44cbaf018a6 |
| `a000:s1516` | B1 | 拒绝 | 4376a16f11018117ed5f876916a2281646fead6028c99675f68890454cecfc79 |
| `a000:s1501` | B1 | 拒绝 | 461e15b37e6f52419bfb51487469dd0287d9ce786fb147d9fd81e7e406322592 |
| `a000:s1531` | B1 | 拒绝 | 8beeabde075a4e23d27cf4757d1e8ea52397e206f10a1837eaca67bf30010ffe |
| `a000:s1576` | B1 | 拒绝 | 0f9cd2f71deb6155176d404a5858b36209967097c53d3bf7642c0b29c71f5be0 |
| `a000:s1521` | B1 | 拒绝 | 2b7d256d168b961da15b66d271122232d3f154672a25d99e4cd9c618fdd6214e |
| `a000:s1526` | B1 | 拒绝 | 19f81da0ee4a9818adbb850f0cccd8e7f44f13d477bc05734a8d01dd2be13c11 |
| `a000:s1606` | B1 | 拒绝 | 996c7d7af9f5b9e680c09cbe7f0679595704a431a28140ad04bdbe5bc31060f5 |
| `a000:s1611` | existing | 拒绝 | 88df68166dceb667ce2e94f9b0d7e86cbf4ee04f2f66e77634835803079958f4 |
| `a000:s1616` | existing | 拒绝 | 2b523d7756d8d7ad7172fa89dfbea2884eef2c2ca2dc14155ca7a1ac0e6b6483 |
| `a000:s1601` | B1 | 拒绝 | 3db82324e49180f065c65787ce6be06fd0b69dd7a5f65dd05fac52c6b1103094 |
| `a012:s0116` | B1 | 拒绝 | 39687529f5d441da4792c06b08a9701e5221c88fc5f2018628b7d18252e50ea9 |
| `a012:s0121` | B1 | 拒绝 | 1099ee788c356754e34e657f03aac2d6db0f421c380814834d960b692895ad59 |
| `a088:s0001` | B1 | 拒绝 | 584e2e2fd80dd612297d1ad69830e3fa9c5ec96799392e820069bdb6caf86662 |
| `a088:s0006` | B1 | 拒绝 | c5f452366fc3533bd65409a4f9c8f3be0ec458481f8ae3d63e032dae46f26db2 |
| `a089:s0011` | B1 | 拒绝 | bda29251fd4bf0e947f3246e607f0f6796526dfc304c3136521fa58f2a0c0584 |
| `a089:s0016` | B1 | 拒绝 | b8d084474c72358a60d09d70cfa743965cf24dca4662e8ca3143d75f86a488ba |
| `a089:s0021` | B1 | 拒绝 | bb40495ac3e0acf85477789258860aaaa05817c0ad160e92e905ce76b6e29471 |
| `a089:s0026` | B1 | 拒绝 | 4979de35c614f4dafb03db725f26018fbe9ac89cd28df6ff530a2efe82858b82 |
| `a000:s1621` | B1 | 拒绝 | 0dfe6556d1e8bbfed03298873b59f2e43fa036c0bc425075412741c6d76ea381 |
| `a000:s1646` | B1 | 拒绝 | e4c0f1ab7b88cb3f3e493708cc3027528560a8525f6f37c449f328b05cdd1675 |
| `a000:s1641` | B1 | 拒绝 | 7f302c252a9568a06753f98fba8b31c107081ccb93931ea18bb8190337dd763f |
| `a089:s0001` | B1 | 拒绝 | 310e6e041a0cd59595a1d8d7eafd0564fea3dc6b24b6178eba5c31fb1a995a7c |
| `a089:s0006` | B1 | 拒绝 | 5ce083b540a6cc7470f41d6a48d439f753b4cb2f3c7a2ba3e53925b31aa3e23b |
| `a000:s1626` | B1 | 拒绝 | 3ca769c786efedb550d24480f04eb376cc9c87f59fbfa58c676dbe270f5a7289 |
| `a000:s1636` | B1 | 拒绝 | a153e0d16ecc907a35f2c571abb68c1813a28fad3eec5bc5dd48d645a5d7c7a3 |
| `a000:s1651` | B1 | 拒绝 | 7119f7e570a418f15e9ba5dcdc4860729c905cd0148502b62632889875d9a46a |
| `a000:s1631` | B1 | 拒绝 | 3304a540ae50c8d28047d6e7dcd7fa2c7aad79c94bfb05b963297ed44947a500 |
| `a018:s0005` | B1 | 拒绝 | 69175afe26c7a5fae07b23f2a5e5dea2242234e33a879c2aed115a18576763e6 |

## 测试、类型检查与覆盖率

最终回归：**119 passed，0 failed，0 skipped，4.15秒**。
其中新增38项（22单元+16真实PG），既有S1表达式/CFG/编排81项；没有修改旧断言。
定向pyright四个新Python文件：**0 errors / 0 warnings / 0 informations**。
全仓pyright实际为 **305 errors / 0 warnings / 0 informations**，全部位于本任务四个新文件之外；
没有修改前全仓基线，不宣称严格证明零增量，也不把定向0错误写成全仓0错误。
按限定写集不修其他窗口/既有文件，原始日志为 `pyright-full.txt`。

| 模块 | 已执行/语句 | 语句覆盖率 |
|---|---:|---:|
| q60_pl_exception.py | 78/78 | 100.00% |
| q60_pl_routine_exception.py | 84/86 | 97.67% |

未覆盖两行是损坏原生handler/USING枚举载荷防御分支；没有通过删除检查提高覆盖率。
原始日志 `tests.txt`、`pyright-targeted.txt` 和 `coverage.json` 在临时回执目录。
真实PG版本160014；合成反例涵盖handler不匹配22012、条件拼错42704、SQLSTATE拼错42601、
非法诊断项42601、无STACKED上下文0Z002、USING缺失调用42883、动态坏码42704、
OTHERS不吞57014/P0004、handler缺失变量42703、handler内异常不匹配同块后续handler23505。
合成正例另核类别匹配、诊断DETAIL、外层重抛和NOTICE；读回合成pg_proc返回类型OID=25。
这些运行结果不提供原函数逐层operator/cast/callee/I/O及分析/重写树，不据此声称§3完整证明。
自有q60-task29-*容器均finally删除及清理匿名卷，收尾该前缀docker ps -a为空。

## 尚未闭合

状态模块只拥有类型状态与数据库版本身份，不求值也不追踪具体标量值；值为2由真实PG见证。
尚缺生产条件表适配、异常前缀全状态提取、异常CFG、每原节点完整span与局部声明归属、
PL语境等价的SQL桥和完整转换链。这些真源在只读模块中，不能在本任务创建影子绑定器来绕过。
因此当前交付为独立异常语义基础及默认拒绝编排，不能称30项完整支持或正式安装验收PASS。

收尾逐字节SHA核对：八个指定只读模块全部与本任务采样一致，8/8无漂移；机器回执 `final-verification.json`。
