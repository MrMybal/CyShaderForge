param([string]$Engine='C:/UnrealEngine/UE_5.5',[switch]$ConcurrentInstalledProject,[string]$HostProject='')
$ErrorActionPreference='Stop'
if (-not $HostProject) { $HostProject="$PSScriptRoot/Host/ShaderForgeHost.uproject" }
$resolvedHostProject=(Resolve-Path -LiteralPath $HostProject).Path
$buildArguments=@('ShaderForgeHostEditor','Win64','Development',"-Project=$resolvedHostProject",'-NoHotReloadFromIDE')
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
