# O20 F S0a r2 修复独立源码／数据复审

审查时间：2026-11-22T11:51:10.044613+00:00。

**结论：原 M1/M2 在本新冻结中 closed；新增直接邻接 M3 未关闭，open H/M/L = 0/1/0。** codec同包coherence与harness类型/文档/strict范围已实质修复；但新harness不满足其首错保留承诺，完整交付source gate仍待该窄问题收敛。新444/strict3/覆盖率结果真实保留，未回填旧源或追认为S0b/S1/S2资格。

## 精确输入与范围

Wfix=`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122`；D=Wfix/docs/reviews/o20-independent-f-20261122。baseline为3456a5b55134a95eb8169c41787e6009d8c574be。

|输入|实际SHA256|字节|
|---|---|---:|
|正式codec|b0182aea3c20e6e72496fc76b987be013cb615d9335c6521d72559b996efa892|37046|
|正式test|ed42155a914c5ec9c966b87826d55ab75260ea816a7973a42bc46a9a428231c0|29894|
|workspace/tmp/o20-f-s0a-fix-r2-20261122/validation_harness.py|8a87e05ed3c35d340f2a5763eb5cf47a82c7be9199acf2953b9609fac64c2591|26893|
|tests/README.md|e2c38d72918a18d79dd8cf9c585e54a9d99a5f7d19557d0a8842c3562db5aee3|272424|
|D/r2-s0a-final-inputs.json|701fe23ddf8fbcf1789dd63dd7be4cd163e3114e78325764d95c784f07c063d9|7263|
|D/r2-s0a-validation.json|2d245b14c89550e93925726dd01f4cbb2337e2f4fdbe22514ae95d900fc4e5d1|1654110|
|D/r2-s0a-fix.md|0a591f6caacfdb3ad5749661e1a43d2bc8c9e937ffb0bf34306e9971fdb454a0|1552|
|D/r2-s0a-implementation.md|9695c6afc4d0a1d4af2e9aa60fc7a0c84da02018849c99966f12ecc85f81ee54|3440|
|controller-O20-F-S0a-M1-M2-fix-r2-go.json|69e77e6324771d7d98b4e5088d2b8d6cb0654866fef051f0860ebabe8dafa013|实际读取|
|旧冻结review|9f8ccd9bcb0bd03cad49e419d160d1fc5a7b0e72faf92daef367b486882fd1cc|原件保留|

复审仅原两M及新harness必要邻接。formal source_map四件、source creation、validation/fix/implementation及四个upstream的当前完整stat/flags/bytes/SHA全部吻合；19raw完整base64与各实际原件bytes/长度/SHA/stat一致，harness嵌入完整源也与正式源逐字相同。没有执行harness、444或任何工具/资格路径。

旧W与旧report均冻结，不可回写其0/2/0。状态是旧M成立→root69e接受并给定精确补充→新隔离Wfix实施与首次final验证→本报告分别关闭M1/M2并记录新邻接M3。旧421/strict2和原失败保持历史，本新数据不迁移到旧源。

## M1 closed：同一manifest全部声明读事实精确闭合

新codec唯一实质diff位于OpaqueObservedCandidateV1：在read_facts前新增root明确要求的origin_manifest_bytes，复用已有有界canonical decoder。它核原manifest SHA==origin_sha256，manifest.parent==观察parent，manifest F length/hash==实际F；facts数恰为declared items+2，中段逐条canonical顺序exact ref，两个open的byte_count/raw_sha256均等对应declared item；ORIGIN两open的长度/hash等原manifest，PROOF两open的长度/hash等实际F。

正例complete_observed_candidate保留原完整12声明项，构造14件端点+全items事实，没有删声明求绿。新增23类反例直接覆盖缺一/缺十一/全漏、多/重复/乱序/错ref、item长度/hash、parent/F、origin length/hash/bytes/canonical及origin内parent/F identity、proof端点。长度反例保持原hash以独立击中length门。完整范围检查与原UNKNOWN属性均在，无IO、wire/F/schema或认证变更；同包数据自洽不意味着实际FD读已发生，更不证明G2实际required closure。

## M2 closed：实际新harness typed/docs并纳入strict3

新harness以StatRecord/FileRecord/CommandRecord等有限TypedDict/Evidence union表达记录；15个实际函数参数/返回类型及中文函数文档全部存在，未见Any/object/cast/ignore或人为隐藏新增工具诊断。最终strict配置真实相对include codec/test/该harness，共3源，Darwin/Python3.11；实际summary filesAnalyzed3/error0/warning0与声明相符。

原M2缺的是新证据代码工程边界及strict范围，新源码和真实检查已关闭该缺口。此结论不把类型检查当正确性证明；下述首错问题是走读新证据消费者发现的直接邻接问题，不追改原M2或原2源的历史PASS。

## M3-未修复-[中]-harness的finally清理／终态写入会替换首错

- **位置**：新validation_harness.py execute293–319（尤其303–312），run351–368；同模式也出现在sync_parent163–169、stable_raw172–189、exclusive220–222及seal_bytes238–239。
- **承诺**：run323文档声称“任何异常首错保留”；本次复审明确要求检查证据首错/cleanup与raw-beforeparse。primary与secondary必须独立，不能把清理失败当原业务/工具失败。
- **直接执行场景**：execute309对stdout_fd的fsync抛OSError(EIO)，进入finally311；若该close抛OSError(ENOSPC/EBADF)，对外主异常变为close错误，原EIO至多留在隐式__context__，未作为primary保留；312的stderr close不再执行。同样，run359–361已重抛原validate/IO异常，finally363的seal_record(commands.json)或364的fact再失败，会以二次异常替换主异常并中断后续source-after/terminal记录。
- **影响**：失败门虽不会因此变绿色，但首errno/阶段与FD收敛可能不准确，原始失败和二次证据输出失败无法按承诺区分；新文档对首错保留的断言并不成立。隐式traceback上下文不等于显式保持原primary并附secondary，尤其无法保证剩余FD都尝试关闭。
- **建议修复与验证点**：controller另签仅harness错误收敛窄fix，保持原primary在主位，对所有已拥有FD分别尝试关闭，逐项附记secondary；终态/日志/source-after写入失败不得覆盖原异常，未完成字段明确unknown，不补造成功或自动重启。可在另获准的惰性验证中注入原fsync/语义错误+close/日志/terminal双错，核原对象/errno主位、所有FD均尝试关闭、secondary可见；不运行业务/资格路径。本报告不替实施者设计新公共API，也未执行该反例。
- **严重程度**：中，status=accepted-candidate。根因由实际finally源码直接确定；未声称本次真实四工具运行发生过该故障，也不推翻其真实通过数据。

## 实际最终数据的只读独立核验

19个exact raw全匹配；source-before/source-after完整原bytes一致，含codec/test/harness/README四源。实际命令记录来自commands.json：strict PID42003/rc0，Ruff42006/rc0，pytest42007/rc0，coverage42011/rc0；terminal failed=false/source_before_after_equal=true。strict config恰三源、strict模式无弱化/排除；Ruff仍仅E9/F63/F7/F82，不声称全规则。

JUnit实际444 tests/0fail/0error/0skip，SHA `e2637876afb684a119db8966be7638007d1f560f5351083d425183c8e02172e6`。完整单文件coverage key仍正式codec路径，line551/551、branch40/40、excluded0、missing0。它们是新冻结首次final真实数据，不是旧421迁移；这里未重跑任何测试或静态工具。测试仍通过PYTHONPATH直接消费正式internal模块，关闭ancestor conftest/plugins，是纯组件而非Service集成。

完整harness已走读：限定working/final、final仅validation-1，Popen前独占raw FDs/64，真实PID/wait；正常路径file/parent同步并关闭后才解析stdout/JUnit/coverage；生成XML/coverage原件不冒称出生已封印，最终同步/稳定快照进入sealed文书；strict/Ruff真实包含harness，finalize核terminal/source-before-after/current source、四命令rc0、正式coverage文件key后才形成新文书DAG。M3只影响异常收敛；不能因正常路径数据全真而豁免此实际新代码缺口。

codec其余AST/bytes diff未扩大到原wire、五entry、F271796/12fields/91B、B1、closed ERROR、canonical/ref资源合同；README与旧已审纯scope一条逐字相同。working历史保留，没有用新结果回填旧工作稿或当前final热改。

## 门状态与残项

原M1/M2 closed不等于本轮完整source gate清零：当前仅新harness首错M3 open，待root裁决并在新freeze复审。可以保留新codec/test的已验证事实，但不能自行接受整个slice、aggregate或授S0b；后续修复/验证范围由controller单独决定，旧工件不可修改。

G1原可信Host/A2/B2同会话交付、G2实际原origin/完整HOST_INSTALL与历史closure ABI、G3正式部署profile/UID/OID/root仍硬前置；S0b FS算法、S1/S2、真实存储/loader/socket/PG/Host/VM/Clock/peer/source资格均未由此实施或接受。UNKNOWN仍不变，声明覆盖不自认证来源。原peerSTOP/R8/C3/用户顺序及O20四写/Q32/完整目标保持独立，不拼接cohort。

本轮非controller、不启动Gateflow/委派/实施/commit。只读必要源/文书/元数据/原始快照和AST；未重跑444、其他工具、Host/PG/VM/Clock/peer/source资格或网络，不改任何旧source/report/metadata。唯一新建本指定复审报告，实际创建事实附后，返回SHA后停止。

## 本报告正文前实际创建事实

不自引自身最终SHA或预报最后file/parent屏障；外部工具核实际摘要与双独立读回。

```json
[
  {
    "operation": "exclusive_new_review",
    "pid": 42496,
    "time_ns": 1795348270044918000,
    "before": {
      "dev": 16777232,
      "ino": 106163009,
      "uid": 501,
      "gid": 20,
      "mode": 33152,
      "nlink": 1,
      "size": 0,
      "mtime_ns": 1795348270044832949,
      "ctime_ns": 1795348270044893324,
      "flags": 0
    }
  },
  {
    "operation": "flags_prepare",
    "phase": "intent",
    "requested": 64,
    "time_ns": 1795348270044919000
  },
  {
    "operation": "flags_prepare",
    "phase": "returned_success",
    "actual_calls": 1,
    "native_return": 0,
    "errno_observed": 0,
    "time_ns": 1795348270044993000,
    "after_before_body": {
      "dev": 16777232,
      "ino": 106163009,
      "uid": 501,
      "gid": 20,
      "mode": 33152,
      "nlink": 1,
      "size": 0,
      "mtime_ns": 1795348270044832949,
      "ctime_ns": 1795348270044984116,
      "flags": 64
    }
  }
]
```
