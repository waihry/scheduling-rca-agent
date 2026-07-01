# Action Design

## Architecture

```
Agent (LLM)
  → meta-tool (start_rca_session / execute_entity_action / …)
    → ActionGateway (permission check)
      → entity action handler
        → GraphQueryExecutor / SqlExecutor
          → EntityRef / EdgeRef / EvidenceRef
        → Anomaly rules
          → anomaly_labels
      → State update (visited_entities, edges, evidence, reasoning_trace)
      → Frontier update
    → Context (returned to LLM)
```

## Action Categories

- **Task actions** (9): cost profile, related orders, delay cost orders, late orders, uncovered orders, delivery relations, production relations, substitution relations, task logs
- **Order actions** (6): demand, deliveries, delay cost, coverage gap, rank items, delivery mapping
- **Item actions** (9): inventory, BOM materials, BOM requirements, material shortage, substitutions, task substitution, production, resources, logs
- **Machine actions** (5): production sequence, load, calendar, item switches, tool switches
- **Tool actions** (2): usage, availability
- **BusinessLog actions** (2): log detail, jump to mentioned entities
- **Diagnostic actions** (4): data presence, cost mapping, graph schema, raw SQLite records

Total: 37 entity actions, exposed through 8 meta-tools.
