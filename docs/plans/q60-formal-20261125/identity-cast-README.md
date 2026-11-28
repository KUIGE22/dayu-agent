# CHECK 精确列空转换与历史 v3 观察

本页只记录 `dependency-closed-run-v3.json` 对应的历史接受判据与真实观察，不把它当作当前原生 CHECK 验证器的验收。
原产物不覆盖；后继实现及当前测试边界见 `native-check-README.md`。

## 原问题与修复边界

`a015:p1363` 的 `weighted_error_sum_ppm` 实际为 `numeric(38,0)`。
PG 删除直接列上的同类型、同 typmod 转换，而旧源表达式与反解表达式比较未识别该事实。
`ExpressionColumn` 读取真实 `atttypid/atttypmod`、类型 namespace/name 与 `format_type`，替代只有 typname 的映射。
共享 canonical 仅对未限定直接列、完全相同的目录类型和 typmod 折叠；不同 typmod、非列及未知限定名不由该规则放行。
限定名按标识符段比较，不拼接成字符串猜测等价，不把 quoted `decimal` 当作内建 numeric。

## 历史真实结果

命令：

```bash
source .venv/bin/activate
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_provider_input_v2.py -q -s --timeout=3700
```

历史唯一最终日志为 `workspace/tmp/q60-identity-cast-final.log`：`1 passed in 535.29s`。
这是记录首错与回滚的探针通过，不是安装通过。

| 项目 | 实际观察 |
| --- | --- |
| execution_kind | dependency_closed_subgraph |
| executed / passed / failed | 1616 / 1615 / 1 |
| blocked / tainted / after-stop | 118 / 559 / 4606 |
| 首错 | ordinal 1623，a015:p1607，ck_q68_inline_25 |
| SQLSTATE / 消息 | 55000 / Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:ck_q68_inline_25 |
| 原 p1363 | passed，目录类型 numeric(38,0) |
| baseline / restored SHA-256 | f8eee916adfb63642bcea7afd3c7f14b3a07b6329ab34cdbf813a5fd93686c9d |
| retained_objects | 0 |
| installable / live_acl_verified | false / false |

`body-order-identity-cast-v1.json` 摘要为 `bd825f53a84ee7c904dabf1f01fd5b8cb6445eb7c90fe8f3be470238a65462c4`；
`install-order-identity-cast-v1.json` 为 `1ab92948fc04654f12dcdd4c4d6db037f553aad7797bc07dc3d748d02cc806a4`；
`dependency-closed-run-v3.json` 为 `5c4338b17076a1f73b98b1b456b2bcadb8c7740cd7f88646c441154031ac9bac`。

## 规范化矩阵与后继动机

`check-normalization-matrix-v1.json` 在独占真实 I 原根内记录 17 类、34 个真实 CHECK 往返；
原约束 p1607 的负数常量由 PG 绑定为 int4，而手写 canonical 将源侧判为 int8。
矩阵还发现旧 Decimal 规范化把 38 位尾数 98/99 合并；PG 原生 CONST Datum 实际不同。
因此实际 conbin 或运算符集合的单边自证不足，当前 CHECK 改用独立原文解析见证和完整原生树比较。
矩阵本身只取证，不扩大生产白名单或签发安装许可。

## 验证与未覆盖项

历史 CLI：`673 passed, 1 skipped in 208.85s`，日志 `workspace/tmp/q60-identity-cast-workspace-sealed.log`。
历史精确空转换 PG 整文件：`6 passed in 33.31s`；表达式纯测试与架构：`321 passed in 6.12s`；目标 pyright 为零。
两次较早闭包日志 `q60-identity-cast-dependency-closed.log`、`q60-identity-cast-accepted.log` 被主动中断，不计为最终证据。

旧索引/触发器/策略整文件为 `2 failed, 54 passed in 59.76s`：CASE/EXISTS 负例实际仍拒绝，但错误码为 55000 而旧断言期望 0A000。
旧源码摘要重放证明该差异在本轮前已存在；没有改断言掩盖它。
键与策略仍使用共享 canonical，其数值精度风险不因 CHECK 原生后继而自动关闭。
旧 identity PG 测试现已跟随 CHECK 原生接受边界迁移：无 typmod 的非列转换如被 PG 完全消去，按原生绑定等价接纳；
有 typmod、错常量与错误实际类型仍必须拒绝，变异测试改针对原生比较核心而非已退出 CHECK 接受路径的手写折叠规则。
