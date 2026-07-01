# Order Delay RCA Demo Services

This directory contains the runtime framework for the order delay cost RCA demo.

## Structure

```text
services/
  action_service/
    app/
      main.py              FastAPI entrypoint.
      ontology.py          Loads ontology resources and SQL bindings.
      sqlite_repository.py Executes fixed SQL actions against demo.db.
      graph_builder.py     Builds the Neo4j evidence graph.
      neo4j_client.py      Writes and queries Neo4j.
    Dockerfile
    requirements.txt

  nekoclaw_agent/
    Dockerfile             Installs NekoClaw from GitHub during image build.
    skills/
      order_delay_rca/
        skill.yaml
        SKILL.md
        tools.py           Exposes graph actions to NekoClaw.

  web/
    static/                Browser UI for building/querying RCA evidence graphs.
    Dockerfile             Serves the UI with Nginx.
```

## Runtime Design

```text
SQLite demo.db
  -> Action Service
      -> load ontology JSON
      -> execute fixed SQL bindings
      -> build local order-delay evidence graph
  -> Neo4j
  -> query graph evidence paths
  -> NekoClaw ReAct skill tools
```

The ReAct layer does not directly query SQLite or generate SQL. It calls graph actions.

## Start Core Graph Services

Run from the `db_analysis/` directory:

```bash
docker compose up --build neo4j action-service
```

Neo4j browser:

```text
http://localhost:7474
user: neo4j
password: password
```

Action Service:

```text
http://localhost:8000
```

Web UI:

```text
http://localhost:3000
```

## Build A Demo Graph

```bash
curl -X POST http://localhost:8000/graphs/order-delay/build \
  -H "Content-Type: application/json" \
  -d "{\"task_id\":2063858363246186496,\"order_code\":\"O_1780628138832\"}"
```

Then query the graph paths:

```bash
curl -X POST http://localhost:8000/graphs/order-delay/query \
  -H "Content-Type: application/json" \
  -d "{\"task_id\":2063858363246186496,\"order_code\":\"O_1780628138832\"}"
```

## Start NekoClaw Agent

Copy `.env.example` to `.env` and fill the model API key.

Then run:

```bash
docker compose --profile agent up --build
```

The NekoClaw gateway is exposed at:

```text
ws://localhost:18789
token: demo-token
```

The `order-delay-rca` skill provides these tools:

```text
build_order_delay_graph
query_order_delay_graph
```

For the demo, build the graph once:

```text
build_order_delay_graph(task_id, order_code?)
```

After the graph exists, root cause analysis should query it directly:

```text
query_order_delay_graph(task_id, order_code?)
```
