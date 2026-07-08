from __future__ import annotations

from typing import Any, Callable

from .schemas import ActionCall, ActionResult, ActionSpec, EvidenceItem, FrontierEntity, StructuredFact


ActionExecutor = Callable[[ActionCall, Any], ActionResult]


class ActionRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, ActionSpec] = {}
        self._executors: dict[str, ActionExecutor] = {}

    def register(self, spec: ActionSpec, executor: ActionExecutor) -> None:
        self._specs[spec.name] = spec
        self._executors[spec.name] = executor

    def catalog(self) -> list[dict[str, Any]]:
        return [spec.model_dump() for spec in self._specs.values()]

    def get_spec(self, name: str) -> ActionSpec | None:
        return self._specs.get(name)

    def has_action(self, name: str) -> bool:
        return name in self._executors

    def execute(self, call: ActionCall, context: Any) -> ActionResult:
        executor = self._executors.get(call.name)
        if executor is None:
            return ActionResult(
                action_name=call.name,
                status="failed",
                observation=f"Unknown action: {call.name}",
            )
        return executor(call, context)


def build_default_registry(graph_store: Any) -> ActionRegistry:
    registry = ActionRegistry()

    def register(spec: ActionSpec):
        def decorator(fn: ActionExecutor) -> ActionExecutor:
            registry.register(spec, fn)
            return fn

        return decorator

    @register(
        ActionSpec(
            name="inspect_existing_graph",
            description="Check whether the task knowledge graph exists in Neo4j and return graph size.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["GraphNode by graph_id"],
            returns=["graph_ready", "node_count", "edge_count"],
            possible_next_entity_types=["Task"],
        )
    )
    def inspect_existing_graph(call: ActionCall, context: Any) -> ActionResult:
        nodes, edges = graph_store.read_graph(context.graph_id)
        ready = bool(nodes)
        facts = [
            _fact("graph.ready", f"task:{context.task_id}", ready),
            _fact("graph.node_count", f"task:{context.task_id}", len(nodes)),
            _fact("graph.edge_count", f"task:{context.task_id}", len(edges)),
        ]
        summary = f"Graph contains {len(nodes)} nodes and {len(edges)} relationships." if ready else "No graph data was found."
        return ActionResult(
            action_name=call.name,
            status="ok" if ready else "no_data",
            observation=summary,
            facts=facts,
            evidence=[_evidence(f"evidence:graph:{context.task_id}", "graph", summary, facts, {"ready": ready})],
            next_entities=[_entity(f"task:{context.task_id}", "Task", "Start task entity", {"task_id": context.task_id})],
            raw={"node_count": len(nodes), "edge_count": len(edges)},
        )

    @register(
        ActionSpec(
            name="read_graph_schema_summary",
            description="Read entity type counts and relationship type counts from the current graph.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["GraphNode.type", "Relationship.relation"],
            returns=["node_types", "relation_types"],
            possible_next_entity_types=[],
        )
    )
    def read_graph_schema_summary(call: ActionCall, context: Any) -> ActionResult:
        summary = graph_store.read_graph_schema_summary(context.graph_id)
        facts = [
            _fact("graph.node_types", f"task:{context.task_id}", summary.get("node_types", {})),
            _fact("graph.relation_types", f"task:{context.task_id}", summary.get("relation_types", {})),
        ]
        return ActionResult(
            action_name=call.name,
            status="ok",
            observation="Graph schema summary was read.",
            facts=facts,
            evidence=[_evidence(f"evidence:graph-schema:{context.task_id}", "graph_schema", "Graph entity and relationship type summary.", facts, summary)],
            raw=summary,
        )

    @register(
        ActionSpec(
            name="get_task_cost_profile",
            description="Read the task cost profile, including delay, setup, holding, substitution, production, and total cost.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["Task cost properties from cost result table data"],
            returns=["effective_costs", "dominant_cost_type", "source"],
            possible_next_entity_types=["Order"],
        )
    )
    def get_task_cost_profile(call: ActionCall, context: Any) -> ActionResult:
        profile = graph_store.get_task_cost_profile(context.graph_id, _task_id(context))
        if not profile:
            return ActionResult(action_name=call.name, status="no_data", observation="Task cost profile was not found.")
        costs = profile.get("effective_costs", {})
        facts = [_fact(f"task.{key}", f"task:{context.task_id}", value, "cost") for key, value in costs.items()]
        facts.append(_fact("task.dominant_cost_type", f"task:{context.task_id}", profile.get("dominant_cost_type")))
        summary = f"Task {context.task_id} cost profile: {costs}; dominant cost: {profile.get('dominant_cost_type')}."
        return ActionResult(
            action_name=call.name,
            status="ok",
            observation=summary,
            facts=facts,
            evidence=[_evidence(f"evidence:task-cost:{context.task_id}", "cost", summary, facts, profile.get("source", {}))],
            raw=profile,
        )

    @register(
        ActionSpec(
            name="compare_task_cost_components",
            description="Rank task cost components and return each component ratio within total cost.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["Task cost component properties"],
            returns=["cost_rank", "dominant_cost_type"],
            possible_next_entity_types=[],
        )
    )
    def compare_task_cost_components(call: ActionCall, context: Any) -> ActionResult:
        comparison = graph_store.compare_task_cost_components(context.graph_id, _task_id(context))
        facts = [
            _fact(f"task.cost_rank.{row.get('type')}", f"task:{context.task_id}", row.get("value"), "cost", {"ratio": row.get("ratio")})
            for row in comparison.get("cost_rank", [])
        ]
        summary = f"Cost component rank: {comparison.get('cost_rank', [])}."
        return ActionResult(
            action_name=call.name,
            status="ok" if comparison.get("cost_rank") else "no_data",
            observation=summary if comparison.get("cost_rank") else "No cost component rank was found.",
            facts=facts,
            evidence=[_evidence(f"evidence:cost-rank:{context.task_id}", "cost_rank", summary, facts, comparison)] if facts else [],
            raw=comparison,
        )

    @register(
        ActionSpec(
            name="find_orders_in_task",
            description="Find orders connected to the task by task-order relationships in the graph.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["Task -> Order relationships"],
            returns=["orders", "evidence_relations"],
            possible_next_entity_types=["Order"],
        )
    )
    def find_orders_in_task(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.find_orders_in_task(context.graph_id, _task_id(context))
        return _orders_result(context, call.name, rows, "task_order", "Task related order")

    @register(
        ActionSpec(
            name="find_delay_cost_orders",
            description="Find orders directly connected to the task by delay cost relationships.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["Task - HAS_DELAY_COST_FOR -> Order"],
            returns=["order_code", "order_delay_cost", "backlog_cost", "late_quantity", "shortage_quantity"],
            possible_next_entity_types=["Order"],
        )
    )
    def find_delay_cost_orders(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.find_delay_cost_orders(context.graph_id, _task_id(context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            order_code = row.get("order_code")
            if not order_code:
                continue
            subject = f"order:{order_code}"
            row_facts = [
                _fact("order.delay_cost", subject, row.get("order_delay_cost"), "cost"),
                _fact("order.backlog_cost", subject, row.get("backlog_cost"), "cost_per_piece_day"),
                _fact("order.late_quantity", subject, row.get("late_quantity"), "pieces"),
                _fact("order.max_delay_days", subject, row.get("max_delay_days"), "days"),
                _fact("order.shortage_quantity", subject, row.get("shortage_quantity"), "pieces"),
            ]
            facts.extend(row_facts)
            summary = (
                f"Order {order_code} has delay cost {row.get('order_delay_cost')}, "
                f"late quantity {row.get('late_quantity')}, max delay days {row.get('max_delay_days')}, "
                f"shortage {row.get('shortage_quantity')}."
            )
            evidence.append(_evidence(f"evidence:delay-cost:{order_code}", "delay_cost", summary, row_facts, row))
            entities.append(_entity(subject, "Order", "Order with delay cost evidence", {"order_code": order_code}))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"orders": rows})

    @register(
        ActionSpec(
            name="find_late_delivery_orders",
            description="Find orders with late delivery evidence under the current task.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["Task - DELIVERS_ORDER -> Order"],
            returns=["order_code", "late_quantity", "max_delay_days"],
            possible_next_entity_types=["Order"],
        )
    )
    def find_late_delivery_orders(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.find_late_delivery_orders(context.graph_id, _task_id(context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            order_code = row.get("order_code")
            subject = f"order:{order_code}"
            row_facts = [
                _fact("order.late_quantity", subject, row.get("late_quantity"), "pieces"),
                _fact("order.max_delay_days", subject, row.get("max_delay_days"), "days"),
            ]
            facts.extend(row_facts)
            summary = f"Order {order_code} has late quantity {row.get('late_quantity')} and max delay {row.get('max_delay_days')} days."
            evidence.append(_evidence(f"evidence:late-delivery:{order_code}", "delivery", summary, row_facts, row))
            entities.append(_entity(subject, "Order", "Order with late delivery evidence", {"order_code": order_code}))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"orders": rows})

    @register(
        ActionSpec(
            name="find_uncovered_orders",
            description="Find orders whose required quantity is greater than delivered quantity under the current task.",
            applicable_entity_types=["Task"],
            required_inputs=["task_id"],
            queries=["Order DEMANDS_ITEM vs Task DELIVERS_ORDER"],
            returns=["order_code", "required_quantity", "delivered_quantity", "shortage_quantity"],
            possible_next_entity_types=["Order"],
        )
    )
    def find_uncovered_orders(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.find_uncovered_orders(context.graph_id, _task_id(context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            order_code = row.get("order_code")
            subject = f"order:{order_code}"
            row_facts = [
                _fact("order.required_quantity", subject, row.get("required_quantity"), "pieces"),
                _fact("order.delivered_quantity", subject, row.get("delivered_quantity"), "pieces"),
                _fact("order.shortage_quantity", subject, row.get("shortage_quantity"), "pieces"),
            ]
            facts.extend(row_facts)
            summary = (
                f"Order {order_code} requires {row.get('required_quantity')}, "
                f"delivered {row.get('delivered_quantity')}, shortage {row.get('shortage_quantity')}."
            )
            evidence.append(_evidence(f"evidence:order-coverage:{order_code}", "order_coverage", summary, row_facts, row))
            entities.append(_entity(subject, "Order", "Order with coverage shortage", {"order_code": order_code}))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"orders": rows})

    @register(
        ActionSpec(
            name="inspect_order_deliveries",
            description="Inspect delivery details for one or more orders under the current task.",
            applicable_entity_types=["Order"],
            required_inputs=["task_id", "order_code"],
            queries=["Task - DELIVERS_ORDER -> Order"],
            returns=["order_code", "delivered_quantity", "late_quantity", "max_delay_days", "deliveries"],
            possible_next_entity_types=["Item"],
        )
    )
    def inspect_order_deliveries(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_order_deliveries(context.graph_id, _task_id(context), _order_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        for row in rows:
            subject = f"order:{row.get('order_code')}"
            row_facts = [
                _fact("order.delivered_quantity", subject, row.get("delivered_quantity"), "pieces"),
                _fact("order.late_quantity", subject, row.get("late_quantity"), "pieces"),
                _fact("order.max_delay_days", subject, row.get("max_delay_days"), "days"),
            ]
            facts.extend(row_facts)
            summary = f"Order {row.get('order_code')} delivered {row.get('delivered_quantity')}, late {row.get('late_quantity')}, max delay {row.get('max_delay_days')} days."
            evidence.append(_evidence(f"evidence:delivery-detail:{row.get('order_code')}", "delivery", summary, row_facts, row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, [], {"deliveries": rows})

    @register(
        ActionSpec(
            name="trace_order_items",
            description="Trace order demand lines to finished item entities.",
            applicable_entity_types=["Order"],
            required_inputs=["task_id", "order_code"],
            queries=["Order - DEMANDS_ITEM -> Item"],
            returns=["order_code", "item_code", "required_quantity"],
            possible_next_entity_types=["Item"],
        )
    )
    def trace_order_items(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.trace_order_items(context.graph_id, _task_id(context), _order_codes(call, context), 20)
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            order_code = row.get("order_code")
            item_codes: list[str] = []
            for item in row.get("items", []):
                item_code = item.get("item_code")
                if not item_code:
                    continue
                item_codes.append(str(item_code))
                facts.append(_fact("order.demands_item", f"order:{order_code}", item_code))
                entities.append(_entity(f"item:{item_code}", "Item", f"Demand item of order {order_code}", {"item_code": item_code}))
            summary = f"Order {order_code} demands items: {', '.join(item_codes)}."
            evidence.append(_evidence(f"evidence:order-items:{order_code}", "order_demand", summary, facts[-len(item_codes):], row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"item_trace": rows})

    @register(
        ActionSpec(
            name="inspect_item_supply",
            description="Inspect item inventory, task production quantity, and task-related demand quantity.",
            applicable_entity_types=["Item"],
            required_inputs=["task_id", "item_code"],
            queries=["Item inventory", "Task production", "Task order demand"],
            returns=["item_code", "inventory_quantity", "task_produced_quantity", "global_order_quantity"],
            possible_next_entity_types=["Machine"],
        )
    )
    def inspect_item_supply(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_item_supply(context.graph_id, _task_id(context), _item_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        for row in rows:
            subject = f"item:{row.get('item_code')}"
            row_facts = [
                _fact("item.inventory_quantity", subject, row.get("inventory_quantity"), "pieces"),
                _fact("item.task_produced_quantity", subject, row.get("task_produced_quantity"), "pieces"),
                _fact("item.task_order_quantity", subject, row.get("global_order_quantity"), "pieces"),
            ]
            facts.extend(row_facts)
            summary = (
                f"Item {row.get('item_code')} inventory {row.get('inventory_quantity')}, "
                f"task production {row.get('task_produced_quantity')}, task demand {row.get('global_order_quantity')}."
            )
            evidence.append(_evidence(f"evidence:item-supply:{row.get('item_code')}", "item_supply", summary, row_facts, row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, [], {"supply": rows})

    @register(
        ActionSpec(
            name="inspect_item_bom_materials",
            description="Inspect BOM input materials and usage quantities for finished items.",
            applicable_entity_types=["Item"],
            required_inputs=["item_code"],
            queries=["Item - REQUIRES_MATERIAL -> Item"],
            returns=["item_code", "material_item_code", "usage_quantity"],
            possible_next_entity_types=["Item"],
        )
    )
    def inspect_item_bom_materials(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_item_bom_materials(context.graph_id, _item_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            source_item = row.get("item_code")
            material_codes: list[str] = []
            for material in row.get("materials", []):
                material_code = material.get("item_code")
                if not material_code:
                    continue
                material_codes.append(str(material_code))
                facts.append(_fact("item.requires_material", f"item:{source_item}", material_code))
                facts.append(_fact("bom.usage_quantity", f"item:{source_item}->item:{material_code}", material.get("usage_quantity")))
                entities.append(_entity(f"item:{material_code}", "Item", f"BOM material of item {source_item}", {"item_code": material_code}))
            summary = f"Item {source_item} requires BOM materials: {', '.join(material_codes)}."
            evidence.append(_evidence(f"evidence:bom:{source_item}", "bom", summary, facts[-(len(material_codes) * 2):], row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"bom": rows})

    @register(
        ActionSpec(
            name="calculate_bom_material_requirements",
            description="Calculate BOM material requirements from selected order demand quantities.",
            applicable_entity_types=["Order"],
            required_inputs=["task_id", "order_code"],
            queries=["Order demand", "BOM usage quantity"],
            returns=["order_code", "finished_item_code", "material_item_code", "material_required_quantity"],
            possible_next_entity_types=["Item"],
        )
    )
    def calculate_bom_material_requirements(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.calculate_bom_material_requirements(context.graph_id, _task_id(context), _order_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            material_code = row.get("material_item_code")
            subject = f"order:{row.get('order_code')}->item:{material_code}"
            facts.append(_fact("bom.material_required_quantity", subject, row.get("material_required_quantity"), "pieces"))
            entities.append(_entity(f"item:{material_code}", "Item", "Calculated BOM material requirement", {"item_code": material_code}))
            summary = (
                f"Order {row.get('order_code')} requires material {material_code} quantity "
                f"{row.get('material_required_quantity')} for finished item {row.get('finished_item_code')}."
            )
            evidence.append(_evidence(f"evidence:bom-requirement:{row.get('order_code')}:{row.get('finished_item_code')}:{material_code}", "bom_requirement", summary, [facts[-1]], row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"requirements": rows})

    @register(
        ActionSpec(
            name="inspect_material_shortage",
            description="Inspect material shortage by comparing calculated material requirements with inventory, substitutes, and task production.",
            applicable_entity_types=["Item"],
            required_inputs=["task_id"],
            optional_inputs=["material_requirements"],
            queries=["Calculated material requirements", "Item inventory", "Substitute inventory", "Task production"],
            returns=["material_item_code", "required_quantity", "inventory_quantity", "substitute_available_quantity", "task_produced_quantity", "shortage_quantity"],
            possible_next_entity_types=["Item"],
        )
    )
    def inspect_material_shortage(call: ActionCall, context: Any) -> ActionResult:
        requirements = call.arguments.get("material_requirements")
        if not isinstance(requirements, list):
            requirements = _recent_rows(context, "calculate_bom_material_requirements", "requirements")
        rows = graph_store.inspect_material_shortage(context.graph_id, _task_id(context), requirements)
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            material_code = row.get("material_item_code")
            subject = f"item:{material_code}"
            row_facts = [
                _fact("material.required_quantity", subject, row.get("required_quantity"), "pieces"),
                _fact("material.inventory_quantity", subject, row.get("inventory_quantity"), "pieces"),
                _fact("material.substitute_available_quantity", subject, row.get("substitute_available_quantity"), "pieces"),
                _fact("material.task_produced_quantity", subject, row.get("task_produced_quantity"), "pieces"),
                _fact("material.shortage_quantity", subject, row.get("shortage_quantity"), "pieces"),
            ]
            facts.extend(row_facts)
            entities.append(_entity(subject, "Item", "Material shortage inspection result", {"item_code": material_code}))
            summary = (
                f"Material {material_code} required {row.get('required_quantity')}, inventory {row.get('inventory_quantity')}, "
                f"substitute available {row.get('substitute_available_quantity')}, task production {row.get('task_produced_quantity')}, "
                f"shortage {row.get('shortage_quantity')}."
            )
            evidence.append(_evidence(f"evidence:material-shortage:{material_code}", "material_shortage", summary, row_facts, row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"shortages": rows})

    @register(
        ActionSpec(
            name="inspect_item_inventory",
            description="Read inventory quantity for item entities.",
            applicable_entity_types=["Item"],
            required_inputs=["item_code"],
            queries=["Item.inventory_quantity"],
            returns=["item_code", "inventory_quantity"],
            possible_next_entity_types=[],
        )
    )
    def inspect_item_inventory(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_item_inventory(context.graph_id, _item_codes(call, context))
        facts = [_fact("item.inventory_quantity", f"item:{row.get('item_code')}", row.get("inventory_quantity"), "pieces") for row in rows]
        evidence = [
            _evidence(f"evidence:inventory:{row.get('item_code')}", "inventory", f"Item {row.get('item_code')} inventory {row.get('inventory_quantity')}.", [fact], row)
            for row, fact in zip(rows, facts)
        ]
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, [], {"inventory": rows})

    @register(
        ActionSpec(
            name="inspect_item_production",
            description="Inspect task production result rows and machines for item entities.",
            applicable_entity_types=["Item"],
            required_inputs=["task_id", "item_code"],
            queries=["Machine - PRODUCES_ITEM -> Item"],
            returns=["item_code", "machine_code", "produced_quantity"],
            possible_next_entity_types=["Machine"],
        )
    )
    def inspect_item_production(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_item_production(context.graph_id, _task_id(context), _item_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            item_code = row.get("item_code")
            machine_code = row.get("machine_code")
            row_facts = [
                _fact("item.task_produced_quantity", f"item:{item_code}", row.get("produced_quantity"), "pieces"),
                _fact("item.produced_on_machine", f"item:{item_code}", machine_code),
            ]
            facts.extend(row_facts)
            if machine_code:
                entities.append(_entity(f"machine:{machine_code}", "Machine", f"Machine producing item {item_code}", {"machine_code": machine_code}))
            summary = f"Item {item_code} was produced on machine {machine_code} with quantity {row.get('produced_quantity')}."
            evidence.append(_evidence(f"evidence:production:{item_code}:{machine_code}", "production", summary, row_facts, row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"production": rows})

    @register(
        ActionSpec(
            name="inspect_item_resources",
            description="Inspect machines and tools that can process selected item entities.",
            applicable_entity_types=["Item"],
            required_inputs=["item_code"],
            queries=["Item - CAN_RUN_ON -> Machine", "Item - REQUIRES_TOOL -> Tool"],
            returns=["item_code", "machines", "tools"],
            possible_next_entity_types=["Machine", "Tool"],
        )
    )
    def inspect_item_resources(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_item_resources(context.graph_id, _item_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            item_code = row.get("item_code")
            row_facts: list[StructuredFact] = []
            for machine in row.get("machines", []):
                fact = _fact("item.can_run_on", f"item:{item_code}", machine)
                row_facts.append(fact)
                entities.append(_entity(f"machine:{machine}", "Machine", f"Available machine for item {item_code}", {"machine_code": machine}))
            for tool in row.get("tools", []):
                fact = _fact("item.requires_tool", f"item:{item_code}", tool)
                row_facts.append(fact)
                entities.append(_entity(f"tool:{tool}", "Tool", f"Required tool for item {item_code}", {"tool_code": tool}))
            facts.extend(row_facts)
            summary = f"Item {item_code} can run on machines {row.get('machines', [])} and requires tools {row.get('tools', [])}."
            evidence.append(_evidence(f"evidence:resources:{item_code}", "resource", summary, row_facts, row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"resources": rows})

    @register(
        ActionSpec(
            name="inspect_item_substitutions",
            description="Inspect available substitute item relationships for selected item entities.",
            applicable_entity_types=["Item"],
            required_inputs=["item_code"],
            queries=["Item - CAN_BE_SUBSTITUTED_BY -> Item"],
            returns=["item_code", "substitute_item_code", "task_relation"],
            possible_next_entity_types=["Item"],
        )
    )
    def inspect_item_substitutions(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_item_substitutions(context.graph_id, _item_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            item_code = row.get("item_code")
            substitutes: list[str] = []
            for sub in row.get("substitutes", []):
                substitute_code = sub.get("substitute_item_code")
                if not substitute_code:
                    continue
                substitutes.append(str(substitute_code))
                facts.append(_fact("item.can_be_substituted_by", f"item:{item_code}", substitute_code))
                entities.append(_entity(f"item:{substitute_code}", "Item", f"Substitute for item {item_code}", {"item_code": substitute_code}))
            summary = f"Item {item_code} substitutes: {', '.join(substitutes)}."
            evidence.append(_evidence(f"evidence:substitution-options:{item_code}", "substitution", summary, facts[-len(substitutes):], row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"substitutions": rows})

    @register(
        ActionSpec(
            name="inspect_task_substitution_results",
            description="Inspect substitution result rows used by the current task for selected items.",
            applicable_entity_types=["Item"],
            required_inputs=["task_id", "item_code"],
            queries=["Item - SUBSTITUTED_BY_IN_TASK -> Item"],
            returns=["original_item_code", "substitute_item_code", "substitute_quantity", "shortage_quantity", "reason"],
            possible_next_entity_types=["Item"],
        )
    )
    def inspect_task_substitution_results(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_task_substitution_results(context.graph_id, _task_id(context), _item_codes(call, context))
        facts: list[StructuredFact] = []
        evidence: list[EvidenceItem] = []
        entities: list[FrontierEntity] = []
        for row in rows:
            original = row.get("original_item_code")
            substitute = row.get("substitute_item_code")
            row_facts = [
                _fact("task_substitution.substitute_quantity", f"item:{original}->item:{substitute}", row.get("substitute_quantity"), "pieces"),
                _fact("task_substitution.shortage_quantity", f"item:{original}->item:{substitute}", row.get("shortage_quantity"), "pieces"),
                _fact("task_substitution.reason", f"item:{original}->item:{substitute}", row.get("reason")),
            ]
            facts.extend(row_facts)
            if substitute:
                entities.append(_entity(f"item:{substitute}", "Item", f"Task substitute item for {original}", {"item_code": substitute}))
            summary = f"Task substitutes item {original} with {substitute}, quantity {row.get('substitute_quantity')}, shortage {row.get('shortage_quantity')}, reason {row.get('reason')}."
            evidence.append(_evidence(f"evidence:task-substitution:{original}:{substitute}", "task_substitution", summary, row_facts, row))
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"task_substitutions": rows})

    @register(
        ActionSpec(
            name="inspect_related_logs",
            description="Inspect business logs connected to selected item entities under the current task.",
            applicable_entity_types=["Task", "Item"],
            required_inputs=["task_id", "item_code"],
            queries=["Task - HAS_LOG -> BusinessLog - MENTIONS_ITEM -> Item"],
            returns=["log_id", "text"],
            possible_next_entity_types=["BusinessLog"],
        )
    )
    def inspect_related_logs(call: ActionCall, context: Any) -> ActionResult:
        rows = graph_store.inspect_related_logs(context.graph_id, _task_id(context), _item_codes(call, context))
        facts = [_fact("log.text", f"log:{row.get('log_id')}", row.get("text") or row.get("label")) for row in rows]
        evidence = [
            _evidence(f"evidence:log:{row.get('log_id')}", "log", str(row.get("text") or row.get("label") or row.get("log_id")), [fact], row)
            for row, fact in zip(rows, facts)
        ]
        entities = [_entity(f"log:{row.get('log_id')}", "BusinessLog", "Business log related to selected item", {"log_id": row.get("log_id")}) for row in rows if row.get("log_id")]
        return _result(call.name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"logs": rows})

    return registry


def _fact(key: str, subject: str, value: Any, unit: str | None = None, metadata: dict[str, Any] | None = None) -> StructuredFact:
    return StructuredFact(key=key, subject=subject, value=value, unit=unit, metadata=metadata or {})


def _task_id(context: Any) -> int:
    return int(context.task_id)


def _evidence(
    evidence_id: str,
    evidence_type: str,
    summary: str,
    facts: list[StructuredFact],
    metadata: dict[str, Any] | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        id=evidence_id,
        type=evidence_type,
        summary=summary,
        supports=[fact.key for fact in facts],
        metadata=metadata or {},
    )


def _entity(entity_id: str, entity_type: str, reason: str, metadata: dict[str, Any] | None = None) -> FrontierEntity:
    return FrontierEntity(id=entity_id, type=entity_type, reason=reason, metadata=metadata or {})


def _join(parts: Any) -> str:
    return "; ".join(str(part) for part in parts if part)


def _result(
    action_name: str,
    rows: list[dict[str, Any]],
    observation: str,
    facts: list[StructuredFact],
    evidence: list[EvidenceItem],
    entities: list[FrontierEntity],
    raw: dict[str, Any],
) -> ActionResult:
    return ActionResult(
        action_name=action_name,
        status="ok" if rows else "no_data",
        observation=observation or "No data was found.",
        facts=facts,
        evidence=evidence,
        next_entities=entities,
        raw=raw,
    )


def _orders_result(context: Any, action_name: str, rows: list[dict[str, Any]], evidence_type: str, label: str) -> ActionResult:
    facts: list[StructuredFact] = []
    evidence: list[EvidenceItem] = []
    entities: list[FrontierEntity] = []
    for row in rows:
        order_code = row.get("order_code")
        if not order_code:
            continue
        fact = _fact("task.related_order", f"task:{context.task_id}", order_code)
        facts.append(fact)
        summary = f"{label}: {order_code}; relations: {row.get('evidence_relations', [])}."
        evidence.append(_evidence(f"evidence:{evidence_type}:{order_code}", evidence_type, summary, [fact], row))
        entities.append(_entity(f"order:{order_code}", "Order", label, {"order_code": order_code}))
    return _result(action_name, rows, _join(e.summary for e in evidence), facts, evidence, entities, {"orders": rows})


def _order_codes(call: ActionCall, context: Any) -> list[str]:
    value = call.arguments.get("order_code") or call.arguments.get("order_codes")
    if isinstance(value, list):
        return [str(item) for item in value if item]
    if value:
        return [str(value)]
    if call.entity_id and call.entity_id.startswith("order:"):
        return [call.entity_id.split(":", 1)[1]]
    return [
        entity.id.split(":", 1)[1]
        for entity in context.frontier_entities
        if entity.type == "Order" and entity.id.startswith("order:")
    ][:8]


def _item_codes(call: ActionCall, context: Any) -> list[str]:
    value = call.arguments.get("item_code") or call.arguments.get("item_codes")
    if isinstance(value, list):
        return [str(item) for item in value if item]
    if value:
        return [str(value)]
    if call.entity_id and call.entity_id.startswith("item:"):
        return [call.entity_id.split(":", 1)[1]]
    return [
        entity.id.split(":", 1)[1]
        for entity in context.frontier_entities
        if entity.type == "Item" and entity.id.startswith("item:")
    ][:12]


def _recent_rows(context: Any, action_name: str, raw_key: str) -> list[dict[str, Any]]:
    for step in reversed(context.steps):
        result = step.action_result
        if not isinstance(result, dict) or result.get("action_name") != action_name:
            continue
        raw = result.get("raw")
        if isinstance(raw, dict) and isinstance(raw.get(raw_key), list):
            return raw[raw_key]
    return []
