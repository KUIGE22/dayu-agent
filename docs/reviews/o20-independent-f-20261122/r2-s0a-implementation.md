# O20 独立F S0a r2 实施与实际验证

基线3456a5b55134a95eb8169c41787e6009d8c574be，新隔离树/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122。旧树source/raw/docs/metadata未写；只两项accepted finding及必要root绑定，无commit/下一slice。

M1/M2精确修正见r2-s0a-fix.md。新增origin_manifest_bytes仅internal in-memory候选字段，不是wire/schema变更。调用现有decoder并绑定同一manifest全部声明与读事实；依旧不执行或证明FD读取、历史barriers、Host认证或G2实际required closure。

入口保持decode_origin_manifest_v1/decode_request_frame_v1/encode_response_frame_v1及对称encode_request_frame_v1/decode_response_frame_v1，仅internal模块，无package导出/兼容wrapper/reexport。原leading_→无leading_映射不变，其余helper维持private。原F271796/12fields/91B/B1十二列/闭合ERROR/canonical JSON与顺序预算均未改变。只新增/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122/dayu/services/internal/o20_f_ipc_codec.py、tests/services/test_o20_f_ipc_codec.py；README仅保留相同纯组件运行方式的限定一条。

新harness以真实平台Darwin/Python3.11解析本机元数据和stdlib，strict无弱化/忽略项，实际三源。既有绝对Node直接调用官方pyright/dist/index.js；Ruff仅E9/F63/F7/F82；不安装、不网络、不import产品装配。raw FDs均Popen前OEXCL/NOFOLLOW/64，真实PID/waitrc/argv/env在19件raw完整bytes索引；工具自产XML/coverage不冒称出生即FD封印，wait后host fsync/稳定双读/复制至新文书。首次final源map完整stat9+flags/length/hash前后相同，failure即停，无热改或重启。工具/本harness自身完整源码在source_map与validation.harness，不豁免临时工具类型要求。source创建返回事实见r2-s0a-source-creation.json。

实际strict 3文件/0error/0warning；指定Ruff exit0；pytest 444/0/0/0；line 551/551，branch 40/40，excluded0。所有具体OS argv/PID/return/raw/JUnit均见r2-s0a-validation.json SHA 2d245b14c89550e93925726dd01f4cbb2337e2f4fdbe22514ae95d900fc4e5d1，不以旧421冒称新通过。working历史逐代保留，本次working不等于final。working-validation-2曾strict实际3文件/1error（exact_int的reportUnnecessaryIsInstance），该代源码快照/raw保留；删除冗余第二判断后重新验证，没有抑制诊断或迁移旧通过。

G1原Host/A2/B2可信同会话交付、G2真实origin/材料bytes/历史closure ABI、G3部署owner/profile/UID/OID/root仍由原owner解除。S0b文件算法、S1/S2来源/服务、socket/PG/SQL/VM/Clock/Dayu/reader/peer/真实资格均未实施或执行；原peerSTOP不重试替代。不接实际资金、不改source5/assets90/product16/原canonicalF或用户顺序。测试值和DTO/hash不能赋予来源/IO/过去耐久资格。最终工件已停止写入，等待独立source/data复审。

| 文件 | SHA256 | bytes |
|---|---|---:|
| o20_f_ipc_codec.py | b0182aea3c20e6e72496fc76b987be013cb615d9335c6521d72559b996efa892 | 37046 |
| test_o20_f_ipc_codec.py | ed42155a914c5ec9c966b87826d55ab75260ea816a7973a42bc46a9a428231c0 | 29894 |
| validation_harness.py | 8a87e05ed3c35d340f2a5763eb5cf47a82c7be9199acf2953b9609fac64c2591 | 26893 |
| README.md | e2c38d72918a18d79dd8cf9c585e54a9d99a5f7d19557d0a8842c3562db5aee3 | 272424 |
