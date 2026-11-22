# O20 F exact-contract M1/M2 计划修订 R2

本轮仅文书fix，原计划/inputs与review保持原bytes。唯一fix GO SHA424befb4ffd172fd8e468166241e1443f196a19d9a9a23d1497d1f22db324e8c；accepted review SHA7eee3aaaa57303c80b83e6efce4d815502ea7886cb91efa8ccd06c1019b73b0d。原R1 fail/open0/2/0保持历史，本轮不自行裁决closed或HML0。

- M1：_read_candidate_v1改为不同OpaqueObservedCandidateV1；完整稳定bytes只COMPLETE_BYTES_OBSERVED/historical_completion UNKNOWN，read_facts记录两次独立open真实九字段/长度/hash。仅当前put全barriers/close/readback返回才有两个候选DURABLE disposition；只读缺/半/不稳给有界错误，INCOMPLETE11明确部分包。补link、unlink、第二parent fsync发送/失败、close、readback及ACK未知矩阵，禁止只读sync/repair/reput、completionseal和PG/provider权限。
- M2：ItemRefV1固定恰{role,index}；五个single role/index0、三wrapper固定1..3；host_install_items/history_items是非空有序连续index数组。各ref唯一命中，声明items被恰覆盖一次；旧singular、裸index、错role、悬空/越界/重复/漏件/多件/错序/非canonical拒绝。全覆盖只指declared items，真实required Host/closure仍G2缺证。
- typed表、wire观察/错误、origin schema、S0a/b输出及计划验证一并修订；原30B/88B/caps不变，错误payload宽度仍8B。G1/G2/G3、原F/12fields/271796/91B/domain、B1 RRRO/五参十二列、Service→Host、4cff M1/M2及原peerSTOP/R8/C3顺序保留。

文书检查仅Python文本断言/无损JSON/SHA与独立FD回读，不执行pytest/SQL/代码/存储/VM/服务/Clock/Dayu/peer/资格。6件本轮实际读取控制/文书记录在actual-inputs-r2.json；原23源pins仅携带上轮记录，不冒称本轮fresh采样。所有stat纳秒由Python int直接JSON保存，无JS Number/float转换。

新plan-r2.md实际SHA：8e6479251c6fb3d94f9a4c760203d612e85359dd81054c6af2b515ee1e92f149。文书层替换检查确认旧readonly→DURABLE签名与旧singular schema定义不残留；算法矩阵均是未来拟验，实际运行0。实施方M1/M2状态为已修订/待独立复审；交付后停，不自授实施。

## 本新文书正文前已返回创建事实

```json
{
  "new_O_EXCL_NOFOLLOW_continuous_FD": true,
  "before": {
    "dev": 16777232,
    "ino": 106135836,
    "uid": 501,
    "gid": 20,
    "mode": 33152,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795344854965055863,
    "ctime_ns": 1795344854965078280,
    "flags": 0
  },
  "after_before_body": {
    "dev": 16777232,
    "ino": 106135836,
    "uid": 501,
    "gid": 20,
    "mode": 33152,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795344854965055863,
    "ctime_ns": 1795344854965100863,
    "flags": 64
  },
  "native_flags_calls": 1,
  "prepare_returned_success": true,
  "pid": 36902,
  "time_ns": 1795344854965116000,
  "no_future_self_hash_or_barrier_claim": true
}
```
