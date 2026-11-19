# P2b-1 R2 · 固定发行档案和原来源闭包

本补充覆盖原 `p2b-owner-plan.md` SHA-256 `6be6d43e0e7c5fdcc1602a42282ffcab1b5d355c9f4c981492421b1a5ad0642d` 的 profile 和来源审批；其余原十二项、写集、R21 与真实 v6 hook 约束保留。基线 HEAD `02d32086625f7afb948a3c73b9682ff345e3732a`、tree `0e99b8318960e11dc8d0deb49c356e4064d448bb`。

## M1 · 唯一已核定 issuer profile 字节

实际 `shadow-fill-config-release.sql` 只要求 64 位十六进制；原 publisher 把持久审批列置于 `profile_binding_sha256`；原 retained reader 验该字段格式和原 receipt，未定义一套 canonical profile 前像。搜索现有 docs/dayu/旧 fixture 只找到这个协议和测试使用的重复字符。为本 Q0 owner 新增固定配置发行档案；不改原收据 schema、原 owner assets 或消费协议，不新增 PostgreSQL 关系或配置参数。

以下单行是 exact 948 字节 compact UTF-8 JSON，无 BOM、空白或末尾 LF，键为 ASCII 字节升序，数字只有整数 1。原 body SHA-256 `32d1341d5d3b35f2cdcb545eba101b35c4246483fdf62ba7e306523b7639bd30`。

```json
{"approval_relation":"dayu_fill_source.release_approvals_v1","config_reader_sql_sha256":"2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485","config_schema_name":"investment.shadow-fill-simulation-config","config_schema_version":1,"deployment_sql_sha256":"e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989","owner_role":"dayu_platform_function_owner","producer_body_sha256":"7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517","profile_name":"SHADOW_FILL_CONFIG_V1","profile_version":1,"publish_function":"dayu_shadow_execution.publish_shadow_fill_config_v1(uuid,uuid,bigint,bytea)","publish_sql_sha256":"e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c","publisher_role":"dayu_shadow_fill_publisher","receipt_schema_name":"investment.shadow-fill-simulation-config-receipt","receipt_schema_version":1,"release_sql_sha256":"b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3"}
```

Profile frame 是 ASCII 域 `DAYU_SHADOW_FILL_ISSUER_PROFILE_V1` 拼接一个 `0x00` 后接上述 exact body，合计 983 字节。`issuer_profile_sha256` 固定为 frame SHA-256 `474582eca928ed78ba882bf0fdc947686d62616e0740aad7a8d6a5e9e1e55b2f`。它绑定实际原 release 表、部署/发行/读取资产、批准的原 combined BUY producer body、两个原 role 与真正发布例程。tenant、实际登录 OID、artifact/config 身份和 bytes SHA 仍取原可信审批及对应目录，不能用 profile 替代身份或授权。配置可以先发布给已批准的下一实际部署，生产可执行状态归后续原 producer native 验收。

`approve-release` 从固定代码前像重算并写入唯一 digest。CLI/API 不接收 profile 摘要、任意发行前像或任意 producer body 作为权限输入。对已有同键 release 必须先核同一 profile、原 producer body、确切 scope、config hash、实际 publisher OID 再返回。任一不符固定拒绝，未标定 scope 或 alt body 同样拒绝。读取所给 config 文件仅为核原 bytes/digest/类型；固定档案不来自该文件。

`publish`、`activate` 在实际 publisher 事务调用原受限入口后、COMMIT 前，将原返回的实际 `producer_config_v1` 行与发行收据前像交叉核验。复用原 compact sorted UTF-8 JSON 语义，以原 `_shadow_fill_config_receipt_v1` 的**同一** JSON 形状构造期望 receipt，字段来自受限返回的 tenant、配置和工件键、content/config hash、已核定的固定 body/profile；`publish` 另核返回 content/hash 与传入 exact config bytes。原 receipt 期望 SHA 必须等于原返回 `producer_receipt_sha256`，且 body 和 scope 相等；不符同事务回滚，禁止给 publisher 增加审批表 SELECT 或改旧原 SQL。测试以原 PostgreSQL encoder 对比新期望字节/摘要。该检查是新受支持 CLI 对持久可信审批的二次核验，原 SQL 权限继续由真实 admin 发行与原 publisher 角色分隔。

原生负例用隔离 admin 构造 scope/bytes/键均正确但 profile 是另一合法 64hex 的旧审核行，再用真实新入口重复 approve 和独立真实 publisher 调 publish；证明拒绝后 Q02 和 registry 零新行、原审批行/时间未动。另以原隔离负例配置尝试 activate，确认原 CAS/时点没有持久变化。正例独立物理连接对真实 release 列、原 Q02 receipt bytes、配置 reader 返回的 profile SHA 和固定 frame 四者取证。CLI 明确拒绝任何自选 profile 参数。

## M2 · 仅验收实际发布配置抵达的原来源

`approve-source` 取同一已绑定实际 tenant 和 exact 版本配置，要求存在真实 `dayu_fill_control.producer_config_v1` 和对应已发布 SEALED Q02。使用原 `_read_sealed_shadow_fill_config_v1` 获取原 retained canonical config bytes、issuer receipt 验证结果、`config_sha256`、`issuer_profile_sha256` 与原有序三个直接 source。同事务比对 registry/同 scope release 的完整配置键、内容/receipt/body/profile，验证真实 publisher 与已批 origin。有许可但只有 release、未见真正已发布 config 时拒绝。这里的“已发布”允许尚未 activate，避免申请来源审批与激活互锁。正常验收顺序为 release、实际 publish、验证并批准闭包、实际 activate。

闭包取原 retained config 中按角色/序号固定的 MARKET_PRICE、TRADABILITY、CALENDAR，并严格展开原两个输入实际抵达的来源，禁止从请求名单任取其他同租户工件。

- 市场工件查原 typed Q02 完整键及 producer receipt，复用原 parse、`check_pg_retained_original_receipt_v1`、`sources_pg_retained_market_price_input_v1` 和原 business-content 哈希规则。原来源数组与原 receipt 的 `source_refs` 按原 canonical bytes 完全相等；按 `intrinsic_pg_retained_source_v1` 拆原成员身份。按原已核 typed market record 检查 INLINE 或 SOURCE_SLICE carrier 对应实际叶和原 raw bytes。
- 可交易性复用 `_read_shadow_fill_inline_artifact_v1`、`_read_shadow_fill_source_slice_v1` 及原 retained/knowledge 解析。按原 `_select_shadow_fill_tradability_v1` 的完整记录顺序，先取每条原 typed SOURCE_SLICE carrier，再接原 knowledge 的 CALENDAR/TIMEZONE_MATERIAL；用原 `firstunique_pg_retained_roster_v1` 保留原首序去重，复算并精确比对已有 `sources.sources` 与原 whole-source-set 约束。按原窗口/原真 calendar、time-zone 关系核一组；不只检查当前命中的交易记录。原份数和字节边界沿上游，拒绝不明来源类型/布局/实体、多值或冲突，不遍历任意用户 JSON 路径。
- 输入的 exact artifact identity 与独立 reviewer 期望 inline/receipt SHA 必须命中已核闭包的一项，对实际 SEALED INLINE Q02 重算两份原 bytes SHA 后，才在原 `source_approvals_v1` 按原 config hash 写；同键相同原样回读，不一致报错。不能用表的 artifact FK 代替闭包，也不能只信原 authority 的 `config_hash` 或请求自报 roster。新 CLI 可为同一 config 多次批准不同真实成员；每次同 root 验完整闭包，插入范围可缩至当前合法成员。候选 INSERT 后，可信 admin 在同一根事务和已绑定 tenant 下暂切原 function owner，由原 `_assert_shadow_fill_source_approval_v1` 复验实际获批成员，再恢复原角色。复验失败撤销本次写入。原 source 选择器内需要已有审批的检查作为批准后验收，禁止用它作为未批准全员证明入口。

隔离原生回归：只有正确 release 尚未发布 config 拒绝；完成实际 config publish 后，以另一个同 tenant 的真 SEALED INLINE 工件（合法 schema、真实摘要/receipt、未被此 config 或嵌套源引用）请求批准仍拒绝；嵌套 raw carrier 换成另一个合法但非所选对应版本亦拒绝。各负例从独立连接证实原审批行数和 bytes 未动。正例批准完整实际 closure 后，以原 owner-only `_assert_shadow_fill_source_approval_v1` 核每个真成员和 withheld/来源字节变化拒绝，再按 R1 跑原发布配置激活、实际 v6 请求绑定样例。R21 已核审批表、账号和入口均无变化；P2b 三臂后继仍需自身 native 证据。
