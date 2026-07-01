# 本体构建格式

本文档定义所有 RCA case 共用的本体资源构建格式。它不是某一个案例的本体实例，而是后续写本体 JSON、SQL 映射、KG 构建脚本和 agent 工具时必须遵守的公共契约。

具体案例必须在自己的 `case/<name>/ontology/` 或 `case/ontology/` 中落地实例文件，例如：

```text
ontology/resources.json
ontology/sql-bindings.json
ontology/data-profile.md
```

## 本体资源类型

本体资源分为 5 类：

```text
Class       业务对象或分析对象，例如 Order、Item、Anomaly
Property    类上的数据属性，例如 quantity、due_date、status
Relation    类和类之间的关系，例如 Order HAS_LINE OrderLine
Action      可执行操作，例如 detect_anomaly、inspect_resource
Mapping     本体资源到数据库 SQL / KG 节点边的绑定规则
```

## Class 约束

每个 Class 必须定义以下元素：

```yaml
name: Order
label: 订单
description: 原始客户订单
category: business_entity
source:
  table: biz_order
  type: aggregate
  group_by: order_code
identity:
  id_template: "order:{order_code}"
  key_fields: [order_code]
properties:
  ...
relations:
  ...
actions:
  ...
kg_mapping:
  ...
```

字段说明：

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `name` | 是 | 类名，使用英文 PascalCase |
| `label` | 是 | 中文显示名 |
| `description` | 是 | 类的业务含义 |
| `category` | 是 | `business_entity`、`result_entity`、`analysis_entity`、`evidence_entity` |
| `source` | 是 | 数据来源，可以是表、聚合或 action 输出 |
| `identity` | 是 | KG 节点 ID 生成规则 |
| `properties` | 是 | 数据属性定义 |
| `relations` | 否 | 与其他类的关系 |
| `actions` | 否 | 该类可触发的操作 |
| `kg_mapping` | 是 | 如何构建图节点 |

## Property 约束

每个 Property 必须定义：

```yaml
required_quantity:
  label: 需求量
  type: double
  source:
    expr: SUM(quantity)
  nullable: false
  role: metric
```

字段说明：

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `label` | 是 | 中文名 |
| `type` | 是 | `string`、`integer`、`double`、`datetime`、`boolean` |
| `source` | 是 | 来源字段、SQL 表达式或 action 输出 |
| `nullable` | 否 | 是否允许为空 |
| `role` | 否 | `id`、`display`、`metric`、`status`、`time`、`evidence` |

属性来源有三种：

```yaml
source:
  column: quantity
```

```yaml
source:
  expr: SUM(quantity)
```

```yaml
source:
  action_output: detect_anomaly.observed_value
```

## Relation 约束

每个 Relation 必须定义：

```yaml
HAS_LINE:
  label: 包含订单行
  source_class: Order
  target_class: OrderLine
  direction: outgoing
  join:
    source_field: order_code
    target_field: order_code
  cardinality: one_to_many
  kg_edge:
    type: HAS_LINE
```

字段说明：

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `label` | 是 | 中文名 |
| `source_class` | 是 | 起点类 |
| `target_class` | 是 | 终点类 |
| `direction` | 是 | `outgoing` 或 `incoming` |
| `join` | 是 | 数据库连接规则或 action 输出规则 |
| `cardinality` | 否 | `one_to_one`、`one_to_many`、`many_to_one`、`many_to_many` |
| `kg_edge` | 是 | KG 边构建规则 |

Relation 只表达稳定语义关系，不表达一次性推理文本。

## Action 约束

Action 是本体里的“可执行操作”。它不是 LLM 本身，而是 LLM 可以选择调用的工具接口。

每个 Action 必须定义：

```yaml
detect_anomaly:
  label: 检测异常
  description: 判断指定业务对象在指定上下文中是否存在异常
  intent:
    - 用户想判断业务对象是否异常
    - 用户想追查异常证据
  inputs:
    context_id:
      type: integer
      required: true
    object_code:
      type: string
      required: true
  uses_classes:
    - BusinessObject
    - Evidence
  uses_relations:
    - Evidence SUPPORTS Anomaly
  executor:
    type: sql
    sql_ref: detect_anomaly
  outputs:
    class: Anomaly
    fields:
      - object_code
      - anomaly_type
      - observed_value
      - expected_value
  evidence:
    source_tables:
      - source_table_a
      - source_table_b
```

字段说明：

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `label` | 是 | 中文名 |
| `description` | 是 | 操作语义 |
| `intent` | 是 | 哪些用户意图会触发 |
| `inputs` | 是 | 入参定义 |
| `uses_classes` | 是 | 依赖哪些类 |
| `uses_relations` | 否 | 依赖哪些关系 |
| `executor` | 是 | 执行方式 |
| `outputs` | 是 | 输出对应的本体类/字段 |
| `evidence` | 是 | 结果证据来源 |

Action 的 executor 可以是：

```text
sql          固定 SQL
python       本地函数
graph_query  图数据库查询
llm          LLM 判断或文本生成
```

原型阶段建议优先使用：

```text
sql
python
```

LLM 默认只负责选择 action、组织证据和最终解释，不直接拼 SQL。只有在案例明确允许且有审计机制时，才考虑开放 LLM 生成查询。

## SQL 绑定约束

SQL 绑定层必须与 Action 分离。Action 只引用 `sql_ref`，SQL 细节放在映射层。

```yaml
sql_bindings:
  detect_anomaly:
    description: 检测业务异常
    params:
      - context_id
      - object_code
    sql: |
      SELECT ...
    output_class: Anomaly
```

SQL 绑定必须满足：

```text
1. 只能使用命名参数，例如 :task_id、:order_code
2. 必须声明 params
3. 必须声明 output_class
4. 必须声明 source_tables
5. 不允许 LLM 动态生成 SQL 后直接执行
```

## KG Mapping 约束

KG 构建必须由本体约束驱动。

节点规则：

```yaml
kg_mapping:
  node_label: Order
  node_id: "order:{order_code}"
  properties:
    - order_code
    - due_date
    - priority
    - required_quantity
```

边规则：

```yaml
kg_edge:
  type: DEMANDS
  source_id: "order-line:{order_code}:{item_code}"
  target_id: "item:{item_code}"
  properties:
    - quantity
    - source_table
```

KG 节点 ID 必须稳定、可重复生成。命名建议：

```text
{class}:{business_key}
task:{task_id}
order:{order_code}
item:{item_code}
resource:{resource_code}
log:{task_id}:{hash(log)}
anomaly:{anomaly_type}:{scope_key}
```

## Case 实例必须声明

每个具体 case 的本体实例必须声明：

```text
1. case 目标问题
2. 数据源路径
3. 允许使用的 Class 集合
4. 允许使用的 Relation 集合
5. 允许使用的 Action 集合
6. Action 到 SQL/Python/Graph Query 的绑定
7. Evidence 来源和可信度规则
8. LLM 可以发挥的范围
9. LLM 禁止做的事情
```

## 推荐文件结构

具体 case 推荐使用以下结构：

```text
case/
  data/
    ...
  docs/
    examples.md
    ontology/
      case_ontology.md
      resource_semantics.md
  ontology/
    resources.json
    sql-bindings.json
    data-profile.md
```

其中：

```text
docs/ontology/      解释该 case 的本体语义，给人和 agent 看
ontology/*.json     机器可读资源和 Action 绑定
data-profile.md     从真实数据核验出的关系、样例值和风险点
```

## Examples

本节给后续 agent 和开发者一个可参考的最小写法。示例是抽象 RCA 场景，不代表任何具体 case 的真实数据。

### Example 1：定义 Class

业务对象类：

```yaml
name: BusinessObject
label: 业务对象
description: RCA 分析中的被观察对象，可以是订单、设备、任务、物料或服务
category: business_entity
source:
  table: source_object
  type: table
identity:
  id_template: "business-object:{object_code}"
  key_fields:
    - object_code
properties:
  object_code:
    label: 对象编码
    type: string
    source:
      column: object_code
    nullable: false
    role: id
  object_name:
    label: 对象名称
    type: string
    source:
      column: object_name
    nullable: true
    role: display
relations:
  - HAS_EVENT
  - HAS_ANOMALY
actions:
  - detect_anomaly
kg_mapping:
  node_label: BusinessObject
  node_id: "business-object:{object_code}"
  properties:
    - object_code
    - object_name
```

分析对象类：

```yaml
name: Anomaly
label: 异常
description: 从数据中检测出的异常现象
category: analysis_entity
source:
  action_output: detect_anomaly
identity:
  id_template: "anomaly:{anomaly_type}:{context_id}:{object_code}"
  key_fields:
    - anomaly_type
    - context_id
    - object_code
properties:
  anomaly_type:
    label: 异常类型
    type: string
    source:
      action_output: detect_anomaly.anomaly_type
    nullable: false
    role: status
  observed_value:
    label: 观测值
    type: double
    source:
      action_output: detect_anomaly.observed_value
    nullable: true
    role: metric
  expected_value:
    label: 期望值
    type: double
    source:
      action_output: detect_anomaly.expected_value
    nullable: true
    role: metric
  evidence_summary:
    label: 证据摘要
    type: string
    source:
      action_output: detect_anomaly.evidence_summary
    nullable: true
    role: evidence
kg_mapping:
  node_label: Anomaly
  node_id: "anomaly:{anomaly_type}:{context_id}:{object_code}"
  properties:
    - anomaly_type
    - observed_value
    - expected_value
    - evidence_summary
```

### Example 2：定义 Relation

稳定业务关系：

```yaml
HAS_EVENT:
  label: 具有事件
  source_class: BusinessObject
  target_class: Event
  direction: outgoing
  join:
    source_field: object_code
    target_field: object_code
  cardinality: one_to_many
  kg_edge:
    type: HAS_EVENT
    source_id: "business-object:{object_code}"
    target_id: "event:{event_id}"
    properties:
      - source_table
      - context_id
```

证据支持关系：

```yaml
SUPPORTS:
  label: 支持
  source_class: Evidence
  target_class: Anomaly
  direction: outgoing
  join:
    action_output: detect_anomaly.evidence_ids
  cardinality: many_to_one
  kg_edge:
    type: SUPPORTS
    source_id: "evidence:{evidence_id}"
    target_id: "anomaly:{anomaly_type}:{context_id}:{object_code}"
    properties:
      - confidence
      - source_table
      - source_query
```

注意：

```text
Relation 只能表达稳定关系。
例如 SUPPORTS 是稳定关系；“可能因为资源不足”不是稳定关系，应建成 RootCauseCandidate。
```

### Example 3：定义 Action

```yaml
detect_anomaly:
  label: 检测异常
  description: 判断指定业务对象在指定上下文中是否存在异常
  intent:
    - 用户询问为什么某对象异常
    - 用户询问某对象是否达成预期
  inputs:
    context_id:
      type: integer
      required: true
      description: 分析上下文，例如任务 ID、批次 ID、运行 ID
    object_code:
      type: string
      required: false
      description: 业务对象编码；为空时返回该上下文下所有异常
  uses_classes:
    - BusinessObject
    - Event
  uses_relations:
    - BusinessObject HAS_EVENT Event
  executor:
    type: sql
    sql_ref: detect_anomaly
  outputs:
    class: Anomaly
    fields:
      - context_id
      - object_code
      - anomaly_type
      - observed_value
      - expected_value
      - evidence_summary
  evidence:
    source_tables:
      - source_object
      - source_event
```

Action 设计要点：

```text
1. Action 名称表达“要做什么”，不表达 SQL 实现细节。
2. Action 输出必须能映射到 Class 或 Evidence。
3. 如果 Action 依赖 SQL，Action 只写 sql_ref，不直接写 SQL。
4. 如果 Action 由 LLM 执行，必须明确输入证据和禁止编造事实。
```

### Example 4：定义 SQL Binding

JSON 文件中可以用 `sql_lines` 存 SQL，方便机器读取：

```json
{
  "bindings": {
    "detect_anomaly": {
      "description": "检测业务对象是否低于预期值",
      "params": ["context_id", "object_code"],
      "source_tables": ["source_object", "source_event"],
      "output_class": "Anomaly",
      "sql_lines": [
        "SELECT",
        "  :context_id AS context_id,",
        "  o.object_code,",
        "  'below_expected' AS anomaly_type,",
        "  COALESCE(SUM(e.actual_value), 0) AS observed_value,",
        "  o.expected_value,",
        "  'actual value below expected value' AS evidence_summary",
        "FROM source_object o",
        "LEFT JOIN source_event e",
        "  ON e.object_code = o.object_code",
        " AND e.context_id = :context_id",
        "WHERE (:object_code IS NULL OR o.object_code = :object_code)",
        "GROUP BY o.object_code, o.expected_value",
        "HAVING COALESCE(SUM(e.actual_value), 0) < o.expected_value",
        "ORDER BY o.object_code"
      ]
    }
  }
}
```

SQL Binding 设计要点：

```text
1. 使用命名参数，不拼接用户输入。
2. 声明 source_tables，便于 evidence 溯源。
3. 输出字段名应与 Action.outputs.fields 对齐。
4. 复杂 SQL 可以放在 sql_lines，不要求塞成一行。
```

### Example 5：定义 KG Mapping

节点：

```yaml
nodes:
  BusinessObject:
    node_id: "business-object:{object_code}"
    labels:
      - BusinessObject
    properties:
      object_code: "{object_code}"
      object_name: "{object_name}"
      source_table: "source_object"

  Anomaly:
    node_id: "anomaly:{anomaly_type}:{context_id}:{object_code}"
    labels:
      - Anomaly
    properties:
      context_id: "{context_id}"
      object_code: "{object_code}"
      anomaly_type: "{anomaly_type}"
      observed_value: "{observed_value}"
      expected_value: "{expected_value}"
```

边：

```yaml
edges:
  HAS_ANOMALY:
    source_id: "business-object:{object_code}"
    target_id: "anomaly:{anomaly_type}:{context_id}:{object_code}"
    type: HAS_ANOMALY
    properties:
      source_action: detect_anomaly
      source_tables:
        - source_object
        - source_event

  SUPPORTS:
    source_id: "evidence:{evidence_id}"
    target_id: "anomaly:{anomaly_type}:{context_id}:{object_code}"
    type: SUPPORTS
    properties:
      confidence: "{confidence}"
      source_table: "{source_table}"
```

KG Mapping 设计要点：

```text
1. node_id 必须稳定，重复构建不能变。
2. 边类型必须来自 Relation 定义。
3. Evidence 边必须携带来源信息。
4. 不把长解释文本塞进边类型；长解释放节点属性或 RootCauseCandidate。
```

### Example 6：定义 LLM 可发挥空间

每个 case 应显式写出 LLM 可以做什么、不能做什么：

```yaml
llm_reasoning_space:
  allowed:
    - 根据 Evidence 组合多个候选根因
    - 比较异常上下文和基线上下文的差异
    - 提出下一步应调用的 Action
    - 标注证据缺口和不确定性
  forbidden:
    - 编造数据库中不存在的字段或值
    - 跳过 Action 直接下结论
    - 把单个日志或单个指标当成最终根因
    - 生成临时 SQL 并直接执行
```

输出候选根因时推荐结构：

```yaml
root_cause_candidate:
  candidate_type: ResourceConstraint
  explanation: 观测值低于期望值，且资源侧证据显示约束风险
  confidence: medium
  supporting_evidence_ids:
    - evidence:detect_anomaly:001
    - evidence:inspect_resource:002
  missing_evidence:
    - 需要确认资源日历或容量是否在该上下文中有效
```

注意：

```text
RootCauseCandidate 是候选，不是最终定论。
如果证据不足，LLM 应输出 missing_evidence，而不是补故事。
```

### Example 7：一个最小 Case 骨架

```text
case/
  data/
    demo.db
  docs/
    examples.md
    ontology/
      case_ontology.md
      resource_semantics.md
  ontology/
    resources.json
    sql-bindings.json
    data-profile.md
```

`resources.json` 顶层建议：

```json
{
  "ontology": {
    "name": "example-rca",
    "label": "示例 RCA 本体",
    "version": "0.1.0",
    "primary_question": "为什么业务对象异常？",
    "source_database": "data/demo.db"
  },
  "classes": {},
  "relations": {},
  "actions": {},
  "root_cause_candidate_types": {},
  "llm_reasoning_space": {}
}
```

`data-profile.md` 必须记录：

```text
1. 数据源有哪些
2. 表结构和关键字段
3. 表之间的真实连接方式
4. 已核验的样例值
5. 哪些字段不能直接相信或需要转换
6. 哪些结论只是候选，不是事实
```

## 禁止事项

```text
1. 不在公共格式文档里写某个 case 的样例值。
2. 不让 LLM 直接编造事实或 SQL。
3. 不把单个字段值直接当根因。
4. 不在没有 Evidence 的情况下生成最终定论。
5. 不把一次性推理文本建成稳定 Relation。
```
