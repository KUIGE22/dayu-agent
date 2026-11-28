# S0a r3 M3 证据工具限定修正候选

实际时间2026-11-22T12:11:53.447541+00:00。非controller，无commit/下一slice。原M1/M2由87dac2541c226e291b487ac8ce1eb5d95ecd51cac38ad8e385798032ff93c574关闭；原444真实历史及旧harness8a87…不变。只新增self-contained工具及定点测试，不import/reexport旧driver，不更改业务/存储或来源算法。

新Failures/EvidenceFailure只收敛本工具错误，显式保留原primary对象和有序secondary（不是隐式context）；execute分别尝试两个FD的sync/close/事实获取，随后停止，不执行下一工具；launch/wait unknown不伪造终态。run分别尝试commands/source事实/source-after/terminal，清理失败不能替换已知body首错；terminal写有限错误序列/PIDrc/可得raw，不将失败/半raw判健康。exclusive/seal/stable_read/parent同样按原首错→独立close等secondary保留。

定点反例：fsyncEIO+stdout close ENOSPC+stderr close EBADF（分别尝试）；wait异常保持PID已知rc未知；body error+commands seal+4个fact+source-after seal+terminal seal全部有序保留；close-only primary；launch未成功PID/rc未知；第二raw创建失败关闭已拥有FD；result-seal失败保留tiny child已知PIDrc及raw；实际tiny child NUL/非UTF8 bytes逐字相同。mock调度仅模拟本工具run，不运行旧444，不用测试成功授来源资格。

首次final session83643 terminal0；实际strict4文件0error/0warning、指定Ruff0、harness pytest18/0/0/0；自身完整line319/335=95.2239%、branch61/76=80.2632%、excluded0。新source/test首次OEXCL NOFOLLOW持续FD，正文前64、0444/file+parent fsync/双读；final后没有热改/重启。

**独审边界必须保留**：当前异常载体没有单独argv字段；argv在调用ToolCommand及正常命令结果中。PIDrc/raw与primary/secondary是显式字段。这是否充分满足GO异常路径available argv保留由独审/controller判断，本报告不自判M3closed；发现需改须新明确fix，不能热改本冻结。

validation实际SHA d5b3c1e646d7b8f4daaccafa3094386065cae94d04517622b895ff26cbea8f8f；全部19raw完整bytes及物理身份在其中。旧四件（codec/test/README/旧harness）before/after全stat9+flags/len/hash相等且等原r2 source_map。所有旧raw/docs/metadata未写。
