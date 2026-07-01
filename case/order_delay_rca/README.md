# Order Shortage / Delay-Cost RCA Case

本目录是“订单欠交/延期成本”RCA 的完整案例包，包含数据、本体资源、SQL/Action 绑定和样例说明。

对外用户问题仍可以是：

```text
为什么订单延期？
```

但当前 demo 的可验证异常不是 `delivery_day > due_date`，而是：

```text
订单需求没有被交付结果完整覆盖，即 OrderShortage / OrderNotCovered。
```

路径约定：

```text
case/order_delay_rca/ 是案例包根目录。
ontology/*.json 中的 data/demo.db 路径都相对 case/order_delay_rca/ 解析。
```

## 目录

```text
data/
  demo.db                         SQLite 排程 DEMO 数据库
  DEMO输出数据/                   Excel 输出和关系图

docs/
  order_delay_examples.md         订单欠交/延期成本样例说明
  ontology/
    order_delay_ontology.md       订单欠交/延期成本 RCA 最小本体和关系
    ontology_resource_guide.md    给后续 agent 的本体资源语义指南
    trustgraph_adaptation.md      TrustGraph 本体/知识图谱能力迁移边界

ontology/
  README.md                       本体资源包说明
  order-delay-resources.json      机器可读的 Class/Relation/Action/候选根因资源
  order-delay-sql.json            Action 到 SQLite SQL 的固定绑定
  order-delay-data-profile.md     从 data/demo.db 核验出的数据关系和样例值
```

公共本体构建格式见：

```text
../../docs/ontology/ontology_definition_format.md
```

## 核心问题

```text
为什么订单延期？
```

当前 demo 中，“延期”需要先被 agent 转换为可计算异常。经数据核验，主异常是：

```text
OrderShortage = 原始订单需求没有被交付结果完整覆盖
```

备用异常检查是：

```text
LateDelivery = delivery_day > due_date
```

但当前数据中，映射后的交付结果没有形成主线晚交证据。

历史任务 `2063858363246186496` 有 `delay_cost = 416507422.5`，核验后 3 个原始订单没有匹配到交付组：

```text
O_1780628138831  欠交 48139
O_1780628138832  欠交 27308
O_1780628138835  欠交 19313
```

## Agent 使用方式

后续 agent 应按这个顺序使用案例资源：

```text
1. 读取 ontology/order-delay-resources.json 理解 Class/Relation/Action。
2. 读取 ontology/order-delay-sql.json 获取固定 SQL 绑定。
3. 先执行 map_delivery_to_order。
4. 再执行 detect_order_shortage / detect_late_delivery。
5. 对异常订单执行 rank_shortage_items、inspect_item_supply、inspect_item_resources、inspect_business_log。
6. 基于 Evidence 组织 RootCauseCandidate。
```

LLM 可以发挥在候选根因组合、证据解释、下一步追问策略上；不能编造事实，也不能直接生成 SQL 执行。
