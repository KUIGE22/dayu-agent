# P2b-1 · 原 Q0 成交配置和来源 owner

交付已真实审批过 R21 的同一合成库的原 Q0 配置发布、来源审批和原执行请求绑定，为后续三臂 O16 和原 O15 实际运行建立物理前驱。工作树 `Primary-Host-V3-Runtime-Slot-worktree-20261119`，分支 `codex/primary-host-v3-runtime-slot-20261119`，已接受 HEAD `02d32086625f7afb948a3c73b9682ff345e3732a` / tree `0e99b8318960e11dc8d0deb49c356e4064d448bb`。P2a 实装 `a7b38a4` / tree `71ec9d8391bfff27a2b3f13258a97f0b458e58ec`，实际 R21 有序 SQL SHA `700ea4e38bfeaf2dea6137967d685c2ef340522c95e51fafb6c207320fcfdf6e`，原生 `attempt-r4.4VSCxk/validation.json` SHA `592e6e5391dba5ada38a2af65e54aab24ce99ded27f696fe490018389d831fc2`。承接 R1–R4，R4 SHA `1031701019498b45faf5b2b5937ba55bd9713677e87cb37308f126e0c89b771e`。仅专用 PostgreSQL 16.14 合成数据。

## 同一事务实装

入口 `python -B -m utils.install_shadow_o16_q0_owner install --database NAME --archive-root PATH --tenant-id UUID --publisher LOGIN`，从独立 `DAYU_SHADOW_O16_Q0_OWNER_DSN` 接现有实际 postgres 部署权限。复用原研究/P1 的服务器、数据库、原迁移 advisory lock、RC/UTC/origin/零 temp/无 SET ROLE。首装同根核实际 P2a marker、原物理目录/绑定/保留审批，锁 F0 四父表和 Q02，原请求表在 `SHARE ROW EXCLUSIVE` 下全表核零存量。原 binding 不含回填，有旧请求则拒绝并保留旧行，禁止新造 LEGACY 或将其绑至现配置。部分新 schema/role/函数/表/trigger 拒绝。安装器只向独立预配 LOGIN 授 `dayu_shadow_fill_publisher WITH INHERIT FALSE, SET TRUE, ADMIN FALSE`，验证真实 OID/name、LOGIN/NOINHERIT、无高权或其他组，不与 P2a 登录重合。目标 tenant 绑定真实已验 P2a 范围，控制标记和回读保存该租户及唯一实际 publisher 身份。

顺序取原 `test_b0_shadow_fill_source_selection.py::_install` 的 population/lock preflight、`test_b0_shadow_fill_config_binding.py::_install` 六项、source selection 四项。均相对 `docs/plans/shadow-execution-owner-20261114/`，原 NUL 有序 SHA-256 `7cc161b9e25a663c38fa26292c88b6ff62d5182fa1e5a5978bc6a678e06f1944`，逐项核原字节，同一事务、无参数执行。前两项由原 source selection 实际抵达；原 v6 001–007 和 Job owner 权限已有原 53 保持。旧测试 `treatment._install_execution_fixtures` 另外替换 O44/追加多项写权限，此安装只取下列原资产，禁止调用 fixture 与 apps 试验 bridge。

| 序 | 资产 | SHA-256 |
|---|---|---|
| 1 | buy-source-population.sql | ac83c161c6ff94ef7d3101204e793321bb3c584eab34aa6f741bbcdbecc584e8 |
| 2 | post-lock-buy-preflight.sql | 4c15d313c535a823e1d6b2ed6bbebf9c37ccc194b2788d46f2de65acd048245d |
| 3 | buy-market-reference.sql | 0b0540dd838a6921e0bb7ef0d4fce8681790ac799b23286bfb022eed57af29dc |
| 4 | shadow-fill-config-source.sql | 2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485 |
| 5 | shadow-fill-config-release.sql | b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3 |
| 6 | shadow-fill-config-binding.sql | 0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1 |
| 7 | shadow-fill-config-publisher.sql | e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c |
| 8 | shadow-fill-config-request-hooks.sql | 3745c9aa84de5c67ccb23ec4384f9747c090233d53b462096c784ba1373a2a52 |
| 9 | shadow-fill-source-approvals.sql | 969f43d312cecdb2c18e2989f6024bab273b8788a25c0424e267292b118267dd |
| 10 | shadow-fill-tradability-source.sql | 6311a1d228faddd24778780a6618a5980334f3d2a4a3e1c54084bebf6b7781ac |
| 11 | shadow-fill-market-source.sql | d187502c0f168619e60d4185d38149612722bda187d3bb6d7b01250d64a3b235 |
| 12 | shadow-fill-source-selection.sql | a2609c282e529d7b989a2a417d4cba69a9d1edfe407ddfa18af5c980b749f67f |

`lookup_request_v1(uuid,uuid,uuid,bigint,character,bytea)`、`issue_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)`、`execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)` 是唯一可改旧例程。其原正文 SHA 依次 `8f6db31cf0107d3961240a40f98881c728e0f29c08e3c6b111ce122715970e3b`、`4e5c227141f29d560226b2674d4fedc43c777329e08deb67a1750d79138031d4`、`c2048607910cb84dd8704ed2ffd2ea876ef260b738ce2c10ebddbcd37967cee6`。#2 把 execute 变为 `220f4fe65d63a4181e7c0a1006296f4a210c40241e5e255f55bbd41f7c737604`。#8 最终三者依次 `adbb945140dff5ca5fd9fd67d0b2e0aeba8752782b4232f3cad7b17b9707f745`、`4baa4c79258eba347734b77fb68df83f81141232069ba493022afb203927f8d1`、`7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921`；不接受跳过 #2 的兼容 execute 路径。各 ABI、OID、owner、proconfig、全部原 ACL 前后严格等。`bind_fill_request_config_v1` 必须是原请求表的实际 AFTER INSERT tgtype 5、ALWAYS、指向原唯一绑定函数 OID、非内置、无 args/cond，#7 config 工件 guard 也为 ALWAYS。保留旧表/权限，原 O15/O44/F0/R21 的受保护定义和身份保持，O44 仍在 Q15 CAS 之前。

验收实际四表 `producer_config_v1`、`request_config_binding_v1`、`release_approvals_v1`、`source_approvals_v1`，源定义/owner/schema ACL、原 PK/FK、当前配置唯一索引、FORCE RLS/列权限、审批 immutable ALWAYS 和写者最小权限。原表额外权限只接受上表固定 SQL 的 scope，核额外默认 grant 和直接角色权限。新的 `dayu_fill_control` 注释标记绑定本 scope、publisher OID/name、已核 P2a marker、实际 ordered source 与限定项目原生目录。标记之外按可信输入独立核关键列政策和真原 hook。P2a 原标记保留，装完后仅当前阶段的只读重入验收精确原后继目录，P2a 的旧完整目录摘要会因已批新增对象/ACL 变化。相同已验范围成功只输出 `SHADOW_Q0_FILL_OWNER_INSTALLED <ordered_sha>`。本事务不创建市场、配置、绑定或经济数据。


## 原权限下的真实配置批准、发布与绑定

实装模块同一入口提供 `approve-release`、`approve-source`、`publish`、`activate`。前两个依赖原两张审批表的独立可信部署 admin 权限。原 function owner 只有 SELECT，并无原非 admin 审批账号。固定语句只在本库已验 owner 标记绑定的活跃 tenant 内按精确父键写原表，重复命中同字段回读，字段漂移拒绝；保持原表和角色，不给 publisher/R21 reviewer/O16 RUN/APP/SYSTEM 新审批表直写权限。

`approve-release` 输入 tenant、rule/config version、artifact ID/version、经独立审核的 exact canonical config bytes，核原 `DAYU_FILL_PRODUCER_CONFIG_V1` 摘要、独立 issuer profile SHA、指定原 producer body。本合成配置的部署候选是批准的原 combined BUY body `7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517` / `buy-combined-deployment-pin.sql` SHA `e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989`，不使用旧 fixture 的重复十六进制占位。原 release bind trigger 自动写唯一实际 publisher OID，调用方不提供该 OID。`approve-source` 先核同 tenant 的真实 release/config hash，按完整 typed identity 取真实 SEALED INLINE Q02，复算 actual inline SHA 与 receipt SHA 并匹配审核原摘要，以原 scope 插入 `source_approvals_v1`。验证实际市场、可交易性、日历及对应原有序 roster 全部来源，任何一项错字节/范围则拒绝。未获完整来源许可的配置不能通过下游原 source reader。

后两个从独立 `DAYU_SHADOW_O16_Q0_PUBLISH_DSN` 取真实普通 publisher LOGIN，开启 RC 写事务，`SET LOCAL ROLE dayu_shadow_fill_publisher` 且在绑定范围设原 `app.tenant_id`。只调用原 `publish_shadow_fill_config_v1(uuid,uuid,bigint,bytea)`、`activate_shadow_fill_config_v1(uuid,bigint,bigint,bigint,bigint,bigint)`，不得以管理员 SET ROLE 替代。原外门再次校验持久 OID/name 及专属组，原 writer 发 Q02 原 bytes/receipt、原 registry 登记版本及 hash。首次 activate 用原 NULL CAS，后续传准确旧 rule/config/row_version，按异常/重入行为返回真实状态。提交后只发已持久的 ID/版本/摘要，不输出凭据、全文或原始输入。发布候选配置不表明真正 BUY producer 已装，只有下游已审 producer 上线与原生调用能够建立该证据。禁止直接写 registry、发布 Q02、绑定或经济数据。

## 原生验收与下一阶段

1. 从专用空 PostgreSQL 16.14 先原 53 → P1 → 真实 P2a 审批，随后本 owner CLI。原生读回旧三请求函数和其他原保护层 exact，四表全部目录权限、ALWAYS hook 与 K41/Q15/Q74 安装前后数据。测试源哈希、原请求存量、半装、旧例程属性及无关 ACL 漂移拒绝。原机制仅持 role 的受限原 publisher 正常；普通 APP/SYSTEM/R21/未绑定账号不得走批准或 publisher 内核，原 publisher 也不能直写审批、Q02 或 registry。重入无 DDL，且保持原 P2a 批准。

2. 本阶段实际经 admin 原授权和独立 publisher CLI 发行并 activate v1，再核真实来源审批。同库独立 RR READ ONLY 后端逐项比较 release/source/配置表、Q02 的原 bytes/receipt、登录 OID、原 CAS 状态。至少覆盖错登录、互串租户、篡改原市场或 receipt/SHA、拒绝未审批及旧 CAS，确认零写。正例造原保护所需合成对象可调用现有 fixture，CLI 不 import 测试。

3. 实际 APP 登录走原 `issue_request_v1` 签发。无 current 时原请求和 binding 均零写。v1 激活后由真原 AFTER INSERT 得唯一 CONFIG 行，核 request hash/键、tenant、rule/config/hash，原 lookup/issue 同键回放零写。再真发并激活 v2，证明新请求绑定 v2、旧请求保留 v1 和原时点。原 execute 真走原授权时，在 owner-only 阶段无真正 producer 应保持 `SHADOW_PRODUCER_UNAVAILABLE`。不装任何 fake producer 或 bridge 来取得结果。

4. 将此真实 owner 与原已装 #5/#6 作为后续 P2b 输入。独立复算全十四项原 NUL SHA `ea6723eaba2ed44ba3457c4ab041f9e1f06fab0d4ead2e813405dcdafb676bb4`，逐项核 #5/#6 目录/权限和真实 R21 行，执行 #1–#4、#7–#14 原相对顺序。#3 依赖的原 rowtype、已审核 config 和来源闭包由本阶段提供；联合验收要以实际 Q0 父输入调用原读取，而非只看到 CREATE FUNCTION 完成。其后才装独立原 O16 materialize/read 与标记，执行 R1–R3 三臂及历史验证和真 O15/O44 推进。下游 protected BUY、O15/O44 exact 实际部署由其原 owner 资格单独核验，不由本阶段提前授予执行权。

写集 `utils/install_shadow_o16_q0_owner.py`、`tests/integration/investment/test_b0_shadow_o16_q0_owner.py`、README 和 tests/README。若确需复用 P2a 只读取证，先通知总控列入最小共享改动，原命令默认行为保留。本阶段安装及批准/发布/绑定原生通过后，才交接余下原十二项与三臂运行门。
