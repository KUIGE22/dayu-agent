# B1-C1 已修订，待独立源码复审

R1 独审列出一个中项，安装事务只核过新 LOGIN 的成员、建库建 schema、函数可达性和原 owner 权限，遗漏已有业务关系经 PUBLIC 等来源赋予两个新角色的实际表列权限。原独审 SHA-256 为 `4403206c2e60a044e6e76defc2a71b697b6ca04697cb0f88a3f807b8e222aa6f`，原实施文书为 `bca80cb73dd63440422254125af97b732dec19c2f77e4e90b9a2dcfbb4600e31`。二者保持冻结。

## 变更

在原安装事务末段的 `$isolation$` 中，以刚创建的 relay、recovery 两个角色的目录 OID 逐项核有效权限，发现误授仍抛出原 `55000/B1_INSTALL_ACL_INVALID`。校验只读取目录。业务关系存在表、列或序列授权时，即使该角色缺少 schema USAGE 或表启用 RLS，安装仍拒绝。失败由原事务回滚两角色和全部 B1 对象。

- 冻结 bootstrap 的业务基表在 dayu_platform，原 v6 的 001_schema.sql 创建 dayu_shadow_execution。两者均从 PUBLIC 撤销 schema 权。检查所有名称以字面 dayu_ 起始的既有业务 schema，包含 Job、组织、attempt、lease、ARC、预算/预留、Q29、Q30 以及同 namespace 的其他原关系。B1 自有 schema 名为 staged_o20_b1，按原精确 ACL 管理。pg_catalog、information_schema 与 public 的内置/扩展读权限不进入业务表扫描；既有全部 schema 的 CREATE 检查仍执行。
- 对普通表、分区表、视图、物化视图和外部表检查表级 SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER，并对各有效用户列逐项检查 SELECT/INSERT/UPDATE/REFERENCES。序列检查 USAGE/SELECT/UPDATE；原业务 schema 的 USAGE 也按两个角色分别核算。上述判定调用 PG 有效权限函数，包含 PUBLIC、成员关系及所有者权。
- 新增参数化安装负例覆盖 PUBLIC 列 UPDATE、整表 SELECT 和序列 USAGE。在专属库原发行完成并冷读后，测试预先提交对 dayu_platform 中独立空表或见证序列的误授。空表与原 Q29 同属一个 namespace 且 relkind 相同。测试不向 Q29 本体授予新权限。独立 DDL 观察器在正常安装创建 schema 后读取该次两个新角色的实际 OID 及四个原生权限结果，通过不含秘密的 NOTICE 保存到测试进程。预期列 UPDATE 为真时表级 UPDATE 仍为假。核固定拒装 SQLSTATE/主消息、事务外两角色和 schema 缺席，并冷读原 Q29 OID、ACL、原 guards 及误授对象 ACL 均与安装前一致。候选 SQL 无清理既有 ACL 或放宽旧 guard 的分支。

## 冻结和验证

|原件|字节|SHA-256|
|---|---:|---|
|新 SQL|36878|`1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8`|
|新 integration 模块|68441|`a0d4e6aa70745111f19df276baa3a12d7188db53be9f12812d379e278dfd5d6c`|

原 R1 两源码和 implementation.md 已写入外部 QA `qa/b1-source-candidate-r1-copy/` 并回读核验，manifest.json 的 SHA-256 为 `d1776b2e0c4f11c1b56029c74383da0dd5ccb78b98f5d7c46b93e7c46dedb495`。第一次归档命令在写文件前因系统解释器不支持 zip(strict=True) 退出；使用项目解释器复核空目录后完成归档。

静态核对确认 SQL 的新增处仅在安装末段，既有三个 reader/授权函数的完整字节沿用 R1。Ruff 退出 0；指定项目解释器的 Pyright 原句柄 21404 退出 0，0 errors、0 warnings。Python AST 识别出 13 个测试函数，按源码参数化预计 16 项。12 份冻结来源、10 份文书和 90 项源资产摘要再核一致。

本轮未执行数据库或 pytest。实际 ACL、NOTICE、回滚/原误授保留、目录与锁等结果仍由单独获准的原生 PG16.14 验收负责人采集。B1-C1 的关闭须由原独审员复核；原目标及完整运行验收保持待证。
