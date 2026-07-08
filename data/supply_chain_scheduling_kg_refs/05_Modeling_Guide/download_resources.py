"""Cross-platform download helper for supplementary schema files.
Run from this package root or from 05_Modeling_Guide:
    python download_resources.py
"""
from __future__ import annotations
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

RESOURCES = [
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-OperationsSchedule.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-OperationsSchedule.xsd"),
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-OperationsPerformance.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-OperationsPerformance.xsd"),
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-Material.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-Material.xsd"),
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-Equipment.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-Equipment.xsd"),
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-ProcessSegment.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-ProcessSegment.xsd"),
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-OperationsDefinition.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-OperationsDefinition.xsd"),
    ("https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-WorkSchedule.xsd", "01_B2MML_ISA95_OpenSchema/Schema/B2MML-WorkSchedule.xsd"),
    ("https://raw.githubusercontent.com/iofoundry/ontology/master/supplychain/SupplyChain.rdf", "02_SCRO_SupplyChain_Ontology/SupplyChain.rdf"),
    ("https://raw.githubusercontent.com/iofoundry/ontology/master/supplychain/catalog-v001.xml", "02_SCRO_SupplyChain_Ontology/catalog-v001.xml"),
    ("https://raw.githubusercontent.com/gs1/EPCIS/master/EPCIS-JSON-Schema.json", "03_EPCIS_CBV_Event_Model/EPCIS-JSON-Schema.json"),
    ("https://raw.githubusercontent.com/gs1/EPCIS/master/epcis-context.jsonld", "03_EPCIS_CBV_Event_Model/epcis-context.jsonld"),
    ("https://raw.githubusercontent.com/gs1/EPCIS/master/JSON-Schema/EPCIS-Document-JSON-Schema.json", "03_EPCIS_CBV_Event_Model/JSON-Schema/EPCIS-Document-JSON-Schema.json"),
    ("https://raw.githubusercontent.com/gs1/EPCIS/master/JSON-Schema/EPCIS-Event-JSON-Schema.json", "03_EPCIS_CBV_Event_Model/JSON-Schema/EPCIS-Event-JSON-Schema.json"),
    ("https://raw.githubusercontent.com/gs1/EPCIS/master/XSD/EPCglobal-epcis-2_0.xsd", "03_EPCIS_CBV_Event_Model/XSD/EPCglobal-epcis-2_0.xsd"),
    ("https://raw.githubusercontent.com/gs1/EPCIS/master/XSD/README.md", "03_EPCIS_CBV_Event_Model/XSD/README.md"),
]

def download(url: str, rel_path: str) -> None:
    dest = ROOT / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url} -> {dest}")
    with urllib.request.urlopen(url, timeout=60) as r:
        dest.write_bytes(r.read())

if __name__ == "__main__":
    for url, rel_path in RESOURCES:
        download(url, rel_path)
    print("Done.")
