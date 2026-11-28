# O20 独立 F 精确合同 R2 窄修复独立复审

审查时间：2026-11-22T10:57:35.059872+00:00。

**结论：pass；本轮 M1/M2 及直接邻接 plan scope open H/M/L = 0/0/0。** 两项finding在新R2计划层closed。S0a/S0b已具有限codec及自有temp文件算法的code-generation-ready合同，可建议controller采纳该窄计划/checkpoint后另签实施GO；当前没有实施许可。G1/G2/G3仍阻断完整认证F生产/历史来源端点，不是完整F实现或业务验收。

## 精确输入与旧报告映射

Q=`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t`；P=Q/qa/o20-independent-f-contract-refinement-plan-r1。

|实际输入|SHA256|字节|
|---|---|---:|
|P/plan-r2.md|8e6479251c6fb3d94f9a4c760203d612e85359dd81054c6af2b515ee1e92f149|35943|
|P/actual-inputs-r2.json|349bcd8e030757cdfeed30f601681bf4f985a73770807be8f98611a0fd251053|20870|
|P/fix-r2.md|54f3e545739e7e1b86563c0ba797e1990bd7abc871e3685e63743ca2a6863d19|2936|
|controller-O20-F-contract-M1-M2-fix-decisions-go.json|424befb4ffd172fd8e468166241e1443f196a19d9a9a23d1497d1f22db324e8c|3345|
|旧qa/o20-independent-f-contract-refinement-plan-review-r1.md|7eee3aaaa57303c80b83e6efce4d815502ea7886cb91efa8ccd06c1019b73b0d|原件保留|
|原P/plan.md|5024c56f4674369cf9dfd8315161f4e5458ce51ff87b9da2ea62835ce6e34441|原件保留|
|原P/actual-inputs.json|f57efebe1230b8a5699efdbbc8322c56f4e171db2bddacf8e8918b31cd272aa2|原件保留|

旧report已冻结，不能回写其fail/0/2/0；本报告是后继状态映射：原M1/M2成立→root424bef接受并给定窄决策→R2按决策修订→本轮计划层closed。没有追认旧计划已经ready，没有把本轮0倒写进原件。

## M1：只读观察与本次put耐久结果分离，closed

R2:39–44给出不同返回类型。`_store_candidate_once_v1`仅在本次所有file/parent屏障、temp处理、close与独立readback实际返回后可构造OpaqueStoredCandidateV1的CREATED/EQUAL_CANDIDATE_DURABLE。`_read_candidate_v1`返回不同OpaqueObservedCandidateV1：bytes_observation恒COMPLETE_BYTES_OBSERVED、historical_completion恒UNKNOWN；无DURABLE disposition或历史barrier/seal。

CandidateFileReadFactsV1精确列ORIGIN→各ITEM→PROOF，ITEM有ItemRef，其余None；每份StableReadFacts含两次真正独立open的named-before/fd-before/fd-after/named-after九事实、长度/SHA，精确int并拒dup/seek冒充。完整可见包因此只承载本次读取事实；不以type名或hash提升历史完成。

R2:128–144的6.1把旧反例逐窗闭合：link后nlink2拒；temp unlink后至第二parent fsync未返回时，即便nlink1/全bytes可读也仅观察+UNKNOWN；parent fsync错误、close/readback失败/未知均无put耐久返回；ACK失联client仍UNKNOWN，不由新只读恢复过去ACK；新明确同源授权put只可确认本次全部barriers。只读不fsync/repair/reput、不接受caller marker/PG/缓存升级、不新增completion seal。

缺proof/origin为MISSING，部分包为新增INCOMPLETE11，权限/FD/名字/内容不稳为SOURCE_INTEGRITY，坏origin schema为ORIGIN_INVALID；named观察未知不猜absent。read没有新F参数，不虚构readonly与新F冲突。0x82 wire语义明确仅完整bytes观察/历史UNKNOWN，保原payload上限；reason11仍装固定8B错误，不改原F或放行PG/provider。

158的未来验证矩阵已包含各窗口及readonly无DURABLE/无修复断言。这里只核合同，不执行测试或证明实际实现满足这些条件。

## M2：精确ItemRef与多件声明覆盖闭合，closed

R2:80–103收敛JSON格式：ItemRef恰{role,index}，拒裸int/字符串/path/多键、bool/float/负/越界；每ref唯一命中items同(role,index)。五singleton role各index0；definition第1/2/3条wrapper分别DEFINER_WRAPPER/1/2/3；host_install_items和history_items各为非空有序精确ref数组，分别固定role且连续0..n−1，与相应声明role集合完全相等。旧singular字段不作兼容别名。

items总≤256，index0..255再按role更窄限制，单件≤16MiB/总≤64MiB，ASCII role再index canonical排序，所有声明item恰被各位置ref覆盖一次。悬空/错role/重复/漏件/多件/乱序/非canonical有明确拒绝合同；原M2中“指首片或数组”等实施者必须发明的wire选择已消除。

103明确“全覆盖”仅指declared items；HOST_INSTALL实际必需清单、真实历史closure语义仍由G2原owner提供。声明一片并完整引用并不证明真实只需一片；AUTHENTICATED_DELIVERY的原来源也未由shape/hash自认证。S0a opaque材料只能形状/引用/hash自洽，不构造合格来源正例。158的single/multiple、三wrapper和各引用反例已随合同更新，未实际运行。

## 有限slice readiness与永久硬前置

|范围|本次结论|仍必需的门|
|---|---|---|
|S0a私有数据类、30B framing及origin shape codec|**有限组件合同ready**，引用类型、cap、错误和canonical约束足以交受控代码生成|controller接受R2/checkpoint＋另签implementation GO；仅纯数据/自有stream，无socket/角色/B1连接或来源success|
|S0b私有候选store/read算法|**有限组件合同ready**，put/read类型已分，UNKNOWN/partial/冲突/origin-first/F-last及barriers边界明确|依S0a，另GO后仅自有temp；无真实root opener/CLI/认证guard/服务，不改NativeHistoryRecordStore|
|S1完整F decoder及原origin离线认证|**仍BLOCKED G1/G2**|原Host/A2/relay真实同会话交付exact ABI、完整canonical-F decoder/原件与历史closure/export格式清单；无stub/callback/verified DTO替代|
|S2实际F owner/服务/B1接线|**仍BLOCKED G1/G2/G3**|正式profile、管理员只读caller/action/job映射、实际UID/GID/OID/DB/root/socket和原来源/部署接受，全部独立门|

邻接diff没有修改原K/job授权父键、F271796/12字段/91B/domain、B1五参十二列RRRO/原scope及source_admission、Service→Host层次或原peerSTOP。30B/88B及PUT/LOAD caps保留；唯一wire邻接变化是LOAD不宣称历史耐久及reason11。origin-first/F-last、同F不同origin冲突、无reset/overwrite、仅成功移除本次temp、owner/root为TCB仍在。新的数据/FS算法接受不能当普通UID身份的来源认证，不能成为四写/expected_host/Q32整链资格。

## 实际文书读取、历史23pins与整数精度

actual-inputs-r2明确把23来源记录放carried_forward_source_pins，observation_epoch为R1 only/not freshly resampled；该items列表与原actual-inputs.json.inputs深度完全相等，source_record SHA及count23准确。它们是原R1历史观察，不能作为当前runtime准入或本轮fresh采样。本轮没有为补fresh重读全部产品源码。

本轮实际读取6份控制/文书，加新plan/fix共8个记录，用Python严格JSON解析（拒重复键/float/NaN）、双独立NOFOLLOW FD验证named-before/fstat-before/fstat-after/named-after、完整stat9/flags/bytes/SHA，全数一致。物理字段精确int拒bool；这8份记录的16个纳秒大整数均>2^53且与实际FD事实精确一致，没有JS Number比较。原23记录的精度按原bytes无损携带，历史创建事实不伪称在本轮重新观察；三新文书creation仅是已发生步骤记录，不能凭它们推定未来执行资格。

## 执行边界

本次非controller，不启动Gateflow、不委派/实现/commit。只读必要文书/差异/JSON，不执行pytest、SQL/PG、pip、Host/Dayu、VM/SSH、Clock、reader/peer/native/proc或任何原拒绝资格重试/替代，不新建真实角色/socket/root/service。原R8/C3及用户顺序、5/90/395、4cff M1/M2、四写/第二时钟/Q32父链和outcome全单前置均保留。

本0/0/0只关闭这两个计划finding并支持有限S0a/S0b实施交接，不表示完整F实现、认证loader或整体目标完成。唯一新增指定报告，旧原件不可回写。报告实际新文件创建事实附后；完成并返回SHA后停止。

## 本报告正文前已返回创建事实

不自引最终hash或预报最后file/parent屏障；外部工具随后返回实际摘要与双读结果。

```json
[
  {
    "operation": "new_exclusive_report",
    "pid": 37249,
    "time_ns": 1795345055060338000,
    "before": {
      "dev": 16777232,
      "ino": 106136589,
      "uid": 501,
      "gid": 20,
      "mode": 33152,
      "nlink": 1,
      "size": 0,
      "mtime_ns": 1795345055060287256,
      "ctime_ns": 1795345055060319339,
      "flags": 0
    }
  },
  {
    "operation": "flags_prepare",
    "phase": "intent",
    "requested": 64,
    "time_ns": 1795345055060339000
  },
  {
    "operation": "flags_prepare",
    "phase": "returned_success",
    "actual_calls": 1,
    "native_return": 0,
    "errno_observed": 0,
    "time_ns": 1795345055060511000,
    "after_before_body": {
      "dev": 16777232,
      "ino": 106136589,
      "uid": 501,
      "gid": 20,
      "mode": 33152,
      "nlink": 1,
      "size": 0,
      "mtime_ns": 1795345055060287256,
      "ctime_ns": 1795345055060503215,
      "flags": 64
    }
  }
]
```
