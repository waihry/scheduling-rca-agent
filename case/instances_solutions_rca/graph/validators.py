"""Validation and summary helpers for extracted Instances_Solutions graphs."""

from __future__ import annotations

from collections import Counter
import json
from typing import Any


def validate_graph(graph: dict[str, Any]) -> dict[str, Any]:
    """Return graph quality statistics without mutating the graph."""
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])

    node_ids = [node.get("node_id") for node in nodes]
    node_id_set = set(node_ids)
    duplicate_node_ids = sorted([node_id for node_id, count in Counter(node_ids).items() if count > 1])

    dangling_edges = [
        {
            "source_id": edge.get("source_id"),
            "target_id": edge.get("target_id"),
            "type": edge.get("type"),
        }
        for edge in edges
        if edge.get("source_id") not in node_id_set or edge.get("target_id") not in node_id_set
    ]

    duplicate_edges = _duplicate_edge_count(edges)
    label_counts = Counter(_primary_label(node) for node in nodes)
    edge_type_counts = Counter(edge.get("type") for edge in edges)
    order_nodes = [
        node
        for node in nodes
        if "Order" in node.get("labels", [])
    ]

    late_orders = [
        node
        for node in order_nodes
        if node.get("properties", {}).get("is_late")
    ]
    unfulfilled_orders = [
        node
        for node in order_nodes
        if node.get("properties", {}).get("is_unfulfilled")
    ]

    return {
        "graph_id": graph.get("graph_id"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "node_counts_by_label": dict(sorted(label_counts.items())),
        "edge_counts_by_type": dict(sorted(edge_type_counts.items())),
        "duplicate_node_id_count": len(duplicate_node_ids),
        "duplicate_node_ids": duplicate_node_ids[:20],
        "duplicate_edge_count": duplicate_edges,
        "dangling_edge_count": len(dangling_edges),
        "dangling_edges_sample": dangling_edges[:20],
        "order_count": len(order_nodes),
        "late_order_count": len(late_orders),
        "unfulfilled_order_count": len(unfulfilled_orders),
    }


def assert_graph_valid(graph: dict[str, Any]) -> None:
    """Raise ValueError if the graph contains invalid structural links."""
    summary = validate_graph(graph)
    errors: list[str] = []
    if summary["duplicate_node_id_count"]:
        errors.append(f"duplicate node IDs: {summary['duplicate_node_id_count']}")
    if summary["dangling_edge_count"]:
        errors.append(f"dangling edges: {summary['dangling_edge_count']}")
    if errors:
        raise ValueError("; ".join(errors))


def format_summary(summary: dict[str, Any]) -> str:
    """Format validation statistics for CLI output."""
    return json.dumps(summary, ensure_ascii=False, indent=2)


def _primary_label(node: dict[str, Any]) -> str:
    labels = node.get("labels") or ["Unknown"]
    return labels[0]


def _duplicate_edge_count(edges: list[dict[str, Any]]) -> int:
    keys = []
    for edge in edges:
        props = json.dumps(edge.get("properties", {}), ensure_ascii=False, sort_keys=True)
        keys.append((edge.get("source_id"), edge.get("type"), edge.get("target_id"), props))
    return sum(count - 1 for count in Counter(keys).values() if count > 1)
