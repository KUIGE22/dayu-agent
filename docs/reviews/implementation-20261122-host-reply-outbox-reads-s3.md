# Host Store V3 回复发件箱读取 S3 实施记录

S3 候选将已验收的 READ 与 LIST 组件加入私有读取目录，并取得同一冻结源码的双安装证据。候选等待独立代码评审。基线为已接受的 S2 `66f4e4b36d5e94e430233135a37dfb05b3b0005d`，tree `4f5bd76607bd343dde4ba5781d0e93886333e99b`。计划 R2 SHA-256 `890dd2ff077fb19106df65e19a5791465c2e97ba808a3e230afa27c8cb4b5dc9`，计划独审 `0ccefcdee40449b23c015a35a5fec35bfdbded5d1af08cd86337b272074edc3a`。S2 评审 `a5e0d30a04226535422bef3547022b4ba980678fe125163942bcf473667b3848` 为 H/M/L 0/0/0。

## 源码冻结与目录

| 路径 | 候选 SHA-256 |
| --- | --- |
| `dayu/host/host_store_v3_operation_contracts.py` | `8b8917882a9155b8113ea701595c23d265762b44ee999d4575f471be6c4d047d` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py`（S2 原字节） | `fdc48987c27b0a3e4c2ea173dee1a426799c4bd6d54d8cb331f77a79659f193f` |
| `tests/application/test_host_store_v3_reply_outbox_reads.py` | `edf3a2b8e357d37919ee775c97ae767fdab3513cd21465867c191639b915a7b0` |
| `tests/application/test_host_store_v3_operation_registry_reads.py` | `4d55a7f6a0d2babcdfedb3febbbd4c41cb0a4a5e1f899cbaf5a50d4dff514c28` |
| `dayu/host/README.md` | `633f2772499c2ca53aab231a90360eaca26834fa1c95486b6d7e1df76b1cff14` |
| `tests/README.md` | `56d9320f5946908c945cf1a9312d3f422ace60b54ad084a628ff156952929ae6` |

相对 S2，契约模块的唯一生产补丁追加 `REPLY_OUTBOX_READ_V1` 和 `REPLY_OUTBOX_LIST_V1`，并将缺项函数的说明改为按固定目录排序。按原文件字节复算两处替换，确认全部既有编解码代码保留。冻结的全部 44 项顺序与独立测试目录一致，已编译成员候选为 11 项，有序差集逐项精确核对为 33 项。新增目录证据从真实合成 WAL 调用两条已存在的固定入口，按原输入 ` id ` 取得与独立 oracle 完全一致的公开原包，租约在实际存储而公开包不含其值。原 S1/S2 测试函数及辅助函数 AST 逐项相等。两处 README 对本候选的组件和测试命令作最小修订。

冻结发生在测试及两套安装构建前。`s3-frozen-source-input.json` SHA-256 `02b70304cdcf7b61d747e7b32ca19558f4cffac3362c6d3c5801c75e7554724c`，单模块补丁 SHA-256 `ea9ce33af002352b9c063b212b9ae95d834ebe17b0de819a8e7e25e02bad27d0`。最终复核原五件的完整物理元数据与各自 SHA-256，按冻结 manifest 核原 90 项 SQL 资产。源主文件仍为 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。

## 指定候选回归

| 环境与范围 | 通过 | 失败或跳过 |
| --- | ---: | ---: |
| Darwin Outbox 107 wire、45 native、1 registration | 153 | 0 |
| Darwin 原 receipt history owner | 83 | 0 |
| Darwin Registry 86、Observation 59、RUN 45、Static Activation 35 | 225 | 0 |
| Darwin 原 Outbox Store 33、Host 2、Service 3、Web 14 | 52 | 0 |
| Darwin Engine / Investment 架构检查 | 280 | 0 |
| Linux 本候选目录、两条真实入口、三种编码顺序和只读租约边界 | 6 | 0 |

Darwin 合计 793 项。为遵守原早期私有 umask 夹具，各组在独立进程运行，Web 集成使用单独进程。Linux 为现有 Colima 的任务专有容器，实际 UID 1000、Python 3.12.13、SQLite 3.46.1，冻结源码只读挂载，复用原 27 项固定依赖安装到容器私有 venv。Linux pytest 与外层容器进程均退出 0，任务容器 `cc5747598359afe26a0ba339b9fbe2901cef33c30462156b5d3cb0af88d2c345` 已删除并按原 ID 复核。S2 的 97 项 Linux 证据另行保留，本切片 Linux 计数仅含当前候选实际 6 项。

Ruff、固定解释器 Pyright 和 `git diff --check` 均退出 0。目录赋值已执行，两处生产文本变更分别为原赋值内的 tuple 元素与 docstring，没有新增独立可执行语句。新登记测试新增语句 13/13，原目录测试变更语句 7/7。完整契约模块 1,475/1,696，完整 handler 2,255/3,199。本地原日志、XML、逐模块覆盖率及新候选的完整有序差集见[本地验证索引](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/s3-local-validation.json)，SHA-256 `aa5a18182992c405ddc75aa37582e0d0f9fdf0b95223a527ba2a4fae6a3681a0`。

    PY=/Users/wsk/workspace/dayu-agent/.venv/bin/python
    VENV=/Users/wsk/workspace/dayu-agent/.venv/bin
    APP=tests/application
    CONTRACT=dayu/host/host_store_v3_operation_contracts.py
    HANDLER=dayu/packaging/host_store_v3/runtime_broker_handlers.py
    TEST="$APP/test_host_store_v3_reply_outbox_reads.py"
    REGISTRY="$APP/test_host_store_v3_operation_registry_reads.py"
    "$PY" -m pytest -q "$TEST"
    "$PY" -m pytest -q "$APP/test_host_store_v3_receipt_history_owner.py"
    "$PY" -m pytest -q "$REGISTRY" "$APP/test_host_store_v3_observation_reads.py" \
      "$APP/test_host_store_v3_run_observation.py" "$APP/test_host_store_v3_static_activation_registry.py"
    "$PY" -m pytest -q "$APP/test_reply_outbox_store.py" "$APP/test_host_reply_outbox.py" \
      "$APP/test_reply_delivery_service.py" "$APP/test_reply_outbox_web_integration.py"
    "$PY" -m pytest -q tests/engine/test_architecture_boundaries.py tests/investment/test_architecture_boundaries.py
    "$VENV/ruff" check "$CONTRACT" "$HANDLER" "$TEST" "$REGISTRY"
    "$VENV/pyright" --pythonpath "$PY" "$CONTRACT" "$HANDLER" "$TEST" "$REGISTRY"
    git diff --check

## 双实际安装验证

总控在两个独立的 S2 Git archive 上应用一个冻结的目录模块覆盖和两处冻结 README，再按固定解释器及同一 `SOURCE_DATE_EPOCH` 实际打包和安装。精确构建清单 SHA-256 `2f05a841ff0b564d284694d1009e7d9b13f7e3246c92a164fa73a4d01f77e268`。初版构建脚本在打包前由目录白名单拦下包内 README 路径，后由外置脚本 `cf98e191d6565c77f2bf2a97c4c979e552e7492084f29ff2335e9813ed55f44e` 显式冻结文档覆盖后运行，代码候选没有改变。

两套实物 wheel 全字节一致，SHA-256 `845378b3316674e537e41f926b268c29a1cf301a1e51e391e7e2ba26a1e14f3b`。两个实际安装根分别为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/wheel-check-s3/build-1/installed` 和 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/wheel-check-s3/build-2/installed`。两根实测 D10 均为 `8bdf4f4f4d5eb511b6dcefcb67d45879b6bc6420e53e0ba904ffdab8ab6f400b`，相对本单元编译基线 `c949e619e8ec7e86006048a97b6d8ae58edbf92f` 只有叶 3 与 5 变化。各根复核实际十叶、十项独立篡改拒绝、两套安装模板向量。两个安装根的九个模块实物与候选源码一致，43 项依赖元数据 SHA-256 保持 `3cba21316a837486d8104cedc3350c7290d94f8f446d4dc6bba58560353517b4`。

| 物理构建证据 | SHA-256 |
| --- | --- |
| `wheel-check-s3/source-freeze.json` | `74da7bc8058c630edbab6d4dd59f24da8c28be79422ac7219664fc178092893b` |
| `wheel-check-s3/validation-receipt.json` | `6fe540c0a89c3d8a653937de3ad47a47bd7af5e45b2d7368b86f365424077130` |
| `wheel-check-s3/current-metadata-readback.json` | `776df3f0f63fe3f45572357811151851156398a257b7844f21000f951029437e` |
| `wheel-check-s3/installed-source-readback.json` | `c6d217dba827bc8423858fd56fd26772892c4a577a6613910b71835eb8de484c` |

独立 V4 验收在两个安装根各运行 7 项，均退出 0。每根的新解释器在隔离且不加载 site 的模式下使用预置第三方依赖，实际 142 个已加载 Dayu 模块和包路径均归属指定安装根，六个要求模块逐项对哈希。合成夹具由源侧生产，实际查询只从安装副本加载。两根分别核同一个 44/11/33 有序目录、六组字面量、三种 SQLite 编码、两个工作区路由、双入口、租约隔离、坏输入拒绝、物理错误优先、同事务 W19/业务行交错，以及真实首段 PREPARE 后的本地 ROTATING 观察。独立测试脚本 SHA-256 `deb1e5bd739c9c631f761b86cf496396064d902b5e6ac554057a3343732a7d76`。

每根独立启动 42 个实际读取进程并观察到 39 个原生 inspector PID。两根实物均复核以下模块字节。

| 模块路径 | 两根相同 SHA-256 |
| --- | --- |
| `dayu/host/host_store_v3_operation_contracts.py` | `8b8917882a9155b8113ea701595c23d265762b44ee999d4575f471be6c4d047d` |
| `dayu/host/host_store_v3_quiescence.py` | `72ece94cf734c8d4a84a99797580913588e86af0e9eef74f73f8b393860207c4` |
| `dayu/packaging/host_store_v3/_receipt_history_fd_worker.py` | `f059f4e24863e2314c28d1841a82b981723066f4fe7bdf42852f724dc8b5219e` |
| `dayu/packaging/host_store_v3/_receipt_history_files.py` | `b19ba3e5a1107d7aeb0f371b42958c49d0781366b3c637de8ad3664f3ac50b85` |
| `dayu/packaging/host_store_v3/receipt_archive.py` | `d82b2a67a7b0d89cf1e06e9296ddff6fa386364d08b7a0fd86346ebcd4dd1975` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `fdc48987c27b0a3e4c2ea173dee1a426799c4bd6d54d8cb331f77a79659f193f` |

安装 proof 按 `qa/s3-installed-build-{1,2}` 双目录保存。下表标签对应各自的 `outbox-installed-s3-build-<根>-<标签>.json`。合并索引核全部独立子产物、进程和来源路径，SHA-256 `8276c2041155219d1d143c457e846c9c05fc0a8429c30835b97f16d3dffd4c66`。 [双安装独立索引](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/qa/s3-installed-dual-receipt.json)

| 原生证据标签 | 安装根 1 SHA-256 | 安装根 2 SHA-256 |
| --- | --- | --- |
| registry | `0befa91dcded9d60d564ea4dcefc267caffa52b455a76629379bb03d72260680` | `bf367980ae9041039912d235a4fd9a6fde07ff8600c7d0648e28c741d714db2e` |
| UTF-8 | `73cde591d60ac53e4ef34ff0dc1cc27d4f1e413916f3bd525f30af11bdd908fa` | `9bf44e58af879c7265b2b80148a8ea7b1c27809b330b1e61ac3e3373c67ccce5` |
| UTF-16le | `01a9fa8757fac796e0c0699bd1866da8bd66db1ff1a47e1c9f42840a0a4ba1d8` | `bdb519b429a2ce4738ce23beaaaa9f3fa22fc98a80ef1683ec9b2f78df962d3d` |
| UTF-16be | `1b3761a81cd745d5c91ab395e4b1f2e6b9fb06f25d6887d15063df98a06e9227` | `d4e57ad6d258dea6d42c0426e7f460ce21021e6e487df5b436540ec327334805` |
| atomic | `4794de738beb0390c5f5cb8f1e948d11a827afba555b093acd3523972016a73a` | `6d9dd944ed2e82925a42b4e6507606b58c6a20a8adaf43d26beffdb150d93dc8` |
| priority | `5f8ad945069476f91eb35e233479909c254f9c0cf6c9a57afbfef6ea1b315f21` | `c02e5a754a3007c554e05c563cb2fd1b4164896f0993dceed1b610a06fbfae9c` |
| rotating | `63d73eff2a692c628f8f52d242f330a4ef521d386c1dc3b14efeaa1ccae6ca1a` | `2d7d5bfd3157f5f06002b759d8eabbbab2bd2e25c8010797843415c59a920667` |

| 安装根 | pytest.log SHA-256 | pytest.xml SHA-256 |
| --- | --- | --- |
| 1 | `845ce91e962189bc26f0972b6684aa61619eb2739d697dfe9aae17efe16b887a` | `b02a9c1caf44ec8e7216a2d56a13154671fdb4944d3207874c0a6eb04742ba9d` |
| 2 | `00a15b18d5c3b055dbc4b5748403e392a980ddc2a3ce154df5d58fe76f162644` | `aac37a9e667f4522e5bdb0747e19dac7b1f19c85db232a3c06efac9e47e6aced` |

本轮验证支持候选 11 项私有读取组件可在实际安装副本中运行，正常 broker 的启动状态仍为 `NOT_ACTIVATED`。普通 dispatcher、实际安装主体的 peer 认证与运行授权由后续运行 owner 验收，操作目录剩余的 33 项继续按固定顺序报告。
