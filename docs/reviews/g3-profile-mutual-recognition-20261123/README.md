# 三个阻断门的材料索引（2026-11-23）

本目录与 `../g1-g2-contract-drafts-20261123/` 共同构成 G1/G2/G3 三个门的当前材料。所有文件均为草案，**未经 owner 签署前不构成裁定**。

## 门状态

| 门 | 定义 | owner | 状态 |
|---|---|---|---|
| G1 | 可信交付的首次定义（原为"原 Host 交付记录核对"） | 原 Host / A2 / relay owner | `RESCOPED` → 待 owner 接受定义 |
| G2 | 历史闭包的首次定义（原为"原历史 owner 背书"） | 原 Host 历史 / 部署 origin owner | `RESCOPED` → 待 owner 接受定义 |
| G3 | 正式部署 profile 的首次定义（原为"synthetic 互认"） | 原安装 / B1 权限与 F 部署 owner | `RESCOPED` → P-REAL 规范已定，待部署签收 |

**2026-11-24：三门全部转为"首次定义"。** owner 已确认 G1/G2 所要求的原件从未被生产过。三门现共同锚定在 P-REAL 首次正式部署这一事件上。

S2 在 G1/G2 关闭前保持 `BLOCKED`（`plan-r2.md:151–154`）。重划不等于放行。

## 文件清单

### G3 / P-REAL

| 文件 | 状态 | 作用 |
|---|---|---|
| `owner-ruling-draft-r2.md` | `DRAFT_PENDING_OWNER_ATTESTATION` | G3 原裁定草案。§0 记录了 `170010` 误采的撤销；§8 记录了 owner 确认"无真实部署" |
| `preal-definition-r2.md` | `R2_FOR_OWNER_ACCEPTANCE` | **有效规范**。D1–D7 已确认，P1–P21 为可验收断言，§9 列出六个残留项 |
| `preal-definition-draft-r1.md` | `SUPERSEDED` | r1 留痕 |
| `preal-install-sql-requirements-r1.md` | `REQUIREMENTS_ONLY` | P-REAL 安装脚本需求清单 I1–I27；含三个结构性发现 |
| `preal-install-sql-decisions-r1.md` | `RECOMMENDATIONS_PENDING_OWNER_CONFIRMATION` | I16–I27 与 §9-4/9-5/9-6 的推荐值、理由与代价 |
| `preal-install/BUNDLE-r1.md` | `DRAFT_NOT_ISSUED_NOT_VERIFIED` | P-REAL 安装资产包草案说明：7 文件、1621 行、声明的转换、lint 证明了什么 |
| `preal-install/preal-*.sql` | 同上 | 由 B1 资产机械转换而来的 7 份 SQL 草案 |
| `preal-install/manifest.json` | 同上 | 逐文件源/输出摘要与替换命中次数 |
| `preal-install/preal_lint.py` | 校验器 | 独立重放转换规则，验证差异恰等于声明 |
| `q32-signed-delivery-candidate.md` | `CANDIDATE` (Codex, 11-24) | Q32 独立接收方签署正文 `DAYU_O20_Q32_DELIVERY_V1`，绑定部署/原 F/来源清单三个摘要 |
| `q32-source-lock-candidate.sql` | `CANDIDATE` (Codex, 11-24) | 受限来源入口：登记表 + 按父键核对 + 受控只读查询，返回 19 个原 C1 字段 |
| `q32-restricted-write-candidate.sql` | `CANDIDATE` (Codex, 11-24) | 受限写入：原锁下复核 C1 与 O20 摘要，21 列精确比对，事务内授予并撤销插入权 |
| `g2-signed-history-candidate.md` | `CANDIDATE` (Codex, 11-24) | G2 独立保全方签署截点 `DAYU_O20_G2_HISTORY_CUTOFF_V1`，绑定封存根与活段末头 |

### G1 / G2

| 文件 | 状态 | 作用 |
|---|---|---|
| `../g1-g2-contract-drafts-20261123/g1-trusted-delivery-definition-r1.md` | `DRAFT_PENDING_OWNER_ACCEPTANCE` | **G1 有效文件**。§2 锚点与自证闭环的强度上限；§4 新增 X1–X3 |
| `../g1-g2-contract-drafts-20261123/g2-history-closure-definition-r1.md` | `DRAFT_PENDING_OWNER_ACCEPTANCE` | **G2 有效文件**。§2 把"完整"锚定到部署起点；§2.4 承认诚实性上限；§4 新增 Y1–Y3 |
| `../g1-g2-contract-drafts-20261123/g1-relay-delivery-contract-draft-r1.md` | `SUPERSEDED` | 留痕 |
| `../g1-g2-contract-drafts-20261123/g2-history-export-contract-draft-r1.md` | `SUPERSEDED` | 留痕；其 §5 三条张力已在有效文件中逐条处置 |
| `../g1-g2-contract-drafts-20261123/source-acceptance-evidence.md` | 更新于 2026-11-24 | 四项正式证据的当前状态与重划后的强度上限 |

## 关键交叉依赖

1. **G1 D4（来源证明链）与 G2 D1（manifest 格式）必须是同一套定义**，否则同一批 F 会拥有两份互不兼容的 provenance。
2. **G2 的背书机制已失效**：原设计中"原历史 owner 为完整性作证"没有签发主体。重划后强度降为"范围与格式可验证"，完整性本身不可证明（`g2-history-closure-definition-r1.md` §2.4）。
3. **三门共同锚定在 P-REAL 首次正式部署**：G1 的"合格"、G2 的闭包起点、G3 的部署身份都取自同一事件。部署不发生，三门同时无法关闭。
4. **P-REAL 的安装不是"一个 SQL 文件"，是 7 文件钉死资产包 + 持有其摘要的安装器**（`preal-install/BUNDLE-r1.md` §1）。安装包已在隔离 PG 16.14 通过 V1/V3/V4/V5，V2 部分覆盖（§6）；`utils/install_shadow_o20_recovery_staging.py` 已有 P-REAL 独立入口与 7 条摘要。正式签发仍待 owner。

## 待 owner 动作

| # | 事项 | 文件 |
|---|---|---|
| 1 | 接受或修订 P-REAL 规范 r2 全文 | `preal-definition-r2.md` |
| 2 | 确认 I16–I27 的推荐值 | `preal-install-sql-decisions-r1.md` |
| 3 | 签发 P-REAL 安装资产包（草案已通过隔离验证） | `preal-install/BUNDLE-r1.md` |
| 4 | 接受 G1 定义，并裁定 X1（锚点）、X2（自证闭环）、X3（前置窗口） | `g1-trusted-delivery-definition-r1.md` |
| 5 | 接受 G2 定义，并裁定 Y1（前置历史）、Y2（锚点唯一性）、Y3（诚实性上限） | `g2-history-closure-definition-r1.md` |
| 6 | 授权并执行 P-REAL 首次正式部署 | G1/G2/G3 的共同前置 |

## 仍然有效的约束

- `plan-r2.md:25`：不接受实施者造 stub / 回调 / qualified 类填空。
- `plan-r2.md:162`：没有材料时正确结果是 `BLOCKED`。
- 本索引及所列文件均未修改任何受保护文件（B1 SQL、`_b1_reserve_pilot.py`）。
