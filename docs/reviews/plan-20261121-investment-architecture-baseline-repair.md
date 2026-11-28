# Investment 集成基线架构守卫修复

冻结起点 4cb139896731eda24368d6e82830c105f72accbd，tree 03e4dacdee92cb40368626b302975439daf45619。修复集成基线中四个实报 guard，范围为 tests/investment/test_architecture_boundaries.py、dayu/investment/storage/postgres_jobs.py、dayu/investment/storage/postgres_shadow_o16.py、tests/integration/investment/test_b0_b1_typed_reserve_pilot.py。可追加最小 O16 类型边界单测以覆盖原有套件未触达的分支。本计划先评审，再改代码。

## 变更

1. 精确声明 configured_pricing 的唯一中立依赖。原 dayu/investment/domain/configured_pricing.py:14、208 使用 C0 CanonicalInteger、CanonicalRecord 和 parse_canonical_json 校验原价格文档。C0 模块只导入标准库。configured_pricing 源、规范 bytes 和摘要算法保持原样。guard 的 `_forbidden_prefixes_for` 和 `_collect_forbidden_imports_from_source` 只把相对路径 `domain/configured_pricing.py` 加入现有 C0 精确 owner；额外保持 storage 禁止，依赖只放行绝对 `dayu.contracts.agent_canonical_json`。同名副本、子路径、匿名 owner、contracts 根/子模块、相对/parent-from、agent_execution、storage、engine 或 ORM 保持拒绝。扩充现有参数化正反例，escape/docstring 扫描不改。
2. postgres_jobs.py:740–760 的 `_b1_native` 用 `isinstance(value, expected)` 提供 TypeVar 收窄，并保留 `type(value) is expected` 的原精确限制。直接返回已验证的同一值，去掉 cast import。保留原异常类型和 bool/int 区别、代理/子类拒绝、可空行为。B1 参数、SQL/行映射和事务入口不变。
3. postgres_shadow_o16.py:174、347、363–370、397、485。给 `_sha256` 真正 Args/Returns/Raises 中文 docstring，参数使用既有 `JsonValue` 并返回严格小写 hex 判定。用 SQLAlchemy RowMapping 按实际原 SQL 的 disposition、receipt 列读取；在驱动边界收窄为闭合 JSON 类型，先按真实值拒绝非文本 disposition 或非法 JSON，随后沿用 `_cohort_receipt` 的原闭合递归形状/身份验证。无强转或仅静态宣称。保留 FOUND/ABSENT/CONFLICT 及 NULL payload 关系。异常源显式 `isinstance(exc.orig, PsycopgError)` 后访问原 sqlstate/diag 字段。保持 40001、23505 对精确 primary 诊断及原四个 schema/table/constraint 组合的判定。COMMIT 继续只在 SQLAlchemy connection_invalidated 或真实 psycopg 08 类时走原断连后冷读，不吞其它错误。approve-mark 的 argparse 子命令显式默认 `decision_slot_id=None`，approve-reference 原可选 UUID 保留。SQL 文本、四绑定、R21/O16 路由、RR、回执与重试策略保持一致。
4. B1 原生测试第631–693行把动态 store 调用替换为全部15个真实具名方法的直接类型化调用。用既有 fixture/DTO 构造之前传 None 的 completion、failure、observation、issuer request、commit request、outcome key，使拒绝只能来自试点 guard；合法可空参数仍为 None。每个被实际测试调用的名与公开 callable 集合扣除原 enqueue/claim/reserve 精确比对。保留 Store 和 Service 两层拒绝、退休后拒绝、原独立物理 checkout/statement/快照零变化断言。禁止通过其它动态反射或通用弱类型替换原 getattr。

## 验收

- 运行完整 tests/investment/test_architecture_boundaries.py 和 tests/investment/test_configured_pricing.py。后者保留原 non-ASCII/ASCII bytes 独立向量。对 B1 exact 原生类型、O16 malformed result、真实 psycopg 诊断分支/非预期错误，以及两个审批子命令的 UUID 默认作针对性验证。复用现有测试，缺失时只补由本次改动影响的最小反例。
- 在已有隔离合成 PostgreSQL 设施上跑 tests/integration/investment/test_b0_b1_typed_reserve_pilot.py 和 tests/integration/investment/test_b0_shadow_o16_cohort_runtime.py::test_shadow_o16_runtime_cli_materializes_cohorts_and_recovers_real_commit。要求独立后端读回、原 ACK 恢复一次、原拒绝零写；单纯静态绿色不称原生验收。运行受影响 Ruff、Pyright 与 git diff --check。
- 基线和最终逐字节比对 `_MARK/_REFERENCE/_COHORT_READ/_COHORT_WRITE` 的 text 字符串、B1 相关内嵌 SQL 及其参数。全仓路径 diff 确认无 SQL、installer、catalogue 或其它冻结资产变化。清单 install-assets-a2-v2.json 恰90 steps，SHA-256 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673；O44 原 SQL SHA-256 e3afc5256e4a40ba441dfc1d393d5ca09097e6bd504efa2bfcb6081d007ad6b8；O16 cohort SQL SHA-256 15ca72dc57bc976d04f46ac30bfc4a21f22ae492524c9dff8b712358b771582d。保留原已验收的 O44 append 到 Q15 CAS 检查及原保护摘要。
