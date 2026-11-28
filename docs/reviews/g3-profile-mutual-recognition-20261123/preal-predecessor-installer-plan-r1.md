# P-REAL 生产前驱安装器 · 方案 A（r1）

- 状态：`DRAFT_PENDING_OWNER_ACCEPTANCE`
- 解决的问题：`DEPLOYMENT-RUNBOOK-r1.md` §3.2.3 的方案 A
- 依据：`tests/integration/investment/` 的实测安装序列（八步）
- 性质：**设计文档，不含代码改动**

---

## 0. 核心发现：这条链可以抬到生产

逐行读完八个步骤后，结论和最初担心的相反：

**这八步全部是"装载固定摘要的 SQL + 校验 ACL"。没有任何一步制造数据行。**

函数名里的 `fixture` 指的是"在测试中被调用"，不是"内容为假"。它们执行的是
`docs/plans/` 下的真实候选 SQL，每份都按 SHA-256 钉死。

**这意味着一件重要的事：不需要发明任何新的安装逻辑，只需要把已有的、已被验收的资产从
`tests/` 搬到生产路径。** 与 `plan-r2.md:25` 禁止的"造 stub/回调填空"性质不同——
这里没有空白要填，只有位置要挪。

> **但"挪"的代价在 §5.1 被实测推翻了初估。** 内容层面无需发明；工程层面涉及
> **73 个测试模块的传递依赖**。阅读本节时请一并看 §5.1–§5.3。

---

## 1. 资产清单（20 份 SQL）

### 1.1 O15 结算三件套（步骤 1–3）

| 文件 | SHA-256 |
|---|---|
| `staged-o15-buy-t1-confirmation.sql` | `4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6` |
| `staged-o15-buy-t1-dispatch.sql` | `859c0d50fee4b71f9378c2a9d42c310f3fcd69ab3e528009e9d83d5ee57d4f33` |
| `staged-o15-buy-t1-claim.sql` | `311c072fbf2e1265ffa6f2b71367414b684a5365be58390eb3927eff44f3d236` |

产出函数：`confirm_settlement_job_request_v1`、`read_settlement_job_confirmation_v1`、
`commit_settlement_continuation_v1`、`is_settlement_claim_confirmed_v1`。

### 1.2 研究父键与例程（步骤 4–5）

| 资产 | SHA-256 |
|---|---|
| `docs/plans/f0-o01-owner-successor-20261114/literal-o01-functions.sql` | `1bad0aa53ccfa39ceb6444ec87ceecdb7cc08b520d0be6dee596c12f6c72788f` |
| 其 ACL 片段 | `8d3be7804c22a2d7a5ab746d5e68119eacf5e398855bad5fc20d4f490d3868da` |
| `staged-o15-research-owner-coinstall.sql` | `6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa` |

另有程序化生成的 DDL：`_CREATE`、`_FUNCTION_ACL`、`_CORRELATION_ACL`、`_POLICY_DDL`、
`read_f0_parent_lock_only_ddl()`、`_OWNER_GRANTS`。

> **这是唯一含"程序化生成 DDL"的一步。** 这些不是文件，是模块内构造的 SQL 字符串。
> 抬到生产时必须一并搬迁生成逻辑，不能只搬文件。

### 1.3 费用与 C1 兼容（步骤 6）

四个子步骤，分别是 `knowledge._install`、`install_cost_set_guard(install_genesis_codecs=False)`、
`_install_legacy(install_cost_codecs=False)`、`_install_candidate`。

末者装载 `provider-operation-c1-compat.sql`。

> **注意两个 `=False` 参数。** 它们跳过 genesis/cost codec 的安装。
> 生产是否需要跳过，取决于这些 codec 是否已由 Alembic 装好——**需实测确认**（见 §5 R3）。

### 1.4 守卫与多写（步骤 7）

| 文件 | SHA-256 |
|---|---|
| `full88-P2a-C9-transition-authoring-20261024/q026-storage.sql` | `07acc3fb863e227ef2298fd303cb738e7ee758f148bda64214ea98fbe63ee84c` |
| `full88-P2a-C9-transition-authoring-20261024/q026-transition-evidence.sql` | `5a0d7801e00541c102cc7de083ffad702f186e708fb4356cbd3a68111b203d53` |
| `full88-P2a-cas-profile-authoring-20261024/sql/q027_storage.sql` | `99224c166639bb4599e951bb1089dcc5790d298d081310befe4872549e0e293f` |
| `full88-P2a-cas-profile-authoring-20261024/sql/q087_storage.sql` | `2f76af8c905c0a4469506d4cad39fbfb54c8f8979d0be7bc3867cadb94176182` |
| `full88-P2a-C9-transition-authoring-20261024/q029-storage.sql` | `6042368648520d389bae9c9e0cb54ec91dbcee6b2e07ea9b36ed04257d7ca869` |
| `staged-o31-provider-billing-conflict.sql` | `a69bf6561765528b48ffab509b2e615cdacd73838256dd95d0ee03bc32cb8844` |
| `staged-o32-cost-guards.sql` | `12aea2ee3a3888527316db67441e660a5f94b7c1ab6eb5a22a75c5a534c7e95a` |
| `staged-o32-invocation-cost.sql` | `590a0ebd56c4887a916b10a54964b72003249b1f7117ac34b95c1393493e13d6` |
| `staged-o20-no-send-close.sql` | `54f7c9d305da10429e1cef3241a65a056672ba59b515c38d7f33ecd8a1a37d9e` |
| `staged-o32-no-send-cost.sql` | `2bac668366e78de554e015e1d47f3a04a157d47d78e1373499b772bf9bd2cfcc` |

### 1.5 签发权限（步骤 8）

| 文件 | SHA-256 |
|---|---|
| `staged-o20-issue-send-authority.sql` | `4c5a285a932e64377ac7520332f0d615439bfda86711a84c56052940e7f52d84` |

它创建 P-REAL 安装前置所依赖的四个函数：`issue_bound_agent_send_authority_v1`、
`canonical_frame_v1`、`bound_agent_send_authority_request_encoder_v1`、
`provider_send_authority_encoder_v1`。

---

## 2. 主要工作量不是搬文件，是解耦

### 2.1 依赖问题

八个步骤分散在 **10 个测试模块**里，各自 import 一批测试专用辅助模块：

```
archive, codec, billing, writers, knowledge, o01, phase, genesis,
native_model_cost_set, mixed_unit_outcome_fixture
```

这些辅助模块又各自定义了自己的资产根路径常量。**这是本方案的主要成本。**

### 2.2 建议的解法

新建 `utils/install_preal_predecessors.py`，沿用 `install_shadow_o20_recovery_staging.py`
的既有形态：

```
_INSTALL_STEPS = (
    ("staged-o15-buy-t1-confirmation.sql", "<sha>"),
    ...
)
```

- 单一 `_ASSETS` 根，**不接受外部路径参数**（与 P-REAL 安装器一致，避免挂载点错配）
- 顺序与摘要写死在模块内
- 每步装完即做 ACL 断言，失败立刻抛
- 全部在调用方的**单一根事务**内，任一步失败整体回滚

### 2.3 必须解决的两个具体问题

**问题一：程序化 DDL 无法只靠文件搬迁。**
步骤 4 的 `_CREATE` / `_POLICY_DDL` 等是运行时构造的字符串。两种处理：
- (a) 把它们**物化为 `.sql` 文件**并计算摘要，纳入 `_INSTALL_STEPS`
- (b) 搬迁生成函数本身

**建议 (a)**：物化后可以像其他资产一样被摘要保护，且与现有安装器的校验模式一致。

**问题二：`=False` 参数的含义需实测确认。**
`install_cost_set_guard(install_genesis_codecs=False)` 与
`_install_legacy(install_cost_codecs=False)` 跳过了 codec 安装。
若生产库的 Alembic 迁移已包含这些 codec，跳过是对的；否则会缺件。
**必须先在隔离实例上验证（见 §5 R3），不能照抄。**

---

## 3. 接口设计

```python
def install_preal_predecessors(
    conn: Connection, *,
    expected_database: str,
    expected_system_identifier: int,
    expected_database_oid: int,
) -> tuple[tuple[str, str], ...]:
```

与 `install_preal_o20_recovery_draft` 保持同构：
- 调用方持有根事务
- 三个期望值必须由调用方**独立采集**后传入
- 返回已安装资产的有序摘要列表
- 任一摘要不符、目标身份不符、ACL 断言失败 → 抛异常并整体回滚

### 3.1 与 P-REAL 安装器的顺序关系

```
install_preal_predecessors(...)        ← 本方案
    ↓
install_preal_o20_recovery_draft(...)  ← 已有
```

前置安装器必须先完成，否则 P-REAL 的第一个断言（`sql:23–55`）就失败。

---

## 4. 验收方式

| # | 验证 | 判据 |
|---|---|---|
| W1 | 干净 PG 16.14 上前驱安装成功 | 20 份摘要逐一匹配，ACL 断言全过 |
| W2 | 重复安装失败 | 第二次调用抛错，不留残留 |
| W3 | 中途失败整体回滚 | 在最后一步注入失败，确认无任何对象残留 |
| W4 | 前后端到端 | 前驱装完后，P-REAL 安装器的 V1 能通过 |
| W5 | 错误目标拒绝 | 库名/系统标识/OID 任一不符即在建对象前拒绝 |
| W6 | 六个必需函数存在且属性正确 | `prosecdef`/`proowner`/`proconfig` 与断言一致 |

**W4 是本方案的成功判据**——只证明前驱能装不算完成，要能接着装 P-REAL。

---

## 5. 风险与未决项

| # | 风险 | 严重度 | 处理 |
|---|---|---|---|
| R1 | 测试模块耦合极深（**实测 73 个模块传递依赖**，见 §5.1） | **极高** | 方案 A 的成本远超初估，需重新评估 |
| R2 | 程序化 DDL 物化后可能与原生成结果有字节差 | 中 | 物化后逐条比对生成结果 |
| R3 | 两个 `=False` 参数照抄会缺件或重复装 | **高** | 隔离实例实测，不推断 |
| R4 | 安装顺序取自测试，未经生产验证 | 中 | 需 owner 确认"测试顺序即生产顺序"（见 §6） |
| R5 | 依赖闭包不完整，存在更早前驱 | **高** | 见 §5.2 |

### 5.1 实测：传递依赖闭包为 73 个模块

从 `test_b0_staged_o20_issue_send_authority` 出发，沿 `from tests.integration.investment import ...`
的边做闭包遍历，得到 **73 个模块**。

各主要节点的直接跨模块依赖数：

| 模块 | 直接依赖数 |
|---|---|
| `test_b0_staged_no_send_cost` | 19 |
| `test_b0_staged_o20_issue_send_authority` | 19 |
| `test_b0_staged_billing_cost_writers` | 17 |
| `test_b0_f0_correlation_v2` | 6 |
| `test_b0_f0_outcome_owner` | 5 |
| `test_b0_experiment_phase_guards` | 4 |
| `test_b0_o44_replay` | 2 |

**这意味着 §1 的"20 份 SQL"严重低估了工作量。** 20 份是八步**直接引用**的文件；
要真正解耦出可装进生产的安装器，需要穿透 73 个模块的 import 图，把它们各自的资产根、
摘要常量与生成逻辑分离出来。

> **必须收回本方案初稿的乐观判断。** 初稿说"不需要发明新逻辑，只需搬位置"——
> 单就 SQL 内容而言这仍然成立，但**搬位置的代价被严重低估了**。

### 5.2 存在更早的前驱，本清单不完整

`o28_research_parent.py:56` 的注释：

> 原 P1 已有 Q01、26 列 ARC 和原生父键。只安装供本隔离测试组合的例程与权限。

**这说明 P1/Q01 是比本清单更早的前驱，且它不在这 20 份里。** 它的安装路径尚未查明。

因此 §1 的清单**不构成完整依赖闭包**，不能据此直接开始实现。

### 5.3 对方案 A 的重新评估

| 维度 | 初估 | 实测 |
|---|---|---|
| SQL 文件数 | 20 | 20（直接引用） |
| 涉及测试模块 | ~10 | **73** |
| 是否含未列出的更早前驱 | 怀疑 | **确认存在**（P1/Q01） |

**结论：方案 A 不是"写一个安装器"的工时，而是一次跨 73 模块的依赖治理。**
在 R1/R5 未解决前，不建议进入实现。

---

## 6. 需要 owner 裁定的两件事

### D1 — "测试顺序即生产顺序"是否成立

八步的顺序目前只由测试验证过。把它定为生产顺序，等于**认可测试夹具的装配顺序具有生产效力**。

- [ ] 认可，按测试顺序
- [ ] 需原安装 owner 复核顺序
- [ ] 其他

### D2 — 本方案是否算"实施者填空"

`plan-r2.md:25` 禁止实施者造 stub/回调/qualified 类填空。本方案的立场是：
**没有造新东西，只是把已验收的资产从测试路径搬到生产路径。**

但"装配顺序"和"接口形态"是新的。这两者是否越界，需要 owner 判断。

- [ ] 不算越界，可继续
- [ ] 越界，需原 owner 出具
- [ ] 部分越界（请指出哪部分）

---

## 7. 建议的执行顺序

**第 0 步（本次已做一部分）：** 依赖闭包实测完成 73 个模块。仍需补的是：
- 每个模块贡献哪些资产（文件 / 摘要 / 生成逻辑）
- P1/Q01 这条更早前驱的完整路径（§5.2）
- 哪些依赖是真资产、哪些只是断言/测试工具（可丢弃）

**在第 0 步补完之前，不要进入实现。** 现在开写，很可能写到一半发现闭包未闭合。

后续：

1. 完成依赖图（R1/R5）
2. 解决 R3（两个 `=False`）—— 隔离实例实测
3. 物化程序化 DDL（R2）
4. 写安装器骨架 + 摘要表
5. 跑 W1–W3、W5–W6
6. 跑 W4（端到端）
7. 再谈部署

---

## 7.1 一个可能更省力的替代路径（供 owner 参考）

既然阻塞的根源是"生产路径不存在，能力只在测试里"，另有一条路：

**把测试夹具直接当生产安装器用，但显式标注其性质。**

- 优点：零解耦成本，立即可用
- 缺点：把 73 个测试模块变成生产依赖；测试改动会波及生产；且与"正式实例"语义冲突

**不建议采用**，但如果工期压力大，它是一个真实存在的选项，应当被明确摆上桌面而不是忽略。

---

## 8. 本文件不做的事

- 不写代码
- 不声称 20 份资产构成完整依赖闭包（见 R5）
- 不声称测试顺序可直接作为生产顺序（见 D1）
- 不替代 owner 对 D1/D2 的裁定
