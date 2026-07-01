---
name: scheduling-rca
description: Ontology-guided ReAct RCA for scheduling and production planning root-cause analysis.
---

# Scheduling RCA Skill

Use this skill for scheduling task RCA, including delay cost, order coverage, material shortage, production, substitution, machine/tool resource, setup, holding, and data mapping issues.

## Core Execution Contract

- After reading this SKILL.md, immediately call `start_rca_session`. Do not stop after saying you will read this file.
- Never answer with only a plan. A valid RCA response requires at least one RCA tool call.
- Do not follow a fixed tool sequence.
- At every reasoning step, call `get_current_context` first.
- Choose exactly one action from `available_actions` in the current context.
- Never invent action names.
- Use `execute_entity_action` only for actions allowed by the current entity.
- Use `jump_to_entity` when a discovered entity is more relevant to the active hypothesis.
- Use `backtrack_focus` when the current path has no useful evidence.
- Use `synthesize_current_evidence` only after enough evidence has been collected.
- Do not use the old `order_delay_rca` skill or any old order-delay convenience analyzer.

## RCA Roles

- Action means fact query. It reads cost, order, delivery, demand, BOM, inventory, substitution, production, resource, or log facts.
- Anomaly means interpretation. It must be supported by returned evidence or anomaly labels.
- Final causes must be evidence-supported. If evidence is missing, state what is missing.

## Navigation Rules

For `delay_cost` questions:

1. Start from Task and inspect cost profile.
2. If `delay_cost > 0`, identify delay-cost orders before drilling into items.
3. For each relevant Order, inspect delay cost, deliveries, demand, and coverage gap.
4. For demanded finished Items, inspect BOM materials, production, resources, and inventory.
5. For BOM material Items, inspect inventory, substitutions, task substitution execution, and material shortage evidence.
6. Exclude resource causes when machine/tool evidence shows resources were available and production existed.
7. Synthesize only after delivery evidence, demand evidence, material/production/resource evidence, or explicit missing-evidence signals are present.

## Evidence Rules

- Direct graph node/edge properties are strongest evidence.
- SQL binding results are acceptable when linked to source table and row.
- Business logs are hints, not proof by themselves.
- Relation properties such as quantity, delay_days, is_late, source_table, and source_row_id are first-class evidence.
- The final answer must summarize only actions actually executed in the session.

## Final Answer

Return four sections:

## 问题理解

Explain the user question and the analysis entry.

## 推理过程

List the actual tool actions and observations.

## 可能根因

List evidence-supported root causes, or state evidence is insufficient.

## 处理建议

Give practical next checks or remediation steps.
