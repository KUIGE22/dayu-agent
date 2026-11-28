# 第 3 组离线前置材料（窗口 F）

本文件仅为窗口 F 离线前置设计，未执行 SQL、未启动 PG/docker，未授权正式入图。计数互斥：立即进入真实 PG 证据阶段指发布物、前驱及核验契约已经齐备；“需逐项证据”指有明确补证路径；“继续阻断”指尚未封闭范围或整个门仍被阻断。三者均不等于运行通过。

复算：读取 v6/v5 的 blocked；对每条 static_issues[*].issues 取集合。generated、extension、acl 分别取对应标签；第 6 组取扣除 unparsed、implementation_conflict、generated、extension、acl 五标签的余集。用 id 联接 body.source_raw_steps、活动策略 steps；consumer 联接 body.external_preconditions/reference_scope_unresolved/deferred_presence_blockers/deferred_presence_requirements。当前 v5/v6 blocked 数组逐字结构相等，所得 13/4/5/39。selector 均为 UTF-8 原字节左闭右开，不按字符切片。source 以 ../ 开头时解析为工作树父目录下去掉 ../ 的路径，否则相对工作树；校验全文件 asset_sha256 与切片 sha256。generated 的原 selector 是 JSON 规格，不是 SQL；另核 bundle 和三个 action。

共同 PG 验收：原迁移锁下核真实 F0/0010/I、M3 准入，单根事务、禁止未申报目录差集；每个动作核对象 OID/签名、owner、有效 ACL、grantor/grant option、角色继承；正例与错语义负例后强制失败，整根回滚目录摘要一致，原 writer 字节、权限和 F0 守卫不变。所有 PG 结果均未核实。installable=false、live_acl_verified=false 保持。

下列拒绝用例的 P0001 与 Q60_PREWORK_* 均为拟议验收合同，不声称当前实现存在这些 message；原生 SQLSTATE 仅在相应原生语句确实执行时适用。安装端必须先验后写，不能依赖 CREATE IF NOT EXISTS 或 SQL 成功来验真。

可能触及：本组逐条 source 原件、活动策略、正文图、generated/ACL 清单、闭包运行报告、相关 utils 核验器及对应 tests（本次均只读，未修改）。源/selector/顺序/候选范围/权限/生成器 pin 变化都使结论失效；后续只能新建 runtime-obligations-v4.json 及新版本报告，不覆盖 v3、v1–v6、固定 SQL/F0/ACL/原 writers。另一个会话的 o20_profile_schema、human_session、test_b0_preal_install_draft.py 不在写集。

立即/逐项/阻断：0/13/0。

裁定采用预生成 SQL。已调用现有 load_generated_units 对封存清单独立重放：13 bundles、39 actions 全部匹配，未写 SQL；这是同一生成器路径的确定性复算，第二审查者从规格到 SQL 的独立语义核验仍未核实。发布须固定两份源规格、generator、完整 bundle、每 action 的字节及摘要，双向核对 JSON pointer、字段顺序、类型和 NULL 编码。安装端只读取签发 SQL，不运行生成器。三个动作 CREATE/OWNER/REVOKE 同根、不可缺省。

PG 点：核复合类型 attnum/attisdropped、OID、typmod、collation、nullable；函数完整签名、返回类型、strict/volatility/security/search_path；canonical 编码字节正例及 NULL/字段顺序反例；owner 和 REVOKE 后有效权限。发布和前驱齐备后才可逐个进入实库。

拒绝设计：交换两个同类型字段、改变 missing_nullable、删 OWNER 或 REVOKE、任一 action/bundle/spec/generator hash 漂移 -> 写前 P0001 / Q60_PREWORK_GENERATED_PIN_OR_SEMANTICS_MISMATCH；即使函数可编译也拒绝，防止编码语义或权限错放行。

## 本次输入 pin

```json
{
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/dependency-closed-run-v5.json": "5ec10de3bf14d1a9aa8d3dffbbea84ce504d00f9ed40da1e82ea3c02ef61cbef",
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/dependency-closed-run-v6.json": "ecceed31ebbac60547a525162006757117ae2006ebbeacef1f4b70e8110c4c16",
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/body-order-f0-provided-v1.json": "c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680",
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/install-order-f0-provided-v1.json": "21a2166bcc9c3b5166137431469ffdeb60553d9bb2c39055be31e0aaa9573bd8",
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/generated-selectors-v1.json": "c12f3a5d971e0ff3ff29eb2c0b6dfdf37b8d71996d4782b415f341feff22714c",
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json": "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a",
  "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Canonical-F-Decoder-worktree-20261123/docs/plans/q60-formal-20261125/runtime-obligations-v3.json": "596fe83c1031351e2fb0646ad59eb2ded5e5a93ffb258e2a8301a16957cd40cb"
}
```

## 逐步清单与证据

### generated:00 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:00"
    ],
    "execution_ordinal": 6831,
    "id": "generated:00",
    "members": [
      "generated:00"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0025",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:00"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.baseline_allocation_lines)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "2c6c1231359cc6d31c9dab5e66e3087a2edbe1c08854f0cb20df8cfe347ed9c2",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0025",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 6255,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "834f40719bdd426dc554ab4a9c37adcbb86a2e471b99f6d4dd38995f4a6445e3",
        "sql_selector": [
          0,
          6255
        ]
      },
      {
        "bytes": 144,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "cb4078d47255774252514e0f6e9b9bab763f7a827509550a7ffcda8996ff5885",
        "sql_selector": [
          6255,
          6399
        ]
      },
      {
        "bytes": 127,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "83d07b29069c078c5f5cf6ebef2ebf1c7420ba7c9adfddd2bb9bfd3539b9e5fb",
        "sql_selector": [
          6399,
          6526
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 6526,
        "sha256": "2c6c1231359cc6d31c9dab5e66e3087a2edbe1c08854f0cb20df8cfe347ed9c2"
      },
      "fixed_step_sha256": "2c6c1231359cc6d31c9dab5e66e3087a2edbe1c08854f0cb20df8cfe347ed9c2",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "baseline_allocation_lines",
      "schema": "dayu_platform"
    },
    "id": "generated:00",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.baseline_allocation_lines)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 4450,
      "entry_sha256": "9406f26e31c42b463d3e1cab259c2d173f2a96c19cdad58150eb9f5ff855d53b",
      "field_count": 40,
      "json_pointer": "/ordered_full_native_rows/baseline_allocation_lines",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        6247,
        10697
      ]
    }
  }
}
```

### generated:01 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:01"
    ],
    "execution_ordinal": 6832,
    "id": "generated:01",
    "members": [
      "generated:01"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0011",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1606",
      "a000:s1611",
      "a000:s1616",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:01"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.quant_policy_snapshots)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "5c2b2a97870f775cb39e83780fe79d9125aed02376988849bef87b04c8553520",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0011",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1606",
    "a000:s1611",
    "a000:s1616",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 3756,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "59f5e058a56b985849e553e7a1a951cbfb14db945d334cb936b3ce76794e8ca9",
        "sql_selector": [
          0,
          3756
        ]
      },
      {
        "bytes": 141,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "85a2a70c8a5b21452798178360ac11afe76fa09470aaaab500717ab8c5d25be4",
        "sql_selector": [
          3756,
          3897
        ]
      },
      {
        "bytes": 124,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "ac7af464d3f0e37be3553bd0479da29c3749f8538979be970c72fa7b44b24dbf",
        "sql_selector": [
          3897,
          4021
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 4021,
        "sha256": "5c2b2a97870f775cb39e83780fe79d9125aed02376988849bef87b04c8553520"
      },
      "fixed_step_sha256": "5c2b2a97870f775cb39e83780fe79d9125aed02376988849bef87b04c8553520",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "quant_policy_snapshots",
      "schema": "dayu_platform"
    },
    "id": "generated:01",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.quant_policy_snapshots)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 2576,
      "entry_sha256": "0af7bad4721f3a9292d74aef7a3647ec6c9130d95fbe10a5d0a82cffb2598232",
      "field_count": 23,
      "json_pointer": "/ordered_full_native_rows/quant_policy_snapshots",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        321,
        2897
      ]
    }
  }
}
```

### generated:02 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:02"
    ],
    "execution_ordinal": 6833,
    "id": "generated:02",
    "members": [
      "generated:02"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0044",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:02"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.risk_verdicts)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "72ba1cf75cd92b9a3d5771e92d7e44c9adddb9c4a24be1092dd346474e9cef6e",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0044",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 6450,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "741b80503ab0fb1a81247c213bb37e4c25602e06049e1aa7b0de9991d1134c10",
        "sql_selector": [
          0,
          6450
        ]
      },
      {
        "bytes": 132,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "ebc20c1380b7f65ad44d3ee1260b9e591a0f6367afc8106799d1b9997994b431",
        "sql_selector": [
          6450,
          6582
        ]
      },
      {
        "bytes": 115,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "a436f52b0065bcafca72fc11bfc333cdb9765314c44dc5908749fabb69af6ccf",
        "sql_selector": [
          6582,
          6697
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 6697,
        "sha256": "72ba1cf75cd92b9a3d5771e92d7e44c9adddb9c4a24be1092dd346474e9cef6e"
      },
      "fixed_step_sha256": "72ba1cf75cd92b9a3d5771e92d7e44c9adddb9c4a24be1092dd346474e9cef6e",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "risk_verdicts",
      "schema": "dayu_platform"
    },
    "id": "generated:02",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.risk_verdicts)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 4634,
      "entry_sha256": "6813cddb394ee620073a08eb5a48e8401591033114c1e9468f30afaca77656cd",
      "field_count": 42,
      "json_pointer": "/ordered_full_native_rows/risk_verdicts",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        18721,
        23355
      ]
    }
  }
}
```

### generated:03 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:03"
    ],
    "execution_ordinal": 6834,
    "id": "generated:03",
    "members": [
      "generated:03"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0018",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:03"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_cash_accounts)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "03cfad8f84459fb761a9fb074e5b87d1419b1cbbac1b9ffe8695e009410a7e19",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0018",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 7292,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "0bfd784c7184831df42da27ab8883e57990bd334411f6712be47269ad0ac74f3",
        "sql_selector": [
          0,
          7292
        ]
      },
      {
        "bytes": 139,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "01bf9186561043a17955b6790c983f0bc28adc6289ae669ee392b85764e2b10f",
        "sql_selector": [
          7292,
          7431
        ]
      },
      {
        "bytes": 122,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "40aa4d947614f97ec0a3d76a87a826681cd6fc04e4f48619f787849c0e55bfbd",
        "sql_selector": [
          7431,
          7553
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 7553,
        "sha256": "03cfad8f84459fb761a9fb074e5b87d1419b1cbbac1b9ffe8695e009410a7e19"
      },
      "fixed_step_sha256": "03cfad8f84459fb761a9fb074e5b87d1419b1cbbac1b9ffe8695e009410a7e19",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "shadow_cash_accounts",
      "schema": "dayu_platform"
    },
    "id": "generated:03",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_cash_accounts)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 5130,
      "entry_sha256": "1fefe118f1d55ddcca5bbe7bd7ffc2b0c83837e4b064d4462a1e5de17eaff062",
      "field_count": 46,
      "json_pointer": "/ordered_full_native_rows/shadow_cash_accounts",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        29570,
        34700
      ]
    }
  }
}
```

### generated:04 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:04"
    ],
    "execution_ordinal": 6835,
    "id": "generated:04",
    "members": [
      "generated:04"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0017",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:04"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_portfolios)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "c1d0affe3101332b1aa6532ff941f2e2758551ad05cd1e1cd12d5d2ef08d311e",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0017",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 4768,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "f6c3d4aee968b040f0e37d247ecfd40ea10b364285f04b57be87ae8060f61ac7",
        "sql_selector": [
          0,
          4768
        ]
      },
      {
        "bytes": 136,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "e77cf0e36ae3c03e06a20691e6f1a5b1ad55f60a2b6fbac93f41fd3425dcd02e",
        "sql_selector": [
          4768,
          4904
        ]
      },
      {
        "bytes": 119,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "de7f17af7c8771cd1229fa46df3b0ab5e400d6946e9f1d0275cfbd18f0e36ac2",
        "sql_selector": [
          4904,
          5023
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 5023,
        "sha256": "c1d0affe3101332b1aa6532ff941f2e2758551ad05cd1e1cd12d5d2ef08d311e"
      },
      "fixed_step_sha256": "c1d0affe3101332b1aa6532ff941f2e2758551ad05cd1e1cd12d5d2ef08d311e",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "shadow_portfolios",
      "schema": "dayu_platform"
    },
    "id": "generated:04",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_portfolios)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 3288,
      "entry_sha256": "6254235494406300c408b048f784359f96a72afee60876a292566043ec65c24a",
      "field_count": 29,
      "json_pointer": "/ordered_full_native_rows/shadow_portfolios",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        2924,
        6212
      ]
    }
  }
}
```

### generated:05 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:05"
    ],
    "execution_ordinal": 6836,
    "id": "generated:05",
    "members": [
      "generated:05"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0019",
      "barrier:p1-complete",
      "a000:s1428",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:05"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_position_lots)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "a0f1806d9e811806f306525a5adffc47fa7a555982ee0076afc1cb447a79f3fb",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0019",
    "barrier:p1-complete",
    "a000:s1428",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 8756,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "e6b15af705a507194f31dc5b9308235556a17c60b065c0e7c0debfdca0aef094",
        "sql_selector": [
          0,
          8756
        ]
      },
      {
        "bytes": 139,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "27ea5bf3c4c9f5693e80cdcb4da9440661f9c535d59c981f238d98465c4196e6",
        "sql_selector": [
          8756,
          8895
        ]
      },
      {
        "bytes": 122,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "c97b845e5ba7b8a6481ebaef0975f92838572132f798e5fa2184942cb04f62f6",
        "sql_selector": [
          8895,
          9017
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 9017,
        "sha256": "a0f1806d9e811806f306525a5adffc47fa7a555982ee0076afc1cb447a79f3fb"
      },
      "fixed_step_sha256": "a0f1806d9e811806f306525a5adffc47fa7a555982ee0076afc1cb447a79f3fb",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "shadow_position_lots",
      "schema": "dayu_platform"
    },
    "id": "generated:05",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_position_lots)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 6241,
      "entry_sha256": "3653bc2f59831e083de01374dafdbb9c2eed063486d530e3f9dd0ee315383b5e",
      "field_count": 56,
      "json_pointer": "/ordered_full_native_rows/shadow_position_lots",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        34730,
        40971
      ]
    }
  }
}
```

### generated:06 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:06"
    ],
    "execution_ordinal": 6837,
    "id": "generated:06",
    "members": [
      "generated:06"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0076",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1616",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:06"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_projection_receipts)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "071515402d60ce6fef099cd63d4b8e318b329f60c65a8a7df2283a8831526c29",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0076",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1616",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 8570,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "2f901aac869cdd598a667799f48642d470f891086f19d46c50aa80fa6425cf1c",
        "sql_selector": [
          0,
          8570
        ]
      },
      {
        "bytes": 145,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "8c2a00e1efd5d32703121f96d90f4bf7f19b56ef8278c55ec76d527e9b12d0bc",
        "sql_selector": [
          8570,
          8715
        ]
      },
      {
        "bytes": 128,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "96561a54561075bedbb8b208e1c3cb4c41b087a6dc7a2de3a958d90ffd4698ad",
        "sql_selector": [
          8715,
          8843
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 8843,
        "sha256": "071515402d60ce6fef099cd63d4b8e318b329f60c65a8a7df2283a8831526c29"
      },
      "fixed_step_sha256": "071515402d60ce6fef099cd63d4b8e318b329f60c65a8a7df2283a8831526c29",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "shadow_projection_receipts",
      "schema": "dayu_platform"
    },
    "id": "generated:06",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_projection_receipts)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 6007,
      "entry_sha256": "5023e3981e7a8a3de6defb35a88b8c42928bbd56a80bdf9b4cc2cd2b37d98302",
      "field_count": 52,
      "json_pointer": "/ordered_full_native_rows/shadow_projection_receipts",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        48403,
        54410
      ]
    }
  }
}
```

### generated:07 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:07"
    ],
    "execution_ordinal": 6838,
    "id": "generated:07",
    "members": [
      "generated:07"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0020",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:07"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_reservations)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "a90f6f84c7c24395a06a5074b982820e607f54fd410b493f3dea3ce84fc06314",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0020",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 10250,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "b5cdccf68c8f905cccb5d8b2bb6c957cea0e9608b47d82bfb1953426e61c6c2e",
        "sql_selector": [
          0,
          10250
        ]
      },
      {
        "bytes": 138,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "68203a89a8951a514890ecf85be58a4882ffdc7426ea0363b83f9412a33da135",
        "sql_selector": [
          10250,
          10388
        ]
      },
      {
        "bytes": 121,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "89bbdba11ade1205eba184389f92dad7b0a99dd498ece14697537599f849b8bd",
        "sql_selector": [
          10388,
          10509
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 10509,
        "sha256": "a90f6f84c7c24395a06a5074b982820e607f54fd410b493f3dea3ce84fc06314"
      },
      "fixed_step_sha256": "a90f6f84c7c24395a06a5074b982820e607f54fd410b493f3dea3ce84fc06314",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "shadow_reservations",
      "schema": "dayu_platform"
    },
    "id": "generated:07",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_reservations)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 7367,
      "entry_sha256": "06a757a45b0a79f7c1f79e67c28d20612948f6853dc2c9262e218e2f4968126c",
      "field_count": 66,
      "json_pointer": "/ordered_full_native_rows/shadow_reservations",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        41000,
        48367
      ]
    }
  }
}
```

### generated:08 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:08"
    ],
    "execution_ordinal": 6839,
    "id": "generated:08",
    "members": [
      "generated:08"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0043",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:08"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposal_lines)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "7e04335b101b6982d394c3fb60d60e79745c0932d9666228d377f38cccde5e67",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0043",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 5891,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "e56b84d12a0fd3288606a1705ece09bc0734af9e7876426c40c7c5b48ea97de3",
        "sql_selector": [
          0,
          5891
        ]
      },
      {
        "bytes": 139,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "3c33a3f8daa048fa872013e0352c1d5c2224a716727a4b9021dfcabafe55e63f",
        "sql_selector": [
          5891,
          6030
        ]
      },
      {
        "bytes": 122,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "4833f5411baa12e0a0983529f5746c41a6a0429692a1865984e03ddd0bccfdd5",
        "sql_selector": [
          6030,
          6152
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 6152,
        "sha256": "7e04335b101b6982d394c3fb60d60e79745c0932d9666228d377f38cccde5e67"
      },
      "fixed_step_sha256": "7e04335b101b6982d394c3fb60d60e79745c0932d9666228d377f38cccde5e67",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "trade_proposal_lines",
      "schema": "dayu_platform"
    },
    "id": "generated:08",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposal_lines)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 4181,
      "entry_sha256": "29566ace3eff4e7d6ae890c23285ac55dd42149faf60f76d122f3bd59a6c3b21",
      "field_count": 38,
      "json_pointer": "/ordered_full_native_rows/trade_proposal_lines",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        14517,
        18698
      ]
    }
  }
}
```

### generated:09 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:09"
    ],
    "execution_ordinal": 6840,
    "id": "generated:09",
    "members": [
      "generated:09"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0042",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:09"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposals)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "615841dafa6fc127be4ba3d03933f604d3780899e13e24759115e6009560f3f8",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0042",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 5276,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "85999eeb50b5f01872eae0e5ffa2e80aa0d28bb8d9252215c6d58a82491f191b",
        "sql_selector": [
          0,
          5276
        ]
      },
      {
        "bytes": 134,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "90a8de76d32332db2e3d3f0ebf90d78ecec7a061813ebacd161d182a29ac00cc",
        "sql_selector": [
          5276,
          5410
        ]
      },
      {
        "bytes": 117,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "f6b933e0e04c5ee17ec41dea08e210c4c8a0a91d7b284d3ae09d8c1c6fae20b5",
        "sql_selector": [
          5410,
          5527
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 5527,
        "sha256": "615841dafa6fc127be4ba3d03933f604d3780899e13e24759115e6009560f3f8"
      },
      "fixed_step_sha256": "615841dafa6fc127be4ba3d03933f604d3780899e13e24759115e6009560f3f8",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "trade_proposals",
      "schema": "dayu_platform"
    },
    "id": "generated:09",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposals)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 3765,
      "entry_sha256": "b956787f3dcd140c2ce4aa1014a8240cfb5c80fdd898f8bcd342aabf2146a819",
      "field_count": 34,
      "json_pointer": "/ordered_full_native_rows/trade_proposals",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        10722,
        14487
      ]
    }
  }
}
```

### generated:10 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:10"
    ],
    "execution_ordinal": 6841,
    "id": "generated:10",
    "members": [
      "generated:10"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0067",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:10"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.treatment_lines)",
  "source": {
    "asset_bytes": 72825,
    "asset_sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "b10875e3d62a16ab4890a898eb1ca0710eba378a3f5c704cf84c2224e5c34b6e",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0067",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 8623,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "a7dbfd961a3772b202ffbb5ba26cc5422bff17b673af23ecefc39a81e0934084",
        "sql_selector": [
          0,
          8623
        ]
      },
      {
        "bytes": 134,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "e7c286aad71ce7c8cf75c565cc0dc4b378684e49b8e9e42e33c06c183305873a",
        "sql_selector": [
          8623,
          8757
        ]
      },
      {
        "bytes": 117,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "84ced5055dfc28912f1622c467dd9cf0adc59c8bfab326e574f14b4786a7942a",
        "sql_selector": [
          8757,
          8874
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 8874,
        "sha256": "b10875e3d62a16ab4890a898eb1ca0710eba378a3f5c704cf84c2224e5c34b6e"
      },
      "fixed_step_sha256": "b10875e3d62a16ab4890a898eb1ca0710eba378a3f5c704cf84c2224e5c34b6e",
      "function": "_admission_pre_e_native_v5",
      "missing_nullable_allowed": false,
      "missing_nullable_value": false,
      "relation": "treatment_lines",
      "schema": "dayu_platform"
    },
    "id": "generated:10",
    "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.treatment_lines)",
    "source": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
    "specification": {
      "entry_bytes": 6160,
      "entry_sha256": "94ad90cff50c407e78c9a4fd3a2c57fbd11f193ea42bea913d923d65e02a1aa6",
      "field_count": 55,
      "json_pointer": "/ordered_full_native_rows/treatment_lines",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        23380,
        29540
      ]
    }
  }
}
```

### generated:11 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:11"
    ],
    "execution_ordinal": 6859,
    "id": "generated:11",
    "members": [
      "generated:11"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1616",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001",
      "a017:s0009"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:11"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests)",
  "source": {
    "asset_bytes": 66526,
    "asset_sha256": "f07e92a7798f137e953ec340f89b4f69d23703f2e8b6654a742f352c7362a5cb",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "11456647754acefdb95a14db30f588b45db288cfcd1bafdeba730954071cfb08",
    "source": "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1616",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001",
    "a017:s0009"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 3698,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "6186fb3f495710e4002b06b3e47db7f9653fd7f83e54e0aa6da401068618239d",
        "sql_selector": [
          0,
          3698
        ]
      },
      {
        "bytes": 149,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "be9ce3bdda102e26907e3c07bdc930b7bd126f5f859630db8baeb497857d39a2",
        "sql_selector": [
          3698,
          3847
        ]
      },
      {
        "bytes": 132,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "c31a9697d37c898ad1789c3dca98e9273763e7e717ead74254e0300d7b6fa36b",
        "sql_selector": [
          3847,
          3979
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 3979,
        "sha256": "11456647754acefdb95a14db30f588b45db288cfcd1bafdeba730954071cfb08"
      },
      "fixed_step_sha256": "11456647754acefdb95a14db30f588b45db288cfcd1bafdeba730954071cfb08",
      "function": "_buy_fill_key_native_v1",
      "missing_nullable_allowed": true,
      "missing_nullable_value": false,
      "relation": "shadow_execution_requests",
      "schema": "dayu_shadow_execution"
    },
    "id": "generated:11",
    "object": "function:dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests)",
    "source": "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json",
    "specification": {
      "entry_bytes": 1867,
      "entry_sha256": "d0309855043f9dc7648e94619f70ebe77c1df241e123c10d29b601c76914ea4c",
      "field_count": 23,
      "json_pointer": "/source_rows/request_native_fields",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        19392,
        21259
      ]
    }
  }
}
```

### generated:12 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a015:p0002",
      "a015:p0564",
      "a015:p0584",
      "barrier:p1-complete",
      "generated:12"
    ],
    "execution_ordinal": 6860,
    "id": "generated:12",
    "members": [
      "generated:12"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0046",
      "barrier:p1-complete",
      "a000:s1601",
      "a000:s1611",
      "a000:s1616",
      "a000:s1621",
      "a000:s1656",
      "a000:s1661",
      "a017:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "generated"
        ],
        "member": "generated:12"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "function:dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders)",
  "source": {
    "asset_bytes": 66526,
    "asset_sha256": "f07e92a7798f137e953ec340f89b4f69d23703f2e8b6654a742f352c7362a5cb",
    "kind": "generated_preimage_evidence_only",
    "selector": null,
    "sha256": "950f22116084159415050ed1d8f3d349c9b61f1d4947264907fb1191793f38b7",
    "source": "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0046",
    "barrier:p1-complete",
    "a000:s1601",
    "a000:s1611",
    "a000:s1616",
    "a000:s1621",
    "a000:s1656",
    "a000:s1661",
    "a017:s0001"
  ],
  "original_asset_pin_verified": true,
  "generated_manifest_unit": {
    "actions": [
      {
        "bytes": 9908,
        "kind": "CREATE FUNCTION",
        "native_node": "CreateFunctionStmt",
        "ordinal": 1,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "5527babba06784d109fbfa7fd6027eff52bdd48636057f56e856e144bde1b1e9",
        "sql_selector": [
          0,
          9908
        ]
      },
      {
        "bytes": 129,
        "kind": "ALTER OWNER",
        "native_node": "AlterOwnerStmt",
        "ordinal": 2,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "e530087e3632156666523da8dbf74487cc0007a0cd1224ac168fb92aefb30350",
        "sql_selector": [
          9908,
          10037
        ]
      },
      {
        "bytes": 112,
        "kind": "REVOKE",
        "native_node": "GrantStmt",
        "ordinal": 3,
        "selector_space": "derived_sql_bundle_utf8_bytes",
        "sha256": "3fed8c1be1633a1d21755e3d85f73874e19c6a45f944079c2cffbafd04d60c75",
        "sql_selector": [
          10037,
          10149
        ]
      }
    ],
    "generation": {
      "bundle_pin": {
        "bytes": 10149,
        "sha256": "950f22116084159415050ed1d8f3d349c9b61f1d4947264907fb1191793f38b7"
      },
      "fixed_step_sha256": "950f22116084159415050ed1d8f3d349c9b61f1d4947264907fb1191793f38b7",
      "function": "_buy_fill_key_native_v1",
      "missing_nullable_allowed": true,
      "missing_nullable_value": false,
      "relation": "shadow_orders",
      "schema": "dayu_platform"
    },
    "id": "generated:12",
    "object": "function:dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders)",
    "source": "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json",
    "specification": {
      "entry_bytes": 11544,
      "entry_sha256": "7256e66ef34bad0a2e2d8a99dc167162227b4d2384aad82fb4a01279fd14a3e5",
      "field_count": 64,
      "json_pointer": "/source_rows/order_before_native_fields",
      "selector_space": "source_json_specification_not_sql",
      "source_byte_selector": [
        28844,
        40388
      ]
    }
  }
}
```

## 生成器与源 pin

```json
{
  "generator": {
    "bytes": 34264,
    "path": "utils/build_q60_formal_inputs.py",
    "sha256": "436d8179746001f43621128a4bc88b31cd5239aee0b5d787d8da66fbe2558560"
  },
  "sources": [
    {
      "bytes": 72825,
      "path": "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json",
      "sha256": "6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce"
    },
    {
      "bytes": 66526,
      "path": "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json",
      "sha256": "f07e92a7798f137e953ec340f89b4f69d23703f2e8b6654a742f352c7362a5cb"
    }
  ]
}
```

## 与 taskA 裁定包对照

组计数与裁定一致。taskA 记录的正文图历史 SHA 与当前字节不同，历史字节及原因未核实；本次仅复算 v5/v6 blocked 相等并核当前 source selector，不把历史运行移植为当前证明。未发现本组计数或裁定方向新增冲突。v6 首错 a068:s0031 与 CREATE SCHEMA 五步不在本组闭包，仍保留阻断。
