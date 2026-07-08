"""Build normalized graph data for the Instances_Solutions RCA case."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .extractor import extract_graph
from .indexes import build_indexes, load_instance_files
from .validators import assert_graph_valid, format_summary, validate_graph


DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[3] / "data" / "Instances_Solutions"
DEFAULT_ONTOLOGY_PATH = (
    Path(__file__).resolve().parents[1]
    / "ontology"
    / "resource"
    / "instances_solutions_resource_ontology.json"
)


def build_instance_graph(
    instance_id: str,
    data_root: Path | str = DEFAULT_DATA_ROOT,
    ontology_path: Path | str = DEFAULT_ONTOLOGY_PATH,
    include_inventory_records: bool = False,
    validate: bool = True,
) -> dict[str, Any]:
    """Build nodes/edges for one Instances_Solutions instance.

    The ontology resource is loaded so callers can verify which resource
    definition was used. Extraction remains explicit for the nested JSON parts
    that need alignment, especially compact positive-demand order IDs.
    """
    data_root = Path(data_root)
    ontology = _load_ontology(Path(ontology_path))
    files = load_instance_files(data_root, instance_id)
    indexes = build_indexes(files)
    graph = extract_graph(indexes, include_inventory_records=include_inventory_records)
    graph["ontology"] = {
        "name": ontology.get("resource_ontology", {}).get("name"),
        "version": ontology.get("resource_ontology", {}).get("version"),
        "path": str(Path(ontology_path)),
    }
    graph["summary"] = validate_graph(graph)
    if validate:
        assert_graph_valid(graph)
    return graph


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an Instances_Solutions RCA graph.")
    parser.add_argument("instance_id", help="Instance ID, for example K001542.")
    parser.add_argument("--data-root", default=str(DEFAULT_DATA_ROOT), help="Directory containing input/output JSON files.")
    parser.add_argument("--ontology", default=str(DEFAULT_ONTOLOGY_PATH), help="Resource ontology JSON path.")
    parser.add_argument("--include-inventory-records", action="store_true", help="Promote inventory/expiry records to nodes.")
    parser.add_argument("--output", help="Optional path to write the full graph JSON.")
    parser.add_argument("--no-validate", action="store_true", help="Skip strict duplicate/dangling validation.")
    args = parser.parse_args()

    graph = build_instance_graph(
        instance_id=args.instance_id,
        data_root=args.data_root,
        ontology_path=args.ontology,
        include_inventory_records=args.include_inventory_records,
        validate=not args.no_validate,
    )

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")

    print(format_summary(graph["summary"]))


def _load_ontology(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Ontology JSON not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
