param([string]$Configuration = 'Release')
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path "$PSScriptRoot/../..").Path
$cmakePath = (Get-Command cmake -ErrorAction SilentlyContinue).Source
if (-not $cmakePath) {
    $cmakePath = "${env:ProgramFiles}/Microsoft Visual Studio/2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe"
}
& $cmakePath -S $projectRoot -B "$projectRoot/runtime/build" -G 'Visual Studio 17 2022' -A x64
if ($LASTEXITCODE) { throw 'CMake configure failed' }
& $cmakePath --build "$projectRoot/runtime/build" --config $Configuration --parallel
if ($LASTEXITCODE) { throw 'Native build failed' }
Copy-Item -LiteralPath "$projectRoot/runtime/build/$Configuration/CyShaderForge.exe" -Destination "$projectRoot/CyShaderForge.exe"
