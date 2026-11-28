# A2.2a RUN_CANCEL 纯组件代码独立复核

结论 PASS，开放 H/M/L 为 0/0/0。核验接受 R3 的纯取消申请、判定、首办完整计划及旧 A0 wrapper 的纯匹配。采用合成输入。

- R3 SHA-256 `a593522f931d77f71bf76b9408176d7dc2669f3ab25082e633fd9f4e65631e24`。基线 `52cfba6bfd8e480b1742cb498413f2272bd1c479` / `2392102854b58ed8fb67d301b83b86b588e7f718`，候选 tree `4695bf9fe0abf499122e4c582f59d3ebb4b31548`。现场五路径状态及 SHA 全部与清单匹配，基线到候选的 full-index binary diff 与冻结 patch 逐字一致。patch SHA-256 `588380b82a4e5a418dc586bd163f9f1ec768a856798f35a54065233915c69793`，清单 `098f7e379885b650809a497f0bb46451aa039655bf0b9702f69764d9bb23a1ff`。
- Contracts SHA-256 `025eebe0a872a335e2ba7f8e4e1568dac74b3bb23ae4b2606506f993c6174f15`，handlers `103b7c8e9ab36c413f4922627e6909d1b15ff1ad74a430a886a6f0f647bf1606`。最初 H/M/L 0/1/0 的 visibility 证据遗失已关闭。候选和待查 DTO 均保留实际配对三态，planner/matcher 移除硬编码 ordinary 的重验；同公开行的 PREPARATION/OUTCOME_VISIBLE 留在 denied 分支。此事实本身没有运行授权。
- 独立核严格 65536/65537 字节及 discriminator，两个错误 mode 直接拒。最大 33,688,579 bytes 逻辑结果的完整前后像按原值匹配，当前 schema/A0 上限独立。保留新取消时间 UTC µs six digits Z、相邻版本和只准五字段变化。最终生产源 c07 原生独立向量 12/12，三库 encoding，证据 SHA-256 `3a50c137769be7b57c8dc21b885f47392e8b86f706a70ba8372ff85c41810b85`。
- 旧 A0 synthetic wrapper 的原请求/peer build、semantic/hash、原 pre/post roots、first tuple、原 kind3 和 key101 得到了原字节验证。版本相等拒未增版的字段漂移，后续允许实际 row_version 增大后按原 first tuple 返回原匹配材料。匹配本身不会证明 live/SEALED、历史提交或 caller 资格。不新增 SQLite 连接、DML、时钟回调、dispatcher、receipt/counter 改动；独立 c07 rollback 上限证据保留在此前 proof。
- 独立聚焦 165 passed。作者广回归 534 passed、2 skipped，目标源码 branch coverage 为 contracts 99%、handlers 94%。broad 日志 SHA-256 `8f5cb693e318356253a7b2ad816dde0a3c1277a01f852fc0fa1db2110dd78ad8`，Ruff、Pyright 和 Git diff check 通过。P0 五步临时 wheel 实际安装返回 NOT_ACTIVATED，回执 SHA-256 `7a36999b3678cf9046bebfe8ff77bba674ed3bf39cb71d0973655c86198981e3`，wheel `8dbf6176ea95f6a9c8726e84f8f3fc9f549b4348f016b522cc7a57615172f871`。未改 c07 DDL、legacy registry、A0 或 P0 入口字节。

独立中心 owner、持续 receipt 容量需求、归档及普通 transport 均待后继验收，固定目录仍编译 9 项、缺 35 项。复核期间没有修改主工作树。
