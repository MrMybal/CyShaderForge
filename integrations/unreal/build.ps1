param([string]$Engine='C:/UnrealEngine/UE_5.5',[switch]$ConcurrentInstalledProject,[string]$HostProject='',[string]$Target='')
$ErrorActionPreference='Stop'
if (-not $HostProject) { $HostProject="$PSScriptRoot/Host/ShaderForgeHost.uproject" }
$resolvedHostProject=(Resolve-Path -LiteralPath $HostProject).Path
if (-not $Target) {
    $editorTargets=@(Get-ChildItem -LiteralPath (Join-Path (Split-Path -Parent $resolvedHostProject) 'Source') -Filter '*Editor.Target.cs')
    if ($editorTargets.Count -ne 1) { throw 'Specify -Target when the project has zero or multiple editor targets.' }
    $Target=$editorTargets[0].Name -replace '\.Target\.cs$',''
}
$buildArguments=@($Target,'Win64','Development',"-Project=$resolvedHostProject",'-NoHotReloadFromIDE','-NoUBTMakefiles')
if ($ConcurrentInstalledProject) {
    if (-not (Test-Path -LiteralPath "$Engine/Engine/Build/InstalledBuild.txt")) { throw 'Concurrent project builds require an Installed Build; use the normal mutex for a source engine.' }
    # This target builds only the private host/plugin outputs against precompiled engine modules.
    $logDirectory=Join-Path (Split-Path -Parent $resolvedHostProject) 'Saved/BuildLogs'
    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    $buildLog=Join-Path $logDirectory ('CyShaderForge-'+[Guid]::NewGuid().ToString('N')+'.log')
    $buildArguments+=@('-NoMutex','-NoUBA','-NoUBALocal','-NoXGE','-MaxParallelActions=4',"-Log=$buildLog")
} else { $buildArguments+='-WaitMutex' }
& "$Engine/Engine/Build/BatchFiles/Build.bat" @buildArguments
if ($LASTEXITCODE) { throw 'Unreal integration build failed' }
