# F0 显式扩展：源码封存变更账

## 授权与原则

依据 owner 2026-11-25 的“原集合 ∪ 显式声明扩展”裁定修改 F0 读取器。
不修改原八 revision、0010 revision、SQL writer/lease/ARC 原版实现或原库 ACL；不伪造、回写或更新既有 I。
与先前锁模块重新定钉是两个不同工作单元；锁项原因与保护代价单独记录于 `f0-migration-lock-rebaseline-20261125.md`。

以下每个旧冻结文件单独列出原因和旧新身份；不是为了跳过失败而统一接受当前目录。
新增模块同样加入真实 source bundle，加载函数也由原 namespace 校验器验证。

## 旧文件：逐项理由与身份

### `_f0_baseline_relations.py`

- 原：17245字节，`c2339e8cfa765ce35c918916f32325abdc07f7146a8bed5ff383a9e31d5a528e`。
- 新：17463字节，`90f51db812519ac6584a1da6c07103aec3007d5b45916d38b354174a37eac40e`。
- 原因：完整读取原 `_RELATIONS`，仅在已核显式范围内分离精确扩展 OID/例程；所有原对象继续走原解码、集合、DDL和ACL检查。
  默认返回同一结果集，不增加SQL或忽略对象；原 `all(type(oid) is int...)` 等价展开成逐个类型条件，便于严格类型检查，范围条件不变。

### `_f0_installed_receipt.py`

- 原：19180字节，`3bb62b3501be2ec3efd034eead610a351cbc1780be242909ff30d091c7e0a367`。
- 新：19580字节，`559056cfe98a5ae7597b3f9ae56680670dcfcceffffba2225812371a7d50c399`。
- 原因：I态同样读取完整查询，再分离已核扩展；不改原I目录字段、原对象OID/定义/ACL或历史比较。
  SQL原生名称/布尔/OID增加显式类型确认，不用Any/cast绕过新边界的类型检查；真实原生PG值与原拒绝码不变。

### `_migration_authority_roles.py`

- 原：12928字节，`a9db919e9befb259c5be0bc505d442b3c938d1344b983b1af1b263e8fef27984`。
- 新：13219字节，`c01325d77b17761a708aad2fea3a386122d412eecd0252beb34c47c2fb2ab0ca`。
- 原因：在原共享依赖严格解码之后，只分离已声明、已核owner/ACL/DDL的完整 `(database,class,object,subid)` 身份。
  其它库、未知对象、原对象及未知成员依赖都保留给原闭集；角色属性、membership和marker检查不变。默认分类恒false，不加SQL。

### `_f0_migration_attempt.py`

- 原：26637字节，`594e131bef6a73e585bb396152dabec56b928ec34b9986c1da8dfaa842763d9d`。
- 新：27019字节，`d78394bb04b924305070076149a8ee86e0520edeb544024bf253e85d667b1bf9`。
- 原因：增加唯一精确的“显式扩展前”已核源码代际，继续只读验证其真实持久attempt/I；不让重新定钉把已存在的真实历史变成不可读。
  不是任意四摘要通配，也不合成旧attempt或I。保留的四摘要见下一节。

## 新文件：首次封存

| 文件 | 字节数 | SHA-256 | 职责 |
| --- | --- | --- | --- |
| `_f0_extension_manifest.py` | 7514 | `7c6f22996e9eaa1e91e38c2d2ce40dc8e49ce413e259ccb0aefd19684554a566` | 独立owner摘要、规范编码、闭合对象与完整签名 |
| `_f0_extension_catalog.py` | 17044 | `de672c673baf1481e150a3ee477d9f44f99926fb538bacd73c88c9e41252f1dc` | 真实PG owner/ACL/proconfig/prosrc/完整DDL与依赖规范采集 |
| `_f0_extension_scope.py` | 12429 | `cc3cef989b692faffb0f33e2d21b5fc969a491c30a75dcbb922708788722cdf4` | 同根、显式、独立钉绑定；默认关闭；只分离已核精确身份 |

scope首先重新编码模型核对独立owner钉，禁止只保留旧SHA却替换对象内容。
进入和退出都核验完整实库与物理身份，新namespace完整目录闭合；同名重建导致OID改变也拒绝。
它不是新对象安装器，不提交、回滚或重新签发旧I；调用方必须在单一根事务失败时整体回滚。

## 源包代际

显式扩展前，在真实 source 校验通过后取得：

```text
ENV      1b35ea24388902ecf100cc3542a44d131fa80269ff635154731990c544f13e77
CALLBACK 7164e06de8ac02aa828dcee5691fcd2b5c26c914b09972d648069d6df1dfbef5
ORACLE   6e94b88df5979249e902e5819b69df8e343c2b7ce56bde03b03b1e5424998910
BODY     c8b408ff95ca0b631cf90ae63c0eac083b9ca1800378b3c953f5d01011406933
```

当前真实校验输出：

```text
ENV      1b35ea24388902ecf100cc3542a44d131fa80269ff635154731990c544f13e77
CALLBACK 830b1ad0e775cfb9e54acfb9db78fdabc87b31d55879d5850a7826069e6b2d26
ORACLE   3c350b2cc9c13cf07e23b38d323a312d90538eb7718fd84fdd87b9ccea0013fc
BODY     c8b408ff95ca0b631cf90ae63c0eac083b9ca1800378b3c953f5d01011406933
```

ENV和BODY不变；不把新读取器字节冒称为旧ORACLE。旧代际只作为原历史认证来源精确保留。
source registry本身在锁钉更新后/本片前为14687字节／`3ae8e3b86595b26b8031235c8928cf62464cf81fa5c7f328d6520e67fe4c6451`，
本片后15076字节／`7cc4597ccc0cd89b1fee5bb5d623b2f55465e0618b380b742fcf18f8a4cbf396`；
改动仅是逐项新钉和新增contextmanager的真实加载校验登记。

## 已完成验证与未完成边界

```text
原B回执/角色/F0 Alembic/单字节反篡改：32 passed in 40.00s
真实B/I显式并集、未知/原对象/伪模型/跨连接/退出漂移/同名重建：16 passed in 7.87s
scope覆盖率：124 statements, 8 missed, 94%
定向pyright：0 errors, 0 warnings, 0 informations
```

B正向逐字节比较原完整回执；I正向通过真正P/B/F/E/I与原当前端点校验，完整原history保持一致。
撤下显式范围后，原B/I依旧拒绝新增目录，未知对象从未被名称白名单吞掉。
新namespace的额外表/函数/type/default ACL和退出时漂移均拒绝。

未改变现有F0测试断言。被owner中止的旧452项批次不算通过；新的有界回归有连接/用例超时，并明确排除三个旧长同库业务用例，结果另列，不冒充全部原F0验收。
还没有Q60生产发行清单、正式完整资产安装及43项正式端到端验收；本单元通过不能替代这些目标。
