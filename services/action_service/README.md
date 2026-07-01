# Action Service

The Action Service is the backend for deterministic RCA actions.

Responsibilities:

```text
1. Load ontology resources from case/order_delay_rca/ontology.
2. Execute fixed SQL bindings against case/order_delay_rca/data/demo.db.
3. Convert selected DB facts and computed facts into a Neo4j evidence graph.
4. Query Neo4j paths for the ReAct framework.
```

It intentionally does not contain LLM logic.

## API

```text
GET  /health
GET  /ontology/actions
POST /graphs/order-delay/build
POST /graphs/order-delay/query
```

`build` request:

```json
{
  "task_id": 2063858363246186496,
  "order_code": "O_1780628138832"
}
```

`query` returns graph paths, facts, nodes, and edges.
