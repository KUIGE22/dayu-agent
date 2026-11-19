# P2 实施方案 R2 补充

本文覆盖原 `p2-plan.md` SHA-256 `e581a8666ddafcbfc529ae7cb14a48599a90e1606234f9ad2a4f5e8407a0d0d4` 的并发、租户和历史校验条款；其余内容保留。实际工作树 `Primary-Host-V3-Runtime-Slot-worktree-20261119` 分支 `codex/primary-host-v3-runtime-slot-20261119` 已复核干净，HEAD `43d6407545e9d99854fa91cb6ea38049d7783d46`，tree `a9fbfc7d8dddec64268a9a41f14f95eef2b00e98`。P1 实装提交 `1b5dbc1a98089beb0e3b4e4a2cade1f514bc5ff7`，tree `a46a2e7222b0c45038c7c34ed04b056a17511644`。真实 P1 验收 1 项及原回归 3 项通过并清理，`attempt.ZcY4lx/validation.json` SHA-256 `d7212eecd827812c184bebdb381fcfe702be7172d060cf05437864f32b9819ce`。P2 十四项已逐文件核实际字节和原 fixture AST 顺序，有序 NUL 分隔 SHA-256 `ea6723eaba2ed44ba3457c4ab041f9e1f06fab0d4ead2e813405dcdafb676bb4`。实施计划在该已接受基线上交接，P2 尚未安装或原生运行。

## M1 · 同一写入快照先验证既有持久结果

初始新物理 RR READ ONLY 保持；它的 ABSENT 只说明该快照。在新写连接开启真实 RR READ WRITE 后，`materialize_cohort_v1` 校验调用身份，必须先在同一写入根事务快照内调用和独立读取一致的私有、非加锁、无 DML 的完整历史验证器。它本身与外层 READ ONLY/WRITE 上下文检查分开，以便共享。FOUND 直接返回既有原回执，不检查 head=1、不调用原材料化、不执行任何写；CONFLICT 直接拒绝；ABSENT 才核当前活跃租户并调用原 `_materialize_staged_o16_cohort_baselines_v1` 一次。同一写根的 WHERE/作用域参数与初读完全相同。新生成或既有 FOUND 的对外成功均以独立新物理 RR READ ONLY 再核实。保留原 R1 一次严格同键重试、已知失败处理和 commit unknown gate。禁止把一般 23514 翻译成竞争或把原校验失败当作成功。

新增原生 barrier。B 经正常入口在真实只读连接取得 ABSENT 后，挂起在关闭该连接与新建写连接之间。A 用产品入口提交同一 cohort，走真实 BUY/结算 worker 完成 O15，实际观察 O44/Q74 和同一 Q15 head 已推进，并保存 A 的独立冷读。之后释放 B，B 同一新写快照看到 FOUND，仍返回 A 的 exact 历史结果。B 开始写事务前须证明 A 的 native COMMIT 和 O15 新头已可见。用原表 xmin/行全像和目标连接的私有原材料化调用检测证明 B 零写、无原材料化调用；可借隔离测试中仅作否证的父头条件、日志或触发观察，但必须同时通过真实正常竞态。最终 R1 的真推进和本 barrier 可共享同一条下游业务执行，不要求两次昂贵生产链。

## M2 · 独立主体验证、实际活跃租户与历史只读

P2a 合成验收先运行原 53 和 P1，随后在同一独占库真实建原 `organizations(id,...,status='active')` 及两个非特权预配 LOGIN，再装 P2a，继而由原 W01/QP/C13 生产者准备父输入。P2 安装器读取当前本库实际角色/OID/成员和已存在组织，核实两行绑定并保留原 FK。绑定表管理员独占写，仍 ENABLE/FORCE RLS。只给 `dayu_platform_function_owner` 精确 `SELECT(access_kind,login_oid,login_name,tenant_id)` 和 `SELECT` policy。policy 明确绑定 `login_name=session_user`、`login_oid` 等于 `pg_catalog.pg_roles` 该 session_user 的确切 OID。策略自身无需亦不读取任何 `app.tenant_id`。无业务组 ACL，无 PUBLIC/audit/app/SYSTEM 直接绑定表访问。

每个受限门进入后先验原入口上下文、实际登录和独立组成员等 R1 条件，按绑定表的 session_user/OID/access_kind 精确取一行，比对所请求 tenant_id；完成后才由 definer `set_config('app.tenant_id', tenant::text, true)`。由请求、预先写 GUC、身份字段、SET ROLE、同名异 OID 或未授权角色不能建立绑定。原 `organizations` 现有 F0 FORCE RLS 策略使用可信 GUC，原 owner 有 `SELECT(id)`，未授 status。P2a 仅新增确切 `GRANT SELECT (status) ON TABLE dayu_platform.organizations TO dayu_platform_function_owner`。授予人是原表 owner，无 grant option，既有 F0 policy、组织/Jobs ACL、四锁策略、关系 OID 和策略 OID 保留，只为当前真实列资格读差一列。P2 安装/重入在原锁内同时核原 `organizations` 目录及上述精确差量。原 P1-only/F0-only 目录验收保持原约束，P2 不伪称本 profile 与其物理目录相同；P2 存在时使用明确 P2 profile 复核。

在完全相同写 RR 根内，用现有原 RLS 做 `SELECT status FROM dayu_platform.organizations WHERE id=p_tenant`，须见唯一真实 `active` 行，才允许新增 R21 或调用原 O16 写。不得信安装时状态、绑定副本或请求，也不另起查询事务。审批的外层写入口即使重入也要求当前 active；对 O16 已存在 FOUND 的准确回执，允许仍具有效原绑定的已禁用租户以历史路径读取，并仅可读以前同 scope 的完整有效记录，不能进入任何新写。独立历史读看见缺失时，只有 active 且授权同 scope 可获 ABSENT；disabled 缺失给固定拒绝。仍验证授权、范围与完整性，disabled 也不隐藏已发现的完整性 CONFLICT。

原生负例先在 active 为某 cohort 写入成功证据，提交真实管理员状态转换到原 `disabled` 列值，再用独立已授权 RR 连接开始旧 scope 与新 scope 调用。旧完整回执只读仍可确认，fresh R21 与 fresh O16 均拒绝且无经济或审批写，连假造 `app.tenant_id` 一并测试；状态恢复为 active 后同一权限、同一未写 scope 能真实通过。这验证当前快照查真实组织状态而非只按绑定或 GUC。政策检查继续覆盖留有组却删掉绑定、撤销实际 membership、角色改名/重建等。

## M3 · 冷读重证实际财务输出

原 Q02 baseline writer 的 `execution_bytes` 承诺 scope、发行分支和 input fingerprint，它没有承诺 Q22/Q23 的财务输出摘要。原 V2 ID/行 SHA 与 canonical/receipt 验证仍保留，但单靠它们不能排除自洽改写。P2b 必须增加共享纯历史投影，直接比较原输出，不新增惯常的结果表、密钥或回执格式。输入仅使用 R1 范围核实后的两类原 Q02、原发行时 exact SEALED QP 与其不可变政策来源。历史股数/现金、持仓批次、transactions/postings 和 1 号时点来自捕获 bytes，原权重、理论目标、每个合格/缺价状态、reference、整手与 FIFO 容量来自历史 canonical 文档及其绑定的原来源。用原 Q22 的 QP 全键和第一份文档 policy identity 取得同一已封存原 QP 并验有效 seal 收据/元数据；整手若不能由一套冻结的 Q02 成员字段直接取得，就通过已绑定的不可变 QP 单元策略原工件精确解析。禁止 query 当前价格、状态、Q15 head 或带锁原规划器。

以原 `_allocate_staged_o16_opening_v1` 及其原 fee helpers 做数值真值，复用原 immutable 选择函数，例如 `_select_staged_o16_opening_sell_lot_v1`，给它从原历史行包络 decoded 的完整 native 所需输入。先检查现金余额减预留、历史持仓/估值的 NAV、原权重计算的目标、与原单位整手/来源的绑定，不能接受请求或 Q23 的财务值作为输入。按原 writer 的发行分支辨识单合格 fast path 与 C13 分支。fast path 一次核原分配；C13 分支先原序 SELL，再原序其它合格，逐行扣费用/购买支出且不把卖出收入当预算；不合格强制原 UNIT_INELIGIBLE zero-delta。按原 C13 输出序比对每行 current/target/delta/side/risk direction/lot_size/reference/cash/hold reason/eligibility 和与 Q22 有关字段；随后仍重算原 V2。若共享历史解码或投影需要新增 private helper，允许放入 P2b 文件并在验收前完成，保留原十四项字节和费用/指标主算法。现有 Python R20/R21 函数和独立 oracle 可用于跨语言验收，但不得暗自替换原 PostgreSQL 规范。第一实现必须以真实 retained bytes 证明这一来源和数值映射，若不能证明则冷读禁止给 FOUND，P2b 未通过。

新增独立合成负例。保持原两个 Q02、生产者回执、范围及创建时刻不变，将一件可执行 eligible BUY Q23 改成表约束允许、经济字段内部自洽的 HOLD，使用原 V2 SQL 重新生成该父与全体子行关联摘要，让范围、物理键与原 V2 都通过。应在新增历史分配比对处得到 CONFLICT。故障夹具仅触及一次性验证库或回滚探针，不能给正常运行账户写权限。应同时通过单合格分支、混合 BUY/SELL/HOLD、原 SELL 预算先行和真 Q15 后推冷读。
