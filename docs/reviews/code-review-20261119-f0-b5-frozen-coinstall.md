# F0/B5 冻结合装聚合复审

**PASS，开放 H/M/L `0/0/0`。** 冻结合装提交 `eaed138727b0ec805384498b9cde7a7155f50ea8`，tree `adc7eed630e825c4e9a273878b9941cab66db6e9`。两父依次为 F0 `0b7c519114d21de1bbe3c440cb0fc050c1621293` 和 B5 `53e7631c92f42efc0631106d94dabfcdaf90746c`。从共同祖先 `d45daa49d867885239e2f967f408b056dc2ec602` 核对完整 binary diff SHA-256 `e042817c58b7ee0eba6986eb70385ce827db4a51ee7abfc3df5f2e0c1e67dd8c`，`git diff --check` 通过。

- F0 相对共同祖先修改 12 路径，B5 修改 48 路径，合装为 59 路径。除了共同编辑的 `tests/README.md`，逐路径内容与模式严格对应各自来源。README 逐字节等于 B5 原内容加 F0 独有尾段。四个原 O44/O15 运行文件、`pyproject.toml` 和 `uv.lock` 经三方核验相同。运行候选在写入本报告前的工作树状态为空。
- 正式验证回执 SHA-256 `132118388467ed11721cd8a0c53dd5d3039c6402f904eaab807e6d89f73f37db`，独立核对其中 104 项具名文件。主机 509 通过、3 项平台跳过，Ruff、Pyright 和 Git 检查通过。`dayu/process_liveness.py` 合并分支 `500/590`（`84.75%`）。隔离 Linux 无宿主挂载，六个原生模式均通过。普通、外部元数据、raw self 和 self metadata 各三轮结果一致，且与对应的覆盖率运行一致。两项附加模式也与覆盖率运行一致。20 份原生 stderr 为空，root 和无特权输入在客体前后及宿主运行后均与冻结提交一致。
- 隔离 PostgreSQL 16.14 共 27 项通过、零跳过。四个原运行文件 24 项覆盖 ECONOMIC 前驱拒绝、LOT 和 CASH/QUANTITY RESERVATION 的首次与重放锚、真实完整父链、Q15 CAS 前的 O44 顺序及原 O15 提交确认恢复。另一个 P09 用例从原应用执行入口真实提交后关闭首后端，通过不同物理后端恢复外层 ACK，并保留原账本。镜像摘要和原 P1、original395 归档摘要已核对。
- B5 原用例在其专用库核实原 BUY `SETTLED`、同批 `ACTUAL/MATCHED`、同一简报以及签发和应用分别丢失 ACK 后的独立物理连接恢复。原研究 CLI bridge 用例在它自身的专用库证明混排留存、后装 deadline owner 与只读后端对原历史的核对。旧 bridge 体及其选定路径的安装决策保持等价。当前回执绑定同一个冻结检出中的这些独立合成场景，研究 CLI 创建的单一物理库中完成 `SETTLED/ACTUAL` 与原签名的联合见证由后续专用用例覆盖。
- 容器、网络、数据卷、其他 profile 和默认 Docker context 的前后记录逐字节一致。实时列表与收尾记录一致，自有 `f0b56` profile、Lima 实例、附加磁盘和宿主 pytest 临时根已不存在。44 项覆盖率依赖在运行前后的哈希均相同。
