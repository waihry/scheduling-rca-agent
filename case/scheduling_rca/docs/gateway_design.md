# Gateway Design

## Components

1. **EntityResolver** — Parses user question + params → initial EntityRef
2. **ActionGateway** — Permission check → handler dispatch → state update → frontier update
3. **ContextBuilder** — Constructs get_current_context response
4. **ContextLimiter** — Limits context size (recent 5 observations, top 3 frontier, evidence summary)
5. **EntityRanker** — Ranks frontier entities by severity + anomaly signals + cost/shortage values
6. **BacktrackManager** — Manages focus_stack, exhausted entities, backtrack strategies

## Context Control

The gateway enforces strict context limits:
- Only current entity's available actions are exposed
- Only recent 5 observations
- Only top 3 frontier entities
- Long text is truncated at 500 chars
- Evidence is summarized as brief
