# Outcome 最低版本时钟环境修订 · E1–E3 修复记录

**PROPOSED_FOR_INDEPENDENT_REVIEW**。原独审开放高／中／低为 2／1／0。总控已接受三项发现，本次仅提交修订设计，待独立复审逐项裁定。

|发现|提案中的修订|后续必须独立取得的证据|
|---|---|---|
|E1 高|第一门在已观察到的 /home/wsk.guest 下独占创建任务根，重核完整父链。writer 把专属 workspace 显式传给原路径和代际 resolver。所有可写目标、临时目录、pip、pytest、OUT 与回收清单均限定在该根。|准备阶段取得实际父链和文件清单、tempfile 选择、各阶段前后路径及原 resolver 结果。已有元数据 bea650 仅为基线。|
|E2 高|独立 QA 的合成 writer 提交后以本任务 keeper 保留 WAL/SHM，无写事务。读者为独立新 exec，仅装入本安装根和有限依赖。真实函数身份、完整 origin/映射、唯一已登记 SQLite 读连接上的原生 authorizer、原页及物理健康状态分别留证。验证器独立核规范字节。|止于根1单例的原始请求/页或异常、W19、实际安装函数身份、只读事务记录、原关闭与 generation 健康结果。原 writer 的 synthetic clock 始终标明归属。|
|E3 中|准备进程产出收据后退出。独立首例 GO 只允许根1一个非空 DISCOVER，读者退出、交回原始收据即停。总控另行接受并下 NEXT GO 才可运行其余双根数据。|准备收据、首例收据及独立后续 GO 分别绑定相同输入。每个安装根提供本根的实际数据，保留首例失败原状。|

原提案 13117 B，SHA-256 为 0b64a2ed214a589de20eba5338b583e111403afbe9e20c9bd406cba007e5a27c。外部原件存于本轮 QA 的 qa/qualified-clock-environment-plan/r1/amendment-before-r1.md，原计划收据为 38365495cd3cd79d602400ac822933d539d539a061dd291ce33444748de8fdbb。原独审 1c15f4c7e1e108413c58bb22ee0cf99dbdd25f735916277a6ec3601b692ea9ba，总控决定 6e5eeebe6c0f00084bd47621dde0aa9f20a64b8d2bbcbecdecb6756260002029。本次修订正文 19790 B，SHA-256 为 a653e49122758fb8d6ef12fde492f593e4b4b7746f0f504857ade684771e0b9b。

实际最低环境、原时钟及两个安装根的数据结果尚待所列各门取证。原读体计划、原时钟源、既有失败与原准备材料各有单独固定的身份。本次未运行 VM、时钟、数据库或测试，也未改动生产文件。
