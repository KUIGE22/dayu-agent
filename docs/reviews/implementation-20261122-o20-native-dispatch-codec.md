# O20 原生 Q30 DISPATCHED 编码实施记录

## 候选身份

该片已完成作者验收，等待独立代码复审。实施树 `workspace/tmp/O16-O20-Native-Dispatch-Codec-worktree-20261122`，分支 `codex/o16-o20-native-dispatch-codec-20261122`，当前 HEAD 为通过计划的 `b25100713ee07250d0980131f9cfbca416b43dbe`，tree `18dc86ab52a0b4342ac6479b8632ec2c4137340c`。计划 SHA-256 为 `cb886fc1ed7eb33100588ca52001df22f82c5700f7b938ecb58c3cc0a03bf79c`，独立计划复核 `91d23d02d480f7ed2f514af6df28501a4bd1952eb71a5b5156bdfe8aba120f92` 开放 H/M/L 0/0/0。总控计划验收 `7ca3ea77fb80fedbfefd41363485d4b15529d47189ad672b6beb089cdaed13a1`，现场 preflight `c8f3aa34c3733befe0cad37a3fd32e9302925248850d7a96458f2f9589056836`。

| 文件 | SHA-256 |
| --- | --- |
| `docs/plans/shadow-execution-owner-20261114/staged-o20-consume-dispatch-codec.sql` | `1b4ad0ac1e45c6884ab1e1323c9edbdedbd687b34b9860f882559ac0f1917420` |
| `tests/integration/investment/test_b0_staged_o20_consume_dispatch_codec.py` | `217d06ef219d552acdfb8e64887a05d79e53d4a531a76eceeddea6e1e5abdb6e` |
| `tests/README.md` | `b18442aad915d1dcb8484c260858449d4026513a1b2bbd92613d0b96e124cfa8` |

三项冻结文件及本实施记录为全部变化。作者未提交 Git。验收后从每项目录的两个独立 no-follow 文件描述符重验五件源和 90 资产全 stat、路径一致性和 SHA。主源 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`、源封印 `501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13`、原安装清单 `90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673` 精确一致。现有 Python C9 编解码器与黄金向量仍为原 pin。

## 已实现及对应验证

| 计划项 | 验收证据 |
| --- | --- |
| 私有纯 SQL ABI | 只有一条新增 `dayu_platform._encode_staged_q30_dispatch_v1`，固定六个原生 composite、事件时刻与正 int8 预算。真实 pg_proc 检查为 IMMUTABLE / INVOKER / CALLED ON NULL / PARALLEL UNSAFE / 非 LEAKPROOF，固定 `search_path=pg_catalog, pg_temp`、`row_security=on`、`TimeZone=UTC`。DDL 提交前及新独立连接都核元数据、ACL 和函数正文。实际 prosrc SHA-256 `51d7fc4944452055ed9b2faacc0ac5f8a318ed9b765e60b94e243823935ad18d`。 |
| 字节合同 | 21 个外层 scalar 及 5 个固定记录的 83 scalar，另一个外层 source 节点。域、NUL、typed JSON 有序片段和原取样原样。真实 PG 输出与未改动的 8399B golden、Python 编码三方逐字节相等。独立原 H4 literal 和原 PG FRAME encoder 逐字相同，嵌套与摘要冷读保真。 |
| 两遍预算 | 先按固定字段源长度、字符宽度、Base64 下界及完整固定字节检查，再逐标量精确累计，最后拼接一次并校验 bytea 长度。完整 golden 和 32235B 逃逸/Base64 向量都验预算 N−1/N/N+1。额外验最大正 int8 预算及 1 MiB 合成 payload 下界超预算。原文本 primitive 的逐字符实现保持，未声明端到端 CPU 或临时峰值内存上界。 |
| 原生边界 | 145 个原 composite 实际列的 attname/atttypid/atttypmod 取证并核参与字段。覆盖可空成员和六种 composite 的必填缺失、所有八个顶层 NULL、原序号错误、非正预算、signed32/64 两端、0 UUID、双 bool、控制字符、分解 Unicode/非 BMP、物理 BPCHAR 尾空及全空格、VARCHAR 实际 32 字边界、Base64 padding/无折行、PG epoch 0/±1 µs、远日期、±Infinity 和等时区表示。UUID、NUL、溢出和 width 输入错误分别保留真实 PG SQLSTATE。共享六标量均核原 owner、prosrc SHA 与原属性，本次未发现与采用值域的差异。 |
| 权限与零写 | 实际 owner NOLOGIN，ACL 只有该 owner 的 EXECUTE。独立 app、audit、SYSTEM 登录具有 schema USAGE 且无 EXECUTE，实调用均被拒。无关独立登录同时无 schema USAGE 和 EXECUTE，实调用也被拒。全部编码和权限试调用使用 READ ONLY，新旧原目录为同一隔离 DB 的对照，ACL、约束、触发器和 18 个关系的前后计数完全相同。唯一增加的目录对象为目标函数。原 Q29/Q30 ENABLE ALWAYS、ARC guard 与原 issuer/no-send DDL 按原固定 profile 装入只作前驱，业务消费未写入。 |

## 实际运行和外置证据

外置 QA 根 `workspace/tmp/o20-native-dispatch-codec-native.2n4zml1r`。仅用合成数据，Colima 已有 arm64 镜像 `postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`，实际 server_version_num 160014、UTF8。执行均使用 `/Users/wsk/workspace/dayu-agent/.venv/bin/python`，实际 Python 3.11.15。

- 原 Python 回归用 `-m pytest -q tests/investment/test_q30_dispatch_codec.py tests/investment/test_o20_consumed_send_intent_binding.py`，72 通过，2.13 秒，退出 0。日志 `o20-native-dispatch-codec-unit.log` SHA-256 `bbb7676353628f6430d3712688a2749ac32928a1dfdc14e5639de76b072eac6e`，JUnit `o20-native-dispatch-codec-unit.xml` `3005be42303a0525947924bc7a73904834b94adb193ae1d6dbdbd44091928f27`。
- 最终同一冻结源码用 `DOCKER_CONTEXT=colima DAYU_O44_ARCHIVE_ROOT=<workspace/tmp> python -m pytest -q -m integration tests/integration/investment/test_b0_staged_o20_consume_dispatch_codec.py --basetemp=<QA>/pytest-native-final --junitxml=<QA>/o20-native-dispatch-codec.xml`。隔离 profile 只装一次，一个分组真实测试节点通过，包含 27 个命名负控制、两组全字节预算、源长度超预算、权限矩阵和正向向量，5.44 秒，退出 0，无跳过。日志 `o20-native-dispatch-codec.log` SHA-256 `34a8bb6ee0c209861e9969b9def4c2392c5205f3441bcf55297d829650f15fee`，JUnit SHA-256 `bd00f14359c1ed4d5a98dd7dbe55dfd33e65ef8768bf028f296eabd864604ca1`。
- 原生数据目录为 `pytest-native-final/test_staged_o20_native_dispatc0`。实际 `native-readback.json` SHA-256 `3a61e80842ae98caeffe1b6567a4d3c70de1c3e28a24457ba44fb871226cc67a`，原保护目录摘要 `8d1a606c539f4dc75a983e38374a2590dd9b4484f39e661245ae88fe9c10fe94`。原生 `q30-golden.bin` 8399B SHA-256 `5748ce5df9f9be905216bf9c817aa4e2c7015b5204e4388fe58f13d40e96df81`，`issuer-frame.bin` 355B SHA-256 `0a459718a6fbe8ee022e8296003719da4e02e0a154c634badef31c7f7d87026b`，`q30-scalar-frame.bin` 9205B SHA-256 `9753756ccefdd5cdf2998ea0daea2d60ddcc9a8dad7904e6a12ffcb34a768ec0`，`q30-large.bin` 32235B SHA-256 `ce0beabb42838c3760e2f3c90f4f54b212b2e244d11e70f4d3b9fed08f1f4cee`。
- 初次运行已过 8399B 向量，在测试夹具读原 FRAME 时把 request digest 错作 schema version，退出 1，未进入其余矩阵。原 `o20-native-dispatch-codec-first.log` SHA-256 `5f8e5cac36546d1518611039d3f88331ba9267cf1fb435a1f2653dfa96e25625`，原 `o20-native-dispatch-codec-first.xml` SHA-256 `95da5041ef42a79b9ad1080932380b48b198cd5939057fb3b6a74011fae2b1d3`。修正测试索引后，同一产品 SQL 的中间运行 1 通过、5.63 秒、退出 0，日志 `o20-native-dispatch-codec-second.log` `9f8c7a5864a0d1985f72a9e4ce566b835a54cfd6f68e36fa78d6f3a5970a4900`。最终验收使用上述新增原生原字节留存、权限实证及最大预算控制的最终测试 SHA。
- 定向 `ruff check tests/integration/investment/test_b0_staged_o20_consume_dispatch_codec.py` 和 `python -m pyright --pythonpath /Users/wsk/workspace/dayu-agent/.venv/bin/python tests/integration/investment/test_b0_staged_o20_consume_dispatch_codec.py` 均退出 0，Pyright 0 错误/警告/信息。日志分别为 `ruff.log` `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` 和 `pyright.log` `3ad2d843353727d542e7367b203d155ef69e68c7e533e1a57e7c5f8a2337fa84`。Git diff --check 通过。新产品文件为 SQL，上表按真实 engine 验功能分支。
- 最终容器 ID `4a9d50d428978fc143dd27cca910e78520a41d2999d19672cc9c049f10331917` 有实际 destroy 事件，三次运行各自标签观察均为 0 容器/0 网络。只通过原 fixture 管理本任务临时资源。只读清理观察 `docker-cleanup.log` SHA-256 `eae10a834c9a294078e34ad3670e4499e0790bbbc48e95defca981bd179c8c1b`。

## 待接续

本片可提供真实原生 Q30 bytes。后继事务所有者继续负责从 canonical locks 下的实际关系取得五个记录、same Host/workspace 证据、独立 relay、原活租/双时钟、原子四写和 ACK 丢失恢复。首受控 provider C1、Q32 组合、原 Q02/O26 与成本业务链应各走实际端到端验收。当前没有 runtime 请求或权限接线，未触及先前暂停的 Linux/FD 资格工作。
