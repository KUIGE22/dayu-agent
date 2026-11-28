# CHECK 原生绑定见证

CHECK 的接受判据为两个独立 PG16 解析结果及其目录绑定一致，不再比较手写规范化的源 AST 和反解 AST。
固定 SQL 原文字节、原迁移锁、逐步 completed 前驱和成熟创建后目录差集仍是外层必需条件。
本工具不签发 I/安装回执；`installable` 与 `live_acl_verified` 不由局部验证成功提升。

## 先矩阵、后实现

`check-normalization-matrix-v1.json`：728715 字节，SHA-256
`532d37308b776230b46aa71667195b180880d45b495d4fbcc3b885fa12634bfc`。
原始 stdout：`workspace/tmp/q60-check-normalization-matrix.log`，实跑 `1 passed in 14.77s`。
矩阵覆盖 17 类、34 个真实 CHECK：14 类观测往返一致但不构成语言安全证明，
2 类旧判据不支持，1 类发现旧数值归一化碰撞。

- 原 p1607：源负数常量被 PG 绑定为 int4；实际运算符 `430` 为 `int84ge(bigint,integer)`，实现函数 `479`。
- 38 位尾数 98/99：旧 canonical 相等，但 PG 原生 CONST Datum 不同；仅证明运算符集合一致不能拒绝错值。
- 非列无 typmod 转换：PG 完全消去转换后，两份原生绑定相同，不能再声称其句法差异可从 conbin 检出。
- 列类型、空转换、隐式 text、BETWEEN、括号、字面量补类型、CASE、ARRAY 等由 PG 自身解析，不逐项猜测等价规则。

矩阵的原 conbin/节点/目录样本只供取证。生产解析器是独立封闭实现，不使用正则取证列表作为接受依据。

## 接受路径

1. 在原 I 根及实际 DDL 之前分别独立读取核心目录摘要和解析环境；不能在验后现读冒充前像。
   核心摘要包含 namespace、类型及 I/O、函数、操作符、collation、核心 cast 与数据库排序语义。
2. 实际 CHECK 前拒不安全路径、启用的 event trigger、保护面旧父表、继承/分区、非普通永久表、
   未枚举类型/domain、未知原生源节点和非批准函数/操作符。只允许有限安全核心输入闭包，不泛认 IMMUTABLE。
3. 经原执行器执行固定原 SQL 一次；原约束身份、flags、列、隐式对象与完整目录差集照常核对。
4. 从独立原 SQL 提取原表达式，在同一父表上用唯一名称 `ALTER TABLE ONLY ... ADD CONSTRAINT ... CHECK (...) NOT VALID`
   取得期望 conbin。名字冲突拒绝，不收养既有对象；不从 actual 反解生成期望。
5. DROP 前核实唯一新 CHECK、旧目录不变、父 relchecks 精确 +1 及新依赖仅在解析绑定闭包内。
   `NOT VALID` 只免存量行验证，不被当作没有 event trigger 或类型输入副作用的证明。
6. 逐 OID 验两树绑定为受保护核心目录对象，Var 对应实际 attnum/atttypid/atttypmod/collation，
   操作符对应其实际实现函数，CONST ABI 与目录一致。
7. `DROP CONSTRAINT ... RESTRICT`，不使用 IF EXISTS/CASCADE；全目录必须恢复为 actual-after，路径恢复并读回。
   最后仅去 location，比完整原生树。值、NULL、参数顺序、转换、操作符和函数 OID 不舍弃。
8. 差异保持 `55000 / Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:<name>`；未知形态为 0A000。
   原 PG 错误不被失败事务内的清理查询掩盖；外层整根回滚后核完整目录、TOAST、依赖、ACL、history、anchor。

见证是显式验证 DDL，不计入安装步骤；成功返回真实见证 OID、dropped/catalog_restored 与独立绑定证据。
整个路径依赖同一受信 PG 后端的编译结果，不证明恶意 PG 内核正确，也不声称支持 PG 全部表达式节点。

## 语法与权限边界

原生节点白名单为 VAR、CONST、OPEXPR、DISTINCTEXPR、FUNCEXPR、SCALARARRAYOPEXPR、BOOLEXPR、
NULLTEST、BOOLEANTEST、RELABELTYPE、ARRAYCOERCEEXPR、ARRAYEXPR、CASEEXPR、CASEWHEN、CASETESTEXPR、COLLATEEXPR。
未知 tag/字段、缺失/重复字段、畸形 Datum、越界输入和尾随内容全部拒绝；只删除声明的 location。
ROWCOMPAREEXPR 即使 PG 合法仍被拒，不能从一次实际创建成功扩张白名单。

允许的核心 base 类型及其真实数组是有限集合；reg*、domain、composite 等输入未获允许。
源显式函数限 convert_to、octet_length、div、char_length、extract；不是任意核心函数均可执行。
核心目录每次独立现读，没有跨调用/连接缓存；同 OID 的元数据或实现漂移仍与原根摘要不符。
原来源与旧 F0/staged/PREAL SQL 字节未改，现有 ACL 未扩张。

## 实际局部验证

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_q60_pg_node_tree.py tests/cli/workspace_migrations/test_q60_check_binding_catalog.py tests/investment/test_architecture_boundaries.py -q
python -m pytest tests/integration/investment/test_b0_q60_native_check.py tests/integration/investment/test_b0_q60_identity_cast.py -q
python -m pytest tests/integration/investment/test_b0_q60_native_expression.py tests/integration/investment/test_b0_q60_constraint_post_create.py -q
```

真实输出分别为 `463 passed in 6.40s`、`16 passed in 81.86s`、`20 passed in 45.09s`。
冻结后完整 `tests/cli/workspace_migrations`：`902 passed, 1 skipped in 217.80s`，
原日志 `workspace/tmp/q60-native-check-cli-final.log`。此前 source pin 漂移导致的
`578 passed, 1 skipped, 1 error in 178.50s` 保留于首轮日志，不抹成通过。
独立 `runtime-obligations-v3.json` 记录四份当前源码后继与六份新增来源钉；旧 v1/v2 原字节不改，
767/100 仍是历史策略基础义务，不因纯重放通过而变成运行期验收。
目标 pyright 为 `0 errors, 0 warnings, 0 informations`；独立源码链复核 H/M/L 为 0/0/0，不替代真实闭包验收。
测试含原 p1363/p1607、错 typmod 双向、38 位错常量、未知节点、路径/domain/event canary 零执行、
同 OID 核心 ALTER COST、见证额外对象、DROP 原 42704 和全根恢复。
恢复比较针对约定完整目录投影、核心目录摘要、解析环境、TOAST/依赖/history/anchor；不宣称全部业务行或数据库物理字节快照。
仅内存删原生比较核心后，两条原错误实际值/typmod 负例出现 DID NOT RAISE、子进程 exit 1；磁盘源码不变。

## 保留的风险

键、索引/策略仍使用旧共享 canonical；CHECK 后继不自动修复其既有数值精度风险。
旧策略两个 CASE/EXISTS 负例的错误码契约差异保留，详见 `identity-cast-README.md`。
外部前置、实现冲突及未实际运行的步骤仍分别阻断/牵连，不用本工具局部测试数字消除。
完整闭包观察由独立后继 JSON 记录，不能使用历史 v3 或中间态日志冒充本次源码验收。

## 冻结后真实闭包 v4

唯一日志 `workspace/tmp/q60-native-check-dependency-closed-final.log`：`1 passed in 2872.04s`。
此探针 PASS 表示首错及保护边界记录正确，不表示安装通过。
`dependency-closed-run-v4.json` 为 81814001 字节，SHA-256
`e42a634dc5da09f5a44c5c9d177227b000f108df21707d9881637aa067885843`。
对应 `body-order-native-check-v1.json` 为 39516291 字节、SHA-256
`b8467c721f0f1cce55a1ab52a872af7aa06c63eddc9efa27e116844f6989191a`；
`install-order-native-check-v1.json` 为 17748524 字节、SHA-256
`1ab92948fc04654f12dcdd4c4d6db037f553aad7797bc07dc3d748d02cc806a4`。
三份均已回读校验 JSON、大小及摘要，不覆盖历史 v3 或旧图。

| 项目 | 实际观察 |
| --- | --- |
| executed / passed / failed | 2447 / 2446 / 1 |
| blocked / tainted / after-stop | 118 / 559 / 3775 |
| 已通过类别 | 1 个原 I 准入、87 table、2334 constraint、24 grant |
| CHECK 原生见证 | 全部 1628 个源 CHECK 身份与真实通过身份集合精确相等，无多无少；见证全部 DROP 并恢复目录 |
| 原 p1363 / p1607 | 均为 native CHECK pass |
| 新首错 | ordinal 2454，a015:p2443，index:dayu_platform.ix_q1_outcome_readback |
| SQLSTATE / 原消息 | 42P07 / relation "ix_q1_outcome_readback" already exists |
| 80 项词法兜底实际到达 | 0（11 blocked、23 tainted、46 after-stop） |
| baseline / restored SHA-256 | f7a02266a455d19a17303511fa782718213d1caaf2dc7c4c7619481b65a11241 |
| retained_objects / flags | 0；installable=false，live_acl_verified=false |

本轮比 v3 多通过 831 个单元；2334 个约束不包括仍因 extension 阻断的两个 exclusion 约束。
新首错不是 CHECK 规范化差异：真实 I 基线已经有该显式索引，OID 17885；F0 原安装源
`dayu/investment/storage/migrations/_f0_outcome_schema.py:47` 创建它，
`dayu/investment/storage/migrations/_f0_upgrade_ddl.py:99` 进入该安装路径。
P1 selector `[1112516,1112937)`、SHA `df3d2e5cec6991ba4636b61cf4a307c619dacc4f3df93f04af0c798d8970d131`
又声明同名索引，原生重复错误因此保留并停止，没有 IF NOT EXISTS、吞错、收养或跳步。
已存在对象的全量来源和逐对象等价性属于后继 F0-provided 工作单元；本 v4 不据存在性删掉创建步骤。
