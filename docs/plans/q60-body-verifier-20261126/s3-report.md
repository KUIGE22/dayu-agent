# S3 静态SQL：任务30交付与250项结算

2026-11-26。**完成独立规则/状态模块与默认拒绝编排；未完成250项完整语义支持。静态通过0、拒绝250；新增安装放行0。** 未改分派、pin或默认拒绝，未启动v7或完整安装集，未运行任何原业务正文。

## 实现与限制

动机成立：PL validator的CREATE成功不能证明嵌入SQL已绑定；本轮真实PG再次确认缺列、缺关系、缺权限可在执行时才失败。遵守限定写集，不改P0/S1/I1真源或另窗口文件。

- `utils/q60_pl_sql_statement.py`：SELECT INTO/PERFORM/INSERT/UPDATE/DELETE的显式形态，标量目标按位置映射、缺列补NULL、额外列丢弃；STRICT零行P0002、多行P0003；DML RETURNING多行即使非STRICT仍P0003。`strict_multi_assignment`列数检查独立于STRICT，配置触发42804。规则函数是运行期语义模型，不因可能抛错而宣布合法函数非法；固定行/RECORD不在标量映射接口内。
- `StatementConsumer`经`q60_body_contract.TrustedPredecessors`接收执行器能力；认证显式前驱后才消费文本验后器回执，不实现任何自有重载、关系名或列名绑定。没有当前目录自举、报告补签或实际SQL执行。协议替身即使返回成功，也只能获得保留辅助回执的拒绝，不能签发PL接受。
- `utils/q60_pl_status.py`：入口FOUND=false/ROW_COUNT=0；SQL成功后按SPI_processed独立更新；赋值、诊断和NEXT保持状态；QUERY更新；循环出口只改FOUND。普通GET DIAGNOSTICS只提供ROW_COUNT原值，目标PL转换另证；STACKED明确拒绝。失败语句不伪造成功后继，handler状态留给S2。
- `utils/q60_pl_routine_sql.py`：保留原字节/AST/SQL节点路径，复用S1与表达式消费门禁，检查片段、策略和原函数同源。RETURN NEXT/QUERY单列为S5缺口，不做普通RETURN或静态SQL。S1不支持的静态SQL CFG和异常边保持拒绝，不建立另一套虚假CFG来旁路。

**公共前置阻塞真实存在且仍未解决**：P0缺所有节点完整span/局部块归属，S1缺逐状态完整表达式和PL转换链，现有SQL公共契约无PL参数映射、原SQL到PL目标的逐列转换、过程语境权限/重写等价证明。`StatementShape`是显式输入，尚无生产源span→原PL INTO目标→SQL片段映射器；离线PL载荷中的删去INTO查询不能冒充原片段等价凭证。本轮没有实现生产`StatementConsumer`，没有把现有SQL函数分析器包装成PL等价桥。关系/列/权限/重写因此明确是待证拒绝边界，不声称已实现完整绑定检查。

I2报告在开始读取时不存在；读取了P0、S1、I1报告及任务列出的只读模块。限定写集不允许修复上述公共真源，故交付不是S3完整验收PASS。没有独立审查或H/M/L闭合声明。

## 原文结算与原因分类

来源是任务19的`/tmp/q60_task19/revised-batches.json`，文件SHA256：`c84d71092bbb96c9130dd1228ec6ab5c6c0857a0752ddb139776eef84b2fafcb`。筛选`revised_batch=S3-static-sql`得到250个互异id；250/250源SHA匹配、projected=false，250份原文均原生解析成功，无结构投影。本轮未独立沿v6重放当前迁移源文件，不把任务19样本身份验证写成当前安装图前驱验真。

共同原因（可重叠，不能相加）：

| 分类 | 数量 | 含义 |
|---|---:|---|
| M：语义未实现 | 250 | 完整源span、PL参数映射/逐列转换、权限重写语境等价、RETURN证明缺失 |
| P：来源不可证 | 250 | 本轮未执行这些原对象前驱闭包，未提供同物理连接/根事务的执行器来源能力 |
| S2异常边缺口 | 12 | 需异常状态与handler路径闭合 |
| 字段绑定缺口 | 10 | 原生字段引用仍需真实描述与作用域证明 |

250项中有显式execsql/PERFORM节点的函数132项，共620节点；其余函数仍有表达式内SQL/调用等义务，不能因无显式静态SQL节点宣称通过。各项同时存在M、P；没有把“语义未实现”掩盖成单一缺前驱，提供来源也不会自动接受。

## 验证实数

- 最终纯测试与S1/表达式回归：**107 passed，0 failed，0 skipped**（1.21秒）；其中本轮新单测46项，既有S1/表达式61项。
- 真实PG集成：**23 passed，0 failed，0 skipped**（2.97秒），实读server_version_num=160014。仅一只自有`q60-task30-*`容器，`--network none`，无端口/挂载；finally删除容器及匿名卷，docker ps -a该前缀为空。
- 合计**130 passed**。合成PG覆盖两种STRICT的多/缺目标列、extra_errors独立检查、STRICT零/多行、非STRICT首行/NULL、三种DML RETURNING多行、FOUND/ROW_COUNT/GET DIAGNOSTICS保持、NEXT与QUERY不同转换及继续执行、缺列/缺表/权限与视图重写。合成测试不提供原函数生产证据桥或正式安装证明。
- 三模块语句覆盖率：SQL statement **89/89=100%**；status **39/39=100%**；routine SQL **56/56=100%**；合计**184/184=100%**。未声称分支覆盖率或完整语义覆盖率。最终日志`/tmp/q60-task30-tests.txt`，覆盖率JSON`/tmp/q60-task30-coverage.json`。
- 本轮7份Python文件定向pyright：**0 errors / 0 warnings / 0 informations**。全仓pyright：**305 errors, 0 warnings, 0 informations**；诊断未涉及本轮7份文件。未保存修改前全仓基线，因此不宣称已证明全仓零增量，更不宣称全仓0；按限定写集未越界修复。全仓日志`/tmp/q60-task30-pyright-full.txt`，定向日志`/tmp/q60-task30-pyright-targeted.txt`。

## 文件清单

仅新建：

1. `utils/q60_pl_sql_statement.py`
2. `utils/q60_pl_status.py`
3. `utils/q60_pl_routine_sql.py`
4. `tests/cli/workspace_migrations/test_q60_pl_sql_statement.py`
5. `tests/cli/workspace_migrations/test_q60_pl_status.py`
6. `tests/cli/workspace_migrations/test_q60_pl_routine_sql.py`
7. `tests/integration/investment/test_b0_q60_pl_sql.py`
8. 本报告`docs/plans/q60-body-verifier-20261126/s3-report.md`

仅追加修改：`tests/README.md`。未暂存/提交/推送；不改任务所列只读模块、分派或pin，也不改异常/数据流模块。

## 逐id静态结论

M、P定义见上表；均保留拒绝，未凭语法/辅助证据升级。摘要对应完整CREATE原字节。

| ID | 源SHA256 | 结论 | 原因 |
|---|---|---|---|
| `a091:s0002` | `144e10304008625e3c056818b4dbba140c3783fc8edd51830987bb3072cb3178` | 拒绝 | M、P；字段绑定未证 |
| `a134:s0001` | `d36087e12efda6f2f4989f646a5ee1a57ac8700234545781eba8b5c3791cced7` | 拒绝 | M、P |
| `a136:s0001` | `3d3b1953f0cb38dc2af35cd3377e2bb872bc0a22f19d538d206d22f49d6a79b2` | 拒绝 | M、P |
| `a000:s0238` | `d46be97363fc753f2b3e3cd1f95d66fb1ceb7e6221da0699d71a8eeac7e857c5` | 拒绝 | M、P |
| `a000:s0243` | `515f103e315d2d1f83ed5d801daca7ba12dffbdac686a961ce71c59b8f4a9408` | 拒绝 | M、P |
| `a000:s0248` | `7e1d44ea33d32af110624cd7bf498218f60ad30f4062d280f5c2fbd534c15df3` | 拒绝 | M、P |
| `a000:s0253` | `ade18de75683849276a26d739fcf8f8b605a33e99bda8155658b0828fc8c719e` | 拒绝 | M、P |
| `a000:s0258` | `eedfb6ab8e30154617605d0d1b08f739286d151ca494cb90dbb9de6c8c19051a` | 拒绝 | M、P |
| `a000:s0263` | `3168ce0cf0ba20693c4a1e402d2f38b416971308df3de51f3b574c51de5e5fa8` | 拒绝 | M、P |
| `a000:s0268` | `4334113c1b21f9452acd13073c67a41d89de57472361a130f6e13d3469b6ccd5` | 拒绝 | M、P |
| `a000:s0273` | `c69cb543ee34c1c8f780f515e3230b11c6ee5154f1e6e21c0c7b9271b12d9d0b` | 拒绝 | M、P |
| `a000:s0278` | `0c41cdb5b6f25934f13699e6ba4fbb449804642d26cbb1b546d338f3e7a379ca` | 拒绝 | M、P |
| `a000:s0283` | `ff5bfaac7a8cf23831b9dcec2a8e3e323df107608f35f05a4b6debd3ddfb2380` | 拒绝 | M、P |
| `a000:s0288` | `58c03e211b6ba2396efadbb0c7830cc3ceabb364f393be2bfce7613146f3ec4b` | 拒绝 | M、P |
| `a000:s0293` | `8af6cc67c9e9fa521e20d721c71e629571b0c9c48f9ce3678c0ccd4c91ab4c3f` | 拒绝 | M、P |
| `a000:s0298` | `a4cdc8584770e11ed5f1ddf0e17ae558cc22fe2e0ef9a418385868085ba835d3` | 拒绝 | M、P |
| `a000:s0303` | `5630126924774fd6696e27675f5a47d99860e620f57e80fbe1992d9a0fdfe8ed` | 拒绝 | M、P |
| `a000:s0308` | `de9e8885f69be62c5b744a920b449238e7512f2b9ddcf1ec9fcd77ab7b8a4ea0` | 拒绝 | M、P |
| `a000:s0313` | `00d347694a87f08fb773c066412c584f32ddf5ab99f6580197ae02ac00ddb5cc` | 拒绝 | M、P |
| `a000:s0318` | `e0e973dc2e8d6f8dfa72600c885af2a12c1b3b098007bb6c5eca1e14b5f169a2` | 拒绝 | M、P |
| `a000:s0383` | `7a2b4748240c34fc8f305a16200a4a1735210b1c0d09a98a99a747574ecfb8fa` | 拒绝 | M、P |
| `a000:s0388` | `96cb0a431e280e5c55d48917b1099fe0f6711245935511a2b153ee9b6d5d6957` | 拒绝 | M、P |
| `a000:s0393` | `5205e3ff992f9da64538b498bb94b6a97a5da00c0e535109c9dc5a328659e0e1` | 拒绝 | M、P |
| `a000:s0398` | `14c84c3a250be99c63e0d782b60c3b3e802afbbb489c0a50e2b4292856d57863` | 拒绝 | M、P |
| `a000:s0403` | `6bab04218f3604e79a75bc4b1dc6e54281452cebedb822a31605dae7fc66a5e4` | 拒绝 | M、P |
| `a000:s0408` | `eb3c902c1b62db632a80333012716ad55c8f2d67eacf97edf9270f51f1786d99` | 拒绝 | M、P |
| `a000:s0413` | `b859d69c7ab0ba619cd87161a9988e04c6d1a148f42c981d9d139b10556525b8` | 拒绝 | M、P |
| `a000:s0418` | `63befd2c8eaffc1ef0d54ba881d2fce86c8a9a31837b77a639fd232925ac6a77` | 拒绝 | M、P |
| `a000:s0423` | `21e32c6c2cc1fb6b2117f873936768f19e217ef8bbfcc3f261f5f21a5951a04a` | 拒绝 | M、P |
| `a000:s0453` | `e92408d1132af1888f283f16aa37ac5d081f9c9f2bc79269d187d8e6d92cacef` | 拒绝 | M、P |
| `a000:s0093` | `b9a42e43a06fb0deeced6c24893327481eacc55fdf686e7b3d986d22cc415078` | 拒绝 | M、P |
| `a000:s0458` | `caa7f7fd5abfb94a8790feeec90e5cfec532645aad8742bab757500ac1e3f9a7` | 拒绝 | M、P |
| `a000:s0463` | `465ec1502bcc491846cdd672aa181cfadeeb26edadd59c5a99c6353303ee4a32` | 拒绝 | M、P |
| `a000:s0468` | `e93936cefad76f024d95516d21dc2822559c5629d36fe79f99681fb741f00978` | 拒绝 | M、P |
| `a000:s0473` | `3de6608cbbbd4974845baad6afb19258741d8dd5de24d48b353dd46ef24d24c6` | 拒绝 | M、P |
| `a000:s0478` | `e6c76506f4e34a4bc148825d5b2d49b8b9e8566da0ebe074d388c9129321e91d` | 拒绝 | M、P |
| `a000:s0483` | `fca0a6d6f18751b2ecbff2e275ab2857c9e0ea07a8492c6405fbabb802e2c0b4` | 拒绝 | M、P |
| `a000:s0488` | `82e1200b467a51e8727a56bb1c1be1e771310f61539ecdb6aa3ede4bc888569f` | 拒绝 | M、P |
| `a000:s0493` | `01f92e042fe20d340cce83d555955818dcecb53d4f41c85ebf74f456b53b6a5a` | 拒绝 | M、P |
| `a000:s0498` | `dae522c73669ebfc4bf56e8d63ef78eba09db7e9f7e3d71511005b22541bd025` | 拒绝 | M、P |
| `a000:s0503` | `446adeb6225e98fae0953389603f98ed373f8d72475339fba0b7aad3fe7241c4` | 拒绝 | M、P |
| `a000:s0508` | `8234d80f13f90b03510d57ebf61f1341b9a18776eb3a501c4d0a9df7bcb0e627` | 拒绝 | M、P |
| `a000:s0513` | `f33061740e9602a34a6f1f25d014fe735be800849ae074fc32aba8679e236e56` | 拒绝 | M、P |
| `a000:s0518` | `363b1af33053f6202deda453af67490747698eebf18a907afce3635b0d74b09a` | 拒绝 | M、P |
| `a000:s0523` | `b61209620a36dc53fff49927431ad694ff65de349105992aec6871c75f9a0364` | 拒绝 | M、P |
| `a000:s0528` | `4c4a7b31918f88e60e8cd8c231d1fbb318c3144d6f59cb6d4fa07598a9962a63` | 拒绝 | M、P |
| `a000:s0533` | `b80e5eb949a61492c4870b24b114b3962b480b93263c4f096004d3b2432b1ea6` | 拒绝 | M、P |
| `a000:s0203` | `742b1cb988d61c36e64a1f213a1773dd8b28d4eee42a381b4bbc06933ec3e2dc` | 拒绝 | M、P |
| `a000:s0538` | `1f8acf9865f32cbb89c80386c0266a9c6960e5023ac05ae7e790a79898c2bb7f` | 拒绝 | M、P |
| `a000:s0543` | `7a1bf0d5719f43e8cc277cb68c478376d18ae0bb8f2e6b91da8a70994e6c62ed` | 拒绝 | M、P |
| `a000:s0548` | `3d3a83a4f2c0fa8cfe9dc581310c39fe1455390ba706eec165550cce9b6ca2d2` | 拒绝 | M、P |
| `a000:s0553` | `a08cc45fe3e289ce34ee250a4dbb313a1dfdc1e0adacf1f488f67da764f391bb` | 拒绝 | M、P |
| `a000:s0558` | `d167279e646173e7bd8518e13f21047fe46ba4919fe69fc8dbc95016a0125f24` | 拒绝 | M、P |
| `a000:s0563` | `10d4764643f302e3deb923e4fc197cce8dc639492be61fd9b64e5bc6cf706e2c` | 拒绝 | M、P |
| `a000:s0568` | `42d3323e5fa2451d7ce4909095e8f7ea6595b1da8c3235ddc422ec4a5ecb8a55` | 拒绝 | M、P |
| `a000:s0573` | `ade8f4a6dbd00774e42847dc7a01328b8be35be2ad439391d54a7a0b96c6ae78` | 拒绝 | M、P |
| `a000:s0578` | `6b8c4e8fb8810cab0c6314c35ffa8e93897d9dee39d0722d6585ffeb8cfb1407` | 拒绝 | M、P |
| `a000:s0583` | `61938e7ae1ad6446929a241730694c3fd689d83a8ed266bd8278aa42fbe17acb` | 拒绝 | M、P |
| `a000:s0588` | `fcdc7a7bb7ff2d2fc7eaae564270b5d713e0878f50963668343faf9138b1e4b6` | 拒绝 | M、P |
| `a000:s0593` | `2257fd4e4ae450a63cdb2dd035c8892020d911b45518e23a9814520da3d6ebe7` | 拒绝 | M、P |
| `a000:s0598` | `9df96c47455c98025cb4d85abd2cc0fb6587f4efe66753de267d3bc48b2c3879` | 拒绝 | M、P |
| `a000:s0603` | `23540346e3a24b94bfe98dcc834fc99ab2939bdbf9009d7f5d65514aaf0f5761` | 拒绝 | M、P |
| `a000:s0608` | `34ef1abe2645533fd2281562b57cd9f03e2bb7d67c1580bf1887872888398d7b` | 拒绝 | M、P |
| `a000:s0613` | `b318aa7cdb8abd923405ff9aaf9bd61ef60fd852441efed726bbb6a5931b0327` | 拒绝 | M、P |
| `a000:s0618` | `9a10f2f79837a248fffe91e52f77d95207fefafa32983ff78e6712e1b5f67c6c` | 拒绝 | M、P |
| `a000:s0623` | `786d2afd5afc6658c0a326aab35c51701fcf5a893d39a78b09e6c6a57943202f` | 拒绝 | M、P |
| `a000:s0628` | `deb859393fb6dd5de984ebe08ba2bfe76375b22f73d959e1a7908b490cb9334f` | 拒绝 | M、P |
| `a000:s0633` | `15aacf9aced2d55ac9a1be845e1ff0ed148451e136a352762fa3936254486fa7` | 拒绝 | M、P |
| `a000:s0638` | `a487bc2b6fbd523c6acb3e3ad5e8d46c5dea356ff24bc76b66cfa9989d8840e7` | 拒绝 | M、P |
| `a000:s0643` | `bb93bf9535d31e83e83dbc892024c0a7e3fcaf10a4ed5c74b9ecbf36007d6ec5` | 拒绝 | M、P |
| `a000:s0648` | `e3809ecf48b2014d11b16782692110c4f0bb5b416f0bd1ce10504ff7b4cf3405` | 拒绝 | M、P |
| `a000:s0653` | `9d82836195f6c203e83af8e1b2ce5aeb5347a7159ccaac4d516880605ceea481` | 拒绝 | M、P |
| `a000:s0658` | `8ed88d2fa74c387a1f6e0ada43dee5ed261e36b58ee080dbec90c4865021be14` | 拒绝 | M、P |
| `a000:s0663` | `5089159909eb24c47c09aa7f0a4cd6ec0f1153e265d4a8e4841953a76f3acb04` | 拒绝 | M、P |
| `a000:s0668` | `aa361281aa7e6880f316fa081b6506107047361abcc24f8ef90f5ace53c70d5d` | 拒绝 | M、P |
| `a000:s0673` | `f18056fb99fd0731f9c45a691bf2105e0a5f9df272677073c6f9af70f445eff7` | 拒绝 | M、P |
| `a000:s0678` | `3a90417293a93b7e76ea1fb9f733181f664b1cd17e265de6ca69735c8aa40016` | 拒绝 | M、P |
| `a000:s0683` | `4aea560981692ae85cc7910a335dd74b384e542ee1c701298ae9004275e7a5fa` | 拒绝 | M、P |
| `a000:s0688` | `ec67b19dc7e9ce2b7049707926bbcd158fc33755400afd285e7fe0fb6d1b1175` | 拒绝 | M、P |
| `a000:s0693` | `b8e7553a6d72007ff032da6436d17b28c6313d42cd35744fffb93007937cc3c1` | 拒绝 | M、P |
| `a000:s0698` | `0175d12db87f6cd338252a5ad2d204621d79f55d867d9be6cdac7c02bfd0586a` | 拒绝 | M、P |
| `a000:s0703` | `6699316ea4259316a86359fedac9c5da4e8d19f14756520516353843b23c5f18` | 拒绝 | M、P |
| `a000:s0708` | `18abe006659a972e19af7b6939c894927bae0cbb04abc4d40d138d772e4a6ffc` | 拒绝 | M、P |
| `a000:s0713` | `95955199df0f26350e832883343853e6a5f3663375a52fa4b10370d142349319` | 拒绝 | M、P |
| `a000:s0718` | `f6bad8e4b7c4cc39ba15cdab69d810cb85ab7524285d007ffbebbba716256c39` | 拒绝 | M、P |
| `a000:s0723` | `91b6a6a7166b00c07bb2b832dee67b73d1777d3715a577f1c5b674091c2e993f` | 拒绝 | M、P |
| `a000:s0728` | `951a23be38b58de412ecae03c94b31cca0cda2bfaee16ca5612ed83ea3f370cc` | 拒绝 | M、P |
| `a000:s0733` | `83018628de5b2f63cd808c199a658765e1bb5f4f36937250ba7c599b19256383` | 拒绝 | M、P |
| `a000:s0738` | `8457c7fb524b47a9ea122dfaf75fd8943b6627a0aa67f675b5126d857ad89da0` | 拒绝 | M、P |
| `a000:s0743` | `689a992763cb280b4755171aac3bad4dff820afdff10284bf66d294932f0d674` | 拒绝 | M、P |
| `a000:s0748` | `df6aedf9013f8b8852e57fcb5a6aecffacbe75e80c40a6fce6cb0f1aca7e69de` | 拒绝 | M、P |
| `a000:s0753` | `48f9a124135764af24d2d2cb6ef17e85a20e20408413953d3b0dd98166b6c2b0` | 拒绝 | M、P |
| `a000:s0758` | `89a8fa421ff55a9ebe1bcf391413ef8fecb88c5cf2b77b35cfe385d5d4471689` | 拒绝 | M、P |
| `a000:s0763` | `c8c94b233a5fa4a8b214e90d121900f5b803d276a36f8b97230ce2d4ec70719d` | 拒绝 | M、P |
| `a000:s0768` | `205f4be6d4dc60071e6835c6940fc76b4e569e8cbcac454c376cd75556b0f83c` | 拒绝 | M、P |
| `a000:s0773` | `89f22cb85fabb42b8cd86245d7f7a9d4fa2e154146fd902374e45a34150d5570` | 拒绝 | M、P |
| `a000:s0778` | `0b6a75a7579cae170703306a99632c33036eb9e94c15ac29f7e56f3061a71d2a` | 拒绝 | M、P |
| `a000:s0783` | `c63fa69959f4fafebaaa91b71a9f440612a63ee0e1ec570d8601ef8a8fe59f1e` | 拒绝 | M、P |
| `a000:s0788` | `023d8555a07678378139641638914cba14675be8be9cdc1a3892a1b963a81ba1` | 拒绝 | M、P |
| `a000:s0793` | `a0e14befa3f8477c3b4b2a2e1d2da96c8a9ecfd819be314e3cd5240ad472d23a` | 拒绝 | M、P |
| `a000:s0798` | `7b92e3110fc3c3112d3ba8ad3585926dc5bce7a16fdd913fd7cc68e18447f737` | 拒绝 | M、P |
| `a000:s0803` | `77fcca2f8ca25b86d671eac4fd92e318b5c01413bc0d709bd9cface75ff0214a` | 拒绝 | M、P |
| `a000:s0808` | `01abe0dfd3af1a3066e7d53b1d36a6dac6ecfb114231ed57559d8fa9713184b3` | 拒绝 | M、P |
| `a000:s0813` | `adac8b63d8335f85668466256396ea44be2bdf3ea36569bb2260e0d89e8708ab` | 拒绝 | M、P |
| `a000:s0863` | `7e8ab32be36489abd9b4d28dcf8cb0bcfb96252056a21d6883fdfc95dabd7aef` | 拒绝 | M、P |
| `a000:s0913` | `2d127568ea744c52127a775d955efbfcc2937641a393472f39d53fcff91da03b` | 拒绝 | M、P |
| `a000:s0953` | `d04dee3a18eb3d9d1319f6084c6e08ed09dde169e999622766038720698037b4` | 拒绝 | M、P |
| `a000:s0978` | `0db55425184e57f961b12ca4c064cc8d415c12c6cbe7be9f43f1d89ba6df3433` | 拒绝 | M、P |
| `a000:s0983` | `714cfb824702143910bbd9bc0dab0c574f23d4e7f3de7a52e073964c07831ccf` | 拒绝 | M、P |
| `a000:s0178` | `d72e28e99984d59375cd3fc6a1ce0256b3885b77647833077580a206bb2c5b03` | 拒绝 | M、P |
| `a000:s1018` | `799adb0f7bc1d96e6ebe62aa09fde8d18a9c5ac2607b7e588e0a815907c9c2fc` | 拒绝 | M、P |
| `a000:s1028` | `81f04dc2e0425bd463b64e4fbfc16dcd9dc00e4062b37480f877d1d39f783bba` | 拒绝 | M、P |
| `a000:s1258` | `f50ad2058ecca51e135ef96fc1a34ac3dcf97e016c23edc7a5a6b6751b806a40` | 拒绝 | M、P |
| `a000:s1263` | `196bcd398eaf7087fca577f28a962ff721703669e4e4fa99c5d7eaa51f0b135d` | 拒绝 | M、P |
| `a000:s1268` | `76938da371a60f80b6d31210fa8fdedee183189853b528f695d5cd0db33b3589` | 拒绝 | M、P |
| `a000:s1293` | `cd045d44df588e84aa72c148f217f21e47d5c1c73fac4c3d99066f7836a62109` | 拒绝 | M、P |
| `a000:s1308` | `78254521d1f6e88b25b750b8b0d917a57ce472b521f6e932d155d3496da3fe0f` | 拒绝 | M、P |
| `a000:s1323` | `19b3fbaf92b6eff4ae498824dfd436f7468249d2172cc52880341a0a9e817880` | 拒绝 | M、P |
| `a000:s1328` | `25463e24ae3177057c2a03c6b1504a6f73ad8fbd8cdb195cf70b52d4e7928e28` | 拒绝 | M、P |
| `a000:s1343` | `5ab3a956dcefabfc1967defa03650899e96bacfc69158782a248a83013181525` | 拒绝 | M、P |
| `a000:s1048` | `5e54895915cd796567cbb00bb79fe6aa5b531cddeadbbc8c46bb121bbbd67d50` | 拒绝 | M、P |
| `a000:s1363` | `195f3f42569f6cd8523c1409d09b66708d8da8f5a6e68cd38aebf4af7381171c` | 拒绝 | M、P |
| `a000:s1466` | `19fc4796a76dc24f5bee4952660039a4ed0aecef4ebbfd31e79cc103c9c878d6` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s1471` | `9886915189c9b15422d7db5025179c6b910065524eaad04e4c8af76ce9f91fd0` | 拒绝 | M、P |
| `a000:s1546` | `ad06bb3f65a548b5676176f2a0accea5bf0a000365ab0773e72fb3f0e2a76449` | 拒绝 | M、P；S2异常边未实现；字段绑定未证 |
| `a000:s1551` | `40f6a056730c3b6c9ee97a8e71dd82608e84c150d623a6c5dbb5396edf5721c7` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s1486` | `a9dad0820c0b2a715530b84d6ac6bb6594e18e137b1309f54289163a52cf65f7` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s1496` | `e0ff2ad68c0be2fe91eaeaa604f2925e93a8b5b86ee476cea8601e93c8a46903` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s1571` | `a714ec3729e9c77be9a62aed2c9317bc7386b24f088b3ae9e1a33c5377a5ff4c` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s1541` | `bcf8788bf914a66d422bd4cebc9d2bcea7ab5be31a73ef262b6e8e25d8c01921` | 拒绝 | M、P；S2异常边未实现；字段绑定未证 |
| `a000:s0008` | `5a5a57cab7c96cfff4053b734ddbfae94721615e5423871f3d6b0594e92e966c` | 拒绝 | M、P；字段绑定未证 |
| `a000:s0113` | `96f8f938045c0fed6fed06c72f45c7dc4c6e9466c887d260a542bcaec5e9a7cb` | 拒绝 | M、P |
| `a000:s0138` | `26928816d00915b1c3b34616814480a6aeebf70b1816c169ef135a779e83de36` | 拒绝 | M、P |
| `a000:s0143` | `7ce11fcf6e13fbac30748039d91f88a9a6798489dec3f9ebde527b3137c3a8da` | 拒绝 | M、P |
| `a000:s0183` | `2311ad7e42ce2707da2526377b8783b76ede461c6fc8f9f004022cce512c9e17` | 拒绝 | M、P |
| `a000:s0208` | `a5f5cddf74afe3a99cf8c5ff3faab43894d18d401031a3fc7ce36bdeb6b7c36b` | 拒绝 | M、P |
| `a000:s0213` | `63d10c7c9b89697cd7a91bb9389592a884f1007b4116e3d1c3b896c6fdc88a0b` | 拒绝 | M、P |
| `a000:s0328` | `63cec0cb80c0e95286cd59ddca8c656f210b681c53147ce3dd729e359e78518e` | 拒绝 | M、P |
| `a000:s0353` | `8bf61fb7a0a54bbb5275d8056f63c094d3d3046887db8de6f39fc8710f430890` | 拒绝 | M、P |
| `a000:s0378` | `7904491bc458873300aba080ab6c6abce1852910c60ee9e7400586aaf23587ab` | 拒绝 | M、P |
| `a000:s0428` | `59cf2edb47e6c5b171a1e3b04d5b54b0d98c0c362f57f43a0a747ef9839e4c4a` | 拒绝 | M、P |
| `a000:s0853` | `334fd3a7f681da875c6ff0158d38bd489082cb07a126623672f5eed995627843` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s1053` | `c2c2da74db2983d04ffde12d436aa73e32883cf3589e78ba44bf29dd928680f9` | 拒绝 | M、P |
| `a000:s1058` | `04f674b60bce676c00d02922495bed485965a1495f665daaf740e6e7fc8b5ba9` | 拒绝 | M、P |
| `a000:s0333` | `c56e5ef6f8ea7a043b9e3bdd5d8eda0d262a263cb837b5385de5ee09e02542dd` | 拒绝 | M、P |
| `a000:s0818` | `408d764205beb439a8bbbccb8f38eea4daa271f6d74a538195654e15f1522644` | 拒绝 | M、P |
| `a000:s0823` | `6e3086b6ae34595e354495d7d75dbe283e04dd81aff2186b4442230b267ecb8a` | 拒绝 | M、P |
| `a000:s0828` | `38d691dac421e3e7f7f03e539ba4c05e657abbcc5d0f100acdd69d2c371ddadf` | 拒绝 | M、P |
| `a000:s0833` | `e303c60d4c72e69a895c9ea0ed92b7bea23e0c828f39baf58a63927dbe92f9d1` | 拒绝 | M、P |
| `a000:s0343` | `742251bff12bc737f37d7030ce4d37d0cb6f88a43de23506e56965341feed5e9` | 拒绝 | M、P |
| `a000:s0838` | `88b8792ea22b31665d756a4b1c080752f862b55ce2f19157f18c757ae60409ab` | 拒绝 | M、P |
| `a000:s0843` | `cd56cc358da7d044d38ed9b683123a5a8d9145a435fa867f0c965c73fd9c6676` | 拒绝 | M、P |
| `a000:s0848` | `ca0efb247ba8dd0919394b71987a61d0428ebccc939caec876ef850f0704a94f` | 拒绝 | M、P |
| `a000:s0988` | `e608bf89102872f2f6ef76aec349750f51021992e5be3458d516dc5ef7121cfd` | 拒绝 | M、P |
| `a000:s1063` | `fa4cf0c6e4aabe6f957766ffc59fd718d3b8d31b59d5acd5d49ac98e6c3f6225` | 拒绝 | M、P |
| `a000:s0993` | `23d040e68060eae3e4f4682fe4ef630da94b1ad9f3cd66d7fd8471610aac609a` | 拒绝 | M、P |
| `a000:s1288` | `26cd97f0f15e27bd583afd36c6e23d0e8b58f1782ce3f98a4d2b8f2d7f2436d5` | 拒绝 | M、P |
| `a000:s1283` | `5a7609a3cfccb861aa5dab591a68c3c42a1a74f816738216a4ca00100875c528` | 拒绝 | M、P |
| `a000:s1338` | `12a4cfb95eac430d735de92bbacfd8f294d7a33939d757f8d9d29a2792ddd9da` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s0928` | `236f15cd816a13b1e6ad3f310eab344de71d0cc336100a1aef0eeaaef5a11f2f` | 拒绝 | M、P |
| `a000:s1333` | `75ba022df16ef405105eb8b7918487b214322073838879cc32b8c50e6b6b6b41` | 拒绝 | M、P |
| `a000:s1368` | `b5e455a1199f4ec367c8814a39446e2fa1107f227cfdfe61ba9b430c34d37029` | 拒绝 | M、P |
| `a000:s0188` | `3335d58d24a91e5dbb4c36af1bc2f29a8a6169ff2aee047fa493590fa5f7ef2b` | 拒绝 | M、P |
| `a000:s0148` | `d9e7c485de23c8943f051e42743bd283ef7ecc0ae8fd1d3a3e1af2a7aa550a8a` | 拒绝 | M、P |
| `a000:s0158` | `5a28ade378fac168097569d96f8d8876c65b73cdb465c10c0667657c691d89cc` | 拒绝 | M、P |
| `a000:s0153` | `650a8d738fc91a21353e9be328615b014a64d26226c44f5d9484760bd01a1b6c` | 拒绝 | M、P |
| `a000:s1383` | `ac5a0c20164fa552ab96eaf04930873e4d47dbcf8992f51e58a72b19695bc7e6` | 拒绝 | M、P |
| `a000:s0108` | `1dfd74887c49c8c271a2d148976c1e7b927b9dbfc3f324310dd9f331b30e4ce0` | 拒绝 | M、P |
| `a000:s0903` | `d8b54f9f2bf543b5889d80742c468a830cb7737694b44dd40e64deed0645b067` | 拒绝 | M、P |
| `a000:s0933` | `089cc66e219bf7b5dff4a7e3be9362265c243079ff5ac80b0d48777718c3515c` | 拒绝 | M、P |
| `a000:s0908` | `bbf32623c8d8b0e16bbb86f7c0cf8253b7b3807dd9f47d02d150ef953567fd6f` | 拒绝 | M、P |
| `a000:s0958` | `40d0b6cea94db1943be072946ec5932ef171b2e2c594424aac6928e61c86470c` | 拒绝 | M、P |
| `a000:s0973` | `6305a60c72d936b6072da658f5ecc64b6be4391a2ceb86dfb2ceef9802a6c70b` | 拒绝 | M、P；S2异常边未实现 |
| `a000:s0963` | `eb4f6ca955cf7f8cfe76576bac6fed0c9ee3213dc796c8f80a266f534582071f` | 拒绝 | M、P |
| `a000:s1003` | `a11a45a43e10cddf600de18c912f9a2b45827b878d94822b78fe4a325f8bd17a` | 拒绝 | M、P |
| `a000:s0358` | `c7998132e9cfa7a53647994b56ae9f5ad886ea676ed61dea9d983c4f4954e463` | 拒绝 | M、P |
| `a000:s0363` | `5171a653d654aaef8eceaafc8ee03a9d5f0b24a9528280dfbf992bcc80ad573d` | 拒绝 | M、P |
| `a000:s1038` | `237fa508b31d7d844cae0d909cea7da623e0842d380e1ee88bc48a586b587bcc` | 拒绝 | M、P |
| `a000:s1068` | `1fe2f3037c6c1f98c6617f6b534ea8a312cec2e7029c006e752dfe6a4d38f0e2` | 拒绝 | M、P |
| `a000:s1073` | `b7a87e08f49833653a4f55f909d652427f36316533aa79906a92c3525917a8e3` | 拒绝 | M、P |
| `a000:s0168` | `8ec9b181e26873f2ab16c34ee1f7ced0c350485c72acaa377d31a969554f1dbb` | 拒绝 | M、P |
| `a000:s0443` | `6cd748c00c4a94c445c0ea193dfa84bdb92533a2434dd18bd66b7e2f0b27c1df` | 拒绝 | M、P |
| `a000:s0878` | `638b69f709f9ee5a68b18452b419826cb3419d8561168cf43c1201155c55a581` | 拒绝 | M、P |
| `a000:s0888` | `ec4b654d359f4133e15570018d53ff4844208c754f5f6897f2bc7be2bc1e2ee6` | 拒绝 | M、P |
| `a000:s0918` | `6d3f2f932134a4c1f745f375229797fde821a2dcc48bcf58f619f712ed3851f3` | 拒绝 | M、P |
| `a000:s0948` | `efd523483e58f5a3f6eb41db20acc727daa223b80b1781aec8b73d02ed65a5f0` | 拒绝 | M、P |
| `a000:s1008` | `f61d4e2fe7a217c80a22a6547c5a0f47f5ec0c5e681c1be674c32a32e3fec179` | 拒绝 | M、P |
| `a000:s0923` | `5d4dff45a3d8e7127c3dce13394cd517859fd16895b6c3232ec3f17c3c384def` | 拒绝 | M、P |
| `a000:s0118` | `1b8ef720c335b078167ecbb96161deec9619b4ee5935c0891750ff7c202bff62` | 拒绝 | M、P |
| `a000:s0943` | `8c8a26e2e2db5d3d63b0cbca938ceff82ebd394541347afa3da05325726b098f` | 拒绝 | M、P |
| `a000:s0968` | `eca71d4b52a11b8a3876e39ac63e17713ad00a22204b676d884ac0b151220a5f` | 拒绝 | M、P |
| `a000:s0098` | `3857b2f5ca49072dcdf2ef29cbef9b9932220c5d046556c5aac6c5b5319a9085` | 拒绝 | M、P |
| `a000:s0128` | `fd8bdcfebd314e1ed56f6c51bf27cb7ee6b896e2e66f0fab0fe5b836475f2896` | 拒绝 | M、P |
| `a000:s0233` | `47b3d4765cae3e36c1fc79b68965c888e1d98dd979facc6cd7827daee0051523` | 拒绝 | M、P |
| `a000:s1078` | `a63a9661186b42e55d03cd2381aa4ad06755cb96ff9d721a04787b3fcfb648d3` | 拒绝 | M、P |
| `a000:s1083` | `e0b4623e336c1f16a5e288c20ea2dbf9e21829151929fef9612bb9001352115f` | 拒绝 | M、P |
| `a000:s1273` | `0f3da7a102245daf8e47064629ff912d286b29ec27d5e29d1274021966cba06a` | 拒绝 | M、P |
| `a000:s1303` | `f394470bf67fca4bc466b07505c4476dbfb04f07116fba071b9f64a8e25cc197` | 拒绝 | M、P |
| `a000:s1023` | `5fbb38da9c374e1875242e2bc733b534304e3c169c7ede3126746340cdc89bcc` | 拒绝 | M、P |
| `a000:s0103` | `2ce22cc24f3b79ef4085f05dde52b193e4d970d366798703013e8d9a5876c45c` | 拒绝 | M、P |
| `a000:s1298` | `5a02c7975fa406aa931885b576167246560e29b21d4c994a07ef7548eb4bc0c1` | 拒绝 | M、P |
| `a000:s0173` | `696c5736d149b72b6ea3bdaf18750f74dbefe7094aa7bb60326b316ad3dca407` | 拒绝 | M、P |
| `a000:s0198` | `2f345adcf5ae94dfe584728e879cec92683391ccfc1dd0c4a4dd0652380f4d8d` | 拒绝 | M、P |
| `a000:s0438` | `56f65281f68808ecf3a3a44ac8465c71ff9b1ec017088a5a356cabc59cbb99cc` | 拒绝 | M、P |
| `a000:s1013` | `00501c89af3d35ddd8c9a6d866280dfbe2cdae40b46dbb5c9cc5d363bdf11dd6` | 拒绝 | M、P |
| `a000:s0998` | `9d44e6c9a02d5d0091442a937a7453ab6aa9300bf373ae1a68d0c20dc77bec95` | 拒绝 | M、P |
| `a000:s1353` | `5cf40696b723ab55e0add11fd79e7dac532cf67b607ebb01ebeccd97f19ac030` | 拒绝 | M、P |
| `a000:s1348` | `0879a2a04dc781c7e1f9d7c71bbad1817c381a72f44896b49f98e42a30996ca0` | 拒绝 | M、P |
| `a000:s1358` | `653209b62cc4fca9f320d197bea303a9667bc057bfcc9c4a93a9ec864a232983` | 拒绝 | M、P |
| `a000:s1033` | `568e579a0f0624fff165d5a8d9304c829ba3be2d4b6e4b660e11dd28ca8ed081` | 拒绝 | M、P |
| `a000:s1043` | `b3b8317b5898b4d1329fea984c5d81ec4ef3d0083818adbe2e450a52bb973b4c` | 拒绝 | M、P |
| `a000:s1378` | `8bef421d8cc07ad2c8a39a55758791fc60bdb17ef541952c066ec7cca3a553be` | 拒绝 | M、P |
| `a000:s1388` | `4725aa7c4028f7b5753985a593aac9070458b497a2ca82561043cfadf2379778` | 拒绝 | M、P |
| `a000:s1393` | `febca46becffb3276b05c3e614728edad3b2f31273c8f8bfb3f8697419243634` | 拒绝 | M、P |
| `a000:s1398` | `9be3d9c46feae47378fc11534608a0abd41495beaecf885612463d6c6e182bc4` | 拒绝 | M、P |
| `a000:s1408` | `8cdfae290a2ce8af1021878f646d1dd14679f4fc8f54f89307e95837dcff5028` | 拒绝 | M、P |
| `a000:s0448` | `a6acbc86fdfbd4e6ee02d868d2a41697d2b48a30adee563119dae0b074e3457e` | 拒绝 | M、P |
| `a000:s0133` | `7675b68522dbbe6a608a68e987001e4f252c21f6efd16bb85f4f3d788077caac` | 拒绝 | M、P |
| `a000:s0163` | `6531608d68abe7d2003ce0799972be132aa32c11912d2a83f59bc64d21e4de21` | 拒绝 | M、P |
| `a000:s0193` | `6703a726db4ebf9d61caa7df27c7283b41ae288ea7b14dd5b7c329aff2ab928f` | 拒绝 | M、P |
| `a000:s0433` | `fdd5c76404ac97d1f23631fa41bffd6e572c0d8b8c57f3bd467e2c44ee3e641e` | 拒绝 | M、P |
| `a000:s0858` | `7f48ee52171c64a9b831ae91db66dcfad2bf0f4ab96839747f82b91a989daa5b` | 拒绝 | M、P |
| `a000:s1373` | `d6f02eefbf211a9b8d0eb1d7c4f6ffe5d5d0a21f992ddf67a2c2e306a4a2e1a6` | 拒绝 | M、P |
| `a000:s1446` | `709d1fcc61158683e5f560736147e278a4a83153be4b1785c254d2f5ba7c45c6` | 拒绝 | M、P |
| `a006:s0004` | `bfe9d0e04709f21fa49d9b558bf9cb9742d85b23bffbe44d71e96d718b988f3d` | 拒绝 | M、P |
| `a004:s0008` | `e6ffc60f0aca2289f5def2978c85244adcf1fae0f2793336fef1d8d308a852a7` | 拒绝 | M、P |
| `a136:s0002` | `4f5f08fef89d80b72bc5c0c7dc7d35d8297740a6b54586b8d0fd322b823d2d5f` | 拒绝 | M、P；字段绑定未证 |
| `a000:s0068` | `6ce22938feebdbd13edb852d2c4f06e8f22bce492c8c02fb4189748fa1e07c35` | 拒绝 | M、P |
| `a000:s0073` | `08995053b07df5053e168eb4f853d428fa905f62f1bd307a35d3a3266ea13968` | 拒绝 | M、P |
| `a000:s0078` | `8bf699798a7a5a42c80ed0feebd3239d98126e6f3e3e0180a65781434ffd8a08` | 拒绝 | M、P |
| `a000:s0083` | `9c2dcc015c549320b34962e8214edd3f39ac56486497391ce6f348a466572b83` | 拒绝 | M、P |
| `a000:s0088` | `e83da9174167dfaa89b358064e941811a3159c3df724674b90e1a4805ba623ec` | 拒绝 | M、P |
| `a000:s0348` | `9d0a52a46e752e011d7bba84dd81ca8fa9b909c4fdce9eaa86a01e5cd7399160` | 拒绝 | M、P |
| `a000:s0368` | `066679cde35d11c0683e34f00ed49a4a488f858e1309fcda5f47a7685b9cc098` | 拒绝 | M、P |
| `a000:s0883` | `3d2b722a5fc0082077cab9ad36b63244d602917cab5c9f14a2c2028664f3025c` | 拒绝 | M、P |
| `a000:s0893` | `a047d27213e5b9ceab027f91057ffc878c4c0b767a73048f79655677ff99c08f` | 拒绝 | M、P |
| `a000:s0373` | `11cfc87f351c738fe8384fe84d392e123c0fd64dc225ec4776abf0fb677645a7` | 拒绝 | M、P |
| `a000:s0898` | `45127c4a1ee606fd86ced315b8caaa556b760f90896af677dadaf9b6340d9ee5` | 拒绝 | M、P |
| `a000:s1746` | `77969b4ba974d57ab60c38beeaa494911e9305b9baf2a1e2a6010e01db88b059` | 拒绝 | M、P |
| `a072:s0001` | `120f49b3c0aef9d6c0d5fc3329fb3828fb30fe8910f081d75cefea42a30ee43e` | 拒绝 | M、P；字段绑定未证 |
| `a073:s0002` | `00874ef85f83191b515d7060771604ae5812ca19407e8d818b04869771844576` | 拒绝 | M、P；字段绑定未证 |
| `a000:s1845` | `2e50cdab6955525a45a39964245f7fd39013bb0ff9b95459fdf8ea31a14c15b8` | 拒绝 | M、P；字段绑定未证 |
| `a000:s1857` | `54cb0bee875af79a449c9a39521be5cdd3f7bb827b8b1feea7dceb4b52b99637` | 拒绝 | M、P |
| `a000:s1869` | `0873072ca2c1d797fa72f50374f34e91ab8d09dcd0ef95ea914798b5aca1391d` | 拒绝 | M、P |
| `a057:s0004` | `ba1bda59734aa59c2a97b09ac36a87acb142baf9c2b4364a2a0a396e3641b7f0` | 拒绝 | M、P；字段绑定未证 |
| `a122:s0029` | `6ce4e60fb2979fc1fc7ea04158dc934ad749e3e83bfad0d92b1cedc380e4ec78` | 拒绝 | M、P；S2异常边未实现 |
| `a123:s0014` | `eeff3c972f3c04f17ea4cd75fe854d616fd5f6fc3d2eb14fcc5d00dec5431501` | 拒绝 | M、P |
| `a127:s0012` | `1f739e6de0d965574c0d8dc0d1f1577662e2c9c4a9e09b4254e1147caa9c4f93` | 拒绝 | M、P；字段绑定未证 |
| `a129:s0012` | `e9b3c2bcb8459aecbefc8070d562f71659d84074a4a44bb67f158d1a2f9758f3` | 拒绝 | M、P |
| `a131:s0002` | `d34d8cb0263703204ad4e6b798744a0f95566b9d8dd6c34564e5a388da1488f6` | 拒绝 | M、P；S2异常边未实现 |
