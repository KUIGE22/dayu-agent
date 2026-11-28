# S0b runner primary r3 独立窄复审 R1

结论：原 **M-S0b-02 CLOSED**；先前 **M-S0b-01 CLOSED** 保持。新 open **H/M/L = 0/1/0**：实际 audit 递归枚举会静默吞权限错误，却被标为完整。该新缺陷不否定本轮13项实际通过，不重开已修首错载体路径；本代工具整体仍待新finding处置，不建议直接接受。

## 身份、对象与边界

reviewer为原M02报告作者，非本r3修复作者；原store/test作者身份不替代原产品完整独审。这里只审新runner收尾及其直接入口tests/data。原产品独审 `s0b-code-data-review-r1.md` SHA `8688fe5b6385be58c0608931761b3fea5553d413cf8ad9fa5efa73473e4dafa0` 不动、不扩大重核或重跑旧业务。

Wb = `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122`。
N = `Wb/workspace/tmp/o20-f-s0b-runner-primary-fix-r3-20261122`。
GO为Q的 `controller-S0b-M02-accepted-runner-r3-fix-go.json`，SHA `6000c99122d41ae1528a356177b54fa4d63866dc25d77d6e620be4811d1435a2`。
原M02复审报告SHA `f555aae2e8d09d674c980f32707b7fb19f180be6c717be5baa2612c76cf825bb` 保留原字节。

完整读取GO、实施报告、r3 runner/test全部源与r2→r3 runner diff；closed lifecyclecontroller和child为新物理副本、字节与旧已审源完全相同。只读正式raw/三command result/JUnit/本代12条audit引用及已知13入口现场的终端可用性；未运行任何源码、测试、子进程或外部服务。

| N/source-final 新源 | SHA256 |
| --- | --- |
| lifecycle_controller_r2.py | e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc |
| synthetic_child_r2.py | b33c1a8de4a3f5f1bc1692770352f3c8762563a1df31a8e3dffaeb915127a892 |
| focused_runner_r3.py | f5440c4b6fc92d50982582f0b19c5fc691b2f112c6dd6b4bacbba5abaf14c1be |
| test_runner_r3.py | e353bd60fd0f8477800b18d1fa2405d34274f51f022168aac34a729eea278a0b |

## 原 M-S0b-02 最终映射：CLOSED

原题意：focused runner在捕获已有EvidenceFailure后，裸source/protected/audit fact和write_report次错替换primary、丢失已知context/UNKNOWN载体。

新runner:72–87的add_error/observe逐项捕获，首个EvidenceFailure保 `original_carrier` 引用，primary/secondary异常对象不改写成文本；失败command的context/lifecycle原引用与available raw继续沿载体传播。source-before/after逐项observe，protect:96–104逐保护项observe，单项失败不会取消其余尝试。缺record为null；equality:107–110仅完整观察才返回true/false，缺项是None；初始失败跳过工具但继续收尾。

run:164–179在旧裸收尾位置改为独立观察、枚举异常捕获、逐audit fact，并单独保护terminal-write。terminal持久化失败加入有序secondary，最终抛RunnerFailure，保存原carrier/cause、context/raw/lifecycle、report_record=None、report_available=false及尝试路径；无先前primary时实际收尾IO为首错，不借上一成功命令PID。report正文只描述封定前事实，不自证自身seal：报告写失败时先前内存report可能failed=false，但没有返回成功pin，最终run抛错，不能据该内存marker声称healthy terminal。当前代码没有对此做伪回写或替换同名文件。

tests:95–164各用真实 `runner.run` 入口，工具/carrier部分测试侧monkeypatch，实际source/protected/control/报告文件仍走owned本根文件IO。首错对象、原carrier/cause/context/lifecycle/raw逐引用检查；连续后错顺序、剩余source/protected/audit/terminal尝试、无先错ctx空、terminal未建立、before失败无工具启动均有明确断言，不是只测Failures类。新finding是实际枚举器不传播某种底层错误，与该已修聚合器路径分开。

## 新 M-S0b-03-未修复-[中]-rglob静默漏audit目录却声明枚举完整

**位置**：`N/source-final/focused_runner_r3.py:123–125` 的audit_paths及 `168–172` 的完整性判定；对照 `test_runner_r3.py:69–73,140–143`。

`audit_paths` 返回 `sorted(root.rglob('scenario-audit.json'))`，外层先令audit_complete=True，仅当该函数抛错时改false并加入primary/secondary。但正式工具实际Python3.11.15的pathlib对PermissionError有显式吞错：已只读原stdlib `/Volumes/外部硬盘/wsk-data/runtime/uv-tools/python/cpython-3.11.15-macos-aarch64-none/lib/python3.11/pathlib.py`，`_RecursiveWildcardSelector._iterate_directories` :383–400在目录scandir失败后 :399–400 `except PermissionError: return`；`_select_from` :402–415也在 :414–415吞PermissionError。文件名selector同样有该处理。

具体静态反例：正常工具已返回成功；某个已知本次synthetic子目录的scandir抛EACCES。rglob只返回已访问分支的部分audit集合或空集合，run的except完全不到，未访问分支既没有Observation(record=None,error=...)，也没有有序错误；terminal的 `audit_enumeration_complete=true`、`missing_observations_are_unknown=true` 与实际缺观察矛盾，failures可仍为空、run返回0。若原UNKNOWN carrier已存在，也会漏掉本应作为secondary的这个枚举错误，并把部分audit伪标完整。保留真实异常对象的聚合器不能补救被rglob提前丢弃的异常。

本轮没有改变权限、注入EACCES、执行新反例或断言实际目录不可读；当前13pass现场是正常可枚举数据。finding依据实际3.11源码和新runner可达控制流，不是把理论风险冒充本轮失败。现有enumerate回归将整个 `runner.audit_paths` 替换成直接抛OSError的函数，故只证明169行try/except本身，未经过真实rglob的吞错层；其通过不能覆盖这一点。

**影响/严重程度：中。** GO要求缺观察明确unknown、每项尽力并诚实终态；当前会静默缺证并成功宣称完整，直接影响证据可核性。范围是新runner的audit采集，非产品store/Host资格问题。

**最窄建议**：仅在同一自有synthetic根用不会吞目录访问错误的明确遍历方式，按实际访问错误进入现有Failures并将枚举完整性false；对可继续访问的其余目录/audit和terminal仍独立尝试。不要跟随链接或借此增加外部扫描范围、通用inventory框架。直接runner.run回归在实际底层目录枚举调用点注入PermissionError（包括有/无原UNKNOWN carrier），断言完整性false、原对象/secondary及剩余尝试保持；不能只替换整个audit_paths为直接raise。无需改已闭合controller/child/store/test，或重跑旧8/47/444/3491。修复与测试须Root另授，本review不实施。

## 正式实际验证与13个模型场景

`N/final-validation-1/terminal.json`：40152B，SHA `37d078d5e9e0a7bc870c848941de3098d452b407d0ffa0f7131585a4c29d2843`，failed=false，source/protected before-after完整相等。
三工具commands与各result精确一致，actual argv/cwd/env/raw pins相符：

- strict PID61010，Node绝对路径+官方pyright/dist/index.js，实际4源、error0/warning0，rc0。
- Ruff PID61018，选定E9/F63/F7/F82、rc0。
- focused PID61019，仅新test_runner_r3.py，rc0；JUnit tests13/failures0/errors0/skipped0，stdout实际13 passed in 0.07s。

formal runner PID61009/rc0来自本代actual formal记录与父交接，非64001/65001。后两个值在tests和inputs中明确是纯模型PID，测试没有创建对应真实child；本代新真实synthetic child数0，不能将这13项计作原M01的6child生命周期重新资格。

| 直接入口场景组 | 数量 | 本轮验证内容 |
| --- | --- | --- |
| 原UNKNOWN + source/protected/audit/terminal单错 | 4 | 原carrier/primary/cause/context/raw/lifecycle保持；相应缺观察或报告不可用 |
| 原UNKNOWN + 四个连续收尾错 | 1 | timeout/source/protected/audit/report有序secondary，全部剩余尝试 |
| 无先错 + source/protected/audit/terminal单错 | 4 | 首IO成为primary、ctx/lifecycle空，不借成功PID |
| 枚举函数直接抛错 | 1 | 明确enum=false并继续terminal；未覆盖stdlib吞错点 |
| 全成功直接入口 | 1 | 报告真实seal成功才run0 |
| 初始source失败 | 1 | 未启动受控工具，后继fact/terminal仍尝试，focused_passed=None |
| 原KNOWN raw + 报告失败 | 1 | 原raw对象引用、actualcontext和carrier保持，report不可用 |

只读13个已知entry现场：1/2/3保UNKNOWN且对应source/protected/audit缺项；6/7/8的首IO primary及ctx空；10 enum=false；11成功；12 before失败且focused未运行。4/5/9/13故意terminal-write失败，因此terminal文件不存在，符合测试的可用性断言；没有为它们补造terminal。12条scenario-audit是受控unit输入文件，entry12初始失败未执行模型工具所以无audit，不是漏一个真实child。所有这些counter/断言来源与formalJUnit一致；不把模型audit正文当真实OS进程trace。

## 固定输入、DAG与正文前64证据

`N/final-inputs-r3.json`：19587B，SHA `5418c97e67f97a8ac1d3f5fb637103a0e836f7523a9bcdc8e738bd8451a3fc5e`。
`N/fix-and-implementation-r3.md`：3221B，SHA `fd14251a799b443789f27c0e39b29869a708a1197a7bbbdd7e06975375caacc4`。

从新index和正式terminal递归提取 **40个不同固定FileRecord路径**，逐件两独立O_RDONLY|NOFOLLOW FD完整读取，核FD读前后与named full stat9+flags、bytes/SHA全部匹配。包括source4、source creation、15 final artifacts、实际12 audit、旧protected/old8terminal及GO/review等；没有广扫旧树或重核283项。JSON/ns全部Python整数，先核raw字节再解释三工具结果。三command result等于terminal.commands，raw_fsync_closed_before_parse=true；JUnit使用已封snapshot，不升级工具自产generated XML。

闭合controller/child新副本和旧源逐字节相同。旧store `45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d`、test `d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19` 的完整当前pin仍与旧freeze一致，本轮before/after没有漂移；原8/47及旧coverage只引用为历史cohort，不重跑、不重新归属。

DAG为GO/原review/旧固定源→新source4/source-creation→formal control/raw/result/JUnit/audit/terminal→实施报告→final-inputs，self SHA外部交付，无futurehash或自引用。source-creation的4个真实post-exclusive观察为size0/0600/flags64，与最终新源dev/ino绑定；没有假造flags0初始分支或native调用计数。实际使用的closed exclusive代码先持续FD size0、native64或确认已有64，再ANYbody；seal_bytes后0444/file+parentfsync/独立双读。creation不是逐syscall独立trace，最终0444/64本身也不能倒推完整历史，保留旧报告对此的边界。

## 最终范围与停止

M-S0b-01 CLOSED保持；M-S0b-02（runner收尾IO替换primary/丢lifecycle）CLOSED；新M-S0b-03 OPEN，open H/M/L **0/1/0**。实际本代13pass/strict4零/Ruff零成立，不因新静态finding删除、改写或夸大。尚未slicecommit，不可作aggregate/整个goal接受。

无产品源码/权限/运行入口改动，无业务、S0b文件算法重新验证、Host/VM/Clock/peer/PG/network/资金或新workspace前缀，无新测试进程。G1可信真实producer、G2完整原history/required closure、G3真实Linux owner/root-opener/ACL部署仍未准入，原peer STOP保持。只建议Root处置上列窄枚举finding并另门修复/独审。本唯一新report封定后停写。

## 本报告新件创建观察

```json
{
  "created_utc": "2026-11-22T14:39:38.673008+00:00",
  "initial_flags": 0,
  "native_calls": 1,
  "before_ANYbody_size": 0,
  "before_ANYbody_flags": 64,
  "dev": 16777232,
  "ino": 106389323,
  "mtime_ns": 1795358378672885557,
  "ctime_ns": 1795358378672998850,
  "prior_durable_intent": false,
  "retrospective_creation_fact": true
}
```
