# Q60 任务40签发证据

installable=false；live_acl_verified=false。未启动完整安装，未更改S1–S5、固定SQL或分派。

四类13+45+5+16=79项；其中控制a100:s0003归外部uuid-ossp交付。93口径为118减23依赖外部项、1个btree_gist交付项和1个控制类uuid-ossp交付项；即四类本侧78项加12冲突选版和3个扩展关联义务。其余12冲突选版和3个扩展关联义务也逐项列明仍拒绝及S4缺证，合计本侧93；不涉及用户侧扩展交付签发。

两个独立实现从pin规格生成13份SQL并逐字节相等；JSON内封存完整SQL、39动作摘要、对象候选与等价性边界。双生成不是原前沿验收。

独占PG16.14按digest、--network none运行；44条本侧控制、3条原DCL空目录拒绝与2条原通配DCL合成全集定向探针及通配/成员探针，逐条记录SQLSTATE、目录前后/恢复像与差分。外部uuid-ossp语句未执行。失败SQL没有成功后像，after=null。

模板null表示缺证，禁止用观察差集自动签发允许差集。受限角色即使原生成功，也缺原锁/准入、成员/owner与有效ACL前沿。所有本侧93项保守仍拒绝。

复算：`source .venv/bin/activate && python -m utils.q60_signing --check`；重新探针和生成：`python -m utils.q60_signing --write --probe`。

| 类别 | 已签发 | 待交付 | 仍拒绝 |
| --- | ---: | ---: | ---: |
| 生成物 | 0 | 0 | 13 |
| 控制 | 0 | 1 | 44 |
| 原DCL | 0 | 0 | 5 |
| 依赖 | 0 | 0 | 16 |

## 逐项证据和具体拒绝原因

| ID | 类别 | 状态 | 原因 | 证据 |
| --- | --- | --- | --- | --- |
| generated:00 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-00.json) |
| generated:01 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-01.json) |
| generated:02 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-02.json) |
| generated:03 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-03.json) |
| generated:04 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-04.json) |
| generated:05 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-05.json) |
| generated:06 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-06.json) |
| generated:07 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-07.json) |
| generated:08 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-08.json) |
| generated:09 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-09.json) |
| generated:10 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-10.json) |
| generated:11 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-11.json) |
| generated:12 | 生成物 | 仍拒绝 | 双独立生成字节相等；缺真实复合类型ABI、编码callee闭包/NULL反例、owner有效ACL与原准入/保护面证据，拒绝安装签发。 | [JSON](signing-generated-12.json) |
| a028:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a028-s0001.json) |
| a066:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a066-s0001.json) |
| a069:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a069-s0001.json) |
| a075:s0031 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a075-s0031.json) |
| a077:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a077-s0001.json) |
| a083:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a083-s0001.json) |
| a086:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a086-s0001.json) |
| a087:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a087-s0001.json) |
| a087:s0004 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a087-s0004.json) |
| a097:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a097-s0001.json) |
| a100:s0003 | 控制 | 待交付 | 目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a100-s0003.json) |
| a102:s0008 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a102-s0008.json) |
| a105:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a105-s0001.json) |
| a112:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a112-s0001.json) |
| a113:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a113-s0001.json) |
| a114:s0002 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a114-s0002.json) |
| a114:s0018 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a114-s0018.json) |
| a120:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a120-s0001.json) |
| a122:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a122-s0001.json) |
| a123:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a123-s0001.json) |
| a123:s0002 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a123-s0002.json) |
| a124:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a124-s0001.json) |
| a124:s0002 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a124-s0002.json) |
| a127:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a127-s0001.json) |
| a127:s0002 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a127-s0002.json) |
| a129:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a129-s0001.json) |
| a132:s0002 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a132-s0002.json) |
| a132:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a132-s0001.json) |
| a067:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a067-s0001.json) |
| a108:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a108-s0001.json) |
| a086:s0032 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a086-s0032.json) |
| a097:s0030 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a097-s0030.json) |
| a110:s0027 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a110-s0027.json) |
| a113:s0030 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a113-s0030.json) |
| a043:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a043-s0001.json) |
| a072:s0015 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a072-s0015.json) |
| a076:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a076-s0001.json) |
| a078:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a078-s0001.json) |
| a140:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a140-s0001.json) |
| a042:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a042-s0001.json) |
| a121:s0006 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a121-s0006.json) |
| a125:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a125-s0001.json) |
| a114:s0001 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a114-s0001.json) |
| a035:s0008 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a035-s0008.json) |
| a052:s0011 | 控制 | 仍拒绝 | 缺原前沿与callee闭包、独立允许目录差集及DO/guard实际相邻轨迹；空目录探针仅记录拒绝或受限角色原生行为。 | [JSON](signing-a052-s0011.json) |
| a000:s1436 | 冲突选版 | 仍拒绝 | 后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a000-s1436.json) |
| a006:s0007 | 冲突选版 | 仍拒绝 | 后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a006-s0007.json) |
| a083:s0012 | 冲突选版 | 仍拒绝 | 沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a083-s0012.json) |
| a000:s1860 | 冲突选版 | 仍拒绝 | 原基线候选，先证明调用者闭包与原权限；不等于已选有效实现。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a000-s1860.json) |
| a025:s0001 | 冲突选版 | 仍拒绝 | 后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a025-s0001.json) |
| a000:s1863 | 冲突选版 | 仍拒绝 | 原基线候选，先证明调用者闭包与原权限；不等于已选有效实现。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a000-s1863.json) |
| a025:s0004 | 冲突选版 | 仍拒绝 | 后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a025-s0004.json) |
| a086:s0033 | 冲突选版 | 仍拒绝 | 沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a086-s0033.json) |
| a097:s0031 | 冲突选版 | 仍拒绝 | 沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a097-s0031.json) |
| a113:s0031 | 冲突选版 | 仍拒绝 | 沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a113-s0031.json) |
| a021:s0001 | 冲突选版 | 仍拒绝 | 原基线候选，先证明调用者闭包与原权限；不等于已选有效实现。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a021-s0001.json) |
| a119:s0006 | 冲突选版 | 仍拒绝 | 后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a119-s0006.json) |
| a015:p0002 | 扩展 | 待交付 | 缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a015-p0002.json) |
| a015:p0564 | 扩展 | 仍拒绝 | 缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a015-p0564.json) |
| a015:p0584 | 扩展 | 仍拒绝 | 缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a015-p0584.json) |
| barrier:p1-complete | 扩展 | 仍拒绝 | 缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-barrier-p1-complete.json) |
| a108:s0003 | 原DCL | 仍拒绝 | 原DCL签名/来源已封存；真实执行时全集、owner及有效权限未取得；合成通配/成员语义不能替代原前沿。 | [JSON](signing-a108-s0003.json) |
| a132:s0004 | 原DCL | 仍拒绝 | 原DCL签名/来源已封存；真实执行时全集、owner及有效权限未取得；合成通配/成员语义不能替代原前沿。 | [JSON](signing-a132-s0004.json) |
| a023:s0031 | 原DCL | 仍拒绝 | 原DCL签名/来源已封存；真实执行时全集、owner及有效权限未取得；合成通配/成员语义不能替代原前沿。 | [JSON](signing-a023-s0031.json) |
| a042:s0003 | 原DCL | 仍拒绝 | 原DCL签名/来源已封存；真实执行时全集、owner及有效权限未取得；合成通配/成员语义不能替代原前沿。 | [JSON](signing-a042-s0003.json) |
| a122:s0044 | 原DCL | 仍拒绝 | 原DCL签名/来源已封存；真实执行时全集、owner及有效权限未取得；合成通配/成员语义不能替代原前沿。 | [JSON](signing-a122-s0044.json) |
| a086:s0004 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a086-s0004.json) |
| a087:s0003 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a087-s0003.json) |
| a097:s0004 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a097-s0004.json) |
| a108:s0002 | 依赖 | 仍拒绝 | 本地 DO 生产者待证；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a108-s0002.json) |
| a110:s0002 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a110-s0002.json) |
| a113:s0004 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a113-s0004.json) |
| a083:s0011 | 依赖 | 仍拒绝 | 图内延期候选待证；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a083-s0011.json) |
| a112:s0012 | 依赖 | 仍拒绝 | 图内延期候选待证；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a112-s0012.json) |
| a083:s0021 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a083-s0021.json) |
| a035:s0002 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a035-s0002.json) |
| a042:s0002 | 依赖 | 仍拒绝 | 本地 DO 生产者待证；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a042-s0002.json) |
| a052:s0001 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a052-s0001.json) |
| a052:s0005 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a052-s0005.json) |
| a123:s0009 | 依赖 | 仍拒绝 | 图内延期候选待证；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a123-s0009.json) |
| a123:s0015 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a123-s0015.json) |
| a123:s0016 | 依赖 | 仍拒绝 | 动态范围未闭合；缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据 | [JSON](signing-a123-s0016.json) |

## 用户侧23项外部前置交付清单

每项JSON保留原图全部边、kind/name/creator_candidates/AST位置。提供方须补完整签名、源/包摘要、owner/raw及有效ACL与消费绑定；未声称本地生产者已穷尽。

- [a013:s0001](signing-a013-s0001.json)：trigger:dayu_platform.shadow_settlement_obligation_events.ct_settlement_knowledge_exact_one
- [a013:s0002](signing-a013-s0002.json)：trigger:dayu_platform.settlement_knowledge_commits.ct_settlement_knowledge_exact_one
- [a013:s0005](signing-a013-s0005.json)：trigger:dayu_platform.model_invocation_cost_resolutions.ct_cost_resolution_knowledge_exact_one
- [a013:s0006](signing-a013-s0006.json)：trigger:dayu_platform.cost_resolution_knowledge_commits.ct_cost_resolution_knowledge_exact_one
- [a115:s0001](signing-a115-s0001.json)：function:dayu_platform._assert_p09_terminal_history_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)
- [a110:s0010](signing-a110-s0010.json)：function:dayu_platform._validate_p09_precedence_review_v9()
- [a082:s0001](signing-a082-s0001.json)：function:dayu_platform._read_brief_billing_items_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)
- [a118:s0001](signing-a118-s0001.json)：function:dayu_platform._held_portfolio_fill_population_v1(dayu_platform.common_outcome_ledger_cuts,pg_catalog.timestamptz)
- [a027:s0001](signing-a027-s0001.json)：function:dayu_platform._outcome_label_expected_v1(dayu_platform.common_outcome_snapshots,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)
- [a101:s0003](signing-a101-s0003.json)：function:dayu_platform._staged_o26_proposal_expected_v1(dayu_platform.quant_decision_batches,pg_catalog.text,pg_catalog.timestamptz,pg_catalog.bool)
- [a101:s0007](signing-a101-s0007.json)：function:dayu_platform._ineligible_batch_finalization_expected_v1(dayu_platform.quant_decision_batches)
- [a101:s0009](signing-a101-s0009.json)：function:dayu_platform._check_ineligible_proposal_manifest_v1()
- [a132:s0029](signing-a132-s0029.json)：function:dayu_platform.append_staged_ledger_safety_incident_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)
- [a080:s0001](signing-a080-s0001.json)：function:dayu_platform._outcome_reject_veto_source_v1(dayu_platform.common_outcome_snapshots,dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings)
- [a100:s0005](signing-a100-s0005.json)：function:dayu_platform._ineligible_checkpoint_expected_v1(dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units,dayu_platform.trade_proposal_lines,pg_catalog.timestamptz)
- [a076:s0014](signing-a076-s0014.json)：function:dayu_platform._held_valuation_ledger_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.common_outcome_snapshots,pg_catalog.bpchar)
- [a075:s0019](signing-a075-s0019.json)：function:dayu_platform.finalize_common_outcome_snapshot_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)
- [a084:s0001](signing-a084-s0001.json)：function:dayu_platform._verify_brief_terminal_observation_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)
- [a040:s0001](signing-a040-s0001.json)：function:dayu_shadow_execution._capture_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)
- [a029:s0001](signing-a029-s0001.json)：function:dayu_platform._observe_brief_pending_checkpoint_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,pg_catalog.uuid)
- [a109:s0002](signing-a109-s0002.json)：function:dayu_platform._read_p09_brief_precedence_evidence_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)
- [a049:s0008](signing-a049-s0008.json)：function:dayu_shadow_execution._produce_proposal_effects_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)
- [a037:s0001](signing-a037-s0001.json)：function:dayu_shadow_execution._execute_locked_buy_admission_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)

## 验证与限制

本次测试：新签发测试16通过；连同S4/S5共51通过、1失败。失败为冻结的S4全文相等断言，与本任务更新boundary-evidence.md的要求冲突；未修改该断言。新增文件定向pyright为0错误；全仓pyright分析1723文件，305错误、0警告，仓库全量检查未通过。

README检查：本次未改变测试分层、运行入口或维护规则，且写集不含README，未作机械更新。
