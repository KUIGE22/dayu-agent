# 批次 1 交接：P-REAL 前驱安装器可行性验证

- 交接时间：2026-11-24
- 交接方：Claude
- 接收方：Codex
- 目的：**用最小代价验证"把测试夹具抬成生产安装器"这个模式可行**，不是完成全部七批
- 上位文档：`preal-predecessor-installer-plan-r1.md`、`preal-dep-graph-analysis-r1.md`

---

## 1. 已完成的调查（不要重做）

### 1.1 依赖闭包

73 个模块、75 个去重 SQL 资产。分类：

| 分类 | 数量 |
|---|---|
| 资产+安装 | 20 |
| 仅资产 | 33 |
| 仅安装 | 3 |
| 仅数据构造（可丢弃） | 14 |
| 仅断言（可丢弃） | 3 |

复现：`python3 -I workspace/tmp/preal_dep_graph.py`

### 1.2 批次 1 的 9 个资产已核实

**七份 V6 资产，摘要全部匹配：**

位于
`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/`

| 文件 | 摘要 |
|---|---|
| `001_schema.sql` | `fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8` |
| `002_codecs.sql` | `5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b` |
| `003_auth.sql` | `85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa` |
| `004_requests.sql` | `dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671` |
| `005_execution.sql` | `bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b` |
| `006_finalizer.sql` | `38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36` |
| `007_grants.sql` | `5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963` |

**读取机制（关键）：** 它们不在仓库内。解析路径来自
`tests/integration/investment/test_b0_o44_replay.py:44` 的 `_archived_sql()`：

```python
configured = environ.get("DAYU_O44_ARCHIVE_ROOT")
root = Path(configured).expanduser() if configured else planner._ROOT.parent
```

`planner._ROOT` = 仓库根，故默认根为**仓库根的父目录**，即
`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/`。

### 1.3 两个未决的资产

| 资产 | 位置 | 问题 |
|---|---|---|
| `p1.sql` | `tests/integration/investment/fixtures/q71/p1.sql` | 摘要 `0fb5cd9a…` |
| `p1.sql` | `tests/integration/investment/fixtures/q15_q74_genesis/p1.sql` | 摘要 `e2ba3dc7…`，**与上者不同** |
| `phase.sql` | `tests/integration/investment/fixtures/q11_q12_q14/phase.sql` | 摘要 `867bef14…` |

**两份 `p1.sql` 内容不同，必须先确定哪一份是批次 1 应装的。** 不要猜——
查 `test_b0_experiment_phase_guards` 等四个引用方各自用的是哪份。

---

## 2. 本批次要交付什么

一个新模块 `utils/install_preal_predecessors.py`，形态对齐已有的
`utils/install_shadow_o20_recovery_staging.py`：

```python
def install_preal_predecessors(
    conn: Connection, *,
    expected_database: str,
    expected_system_identifier: int,
    expected_database_oid: int,
) -> tuple[tuple[str, str], ...]:
```

要求：

1. 单一 `_ASSETS` 根，**不接受外部路径参数**
2. 顺序与摘要写死在模块内
3. 每步装完做 ACL 断言
4. 全部在调用方的**单一根事务**内，任一步失败整体回滚
5. 返回已安装资产的有序摘要列表

**先只覆盖批次 1 的 9 个资产**，不要顺手扩到其他批次。

---

## 3. 验收

| # | 验证 | 判据 |
|---|---|---|
| X1 | 干净 PG 16.14 上装成功 | 9 份摘要逐一匹配 |
| X2 | 重复安装失败 | 第二次抛错，无残留 |
| X3 | 中途失败整体回滚 | 最后一步注入失败，无对象残留 |
| X4 | 错误目标拒绝 | 库名/系统标识/OID 任一不符即在建对象前拒绝 |

X1–X4 全过 = 批次 1 的"模式可行性"得到验证。

---

## 4. 硬性约束

- **不改 `tests/`** —— 本任务是把能力抬到 `utils/`，不是改测试
- **不改** `utils/install_shadow_o20_recovery_staging.py` 的现有 P-REAL 路径
- **不发明 SQL** —— 只装已核实的 9 份
- **不跳过摘要校验**
- 环境：`.venv` 已就绪（Python 3.11.15 / psycopg 3.3.9 / SQLAlchemy 2.0.58）；
  PG 16.14 镜像 `postgres@sha256:64154d0b…` 本机已有

---

## 5. 需要你回答的问题

做完或遇阻时，回答：

1. 两份 `p1.sql` 哪份是准的？依据是什么？
2. 批次 1 的 9 个资产是否真的构成一个可独立安装的闭包？
   （即：只装这 9 份能否成功，还是它们之间还有隐含依赖）
3. 按这个模式推到七批，你估计的主要风险是什么？

第 2 题的答案决定方案 A 是否继续。**如果批次 1 装不上，整个方案需要重新评估。**

---

## 6. 环境注意事项（实测）

| 目标 | 可达性 |
|---|---|
| Docker Hub | 不可达 |
| PyPI | 不可达 |
| 阿里云 PyPI | 可达 |
| 腾讯云 PyPI | 可达 |

不要尝试拉新镜像或从官方 PyPI 装包。
