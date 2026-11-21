# Host Store V3 回执历史 S3 独立复审

**通过 · 开放 H/M/L 0/0/0**

本次复审只覆盖 S3 独立验收代码。生产基线保持 S2 提交 `e5c7b425901c92f1e5f34e8812b62b9a432d5fb0`、树 `56024ed2584ee47fdd224769239ec38a5d9cb09c`。已读取并核对初审 `ccb672dbf31486e2eceef39f97d7dc1f1f79c261e0478e332126659b25dfbffd`、首版实施 `c9692561e3d05fefebcd1794f0abbe663c375b3ce2c726a766e4952042708fe4` 和最终修复 `169d2434bd361c7cac7d62d7618c60e4b458240a01e406447bb84f252fcd2717`。最终用例 `tests/application/test_host_store_v3_receipt_history_owner_oracle.py` SHA `d4a760894eab088642cccaec8aa4fdd2289b13c7baf38e5be3fbc5fb2432ba47`，说明 `tests/README.md` SHA `edeeb439fc55f20ea63599b86deddf70e5c71a83ead1208227aac3b2d4ee15c1`。Git 生产文件及原 fixtures 无差异。

## 原问题结论

- **M1 关闭。** 子进程进入真实私有历史 owner 后发出 `validated` 并保持读根。收到标记后、主测试发送 `finish` 前，L424–425 通过另一个 SQLite `mode=ro`、`query_only=ON` 的真实事务读取并断言全部十表、数据库目录和 user_version 与初始快照一致。L441–442 再核正常关闭后快照。三次比较包括原 W19、P15、live106 的确切值。main/WAL raw FD 仍由不连接 SQLite 的独立进程持有，易失 SHM 保持单列。
- **M2 关闭。** L412–413 获取归档目录实际成员与 SQLite 父目录实际成员。L428–430 在同一活动期枚举并对照名称全集，L444–446 在已正常退出后重复。Darwin 与 Linux 原生 JSON 的三个窗口均观测到对应 4 和 5 个目录项，前、中、后名称完全相等，其中有两档与两把段锁。原文件 hash 和稳定属性仍独立三次核验。该断言覆盖两个观测点中残留的新文件、段锁、pending 或其他目录项。
- **测试前置校准。** 初版 Linux 在测试体执行前以 `PATH_COMPONENT_MODE_INVALID` 拒绝，pytest 与外层实际退出 1，日志 SHA `c01814d230088a768546d5bf1bc119a193c02e51b5765a27099ffc68cefa2e6e`。未生成原生 JSON。同容器独立收集退出 137，保留失败记录。最终 L23 引用原 S2 的同一个 autouse fixture，实际调用原单线程启动权限工厂设置私有 `0077` umask，退出恢复旧值。原生产权限检查、归档输入和持有协议均沿用相同代码。

## 独立与平台证据

- 独立 Darwin 同一候选在实际环境默认 umask `022` 启动，1/1 通过（0.80 秒，退出 0）。`workspace/tmp/host-receipt-history-native.47gv_nrx/qa/s3-independent-rereview-d4a.log` SHA `d9bca57067f9494c3fbc5b41dab2e4f1b771e1189e4e8b30f3d6d4539d728cd2`，其 `s3-independent-rereview-d4a-temp/test_host_store_v3_receipt_his0/s3-independent-native-readback.json` SHA `1cb985a10e111537cdf743b5416620da77a73d2a63699e2aa4b8c7d2cfea69d4`。核到两段真实 SEALED 的 8 个原数组根、P15 2 行、live106 3 行、W19 单行、十表三窗口完全相同及两目录全集不变。
- 核对作者 Darwin 1/1（0.84 秒）原日志 `0533f4c98c1abdbc9db2a52deb9e5f9e00271cf2b7227a8760bf17f6373ccd8e` 及 JSON `73f7d625b2f17d2dfd9c770355d5cea6b44de973940d64ed9ef3074e5b87a9fe`。Linux 实际 UID 1000、Python 3.12.13、SQLite 3.46.1，1/1（1.45 秒），pytest 与外层实际退出 0；日志 `bf34232c0e473957b056e5d69face83ce04e5492d48c9df6d9411940df00ce08`、原 XML `aea4c4c19d78ec5dae32fc671b0e714cbf5386bdcee15a5e7c534835c3322bd1`、JSON `9c20426c6f911ceea6c964a43666ba7394d46d94034f62bf9396181ca0b3ad0f`。已独立读回 Linux 原 JSON 确认同样的三窗口目录集合及完整行值断言，实际 main 335872 B、WAL 4152 B。运行方报告两次任务容器均已清理，Pyright 零诊断、Ruff 及 diff 检查通过。
- 原资料五件实物和原 90 项资产的实际读回沿用 `s3-original-source-asset-readback.json` SHA `31d8b8240973d3b1b6477dbc3aebb085fbd16f210648d25ff3549b07afd6a5fe`，已核其五件与三根 90 项证据。已接收 S2 的 1497 项 Darwin、58 项 Linux、18 项独立矩阵及两个实际 wheel 运行证据保留其基线与原边界。本次只验收 S3 测试。

本次使用实际本地 SQLite、实际文件及合成数据。独立 broker 子进程的 Python socket 审计保持，仅覆盖此本地路径。本次未连接、观察或核对 PostgreSQL。编译读取仍为 9，余 6 个正常入口、真实后续段写者、装配与运行许可按原目标另行验收。
