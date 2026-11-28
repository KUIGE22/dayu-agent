# G2 独立签署截点与原历史核验候选

G2 校验器接收由独立保全方签署的截点、原封存段与 P15、活段原回执和同一来源清单。批准的 G3 部署摘要、Host 作用域、G1 来源清单摘要及保全方公钥由调用方从受信配置和已经核验的来源交付取得。

签名正文使用以下固定字节顺序。各摘要为原 32 字节，四个整数为 8 字节大端。签名为 64 字节 Ed25519 独立签名。

```text
ASCII("DAYU_O20_G2_HISTORY_CUTOFF_V1") || 0x00
|| deployment_sha256 || scope_sha256 || origin_sha256
|| archive_root_sha256 || head_receipt_sha256
|| writer_epoch || active_segment_id || active_first_ordinal || last_committed_utc_us
```

核验从原回执链种子开始。先把签署截点比对至原来源清单的作用域、封存根和活段末头，再用原 Host 验证器逐段核验连续封存材料及实际活段，从链上定位三条定义以及 NO_IO 和 SEND，核对原摘要与位置。通过时返回原 Host 验证器的回执头和时钟证据。

签署交付的 Q32 候选入口在读取恢复库和 F 之前强制执行该核验。G1 与 G2 必须绑定同一批准部署和来源清单。F 观察结果的 `historical_completion` 保持 `UNKNOWN`。正式联装待接入独立保全方的公钥、原部署记录与实际历史材料，并给候选入口配置正式受限事务。
