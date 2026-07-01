# Order Shortage / Delay-Cost Ontology Package

本目录是“订单欠交/延期成本”RCA 原型的本体资源包。

对外用户问题仍可以是：

```text
为什么订单延期？
```

但当前 demo 的主异常定义是：

```text
OrderShortage / OrderNotCovered
```

也就是原始订单需求没有被交付结果完整覆盖。`LateDelivery` 只作为备用异常检查项。

目标不是让 LLM 自由猜 SQL 或自由编根因，而是给它一套可发挥但有边界的资源：

```text
本体资源 -> 固定 Action -> SQL/Python 证据 -> KG 子图 -> LLM 解释
```

## 文件

| 文件 | 作用 |
| --- | --- |
| `order-delay-resources.json` | 订单欠交/延期成本 RCA 的 Class、Property、Relation、Action、候选根因资源 |
| `order-delay-sql.json` | Action 到 SQLite SQL 的固定绑定 |
| `order-delay-data-profile.md` | 已从 `data/demo.db` 核验过的数据关系、样例值和风险点 |

## 核心原则

1. 不随意绑定值：样例值只能来自 `data/demo.db` 或 `data/DEMO输出数据`。
2. 不让 LLM 直接生成 SQL：LLM 只能选择 Action、组织证据、提出候选根因。
3. 不把 `delay_cost` 当根因：它只是异常信号，必须继续追交付覆盖、欠交、晚交、生产、资源和日志证据。
4. 不假设 `DeliveryResult.order_code = Order.order_code`：历史任务中该字段被改写为物料集合字符串，必须先执行映射。
5. 允许 LLM 发挥的地方是“候选根因组织”和“下一步追问策略”，不是事实层。

## 当前已核验的主异常

当前数据里，历史任务 `2063858363246186496` 有 `delay_cost = 416507422.5`。

经数据库核验，映射后的交付结果没有晚于订单交期的订单；第一版 RCA 的主异常是：

```text
OrderShortage = 原始订单需求没有被该 task 的交付结果覆盖
```

历史任务下 3 个原始订单没有匹配到交付组：

```text
O_1780628138831  required_quantity = 48139
O_1780628138832  required_quantity = 27308
O_1780628138835  required_quantity = 19313
```

这 3 个订单的欠交总量为 `94760`，等于总订单需求 `685547` 减历史任务交付量 `590787`。

## 后续最小工程链路

```text
1. 用 order-delay-resources.json 读取本体资源。
2. 用 order-delay-sql.json 中的 SQL 绑定执行 Action。
3. 先执行 map_delivery_to_order，再执行 detect_order_shortage / detect_late_delivery。
4. 将 Action 输出写成 KG nodes/edges。
5. LLM 只基于 KG Evidence 生成 RootCauseCandidate。
```
