# 订单欠交/延期成本 RCA 数据关系核验

本文记录从 `data/demo.db` 和 `data/DEMO输出数据/排程结果.xlsx` 中核验到的数据关系。本文中的数字和样例值不手填推测，均来自本地数据查询。

口径说明：

```text
当前 demo 中，delay_cost 是成本异常信号；
主线异常不是交付日晚于交期，而是原始订单没有被交付结果覆盖，即 OrderShortage / OrderNotCovered。
```

## 数据源

```text
data/demo.db
data/DEMO输出数据/排程结果.xlsx
data/DEMO输出数据/DEMO输出数据关系图.vsdx
```

本次已核验 SQLite 和 xlsx sheet/表头。`vsdx` 暂未解析为结构化关系，后续可作为人工参考。

## 相关表规模

| 表 | 行数 |
| --- | ---: |
| `algorithm_task` | 1 |
| `biz_order` | 4530 |
| `biz_order_delivery_result` | 13871 |
| `biz_machine_production_result` | 39128 |
| `biz_cost_result` | 3 |
| `business_log` | 1340 |
| `biz_item` | 501 |
| `biz_item_machine_relation` | 1047 |
| `biz_item_tool_relation` | 1002 |
| `biz_process` | 501 |
| `biz_process_step_input` | 888 |
| `biz_process_step_output` | 501 |

## Excel 输出文件

`排程结果.xlsx` 的 sheet 和表头：

| sheet | 维度 | 表头 |
| --- | --- | --- |
| `排程结果` | `A1:E3` | `version_num`, `ver_id`, `SCG_result`, `result_date`, `result_msg` |
| `按主资源排程结果` | `A1:J3` | `ver_id`, `schedule_id`, `name`, `tool_id`, `item_code`, `amount`, `day`, `position`, `is_cross_day`, `changover_flag` |
| `订单交付` | `A1:H3` | `ver_id`, `order_id`, `quantity`, `item_code`, `batch_id`, `delivery_day`, `production_start_day`, `production_end_day` |
| `替代料记录` | `A1:F3` | `order_id`, `original_pid`, `substutue_pid`, `day`, `qty_orig_equiv`, `trigger_reason` |
| `成本信息` | `A1:I3` | `ver_id`, `production_cost`, `setup_cost`, `delay_cost`, `expiry_cost`, `holding_cost`, `safe_holding_cost`, `substitution_cost`, `total_cost` |
| `物料消耗批次` | `A1:C3` | `schedule_id`, `batch_id`, `quantity` |
| `替代用料对应关系` | `A1:E3` | `schedule_id`, `item_code`, `quantity`, `item_code`, `quantity` |
| `排程结果全局配置` | `A1:G3` | `ver_id`, `period_num`, `period_start`, `ENABLE_EXTRA_CAPACITY`, `EXTRA_CAPACITY_RATIO`, `is_identical_parallel`, `identical_parallel_num` |
| `后台汇总数据` | `A1:F3` | `ver_id`, `round`, `total_days`, `total_machine`, `total_orders`, `total_products` |

## Task 与成本

`algorithm_task` 当前只有 1 行：

```text
task_id = 2066794497420955648
status = PARSE_SUCCESS
type = aps_v3
```

但 `biz_cost_result` 中存在 3 个 task：

| task_id | delay_cost | total_cost |
| ---: | ---: | ---: |
| `2063858363246186496` | `416507422.5` | `429233648.428571` |
| `2064257956383428608` | `0.0` | `-490805801.0` |
| `2066794497420955648` | `0.0` | `-490805801.0` |

因此本体里的 `Task` 不能只从 `algorithm_task` 建，必须把结果表中的 `task_id` 也纳入任务作用域。

## 原始订单

`biz_order` 中：

```text
订单数 = 30
订单行数 = 4530
总需求量 = 685547
最早交期 = 2026-06-09 00:00:00
最晚交期 = 2026-06-29 00:00:00
```

样例订单：

| order_code | 行数 | 总需求量 | 交期 | priority |
| --- | ---: | ---: | --- | ---: |
| `O_1780628138828` | 227 | 72559 | `2026-06-09 00:00:00` | 4 |
| `O_1780628138829` | 115 | 35807 | `2026-06-09 00:00:00` | 3 |
| `O_1780628138830` | 228 | 47220 | `2026-06-11 00:00:00` | 3 |
| `O_1780628138831` | 215 | 48139 | `2026-06-13 00:00:00` | 7 |
| `O_1780628138832` | 123 | 27308 | `2026-06-13 00:00:00` | 9 |
| `O_1780628138835` | 228 | 19313 | `2026-06-14 00:00:00` | 0 |

## 交付结果与订单映射

`biz_order_delivery_result` 按 task 聚合：

| task_id | 交付行数 | distinct delivery order_code | distinct item_code | 交付量 |
| ---: | ---: | ---: | ---: | ---: |
| `2063858363246186496` | 4811 | 27 | 450 | 590787 |
| `2064257956383428608` | 4530 | 30 | 450 | 685547 |
| `2066794497420955648` | 4530 | 30 | 450 | 685547 |

直接用 `DeliveryResult.order_code = biz_order.order_code` 匹配：

| task_id | delivery codes | matched original codes |
| ---: | ---: | ---: |
| `2063858363246186496` | 27 | 0 |
| `2064257956383428608` | 30 | 30 |
| `2066794497420955648` | 30 | 30 |

结论：

```text
历史任务 2063858363246186496 的交付结果 order_code 不是原始订单号。
另外两个 task 可以直接按 order_code 映射。
```

历史任务的交付 `order_code` 是物料集合字符串，例如：

```text
item_1_item_4_item_6_..._time_*
```

映射策略核验结果：

```text
26 个订单可按去重 item_code 集合匹配交付组
1 个订单 O_1780628138857 可按唯一交付总量 15678 匹配，但不是强映射
3 个订单没有交付组：O_1780628138831、O_1780628138832、O_1780628138835
```

未覆盖订单：

| order_code | required_quantity | delivered_quantity | shortage_quantity |
| --- | ---: | ---: | ---: |
| `O_1780628138831` | 48139 | 0 | 48139 |
| `O_1780628138832` | 27308 | 0 | 27308 |
| `O_1780628138835` | 19313 | 0 | 19313 |

欠交总量：

```text
48139 + 27308 + 19313 = 94760
685547 - 590787 = 94760
```

## 晚交核验

`delivery_day` 在 SQLite 中是毫秒时间戳。示例：

```text
1780588800000 -> 2026-06-04 16:00:00 UTC
1780848000000 -> 2026-06-07 16:00:00 UTC
1781971200000 -> 2026-06-20 16:00:00 UTC
```

最新任务 `2066794497420955648` 直接映射后：

```text
订单数 = 30
晚交订单数 = 0
```

历史任务 `2063858363246186496` 在 27 个可映射交付组中：

```text
映射订单数 = 27
晚交订单数 = 0
```

因此第一版 RCA 不应把该 demo 的主要异常解释为“交付日晚于交期”，而应解释为“部分原始订单未被交付覆盖/欠交”。

## 生产结果

`biz_machine_production_result` 按 task 聚合：

| task_id | 生产行数 | produced item 数 | machine 数 | tool 数 | amount |
| ---: | ---: | ---: | ---: | ---: | ---: |
| `2063858363246186496` | 12238 | 499 | 198 | 197 | 3748531 |
| `2064257956383428608` | 13445 | 499 | 187 | 197 | 4756447 |
| `2066794497420955648` | 13445 | 499 | 187 | 197 | 4756447 |

这说明历史任务与最新任务的排产结果存在明显差异，可以作为 RCA 对比证据。

## Golden Case：O_1780628138832

订单 `O_1780628138832`：

```text
总需求量 = 27308
交期 = 2026-06-13 00:00:00
历史任务 delivered_quantity = 0
shortage_quantity = 27308
```

该订单需求量最大的物料：

| item_code | item_name | 订单行需求 | 库存 | 历史任务产出 | 最新任务产出 | 可用机器 | 工装 |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| `item_393` | `物料轻型轴承-493` | 844 | 246 | 1111 | 2128 | `machine_61,machine_181` | `tool_13,tool_6` |
| `item_430` | `物料重型组件-530` | 833 | 553 | 1290 | 2215 | `machine_98` | `tool_11,tool_19` |
| `item_449` | `物料智能成品-549` | 832 | 812 | 1105 | 2209 | `machine_117,machine_120` | `tool_36,tool_10` |

全局订单需求与库存：

| item_code | 全局订单需求 | 库存 |
| --- | ---: | ---: |
| `item_393` | 2128 | 246 |
| `item_430` | 2215 | 553 |
| `item_449` | 2209 | 812 |

历史任务与最新任务生产对比：

| task_id | item_code | machine_code | tool_code | produced_qty |
| ---: | --- | --- | --- | ---: |
| `2063858363246186496` | `item_393` | `machine_181` | `tool_6,tool_13` | 1111 |
| `2066794497420955648` | `item_393` | `machine_61` | `tool_6,tool_13` | 2128 |
| `2063858363246186496` | `item_430` | `machine_98` | `tool_11,tool_19` | 1290 |
| `2066794497420955648` | `item_430` | `machine_98` | `tool_11,tool_19` | 2215 |
| `2063858363246186496` | `item_449` | `machine_117` | `tool_10,tool_36` | 1054 |
| `2063858363246186496` | `item_449` | `machine_120` | `tool_10,tool_36` | 51 |
| `2066794497420955648` | `item_449` | `machine_117` | `tool_10,tool_36` | 2209 |

业务日志中存在：

| task_id | type | log |
| ---: | --- | --- |
| `2063858363246186496` | `item` | `物料item_393未绑定机器` |
| `2063858363246186496` | `item` | `物料item_430未绑定机器` |
| `2063858363246186496` | `item` | `物料item_449未绑定机器` |

同时，当前主数据表 `biz_item_machine_relation` 中这些物料有机器绑定：

| item_code | machine_code |
| --- | --- |
| `item_393` | `machine_181` |
| `item_393` | `machine_61` |
| `item_430` | `machine_98` |
| `item_449` | `machine_117` |
| `item_449` | `machine_120` |

解释时必须区分：

```text
业务日志提示历史运行时可能存在机器绑定问题；
当前 demo.db 主数据快照里这些物料已经有机器绑定。
```

## 工艺输入样例

| output_item | process_code | process_step_code | input_item_code | input_qty | output_qty |
| --- | --- | --- | --- | ---: | ---: |
| `item_393` | `item_393_A` | `item_393_A_1` | `item_452` | 2 | 1 |
| `item_393` | `item_393_A` | `item_393_A_1` | `item_460` | 4 | 1 |
| `item_430` | `item_430_A` | `item_430_A_1` | `item_456` | 5 | 1 |
| `item_430` | `item_430_A` | `item_430_A_1` | `item_478` | 4 | 1 |
| `item_449` | `item_449_A` | `item_449_A_1` | `item_477` | 4 | 1 |

第一阶段只把工艺输入作为可追证据，不直接递归定因。

## 对本体设计的约束

1. `DeliveryMapping` 必须是显式资源，不能隐式假设订单号相等。
2. `OrderShortage` 是第一版主异常资源。
3. `LateDelivery` 要保留，但在当前核验数据中不是主异常。
4. `BusinessLog` 只能作为候选根因提示，不能作为最终证明。
5. `RootCauseCandidate` 应保留多个候选：订单未覆盖、映射口径异常、关键物料产出不足、资源分配问题、历史运行时主数据问题。
6. LLM 的发挥空间在候选根因组合和下一步追问，不在事实生成。
