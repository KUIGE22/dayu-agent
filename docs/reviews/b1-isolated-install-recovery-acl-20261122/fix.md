# B1 计划修订记录 · R1

B1-M1（中）已按总控裁决修订，待原审查员复核。原审查的 H/M/L 为 0/1/0。

原件在相邻目录。原计划 SHA-256 为 `5b8554d53b4389332b94cc89d61caecc72b5bc9b56647a52ab6d3e716a793408`，原冻结清单为 `0ba03014378882c18d00bdf5c51a39788768517e7f82cdae86315abef37790b2`，正式独审 [planreview.md](../b1-isolated-install-recovery-acl-plan/planreview.md) 为 `4e529c8ec110bcb91a078e0012ccaa3e22f9fb4d398545ac922a764e4c482b87`。R1 [plan.md](plan.md) 为 `55c9d93db87bd773704ee602e96cc2b3dd219a2eeaf8de8e865096fc744905d2`，R1 [source-freeze.json](source-freeze.json) 为 `57dc538600773a14e7e5ce2fe33bc7f36131235387f199c9eb2ef9716a07b696`。

原计划第 42、46 行的错误约定及第 57–58 行对应的锁验证矩阵需区分错误来源。修订在原 RC reconcile 调用边界精确列出三个映射至 B1 来源完整性错误的 P0001 消息，以及十个原样传播的安全消息。原函数捕获 23 类时给出非法谱系；对 55P03 等已包装的其他异常，B1 保留 JOB_REPOSITORY_FAILURE。原函数中的 57014 默认越过 OTHERS。B1 直接锁 ledger 及后续 account、reservation、invocation 时，上述原生超时和取消按其实际 SQLSTATE 传播。

新增矩阵分别规定真实 recovery 登录的内部 Job 锁、ledger 及三项后续锁超时、独立 query_canceled、零交付、回滚释放和冷读前后像。不可从 JOB_REPOSITORY_FAILURE 反推锁根因。原处理器未自然产生的白名单诊断单独按源码核对。

R1 静态核对了原 commit/tree、12 份源码的工作树和 Git 对象、10 份直接文书和全部 90 项资产。新冻结清单逐项保留原字段，并增加三份原件及七段原始源码行字节摘要，覆盖原函数签名和锁、缺父或谱系分支、完整异常处理、issuer 引用与后续三个锁点。实施及 PostgreSQL 原生验证仍待复审与总控决定。
