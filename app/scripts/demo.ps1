param([int]$Adapter=0, [ValidateSet('d3d12','vulkan')][string]$Backend='d3d12', [string]$Output='',
 [ValidateSet('desktop','android')][string]$ExecutionTarget='desktop', [string]$AndroidDevice='',
 [ValidateSet('scalar','descriptor-buffers','descriptor-textures','sequence-buffer','sequence-texture','ray-query','ray-raygeneration','ray-miss','ray-closesthit','ray-anyhit','ray-callable','ray-intersection','indexed-uint16','indexed-uint32','multi-record','record-data')][string]$Scenario='scalar', [switch]$GpuDebug)
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path "$PSScriptRoot/../..").Path
$pythonPath="$projectRoot/runtime/python/Scripts/python.exe"
if (-not $Output) { $Output="$projectRoot/data/reports/demo-$ExecutionTarget-$Scenario-$Backend-$Adapter-$(Get-Date -Format yyyyMMdd-HHmmss)" }
if ($ExecutionTarget -eq 'android' -and $Backend -ne 'vulkan') { throw 'Android requires -Backend vulkan' }
$projectFile=if ($Backend -eq 'vulkan') { "$projectRoot/app/demo/project.vulkan.cysf.json" } else { "$projectRoot/app/demo/project.cysf.json" }
$correctFile="$projectRoot/app/demo/variants/unrolled.hlsl"
$incorrectFile="$projectRoot/app/demo/variants/incorrect.hlsl"
if ($Scenario -ne 'scalar') {
 $projectFile="$projectRoot/app/demo/advanced/$Scenario/project.$Backend.cysf.json"
 $correctFile="$projectRoot/app/demo/advanced/$Scenario/correct.hlsl"
 $incorrectFile="$projectRoot/app/demo/advanced/$Scenario/incorrect.hlsl"
}
if ($Scenario.StartsWith('ray-') -and $Scenario -ne 'ray-query') {
 $stageName=$Scenario.Substring(4)
 $projectFile="$projectRoot/app/demo/ray-pipelines/$stageName/project.$Backend.cysf.json"
 $correctFile="$projectRoot/app/demo/ray-pipelines/$stageName/correct.hlsl"
 $incorrectFile="$projectRoot/app/demo/ray-pipelines/$stageName/incorrect.hlsl"
}
if ($Scenario -in @('indexed-uint16','indexed-uint32','multi-record','record-data')) {
 $projectFile="$projectRoot/app/demo/ray-scenes/$Scenario/project.$Backend.cysf.json"
 $correctFile="$projectRoot/app/demo/ray-scenes/$Scenario/correct.hlsl"
 $incorrectFile="$projectRoot/app/demo/ray-scenes/$Scenario/incorrect.hlsl"
}
$gpuOptions=@('--adapter',"$Adapter",'--execution-target',$ExecutionTarget)
if ($AndroidDevice) { $gpuOptions += @('--android-device',$AndroidDevice) }
if ($GpuDebug) { $gpuOptions += '--debug' }
$conditions='CLI demo; no GPU workload intentionally launched; clocks/power not locked; external loads and ambient temperature unrecorded'
$originalRaw=& $pythonPath "$projectRoot/app/cysf.py" run $projectFile @gpuOptions --conditions $conditions
if ($LASTEXITCODE) { throw ($originalRaw -join "`n") }
$original=($originalRaw -join "`n") | ConvertFrom-Json
$experimentPath=$original.experiment
$goodRaw=& $pythonPath "$projectRoot/app/cysf.py" candidate $experimentPath $correctFile @gpuOptions
if ($LASTEXITCODE) { throw ($goodRaw -join "`n") }
$good=($goodRaw -join "`n") | ConvertFrom-Json
$accepted=$good.report.variants | Where-Object { $_.id -eq $good.variant }
if ($accepted.status -notin @('valid_improved','valid_intermediate','valid_unstable')) { throw 'The correct candidate was not validated' }
$badRaw=& $pythonPath "$projectRoot/app/cysf.py" candidate $experimentPath $incorrectFile @gpuOptions
if ($LASTEXITCODE) { throw ($badRaw -join "`n") }
$bad=($badRaw -join "`n") | ConvertFrom-Json
$rejected=$bad.report.variants | Where-Object { $_.id -eq $bad.variant }
if ($rejected.status -ne 'rejected_validation') { throw 'The deliberate error was not rejected' }
& $pythonPath "$projectRoot/app/cysf.py" export $experimentPath $Output --variant $good.variant
if ($LASTEXITCODE) { throw 'Export failed' }
Write-Host "Experiment: $experimentPath"
Write-Host "Export: $Output"
