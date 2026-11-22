# O20 独立 F S0a 提交后 whole-unit aggregate review r1

**结论：open H/M/L = 0/0/0，完整已提交S0a source unit aggregate通过。** 本结论来自本次对全部24文件、当前源码和证据链的重新审查，不以旧review代替aggregate。建议controller接受该sourceunit的aggregate结果；不自行授下一slice、PR、S0b或runtime。S0b未实现，G1/G2/G3及完整F、O20四写、Q32、full goal均未接受。

## 1. Git、authority与完整提交范围

Wfix=`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122`，D=`Wfix/docs/reviews/o20-independent-f-20261122`。

- aggregate base：`3456a5b55134a95eb8169c41787e6009d8c574be`。
- committed head：`94d788317258f8db12b9d5085c8bfdbd61cbba00`。
- tree：`e2bdd1f92fcf4a7824bebd675721d082972f4cd7`。
- branch：`codex/o16-o20-independent-f-s0a-fix-20261122`。
- 审前Git status为空；base确为head祖先；完整diff为24文件、8062新增行，仅README已有文件增加一行，其他均新增。全部24个HEAD blob逐件与实际disk bytes相同。本新aggregate报告是后续新文书，不伪称已经包含在该head中。

本次24文件全清单如下：

- `dayu/services/internal/o20_f_ipc_codec.py`
- `docs/reviews/o20-independent-f-20261122/controller-O20-F-S0a-whole-slice-accepted.json`
- `docs/reviews/o20-independent-f-20261122/r2-s0a-code-rereview-r2.md`
- `docs/reviews/o20-independent-f-20261122/r2-s0a-final-inputs.json`
- `docs/reviews/o20-independent-f-20261122/r2-s0a-fix.md`
- `docs/reviews/o20-independent-f-20261122/r2-s0a-implementation.md`
- `docs/reviews/o20-independent-f-20261122/r2-s0a-source-creation.json`
- `docs/reviews/o20-independent-f-20261122/r2-s0a-validation.json`
- `docs/reviews/o20-independent-f-20261122/r3-harness-code-rereview-r3.md`
- `docs/reviews/o20-independent-f-20261122/r3-harness-final-inputs.json`
- `docs/reviews/o20-independent-f-20261122/r3-harness-fix.md`
- `docs/reviews/o20-independent-f-20261122/r3-harness-implementation.md`
- `docs/reviews/o20-independent-f-20261122/r3-harness-sourcecreation.json`
- `docs/reviews/o20-independent-f-20261122/r3-harness-validation.json`
- `docs/reviews/o20-independent-f-20261122/r4-harness-code-rereview-r4.md`
- `docs/reviews/o20-independent-f-20261122/r4-harness-final-inputs.json`
- `docs/reviews/o20-independent-f-20261122/r4-harness-fix.md`
- `docs/reviews/o20-independent-f-20261122/r4-harness-implementation.md`
- `docs/reviews/o20-independent-f-20261122/r4-harness-sourcecreation.json`
- `docs/reviews/o20-independent-f-20261122/r4-harness-validation.json`
- `tests/README.md`
- `tests/services/test_o20_f_ipc_codec.py`
- `workspace/tmp/o20-f-s0a-harness-context-fix-r4-20261122/test_validation_harness_r4.py`
- `workspace/tmp/o20-f-s0a-harness-context-fix-r4-20261122/validation_harness_r4.py`

Ownership：纯实现属于Service internal候选数据组件；codec test与README仅描述隔离纯组件；当前工具是强制入Git的R4 harness/test。其余为三代固定审查/创建/验证记录和controller接受副本，不是业务接线。未改package __init__或新增public便利导出、SourceAuth/IO/FS/RPC/Host/DB调用点。

根controller接受原件 `Q/controller-O20-F-S0a-whole-slice-accepted.json` SHA `a22e43407214d4d340ee34f75e752fb10aab8688f6edccf7e9051bc066b1b85d`，Q=`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t`。Git中的同名文书副本与原件body逐字相同，但inode/mode来源不同，副本不是新的physical authority。Git100644只记录blob执行位，不能当作实际source0444不符；当前source/harness原本即本工作树冻结authority，当前full9/flags未因commit而重绑或改写。

accepted R2 plan：`8e6479251c6fb3d94f9a4c760203d612e85359dd81054c6af2b515ee1e92f149`，已由base所含controller-O20-independent-F-S0-plan-accepted.json接受为有限S0a/S0b合同，非完整F准入。Root69e补充 `69e77e6324771d7d98b4e5088d2b8d6cb0654866fef051f0860ebabe8dafa013`明确新增internal origin_manifest_bytes及exact声明读事实coherence；命名澄清 `710c35a5248d13bebe6cb2c74d1e382e9b2424d7b567d2f9ed3b2c2d422250e6`允许private module五个codec entry普通名字；当前context修复GO `b0a71dc7bbafbaa006f42e58c6dc66beaad9cb886d3e3bbddf33288e9cc7c270`限定R4。均按实际原件消费，没有从旧draft自行发明合同。

## 2. 当前源及物理/证据身份

| 当前source或索引 | SHA-256 |
| --- | --- |
| codec | b0182aea3c20e6e72496fc76b987be013cb615d9335c6521d72559b996efa892 |
| codec test | ed42155a914c5ec9c966b87826d55ab75260ea816a7973a42bc46a9a428231c0 |
| tests/README.md | e2c38d72918a18d79dd8cf9c585e54a9d99a5f7d19557d0a8842c3562db5aee3 |
| R4 validation_harness_r4.py | dc0ed09721ad5dc53e2564df401e74985d9657278f02480741f17b1c676b7947 |
| R4 test_validation_harness_r4.py | c8c67df3c2a7f0d4745c2851404ef4377a35c1550b202f4af7fa28f2cb13d1fa |
| r2-s0a-final-inputs.json | 701fe23ddf8fbcf1789dd63dd7be4cd163e3114e78325764d95c784f07c063d9 |
| r2-s0a-validation.json | 2d245b14c89550e93925726dd01f4cbb2337e2f4fdbe22514ae95d900fc4e5d1 |
| r3-harness-final-inputs.json | 5972e0a63f86f9c6f143bca3afa94d67af6142c09b6b04f3e2f7f8d5e7c65eb4 |
| r4-harness-final-inputs.json | 8fccfad9628e301aa1b4961e75eedf70d6511e6abccff8ff42456270ffb20af2 |
| r4-harness-validation.json | f9083f509386c9e9a6bca0477b5555b9df4ec4f149917ab9e359c01917b1b617 |
| 当前R4独审报告 | 82f504755eda0bfebff06f515a6d447589a7f2804430a5f01e5461e466abf21e |

实际NOFOLLOW读取接受回执current_guard七项，读前后FD/named/full9/flags/SHA均匹配，未发现需STOP的source metadata漂移。三代final-inputs所有34个去重file records的当前full9/flags/bytes/SHA匹配。三代各19raw、合计57件，逐件实际NOFOLLOW FD读取、前后及named身份一致；完整base64解码bytes/长度/SHA与原件一致，没有以索引自报代替raw核验。物理纳秒全由Python int解析比较，未经JS Number。R4保护四件等原R2source_map，R3两源等原freeze；无refreeze/rebind。

文书/摘要有向链按角色闭合：各代source/creation及raw在先，validation封完整原文，implementation/fix引用其已存在SHA，final-inputs引用前驱，独审再引用final-inputs，最终controller接受引用已存在独审。没有向未来commit/head/后续接受预填SHA，没有自摘要或循环摘要。旧Git副本和当前original pin的物理角色没有混同。

## 3. 本次完整codec/测试审查

完整走读codec1–822、codec test1–457和当前R4工具/测试，以及必要合同、raw与创建索引，沿真实entry到所有解析/返回路径检查。

- **分帧与父键**：30B header、8B magic/version/closed kind、非零request UUID、u32be长度、exact单frame无尾字节；88B parent为tenant/job/invocation UUID各16B、version u64be但≤signed i64 max、intent原32B。PUT F 1..271796，LOAD只有parent，无caller路径/origin选择；response核原requestID及每段精确长度。PUT/LOAD两类response cap分别271953/337492；ERROR固定8B闭合reason/phase/named与signed32 errno，0编码为unknown。bool不冒int，未知枚举/方向/截尾/二frame均有实际拒绝分支。
- **manifest全部声明覆盖**：canonical ASCII紧凑sorted JSON、无LF/BOM、重复/未知键/float/NaN拒绝；非零标准UUID、lowerhex32B、256items/16MiB单项/64MiB合计/65536B manifest有界。单件role/index固定，三wrapper固定1/2/3，plural HOST_INSTALL/HISTORY_CLOSURE非空连续索引；items有序唯一，引用集合与全部声明逐一exact覆盖。bootstrap声明digest一致；三definition保原ordinal递增和原operation集合，不强改原允许transform顺序。
- **M1同包完整coherence**：OpaqueObservedCandidateV1:304–354消费新增必需origin_manifest_bytes，实际decode后核manifestSHA、parent、F长度/hash；ITEM事实exact count/order/ref与全部declared item双open长度/hash一致；ORIGIN和PROOF端点双open绑定各自原bytes/hash/长度。不是仅frame roundtrip或只验metadata集合；12声明项正例保留，23个单因果负例覆盖漏11项/错ref/重复/次序/长度/hash/parent/F/origin/端点。没有通过删声明求绿。
- **候选边界**：StableReadFacts/Stat9只验证调用方候选值一致性，不执行或证明真实FD读；manifest元数据、B1十二列快照与SourceAuth不等价。只读类型恒COMPLETE_BYTES_OBSERVED且historical_completion=UNKNOWN，不恢复旧ACK/屏障，不提供DURABLE/repair/fsync入口。put的DURABLE枚举只是未来owner的候选字段，不提供生产授权。F仍opaque原bytes，不冒充canonical F完整decoder，不改原271796/12字段/91B binding。
- **无业务/运行接线**：库只依赖stdlib、纯dataclass/enum/bytes解析；未新增文件store、root opener、socket、RPC、SQL/B1连接或Host调用；生产源码中的该模块名/entry引用只在它自身，未跨层向Service业务或Host认证注入能力。五entry只在internal模块，未加alias wrapper/__all__/package reexport。原B1五参十二列RRRO能力没有升级为四写或完整来源。
- **验证有实质性**：测试独立手写frame/parent wire，逐截断/额外frame、所有错误码组合、canonical/duplicate/资源/单多件引用、同包coherence和>2^53精确纳秒均直接调用正式internal模块。README唯一新增行准确给PYTHONPATH直接消费、禁ancestor conftest/plugin的纯组件命令，并明确不认证来源/存储/socket/DB；这是本slice边界，不是Service集成通过或默许跳过未来整合检查。

## 4. 当前R4 harness及历史缺陷映射

M1同包coherence与M2 typed证据范围已在R2关闭。原r2源码/真实444原文保留，但r2 harness的首错/清理缺陷是历史事实；R3修了primary/两close，仍由b77a6acf报告记为M3 OPEN；R4才由82f504报告最终关闭。旧87dac/b77报告不回写，Git存历史不把它们当current tool合格。本aggregate重新沿当前R4链审查，没有只引用82f504就宣称通过。

R4 context是frozen/slots且argv tuple；execute:365保存当前name/argv/cwd，372实际Popen用同快照，374只在Popen返回后填PID，376只在wait返回后填rc。Failures.add/phase在primary后保留该context，清理不能换阶段/命令。run:446–457每条先新建未知PIDrc上下文，成功history单独追加并清空当前context；B失败不会继承A/0。terminal分别给failed_command/failure_phase/history，纯terminal错误无虚假的最后成功PID。当前有限caller的参数与actual Popen参数一致，没有以locals或未完成normal record补失败argv。

原primitive IO/独立close逻辑未被context修复削弱：两流分别sync、分别close、parent屏障与双raw事实都独立尝试，保原primary对象和secondary顺序；未知wait不变0、不重启，nonzero停止后续。raw原bytes先完整耐久并关闭后才解释正常结果；partial/fact可得不等于健康。五个新增A成功→B known/launch/wait/cleanup与全成功terminal失败case精确断言当前命令身份、unknown、历史、首错和无第三命令。当前四个已提交Python文件均typed且有中文说明；没有Any/object/cast/ignore、隐藏未纳入strict的新helper或生产测试胶水。

## 5. 真实验证分层，不重跑

| 代/目的 | 真实OS PID与rc | 实际原始结果 |
| --- | --- | --- |
| R2 codec及当时代工具 | pyright42003/0、Ruff42006/0、pytest42007/0、coverage42011/0 | strict3/0；JUnit444/0/0/0；codec551/551行、40/40分支、excluded0 |
| R3仅工具历史 | 44880/0、44882/0、44884/0、44887/0 | strict4/0；18工具tests；319/335行、61/76分支、excluded0；不因这次normal通过抹掉M3历史反例 |
| 当前R4工具 | 47088/0、47091/0、47092/0、47095/0 | strict4/0；23工具tests；355/371行95.6873%、64/78分支82.0513%、excluded0 |

三代source-before/after各自完整bytes相同；真实strict diagnostics为空，JUnit完整case数/失败/错误/跳过与各代raw一致，coverage source key各自正确。R4 strict实际分析codec/test和当前harness/test四源；Ruff只既定E9/F63/F7/F82，不声称全规则或全仓库类型通过。原444只绑定不变codec/test；R3/R4工具修复未重跑444，也不把旧444说成当前工具测试。工具自产XML/coverage从出生未封印的边界有显式记录，完整bytes随后稳定读入sealed validation；没有补造其出生metadata。

reviewer本轮没有运行任一23/444/3491、pyright/Ruff/coverage CLI或业务命令，只解码既有原文并静态分析。工作代失败/中断不补成当前final通过，首次final已terminal的历史与本aggregate时间分开。

## 6. 残项owner与后续建议

本24文件sourceunit无开放H/M/L或需要新合同才能判断的待问项；source gate/aggregate通过不构成完整F或业务链接受。

- S0b有限FS组件尚未实现，需controller另授slice并按已有合同实现/独审，不能调用现codec冒充store或耐久证明。
- G1原Host/A2/B2可信同会话交付exact ABI/evidence仍由原Host/relay owner提供；原peer自动拒绝STOP不解除、不重试或替代。
- G2原origin/HOST_INSTALL required全集、floor/完整历史closure及export/offline verifier ABI仍由原Host历史/部署owner冻结；declared-set全覆盖不证明真实required齐全。
- G3正式部署profile/UID/GID/OID/DB/root/socket身份与接受仍属部署/B1/F owner；本slice不创建这些端点或权限。
- 全F decoder/来源认证、O20 ARC+Q29/Q30ordinal2+immutable binding同事务四写、O01/Q32导入前父链和full same-cohort/fullgoal均未接受。不拼R26/F0/R8或不同cohort结果；原O44→Q15、395、writers、独立immutable F等前置不改。

没有改产品source5/90/产品16/原F canonical或旧报告metadata，未执行Host/PG/VM/Clock/peer/native/网络/源码资格。只建议controller接收此sourceunit aggregate，后续所有slice/运行/PR门由其独立裁决；本报告完成后停止。

## 本报告写前已返回的新FD事实

```json
{
  "created_utc": "2026-11-22T12:54:39.051653+00:00",
  "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122/docs/reviews/o20-independent-f-20261122/s0a-aggregate-review-r1.md",
  "pid": 49211,
  "scope": "new OEXCL NOFOLLOW continuous heldFD actual beforebody",
  "initial_flags": 0,
  "native_calls": 1,
  "native_return": 0,
  "before_body_flags": 64,
  "empty_fullstat9": [
    16777232,
    106226270,
    501,
    20,
    33152,
    1,
    0,
    1795352079051578954,
    1795352079051636912
  ],
  "future_self_hash_or_final_barriers_claimed": false
}
```
