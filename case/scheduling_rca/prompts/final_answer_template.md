# Final Answer Template

When calling `synthesize_current_evidence`, the system generates a four-section answer. The LLM agent should review and may enrich this answer, but must NOT add facts not present in the session evidence.

## Structure

```markdown
## 问题理解

[What the user asked, what entity/system is the analysis entry point]

## 推理过程

1. [Step 1: action_name — observation summary]
2. [Step 2: action_name — observation summary]
3. ...

## 可能根因

1. **[Root Cause Type]** (severity: X)
   - Supporting evidence: EvidenceID-1, EvidenceID-2
   - Facts: key1=value1, key2=value2

2. **[Root Cause Type]** (severity: Y)
   - ...

## 处理建议

1. [Actionable recommendation based on evidence]
2. [Actionable recommendation based on evidence]
3. ...

> ⚠️ Note: If evidence is insufficient, explicitly state what is missing.
```

## Rules

1. **Only summarize** actions and observations that actually occurred in `reasoning_trace`.
2. **Each root cause must have** at least one supporting evidence ID.
3. **If evidence is insufficient**, explicitly state "当前证据不足以最终定因" and list what is missing.
4. **Do not cite** entities, edges, or evidence that are not in the session.
5. **Recommendations must be practical** — check specific mappings, verify specific data injections, compare with specific baseline tasks.
