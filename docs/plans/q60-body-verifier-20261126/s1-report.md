# S1 无异常标量：结构编排与证据消费

日期：2026-11-26；任务21。**S1完整语义验后尚未闭合：静态可验后通过0，仍拒绝57，实库验收未运行。**
未放宽口径、没有新增扩展、没有启动v7或完整安装集，没有执行任何原业务函数。

## 判断与边界

动机成立：PL validator/离线解析成功不能证明表达式调用、布尔语境、赋值与RETURN转换已经绑定。
已读取 pl-semantics-spec.md（包括§3与§6）、design.md、p0-report.md 和四个只读基础模块。
遵守任务给定的模块分工，但直接证据表明前置能力不足：

1. `q60_body_contract.py` 只有函数级 `BodyInput`、`BodyAnalysisResult` 和树/返回辅助证据，没有
   逐状态PL符号→SQL参数映射、实际表达式类型、布尔转换或逐层cast/I/O/operator/callee身份契约。
   `q60_body_pg_analysis.analyze_sql_body` 是SQL正文辅助取证入口，当前仍默认拒绝，不能拿来当PL桥。
2. P0 `ProcedureNode.line_anchor` 只是行锚，不是完整语句/表达式span；NULL可能被原生JSON省略。
   `Scope` 由调用方显式提供，P0尚不能自动证明局部声明的块归属。
3. S1中的20项存在原生rec/recfield引用，不能把“标量返回”误解成参数无复合字段或不依赖目录。

没有修改这些被其它窗口拥有的模块，没有创建备用重载算法、模拟目录、改写原文或合成业务执行。

## 文件与接口

新增文件：

- `utils/q60_pl_expression.py`：`ScalarState` 保留控制入口与声明身份/完整 `TypeIdentity`；
  `ExpressionRequest` 显式携带原函数、片段、原生路径、Scope、冲突策略、语境与目标类型。
  `SqlEvidenceConsumer.analyze(ExpressionRequest) -> BodyAnalysisResult` 是本模块的严格消费边界，
  使用现有公共契约类型，不是声称I0已经实现的新公共协议或桥。
  `analyze_expression` 验证逐状态类型集合与可见符号一致，区分VALUE/BOOLEAN/ASSIGNMENT/RETURN/
  RAISE_TEXT/DISCARD，保留同后端/根事务/源摘要、parse/rewrite及覆盖/返回辅助回执。
  无消费者返回 `Q60_PL_SQL_EVIDENCE_BRIDGE_UNAVAILABLE`；辅助回执缺失/漂移单列原因。
  即使SQL替身声称accepted，仍返回 `Q60_PL_CONTEXT_BINDING_CONTRACT_REQUIRED`。
  不把扁平conversion_oids当转换链，不声称已经推断表达式结果类型或证明PL转换。
- `utils/q60_pl_cfg.py`：`build_cfg(ProcedureAST) -> ControlFlowGraph`，原生路径标识控制节点；
  构建块、赋值、PERFORM、IF/ELSIF/ELSE、简单/搜索过程CASE、RAISE及RETURN的控制边。
  保留所有条件分支，不剪掉false字面量；CASE无ELSE保留case-not-found终点。
  RAISE ERROR为控制终点，没有handler匹配/异常状态转移。空合成RETURN按落空边处理，
  原文RETURN是独立终点；`can_fall_through` 只检查结构正常落空，不能当返回类型证明。
  S1精确集合循环命中0，所有循环以及静态SQL、动态EXECUTE、集合返回等范围外节点明确拒绝。
- `utils/q60_pl_routine.py`：`inspect_s1(bytes, ConflictPolicy) -> S1Inspection` 只做原文结构盘点，
  不伪造目录/ABI/GUC；`check_raise_format` 按 `%`/`%%` 检查参数数量。
  `analyze_s1(BodyInput, configured, expressions, consumer) -> BodyAnalysisResult` 顺序消费原文AST、
  CFG、P0参数作用域和所有显式逐状态表达式请求；验证源、body_span、scope、源码冲突策略及原生表达式路径。
  范围外ABI/形态、源漂移、桥缺失、完整span缺口一律0A000；coverage逐项记录未证原因，返回证明为False。
  未提供表达式不能获得空集通过。API不访问数据库，不授予安装许可。
- `tests/cli/workspace_migrations/test_q60_pl_expression.py`
- `tests/cli/workspace_migrations/test_q60_pl_cfg.py`
- `tests/cli/workspace_migrations/test_q60_pl_routine.py`
- 本报告 `docs/plans/q60-body-verifier-20261126/s1-report.md`

仅追加 `tests/README.md` 的S1测试职责、命令与样本缺失skip说明，保留其已有修改。
依赖方向为 routine → expression/CFG/P0 → body_contract，不新增运行时装配或反向依赖。
未改 post_create、四个只读基础模块、body_pg_analysis、pin/audit、固定SQL/F0/ACL/writers、
既有v1–v6/runtime-obligations，也未触碰human_session、o20_profile_schema及PREAL测试写集；未暂存/提交/推送。

## 精确清单与逐id静态结论

直接使用 `/tmp/q60_task19/revised-batches.json`，SHA256：
`c84d71092bbb96c9130dd1228ec6ab5c6c0857a0752ddb139776eef84b2fafcb`。
筛选 `revised_batch == "S1-scalar"`，共57个唯一id；没有重算或使用结构投影。
每份source原字节重新SHA256核对原清单，`projected=False`；57/57原文解析和CFG结构检查成功。
这57项没有实库BodyInput/环境/前驱回执，逐项结论来自 `inspect_s1` 的静态缺口，
**不是伪造57份实库请求并声称调用了真实验后，也不是安装或业务链验收。**

原因类别可交叠：

| 类别 | 数量 | 含义 |
|---|---:|---|
| SQL_BRIDGE | 57 | 没有原PL命名空间、参数、语境等价的已验SQL证据桥 |
| SOURCE_COVERAGE | 57 | 缺每个原过程/表达式/声明节点完整字节覆盖，不用行锚冒充 |
| RETURN | 57 | 缺PL返回转换完整链；不把CREATE成功或SQL INSERT转换当证明 |
| LOCAL_SCOPE | 15 | 有实际局部声明，缺P0自动块归属；不计CASE合成变量 |
| FIELD | 20 | 复合输入字段需要真实描述和绑定证据，不按离线占位类型放行 |

主因互斥计数统一为SQL_BRIDGE拒绝57；通过0。下面列出全部id及原文摘要，原因列为全部静态缺口：

| id | 原文SHA256 | 静态结论 | 原因类别 |
|---|---|---|---|
| `a071:s0002` | `921eb3734ecdbe4cb98c87ce0891c07475b8e4f71d04ef90b55205326d5efb93` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a000:s1451` | `606052d22225897e755f007a0c28ec79223a87ba070cf9c24361f2dad3cddd89` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a008:s0015` | `731157e77a85882da715b620be00a7e7c771861ceef81e694eccb1a16f5acd60` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0009` | `ed214af13730b7e7ceacf0f2026324b209cf670fd348646e2bdb46f30ecdec19` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0011` | `268ad4df289b19cfb5068c132b96aff5cb0d68f0b9e6a4ed01696841c9d5ff07` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0013` | `f2d53e856506c288b65d3e732a6a73a77a97bc6ad335fc8a9d8635f147b57f68` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0003` | `e3f1f1836c3f4a1483adf2b297296a804537f3891d6347a7719700887623e342` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0005` | `52639632caeb9b387bee5af730c3c4ec78a90c9a7670268e8941e00b71609acf` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0001` | `edccad60d6c2b2dc49a0867ee80c63dcc4a51ce17f591995d5cc7223671dbbfb` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0017` | `c9685b7d4d25199a5266d7f2c8b784c918a045cd2ee931b662349f2455865233` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0019` | `46debf2b144855c687f0e113c7125d2b354e8de981ed0d75f7c5b9a4a20ad6c8` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0021` | `a35743e9d9f9e80c673f2f84fa1b9baa7d525602e8f42d23dada7c74efce4289` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a000:s0018` | `9304b7d74101ac1e69294d09f9a18ea9c6e50e6b403cb8b3da9a5ae318f474b2` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s0043` | `4cbb4e38f67d4c8cc505b1fda979042d3dc6e04131f2254254ad3eda3a65c67a` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s0053` | `ca3ec649343a81d0c73f9c6b08b1b064c6b24aedd037b0623df69201b850b369` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a008:s0007` | `da44ec16f996d18553fd9e0f529579399f152d812a4e5a11fc22283aeebed432` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0023` | `c64c7b0a93f5f3455b7148ac6fbda89ec00948801981245d9472daa8110bda9b` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a008:s0025` | `69a0c691e84a9d1696b5931f278e7036dcc1eb935873a483aa0423409081e2fc` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a000:s1423` | `c232f57f208034b36f138add4a71b30a53aa8fdf0efa21bfe7e2d7254234aeb3` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a000:s1596` | `273346626d24f6da91370d408d9e85408dd9c23917d9072566601dd19615a1a7` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a004:s0014` | `380c00978957cd80d757ca76d020009c138b778f2c770f58d9e4ae978557f416` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a004:s0017` | `0f0ec7f098f6881f708f21f1726853b62cd7b3c97bd17c6a927bc638a52d13f1` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1676` | `05d272f0860a87dfd0c3b74096b75b21d1af41f91d1cdab88a9c85ad664d9b03` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a000:s1591` | `0b3aa532eb4dc926212f74121b31a19cb6276736063a4b026822fd0fc8010065` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1771` | `257c6a355760b7714ee29fe9fac4f1a92a9b4f313948f96cd56da531b9824994` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1776` | `4ec55b22aabd62a6d2a47104631c5a9629f52769dbed6aadab5d3996cd3e8d40` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1781` | `24db3f5d87cddb63bf3803e21cb83be9d02b8e442ca76ee05933c6589da6dc6d` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1786` | `1975d77bd7e5ea72041de45d63fcda7e1fc78a166055dfb3e9afa7acc9e243d7` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1791` | `909fdf983e128e0503d67e3a5b156d4e5cbd12f0a16b3e6a355d178bf7b3d77e` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a002:s0009` | `43f8ae8ce0b47336d653474327f73b3f936f5868e732fbed61b567630aa205a3` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1794` | `29e5f98af49afc9cb2d6d35c4cc31c0e248096d6ebfcca381f985b710a303039` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a000:s1797` | `66f7f61cfdd81b69e368811c879f57db84c9cf306fde54ac5760e5c625bca2d4` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1800` | `6181e9012fd20db9f7a32eb5879dcbaba866f3520339c11a4f093e94e80f5497` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1803` | `2f4021b57a0ec7e1260b2cdd514aa284a58928a3aa55930bfae8b8c5022167b0` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1806` | `b124dbb9cd69eeabe6c7038127449b1ed78c5f98d24205a4850a585ab1a19c88` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1809` | `7e23dcc35c3f5af0a4e34294088eb0322bb7247a8869f0653fdbdb1629574a0c` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1812` | `892f1525aa34cf229ef2d7a6017d80788d9bd7234bb1c3cd7f9fc2334520c9c5` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1815` | `558a0546079ef8adfe6a42117eed9cd4441bfb1dd43592f179925b287ede6502` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1818` | `7aad678436948bc1983449a978bc5f4a9c1c7b3082485499c5f98730a93b2167` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1821` | `0e368a7664eb212aca8a3e5d7775ba4b2895e659418649096cc9a3ec9db7854d` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1824` | `4e412b9e033debe8cbdf3a2ca0334b3859b36d81358b0a59a0cce3ab23cec165` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1827` | `23f364fabdcef4ce63231523916dd628e9072c948ae46128f018aa50b2acb326` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1830` | `db820db39bd804f5b1c41ad15b459ba06e890861b967a66e2d0e9fda8922d9a5` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1833` | `3ea758c7988b5f78869e07f5de1a80b5c0fa225aed7fa99f5d3a9eb483860c82` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1836` | `eb6d436bc556ed601cc4e670bed8a1a2247bc46348a46e90605f39e4eb14470b` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1839` | `45724dc49d18f551631e559df5e7e5afc7fa13a4e12f7bdb258cd21386cb89b5` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a000:s1842` | `e92957d65c82168c04386939ad0b433052334c8be52bc3d169c3fdd74d7adf3b` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, FIELD |
| `a018:s0001` | `055f0401ccdd1acb1c11786d6d086d5057ea9244b75d5ed0ffdfb399c4ad78f4` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a018:s0002` | `976a856db25614af57bf5782ad8ce931d543af1549d6b929b43feb2bd468e454` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a018:s0003` | `91642cd18c0de4546bbccb07ad6fd57dc0c94953935d296c87439f93f7729915` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |
| `a019:s0001` | `06aeccc1db4bf4a42bf3262018541771aa9f48d152612de463c9e9d05c812a76` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE, FIELD |
| `a041:s0003` | `4e19fd81a36c33822dfa31b57a475156fe5f2bb7dc9c2c39ef55bf1efa04b043` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `a122:s0030` | `4abd73b1f17807faea8bc946b79e69df098a00819d0962f42b480e4f74c65808` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `provider-input-v2:c14` | `0fe36d7626181103fd86205c98b624a62ad6007baeb994388e94115c6b9e963d` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `provider-input-v2:c15` | `878f7be724a639289f6ce9146ac02639243169f6ef7644178f7429bf6cf9535f` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `provider-input-v2:c16` | `4ef33c247c47e4b3ce960757b686069e68feec0767db2ae684d29369753bdade` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN |
| `provider-input-v2:c17` | `0cf5745f57b6790154d12cbb6969d2c329a88886d046d373f057aad3af237521` | 拒绝 | SQL_BRIDGE, SOURCE_COVERAGE, RETURN, LOCAL_SCOPE |

## 验证实数

在 `.venv` 激活后运行：

```sh
pytest tests/cli/workspace_migrations/test_q60_pl_expression.py tests/cli/workspace_migrations/test_q60_pl_cfg.py tests/cli/workspace_migrations/test_q60_pl_routine.py tests/cli/workspace_migrations/test_q60_pl_ast.py tests/cli/workspace_migrations/test_q60_pl_scope.py tests/cli/workspace_migrations/test_q60_pl_tupledesc.py tests/cli/workspace_migrations/test_q60_body_contract.py --cov=utils.q60_pl_expression --cov=utils.q60_pl_cfg --cov=utils.q60_pl_routine --cov-branch --cov-report=term-missing
pyright utils/q60_pl_expression.py utils/q60_pl_cfg.py utils/q60_pl_routine.py tests/cli/workspace_migrations/test_q60_pl_expression.py tests/cli/workspace_migrations/test_q60_pl_cfg.py tests/cli/workspace_migrations/test_q60_pl_routine.py
pyright
```

- 受影响纯单元回归 **144 passed，0 failed，0 skipped**，含新增S1 **81项**和P0/公共契约63项。
  首轮新增测试为80 passed，随后补充ABI参数数量及CASE合成变量回归后最终81项。
- 本次六个Python文件定向pyright：**0 errors / 0 warnings / 0 informations**。
- 全仓pyright：**305 errors / 0 warnings / 0 informations**，全部诊断均在本次六文件之外。
  主要涉及Docling导出、Playwright/S3可选依赖、Streamlit类型及既有接口/测试签名。
  没有修改前全仓基线，不声称已证明全仓错误数量零增量；也不把定向0错误说成全仓0错误。
  按限定写集没有修复越界文件。全仓命令的原始文本在 `/tmp/q60-task21-pyright.txt`。
- 原始测试输出 `/tmp/q60-task21-tests.txt`，覆盖率JSON `/tmp/q60-task21-coverage.json`。

| 模块 | 语句覆盖 | 分支覆盖 | 合并覆盖（含分支） |
|---|---|---|---|
| expression | 71/71，100% | 18/18，100% | 100% |
| cfg | 122/122，100% | 35/36，97.22% | 99.37% |
| routine | 76/77，98.70% | 25/26，96.15% | 98.06% |

正例针对支持的结构/格式和请求协议；对抗反例覆盖源/根事务/后端/证据丢失、参数状态、
三策略及源码指令、IF/CASE不可达分支、RAISE格式及USING调用、RETURN转换延迟、
范围外异常/循环/动态/静态SQL。不存在“完整语义接受”的虚假正例。
已有P0三策略SQL列冲突测试一起复跑；S1不自建名称冲突或重载规则。
未新建PG集成测试、未启动容器：本批新增结构与拒绝边界不声称获得新的真实PG类型转换证明，
任务19已有PG语义探针仅用于理解规格，没有借用为本次实库通过。

## 与规格的偏离、风险和技术阻塞

当前交付是可独立调用和测试的S1结构/消费/拒绝模块，**不是完成57项语义支持**。
§3要求的逐状态表达式结果类型、完整PL转换链、调用绑定、布尔转换及源节点覆盖仍未闭合；
这部分严格拒绝，不能用新增测试数/覆盖率/AST成功数代替。
生产PL证据桥和共享公共契约字段尚未就绪；P0完整span与局部块归属也尚未就绪。
在只允许新建本任务文件、禁止修改这些真源的约束下，无法诚实补齐这些前置证明。
没有绕过阻塞或扩展范围，后续需由对应所有者提供严格协议/证据后再补生产适配和验后通过路径。
循环在S1精确57项中为0，因此明确留给S5；没有创建S2异常模块或实现handler状态。
没有独立代码审查或H/M/L闭合声明，没有宣称实库、正式安装、ACL或业务链通过。
