# F0 P3 Linux 同次 self 元数据聚合复审

**PASS，开放 H/M/L `0/0/0`。** 已接受的提交为 `a6bcdda52a05b510e4409831e1884a428acbc50b`，tree `4d6809c62b556039b05f848d1593ae6c94ca5ad5`。与基线 `090409fffeda260740b3cd60cfdda1791f50a4c6` 比较，完整 binary diff SHA-256 为 `b9d6555e729b2836db29f7e822c8c6823042d1fecf8a5d1378f25dc94d0ac724`。仅修改已批准的 `dayu/process_liveness.py`、`tests/README.md` 与 `tests/packaging/test_host_store_v3_quiescence_process_inventory.py`。三个提交 blob、工作树文件、主机候选清单和验证回执的 SHA-256 一致。完整提交范围的 `git diff --check` 通过。

- 批准计划 SHA-256 `04350feb5118d0dc8f34c57c356625ddff7387e02f371e57293a7bcded503559`，独立代码复核 `d54f61c46e3d69de614e1672c9809ea4decd3dbe438198a14d4a718ca7891eef`，正式验证回执 `dee739ab662d6d141aba21787c517192c5457130f25dfa26f65631a41f2d810b`。独立核对回执内 21 个具名文件、原生执行器、六项原生输入与提交 blob 的 SHA，以及 root、UID/GID 65534 客体输入前后与主机运行后的校验。
- 主机 509 通过、3 项跳过。Ruff、Pyright 和 Git 检查通过。宿主与客体合并后 `dayu/process_liveness.py` 分支为 `500/590`（`84.75%`），可执行语句与分支合计 `91.84%`。原始覆盖率 JSON SHA-256 `46e667adc31281b7d285c992e4e37235c6d39809dd5bbf4d1ed28b47e6762e2a`。客体逐子进程行为由独立原生回执校验。
- 原生 Linux 6.8.0-117-generic aarch64、glibc 2.39、Python 3.12.3，回执记录 0 个宿主机挂载。UID/GID 65534、空补充组的三轮 self metadata 与覆盖率运行输出逐字节相同，SHA-256 `4294b3bae158891136423bc9d755d088b88cb46b01c60b78564fe6e0eaf2cd12`。两例为真实非 leader 同次稳定观测 `SAMPLE_ACCEPTED` 与 A 后共享 cwd 变化 `PROCESS_DRIFT`。夹具核实原始 FD 窗口、真实父与完整运行文件，两例均核对自有子进程回收和临时根删除。
- 普通、外部元数据和 raw self 的三轮与对应覆盖率输出相同。raw self 保留 `TASK_FD_TABLE_DIVERGENT` 和 `FD_DRIFT`，外部元数据保留运行文件变化、execute-only、父变化和挂载拒绝。无特权与私有挂载对照分别和对应覆盖率输出相同。独立核实留存的 24 份 stderr 均为空。
- 容器、其余 profile 和默认 Docker context 前后记录逐字节相同。实时 profile 列表和 Docker context 与收尾记录一致。已实时确认自有主机 pytest 根、临时预览目录、Colima profile `f0sm6`、Lima 实例 `colima-f0sm6` 及其附加磁盘路径均已不存在。

接受范围为隔离 Linux 中的私有 self 元数据单次 A/B，含真实父预持、完整原始 task/FD 见证、双轮运行文件内容和单一末链。公共 R1、argv 和 P4 继续沿各自合同验收。
