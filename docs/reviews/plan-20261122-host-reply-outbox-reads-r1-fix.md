# Host Store V3 Outbox 读取计划修订记录

- 历史计划 SHA-256 294aca532d79b3bb4198a31ca44d7d57a6009226054abba4ad1b0f76048cd5c6。
- 历史独审 SHA-256 b153c348a04cbbb69f1052d4a144416cc2e89e279a18ffad0f75f943eb055b21，原开放 H/M/L 0/2/0。
- R1 候选 plan-20261122-host-reply-outbox-reads-r1.md，SHA-256 d4728349c90f94ea5996382b8dea9a032abb527c44f2378f368253e63a7fa317。基线 c949e619e8ec7e86006048a97b6d8ae58edbf92f/tree c64e036415fb03980831000489611b02477cfb75。

## M1 已修复（规划者自报）

R1 §1 把 READ-ID 和 LIST 回传主键固定为同一原值域。允许合法空白，保留字节；READ-KEY 以及 session/scene 验证沿原规范。新增独立 READ_RAW_ID literal，原五向量保留。R1 §2 明确 ID 实际原值绑定和独立 KEY 谓词，§3.1 以 id、前后均带空格的 id、纯空格三条实际实体证明同快照域的 LIST→READ 保真。旧 get_reply 正常入口的规范化行为保留。实际源码依据为 legacy_preflight 的 identity 宽度和逐表 normalized 列、13 列 DDL，以及旧 SQLiteReplyOutboxStore.get_reply。

## M2 已修复（规划者自报）

R1 实施顺序明确 S1 wire-only、S2 真实两入口及全部物理验收、S3 登记与双安装候选。每片有允许路径、前片已接受提交、可单独执行的命令和证据、独审与总控交接。S1、S2 保持 compiled 9。S3 先在隔离候选实际登记 11，再以该源码冻结并生成实际双 wheel、D10 与集成证据，最终验收后才报告 11 个编译组件。若构建后再次改登记源码，重新冻结及重新取证。原整体 15 个正常读和真实准入仍按原目标推进。

独立复审待完成。本修订只交文档，S1/S2/S3 的运行证明由实施与独立验证产生。历史两件文件原字节保留。当前 source 五件独立 nofollow 重查全等，原90资产沿总控本轮收据。
