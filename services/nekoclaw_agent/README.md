# NekoClaw Agent

This service packages the local `scheduling_rca` NekoClaw skill and exposes a WebSocket gateway for the Action Service.

The skill does not access SQLite or Neo4j directly. It calls the Action Service HTTP API:

```text
SCHEDULING_RCA_ACTION_BASE_URL=http://action-service:8000
```

The Docker image keeps a fallback for the old `ORDER_DELAY_ACTION_BASE_URL` variable only for compatibility, but the default project configuration uses `SCHEDULING_RCA_ACTION_BASE_URL`.
