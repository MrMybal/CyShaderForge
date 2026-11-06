param([switch]$SkipBuild)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path "$PSScriptRoot/../..").Path
Set-Location -LiteralPath $projectRoot
& "$PSScriptRoot/setup-vulkan.ps1"
$dependencies = @(
    @{ Name='CyToolsCore'; Commit='05352e1d2f58f423fa2ad57b8eec48d2609f2626' },
    @{ Name='CyUI'; Commit='a228501d9418550ce68d2d67b70cebbb8fa3ee2a' }
)
foreach ($dependency in $dependencies) {
    $target = Join-Path $projectRoot "external/$($dependency.Name)"
    if (-not (Test-Path -LiteralPath "$target/README.md")) {
        git clone --no-checkout "https://github.com/MrMybal/$($dependency.Name).git" $target
        if ($LASTEXITCODE) { throw 'Dependency download failed' }
        git -C $target checkout --detach $dependency.Commit
        if ($LASTEXITCODE) { throw 'Pinned dependency checkout failed' }
    }
}
if (-not (Test-Path -LiteralPath "$projectRoot/external/json/json.hpp")) {
    New-Item -ItemType Directory -Path "$projectRoot/external/json" -Force | Out-Null
    Invoke-WebRequest https://raw.githubusercontent.com/nlohmann/json/v3.11.3/single_include/nlohmann/json.hpp -OutFile "$projectRoot/external/json/json.hpp"
    Invoke-WebRequest https://raw.githubusercontent.com/nlohmann/json/v3.11.3/LICENSE.MIT -OutFile "$projectRoot/external/json/LICENSE.MIT"
}
$jsonHash=(Get-FileHash -LiteralPath "$projectRoot/external/json/json.hpp" -Algorithm SHA256).Hash
if ($jsonHash -ne '9BEA4C8066EF4A1C206B2BE5A36302F8926F7FDC6087AF5D20B417D0CF103EA6') { throw 'JSON header checksum mismatch' }
if (-not (Test-Path -LiteralPath "$projectRoot/runtime/python/Scripts/python.exe")) {
    python -m venv "$projectRoot/runtime/python"
    if ($LASTEXITCODE) { throw 'Python 3.11+ is required' }
}
$pythonPath = "$projectRoot/runtime/python/Scripts/python.exe"
& $pythonPath -m pip install --keyring-provider disabled -r "$projectRoot/app/requirements.lock.txt"
if ($LASTEXITCODE) { throw 'Runtime installation failed' }
& $pythonPath -m pip install --keyring-provider disabled --no-deps -e "$projectRoot/external/CyToolsCore" -e "$projectRoot/external/CyUI" -e $projectRoot
if ($LASTEXITCODE) { throw 'Package installation failed' }
if (-not $SkipBuild) { & "$PSScriptRoot/build.ps1" }
& $pythonPath "$PSScriptRoot/make_demo.py"
& $pythonPath "$PSScriptRoot/make_resource_demo.py"
& $pythonPath "$PSScriptRoot/make_graphics_demo.py"
& $pythonPath "$PSScriptRoot/make_raster_state_demo.py"
& $pythonPath "$PSScriptRoot/make_mesh_demo.py"
& $pythonPath "$PSScriptRoot/make_compile_demo.py"
& $pythonPath "$PSScriptRoot/make_advanced_demo.py"
& $pythonPath "$PSScriptRoot/make_ray_pipeline_demo.py"
& $pythonPath "$PSScriptRoot/make_ray_scene_demo.py"
& $pythonPath "$PSScriptRoot/collect_licenses.py"
& $pythonPath -m pytest -q -m 'not gpu and not unreal' "$projectRoot/app/tests"
if ($LASTEXITCODE) { throw 'Runtime verification failed' }
