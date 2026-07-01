# TrustGraph 参考与迁移边界

本文记录从 `~/catkin_ws/school/TG/trustgraph` 学到的知识图谱/本体设计，以及当前 `db_analysis` 原型应该迁移哪些部分。

## 结论

需要建模本体，但不应该把 TrustGraph 平台代码整体迁过来。当前项目是 SQLite DEMO 数据上的根因分析原型，最有价值的是迁移三类思想：

```text
1. 本体采用 OWL/RDFS 风格，提供 TTL 和 JSON 两种形态
2. 证据链采用 PROV-O 思路，区分事实、证据、推理过程
3. 图数据分层：业务事实图、来源/血缘图、查询时解释图
```

## 建议迁移

| TrustGraph 来源 | 当前落地 | 原因 |
| --- | --- | --- |
| `specs/ontology/trustgraph.ttl` | `case/order_delay_rca/docs/ontology/order_delay_ontology.md` | 先复用 OWL/RDFS/PROV-O 风格，不急着生成 TTL 文件 |
| `docs/tech-specs/ontology.md` | `../../../../docs/ontology/ontology_definition_format.md` | 先用公共文档约束本体、Action、SQL/KG 映射 |
| `trustgraph-base/trustgraph/provenance/namespaces.py` | 文档和脚本中的命名约定 | 借用 `prov:`、`tg:` 语义和 named graph 概念 |
| `docs/tech-specs/query-time-explainability.md` | 后续 KG 子图的 `evidence_graph` | 把 agent 回答过程记录成可解释证据子图 |
| `docs/tech-specs/extraction-provenance-subgraph.md` | 后续 `source_graph` 设计 | 用一个子图表示一次抽取/一次案例构造，避免每条边都重复 provenance |

## 暂不迁移

| TrustGraph 模块 | 不迁移原因 |
| --- | --- |
| `trustgraph-flow` 服务 | 依赖消息队列、网关、运行时流程，超过当前原型需求 |
| Cassandra/Neo4j/FalkorDB/Memgraph 存储服务 | 当前先用 JSON/SQLite，后续选型后再接 |
| GraphRAG/LLM 服务 | 当前先做确定性 SQL 证据抽取，减少不稳定因素 |
| CLI/API Gateway | 当前只需要本地脚本，不需要多租户和远程服务 |
| Agent orchestrator | 当前根因路径明确，先用规则和证据图，再接 agent |

## 当前本体边界

第一版只覆盖“订单欠交/延期成本 RCA”：

```text
Task
CostResult
Order
OrderLine
Item
DeliveryResult
ProductionResult
Machine
Tool
Process
BusinessLog
OrderShortage
Evidence
RootCauseCandidate
```

不把成本过高、替代料、库存过期、资源瓶颈全部塞进第一版本体。它们可以作为后续扩展模块：

```text
order-shortage-delay-cost
inventory-cost
substitution
capacity-bottleneck
data-quality
```

## 图分层建议

参考 TrustGraph 的 named graph 设计，当前原型也应保持三层：

```text
business_graph:
  原始业务事实，如订单、物料、机器、工艺、库存、排产、交付。

source_graph:
  事实来源和血缘，如来自哪个 SQLite 表、哪次脚本抽取、哪个 task_id。

explain_graph:
  agent/规则推理过程，如问题、异常、证据、候选根因、建议动作。
```

当前先在文档中定义 `explain_graph` 语义。后续如果接 Neo4j/RDF store，再从 `case/order_delay_rca/docs/ontology/order_delay_ontology.md` 和 KG 构建脚本生成具体图数据。

## 推荐下一步

1. 先定义固定 Action/SQL 绑定，产出最小 JSON graph。
2. 给每条 evidence edge 增加 `source_table`、`source_query`、`task_id`。
3. 把根因候选拆成结构化节点，而不是纯文本数组。
4. 再接一个 agent，只允许它沿本体关系和 evidence graph 追问。
