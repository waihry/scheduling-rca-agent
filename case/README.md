# Cases

这里放 RCA 案例包。每个案例独立包含自己的数据、本体实例、SQL/Action 绑定和案例说明。

## 当前案例

| 案例 | 说明 |
| --- | --- |
| [order_delay_rca](./order_delay_rca/README.md) | 围绕“订单欠交/延期成本”构建的 RCA 案例；用户入口问题仍是“为什么订单延期？” |

## 约定结构

```text
case/<case_name>/
  data/       案例数据
  docs/       案例说明和本体语义文档
  ontology/   机器可读本体资源和 SQL/Action 绑定
```
