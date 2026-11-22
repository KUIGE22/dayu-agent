# M-O20-PREQ-01 文书fix R2

作者状态：有限文书修复已完成，待独立plan rereview；不是自接受或实施GO。原独审open H/M/L=0/1/0的历史结果保持，本作者不自行改成0/0/0。没有新增已知未解决owner；未来expanded40/最终41和pure合法构造、coverage、实际373全部caller等价仍未取得，由Root/后续独立审查负责。

## 原finding到新证据逐项对应

1. 原四body只有外层literal位置、qualified_binding null：R2 map的body_contracts按EH100/EH1642/ES61/ES469精确原SHA和outer token SHA绑定，给301个inner MAP/KEEP标识符发生点的完整inner/physical UTF8坐标、AST kind/field/context及owner。14原映射+1既定global+286 KEEP，原373/38/65/511完全不变。
2. 同尾名_writer反例：ES469 first._writer明确admin函数N338→writer；N182 history snapshot._writer独有writer_record/原writer property KEEP。EH1642 held._inspector沿contextmanager Iterator及字段注解绑定N175；inspector._input/_notify/_proc明确另一owner KEEP。
3. imports/constructor/keywords/reflection/ASDICT缺口：完整有限表覆盖全部导入/alias、所有调用及关键字；getattr2/ASDICT1/setattr0/slots0/replace0；origin12public字段及JSON表达式不变。ES61构造**o原字典与public字段不变，未运行或验证其真实ticket。
4. 双向AST与非目标字面量：每body全AST规范摘要、准确坐标forward/reverse、所有KEEP Name/Attribute/import/keyword/43 Constant与SQL/domain/error/JSON不变，内存静态推导通过；不构成未来源码或compiler/业务通过，未来实际落盘必须再核。
5. 既定global额外发生点：EH100 host._HISTORY_POISONED→history_poisoned归原26typefix的mutable global，不新增mapping；Root已明确原scope覆盖。无未归属owner留给实现者。
6. 时序/权限：expanded40/新增诊断STOP/final41/逐V-VT-P line AND branch80 excluded0和原首错/UNKNOWN门原样；A457FAILED、B单独GO、peer/Host/Clock STOP保持。不触OP封盘、38源、原R1/review或任何Git/index。

## 实际准备观察与边界

本轮实际仅只读stdlib JSON/AST/token文本与native元数据，两个同时独立NOFOLLOW FD全读核现38与R1原pins完全相等。未compile/import目标或运行任何脚本、测试、SQL、Host/peer/Clock/VM/network。没有实施目标rename，也没有创建工具/工作代/执行根。

文书准备有一次V8内存串拼装语法笔误（未调用shell、零写），自行纠正；另一次只读断言发现ES469外层非raw转义造成原“physical end column=inner end column”假设不精确，未产生新文书或源码写。最终对4既有literal有限固定词法边界计算，封其原token SHA/escape span；没有新增通用lexer工具或扩大合同。14+1目标物理位置本身不含escape，43非目标literal/原转义字节保持。原R1和审查事实没有修补或回填。

四新件均使用持续held实际parent及新O_EXCL/NOFOLLOW空regular FD，初0时一次libSystem fchflags(int,uint32_t)返回0后核flags64/size0才首正文；初64则0次；危险位不清，失败保首错并逐关自有FD。正文写尽、0444/file+实际parent fsync、close、两个同时独立NOFOLLOW完整bytes/full9/flags/SHA读回。首次bootstrap只有真实回顾记录，不伪报prior durable intent。无self/future hash环：map先闭合，inputs引用map，plan引用前两者，本fix最后引用前三者。

## 已闭合新件

symbol-map-r2.json：aba5264e1fc6382dd806506ff8d1432e3c891f1a88f558e20e639ff56944e8f6；418773B。
inputs-r2.json：d0f973b29907a32245f9604af11d893b68eaeb91c0684b04bd8687adf55e7cb3；28752B。
plan-r2.md：5a0be34cc66e360f756960150f6e87323fea5ff999319afc0b31f9f9b2908a98；20847B。
完整path/full9/flags/bytes均在inputs与下列既闭引用中；本fix自身SHA仅由owner外报，不自引。

已闭引用：
{
  "GO": {
    "byte_count": 5156,
    "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/controller-O20-strict-prerequisite-embedded-script-plan-fix-r2-go.json",
    "sha256": "f92f31a0d3be04348730ac9c32d842321baef868c66a891f475dccca88ed55a5",
    "stat": {
      "ctime_ns": 1795374237088474539,
      "dev": 16777232,
      "flags": 64,
      "gid": 20,
      "ino": 106463173,
      "mode": 33060,
      "mtime_ns": 1795374237088461789,
      "nlink": 1,
      "size": 5156,
      "uid": 501
    }
  },
  "inputs": {
    "byte_count": 28752,
    "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-host-codec-strict-prerequisite-plan-r1/inputs-r2.json",
    "sha256": "d0f973b29907a32245f9604af11d893b68eaeb91c0684b04bd8687adf55e7cb3",
    "stat": {
      "ctime_ns": 1795374862696476218,
      "dev": 16777232,
      "flags": 64,
      "gid": 20,
      "ino": 106464014,
      "mode": 33060,
      "mtime_ns": 1795374862696467594,
      "nlink": 1,
      "size": 28752,
      "uid": 501
    }
  },
  "map": {
    "byte_count": 418773,
    "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-host-codec-strict-prerequisite-plan-r1/symbol-map-r2.json",
    "sha256": "aba5264e1fc6382dd806506ff8d1432e3c891f1a88f558e20e639ff56944e8f6",
    "stat": {
      "ctime_ns": 1795374862695690341,
      "dev": 16777232,
      "flags": 64,
      "gid": 20,
      "ino": 106464013,
      "mode": 33060,
      "mtime_ns": 1795374862695671633,
      "nlink": 1,
      "size": 418773,
      "uid": 501
    }
  },
  "original_review": {
    "byte_count": 11906,
    "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-host-codec-strict-prerequisite-plan-review-r1.md",
    "sha256": "b65791e8a2b874705be65e32ba0c6051d471f26a75270df79ed1e2bd80c90bc5",
    "stat": {
      "ctime_ns": 1795374182297016578,
      "dev": 16777232,
      "flags": 64,
      "gid": 20,
      "ino": 106463091,
      "mode": 33060,
      "mtime_ns": 1795374182297004162,
      "nlink": 1,
      "size": 11906,
      "uid": 501
    }
  },
  "plan": {
    "byte_count": 20847,
    "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-host-codec-strict-prerequisite-plan-r1/plan-r2.md",
    "sha256": "5a0be34cc66e360f756960150f6e87323fea5ff999319afc0b31f9f9b2908a98",
    "stat": {
      "ctime_ns": 1795374862696710094,
      "dev": 16777232,
      "flags": 64,
      "gid": 20,
      "ino": 106464015,
      "mode": 33060,
      "mtime_ns": 1795374862696702302,
      "nlink": 1,
      "size": 20847,
      "uid": 501
    }
  }
}

完成后停写交独立复审；Root未发实施GO，本作者不accept/commit/进下一gate。

本fix自身首正文前已观察出生事实：
{
  "before_ANYbody": {
    "ctime_ns": 1795374862696894678,
    "dev": 16777232,
    "flags": 64,
    "gid": 20,
    "ino": 106464016,
    "mode": 33152,
    "mtime_ns": 1795374862696860386,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "initial": {
    "ctime_ns": 1795374862696876845,
    "dev": 16777232,
    "flags": 0,
    "gid": 20,
    "ino": 106464016,
    "mode": 33152,
    "mtime_ns": 1795374862696860386,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_calls": 1,
  "native_errno_if_failure": null,
  "native_return": 0,
  "prior_durable_intent": false,
  "retrospective_only": true
}
