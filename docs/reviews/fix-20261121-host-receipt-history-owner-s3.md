# Host Store V3 回执历史 S3 验收修复

绑定独立审查 ccb672dbf31486e2eceef39f97d7dc1f1f79c261e0478e332126659b25dfbffd 的 M1、M2。保留首版实施记录 c9692561e3d05fefebcd1794f0abbe663c375b3ce2c726a766e4952042708fe4，及首版测试 SHA-256 66cf99590e39f26a2519c19205e0709c08725ff8705b9719b741d45783857666。S2 生产基线 e5c7b425901c92f1e5f34e8812b62b9a432d5fb0 / 56024ed2584ee47fdd224769239ec38a5d9cb09c，最终工作树的生产目录 diff 为空。

| 最终验证源 | SHA-256 |
| --- | --- |
| tests/application/test_host_store_v3_receipt_history_owner_oracle.py | d4a760894eab088642cccaec8aa4fdd2289b13c7baf38e5be3fbc5fb2432ba47 |
| tests/README.md | edeeb439fc55f20ea63599b86deddf70e5c71a83ead1208227aac3b2d4ee15c1 |

- M1。在真实 broker 子进程已报告有效读根并等待正常退出时，复用独立 SQLite 只读连接的全十表、SQLite 目录和 user_version 检查。前、持有中、结束后三次原始行值完全相同。独立原字节观测仍覆盖主库、非空 WAL 和所有已知归档、锁实物。
- M2。比较实际归档目录和 SQLite 父目录的全部目录项名称。两个真实平台的三次观测均为归档目录 4 项、数据库父目录 5 项，序列完全相同。这覆盖实际新建文件、锁或 pending 留在两个被测目录中的情况。分别记录易失 SHM 的实际三次结果，两平台各自本次样本的内容 SHA 相同。
- 平台测试准备。初版 Linux 在测试体之前被原规范文件权限拒绝，pytest 与外层实际退出 1；当时未加载原 S2 工厂的私有 umask 测试前置。保留原日志 SHA-256 c01814d230088a768546d5bf1bc119a193c02e51b5765a27099ffc68cefa2e6e。原启动命令 SHA-256 83515ddccfb40b15309a73784ee51789b95694e17814efdedb89179fcf0308d1，主测试失败后未执行可选提取命令；同容器只读收集进程无原生结果，实际退出 137。初版容器 7c997125d70e 已移除。最终测试复用原 _startup_authority autouse 工厂，实际主库权限校验沿用原生产代码。

## 最终实际验证

- Darwin 原生测试 1/1，0.84s，实际退出 0；日志 SHA-256 0533f4c98c1abdbc9db2a52deb9e5f9e00271cf2b7227a8760bf17f6373ccd8e，XML cca51ccbae600ef38632c4bf3f492602db52b82340b930814a9638339ca9af96，独立实物 JSON 73f7d625b2f17d2dfd9c770355d5cea6b44de973940d64ed9ef3074e5b87a9fe。
- Linux 原生测试 1/1，1.45s，pytest 明示退出 0，外层实际退出 0。实测 UID 1000、CPython 3.12.13、SQLite 3.46.1。工作树接受字节与单个新用例只读挂载，复用既有本地镜像和原 27 个锁定 QA wheel 版本。候选文件的 SHA 在容器内核对，运行脚本的 SHA 从只读挂载源测得。pip check 通过。运行脚本 SHA-256 a10e66ffa67f2db60c2997411d0a6b39e7b10bcabc8b222ed1668fe5943c89e2、7d3bbe16565813e53ebb06f75693ec811d309ed8e60a1cfd27e8bb360d0bbe6a。原始日志 bf34232c0e473957b056e5d69face83ce04e5492d48c9df6d9411940df00ce08，提取的原始 XML aea4c4c19d78ec5dae32fc671b0e714cbf5386bdcee15a5e7c534835c3322bd1，实物 JSON 9c20426c6f911ceea6c964a43666ba7394d46d94034f62bf9396181ca0b3ad0f。任务容器 27a39b2191e9 已移除。
- 两平台真实复算两个原封档中的四个数组域、三类逐条规范索引、原段根和 P15。维持原 W19、LIVE106、全部十表与非空 WAL 的原生字节证据。显式 Pyright 零错误、警告和提示，Ruff 与 Git diff 检查通过。原资料五件实物与 90 项原资产的两类直接复验证据 31d8b8240973d3b1b6477dbc3aebb085fbd16f210648d25ff3549b07afd6a5fe，已安装 S2 的综合证据 1863006a5ec343b875d0ee93e400aef1148cbc478bd9248c3142ad070fef9646。后续生产运行装配需要独立验收。

本测试使用合成数据和本地 SQLite。正常启用、另外六个读入口、真实后续段 PREPARE/FINALIZE 写入者和 PostgreSQL 业务路径仍需另行验证。当前私有读取现场没有连接或核对 PostgreSQL，Python 子进程的 socket 审计范围见首版验收记录。
