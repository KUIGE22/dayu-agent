# P2 R4 · 原生前驱与安装顺序

本补充覆盖 R1 SHA-256 `e581a8666ddafcbfc529ae7cb14a48599a90e1606234f9ad2a4f5e8407a0d0d4` 中 P2a 原十四项同时执行的条款。R2 `7f21e695b038eefa44d0ed4354e3fde80d70d5888d761537a49fcc78373a5555`、R3 `a6a6c484099a125bfead58ff3370a484b369be79144c9c978afc99974867f507` 的身份、并发、历史和真下游验收约束保留。实现计划基线为 `1ff85548b881266fb4aae9b348b078eff93b6abc` tree `2bf40cc44746916bf2e7ee7ad4e24b76c078a3de`，其上已有待核的 P2a 候选改动。

隔离 PostgreSQL 16.14 上，原 53 CLI 和 P1 CLI 成功后，迁移到十四项第三步 `o26-eligible-market-source.sql`，原 `_read_shadow_q0_approved_market_v1` 在声明 `dayu_fill_control.producer_config_v1%ROWTYPE` 时报真 `3F000`。已保存只输出安全错误字段的合成诊断 `diagnostic.D4qOZg/pytest.log`，SHA-256 `70423f55f6f8243b4a9609b132125bd749d76753e1d7fa7dd29b527dd1f02c70`。原 `shadow-fill-config-binding.sql` 才拥有该实际表/权限/状态机；它还在原 v6 `shadow_execution_requests` 上添原 `bind_fill_request_config_v1` ALWAYS AFTER INSERT 及原控制目录。提前执行整个 owner lane 会提前改变原执行请求处理。禁止空 schema、占位表或函数、禁用函数编译、修改原十四项或以新测试 helper 充当 owner。

## P2a 真 R21 写入

保留同一安装 CLI 和绑定参数，P2a 成功输出固定前缀 `SHADOW_R21_APPROVAL_INSTALLED` 和三个实际执行资产的有序摘要。安装程序/README 说明该成功只建立审批写入和后续运行身份，运行身份未获材料化或历史读取入口。

P2a 仍逐项核对原十四项摘要和顺序；十四项原 NUL 顺序 SHA-256 `ea6723eaba2ed44ba3457c4ab041f9e1f06fab0d4ead2e813405dcdafb676bb4`。安装事务只执行其中 #5 `o16-r21-valuation-source.sql` SHA `784bf90226fe771c7148bb3e7bdfec24a787afb79c600bc59e946923c7721877`、#6 `o16-r21-reference-source.sql` SHA `6d09c1b09a386e0f4a9a551847507539ca5c4890f8cdc203e69ad00e08068d96`，然后本次 `cohort_authorization_v1.sql`。#5 先安装原共用市场 reader。两文件抵达的原 Q12、Q06、Q05/Q03、Q04、Q02、P1 sealed QP、原保留编解码和旧 immutable trigger 均已存在，实际许可增量保持对原 R21 readers 精确且必要。P2a 不安装原 O16 capture writer 或额外 Q22/Q23 权限/策略，并在独立原生验收证明原执行请求 hook 未改、无 fill control schema、无 P2b materializer、无 O16 执行权限。真实 R21 审批正负、关闭/重入/租户绑定、权限、原序和完整来源证据均照 R1/R2。CLI 和标记的本次安装摘要只覆盖实际三个执行资产，可信十四项整束摘要另测。确切研究安装资产 `job-owner-access.sql` 已授原 function owner 组织 `SELECT(id,status)` 和作用域读策略；沿原 F0 保护核实际存在该旧发牌，P2a 不重复授予，除组织已有核定身份外不依赖新写权限。

## P2b 完成原始来源 Owner 与完整 O16

P2b 使用自己的来源与实际目录标记，包括完整原十四项、实际 fill-control/source owner 证据及有效运行门授权。只在 P2b 完整同一事务验收并提交后向已绑定运行角色发材料化与读取权限。P2a 原审批 marker 保留。

在已验 P2a 活跃目录/标记后，以原具有审批和发布能力的真实 fill-control/source owner lane 部署前驱，先保留旧回归，再按照原 `test_b0_shadow_fill_config_binding.py::_install` 的六项顺序：

| 顺序 | 文件 | SHA-256 |
|---|---|---|
| 1 | buy-market-reference.sql | 0b0540dd838a6921e0bb7ef0d4fce8681790ac799b23286bfb022eed57af29dc |
| 2 | shadow-fill-config-source.sql | 2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485 |
| 3 | shadow-fill-config-release.sql | b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3 |
| 4 | shadow-fill-config-binding.sql | 0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1 |
| 5 | shadow-fill-config-publisher.sql | e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c |
| 6 | shadow-fill-config-request-hooks.sql | 3745c9aa84de5c67ccb23ec4384f9747c090233d53b462096c784ba1373a2a52 |

按原 `test_b0_shadow_fill_source_selection.py::_FILES` 顺序接下列原市场审批与读取资产，然后才安装余下 O26/O16 文件。原同测试还装原 population/lock preflight 作为源选择的依赖；P2b 实装前按选定原 protected execution profile 精确冻结这些已验 owner 前驱及预检/回执，排除原测试的 _fixture bridge 与假数据写入。O26 原市场 reader 实际需要以下资产上的 source approval、calendar 与 raw-source-slice。应同时在合法旧 profile 核实真实 release、publish/activate、来源审批与受绑定角色的权限实际有效。

| 顺序 | 文件 | SHA-256 |
|---|---|---|
| 7 | shadow-fill-source-approvals.sql | 969f43d312cecdb2c18e2989f6024bab273b8788a25c0424e267292b118267dd |
| 8 | shadow-fill-tradability-source.sql | 6311a1d228faddd24778780a6618a5980334f3d2a4a3e1c54084bebf6b7781ac |
| 9 | shadow-fill-market-source.sql | d187502c0f168619e60d4185d38149612722bda187d3bb6d7b01250d64a3b235 |
| 10 | shadow-fill-source-selection.sql | a2609c282e529d7b989a2a417d4cba69a9d1edfe407ddfa18af5c980b749f67f |

所有表中路径均在原 `docs/plans/shadow-execution-owner-20261114/`。来源 owner 事务完整验收真实 `producer_config_v1` 和 `request_config_binding_v1` 的 FORCE RLS、权限、immutability、原有效启用状态、配置绑定校验以及原请求 hook 真实 DDL 效果和旧原 ABI（不把变更当作无效注释）。权限保持已有的 protected owner 窄边界，R21 REVIEW/O16 RUN 登录不获 fill config writer/APP/SYSTEM。P2b 在受同一迁移序列保护的实际前驱之后，逐字节核完整十四项源和已安装 #5/#6 物理例程、权限、ACL、目录、父缓存及已有真实审批。执行 #1–#4、#7–#14 其他十二项的原相对顺序，不重放已审批的 #5/#6 DDL；无声明自洽代替已装实物。其后安装 P2b 受限 O16 runtime 门，验收原 C13→三臂→真实 O15/O44→冷读。R4 只重排实际依赖，完成标准仍是两个单元完成和全链实物验收。
