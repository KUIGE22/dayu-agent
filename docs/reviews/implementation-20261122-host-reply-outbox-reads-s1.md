# Host Store V3 回复发件箱读取 S1 实施记录

按已审 R2 实现 READ 和 LIST 的纯 wire 契约。候选等候独立代码评审。工作树分支 `codex/o16-host-reply-outbox-reads-20261122`，已接受计划提交 `4708e8024ac437fc01f7cba8083e44f68021e1d6`，其 tree 为 `aa1dd2b2cef01f3884c89c560ba35a689f49281d`。R2 SHA-256 `890dd2ff077fb19106df65e19a5791465c2e97ba808a3e230afa27c8cb4b5dc9`，计划独审 SHA-256 `0ccefcdee40449b23c015a35a5fec35bfdbded5d1af08cd86337b272074edc3a`，计划阶段 H/M/L 0/0/0。

| 变更路径 | 本轮源码 SHA-256 |
| --- | --- |
| `dayu/host/host_store_v3_operation_contracts.py` | `c73cb602cd846e25523acaa3925a8c8091ccabd17ca99caff9cf974173f49c35` |
| `tests/application/test_host_store_v3_reply_outbox_reads.py` | `f32f40bb605c7cfa3c870d6805819c7d56bde3f21776d6a571cd12f92feb8985` |

## 已实现的合同

- READ 的两个闭合请求类型分别按原 ID 与规范 key 选择。ID 保留原 UTF-8 和空白，原 `id`、` id ` 与 ` ` 可独立往返。LIST 的三个筛选值独立可缺席，缺席在线上有明确的 null。四个请求编码与解码分支使用共同的 2,048 B 请求上界。
- 公开行恰含十二键。严格校验计数、五态错误字段、真实有区时间先后，以及既有八字段交付上下文。合法原字面值和缺省语义保留。按列表原顺序核对主键唯一和前两个 ASCII 时间键降序。原生同时间的第三级顺序由 S2 读取证明。
- 两类响应复核条数、数组原摘要、writer epoch 与 head。编码按字段追加至一个主缓冲，先为摘要及 writer 尾部保留空间。解码对原数组跨度直接求摘要。真实条数及完整包超限返回 `INTERNAL_INTEGRITY`，请求非法返回 `INVALID_REQUEST`，响应规范、字段或根漂移返回 `SCHEMA_DRIFT`。重复键、非最短整数、标签、非法嵌套、额外尾部及假布尔均有独立反例。
- 六组测试预期字节由标准库独立构造并逐字节对照已批准 R2 字面量。以下为实际对照值。

| 向量 | 长度 B | 原字节 SHA-256 |
| --- | ---: | --- |
| READ_ID | 34 | `a84fa1f32b83e0140892af65f53ce7fa4a6f8c6fc6273887f144d5fce74de9a5` |
| READ_RAW_ID | 28 | `b11014f8268b15e241c4e177552230b0416118ee148e34afb0a31f51f4cce98b` |
| READ_KEY | 27 | `011e422d4c372befca16804bae71a000c960d20d90a77e1458eb7826b3bd48e9` |
| LIST | 55 | `10aaab894dab3364530bbd5a05d393cc2b48944e2b6d999aae05a48d6d7f5b49` |
| EMPTY | 79 | `0f7d1bd4f2be15579c2eac1a4215a7f69c6462e88c970730e5d45c8876394488` |
| ONE | 217 | `249a88013e436a055be4c91245423d707005f66668805c1ab7c71f48ffa2ca67` |

## 验证结果

Darwin 合成数据，项目固定 Python `/Users/wsk/workspace/dayu-agent/.venv/bin/python`。最终 coverage-mode pytest 实际退出 0，188 通过、0 失败、0 跳过，1.32 秒。XML 中新 `test_wire_*` 102 项，原 registry 86 项。逐项断言覆盖实际 4,096 与 4,097 行，含完整尾部的 67,108,863／67,108,864／67,108,865 B，以及多字节单字段边界。最终 Ruff 与指定解释器的 Pyright 均实际退出 0，Pyright 报 0 errors、0 warnings、0 informations。`git diff --check` 退出 0。

    PY=/Users/wsk/workspace/dayu-agent/.venv/bin/python
    VENV=/Users/wsk/workspace/dayu-agent/.venv/bin
    CONTRACT=dayu/host/host_store_v3_operation_contracts.py
    TEST=tests/application/test_host_store_v3_reply_outbox_reads.py
    REGISTRY=tests/application/test_host_store_v3_operation_registry_reads.py
    NATIVE=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0
    COVERAGE_FILE="$NATIVE/s1-final.coverage" "$PY" -m coverage run \
        --include='*/host_store_v3_operation_contracts.py,*/test_host_store_v3_reply_outbox_reads.py' \
        -m pytest -q "$TEST" "$REGISTRY" --junitxml "$NATIVE/s1-final.xml"
    COVERAGE_FILE="$NATIVE/s1-final.coverage" "$PY" -m coverage json -o "$NATIVE/s1-final.coverage.json"
    "$VENV/ruff" check "$CONTRACT" "$TEST"
    "$VENV/pyright" --pythonpath "$PY" "$CONTRACT" "$TEST"
    git diff --check

本次运行覆盖契约文件新增可执行语句 218/218（100%），新测试文件 197/198（99.49%），原契约全文件 988/1,696（58.25%）。新增语句统计为 `git diff --unified=0` 新增行与 coverage 可执行行的交集。全文件比例只描述本次选测，包含许多与本片无关的既有合同。

| 实际产物（同一证据根） | SHA-256 |
| --- | --- |
| `s1-final.log` | `5d6e6bd8195c4aae84b7c30320a824f137d74b6be1fac45d3819aa5bad0276c4` |
| `s1-final.xml` | `7c4b43cdda0982d11dc2ea43259a71cabb57242a70e851b32882f15284cc9c89` |
| `s1-final.coverage.json` | `459f3dd6a561541b98a8f4bab3da2fe92b7419f92abde53d89e7b8eef2c1de72` |
| `s1-final-ruff.log` | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| `s1-final-pyright.log` | `3ad2d843353727d542e7367b203d155ef69e68c7e533e1a57e7c5f8a2337fa84` |
| `s1-final-candidate-evidence.json` | `7ab15c1f71ceca93e544fb188156503d3a1415f7dfd512f3a2342b89c1420572` |

实际复核生产目录仍为 9 个已编译读取成员，44 个固定必需操作中余 35 个。源五件同时匹配原封存全量 stat 与 SHA-256，实际主源仍为 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。按固定 manifest 从原目录只读复核全 90 SQL 资产，repo 77、package 12、archive 1 个。两处 README 当前入口、目录及命令描述仍准确，本片无事实性修订。原生固定入口、SQLite 读取生命周期、三种 SQLite 编码的并列顺序和实际权限由后续批准阶段单独验收。最终原生日志与逐件源读回见[本轮候选证据](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/s1-final-candidate-evidence.json)。
