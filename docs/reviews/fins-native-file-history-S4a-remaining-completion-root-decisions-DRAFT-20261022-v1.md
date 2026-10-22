# 剩余 S4a：Root 候选裁定 v1

状态：Root提出的规划裁定，供一体化v2和独立双审；不是已接受原文、代码授权、full S4a或业务验收。父v8/v3不改。预算冻结源不读写。

## G1：采纳来源一致的时间分层解释

首次prepared/after冻结时完整检查before/prepared/after所有nonnull引用每次出现。终态只重核持久journal可枚举的targets/assignments/delete prior/read_attempt refs及真实record/policy绑定，不打开current，不恢复已清理metadata原bytes。父v3§8/8.1已允许候选删除且终态不判旧FS/current；不得借终态把历史首次冻结义务删掉，也不得称终态重新证明了未保存的全部旧出现。

## G2：选择精确ref值token拼接规则作为待审新增规范

不能把整文件canonical序列化冒充prepared原bytes。候选规则为：先用实际strict codec完整验证prepared原UTF8 JSON，再以结构路径定位本批assignment对应source/rejected files[index].native_history或processed file_history[filename]的完整JSON值token span。只改已存在合法slot，不新增key/文件/inventory，不用字符串搜索猜位置。每个替换值只用实际encode_native_file_reference产生三字符串对象，再按UTF8 ensure_ascii=False/sort_keys=True/紧凑separator/allow_nan=False且无尾换行编码。按原始span升序单次拼接，各span互不相交；所有span之外逐字节保持，包括空白、数字词法、key顺序、Unicode转义、无关业务字段和未知文件。无assignment文件必须raw完全不变。拼接后再strict decode及全部位置/record/after cap验真，比较candidate精确raw与唯一expected raw；不得只深度语义相等。多次patch不改变原offset，不做统一格式化。

这是为消除G2未定性的新增候选规范，不能谎称父文档已打印该字节算法。实现可用有界private结构span helper，不新增publicDTO/wire/schema/API；必须支持严格codec原来接受的JSON词法，不能额外拒合法深度/转义来省解析。S4a存储gate独立派生精确expected并检查；S4b实际producer必须用同一规则，真实staging替换/FSswap仍归S4b。评审若发现新算法超出双文件或依赖边界，明确回报，不擅自新增模块。

## G3：补读实际FS owner，优先保留S4a终态边

不把DONE永久后置以缩小全部剩余S4a。请从新增冻结的_fs_storage_infra.py、BatchToken和fs_batching_repository.py读取真实固定路径、token_id、事务journal/备份/cleanup语义。候选可行方向：METADATA_COMMITTED已是仅由未来S4b物理提交窄入口才能生成的durable事实；S4a在此事实之上只核本operation的固定本地残留absence，成功后窄CAS到DONE，不实际执行FSswap/删除，不信caller cleanup_ok或传入路径。候选残留包括native operations/<op> body/candidate根、repo_batches/<op>（含transaction.json）和repo_backups/<ticker>.bak.<op>；精确拼法和范围必须以实际源码证实。native journal/policy/records不删除，remote staging版本保留不构成未清理。METADATA_COMMITTED→CLEANUP_PENDING可以记仍待本operation cleanup，CP→DONE/MC→DONE必须所有允许残留的完整absence在固定owner/祖先身份下验真。原型wire只作synthetic局部测试，不当真实FS成功证明。

必须检查：这些固定路径能否穷尽父文档所指本operation临时FS树，native op id与真实BatchToken id如何绑定，父目录缺失/符号链接/未知alias/重用/并发写者/响应未知的错误分类，既有FS journal是否必须仍在时的exact绑定。实际S4bguard是跨进程前提，本地RLock和absence扫描不能虚称原子guard。若穷尽或绑定无法由现来源证明，显式保留G3并给精确缺源，不临时加可伪造receipt或声称full S4a已完。

## v2验收与权限

只产出一个涵盖全部剩余S4a的一体化v2，修订v1受影响段、责任矩阵、资源/状态/故障/正反例及后继owner；v1保留不变。Root裁定文档仍须独立双审再可能成为规范。实际预算代码独立接受及fresh final disk冻结仍是未来coder依赖；本轮不读取它。不得修改代码、原设计、父plan、README、controller、index/HEAD或运行SDK/PG/network。
