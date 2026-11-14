# M3 真人会话凭证边界

当前隔离候选有两层证据。应用确认可以证明数据库验证过 API 令牌、租户、用户、当时的 RBAC 和精确 Q60。真人会话边界对格式合法的请求返回 `HUMAN_SESSION_AUTHORITY_UNAVAILABLE`，应用角色无执行权限。它不创建新身份、会话、动作、回执或表。

## 当前源码证据

| 来源 | 可以证明的事实 |
| --- | --- |
| `full88-M3-human-action-current-source-inventory-20261028/decision-extension-contract.json` | 冻结合约候选要求可信身份提供者的 subject 映射到同租户有效用户，要求服务端验证的 `authenticated_session_id`，并将可信生产者及独立审核列为先决条件。文件 SHA-256 `bb6186481d8738448af4ae4e688db2bed4359ac69d154a66d353741b413e09c1`。 |
| `full88-M3-human-brief-native-keys-inventory-v2-stage-20261028/README.zh.md` | 确认原 Q60 键及用户、API 令牌、RBAC、Host 会话来源的有限清单。文件 SHA-256 `25fd8f5c765905e5790bedff23c70e505aeb7dcdff47f2144e4e776e8c56f981`。 |
| `dayu/services/startup_preparation.py`、`dayu/investment/composition.py`、`dayu/investment/storage/postgres_identity.py` | 现有投资身份服务负责公司、证券、来源等目录。公开 `Principal` 构造器只校验租户和用户标识字符串。 |
| `dayu/contracts/session.py`、`dayu/host/session_registry.py` | Host 会话保存来源、状态和时间。注册器可接受调用者提供的会话 ID，持久记录没有认证用户或租户。 |
| `human-review-action.sql`、`bounded-brief-human-ack.sql` | 原应用确认通过令牌摘要和当前 RBAC 绑定动作。Q60 确认重用相同动作锁，记录所选简报版本和摘要。 |

## 可提交独立审查的接口合约

- 可信认证服务独立完成身份提供者的令牌验证。审查须固定发行者、受众、签名验证、过期与撤销语义，并证明只有服务端能发行真人会话。校验失败、来源未配置或审核未通过时关闭入口。
- 同一个认证主体映射到唯一的有效租户用户。映射使用可信的发行者与 subject，创建或更改映射由独立权限负责。浏览器、CLI、模型和数据库请求参数只携带动作和目标定位，无法选择认证主体。
- 会话证据绑定租户、用户、受信发行者、认证策略版本、验证发生时间及有效期。若策略要求额外的用户在场证明，需由可独立验证的挑战绑定同一 Q60 摘要和固定 `ACKNOWLEDGE`。保存稳定会话凭证与认证证据引用，原始令牌和挑战响应留在认证边界。
- 首次动作在同一个事务中绑定会话证据、有效 RBAC、固定动作权限 `human_decision:record` 以及完整 Q60/Q68 目标，动作时刻由数据库生成。相同主体和操作键的重试校验相同动作摘要与历史绑定，授权撤销在锁后生效。应用、系统执行器和模型调用路径没有直接写权限。
- 独立审查验收需要真实受信发行者、映射与会话源的可复核证据，以及跨发行者、受众、租户、用户、操作键、会话/权限撤销和已提交响应丢失的对照用例。任何上游合约的来源变化都需要独立复核。

在本次核对的源码及冻结清单中尚未找到真人会话的可信签发者。隔离数据库使用真实应用角色和合成用户与令牌，验证现有 Q68 应用确认可正常提交且私有入口拒绝真人确认。测试中的 Q68 由原生类型与外键完整的合成数据建立，拒绝探针使用格式有效的合成 Q60 定位。
