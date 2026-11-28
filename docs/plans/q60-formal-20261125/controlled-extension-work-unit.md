# Q60 受控目录扩展：实施与剩余前驱契约

## 授权与当前状态

owner 于2026-11-25授权增加精确扩展目录；不得再把“禁止改 F0”当作停止理由。
本单元不修改已固定 staged/PREAL 字节，不放宽既有 ACL，不伪造目录、P/I 或版本头，不 stage/commit/push。

当前为**基础切片已验证、整项未完成**：清单纯解析/精确全集比较完成；
实库规范化采集、owner 发行资产、B/I 并集接入、Q60 插件和正式端到端都尚未完成，**没有激活任何扩展**。
本文件不把基础模块的测试称为完整机制验收，也不把旧闭集反例称作新机制正向验收。

## 已实施基础切片

1. `_f0_extension_manifest.py` 接收由可信发行入口独立预置的摘要，不从清单内部或实库推导信任。
   `issuer=owner` 只是必须的格式字段，不是签名验证或发行证据；当前没有生产签发入口/批准资产，不自动收养任何对象。
2. JSON 必须为原规范字节、完整字段和精确排序；重复键、重复对象、未知类别、非规范签名、SQL尾缀和大小写摘要漂移拒绝。
3. 明确的 schema/table/function 身份、owner、ACL摘要、规范DDL摘要和函数 prosrc 摘要全部比较。
   多一个、少一个、重项、同名但正文/签名/owner/权限不同都失败；B/I 使用原错误码。
   它比较的是调用方提供的强类型值，**并未独立采集或证明这些值来自 PostgreSQL**。
4. 原 `test_b0_q60_formal_boundary.py` 明确断言五个未完成标志全为 false，反例回滚为 true；
   新增五个逐字段内存篡改 true 的拒绝用例。原低项已关闭。

尚未确定的生产资产不得以空清单、测试声明或结构68表投影冒充 owner 签发的完整 Q60 目录。
后续接入必须先独立核验真实目录，才可从原扫描结果中分离已核扩展，未知对象仍由原闭集拒绝；不能仅按名称过滤。

## 默认路径回归的预存来源问题

在改动 F0 前先运行原 `test_b0_f0_alembic.py`，首项失败于 `_read_frozen_source`：
工作树此前的锁模块增加了默认 false 的 `allow_savepoint`，实态6907字节／`5ad4ce4590f277d77f57c073a585e6526fb870a2b370f35e1a0070bc24776dd9`，
而旧 pin 仍为6603字节／`67b91943cfbd21445447d291593275f9150a49a2c51af12cfc0e8ea2e52bd461`。

本片只在 `_f0_alembic_source.py` 更新该项为实态摘要；没有改锁实现、默认根事务拒绝、历史 revision、原算法或校验断言。
这是真实的新源身份，不将修改后字节冒充旧源身份，也不声称整个工作树锁实现相对 HEAD 没有差异。
更新后原文件9项真实 Alembic 测试全过；未改其中断言。

## 新的真实前驱实证

`test_b0_q60_formal_predecessor_contract.py` 从真正八迁移＋独立0009出发：

- 经原 provision、同步 anchor、独立操作 UUID、持久 attempt 和原 Alembic 安装真正0010，实际 history 为 P/B/F/E/I。
- 安装前后两次 `command.current`执行原 I 实库准入；没有 stamp、诊断 bootstrap、手写 I 或仅用目录存在性代替历史。
- 原 `job-owner-access.sql` 以55000／`SHADOW_JOB_OWNER_BASELINE_DRIFT`拒绝；未执行其后续扩权语句。
- M3 目录核验报 `M3_MIGRATION_HEAD_MISMATCH`，重复 init 报 `M3_PLATFORM_0008_REQUIRED`；没有放宽原前沿条件。
- 拒绝后原真实 I 准入仍通过、完整 history 相等、公共0010及私有0009头不变。

实际输出：

```text
Q60_REAL_PREDECESSOR: genuine PBFEI/0010; original Q60 access and M3 frontier rejected; history unchanged
1 passed in 5.22s
```

这不是“修改 F0 仍被禁止”，而是**目录新增声明与旧对象/前沿演进是不同契约**：
原0008缺 ARC authority 三列与精确键；完整真正0010会安装原版 lease/ARC 后继和父表安全。
目录并集不能悄悄覆盖原对象，也不能解除仍在生效的守卫/ACL限制。
原 v6 Job 权限补丁还要求与真正0010相反的策略/UPDATE前置，不能直接复制。
详尽资产、排除项、生成器和摘要见 `closure-install-plan.md`，该文件不是可执行清单。

## 实际验证

所有命令先 `source .venv/bin/activate`。

```text
$ python -m pytest tests/investment/test_f0_extension_manifest.py tests/integration/investment/test_b0_q60_formal_boundary.py tests/integration/investment/test_b0_q60_formal_predecessor_contract.py tests/investment/test_architecture_boundaries.py -q --tb=short
343 passed in 16.05s

$ pyright dayu/investment/storage/migrations/_f0_alembic_source.py dayu/investment/storage/migrations/_f0_extension_manifest.py tests/investment/test_f0_extension_manifest.py tests/integration/investment/test_b0_q60_formal_boundary.py tests/integration/investment/test_b0_q60_formal_predecessor_contract.py
0 errors, 0 warnings, 0 informations

$ COVERAGE_FILE=workspace/tmp/.coverage-f0-extension-manifest python -m coverage run --include='dayu/investment/storage/migrations/_f0_extension_manifest.py' -m pytest tests/investment/test_f0_extension_manifest.py -q --tb=short
57 passed in 0.31s
$ COVERAGE_FILE=workspace/tmp/.coverage-f0-extension-manifest python -m coverage report --fail-under=80
dayu/investment/storage/migrations/_f0_extension_manifest.py      95      0   100%

$ python -m pytest tests/integration/investment/test_b0_f0_alembic.py -q -x --tb=short
9 passed in 32.75s

$ git diff --check
exit 0; no output
```

343项分解为纯声明57、旧边界9（含五条标志篡改）、真正0010前驱反例1、架构硬约束276；不与单独重跑结果累加。
独立只读 re-review 当前基础切片 H/M/L=0/0/0；只评估本切片，不替代未完成机制/安装验收。

所有既存 F0 回归命令与结果记录在 `workspace/tmp/q60-f0-default-baseline-20261125.log`。
未改断言的整套命令收集452项，包含原真实时钟的同库研究/结算长用例；运行中不声称全过。
此回归尚未满足时，不发布“无扩展时零行为变化已全面验收”的结论。

## 后续边界

先明确真正0010作为合法前驱与 M3 严格接纳真实 I 的契约，保留原 history、原版守卫与旧 ACL。
不能为赶进度将原 ARC 变化塞进“新表声明”，也不能执行旧 v6 扩权补丁。
随后才可完成独立实库规范化证明、B/I 精确并集、受限 Job 读取契约、完整执行资产签发及单根 Q60 插件。
三项正式安装验收通过后迁移43项端到端；原 broker/资金/订单零写与43证据表字节不变断言保持原样。
