# O20 canonical F plan M01/M02 窄修 R2记录

本记录是原planner修订交付，不是独立closed或HML归零裁决。GO d547611f83cfb844765a3a4ed55b500eb54b978397b8dba7ab2ebca955ead8a3；原独审c9387bbdee166827fd6fa6c6d4909c292a3e549888c3cea33d264d41d3f30fdf的open0/2/0保留历史。

plan-r2.md SHA 14059285a5296d93651d0ba9c1da4b75efd75016d685a3a0c373c0683b85a52c / 37176 B

actual-inputs-r2.json SHA 32b635f57f99bd5b471da52b6d876fff7d3ddf1ef7e58593ff956551def7a21c / 8056 B

## M-O20-F-PLAN-01

§6.5补issued≤NO_IO≤SEND<expiry/原scalar界，原codec/schema/request/result先报，随后RELATION/no_io下界、RELATION/send错序、RELATION/send expiry，leaf/投影在后。§8以原codec真正重封四完整向量（199/201、200/201、200/300、201/200，issued200/expiry300），所有request/result/Body/leaf/hash链闭合且其它关系合法，再真实decoder归因；不是坏旧hash早拒。本轮未执行生成/parser/tests。

## M-O20-F-PLAN-02

§2前置既定controller/test到A，首tool前已保存冻结。§3 A guard仅原codec，B另准物化后加真实candidate。§9明确baseline7/A8/B10源集合、before/after、strict实际counts、pytest分别1/2/3个文件以及新增coverage2/3/5源，各line和branch≥80/excluded0；B入口核acceptedA8真基线，不造新baseline8运行。任何actual count/来源/strict非零拒绝，既有baseline错STOP回Root，不以无新增错误通关。

六rename/五旧文件/body/无wrapper、原八块271796/91B12字段、原域及candidate信任边界不变。G1/G2/G3/独立持久原F/历史expected_host/四写Q32同批仍待原门，peerSTOP不变。只9本轮双FD原件，172仅上游引用，不重采谎报；旧R1/report/pins不动。没有实现/import/parser/tests/Host/DB/VM/peer/network/worktree/index/commit。

准备文书时两次编排输入分别在Python字符编码解析、JavaScript脚本文法解析阶段失败，都发生在任何R2文件物化前（其间只读核三目标absent）；不是产品/测试失败或final后热改。最终使用ASCII Python源和JSON Unicode escape传递文书正文，第一次实际创建以下三件。

新件持O_EXCL|NOFOLLOW空FD，native64在ANYbody之前，再0444/fsyncfile-parent/双独立NOFOLLOW fullstat9/flags/bytes/SHA。下列为先两件实际prebody观测，本fix自身同法，其自身SHA由外部返回不自引。封盘停写交独立rereview。

```json
{
  "actual-inputs-r2.json": {
    "initial_size": 0,
    "initial_flags": 0,
    "before_ANYbody_size": 0,
    "before_ANYbody_flags": 64,
    "native_call_before_body": true
  },
  "plan-r2.md": {
    "initial_size": 0,
    "initial_flags": 0,
    "before_ANYbody_size": 0,
    "before_ANYbody_flags": 64,
    "native_call_before_body": true
  }
}
```
