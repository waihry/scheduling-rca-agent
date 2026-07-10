# Scheduling RCA Agent

Scheduling RCA Agent is a Dockerized demo for scheduling root-cause analysis. It builds a Neo4j knowledge graph from SQLite scheduling data, exposes fine-grained RCA actions through a FastAPI backend, and provides a browser UI for graph construction and RCA testing.

## What Runs

```text
SQLite demo.db
  -> action-service
      -> build scheduling RCA knowledge graph
      -> execute graph/action tools
  -> Neo4j
  -> NekoClaw agent
  -> Web UI
```

## Requirements

- Docker Desktop or Docker Engine with Docker Compose
- An LLM-compatible API key if you want to run the LLM/NekoClaw RCA agent

## Quick Start

From the project root:

```bash
docker compose up -d --build
```

Open:

```text
Web UI:  http://localhost:3000
API:     http://localhost:8000
Neo4j:   http://localhost:7474
```

Neo4j login:

```text
user:     neo4j
password: password
```

## LLM Configuration

Copy the example environment file and fill your API key:

```bash
cp .env.example .env
```

Example:

```env
NEKOCLAW_PROVIDER=openai
NEKOCLAW_MODEL=gpt-4o-mini
NEKOCLAW_BASE_URL=https://api.openai.com/v1
OPENAI_API_KEY=replace-with-your-key
NEKOCLAW_GW_TOKEN=demo-token
```

DeepSeek-compatible APIs can also be used if they expose an OpenAI-compatible endpoint:

```env
NEKOCLAW_PROVIDER=openai
NEKOCLAW_MODEL=deepseek-chat
NEKOCLAW_BASE_URL=https://api.deepseek.com/v1
OPENAI_API_KEY=replace-with-your-deepseek-key
NEKOCLAW_GW_TOKEN=demo-token
```

Restart after changing `.env`:

```bash
docker compose up -d --build
```

## Default Scheduling RCA Config

The default `docker-compose.yml` is configured for `scheduling_rca`:

```text
SQLite DB:       /app/data/demo.db
SQL bindings:    /app/case/scheduling_rca/sql/sql_bindings.json
Resource model:  /app/case/scheduling_rca/ontology/resource/resource_ontology.json
Graph ID format: scheduling-rca:{task_id}:all
```

You do not need a separate compose override file.

## Basic API Check

Health check:

```bash
curl http://localhost:8000/health
```

Build the knowledge graph for a task:

```bash
curl -X POST http://localhost:8000/agent/rca/graph/build \
  -H "Content-Type: application/json" \
  -d "{\"task_id\":\"990000000000000021\"}"
```

Run RCA from the Web UI:

```text
http://localhost:3000
```

## Stop

Stop containers:

```bash
docker compose down
```

Stop containers and remove Neo4j data volumes:

```bash
docker compose down -v
```
