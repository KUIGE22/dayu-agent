# B1 首轮原生验证的观察函数调用修复

第一次 PG16.14 运行收集 16 项，13 项通过，3 项失败，0 项跳过。三份 JUnit traceback 都指向原测试第 1305 行，错误为客户端 psycopg.ProgrammingError，主消息以 `incomplete placeholder: '%'` 开头，无服务器 SQLSTATE。原始结果 SHA-256 为 `7c23323c21011173293c0bff664e3a928326b7235972b1ae8d1073e0dedb9be1`，JUnit 为 `cdd628f47cdd32d42cf72b2553afee37b2db042b6e35a419ad0602d668ac6b3a`。首次记录确认测试输入前后一致，自有资源已清理。

|原参数例|实际停止位置|仍待验证|
|---|---|---|
|column_update|创建 b1_acl_witness.observe() 的驱动调用|空表列级 UPDATE 见证、拒装和回滚|
|table_select|同一调用|空表表级 SELECT 见证、拒装和回滚|
|sequence_usage|同一调用|序列 USAGE 见证、拒装和回滚|

PL/pgSQL 的 RAISE NOTICE 文本有六个百分号。原调用没有指定无参数执行，psycopg 在解释 DBAPI 参数占位符时中止。三个场景都在误授语句、B1 安装和有效权限断言之前退出。

此次只为该 exec_driver_sql 调用增加 `execution_options=issuer.archive._NO_PARAMETERS`，复用原夹具的 no_parameters=True。项目环境的 SQLAlchemy 在没有实际参数且启用该选项时，走 do_execute_no_params，调用 cursor.execute(statement)。新旧观察函数 DDL 的 UTF-8 均为 1094 字节，SHA-256 均为 `1a0541bad147941eb1790fbad66b7640282105cac756b39902a01cff7a882f25`，六个百分号保持原字节。

## 冻结输入

|文件|SHA-256|
|---|---|
|产品 SQL|`1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8`|
|首轮测试文件|`a0d4e6aa70745111f19df276baa3a12d7188db53be9f12812d379e278dfd5d6c`|
|本轮测试文件（68490 字节）|`c6e224d83a7d44a918fc692e833a4cd15d325e881a28fb00944cc0f4d4ad1c9e`|
|首轮 fix-r1.md|`5e54f25ed2c29000f5a9792564fba586121242f17ff7195ada7d53403f4aaaf5`|
|首轮源码复审|`661e58a6e179ec34bd2de829093c365519fc46de2e2b325e4df70f86eefef4c9`|

改动之前已将首轮 SQL、测试、修复文书、源码复审逐件归档至外部 QA 的 `qa/b1-pre-placeholder-fix-copy/` 并回读核对，manifest.json SHA-256 为 `68631a1d392d5b5d0793fdf09b3f4f5ed885e6c2a3b7ed0fe383385c7fa70fe5`。

## 本轮验证

Ruff 退出 0；Pyright 指定项目解释器，原句柄 58442 退出 0，0 errors / 0 warnings。逐字节对比仅增加上述调用参数；从新 AST 去掉该关键词后与首轮模块 AST 完全一致。13 个测试函数、预计 16 个参数化测试项及全部断言保持原样。首次通过的 13 项归属首次输入。本轮未运行 PG 或 pytest。候选待独立复核，后续 16 项的全新运行须由总控另行授权。实际 Q29.state 定向误授未纳入本次修复。
