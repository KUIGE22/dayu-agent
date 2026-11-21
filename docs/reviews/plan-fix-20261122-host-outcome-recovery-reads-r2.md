# Host outcome 恢复读体计划第二次修订

**PROPOSED_FOR_INDEPENDENT_REVIEW**。复审记录 d661c31b7fc001d107051c16ab6050c648d41d4dc41719afe54cbaf98203645e 已关闭 F1、F2、F3、F5、F6、F7。仅 F4-R1 开放，原高／中／低 0／1／0。本次提交该项修订等待独立复核。

基线 9982f9d0d99212a340cc81b06c762b0572d4409d，tree 04d5aa0b924fb7029c494bca1ab9c1fc755ee065。修订前计划 23ebf863ef07601a3dcef82ee09f3094869e25e60e4ff05da8454885c5383204 已事前封存为 r2-original/proposal-r1.md。新计划 SHA-256 为 5ae5acf7da51709a7677cc5f39eef939b37d794b1886a2813a48fbc05b79e91d。

相对 R1 仅第3行版本标识、第26行 EXACT 返回契约、第71行查询次序及第99行同实物对照案例有变动。在健康全局 history 上先独立核原 NO_IO 完整13项，再决定是否点读当前 run。未能证明或任一项不符均在 per-run SQL 前回同一 null；已匹配才判孤儿、H 或 V/W 缺父等矛盾。匹配后无子叶且仅余合法已发布终态，或其 run 也缺失，均只表示当前未找到。全局物理及退出错误仍优先，DISCOVER 继续核验其实际枚举到的成员。

本次仅修订计划和本说明，原复审报告保持原字节。所列测试尚待实施，未运行测试、资格试验或提交。
