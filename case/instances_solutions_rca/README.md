# Instances Solutions RCA

This case is for RCA over the real scheduling input/output JSON files in
`data/Instances_Solutions`.

It is intentionally separated from `case/scheduling_rca`, which is based on the
flattened `data/demo.db` SQLite model. The two cases should not share graph IDs
or node IDs.

## Scope

- Input files: `input_bp_{instance_id}.json`
- Output files: `output_bp_{instance_id}.json`
- Initial target: describe the ontology resource mapping only.
- Runtime graph construction is not wired yet.

## Namespace

Use an instance-scoped namespace for all graph entities:

```text
isr:{instance_id}:{entity_type}:{key}
```

Examples:

```text
isr:K001542:item:item_1
isr:K001542:machine:machine_17
isr:K001542:order:0
isr:K001542:schedule-batch:529
```

Graph IDs should also be instance-scoped:

```text
instances-scheduling:{instance_id}:all
```

## Resource Ontology

The resource ontology is documented in:

```text
ontology/resource/instances_solutions_resource_ontology.json
```

It defines how JSON paths from the input/output files map to graph entities,
relations, properties, evidence fields, and derived RCA facts.
