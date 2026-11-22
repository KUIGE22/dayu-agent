# S0b 当前测试 helper 接线只读 triage R1

**结论：当前README产品测试命令仍加载旧有wait异常缺陷的2e63 helper；M01已修的新e9正文尚未通过该caller命令绑定。** 可用一个独立新目录中的实体 `s0b_validation_controller.py` 逐byte复制e9，并修改README的PYTHONPATH完成import接线，不需修改store/test或旧原件、wrapper/reexport/sys.modules别名。完整命令复现还须在README明确fixture所需COVERAGE_FILE，不能只换PYTHONPATH便称干净环境可重复。

## 已确认的实际接线

Wb = `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122`。

- `tests/services/test_o20_f_record_store.py:19` 以普通 `import s0b_validation_controller as h` 加载helper；owned_root:99用h.WORK建ACL证据目录，:100直接调用h.execute和h.ToolCommand，:107用h.seal_bytes保存fixture-before-use。没有导入lifecycle_controller_r2，也没有自动选择已审新代。
- `tests/README.md:579` 的PYTHONPATH明确为 `dayu/services:workspace/tmp/o20-f-s0b-20261122`。本triage使用标准库 `importlib.machinery.PathFinder.find_spec`，按Wb下这两个绝对目录静态解析，**未调用loader.exec_module、未执行模块正文**。origin为 `Wb/workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py`，SHA `2e63d55368260307e4aa3d0fcacb1283acd341e42b93be80a75d9ef710169740`。
- 该旧helper:372–397在Popen后wait异常只加入failures，随后无条件fchmod/fsync/close/fact；没有同一Popen bounded harvest/UNKNOWN不seal的已修路径。当前README无字节变化就仍把fixture ACL调用送到它。
- 已审新正文位于 `Wb/workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122/source-final/lifecycle_controller_r2.py`，SHA `e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc`。M01 CLOSED证明这个body及其本代实际6child/8测试修复成立；r3/r4的收尾/严格枚举各自结论也成立。它们没有将旧文件原地替换，不能推出该旧模块名的caller已自动换线。

上述test、README、旧helper、新e9源分别双独立NOFOLLOW FD全读，长度/SHA及完整stat9/flags一致；未执行测试、模块import或ACL命令。test SHA仍 `d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19`，README当前SHA `fa41cebcda321d816d313610e863136479bd74809579b4eb3573fd711f538ba4`（实际0644/flags64，未改权限）；旧/新helper均0444/64。

## 命令的另一项直接前置遗漏

fixture:105无条件 `os.environ['COVERAGE_FILE']`；README579是裸 `python -B -m pytest`，没有显式设置该环境值。若新fresh进程未继承COVERAGE_FILE，fixture通过ACL检查后会在此KeyError。此为静态可达条件，不声称本机当前环境已缺该键，也没有创建fixture验证。旧正式controller.run:471确实显式设置COVERAGE_FILE，故原47成功不证明README裸命令在干净环境可复现。

后续窄修可只在README显式提供本次新且独占证据目录下的COVERAGE_FILE值/所需前置约定，解释它在裸pytest模式只是fixture记录的配置标签，不能冒称已经生成coverage数据库/新覆盖率通过。无需为此改fixture、加入产品兼容wrapper或重跑完整47。若要真正测新coverage另需新GO，本triage不授权。

## 最窄接线选择（提案，未实施）

建议由Root后续GO裁定单一新helper目录，例如 `Wb/workspace/tmp/o20-f-s0b-qualified-test-helper-r1-20261122`（本次只读时absent，未创建、非未来absence保证），在其内首次物化真实basename `s0b_validation_controller.py`。内容必须与qualified e9全byte相等，源SHA仍e9，不加alias/wrapper/import转发、不修改__file__、__spec__、sys.modules或package公开面；new OEXCL/NOFOLLOW持FD空64-beforeANYbody/0444/fsyncfile-parent/双读。旧2e63/lifecycle各代/冻结文书原样保留。

README只将S0b该命令的helper PYTHONPATH项换到此新目录，并完整声明COVERAGE_FILE和必要新run输出约定；store/test字节保持。这是局部接线及命令前置修复，不是产品算法变更。

e9顶层只定义标准库import、类型/常量/函数/类及__main__守卫，`WORK=Path(__file__).parent`、W为当前Wb固定绝对路径，故同byte实体模块改为该真实文件名可正常承接h.ToolCommand/execute/seal_bytes。没有依赖把文件逻辑伪装为原lifecycle路径。重要语义：**h.WORK自然变为新canonical父目录**，fixture证据将落在其下h.WORK/新fixturebasename；必须由后续GO明确这是新证据namespace及有限新写集合，不能继续写旧冻结source-final或假称证据仍在旧WORK。不得为维持旧路径热改e9常量；若Root不同意这个自然输出位置，需先裁定新的最窄合同而不是临时patch模块属性。

新实体模块仅作为被import的证据helper，不运行其__main__/run，不由此触发原47/coverage。r4 runner仍是另一个已审验证入口，复制e9不会自动把r4 runner API或模型资格注入helper。

## 必要最小验收（后续另授权，不在本轮执行）

1. 源/静态绑定：双FD核新canonical实体全byte/SHA等于e9，store/test及旧helper完整pin不变；README只有本条命令的目录/环境前置说明差异。用同README解析路径的PathFinder.find_spec确认唯一origin为新canonical文件；AST确认test19/100调用未变、helper无wrapper/转发，top-level不执行run。
2. 一个fresh Python3.11的普通import provenance probe即可，不import产品测试模块、不运行pytest/fixture/ACL/coverage。采用README相同PYTHONPATH及真实解释器，-B禁pyc，正常 `import s0b_validation_controller as h`；只读记录实际sys.path、h.__file__/__spec__.origin、模块文件完整SHA、h.execute.__module__/__code__.co_filename、h.WORK与h.W、HARVEST_SECONDS=1.0。所有值必须自然来自真实文件加载，不写__file__或sys.modules别名，不invoke h.execute/run/seal。probe实际argv/PID/wait/双流先raw持久后parse，保存完整typed探针源和精确命令供独审。
3. 判定新canonical目录下的import不会生成任何运行输出（禁pyc，模块正文仅声明），future fixture证据落点与README环境约定被明确owner接受；probe不创建workspace fixture或声称成功ACL/来源/FS算法重新验证。必要窄strict/Ruff只对新增helper与实际probe源按新GO处理，不以本triage暗授测试。

这样可验证caller绑定，无需重跑原47/old8/444/3491。若Root要求真实ACL命令或受控execute反例，属于需另签的实际工具执行范围，不混入本次只读确认。

## 接受记录与停止

Q的 `controller-O20-F-S0b-component-source-accepted.json` SHA `5213282f553115380bbcc2ee2ca98ad6e3b45984deaf828a2ef9c77928f44d95` 已如实记录历史47/8/13/21各cohort及仍需aggregate。其原件不热改；本triage补出当前实际caller-binding缺口，不能拿历史sourceacceptance代替接线证明。Root已withhold commit；本triage未运行任何git命令、未写已stage/index或源码，没有声称whole component runtime接受。

仅新增本事实/方案报告，原M01/M02/M03各已审body结论不伪回写；后续接线fix/独审/commit/aggregate由Root另门安排。G1/G2/G3和原peer STOP未解除，无服务/Host/VM/Clock/peer/PG/network/资金行为。完成封盘即停。

## 本报告新件创建观察

```json
{
  "created_utc": "2026-11-22T15:27:21.243728+00:00",
  "initial_flags": 0,
  "native_calls": 1,
  "before_ANYbody_size": 0,
  "before_ANYbody_flags": 64,
  "dev": 16777232,
  "ino": 106414881,
  "mtime_ns": 1795361241243304789,
  "ctime_ns": 1795361241243710377,
  "prior_durable_intent": false,
  "retrospective_creation_fact": true
}
```
