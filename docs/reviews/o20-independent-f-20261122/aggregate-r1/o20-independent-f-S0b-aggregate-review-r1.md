# O20 Independent F S0b aggregate 独立深审 R1

审查时间：2026-11-22T16:32:43.987094+00:00。结论：本 work unit 未发现新增可操作缺陷；open H/M/L = **0/0/0**。此结论仅供 Root 决定 aggregate gate，未自行接受、提交或关闭整项目。

## 冻结范围与方法

- 工作树：/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122
- explicit base：8245e38747bf277d46fecb44dbaa03d85361b28f（已接受 S0a aggregate）。
- HEAD：99588af4670f3e82198ed2b83257e069f1e66b5e；tree：ace4e33957f225b8240ec0366294bc36e54269fb。
- base..HEAD 单一 slice commit，共 217 文件；全部 committed blob 与当前工作树逐字一致，Git 状态 clean。范围含实际 store/test/README、原产品数据、R2/R3/R4 修复链及 R5/R6 caller binding，不重审此前已接受 S0a 算法。
- 依照 deepreview 的完整差异审查方式，检查源代码、错误/清理路径、数据索引、真实命令原始流/终态、独审映射及 Git 归档与物理原件的区别。本轮仅只读，不执行被审代码、测试、probe、ACL、coverage、库、服务、Host/VM/peer/PG 或网络。

## Findings 与已修问题映射

无新增 finding。以下既有问题已在本提交有效路径内闭合，未用成功批次掩盖异常分支：

1. M-S0b-01：原控制器 wait 异常后仍封流。当前 canonical `workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122/s0b_validation_controller.py:380` 的 execute 持有同一 Popen，错误时仅一次有界 harvest；KNOWN 才封定，UNKNOWN 保留 PID/未封路径并独立关闭父 FD，首错与次错不互相覆盖。其 SHA e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc 与 R2 qualified body 逐字一致。UNKNOWN 后 test owner 的 later release/wait0 未回填原状态。
2. M-S0b-02：runner 后续观察/报告错误替换原错。R4 `source-final/focused_runner_r4.py:61,79,89,114,228` 保留原 carrier/context/raw/lifecycle，逐项观察并保存 secondary；缺观察为 None，不伪造健康 equality。
3. M-S0b-03：rglob 遗漏权限错误而报告 complete。R4 同文件 :154,175,203 改为 held/no-follow 目录 FD、scandir 逐步错误记录、逐 entry 核验与完整性汇总；partial entries、EACCES/EIO、symlink、iterator/FD close 均不会被升为 complete。
4. M-S0B-R5-01：工具结果仅内存存在便解析。R6 `workspace/tmp/o20-f-s0b-binding-metadata-r6-20261122/binding_driver_r6.py:49,88` 在 h.execute 返回后先双独立读取已耐久的 command-result，再核整条 CommandRecord 与 raw pins 一致，然后才解析 stdout。当前 README 绑定 qualified e9 canonical，未再导向历史 2e63 控制器。

R6 独审 SHA cf951877edf7c06bee3c3397898c574f76db9d93989a90aa2237736ef67d1d17；Root 当前 local-source-commit GO SHA ea205b30440573b3fd605fef31573ad207f65570a1cc9720a94aa54a5d5a9ffa。旧 5213282f… component acceptance、b8426b09… hold 与失败 working 原件保留其历史语义；ea205… 仅解除本地 source commit hold，不是部署或完整业务验收。

## 产品源与不变量

`dayu/services/internal/o20_f_record_store.py` SHA 45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d；test SHA d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19。二者保持既有独审字节。

store :195–246 的 owner rootFD/逐层绑定，:248–312 的实际双开读回与只读观察，:313–365 的 origin 校验及发布，:372/391 的公开入口均纳审。持有 caller 提供的 trusted rootFD 后只关闭自己 dup；目录按 NOFOLLOW、owner/mode 验证，拒绝 namespace 混入。原生 rootFD opener/生产 ACL 认证是已批准的后续 G3 边界，未虚列为本 slice 缺陷。

发布遵守 material items → origin → F 最后；每件 own O_EXCL temp、0400/file fsync、双读、无覆盖 link、父屏障、仅 unlink 自己成功 temp、再父屏障、final 双读。完整同值只追加所需屏障后 EQUAL；不同 F/origin/job 不覆盖。既存 partial、nlink2、barrier 错误不回填成完整，不删除旧 temp。retained temp 仅合法有限名字的 lstat，不读内容、不清理。只读路径不 fsync、不 repair/reput，真实 stat9/字节/来源条件未满足仍 UNKNOWN；异常与逐 FD 清理保留首错和 secondary。

## 数据、物理身份与归档

独立使用同时打开的两个 NOFOLLOW FD，核全量字节/SHA、full stat9、flags、前后 held 与 named identity；ns 始终 Python 整数。当前 Root GO 的 55 项物理 pins 全部准确一致，共 908,504B。另递归检查产品及 R2–R6 六个 final-inputs 的 202 个不同 path/SHA 记录（排除 R4/R5 明示的 working_history），201 个为当前 full-pin 一致。

唯一非当前 pin 是原产品 `s0b-final-inputs.json/source_map/3` 的旧 README：旧 SHA fa41cebcda321d816d313610e863136479bd74809579b4eb3573fd711f538ba4，现由获批 R5 改为 a07d1f053e2d05c7ec1c5c10c570cb32c801e09cfc0e3a9c230670d3558ff006。R5 封定 `readme-before-r5.md` 保存旧字节且 SHA 正好 fa41…；该历史记录不冒充当前原 inode，当前 README 的 R5/R6 pins 均一致。旧 working source snapshots 同样不升为当前 pins。

`binding-controller-archives/archive-map.json` 四件控制器文书与固定原件 SHA/字节逐一对应；Git 归档为新 inode、0644，只提供可审内容，不承接原件的 immutable/full-stat authority。承认这种区别，不运行 archive 代替 authority。

## 实际 cohort，未重复资格

- 原产品 FS：47 pass；line 303/313 = 96.80511182108626%，branch 91/112 = 81.25%，excluded 0。JUnit、fixture index、coverage snapshot 与原实际 PID/终态保持同一批，非本轮新跑。
- R2 lifecycle：8 case，6 个真实 child；strict58426、Ruff58435、focused58436 均 rc0。UNKNOWN 两例的真实后续收割边界保留。
- R3 runner model：13 case；R4 strict audit：21 case（含原13，不相加成34），strict63913/Ruff63915/focused63921 均 rc0。model PID 不冒充真实 OS child。
- R5 实际 strict/Ruff/probe 为68077/68083/68084；存在旧 metadata 缺陷，因此不作为当前修复证据。
- R6 formal driver70725真实 rc0；strict70726（6 files）、Ruff70729、probe70730 均 rc0。其 fresh 结果仅证明这三工具和当前 caller 绑定，不是新的47/8/21 cohort，不运行 coverage/ACL/fixture。

当前 README 为未来获准复现明确 PYTHONPATH canonical、独立 COVERAGE_FILE/手动输出；probe 使用实际 test import、__file__/spec/code filename、环境与真实 PID，而不是 alias/wrapper 注入。未以 import-only probe 宣称真实 FS 或服务验收。

## 残余范围与 owner

本 slice 为候选 FS store 及验证控制器源/证据闭合。G1/G2/G3、原可信源生产、历史真实性、生产 opener/ACL、真实 F 服务、O20 four-writes/Q32 与统一业务 cohort 均未获资格；由原 source/deployment/business owners 后续完成。Root 决定 aggregate acceptance 与下一 work unit，整项目未完成。

`git diff --check` 仅十处已说明 EOF blank：九个严格检查 stdout 原始流和已 qualified test_lifecycle_r2.py 的末空行。它们是保存的冻结字节，不构成行为缺陷；未修写原件。报告之外无写入、无 index/source 修改、无 commit/push。
