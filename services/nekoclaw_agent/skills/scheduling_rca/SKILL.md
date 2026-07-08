---
name: scheduling-rca
description: Ontology-guided ReAct RCA for scheduling and production planning root-cause analysis.
---

# Scheduling RCA Skill

Use this skill for scheduling task RCA, including delay cost, delayed orders, order coverage, material shortage, production, substitution, machine/tool resources, setup, holding, and data mapping issues.

## Core Contract

- A valid RCA response requires RCA tool calls; do not answer from memory.
- Do not follow a fixed tool sequence.
- At every reasoning step, call `get_current_context` first.
- Read `answer_goal`, `cause_tree_summary`, `action_guidance`, and `stop_guidance` from the context before choosing the next tool.
- Choose exactly one action from `available_actions` and call `execute_entity_action`.
- Prefer `action_guidance.preferred_actions_on_current_entity` when it is non-empty.
- Never call any action listed in `blocked_repeat_actions`.
- Never invent action names.
- Use `jump_to_entity` only after an entity has been discovered and is more relevant to the current evidence gap.
- Use `backtrack_focus` when the current path has no useful evidence, all useful actions are exhausted, or `cause_tree_summary.backtrack_hint.should_backtrack` is true.
- Use `synthesize_current_evidence` only when `stop_guidance.can_synthesize` is true, or when the remaining missing outputs are explicitly unavailable after reasonable tool attempts.
- Do not use old `order_delay_rca` tools.

## Goal-Aware Reasoning

The user question can require different RCA depth. Respect `answer_goal.goal_type` and `answer_goal.required_depth`.

- `enumeration`: answer which entities match the condition. Prefer broad list/filter actions. Do not deep-dive every entity unless the user asks why.
- `verification`: support or reject the stated hypothesis. Stay close to the hypothesis.
- `causal_explanation`: explain why a target issue happened. Build an evidence chain from symptom to direct cause.
- `aggregation`: summarize main causes across multiple entities. Cover high-impact entities and group causes; representative evidence is enough.
- `recommendation`: collect impact and actionable cause evidence so priorities can be compared.

Use `action_guidance.prioritized_actions` as flexible advice, not as a mandatory flow. If another available action has higher expected information gain, choose it and continue.

## Cause-Tree Navigation

The backend keeps entity-based action permissions. The cause tree is guidance only:

- `available_actions` is the only executable action list for the current entity.
- `cause_tree_summary.active_branch` tells which RCA branch is currently most relevant.
- `cause_tree_summary.active_gaps` tells which evidence is missing.
- `action_guidance.preferred_actions_on_current_entity` maps the active branch to actions that are currently executable.
- If `preferred_actions_on_current_entity` is empty, jump to a discovered entity that can test the active branch, or backtrack to a sibling branch.
- If an action result has `repeat_blocked=true`, do not retry it. Use the preferred alternatives, jump, backtrack, or synthesize if `stop_guidance` allows it.

## Stop Rules

Before synthesizing, compare the collected evidence with `stop_guidance`:

- If `stop_guidance.can_synthesize` is true, call `synthesize_current_evidence`.
- If `missing_required_outputs` only contains unavailable or repeatedly empty evidence, synthesize and state the evidence gap.
- If the goal is `enumeration`, stop after the requested list, filtering evidence, and key metrics are available.
- If the goal is `causal_explanation`, continue until the symptom, direct cause, and supporting chain are evidenced; for deep goals, also check or explicitly mark major alternatives.
- If continuing would only add detail that does not change the answer required by `answer_goal`, synthesize instead of exploring.

## Evidence Rules

- Direct graph node/edge properties are strongest evidence.
- SQL binding results are acceptable when linked to source table and row.
- Business logs are hints unless supported by graph or SQL facts.
- Relation properties such as quantity, delay_days, is_late, source_table, and source_row_id are first-class evidence.
- Final causes must be evidence-supported. If evidence is missing, state what is missing.

## Final Answer

Return four Chinese sections:

## 问题理解

Explain the user question and the answer goal/depth actually used.

## 推理过程

List the actual tool actions and observations.

## 可能根因

List evidence-supported root causes, or state evidence is insufficient. For enumeration goals, list the matching entities and avoid overclaiming root causes.

## 处理建议

Give practical next checks or remediation steps.
