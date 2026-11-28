# 第 5 组离线前置材料（窗口 F）

本文件仅为窗口 F 离线前置设计，未执行 SQL、未启动 PG/docker，未授权正式入图。计数互斥：立即进入真实 PG 证据阶段指发布物、前驱及核验契约已经齐备；“需逐项证据”指有明确补证路径；“继续阻断”指尚未封闭范围或整个门仍被阻断。三者均不等于运行通过。

复算：读取 v6/v5 的 blocked；对每条 static_issues[*].issues 取集合。generated、extension、acl 分别取对应标签；第 6 组取扣除 unparsed、implementation_conflict、generated、extension、acl 五标签的余集。用 id 联接 body.source_raw_steps、活动策略 steps；consumer 联接 body.external_preconditions/reference_scope_unresolved/deferred_presence_blockers/deferred_presence_requirements。当前 v5/v6 blocked 数组逐字结构相等，所得 13/4/5/39。selector 均为 UTF-8 原字节左闭右开，不按字符切片。source 以 ../ 开头时解析为工作树父目录下去掉 ../ 的路径，否则相对工作树；校验全文件 asset_sha256 与切片 sha256。generated 的原 selector 是 JSON 规格，不是 SQL；另核 bundle 和三个 action。

共同 PG 验收：原迁移锁下核真实 F0/0010/I、M3 准入，单根事务、禁止未申报目录差集；每个动作核对象 OID/签名、owner、有效 ACL、grantor/grant option、角色继承；正例与错语义负例后强制失败，整根回滚目录摘要一致，原 writer 字节、权限和 F0 守卫不变。所有 PG 结果均未核实。installable=false、live_acl_verified=false 保持。

下列拒绝用例的 P0001 与 Q60_PREWORK_* 均为拟议验收合同，不声称当前实现存在这些 message；原生 SQLSTATE 仅在相应原生语句确实执行时适用。安装端必须先验后写，不能依赖 CREATE IF NOT EXISTS 或 SQL 成功来验真。

可能触及：本组逐条 source 原件、活动策略、正文图、generated/ACL 清单、闭包运行报告、相关 utils 核验器及对应 tests（本次均只读，未修改）。源/selector/顺序/候选范围/权限/生成器 pin 变化都使结论失效；后续只能新建 runtime-obligations-v4.json 及新版本报告，不覆盖 v3、v1–v6、固定 SQL/F0/ACL/原 writers。另一个会话的 o20_profile_schema、human_session、test_b0_preal_install_draft.py 不在写集。

立即/逐项/阻断：0/5/0。保留五条原 DCL，全部需逐项证据；解析成功不是有效 ACL 证明。

a108:s0003、a042:s0003：分别补受控 DO a108:s0001、a042:s0001 的精确生成 SQL/签名及实际可达创建证据；a132:s0004：扩展成员和角色来源依第 4 组；两条通配 REVOKE：在各自 execution_ordinal 的快照核完整函数全集，不能用最终目录代替授权时点。

PG 点：执行前按 schema 枚举 pg_proc（含重载及相应 prokind）和 owner/ACL，和候选全集双向比对；固定角色及继承图；原 DCL 后以 aclexplode 与 has_function_privilege 核原始和有效权限、grantor、grant option、PUBLIC/成员/owner，保留原 writer 可达边界。函数全集变化点：此前 CREATE/DROP/REPLACE、schema 迁入迁出、动态 DO 生成及后续新建函数；后续对象不由早先 REVOKE 自动覆盖。

拒绝设计：缺目标角色（原生 42704）或缺精确重载（原生 42883）须失败；同名错重载、授权时点多一函数/少一函数、残留 PUBLIC/继承 EXECUTE、额外 grant option -> P0001 / Q60_PREWORK_ACL_SCOPE_OR_EFFECT_MISMATCH。不得仅以 DCL 执行成功验收。下附原 entries 及按图顺序列出的静态候选全集；候选不等于动态可达全集。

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

### a108:s0003 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a108:s0003"
    ],
    "execution_ordinal": 3649,
    "id": "a108:s0003",
    "members": [
      "a108:s0003"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a015:p0055"
    ],
    "static_issues": [
      {
        "issues": [
          "acl",
          "external_precondition"
        ],
        "member": "a108:s0003"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "grant:a108:s0003",
  "source": {
    "asset_bytes": 3323,
    "asset_sha256": "c39f39bcaad75ad65da25a50dab681a3af93860b0f749e357d2bb27ccddfbefa",
    "kind": "original_byte_selector",
    "selector": [
      3107,
      3322
    ],
    "sha256": "869160281d0c4f8249c26cfca2bdde426182b7741646022c58643b279b13447f",
    "source": "docs/plans/shadow-execution-owner-20261114/p09-brief-composed-thresholds.sql"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a015:p0055"
  ],
  "original_asset_pin_verified": true,
  "original_selector_pin_verified": true,
  "original_sql": "\nREVOKE ALL ON FUNCTION dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)\n    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;",
  "external_preconditions": [
    {
      "ast_path": "$.objects[0]",
      "baseline_present": false,
      "classification": "Q60_EXTERNAL_PRECONDITION_MISSING",
      "column_path": [],
      "confidence": "native_ast_syntax_not_binding",
      "consumer": "a108:s0003",
      "creator_candidates": [],
      "decoded_character_range": null,
      "hard_creation_reference": true,
      "kind": "function",
      "name": "dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,pg_catalog.bool)",
      "native_semantics": null,
      "phase": "hard_creation_reference",
      "presence_implies_creation_predecessor": null,
      "presence_requirement": false,
      "reason": "grant_target",
      "reference_context": "ddl",
      "runtime_binding_verified": false,
      "runtime_validation_status": "not_run",
      "source": {
        "asset_bytes": 3323,
        "asset_sha256": "c39f39bcaad75ad65da25a50dab681a3af93860b0f749e357d2bb27ccddfbefa",
        "kind": "original_byte_selector",
        "selector": [
          3107,
          3322
        ],
        "sha256": "869160281d0c4f8249c26cfca2bdde426182b7741646022c58643b279b13447f",
        "source": "docs/plans/shadow-execution-owner-20261114/p09-brief-composed-thresholds.sql"
      },
      "statement_sha256": "869160281d0c4f8249c26cfca2bdde426182b7741646022c58643b279b13447f"
    }
  ],
  "original_acl_entry": {
    "id": "a108:s0003",
    "missing": [
      "OBJECT_CREATOR_MISSING"
    ],
    "object_proofs": [
      {
        "creator_steps": [],
        "later_candidates": [],
        "object": "function:dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,pg_catalog.bool)",
        "verified": false
      }
    ],
    "original_acl_source_sha256": "869160281d0c4f8249c26cfca2bdde426182b7741646022c58643b279b13447f",
    "parsed": {
      "object_type": "function",
      "operation": "revoke",
      "privilege_set": [
        {
          "columns": [],
          "name": "execute"
        }
      ],
      "privileges": [
        {
          "columns": [],
          "name": "all"
        }
      ],
      "revoke_behavior": "default",
      "revoke_grant_option_only": false,
      "target_roles": [
        "public",
        "dayu_platform_app",
        "dayu_platform_audit",
        "dayu_platform_system_executor"
      ],
      "targets": [
        "dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,pg_catalog.bool)"
      ],
      "with_grant_option": false
    },
    "parsed_sha256": "08f85ff6d775939edf9fcbe01cf840beaabee1e0f6c2542b41aca2363c9c0cde",
    "proof_sha256": "d246d9d8e178594667b76e4dc9b2a894dc20bbef65a420ce16eb582b34357db5",
    "resolved_acl": false,
    "resolved_asset_order": true,
    "role_proofs": [
      {
        "authority": {
          "basis": "PUBLIC is the implicit PostgreSQL all-roles principal, not a creatable pg_roles entry",
          "creator_step": "builtin:PUBLIC",
          "kind": "builtin_public_principal",
          "precedes": "external:original-0010-real-I-and-M3-0009"
        },
        "role": "public",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS",
          "creation_sql_sha256": "158e64252a1853d5fb6bf1f036a313426e005589042cbed53641f340e2f9c7a9",
          "creator_step": "frontier:0001:dayu_platform_app",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_app",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_audit NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS",
          "creation_sql_sha256": "179fff21edf8776bd94fec561af27f959d4fb2b6183d35b8dd2a900a4836566c",
          "creator_step": "frontier:0001:dayu_platform_audit",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_audit",
        "verified": true
      },
      {
        "authority": {
          "creator_step": "frontier:0010:E:dayu_platform_system_executor",
          "kind": "original_0010_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "receipt_node": "E",
          "required_frontier": "strict original PBFEI/0010",
          "role_names_source": "dayu/investment/storage/migrations/_migration_authority_roles.py",
          "selector": {
            "end": 4427,
            "sha256": "f1b26fc7b0bec1bc9c8e3fe0856d18370747639c36d8344a8d4b31a985544155",
            "start": 4185
          },
          "source": "dayu/investment/storage/migrations/_f0_upgrade_ddl.py"
        },
        "role": "dayu_platform_system_executor",
        "verified": true
      }
    ],
    "selector": [
      3107,
      3322
    ],
    "source": "docs/plans/shadow-execution-owner-20261114/p09-brief-composed-thresholds.sql",
    "source_order_sha256": "32d8b8606dfa3771b71211fc0a12957d88dc07423d65c0db9c76bff339e1a942",
    "sql_text": "\nREVOKE ALL ON FUNCTION dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)\n    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;",
    "variant": "direct_REVOKE_ON_FUNCTION"
  }
}
```

### a132:s0004 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a132:s0002",
      "a132:s0004"
    ],
    "execution_ordinal": 3775,
    "id": "a132:s0004",
    "members": [
      "a132:s0004"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a132:s0002"
    ],
    "static_issues": [
      {
        "issues": [
          "acl",
          "external_precondition"
        ],
        "member": "a132:s0004"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "grant:a132:s0004",
  "source": {
    "asset_bytes": 22622,
    "asset_sha256": "32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5",
    "kind": "original_byte_selector",
    "selector": [
      2128,
      2245
    ],
    "sha256": "2f1394d28f5db7e9e391d719dea7fc9db1102d8be639275130c161f354c00a64",
    "source": "docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a132:s0002"
  ],
  "original_asset_pin_verified": true,
  "original_selector_pin_verified": true,
  "original_sql": "\nGRANT EXECUTE ON FUNCTION dayu_ineligible_identity.uuid_generate_v5(uuid,text) TO dayu_staged_ledger_incident_owner;",
  "external_preconditions": [
    {
      "ast_path": "$.objects[0]",
      "baseline_present": false,
      "classification": "Q60_EXTERNAL_PRECONDITION_MISSING",
      "column_path": [],
      "confidence": "native_ast_syntax_not_binding",
      "consumer": "a132:s0004",
      "creator_candidates": [],
      "decoded_character_range": null,
      "hard_creation_reference": true,
      "kind": "function",
      "name": "dayu_ineligible_identity.uuid_generate_v5(pg_catalog.uuid,pg_catalog.text)",
      "native_semantics": null,
      "phase": "hard_creation_reference",
      "presence_implies_creation_predecessor": null,
      "presence_requirement": false,
      "reason": "grant_target",
      "reference_context": "ddl",
      "runtime_binding_verified": false,
      "runtime_validation_status": "not_run",
      "source": {
        "asset_bytes": 22622,
        "asset_sha256": "32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5",
        "kind": "original_byte_selector",
        "selector": [
          2128,
          2245
        ],
        "sha256": "2f1394d28f5db7e9e391d719dea7fc9db1102d8be639275130c161f354c00a64",
        "source": "docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql"
      },
      "statement_sha256": "2f1394d28f5db7e9e391d719dea7fc9db1102d8be639275130c161f354c00a64"
    }
  ],
  "original_acl_entry": {
    "id": "a132:s0004",
    "missing": [
      "OBJECT_CREATOR_MISSING"
    ],
    "object_proofs": [
      {
        "creator_steps": [],
        "later_candidates": [],
        "object": "function:dayu_ineligible_identity.uuid_generate_v5(pg_catalog.uuid,pg_catalog.text)",
        "verified": false
      }
    ],
    "original_acl_source_sha256": "2f1394d28f5db7e9e391d719dea7fc9db1102d8be639275130c161f354c00a64",
    "parsed": {
      "object_type": "function",
      "operation": "grant",
      "privilege_set": [
        {
          "columns": [],
          "name": "execute"
        }
      ],
      "privileges": [
        {
          "columns": [],
          "name": "execute"
        }
      ],
      "revoke_behavior": "default",
      "revoke_grant_option_only": false,
      "target_roles": [
        "dayu_staged_ledger_incident_owner"
      ],
      "targets": [
        "dayu_ineligible_identity.uuid_generate_v5(pg_catalog.uuid,pg_catalog.text)"
      ],
      "with_grant_option": false
    },
    "parsed_sha256": "c8010e2b03e91662f6c47d63f4dce27cd5a03e24fb953f850133081de8472608",
    "proof_sha256": "746e34093ce23b0249670ee367165308ec41aad60efe799f4ce9ae67f8c57150",
    "resolved_acl": false,
    "resolved_asset_order": true,
    "role_proofs": [
      {
        "authority": {
          "creation_sql_sha256": "1459689fda751b64b0feaee30c068b3a27fa2f48d27fa7bf623b6078d63b4b98",
          "creator_step": "a132:s0002",
          "kind": "pinned_explicit_role_creation",
          "selector": [
            1820,
            1947
          ],
          "source": "docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql"
        },
        "role": "dayu_staged_ledger_incident_owner",
        "verified": true
      }
    ],
    "selector": [
      2128,
      2245
    ],
    "source": "docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql",
    "source_order_sha256": "cda7caca48b2e58f1351f02b6c2736107a6fc8c91148184b70619bddfbc9a119",
    "sql_text": "\nGRANT EXECUTE ON FUNCTION dayu_ineligible_identity.uuid_generate_v5(uuid,text) TO dayu_staged_ledger_incident_owner;",
    "variant": "direct_GRANT_ON_FUNCTION"
  }
}
```

### a023:s0031 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a000:s1436",
      "a023:s0031"
    ],
    "execution_ordinal": 6386,
    "id": "a023:s0031",
    "members": [
      "a023:s0031"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a017:s0001",
      "a022:s0001"
    ],
    "static_issues": [
      {
        "issues": [
          "acl"
        ],
        "member": "a023:s0031"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "grant:a023:s0031",
  "source": {
    "asset_bytes": 9237,
    "asset_sha256": "5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963",
    "kind": "original_byte_selector",
    "selector": [
      8325,
      8466
    ],
    "sha256": "54d6581dd5013000869d9e83f75aa89dbcf8268d424651debdacbea9962e76fb",
    "source": "../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/007_grants.sql"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a017:s0001",
    "a022:s0001"
  ],
  "original_asset_pin_verified": true,
  "original_selector_pin_verified": true,
  "original_sql": "\nREVOKE ALL ON ALL FUNCTIONS IN SCHEMA dayu_shadow_execution FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;",
  "original_acl_entry": {
    "id": "a023:s0031",
    "missing": [
      "WILDCARD_CATALOG_REQUIRED"
    ],
    "object_proofs": [
      {
        "creator_steps": [],
        "later_candidates": [],
        "object": "function_wildcard:dayu_shadow_execution",
        "verified": false
      }
    ],
    "original_acl_source_sha256": "54d6581dd5013000869d9e83f75aa89dbcf8268d424651debdacbea9962e76fb",
    "parsed": {
      "object_type": "function_wildcard",
      "operation": "revoke",
      "privilege_set": [
        {
          "columns": [],
          "name": "execute"
        }
      ],
      "privileges": [
        {
          "columns": [],
          "name": "all"
        }
      ],
      "revoke_behavior": "default",
      "revoke_grant_option_only": false,
      "target_roles": [
        "public",
        "dayu_platform_app",
        "dayu_platform_audit",
        "dayu_platform_system_executor"
      ],
      "targets": [
        "dayu_shadow_execution"
      ],
      "with_grant_option": false
    },
    "parsed_sha256": "8296271051ae7b637af9aaa482942db0f75fc0559bff60bdb1666cde2cf4b0f2",
    "proof_sha256": "30be1e3133eb96000200277981a9f7a8664b05ee1e2b55bf2bafb4c779b1f4b8",
    "resolved_acl": false,
    "resolved_asset_order": true,
    "role_proofs": [
      {
        "authority": {
          "basis": "PUBLIC is the implicit PostgreSQL all-roles principal, not a creatable pg_roles entry",
          "creator_step": "builtin:PUBLIC",
          "kind": "builtin_public_principal",
          "precedes": "external:original-0010-real-I-and-M3-0009"
        },
        "role": "public",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS",
          "creation_sql_sha256": "158e64252a1853d5fb6bf1f036a313426e005589042cbed53641f340e2f9c7a9",
          "creator_step": "frontier:0001:dayu_platform_app",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_app",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_audit NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS",
          "creation_sql_sha256": "179fff21edf8776bd94fec561af27f959d4fb2b6183d35b8dd2a900a4836566c",
          "creator_step": "frontier:0001:dayu_platform_audit",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_audit",
        "verified": true
      },
      {
        "authority": {
          "creator_step": "frontier:0010:E:dayu_platform_system_executor",
          "kind": "original_0010_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "receipt_node": "E",
          "required_frontier": "strict original PBFEI/0010",
          "role_names_source": "dayu/investment/storage/migrations/_migration_authority_roles.py",
          "selector": {
            "end": 4427,
            "sha256": "f1b26fc7b0bec1bc9c8e3fe0856d18370747639c36d8344a8d4b31a985544155",
            "start": 4185
          },
          "source": "dayu/investment/storage/migrations/_f0_upgrade_ddl.py"
        },
        "role": "dayu_platform_system_executor",
        "verified": true
      }
    ],
    "selector": [
      8325,
      8466
    ],
    "source": "../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/007_grants.sql",
    "source_order_sha256": "2811e7c635068feafc1aa8c7654aa05d7fc27e37e85ff2ec1b4105dbb4e60080",
    "sql_text": "\nREVOKE ALL ON ALL FUNCTIONS IN SCHEMA dayu_shadow_execution FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;",
    "variant": "direct_REVOKE_ON_FUNCTION_WILDCARD"
  },
  "static_function_candidates_at_or_before_action": [
    {
      "id": "a017:s0016",
      "object": "function:dayu_shadow_execution._immutable_request_v1()",
      "before_action": true
    },
    {
      "id": "a017:s0017",
      "object": "function:dayu_shadow_execution._immutable_request_v1()",
      "before_action": true
    },
    {
      "id": "a018:s0001",
      "object": "function:dayu_shadow_execution._request_payload_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": true
    },
    {
      "id": "a018:s0002",
      "object": "function:dayu_shadow_execution._source_refs_sha256_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": true
    },
    {
      "id": "a018:s0003",
      "object": "function:dayu_shadow_execution._request_lock_key_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a018:s0004",
      "object": "function:dayu_shadow_execution._assert_application_v1(pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a018:s0005",
      "object": "function:dayu_shadow_execution._bearer_hash_v1(pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a019:s0001",
      "object": "function:dayu_shadow_execution._request_hash_v1(dayu_shadow_execution.shadow_execution_requests)",
      "before_action": true
    },
    {
      "id": "a019:s0002",
      "object": "function:dayu_shadow_execution._authorize_enqueue_bearer_v1(pg_catalog.uuid,pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a019:s0003",
      "object": "function:dayu_shadow_execution._authorize_request_actor_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a020:s0001",
      "object": "function:dayu_shadow_execution.lookup_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a020:s0002",
      "object": "function:dayu_shadow_execution.issue_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a021:s0001",
      "object": "function:dayu_shadow_execution.execute_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a021:s0002",
      "object": "function:dayu_shadow_execution._validate_commit_v1(dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.shadow_commit_result_v1)",
      "before_action": true
    },
    {
      "id": "a022:s0001",
      "object": "function:dayu_shadow_execution._finalize_effect_v1(pg_catalog.uuid,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fee_accruals[],dayu_platform.shadow_fee_accruals[],dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])",
      "before_action": true
    },
    {
      "id": "a023:s0017",
      "object": "function:dayu_shadow_execution._immutable_request_v1()",
      "before_action": true
    },
    {
      "id": "a023:s0018",
      "object": "function:dayu_shadow_execution._request_payload_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": true
    },
    {
      "id": "a023:s0019",
      "object": "function:dayu_shadow_execution._source_refs_sha256_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": true
    },
    {
      "id": "a023:s0020",
      "object": "function:dayu_shadow_execution._request_lock_key_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a023:s0021",
      "object": "function:dayu_shadow_execution._assert_application_v1(pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a023:s0022",
      "object": "function:dayu_shadow_execution._bearer_hash_v1(pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a023:s0023",
      "object": "function:dayu_shadow_execution._request_hash_v1(dayu_shadow_execution.shadow_execution_requests)",
      "before_action": true
    },
    {
      "id": "a023:s0024",
      "object": "function:dayu_shadow_execution._authorize_enqueue_bearer_v1(pg_catalog.uuid,pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a023:s0025",
      "object": "function:dayu_shadow_execution._authorize_request_actor_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a023:s0026",
      "object": "function:dayu_shadow_execution.lookup_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a023:s0027",
      "object": "function:dayu_shadow_execution.issue_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bytea)",
      "before_action": true
    },
    {
      "id": "a023:s0028",
      "object": "function:dayu_shadow_execution.execute_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a023:s0029",
      "object": "function:dayu_shadow_execution._validate_commit_v1(dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.shadow_commit_result_v1)",
      "before_action": true
    },
    {
      "id": "a023:s0030",
      "object": "function:dayu_shadow_execution._finalize_effect_v1(pg_catalog.uuid,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fee_accruals[],dayu_platform.shadow_fee_accruals[],dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])",
      "before_action": true
    },
    {
      "id": "a032:s0001",
      "object": "function:dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a032:s0002",
      "object": "function:dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a033:s0001",
      "object": "function:dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts)",
      "before_action": false
    },
    {
      "id": "a033:s0002",
      "object": "function:dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts)",
      "before_action": false
    },
    {
      "id": "a034:s0001",
      "object": "function:dayu_shadow_execution._build_buy_admission_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_admission_reservation_memberships,pg_catalog.json,pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a034:s0002",
      "object": "function:dayu_shadow_execution._build_buy_admission_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_admission_reservation_memberships,pg_catalog.json,pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a035:s0001",
      "object": "function:dayu_shadow_execution._reviewed_buy_producer_manifest_v1()",
      "before_action": false
    },
    {
      "id": "a035:s0002",
      "object": "function:dayu_shadow_execution._verify_buy_producer_deployment_v1()",
      "before_action": false
    },
    {
      "id": "a035:s0003",
      "object": "function:dayu_shadow_execution._assert_deployed_buy_producer_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a035:s0004",
      "object": "function:dayu_shadow_execution._reviewed_buy_producer_manifest_v1()",
      "before_action": false
    },
    {
      "id": "a035:s0005",
      "object": "function:dayu_shadow_execution._verify_buy_producer_deployment_v1()",
      "before_action": false
    },
    {
      "id": "a035:s0006",
      "object": "function:dayu_shadow_execution._assert_deployed_buy_producer_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a036:s0001",
      "object": "function:dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots[],pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.numeric,pg_catalog.timestamptz)",
      "before_action": false
    },
    {
      "id": "a036:s0002",
      "object": "function:dayu_shadow_execution._assert_buy_admission_child_carrier_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a036:s0003",
      "object": "function:dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],pg_catalog.bytea,pg_catalog.bytea,dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "a036:s0004",
      "object": "function:dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots[],pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.numeric,pg_catalog.timestamptz)",
      "before_action": false
    },
    {
      "id": "a036:s0005",
      "object": "function:dayu_shadow_execution._assert_buy_admission_child_carrier_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a036:s0006",
      "object": "function:dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],pg_catalog.bytea,pg_catalog.bytea,dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "a037:s0001",
      "object": "function:dayu_shadow_execution._execute_locked_buy_admission_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a037:s0002",
      "object": "function:dayu_shadow_execution._execute_locked_buy_admission_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a038:s0001",
      "object": "function:dayu_shadow_execution._plan_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a038:s0002",
      "object": "function:dayu_shadow_execution._plan_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a039:s0001",
      "object": "function:dayu_shadow_execution._plan_buy_admission_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.numeric)",
      "before_action": false
    },
    {
      "id": "a039:s0002",
      "object": "function:dayu_shadow_execution._plan_buy_admission_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.numeric)",
      "before_action": false
    },
    {
      "id": "a040:s0001",
      "object": "function:dayu_shadow_execution._capture_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a040:s0002",
      "object": "function:dayu_shadow_execution._capture_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a041:s0003",
      "object": "function:dayu_shadow_execution._plan_buy_admission_order_id_v1(pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a041:s0004",
      "object": "function:dayu_shadow_execution._build_buy_admission_order_event_v1(dayu_platform.shadow_orders,dayu_platform.shadow_orders,dayu_platform.shadow_order_events)",
      "before_action": false
    },
    {
      "id": "a041:s0005",
      "object": "function:dayu_shadow_execution._buy_admission_order_preimages_v6(dayu_platform.shadow_orders)",
      "before_action": false
    },
    {
      "id": "a041:s0006",
      "object": "function:dayu_shadow_execution._write_buy_admission_order_v1(pg_catalog.bpchar,dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships)",
      "before_action": false
    },
    {
      "id": "a041:s0007",
      "object": "function:dayu_shadow_execution._plan_buy_admission_order_id_v1(pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a041:s0008",
      "object": "function:dayu_shadow_execution._buy_admission_order_preimages_v6(dayu_platform.shadow_orders)",
      "before_action": false
    },
    {
      "id": "a041:s0009",
      "object": "function:dayu_shadow_execution._build_buy_admission_order_event_v1(dayu_platform.shadow_orders,dayu_platform.shadow_orders,dayu_platform.shadow_order_events)",
      "before_action": false
    },
    {
      "id": "a041:s0010",
      "object": "function:dayu_shadow_execution._write_buy_admission_order_v1(pg_catalog.bpchar,dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships)",
      "before_action": false
    },
    {
      "id": "a042:s0002",
      "object": "function:dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a044:s0003",
      "object": "function:dayu_shadow_execution._admission_pre_e_entry_v5(pg_catalog.text,pg_catalog.text,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a044:s0004",
      "object": "function:dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a044:s0005",
      "object": "function:dayu_shadow_execution._admission_pre_e_entry_v5(pg_catalog.text,pg_catalog.text,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a044:s0006",
      "object": "function:dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a045:s0012",
      "object": "function:dayu_shadow_execution._assert_buy_admission_replay_v1(dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.buy_admission_replay_v1)",
      "before_action": false
    },
    {
      "id": "a045:s0013",
      "object": "function:dayu_shadow_execution._read_buy_admission_replay_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a045:s0014",
      "object": "function:dayu_shadow_execution._retain_buy_admission_replay_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea,dayu_platform.shadow_projection_receipts,pg_catalog.timestamptz,dayu_shadow_execution.shadow_commit_result_v1)",
      "before_action": false
    },
    {
      "id": "a045:s0015",
      "object": "function:dayu_shadow_execution._assert_buy_admission_replay_v1(dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.buy_admission_replay_v1)",
      "before_action": false
    },
    {
      "id": "a045:s0016",
      "object": "function:dayu_shadow_execution._read_buy_admission_replay_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a045:s0017",
      "object": "function:dayu_shadow_execution._retain_buy_admission_replay_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea,dayu_platform.shadow_projection_receipts,pg_catalog.timestamptz,dayu_shadow_execution.shadow_commit_result_v1)",
      "before_action": false
    },
    {
      "id": "a046:s0001",
      "object": "function:dayu_shadow_execution._seal_buy_admission_reservation_v1(dayu_platform.shadow_reservations)",
      "before_action": false
    },
    {
      "id": "a046:s0002",
      "object": "function:dayu_shadow_execution._seal_buy_admission_reservation_v1(dayu_platform.shadow_reservations)",
      "before_action": false
    },
    {
      "id": "a047:s0001",
      "object": "function:dayu_shadow_execution._buy_admission_cash_resource_hash_v1(dayu_platform.shadow_cash_accounts)",
      "before_action": false
    },
    {
      "id": "a047:s0002",
      "object": "function:dayu_shadow_execution._buy_admission_receipt_hash_v1(dayu_platform.shadow_admission_receipts)",
      "before_action": false
    },
    {
      "id": "a047:s0003",
      "object": "function:dayu_shadow_execution._buy_admission_member_hash_v1(dayu_platform.shadow_admission_reservation_memberships)",
      "before_action": false
    },
    {
      "id": "a047:s0004",
      "object": "function:dayu_shadow_execution._buy_admission_reservation_delta_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_admission_reservation_memberships)",
      "before_action": false
    },
    {
      "id": "a047:s0005",
      "object": "function:dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.numeric)",
      "before_action": false
    },
    {
      "id": "a047:s0006",
      "object": "function:dayu_shadow_execution._assert_actual_buy_admission_effect_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a047:s0007",
      "object": "function:dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.numeric)",
      "before_action": false
    },
    {
      "id": "a047:s0008",
      "object": "function:dayu_shadow_execution._seal_buy_admission_member_row_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_reservations,dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "a047:s0009",
      "object": "function:dayu_shadow_execution._buy_admission_cash_resource_hash_v1(dayu_platform.shadow_cash_accounts)",
      "before_action": false
    },
    {
      "id": "a047:s0010",
      "object": "function:dayu_shadow_execution._buy_admission_receipt_hash_v1(dayu_platform.shadow_admission_receipts)",
      "before_action": false
    },
    {
      "id": "a047:s0011",
      "object": "function:dayu_shadow_execution._buy_admission_member_hash_v1(dayu_platform.shadow_admission_reservation_memberships)",
      "before_action": false
    },
    {
      "id": "a047:s0012",
      "object": "function:dayu_shadow_execution._buy_admission_reservation_delta_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_admission_reservation_memberships)",
      "before_action": false
    },
    {
      "id": "a047:s0013",
      "object": "function:dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.numeric)",
      "before_action": false
    },
    {
      "id": "a047:s0014",
      "object": "function:dayu_shadow_execution._assert_actual_buy_admission_effect_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a047:s0015",
      "object": "function:dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.numeric)",
      "before_action": false
    },
    {
      "id": "a047:s0016",
      "object": "function:dayu_shadow_execution._seal_buy_admission_member_row_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_reservations,dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "a048:s0001",
      "object": "function:dayu_shadow_execution._plan_buy_reserve_source_v1(dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a048:s0002",
      "object": "function:dayu_shadow_execution._plan_buy_reserve_source_v1(dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a049:s0006",
      "object": "function:dayu_shadow_execution._buy_admission_execution_result_v1(dayu_shadow_execution.shadow_execution_requests,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions)",
      "before_action": false
    },
    {
      "id": "a049:s0007",
      "object": "function:dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a049:s0008",
      "object": "function:dayu_shadow_execution._produce_proposal_effects_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a049:s0009",
      "object": "function:dayu_shadow_execution._buy_admission_execution_result_v1(dayu_shadow_execution.shadow_execution_requests,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions)",
      "before_action": false
    },
    {
      "id": "a049:s0010",
      "object": "function:dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a049:s0011",
      "object": "function:dayu_shadow_execution._produce_proposal_effects_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a050:s0003",
      "object": "function:dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a050:s0004",
      "object": "function:dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a050:s0006",
      "object": "function:dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a050:s0007",
      "object": "function:dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a051:s0002",
      "object": "function:dayu_shadow_execution._read_buy_claim_economic_inputs_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a051:s0003",
      "object": "function:dayu_shadow_execution._read_buy_claim_economic_inputs_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a052:s0001",
      "object": "function:dayu_shadow_execution._combined_buy_replay_catalog_v1()",
      "before_action": false
    },
    {
      "id": "a052:s0002",
      "object": "function:dayu_shadow_execution._combined_buy_replay_catalog_v1()",
      "before_action": false
    },
    {
      "id": "a052:s0004",
      "object": "function:dayu_shadow_execution._reviewed_buy_combined_manifest_v1()",
      "before_action": false
    },
    {
      "id": "a052:s0005",
      "object": "function:dayu_shadow_execution._verify_buy_combined_deployment_v1()",
      "before_action": false
    },
    {
      "id": "a052:s0006",
      "object": "function:dayu_shadow_execution._dispatch_deployed_buy_producer_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a052:s0007",
      "object": "function:dayu_shadow_execution._reviewed_buy_combined_manifest_v1()",
      "before_action": false
    },
    {
      "id": "a052:s0008",
      "object": "function:dayu_shadow_execution._verify_buy_combined_deployment_v1()",
      "before_action": false
    },
    {
      "id": "a052:s0009",
      "object": "function:dayu_shadow_execution._dispatch_deployed_buy_producer_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a053:s0001",
      "object": "function:dayu_shadow_execution._build_buy_fill_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots,pg_catalog.uuid,dayu_platform.shadow_admission_reservation_memberships,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.json,pg_catalog.json,dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a053:s0002",
      "object": "function:dayu_shadow_execution._build_buy_fill_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots,pg_catalog.uuid,dayu_platform.shadow_admission_reservation_memberships,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.json,pg_catalog.json,dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a054:s0001",
      "object": "function:dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(pg_catalog.uuid,pg_catalog.bpchar,dayu_platform.quant_policy_snapshots,pg_catalog.uuid,pg_catalog.numeric,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a054:s0002",
      "object": "function:dayu_shadow_execution._plan_locked_initial_buy_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a054:s0003",
      "object": "function:dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(pg_catalog.uuid,pg_catalog.bpchar,dayu_platform.quant_policy_snapshots,pg_catalog.uuid,pg_catalog.numeric,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a054:s0004",
      "object": "function:dayu_shadow_execution._plan_locked_initial_buy_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a055:s0001",
      "object": "function:dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(dayu_platform.shadow_fills,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])",
      "before_action": false
    },
    {
      "id": "a055:s0002",
      "object": "function:dayu_shadow_execution._plan_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations)",
      "before_action": false
    },
    {
      "id": "a055:s0003",
      "object": "function:dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(dayu_platform.shadow_fills,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])",
      "before_action": false
    },
    {
      "id": "a055:s0004",
      "object": "function:dayu_shadow_execution._plan_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations)",
      "before_action": false
    },
    {
      "id": "a056:s0001",
      "object": "function:dayu_shadow_execution._plan_buy_fill_native_leaves_v1(dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,pg_catalog.bpchar,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.date,pg_catalog.timestamptz)",
      "before_action": false
    },
    {
      "id": "a056:s0002",
      "object": "function:dayu_shadow_execution._bind_buy_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots)",
      "before_action": false
    },
    {
      "id": "a056:s0003",
      "object": "function:dayu_shadow_execution._plan_buy_fill_native_leaves_v1(dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,pg_catalog.bpchar,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.date,pg_catalog.timestamptz)",
      "before_action": false
    },
    {
      "id": "a056:s0004",
      "object": "function:dayu_shadow_execution._bind_buy_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots)",
      "before_action": false
    },
    {
      "id": "a057:s0003",
      "object": "function:dayu_shadow_execution._buy_fill_transition_last_fx_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a057:s0004",
      "object": "function:dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints)",
      "before_action": false
    },
    {
      "id": "a057:s0005",
      "object": "function:dayu_shadow_execution._buy_fill_transition_order_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0006",
      "object": "function:dayu_shadow_execution._plan_buy_fill_transition_children_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0007",
      "object": "function:dayu_shadow_execution._assert_buy_fill_transition_parents_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0008",
      "object": "function:dayu_shadow_execution._write_buy_fill_order_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0009",
      "object": "function:dayu_shadow_execution._advance_buy_fill_checkpoint_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills,dayu_platform.shadow_settlement_obligations)",
      "before_action": false
    },
    {
      "id": "a057:s0010",
      "object": "function:dayu_shadow_execution._buy_fill_transition_last_fx_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a057:s0011",
      "object": "function:dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints)",
      "before_action": false
    },
    {
      "id": "a057:s0012",
      "object": "function:dayu_shadow_execution._buy_fill_transition_order_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0013",
      "object": "function:dayu_shadow_execution._plan_buy_fill_transition_children_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0014",
      "object": "function:dayu_shadow_execution._assert_buy_fill_transition_parents_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0015",
      "object": "function:dayu_shadow_execution._write_buy_fill_order_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills)",
      "before_action": false
    },
    {
      "id": "a057:s0016",
      "object": "function:dayu_shadow_execution._advance_buy_fill_checkpoint_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills,dayu_platform.shadow_settlement_obligations)",
      "before_action": false
    },
    {
      "id": "a058:s0001",
      "object": "function:dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a058:s0002",
      "object": "function:dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a059:s0001",
      "object": "function:dayu_shadow_execution._buy_fill_effect_identity_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a059:s0002",
      "object": "function:dayu_shadow_execution._buy_fill_effect_scope_v1(pg_catalog.jsonb)",
      "before_action": false
    },
    {
      "id": "a059:s0003",
      "object": "function:dayu_shadow_execution._buy_fill_state_record_v1(pg_catalog.json,pg_catalog.jsonb,pg_catalog.jsonb,pg_catalog.text,pg_catalog.int8,pg_catalog.bool,pg_catalog.bool)",
      "before_action": false
    },
    {
      "id": "a059:s0004",
      "object": "function:dayu_shadow_execution._buy_fill_state_root_v1(pg_catalog.text,pg_catalog.jsonb,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a059:s0005",
      "object": "function:dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(dayu_platform.shadow_cash_accounts)",
      "before_action": false
    },
    {
      "id": "a059:s0006",
      "object": "function:dayu_shadow_execution._plan_buy_fill_state_roots_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_reservations,dayu_platform.shadow_position_lots,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.int4)",
      "before_action": false
    },
    {
      "id": "a059:s0007",
      "object": "function:dayu_shadow_execution._buy_fill_effect_identity_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a059:s0008",
      "object": "function:dayu_shadow_execution._buy_fill_effect_scope_v1(pg_catalog.jsonb)",
      "before_action": false
    },
    {
      "id": "a059:s0009",
      "object": "function:dayu_shadow_execution._buy_fill_state_record_v1(pg_catalog.json,pg_catalog.jsonb,pg_catalog.jsonb,pg_catalog.text,pg_catalog.int8,pg_catalog.bool,pg_catalog.bool)",
      "before_action": false
    },
    {
      "id": "a059:s0010",
      "object": "function:dayu_shadow_execution._buy_fill_state_root_v1(pg_catalog.text,pg_catalog.jsonb,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a059:s0011",
      "object": "function:dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(dayu_platform.shadow_cash_accounts)",
      "before_action": false
    },
    {
      "id": "a059:s0012",
      "object": "function:dayu_shadow_execution._plan_buy_fill_state_roots_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_reservations,dayu_platform.shadow_position_lots,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.int4)",
      "before_action": false
    },
    {
      "id": "a060:s0001",
      "object": "function:dayu_shadow_execution._plan_buy_fill_t1_detached_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots)",
      "before_action": false
    },
    {
      "id": "a060:s0002",
      "object": "function:dayu_shadow_execution._bind_buy_fill_t1_detached_v1(pg_catalog.uuid,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "a060:s0003",
      "object": "function:dayu_shadow_execution._plan_buy_fill_t1_detached_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots)",
      "before_action": false
    },
    {
      "id": "a060:s0004",
      "object": "function:dayu_shadow_execution._bind_buy_fill_t1_detached_v1(pg_catalog.uuid,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "a061:s0003",
      "object": "function:dayu_shadow_execution._plan_buy_fill_t1_ids_v1(pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a061:s0004",
      "object": "function:dayu_shadow_execution._buy_fill_t1_immutable_v1(dayu_platform.shadow_settlement_obligations)",
      "before_action": false
    },
    {
      "id": "a061:s0005",
      "object": "function:dayu_shadow_execution._buy_fill_t1_job_time_v1(pg_catalog.timestamptz)",
      "before_action": false
    },
    {
      "id": "a061:s0006",
      "object": "function:dayu_shadow_execution._plan_buy_fill_t1_v1(pg_catalog.uuid,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts,dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a061:s0007",
      "object": "function:dayu_shadow_execution._plan_buy_fill_t1_ids_v1(pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a061:s0008",
      "object": "function:dayu_shadow_execution._buy_fill_t1_immutable_v1(dayu_platform.shadow_settlement_obligations)",
      "before_action": false
    },
    {
      "id": "a061:s0009",
      "object": "function:dayu_shadow_execution._buy_fill_t1_job_time_v1(pg_catalog.timestamptz)",
      "before_action": false
    },
    {
      "id": "a061:s0010",
      "object": "function:dayu_shadow_execution._plan_buy_fill_t1_v1(pg_catalog.uuid,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts,dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a062:s0017",
      "object": "function:dayu_shadow_execution._verify_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a062:s0018",
      "object": "function:dayu_shadow_execution._execute_locked_buy_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a062:s0019",
      "object": "function:dayu_shadow_execution._verify_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles)",
      "before_action": false
    },
    {
      "id": "a062:s0020",
      "object": "function:dayu_shadow_execution._execute_locked_buy_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a063:s0007",
      "object": "function:dayu_shadow_execution._check_buy_market_reference_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a063:s0008",
      "object": "function:dayu_shadow_execution._check_buy_market_reference_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a064:s0001",
      "object": "function:dayu_shadow_execution._read_locked_buy_funding_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a064:s0002",
      "object": "function:dayu_shadow_execution._read_locked_buy_funding_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a065:s0005",
      "object": "function:dayu_shadow_execution._read_single_buy_population_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a065:s0006",
      "object": "function:dayu_shadow_execution._read_single_buy_population_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a099:s0001",
      "object": "function:dayu_shadow_execution._authorize_human_action_v1(pg_catalog.uuid,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a028:s0013",
      "object": "function:dayu_shadow_execution._guard_published_brief_ack_v1()",
      "before_action": false
    },
    {
      "id": "a028:s0014",
      "object": "function:dayu_shadow_execution._guard_published_brief_ack_v1()",
      "before_action": false
    },
    {
      "id": "a028:s0022",
      "object": "function:dayu_shadow_execution.record_published_brief_acknowledgement_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a028:s0023",
      "object": "function:dayu_shadow_execution.record_published_brief_acknowledgement_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a099:s0010",
      "object": "function:dayu_shadow_execution.record_human_decision_action_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a099:s0011",
      "object": "function:dayu_shadow_execution._authorize_human_action_v1(pg_catalog.uuid,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a099:s0012",
      "object": "function:dayu_shadow_execution.record_human_decision_action_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a119:s0001",
      "object": "function:dayu_shadow_execution._admit_execution_claim_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a119:s0002",
      "object": "function:dayu_shadow_execution._read_admitted_single_buy_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a119:s0003",
      "object": "function:dayu_shadow_execution._admit_execution_claim_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a119:s0004",
      "object": "function:dayu_shadow_execution._read_admitted_single_buy_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a119:s0006",
      "object": "function:dayu_shadow_execution.execute_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a120:s0008",
      "object": "function:dayu_shadow_execution.read_published_brief_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a120:s0009",
      "object": "function:dayu_shadow_execution.read_published_brief_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a121:s0001",
      "object": "function:dayu_shadow_execution._check_execution_claim_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bool)",
      "before_action": false
    },
    {
      "id": "a121:s0002",
      "object": "function:dayu_shadow_execution._recheck_locked_execution_claim_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a121:s0003",
      "object": "function:dayu_shadow_execution._check_execution_claim_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bool)",
      "before_action": false
    },
    {
      "id": "a121:s0004",
      "object": "function:dayu_shadow_execution._recheck_locked_execution_claim_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a123:s0009",
      "object": "function:dayu_shadow_execution._assert_shadow_fill_publisher_v1(pg_catalog.uuid,name,pg_catalog.oid)",
      "before_action": false
    },
    {
      "id": "a123:s0010",
      "object": "function:dayu_shadow_execution._shadow_fill_release_for_bytes_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a123:s0011",
      "object": "function:dayu_shadow_execution._shadow_fill_config_receipt_v1(dayu_fill_source.release_approvals_v1,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a123:s0012",
      "object": "function:dayu_shadow_execution._guard_shadow_fill_config_artifact_v1()",
      "before_action": false
    },
    {
      "id": "a123:s0013",
      "object": "function:dayu_shadow_execution._verify_shadow_fill_config_origin_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a123:s0014",
      "object": "function:dayu_shadow_execution._write_shadow_fill_config_artifact_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea,pg_catalog.bpchar,pg_catalog.bytea,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a123:s0015",
      "object": "function:dayu_shadow_execution.publish_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a123:s0016",
      "object": "function:dayu_shadow_execution.activate_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a123:s0017",
      "object": "function:dayu_shadow_execution._assert_shadow_fill_publisher_v1(pg_catalog.uuid,name,pg_catalog.oid)",
      "before_action": false
    },
    {
      "id": "a123:s0018",
      "object": "function:dayu_shadow_execution._shadow_fill_release_for_bytes_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a123:s0019",
      "object": "function:dayu_shadow_execution._shadow_fill_config_receipt_v1(dayu_fill_source.release_approvals_v1,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a123:s0020",
      "object": "function:dayu_shadow_execution._guard_shadow_fill_config_artifact_v1()",
      "before_action": false
    },
    {
      "id": "a123:s0021",
      "object": "function:dayu_shadow_execution._verify_shadow_fill_config_origin_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a123:s0022",
      "object": "function:dayu_shadow_execution._write_shadow_fill_config_artifact_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea,pg_catalog.bpchar,pg_catalog.bytea,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a123:s0023",
      "object": "function:dayu_shadow_execution.publish_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea)",
      "before_action": false
    },
    {
      "id": "a123:s0024",
      "object": "function:dayu_shadow_execution.activate_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a126:s0001",
      "object": "function:dayu_shadow_execution._read_sealed_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a126:s0002",
      "object": "function:dayu_shadow_execution._read_sealed_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a127:s0009",
      "object": "function:dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a127:s0010",
      "object": "function:dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a127:s0011",
      "object": "function:dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1()",
      "before_action": false
    },
    {
      "id": "a127:s0012",
      "object": "function:dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(dayu_platform.quant_artifacts)",
      "before_action": false
    },
    {
      "id": "a127:s0013",
      "object": "function:dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a127:s0014",
      "object": "function:dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a127:s0015",
      "object": "function:dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a127:s0016",
      "object": "function:dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a127:s0017",
      "object": "function:dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1()",
      "before_action": false
    },
    {
      "id": "a127:s0018",
      "object": "function:dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(dayu_platform.quant_artifacts)",
      "before_action": false
    },
    {
      "id": "a127:s0019",
      "object": "function:dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a127:s0020",
      "object": "function:dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a128:s0003",
      "object": "function:dayu_shadow_execution._resolve_shadow_fill_market_source_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a128:s0004",
      "object": "function:dayu_shadow_execution._resolve_shadow_fill_market_source_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a129:s0012",
      "object": "function:dayu_shadow_execution._assert_shadow_fill_source_approval_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a129:s0013",
      "object": "function:dayu_shadow_execution._assert_shadow_fill_source_approval_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a130:s0001",
      "object": "function:dayu_shadow_execution._read_shadow_fill_calendar_session_v1(pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.json,pg_catalog.json,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a130:s0002",
      "object": "function:dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a130:s0003",
      "object": "function:dayu_shadow_execution._select_shadow_fill_sources_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a130:s0004",
      "object": "function:dayu_shadow_execution._read_shadow_fill_calendar_session_v1(pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.json,pg_catalog.json,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a130:s0005",
      "object": "function:dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a130:s0006",
      "object": "function:dayu_shadow_execution._select_shadow_fill_sources_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
      "before_action": false
    },
    {
      "id": "a131:s0001",
      "object": "function:dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(pg_catalog.uuid,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a131:s0002",
      "object": "function:dayu_shadow_execution._read_shadow_fill_source_slice_v1(pg_catalog.uuid,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a131:s0003",
      "object": "function:dayu_shadow_execution._select_shadow_fill_tradability_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.json,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.timestamptz,pg_catalog.timestamptz,pg_catalog.timestamptz,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a131:s0004",
      "object": "function:dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(pg_catalog.uuid,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a131:s0005",
      "object": "function:dayu_shadow_execution._read_shadow_fill_source_slice_v1(pg_catalog.uuid,pg_catalog.json)",
      "before_action": false
    },
    {
      "id": "a131:s0006",
      "object": "function:dayu_shadow_execution._select_shadow_fill_tradability_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.json,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.timestamptz,pg_catalog.timestamptz,pg_catalog.timestamptz,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a133:s0001",
      "object": "function:dayu_shadow_execution._stage_o14_buy_t1_parent_v1(pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])",
      "before_action": false
    },
    {
      "id": "a133:s0002",
      "object": "function:dayu_shadow_execution._guard_o14_buy_t1_complete_v1()",
      "before_action": false
    },
    {
      "id": "a133:s0003",
      "object": "function:dayu_shadow_execution._stage_o14_buy_t1_parent_v1(pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])",
      "before_action": false
    },
    {
      "id": "a133:s0004",
      "object": "function:dayu_shadow_execution._guard_o14_buy_t1_complete_v1()",
      "before_action": false
    },
    {
      "id": "a135:s0001",
      "object": "function:dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a135:s0002",
      "object": "function:dayu_shadow_execution._create_o15_buy_t1_obligation_v1(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_ledger_postings[])",
      "before_action": false
    },
    {
      "id": "a135:s0003",
      "object": "function:dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a135:s0004",
      "object": "function:dayu_shadow_execution._create_o15_buy_t1_obligation_v1(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_ledger_postings[])",
      "before_action": false
    },
    {
      "id": "generated:00",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.baseline_allocation_lines)",
      "before_action": false
    },
    {
      "id": "generated:01",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.quant_policy_snapshots)",
      "before_action": false
    },
    {
      "id": "generated:02",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.risk_verdicts)",
      "before_action": false
    },
    {
      "id": "generated:03",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_cash_accounts)",
      "before_action": false
    },
    {
      "id": "generated:04",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_portfolios)",
      "before_action": false
    },
    {
      "id": "generated:05",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_position_lots)",
      "before_action": false
    },
    {
      "id": "generated:06",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_projection_receipts)",
      "before_action": false
    },
    {
      "id": "generated:07",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_reservations)",
      "before_action": false
    },
    {
      "id": "generated:08",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposal_lines)",
      "before_action": false
    },
    {
      "id": "generated:09",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposals)",
      "before_action": false
    },
    {
      "id": "generated:10",
      "object": "function:dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.treatment_lines)",
      "before_action": false
    },
    {
      "id": "generated:11",
      "object": "function:dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests)",
      "before_action": false
    },
    {
      "id": "generated:12",
      "object": "function:dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders)",
      "before_action": false
    }
  ]
}
```

### a042:s0003 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a124:s0002",
      "a042:s0003"
    ],
    "execution_ordinal": 6415,
    "id": "a042:s0003",
    "members": [
      "a042:s0003"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a124:s0002"
    ],
    "static_issues": [
      {
        "issues": [
          "acl",
          "external_precondition"
        ],
        "member": "a042:s0003"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "grant:a042:s0003",
  "source": {
    "asset_bytes": 2651,
    "asset_sha256": "97a01fb08bb3dd35f5040076d3ec3dee42f13f7a43d150e42ddbf6069ff7dd66",
    "kind": "original_byte_selector",
    "selector": [
      2432,
      2650
    ],
    "sha256": "f9f0419efb885c5a1078451df635101d6a8bacb21cfc9f911885f9180b632b41",
    "source": "docs/plans/shadow-execution-owner-20261114/buy-admission-owner-checkpoint.sql"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a124:s0002"
  ],
  "original_asset_pin_verified": true,
  "original_selector_pin_verified": true,
  "original_sql": "\nREVOKE ALL ON FUNCTION dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,bigint)\nFROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;",
  "external_preconditions": [
    {
      "ast_path": "$.objects[0]",
      "baseline_present": false,
      "classification": "Q60_EXTERNAL_PRECONDITION_MISSING",
      "column_path": [],
      "confidence": "native_ast_syntax_not_binding",
      "consumer": "a042:s0003",
      "creator_candidates": [],
      "decoded_character_range": null,
      "hard_creation_reference": true,
      "kind": "function",
      "name": "dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
      "native_semantics": null,
      "phase": "hard_creation_reference",
      "presence_implies_creation_predecessor": null,
      "presence_requirement": false,
      "reason": "grant_target",
      "reference_context": "ddl",
      "runtime_binding_verified": false,
      "runtime_validation_status": "not_run",
      "source": {
        "asset_bytes": 2651,
        "asset_sha256": "97a01fb08bb3dd35f5040076d3ec3dee42f13f7a43d150e42ddbf6069ff7dd66",
        "kind": "original_byte_selector",
        "selector": [
          2432,
          2650
        ],
        "sha256": "f9f0419efb885c5a1078451df635101d6a8bacb21cfc9f911885f9180b632b41",
        "source": "docs/plans/shadow-execution-owner-20261114/buy-admission-owner-checkpoint.sql"
      },
      "statement_sha256": "f9f0419efb885c5a1078451df635101d6a8bacb21cfc9f911885f9180b632b41"
    }
  ],
  "original_acl_entry": {
    "id": "a042:s0003",
    "missing": [
      "OBJECT_CREATOR_MISSING"
    ],
    "object_proofs": [
      {
        "creator_steps": [],
        "later_candidates": [],
        "object": "function:dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)",
        "verified": false
      }
    ],
    "original_acl_source_sha256": "f9f0419efb885c5a1078451df635101d6a8bacb21cfc9f911885f9180b632b41",
    "parsed": {
      "object_type": "function",
      "operation": "revoke",
      "privilege_set": [
        {
          "columns": [],
          "name": "execute"
        }
      ],
      "privileges": [
        {
          "columns": [],
          "name": "all"
        }
      ],
      "revoke_behavior": "default",
      "revoke_grant_option_only": false,
      "target_roles": [
        "public",
        "dayu_platform_app",
        "dayu_platform_audit",
        "dayu_platform_system_executor",
        "dayu_shadow_fill_publisher"
      ],
      "targets": [
        "dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)"
      ],
      "with_grant_option": false
    },
    "parsed_sha256": "7aa58d4ba1d74c047b98af61f5995ffe3b94cd8db418b06a1c46abce53c329ea",
    "proof_sha256": "97a772db16b889625f0d5c0e77a6b0460f4518747aecb854d5bc95f2dcf5588d",
    "resolved_acl": false,
    "resolved_asset_order": true,
    "role_proofs": [
      {
        "authority": {
          "basis": "PUBLIC is the implicit PostgreSQL all-roles principal, not a creatable pg_roles entry",
          "creator_step": "builtin:PUBLIC",
          "kind": "builtin_public_principal",
          "precedes": "external:original-0010-real-I-and-M3-0009"
        },
        "role": "public",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS",
          "creation_sql_sha256": "158e64252a1853d5fb6bf1f036a313426e005589042cbed53641f340e2f9c7a9",
          "creator_step": "frontier:0001:dayu_platform_app",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_app",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_audit NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS",
          "creation_sql_sha256": "179fff21edf8776bd94fec561af27f959d4fb2b6183d35b8dd2a900a4836566c",
          "creator_step": "frontier:0001:dayu_platform_audit",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_audit",
        "verified": true
      },
      {
        "authority": {
          "creator_step": "frontier:0010:E:dayu_platform_system_executor",
          "kind": "original_0010_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "receipt_node": "E",
          "required_frontier": "strict original PBFEI/0010",
          "role_names_source": "dayu/investment/storage/migrations/_migration_authority_roles.py",
          "selector": {
            "end": 4427,
            "sha256": "f1b26fc7b0bec1bc9c8e3fe0856d18370747639c36d8344a8d4b31a985544155",
            "start": 4185
          },
          "source": "dayu/investment/storage/migrations/_f0_upgrade_ddl.py"
        },
        "role": "dayu_platform_system_executor",
        "verified": true
      },
      {
        "authority": {
          "creation_sql_sha256": "e9821da49dc80b6d43528b67d0916a14086c5980bc2714d9957fb7fb5c613bc6",
          "creator_step": "a124:s0002",
          "kind": "pinned_explicit_role_creation",
          "selector": [
            489,
            614
          ],
          "source": "docs/plans/shadow-execution-owner-20261114/shadow-fill-config-release.sql"
        },
        "role": "dayu_shadow_fill_publisher",
        "verified": true
      }
    ],
    "selector": [
      2432,
      2650
    ],
    "source": "docs/plans/shadow-execution-owner-20261114/buy-admission-owner-checkpoint.sql",
    "source_order_sha256": "8c8d6ef8ed5091ab6923ccacab22f46b44564ac31a916277a4750811e8e475f8",
    "sql_text": "\nREVOKE ALL ON FUNCTION dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,bigint)\nFROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;",
    "variant": "direct_REVOKE_ON_FUNCTION"
  }
}
```

### a122:s0044 — 需逐项证据

原件 pin 校验仅证明字节身份；创建、绑定和有效权限未核实。

```json
{
  "blocked": {
    "blocked_by": [
      "a122:s0044"
    ],
    "execution_ordinal": 6627,
    "id": "a122:s0044",
    "members": [
      "a122:s0044"
    ],
    "reason": "static_unresolved",
    "requires": [
      "external:original-0010-real-I-and-M3-0009",
      "a122:s0002"
    ],
    "static_issues": [
      {
        "issues": [
          "acl"
        ],
        "member": "a122:s0044"
      }
    ],
    "validation_status": "not_run"
  },
  "object": "grant:a122:s0044",
  "source": {
    "asset_bytes": 23237,
    "asset_sha256": "0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1",
    "kind": "original_byte_selector",
    "selector": [
      22796,
      22937
    ],
    "sha256": "a231d00e24a8e3aa49721ae8e3c288c065ed94c01055fcc55d33cee124e98fc2",
    "source": "docs/plans/shadow-execution-owner-20261114/shadow-fill-config-binding.sql"
  },
  "requires": [
    "external:original-0010-real-I-and-M3-0009",
    "a122:s0002"
  ],
  "original_asset_pin_verified": true,
  "original_selector_pin_verified": true,
  "original_sql": "\nREVOKE ALL ON ALL FUNCTIONS IN SCHEMA dayu_fill_control\n    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;",
  "original_acl_entry": {
    "id": "a122:s0044",
    "missing": [
      "WILDCARD_CATALOG_REQUIRED"
    ],
    "object_proofs": [
      {
        "creator_steps": [],
        "later_candidates": [],
        "object": "function_wildcard:dayu_fill_control",
        "verified": false
      }
    ],
    "original_acl_source_sha256": "a231d00e24a8e3aa49721ae8e3c288c065ed94c01055fcc55d33cee124e98fc2",
    "parsed": {
      "object_type": "function_wildcard",
      "operation": "revoke",
      "privilege_set": [
        {
          "columns": [],
          "name": "execute"
        }
      ],
      "privileges": [
        {
          "columns": [],
          "name": "all"
        }
      ],
      "revoke_behavior": "default",
      "revoke_grant_option_only": false,
      "target_roles": [
        "public",
        "dayu_platform_app",
        "dayu_platform_audit",
        "dayu_platform_system_executor"
      ],
      "targets": [
        "dayu_fill_control"
      ],
      "with_grant_option": false
    },
    "parsed_sha256": "643ea3d6d8c15b2420cba889564d9693be2259030cfe38e2499706dbeeaa27ac",
    "proof_sha256": "4724599e2ac89f5520e432ee432feea572b27e0787db33cd7432fede315563c1",
    "resolved_acl": false,
    "resolved_asset_order": true,
    "role_proofs": [
      {
        "authority": {
          "basis": "PUBLIC is the implicit PostgreSQL all-roles principal, not a creatable pg_roles entry",
          "creator_step": "builtin:PUBLIC",
          "kind": "builtin_public_principal",
          "precedes": "external:original-0010-real-I-and-M3-0009"
        },
        "role": "public",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS",
          "creation_sql_sha256": "158e64252a1853d5fb6bf1f036a313426e005589042cbed53641f340e2f9c7a9",
          "creator_step": "frontier:0001:dayu_platform_app",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_app",
        "verified": true
      },
      {
        "authority": {
          "creation_sql": "CREATE ROLE dayu_platform_audit NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS",
          "creation_sql_sha256": "179fff21edf8776bd94fec561af27f959d4fb2b6183d35b8dd2a900a4836566c",
          "creator_step": "frontier:0001:dayu_platform_audit",
          "kind": "original_0001_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "source": "dayu/investment/storage/migrations/versions/0001_platform_foundation.py",
          "source_sha256": "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"
        },
        "role": "dayu_platform_audit",
        "verified": true
      },
      {
        "authority": {
          "creator_step": "frontier:0010:E:dayu_platform_system_executor",
          "kind": "original_0010_role_creation",
          "precedes": "external:original-0010-real-I-and-M3-0009",
          "receipt_node": "E",
          "required_frontier": "strict original PBFEI/0010",
          "role_names_source": "dayu/investment/storage/migrations/_migration_authority_roles.py",
          "selector": {
            "end": 4427,
            "sha256": "f1b26fc7b0bec1bc9c8e3fe0856d18370747639c36d8344a8d4b31a985544155",
            "start": 4185
          },
          "source": "dayu/investment/storage/migrations/_f0_upgrade_ddl.py"
        },
        "role": "dayu_platform_system_executor",
        "verified": true
      }
    ],
    "selector": [
      22796,
      22937
    ],
    "source": "docs/plans/shadow-execution-owner-20261114/shadow-fill-config-binding.sql",
    "source_order_sha256": "13cd1bbfcd3ca10bba3837b672f715c85cb639a31fb65901b081fd4274710d7f",
    "sql_text": "\nREVOKE ALL ON ALL FUNCTIONS IN SCHEMA dayu_fill_control\n    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;",
    "variant": "direct_REVOKE_ON_FUNCTION_WILDCARD"
  },
  "static_function_candidates_at_or_before_action": [
    {
      "id": "a002:s0009",
      "object": "function:dayu_fill_control._admission_q016_projection_v1(dayu_platform.shadow_cash_accounts)",
      "before_action": true
    },
    {
      "id": "a002:s0010",
      "object": "function:dayu_fill_control._admission_recipe_roots_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],pg_catalog.uuid[],pg_catalog.uuid[])",
      "before_action": true
    },
    {
      "id": "a002:s0011",
      "object": "function:dayu_fill_control._admission_recipe_assert_actual_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],pg_catalog.uuid[],pg_catalog.uuid[],dayu_fill_control.admission_recipe_roots_v1)",
      "before_action": true
    },
    {
      "id": "a002:s0012",
      "object": "function:dayu_fill_control._admission_recipe_expand_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],pg_catalog.uuid[],pg_catalog.uuid[])",
      "before_action": true
    },
    {
      "id": "a122:s0020",
      "object": "function:dayu_fill_control._guard_config_history_v1()",
      "before_action": true
    },
    {
      "id": "a122:s0029",
      "object": "function:dayu_fill_control._assert_fill_config_tenant_v1(pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a122:s0030",
      "object": "function:dayu_fill_control._lock_fill_config_tenant_v1(pg_catalog.uuid,pg_catalog.bool)",
      "before_action": true
    },
    {
      "id": "a122:s0031",
      "object": "function:dayu_fill_control._verified_fill_config_hash_v1(dayu_fill_control.producer_config_v1)",
      "before_action": false
    },
    {
      "id": "a122:s0032",
      "object": "function:dayu_fill_control._publish_fill_config_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.int8,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a122:s0033",
      "object": "function:dayu_fill_control._activate_fill_config_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a122:s0034",
      "object": "function:dayu_fill_control._bind_fill_request_config_v1()",
      "before_action": false
    },
    {
      "id": "a122:s0035",
      "object": "function:dayu_fill_control._resolve_fill_request_config_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    },
    {
      "id": "a122:s0036",
      "object": "function:dayu_fill_control._guard_config_history_v1()",
      "before_action": true
    },
    {
      "id": "a122:s0037",
      "object": "function:dayu_fill_control._assert_fill_config_tenant_v1(pg_catalog.uuid)",
      "before_action": true
    },
    {
      "id": "a122:s0038",
      "object": "function:dayu_fill_control._lock_fill_config_tenant_v1(pg_catalog.uuid,pg_catalog.bool)",
      "before_action": true
    },
    {
      "id": "a122:s0039",
      "object": "function:dayu_fill_control._verified_fill_config_hash_v1(dayu_fill_control.producer_config_v1)",
      "before_action": false
    },
    {
      "id": "a122:s0040",
      "object": "function:dayu_fill_control._publish_fill_config_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.int8,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.bpchar)",
      "before_action": false
    },
    {
      "id": "a122:s0041",
      "object": "function:dayu_fill_control._activate_fill_config_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)",
      "before_action": false
    },
    {
      "id": "a122:s0042",
      "object": "function:dayu_fill_control._bind_fill_request_config_v1()",
      "before_action": false
    },
    {
      "id": "a122:s0043",
      "object": "function:dayu_fill_control._resolve_fill_request_config_v1(pg_catalog.uuid,pg_catalog.uuid)",
      "before_action": false
    }
  ]
}
```

## 与 taskA 裁定包对照

组计数与裁定一致。taskA 记录的正文图历史 SHA 与当前字节不同，历史字节及原因未核实；本次仅复算 v5/v6 blocked 相等并核当前 source selector，不把历史运行移植为当前证明。未发现本组计数或裁定方向新增冲突。v6 首错 a068:s0031 与 CREATE SCHEMA 五步不在本组闭包，仍保留阻断。
