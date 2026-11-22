# S0b M-S0b-01 controller-only r2 修复交付

仅新代验证controller生命周期修复，等待Root独立复审，不自收slice。原store `45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d`、原test `d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19`、原controller `2e63d55368260307e4aa3d0fcacb1283acd341e42b93be80a75d9ef710169740` 均保持原件；新runner正式前/后完整FileRecord一致。原47项及store旧coverage仍归原cohort，本次未运行/改归属47、444、3491。

新controller保存原Popen对象。任何初始launch/wait异常仍按发生顺序留下primary，若Popen已返回则对同一对象作一次1秒有界harvest；收割成功不抹除首错或冒称PASS。终态后继单列ChildLifecycle，不倒写首次CommandContext。只有实际wait返回rc才允许fchmod/fsync/parent-sync/独立fact。UNKNOWN不执行这些封流动作，只逐一尝试父ownedFD close，记录实际PID/argv/UNKNOWN/未封路径，close次错仍不阻断另一个。无kill、命令重启、timeout后健康猜测、产品runtime seam。

实际新source4全部strict分析4/error0/warning0，Ruff仅E9/F63/F7/F82为0；正式focused pytest8pass、0failure/error/skip、2.20秒。实际runner58425/0、strict58426/0、Ruff58435/0、pytest58436/0，原owner session2004已wait exit0。完整actual argv/cwd/env/HOME/PID/waitrc/raw-beforeparse见final-validation-1各result及terminal。8项只针对harness：两种首次wait异常后同对象harvest0仍失败；两种真实仍活UNKNOWN（含双closer次错）；真实success上下文；launch未确认；纯载体传播；真实wait后result记录错。6个真实小child PID为 `[58439, 58438, 58451, 58449, 58440, 58447]`；载体传播单测中的123仅明确合成context，不是真实process资格。

两次UNKNOWN是controller返回时的真实未知与存活：无seal调用、raw不生成FileRecord、父FD独立close、原异常与TimeoutExpired/close次错按顺序保留。测试随后在新root写独立release标记并对原对象wait0，属于后发生的测试清理；不把controller UNKNOWN重标KNOWN/PASS。保留未封raw原路径和0600状态，未把其内容当原closed-durable证据。unknown记录详见6件scenario-audit及inputs。

源4为controller、focusedtests、finitechild、typedrunner，全在source-final且首次封定一次，beforebody观察为exclusive返回时真实empty0B/64。controller.exclusive在OEXCL/NOFOLLOW新FD size0、initialflags0/64核验后，若0则一次native64，并再次核size0/64才允许body；所有source/control/raw/report沿该路径。未利用first-ledger例外写0flag正文；无C3式先body后64。每次文件/父屏障与独立读回由同一显式Failures账本保主次。工具自产JUnit/cache仍为出生未资格scratch；JUnit在producer真实终态后独立snapshot走新0B/64封定，不修原工具文件metadata。

AST差异范围：旧顶层函数/类改变 `['TerminalRecord', 'EvidenceFailure', 'Failures', 'execute', 'run']`；新增 `['ChildLifecycle']`；另W由相对位置计算改为同一原Wb固定绝对值及1秒harvest常量，属于新代路径绑定。run唯一额外字段是失败child lifecycle输出；产品算法与测试源零写。完整旧run/旧产品semantic解析函数保留但本fix从未调用，不把本次8项当它们的整体验收。working1类型失败与working3冗余类型判断失败均留原文；working2通过后为补actual场景context审计而新增bytes，working4重新8pass后才冻结正式源。final源未热改、无额外正式attempt、无auto下一代。

边界：本次未新增coverage门或重跑原store覆盖率，不声称新controller全分支覆盖。原G1/G2/G3、完整F来源/历史closure/Linux opener与运行部署依旧归后续owner；未运行Host/VM/peer/Clock/PG/网络/真实服务/资金。自有child与文件全部在本新root，未创建workspace前缀、未清理旧场景、无commit/accept/下一gate。newfix focused0与原product47真实成功是不同cohort；独立复审pending。
