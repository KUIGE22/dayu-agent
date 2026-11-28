# O20 独立 F 精确合同提案独立审查 R1

审查时间：2026-11-22T10:48:34.243470+00:00。

**结论：fail；本次精确合同 proposal open H/M/L = 0/2/0。** D1–D4动机/架构方向仍成立，G1/G2/G3硬前置也被正确保留；但本页所称S0a/S0b直接实施合同还有两个具体矛盾/缺项，不能整单作为code-generation-ready checkpoint。没有把已明确BLOCKED的真实来源/部署缺口重复计入findings。implementation GO仍NO。

## 固定输入与无损身份核对

Q=`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t`；P=Q/qa/o20-independent-f-contract-refinement-plan-r1。

|输入|实际SHA256|
|---|---|
|P/plan.md（26986B）|5024c56f4674369cf9dfd8315161f4e5458ce51ff87b9da2ea62835ce6e34441|
|P/actual-inputs.json（16393B）|f57efebe1230b8a5699efdbbc8322c56f4e171db2bddacf8e8918b31cd272aa2|
|controller-O20-F-architecture-direction-and-contract-planning-go.json|04857df839cd2f77d75a0e91214f790f3d734a0cdfb93ec78611da15e305c2a7|
|前architecture-only review|b013e701935c89d0f474af3d9856d5647db37cdfe680199e7c4a5372244fc7da|
|原canonical F R1合同|553026f30720ab81c450b84a60eb52b380f1c7891e9e95a3f8fa2055f6d86b62|
|原B1 SQL|1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8|
|runtime_broker_handlers.py|fd602c3113c53d3bee326647c9e8d5978cd52a926f5cc90567de4974f78514d7|
|NativeHistoryRecordStore|dc8c99764d3d26af93a6939bfb3f7f1a814656affe4d36338620a77e1cbd30a1|

B1树为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-B1-Isolated-Install-Recovery-ACL-worktree-20261122`，本轮输入记录HEAD dbfb970689f704d570fd18635105e7b8b842f6cb/tree7d0b5a58ef535f953f9427283fad0da1757c9ea5。仅使用固定原件与必要源码，不宽扫历史树。

用Python无损JSON整数读原文，23输入均以独立本地NOFOLLOW FD核named-before/fstat-before/fstat-after/named-after完整stat9、flags、bytes、SHA，全部逐项匹配；stat9字段类型精确int，纳秒值未按浮点或JavaScript数值比较。plan_actual当前stat9/flags/SHA也全匹配。历史creation before/after是既有记录，不能凭当前实物重演或推定其全部过去系统调用；本轮metadata匹配不构成runtime准入、来源认证或peer资格。

## M1-未修复-[中]-只读候选读取被迫返回DURABLE，无法表示UNKNOWN

- **位置**：plan39、41；104、106；S0b113。前architecture review b013:59明确只读可见不追认原屏障。
- **类型/路径**：`_read_candidate_v1(root_fd,parent) -> OpaqueStoredCandidateV1`；后者disposition仅`CREATED_CANDIDATE_DURABLE`或`EQUAL_CANDIDATE_DURABLE`。读取明说不sync/修复，不重新执行put。
- **直接场景**：origin/items已完成，proof.f已由无覆盖link建立；本次temp名成功移除后、第二次父fsync返回前崩溃/失联。此时最终F、origin和items可以nlink1、完整字节/权限/摘要均可读，但移除temp的命名屏障或后续关闭/读回未全部返回。按104/106必须保持UNKNOWN，不能只据可见文件追认完整成功；只读函数却没有任何非DURABLE返回状态。反例不依赖恶意owner/root，也不要求模拟机器掉电。
- **为什么material**：虽只是候选存储slice，typed结果仍向后继暴露未证的耐久事实，和已接受UNKNOWN/read-only边界冲突。实施者只能额外设计状态/抛错策略或从读取伪造DURABLE；“不是HistoricalHostEvidence”的声明不修复该事实失配。
- **必要收敛**：由controller/合同owner明确只读观察返回与本次put已返回barriers结果的精确类型/状态语义。完整可见只能表达已实际读取的事实，缺原完成证明仍UNKNOWN/观测；不得把fsync补进loader、自动重PUT、读取后升级PG四写或从PG补F。若任何历史success还需要独立完成证据，其来源/消费必须随G1/G2明确，不能要求实施者自行造seal。
- **验证点**：link后、temp unlink后、第二parent fsync前/失败、close/readback/ACK未知各窗口；同一只读输入不能因完整bytes而返回DURABLE。新的显式put确认仅在新原来源/授权及本次全部barriers完成后成立，不追认旧ACK。
- **严重程度**：中；修复风险低至中，限typed结果/错误语义收敛，不改原F或首件槽。status=accepted-candidate。

## M2-未修复-[中]-origin item引用没有精确wire类型，多件引用关系不确定

- **位置**：plan77、81、83、91、93、96及S0a112。
- **当前合同**：registration列出install_item/admission_item/grant_item/bootstrap_item/host_install_item/delivery_item/history_item七个定位字段（正文称“后六”）；definition还有wrapper_item。只说“定位items”，没有给各字段的精确JSON类型/引用形状。HOST_INSTALL与HISTORY_CLOSURE可多件/分片，registration却各一个单数字段，未说明是index、对象、数组、首片，或如何绑定全体。
- **直接失败场景**：同样两片HISTORY_CLOSURE，encoder用history_item=0，另一个decoder期待{role,index}或索引数组；双方都能遵循当前自然语言和canonical JSON，但序列化/解码不兼容，也无法统一判断悬空引用、漏第二片或额外item。HOST_INSTALL多件与definition.wrapper_item同样迫使实现者发明私有wire。
- **影响**：S0a的`_decode_origin_manifest_v1`被称为shape/hash引用可直接实施，但这些是它必须判断的材料合同；把G1/G2 item原bytes语义保持opaque不能消除manifest本身类型歧义。S0b以该manifest绑定首件，一旦独立实现不同编码，会把同来源误判冲突或把缺失集合视为complete。
- **必要收敛**：controller/原origin owner补精确定位字段类型、允许键/数值域、各role/index对应及多件完整关联/覆盖/悬空/重复拒绝规则。可以只冻结候选shape，不必提前认证G1/G2语义；也可以明确将origin codec从当前ready slice移出。具体编码不由reviewer新造。G2实际required HOST_INSTALL/closure清单仍须原owner，不能凭此shape修订称其已齐。
- **验证点**：单件及多件HOST_INSTALL/HISTORY_CLOSURE、三wrapper引用、错role/index、悬空/重复/漏片/多片、顺序/canonical bytes不一致；synthetic结果只CANDIDATE。
- **严重程度**：中；修复风险低至中，仅精确私有schema与slice边界。status=accepted-candidate。

## 已核对且保持成立的部分

**动机/职责/普通UID与TCB。** 独立PG外首件F及原origin可防止只改PG两份数据自洽，owner/root明确TCB、不宣称硬件WORM。caller实际UID/action+管理员profile全五字段job allowlist先于读取，避免共用B1 reader使同tenant客户端扩大权限；UID、DTO、origin字节hash或本机类型均不自认证原Host。实际UID/OID/root/socket尚无部署观察，不能借提案创建角色/目录/服务或替代peer/SEQPACKET资格。

**原F与业务身份。** K仍tenant/invocation/version/intent，job是授权父键不另开首件槽，intent真实32B而非hex ASCII。原canonical F/271796 cap/12字段/91B binding及原domain均保持，新增origin是独立元数据，不是重写F0编码。原runtime capture8279–8342确为scope、短definition和A0/authority等detached事实；私有scope/capture及receipt decoder不是AuthenticatedFirstF或完整可离线历史closure。G1/G2欠件准确保留。

**B1真实能力。** SQL357–429为五参/12列snapshot，实际REPEATABLE READ READ ONLY、原session/current-user及role/tenant/temp/membership/DB/OID守卫，route/ARC/account/reservation只读完整性核验；不返回origin全部材料或PG四写许可。plan49–55保持这些边界，Q29状态/rowversion只是观察，ended admission不要求复活。formal profile不能从ISOLATED_B1_FIXTURE_ONLY升级；无reconcile/DML/锁定消费或更换reader冒充授权。当前snapshot授权不保证实时撤销线性化。

**分帧与资源。** 30B header、88B parent经静态算术一致；PUT请求最大271888、PUT响应271953、LOAD响应337492计算正确。版本/kind/UUID/分段长度、单连接单request、half-close+EOF/额外字节拒绝、deadline本地monotonic30秒/并发1和origin64KiB/256items/16MiB单件/64MiB总量给出有限边界。它是内存/自有stream组件协议，未接受真实transport部署或Clock资格。G2超预算拒绝/另审profile、不截closure，未把新预算冒充原Host全历史上限。

**首件与失败。** origin-first/F-last、同K同F异origin冲突、不覆盖/换admission另寻址、item+origin+proof无覆盖link、仅本次成功路径移除temp/父fsync、nlink2/partial保守UNKNOWN、no repair/unlink loader均合理。NativeHistoryRecordStore只可借有限算法原则，不能把其相等put中的父fsync移到本提案只读loader，或复用既有read返回为DURABLE。首错/secondary和原raw需要保留，不从wire错误字段逆造瞬时原错误。origin/body hash不自证明来源。

## 哪些真正可以交代码生成

|组件|当前静态合同状态|实施/接受门|
|---|---|---|
|BusinessParent/请求数据与30B frame的局部解析/编码算法|字段、wire和cap已足够明确，可作为进一步划定的纯组件内容；无来源资格|仍需controller实际采纳精确合同/checkpoint及独立implementation GO，当前未授权|
|S0a整体（含origin decoder）|**未ready：M2**；不能把IPC部分完整扩大到整份元数据codec|先定item引用schema或明确缩小slice，再独审|
|S0b store/read整体|**未ready：M1，并依赖M2的manifest**|先定只读typed观察语义和origin边界，再允许仅自有temp的有限算法实现|
|S1 canonical-F decoder/完整origin离线核验|**G1/G2硬阻塞**，当前无已接受整包decoder与完整原材料获取ABI|来源owner交实际source-backed exact ABI/closure材料及原件后重审，禁止stub/verified callback|
|S2实际F owner/B1接线/服务|**G1/G2/G3硬阻塞**|完整来源、正式安装profile及真实部署权限/UID/OID/DB/root接受后独立门；当前不安装或运行|

四文件候选列表和synthetic反例范围不是已签实施许可。S0接受也只能证明数据/FS算法，不是正式F、独立expected_host、O20同事务四写或Q32父链接受。原G1/G2/G3本身未当本轮新增finding。

## blocking questions（应由原owner/controller回答，reviewer不代设计）

1. 只读_read_candidate的确切返回和UNKNOWN判定是什么？哪些本次返回事实仅put可产生？不能从当前可见文件追认原parent barrier。
2. origin的七个定位字段和wrapper_item具体JSON类型及多件全覆盖规则是什么？S0a是否包含该codec，还是只先取framing部分？
3. G1：原合格Host/A2同会话到relay的exact获取/验证ABI、F与K及原request/健康退出绑定原件何在？在原peer STOP下不能另造资格。
4. G2：HOST_INSTALL、原定义三wrapper、floor/head/完整LIVE-SEALED closure、原bootstrap/grant及部署控制记录的固定全部清单和无损export ABI何在？当前短ref/活owner退出后数据不能补造。
5. G3：正式权限profile与实际root/socket/UID/GID/OID/DB/reader身份由谁接受？B1 synthetic组件接受不得授权真实profile。

本轮只读，不执行测试/SQL/PG、pip、Dayu、VM/SSH、Clock、reader/peer/native/proc或任何原拒绝资格重试/替代；不读凭据/.env，不实施/commit。原R8/C3/用户顺序、5/90/395、4cff全consumer M1/M2、四写/第二时钟/Q32父链与outcome全单前置均保留，不拼不同cohort。唯一新写指定review报告；其新文件实际创建事实附后，和任何存储服务/运行资格无关。

## 报告正文前实际创建事实

以下只记已返回的新OEXCL FD创建/flags事实，不写自身最终hash或预报最终file/parent屏障；外部工具随后核最终摘要与双读。

```json
[
  {
    "operation": "exclusive_new_report",
    "time_ns": 1795344514243958000,
    "pid": 36353,
    "stat": {
      "dev": 16777232,
      "ino": 106135102,
      "uid": 501,
      "gid": 20,
      "mode": 33152,
      "nlink": 1,
      "size": 0,
      "mtime_ns": 1795344514243888307,
      "ctime_ns": 1795344514243935724,
      "flags": 0
    }
  },
  {
    "operation": "flags_prepare",
    "phase": "intent",
    "requested": 64,
    "time_ns": 1795344514243959000
  },
  {
    "operation": "flags_prepare",
    "phase": "returned_success",
    "actual_calls": 1,
    "native_return": 0,
    "errno_observed": 0,
    "time_ns": 1795344514244025000,
    "after_before_body": {
      "dev": 16777232,
      "ino": 106135102,
      "uid": 501,
      "gid": 20,
      "mode": 33152,
      "nlink": 1,
      "size": 0,
      "mtime_ns": 1795344514243888307,
      "ctime_ns": 1795344514244016516,
      "flags": 64
    }
  }
]
```
