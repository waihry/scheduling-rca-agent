# Instances Solutions Resource Ontology

This folder documents how the real scheduling JSON files should be interpreted
as ontology resources.

The current file is descriptive only. It does not change the existing graph
builder. The intended first implementation path is:

```text
input/output JSON
-> instances_solutions_resource_ontology.json
-> entity and relation extraction
-> Neo4j graph
```

The mapping keeps this case isolated from the existing `scheduling_rca` SQLite
case by using instance-scoped graph IDs and node IDs.
