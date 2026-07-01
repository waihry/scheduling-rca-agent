# NekoClaw Agent

This service installs NekoClaw from GitHub during Docker image build and adds the local `order-delay-rca` skill.

The skill does not access SQLite or Neo4j directly. It calls the Action Service HTTP API:

```text
ORDER_DELAY_ACTION_BASE_URL=http://action-service:8000
```

This keeps the ReAct runtime independent from the data and graph implementation.
