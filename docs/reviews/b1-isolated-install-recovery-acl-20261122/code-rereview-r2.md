# B1 原生首轮后的测试调用修复 · 独立复审 R2

## Findings

**未发现本次测试调用修复的实质性问题；开放 H/M/L = 0/0/0。** 修复符合已观察到的客户端占位符失败路径。原B1-C1源码关闭状态保持，不重审或扩展本片合同。

本结论只允许总控据此继续下一门裁决，**不是最终16项运行通过**。本审查未执行pytest、PG、VM或网络，没有重开原运行，也不发运行GO。

## Scope 与冻结输入

本机系统时钟：2026-11-22T10:04:16.835884+08:00。仅复核新测试第1305–1322行调用参数、原DDL字节、项目实际驱动路径及原生首轮记录。唯一新写入文件为本报告。原产品SQL、原审查与其它测试语义不变。

|对象|字节|SHA-256|
|---|---:|---|
|产品SQL|36878|1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8|
|修后测试|68490|c6e224d83a7d44a918fc692e833a4cd15d325e881a28fb00944cc0f4d4ad1c9e|
|fix-r2.md|2792|0510f4fce5917485f9bf39de7c164c63cdbc39474afe3d9a84cec0a084991f8c|

外部 `qa/b1-pre-placeholder-fix-copy/manifest.json` SHA `68631a1d392d5b5d0793fdf09b3f4f5ed885e6c2a3b7ed0fe383385c7fa70fe5` 及其中原四件的大小/SHA独立核对一致。原测试为a0d4e6aa…，原源码复审为661e58a6…，原证据不覆盖。

## 直接复核结果

1. 文本diff只有为创建 `b1_acl_witness.observe()` 的 `exec_driver_sql` 新增 `execution_options=issuer.archive._NO_PARAMETERS`。从新AST删除此唯一keyword后，与归档旧模块AST逐节点完全相同（不计源码位置）。没有改16项参数/断言、误授权方式、见证NOTICE、安装事务或cleanup。
2. 新旧调用第一参数的DDL UTF-8均为1094 B，SHA `1a0541bad147941eb1790fbad66b7640282105cac756b39902a01cff7a882f25`；六个百分号原样保留。没有通过改PL/pgSQL正文或减少观察字段规避失败。
3. 原 `test_b0_o44_replay.py:41` 定义 `_NO_PARAMETERS={"no_parameters": True}`。项目当前SQLAlchemy安装源码 `engine/base.py:1944–1953` 对无实际参数且context.no_parameters为真走 `do_execute_no_params`，`engine/default.py:954–955`以 `cursor.execute(statement)` 执行；PG psycopg同步dialect继承该路径，没有同名覆盖。新调用未提供参数包，故不会再由空DBAPI参数触发对PL/pgSQL百分号的参数占位符解释。此为本机现有库源码核对，未建立数据库连接。
4. 产品SQL摘要与上一已审候选完全相同。凭据流程、既有13项测试语义、RC/RR与异常分路、原90源保护及原业务ACL/guard均未被本次改动触达。

## 原生首轮与当前待验范围

独立只读核对 `b1-native-acceptance-1/native-result.json` SHA `7c23323c21011173293c0bff664e3a928326b7235972b1ae8d1073e0dedb9be1` 与JUnit SHA `cdd628f47cdd32d42cf72b2553afee37b2db042b6e35a419ad0602d668ac6b3a`：16项，13通过、3失败、0错误、0跳过。三失败分别是column_update、table_select、sequence_usage，trace都指向第1305行的客户端 `incomplete placeholder`。

三参数例当时在创建观察函数的驱动调用中止，尚未执行其后误授语句、B1安装和有效权限/回滚断言。它们不能算安全负例通过。首轮已过13项归属旧测试输入，保留原结果；当前修后完整16项尚未运行，不能把旧13与静态修复拼成最终16通过。

后续若总控另授一次新输入下的16项完整运行，必须记录该轮实际SQL/测试摘要、三负例的真实OID与权限位/拒装/rollback/原误授及guard保留、其它正负读取/锁矩阵和资源清理。预期外结果仍保留，不能重试替换原件。实际Q29.state定向误授未新增，也不据此写作已运行通过。

## Open Questions / Residual Risk

Open Questions：无。本次只是修正原始客户端调用方式，不含新权限或架构选择。

Residual Risk：修后SQL能否在三负例实际走到观察/拒装/回滚，需要下一独立运行证明；现有Ruff/Pyright零是作者静态记录，不替代该结果。原完整O16/cohort、A2、独立Host证据与消费/provider/Q32等范围仍不属于本复审。到此停止，不aggregate、commit或push。
