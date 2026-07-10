# Services

This directory contains the Dockerized runtime services for the Scheduling RCA Agent.

```text
services/
  action_service/      FastAPI backend for KG building, graph actions, RCA sessions and NekoClaw orchestration.
  nekoclaw_agent/      NekoClaw gateway container with the scheduling_rca skill.
  web/                 Browser UI served by Nginx.
```

The default project entrypoint is the root `docker-compose.yml`:

```bash
docker compose up -d --build
```

Default runtime config:

```text
SQLite DB:       /app/data/demo.db
SQL bindings:    /app/case/scheduling_rca/sql/sql_bindings.json
Resource model:  /app/case/scheduling_rca/ontology/resource/resource_ontology.json
Neo4j:           bolt://neo4j:7687
Web UI:          http://localhost:3000
Action service:  http://localhost:8000
```
