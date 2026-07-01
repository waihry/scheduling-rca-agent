# 订单欠交/延期成本 RCA 最小本体

本文档把 `data/demo.db` 中的排程数据映射成轻量知识图谱本体。目标不是做完整企业 KG，而是给 agent 一个稳定的追证据路径。

对外问题可以是“为什么订单延期？”，但当前 demo 的主异常口径是：

```text
OrderShortage / OrderNotCovered = 原始订单需求没有被交付结果完整覆盖
```

`LateDelivery = delivery_day > due_date` 保留为备用异常类型，但不是当前数据的主线证据。

给后续 agent 使用的本体资源语义说明见 [本体资源语义指南](./ontology_resource_guide.md)。
字段约束、Action 约束、SQL 绑定约束和 KG 构建约束见公共规范 [本体构建格式](../../../../docs/ontology/ontology_definition_format.md)。

## 实体

| 实体 | 含义 | 主要来源 |
| --- | --- | --- |
| `Task` | 排程任务/算法运行 | `algorithm_task`, `biz_*_result.task_id` |
| `CostResult` | 成本结果 | `biz_cost_result` |
| `Order` | 原始订单 | `biz_order.order_code` |
| `OrderLine` | 订单物料行 | `biz_order(order_code, item_code)` |
| `Item` | 物料 | `biz_item` |
| `DeliveryResult` | 订单交付结果 | `biz_order_delivery_result` |
| `ProductionResult` | 主资源排产结果 | `biz_machine_production_result` |
| `Machine` | 主资源 | `biz_machine`, `biz_item_machine_relation` |
| `Tool` | 副资源/工装 | `biz_tool`, `biz_item_tool_relation` |
| `Inventory` | 初始库存 | `biz_inv` |
| `Process` | 工艺路线 | `biz_process`, `biz_process_step*` |
| `BusinessLog` | 业务校验/异常日志 | `business_log` |
| `Anomaly` | 观测异常 | 脚本抽取 |
| `Evidence` | 支撑证据 | 脚本抽取 |
| `RootCauseCandidate` | 候选根因 | 规则/agent 推理 |

## 关系

```text
Task HAS_COST CostResult
Task GENERATES_DELIVERY DeliveryResult
Task GENERATES_PRODUCTION ProductionResult
Task HAS_LOG BusinessLog

Order HAS_LINE OrderLine
OrderLine DEMANDS Item
DeliveryResult FULFILLS OrderLine
DeliveryResult MAPS_TO Order

ProductionResult PRODUCES Item
ProductionResult SCHEDULED_ON Machine
ProductionResult USES Tool

Item HAS_INVENTORY Inventory
Item CAN_RUN_ON Machine
Item REQUIRES_TOOL Tool
Item HAS_PROCESS Process
Process CONSUMES Item
Process PRODUCES Item

BusinessLog MENTIONS Item
Anomaly AFFECTS Order
Anomaly AFFECTS Item
Evidence SUPPORTS Anomaly
RootCauseCandidate EXPLAINS Anomaly
```

## 订单欠交/延期成本推理路径

对问题“为什么订单延期？”，agent 不应直接猜根因，也不应直接假设是晚交。应先判断异常类型，再按以下路径抽证据：

```text
1. 找任务成本：Task -> CostResult.delay_cost
2. 先检查晚交：DeliveryResult.delivery_day 是否晚于 Order.last_due_date
3. 当前 demo 主线是交付覆盖：Task -> DeliveryResult -> DeliveryMapping -> Order
4. 计算欠交：Order.required_quantity - mapped delivered_quantity
5. 找关键物料：欠交订单中需求量最大的 Item
6. 查供应侧：Inventory + ProductionResult
7. 查约束侧：Item CAN_RUN_ON Machine / REQUIRES_TOOL Tool / Process CONSUMES Item
8. 查日志侧：BusinessLog 是否提到该 Item
9. 生成候选根因：订单未覆盖、物料生产不足、机器绑定缺失、结果口径异常
```

## 当前数据库里的特殊口径

历史任务 `2063858363246186496` 的 `biz_order_delivery_result.order_code` 不是原始订单号，而是由物料集合拼出的长字符串，例如：

```text
item_1_item_4_item_6_..._time_4
```

脚本会先通过物料集合或订单总量把这些交付结果映射回原始 `biz_order.order_code`。这一步本身也是 RCA 的证据：如果没有 `source_order_code`，订单欠交/延期成本追溯会变困难。
