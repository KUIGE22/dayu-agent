# M3 安全修复与未解决边界（2026-11-25）

## 状态

- F1：本地修复；不是实际 IdP 部署验收。
- F2：本地修复及定向静态复核；最终运行输出见下节。
- **F3：未解决，不把缺前驱错误改名冒充安装成功。F4/F5 本轮未修。S4/S5 不可收口。**
- F4-b 仍只有 Host 冷读及 relay/consume 顺序编排的局部验证，生产消费调用者没有接通。
- 不修改固定 staged/PREAL SQL、manifest、既有 ACL 或 F0 源码；不 stage/commit/push，不连接非测试库。

## F1：签发时间与历史登录分离

`dayu/services/oidc_human_session_authority.py:173` 仅以 `iat` 的非未来、至多五分钟判新鲜度；
移除 `exp-iat` 及历史 `auth_time` 年龄上限，保留签名、issuer/audience、时间顺序、过期、challenge 与当前撤销查询。
会话截止取 `min(exp, challenge.expires_at)`。

纯单元明确断言一小时 token、三小时前登录通过，以及过旧/未来 `iat` 拒绝；短 token 截止不被挑战延长。
隔离 HTTPS IdP 同样改为一小时 token、三小时前登录，不再只发行三分钟/刚登录的特制形状。

## F2：未决操作不再被永久占用

- `dayu/investment/storage/human_session_migrations/schema.py:35`：移除会话层的 actor/operation 唯一占位，
  保留决策唯一性，新增同租户/主体/操作的自引用和唯一前代约束。新挑战追加替代边，不改删任何旧会话。
- 登记持有原动作锁；原 token 重验返回数据库 canonical 核验时间，不延长截止。
  新挑战必须严格晚于前代，且完整业务目标相同；过期未决可被重新验证，旧未决会话不得再提交。
- `record_decision` 在调用原 ACK writer **之前**，比较完整挑战摘要、authority、subject 绑定、策略、
  认证/核验/截止时间与证据摘要。公开 DTO 和普通 bearer 不能制造独立 verifier 的持久事实。
- Service 删除 `_prepared` 内存授权缓存；新进程可以持原事实继续 record，数据库仍负责来源、撤销和原应用授权。
  仓储将持久时间规范为 UTC，避免恢复时因数据库显示时区而改变纯值契约。
- 只改变未发布 M3 新 schema；不对已有审计库做隐式 ALTER/清空。旧版本目录漂移仍 fail closed。

明确测试：同断言两次 verify、新 challenge 替代、过期再验、实际新 Python 进程提交后独立只读核验；
11 项事实/目标漂移逐项断言稳定拒绝。各用例仍执行原全表/原 writers/收益风险成本字节不变量。

定向独立静态复核先发现两条排序问题，已修并补真实 PG 用例：

1. 较晚核验先登记、较早核验迟到，也返回同一 canonical 事实，不因完成顺序误拒。
2. 较旧已签名 ACCEPT 迟到，不能替代先登记的较新 REJECT；拒绝没有追加会话，原 REJECT 仍可提交。

复核者只读检查修复后范围，新增未关闭 H/M/L 为 0/0/0；未代替本机测试或 owner 复跑，也未关闭 F3/F4。

## F3：正式基线的实际阻断

不是只缺两份末端 SQL。只读独立调查沿归档 P1 的 401 条 FK 追踪：
Q60/Q68/Q69 的结构闭包涉及 68 张 P1 表和 5 张既有父表。
`utils/install_preal_predecessors.py` 只覆盖九份资产，并明确不是完整 bootstrap。

当前测试夹具 `tests/integration/investment/m3_trusted_human_session_fixture.py:117` 先安装原生诊断父链，
再 stamp 0008；**不能证明正式八份 revision 到 M3 可安装**。

本机另外创建独占 PG16，真实执行八份原 Alembic revision，无 stamp、无诊断 bootstrap，再调用 M3。
实际输出（驱动错误只打印 SQLSTATE 与服务端固定消息，不打印 DSN）：

```text
FORMAL_0008_TO_M3: REJECTED 42704 role "dayu_published_brief_ack_owner" does not exist
BASELINE_CATALOG_UNCHANGED: PASS; HEAD: 0008; M3_SCHEMA: absent
```

前后以 `capture_f0_baseline_receipt` 完整目录字节比较，原头和原基线均未改变。
这仅证明当前失败回滚安全，**不是 F3 修复或正向安装通过**。

不能直接塞入现存诊断 bootstrap/parent-delta：它们要求空父表，并替换既有 lease/ARC 守卫及权限；
完整 P1 还会重建 F0 已拥有的 Q01。F0 的 0010 与 M3 的 0009 另有共父、单扩展校验及 authority/history 边界。
因此本轮没有将诊断链自动提升为正式安装，也没有删除前驱校验、改冻结哈希、放宽 ACL 或伪造版本头。

仍需独立正式前驱安装单元：确定 Q60 所需完整资产闭包、逐字节摘要、父键/权限同源、F0 authority/history 联合准入，
在真实八份基线上证明干净安装、重复安装及全根事务回滚后，才能关闭 F3 并继续 S4/S5 收口。

## 最终验证

最终落盘后执行以下命令，未在运行中继续修改 Python 源码：

```bash
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/.coverage-m3-security-final python -m coverage run \
  --include='dayu/services/oidc_human_session_authority.py,dayu/services/human_decision_service.py,dayu/investment/storage/postgres_human_sessions.py,dayu/investment/storage/human_session_protocols.py,dayu/investment/storage/human_session_runtime.py,dayu/investment/storage/human_session_migrations/schema.py' \
  -m pytest tests/services/test_oidc_human_session_authority.py \
  tests/services/test_human_decision_service.py tests/investment/test_postgres_human_sessions.py \
  tests/investment/test_human_session_runtime.py \
  tests/integration/investment/test_b0_m3_human_decision_end_to_end.py \
  tests/integration/investment/test_b0_m3_trusted_human_session.py -q --tb=short
COVERAGE_FILE=workspace/tmp/.coverage-m3-security-final python -m coverage report -m
```

实际输出：

```text
171 passed in 145.56s (0:02:25)
Name                                                         Stmts   Miss  Cover
dayu/investment/storage/human_session_migrations/schema.py       1      0   100%
dayu/investment/storage/human_session_protocols.py              38      0   100%
dayu/investment/storage/human_session_runtime.py                74      1    99%
dayu/investment/storage/postgres_human_sessions.py             126      5    96%
dayu/services/human_decision_service.py                         62      1    98%
dayu/services/oidc_human_session_authority.py                  166      7    96%
TOTAL                                                          467     14    97%
```

这是 Python 行覆盖率，不是 PL/pgSQL 分支覆盖率。两个集成文件分别 30、33 项；其余四个纯单元文件合计108项。
保留全表不变量证据 `workspace/tmp/m3-s5-invariants-d1a3097f7de84b0cb5f887331b538826.json`：
144张原表、992个原函数定义/owner/ACL、43张收益风险成本证据表的原字节或摘要不变，禁止写尝试为0。
这份夹具证据不关闭 F3，不证明正式起库，也不是实际真人/生产 IdP 证明。

中途新增时间漂移负例曾因测试代码覆盖了待测 DTO 而失败，已修正并包含在最终171项中；
另一次跨进程失败发生于测试运行期间仍修改 schema 源码，未作验收。最终一次在源冻结后重跑全部六文件，无失败。

已实际执行：架构 `276 passed`；改动 Python 文件 pyright `0 errors, 0 warnings, 0 informations`；
`git diff --check` 通过；固定 SQL 原件/包件与钉住摘要逐一比较 `17/17`，PREAL lint `9/9`。
