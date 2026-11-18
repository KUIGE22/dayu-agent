# F0 P3 Linux BOOT 与 START 身份适配聚合复审

**PASS，开放 H/M/L `0/0/0`。** 实施提交 `7cca192a0a80b7f1d949d0555422221423f96f0c`，tree `a227e9b20662da2a671afbb6a6aba2ba021c7b6c`。从基线 `846fc2a8e3c17c3c59828404d2a37eba2a55a26a` 到本提交的全 binary diff SHA-256 为 `1c5c7287e78bea7c76e7af3588029b6068e18d362274a98bffa50f9bea6dc83c`，只包含批准的四条路径。四个 blob 与原生回执及当前文件大小写精确 SHA 一致，`git diff --check` 通过。

- 已绑定独立方案复审 SHA-256 `84ddfc3f99573918190194ea178bf8a9b7dc77ccb2f4cc6e727eb24a786c7913`、独立代码复审 `4fb0b9a78f3e88efb4a8a8d9dbca1a5e48c1ab6565084d031fe0f001bdad3fdb`、正式验证回执 `a023d2135b9a36a4480882129be54cc8d04cf5b230d83b26bcc21899fef7122d`，以及其 12 个具名输入、测试和环境记录及四个磁盘清理记录。原生输入清单 SHA-256 `4c779167b2bff5a0cf1de7e11ac1ecfefb160a47c2f2abe80f546ba58419a979` 匹配。
- 已绑定主机 504 通过、3 项平台跳过及静态检查通过。隔离 Linux 的 11 项元数据和普通 S2 各三轮及覆盖率输出均逐字节相同。无特权和私有挂载回归输出也相同，12 份 stderr 为空。合并分支覆盖 465/554（83.94%）。比较脚本的元数据覆盖率文件名曾写错，已用实际结果文件重跑输出、stderr 与输入比较，并独立核对结果。
- 清理初次删除客体后仍保留的本轮专有磁盘及上一片专有残盘。已核清理命令及现场，`colima-f0st6`、`colima-f0ex6` 的实例和磁盘路径均不存在。原其他 profile 记录和默认 Docker context 匹配。验收继续沿用同一候选的原生结果。

本片接受同次 Linux 私有样本的 BOOT、START、实际父身份与凭据适配。正式观察、账户可见域、argv、pathname、Darwin、H02/H03、P4/P5 与部署仍按各自的 owner 合同验收。
