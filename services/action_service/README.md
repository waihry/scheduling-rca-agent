# Action Service

The Action Service is the FastAPI backend for Scheduling RCA.

Responsibilities:

```text
1. Load scheduling RCA SQL bindings and resource metadata.
2. Read scheduling demo data from SQLite.
3. Build the Neo4j knowledge graph.
4. Expose fine-grained RCA actions and RCA session APIs.
5. Coordinate NekoClaw RCA runs when the LLM gateway is enabled.
```

Default Docker config:

```text
SQLITE_DB_PATH=/app/data/demo.db
RCA_SQL_BINDINGS_PATH=/app/case/scheduling_rca/sql/sql_bindings.json
ONTOLOGY_RESOURCES_PATH=/app/case/scheduling_rca/ontology/resource/resource_ontology.json
NEO4J_URI=bolt://neo4j:7687
```

Useful endpoints:

```text
GET  /health
GET  /agent/rca/actions/catalog
POST /agent/rca/graph/build
POST /agent/rca/sessions
GET  /agent/rca/sessions/{session_id}
POST /agent/rca/sessions/{session_id}/actions
POST /agent/rca/sessions/{session_id}/synthesize
POST /agent/neko/rca/analyze
```

Build a task graph:

```bash
curl -X POST http://localhost:8000/agent/rca/graph/build \
  -H "Content-Type: application/json" \
  -d "{\"task_id\":\"990000000000000021\"}"
```
