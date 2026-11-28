# O20 F S0a r2 两条接受finding修正

M1实施已完成，待独审：OpaqueObservedCandidateV1在read_facts前新增必需origin_manifest_bytes:bytes；复用原canonical decoder绑定manifest SHA/length、parent、F length/hash、逐项exact ref/顺序/数量/length/hash、ORIGIN/PROOF双open端点。保留完整12项声明正例，拒绝漏11项/全漏/漏单项、多件、错/重复/乱序ref及摘要、长度、父键、F、origin错配。长度反例保持摘要不变以独立触发长度门。UNKNOWN及无IO/G2语义不变，不改wire/F/PG。

M2实施已完成，待独审：本实际harness逐函数精确类型和中文参数/返回/异常文档，finite记录；final strict显式库+测试+实际harness共3源，errors=0。原两源strict0与421历史不迁移至本次新bytes，原working/final全只读保留。

本次first final actual 444测试，fail/error/skip=0/0/0；line=551/551、branch=40/40、excluded=0。不自授M1/M2关闭、controller接受或来源资格。

本报告依据validation SHA 2d245b14c89550e93925726dd01f4cbb2337e2f4fdbe22514ae95d900fc4e5d1，源表如下：

| 文件 | SHA256 | bytes |
|---|---|---:|
| o20_f_ipc_codec.py | b0182aea3c20e6e72496fc76b987be013cb615d9335c6521d72559b996efa892 | 37046 |
| test_o20_f_ipc_codec.py | ed42155a914c5ec9c966b87826d55ab75260ea816a7973a42bc46a9a428231c0 | 29894 |
| validation_harness.py | 8a87e05ed3c35d340f2a5763eb5cf47a82c7be9199acf2953b9609fac64c2591 | 26893 |
| README.md | e2c38d72918a18d79dd8cf9c585e54a9d99a5f7d19557d0a8842c3562db5aee3 | 272424 |
