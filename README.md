# DB Analysis

本目录用于沉淀 TG 排程数据的根因分析原型。当前已有一个完整案例包：

```text
case/
  order_delay_rca: 订单欠交/延期成本 RCA，用户入口问题是“为什么订单延期？”
```

## 目录

```text
data/
  demo.db                         原始/共享 DEMO 数据，保留在项目根目录
  DEMO输出数据/                   原始输出文件，保留在项目根目录
case/
  README.md                       案例索引
  order_delay_rca/                订单欠交/延期成本 RCA 案例包
docs/
  ontology/                       所有 case 共用的本体构建格式
```

约定：根目录 `data/` 保留作为原始/共享数据目录，不删除。具体 case 可以在自己的 `case/<case_name>/data/` 下保留一份案例入口数据。

## 当前案例

见 [case/order_delay_rca/README.md](/data/home/lyl/catkin_ws/school/TG/db_analysis/case/order_delay_rca/README.md)。

```text
case/order_delay_rca/data/demo.db
case/order_delay_rca/ontology/order-delay-resources.json
case/order_delay_rca/ontology/order-delay-sql.json
case/order_delay_rca/ontology/order-delay-data-profile.md
case/order_delay_rca/docs/order_delay_examples.md
```
