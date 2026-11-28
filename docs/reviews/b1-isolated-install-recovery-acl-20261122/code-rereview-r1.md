# B1-C1 修复 R1 · 独立源码复审

## Findings

**未发现新的实质性问题；B1-C1 已修复，开放 H/M/L = 0/0/0。** 本结论是冻结源码及测试设计层的复审，不是PG运行通过，也不代表本片已接受或可进入aggregate。总控仍须分别裁决源码接受、实际安装/登录/权限矩阵及切片门。

原标题最终状态映射：**B1-C1-未修复-[中]-安装未检查新登录从既有 PUBLIC 表列授权获得的有效 DML 权限 → B1-C1-已修复-[中]**。原报告 `code-review-r1.md` SHA `4403206c2e60a044e6e76defc2a71b697b6ca04697cb0f88a3f807b8e222aa6f` 保留原字节；本新报告记录最终复核状态，不追写旧报告。

## Scope 与身份

审查时间由本机系统时钟取得：2026-11-22T09:48:08.932530+08:00。工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-B1-Isolated-Install-Recovery-ACL-worktree-20261122`，selected base仍为 `79ef9d1e8d0897b361927cd41da81b23df99877e`，tree `d4116c841f851206c0ae3ffaa05dbb09aa769919`。Mode为current changes中针对接受finding的fix re-review；未进入aggregate。

唯一审查员可写文件为本报告。没有修改候选SQL/测试、原实施文书、原审查或原业务ACL；没有运行pytest/PG/VM/网络，没有生成、执行或要求执行对实际Q29的故障动作。未委派子任务。

|冻结对象|字节数|SHA-256|
|---|---:|---|
|staged-o20-b1-recovery-registration.sql|36878|1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8|
|test_b0_staged_o20_b1_recovery_registration.py|68441|a0d4e6aa70745111f19df276baa3a12d7188db53be9f12812d379e278dfd5d6c|
|fix-r1.md|3768|5e54f25ed2c29000f5a9792564fba586121242f17ff7195ada7d53403f4aaaf5|

三项完整SHA独立复算一致。另核外部R1归档 `qa/b1-source-candidate-r1-copy/manifest.json` SHA `d1776b2e0c4f11c1b56029c74383da0dd5ccb78b98f5d7c46b93e7c46dedb495`，其中原两源码和implementation的字节数/摘要均匹配原独审输入。原实施记录仍为 `bca80cb7…`。

## C1 闭合依据

### 实际角色与完整有效权限分支

SQL L443–459 对刚在本事务创建的两固定LOGIN取真实pg_roles.oid。新查询对字面 `dayu_` 前缀的业务namespace及关系逐项检查，不使用预设OID或测试DTO来代替角色。分别覆盖schema USAGE，普通/分区表、视图、物化视图、外表的表级SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER，以及所有 `attnum>0 AND NOT attisdropped` 列的SELECT/INSERT/UPDATE/REFERENCES；序列走明确的USAGE/SELECT/UPDATE分支。

这些是PG有效权限函数，包含PUBLIC与实际角色权，并非只读原owner的权限或只看显式relacl。检查对象时不先要求schema USAGE，也不靠RLS挡住行来放行。因此原C1的“列UPDATE真、表UPDATE假、schema不可进入或RLS仍拒写”均不再漏过。任一有效权命中原固定 `55000/B1_INSTALL_ACL_INVALID`，发生在原安装事务末段；不是在提交以后补报。

修复没有REVOKE已有业务关系、改原policy/guard或扩原owner权。SQL在最终 `$isolation$` 以前的完整字节与原候选相同；新增内容仅为这个安装拒绝门。两reader/私有授权体、RLS/immutable DDL、RC-RR锁与13条异常、凭据流程均未回退。

### 实际 Q29 与泛化见证关系经过相同代码路径

本片原Q29为dayu_platform.agent_research_invocations，namespace满足字面dayu_，普通表relkind='r'；state是有效用户列。检查没有按Q29、fixture名字或业务行内容分支，也没有基于relrowsecurity、policy或guard决定是否运行 `has_column_privilege`。所以同namespace/relkind的空表state列与实际Q29.state，在本finding涉及的权限判定中确实进入同一枚举和同一内建权限函数。

测试新增的snapshot还要求夹具与实际Q29的namespace相同、relkind相同且='r'，并保存实际Q29身份/ACL及原guard前后像。此断言自身尚待PG执行；从源码不存在“假表单独走一套校验，Q29被排除”的路径。

**判断：三项泛化负例的设计足以覆盖本缺陷，不需要仅为逐字复刻原示例再对实际Q29本体设置故障。** 原C1关切是现有对象的PUBLIC列权被有效权限门漏掉，不是Q29的行级业务语义。使用独立空关系避免改变原保护对象，同时保留相同安装检查路径和原对象不变的证据，符合窄修范围。

### 新负例能区分原错误与修复

新测试 L1282–1388 在原真实发行/冷读之后、B1安装之前，独立提交三个受控误授：空表列UPDATE、整表SELECT、序列USAGE。观察器只在安装创建新schema后记录本次两新角色实际OID与原生权限位，且不修改安装判定或业务状态。

- 列负例要求权限位 `(column UPDATE, table UPDATE, table SELECT, sequence USAGE)=(1,0,0,0)`，直接覆盖最初只看表级或原owner会漏掉的情形。
- 表负例为 `(0,0,1,0)`；序列负例为 `(0,0,0,1)`。
- 两个OID必须不同且非零，角色名正好是本次两个LOGIN；不是静态常量或mock输出。
- 固定失败必须是B1_INSTALL_ACL_INVALID。失败后新连接检查两role及B1schema均缺席；独立提交的误授和实际Q29/guard均保持原像，不能通过清理旧ACL制造通过。

旧SQL的成员/CREATE/可执行volatile函数检查对这些权限见证不会得出拒绝；新SQL才增加对应关系/列/序列有效权门。因而这是能区别原缺陷与修复的负例设计，并非只复述实现。观察器位于独立不可供两候选LOGIN访问的见证schema，NOTICE只携非秘密角色名/OID/权限位，handler在finally移除；不会替代真正登录正例或进入业务授权。

## 测试与运行状态必须分列

本复审没有运行任何测试或数据库。作者报告Ruff/Pyright为零，只作为其静态记录。新模块从源码预计16项，不能写成16项通过。

**实际Q29.state故障用例没有编写，也没有执行。三项泛化负例同样尚未执行。** 本报告只关闭源码缺陷及测试设计覆盖，不替缺少的运行结果作肯定结论。

原生验收至少仍须完成：正常安装和实际Q29读链、真实两LOGIN认证与目录/有效权限见证；三泛化负例各自的真实角色OID、权限位、准确拒装、全部新对象/角色回滚与原误授/原Q29/guard保持；其余原RC/RR、错误分路、撤销/换代竞争、回滚释放和原90源保护矩阵。若实际测试揭示保护集或PG表示差异，需保留原失败并重新裁决，不能拿本源码复审替代运行。

## 审查视角、Open Questions 与 Residual Risk

- 架构与权限：修复仍是隔离B1安装拒绝门，不授relay业务入口、不把登记字段当消费结论。原经济表、guard和正式ACL不变。
- 最佳实践与最小方案：有效权限按真实OID及全部有效列核，独立误授在安装前提交，失败后既保存原权限又证明新对象回滚；不为修一个权限门重写原SQL链。
- 过度设计/耦合：没有新通用ACL框架，原读体字节保持。当前已冻结业务namespace被dayu_谓词覆盖；未来引入其它namespace的业务关系须重审保护集，不能把当前谓词称作对所有PG对象的普遍授权审计。
- Open Questions：无新增需要用户决策的问题。
- Residual Risk：全部原生运行、有效ACL/日志与清理证据仍待本单验收owner；完整O16/90步共装、A2、PG外独立原件、四写consumer/provider/C1/Q32及最终闭环继续由原后继单元负责。本源码结论不授权或证明其中任何一项。

本轮在此停止，不aggregate、不commit或push。是否接受切片及何时发原生GO由总控决定。
