# 剩余读取计划 R1 修正

原计划 SHA-256 7e95814bcf333fa34a2ccad812cf15542320d29b4e3d65e26c2cb138ce3d5698 保留。R1 只开放可独立验证的 S1a。

- M1 两种方法（generic deterministic CBOR 与原设计明列顺序逐键编码）均得 snapshot 10434 bytes，实际 SHA bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd，原预期 bcf3065e386939c9608e44c2ae6f91f90c6fde6ffd8f1b6b7f57cca6709bb488。三结果长度64731/65075/65419一致但实际 SHA 389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b、a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d、cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8，均不同原固定值。基线及其祖先未见原三个文件。S1b 寻源/权威修订独立，原预期未替换。
- M2 原1272 framing 下同一 sorted PK 集合的删除后 payload 全 null，交换载荷只改 pre，替换实际 PK 才改 pre/post，分别验。
- M3 当前仅必要 shape，不新增 crypto/provider/依赖或假验签。真实 Ed25519 信任从属后续真 owner。
- prior absence 的 mandatory uint0 只允许 replacement/maintenance 的 null 前像至真实 tombstone，拒绝 ONLINE。固定15项保留，另测缺席边界。完整六项及前驱仍跟踪。
