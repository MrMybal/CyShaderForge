param(
    [Parameter(Mandatory=$true)][string]$Engine,
    [Parameter(Mandatory=$true)][string]$HostProject,
    [Parameter(Mandatory=$true)][string]$QualificationDirectory,
    [int[]]$Adapters=@(0,1)
)
$ErrorActionPreference='Stop'
$toolRoot=(Resolve-Path -LiteralPath "$PSScriptRoot/../..").Path
$qualificationRoot=(Resolve-Path -LiteralPath $QualificationDirectory).Path
$projectFile=(Resolve-Path -LiteralPath $HostProject).Path
$engineRoot=(Resolve-Path -LiteralPath $Engine).Path
$qualification=Get-Content -LiteralPath "$qualificationRoot/qualification.json" -Raw | ConvertFrom-Json
if (-not $qualification.override_applied_during_cook) { throw 'An audited exact-job cook qualification is required first' }
$packageRoot=Join-Path $qualificationRoot 'packaged'
$stageRoot=Join-Path $qualificationRoot 'stage'
if ((Test-Path -LiteralPath $packageRoot) -or (Test-Path -LiteralPath $stageRoot)) { throw 'Choose a fresh qualification package/stage directory' }
$uatArgs=@('BuildCookRun',"-project=$projectFile",'-noP4','-platform=Win64','-clientconfig=Development','-skipbuild','-nocompile','-nocompileeditor','-skipcook','-stage','-NoBootstrapExe','-archive',"-archivedirectory=$packageRoot", "-stagingdirectory=$stageRoot", "-cookoutputdir=$qualificationRoot/candidate-cook/cooked/Windows",'-unattended','-utf8output')
& "$engineRoot/Engine/Build/BatchFiles/RunUAT.bat" @uatArgs *> "$qualificationRoot/package.engine.log"
if ($LASTEXITCODE) { throw "Packaging failed; inspect $qualificationRoot/package.engine.log" }
$python="$toolRoot/runtime/python/Scripts/python.exe"
& $python "$toolRoot/app/scripts/sanitize_unreal_fixture.py" --root $packageRoot --receipt "$qualificationRoot/packaging-sanitization.json"
if ($LASTEXITCODE) { throw 'Fixture config sanitization failed' }
$executable=Join-Path $packageRoot 'Windows/ShaderForgeHost/Binaries/Win64/ShaderForgeHost.exe'
foreach ($adapter in $Adapters) {
    & $python "$toolRoot/app/cysf.py" --data-dir "$qualificationRoot/runtime-jobs" unreal-runtime-run $executable --backend d3d12 --adapter $adapter --destination "$qualificationRoot/runtime-adapter-$adapter" --expected-output-hash $qualification.output_hash --worker-timeout 300 *> "$qualificationRoot/runtime-adapter-$adapter.log"
    if ($LASTEXITCODE) { throw "Runtime shader identity/readback check failed for adapter $adapter" }
}
& $python "$toolRoot/app/scripts/summarize_unreal_packaged.py" --root $qualificationRoot --adapters $Adapters
if ($LASTEXITCODE) { throw 'Packaged qualification verification failed' }
