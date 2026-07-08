# 在 Windows PowerShell 中运行，用于补充下载本资料包中未直接打包的 XML/XSD/JSON/RDF 文件。
# 运行前建议：Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $base

function Download-File($url, $path) {
    $dir = Split-Path -Parent $path
    if (!(Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    Write-Host "Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $path
}

# B2MML / ISA-95 open schemas
$b2 = Join-Path $root "01_B2MML_ISA95_OpenSchema\Schema"
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-OperationsSchedule.xsd" (Join-Path $b2 "B2MML-OperationsSchedule.xsd")
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-OperationsPerformance.xsd" (Join-Path $b2 "B2MML-OperationsPerformance.xsd")
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-Material.xsd" (Join-Path $b2 "B2MML-Material.xsd")
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-Equipment.xsd" (Join-Path $b2 "B2MML-Equipment.xsd")
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-ProcessSegment.xsd" (Join-Path $b2 "B2MML-ProcessSegment.xsd")
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-OperationsDefinition.xsd" (Join-Path $b2 "B2MML-OperationsDefinition.xsd")
Download-File "https://raw.githubusercontent.com/MESAInternational/B2MML-BatchML/master/Schema/B2MML-WorkSchedule.xsd" (Join-Path $b2 "B2MML-WorkSchedule.xsd")

# IOF SCRO RDF
$scro = Join-Path $root "02_SCRO_SupplyChain_Ontology"
Download-File "https://raw.githubusercontent.com/iofoundry/ontology/master/supplychain/SupplyChain.rdf" (Join-Path $scro "SupplyChain.rdf")
Download-File "https://raw.githubusercontent.com/iofoundry/ontology/master/supplychain/catalog-v001.xml" (Join-Path $scro "catalog-v001.xml")

# GS1 EPCIS JSON / XSD artifacts
$epcis = Join-Path $root "03_EPCIS_CBV_Event_Model"
Download-File "https://raw.githubusercontent.com/gs1/EPCIS/master/EPCIS-JSON-Schema.json" (Join-Path $epcis "EPCIS-JSON-Schema.json")
Download-File "https://raw.githubusercontent.com/gs1/EPCIS/master/epcis-context.jsonld" (Join-Path $epcis "epcis-context.jsonld")
Download-File "https://raw.githubusercontent.com/gs1/EPCIS/master/JSON-Schema/EPCIS-Document-JSON-Schema.json" (Join-Path $epcis "JSON-Schema\EPCIS-Document-JSON-Schema.json")
Download-File "https://raw.githubusercontent.com/gs1/EPCIS/master/JSON-Schema/EPCIS-Event-JSON-Schema.json" (Join-Path $epcis "JSON-Schema\EPCIS-Event-JSON-Schema.json")
Download-File "https://raw.githubusercontent.com/gs1/EPCIS/master/XSD/EPCglobal-epcis-2_0.xsd" (Join-Path $epcis "XSD\EPCglobal-epcis-2_0.xsd")
Download-File "https://raw.githubusercontent.com/gs1/EPCIS/master/XSD/README.md" (Join-Path $epcis "XSD\README.md")

Write-Host "Done."
