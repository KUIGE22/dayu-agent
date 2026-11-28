# Provider 输入 v2：原 CREATE/OWNER 补集

本片只新增纯来源选择器与输入清单；没有修改旧模块、旧 JSON、SQL、图、runner 或 ACL，没有连接 PG。
新 `formal-input-manifest-v2.json` 为 2575393 字节，SHA `592621e7747ea645caf534667ebaf825e4d59e7550d11b02b47250ed9f02a240`。
原 `formal-input-manifest.json` 保持 2097665 字节、SHA `2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f`。
旧 252 个 assets 的全部字段均保留，每次重放逐文件核 size/SHA；其余原清单内容仍是历史基础描述，不冒称新的全图安装计划。

## 当前 API

```python
from utils.q60_provider_inputs_v2 import build_provider_input_v2

manifest = build_provider_input_v2(root)
provider = manifest["provider_input"]
```

顶层新增 `version=2`、`base_manifest`、`new_selection`、`provider_input`，`assets/asset_count` 不增删旧资产。
`provider_input` 包含：

- `provider_source`：provider SQL 全文件 pin，来源是旧 assets，不重新按当前磁盘收养。
- `all_functions`：20 项，每项为 `function_ordinal/signature/source_ref/prosrc_sha256/prosrc_bytes/original_sql/create_operation/owner_operation`。
- `old_selected_operations`：旧 policy 已选的 28 项，保留旧 ID、精确原 selector/SHA 及原完整语句的区间。
- `new_operations`：补集 12 项；每项含 `id/object/object_type/source_reference/native_node/signature/original_sql`，并标明旧 policy 未选、运行未验。
- `author_delivery`：独立固定作者交付；`function_count=20` 与 native AST 数量相同。作者文件自身 `accepted_families=0`，不作为运行权威。
- `pending_preimage_pin`：pending 原 prosrc 与 O31 原断言、字面量的 source spans，均保留原文与整文件 pin。

```bash
source .venv/bin/activate
python -m utils.q60_provider_inputs_v2
python -m utils.q60_provider_inputs_v2 --print-manifest
```

默认 CLI 只读核新清单完整重放并输出计数；第二条只向 stdout 输出候选，不写任何文件。

## 原件与精确补集

provider 原文件 `../full88-cost-provider-two-family-literal-completion-20261024/cost-provider-functions.sql`：
139767 字节，SHA `7ea697e68bf0316097ea0bd81d6ae13f310878233cee766a03289a7091e3f427`。
逐语句原生 AST 为 20 个 `CreateFunctionStmt` 和 20 个 `AlterOwnerStmt`，逐对核签名与原 F-owner，不接纳新 GRANT 或替换 SQL。
`author-delivery.json` 为 8819 字节，SHA `df9d48ceba80c2a119c8d5b0051a8d12af19aeaeb02d4c9c245f3ae89949ab93`。

旧 policy 实际已选 14 个 CREATE、14 个 OWNER；新补集各 6 个，不是补入所有 40 条：

| 原函数序号 | 补集函数 | 新 ID |
| --- | --- | --- |
| 14 | provider_bill_pending_preimage_v1 | `provider-input-v2:c14/o14` |
| 15 | provider_bill_availability_preimage_v1 | `provider-input-v2:c15/o15` |
| 16 | provider_bill_match_preimage_v1 | `provider-input-v2:c16/o16` |
| 17 | provider_operation_identity_preimage_v1 | `provider-input-v2:c17/o17` |
| 19 | guard_provider_bill_chain_relations_v1 | `provider-input-v2:c19/o19` |
| 20 | guard_security_denial_shape_v1 | `provider-input-v2:c20/o20` |

表中 `cNN/oNN` 是两个独立 ID 的缩写，例如 `provider-input-v2:c14` 与 `provider-input-v2:o14`。
序号来自完整原函数次序，旧选择变化不能使补集压缩重编号；CREATE/OWNER 始终保留原字节。

特别是 `guard_model_cost_set_relations_v1` 的旧 `a008:s0035` 已选：原完整 span `[62116,117098)`，旧 selector `[62118,117098)` 仅排除两个前导 LF。
工具先核旧 selector 的**精确原 SHA**，再限定其位于唯一原语句且两侧只含外部空白；明确记录此差异，不把第18个函数误作重复的新 CREATE。
完整内部 SQL 或正文没有归一化；非空白截断即拒绝。
声明签名的内建类型通过 PG16 native TypeName 读取，typmod 不属于函数身份；不以源码签名代替实库 OID、重载或权限证明。

## O31 原前像证据

`provider_bill_pending_preimage_v1` 的原解码 prosrc 为 6156 字节，SHA
`dfd2a922ce5276287c42a2489fbd1cdc770db4fe947209a9e6bdbe288bb39a7a`。
它与固定 `staged-o31-provider-billing-conflict.sql` 的 `_assert_staged_o31_native_v1` 原文一致，**不是 actual.sql 中的新摘要**。
O31 整文件为 27766 字节、SHA `a69bf6561765528b48ffab509b2e615cdacd73838256dd95d0ee03bc32cb8844`。
原断言 CREATE span 为 `[16472,19755)`、SHA `28b77573367580cdde2e4d7a0abedd90aeb02ada0b93092113c3254713d44b70`。
新清单另记录 64 字符摘要字面量的精确半开 byte span；检查其与函数名位于同一个原 VALUES 元组，并核原断言确实比较 `p.prosrc`。
没有只全局搜索一个相同摘要就冒充前像约束。

## 验证边界

```bash
python -m pytest tests/cli/workspace_migrations/test_q60_provider_inputs_v2.py tests/investment/test_architecture_boundaries.py -q
pyright utils/q60_provider_inputs_v2.py tests/cli/workspace_migrations/test_q60_provider_inputs_v2.py
git diff --check
```

测试禁网，核252资产字段、全部20函数/OWNER签名、12份独立原 statement SHA、旧选择空白边界、O31原pin、整文件/selector/作者漂移拒绝及 CLI 不写入。
实际输出：`306 passed in 5.87s`（30 纯测试 + 276 架构），目标 pyright `0 errors, 0 warnings, 0 informations`；默认 CLI 实核 `20/20`、旧选 `14/14`、补集 `6/6`、`not_run`；`git diff --check` 无输出、exit 0。
本片不修改主图，也不声称 provider 正式安装、依赖闭包、ACL 或业务运行已通过；这些均由后续独立图与真实 I 执行验证负责。
