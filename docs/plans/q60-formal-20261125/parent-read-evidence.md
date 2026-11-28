# 最窄 Job reader 与 O15 受控读段后继

## 范围与精确边界

本片只新增两个生产 SQL、独立摘要清单、Python 资产/安装校验与专用测试；不修改 F0、M3、固定 staged/PREAL、extension manifest/catalog/scope 或既有权限。它不是完整 Q60 installer、B/I 并集签发器或经济端到端证明。

原件为 `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql`，全文件 18,701 字节，SHA256 `27489b14d093fcb3b4e5b7ee8bb487312927c8ecc560c2f5ba35b3d666f97482`。

- 原 Job definition 读取在第 77–84 行；第一条 INSERT 在第 181 行。
- 独立保护更大的第 86–231 行：从 `SELECT x.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions AS x` 到原函数 `END;`，共 12,049 字节，SHA256 `22eaf9c09342a2d7d369556c37ff47752a1f3036b0b0150363adb2487071cb04`。包括经济校验、重放、codec 调用及全部实际写入后缀。
- 获批变化仅为 BEGIN 后加 reader 元数据守卫，以及把原 definition SELECT/NOT FOUND 段替换为最窄 definition reader 调用。Python 逐字节重建唯一允许的新 prosrc；不是仅检查几条 INSERT。
- **原函数整函字节发生变化**。原 prosrc SHA256 为 `12ccfcc4e5fc9d783717743e72e6fcdc612c226f23b573a0b2fa875ad4f276a6`；后继为 `c3a1f074a60e7b384b3fe49577c12800a026514be771b2b35a67a7f77ef32669`。不得将写块保护表述成整函未变。

## 新读接口及权限

新 schema `dayu_q60_parent_read_v1` 归原真实 F-owner，app 只有 USAGE、没有 CREATE。两个数据 reader 归既有 `dayu_platform_app`，复用其原 Job SELECT/锁权限；不向任何旧表/函数加 ACL，不新增角色或成员关系。新 reader 的 EXECUTE 只属于 app 和 F-owner，元数据 guard 归 NOLOGIN/NOINHERIT F-owner。

| 接口 | 显式返回列 | 凭证与语义 |
| --- | --- | --- |
| `read_execution_lease_v1(uuid,uuid,uuid,bigint,text)` | job_run_id、attempt_id、fence、lease_expires_at、deadline_at | 原租户 GUC、实际非 super/非 BYPASSRLS app LOGIN、READ COMMITTED；真实 raw lease token、attempt/fence；原 Job→attempt→lease 锁序；锁后 fresh clock 检查当前 attempt expiry/deadline/cancel/lease release 与原 shadow definition profile |
| `read_t1_definition_v1(uuid,uuid)` | definition_id | 同一 app 身份族和原租户；只复核原 T1 definition 十个必要字段，缺失保持原 23514 错误 |

定义 reader 不伪造租约证明：原 O15 ABI 没有 raw lease 参数，完整调用者治理仍归原私有调用链；新 lease reader 也不冒充完整 request/actor/IAM 授权。精确读取表/列全集另固定在清单和独立代码常量中，禁止 `SELECT *` 与列扩张。

读取前，F-owner guard 检查 reader owner、输入签名/输出列、EXECUTE ACL/grantor/grant option、SECURITY DEFINER、语言、volatility/parallel/strict/leakproof、cost/rows、proconfig、prosrc 摘要及 schema owner/CREATE 权限。异常先报 `Q60_PARENT_READ_CONTRACT_DRIFT`，不进入 Job 读取。

app 自有 reader 的正文替换需要新 schema 的 CREATE，实际 PG 测试必须证明被 42501 拒绝；不能把 app-owned 等同于 app 可随意替换正文。但 app 仍可 ALTER 自有函数属性或尝试删除/重命名，这些由 guard 拒绝；本片没有宣称全局 DDL/event-trigger 防并发篡改。F-owner guard 自身的正文、owner/ACL/config 由独立清单与安装侧直接目录读取固定；F-owner 不可被 app SET ROLE。bootstrap 不属于 runtime 信任主体。

## 安装契约与尚未覆盖的完整发布

`admit_parent_read_migration(connection, witness, authority_anchor=...)` 在同一根事务入口校验原锁、真实 bootstrap、真实 anchor/PBFEI/history 及公共头 0010。返回值仅绑定该原连接/原锁/原根，不是新 I，不能跨根复用。

两安装函数接收 `admission=`，不重复 acquire。先验证全部固定资产，再应用；同根精确重放返回 False、不重写函数；属性漂移不自动修复。第二资产失败由安装函数回滚整个调用根，包括已创建的 reader、类型和 schema。

新增对象会引入真实 F-owner 依赖。没有正式扩展声明时，下一根的原 history 校验必须继续拒绝 `MIGRATION_AUTHORITY_IDENTITY_CONFLICT`，不得过滤依赖或伪造回执。本片测试明确保留这一拒绝。**主安装链仍须在根提交前完成目标扩展后像/B/I 精确并集，并在新根使用正式声明准入**；不能将本片同根重放称为已经完成跨根正式发布重放。

## 测试设计与证据状态

- 纯单元逐一翻转受保护后缀的全部 12,049 个字节，每次必须拒绝；这是一个测试里的 12,049 个变异，不虚报成 12,049 项测试。独立测试读列扩张、整行读取、重复查询、边界/编码损坏、文件/清单自我改签与缺件。
- PG 用独占临时 PG16.14，从原八迁移经原 provision/anchor/UUID/Alembic 生成真实 0010/I；不 stamp、不使用诊断 bootstrap、parentdelta 或 fake I。
- runtime 使用独立实际 LOGIN，仅测试部署授已有 app 成员关系，基线在该部署之后采样；生产资产不创建登录或修改成员关系。
- O15 编译测试仅摘取独立固定 P1 原件中八条真实 TABLE 定义以提供 composite 行类型，编译原 O15，再应用后继。**这些是最小类型夹具，不是完整正式 Q60，不执行经济写入，不充当生产前驱闭包。**
- 漂移测试包含函数 owner/ACL/grant option/缺 ACL/config/security/volatility/cost/缺失/签名、schema owner/CREATE、正文、读取列和结果列扩张；真实入口 guard 错误必须发生在四张 Job 表扫描计数增长前。另在同事务执行并回滚一条真实 Job SELECT，证明计数正控制有效。
- 比较原 table/column ACL、RLS/policy、role memberships、lease/ARC guard 身份/定义，以及四张原 Job 表全量规范 JSON 字节；不能以行数代替零写入证据。第二资产错误比较公共头、真实 authority receipt 行及完整关键目录回滚前后的规范 JSON 字节。

实际已完成：纯单元及架构 `293 passed in 5.99s`，三个改动 Python 文件 `0 errors, 0 warnings, 0 informations`。

当前真实 PG 验证尚未完成：首次重跑被主线正在修改的 `_f0_extension_catalog.py`、`_f0_extension_scope.py` 与 `_f0_alembic_source.py` 未同步 pin 拒绝，实际 `1 error in 2.46s / MIGRATION_DAG_ORACLE_MISMATCH`。没有绕过源校验或据此宣称 PG 通过；待主线程固定这些源后继续本片专用测试与覆盖率。

纯单元 coverage 当前为 `202 statements / 62 missed / 69%`，低于本片 80% 验收门槛；未执行到的主体为真实准入/目录/安装 SQL 路径，不能用假 I 或替代夹具补数字。PG、总覆盖率、回滚及 app 不能替换正文仍须实际验证，当前不算该切片验收通过。
