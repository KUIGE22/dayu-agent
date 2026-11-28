# Primary O20 R3 独立聚合代码复审

2026-11-19 · **PASS** · 未关闭 H/M/L **0/0/0**

## 冻结对象

| 项目 | 标识 |
| --- | --- |
| 隔离工作树 | `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O20-Issuance-R3-worktree-20261119` |
| 基线提交 | `ed4591cdb8c8baf538960d6d9fbd305f379b5784` |
| 基线 Git tree | `6ef6e99e4e86fe1f03fb38461beb26d6b8705b38` |
| R3 候选二进制 diff SHA-256 | `dafe6a1d2fe1a7d1410a0c27d0cff6a4e62cb9e3f5ec5e1c48d782a64c15b961` |
| 已审计划 SHA-256 | `d358a89725797ed348d428d818c687de33433df7ed777a98f3b046f00a6f68dd` |
| R3 原生收据 SHA-256 | `79346321c7d528b0f29ac26a588ace2e2c4aa5c6a01d1d8a61a7b530e3fa9a6b` |
| 前驱原生收据 SHA-256 | `1c82048e2343ca112c2263efe894be27503ab49fc9b73bf557eb0d7444679d2d` |

现场 `git diff --binary HEAD` 与归档补丁字节一致，`git diff --check HEAD` 通过。改动限于计划的五个路径。复核重算了收据中的 87 项凭据 SHA-256，以及候选清单的 30 项源码与前驱摘要。八组命令的实际节点、退出码和每组运行前后的冻结记录与计划及收据相符。[R3 候选补丁](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/candidate-diff.patch) · [冻结文件清单](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/candidate-files.sha256) · [原生收据](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/validation-receipt-20261119.json)

## 源码判定

- Python DTO 校验原参数、返回值、NFC 与原 FRAME 指纹，在同一 owning transaction 调用发行入口并提交。R3 将 `P0001/JOB_CORRELATION_REQUEST_FINGERPRINT_MISMATCH` 精确映射为 `JobCorrelationInvariantError`，保留事务清理及其他固定诊断。[仓储入口](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O20-Issuance-R3-worktree-20261119/dayu/investment/storage/postgres_jobs.py:3408)
- SQL 校验原角色、租户及事务条件，通过 B1 锁定并验证完整 ARC 历史和原 attempt、lease，再锁定预算与 Q29。优先验证并读回原发行。首次发行才读取时钟并以同一事务写入 ARC、Q29 和 Q30 ordinal 1。列级权限、同值校验和原生守卫保留。[发行 SQL](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O20-Issuance-R3-worktree-20261119/docs/plans/shadow-execution-owner-20261114/staged-o20-issue-send-authority.sql)
- R3 合成 `LEGACY_READBACK_ONLY` 行使用单个 JSON 参数绑定，并断言写入后的全行。常规发行、物理 ACK 故障、同键竞争和原 no-send 回归使用原 300 秒主调用定义。30 秒续接定义只用于合成时钟、自然过期回读和后继 attempt，用原准入策略和专用队列获取真实租约，续接 worker 保持关闭。[验收测试](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O20-Issuance-R3-worktree-20261119/tests/integration/investment/test_b0_staged_o20_issue_send_authority.py) · [已审计划](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O20-Issuance-R3-worktree-20261119/docs/reviews/plan-20261119-primary-o20-issuer.md)


## 原生与宿主证据

隔离 Colima/VZ 的 Linux ARM64 guest 运行固定 OCI PostgreSQL 16.14。冻结 runner 未挂载宿主目录，清除了继承的项目 DSN，并在每个独立节点前后核对源码和资源基线。八个精确节点通过，跳过 0。宿主回归 2,942 项通过，Ruff 通过，Pyright 为 0 错误、0 警告、0 信息，收集到 8 个精确节点。[原生命令](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/run-native.sh) · [精确节点清单](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/exact-groups.tsv) · [宿主回归](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/host-regressions.log)

| 原生组 | 通过 | 验证内容 |
| --- | --- | --- |
| `frame-and-acl` | 1 | FRAME 向量、原生列签名、私有编码器和 ACL、RLS、guard 及原生 FK 差异 |
| `commit-ack` | 1 | PostgreSQL COMMIT 后断开原连接并注入 ACK 丢失，经不同 backend 以原键恢复。完整三表及补集读回，同键竞争、过期重放和请求指纹冲突 |
| `negative-scope-and-parents` | 1 | 租户、角色、事务条件、输入、前驱、旧 lease 和 inactive LEGACY 的拒绝与持久状态核对 |
| `lock-clock-and-expiry` | 1 | 用 `pg_blocking_pids` 和关系 OID 观测真实父锁等待，验证续期、锁后时钟、三类有效期最小值及跨期限拒绝 |
| `rollback-boundaries` | 1 | 各父锁等待取消、四个写入故障截点、提交前故障及持久状态回滚 |
| `original-f0-correlation` | 1 | 原 F0 四个 correlation v2 调用和原生权限 |
| `original-no-send-with-o01` | 1 | 持久 O01 的原 O20 close 和 O32 释放路径 |
| `original-no-send-without-o01` | 1 | 无 O01 的原 O20 close 和 O32 释放路径 |

清理退出码为 0。前后 container、network、volume 清单逐字节一致，隔离 guest 的容器与卷回到空清单，宿主 Colima profiles 和 Docker 当前 context 快照一致。收据记录独占 context 已删除，复审核实 owner 专属 pytest 根目录、profile、实例与附加磁盘路径已移除。前后均有无宿主挂载证据。[清理脚本](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/cleanup-native.sh) · [原生收据](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o20-issuer-r3-native.HkEGqY/validation-receipt-20261119.json)

## 接受范围

本切片覆盖合成前驱上的原生 `ISSUED`、原键重放与提交确认丢失恢复。BOUND/HOLD 由 fixture 装配。正式 bind、consume、G2、生产 0011 安装、JobService、Host、staged Q31 前驱兼容及真实 provider 调用均在本切片验收范围之外。本轮独立复审读取冻结源码和原生凭据，未另起 PostgreSQL。
