# A1.2 进程生命周期原生证据

本附件补足实施补充 `aa1a62f1affa8785a0650c9e666fb9c56d1b3ce20db23aa64814c96531b235ed` 的 fork 核验输入。只关联 A1.2。A1.1 仍可用原计划和实施补充独立评审。

同一合成探针在 Darwin arm64 与 Linux aarch64 都 SIGKILL 锁 owner，并保持 fork child 存活。继承 OFD 未关闭时，独立 contender 无法获取 flock。child handler 只关闭副本后，contender 在 child 退出之前获得同一个永久 inode 上的 flock。两次均清理临时资源。这是原生内核语义资格。 [探针 SHA-256 629ff802fcfb75ae75d7fffe155423f23773143efb5baf50d3ca3becbc1fad96](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/probe-fence-fork.py>) [Darwin SHA-256 365eb25a793f716af5637d13b5629846f58cd27bbfcb9fde8a9e8c9c0c000508](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/fence-fork-darwin.json>) [Linux SHA-256 9974f686bf413d5018268461554bab151bc2b735344caf7d95bb10d0c450fbd5](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/fence-fork-linux.json>)

进程寿命中至多注册一次 Python at-fork 回调。登记表仅含当前实际由 fence 持有的目录和锁描述符，正常关闭立即删除，无历史条目或每次 acquisition callback。open 与登记完成前保持同一互斥区；若登记失败，仍在区内关闭实际新 FD。before fork 进入该互斥区，确保 child 看到完整 FD 所有权。after-in-child 清空继承登记并 close 实际继承副本，当时至后续 stale-handle 路径均不得 `LOCK_UN`。父进程保持自己持有的描述符。测试实际覆盖 child 试图释放、owner 被 SIGKILL 后 child 仍存活、复用 FD 编号、异常开关失败清理，以及持续数次 acquisition 后登记回到零。原生非 exec fork 绕过 Python hooks 不属于可用 broker 拓扑。
