S0b M-S0b-03 strict audit r4 — fix and implementation delivery

本代只修复自有 synthetic 审计树的底层枚举错误被 rglob 吞掉的问题。新 runner 以 nofollow 的 owned FD 显式打开目录、scandir/next、逐 entry stat；PermissionError、读取中断、entry 错误和清理错误均保留实际 path/stage/原对象，complete=false。已观察 partial 子树和可访问 sibling 继续读取，source/protected/terminal 尽力收尾；不把空 partial 当完整。每个 iterator 和 owned FD 独立一次 close，次错有序，不重试状态不明的 FD 整数。不改权限、flags、旧 epoch 或 metadata，不通过新 pin 重绑旧对象。

M01、M02 依据原独审保持 CLOSED；closed lifecycle controller e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc 与 finite child b33c1a8de4a3f5f1bc1692770352f3c8762563a1df31a8e3dffaeb915127a892 逐字未改。产品 store/test 的原 45bc…/d776… pin 及 before/after full facts 相同。M03 已实施并完成本代正式验证，等待独立复审；不自行宣告 finding closed、0/0/0、下门或整项目完成。

一次 final source materialization 后，唯一正式 run 由已保存的 source-final/focused_runner_r4.py 执行；runner PID63911，actual wait exit0。strict PID63913：实际4源、error/warning0；Ruff PID63915：指定 E9,F63,F7,F82 为0；focused PID63921：21 passed，wait0。终态 SHA fd0cc766726d718424bbf65ca8bc8e975f6c659191512842410376ee2cc7a467。所有实际 argv/cwd/env/PID/wait 和六个双流 record 都在 terminal/index；双流终态后封存，先 raw 后解析，源/保护项前后相同。没有新 child 资格：64001/65001 是直接入口模型内显式构造的 PID，UNKNOWN carrier/context/raw/lifecycle 的引用和原异常顺序在 pytest 中断言；模型执行器不启动其假 child，不可据模型 marker 追认真实 OS Popen。

21 = 13 项直接受影响的既有 runner-entry 模型回归 + 8 项新增底层枚举案例。新增包含有/无原 UNKNOWN 的真实目录 scandir(fd) EACCES、中途 next EIO 并保 partial sibling、真实 relative entry stat EIO、合法 nestedtree 的五个 audit、nofollow symlink、iterator-close 与 ownedFD-close 双次错、synthetic 实际 open EACCES。不是仅 patch 整个 audit_paths；旧 whole-function 故障用例仅保留为13项回归之一。固定21 ids和entry-N映射列入 inputs；entry4/5/9/13 故意在 terminal-write 抛 ENOSPC，因此该 terminal 真实不存在，不填健康默认、不制造历史文件。

外层 authority audit scope 仅 final-validation-1/synthetic，本次确实合法空且 explicit enumeration complete=true。21 个负例模型输入位于同 run 的 test-cases；不扫描该输入根冒充 authority inventory。各 unit 自身 runner.run 仍严格遍历它自己的 synthetic，失败分支/未知 partial 体现在模型终态。entry19/link-out 保留，只 lstat 记录链接自身，不跟随目标；pytest 实测目标 inode 未被 scandir 访问。模型事实不归属外层 authority 输出。outer audit 空不能替代模型的非空五 audit 正例或受阻分支反例。

working1/2/3 原 raw/terminal 保留。working1 的20pass/1fail是 close 故障注入过早命中 fixture 创建的 parent sync；仅调整 test 注入至实际收尾阶段。working2 的21pytest通过，但 outer strict audit 正确拒留存 symlink，整个 driver failed=true；未将这次运行升级为通过。working3 只把模型输入移到 test-cases，authority仍 synthetic，strict4/Ruff/21及完整 driver终态0。index保留每轮 source前后 record、实际命令和失败。working为可变候选，早期源身份记录不伪称早期正文另有不可变副本；最终4源是 working3 已通过的相同 bytes，封后未修改。

四个最终 source 首次 OEXCL|NOFOLLOW 新 heldFD，实际 initial empty flags0 → native return0 → empty flags64，之后才任何正文，0444/fsync/close/parentfsync/独立双读；逐文件实际观察见 source-creation-r4.json。新 control/raw/report 均经 closed exclusive/seal_bytes 同样64-before-body。首次 materialization 的外层编排是实际 inline tool invocation，不另造原 harness source；正式全部执行 typed 源（controller/child/runner/test）已磁盘保存并 strict4。pytest 自生 XML/cache 仅未授资格中间件；权威 XML 是独立封存的 pytest-snapshot.xml。源创建记录不伪称先于其自身的 durable intent。

未重跑或重归 old8、产品47、444、3491、coverage。未动 r2/r3 原件，未建 workspace 直属名，没有 Host/VM/peer/Clock/PostgreSQL/network/service/broker/funds 行为，无 commit/accept/nextgate。残余：本修复是本地合成模型/真实文件树的 focused 证据，独立 review pending；没有新业务链或 OS 环境资格。此交付之后停止写入与运行。
