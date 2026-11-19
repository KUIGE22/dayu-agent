# O16 P1 R2 独立代码复核

**PASS。未解决 H/M/L 为 0/0/0。** P1 范围为原 Genesis8、O02/O08 与 C13 前置的实际共装和同版只读重入。

## 审查对象

- 基线提交 `9fa5e879a3d2a626fe44f1e663c3a07af223eb75`，基线树 `8e89ac3bb156dd257c4f97de512cb3d0e88e8fd4`。候选树 `a46a2e7222b0c45038c7c34ed04b056a17511644`。候选补丁 SHA-256 `39aa06aafb52be1f48436dcda914ff3603816779ff3216ce877e5a5f8e800e88`，六文件清单 SHA-256 `4e65b0dcc0545a51d7d6594dd3db87c5fe40493eeb7c99ac5a5a1cf949f59f51`。六份实际文件与清单和候选树对象逐字节一致，`git diff --check` 和冻结补丁反向应用检查通过。 [冻结补丁](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/attempt.ZcY4lx/candidate.patch>) · [源文件清单](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/attempt.ZcY4lx/source.sha256>)
- R2 相较原候选树 `69c36b89d25cef30a7d68ef1601191bfbe8014c9` 变更安装器、专用集成测试及测试说明。Genesis8 共用实现和原回归包装器保留原候选字节。此前审查已核对提取前后提交的 11 组有序 SQL 字节一致。 [前一轮独立审查](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/attempt.YTsfQC/code-review-final.md>) · [批准实施计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/runtime-prerequisite-plan.md>)

## 结论

- 原 M1 已关闭。安装根事务在迁移见证下先取得 12 个固定前驱关系的 `ACCESS SHARE` 锁，再独立读出真实目录。首次 DDL 前检查原 Q09 的关系属性、所有者、ENABLE/FORCE RLS、完整策略集合、原双角色 `tenant_isolation` 及其 `USING`/`WITH CHECK` 表达式、表授权和空列授权。部署后 Q09 只增加批准的函数所有者表权限和 `state`、`row_version`、`sealed_at` 三列更新权。同版重入再次查真实目录和既有摘要。 [关系保护检查](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/utils/install_shadow_o16_prerequisites.py:364>) · [安装根事务](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/utils/install_shadow_o16_prerequisites.py:448>)
- 其余 11 个直接前驱关系共享关系属性、租户策略和表授权核对。R2 对指定列授权按授予来源、角色、权限类别与写入列收口。原研究、F0 关系和 O15/O44 的保护快照仍独立重读，原 O44 调用位于 Q15 CAS 前。W01/QP 的发布和封存继续沿原独立登录与 SYSTEM，C13 合成数据经原 Q11–Q14 相位守卫。 [原保护读取](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/utils/install_shadow_o16_prerequisites.py:350>) · [冻结测试](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/integration/investment/test_b0_shadow_o16_prerequisite_install.py:343>)
- 本版新增原生拒绝覆盖在合成库实际关闭 Q09 RLS 和持有原迁移锁两种情况。冷连接检查 Q09 原 OID、RLS 状态、未生成安装 schema 和原研究目录保持。恢复原 RLS 后继续实际安装、只读重入、角色拒绝、W01/QP 与 C13。控制器的精确专用 PostgreSQL 验收 `1 passed in 50.91s`，退出码 `0`，前后冻结摘要一致。日志 SHA-256 `c0dbf08d0610246912457ebbe7317b0b836b4bfcbbde0527ae1884b6655867e8`。 [原生验收日志](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/attempt.ZcY4lx/pytest.log>) · [前置记录](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/attempt.ZcY4lx/preflight.log>) · [后置记录](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/attempt.ZcY4lx/postflight.log>)

本次独立 Ruff 检查通过。Pyright 指向实际依赖解释器后报告 0 错误、0 警告。

后续 P2 仍需真实 R21/O16 路径和 O15 已推进后的外层 ACK 丢失恢复验收。本审查仅核对冻结文件、静态检查和控制器合成验收记录。
