# Host Store V3 回复发件箱读取 S2 实施记录

按独审通过的 R2 实现两个固定原生读取组件。当前候选等待 S2 独立代码评审。S1 基线提交 `b9cd17a0292bc0223ba5cf1716347ce8db04b293`，tree `653bff0db57f10b86c70dd1531d585b044698fc1`。计划 SHA-256 `890dd2ff077fb19106df65e19a5791465c2e97ba808a3e230afa27c8cb4b5dc9`，原计划独审 SHA-256 `0ccefcdee40449b23c015a35a5fec35bfdbded5d1af08cd86337b272074edc3a`。

| 路径 | 本候选实际 SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `fdc48987c27b0a3e4c2ea173dee1a426799c4bd6d54d8cb331f77a79659f193f` |
| `tests/application/test_host_store_v3_reply_outbox_reads.py` | `683ad3ec580ed4dbd5ab5f275b9e2723956a56486ba6fd728eb7568458be131a` |
| S1 契约 `dayu/host/host_store_v3_operation_contracts.py` | `0f30ff3e01307c669b740f18107b45779bfcea425afe60c02402b697bc579b59` |

## 实现与原生证据

- 两个固定入口分别解码 READ 和 LIST。无效或跨操作的输入在任何 SQLite 连接打开前拒绝。合法请求从原物理 S1 owner 同时取得真实工作区、共享代际栅栏、独立 FD inspector、只读 SQLite 事务、原目录与 W19。原生验证覆盖两个不同工作区共享同 ID/key 却返回各自实体、实际先取得旧快照再由另一连接原子提交 W19 和业务行，以及真实首段 PREPARE 提交后观察到对应 ROTATING 状态的 epoch/root。工作区路由验证使用同 UID 的独立合成路径。
- READ 按原 ID 或唯一 key 的固定 BINARY 等值查询，带 `LIMIT 2` 和原值回显。原生测试验证原 `id`、` id `、` ` 可独立往返，同文本出现在两列时按选定列匹配，原唯一约束拒绝同列重复，旧仓储的 ID 修剪行为保留。
- LIST 使用同一已解析的 AND 筛选进行有界计数、窄排序和逐主键回读。排序先限列类型和原生字节长度，按原库的 `updated_at DESC, created_at DESC, delivery_id ASC` BINARY 顺序，选中坏行通过显式 witness 拒绝。SQLite UTF-8、UTF-16le 和 UTF-16be 分别与各库原排序逐项比对。排序只使用三个有界键，查询输出主键物理投影和有效性 witness，登记 scanner 逐行将安全投影交给 S1 单缓冲 encoder。三种编码的坏 TEXT 页、物化前原生超宽和物化后 UTF-8 超宽、结束态 count/lease/error 及坏 JSON 都有原生拒绝。实际 4,096 行返回完整列表，4,097 行拒绝。四条真实大行独立重算 wire 证明含全尾部的 67,108,863、67,108,864 与 67,108,865 B，超界拒绝。
- 真实 SQLite authorizer 没有观察到写操作，活事务中其他进程仍无法取得 EX 栅栏。独立进程在读取前、中、后核对实际十张表、DB 和 WAL 字节、main/WAL/SHM/代际锁 inode 及原目录项，SHM 内容单独记录。两个不同的同类型合成 lease 导出相同响应与根。实际 SQL trace 中只见 `typeof(lease_id)`，未见凭据值，两个 sentinel 均未进入响应或日志。旧 Outbox/Host/Service/Web 回归覆盖原有 claim、ACK/NACK 和 stale lease CAS。
- 域错误在活读根内仅留固定分类，完成原物理生命周期后交付。原生故障用例覆盖独立进程持 EX、缺侧车、SQLite 已关闭后移动 WAL，以及原真实 inspector FINISH 成功后跨截止。实际退出错误优先于读到的好结果和已识别的坏业务行，锁在收尾后可重新取得。

## 最终验证

| 环境与范围 | 通过 | 失败或跳过 |
| --- | ---: | ---: |
| Darwin SQLite 3.50.4，Outbox 107 wire + 45 native | 152 | 0 |
| Darwin 原 receipt history owner | 83 | 0 |
| Darwin 原读取目录 | 86 | 0 |
| Darwin 旧 Outbox 仓储、Host、Service、Web | 52 | 0 |
| Linux aarch64，SQLite 3.46.1，新增 45 native + 原物理快照 52 | 97 | 0 |

Darwin 首次将所有目标放进同一 pytest 进程，收集旧 Web 相关模块后，真正的早期私有 umask 夹具拒绝晚初始化，结果为 135 通过／238 setup errors。保留原日志和 XML。最终按四个新进程分别运行相同冻结候选，全部正常执行并退出 0。分组对源代码、权限和数据操作没有改写。Darwin coverage 合并 Outbox、History、Registry 三个有覆盖数据的任务，新增 handler 可执行语句 108/114（94.74%），完整 handler 2,086/3,199（65.21%），新旧 Outbox 测试模块 560/569（98.42%）。Ruff、固定解释器 Pyright 和 `git diff --check` 均退出 0。

    PY=/Users/wsk/workspace/dayu-agent/.venv/bin/python
    VENV=/Users/wsk/workspace/dayu-agent/.venv/bin
    APP=tests/application
    EVIDENCE=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0
    HANDLER=dayu/packaging/host_store_v3/runtime_broker_handlers.py
    TEST="$APP/test_host_store_v3_reply_outbox_reads.py"
    INCLUDE='*/runtime_broker_handlers.py,*/test_host_store_v3_reply_outbox_reads.py'
    COVERAGE_FILE="$EVIDENCE/s2-darwin-outbox.coverage" "$PY" -m coverage run --include="$INCLUDE" \
      -m pytest -q "$TEST" --junitxml "$EVIDENCE/s2-darwin-outbox.xml"
    COVERAGE_FILE="$EVIDENCE/s2-darwin-history.coverage" "$PY" -m coverage run --include="$INCLUDE" \
      -m pytest -q "$APP/test_host_store_v3_receipt_history_owner.py" --junitxml "$EVIDENCE/s2-darwin-history.xml"
    COVERAGE_FILE="$EVIDENCE/s2-darwin-registry.coverage" "$PY" -m coverage run --include="$INCLUDE" \
      -m pytest -q "$APP/test_host_store_v3_operation_registry_reads.py" --junitxml "$EVIDENCE/s2-darwin-registry.xml"
    COVERAGE_FILE="$EVIDENCE/s2-darwin-legacy.coverage" "$PY" -m coverage run --include="$INCLUDE" \
      -m pytest -q "$APP/test_reply_outbox_store.py" "$APP/test_host_reply_outbox.py" \
      "$APP/test_reply_delivery_service.py" "$APP/test_reply_outbox_web_integration.py" \
      --junitxml "$EVIDENCE/s2-darwin-legacy.xml"
    "$VENV/ruff" check "$HANDLER" "$TEST"
    "$VENV/pyright" --pythonpath "$PY" "$HANDLER" "$TEST"
    git diff --check

Linux 从准确的 S1 Git 树展开只读副本，仅覆盖本轮 handler 和测试候选；容器内实际核三个源码摘要。复用已有 Colima 上的本地镜像 `sha256:57cd7c3a7a273101a6485ba99423ee568157882804b1124b4dd04266317710de`，使用外置脚本安装原 27 个固定依赖到容器内独立 venv，`pip check` 通过后切实际 UID 1000。pytest 与外层容器执行均退出 0。任务容器 `72d257baa11dbb83d6398be8564d74998c3d33fdf61a58e55def79523e06b92e` 已自动删除，按原 ID 复核不存在。驱动、两个平台的原 pytest/XML、原合跑诊断、覆盖率、静态日志及精确 SHA-256 均索引于[本轮候选证据](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/s2-final-candidate-evidence.json)。候选证据 SHA-256 `ab23801ce8ea6e5fec77122c1affe523fc87a04db75a130a4615687ea778db31`。

实际目录仍为原 9 项，44 项要求中余 35 项。S1 wire 测试函数 AST 与原版本逐项相等。源五件原元数据和 SHA 及 90 项 SQL 资产已重新只读核对。README 对现有编译目录和旧调用入口的陈述仍准确。S3 负责候选的目录接线和两份安装结果验收，正常 broker 注入、peer 和逐租户准入继续由后续运行 owner 验收。
