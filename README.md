# Scheduling RCA Agent

Scheduling RCA Agent is a Dockerized demo for scheduling root-cause analysis. It builds a Neo4j knowledge graph from MySQL scheduling data, exposes fine-grained RCA actions through a FastAPI backend, and provides a browser UI for graph construction and RCA testing.

## What Runs

```text
Remote MySQL
  -> action-service
      -> build scheduling RCA knowledge graph
      -> execute graph/action tools
  -> Neo4j
  -> NekoClaw agent
  -> Web UI
```

## Requirements

- Docker Desktop or Docker Engine with Docker Compose
- A reachable MySQL instance containing the scheduling tables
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
MYSQL_HOST=your-mysql-host
MYSQL_PORT=3306
MYSQL_DATABASE=demo
MYSQL_USERNAME=your-username
MYSQL_PASSWORD=your-password
MYSQL_USE_SSL=true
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
MySQL source:    MYSQL_HOST / MYSQL_PORT / MYSQL_DATABASE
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
