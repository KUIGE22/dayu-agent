# 回复发件箱 aggregate M1 修复记录

M1 已修复，等待 aggregate 独立复审。原始评审 `code-review-20261122-023056.md` SHA-256 `b668bbef6fee6b7ff0e94dfd7dff7bcf3e5dcc4d960426281f98cae05bfdcb54` 对应初始候选 H/M/L 0/1/0。修订 `plan-amendment-20261122-host-reply-outbox-aggregate-m1.md` SHA-256 `0191c5ddd179d865803e4ea3d2bbabca26c998858b9d1fe03f467be96005b17b` 已经独立审查，审查 SHA-256 `bc8c3c982d6a15f2394036964320f8108ec2c2f2af066a32b5a6d3a9d410c8b8`、H/M/L 0/0/0。S3 基线 `518981dc2199efa3f225d544b237becca8cd1daa`，tree `a69306bffd65a743afed5d1ce7f5e79afc8b54c5`。原 17／48 MiB 物理内存反例、原始阶段测试及审查收据保留。

| 路径 | 修复候选 SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `c0669facb431ede91fd3d92034db0fd56b4f409771a462df95543d25d8bae5ee` |
| `tests/application/test_host_store_v3_reply_outbox_reads.py` | `0218b4a30b1d955fcc42fcf66164fd13f79b9817c41db2acac4f6f7e06510a21` |
| S3 固定合同 `dayu/host/host_store_v3_operation_contracts.py` | `8b8917882a9155b8113ea701595c23d265762b44ee999d4575f471be6c4d047d` |

## 实现与资源修复

实际生成的 SQL 在原连接限额下取得选中物理 rowid、公开 TEXT 的类型、原整数计数与 `typeof(lease_id)`。对每个公开字段，原登记游标按真实 signed 64-bit rowid 只运行一条固定单列 CAST 查询；仅此查询期间使用较小的字段原生限额，并在后续读之前恢复和复核原 SQLite 限额。只有在字段 cap 内的实际原 bytes 交给原严格解码。SQLite 在原环境限额更低时的失败沿物理层传播，字段超宽走原 `SCHEMA_DRIFT`。真实 SQLite 授权错误及限额恢复失败的物理诊断优先，原读根清理后才交付。三种 SQLite 编码使用同一代码路径。

LIST 在同一个 read snapshot 和原筛选参数中完成计数、三个实际排序列的逐字段边界预检和原生 BINARY 排序。同一选集的任一坏排序列使整次读取拒绝，SQLite 尚未执行排序语句。排序按原两时间和 ID 的语义交付原物理 rowid，逐行按相同筛选回读公开字段与同一 W19。正文和 metadata 只各读取一次，不进入排序器。租约只取原存储类型。原业务 wire、登记、旧共享 helper 及 S1 owner 前缀逐字节复核，修改落在 Outbox 对应尾部。旧测试函数仅两处受影响的物理 trace 和宽度见证断言有调整，原 wire、目录、README、冻结主源五件和原 90 项 SQL 资产再次核对。

旧 Python 3.11.2 的 Blob 入口在合法大 rowid 上发生 32 位转换溢出。仅依赖 SQLite 3.43 后的字节长度函数也会排除实际旧引擎。当前采用已在 SQLite 3.40.1 验证的同一固定单列实现，保留所有 signed 64-bit rowid 和既有 Python 支持范围。 [SQLite 3.43 发布记录](https://www.sqlite.org/releaselog/3_43_0.html)

## 实际宽度证据

正式旧候选的 READ 在 17／48 MiB 合成正文中提前物化原字段，峰值增量随尺寸上升。修复后实际同源 entrypoint 探针为每种源独立启动新读取进程，并用另一进程持久写入确认具体原生宽度。以下为 Darwin 3.50.4 plain 读进程的原始峰值增量，以字节计。九种超宽源均拒绝且无 wire；对应原生 trace 为固定单列取数的 `SQLITE_TOOBIG`，三种超宽排序键无排序语句，原限额在正常关闭前恢复。

| 实际读取 | 合成源宽度 | 初始候选峰值增量 | 修复候选峰值增量 |
| --- | ---: | ---: | ---: |
| READ 正文 | 17 MiB | 19,087,360 | 1,212,416 |
| READ 正文 | 48 MiB | 51,593,216 | 1,212,416 |
| LIST 正文 | 17 MiB | — | 3,719,168 |
| LIST 正文 | 48 MiB | — | 3,653,632 |
| READ metadata | 48 MiB | — | 1,212,416 |
| LIST metadata | 48 MiB | — | 1,228,800 |
| LIST created_at | 48 MiB | — | 3,670,016 |
| LIST updated_at | 48 MiB | — | 1,294,336 |
| LIST delivery_id | 48 MiB | — | 3,637,248 |

原反例 JSON SHA-256 `c0cdc104469431cc461cef7b845530ca0055d29d21877a58f62072e56135241d`。新逐 case 原生证据 SHA-256 `704f0e6d3d6efb699b7f318a88bbf6a25d68802b9080b40a9afb888ea29d5686`，脚本 `787e1beb7606debb3605af1b3269284e273ee42e60ef9b2b834422c30661f936`。 [原生峰值与 SQL trace](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/qa/aggregate-outbox-sql-width-probe-fixed-darwin.json)

## 实际回归、静态与真安装

| 环境与范围 | 通过 | 失败或跳过 |
| --- | ---: | ---: |
| Darwin 固定候选 Outbox 107 wire、56 native、1 registration | 164 | 0 |
| Darwin 历史读根 83、登记 86 | 169 | 0 |
| Darwin 原旧仓储/Host/Service/Web 52 | 52 | 0 |
| Linux Python 3.12.13／SQLite 3.46.1，56 native、1 registration | 57 | 0 |
| Linux Python 3.11.2／SQLite 3.40.1，针对性原生回归 | 30 | 0 |
| 两个实际安装副本，各 7 项独立原生验收 | 7 + 7 | 0 |

385 项 Darwin、57 项现代 Linux 是本次实际固定候选测试，未把初始 S3 793 项或现代 Linux 重复独立流程计入。现代 Linux 使用现有 Colima 任务专有容器、实际 UID 1000 和原 27 项固定测试依赖，pytest 与容器外层均退出 0，owned 容器 `90e1d3764fd025b0579501cc1abf0f8b6cfeaf0e51a3320548513315ded3fb6d` 已删除并按原 ID 复核。第一次 Darwin 针对性运行把活并行语句的原始 bind 占位误当作必须已展开，原失败日志保留；测试改为接受真实 trace 的两种形式并至少核直接读中的实际展开，生产代码同一 SHA。最终套件全过。

Ruff、固定解释器 Pyright 和 `git diff --check` 实际退出 0。Outbox 选测中改动 handler 语句覆盖 73/75（97.33%），新改测试语句 133/133；整文件分别 1,553/3,236、693/702。真实回归覆盖同一行两个合法 16 MiB 列，三个编码的 signed rowid 最小值/零/最大值和 NUL/非 BMP，物理与 UTF-8 两级上界、同一 selected set sort gate、17／48 MiB 外取证、原快照与错误优先、真实 claim/ACK/NACK 与过期 lease。 [本地测试 XML、原日志、覆盖与五件／90 资产读回](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/aggregate-m1-local-validation.json)

    PY=/Users/wsk/workspace/dayu-agent/.venv/bin/python
    VENV=/Users/wsk/workspace/dayu-agent/.venv/bin
    APP=tests/application
    HANDLER=dayu/packaging/host_store_v3/runtime_broker_handlers.py
    TEST="$APP/test_host_store_v3_reply_outbox_reads.py"
    "$PY" -m pytest -q "$TEST"
    "$PY" -m pytest -q "$APP/test_host_store_v3_receipt_history_owner.py" "$APP/test_host_store_v3_operation_registry_reads.py"
    "$PY" -m pytest -q "$APP/test_reply_outbox_store.py" "$APP/test_host_reply_outbox.py" \
      "$APP/test_reply_delivery_service.py" "$APP/test_reply_outbox_web_integration.py"
    "$VENV/ruff" check "$HANDLER" "$TEST"
    "$VENV/pyright" --pythonpath "$PY" "$HANDLER" "$TEST"
    git diff --check

新构建以已接受 S3 Git 基线加唯一实际 handler 覆盖开展，正式构建输入清单 `fe0778ada5bea5e4636e6cf7df4568a6e1f40a00fc750811a7e3fec9a0c5e710`。两个实际 wheel 全字节一致，SHA-256 `79912c5287d071f216f2e5bc0f5202dfc3673ce005055f7798b7d3e33c6a065e`。两处新安装实测 D10 `0bed8879f666047b2e7626b638a62bc2c17b6e50b650e5cac4b24a0bb41cca40`，相对于初次 S3 实物只有 handler 叶 5 变化。九个源码模块逐一匹配实际两个安装目录，43 项依赖元数据仍为 `3cba21316a837486d8104cedc3350c7290d94f8f446d4dc6bba58560353517b4` 并保留 Python ≥3.11。每根 7 项实际原生验收通过，原安装 proof 另存。 [新双安装、原始收据与来源](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/qa/aggregate-m1-installed-dual-receipt.json)

| 安装证据 | SHA-256 |
| --- | --- |
| `wheel-check-aggregate-m1/validation-receipt.json` | `1c0c3407c908afd30d9763379272403b55e41ded5cd9d4580c93295b9872f541` |
| `wheel-check-aggregate-m1/installed-source-readback.json` | `feac69dab0f0ad9bdb92d73198e17ac545fb08a2a015e378b31b2cffe47d0703` |
| `wheel-check-aggregate-m1/current-metadata-readback.json` | `59c829d4e32af63f1cca2e0b920dc4bce230b2afe15c2e6a6fa1471d5401c996` |
| `qa/aggregate-m1-installed-dual-receipt.json` | `3afc656c2e1c7789ec4fa4add15e539fc8a39222926e4ef551da5d453823998e` |

## 旧版独立复验与清理

旧 Linux 独立复验在任务容器内使用 Python 3.11.2／SQLite 3.40.1、UID 1000、无绑定挂载、无网络，实际产品 pytest 30 项在 9.89 秒通过。首次旧版与另一次独立现代版的复制夹具是目录 0775、worker 0664，原物理检查在执行 Outbox SQL 之前拒绝。旧版重试只在任务容器的 staging 中改为 0755／0644，再逐项复核同一源码 SHA-256。旧版重试的宿主 zsh wrapper 随后因尝试写只读保留变量退出 1，原 XML 和同一 Docker exec 的退出 0 证明实际 pytest 已成功。旧版与该独立现代尝试的两个任务容器均已移除。现代有效覆盖以作者独立的 57 项为准。

| 原始证据 | SHA-256 |
| --- | --- |
| 本地 `aggregate-m1-local-validation.json` | `d285eb7594b435dfe9281a9d6455b31be1ace7173e32365d3c51c0acaf670548` |
| 独立原生专项复验记录 | `8add809691a12db0e03f34b0b1c12d301e727f3d15cbd3891e470fcda7d27c1b` |
| 旧版容器 staging 权限前后与源码复核 | `d7bc2c7dfc4225dc92b6cc62d884862063319a3886072f7ea15140f576fcf45a` |
| 旧版原 pytest 重试日志 | `34c05e2ed64ec87b2a8a3259c7b6c9cdfe0c159910c6264a3ca4159931b5f92d` |
| 旧版原 pytest XML | `09edf3307fbe0fdea2a620b4897f275d74a5ce4efcce024ce686e68c8090915d` |
| 旧版 Docker exec 退出码与 wrapper 诊断 | `bbab6463c6f9501c9d9003d133632918c59439ea123b2589816b37a6c1e66cb4` |
| 独立原生读回校验 | `8c4f30ae31c27ad19cafca2dc94ed0d75bc5a5b3498cc29f0e6ca0b2f9c0ed33` |
| 独立任务容器移除后读回 | `a5b04c63dea26c2446200a750bb1e1262fad21981f130c81cf2de8c8769f8899` |

独立专项在完全相同基线与 fix 覆盖下也复跑七种真实前后资源对照，复核原生限长拒绝、租约类型投影和连接初始／关闭上限相同。 [独立专项原始证据](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/qa/m1-product-independent-c066/aggregate-m1-independent-product-rereview.md)

本记录覆盖 M1 的两个私有 Outbox 读取组件。已编译私有目录仍为 11 项，按原顺序报告剩余 33 项，P0 仍为 `NOT_ACTIVATED`。正常 broker dispatcher、实际 peer／逐租户授权，以及投资 Agent 的整条业务链仍需各自的原生验收。
