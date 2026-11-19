# Host Store V3 A2 可见性决议与 A2.0 实施计划

## 绑定与阶段结果

隔离分支 `codex/primary-host-v3-runtime-slot-20261119`，干净基线 `32fed220c5f0e648d3bc9d856e0ca023cc5b39fa`，tree `0bc286500117dc1daff35fac9d87551e970d94f2`。原设计 SHA `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。本轮先通过独立计划复核冻结下列决议。后续开始改源码前重核当前分支、基线文件和允许路径。若并行五项读投影已接受，允许显式重钉该合成 HEAD，但不得覆盖或重放对方 diff。 [原设计 §6.4](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:496>) [原 RUN 只读集合](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1240>) [原 §6.6](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1565>)

- 结构源 `host_store_schema.py` SHA `e1fa5a09a299cbebcb9af1fa0a9d971e9d5905dc192ef53653820738e9833f0d`；重建 `host_store_legacy_rebuild.py` SHA `a35511c53c8078d979ec7f3b7a9ccd28f808deecdcbe79dfa1dc722ebe343a77`；旧入口 `host_store.py` SHA `ec1a7e9739c59b2a62c5b74360f8a3ed26946f5391995313eee27bcc83533607`；当前读回归 `test_host_store_v3_operation_registry_reads.py` SHA `ae6fb76ca2745a80c5be0f1b4af7b7a1ecf2e2fd1d6e35b6a88b6398b9f6a8b6`。
- 已接受 A0 方案 SHA `abe60f019c4c12e6d5cdc4cb1a334b6c1e282eb8bb22546dfb726d685f9f4cb4`，A1.3 方案 SHA `5b8197e15134fc7e25e50fd88868ac12ce97f88c25ce471324af8779e61f2ecd`。独立可见性结论 `6047fe7fd44bdcb0428ea5ddd541f9f008bc44de1fe34e0913c138d27a3e01c3`，合成 SQLite 原生结果 `034c9cf57cf3485c4d3ffa61b205d0a2c6145c6494ddbc4b769b261ddb6c6461`，生成脚本 `1992aa7ed3e454c26c6f8805d689ccfb692d033dd54a0e12ecc7094cba0ae04a`。 [源与证据矩阵](decision-evidence-20261119.md) [SQLite 结果](a2-native-visibility.json)
- A2.0 提供一个真实、唯一的正式启用前 V3 候选 catalog。用原 DDL owner 在两种真实旧库变体重建或空库初始化时产生该结构。收紧 seed 验证并由已接受的真实 `SCHEMA_VERIFY_V3` 路径读回其新摘要。继续以原 P0 入口返回 `NOT_ACTIVATED`，后续阶段接入 RUN owners、真实 authority、receipt/epoch 和对外启动。

## 架构裁决

新增 `runs.run_visibility`，闭集 `ORDINARY|PREPARATION|OUTCOME_VISIBLE`。普通旧值和普通创建均为 ORDINARY，普通只读显示 ORDINARY 和 OUTCOME_VISIBLE，普通 mutation 只能写 ORDINARY。物理 PREPARATION 父供原 outcome escrow 的即时 FK 使用，外部 EXACT_ID 和各种列表把它与物理缺失等同。专用 owner 能分辨隐藏或已发布的原父。OUTCOME_VISIBLE 的持久来源使 escrow purge 以后也不会滑入通用 mutation。无安全的旧十九列复用方案。原合法长确定性 ID 继续 ORDINARY，原来的 CREATED/v0、metadata、owner 退化匹配、REAL 和时间文本保持原值。 [旧长 ID 真路径](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/run_registry.py:200>)

采用 A0 的“物理占位而没有逻辑公开运行”解释 §6.6 前两行。用 runs 级持久证据替代 A0 计划 L32–36 中普通 RUN 读取需 JOIN escrow 的指令；保留同快照隐藏、后继无发送资格和物理 purge 顺序等原语义。RUN 业务 read set 仅 `runs`，共同 owner 在同一个 SQLite 快照另读既有 singleton epoch/receipt head。历史原设计的五个 V3 新增关系和即时 FK 都继续有效。第二方案需要 tombstone 以及实测第三个普通读表，且单独 escrow JOIN 在删除后暴露隐藏父，因此本计划不选它。 [A0 对待占位和普通入口](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-receipt-codec.md:32>)

NO_IO reserve 以后由唯一 broker 在同一事务先插入 `PREPARATION/created/v0` 再插入 exact 12 个原持久 authority 字段所绑定的 escrow。只有实际验证完整 PG CONSUMED readback 的正式次序才可发布。一个 SQLite owner 在同一交易校验完整 slot identity、原 SEND_INTENT state、原 escrow version、当前 raw row lineage，把 escrow CAS 至 COLLECTING/+1，再将原父 `PREPARATION/created/v0 → OUTCOME_VISIBLE/running/v1` 并只设置真实 started 时间及获批字段，最后同事务 append operation receipt、CAS writer epoch/root。任一步失败回滚整组。同 key+bytes 在新连接读确切已提交历史而不再执行 CAS，异 bytes 冲突。触发器核对本地可见性转移及结果 escrow 状态，PG/receipt/外层 authority 仍是未来 handler 负责。原 slot version 会随合规恢复变化，不能把合成样本的 COLLECTING version=2 变成普遍规则。

## A2.0 精确落盘改动

`_HOST_STORE_V3_LEGACY_TABLES_DDL` 的 runs 原 `row_version` 行之后、原取消 CHECK 之前新增下列字面片段。列序为 cid19，即第 20 列；原 cid0..18 和全部旧索引不变。

```sql
    run_visibility TEXT NOT NULL DEFAULT 'ORDINARY' CHECK (
        typeof(run_visibility)='text' AND run_visibility IN ('ORDINARY','PREPARATION','OUTCOME_VISIBLE')
    ),
    CHECK (run_visibility='ORDINARY' OR
           (run_visibility='PREPARATION' AND state='created' AND row_version=0) OR
           (run_visibility='OUTCOME_VISIBLE' AND state<>'created' AND row_version>0)),
```

把以下两个主库触发器放在同一 `_HOST_STORE_V3_FINAL_DDL` 末尾原 `PRAGMA user_version = 3;` 前。沿用静态 `_execute_schema_ddl` 逐条事务执行，用原 sqlite3 parser 识别完整 `BEGIN…END`，不改为 `executescript`。两个新触发器 ACL/生命周期与原表一样由唯一 owner 和 exact catalog 管理。

```sql
CREATE TRIGGER runs_visibility_no_direct_publish
BEFORE INSERT ON main.runs
WHEN NEW.run_visibility='OUTCOME_VISIBLE'
BEGIN
    SELECT RAISE(ABORT,'HOST_STORE_RUN_VISIBILITY_TRANSITION_INVALID');
END;
CREATE TRIGGER runs_visibility_promote_only
BEFORE UPDATE OF run_visibility ON main.runs
WHEN NEW.run_visibility IS NOT OLD.run_visibility AND NOT (
    OLD.run_visibility='PREPARATION' AND OLD.state='created' AND OLD.row_version=0 AND
    NEW.run_visibility='OUTCOME_VISIBLE' AND NEW.state='running' AND NEW.row_version=1 AND
    NEW.run_id IS OLD.run_id AND
    EXISTS (SELECT 1 FROM main.run_outcome_escrows AS e WHERE e.run_id=OLD.run_id AND e.state='COLLECTING')
)
BEGIN
    SELECT RAISE(ABORT,'HOST_STORE_RUN_VISIBILITY_TRANSITION_INVALID');
END;
```

`runs_visibility_no_direct_publish` 禁止任何直接出生的 OUTCOME_VISIBLE，`runs_visibility_promote_only` 禁止普通转来源、隐藏转普通及已发布降级。列约束继续禁止停留为 PREPARATION 时把 state/version 偷换成业务运行行。由于即时 FK 要求父先插，单表约束允许事务内部短暂孤立 PREPARATION。原封存 seed 增加 `UNION ALL SELECT 1 FROM main.runs WHERE run_visibility <> 'ORDINARY'`，在没有真实 receipt/activation 的 epoch0 闭合上下文拒绝已提交阴影父；未来 activated 常规准入须独立核验 escrow/receipt 对应关系。专用写 handler 的 exact CAS 负责完整 run 不可变字段、slot identity、先后和回执。通用代码禁止拿 `INSERT OR REPLACE` 或删除重插绕过来源保护，现阶段没有允许这样调用的运行 entry。

`_COPY_DDL` 的 `INSERT INTO __v3_runs` 原最后列后显式追加 `run_visibility`，原 `SELECT …,0` 后显式追加 `'ORDINARY'`。保留原普通分支、原 NONE/LEGACY_TERMINAL 赋值、五表 backup/compare 及交换顺序。现有 `_verify_new_fields` 从 `table_xinfo.dflt_value` 检查新列为 ORDINARY 并给所有行验证；在 rename 前后保留这个实际对照。确认已提交升级按原 `verify_legacy_host_store_v3_upgrade` 在 fresh reader 比对新结构、旧备份和旧内容根，不另加公共迁移函数。历史旧有 V2 业务行为原样，源码两种实际旧 SQLite catalog 都是 `user_version=0`，无新 user_version=2 放行。 [实际重建和片外备份](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_rebuild.py:74>)

### 新目录身份及过渡

原 `da0047f565e8daa3906af65ed78120ec39e7ca7bb0e31385e901ec0ea42988d1` 只作为失败反例。独立 SQLite 3.50.4 在上述字面 DDL 上重算新 `_V3_CATALOG_SHA256 = c07bd62f895316d65bce8341c9cdd61ffe299a1c0e51ea0b78c1706a555db750`。空库及替换表 rename 两路完整 catalog 相同，57 条变为 59 条，仅 runs 原行改变加两条触发器，原 FK 逐列读回相同。前像仍是 `SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name` 经已有紧凑 ASCII JSON。代码只接受新摘要，仍要求 `user_version=3`，版本数本身不会通过分类；有旧 preactivation V3 文件时留原样并拒绝，目前只在新建合成空库/原授权旧0副本上建新形态。不自动升级、drop、清理旧 V3 文件，不允许同树在旧和新 digest 之间 fallback。

`runtime_broker_handlers._verify_schema_v3` 已通过 schema owner 真校验并导入唯一摘要，运行码无需改，原 CBOR shape `{0:3,1:3,2:bstr32}` 只更新应用测试里独立 `_SQLITE_CATALOG_SHA256` 常量。原 WriterState 十九列、epoch0/zero M、read-only handler table sets、静态 framing 或旧 backup schema/语义摘要无修改。新 schema 源字节使未来真实 static schema/deployment 值必须重新测量，原历史证明保留为旧精确身份，禁止在尚无完整 44 项和部署证明时产生新 M。 [真实 schema readback](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/runtime_broker_handlers.py:48>)

## A2.0 写集与原生验收

源码只允许 `dayu/host/host_store_schema.py` 和 `dayu/host/host_store_legacy_rebuild.py`。验收只允许原 `tests/application/test_host_store_v3_schema.py`、`tests/application/test_host_store_legacy_rebuild.py`、`tests/application/test_host_store_v3_operation_registry_reads.py`。验收后可补 `dayu/host/README.md`、`tests/README.md` 的现行入口。经控制者批准后另把本决议作为单独 plan 制品提交，源设计原件的修订位置是 §6.4 literal `__v3_runs`/两触发器/种子及 §6.6 两个逻辑无 run 案例；不要回写旧 accepted evidence artifacts。禁止改旧 HostStore、普通 run registry、runtime handler 源/包装入口、原证据 fixtures 或 PG；若并行五读 tests 已写同文件，只合入本次唯一 digest 更新。

1. 两个原生入口分别用独立合成 SQLite 3.50.4 / WAL FULL FK，真实重建复制覆盖当前五表和 pre-real-cancel 两种原0 catalog。覆盖合法普通 CREATED/v0、短随机样式和长历史确定性 ID、非空历史文本 metadata/时间、owner REAL/NULL 与原 terminal lineage；四个其他表与 runs 原列的内容根、行数、值及 storage class 一样，所有复制行实际 ORDINARY。直接在 staging 比对 `table_xinfo(runs)` 末项 `(19,'run_visibility','TEXT',1,"'ORDINARY'",0,0)`；对照新 catalog exact 59 tuple 及原 FK/index/check。保持真实 backup/rollback 及提交 ACK 丢失后新连接确认的原测试链。
2. 同字段默认值与显式 ORDINARY 物理一致，拒 NULL/整数/BLOB/拼写变体或 PREPARATION 错 state/version；拒真正 OUTCOME_VISIBLE INSERT、ORDINARY→任一 outcome、PREPARATION→ORDINARY、缺 actual COLLECTING 的 promote、OUTCOME_VISIBLE→其他来源。用原 FK 先探缺父再事务内父+slot，模拟原 SEND_INTENT/COLLECTING，演练 literal trigger 只接受原父 + RUNNING/v1 同事务。测触发拒绝稳定 SQLITE_CONSTRAINT_TRIGGER 及固定文字并验证事务回滚。本轮只用 synthetic SQL 表示未来 owner 的位置，禁止作真实 authority 或业务操作验收。
3. 旧 preactivation V3 反例由原冻结 `runs`/非触发器字节重建，独立校验真实旧 hash `da0047…` 及 version3 后调用新 verifier、seed、A1.3 schema handler、legacy upgrade-readback 分别拒绝；字节/行/原目录不动。测试侧可在 fresh synthetic file 中从新 DDL 精确逆转这两个明确片段并在写之前核对恢复的旧 SHA，生产不导入该路径。另测仅删其中一个新 trigger、篡改 default 或 FK 且 user_version 同为3时的原 SCHEMA_DRIFT。新 catalog 下无 escrow 但有 PREPARATION 要由 seed 拒，而 catalog-only read 继续按约只报告 schema。旧 legacy 入口仍拒真正 V3。
4. 独立复算两个 authorized 新旧 catalog SHA，核对 COPY preserve/no new tables、所有失败无半成品，确认 A1.3 RUN 缺项清单、A0/A1.4、静态代际围栏和 P0 包回归。Ruff、Pyright 和改动源码的分支覆盖不低于 80%，独立代码审查关闭 H/M/L。没有 runtime 发行或部署操作。若当前 checkout 的旧 golden 文件存在未知活动状态，本 slice 无权处置它。

## 后续实现顺序

1. A2.1 单独复核与实现只读 RUN_READ / RUN_LIST。私有类型 `HostStoreRunVisibilityV1` 只接 exact SQLite TEXT 枚举，物理读 DTO `HostStoreRunPhysicalRecordV1` 含原 19 字段 + visibility 一次解析。公开既定 `RunRecordV1` 仍只有 19 个字段，ACTIVE/FILTERED/ACTIVE_FOR_OWNER 与 EXACT_ID 读取只访问 runs 并过滤 PREPARATION。排序 `created_at COLLATE BINARY DESC, run_id COLLATE BINARY ASC`，原 OwnerIdentity NULL 退化相等以及 exact 原时间/REAL/metadata 字节。已授权 RUN governance 能见 OUTCOME_PENDING_COMMIT，普通 ACTIVE 与 cleanup 取成员范围需按原 caller 验证后冻结。公开 row root 绑定选中的完整 19 字段和有序行列；内部 20 字段物理根将 visibility 纳入真实写前/后像，禁止用公开 root 替代。冻结两个域、CBOR 序号、最大值/失败条件、peer 及 same-snapshot writer observation 后才启用这两个 compiled handler ID。
2. A2.2 单独冻结普通 RUN mutation 全路径。旧官方 V3 入口留拒绝；同时接通唯一中心 owner 的 create/ensure/transition/cancel、historical readback、orphan/shutdown、pending/outbox 和 session clear 成员选择与重检。普通写以 ORDINARY + 原 state/version 保护，隐藏 physical ID 与普通 create/ensure 冲突，已发布 outcome 仍由 specialized path writer；只读不泄漏隐藏详情。首次 A2 按 session NULL 限制避免引入 session 授权。正式选保留/清理先闭合精确 reserve 回执及永不重新认领原 ID，已删除 PREPARATION 不构成新发送资格。
3. A2.3 才把真实 PG 带 13 项原 authority、SQLite 12 项 escrow、唯一写 owner、完整回执和启动链组成原 NO_IO→SEND_INTENT→PG consume→publish。正式方案明确 `CONSUMED` 到 immediate single-use provider-client entry 与本地 publish fsync 的交界，保留 PG 原单次 consume、不可逆 UNKNOWN/MAX/no resend。所有同 key ACK 路径用真实独立进程 kill/恢复、精确原回执、容量与 protected cleanup 证明。首次合成验收只用可计数的空 I/O provider 替身，普通启动仍单独验收。 [原跨库顺序](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:448>) [恢复规则](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1543>)
