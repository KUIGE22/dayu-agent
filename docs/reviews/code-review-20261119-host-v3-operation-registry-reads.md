# A1.3 私有只读组件代码独立复审

**PASS，开放 H/M/L 0/0/0。** 范围为 `SCHEMA_VERIFY_V3` 和 `WRITER_STATE_READ_V1` 的纯 CBOR 合同与两个私有 SQLite 投影、44 项固定目录的缺项诊断及 P0 实际分发。正式授权、完整编译目录、启动验证、M、RUN 和交易恢复均不在本次验收。 [已接受计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/plan-20261119-host-v3-operation-registry-reads.md>) [计划 R2 复审](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-plan-review-20261119-r2.md>)

## 冻结

| 对象 | 值 |
| --- | --- |
| 计划 SHA-256 | `5b8197e15134fc7e25e50fd88868ac12ce97f88c25ce471324af8779e61f2ecd` |
| 基线 HEAD / tree | `1931eb04187acac9ca0bd8f8465b9512c8eb44f3` / `eb35f40a4a58cb3de7456eaa9bfe1a13f66bf09c` |
| 候选 tree | `c5219a5b89356160a3933cfc57e1ae874a18f0cc` |
| 八文件清单 SHA-256 | `d43339a5d0f2a9384587dd126d6383b593d4e0b9c6fcb60179199f6ce8fa6d74` |
| 精确二进制补丁 SHA-256 | `72a71c572fbfdef3af27355c8a6b20ee7bfee0e9316a238ceecc4c4fe589a255` |
| contract / handler 源 SHA-256 | `003b68ef48ec91a73ef56bf44fc4c52f65687b7f2836587bfb86095106fa9f43` / `89554d5cf4bbbf94316130e550aff919122481d167a21509e49a845a396e6a6e` |

独立核对八条路径、精确文件摘要和候选 tree。基线至该 tree 的 `git diff --full-index --binary` 逐字相等。逆向补丁检查和 diff 空白检查通过。静态部署测试是获批的范围补充，仅把必有叶从四项更新成实际六项，保留四项缺席和不完整部署测量必须失败的原断言。 [补丁](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-final.patch>) [文件摘要](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-final-files.sha256>)

## 核对结果

- 两条唯一请求 `a10003`、`a10001` 均精确为 3 字节。独立重跑 controller 冻结载荷的 decode/encode，3/3/40/195/300 字节均原样。原 19 列顺序、严格 int/blob/lowerhex text/null 类型、epoch0 完整 seed 和非零相邻序号约束符合 R2。精确 44 项和依原顺序缺失的 42 项全等。无 caller 输入、READY、身份摘要或准入发行端。 [独立向量](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-independent-native-vectors.json>)
- 私有 handler 在接触连接前拒绝错误请求类型。既有 owner 的 BEGIN/query_only 连接内执行实际 catalog verifier 或有界固定 19 列 SELECT。无连接创建、提交、PRAGMA 写、DML、DDL 或任意 SQL 输入。坏请求为 INVALID_REQUEST，catalog/writer 形状漂移为 SCHEMA_DRIFT，native SQLite 异常保持私有边界，未来中心 owner 才做公开分类和活跃链核验。真实合成目录、围栏、只读事务和实际页字节保持证据已复核。 [原生只读证据](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-native-read-components.json>)
- **L 已关闭。** P0 包体增加唯一规范 handler 文件。临时源码在 handler 缺失负例后恢复其原字节才运行 static 缺失负例，两项独立。旧发行角色精确集合、P0 入口 AST 和原输出保持。实际五阶段分发均退出 0、进程组清空，验证 wheel 及隔离安装中的固定集合和原字节。实际 console 返回 NOT_ACTIVATED，临时目录已清理。wheel SHA-256 为 `4a5150883cde7a31fc5f7eb50ae7136c39d3d6effb7235c0478ea6980f24b1b0`。 [五阶段日志](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-wheel-smoke.log>) [分发回执](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-wheel-receipt.json>)
- 独立聚焦测试 124 项通过。最终较广套件 362 项通过、1 项原文件系统相关跳过，另选出的真实 wheel 测试 1 项通过。两个生产文件含分支覆盖率均为 100%。Ruff 通过，Pyright 零诊断。 [独立聚焦日志](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-review-independent-probe.log>) [最终测试和覆盖率](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-broad-final.log>) [类型门](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-final-static.log>)
