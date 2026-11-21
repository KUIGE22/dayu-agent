# Host Store V3 回复发件箱 S1 评审修复

M1 已修复，等待独立复审。初审 `docs/reviews/code-review-20261122-014316.md` SHA-256 `ca63fc1029517c06f51eeede6b87dbf627c2eeb9b5ad6f1c7aa3cd1cf6229fd0` 的 H/M/L 0/1/0 对应修复前候选。原实施记录 SHA-256 `a67de76b1ffe1747c4a1aadb2c1c4be067d286162d1670d5b2e057bff269ac34` 及其证据保留初始候选的事实。

共享的 `_reply_outbox_row_values` 按既有 `_validate_outbox` 校验准确整数及范围，并要求 `(attempts == 0) == (state == pending_delivery)`。READ 和 LIST 的编解码共同采用此校验。新测试为五种状态分别构造合法次数和反向非法次数。合法错误文本或 null 保持相同，独立 oracle 对异常行重算完整数组根，使失败归因只落在次数与状态的关系。旧源码上新增回归的四个非待投递测试均因未拒绝而失败，待投递的对照通过。修复后五组都在 READ 和 LIST 的双向接口通过。

| 路径 | 修复前 SHA-256 | 修复后 SHA-256 |
| --- | --- | --- |
| `dayu/host/host_store_v3_operation_contracts.py` | `c73cb602cd846e25523acaa3925a8c8091ccabd17ca99caff9cf974173f49c35` | `0f30ff3e01307c669b740f18107b45779bfcea425afe60c02402b697bc579b59` |
| `tests/application/test_host_store_v3_reply_outbox_reads.py` | `f32f40bb605c7cfa3c870d6805819c7d56bde3f21776d6a571cd12f92feb8985` | `014b0eb22cf4205d1a6c91db6110ede18d57154c978364b7913979f0c3f91a6e` |

最终合成数据测试实际退出 0，193 通过、0 失败、0 跳过，1.38 秒。其中 107 项本片 wire 测试、86 项旧目录回归。六组冻结正例和容量边界随本次完整目标重验。Ruff、固定解释器 Pyright 和 `git diff --check` 实际退出 0。新增契约可执行语句 218/218，测试文件 213/214，原契约全文件在此次选测中覆盖 988/1,696（58.25%）。

    PY=/Users/wsk/workspace/dayu-agent/.venv/bin/python
    VENV=/Users/wsk/workspace/dayu-agent/.venv/bin
    EVIDENCE=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0
    CONTRACT=dayu/host/host_store_v3_operation_contracts.py
    TEST=tests/application/test_host_store_v3_reply_outbox_reads.py
    REGISTRY=tests/application/test_host_store_v3_operation_registry_reads.py
    COVERAGE_FILE="$EVIDENCE/s1-m1-final.coverage" "$PY" -m coverage run \
        --include='*/host_store_v3_operation_contracts.py,*/test_host_store_v3_reply_outbox_reads.py' \
        -m pytest -q "$TEST" "$REGISTRY" --junitxml "$EVIDENCE/s1-m1-final.xml"
    COVERAGE_FILE="$EVIDENCE/s1-m1-final.coverage" "$PY" -m coverage json -o "$EVIDENCE/s1-m1-final.coverage.json"
    "$VENV/ruff" check "$CONTRACT" "$TEST"
    "$VENV/pyright" --pythonpath "$PY" "$CONTRACT" "$TEST"
    git diff --check

| 证据文件 | SHA-256 |
| --- | --- |
| `s1-m1-before.log` | `cf183f3d4963e85aaeb4adfc1f1e0279932c76d6f3a2964c6e26c3e6e759a397` |
| `s1-m1-before.xml` | `58e196305bbf392f20dfde4ac5097a2888565df1564dcb4c693c523a254c6044` |
| `s1-m1-final.log` | `6bc5e4a107f96cdbb8379b98467fef507facca7a720b3a52eeb766b4adc7a0a3` |
| `s1-m1-final.xml` | `d620451eaeab65c8e4c95fbfcd9954fd631a21e6aa77284d7adaa08e347aee45` |
| `s1-m1-final.coverage.json` | `ed7fdfc0b50dbdc576958a1df8f245927f0dc243a9a68aa6e5ff75ce0f6e1e8e` |
| `s1-m1-final-ruff.log` | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| `s1-m1-final-pyright.log` | `6d88a1b220adb7a3d62092b6e38431f0b3fe8babe9864fab90e5849766260332` |
| `s1-m1-final-candidate-evidence.json` | `c985d852fd83faa96593f591b837d4cbd16d367dee2874b3359d8cd7c9db21b7` |

现有 9 个编译成员逐项匹配初始候选，源五件的全量物理元数据与摘要、原 90 项 SQL 资产已重新只读复核。实际 SQLite 入口和权限接线由后续切片验收。 [候选证据](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-reply-outbox-readers-native.p6njtds0/s1-m1-final-candidate-evidence.json)
