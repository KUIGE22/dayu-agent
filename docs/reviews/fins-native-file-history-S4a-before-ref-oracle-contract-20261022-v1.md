# S4a before-ref 位置 oracle 窄契约候选 v1

状态：PLAN CANDIDATE，尚未独立审查，不是代码实施授权。body 已接受；CAS 实施进行中，本计划不假设其写内核已存在。已停放的预算 v1 及其 I64 测试措辞错误不改动。本候选只解决预算 B1 的本地位置证据依赖，不实现 reserve、CAS、after、record 发布、FS swap 或 SDK。

## 1. 输入、事实与切片边界

CONTROL=/Users/wsk/Documents/ChatGPT/投资agent；SOURCE=/Users/wsk/workspace/dayu-agent。按 CONTROL/docs/reviews/fins-native-file-history-S4a-body-code-review-freeze-20261022-v1.json 复核原 SOURCE 17/17 pins 均一致。稳定 body journal 为 CONTROL/workspace/tmp/s4a-resume-20261022/accepted-body-subset-v1/dayu/fins/storage/native_history_journal.py，104665 bytes，SHA256 dc79384430b9c5edfeeee6cd312d9a3824937120688bbdbc8897de555f5ed88e。未读取当前 CAS 可变隔离 journal/test。

语义依据为已核 SOURCE v8/v3、domain/file_metadata.py、domain/file_history.py、storage/native_history_records.py；只用既有 S3b 严格 codec。

缺口：现有before scanner用current policy，只返存在性/manifest，strict decode未保留逐ref位置投影。manifest只有路径/L/H，ref+record/hash本身不能证明原位置。

仅在owner固定workspace_root/portfolio/<operation.ticker>整树重新证明等于before后投影。变更/原bytes不可得就拒，不猜staging/after、不收caller Path/bytes。Root须裁定此保守范围；扩大恢复覆盖须另审可信before来源。

## 2. 最小私有 API 与返回语义

候选在 NativeHistoryJournalStore 内增加一个私有方法，名字作为本计划的实施约定，不宣称已存在：

~~~python
def _read_before_reference(
    self,
    expected: NativeHistoryOperationV1,
    reference: NativeFileVersionReference,
) -> NativeFileVersionRecordV1:
    ...
~~~

输入只有operation/ref，无位置/L/H/policy/flags/receipt。返回既有record，不造DTO/token/registry；只证本次位置，非guard/远端/publication。未来reserve同owner直接消费，不缓存授权。

模块级私有小函数分担文件读取、同raw投影、逐出现record检查。严格类型使用bytes、dict[str, JsonValue]和既有领域类型；禁止Any/object/cast/type-ignore及跨层Host依赖。内部投影接收decoded dict、owner相对路径、ticker、S1 owner、查询ref，返回匹配record|None，不形成外部evidence seam。

验证全部非null refs后才返回；禁止early return/去重绕过。无匹配为CONFLICT，不能单独lookup reference就返回。

readonly允许，poisoned用MIGRATION_REQUIRED拒绝。无OPEN-only门：合法历史可诊断，树不等before则拒但不影响read_operation。写者/预算准入留各自入口，本方法不改state或许可续batch。

## 3. 原 P1 与 journal 锚定

同 store RLock 持续至全部检查和关闭完成。先对 expected 类型与 reference 类型/repository 做严格校验，完整 read_operation(expected.operation_id)，依磁盘持久 policy_id/hash 使用 self._records.read_policy 取得原 P1，核 canonical policy SHA 与 repository/store/endpoint/region/bucket 绑定。不得以 caller expected 或 current P2 代替持久原策略。用 P1 encode 完整 operation 比较磁盘读取结果与 expected 的 canonical bytes；原 reader 已确保磁盘 canonical，故比较 re-encode 的完整 bytes，不能仅比较 dataclass 或状态。

冻结expected canonical bytes/before tuple，扫描完成后再完整读journal比同P1 bytes。缺文件NOT_FOUND、非法wire INVALID_RECORD、漂移CONFLICT。无CAS/write/fsync依赖；真实schema/recovery/ticker/native guard锁序属S4b，RLock/前后比较不证明无锁快照。

所有树扫描预算用 P1.max_metadata_files、P1.max_metadata_bytes；路径长度与既有目录闭包规则保持原值。不拿 P2 更小 cap 拒绝合法旧 before，也不拿 P2 更大 cap 放宽 P1。这里读 metadata 原字节，不是物理对象 GET，不按 max_object_bytes 或 NativeReadBudget L+1 收费。原 record 的历史 policy 可不同于 operation P1：通过 S1 原 policy exact readback 且同 backend 即可，不能误要求 policy_id 一样。

## 4. 固定树、完整 manifest 与稳定复核

根只由 self._workspace_root、字面 portfolio、operation 的规范 ticker 派生。沿用 canonical ticker 校验及逐级 nofollow dir_fd 打开；workspace/portfolio/ticker 任何 symlink、非目录或名字与已打开 fd 不同均拒。不将 history 私有0700/0600规则擅自施加到普通 portfolio；普通树沿用 accepted metadata 目录规则，文件须当前 UID、regular、nlink=1。history policy/record/journal 仍由各自既有 owner 检查其私有权限。

根存在性须严格等于 before_target_exists；false+空清单不是 true+空目录。不存在根的观察需要在同已核父链上再次查验；若曾 stat 出现后 open 消失，是身份漂移，不能归成原本不存在。若 before 确为不存在且当前仍不存在，本次无法找到非 null ref，最终 CONFLICT，不新建目录。父链缺席也不得自动 mkdir。

遍历所有 regular files，不跳未知文件、ticker meta.json 或 registry。每目录有界枚举，名字按 UTF-8排序，不允许非法文件名、路径穿越、symlink、socket/FIFO/device。按 accepted scanner：目录限定 filings/materials/processed 与规范 document；filings/.rejections 是特殊结构。每相对路径 UTF-8 长度<=4096；枚举/目录数沿用 5*P1.max_metadata_files+4 的既有有界方案，计算用 I64 检查，不裁剪输入。总文件数<=P1.max_metadata_files，总原 bytes<=P1.max_metadata_bytes，用减法检查累加剩余额度。

每个实际文件必须对应 before_manifest 中同相对路径项，未知或缺失路径均 CONFLICT；以那一项的 exact L/H 核验内容，最后仍生成实际完整排序 manifest 与原 tuple 全等比较。不能只验证含查询 ref 的文件。目录闭包继续用 _validate_metadata_directory_closure：filings/materials/processed 空结构根允许，其它业务目录必须有对应严格 metadata，.rejections 必须有有效 rejected 子树。manifest 不持久目录清单，因此合法空结构根的存在/缺席本就未编码；本候选不宣称区分这一差异，额外业务空目录仍拒。

单文件打开前 nofollow stat，打开后 fstat 比较 dev/ino/mode/uid/nlink/size/mtime_ns/ctime_ns，读后对fd及父目录名字再次核相同签名；atime不参与。文件替换、同 inode 内容变化、链接/权限变化均不能继续。原 helper未核完上述签名的部分应在本 oracle 的私有读取路径明确补足，不声称稳定 body 代码已有它们。

整树不能只看ticker mtime。目录签名为dev/ino/mode/uid/nlink/mtime_ns/ctime_ns。首轮记录全部文件/目录签名与名字集合；子目录完成时立即复核。整树内容/records检查完成后，再从同固定 owner 根逐层 nofollow进行仅 stat/枚举的验证遍历：目录名字集合、每项类型/签名均等首轮，原父链/根绑定也须相等。验证遍历不二次打开读取文件内容，不重新取得另一套 bytes 作投影。目录 fd 只按递归深度持有，避免按 F 留住所有 fd；有界保存路径/签名/名字，关闭每层后继续核父名字绑定。

最后重核journal及根/父链，全部close后返回。双遍历不证明无锁原子快照或防住检查后外部改写，真实guard仍必要；不收guard_valid。漂移就拒，不循环重扫凑成功或改before。

## 5. 同一次 raw：有界读取与严格 codec

按 before entry L 和剩余P1总额先检查 size，读取仍须实际exact L、SHA与真实EOF。每次 os.read 请求<=8192且<=剩余L，短块继续，空块在L前为短读；达到L后单独read(1)须空，L=0同样做探针。不要计算可能越I64的L+1来分配或累计，探针独立，非空立即拒绝且不drain。size/stat不是EOF证据。

每文件只读取一份原始内容序列；对其中 bytes同时生成manifest hash并调用 decode_file_metadata。不得“首次打开hash、关闭、再次打开parse”。常规 registry/未知regular file只需流式hash，不全量保留；四类严格metadata才收集raw供既有完整bytes codec。hash与解析可以先后进行，但必须使用同次打开取得的同一raw；fd需成功close才允许该文件的结果参与最终成功。投影/record失败仍完整清理fd。

单metadata raw<=entry.L<=P1.max_metadata_bytes；chunks+join峰值约2L原bytes加<=8192块，下一文件前释放raw/chunks/解析树。JSON另占字符串/对象图，不能声称RAM=L或常数内存。禁止另加默认cap/深度限制；更严格RAM约束另审codec，MemoryError清理后失败。

真实签名：decode_file_metadata(raw:bytes,*,location_kind:NativeFileLocationKind)->dict[str,JsonValue]；decode_native_file_reference(value:JsonValue)->NativeFileVersionReference|None。严格拒重复键/非法UTF-8/非有限数/非法名字/casefold重名/缺历史字段。不自动升级，不重复parse/encode或修改业务bytes。

## 6. 四类位置与每次出现的 record 绑定

只有下表路径调用文件metadata codec；ticker meta.json、manifest/registry等其它文件只计入完整原字节manifest，不因名字含meta就套codec。

| metadata相对路径 | codec kind | record.final_key应精确等于 |
|---|---|---|
| filings/<doc>/meta.json | SOURCE | <ticker>/filings/<doc>/<name> |
| materials/<doc>/meta.json | SOURCE | <ticker>/materials/<doc>/<name> |
| filings/.rejections/<doc>/meta.json | REJECTED | <ticker>/filings/.rejections/<doc>/<name> |
| processed/<doc>/tool_snapshot_meta.json | PROCESSED | <ticker>/processed/<doc>/<name> |

<doc> 与名字合法性沿用既有 _metadata_location、document regex 和 validate_file_name。不得URL解码、大小写归一化、basename或字符串前缀匹配替代完整key相等。record本身没有ticker/location_kind字段；ticker、类别、document和filename绑定由完整final_key等式证明，不读取不存在的属性。

source/rejected的真实字段为 payload['files'] 中的dict，各项以'name'作为filename，'uri'为字符串，'native_history'必须存在但可null。每个非null引用调用 self._records.read_record(ref)，其签名是 read_record(reference:NativeFileVersionReference)->NativeFileVersionRecordV1；该方法已exact校验record canonical/hash/file_version_id/repository并read_policy(record.policy_id)，核record.store_id与policy及policy_sha。oracle再取得该record原policy用于bucket，核其身份与本store/operation repository/store和backend，不信caller policy。

对每次出现分别要求record.final_key等于表中的完整key；该项uri逐字节等于 s3://<record原policy.bucket>/<record.final_key>，同key但错bucket/非规范URI拒绝。可选size/sha256/content_type：缺键或null允许，非null分别应为exact int且等于record.byte_length、str且等于record.raw_sha256、str且等于record.content_type。size的bool必须拒，不能依Python True==1放行；record MIME为null而清单非null同样拒。没有这些字段也不能自行补写，record仍提供完整L/H/MIME。

processed的files为字符串数组，file_history键集合精确等于files；逐name取ref做同样lookup/key等式。无逐项URI/L/H/MIME，不虚构或取顶层业务字段充数；保留名规则沿codec。

null不lookup、不代表可读；查询必须非null领域ref。逐次检查全部非null项，无关项错位置/URI/缺record也失败；重复跨doc不能被首个成功掩盖。不建registry或去重旁路，数量受metadata bytes约束，不用SDK attempts cap限ref。

自然到期不损坏位置事实，无now/retention重算或HEAD/GET。本地位置/record/policy吻合不证明远端可读、GET、七字段预算或十shape。

## 7. 错误、关闭与 poison

只读成功不mkdir/write/temp/replace/unlink/fsync、不改journal/state/read_attempts，不登记可跨调用使用的成功项。允许的唯一实例状态变化为安全失败后的poison；未来预算不能把oracle异常吞掉后继续GET。

固定ABI：参数/非法metadata/ref/record/不安全路径 INVALID_RECORD；历史字段缺失保留codec的MIGRATION_REQUIRED；P1容量超限 CAPACITY；缺journal/policy/record保留NOT_FOUND；合法current树与before存在性/manifest不一致、无查询ref、stale expected为CONFLICT。稳定文件的L/H与before不符是CONFLICT、无需poison；它不能仅因不匹配就称损坏。正常缺ref/参数拒绝同理，不把DONE journal标坏。stat/open途中已出生名称消失、身份替换、文件损坏、实际I/O/关闭不确定则poison；保留具体NativeHistoryError，普通oracle I/O复用OUTCOME_UNKNOWN，不输出路径/版本/内容的动态错误。发现缺record仅说明依赖不完整，不凭此声称远端失败或写FAILED。

所有fd及scandir迭代器从出生即进入清理控制，成功路径也必须成功close。不能依赖with在cleanup时覆盖primary；必要时显式管理迭代器.close，沿用 _merge_cleanup_error 对全部已出生资源逐个合并：已有控制primary保留原对象；普通primary遇控制cleanup提升首个控制对象；其它保留primary；无primary取cleanup。第一次cleanup普通、下一次control时提升后者；多个control保留首个。CancelledError、KeyboardInterrupt、SystemExit、GeneratorExit均测identity，继续关闭剩余资源后传播。不得提前return或throw跳过外层fd关闭。

S1资源由原owner关闭，不重复close、不忽略lookup异常。cleanup未知不返回record，hash/stat成功不能洗掉close失败；poison后拒再次调用，不设恢复cache。

## 8. 必测反例与下一门

- P1/P2 cap增减仍按P1；record不同历史policy但同backend合法，错repository/store/backend/hash拒。expected stale、扫描中journal改变拒绝；不依赖未实现CAS。
- absent与存在空根区分；全树exact且ref出现成功，无关registry增改缺失拒；顶层meta仅hash。未知regular文件计入manifest；没有staging/after回退。
- 四类位置正例与错ticker/doc/类别/name/ref；正确ref第二次错位置、错URI/bucket/key、size=true且L=1、MIME错配拒；缺/null可选字段允许。processed只用inventory/file_history。
- unrelated非nullref错误也阻断；null不lookup；record存在但ref未出现拒。重复键/casefold重名/旧字段缺失/processed key集合/保留名/UTF-8/NaN/codec深度错误保留真实ABI。
- 文件数/总bytes/路径/枚举边界及I64；空文件EOF、短块、短读、多1、错H、EOF失败。每文件内容只读一次、hash与parse同raw，第二遍仅stat/枚举；不保留全树raw。
- 合法空结构根允许；额外业务空目录、空.rejections、无meta目录、symlink/hardlink/FIFO/UID错拒。普通portfolio常规mkdir权限正例；stat/open替换、同inode中途改写、已扫文件在后续lookup时变化、第二遍增删、祖先/根换位拒。
- file/dir/scandir打开、读取、S1lookup、全部close故障；四种control分别覆盖primary控制+普通/控制cleanup、普通primary+控制cleanup、无primary先普通后两个控制。断言原对象identity、首控制规则、全部关闭尝试、poison、零record返回/零写。
- readonly可检验，poison拒；合法各operation状态不额外禁诊断，current不同拒但read_operation仍可读。返回record不发行reservation/state/远端许可。

实现前独立A/B/Root审查，裁定固定current树exact-before的来源范围；CAS完成后重新冻结实际最终源码、允许写路径、验证命令。实现仅限journal/tests的私有依赖，遵循v8类型/覆盖率/code审查门，不顺带改S3b、S1、预算v1或控制器。

未来prepared/after可复用同raw投影与每次出现的位置等式，但须另绑定各自固定来源/manifest，不能本次增加任意Path参数。before原bytes已不可得仍拒，真实guard属S4b；局部CPU结果不代表恢复或runtime接受。本轮只写未审候选，无源码/测试/README更改，无产品测试/SDK/网络/凭据/commit或自派。
