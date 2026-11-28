# 交接：P-REAL-core 实例验证（P1–P21）

- 交接时间：2026-11-24
- 交接方：Claude
- 接收方：Codex
- 目标：用**已存在的 shadow 实例**逐条验证 `preal-definition-r2.md` §4 的 P1–P21

---

## 1. 当前状态（已实测，不要重做）

**shadow 实例已安装并登记完成。**

| 项 | 值 |
|---|---|
| 容器 | `fc15ecfef3819b6b6d0bcd2c3541803deb37690a8f063aef4227f1b2a36aebee`（名为 `dayu-preal-pg`，运行中） |
| 网络 | `dayu-preal-net`（无端口映射） |
| 数据库 | `dayu_preal_shadow` |
| `system_identifier` | `7711691185278681132` |
| `database_oid` | `16384` |
| `server_version_num` | `160014` |
| 安装 | `committed 53 baseline, 45 predecessor and 7 P-REAL assets` |
| 账本行数 | **1** |
| `installation_id` | `d1ef1597-bedc-425d-82ca-ddd7120d7391` |
| `tenant_id` | `568aed12-1aba-4bdd-b8bb-6389848ba9ae`（组织 slug `wsk`） |
| `ledger_id` | `30540f35-c45a-56d8-ba3b-6ea4257b6561` |
| `ledger_namespace` | `fd26cd15-0a5b-5686-8771-f9fa586c95ca` |
| `registered_at` | `2026-11-24T12:07:37.831116+00:00` |

证据目录：`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/preal-first-shadow-deployment.Pxxu5r/`
（含 `install.log`、`topology.json`、`pg-anchor.txt`、`REGISTRATION-RECORD.md`）

**连接方式：** `docker exec --user postgres dayu-preal-pg psql -Xw -d dayu_preal_shadow`
（容器内 `local all all trust`，无需密码）

---

## 2. 要交付什么

对 P1–P21 逐条给出**实测结论**，不是推断。

规范在 `docs/reviews/g3-profile-mutual-recognition-20261123/preal-definition-r2.md` §4。
断言清单如下（编号与依据行号引用的是 P-REAL 安装 SQL）：

| # | 断言 |
|---|---|
| P1 | snapshot 调用时 `session_user = 'o20_job_recovery'` |
| P2 | snapshot 调用时 `current_user = 'dayu_platform_function_owner'` |
| P3 | `current_setting('role') = 'none'` |
| P4 | `pg_my_temp_schema() = 0` |
| P5 | `current_setting('session_replication_role') = 'origin'` |
| P6 | `current_setting('app.tenant_id')` 逐字等于请求的 tenant |
| P7 | snapshot 事务 `repeatable read` + `read_only = on` |
| P8 | lock 事务 `read committed` + `read_only = off` |
| P9 | `o20_job_recovery` 为 `LOGIN NOINHERIT`，非 super/createrole/createdb/replication/bypassrls |
| P10 | `o20_job_recovery` 在 `pg_auth_members` 中零行 |
| P11 | `dayu_platform_function_owner` 为 NOLOGIN，七属性全否，`pg_auth_members` 零行 |
| P12 | `dayu_platform_app` / `_audit` / `_system_executor` 均存在，且都不是 owner 的成员 |
| P13 | `o20_host_relay` 为 `LOGIN NOINHERIT`，非 super/createrole/createdb/replication/bypassrls |
| P14 | `o20_f_runtime` 下全部 O20 表 `ENABLE` + `FORCE ROW LEVEL SECURITY` |
| P15 | 上述表带 `BEFORE UPDATE OR DELETE` 与 `BEFORE TRUNCATE` 拒绝触发器，且 `ENABLE ALWAYS` |
| P16 | 全部 `SECURITY DEFINER` 函数 `proowner = dayu_platform_function_owner`，`proconfig` 含 `search_path` 与 `row_security=on` |
| P17 | `o20_job_recovery` 对 `o20_f_runtime` 仅有 `USAGE`，对表零权限，仅对两个函数有 `EXECUTE` |
| P18 | `o20_*` 角色对 `dayu_*` schema 与对象零权限 |
| P19 | `server_version_num = 160014` |
| P20 | `pg_control_system().system_identifier` 记录入 `install_ledger` |
| P21 | `database_oid` / `database_name` 记录入 `install_ledger`，且运行时交叉校验 |

---

## 3. 分组与难度

**P9–P21（13 条）——纯目录查询，直接可做。**
注意 P1–P8 需要真实调用恢复函数才有意义，不能只看代码。

**P1–P8（8 条）——需要一次真实调用。**
`o20_job_recovery` 需要能登录（`PASSWORD NULL` 建的角色，得先注入密码或用容器内 trust）。
调用 `o20_f_runtime.snapshot_recovery_registration_v1(...)` 需要：
- `session_user = o20_job_recovery`
- `SET ROLE dayu_platform_function_owner`（容器内 postgres 是超级用户，可以）
- `app.tenant_id` GUC = 该 tenant
- `repeatable read` + `read_only = on`
- ledger + recovery_scopes 中要有对应登记行

**当前实例只有 install_ledger 行，没有 admissions / recovery_scopes 行。**
所以 P1–P8 要么先补登记行（需要构造合成数据），要么只能标为「未验证」。

**请你判断并说明：** 补合成登记行是否越界（会向实例写入测试数据）。若不越界，补并验证；若越界，如实标 `BLOCKED` 并说明缺什么。

---

## 4. 硬约束

- **不改** `docs/`、`utils/`、`dayu/`、`tests/` 下任何文件
- **不改** 实例上已安装的对象（DDL 一律禁止）
- 如需写入数据行做 P1–P8 验证，先在报告中声明，并只在 `o20_f_runtime.recovery_scopes` / `admissions` 这两张表内写
- 不要删除账本行
- 不要起新容器

---

## 5. 输出要求

1. **逐条结论表**：P1–P21，每条标 `PASS` / `FAIL` / `BLOCKED`，附实际查询或调用输出
2. 失败项要贴完整错误
3. 明确回答：P1–P8 是否可验证？若不可，缺什么？
4. 不许写「预计」「应该」「大概」

---

## 6. 已确认的环境约束

| 目标 | 可达性 |
|---|---|
| Docker Hub | 不可达 |
| PyPI | 不可达 |
| 阿里云 PyPI | 可达 |

不需要装任何新包。所有查询用容器内 `psql` 完成。
