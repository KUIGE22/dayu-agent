# A1.3 只读操作计划独立复审 R2

**PASS，开放 H/M/L 0/0/0。** 本次复审通过首批私有只读投影、两个固定 wire 合同、44 项有序名单和当前实现缺项诊断。计划 SHA-256 `5b8197e15134fc7e25e50fd88868ac12ce97f88c25ce471324af8779e61f2ecd`。主隔离工作树干净，HEAD `0e7332d939afa61094bfa315c29f58712c0e43d5`、tree `f2ac8702c9b3df8632858c17795bbb048338dcb9`。 [R2 计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/plan-20261119-host-v3-operation-registry-reads.md>) [R1 发现](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-plan-review-20261119-r1.md>)

- **M1 已关闭。** `missing_host_store_v3_operation_ids_v1()` 无参数，只按规范顺序从 44 项减去实际已编译的两个 ID，返回 42 项。当前源码没有可用调用者数据得到 READY、任何阶段身份摘要、M 或授权的入口。全量编译身份检查归后继。
- **M2 已关闭。** 精确 catalog 和 19 列 writer 行保持私有投影。计划把正式分派前的同快照完整 seed 或活跃链校验交给唯一 owner，逐项要求安装态 M、定义回执、活跃计数和归档检查点。WHERE 的缺行及重行检查只判断符合谓词的原 singleton 形状，原 catalog 检查排除其他 off-schema ID。物理证据范围仍为原生阶段性只读前置。
- **M3 已关闭。** `a10003`、`a10001` 都严格为 3 字节。断字节、尾部、非最短和混用拒绝，响应有限上界为 512 字节，独立重算 40 字节的 catalog 响应与最长字段宽度 300 字节的 writer 响应均能容纳。
- **L1 已关闭。** decoder 失败为 `INVALID_REQUEST`，已判明的 schema 失配和 writer 投影失配为 `SCHEMA_DRIFT`。底层 SQLite 异常留给唯一 owner，按实际基码映射至 `BUSY` 或 `INTERNAL_INTEGRITY`。两个只读投影没有临时权限或提交状态分支。

已重新核对设计、A1 路线、操作顺序、真实 SQLite 前置和四个关键源码哈希。两条拟新增的规范源码路径均缺席。A1.4 合入差异集中于归档源码、夹具、测试及验收文档，未漂移原 schema、围栏和 P0 入口。R1 独立实测的 SQLite 3.50.4 种子行 19 列与类型、44 项要求顺序不受变更影响。P0 包的增量限于新规范 handler 文件，正式目录和发布留给后续资格。RUN 的原 runs-only 约束与 A0 可见性仍按计划保留至 A2 的联合裁决，本阶段没有 RUN 状态或查询路径变更。 [原生物理前置](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-read-owner-physical-preflight.json>) [44 项顺序](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/operation-registry-required-order.json>)
