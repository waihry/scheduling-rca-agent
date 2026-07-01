# RCA Reasoning Rules

## The Full RCA Pipeline

```
User Question
  ↓
EntityResolver → initial EntityRef
  ↓
start_rca_session → RCAState (session_id, question_intent, current_entity)
  ↓
get_current_context → available_actions, current_entity, frontier
  ↓
[Agent chooses action]
  ↓
execute_entity_action → ActionGateway
  ├─ Permission check (ontology_service.is_action_allowed)
  ├─ Handler dispatch (action_registry.get_handler)
  ├─ Graph/SQL query
  ├─ Anomaly rule evaluation
  ├─ State update (visited_entities, edges, evidence, reasoning_trace)
  ├─ Frontier update (rank + prune)
  └─ Context return (observation + anomaly signals + suggested actions)
  ↓
[Agent observes, may:]
  ├─ jump_to_entity → switch focus
  ├─ backtrack_focus → go back
  ├─ get_reasoning_graph → visualize
  └─ synthesize_current_evidence → final answer
```

## Evidence Chain Tracing

1. Task → cost profile → dominant cost type
2. Cost type → related orders/items
3. Order → coverage gap → demand items
4. Item → inventory → BOM materials → production → resources
5. Machine → load → production sequence → switches
6. Anomaly labels guide next action selection
