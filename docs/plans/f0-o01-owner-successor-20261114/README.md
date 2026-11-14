# O01 PostgreSQL 候选修订

候选沿用 `f8e93c30ad8716e1ac281d76a3e7086b0f814558:docs/plans/f0-pg-owner-contract-20261024/literal-f0-functions-DRAFT.sql` 的 21 入参提交、2 入参读取和原 Q01 的 19 列返回。原正文 SHA-256 为 `7f25a29fe753278131044057093c2c2ed2a0f359aea24b6147dfe5f3ee566fb9`，原 ACL SQL SHA-256 为 `8d3be7804c22a2d7a5ab746d5e68119eacf5e398855bad5fc20d4f490d3868da`。

在 PostgreSQL 16.14 中，原候选的 app 读取会因临时命名空间中的同名类型而拒绝有效租户。修订明确限定内建入参、变量、转换类型和 typed Store 的绑定类型。两个函数的实际参数类型、返回类型、所有者、ACL、`search_path` 和 `row_security` 延续原合同。

`test_b0_f0_outcome_owner.py` 在原 0008、B1 和 Q01 上对照运行两份 SQL。使用合成 B1 父行和真实 app/audit 登录，验证空读、租户及调用者拒绝、基表权限、原生提交及另一后端读回、同键重放和临时命名空间回归。正例保留 C1 向量的原结果与生命周期字节，按实际合成父行重建 O01 的顶层入参，证明 PostgreSQL 入口的校验边界。

候选 SQL 供隔离验证。完整发布仍需 B5 的安装与回退端点、B4 匹配接线、BASE88 和目标运行证据。
