# Q60 扩展交付包回执（取证已生成，部署方未签字）

## 状态

取证完成，交付确认**未签字**。`installable=false`、`live_acl_verified=false` 保持不变。

本回执解决的是"S4 说扩展全待部署方交付、S5 因此预检拒绝"这件事里的可自动化部分：把两个扩展的真实身份、版本、schema、owner、完整成员、raw 与有效 ACL、包内文件摘要全部取出来，封存成可复核的交付包。它**不**替代部署方对目标库的确认。

## 交付包

| 项 | 值 |
| --- | --- |
| 包文件 | `extension-delivery-package.json` |
| 包 SHA-256 | `3932919b034ebb238bc1194dbc70fdf815d6e90b6bb8bd508b4ac4e0b7066af6` |
| 生成器 | `workspace/tmp/q60_ext_pkg/build_package.py` |
| 取证原始输出 | `workspace/tmp/q60_ext_pkg/evidence.txt`（908 行） |
| 包内文件摘要 | `workspace/tmp/q60_ext_pkg/package-files.txt`（14 个文件） |

## 取证方式

镜像 `postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`（16.14-bookworm），`--network none`、无宿主挂载、独立容器名、取证后删除。容器内执行：

```sql
CREATE SCHEMA dayu_ineligible_identity;
CREATE EXTENSION btree_gist;
CREATE EXTENSION "uuid-ossp" SCHEMA dayu_ineligible_identity;
```

容器内建扩展只用于取得真实目录事实；Q60 安装流程本身仍不执行 `CREATE/UPDATE EXTENSION`。

## 取到的扩展事实

| 扩展 | 版本 | 默认版本 | schema | owner | relocatable |
| --- | --- | --- | --- | --- | --- |
| btree_gist | 1.7 | 1.7 | public | postgres | 是 |
| uuid-ossp | 1.1 | 1.1 | dayu_ineligible_identity | postgres | 是 |

成员与权限规模：`pg_depend` 成员 268 条（含 GiST 类型、函数、算子类/族、support 函数），函数 198 个（含签名、owner、raw ACL、`prosrc` 摘要），`aclexplode` 授权行 396 条（含 grantor、grantee、privilege、grantable），opclass 26 个。逐条内容在交付包 JSON 内。

绑定到 Q60 义务：
- `btree_gist` → `a015:p0002`（扩展交付项）
- `uuid-ossp` → `a100:s0003`（控制类中的扩展交付项，见 S4 口径说明）

## 部署方仍需补的两件事

1. **目标库确认**：在真实目标库（非空库）上复核版本、schema 存在性、owner、角色成员与 `ALTER DEFAULT PRIVILEGES` 影响；空库取证不能替代。
2. **签字**：在 `delivery_confirmation` 填 `deployment_party`、`signed_at`、`receipt_sha256`。签字前本包不得作为安装签发。

`a132:s0004` 允许的精确成员 ACL 转移须一并列入交付契约，其它转移未授权。

## 复算

```bash
python3 -I workspace/tmp/q60_ext_pkg/build_package.py
```

## 限制

- 空库取证，不代表目标库的既存角色成员与默认权限。
- 有效 ACL 由 raw ACL 加默认权限推导，目标库的 `ALTER DEFAULT PRIVILEGES` 未纳入。
- `uuid-ossp` 装入 `dayu_ineligible_identity` 是按合同执行，目标库须复核该 schema 的 owner 与存在性。
