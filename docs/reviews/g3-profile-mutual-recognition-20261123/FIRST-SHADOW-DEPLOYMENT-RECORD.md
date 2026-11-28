# 第一次 P-REAL 影子库安装记录

部署于 2026-11-24T11:00:49.750481+00:00。正式影子基础设施已安装，业务登记与 G1/G2/G3 签收待完成。

| 字段 | 实际观测 |
|---|---|
| Docker 环境 | `colima` |
| 容器 | `dayu-preal-pg`，ID `fc15ecfef3819b6b6d0bcd2c3541803deb37690a8f063aef4227f1b2a36aebee` |
| 内部网络 | `dayu-preal-net`，ID `e09637bf9a175410c99601230a9b63ab9ed317baa11a001b15bf8ed0445854ae` |
| 数据卷 | `dayu-preal-pgdata` |
| PostgreSQL | `160014`，postmaster UID `999` |
| 数据库名及 OID | `dayu_preal_shadow`，`16384` |
| 集群系统标识 | `7711691185278681132` |
| 本次启动标识 | `2026-11-24T11:00:22.982385+00:00` |

从固定离线包提交了 53 段研究基线、45 段 O20 前驱及七份 P-REAL 资产。独立读回确认内部网络、零宿主端口、SCRAM 和受限角色目录。账本、Job 与回执表均为空。参考 [实际拓扑](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/preal-first-shadow-deployment.Pxxu5r/topology.json) 和 [证据摘要](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/preal-first-shadow-deployment.Pxxu5r/SHA256SUMS)。

部署名与本机 Docker 环境按既有影子部署授权选定。首租户 ID 须由业务侧签发，固定安装 ID 和账本命名空间随首次登记冻结。F 存储由实际 Host 写入身份初始化，G1/G2 的来源及签发身份待落实。G3 签收继续使用实际实例的原始观测材料。

[首次登记草案](FIRST-SHADOW-REGISTRATION-DRAFT.json) 已记录本次安装 ID。库内仅有建库时的默认组织，账本为空。首租户和正式账本命名空间待签发与确认。
