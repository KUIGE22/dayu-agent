# P-REAL 首次正式部署执行单（r3）

- 状态：**`SHADOW_INSTANCE_INSTALLED_AND_REGISTERED`**
- 授权：owner 已于 2026-11-24 授权部署与签发
- 输入：`DECISION-CHECKLIST.md`「部署前必须定值」六项已定案
- 目标：产生 P-REAL-core 首个正式实例，并采集 G1/G2/G3 的共同锚点
- 完整证据：`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/preal-first-shadow-deployment.Pxxu5r/REGISTRATION-RECORD.md`

---

## 执行状态（2026-11-24 实测，非计划）

**shadow 实例安装与登记均已完成。生产实例尚未建立。**

### 已完成

| 项 | 实测值 | 来源 |
|---|---|---|
| 安装结果 | `committed 53 baseline, 45 predecessor and 7 P-REAL assets` | `install.log` |
| 安装时间 | 2026-11-24 19:00 CST | `topology.json` |
| **登记结果** | **`disposition: INSERTED`，`ledger_rows: 1`** | 独立连接读回 |
| 登记时间 | 2026-11-24 20:07 CST（`12:07:37Z`） | 登记输出 |
| 容器 | `fc15ecfef3819b6b6d0bcd2c3541803deb37690a8f063aef4227f1b2a36aebee` | `container-id.txt` |
| 数据库 | `dayu_preal_shadow` | `pg-anchor.txt` |
| `system_identifier` | `7711691185278681132` | `pg-anchor.txt` |
| `database_oid` | `16384` | `pg-anchor.txt` |
| `server_version_num` | `160014` | `topology.json` |
| postmaster UID | `999`（非 root） | `postmaster.txt` |
| 端口映射 | **无** | `docker port` 为空 |

### 锚点（G1/G2/G3 的共同起点）

| 字段 | 值 |
|---|---|
| `installation_id` | `d1ef1597-bedc-425d-82ca-ddd7120d7391` |
| `tenant_id`（组织 `wsk`） | `568aed12-1aba-4bdd-b8bb-6389848ba9ae` |
| `ledger_namespace` | `fd26cd15-0a5b-5686-8771-f9fa586c95ca` |
| `ledger_id` | `30540f35-c45a-56d8-ba3b-6ea4257b6561` |
| `registered_at` | `2026-11-24T12:07:37.831116+00:00` |

**派生已独立复核**：`uuid5(ledger_namespace, "dayu-ledger:v1:{installation_id}:{tenant_id}")` 重算结果与实际写入值逐字相同。

### 仍未完成

| 项 | 说明 |
|---|---|
| **生产实例** | 当前为 shadow。`tenant_id` 是技术侧 `uuid4`，生产须业务侧签发 |
| G3 签收 | 部署身份已记录，签收需 owner 明示 |
| G1/G2 合同条款 | D1–D8、X1–X3、Y1–Y3 未裁定 |
| Q32 五问 | 未裁定 |

> **本节是对 §4/§5 的实测覆盖。** 正文步骤仍有效；§4 的"将要执行"应理解为"已执行并留证"，§5 的登记已按同一步骤完成。

---

## 0. 先更正一处路径冲突

`preal-install-sql-decisions-r1.md` 推荐的 F 存储根是 `/var/lib/dayu/f`。

**这与既有已采纳的架构规划冲突。** `plan-r2.md:7` 明确：

> 已采纳方向：Linux 独立 TCB owner，固定 `/var/lib/dayu/o20-original-f/v1` 与原业务 K

**本执行单采用 `/var/lib/dayu/o20-original-f/v1`。** 之前的 `/var/lib/dayu/f` 是我的推荐失误，未核对既有 GO。该推荐作废，`decisions-r1` §9-4 需同步更正。

---

## 1. 前置检查（全部通过才进入第 2 步）

| # | 检查 | 命令 / 判据 | 不通过时 |
|---|---|---|---|
| 1 | 镜像按 digest 存在 | `docker image inspect postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8` | `docker pull postgres@sha256:64154d0b…` |
| 2 | 未占用现有 PG 17 栈 | 确认容器名不含 `investment-agent-platform` | 停止，换名 |
| 3 | 数据卷与 F 卷可创建 | `docker volume create` 成功 | 检查 docker daemon |
| 4 | 宿主无同名容器/网络 | `docker ps -a \| grep dayu-preal` 为空 | 先清理或换名 |
| 5 | 交付包 SHA-256 一致 | 核对 §2.4 的冻结摘要 | 停止，勿继续 |
| 6 | 安装器 pin 与文件一致 | 三方核对脚本（见 §7） | 停止，勿继续 |

**第 5、6 项是硬门。** 摘要不一致时安装器会拒装，但要在启动容器**之前**发现，避免留下半装状态。

---

## 2. 容器启动（满足 D6 / D7）

### 2.1 关键约束与实现方式

| 约束 | 来源 | 实现 |
|---|---|---|
| 独立 PG 实例 | D6 | 专用容器与 `--internal` 网络 |
| 不复用 `investment-agent-platform` | D6 | 容器名与卷名前缀 `dayu-preal-` |
| **DB 端口不映射到宿主** | D7 | **不写 `--publish`** |
| scram-sha-256 | D7 | `POSTGRES_HOST_AUTH_METHOD=scram-sha-256` |
| 非 root | §9-6 | 官方 PG 镜像以 `postgres`(uid 999) 启动 postmaster；**须实测该进程 UID**，不能以"未指定 --user"代替（见 V8） |
| 镜像 digest 钉死 | §9-6 | 用 `image@sha256:…`，不用 tag |
| 独立数据卷 | §9-6 | `--mount type=volume` |
| F 卷与数据卷分开 | §9-4 | PG 使用专用数据卷，F 写入进程挂载独立 F 卷 |

### 2.2 启动命令

启动前从部署输入读取 `TARGET_DATABASE`，新实例以该名称创建业务库。

```bash
docker network create --internal dayu-preal-net

docker volume create dayu-preal-pgdata
docker volume create dayu-preal-f

# F 卷必须先初始化属主与权限，否则写入进程无法通过 o20_f_record_store 的校验。
# F_WRITER_UID 与 F_WRITER_GID 取实际 F 写入进程的 Linux 身份。
docker run --rm --network none \
  --mount type=volume,source=dayu-preal-f,target=/f \
  --user root \
  --entrypoint sh \
  postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8 \
  -c 'chown "$1:$2" /f && chmod 0700 /f && stat -c "%u:%g %a" /f' \
  sh "$F_WRITER_UID" "$F_WRITER_GID"

docker run --detach \
  --name dayu-preal-pg \
  --network dayu-preal-net \
  --mount type=volume,source=dayu-preal-pgdata,target=/var/lib/postgresql/data \
  --env POSTGRES_DB="$TARGET_DATABASE" \
  --env POSTGRES_PASSWORD_FILE=/run/secrets/pg_superuser \
  --mount type=bind,source=/secure/path/pg_superuser,target=/run/secrets/pg_superuser,readonly \
  --env POSTGRES_HOST_AUTH_METHOD=scram-sha-256 \
  --env POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 \
  postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8
```

PG 容器不发布端口。F 写入容器以已核对的非 root 身份将 `dayu-preal-f` 挂到 `/var/lib/dayu/o20-original-f/v1`。启动后读回目录属主、`0700` 模式及发布文件 `0400` 模式，确认其他 UID 无法遍历。

### 2.3 安装连接

安装命令在同一内部网络的独立非 root 容器执行。数据库容器中的 `psql` 用于采集目标锚点和设置恢复角色密码。安装容器使用只读离线包及只读 DSN 文件。该文件由部署操作者提供，其属主和权限应允许安装 UID 10001 读取。

### 2.4 离线安装包与运行入口

- 固定镜像为 `dayu-preal-install@sha256:366ac6b044f4001f3ce2fa88f6f13d3f513e7c9242bdfee78da5f81765aba771`。镜像中 UID 为 10001。
- 资产包为 `preal-offline-ledger.tar.gz`。SHA-256 为 `0a04b9364f92454069e593ab9514d75386496d198cb94fe936dec39443e9ed25`。校验后解压到空目录，以 `DELIVERY_DIR` 记录绝对路径。
- `INSTALL_DSN_FILE` 是受保护的单行 DSN 文件，连接新实例的内部网络地址及 `TARGET_DATABASE`。保持文件权限 `0600`，以安装容器 UID 读取。以下入口在容器进程内读取文件。

```bash
preal_run() {
  docker run --rm --read-only --tmpfs /tmp --network dayu-preal-net \
    --env PYTHONPATH=/delivery/source \
    --env PYTHONDONTWRITEBYTECODE=1 \
    --mount "type=bind,source=$DELIVERY_DIR,target=/delivery,readonly" \
    --mount "type=bind,source=$INSTALL_DSN_FILE,target=/run/secrets/preal_dsn,readonly" \
    dayu-preal-install@sha256:366ac6b044f4001f3ce2fa88f6f13d3f513e7c9242bdfee78da5f81765aba771 \
    python -c '
import os, runpy, sys
from pathlib import Path
os.environ["DAYU_PREAL_CANDIDATE_DSN"] = Path("/run/secrets/preal_dsn").read_text().strip()
mode = sys.argv.pop(1)
if mode == "install":
    runpy.run_path("/delivery/install.py", run_name="__main__")
elif mode == "register":
    runpy.run_module("utils.register_preal_install_ledger", run_name="__main__", alter_sys=True)
else:
    raise SystemExit("unknown deployment action")
' "$@"
}
```

## 3. 采集目标身份

从指定的数据库容器采集并记录这三项。将查询结果分别存为 `TARGET_SYSTEM_IDENTIFIER`、`TARGET_DATABASE_OID` 和 `TARGET_DATABASE`。数据库名须与已批准部署输入逐字相同。

```bash
docker exec --user postgres dayu-preal-pg psql -XwAt -d "$TARGET_DATABASE" -c '
SELECT c.system_identifier, d.oid, d.datname
FROM pg_catalog.pg_control_system() c
JOIN pg_catalog.pg_database d ON d.datname = pg_catalog.current_database()'
```

## 4. 安装研究基线、前驱及 P-REAL

```bash
preal_run install --database "$TARGET_DATABASE" \
  --system-identifier "$TARGET_SYSTEM_IDENTIFIER" --database-oid "$TARGET_DATABASE_OID"
```

成功出具 `committed 53 baseline, 45 predecessor and 7 P-REAL assets`。三组资产共用同一根事务及迁移锁。登记前按 §7 核验安装结果。

安装创建 `o20_host_relay` 和 `o20_job_recovery`。它们初始使用 `PASSWORD NULL`。由部署操作者进入指定数据库容器里的 `psql`，使用 `\password o20_host_relay` 及 `\password o20_job_recovery` 交互注入受保护的正式密钥，并从内部网络验证 SCRAM 登录与实际角色身份。密码不写入 SQL、命令参数或交付包。

## 5. 写入并复核账本锚点

`FROZEN_INSTALLATION_ID` 从部署安装记录取得。首租户用业务侧签发的 `ISSUED_TENANT_ID`，并使用固定的 `APPROVED_LEDGER_NAMESPACE`。登记命令按 I25/I26 派生 `workspace_scope`、`database_slot` 与 `ledger_id`。把提交后的账本 ID 与原登记时间加入部署记录。

```bash
preal_run register --database "$TARGET_DATABASE" \
  --system-identifier "$TARGET_SYSTEM_IDENTIFIER" --database-oid "$TARGET_DATABASE_OID" \
  --installation-id "$FROZEN_INSTALLATION_ID" --tenant-id "$ISSUED_TENANT_ID" \
  --ledger-namespace "$APPROVED_LEDGER_NAMESPACE"
```

登记返回 `INSERTED` 或 `REPLAYED`。提交确认丢失时，先通过独立连接读回账本，再使用完全相同的批准输入重放。存在输入失配时立即停止。重复登记匹配时返回原行的 ID 和时间。

---


## 6. 采集 F1–F10 并签收

锚点已写入后，按 `owner-ruling-draft-r2.md` §5.1 的 anchor 格式采集：

```json
{
  "collected_at": "<ISO-8601 带时区>",
  "collected_by": "<owner 身份>",
  "target": "<容器名 / 卷 / 部署记录标识>",
  "anchor": {
    "system_identifier": "<pg_control_system()>",
    "postmaster_start_at": "<pg_postmaster_start_time()>",
    "server_version_num": "160014"
  },
  "facts": { }
}
```

F1–F10 见 `owner-ruling-draft-r2.md` §5.2。**`target` 字段必须能追溯到本执行单的第 2 节容器标识。**

采集工具已由 Codex 提供（`utils.observe_preal_topology` / `observe_preal_recovery_session` / `observe_preal_host_storage` / `prepare_preal_evidence_bundle`），见 `preal-definition-r2.md` §6。

---

## 7. 验证清单（每项须实测，不得推断）

| # | 验证 | 判据 |
|---|---|---|
| V1 | 七份资产摘要一致 | 文件 / manifest / 安装器 pin 三方相同 |
| V2 | 安装成功 | 安装入口提交 53 段基线、45 段前驱和七份 P-REAL 资产 |
| V3 | 重复安装失败 | 第二次离线安装入口报 `P-REAL already installed` |
| V4 | 五表不可变 | `UPDATE`/`DELETE`/`TRUNCATE` 全部被拒 |
| V5 | 账本行唯一且正确 | `SELECT * FROM install_ledger` 一行，`profile='DAYU_PRODUCTION_V1'` |
| V6 | 锚点可复算 | `database_slot` 由名称 + `system_identifier` 重算一致 |
| V7 | 端口未映射 | `docker port dayu-preal-pg` 为空 |
| V8 | 非 root | **检查 postmaster 本身，不是 exec 进程**：`docker exec dayu-preal-pg ps -o uid=,comm= -p 1`，uid 应 ≠ 0 且 comm 为 `postgres`。`id -u` 只反映新起的 exec 进程，不能证明服务身份 |
| V9 | F 卷独立 | 读回 PG 数据卷和 F 写入进程卷的归属，核对 F 目录 `0700`、发布文件 `0400` 和写入身份 |
| V10 | 恢复登录可用 | `o20_job_recovery` 以 scram 登录成功 |

三方核对脚本：

```python
import hashlib, json, re
from pathlib import Path
base = Path("docs/reviews/g3-profile-mutual-recognition-20261123/preal-install")
man = {e["output"]: e["output_sha256"] for e in json.load(open(base/"manifest.json"))["files"]}
pins = dict(re.findall(r'\("(preal-[a-z0-9-]+\.sql)",\s*"([a-f0-9]{64})"\)',
                       Path("utils/install_shadow_o20_recovery_staging.py").read_text()))
for f in sorted(man):
    actual = hashlib.sha256((base/f).read_bytes()).hexdigest()
    assert man[f] == actual == pins[f], f
print("全部一致")
```

---

## 8. 失败处置

| 失败点 | 现象 | 处置 |
|---|---|---|
| §1 摘要不符 | `digest mismatch` | **停止**。资产被改动，需重新签发，不得跳过 |
| §2 容器未就绪 | 90s 内 `pg_isready` 失败 | `docker logs dayu-preal-pg`；确认无 `--publish` 导致误判 |
| §4 安装失败 | 目标、目录或锁校验失配 | 核查专用空库和版本，确认根事务回滚 |
| §4 前置断言失败 | `PREAL_INSTALL_PREDECESSOR_INVALID` | 该错误有 20+ 种触发条件。逐条对照 sql:9–74 排查，**不要逐条试错** |
| §4 ACL 断言失败 | `PREAL_INSTALL_ACL_INVALID` | 隔离自检不通过，通常是 PUBLIC 权限或残留授权 |
| §5 写入失败 | CHECK 违反 | 核对 profile 字面量、非零 UUID、三个 OID 互异 |
| §5 写入时 CHECK 违反 | 事务内报错 | 修正参数后重试。**未提交，`ROLLBACK` 即可** |
| §5 已提交、内容有误 | 行已落地 | **无补救**。触发器禁 `UPDATE`/`DELETE`/`TRUNCATE`，只能重建数据库 |
| §5 提交结果未知 | 连接中断 | **先独立读回账本确认状态**，再决定重试还是放弃。不要直接判为失败 |

**注意区分三件事（这是初版写错的地方）：**

| 状态 | 可否回退 |
|---|---|
| 未提交 | **可以**。触发器只禁 `UPDATE`/`DELETE`，不禁 `ROLLBACK` |
| 已提交 | 不可以。只能重建数据库 |
| 提交确认丢失 | 未知。必须先独立查询 `install_ledger` 判断是否已落地 |

**最重要的处置原则：任何一步失败都先停下来记录，不要重试覆盖。** 特别是提交结果未知时，按原输入重放，保留原始登记时间与账本身份；输入失配时立即停下核对。

> **核实更正（2026-11-24，Codex 复核 M8）：** 初版把"不可变性"写成"任何阶段都不可回滚"，混淆了提交状态。触发器拦的是 `UPDATE`/`DELETE`，不是事务回滚。

---

## 9. 执行前仍需补齐的事项

| # | 项 | 状态 / 建议 |
|---|---|---|
| 1 | 应用容器镜像 | **已解决**：`dayu-preal-install@sha256:366ac6b0…aba771`（Python **3.12.13** + psycopg 3.3.9 + SQLAlchemy 2.0.58 + alembic 1.18.5），见 §2.4 |
| 2 | 数据库名 | **启动新实例前冻结**，它参与 `database_slot` 派生与锚点记录 |
| 3 | 首个 `tenant_id` | 需业务侧签发一个非全零 UUID。本单不生成、不指定 |
| 4 | UUIDv5 命名空间、密码与密钥 | 命名空间作为登记批准输入。密钥存放见 §9.1 |
| 5 | 容量规划 | 见 §9.2 |

### 9.1 凭据存放

| 凭据 | 存放方式 | 禁止 |
|---|---|---|
| PG 超级用户密码 | 宿主文件 + `POSTGRES_PASSWORD_FILE` 挂载 | 不得写在命令行、env 明文、SQL 文件 |
| `o20_host_relay` / `o20_job_recovery` 密码 | 安装后 `ALTER ROLE` 注入，来源同上 | 同上 |
| 文件权限 | `0600`，属主为执行部署的用户 | 不得 0644 |

宿主路径建议 `/secure/dayu-preal/pg_superuser`；实际路径须在部署记录中登记，不得硬编码在脚本里。

### 9.2 容量估算

| 项 | 估算 | 依据 |
|---|---|---|
| PG 数据卷（初始） | ~500 MB | 空库 + `dayu_platform` schema + P-REAL 五表 |
| PG 数据卷（增长） | 每候选 ~2 KB | 四写产生 4 行 + 索引 |
| F 存储卷 | 每候选 ≤ 272 KB | `plan-r2.md:66` 的 F 上限 271796 字节 |
| 建议初始分配 | 数据卷 10 GB，F 卷 50 GB | 按约 18 万候选留余量 |

**这两个卷必须分开。** F 卷增长远快于 PG，且备份策略不同（F 是原始字节，PG 是结构化状态）。

### 9.3 网络约束的实测结论（2026-11-24）

| 目标 | 可达性 |
|---|---|
| Docker Hub（`registry-1.docker.io`） | **不可达**，TLS handshake timeout |
| PyPI（`pypi.org`） | **不可达** |
| 清华 PyPI 镜像 | 403 |
| 阿里云 PyPI 镜像 | **200，可用** |
| 腾讯云 PyPI 镜像 | **200，可用** |

**因此（最终采用的方案）：**
- 基础镜像用本机已有的 **`python:3.12-slim`**（自带 pip 25.0.1；项目 `requires-python = ">=3.11"`，3.12 在支持范围内）
- pip 走**阿里云**源
- **PG 镜像** `postgres@sha256:64154d0b…` 本机已有，无需拉取

**已排除的两个方案（勿再尝试）：**

| 方案 | 失败原因 |
|---|---|
| `python:3.11-slim-bookworm` | Docker Hub 不可达 |
| 本机 `dayu-capture-floor311-env:078xl65o`（3.11.2） | Debian 的 `ensurepip` 拒绝为系统 Python 安装 pip |

Dockerfile 见 `workspace/tmp/preal-install-image/Dockerfile`。

> **核实更正（2026-11-24，Codex 复核 M5）：** 本节初版把已排除的 floor311 方案写成了最终方案，与 §2.4 的 3.12.13 相矛盾。

---

## 10. 本文件不做的事

- 不执行任何命令
- 不声称部署已完成
- 不替代 owner 的部署签收
- 不把本单任何内容当作证据
