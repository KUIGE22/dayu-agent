# Host 首 SEND_INTENT 提交事实采集实施记录

## 候选身份和范围

隔离工作树 workspace/tmp/O16-Host-Send-Intent-Commit-Capture-worktree-20261122，分支 codex/o16-host-send-intent-commit-capture-20261122。基线 482956a47c9ff94bcacf1531fcc95c9c26398c02，计划接受 0a7d19f23af38d4415b2c009ac517b3bc4772377，窄修订接受 4b6a7344ad2c52b5e50e7473277f7a39563654bd，tree a5fbd44771e96d04cda2c192663b2b0402cfe005。原计划 SHA-256 f8546bdf77576073c3603993430e77aba6056c65f37a14ce2db0192ccfbb8373、复核 65c2f371140580d3e2458b66ea953b3fa8e1f3f4c5388dce42993fde4dd66f45。原 leaf 实物主键修订 f6bf5460156508cbdb19aa1f8de6cde5b98e9bf20f88d035dcdb05f024dfd789、复核 c3192cd6e750c9ca6d613bec9e96429ffc06e60137f8d9433e3f38d106bd470b，均开放 H/M/L 0/0/0。总控原 preflight 7e9cd4219ff0bbb2b8ade82f674b2740cfadf08fecf28600b88a3c90fadc69cd、计划验收 8b0d2c54a004bf312e5f27b1ee9772351aa2a1d454e20d85315c1c52cacd2ca5、修订验收 38795d9e52cb609285e3cf6b8255084cf94e49fa656e28cd0b8cf06c2b841457。

| 文件 | 完整 SHA-256 |
| --- | --- |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 99152b5fea17b70945aa15493b58e37bcb592aeb14386d401a90fdc33acdec09 |
| tests/application/test_host_store_v3_send_intent_commit_capture.py | 7349342eadae945be5be7143aaecad85ff2deafcfe347f6abe987da236ace3fa |
| tests/README.md | aae5563c99bdca124b26fc3e925a5f1264ddb9a76c71efbad35401e56f7b3ff4 |

此三项与本实施记录为作者变化。最终 native 运行后，五源与 90 原资产按 preflight 逐项双新 no-follow FD 核全 stat、live 父目录身份和 SHA-256。源 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a、原 seal 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13、原 90 manifest 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673 匹配。保留原 schema、A0、合同、fence、档案、原物理 inspector/proxy、P0 和已登记 11/33，原 SQL/原 O44→Q15 CAS 顺序继续保持。全部数据合成。作者无提交。

## 数据边界与原生验收

- 写根由现有 owner 完成。origin 通过原实际登记 RW 连接和 active transaction，复核原 SQLite V3 catalog、W19、当前数据库槽/主库观测和真实永久锁 inode。origin 仅作为同源本地期待。后续采集分别校验当前实物 scope、slot、database observation、永久锁、user_version/catalog、definer/M/bitmap，当前 W19 推进本身不是变更源的判据。
- 一次完整 history owner 查 actual P15、SEALED 原 span 和 LIVE 106 列。验证独立持有的 NO_IO ordinal/hash 和 SEND 原 semantic 唯一性，再对 exact 原请求、结果、13 项 authority、实际 runs20/escrow24/leaf21、原 A0 前后根和首叶 raw/hash。只有 SEND 仍是当前头时复核原 SEND 专用 T；已观察 W19 首尾和 archive root 与事件 key10/key12 分列。当前后继同 run 多叶、缺叶或 escrow 演进拒绝首次采集，其它 run 推进不改选中证据。
- M1 以真实 WITHOUT ROWID 首叶组合主键按修订处理。元数据先整组选最多两行、核唯一 0/0 与 typeof，后逐列查询使用原键 (run_id,0,0)。runs/escrow 保持 signed int64 rowid。低原生限制取 min(原限, max(32,真实绑定键原生宽度,已派生预期值的原生宽度))，每次确证恢复。仅原 NULL witness 代表 NULL，不取该列正文。固定 AS v 避免 SQLite 在低临时限额中先为长隐式结果列名分配文本，无新增预算。两实际 SQLite 引擎三编码的原 DDL 对照可见下述原语收据。
- 返回私有 detached 本地事实。在同一历史 owner 内核完整定义链和两条 A0，再在真实 SQLite 关闭、inspector FINISH 和围栏释放、最终时限通过后交付。保留物理失败优先级、poison/quarantine、ROTATING。测试以真实 authorizer 验无 DML，独立物理读保持同 inode，是同机合成组件验收。没有更改原写交易或根 COMMIT。

## 作者测试与复核材料

QA 根 workspace/tmp/host-send-intent-commit-capture-native.078xl65o。Darwin 项目 venv /Users/wsk/workspace/dayu-agent/.venv/bin/python 为 Python 3.11.15。

| 运行 | 实际结果和证据 |
| --- | --- |
| 最终本片精确源码及测试，project venv python -m pytest -q tests/application/test_host_store_v3_send_intent_commit_capture.py | 11/11，5.91 秒，0 skip/exit 0。darwin-ready-probe.log 9052d74d418f62d7e3d4e3996edb5c821d62527838ca6b293618140e04785ccc，XML f7c312ffe6e6d562885fa40173da9d0805e348fb93d21314f8f6e0807b0411ea。真正独立 writer 未提交时拒绝，COMMIT 后丢弃 Applied 冷读；另一独立 reader PID 同 inode exact A0/leaf。双 SEALED 采用两条真实 writer 已 commit 的未改 A0 和原结构 P15/FINALIZE；另显式测试结构 mixed 拓扑。实际 UTF-8/UTF-16 LE/BE、full signed64 runs/escrow、真实 leaf PK N−1/N/N+1、已有更严限额、负值/超限及 limit 恢复。 |
| 同一冻结源码的 Darwin 受影响 coverage 回归 | 505 收集、504 通过、1 未变的静态合成安装 fixture 失败、0 跳过，92.40 秒、退出 1。唯一失败在原静态校验 _verify_entry 对元数据一致性检查，触发条件未证实。新本片、原 first SEND/NO_IO、history、A0、registry/Outbox 其余通过。darwin-final.log 3eb4eac4154ed138927bce8fe8a5de7702cd24f877f839c329e5af36eb180486，XML dd340784de4ded19cfb9024c59650b3427b91bde7182dc442d24865ac1ded86a。失败节点在同一候选和从 4b6 无覆盖展开的 c066 原基线各单次 1/1、退出 0，XML 分别 eef9c094f27a38b70bfa11d66261230298e4677c3ba8f8c16374ab81eaee0407、850f7a7a8d1011c80c5b7468fb82a731faa588245f0b0582085e67b185944d3a。仍保留分组非全绿事实，不给失败归因。 |
| 最低 Linux | Debian arm64 精确 3.11.2 / SQLite 3.40.1 / UID1000，实际 8/8，4.33 秒、0 skips/exit 0。OPEN、两种档案拓扑、三种编码实际 0/0/宽度/rowid/恢复、独立未提交及退出优先。qa/old-product-v3-pytest.log 2e7c139c2cd764a7a4a60b015068a25d34acb36a43e277ad7ddd781ed64b4431，capture-oldfloor.xml 7559da7283a4c4ed582ba294eb2a2b1c4d34fad4f855508f01b3f1b796d30519。143 个真正加载的 Dayu modules 及精确来源/SHAs 收据 qa/capture-oldfloor-origin.json d902d798606d2d37257b0ac6ac8e14c5788aaee665b883a0406f0e6f43012c89，全在 /candidate。依接受 4b6 源归档 4a20fbae518349a2c0cb09525d51b6605e6101b62141059b097b3223d0041915 及三个冻结覆盖实际导入，不用镜像旧 Dayu。 |
| Ruff / Pyright | 项目 Ruff 指定两文件退出 0。项目 Python -m pyright --pythonpath /Users/wsk/workspace/dayu-agent/.venv/bin/python 指定两文件退出 0，0 errors/warnings/informations。ruff.log 82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18，pyright.log 3ad2d843353727d542e7367b203d155ef69e68c7e533e1a57e7c5f8a2337fa84，git diff --check 通过。 |
| 覆盖 | 同一冻结 H 实际 change statements 233/258 = 90.31%，全 H 2714/3490 = 77.765%。git diff 当前行与 coverage 可执行语句交集，不计未测子进程覆盖。darwin-coverage.json 584641098e15343866da7010e9c99962bb976c106d8e2408389b1e548828d1c7，分母及未执行行 darwin-changed-statements.json b47fcda2220a10b120aa3383d23994ca0758a747b27785d92ced4ff2f014acca。 |

Darwin 受影响命令用同一 venv python -m coverage run --include='*/dayu/packaging/host_store_v3/runtime_broker_handlers.py' -m pytest -q，运行本片测试、test_host_store_v3_first_send_intent_owner.py、test_host_store_v3_runtime_slot_owner.py、test_host_store_v3_receipt_history_owner.py、test_host_store_v3_receipt_archive.py、test_host_store_v3_operation_registry_reads.py、test_host_store_v3_static_activation_registry.py、test_host_store_v3_reply_outbox_reads.py，独立 basetemp 与 JUnit。最低 Linux 驱动 qa/run-product-old-linux-v3.py 48f461a5b62401eb89015cefc14a3303122538ccb0216788ff5a4393b94db82f 以固定五个 selector（实际汇总8）执行。实际容器 8a0c005487a2cd562ebb4a490f7b5049bc01334ab2d424215f3352f945b28765，network none/无地址、无 mounts 取证 qa/old-product-v3-isolation.txt 95b0ee17086581c1cadfc75b65da771e97875e05b43044d2621780d94eea546d，结束后三个产品任务容器及环境准备容器均查不存在。原依赖仅存在任务专有离线环境镜像 3652aae2d353a6ab1eec12747f63977222821ddef227b0b4b75aeb655784e8fb，27 pins/pip check 通过，版本和准备日志 736412b169627d807d40cf11d488050f153300145f9d90982939dd6109d34eb1、二进制 wheel 清单 059d10ac43cf1a251d1dc47ae340d2fe299f886ac5f0dc0acb3259f475951cd8。下载仅用于独占环境准备，先断 bridge 并验 Networks={}、无 mount 再保存依赖镜像，保存时未复制源码或业务数据。控制者环境更正 receipt 8c756f7766bfe133b3a7add5a440f134a735b34475d67540d50a9e53ef53e85d 保留已测现代 9606 与真正最低版本的区分。

### 静态合成安装回归失败诊断

首轮 505 测试中的失败节点为 `test_installed_registry_ignores_downstream_bytes_and_detects_static_change`。原测试第 376 行对自己的十个合成安装叶作初次测量，触发时尚未执行该测试后续的故意写入。原 `static_activation_registry.py:610` 处复核相对目录，`_verify_entry:475` 核预先记录的 stat 与实际 FD／按名重读的一致性。对目录该分支比较 dev、ino、uid、gid、mode、ctime_ns。首轮日志无法判定具体哪一个目录或字段发生差异。保留首次目录实物用于只读复核，其事后 stat 不能反推失败时两份 stat。

外置只读诊断 `qa/trace-static-stat-only.py` SHA-256 `d9aa6af2ac379d2be21a875fd7e00745203be3474d8764863eebbdf229d8fa11`，只观测真正 `_verify_entry` 抛错时的固定 stat 字段，原异常和返回语义保留。未改原测试、产品代码、环境配置或断言。

- 冻结候选在同一 pytest 进程按本片 11 例、原失败静态节点顺序执行，12/12，退出 0，7.75 秒，无跳过。XML `a3cc3fab302b72f306c19d8dbaae4a07cfdf29d63ce04129314f873dbf436cc5`，log `303f5bd20e38a2c4df4c39a29b02bb0075687b9184b7d32f269189bd613a6c77`，0 条异常观测 `qa/static-stat-candidate-ordered.json` `5711552c39ad5e56e1a00c5e2c4a01253bbf9528a70d124de01ec358bf5cf08a`。
- 从接受提交 4b6 展开、未经覆盖的原基线保持首轮该节点之前的 5 个既有模块顺序，再执行原节点，296/296，退出 0，71.99 秒，无跳过。基线不包含新增 11 例或首轮其它静态节点，XML `c5261ab3c1193769eea16f23331356b8126c291032b379bb96827ebb0d298d2a`，log `bfea267d265170d8c01f1c61a6985691c8871f287b3b3ccd753d1f48416ba32b`，0 条异常观测 `qa/static-stat-baseline-ordered.json` `0e7165c189027d30015dabafee20d761b91f9a8f164cea8d76699dbfeea63764`。

首轮 504/505 原样保留，具体字段及触发归因未证实。两次未复现仅证明上述窄顺序观察结果，送交独立复核。

### 失败记录和修正

- 首次实物测在 leaf metadata 使用未存在的 rowid 停止。原 H/test/log/XML 见 qa/initial-rowid-failure/manifest.json c9a2c9cfee6b1a20e2c77b68ab0cd6006f65fd410977eaf53efb796df5565560，初始测试从记录的工具写入回推，未在原运行前 pin 测试。接受的修订 f6bf 只改真实 leaf 组合键定位及其原生绑定宽度。Darwin 与真实旧 Linux 组合键原 DDL 实测 36/72/72 键宽、128B 数据边界，对照 16ddbfc8b24535feb4188bcc8e515fc5a48acffe8655cd51d189b2ae2fb52aab 和 f1b6690ab799e5f2472f56142814cca1fbe471e5c63e2d64717c7ecbecf685ac。
- 后续实际短 TEXT cast 在 cap32 发生原生 SQLITE_TOOBIG，原 darwin-amended-first.log 和 darwin-debug.log 保留。原 DDL 同路径只加 AS v 对照在 3.50.4 和 3.40.1 的三种编码均恢复实际短值，原语 raw QA 对照 SHA-256 51bb9872b1fe6a7e1d35f64bfe3dc0795e2bb5f7c99c841d057356ac98f4312b / aa642cce62abbcb35b499434edad25e2248726e5623b969b826b0b13a819a0b8。随后测试夹具的归档破坏负例按原 archive reader 固定错误分类，UTF16 重建补回原 user_version、核原 catalog。原失败日志不覆盖。
- 最低 Linux 运行 v1 外置 pytest 启动参数 tuple 在收集前止步，log 89920bdad70a2e39f9fe53f787666243d320d5798c4cc60c420e02a230f4fff3。v2 在故意严格的原文件范围检查拒绝 /tmp 的权限，8 个 setup error，原 XML 63e9193ffdab5d3872e5225aa1eaa7493771253647c0cd7aa3e0411df32980bd，log 618d4acd721c28bd5f1411aeef4b43663085984ce44c02c7d0a1a02c6b8ba0f4。v3 只将该外置 basetemp 改为本 task UID1000 的实际 0700 Home 子目录，冻结 H/T/README 无变化。

## 两实际安装根

独立总收据 `qa/send-capture-installed-r2/installed-dual-receipt.json` SHA-256 `74c3a6ca5b019220b8efee2255fc34d0145f908f1c5cd8c6bec873ee58631563`。实际构建 provenance 为已接受 4b6 归档与表列三个精确覆盖，`source-freeze.json` SHA-256 `6473d16202dee1df846ff60da2fd7b311e2327ea5d5a9134575e55c379eb2083`。独立组件探针 SHA-256 `5970a0f33b3165c2e590889055106e5a9389e8871796ee283453eba1aa1e8b4a`。两次独立构建和安装均退出 0，wheel 完整字节相同，SHA-256 `493d3466e97c74e164264fdd811fe75f81e49a269c47846a2950fb8cb0553e2d`。两根分别核 737 条 RECORD、730 项源码/ZIP/安装一致性。10 叶 D10 的唯一变化是 leaf5，候选 SHA-256 `22e5ce109e463511611a399382f0dac16752b2eb2f25dfd1543d60ea278fb592`。METADATA SHA-256 `3cba21316a837486d8104cedc3350c7290d94f8f446d4dc6bba58560353517b4`，43 项 Requires-Dist，Requires-Python `>=3.11`。

| QA 子目录 | 实际运行 | 原始证据 SHA-256 |
| --- | --- | --- |
| `qa/send-capture-installed-r2/root-1/installed` | Darwin 3.11.15 / SQLite 3.50.4，3/3，退出 0，无跳过 | `data.log` 15cd65e819cb87d58674031cb754d429739f62fb6c47c272a37388aba7ba0578，`data.xml` 01fa7bd3c20c7835a2bddd64835b4de4d926952146cbe530701caa6c07533e22，`installed-readback.json` 8afe85326d36de8f3fd3054e585f58c7de601d9938cdce43fdb2ac5646b5fa8c |
| `qa/send-capture-installed-r2/root-2/installed` | Darwin 3.11.15 / SQLite 3.50.4，3/3，退出 0，无跳过 | `data.log` f71a18e7fa44c581fd083e9aa2e876fad2b7478d2e8aa65bb27f2e7735cf62df，`data.xml` ce9ab25b947d0fbfb4c42155c70283a8e96168d1951b93315f8247ec0f8108b4，`installed-readback.json` a17f2e7365bd378fd7442ddafa02479619b9fc3e40e8b832b602e12775143d70 |


每个实际安装根在隔离 fresh 进程加载 143 个 Dayu module，均来自各自安装目录。分别验证原 OPEN event ordinal 5 与后继 W19 head ordinal 6，SEALED 原 ordinal 5 在 head ordinal 7 仍逐字冷读（结构 FINALIZE），以及相同逻辑槽的物理 clone 拒绝。原生观察覆盖无 DML、真正关闭 SQLite root 和 GEN 释放，读取进程退出。两安装根及各 `live_later_head.json`、`sealed_exact.json`、`same_slot_clone.json` 证据保留并由总收据逐项绑定。此实际安装验证的平台为 Darwin，最低 Linux 是前节的独立源码运行。

## 剩余所有者

该工作单位覆盖本地首叶原提交窗口事实。B1 实际 admitted writer、HOST_RUNTIME/独占 relay 身份、同 workspace 证书，B2 传输及独立验证合同、B3 原始时钟/四写演进权限仍待后续真实接线。后续业务状态演进、可证的原生产 FINALIZE writer、PG 消费四写和 unknown COMMIT 恢复、合成首 C1 和 Q31/Q32 锁内组合按原计划继续。11/33 真实注册和 P0 NOT_ACTIVATED 保持。此轮未重新触发此前暂停的 Linux peer/FD/strace 资格。
