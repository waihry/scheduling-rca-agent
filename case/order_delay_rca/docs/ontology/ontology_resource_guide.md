# 订单欠交/延期成本本体资源语义指南

本文档给后续 agent 使用，说明“订单欠交/延期成本”本体里的资源分别代表什么含义，以及 agent 看到这些资源时应该如何理解、追问和选择下一步操作。

用户仍然可以问“为什么订单延期？”。agent 必须先把这个自然语言问题转换成可计算异常类型：

```text
1. LateDelivery：有交付结果，但交付日晚于交期。
2. OrderShortage / OrderNotCovered：订单需求没有被交付结果完整覆盖。
```

当前 demo 经数据核验，主异常是第 2 类：`OrderShortage / OrderNotCovered`。`LateDelivery` 只作为备用检查项。

这不是 SQL 实现文档，也不是图数据库 schema。它是 agent 的语义说明书。

## 给后续 Agent 的提示协议

后续 agent 看到本体资源时，不要把资源名当成普通字段名猜含义，而要按下面的协议理解：

```text
本体资源 = 业务语义 + 数据来源 + 可验证证据 + 可执行下一步
```

也就是说，一个资源必须同时回答四个问题：

```text
1. 它在业务里代表什么？
2. 它从数据库、计算结果或日志里的哪里来？
3. 它能支持什么判断，不能支持什么判断？
4. agent 看到它以后应该调用哪个 Action 继续追证据？
```

推荐把每个资源写成资源卡片：

```yaml
resource: OrderShortage
type: AnalysisClass
meaning: 原始订单需求没有被当前 task 的交付结果完整覆盖
source: detect_order_shortage action
evidence: required_quantity、delivered_quantity、shortage_quantity
can_support:
  - 说明订单存在欠交异常
  - 作为继续下钻到物料和资源约束的入口
cannot_support:
  - 单独证明晚交
  - 单独证明机器、工装或库存就是根因
next_actions:
  - rank_shortage_items
  - inspect_item_supply
```

后续 agent 的解释必须使用这种语义，而不是直接根据资源名自由发挥。

## 资源类型

本体资源暂时分成 5 类：

| 类型 | 含义 | 给 agent 的作用 |
| --- | --- | --- |
| `Class` | 业务对象、结果对象或分析对象 | 告诉 agent 当前在分析什么东西 |
| `Property` | 对象上的可观测属性 | 告诉 agent 可以引用哪些事实 |
| `Relation` | 对象之间的稳定关系 | 告诉 agent 证据链应该怎么走 |
| `Action` | 可执行工具接口 | 告诉 agent 下一步可以查什么 |
| `Evidence` | 可验证证据 | 约束 agent 的结论必须落到事实 |

第一阶段不要让 agent 自己发明新的资源类型。需要扩展时，先更新本文档。

## Agent 使用原则

当用户问“为什么订单延期？”时，agent 必须遵守：

```text
1. 先识别异常：是 LateDelivery 还是 OrderShortage。
2. 当前 DEMO 中主线按 OrderShortage 理解，即订单需求未被交付结果覆盖。
3. 不直接猜根因，必须沿本体关系找证据。
4. 每个结论都要能落到 Evidence。
5. SQL 查询、图查询、函数调用都通过 Action 完成。
6. LLM 只负责选择 Action、组织证据和生成解释，不直接编造 SQL。
```

## 核心问题语义

### OrderShortage

含义：

```text
订单欠交。原始订单的需求量大于该任务交付结果中映射回来的交付量。
```

判断公式：

```text
shortage_quantity = required_quantity - delivered_quantity
```

agent 看到 `OrderShortage` 时，应继续追：

```text
1. 影响哪个 Order？
2. 欠交多少？
3. 哪些 OrderLine / Item 贡献最大？
4. 这些 Item 是否生产不足？
5. 生产不足是否和 Machine / Tool / ProcessInput / BusinessLog 有关？
```

不要直接把 `OrderShortage` 等同于“交付日晚于交期”。当前 DEMO 的主要异常是“未覆盖/欠交”。

### LateDelivery

含义：

```text
订单晚交。映射后的交付日期晚于订单交期。
```

判断公式：

```text
late_days = max_delivery_day - due_date
```

agent 看到 `LateDelivery` 时，应继续追：

```text
1. 哪个 Order 晚交？
2. 晚交多少天？
3. 晚交的 OrderLine / Item 是哪些？
4. 相关 ProductionResult 是否排产过晚？
5. 是否和资源占用、工艺输入或日志有关？
```

当前 demo 中，映射后的交付结果没有形成主线晚交证据。因此回答时应说明：当前“延期成本”主要表现为欠交/未覆盖，而不是标准晚交。

## Class 语义

### Task

含义：

```text
一次排程算法运行。
```

agent 用途：

```text
定位当前分析属于哪个 task_id；
查该任务的成本结果、交付结果、生产结果和业务日志。
```

典型下一步：

```text
Task -> CostResult
Task -> DeliveryResult
Task -> ProductionResult
Task -> BusinessLog
```

### CostResult

含义：

```text
排程任务的成本汇总。
```

agent 用途：

```text
判断是否存在 delay_cost；
确认“延期/欠交”是否在成本层面造成影响。
```

注意：

```text
CostResult 只能说明异常存在成本影响，不能单独说明根因。
```

### Order

含义：

```text
原始订单，以 biz_order.order_code 分组。
```

agent 用途：

```text
确定分析对象；
获取交期、优先级、总需求量、订单行数量。
```

典型下一步：

```text
Order -> OrderLine
Order -> OrderShortage
```

### OrderLine

含义：

```text
订单中的一个物料需求行。
```

agent 用途：

```text
把订单问题拆到物料级；
判断哪些物料对欠交贡献最大。
```

典型下一步：

```text
OrderLine -> Item
```

### Item

含义：

```text
物料、组件、半成品或成品。
```

agent 用途：

```text
承接订单欠交的物料层分析；
继续追生产量、库存、机器、工装、工艺输入和日志。
```

典型下一步：

```text
Item -> ProductionResult
Item -> Machine
Item -> Tool
Item -> ProcessInput
BusinessLog -> Item
```

### DeliveryResult

含义：

```text
任务生成的订单交付结果。
```

agent 用途：

```text
计算订单是否被交付结果覆盖；
计算 delivered_quantity；
判断交付结果是否能映射回原始订单。
```

特殊注意：

```text
历史任务 2063858363246186496 中 DeliveryResult.order_code 不是原始订单号，
而是物料集合字符串。agent 必须先调用 map_delivery_to_order。
```

### ProductionResult

含义：

```text
任务生成的机器生产排程结果。
```

agent 用途：

```text
判断某个 Item 在任务中是否生产不足；
查看可用机器是否被其他物料占用；
对比历史任务和最新任务的生产量差异。
```

### Machine

含义：

```text
主生产资源。
```

agent 用途：

```text
判断物料可用机器数量；
识别单机器绑定或机器占用导致的生产覆盖风险。
```

注意：

```text
机器绑定少不自动等于根因，只是候选证据。
```

### Tool

含义：

```text
副资源或工装。
```

agent 用途：

```text
补充判断物料生产约束；
如果生产不足但机器足够，继续看工装是否限制。
```

### ProcessInput

含义：

```text
生产某物料所需的输入物料。
```

agent 用途：

```text
追溯物料生产不足是否可能来自上游输入物料不足。
```

第一阶段只记录，不做深层递归推理。

### BusinessLog

含义：

```text
任务运行或校验过程中产生的业务日志。
```

agent 用途：

```text
查找主数据或运行时异常信号，例如“物料未绑定机器”。
```

注意：

```text
BusinessLog 是强提示，但不是最终证明。
如果当前数据库已补齐机器绑定，agent 应说明“历史运行时疑似存在问题，当前快照已修复”。
```

### Evidence

含义：

```text
支撑某个异常或候选根因的可验证事实。
```

agent 用途：

```text
所有解释都必须引用 Evidence。
```

Evidence 可以来自：

```text
SQL 查询结果
KG 查询结果
本地函数计算结果
业务日志
```

### RootCauseCandidate

含义：

```text
候选根因，不是最终定论。
```

agent 用途：

```text
基于 Evidence 组织可能解释，并说明可信度和缺失证据。
```

当前允许的候选根因：

```text
OrderNotCovered
ItemProductionShortage
DeliveryMappingIssue
MachineBindingIssue
ResourceAllocationIssue
```

## Property 语义

Property 是 Class 上的可观测事实。agent 可以引用 Property 做判断，但不能把单个 Property 直接当成根因。

### task_id

含义：

```text
排程任务 ID，限定一次算法运行的结果范围。
```

agent 用途：

```text
所有 CostResult、DeliveryResult、ProductionResult、BusinessLog 查询都必须带 task_id。
```

禁止误用：

```text
不能跨 task_id 混用生产结果和交付结果，除非明确是在做对比分析。
```

### order_code

含义：

```text
原始订单编号。
```

agent 用途：

```text
定位用户关心的订单；
把订单拆成 OrderLine；
把 DeliveryResult 映射回原始订单。
```

特殊注意：

```text
DeliveryResult.order_code 不一定等于原始 Order.order_code。
历史任务中必须先通过 map_delivery_to_order 做映射。
```

### item_code

含义：

```text
物料编号。
```

agent 用途：

```text
把订单欠交下钻到物料；
连接生产结果、机器、工装、工艺输入和业务日志。
```

### required_quantity

含义：

```text
订单或订单行的需求数量。
```

agent 用途：

```text
与 delivered_quantity 对比，计算 shortage_quantity。
```

禁止误用：

```text
required_quantity 大不代表延期，只代表需求规模大。
```

### delivered_quantity

含义：

```text
当前 task 中映射回该订单或订单行的交付数量。
```

agent 用途：

```text
计算订单是否被交付覆盖。
```

特殊注意：

```text
如果映射失败，delivered_quantity 不能直接用于判断订单欠交。
```

### shortage_quantity

含义：

```text
欠交数量，等于 required_quantity - delivered_quantity。
```

agent 用途：

```text
识别 OrderShortage；
排序关键 OrderLine / Item；
确定 RCA 下钻优先级。
```

禁止误用：

```text
shortage_quantity 只说明异常强度，不直接说明根因。
```

### delay_cost

含义：

```text
成本结果中与延期/欠交相关的惩罚成本。
```

agent 用途：

```text
确认任务存在成本层面的异常信号。
```

禁止误用：

```text
delay_cost 不能单独解释为什么延期。
它只能作为触发 RCA 的信号。
```

### produced_quantity

含义：

```text
某 task 中某物料的排产产出数量。
```

agent 用途：

```text
判断关键物料是否生产不足；
对比历史任务和最新任务的产出差异。
```

禁止误用：

```text
produced_quantity 少不必然等于机器问题，也可能是交付映射、订单选择、工艺输入或排程策略问题。
```

### machine_code

含义：

```text
主生产资源编号。
```

agent 用途：

```text
判断物料可生产机器；
查看生产结果安排在哪些机器上。
```

禁止误用：

```text
机器绑定少只是风险信号，不是最终根因。
```

### tool_code

含义：

```text
副资源或工装编号。
```

agent 用途：

```text
补充判断生产约束。
```

### log_message

含义：

```text
业务日志文本。
```

agent 用途：

```text
查找运行时异常信号，例如物料未绑定机器。
```

禁止误用：

```text
日志是强提示，但要和当前数据库快照区分。
日志提到的问题可能属于历史运行输入，不一定代表当前表数据仍有问题。
```

## Relation 语义

### HAS_LINE

```text
Order HAS_LINE OrderLine
```

含义：

```text
订单包含订单行。
```

agent 用途：

```text
从订单下钻到具体物料需求。
```

### DEMANDS

```text
OrderLine DEMANDS Item
```

含义：

```text
订单行需求某个物料。
```

agent 用途：

```text
找到导致订单欠交的物料。
```

### MAPS_TO

```text
DeliveryResult MAPS_TO Order
```

含义：

```text
交付结果映射回原始订单。
```

agent 用途：

```text
解决历史交付结果 order_code 被改写的问题。
```

如果无法映射：

```text
应生成 DeliveryMappingIssue，而不是继续强行解释订单欠交。
```

### FULFILLS

```text
DeliveryResult FULFILLS OrderLine
```

含义：

```text
交付结果满足某个订单行的部分或全部需求。
```

agent 用途：

```text
计算 delivered_quantity 和 shortage_quantity。
```

### PRODUCES

```text
ProductionResult PRODUCES Item
```

含义：

```text
生产结果产出了某物料。
```

agent 用途：

```text
判断物料供给是否足够。
```

### SCHEDULED_ON

```text
ProductionResult SCHEDULED_ON Machine
```

含义：

```text
某生产结果安排在某机器上。
```

agent 用途：

```text
分析机器是否被其他物料占用。
```

### CAN_RUN_ON

```text
Item CAN_RUN_ON Machine
```

含义：

```text
物料可在该机器生产。
```

agent 用途：

```text
判断物料是否存在机器绑定不足或单机器风险。
```

### REQUIRES_TOOL

```text
Item REQUIRES_TOOL Tool
```

含义：

```text
物料生产需要某个工装/副资源。
```

agent 用途：

```text
补充生产约束分析。
```

### HAS_PROCESS_INPUT

```text
Item HAS_PROCESS_INPUT Item
```

含义：

```text
生产目标物料需要输入物料。
```

agent 用途：

```text
如果目标物料生产不足，进一步查看输入物料是否可能限制生产。
```

### MENTIONS

```text
BusinessLog MENTIONS Item
```

含义：

```text
业务日志提到了该物料。
```

agent 用途：

```text
判断是否存在历史主数据/运行时异常信号。
```

### AFFECTS

```text
OrderShortage AFFECTS Order
OrderShortage AFFECTS Item
```

含义：

```text
异常影响了某个订单或物料。
```

agent 用途：

```text
确定异常影响范围。
```

### SUPPORTS

```text
Evidence SUPPORTS OrderShortage
```

含义：

```text
证据支持某个异常判断。
```

agent 用途：

```text
解释中引用证据。
```

### EXPLAINS

```text
RootCauseCandidate EXPLAINS OrderShortage
```

含义：

```text
候选根因解释某个异常。
```

agent 用途：

```text
输出候选根因和可信度。
```

## Action 语义

### map_delivery_to_order

用途：

```text
把 DeliveryResult.order_code 映射回原始 Order.order_code。
```

什么时候调用：

```text
分析历史任务交付覆盖前必须调用。
```

输出：

```text
DeliveryResult MAPS_TO Order
DeliveryMappingIssue 或 mapping_success
```

### detect_order_shortage

用途：

```text
判断某订单在某任务下是否欠交。
```

输入：

```text
task_id
order_code
```

输出：

```text
OrderShortage
required_quantity
delivered_quantity
shortage_quantity
```

### rank_shortage_items

用途：

```text
找出订单中欠交贡献最大的物料。
```

输出：

```text
Item 列表
每个 Item 的 shortage_quantity
```

### inspect_item_supply

用途：

```text
查看物料需求、库存、历史任务生产量、最新任务生产量。
```

输出：

```text
ProductionEvidence
```

### inspect_item_resources

用途：

```text
查看物料可用机器和工装。
```

输出：

```text
ResourceEvidence
```

### inspect_process_inputs

用途：

```text
查看物料生产所需输入物料。
```

输出：

```text
ProcessEvidence
```

### inspect_business_log

用途：

```text
查看业务日志是否提示该物料存在主数据或运行时问题。
```

输出：

```text
LogEvidence
```

### build_order_delay_kg

用途：

```text
把前面 action 的输出组织成知识图谱子图。
```

输出：

```text
nodes
edges
evidence_subgraph
```

## 推荐推理流程

agent 回答“为什么订单延期？”时按此顺序：

```text
1. map_delivery_to_order
2. detect_late_delivery
3. detect_order_shortage
4. 如果存在 LateDelivery，按晚交链路继续追排产日期和资源排程
5. 如果存在 OrderShortage，按当前 demo 主线执行 rank_shortage_items
6. 对 top 物料执行 inspect_item_supply
7. 对 top 物料执行 inspect_item_resources
8. 对 top 物料执行 inspect_process_inputs
9. 对 top 物料执行 inspect_business_log
10. build_order_delay_kg
11. 基于 Evidence 生成 RootCauseCandidate
```

## 输出要求

agent 最终回答必须包含：

```text
1. 异常定义：欠交还是晚交
2. 受影响订单
3. 关键证据
4. 候选根因
5. 不能确定的地方
6. 建议下一步检查
```

禁止输出：

```text
1. 没有证据的根因断言
2. 直接把 BusinessLog 当最终根因
3. 跳过 DeliveryResult 到 Order 的映射
4. LLM 自己生成并执行 SQL
```
