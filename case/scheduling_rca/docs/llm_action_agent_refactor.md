# LLM 驱动通用 Action Agent 改造框架

本文档描述当前项目内的落地改造范围，目标是把现有后端从固定 RCA 流程改为 LLM 驱动的通用 Action Agent。

## 1. 改造边界

主要修改两个目录：

```text
case/scheduling_rca/
services/action_service/
```

`case/scheduling_rca/` 继续作为业务能力定义层，保存 action 能力说明、实体定义、提示词、工具说明和 RCA 领域知识。

`services/action_service/` 作为服务运行层，负责 session 管理、LLM planning、action 执行、working memory 更新、API 暴露和前端调用。

## 2. 目标运行链路

```text
用户 question + task_id
-> action_service 创建 RCA session
-> 初始化起始实体 Task
-> 加载 case/scheduling_rca 中的 action catalog
-> LLM 读取 question + session state + action catalog
-> LLM 判断是否足够回答
-> 不足则选择下一个 action
-> 后端执行 action
-> action 返回 structured_facts / evidence / next_entities
-> 后端更新 working memory
-> 循环直到 answer_sufficient=true 或达到 max_steps
-> LLM 基于 known_facts + evidence_store 生成最终回答
```

后端不再写死如下业务路径：

```text
成本 -> 订单 -> 交付 -> 物料 -> BOM -> 替代料 -> 资源 -> 日志
```

后端只保留执行生命周期状态：

```text
CREATED
RUNNING
WAITING_LLM_DECISION
EXECUTING_ACTION
UPDATING_MEMORY
COMPLETED
FAILED
MAX_STEPS_REACHED
```

## 3. services/action_service 目标结构

建议新增以下目录：

```text
services/action_service/app/
  agent_runtime/
    __init__.py
    runtime.py
    session_store.py
    memory.py
    planner.py
    prompts.py
    schemas.py
    dedupe.py
    answer.py

  actions/
    __init__.py
    registry.py
    schemas.py
    task_actions.py
    order_actions.py
    item_actions.py
    production_actions.py
    resource_actions.py
    log_actions.py
    diagnostic_actions.py

  llm/
    __init__.py
    client.py
    json_guard.py

  graph/
    __init__.py
    evidence_projection.py
```

### 3.1 agent_runtime/runtime.py

主运行循环，只负责编排，不写业务决策规则。

核心职责：

```text
创建 session
调用 planner 获取 LLM 决策
检查 answer_sufficient
检查 action 是否重复
执行 action
更新 working memory
处理失败 action
处理最大步数
调用 answer generator
```

禁止在这里写：

```python
if delay_cost > 0:
    next_action = "find_delay_cost_orders"
```

### 3.2 agent_runtime/memory.py

定义 Working Memory，并负责 action 结果沉淀。

核心对象：

```text
RcaSessionState
KnownFact
EvidenceItem
FrontierEntity
ExecutedActionRecord
FailedActionRecord
OpenQuestion
AnswerSufficiency
```

核心方法：

```python
apply_action_result(action_result, source_step)
upsert_fact(fact)
add_evidence(evidence)
add_frontier_entity(entity)
mark_action_executed(action_call)
mark_action_failed(action_call, reason)
update_open_questions(open_questions)
update_answer_sufficiency(answer_sufficiency)
```

### 3.3 agent_runtime/planner.py

负责调用 LLM 生成下一步决策。

输入：

```text
用户问题
当前 task_id
当前 known_facts
当前 evidence_store
当前 frontier_entities
当前 open_questions
action catalog
executed_actions
failed_actions
```

输出必须是结构化 JSON：

```json
{
  "answer_sufficient": false,
  "reason": "已确认任务有延期成本，但还没有确认关联订单。",
  "next_action": {
    "name": "find_delay_cost_orders",
    "arguments": {
      "task_id": "990000000000000020"
    }
  },
  "open_questions": [
    "延期成本关联到哪些订单？"
  ]
}
```

### 3.4 agent_runtime/dedupe.py

负责 action 去重。

去重 key：

```text
action_name + entity_id + args_hash
```

如果重复调用，runtime 不执行 action，而是把重复信息写入 `failed_actions` 或 `planner_feedback`，让 LLM 重新选择。

### 3.5 agent_runtime/answer.py

负责最终回答生成。

输入只使用：

```text
question
known_facts
evidence_store
open_questions
answer_sufficiency
```

不使用固定模板，不强制输出“任务成本、订单定位、BOM、替代料”这些段落。

## 4. services/action_service/actions 目标结构

Action 层负责把 Neo4j / SQLite 查询结果转换成结构化结果。

统一返回：

```json
{
  "action_name": "inspect_order_deliveries",
  "status": "ok",
  "observation": "订单 O_1780628138830 晚交 151 件，最大延期 2 天。",
  "facts": [
    {
      "key": "order.late_quantity",
      "subject": "order:O_1780628138830",
      "value": 151,
      "unit": "件"
    }
  ],
  "evidence": [
    {
      "id": "evidence:delivery:O_1780628138830",
      "type": "delivery",
      "summary": "订单 O_1780628138830 晚交 151 件，最大延期 2 天",
      "supports": ["order.late_quantity"]
    }
  ],
  "next_entities": [
    {
      "id": "item:item_337",
      "type": "Item",
      "reason": "该物料是订单需求物料"
    }
  ],
  "raw": {}
}
```

### 4.1 actions/registry.py

统一注册 action spec 和 action executor。

Action spec 只描述能力，不写 `use_when` / `do_not_use_when`。

示例：

```python
ActionSpec(
    name="inspect_order_deliveries",
    description="查询订单在指定 task 下的交付关系、交付数量、晚交数量和延期天数。",
    applicable_entity_types=["Order"],
    required_inputs=["task_id", "order_code"],
    returns=[
        "order_code",
        "delivered_quantity",
        "late_quantity",
        "max_delay_days",
        "delivery_edge_ids",
    ],
    possible_next_entity_types=["Item"],
)
```

### 4.2 actions/task_actions.py

Task 级 action：

```text
inspect_existing_graph
read_graph_schema_summary
get_task_cost_profile
compare_task_cost_components
find_orders_in_task
```

### 4.3 actions/order_actions.py

Order 级 action：

```text
find_delay_cost_orders
find_late_delivery_orders
find_uncovered_orders
inspect_order_deliveries
trace_order_items
```

### 4.4 actions/item_actions.py

Item / BOM / Inventory / Substitution action：

```text
inspect_item_bom_materials
calculate_bom_material_requirements
inspect_material_shortage
inspect_item_inventory
inspect_item_supply_summary
inspect_item_substitutions
inspect_task_substitution_results
```

### 4.5 actions/production_actions.py

Production action：

```text
inspect_item_production
inspect_machine_production_sequence
inspect_machine_item_switches
inspect_tool_switches
```

### 4.6 actions/resource_actions.py

Resource action：

```text
inspect_item_resources
inspect_machine_load
inspect_tool_availability
```

### 4.7 actions/log_actions.py

Log action：

```text
inspect_related_logs
```

### 4.8 actions/diagnostic_actions.py

Diagnosis action：

```text
diagnose_task_data_presence
diagnose_cost_mapping
diagnose_delivery_mapping
inspect_raw_sqlite_records
```

## 5. case/scheduling_rca 目标职责

当前 `case/scheduling_rca` 已经包含 action、ontology、state、tools、prompts 等目录。改造时建议保留这个目录作为“业务知识包”，但不要让它承担后端 session runtime。

建议调整为：

```text
case/scheduling_rca/
  ontology/
    core_entities.py
    core_relations.py
    action_schemas.py
    entity_actions.py

  prompts/
    system_rules.md
    action_planner_prompt.md
    answer_sufficiency_prompt.md
    final_answer_prompt.md

  docs/
    llm_action_agent_refactor.md
    action_catalog.md
    memory_model.md

  skill/
    SKILL.md
    skill.yaml
```

`case/scheduling_rca/actions` 中已有的 action 实现，可以逐步迁移到 `services/action_service/app/actions`，或者保留为业务 action library，由 action_service 调用。

优先建议：

```text
短期：action_service/app/actions 包装 case/scheduling_rca/actions
中期：稳定后把服务运行需要的 action executor 移入 action_service/app/actions
长期：case/scheduling_rca 只保留业务定义、文档、提示词和 skill
```

## 6. API 目标结构

保留当前页面可用入口，同时新增更清晰的 Agent Runtime API：

```text
POST /agent/rca/sessions
创建 session，只初始化 question、task_id、起始 Task entity

POST /agent/rca/sessions/{session_id}/run
自动运行 LLM Action Agent，直到 answer_sufficient 或 max_steps

POST /agent/rca/sessions/{session_id}/step
只执行一轮 LLM decision + action，方便调试

GET /agent/rca/sessions/{session_id}
查看完整 Working Memory

GET /agent/rca/actions
查看 action catalog

GET /agent/rca/sessions/{session_id}/graph
查看本次推理证据图
```

当前旧接口：

```text
POST /agent/neko/rca/analyze
POST /agent/rca/sessions
POST /agent/rca/sessions/{session_id}/actions
```

可以先保留，内部逐步切换到新的 runtime。

## 7. Session State 结构

```json
{
  "session_id": "...",
  "question": "...",
  "task_id": "990000000000000020",
  "status": "RUNNING",
  "step_count": 3,
  "current_entities": [
    {"id": "task:990000000000000020", "type": "Task"}
  ],
  "known_facts": [],
  "evidence_store": [],
  "frontier_entities": [],
  "executed_actions": [],
  "failed_actions": [],
  "open_questions": [],
  "answer_sufficiency": {
    "answer_sufficient": false,
    "reason": ""
  }
}
```

## 8. 迁移顺序

建议按以下顺序落地，避免一次性重写导致系统不可运行：

1. 新增 `agent_runtime/schemas.py` 和 `actions/schemas.py`
2. 新增 `actions/registry.py`，先注册现有 action 能力说明
3. 新增 `agent_runtime/memory.py`，支持 facts / evidence / next_entities 合并
4. 把现有 `neo4j_client.py` 查询包装成新 ActionResult
5. 新增 `llm/client.py` 和 `llm/json_guard.py`
6. 新增 `agent_runtime/planner.py`
7. 新增 `agent_runtime/runtime.py`
8. 在 `main.py` 增加 `/agent/rca/sessions/{session_id}/run`
9. 前端切换到新 run API
10. 删除或停用旧的固定流程 `_decide_next_action`

## 9. 验收标准

改造完成后，后端不应再存在以下逻辑：

```text
基于 delay_cost 的固定下一步选择
基于 question keyword 的 intent 路由
固定 RCA 链路模板
固定最终回答模板
```

每轮 action 后必须能在 session 中看到：

```text
known_facts 增量
evidence_store 增量
frontier_entities 增量
executed_actions 增量
open_questions 更新
answer_sufficiency 更新
```

LLM 必须能基于这些结构化状态，而不是 observation 文本，决定是否继续搜索。
