# Q60-FORMAL：正式基线上的共存阻断

> 本页保存受控扩展裁定前的真实旧闭集反例。owner 已于2026-11-25授权新增显式扩展目录机制；
> 因此下述阻断不再表示缺少修改授权。未声明扩展时的拒绝与回滚证据仍是必须保留的默认路径回归。
> 受控切片和真正0010前驱实证见 `controlled-extension-work-unit.md`；不得把此历史清单改标为正式安装通过。

## 结论与边界

2026-11-25：**`BLOCKED_F0_CATALOG_COEXISTENCE_REQUIRED`，未完成正式安装，未完成正式端到端。**

动机成立：真人动作必须依赖可重复部署的原始证据链，而不是诊断 bootstrap。
但 M3 的安装解耦只解决了独立0009的准入，不改变 Q60/Q68/Q69 本身对 `dayu_platform` 的目录影响。
本次按 owner 的第(5)条保留阻断，不创建能执行诊断闭包的 init 插件，不改原 lease/ARC 守卫、ACL、F0 或固定 SQL。

## 独立清单与原件

`manifest.json` 固定本工作单元的双版本头、P1 原件、三个根表原始 CREATE 块、已验收 M3 清单，
并按 SHA-256 引用原结构闭包的完整清单：

- 原件 P1：1412633字节，`e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac`。
- 结构闭包：68张 P1 表、5张既有父表、316条 FK、2610个按原编号排序的源块。
- 结构清单：`../m3-f3-predecessor-20261125/structure-manifest.json`；每个选中块和 FK 都有独立摘要。
- P1:62／70／71 分别为真实 Q60／Q68／Q69 建表原字节，不是合成最小替代表。

清单显式为 `installable=false`、`execution_plan=null`。原编号顺序只是可重现结构投影，
不是正式安装顺序；缺少获批共存契约时不能把 guards/roles/codecs/writers 的不完整结构闭包包装成安装资产。
清单的纯读取测试重算上述来源和反例摘要；原审计器重算全部结构来源。没有新增可执行安装 SQL。

## 直接根因证据

1. 原 `_f0_baseline_relations.py:154` 扫描整个 `dayu_platform`，不是只检查原表的投影。
   同文件`:227`从冻结 `_EXPECTED_COLUMNS` 查表，未知表立即报 `MIGRATION_DAG_ORACLE_MISMATCH`；
   `:339`还要求完整表集合相等。
2. 独立0009的目录在 `dayu_human_session_v1`，所以它能保留旧基线；Q60 三个根表则仍在上述闭集内。
   因此换成独立版本表、改变插件顺序或持锁不能改变拒绝条件。
3. 不能把“先执行成功，再不运行旧校验”称为保留 F0：原 `_f0_installed_receipt.py:225` 的 I 态也拒绝未知表，
   原 `_f0_alembic_admission.py`对同头操作仍复核实际目录。I 态部分是直接源码证据，**本次没有伪造 I 回执或做 I 态运行验收**。
4. 闭包还经 Q69 → safety receipt → invocation result → Q01 到原 ARC 精确列组；
   P1:2044要求的 original invocation attempt/fence/token 列不在原0008，不能删除 FK 或换 lease/ARC 守卫来消除它。
   Q01 可与真正 F0 原件同源复用，但这并不能解除平台闭集。

## 本次真实 PG 反例

`tests/integration/investment/test_b0_q60_formal_boundary.py` 新建独占 PG16，
逐个运行原八份 Alembic revision，再经正式 M3 插件安装独立0009；无 stamp、无诊断 bootstrap。

三个参数化反例各自：

1. 保存原 F0 完整基线回执、M3 原始目录行的规范 JSON、公共0008和私有0009两个版本头。
   M3 快照包含 namespace、关系、列、约束、索引、触发器、策略、类型、函数的所有目录字段（含 OID/ACL）。
2. 在原迁移锁和一个根事务内执行对应真实建表块，确认表实际存在且 M3 仍通过原准入。
3. 调用原 F0 校验得到稳定拒绝，让异常退出根事务，而不是保存点回滚或只回滚最后一个语句。
4. 新事务断言新增表不存在，双头和上述目录字节完全一致；再重放 M3 正式插件，字节仍完全一致。

这证明的是**真实阻断与反例事务回滚**，不是 Q60 正向安装、Q60 重复安装或完整 Q60 安装器的中段失败验收。
后三项都没有通过证据，清单对应标志均为 false。

## 实际命令与输出

所有命令均先执行 `source .venv/bin/activate`。

```text
$ python -m pytest tests/integration/investment/test_b0_q60_formal_boundary.py tests/investment/test_architecture_boundaries.py -q -s --tb=short
Q60_FORMAL_BLOCKED: human_decision_briefs; real 0008+0009; root rollback + M3 replay; both catalog/head bytes unchanged
Q60_FORMAL_BLOCKED: human_decision_brief_inputs; real 0008+0009; root rollback + M3 replay; both catalog/head bytes unchanged
Q60_FORMAL_BLOCKED: human_decision_brief_precedence_traces; real 0008+0009; root rollback + M3 replay; both catalog/head bytes unchanged
280 passed in 11.74s

$ pyright tests/integration/investment/test_b0_q60_formal_boundary.py
0 errors, 0 warnings, 0 informations

$ python -m utils.audit_m3_predecessor_closure
M3_STRUCTURE_MANIFEST: PASS; frozen closure matches; installable=false

$ python -m utils.lint_m3_decoupled_assets
M3_ASSETS: 10 files / 10 function bodies PASS; read-only; no database

$ git diff --check
exit 0; no output
```

280项为清单校验1项、真实0008＋0009反例3项、未放宽的架构硬约束276项，不与先前3项试跑累加。
另只读重算固定 staged/PREAL 原件与打包副本：`FROZEN_SQL: 17/17 source/package PASS`；index为空。
本片修改仅为新反例测试、独立阻断清单/本说明及 `tests/README.md` 对应维护说明。

单独使用 `COVERAGE_FILE=workspace/tmp/.coverage-q60-formal-boundary` 运行
`python -m coverage run --include='tests/integration/investment/test_b0_q60_formal_boundary.py' -m pytest tests/integration/investment/test_b0_q60_formal_boundary.py -q --tb=short`，
再执行同一覆盖率文件的 `python -m coverage report --fail-under=80`，实际输出：

```text
4 passed in 5.76s
tests/integration/investment/test_b0_q60_formal_boundary.py      64      0   100%
```

这是新增测试模块的语句覆盖率，不是一个不存在的正式安装器的覆盖率。独立覆盖率文件不覆盖并发回归的默认数据。

## 正式端到端和最小前置工作

现有43项端到端的诊断父链**未替换，也未在本次重跑冒充正式证据**；原 broker/资金/订单零写入和43张证据表字节不变断言均保留原样。
正式夹具必须先经合法 Q60 安装单元取得原封存 Q53/Q68/Q69/Q60；不能只换 fixture 函数名或把诊断 suffix 接入插件。

同库目标需要先明确新的 F0 共存/后继治理契约：保留历史 revision/摘要及原守卫，
用新契约核验“原目录投影完全不变＋精确允许新增对象/角色依赖闭包”。
这是不同于旧全目录闭集的治理命题，不可偷偷复制/过滤原 checker，亦不能由当前禁改 F0 的授权推导为已批准。
之后才可冻结完整安装资产、落实根事务插件并做三项正向验收，再迁移43项正式端到端。

另一条是另 namespace／独立实例和跨存储证据契约，但原 SQL 和 M3 决策函数的目标名都绑定 `dayu_platform`；
不能靠改名、假视图或复用共享 owner 角色宣称是原同库方案。两条都超出本单元既定边界。
并行 F4-b 的独立生产治理入口缺口见 `../f4b-production-wiring-20261125.md`，不混算成 Q60 安装证据。
