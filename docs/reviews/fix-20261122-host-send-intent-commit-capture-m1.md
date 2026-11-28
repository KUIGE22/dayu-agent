# 首 SEND_INTENT 提交采集｜M1 修复记录

## 当前 gate 和依据

当前为单片 code review 后的 accepted finding fix，尚未独立 re-review，不构成单片或聚合通过。工作树 `O16-Host-Send-Intent-Commit-Capture-worktree-20261122`，分支 `codex/o16-host-send-intent-commit-capture-20261122`，HEAD `4b6a7344ad2c52b5e50e7473277f7a39563654bd`，tree `a5fbd44771e96d04cda2c192663b2b0402cfe005`。

来源审查 `code-review-20261122-062546.md` SHA-256 `c587f8522e6fd38e08d4de73c5bea62c0f64f53c69cd3094dbd46c9b8236ed74`，开放 H/M/L 为 0/1/0。总控已接受该 M1 并冻结原五件源、90 资产及修改前候选；授权收据为 QA 根 `controller-m1-fix-go.json` SHA-256 `8311db32b1f3639cc7fc4a210b585bc4d81961ec87fcf103b498944c0c7c7c74`。沿原已接受计划 `f8546bdf77576073c3603993430e77aba6056c65f37a14ce2db0192ccfbb8373` 和首叶物理组合键修订 `f6bf5460156508cbdb19aa1f8de6cde5b98e9bf20f88d035dcdb05f024dfd789`，只修元数据读取预算。

## M1-已修复-[中]-首叶元数据错型 ordinal 不再向 Python 返回原值

此状态为修复者自报，最终状态由独立 re-review 确认；原审查和原 implementation 文档保持字节冻结，复核者应在新复核记录或工作日志回写最终状态映射。

生产修改只涉及 `_FIRST_SEND_CAPTURE_META_SQL` 的叶表两个 ordinal 投影。分别以 `CASE WHEN typeof(...)= 'integer' THEN ... END`（源码无等号后空格）返回原 INTEGER 或 NULL，固定结果别名 `r`、`l`。同一语句继续返回固定 21 列的 `typeof`，保留 `WHERE run_id=? LIMIT 2`、恰一行、严格 INTEGER 和 0/0 校验。没有按 0/0 过滤初选集，后继第二叶仍可见且拒绝；正文仍走原完整组合键和逐列原生限额。runs/escrow 的 signed int64 rowid、原限额恢复、完整 A0/业务根比对及退出优先级均不变。

新增 12 个实际 SQLite 负例：三种编码 UTF-8/UTF-16le/UTF-16be × 两个 ordinal × TEXT/BLOB。只在独占内存 `WITHOUT ROWID` 数据原语夹具构造错型 storage class；没有修改 V3 DDL、CHECK、公开写接口或任何现存工作区。其余列只为覆盖原固定元数据查询，并不宣称该夹具为完整 V3 库。TEXT 为一百万个“界”，BLOB 为 3,000,000 字节。插入后将原生 `SQLITE_LIMIT_LENGTH` 限为 512，实际执行生产元数据 SQL，结果严格只含 NULL/0 和短 storage class 字符串，不带原大对象；继续调用原 metadata helper 得到原业务拒绝，限额仍为 512。若直接投影原大键，该原生低限额会先报 `SQLITE_TOOBIG`，无法满足此断言。

## 改动文件与冻结

| 文件 | 修复后完整 SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `fd602c3113c53d3bee326647c9e8d5978cd52a926f5cc90567de4974f78514d7` |
| `tests/application/test_host_store_v3_send_intent_commit_capture.py` | `811cb76d8d00fa65864e674a35680bd8ffe693d80e239b2755e54c4777175dc6` |
| `tests/README.md` | `dd030cd993622b95f7cf5ca30d2937d9c0e332adcc72af691c3c549017041959` |

README 仅补充错型超宽 ordinal 负例的实际数据原语范围，不把它描述成完整 V3 验收。原 implementation SHA-256 `5c327bd4720ba2b6b9dfdb69c0c0df8b3bb10e6bd32d9da1da45f4cfe3c2872e` 和原审查 `c587...` 未编辑。没有 commit、push、schema、SQL/90、公开入口、peer/FD/strace、真实数据或外部服务动作。

## 实际验证

所有输出均在 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-send-intent-commit-capture-native.078xl65o`，下表以该目录为根。全部命令正常终态、退出 0，无跳过。

| 验证 | 实际范围及结果 | 日志和证据 SHA-256 |
| --- | --- | --- |
| Darwin 整新文件 | 项目 venv CPython 3.11.15 / SQLite 3.50.4，23/23，6.01 秒。原 11 个完整 capture 场景与新增 12 个元数据数据原语均实际运行。 | `darwin-m1-fix.log` `d982c29fbf122f36be98b2f3d30211a1bb8d189b947dcba92f8eb9f92416af4f`；`darwin-m1-fix.xml` `642c2566b768dd2bc8a97fe7af7336597e5265720484eeec0cb63d80eee823f1` |
| 最低 Linux 真实 data-only 子集 | CPython 3.11.2 / SQLite 3.40.1，UID1000，原 OPEN/两归档/三编码宽度/独立未提交/健康退出原 8 例加新增 12 例，共 20/20，4.80 秒。 | `qa/m1-old-product-pytest.log` `bfabf22cb94e753298bbeaf2edf0a304c12ab69921ebd8ffbc467c00cdc125ee`；`qa/m1-capture-oldfloor.xml` `7a2025eef015bff5c604799d6c9afb3f281992aec0e65bb43b2f0ca6e168bd0d` |
| 最低 Linux 实际模块来源 | 143 个加载的 Dayu module 均在 `/candidate`，逐项源 SHA 绑定修后 H/test/README 及未变原物理 owner。 | `qa/m1-capture-oldfloor-origin.json` `de4c93bfee2400243b83239a882b49c927ef2c6ce50f0b750a7e3c6bbd13546d` |
| Ruff | 项目 Ruff 检查 H 和新测试，无错误。 | `m1-ruff.log` `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| Pyright | 项目 Python -m pyright 显式 `--pythonpath /Users/wsk/workspace/dayu-agent/.venv/bin/python` 检查 H 和新测试，0 errors/warnings/informations。未升级工具。 | `m1-pyright.log` `3ad2d843353727d542e7367b203d155ef69e68c7e533e1a57e7c5f8a2337fa84` |
| 格式 | `git diff --check` 退出 0。 | 无格式修改或未跟踪文件被提交。 |

Darwin 命令为项目 venv `python -m pytest -q tests/application/test_host_store_v3_send_intent_commit_capture.py`，独立 basetemp `darwin-m1-fix-tmp` 及 JUnit 如表。未重复完整 505 项回归。

最低 Linux 使用已存在的中性依赖镜像 `sha256:3652aae2d353a6ab1eec12747f63977222821ddef227b0b4b75aeb655784e8fb`，`--pull=never --network none`，无 bind mount，无镜像或依赖下载。先 `git archive 4b6... dayu tests pytest.ini pyproject.toml`，再精确覆盖修后的三个文件。只在新任务容器内准备副本和 0700 `/home/dayuqa/capture-fixture`，以 `--user 1000:1000`、`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` 和隔离 Python 运行。没有设置或重用 `HOME`。容器 `ac8e91db822e07f247ae8f23dc1bb6c4d13d1725d63edfc9ba84819b1a799773` 的实际 mode=none、mounts=[]、none 网络无地址；完成后只清理该容器，随后精确 inspect 返回不存在。

| 最低 Linux 准备/隔离证据 | SHA-256 |
| --- | --- |
| `qa/m1-old-floor-amendment-base-r2.tar`，与先前同路径集合的原 accepted 归档字节一致 | `4a20fbae518349a2c0cb09525d51b6605e6101b62141059b097b3223d0041915` |
| `qa/m1-old-product-expected-sources.json` | `71c1f14a890871d444a523b5769039e59e577734b37c5af6c7c2f67f4eac9ec9` |
| `qa/run-product-old-linux-m1.py` | `680f04ca8ba3674beae48931ffd384630501383748d142c6bf4c05da79c7403f` |
| `qa/run-old-product-m1.sh` | `7f4ace1388e0fe182e795594db2e4b24f88a0890b8957ea4a93405b6dce1f5cd` |
| `qa/m1-old-isolation.txt` | `3011e8a809a450f97d238a4617c1e82b1fc34f211d53de9fd38a5f197eb54b55` |
| `qa/m1-old-cleanup.txt` | `1f7d67fc0e3c70d2370a6bbac4f21d2eb0d8ce1e3b0b5454264c85fd0e8beb8e` |

首次归档准备误用了不带 pathspec 的整仓 `git archive`，随后本地摘要断言失败。保留 `qa/m1-old-floor-amendment-base.tar` SHA-256 `7d04c670d10cffacd1f0780f057290d460f7e4e64fb112f9b8a0e9ff2c9d38fe`；该文件未送入容器，且该次未启动容器或 pytest。第二次改为原确定的四个 pathspec，使用全新 `-r2` 名称，未覆盖初始拒绝证据或原历史验收材料。

## 未覆盖和后继所有者

- 总控/静态 registry 所有者：原两轮完整回归均为 504/505；分别在初测和下游写后复测触发目录身份复验。该失败仍阻断验收，不以本次窄测试通过作归因或消除，未放宽原校验。
- 总控/打包验收所有者：原双安装 wheel `493d...` 与 D10 属于修前 H `99152...`。本次 H 改为 `fd602...`，需要在冻结后重建和实际双安装验收，不能复用旧摘要作为新候选通过。
- 独立 re-review：确认 M1 最终状态、元数据预算和新测试；总体 gate 仍等待。原改变行覆盖率 233/258 属于修前候选，此次未生成新的 coverage，不冒用该数字证明修后版本。
- 原业务后继所有者：真实 admitted Host/relay、跨进程认证和身份、PG 四写/unknown COMMIT、首 C1/Q32、同批成本收益风险和人工闭环保持原计划。P0 仍为 NOT_ACTIVATED，11 compiled reads / 33 missing 不变。未触发此前停止的 Linux peer 资格事项。

实现与本记录现冻结，等待总控指定独立复核；修复者不继续改源、不进入 commit 或 aggregate gate。
