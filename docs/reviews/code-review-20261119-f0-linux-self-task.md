# F0 P3 Linux self task/FD 聚合复审

**PASS，开放 H/M/L `0/0/0`。** 接受提交 `e5e00b0e0c8ac7954924463b7c27e39a2d472343`，tree `ee6199d2cbb687dce15e4f668d995aaface5643d`。从基线 `8c6766786c7d4024efe655600e6ff23afd00c0c5` 到该提交的全 binary diff SHA-256 为 `7dff685637f4ab14f91a126fe47e5225ba1d40e83858f551d29ea7fa1e44afb7`，只有三项批准路径。三个提交 blob、当前文件和验证回执中的 SHA-256 一致。提交范围的 `git diff --check` 通过。

- 绑定计划独立复审 SHA-256 `396a830fef9643819a780c0b50cc0b2da4fdb78b8246d29a12dd64cf5bf9fa89`、独立代码复审 `51e816e0bfcb468bf7cb68814d3cf06be418acbbf502651aa51b6ec9cba4a6fd`、正式验证回执 `1d38eab8fe1c5fdafb0cbbcf0673f4f787a03eeae78783dc276d5d9e56d76486`。独立核对了回执中 23 个具名文件、固定原生输入清单及 root 与无特权的前后校验。
- 主机 507 通过、3 项平台跳过。固定 UID/GID 65534 的三份 self 原生回执与覆盖率运行逐字节相同，确认非 leader 稳定成功、同号不同对象的 `TASK_FD_TABLE_DIVERGENT` 和轮间 `FD_DRIFT`。普通 S2 和 external 元数据三轮及覆盖率输出相同，无特权与私有挂载对照也一致。16 份原生 stderr 为空。实际合并统计为 495/586 分支（84.47%）。
- 原生夹具通过串行握手隔离 READY 与下一阶段。采样窗内通过预持 socketpair 传输合成 oracle 结果，避免原管道写入改变 FIFO 时间字段。完整原始槽和九字段仍逐项比较。生产源在夹具修订中保持同一 SHA。
- 已独立核对前后容器、其他 profile 与默认 Docker context 记录。实际确认三个依次使用的自有主机临时根及 `colima-f0sl6` 的实例和附加磁盘路径均已不存在。回执记录 0 个宿主机挂载。

接受范围为隔离 Linux 的私有 self task/FD 双轮见证。完整 self 元数据、argv、账户域、H03、P4 与部署继续按各自 owner 合同验收。
